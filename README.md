# 计划 · Plan2Execute

> 极简计划清单：写下一行文字，回车就是一条计划；点一下勾选框即完成。灰色单主题、Vue 3 + Vite 前端，Python 标准库后端，一个进程 + 一个 SQLite 文件即可运行。

在线版：<https://wkeeli.cn/plan/>（需登录）

[![Vue](https://img.shields.io/badge/Vue-3-35495E?logo=vue.js&logoColor=white)](https://vuejs.org/)
[![Vite](https://img.shields.io/badge/Vite-8-646CFF?logo=vite&logoColor=white)](https://vite.dev/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-111111.svg)](LICENSE)

## 截图

| 计划 | 登录 |
| :---: | :---: |
| ![计划](docs/screenshots/plans.png) | ![登录](docs/screenshots/login.png) |

| 移动端（375px） |
| :---: |
| ![移动端](docs/screenshots/mobile.png) |

## 功能

- **文本输入**：顶部输入框写一条计划，回车（或点「添加」）立即入库并显示在列表顶部。
- **逐条勾选**：每条计划左侧一个复选框，勾上即完成——文字变灰划线、自动沉到列表末尾；再点一次可取消完成。
- **删除**：点 `×` 删除，删除前二次确认。
- **即改即存**：所有改动直接写 SQLite，没有「保存」按钮；刷新、换设备都不丢。
- **灰色单主题**：沿用前端规范模板的一套灰色配色（`#3a3f47` 底 / `#f2f3f5` 正文），无明暗切换、无主题按钮。
- **单账号登录**：账号密码登录，会话 Cookie `HttpOnly` + `SameSite=Lax`，30 天有效；同一 IP 连续失败 10 次会临时限流。
- **响应式**：560px 断点，375px 宽不横向滚动。

## 设计规范

前端按「黑白极简页面模板（Vue 3 + Vite）」交付包实现：

- 只有一套灰色主题，颜色只用 `--bg / --fg / --muted / --line / --hover` 五个变量，没有彩色色块
- 不引入 UI 组件库 / CSS 框架 / CDN / 网络字体 / 外链图标，Network 里只有本站请求
- 标题与副标题在页头，页面内容写在 `.content` 内；子组件私有样式用 `<style scoped>`
- 视觉细节：细线分隔、留白、无阴影

## 技术栈

| 层 | 选型 |
| --- | --- |
| 前端 | Vue 3（`<script setup>`）+ Vite 8，单文件组件，无 UI 库 |
| 后端 | Python 3.10+ 标准库（`http.server` + `sqlite3`），零第三方依赖 |
| 存储 | SQLite 单文件（`plans` 表） |
| 部署 | 前端构建产物由 Python 进程托管，systemd + Caddy 反向代理 |

## 目录结构

```text
plan2execute/
├── index.html                # Vite 入口（计划页）
├── login.html                # Vite 入口（登录页）
├── src/
│   ├── main.js               # 挂载计划页
│   ├── login.js              # 挂载登录页
│   ├── App.vue               # 计划页根组件（页头 + 输入框 + 列表）
│   ├── LoginApp.vue          # 登录页根组件
│   ├── style.css             # 设计变量与基础排版（来自前端规范模板）
│   └── components/
│       └── PlanRow.vue       # 单条计划（勾选框 / 文字 / 删除）
├── vite.config.js            # 多页面构建 + 相对路径 base
├── dist/                     # npm run build 产物（后端实际托管这个目录）
├── app.py                    # 后端：页面、登录会话、计划 CRUD API、构建产物托管
├── tests/test_app.py         # 黑盒测试：起真实服务走完整流程
├── deploy/
│   ├── DEPLOY.md             # 部署说明（构建 + systemd + Caddy）
│   ├── plan2execute.service
│   └── caddy-plan2execute.conf
├── .env.example
└── LICENSE
```

## 本地运行

```bash
# 1. 构建前端（首次需要 npm install）
npm install
npm run build

# 2. 起后端
APP_USERNAME=admin APP_PASSWORD=你的密码 python app.py
# 打开 http://127.0.0.1:8130
```

开发前端时可以边改边看（Vite 会把 `/api`、`/login`、`/logout` 转发给 8130 上的后端）：

```bash
python app.py        # 终端 1
npm run dev          # 终端 2 → http://localhost:5173
```

不设环境变量时会用默认账号 `admin` / `admin123`（仅适合本机调试）。
数据默认写入 `./data/plans.db`，可用 `DATA_DIR` 改位置。

## 配置

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `APP_USERNAME` | `admin` | 登录账号 |
| `APP_PASSWORD` | `admin123` | 登录密码 |
| `SECRET_KEY` | 每次启动随机 | 会话签名密钥；不固定会导致重启后需要重新登录 |
| `DATA_DIR` | `./data` | SQLite 数据库目录 |
| `APP_TZ` | `Asia/Shanghai` | 时区（记录创建时间用） |
| `COOKIE_SECURE` | 空 | 置 `1` 时会话 Cookie 加 `Secure`，HTTPS 部署请开启 |
| `HOST` / `PORT` | `0.0.0.0` / `8130` | 监听地址 / 端口 |

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/login` | 登录：`{"username": "...", "password": "..."}`，成功返回 `{"ok": true}` 并种下会话 Cookie |
| `POST` | `/logout` | 退出，清除会话 Cookie |
| `GET` | `/api/plans` | 读取全部计划（未完成在前，同组内新条目在上） |
| `POST` | `/api/plans` | 新增一条计划：`{"text": "写周报"}` |
| `PATCH` | `/api/plans/<id>` | 勾选 / 取消勾选：`{"done": true}` |
| `DELETE` | `/api/plans/<id>` | 删除一条计划 |

除登录/登出外，接口都要求有效会话 Cookie；写操作还会校验 `Origin` 同源。

## 测试

```bash
npm run build                              # 测试依赖 dist/
python -m unittest discover -s tests -v
```

测试会自己起一个临时服务（随机端口 + 临时数据目录），覆盖登录、鉴权、增删改查、排序、参数校验、构建产物路径与路径穿越。

## 部署

完整步骤见 [deploy/DEPLOY.md](deploy/DEPLOY.md)：构建 `dist/` → 上传到 `/opt/plan2execute` → 专用运行用户 + `StateDirectory` 数据目录 + systemd 托管 + Caddy 子路径反代。

## 许可证

[MIT](LICENSE)
