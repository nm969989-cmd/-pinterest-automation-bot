"""Unit tests for Pass 32: Bulletproof Stock Healer & Persistent Daily Limit Dedup.

Stdlib unittest only — zero external dependencies, zero network access.
"""

from __future__ import annotations

import logging
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


_INJECTED_MODS: list[str] = []


def _load_link_healer():
    if "requests" not in sys.modules:
        fake_req = types.ModuleType("requests")
        fake_req.get = lambda *a, **k: None
        sys.modules["requests"] = fake_req
        _INJECTED_MODS.append("requests")
    if not hasattr(sys.modules["requests"], "exceptions"):
        sys.modules["requests"].exceptions = types.SimpleNamespace(
            Timeout=TimeoutError, ConnectionError=ConnectionError
        )
    if "logger" not in sys.modules:
        fake_log = types.ModuleType("logger")
        fake_log.get_logger = lambda name="test": logging.getLogger(name)
        sys.modules["logger"] = fake_log
        _INJECTED_MODS.append("logger")
    if "amazon_search" not in sys.modules:
        fake_amz = types.ModuleType("amazon_search")
        fake_amz._DEAD_ASINS = set()
        sys.modules["amazon_search"] = fake_amz
        _INJECTED_MODS.append("amazon_search")
    import link_healer as lh
    return lh


def tearDownModule() -> None:
    for name in reversed(_INJECTED_MODS):
        sys.modules.pop(name, None)
    _INJECTED_MODS.clear()


class TestPass32BulletproofHealer(unittest.TestCase):
    def setUp(self):
        self.lh = _load_link_healer()
        self.lh._HEALTH_CACHE.clear()

    def test_transient_connection_error_timeout_and_503_never_dead(self):
        with mock.patch.object(self.lh.requests, "get", side_effect=self.lh.requests.exceptions.ConnectionError("dns")):
            is_dead, reason = self.lh.check_link_health("https://www.amazon.in/dp/B0TEST1234", use_cache=False)
            self.assertFalse(is_dead)
            self.assertIn("Transient", reason)

        with mock.patch.object(self.lh.requests, "get", side_effect=self.lh.requests.exceptions.Timeout("slow")):
            is_dead, reason = self.lh.check_link_health("https://www.amazon.in/dp/B0TEST1235", use_cache=False)
            self.assertFalse(is_dead)
            self.assertIn("Transient", reason)

        class _Resp:
            def __init__(self, status, body=""):
                self.status_code = status
                self._body = body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def iter_content(self, chunk_size=4096, decode_unicode=True):
                yield self._body

        with mock.patch.object(self.lh.requests, "get", return_value=_Resp(503, "Service Unavailable")):
            is_dead, _ = self.lh.check_link_health("https://www.amazon.in/dp/B0TEST1236", use_cache=False)
            self.assertFalse(is_dead)

        with mock.patch.object(self.lh.requests, "get", return_value=_Resp(403, "Forbidden")):
            is_dead, _ = self.lh.check_link_health("https://www.amazon.in/dp/B0TEST1237", use_cache=False)
            self.assertFalse(is_dead)

    def test_script_and_style_noise_does_not_false_positive_oos(self):
        noisy = (
            "<html><head><script>var msg='currently unavailable';</script>"
            "<style>.x::after{content:'page not found';}</style></head>"
            "<body><h1>Gojo Hoodie In Stock</h1></body></html>"
        )
        cleaned = self.lh._strip_noise_html(noisy)
        self.assertNotIn("currently unavailable", cleaned)
        self.assertNotIn("page not found", cleaned)
        self.assertIn("gojo hoodie in stock", cleaned)

    def test_marketplace_preservation_in_stays_in(self):
        url_in, mk_in = self.lh._build_marketplace_fallback_url(
            "https://www.amazon.in/dp/B0DEAD1234?tag=animeasthet06-21",
            "Jujutsu Kaisen",
            "Gojo Hoodie",
        )
        self.assertEqual(mk_in, "amazon_in")
        self.assertIn("amazon.in/", url_in)
        self.assertIn("tag=animeasthet06-21", url_in)

        url_us, mk_us = self.lh._build_marketplace_fallback_url(
            "https://www.amazon.com/dp/B0DEAD5678?tag=animeasthet-20",
            "Naruto",
            "Naruto Figure",
        )
        self.assertEqual(mk_us, "amazon_us")
        self.assertIn("amazon.com/", url_us)
        self.assertIn("tag=animeasthet-20", url_us)

    def test_2strike_cooldown_and_auto_freeze_guards(self):
        meta: dict[str, str] = {}
        get_m = lambda k, d="": meta.get(k, d)
        set_m = lambda k, v: meta.__setitem__(k, str(v))

        self.assertEqual(self.lh._record_heal_strike("dp_A", meta_get=get_m, meta_set=set_m), 1)
        self.assertEqual(self.lh._record_heal_strike("dp_A", meta_get=get_m, meta_set=set_m), 2)
        self.lh._clear_heal_strikes("dp_A", meta_get=get_m, meta_set=set_m)
        self.assertEqual(meta["heal_strikes:dp_A"], "0")

        self.assertFalse(self.lh._in_heal_cooldown("dp_A", now_ts=1000, meta_get=get_m))
        self.lh._mark_heal_cooldown("dp_A", now_ts=1000, meta_set=set_m)
        self.assertTrue(self.lh._in_heal_cooldown("dp_A", now_ts=1500, meta_get=get_m))
        self.assertFalse(self.lh._in_heal_cooldown("dp_A", now_ts=1000 + 86401, meta_get=get_m))

    def test_healer_html_alert_escapes_and_includes_revert_button(self):
        text, rows = self.lh.format_healer_alert_html({
            "total_scanned": 25,
            "repaired_count": 1,
            "repaired_details": [{
                "code": "dp_B0TEST9999",
                "anime": "JJK <Gojo> & Co",
                "title": "Special *Edition* _Hoodie_ with <tag>",
                "reason": "HTTP 404 Not Found",
                "new_url": "https://www.amazon.in/s?k=jjk&tag=animeasthet06-21",
                "audit_id": 42,
                "kv_pushed": True,
                "enrich_queued": True,
            }],
        })
        self.assertIn("<b>Autonomous Stock Healer Cycle</b>", text)
        self.assertIn("&lt;Gojo&gt; &amp; Co", text)
        self.assertIn("<code>dp_B0TEST9999</code>", text)
        self.assertIn("KV✓", text)
        self.assertIn("InstaBox queued", text)
        self.assertEqual(len(rows), 1)
        cb = rows[0][0]["callback_data"]
        self.assertEqual(cb, "hub:revert_swap:42")
        self.assertLessEqual(len(cb.encode("utf-8")), 40)

    def test_scheduler_persists_daily_limit_notice_key(self):
        sched_txt = (ROOT / "scheduler.py").read_text(encoding="utf-8")
        self.assertIn("last_daily_limit_notice_ist_date", sched_txt)


if __name__ == "__main__":
    unittest.main()
