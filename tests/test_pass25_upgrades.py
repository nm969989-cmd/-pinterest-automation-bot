"""
tests/test_pass25_upgrades.py — Pass 25 Verification Suite (stdlib unittest only)
=================================================================================
Verifies:
  1. database.get_top_clicked_series_and_categories() on a real temp SQLite DB
     (empty DB safety, IST window cutoff, bot exclusion, series + category grouping).
  2. tg_hub_commands.py exposes hub:enrich_pins, hub:top_series, hub:setup_status
     and prints SET/UNSET flags without leaking raw secret values.
  3. instabox_bridge.py defines run_pin_enrich and thumbnail_sweep.py supports
     --enrich-only and ENRICH_ONLY.
  4. routes_hub.py exposes top_series_7d and boolean-only setup_ready_flags.
  5. site/deals/hoodies.html and site/deals/dresses.html render #storeChips,
     data-min-inr / data-max-inr price-band chips, and data-stores attributes.
  6. .github/workflows/ci.yml exists, uses valid tab-free YAML, zero secrets.*,
     and runs py_compile, node --check, and unittest.
  7. functions/r/[code].js ROUTES matches lowprice_catalog.py LOW_PRICE_ITEMS
     with tag=animeasthet06-21 on every edge URL.
"""

import ast
import datetime
import re
import sqlite3
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


def _load_database_module():
    """Load database.py without running import-time init_db()/heal_pending_queue() on live bot_state.db."""
    src = (ROOT / "database.py").read_text(encoding="utf-8")
    src = re.sub(r"\ninit_db\(\)\s*\nheal_pending_queue\(\)\s*$", "\n", src)
    mod = types.ModuleType("database_isolated")
    mod.__file__ = str(ROOT / "database.py")
    exec(compile(src, mod.__file__, "exec"), mod.__dict__)
    return mod


database = _load_database_module()


class TestPass25Upgrades(unittest.TestCase):
    def _make_temp_db(self, *, with_is_bot: bool = False):
        tmp = tempfile.TemporaryDirectory()
        db_path = Path(tmp.name) / "test_bot_state.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            """
            CREATE TABLE tracked_links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE,
                target_url TEXT,
                anime_name TEXT,
                title TEXT,
                image_url TEXT DEFAULT ''
            )
            """
        )
        bot_col = ", is_bot INTEGER DEFAULT 0" if with_is_bot else ""
        conn.execute(
            f"""
            CREATE TABLE link_clicks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT,
                anime_name TEXT,
                title TEXT,
                user_agent TEXT,
                referrer TEXT,
                merchant TEXT DEFAULT 'amazon',
                country TEXT DEFAULT '',
                clicked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                {bot_col}
            )
            """
        )
        conn.commit()
        return tmp, db_path, conn

    def test_top_clicked_series_and_categories_temp_db(self):
        orig_db_path = database.DB_PATH
        # 1. Empty DB safety
        tmp, db_path, conn = self._make_temp_db(with_is_bot=False)
        try:
            conn.close()
            database.DB_PATH = str(db_path)
            empty = database.get_top_clicked_series_and_categories(days=7, limit=6)
            self.assertEqual(empty["days"], 7)
            self.assertEqual(empty["total_clicks"], 0)
            self.assertEqual(empty["series"], [])
            self.assertEqual(empty["categories"], [])
        finally:
            database.DB_PATH = orig_db_path
            tmp.cleanup()

        # 2. IST window, bot UA exclusion, series & title-based category grouping
        tmp, db_path, conn = self._make_temp_db(with_is_bot=True)
        try:
            now_utc = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
            recent_ts = (now_utc - datetime.timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
            old_ts = (now_utc - datetime.timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")

            conn.executemany(
                "INSERT INTO tracked_links (code, target_url, anime_name, title) VALUES (?, ?, ?, ?)",
                [
                    ("dp_H1", "https://www.amazon.in/dp/B000000001", "Naruto", "Naruto Itachi Cotton Hoodie"),
                    ("dp_T1", "https://www.amazon.in/dp/B000000002", "Jujutsu Kaisen", "Gojo Oversized T-Shirt"),
                    ("dp_K1", "https://www.amazon.in/dp/B000000003", "One Piece", "One Piece Metal Keychain"),
                    ("dp_W1", "https://www.amazon.in/dp/B000000004", "Demon Slayer", "Tanjiro Vinyl Wall Sticker Pack"),
                    ("dp_D1", "https://www.amazon.in/dp/B000000005", "One Piece", "Luffy Extended Desk Mat Mouse Pad"),
                ],
            )
            clicks = [
                # Valid recent clicks
                ("dp_H1", "Naruto", "Naruto Itachi Cotton Hoodie", "Mozilla/5.0", recent_ts, 0),
                ("dp_H1", "Naruto", "Naruto Itachi Cotton Hoodie", "Pinterest/12.1", recent_ts, 0),
                ("dp_T1", "Jujutsu Kaisen", "Gojo Oversized T-Shirt", "Mozilla/5.0", recent_ts, 0),
                ("dp_K1", "One Piece", "One Piece Metal Keychain", "Mozilla/5.0", recent_ts, 0),
                ("dp_W1", "Demon Slayer", "Tanjiro Vinyl Wall Sticker Pack", "Mozilla/5.0", recent_ts, 0),
                ("dp_D1", "One Piece", "Luffy Extended Desk Mat Mouse Pad", "Mozilla/5.0", recent_ts, 0),
                # Excluded: is_bot = 1
                ("dp_T1", "Jujutsu Kaisen", "Gojo Oversized T-Shirt", "Mozilla/5.0", recent_ts, 1),
                # Excluded: bot UA
                ("dp_T1", "Jujutsu Kaisen", "Gojo Oversized T-Shirt", "Googlebot/2.1", recent_ts, 0),
                # Excluded: outside 7-day window
                ("dp_H1", "Naruto", "Naruto Itachi Cotton Hoodie", "Mozilla/5.0", old_ts, 0),
            ]
            conn.executemany(
                "INSERT INTO link_clicks (code, anime_name, title, user_agent, clicked_at, is_bot) VALUES (?, ?, ?, ?, ?, ?)",
                clicks,
            )
            conn.commit()
            conn.close()

            database.DB_PATH = str(db_path)
            res = database.get_top_clicked_series_and_categories(days=7, limit=6)
            self.assertEqual(res["days"], 7)
            self.assertEqual(res["total_clicks"], 6)

            series_map = {name: cnt for name, cnt in res["series"]}
            self.assertEqual(series_map.get("Naruto"), 2)
            self.assertEqual(series_map.get("One Piece"), 2)
            self.assertEqual(series_map.get("Jujutsu Kaisen"), 1)
            self.assertEqual(series_map.get("Demon Slayer"), 1)

            cat_map = {name: cnt for name, cnt in res["categories"]}
            self.assertEqual(cat_map.get("hoodies"), 2)
            self.assertEqual(cat_map.get("dresses"), 1)
            self.assertEqual(cat_map.get("keychains"), 1)
            self.assertEqual(cat_map.get("wall-stickers"), 1)
            self.assertEqual(cat_map.get("desk-setup"), 1)
        finally:
            database.DB_PATH = orig_db_path
            tmp.cleanup()

    def test_tg_hub_commands_buttons_and_masked_setup_status(self):
        txt = (ROOT / "tg_hub_commands.py").read_text(encoding="utf-8")
        for cb in ("hub:enrich_pins", "hub:top_series", "hub:setup_status"):
            self.assertIn(cb, txt, f"Missing callback_data {cb} in tg_hub_commands.py")
        self.assertIn("run_pin_enrich", txt)
        self.assertIn("get_top_clicked_series_and_categories", txt)

        # Ensure setup_status formatter emits SET / UNSET flags and never interpolates raw env values
        m_fn = re.search(r"def _format_setup_status.*?(?=\ndef |\nasync def |\Z)", txt, flags=re.S)
        self.assertIsNotNone(m_fn, "Missing _format_setup_status helper in tg_hub_commands.py")
        body = m_fn.group(0)
        self.assertIn("SET", body)
        self.assertIn("UNSET", body)
        self.assertNotIn("os.getenv(key)}", body)
        self.assertNotIn("os.environ[", body)
        self.assertNotIn("os.environ.get(key)}", body)

    def test_instabox_bridge_and_thumbnail_sweep_enrich_only(self):
        bridge = (ROOT / "instabox_bridge.py").read_text(encoding="utf-8")
        self.assertIn("def run_pin_enrich(", bridge)
        self.assertIn("ENRICH_ONLY", bridge)
        self.assertIn("thumbnail_sweep.py", bridge)

        sweep = (ROOT / "instabox_worker" / "thumbnail_sweep.py").read_text(encoding="utf-8")
        self.assertIn("--enrich-only", sweep)
        self.assertIn("ENRICH_ONLY", sweep)
        self.assertIn("enrich_generic_pin_links", sweep)

    def test_routes_hub_exposes_top_series_and_boolean_setup_flags(self):
        hub_txt = (ROOT / "routes_hub.py").read_text(encoding="utf-8")
        self.assertIn('"top_series_7d": top_series_7d', hub_txt)
        self.assertIn('"setup_ready_flags": setup_ready_flags', hub_txt)

        # Parse AST to confirm setup_ready_flags dict uses only boolean checks and int count
        tree = ast.parse(hub_txt)
        found_dict = None
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "setup_ready_flags" for t in node.targets)
                and isinstance(node.value, ast.Dict)
            ):
                found_dict = node.value
                break
        self.assertIsNotNone(found_dict, "setup_ready_flags dict assignment not found in routes_hub.py")
        keys = {k.value for k in found_dict.keys if isinstance(k, ast.Constant)}
        expected_keys = {
            "github_sync_token",
            "telegram_public_channel",
            "whatsapp_channel",
            "cf_kv_ready",
            "cf_web_analytics",
            "cuelinks",
            "extrape",
            "displate",
            "gemini_api_key",
            "instabox_ready",
            "cat_in_links_count",
        }
        self.assertTrue(expected_keys.issubset(keys), f"Missing keys: {expected_keys - keys}")
        # Verify none of the values directly reference os.getenv(...) without bool/_env_set wrapping
        for k, v in zip(found_dict.keys, found_dict.values):
            if isinstance(k, ast.Constant) and k.value == "cat_in_links_count":
                continue
            seg = ast.get_source_segment(hub_txt, v) or ""
            self.assertNotIn("os.getenv", seg, f"Direct os.getenv value leak for {k}: {seg}")

    def test_apparel_pages_store_chips_and_price_bands(self):
        for slug, expected_stores in (
            ("hoodies", ("amazon", "flipkart")),
            ("dresses", ("amazon", "flipkart", "ajio")),
        ):
            path = SITE / "deals" / f"{slug}.html"
            self.assertTrue(path.is_file(), f"Missing {path}")
            html = path.read_text(encoding="utf-8")
            self.assertIn('id="storeChips"', html, f"Missing #storeChips in {slug}.html")
            self.assertIn('data-store="all"', html, f"Missing All Stores chip in {slug}.html")
            for st in expected_stores:
                self.assertIn(f'data-store="{st}"', html, f"Missing data-store={st} in {slug}.html")
            self.assertRegex(html, r'data-min-inr="\d+"', f"Missing data-min-inr in {slug}.html")
            self.assertRegex(html, r'data-max-inr="\d+"', f"Missing data-max-inr in {slug}.html")
            cards = re.findall(r"<article\b[^>]*class=\"card\"[^>]*>", html)
            self.assertGreaterEqual(len(cards), 6, f"Expected >=6 cards in {slug}.html")
            for card in cards:
                self.assertIn("data-stores=", card, f"Card missing data-stores in {slug}.html: {card}")

    def test_ci_workflow_valid_and_zero_secrets(self):
        ci_path = ROOT / ".github" / "workflows" / "ci.yml"
        self.assertTrue(ci_path.is_file(), "Missing .github/workflows/ci.yml")
        txt = ci_path.read_text(encoding="utf-8")
        self.assertNotIn("\t", txt, "CI YAML must not contain tabs")
        self.assertNotIn("secrets.", txt, "CI workflow must contain zero secrets.* references")
        self.assertIn("py_compile", txt)
        self.assertIn("node --check", txt)
        self.assertIn("node --input-type=module --check", txt)
        self.assertIn("unittest", txt)
        self.assertIn("tests.test_static_hub_parity", txt)
        self.assertIn("tests.test_pass24_upgrades", txt)
        self.assertIn("tests.test_pass25_upgrades", txt)
        self.assertIn("tag=animeasthet06-21", txt)

    def test_catalog_and_edge_routes_match_with_tag(self):
        from lowprice_catalog import LOW_PRICE_ITEMS, EXCLUDED_LEGACY_CODES

        cat_codes = {str(x["code"]) for x in LOW_PRICE_ITEMS}
        self.assertTrue(cat_codes.isdisjoint(EXCLUDED_LEGACY_CODES))

        fn_text = (ROOT / "functions" / "r" / "[code].js").read_text(encoding="utf-8")
        m_block = re.search(r"// ROUTES_START\s*(.*?)\s*// ROUTES_END", fn_text, flags=re.S)
        self.assertIsNotNone(m_block, "Missing ROUTES_START / ROUTES_END markers")
        routes_block = m_block.group(1)

        route_codes = set(re.findall(r'"(dp_[A-Z0-9]{10})"\s*:', routes_block))
        self.assertEqual(cat_codes, route_codes)

        urls = re.findall(r'url:\s*"([^"]+)"', routes_block)
        self.assertEqual(len(urls), len(route_codes))
        bad_tags = [u for u in urls if "tag=animeasthet06-21" not in u]
        self.assertEqual(bad_tags, [], f"Edge URLs missing tag=animeasthet06-21: {bad_tags}")


if __name__ == "__main__":
    unittest.main()
