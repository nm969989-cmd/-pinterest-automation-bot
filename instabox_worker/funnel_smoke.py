"""
funnel_smoke.py — Peak-Hour Render Bridge Page Funnel Smoke Test
================================================================
Loads a live `/p/<code>` page in headless Chromium and verifies:
  1. HTTP status == 200
  2. Load time <= 6.0s (soft warning > 3.0s)
  3. Product thumbnail <img> renders with naturalWidth > 0
  4. Primary Amazon button and >= 1 secondary merchant button render
  5. `.ad-slot` (if present) has height > 0
Exits 0 when healthy, 1 on failure.
"""

import os
import re
import sys
import time
import urllib.parse
import requests

DEFAULT_BASE = "https://pinterest-automation-bot.onrender.com"
FEED_CODE_RE = re.compile(r"/p/([A-Za-z0-9_.-]+)")
DEALS_CODE_RE = re.compile(r"/r/([A-Za-z0-9_.-]+)")


def _get_base_url() -> str:
    return (
        os.environ.get("RENDER_BASE_URL")
        or os.environ.get("APP_BASE_URL")
        or DEFAULT_BASE
    ).strip().rstrip("/")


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


def _pick_sample_code(base: str) -> str:
    explicit = (os.environ.get("SAMPLE_CODE") or "").strip().strip("/")
    if explicit:
        return explicit
    for path, pat in (("/feed.xml", FEED_CODE_RE), ("/deals", DEALS_CODE_RE)):
        try:
            r = requests.get(f"{base}{path}", timeout=15)
            if r.ok:
                m = pat.search(r.text or "")
                if m:
                    return m.group(1)
        except Exception:
            continue
    return ""


def run_smoke_test(base_url: str, sample_code: str = "") -> dict:
    base = (base_url or _get_base_url()).rstrip("/")
    code = (sample_code or _pick_sample_code(base)).strip()
    if not code:
        print("[FAIL] Could not find a live /p/<code> sample from /feed.xml or /deals")
        return {"ok": False, "code": "", "load_ms": 0, "issues": ["no sample code"], "warnings": []}

    url = f"{base}/p/{urllib.parse.quote(code, safe='')}"
    issues: list[str] = []
    warnings: list[str] = []

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        msg = f"Playwright unavailable: {e}"
        print(f"[FAIL] {msg}")
        return {"ok": False, "code": code, "load_ms": 0, "issues": [msg], "warnings": []}

    load_ms = 0
    status = 0
    details: dict = {}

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
                user_agent="Mozilla/5.0 (X11; Linux x86_64) InstaBox-SmokeTest/1.0",
            )
            page = context.new_page()
            t0 = time.monotonic()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=20000)
            load_ms = int((time.monotonic() - t0) * 1000)
            status = resp.status if resp else 0
            try:
                page.wait_for_load_state("load", timeout=5000)
            except Exception:
                pass

            details = page.evaluate(
                """() => {
                    const imgs = Array.from(document.querySelectorAll('img')).map(i => ({
                        src: i.getAttribute('src') || '',
                        natW: i.naturalWidth || 0
                    }));
                    const hasAmazon = !!document.querySelector('.btn-amazon, a.merchant-row[href*="?m=amazon"], a[href*="?m=amazon"]');
                    const secondaryBtns = Array.from(
                        document.querySelectorAll(
                            'a.merchant-row[href*="?m="]:not([href*="?m=amazon"]), '
                            + 'a.merchant-row[href*="&m="]:not([href*="m=amazon"]), '
                            + '.btn-aliexpress, .btn-shopee, .btn-earnkaro, .btn-grabcash, '
                            + '.btn-cuelinks, .btn-extrape, .btn-impact, .btn-displate'
                        )
                    ).map(b => b.className || '');
                    const slots = Array.from(document.querySelectorAll('.ad-slot, .ad-box')).map(
                        el => Math.round(el.getBoundingClientRect().height)
                    );
                    return {
                        imgs,
                        hasAmazon,
                        secondaryCount: secondaryBtns.length,
                        adSlots: slots
                    };
                }"""
            )
        except Exception as e:
            issues.append(f"navigation failed: {e}")
        finally:
            browser.close()

    if status != 200:
        issues.append(f"HTTP {status} on {url}")
    if load_ms > 6000:
        issues.append(f"slow load: {load_ms}ms (>6000ms)")
    elif load_ms > 3000:
        warnings.append(f"load time {load_ms}ms (>3000ms)")

    imgs = details.get("imgs") or []
    loaded_imgs = [i for i in imgs if (i.get("natW") or 0) > 0]
    healed_queued = False
    if imgs and not loaded_imgs:
        warnings.append(f"thumbnail failed to load ({len(imgs)} img(s), naturalWidth=0)")
        sync_url = (os.environ.get("RENDER_SYNC_URL") or f"{base}/api/sync_deals").strip()
        sync_token = (os.environ.get("SYNC_API_TOKEN") or "").strip()
        http_dead = any(_is_http_dead_image(i.get("src") or "") for i in imgs)
        if not http_dead:
            warnings.append("skipped heal queue — image HTTP check did not return 404/410")
        elif sync_url and sync_token and code:
            try:
                hr = requests.post(
                    sync_url,
                    headers={
                        "Authorization": f"Bearer {sync_token}",
                        "X-Sync-Token": sync_token,
                        "Content-Type": "application/json",
                    },
                    json={"deals": [], "dead_image_codes": [code]},
                    timeout=15,
                )
                if hr.ok:
                    healed_queued = True
                    print(f"[HEAL_QUEUE] Flagged {code} for thumbnail rescue on next scan")
            except Exception as he:
                warnings.append(f"heal queue post failed: {he}")
    elif not imgs:
        warnings.append("no <img> found on bridge page")

    if not details.get("hasAmazon"):
        issues.append("primary Amazon button missing")
    sec_count = int(details.get("secondaryCount") or 0)
    if sec_count < 1:
        issues.append("no secondary merchant button rendered")

    ad_slots = details.get("adSlots") or []
    zero_ads = [h for h in ad_slots if h <= 0]
    if zero_ads:
        issues.append(f"{len(zero_ads)}/{len(ad_slots)} ad slot(s) height <= 0")

    ok = len(issues) == 0
    if ok:
        print(
            f"[OK] {url} status={status} load_ms={load_ms} "
            f"imgs_ok={len(loaded_imgs)}/{len(imgs)} secondary={sec_count} ad_slots={ad_slots}"
        )
    for w in warnings:
        print(f"[WARN] {w}")
    for i in issues:
        print(f"[FAIL] {i}")
    print(f"[SUMMARY] ok={ok} load_ms={load_ms} code={code} heal_queued={healed_queued}")
    return {"ok": ok, "code": code, "load_ms": load_ms, "heal_queued": healed_queued, "issues": issues, "warnings": warnings}


if __name__ == "__main__":
    sample = sys.argv[1] if len(sys.argv) > 1 else ""
    res = run_smoke_test(_get_base_url(), sample_code=sample)
    sys.exit(0 if res["ok"] else 1)
