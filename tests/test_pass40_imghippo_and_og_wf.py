"""Unit tests for Pass 40 (Imghippo failure reason in crosspost + weekly OG PNG refresh workflow)."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestPass40ImghippoAndOgRefresh(unittest.TestCase):
    def test_crosspost_dispatcher_logs_imghippo_last_error(self) -> None:
        src = (ROOT / "crosspost_dispatcher.py").read_text(encoding="utf-8")
        self.assertIn("get_last_imghippo_error", src)
        self.assertIn("[Crosspost] Imghippo failed", src)

    def test_og_refresh_workflow_exists_and_is_safe(self) -> None:
        wf = ROOT / ".github" / "workflows" / "og-refresh.yml"
        self.assertTrue(wf.exists(), "Missing .github/workflows/og-refresh.yml")
        txt = wf.read_text(encoding="utf-8")
        self.assertIn("scripts/generate_og_png.py", txt)
        self.assertIn("site/og/weekly-top-5.png", txt)
        self.assertIn("contents: write", txt)
        self.assertIn("Pillow", txt)


if __name__ == "__main__":
    unittest.main()
