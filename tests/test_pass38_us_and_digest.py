"""Unit tests for Pass 38: US Geo-KV sync scheduling, smart digest, series/category inference & bridge CTAs."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation_loops
import catalog_policy
import daily_digest
import database


class TestPass38SeriesCategoryAndDigest(unittest.TestCase):
    def test_infer_anime_series_matches_known_titles_and_abbrevs(self) -> None:
        self.assertEqual(catalog_policy.infer_anime_series("MIK Gojo Satoru Rotate Keychain"), "Jujutsu Kaisen")
        self.assertEqual(catalog_policy.infer_anime_series("JJK Vinyl Stickers Pack"), "Jujutsu Kaisen")
        self.assertEqual(catalog_policy.infer_anime_series("Luffy Zoro & Sanji Split Wall Art"), "One Piece")
        self.assertEqual(catalog_policy.infer_anime_series("PATPAT Akatsuki Itachi Cloak 4-Pc"), "Naruto")
        self.assertEqual(catalog_policy.infer_anime_series("Eren Yeager Freedom Hoodie AOT"), "Attack On Titan")
        self.assertEqual(catalog_policy.infer_anime_series("Generic Mug Item"), "")

    def test_infer_merch_category_expanded_keywords(self) -> None:
        self.assertEqual(catalog_policy.infer_merch_category("One Piece 3-Panel Split Wall Art"), "wall-paint")
        self.assertEqual(catalog_policy.infer_merch_category("Anime LED Night Light"), "desk-setup")
        self.assertEqual(catalog_policy.infer_merch_category("Gojo Rotate Key Chain"), "keychains")
        self.assertEqual(catalog_policy.infer_merch_category("Naruto Tapestry Banner"), "wall-paint")

    def test_daily_digest_smart_truncate_never_cuts_mid_word(self) -> None:
        s1 = "PRINTNET Pack of 12 Jujutsu Kaisen HD+ Unframed Wall Posters"
        out1 = daily_digest._smart_truncate(s1, 56)
        self.assertTrue(out1.endswith("…"))
        self.assertFalse(out1.endswith("Po…"))
        self.assertLessEqual(len(out1), 56)

        s2 = "Anime Battle Theme Large Gaming Mouse Pad Desk Mat (58.5x28 cm)"
        out2 = daily_digest._smart_truncate(s2, 56)
        self.assertFalse(out2.endswith("(58…"))
        self.assertFalse(out2.endswith(".…"))


class TestPass38AutoSeedPriorityAndWiring(unittest.TestCase):
    def test_auto_seed_enrich_queue_prioritizes_most_clicked_stubs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            orig_db = database.DB_PATH
            database.DB_PATH = str(Path(tmp) / "test_p38.db")
            try:
                database.init_db()
                with database._get_conn() as conn:
                    conn.execute(
                        "INSERT INTO tracked_links (code, target_url, anime_name, title, image_url, last_price) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        ("dp_B000000801", "https://www.amazon.in/dp/B000000801?tag=animeasthet06-21", "Anime", "Anime Product", "", None),
                    )
                    conn.execute(
                        "INSERT INTO tracked_links (code, target_url, anime_name, title, image_url, last_price) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        ("dp_B000000802", "https://www.amazon.in/dp/B000000802?tag=animeasthet06-21", "Anime", "Anime Product", "", None),
                    )
                    # Give older stub dp_B000000801 3 recent clicks
                    for _ in range(3):
                        conn.execute(
                            "INSERT INTO link_clicks (code, anime_name, title, click_source) "
                            "VALUES (?, ?, ?, 'cf')",
                            ("dp_B000000801", "Anime", "Anime Product"),
                        )
                res = automation_loops.auto_seed_enrich_queue(limit=1)
                self.assertTrue(res["ok"])
                self.assertEqual(res["codes"], ["dp_B000000801"])
            finally:
                database.DB_PATH = orig_db

    def test_scheduler_and_bridge_copy_wiring(self) -> None:
        sched = (ROOT / "scheduler.py").read_text(encoding="utf-8")
        self.assertIn('id="p38_geo_kv_sync"', sched)
        self.assertIn("sync_top_geo_kv_routes", sched)
        self.assertIn("hour_ist=4, minute_ist=30", sched)

        ka = (ROOT / "keep_alive.py").read_text(encoding="utf-8")
        self.assertIn("Shop on Amazon.com (US Shipping)", ka)
        self.assertIn("Check Price on Flipkart (via EarnKaro)", ka)


if __name__ == "__main__":
    unittest.main()
