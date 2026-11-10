#!/usr/bin/env python3
"""计划 · Plan2Execute 黑盒测试：起一个真实服务进程，走一遍完整用户流程。

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app.py")

USERNAME = "tester"
PASSWORD = "s3cret-test-pass"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class PlanAppTest(unittest.TestCase):
    server: subprocess.Popen | None = None
    base = ""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        port = free_port()
        cls.base = f"http://127.0.0.1:{port}"
        env = dict(os.environ)
        env.update(
            APP_USERNAME=USERNAME,
            APP_PASSWORD=PASSWORD,
            SECRET_KEY="test-secret-key",
            DATA_DIR=cls.tmp.name,
            PORT=str(port),
            HOST="127.0.0.1",
            PYTHONUNBUFFERED="1",
        )
        cls.server = subprocess.Popen(
            [sys.executable, APP],
            cwd=ROOT,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    return
            except OSError:
                if cls.server.poll() is not None:
                    raise RuntimeError(
                        "服务启动失败：" + cls.server.stderr.read().decode("utf-8", "replace")
                    )
                time.sleep(0.1)
        raise RuntimeError("服务未能在 15 秒内启动")

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.server and cls.server.poll() is None:
            cls.server.terminate()
            try:
                cls.server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.server.kill()
        cls.tmp.cleanup()

    # ---- 工具 ----

    def opener(self, *, follow_redirects: bool = True) -> urllib.request.OpenerDirector:
        jar = http.cookiejar.CookieJar()

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
                return None

        handlers = [urllib.request.HTTPCookieProcessor(jar)]
        if not follow_redirects:
            handlers.append(NoRedirect())
        opener = urllib.request.build_opener(*handlers)
        opener.jar = jar  # type: ignore[attr-defined]
        return opener

    def call(self, opener, method: str, path: str, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with opener.open(req, timeout=10) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as err:
            return err.code, err.read(), dict(err.headers)

    def login(self, opener) -> None:
        data = urllib.parse.urlencode({"username": USERNAME, "password": PASSWORD}).encode()
        req = urllib.request.Request(
            self.base + "/login",
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        try:
            opener.open(req, timeout=10).close()
        except urllib.error.HTTPError as err:
            if err.code != 303:
                raise

    # ---- 用例 ----

    def test_01_root_redirects_to_login(self) -> None:
        status, body, headers = self.call(self.opener(follow_redirects=False), "GET", "/")
        self.assertEqual(status, 303)
        self.assertEqual(headers.get("Location"), "login")

    def test_02_login_page(self) -> None:
        status, body, _ = self.call(self.opener(), "GET", "/login")
        self.assertEqual(status, 200)
        self.assertIn("计划", body.decode("utf-8"))

    def test_03_wrong_password(self) -> None:
        opener = self.opener()
        data = urllib.parse.urlencode({"username": USERNAME, "password": "wrong"}).encode()
        req = urllib.request.Request(
            self.base + "/login",
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=10)
        self.assertEqual(ctx.exception.code, 401)
        self.assertIn("账号或密码不对", ctx.exception.read().decode("utf-8"))

    def test_04_api_requires_login(self) -> None:
        status, body, _ = self.call(self.opener(), "GET", "/api/plans")
        self.assertEqual(status, 401)
        self.assertIn("未登录", body.decode("utf-8"))

    def test_05_full_flow(self) -> None:
        opener = self.opener()
        self.login(opener)

        status, body, _ = self.call(opener, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("写一条计划", body.decode("utf-8"))

        status, body, _ = self.call(opener, "POST", "/api/plans", {"text": "写周报"})
        self.assertEqual(status, 201)
        first = json.loads(body)["item"]
        self.assertEqual(first["text"], "写周报")
        self.assertFalse(first["done"])

        status, body, _ = self.call(opener, "POST", "/api/plans", {"text": "跑步 5 公里"})
        self.assertEqual(status, 201)
        second = json.loads(body)["item"]

        status, body, _ = self.call(opener, "GET", "/api/plans")
        items = json.loads(body)["items"]
        self.assertEqual([item["text"] for item in items], ["跑步 5 公里", "写周报"])

        status, body, _ = self.call(opener, "PATCH", f"/api/plans/{first['id']}", {"done": True})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["item"]["done"])

        # 已完成的沉到列表末尾，未完成在前
        status, body, _ = self.call(opener, "GET", "/api/plans")
        items = json.loads(body)["items"]
        self.assertEqual([item["text"] for item in items], ["跑步 5 公里", "写周报"])
        self.assertTrue(items[-1]["done"])

        status, _, _ = self.call(opener, "DELETE", f"/api/plans/{second['id']}")
        self.assertEqual(status, 200)
        status, body, _ = self.call(opener, "GET", "/api/plans")
        self.assertEqual(len(json.loads(body)["items"]), 1)

        status, _, _ = self.call(opener, "DELETE", f"/api/plans/{first['id']}")
        self.assertEqual(status, 200)
        status, body, _ = self.call(opener, "GET", "/api/plans")
        self.assertEqual(json.loads(body)["items"], [])

    def test_06_validation(self) -> None:
        opener = self.opener()
        self.login(opener)
        status, body, _ = self.call(opener, "POST", "/api/plans", {"text": "   "})
        self.assertEqual(status, 400)
        status, body, _ = self.call(opener, "POST", "/api/plans", {"text": "x" * 501})
        self.assertEqual(status, 400)
        status, _, _ = self.call(opener, "PATCH", "/api/plans/99999", {"done": True})
        self.assertEqual(status, 404)
        status, _, _ = self.call(opener, "DELETE", "/api/plans/99999")
        self.assertEqual(status, 404)

    def test_07_static_and_traversal(self) -> None:
        opener = self.opener()
        status, body, headers = self.call(opener, "GET", "/static/style.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers.get("Content-Type", ""))
        status, _, _ = self.call(opener, "GET", "/static/../app.py")
        self.assertEqual(status, 404)
        status, _, _ = self.call(opener, "GET", "/static/%2e%2e/app.py")
        self.assertEqual(status, 404)

    def test_09_not_found(self) -> None:
        status, body, headers = self.call(self.opener(), "GET", "/nope")
        self.assertEqual(status, 404)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("页面不存在", body.decode("utf-8"))
        status, body, headers = self.call(self.opener(), "GET", "/api/nope")
        self.assertEqual(status, 404)
        self.assertIn("application/json", headers.get("Content-Type", ""))
        self.assertIn("接口不存在", body.decode("utf-8"))

    def test_08_logout(self) -> None:
        opener = self.opener()
        self.login(opener)
        status, _, _ = self.call(opener, "GET", "/api/plans")
        self.assertEqual(status, 200)
        req = urllib.request.Request(self.base + "/logout", data=b"", method="POST")
        try:
            opener.open(req, timeout=10).close()
        except urllib.error.HTTPError as err:
            self.assertEqual(err.code, 303)
        status, _, _ = self.call(opener, "GET", "/api/plans")
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main(verbosity=2)
