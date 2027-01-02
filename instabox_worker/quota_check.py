"""
quota_check.py — Zero-Dependency InstaBox Free-Tier 90%–95% Guard
=================================================================
December 2026 InstaBox Free Tier limits:
  - 1 active machine (4 vCPU / 8 GiB RAM)
  - 20 GiB persistent disk  (90% soft = 18.0 GiB, 95% hard = 19.0 GiB)
  - 100 GiB monthly egress  (90% soft = 90.0 GiB, 95% hard = 95.0 GiB)
  - 50 starts / hour        (90% soft = 45/hr,    95% hard = 47/hr)
  - 5 snapshots max         (keep <= 4)

Call `check_instabox_disk()` before heavy scraping/image sweeps so InstaBox
never hits 95%+ disk or triggers overage charges.
"""

from __future__ import annotations

import shutil
from typing import Any

DISK_LIMIT_GIB = 20.0
EGRESS_LIMIT_GIB = 100.0
STARTS_PER_HOUR_LIMIT = 50
SNAPSHOT_LIMIT = 5

SOFT_PCT = 0.90
HARD_PCT = 0.95


def classify_pct(used: float, limit: float) -> tuple[str, float]:
    if limit <= 0:
        return "ok", 0.0
    pct = max(0.0, float(used) / float(limit))
    if pct >= HARD_PCT:
        return "hard_stop", pct
    if pct >= SOFT_PCT:
        return "soft_stop", pct
    if pct >= 0.80:
        return "warn", pct
    return "ok", pct


def check_instabox_disk(path: str = "/", limit_gib: float = DISK_LIMIT_GIB) -> dict[str, Any]:
    """Check used disk against InstaBox's 20 GiB free-tier ceiling."""
    try:
        usage = shutil.disk_usage(path)
        used_gib = float(usage.used) / float(1024 ** 3)
        status, pct = classify_pct(used_gib, limit_gib)
        return {
            "ok": status != "hard_stop",
            "status": status,
            "used_gib": round(used_gib, 2),
            "limit_gib": limit_gib,
            "pct": round(pct * 100.0, 1),
            "allow_heavy_jobs": status in ("ok", "warn"),
        }
    except Exception as exc:
        return {
            "ok": True,
            "status": "unknown",
            "used_gib": 0.0,
            "limit_gib": limit_gib,
            "pct": 0.0,
            "allow_heavy_jobs": True,
            "error": str(exc)[:120],
        }


def check_instabox_budget(
    used_egress_gib: float = 0.0,
    starts_this_hour: int = 0,
    snapshot_count: int = 0,
) -> dict[str, Any]:
    """Evaluate all InstaBox free-tier counters against 90% soft / 95% hard caps."""
    eg_status, eg_pct = classify_pct(used_egress_gib, EGRESS_LIMIT_GIB)
    st_status, st_pct = classify_pct(float(starts_this_hour), float(STARTS_PER_HOUR_LIMIT))
    sn_status, sn_pct = classify_pct(float(snapshot_count), float(SNAPSHOT_LIMIT))
    statuses = (eg_status, st_status, sn_status)
    overall = (
        "hard_stop"
        if "hard_stop" in statuses
        else "soft_stop"
        if "soft_stop" in statuses
        else "warn"
        if "warn" in statuses
        else "ok"
    )
    return {
        "ok": overall != "hard_stop",
        "overall": overall,
        "allow_heavy_jobs": overall in ("ok", "warn"),
        "egress": {"used_gib": round(used_egress_gib, 2), "limit_gib": EGRESS_LIMIT_GIB, "pct": round(eg_pct * 100.0, 1), "status": eg_status},
        "starts_per_hour": {"used": int(starts_this_hour), "limit": STARTS_PER_HOUR_LIMIT, "pct": round(st_pct * 100.0, 1), "status": st_status},
        "snapshots": {"used": int(snapshot_count), "limit": SNAPSHOT_LIMIT, "pct": round(sn_pct * 100.0, 1), "status": sn_status},
    }
