"""Unit tests for Pass 51 — Figma Community (2Llk19nGKiDsqDbyWqDxky) Editorial Glass System."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestPass51FigmaCommunitySystem(unittest.TestCase):
    def test_styles_css_defines_editorial_glass_and_corner_brackets(self) -> None:
        css = (ROOT / "site" / "styles.css").read_text(encoding="utf-8")
        for token in (
            ".editorial-heading",
            ".glass-spotlight",
            ".glass-spotlight.is-reversed",
            ".glass-spotlight-media",
            ".glass-outline-btn",
            ".glass-icon-square",
            ".glass-dots",
            "backdrop-filter: blur(18px);",
        ):
            self.assertIn(token, css)

    def test_app_js_wires_editorial_brackets(self) -> None:
        js = (ROOT / "site" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function initPass51EditorialBrackets()", js)
        self.assertIn("editorial-heading", js)

    def test_no_fake_reviews_or_plant_copy_imported(self) -> None:
        html = (ROOT / "site" / "index.html").read_text(encoding="utf-8").lower()
        for bad in ("calathea", "breath natureal", "planto", "max n raval", "customer review"):
            self.assertNotIn(bad, html)


if __name__ == "__main__":
    unittest.main()
