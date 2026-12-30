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


def run_thumbnail_sweep(base_url: str, limit: int = MAX_THUMB_SWEEP) -> dict:
    base = (base_url or _get_base_url()).rstrip("/")
    codes = _collect_codes(base, limit)
    if not codes:
        print("[WARN] No live /p/<code> links found in /feed.xml or /deals")
        return {"ok": True, "checked": 0, "broken": [], "queued": 0}

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        print(f"[FAIL] Playwright unavailable: {e}")
        return {"ok": False, "checked": 0, "broken": [], "queued": 0}

    broken: list[str] = []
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

    print(f"[SUMMARY] ok=True checked={checked} broken={len(broken)} queued={queued}")
    return {"ok": True, "checked": checked, "broken": broken, "queued": queued}


if __name__ == "__main__":
    res = run_thumbnail_sweep(_get_base_url())
    sys.exit(0 if res.get("ok") else 1)
