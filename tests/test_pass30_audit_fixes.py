"""Unit tests for Pass 30 (obsidian30): full audit P0/P1/P2 fixes & deepening seams.

Stdlib unittest only — zero external dependencies, zero network access.
"""

from __future__ import annotations

import datetime
import re
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import catalog_policy as cp  # noqa: E402
import edge_sync as es  # noqa: E402
import loop_runner as lr  # noqa: E402
import ops_scorecard as osc  # noqa: E402
import price_intel as pi  # noqa: E402
from instabox_worker import image_auditor as ia  # noqa: E402


def _ensure_stubs():
    if "requests" not in sys.modules:
        fake_req = types.ModuleType("requests")
        fake_req.get = lambda *a, **k: None
        fake_req.post = lambda *a, **k: None
        fake_req.head = lambda *a, **k: None
        sys.modules["requests"] = fake_req
    if "config" not in sys.modules:
        fake_cfg = types.ModuleType("config")
        fake_cfg.TELEGRAM_ADMIN_CHAT_ID = "0"
        fake_cfg.TELEGRAM_BOT_TOKEN = ""
        fake_cfg.DB_PATH = ":memory:"
        sys.modules["config"] = fake_cfg
    if "logger" not in sys.modules:
        import logging

        fake_log = types.ModuleType("logger")
        fake_log.get_logger = lambda name="test": logging.getLogger(name)
        fake_log.logger = logging.getLogger("test")
        sys.modules["logger"] = fake_log


class TestPass30PolicyAndCore(unittest.TestCase):
    def test_event_contract_parity_python_and_edge_js(self):
        self.assertIn("redirect_click", cp.ALLOWED_SITE_EVENT_TYPES)
        self.assertIn("page_not_found", cp.ALLOWED_SITE_EVENT_TYPES)
        self.assertTrue(cp.validate_site_event_type("redirect_click"))
        self.assertFalse(cp.validate_site_event_type("not_a_real_event"))

        edge_utils = (ROOT / "functions" / "_shared" / "edge_utils.js").read_text(encoding="utf-8")
        m = re.search(r"ALLOWED_EVENTS\s*=\s*new Set\(\[(.*?)\]\)", edge_utils, flags=re.S)
        self.assertIsNotNone(m)
        js_events = set(re.findall(r'"([^"]+)"', m.group(1)))
        self.assertEqual(js_events, set(cp.ALLOWED_SITE_EVENT_TYPES))

    def test_infer_merch_category_word_boundary_and_canonical_store(self):
        self.assertNotEqual(cp.infer_merch_category("Skyuni Steel One Piece Keychain"), "dresses")
        self.assertNotEqual(cp.infer_merch_category("Streetwear Lamp"), "dresses")
        self.assertEqual(cp.infer_merch_category("Gojo Oversized Tee"), "dresses")
        self.assertEqual(cp.canonical_store_key("Amazon IN"), "amazon_in")
        self.assertEqual(cp.canonical_store_key("amazon.in"), "amazon_in")
        self.assertEqual(cp.canonical_store_key("amazon_in"), "amazon_in")

        now = 1_798_700_000.0
        same_store = [
            {"store": "Amazon IN", "merchant": "amazon_in", "price": 700, "currency": "INR", "ts": now - 60},
            {"store": "amazon_in", "merchant": "amazon_in", "price": 999, "currency": "INR", "ts": now - 30},
        ]
        self.assertIsNone(cp.evaluate_cross_store_gap(same_store, now_ts=now))

    def test_price_intel_no_cross_merchant_amazon_leak(self):
        store = pi.InMemoryPriceStore()
        pi.add_watch(store, 1001, "B0SHARED1", merchant="flipkart", watch_mode="price_drop", target_inr=900, approved=False)
        # Amazon snapshot keyed only by bare sku_id should NOT leak into Flipkart watch
        states = {"B0SHARED1": {"merchant": "amazon_in", "price_inr": 750, "in_stock": True, "is_price_drop": True}}
        alerts = pi.evaluate_watchlist_alerts(store, states, approved=False)
        self.assertEqual(alerts, [])

    def test_ops_scorecard_keeps_full_wall_stickers_slug(self):
        snap = {
            "window": "7d",
            "total_clicks": 50,
            "clicks_by_source": {"cf": 30, "web": 20},
            "store_winners": {
                "wall-stickers": {"winner": "flipkart", "recommended": "flipkart", "auto_eligible": True}
            },
            "auto_freeze": False,
        }
        _text, rows = osc.render_monday_ops_card(snap)
        cb_all = [b["callback_data"] for row in rows for b in row]
        self.assertTrue(any("wall-stickers" in cb for cb in cb_all), f"Truncated slug in {cb_all}")
        for cb in cb_all:
            self.assertLessEqual(len(cb.encode("utf-8")), 40)

    def test_loop_runner_retry_cooldown_and_interval_catchup(self):
        class _MemMeta:
            def __init__(self):
                self.d = {}
            def get(self, k, default=""):
                return self.d.get(k, default)
            def set(self, k, v):
                self.d[k] = v

        class _FakeClock:
            def __init__(self, dt):
                self.dt = dt
            def now_ist(self):
                return self.dt
            def now_utc(self):
                return self.dt.astimezone(datetime.timezone.utc)

        t0 = datetime.datetime(2027, 1, 1, 9, 5, tzinfo=datetime.timezone(datetime.timedelta(hours=5, minutes=30)))
        meta = _MemMeta()
        runner = lr.LoopRunner(metadata_store=meta, clock=_FakeClock(t0))
        calls = {"n": 0}
        def _flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                return {"ok": False, "error": "transient_429"}
            return {"ok": True}

        spec = lr.LoopSpec(
            id="flaky_test",
            schedule_kind="interval_hours",
            interval_hours=4,
            minute_ist=0,
            fn=_flaky,
        )
        # Waking at 09:05 IST catches up the 08:00-11:59 bucket!
        self.assertTrue(runner.is_due(spec, t0))
        r1 = runner._execute_spec(spec, slot_key=runner.slot_key(spec, t0))
        self.assertFalse(r1["ok"])
        # Permanent completion slot must NOT be burned; retry cooldown prevents instant spin
        self.assertFalse(runner.is_due(spec, t0 + datetime.timedelta(minutes=2)))
        self.assertTrue(runner.is_due(spec, t0 + datetime.timedelta(minutes=20)))

    def test_edge_sync_dedup_and_all_invalid(self):
        class _MemMeta:
            def __init__(self):
                self.d = {}
            def get(self, k, default=""):
                return self.d.get(k, default)
            def set(self, k, v):
                self.d[k] = v

        res = es.push_kv_diffs(
            [("bad key!!", "https://evil.example/x")],
            kv_adapter=lambda *a, **k: True,
            metadata_store=_MemMeta(),
        )
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "all_invalid")

    def test_revenue_tracker_fx_9370_and_unsupported_currency(self):
        _ensure_stubs()
        import revenue_tracker as rt

        fake_ia = types.ModuleType("involve_asia")
        fake_ia.has_api_credentials = lambda: True
        fake_ia.fetch_conversions = lambda days=30: {
            "ok": True,
            "currency": "USD",
            "approved_commission": 10.0,
            "conversions": 2,
        }
        fake_rc = types.ModuleType("runtime_config")
        fake_rc.get_all_india_profits = lambda: {}
        fake_db = types.ModuleType("database")
        fake_db.get_revenue_summary = lambda days=30: {"total_clicks": 0, "by_merchant": {}}
        with mock.patch.dict(sys.modules, {"involve_asia": fake_ia, "runtime_config": fake_rc, "database": fake_db}):
            usd_ledger = rt.build_reconciliation_ledger("2026-11", store=None)
            ia_rows = [r for r in usd_ledger["rows"] if r.get("source") == "involve_asia"]
            self.assertEqual(len(ia_rows), 1)
            self.assertAlmostEqual(float(ia_rows[0]["confirmed_payout_inr"]), 10.0 * cp.FX_TO_INR["USD"], places=1)
            self.assertIn("rolling_30d_source", str(ia_rows[0].get("notes", "")))

            fake_ia.fetch_conversions = lambda days=30: {
                "ok": True,
                "currency": "MYR",
                "approved_commission": 50.0,
                "conversions": 1,
            }
            myr_ledger = rt.build_reconciliation_ledger("2026-11", store=None)
            myr_row = next(r for r in myr_ledger["rows"] if r.get("source") == "involve_asia")
            self.assertIsNone(myr_row["confirmed_payout_inr"])
            self.assertIn("UNSUPPORTED_FX=MYR", str(myr_row.get("notes", "")))

    def test_ab_tester_summary_text_and_invalid_clicks_gt_imps(self):
        _ensure_stubs()
        import ab_tester as ab
        bad = ab.evaluate_ab_significance(15, 10, 5, 10)
        self.assertTrue(bad["underpowered"])
        self.assertIsNone(bad["winner"])
        self.assertEqual(bad["reason"], "invalid_clicks_gt_imps")

    def test_image_auditor_allows_avif_and_flags_size_unknown(self):
        avif = b"\x00\x00\x00\x1cftypavif\x00\x00\x00\x00avifmif1" + b"\x00" * 64
        self.assertEqual(ia._sniff_format(avif), "avif")
        report = ia.audit_media(
            [{"code": "avif1", "url": "https://ex/hero.avif"}],
            probe=lambda url: {"status": 200, "content_length": None, "ttfb_ms": 180, "body": avif, "error": None},
        )
        self.assertEqual(report["summary"]["clear_and_heal"], 0)
        self.assertTrue(report["results"][0].get("size_unknown"))


class TestPass30RuntimeEdgeAndSite(unittest.TestCase):
    def test_runtime_p0_fixes_static_contracts(self):
        al = (ROOT / "automation_loops.py").read_text(encoding="utf-8")
        self.assertNotIn("store.get_history(", al)
        self.assertIn("store.list_snapshots(", al)
        self.assertIn("price_inr", al)
        self.assertNotIn("SELECT DISTINCT sku_id", al)
        self.assertIn("SELECT DISTINCT code", al)
        self.assertIn("d1_drain_cursor_id", al)

        tb = (ROOT / "telegram_bot.py").read_text(encoding="utf-8")
        self.assertIn('== "ifttt_cap_reached"', tb)
        self.assertNotIn("datetime.datetime.utcnow()", tb)
        self.assertIn("last_tg_nightly_summary_ist_date", tb)

        pa = (ROOT / "pinterest_analytics.py").read_text(encoding="utf-8")
        self.assertNotIn("datetime.datetime.utcnow()", pa)

        rh = (ROOT / "routes_hub.py").read_text(encoding="utf-8")
        self.assertIn("_SITE_EVENT_GLOBAL_CAP", rh)
        self.assertIn("ALLOWED_SITE_EVENT_TYPES", rh)

    def test_edge_and_site_flat_top5_and_security_guards(self):
        fn_js_raw = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        # Strip JS line comments before checking live code does not emit &oos=1
        fn_js_code = "\n".join(ln for ln in fn_js_raw.splitlines() if not ln.lstrip().startswith("//"))
        self.assertNotIn("&oos=1", fn_js_code)
        self.assertIn("edge_utils.js", fn_js_raw)
        self.assertIn("ajio", fn_js_raw)
        self.assertIn("fallback-kv-error", fn_js_raw)

        self.assertTrue((SITE / "deals" / "weekly-top-5.html").is_file())
        self.assertFalse((SITE / "deals" / "weekly-top-5").exists())
        sm = (SITE / "sitemap.xml").read_text(encoding="utf-8")
        self.assertIn("https://animanoizing.pages.dev/deals/weekly-top-5</loc>", sm)

        app_js = (SITE / "app.js").read_text(encoding="utf-8")
        self.assertIn(".top5-card .cta", app_js)
        self.assertIn("!raw.startsWith('//')", app_js)

        sw_js = (SITE / "sw.js").read_text(encoding="utf-8")
        self.assertIn('cache: "reload"', sw_js)
        self.assertIn("res.redirected", sw_js)
        self.assertRegex(sw_js, r'animanoizing-v(?:3[0-9]|[4-9]\d)')


if __name__ == "__main__":
    unittest.main()
