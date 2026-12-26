"""
tg_growth_commands.py — RSS, Domain Verify, Hook A/B & Dead-Letter Commands
============================================================================
Admin-only Telegram commands kept in a focused module (prevents bloating
telegram_bot.py):
  /rss_status          - Show /feed.xml URL, item count & Pinterest setup guide
  /setverify <token>   - Set/clear Pinterest p:domain_verify token live
  /rescue_dead [--dry] - Re-queue transient/cap dead-letter pins
  /hookstats           - View IFTTT Hook A/B split results
"""

import config
import runtime_config


def make_growth_handlers(is_admin_fn):
    """Build and return list of (command_name, async_handler) tuples."""

    async def cmd_rss_status(update, context):
        if not is_admin_fn(update):
            return
        base = (getattr(config, "APP_BASE_URL", "") or "https://pinterest-automation-bot.onrender.com").rstrip("/")
        feed_url = f"{base}/feed.xml"
        verify_token = runtime_config.get_effective_domain_verify()
        item_count = 0
        try:
            from database import _get_conn
            with _get_conn() as conn:
                row = conn.execute(
                    "SELECT COUNT(*) FROM tracked_links WHERE image_url IS NOT NULL AND image_url != ''"
                ).fetchone()
                item_count = int(row[0]) if row else 0
        except Exception:
            pass

        verify_status = (
            f"🟢 Set ({verify_token[:6]}...)" if verify_token else "🟡 Not set yet — use /setverify <code>"
        )
        msg = (
            "📡 Pinterest Auto-Publish RSS (Up to 200 Pins/Day FREE)\n\n"
            f"• Feed URL: {feed_url}\n"
            f"• Feed Items Ready: {min(30, item_count)} (latest 30 of {item_count})\n"
            f"• Domain Verify Tag: {verify_status}\n\n"
            "Setup:\n"
            "1. Pinterest Settings → Link to Pinterest → Websites → Claim\n"
            f"   Domain: {base}\n"
            "2. Paste your meta tag code using /setverify <code>\n"
            "3. Complete Claim → Create Pins in bulk → Auto-publish → Connect RSS feed\n"
            f"   Paste: {feed_url}"
        )
        await update.message.reply_text(msg)

    async def cmd_setverify(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            cur = runtime_config.get_effective_domain_verify()
            await update.message.reply_text(
                f"🔑 Current p:domain_verify token: {cur or '(not set)'}\n\n"
                "Usage:\n"
                "/setverify <meta_tag_content_code>\n"
                "/setverify clear"
            )
            return
        val = args[0].strip()
        if val.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(runtime_config.KEY_DOMAIN_VERIFY, "__CLEARED__")
            await update.message.reply_text("✅ Pinterest domain verification token cleared.")
            return
        # Accept either bare token or pasted full meta tag content
        cleaned = val.replace('"', "").replace("'", "").strip()
        runtime_config.set_setting(runtime_config.KEY_DOMAIN_VERIFY, cleaned)
        base = (getattr(config, "APP_BASE_URL", "") or "https://pinterest-automation-bot.onrender.com").rstrip("/")
        await update.message.reply_text(
            f"✅ Domain verification token saved!\n"
            f"• Meta tag live on: {base}/\n"
            f"• HTML file live on: {base}/pinterest-{cleaned}.html"
        )

    async def cmd_rescue_dead(update, context):
        if not is_admin_fn(update):
            return
        args = [a.lower() for a in (context.args or [])]
        dry_run = "--dry" in args or "dry" in args
        from dead_letter_rescuer import rescue_transient_dead_letters
        res = rescue_transient_dead_letters(dry_run=dry_run)
        prefix = "🔎 [DRY RUN] " if dry_run else "🚑 "
        lines = [
            f"{prefix}Dead-Letter Rescue Complete",
            f"• {'Would rescue' if dry_run else 'Rescued'}: {res['rescued']}",
            f"• Skipped (permanent errors): {res['skipped']}",
        ]
        if res["titles"]:
            lines.append("\nPins:")
            for t in res["titles"][:8]:
                lines.append(f"  • {t}")
        await update.message.reply_text("\n".join(lines))

    async def cmd_hookstats(update, context):
        if not is_admin_fn(update):
            return
        from ifttt_hooks import format_hook_stats_message
        await update.message.reply_text(format_hook_stats_message(), parse_mode="Markdown")

    return [
        ("rss_status", cmd_rss_status),
        ("setverify", cmd_setverify),
        ("rescue_dead", cmd_rescue_dead),
        ("hookstats", cmd_hookstats),
    ]
