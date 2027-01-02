"""Unit tests for Pass 43 (live /api/public-stats pill + 1000x1500 pin card in og-refresh.yml)."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestPass43StatsPillAndPinWf(unittest.TestCase):
    def test_index_and_app_js_wire_live_public_stats_pill(self) -> None:
        html = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="livePublicStatsPill"', html)
        js = (ROOT / "site" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function initPublicStatsPill()", js)
        self.assertIn("fetch('/api/public-stats'", js)
        self.assertIn("Number.isFinite(total) || total <= 0", js)
        self.assertIn("initPublicStatsPill();", js)

    def test_og_refresh_generates_and_verifies_pin_and_og_pngs(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "og-refresh.yml").read_text(encoding="utf-8")
        self.assertIn("weekly-top-5-pin.png", wf)
        self.assertIn("generate_pin_card_png", wf)
        self.assertIn("getextrema()", wf)
        self.assertIn("(1000, 1500)", wf)
        self.assertIn("(1200, 630)", wf)


if __name__ == "__main__":
    unittest.main()
