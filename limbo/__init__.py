from __future__ import annotations

import hashlib
import hmac
import http.server
import json
import os
import re
import secrets
import sqlite3
import threading
import urllib.parse
from contextlib import contextmanager
from http.cookies import SimpleCookie
from typing import Any, Callable, Optional


class HTTPError(Exception):
    def __init__(self, status: int = 400, message: str = "HTTP Error"):
        super().__init__(message)
        self.status = status
        self.message = message


class Request:
    def __init__(
        self,
        method: str,
        path: str,
        headers: Optional[dict[str, str]] = None,
        body: bytes = b"",
        client: Optional[tuple[str, int]] = None,
        cookies: Optional[dict[str, str]] = None,
    ):
        self.method = method.upper()
        parsed = urllib.parse.urlsplit(path)
        self.path = parsed.path or "/"
        self.query = urllib.parse.parse_qs(parsed.query)
        self.headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        self.body = body if isinstance(body, (bytes, bytearray)) else str(body or "").encode("utf-8")
        self.client = client or ("127.0.0.1", 0)
        self.state: dict[str, Any] = {}
        self.path_params: dict[str, str] = {}

        parsed_cookies: dict[str, str] = {}
        cookie_hdr = self.headers.get("cookie", "")
        if cookie_hdr:
            sc = SimpleCookie()
            try:
                sc.load(cookie_hdr)
                for k, m in sc.items():
                    parsed_cookies[k] = m.value
            except Exception:
                for part in cookie_hdr.split(";"):
                    if "=" in part:
                        ck, cv = part.strip().split("=", 1)
                        parsed_cookies[ck.strip()] = cv.strip()
        if cookies:
            parsed_cookies.update(cookies)
        self._cookies = parsed_cookies

        self.json: Any = {}
        if self.body:
            try:
                self.json = json.loads(self.body.decode("utf-8", errors="ignore"))
            except Exception:
                self.json = {}

    def header(self, name: str, default: str = "") -> str:
        return self.headers.get(name.lower(), default)

    def cookie(self, name: str, default: Optional[str] = None) -> Optional[str]:
        return self._cookies.get(name, default)


class Response:
    def __init__(self, body: bytes | str = b"", status: int = 200, headers: Optional[dict[str, str]] = None):
        self.body = body if isinstance(body, bytes) else str(body).encode("utf-8")
        self.status = int(status)
        self.headers: dict[str, str] = dict(headers or {"Content-Type": "text/html; charset=utf-8"})
        self.cookies: list[str] = []

    def set_header(self, name: str, value: str) -> None:
        existing = next((k for k in self.headers if k.lower() == name.lower()), None)
        if existing is not None:
            del self.headers[existing]
        self.headers[name] = value

    def get_header(self, name: str, default: Optional[str] = None) -> Optional[str]:
        for k, v in self.headers.items():
            if k.lower() == name.lower():
                return v
        return default

    @classmethod
    def json(cls, data: Any, status: int = 200, headers: Optional[dict[str, str]] = None) -> "Response":
        h = dict(headers or {})
        h["Content-Type"] = "application/json; charset=utf-8"
        return cls(json.dumps(data, ensure_ascii=False).encode("utf-8"), status, h)

    @classmethod
    def text(cls, text: str, status: int = 200, headers: Optional[dict[str, str]] = None) -> "Response":
        h = dict(headers or {})
        h["Content-Type"] = "text/plain; charset=utf-8"
        return cls(text.encode("utf-8"), status, h)

    @classmethod
    def html(cls, content: str, status: int = 200, headers: Optional[dict[str, str]] = None) -> "Response":
        h = dict(headers or {})
        h["Content-Type"] = "text/html; charset=utf-8"
        return cls(content.encode("utf-8"), status, h)

    def set_cookie(
        self,
        name: str,
        value: str,
        max_age: Optional[int] = None,
        path: str = "/",
        httponly: bool = False,
        samesite: Optional[str] = None,
        secure: bool = False,
        partitioned: bool = False,
    ) -> None:
        parts = [f"{name}={value}"]
        if path:
            parts.append(f"Path={path}")
        if max_age is not None:
            parts.append(f"Max-Age={int(max_age)}")
        if httponly:
            parts.append("HttpOnly")
        if samesite:
            parts.append(f"SameSite={samesite}")
        if secure:
            parts.append("Secure")
        if partitioned:
            parts.append("Partitioned")
        self.cookies.append("; ".join(parts))


class Database:
    def __init__(self, db_path: str = ":memory:"):
        self.db_path = db_path
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        if db_path != ":memory:":
            try:
                self.conn.execute("PRAGMA journal_mode=WAL;")
                self.conn.execute("PRAGMA busy_timeout=5000;")
            except Exception:
                pass

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.cursor()
            cur.execute(sql, params)
            if not self.conn.in_transaction:
                self.conn.commit()
            return cur

    @contextmanager
    def transaction(self):
        with self._lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    def close(self) -> None:
        with self._lock:
            self.conn.close()


class Limbo:
    def __init__(self, name: str = "limbo", max_body_bytes: int = 256 * 1024):
        self.name = name
        self.max_body_bytes = max_body_bytes
        self._routes: list[tuple[str, re.Pattern[str], Callable[..., Any]]] = []
        self._middlewares: list[Callable[[Request, Callable[[Request], Response]], Response]] = []

    def _add_route(self, method: str, path: str, handler: Callable[..., Any]) -> Callable[..., Any]:
        # Support {param} and <int:param> / <param>
        regex_str = "^" + re.sub(
            r"\{([A-Za-z_][A-Za-z0-9_]*)\}|<(?:int:)?([A-Za-z_][A-Za-z0-9_]*)>",
            lambda m: f"(?P<{m.group(1) or m.group(2)}>[^/]+)",
            path,
        ) + "$"
        self._routes.append((method.upper(), re.compile(regex_str), handler))
        return handler

    def get(self, path: str):
        def decorator(func):
            return self._add_route("GET", path, func)
        return decorator

    def post(self, path: str):
        def decorator(func):
            return self._add_route("POST", path, func)
        return decorator

    def patch(self, path: str):
        def decorator(func):
            return self._add_route("PATCH", path, func)
        return decorator

    def delete(self, path: str):
        def decorator(func):
            return self._add_route("DELETE", path, func)
        return decorator

    def middleware(self, func):
        self._middlewares.append(func)
        return func

    def html(self, content: str, status: int = 200) -> Response:
        return Response.html(content, status)

    def file(self, path: str) -> Response:
        try:
            with open(path, "rb") as f:
                content = f.read()
            if path.endswith(".html"):
                ctype = "text/html; charset=utf-8"
            elif path.endswith(".js"):
                ctype = "application/javascript; charset=utf-8"
            elif path.endswith(".css"):
                ctype = "text/css; charset=utf-8"
            elif path.endswith(".json"):
                ctype = "application/json; charset=utf-8"
            else:
                ctype = "application/octet-stream"
            return Response(content, 200, {"Content-Type": ctype})
        except Exception:
            return Response.text("Not Found", 404)

    def _invoke_route(self, request: Request) -> Response:
        for method, pattern, handler in self._routes:
            if method != request.method:
                continue
            match = pattern.match(request.path)
            if match:
                request.path_params = match.groupdict()
                try:
                    if request.path_params:
                        try:
                            res = handler(request, **request.path_params)
                        except TypeError:
                            res = handler(request)
                    else:
                        res = handler(request)
                except HTTPError as err:
                    return Response.json({"success": False, "error": err.message, "message": err.message}, err.status)
                except Exception as exc:
                    return Response.json({"success": False, "error": str(exc)}, 500)

                if isinstance(res, Response):
                    return res
                if isinstance(res, (dict, list)):
                    return Response.json(res)
                if isinstance(res, str):
                    return Response.text(res)
                return Response(str(res).encode("utf-8"))
        return Response.text("Not Found", 404)

    def dispatch(self, request: Request) -> Response:
        chain: Callable[[Request], Response] = self._invoke_route
        for mw in reversed(self._middlewares):
            next_fn = chain
            chain = (lambda m, nxt: lambda req: m(req, nxt))(mw, next_fn)
        return chain(request)

    def run(self, host: str = "0.0.0.0", port: int = 3000) -> None:
        limbo_app = self

        class ThreadingHTTPServer(http.server.ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        class Handler(http.server.BaseHTTPRequestHandler):
            def _handle(self, method: str) -> None:
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length > limbo_app.max_body_bytes:
                    self.send_response(413)
                    self.end_headers()
                    self.wfile.write(b"Payload Too Large")
                    return
                body = self.rfile.read(length) if length > 0 else b""
                req = Request(method, self.path, dict(self.headers), body, self.client_address)
                res = limbo_app.dispatch(req)
                self.send_response(res.status)
                for k, v in res.headers.items():
                    self.send_header(k, v)
                for cookie in res.cookies:
                    self.send_header("Set-Cookie", cookie)
                self.end_headers()
                self.wfile.write(res.body)

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

            def do_PATCH(self):
                self._handle("PATCH")

            def do_DELETE(self):
                self._handle("DELETE")

            def do_OPTIONS(self):
                self.send_response(204)
                self.end_headers()

            def log_message(self, format, *args):
                return

        server = ThreadingHTTPServer((host, port), Handler)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, hashed: str) -> bool:
    try:
        algo, salt, digest = hashed.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
        return hmac.compare_digest(dk.hex(), digest)
    except Exception:
        return False


class SessionStore:
    pass


class SessionBackend:
    pass


class RouteGroup:
    pass


def authenticate(*args, **kwargs):
    def decorator(func):
        return func
    return decorator


def csrf_protect(func):
    return func


def session_middleware(func):
    return func
