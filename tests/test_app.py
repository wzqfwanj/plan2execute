#!/usr/bin/env python3
"""计划 · Plan2Execute 黑盒测试：起一个真实服务进程，走一遍完整用户流程。

前置：先在项目根目录构建前端（npm install && npm run build），再运行

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import re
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
DIST = os.path.join(ROOT, "dist")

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
        if not os.path.isfile(os.path.join(DIST, "index.html")):
            raise RuntimeError("缺少 dist/index.html，请先在项目根目录运行 npm install && npm run build")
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
            DASHSCOPE_API_KEY="",
            AI_API_KEY="",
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
        status, body, _ = self.call(
            opener, "POST", "/login", {"username": USERNAME, "password": PASSWORD}
        )
        self.assertEqual(status, 200, body)

    def call_raw(self, opener, method: str, path: str, data: bytes, content_type: str):
        req = urllib.request.Request(
            self.base + path, data=data, headers={"Content-Type": content_type}, method=method
        )
        try:
            with opener.open(req, timeout=10) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as err:
            return err.code, err.read(), dict(err.headers)

    # ---- 用例 ----

    def test_01_root_redirects_to_login(self) -> None:
        status, body, headers = self.call(self.opener(follow_redirects=False), "GET", "/")
        self.assertEqual(status, 303)
        self.assertEqual(headers.get("Location"), "login")

    def test_02_login_page_is_spa(self) -> None:
        status, body, _ = self.call(self.opener(), "GET", "/login")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn('<div id="app">', html)
        self.assertIn("登录 · 计划", html)

    def test_03_wrong_password(self) -> None:
        status, body, headers = self.call(
            self.opener(), "POST", "/login", {"username": USERNAME, "password": "wrong"}
        )
        self.assertEqual(status, 401)
        self.assertIn("application/json", headers.get("Content-Type", ""))
        self.assertIn("账号或密码不对", json.loads(body)["error"])

    def test_04_api_requires_login(self) -> None:
        status, body, _ = self.call(self.opener(), "GET", "/api/plans")
        self.assertEqual(status, 401)
        self.assertIn("未登录", body.decode("utf-8"))

    def test_05_full_flow(self) -> None:
        opener = self.opener()
        self.login(opener)

        status, body, _ = self.call(opener, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn('<div id="app">', body.decode("utf-8"))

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
        # 按添加顺序排列，新条目追加在尾部
        self.assertEqual([item["text"] for item in items], ["写周报", "跑步 5 公里"])

        status, body, _ = self.call(opener, "PATCH", f"/api/plans/{first['id']}", {"done": True})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["item"]["done"])

        # 勾选不改变位置，仍在原来的顺序里
        status, body, _ = self.call(opener, "GET", "/api/plans")
        items = json.loads(body)["items"]
        self.assertEqual([item["text"] for item in items], ["写周报", "跑步 5 公里"])
        self.assertTrue(items[0]["done"])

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

    def test_07_built_assets_and_traversal(self) -> None:
        opener = self.opener()
        status, body, _ = self.call(opener, "GET", "/login")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        asset_paths = re.findall(r'(?:src|href)="\./(assets/[^"]+)"', html)
        self.assertTrue(asset_paths, "构建产物里找不到 assets 引用")
        for asset in asset_paths:
            status, _, headers = self.call(opener, "GET", "/" + asset)
            self.assertEqual(status, 200, asset)
            if asset.endswith(".js"):
                self.assertIn("javascript", headers.get("Content-Type", ""))
            if asset.endswith(".css"):
                self.assertIn("text/css", headers.get("Content-Type", ""))

        status, _, _ = self.call(opener, "GET", "/assets/../app.py")
        self.assertEqual(status, 404)
        status, _, _ = self.call(opener, "GET", "/assets/%2e%2e/app.py")
        self.assertEqual(status, 404)

    def test_08_logout(self) -> None:
        opener = self.opener()
        self.login(opener)
        status, _, _ = self.call(opener, "GET", "/api/plans")
        self.assertEqual(status, 200)
        status, body, _ = self.call(opener, "POST", "/logout")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])
        status, _, _ = self.call(opener, "GET", "/api/plans")
        self.assertEqual(status, 401)

    def test_12_theme_css_order(self) -> None:
        """Element Plus 的样式必须排在我们的灰色覆盖之前，否则按钮会变回 Element 默认色。"""
        assets = os.path.join(DIST, "assets")
        combined = ""
        for name in os.listdir(assets):
            if name.endswith(".css"):
                combined += open(os.path.join(assets, name), encoding="utf-8").read()
        ours = combined.find("--el-button-bg-color:transparent")
        element = combined.find("--el-button-bg-color:var(--el-fill-color-blank)")
        self.assertNotEqual(ours, -1, "找不到我们的按钮覆盖规则")
        self.assertNotEqual(element, -1, "找不到 Element Plus 的按钮默认变量")
        self.assertGreater(ours, element)

        html = open(os.path.join(DIST, "index.html"), encoding="utf-8").read()
        self.assertLess(html.find("style.css"), html.find("index.css"))

    def test_09_not_found(self) -> None:
        status, body, headers = self.call(self.opener(), "GET", "/nope")
        self.assertEqual(status, 404)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("页面不存在", body.decode("utf-8"))
        status, body, headers = self.call(self.opener(), "GET", "/api/nope")
        self.assertEqual(status, 404)
        self.assertIn("application/json", headers.get("Content-Type", ""))
        self.assertIn("接口不存在", body.decode("utf-8"))

    def test_10_ai_requires_login(self) -> None:
        status, _, _ = self.call(self.opener(), "GET", "/api/ai/chat/history")
        self.assertEqual(status, 401)
        boundary = "----testboundary"
        payload = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"message\"\r\n\r\nhi\r\n"
            f"--{boundary}--\r\n"
        ).encode()
        status, _, _ = self.call_raw(
            self.opener(), "POST", "/api/ai/chat", payload,
            f"multipart/form-data; boundary={boundary}",
        )
        self.assertEqual(status, 401)

    def test_11_ai_without_key(self) -> None:
        opener = self.opener()
        self.login(opener)
        status, body, _ = self.call(opener, "POST", "/api/ai/chat")
        self.assertEqual(status, 415)

        boundary = "----testboundary"
        payload = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"message\"\r\n\r\nhi\r\n"
            f"--{boundary}--\r\n"
        ).encode()
        status, body, _ = self.call_raw(
            opener, "POST", "/api/ai/chat", payload,
            f"multipart/form-data; boundary={boundary}",
        )
        self.assertEqual(status, 503)
        self.assertIn("DASHSCOPE_API_KEY", body.decode("utf-8"))

        status, body, _ = self.call(opener, "GET", "/api/ai/chat/history")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["messages"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
