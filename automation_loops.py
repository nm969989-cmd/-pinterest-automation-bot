"""
automation_loops.py — Pass 27 Autonomous 4-Platform Closed-Loop Orchestrator
=============================================================================
Coordinates the closed loops across Cloudflare, Render, Telegram, and InstaBox:
  1. drain_d1_events_to_sqlite()     — Hourly D1 REST API -> SQLite edge event drain
  2. run_4platform_watchdog()        — Silent-when-green 4-platform health scorecard
  3. format_watchdog_message()       — Compact plain-text scorecard formatter
  4. broadcast_daily_price_drops()   — Max 3/day honest >=20% price drop channel posts
  5. auto_approve_safe_replacement() — Guardrailed OOS auto-swap + CF KV + audit log

Security & safety:
  - Never logs or leaks CF_API_TOKEN or TELEGRAM_BOT_TOKEN.
  - Uses timezone-aware UTC timestamps (never datetime.utcnow()).
  - All outbound HTTP calls use bounded timeouts.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import html
import os
import re
import urllib.parse
from typing import Any, Callable

from logger import get_logger

logger = get_logger(__name__)

_DP_CODE_RE = re.compile(r"^dp_[A-Z0-9]{10}$")
_AMZ_IN_TAG = "animeasthet06-21"
_DEFAULT_SITE_BASE = "https://animanoizing.pages.dev"
_DEFAULT_EXCLUDED_CODES = frozenset({
    "dp_B0FPJ1YNDR",
    "dp_B0GPNQ2D7C",
    "dp_B0C86793PS",
    "dp_B0FFSJPWT8",
})
_MAX_AUTO_SWAPS_PER_DAY = 3
_MAX_DROP_BROADCASTS_PER_DAY = 3
_MIN_AUTO_SWAP_PRICE_INR = 49.0
_MAX_AUTO_SWAP_PRICE_INR = 2500.0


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
    """Ensure an amazon.in/dp/ URL carries tag=animeasthet06-21."""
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

def drain_d1_events_to_sqlite(timeout_sec: int = 15) -> dict:
    """
    Pull new edge_events rows from Cloudflare D1 REST API into local SQLite
    site_events, advancing bot_metadata['d1_drain_cursor'] atomically.
    """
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

    cursor = (get_metadata("d1_drain_cursor", "") or "").strip()
    d1_url = (
        f"https://api.cloudflare.com/client/v4/accounts/"
        f"{urllib.parse.quote(acct, safe='')}/d1/database/"
        f"{urllib.parse.quote(db_id, safe='')}/query"
    )
    sql = (
        "SELECT ts, event_type, path, query, code, country, visitor_key "
        "FROM edge_events WHERE ts > ? ORDER BY ts ASC LIMIT 200"
    )

    try:
        import requests
        resp = requests.post(
            d1_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json={"sql": sql, "params": [cursor]},
            timeout=max(3, min(int(timeout_sec or 15), 30)),
        )
    except Exception as exc:
        safe_err = _sanitize_secret(str(exc), token)
        logger.warning(f"[AutoLoop] D1 drain request failed: {safe_err}")
        return {"ok": False, "skipped": False, "reason": "request_failed", "error": safe_err, "imported": 0}

    if not (200 <= resp.status_code < 300):
        logger.warning(f"[AutoLoop] D1 drain HTTP {resp.status_code}")
        return {"ok": False, "skipped": False, "reason": f"d1_http_{resp.status_code}", "imported": 0}

    try:
        body = resp.json() or {}
    except Exception:
        return {"ok": False, "skipped": False, "reason": "invalid_json", "imported": 0}

    if body.get("success") is False:
        return {"ok": False, "skipped": False, "reason": "d1_query_error", "imported": 0}

    results = body.get("result") or []
    rows = []
    if isinstance(results, list) and results:
        first = results[0] or {}
        if isinstance(first, dict) and isinstance(first.get("results"), list):
            rows = first["results"]

    if not rows:
        return {"ok": True, "imported": 0, "cursor": cursor}

    imported = int(import_d1_edge_events(rows) or 0)
    last_ts = str((rows[-1] or {}).get("ts") or "").strip()
    if last_ts and (not cursor or last_ts > cursor):
        set_metadata("d1_drain_cursor", last_ts)
        cursor = last_ts

    return {"ok": True, "imported": imported, "cursor": cursor}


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
    report = {
        "status": overall,
        "checks": checks,
        "issues": issues,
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

    try:
        from lowprice_catalog import EXCLUDED_LEGACY_CODES
        excluded = set(EXCLUDED_LEGACY_CODES)
    except Exception:
        excluded = set(_DEFAULT_EXCLUDED_CODES)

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

    from database import _get_conn, get_metadata, record_swap_audit, set_metadata

    cap_key = f"auto_swaps_{_today_ist_str()}"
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

    with _get_conn() as conn:
        existing = conn.execute(
            "SELECT target_url, title, last_price, anime_name FROM tracked_links WHERE code = ?",
            (replaces_code,),
        ).fetchone()
        if existing:
            old_url = str(existing[0] or "")
            old_title = str(existing[1] or "")
            old_price = float(existing[2]) if existing[2] is not None else None
            keep_anime = new_anime or str(existing[3] or "Anime")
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
