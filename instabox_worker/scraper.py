"""
InstaBox Burst Worker: verifies real product stock & prices with Playwright,
auto-swaps out-of-stock links & matches generic anime pins to direct /dp/
products (tagged search fallback), audits /feed.xml images (auto-clearing
404/410 only and warning on slow/low-res items), tracks price history in
SQLite (/data/prices.db), and syncs verified results to Render.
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
from product_matcher import find_verified_replacement, is_generic_title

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
SYNC_API_TOKEN = os.environ.get("SYNC_API_TOKEN", "").strip()
AMAZON_AFFILIATE_TAG = os.environ.get("AMAZON_AFFILIATE_TAG", "animeasthet-20").strip()
PRICE_DROP_THRESHOLD = float(os.environ.get("PRICE_DROP_THRESHOLD", "15"))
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


def init_db(db_path: str) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target_url TEXT NOT NULL,
            anime TEXT,
            title TEXT,
            price REAL,
            in_stock INTEGER NOT NULL,
            checked_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def get_previous_price(conn: sqlite3.Connection, target_url: str):
    row = conn.execute(
        """
        SELECT price FROM price_history
        WHERE target_url = ? AND price IS NOT NULL AND price > 0
        ORDER BY id DESC LIMIT 1
        """,
        (target_url,),
    ).fetchone()
    return row[0] if row else None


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


def extract_price_from_page(page, body_text: str):
    for sel in PRICE_SELECTORS:
        try:
            loc = page.locator(sel)
            count = min(loc.count(), 5)
            for idx in range(count):
                txt = (loc.nth(idx).text_content(timeout=1500) or "").strip()
                val = extract_price(txt)
                if val is not None:
                    return val
        except Exception:
            continue
    return extract_price(body_text)


def fetch_render_tracked_links(limit: int = 25) -> list[dict]:
    if not SYNC_API_TOKEN or not RENDER_LINKS_URL:
        return []
    try:
        resp = requests.get(
            f"{RENDER_LINKS_URL}?limit={limit}",
            headers={"Authorization": f"Bearer {SYNC_API_TOKEN}"},
            timeout=25,
        )
        if not resp.ok:
            print(f"[WARN] Could not fetch Render tracked_links (HTTP {resp.status_code})")
            return []
        data = resp.json()
        links = data.get("links") or []
        links.sort(
            key=lambda x: 0 if ("/dp/" in (x.get("target_url") or "") or "/gp/product/" in (x.get("target_url") or "")) else 1
        )
        print(f"[INFO] Loaded {len(links)} live tracked link(s) from Render.")
        return links[:MAX_CHECKS]
    except Exception as exc:
        print(f"[WARN] Failed fetching Render tracked_links: {exc}")
        return []


def load_watchlist(path: str) -> list[dict]:
    p = Path(path)
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        if data:
            return data[:MAX_CHECKS]
    live_links = fetch_render_tracked_links(limit=max(25, MAX_CHECKS))
    if live_links:
        return live_links
    example = Path("watchlist.example.json")
    if example.exists():
        print(f"[INFO] {path} not found and no live links loaded; falling back to {example}")
        return json.loads(example.read_text(encoding="utf-8"))[:MAX_CHECKS]
    print(f"[ERROR] No watchlist file found at {path}")
    return []


def check_products(items: list[dict], conn: sqlite3.Connection) -> tuple[list[dict], list[str]]:
    verified_deals = []
    warnings = []
    swaps_used = 0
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

        for item in items:
            url = str(item.get("target_url") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue

            anime = str(item.get("anime") or "Anime").strip()
            title = str(item.get("title") or "Anime Merch").strip()
            code = str(item.get("code") or "").strip()
            image_url = str(item.get("image_url") or "").strip()

            try:
                t0 = time.monotonic()
                resp = page.goto(url, wait_until="domcontentloaded", timeout=25000)
                load_ms = int((time.monotonic() - t0) * 1000)
                status = resp.status if resp else 0
                body_text = (page.inner_text("body") or "")[:15000]
                lower = body_text.lower()

                if load_ms > SLOW_LOAD_MS:
                    warnings.append(f"Slow link ({round(load_ms/1000, 1)}s) on {code or anime}")

                # Never overwrite a healthy link when hit by a CAPTCHA
                if any(pat in lower for pat in CAPTCHA_PATTERNS):
                    print(f"[CAPTCHA] Skipped {anime} ({code}) — keeping existing URL")
                    warnings.append(f"CAPTCHA hit on {code or anime} (skipped swap)")
                    continue

                in_stock = (200 <= status < 400) and not any(
                    pat in lower for pat in OUT_OF_STOCK_PATTERNS
                )
                price = extract_price_from_page(page, body_text)
                prev_price = get_previous_price(conn, url)

                conn.execute(
                    """
                    INSERT INTO price_history (target_url, anime, title, price, in_stock, checked_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (url, anime, title, price, int(in_stock), now),
                )
                conn.commit()

                drop_pct = 0.0
                if prev_price and price and prev_price > 0 and price < prev_price:
                    drop_pct = round(((prev_price - price) / prev_price) * 100.0, 1)
                is_drop = drop_pct >= PRICE_DROP_THRESHOLD

                print(
                    f"[CHECK] {anime} | status={status} | in_stock={in_stock} "
                    f"| price={price} | prev={prev_price} | drop={drop_pct}% | {load_ms}ms"
                )

                needs_match = is_generic_title(title) or ("/s?k=" in url)
                if in_stock:
                    deal = {
                        "code": code,
                        "anime": anime,
                        "title": title,
                        "target_url": url,
                        "image_url": image_url,
                        "price": price,
                        "prev_price": prev_price,
                        "is_price_drop": is_drop,
                        "drop_pct": drop_pct,
                        "in_stock": True,
                        "swapped": False,
                    }
                    # Auto-match generic/search links to a direct /dp/ product when budget allows
                    if needs_match and swaps_used < MAX_SWAPS_PER_RUN and "/s?k=" in url:
                        rep = find_verified_replacement(
                            page, anime, AMAZON_AFFILIATE_TAG, extract_price_from_page, exclude_url=url
                        )
                        if rep.get("direct"):
                            swaps_used += 1
                            deal["target_url"] = rep["target_url"]
                            deal["matched_title"] = rep["matched_title"]
                            deal["price"] = rep["price"]
                            deal["swapped"] = True
                            print(f"[MATCH] {anime} ({code}) -> direct /dp/ {rep['matched_title'][:60]}")
                    verified_deals.append(deal)
                elif code and swaps_used < MAX_SWAPS_PER_RUN:
                    swaps_used += 1
                    rep = find_verified_replacement(
                        page, anime, AMAZON_AFFILIATE_TAG, extract_price_from_page, exclude_url=url
                    )
                    print(
                        f"[SWAP] {anime} ({code}) OOS -> direct={rep['direct']} {rep['target_url'][:80]}"
                    )
                    verified_deals.append(
                        {
                            "code": code,
                            "anime": anime,
                            "title": title,
                            "matched_title": rep.get("matched_title", ""),
                            "target_url": rep["target_url"],
                            "image_url": image_url,
                            "price": rep.get("price"),
                            "prev_price": None,
                            "is_price_drop": False,
                            "drop_pct": 0.0,
                            "in_stock": True,
                            "swapped": True,
                        }
                    )
            except Exception as exc:
                print(f"[WARN] Failed checking {url}: {exc}")

        browser.close()
    return verified_deals, warnings


def sync_to_render(deals: list[dict], dead_image_codes: list[str], warnings: list[str]) -> int:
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
        },
        timeout=30,
    )
    print(f"[SYNC] HTTP {resp.status_code}: {resp.text[:400]}")
    return 0 if resp.ok else 1


def main() -> int:
    items = load_watchlist(WATCHLIST_PATH)
    if not items:
        return 1
    conn = init_db(DB_PATH)
    try:
        dead_image_codes, img_warnings = audit_images(items)
        deals, scan_warnings = check_products(items, conn)
        all_warnings = (img_warnings + scan_warnings)[:20]
        rc = sync_to_render(deals, dead_image_codes, all_warnings)
        swapped_cnt = sum(1 for d in deals if d.get("swapped"))
        drops_cnt = sum(1 for d in deals if d.get("is_price_drop"))
        print(
            f"[SUMMARY] checked={len(items)} in_stock={len(deals)} "
            f"swapped={swapped_cnt} drops={drops_cnt} "
            f"dead_images={len(dead_image_codes)} warnings={len(all_warnings)} sync_exit={rc}"
        )
        return rc
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
