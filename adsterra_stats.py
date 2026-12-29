"""
adsterra_stats.py — Read-Only Adsterra Publisher API v3 Client
===============================================================
Fetches real impressions, clicks, CPM, and confirmed revenue from:
  GET https://api3.adsterratools.com/publisher/stats.json
Authenticates via `X-API-Key: <ADSTERRA_API_TOKEN>`. Never logs secrets.
"""

import datetime
import os
import requests

ADSTERRA_STATS_URL = "https://api3.adsterratools.com/publisher/stats.json"


def _get_token() -> str:
    return (os.environ.get("ADSTERRA_API_TOKEN") or "").strip()


def has_api_token() -> bool:
    return bool(_get_token())


def fetch_adsterra_stats(days: int = 7, timeout: int = 12) -> dict:
    """
    Fetch real Adsterra publisher stats for the past `days` days (UTC).
    Returns:
        {"ok": bool, "impressions": int, "clicks": int, "cpm": float, "revenue": float, "days": int, "error": str}
    """
    token = _get_token()
    if not token:
        return {"ok": False, "error": "ADSTERRA_API_TOKEN not set"}

    span = max(1, min(90, int(days)))
    end_dt = datetime.datetime.now(datetime.timezone.utc).date()
    start_dt = end_dt - datetime.timedelta(days=span - 1)

    try:
        r = requests.get(
            ADSTERRA_STATS_URL,
            params={
                "start_date": start_dt.isoformat(),
                "finish_date": end_dt.isoformat(),
                "group_by": "date",
            },
            headers={
                "Accept": "application/json",
                "X-API-Key": token,
            },
            timeout=timeout,
        )
        if not r.ok:
            return {"ok": False, "error": f"HTTP {r.status_code}"}
        try:
            payload = r.json()
        except ValueError:
            return {"ok": False, "error": "Invalid JSON response"}
        if not isinstance(payload, dict):
            return {"ok": False, "error": "Unexpected response format"}

        items = payload.get("items") or []
        if not isinstance(items, list):
            items = []

        impressions = 0
        clicks = 0
        revenue = 0.0
        for row in items:
            if not isinstance(row, dict):
                continue
            impressions += int(row.get("impression") or 0)
            clicks += int(row.get("clicks") or 0)
            revenue += float(row.get("revenue") or 0.0)

        cpm = round((revenue / impressions) * 1000.0, 4) if impressions > 0 else 0.0
        return {
            "ok": True,
            "days": span,
            "impressions": impressions,
            "clicks": clicks,
            "cpm": cpm,
            "revenue": round(revenue, 4),
            "error": "",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)[:120]}
