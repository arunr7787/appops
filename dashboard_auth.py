"""Password login: each device signs in once.

The password is DASHBOARD_PASSWORD in .env. With no password set, the pages stay
open as before. This Mac (127.0.0.1) never signs in, so restarts and checks keep
working.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs

logger = logging.getLogger(__name__)

TITLE = "AppOps Desk"
COOKIE = "appops_login"                   # cookies ignore the port, so one name per app
ENV_PATH = Path(__file__).resolve().parent / ".env"
COOKIE_AGE = 400 * 24 * 3600            # the longest a browser keeps one
TRIES, LOCKED_FOR = 5, 15 * 60
_LOCAL = {"127.0.0.1", "::1", "testclient"}

_env_cache: tuple[float, str] = (-1.0, "")
_wrong: dict[str, list[float]] = {}


def password() -> str:
    """Read again when .env changes, so no restart is needed."""
    global _env_cache
    try:
        stamp = ENV_PATH.stat().st_mtime
    except OSError:
        return ""
    if stamp != _env_cache[0]:
        value = ""
        for line in ENV_PATH.read_text(encoding="utf-8", errors="replace").splitlines():
            key, found, rest = line.partition("=")
            if found and key.replace("export ", "").strip() == "DASHBOARD_PASSWORD":
                value = rest.strip().strip("\"'")
        _env_cache = (stamp, value)
    return _env_cache[1]


def _sign(secret: str, device: str) -> str:
    return hmac.new(secret.encode(), device.encode(), hashlib.sha256).hexdigest()


def is_open(ip: str, cookies: str) -> bool:
    """No password set, this Mac, or a device that has signed in."""
    secret = password()
    if not secret or ip in _LOCAL:
        return True
    for part in cookies.split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE:
            device, _, sig = value.partition(".")
            if device and hmac.compare_digest(sig.encode(), _sign(secret, device).encode()):
                return True
    return False


def _page(message: str = "") -> bytes:
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in</title><style>
body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
background:#0a0e17;color:#e2e8f0;font:16px -apple-system,sans-serif}}
form{{width:min(320px,88vw);display:flex;flex-direction:column;gap:12px}}
input,button{{font:inherit;padding:12px;border-radius:10px;border:1px solid #334155}}
input{{background:#111827;color:#e2e8f0}}
button{{background:#10b981;color:#06210f;font-weight:700;border:0}}
p{{margin:0;color:#facc15;font-size:14px}}
</style></head><body><form method="post" action="/login">
<b>{TITLE}</b>
<input type="password" name="password" placeholder="Password" autocomplete="current-password" required autofocus>
<button>Sign in</button>{f"<p>{message}</p>" if message else ""}</form></body></html>""".encode()


def _answer(status: int, body: bytes, kind: str = "text/html; charset=utf-8", extra=()):
    return status, [("Content-Type", kind), ("Cache-Control", "no-store"),
                    ("Content-Length", str(len(body))), *extra], body


def refuse(method: str, path: str):
    """What a device that has not signed in gets."""
    if method == "GET" and not path.startswith("/api"):
        return _answer(401, _page())
    return _answer(401, b'{"error":"Sign in first: reload the page"}', "application/json")


def login(ip: str, form: bytes):
    secret = password()
    recent = [t for t in _wrong.get(ip, []) if time.time() - t < LOCKED_FOR]
    if len(recent) >= TRIES:
        return _answer(429, _page("Too many tries. Wait 15 minutes."))
    typed = parse_qs(form.decode("utf-8", "replace")).get("password", [""])[0].strip()
    if not hmac.compare_digest(typed.encode(), secret.encode()):
        _wrong[ip] = recent + [time.time()]
        logger.warning("Wrong password from %s", ip)
        time.sleep(1)
        return _answer(401, _page("Wrong password."))
    _wrong.pop(ip, None)
    device = secrets.token_hex(8)
    cookie = (f"{COOKIE}={device}.{_sign(secret, device)}; Path=/; Max-Age={COOKIE_AGE}; "
              "HttpOnly; SameSite=Lax")
    logger.warning("New device signed in: %s", ip)
    return _answer(303, b"", "text/plain", [("Location", "/"), ("Set-Cookie", cookie)])


class LoginGate:
    """ASGI middleware in front of every page and API call."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        ip = (scope.get("client") or ("", 0))[0]
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        if is_open(ip, headers.get("cookie", "")):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        if scope["method"] == "POST" and scope["path"] == "/login":
            form, more = b"", True
            while more and len(form) <= 4096:
                event = await receive()
                form += event.get("body", b"")
                more = event.get("more_body", False)
            status, head, body = await asyncio.to_thread(login, ip, form)
        else:
            status, head, body = refuse(scope["method"], scope["path"])
        await send({"type": "http.response.start", "status": status,
                    "headers": [(k.lower().encode(), v.encode()) for k, v in head]})
        await send({"type": "http.response.body", "body": body})
