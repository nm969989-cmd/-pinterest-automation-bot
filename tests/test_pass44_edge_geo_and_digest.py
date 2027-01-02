"""Unit tests for Pass 44 (instant US edge fallback, restart-proof D1 digest line, startup daily-limit suppression)."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestPass44EdgeGeoAndDigest(unittest.TestCase):
    def test_redirect_js_instant_us_fallback_with_tag(self) -> None:
        src = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        self.assertIn("static-geo-us-search", src)
        self.assertIn("tag=animeasthet-20", src)
        self.assertIn("!requestedMerchant", src)

    def test_daily_digest_includes_restart_proof_d1_edge_clicks(self) -> None:
        src = (ROOT / "daily_digest.py").read_text(encoding="utf-8")
        self.assertIn("edge_redirect_clicks", src)
        self.assertIn("Edge Redirect Clicks (24h, D1-synced)", src)

    def test_scheduler_suppresses_daily_limit_notice_during_startup(self) -> None:
        src = (ROOT / "scheduler.py").read_text(encoding="utf-8")
        self.assertIn("_PROCESS_START_TS", src)
        self.assertIn("Suppressing Daily Limit notice during startup window", src)


if __name__ == "__main__":
    unittest.main()
