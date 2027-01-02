"""Unit tests for Pass 31 (obsidian31): edge-cached /api/live_flags, smart TG change_monitor,
pruned build_static_hub.py, and asset version bump.

Stdlib unittest only — zero external dependencies, zero network access.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import change_monitor as cm  # noqa: E402


class _MemMeta:
    def __init__(self):
        self.data: dict[str, str] = {}

    def get(self, key: str, default: str = "") -> str:
        return self.data.get(key, default)

    def set(self, key: str, value: str) -> None:
        self.data[key] = str(value)


class TestPass31EdgeCacheAndMonitor(unittest.TestCase):
    def test_edge_live_flags_function_invariants(self):
        fn = (ROOT / "functions" / "api" / "live_flags.js").read_text(encoding="utf-8")
        self.assertIn("caches.default", fn)
        self.assertIn("CACHE_TTL_SEC = 120", fn)
        self.assertIn("STALE_WHILE_REVALIDATE_SEC = 60", fn)
        self.assertIn("max-age=${CACHE_TTL_SEC}", fn)
        self.assertIn("stale-while-revalidate=${STALE_WHILE_REVALIDATE_SEC}", fn)
        self.assertIn("upstream.status === 200", fn)
        self.assertIn("waitUntil", fn)
        self.assertIn("X-Pages-Cache", fn)
        self.assertIn("fallbackPayload", fn)

        app_js = (SITE / "app.js").read_text(encoding="utf-8")
        self.assertIn("const LIVE_FLAGS_URL = '/api/live_flags';", app_js)

    def test_change_monitor_first_boot_health_flip_and_restart_cooldown(self):
        store = _MemMeta()
        sent: list[str] = []

        snap0 = {
            "boot_id": "boot_aaa",
            "cf_kv_ready": True,
            "cf_d1_ready": True,
            "instabox_ready": True,
            "auto_freeze": False,
            "deals_total": 43,
            "pending_candidates": 0,
            "disabled_partners": [],
            "restock_codes": [],
            "low30d_codes": [],
            "price_gaps_count": 0,
            "not_found_404": 2,
            "oos_non_test_reports": 3,
        }
        # First snapshot initializes baseline silently (zero spam!)
        r0 = cm.run_change_monitor(store, snap0, notifier=sent.append, now_ts=1_000_000)
        self.assertTrue(r0["initialized"])
        self.assertEqual(r0["critical_count"], 0)
        self.assertEqual(len(sent), 0)

        # Identical snapshot sends zero alerts
        r_same = cm.run_change_monitor(store, snap0, notifier=sent.append, now_ts=1_000_100)
        self.assertEqual(r_same["critical_count"], 0)
        self.assertEqual(len(sent), 0)

        # Health flip + 404 spike + restart triggers 1 concise HTML alert
        snap1 = dict(snap0, boot_id="boot_bbb", cf_kv_ready=False, not_found_404=12, deals_total=45)
        r1 = cm.run_change_monitor(store, snap1, notifier=sent.append, now_ts=1_001_000)
        self.assertTrue(r1["alert_sent"])
        self.assertEqual(r1["critical_count"], 3)
        self.assertLessEqual(len(sent[-1]), cm.MAX_INSTANT_CHARS)
        self.assertIn("cf_kv_ready", sent[-1])
        self.assertIn("404 spike", sent[-1])

        # Rapid restart within 15m cooldown is suppressed from instant spam
        snap2 = dict(snap1, boot_id="boot_ccc")
        r2 = cm.run_change_monitor(store, snap2, notifier=sent.append, now_ts=1_001_200)
        self.assertEqual(r2["critical_count"], 0)
        self.assertFalse(r2["alert_sent"])

        # Daily summary flushes cleanly and honors once-per-day guard
        d1 = cm.flush_daily_change_summary(store, notifier=sent.append, now_ts=1_002_000)
        self.assertTrue(d1["sent"])
        self.assertGreaterEqual(d1["events_count"], 4)
        self.assertLessEqual(len(d1["summary"]), cm.MAX_DAILY_CHARS)

        d2 = cm.flush_daily_change_summary(store, notifier=sent.append, now_ts=1_002_100)
        self.assertTrue(d2["skipped"])

    def test_build_static_hub_pruned_and_v31_synced(self):
        bsh_txt = (ROOT / "instabox_worker" / "build_static_hub.py").read_text(encoding="utf-8")
        self.assertNotIn('STYLES_CSS = """', bsh_txt)
        self.assertNotIn('INTERACTIVE_JS = """', bsh_txt)
        self.assertLess(len(bsh_txt.splitlines()), 2600)
        self.assertIn("obsidian34", bsh_txt)
        self.assertIn("animanoizing-v34", bsh_txt)

        sw_txt = (SITE / "sw.js").read_text(encoding="utf-8")
        self.assertIn('CACHE_NAME = "animanoizing-v34"', sw_txt)
        self.assertIn("/styles.css?v=obsidian34", sw_txt)

        sched_txt = (ROOT / "scheduler.py").read_text(encoding="utf-8")
        self.assertIn("p31_change_monitor", sched_txt)
        self.assertIn("p31_daily_change_summary", sched_txt)

        html_files = sorted(SITE.rglob("*.html"))
        self.assertEqual(len(html_files), 33)
        for p in html_files:
            txt = p.read_text(encoding="utf-8")
            self.assertIn("obsidian34", txt, f"Missing obsidian34 in {p}")
            self.assertNotIn('class="disclosure-bar"', txt)


if __name__ == "__main__":
    unittest.main()
