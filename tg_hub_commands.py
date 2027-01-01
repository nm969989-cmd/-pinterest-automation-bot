"""
tg_hub_commands.py — Interactive /hub Inline Panel & Unified Profit Logger
==========================================================================
Keeps all India UPI/bank, InstaBox, Growth, and Tumblr actions reachable via
inline buttons — permanently bypassing Telegram's 100-command menu limit.
"""

import asyncio
import html as _html
import re as _re
import runtime_config
from ops_scorecard import _safe_cb

_SKU_RE = _re.compile(r"^[A-Za-z0-9_-]{3,24}$")
_OPTOUT_NOTICE = "Opt out anytime: /unwatch or /delete_my_data (instant hard-delete)."


def _build_hub_keyboard():
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🇮🇳 India Stack", callback_data="hub:india"),
            InlineKeyboardButton("💰 Log ₹ Profit", callback_data="hub:profit"),
        ],
        [
            InlineKeyboardButton("⚙️ InstaBox Scan", callback_data="hub:ib_scan"),
            InlineKeyboardButton("🧪 Smoke Test", callback_data="hub:smoke"),
        ],
        [
            InlineKeyboardButton("👗 IN Deals", callback_data="hub:in_deals"),
            InlineKeyboardButton("🔥 AniList Sync", callback_data="hub:anilist"),
        ],
        [
            InlineKeyboardButton("📡 RSS Feeds", callback_data="hub:rss"),
            InlineKeyboardButton("📝 Tumblr Status", callback_data="hub:tumblr"),
        ],
        [
            InlineKeyboardButton("🖼️ Thumb Sweep", callback_data="hub:thumb_sweep"),
            InlineKeyboardButton("🌐 Build Pages Hub", callback_data="hub:build_hub"),
        ],
        [
            InlineKeyboardButton("🔎 Enrich Pins", callback_data="hub:enrich_pins"),
            InlineKeyboardButton("📊 Top Series", callback_data="hub:top_series"),
        ],
        [
            InlineKeyboardButton("💓 Pulse", callback_data="hub:pulse"),
            InlineKeyboardButton("📋 Ops Card", callback_data="hub:ops"),
        ],
        [
            InlineKeyboardButton("🧭 Setup Status", callback_data="hub:setup_status"),
            InlineKeyboardButton("⚡ Full Sync", callback_data="hub:full_sync"),
        ],
        [
            InlineKeyboardButton("🔗 Sync Check", callback_data="hub:sync_check"),
            InlineKeyboardButton("✅ Review Deals", callback_data="hub:review_deals"),
        ],
        [
            InlineKeyboardButton("👀 Traffic", callback_data="hub:traffic"),
            InlineKeyboardButton("📊 Revenue", callback_data="hub:revenue"),
        ],
        [
            InlineKeyboardButton("📈 Digest", callback_data="hub:digest"),
        ],
        [
            InlineKeyboardButton("🔬 A/B Adv", callback_data=_safe_cb("p29:ab")),
            InlineKeyboardButton("⚖️ Price Gaps", callback_data=_safe_cb("p29:gap")),
        ],
        [
            InlineKeyboardButton("🧾 Recon CSV", callback_data=_safe_cb("p29:recon")),
            InlineKeyboardButton("🏆 Top-5 SEO", callback_data=_safe_cb("p29:top5")),
        ],
    ])


def _render_hub_home() -> str:
    profits = runtime_config.get_all_india_profits()
    tot = profits.get("total_inr")
    tot_str = f"₹{tot:.2f}" if tot is not None else "Not logged"
    ek_on = "ON" if runtime_config.get_effective_earnkaro_url() else "OFF"
    gc_on = "ON" if runtime_config.get_effective_grabcash_url() else "OFF"
    ep_on = "ON" if runtime_config.get_effective_extrape_url() else "OFF"
    cl_on = "ON" if runtime_config.get_effective_cuelinks_url() else "Pending"
    im_on = "ON" if runtime_config.get_effective_impact_url() else "OFF"
    return (
        "🎛️ <b>Animanoizing Control Hub</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🇮🇳 EarnKaro: <b>{ek_on}</b> · GrabCash: <b>{gc_on}</b> · ExtraPe: <b>{ep_on}</b> · Cuelinks: <b>{cl_on}</b>\n"
        f"🌍 Impact/Global: <b>{im_on}</b>\n"
        f"💰 Logged India Total: <b>{_html.escape(tot_str)}</b>\n"
        "🤖 Auto-Pilot: <b>ON</b> (auto-enriches stubs &amp; processes safe deals every 2h)\n\n"
        "Optional manual override buttons:"
    )


def _format_india_stack() -> str:
    ek = runtime_config.get_effective_earnkaro_url() or "Not set (/setearnkaro)"
    gc = runtime_config.get_effective_grabcash_url() or "Not set (/setgrabcash)"
    ep = runtime_config.get_effective_extrape_url() or "Not set (/setextrape)"
    cl = runtime_config.get_effective_cuelinks_url() or "Pending approval (/setcuelinks)"
    im = runtime_config.get_effective_impact_url() or "Not set (/setimpact)"
    return (
        "🇮🇳 <b>India UPI/Bank &amp; Global Partner Stack</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"• EarnKaro (Flipkart, ₹10 min): <code>{_html.escape(ek)}</code>\n"
        f"• GrabCash (Ajio, ₹10 min): <code>{_html.escape(gc)}</code>\n"
        f"• ExtraPe (₹100 min): <code>{_html.escape(ep)}</code>\n"
        f"• Cuelinks (₹500 min): <code>{_html.escape(cl)}</code>\n"
        f"• Impact/Global (US/DE/GB): <code>{_html.escape(im)}</code>\n"
        "• Amazon Associates US &amp; IN: <b>LIVE</b>"
    )


def _format_profit_summary() -> str:
    p = runtime_config.get_all_india_profits()
    lines = [
        "💰 <b>Real India UPI/Bank Profits (Manual Log)</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    for key, label in (("earnkaro", "EarnKaro"), ("grabcash", "GrabCash"), ("extrape", "ExtraPe"), ("cuelinks", "Cuelinks")):
        val, ts = p.get(key, (None, ""))
        if val is not None:
            lines.append(f"• {label}: <b>₹{val:.2f}</b> <i>({ _html.escape(ts) })</i>")
        else:
            lines.append(f"• {label}: <i>not logged</i>")
    if p.get("total_inr") is not None:
        lines.append(f"\n<b>Combined Logged Total: ₹{p['total_inr']:.2f}</b>")
    lines.extend([
        "",
        "Update anytime with:",
        "<code>/setprofit earnkaro 30</code>",
        "<code>/setprofit grabcash 0</code>",
        "<code>/setprofit extrape 0</code>",
        "<code>/setprofit cuelinks 0</code>",
        "<code>/setprofit earnkaro clear</code>",
    ])
    return "\n".join(lines)


def make_hub_handlers(is_admin_fn):
    """Return list of (command_name, async_handler) for /hub and /setprofit."""

    async def cmd_hub(update, context):
        if not is_admin_fn(update):
            return
        await update.message.reply_text(
            _render_hub_home(),
            parse_mode="HTML",
            reply_markup=_build_hub_keyboard(),
            disable_web_page_preview=True,
        )

    async def cmd_setprofit(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if len(args) < 2:
            await update.message.reply_text(
                _format_profit_summary(),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            return
        plat = args[0].strip().lower()
        if plat not in ("earnkaro", "grabcash", "extrape", "cuelinks"):
            await update.message.reply_text(
                "❌ Platform must be one of: earnkaro, grabcash, extrape, cuelinks"
            )
            return
        raw = args[1].strip().lstrip("₹").replace(",", "")
        if raw.lower() in ("clear", "off", "none", "reset"):
            runtime_config.clear_india_profit(plat)
            await update.message.reply_text(f"✅ Cleared saved {plat.capitalize()} profit.")
            return
        try:
            import math as _math
            amt = float(raw)
            if not _math.isfinite(amt) or amt < 0:
                raise ValueError("invalid")
        except ValueError:
            await update.message.reply_text("❌ Enter a valid non-negative ₹ amount.")
            return
        ts = runtime_config.set_india_profit(plat, amt)
        p = runtime_config.get_all_india_profits()
        tot = f"₹{p['total_inr']:.2f}" if p.get("total_inr") is not None else "₹0.00"
        await update.message.reply_text(
            f"✅ Saved {plat.capitalize()} profit: ₹{amt:.2f} ({ts})\n"
            f"Combined India Logged Total: {tot}"
        )

    return [
        ("hub", cmd_hub),
        ("setprofit", cmd_setprofit),
    ]


async def _safe_edit_or_reply(query, text: str, reply_markup=None, parse_mode=None):
    """Edit message text safely, swallowing harmless 'message is not modified' errors."""
    try:
        await query.edit_message_text(
            text,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
            disable_web_page_preview=True,
        )
    except Exception as exc:
        if "message is not modified" in str(exc).lower():
            return
        try:
            await query.message.reply_text(
                text,
                parse_mode=parse_mode,
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
        except Exception:
            pass


def _kv_push_via_edge(code: str, url: str, merchant: str = "amazon_in") -> dict:
    """Push route override via edge_sync.push_single_kv_route (fallback: push_kv_route_override)."""
    try:
        from edge_sync import push_single_kv_route
        return push_single_kv_route(code, url, merchant=merchant)
    except Exception:
        from routes_hub import push_kv_route_override
        return push_kv_route_override(code, url, merchant)


async def _handle_p28_sw(query, p_act: str):
    parts = p_act.split(":")
    if len(parts) < 3:
        await query.message.reply_text("❌ Invalid store-winner callback.")
        return
    cat_key = parts[1].strip()
    st_key = parts[2].strip().lower()
    from edge_sync import set_category_primary_store
    res = await asyncio.to_thread(set_category_primary_store, cat_key, st_key)
    ok_lbl = "✅" if isinstance(res, dict) and res.get("ok") else "ℹ️"
    reason = "" if (isinstance(res, dict) and res.get("ok")) else f" ({res.get('reason', 'skipped')})"
    await query.message.reply_text(
        f"{ok_lbl} Store winner set: <code>{_html.escape(cat_key)}</code> → <b>{_html.escape(st_key)}</b>{_html.escape(reason)}",
        parse_mode="HTML",
    )


async def _run_instabox_guarded(query, owner: str, fn, *args):
    """Run an InstaBox action under SHARED_INSTABOX_MUTEX (non-blocking)."""
    from loop_runner import SHARED_INSTABOX_MUTEX
    if not SHARED_INSTABOX_MUTEX.acquire(owner):
        await query.message.reply_text("⏳ InstaBox busy — try again in ~2 min.")
        return None
    try:
        return await asyncio.to_thread(fn, *args)
    finally:
        SHARED_INSTABOX_MUTEX.release()


async def _handle_p28_enr(query, _p_act: str):
    from instabox_bridge import run_pin_enrich
    await query.message.reply_text("🔎 Running pin enrich (limit=10)...")
    res = await _run_instabox_guarded(query, "tg_p28_enr", run_pin_enrich, 10, 90)
    if res is None:
        return
    stdout = str(res.get("stdout") or "")
    m_cnt = _re.search(r"pin_enriched=(\d+)", stdout)
    enriched_n = int(m_cnt.group(1)) if m_cnt else 0
    await query.message.reply_text(f"✅ Pin enrich done — enriched={enriched_n}.")


async def _handle_p28_arc(query, _p_act: str):
    from automation_loops import run_3strike_archive_sweep
    res = await asyncio.to_thread(run_3strike_archive_sweep)
    await query.message.reply_text(
        f"🗃️ 3-Strike Archive Sweep: archived={int(res.get('archived') or 0)} "
        f"(skipped={bool(res.get('skipped'))})"
    )


async def _handle_p28_tag(query, _p_act: str):
    from automation_loops import run_multihop_tag_audit
    res = await asyncio.to_thread(run_multihop_tag_audit)
    await query.message.reply_text(
        f"🏷️ Tag Audit: ok={bool(res.get('ok'))} · "
        f"tripped={res.get('tripped') or []} · recovered={res.get('recovered') or []}"
    )


async def _handle_p28_blk(query, _p_act: str):
    from automation_loops import run_weekly_backlink_health
    res = await asyncio.to_thread(run_weekly_backlink_health, 12)
    await query.message.reply_text(
        f"🔗 Backlink Health: {int(res.get('healthy') or 0)}/{int(res.get('total') or 0)} healthy "
        f"(probed={int(res.get('probed') or 0)})"
    )


async def _handle_p28_res(query, _p_act: str):
    from database import set_auto_freeze
    await asyncio.to_thread(set_auto_freeze, False, "admin_resume")
    await query.message.reply_text("▶️ Automation resumed (auto_freeze=False).")


_P28_DISPATCH = {
    "enr": _handle_p28_enr,
    "arc": _handle_p28_arc,
    "tag": _handle_p28_tag,
    "blk": _handle_p28_blk,
    "res": _handle_p28_res,
}


async def _handle_p29_ab(query, _p_act: str):
    from ab_tester import run_ab_advisory_check
    res = await asyncio.to_thread(run_ab_advisory_check)
    if isinstance(res, dict):
        summary = str(res.get("summary_text") or "").strip()
        if not summary:
            evals = res.get("evaluations") or []
            rec = str(res.get("recommendation") or "").strip()
            mode = "auto" if res.get("auto_switch") else "advisory-only"
            lines = [f"🔬 A/B Advisory ({mode}) — {len(evals)} comparison(s)"]
            if rec:
                lines.append(rec)
            for ev in evals[:5]:
                if isinstance(ev, dict):
                    w = ev.get("winner_hook") or "none"
                    pv = ev.get("p_value")
                    pv_str = f"p={float(pv):.4f}" if isinstance(pv, (int, float)) else "p=n/a"
                    lines.append(f"• {ev.get('hook_a', '?')} vs {ev.get('hook_b', '?')}: winner={w} ({pv_str})")
            summary = "\n".join(lines)
    else:
        summary = f"🔬 A/B Advisory: {str(res)[:400]}"
    await query.message.reply_text(summary[:3500], disable_web_page_preview=True)


async def _handle_p29_gap(query, _p_act: str):
    from automation_loops import run_price_gap_digest
    res = await asyncio.to_thread(run_price_gap_digest, lambda _m: None)
    txt = str(res.get("summary_text") or "No cross-store price gaps found.")
    await query.message.reply_text(txt[:3500], disable_web_page_preview=True)


async def _handle_p29_recon(query, _p_act: str):
    from automation_loops import run_monthly_recon_csv
    await query.message.reply_text("🧾 Building Monthly Payout Reconciliation CSV (admin only)...")
    res = await asyncio.to_thread(run_monthly_recon_csv)
    cap = str(res.get("caption") or f"Reconciliation {res.get('month_ist')} built.")
    sfx = "\n📄 CSV document sent to admin chat." if res.get("sent") else "\nℹ️ CSV built (document send skipped)."
    await query.message.reply_text((cap + sfx)[:3500], disable_web_page_preview=True)


async def _handle_p29_top5(query, _p_act: str):
    from automation_loops import run_weekly_top5_ping
    res = await asyncio.to_thread(run_weekly_top5_ping, None)
    txt = str(res.get("summary_text") or "Top-5 SEO snapshot unavailable.")
    await query.message.reply_text(txt[:3500], disable_web_page_preview=True)


_P29_DISPATCH = {
    "ab": _handle_p29_ab,
    "gap": _handle_p29_gap,
    "recon": _handle_p29_recon,
    "top5": _handle_p29_top5,
}


def make_hub_callback_handler(is_admin_fn):
    """Return async CallbackQueryHandler for callback_data matching `hub:*`, `p28:*`, or `p29:*`."""

    async def handle_hub_callback(update, context):
        query = update.callback_query
        if not query:
            return
        if not is_admin_fn(update):
            await query.answer("Admin only", show_alert=True)
            return
        data = (query.data or "").strip()
        if data.startswith("p28:"):
            await query.answer()
            p_act = data[4:]
            if p_act.startswith("sw:"):
                await _handle_p28_sw(query, p_act)
                return
            fn = _P28_DISPATCH.get(p_act)
            if fn is not None:
                await fn(query, p_act)
            return
        if data.startswith("p29:"):
            await query.answer()
            p_act = data[4:]
            fn = _P29_DISPATCH.get(p_act)
            if fn is not None:
                await fn(query, p_act)
            return
        if not data.startswith("hub:"):
            return
        action = data[4:]
        await query.answer()

        if action == "india":
            await query.message.reply_text(_format_india_stack(), parse_mode="HTML", disable_web_page_preview=True)
        elif action == "profit":
            await query.message.reply_text(_format_profit_summary(), parse_mode="HTML", disable_web_page_preview=True)
        elif action == "ib_scan":
            from instabox_bridge import trigger_worker_scan
            await query.message.reply_text("⏳ Triggering InstaBox scan...")
            res = await _run_instabox_guarded(query, "tg_ib_scan", trigger_worker_scan, 120)
            if res is None:
                return
            out = (res.get("stdout") or res.get("error") or "(done)")[:1500]
            await query.message.reply_text(f"⚙️ InstaBox Scan:\n{out}")
        elif action == "smoke":
            from instabox_bridge import run_funnel_smoke
            await query.message.reply_text("🧪 Running funnel smoke test...")
            res = await _run_instabox_guarded(query, "tg_smoke", run_funnel_smoke, 60)
            if res is None:
                return
            out = (res.get("stdout") or res.get("error") or "(done)")[:1500]
            await query.message.reply_text(f"🧪 Smoke Test:\n{out}")
        elif action == "thumb_sweep":
            from instabox_bridge import run_thumbnail_sweep
            await query.message.reply_text("🖼️ Running broken-thumbnail sweep...")
            res = await _run_instabox_guarded(query, "tg_thumb_sweep", run_thumbnail_sweep, 90)
            if res is None:
                return
            out = (res.get("stdout") or res.get("error") or "(done)")[:2000]
            await query.message.reply_text(f"🖼️ Thumbnail Sweep:\n{out}")
        elif action == "enrich_pins":
            import re as _re
            from instabox_bridge import run_pin_enrich
            await query.message.reply_text("🔎 Enriching generic dp_* pin links on InstaBox (limit=10)...")
            res = await _run_instabox_guarded(query, "tg_enrich_pins", run_pin_enrich, 10, 90)
            if res is None:
                return
            stdout = str(res.get("stdout") or "")
            err = str(res.get("error") or res.get("stderr") or "")
            if not res.get("ok"):
                msg = f"❌ Enrich Pins failed: {_html.escape((err or stdout or 'unknown error')[:500])}"
            elif "[DRY_RUN]" in stdout or "dry_run=True" in stdout:
                msg = "🟡 Enrich Pins (dry-run): <code>SYNC_API_TOKEN</code> is unset on worker — enriched=0."
            else:
                m_cnt = _re.search(r"pin_enriched=(\d+)", stdout)
                enriched_n = int(m_cnt.group(1)) if m_cnt else 0
                captcha_hit = ("captcha_stopped=True" in stdout) or ("CAPTCHA" in stdout.upper())
                if captcha_hit:
                    msg = f"🛑 Enrich Pins halted cleanly on CAPTCHA — <b>enriched={enriched_n}</b> before stop."
                else:
                    msg = f"✅ Enrich Pins complete — <b>enriched={enriched_n}</b>."
            await query.message.reply_text(msg, parse_mode="HTML", disable_web_page_preview=True)
        elif action == "top_series":
            from database import get_top_clicked_series_and_categories
            sc = await asyncio.to_thread(get_top_clicked_series_and_categories, 7, 6)
            total_c = int(sc.get("total_clicks") or 0)
            series_rows = sc.get("series") or []
            cat_rows = sc.get("categories") or []
            lines = [
                f"📊 <b>Top Series &amp; Categories (Last {int(sc.get('days') or 7)}d IST)</b>",
                "━━━━━━━━━━━━━━━━━━━━",
                f"• Total Non-Bot Clicks: <b>{total_c}</b>",
            ]
            if series_rows:
                lines.append("\n<b>Top Series:</b>")
                for s_name, s_cnt in series_rows:
                    lines.append(f"  • {_html.escape(str(s_name))}: <b>{int(s_cnt)}</b>")
            if cat_rows:
                lines.append("\n<b>Top Categories:</b>")
                for c_name, c_cnt in cat_rows:
                    lines.append(f"  • {_html.escape(str(c_name))}: <b>{int(c_cnt)}</b>")
            if total_c == 0:
                lines.append("\n<i>No non-bot affiliate clicks recorded in this window yet.</i>")
            await query.message.reply_text("\n".join(lines), parse_mode="HTML", disable_web_page_preview=True)
        elif action == "ops":
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
            from automation_loops import collect_weekly_ops_data
            from ops_scorecard import collect_weekly_ops, render_monday_ops_card
            raw_ops = await asyncio.to_thread(collect_weekly_ops_data)
            ops = collect_weekly_ops(raw_ops)
            text, kb_rows = render_monday_ops_card(ops)
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton(b["text"], callback_data=b["callback_data"]) for b in row]
                for row in (kb_rows or [])
                if row
            ]) if kb_rows else None
            await _safe_edit_or_reply(query, text, reply_markup=kb, parse_mode=None)
        elif action == "pulse":
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
            from automation_loops import format_watchdog_message, run_4platform_watchdog
            await query.message.reply_text("💓 Checking all 4 platforms...")
            report = await asyncio.to_thread(run_4platform_watchdog, False)
            txt = format_watchdog_message(report)
            fix_kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("🔎 Enrich Pins", callback_data="hub:enrich_pins"),
                InlineKeyboardButton("✅ Review Deals", callback_data="hub:review_deals"),
                InlineKeyboardButton("🧭 Setup Status", callback_data="hub:setup_status"),
            ]])
            try:
                await query.message.reply_text(
                    txt, parse_mode="HTML", reply_markup=fix_kb, disable_web_page_preview=True
                )
            except Exception:
                await query.message.reply_text(
                    txt, reply_markup=fix_kb, disable_web_page_preview=True
                )
        elif action.startswith("revert_swap:"):  # callback_data="hub:revert_swap:<audit_id>"
            raw_aid = action[12:].strip()
            try:
                aid = int(raw_aid)
            except ValueError:
                await query.message.reply_text(f"❌ Invalid swap audit ID: <code>{_html.escape(raw_aid)}</code>", parse_mode="HTML")
                return
            from database import revert_swap_audit
            res = await asyncio.to_thread(revert_swap_audit, aid)
            if not res.get("ok"):
                await query.message.reply_text(
                    f"❌ Could not revert swap #{aid}: {_html.escape(str(res.get('error') or 'unknown'))}",
                    parse_mode="HTML",
                )
                return
            replaces_c = str(res.get("replaces_code") or "")
            restored_url = str(res.get("restored_url") or "")
            restored_title = str(res.get("restored_title") or "")
            kv_note = "skipped"
            if replaces_c and restored_url:
                try:
                    kv_res = await asyncio.to_thread(_kv_push_via_edge, replaces_c, restored_url, "amazon_in")
                    if kv_res.get("ok"):
                        kv_note = "CF KV rolled back"
                    elif kv_res.get("skipped"):
                        kv_note = f"CF KV skipped ({kv_res.get('reason', 'unconfigured')})"
                    else:
                        kv_note = f"CF KV error ({kv_res.get('reason', 'failed')})"
                except Exception as exc:
                    kv_note = f"CF KV error ({str(exc)[:60]})"
            title_line = f"\n• Restored: {_html.escape(restored_title[:90])}" if restored_title else ""
            await query.message.reply_text(
                f"↩️ Reverted swap <b>#{aid}</b> for <code>{_html.escape(replaces_c)}</code>{title_line}\n"
                f"• Edge: {_html.escape(kv_note)}",
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        elif action == "setup_status":
            txt = await asyncio.to_thread(_format_setup_status)
            await query.message.reply_text(txt, parse_mode="HTML", disable_web_page_preview=True)
        elif action == "build_hub":
            from instabox_bridge import run_build_static_hub
            from database import get_metadata
            last_dt = get_metadata("last_static_hub_build_date", "") or "never"
            await query.message.reply_text(
                f"🌐 Rebuilding Cloudflare Pages static hub...\n"
                f"• Auto-schedule: daily 06:15–06:25 IST (last OK: {last_dt})"
            )
            res = await _run_instabox_guarded(query, "tg_build_hub", run_build_static_hub, 60)
            if res is None:
                return
            out = (res.get("stdout") or res.get("error") or "(done)")[:2000]
            await query.message.reply_text(f"🌐 Static Hub Build:\n{out}")
        elif action == "full_sync":
            from instabox_bridge import run_unified_pipeline
            await query.message.reply_text("⚡ Running unified sync pipeline (Render → InstaBox → Static Hub)...")
            res = await _run_instabox_guarded(query, "tg_full_sync", run_unified_pipeline, 150)
            if res is None:
                return
            out = (res.get("stdout") or res.get("error") or "(done)")[:2000]
            await query.message.reply_text(f"⚡ Full Sync Complete:\n{out}")
        elif action == "sync_check":
            await query.message.reply_text("🔗 Checking Render, InstaBox, and Cloudflare Pages...")
            txt = await asyncio.to_thread(_run_sync_check)
            await query.message.reply_text(txt, parse_mode="HTML", disable_web_page_preview=True)
        elif action == "traffic":
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
            txt, top_zero_q = await asyncio.to_thread(_format_traffic_summary_with_demand)
            kb = None
            if top_zero_q:
                label = top_zero_q[:28]
                kb = InlineKeyboardMarkup([[
                    InlineKeyboardButton(f"🔍 Fill Demand: {label}", callback_data="hub:fill_demand"),
                ]])
            await query.message.reply_text(
                txt, parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True
            )
        elif action == "fill_demand":
            from database import get_site_monitoring_stats
            from instabox_bridge import run_demand_finder
            st = await asyncio.to_thread(get_site_monitoring_stats, 24)
            zqs = st.get("zero_result_queries") or []
            if not zqs:
                await query.message.reply_text("✅ No 0-result buying searches waiting right now!")
            else:
                target_q = str(zqs[0][0]).strip()
                await query.message.reply_text(
                    f"⏳ Asking InstaBox to find real in-stock Amazon.in deals for <code>{_html.escape(target_q)}</code>...",
                    parse_mode="HTML",
                )
                res = await _run_instabox_guarded(query, "tg_fill_demand", run_demand_finder, target_q, 90)
                if res is None:
                    return
                out = (res.get("stdout") or res.get("error") or "(done)")[:1000]
                await query.message.reply_text(f"🔍 Fill Demand Result:\n{out}")
                await _send_next_candidate_card(query.message)
        elif action == "review_deals":
            await _send_next_candidate_card(query.message)
        elif action.startswith("cand_ok:"):
            cand_code = action[8:].strip()
            from database import decide_deal_candidate, get_deal_candidate
            res = await asyncio.to_thread(decide_deal_candidate, cand_code, "approved")
            if res.get("ok"):
                target_c = str(res.get("target_code") or cand_code)
                replaces_c = str(res.get("replaces_code") or "")
                target_url = str(res.get("target_url") or "")
                if not target_url:
                    try:
                        cand_row = await asyncio.to_thread(get_deal_candidate, cand_code)
                        if isinstance(cand_row, dict):
                            target_url = str(cand_row.get("target_url") or "")
                    except Exception:
                        target_url = ""
                kv_line = ""
                if target_c and target_url:
                    try:
                        kv_res = await asyncio.to_thread(_kv_push_via_edge, target_c, target_url, "amazon_in")
                        if kv_res.get("ok"):
                            kv_line = "\n⚡ CF KV edge route updated (&lt;1s)."
                        elif kv_res.get("skipped"):
                            kv_line = f"\nℹ️ CF KV skipped ({_html.escape(str(kv_res.get('reason') or 'unconfigured'))})."
                        else:
                            kv_line = f"\n⚠️ CF KV update failed ({_html.escape(str(kv_res.get('reason') or 'error'))})."
                    except Exception as exc:
                        kv_line = f"\n⚠️ CF KV update error ({_html.escape(str(exc)[:60])})."
                if replaces_c and target_c != cand_code:
                    msg = (
                        f"✅ Approved &amp; replaced <code>{_html.escape(target_c)}</code> "
                        f"(with <code>{_html.escape(cand_code)}</code>) in tracked_links!{kv_line}\n"
                        f"Run 🌐 Build Pages Hub or ⚡ Full Sync to push it live."
                    )
                else:
                    msg = (
                        f"✅ Approved &amp; published <code>{_html.escape(target_c)}</code> to tracked_links!{kv_line}\n"
                        f"Run 🌐 Build Pages Hub or ⚡ Full Sync to push it live."
                    )
                await query.message.reply_text(msg, parse_mode="HTML")
            else:
                await query.message.reply_text(f"❌ Could not approve: {res.get('error', 'unknown')}")
            await _send_next_candidate_card(query.message)
        elif action.startswith("cand_skip:"):
            cand_code = action[10:].strip()
            from database import decide_deal_candidate
            res = await asyncio.to_thread(decide_deal_candidate, cand_code, "skipped")
            if res.get("ok"):
                await query.message.reply_text(
                    f"⏭️ Skipped candidate <code>{_html.escape(cand_code)}</code>.",
                    parse_mode="HTML",
                )
            else:
                await query.message.reply_text(f"❌ Could not skip: {res.get('error', 'unknown')}")
            await _send_next_candidate_card(query.message)
        elif action == "in_deals":
            from instabox_bridge import run_in_fashion_finder
            res = await _run_instabox_guarded(query, "tg_in_deals", run_in_fashion_finder, 45)
            if res is None:
                return
            out = (res.get("stdout") or res.get("error") or "(done)")[:2500]
            await query.message.reply_text(f"👗 IN Deals:\n{out}")
        elif action == "anilist":
            from instabox_bridge import run_anilist_sync
            await query.message.reply_text("🔥 Fetching trending anime from AniList...")
            res = await _run_instabox_guarded(query, "tg_anilist", run_anilist_sync, 30)
            if res is None:
                return
            out = (res.get("stdout") or res.get("error") or "(done)")[:1800]
            await query.message.reply_text(f"🔥 AniList Trending:\n{out}")
        elif action == "rss":
            from rss_feeds import SUPPORTED_GENRES, count_rss_items_by_genre, count_drop_items
            import config
            base = (getattr(config, "APP_BASE_URL", "") or "https://pinterest-automation-bot.onrender.com").rstrip("/")
            counts = count_rss_items_by_genre()
            lines = [
                "📡 RSS Feeds",
                f"• Master ({counts.get('total', 0)}): {base}/feed.xml",
                f"• Drops ≥15% ({count_drop_items()}): {base}/feed/drops.xml",
            ]
            for g in SUPPORTED_GENRES:
                lines.append(f"• {g.capitalize()} ({counts.get(g, 0)}): {base}/feed/{g}.xml")
            await query.message.reply_text("\n".join(lines))
        elif action == "tumblr":
            from tumblr_uploader import get_tumblr_status
            from database import get_tumblr_stats
            st = get_tumblr_status()
            stats = get_tumblr_stats()
            state = "🟢 ON" if (st["enabled"] and st["configured"]) else "⚪ OFF (add OAuth keys on Render)"
            await query.message.reply_text(
                f"📝 Tumblr Uploader\n"
                f"• Status: {state}\n"
                f"• Cross-post: Wired (auto-posts with each pin when ON)\n"
                f"• Posts: {stats['today']} today · {stats['total']} total\n"
                f"• Blog: {st['blog'] or '(not set)'}\n"
                f"• Daily limit: 250 free posts/day (NPF photo + link)"
            )
        elif action == "revenue":
            from revenue_tracker import build_revenue_dashboard
            txt = await asyncio.to_thread(build_revenue_dashboard, 30)
            try:
                await query.message.reply_text(txt, parse_mode="HTML", disable_web_page_preview=True)
            except Exception:
                await query.message.reply_text(txt, disable_web_page_preview=True)
        elif action == "digest":
            from daily_digest import build_daily_digest_message
            txt = await asyncio.to_thread(build_daily_digest_message)
            try:
                await query.message.reply_text(txt, parse_mode="HTML", disable_web_page_preview=True)
            except Exception:
                await query.message.reply_text(txt, disable_web_page_preview=True)

    return handle_hub_callback


def _format_traffic_summary_with_demand() -> tuple[str, str]:
    """Return (HTML traffic summary, top 0-result query or '')."""
    from database import get_site_monitoring_stats
    st = get_site_monitoring_stats(24)
    lines = [
        "👀 <b>Website Monitoring (Last 24h)</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• Page Views: <b>{st.get('pageviews', 0)}</b>",
        f"• Unique Visitors: <b>{st.get('unique_visitors', 0)}</b> <i>(zero cookies/PII)</i>",
        f"• Buying Searches: <b>{st.get('searches', 0)}</b> (<b>{st.get('zero_searches', 0)}</b> with 0 results)",
        f"• Buy Button Clicks: <b>{st.get('buy_clicks', 0)}</b>",
    ]
    if st.get("oos_reports", 0) > 0:
        lines.append(f"• ⚠️ Edge OOS/Missing Code Pings: <b>{st['oos_reports']}</b>")
    top_oos = st.get("top_oos_codes") or []
    if top_oos:
        non_test_oos = st.get("oos_non_test_reports")
        if non_test_oos is None:
            non_test_oos = sum(int(c or 0) for _, c in top_oos)
        lines.append(f"• Non-Test OOS Alerts (<code>dp_*</code>): <b>{int(non_test_oos)}</b>")
        oos_txt = ", ".join(f"<code>{_html.escape(str(code))}</code> ({int(cnt)})" for code, cnt in top_oos[:10])
        lines.append(f"<b>Top OOS Codes:</b> {oos_txt}")
    tq = st.get("top_queries") or []
    if tq:
        lines.append("\n<b>Top Searches:</b> " + ", ".join(f"<code>{_html.escape(q)}</code> ({c})" for q, c in tq))
    zq = st.get("zero_result_queries") or []
    top_zero_q = ""
    if zq:
        top_zero_q = str(zq[0][0] or "").strip()
        lines.append("<b>0-Result Searches (Add next!):</b> " + ", ".join(f"<code>{_html.escape(q)}</code> ({c})" for q, c in zq))
    return "\n".join(lines), top_zero_q


def _format_traffic_summary() -> str:
    txt, _ = _format_traffic_summary_with_demand()
    return txt


def _format_setup_status() -> str:
    """Return masked SET/UNSET setup checklist ONLY (never prints secret values or URLs)."""
    import os as _os

    def _is_set(env_key: str, fallback_val: str = "") -> bool:
        return bool((_os.environ.get(env_key) or "").strip() or (fallback_val or "").strip())

    def _badge(flag: bool) -> str:
        return "🟢 <b>SET</b>" if flag else "⚪ <b>UNSET</b>"

    ek_cat_cnt = 0
    try:
        ek_cat_cnt = len(runtime_config.list_cat_in_links() or {})
    except Exception:
        ek_cat_cnt = 0
    try:
        cl_val = runtime_config.get_effective_cuelinks_url()
    except Exception:
        cl_val = ""
    try:
        ep_val = runtime_config.get_effective_extrape_url()
    except Exception:
        ep_val = ""

    checks = [
        ("GITHUB_SYNC_TOKEN", _is_set("GITHUB_SYNC_TOKEN")),
        ("TELEGRAM_PUBLIC_CHANNEL_URL", _is_set("TELEGRAM_PUBLIC_CHANNEL_URL")),
        ("WHATSAPP_CHANNEL_URL", _is_set("WHATSAPP_CHANNEL_URL")),
        ("CF_ACCOUNT_ID", _is_set("CF_ACCOUNT_ID")),
        ("CF_KV_NAMESPACE_ID", _is_set("CF_KV_NAMESPACE_ID")),
        ("CF_API_TOKEN", _is_set("CF_API_TOKEN")),
        ("CF_WEB_ANALYTICS_TOKEN", _is_set("CF_WEB_ANALYTICS_TOKEN")),
        ("CUELINKS_URL", _is_set("CUELINKS_URL", cl_val)),
        ("EXTRAPE_URL", _is_set("EXTRAPE_URL", ep_val)),
        ("DISPLATE_AFFILIATE_TAG", _is_set("DISPLATE_AFFILIATE_TAG")),
        ("GEMINI_API_KEY", _is_set("GEMINI_API_KEY")),
        ("INSTABOX_API_KEY", _is_set("INSTABOX_API_KEY")),
        ("INSTABOX_MACHINE_ID", _is_set("INSTABOX_MACHINE_ID")),
        ("SYNC_API_TOKEN", _is_set("SYNC_API_TOKEN")),
    ]
    lines = [
        "🧭 <b>Setup Status (Masked SET / UNSET)</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    for label, flag in checks:
        lines.append(f"• <code>{_html.escape(label)}</code>: {_badge(flag)}")
    lines.append(f"• <code>cat_in_links</code> (/setcat_in): <b>{ek_cat_cnt}</b> configured")
    return "\n".join(lines)


def _run_sync_check() -> str:
    """Probe Render, InstaBox metadata, and Cloudflare Pages in parallel."""
    from concurrent.futures import ThreadPoolExecutor
    import re as _re
    import requests
    import config
    from database import get_metadata

    import os as _os
    render_base = (getattr(config, "APP_BASE_URL", "") or "https://pinterest-automation-bot.onrender.com").rstrip("/")
    cf_base = (_os.environ.get("PUBLIC_SITE_URL") or _os.environ.get("SITE_BASE_URL") or "https://animanoizing.pages.dev").strip().rstrip("/")

    expected_codes = set()
    try:
        from lowprice_catalog import LOW_PRICE_ITEMS
        expected_codes = {str(x.get("code") or "").strip() for x in LOW_PRICE_ITEMS if x.get("code")}
    except Exception:
        expected_codes = set()
    expected_catalog = len(expected_codes)

    def _get(url, allow_redirects=True):
        try:
            return requests.get(url, timeout=10, allow_redirects=allow_redirects)
        except Exception as e:
            return e

    with ThreadPoolExecutor(max_workers=6) as ex:
        f_health = ex.submit(_get, f"{render_base}/health")
        f_status = ex.submit(_get, f"{render_base}/api/platform_status")
        f_cf_home = ex.submit(_get, f"{cf_base}/")
        f_cf_r = ex.submit(_get, f"{cf_base}/r/dp_B0C3H8LDQR", False)
        f_cf_new = ex.submit(_get, f"{cf_base}/r/dp_B0HC827K6L", False)
        f_cf_sm = ex.submit(_get, f"{cf_base}/sitemap.xml")

    r_health = f_health.result()
    r_status = f_status.result()
    r_cf_home = f_cf_home.result()
    r_cf_r = f_cf_r.result()
    r_cf_new = f_cf_new.result()
    r_cf_sm = f_cf_sm.result()

    lines = ["🔗 <b>Platform Sync Check</b>", "━━━━━━━━━━━━━━━━━━━━"]
    if not isinstance(r_health, Exception) and r_health.status_code == 200:
        lines.append("🟢 Render <code>/health</code>: <b>200 OK</b>")
    else:
        detail = str(r_health) if isinstance(r_health, Exception) else f"HTTP {r_health.status_code}"
        lines.append(f"🔴 Render <code>/health</code>: {_html.escape(detail)}")

    if not isinstance(r_status, Exception) and r_status.status_code == 200:
        try:
            st = r_status.json()
            c24 = st.get("clicks_24h_by_source") or {}
            deals_tot = int(st.get("deals_total") or 0)
            live_codes = {str(c).strip() for c in (st.get("deal_codes") or []) if c}
            missing_codes = sorted(expected_codes - live_codes) if (expected_codes and live_codes) else []
            parity_ok = (len(missing_codes) == 0) if live_codes else (not expected_catalog or deals_tot >= expected_catalog)
            parity_icon = "🟢" if parity_ok else "🟡"
            parity_note = f" (missing {len(missing_codes)})" if missing_codes else (f" ({expected_catalog}/{expected_catalog} synced)" if expected_catalog and live_codes else "")
            lines.append(
                f"{parity_icon} Render Status: <b>{deals_tot}</b> deals{parity_note} · "
                f"<b>{st.get('pending_candidates', 0)}</b> pending · "
                f"24h CF:{c24.get('cf', 0)} PIN:{c24.get('pin', 0)} TG:{c24.get('tg', 0)}"
            )
            if missing_codes:
                lines.append(f"   Missing: <code>{_html.escape(', '.join(missing_codes[:5]))}</code>")
        except Exception:
            lines.append("🟡 Render <code>/api/platform_status</code>: invalid JSON")
    else:
        detail = str(r_status) if isinstance(r_status, Exception) else f"HTTP {r_status.status_code}"
        lines.append(f"🟡 Render Status: {_html.escape(detail)}")

    last_ib = get_metadata("last_static_hub_build_date", "") or "never"
    gh_sync = "ON" if bool((_os.environ.get("GITHUB_SYNC_TOKEN") or "").strip()) else "unset (manual push)"
    lines.append(f"{'🟢' if last_ib != 'never' else '🟡'} InstaBox Last Hub Build: <b>{_html.escape(last_ib)}</b> · Auto-Push: <b>{gh_sync}</b>")

    if not isinstance(r_cf_home, Exception) and r_cf_home.status_code == 200:
        lines.append(f"🟢 Cloudflare Pages <code>/</code>: <b>200 OK</b> (<code>{_html.escape(cf_base)}</code>)")
    else:
        detail = str(r_cf_home) if isinstance(r_cf_home, Exception) else f"HTTP {r_cf_home.status_code}"
        lines.append(f"🔴 Cloudflare Pages <code>/</code>: {_html.escape(detail)}")

    for label, resp in (("dp_B0C3H8LDQR", r_cf_r), ("dp_B0HC827K6L", r_cf_new)):
        if not isinstance(resp, Exception) and resp.status_code == 302:
            loc = resp.headers.get("Location", "")
            asin_part = label.replace("dp_", "")
            if asin_part in loc and "animeasthet06-21" in loc:
                lines.append(f"🟢 Edge <code>/r/{label}</code>: <b>302 (ASIN + IN tag OK)</b>")
            else:
                lines.append(f"🔴 Edge <code>/r/{label}</code> bad target: <code>{_html.escape(loc[:80])}</code>")
        else:
            detail = str(resp) if isinstance(resp, Exception) else f"HTTP {resp.status_code}"
            lines.append(f"🔴 Edge <code>/r/{label}</code>: {_html.escape(detail)}")

    if not isinstance(r_cf_sm, Exception) and r_cf_sm.status_code == 200:
        url_cnt = len(_re.findall(r"<loc>", r_cf_sm.text or ""))
        lines.append(f"🟢 Sitemap <code>/sitemap.xml</code>: <b>{url_cnt}</b> URLs")
    else:
        detail = str(r_cf_sm) if isinstance(r_cf_sm, Exception) else f"HTTP {r_cf_sm.status_code}"
        lines.append(f"🟡 Sitemap: {_html.escape(detail)}")

    return "\n".join(lines)


async def _send_next_candidate_card(message):
    """Send the next pending deal candidate with one-tap approve/skip buttons."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from database import list_pending_candidates
    cands = await asyncio.to_thread(list_pending_candidates, 1)
    if not cands:
        await message.reply_text("✅ No pending deal candidates right now!")
        return
    c = cands[0]
    code = str(c.get("code") or "")
    price_str = (
        f"{c.get('price_currency', 'INR')} {float(c['last_price']):,.0f}"
        if c.get("last_price") not in (None, "")
        else "Check live price"
    )
    mrp_str = (
        f" (MRP {float(c['prev_price']):,.0f}, -{int(round(c.get('drop_pct') or 0))}%)"
        if c.get("prev_price") and c.get("last_price") and float(c["prev_price"]) > float(c["last_price"])
        else ""
    )
    replaces_line = (
        f"• Replaces OOS/Dead: <code>{_html.escape(str(c['replaces_code']))}</code>\n"
        if c.get("replaces_code")
        else ""
    )
    text = (
        f"🆕 <b>Pending Deal Candidate</b>\n"
        f"{replaces_line}"
        f"• <b>{_html.escape(str(c.get('anime_name') or 'Anime'))}</b> — {_html.escape(str(c.get('title') or '')[:120])}\n"
        f"• Category: <code>{_html.escape(str(c.get('category') or 'general'))}</code>\n"
        f"• Price: <b>{_html.escape(price_str + mrp_str)}</b>\n"
        f"• Code: <code>{_html.escape(code)}</code>\n"
        f"• Link: {_html.escape(str(c.get('target_url') or ''))}"
    )
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Publish", callback_data=f"hub:cand_ok:{code}"),
        InlineKeyboardButton("❌ Skip", callback_data=f"hub:cand_skip:{code}"),
    ]])
    await message.reply_text(text, parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True)


# ── Pass 29 User-Facing /watch & Privacy Handlers (Minimal PII) ──────────────

def _get_price_store():
    from database import _get_conn
    from price_intel import SqlitePriceStore
    return SqlitePriceStore(_get_conn)


def _normalize_watch_sku(raw_sku: str) -> str:
    clean = str(raw_sku or "").strip()
    if not clean or not _SKU_RE.fullmatch(clean):
        return ""
    return clean


async def handle_start_watch_deeplink(update, raw_arg: str) -> bool:
    """Handle `/start watch_<ASIN>` deep-link privately for any user (zero admin leaks)."""
    if not update or not update.message:
        return False
    arg = str(raw_arg or "").strip()
    if not arg.lower().startswith("watch_"):
        return False
    sku = _normalize_watch_sku(arg[6:])
    if not sku:
        await update.message.reply_text(
            "Invalid product code. Usage: /watch <ASIN>\n" + _OPTOUT_NOTICE
        )
        return True
    chat_id = update.effective_chat.id
    from price_intel import add_watch
    store = _get_price_store()
    res = await asyncio.to_thread(
        add_watch, store, chat_id, sku, merchant="amazon_in", watch_mode="restock", target_inr=None
    )
    mode = str((res or {}).get("watch_mode") or "restock")
    await update.message.reply_text(
        f"🔔 Watching {sku} ({mode} alerts).\n"
        "We store only your chat ID and product code (no name/username/phone).\n"
        + _OPTOUT_NOTICE,
        disable_web_page_preview=True,
    )
    return True


def make_watch_handlers():
    """
    Return user-facing (command, handler) pairs for:
      /watch, /watchlist, /unwatch, /stop, /delete_my_data
    Strictly scoped to update.effective_chat.id — zero cross-user or admin data leaks.
    """

    async def cmd_watch(update, context):
        chat = update.effective_chat
        if not chat or not update.message:
            return
        args = context.args if context.args else []
        if not args:
            await update.message.reply_text(
                "Usage: /watch <ASIN> [target_inr]\n"
                "Note: Amazon.in watches default to restock alerts unless price tracking is approved.\n"
                + _OPTOUT_NOTICE
            )
            return
        sku = _normalize_watch_sku(args[0])
        if not sku:
            await update.message.reply_text(
                "Invalid product code. Use an ASIN or dp_<code> (letters/digits only)."
            )
            return
        target_inr = None
        if len(args) >= 2:
            raw_t = str(args[1]).strip().lstrip("₹").replace(",", "")
            try:
                import math as _math
                t_val = float(raw_t)
                if not _math.isfinite(t_val) or t_val <= 0:
                    raise ValueError("invalid")
                target_inr = t_val
            except ValueError:
                await update.message.reply_text("Target price must be a positive INR number.")
                return

        from price_intel import add_watch
        store = _get_price_store()
        watch_mode = "price_drop" if target_inr is not None else "restock"
        res = await asyncio.to_thread(
            add_watch, store, chat.id, sku, merchant="amazon_in", watch_mode=watch_mode, target_inr=target_inr
        )
        gated = bool((res or {}).get("gated_to_restock"))
        eff_mode = str((res or {}).get("watch_mode") or "restock")
        note = (
            "\nNote: Amazon.in price-target alerts are currently gated — set to restock alerts."
            if gated
            else (f"\nTarget: INR {target_inr:,.0f}" if target_inr is not None else "")
        )
        await update.message.reply_text(
            f"🔔 Watching {sku} ({eff_mode}).{note}\n" + _OPTOUT_NOTICE,
            disable_web_page_preview=True,
        )

    async def cmd_watchlist(update, context):
        chat = update.effective_chat
        if not chat or not update.message:
            return
        from price_intel import list_watches
        store = _get_price_store()
        watches = await asyncio.to_thread(list_watches, store, chat.id)
        if not watches:
            await update.message.reply_text(
                "Your watchlist is empty. Send /watch <ASIN> to add one.\n" + _OPTOUT_NOTICE
            )
            return
        lines = [f"🔔 Your Active Watches ({len(watches)}):"]
        for w in watches[:30]:
            sku = str(w.get("sku_id") or "")
            mode = str(w.get("watch_mode") or "restock")
            tgt = w.get("target_inr")
            tgt_lbl = f" <= INR {float(tgt):,.0f}" if tgt not in (None, "") else ""
            lines.append(f"• {sku} ({mode}{tgt_lbl})")
        lines.append("\nRemove one: /unwatch <ASIN> | Remove all: /stop | Delete data: /delete_my_data")
        await update.message.reply_text("\n".join(lines), disable_web_page_preview=True)

    async def cmd_unwatch(update, context):
        chat = update.effective_chat
        if not chat or not update.message:
            return
        args = context.args if context.args else []
        sku = _normalize_watch_sku(args[0]) if args else None
        if args and not sku:
            await update.message.reply_text("Invalid product code.")
            return
        from price_intel import remove_watch
        store = _get_price_store()
        removed = await asyncio.to_thread(remove_watch, store, chat.id, sku)
        if sku:
            msg = f"✅ Removed watch for {sku} ({removed} row(s))."
        else:
            msg = f"✅ Removed all watches ({removed} row(s))."
        await update.message.reply_text(msg)

    async def cmd_stop(update, context):
        chat = update.effective_chat
        if not chat or not update.message:
            return
        from price_intel import remove_watch
        store = _get_price_store()
        removed = await asyncio.to_thread(remove_watch, store, chat.id, None)
        await update.message.reply_text(
            f"🛑 Stopped all alerts ({removed} watch(es) removed). "
            "Send /delete_my_data to erase all stored records immediately."
        )

    async def cmd_delete_my_data(update, context):
        chat = update.effective_chat
        if not chat or not update.message:
            return
        from price_intel import delete_user_data
        store = _get_price_store()
        deleted = await asyncio.to_thread(delete_user_data, store, chat.id)
        await update.message.reply_text(
            f"🗑️ Deleted all stored data for this chat ({deleted} record(s) permanently removed)."
        )

    return [
        ("watch", cmd_watch),
        ("watchlist", cmd_watchlist),
        ("unwatch", cmd_unwatch),
        ("stop", cmd_stop),
        ("delete_my_data", cmd_delete_my_data),
    ]


def make_my_chat_member_handler():
    """
    Return async ChatMemberHandler callback for `my_chat_member` updates.
    On private-chat status `kicked`/`left`, immediately hard-delete user data.
    """

    async def handle_my_chat_member(update, context):
        mcm = getattr(update, "my_chat_member", None)
        if not mcm:
            return
        chat = getattr(mcm, "chat", None)
        if not chat or getattr(chat, "type", "") != "private":
            return
        new_member = getattr(mcm, "new_chat_member", None)
        status = str(getattr(new_member, "status", "") or "").strip().lower()
        if status in ("kicked", "left"):
            from price_intel import delete_user_data
            store = _get_price_store()
            await asyncio.to_thread(delete_user_data, store, chat.id)

    return handle_my_chat_member
