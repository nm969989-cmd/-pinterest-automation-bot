"""Unit tests for Pass 41 (Compliance gate, edge /api/public-stats, high-OOS auto-seed, 1000x1500 Pin card)."""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation_loops
import database
from scripts import compliance_gate, generate_pin_card


class TestPass41Bundle(unittest.TestCase):
    def test_compliance_gate_passes_all_site_html_pages(self) -> None:
        ok, errs, count = compliance_gate.run_compliance_gate(ROOT / "site")
        self.assertGreaterEqual(count, 30)
        self.assertTrue(ok, f"Compliance gate failed: {errs}")

    def test_public_stats_edge_function_invariants(self) -> None:
        p = ROOT / "functions" / "api" / "public-stats.js"
        self.assertTrue(p.exists(), "Missing functions/api/public-stats.js")
        src = p.read_text(encoding="utf-8")
        self.assertIn("caches.default", src)
        self.assertIn("X-Pages-Cache", src)
        self.assertIn("pending_oos_24h", src)
        self.assertNotIn("Set-Cookie", src)

    def test_generate_pin_card_produces_1000x1500_png(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "pin.png"
            generate_pin_card.generate_pin_card_png(out, "Gojo Satoru Oversized Hoodie", series="Jujutsu Kaisen")
            data = out.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            w, h = struct.unpack(">II", data[16:24])
            self.assertEqual((w, h), (1000, 1500))

    def test_auto_seed_enrich_queue_prioritizes_high_oos_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            orig_db = database.DB_PATH
            database.DB_PATH = str(Path(tmp) / "test_p41.db")
            try:
                database.init_db()
                fake_mon = {"top_oos_codes": [["dp_B0G28DNL1P", 5], ["dp_B000000002", 1]]}
                with mock.patch.object(database, "get_site_monitoring_stats", return_value=fake_mon):
                    res = automation_loops.auto_seed_enrich_queue(limit=5)
                self.assertTrue(res["ok"])
                self.assertIn("dp_B0G28DNL1P", res["codes"])
                self.assertNotIn("dp_B000000002", res["codes"])
            finally:
                database.DB_PATH = orig_db


if __name__ == "__main__":
    unittest.main()
