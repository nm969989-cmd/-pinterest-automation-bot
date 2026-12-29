"""
revenue_tracker.py — Affiliate Revenue Estimator & Dashboard
=============================================================
Estimates affiliate revenue from link_clicks data.
No Amazon API credentials needed — uses configurable revenue-per-click rate.

Revenue model:
  Est. Revenue = clicks × REVENUE_PER_CLICK_INR
  Default: ₹25 per click (~5% commission on avg ₹500 order)

New .env keys:
  REVENUE_PER_CLICK_INR=25.0      # INR earned per affiliate click
  REVENUE_TRACKING_ENABLED=true
"""

import datetime
import html as _html
from logger import get_logger
import config

logger = get_logger(__name__)

def _get_revenue_per_click() -> float:
    return float(getattr(config, "REVENUE_PER_CLICK_INR", 25.0))


def _ist_today() -> str:
    """Returns today's date string in IST timezone (UTC+5:30)."""
    return (
        datetime.datetime.utcnow() + datetime.timedelta(hours=5, minutes=30)
    ).strftime("%Y-%m-%d")


def refresh_revenue_log(date_str: str = None) -> int:
    """
    Recomputes revenue from link_clicks and saves to revenue_log table.
    Called daily from scheduler or on-demand via /revenue command.
    Returns total clicks processed.
    """
    if not getattr(config, "REVENUE_TRACKING_ENABLED", True):
        return 0

    date_str = date_str or _ist_today()
    try:
        from database import _get_conn

        with _get_conn() as conn:
            # Aggregate clicks by anime for the given IST date
            rows = conn.execute("""
                SELECT anime_name, COUNT(*) as clicks
                FROM link_clicks
                WHERE date(clicked_at, '+5 hours', '+30 minutes') = ?
                  AND anime_name IS NOT NULL AND anime_name != ''
                GROUP BY anime_name
            """, (date_str,)).fetchall()

            rate = _get_revenue_per_click()
            total_clicks = 0
            for anime_name, clicks in rows:
                est_revenue = round(clicks * rate, 2)
                # Atomic upsert using UNIQUE(date_ist, anime_name)
                conn.execute("""
                    INSERT INTO revenue_log (date_ist, anime_name, clicks, est_revenue)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(date_ist, anime_name) DO UPDATE SET
                        clicks = excluded.clicks,
                        est_revenue = excluded.est_revenue
                """, (date_str, anime_name, clicks, est_revenue))
                total_clicks += clicks

            conn.commit()

        logger.debug(f"[Revenue] Refreshed revenue_log for {date_str}: {total_clicks} clicks")
        return total_clicks
    except Exception as e:
        logger.error(f"[Revenue] refresh_revenue_log failed: {e}")
        return 0


def build_revenue_dashboard(days: int = 30) -> str:
    """Builds the Telegram HTML message for /revenue command."""
    from database import get_revenue_summary

    refresh_revenue_log()

    data_7d = get_revenue_summary(days=7)
    data_30d = get_revenue_summary(days=days)

    today_str = _ist_today()
    try:
        from database import _get_conn

        with _get_conn() as conn:
            today_row = conn.execute("""
                SELECT COALESCE(SUM(clicks), 0)
                FROM revenue_log WHERE date_ist = ?
            """, (today_str,)).fetchone()
        today_clicks = today_row[0] if today_row else 0
    except Exception:
        today_clicks = 0

    lines = [
        "💰 <b>Real Clicks &amp; Confirmed Earnings</b>",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"📅 <b>Today</b> ({_html.escape(today_str)})",
        f"  • Tracked Clicks: <b>{today_clicks}</b>",
        "",
        "📈 <b>7-Day Real Clicks</b>",
        f"  • Total Clicks: <b>{data_7d['total_clicks']}</b>",
        f"  • Avg/Day: <b>{round(data_7d['total_clicks'] / 7, 1)}</b> clicks/day",
        "",
        f"📊 <b>{days}-Day Real Clicks</b>",
        f"  • Total Clicks: <b>{data_30d['total_clicks']}</b>",
        f"  • Avg/Day: <b>{round(data_30d['total_clicks'] / max(1, days), 1)}</b> clicks/day",
        "",
        f"🏆 <b>Top Clicked Anime ({days}d)</b>",
    ]

    top_list = data_30d.get("by_anime", [])[:5]
    if top_list:
        for i, item in enumerate(top_list, start=1):
            lines.append(
                f"  {i}. <b>{_html.escape(str(item['anime']))}</b> — {item['clicks']} click{'s' if item['clicks'] != 1 else ''}"
            )
    else:
        lines.append("  <i>No anime clicks recorded yet.</i>")

    lines.append("")
    lines.append(f"🌏 <b>Involve Asia Confirmed Earnings ({days}d)</b>")
    try:
        from involve_asia import has_api_credentials, fetch_conversions
        if has_api_credentials():
            ia = fetch_conversions(days=days)
            if ia.get("ok"):
                cur = _html.escape(str(ia.get("currency", "USD")))
                lines.append(
                    f"  • Conversions: <b>{ia['conversions']}</b> | "
                    f"Approved: <b>{ia['approved_commission']} {cur}</b> | "
                    f"Pending: <b>{ia['pending_commission']} {cur}</b>"
                )
            else:
                lines.append(f"  • Status: <i>{_html.escape(str(ia.get('error', 'Unavailable')))}</i>")
        else:
            lines.append("  • Add <code>INVOLVE_ASIA_API_KEY</code> &amp; <code>INVOLVE_ASIA_API_SECRET</code> on Render for live commissions.")
    except Exception:
        lines.append("  • <i>Unavailable</i>")

    lines.append("")
    lines.append(f"📺 <b>Adsterra Live Earnings ({days}d)</b>")
    try:
        from adsterra_stats import has_api_token, fetch_adsterra_stats
        if has_api_token():
            ad = fetch_adsterra_stats(days=days)
            if ad.get("ok"):
                lines.append(
                    f"  • Impressions: <b>{ad['impressions']}</b> | "
                    f"Clicks: <b>{ad['clicks']}</b> | "
                    f"Revenue: <b>${ad['revenue']:.4f} USD</b>"
                )
            else:
                lines.append(f"  • Status: <i>{_html.escape(str(ad.get('error', 'Unavailable')))}</i>")
        else:
            lines.append("  • Add <code>ADSTERRA_API_TOKEN</code> on Render for live ad stats.")
    except Exception:
        lines.append("  • <i>Unavailable</i>")

    try:
        from runtime_config import (
            get_effective_earnkaro_url,
            get_all_india_profits,
            get_effective_grabcash_url,
            get_effective_extrape_url,
            get_effective_cuelinks_url,
            get_effective_impact_url,
        )
        ek_url = get_effective_earnkaro_url()
        profits = get_all_india_profits()
        ek_profit, ek_profit_at = profits.get("earnkaro", (None, ""))
        gc_profit, gc_profit_at = profits.get("grabcash", (None, ""))
        ep_profit, ep_profit_at = profits.get("extrape", (None, ""))
        cl_profit, cl_profit_at = profits.get("cuelinks", (None, ""))
        india_total = profits.get("total_inr")
        gc_url = get_effective_grabcash_url()
        ep_url = get_effective_extrape_url()
        cl_url = get_effective_cuelinks_url()
        im_url = get_effective_impact_url()
    except Exception:
        ek_url, gc_url, ep_url, cl_url, im_url, india_total = "", "", "", "", "", None
        ek_profit, ek_profit_at = None, ""
        gc_profit, gc_profit_at = None, ""
        ep_profit, ep_profit_at = None, ""
        cl_profit, cl_profit_at = None, ""
    ek_status = f"ON ({_html.escape(ek_url)})" if ek_url else "Not set (use /setearnkaro)"
    gc_status = f"ON ({_html.escape(gc_url)})" if gc_url else "Not set (use /setgrabcash)"
    ep_status = f"ON ({_html.escape(ep_url)})" if ep_url else "Not set (use /setextrape)"
    cl_status = f"ON ({_html.escape(cl_url)})" if cl_url else "Pending approval (use /setcuelinks)"
    im_status = f"ON ({_html.escape(im_url)})" if im_url else "Not set (use /setimpact)"
    ek_profit_str = (
        f"<b>₹{ek_profit:.2f}</b> (logged {_html.escape(ek_profit_at)})"
        if ek_profit is not None
        else "<i>Not logged yet — use /setprofit earnkaro &lt;amount&gt;</i>"
    )
    gc_profit_str = (
        f"<b>₹{gc_profit:.2f}</b> (logged {_html.escape(gc_profit_at)})"
        if gc_profit is not None
        else "<i>Not logged yet — use /setprofit grabcash &lt;amount&gt;</i>"
    )
    ep_profit_str = (
        f"<b>₹{ep_profit:.2f}</b> (logged {_html.escape(ep_profit_at)})"
        if ep_profit is not None
        else "<i>Not logged yet — use /setprofit extrape &lt;amount&gt;</i>"
    )
    cl_profit_str = (
        f"<b>₹{cl_profit:.2f}</b> (logged {_html.escape(cl_profit_at)})"
        if cl_profit is not None
        else "<i>Not logged yet — use /setprofit cuelinks &lt;amount&gt;</i>"
    )

    try:
        from database import get_merchant_click_counts
        mb = get_merchant_click_counts(days=days)
    except Exception:
        mb = {"today": {}, "week": {}, "period": {}, "total": {}}

    merchant_labels = [
        ("amazon_us", "🇺🇸 Amazon US"),
        ("amazon_in", "🇮🇳 Amazon IN"),
        ("earnkaro", "🇮🇳 EarnKaro (IN)"),
        ("grabcash", "💸 GrabCash (IN)"),
        ("extrape", "🪙 ExtraPe (IN)"),
        ("cuelinks", "🏷️ Cuelinks (IN)"),
        ("impact", "🌍 Impact/Global"),
        ("aliexpress", "🛍️ AliExpress"),
        ("shopee", "🧡 Shopee (SEA)"),
        ("ad", "⚡ Direct Ad"),
        ("displate", "🖼️ Displate"),
        ("wallpaper", "📱 Wallpaper"),
        ("amazon", "🛒 Amazon (legacy)"),
    ]
    merch_lines = []
    for key, label in merchant_labels:
        t_c = mb["today"].get(key, 0)
        w_c = mb["week"].get(key, 0)
        p_c = mb["period"].get(key, 0)
        a_c = mb["total"].get(key, 0)
        if key in ("earnkaro", "grabcash", "extrape", "cuelinks", "impact") or a_c > 0 or p_c > 0 or t_c > 0:
            merch_lines.append(f"  • {label}: <b>{t_c}</b> today | <b>{w_c}</b> (7d) | <b>{p_c}</b> ({days}d) | <b>{a_c}</b> all")

    ek_t, ek_w, ek_p, ek_a = (
        mb["today"].get("earnkaro", 0), mb["week"].get("earnkaro", 0),
        mb["period"].get("earnkaro", 0), mb["total"].get("earnkaro", 0),
    )
    gc_t, gc_w, gc_p, gc_a = (
        mb["today"].get("grabcash", 0), mb["week"].get("grabcash", 0),
        mb["period"].get("grabcash", 0), mb["total"].get("grabcash", 0),
    )
    ep_t, ep_w, ep_p, ep_a = (
        mb["today"].get("extrape", 0), mb["week"].get("extrape", 0),
        mb["period"].get("extrape", 0), mb["total"].get("extrape", 0),
    )
    cl_t, cl_w, cl_p, cl_a = (
        mb["today"].get("cuelinks", 0), mb["week"].get("cuelinks", 0),
        mb["period"].get("cuelinks", 0), mb["total"].get("cuelinks", 0),
    )
    im_t, im_w, im_p, im_a = (
        mb["today"].get("impact", 0), mb["week"].get("impact", 0),
        mb["period"].get("impact", 0), mb["total"].get("impact", 0),
    )

    lines.extend([
        "",
        "🏪 <b>Exact Clicks by Merchant</b>",
        *(merch_lines if merch_lines else ["  • <i>No merchant clicks recorded yet.</i>"]),
        "",
        "🛒 <b>Amazon Associates (Real Earnings)</b>",
        "  • <i>Amazon provides no free earnings API. View confirmed orders at:</i>",
        "  • US: https://affiliate-program.amazon.com",
        "  • IN: https://affiliate-program.amazon.in",
        "",
        "🇮🇳 <b>EarnKaro India (Real Profit — ₹10 min UPI/NEFT)</b>",
        f"  • Active Link: {ek_status}",
        f"  • Exact Clicks: <b>{ek_t}</b> today | <b>{ek_w}</b> (7d) | <b>{ek_p}</b> ({days}d) | <b>{ek_a}</b> all-time",
        f"  • Saved Profit: {ek_profit_str}",
        "  • <i>Pays per delivered order (₹0/click):</i> https://earnkaro.com/my-earnings",
        "",
        "💸 <b>GrabCash India (Real Profit — ₹10 min UPI/Bank)</b>",
        f"  • Active Link: {gc_status}",
        f"  • Exact Clicks: <b>{gc_t}</b> today | <b>{gc_w}</b> (7d) | <b>{gc_p}</b> ({days}d) | <b>{gc_a}</b> all-time",
        f"  • Saved Profit: {gc_profit_str}",
        "  • Earnings: https://grabcash.in/earnings/",
        "",
        "🪙 <b>ExtraPe India (Real Profit — ₹100 min UPI/Bank)</b>",
        f"  • Active Link: {ep_status}",
        f"  • Exact Clicks: <b>{ep_t}</b> today | <b>{ep_w}</b> (7d) | <b>{ep_p}</b> ({days}d) | <b>{ep_a}</b> all-time",
        f"  • Saved Profit: {ep_profit_str}",
        "",
        "🏷️ <b>Cuelinks India (Real Profit — ₹500 min NEFT/IMPS)</b>",
        f"  • Status: {cl_status}",
        f"  • Exact Clicks: <b>{cl_t}</b> today | <b>{cl_w}</b> (7d) | <b>{cl_p}</b> ({days}d) | <b>{cl_a}</b> all-time",
        f"  • Saved Profit: {cl_profit_str}",
        "  • Dashboard: https://www.cuelinks.com/profile",
        "",
        "🌍 <b>Impact / Global Partner (US/DE/GB)</b>",
        f"  • Status: {im_status}",
        f"  • Exact Clicks: <b>{im_t}</b> today | <b>{im_w}</b> (7d) | <b>{im_p}</b> ({days}d) | <b>{im_a}</b> all-time",
        *(
            ["", f"🇮🇳 <b>Combined Logged India Total:</b> <b>₹{india_total:.2f}</b>"]
            if india_total is not None
            else []
        ),
        "",
        "Use <code>/revenue 7</code> for weekly view, <code>/revenue 30</code> for monthly, or <code>/hub</code> for buttons.",
    ])
    return "\n".join(lines)
