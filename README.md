# 计划 · Plan2Execute

> 极简计划清单 + 右侧 AI 助手：一行文字一条计划，勾选即完成；助手能读当前计划、按指令新增或勾选，还能看截图回答问题。灰色单主题，Vue 3 + Vite + Element Plus 前端，Python 标准库后端，一个进程 + 一个 SQLite 文件即可运行。

在线版：<https://wkeeli.cn/plan/>（需登录）

[![Vue](https://img.shields.io/badge/Vue-3-35495E?logo=vue.js&logoColor=white)](https://vuejs.org/)
[![Vite](https://img.shields.io/badge/Vite-8-646CFF?logo=vite&logoColor=white)](https://vite.dev/)
[![Element Plus](https://img.shields.io/badge/Element_Plus-2.14-409EFF?logo=element&logoColor=white)](https://element-plus.org/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-111111.svg)](LICENSE)

## 截图

| 计划 + 助手 | 移动端（375px） |
| :---: | :---: |
| ![计划](docs/screenshots/plans.png) | ![移动端](docs/screenshots/mobile.png) |

| 登录 |
| :---: |
| ![登录](docs/screenshots/login.png) |

## 功能

- **文本输入**：顶部输入框写一条计划，回车（或点「添加」）立即入库并显示在列表顶部。
- **逐条勾选**：每条计划左侧一个复选框，勾上即完成——文字变灰划线、自动沉到列表末尾；再点一次可取消完成。
- **删除**：每条计划右侧的 `×` 常驻可见（悬停变亮），删除前二次确认。
- **即改即存**：所有改动直接写 SQLite，没有「保存」按钮；刷新、换设备都不丢。
- **AI 助手（右侧）**：
  - 读当前计划回答问题，例如「还有哪些没做完」「总结一下」；
  - 按指令改计划：说「加一条：明天交周报」「把交周报勾掉」「删掉交周报」，助手通过工具调用真正写入（增 / 勾选 / 删除），改完左侧列表自动刷新；删除不可恢复，只有明确说删哪条时才会执行；
  - 支持粘贴 / 拖拽截图提问（走视觉模型，只回答，不改计划）；
  - 对话历史存在 SQLite，刷新后自动恢复。
- **灰色单主题**：`#3a3f47` 底 / `#f2f3f5` 正文，无明暗切换、无彩色色块。
- **单账号登录**：账号密码登录，会话 Cookie `HttpOnly` + `SameSite=Lax`，30 天有效；同一 IP 连续失败 10 次会临时限流。
- **响应式**：桌面左列表右助手，≤960px 自动上下堆叠，375px 宽不横向滚动。

## 设计规范

前端按两份交付包实现：

- **页面整体布局**：页头 `h1` + `.sub`，内容放 `.content`；只有一套灰色配色，颜色只用 `--bg / --fg / --muted / --line / --hover`，无主题切换。
- **交互框（AI 助手）**：`AiChatPanel.vue` 原样接入，Element Plus 的 `--el-*` 变量在 `:root, html.dark` 下映射到同一套灰阶；`html` 保留 `class="dark"`；`api` / `history-api` 按约定的 `FormData` → `{reply, changes}` 契约对接。

视觉细节：细线分隔、留白、无阴影、无网络字体。

## 技术栈

| 层 | 选型 |
| --- | --- |
| 前端 | Vue 3（`<script setup>`）+ Vite 8 + Element Plus 2.14（含 `@element-plus/icons-vue`） |
| 后端 | Python 3.10+ 标准库（`http.server` + `sqlite3` + `urllib`），零第三方依赖 |
| 存储 | SQLite 单文件（`plans` 计划表 + `ai_messages` 对话表） |
| AI | 阿里云百炼 DashScope 的 OpenAI 兼容接口；默认 `qwen3.5-plus`（函数调用更稳），图片走 `qwen3-vl-plus` |
| 部署 | 前端构建产物由 Python 进程托管，systemd + Caddy 反向代理 |

## 目录结构

```text
plan2execute/
├── index.html                # Vite 入口（计划页）
├── login.html                # Vite 入口（登录页）
├── src/
│   ├── main.js               # 挂载计划页 + Element Plus
│   ├── login.js              # 挂载登录页
│   ├── App.vue               # 计划页：左侧列表 + 右侧助手面板
│   ├── LoginApp.vue          # 登录页
│   ├── style.css             # 设计变量、Element Plus 变量映射、页面排版
│   └── components/
│       ├── PlanRow.vue       # 单条计划
│       └── AiChatPanel.vue   # AI 助手面板（来自交互框模板）
├── vite.config.js            # 多页面构建 + 相对路径 base
├── dist/                     # npm run build 产物（后端实际托管这个目录）
├── app.py                    # 后端：页面、登录、计划 CRUD、AI 助手接口
├── tests/test_app.py         # 黑盒测试
├── deploy/
│   ├── DEPLOY.md
│   ├── plan2execute.service
│   └── caddy-plan2execute.conf
├── .env.example
└── LICENSE
```

## 本地运行

```bash
npm install
npm run build

# 配置 AI（不配也能用，只是助手会提示未配置）
export DASHSCOPE_API_KEY=sk-xxx
export AI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1

APP_USERNAME=admin APP_PASSWORD=你的密码 python app.py
# 打开 http://127.0.0.1:8130
```

前端热更新（Vite 会把 `/api`、`/login`、`/logout` 转发给 8130 上的后端）：

```bash
python app.py        # 终端 1
npm run dev          # 终端 2 → http://localhost:5173
```

不设账号变量时用默认 `admin` / `admin123`（仅适合本机调试）。数据默认 `./data/plans.db`。

## 配置

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `APP_USERNAME` | `admin` | 登录账号 |
| `APP_PASSWORD` | `admin123` | 登录密码 |
| `SECRET_KEY` | 每次启动随机 | 会话签名密钥；不固定会导致重启后需要重新登录 |
| `DATA_DIR` | `./data` | SQLite 数据库目录 |
| `APP_TZ` | `Asia/Shanghai` | 时区 |
| `COOKIE_SECURE` | 空 | 置 `1` 时会话 Cookie 加 `Secure`，HTTPS 部署请开启 |
| `HOST` / `PORT` | `0.0.0.0` / `8130` | 监听地址 / 端口 |
| `DASHSCOPE_API_KEY` | 空 | 百炼 API Key；不配时 AI 接口返回 503，其余功能不受影响 |
| `AI_BASE_URL` | DashScope 公网兼容接口 | 专属工作空间等场景可覆盖 |
| `AI_MODEL` | `qwen3.5-plus` | 文本 + 工具调用模型 |
| `AI_VISION_MODEL` | `qwen3-vl-plus` | 截图提问用的视觉模型 |
| `AI_TIMEOUT` | `60` | 调用超时（秒） |

> AI 会把当前计划列表与最近对话发给模型服务商，介意的话不要放敏感内容。

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/login` | 登录：`{"username","password"}`，成功返回 `{"ok":true}` 并种下会话 Cookie |
| `POST` | `/logout` | 退出，清除会话 Cookie |
| `GET` | `/api/plans` | 读取全部计划（未完成在前，同组内新条目在上） |
| `POST` | `/api/plans` | 新增一条计划：`{"text": "写周报"}` |
| `PATCH` | `/api/plans/<id>` | 勾选 / 取消勾选：`{"done": true}` |
| `DELETE` | `/api/plans/<id>` | 删除一条计划 |
| `POST` | `/api/ai/chat` | 助手对话：`FormData`（`message`、`history` JSON、可选 `image`），返回 `{reply, changes:[{label, href}]}` |
| `GET` | `/api/ai/chat/history` | 最近 20 条对话：`{messages:[{role, content}]}` |

除登录/登出外，接口都要求有效会话 Cookie；写操作校验 `Origin` 同源。

## 测试

```bash
npm run build                              # 测试依赖 dist/
python -m unittest discover -s tests -v
```

测试会自己起一个临时服务（随机端口 + 临时数据目录），覆盖登录、鉴权、增删改查、排序、参数校验、构建产物路径、路径穿越、AI 接口的鉴权与未配置分支。

## 部署

完整步骤见 [deploy/DEPLOY.md](deploy/DEPLOY.md)：构建 `dist/` → 同步到 `/opt/plan2execute` → 专用运行用户 + `StateDirectory` 数据目录 + systemd 托管 + Caddy 子路径反代。

## 许可证

[MIT](LICENSE)
