"""Unit tests for multi-board RSS feeds, dead-image pruner, and live monetization overrides."""

import unittest
from unittest.mock import patch

import image_pruner
import rss_feeds
import runtime_config
from keep_alive import app


class TestRSSSuite(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_genre_feed_filters_correctly_and_rejects_unknown(self):
        sample_rows = [
            ("c1", "Naruto", "Naruto 4K", "https://example.com/naruto.jpg", "2026-12-26T01:00:00Z"),
            ("c2", "Haikyuu", "Hinata Spike", "https://example.com/haikyuu.jpg", "2026-12-26T01:05:00Z"),
        ]
        with patch("database._get_conn") as mock_conn:
            mock_conn.return_value.__enter__.return_value.execute.return_value.fetchall.return_value = sample_rows
            r_shonen = self.client.get("/feed/shonen.xml")
            self.assertEqual(r_shonen.status_code, 200)
            body = r_shonen.get_data(as_text=True)
            self.assertIn("Naruto 4K", body)
            self.assertNotIn("Hinata Spike", body)

        r_bad = self.client.get("/feed/unknown_genre_xyz.xml")
        self.assertEqual(r_bad.status_code, 404)

    def test_prune_dead_images_only_prunes_404_and_410(self):
        def fake_status(url):
            if "dead404" in url:
                return 404
            if "gone410" in url:
                return 410
            if "temp500" in url:
                return 500
            if "timeout" in url:
                return 0
            return 200

        with patch("database._get_conn") as mock_conn, \
             patch.object(image_pruner, "check_image_url_status", side_effect=fake_status):
            cur = mock_conn.return_value.__enter__.return_value
            cur.execute.return_value.fetchall.side_effect = [
                [
                    ("a1", "https://example.com/ok.jpg"),
                    ("a2", "https://example.com/dead404.jpg"),
                    ("a3", "https://example.com/temp500.jpg"),
                ],
                [
                    (1, "https://example.com/gone410.jpg"),
                    (2, "https://example.com/timeout.jpg"),
                ],
            ]
            res = image_pruner.prune_dead_images(dry_run=True, limit=10)
            self.assertEqual(res["checked"], 5)
            self.assertEqual(res["pruned"], 2)
            self.assertEqual(res["kept"], 3)

    def test_runtime_monetization_overrides(self):
        with patch.object(runtime_config, "get_setting", return_value="https://invl.me/custom"):
            self.assertEqual(runtime_config.get_effective_aliexpress_url(), "https://invl.me/custom")
            self.assertEqual(runtime_config.get_effective_shopee_url("MY"), "https://invl.me/custom")

        store = {}
        with patch.object(runtime_config, "get_setting", side_effect=lambda k, d="": store.get(k, d)), \
             patch.object(runtime_config, "set_setting", side_effect=lambda k, v, sync=True: store.__setitem__(k, v)):
            runtime_config.set_cat_in_link("hoodies", "earnkaro", "https://fktr.in/hoodie")
            runtime_config.set_cat_in_link("wall-stickers", "grabcash", "https://grbcsh.in/sticker")
            self.assertEqual(runtime_config.get_cat_in_link("hoodies", "earnkaro"), "https://fktr.in/hoodie")
            self.assertEqual(runtime_config.get_cat_in_link("wall-stickers", "grabcash"), "https://grbcsh.in/sticker")
            self.assertEqual(runtime_config.get_cat_in_link("hoodies", "grabcash"), "")
            runtime_config.set_cat_in_link("hoodies", "clear", "")
            self.assertEqual(runtime_config.get_cat_in_link("hoodies", "earnkaro"), "")


if __name__ == "__main__":
    unittest.main()
