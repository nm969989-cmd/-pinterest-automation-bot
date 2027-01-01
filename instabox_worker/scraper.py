"""
InstaBox Burst Worker (Phase 2):
  - Click-weighted rotating coverage cursor (persisted in /data/prices.db)
  - Multi-region affiliate tag verifier (Amazon US / IN / DE)
  - Duplicate ASIN deduper (diversifies repeated products)
  - Auto-swap out-of-stock links & match generic anime pins to direct /dp/ products
  - Price-drop detection (>= 15%) -> [Price Drop] RSS tag + Telegram alert
  - Dead-image (404/410) auto-cleaner & slow/low-res warnings
  - Run history saved for Sunday 09:30 AM IST weekly digest (/instabox_report)
"""
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

from image_auditor import audit_images
from product_matcher import ASIN_RE, find_verified_replacement, is_generic_title
from region_checker import get_region_tags, verify_and_repair_tag

DB_PATH = os.environ.get("DB_PATH", "/data/prices.db")
WATCHLIST_PATH = os.environ.get("WATCHLIST_PATH", "watchlist.json")
RENDER_SYNC_URL = os.environ.get(
    "RENDER_SYNC_URL",
    "https://pinterest-automation-bot.onrender.com/api/sync_deals",
).strip()
RENDER_LINKS_URL = os.environ.get(
    "RENDER_LINKS_URL",
    "https://pinterest-automation-bot.onrender.com/api/tracked_links",
).strip()
RENDER_DECAYED_URL = os.environ.get(
    "RENDER_DECAYED_URL",
    RENDER_LINKS_URL.replace("/api/tracked_links", "/api/decayed_links"),
).strip()
SYNC_API_TOKEN = os.environ.get("SYNC_API_TOKEN", "").strip()
AMAZON_AFFILIATE_TAG = (
    os.environ.get("AMAZON_AFFILIATE_TAG_US")
    or os.environ.get("AMAZON_AFFILIATE_TAG")
    or "animeasthet-20"
).strip()
AMAZON_AFFILIATE_TAG_IN = (
    os.environ.get("AMAZON_AFFILIATE_TAG_IN")
    or os.environ.get("AMAZON_IN_TAG")
    or "animeasthet06-21"
).strip()
PRICE_DROP_THRESHOLD = float(os.environ.get("PRICE_DROP_THRESHOLD", "15"))
MIN_PRICE_USD = float(os.environ.get("MIN_PRICE_USD", "3"))
LOW_PRICE_MAX_INR = float(os.environ.get("LOW_PRICE_MAX_INR", "2500"))
SLOW_LOAD_MS = int(os.environ.get("SLOW_LOAD_MS", "10000"))
MAX_CHECKS = max(1, min(100, int(os.environ.get("MAX_CHECKS", "10"))))
MAX_SWAPS_PER_RUN = max(1, min(20, int(os.environ.get("MAX_SWAPS_PER_RUN", "2"))))

CAPTCHA_PATTERNS = (
    "enter the characters you see below",
    "make sure you're not a robot",
    "sorry, we just need to make sure you're not a robot",
)
OUT_OF_STOCK_PATTERNS = (
    "currently unavailable",
    "out of stock",
    "temporarily out of stock",
    "sold out",
    "we couldn't find that page",
)
AVAILABILITY_SELECTORS = (
    "#availability",
    "#outOfStock",
    "#desktop_buybox",
    "#buybox",
)
PRICE_RE = re.compile(r"(?:\$|€|£|₹|USD|EUR|GBP|INR)\s*([0-9][0-9.,]*)|([0-9][0-9.,]*)\s*(?:€|EUR)")
PRICE_SELECTORS = (
    "#corePriceDisplay_desktop_feature_div .a-offscreen",
    "#corePrice_feature_div .a-offscreen",
    ".apexPriceToPay .a-offscreen",
    "#priceblock_ourprice",
    "#priceblock_dealprice",
    "#price",
    ".a-price .a-offscreen",
)
MRP_SELECTORS = (
    "#corePriceDisplay_desktop_feature_div .basisPrice .a-offscreen",
    "#corePrice_feature_div .basisPrice .a-offscreen",
    "#apex_desktop .basisPrice .a-offscreen",
    "#corePriceDisplay_desktop_feature_div .a-price.a-text-price .a-offscreen",
    "#corePrice_feature_div .a-price.a-text-price .a-offscreen",
    "#listPrice",
)
_ROOT_DIR = str(Path(__file__).resolve().parent.parent)
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)
try:
    from catalog_policy import FX_TO_INR as _POLICY_FX_TO_INR
    from catalog_policy import to_inr as _policy_to_inr
except ImportError:
    _POLICY_FX_TO_INR = {
        "INR": 1.0,
        "USD": 93.70,
        "EUR": 99.45,
        "GBP": 118.50,
        "CAD": 68.50,
        "JPY": 0.62,
    }
    _policy_to_inr = None

_USD_INR_OVERRIDE = os.environ.get("USD_TO_INR_RATE", "").strip()
_TO_INR_RATES = dict(_POLICY_FX_TO_INR)
if _USD_INR_OVERRIDE:
    _TO_INR_RATES["USD"] = float(_USD_INR_OVERRIDE)


def estimate_inr_price(price: float | None, currency: str = "") -> float | None:
    if price is None or price <= 0:
        return None
    cur = (currency or "USD").strip().upper()
    if cur == "USD" and _USD_INR_OVERRIDE:
        return round(float(price) * _TO_INR_RATES["USD"], 2)
    if _policy_to_inr is not None:
        return _policy_to_inr(price, cur)
    rate = _TO_INR_RATES.get(cur)
    if not rate:
        return None
    return round(float(price) * rate, 2)


def extract_mrp_from_page(page, live_price: float | None = None) -> float | None:
    """Extract real strikethrough MRP / basisPrice when strictly greater than live_price."""
    for sel in MRP_SELECTORS:
        try:
            loc = page.locator(sel)
            count = min(loc.count(), 4)
            for idx in range(count):
                txt = (loc.nth(idx).text_content(timeout=1500) or "").strip()
                val = extract_price(txt)
                if val is not None and val > 0:
                    if live_price is None or val > live_price:
                        return val
        except Exception:
            continue
    return None


def _tag_for_region(region: str) -> str:
    tags = get_region_tags()
    reg = (region or "").strip().lower()
    if reg == "in":
        return tags.get("in") or AMAZON_AFFILIATE_TAG_IN or "animeasthet06-21"
    if reg == "de" and tags.get("de"):
        return tags["de"]
    return tags.get("us") or AMAZON_AFFILIATE_TAG or "animeasthet-20"


def _history_key(target_url: str, code: str = "", asin: str = "") -> str:
    clean_asin = (asin or "").strip().upper()
    if not clean_asin and target_url:
        m = ASIN_RE.search(target_url)
        if m:
            clean_asin = m.group(1).upper()
    if clean_asin:
        return f"asin:{clean_asin}"
    clean_code = (code or "").strip()
    if clean_code:
        return f"code:{clean_code}"
    return (target_url or "").strip()


def is_out_of_stock_page(page, body_text: str) -> bool:
    """
    Detect out-of-stock state by scoping checks to #availability / #outOfStock / buy-box
    so customer reviews or related carousels cannot trigger false positives.
    """
    lower_top = (body_text or "")[:2000].lower()
    try:
        title_low = (page.title() or "").lower()
    except Exception:
        title_low = ""
    if "we couldn't find that page" in title_low or "we couldn't find that page" in lower_top:
        return True
    scoped_texts: list[str] = []
    for sel in AVAILABILITY_SELECTORS:
        try:
            loc = page.locator(sel)
            if loc.count() > 0:
                txt = (loc.first.text_content(timeout=1500) or "")[:1500].lower()
                if txt.strip():
                    scoped_texts.append(txt)
        except Exception:
            continue
    oos_phrases = tuple(p for p in OUT_OF_STOCK_PATTERNS if p != "we couldn't find that page")
    if scoped_texts:
        return any(p in t for t in scoped_texts for p in oos_phrases)
    # Fallback strictly to the top of the page (never full-page reviews/carousels)
    return any(p in lower_top[:1500] for p in oos_phrases)


def init_db(db_path: str) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target_url TEXT NOT NULL,
            item_key TEXT,
            anime TEXT,
            title TEXT,
            price REAL,
            in_stock INTEGER NOT NULL,
            checked_at TEXT NOT NULL
        )
        """
    )
    try:
        conn.execute("ALTER TABLE price_history ADD COLUMN item_key TEXT")
    except sqlite3.OperationalError:
        pass
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS worker_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS run_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT NOT NULL,
            checked INTEGER DEFAULT 0,
            in_stock INTEGER DEFAULT 0,
            swapped INTEGER DEFAULT 0,
            deduped INTEGER DEFAULT 0,
            drops INTEGER DEFAULT 0,
            dead_images INTEGER DEFAULT 0,
            warnings INTEGER DEFAULT 0,
            tags_fixed INTEGER DEFAULT 0
        )
        """
    )
    conn.commit()
    return conn


def get_state(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM worker_state WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO worker_state (key, value) VALUES (?, ?)",
        (key, str(value)),
    )
    conn.commit()


def get_previous_price(conn: sqlite3.Connection, target_url: str, item_key: str = ""):
    key = item_key or _history_key(target_url)
    row = conn.execute(
        """
        SELECT price FROM price_history
        WHERE (item_key = ? OR target_url = ?) AND price IS NOT NULL AND price > 0
        ORDER BY id DESC LIMIT 1
        """,
        (key, target_url),
    ).fetchone()
    return row[0] if row else None


def get_price_stats(conn: sqlite3.Connection, target_url: str, item_key: str = "") -> tuple:
    """
    Return (high_price, low_price, prev_price, sample_count, window_days)
    over the last 30 days of price_history, falling back to 7 days if <2 samples.
    """
    key = item_key or _history_key(target_url)
    prev_price = get_previous_price(conn, target_url, item_key=key)
    for window_days in (30, 7):
        row = conn.execute(
            """
            SELECT MAX(price), MIN(price), COUNT(price) FROM price_history
            WHERE (item_key = ? OR target_url = ?) AND price IS NOT NULL AND price > 0
              AND checked_at >= datetime('now', ?)
            """,
            (key, target_url, f"-{window_days} days"),
        ).fetchone()
        if row and int(row[2] or 0) >= 2:
            return (
                float(row[0]) if row[0] is not None else None,
                float(row[1]) if row[1] is not None else None,
                prev_price,
                int(row[2] or 0),
                window_days,
            )
    return (prev_price, prev_price, prev_price, 1 if prev_price else 0, 7)


def parse_price_value(raw: str):
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts[-1]) == 2:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    try:
        val = float(cleaned)
        return val if val > 0 else None
    except ValueError:
        return None


def extract_price(text: str):
    for m in PRICE_RE.finditer(text or ""):
        raw = m.group(1) or m.group(2)
        val = parse_price_value(raw)
        if val is not None and val > 0:
            return val
    return None


def _detect_currency(text: str) -> str:
    t = text or ""
    if "€" in t or "EUR" in t:
        return "EUR"
    if "£" in t or "GBP" in t:
        return "GBP"
    if "₹" in t or "INR" in t:
        return "INR"
    if "$" in t or "USD" in t:
        return "USD"
    return ""


def extract_price_and_currency(page, body_text: str) -> tuple[float | None, str]:
    for sel in PRICE_SELECTORS:
        try:
            loc = page.locator(sel)
            count = min(loc.count(), 5)
            for idx in range(count):
                txt = (loc.nth(idx).text_content(timeout=1500) or "").strip()
                val = extract_price(txt)
                if val is not None:
                    return val, _detect_currency(txt)
        except Exception:
            continue
    val = extract_price(body_text)
    return val, _detect_currency(body_text) if val is not None else ""


def extract_price_from_page(page, body_text: str):
    val, _ = extract_price_and_currency(page, body_text)
    return val


def fetch_decayed_links(limit: int = 5) -> list[dict]:
    """Best-effort fetch of previously clicked links that decayed to 0 clicks."""
    if not SYNC_API_TOKEN or not RENDER_DECAYED_URL:
        return []
    try:
        resp = requests.get(
            f"{RENDER_DECAYED_URL}?days=7&limit={limit}",
            headers={"Authorization": f"Bearer {SYNC_API_TOKEN}"},
            timeout=15,
        )
        if not resp.ok:
            return []
        data = resp.json()
        raw_links = data.get("links") or data.get("decayed_codes") or []
        out = []
        for entry in raw_links:
            if isinstance(entry, dict) and entry.get("target_url"):
                item = dict(entry)
                item["refresh_title"] = True
                out.append(item)
        if out:
            print(f"[INFO] Prepended {len(out)} decayed link(s) for title/match refresh.")
        return out
    except Exception:
        return []


def fetch_render_tracked_links(conn: sqlite3.Connection, limit: int = 10) -> tuple[list[dict], int]:
    if not SYNC_API_TOKEN or not RENDER_LINKS_URL:
        return [], 0
    try:
        offset = int(get_state(conn, "cursor_offset", "0") or "0")
    except ValueError:
        offset = 0
    # Fetch decayed links first so we only advance the rotation cursor by the exact
    # number of rotated slots actually scanned (zero silently skipped links).
    decayed = fetch_decayed_links(limit=min(3, max(1, limit // 3)))
    rotated_limit = max(1, limit - len(decayed))
    try:
        resp = requests.get(
            f"{RENDER_LINKS_URL}?limit={rotated_limit}&offset={offset}&sort=click_weighted",
            headers={"Authorization": f"Bearer {SYNC_API_TOKEN}"},
            timeout=25,
        )
        if not resp.ok:
            print(f"[WARN] Could not fetch Render tracked_links (HTTP {resp.status_code})")
            return decayed[:MAX_CHECKS], offset
        data = resp.json()
        links = data.get("links") or []
        total = int(data.get("total") or len(links))
        next_offset = int(data.get("next_offset") or 0)
        # Cursor offset is persisted in main() only AFTER check_products completes cleanly,
        # so early CAPTCHA breaks never silently skip unvisited items.
        if decayed:
            seen_codes = {str(d.get("code") or "") for d in decayed if d.get("code")}
            combined = list(decayed) + [
                lnk for lnk in links if str(lnk.get("code") or "") not in seen_codes
            ]
        else:
            combined = links
        print(
            f"[INFO] Loaded {len(links)} rotated + {len(decayed)} decayed link(s) "
            f"(offset={offset}->{next_offset} of {total}, click-weighted)."
        )
        return combined[:MAX_CHECKS], next_offset
    except Exception as exc:
        print(f"[WARN] Failed fetching Render tracked_links: {exc}")
        return decayed[:MAX_CHECKS], offset


def load_watchlist_with_cursor(path: str, conn: sqlite3.Connection) -> tuple[list[dict], dict | None]:
    p = Path(path)
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        if data:
            return data[:MAX_CHECKS], None
    try:
        start_offset = int(get_state(conn, "cursor_offset", "0") or "0")
    except ValueError:
        start_offset = 0
    live_links, next_offset = fetch_render_tracked_links(conn, limit=MAX_CHECKS)
    if live_links:
        cursor_info = (
            {"start_offset": start_offset, "next_offset": next_offset}
            if next_offset != start_offset
            else None
        )
        return live_links, cursor_info
    example = Path("watchlist.example.json")
    if example.exists():
        print(f"[INFO] {path} not found and no live links loaded; falling back to {example}")
        return json.loads(example.read_text(encoding="utf-8"))[:MAX_CHECKS], None
    print(f"[ERROR] No watchlist file found at {path}")
    return [], None


def load_watchlist(path: str, conn: sqlite3.Connection) -> list[dict]:
    items, _ = load_watchlist_with_cursor(path, conn)
    return items


def get_stock_velocity(
    conn: sqlite3.Connection, target_url: str, window: int = 5, item_key: str = ""
) -> tuple[int, int]:
    """Return (oos_count, total_checks) over the most recent `window` checks."""
    key = item_key or _history_key(target_url)
    rows = conn.execute(
        "SELECT in_stock FROM price_history WHERE (item_key = ? OR target_url = ?) ORDER BY id DESC LIMIT ?",
        (key, target_url, window),
    ).fetchall()
    total = len(rows)
    oos = sum(1 for r in rows if int(r[0] or 0) == 0)
    return oos, total


def extract_product_thumbnail(page) -> str:
    """Grab public product image URL from #landingImage or og:image as dead-image fallback."""
    try:
        url = page.evaluate(
            """() => {
                const img = document.querySelector('#landingImage');
                if (img) {
                    const hi = img.getAttribute('data-old-hires');
                    if (hi && hi.startsWith('http')) return hi;
                    const dyn = img.getAttribute('data-a-dynamic-image');
                    if (dyn) {
                        try {
                            const obj = JSON.parse(dyn);
                            const keys = Object.keys(obj || {}).filter(k => k.startsWith('http'));
                            if (keys.length) return keys[0];
                        } catch (e) {}
                    }
                    if (img.src && img.src.startsWith('http')) return img.src;
                }
                const og = document.querySelector('meta[property="og:image"]');
                if (og && og.content && og.content.startsWith('http')) return og.content;
                return '';
            }"""
        )
        return str(url or "").strip()
    except Exception:
        return ""


def check_products(
    items: list[dict], conn: sqlite3.Connection, dead_image_codes: set[str] | None = None
) -> tuple[list[dict], list[str], dict, int, int, int]:
    verified_deals = []
    warnings = []
    region_summary = {"us": 0, "in": 0, "de": 0, "other": 0}
    tags_fixed = 0
    deduped_count = 0
    checked_count = 0
    swaps_used = 0
    seen_asins = set()
    dead_set = dead_image_codes or set()
    now = datetime.now(timezone.utc).isoformat()

    with sync_playwright() as p:
        exec_path = os.environ.get("CHROMIUM_EXECUTABLE_PATH", "").strip()
        if not exec_path and Path("/usr/bin/chromium").exists():
            exec_path = "/usr/bin/chromium"
        launch_kwargs = {"headless": True}
        if exec_path:
            launch_kwargs["executable_path"] = exec_path
        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            )
        )
        page = context.new_page()

        def _block_heavy_assets(route):
            if route.request.resource_type in ("image", "media", "font"):
                route.abort()
            else:
                route.continue_()

        page.route("**/*", _block_heavy_assets)
        captcha_streak = 0

        # Prioritize /dp/ items missing image_url or last_price ahead of already-complete items
        ordered_items = sorted(
            items,
            key=lambda it: (
                0 if "/dp/" in str(it.get("target_url") or "") else 1,
                0 if not str(it.get("image_url") or "").strip().startswith(("http://", "https://")) else 1,
                0 if it.get("last_price") in (None, "", 0) else 1,
            ),
        )

        for item in ordered_items:
            raw_url = str(item.get("target_url") or "").strip()
            if not raw_url.startswith(("http://", "https://")):
                continue

            # 1. Verify / repair regional affiliate tag (US / IN / DE)
            url, region, was_tag_fixed = verify_and_repair_tag(raw_url)
            region_summary[region] = region_summary.get(region, 0) + 1
            if was_tag_fixed:
                tags_fixed += 1
                print(f"[TAG] Repaired {region.upper()} tag on {item.get('code') or raw_url[:50]}")

            anime = str(item.get("anime") or "Anime").strip()
            title = str(item.get("title") or "Anime Merch").strip()
            code = str(item.get("code") or "").strip()
            image_url = str(item.get("image_url") or "").strip()

            asin_m = ASIN_RE.search(url)
            asin = asin_m.group(1) if asin_m else ""
            is_duplicate_asin = bool(asin and asin in seen_asins)
            if asin:
                seen_asins.add(asin)

            try:
                t0 = time.monotonic()
                checked_count += 1
                resp = page.goto(url, wait_until="domcontentloaded", timeout=25000)
                load_ms = int((time.monotonic() - t0) * 1000)
                status = resp.status if resp else 0
                body_text = (page.inner_text("body") or "")[:15000]
                lower = body_text.lower()

                if load_ms > SLOW_LOAD_MS:
                    warnings.append(f"Slow link ({round(load_ms/1000, 1)}s) on {code or anime}")

                if any(pat in lower for pat in CAPTCHA_PATTERNS):
                    captcha_streak += 1
                    set_state(conn, "captcha_streak", str(captcha_streak))
                    print(f"[CAPTCHA] Skipped {anime} ({code}) — streak={captcha_streak}")
                    warnings.append(f"CAPTCHA hit on {code or anime} (skipped swap)")
                    if captcha_streak >= 3:
                        print("[WARN] 3 consecutive CAPTCHAs hit — stopping Playwright checks early.")
                        warnings.append("CAPTCHA backoff triggered after 3 consecutive hits.")
                        break
                    continue
                if captcha_streak > 0:
                    captcha_streak = 0
                    set_state(conn, "captcha_streak", "0")

                in_stock = (200 <= status < 400) and not is_out_of_stock_page(page, body_text)
                price, price_currency = extract_price_and_currency(page, body_text)
                mrp_price = extract_mrp_from_page(page, live_price=price)
                item_key = _history_key(url, code=code, asin=asin)
                high_price, low_price, prev_price, sample_count, window_days = get_price_stats(
                    conn, url, item_key=item_key
                )

                conn.execute(
                    """
                    INSERT INTO price_history (target_url, item_key, anime, title, price, in_stock, checked_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (url, item_key, anime, title, price, int(in_stock), now),
                )
                conn.commit()

                # Prefer real strikethrough MRP when available; otherwise use historical high / prev price
                ref_price = mrp_price if (mrp_price and price and mrp_price > price) else (
                    high_price if (high_price and sample_count >= 2) else prev_price
                )
                inr_est = estimate_inr_price(price, price_currency or ("INR" if region == "in" else "USD"))
                if inr_est is not None and inr_est > LOW_PRICE_MAX_INR:
                    print(f"[OVER_BUDGET] {anime} ({code}) est_inr={inr_est:.2f} > {LOW_PRICE_MAX_INR:.0f}")
                    warnings.append(f"Over-budget listing ({inr_est:.0f} INR) on {code or anime}")
                drop_pct = 0.0
                if ref_price and price and ref_price > 0 and price < ref_price:
                    drop_pct = round(((ref_price - price) / ref_price) * 100.0, 1)
                is_drop = drop_pct >= PRICE_DROP_THRESHOLD
                is_lowest_30d = bool(
                    window_days == 30
                    and low_price is not None
                    and price is not None
                    and price <= low_price
                    and sample_count >= 2
                )
                if is_drop:
                    tag = "Lowest in 30d" if is_lowest_30d else f"{window_days}d high"
                    print(f"[DROP_30D] {anime} | -{drop_pct:.1f}% vs {tag} ({ref_price} -> {price})")

                print(
                    f"[CHECK] {anime} | {region.upper()} | status={status} | in_stock={in_stock} "
                    f"| price={price} | ref={ref_price} ({window_days}d) | drop={drop_pct}% | dup={is_duplicate_asin} | {load_ms}ms"
                )

                oos_hits, vel_checks = get_stock_velocity(conn, url, window=5, item_key=item_key)
                is_flaky = vel_checks >= 2 and oos_hits >= 2
                replacement_img = ""
                if code and (code in dead_set or not image_url):
                    replacement_img = extract_product_thumbnail(page)
                    if replacement_img:
                        print(f"[IMG_RESCUE] {code} -> {replacement_img[:70]}")

                needs_match = is_generic_title(title) or ("/s?k=" in url)
                refresh_title = bool(item.get("refresh_title"))
                low_ticket = bool(price is not None and 0 < price < MIN_PRICE_USD)
                if in_stock and not is_duplicate_asin and not is_flaky:
                    deal = {
                        "code": code,
                        "anime": anime,
                        "title": title,
                        "target_url": url,
                        "image_url": image_url,
                        "replacement_image_url": replacement_img,
                        "price": price,
                        "price_currency": price_currency,
                        "prev_price": ref_price,
                        "is_price_drop": is_drop,
                        "drop_pct": drop_pct,
                        "is_lowest_30d": is_lowest_30d,
                        "in_stock": True,
                        "swapped": False,
                        "tag_fixed": was_tag_fixed,
                        "refresh_title": refresh_title,
                    }
                    if (
                        swaps_used < MAX_SWAPS_PER_RUN
                        and ((needs_match and "/s?k=" in url) or low_ticket or refresh_title)
                    ):
                        rep_tag = _tag_for_region(region)
                        rep = find_verified_replacement(
                            page, anime, rep_tag, extract_price_from_page, exclude_url=url
                        )
                        if rep.get("direct"):
                            swaps_used += 1
                            deal["target_url"] = rep["target_url"]
                            deal["matched_title"] = rep["matched_title"]
                            deal["price"] = rep["price"]
                            if rep.get("image_url"):
                                deal["replacement_image_url"] = rep["image_url"]
                            deal["swapped"] = True
                            if refresh_title:
                                deal["refresh_title"] = True
                            reason = "LOW_TICKET" if low_ticket else ("DECAY" if refresh_title else "MATCH")
                            print(f"[{reason}] {anime} ({code}) -> direct /dp/ {rep['matched_title'][:60]}")
                    verified_deals.append(deal)
                elif code and swaps_used < MAX_SWAPS_PER_RUN:
                    reason = "DUP" if is_duplicate_asin else ("FLAKY" if is_flaky else "OOS")
                    swaps_used += 1
                    rep_tag = _tag_for_region(region)
                    rep = find_verified_replacement(
                        page, anime, rep_tag, extract_price_from_page, exclude_url=url
                    )
                    if is_duplicate_asin and rep.get("direct"):
                        deduped_count += 1
                    print(
                        f"[SWAP:{reason}] {anime} ({code}) -> direct={rep['direct']} {rep['target_url'][:80]}"
                    )
                    verified_deals.append(
                        {
                            "code": code,
                            "anime": anime,
                            "title": title,
                            "matched_title": rep.get("matched_title", ""),
                            "target_url": rep["target_url"],
                            "image_url": image_url,
                            "replacement_image_url": rep.get("image_url") or replacement_img,
                            "price": rep.get("price"),
                            "prev_price": None,
                            "is_price_drop": False,
                            "drop_pct": 0.0,
                            "in_stock": bool(rep.get("direct")),
                            "swapped": True,
                        }
                    )
            except Exception as exc:
                print(f"[WARN] Failed checking {url}: {exc}")

        browser.close()
    return verified_deals, warnings, region_summary, tags_fixed, deduped_count, checked_count


def sync_to_render(
    deals: list[dict],
    dead_image_codes: list[str],
    warnings: list[str],
    region_summary: dict,
    deduped_count: int,
) -> int:
    if not deals and not dead_image_codes and not warnings:
        print("[INFO] Nothing to sync.")
        return 0
    if not SYNC_API_TOKEN:
        print("[WARN] SYNC_API_TOKEN not set; skipping Render sync (dry run).")
        return 0

    headers = {
        "Authorization": f"Bearer {SYNC_API_TOKEN}",
        "Content-Type": "application/json",
    }
    resp = requests.post(
        RENDER_SYNC_URL,
        headers=headers,
        json={
            "deals": deals,
            "dead_image_codes": dead_image_codes,
            "warnings": warnings,
            "region_summary": region_summary,
            "deduped_count": deduped_count,
        },
        timeout=30,
    )
    print(f"[SYNC] HTTP {resp.status_code}: {resp.text[:400]}")
    return 0 if resp.ok else 1


def main() -> int:
    conn = init_db(DB_PATH)
    try:
        items, cursor_info = load_watchlist_with_cursor(WATCHLIST_PATH, conn)
        if not items:
            return 1
        valid_items_count = sum(
            1 for it in items if str(it.get("target_url") or "").strip().startswith(("http://", "https://"))
        )
        dead_image_codes, img_warnings = audit_images(items)
        deals, scan_warnings, region_summary, tags_fixed, deduped_count, checked_count = check_products(
            items, conn, dead_image_codes=set(dead_image_codes)
        )
        if cursor_info:
            if checked_count >= valid_items_count:
                set_state(conn, "cursor_offset", str(cursor_info["next_offset"]))
            else:
                print(
                    f"[INFO] Early stop ({checked_count}/{valid_items_count}) — "
                    f"keeping cursor_offset={cursor_info['start_offset']}."
                )
        all_warnings = (img_warnings + scan_warnings)[:20]
        rc = sync_to_render(deals, dead_image_codes, all_warnings, region_summary, deduped_count)
        swapped_cnt = sum(1 for d in deals if d.get("swapped"))
        drops_cnt = sum(1 for d in deals if d.get("is_price_drop"))

        conn.execute(
            """
            INSERT INTO run_history
                (run_at, checked, in_stock, swapped, deduped, drops, dead_images, warnings, tags_fixed)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now(timezone.utc).isoformat(),
                checked_count,
                len(deals),
                swapped_cnt,
                deduped_count,
                drops_cnt,
                len(dead_image_codes),
                len(all_warnings),
                tags_fixed,
            ),
        )
        conn.commit()

        print(
            f"[SUMMARY] checked={checked_count} in_stock={len(deals)} "
            f"swapped={swapped_cnt} deduped={deduped_count} tags_fixed={tags_fixed} "
            f"drops={drops_cnt} dead_images={len(dead_image_codes)} "
            f"warnings={len(all_warnings)} regions={region_summary} sync_exit={rc}"
        )
        return rc
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
