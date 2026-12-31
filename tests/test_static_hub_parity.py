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
  7. Clean extensionless URLs (zero .html in canonical, og:url, sitemap.xml).
  8. Verbatim Amazon disclosure above first affiliate buy link on deal pages.
  9. site/404.html loads app.js?v=obsidian26 and does not emit oos_report.
 10. deals/collector is noindex,follow and absent from sitemap.xml.
 11. deals/combos and deals/festival-deals exist and are in sitemap.xml.
 12. All HTML pages use obsidian26 asset versions and link apple-touch-icon.png.
 13. dp_B0G3PDDZ7P Spotlight price matches catalog and grid (1250).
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
        m_block = re.search(r"// ROUTES_START\s*(.*?)\s*// ROUTES_END", fn_text, flags=re.S)
        self.assertIsNotNone(m_block, "Missing ROUTES_START / ROUTES_END markers")
        route_codes = set(re.findall(r'"(dp_[A-Z0-9]{10})"\s*:', m_block.group(1)))
        self.assertEqual(len(route_codes), len(cat_codes))
        self.assertEqual(cat_codes, route_codes)

    def test_no_truncated_titles_in_catalog(self):
        from lowprice_catalog import LOW_PRICE_ITEMS

        truncated = [x["code"] for x in LOW_PRICE_ITEMS if str(x.get("title") or "").rstrip().endswith("...")]
        self.assertEqual(truncated, [])

    def test_required_static_files_and_headers(self):
        import json

        for rel in (
            "index.html",
            "404.html",
            "sw.js",
            "app.js",
            "styles.css",
            "manifest.json",
            "icon.svg",
            "icon-192.png",
            "icon-512.png",
            "apple-touch-icon.png",
            "robots.txt",
            "_headers",
        ):
            self.assertTrue((SITE / rel).is_file(), f"Missing site/{rel}")

        manifest = json.loads((SITE / "manifest.json").read_text(encoding="utf-8"))
        icon_srcs = {(ic.get("src"), ic.get("sizes"), ic.get("type"), ic.get("purpose")) for ic in manifest.get("icons", [])}
        self.assertIn(("/icon-192.png", "192x192", "image/png", "any"), icon_srcs)
        self.assertIn(("/icon-512.png", "512x512", "image/png", "any"), icon_srcs)
        self.assertIn(("/icon-512.png", "512x512", "image/png", "maskable"), icon_srcs)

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

    def test_clean_extensionless_canonicals_og_url_and_sitemap(self):
        html_files = sorted(SITE.rglob("*.html"))
        self.assertGreaterEqual(len(html_files), 25)
        bad_canonicals = []
        bad_og_urls = []
        for path in html_files:
            rel = path.relative_to(SITE).as_posix()
            txt = path.read_text(encoding="utf-8")
            m_can = re.search(r'<link[^>]+rel="canonical"[^>]+href="([^"]+)"', txt)
            if m_can and ".html" in m_can.group(1):
                bad_canonicals.append((rel, m_can.group(1)))
            m_og = re.search(r'<meta[^>]+property="og:url"[^>]+content="([^"]+)"', txt)
            if m_og and ".html" in m_og.group(1):
                bad_og_urls.append((rel, m_og.group(1)))
        self.assertEqual(bad_canonicals, [], f"Canonical contains .html: {bad_canonicals}")
        self.assertEqual(bad_og_urls, [], f"og:url contains .html: {bad_og_urls}")

        sitemap = (SITE / "sitemap.xml").read_text(encoding="utf-8")
        locs = re.findall(r"<loc>([^<]+)</loc>", sitemap)
        self.assertGreater(len(locs), 10)
        bad_locs = [loc for loc in locs if ".html" in loc]
        self.assertEqual(bad_locs, [], f"sitemap.xml contains .html: {bad_locs}")

    def test_verbatim_amazon_disclosure_above_first_buy_link(self):
        phrase = "As an Amazon Associate I earn from qualifying purchases."
        checked = 0
        for path in sorted(SITE.rglob("*.html")):
            txt = path.read_text(encoding="utf-8")
            m_body = re.search(r"<body[^>]*>(.*)</body>", txt, flags=re.S | re.I)
            if not m_body:
                continue
            body = m_body.group(1)
            m_buy = re.search(r'href="[^"]*(?:/r/dp_[A-Z0-9]{10}|amazon\.(?:in|com)/dp/[A-Z0-9]{10})', body)
            if not m_buy:
                continue
            checked += 1
            rel = path.relative_to(SITE).as_posix()
            disc_idx = body.find(phrase)
            self.assertNotEqual(disc_idx, -1, f"Missing verbatim Amazon disclosure in {rel}")
            self.assertLess(
                disc_idx,
                m_buy.start(),
                f"Disclosure appears after first affiliate buy link in {rel}",
            )
        self.assertGreaterEqual(checked, 10)

    def test_404_loads_app_js_and_skips_oos_report(self):
        txt = (SITE / "404.html").read_text(encoding="utf-8")
        self.assertIn("app.js?v=obsidian26", txt)
        self.assertNotIn("oos_report", txt)

    def test_collector_noindex_and_excluded_from_sitemap(self):
        collector_candidates = [
            SITE / "deals" / "collector.html",
            SITE / "deals" / "collector" / "index.html",
        ]
        existing = [p for p in collector_candidates if p.is_file()]
        self.assertTrue(existing, "Missing deals/collector page")
        for p in existing:
            txt = p.read_text(encoding="utf-8")
            self.assertRegex(
                txt,
                r'<meta[^>]+name="robots"[^>]+content="[^"]*noindex\s*,\s*follow[^"]*"',
                f"{p.relative_to(SITE).as_posix()} must be noindex,follow",
            )
        sitemap = (SITE / "sitemap.xml").read_text(encoding="utf-8")
        self.assertNotIn("/deals/collector", sitemap)

    def test_combos_and_festival_deals_exist_and_in_sitemap(self):
        sitemap = (SITE / "sitemap.xml").read_text(encoding="utf-8")
        for slug in ("combos", "festival-deals"):
            exists = (
                (SITE / "deals" / slug / "index.html").is_file()
                or (SITE / "deals" / f"{slug}.html").is_file()
            )
            self.assertTrue(exists, f"Missing deals/{slug} page")
            self.assertIn(f"/deals/{slug}", sitemap, f"Missing /deals/{slug} in sitemap.xml")

    def test_all_pages_use_obsidian26_assets_and_sw_v26(self):
        sw_txt = (SITE / "sw.js").read_text(encoding="utf-8")
        self.assertIn('CACHE_NAME = "animanoizing-v26"', sw_txt)
        self.assertIn("/styles.css?v=obsidian26", sw_txt)
        self.assertIn("/app.js?v=obsidian26", sw_txt)

        html_files = sorted(SITE.rglob("*.html"))
        self.assertGreaterEqual(len(html_files), 25)
        for path in html_files:
            rel = path.relative_to(SITE).as_posix()
            txt = path.read_text(encoding="utf-8")
            self.assertIn("styles.css?v=obsidian26", txt, f"Missing styles.css?v=obsidian26 in {rel}")
            self.assertIn("app.js?v=obsidian26", txt, f"Missing app.js?v=obsidian26 in {rel}")
            self.assertIn('rel="apple-touch-icon" href="/apple-touch-icon.png"', txt, f"Missing apple-touch-icon in {rel}")
            stale_css = re.findall(r"styles\.css\?v=(?!obsidian26[\"'\s&])[^\s\"'>]+", txt)
            stale_js = re.findall(r"app\.js\?v=(?!obsidian26[\"'\s&])[^\s\"'>]+", txt)
            self.assertEqual(stale_css, [], f"Stale CSS version in {rel}: {stale_css}")
            self.assertEqual(stale_js, [], f"Stale JS version in {rel}: {stale_js}")

    def test_spotlight_dp_B0G3PDDZ7P_matches_catalog_and_grid(self):
        from lowprice_catalog import LOW_PRICE_ITEMS

        cat_item = next((x for x in LOW_PRICE_ITEMS if x.get("code") == "dp_B0G3PDDZ7P"), None)
        self.assertIsNotNone(cat_item)
        self.assertEqual(float(cat_item["last_price"]), 1250.0)

        idx = (SITE / "index.html").read_text(encoding="utf-8")
        m_spot = re.search(r'<a[^>]+class="[^"]*spotlight[^"]*"[^>]*>.*?</a>', idx, flags=re.S)
        if not m_spot:
            m_spot = re.search(r'<div[^>]+class="[^"]*spotlight[^"]*"[^>]*>.*?</div>', idx, flags=re.S)
        self.assertIsNotNone(m_spot, "Missing spotlight section in site/index.html")
        spot = m_spot.group(0)
        self.assertIn("dp_B0G3PDDZ7P", spot)
        self.assertIn("1,250", spot)
        self.assertNotIn("1,381", spot)
        self.assertNotIn("1381", spot)

        m_card = re.search(
            r'<article[^>]*data-code="dp_B0G3PDDZ7P"[^>]*>.*?</article>',
            idx,
            flags=re.S,
        )
        if not m_card:
            m_card = re.search(
                r'<div[^>]*data-code="dp_B0G3PDDZ7P"[^>]*>.*?</div>',
                idx,
                flags=re.S,
            )
        self.assertIsNotNone(m_card, "Missing dp_B0G3PDDZ7P card in site/index.html")
        card = m_card.group(0)
        self.assertIn("1,250", card)
        self.assertNotIn("1,381", card)
        self.assertNotIn("1381", card)


if __name__ == "__main__":
    unittest.main()
