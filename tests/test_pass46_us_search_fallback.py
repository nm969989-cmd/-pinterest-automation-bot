"""Unit tests for Pass 46 — Fix dead US 404 redirects by routing India ASINs to tagged US search."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestPass46UsSearchFallback(unittest.TestCase):
    def test_all_42_edge_routes_have_clean_us_search_query(self) -> None:
        src = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        m_block = re.search(r"// ROUTES_START\s*(.*?)\s*// ROUTES_END", src, flags=re.S)
        self.assertIsNotNone(m_block)
        routes_block = m_block.group(1)
        codes = re.findall(r'"(dp_[A-Z0-9]{10})"\s*:', routes_block)
        queries = re.findall(r'q:\s*"([^"]+)"', routes_block)
        self.assertEqual(len(codes), 42)
        self.assertEqual(len(queries), 42)
        for q in queries:
            self.assertGreaterEqual(len(q.strip()), 8)
            for india_brand in ("DUDEME", "PRINTNET", "YourCanvas", "TEESANIME", "VEENSHI"):
                self.assertNotIn(india_brand.lower(), q.lower())

    def test_redirect_js_never_blindly_rewrites_india_asin_to_us_dp(self) -> None:
        src = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        self.assertIn("static-geo-us-search", src)
        self.assertIn("https://www.amazon.com/s?k=", src)
        self.assertIn("tag=animeasthet-20&s=review-rank", src)
        self.assertNotIn("https://www.amazon.com/dp/${code.slice(3)}", src)

    def test_keep_alive_us_branch_requires_same_storefront_for_dp(self) -> None:
        src = (ROOT / "keep_alive.py").read_text(encoding="utf-8")
        idx = src.find("# Amazon US / Global in $ USD")
        self.assertGreater(idx, 0)
        branch = src[idx : idx + 850]
        self.assertNotIn("\n            if dest_asin:\n", branch)
        self.assertIn("https://www.amazon.com/s?k={encoded}&tag={amz_tag}&s=review-rank", branch)


if __name__ == "__main__":
    unittest.main()
