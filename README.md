# 计划 · Plan2Execute

> 极简计划清单：写下一行文字，回车就是一条计划；点一下勾选框即完成。黑白明暗双主题，原生 HTML/CSS/JS 前端 + Python 标准库后端，无框架、无构建步骤、无第三方依赖。

在线版：<https://wkeeli.cn/plan/>（需登录）

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-111111.svg)](LICENSE)
[![No Build](https://img.shields.io/badge/build-none-111111.svg)](.)

## 截图

| 计划 · 浅色 | 计划 · 深色 |
| :---: | :---: |
| ![计划 · 浅色](docs/screenshots/plans-light.png) | ![计划 · 深色](docs/screenshots/plans-dark.png) |

| 登录 · 浅色 | 移动端 |
| :---: | :---: |
| ![登录](docs/screenshots/login.png) | ![移动端](docs/screenshots/mobile.png) |

## 功能

- **文本输入**：顶部输入框写一条计划，回车（或点「添加」）立即入库并显示在列表顶部。
- **逐条勾选**：每条计划左侧一个复选框，勾上即完成——文字变灰划线、自动沉到列表末尾；再点一次可取消完成。
- **删除**：鼠标悬停（手机上直接可见）点 `×` 删除，删除前二次确认。
- **即改即存**：所有改动直接写 SQLite，没有「保存」按钮；刷新、换设备都不丢。
- **黑白双主题**：首次访问跟随系统深浅色，右上角 `◐` 手动切换并记住选择；全站纯黑白配色。
- **单账号登录**：账号密码登录，会话 Cookie `HttpOnly` + `SameSite=Lax`，30 天有效；同一 IP 连续失败 10 次会临时限流。
- **极简实现**：约 460 行 Python + 约 600 行前端代码，零第三方依赖、零构建步骤，一个进程 + 一个 SQLite 文件即可跑。
- **响应式**：桌面与手机都能用，无 JS 框架。

## 技术栈

| 层 | 选型 |
| --- | --- |
| 后端 | Python 3.10+ 标准库（`http.server` + `sqlite3`），零第三方依赖 |
| 前端 | 原生 HTML / CSS / JavaScript，无框架、无构建 |
| 存储 | SQLite 单文件（`plans` 表） |
| 部署 | systemd + Caddy 反向代理（见 [deploy/DEPLOY.md](deploy/DEPLOY.md)） |

## 目录结构

```text
plan2execute/
├── app.py                     # 后端单文件：页面、登录会话、计划 CRUD API、静态资源
├── index.html                 # 计划列表页
├── login.html                 # 登录页
├── static/
│   ├── style.css              # 黑白双主题样式
│   ├── app.js                 # 列表渲染与接口调用
│   ├── theme.js               # 主题初始化 / 切换（避免首屏闪色）
│   └── favicon.svg
├── tests/test_app.py          # 黑盒测试：起真实服务走完整流程
├── deploy/
│   ├── DEPLOY.md              # 部署说明（systemd + Caddy）
│   ├── plan2execute.service
│   └── caddy-plan2execute.conf
├── .env.example
└── LICENSE
```

## 本地运行

```bash
APP_USERNAME=admin APP_PASSWORD=你的密码 python app.py
# 打开 http://127.0.0.1:8130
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
| `GET` | `/api/plans` | 读取全部计划（未完成在前，同组内新条目在上） |
| `POST` | `/api/plans` | 新增一条计划：`{"text": "写周报"}` |
| `PATCH` | `/api/plans/<id>` | 勾选 / 取消勾选：`{"done": true}` |
| `DELETE` | `/api/plans/<id>` | 删除一条计划 |

除登录/登出外，接口都要求有效会话 Cookie；写操作还会校验 `Origin` 同源。

## 测试

```bash
python -m unittest discover -s tests -v
```

测试会自己起一个临时服务（随机端口 + 临时数据目录），覆盖登录、鉴权、增删改查、排序、参数校验与静态资源路径穿越。

## 部署

完整步骤见 [deploy/DEPLOY.md](deploy/DEPLOY.md)：`/opt/plan2execute` + 专用运行用户 + `StateDirectory` 数据目录 + systemd 托管 + Caddy 子路径反代。

## 许可证

[MIT](LICENSE)
