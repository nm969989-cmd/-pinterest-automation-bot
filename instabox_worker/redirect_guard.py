"""
redirect_guard.py — Lightweight Redirect Chain & Affiliate Tag Verifier
========================================================================
Follows /p/<code> -> /r/<code> -> final destination URL with loop detection
and max_redirects cap. Checks that no redirect loop occurs and that the
expected Amazon affiliate tag is preserved at the final URL.
"""

import os
import sys
import urllib.parse
import requests


def _get_base_url() -> str:
    return (
        os.environ.get("RENDER_BASE_URL")
        or os.environ.get("APP_BASE_URL")
        or "https://pinterest-automation-bot.onrender.com"
    ).strip().rstrip("/")


def check_redirect_chain(
    base_url: str,
    code: str,
    expected_tag: str = "",
    max_redirects: int = 6,
    timeout: int = 12,
) -> dict:
    """
    Follows /p/<code> -> /r/<code> -> final URL with loop detection.
    Returns:
        {
            "ok": bool,
            "status": int,
            "hops": int,
            "final_url": str,
            "loop_detected": bool,
            "tag_preserved": bool,
            "warning": str,
        }
    """
    base = (base_url or _get_base_url()).rstrip("/")
    clean_code = (code or "").strip().strip("/")
    if not clean_code:
        return {
            "ok": False,
            "status": 0,
            "hops": 0,
            "final_url": "",
            "loop_detected": False,
            "tag_preserved": False,
            "warning": "Empty link code provided",
        }

    start_url = f"{base}/p/{urllib.parse.quote(clean_code, safe='')}"
    visited: list[str] = []
    current_url = start_url
    hops = 0
    status = 0
    loop_detected = False
    warning = ""

    session = requests.Session()
    session.headers.update({"User-Agent": "InstaBox-RedirectGuard/1.0"})

    try:
        # Step 1: check bridge page /p/<code> -> if 200 HTML, jump to /r/<code>
        resp = session.get(current_url, allow_redirects=False, timeout=timeout)
        status = resp.status_code
        visited.append(current_url)

        if resp.status_code == 200 and f"/r/{clean_code}" not in current_url:
            next_r = f"{base}/r/{urllib.parse.quote(clean_code, safe='')}"
            hops += 1
            current_url = next_r
        elif resp.status_code in (301, 302, 303, 307, 308):
            loc = resp.headers.get("Location", "")
            if loc:
                hops += 1
                current_url = urllib.parse.urljoin(current_url, loc)

        # Step 2: follow redirects manually up to max_redirects with loop detection
        while hops <= max_redirects:
            if current_url in visited:
                loop_detected = True
                warning = f"Redirect loop detected at {current_url}"
                break

            visited.append(current_url)
            try:
                r = session.get(current_url, allow_redirects=False, timeout=timeout)
                status = r.status_code
            except requests.RequestException as e:
                warning = f"Request failed at hop {hops} ({current_url}): {e}"
                break

            if r.status_code in (301, 302, 303, 307, 308):
                loc = r.headers.get("Location", "").strip()
                if not loc:
                    warning = f"HTTP {r.status_code} missing Location header"
                    break
                next_url = urllib.parse.urljoin(current_url, loc)
                if next_url in visited:
                    loop_detected = True
                    warning = f"Redirect loop detected: {current_url} -> {next_url}"
                    current_url = next_url
                    break
                hops += 1
                current_url = next_url
                if hops > max_redirects:
                    warning = f"Exceeded max_redirects ({max_redirects})"
                    break
            else:
                # Reached terminal response
                break
    except requests.RequestException as e:
        warning = f"Initial request failed ({start_url}): {e}"
    finally:
        session.close()

    # Check tag preservation on final URL
    exp_tag = (expected_tag or "").strip()
    if exp_tag:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(current_url).query)
        actual_tags = [t.strip() for t in qs.get("tag", []) if t.strip()]
        tag_preserved = exp_tag in actual_tags
        if not tag_preserved and not warning:
            warning = f"Expected tag '{exp_tag}' missing in final URL (found: {actual_tags or 'none'})"
    else:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(current_url).query)
        tag_preserved = True
        if "amazon." in current_url.lower() and not qs.get("tag"):
            tag_preserved = False
            if not warning:
                warning = "Amazon destination reached without any affiliate tag="

    ok = (
        not loop_detected
        and hops <= max_redirects
        and status in (200, 201, 204, 301, 302, 303, 307, 308, 403, 503)
        and bool(current_url)
        and (tag_preserved if exp_tag else True)
    )
    if warning and (loop_detected or hops > max_redirects or status >= 404 or status == 0):
        ok = False

    if ok:
        print(f"[OK] code={clean_code} hops={hops} status={status} tag_preserved={tag_preserved}")
    else:
        print(f"[WARN] code={clean_code} hops={hops} status={status} loop={loop_detected} warning={warning}")

    return {
        "ok": ok,
        "status": status,
        "hops": hops,
        "final_url": current_url,
        "loop_detected": loop_detected,
        "tag_preserved": tag_preserved,
        "warning": warning,
    }


if __name__ == "__main__":
    sample = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SAMPLE_CODE", "")
    tag = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("EXPECTED_TAG", "")
    if not sample:
        print("[WARN] Usage: python redirect_guard.py <code> [expected_tag]")
        print("[SUMMARY] ok=False reason=missing_code")
        sys.exit(0)
    res = check_redirect_chain(_get_base_url(), sample, expected_tag=tag)
    print(f"[SUMMARY] ok={res['ok']} hops={res['hops']} status={res['status']} loop={res['loop_detected']}")
