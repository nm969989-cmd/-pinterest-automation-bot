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
import sqlite3
import sys
from pathlib import Path
import requests

DEFAULT_BASE = "https://pinterest-automation-bot.onrender.com"
DB_PATH = os.environ.get("DB_PATH", "/data/anime_deals/prices.db")


def scan_anomalies(base_url: str) -> dict:
    base = base_url.rstrip("/")
    issues = []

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
        items_cnt = (r.text or "").count("<item>")
        if not r.ok or "<rss" not in (r.text or "") or items_cnt == 0:
            issues.append(f"/feed.xml anomaly (HTTP {r.status_code}, items={items_cnt})")
        else:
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

    ok = len(issues) == 0
    for issue in issues:
        print(f"[WARN] {issue}")
    print(f"[SUMMARY] ok={ok} anomalies={len(issues)}")
    return {"ok": ok, "issues": issues}


if __name__ == "__main__":
    base = (os.environ.get("APP_BASE_URL") or DEFAULT_BASE).rstrip("/")
    res = scan_anomalies(base)
    sys.exit(0 if res["ok"] else 1)
