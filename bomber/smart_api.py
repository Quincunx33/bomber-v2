import functools
import json
import os
import re
import threading
import time
from contextvars import ContextVar
from .config import API_DATA_FILE

current_api_fmt = ContextVar("current_api_fmt", default=None)


def canonical_api_key(api_name: str) -> str:
    """Normalize method names ('api_api_new_1') and display names ('API_NEW_1 - host') to one canonical key."""
    raw = str(api_name or "").strip()
    if not raw:
        return ""
    if "___" in raw:
        prefix = raw.split("___", 1)[0].strip()
        if prefix.lower().startswith("api_"):
            prefix = prefix[4:]
        return re.sub(r"^(?:api_)+", "", prefix, flags=re.IGNORECASE).upper() or prefix.upper()

    head = raw.split(" - ", 1)[0].strip()
    if head.lower().startswith("api_"):
        head = head[4:]
    match = re.fullmatch(r"(?:api_)*(new_\d+)", head, flags=re.IGNORECASE)
    if match:
        return f"API_{match.group(1).upper()}"
    return head.upper()


class SmartAPIController:
    def __init__(self, mode='sms'):
        self.mode = mode.lower()
        if self.mode in ['sms', 'call', 'email']:
            self.api_data_file = f"api_learning_data_{self.mode}.json"
        else:
            self.api_data_file = API_DATA_FILE
        self._lock = threading.RLock()
        self.formats = ['raw', '880', '+880']
        self.exploring = {}
        self.format_queue = {}
        self.cooldowns = {}
        self.learning_data = self.load_learning_data()

    def load_learning_data(self):
        if os.path.exists(self.api_data_file):
            try:
                with open(self.api_data_file, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    normalized = {}
                    for k, v in raw.items():
                        ck = canonical_api_key(k)
                        if ck and isinstance(v, dict) and 'best_format' in v:
                            normalized[ck] = v
                    return normalized
            except Exception:
                pass
        return {}

    def save_learning_data(self):
        with self._lock:
            tmp_path = f"{self.api_data_file}.{os.getpid()}.{threading.get_ident()}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self.learning_data, f, indent=4)
            os.replace(tmp_path, self.api_data_file)

    def get_format(self, api_name):
        key = canonical_api_key(api_name)
        now = time.monotonic()
        with self._lock:
            if key in self.cooldowns:
                if now < self.cooldowns[key]:
                    return None
                del self.cooldowns[key]

            if key in self.learning_data:
                return self.learning_data[key]['best_format']

            if key not in self.exploring:
                import random
                f_list = self.formats.copy()
                random.shuffle(f_list)
                self.format_queue[key] = f_list
                self.exploring[key] = True

            if key in self.format_queue and self.format_queue[key]:
                return self.format_queue[key].pop(0)
            return 'raw'

    def report_result(self, api_name, format_used, success, status_code):
        key = canonical_api_key(api_name)
        now = time.monotonic()
        with self._lock:
            if success and status_code in [200, 201]:
                self.learning_data[key] = {'best_format': format_used}
                self.save_learning_data()
                self.exploring.pop(key, None)
                self.format_queue.pop(key, None)
            elif status_code == 429:
                self.cooldowns[key] = now + 300
                self.exploring.pop(key, None)
                self.format_queue.pop(key, None)

    def is_blocked(self, api_name):
        key = canonical_api_key(api_name)
        now = time.monotonic()
        with self._lock:
            if key in self.cooldowns:
                if now < self.cooldowns[key]:
                    return True
                del self.cooldowns[key]
            return False


def smart_api(func):
    @functools.wraps(func)
    async def wrapper(self, *args, **kwargs):
        canonical_key = canonical_api_key(func.__name__)

        if self.smart.is_blocked(canonical_key):
            return False

        fmt = self.smart.get_format(canonical_key)
        if fmt is None:
            return False

        original_target = self.target
        from .formatter import NumberFormatter
        self.target = NumberFormatter.format(original_target, fmt)

        token = current_api_fmt.set(fmt)
        try:
            result = await func(self, *args, **kwargs)
            return result
        finally:
            self.target = original_target
            current_api_fmt.reset(token)
    return wrapper

