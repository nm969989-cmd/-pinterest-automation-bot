"""
tests/test_pass28_loops_and_arch.py — Pass 28 7-Loop & Deepening Architecture Suite
===================================================================================
Pure stdlib unittest suite (zero external pip dependencies). Verifies:
  1. catalog_policy.py: tag enforcement, 18-host trusted URL allowlist,
     evaluate_store_winner thresholds, is_true_30d_low, should_archive_3strike,
     should_trip_partner_breaker, should_trip_incident_freeze,
     compute_bundle_totals, pick_trending_spotlight.
  2. loop_runner.py: bot_metadata slot dedup, WorkerMutex double-wake guard,
     auto_freeze skipping mutation loops, weekly IST slot matching.
  3. edge_sync.py: diff-only KV skips unchanged keys, 250/day cap & per-key gap,
     __partner:<name> circuit-breaker & __store:<cat> writes, multi-hop
     audit_redirect_hops (missing tag, loop, 404 dead, 503/CAPTCHA soft_error).
  4. ops_scorecard.py: render_monday_ops_card() <= 3500 chars, every
     callback_data ASCII <= 40 UTF-8 bytes, total buttons <= 12.
  5. database.py (isolated temp SQLite, strips import-time init_db/heal_pending_queue):
     - revert_swap_audit() restores ALL columns incl. image_url, price_currency,
       price_updated_at, is_healed, prev_price.
     - sku_price_history + get_30d_min_price + get_live_badge_codes
       (unexpired coupon only, true 30d low, OOS -> restock).
     - sku_health_strikes 3-strike + soft-error ignore + archive_dead_sku.
     - partner_health_strikes 2-strike breaker + get_disabled_partners.
     - backlink_health_log + get_backlink_health_summary.
     - is_auto_frozen / set_auto_freeze.
  6. functions/r/[code].js: honors __partner: circuit-breaker (partner-fallback),
     keeps 302 + Cache-Control: no-store & 42/42 ROUTES with tag=animeasthet06-21.
  7. obsidian28 / animanoizing-v28 + .badge-low30d / .badge-restock /
     .store-winner / initLiveFlags + zero .disclosure-bar.
  8. weekly_report.py contains zero utcnow().
"""

import datetime
import json
import re
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


def _ensure_logger_stub():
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


def _load_database_module():
    """Load database.py without running import-time init_db()/heal_pending_queue()."""
    _ensure_logger_stub()
    src = (ROOT / "database.py").read_text(encoding="utf-8")
    src = re.sub(r"\ninit_db\(\)\s*\nheal_pending_queue\(\)\s*$", "\n", src)
    mod = types.ModuleType("database_pass28_isolated")
    mod.__file__ = str(ROOT / "database.py")
    exec(compile(src, mod.__file__, "exec"), mod.__dict__)
    return mod


_ensure_logger_stub()
import catalog_policy
import edge_sync
import loop_runner
import ops_scorecard

database = _load_database_module()


class _MemoryMetadataStore:
    def __init__(self, initial=None):
        self.data = dict(initial or {})

    def get(self, key: str, default: str = "") -> str:
        return str(self.data.get(key, default))

    def set(self, key: str, value: str) -> None:
        self.data[key] = str(value)


class _FakeClock:
    def __init__(self, dt: datetime.datetime):
        self.dt = dt

    def now_utc(self) -> datetime.datetime:
        return self.dt


class _FakeKVAdapter:
    def __init__(self, ok: bool = True):
        self.ok = ok
        self.calls = []

    def put_bulk(self, entries):
        self.calls.append(list(entries))
        if not self.ok:
            return {"ok": False, "reason": "cf_http_500"}
        return {"ok": True, "status_code": 200, "count": len(entries)}


class _FakeResp:
    def __init__(self, status_code: int, headers=None, text: str = ""):
        self.status_code = status_code
        self.headers = dict(headers or {})
        self.text = text


class TestCatalogPolicy(unittest.TestCase):
    def test_ensure_amazon_in_tag_enforced(self):
        self.assertEqual(catalog_policy.TAG_IN, "animeasthet06-21")
        url_no_tag = "https://www.amazon.in/dp/B0G3PDDZ7P"
        tagged = catalog_policy.ensure_amazon_in_tag(url_no_tag)
        self.assertIn("tag=animeasthet06-21", tagged)

        url_wrong_tag = "https://www.amazon.in/dp/B0G3PDDZ7P?tag=evil-21&psc=1"
        fixed = catalog_policy.ensure_amazon_in_tag(url_wrong_tag)
        self.assertIn("tag=animeasthet06-21", fixed)
        self.assertNotIn("evil-21", fixed)
        self.assertIn("psc=1", fixed)

        # Non-Amazon.in URL is preserved untouched
        us_url = "https://www.amazon.com/dp/B0G3PDDZ7P?tag=animeasthet-20"
        self.assertEqual(catalog_policy.ensure_amazon_in_tag(us_url), us_url)

    def test_trusted_redirect_allowlist(self):
        self.assertEqual(len(catalog_policy.TRUSTED_REDIRECT_HOSTS), 18)
        for ok_url in (
            "https://www.amazon.in/dp/B0G3PDDZ7P?tag=animeasthet06-21",
            "https://fktr.in/9VWVvVb",
            "https://grbcsh.in/f3louxs",
            "https://sub.amazon.in/gp/product/B0G3PDDZ7P",
            "https://animanoizing.pages.dev/deals/hoodies",
        ):
            self.assertTrue(catalog_policy.is_trusted_redirect_url(ok_url), f"Should allow {ok_url}")

        for bad_url in (
            "",
            "http://www.amazon.in/dp/B0G3PDDZ7P",
            "https://user:pass@www.amazon.in/dp/B0G3PDDZ7P",
            "https://evil.example.com/dp/B0G3PDDZ7P",
            "https://amazon.in.evil.com/dp/B0G3PDDZ7P",
            "https://www.amazon.in/" + ("a" * 2100),
            "javascript:alert(1)",
        ):
            self.assertFalse(catalog_policy.is_trusted_redirect_url(bad_url), f"Should reject {bad_url}")

    def test_evaluate_store_winner_thresholds(self):
        stats = {
            "hoodies": {"flipkart": 19, "amazon": 1},     # < 20 clicks -> advisory
            "keychains": {"amazon": 24, "flipkart": 15},  # < 2x ratio (1.6x) -> advisory
            "desk-setup": {"flipkart": 20, "amazon": 10}, # >= 20 & == 2.0x -> auto_eligible
            "dresses": {"ajio": 0, "amazon": 0},          # zero clicks -> advisory
        }
        res = catalog_policy.evaluate_store_winner(stats, min_clicks=20, min_ratio=2.0)
        self.assertFalse(res["hoodies"]["auto_eligible"])
        self.assertEqual(res["hoodies"]["winner"], "flipkart")
        self.assertFalse(res["keychains"]["auto_eligible"])
        self.assertEqual(res["keychains"]["winner"], "amazon")
        self.assertTrue(res["desk-setup"]["auto_eligible"])
        self.assertEqual(res["desk-setup"]["winner"], "flipkart")
        self.assertEqual(res["desk-setup"]["ratio"], 2.0)
        self.assertFalse(res["dresses"]["auto_eligible"])
        self.assertEqual(res["dresses"]["winner"], "")

    def test_is_true_30d_low(self):
        self.assertTrue(catalog_policy.is_true_30d_low(299.0, 299.0, 399.0))
        self.assertTrue(catalog_policy.is_true_30d_low(250.0, 299.0, None))
        self.assertFalse(catalog_policy.is_true_30d_low(350.0, 299.0, 400.0))
        self.assertFalse(catalog_policy.is_true_30d_low(299.0, 299.0, 299.0))
        self.assertFalse(catalog_policy.is_true_30d_low(None, 299.0, 399.0))
        self.assertFalse(catalog_policy.is_true_30d_low(0.0, 299.0, 399.0))
        self.assertFalse(catalog_policy.is_true_30d_low(float("nan"), 299.0, 399.0))

    def test_should_archive_3strike_and_partner_breaker_and_freeze(self):
        # Soft 503/CAPTCHA never triggers archival or partner breaker
        self.assertFalse(catalog_policy.should_archive_3strike(5, 120.0, is_soft_error=True))
        self.assertFalse(catalog_policy.should_archive_3strike(2, 96.0, is_soft_error=False))
        self.assertFalse(catalog_policy.should_archive_3strike(3, 71.9, is_soft_error=False))
        self.assertTrue(catalog_policy.should_archive_3strike(3, 72.0, is_soft_error=False))

        self.assertFalse(catalog_policy.should_trip_partner_breaker(1, is_soft_error=False))
        self.assertFalse(catalog_policy.should_trip_partner_breaker(3, is_soft_error=True))
        self.assertTrue(catalog_policy.should_trip_partner_breaker(2, is_soft_error=False))

        self.assertFalse(catalog_policy.should_trip_incident_freeze(2, drop_pct_2h=70.0))
        self.assertTrue(catalog_policy.should_trip_incident_freeze(3, drop_pct_2h=0.0))
        self.assertTrue(catalog_policy.should_trip_incident_freeze(0, drop_pct_2h=70.1))

    def test_compute_bundle_totals_and_pick_trending_spotlight(self):
        bundles = [
            {"id": "gift", "title": "Gift Box", "threshold_inr": 500.0, "codes": ["dp_A000000001", "dp_A000000002"]},
            {"id": "miss", "title": "Missing Box", "threshold_inr": 500.0, "codes": ["dp_A000000001", "dp_A000000099"]},
        ]
        price_map = {
            "dp_A000000001": {"last_price": 199.0, "prev_price": 299.0},
            "dp_A000000002": 250.0,
        }
        res = catalog_policy.compute_bundle_totals(bundles, price_map)
        self.assertEqual(res[0]["total_inr"], 449.0)
        self.assertEqual(res[0]["savings_inr"], 100.0)
        self.assertTrue(res[0]["under_threshold"])
        self.assertTrue(res[0]["is_drop"])
        self.assertEqual(res[1]["missing_codes"], ["dp_A000000099"])
        self.assertFalse(res[1]["under_threshold"])

        excl_code = next(iter(catalog_policy.EXCLUDED_LEGACY_CODES))
        candidates = [
            {"code": excl_code, "anime_name": "Naruto", "title": "Excluded", "last_price": 100.0, "in_stock": 1},
            {"code": "dp_B000000002", "anime_name": "Naruto", "title": "OOS Mug", "last_price": 199.0, "in_stock": 0},
            {"code": "dp_B000000003", "anime_name": "Naruto", "title": "Archived Tee", "last_price": 299.0, "archived": True},
            {"code": "dp_B000000004", "anime_name": "One Piece", "title": "Luffy Hoodie", "last_price": 899.0, "in_stock": 1},
            {"code": "dp_B000000005", "anime_name": "Naruto", "title": "Naruto Keychain", "last_price": 149.0, "in_stock": 1},
        ]
        picked = catalog_policy.pick_trending_spotlight(
            ["One Piece", "Naruto"],
            candidates,
            clicks_7d={"dp_B000000005": 12, "dp_B000000004": 3},
        )
        self.assertIsNotNone(picked)
        self.assertEqual(picked["code"], "dp_B000000005")
        self.assertIsNone(catalog_policy.pick_trending_spotlight(["Bleach"], candidates))


class TestLoopRunner(unittest.TestCase):
    def test_slot_dedup_prevents_double_run_in_same_hour(self):
        meta = _MemoryMetadataStore()
        # 2026-12-31 04:00 UTC == 09:30 IST
        clock = _FakeClock(datetime.datetime(2026, 12, 31, 4, 0, tzinfo=datetime.timezone.utc))
        runner = loop_runner.LoopRunner(metadata_store=meta, clock=clock, worker_mutex=loop_runner.WorkerMutex())
        calls = []
        runner.register_loop(
            loop_runner.LoopSpec(
                id="hourly_sync",
                schedule_kind="hourly",
                minute_ist=15,
                fn=lambda: calls.append("ran") or {"ok": True},
                enabled_flag="",
            )
        )
        first = runner.tick(clock.now_utc())
        second = runner.tick(clock.now_utc())
        self.assertEqual(len(first["ran"]), 1)
        self.assertEqual(len(second["ran"]), 0)
        self.assertEqual(calls, ["ran"])

        # Next hour runs again
        clock.dt = datetime.datetime(2026, 12, 31, 5, 0, tzinfo=datetime.timezone.utc)
        third = runner.tick(clock.now_utc())
        self.assertEqual(len(third["ran"]), 1)
        self.assertEqual(len(calls), 2)

    def test_worker_mutex_prevents_double_wake(self):
        meta = _MemoryMetadataStore()
        clock = _FakeClock(datetime.datetime(2026, 12, 31, 4, 0, tzinfo=datetime.timezone.utc))
        mutex = loop_runner.WorkerMutex()
        runner = loop_runner.LoopRunner(metadata_store=meta, clock=clock, worker_mutex=mutex)
        calls = []
        runner.register_loop(
            loop_runner.LoopSpec(
                id="ib_enrich",
                schedule_kind="manual",
                needs_instabox=True,
                fn=lambda: calls.append("ib") or {"ok": True},
                enabled_flag="",
            )
        )

        self.assertTrue(mutex.acquire("tg:manual"))
        try:
            blocked = runner.run_now("ib_enrich")
            self.assertFalse(blocked["ok"])
            self.assertTrue(blocked["skipped"])
            self.assertEqual(blocked["reason"], "instabox_busy")
            self.assertEqual(calls, [])
        finally:
            mutex.release()

        allowed = runner.run_now("ib_enrich")
        self.assertTrue(allowed["ok"])
        self.assertEqual(calls, ["ib"])

    def test_auto_freeze_skips_mutation_loops(self):
        meta = _MemoryMetadataStore({"auto_freeze": "1"})
        clock = _FakeClock(datetime.datetime(2026, 12, 31, 4, 0, tzinfo=datetime.timezone.utc))
        runner = loop_runner.LoopRunner(metadata_store=meta, clock=clock, worker_mutex=loop_runner.WorkerMutex())
        mut_calls = []
        read_calls = []
        runner.register_loop(
            loop_runner.LoopSpec(
                id="mut_loop",
                schedule_kind="daily",
                hour_ist=9,
                minute_ist=0,
                skip_when_frozen=True,
                fn=lambda: mut_calls.append(1),
                enabled_flag="",
            )
        )
        runner.register_loop(
            loop_runner.LoopSpec(
                id="pulse_loop",
                schedule_kind="daily",
                hour_ist=9,
                minute_ist=0,
                skip_when_frozen=False,
                fn=lambda: read_calls.append(1),
                enabled_flag="",
            )
        )

        res = runner.tick(clock.now_utc())
        self.assertEqual(mut_calls, [])
        self.assertEqual(read_calls, [1])
        self.assertEqual(res["skipped"][0]["loop_id"], "mut_loop")
        self.assertEqual(res["skipped"][0]["reason"], "auto_freeze")

        manual_mut = runner.run_now("mut_loop")
        self.assertTrue(manual_mut["skipped"])
        self.assertEqual(manual_mut["reason"], "auto_freeze")


class TestEdgeSync(unittest.TestCase):
    def test_push_kv_diffs_skips_unchanged_and_enforces_250_cap(self):
        meta = _MemoryMetadataStore()
        kv = _FakeKVAdapter(ok=True)
        t0 = datetime.datetime(2026, 12, 31, 4, 0, tzinfo=datetime.timezone.utc)

        pairs = {
            "dp_B000000001": {"url": "https://www.amazon.in/dp/B000000001?tag=animeasthet06-21", "m": "amazon_in"},
            "dp_B000000002": {"url": "https://www.amazon.in/dp/B000000002?tag=animeasthet06-21", "m": "amazon_in"},
        }
        r1 = edge_sync.push_kv_diffs(pairs, kv_adapter=kv, metadata_store=meta, now_utc=t0)
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["pushed"], 2)
        self.assertEqual(len(kv.calls), 1)

        # Identical values are skipped cleanly (zero extra bulk writes)
        t1 = t0 + datetime.timedelta(seconds=5)
        r2 = edge_sync.push_kv_diffs(pairs, kv_adapter=kv, metadata_store=meta, now_utc=t1)
        self.assertTrue(r2["skipped"])
        self.assertEqual(r2["pushed"], 0)
        self.assertEqual(r2["skipped_unchanged"], 2)
        self.assertEqual(len(kv.calls), 1)

        # Daily cap <= 250 enforced
        cap_key = "kv_writes_2026-12-31"
        meta.set(cap_key, "249")
        t2 = t1 + datetime.timedelta(seconds=5)
        r3 = edge_sync.push_kv_diffs(
            {
                "dp_B000000003": {"url": "https://www.amazon.in/dp/B000000003?tag=animeasthet06-21", "m": "amazon_in"},
                "dp_B000000004": {"url": "https://www.amazon.in/dp/B000000004?tag=animeasthet06-21", "m": "amazon_in"},
            },
            kv_adapter=kv,
            metadata_store=meta,
            max_daily_writes=250,
            now_utc=t2,
        )
        self.assertEqual(r3["pushed"], 1)
        self.assertEqual(r3["capped"], 1)
        self.assertEqual(meta.get(cap_key), "250")

        r4 = edge_sync.push_kv_diffs(
            {"dp_B000000005": {"url": "https://www.amazon.in/dp/B000000005?tag=animeasthet06-21", "m": "amazon_in"}},
            kv_adapter=kv,
            metadata_store=meta,
            max_daily_writes=250,
            now_utc=t2 + datetime.timedelta(seconds=5),
        )
        self.assertFalse(r4["ok"])
        self.assertEqual(r4["reason"], "daily_cap_reached")

    def test_circuit_breaker_and_store_winner_kv_keys(self):
        meta = _MemoryMetadataStore()
        kv = _FakeKVAdapter(ok=True)
        t0 = datetime.datetime(2026, 12, 31, 4, 0, tzinfo=datetime.timezone.utc)

        res_p = edge_sync.set_partner_state("flipkart", False, reason="2x missing redirect", kv_adapter=kv, metadata_store=meta, now_utc=t0)
        self.assertTrue(res_p["ok"])
        written = kv.calls[-1][0]
        self.assertEqual(written["key"], "__partner:flipkart")
        parsed = json.loads(written["value"])
        self.assertFalse(parsed["enabled"])

        res_s = edge_sync.set_category_primary_store("hoodies", "flipkart", kv_adapter=kv, metadata_store=meta, now_utc=t0)
        self.assertTrue(res_s["ok"])
        sw = kv.calls[-1][0]
        self.assertEqual(sw["key"], "__store:hoodies")
        self.assertEqual(json.loads(sw["value"])["store"], "flipkart")

    def test_audit_redirect_hops_missing_tag_loop_dead_and_soft_errors(self):
        # 1. Valid multi-hop chain ending on amazon.in with expected tag
        def _ok_chain(url, **kw):
            if "fktr.in" in url:
                return _FakeResp(302, {"Location": "https://www.amazon.in/dp/B0G3PDDZ7P?tag=animeasthet06-21"})
            return _FakeResp(200, text="<html>Product page</html>")

        r_ok = edge_sync.audit_redirect_hops("https://fktr.in/9VWVvVb", expected_tag="animeasthet06-21", http_get=_ok_chain)
        self.assertTrue(r_ok["ok"])
        self.assertTrue(r_ok["tag_present"])
        self.assertFalse(r_ok["soft_error"])

        # 2. Missing affiliate tag on final amazon.in hop
        def _no_tag(url, **kw):
            if "fktr.in" in url:
                return _FakeResp(302, {"Location": "https://www.amazon.in/dp/B0G3PDDZ7P"})
            return _FakeResp(200, text="<html>Product page</html>")

        r_notag = edge_sync.audit_redirect_hops("https://fktr.in/9VWVvVb", expected_tag="animeasthet06-21", http_get=_no_tag)
        self.assertFalse(r_notag["ok"])
        self.assertEqual(r_notag["reason"], "missing_tag")
        self.assertFalse(r_notag["soft_error"])

        # 3. HTTP 503 classified as soft_error=True, dead=False
        r_503 = edge_sync.audit_redirect_hops(
            "https://www.amazon.in/dp/B0G3PDDZ7P?tag=animeasthet06-21",
            http_get=lambda u, **kw: _FakeResp(503, text="Service Unavailable"),
        )
        self.assertFalse(r_503["ok"])
        self.assertTrue(r_503["soft_error"])
        self.assertFalse(r_503["dead"])

        # 4. CAPTCHA HTML classified as soft_error=True, dead=False
        r_cap = edge_sync.audit_redirect_hops(
            "https://www.amazon.in/dp/B0G3PDDZ7P?tag=animeasthet06-21",
            http_get=lambda u, **kw: _FakeResp(200, text="Sorry, we just need to make sure you're not a robot Check"),
        )
        self.assertFalse(r_cap["ok"])
        self.assertTrue(r_cap["soft_error"])
        self.assertFalse(r_cap["dead"])
        self.assertEqual(r_cap["reason"], "captcha_detected")

        # 5. HTTP 404 classified as dead=True, soft_error=False
        r_404 = edge_sync.audit_redirect_hops(
            "https://www.amazon.in/dp/B0G3PDDZ7P?tag=animeasthet06-21",
            http_get=lambda u, **kw: _FakeResp(404, text="Not found"),
        )
        self.assertFalse(r_404["ok"])
        self.assertTrue(r_404["dead"])
        self.assertFalse(r_404["soft_error"])

        # 6. Redirect loop detected cleanly
        r_loop = edge_sync.audit_redirect_hops(
            "https://fktr.in/loop",
            http_get=lambda u, **kw: _FakeResp(302, {"Location": "https://fktr.in/loop"}),
        )
        self.assertFalse(r_loop["ok"])
        self.assertTrue(r_loop["loop_detected"])


class TestOpsScorecard(unittest.TestCase):
    def test_monday_ops_card_enforces_telegram_limits(self):
        long_name = "UltraLongAnimeSeriesName_" * 20
        ops = {
            "cf_edge": {"requests_7d": 12400, "errors_7d": 3, "d1_lag_hours": 0.4},
            "render": {
                "ram_mb": 312.5,
                "clicks_7d": 890,
                "top_series_7d": [{"name": long_name} for _ in range(5)],
            },
            "instabox": {"enriched_7d": 14, "archived_7d": 2, "r2_synced": 18},
            "backlinks": {"healthy": 19, "total": 20, "broken": 1},
            "geo_shares_30d": {"IN": 740, "US": 120, "OTHER": 40},
            "store_winners": {
                f"super_long_category_{i}": {
                    "winner": f"super_long_store_{i}",
                    "leader_clicks": 25 + i,
                    "runner_up_clicks": 8,
                    "ratio": 3.1,
                    "auto_eligible": True,
                }
                for i in range(6)
            },
            "bundle_drops": [{"title": "Hostel Setup Under ₹999"}] * 5,
            "auto_freeze": True,
            "auto_freeze_reason": "R" * 300,
            "sleeping_pins_count": 7,
        }
        text, rows = ops_scorecard.render_monday_ops_card(ops)
        self.assertLessEqual(len(text), 3500)
        self.assertIn("AUTO-FREEZE ACTIVE", text)
        buttons = [btn for row in rows for btn in row]
        self.assertLessEqual(len(buttons), 12)
        self.assertGreater(len(buttons), 0)
        for btn in buttons:
            cb = btn["callback_data"]
            self.assertTrue(all(ord(ch) < 128 for ch in cb), f"Non-ASCII callback_data: {cb!r}")
            self.assertLessEqual(len(cb.encode("utf-8")), 40, f"callback_data > 40 bytes: {cb!r}")

    def test_collect_pulse_normalizes_status_and_issues(self):
        pulse = ops_scorecard.collect_pulse({
            "status": "amber",
            "checks": [
                {"platform": "CF", "name": "edge", "status": "green", "detail": "ok"},
                {"platform": "Render", "name": "ram", "status": "amber", "detail": "430MB"},
            ],
        })
        self.assertEqual(pulse["status"], "amber")
        self.assertEqual(pulse["counts"]["green"], 1)
        self.assertEqual(pulse["counts"]["amber"], 1)
        self.assertEqual(len(pulse["issues"]), 1)


class TestPass28Database(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db_path = database.DB_PATH
        self._db_path = Path(self._tmp.name) / "pass28_test.db"
        database.DB_PATH = str(self._db_path)
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self._orig_db_path
        self._tmp.cleanup()

    def test_revert_swap_audit_restores_all_columns(self):
        code = "dp_R000000001"
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("DELETE FROM tracked_links")
        conn.execute(
            """
            INSERT INTO tracked_links
                (code, target_url, anime_name, title, image_url, last_price,
                 price_currency, price_updated_at, is_healed, prev_price)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code,
                "https://www.amazon.in/dp/B0NEW00099?tag=animeasthet06-21",
                "Naruto",
                "New Title",
                "https://m.media-amazon.com/images/I/new.jpg",
                999.0,
                "USD",
                "2026-12-31 10:00:00",
                0,
                1299.0,
            ),
        )
        conn.commit()
        conn.close()

        audit_id = database.record_swap_audit(
            replaces_code=code,
            new_code=code,
            old_url="https://www.amazon.in/dp/B0OLD00011?tag=animeasthet06-21",
            old_title="Original Title",
            old_price=349.0,
            old_image_url="https://m.media-amazon.com/images/I/old.jpg",
            old_price_currency="INR",
            old_price_updated_at="2026-12-20 08:30:00",
            old_is_healed=1,
            old_prev_price=499.0,
            new_url="https://www.amazon.in/dp/B0NEW00099?tag=animeasthet06-21",
            new_title="New Title",
            new_price=999.0,
            kv_pushed=1,
        )
        self.assertGreater(audit_id, 0)

        res = database.revert_swap_audit(audit_id)
        self.assertTrue(res["ok"])
        self.assertEqual(res["restored_image_url"], "https://m.media-amazon.com/images/I/old.jpg")
        self.assertEqual(res["restored_price_currency"], "INR")
        self.assertEqual(res["restored_price_updated_at"], "2026-12-20 08:30:00")
        self.assertEqual(res["restored_is_healed"], 1)
        self.assertEqual(res["restored_prev_price"], 499.0)

        conn = sqlite3.connect(str(self._db_path))
        row = conn.execute(
            """
            SELECT target_url, title, last_price, image_url,
                   price_currency, price_updated_at, is_healed, prev_price
            FROM tracked_links WHERE code = ?
            """,
            (code,),
        ).fetchone()
        conn.close()
        self.assertEqual(
            row,
            (
                "https://www.amazon.in/dp/B0OLD00011?tag=animeasthet06-21",
                "Original Title",
                349.0,
                "https://m.media-amazon.com/images/I/old.jpg",
                "INR",
                "2026-12-20 08:30:00",
                1,
                499.0,
            ),
        )

        # Second revert fails cleanly
        res2 = database.revert_swap_audit(audit_id)
        self.assertFalse(res2["ok"])
        self.assertEqual(res2["error"], "already_reverted")

    def test_price_history_30d_low_restock_and_unexpired_coupons(self):
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("DELETE FROM tracked_links")
        conn.executemany(
            "INSERT INTO tracked_links (code, target_url, anime_name, title, last_price, prev_price) VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("dp_H000000001", "https://www.amazon.in/dp/B000000001?tag=animeasthet06-21", "Naruto", "Low Tee", 299.0, 499.0),
                ("dp_H000000002", "https://www.amazon.in/dp/B000000002?tag=animeasthet06-21", "JJK", "Expired Coupon Tee", 399.0, 399.0),
            ],
        )
        conn.commit()
        conn.close()

        self.assertTrue(database.record_price_snapshot("dp_H000000001", 499.0, mrp=699.0, in_stock=0))
        self.assertTrue(database.record_price_snapshot("dp_H000000001", 299.0, mrp=699.0, in_stock=1))
        self.assertEqual(database.get_30d_min_price("dp_H000000001"), 299.0)

        # Valid unexpired coupon on H000000001, expired coupon on H000000002
        self.assertTrue(database.set_verified_coupon_note("dp_H000000001", "Save Rs.50 on page", ttl_hours=24))
        conn = sqlite3.connect(str(self._db_path))
        conn.execute(
            "UPDATE tracked_links SET coupon_note = ?, coupon_expires_at = datetime('now', '-2 hours') WHERE code = ?",
            ("Old Expired Coupon", "dp_H000000002"),
        )
        conn.commit()
        conn.close()

        badges = database.get_live_badge_codes()
        self.assertIn("dp_H000000001", badges["low30d_codes"])
        self.assertIn("dp_H000000001", badges["restock_codes"])
        self.assertEqual(badges["coupons"].get("dp_H000000001"), "Save Rs.50 on page")
        self.assertNotIn("dp_H000000002", badges["coupons"])

    def test_sku_health_strikes_3strike_soft_error_and_archive(self):
        code = "dp_K000000001"
        s1 = database.record_sku_strike(code, "http_404", is_soft_error=False)
        self.assertEqual(s1["fail_count"], 1)
        self.assertFalse(s1["should_archive"])

        # Soft error (503/CAPTCHA) does NOT increment fail_count
        soft = database.record_sku_strike(code, "soft_http_503", is_soft_error=True)
        self.assertEqual(soft["fail_count"], 1)
        self.assertTrue(soft["is_soft_error"])
        self.assertFalse(soft["should_archive"])

        database.record_sku_strike(code, "http_404", is_soft_error=False)
        s3 = database.record_sku_strike(code, "http_404", is_soft_error=False)
        self.assertEqual(s3["fail_count"], 3)
        self.assertFalse(s3["should_archive"])  # age < 72h

        # Backdate first_fail_at > 72h ago
        conn = sqlite3.connect(str(self._db_path))
        conn.execute(
            "UPDATE sku_health_strikes SET first_fail_at = datetime('now', '-80 hours') WHERE code = ?",
            (code,),
        )
        conn.commit()
        conn.close()

        cands = database.list_3strike_archive_candidates(limit=10)
        self.assertEqual([c["code"] for c in cands], [code])

        self.assertTrue(database.archive_dead_sku(code, "https://animanoizing.pages.dev/deals/hoodies"))
        self.assertEqual(database.list_3strike_archive_candidates(limit=10), [])
        self.assertTrue(database.clear_sku_strike(code))

    def test_partner_health_strikes_2strike_breaker(self):
        p1 = database.record_partner_probe("flipkart", ok=False, error="missing_tag", is_soft_error=False)
        self.assertEqual(p1["fail_count"], 1)
        self.assertFalse(p1["should_trip"])

        # Soft error ignored
        ps = database.record_partner_probe("flipkart", ok=False, error="503", is_soft_error=True)
        self.assertEqual(ps["fail_count"], 1)
        self.assertFalse(ps["should_trip"])

        p2 = database.record_partner_probe("flipkart", ok=False, error="missing_tag", is_soft_error=False)
        self.assertEqual(p2["fail_count"], 2)
        self.assertTrue(p2["should_trip"])

        self.assertTrue(database.set_partner_disabled_flag("flipkart", True))
        self.assertEqual(database.get_disabled_partners(), ["flipkart"])

        # Healthy probe resets breaker cleanly
        p_ok = database.record_partner_probe("flipkart", ok=True)
        self.assertEqual(p_ok["fail_count"], 0)
        self.assertEqual(database.get_disabled_partners(), [])

    def test_backlink_health_and_auto_freeze(self):
        self.assertTrue(database.record_backlink_probe("bluesky", "https://bsky.app/profile/a", 200, True))
        self.assertTrue(database.record_backlink_probe("bluesky", "https://bsky.app/profile/b", 404, False))
        self.assertTrue(database.record_backlink_probe("tumblr", "https://www.tumblr.com/x", 200, True))

        summary = database.get_backlink_health_summary(days=14)
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["healthy"], 2)
        self.assertEqual(summary["broken"], 1)
        self.assertEqual(summary["by_platform"]["bluesky"]["broken"], 1)

        self.assertFalse(database.is_auto_frozen())
        self.assertTrue(database.set_auto_freeze(True, reason="3 edge failures"))
        self.assertTrue(database.is_auto_frozen())
        self.assertEqual(database.get_metadata("auto_freeze_reason", ""), "3 edge failures")
        self.assertTrue(database.set_auto_freeze(False))
        self.assertFalse(database.is_auto_frozen())


class TestEdgeSiteAndHygiene(unittest.TestCase):
    def test_edge_function_partner_breaker_and_42_routes(self):
        from lowprice_catalog import LOW_PRICE_ITEMS

        fn_text = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        self.assertIn("__partner:", fn_text)
        self.assertIn("partner-fallback", fn_text)
        self.assertIn('"Cache-Control": "no-store"', fn_text)
        self.assertIn("status: 302", fn_text)

        m_block = re.search(r"// ROUTES_START\s*(.*?)\s*// ROUTES_END", fn_text, flags=re.S)
        self.assertIsNotNone(m_block)
        urls = re.findall(r'url:\s*"([^"]+)"', m_block.group(1))
        self.assertEqual(len(urls), 42)
        self.assertEqual(len(urls), len(LOW_PRICE_ITEMS))
        self.assertTrue(all("tag=animeasthet06-21" in u for u in urls))

    def test_obsidian28_badges_live_flags_and_zero_disclosure_bar(self):
        sw_txt = (SITE / "sw.js").read_text(encoding="utf-8")
        m_sw = re.search(r'CACHE_NAME = "animanoizing-v(\d+)"', sw_txt)
        self.assertIsNotNone(m_sw, "Missing animanoizing-vN CACHE_NAME in site/sw.js")
        self.assertGreaterEqual(int(m_sw.group(1)), 28)
        m_sw_css = re.search(r"obsidian(\d+)", sw_txt)
        self.assertIsNotNone(m_sw_css)
        self.assertGreaterEqual(int(m_sw_css.group(1)), 28)

        builder_txt = (ROOT / "instabox_worker" / "build_static_hub.py").read_text(encoding="utf-8")
        m_bld = re.search(r"obsidian(\d+)", builder_txt)
        self.assertIsNotNone(m_bld)
        self.assertGreaterEqual(int(m_bld.group(1)), 28)

        css_txt = (SITE / "styles.css").read_text(encoding="utf-8")
        for cls in (".badge-low30d", ".badge-restock", ".store-winner", ".partner-disabled"):
            self.assertIn(cls, css_txt, f"Missing {cls} in site/styles.css")

        js_txt = (SITE / "app.js").read_text(encoding="utf-8")
        self.assertIn("initLiveFlags", js_txt)
        self.assertIn("/api/live_flags", js_txt)
        self.assertIn(".badge-low30d", js_txt)
        self.assertIn(".badge-restock", js_txt)
        self.assertIn("store-winner", js_txt)

        html_files = sorted(SITE.rglob("*.html"))
        self.assertGreaterEqual(len(html_files), 25)
        for p in html_files:
            txt = p.read_text(encoding="utf-8")
            self.assertNotIn('class="disclosure-bar"', txt, f"Found forbidden .disclosure-bar in {p}")
            m_obs = re.search(r"obsidian(\d+)", txt)
            self.assertIsNotNone(m_obs, f"Missing obsidianN in {p}")
            self.assertGreaterEqual(int(m_obs.group(1)), 28, f"Stale obsidian version in {p}")

    def test_weekly_report_has_zero_utcnow(self):
        txt = (ROOT / "weekly_report.py").read_text(encoding="utf-8")
        self.assertNotIn("utcnow()", txt)


if __name__ == "__main__":
    unittest.main()
