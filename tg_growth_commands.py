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
        msg = format_hook_stats_message()
        try:
            await update.message.reply_text(msg, parse_mode="Markdown")
        except Exception:
            await update.message.reply_text(msg)

    async def cmd_rss_feeds(update, context):
        if not is_admin_fn(update):
            return
        from rss_feeds import SUPPORTED_GENRES, count_rss_items_by_genre, count_drop_items
        base = (getattr(config, "APP_BASE_URL", "") or "https://pinterest-automation-bot.onrender.com").rstrip("/")
        counts = count_rss_items_by_genre()
        drops_count = count_drop_items()
        lines = [
            "📡 Multi-Board Pinterest RSS Feeds",
            f"• Master ({counts.get('total', 0)} items): {base}/feed.xml",
            f"• Price Drops ≥15% ({drops_count} items): {base}/feed/drops.xml",
            "",
        ]
        for g in SUPPORTED_GENRES:
            lines.append(f"• {g.capitalize()} ({counts.get(g, 0)}): {base}/feed/{g}.xml")
        lines.extend([
            "",
            "📰 Flipboard Magazine RSS (free extra traffic):",
            f"• Add {base}/feed.xml & {base}/feed/drops.xml under Magazine Settings → RSS Feed.",
        ])
        await update.message.reply_text("\n".join(lines))

    async def cmd_seed_rss(update, context):
        if not is_admin_fn(update):
            return
        from rss_feeds import backfill_tracked_links
        seeded = backfill_tracked_links(limit=60)
        await update.message.reply_text(
            f"🌱 RSS Seeder Complete\n"
            f"• Added {seeded} new pin(s) to tracked_links / /feed.xml.\n"
            f"Use /rss_feeds to view item counts per board."
        )

    async def cmd_prune_images(update, context):
        if not is_admin_fn(update):
            return
        args = [a.lower() for a in (context.args or [])]
        dry_run = "--dry" in args or "dry" in args
        from image_pruner import prune_dead_images
        res = prune_dead_images(dry_run=dry_run, limit=40)
        prefix = "🔎 [DRY RUN] " if dry_run else "🧹 "
        lines = [
            f"{prefix}Dead-Image Pruner Complete",
            f"• Checked: {res['checked']}",
            f"• {'Would prune' if dry_run else 'Pruned'} (404/410): {res['pruned']}",
            f"• Kept healthy: {res['kept']}",
        ]
        await update.message.reply_text("\n".join(lines))

    async def cmd_instabox(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import get_machine_status, get_config_checklist

        st = await asyncio.to_thread(get_machine_status)
        chk = get_config_checklist()
        flag = lambda v: "ON" if v else "MISSING"

        if st.get("ok"):
            mem_gib = round((st.get("mem_mib") or 0) / 1024, 1)
            machine_block = (
                f"• Machine: {st.get('name')} ({st.get('state')}, ready={st.get('ready')})\n"
                f"• Specs: {st.get('vcpus')} vCPU / {mem_gib} GiB RAM / {st.get('disk_gib')} GiB /data\n"
                f"• Auto-Suspend: {int((st.get('auto_suspend_sec') or 1800) / 60)} min idle"
            )
        else:
            machine_block = f"• Machine: Error — {st.get('error', 'Unavailable')}"

        lines = [
            "InstaBox + Render Stack Status",
            "",
            machine_block,
            "",
            "Active & Added:",
            f"• INSTABOX_API_KEY: {flag(chk['INSTABOX_API_KEY'])}",
            f"• INSTABOX_MACHINE_ID: {flag(chk['INSTABOX_MACHINE_ID'])}",
            f"• SYNC_API_TOKEN: {flag(chk['SYNC_API_TOKEN'])}",
            f"• Auto Schedule (03:00 & 15:00 IST): {flag(chk.get('INSTABOX_AUTO_ENABLED', True))}",
            f"• BRIDGE_MODE_ENABLED: {flag(chk['BRIDGE_MODE_ENABLED'])}",
            f"• Direct Offer Link: {flag(chk['BRIDGE_AD_CONFIGURED'])}",
            f"• Amazon US Tag: {flag(chk['AMAZON_AFFILIATE_TAG_US'])}",
            f"• Amazon IN Tag: {flag(chk['AMAZON_AFFILIATE_TAG_IN'])}",
            f"• AliExpress Link: {flag(chk['INVOLVE_ASIA_ALIEXPRESS_URL'])}",
            "",
            "Still Needed:",
            f"• INVOLVE_ASIA_API_KEY: {flag(chk['INVOLVE_ASIA_API_KEY'])}",
            f"• INVOLVE_ASIA_API_SECRET: {flag(chk['INVOLVE_ASIA_API_SECRET'])}",
            "",
            "Run /run_instabox to wake InstaBox and scan real tracked links.",
        ]
        await update.message.reply_text("\n".join(lines))

    async def cmd_run_instabox(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import trigger_worker_scan

        await update.message.reply_text("Waking InstaBox & running Playwright stock/price scan...")
        res = await asyncio.to_thread(trigger_worker_scan, 120)
        if res.get("ok"):
            out = res.get("stdout") or "(no output)"
            await update.message.reply_text(f"InstaBox Scan Complete (exit 0)\n\n{out}")
        else:
            err = res.get("error") or res.get("stderr") or res.get("stdout") or "Unknown error"
            await update.message.reply_text(
                f"InstaBox Scan Failed (exit {res.get('exit_code', 'err')})\n\n{err[:1500]}"
            )

    async def cmd_instabox_report(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import fetch_weekly_price_digest

        await update.message.reply_text("Fetching 7-day InstaBox price-history digest...")
        res = await asyncio.to_thread(fetch_weekly_price_digest, 45)
        if res.get("ok") and res.get("summary"):
            await update.message.reply_text(res["summary"])
        else:
            await update.message.reply_text(f"Digest unavailable: {res.get('error', 'Unknown error')}")

    async def cmd_tag_sweep(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import run_tag_sweep

        await update.message.reply_text("Running InstaBox regional tag sweep across tracked links...")
        res = await asyncio.to_thread(run_tag_sweep, 60)
        if res.get("ok"):
            out = res.get("stdout") or "(no output)"
            await update.message.reply_text(f"Tag Sweep Complete (exit 0)\n\n{out}")
        else:
            err = res.get("error") or res.get("stderr") or res.get("stdout") or "Unknown error"
            await update.message.reply_text(f"Tag Sweep Failed\n\n{err[:1500]}")

    async def cmd_backup_now(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import run_daily_backup

        await update.message.reply_text("Triggering InstaBox backup snapshot...")
        res = await asyncio.to_thread(run_daily_backup, 45)
        if res.get("ok"):
            out = res.get("stdout") or "(no output)"
            await update.message.reply_text(f"Backup Complete (exit 0)\n\n{out}")
        else:
            err = res.get("error") or res.get("stderr") or res.get("stdout") or "Unknown error"
            await update.message.reply_text(f"Backup Failed\n\n{err[:1500]}")

    async def cmd_check_ads(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import run_ad_check

        await update.message.reply_text("Running headless Chromium ad-slot check on /deals...")
        res = await asyncio.to_thread(run_ad_check, 60)
        if res.get("ok"):
            out = res.get("stdout") or "(no output)"
            await update.message.reply_text(f"Ad Check Complete (exit 0)\n\n{out}")
        else:
            err = res.get("error") or res.get("stderr") or res.get("stdout") or "Unknown error"
            await update.message.reply_text(f"Ad Check Failed\n\n{err[:1500]}")

    async def cmd_restore_backup(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import run_restore_backup

        await update.message.reply_text("Running additive restore from latest InstaBox backup...")
        res = await asyncio.to_thread(run_restore_backup, 45)
        if res.get("ok"):
            out = res.get("stdout") or "(no output)"
            await update.message.reply_text(f"Restore Complete (exit 0)\n\n{out}")
        else:
            err = res.get("error") or res.get("stderr") or res.get("stdout") or "Unknown error"
            await update.message.reply_text(f"Restore Failed\n\n{err[:1500]}")

    async def cmd_clean_titles(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import run_title_cleaner

        await update.message.reply_text("Cleaning generic 'Anime' titles using real Amazon /dp/ product names...")
        res = await asyncio.to_thread(run_title_cleaner, 90)
        if res.get("ok"):
            out = res.get("stdout") or "(no output)"
            await update.message.reply_text(f"Title Cleanup Complete (exit 0)\n\n{out}")
        else:
            err = res.get("error") or res.get("stderr") or res.get("stdout") or "Unknown error"
            await update.message.reply_text(f"Title Cleanup Failed\n\n{err[:1500]}")

    async def cmd_ia_status(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from involve_asia import has_api_credentials, fetch_conversions
        ali = bool(runtime_config.get_effective_aliexpress_url())
        shopee_lines = []
        for cc in ("MY", "SG", "PH", "ID"):
            u = runtime_config.get_effective_shopee_url(cc)
            shopee_lines.append(f"• Shopee {cc}: {'ON' if u else 'PENDING / NOT SET'}")
        api_ready = has_api_credentials()
        api_detail = "PENDING APPROVAL (add INVOLVE_ASIA_API_KEY & SECRET on Render)"
        if api_ready:
            res = await asyncio.to_thread(fetch_conversions, 7)
            if res.get("ok"):
                api_detail = f"LIVE ({res['conversions']} conversions, {res['approved_commission']} {res.get('currency', 'USD')} approved)"
            else:
                api_detail = f"CONFIGURED (error: {res.get('error', 'unavailable')})"
        lines = [
            "🌏 Involve Asia Status",
            f"• AliExpress Global: {'ON' if ali else 'NOT SET'}",
            *shopee_lines,
            f"• API Auto-Sync: {api_detail}",
        ]
        await update.message.reply_text("\n".join(lines))

    async def cmd_smoke_test(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import run_funnel_smoke
        await update.message.reply_text("Running peak-hour funnel smoke test on InstaBox...")
        res = await asyncio.to_thread(run_funnel_smoke, 60)
        if res.get("ok"):
            out = res.get("stdout") or "(no output)"
            await update.message.reply_text(f"Funnel Smoke Test Passed (exit 0)\n\n{out}")
        else:
            err = res.get("error") or res.get("stderr") or res.get("stdout") or "Unknown error"
            await update.message.reply_text(f"Funnel Smoke Test Failed\n\n{err[:1500]}")

    async def cmd_in_deals(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import run_in_fashion_finder
        await update.message.reply_text("Checking Indian anime fashion links (Flipkart / Myntra / Ajio)...")
        res = await asyncio.to_thread(run_in_fashion_finder, 45)
        if res.get("ok"):
            out = res.get("stdout") or "(no output)"
            await update.message.reply_text(f"Indian Anime Fashion Links\n\n{out[:3500]}")
        else:
            err = res.get("error") or res.get("stderr") or res.get("stdout") or "Unknown error"
            await update.message.reply_text(f"IN Deals Finder Failed\n\n{err[:1500]}")

    async def cmd_thumb_sweep(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import run_thumbnail_sweep
        await update.message.reply_text("Running broken-thumbnail sweep on InstaBox...")
        res = await asyncio.to_thread(run_thumbnail_sweep, 90)
        if res.get("ok"):
            out = res.get("stdout") or "(no output)"
            kb = None
            try:
                from telegram import InlineKeyboardButton, InlineKeyboardMarkup
                if "BROKEN" in out or "broken=" in out and "broken=0" not in out:
                    kb = InlineKeyboardMarkup([
                        [InlineKeyboardButton("🔁 Rescue Now (InstaBox Scan)", callback_data="hub:ib_scan")]
                    ])
            except Exception:
                kb = None
            await update.message.reply_text(f"Thumbnail Sweep Complete\n\n{out[:2500]}", reply_markup=kb)
        else:
            err = res.get("error") or res.get("stderr") or res.get("stdout") or "Unknown error"
            await update.message.reply_text(f"Thumbnail Sweep Failed\n\n{err[:1500]}")

    async def cmd_build_hub(update, context):
        if not is_admin_fn(update):
            return
        import asyncio
        from instabox_bridge import run_build_static_hub
        await update.message.reply_text("Building Cloudflare Pages static anime deals hub on InstaBox...")
        res = await asyncio.to_thread(run_build_static_hub, 60)
        if res.get("ok"):
            out = res.get("stdout") or "(no output)"
            await update.message.reply_text(f"Static Hub Built (exit 0)\n\n{out[:2000]}")
        else:
            err = res.get("error") or res.get("stderr") or res.get("stdout") or "Unknown error"
            await update.message.reply_text(f"Static Hub Build Failed\n\n{err[:1500]}")

    return [
        ("rss_status", cmd_rss_status),
        ("rss_feeds", cmd_rss_feeds),
        ("seed_rss", cmd_seed_rss),
        ("prune_images", cmd_prune_images),
        ("setverify", cmd_setverify),
        ("rescue_dead", cmd_rescue_dead),
        ("hookstats", cmd_hookstats),
        ("instabox", cmd_instabox),
        ("run_instabox", cmd_run_instabox),
        ("instabox_report", cmd_instabox_report),
        ("tag_sweep", cmd_tag_sweep),
        ("backup_now", cmd_backup_now),
        ("restore_backup", cmd_restore_backup),
        ("check_ads", cmd_check_ads),
        ("smoke_test", cmd_smoke_test),
        ("thumb_sweep", cmd_thumb_sweep),
        ("build_hub", cmd_build_hub),
        ("in_deals", cmd_in_deals),
        ("clean_titles", cmd_clean_titles),
        ("ia_status", cmd_ia_status),
    ]
