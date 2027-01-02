"""Unit tests for Pass 50 — Editorial Craft & Anti-AI-Slop Motion Standards."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestPass50EditorialCraft(unittest.TestCase):
    def test_styles_css_defines_editorial_easing_and_tactile_press(self) -> None:
        css = (ROOT / "site" / "styles.css").read_text(encoding="utf-8")
        self.assertIn("--ease-editorial: cubic-bezier(0.22, 1, 0.36, 1);", css)
        self.assertIn("--hairline-top: inset 0 1px 0 rgba(255, 255, 255, 0.07);", css)
        self.assertIn("transform: scale(0.985);", css)
        self.assertIn("font-variant-numeric: tabular-nums;", css)

    def test_design_craft_standards_doc_exists(self) -> None:
        doc = (ROOT / "docs" / "DESIGN_CRAFT_STANDARDS.md").read_text(encoding="utf-8")
        self.assertIn("7znkwxGHS7vjkpiZtnYtjE", doc)
        self.assertIn("prefers-reduced-motion: reduce", doc)
        self.assertIn("tabular-nums", doc)


if __name__ == "__main__":
    unittest.main()
