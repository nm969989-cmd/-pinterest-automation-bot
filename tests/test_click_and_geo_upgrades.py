import sqlite3
import unittest
from unittest.mock import MagicMock, patch

import config
import database
import keep_alive
import telegram_bot


class TestMultiCountryAndWallpaperRouting(unittest.TestCase):
    def setUp(self):
        self.client = keep_alive.app.test_client()
        self.sample_link = {
            "target_url": "https://www.amazon.com/dp/B0H8PTBTCJ?tag=animeasthet-20",
            "anime_name": "Horimiya",
            "title": "Horimiya Otaku Wall Decor Print",
            "image_url": "https://ik.imagekit.io/demo/horimiya.png",
        }

    def test_de_routes_to_amazon_de_when_tag_set(self):
        with patch.object(config, "AMAZON_AFFILIATE_TAG_DE", "anime-de-21"):
            m_key, domain, tag, disp = keep_alive._resolve_amazon_storefront("DE", "")
        self.assertEqual(m_key, "amazon_de")
        self.assertEqual(domain, "www.amazon.de")
        self.assertEqual(tag, "anime-de-21")
        self.assertEqual(disp, "Amazon DE")

    def test_de_falls_back_to_amazon_us_when_tag_unset(self):
        with patch.object(config, "AMAZON_AFFILIATE_TAG_DE", ""):
            m_key, domain, _, disp = keep_alive._resolve_amazon_storefront("DE", "")
        self.assertEqual(m_key, "amazon_us")
        self.assertEqual(domain, "www.amazon.com")
        self.assertEqual(disp, "Amazon US")

    def test_wallpaper_param_renders_dl_even_when_bridge_mode_false(self):
        with patch("database.get_tracked_link_data", return_value=self.sample_link), \
             patch.object(config, "BRIDGE_MODE_ENABLED", False), \
             patch.object(config, "BRIDGE_AD_HTML", "<div id='ad'>Ad</div>"):
            resp = self.client.get("/r/abc123?m=wallpaper")
            body = resp.get_data(as_text=True)
            self.assertEqual(resp.status_code, 200)
            self.assertIn("<div id='ad'>Ad</div>", body)
            self.assertIn("https://ik.imagekit.io/demo/horimiya.png", body)

    def test_r_redirects_directly_to_amazon_when_bridge_mode_false(self):
        with patch("database.get_tracked_link_data", return_value=self.sample_link), \
             patch("database.record_link_click"), \
             patch("database.count_clicks_today", return_value=5), \
             patch("link_healer.resolve_or_heal_link", return_value=self.sample_link["target_url"]), \
             patch.object(config, "BRIDGE_MODE_ENABLED", False), \
             patch.object(config, "CLICK_NOTIFICATION", False):
            resp = self.client.get("/r/abc123")
            self.assertEqual(resp.status_code, 302)
            self.assertIn("amazon.com", resp.location)


class TestAsinMetadataRecovery(unittest.TestCase):
    def test_lookup_asin_metadata_from_pin_queue(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE tracked_links (code TEXT, target_url TEXT, anime_name TEXT, title TEXT, image_url TEXT, created_at TIMESTAMP)")
        conn.execute("CREATE TABLE pin_queue (id INTEGER PRIMARY KEY, anime_name TEXT, title TEXT, image_url TEXT, amazon_link TEXT)")
        conn.execute("CREATE TABLE bridge_visits (id INTEGER PRIMARY KEY, code TEXT, anime_name TEXT, title TEXT)")
        conn.execute(
            "INSERT INTO pin_queue (anime_name, title, image_url, amazon_link) VALUES (?, ?, ?, ?)",
            ("Frieren", "Frieren 4K Wallpaper", "https://img/frieren.png", "https://www.amazon.com/dp/B0GS772B83?tag=animeasthet-20"),
        )
        anime, title, img = database._lookup_asin_metadata(conn, "B0GS772B83")
        self.assertEqual(anime, "Frieren")
        self.assertEqual(title, "Frieren 4K Wallpaper")
        self.assertEqual(img, "https://img/frieren.png")
        conn.close()


class TestSmartClickAlerts(unittest.TestCase):
    def test_smart_mode_suppresses_non_milestone_low_tier_country(self):
        telegram_bot._last_click_alerts.clear()
        telegram_bot._last_global_click_alert = 0.0
        mock_app = MagicMock()
        mock_loop = MagicMock()
        with patch.object(config, "CLICK_NOTIFICATION", True), \
             patch.object(config, "CLICK_ALERT_MODE", "smart"), \
             patch.object(telegram_bot, "_app_ref", mock_app), \
             patch.object(telegram_bot, "_loop_ref", mock_loop), \
             patch.dict(telegram_bot._state, {"admin_chat_id": "12345"}), \
             patch("asyncio.run_coroutine_threadsafe") as mock_run:
            telegram_bot.notify_link_clicked("Horimiya", "Test Pin", today_count=7, source="Pinterest", country="ID")
            mock_run.assert_not_called()

            telegram_bot.notify_link_clicked("Horimiya", "Test Pin", today_count=10, source="Pinterest", country="ID")
            mock_run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
