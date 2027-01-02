"""Unit tests for Pass 42 Swarm Audit Fixes (HEAD 3165a1c)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import catalog_policy
import daily_digest
import edge_sync
from scripts import compliance_gate, generate_pin_card


class TestPass42AuditFixes(unittest.TestCase):
    def test_edge_sync_has_no_nonexistent_rest_kv_adapter_and_strict_host_tag(self) -> None:
        src = (ROOT / "edge_sync.py").read_text(encoding="utf-8")
        self.assertNotIn("_RestKVAdapter", src)
        self.assertIn("push_kv_diffs(", src)
        # Non-amazon.com URL mentioning amazon.com/ in query must NOT be tagged
        untouched = "https://displate.com/search?ref=amazon.com/foo"
        self.assertEqual(edge_sync._ensure_amazon_us_tag(untouched), untouched)
        tagged = edge_sync._ensure_amazon_us_tag("https://www.amazon.com/dp/B0G3PDDZ7P")
        self.assertIn("tag=animeasthet-20", tagged)

    def test_infer_anime_series_word_boundaries_and_hinata_shoyo_order(self) -> None:
        self.assertEqual(catalog_policy.infer_anime_series("Different Ceramic Managing Android"), "")
        self.assertEqual(catalog_policy.infer_anime_series("Hinata Shoyo Karasuno Jersey"), "Haikyuu")
        self.assertEqual(catalog_policy.infer_anime_series("Hinata Hyuga Byakugan Tee"), "Naruto")

    def test_smart_truncate_handles_tiny_max_len(self) -> None:
        self.assertEqual(daily_digest._smart_truncate("Hello World", 0), "")
        self.assertEqual(daily_digest._smart_truncate("Hello World", 1), "…")

    def test_generate_pin_card_wrap_lines_appends_ellipsis(self) -> None:
        lines = generate_pin_card._wrap_lines(
            "One Two Three Four Five Six Seven Eight Nine Ten",
            max_chars=12,
            max_lines=2,
        )
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[-1].endswith("…"))

    def test_compliance_gate_htmlparser_blocks_unsponsored_title_bypass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.html"
            p.write_text(
                '<html><body><a href="https://amzn.to/abc" title="unsponsored">Deal</a></body></html>',
                encoding="utf-8",
            )
            ok, errs, count = compliance_gate.run_compliance_gate(Path(tmp))
            self.assertEqual(count, 1)
            self.assertFalse(ok)
            self.assertTrue(any("missing rel='sponsored'" in e for e in errs))

    def test_compliance_gate_passes_full_site_and_imghippo_uses_thread_local(self) -> None:
        ok, errs, count = compliance_gate.run_compliance_gate(ROOT / "site")
        self.assertGreaterEqual(count, 33)
        self.assertTrue(ok, f"Unexpected compliance errors: {errs}")
        ih_src = (ROOT / "imghippo_uploader.py").read_text(encoding="utf-8")
        self.assertIn("threading.local()", ih_src)
        self.assertNotIn('globals()["_LAST_ERROR"]', ih_src)


if __name__ == "__main__":
    unittest.main()
