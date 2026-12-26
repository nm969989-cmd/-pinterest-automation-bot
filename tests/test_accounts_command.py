"""Unit tests for the /accounts Telegram command."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import runtime_config
import telegram_bot


def test_build_accounts_message_contains_sections_and_no_secrets(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", "7607565831")
    monkeypatch.setenv("TELEGRAM_CHANNELS", "@Anime_Naruto_Art_AOT")
    monkeypatch.setenv("MAKE_WEBHOOK_URL", "https://hook.make.com/secret-token-value")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-secret-12345")
    monkeypatch.setenv("BLUESKY_ENABLED", "true")
    monkeypatch.setenv("BLUESKY_HANDLE", "muthelyrics.bsky.social")
    monkeypatch.setenv("BLUESKY_APP_PASSWORD", "abcd-efgh-ijkl-mnop")
    monkeypatch.setattr(runtime_config, "get_setting", lambda key, default="": default)
    monkeypatch.setattr(
        runtime_config,
        "get_effective_webhook_url",
        lambda: "https://hook.make.com/secret-token-value",
    )

    msg = telegram_bot._build_accounts_message(
        bot_username="AnimanoizingBot",
        bot_id="123456789",
        chat_id="7607565831",
        elapsed_s=0.0,
    )

    assert "Connected Accounts &amp; Quick Links" in msg
    assert "@AnimanoizingBot" in msg
    assert "7607565831" in msg
    assert "Involve Asia" in msg
    assert "muthelyrics.bsky.social" in msg
    assert "https://console.cron-job.org/jobs" in msg
    assert "https://github.com/nm969989-cmd/-pinterest-automation-bot" in msg
    assert len(msg) < 4096

    # Ensure raw secrets are never leaked into the message
    assert "secret-token-value" not in msg
    assert "sk-or-secret-12345" not in msg
    assert "abcd-efgh-ijkl-mnop" not in msg


def test_cmd_accounts_replies_with_html(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", "7607565831")

    reply_text = AsyncMock()
    update = SimpleNamespace(
        effective_chat=SimpleNamespace(id=7607565831),
        message=SimpleNamespace(reply_text=reply_text),
    )
    bot = SimpleNamespace(
        get_me=AsyncMock(return_value=SimpleNamespace(username="AnimanoizingBot", id=999))
    )
    context = SimpleNamespace(bot=bot)

    asyncio.run(telegram_bot.cmd_accounts(update, context))

    reply_text.assert_awaited_once()
    args, kwargs = reply_text.call_args
    assert "Connected Accounts" in args[0]
    assert kwargs["parse_mode"] == "HTML"
    assert kwargs["disable_web_page_preview"] is True
