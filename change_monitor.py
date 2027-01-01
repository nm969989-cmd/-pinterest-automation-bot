"""
change_monitor.py — Smart Change Monitor & Telegram Alert Diff Engine (Pass 31)
==============================================================================
Pure, stdlib-only diffing over platform snapshots stored behind MetadataStore.
Fires instant Telegram alerts ONLY on critical state transitions:
  - Service restart / deploy (with 15m crash-loop cooldown)
  - Health flag flips: cf_kv_ready, cf_d1_ready, instabox_ready, auto_freeze
  - Newly disabled affiliate partners
  - Large 404 or OOS spikes (>= 10 in 24h, crossing threshold)
  - Restock / 30d-low additions

Non-critical changes (deal count deltas, pending candidates, price gaps) are
recorded for the concise daily change summary — zero spam when nothing changed.
"""

from __future__ import annotations

import datetime
import html
import json
import time
from typing import Any, Callable

from catalog_policy import MetadataStore

KEY_LAST_SNAPSHOT = "change_monitor_last_snapshot"
KEY_LAST_BOOT_ALERT_TS = "change_monitor_last_boot_alert_ts"
KEY_DAILY_CHANGES = "change_monitor_daily_events"
KEY_LAST_DAILY_SUMMARY_DAY = "change_monitor_daily_summary_ist"

DEFAULT_RESTART_COOLDOWN_SEC = 900.0  # 15 min
SPIKE_THRESHOLD_404 = 10
SPIKE_THRESHOLD_OOS = 10
MAX_INSTANT_CHARS = 1500
MAX_DAILY_CHARS = 2500

HEALTH_FLAGS = ("cf_kv_ready", "cf_d1_ready", "instabox_ready", "auto_freeze")
_IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def _now_ist(now_ts: float | None = None) -> datetime.datetime:
    base = datetime.datetime.fromtimestamp(time.time() if now_ts is None else float(now_ts), tz=datetime.timezone.utc)
    return base.astimezone(_IST)


def _as_set(val: Any) -> set[str]:
    if not isinstance(val, (list, tuple, set)):
        return set()
    return {str(x).strip() for x in val if str(x).strip()}


def diff_snapshots(prev: dict[str, Any] | None, curr: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """Compare previous and current platform snapshots into critical vs info events."""
    p = prev if isinstance(prev, dict) else {}
    c = curr if isinstance(curr, dict) else {}
    critical: list[dict[str, Any]] = []
    info: list[dict[str, Any]] = []

    if not p:
        return {"critical_events": critical, "info_changes": info}

    # 1. Restart / deploy detection
    prev_boot = str(p.get("boot_id") or "").strip()
    curr_boot = str(c.get("boot_id") or "").strip()
    if curr_boot and prev_boot and curr_boot != prev_boot:
        critical.append({
            "kind": "restart",
            "label": "Render service restarted / deployed",
            "detail": f"{prev_boot[:12]} → {curr_boot[:12]}",
        })

    # 2. Health flag flips
    for flag in HEALTH_FLAGS:
        if flag not in p and flag not in c:
            continue
        pv = bool(p.get(flag))
        cv = bool(c.get(flag))
        if pv != cv:
            severity = "down" if (flag != "auto_freeze" and not cv) or (flag == "auto_freeze" and cv) else "recovered"
            critical.append({
                "kind": f"flag_{severity}",
                "label": f"{flag}: {pv} → {cv}",
                "detail": "CRITICAL" if severity == "down" else "RECOVERED",
            })

    # 3. Newly disabled affiliate partners
    prev_dis = _as_set(p.get("disabled_partners"))
    curr_dis = _as_set(c.get("disabled_partners"))
    new_dis = sorted(curr_dis - prev_dis)
    re_enabled = sorted(prev_dis - curr_dis)
    if new_dis:
        critical.append({
            "kind": "partner_disabled",
            "label": f"Partner breaker tripped: {', '.join(new_dis)}",
            "detail": "Routing falling back to Amazon.in",
        })
    if re_enabled:
        info.append({
            "kind": "partner_enabled",
            "label": f"Partner recovered: {', '.join(re_enabled)}",
        })

    # 4. 404 & OOS 24h spike threshold crossing
    prev_404 = int(p.get("not_found_404") or 0)
    curr_404 = int(c.get("not_found_404") or 0)
    if prev_404 < SPIKE_THRESHOLD_404 <= curr_404:
        critical.append({
            "kind": "spike_404",
            "label": f"404 spike: {curr_404} hits in 24h",
            "detail": f"(threshold {SPIKE_THRESHOLD_404})",
        })

    prev_oos = int(p.get("oos_non_test_reports") or 0)
    curr_oos = int(c.get("oos_non_test_reports") or 0)
    if prev_oos < SPIKE_THRESHOLD_OOS <= curr_oos:
        critical.append({
            "kind": "spike_oos",
            "label": f"OOS spike: {curr_oos} reports in 24h",
            "detail": f"(threshold {SPIKE_THRESHOLD_OOS})",
        })

    # 5. Restock & 30d-low transitions
    new_restock = sorted(_as_set(c.get("restock_codes")) - _as_set(p.get("restock_codes")))
    if new_restock:
        critical.append({
            "kind": "restock",
            "label": f"Back in stock ({len(new_restock)}): {', '.join(new_restock[:4])}",
            "detail": "Live on /api/live_flags",
        })

    new_low30 = sorted(_as_set(c.get("low30d_codes")) - _as_set(p.get("low30d_codes")))
    if new_low30:
        info.append({
            "kind": "low30d",
            "label": f"New 30d lows ({len(new_low30)}): {', '.join(new_low30[:4])}",
        })

    # 6. Catalog & pending candidate deltas
    prev_deals = int(p.get("deals_total") or 0)
    curr_deals = int(c.get("deals_total") or 0)
    if curr_deals != prev_deals:
        delta = curr_deals - prev_deals
        sign = "+" if delta > 0 else ""
        info.append({
            "kind": "deals_delta",
            "label": f"Tracked deals: {prev_deals} → {curr_deals} ({sign}{delta})",
        })

    prev_cand = int(p.get("pending_candidates") or 0)
    curr_cand = int(c.get("pending_candidates") or 0)
    if curr_cand > prev_cand:
        info.append({
            "kind": "new_candidates",
            "label": f"New pending deal candidates: {prev_cand} → {curr_cand}",
        })

    prev_gaps = int(p.get("price_gaps_count") or 0)
    curr_gaps = int(c.get("price_gaps_count") or 0)
    if curr_gaps != prev_gaps:
        info.append({
            "kind": "price_gaps_delta",
            "label": f"Cross-store price gaps: {prev_gaps} → {curr_gaps}",
        })

    return {"critical_events": critical, "info_changes": info}


def format_instant_alert(events: list[dict[str, Any]], now_ts: float | None = None) -> str:
    """Format critical change events as concise Telegram HTML (<= MAX_INSTANT_CHARS)."""
    ts_label = _now_ist(now_ts).strftime("%d %b %H:%M IST")
    lines = [f"<b>🚨 System Change Alert</b> · {html.escape(ts_label)}"]
    for ev in (events or [])[:10]:
        lbl = html.escape(str(ev.get("label") or ev.get("kind") or "Change"))
        det = html.escape(str(ev.get("detail") or "").strip())
        lines.append(f"• {lbl}" + (f" ({det})" if det else ""))
    msg = "\n".join(lines)
    if len(msg) > MAX_INSTANT_CHARS:
        msg = msg[: MAX_INSTANT_CHARS - 3] + "..."
    return msg


def format_daily_change_summary(events: list[dict[str, Any]], day_ist: str = "") -> str:
    """Format accumulated daily change log as concise Telegram HTML (<= MAX_DAILY_CHARS)."""
    lbl_day = html.escape(day_ist or _now_ist().strftime("%Y-%m-%d"))
    if not events:
        return f"<b>📋 Daily Change Summary ({lbl_day})</b>\nNo notable state changes in the last 24h."
    lines = [f"<b>📋 Daily Change Summary ({lbl_day})</b> ({len(events)} events)"]
    for ev in events[:20]:
        lbl = html.escape(str(ev.get("label") or ev.get("kind") or "Change"))
        ts_short = html.escape(str(ev.get("ts_ist") or ""))
        prefix = f"[{ts_short}] " if ts_short else ""
        lines.append(f"• {prefix}{lbl}")
    if len(events) > 20:
        lines.append(f"… +{len(events) - 20} more")
    msg = "\n".join(lines)
    if len(msg) > MAX_DAILY_CHARS:
        msg = msg[: MAX_DAILY_CHARS - 3] + "..."
    return msg


def _load_json(store: MetadataStore, key: str, default: Any) -> Any:
    try:
        raw = store.get(key, "")
        if not raw:
            return default
        return json.loads(raw)
    except Exception:
        return default


def _save_json(store: MetadataStore, key: str, value: Any) -> None:
    store.set(key, json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def run_change_monitor(
    store: MetadataStore,
    snapshot: dict[str, Any],
    notifier: Callable[[str], Any] | None = None,
    now_ts: float | None = None,
    restart_cooldown_sec: float = DEFAULT_RESTART_COOLDOWN_SEC,
) -> dict[str, Any]:
    """
    Compare `snapshot` to persisted state, send instant alert ONLY on critical
    events (honoring restart cooldown), accumulate daily log, and persist snapshot.
    """
    ts = float(time.time() if now_ts is None else now_ts)
    ts_short = _now_ist(ts).strftime("%H:%M")

    prev = _load_json(store, KEY_LAST_SNAPSHOT, {})
    diff = diff_snapshots(prev, snapshot)
    critical = list(diff["critical_events"])
    info = list(diff["info_changes"])

    # Crash-loop guard: suppress repeat restart alerts within cooldown window
    filtered_critical: list[dict[str, Any]] = []
    for ev in critical:
        if ev.get("kind") == "restart":
            try:
                last_boot_ts = float(store.get(KEY_LAST_BOOT_ALERT_TS, "0") or 0.0)
            except ValueError:
                last_boot_ts = 0.0
            if last_boot_ts > 0 and (ts - last_boot_ts) < restart_cooldown_sec:
                info.append({"kind": "restart_suppressed", "label": "Restart alert cooled down"})
                continue
            store.set(KEY_LAST_BOOT_ALERT_TS, str(int(ts)))
        filtered_critical.append(ev)

    # Append to rolling daily event buffer (capped at 60 entries)
    daily_events = _load_json(store, KEY_DAILY_CHANGES, [])
    if not isinstance(daily_events, list):
        daily_events = []
    for ev in filtered_critical + info:
        daily_events.append({"kind": ev.get("kind", ""), "label": ev.get("label", ""), "ts_ist": ts_short})
    if len(daily_events) > 60:
        daily_events = daily_events[-60:]
    _save_json(store, KEY_DAILY_CHANGES, daily_events)

    alert_sent = False
    if filtered_critical and notifier is not None:
        alert_html = format_instant_alert(filtered_critical, now_ts=ts)
        try:
            notifier(alert_html)
            alert_sent = True
        except Exception:
            alert_sent = False

    # Always persist latest snapshot after diffing
    _save_json(store, KEY_LAST_SNAPSHOT, dict(snapshot))

    return {
        "ok": True,
        "initialized": not bool(prev),
        "critical_count": len(filtered_critical),
        "info_count": len(info),
        "daily_buffered": len(daily_events),
        "alert_sent": alert_sent,
        "critical_events": filtered_critical,
        "info_changes": info,
    }


def flush_daily_change_summary(
    store: MetadataStore,
    notifier: Callable[[str], Any] | None = None,
    now_ts: float | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Send concise daily change summary once per IST day and clear buffer."""
    day_ist = _now_ist(now_ts).strftime("%Y-%m-%d")
    if not force and str(store.get(KEY_LAST_DAILY_SUMMARY_DAY, "") or "") == day_ist:
        return {"ok": True, "skipped": True, "reason": "already_sent_today", "events_count": 0}

    events = _load_json(store, KEY_DAILY_CHANGES, [])
    if not isinstance(events, list):
        events = []
    summary = format_daily_change_summary(events, day_ist=day_ist)
    sent = False
    if events and notifier is not None:
        try:
            notifier(summary)
            sent = True
        except Exception:
            sent = False

    if not events or sent or force:
        _save_json(store, KEY_DAILY_CHANGES, [])
        store.set(KEY_LAST_DAILY_SUMMARY_DAY, day_ist)

    return {"ok": True, "skipped": False, "events_count": len(events), "sent": sent, "summary": summary}
