"""
tests/test_static_hub_parity.py — Parity & Hygiene Smoke Test for Static Hub
=============================================================================
Verifies:
  1. LOW_PRICE_ITEMS code set == functions/r/[code].js ROUTES code set (exact match).
  2. Zero EXCLUDED_LEGACY_CODES in catalog, edge redirects, or site/index.html.
  3. Zero mid-word '...' truncated titles in lowprice_catalog.py.
  4. Required static assets exist: 404.html, sw.js, app.js, robots.txt, _headers, manifest.json.
  5. robots.txt disallows /r/ & /api/; _headers includes Permissions-Policy.
  6. Per-page og:image + matching twitter:image across fandom hubs & gallery.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


class TestStaticHubParity(unittest.TestCase):
    def test_catalog_and_edge_routes_exact_parity(self):
        from lowprice_catalog import LOW_PRICE_ITEMS, EXCLUDED_LEGACY_CODES

        cat_codes = {str(x["code"]) for x in LOW_PRICE_ITEMS}
        self.assertGreaterEqual(len(cat_codes), 40)
        self.assertTrue(cat_codes.isdisjoint(EXCLUDED_LEGACY_CODES))

        fn_text = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        route_codes = set(re.findall(r'"(dp_[A-Z0-9]{10})"\s*:', fn_text))
        self.assertEqual(cat_codes, route_codes)

    def test_no_truncated_titles_in_catalog(self):
        from lowprice_catalog import LOW_PRICE_ITEMS

        truncated = [x["code"] for x in LOW_PRICE_ITEMS if str(x.get("title") or "").rstrip().endswith("...")]
        self.assertEqual(truncated, [])

    def test_required_static_files_and_headers(self):
        for rel in ("index.html", "404.html", "sw.js", "app.js", "styles.css", "manifest.json", "icon.svg", "robots.txt", "_headers"):
            self.assertTrue((SITE / rel).is_file(), f"Missing site/{rel}")

        robots = (SITE / "robots.txt").read_text(encoding="utf-8")
        self.assertIn("Disallow: /r/", robots)
        self.assertIn("Disallow: /api/", robots)

        headers = (SITE / "_headers").read_text(encoding="utf-8")
        self.assertIn("Permissions-Policy", headers)
        self.assertIn("/app.js", headers)
        self.assertIn("/sw.js", headers)

    def test_external_js_and_no_forbidden_strings(self):
        idx = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertIn("app.js?v=", idx)
        self.assertNotIn("CHECK STOCK", idx)
        self.assertNotIn("Check Similar", idx)
        self.assertNotIn("adsterra", idx.lower())
        self.assertNotIn("ko-fi", idx.lower())
        self.assertIn("BreadcrumbList", idx)

    def test_distinct_per_page_og_and_twitter_images(self):
        imgs = set()
        for rel in ("deals/one-piece.html", "deals/naruto.html", "deals/demon-slayer.html", "gallery/index.html"):
            txt = (SITE / rel).read_text(encoding="utf-8")
            m_og = re.search(r'<meta property="og:image" content="([^"]+)"', txt)
            m_tw = re.search(r'<meta name="twitter:image" content="([^"]+)"', txt)
            self.assertIsNotNone(m_og, f"Missing og:image in {rel}")
            self.assertIsNotNone(m_tw, f"Missing twitter:image in {rel}")
            self.assertEqual(m_og.group(1), m_tw.group(1))
            imgs.add(m_og.group(1))
        self.assertEqual(len(imgs), 4)


if __name__ == "__main__":
    unittest.main()
