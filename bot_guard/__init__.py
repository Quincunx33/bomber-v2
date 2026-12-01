from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Optional

from .models import ALLOW, BLOCK, CHALLENGE, RATE_LIMIT


@dataclass
class BotGuardResult:
    action: str = ALLOW
    score: float = 0.0
    flagged: bool = False
    rule: Optional[str] = None
    reasons: list[str] = field(default_factory=list)


class InMemoryRateLimiter:
    def __init__(self, limit: int = 120, window_seconds: int = 60):
        self.limit = int(limit)
        self.window_seconds = int(window_seconds)
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> tuple[bool, int, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self.limit:
                retry_after = max(1, int((q[0] + self.window_seconds) - now) + 1)
                return False, 0, retry_after
            q.append(now)
            remaining = max(0, self.limit - len(q))
            return True, remaining, 0

    def snapshot(self, key: str) -> dict[str, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= cutoff:
                q.popleft()
            remaining = max(0, self.limit - len(q))
            return {"limit": self.limit, "remaining": remaining, "used": len(q)}


class BotGuard:
    SUSPICIOUS_UA_SUBSTRINGS = (
        "python-requests",
        "python-urllib",
        "curl/",
        "wget/",
        "scrapy",
        "nikto",
        "sqlmap",
        "go-http-client",
    )

    def __init__(self, mode: str = "shadow", threshold: float = 0.5, **kwargs: Any):
        self.mode = mode
        self.threshold = float(threshold)

    def inspect(
        self,
        headers: dict[str, str],
        client_ip: Optional[str] = None,
        request_context: Any = None,
    ) -> BotGuardResult:
        norm = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        ua = norm.get("user-agent", "").lower()
        score = 0.0
        reasons: list[str] = []
        rule: Optional[str] = None

        if not ua:
            score += 0.45
            reasons.append("missing_user_agent")
        elif any(sub in ua for sub in self.SUSPICIOUS_UA_SUBSTRINGS):
            score += 0.85
            reasons.append("suspicious_automation_ua")
            rule = "suspicious_user_agent"

        if "mozilla" in ua and not norm.get("accept-language"):
            score += 0.25
            reasons.append("missing_accept_language")

        flagged = score >= self.threshold
        if flagged:
            action = BLOCK if self.mode == "enforce" else CHALLENGE
        else:
            action = ALLOW

        result = BotGuardResult(
            action=action,
            score=min(1.0, score),
            flagged=flagged,
            rule=rule,
            reasons=reasons,
        )
        if request_context is not None and hasattr(request_context, "state"):
            request_context.state["bot_guard_result"] = result
        return result


class DDoSProtector:
    def __init__(self, limit: int = 240, window_seconds: int = 60, max_concurrent: int = 128):
        self.rate_limiter = InMemoryRateLimiter(limit=limit, window_seconds=window_seconds)
        self.max_concurrent = int(max_concurrent)
        self._active = 0
        self._lock = threading.Lock()

    def check(self, client_ip: Optional[str], user_agent: str = "") -> tuple[bool, int, str]:
        key = client_ip or "unknown"
        allowed, _, retry = self.rate_limiter.check(key)
        if not allowed:
            return False, retry, "rate_limit"
        return True, 0, ""

    def try_enter(self) -> bool:
        with self._lock:
            if self._active >= self.max_concurrent:
                return False
            self._active += 1
            return True

    def leave(self) -> None:
        with self._lock:
            if self._active > 0:
                self._active -= 1
