"""
revenue_tracker.py — Affiliate Revenue Ledger, CSV Export & Dashboard
======================================================================
Separates structured monthly reconciliation data from Telegram HTML formatting.

Three strictly separated money buckets (NEVER mixed):
  1. confirmed_payout_inr    — Verified partner payouts (e.g. Involve Asia approved API conversions)
  2. manual_logged_inr       — User-logged profits (EarnKaro, GrabCash, ExtraPe, Cuelinks)
  3. estimated_benchmark_inr — Synthetic benchmark (clicks × REVENUE_PER_CLICK_INR)

All ledger & CSV exports are strictly non-PII aggregate data.
"""

from __future__ import annotations

import csv
import datetime
import html as _html
import io

import config
from catalog_policy import FX_TO_INR, to_inr
from logger import get_logger

logger = get_logger(__name__)

IST_OFFSET = datetime.timedelta(hours=5, minutes=30)
IST_TZ = datetime.timezone(IST_OFFSET)

CSV_COLUMNS = (
    "month_ist",
    "source",
    "category",
    "clicks",
    "confirmed_payout_inr",
    "manual_logged_inr",
    "estimated_benchmark_inr",
    "notes",
)

FORBIDDEN_PII_COLUMNS = frozenset(
    {"chat_id", "user_id", "username", "phone", "email", "first_name", "last_name"}
)

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _get_revenue_per_click() -> float:
    return float(getattr(config, "REVENUE_PER_CLICK_INR", 25.0))


def _ist_now() -> datetime.datetime:
    """Return current timezone-aware datetime in IST (UTC+5:30)."""
    return datetime.datetime.now(datetime.timezone.utc).astimezone(IST_TZ)


def _ist_today() -> str:
    """Return today's date string in IST timezone (UTC+5:30)."""
    return _ist_now().strftime("%Y-%m-%d")


def _default_month_ist(now_ist: datetime.datetime | None = None) -> str:
    """Default month YYYY-MM in IST: previous completed month when run on the 1st."""
    dt = now_ist or _ist_now()
    if dt.day == 1:
        prev = dt.replace(day=1) - datetime.timedelta(days=1)
        return prev.strftime("%Y-%m")
    return dt.strftime("%Y-%m")


def _validate_month_ist(month_ist: str) -> str:
    text = str(month_ist or "").strip()
    if len(text) != 7 or text[4] != "-":
        raise ValueError(f"Invalid month_ist format (expected YYYY-MM): {month_ist!r}")
    year, month = int(text[:4]), int(text[5:7])
    if month < 1 or month > 12 or year < 2000 or year > 2100:
        raise ValueError(f"Out-of-range month_ist: {month_ist!r}")
    return f"{year:04d}-{month:02d}"


def _escape_csv_cell(value: object) -> str:
    """Neutralize spreadsheet formula injection on string values."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        if isinstance(value, float):
            return f"{value:.2f}"
        return str(value)
    text = str(value)
    if text and text[0] in FORMULA_PREFIXES:
        return "'" + text
    return text


def _build_default_ledger_rows(month_ist: str, benchmark_rate: float) -> list[dict]:
    """Read non-PII aggregate data from database, involve_asia, and runtime_config safely."""
    rows: list[dict] = []

    # 1. Aggregate merchant clicks for target IST month (synthetic benchmark kept separate)
    try:
        from database import _get_conn

        with _get_conn() as conn:
            click_rows = conn.execute(
                """
                SELECT COALESCE(NULLIF(LOWER(TRIM(merchant)), ''), 'unknown') AS m,
                       COUNT(*) AS cnt
                FROM link_clicks
                WHERE strftime('%Y-%m', clicked_at, '+5 hours', '+30 minutes') = ?
                GROUP BY m
                ORDER BY cnt DESC
                """,
                (month_ist,),
            ).fetchall()
        for merchant, clicks in click_rows:
            c = int(clicks or 0)
            rows.append(
                {
                    "month_ist": month_ist,
                    "source": str(merchant),
                    "category": "merchant_clicks_benchmark",
                    "clicks": c,
                    "confirmed_payout_inr": 0.0,
                    "manual_logged_inr": 0.0,
                    "estimated_benchmark_inr": round(c * benchmark_rate, 2),
                    "notes": f"Benchmark @ INR {benchmark_rate:.2f}/click (not real payout)",
                }
            )
    except Exception as e:
        logger.debug(f"[Revenue] Default ledger click query skipped: {e}")

    # 2. Confirmed partner payouts (Involve Asia approved conversions only)
    try:
        from involve_asia import has_api_credentials, fetch_conversions

        if has_api_credentials():
            ia = fetch_conversions(days=30)
            if ia.get("ok"):
                cur = str(ia.get("currency", "USD")).strip().upper() or "USD"
                approved = float(ia.get("approved_commission", 0.0) or 0.0)
                scope_note = "[rolling_30d_source]"
                if month_ist != _ist_now().strftime("%Y-%m"):
                    scope_note = f"[rolling_30d_source not filtered to {month_ist}]"
                if cur == "INR":
                    confirmed_inr: float | None = round(approved, 2)
                    note = f"{scope_note} Approved conversions={ia.get('conversions', 0)} (INR)"
                elif approved == 0.0 and cur in FX_TO_INR:
                    confirmed_inr = 0.0
                    note = f"{scope_note} Approved=0.00 {cur}"
                else:
                    converted = to_inr(approved, cur)
                    if converted is not None:
                        fx = float(FX_TO_INR[cur])
                        confirmed_inr = converted
                        note = f"{scope_note} Approved={approved:.2f} {cur} converted @ {fx:.2f}"
                    else:
                        # Unsupported FX currency (e.g. MYR/SGD/THB) — never multiply by USD FX.
                        confirmed_inr = None
                        note = (
                            f"{scope_note} UNSUPPORTED_FX={cur} "
                            f"(approved={approved:.2f} {cur} NOT converted; manual FX required)"
                        )
                rows.append(
                    {
                        "month_ist": month_ist,
                        "source": "involve_asia",
                        "category": "confirmed_payout",
                        "clicks": 0,
                        "confirmed_payout_inr": confirmed_inr,
                        "manual_logged_inr": 0.0,
                        "estimated_benchmark_inr": 0.0,
                        "notes": note,
                    }
                )
    except Exception as e:
        logger.debug(f"[Revenue] Involve Asia payout lookup skipped: {e}")

    # 3. Manually logged India affiliate profits (kept strictly in manual_logged_inr)
    try:
        from runtime_config import get_all_india_profits

        profits = get_all_india_profits()
        for partner in ("earnkaro", "grabcash", "extrape", "cuelinks"):
            amount, logged_at = profits.get(partner, (None, ""))
            if amount is not None:
                logged_str = str(logged_at or "").strip()
                scope_note = "[cumulative_manual_source]"
                if logged_str and not logged_str.startswith(month_ist):
                    scope_note = f"[cumulative_manual_source not scoped to {month_ist}]"
                note = f"{scope_note} Manually logged {logged_str}".strip()
                rows.append(
                    {
                        "month_ist": month_ist,
                        "source": partner,
                        "category": "manual_logged_profit",
                        "clicks": 0,
                        "confirmed_payout_inr": 0.0,
                        "manual_logged_inr": round(float(amount), 2),
                        "estimated_benchmark_inr": 0.0,
                        "notes": note,
                    }
                )
    except Exception as e:
        logger.debug(f"[Revenue] Manual India profits lookup skipped: {e}")

    return rows


def _sanitize_row(raw: dict, month_ist: str) -> dict:
    # Enforce zero PII keys even from custom store adapters
    pii_found = FORBIDDEN_PII_COLUMNS.intersection(str(k).lower() for k in raw.keys())
    if pii_found:
        raise ValueError(f"PII column(s) forbidden in revenue ledger: {sorted(pii_found)}")

    raw_confirmed = raw.get("confirmed_payout_inr", 0.0)
    confirmed_val = None if raw_confirmed is None else round(float(raw_confirmed or 0.0), 2)

    return {
        "month_ist": str(raw.get("month_ist") or month_ist),
        "source": str(raw.get("source") or "unknown"),
        "category": str(raw.get("category") or "general"),
        "clicks": max(0, int(raw.get("clicks", 0) or 0)),
        "confirmed_payout_inr": confirmed_val,
        "manual_logged_inr": round(float(raw.get("manual_logged_inr", 0.0) or 0.0), 2),
        "estimated_benchmark_inr": round(float(raw.get("estimated_benchmark_inr", 0.0) or 0.0), 2),
        "notes": str(raw.get("notes") or ""),
    }


def build_reconciliation_ledger(month_ist: str | None = None, store=None) -> dict:
    """
    Build a non-PII aggregate monthly reconciliation ledger in INR.
    Strictly separates confirmed_payout_inr, manual_logged_inr, and estimated_benchmark_inr.
    Optional `store` adapter may provide:
      - get_rows(month_ist) -> list[dict]
      - OR get_clicks_by_merchant(month_ist), get_confirmed_payouts(month_ist),
           get_manual_profits(month_ist), get_benchmark_rate()
    """
    now_ist = _ist_now()
    target_month = _validate_month_ist(month_ist) if month_ist else _default_month_ist(now_ist)
    benchmark_rate = _get_revenue_per_click()

    raw_rows: list[dict] = []
    if store is None:
        raw_rows = _build_default_ledger_rows(target_month, benchmark_rate)
    elif hasattr(store, "get_rows"):
        raw_rows = list(store.get_rows(target_month) or [])
    else:
        rate = float(store.get_benchmark_rate()) if hasattr(store, "get_benchmark_rate") else benchmark_rate
        if hasattr(store, "get_clicks_by_merchant"):
            for merchant, clicks in (store.get_clicks_by_merchant(target_month) or {}).items():
                c = int(clicks or 0)
                raw_rows.append(
                    {
                        "month_ist": target_month,
                        "source": str(merchant),
                        "category": "merchant_clicks_benchmark",
                        "clicks": c,
                        "confirmed_payout_inr": 0.0,
                        "manual_logged_inr": 0.0,
                        "estimated_benchmark_inr": round(c * rate, 2),
                        "notes": f"Benchmark @ INR {rate:.2f}/click (not real payout)",
                    }
                )
        if hasattr(store, "get_confirmed_payouts"):
            payouts = store.get_confirmed_payouts(target_month) or {}
            if isinstance(payouts, dict):
                for source, amt in payouts.items():
                    raw_rows.append(
                        {
                            "month_ist": target_month,
                            "source": str(source),
                            "category": "confirmed_payout",
                            "clicks": 0,
                            "confirmed_payout_inr": round(float(amt or 0.0), 2),
                            "manual_logged_inr": 0.0,
                            "estimated_benchmark_inr": 0.0,
                            "notes": "Confirmed partner payout",
                        }
                    )
            else:
                for entry in payouts:
                    raw_rows.append(dict(entry))
        if hasattr(store, "get_manual_profits"):
            for partner, val in (store.get_manual_profits(target_month) or {}).items():
                if isinstance(val, (tuple, list)):
                    amt, note = val[0], f"Manually logged {val[1]}".strip() if len(val) > 1 else "Manually logged"
                else:
                    amt, note = val, "Manually logged"
                if amt is None:
                    continue
                raw_rows.append(
                    {
                        "month_ist": target_month,
                        "source": str(partner),
                        "category": "manual_logged_profit",
                        "clicks": 0,
                        "confirmed_payout_inr": 0.0,
                        "manual_logged_inr": round(float(amt or 0.0), 2),
                        "estimated_benchmark_inr": 0.0,
                        "notes": note,
                    }
                )

    rows = [_sanitize_row(r, target_month) for r in raw_rows]

    confirmed_total = round(
        sum(r["confirmed_payout_inr"] for r in rows if r["confirmed_payout_inr"] is not None), 2
    )
    unconverted_count = sum(1 for r in rows if r["confirmed_payout_inr"] is None)
    manual_total = round(sum(r["manual_logged_inr"] for r in rows), 2)
    benchmark_total = round(sum(r["estimated_benchmark_inr"] for r in rows), 2)

    return {
        "month_ist": target_month,
        "currency": "INR",
        "generated_at_ist": now_ist.isoformat(),
        "confirmed_payout_inr": confirmed_total,
        "unconverted_payout_rows": unconverted_count,
        "manual_logged_inr": manual_total,
        "estimated_benchmark_inr": benchmark_total,
        "rows": rows,
    }


def render_reconciliation_csv(ledger: dict) -> str:
    """
    Pure function generating RFC 4180 CSV from a reconciliation ledger.
    Escapes spreadsheet formula injection (=, +, -, @, \\t, \\r) and forbids PII columns.
    """
    pii_in_header = FORBIDDEN_PII_COLUMNS.intersection(c.lower() for c in CSV_COLUMNS)
    assert not pii_in_header, f"Forbidden PII columns in CSV header: {sorted(pii_in_header)}"

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(CSV_COLUMNS)

    month_fallback = str(ledger.get("month_ist") or "")
    for raw_row in ledger.get("rows") or []:
        pii_found = FORBIDDEN_PII_COLUMNS.intersection(str(k).lower() for k in raw_row.keys())
        assert not pii_found, f"Forbidden PII column(s) in CSV row: {sorted(pii_found)}"

        row = _sanitize_row(raw_row, month_fallback)
        writer.writerow([_escape_csv_cell(row[col]) for col in CSV_COLUMNS])

    return buf.getvalue()


def refresh_revenue_log(date_str: str | None = None) -> int:
    """
    Recomputes daily click & benchmark estimate rows from link_clicks and saves to revenue_log.
    Note: est_revenue is strictly a benchmark estimate (clicks × REVENUE_PER_CLICK_INR).
    Returns total clicks processed.
    """
    if not getattr(config, "REVENUE_TRACKING_ENABLED", True):
        return 0

    date_str = date_str or _ist_today()
    try:
        from database import _get_conn

        with _get_conn() as conn:
            rows = conn.execute(
                """
                SELECT anime_name, COUNT(*) as clicks
                FROM link_clicks
                WHERE date(clicked_at, '+5 hours', '+30 minutes') = ?
                  AND anime_name IS NOT NULL AND anime_name != ''
                GROUP BY anime_name
                """,
                (date_str,),
            ).fetchall()

            rate = _get_revenue_per_click()
            total_clicks = 0
            for anime_name, clicks in rows:
                est_revenue = round(clicks * rate, 2)
                conn.execute(
                    """
                    INSERT INTO revenue_log (date_ist, anime_name, clicks, est_revenue)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(date_ist, anime_name) DO UPDATE SET
                        clicks = excluded.clicks,
                        est_revenue = excluded.est_revenue
                    """,
                    (date_str, anime_name, clicks, est_revenue),
                )
                total_clicks += clicks

            conn.commit()

        logger.debug(f"[Revenue] Refreshed revenue_log for {date_str}: {total_clicks} clicks")
        return total_clicks
    except Exception as e:
        logger.error(f"[Revenue] refresh_revenue_log failed: {e}")
        return 0


def build_revenue_dashboard(days: int = 30) -> str:
    """Builds the Telegram HTML message for /revenue command as a thin view over the ledger."""
    from database import get_revenue_summary

    refresh_revenue_log()

    ledger = build_reconciliation_ledger()
    data_7d = get_revenue_summary(days=7)
    data_30d = get_revenue_summary(days=days)

    today_str = _ist_today()
    try:
        from database import _get_conn

        with _get_conn() as conn:
            today_row = conn.execute(
                """
                SELECT COALESCE(SUM(clicks), 0)
                FROM revenue_log WHERE date_ist = ?
                """,
                (today_str,),
            ).fetchone()
        today_clicks = today_row[0] if today_row else 0
    except Exception:
        today_clicks = 0

    lines = [
        "💰 <b>Real Clicks &amp; Confirmed Earnings</b>",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"📅 <b>Today</b> ({_html.escape(today_str)})",
        f"  • Tracked Clicks: <b>{today_clicks}</b>",
        "",
        f"🧾 <b>Monthly Ledger ({_html.escape(ledger['month_ist'])})</b>",
        f"  • Confirmed Payouts: <b>₹{ledger['confirmed_payout_inr']:.2f}</b>",
        f"  • Manually Logged Profit: <b>₹{ledger['manual_logged_inr']:.2f}</b>",
        f"  • Benchmark Est. (not payout): <i>₹{ledger['estimated_benchmark_inr']:.2f}</i>",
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
