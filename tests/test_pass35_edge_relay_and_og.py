"""Unit tests for Pass 35 (Relay geo/variant edge routing + zero-dep dynamic /api/og)."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestPass35EdgeRelayAndOg(unittest.TestCase):
    def test_edge_utils_exports_geo_and_cookieless_variant_helpers(self) -> None:
        src = (ROOT / "functions" / "_shared" / "edge_utils.js").read_text(encoding="utf-8")
        self.assertIn("export function resolveGeoRegion(", src)
        self.assertIn("export function pickEdgeVariant(", src)
        self.assertIn("0x811c9dc5", src)
        self.assertNotIn("document.cookie", src)
        self.assertNotIn("Set-Cookie", src)

    def test_redirect_function_uses_geo_kv_and_headers(self) -> None:
        src = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        self.assertIn("pickEdgeVariant", src)
        self.assertIn("resolveGeoRegion", src)
        self.assertIn('headers["X-Geo-Region"]', src)
        self.assertIn('headers["X-Edge-Variant"]', src)
        self.assertIn("`__geo:${geoRegion}:${code}`", src)
        self.assertIn('buildHeaders("kv-geo", geoRegion, edgeVariant)', src)
        self.assertNotIn("Set-Cookie", src)

    def test_og_endpoint_is_zero_dep_escaped_cached_svg(self) -> None:
        og_path = ROOT / "functions" / "api" / "og.js"
        self.assertTrue(og_path.exists(), "Missing functions/api/og.js")
        src = og_path.read_text(encoding="utf-8")
        self.assertIn("function escapeXml(", src)
        self.assertIn("PRICE_RE", src)
        self.assertIn("caches.default", src)
        self.assertIn('X-Pages-Cache', src)
        self.assertIn("image/svg+xml; charset=utf-8", src)
        self.assertIn('width="1200" height="630"', src)
        self.assertNotIn("Set-Cookie", src)
        self.assertNotIn("@vercel/og", src)

    def test_ci_checks_og_js_syntax(self) -> None:
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn('functions/api/og.js', ci)
        self.assertIn("tests.test_pass35_edge_relay_and_og", ci)


if __name__ == "__main__":
    unittest.main()
