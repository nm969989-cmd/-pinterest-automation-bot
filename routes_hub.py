"""
routes_hub.py — Flask Blueprint for Public Hub Status, Monitoring & Candidate APIs
===================================================================================
Isolates the Pass 16–20 routes (/api/candidates, /api/site_event, /api/platform_status)
away from legacy redirect/bridge routes in keep_alive.py for cleaner maintainability.
"""

import datetime
import json
import os
import threading
import time
from flask import Blueprint, jsonify, request

hub_bp = Blueprint("hub_bp", __name__)

_SITE_EVENT_RATE_LOCK = threading.Lock()
_SITE_EVENT_RATE: dict[str, list[float]] = {}
_SITE_EVENT_GLOBAL_TIMES: list[float] = []
_SITE_EVENT_GLOBAL_CAP = 600
_SITE_EVENT_FALLBACK_TYPES = frozenset({
    "pageview", "search", "zero_search", "buy_click", "oos_report",
    "page_not_found", "redirect_click",
})


def push_kv_route_override(code: str, target_url: str, merchant: str = "amazon_in") -> dict:
    """
    Delegate instant edge route override to edge_sync.push_single_kv_route()
    while preserving the public function name for backwards compatibility.
    """
    try:
        from edge_sync import push_single_kv_route
        return push_single_kv_route(code, target_url, merchant=merchant)
    except Exception as exc:
        return {"ok": False, "skipped": False, "reason": "edge_sync_error", "error": str(exc)[:160]}


def register_hub_routes(app, check_sync_auth_fn, notify_admin_async_fn):
    """Attach callbacks and register hub_bp onto the main Flask app once."""
    hub_bp._check_sync_auth = check_sync_auth_fn
    hub_bp._notify_admin_async = notify_admin_async_fn
    if "hub_bp" not in app.blueprints:
        app.register_blueprint(hub_bp)


@hub_bp.route("/api/candidates", methods=["POST"])
def api_candidates():
    """
    Token-protected endpoint to stage verified low-price Amazon /dp/ deal
    candidates for one-tap Telegram /hub approval.
    """
    auth_fn = getattr(hub_bp, "_check_sync_auth", None)
    if auth_fn is None:
        return jsonify({"ok": False, "error": "auth unavailable"}), 500
    ok, err_resp = auth_fn(request)
    if not ok:
        return err_resp

    payload = request.get_json(silent=True) or {}
    code = str(payload.get("code") or "").strip()
    target_url = str(payload.get("target_url") or "").strip()
    if not code or not target_url:
        return jsonify({"ok": False, "error": "code and target_url are required"}), 400

    from catalog_policy import EXCLUDED_LEGACY_CODES

    if code in EXCLUDED_LEGACY_CODES:
        return jsonify({"ok": False, "error": "excluded legacy code"}), 400

    low_url = target_url.lower()
    if not (("amazon.in/dp/" in low_url or "amazon.com/dp/" in low_url) and target_url.startswith(("https://", "http://"))):
        return jsonify({"ok": False, "error": "target_url must be a direct amazon.in/dp/ or amazon.com/dp/ URL"}), 400

    price_cur = str(payload.get("price_currency") or "INR").strip().upper()
    try:
        from lowprice_catalog import FX_RATES_INR as rates_inr
    except Exception:
        rates_inr = {"INR": 1.0, "USD": 93.70, "EUR": 99.45, "GBP": 118.50, "CAD": 68.50, "JPY": 0.62}
    raw_price = payload.get("last_price")
    if raw_price not in (None, ""):
        try:
            p_num = float(raw_price)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "invalid last_price"}), 400
        est_inr = p_num * rates_inr.get(price_cur, rates_inr.get("USD", 93.70))
        if est_inr > 2500.0:
            return jsonify({"ok": False, "error": f"over budget ({est_inr:.0f} INR > 2500 INR)"}), 400

    try:
        from database import _get_conn, upsert_deal_candidate
        with _get_conn() as conn:
            exists = conn.execute("SELECT 1 FROM tracked_links WHERE code = ?", (code,)).fetchone()
        if exists:
            return jsonify({"ok": False, "error": "code already exists in tracked_links"}), 409
        replaces_code = str(payload.get("replaces_code") or "").strip()
        notify_fn = getattr(hub_bp, "_notify_admin_async", None)

        auto_swap_on = True
        import os as _os
        _env_auto = _os.getenv("AUTO_OOS_SWAP_ENABLED")
        if _env_auto is not None:
            auto_swap_on = _env_auto.strip().lower() in ("true", "1", "yes")
        else:
            try:
                import config as _cfg
                auto_swap_on = bool(getattr(_cfg, "AUTO_OOS_SWAP_ENABLED", True))
            except Exception:
                auto_swap_on = True

        if replaces_code and auto_swap_on:
            try:
                from automation_loops import auto_approve_safe_replacement
                swap_res = auto_approve_safe_replacement(
                    payload, push_kv_fn=push_kv_route_override
                )
            except Exception:
                swap_res = {"ok": False, "auto_swapped": False, "reason": "auto_swap_error"}

            if swap_res.get("auto_swapped"):
                audit_id = swap_res.get("audit_id")
                kv_ok = bool(swap_res.get("kv_pushed"))
                old_t = str(swap_res.get("old_title") or replaces_code)[:60]
                old_p = swap_res.get("old_price")
                old_p_lbl = f"₹{float(old_p):,.0f}" if old_p not in (None, "") else "N/A"
                new_t = str(swap_res.get("new_title") or code)[:60]
                new_p = swap_res.get("new_price")
                new_p_lbl = f"₹{float(new_p):,.0f}" if new_p not in (None, "") else "N/A"
                if notify_fn:
                    notify_fn(
                        f"🔄 Auto-Swapped OOS {replaces_code} (Audit #{audit_id})\n"
                        f"• Old: {old_t} ({old_p_lbl})\n"
                        f"• New: {new_t} ({new_p_lbl})\n"
                        f"• CF KV: {'pushed' if kv_ok else 'skipped'}\n"
                        f"Revert anytime via /hub (Audit #{audit_id})."
                    )
                return jsonify({
                    "ok": True,
                    "auto_swapped": True,
                    "audit_id": audit_id,
                    "replaces_code": replaces_code,
                    "kv_pushed": kv_ok,
                }), 200

        saved = upsert_deal_candidate(payload)
        if not saved:
            return jsonify({"ok": False, "error": "failed to save candidate"}), 500
        if replaces_code and notify_fn:
            _p_label = f"₹{float(raw_price):,.0f}" if raw_price not in (None, "") else "Live Price"
            notify_fn(
                f"⚠️ Replacement Ready for {replaces_code}\n"
                f"• {str(payload.get('title') or code)[:90]}\n"
                f"• Price: {_p_label}\n"
                f"Tap /hub → ✅ Review Deals to approve or skip."
            )
        return jsonify({"ok": True, "code": code, "replaces_code": replaces_code, "status": "pending"}), 201
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@hub_bp.route("/api/site_event", methods=["POST"])
def api_site_event():
    """
    Privacy-friendly anonymous website event intake (called by Cloudflare Pages /api/event).
    Stores pageview, search, zero_search, buy_click, or oos_report with zero raw IP/PII.
    Applies payload size cap (<= 4096 bytes) and an in-memory rate limit:
    30 events / 60s per visitor_key, or 60 events / 60s for the shared 'anon' bucket.
    """
    if (request.content_length or 0) > 4096:
        return "", 413
    raw_body = request.get_data(cache=True, as_text=False) or b""
    if len(raw_body) > 4096:
        return "", 413
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return "", 204
    ev = str(payload.get("event_type") or "").strip().lower()
    try:
        from catalog_policy import ALLOWED_SITE_EVENT_TYPES as _allowed_ev
    except Exception:
        _allowed_ev = _SITE_EVENT_FALLBACK_TYPES
    if ev not in _allowed_ev:
        return "", 204
    vkey = str(payload.get("visitor_key") or "").strip()[:16]
    rate_key = vkey or "anon"
    rate_cap = 30 if vkey else 60
    now_t = time.monotonic()
    with _SITE_EVENT_RATE_LOCK:
        _SITE_EVENT_GLOBAL_TIMES[:] = [t for t in _SITE_EVENT_GLOBAL_TIMES if now_t - t < 60.0]
        if len(_SITE_EVENT_GLOBAL_TIMES) >= _SITE_EVENT_GLOBAL_CAP:
            return "", 204
        bucket = [t for t in _SITE_EVENT_RATE.get(rate_key, []) if now_t - t < 60.0]
        if len(bucket) >= rate_cap:
            return "", 204
        bucket.append(now_t)
        _SITE_EVENT_RATE[rate_key] = bucket
        _SITE_EVENT_GLOBAL_TIMES.append(now_t)
        if len(_SITE_EVENT_RATE) > 2000:
            stale = [k for k, v in _SITE_EVENT_RATE.items() if not v or now_t - v[-1] >= 60.0]
            for k in stale[:1000]:
                _SITE_EVENT_RATE.pop(k, None)
    try:
        from database import record_site_event
        record_site_event(
            event_type=ev,
            path=str(payload.get("path") or "")[:160],
            query=str(payload.get("query") or "")[:80],
            code=str(payload.get("code") or "")[:64],
            country=str(payload.get("country") or "")[:8],
            visitor_key=vkey,
        )
    except Exception:
        pass
    return "", 204


@hub_bp.route("/api/platform_status", methods=["GET"])
def api_platform_status():
    """
    Public read-only non-sensitive platform health counts (zero tokens/secrets/PII).
    """
    import os

    deals_total = 0
    deal_codes = []
    pending_candidates = 0
    last_click_at = ""
    clicks_24h = {"cf": 0, "pin": 0, "tg": 0, "web": 0}
    monitoring_24h = {}
    top_series_7d = {"days": 7, "total_clicks": 0, "series": [], "categories": []}
    try:
        from database import (
            _get_conn,
            get_clicks_24h_by_source,
            get_site_monitoring_stats,
            get_top_clicked_series_and_categories,
        )
        with _get_conn() as conn:
            r_deals = conn.execute(
                "SELECT code FROM tracked_links WHERE target_url IS NOT NULL AND target_url != ''"
            ).fetchall()
            deal_codes = [str(r[0]) for r in r_deals if r and r[0]]
            deals_total = len(deal_codes)
            try:
                r_pend = conn.execute(
                    "SELECT COUNT(*) FROM deal_candidates WHERE status = 'pending'"
                ).fetchone()
                pending_candidates = int(r_pend[0]) if r_pend else 0
            except Exception:
                pending_candidates = 0
            try:
                r_lc = conn.execute("SELECT MAX(clicked_at) FROM link_clicks").fetchone()
                last_click_at = str(r_lc[0] or "") if r_lc else ""
            except Exception:
                last_click_at = ""
        clicks_24h = get_clicks_24h_by_source()
        monitoring_24h = get_site_monitoring_stats(24)
        top_series_7d = get_top_clicked_series_and_categories(7, limit=6)
    except Exception:
        pass
    if isinstance(monitoring_24h, dict):
        monitoring_24h.setdefault("top_oos_codes", [])
    else:
        monitoring_24h = {"top_oos_codes": []}

    try:
        import runtime_config as _rc
        ek_cat_cnt = int(len(_rc.list_cat_in_links() or {}))
        cl_eff = bool(_rc.get_effective_cuelinks_url())
        ep_eff = bool(_rc.get_effective_extrape_url())
    except Exception:
        ek_cat_cnt = 0
        cl_eff = False
        ep_eff = False

    def _env_set(key: str) -> bool:
        return bool((os.getenv(key) or "").strip())

    def _cfg_bool(key: str, default: bool = True) -> bool:
        raw = os.getenv(key)
        if raw is not None:
            return raw.strip().lower() in ("true", "1", "yes")
        try:
            import config as _cfg
            return bool(getattr(_cfg, key, default))
        except Exception:
            return default

    try:
        from database import is_auto_frozen as _is_auto_frozen
        _frozen = bool(_is_auto_frozen())
    except Exception:
        _frozen = False

    setup_ready_flags = {
        "github_sync_token": _env_set("GITHUB_SYNC_TOKEN"),
        "telegram_public_channel": _env_set("TELEGRAM_PUBLIC_CHANNEL_URL"),
        "telegram_channel_id_set": _env_set("TELEGRAM_PUBLIC_CHANNEL_ID"),
        "whatsapp_channel": _env_set("WHATSAPP_CHANNEL_URL"),
        "cf_kv_ready": bool(_env_set("CF_ACCOUNT_ID") and _env_set("CF_KV_NAMESPACE_ID") and _env_set("CF_API_TOKEN")),
        "cf_d1_ready": bool(_env_set("CF_ACCOUNT_ID") and _env_set("CF_D1_DATABASE_ID") and _env_set("CF_API_TOKEN")),
        "cf_web_analytics": _env_set("CF_WEB_ANALYTICS_TOKEN"),
        "auto_4platform_enabled": _cfg_bool("AUTO_4PLATFORM_ENABLED", True),
        "auto_oos_swap_enabled": _cfg_bool("AUTO_OOS_SWAP_ENABLED", True),
        "auto_store_winner_enabled": _cfg_bool("AUTO_STORE_WINNER_ENABLED", False),
        "pin_preclick_mirror_enabled": _cfg_bool("PIN_PRECLICK_MIRROR_ENABLED", True),
        "archive_3strike_enabled": _cfg_bool("ARCHIVE_3STRIKE_ENABLED", True),
        "monday_ops_card_enabled": _cfg_bool("MONDAY_OPS_CARD_ENABLED", True),
        "auto_freeze": _frozen,
        "cuelinks": bool(_env_set("CUELINKS_URL") or cl_eff),
        "extrape": bool(_env_set("EXTRAPE_URL") or ep_eff),
        "displate": _env_set("DISPLATE_AFFILIATE_TAG"),
        "gemini_api_key": _env_set("GEMINI_API_KEY"),
        "instabox_ready": bool(_env_set("INSTABOX_API_KEY") and _env_set("INSTABOX_MACHINE_ID") and _env_set("SYNC_API_TOKEN")),
        "cat_in_links_count": ek_cat_cnt,
    }

    try:
        from crash_protection import get_memory_mb
        from quota_guard import get_quota_summary
        free_tier_quotas = get_quota_summary(render_memory_mb=float(get_memory_mb() or 0.0))
    except Exception:
        free_tier_quotas = {}

    return jsonify({
        "ok": True,
        "deals_total": deals_total,
        "deal_codes": deal_codes[:200],
        "pending_candidates": pending_candidates,
        "last_click_at": last_click_at,
        "clicks_24h_by_source": clicks_24h,
        "monitoring_24h": monitoring_24h,
        "top_series_7d": top_series_7d,
        "setup_ready_flags": setup_ready_flags,
        "free_tier_quotas": free_tier_quotas,
    }), 200


@hub_bp.route("/api/kv_override", methods=["POST"])
def api_kv_override():
    """
    Token-protected endpoint to push an instant edge route override to
    Cloudflare KV (when CF_ACCOUNT_ID, CF_KV_NAMESPACE_ID, CF_API_TOKEN are set).
    """
    auth_fn = getattr(hub_bp, "_check_sync_auth", None)
    if auth_fn is None:
        return jsonify({"ok": False, "error": "auth unavailable"}), 500
    ok, err_resp = auth_fn(request)
    if not ok:
        return err_resp

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "invalid JSON body"}), 400
    code = str(payload.get("code") or "").strip()
    target_url = str(payload.get("target_url") or payload.get("url") or "").strip()
    merchant = str(payload.get("merchant") or payload.get("m") or "amazon_in").strip().lower()
    if not code or not target_url:
        return jsonify({"ok": False, "error": "code and target_url are required"}), 400

    res = push_kv_route_override(code, target_url, merchant=merchant)
    if res.get("ok") or res.get("skipped"):
        return jsonify(res), 200
    if res.get("reason") in ("invalid_code", "untrusted_target_url"):
        return jsonify(res), 400
    return jsonify(res), 502


@hub_bp.route("/api/enrich_queue", methods=["GET"])
def api_enrich_queue():
    """
    Token-protected endpoint returning click-prioritized unenriched dp_* codes
    so InstaBox enriches clicked Pinterest stubs first.
    """
    auth_fn = getattr(hub_bp, "_check_sync_auth", None)
    if auth_fn is None:
        return jsonify({"ok": False, "error": "auth unavailable"}), 500
    ok, err_resp = auth_fn(request)
    if not ok:
        return err_resp

    raw_limit = request.args.get("limit", "10")
    try:
        limit = max(1, min(50, int(raw_limit)))
    except (TypeError, ValueError):
        limit = 10

    try:
        from database import list_pending_enrich_codes
        codes = list_pending_enrich_codes(limit=limit) or []
        return jsonify({"ok": True, "codes": codes}), 200
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@hub_bp.route("/api/live_flags", methods=["GET"])
def api_live_flags():
    """
    Public read-only non-sensitive live flags for dynamic obsidian29 badges
    (30d Low, Restock, unexpired coupon notes, store winners, disabled partners,
    Amazon.in §31 gate, permitted sparklines, neutral price gaps, public bot handle).
    """
    try:
        from catalog_policy import amazon_price_tracking_approved as _amz_approved
        amz_ok = bool(_amz_approved())
    except Exception:
        amz_ok = False
    bot_handle = (os.getenv("TELEGRAM_BOT_USERNAME") or "").strip().lstrip("@")
    try:
        from automation_loops import compute_live_flags
        data = compute_live_flags()
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    data.setdefault("ok", True)
    data.setdefault("low30d_codes", [])
    data.setdefault("restock_codes", [])
    data.setdefault("coupons", {})
    data.setdefault("store_winners", {})
    data.setdefault("disabled_partners", [])
    data.setdefault("spotlight_code", None)
    data.setdefault("bundle_drops", [])
    data.setdefault("auto_freeze", False)
    data.setdefault("amazon_price_tracking_approved", amz_ok)
    data.setdefault("sparklines", {})
    data.setdefault("price_gaps", [])
    data.setdefault("watch_bot_username", bot_handle)
    resp = jsonify(data)
    resp.headers["Cache-Control"] = "public, max-age=300"
    resp.headers["Access-Control-Allow-Origin"] = "*"
    return resp, 200


@hub_bp.route("/api/pin_mirror", methods=["POST"])
def api_pin_mirror():
    """Token-protected endpoint to mirror a verified dp_* pin URL to CF KV."""
    auth_fn = getattr(hub_bp, "_check_sync_auth", None)
    if auth_fn is None:
        return jsonify({"ok": False, "error": "auth unavailable"}), 500
    ok, err_resp = auth_fn(request)
    if not ok:
        return err_resp

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "invalid JSON body"}), 400
    code = str(payload.get("code") or "").strip()
    target_url = str(payload.get("target_url") or payload.get("url") or "").strip()
    merchant = str(payload.get("merchant") or "amazon_in").strip().lower()
    if not code or not target_url:
        return jsonify({"ok": False, "error": "code and target_url are required"}), 400

    try:
        from automation_loops import run_pin_preclick_mirror
        res = run_pin_preclick_mirror(code, target_url, merchant=merchant)
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)[:160]}), 500

    if res.get("ok") or res.get("skipped"):
        return jsonify(res), 200
    if res.get("reason") in ("invalid_dp_code", "untrusted_target_url"):
        return jsonify(res), 400
    return jsonify(res), 502


@hub_bp.route("/api/backlink_health", methods=["POST"])
def api_backlink_health():
    """Token-protected endpoint to ingest InstaBox backlink probe results."""
    auth_fn = getattr(hub_bp, "_check_sync_auth", None)
    if auth_fn is None:
        return jsonify({"ok": False, "error": "auth unavailable"}), 500
    ok, err_resp = auth_fn(request)
    if not ok:
        return err_resp

    payload = request.get_json(silent=True) or {}
    probes = payload.get("probes") if isinstance(payload, dict) else payload
    if not isinstance(probes, list):
        return jsonify({"ok": False, "error": "probes list is required"}), 400

    recorded = 0
    try:
        from database import get_backlink_health_summary, record_backlink_probe
        for item in probes[:100]:
            if not isinstance(item, dict):
                continue
            plat = str(item.get("platform") or "backlink").strip().lower()[:32]
            url = str(item.get("url") or "").strip()[:500]
            if not url.startswith(("https://", "http://")):
                continue
            try:
                status_code = int(item.get("status_code") or 0)
            except (TypeError, ValueError):
                status_code = 0
            healthy = 1 if bool(item.get("healthy")) else 0
            if record_backlink_probe(plat, url, status_code, healthy):
                recorded += 1
        summary = get_backlink_health_summary(days=14) or {}
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)[:160]}), 500

    return jsonify({"ok": True, "recorded": recorded, "summary": summary}), 200


@hub_bp.route("/api/media_health", methods=["POST"])
def api_media_health():
    """
    Token-protected endpoint ingesting image_auditor.audit_media() summaries.
    Enqueues clear_and_heal SKUs into enrich_queue and stores summary in
    bot_metadata['media_health_summary'] for ops_scorecard.py Pulse/Ops Card.
    """
    auth_fn = getattr(hub_bp, "_check_sync_auth", None)
    if auth_fn is None:
        return jsonify({"ok": False, "error": "auth unavailable"}), 500
    ok, err_resp = auth_fn(request)
    if not ok:
        return err_resp

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "JSON object with summary/results is required"}), 400

    raw_results = payload.get("results") if isinstance(payload.get("results"), list) else []
    raw_summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}

    summary = {
        "ok": int(raw_summary.get("ok") or 0),
        "clear_and_heal": int(raw_summary.get("clear_and_heal") or 0),
        "mirror_r2": int(raw_summary.get("mirror_r2") or 0),
        "warn_only": int(raw_summary.get("warn_only") or 0),
        "updated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    enqueued = 0
    enqueued_codes: list[str] = []
    try:
        from database import enqueue_pin_enrich, set_metadata

        for item in raw_results[:200]:
            if not isinstance(item, dict):
                continue
            verdict = str(
                item.get("action") or item.get("verdict") or item.get("status") or ""
            ).strip().lower()
            if verdict != "clear_and_heal":
                continue
            code = str(item.get("code") or item.get("sku_id") or "").strip()[:64]
            if not code:
                continue
            try:
                if enqueue_pin_enrich(code, reason="media_health"):
                    enqueued += 1
                    enqueued_codes.append(code)
            except Exception:
                pass

        # Recompute counts from results when summary was omitted
        if not raw_summary and raw_results:
            for item in raw_results[:500]:
                if not isinstance(item, dict):
                    continue
                verdict = str(
                    item.get("action") or item.get("verdict") or item.get("status") or ""
                ).strip().lower()
                if verdict in ("ok", "clear_and_heal", "mirror_r2", "warn_only"):
                    summary[verdict] += 1

        set_metadata("media_health_summary", json.dumps(summary, separators=(",", ":")))
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)[:160]}), 500

    return jsonify({
        "ok": True,
        "enqueued": enqueued,
        "enqueued_codes": enqueued_codes[:50],
        "summary": summary,
    }), 200
