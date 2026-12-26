"""Unit tests for bot/crawler click filtering and unknown-code alert suppression."""

import unittest
from unittest.mock import patch

import config
from keep_alive import app
from pinterest_analytics import is_bot_user_agent


class TestBotAndFallbackFiltering(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_empty_and_headless_user_agents_detected_as_bots(self):
        self.assertTrue(is_bot_user_agent(""))
        self.assertTrue(is_bot_user_agent("   "))
        self.assertTrue(is_bot_user_agent("Mozilla/5.0 HeadlessChrome/120.0"))
        self.assertTrue(is_bot_user_agent("python-requests/2.31.0"))
        self.assertTrue(is_bot_user_agent("UptimeRobot/2.0"))
        self.assertFalse(
            is_bot_user_agent(
                "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Pinterest/11.0"
            )
        )

    def test_unknown_code_redirects_without_telegram_spam(self):
        for fallback_title in ("Anime Merchandise", "Anime Product"):
            fallback = {
                "target_url": "https://www.amazon.com/s?k=anime",
                "anime_name": "Anime",
                "title": fallback_title,
                "image_url": "",
            }
            with patch.object(config, "BRIDGE_MODE_ENABLED", False), \
                 patch("runtime_config.get_effective_bridge_mode", return_value=False), \
                 patch("database.get_tracked_link_data", return_value=fallback), \
                 patch("database.record_link_click") as mock_record, \
                 patch("database.count_clicks_today", return_value=1), \
                 patch("telegram_bot.notify_link_clicked") as mock_notify:
                resp = self.client.get(
                    "/r/unknown_xyz?direct=1",
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                )
                self.assertEqual(resp.status_code, 302)
                mock_record.assert_called_once()
                mock_notify.assert_not_called()

    def test_known_code_notifies_telegram_for_human(self):
        known = {
            "target_url": "https://www.amazon.com/dp/B0CHR8R1L3",
            "anime_name": "Naruto",
            "title": "Naruto 4K Poster",
            "image_url": "https://example.com/naruto.jpg",
        }
        with patch.object(config, "BRIDGE_MODE_ENABLED", False), \
             patch("runtime_config.get_effective_bridge_mode", return_value=False), \
             patch.object(config, "CLICK_NOTIFICATION", True), \
             patch("database.get_tracked_link_data", return_value=known), \
             patch("database.record_link_click") as mock_record, \
             patch("database.count_clicks_today", return_value=5), \
             patch("telegram_bot.notify_link_clicked") as mock_notify:
            resp = self.client.get(
                "/r/dp_B0CHR8R1L3?direct=1",
                headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"},
            )
            self.assertEqual(resp.status_code, 302)
            mock_record.assert_called_once()
            mock_notify.assert_called_once()


if __name__ == "__main__":
    unittest.main()
