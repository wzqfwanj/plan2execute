#!/usr/bin/env python3
"""计划 · Plan2Execute —— 极简计划清单：文本输入，每行可勾选完成。

纯 Python 标准库后端（零第三方依赖）+ Vue 3 / Vite 构建产物 + SQLite 存储。

页面
    /                 计划列表（需登录，托管 dist/index.html）
    /login            登录页（托管 dist/login.html）

接口
    POST   /login            登录  {"username": "...", "password": "..."}
    POST   /logout           退出登录
    GET    /api/plans        读取全部计划（未完成在前，新条目在上）
    POST   /api/plans        新增一条计划        {"text": "..."}
    PATCH  /api/plans/<id>   勾选 / 取消勾选      {"done": true|false}
    DELETE /api/plans/<id>   删除一条计划

环境变量
    APP_USERNAME    账号（默认 admin）
    APP_PASSWORD    密码（默认 admin123，仅适合本机调试）
    SECRET_KEY      会话签名密钥（留空则每次启动随机生成，重启后需重新登录）
    DATA_DIR        数据目录（默认 ./data）
    APP_TZ          时区（默认 Asia/Shanghai）
    COOKIE_SECURE   置 1 时会话 Cookie 带 Secure（HTTPS 部署时必须）
    HOST / PORT     监听地址 / 端口（默认 0.0.0.0 / 8130）

用法
    npm run build                    # 先构建前端到 dist/
    python app.py                    # 默认 http://127.0.0.1:8130
    PORT=9000 python app.py          # 指定端口
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# 前端是 Vue 3 + Vite 项目，构建产物在 dist/（npm run build）
DIST_DIR = os.path.join(BASE_DIR, "dist")
ASSETS_DIR = os.path.join(DIST_DIR, "assets")
DATA_DIR = os.path.abspath(os.environ.get("DATA_DIR") or os.path.join(BASE_DIR, "data"))
DB_PATH = os.path.join(DATA_DIR, "plans.db")

APP_USERNAME = os.environ.get("APP_USERNAME", "admin")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "admin123")
SECRET_KEY = os.environ.get("SECRET_KEY", "").strip() or secrets.token_hex(32)
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "") == "1"

SESSION_COOKIE = "p2e_session"
SESSION_TTL = 30 * 24 * 3600  # 30 天
MAX_TEXT_CHARS = 500
MAX_BODY_BYTES = 64 * 1024

# 简单的内存登录限流：同一 IP 10 分钟内失败 10 次则暂时拒绝
_FAILED_LOGINS: dict[str, list[float]] = {}
_LOGIN_WINDOW = 600
_LOGIN_MAX_FAILS = 10
_LOGIN_LOCK = threading.Lock()

ASSET_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
}

# 404 页引用构建产物里的样式表（存在才引用，避免多一次 404）
def _first_asset(ext: str) -> str:
    try:
        for name in sorted(os.listdir(ASSETS_DIR)):
            if name.endswith(ext):
                return "assets/" + name
    except OSError:
        pass
    return ""


STYLE_ASSET = _first_asset(".css")

SECURITY_HEADERS = (
    (
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    ),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
)


# ---------------------------------------------------------------- 时间 / 存储


def _resolve_tz():
    """应用时区；缺少 tzdata 时退回本机时区。"""
    name = os.environ.get("APP_TZ", "Asia/Shanghai")
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - 环境缺时区数据时不应影响服务启动
        return datetime.now().astimezone().tzinfo or timezone.utc


TZ = _resolve_tz()


def now_iso() -> str:
    return datetime.now(TZ).replace(microsecond=0).isoformat()


def db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


@contextmanager
def db():
    """打开连接、提交事务并保证关闭（sqlite3 的 with 只管事务不管关连接）。"""
    conn = db_connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    with db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS plans (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                text       TEXT    NOT NULL,
                done       INTEGER NOT NULL DEFAULT 0,
                created_at TEXT    NOT NULL,
                done_at    TEXT
            )
            """
        )


def row_to_item(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "text": row["text"],
        "done": bool(row["done"]),
        "created_at": row["created_at"],
    }


def list_items() -> list[dict]:
    with db() as conn:
        rows = conn.execute(
            "SELECT id, text, done, created_at FROM plans ORDER BY done ASC, id DESC"
        ).fetchall()
    return [row_to_item(r) for r in rows]


def get_item(item_id: int) -> dict | None:
    with db() as conn:
        row = conn.execute(
            "SELECT id, text, done, created_at FROM plans WHERE id = ?", (item_id,)
        ).fetchone()
    return row_to_item(row) if row else None


def add_item(text: str) -> dict:
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO plans (text, done, created_at) VALUES (?, 0, ?)",
            (text, now_iso()),
        )
        item_id = int(cur.lastrowid or 0)
    return get_item(item_id)  # type: ignore[return-value]


def set_done(item_id: int, done: bool) -> dict | None:
    with db() as conn:
        cur = conn.execute(
            "UPDATE plans SET done = ?, done_at = ? WHERE id = ?",
            (1 if done else 0, now_iso() if done else None, item_id),
        )
        if cur.rowcount == 0:
            return None
    return get_item(item_id)


def delete_item(item_id: int) -> bool:
    with db() as conn:
        cur = conn.execute("DELETE FROM plans WHERE id = ?", (item_id,))
        return cur.rowcount > 0


# ------------------------------------------------------------------ 登录 / 会话


def check_login(username: str, password: str) -> bool:
    ok_user = hmac.compare_digest(username, APP_USERNAME)
    ok_pass = hmac.compare_digest(password, APP_PASSWORD)
    return ok_user and ok_pass


def make_session() -> str:
    payload = json.dumps(
        {"u": APP_USERNAME, "e": int(time.time()) + SESSION_TTL}, separators=(",", ":")
    ).encode("utf-8")
    token = base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")
    return token + "." + hmac.new(SECRET_KEY.encode(), payload, hashlib.sha256).hexdigest()


def read_session(cookie_header: str | None) -> bool:
    """校验会话 Cookie；有效返回 True。"""
    if not cookie_header:
        return False
    try:
        jar = SimpleCookie()
        jar.load(cookie_header)
        morsel = jar.get(SESSION_COOKIE)
        if not morsel or not morsel.value:
            return False
        payload_b64, _, signature = morsel.value.rpartition(".")
        if not payload_b64 or not signature:
            return False
        payload = base64.urlsafe_b64decode(payload_b64 + "=" * (-len(payload_b64) % 4))
        expected = hmac.new(SECRET_KEY.encode(), payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return False
        data = json.loads(payload.decode("utf-8"))
        if not isinstance(data, dict) or data.get("u") != APP_USERNAME:
            return False
        return int(data.get("e", 0)) > time.time()
    except Exception:  # noqa: BLE001 - 任何格式异常都视为未登录
        return False


def _client_key(handler: BaseHTTPRequestHandler) -> str:
    forwarded = (handler.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return forwarded or handler.client_address[0]


def _login_locked(ip: str) -> bool:
    now = time.time()
    with _LOGIN_LOCK:
        fails = [t for t in _FAILED_LOGINS.get(ip, []) if now - t < _LOGIN_WINDOW]
        if fails:
            _FAILED_LOGINS[ip] = fails
        else:
            _FAILED_LOGINS.pop(ip, None)
        return len(fails) >= _LOGIN_MAX_FAILS


def _note_login_fail(ip: str) -> None:
    now = time.time()
    with _LOGIN_LOCK:
        fails = [t for t in _FAILED_LOGINS.get(ip, []) if now - t < _LOGIN_WINDOW]
        fails.append(now)
        _FAILED_LOGINS[ip] = fails


def _clear_login_fails(ip: str) -> None:
    with _LOGIN_LOCK:
        _FAILED_LOGINS.pop(ip, None)


# --------------------------------------------------------------------- HTTP


class Handler(BaseHTTPRequestHandler):
    server_version = "Plan2Execute"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # ---- 基础工具 ----

    def _send(self, code: int, body: bytes, content_type: str, extra: list[tuple[str, str]] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        for name, value in extra or ():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(
        self, code: int, payload: dict, extra: list[tuple[str, str]] | None = None
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = [("Cache-Control", "no-store")]
        headers.extend(extra or ())
        self._send(code, body, "application/json; charset=utf-8", headers)

    def send_html(self, code: int, html: str, extra: list[tuple[str, str]] | None = None) -> None:
        headers = [("Cache-Control", "no-store")]
        headers.extend(extra or ())
        self._send(code, html.encode("utf-8"), "text/html; charset=utf-8", headers)

    def redirect(self, location: str, extra: list[tuple[str, str]] | None = None) -> None:
        headers = [("Location", location), ("Cache-Control", "no-store")]
        headers.extend(extra or ())
        self._send(303, b"", "text/plain; charset=utf-8", headers)

    @staticmethod
    def _read_file(name: str) -> str:
        with open(os.path.join(DIST_DIR, name), encoding="utf-8") as fh:
            return fh.read()

    def serve_page(self, name: str, code: int = 200) -> None:
        try:
            html = self._read_file(name)
        except OSError:
            return self.send_json(500, {"error": "页面缺失，请先执行 npm run build"})
        self.send_html(code, html)

    # ---- 鉴权 ----

    def is_logged_in(self) -> bool:
        return read_session(self.headers.get("Cookie"))

    def require_api(self) -> bool:
        if self.is_logged_in():
            return True
        self.send_json(401, {"error": "未登录"})
        return False

    def same_origin(self) -> bool:
        """对写操作做同源校验，抵御跨站请求伪造。"""
        origin = self.headers.get("Origin")
        if not origin:
            return True  # 同站表单/老浏览器可能不带 Origin
        origin_host = urlparse(origin).netloc.lower()
        host = (self.headers.get("Host") or "").lower()
        forwarded_host = (self.headers.get("X-Forwarded-Host") or "").lower()
        return bool(origin_host) and origin_host in (host, forwarded_host)

    def read_body(self) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length < 0 or length > MAX_BODY_BYTES:
            return None
        return self.rfile.read(length)

    def read_json(self) -> dict | None:
        body = self.read_body()
        if body is None:
            return None
        try:
            data = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def text_from(data: dict) -> str:
        text = data.get("text")
        if not isinstance(text, str):
            return ""
        return re.sub(r"[\r\n\t]+", " ", text).strip()

    # ---- 路由 ----

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        self.dispatch(self._get)

    do_HEAD = do_GET

    def do_POST(self) -> None:  # noqa: N802
        self.dispatch(self._post)

    def do_PATCH(self) -> None:  # noqa: N802
        self.dispatch(self._patch)

    def do_DELETE(self) -> None:  # noqa: N802
        self.dispatch(self._delete)

    def dispatch(self, method) -> None:
        """统一兜底：任何未预料异常都回 500 JSON，而不是直接断连接。"""
        try:
            method()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:  # noqa: BLE001 - 兜底，避免单个请求搞挂线程
            traceback.print_exc()
            try:
                self.send_json(500, {"error": "服务器内部错误"})
            except Exception:  # noqa: BLE001
                pass

    def _get(self) -> None:
        path = unquote(urlparse(self.path).path)
        if path in ("/", "/index.html"):
            if not self.is_logged_in():
                return self.redirect("login")
            return self.serve_page("index.html")
        if path == "/login":
            if self.is_logged_in():
                return self.redirect("./")
            return self.serve_page("login.html")
        if path == "/api/plans":
            if not self.require_api():
                return
            return self.send_json(200, {"items": list_items()})
        if path.startswith("/assets/"):
            return self.serve_asset(path[len("/assets/") :])
        self.not_found()

    def not_found(self) -> None:
        """接口路径回 JSON，页面路径回一张极简 404 页。"""
        if unquote(urlparse(self.path).path).startswith("/api/"):
            return self.send_json(404, {"error": "接口不存在"})
        style = f'<link rel="stylesheet" href="{STYLE_ASSET}">' if STYLE_ASSET else ""
        self.send_html(
            404,
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="color-scheme" content="dark">'
            "<title>页面不存在 · 计划</title>"
            '<link rel="icon" href="data:,">'
            f"{style}</head>"
            '<body><main><header class="head"><div><h1>页面不存在</h1>'
            '<p class="sub">这个地址没有内容。</p></div></header>'
            '<div class="content"><p><a href="./">回到计划</a></p></div></main></body></html>',
        )

    def _post(self) -> None:
        path = unquote(urlparse(self.path).path)
        if path == "/login":
            return self.handle_login()
        if path == "/logout":
            return self.handle_logout()
        if path == "/api/plans":
            if not self.same_origin():
                return self.send_json(403, {"error": "跨站请求被拒绝"})
            if not self.require_api():
                return
            data = self.read_json()
            if data is None:
                return self.send_json(400, {"error": "请求格式错误"})
            text = self.text_from(data)
            if not text:
                return self.send_json(400, {"error": "计划内容不能为空"})
            if len(text) > MAX_TEXT_CHARS:
                return self.send_json(400, {"error": f"计划内容不能超过 {MAX_TEXT_CHARS} 字"})
            return self.send_json(201, {"item": add_item(text)})
        self.not_found()

    def _patch(self) -> None:
        item_id = self.item_id_from_path()
        if item_id is None:
            return self.send_json(404, {"error": "页面不存在"})
        if not self.same_origin():
            return self.send_json(403, {"error": "跨站请求被拒绝"})
        if not self.require_api():
            return
        data = self.read_json()
        if not data or not isinstance(data.get("done"), bool):
            return self.send_json(400, {"error": "请求格式错误"})
        item = set_done(item_id, data["done"])
        if item is None:
            return self.send_json(404, {"error": "计划不存在"})
        return self.send_json(200, {"item": item})

    def _delete(self) -> None:
        item_id = self.item_id_from_path()
        if item_id is None:
            return self.send_json(404, {"error": "页面不存在"})
        if not self.same_origin():
            return self.send_json(403, {"error": "跨站请求被拒绝"})
        if not self.require_api():
            return
        if not delete_item(item_id):
            return self.send_json(404, {"error": "计划不存在"})
        return self.send_json(200, {"ok": True, "id": item_id})

    def item_id_from_path(self) -> int | None:
        path = unquote(urlparse(self.path).path)
        match = re.fullmatch(r"/api/plans/(\d{1,12})", path)
        if not match:
            return None
        item_id = int(match.group(1))
        return item_id if item_id > 0 else None

    # ---- 登录 / 退出 ----

    def handle_login(self) -> None:
        if not self.same_origin():
            return self.send_json(403, {"error": "跨站请求被拒绝"})
        data = self.read_json()
        if data is None:
            return self.send_json(400, {"error": "请求格式错误"})
        username = data.get("username")
        password = data.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            return self.send_json(400, {"error": "请求格式错误"})
        ip = _client_key(self)
        if _login_locked(ip):
            return self.send_json(429, {"error": "密码错误次数过多，请过 10 分钟再试"})
        if not check_login(username.strip(), password):
            _note_login_fail(ip)
            return self.send_json(401, {"error": "账号或密码不对，请重试"})
        _clear_login_fails(ip)
        cookie = (
            f"{SESSION_COOKIE}={make_session()}; Path=/; Max-Age={SESSION_TTL}; "
            f"HttpOnly; SameSite=Lax" + ("; Secure" if COOKIE_SECURE else "")
        )
        return self.send_json(200, {"ok": True}, [("Set-Cookie", cookie)])

    def handle_logout(self) -> None:
        if not self.same_origin():
            return self.send_json(403, {"error": "跨站请求被拒绝"})
        cookie = f"{SESSION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax" + (
            "; Secure" if COOKIE_SECURE else ""
        )
        return self.send_json(200, {"ok": True}, [("Set-Cookie", cookie)])

    # ---- 前端构建产物 ----

    def serve_asset(self, relative: str) -> None:
        relative = relative.replace("\\", "/").lstrip("/")
        root = os.path.realpath(ASSETS_DIR)
        target = os.path.realpath(os.path.join(root, relative))
        if not target.startswith(root + os.sep) or not os.path.isfile(target):
            return self.send_json(404, {"error": "资源不存在"})
        ext = os.path.splitext(target)[1].lower()
        if ext not in ASSET_TYPES:
            return self.send_json(404, {"error": "资源不存在"})
        try:
            with open(target, "rb") as fh:
                body = fh.read()
        except OSError:
            return self.send_json(404, {"error": "资源不存在"})
        self._send(
            200,
            body,
            ASSET_TYPES[ext],
            [("Cache-Control", "no-cache, must-revalidate")],
        )

    # ---- 杂项 ----

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), self.address_string(), fmt % args))

    def version_string(self) -> str:
        # 不暴露 Python 版本
        return self.server_version


class PlanServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> None:
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("PORT", "8130"))
    init_db()
    if not os.path.isfile(os.path.join(DIST_DIR, "index.html")):
        print("警告：dist/index.html 不存在，请先在项目根目录执行 npm install && npm run build", file=sys.stderr)
    server = PlanServer((host, port), Handler)
    print(f"计划 · Plan2Execute 已启动: http://{host}:{port}  数据目录 {DATA_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
