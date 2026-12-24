"""Unit tests for runtime_config, IFTTT GET guard, /feed.xml, and live config overrides."""

import unittest
from unittest.mock import patch

import runtime_config
import pinterest_uploader
from keep_alive import app


class TestRuntimeConfigAndIFTTT(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_webhook_provider_detection(self):
        self.assertTrue(runtime_config.is_ifttt_webhook("https://maker.ifttt.com/trigger/pinterest_pin/with/key/abc"))
        self.assertEqual(runtime_config.get_webhook_provider_name("https://maker.ifttt.com/trigger/pinterest_pin/with/key/abc"), "IFTTT")
        self.assertEqual(runtime_config.get_webhook_provider_name("https://hook.eu1.make.com/xyz"), "Make.com")
        self.assertEqual(runtime_config.get_webhook_provider_name("https://hooks.zapier.com/hooks/catch/1/2/"), "Zapier")
        self.assertEqual(runtime_config.get_webhook_provider_name("https://example.com/hook"), "Custom Webhook")
        self.assertEqual(runtime_config.get_webhook_provider_name(""), "None")

    def test_ifttt_health_check_never_calls_get(self):
        with patch.object(
            runtime_config,
            "get_effective_webhook_url",
            return_value="https://maker.ifttt.com/trigger/pinterest_pin/with/key/testkey",
        ), patch("pinterest_uploader.requests.get") as mock_get:
            ok = pinterest_uploader.check_make_webhook_health()
            self.assertTrue(ok)
            mock_get.assert_not_called()

    def test_rss_feed_endpoint_returns_valid_xml(self):
        sample_rows = [
            ("abc123", "Naruto", "Naruto & Sasuke <4K>", "https://example.com/img.jpg", "2026-12-24T10:00:00Z"),
        ]
        with patch("database._get_conn") as mock_conn:
            mock_conn.return_value.__enter__.return_value.execute.return_value.fetchall.return_value = sample_rows
            resp = self.client.get("/feed.xml")
            self.assertEqual(resp.status_code, 200)
            self.assertIn("rss+xml", resp.headers.get("Content-Type", ""))
            body = resp.get_data(as_text=True)
            self.assertIn("<rss version=\"2.0\">", body)
            self.assertIn("Naruto &amp; Sasuke &lt;4K&gt;", body)
            self.assertIn("https://example.com/img.jpg", body)


if __name__ == "__main__":
    unittest.main()
