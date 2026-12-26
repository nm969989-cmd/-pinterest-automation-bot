"""
ad_checker.py — Headless Playwright Ad Slot & Console Health Check
===================================================================
Loads `/deals` (and `/p/<sample_code>` if provided) in headless Chromium,
captures console errors, and checks that `.ad-slot, .ad-box` elements render
with height > 0.
"""

import os
import sys
import urllib.parse


def _get_base_url() -> str:
    return (
        os.environ.get("RENDER_BASE_URL")
        or os.environ.get("APP_BASE_URL")
        or "https://pinterest-automation-bot.onrender.com"
    ).strip().rstrip("/")


def _inspect_page(page, url: str, warnings: list[str]) -> dict:
    console_errors: list[str] = []
    bad_responses: list[str] = []

    def _on_console(msg):
        if getattr(msg, "type", "") == "error":
            text = str(getattr(msg, "text", "") or "")[:160]
            if text:
                console_errors.append(text)

    def _on_response(resp):
        try:
            if resp.status >= 400:
                bad_responses.append(f"{resp.status} {resp.url[:120]}")
        except Exception:
            pass

    page.on("console", _on_console)
    page.on("response", _on_response)
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=25000)
        status = resp.status if resp else 0
        if status >= 400 or status == 0:
            warnings.append(f"{url} returned HTTP {status}")

        # Measure rendered height of .ad-slot and .ad-box elements
        slot_info = page.evaluate(
            """() => {
                const els = Array.from(document.querySelectorAll('.ad-slot, .ad-box'));
                return els.map(el => ({
                    cls: el.className || '',
                    height: el.getBoundingClientRect().height
                }));
            }"""
        )
        zero_slots = [s for s in (slot_info or []) if (s.get("height") or 0) <= 0]
        if zero_slots:
            warnings.append(f"{url}: {len(zero_slots)}/{len(slot_info)} ad slot(s) rendered with height <= 0")
        if bad_responses:
            warnings.append(f"{url}: bad response(s): {'; '.join(bad_responses[:3])}")
        elif console_errors:
            warnings.append(f"{url}: {len(console_errors)} console error(s): {console_errors[0]}")

        return {
            "url": url,
            "status": status,
            "ad_slots_found": len(slot_info or []),
            "zero_height_slots": len(zero_slots),
            "bad_responses": bad_responses,
            "console_errors": console_errors,
        }
    except Exception as e:
        warnings.append(f"{url} check failed: {e}")
        return {
            "url": url,
            "status": 0,
            "ad_slots_found": 0,
            "zero_height_slots": 0,
            "bad_responses": bad_responses,
            "console_errors": [str(e)],
        }
    finally:
        try:
            page.remove_listener("console", _on_console)
            page.remove_listener("response", _on_response)
        except Exception:
            pass


def check_ad_slots(base_url: str, sample_code: str = "", page=None) -> dict:
    """
    Loads `/deals` (and `/p/<sample_code>` if provided) and checks `.ad-slot, .ad-box`
    rendered height > 0 plus console errors.
    Returns: {"ok": bool, "checked": list[dict], "warnings": list[str]}.
    """
    base = (base_url or _get_base_url()).rstrip("/")
    targets = [f"{base}/deals"]
    clean_code = (sample_code or "").strip().strip("/")
    if clean_code:
        targets.append(f"{base}/p/{urllib.parse.quote(clean_code, safe='')}")

    checked: list[dict] = []
    warnings: list[str] = []

    if page is not None:
        for url in targets:
            checked.append(_inspect_page(page, url, warnings))
    else:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            msg = f"Playwright unavailable: {e}"
            print(f"[WARN] {msg}")
            return {"ok": False, "checked": [], "warnings": [msg]}

        with sync_playwright() as p:
            exec_path = os.environ.get("CHROMIUM_EXECUTABLE_PATH", "").strip()
            if not exec_path and os.path.exists("/usr/bin/chromium"):
                exec_path = "/usr/bin/chromium"
            launch_kwargs = {"headless": True}
            if exec_path:
                launch_kwargs["executable_path"] = exec_path
            browser = p.chromium.launch(**launch_kwargs)
            try:
                context = browser.new_context(viewport={"width": 1280, "height": 800})
                own_page = context.new_page()
                for url in targets:
                    checked.append(_inspect_page(own_page, url, warnings))
            finally:
                browser.close()

    ok = len(warnings) == 0 and len(checked) > 0
    for item in checked:
        tag = "[OK]" if item["status"] and item["status"] < 400 and item["zero_height_slots"] == 0 else "[WARN]"
        print(
            f"{tag} {item['url']} status={item['status']} "
            f"slots={item['ad_slots_found']} zero_h={item['zero_height_slots']} "
            f"console_errs={len(item['console_errors'])}"
        )
    print(f"[SUMMARY] ok={ok} pages_checked={len(checked)} warnings={len(warnings)}")
    return {"ok": ok, "checked": checked, "warnings": warnings}


if __name__ == "__main__":
    sample = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SAMPLE_CODE", "")
    result = check_ad_slots(_get_base_url(), sample_code=sample)
    if not result["ok"]:
        for w in result["warnings"]:
            print(f"[WARN] {w}")
