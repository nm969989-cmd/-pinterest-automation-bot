"""
tests/test_pass27_automation.py — Pass 27 4-Platform Automation Verification Suite
==================================================================================
Pure stdlib unittest suite (zero external pip dependencies). Verifies:
  1. Isolated database.py (temp SQLite, no live bot_state.db side effects):
     - enrich_queue: enqueue_pin_enrich hit increment, list_pending_enrich_codes
       priority ordering, mark_enrich_codes_done.
     - drop_broadcast_log: list_eligible_price_drops 72h dedup and
       count_drop_broadcasts_today_ist max 3/day cap.
     - swap_audit_log: record_swap_audit + revert_swap_audit restores old
       URL/title/price and marks reverted=1 (second revert fails cleanly).
     - import_d1_edge_events inserts valid rows and skips invalid event types.
  2. automation_loops.py:
     - drain_d1_events_to_sqlite() cleanly skips when CF_D1_DATABASE_ID unset.
     - auto_approve_safe_replacement() guardrails: accepts valid INR 49..2500
       amazon.in/dp/ + m.media-amazon.com item, rejects over-budget (> 2500),
       missing price, non-Amazon image, and excluded legacy code.
     - run_4platform_watchdog() returns structured Green/Amber/Red scorecard
       and stays silent when all Green (mocked HTTP probes).
  3. Static wiring assertions:
     - scheduler.py wires d1_drain, pin_enrich, watchdog, drop_bcast,
       demand_harvester, AUTO_4PLATFORM_ENABLED.
     - tg_hub_commands.py handles hub:pulse, hub:revert_swap:, and calls
       push_kv_route_override on hub:cand_ok:.
     - routes_hub.py exposes /api/enrich_queue & boolean setup_ready_flags
       (auto_4platform_enabled, auto_oos_swap_enabled, cf_d1_ready,
       telegram_channel_id_set).
     - instabox_worker/thumbnail_sweep.py fetches /api/enrich_queue;
       r2_wallpaper_sync.py supports --only-broken & blocks m.media-amazon.com;
       unified_pipeline.py logs r2_mirrored.
  4. .github/workflows/ci.yml includes automation_loops.py & test_pass27_automation,
     stays tab-free, and has zero secrets.* references.
"""

import ast
import datetime
import importlib
import os
import re
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def _load_database_module():
    """Load database.py without running import-time init_db()/heal_pending_queue()."""
    src = (ROOT / "database.py").read_text(encoding="utf-8")
    src = re.sub(r"\ninit_db\(\)\s*\nheal_pending_queue\(\)\s*$", "\n", src)
    mod = types.ModuleType("database_pass27_isolated")
    mod.__file__ = str(ROOT / "database.py")
    # Provide a minimal logger stub if running in a stripped environment
    if "logger" not in sys.modules:
        try:
            import logger  # noqa: F401
        except ImportError:
            stub_logger = types.ModuleType("logger")
            stub_logger.get_logger = lambda name: types.SimpleNamespace(
                info=lambda *a, **k: None,
                warning=lambda *a, **k: None,
                error=lambda *a, **k: None,
                debug=lambda *a, **k: None,
            )
            sys.modules["logger"] = stub_logger
    exec(compile(src, mod.__file__, "exec"), mod.__dict__)
    return mod


database = _load_database_module()


def _load_automation_loops(db_mod):
    """Import automation_loops.py wired to the isolated database module."""
    sys.modules["database"] = db_mod
    if "automation_loops" in sys.modules:
        del sys.modules["automation_loops"]
    return importlib.import_module("automation_loops")


class _TempDbMixin:
    def _init_temp_db(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db_path = database.DB_PATH
        self._db_path = Path(self._tmp.name) / "pass27_test.db"
        database.DB_PATH = str(self._db_path)
        database.init_db()

    def _cleanup_temp_db(self):
        database.DB_PATH = self._orig_db_path
        self._tmp.cleanup()


class TestPass27DatabaseQueues(unittest.TestCase, _TempDbMixin):
    def setUp(self):
        self._init_temp_db()

    def tearDown(self):
        self._cleanup_temp_db()

    def test_enrich_queue_priority_increment_and_mark_done(self):
        self.assertTrue(database.enqueue_pin_enrich("dp_B000000001", reason="pin_click"))
        self.assertTrue(database.enqueue_pin_enrich("dp_B000000002", reason="pin_click"))
        self.assertTrue(database.enqueue_pin_enrich("dp_B000000002", reason="ping"))
        self.assertTrue(database.enqueue_pin_enrich("dp_B000000002", reason="pin_click"))
        self.assertTrue(database.enqueue_pin_enrich("dp_B000000003", reason="pin_click"))

        rows = database.list_pending_enrich_codes(limit=10)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["code"], "dp_B000000002")
        self.assertEqual(rows[0]["hits"], 3)
        self.assertEqual({r["code"] for r in rows[1:]}, {"dp_B000000001", "dp_B000000003"})

        updated = database.mark_enrich_codes_done(["dp_B000000002"])
        self.assertEqual(updated, 1)

        remaining = database.list_pending_enrich_codes(limit=10)
        self.assertNotIn("dp_B000000002", [r["code"] for r in remaining])
        self.assertEqual(len(remaining), 2)

    def test_drop_broadcast_dedup_72h_and_daily_ist_cap(self):
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("DELETE FROM tracked_links")
        conn.executemany(
            """
            INSERT INTO tracked_links (code, target_url, anime_name, title, image_url, last_price, prev_price)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("dp_D000000001", "https://www.amazon.in/dp/B000000001?tag=animeasthet06-21", "Naruto", "Naruto Tee", "https://m.media-amazon.com/images/I/1.jpg", 399.0, 799.0),   # 50% drop
                ("dp_D000000002", "https://www.amazon.in/dp/B000000002?tag=animeasthet06-21", "One Piece", "Luffy Cap", "https://m.media-amazon.com/images/I/2.jpg", 450.0, 600.0), # 25% drop
                ("dp_D000000003", "https://www.amazon.in/dp/B000000003?tag=animeasthet06-21", "JJK", "Gojo Keychain", "https://m.media-amazon.com/images/I/3.jpg", 180.0, 200.0),    # 10% drop (ineligible)
                ("dp_D000000004", "https://www.amazon.in/dp/B000000004?tag=animeasthet06-21", "Bleach", "Ichigo Poster", "https://m.media-amazon.com/images/I/4.jpg", 200.0, 300.0), # 33% drop
                ("dp_D000000005", "https://www.amazon.in/dp/B000000005?tag=animeasthet06-21", "AOT", "Levi Mug", "https://m.media-amazon.com/images/I/5.jpg", 250.0, 400.0),         # 37.5% drop
            ],
        )
        conn.commit()
        conn.close()

        eligible = database.list_eligible_price_drops(min_drop_pct=20.0, dedup_hours=72, limit=10)
        eligible_codes = [r["code"] for r in eligible]
        self.assertEqual(eligible_codes[0], "dp_D000000001")
        self.assertNotIn("dp_D000000003", eligible_codes)
        self.assertEqual(len(eligible_codes), 4)

        self.assertEqual(database.count_drop_broadcasts_today_ist(), 0)
        self.assertTrue(database.mark_drop_broadcasted("dp_D000000001", 50.0, 399.0))
        self.assertEqual(database.count_drop_broadcasts_today_ist(), 1)

        # Dedup excludes dp_D000000001 within 72h
        after_first = database.list_eligible_price_drops(min_drop_pct=20.0, dedup_hours=72, limit=10)
        self.assertNotIn("dp_D000000001", [r["code"] for r in after_first])

        # Old broadcast (>72h ago) becomes eligible again
        old_ts = (
            datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
            - datetime.timedelta(hours=80)
        ).isoformat(sep=" ", timespec="seconds")
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("UPDATE drop_broadcast_log SET posted_at = ? WHERE code = ?", (old_ts, "dp_D000000001"))
        conn.commit()
        conn.close()
        re_eligible = database.list_eligible_price_drops(min_drop_pct=20.0, dedup_hours=72, limit=10)
        self.assertIn("dp_D000000001", [r["code"] for r in re_eligible])

        # Confirm today's IST cap counter reaches 3 properly
        database.mark_drop_broadcasted("dp_D000000002", 25.0, 450.0)
        database.mark_drop_broadcasted("dp_D000000004", 33.3, 200.0)
        database.mark_drop_broadcasted("dp_D000000005", 37.5, 250.0)
        self.assertEqual(database.count_drop_broadcasts_today_ist(), 3)

    def test_swap_audit_record_and_revert_twice(self):
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("DELETE FROM tracked_links")
        conn.execute(
            """
            INSERT INTO tracked_links (code, target_url, anime_name, title, image_url, last_price)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "dp_S000000001",
                "https://www.amazon.in/dp/B000000099?tag=animeasthet06-21",
                "Naruto",
                "New Replacement Title",
                "https://m.media-amazon.com/images/I/new.jpg",
                499.0,
            ),
        )
        conn.commit()
        conn.close()

        audit_id = database.record_swap_audit(
            replaces_code="dp_S000000001",
            new_code="dp_S000000001",
            old_url="https://www.amazon.in/dp/B000000011?tag=animeasthet06-21",
            old_title="Original Old Title",
            old_price=349.0,
            new_url="https://www.amazon.in/dp/B000000099?tag=animeasthet06-21",
            new_title="New Replacement Title",
            new_price=499.0,
            kv_pushed=1,
        )
        self.assertIsInstance(audit_id, int)
        self.assertGreater(audit_id, 0)

        res1 = database.revert_swap_audit(audit_id)
        self.assertTrue(res1.get("ok"), f"First revert should succeed: {res1}")
        self.assertEqual(res1.get("replaces_code"), "dp_S000000001")
        self.assertEqual(res1.get("restored_url"), "https://www.amazon.in/dp/B000000011?tag=animeasthet06-21")
        self.assertEqual(res1.get("restored_title"), "Original Old Title")

        conn = sqlite3.connect(str(self._db_path))
        row = conn.execute(
            "SELECT target_url, title, last_price FROM tracked_links WHERE code = ?",
            ("dp_S000000001",),
        ).fetchone()
        audit_row = conn.execute(
            "SELECT reverted FROM swap_audit_log WHERE id = ?",
            (audit_id,),
        ).fetchone()
        conn.close()
        self.assertEqual(row, ("https://www.amazon.in/dp/B000000011?tag=animeasthet06-21", "Original Old Title", 349.0))
        self.assertEqual(audit_row[0], 1)

        # Second revert must fail cleanly
        res2 = database.revert_swap_audit(audit_id)
        self.assertFalse(res2.get("ok"), f"Second revert should fail cleanly: {res2}")

    def test_import_d1_edge_events_filters_invalid_types(self):
        rows = [
            {
                "ts": "2026-12-31 04:00:00",
                "event_type": "pageview",
                "path": "/deals/keychains",
                "query": "",
                "code": "",
                "country": "IN",
                "visitor_key": "vk_1",
            },
            {
                "ts": "2026-12-31 04:01:00",
                "event_type": "zero_search",
                "path": "/",
                "query": "solo leveling hoodie",
                "code": "",
                "country": "IN",
                "visitor_key": "vk_2",
            },
            {
                "ts": "2026-12-31 04:02:00",
                "event_type": "INVALID_EVENT_BOGUS",
                "path": "/evil",
                "query": "",
                "code": "",
                "country": "IN",
                "visitor_key": "vk_3",
            },
            {
                "ts": "2026-12-31 04:03:00",
                "event_type": "",
                "path": "/",
                "query": "",
                "code": "",
                "country": "IN",
                "visitor_key": "vk_4",
            },
        ]
        inserted = database.import_d1_edge_events(rows)
        self.assertEqual(inserted, 2)

        conn = sqlite3.connect(str(self._db_path))
        saved = conn.execute("SELECT event_type, path, query FROM site_events ORDER BY id ASC").fetchall()
        conn.close()
        self.assertEqual(len(saved), 2)
        self.assertEqual(saved[0][0], "pageview")
        self.assertEqual(saved[1][0], "zero_search")

        # Re-importing the same batch is idempotent
        self.assertEqual(database.import_d1_edge_events(rows), 0)


class TestPass27AutomationLoops(unittest.TestCase, _TempDbMixin):
    def setUp(self):
        self._init_temp_db()
        self._prev_db_mod = sys.modules.get("database")
        self._prev_loops_mod = sys.modules.get("automation_loops")
        self.loops = _load_automation_loops(database)

    def tearDown(self):
        if self._prev_db_mod is None:
            sys.modules.pop("database", None)
        else:
            sys.modules["database"] = self._prev_db_mod
        if self._prev_loops_mod is None:
            sys.modules.pop("automation_loops", None)
        else:
            sys.modules["automation_loops"] = self._prev_loops_mod
        self._cleanup_temp_db()

    def test_drain_d1_skips_cleanly_when_unconfigured(self):
        with mock.patch.dict(os.environ, {"CF_D1_DATABASE_ID": "", "CF_ACCOUNT_ID": "", "CF_API_TOKEN": ""}, clear=False):
            if hasattr(self.loops, "config"):
                with mock.patch.object(self.loops.config, "CF_D1_DATABASE_ID", "", create=True), \
                     mock.patch.object(self.loops.config, "CF_ACCOUNT_ID", "", create=True), \
                     mock.patch.object(self.loops.config, "CF_API_TOKEN", "", create=True):
                    res = self.loops.drain_d1_events_to_sqlite()
            else:
                res = self.loops.drain_d1_events_to_sqlite()
        self.assertFalse(res.get("ok"))
        self.assertTrue(res.get("skipped"))
        self.assertEqual(res.get("reason"), "d1_not_configured")

    def test_auto_approve_safe_replacement_guardrails(self):
        from lowprice_catalog import EXCLUDED_LEGACY_CODES

        excluded_code = next(iter(EXCLUDED_LEGACY_CODES)) if EXCLUDED_LEGACY_CODES else "dp_B000000000"
        valid_code = "dp_B0G3PDDZ7P"

        conn = sqlite3.connect(str(self._db_path))
        conn.execute("DELETE FROM tracked_links WHERE code = ?", (valid_code,))
        conn.execute(
            """
            INSERT INTO tracked_links (code, target_url, anime_name, title, image_url, last_price)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                valid_code,
                "https://www.amazon.in/dp/B0OLD00001?tag=animeasthet06-21",
                "Naruto",
                "Old Keychain",
                "https://m.media-amazon.com/images/I/old.jpg",
                199.0,
            ),
        )
        conn.commit()
        conn.close()

        kv_calls = []

        def fake_kv(code, url, merchant):
            kv_calls.append((code, url, merchant))
            return {"ok": True}

        # Reject over-budget (> 2500)
        r_high = self.loops.auto_approve_safe_replacement(
            {
                "replaces_code": valid_code,
                "target_url": "https://www.amazon.in/dp/B0NEW00001",
                "image_url": "https://m.media-amazon.com/images/I/ok.jpg",
                "title": "Expensive Figure",
                "last_price": 2999.0,
                "price_currency": "INR",
            },
            push_kv_fn=fake_kv,
        )
        self.assertFalse(r_high.get("ok"))
        self.assertFalse(r_high.get("auto_swapped"))

        # Reject missing price
        r_noprice = self.loops.auto_approve_safe_replacement(
            {
                "replaces_code": valid_code,
                "target_url": "https://www.amazon.in/dp/B0NEW00002",
                "image_url": "https://m.media-amazon.com/images/I/ok.jpg",
                "title": "No Price Item",
                "last_price": None,
                "price_currency": "INR",
            },
            push_kv_fn=fake_kv,
        )
        self.assertFalse(r_noprice.get("ok"))
        self.assertFalse(r_noprice.get("auto_swapped"))

        # Reject non-Amazon image
        r_badimg = self.loops.auto_approve_safe_replacement(
            {
                "replaces_code": valid_code,
                "target_url": "https://www.amazon.in/dp/B0NEW00003",
                "image_url": "https://evil.example.com/pic.jpg",
                "title": "Bad Image Item",
                "last_price": 499.0,
                "price_currency": "INR",
            },
            push_kv_fn=fake_kv,
        )
        self.assertFalse(r_badimg.get("ok"))
        self.assertFalse(r_badimg.get("auto_swapped"))

        # Reject excluded legacy code
        r_excl = self.loops.auto_approve_safe_replacement(
            {
                "replaces_code": excluded_code,
                "target_url": "https://www.amazon.in/dp/B0NEW00004",
                "image_url": "https://m.media-amazon.com/images/I/ok.jpg",
                "title": "Excluded Code Item",
                "last_price": 499.0,
                "price_currency": "INR",
            },
            push_kv_fn=fake_kv,
        )
        self.assertFalse(r_excl.get("ok"))
        self.assertFalse(r_excl.get("auto_swapped"))
        self.assertEqual(kv_calls, [])

        # Accept valid INR 49..2500 amazon.in/dp/ + m.media-amazon.com item
        r_ok = self.loops.auto_approve_safe_replacement(
            {
                "replaces_code": valid_code,
                "target_url": "https://www.amazon.in/dp/B0NEW00005",
                "image_url": "https://m.media-amazon.com/images/I/valid.jpg",
                "title": "Valid Naruto Keychain",
                "last_price": 249.0,
                "price_currency": "INR",
            },
            push_kv_fn=fake_kv,
        )
        self.assertTrue(r_ok.get("ok"), f"Valid item rejected: {r_ok}")
        self.assertTrue(r_ok.get("auto_swapped"))
        self.assertGreater(int(r_ok.get("audit_id") or 0), 0)
        self.assertEqual(len(kv_calls), 1)
        self.assertIn("tag=animeasthet06-21", kv_calls[0][1])

    def test_watchdog_green_stays_silent_and_returns_scorecard(self):
        class _FakeResp:
            def __init__(self, status, headers, text=""):
                self.status_code = status
                self.headers = headers
                self.text = text

        def _fake_probe(url, *args, **kwargs):
            if "m=earnkaro" in url:
                return _FakeResp(302, {"Location": "https://fktr.in/9VWVvVb"})
            if "m=grabcash" in url:
                return _FakeResp(302, {"Location": "https://grbcsh.in/f3louxs"})
            if "/r/dp_" in url:
                return _FakeResp(302, {"Location": "https://www.amazon.in/dp/B0G3PDDZ7P", "X-Route-Source": "static"})
            return _FakeResp(200, {"Content-Security-Policy": "default-src 'self'"})

        # Ensure queue table has at least 1 row so Render queue check is green
        conn = sqlite3.connect(str(self._db_path))
        conn.execute(
            "INSERT INTO pin_queue (post_id, title, anime_name) VALUES (?, ?, ?)",
            ("p_1", "Test Pin", "Naruto"),
        )
        conn.commit()
        conn.close()

        notified = []
        fake_ib = types.SimpleNamespace(get_machine_status=lambda: {"ok": True, "state": "stopped"})

        with mock.patch.dict(sys.modules, {"instabox_bridge": fake_ib}), \
             mock.patch.dict(os.environ, {"GITHUB_SYNC_TOKEN": "present_test_val"}, clear=False), \
             mock.patch.object(self.loops, "_http_get", side_effect=_fake_probe, create=True):
            # Also patch urllib/requests if automation_loops uses them directly
            req_mod = getattr(self.loops, "requests", None)
            if req_mod is not None:
                with mock.patch.object(req_mod, "get", side_effect=_fake_probe):
                    report = self.loops.run_4platform_watchdog(
                        auto_notify=True,
                        notify_fn=lambda msg: notified.append(msg),
                    )
            else:
                report = self.loops.run_4platform_watchdog(
                    auto_notify=True,
                    notify_fn=lambda msg: notified.append(msg),
                )

        self.assertIn(report.get("status"), ("green", "amber", "red"))
        self.assertIsInstance(report.get("checks"), list)
        self.assertGreater(len(report["checks"]), 0)
        if report["status"] == "green":
            self.assertEqual(notified, [], "Watchdog must stay silent when all checks are green")


class TestPass27StaticWiring(unittest.TestCase):
    def test_scheduler_wires_all_ist_automation_jobs(self):
        txt = (ROOT / "scheduler.py").read_text(encoding="utf-8")
        for token in (
            "d1_drain",
            "pin_enrich",
            "watchdog",
            "drop_bcast",
            "demand_harvester",
            "AUTO_4PLATFORM_ENABLED",
        ):
            self.assertIn(token, txt, f"Missing {token} in scheduler.py")

    def test_tg_hub_commands_pulse_revert_and_kv_push(self):
        txt = (ROOT / "tg_hub_commands.py").read_text(encoding="utf-8")
        self.assertIn("hub:pulse", txt)
        self.assertIn("hub:revert_swap:", txt)
        self.assertIn("push_kv_route_override", txt)
        m_ok = re.search(
            r'elif action\.startswith\("cand_ok:"\):.*?(?=\n\s*elif action\.startswith\(|\n\s*elif action\s*==|\Z)',
            txt,
            flags=re.S,
        )
        self.assertIsNotNone(m_ok, "Could not locate cand_ok: handler in tg_hub_commands.py")
        self.assertTrue(
            ("push_kv_route_override" in m_ok.group(0)) or ("_kv_push_via_edge" in m_ok.group(0)),
            "cand_ok: handler must push KV route override",
        )

    def test_routes_hub_enrich_queue_and_boolean_flags(self):
        txt = (ROOT / "routes_hub.py").read_text(encoding="utf-8")
        self.assertIn("/api/enrich_queue", txt)

        tree = ast.parse(txt)
        found_dict = None
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "setup_ready_flags" for t in node.targets)
                and isinstance(node.value, ast.Dict)
            ):
                found_dict = node.value
                break
        self.assertIsNotNone(found_dict, "setup_ready_flags dict not found in routes_hub.py")
        keys = {k.value for k in found_dict.keys if isinstance(k, ast.Constant)}
        for key in (
            "auto_4platform_enabled",
            "auto_oos_swap_enabled",
            "cf_d1_ready",
            "telegram_channel_id_set",
        ):
            self.assertIn(key, keys, f"Missing {key} in setup_ready_flags")

    def test_instabox_workers_wiring_and_r2_blocklist(self):
        sweep = (ROOT / "instabox_worker" / "thumbnail_sweep.py").read_text(encoding="utf-8")
        self.assertIn("/api/enrich_queue", sweep)

        r2 = (ROOT / "instabox_worker" / "r2_wallpaper_sync.py").read_text(encoding="utf-8")
        self.assertIn("--only-broken", r2)
        self.assertIn("m.media-amazon.com", r2)

        pipe = (ROOT / "instabox_worker" / "unified_pipeline.py").read_text(encoding="utf-8")
        self.assertIn("r2_mirrored", pipe)

    def test_ci_workflow_includes_pass27(self):
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertNotIn("\t", ci)
        self.assertNotIn("secrets.", ci)
        self.assertIn("automation_loops.py", ci)
        self.assertIn("tests.test_pass27_automation", ci)


if __name__ == "__main__":
    unittest.main()
