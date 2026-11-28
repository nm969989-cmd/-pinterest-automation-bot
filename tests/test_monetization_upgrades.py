import unittest
from unittest.mock import MagicMock, patch

import amazon_search
import config
import keep_alive


class TestHighTicketAmazonSearch(unittest.TestCase):
    def test_extract_price_usd(self):
        block = '<span class="a-price-whole">59</span><span class="a-price-fraction">99</span>'
        self.assertEqual(amazon_search._extract_price_usd(block), 59.99)
        self.assertEqual(amazon_search._extract_price_usd("no price"), 0.0)

    def test_prefers_high_ticket_over_cheap_sticker(self):
        html = """
        <div data-asin="B00CHEAP01">
          <span class="a-text-normal">Frieren Anime Sticker Pack Waterproof</span>
          <span class="a-price-whole">6</span><span class="a-price-fraction">99</span>
        </div>
        <div data-asin="B00HIGH001">
          <span class="a-text-normal">Frieren Collectible Scale Figure 1/7 Statue</span>
          <span class="a-price-whole">64</span><span class="a-price-fraction">50</span>
        </div>
        """
        mock_resp = MagicMock()
        mock_resp.text = html
        mock_resp.raise_for_status = MagicMock()

        with patch.object(amazon_search.pa_api, "is_available", return_value=False), \
             patch.object(config, "AMAZON_MIN_PRICE_USD", 25.0), \
             patch("amazon_search.requests.get", return_value=mock_resp):
            asin = amazon_search._fetch_first_asin("Frieren anime scale figure", anime_name="Frieren")
        self.assertEqual(asin, "B00HIGH001")

    def test_falls_back_when_all_items_below_min_price(self):
        html = """
        <div data-asin="B00LOW0001">
          <span class="a-text-normal">Frieren Anime Poster Wall Art</span>
          <span class="a-price-whole">14</span><span class="a-price-fraction">99</span>
        </div>
        """
        mock_resp = MagicMock()
        mock_resp.text = html
        mock_resp.raise_for_status = MagicMock()

        with patch.object(amazon_search.pa_api, "is_available", return_value=False), \
             patch.object(config, "AMAZON_MIN_PRICE_USD", 25.0), \
             patch("amazon_search.requests.get", return_value=mock_resp):
            asin = amazon_search._fetch_first_asin("Frieren anime poster", anime_name="Frieren")
        self.assertEqual(asin, "B00LOW0001")


class TestBridgeAndDownloadPages(unittest.TestCase):
    def setUp(self):
        self.client = keep_alive.app.test_client()
        self.sample_link = {
            "target_url": "https://www.amazon.com/dp/B0H8PTBTCJ?tag=animeasthet-20",
            "anime_name": "Frieren <script>alert(1)</script>",
            "title": "Frieren 4K Wallpaper",
            "image_url": "https://ik.imagekit.io/demo/frieren.png",
        }

    def test_r_renders_bridge_page_when_bridge_mode_enabled(self):
        with patch("database.get_tracked_link_data", return_value=self.sample_link), \
             patch("link_healer.resolve_or_heal_link", return_value=self.sample_link["target_url"]), \
             patch("pinterest_analytics.record_bridge_visit"), \
             patch("viral_radar.trigger_debounced_radar_check"), \
             patch.object(config, "BRIDGE_MODE_ENABLED", True), \
             patch.object(config, "BRIDGE_AD_HTML", "<div id='test-ad'>Ad</div>"):
            resp = self.client.get("/r/abc123")
            body = resp.get_data(as_text=True)
            self.assertEqual(resp.status_code, 200)
            self.assertIn("/dl/abc123", body)
            self.assertIn("<div id='test-ad'>Ad</div>", body)
            self.assertNotIn("<script>alert(1)</script>", body)

    def test_r_redirects_when_explicit_merchant_or_direct(self):
        with patch("database.get_tracked_link_data", return_value=self.sample_link), \
             patch("database.record_link_click"), \
             patch("database.count_clicks_today", return_value=1), \
             patch("link_healer.resolve_or_heal_link", return_value=self.sample_link["target_url"]), \
             patch.object(config, "BRIDGE_MODE_ENABLED", True), \
             patch.object(config, "CLICK_NOTIFICATION", False):
            resp = self.client.get("/r/abc123?m=amazon_us")
            self.assertEqual(resp.status_code, 302)
            self.assertIn("amazon.com", resp.location)

    def test_dl_page_renders_countdown_and_ad(self):
        with patch("database.get_tracked_link_data", return_value=self.sample_link), \
             patch.object(config, "BRIDGE_DOWNLOAD_WAIT_SEC", 3), \
             patch.object(config, "BRIDGE_AD_HTML", "<div id='dl-ad'>Ad</div>"):
            resp = self.client.get("/dl/abc123")
            body = resp.get_data(as_text=True)
            self.assertEqual(resp.status_code, 200)
            self.assertIn("Unlocking 4K Download in 3s", body)
            self.assertIn("<div id='dl-ad'>Ad</div>", body)
            self.assertIn("https://ik.imagekit.io/demo/frieren.png", body)


if __name__ == "__main__":
    unittest.main()
