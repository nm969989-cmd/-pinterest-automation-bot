"""
daily_digest.py — Automated Daily Performance Digest for Telegram
==================================================================
Compiles and delivers a daily performance summary directly to the Telegram
admin chat once per day (default 21:00 IST / customizable) and on-demand via
the /digest command.

Monitors:
  - Pinterest & Queue: Posts today vs target, queue buffer days, failed pins.
  - Funnel & Clicks: Bridge page visits, Pinterest referrals, Amazon clicks, CTR.
  - Top Performer: Best converting anime of the day.
  - Render Free Tier Health: RAM usage (MB / 512 MB), disk space, circuit breakers.

Deduplication:
  Uses SQLite bot_metadata ('last_daily_digest_date') so restarts/deploys on Render
  never send duplicate messages on the same day.
"""

import datetime
import html as _html
import time
from logger import get_logger

logger = get_logger(__name__)

# Platforms to inspect for circuit breaker status
_PLATFORMS = [
    "arena", "bluesky", "mastodon", "pixelfed", "raindrop",
    "freeimage", "imghippo", "wallhaven", "deviantart",
    "imgbb", "imagekit", "imgpile", "nostr", "diigo", "tumblr",
]



def _smart_truncate(text: str, max_len: int = 56) -> str:
    """Truncate on a word boundary and strip dangling punctuation before ellipsis."""
    if max_len <= 0:
        return ""
    if max_len == 1:
        return "…"
    s = " ".join(str(text or "").split()).strip()
    if len(s) <= max_len:
        return s
    cut = s[: max_len - 1].rsplit(" ", 1)[0].rstrip(" ,.;:(-/&")
    if not cut:
        cut = s[: max_len - 1].rstrip(" ,.;:(-/&")
    return f"{cut}…"


def _resolve_artwork_label(raw_name: str) -> str:
    """Map raw Amazon image filenames (e.g. 71-r-Iy8l-L._AC_UL640_.jpg) to product titles."""
    name = str(raw_name or "").strip()
    if not name:
        return ""
    low_clean = name.split("?", 1)[0].lower()
    if not low_clean.endswith((".jpg", ".jpeg", ".png", ".webp")):
        return _smart_truncate(name, 48)
    try:
        from database import _get_conn
        esc_name = name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT title, anime_name FROM tracked_links WHERE image_url LIKE ? ESCAPE '\\' LIMIT 1",
                (f"%{esc_name}%",),
            ).fetchone()
            if row:
                title = str(row[0] or "").strip()
                anime = str(row[1] or "").strip()
                if title and title.lower() not in ("anime product", "anime merchandise"):
                    return _smart_truncate(title, 48)
                if anime and anime.lower() != "anime":
                    return f"{anime} Artwork"
    except Exception as exc:
        logger.debug(f"[DailyDigest] artwork label resolve skipped: {exc}")
    return _smart_truncate(name, 30)


def _get_ist_now() -> datetime.datetime:
    """Returns current datetime in Indian Standard Time (UTC + 5:30)."""
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(hours=5, minutes=30)


def _country_flag(code: str) -> str:
    """Converts 2-letter ISO country code to emoji flag."""
    if not code or len(code) != 2:
        return "🌍"
    try:
        code = code.upper()
        return chr(ord(code[0]) + 127397) + chr(ord(code[1]) + 127397)
    except Exception:
        return "🌍"


def _get_weak_ctr_pins(min_views: int = 10, days: int = 7, limit: int = 3) -> list:
    """
    Return up to `limit` tracked /p/<code> pins with >= `min_views` bridge visits
    and 0 merchant clicks in the last `days` days.
    """
    try:
        from database import _get_conn
        offset = f"-{max(1, int(days))} days"
        with _get_conn() as conn:
            rows = conn.execute(
                """
                SELECT bv.code,
                       MAX(COALESCE(bv.anime_name, 'Anime')) AS anime_name,
                       MAX(COALESCE(bv.title, '')) AS title,
                       COUNT(*) AS views
                FROM bridge_visits bv
                LEFT JOIN (
                    SELECT code, COUNT(*) AS clicks
                    FROM link_clicks
                    WHERE clicked_at >= datetime('now', ?)
                    GROUP BY code
                ) lc ON bv.code = lc.code
                WHERE bv.visited_at >= datetime('now', ?)
                  AND bv.code IS NOT NULL AND bv.code != ''
                  AND COALESCE(lc.clicks, 0) = 0
                GROUP BY bv.code
                HAVING COUNT(*) >= ?
                ORDER BY views DESC
                LIMIT ?
                """,
                (offset, offset, int(min_views), int(limit)),
            ).fetchall()
            return [(str(r[0]), str(r[1] or "Anime"), str(r[2] or ""), int(r[3] or 0)) for r in rows]
    except Exception as e:
        logger.debug(f"[DailyDigest] Weak CTR lookup skipped: {e}")
        return []


def build_daily_digest_message(date_str: str = None) -> str:
    """
    Assembles a comprehensive, clean Markdown performance report from
    local SQLite, analytics, and system health checks.
    """
    now_ist = _get_ist_now()
    today_str = date_str or now_ist.strftime("%Y-%m-%d")
    display_date = now_ist.strftime("%d %b %Y")

    # 1. Posting & Queue stats
    try:
        import config
        from database import count_posts_today, get_queue_counts, count_dead_letter_pins

        posts_today = count_posts_today(today_str)
        try:
            from scheduler import _get_max_posts
            max_posts = _get_max_posts()
        except Exception:
            max_posts = getattr(config, "MAX_POSTS_PER_DAY", 5)
        queue_counts = get_queue_counts()
        q_total = queue_counts.get("total", 0)
        q_new = queue_counts.get("new", 0)
        dead_letter = count_dead_letter_pins()

        # Content buffer in days
        buffer_days = round(q_total / max(1, max_posts), 1) if q_total > 0 else 0.0
    except Exception as e:
        logger.warning(f"[DailyDigest] Failed gathering queue stats: {e}")
        posts_today, max_posts, q_total, q_new, dead_letter, buffer_days = 0, 5, 0, 0, 0, 0.0

    # 2. Funnel & Analytics
    try:
        from pinterest_analytics import get_analytics_summary
        analytics = get_analytics_summary(days=7)
        today_visits = analytics.get("today_visits", 0)
        today_clicks = analytics.get("today_clicks", 0)
        today_ctr = round(today_clicks / max(1, today_visits) * 100, 1) if today_visits > 0 else 0.0

        bridge_total_7d = analytics.get("bridge_visits", 0)
        clicks_7d = analytics.get("amazon_clicks", 0)
        ctr_7d = analytics.get("ctr", 0.0)
        pint_visits = analytics.get("pinterest_visits", 0)
        pint_rate = analytics.get("pint_rate", 0.0)
        top_anime_list = analytics.get("top_anime", [])
    except Exception as e:
        logger.warning(f"[DailyDigest] Failed gathering analytics: {e}")
        today_visits, today_clicks, today_ctr = 0, 0, 0.0
        bridge_total_7d, clicks_7d, ctr_7d, pint_visits, pint_rate = 0, 0, 0.0, 0, 0.0
        top_anime_list = []

    # 3. Top Performer
    top_performer_text = "None recorded yet today"
    if top_anime_list:
        name, visits, p_vis = top_anime_list[0]
        safe_name = _html.escape(str(name))
        top_performer_text = f"<b>{safe_name}</b> ({visits} visits"
        if p_vis:
            top_performer_text += f", {p_vis} from Pinterest"
        top_performer_text += ")"
    today_merch_breakdown = ""
    today_countries_str = ""
    est_rev_str = ""
    earnkaro_line = ""
    top_image_str = ""
    try:
        from database import get_click_stats
        c_stats = get_click_stats()
        tbm = c_stats.get("today_by_merchant", {})
        if tbm and sum(tbm.values()) > 0:
            parts = []
            if tbm.get("amazon_in"): parts.append(f"🇮🇳 {tbm['amazon_in']} Amazon IN")
            if tbm.get("amazon"): parts.append(f"🛒 {tbm['amazon']} Amazon")
            if tbm.get("amazon_us"): parts.append(f"🇺🇸 {tbm['amazon_us']} Amazon US")
            if tbm.get("earnkaro"): parts.append(f"🇮🇳 {tbm['earnkaro']} EarnKaro")
            if tbm.get("cuelinks"): parts.append(f"🏷️ {tbm['cuelinks']} Cuelinks")
            if tbm.get("grabcash"): parts.append(f"💸 {tbm['grabcash']} GrabCash")
            if tbm.get("extrape"): parts.append(f"🪙 {tbm['extrape']} ExtraPe")
            if tbm.get("impact"): parts.append(f"🌍 {tbm['impact']} Impact")
            if tbm.get("aliexpress"): parts.append(f"🛍️ {tbm['aliexpress']} AliExpress")
            shopee_cnt = sum(
                int(v or 0) for k, v in tbm.items()
                if k == "shopee" or k.startswith("shopee_")
            )
            if shopee_cnt: parts.append(f"🧡 {shopee_cnt} Shopee")
            if tbm.get("ad"): parts.append(f"⚡ {tbm['ad']} Ad")
            if tbm.get("displate"): parts.append(f"🖼️ {tbm['displate']} Displate")
            if tbm.get("wallpaper"): parts.append(f"📱 {tbm['wallpaper']} Wallpaper")
            if parts:
                today_merch_breakdown = f" ({' | '.join(parts)})"

        # Top Countries Breakdown
        tc = c_stats.get("top_countries", [])
        if tc:
            tc_parts = [f"{_country_flag(c[0])} {_html.escape(str(c[0]))} ({c[1]})" for c in tc[:4] if c[0]]
            if tc_parts:
                today_countries_str = " · ".join(tc_parts)

        # Real earnings ONLY (no fake click-based estimates)
        real_parts = []
        try:
            from involve_asia import has_api_credentials, fetch_conversions
            if has_api_credentials():
                ia = fetch_conversions(days=7)
                if ia.get("ok"):
                    cur = _html.escape(str(ia.get("currency", "USD")))
                    real_parts.append(
                        f"IA (7d): {ia['approved_commission']} {cur} approved ({ia['pending_commission']} {cur} pending · {ia['conversions']} conv)"
                    )
        except Exception:
            pass
        if real_parts:
            est_rev_str = " | ".join(real_parts)

        # Top Artwork (human-readable product title instead of raw .jpg filename)
        ti = c_stats.get("top_images", [])
        if ti and ti[0][0]:
            art_label = _resolve_artwork_label(str(ti[0][0]))
            top_image_str = f"{_html.escape(art_label)} ({ti[0][3]} clicks)"

        if not top_anime_list and c_stats.get("top_anime"):
            c_name, c_cnt = c_stats["top_anime"][0]
            top_performer_text = f"<b>{_html.escape(str(c_name))}</b> ({c_cnt} affiliate click{'s' if c_cnt != 1 else ''})"
    except Exception:
        pass

    try:
        from runtime_config import get_effective_earnkaro_url, get_all_india_profits
        ek_url = get_effective_earnkaro_url()
        profits = get_all_india_profits()
        ek_profit = profits.get("total_inr")
    except Exception:
        ek_url, ek_profit = "", None
    try:
        from database import get_merchant_click_counts
        _mb = get_merchant_click_counts(days=7)
        ek_today = _mb["today"].get("earnkaro", 0)
        ek_7d = _mb["week"].get("earnkaro", 0)
    except Exception:
        ek_today, ek_7d = 0, 0
    if ek_url:
        profit_part = f" · India Total: <b>₹{ek_profit:.2f}</b>" if ek_profit is not None else ""
        earnkaro_line = (
            f"  • EarnKaro India: <b>ON</b> ({ek_today} today / {ek_7d} 7d clicks{profit_part}) · "
            f"<a href=\"https://earnkaro.com/my-earnings\">Check Profit (₹)</a>"
        )
    else:
        earnkaro_line = "  • EarnKaro India: <i>Not set (/setearnkaro)</i>"

    # 4. Render Free-Tier Health
    try:
        from crash_protection import get_memory_mb, get_disk_usage_mb
        raw_mem = get_memory_mb()
        raw_dl = get_disk_usage_mb("downloads")
        raw_pr = get_disk_usage_mb("processed")
        mem_mb = round(float(raw_mem or 0.0), 1)
        disk_mb = round(float(raw_dl or 0.0) + float(raw_pr or 0.0), 1)
        mem_pct = round((mem_mb / 512.0) * 100, 1) if mem_mb > 0 else 0.0
        mem_status = "🟢" if mem_mb < 350 else ("🟡" if mem_mb < 450 else "🔴 HIGH")
    except Exception as e:
        logger.warning(f"[DailyDigest] Failed gathering system stats: {e}")
        mem_mb, mem_pct, disk_mb, mem_status = 0.0, 0.0, 0.0, "⚪"

    # 5. Circuit Breaker status
    active_platforms = 0
    cooling_platforms = []
    try:
        from circuit_breaker import is_cooling_down
        for plat in _PLATFORMS:
            cooling, reason, rem = is_cooling_down(plat)
            if cooling:
                cooling_platforms.append(f"{plat} ({rem}h left)")
            else:
                active_platforms += 1
    except Exception as e:
        logger.warning(f"[DailyDigest] Failed checking circuit breakers: {e}")
        active_platforms = len(_PLATFORMS)

    breaker_text = f"{active_platforms}/{len(_PLATFORMS)} online"
    if cooling_platforms:
        breaker_text += f" ⚠️ ({_html.escape(', '.join(cooling_platforms))})"

    # Assemble report (HTML parse_mode — never breaks on _ or * in titles/filenames)
    post_icon = "✅" if posts_today >= max_posts else "⏳"
    lines = [
        f"📊 <b>Daily Performance Digest</b> — {_html.escape(display_date)}",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "📌 <b>Pinterest &amp; Scheduling</b>",
        f"  • Posted Today: <b>{posts_today}</b> / {max_posts} pins {post_icon}",
        f"  • Remaining Queue: <b>{q_total}</b> pins (~{buffer_days} days buffer)",
        f"  • Priority Queue: <b>{q_new}</b> fresh pin{'s' if q_new != 1 else ''}",
    ]

    if dead_letter > 0:
        lines.append(f"  • ⚠️ Dead-Letter (Failed): <b>{dead_letter}</b> pins")

    # Only display Bridge -> Click CTR when bridge visits >= clicks (avoid skewed 3500% CTR from direct /r/ hits)
    daily_ctr_line = (
        f"  • Daily Bridge CTR: <b>{today_ctr}%</b> 🎯"
        if (today_visits > 0 and today_clicks <= today_visits)
        else "  • Daily Bridge CTR: <i>Direct /r/ traffic bypassed /p/</i>"
    )
    week_funnel_line = (
        f"  • 7-Day Funnel: {bridge_total_7d} visits → {clicks_7d} clicks ({ctr_7d}% CTR)"
        if (bridge_total_7d > 0 and clicks_7d <= bridge_total_7d)
        else f"  • 7-Day Totals: {bridge_total_7d} bridge visits | {clicks_7d} tracked clicks"
    )

    funnel_lines = [
        "",
        "🌐 <b>Real Traffic &amp; Earnings</b>",
        f"  • Bridge Page Visits: <b>{today_visits}</b> today",
        f"  • Referrer from Pinterest: <b>{pint_rate}%</b>",
        f"  • Tracked Clicks: <b>{today_clicks}</b> today{today_merch_breakdown}",
        daily_ctr_line,
        week_funnel_line,
    ]
    if est_rev_str:
        funnel_lines.append(f"  • Real Earnings: <b>{est_rev_str}</b> 💰")
    else:
        funnel_lines.append("  • Real Earnings: <i>Check Amazon Associates / EarnKaro / Involve Asia API</i>")
    funnel_lines.append(earnkaro_line)
    try:
        from database import get_clicks_24h_by_source
        src24 = get_clicks_24h_by_source()
        funnel_lines.append(
            f"  • Click Sources (24h): CF Edge <b>{src24.get('cf', 0)}</b> · "
            f"Pinterest <b>{src24.get('pin', 0)}</b> · Telegram <b>{src24.get('tg', 0)}</b>"
        )
    except Exception:
        pass
    try:
        from database import get_site_monitoring_stats
        mon = get_site_monitoring_stats(24)
        top_oos = mon.get("top_oos_codes") or []
        edge_d1_24h = int(mon.get("edge_redirect_clicks") or 0)
        if mon.get("pageviews", 0) > 0 or mon.get("searches", 0) > 0 or mon.get("buy_clicks", 0) > 0 or edge_d1_24h > 0 or top_oos:
            funnel_lines.append(
                f"  • 🌐 Website (24h): <b>{mon.get('pageviews', 0)}</b> views · "
                f"<b>{mon.get('unique_visitors', 0)}</b> visitors · "
                f"<b>{mon.get('searches', 0)}</b> searches · "
                f"<b>{mon.get('buy_clicks', 0)}</b> buy clicks"
            )
            if edge_d1_24h > 0:
                funnel_lines.append(f"  • ⚡ Edge Redirect Clicks (24h, D1-synced): <b>{edge_d1_24h}</b>")
            if mon.get("zero_result_queries"):
                ztxt = ", ".join(f"{_html.escape(q)} ({c})" for q, c in mon["zero_result_queries"][:3])
                funnel_lines.append(f"  • 🔍 0-Result Searches: <i>{ztxt}</i>")
            if top_oos:
                non_test_oos = mon.get("oos_non_test_reports")
                if non_test_oos is None:
                    non_test_oos = sum(int(c or 0) for _, c in top_oos)
                otxt = ", ".join(f"<code>{_html.escape(str(code))}</code> ({int(cnt)})" for code, cnt in top_oos[:5])
                funnel_lines.append(f"  • ⚠️ Top OOS Codes ({int(non_test_oos)} non-test): {otxt}")
    except Exception:
        pass
    if today_countries_str:
        funnel_lines.append(f"  • Top Visitor Countries: <b>{today_countries_str}</b> 🌍")
    lines.extend(funnel_lines)

    try:
        from database import get_backlink_stats
        b_stats = get_backlink_stats()
        if b_stats.get("total", 0) > 0 or b_stats.get("today", 0) > 0:
            lines.append(f"  • SEO Backlinks: <b>{b_stats.get('today', 0)}</b> today ({b_stats['total']} all-time across {len(_PLATFORMS)} platforms)")
    except Exception:
        pass

    top_content_lines = [
        "",
        "🏆 <b>Top Content</b>",
        f"  • {top_performer_text}",
    ]
    if top_image_str:
        top_content_lines.append(f"  • Top Artwork: <b>{top_image_str}</b> 🖼️")
    try:
        from database import get_top_clicked_products
        top_prods = get_top_clicked_products(days=7, limit=5)
        if top_prods:
            top_content_lines.append("  • <b>Top Clicked Products (7d):</b>")
            for tp in top_prods:
                raw_t = str(tp.get("title") or "").strip()
                if raw_t.lower() in ("", "anime product", "anime merchandise"):
                    disp_t = "Anime Product (pending enrich)"
                else:
                    disp_t = _smart_truncate(raw_t, 56)
                top_content_lines.append(
                    f"    - <code>{_html.escape(tp['code'])}</code> {_html.escape(disp_t)} (<b>{tp['clicks']}</b>)"
                )
    except Exception:
        pass
    lines.extend(top_content_lines)

    try:
        from database import get_top_clicked_series_and_categories
        sc = get_top_clicked_series_and_categories(7, limit=3)
        total_sc = int(sc.get("total_clicks") or 0)
        if total_sc > 0:
            lines.append("")
            lines.append(f"📊 <b>Top Series &amp; Categories (7d · {total_sc} clicks)</b>")
            s_rows = sc.get("series") or []
            c_rows = sc.get("categories") or []
            if s_rows:
                s_txt = ", ".join(f"{_html.escape(str(n))} ({int(c)})" for n, c in s_rows)
                lines.append(f"  • Series: {s_txt}")
            if c_rows:
                c_txt = ", ".join(f"{_html.escape(str(n))} ({int(c)})" for n, c in c_rows)
                lines.append(f"  • Categories: {c_txt}")
    except Exception:
        pass

    weak_pins = _get_weak_ctr_pins(min_views=10, days=7, limit=3)
    if weak_pins:
        lines.append("")
        lines.append("⚠️ <b>Low-CTR Titles (7d: ≥10 views, 0 clicks)</b>")
        for w_code, w_anime, w_title, w_views in weak_pins:
            label = _html.escape((w_title or w_anime)[:45])
            safe_code = _html.escape(w_code)
            lines.append(
                f"  • <code>{safe_code}</code> — {label} (<b>{w_views}</b> views, 0 clicks)"
            )
        lines.append("  <i>Tip: rename weak titles or add /setanime_in deep links.</i>")

    quota_line = ""
    try:
        from quota_guard import get_quota_summary
        qs = get_quota_summary(render_memory_mb=mem_mb)
        cf_kv_pct = qs["platforms"]["cloudflare"]["kv_writes"]["pct"]
        rn_bw_pct = qs["platforms"]["render"]["bandwidth_mb"]["pct"]
        ib_eg_pct = qs["platforms"]["instabox"]["egress_mb"]["pct"]
        alerts = qs.get("alerts") or []
        badge = "🟢" if not alerts else ("🔴" if any("hard_stop" in a for a in alerts) else "🟡")
        quota_line = f"  • Free-Tier Budget (90/95% cap): Render BW {rn_bw_pct}% · CF KV {cf_kv_pct}% · InstaBox {ib_eg_pct}% {badge}"
    except Exception:
        quota_line = ""

    lines.extend([
        "",
        "🛡️ <b>Render Free-Tier Health</b>",
        f"  • RAM: <b>{mem_mb} MB</b> / 512 MB ({mem_pct}%) {mem_status}",
        f"  • Ephemeral Disk: <b>{disk_mb} MB</b>",
        f"  • Platform Breakers: <b>{breaker_text}</b>",
    ])
    if quota_line:
        lines.append(quota_line)
    lines.extend([
        "",
        "💡 <i>Use /queue to inspect pending pins or /revenue for earnings.</i>",
    ])

    return "\n".join(lines)


_last_failed_attempt_ts: float = 0.0
_RETRY_BACKOFF_SEC = 600  # after a failed delivery, wait 10 min before the scheduler retries


def send_daily_digest(force: bool = False) -> bool:
    """
    Sends the formatted daily performance digest to the admin chat.
    If force=False, checks whether today's digest was already sent.
    Returns True if sent, False if skipped.
    """
    now_ist = _get_ist_now()
    today_str = now_ist.strftime("%Y-%m-%d")

    from database import get_metadata, set_metadata

    last_sent = get_metadata("last_daily_digest_date", "").strip()
    if not force and last_sent == today_str:
        logger.info(f"[DailyDigest] Digest for {today_str} was already sent. Skipping.")
        return False
    global _last_failed_attempt_ts
    if not force and time.time() - _last_failed_attempt_ts < _RETRY_BACKOFF_SEC:
        return False

    try:
        report = build_daily_digest_message(date_str=today_str)
        from telegram_bot import notify_admin_confirmed
        if not notify_admin_confirmed(report, parse_mode="HTML"):
            # Not delivered: leave the 'sent' flag unset so the next scheduler tick retries.
            logger.warning(f"[DailyDigest] Digest for {today_str} was not delivered; will retry.")
            _last_failed_attempt_ts = time.time()
            return False
        set_metadata("last_daily_digest_date", today_str)
        logger.info(f"[DailyDigest] Successfully delivered daily performance digest for {today_str}.")
        return True
    except Exception as e:
        logger.error(f"[DailyDigest] Failed to send daily digest: {e}", exc_info=True)
        return False


def check_and_send_scheduled_digest() -> bool:
    """
    Called from the scheduler loop. Checks if the scheduled digest time
    has arrived for today (IST) and sends if not already sent.
    """
    try:
        import config
        if not getattr(config, "DAILY_DIGEST_ENABLED", True):
            return False

        target_time = getattr(config, "DAILY_DIGEST_TIME", "21:00").strip()
        now_ist = _get_ist_now()
        current_time = now_ist.strftime("%H:%M")

        # Has the scheduled time arrived?
        if current_time >= target_time:
            today_str = now_ist.strftime("%Y-%m-%d")
            from database import get_metadata
            last_sent = get_metadata("last_daily_digest_date", "").strip()

            if last_sent != today_str:
                logger.info(
                    f"[DailyDigest] Triggering scheduled digest (current: {current_time} IST, target: {target_time} IST)"
                )
                return send_daily_digest(force=False)

    except Exception as e:
        logger.warning(f"[DailyDigest] Scheduled check error: {e}")

    return False
