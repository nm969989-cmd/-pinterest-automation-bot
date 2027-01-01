"""
thumbnail_sweep.py — Weekly Broken-Thumbnail Sweep (naturalWidth == 0)
======================================================================
Loads up to MAX_THUMB_SWEEP (default 20) live /p/<code> bridge pages from
/feed.xml and /deals in headless Chromium. Any code whose <img> elements
fail to load (naturalWidth == 0) is posted to POST /api/sync_deals under
`dead_image_codes` so Render clears the broken URL and the next scraper.py
run rescues a fresh thumbnail.
"""

import os
import re
import sys
import urllib.parse
import requests

try:
    from curl_cffi import requests as _curl_requests  # type: ignore[import-not-found]
except Exception:
    _curl_requests = None


def _http_get(url: str, **kwargs):
    """Optional curl_cffi TLS-impersonated GET when installed, falling back to requests.get."""
    if _curl_requests is not None and os.getenv("DISABLE_CURL_CFFI", "").strip().lower() not in ("1", "true", "yes"):
        return _curl_requests.get(url, impersonate="chrome", **kwargs)
    return requests.get(url, **kwargs)

DEFAULT_BASE = "https://pinterest-automation-bot.onrender.com"
FEED_CODE_RE = re.compile(r"/p/([A-Za-z0-9_.-]+)")
DEALS_CODE_RE = re.compile(r"/r/([A-Za-z0-9_.-]+)")
MAX_THUMB_SWEEP = max(1, min(40, int(os.environ.get("MAX_THUMB_SWEEP", "20"))))


def _is_http_dead_image(url: str, timeout: float = 4.0) -> bool:
    """Return True ONLY when the image URL explicitly returns HTTP 404 or 410."""
    target = (url or "").strip()
    if not target.startswith(("http://", "https://")):
        return False
    headers = {"User-Agent": "Mozilla/5.0 (compatible; AnimanoizingImageCheck/1.0)"}
    try:
        r = requests.head(target, headers=headers, allow_redirects=True, timeout=timeout)
        if r.status_code in (404, 410):
            return True
        if r.status_code in (403, 405):
            r2 = requests.get(
                target,
                headers={**headers, "Range": "bytes=0-0"},
                allow_redirects=True,
                timeout=timeout,
                stream=True,
            )
            try:
                return r2.status_code in (404, 410)
            finally:
                r2.close()
        return False
    except Exception:
        return False


def _get_base_url() -> str:
    return (
        os.environ.get("RENDER_BASE_URL")
        or os.environ.get("APP_BASE_URL")
        or DEFAULT_BASE
    ).strip().rstrip("/")


def _collect_codes(base: str, limit: int) -> list[str]:
    codes: list[str] = []
    seen: set[str] = set()
    for path, pat in (("/feed.xml", FEED_CODE_RE), ("/deals", DEALS_CODE_RE)):
        try:
            r = requests.get(f"{base}{path}", timeout=15)
            if not r.ok:
                continue
            for m in pat.finditer(r.text or ""):
                code = m.group(1)
                if code and code not in seen:
                    seen.add(code)
                    codes.append(code)
                    if len(codes) >= limit:
                        return codes
        except Exception:
            continue
    return codes


CAPTCHA_MARKERS = (
    "enter the characters you see below",
    "validatecaptcha",
    "not a robot",
)
DEAD_ASIN_MARKERS = (
    "looking for something? we're sorry",
    "not a functioning page",
    "page not found",
)
OOS_ASIN_MARKERS = (
    "currently unavailable",
    "temporarily out of stock",
    "out of stock",
    "we don't know when or if this item will be back in stock",
)


def _safe_db_call(fn_name: str, *args, **kwargs):
    """Best-effort database helper (no-op when worker runs isolated without SQLite)."""
    try:
        import database as _db
        fn = getattr(_db, fn_name, None)
        if callable(fn):
            return fn(*args, **kwargs)
    except Exception:
        pass
    return None


def _fetch_tracked_links_paginated(
    links_url: str,
    sync_token: str,
    page_size: int = 100,
    max_pages: int = 5,
) -> list[dict]:
    """Fetch /api/tracked_links across pages up to a safety cap."""
    rows: list[dict] = []
    offset = 0
    headers = {
        "Authorization": f"Bearer {sync_token}",
        "X-Sync-Token": sync_token,
        "Accept": "application/json",
    }
    for _ in range(max_pages):
        r = requests.get(
            f"{links_url}?limit={page_size}&offset={offset}",
            headers=headers,
            timeout=15,
        )
        if not r.ok:
            if offset == 0:
                print(f"[WARN] tracked_links fetch HTTP {r.status_code}")
            break
        body = r.json()
        if not isinstance(body, dict):
            break
        batch = body.get("links") or body.get("items") or []
        if not isinstance(batch, list) or not batch:
            break
        rows.extend(x for x in batch if isinstance(x, dict))
        total_raw = body.get("total")
        next_raw = body.get("next_offset")
        if next_raw is not None:
            try:
                next_offset = int(next_raw)
            except (TypeError, ValueError):
                next_offset = offset + len(batch)
            if next_offset <= offset:
                break
            offset = next_offset
        else:
            offset += len(batch)
        if total_raw is not None:
            try:
                if offset >= int(total_raw):
                    break
            except (TypeError, ValueError):
                pass
        elif len(batch) < page_size:
            break
    return rows


def _check_amazon_404_asins(browser, base: str, limit: int = 12) -> tuple[list[dict], list[dict]]:
    """
    Lightweight read-only check of up to `limit` direct Amazon /dp/ URLs.
    Stops immediately on CAPTCHA without interacting.
    Returns (dead_asins, oos_asins).
    """
    sync_token = (os.environ.get("SYNC_API_TOKEN") or "").strip()
    if not sync_token:
        return [], []

    links_url = (os.environ.get("RENDER_LINKS_URL") or f"{base}/api/tracked_links").strip()
    try:
        rows = _fetch_tracked_links_paginated(links_url, sync_token, page_size=40, max_pages=5)
    except Exception:
        return [], []

    targets = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get("code") or "").strip()
        url = str(row.get("target_url") or "").strip()
        if code and ("amazon.in/dp/" in url.lower() or "amazon.com/dp/" in url.lower()):
            targets.append({
                "code": code,
                "url": url,
                "anime_name": str(row.get("anime") or row.get("anime_name") or "").strip(),
                "title": str(row.get("title") or "").strip(),
                "category": str(row.get("category") or "").strip(),
            })
            if len(targets) >= limit:
                break

    if not targets:
        return [], []

    dead_asins: list[dict] = []
    oos_asins: list[dict] = []
    ctx = browser.new_context(
        viewport={"width": 1280, "height": 800},
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
    )
    try:
        page = ctx.new_page()
        page.route(
            "**/*",
            lambda rt: rt.abort() if rt.request.resource_type in ("image", "media", "font") else rt.continue_(),
        )
        for tgt in targets:
            code = tgt["code"]
            url = tgt["url"]
            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=15000)
                status = resp.status if resp else 0
                title = (page.title() or "").lower()
                text = (page.inner_text("body") or "")[:6000].lower()
                combined = f"{title}\n{text}"
                if any(m in combined for m in CAPTCHA_MARKERS):
                    print(f"[WARN] CAPTCHA encountered on {code} — stopping ASIN 404/OOS check early.")
                    _safe_db_call("record_sku_strike", code, "captcha", is_soft_error=True)
                    break
                if status == 503:
                    print(f"[WARN] HTTP 503 (soft) on {code} — ignoring strike.")
                    _safe_db_call("record_sku_strike", code, "http_503", is_soft_error=True)
                    continue
                if status == 404 or any(m in combined for m in DEAD_ASIN_MARKERS):
                    dead_asins.append({
                        "code": code,
                        "url": url,
                        "anime_name": tgt["anime_name"],
                        "title": tgt["title"],
                        "category": tgt["category"],
                        "reason": "404",
                    })
                    _safe_db_call("record_sku_strike", code, "404", is_soft_error=False)
                    print(f"[DEAD_ASIN] {code} 404")
                elif any(m in combined for m in OOS_ASIN_MARKERS):
                    oos_asins.append({
                        "code": code,
                        "url": url,
                        "anime_name": tgt["anime_name"],
                        "title": tgt["title"],
                        "category": tgt["category"],
                        "reason": "oos",
                    })
                    _safe_db_call("record_price_snapshot", code, None, mrp=None, in_stock=0)
                    print(f"[OOS_ASIN] {code} currently_unavailable")
                elif status == 200:
                    _safe_db_call("clear_sku_strike", code)
            except Exception as exc:
                print(f"[WARN] ASIN check failed for {code}: {exc}")
    finally:
        ctx.close()

    return dead_asins, oos_asins


def find_replacement_candidates(
    browser,
    dead_or_oos_items: list[dict],
    base_url: str,
    sync_token: str,
    max_items: int = 3,
) -> int:
    """
    Search Amazon.in politely for verified in-stock <=2500 INR replacements
    for dead/OOS ASINs and stage them via POST /api/candidates (with replaces_code).
    Stops immediately on any CAPTCHA. Never mutates live tracked_links directly.
    """
    if not dead_or_oos_items or not base_url or not sync_token:
        return 0
    staged = 0
    tag_in = (os.environ.get("AMAZON_AFFILIATE_TAG_IN") or os.environ.get("AMAZON_IN_TAG") or "animeasthet06-21").strip()
    ctx = browser.new_context(
        viewport={"width": 1280, "height": 800},
        user_agent="Mozilla/5.0 (X11; Linux x86_64) InstaBox-ReplaceFinder/1.0",
    )
    page = ctx.new_page()
    try:
        for item in dead_or_oos_items[:max_items]:
            old_code = str(item.get("code") or "").strip()
            if not old_code:
                continue
            item_anime = str(item.get("anime_name") or "").strip()
            item_title = str(item.get("title") or "").strip()
            item_cat = str(item.get("category") or "").replace("-", " ").strip()
            q_parts = []
            if item_anime and item_anime.lower() not in ("anime", "general", "unknown"):
                q_parts.append(item_anime)
            if item_title and item_title.lower() not in ("anime merch", "anime merchandise", "anime product"):
                q_parts.append(item_title)
            elif item_cat:
                q_parts.append(item_cat)
            q = " ".join(q_parts).strip()[:60] or "anime merch"
            s_url = f"https://www.amazon.in/s?k={urllib.parse.quote_plus(q)}"
            try:
                page.goto(s_url, wait_until="domcontentloaded", timeout=15000)
                body = (page.content() or "").lower()
                if any(m in body for m in CAPTCHA_MARKERS):
                    print("[WARN] CAPTCHA detected during replacement search — stopping cleanly")
                    break
                found = page.evaluate(
                    """() => {
                        const cards = Array.from(document.querySelectorAll('[data-asin]'));
                        for (const c of cards) {
                            const asin = (c.getAttribute('data-asin') || '').trim();
                            if (!asin || asin.length !== 10) continue;
                            const img = c.querySelector('img.s-image');
                            const titleEl = c.querySelector('h2 span');
                            const priceEl = c.querySelector('.a-price .a-offscreen');
                            const mrpEl = c.querySelector('.a-price.a-text-price .a-offscreen');
                            if (!img || !titleEl || !priceEl) continue;
                            const priceTxt = (priceEl.textContent || '').replace(/[^0-9.]/g, '');
                            const p = parseFloat(priceTxt);
                            if (!p || p < 89 || p > 2500) continue;
                            const mrp = mrpEl ? parseFloat((mrpEl.textContent || '').replace(/[^0-9.]/g, '')) : null;
                            return {
                                asin,
                                title: (titleEl.textContent || '').trim().slice(0, 120),
                                img: img.getAttribute('src') || '',
                                price: p,
                                mrp: (mrp && mrp > p) ? mrp : null,
                            };
                        }
                        return null;
                    }"""
                )
                if not found or not found.get("asin") or not str(found.get("img") or "").startswith("https://m.media-amazon.com/"):
                    continue
                new_asin = str(found["asin"]).strip()
                new_code = f"dp_{new_asin}"
                if new_code == old_code:
                    continue
                payload = {
                    "code": new_code,
                    "replaces_code": old_code,
                    "target_url": f"https://www.amazon.in/dp/{new_asin}?tag={tag_in}&linkCode=ogi&th=1&psc=1",
                    "anime_name": item_anime or "Anime",
                    "title": str(found.get("title") or item_title or "Anime Merch"),
                    "category": str(item.get("category") or ""),
                    "image_url": str(found["img"]),
                    "last_price": float(found["price"]),
                    "prev_price": float(found["mrp"]) if found.get("mrp") else None,
                    "price_currency": "INR",
                    "source": "instabox_replace",
                }
                pr = requests.post(
                    f"{base_url.rstrip('/')}/api/candidates",
                    headers={"X-Sync-Token": sync_token, "Content-Type": "application/json"},
                    json=payload,
                    timeout=12,
                )
                if pr.status_code in (200, 201):
                    staged += 1
                    print(f"[REPLACE_STAGED] {old_code} -> {new_code} (INR {found['price']:.0f})")
            except Exception as exc:
                print(f"[WARN] replacement search failed for {old_code}: {exc}")
    finally:
        ctx.close()
    return staged


_GENERIC_PIN_TITLES = {
    "",
    "anime",
    "anime product",
    "anime merch",
    "anime merchandise",
    "anime art",
}
_DP_CODE_RE = re.compile(r"^dp_([A-Z0-9]{10})$")
_STUB_POSTER_SUFFIX_RE = re.compile(r"[-—|]\s*epic anime poster\s*$", re.IGNORECASE)


def _needs_pin_enrichment(row: dict) -> bool:
    code = str(row.get("code") or "").strip()
    if not _DP_CODE_RE.fullmatch(code):
        return False
    title = str(row.get("title") or "").strip()
    t_low = title.lower()
    raw_price = row.get("last_price")
    img_url = str(row.get("image_url") or "").strip()
    missing_price = raw_price in (None, "", 0, "0")
    missing_img = not img_url.startswith("https://")
    generic_title = (t_low in _GENERIC_PIN_TITLES) or bool(_STUB_POSTER_SUFFIX_RE.search(title))
    return generic_title or missing_price or missing_img


def _fetch_enrich_queue_codes(base_url: str, sync_token: str, limit: int = 10) -> list[str]:
    """Fetch prioritized clicked-pin dp_* codes from Render GET /api/enrich_queue."""
    if not sync_token:
        return []
    safe_limit = max(1, min(30, int(limit or 10)))
    queue_url = (os.environ.get("RENDER_ENRICH_QUEUE_URL") or f"{base_url}/api/enrich_queue").strip()
    try:
        r = requests.get(
            f"{queue_url}?limit={safe_limit}",
            headers={
                "Authorization": f"Bearer {sync_token}",
                "X-Sync-Token": sync_token,
                "Accept": "application/json",
            },
            timeout=12,
        )
        if not r.ok:
            return []
        body = r.json() if r.content else {}
        raw_items = body.get("codes") or body.get("items") or [] if isinstance(body, dict) else []
        out: list[str] = []
        seen: set[str] = set()
        for item in raw_items:
            code = str(item.get("code") if isinstance(item, dict) else item or "").strip()
            if code and _DP_CODE_RE.fullmatch(code) and code not in seen:
                seen.add(code)
                out.append(code)
        if out:
            print(f"[ENRICH_QUEUE] Prioritizing {len(out)} clicked pin code(s) from /api/enrich_queue")
        return out
    except Exception as exc:
        print(f"[WARN] /api/enrich_queue fetch failed (falling back to tracked_links): {exc}")
        return []


def enrich_generic_pin_links(
    browser,
    base: str,
    token: str,
    limit: int = 5,
    candidates: list[dict] | None = None,
    stats_out: dict | None = None,
) -> int:
    """
    Inspect prioritized GET /api/enrich_queue codes ahead of tracked_links
    (or provided candidate list) for Pinterest-created dp_* items with generic
    titles / missing price / missing image_url, visit amazon.in/dp/<ASIN>
    politely (stops immediately on CAPTCHA), extract real title, INR price
    (<=2500), optional MRP (> live price), and m.media-amazon.com image URL,
    and POST valid updates to Render's /api/sync_deals endpoint.
    """
    base_url = (base or _get_base_url()).strip().rstrip("/")
    sync_token = (token or "").strip()
    max_n = max(1, min(15, int(limit or 5)))
    tag_in = (os.environ.get("AMAZON_AFFILIATE_TAG_IN") or os.environ.get("AMAZON_IN_TAG") or "animeasthet06-21").strip()
    if stats_out is not None:
        stats_out.setdefault("captcha_stopped", False)
        stats_out.setdefault("dry_run", not bool(sync_token))
        stats_out.setdefault("checked", 0)
        stats_out.setdefault("skipped", 0)
        stats_out.setdefault("enriched", 0)

    rows: list[dict] = []
    if candidates is not None:
        rows = [r for r in candidates if isinstance(r, dict)]
    else:
        if not sync_token:
            print("[DRY_RUN] SYNC_API_TOKEN unset — skipping authenticated /api/tracked_links fetch for pin enrichment")
            return 0
        priority_codes = _fetch_enrich_queue_codes(base_url, sync_token, limit=max_n)
        tracked_rows: list[dict] = []
        links_url = (os.environ.get("RENDER_LINKS_URL") or f"{base_url}/api/tracked_links").strip()
        try:
            tracked_rows = _fetch_tracked_links_paginated(links_url, sync_token, page_size=100, max_pages=5)
        except Exception as exc:
            print(f"[WARN] pin enrichment tracked_links fetch failed: {exc}")

        if not priority_codes and not tracked_rows:
            return 0

        by_code = {
            str(tr.get("code") or "").strip(): tr
            for tr in tracked_rows
            if isinstance(tr, dict) and tr.get("code")
        }
        seen_codes: set[str] = set()
        for pc in priority_codes:
            if pc in seen_codes:
                continue
            seen_codes.add(pc)
            existing = by_code.get(pc)
            if existing is not None:
                rows.append(existing)
            else:
                rows.append({"code": pc, "title": "", "last_price": None, "image_url": ""})
        for tr in tracked_rows:
            if not isinstance(tr, dict):
                continue
            tc = str(tr.get("code") or "").strip()
            if not tc or tc in seen_codes:
                continue
            seen_codes.add(tc)
            rows.append(tr)

    targets = [row for row in rows if _needs_pin_enrichment(row)][:max_n]
    if not targets:
        return 0

    enriched = 0
    updates: list[dict] = []
    ctx = browser.new_context(
        viewport={"width": 1280, "height": 800},
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
    )
    try:
        page = ctx.new_page()
        page.route(
            "**/*",
            lambda rt: rt.abort() if rt.request.resource_type in ("media", "font") else rt.continue_(),
        )
        for row in targets:
            code = str(row.get("code") or "").strip()
            m = _DP_CODE_RE.fullmatch(code)
            if not m:
                continue
            asin = m.group(1)
            amz_url = f"https://www.amazon.in/dp/{asin}?tag={tag_in}&linkCode=ogi&th=1&psc=1"
            try:
                resp = page.goto(amz_url, wait_until="domcontentloaded", timeout=15000)
                status = resp.status if resp else 0
                try:
                    body_low = (page.inner_text("body") or "")[:6000].lower()
                except Exception:
                    body_low = ""
                try:
                    title_low = (page.title() or "").lower()
                except Exception:
                    title_low = ""
                combined = f"{title_low}\n{body_low}"
                if any(marker in combined for marker in CAPTCHA_MARKERS):
                    print(f"[WARN] CAPTCHA encountered on {code} — stopping pin enrichment early.")
                    _safe_db_call("record_sku_strike", code, "captcha", is_soft_error=True)
                    if stats_out is not None:
                        stats_out["captcha_stopped"] = True
                    break
                if status == 503:
                    print(f"[WARN] HTTP 503 (soft) on {code} — recording soft strike.")
                    _safe_db_call("record_sku_strike", code, "http_503", is_soft_error=True)
                    continue
                if status == 404 or any(marker in combined for marker in DEAD_ASIN_MARKERS):
                    print(f"[PIN_ENRICH_SKIP] {code} 404")
                    _safe_db_call("record_sku_strike", code, "404", is_soft_error=False)
                    if stats_out is not None:
                        stats_out["skipped"] = stats_out.get("skipped", 0) + 1
                    continue
                if status >= 400:
                    continue
                if any(marker in combined for marker in OOS_ASIN_MARKERS):
                    print(f"[PIN_ENRICH_SKIP] {code} unavailable")
                    _safe_db_call("record_price_snapshot", code, None, mrp=None, in_stock=0)
                    if stats_out is not None:
                        stats_out["skipped"] = stats_out.get("skipped", 0) + 1
                    continue
                if stats_out is not None:
                    stats_out["checked"] = stats_out.get("checked", 0) + 1

                data = page.evaluate(
                    """() => {
                        const titleEl = document.querySelector('#productTitle');
                        const rawTitle = titleEl ? (titleEl.textContent || '').trim() : '';
                        const priceSelectors = [
                            '#corePriceDisplay_desktop_feature_div .priceToPay .a-offscreen',
                            '#corePrice_feature_div .a-price .a-offscreen',
                            '.a-price.apexPriceToPay .a-offscreen',
                            '#corePriceDisplay_desktop_feature_div .a-price-whole',
                            '.a-price .a-offscreen',
                        ];
                        let rawPrice = '';
                        for (const sel of priceSelectors) {
                            const el = document.querySelector(sel);
                            if (el && (el.textContent || '').trim()) {
                                rawPrice = (el.textContent || '').trim();
                                break;
                            }
                        }
                        const mrpSelectors = [
                            '#corePriceDisplay_desktop_feature_div .basisPrice .a-offscreen',
                            '.a-price.a-text-price .a-offscreen',
                        ];
                        let rawMrp = '';
                        for (const sel of mrpSelectors) {
                            const el = document.querySelector(sel);
                            if (el && (el.textContent || '').trim()) {
                                rawMrp = (el.textContent || '').trim();
                                break;
                            }
                        }
                        const imgEl = document.querySelector('#landingImage') || document.querySelector('#imgTagWrapperId img');
                        let img = '';
                        if (imgEl) {
                            img = (imgEl.getAttribute('data-old-hires') || imgEl.getAttribute('src') || '').trim();
                        }
                        return { title: rawTitle, priceText: rawPrice, mrpText: rawMrp, img };
                    }"""
                ) or {}

                real_title = re.sub(r"\s+", " ", str(data.get("title") or "")).strip()[:160]
                p_clean = re.sub(r"[^0-9.]", "", str(data.get("priceText") or ""))
                m_clean = re.sub(r"[^0-9.]", "", str(data.get("mrpText") or ""))
                live_price = float(p_clean) if p_clean else None
                mrp_price = float(m_clean) if m_clean else None
                img_url = str(data.get("img") or "").strip()

                if not real_title or live_price is None or live_price < 49.0 or live_price > 2500.0:
                    print(f"[PIN_ENRICH_SKIP] {code} missing/out-of-range price={live_price}")
                    continue
                valid_mrp = round(mrp_price, 2) if (mrp_price is not None and mrp_price > live_price) else None
                valid_img = img_url if img_url.startswith("https://m.media-amazon.com/") else ""
                _safe_db_call("record_price_snapshot", code, round(live_price, 2), mrp=valid_mrp, in_stock=1)
                _safe_db_call("clear_sku_strike", code)

                item_payload = {
                    "code": code,
                    "target_url": amz_url,
                    "in_stock": True,
                    "anime": str(row.get("anime") or row.get("anime_name") or "Anime").strip()[:80],
                    "title": real_title,
                    "matched_title": real_title,
                    "refresh_title": True,
                    "price": round(live_price, 2),
                    "prev_price": valid_mrp,
                    "price_currency": "INR",
                }
                if valid_img:
                    item_payload["image_url"] = valid_img
                    item_payload["replacement_image_url"] = valid_img

                if sync_token:
                    updates.append(item_payload)
                else:
                    enriched += 1
                    print(f"[DRY_RUN] Would enrich {code}: INR {live_price:.0f} (MRP {valid_mrp}) img={bool(valid_img)}")
            except Exception as exc:
                print(f"[WARN] pin enrichment failed for {code}: {exc}")
    finally:
        ctx.close()

    if updates and sync_token:
        sync_url = (os.environ.get("RENDER_SYNC_URL") or f"{base_url}/api/sync_deals").strip()
        try:
            sr = requests.post(
                sync_url,
                headers={
                    "Authorization": f"Bearer {sync_token}",
                    "X-Sync-Token": sync_token,
                    "Content-Type": "application/json",
                },
                json={"deals": updates},
                timeout=20,
            )
            if sr.ok:
                enriched = len(updates)
                print(f"[PIN_ENRICHED] Synced {enriched} generic dp_* pin link(s) to Render")
            else:
                print(f"[WARN] pin enrichment sync HTTP {sr.status_code}")
        except Exception as exc:
            print(f"[WARN] pin enrichment sync POST failed: {exc}")

    if stats_out is not None:
        stats_out["enriched"] = enriched
    return enriched


def run_enrich_only(base_url: str, limit: int = 10) -> dict:
    """
    On-demand enrichment pass that skips dead-image/404 checks and runs
    enrich_generic_pin_links() immediately (stopping cleanly on CAPTCHA).
    """
    base = (base_url or _get_base_url()).rstrip("/")
    max_n = max(1, min(15, int(limit or 10)))
    sync_token = (os.environ.get("SYNC_API_TOKEN") or "").strip()
    if not sync_token:
        print("[DRY_RUN] SYNC_API_TOKEN unset — skipping enrich-only pin enrichment")
        print("[SUMMARY] ok=True mode=enrich_only dry_run=True pin_enriched=0 captcha_stopped=False")
        return {
            "ok": True,
            "mode": "enrich_only",
            "dry_run": True,
            "pin_enriched": 0,
            "captcha_stopped": False,
        }

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        print(f"[FAIL] Playwright unavailable: {e}")
        return {
            "ok": False,
            "mode": "enrich_only",
            "dry_run": False,
            "pin_enriched": 0,
            "captcha_stopped": False,
            "error": f"playwright unavailable: {e}",
        }

    stats: dict = {"captcha_stopped": False, "dry_run": False, "checked": 0, "skipped": 0, "enriched": 0}
    pin_enriched = 0
    with sync_playwright() as p:
        exec_path = os.environ.get("CHROMIUM_EXECUTABLE_PATH", "").strip()
        if not exec_path and os.path.exists("/usr/bin/chromium"):
            exec_path = "/usr/bin/chromium"
        launch_kwargs = {"headless": True}
        if exec_path:
            launch_kwargs["executable_path"] = exec_path
        browser = p.chromium.launch(**launch_kwargs)
        try:
            pin_enriched = enrich_generic_pin_links(
                browser, base, sync_token, limit=max_n, stats_out=stats
            )
        finally:
            browser.close()

    captcha_stopped = bool(stats.get("captcha_stopped"))
    print(
        f"[SUMMARY] ok=True mode=enrich_only dry_run=False "
        f"checked={stats.get('checked', 0)} skipped={stats.get('skipped', 0)} "
        f"pin_enriched={pin_enriched} captcha_stopped={captcha_stopped}"
    )
    return {
        "ok": True,
        "mode": "enrich_only",
        "dry_run": False,
        "checked": int(stats.get("checked", 0)),
        "skipped": int(stats.get("skipped", 0)),
        "pin_enriched": int(pin_enriched),
        "captcha_stopped": captcha_stopped,
    }


def run_thumbnail_sweep(base_url: str, limit: int = MAX_THUMB_SWEEP) -> dict:
    base = (base_url or _get_base_url()).rstrip("/")
    codes = _collect_codes(base, limit)
    if not codes:
        print("[WARN] No live /p/<code> links found in /feed.xml or /deals")
        return {
            "ok": True,
            "checked": 0,
            "broken": [],
            "dead_asins": [],
            "oos_asins": [],
            "replacements_staged": 0,
            "pin_enriched": 0,
            "queued": 0,
        }

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        print(f"[FAIL] Playwright unavailable: {e}")
        return {
            "ok": False,
            "checked": 0,
            "broken": [],
            "dead_asins": [],
            "oos_asins": [],
            "replacements_staged": 0,
            "pin_enriched": 0,
            "queued": 0,
        }

    broken: list[str] = []
    dead_asins: list[dict] = []
    oos_asins: list[dict] = []
    replacements_staged = 0
    pin_enriched = 0
    checked = 0
    with sync_playwright() as p:
        exec_path = os.environ.get("CHROMIUM_EXECUTABLE_PATH", "").strip()
        if not exec_path and os.path.exists("/usr/bin/chromium"):
            exec_path = "/usr/bin/chromium"
        launch_kwargs = {"headless": True}
        if exec_path:
            launch_kwargs["executable_path"] = exec_path
        browser = p.chromium.launch(**launch_kwargs)
        try:
            context = browser.new_context(
                viewport={"width": 1280, "height": 800},
                user_agent="Mozilla/5.0 (X11; Linux x86_64) InstaBox-ThumbSweep/1.0",
            )
            page = context.new_page()
            for code in codes:
                url = f"{base}/p/{urllib.parse.quote(code, safe='')}"
                try:
                    resp = page.goto(url, wait_until="domcontentloaded", timeout=15000)
                    if not resp or resp.status >= 400:
                        continue
                    try:
                        page.wait_for_load_state("load", timeout=4000)
                    except Exception:
                        pass
                    checked += 1
                    imgs = page.evaluate(
                        """() => Array.from(document.querySelectorAll('img')).map(i => ({
                            src: i.getAttribute('src') || '',
                            natW: i.naturalWidth || 0
                        }))"""
                    ) or []
                    if imgs and not any((i.get("natW") or 0) > 0 for i in imgs):
                        if any(_is_http_dead_image(i.get("src") or "") for i in imgs):
                            broken.append(code)
                            print(f"[BROKEN] {code} ({len(imgs)} img(s), confirmed HTTP 404/410)")
                        else:
                            print(f"[WARN] {code} naturalWidth=0 in Chromium, HTTP not 404/410 — keeping image")
                except Exception as exc:
                    print(f"[WARN] {code} check failed: {exc}")
            dead_asins, oos_asins = _check_amazon_404_asins(browser, base, limit=12)
            _tok = (os.environ.get("SYNC_API_TOKEN") or "").strip()
            pin_enriched = enrich_generic_pin_links(browser, base, _tok, limit=5)
            if (dead_asins or oos_asins) and _tok:
                replacements_staged = find_replacement_candidates(
                    browser, dead_asins + oos_asins, base, _tok, max_items=3
                )
        finally:
            browser.close()

    queued = 0
    sync_url = (os.environ.get("RENDER_SYNC_URL") or f"{base}/api/sync_deals").strip()
    sync_token = (os.environ.get("SYNC_API_TOKEN") or "").strip()
    if broken and sync_url and sync_token:
        try:
            hr = requests.post(
                sync_url,
                headers={
                    "Authorization": f"Bearer {sync_token}",
                    "X-Sync-Token": sync_token,
                    "Content-Type": "application/json",
                },
                json={"deals": [], "dead_image_codes": broken},
                timeout=15,
            )
            if hr.ok:
                queued = len(broken)
                print(f"[HEAL_QUEUE] Flagged {queued} broken thumbnail(s) for rescue")
        except Exception as exc:
            print(f"[WARN] Failed queuing dead_image_codes: {exc}")

    print(
        f"[SUMMARY] ok=True checked={checked} broken={len(broken)} "
        f"dead_asins={len(dead_asins)} oos_asins={len(oos_asins)} "
        f"replacements_staged={replacements_staged} pin_enriched={pin_enriched} queued={queued}"
    )
    return {
        "ok": True,
        "checked": checked,
        "broken": broken,
        "dead_asins": dead_asins,
        "oos_asins": oos_asins,
        "replacements_staged": replacements_staged,
        "pin_enriched": pin_enriched,
        "queued": queued,
    }


def find_demand_candidates(
    query: str,
    base_url: str,
    sync_token: str,
    max_items: int = 3,
) -> dict:
    """
    Search Amazon.in via Playwright for a 0-result user buying query and stage
    up to `max_items` verified in-stock <=2500 INR candidates into /api/candidates.
    Stops immediately on any CAPTCHA.
    """
    clean_q = (query or "").strip()[:80]
    if not clean_q or not base_url or not sync_token:
        return {"ok": False, "query": clean_q, "staged": 0, "error": "missing query/base/token"}
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        return {"ok": False, "query": clean_q, "staged": 0, "error": f"playwright unavailable: {e}"}

    tag_in = (os.environ.get("AMAZON_AFFILIATE_TAG_IN") or os.environ.get("AMAZON_IN_TAG") or "animeasthet06-21").strip()
    staged = 0
    seen: set[str] = set()
    with sync_playwright() as p:
        exec_path = os.environ.get("CHROMIUM_EXECUTABLE_PATH", "").strip()
        if not exec_path and os.path.exists("/usr/bin/chromium"):
            exec_path = "/usr/bin/chromium"
        launch_kwargs = {"headless": True}
        if exec_path:
            launch_kwargs["executable_path"] = exec_path
        browser = p.chromium.launch(**launch_kwargs)
        try:
            ctx = browser.new_context(
                viewport={"width": 1280, "height": 800},
                user_agent="Mozilla/5.0 (X11; Linux x86_64) InstaBox-DemandFinder/1.0",
            )
            page = ctx.new_page()
            s_url = f"https://www.amazon.in/s?k={urllib.parse.quote_plus(clean_q)}"
            page.goto(s_url, wait_until="domcontentloaded", timeout=15000)
            body = (page.content() or "").lower()
            if any(m in body for m in CAPTCHA_MARKERS):
                print("[WARN] CAPTCHA detected during demand search — stopping cleanly")
                return {"ok": False, "query": clean_q, "staged": 0, "error": "captcha_stopped"}
            items = page.evaluate(
                """(maxN) => {
                    const out = [];
                    const cards = Array.from(document.querySelectorAll('[data-asin]'));
                    for (const c of cards) {
                        const asin = (c.getAttribute('data-asin') || '').trim();
                        if (!asin || asin.length !== 10) continue;
                        const img = c.querySelector('img.s-image');
                        const titleEl = c.querySelector('h2 span');
                        const priceEl = c.querySelector('.a-price .a-offscreen');
                        const mrpEl = c.querySelector('.a-price.a-text-price .a-offscreen');
                        if (!img || !titleEl || !priceEl) continue;
                        const p = parseFloat((priceEl.textContent || '').replace(/[^0-9.]/g, ''));
                        if (!p || p < 89 || p > 2500) continue;
                        const mrp = mrpEl ? parseFloat((mrpEl.textContent || '').replace(/[^0-9.]/g, '')) : null;
                        const src = img.getAttribute('src') || '';
                        if (!src.startsWith('https://m.media-amazon.com/')) continue;
                        out.push({
                            asin,
                            title: (titleEl.textContent || '').trim().slice(0, 120),
                            img: src,
                            price: p,
                            mrp: (mrp && mrp > p) ? mrp : null,
                        });
                        if (out.length >= maxN) break;
                    }
                    return out;
                }""",
                max_items * 2,
            ) or []
            for it in items:
                asin = str(it.get("asin") or "").strip()
                if not asin or asin in seen:
                    continue
                seen.add(asin)
                payload = {
                    "code": f"dp_{asin}",
                    "target_url": f"https://www.amazon.in/dp/{asin}?tag={tag_in}&linkCode=ogi&th=1&psc=1",
                    "anime_name": clean_q.title()[:40],
                    "title": str(it.get("title") or clean_q),
                    "category": "",
                    "image_url": str(it["img"]),
                    "last_price": float(it["price"]),
                    "prev_price": float(it["mrp"]) if it.get("mrp") else None,
                    "price_currency": "INR",
                    "source": "instabox_demand",
                }
                try:
                    pr = requests.post(
                        f"{base_url.rstrip('/')}/api/candidates",
                        headers={"X-Sync-Token": sync_token, "Content-Type": "application/json"},
                        json=payload,
                        timeout=12,
                    )
                    if pr.status_code in (200, 201):
                        staged += 1
                        print(f"[DEMAND_STAGED] {asin} query='{clean_q}' INR {it['price']:.0f}")
                        if staged >= max_items:
                            break
                except Exception as exc:
                    print(f"[WARN] demand candidate POST failed for {asin}: {exc}")
        finally:
            browser.close()
    print(f"[SUMMARY] ok=True mode=demand query='{clean_q}' staged={staged}")
    return {"ok": True, "query": clean_q, "staged": staged}


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--demand":
        demand_q = " ".join(sys.argv[2:]).strip()
        tok = (os.environ.get("SYNC_API_TOKEN") or "").strip()
        res = find_demand_candidates(demand_q, _get_base_url(), tok, max_items=3)
        sys.exit(0 if res.get("ok") else 1)
    env_enrich_only = (os.environ.get("ENRICH_ONLY") or "").strip().lower() in ("1", "true", "yes", "on")
    if "--enrich-only" in sys.argv[1:] or env_enrich_only:
        raw_lim = (os.environ.get("MAX_PIN_ENRICH") or "10").strip()
        if "--limit" in sys.argv[1:]:
            idx = sys.argv.index("--limit")
            if idx + 1 < len(sys.argv):
                raw_lim = sys.argv[idx + 1]
        try:
            max_enrich = max(1, min(15, int(raw_lim)))
        except ValueError:
            max_enrich = 10
        res = run_enrich_only(_get_base_url(), limit=max_enrich)
        sys.exit(0 if res.get("ok") else 1)
    res = run_thumbnail_sweep(_get_base_url())
    sys.exit(0 if res.get("ok") else 1)
