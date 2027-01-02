"""Unit tests for Pass 49 — Real Live Stitch Obsidian Motion UI & Interactive Pin It."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestPass49LiveStitchMotion(unittest.TestCase):
    def test_app_js_wires_real_motion_and_pin_it_button(self) -> None:
        js = (ROOT / "site" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function initPass49StitchMotion()", js)
        self.assertIn("deal-card-lift", js)
        self.assertIn("series-accent-jjk", js)
        self.assertIn("series-accent-ds", js)
        self.assertIn("series-accent-aot", js)
        self.assertIn("series-accent-op", js)
        self.assertIn("https://www.pinterest.com/pin/create/button/?url=", js)
        self.assertIn("noopener noreferrer nofollow", js)

    def test_index_html_has_trust_footer_strip_and_keeps_disclosure(self) -> None:
        html = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        self.assertIn('class="trust-footer-strip"', html)
        self.assertIn("As an Amazon Associate I earn from qualifying purchases.", html)


if __name__ == "__main__":
    unittest.main()
