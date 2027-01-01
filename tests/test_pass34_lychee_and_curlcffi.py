"""Unit tests for Pass 34 (lychee-action workflow + optional curl_cffi TLS fetch seam)."""

from __future__ import annotations

import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_INJECTED_REQ = False
if "requests" not in sys.modules:
    _req_stub = types.ModuleType("requests")
    _exc_stub = types.ModuleType("requests.exceptions")
    _exc_stub.Timeout = TimeoutError
    _exc_stub.ConnectionError = ConnectionError
    _req_stub.exceptions = _exc_stub
    _req_stub.get = lambda *a, **kw: None
    _req_stub.head = lambda *a, **kw: None
    sys.modules["requests"] = _req_stub
    sys.modules["requests.exceptions"] = _exc_stub
    _INJECTED_REQ = True

import link_healer


def tearDownModule() -> None:
    if _INJECTED_REQ:
        sys.modules.pop("requests.exceptions", None)
        sys.modules.pop("requests", None)


class TestPass34LycheeAndCurlCffi(unittest.TestCase):
    def test_lychee_workflow_exists_and_uses_safe_config(self) -> None:
        wf_path = ROOT / ".github" / "workflows" / "links.yml"
        self.assertTrue(wf_path.exists(), "Missing .github/workflows/links.yml")
        text = wf_path.read_text(encoding="utf-8")
        self.assertIn("lycheeverse/lychee-action@v2", text)
        self.assertIn("--base-url https://animanoizing.pages.dev", text)
        self.assertIn("schema\\.org", text)
        self.assertIn("amazon\\.(in|com)", text)
        self.assertIn("cron:", text)

    def test_root_requirements_includes_curl_cffi(self) -> None:
        req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("curl_cffi>=", req)

    def test_http_get_uses_curl_cffi_when_available_and_enabled(self) -> None:
        fake_cffi = mock.MagicMock()
        fake_cffi.get.return_value = "cffi_resp"
        with mock.patch.object(link_healer, "_curl_requests", fake_cffi), mock.patch.dict(
            os.environ, {"DISABLE_CURL_CFFI": ""}, clear=False
        ):
            res = link_healer._http_get("https://www.amazon.in/dp/B000000001", timeout=5)
        self.assertEqual(res, "cffi_resp")
        fake_cffi.get.assert_called_once()
        self.assertEqual(fake_cffi.get.call_args.kwargs.get("impersonate"), "chrome")

    def test_http_get_falls_back_to_requests_when_disabled_or_missing(self) -> None:
        fake_cffi = mock.MagicMock()
        with mock.patch.object(link_healer, "_curl_requests", fake_cffi), mock.patch.dict(
            os.environ, {"DISABLE_CURL_CFFI": "1"}, clear=False
        ), mock.patch.object(link_healer.requests, "get", return_value="req_resp") as req_get:
            res = link_healer._http_get("https://www.amazon.in/dp/B000000001", timeout=5)
        self.assertEqual(res, "req_resp")
        fake_cffi.get.assert_not_called()
        req_get.assert_called_once()

        with mock.patch.object(link_healer, "_curl_requests", None), mock.patch.object(
            link_healer.requests, "get", return_value="req_resp_2"
        ) as req_get2:
            res2 = link_healer._http_get("https://www.amazon.in/dp/B000000002", timeout=5)
        self.assertEqual(res2, "req_resp_2")
        req_get2.assert_called_once()


if __name__ == "__main__":
    unittest.main()
