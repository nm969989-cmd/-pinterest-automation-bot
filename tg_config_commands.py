"""
tg_config_commands.py — Live Telegram Config Commands
=====================================================
Admin-only commands that update runtime overrides in SQLite `bot_metadata`
(synced to JSONBin) without editing Render environment variables:
  /setad <url|clear>       - Update/clear direct ad link URL
  /setwebhook <url|clear>  - Update/clear webhook URL (IFTTT / Make.com)
  /toggle_bridge           - Toggle /p/<code> showcase bridge mode ON/OFF
  /setmax_ifttt <0-25>     - Set daily IFTTT pin cap (default: 1)
"""

import runtime_config


def make_config_handlers(is_admin_fn):
    """Build and return list of (command_name, async_handler) tuples."""

    async def cmd_setad(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            cur = runtime_config.get_effective_ad_direct_url() or "(not set)"
            await update.message.reply_text(
                f"⚡ Current direct ad link:\n{cur}\n\n"
                "Usage:\n"
                "/setad https://your-ad-link\n"
                "/setad clear"
            )
            return
        val = args[0].strip()
        if val.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(runtime_config.KEY_AD_DIRECT_URL, "__CLEARED__")
            await update.message.reply_text("✅ Direct ad link cleared.")
            return
        if not val.startswith(("http://", "https://")):
            await update.message.reply_text("❌ URL must start with https:// or http://")
            return
        runtime_config.set_setting(runtime_config.KEY_AD_DIRECT_URL, val)
        await update.message.reply_text(f"✅ Live direct ad link updated!\n{val}")

    async def cmd_setwebhook(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            cur = runtime_config.get_effective_webhook_url()
            provider = runtime_config.get_webhook_provider_name(cur)
            masked = (cur[:48] + "...") if len(cur) > 48 else (cur or "(not set)")
            await update.message.reply_text(
                f"🔗 Active webhook provider: {provider}\n"
                f"URL: {masked}\n\n"
                "Usage:\n"
                "/setwebhook https://maker.ifttt.com/trigger/.../with/key/...\n"
                "/setwebhook clear"
            )
            return
        val = args[0].strip()
        if val.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(runtime_config.KEY_WEBHOOK_URL, "__CLEARED__")
            await update.message.reply_text("✅ Runtime webhook override cleared (reverted to none).")
            return
        if not val.startswith(("http://", "https://")):
            await update.message.reply_text("❌ Webhook URL must start with https://")
            return
        runtime_config.set_setting(runtime_config.KEY_WEBHOOK_URL, val)
        provider = runtime_config.get_webhook_provider_name(val)
        await update.message.reply_text(f"✅ Live webhook updated!\nProvider: {provider}")

    async def cmd_toggle_bridge(update, context):
        if not is_admin_fn(update):
            return
        cur = runtime_config.get_effective_bridge_mode()
        new_val = not cur
        runtime_config.set_setting(runtime_config.KEY_BRIDGE_MODE, "true" if new_val else "false")
        status = "🟢 ON (/r/<code> opens /p/<code> showcase)" if new_val else "⚪ OFF (/r/<code> redirects directly)"
        await update.message.reply_text(f"🌉 Bridge Showcase Mode: {status}")

    async def cmd_setmax_ifttt(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        usage = runtime_config.get_ifttt_usage()
        if not args:
            await update.message.reply_text(
                f"📊 IFTTT Free Budget\n"
                f"• Today: {usage['today']} / {usage['daily_cap']} pins\n"
                f"• This Month: {usage['month']} / {usage['monthly_cap']} pins "
                f"(~{usage['credits_used_est']}/{usage['credits_limit']} credits)\n\n"
                "Usage: /setmax_ifttt <0-25>"
            )
            return
        try:
            n = int(args[0].strip())
            if not (0 <= n <= 25):
                raise ValueError()
        except ValueError:
            await update.message.reply_text("❌ Please enter a whole number between 0 and 25.")
            return
        runtime_config.set_setting(runtime_config.KEY_IFTTT_MAX_DAILY, str(n))
        await update.message.reply_text(
            f"✅ IFTTT daily pin cap set to {n}/day.\n"
            f"(Free plan limit: ~{usage['monthly_cap']} pins/month at 40 credits/pin.)"
        )

    async def cmd_setfallback(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            cur = runtime_config.get_effective_fallback_webhook_url()
            provider = runtime_config.get_webhook_provider_name(cur)
            masked = (cur[:48] + "...") if len(cur) > 48 else (cur or "(not set)")
            await update.message.reply_text(
                f"🛡️ Backup fallback webhook provider: {provider}\n"
                f"URL: {masked}\n\n"
                "Used automatically if primary webhook fails or hits its daily credit cap.\n"
                "Usage:\n"
                "/setfallback https://backup-webhook-url\n"
                "/setfallback clear"
            )
            return
        val = args[0].strip()
        if val.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(runtime_config.KEY_FALLBACK_WEBHOOK_URL, "__CLEARED__")
            await update.message.reply_text("✅ Backup fallback webhook cleared.")
            return
        if not val.startswith(("http://", "https://")):
            await update.message.reply_text("❌ Webhook URL must start with https://")
            return
        runtime_config.set_setting(runtime_config.KEY_FALLBACK_WEBHOOK_URL, val)
        provider = runtime_config.get_webhook_provider_name(val)
        await update.message.reply_text(f"✅ Backup fallback webhook updated!\nProvider: {provider}")

    async def cmd_setali(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            cur = runtime_config.get_effective_aliexpress_url() or "(not set)"
            await update.message.reply_text(
                f"🛍️ Current Involve Asia AliExpress link:\n{cur}\n\n"
                "Usage:\n/setali https://invl.me/...\n/setali clear"
            )
            return
        val = args[0].strip()
        if val.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(runtime_config.KEY_ALIEXPRESS_URL, "__CLEARED__")
            await update.message.reply_text("✅ AliExpress tracking link cleared.")
            return
        if not val.startswith(("http://", "https://")):
            await update.message.reply_text("❌ URL must start with https:// or http://")
            return
        runtime_config.set_setting(runtime_config.KEY_ALIEXPRESS_URL, val)
        await update.message.reply_text(f"✅ Live AliExpress link updated!\n{val}")

    async def cmd_setshopee(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if len(args) < 2 or args[0].strip().upper() not in ("MY", "SG", "PH", "ID"):
            lines = ["🧡 Shopee SEA Live Links:"]
            for cc in ("MY", "SG", "PH", "ID"):
                u = runtime_config.get_effective_shopee_url(cc) or "(not set)"
                lines.append(f"• {cc}: {u}")
            lines.append("\nUsage:\n/setshopee <my|sg|ph|id> https://invl.me/...\n/setshopee <my|sg|ph|id> clear")
            await update.message.reply_text("\n".join(lines))
            return
        cc = args[0].strip().upper()
        val = args[1].strip()
        key = f"{runtime_config.KEY_SHOPEE_URL_PREFIX}{cc.lower()}"
        if val.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(key, "__CLEARED__")
            await update.message.reply_text(f"✅ Shopee {cc} link cleared.")
            return
        if not val.startswith(("http://", "https://")):
            await update.message.reply_text("❌ URL must start with https:// or http://")
            return
        runtime_config.set_setting(key, val)
        await update.message.reply_text(f"✅ Shopee {cc} live link updated!\n{val}")

    async def cmd_setcat_in(update, context):
        if not is_admin_fn(update):
            return
        valid_cats = ", ".join(runtime_config.VALID_MERCH_CATEGORIES)
        args = context.args if context.args else []
        if not args:
            mapping = runtime_config.list_cat_in_links()
            usage = (
                "Usage:\n"
                "/setcat_in <hoodies|dresses|keychains|wall-stickers|wall-paint> <earnkaro|grabcash> <https://...>\n"
                "/setcat_in <category> clear"
            )
            if not mapping:
                await update.message.reply_text(
                    f"🇮🇳 No per-category India links set yet.\n\n{usage}"
                )
                return
            lines = ["🇮🇳 Per-Category India Links:"]
            for cat in runtime_config.VALID_MERCH_CATEGORIES:
                ent = mapping.get(cat)
                if isinstance(ent, dict) and ent:
                    parts = [f"{m}: {u}" for m, u in ent.items()]
                    lines.append(f"• {cat} — {' | '.join(parts)}")
            lines.append("")
            lines.append(usage)
            await update.message.reply_text("\n".join(lines)[:3500])
            return
        cat = args[0].strip().lower()
        if cat not in runtime_config.VALID_MERCH_CATEGORIES:
            await update.message.reply_text(f"❌ Category must be one of: {valid_cats}")
            return
        if len(args) >= 2 and args[1].strip().lower() == "clear":
            runtime_config.set_cat_in_link(cat, "clear", "")
            await update.message.reply_text(f"✅ Cleared custom India links for category '{cat}'.")
            return
        if len(args) < 3:
            await update.message.reply_text(
                "Usage:\n/setcat_in <category> <earnkaro|grabcash> <https://...>\n/setcat_in <category> clear"
            )
            return
        merch = args[1].strip().lower()
        url = args[2].strip()
        if merch not in ("earnkaro", "grabcash"):
            await update.message.reply_text("❌ Merchant must be `earnkaro` or `grabcash`.")
            return
        if not url.startswith(("http://", "https://")) and url.lower() not in ("clear", "off", "none", "reset"):
            await update.message.reply_text("❌ URL must start with https:// or http://")
            return
        runtime_config.set_cat_in_link(cat, merch, url)
        if url.lower() in ("clear", "off", "none", "reset"):
            await update.message.reply_text(f"✅ Cleared {merch} link for category '{cat}'.")
        else:
            await update.message.reply_text(f"✅ Saved {merch} link for category '{cat}':\n{url}")

    async def cmd_setearnkaro(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            cur = runtime_config.get_effective_earnkaro_url() or "(not set)"
            await update.message.reply_text(
                f"🇮🇳 Current EarnKaro India link:\n{cur}\n\n"
                "Usage:\n/setearnkaro https://ekaro.in/...\n/setearnkaro clear"
            )
            return
        val = args[0].strip()
        if val.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(runtime_config.KEY_EARNKARO_IN_URL, "__CLEARED__")
            await update.message.reply_text("✅ EarnKaro India link cleared.")
            return
        if not val.startswith(("http://", "https://")):
            await update.message.reply_text("❌ URL must start with https:// or http://")
            return
        runtime_config.set_setting(runtime_config.KEY_EARNKARO_IN_URL, val)
        await update.message.reply_text(f"✅ Live EarnKaro India link updated!\n{val}")

    async def cmd_setekprofit(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            val, ts = runtime_config.get_earnkaro_profit()
            cur = f"₹{val:.2f} (updated {ts})" if val is not None else "(not logged yet)"
            await update.message.reply_text(
                f"🇮🇳 Saved EarnKaro Profit: {cur}\n\n"
                "Usage:\n/setekprofit 30\n/setekprofit 45.50\n/setekprofit clear\n\n"
                "Check real profit at: https://earnkaro.com/my-earnings"
            )
            return
        raw = args[0].strip().lstrip("₹").replace(",", "")
        if raw.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(runtime_config.KEY_EARNKARO_PROFIT_INR, "__CLEARED__")
            runtime_config.set_setting(runtime_config.KEY_EARNKARO_PROFIT_AT, "")
            await update.message.reply_text("✅ Saved EarnKaro profit cleared.")
            return
        try:
            amt = float(raw)
            if amt < 0:
                raise ValueError("negative")
        except ValueError:
            await update.message.reply_text("❌ Enter a valid non-negative ₹ amount (e.g. /setekprofit 30).")
            return
        ts = runtime_config.set_earnkaro_profit(amt)
        await update.message.reply_text(
            f"✅ Saved real EarnKaro profit: ₹{amt:.2f}\n"
            f"Updated: {ts}\n\n"
            "Now shown in /revenue, /clicks, and /digest."
        )

    async def cmd_setcuelinks(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            cur = runtime_config.get_effective_cuelinks_url() or "(not set)"
            await update.message.reply_text(
                f"🔗 Current Cuelinks affiliate link:\n{cur}\n\n"
                "Usage:\n/setcuelinks https://linksredirect.com/...\n/setcuelinks clear"
            )
            return
        val = args[0].strip()
        if val.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(runtime_config.KEY_CUELINKS_URL, "__CLEARED__")
            await update.message.reply_text("✅ Cuelinks link cleared.")
            return
        if not val.startswith(("http://", "https://")):
            await update.message.reply_text("❌ URL must start with https:// or http://")
            return
        runtime_config.set_setting(runtime_config.KEY_CUELINKS_URL, val)
        await update.message.reply_text(f"✅ Live Cuelinks link updated!\n{val}")

    async def cmd_setgrabcash(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            cur = runtime_config.get_effective_grabcash_url() or "(not set)"
            await update.message.reply_text(
                f"💸 Current GrabCash India link:\n{cur}\n\n"
                "Usage:\n/setgrabcash https://...\n/setgrabcash clear"
            )
            return
        val = args[0].strip()
        if val.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(runtime_config.KEY_GRABCASH_URL, "__CLEARED__")
            await update.message.reply_text("✅ GrabCash link cleared.")
            return
        if not val.startswith(("http://", "https://")):
            await update.message.reply_text("❌ URL must start with https:// or http://")
            return
        runtime_config.set_setting(runtime_config.KEY_GRABCASH_URL, val)
        await update.message.reply_text(f"✅ Live GrabCash link updated!\n{val}")

    async def cmd_setextrape(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            cur = runtime_config.get_effective_extrape_url() or "(not set)"
            await update.message.reply_text(
                f"🪙 Current ExtraPe India link:\n{cur}\n\n"
                "Usage:\n/setextrape https://...\n/setextrape clear"
            )
            return
        val = args[0].strip()
        if val.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(runtime_config.KEY_EXTRAPE_URL, "__CLEARED__")
            await update.message.reply_text("✅ ExtraPe link cleared.")
            return
        if not val.startswith(("http://", "https://")):
            await update.message.reply_text("❌ URL must start with https:// or http://")
            return
        runtime_config.set_setting(runtime_config.KEY_EXTRAPE_URL, val)
        await update.message.reply_text(f"✅ Live ExtraPe India link updated!\n{val}")

    async def cmd_setimpact(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            cur = runtime_config.get_effective_impact_url() or "(not set)"
            await update.message.reply_text(
                f"🌍 Current Impact/Global partner link:\n{cur}\n\n"
                "Usage:\n/setimpact https://...\n/setimpact clear"
            )
            return
        val = args[0].strip()
        if val.lower() in ("clear", "off", "none", "reset"):
            runtime_config.set_setting(runtime_config.KEY_IMPACT_GLOBAL_URL, "__CLEARED__")
            await update.message.reply_text("✅ Impact/Global link cleared.")
            return
        if not val.startswith(("http://", "https://")):
            await update.message.reply_text("❌ URL must start with https:// or http://")
            return
        runtime_config.set_setting(runtime_config.KEY_IMPACT_GLOBAL_URL, val)
        await update.message.reply_text(f"✅ Live Impact/Global partner link updated!\n{val}")

    async def cmd_setanime_in(update, context):
        if not is_admin_fn(update):
            return
        args = context.args if context.args else []
        if not args:
            mapping = runtime_config.list_anime_in_links()
            if not mapping:
                await update.message.reply_text(
                    "🇮🇳 No per-anime India deep links set yet.\n\n"
                    "Usage:\n"
                    "/setanime_in naruto earnkaro https://fktr.in/...\n"
                    "/setanime_in naruto grabcash https://grbcsh.in/...\n"
                    "/setanime_in naruto clear"
                )
                return
            lines = ["🇮🇳 Per-Anime India Deep Links:"]
            for k, ent in sorted(mapping.items()):
                parts = [f"{m}: {u}" for m, u in (ent or {}).items()]
                lines.append(f"• {k.title()} — {' | '.join(parts)}")
            await update.message.reply_text("\n".join(lines)[:3500])
            return
        anime = args[0].strip().lower()
        if len(args) >= 2 and args[1].strip().lower() == "clear":
            runtime_config.set_anime_in_link(anime, "clear", "")
            await update.message.reply_text(f"✅ Cleared custom India links for '{anime}'.")
            return
        if len(args) < 3:
            await update.message.reply_text(
                "Usage:\n/setanime_in <anime> <earnkaro|grabcash> <https://...>\n/setanime_in <anime> clear"
            )
            return
        merch = args[1].strip().lower()
        url = args[2].strip()
        if merch not in ("earnkaro", "grabcash"):
            await update.message.reply_text("❌ Merchant must be `earnkaro` or `grabcash`.")
            return
        if not url.startswith(("http://", "https://")) and url.lower() not in ("clear", "off", "none"):
            await update.message.reply_text("❌ URL must start with https:// or http://")
            return
        runtime_config.set_anime_in_link(anime, merch, url)
        await update.message.reply_text(f"✅ Saved {merch} deep link for '{anime}':\n{url}")

    return [
        ("setad", cmd_setad),
        ("setali", cmd_setali),
        ("setshopee", cmd_setshopee),
        ("setearnkaro", cmd_setearnkaro),
        ("setekprofit", cmd_setekprofit),
        ("setcuelinks", cmd_setcuelinks),
        ("setgrabcash", cmd_setgrabcash),
        ("setextrape", cmd_setextrape),
        ("setimpact", cmd_setimpact),
        ("setanime_in", cmd_setanime_in),
        ("setcat_in", cmd_setcat_in),
        ("setwebhook", cmd_setwebhook),
        ("setfallback", cmd_setfallback),
        ("toggle_bridge", cmd_toggle_bridge),
        ("setmax_ifttt", cmd_setmax_ifttt),
    ]
