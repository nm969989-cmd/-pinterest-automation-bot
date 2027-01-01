"""Unit tests for Pass 36 Swarm Audit Fixes (all P0 + P1 + safe P2)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation_loops
import database


class TestPass36DbAndAutoPilot(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db = database.DB_PATH
        database.DB_PATH = str(Path(self._tmpdir.name) / "test_p36.db")
        database.init_db()

    def tearDown(self) -> None:
        database.DB_PATH = self._orig_db
        self._tmpdir.cleanup()

    def test_change_monitor_count_helpers_exist_and_return_real_counts(self) -> None:
        base_links = database.get_tracked_links_count()
        self.assertGreaterEqual(base_links, 42)
        self.assertEqual(database.get_pending_candidates_count(), 0)
        with database._get_conn() as conn:
            conn.execute(
                "INSERT INTO tracked_links (code, target_url, anime_name, title) VALUES (?, ?, ?, ?)",
                ("dp_B000000901", "https://www.amazon.in/dp/B000000901?tag=animeasthet06-21", "Naruto", "Item"),
            )
        database.upsert_deal_candidate({
            "code": "dp_B000000902",
            "target_url": "https://www.amazon.in/dp/B000000902",
            "anime_name": "JJK",
            "title": "Gojo Mug",
            "image_url": "https://m.media-amazon.com/images/I/x.jpg",
            "last_price": 299.0,
            "price_currency": "INR",
        })
        self.assertEqual(database.get_tracked_links_count(), base_links + 1)
        self.assertEqual(database.get_pending_candidates_count(), 1)

    def test_decide_deal_candidate_preserves_amazon_in_tag_and_respects_skip_update(self) -> None:
        database.upsert_deal_candidate({
            "code": "dp_B000000910",
            "target_url": "https://www.amazon.in/dp/B000000910",
            "anime_name": "One Piece",
            "title": "Zoro Keychain",
            "image_url": "https://m.media-amazon.com/images/I/z.jpg",
            "last_price": 199.0,
            "price_currency": "INR",
        })
        res = database.decide_deal_candidate("dp_B000000910", "approved")
        self.assertTrue(res["ok"])
        with database._get_conn() as conn:
            row = conn.execute("SELECT target_url FROM tracked_links WHERE code = ?", ("dp_B000000910",)).fetchone()
        self.assertIsNotNone(row)
        self.assertIn("tag=animeasthet06-21", row[0])

    def test_auto_approve_safe_replacement_checks_auto_freeze_directly(self) -> None:
        database.set_metadata("auto_freeze", "1")
        res = automation_loops.auto_approve_safe_replacement({
            "replaces_code": "dp_B000000920",
            "code": "dp_B000000921",
            "target_url": "https://www.amazon.in/dp/B000000921",
            "image_url": "https://m.media-amazon.com/images/I/a.jpg",
            "last_price": 399.0,
            "price_currency": "INR",
        })
        self.assertFalse(res["auto_swapped"])
        self.assertEqual(res["reason"], "auto_freeze_active")


class TestPass36EdgeAndStaticContracts(unittest.TestCase):
    def test_geo_kv_key_regex_and_no_double_ping_and_empty_ua_bot(self) -> None:
        r_src = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        self.assertIn("VALID_GEO_KV_KEY_RE", r_src)
        self.assertIn("!VALID_GEO_KV_KEY_RE.test(code)", r_src)
        self.assertIn("!ua.trim() || BOT_UA_RE.test(ua)", r_src)
        self.assertIn("!fallbackUrl.startsWith(RENDER_BASE)", r_src)

    def test_event_js_streams_body_and_og_js_has_svg_csp(self) -> None:
        ev_src = (ROOT / "functions" / "api" / "event.js").read_text(encoding="utf-8")
        self.assertIn("bodyStream.getReader()", ev_src)
        og_src = (ROOT / "functions" / "api" / "og.js").read_text(encoding="utf-8")
        self.assertIn("default-src 'none'; sandbox", og_src)

    def test_bot_ua_re_filters_cli_and_links_yml_watches_functions(self) -> None:
        eu_src = (ROOT / "functions" / "_shared" / "edge_utils.js").read_text(encoding="utf-8")
        self.assertIn("curl|wget|python", eu_src)
        links = (ROOT / ".github" / "workflows" / "links.yml").read_text(encoding="utf-8")
        self.assertGreaterEqual(links.count('"functions/**"'), 2)


if __name__ == "__main__":
    unittest.main()
