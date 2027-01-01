"""Unit tests for Pass 29 (obsidian29): 7 growth loops, 4 deep modules, and compliance gates.

Stdlib unittest only — zero external dependencies, zero network access, zero mutations to repo data.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sqlite3
import struct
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
import price_intel as pi  # noqa: E402
from instabox_worker import image_auditor as ia  # noqa: E402


def _import_with_stubs(module_name: str):
    """Import repo modules cleanly in minimal CI/venv environments without python-dotenv/requests."""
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
    mod = __import__(module_name, fromlist=["*"])
    return mod


class TestPass29PolicyAndPriceIntel(unittest.TestCase):
    def test_fx_to_inr_and_sparkline_svg_a11y(self):
        self.assertEqual(cp.to_inr(100, "INR"), 100.0)
        self.assertGreater(cp.to_inr(10, "USD"), 500.0)
        self.assertIsNone(cp.to_inr(None, "INR"))
        self.assertIsNone(cp.to_inr("bad", "INR"))

        empty = cp.bucket_sparkline([])
        self.assertEqual(empty["points"], [])
        self.assertEqual(empty["svg_points"], "")
        self.assertEqual(cp.render_svg_sparkline(empty), "")

        now = time.time()
        pts = [
            {"ts": now - 86400 * 5, "price": 999},
            {"ts": now - 86400 * 2, "price": 799},
            {"ts": now, "price": 849},
        ]
        spk = cp.bucket_sparkline(pts, days=30, width=160, height=40)
        self.assertEqual(spk["min"], 799.0)
        self.assertEqual(spk["max"], 999.0)
        self.assertEqual(spk["latest"], 849.0)
        svg = cp.render_svg_sparkline(spk)
        self.assertIn('role="img"', svg)
        self.assertIn('width="160"', svg)
        self.assertIn('height="40"', svg)
        self.assertIn('viewBox="0 0 160 40"', svg)
        self.assertIn("<title>", svg)
        self.assertIn("aria-label=", svg)
        # First child element inside <svg> must be <title>
        after_svg = svg.split(">", 1)[1].lstrip()
        self.assertTrue(after_svg.startswith("<title>"), f"<title> must be first child: {after_svg[:80]}")

    def test_cross_store_gap_asci_and_24h_staleness(self):
        now = 1_798_700_000.0
        # Stale Amazon snapshot (> 24h old) must be dropped per Amazon.in §11(13)
        stale_snaps = [
            {"store": "Amazon.in", "merchant": "amazon_in", "price": 700, "currency": "INR", "ts": now - 90000},
            {"store": "Flipkart", "merchant": "flipkart", "price": 999, "currency": "INR", "ts": now - 600},
        ]
        self.assertIsNone(cp.evaluate_cross_store_gap(stale_snaps, now_ts=now))

        fresh_snaps = [
            {"store": "Amazon.in", "merchant": "amazon_in", "price": 849, "currency": "INR", "ts": now - 600},
            {"store": "Flipkart", "merchant": "flipkart", "price": 999, "currency": "INR", "ts": now - 300},
        ]
        gap = cp.evaluate_cross_store_gap(fresh_snaps, min_gap_pct=8.0, min_gap_inr=50.0, now_ts=now)
        self.assertIsNotNone(gap)
        self.assertEqual(gap["gap_inr"], 150.0)
        blob = (gap["label"] + " " + gap["disclaimer"]).lower()
        for banned in ("always cheaper", "lowest price", "guaranteed", "best price"):
            self.assertNotIn(banned, blob)

    def test_amazon_section31_gate_off_and_on(self):
        store = pi.InMemoryPriceStore()
        now = time.time()
        pi.record_snapshot(store, "B0TEST0001", "amazon_in", 999, in_stock=True, ts=now - 86400)
        pi.record_snapshot(store, "B0TEST0001", "amazon_in", 849, in_stock=True, ts=now)
        pi.record_snapshot(store, "FKTEST0001", "flipkart", 799, in_stock=True, ts=now - 86400)
        pi.record_snapshot(store, "FKTEST0001", "flipkart", 699, in_stock=True, ts=now)

        with mock.patch.dict(os.environ, {"AMAZON_PRICE_TRACKING_APPROVED": "false"}):
            self.assertFalse(cp.amazon_price_tracking_approved())
            amz_gated = pi.get_sparkline_payload(store, "B0TEST0001", "amazon_in")
            self.assertFalse(amz_gated["enabled"])
            self.assertEqual(amz_gated["gated_reason"], "amazon_section_31")
            self.assertEqual(amz_gated["points"], [])

            fk_open = pi.get_sparkline_payload(store, "FKTEST0001", "flipkart")
            self.assertTrue(fk_open["enabled"])
            self.assertIn("<svg", fk_open["svg"])

            w = pi.add_watch(store, 12345, "B0TEST0001", merchant="amazon_in", watch_mode="price_drop", target_inr=750)
            self.assertEqual(w["watch_mode"], "restock")
            self.assertIsNone(w["target_inr"])
            self.assertTrue(w["gated_to_restock"])

        with mock.patch.dict(os.environ, {"AMAZON_PRICE_TRACKING_APPROVED": "true"}):
            self.assertTrue(cp.amazon_price_tracking_approved())
            amz_open = pi.get_sparkline_payload(store, "B0TEST0001", "amazon_in")
            self.assertTrue(amz_open["enabled"])
            self.assertIn("<svg", amz_open["svg"])

    def test_watchlist_minimal_pii_403_purge_and_ttl_sweep(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            db_path = Path(td) / "pi_test.db"

            def _conn_factory():
                return sqlite3.connect(str(db_path))

            store = pi.SqlitePriceStore(_conn_factory)
            conn = _conn_factory()
            try:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(watchlist_subs)").fetchall()}
            finally:
                conn.close()
            for forbidden in ("username", "first_name", "last_name", "phone", "email", "message_text"):
                self.assertNotIn(forbidden, cols)

            pi.add_watch(store, 111, "B0REST0001", merchant="amazon_in", watch_mode="restock", approved=False)
            pi.add_watch(store, 222, "B0REST0002", merchant="amazon_in", watch_mode="restock", approved=False)
            self.assertEqual(len(pi.list_watches(store, 111)), 1)

            # HTTP 403 immediately hard-deletes subscriber
            purged = pi.handle_telegram_send_error(store, 111, 403, "Forbidden: bot was blocked by the user")
            self.assertTrue(purged)
            self.assertEqual(pi.list_watches(store, 111), [])
            self.assertEqual(len(pi.list_watches(store, 222)), 1)

            # TTL sweep: 88d warn, 90d delete
            future_88d = time.time() + 88.5 * 86400
            r1 = pi.run_watchlist_ttl_sweep(store, now_ts=future_88d, idle_days=90, warn_days=88)
            self.assertIn("222", [str(x) for x in r1["warn_chat_ids"]])
            self.assertEqual(r1["deleted_count"], 0)
            future_91d = time.time() + 91.0 * 86400
            r2 = pi.run_watchlist_ttl_sweep(store, now_ts=future_91d, idle_days=90, warn_days=88)
            self.assertEqual(r2["deleted_count"], 1)
            self.assertEqual(pi.list_watches(store, 222), [])


class TestPass29ABRevenueMedia(unittest.TestCase):
    def test_ab_fisher_exact_and_underpowered_gate(self):
        ab = _import_with_stubs("ab_tester")
        p_small = ab.fisher_exact_two_sided(5, 95, 3, 97)
        self.assertAlmostEqual(p_small, 0.7209, places=3)

        small_res = ab.evaluate_ab_significance(5, 100, 3, 100)
        self.assertEqual(small_res["test"], "fisher")
        self.assertTrue(small_res["underpowered"])
        self.assertFalse(small_res["significant"])
        self.assertIsNone(small_res["winner"])

        powered = ab.evaluate_ab_significance(100, 2500, 50, 2500, min_imps_per_arm=2319)
        self.assertEqual(powered["test"], "z_test")
        self.assertFalse(powered["underpowered"])
        self.assertTrue(powered["significant"])
        self.assertEqual(powered["winner"], "A")

    def test_revenue_csv_formula_injection_and_zero_pii(self):
        rt = _import_with_stubs("revenue_tracker")
        fake_ledger = {
            "month_ist": "2026-11",
            "currency": "INR",
            "generated_at_ist": "2026-12-01 10:00 IST",
            "confirmed_payout_inr": 1200.0,
            "manual_logged_inr": 300.0,
            "estimated_benchmark_inr": 950.0,
            "rows": [
                {
                    "month_ist": "2026-11",
                    "source": "=CMD|' /C calc'!A0",
                    "category": "+hoodies",
                    "clicks": 38,
                    "confirmed_payout_inr": 1200.0,
                    "manual_logged_inr": 300.0,
                    "estimated_benchmark_inr": 950.0,
                    "notes": "@evil\tcheck",
                }
            ],
        }
        csv_text = rt.render_reconciliation_csv(fake_ledger)
        rows = list(csv.reader(io.StringIO(csv_text)))
        headers = [h.lower() for h in rows[0]]
        for pii in ("chat_id", "user_id", "username", "phone", "email", "first_name", "last_name"):
            self.assertNotIn(pii, headers)
        data = rows[1]
        self.assertTrue(data[1].startswith("'="), f"Formula not escaped: {data[1]!r}")
        self.assertTrue(data[2].startswith("'+"), f"Formula not escaped: {data[2]!r}")
        self.assertTrue(data[7].startswith("'@"), f"Formula not escaped: {data[7]!r}")

    def test_image_auditor_webp_and_classifications(self):
        # Synthetic VP8X WebP with width=600 (stored as width-1 = 599 in 3 LE bytes)
        vp8x = b"RIFF" + struct.pack("<I", 22) + b"WEBP" + b"VP8X" + struct.pack("<I", 10)
        vp8x += b"\x00\x00\x00\x00" + (599).to_bytes(3, "little") + (399).to_bytes(3, "little")
        self.assertEqual(ia.parse_webp_width(vp8x), 600)

        # Synthetic VP8L WebP with width=120 (stored as width-1 = 119 in low 14 bits)
        bits = (119) | (99 << 14)
        vp8l = b"RIFF" + struct.pack("<I", 20) + b"WEBP" + b"VP8L" + struct.pack("<I", 5)
        vp8l += b"\x2f" + struct.pack("<I", bits)
        self.assertEqual(ia.parse_webp_width(vp8l), 120)

        def _fake_probe(url):
            if "dead" in url:
                return {"status": 404, "content_length": 0, "ttfb_ms": 120, "body": b"", "error": None}
            if "slow" in url:
                return {"status": 200, "content_length": 50000, "ttfb_ms": 2800, "body": vp8x, "error": None}
            if "tiny" in url:
                return {"status": 200, "content_length": 2000, "ttfb_ms": 100, "body": vp8l, "error": None}
            if "warn" in url:
                return {"status": 503, "content_length": None, "ttfb_ms": 300, "body": b"", "error": None}
            return {"status": 200, "content_length": 50000, "ttfb_ms": 180, "body": vp8x, "error": None}

        report = ia.audit_media(
            [
                {"code": "a", "url": "https://ex/ok.webp"},
                {"code": "b", "url": "https://ex/dead.webp"},
                {"code": "c", "url": "https://ex/slow.webp"},
                {"code": "d", "url": "https://ex/tiny.webp"},
                {"code": "e", "url": "https://ex/warn.webp"},
            ],
            probe=_fake_probe,
        )
        self.assertEqual(report["summary"]["ok"], 1)
        self.assertEqual(report["summary"]["clear_and_heal"], 2)
        self.assertEqual(report["summary"]["mirror_r2"], 1)
        self.assertEqual(report["summary"]["warn_only"], 1)


class TestPass29SiteTop5AndWiring(unittest.TestCase):
    def test_top5_seo_spec_noindex_guard_and_live_page(self):
        bsh = _import_with_stubs("instabox_worker.build_static_hub")
        small_spec = bsh.build_top5_seo_spec([{"code": "dp_A", "title": "A", "price_inr": 499}, {"code": "dp_B", "title": "B", "price_inr": 599}])
        self.assertTrue(small_spec["noindex"])

        top5_path = SITE / "deals" / "weekly-top-5.html"
        self.assertTrue(top5_path.is_file(), "Missing flat site/deals/weekly-top-5.html")
        self.assertFalse((SITE / "deals" / "weekly-top-5" / "index.html").exists(), "Legacy directory weekly-top-5/index.html should be removed")
        txt = top5_path.read_text(encoding="utf-8")
        self.assertNotIn('class="disclosure-bar"', txt)
        self.assertRegex(txt, r"obsidian(?:29|3[0-9]|[4-9]\d)")
        self.assertIn("ItemList", txt)
        self.assertIn("FAQPage", txt)
        self.assertEqual(len(re.findall(r'fetchpriority="high"', txt)), 1)
        self.assertNotIn("always cheaper", txt.lower())
        self.assertNotIn("lowest price guaranteed", txt.lower())

        sitemap = (SITE / "sitemap.xml").read_text(encoding="utf-8")
        self.assertIn("/deals/weekly-top-5", sitemap)

        for ld_match in re.finditer(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', txt, re.S):
            json.loads(ld_match.group(1))

    def test_drift_cleanups_and_p29_callback_routing(self):
        rh = (ROOT / "routes_hub.py").read_text(encoding="utf-8")
        self.assertNotIn("_TRUSTED_KV_HOSTS", rh)
        self.assertNotIn("_is_trusted_kv_url", rh)
        self.assertIn("/api/media_health", rh)
        self.assertIn("amazon_price_tracking_approved", rh)

        tb = (ROOT / "telegram_bot.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(tb.count("p29"), 2)
        self.assertIn("my_chat_member", tb)
        self.assertIn("delete_my_data", tb)

        tg = (ROOT / "tg_hub_commands.py").read_text(encoding="utf-8")
        self.assertIn("_P28_DISPATCH", tg)
        self.assertIn("_P29_DISPATCH", tg)

        al = (ROOT / "automation_loops.py").read_text(encoding="utf-8")
        self.assertIn("fetch_d1_delta", al)

    def test_click_tracking_and_image_cleaner_fixes(self):
        # 1. Edge redirect forwards visitor UA, vk, ref, and skips bots
        fn_js = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        self.assertIn("X-Visitor-UA", fn_js)
        self.assertIn("if (isBot) return;", fn_js)
        self.assertIn("&vk=", fn_js)
        self.assertIn("&ref=", fn_js)

        # 2. keep_alive handles X-Visitor-UA, cc, ref, vk, and confirms 404/410 before clearing
        ka_txt = (ROOT / "keep_alive.py").read_text(encoding="utf-8")
        self.assertIn("def _confirm_image_is_gone(", ka_txt)
        self.assertIn("X-Visitor-UA", ka_txt)
        self.assertIn("LEGACY_IMAGE_BACKFILL", ka_txt)
        self.assertIn("_confirm_image_is_gone(img_u)", ka_txt)

        # 3. funnel_smoke & thumbnail_sweep match merchant-row and confirm 404/410
        fs_txt = (ROOT / "instabox_worker" / "funnel_smoke.py").read_text(encoding="utf-8")
        self.assertIn("a.merchant-row", fs_txt)
        self.assertIn("_is_http_dead_image", fs_txt)
        ts_txt = (ROOT / "instabox_worker" / "thumbnail_sweep.py").read_text(encoding="utf-8")
        self.assertIn("_is_http_dead_image", ts_txt)

        # 4. Behavioral check of keep_alive._confirm_image_is_gone (AST-extracted, no Flask dep)
        import ast
        import urllib.error

        tree = ast.parse(ka_txt)
        fn_node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_confirm_image_is_gone")
        ns = {}
        exec(compile(ast.Module(body=[fn_node], type_ignores=[]), "keep_alive.py", "exec"), ns)
        confirm_gone = ns["_confirm_image_is_gone"]
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("https://ex/a.jpg", 404, "Not Found", {}, None)):
            self.assertTrue(confirm_gone("https://ex/a.jpg"))
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("https://ex/a.jpg", 410, "Gone", {}, None)):
            self.assertTrue(confirm_gone("https://ex/a.jpg"))
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("https://ex/a.jpg", 403, "Forbidden", {}, None)):
            self.assertFalse(confirm_gone("https://ex/a.jpg"))
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("https://ex/a.jpg", 429, "Too Many Requests", {}, None)):
            self.assertFalse(confirm_gone("https://ex/a.jpg"))
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("timeout")):
            self.assertFalse(confirm_gone("https://ex/a.jpg"))

        # 5. Behavioral check of funnel_smoke._is_http_dead_image
        fs = _import_with_stubs("instabox_worker.funnel_smoke")
        fake_404 = mock.Mock(status_code=404)
        fake_403 = mock.Mock(status_code=403)
        fake_200 = mock.Mock(status_code=200)
        with mock.patch.object(fs.requests, "head", return_value=fake_404):
            self.assertTrue(fs._is_http_dead_image("https://ex/a.jpg"))
        with mock.patch.object(fs.requests, "head", return_value=fake_403), \
             mock.patch.object(fs.requests, "get", return_value=fake_200):
            self.assertFalse(fs._is_http_dead_image("https://ex/a.jpg"))
        with mock.patch.object(fs.requests, "head", side_effect=TimeoutError("timeout")):
            self.assertFalse(fs._is_http_dead_image("https://ex/a.jpg"))


if __name__ == "__main__":
    unittest.main()
