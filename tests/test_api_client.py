import asyncio
import http.server
import json
import os
import sys
import threading
import unittest
from urllib.parse import parse_qs

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import bomber.menu as menu_mod
from bomber.api_client import AsyncBomber
from bomber.formatter import NumberFormatter


class _CaptureHandler(http.server.BaseHTTPRequestHandler):
    requests_log = []

    def _record(self, method: str):
        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length) if length > 0 else b""
        self.__class__.requests_log.append({
            "method": method,
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": raw_body.decode("utf-8", errors="replace"),
        })
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def do_GET(self):
        self._record("GET")

    def do_POST(self):
        self._record("POST")

    def log_message(self, format, *args):
        return


class TestApiClient(unittest.TestCase):
    def setUp(self):
        self.created_files = []

    def tearDown(self):
        for f in self.created_files:
            if os.path.exists(f):
                try:
                    os.remove(f)
                except OSError:
                    pass

    def test_menu_uses_canonical_async_bomber(self):
        self.assertIs(menu_mod.AsyncBomber, AsyncBomber)

    def test_number_formatter_all_variants(self):
        for raw_input in ("01712345678", "+8801712345678", "8801712345678"):
            self.assertEqual(NumberFormatter.format(raw_input, "AS_IS"), "01712345678")
            self.assertEqual(NumberFormatter.format(raw_input, "RAW"), "01712345678")
            self.assertEqual(NumberFormatter.format(raw_input, "WITH_880"), "8801712345678")
            self.assertEqual(NumberFormatter.format(raw_input, "880"), "8801712345678")
            self.assertEqual(NumberFormatter.format(raw_input, "WITH_PLUS_88"), "+8801712345678")
            self.assertEqual(NumberFormatter.format(raw_input, "+880"), "+8801712345678")
            self.assertEqual(NumberFormatter.format(raw_input, "REMOVE_LEADING_ZERO"), "1712345678")
            self.assertEqual(NumberFormatter.format(raw_input, "REMOVE_LEADING_ZERO_AND_880"), "1712345678")
            self.assertEqual(NumberFormatter.format(raw_input, "NO_ZERO"), "1712345678")
        self.assertEqual(NumberFormatter.format("", "AS_IS"), "")

    def test_async_bomber_init(self):
        bomber = AsyncBomber(target="01712345678", limit=10, mode="sms", concurrency=20)
        if hasattr(bomber, 'log_file'):
            self.created_files.append(bomber.log_file)
        self.assertEqual(bomber.target, "01712345678")
        self.assertEqual(bomber.limit, 10)
        self.assertEqual(bomber.mode, "sms")
        self.assertEqual(bomber.sent, 0)
        self.assertEqual(bomber.failed, 0)
        self.assertTrue(bomber.running)

    def test_async_bomber_sanitization(self):
        bomber = AsyncBomber(target="  01712345678;DROP TABLE;  ", limit=5)
        if hasattr(bomber, 'log_file'):
            self.created_files.append(bomber.log_file)
        self.assertEqual(bomber.target, "01712345678DROPTABLE")

    def test_execute_dex_api_body_types_and_placeholders(self):
        _CaptureHandler.requests_log = []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _CaptureHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        async def run_cases():
            async with AsyncBomber(target="+8801712345678", limit=5, mode="sms", concurrency=5) as bomber:
                self.created_files.append(bomber.log_file)
                self.created_files.append(bomber.smart.api_data_file)

                ok_get = await bomber._execute_dex_api(
                    "Test GET",
                    f"http://127.0.0.1:{port}/otp?phone={{phone}}",
                    method="GET",
                    headers={"X-Custom": "alpha"},
                    body_type="NONE",
                    phone_format="WITH_880",
                )
                ok_json = await bomber._execute_dex_api(
                    "Test JSON",
                    f"http://127.0.0.1:{port}/json",
                    method="POST",
                    headers={"Origin": "https://example.com"},
                    body_type="JSON",
                    body_json='{"mobile":"{phone}","name":"{randomName}","email":"{randomEmail}","ts":"{timestamp}"}',
                    phone_format="WITH_PLUS_88",
                )
                ok_form = await bomber._execute_dex_api(
                    "Test FORM",
                    f"http://127.0.0.1:{port}/form",
                    method="POST",
                    headers={},
                    body_type="FORM_DATA",
                    body_data={"mobile": "{phone}", "action": "send_otp"},
                    phone_format="REMOVE_LEADING_ZERO",
                )
                ok_mp = await bomber._execute_dex_api(
                    "Test MULTIPART",
                    f"http://127.0.0.1:{port}/multipart",
                    method="POST",
                    headers={},
                    body_type="MULTIPART",
                    body_data={"phone": "{phone}", "type": "signup"},
                    phone_format="AS_IS",
                )
                return ok_get, ok_json, ok_form, ok_mp

        try:
            results = asyncio.run(run_cases())
            self.assertEqual(results, (True, True, True, True))
            self.assertEqual(len(_CaptureHandler.requests_log), 4)

            req_get, req_json, req_form, req_mp = _CaptureHandler.requests_log
            self.assertEqual(req_get["method"], "GET")
            self.assertEqual(req_get["path"], "/otp?phone=8801712345678")
            self.assertEqual(req_get["headers"].get("x-custom"), "alpha")

            self.assertEqual(req_json["method"], "POST")
            parsed_json = json.loads(req_json["body"])
            self.assertEqual(parsed_json["mobile"], "+8801712345678")
            self.assertTrue(parsed_json["email"].endswith("@gmail.com"))
            self.assertTrue(parsed_json["ts"].isdigit())
            self.assertNotIn("{randomName}", parsed_json["name"])

            self.assertEqual(req_form["method"], "POST")
            self.assertIn("application/x-www-form-urlencoded", req_form["headers"].get("content-type", ""))
            parsed_form = parse_qs(req_form["body"])
            self.assertEqual(parsed_form["mobile"], ["1712345678"])
            self.assertEqual(parsed_form["action"], ["send_otp"])

            self.assertEqual(req_mp["method"], "POST")
            self.assertIn("multipart/form-data; boundary=", req_mp["headers"].get("content-type", ""))
            self.assertIn('name="phone"\r\n\r\n01712345678', req_mp["body"])
        finally:
            server.shutdown()
            server.server_close()

    def test_external_apis_json_clean_and_valid(self):
        ext_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'external_apis.json'))
        with open(ext_path, "r", encoding="utf-8") as f:
            entries = json.load(f)

        self.assertGreaterEqual(len(entries), 25)
        sms_count = sum(1 for e in entries if e.get("mode") == "sms")
        call_count = sum(1 for e in entries if e.get("mode") == "call")
        self.assertGreaterEqual(sms_count, 20)
        self.assertEqual(call_count, 5)

        seen_urls = set()
        for entry in entries:
            url = entry["url"]
            self.assertEqual(url.count("http://") + url.count("https://"), 1, url)
            self.assertFalse(any(ch.isspace() for ch in url), url)
            self.assertNotIn(url, seen_urls, url)
            seen_urls.add(url)
            blob = url + json.dumps(entry.get("payload", {}))
            self.assertIn("{phone}", blob, entry["name"])


if __name__ == '__main__':
    unittest.main()
