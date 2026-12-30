import sqlite3
import unittest
from unittest.mock import MagicMock, patch

import config
import database
import keep_alive
import routes_hub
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
             patch.object(config, "BRIDGE_AD_DIRECT_URL", ""):
            resp = self.client.get("/r/abc123?m=wallpaper")
            body = resp.get_data(as_text=True)
            self.assertEqual(resp.status_code, 200)
            self.assertNotIn("adsterra", body.lower())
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

    def test_normalize_amazon_tag_fixes_wrong_regional_tag(self):
        fixed = keep_alive._normalize_amazon_tag(
            "https://www.amazon.com/dp/B0FKGQ5842?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
            "www.amazon.com",
            "animeasthet-20",
        )
        self.assertIn("tag=animeasthet-20", fixed)
        self.assertNotIn("animeasthet06-21", fixed)
        self.assertIn("/dp/B0FKGQ5842", fixed)

    def test_clean_search_query_strips_boilerplate_and_pipes(self):
        q1 = keep_alive._build_clean_amazon_search_query(
            "Anime",
            "Kotobukiya Re:Zero - Starting Life in Another World: Emilia (Memory's Journey) PVC Statue",
        )
        self.assertNotIn("scale figure collectible poster", q1.lower())
        self.assertIn("Kotobukiya", q1)
        self.assertIn("Emilia", q1)
        q2 = keep_alive._build_clean_amazon_search_query(
            "Anime",
            "Anime Fan Art & Poster | Dark Aesthetic Wallpaper HD",
        )
        self.assertNotIn("|", q2)
        self.assertNotIn("Dark Aesthetic Wallpaper", q2)

    def test_india_bridge_shows_exact_us_product_and_similar_in_search(self):
        us_item = {
            "target_url": "https://www.amazon.com/dp/B09H28X35Q?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
            "anime_name": "Re:Zero",
            "title": "Kotobukiya Re:Zero Emilia PVC Statue",
            "image_url": "https://m.media-amazon.com/images/I/612roRv4a1L.jpg",
        }
        with patch("database.get_tracked_link_data", return_value=us_item), \
             patch("link_healer.resolve_or_heal_link", return_value=us_item["target_url"]), \
             patch("pinterest_analytics.record_bridge_visit"), \
             patch("viral_radar.trigger_debounced_radar_check"), \
             patch.object(config, "BRIDGE_MODE_ENABLED", True):
            resp = self.client.get("/r/dp_B09H28X35Q", headers={"CF-IPCountry": "IN"})
            body = resp.get_data(as_text=True)
            self.assertEqual(resp.status_code, 200)
            self.assertIn("View Exact Product on Amazon.com ($)", body)
            self.assertIn("?m=amazon_us", body)
            self.assertIn("Search Similar on Amazon India (₹)", body)
            self.assertIn("?m=amazon_in", body)

    def test_india_redirect_preserves_real_amazon_in_dp_asin(self):
        in_item = {
            "target_url": "https://www.amazon.in/dp/B09TEST123?tag=wrong-21",
            "anime_name": "Naruto",
            "title": "Naruto Action Figure",
            "image_url": "",
        }
        with patch("database.get_tracked_link_data", return_value=in_item), \
             patch("database.record_link_click"), \
             patch("database.count_clicks_today", return_value=1), \
             patch("link_healer.resolve_or_heal_link", return_value=in_item["target_url"]), \
             patch.object(config, "BRIDGE_MODE_ENABLED", True), \
             patch.object(config, "CLICK_NOTIFICATION", False):
            resp = self.client.get("/r/dp_B09TEST123?m=amazon_in", headers={"CF-IPCountry": "IN"})
            self.assertEqual(resp.status_code, 302)
            self.assertIn("https://www.amazon.in/dp/B09TEST123?tag=animeasthet06-21", resp.location)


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


class TestBridgeObsidianAndTrackedLinks(unittest.TestCase):
    def setUp(self):
        self.client = keep_alive.app.test_client()

    def test_bridge_page_image_is_clickable_and_india_shows_inr(self):
        us_item = {
            "target_url": "https://www.amazon.com/dp/B09H28X35Q?tag=animeasthet-20",
            "anime_name": "Re:Zero",
            "title": "Kotobukiya Re:Zero Emilia PVC Statue",
            "image_url": "https://m.media-amazon.com/images/I/612roRv4a1L.jpg",
        }
        mock_conn = MagicMock()
        mock_conn.__enter__.return_value.execute.return_value.fetchone.return_value = (14.99, None, 0.0, "USD")
        with patch("database.get_tracked_link_data", return_value=us_item), \
             patch("database._get_conn", return_value=mock_conn), \
             patch("link_healer.resolve_or_heal_link", return_value=us_item["target_url"]), \
             patch("pinterest_analytics.record_bridge_visit"), \
             patch("viral_radar.trigger_debounced_radar_check"), \
             patch.object(config, "BRIDGE_MODE_ENABLED", True):
            resp = self.client.get("/p/dp_B09H28X35Q", headers={"CF-IPCountry": "IN"})
            body = resp.get_data(as_text=True)
            self.assertEqual(resp.status_code, 200)
            self.assertIn('class="art-preview-link"', body)
            self.assertIn("art-stage studio", body)
            self.assertIn("₹", body)
            self.assertIn('property="product:price:currency" content="USD"', body)

    def test_api_tracked_links_returns_currency_drop_and_lowest_30d(self):
        mock_conn = MagicMock()
        cur = mock_conn.__enter__.return_value
        cur.execute.return_value.fetchone.return_value = (1,)
        cur.execute.return_value.fetchall.return_value = [
            (
                "dp_B09H28X35Q",
                "Re:Zero",
                "Emilia Figure",
                "https://www.amazon.com/dp/B09H28X35Q?tag=animeasthet-20",
                "https://m.media-amazon.com/images/I/612roRv4a1L.jpg",
                39.49,
                1,
                4,
                "USD",
                22.5,
                1,
                50.95,
                4.5,
                42,
            )
        ]
        with patch("database._get_conn", return_value=mock_conn), \
             patch.object(keep_alive, "_check_sync_auth", return_value=(True, None)):
            resp = self.client.get("/api/tracked_links?limit=10&offset=0")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertEqual(len(data["links"]), 1)
            item = data["links"][0]
            self.assertEqual(item["price_currency"], "USD")
            self.assertEqual(item["drop_pct"], 22.5)
            self.assertTrue(item["is_lowest_30d"])
            self.assertEqual(item["prev_price"], 50.95)
            self.assertEqual(item["rating"], 4.5)
            self.assertEqual(item["rating_count"], 42)

    def test_api_public_gallery_filters_telegram_dedupes_and_sets_headers(self):
        def _fake_exec(sql):
            res = MagicMock()
            if "FROM imagekit_posts" in sql:
                res.fetchall.return_value = [
                    ("Gojo Art", "", "https://ik.imagekit.io/demo/gojo.jpg", "https://ik.imagekit.io/demo/gojo.jpg", "2026-12-30T10:00:00Z"),
                    ("Bad TG", "", "https://api.telegram.org/file/bot123/secret.jpg", "https://api.telegram.org/file/bot123/secret.jpg", "2026-12-30T11:00:00Z"),
                ]
            elif "FROM imgbb_posts" in sql:
                res.fetchall.return_value = [
                    ("Gojo Art", "", "https://ik.imagekit.io/demo/gojo.jpg", "https://ibb.co/gojo123", "2026-12-30T09:00:00Z"),
                ]
            elif "FROM tracked_links" in sql:
                res.fetchall.return_value = [
                    ("Gojo Figure", "Jujutsu Kaisen", "https://ik.imagekit.io/demo/gojo.jpg", "dp_GOJO123456", "2026-12-30T08:00:00Z"),
                ]
            else:
                res.fetchall.return_value = []
            return res

        mock_conn = MagicMock()
        mock_conn.__enter__.return_value.execute.side_effect = _fake_exec
        with patch("database._get_conn", return_value=mock_conn):
            resp = self.client.get("/api/public_gallery?limit=10&offset=0")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers.get("Access-Control-Allow-Origin"), "*")
            self.assertIn("max-age=300", resp.headers.get("Cache-Control", ""))
            data = resp.get_json()
            self.assertTrue(data["ok"])
            self.assertEqual(data["total"], 1)
            item = data["items"][0]
            self.assertEqual(item["anime_name"], "Jujutsu Kaisen")
            self.assertIn("/r/dp_GOJO123456", item["merch_url"])
            labels = {s["label"] for s in item["sources"]}
            self.assertEqual(labels, {"Wallpaper", "High-Res Mirror", "Product Page"})
            self.assertNotIn("api.telegram.org", str(data))

    def test_r_ping_returns_204(self):
        in_item = {
            "target_url": "https://www.amazon.in/dp/B09TEST123?tag=animeasthet06-21",
            "anime_name": "Naruto",
            "title": "Naruto Action Figure",
            "image_url": "",
        }
        with patch("database.get_tracked_link_data", return_value=in_item), \
             patch("database.record_link_click"), \
             patch("database.count_clicks_today", return_value=1), \
             patch("link_healer.resolve_or_heal_link", return_value=in_item["target_url"]), \
             patch.object(config, "BRIDGE_MODE_ENABLED", True), \
             patch.object(config, "CLICK_NOTIFICATION", False):
            resp = self.client.get("/r/dp_B09TEST123?m=amazon_in&ping=1", headers={"CF-IPCountry": "IN"})
            self.assertEqual(resp.status_code, 204)
            self.assertEqual(resp.get_data(), b"")

    def test_api_public_gallery_excludes_amazon_product_shots(self):
        def _fake_exec(sql):
            res = MagicMock()
            if "FROM imagekit_posts" in sql:
                res.fetchall.return_value = [
                    ("Clean Wallpaper", "Jujutsu Kaisen", "https://ik.imagekit.io/demo/wall.jpg", "https://ik.imagekit.io/demo/wall.jpg", "2026-12-30T10:00:00Z"),
                ]
            elif "FROM tracked_links" in sql:
                res.fetchall.return_value = [
                    ("Amazon Hoodie Shot", "Demon Slayer", "https://m.media-amazon.com/images/I/41c0tJyHX3L.jpg", "dp_B0G3PDDZ7P", "2026-12-30T09:00:00Z"),
                ]
            else:
                res.fetchall.return_value = []
            return res

        mock_conn = MagicMock()
        mock_conn.__enter__.return_value.execute.side_effect = _fake_exec
        with patch("database._get_conn", return_value=mock_conn):
            resp = self.client.get("/api/public_gallery?limit=10&offset=0")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertTrue(data["ok"])
            self.assertEqual(data["total"], 1)
            self.assertNotIn("m.media-amazon.com", str(data))

    def test_bridge_page_amazon_in_dp_shows_india_cta_for_non_in_geo(self):
        in_item = {
            "target_url": "https://www.amazon.in/dp/B0G3PDDZ7P?tag=animeasthet06-21&linkCode=ogi&th=1&psc=1",
            "anime_name": "Demon Slayer",
            "title": "Free Authority Official Demon Slayer Tanjiro Printed Charcoal Hoodie",
            "image_url": "https://m.media-amazon.com/images/I/41c0tJyHX3L._SY445_SX342_QL70_ML2_.jpg",
        }
        mock_conn = MagicMock()
        mock_conn.__enter__.return_value.execute.return_value.fetchone.return_value = (1250.0, 2499.0, 50.0, "INR")
        with patch("database.get_tracked_link_data", return_value=in_item), \
             patch("database._get_conn", return_value=mock_conn), \
             patch("link_healer.resolve_or_heal_link", return_value=in_item["target_url"]), \
             patch("pinterest_analytics.record_bridge_visit"), \
             patch("viral_radar.trigger_debounced_radar_check"), \
             patch.object(config, "BRIDGE_MODE_ENABLED", True):
            resp = self.client.get("/p/dp_B0G3PDDZ7P", headers={"CF-IPCountry": "US"})
            body = resp.get_data(as_text=True)
            self.assertEqual(resp.status_code, 200)
            self.assertIn("Buy on Amazon India (₹)", body)

    def test_r_ping_src_cf_returns_204(self):
        in_item = {
            "target_url": "https://www.amazon.in/dp/B09TEST123?tag=animeasthet06-21",
            "anime_name": "Naruto",
            "title": "Naruto Action Figure",
            "image_url": "",
        }
        with patch("database.get_tracked_link_data", return_value=in_item), \
             patch("database.record_link_click"), \
             patch("database.count_clicks_today", return_value=1), \
             patch("link_healer.resolve_or_heal_link", return_value=in_item["target_url"]), \
             patch.object(config, "BRIDGE_MODE_ENABLED", True), \
             patch.object(config, "CLICK_NOTIFICATION", False):
            resp = self.client.get("/r/dp_B09TEST123?m=amazon_in&ping=1&src=cf", headers={"CF-IPCountry": "IN"})
            self.assertEqual(resp.status_code, 204)
            self.assertEqual(resp.get_data(), b"")

    def test_api_platform_status_returns_200_without_secrets(self):
        def _fake_exec(sql):
            res = MagicMock()
            if "FROM tracked_links" in sql:
                res.fetchall.return_value = [("dp_B0G3PDDZ7P",), ("dp_B0C3H8LDQR",)]
            elif "FROM deal_candidates" in sql:
                res.fetchone.return_value = (3,)
            elif "FROM link_clicks" in sql:
                res.fetchone.return_value = ("2026-12-30 12:00:00",)
            else:
                res.fetchone.return_value = (0,)
                res.fetchall.return_value = []
            return res

        mock_conn = MagicMock()
        mock_conn.__enter__.return_value.execute.side_effect = _fake_exec
        with patch("database._get_conn", return_value=mock_conn), \
             patch("database.get_clicks_24h_by_source", return_value={"cf": 4, "pin": 2, "tg": 1, "web": 0}), \
             patch("database.get_site_monitoring_stats", return_value={}):
            resp = self.client.get("/api/platform_status")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertTrue(data["ok"])
            self.assertEqual(data["deals_total"], 2)
            self.assertEqual(data["deal_codes"], ["dp_B0G3PDDZ7P", "dp_B0C3H8LDQR"])
            self.assertEqual(data["pending_candidates"], 3)
            self.assertIn("clicks_24h_by_source", data)
            raw = str(data).lower()
            self.assertNotIn("token", raw)
            self.assertNotIn("secret", raw)
            self.assertNotIn("api_key", raw)

    def test_api_candidates_rejects_over_budget_and_excluded_codes(self):
        with patch.object(routes_hub.hub_bp, "_check_sync_auth", return_value=(True, None)), \
             patch("database.get_tracked_link_data", return_value=None):
            r_over = self.client.post(
                "/api/candidates",
                json={
                    "code": "dp_B0OVERBUDG",
                    "target_url": "https://www.amazon.in/dp/B0OVERBUDG?tag=animeasthet06-21",
                    "title": "Expensive Figure",
                    "last_price": 3499,
                    "price_currency": "INR",
                },
            )
            self.assertEqual(r_over.status_code, 400)

            r_excl = self.client.post(
                "/api/candidates",
                json={
                    "code": "dp_B0FPJ1YNDR",
                    "target_url": "https://www.amazon.in/dp/B0FPJ1YNDR?tag=animeasthet06-21",
                    "title": "Excluded Kimono",
                    "last_price": 999,
                    "price_currency": "INR",
                },
            )
            self.assertEqual(r_excl.status_code, 400)


class TestPass22HardeningFixes(unittest.TestCase):
    def setUp(self):
        self.client = keep_alive.app.test_client()
        routes_hub._SITE_EVENT_RATE.clear()
        self.addCleanup(routes_hub._SITE_EVENT_RATE.clear)

    def test_r_ping_short_circuits_before_resolve_or_heal(self):
        in_item = {
            "target_url": "https://www.amazon.in/dp/B09TEST123?tag=animeasthet06-21",
            "anime_name": "Naruto",
            "title": "Naruto Action Figure",
            "image_url": "",
        }
        with patch("database.get_tracked_link_data", return_value=in_item), \
             patch("database.record_link_click"), \
             patch("database.count_clicks_today", return_value=1), \
             patch("link_healer.resolve_or_heal_link") as mock_heal, \
             patch.object(config, "BRIDGE_MODE_ENABLED", True), \
             patch.object(config, "CLICK_NOTIFICATION", False):
            resp = self.client.get(
                "/r/dp_B09TEST123?m=amazon_in&ping=1&src=cf",
                headers={"CF-IPCountry": "IN"},
            )
            self.assertEqual(resp.status_code, 204)
            self.assertEqual(resp.get_data(), b"")
            mock_heal.assert_not_called()

    def test_api_site_event_rate_limits_blank_visitor_key(self):
        with patch("database.record_site_event") as mock_rec:
            for _ in range(65):
                resp = self.client.post(
                    "/api/site_event",
                    json={"event_type": "pageview", "path": "/", "visitor_key": "   "},
                )
                self.assertEqual(resp.status_code, 204)
            self.assertIn("anon", routes_hub._SITE_EVENT_RATE)
            self.assertEqual(mock_rec.call_count, 60)

    def test_oos_report_skipped_when_bot_or_flood(self):
        in_item = {
            "target_url": "https://www.amazon.in/dp/B09TEST123?tag=animeasthet06-21",
            "anime_name": "Naruto",
            "title": "Naruto Action Figure",
            "image_url": "",
        }
        with patch("database.get_tracked_link_data", return_value=in_item), \
             patch("link_healer.resolve_or_heal_link", return_value=in_item["target_url"]), \
             patch("database.record_link_click"), \
             patch("database.count_clicks_today", return_value=1), \
             patch("database.record_site_event") as mock_ev, \
             patch("pinterest_analytics.is_bot_user_agent", return_value=True), \
             patch.object(keep_alive, "_is_ip_rate_limited", return_value=False), \
             patch.object(config, "BRIDGE_MODE_ENABLED", False), \
             patch.object(config, "CLICK_NOTIFICATION", False):
            resp = self.client.get("/r/dp_B09TEST123?oos=1", headers={"CF-IPCountry": "IN"})
            self.assertEqual(resp.status_code, 302)
            mock_ev.assert_not_called()

        with patch("database.get_tracked_link_data", return_value=in_item), \
             patch("link_healer.resolve_or_heal_link", return_value=in_item["target_url"]), \
             patch("database.record_link_click"), \
             patch("database.count_clicks_today", return_value=1), \
             patch("database.record_site_event") as mock_ev, \
             patch("pinterest_analytics.is_bot_user_agent", return_value=False), \
             patch.object(keep_alive, "_is_ip_rate_limited", return_value=True), \
             patch.object(config, "BRIDGE_MODE_ENABLED", False), \
             patch.object(config, "CLICK_NOTIFICATION", False):
            resp = self.client.get("/r/dp_B09TEST123?oos=1", headers={"CF-IPCountry": "IN"})
            self.assertEqual(resp.status_code, 302)
            mock_ev.assert_not_called()

        with patch("database.get_tracked_link_data", return_value=in_item), \
             patch("link_healer.resolve_or_heal_link", return_value=in_item["target_url"]), \
             patch("database.record_link_click"), \
             patch("database.count_clicks_today", return_value=1), \
             patch("database.record_site_event") as mock_ev, \
             patch("pinterest_analytics.is_bot_user_agent", return_value=False), \
             patch.object(keep_alive, "_is_ip_rate_limited", return_value=False), \
             patch.object(config, "BRIDGE_MODE_ENABLED", False), \
             patch.object(config, "CLICK_NOTIFICATION", False):
            resp = self.client.get("/r/dp_B09TEST123?oos=1", headers={"CF-IPCountry": "IN"})
            self.assertEqual(resp.status_code, 302)
            mock_ev.assert_called_once()

    def test_api_public_gallery_bluesky_posts_queries_valid_columns(self):
        executed_sql = []

        def _fake_exec(sql):
            executed_sql.append(sql)
            res = MagicMock()
            if "FROM bluesky_posts" in sql:
                res.fetchall.return_value = [
                    (
                        "gojo_4k_wallpaper.png",
                        "",
                        "https://cdn.bsky.app/img/feed_fullsize/gojo.jpg",
                        "at://did:plc:abc123/app.bsky.feed.post/xyz789",
                        "2026-12-30T10:00:00Z",
                    ),
                ]
            else:
                res.fetchall.return_value = []
            return res

        mock_conn = MagicMock()
        mock_conn.__enter__.return_value.execute.side_effect = _fake_exec
        with patch("database._get_conn", return_value=mock_conn):
            resp = self.client.get("/api/public_gallery?limit=10&offset=0")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertTrue(data["ok"])

        bsky_sqls = [s for s in executed_sql if "FROM bluesky_posts" in s]
        self.assertEqual(len(bsky_sqls), 1)
        bsky_sql = bsky_sqls[0]
        for col in ("filename", "image_url", "post_uri", "posted_at"):
            self.assertIn(col, bsky_sql)
        self.assertNotIn("SELECT title,", bsky_sql)
        self.assertNotIn("post_url", bsky_sql)
        self.assertEqual(data["total"], 1)
        bsky_item = data["items"][0]
        self.assertEqual(bsky_item["title"], "gojo 4k wallpaper")
        self.assertEqual(
            bsky_item["sources"],
            [{"label": "Original Art", "url": "https://bsky.app/profile/did:plc:abc123/post/xyz789"}],
        )


if __name__ == "__main__":
    unittest.main()
