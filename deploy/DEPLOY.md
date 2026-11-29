# 部署说明

目标形态：前端用 Vite 构建成 `dist/`，由 Python 标准库进程同时托管页面与接口；
应用跑在一台 Linux 主机（下文称 **应用机**）的 `8130` 端口，由 systemd 托管；
Caddy 跑在另一台带公网域名的主机（下文称 **网关机**）上，把 `https://<域名>/plan/` 反代到应用机。

## 0. 前置条件

- 应用机：Linux（已在 Ubuntu 24.04 验证）、`python3` ≥ 3.10。
- 构建机（本地或 CI）：Node.js ≥ 20.19（Vite 8 要求）。
- 网关机：Caddy 2.7+，已有可用的 HTTPS 站点块（如 `wkeeli.cn { ... }`）。
- 应用机 8130 端口对网关机可达（本项目的部署中应用机有公网 IP，Caddy 直连 `<ip>:8130`）。

## 1. 构建前端

在项目根目录：

```bash
npm install      # 首次
npm run build    # 产物输出到 dist/
```

`dist/` 里是 `index.html`、`login.html` 和 `assets/*.js|css`；
Vite 配置了相对路径 `base: "./"`，因此可以直接部署到 `/plan/` 这样的子路径。

## 2. 应用机：建专用用户与代码目录

```bash
# 专用运行用户（不能登录，不共享给其他服务）
sudo useradd --system --home /opt/plan2execute --shell /usr/sbin/nologin plan2execute

# 同步代码（含 dist/；不含 node_modules/）
sudo mkdir -p /opt/plan2execute
sudo rsync -a --delete --exclude node_modules ./ /opt/plan2execute/
sudo chown -R plan2execute:plan2execute /opt/plan2execute
sudo chmod -R go-w /opt/plan2execute
```

如果服务器上没有 `rsync`，也可以用打包上传：

```bash
tar czf plan2execute.tgz --exclude node_modules --exclude .git .
scp plan2execute.tgz dev:/tmp/
ssh dev 'sudo rm -rf /opt/plan2execute/* && sudo tar xzf /tmp/plan2execute.tgz -C /opt/plan2execute'
```

## 3. 应用机：写环境变量文件

```bash
sudo tee /etc/plan2execute.env >/dev/null <<'EOF'
APP_USERNAME=admin
APP_PASSWORD=把这里换成随机长口令
SECRET_KEY=把这里换成64位十六进制
DATA_DIR=/var/lib/plan2execute
APP_TZ=Asia/Shanghai
COOKIE_SECURE=1
PORT=8130
DASHSCOPE_API_KEY=sk-把这里换成百炼的Key
AI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
AI_MODEL=qwen3.5-plus
AI_VISION_MODEL=qwen3-vl-plus
EOF
sudo chmod 600 /etc/plan2execute.env
sudo chown root:root /etc/plan2execute.env
```

AI 部分说明：

- 不填 `DASHSCOPE_API_KEY` 也能部署，助手会提示「未配置服务密钥」，计划功能不受影响。
- 用百炼**专属工作空间**时，`AI_BASE_URL` 填 `https://<workspace>.maas.aliyuncs.com/compatible-mode/v1`（可在控制台的工作空间详情里看到）。
- 应用机需要能访问 `dashscope.aliyuncs.com`（或你的专属域名）；国内机器一般直连即可。
- 模型可用 `AI_MODEL` / `AI_VISION_MODEL` 换，要求支持 OpenAI 兼容的函数调用（推荐 `qwen3.5-plus`；`qwen-plus` 也能用但偶尔不触发工具调用）。

生成口令的推荐做法：

```bash
# 密码
openssl rand -base64 24
# 会话密钥
python3 -c "import secrets; print(secrets.token_hex(32))"
```

> `COOKIE_SECURE=1` 要求浏览器走 HTTPS 访问，否则登录 Cookie 不会保存。
> 若先用 HTTP 调试（比如直连 `http://<ip>:8130`），先改成 `0`，配好 HTTPS 后再改回 `1`。

## 4. 应用机：安装 systemd 服务

```bash
sudo cp /opt/plan2execute/deploy/plan2execute.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now plan2execute
sudo systemctl status plan2execute --no-pager
```

服务会自动创建数据目录 `/var/lib/plan2execute`（权限 700，属主 `plan2execute`），
数据库为其中的 `plans.db`。

本机先验证一下：

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8130/     # 期望 303
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8130/login # 期望 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8130/assets/index.js # 期望 200
```

## 5. 网关机：加 Caddy 路由

编辑站点配置文件（如 `/etc/caddy/Caddyfile`），在 `wkeeli.cn { ... }` 块内、
兜底的 `reverse_proxy localhost:5000` **之前**插入：

```caddyfile
redir /plan /plan/ 308
handle_path /plan/* {
	reverse_proxy http://<应用机IP>:8130 {
		header_up X-Forwarded-Prefix /plan
	}
}
```

改完先备份、再校验、最后热加载：

```bash
sudo cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak-$(date +%Y%m%d-%H%M%S)
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy
```

## 6. 线上验证

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://<域名>/plan/       # 303 到 /plan/login
curl -s -o /dev/null -w '%{http_code}\n' https://<域名>/plan/login  # 200
```

浏览器打开 `https://<域名>/plan/`，用第 3 步的账号密码登录；
添加一条计划 → 勾选 → 刷新页面，数据应当还在。

## 7. 日志与排错

```bash
sudo journalctl -u plan2execute -n 100 --no-pager   # 应用日志
sudo journalctl -u caddy -n 100 --no-pager          # 网关日志
sudo systemctl restart plan2execute
```

常见问题：

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 页面样式/脚本 404 | 网关用了 `handle` 而不是 `handle_path`，前缀没去掉 | 改成 `handle_path /plan/*` |
| 页面空白，控制台报 404 | 部署时漏了 `dist/` | 重新构建并同步 `dist/` 目录 |
| 登录后立刻又回登录页 | 走 HTTP 但 `COOKIE_SECURE=1` | 改用 HTTPS，或临时把 `COOKIE_SECURE` 设为 `0` |
| 登录后刷新又掉登录 | 每次重启 `SECRET_KEY` 都变 | 在 `/etc/plan2execute.env` 固定 `SECRET_KEY` |
| 502 / connection refused | 应用没起来或端口不对 | `systemctl status plan2execute`、确认 `PORT` 与 Caddy 一致 |
| 500 且日志有 `unable to open database file` | 数据目录权限不对 | `ls -ld /var/lib/plan2execute`，应为 `plan2execute:plan2execute 700` |
| 助手回复「还没配置服务密钥」 | 环境文件缺 `DASHSCOPE_API_KEY` | 补上 Key 后 `systemctl restart plan2execute` |
| 助手报 502 / 连接失败 | Key 或 `AI_BASE_URL` 不对、模型名不可用、出网不通 | 看 `journalctl -u plan2execute`；先 `curl` 一下 `$AI_BASE_URL/models` |
| 助手能聊但不能改计划 | 模型不支持函数调用，或模型不按约定调用工具 | 换成 `qwen3.5-plus` 这类 tools 支持稳定的模型 |

## 8. 升级

```bash
# 本地重新构建
npm run build

# 同步到应用机并重启
rsync -a --delete --exclude node_modules ./ dev:/opt/plan2execute/
ssh dev 'sudo systemctl restart plan2execute'
```

## 9. 备份

数据只有 SQLite 一个文件，用 SQLite 自带的在线备份最稳（不停机）：

```bash
sudo -u plan2execute python3 - <<'PY'
import sqlite3
src = sqlite3.connect("/var/lib/plan2execute/plans.db")
dst = sqlite3.connect("/var/lib/plan2execute/backup-plans.db")
with dst:
    src.backup(dst)
src.close(); dst.close()
PY
```

把 `backup-plans.db` 拷走即可；恢复时替换 `plans.db` 后 `systemctl restart plan2execute`。
