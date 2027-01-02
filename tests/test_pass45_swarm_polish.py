"""Unit tests for Pass 45 Swarm Audit Polish (HEAD 46d9d17)."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestPass45SwarmPolish(unittest.TestCase):
    def test_stat_pill_hidden_css_rule_present(self) -> None:
        css = (ROOT / "site" / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".stat-pill[hidden] { display: none; }", css)

    def test_redirect_js_gates_static_geo_us_strictly(self) -> None:
        src = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        self.assertIn('geoRegion === "us" && Boolean(country)', src)

    def test_live_flags_and_public_stats_edge_hardening(self) -> None:
        lf = (ROOT / "functions" / "api" / "live_flags.js").read_text(encoding="utf-8")
        self.assertIn("parsed.ok !== false", lf)
        self.assertIn("} finally {", lf)
        ps = (ROOT / "functions" / "api" / "public-stats.js").read_text(encoding="utf-8")
        self.assertIn("Number.isFinite(rawDeals)", ps)
        self.assertIn("Number.isFinite(rawOos)", ps)

    def test_scheduler_sets_daily_limit_metadata_after_startup_guard(self) -> None:
        src = (ROOT / "scheduler.py").read_text(encoding="utf-8")
        idx_guard = src.find("if (time.time() - _PROCESS_START_TS) < 600:")
        idx_set = src.find('_set_dl_meta("last_daily_limit_notice_ist_date", today_ist)')
        self.assertGreater(idx_guard, 0)
        self.assertGreater(idx_set, idx_guard)


if __name__ == "__main__":
    unittest.main()
