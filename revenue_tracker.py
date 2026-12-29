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
    """Builds the Telegram Markdown message for /revenue command."""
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
        "💰 *Real Clicks & Confirmed Earnings*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"📅 *Today* ({today_str})",
        f"  • Tracked Clicks: *{today_clicks}*",
        "",
        "📈 *7-Day Real Clicks*",
        f"  • Total Clicks: *{data_7d['total_clicks']}*",
        f"  • Avg/Day: *{round(data_7d['total_clicks'] / 7, 1)}* clicks/day",
        "",
        f"📊 *{days}-Day Real Clicks*",
        f"  • Total Clicks: *{data_30d['total_clicks']}*",
        f"  • Avg/Day: *{round(data_30d['total_clicks'] / max(1, days), 1)}* clicks/day",
        "",
        f"🏆 *Top Clicked Anime ({days}d)*",
    ]

    top_list = data_30d.get("by_anime", [])[:5]
    if top_list:
        for i, item in enumerate(top_list, start=1):
            lines.append(
                f"  {i}. *{item['anime']}* — {item['clicks']} click{'s' if item['clicks'] != 1 else ''}"
            )
    else:
        lines.append("  _No anime clicks recorded yet._")

    lines.append("")
    lines.append(f"🌏 *Involve Asia Confirmed Earnings ({days}d)*")
    try:
        from involve_asia import has_api_credentials, fetch_conversions
        if has_api_credentials():
            ia = fetch_conversions(days=days)
            if ia.get("ok"):
                cur = ia.get("currency", "USD")
                lines.append(
                    f"  • Conversions: *{ia['conversions']}* | "
                    f"Approved: *{ia['approved_commission']} {cur}* | "
                    f"Pending: *{ia['pending_commission']} {cur}*"
                )
            else:
                lines.append(f"  • Status: _{ia.get('error', 'Unavailable')}_")
        else:
            lines.append("  • Add `INVOLVE_ASIA_API_KEY` & `INVOLVE_ASIA_API_SECRET` on Render for live commissions.")
    except Exception:
        lines.append("  • _Unavailable_")

    lines.append("")
    lines.append(f"📺 *Adsterra Live Earnings ({days}d)*")
    try:
        from adsterra_stats import has_api_token, fetch_adsterra_stats
        if has_api_token():
            ad = fetch_adsterra_stats(days=days)
            if ad.get("ok"):
                lines.append(
                    f"  • Impressions: *{ad['impressions']}* | "
                    f"Clicks: *{ad['clicks']}* | "
                    f"Revenue: *${ad['revenue']:.4f} USD*"
                )
            else:
                lines.append(f"  • Status: _{ad.get('error', 'Unavailable')}_")
        else:
            lines.append("  • Add `ADSTERRA_API_TOKEN` on Render for live ad stats.")
    except Exception:
        lines.append("  • _Unavailable_")

    try:
        from runtime_config import (
            get_effective_earnkaro_url,
            get_all_india_profits,
            get_effective_grabcash_url,
            get_effective_cuelinks_url,
        )
        ek_url = get_effective_earnkaro_url()
        profits = get_all_india_profits()
        ek_profit, ek_profit_at = profits.get("earnkaro", (None, ""))
        gc_profit, gc_profit_at = profits.get("grabcash", (None, ""))
        cl_profit, cl_profit_at = profits.get("cuelinks", (None, ""))
        india_total = profits.get("total_inr")
        gc_url = get_effective_grabcash_url()
        cl_url = get_effective_cuelinks_url()
    except Exception:
        ek_url, gc_url, cl_url, india_total = "", "", "", None
        ek_profit, ek_profit_at = None, ""
        gc_profit, gc_profit_at = None, ""
        cl_profit, cl_profit_at = None, ""
    ek_status = f"ON ({ek_url})" if ek_url else "Not set (use /setearnkaro)"
    gc_status = f"ON ({gc_url})" if gc_url else "Not set (use /setgrabcash)"
    cl_status = f"ON ({cl_url})" if cl_url else "Pending approval (use /setcuelinks)"
    ek_profit_str = (
        f"*₹{ek_profit:.2f}* (logged {ek_profit_at})"
        if ek_profit is not None
        else "_Not logged yet — use /setprofit earnkaro <amount>_"
    )
    gc_profit_str = (
        f"*₹{gc_profit:.2f}* (logged {gc_profit_at})"
        if gc_profit is not None
        else "_Not logged yet — use /setprofit grabcash <amount>_"
    )
    cl_profit_str = (
        f"*₹{cl_profit:.2f}* (logged {cl_profit_at})"
        if cl_profit is not None
        else "_Not logged yet — use /setprofit cuelinks <amount>_"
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
        if key in ("earnkaro", "grabcash", "cuelinks") or a_c > 0 or p_c > 0 or t_c > 0:
            merch_lines.append(f"  • {label}: *{t_c}* today | *{w_c}* (7d) | *{p_c}* ({days}d) | *{a_c}* all")

    ek_t, ek_w, ek_p, ek_a = (
        mb["today"].get("earnkaro", 0), mb["week"].get("earnkaro", 0),
        mb["period"].get("earnkaro", 0), mb["total"].get("earnkaro", 0),
    )
    gc_t, gc_w, gc_p, gc_a = (
        mb["today"].get("grabcash", 0), mb["week"].get("grabcash", 0),
        mb["period"].get("grabcash", 0), mb["total"].get("grabcash", 0),
    )
    cl_t, cl_w, cl_p, cl_a = (
        mb["today"].get("cuelinks", 0), mb["week"].get("cuelinks", 0),
        mb["period"].get("cuelinks", 0), mb["total"].get("cuelinks", 0),
    )

    lines.extend([
        "",
        f"🏪 *Exact Clicks by Merchant*",
        *(merch_lines if merch_lines else ["  • _No merchant clicks recorded yet._"]),
        "",
        "🛒 *Amazon Associates (Real Earnings)*",
        "  • _Amazon provides no free earnings API. View confirmed orders at:_",
        "  • US: https://affiliate-program.amazon.com",
        "  • IN: https://affiliate-program.amazon.in",
        "",
        "🇮🇳 *EarnKaro India (Real Profit — ₹10 min UPI/NEFT)*",
        f"  • Active Link: {ek_status}",
        f"  • Exact Clicks: *{ek_t}* today | *{ek_w}* (7d) | *{ek_p}* ({days}d) | *{ek_a}* all-time",
        f"  • Saved Profit: {ek_profit_str}",
        "  • _Pays per delivered order (₹0/click):_ https://earnkaro.com/my-earnings",
        "",
        "💸 *GrabCash India (Real Profit — ₹10 min UPI/Bank)*",
        f"  • Active Link: {gc_status}",
        f"  • Exact Clicks: *{gc_t}* today | *{gc_w}* (7d) | *{gc_p}* ({days}d) | *{gc_a}* all-time",
        f"  • Saved Profit: {gc_profit_str}",
        "  • Earnings: https://grabcash.in/earnings/",
        "",
        "🏷️ *Cuelinks India (Real Profit — ₹500 min NEFT/IMPS)*",
        f"  • Status: {cl_status}",
        f"  • Exact Clicks: *{cl_t}* today | *{cl_w}* (7d) | *{cl_p}* ({days}d) | *{cl_a}* all-time",
        f"  • Saved Profit: {cl_profit_str}",
        "  • Dashboard: https://www.cuelinks.com/profile",
        *(
            ["", f"🇮🇳 *Combined Logged India Total:* *₹{india_total:.2f}*"]
            if india_total is not None
            else []
        ),
        "",
        "Use `/revenue 7` for weekly view, `/revenue 30` for monthly, or `/hub` for buttons.",
    ])
    return "\n".join(lines)
