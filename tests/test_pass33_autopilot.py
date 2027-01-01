"""Unit tests for Pass 33 Zero-Click Auto-Pilot (auto-seed enrich + auto-process candidates)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Ensure test imports never fail on missing optional deps
os.environ.setdefault("DATABASE_PATH", "")

import automation_loops
import database


class _TempDbMixin:
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db = database.DB_PATH
        database.DB_PATH = str(Path(self._tmpdir.name) / "test_p33.db")
        database.init_db()

    def tearDown(self) -> None:
        database.DB_PATH = self._orig_db
        self._tmpdir.cleanup()


class TestPass33AutoSeedEnrich(_TempDbMixin, unittest.TestCase):
    def test_seeds_unenriched_stubs_and_skips_enriched_and_pending(self) -> None:
        with database._get_conn() as conn:
            conn.execute(
                "INSERT INTO tracked_links (code, target_url, anime_name, title, image_url, last_price) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("dp_B000000101", "https://www.amazon.in/dp/B000000101?tag=animeasthet06-21", "Naruto", "Anime Product", "", None),
            )
            conn.execute(
                "INSERT INTO tracked_links (code, target_url, anime_name, title, image_url, last_price) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("dp_B000000102", "https://www.amazon.in/dp/B000000102?tag=animeasthet06-21", "JJK", "Gojo Hoodie XL", "https://m.media-amazon.com/images/I/test.jpg", 699.0),
            )
            conn.execute(
                "INSERT INTO tracked_links (code, target_url, anime_name, title, image_url, last_price) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("dp_B000000103", "https://www.amazon.in/dp/B000000103?tag=animeasthet06-21", "Bleach", "", "", None),
            )
        database.enqueue_pin_enrich("dp_B000000103", reason="pin_click")

        res = automation_loops.auto_seed_enrich_queue(limit=10)
        self.assertTrue(res["ok"])
        self.assertEqual(res["seeded"], 1)
        self.assertEqual(res["codes"], ["dp_B000000101"])

        pending = [r["code"] for r in database.list_pending_enrich_codes(limit=20)]
        self.assertIn("dp_B000000101", pending)
        self.assertIn("dp_B000000103", pending)
        self.assertNotIn("dp_B000000102", pending)


class TestPass33AutoProcessCandidates(_TempDbMixin, unittest.TestCase):
    def _insert_candidate(self, **overrides) -> None:
        base = {
            "code": "dp_B000000201",
            "target_url": "https://www.amazon.in/dp/B000000201",
            "anime_name": "One Piece",
            "title": "Luffy Straw Hat Keychain",
            "category": "keychains",
            "image_url": "https://m.media-amazon.com/images/I/luffy.jpg",
            "last_price": 249.0,
            "prev_price": 499.0,
            "drop_pct": 50.0,
            "price_currency": "INR",
            "source": "instabox",
            "replaces_code": "",
        }
        base.update(overrides)
        self.assertTrue(database.upsert_deal_candidate(base))

    def test_auto_approves_safe_new_and_skips_invalid(self) -> None:
        self._insert_candidate(code="dp_B000000201")
        self._insert_candidate(
            code="dp_B000000202",
            target_url="https://evil.example.com/dp/B000000202",
            image_url="https://evil.example.com/x.jpg",
        )
        kv_calls: list[tuple[str, str, str]] = []
        notes: list[str] = []

        res = automation_loops.auto_process_pending_candidates(
            limit=10,
            max_auto_per_day=3,
            push_kv_fn=lambda c, u, m: (kv_calls.append((c, u, m)) or {"ok": True}),
            notify_fn=notes.append,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["approved"], 1)
        self.assertEqual(res["auto_skipped"], 1)
        self.assertEqual(res["replaced"], 0)
        self.assertEqual(len(kv_calls), 1)
        self.assertEqual(kv_calls[0][0], "dp_B000000201")
        self.assertIn("tag=animeasthet06-21", kv_calls[0][1])
        self.assertEqual(len(notes), 1)
        self.assertIn("Auto-published: dp_B000000201", notes[0])
        self.assertIn("Auto-skipped: dp_B000000202", notes[0])

    def test_auto_replaces_oos_via_guardrails_and_respects_freeze(self) -> None:
        with database._get_conn() as conn:
            conn.execute(
                "INSERT INTO tracked_links (code, target_url, anime_name, title, image_url, last_price) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("dp_B000000300", "https://www.amazon.in/dp/B000000300?tag=animeasthet06-21", "Naruto", "Old Dead Tee", "", 399.0),
            )
        self._insert_candidate(
            code="dp_B000000301",
            target_url="https://www.amazon.in/dp/B000000301",
            replaces_code="dp_B000000300",
            last_price=499.0,
        )

        # Frozen => skipped cleanly
        database.set_metadata("auto_freeze", "1")
        frozen_res = automation_loops.auto_process_pending_candidates(limit=10)
        self.assertTrue(frozen_res["skipped"])
        self.assertEqual(frozen_res["reason"], "auto_freeze_active")

        # Unfrozen => auto-replaced + KV pushed + candidate marked approved
        database.set_metadata("auto_freeze", "0")
        kv_calls: list[tuple[str, str, str]] = []
        res = automation_loops.auto_process_pending_candidates(
            limit=10,
            push_kv_fn=lambda c, u, m: (kv_calls.append((c, u, m)) or {"ok": True}),
            notify_fn=lambda _m: None,
        )
        self.assertEqual(res["replaced"], 1)
        self.assertEqual(len(kv_calls), 1)
        self.assertEqual(kv_calls[0][0], "dp_B000000300")
        cand = database.get_deal_candidate("dp_B000000301")
        self.assertEqual(cand["status"], "approved")

    def test_enforces_daily_cap_and_defers_extra(self) -> None:
        for i in range(4):
            self._insert_candidate(
                code=f"dp_B00000040{i}",
                target_url=f"https://www.amazon.in/dp/B00000040{i}",
            )
        res = automation_loops.auto_process_pending_candidates(
            limit=10,
            max_auto_per_day=2,
            push_kv_fn=lambda _c, _u, _m: {"ok": True},
            notify_fn=lambda _m: None,
        )
        self.assertEqual(res["approved"], 2)
        self.assertEqual(res["deferred"], 2)


class TestPass33SchedulerWiring(unittest.TestCase):
    def test_scheduler_wires_autopilot_loop_and_2h_pin_enrich(self) -> None:
        src = (ROOT / "scheduler.py").read_text(encoding="utf-8")
        self.assertIn('id="p33_auto_candidates"', src)
        self.assertIn('id="pin_enrich", schedule_kind="interval_hours", interval_hours=2', src)
        self.assertIn("auto_seed_enrich_queue", src)
        self.assertIn("auto_process_pending_candidates", src)
        self.assertNotIn("Review in /hub → ✅ Review Deals.", src)


if __name__ == "__main__":
    unittest.main()
