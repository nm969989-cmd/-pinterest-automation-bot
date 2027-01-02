"""Unit tests for Pass 47 — Free-Tier 90%–95% Protection Layer (Render · Cloudflare · InstaBox)."""

from __future__ import annotations

import datetime
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
INSTABOX_DIR = ROOT / "instabox_worker"
if str(INSTABOX_DIR) not in sys.path:
    sys.path.insert(0, str(INSTABOX_DIR))

import quota_guard
import quota_check


class _MemStore:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def get(self, key: str, default: str = "") -> str:
        return self.data.get(key, default)

    def set(self, key: str, value: str) -> None:
        self.data[key] = str(value)


class TestPass47QuotaGuard(unittest.TestCase):
    def test_classify_usage_bands_80_90_95(self) -> None:
        self.assertEqual(quota_guard.classify_usage(79, 100)[0], "ok")
        self.assertEqual(quota_guard.classify_usage(80, 100)[0], "warn")
        self.assertEqual(quota_guard.classify_usage(90, 100)[0], "soft_stop")
        self.assertEqual(quota_guard.classify_usage(95, 100)[0], "hard_stop")

    def test_kv_write_soft_and_hard_stops_and_utc_rollover(self) -> None:
        store = _MemStore()
        day1 = datetime.datetime(2027, 1, 2, 12, 0, tzinfo=datetime.timezone.utc)
        day2 = datetime.datetime(2027, 1, 3, 0, 5, tzinfo=datetime.timezone.utc)

        quota_guard.record_usage("cloudflare", "kv_writes", amount=900, metadata_store=store, now_utc=day1)
        st_soft = quota_guard.check_quota("cloudflare", "kv_writes", metadata_store=store, now_utc=day1)
        self.assertEqual(st_soft["status"], "soft_stop")
        self.assertFalse(st_soft["allow_non_critical"])
        self.assertTrue(st_soft["allow_critical"])

        quota_guard.record_usage("cloudflare", "kv_writes", amount=50, metadata_store=store, now_utc=day1)
        st_hard = quota_guard.check_quota("cloudflare", "kv_writes", metadata_store=store, now_utc=day1)
        self.assertEqual(st_hard["status"], "hard_stop")
        self.assertFalse(st_hard["allow_critical"])

        st_next_day = quota_guard.check_quota("cloudflare", "kv_writes", metadata_store=store, now_utc=day2)
        self.assertEqual(st_next_day["status"], "ok")
        self.assertEqual(st_next_day["used"], 0.0)

    def test_render_limits_match_2026_free_tier_and_90pct_restart(self) -> None:
        self.assertEqual(quota_guard.FREE_TIER_LIMITS["render"]["bandwidth_mb"][0], 5120.0)
        self.assertEqual(quota_guard.FREE_TIER_LIMITS["render"]["memory_mb"][0], 512.0)
        cp_src = (ROOT / "crash_protection.py").read_text(encoding="utf-8")
        self.assertIn("_MEM_RESTART_THRESHOLD   = 460", cp_src)

    def test_instabox_budget_guard_90_95_thresholds(self) -> None:
        ok_res = quota_check.check_instabox_budget(used_egress_gib=10.0, starts_this_hour=2, snapshot_count=2)
        self.assertTrue(ok_res["ok"])
        self.assertTrue(ok_res["allow_heavy_jobs"])

        soft_res = quota_check.check_instabox_budget(used_egress_gib=90.0, starts_this_hour=2, snapshot_count=2)
        self.assertEqual(soft_res["overall"], "soft_stop")
        self.assertFalse(soft_res["allow_heavy_jobs"])

        hard_res = quota_check.check_instabox_budget(used_egress_gib=95.0, starts_this_hour=2, snapshot_count=2)
        self.assertEqual(hard_res["overall"], "hard_stop")
        self.assertFalse(hard_res["ok"])

    def test_summary_and_wiring_present(self) -> None:
        store = _MemStore()
        summary = quota_guard.get_quota_summary(metadata_store=store, render_memory_mb=177.8)
        self.assertEqual(summary["policy"]["soft_stop_pct"], 90)
        self.assertEqual(summary["policy"]["hard_stop_pct"], 95)
        self.assertIn("render", summary["platforms"])
        self.assertIn("cloudflare", summary["platforms"])
        self.assertIn("instabox", summary["platforms"])

        self.assertIn("quota_hard_stop_95pct", (ROOT / "edge_sync.py").read_text(encoding="utf-8"))
        self.assertIn("free_tier_quotas", (ROOT / "routes_hub.py").read_text(encoding="utf-8"))
        self.assertIn("_track_render_outbound_bytes", (ROOT / "keep_alive.py").read_text(encoding="utf-8"))
        self.assertIn("Free-Tier Budget", (ROOT / "daily_digest.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
