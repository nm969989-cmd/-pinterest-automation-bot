"""Unit tests for Pinterest RSS + domain verify, IFTTT hooks A/B, and dead-letter rescuer."""

import unittest
from unittest.mock import patch

import dead_letter_rescuer
import ifttt_hooks
import runtime_config
from keep_alive import app


class TestGrowthSuite(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_rss_feed_contains_media_namespace_and_tags(self):
        sample_rows = [
            ("pin01", "Jujutsu Kaisen", "Gojo 4K", "https://example.com/gojo.jpg", "2026-12-26T01:00:00Z"),
        ]
        with patch("database._get_conn") as mock_conn:
            mock_conn.return_value.__enter__.return_value.execute.return_value.fetchall.return_value = sample_rows
            resp = self.client.get("/feed.xml")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_data(as_text=True)
            self.assertIn('xmlns:media="http://search.yahoo.com/mrss/"', body)
            self.assertIn("<media:content", body)
            self.assertIn("<enclosure", body)
            self.assertIn("/p/pin01", body)

    def test_domain_verify_meta_and_html_file(self):
        with patch.object(runtime_config, "get_effective_domain_verify", return_value="abc123verify"):
            r_home = self.client.get("/", headers={"Accept": "text/html"})
            self.assertEqual(r_home.status_code, 200)
            self.assertIn('name=\'p:domain_verify\' content=\'abc123verify\'', r_home.get_data(as_text=True))

            r_file = self.client.get("/pinterest-abc123verify.html")
            self.assertEqual(r_file.status_code, 200)
            self.assertIn("abc123verify", r_file.get_data(as_text=True))

            r_wrong = self.client.get("/pinterest-wrong.html")
            self.assertEqual(r_wrong.status_code, 404)

            r_wrong_long = self.client.get("/pinterest-wrongtok123.html")
            self.assertEqual(r_wrong_long.status_code, 404)

    def test_ifttt_hook_formatting_respects_500_char_limit(self):
        text, variant = ifttt_hooks.format_ifttt_description(
            title="Levi Ackerman " * 10,
            description="Epic anime artwork " * 40,
            anime_name="Attack On Titan",
            variant="wallpaper_merch",
            record_impression=False,
        )
        self.assertEqual(variant, "wallpaper_merch")
        self.assertLessEqual(len(text), 500)
        self.assertIn("#AnimeWallpaper", text)

    def test_dead_letter_recoverable_reason_classification(self):
        self.assertTrue(dead_letter_rescuer.is_recoverable_reason("IFTTT daily cap reached"))
        self.assertTrue(dead_letter_rescuer.is_recoverable_reason("HTTP 429 rate limit"))
        self.assertTrue(dead_letter_rescuer.is_recoverable_reason("Connection timed out"))
        self.assertFalse(dead_letter_rescuer.is_recoverable_reason("HTTP 404 Not Found"))
        self.assertFalse(dead_letter_rescuer.is_recoverable_reason("file missing on disk"))


if __name__ == "__main__":
    unittest.main()
