"""Unit tests for Pass 39 screenshot bug fixes (Unified Pipeline alert, TG schedule series, Imghippo error, Shopee geo guard)."""

from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_INJECTED: list[str] = []
if "config" not in sys.modules:
    _c = types.ModuleType("config")
    _c.INVOLVE_ASIA_ENABLED = True
    _c.INVOLVE_ASIA_SHOPEE_SG_URL = "https://shopee.sg/aff"
    _c.IMGHIPPO_API_KEY = ""
    _c.IMGHIPPO_ENABLED = False
    sys.modules["config"] = _c
    _INJECTED.append("config")
if "requests" not in sys.modules:
    _r = types.ModuleType("requests")
    _exc = types.ModuleType("requests.exceptions")
    _exc.Timeout = TimeoutError
    _exc.ConnectionError = ConnectionError
    _exc.RequestException = Exception
    _r.exceptions = _exc
    _r.get = lambda *a, **kw: None
    _r.post = lambda *a, **kw: None
    _r.head = lambda *a, **kw: None
    sys.modules["requests"] = _r
    sys.modules["requests.exceptions"] = _exc
    _INJECTED.extend(["requests", "requests.exceptions"])

import involve_asia
import imghippo_uploader


def tearDownModule() -> None:
    for name in reversed(_INJECTED):
        sys.modules.pop(name, None)
    _INJECTED.clear()


class TestPass39Fixes(unittest.TestCase):
    def test_shopee_country_offer_blocks_non_matching_country(self) -> None:
        fake_rc = types.ModuleType("runtime_config")
        fake_rc.get_effective_shopee_url = lambda cc: "https://shopee.sg/aff" if cc == "SG" else ""
        with mock.patch.dict(sys.modules, {"runtime_config": fake_rc}):
            self.assertEqual(involve_asia.get_shopee_country_offer("US", "shopee_sg"), ("", "", ""))
            self.assertEqual(involve_asia.get_shopee_country_offer("JP", "shopee_sg"), ("", "", ""))
            key_sg, label_sg, url_sg = involve_asia.get_shopee_country_offer("SG", "shopee_sg")
            self.assertEqual(key_sg, "shopee_sg")
            self.assertIn("Singapore", label_sg)
            self.assertEqual(url_sg, "https://shopee.sg/aff")
            key_empty, _, _ = involve_asia.get_shopee_country_offer("", "shopee_sg")
            self.assertEqual(key_empty, "shopee_sg")

    def test_imghippo_exposes_last_error_getter(self) -> None:
        self.assertTrue(callable(imghippo_uploader.get_last_imghippo_error))
        self.assertIsInstance(imghippo_uploader.get_last_imghippo_error(), str)

    def test_scheduler_unified_pipeline_alert_includes_stderr_and_exit_code(self) -> None:
        src = (ROOT / "scheduler.py").read_text(encoding="utf-8")
        self.assertIn('res.get("stderr")', src)
        self.assertIn("exit_code=", src)

    def test_telegram_morning_schedule_infers_anime_series(self) -> None:
        src = (ROOT / "telegram_bot.py").read_text(encoding="utf-8")
        self.assertIn("infer_anime_series", src)
        self.assertIn("disp_anime", src)


if __name__ == "__main__":
    unittest.main()
