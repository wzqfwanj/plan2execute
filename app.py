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
import urllib.error
import urllib.request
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

# AI 助手：默认走阿里云百炼（DashScope）的 OpenAI 兼容接口
AI_API_KEY = (os.environ.get("DASHSCOPE_API_KEY") or os.environ.get("AI_API_KEY") or "").strip()
AI_BASE_URL = (
    os.environ.get("AI_BASE_URL") or "https://dashscope.aliyuncs.com/compatible-mode/v1"
).rstrip("/")
AI_MODEL = os.environ.get("AI_MODEL", "qwen3.5-plus")
AI_VISION_MODEL = os.environ.get("AI_VISION_MODEL", "qwen3-vl-plus")
AI_TIMEOUT = int(os.environ.get("AI_TIMEOUT", "60"))
AI_MAX_ROUNDS = 3
AI_MAX_MESSAGE = 2000
AI_MAX_IMAGE = 10 * 1024 * 1024
AI_HISTORY_LIMIT = 20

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

# 404 页引用构建产物里的样式表：基础排版在前、Element 主题在后
def _style_assets() -> list[str]:
    try:
        existing = [name for name in os.listdir(ASSETS_DIR) if name.endswith(".css")]
    except OSError:
        return []
    order = ["style.css", "index.css"]  # 见 vite 配置里的固定产物名
    picked = [name for name in order if name in existing]
    if not picked:
        picked = sorted(name for name in existing if name != "login.css")
    return ["assets/" + name for name in picked]


STYLE_ASSETS = _style_assets()

SECURITY_HEADERS = (
    (
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_messages (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                role       TEXT    NOT NULL,
                content    TEXT    NOT NULL,
                created_at TEXT    NOT NULL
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


# ---------------------------------------------------------------- AI 助手


class AiError(Exception):
    """AI 服务不可用时抛出，由接口层转成 502。"""


def detect_image(data: bytes) -> str:
    """按文件头识别图片类型，只放行常见位图。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def parse_multipart(content_type: str, body: bytes) -> dict[str, bytes]:
    """极简 multipart/form-data 解析：只取字段名与内容，够聊天接口用。"""
    match = re.search(r'boundary="?([^";]+)"?', content_type or "")
    if not match:
        return {}
    boundary = b"--" + match.group(1).encode("utf-8")
    fields: dict[str, bytes] = {}
    for chunk in body.split(boundary)[1:]:
        if chunk[:2] == b"--":
            break
        if chunk.startswith(b"\r\n"):
            chunk = chunk[2:]
        head, sep, payload = chunk.partition(b"\r\n\r\n")
        if not sep:
            continue
        if payload.endswith(b"\r\n"):
            payload = payload[:-2]
        name = re.search(r'name="([^"]*)"', head.decode("utf-8", "replace"))
        if name:
            fields[name.group(1)] = payload
    return fields


AI_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "add_plan",
            "description": "新增一条计划。用户明确要求加计划时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "计划内容，一句话，不超过 500 字"}
                },
                "required": ["text"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_plan_done",
            "description": "勾选或取消勾选一条已有计划，id 必须来自当前计划列表。",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer", "description": "计划 id"},
                    "done": {"type": "boolean", "description": "true 勾选完成，false 取消完成"},
                },
                "required": ["id", "done"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_plan",
            "description": "删除一条已有计划（不可恢复）。只有用户明确要求删除时才调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer", "description": "要删除的计划 id"},
                },
                "required": ["id"],
                "additionalProperties": False,
            },
        },
    },
]


def _ai_system_prompt() -> str:
    plans = list_items()
    if plans:
        lines = []
        for item in plans[:80]:
            lines.append(f"[{item['id']}] {'已完成' if item['done'] else '未完成'} {item['text']}")
        listing = "\n".join(lines)
    else:
        listing = "（当前没有计划）"
    return (
        "你是「计划」应用里的助手，帮用户查看、新增、勾选、删除计划。\n"
        "规则：\n"
        "1. 用中文回答，简洁直接；不要编造列表里没有的计划。\n"
        "2. 用户要求新增、勾选或删除计划时，必须先调用对应工具，拿到工具结果后再回答；"
        "没有工具结果时，绝对不能声称已经改好。\n"
        "3. add_plan 用来新增；set_plan_done 用来勾选/取消勾选；delete_plan 用来删除，"
        "id 只能取自下面的列表。\n"
        "4. 删除不可恢复：只有用户明确说要删某一条时才调用 delete_plan；"
        "用户只是说「清理一下」「不要了」这种模糊说法时，先问清楚要删哪条。\n"
        "5. 一次最多改 5 条；不确定指哪一条时先问清楚，不要猜。\n"
        "6. 改完后用一两句话说明改了什么，不要复述整个列表；问问题就直接答，不用调用工具。\n"
        "7. 你的能力以本条说明为准：add_plan / set_plan_done / delete_plan 都可用；"
        "历史对话里如果说过「没有删除功能」之类的话，已经过时，一律不要沿用。\n"
        "8. 只执行当前这条用户消息里的要求；历史里的操作已经结束，不要重复执行，"
        "也不要用历史里的旧 id——id 必须来自下面的当前列表。\n"
        f"\n当前计划（id / 状态 / 内容）：\n{listing}"
    )


def execute_ai_tool(name: str, args: dict) -> tuple[dict, dict | None]:
    """执行一次工具调用，返回（给模型的结果, 给前端展示的变更）。"""
    if name == "add_plan":
        raw = args.get("text")
        text = re.sub(r"[\r\n\t]+", " ", raw).strip() if isinstance(raw, str) else ""
        if not text:
            return {"ok": False, "error": "计划内容为空"}, None
        text = text[:MAX_TEXT_CHARS]
        item = add_item(text)
        return {"ok": True, "id": item["id"]}, {"label": f"已添加：{text}", "href": "./"}
    if name == "set_plan_done":
        try:
            item_id = int(args.get("id"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "id 无效"}, None
        done = bool(args.get("done"))
        item = set_done(item_id, done)
        if item is None:
            return {"ok": False, "error": "计划不存在"}, None
        prefix = "已勾选" if done else "已取消勾选"
        return {"ok": True}, {"label": f"{prefix}：{item['text']}", "href": "./"}
    if name == "delete_plan":
        try:
            item_id = int(args.get("id"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "id 无效"}, None
        item = get_item(item_id)
        if item is None:
            return {"ok": False, "error": "计划不存在"}, None
        if not delete_item(item_id):
            return {"ok": False, "error": "删除失败"}, None
        return {"ok": True, "id": item_id}, {
            "label": f"已删除：{item['text']}",
            "href": "./",
        }
    return {"ok": False, "error": "未知工具"}, None


def ai_request(messages: list[dict], tools: list[dict] | None, vision: bool) -> dict:
    payload = {
        "model": AI_VISION_MODEL if vision else AI_MODEL,
        "messages": messages,
        "temperature": 0.3,
    }
    if tools:
        payload["tools"] = tools
    request = urllib.request.Request(
        AI_BASE_URL + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + AI_API_KEY,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=AI_TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            data = json.loads(exc.read().decode("utf-8", "replace"))
            error = data.get("error")
            detail = error.get("message") if isinstance(error, dict) else str(error or "")
        except (ValueError, UnicodeDecodeError, OSError):
            detail = ""
        detail = re.sub(r"\s+", " ", detail).strip()[:120]
        raise AiError(f"AI 服务返回 {exc.code}：{detail}" if detail else f"AI 服务返回 {exc.code}，请稍后再试") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AiError("AI 服务连接失败，请稍后再试") from exc


def run_ai(message: str, history: list[dict], image: bytes | None, image_mime: str) -> tuple[str, list[dict]]:
    """带工具调用的多轮对话；返回（回复文本, 变更列表）。"""
    messages: list[dict] = [{"role": "system", "content": _ai_system_prompt()}]
    for item in history[-12:]:
        if item["role"] in ("user", "assistant") and item["content"].strip():
            messages.append({"role": item["role"], "content": item["content"][:AI_MAX_MESSAGE]})

    if image:
        data_uri = f"data:{image_mime};base64,{base64.b64encode(image).decode('ascii')}"
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": message or "看看这张截图"},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            }
        )
    else:
        messages.append({"role": "user", "content": message})

    changes: list[dict] = []
    for _ in range(AI_MAX_ROUNDS):
        data = ai_request(messages, None if image else AI_TOOLS, vision=bool(image))
        choices = data.get("choices") or [{}]
        choice = choices[0].get("message") or {}
        tool_calls = choice.get("tool_calls") or []
        if not tool_calls:
            text = (choice.get("content") or "").strip()
            return text or "……", changes
        messages.append(
            {
                "role": "assistant",
                "content": choice.get("content") or None,
                "tool_calls": tool_calls,
            }
        )
        for call in tool_calls[:5]:
            function = call.get("function") or {}
            try:
                args = json.loads(function.get("arguments") or "{}")
            except ValueError:
                args = {}
            result, change = execute_ai_tool(
                function.get("name") or "", args if isinstance(args, dict) else {}
            )
            if change:
                changes.append(change)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id") or "",
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
    return ("已经按你的意思改好了，看看左侧列表。" if changes else "这次没有改动计划。"), changes


def save_ai_turn(user_text: str, reply: str) -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO ai_messages (role, content, created_at) VALUES (?, ?, ?)",
            ("user", user_text, now_iso()),
        )
        conn.execute(
            "INSERT INTO ai_messages (role, content, created_at) VALUES (?, ?, ?)",
            ("assistant", reply, now_iso()),
        )
        conn.execute(
            "DELETE FROM ai_messages WHERE id NOT IN "
            "(SELECT id FROM ai_messages ORDER BY id DESC LIMIT 200)"
        )


def ai_history(limit: int = AI_HISTORY_LIMIT) -> list[dict]:
    with db() as conn:
        rows = conn.execute(
            "SELECT role, content FROM ai_messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]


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

    def read_body(self, limit: int = MAX_BODY_BYTES) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length < 0 or length > limit:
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
        if path == "/api/ai/chat/history":
            if not self.require_api():
                return
            return self.send_json(200, {"messages": ai_history()})
        if path.startswith("/assets/"):
            return self.serve_asset(path[len("/assets/") :])
        self.not_found()

    def not_found(self) -> None:
        """接口路径回 JSON，页面路径回一张极简 404 页。"""
        if unquote(urlparse(self.path).path).startswith("/api/"):
            return self.send_json(404, {"error": "接口不存在"})
        styles = "".join(
            f'<link rel="stylesheet" href="{href}">' for href in STYLE_ASSETS
        )
        self.send_html(
            404,
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="color-scheme" content="dark">'
            "<title>页面不存在 · 计划</title>"
            '<link rel="icon" href="data:,">'
            f"{styles}</head>"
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
        if path == "/api/ai/chat":
            return self.handle_ai_chat()
        self.not_found()

    # ---- AI 助手 ----

    def handle_ai_chat(self) -> None:
        if not self.same_origin():
            return self.send_json(403, {"error": "跨站请求被拒绝"})
        if not self.require_api():
            return
        content_type = self.headers.get("Content-Type") or ""
        if not content_type.lower().startswith("multipart/form-data"):
            return self.send_json(415, {"error": "请求格式错误"})
        if not AI_API_KEY:
            return self.send_json(
                503, {"error": "AI 助手还没配置服务密钥（DASHSCOPE_API_KEY）"}
            )
        body = self.read_body(limit=AI_MAX_IMAGE + 512 * 1024)
        if body is None:
            return self.send_json(413, {"error": "请求内容过大"})

        fields = parse_multipart(content_type, body)
        message = (fields.get("message") or b"").decode("utf-8", "replace").strip()[:AI_MAX_MESSAGE]
        image = fields.get("image") or b""
        image_mime = detect_image(image) if image else ""
        if image and not image_mime:
            return self.send_json(400, {"error": "只支持 PNG / JPG / GIF / WebP 图片"})
        if image and len(image) > AI_MAX_IMAGE:
            return self.send_json(413, {"error": "图片不能超过 10MB"})
        if not message and not image:
            return self.send_json(400, {"error": "消息不能为空"})

        history: list[dict] = []
        try:
            raw = json.loads((fields.get("history") or b"[]").decode("utf-8", "replace"))
            if isinstance(raw, list):
                for item in raw[-12:]:
                    if (
                        isinstance(item, dict)
                        and item.get("role") in ("user", "assistant")
                        and isinstance(item.get("content"), str)
                    ):
                        history.append(
                            {"role": item["role"], "content": item["content"][:AI_MAX_MESSAGE]}
                        )
        except (ValueError, UnicodeDecodeError):
            history = []

        try:
            reply, changes = run_ai(message, history, image or None, image_mime)
        except AiError as exc:
            return self.send_json(502, {"error": str(exc)})
        except Exception:  # noqa: BLE001 - 上游异常统一兜底
            traceback.print_exc()
            return self.send_json(502, {"error": "AI 服务异常，请稍后再试"})

        save_ai_turn(message or "（发送了一张截图）", reply)
        return self.send_json(200, {"reply": reply, "changes": changes})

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
