"""Dashboard password login. Never reads the real .env."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import dashboard_auth as auth  # noqa: E402

LAN = "192.168.178.50"
PASSWORD = "test pass-ü"
GOOD = urlencode({"password": PASSWORD}).encode()


async def app(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"APP"})


async def run(ip, path, method, cookie, body):
    out = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(event):
        out.append(event)

    headers = [(b"cookie", cookie.encode())] if cookie else []
    await auth.LoginGate(app)({"type": "http", "path": path, "method": method,
                               "client": (ip, 1), "headers": headers}, receive, send)
    head = {k.decode(): v.decode() for k, v in out[0].get("headers", [])}
    return out[0]["status"], head, out[-1]["body"]


class LoginTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = Path(tmp.name) / ".env"
        for name, value in (("ENV_PATH", self.env), ("_env_cache", (-1.0, "")), ("_wrong", {})):
            patcher = patch.object(auth, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def set_password(self, value=PASSWORD):
        self.env.write_text(f"DASHBOARD_PASSWORD={value}\n", encoding="utf-8")
        auth._env_cache = (-1.0, "")

    def call(self, ip, path="/", method="GET", cookie="", body=b""):
        return asyncio.run(run(ip, path, method, cookie, body))

    def sign_in(self):
        status, head, _ = self.call(LAN, "/login", "POST", body=GOOD)
        self.assertEqual(303, status)
        return head["set-cookie"].split(";")[0]

    def test_open_without_a_password(self):
        self.assertEqual(200, self.call(LAN)[0])

    def test_this_mac_needs_no_login(self):
        self.set_password()
        self.assertEqual(200, self.call("127.0.0.1")[0])

    def test_new_device_is_asked(self):
        self.set_password()
        status, _, body = self.call(LAN)
        self.assertEqual(401, status)
        self.assertIn(b'name="password"', body)
        self.assertEqual(401, self.call("100.90.1.2")[0])
        self.assertEqual(401, self.call(LAN, "/api/ask", "POST")[0])

    def test_wrong_password_gives_no_cookie(self):
        self.set_password()
        with patch.object(auth.time, "sleep"):
            status, head, _ = self.call(LAN, "/login", "POST", body=b"password=nope")
        self.assertEqual(401, status)
        self.assertNotIn("set-cookie", head)

    def test_signed_in_device_gets_through(self):
        self.set_password()
        cookie = self.sign_in()
        self.assertEqual(200, self.call(LAN, cookie=cookie)[0])
        self.assertEqual(200, self.call("192.168.178.99", cookie=cookie)[0])
        self.assertEqual(401, self.call(LAN, cookie=cookie[:-4] + "0000")[0])
        self.set_password("changed")
        self.assertEqual(401, self.call(LAN, cookie=cookie)[0])

    def test_five_wrong_tries_block(self):
        self.set_password()
        with patch.object(auth.time, "sleep"):
            for _ in range(5):
                self.call(LAN, "/login", "POST", body=b"password=x")
        self.assertEqual(429, self.call(LAN, "/login", "POST", body=GOOD)[0])


if __name__ == "__main__":
    unittest.main()
