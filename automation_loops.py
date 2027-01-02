"""
automation_loops.py — Pass 27 + Pass 28 Autonomous 4-Platform Orchestrator
=============================================================================
Coordinates the closed loops across Cloudflare, Render, Telegram, and InstaBox:
  Pass 27:
  1. drain_d1_events_to_sqlite()     — Hourly D1 REST API -> SQLite edge event drain
  2. run_4platform_watchdog()        — Silent-when-green 4-platform health scorecard
  3. format_watchdog_message()       — Compact plain-text scorecard formatter
  4. broadcast_daily_price_drops()   — Max 3/day honest >=20% price drop channel posts
  5. auto_approve_safe_replacement() — Guardrailed OOS auto-swap + CF KV + full audit log
  Pass 28:
  6. run_pin_preclick_mirror()       — #3 Pre-click verified Pin -> CF KV mirror
  7. run_multihop_tag_audit()        — #5 Multi-hop tag auditor + 2-strike circuit-breaker
  8. run_3strike_archive_sweep()     — #6 3-strike 72h dead SKU -> 302 category fallback
  9. run_store_winner_check()        — #1 14d store-winner routing (advisory-first)
  10. run_weekly_backlink_health()   — #7 Backlink health probe & summary
  11. compute_live_flags()           — Real DB-backed live flags for /api/live_flags
  12. check_incident_freeze_guard()  — Auto-freeze + batch swap rollback on incidents
  13. send_monday_ops_card()         — #8 Weekly Monday 09:00 IST Telegram Ops Card

Security & safety:
  - Never logs or leaks CF_API_TOKEN or TELEGRAM_BOT_TOKEN.
  - Uses timezone-aware UTC timestamps (never datetime.utcnow()).
  - All outbound HTTP calls use bounded timeouts.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import html
import json
import os
import re
import threading
import time
import urllib.parse
from typing import Any, Callable

from catalog_policy import EXCLUDED_LEGACY_CODES
from logger import get_logger

logger = get_logger(__name__)

_DP_CODE_RE = re.compile(r"^dp_[A-Z0-9]{10}$")
_AMZ_IN_TAG = "animeasthet06-21"
_DEFAULT_SITE_BASE = "https://animanoizing.pages.dev"
_MAX_AUTO_SWAPS_PER_DAY = 3
_MAX_DROP_BROADCASTS_PER_DAY = 3
_MIN_AUTO_SWAP_PRICE_INR = 49.0
_MAX_AUTO_SWAP_PRICE_INR = 2500.0
_DAILY_CAP_LOCK = threading.Lock()


def _now_utc_naive_iso() -> str:
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .replace(tzinfo=None)
        .isoformat(sep=" ", timespec="seconds")
    )


def _today_ist_str() -> str:
    return (
        datetime.datetime.now(datetime.timezone.utc)
        + datetime.timedelta(hours=5, minutes=30)
    ).strftime("%Y-%m-%d")


def _cfg_or_env(key: str, default: str = "") -> str:
    """Read env var first, falling back to config.<key>, stripped."""
    val = os.getenv(key)
    if val is not None and val.strip():
        return val.strip()
    try:
        import config as _cfg
        cval = getattr(_cfg, key, "")
        if cval is not None and str(cval).strip():
            return str(cval).strip()
    except Exception:
        pass
    return default


def _ensure_amazon_in_tag(url: str, tag: str = _AMZ_IN_TAG) -> str:
    """Ensure an amazon.in/dp/ URL carries tag=animeasthet06-21 (via catalog_policy)."""
    try:
        from catalog_policy import ensure_amazon_in_tag as _cp_tag
        return _cp_tag(url, tag=tag)
    except Exception:
        pass
    raw = str(url or "").strip()
    if not raw:
        return raw
    try:
        parsed = urllib.parse.urlsplit(raw)
        params = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        has_tag = any(k.lower() == "tag" and v for k, v in params)
        if not has_tag:
            params = [(k, v) for k, v in params if k.lower() != "tag"]
            params.append(("tag", tag))
        return urllib.parse.urlunsplit((
            parsed.scheme or "https",
            parsed.netloc,
            parsed.path,
            urllib.parse.urlencode(params),
            "",
        ))
    except Exception:
        return raw


def _sanitize_secret(text: str, secret: str) -> str:
    out = str(text or "")
    if secret:
        out = out.replace(secret, "***")
    return out[:200]


# ── 1. Hourly Cloudflare D1 → SQLite Edge Event Drain ────────────────────────

def drain_d1_events_to_sqlite(timeout_sec: int = 15, d1_adapter: Any = None) -> dict:
    """
    Pull new edge_events rows from Cloudflare D1 REST API into local SQLite
    site_events via edge_sync.fetch_d1_delta() (preserving meta.rows_read
    logging and 429 backoff), advancing bot_metadata['d1_drain_cursor'].
    """
    if d1_adapter is None:
        acct = _cfg_or_env("CF_ACCOUNT_ID")
        db_id = _cfg_or_env("CF_D1_DATABASE_ID")
        token = _cfg_or_env("CF_API_TOKEN")
        if not (acct and db_id and token):
            return {
                "ok": False,
                "skipped": True,
                "reason": "d1_not_configured",
                "imported": 0,
            }

    from database import get_metadata, import_d1_edge_events, set_metadata
    from edge_sync import fetch_d1_delta

    cursor = (get_metadata("d1_drain_cursor", "") or "").strip()
    try:
        cursor_id = max(0, int(get_metadata("d1_drain_cursor_id", "0") or 0))
    except (TypeError, ValueError):
        cursor_id = 0
    delta = fetch_d1_delta(
        cursor=cursor,
        cursor_id=cursor_id,
        d1_adapter=d1_adapter,
        timeout_sec=max(5, min(int(timeout_sec or 15), 45)),
        limit=200,
    )
    if not delta.get("ok"):
        return {
            "ok": False,
            "skipped": bool(delta.get("skipped")),
            "reason": str(delta.get("reason") or "d1_query_failed"),
            "error": str(delta.get("error") or ""),
            "imported": 0,
            "rows_read": int(delta.get("rows_read") or 0),
        }

    rows = delta.get("rows") or []
    rows_read = int(delta.get("rows_read") or 0)
    duration_ms = float(delta.get("duration_ms") or 0.0)
    if not rows:
        return {
            "ok": True,
            "imported": 0,
            "rows_read": rows_read,
            "duration_ms": duration_ms,
            "cursor": cursor,
            "cursor_id": cursor_id,
        }

    try:
        raw_res = import_d1_edge_events(rows)
    except Exception as exc:
        logger.warning(f"[AutoLoop] D1 import error — cursor NOT advanced: {exc}")
        return {
            "ok": False,
            "reason": "d1_import_error",
            "error": str(exc)[:160],
            "imported": 0,
            "rows_read": rows_read,
            "duration_ms": duration_ms,
            "cursor": cursor,
            "cursor_id": cursor_id,
        }

    if isinstance(raw_res, dict):
        imported = int(raw_res.get("inserted") or raw_res.get("imported") or 0)
        failed = int(raw_res.get("failed") or 0)
        if not raw_res.get("ok", True) or failed > 0:
            logger.warning(f"[AutoLoop] D1 partial import failure (failed={failed}) — cursor NOT advanced")
            return {
                "ok": False,
                "reason": "d1_import_partial_failure",
                "imported": imported,
                "failed": failed,
                "rows_read": rows_read,
                "duration_ms": duration_ms,
                "cursor": cursor,
                "cursor_id": cursor_id,
            }
    else:
        imported = int(raw_res or 0)
        if imported < 0:
            logger.warning("[AutoLoop] D1 import returned negative count — cursor NOT advanced")
            return {
                "ok": False,
                "reason": "d1_import_failed",
                "imported": 0,
                "rows_read": rows_read,
                "duration_ms": duration_ms,
                "cursor": cursor,
                "cursor_id": cursor_id,
            }

    new_cursor = str(delta.get("next_cursor_ts") or delta.get("cursor") or "").strip()
    try:
        new_cursor_id = max(0, int(delta.get("next_cursor_id") or 0))
    except (TypeError, ValueError):
        new_cursor_id = 0
    if new_cursor and (
        not cursor
        or new_cursor > cursor
        or (new_cursor == cursor and new_cursor_id > cursor_id)
    ):
        set_metadata("d1_drain_cursor", new_cursor)
        set_metadata("d1_drain_cursor_id", str(new_cursor_id))
        cursor = new_cursor
        cursor_id = new_cursor_id

    return {
        "ok": True,
        "imported": imported,
        "rows_read": rows_read,
        "duration_ms": duration_ms,
        "cursor": cursor,
        "cursor_id": cursor_id,
    }


# ── 2. Silent-When-Healthy 4-Platform Watchdog ───────────────────────────────

def _make_check(platform: str, name: str, status: str, detail: str) -> dict:
    norm = status if status in ("green", "amber", "red") else "amber"
    return {
        "platform": platform,
        "name": name,
        "status": norm,
        "detail": str(detail or "")[:160],
    }


def _probe_cf_endpoint(url: str, expect_code: int, header_check: str = "", loc_contains: str = "", name: str = "") -> dict:
    try:
        import requests
        resp = requests.get(url, allow_redirects=False, timeout=6)
    except Exception as exc:
        return _make_check("Cloudflare", name, "red", f"request error: {str(exc)[:80]}")

    if resp.status_code != expect_code:
        return _make_check("Cloudflare", name, "red", f"HTTP {resp.status_code} (expected {expect_code})")

    headers = {str(k).lower(): str(v) for k, v in (resp.headers or {}).items()}
    if header_check and not headers.get(header_check.lower()):
        return _make_check("Cloudflare", name, "amber", f"HTTP {expect_code}, missing {header_check}")

    if loc_contains:
        loc = headers.get("location", "")
        if loc_contains not in loc:
            return _make_check("Cloudflare", name, "red", f"bad Location ({loc[:60]})")

    extra = f" ({header_check} ok)" if header_check else (f" -> {loc_contains}" if loc_contains else "")
    return _make_check("Cloudflare", name, "green", f"HTTP {resp.status_code}{extra}")


def format_watchdog_message(report: dict) -> str:
    """Format a compact, readable plain-text scorecard for Telegram."""
    overall = str(report.get("status") or "amber").lower()
    badge = {"green": "🟢 GREEN", "amber": "🟡 AMBER", "red": "🔴 RED"}.get(overall, "🟡 AMBER")

    lines = [f"4-Platform Watchdog: {badge}"]
    checks = report.get("checks") or []
    grouped: dict[str, list[dict]] = {}
    for chk in checks:
        plat = str(chk.get("platform") or "Other")
        grouped.setdefault(plat, []).append(chk)

    for plat, items in grouped.items():
        if any(i.get("status") == "red" for i in items):
            p_icon = "🔴"
        elif any(i.get("status") == "amber" for i in items):
            p_icon = "🟡"
        else:
            p_icon = "🟢"
        summary_parts = [f"{i.get('name')}={i.get('detail')}" for i in items if i.get("status") != "green"]
        if summary_parts:
            lines.append(f"{p_icon} {plat}: " + "; ".join(summary_parts))
        else:
            lines.append(f"{p_icon} {plat}: {len(items)}/{len(items)} ok")

    issues = report.get("issues") or []
    if issues:
        lines.append("")
        lines.append("Issues:")
        for iss in issues[:6]:
            lines.append(f"• {iss}")
    return "\n".join(lines)


def run_4platform_watchdog(
    auto_notify: bool = True,
    notify_fn: Callable[[str], Any] | None = None,
    site_base: str = _DEFAULT_SITE_BASE,
) -> dict:
    """
    Probe Cloudflare Pages, Render, InstaBox, and Telegram with bounded timeouts.
    When auto_notify=True, stays 100% SILENT if status == 'green'.
    """
    base = site_base.rstrip("/")
    checks: list[dict] = []

    # 1. Cloudflare Pages (bounded <= 6s each, run concurrently)
    cf_specs = [
        (f"{base}/", 200, "", "", "home"),
        (f"{base}/deals/keychains", 200, "Content-Security-Policy", "", "keychains_csp"),
        (f"{base}/r/dp_B0G3PDDZ7P", 302, "X-Route-Source", "", "r_redirect"),
        (f"{base}/r/dp_B0G3PDDZ7P?m=earnkaro", 302, "", "fktr.in/9VWVvVb", "r_earnkaro"),
        (f"{base}/r/dp_B0G3PDDZ7P?m=grabcash", 302, "", "grbcsh.in/f3louxs", "r_grabcash"),
    ]
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futs = [pool.submit(_probe_cf_endpoint, *spec) for spec in cf_specs]
        for fut in futs:
            try:
                checks.append(fut.result(timeout=7))
            except Exception as exc:
                checks.append(_make_check("Cloudflare", "probe", "red", str(exc)[:80]))

    # 2. Render health metrics
    try:
        from crash_protection import get_memory_mb
        mem_mb = float(get_memory_mb())
        mem_status = "green" if mem_mb < 350.0 else ("amber" if mem_mb <= 420.0 else "red")
        checks.append(_make_check("Render", "memory_mb", mem_status, f"{mem_mb:.1f} MB"))
    except Exception as exc:
        checks.append(_make_check("Render", "memory_mb", "amber", f"unavailable: {str(exc)[:60]}"))

    try:
        from database import get_queue_counts
        q = get_queue_counts() or {}
        if isinstance(q, dict):
            q_total = int(q.get("total") if q.get("total") is not None else sum(int(v) for v in q.values() if isinstance(v, (int, float))))
        else:
            q_total = 0
        checks.append(_make_check("Render", "queue_total", "green" if q_total > 0 else "amber", f"{q_total} queued"))
    except Exception as exc:
        checks.append(_make_check("Render", "queue_total", "amber", f"unavailable: {str(exc)[:60]}"))

    try:
        from database import list_pending_enrich_codes
        enrich_cnt = len(list_pending_enrich_codes(limit=100) or [])
        checks.append(_make_check("Render", "enrich_queue", "green" if enrich_cnt < 25 else "amber", f"{enrich_cnt} pending"))
    except Exception as exc:
        checks.append(_make_check("Render", "enrich_queue", "amber", f"unavailable: {str(exc)[:60]}"))

    try:
        from database import get_site_monitoring_stats
        mon = get_site_monitoring_stats(24) or {}
        oos_cnt = len(mon.get("top_oos_codes") or [])
        checks.append(_make_check("Render", "top_oos_codes", "green" if oos_cnt == 0 else "amber", f"{oos_cnt} OOS codes"))
    except Exception as exc:
        checks.append(_make_check("Render", "top_oos_codes", "amber", f"unavailable: {str(exc)[:60]}"))

    # 3. InstaBox status & GitHub sync flag
    try:
        from instabox_bridge import get_machine_status
        ib = get_machine_status() or {}
        if ib.get("ok"):
            state = str(ib.get("state") or "ok")
            checks.append(_make_check("InstaBox", "machine", "green", f"state={state}"))
        else:
            checks.append(_make_check("InstaBox", "machine", "amber", str(ib.get("error") or "unreachable")[:80]))
    except Exception as exc:
        checks.append(_make_check("InstaBox", "machine", "amber", str(exc)[:80]))

    gh_ok = bool(_cfg_or_env("GITHUB_SYNC_TOKEN"))
    checks.append(_make_check("InstaBox", "github_sync_token", "green" if gh_ok else "amber", "set" if gh_ok else "unset"))

    # 4. Telegram pending candidates & drop broadcasts
    try:
        from database import _get_conn
        with _get_conn() as conn:
            row = conn.execute("SELECT COUNT(*) FROM deal_candidates WHERE status = 'pending'").fetchone()
            pend_cnt = int(row[0]) if row else 0
        checks.append(_make_check("Telegram", "pending_candidates", "green" if pend_cnt < 10 else "amber", f"{pend_cnt} pending"))
    except Exception as exc:
        checks.append(_make_check("Telegram", "pending_candidates", "amber", f"unavailable: {str(exc)[:60]}"))

    try:
        from database import count_drop_broadcasts_today_ist
        bcast_cnt = int(count_drop_broadcasts_today_ist() or 0)
        checks.append(_make_check("Telegram", "drop_broadcasts_today", "green", f"{bcast_cnt}/{_MAX_DROP_BROADCASTS_PER_DAY}"))
    except Exception as exc:
        checks.append(_make_check("Telegram", "drop_broadcasts_today", "amber", f"unavailable: {str(exc)[:60]}"))

    statuses = [c["status"] for c in checks]
    if "red" in statuses:
        overall = "red"
    elif "amber" in statuses:
        overall = "amber"
    else:
        overall = "green"

    issues = [
        f"{c['platform']}/{c['name']}: {c['detail']}"
        for c in checks
        if c["status"] != "green"
    ]
    media_health = _load_media_health_summary()
    report = {
        "status": overall,
        "checks": checks,
        "issues": issues,
        "media_health": media_health,
    }
    report["summary_text"] = format_watchdog_message(report)

    if auto_notify and overall in ("amber", "red"):
        try:
            if notify_fn is not None:
                notify_fn(report["summary_text"])
            else:
                from telegram_bot import notify_admin
                notify_admin(report["summary_text"], parse_mode=None)
        except Exception as exc:
            logger.warning(f"[AutoLoop] Watchdog notify failed: {exc}")

    return report


# ── 3. Daily Price Drop Broadcaster (Max 3/day IST, 72h Dedup) ───────────────

def _build_drop_caption(item: dict, site_base: str) -> str:
    code = str(item.get("code") or "").strip()
    raw_title = str(item.get("title") or code).strip()
    if len(raw_title) > 95:
        raw_title = raw_title[:92].rstrip() + "..."
    title_esc = html.escape(raw_title)

    price = float(item.get("last_price") or 0)
    prev_price = float(item.get("prev_price") or 0)
    drop_pct = float(item.get("drop_pct") or 0)
    link = f"{site_base.rstrip('/')}/r/{urllib.parse.quote(code, safe='')}"

    return (
        f"🔥 <b>Price Drop (-{drop_pct:.0f}%)</b>\n"
        f"{title_esc}\n"
        f"<b>₹{price:,.0f}</b>  <s>MRP ₹{prev_price:,.0f}</s>\n"
        f"🛒 <a href=\"{html.escape(link, quote=True)}\">{html.escape(link)}</a>\n"
        f"<i>UPI &amp; COD available on Amazon.in · Verified live price</i>"
    )


def broadcast_daily_price_drops(
    bot_token: str | None = None,
    site_base: str = _DEFAULT_SITE_BASE,
) -> dict:
    """
    Post up to 3 verified >=20% price drops/day (72h dedup) to TELEGRAM_PUBLIC_CHANNEL_ID.
    Returns captions cleanly without error when channel ID is unset.
    """
    from database import (
        count_drop_broadcasts_today_ist,
        list_eligible_price_drops,
        mark_drop_broadcasted,
    )

    already = int(count_drop_broadcasts_today_ist() or 0)
    remaining = max(0, _MAX_DROP_BROADCASTS_PER_DAY - already)
    if remaining <= 0:
        return {"ok": True, "skipped": True, "reason": "daily_cap_reached", "posted": 0, "captions": []}

    drops = list_eligible_price_drops(min_drop_pct=20.0, dedup_hours=72, limit=remaining) or []
    captions = [_build_drop_caption(d, site_base) for d in drops]

    channel_id = _cfg_or_env("TELEGRAM_PUBLIC_CHANNEL_ID")
    if not channel_id:
        return {
            "ok": True,
            "skipped": True,
            "reason": "channel_not_configured",
            "posted": 0,
            "captions": captions,
        }

    token = (bot_token if bot_token is not None else _cfg_or_env("TELEGRAM_BOT_TOKEN")).strip()
    if not token:
        return {
            "ok": False,
            "skipped": True,
            "reason": "bot_token_not_configured",
            "posted": 0,
            "captions": captions,
        }

    posted = 0
    tg_url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        import requests
    except ImportError as exc:
        return {
            "ok": False,
            "skipped": True,
            "reason": "requests_unavailable",
            "error": str(exc),
            "posted": 0,
            "captions": captions,
        }
    for item, caption in zip(drops, captions):
        code = str(item.get("code") or "").strip()
        try:
            resp = requests.post(
                tg_url,
                json={
                    "chat_id": channel_id,
                    "text": caption,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": False,
                },
                timeout=10,
            )
            if 200 <= resp.status_code < 300:
                mark_drop_broadcasted(
                    code=code,
                    drop_pct=float(item.get("drop_pct") or 0),
                    price=float(item.get("last_price") or 0),
                )
                posted += 1
            else:
                logger.warning(f"[AutoLoop] Drop broadcast HTTP {resp.status_code} for {code}")
        except Exception as exc:
            safe_err = _sanitize_secret(str(exc), token)
            logger.warning(f"[AutoLoop] Drop broadcast failed for {code}: {safe_err}")

    return {"ok": True, "posted": posted, "captions": captions}


# ── 4. Guardrailed Autonomous OOS Replacement ────────────────────────────────

def auto_approve_safe_replacement(
    payload: dict,
    push_kv_fn: Callable[[str, str, str], dict] | None = None,
) -> dict:
    """
    Auto-swap an OOS tracked_links row strictly when ALL guardrails pass:
      1. replaces_code matches ^dp_[A-Z0-9]{10}$ and is not excluded
      2. target_url starts with https://www.amazon.in/dp/ or https://amazon.in/dp/
         (ensures tag=animeasthet06-21)
      3. image_url starts with https://m.media-amazon.com/
      4. last_price numeric and strictly inside 49.0 <= price <= 2500.0 (INR)
      5. Max 3 auto-swaps per IST day (bot_metadata['auto_swaps_YYYY-MM-DD'])
    """
    if not isinstance(payload, dict):
        return {"ok": False, "auto_swapped": False, "reason": "invalid_payload"}

    replaces_code = str(payload.get("replaces_code") or "").strip()
    if not replaces_code or not _DP_CODE_RE.fullmatch(replaces_code):
        return {"ok": False, "auto_swapped": False, "reason": "invalid_replaces_code"}

    excluded = set(EXCLUDED_LEGACY_CODES)

    new_code = str(payload.get("code") or replaces_code).strip()
    if replaces_code in excluded or new_code in excluded:
        return {"ok": False, "auto_swapped": False, "reason": "excluded_legacy_code"}

    raw_url = str(payload.get("target_url") or "").strip()
    low_url = raw_url.lower()
    if not (
        low_url.startswith("https://www.amazon.in/dp/")
        or low_url.startswith("https://amazon.in/dp/")
    ):
        return {"ok": False, "auto_swapped": False, "reason": "target_url_must_be_amazon_in_dp"}

    image_url = str(payload.get("image_url") or "").strip()
    if not image_url.lower().startswith("https://m.media-amazon.com/"):
        return {"ok": False, "auto_swapped": False, "reason": "image_url_must_be_amazon_cdn"}

    currency = str(payload.get("price_currency") or "INR").strip().upper()
    if currency != "INR":
        return {"ok": False, "auto_swapped": False, "reason": f"currency_not_inr:{currency}"}

    raw_price = payload.get("last_price")
    if raw_price in (None, ""):
        return {"ok": False, "auto_swapped": False, "reason": "missing_last_price"}
    try:
        price = float(raw_price)
    except (TypeError, ValueError):
        return {"ok": False, "auto_swapped": False, "reason": "invalid_last_price"}

    if not (_MIN_AUTO_SWAP_PRICE_INR <= price <= _MAX_AUTO_SWAP_PRICE_INR):
        return {"ok": False, "auto_swapped": False, "reason": f"price_out_of_range:{price:.2f}"}

    from database import _get_conn, get_metadata, is_auto_frozen, record_swap_audit, set_metadata

    if is_auto_frozen():
        return {"ok": False, "auto_swapped": False, "reason": "auto_freeze_active"}

    cap_key = f"auto_swaps_{_today_ist_str()}"
    with _DAILY_CAP_LOCK:
        try:
            used_today = int((get_metadata(cap_key, "0") or "0").strip() or "0")
        except ValueError:
            used_today = 0
        if used_today >= _MAX_AUTO_SWAPS_PER_DAY:
            return {"ok": False, "auto_swapped": False, "reason": "daily_auto_swap_cap_reached"}

    norm_url = _ensure_amazon_in_tag(raw_url, _AMZ_IN_TAG)
    new_title = str(payload.get("title") or "Anime Merch").strip()[:200]
    new_anime = str(payload.get("anime_name") or "").strip()[:100]
    now_iso = _now_utc_naive_iso()

    old_url = ""
    old_title = ""
    old_price = None
    old_image_url = ""
    old_price_currency = ""
    old_price_updated_at = ""
    old_is_healed = 0
    old_prev_price = None

    with _get_conn() as conn:
        existing = conn.execute(
            """
            SELECT target_url, title, last_price, anime_name,
                   image_url, price_currency, price_updated_at, is_healed, prev_price
            FROM tracked_links WHERE code = ?
            """,
            (replaces_code,),
        ).fetchone()
        if existing:
            old_url = str(existing[0] or "")
            old_title = str(existing[1] or "")
            old_price = float(existing[2]) if existing[2] is not None else None
            keep_anime = new_anime or str(existing[3] or "Anime")
            old_image_url = str(existing[4] or "")
            old_price_currency = str(existing[5] or "")
            old_price_updated_at = str(existing[6] or "")
            old_is_healed = int(existing[7] or 0)
            old_prev_price = float(existing[8]) if existing[8] is not None else None
            conn.execute(
                """
                UPDATE tracked_links
                SET target_url = ?, title = ?, anime_name = ?, image_url = ?,
                    last_price = ?, price_currency = 'INR', price_updated_at = ?,
                    is_healed = 1, heal_count = COALESCE(heal_count, 0) + 1,
                    last_checked_at = ?
                WHERE code = ?
                """,
                (norm_url, new_title, keep_anime, image_url, price, now_iso, now_iso, replaces_code),
            )
        else:
            conn.execute(
                """
                INSERT INTO tracked_links
                    (code, target_url, anime_name, title, image_url, last_price,
                     price_currency, price_updated_at, is_healed, heal_count, last_checked_at)
                VALUES (?, ?, ?, ?, ?, ?, 'INR', ?, 1, 1, ?)
                """,
                (replaces_code, norm_url, new_anime or "Anime", new_title, image_url, price, now_iso, now_iso),
            )

    kv_pushed = False
    if callable(push_kv_fn):
        try:
            kv_res = push_kv_fn(replaces_code, norm_url, "amazon_in")
            kv_pushed = bool(isinstance(kv_res, dict) and kv_res.get("ok"))
        except Exception as exc:
            logger.warning(f"[AutoLoop] push_kv_fn failed for {replaces_code}: {exc}")

    try:
        aid = record_swap_audit(
            replaces_code=replaces_code,
            new_code=new_code,
            old_url=old_url,
            old_title=old_title,
            old_price=old_price,
            new_url=norm_url,
            new_title=new_title,
            new_price=price,
            kv_pushed=1 if kv_pushed else 0,
            old_image_url=old_image_url,
            old_price_currency=old_price_currency,
            old_price_updated_at=old_price_updated_at,
            old_is_healed=old_is_healed,
            old_prev_price=old_prev_price,
        )
    except TypeError:
        aid = record_swap_audit(
            replaces_code=replaces_code,
            new_code=new_code,
            old_url=old_url,
            old_title=old_title,
            old_price=old_price,
            new_url=norm_url,
            new_title=new_title,
            new_price=price,
            kv_pushed=1 if kv_pushed else 0,
        )
    set_metadata(cap_key, str(used_today + 1))

    return {
        "ok": True,
        "auto_swapped": True,
        "audit_id": aid,
        "replaces_code": replaces_code,
        "kv_pushed": kv_pushed,
        "new_price": price,
        "new_title": new_title,
        "old_title": old_title,
        "old_price": old_price,
    }


# ── Pass 28 Loops (#1, #2, #3, #5, #6, #7, #8 + Incident Freeze) ─────────────

def _cfg_bool(key: str, default: bool = False) -> bool:
    raw = os.getenv(key)
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("true", "1", "yes", "on")
    try:
        import config as _cfg
        return bool(getattr(_cfg, key, default))
    except Exception:
        return default


def _is_frozen() -> bool:
    try:
        from database import is_auto_frozen
        return bool(is_auto_frozen())
    except Exception:
        return False


def _notify_safe(text: str, notify_fn: Callable[[str], Any] | None = None, reply_markup: Any = None, parse_mode: str | None = None) -> None:
    try:
        if notify_fn is not None:
            notify_fn(text)
            return
        from telegram_bot import notify_admin
        notify_admin(text, parse_mode=parse_mode, reply_markup=reply_markup)
    except Exception as exc:
        logger.warning(f"[AutoLoop] Notify failed: {exc}")


# ── #3 Pre-Click Pin -> KV Mirror ────────────────────────────────────────────

def run_pin_preclick_mirror(
    code: str,
    target_url: str,
    merchant: str = "amazon_in",
) -> dict:
    """
    Verify a newly published dp_* pin destination via catalog_policy and
    mirror it to Cloudflare DEAL_ROUTES KV before the first buyer click.
    """
    if not _cfg_bool("PIN_PRECLICK_MIRROR_ENABLED", True):
        return {"ok": False, "skipped": True, "reason": "pin_preclick_mirror_disabled"}
    if _is_frozen():
        return {"ok": False, "skipped": True, "reason": "auto_frozen"}

    clean_code = str(code or "").strip()
    clean_url = str(target_url or "").strip()
    clean_merchant = str(merchant or "amazon_in").strip().lower()[:32] or "amazon_in"

    from catalog_policy import (
        TAG_IN,
        ensure_amazon_in_tag,
        is_trusted_redirect_url,
        is_valid_dp_code,
    )

    if not is_valid_dp_code(clean_code):
        return {"ok": False, "skipped": False, "reason": "invalid_dp_code"}
    if not is_trusted_redirect_url(clean_url):
        return {"ok": False, "skipped": False, "reason": "untrusted_target_url"}

    if "amazon.in" in clean_url.lower():
        clean_url = ensure_amazon_in_tag(clean_url, tag=TAG_IN)

    from edge_sync import mirror_verified_pin_to_kv
    res = mirror_verified_pin_to_kv(clean_code, clean_url, merchant=clean_merchant)
    if isinstance(res, dict):
        res.setdefault("code", clean_code)
        res.setdefault("target_url", clean_url)
        return res
    return {"ok": bool(res), "code": clean_code, "target_url": clean_url}


# ── #5 Multi-Hop Tag Auditor & 2-Strike Partner Circuit-Breaker ──────────────

def run_multihop_tag_audit(
    site_base: str = _DEFAULT_SITE_BASE,
    sample_code: str = "dp_B0G3PDDZ7P",
    notify_fn: Callable[[str], Any] | None = None,
) -> dict:
    """
    Audit Amazon.in edge route, fktr.in/9VWVvVb (earnkaro/flipkart), grbcsh.in/f3louxs
    (grabcash), and CF CSP/HSTS headers. Trips KV partner circuit-breaker strictly
    after 2 consecutive real failures and auto-re-enables when the probe recovers.
    """
    from catalog_policy import PARTNER_URLS, TAG_IN, should_trip_partner_breaker
    from database import record_partner_probe, set_partner_disabled_flag
    from edge_sync import audit_redirect_hops, set_partner_state

    base = (site_base or _DEFAULT_SITE_BASE).rstrip("/")
    results: dict[str, dict] = {}
    tripped: list[str] = []
    recovered: list[str] = []

    # 1. CF Security headers check (CSP / HSTS)
    headers_ok = True
    try:
        import requests
        hr = requests.get(f"{base}/deals/keychains", timeout=8)
        hlow = {str(k).lower(): str(v) for k, v in (hr.headers or {}).items()}
        has_csp = bool(hlow.get("content-security-policy"))
        has_hsts = bool(hlow.get("strict-transport-security"))
        headers_ok = (hr.status_code == 200) and has_csp
        results["cf_headers"] = {
            "ok": headers_ok,
            "status": hr.status_code,
            "csp": has_csp,
            "hsts": has_hsts,
        }
    except Exception as exc:
        headers_ok = False
        results["cf_headers"] = {"ok": False, "error": str(exc)[:120]}

    # 2. Multi-hop affiliate redirect probes
    probe_specs = [
        ("amazon_in", f"{base}/r/{urllib.parse.quote(sample_code, safe='')}", TAG_IN, "amazon.in"),
        ("earnkaro", PARTNER_URLS.get("earnkaro", "https://fktr.in/9VWVvVb"), "", "fktr.in"),
        ("grabcash", PARTNER_URLS.get("grabcash", "https://grbcsh.in/f3louxs"), "", "grbcsh.in"),
    ]

    for partner, probe_url, exp_tag, exp_host in probe_specs:
        probe = audit_redirect_hops(probe_url, expected_tag=exp_tag, expected_host=exp_host) or {}
        p_ok = bool(probe.get("ok"))
        p_soft = bool(probe.get("soft_error"))
        p_err = str(probe.get("error") or probe.get("warning") or probe.get("reason") or "")[:160]
        results[partner] = probe

        if partner == "amazon_in":
            continue

        st = record_partner_probe(partner, p_ok, error=p_err, is_soft_error=p_soft) or {}
        fail_cnt = int(st.get("fail_count") or 0)
        was_disabled = bool(st.get("disabled_in_kv"))
        should_trip = bool(st.get("should_trip")) or should_trip_partner_breaker(fail_cnt, is_soft_error=p_soft)

        if not p_ok and not p_soft and should_trip and not was_disabled:
            kv_res = set_partner_state(partner, False, reason=p_err or "2_strike_probe_fail")
            set_partner_disabled_flag(partner, True)
            tripped.append(partner)
            _notify_safe(
                f"Circuit-Breaker TRIPPED: partner '{partner}' disabled in CF KV "
                f"after {fail_cnt} consecutive failures ({p_err or 'probe failed'}). "
                f"KV: {'ok' if isinstance(kv_res, dict) and kv_res.get('ok') else 'skipped'}.",
                notify_fn=notify_fn,
            )
        elif p_ok and was_disabled:
            kv_res = set_partner_state(partner, True, reason="probe_recovered")
            set_partner_disabled_flag(partner, False)
            recovered.append(partner)
            _notify_safe(
                f"Circuit-Breaker RECOVERED: partner '{partner}' re-enabled in CF KV "
                f"(KV: {'ok' if isinstance(kv_res, dict) and kv_res.get('ok') else 'skipped'}).",
                notify_fn=notify_fn,
            )

    all_ok = headers_ok and all(
        bool(v.get("ok")) or bool(v.get("soft_error"))
        for k, v in results.items()
        if k in ("amazon_in", "earnkaro", "grabcash")
    )
    return {
        "ok": all_ok,
        "headers_ok": headers_ok,
        "probes": results,
        "tripped": tripped,
        "recovered": recovered,
    }


# ── #6 3-Strike 72h Dead SKU Archive -> 302 Category Fallback ────────────────

def run_3strike_archive_sweep(
    site_base: str = _DEFAULT_SITE_BASE,
    limit: int = 10,
    notify_fn: Callable[[str], Any] | None = None,
) -> dict:
    """
    Archive SKUs with >=3 consecutive real dead strikes over >=72h to a 302
    category fallback URL in CF KV + mark archived in SQLite. Never uses 301.
    """
    if not _cfg_bool("ARCHIVE_3STRIKE_ENABLED", True):
        return {"ok": False, "skipped": True, "reason": "archive_3strike_disabled", "archived": 0}
    if _is_frozen():
        return {"ok": False, "skipped": True, "reason": "auto_frozen", "archived": 0}

    from catalog_policy import category_fallback_path, infer_merch_category
    from database import archive_dead_sku, list_3strike_archive_candidates
    from edge_sync import push_single_kv_route

    base = (site_base or _DEFAULT_SITE_BASE).rstrip("/")
    candidates = list_3strike_archive_candidates(limit=max(1, min(int(limit or 10), 50))) or []
    archived_items: list[dict] = []

    for row in candidates:
        if not isinstance(row, dict):
            continue
        code = str(row.get("code") or "").strip()
        if not code:
            continue
        cat = str(row.get("category") or "").strip() or infer_merch_category(str(row.get("title") or ""))
        fb_path = category_fallback_path(cat)
        archive_url = f"{base}{fb_path}"
        kv_res = push_single_kv_route(code, archive_url, merchant="archive")
        kv_ok = bool(isinstance(kv_res, dict) and kv_res.get("ok"))
        archive_dead_sku(code, archive_url)
        archived_items.append({"code": code, "archive_url": archive_url, "kv_ok": kv_ok})

    if archived_items:
        sample = ", ".join(it["code"] for it in archived_items[:5])
        _notify_safe(
            f"3-Strike Archive: {len(archived_items)} dead SKU(s) routed 302 -> category fallback ({sample}).",
            notify_fn=notify_fn,
        )

    return {"ok": True, "archived": len(archived_items), "items": archived_items}


# ── #1 14d Store-Winner Routing (Advisory-First) ─────────────────────────────

def run_store_winner_check(notify_fn: Callable[[str], Any] | None = None) -> dict:
    """
    Evaluate 14-day click shares per category via catalog_policy.evaluate_store_winner().
    Advisory only by default. Auto-flips KV __store:<cat> ONLY when
    config.AUTO_STORE_WINNER_ENABLED is True, auto_eligible is True, and not frozen.
    """
    from catalog_policy import evaluate_store_winner
    from database import get_store_click_shares_14d
    from edge_sync import set_category_primary_store

    stats_14d = get_store_click_shares_14d() or {}
    winners = evaluate_store_winner(stats_14d) or {}
    auto_on = _cfg_bool("AUTO_STORE_WINNER_ENABLED", False)
    frozen = _is_frozen()
    flipped: dict[str, str] = {}

    if auto_on and not frozen:
        for cat, info in winners.items():
            if not isinstance(info, dict):
                continue
            if info.get("auto_eligible") and info.get("winner"):
                st_name = str(info["winner"]).strip().lower()
                res = set_category_primary_store(cat, st_name)
                if isinstance(res, dict) and res.get("ok"):
                    flipped[cat] = st_name
        if flipped:
            summary = ", ".join(f"{k}->{v}" for k, v in flipped.items())
            _notify_safe(f"Store-Winner Auto-Flip: {summary}", notify_fn=notify_fn)

    return {
        "ok": True,
        "mode": "auto" if (auto_on and not frozen) else "advisory",
        "stats_14d": stats_14d,
        "winners": winners,
        "flipped": flipped,
    }


# ── #7 Weekly Backlink Health Probe ──────────────────────────────────────────

def _collect_recent_backlink_urls(limit: int = 12) -> list[tuple[str, str]]:
    """Sample recent uploaded social/backlink URLs across active SQLite tables."""
    from database import _get_conn
    cap = max(1, min(int(limit or 12), 40))
    samples: list[tuple[str, str]] = []
    seen: set[str] = set()
    sources = [
        ("mastodon", "SELECT post_url FROM mastodon_posts WHERE post_url LIKE 'https://%' ORDER BY id DESC LIMIT 4"),
        ("pixelfed", "SELECT post_url FROM pixelfed_posts WHERE post_url LIKE 'https://%' ORDER BY id DESC LIMIT 3"),
        ("tumblr", "SELECT post_url FROM tumblr_posts WHERE post_url LIKE 'https://%' ORDER BY id DESC LIMIT 3"),
        ("diigo", "SELECT post_url FROM diigo_posts WHERE post_url LIKE 'https://%' ORDER BY id DESC LIMIT 3"),
        ("nostr", "SELECT post_url FROM nostr_posts WHERE post_url LIKE 'https://%' ORDER BY id DESC LIMIT 3"),
        ("ledger", "SELECT platform, target_url FROM backlink_ledger WHERE target_url LIKE 'https://%' ORDER BY id DESC LIMIT 6"),
    ]
    with _get_conn() as conn:
        for plat, sql in sources:
            if len(samples) >= cap:
                break
            try:
                rows = conn.execute(sql).fetchall()
            except Exception:
                continue
            for r in rows:
                if plat == "ledger":
                    p_name = str(r[0] or "backlink").strip().lower()[:32]
                    u = str(r[1] or "").strip()
                else:
                    p_name = plat
                    u = str(r[0] or "").strip()
                if u and u not in seen:
                    seen.add(u)
                    samples.append((p_name, u))
                    if len(samples) >= cap:
                        break
    return samples


def run_weekly_backlink_health(limit: int = 12) -> dict:
    """
    Sample recent uploaded backlink URLs across active social tables, probe via
    HTTP HEAD (GET fallback on 403/405), record results, and return summary.
    """
    import requests
    from database import get_backlink_health_summary, record_backlink_probe

    samples = _collect_recent_backlink_urls(limit=limit)
    probed = 0
    for plat, url in samples:
        status = 0
        healthy = False
        try:
            resp = requests.head(url, allow_redirects=True, timeout=8, headers={"User-Agent": "Animanoizing-BacklinkCheck/1.0"})
            status = int(resp.status_code)
            if status in (403, 405, 400):
                rg = requests.get(url, allow_redirects=True, timeout=8, stream=True, headers={"User-Agent": "Animanoizing-BacklinkCheck/1.0"})
                status = int(rg.status_code)
                rg.close()
            healthy = 200 <= status < 400
        except Exception:
            status = 0
            healthy = False
        try:
            record_backlink_probe(plat, url, status, 1 if healthy else 0)
            probed += 1
        except Exception:
            pass

    summary = get_backlink_health_summary(days=14) or {"total": 0, "healthy": 0, "broken": 0, "by_platform": {}}
    summary["probed"] = probed
    summary["ok"] = True
    return summary


# ── Live Flags Aggregator for GET /api/live_flags ────────────────────────────

def compute_live_flags() -> dict:
    """
    Aggregate real, non-sensitive live flags strictly from SQLite + catalog_policy:
    low30d_codes, restock_codes, coupons, store_winners, disabled_partners,
    spotlight_code, bundle_drops, auto_freeze. Zero fake data.
    """
    low30d_codes: list[str] = []
    restock_codes: list[str] = []
    coupons: dict[str, str] = {}
    store_winners: dict[str, str] = {}
    disabled_partners: list[str] = []
    spotlight_code: str | None = None
    bundle_drops: list[str] = []
    auto_freeze = False

    try:
        from database import get_live_badge_codes
        badges = get_live_badge_codes() or {}
        low30d_codes = list(badges.get("low30d_codes") or [])
        restock_codes = list(badges.get("restock_codes") or [])
        coupons = dict(badges.get("coupons") or {})
    except Exception:
        pass

    try:
        from database import get_disabled_partners
        disabled_partners = list(get_disabled_partners() or [])
    except Exception:
        pass

    try:
        auto_freeze = _is_frozen()
    except Exception:
        auto_freeze = False

    try:
        from catalog_policy import COMBO_BUNDLES, compute_bundle_totals, evaluate_store_winner
        from database import _get_conn, get_store_click_shares_14d

        raw_shares = get_store_click_shares_14d() or {}
        ev = evaluate_store_winner(raw_shares) or {}
        for cat, info in ev.items():
            if isinstance(info, dict) and info.get("winner"):
                store_winners[str(cat)] = str(info["winner"])

        price_map: dict[str, dict] = {}
        with _get_conn() as conn:
            rows = conn.execute(
                "SELECT code, title, anime_name, last_price, prev_price FROM tracked_links WHERE last_price > 0"
            ).fetchall()
        for code, title, anime, last_p, prev_p in rows:
            price_map[str(code)] = {
                "code": str(code),
                "title": str(title or ""),
                "anime_name": str(anime or ""),
                "last_price": float(last_p),
                "prev_price": float(prev_p) if prev_p not in (None, "") else None,
            }
        totals = compute_bundle_totals(COMBO_BUNDLES, price_map) or []
        if isinstance(totals, dict):
            for bid, binfo in totals.items():
                if isinstance(binfo, dict) and binfo.get("is_drop"):
                    bundle_drops.append(str(bid))
        else:
            for binfo in totals:
                if isinstance(binfo, dict) and binfo.get("is_drop") and binfo.get("id"):
                    bundle_drops.append(str(binfo["id"]))
    except Exception:
        pass

    try:
        from catalog_policy import pick_trending_spotlight
        from database import _get_conn, get_top_clicked_series_and_categories
        sc = get_top_clicked_series_and_categories(7, limit=6) or {}
        trending = [str(s[0]) for s in (sc.get("series") or []) if isinstance(s, (list, tuple)) and s[0]]
        if trending:
            with _get_conn() as conn:
                c_rows = conn.execute(
                    "SELECT code, anime_name, title, last_price FROM tracked_links WHERE code LIKE 'dp_%' AND last_price > 0"
                ).fetchall()
            cands = [
                {"code": str(r[0]), "anime_name": str(r[1] or ""), "title": str(r[2] or ""), "last_price": float(r[3])}
                for r in c_rows
            ]
            picked = pick_trending_spotlight(trending, cands, {})
            if isinstance(picked, dict) and picked.get("code"):
                spotlight_code = str(picked["code"])
            elif isinstance(picked, str) and picked:
                spotlight_code = picked
    except Exception:
        spotlight_code = None

    amazon_approved = False
    sparklines: dict[str, dict] = {}
    price_gaps: list[dict] = []
    watch_bot_username = (os.getenv("TELEGRAM_BOT_USERNAME") or "").strip().lstrip("@")
    try:
        from catalog_policy import amazon_price_tracking_approved
        amazon_approved = bool(amazon_price_tracking_approved())
    except Exception:
        amazon_approved = False

    try:
        from database import _get_conn
        from price_intel import (
            SqlitePriceStore,
            find_cross_store_gaps,
            get_sparkline_payload,
            is_amazon_merchant,
        )
        p_store = SqlitePriceStore(_get_conn)
        price_gaps = list(find_cross_store_gaps(p_store) or [])
        with _get_conn() as conn:
            try:
                hist_rows = conn.execute(
                    "SELECT DISTINCT code, COALESCE(merchant, 'amazon_in') FROM sku_price_history LIMIT 60"
                ).fetchall()
            except Exception as exc:
                logger.warning(f"[AutoLoop] sku_price_history query failed: {exc}")
                hist_rows = []
        for sku_id, merch in hist_rows:
            s_id = str(sku_id or "").strip()
            m_id = str(merch or "amazon_in").strip().lower()
            if not s_id:
                continue
            if is_amazon_merchant(m_id) and not amazon_approved:
                continue
            payload = get_sparkline_payload(p_store, s_id, merchant=m_id, days=30, approved=amazon_approved)
            if isinstance(payload, dict) and payload.get("enabled") and payload.get("points"):
                sparklines[s_id] = payload
    except Exception:
        pass

    return {
        "ok": True,
        "low30d_codes": low30d_codes,
        "restock_codes": restock_codes,
        "coupons": coupons,
        "store_winners": store_winners,
        "disabled_partners": disabled_partners,
        "spotlight_code": spotlight_code,
        "bundle_drops": bundle_drops,
        "auto_freeze": auto_freeze,
        "amazon_price_tracking_approved": amazon_approved,
        "sparklines": sparklines,
        "price_gaps": price_gaps,
        "watch_bot_username": watch_bot_username,
    }


# ── Incident Freeze Guard & Auto-Rollback ────────────────────────────────────

def check_incident_freeze_guard(
    failed_edge_checks: int = 0,
    drop_pct_2h: float | None = None,
    notify_fn: Callable[[str], Any] | None = None,
) -> dict:
    """
    Trip auto-freeze when edge failures >= 3 or 2h click drop > 70%.
    Rolls back recent swap batch in SQLite + CF KV and alerts Telegram once.
    """
    from catalog_policy import should_trip_incident_freeze
    if not should_trip_incident_freeze(int(failed_edge_checks or 0), drop_pct_2h=drop_pct_2h):
        return {"ok": True, "frozen": _is_frozen(), "tripped": False, "rolled_back": 0}

    from database import get_recent_swap_audits, revert_swap_audit, set_auto_freeze
    from edge_sync import push_single_kv_route

    already_frozen = _is_frozen()
    reason = f"edge_fails={failed_edge_checks},drop_2h={drop_pct_2h}"
    set_auto_freeze(True, reason=reason)

    rolled_back = 0
    recent = get_recent_swap_audits(hours=2) or []
    for row in recent:
        if not isinstance(row, dict) or row.get("reverted"):
            continue
        aid = row.get("id")
        if aid is None:
            continue
        rev = revert_swap_audit(int(aid)) or {}
        if rev.get("ok"):
            rolled_back += 1
            rc = str(rev.get("replaces_code") or "")
            ru = str(rev.get("restored_url") or "")
            if rc and ru:
                try:
                    push_single_kv_route(rc, ru, merchant="amazon_in")
                except Exception:
                    pass

    if not already_frozen:
        _notify_safe(
            f"INCIDENT FREEZE ENABLED ({reason}). Rolled back {rolled_back} recent swap(s). "
            "Tap /hub -> Resume Automation (p28:res) after verifying.",
            notify_fn=notify_fn,
        )

    return {"ok": True, "frozen": True, "tripped": True, "rolled_back": rolled_back, "reason": reason}


# ── #8 Monday 09:00 IST Ops Card ─────────────────────────────────────────────

def collect_weekly_ops_data() -> dict:
    """Gather real weekly operational metrics shaped for ops_scorecard.collect_weekly_ops()."""
    ram_mb = 0.0
    clicks_7d = 0
    top_series_list: list[str] = []
    backlinks: dict[str, Any] = {"total": 0, "healthy": 0, "broken": 0}
    store_winners: dict[str, Any] = {}
    geo_shares_30d: dict[str, Any] = {}
    bundle_drops: list[str] = []
    auto_freeze = _is_frozen()
    auto_freeze_reason = ""
    sleeping_pins_count = 0
    enriched_7d = 0
    archived_7d = 0

    try:
        from crash_protection import get_memory_mb
        ram_mb = round(float(get_memory_mb() or 0.0), 1)
    except Exception:
        pass
    try:
        from database import (
            _get_conn,
            get_backlink_health_summary,
            get_geo_click_shares_30d,
            get_metadata,
            get_store_click_shares_14d,
            get_top_clicked_series_and_categories,
            list_sleeping_dp_links,
        )
        from catalog_policy import evaluate_store_winner
        sc = get_top_clicked_series_and_categories(7, limit=5) or {}
        clicks_7d = int(sc.get("total_clicks") or 0)
        top_series_list = [
            f"{s[0]} ({s[1]})"
            for s in (sc.get("series") or [])
            if isinstance(s, (list, tuple)) and len(s) >= 2 and s[0]
        ]
        backlinks = get_backlink_health_summary(days=14) or backlinks
        store_winners = evaluate_store_winner(get_store_click_shares_14d() or {}) or {}
        geo_shares_30d = get_geo_click_shares_30d() or {}
        sleeping_pins_count = len(list_sleeping_dp_links(limit=20) or [])
        auto_freeze_reason = str(get_metadata("auto_freeze_reason", "") or "")
        try:
            with _get_conn() as conn:
                r_enr = conn.execute(
                    "SELECT COUNT(*) FROM enrich_queue WHERE status = 'done' AND updated_at >= datetime('now', '-7 days')"
                ).fetchone()
                enriched_7d = int(r_enr[0]) if r_enr else 0
                r_arc = conn.execute(
                    "SELECT COUNT(*) FROM sku_health_strikes WHERE archived = 1 AND last_fail_at >= datetime('now', '-7 days')"
                ).fetchone()
                archived_7d = int(r_arc[0]) if r_arc else 0
        except Exception:
            pass
    except Exception:
        pass
    try:
        lf = compute_live_flags()
        bundle_drops = list(lf.get("bundle_drops") or [])
    except Exception:
        pass
    media_health = _load_media_health_summary()
    price_gaps_count = 0
    ab_status = "advisory"
    last_recon_month = ""
    try:
        from database import get_metadata
        last_recon_month = str(get_metadata("last_monthly_recon_month", "") or "")
    except Exception:
        pass
    try:
        from database import _get_conn
        from price_intel import SqlitePriceStore, find_cross_store_gaps
        price_gaps_count = len(find_cross_store_gaps(SqlitePriceStore(_get_conn)) or [])
    except Exception:
        pass
    return {
        "cf_edge": {"requests_7d": 0, "errors_7d": 0, "d1_lag_hours": 0.0},
        "render": {
            "ram_mb": ram_mb,
            "clicks_7d": clicks_7d,
            "top_series_7d": top_series_list,
        },
        "instabox": {
            "enriched_7d": enriched_7d,
            "archived_7d": archived_7d,
            "r2_synced": 0,
        },
        "backlinks": backlinks,
        "media_health": media_health,
        "store_winners": store_winners,
        "geo_shares_30d": geo_shares_30d,
        "bundle_drops": bundle_drops,
        "auto_freeze": auto_freeze,
        "auto_freeze_reason": auto_freeze_reason,
        "sleeping_pins_count": sleeping_pins_count,
        "price_gaps_count": price_gaps_count,
        "ab_status": ab_status,
        "last_recon_month": last_recon_month,
    }


def send_monday_ops_card(notify_fn: Callable[[str], Any] | None = None) -> dict:
    """Build and send the weekly Monday 09:00 IST Ops Card via ops_scorecard."""
    if not _cfg_bool("MONDAY_OPS_CARD_ENABLED", True):
        return {"ok": False, "skipped": True, "reason": "monday_ops_card_disabled"}

    from ops_scorecard import collect_weekly_ops, render_monday_ops_card

    raw_data = collect_weekly_ops_data()
    ops = collect_weekly_ops(raw_data)
    text, kb_rows = render_monday_ops_card(ops)

    markup = None
    try:
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton(btn["text"], callback_data=btn["callback_data"]) for btn in row]
            for row in (kb_rows or [])
            if row
        ])
    except Exception:
        markup = None

    _notify_safe(text, notify_fn=notify_fn, reply_markup=markup, parse_mode=None)
    return {"ok": True, "chars": len(text), "buttons": sum(len(r) for r in (kb_rows or [])), "ops": ops}


# ── Pass 29 Growth, Privacy & Reconciliation Loops ───────────────────────────

def _load_media_health_summary() -> dict[str, Any]:
    """Read last POST /api/media_health summary from bot_metadata safely."""
    default = {"ok": 0, "clear_and_heal": 0, "mirror_r2": 0, "warn_only": 0, "updated_at": ""}
    try:
        from database import get_metadata
        raw = str(get_metadata("media_health_summary", "") or "").strip()
        if not raw:
            return default
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return default
        return {
            "ok": int(parsed.get("ok") or 0),
            "clear_and_heal": int(parsed.get("clear_and_heal") or 0),
            "mirror_r2": int(parsed.get("mirror_r2") or 0),
            "warn_only": int(parsed.get("warn_only") or 0),
            "updated_at": str(parsed.get("updated_at") or "")[:32],
        }
    except Exception:
        return default


def _default_tg_user_send(chat_id: int | str, text: str) -> tuple[int, str]:
    """Send a Telegram message to a subscriber chat_id; returns (http_status, description)."""
    token = _cfg_or_env("TELEGRAM_BOT_TOKEN")
    if not token:
        return 0, "bot_token_not_configured"
    import requests
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={
                "chat_id": chat_id,
                "text": text,
                "disable_web_page_preview": True,
            },
            timeout=10,
        )
        desc = ""
        try:
            body = resp.json() or {}
            desc = str(body.get("description") or "")
        except Exception:
            desc = ""
        return int(resp.status_code), desc
    except Exception as exc:
        return 0, _sanitize_secret(str(exc), token)


def _format_watch_alert_text(alert: dict[str, Any]) -> str:
    sku_id = str(alert.get("sku_id") or "").strip()
    kind = str(alert.get("alert_type") or alert.get("reason") or "restock").strip().lower()
    price_val = alert.get("price_inr")
    if price_val in (None, ""):
        price_val = alert.get("price")
    if kind == "price_drop" and price_val not in (None, ""):
        headline = f"Price drop alert for {sku_id}: INR {float(price_val):,.0f}"
    else:
        headline = f"Back in stock alert for {sku_id}"
    site_url = f"{_DEFAULT_SITE_BASE}/r/{urllib.parse.quote(sku_id, safe='')}"
    return (
        f"{headline}\n"
        f"Check live store price: {site_url}\n"
        "Manage alerts: /watchlist | /unwatch | /delete_my_data"
    )


def run_watchlist_sweep(
    send_fn: Callable[[int | str, str], tuple[int, str]] | None = None,
    store: Any = None,
    current_states: dict[Any, dict[str, Any]] | list[dict[str, Any]] | None = None,
    now_ts: float | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """
    Periodic watchlist restock/alert check + 403 immediate hard-delete + 90d TTL
    sweep (48h warning at 88d). Strictly paced <= MAX_PER_CHAT_PER_SEC per chat
    and <= MAX_GLOBAL_PER_SEC globally.
    """
    from catalog_policy import amazon_price_tracking_approved
    from price_intel import (
        MAX_GLOBAL_PER_SEC,
        MAX_PER_CHAT_PER_SEC,
        SqlitePriceStore,
        evaluate_watchlist_alerts,
        handle_telegram_send_error,
        run_watchlist_ttl_sweep,
    )

    if store is None:
        from database import _get_conn
        store = SqlitePriceStore(_get_conn)

    if current_states is None:
        states_map: dict[Any, dict[str, Any]] = {}
        try:
            from database import _get_conn
            with _get_conn() as conn:
                cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(tracked_links)").fetchall()}
                has_archived = "archived" in cols
                has_is_drop = "is_price_drop" in cols
                sql = (
                    "SELECT code, target_url, last_price, price_currency"
                    + (", COALESCE(archived, 0)" if has_archived else ", 0")
                    + (", COALESCE(is_price_drop, 0)" if has_is_drop else ", 0")
                    + " FROM tracked_links WHERE target_url IS NOT NULL AND target_url != ''"
                )
                for code, target_url, last_price, cur, archived, is_drop in conn.execute(sql).fetchall():
                    c_str = str(code or "").strip()
                    if not c_str:
                        continue
                    url_low = str(target_url or "").lower()
                    merch = "amazon_in" if "amazon.in" in url_low else ("flipkart" if "flipkart" in url_low else "amazon_in")
                    prev_in_stock = None
                    try:
                        since_iso = (
                            datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=14)
                        ).strftime("%Y-%m-%dT%H:%M:%SZ")
                        hist = (
                            store.list_snapshots(c_str, merchant=merch, since_iso=since_iso)
                            if hasattr(store, "list_snapshots")
                            else []
                        )
                        if len(hist) >= 2:
                            prev_in_stock = bool(hist[-2].get("in_stock", True))
                    except Exception:
                        prev_in_stock = None
                    states_map[(c_str, merch)] = {
                        "sku_id": c_str,
                        "merchant": merch,
                        "price": float(last_price) if last_price not in (None, "") else None,
                        "currency": str(cur or "INR").strip().upper() or "INR",
                        "in_stock": not bool(archived),
                        "prev_in_stock": prev_in_stock,
                        "is_price_drop": bool(is_drop),
                    }
        except Exception:
            states_map = {}
    elif isinstance(current_states, dict):
        states_map = current_states
    else:
        states_map = {}
        for item in current_states:
            if not isinstance(item, dict):
                continue
            s_id = str(item.get("sku_id") or "").strip()
            m_id = str(item.get("merchant") or "amazon_in").strip().lower()
            if s_id:
                states_map[(s_id, m_id)] = item

    approved = bool(amazon_price_tracking_approved())
    alerts = list(
        evaluate_watchlist_alerts(store, states_map, approved=approved, now_ts=now_ts) or []
    )
    ttl_res = dict(run_watchlist_ttl_sweep(store, now_ts=now_ts) or {})
    warn_chat_ids = list(ttl_res.get("warn_chat_ids") or [])

    sender = send_fn if send_fn is not None else _default_tg_user_send
    sleeper = sleep_fn if sleep_fn is not None else time.sleep
    min_global_gap = 1.0 / max(1.0, float(MAX_GLOBAL_PER_SEC or 25.0))
    min_chat_gap = 1.0 / max(0.1, float(MAX_PER_CHAT_PER_SEC or 1.0))

    last_global_ts = 0.0
    last_chat_ts: dict[str, float] = {}
    sent = 0
    deleted_403 = 0
    ttl_warned = 0
    stopped_429 = False

    def _parse_retry_after(desc_val: Any) -> float:
        if isinstance(desc_val, dict):
            params = desc_val.get("parameters") or {}
            ra = params.get("retry_after", desc_val.get("retry_after"))
            if ra is not None:
                try:
                    return max(0.0, float(ra))
                except (TypeError, ValueError):
                    pass
        s = str(desc_val or "")
        m = re.search(r"retry[_\s-]*after[:=\s]+(\d+(?:\.\d+)?)", s, re.IGNORECASE)
        if m:
            try:
                return max(0.0, float(m.group(1)))
            except ValueError:
                pass
        return 1.0

    def _paced_send(chat_id: int | str, text: str) -> bool:
        nonlocal last_global_ts, deleted_403, stopped_429
        ck = str(chat_id)
        now_m = time.monotonic()
        wait_global = max(0.0, (last_global_ts + min_global_gap) - now_m)
        wait_chat = max(0.0, (last_chat_ts.get(ck, 0.0) + min_chat_gap) - now_m)
        wait_s = max(wait_global, wait_chat)
        if wait_s > 0:
            sleeper(wait_s)
        status, desc = sender(chat_id, text)
        stamp = time.monotonic()
        last_global_ts = stamp
        last_chat_ts[ck] = stamp
        code_int = int(status or 0)
        if code_int == 429:
            ra_sec = min(_parse_retry_after(desc), 30.0)
            logger.warning(f"[WatchlistSweep] HTTP 429 received — sleeping {ra_sec:.1f}s and stopping sweep cleanly")
            sleeper(ra_sec)
            stopped_429 = True
            return False
        if code_int == 403:
            if handle_telegram_send_error(store, chat_id, 403, str(desc or "")):
                deleted_403 += 1
            return False
        return 200 <= code_int < 300

    for alert in alerts:
        if stopped_429:
            break
        if not isinstance(alert, dict):
            continue
        cid = alert.get("chat_id")
        if cid in (None, ""):
            continue
        if _paced_send(cid, _format_watch_alert_text(alert)):
            sent += 1

    ttl_msg = (
        "Your Animanoizing watchlist has been inactive for 88 days and will be "
        "automatically deleted in 48 hours unless you check /watchlist. "
        "You can delete immediately anytime with /delete_my_data."
    )
    for cid in warn_chat_ids:
        if stopped_429:
            break
        if _paced_send(cid, ttl_msg):
            ttl_warned += 1

    return {
        "ok": True,
        "alerts_due": len(alerts),
        "sent": sent,
        "deleted_403": deleted_403,
        "ttl_warned": ttl_warned,
        "ttl_deleted": int(ttl_res.get("deleted_count") or 0),
        "stopped_429": stopped_429,
    }


def run_ab_advisory_loop(notify_fn: Callable[[str], Any] | None = None) -> dict[str, Any]:
    """Weekly advisory-only A/B significance check via ab_tester.run_ab_advisory_check()."""
    from ab_tester import run_ab_advisory_check
    res = run_ab_advisory_check()
    if isinstance(res, dict):
        summary = str(res.get("summary_text") or "").strip()
        if not summary:
            evals = res.get("evaluations") or []
            rec = str(res.get("recommendation") or "").strip()
            mode = "auto" if res.get("auto_switch") else "advisory-only"
            lines = [f"A/B Advisory ({mode}) — {len(evals)} comparison(s)"]
            if rec:
                lines.append(rec)
            for ev in evals[:5]:
                if isinstance(ev, dict):
                    w = ev.get("winner_hook") or "none"
                    pv = ev.get("p_value")
                    pv_str = f"p={float(pv):.4f}" if isinstance(pv, (int, float)) else "p=n/a"
                    lines.append(f"• {ev.get('hook_a', '?')} vs {ev.get('hook_b', '?')}: winner={w} ({pv_str})")
            summary = "\n".join(lines)
        if notify_fn is not None and summary:
            _notify_safe(summary, notify_fn=notify_fn)
        return res
    return {"ok": True, "result": res}


def run_weekly_top5_ping(notify_fn: Callable[[str], Any] | None = None) -> dict[str, Any]:
    """Sunday 09:00 IST summary ping + trigger signal for /deals/weekly-top-5."""
    items: list[dict[str, Any]] = []
    try:
        from database import _get_conn
        with _get_conn() as conn:
            rows = conn.execute(
                "SELECT code, anime_name, title, last_price, price_currency "
                "FROM tracked_links "
                "WHERE target_url IS NOT NULL AND target_url != '' AND last_price > 0 "
                "ORDER BY is_price_drop DESC, drop_pct DESC, id DESC LIMIT 5"
            ).fetchall()
        for code, anime, title, price, cur in rows:
            c_str = str(code or "").strip()
            if not c_str or c_str in EXCLUDED_LEGACY_CODES:
                continue
            items.append({
                "code": c_str,
                "anime_name": str(anime or "Anime"),
                "title": str(title or c_str)[:70],
                "last_price": float(price),
                "currency": str(cur or "INR").upper(),
            })
    except Exception:
        items = []

    lines = [f"Weekly Top-5 SEO Snapshot ({len(items)} deal(s))"]
    if items:
        for idx, it in enumerate(items, 1):
            sym = "₹" if it["currency"] == "INR" else f"{it['currency']} "
            lines.append(f"{idx}. {it['title']} — {sym}{it['last_price']:,.0f} ({it['code']})")
        lines.append(f"Page: {_DEFAULT_SITE_BASE}/deals/weekly-top-5")
    else:
        lines.append("Fewer than 3 priced items available — page stays noindex until replenished.")
    summary_text = "\n".join(lines)
    if notify_fn is not None:
        _notify_safe(summary_text, notify_fn=notify_fn)
    return {"ok": True, "count": len(items), "items": items, "summary_text": summary_text}


def run_price_gap_digest(
    notify_fn: Callable[[str], Any] | None = None,
    store: Any = None,
) -> dict[str, Any]:
    """Daily factual ASCI-compliant cross-store price-gap digest (neutral wording only)."""
    from price_intel import SqlitePriceStore, find_cross_store_gaps

    if store is None:
        from database import _get_conn
        store = SqlitePriceStore(_get_conn)

    gaps = list(find_cross_store_gaps(store) or [])
    if not gaps:
        return {"ok": True, "gaps_count": 0, "gaps": [], "summary_text": "No cross-store price gaps >= threshold today."}

    lines = [f"Cross-Store Price-Gap Digest ({len(gaps)} SKU(s))"]
    for g in gaps[:10]:
        if not isinstance(g, dict):
            continue
        lbl = str(g.get("label") or "").strip()
        if lbl:
            lines.append(f"• {lbl}")
    lines.append("Prices accurate as of timestamp shown; verify live checkout price at store.")
    text = "\n".join(lines)
    _notify_safe(text, notify_fn=notify_fn)
    return {"ok": True, "gaps_count": len(gaps), "gaps": gaps, "summary_text": text}


def run_monthly_recon_csv(
    month_ist: str | None = None,
    store: Any = None,
    send_doc_fn: Callable[[bytes, str, str], bool] | None = None,
    notify_fn: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """
    1st-of-month 10:00 IST payout reconciliation job.
    Builds non-PII ledger + RFC 4180 CSV and sends strictly to ADMIN chat only.
    """
    from revenue_tracker import build_reconciliation_ledger, render_reconciliation_csv

    ledger = build_reconciliation_ledger(month_ist=month_ist, store=store)
    csv_text = render_reconciliation_csv(ledger)
    csv_bytes = csv_text.encode("utf-8")
    m_lbl = str(ledger.get("month_ist") or "unknown").strip()
    filename = f"reconciliation_{m_lbl}.csv"

    confirmed = float(ledger.get("confirmed_payout_inr") or 0.0)
    manual = float(ledger.get("manual_logged_inr") or 0.0)
    est = float(ledger.get("estimated_benchmark_inr") or 0.0)
    rows_cnt = len(ledger.get("rows") or [])
    caption = (
        f"Monthly Payout Reconciliation ({m_lbl} IST)\n"
        f"• Confirmed Payout: INR {confirmed:,.2f}\n"
        f"• Manual Logged: INR {manual:,.2f}\n"
        f"• Est. Benchmark (non-confirmed): INR {est:,.2f}\n"
        f"• Rows: {rows_cnt} | Subscriber PII: ZERO"
    )

    sent = False
    if send_doc_fn is not None:
        sent = bool(send_doc_fn(csv_bytes, filename, caption))
    else:
        try:
            from telegram_bot import send_admin_document
            sent = bool(send_admin_document(csv_bytes, filename, caption=caption))
        except Exception as exc:
            logger.warning(f"[AutoLoop] Admin CSV send failed: {exc}")
            sent = False

    if not sent and notify_fn is not None:
        _notify_safe(caption, notify_fn=notify_fn)

    try:
        from database import set_metadata
        set_metadata("last_monthly_recon_month", m_lbl)
    except Exception:
        pass

    return {
        "ok": True,
        "month_ist": m_lbl,
        "filename": filename,
        "csv_bytes": len(csv_bytes),
        "rows_count": rows_cnt,
        "sent": sent,
        "ledger": ledger,
        "caption": caption,
    }



def collect_change_snapshot(boot_id: str = "") -> dict[str, Any]:
    """Build a compact non-PII platform state snapshot for change_monitor.py."""
    snap: dict[str, Any] = {
        "boot_id": str(boot_id or "").strip(),
        "cf_kv_ready": bool(_cfg_or_env("CF_ACCOUNT_ID") and _cfg_or_env("CF_KV_NAMESPACE_ID") and _cfg_or_env("CF_API_TOKEN")),
        "cf_d1_ready": bool(_cfg_or_env("CF_ACCOUNT_ID") and _cfg_or_env("CF_D1_DATABASE_ID") and _cfg_or_env("CF_API_TOKEN")),
        "instabox_ready": bool(_cfg_or_env("INSTABOX_API_KEY") and _cfg_or_env("INSTABOX_MACHINE_ID")),
        "auto_freeze": False,
        "deals_total": 0,
        "pending_candidates": 0,
        "disabled_partners": [],
        "restock_codes": [],
        "low30d_codes": [],
        "price_gaps_count": 0,
        "not_found_404": 0,
        "oos_non_test_reports": 0,
    }
    try:
        flags = compute_live_flags()
        snap["auto_freeze"] = bool(flags.get("auto_freeze"))
        snap["disabled_partners"] = list(flags.get("disabled_partners") or [])
        snap["restock_codes"] = list(flags.get("restock_codes") or [])
        snap["low30d_codes"] = list(flags.get("low30d_codes") or [])
        snap["price_gaps_count"] = len(flags.get("price_gaps") or [])
    except Exception as exc:
        logger.debug(f"[ChangeMonitor] live_flags snapshot failed: {exc}")
    try:
        from database import get_site_monitoring_stats
        mon = get_site_monitoring_stats(hours=24) or {}
        snap["not_found_404"] = int(mon.get("not_found_404") or 0)
        snap["oos_non_test_reports"] = int(mon.get("oos_non_test_reports") or 0)
    except Exception:
        pass
    try:
        from database import get_pending_candidates_count, get_tracked_links_count
        snap["deals_total"] = int(get_tracked_links_count() or 0)
        snap["pending_candidates"] = int(get_pending_candidates_count() or 0)
    except Exception:
        pass
    return snap


def run_change_monitor_loop(
    boot_id: str = "",
    notify_fn: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Run one smart change-monitor diff against bot_metadata and alert on critical flips."""
    from change_monitor import run_change_monitor
    from database import get_metadata, set_metadata

    class _DbMeta:
        def get(self, key: str, default: str = "") -> str:
            return str(get_metadata(key, default) or default)

        def set(self, key: str, value: str) -> None:
            set_metadata(key, str(value))

    snap = collect_change_snapshot(boot_id=boot_id)
    return run_change_monitor(
        store=_DbMeta(),
        snapshot=snap,
        notifier=lambda msg: _notify_safe(msg, notify_fn=notify_fn),
    )


def run_daily_change_summary_loop(
    notify_fn: Callable[[str], Any] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Flush accumulated daily change monitor events once per IST day."""
    from change_monitor import flush_daily_change_summary
    from database import get_metadata, set_metadata

    class _DbMeta:
        def get(self, key: str, default: str = "") -> str:
            return str(get_metadata(key, default) or default)

        def set(self, key: str, value: str) -> None:
            set_metadata(key, str(value))

    return flush_daily_change_summary(
        store=_DbMeta(),
        notifier=lambda msg: _notify_safe(msg, notify_fn=notify_fn),
        force=force,
    )


# ── Pass 33: Zero-Click Auto-Pilot (Auto-Seed Enrich + Auto-Process Candidates) ──

_MAX_AUTO_CANDIDATES_PER_DAY = 3
_STALE_CANDIDATE_DAYS = 14


def auto_seed_enrich_queue(limit: int = 15) -> dict[str, Any]:
    """
    Scan tracked_links for unenriched dp_* stub rows and enqueue them into
    enrich_queue automatically (no manual Telegram button tap required).
    Skips EXCLUDED_LEGACY_CODES and codes already pending in enrich_queue.
    """
    lim = max(1, min(int(limit or 15), 50))
    from database import (
        _get_conn,
        enqueue_pin_enrich,
        is_unenriched_dp_row,
        list_pending_enrich_codes,
    )

    try:
        already_pending = {
            str(r.get("code") or "").strip()
            for r in (list_pending_enrich_codes(limit=200) or [])
            if str(r.get("code") or "").strip()
        }
    except Exception:
        already_pending = set()

    excluded = set(EXCLUDED_LEGACY_CODES)
    seeded: list[str] = []
    scanned = 0
    try:
        with _get_conn() as conn:
            try:
                rows = conn.execute(
                    """
                    SELECT tl.code, tl.title, tl.image_url, tl.last_price,
                           COALESCE(lc.cnt, 0) AS recent_clicks
                    FROM tracked_links tl
                    LEFT JOIN (
                        SELECT code, COUNT(*) AS cnt
                        FROM link_clicks
                        WHERE clicked_at >= datetime('now', '-7 days')
                        GROUP BY code
                    ) lc ON lc.code = tl.code
                    WHERE tl.code LIKE 'dp_%'
                      AND (
                        LOWER(TRIM(COALESCE(tl.title, ''))) IN ('', 'anime product', 'anime merchandise')
                        OR tl.image_url IS NULL OR TRIM(tl.image_url) = ''
                        OR tl.last_price IS NULL OR tl.last_price <= 0
                      )
                    ORDER BY recent_clicks DESC, tl.id DESC
                    LIMIT 200
                    """
                ).fetchall()
            except Exception:
                rows = conn.execute(
                    """
                    SELECT code, title, image_url, last_price
                    FROM tracked_links
                    WHERE code LIKE 'dp_%'
                      AND (
                        LOWER(TRIM(COALESCE(title, ''))) IN ('', 'anime product', 'anime merchandise')
                        OR image_url IS NULL OR TRIM(image_url) = ''
                        OR last_price IS NULL OR last_price <= 0
                      )
                    ORDER BY id DESC
                    LIMIT 200
                    """
                ).fetchall()
    except Exception as exc:
        logger.warning(f"[AutoPilot] auto_seed_enrich_queue query failed: {exc}")
        return {"ok": False, "error": str(exc)[:160], "seeded": 0, "codes": []}

    for r in rows or []:
        code = str(r[0] or "").strip()
        if not code or code in excluded or code in already_pending:
            continue
        if not _DP_CODE_RE.fullmatch(code):
            continue
        scanned += 1
        link_data = {
            "title": str(r[1] or ""),
            "image_url": str(r[2] or ""),
            "last_price": r[3],
        }
        if not is_unenriched_dp_row(code, link_data):
            continue
        if enqueue_pin_enrich(code, reason="auto_seed"):
            seeded.append(code)
            already_pending.add(code)
            if len(seeded) >= lim:
                break

    # Pass 41: Also auto-prioritize high-OOS dp_* codes (>= 2 non-test oos_report hits in 24h)
    if len(seeded) < lim:
        try:
            from database import get_site_monitoring_stats
            mon = get_site_monitoring_stats(hours=24) or {}
            for oos_row in (mon.get("top_oos_codes") or []):
                if not isinstance(oos_row, (list, tuple)) or len(oos_row) < 2:
                    continue
                oos_code = str(oos_row[0] or "").strip()
                try:
                    oos_cnt = int(oos_row[1] or 0)
                except (TypeError, ValueError):
                    continue
                if oos_cnt < 2 or not oos_code or oos_code in excluded or oos_code in already_pending:
                    continue
                if not _DP_CODE_RE.fullmatch(oos_code):
                    continue
                if enqueue_pin_enrich(oos_code, reason="high_oos_24h"):
                    seeded.append(oos_code)
                    already_pending.add(oos_code)
                    if len(seeded) >= lim:
                        break
        except Exception as _oos_exc:
            logger.debug(f"[AutoPilot] high_oos_24h seed skipped: {_oos_exc}")

    return {
        "ok": True,
        "scanned": scanned,
        "seeded": len(seeded),
        "codes": seeded,
    }


def _parse_utc_naive_ts(raw_ts: str) -> datetime.datetime | None:
    text = str(raw_ts or "").strip()
    if not text:
        return None
    norm = text.replace("T", " ").replace("Z", "")
    if "+" in norm:
        norm = norm.split("+", 1)[0].strip()
    try:
        return datetime.datetime.fromisoformat(norm[:19]).replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def _is_safe_new_candidate(cand: dict[str, Any]) -> tuple[bool, str]:
    """Validate a non-replacement candidate against strict safety guardrails."""
    code = str(cand.get("code") or "").strip()
    if not code or not _DP_CODE_RE.fullmatch(code):
        return False, "invalid_code"
    if code in EXCLUDED_LEGACY_CODES:
        return False, "excluded_legacy_code"
    raw_url = str(cand.get("target_url") or "").strip()
    low_url = raw_url.lower()
    if not (
        low_url.startswith("https://www.amazon.in/dp/")
        or low_url.startswith("https://amazon.in/dp/")
    ):
        return False, "target_url_must_be_amazon_in_dp"
    image_url = str(cand.get("image_url") or "").strip()
    if not image_url.lower().startswith("https://m.media-amazon.com/"):
        return False, "image_url_must_be_amazon_cdn"
    currency = str(cand.get("price_currency") or "INR").strip().upper()
    if currency != "INR":
        return False, f"currency_not_inr:{currency}"
    raw_price = cand.get("last_price")
    if raw_price in (None, ""):
        return False, "missing_last_price"
    try:
        price = float(raw_price)
    except (TypeError, ValueError):
        return False, "invalid_last_price"
    if not (_MIN_AUTO_SWAP_PRICE_INR <= price <= _MAX_AUTO_SWAP_PRICE_INR):
        return False, f"price_out_of_range:{price:.2f}"
    return True, "ok"


def _default_kv_push(code: str, url: str, merchant: str = "amazon_in") -> dict[str, Any]:
    try:
        from edge_sync import push_single_kv_route
        return push_single_kv_route(code, url, merchant=merchant)
    except Exception as exc:
        logger.debug(f"[AutoPilot] KV push skipped for {code}: {exc}")
        return {"ok": False, "error": str(exc)[:120]}


def auto_process_pending_candidates(
    limit: int = 10,
    max_auto_per_day: int = _MAX_AUTO_CANDIDATES_PER_DAY,
    stale_days: int = _STALE_CANDIDATE_DAYS,
    push_kv_fn: Callable[[str, str, str], dict] | None = None,
    notify_fn: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """
    Zero-click processor for pending deal_candidates (no manual button taps needed):
      - Respects auto_freeze == '1' and AUTO_OOS_SWAP_ENABLED.
      - Replacement candidates (replaces_code set) run through auto_approve_safe_replacement().
      - New deals passing all 5 guardrails (code, amazon.in/dp/, amazon CDN image, INR, ₹49-₹2,500)
        are auto-approved up to max_auto_per_day per IST day and pushed to CF KV.
      - Clearly invalid, excluded, or stale (> stale_days) candidates are auto-skipped.
      - Sends one compact informational Telegram summary only when actions occur.
    """
    if _cfg_or_env("AUTO_OOS_SWAP_ENABLED", "true").lower() not in ("true", "1", "yes"):
        return {
            "ok": True,
            "skipped": True,
            "reason": "auto_oos_swap_disabled",
            "approved": 0,
            "replaced": 0,
            "auto_skipped": 0,
            "deferred": 0,
        }

    from database import (
        decide_deal_candidate,
        get_metadata,
        is_auto_frozen,
        list_pending_candidates,
        set_metadata,
    )

    if is_auto_frozen():
        return {
            "ok": True,
            "skipped": True,
            "reason": "auto_freeze_active",
            "approved": 0,
            "replaced": 0,
            "auto_skipped": 0,
            "deferred": 0,
        }

    kv_fn = push_kv_fn if callable(push_kv_fn) else _default_kv_push
    cap_key = f"auto_cands_{_today_ist_str()}"
    try:
        used_today = int((get_metadata(cap_key, "0") or "0").strip() or "0")
    except ValueError:
        used_today = 0

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cands = list_pending_candidates(limit=max(1, min(int(limit or 10), 50))) or []

    approved_codes: list[str] = []
    replaced_codes: list[str] = []
    skipped_items: list[tuple[str, str]] = []
    deferred_codes: list[str] = []

    for cand in cands:
        code = str(cand.get("code") or "").strip()
        replaces_code = str(cand.get("replaces_code") or "").strip()
        if not code:
            continue

        created_dt = _parse_utc_naive_ts(str(cand.get("created_at") or ""))
        if created_dt is not None and (now_utc - created_dt).total_seconds() > stale_days * 86400:
            decide_deal_candidate(code, "skipped")
            skipped_items.append((code, f"stale>{stale_days}d"))
            continue

        if replaces_code:
            swap_res = auto_approve_safe_replacement(cand, push_kv_fn=kv_fn)
            if swap_res.get("auto_swapped"):
                decide_deal_candidate(code, "approved", update_tracked_link=False)
                replaced_codes.append(f"{replaces_code}->{code}")
            else:
                reason = str(swap_res.get("reason") or "guardrail_failed")
                if reason == "daily_auto_swap_cap_reached":
                    deferred_codes.append(code)
                else:
                    decide_deal_candidate(code, "skipped")
                    skipped_items.append((code, reason))
            continue

        ok, reason = _is_safe_new_candidate(cand)
        if not ok:
            decide_deal_candidate(code, "skipped")
            skipped_items.append((code, reason))
            continue

        with _DAILY_CAP_LOCK:
            try:
                used_today = int((get_metadata(cap_key, "0") or "0").strip() or "0")
            except ValueError:
                used_today = 0
            if used_today >= max(0, int(max_auto_per_day)):
                deferred_codes.append(code)
                continue

            norm_url = _ensure_amazon_in_tag(str(cand.get("target_url") or ""), _AMZ_IN_TAG)
            dec = decide_deal_candidate(code, "approved")
            if dec.get("ok"):
                used_today += 1
                set_metadata(cap_key, str(used_today))
            else:
                deferred_codes.append(code)
                continue
        try:
            kv_fn(code, norm_url, "amazon_in")
        except Exception as exc:
            logger.debug(f"[AutoPilot] KV push failed for new candidate {code}: {exc}")
        approved_codes.append(code)

    total_actions = len(approved_codes) + len(replaced_codes) + len(skipped_items)
    if total_actions > 0:
        lines = ["🤖 Auto-Pilot Candidate Sweep"]
        if replaced_codes:
            lines.append(f"• Auto-replaced OOS: {', '.join(replaced_codes[:5])}")
        if approved_codes:
            lines.append(f"• Auto-published: {', '.join(approved_codes[:5])}")
        if skipped_items:
            skip_desc = ", ".join(f"{c} ({r})" for c, r in skipped_items[:5])
            lines.append(f"• Auto-skipped: {skip_desc}")
        if deferred_codes:
            lines.append(f"• Queued for next cycle (daily cap): {len(deferred_codes)}")
        _notify_safe("\n".join(lines), notify_fn=notify_fn)

    return {
        "ok": True,
        "approved": len(approved_codes),
        "replaced": len(replaced_codes),
        "auto_skipped": len(skipped_items),
        "deferred": len(deferred_codes),
        "approved_codes": approved_codes,
        "replaced_codes": replaced_codes,
        "skipped_items": skipped_items,
        "deferred_codes": deferred_codes,
    }


# ── Pass 37: Live Geo-KV Sync (IN -> Amazon.in, US/Intl -> Amazon.com) ────────

def _build_us_amazon_url(item: dict[str, Any]) -> tuple[str, str]:
    """
    Prefer a verified Amazon.com /dp/ match if explicitly present in item['us_url'].
    Otherwise fall back to a tagged Amazon.com search URL (tag=animeasthet-20).
    Returns (url, kind) where kind is 'dp' or 'search'.
    """
    raw_us = str(item.get("us_url") or "").strip()
    if raw_us:
        try:
            parsed = urllib.parse.urlsplit(raw_us)
            host = (parsed.hostname or "").lower()
            if (host == "amazon.com" or host.endswith(".amazon.com")) and "/dp/" in parsed.path.lower():
                from edge_sync import _ensure_amazon_us_tag
                return _ensure_amazon_us_tag(raw_us, "animeasthet-20"), "dp"
        except Exception:
            pass
    anime = str(item.get("anime") or item.get("anime_name") or "anime").strip()
    title = str(item.get("title") or "").strip()
    q_words = [w for w in f"{anime} {title}".split() if len(w) > 1][:6]
    query = " ".join(q_words) or "anime merch"
    encoded = urllib.parse.quote_plus(query)
    return f"https://www.amazon.com/s?k={encoded}&tag=animeasthet-20", "search"


def sync_top_geo_kv_routes(
    limit: int = 10,
    regions: tuple[str, ...] = ("us", "intl"),
    push_geo_fn: Callable[[str, str, str, str], dict] | None = None,
) -> dict[str, Any]:
    """
    Push verified Amazon.com /dp/ (or tagged search fallback) routes for top catalog items
    to Cloudflare KV under __geo:us:<code> and __geo:intl:<code>.
    Idempotent & diff-only via bot_metadata['geo_kv_synced_hash'].
    """
    import hashlib
    from database import get_metadata, is_auto_frozen, set_metadata
    from lowprice_catalog import LOW_PRICE_ITEMS

    if is_auto_frozen():
        return {"ok": True, "skipped": True, "reason": "auto_freeze_active", "pushed": 0}

    lim = max(1, min(int(limit or 10), 42))
    items = list(LOW_PRICE_ITEMS)[:lim]
    planned: list[tuple[str, str, str, str]] = []
    for item in items:
        code = str(item.get("code") or "").strip()
        if not code or code in EXCLUDED_LEGACY_CODES or not _DP_CODE_RE.fullmatch(code):
            continue
        us_url, kind = _build_us_amazon_url(item)
        for reg in regions:
            if reg in ("us", "intl"):
                planned.append((code, us_url, reg, kind))

    digest = hashlib.sha256(
        json.dumps([(c, u, r) for c, u, r, _ in planned], sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]
    if get_metadata("geo_kv_synced_hash", "") == digest and push_geo_fn is None:
        return {"ok": True, "skipped": True, "reason": "unchanged", "pushed": 0, "digest": digest}

    fn = push_geo_fn
    if fn is None:
        from edge_sync import push_geo_kv_route
        fn = lambda c, u, r, m: push_geo_kv_route(c, u, region=r, merchant=m)

    pushed = 0
    dp_count = 0
    search_count = 0
    errors: list[str] = []
    for code, us_url, reg, kind in planned:
        res = fn(code, us_url, reg, "amazon_us")
        if isinstance(res, dict) and res.get("ok"):
            pushed += 1
            if kind == "dp":
                dp_count += 1
            else:
                search_count += 1
        elif isinstance(res, dict) and res.get("skipped"):
            return {"ok": False, "skipped": True, "reason": str(res.get("reason") or "skipped"), "pushed": pushed}
        elif isinstance(res, dict) and str(res.get("error") or res.get("reason") or "") == "daily_kv_cap_reached":
            errors.append(f"{reg}:{code}:daily_kv_cap_reached")
            break
        else:
            errors.append(f"{reg}:{code}:{res.get('error') if isinstance(res, dict) else 'err'}")

    if not errors and pushed > 0 and push_geo_fn is None:
        set_metadata("geo_kv_synced_hash", digest)

    return {
        "ok": len(errors) == 0,
        "pushed": pushed,
        "dp_routes": dp_count,
        "search_fallbacks": search_count,
        "errors": errors[:5],
        "digest": digest,
    }
