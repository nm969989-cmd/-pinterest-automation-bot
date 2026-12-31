"""
tests/test_pass24_upgrades.py — Pass 24 Verification Suite (stdlib unittest only)
=================================================================================
Verifies:
  1. Valid PNG magic bytes, exact IHDR dimensions (192x192, 512x512, 180x180),
     and manifest.json icon paths exist.
  2. site/_headers CSP allows Cloudflare Web Analytics safely.
  3. site/sw.js and instabox_worker/build_static_hub.py use animanoizing-v25 /
     obsidian25, emit apple-touch-icon, and guard CF_WEB_ANALYTICS_TOKEN cleanly.
  4. functions/r/[code].js checks DEAL_ROUTES, allowlists hosts, logs optional
     EVENTS_DB, exports onRequestHead, and keeps 42 ROUTES.
  5. functions/api/event.js supports optional EVENTS_DB and keeps MAX_PAYLOAD_BYTES = 4096.
  6. wrangler.toml.example, migrations/0001_events.sql, docs/CLOUDFLARE_EDGE_SETUP.md,
     and instabox_worker/r2_wallpaper_sync.py exist and obey policy.
  7. database.py get_site_monitoring_stats() filters out %TEST% in top_oos_codes,
     and routes_hub.py exposes /api/kv_override.
"""

import json
import re
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _read_png_ihdr(path: Path) -> tuple[bytes, int, int, int, int]:
    data = path.read_bytes()
    sig = data[:8]
    ihdr_len = struct.unpack(">I", data[8:12])[0]
    ihdr_tag = data[12:16]
    if ihdr_tag != b"IHDR" or ihdr_len != 13:
        raise AssertionError(f"{path.name} missing valid IHDR chunk")
    width, height, bit_depth, color_type = struct.unpack(">IIBB", data[16:26])
    return sig, width, height, bit_depth, color_type


class TestPass24Upgrades(unittest.TestCase):
    def test_pwa_png_icons_and_manifest(self):
        expected = {
            "icon-192.png": (192, 192),
            "icon-512.png": (512, 512),
            "apple-touch-icon.png": (180, 180),
        }
        for name, (exp_w, exp_h) in expected.items():
            path = SITE / name
            self.assertTrue(path.is_file(), f"Missing {path}")
            sig, width, height, bit_depth, color_type = _read_png_ihdr(path)
            self.assertEqual(sig, PNG_SIG, f"Invalid PNG signature in {name}")
            self.assertEqual((width, height), (exp_w, exp_h), f"Wrong dimensions for {name}")
            self.assertEqual(bit_depth, 8)
            self.assertEqual(color_type, 6)  # RGBA
            self.assertGreater(path.stat().st_size, 1000)

        manifest = json.loads((SITE / "manifest.json").read_text(encoding="utf-8"))
        icons = manifest.get("icons", [])
        self.assertGreaterEqual(len(icons), 4)
        for icon in icons:
            src = str(icon.get("src") or "").lstrip("/")
            self.assertTrue((SITE / src).is_file(), f"Manifest icon missing on disk: {src}")

        specs = {(ic["src"], ic["sizes"], ic["type"], ic["purpose"]) for ic in icons}
        self.assertIn(("/icon.svg", "any", "image/svg+xml", "any"), specs)
        self.assertIn(("/icon-192.png", "192x192", "image/png", "any"), specs)
        self.assertIn(("/icon-512.png", "512x512", "image/png", "any"), specs)
        self.assertIn(("/icon-512.png", "512x512", "image/png", "maskable"), specs)

    def test_headers_csp_allows_cloudflare_analytics(self):
        headers = (SITE / "_headers").read_text(encoding="utf-8")
        m_csp = re.search(r"Content-Security-Policy:\s*(.+)", headers)
        self.assertIsNotNone(m_csp, "Missing CSP in site/_headers")
        csp = m_csp.group(1)

        m_script = re.search(r"script-src\s+([^;]+)", csp)
        m_connect = re.search(r"connect-src\s+([^;]+)", csp)
        self.assertIsNotNone(m_script)
        self.assertIsNotNone(m_connect)
        self.assertIn("https://static.cloudflareinsights.com", m_script.group(1))
        self.assertIn("https://cloudflareinsights.com", m_connect.group(1))
        # Preserve existing Google Fonts and Amazon/image hosts
        self.assertIn("https://fonts.googleapis.com", csp)
        self.assertIn("https://fonts.gstatic.com", csp)
        self.assertIn("https://m.media-amazon.com", csp)

    def test_sw_and_builder_v25_and_optional_beacon(self):
        sw = (SITE / "sw.js").read_text(encoding="utf-8")
        m_sw = re.search(r'CACHE_NAME = "animanoizing-v(\d+)"', sw)
        self.assertIsNotNone(m_sw, "sw.js missing CACHE_NAME")
        self.assertGreaterEqual(int(m_sw.group(1)), 25)
        m_sw_css = re.search(r"/styles\.css\?v=obsidian(\d+)", sw)
        m_sw_js = re.search(r"/app\.js\?v=obsidian(\d+)", sw)
        self.assertIsNotNone(m_sw_css)
        self.assertIsNotNone(m_sw_js)
        self.assertEqual(m_sw_css.group(1), m_sw.group(1))
        self.assertEqual(m_sw_js.group(1), m_sw.group(1))
        self.assertIn("/icon-192.png", sw)
        self.assertIn("/apple-touch-icon.png", sw)

        builder = (ROOT / "instabox_worker" / "build_static_hub.py").read_text(encoding="utf-8")
        m_b_css = re.search(r'css_ver = "obsidian(\d+)"', builder)
        m_b_sw = re.search(r'CACHE_NAME = "animanoizing-v(\d+)"', builder)
        self.assertIsNotNone(m_b_css)
        self.assertIsNotNone(m_b_sw)
        self.assertGreaterEqual(int(m_b_css.group(1)), 25)
        self.assertEqual(m_b_css.group(1), m_b_sw.group(1))
        self.assertIn('<link rel="apple-touch-icon" href="/apple-touch-icon.png">', builder)
        self.assertIn("CF_WEB_ANALYTICS_TOKEN", builder)
        self.assertIn("https://static.cloudflareinsights.com/beacon.min.js", builder)
        self.assertIn("https://static.cloudflareinsights.com", builder)
        self.assertIn("https://cloudflareinsights.com", builder)

    def test_edge_redirect_function_upgrades(self):
        fn = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        self.assertIn("DEAL_ROUTES", fn)
        self.assertIn("EVENTS_DB", fn)
        self.assertIn("onRequestHead", fn)
        # Host allowlist protection against open redirect
        self.assertTrue(
            re.search(r"allow|ALLOWED", fn, flags=re.I) and "hostname" in fn,
            "functions/r/[code].js must allowlist target hostnames",
        )
        route_codes = set(re.findall(r'"(dp_[A-Z0-9]{10})"\s*:', fn))
        self.assertEqual(len(route_codes), 42, f"Expected 42 ROUTES, found {len(route_codes)}")

    def test_edge_event_function_upgrades(self):
        fn = (ROOT / "functions" / "api" / "event.js").read_text(encoding="utf-8")
        self.assertIn("EVENTS_DB", fn)
        self.assertRegex(fn, r"MAX_PAYLOAD_BYTES\s*=\s*4096")

    def test_cloudflare_docs_migrations_and_r2_sync(self):
        for rel in (
            "wrangler.toml.example",
            "migrations/0001_events.sql",
            "docs/CLOUDFLARE_EDGE_SETUP.md",
            "instabox_worker/r2_wallpaper_sync.py",
        ):
            p = ROOT / rel
            self.assertTrue(p.is_file(), f"Missing {rel}")
            txt = p.read_text(encoding="utf-8")
            self.assertNotRegex(txt, r"(?i)sk-[a-z0-9]{20,}", f"Suspicious secret in {rel}")
            self.assertNotRegex(txt, r"AKIA[0-9A-Z]{16}", f"Suspicious AWS key in {rel}")

        r2_sync = (ROOT / "instabox_worker" / "r2_wallpaper_sync.py").read_text(encoding="utf-8")
        self.assertIn("m.media-amazon.com", r2_sync)

    def test_backend_monitoring_and_kv_override(self):
        db_txt = (ROOT / "database.py").read_text(encoding="utf-8")
        self.assertIn("def get_site_monitoring_stats", db_txt)
        m_fn = re.search(r"def get_site_monitoring_stats.*?(?=\ndef |\Z)", db_txt, flags=re.S)
        self.assertIsNotNone(m_fn)
        fn_body = m_fn.group(0)
        self.assertIn("top_oos_codes", fn_body)
        self.assertIn("%TEST%", fn_body)

        hub_txt = (ROOT / "routes_hub.py").read_text(encoding="utf-8")
        self.assertIn("/api/kv_override", hub_txt)


if __name__ == "__main__":
    unittest.main()
