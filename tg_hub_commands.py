"""
tg_hub_commands.py — Interactive /hub Inline Panel & Unified Profit Logger
==========================================================================
Keeps all India UPI/bank, InstaBox, Growth, and Tumblr actions reachable via
inline buttons — permanently bypassing Telegram's 100-command menu limit.
"""

import asyncio
import html as _html
import runtime_config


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
            InlineKeyboardButton("⚡ Full Sync", callback_data="hub:full_sync"),
        ],
        [
            InlineKeyboardButton("📊 Revenue", callback_data="hub:revenue"),
            InlineKeyboardButton("📈 Digest", callback_data="hub:digest"),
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
        f"💰 Logged India Total: <b>{_html.escape(tot_str)}</b>\n\n"
        "Tap any button below:"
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
            amt = float(raw)
            if amt < 0:
                raise ValueError("negative")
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


def make_hub_callback_handler(is_admin_fn):
    """Return async CallbackQueryHandler for callback_data matching `hub:*`."""

    async def handle_hub_callback(update, context):
        query = update.callback_query
        if not query:
            return
        if not is_admin_fn(update):
            await query.answer("Admin only", show_alert=True)
            return
        data = (query.data or "").strip()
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
            res = await asyncio.to_thread(trigger_worker_scan, 120)
            out = (res.get("stdout") or res.get("error") or "(done)")[:1500]
            await query.message.reply_text(f"⚙️ InstaBox Scan:\n{out}")
        elif action == "smoke":
            from instabox_bridge import run_funnel_smoke
            await query.message.reply_text("🧪 Running funnel smoke test...")
            res = await asyncio.to_thread(run_funnel_smoke, 60)
            out = (res.get("stdout") or res.get("error") or "(done)")[:1500]
            await query.message.reply_text(f"🧪 Smoke Test:\n{out}")
        elif action == "thumb_sweep":
            from instabox_bridge import run_thumbnail_sweep
            await query.message.reply_text("🖼️ Running broken-thumbnail sweep...")
            res = await asyncio.to_thread(run_thumbnail_sweep, 90)
            out = (res.get("stdout") or res.get("error") or "(done)")[:2000]
            await query.message.reply_text(f"🖼️ Thumbnail Sweep:\n{out}")
        elif action == "build_hub":
            from instabox_bridge import run_build_static_hub
            from database import get_metadata
            last_dt = get_metadata("last_static_hub_build_date", "") or "never"
            await query.message.reply_text(
                f"🌐 Rebuilding Cloudflare Pages static hub...\n"
                f"• Auto-schedule: daily 06:15–06:25 IST (last OK: {last_dt})"
            )
            res = await asyncio.to_thread(run_build_static_hub, 60)
            out = (res.get("stdout") or res.get("error") or "(done)")[:2000]
            await query.message.reply_text(f"🌐 Static Hub Build:\n{out}")
        elif action == "full_sync":
            from instabox_bridge import run_unified_pipeline
            await query.message.reply_text("⚡ Running unified sync pipeline (Render → InstaBox → Static Hub)...")
            res = await asyncio.to_thread(run_unified_pipeline, 150)
            out = (res.get("stdout") or res.get("error") or "(done)")[:2000]
            await query.message.reply_text(f"⚡ Full Sync Complete:\n{out}")
        elif action == "in_deals":
            from instabox_bridge import run_in_fashion_finder
            res = await asyncio.to_thread(run_in_fashion_finder, 45)
            out = (res.get("stdout") or res.get("error") or "(done)")[:2500]
            await query.message.reply_text(f"👗 IN Deals:\n{out}")
        elif action == "anilist":
            from instabox_bridge import run_anilist_sync
            await query.message.reply_text("🔥 Fetching trending anime from AniList...")
            res = await asyncio.to_thread(run_anilist_sync, 30)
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
