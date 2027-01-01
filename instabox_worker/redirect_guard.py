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


_DEFAULT_SITE_BASE = "https://animanoizing.pages.dev"
_DEFAULT_TAG_IN = "animeasthet06-21"
_SOFT_MARKERS = (
    "validatecaptcha",
    "robot check",
    "enter the characters you see below",
    "not a robot",
)


def _standalone_audit_hop(
    url: str,
    expected_tag: str = "",
    expected_host: str = "",
    max_hops: int = 6,
    timeout: int = 12,
) -> dict:
    """Standalone multi-hop affiliate audit fallback when edge_sync is unavailable."""
    raw = str(url or "").strip()
    if not raw:
        return {
            "ok": False,
            "status": 0,
            "hops": 0,
            "final_url": "",
            "loop_detected": False,
            "tag_preserved": False,
            "soft_error": False,
            "error": "empty_url",
        }
    visited: list[str] = []
    cur = raw
    hops = 0
    status = 0
    loop_detected = False
    soft_error = False
    error = ""
    session = requests.Session()
    session.headers.update({"User-Agent": "InstaBox-RedirectGuard/2.0"})
    try:
        while hops <= max_hops:
            if cur in visited:
                loop_detected = True
                error = f"redirect_loop:{cur}"
                break
            visited.append(cur)
            try:
                r = session.get(cur, allow_redirects=False, timeout=timeout)
                status = int(r.status_code)
            except requests.RequestException as exc:
                error = str(exc)[:160]
                soft_error = True
                break
            if status in (301, 302, 303, 307, 308):
                loc = (r.headers.get("Location") or "").strip()
                if not loc:
                    error = f"http_{status}_missing_location"
                    break
                nxt = urllib.parse.urljoin(cur, loc)
                if nxt in visited:
                    loop_detected = True
                    error = f"redirect_loop:{nxt}"
                    cur = nxt
                    break
                hops += 1
                cur = nxt
                continue
            body_low = ""
            try:
                body_low = (r.text or "")[:3000].lower()
            except Exception:
                body_low = ""
            if status == 503 or any(m in body_low for m in _SOFT_MARKERS):
                soft_error = True
            break
    finally:
        session.close()

    parsed = urllib.parse.urlparse(cur)
    final_host = (parsed.hostname or "").lower().rstrip(".")
    qs = urllib.parse.parse_qs(parsed.query)
    if expected_tag:
        tag_preserved = expected_tag in [t.strip() for t in qs.get("tag", [])]
    else:
        tag_preserved = True

    host_ok = True
    if expected_host:
        eh = expected_host.strip().lower().rstrip(".")
        host_ok = final_host == eh or final_host.endswith("." + eh)

    dead = status in (404, 410)
    ok = (
        not loop_detected
        and not dead
        and hops <= max_hops
        and host_ok
        and (tag_preserved if (expected_tag and not soft_error) else True)
        and (status in (200, 201, 204, 301, 302, 303, 307, 308, 403, 503) or soft_error)
    )
    if not ok and not error:
        if dead:
            error = f"dead_http_{status}"
        elif not host_ok:
            error = f"unexpected_host:{final_host}"
        elif not tag_preserved:
            error = f"missing_tag:{expected_tag}"
    return {
        "ok": ok,
        "status": status,
        "hops": hops,
        "final_url": cur,
        "loop_detected": loop_detected,
        "tag_preserved": tag_preserved,
        "soft_error": soft_error,
        "error": error,
    }


def audit_affiliate_hops(
    site_base: str = _DEFAULT_SITE_BASE,
    code: str = "dp_B0G3PDDZ7P",
    expected_tag: str = _DEFAULT_TAG_IN,
    max_hops: int = 6,
) -> dict:
    """
    Multi-hop audit across CF edge -> partner shorteners (fktr.in->flipkart.com / grbcsh.in->ajio.com) -> Amazon.in tag.
    Reuses edge_sync.audit_redirect_hops when available, falling back standalone on InstaBox.
    """
    base = (
        site_base
        or os.environ.get("PUBLIC_SITE_URL")
        or os.environ.get("SITE_BASE_URL")
        or _DEFAULT_SITE_BASE
    ).strip().rstrip("/")
    clean_code = (code or "dp_B0G3PDDZ7P").strip()

    try:
        from edge_sync import audit_redirect_hops as _edge_audit
    except ImportError:
        try:
            parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            if parent_dir not in sys.path:
                sys.path.insert(0, parent_dir)
            from edge_sync import audit_redirect_hops as _edge_audit
        except ImportError:
            _edge_audit = None

    def _run_probe(url: str, exp_tag: str, exp_host: str) -> dict:
        if callable(_edge_audit):
            try:
                return _edge_audit(
                    url,
                    expected_tag=exp_tag,
                    expected_host=exp_host,
                    max_hops=max_hops,
                )
            except Exception:
                pass
        return _standalone_audit_hop(
            url,
            expected_tag=exp_tag,
            expected_host=exp_host,
            max_hops=max_hops,
        )

    specs = [
        ("amazon_in", f"{base}/r/{urllib.parse.quote(clean_code, safe='')}", expected_tag, "amazon.in"),
        ("earnkaro", f"{base}/r/{urllib.parse.quote(clean_code, safe='')}?m=earnkaro", "", "flipkart.com"),
        ("grabcash", f"{base}/r/{urllib.parse.quote(clean_code, safe='')}?m=grabcash", "", "ajio.com"),
    ]
    results: dict[str, dict] = {}
    all_ok = True
    for name, url, exp_tag, exp_host in specs:
        res = _run_probe(url, exp_tag, exp_host)
        results[name] = res
        if not res.get("ok") and not res.get("soft_error"):
            all_ok = False
        label = "OK" if res.get("ok") else ("SOFT" if res.get("soft_error") else "WARN")
        st_code = res.get("status_code") if res.get("status_code") is not None else res.get("status")
        hops_val = res.get("hops")
        hop_cnt = len(hops_val) if isinstance(hops_val, list) else hops_val
        print(f"[{label}] hop_audit {name}: status={st_code} hops={hop_cnt} soft={res.get('soft_error')}")

    return {"ok": all_ok, "probes": results}


if __name__ == "__main__":
    sample = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SAMPLE_CODE", "")
    tag = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("EXPECTED_TAG", "")
    if not sample:
        print("[WARN] Usage: python redirect_guard.py <code> [expected_tag]")
        print("[SUMMARY] ok=False reason=missing_code")
        sys.exit(0)
    res = check_redirect_chain(_get_base_url(), sample, expected_tag=tag)
    print(f"[SUMMARY] ok={res['ok']} hops={res['hops']} status={res['status']} loop={res['loop_detected']}")
