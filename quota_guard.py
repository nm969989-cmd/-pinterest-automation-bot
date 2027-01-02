"""
quota_guard.py — Free-Tier 90%–95% Protection Layer (Render · Cloudflare · InstaBox)
==================================================================================
Single lightweight, zero-dependency ledger enforcing strict 90% soft-pause and
95% hard-stop ceilings across our 3 non-Telegram free-tier platforms:

  - Render Free Hobby (April 2026 rules):
      * RAM: 512 MB (90% = 460.8 MB, 95% = 486.4 MB)
      * Outbound Bandwidth: 5 GB / mo (5,120 MB) -> soft 4,608 MB, hard 4,864 MB
      * Build Minutes: 500 min / mo -> soft 450, hard 475
      * Instance Hours: 750 hrs / mo -> soft 675, hard 712
  - Cloudflare Free:
      * Pages Functions / Workers: 100,000 req / day -> soft 90,000, hard 95,000
      * KV Reads: 100,000 / day -> soft 90,000, hard 95,000
      * KV Writes: 1,000 / day -> soft 900, hard 950
      * D1 Row Writes: 100,000 / day -> soft 90,000, hard 95,000
      * Pages Builds: 500 / mo -> soft 450, hard 475
  - InstaBox Free (December 2026 rules):
      * Active Machines: 1 (4 vCPU / 8 GiB)
      * Persistent Disk: 20 GiB (20,480 MB) -> soft 18,432 MB, hard 19,456 MB
      * Monthly Egress: 100 GiB (102,400 MB) -> soft 92,160 MB, hard 97,280 MB
      * Starts / Hour: 50 -> soft 45, hard 47
      * Snapshots: 5 max -> soft 4, hard 4

Zero fabricated usage numbers: unread/untracked counters report 0.0 until recorded.
Auto-resets automatically on UTC day / UTC month rollover via key naming.
"""

from __future__ import annotations

import datetime
import threading
from typing import Any

WARN_PCT = 0.80
SOFT_PCT = 0.90
HARD_PCT = 0.95

# (limit_value, window, unit)
# window: "daily" (UTC YYYY-MM-DD), "monthly" (UTC YYYY-MM), "hourly" (UTC YYYY-MM-DDTHH), "gauge"
FREE_TIER_LIMITS: dict[str, dict[str, tuple[float, str, str]]] = {
    "render": {
        "memory_mb": (512.0, "gauge", "MB"),
        "bandwidth_mb": (5120.0, "monthly", "MB"),
        "build_minutes": (500.0, "monthly", "min"),
        "instance_hours": (750.0, "monthly", "hrs"),
    },
    "cloudflare": {
        "functions_requests": (100000.0, "daily", "req"),
        "kv_reads": (100000.0, "daily", "reads"),
        "kv_writes": (1000.0, "daily", "writes"),
        "d1_row_writes": (100000.0, "daily", "rows"),
        "pages_builds": (500.0, "monthly", "builds"),
    },
    "instabox": {
        "active_machines": (1.0, "gauge", "machines"),
        "disk_mb": (20480.0, "gauge", "MB"),
        "egress_mb": (102400.0, "monthly", "MB"),
        "starts_per_hour": (50.0, "hourly", "starts"),
        "snapshots": (5.0, "gauge", "snaps"),
    },
}

_LOCK = threading.Lock()
_MEMORY_FALLBACK: dict[str, float] = {}


def _utc_now(now_utc: datetime.datetime | None = None) -> datetime.datetime:
    if now_utc is None:
        return datetime.datetime.now(datetime.timezone.utc)
    if now_utc.tzinfo is None:
        return now_utc.replace(tzinfo=datetime.timezone.utc)
    return now_utc.astimezone(datetime.timezone.utc)


def _meta_key(platform: str, metric: str, window: str, now_dt: datetime.datetime) -> str:
    if window == "daily":
        suffix = now_dt.strftime("%Y-%m-%d")
    elif window == "monthly":
        suffix = now_dt.strftime("%Y-%m")
    elif window == "hourly":
        suffix = now_dt.strftime("%Y-%m-%dT%H")
    else:
        suffix = "current"
    return f"quota:{platform}:{metric}:{suffix}"


def _read_store(key: str, metadata_store: Any = None) -> float:
    try:
        if metadata_store is not None:
            raw = metadata_store.get(key, "0")
        else:
            from database import get_metadata
            raw = get_metadata(key, "0")
        return max(0.0, float(str(raw or "0").strip() or "0"))
    except Exception:
        return max(0.0, float(_MEMORY_FALLBACK.get(key, 0.0)))


def _write_store(key: str, value: float, metadata_store: Any = None) -> None:
    clean = max(0.0, round(float(value), 4))
    _MEMORY_FALLBACK[key] = clean
    try:
        if metadata_store is not None:
            metadata_store.set(key, f"{clean:.4f}".rstrip("0").rstrip(".") or "0")
        else:
            from database import set_metadata
            set_metadata(key, f"{clean:.4f}".rstrip("0").rstrip(".") or "0")
    except Exception:
        pass


def classify_usage(used: float, limit: float) -> tuple[str, float]:
    """Return (status, pct_fraction) using 80% warn / 90% soft_stop / 95% hard_stop."""
    if limit <= 0:
        return "ok", 0.0
    pct = max(0.0, float(used) / float(limit))
    if pct >= HARD_PCT:
        return "hard_stop", pct
    if pct >= SOFT_PCT:
        return "soft_stop", pct
    if pct >= WARN_PCT:
        return "warn", pct
    return "ok", pct


def record_usage(
    platform: str,
    metric: str,
    amount: float = 1.0,
    metadata_store: Any = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Increment a rolling counter (or set a gauge value) and return the new quota status."""
    spec = FREE_TIER_LIMITS.get(platform, {}).get(metric)
    if spec is None:
        return {"ok": False, "error": f"unknown_metric:{platform}.{metric}"}
    limit, window, unit = spec
    now_dt = _utc_now(now_utc)
    key = _meta_key(platform, metric, window, now_dt)

    with _LOCK:
        if window == "gauge":
            new_val = max(0.0, float(amount))
        else:
            new_val = _read_store(key, metadata_store=metadata_store) + max(0.0, float(amount))
        _write_store(key, new_val, metadata_store=metadata_store)

    status, pct = classify_usage(new_val, limit)
    return {
        "ok": True,
        "platform": platform,
        "metric": metric,
        "window": window,
        "unit": unit,
        "used": round(new_val, 3),
        "limit": limit,
        "pct": round(pct * 100.0, 2),
        "remaining": round(max(0.0, limit - new_val), 3),
        "status": status,
    }


def check_quota(
    platform: str,
    metric: str,
    projected: float = 0.0,
    metadata_store: Any = None,
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Check whether (current_used + projected) stays under 90% soft / 95% hard ceilings."""
    spec = FREE_TIER_LIMITS.get(platform, {}).get(metric)
    if spec is None:
        return {"ok": False, "error": f"unknown_metric:{platform}.{metric}", "status": "ok"}
    limit, window, unit = spec
    now_dt = _utc_now(now_utc)
    key = _meta_key(platform, metric, window, now_dt)
    used = _read_store(key, metadata_store=metadata_store)
    total = used + max(0.0, float(projected))
    status, pct = classify_usage(total, limit)
    return {
        "ok": True,
        "platform": platform,
        "metric": metric,
        "window": window,
        "unit": unit,
        "used": round(used, 3),
        "projected": round(total, 3),
        "limit": limit,
        "soft_ceiling": round(limit * SOFT_PCT, 2),
        "hard_ceiling": round(limit * HARD_PCT, 2),
        "pct": round(pct * 100.0, 2),
        "remaining": round(max(0.0, (limit * HARD_PCT) - used), 3),
        "status": status,
        "allow_non_critical": status in ("ok", "warn"),
        "allow_critical": status != "hard_stop",
    }


def get_quota_summary(
    metadata_store: Any = None,
    now_utc: datetime.datetime | None = None,
    render_memory_mb: float | None = None,
) -> dict[str, Any]:
    """Return a clean, zero-PII aggregate summary of all 3 free-tier platforms."""
    now_dt = _utc_now(now_utc)
    out: dict[str, Any] = {
        "policy": {"warn_pct": 80, "soft_stop_pct": 90, "hard_stop_pct": 95},
        "platforms": {},
        "alerts": [],
    }
    for platform, metrics in FREE_TIER_LIMITS.items():
        p_map: dict[str, Any] = {}
        for metric, (limit, window, unit) in metrics.items():
            if platform == "render" and metric == "memory_mb" and render_memory_mb is not None:
                used = max(0.0, float(render_memory_mb))
            else:
                key = _meta_key(platform, metric, window, now_dt)
                used = _read_store(key, metadata_store=metadata_store)
            status, pct = classify_usage(used, limit)
            p_map[metric] = {
                "used": round(used, 2),
                "limit": limit,
                "unit": unit,
                "window": window,
                "pct": round(pct * 100.0, 1),
                "status": status,
            }
            if status != "ok":
                out["alerts"].append(f"{platform}.{metric}:{status}({round(pct * 100.0, 1)}%)")
        out["platforms"][platform] = p_map
    return out
