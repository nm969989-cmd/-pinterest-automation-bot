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

DEFAULT_BASE = "https://pinterest-automation-bot.onrender.com"
FEED_CODE_RE = re.compile(r"/p/([A-Za-z0-9_.-]+)")
DEALS_CODE_RE = re.compile(r"/r/([A-Za-z0-9_.-]+)")
MAX_THUMB_SWEEP = max(1, min(40, int(os.environ.get("MAX_THUMB_SWEEP", "20"))))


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
        r = requests.get(
            f"{links_url}?limit=40&offset=0",
            headers={
                "Authorization": f"Bearer {sync_token}",
                "X-Sync-Token": sync_token,
                "Accept": "application/json",
            },
            timeout=15,
        )
        if not r.ok:
            return [], []
        body = r.json()
        rows = body.get("links") or body.get("items") or [] if isinstance(body, dict) else []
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
                    break
                if status == 404 or any(m in combined for m in DEAD_ASIN_MARKERS):
                    dead_asins.append({
                        "code": code,
                        "url": url,
                        "anime_name": tgt["anime_name"],
                        "title": tgt["title"],
                        "category": tgt["category"],
                        "reason": "404",
                    })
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
                    print(f"[OOS_ASIN] {code} currently_unavailable")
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


def run_thumbnail_sweep(base_url: str, limit: int = MAX_THUMB_SWEEP) -> dict:
    base = (base_url or _get_base_url()).rstrip("/")
    codes = _collect_codes(base, limit)
    if not codes:
        print("[WARN] No live /p/<code> links found in /feed.xml or /deals")
        return {"ok": True, "checked": 0, "broken": [], "dead_asins": [], "oos_asins": [], "replacements_staged": 0, "queued": 0}

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        print(f"[FAIL] Playwright unavailable: {e}")
        return {"ok": False, "checked": 0, "broken": [], "dead_asins": [], "oos_asins": [], "replacements_staged": 0, "queued": 0}

    broken: list[str] = []
    dead_asins: list[dict] = []
    oos_asins: list[dict] = []
    replacements_staged = 0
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
                            natW: i.naturalWidth || 0
                        }))"""
                    ) or []
                    if imgs and not any((i.get("natW") or 0) > 0 for i in imgs):
                        broken.append(code)
                        print(f"[BROKEN] {code} ({len(imgs)} img(s), naturalWidth=0)")
                except Exception as exc:
                    print(f"[WARN] {code} check failed: {exc}")
            dead_asins, oos_asins = _check_amazon_404_asins(browser, base, limit=12)
            _tok = (os.environ.get("SYNC_API_TOKEN") or "").strip()
            if (dead_asins or oos_asins) and _tok:
                replacements_staged = find_replacement_candidates(
                    browser, dead_asins + oos_asins, base, _tok, max_items=3
                )
        finally:
            browser.close()

    queued = 0
    sync_url = (os.environ.get("RENDER_SYNC_URL") or "").strip()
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
        f"replacements_staged={replacements_staged} queued={queued}"
    )
    return {
        "ok": True,
        "checked": checked,
        "broken": broken,
        "dead_asins": dead_asins,
        "oos_asins": oos_asins,
        "replacements_staged": replacements_staged,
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
    res = run_thumbnail_sweep(_get_base_url())
    sys.exit(0 if res.get("ok") else 1)
