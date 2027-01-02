"""Unit tests for Pass 48 — Growth Assets, US Geo Seeder, and Stitch Obsidian Motion CSS."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import seed_us_geo_kv


class TestPass48GrowthAndStitch(unittest.TestCase):
    def test_weekly_top_5_pin_png_exists_and_is_1000x1500(self) -> None:
        pin = ROOT / "site" / "og" / "weekly-top-5-pin.png"
        self.assertTrue(pin.exists(), "site/og/weekly-top-5-pin.png must exist (fixes live 404)")
        self.assertGreater(pin.stat().st_size, 2000)
        try:
            from PIL import Image

            with Image.open(pin) as im:
                self.assertEqual(im.size, (1000, 1500))
        except ImportError:
            self.assertEqual(pin.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_seed_us_geo_kv_skips_placeholders_strictly(self) -> None:
        tmpl = ROOT / "docs" / "top10_us_asins.template.json"
        self.assertTrue(tmpl.exists())
        rows = seed_us_geo_kv.load_valid_overrides(tmpl)
        self.assertEqual(rows, [], "Template placeholders must never be pushed to KV")

    def test_pinterest_rss_doc_points_to_live_feed(self) -> None:
        doc = (ROOT / "docs" / "pinterest_rss_setup.md").read_text(encoding="utf-8")
        self.assertIn("https://pinterest-automation-bot.onrender.com/feed.xml", doc)

    def test_styles_css_contains_pass48_obsidian_motion_classes(self) -> None:
        css = (ROOT / "site" / "styles.css").read_text(encoding="utf-8")
        for cls in (".pin-it-btn", ".series-accent-jjk", ".skeleton-shimmer", ".trust-footer-strip", ".deal-card-lift"):
            self.assertIn(cls, css)


if __name__ == "__main__":
    unittest.main()
