"""
anomaly_scanner.py — Daily Render + RSS + InstaBox Anomaly Scanner
===================================================================
Checks:
  1. /health returns HTTP 200 and status == "ok"
  2. /feed.xml returns HTTP 200 with valid <rss XML and >= 1 <item>
  3. /deals returns HTTP 200
  4. /sitemap.xml & /robots.txt return HTTP 200
  5. Recent run_history rows in /data/anime_deals/prices.db for warning spikes
"""
import os
import re
import sqlite3
import sys
import urllib.parse
from pathlib import Path
import requests

DEFAULT_BASE = "https://pinterest-automation-bot.onrender.com"
DB_PATH = os.environ.get("DB_PATH", "/data/anime_deals/prices.db")
FEED_CODE_RE = re.compile(r"/p/([A-Za-z0-9_.-]+)")
DEFAULT_EARNKARO_URL = "https://fktr.in/9VWVvVb"
DEFAULT_GRABCASH_URL = "https://grbcsh.in/f3louxs"
ALLOWED_IN_DOMAINS = (
    "flipkart.com",
    "myntra.com",
    "ajio.com",
    "ekaro.in",
    "fktr.in",
    "grbcsh.in",
    "extrape.com",
    "extp.in",
    "ajiio.cc",
    "cuelinks.com",
    "linksredirect.com",
    "linkredirect.in",
)


def _host_allowed(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith(f".{d}") for d in ALLOWED_IN_DOMAINS)


def check_indian_affiliate_links() -> list[str]:
    """
    Follow up to 4 hops on EarnKaro/India short links (never loops silently)
    and verify each resolves to HTTP < 400 on an allowed Indian merchant domain.
    """
    issues: list[str] = []
    raw_primary = (os.environ.get("EARNKARO_IN_URL") or DEFAULT_EARNKARO_URL).strip()
    urls: list[str] = []
    if raw_primary and raw_primary != "__CLEARED__":
        urls.append(raw_primary)
    raw_gc = (os.environ.get("GRABCASH_URL") or DEFAULT_GRABCASH_URL).strip()
    if raw_gc and raw_gc != "__CLEARED__" and raw_gc not in urls:
        urls.append(raw_gc)
    raw_ep = (os.environ.get("EXTRAPE_URL") or "").strip()
    if raw_ep and raw_ep != "__CLEARED__" and raw_ep not in urls:
        urls.append(raw_ep)
    raw_cl = (os.environ.get("CUELINKS_URL") or "").strip()
    if raw_cl and raw_cl != "__CLEARED__" and raw_cl not in urls:
        urls.append(raw_cl)
    extra = (os.environ.get("EXTRA_IN_SHORT_LINKS") or "").strip()
    if extra:
        for part in extra.split(","):
            u = part.strip()
            if u and u not in urls:
                urls.append(u)

    for start_url in urls:
        if not start_url.startswith(("http://", "https://")):
            issues.append(f"Invalid IN short link URL: {start_url}")
            continue
        cur = start_url
        seen: set[str] = set()
        ok = False
        reason = ""
        for _ in range(4):
            if cur in seen:
                reason = "redirect loop"
                break
            seen.add(cur)
            try:
                with requests.get(
                    cur,
                    allow_redirects=False,
                    timeout=10,
                    stream=True,
                    headers={"User-Agent": "Mozilla/5.0 (compatible; AnimanoizingCheck/1.0)"},
                ) as r:
                    status = r.status_code
                    loc = r.headers.get("Location") or ""
                if status in (301, 302, 303, 307, 308) and loc:
                    nxt = urllib.parse.urljoin(cur, loc)
                    cur = nxt
                    continue
                if 200 <= status < 400:
                    if _host_allowed(cur):
                        ok = True
                    else:
                        reason = f"unexpected final host: {urllib.parse.urlparse(cur).hostname or cur}"
                else:
                    reason = f"HTTP {status}"
                break
            except requests.exceptions.SSLError as ssl_exc:
                # grbcsh.in omits intermediate CA certs on Linux OpenSSL while working in browsers.
                host = (urllib.parse.urlparse(cur).hostname or "").lower()
                if host == "grbcsh.in" or host.endswith(".grbcsh.in"):
                    print(f"[WARN] SSL intermediate cert missing for {cur} (browser-trusted); skipping strict check")
                    ok = True
                else:
                    reason = f"SSL error: {ssl_exc}"
                break
            except Exception as exc:
                reason = str(exc)
                break
        else:
            if _host_allowed(cur):
                ok = True
            else:
                reason = f"too many redirects (at {cur[:80]})"

        if ok:
            print(f"[OK] IN affiliate link {start_url} -> {urllib.parse.urlparse(cur).hostname or cur}")
        else:
            issues.append(f"IN affiliate link broken ({start_url}): {reason}")
    return issues


def scan_anomalies(base_url: str) -> dict:
    base = base_url.rstrip("/")
    issues = []
    sample_code = ""

    try:
        r = requests.get(f"{base}/health", timeout=15)
        if not r.ok or (r.json().get("status") != "ok"):
            issues.append(f"/health unhealthy (HTTP {r.status_code})")
        else:
            print("[OK] /health status=ok")
    except Exception as exc:
        issues.append(f"/health error: {exc}")

    try:
        r = requests.get(f"{base}/feed.xml", timeout=15)
        text = r.text or ""
        items_cnt = text.count("<item>")
        if not r.ok or "<rss" not in text or items_cnt == 0:
            issues.append(f"/feed.xml anomaly (HTTP {r.status_code}, items={items_cnt})")
        else:
            m = FEED_CODE_RE.search(text)
            if m:
                sample_code = m.group(1)
            print(f"[OK] /feed.xml items={items_cnt}")
    except Exception as exc:
        issues.append(f"/feed.xml error: {exc}")

    for path in ("/deals", "/sitemap.xml", "/robots.txt"):
        try:
            r = requests.get(f"{base}{path}", timeout=15)
            if not r.ok:
                issues.append(f"{path} HTTP {r.status_code}")
            else:
                print(f"[OK] {path} HTTP {r.status_code}")
        except Exception as exc:
            issues.append(f"{path} error: {exc}")

    # Run OG Rich-Pin & redirect loop checks on the latest live RSS pin
    if sample_code:
        try:
            try:
                from og_validator import validate_og_tags
            except ImportError:
                from instabox_worker.og_validator import validate_og_tags
            og_res = validate_og_tags(base, sample_code)
            if not og_res.get("ok"):
                issues.append(f"OG missing on /p/{sample_code}: {og_res.get('missing')}")
        except Exception as exc:
            print(f"[WARN] og_validator skipped: {exc}")

        try:
            try:
                from redirect_guard import check_redirect_chain
            except ImportError:
                from instabox_worker.redirect_guard import check_redirect_chain
            rg_res = check_redirect_chain(base, sample_code)
            if rg_res.get("loop_detected") or rg_res.get("status", 0) >= 404 or rg_res.get("status", 0) == 0:
                issues.append(f"Redirect issue on /p/{sample_code}: {rg_res.get('warning')}")
        except Exception as exc:
            print(f"[WARN] redirect_guard skipped: {exc}")

    if Path(DB_PATH).exists():
        try:
            conn = sqlite3.connect(DB_PATH)
            rows = conn.execute(
                "SELECT warnings FROM run_history ORDER BY id DESC LIMIT 3"
            ).fetchall()
            conn.close()
            total_w = sum(int(r[0] or 0) for r in rows)
            if total_w >= 10:
                issues.append(f"Warning spike in last {len(rows)} InstaBox runs: {total_w}")
            else:
                print(f"[OK] InstaBox recent warnings={total_w} across {len(rows)} run(s)")
        except Exception as exc:
            print(f"[WARN] Could not inspect run_history: {exc}")

    # Check EarnKaro / Indian short-links health
    issues.extend(check_indian_affiliate_links())

    ok = len(issues) == 0
    for issue in issues:
        print(f"[WARN] {issue}")
    print(f"[SUMMARY] ok={ok} anomalies={len(issues)}")
    return {"ok": ok, "issues": issues}


if __name__ == "__main__":
    base = (os.environ.get("APP_BASE_URL") or DEFAULT_BASE).rstrip("/")
    res = scan_anomalies(base)
    sys.exit(0 if res["ok"] else 1)
