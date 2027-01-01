"""Unit tests for Pass 37 (Geo-KV sync, Pillow/PNG OG card, A/B variant logging, Node tests, cleanups)."""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation_loops
import database
import edge_sync


class _MemStore:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def get(self, key: str, default: str = "") -> str:
        return self.data.get(key, default)

    def set(self, key: str, value: str) -> None:
        self.data[key] = value


class _FakeKV:
    def __init__(self) -> None:
        self.entries: list[dict[str, str]] = []

    def put_bulk(self, entries: list[dict[str, str]]) -> dict:
        self.entries.extend(entries)
        return {"ok": True}


class TestPass37GeoKvSync(unittest.TestCase):
    def test_push_geo_kv_route_validates_region_code_and_tags(self) -> None:
        kv = _FakeKV()
        store = _MemStore()

        bad_reg = edge_sync.push_geo_kv_route("dp_B0G3PDDZ7P", "https://www.amazon.com/dp/B0G3PDDZ7P", region="mars", kv_adapter=kv, metadata_store=store)
        self.assertFalse(bad_reg["ok"])

        bad_url = edge_sync.push_geo_kv_route("dp_B0G3PDDZ7P", "https://evil.example.com/dp/1", region="us", kv_adapter=kv, metadata_store=store)
        self.assertFalse(bad_url["ok"])

        ok_res = edge_sync.push_geo_kv_route("dp_B0G3PDDZ7P", "https://www.amazon.com/dp/B0G3PDDZ7P", region="us", kv_adapter=kv, metadata_store=store)
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["key"], "__geo:us:dp_B0G3PDDZ7P")
        self.assertIn("tag=animeasthet-20", ok_res["url"])
        self.assertEqual(len(kv.entries), 1)

    def test_sync_top_geo_kv_routes_respects_auto_freeze_and_pushes_tagged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            orig_db = database.DB_PATH
            database.DB_PATH = str(Path(tmp) / "test_p37.db")
            try:
                database.init_db()
                database.set_metadata("auto_freeze", "1")
                frozen = automation_loops.sync_top_geo_kv_routes(limit=3)
                self.assertTrue(frozen["skipped"])

                database.set_metadata("auto_freeze", "0")
                pushed: list[tuple[str, str, str, str]] = []
                res = automation_loops.sync_top_geo_kv_routes(
                    limit=2,
                    regions=("us", "intl"),
                    push_geo_fn=lambda c, u, r, m: (pushed.append((c, u, r, m)) or {"ok": True}),
                )
                self.assertTrue(res["ok"])
                self.assertEqual(res["pushed"], 4)
                self.assertTrue(all("tag=animeasthet-20" in u for _, u, _, _ in pushed))
            finally:
                database.DB_PATH = orig_db


class TestPass37PngAndEdgeTestsAndCi(unittest.TestCase):
    def test_weekly_top5_png_exists_and_is_1200x630_png(self) -> None:
        png_path = ROOT / "site" / "og" / "weekly-top-5.png"
        self.assertTrue(png_path.exists(), "Missing site/og/weekly-top-5.png")
        data = png_path.read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        w, h = struct.unpack(">II", data[16:24])
        self.assertEqual((w, h), (1200, 630))

    def test_ci_runs_node_edge_runtime_tests_and_full_py_compile(self) -> None:
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("node tests/edge_runtime.test.mjs", ci)
        self.assertIn("tests.test_pass37_growth_and_reliability", ci)
        self.assertTrue((ROOT / "tests" / "edge_runtime.test.mjs").exists())

    def test_cmd_watch_checks_isfinite_and_variant_query_wired(self) -> None:
        tg = (ROOT / "tg_hub_commands.py").read_text(encoding="utf-8")
        self.assertIn("_math.isfinite(t_val)", tg)
        r_js = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        self.assertIn("formatVariantQuery(reqQuery, edgeVariant)", r_js)
        self.assertIn('"&v=" + encodeURIComponent(variant)', r_js)


if __name__ == "__main__":
    unittest.main()
