"""
tests/test_pass26_motion.py — Pass 26 Ambient Motion & Wishlist Drawer Verification
====================================================================================
Stdlib unittest only. Verifies:
  1. All 32 HTML files carry #scrollProgress, #wishDrawerBtn, #wishDrawer, and obsidian27.
  2. /, /deals/festival-deals, /deals/combos, /gallery/ each carry the exact matching
     <canvas class="ambient-canvas" data-ambient="...">.
  3. site/styles.css defines required Pass 26 motion selectors and preserves
     prefers-reduced-motion.
  4. site/app.js implements ambient canvas, IntersectionObserver, wishDrawer,
     animateNumber, updateChipSlider, Ken Burns toggle, and zero .mp4 references.
  5. instabox_worker/build_static_hub.py stays synced (obsidian27, animanoizing-v27,
     #scrollProgress, #wishDrawer).
  6. Zero forbidden strings (Adsterra, Ko-fi, .mp4) and valid JSON-LD across all HTML pages.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


class TestPass26Motion(unittest.TestCase):
    def test_all_32_html_pages_have_progress_drawer_and_obsidian27(self):
        html_files = sorted(SITE.rglob("*.html"))
        self.assertGreaterEqual(len(html_files), 32, f"Expected >= 32 HTML files, found {len(html_files)}")
        for path in html_files:
            rel = path.relative_to(SITE).as_posix()
            txt = path.read_text(encoding="utf-8")
            self.assertIn('id="scrollProgress"', txt, f"Missing #scrollProgress in {rel}")
            self.assertIn('class="scroll-progress"', txt, f"Missing .scroll-progress in {rel}")
            self.assertIn('id="wishDrawerBtn"', txt, f"Missing #wishDrawerBtn in {rel}")
            self.assertIn('id="wishHeaderCount"', txt, f"Missing #wishHeaderCount in {rel}")
            self.assertIn('id="wishDrawerBackdrop"', txt, f"Missing #wishDrawerBackdrop in {rel}")
            self.assertIn('id="wishDrawer"', txt, f"Missing #wishDrawer in {rel}")
            self.assertEqual(txt.count('id="wishDrawer"'), 1, f"Duplicate #wishDrawer in {rel}")
            m_css = re.search(r"styles\.css\?v=obsidian(\d+)", txt)
            m_js = re.search(r"app\.js\?v=obsidian(\d+)", txt)
            self.assertIsNotNone(m_css, f"Missing styles.css?v=obsidianN in {rel}")
            self.assertIsNotNone(m_js, f"Missing app.js?v=obsidianN in {rel}")
            self.assertGreaterEqual(int(m_css.group(1)), 27, f"Stale CSS version in {rel}")
            self.assertEqual(m_css.group(1), m_js.group(1), f"CSS/JS version mismatch in {rel}")
            self.assertNotIn(".mp4", txt.lower(), f"Forbidden .mp4 reference in {rel}")
            self.assertNotIn("adsterra", txt.lower(), f"Forbidden adsterra reference in {rel}")
            self.assertNotIn("ko-fi", txt.lower(), f"Forbidden ko-fi reference in {rel}")

    def test_ambient_canvas_layers_on_target_pages(self):
        expected = {
            "index.html": ("hero-ambient", "hero"),
            "deals/festival-deals.html": ("festival-ambient", "festival"),
            "deals/combos.html": ("combo-ambient", "combo"),
            "gallery/index.html": ("hero-ambient", "gallery"),
        }
        for rel, (section_cls, data_amb) in expected.items():
            txt = (SITE / rel).read_text(encoding="utf-8")
            self.assertRegex(
                txt,
                rf'<section[^>]+class="[^"]*\b{re.escape(section_cls)}\b[^"]*"[^>]*>\s*<canvas\b[^>]*class="[^"]*\bambient-canvas\b[^"]*"[^>]*data-ambient="{re.escape(data_amb)}"[^>]*aria-hidden="true"[^>]*></canvas>',
                f"Missing matching ambient canvas in {rel}",
            )

    def test_styles_css_defines_motion_selectors_and_reduced_motion(self):
        css = (SITE / "styles.css").read_text(encoding="utf-8")
        for sel in (
            ".scroll-progress",
            ".ambient-canvas",
            ".tilt-glare",
            ".bento-card",
            ".badge-drop.shimmer",
            ".reveal",
            ".wish-drawer",
            ".chip-pill-slider",
            ".lb-kenburns",
            ".num-roll",
            "prefers-reduced-motion",
        ):
            self.assertIn(sel, css, f"Missing {sel} in site/styles.css")
        self.assertNotIn(".mp4", css.lower())

    def test_app_js_implements_motion_and_wishlist_drawer(self):
        js = (SITE / "app.js").read_text(encoding="utf-8")
        for marker in (
            "ambient-canvas",
            "IntersectionObserver",
            "wishDrawer",
            "animateNumber",
            "updateChipSlider",
            "lb-kenburns",
        ):
            self.assertIn(marker, js, f"Missing {marker} in site/app.js")
        self.assertNotIn(".mp4", js.lower(), "Forbidden .mp4 reference in site/app.js")

    def test_build_static_hub_synced_to_obsidian27(self):
        builder = (ROOT / "instabox_worker" / "build_static_hub.py").read_text(encoding="utf-8")
        m_b_css = re.search(r'css_ver = "obsidian(\d+)"', builder)
        m_b_sw = re.search(r'CACHE_NAME = "animanoizing-v(\d+)"', builder)
        self.assertIsNotNone(m_b_css)
        self.assertIsNotNone(m_b_sw)
        self.assertGreaterEqual(int(m_b_css.group(1)), 27)
        self.assertEqual(m_b_css.group(1), m_b_sw.group(1))
        self.assertIn('id="scrollProgress"', builder)
        self.assertIn('id="wishDrawerBtn"', builder)
        self.assertIn('id="wishDrawer"', builder)
        self.assertIn('data-ambient="hero"', builder)
        self.assertIn('data-ambient="gallery"', builder)

    def test_all_jsonld_blocks_valid(self):
        checked = 0
        for path in sorted(SITE.rglob("*.html")):
            rel = path.relative_to(SITE).as_posix()
            txt = path.read_text(encoding="utf-8")
            blocks = re.findall(
                r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>',
                txt,
                flags=re.S | re.I,
            )
            for idx, raw in enumerate(blocks):
                try:
                    json.loads(raw)
                except json.JSONDecodeError as exc:
                    self.fail(f"Invalid JSON-LD in {rel} block #{idx}: {exc}")
                checked += 1
        self.assertGreaterEqual(checked, 30)


if __name__ == "__main__":
    unittest.main()
