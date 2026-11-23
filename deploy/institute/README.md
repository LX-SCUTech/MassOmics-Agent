# 所内访问

当前对外网站的工作目录是 `/data3/chenyihang/MOA_complete`。网页代码、注册登录和账号库已从测试目录同步过来。会话里的原始数据仍放在测试目录的 `inputspace` / `outputspace`，`MOA_complete` 里用同名符号链接指过去。

Python 使用已有的 conda 环境 `MOA`（Python 3.10、R 4.4.3、xcms 可用）。服务进程的密钥来自 `~/.config/moa/env`，不读取师兄目录里的 `.env`。

## 网络

- 应用只监听 Unix 套接字 `~/.config/moa/web.sock`。Uvicorn 会把套接字本身设成 666，父目录 `~/.config/moa` 是 700，同机其他账号进不了这个目录，也就连不上套接字，不能绕过反代。
- 用户态 Nginx 监听 `192.168.10.99:5580` 和 `127.0.0.1:5580`。系统 Nginx 已占用 80 端口，当前账号没有 sudo，不能改 `/etc/nginx`。管理员已放行 5580，不再使用 8088。
- Nginx 不再按来源网段拒绝。能连上 5580 的人会先看到登录页。账号是从测试目录迁过来的，也可以在登录页注册。
- 本机防火墙的 5580 已由管理员放行。`firewall-institute.sh` 仍只处理这个端口上带 `MassAgent-5580` 注释的规则，平时不必再运行。网页本身还按 `site.conf` 的 `ALLOW_CIDRS` 限制来源。
- 网页和反代由 `deploy/institute/run_persistent.sh` 拉起，不挂在本次终端会话上。注销后进程还在。开机由当前用户的 crontab `@reboot` 再拉起。每日备份仍是用户级 timer，需要本账号登录过一次，或管理员执行 `sudo loginctl enable-linger chenyihang` 后才会在未登录时也触发。
- 所内访问地址是 `http://192.168.10.99:5580/`。打不开且 Nginx 日志里没有对方地址，是防火墙没有把 5580 转到这台机器。不需要管理员时，用 SSH 把本机 5580 转到服务器的 `127.0.0.1:5580`，浏览器打开 `http://127.0.0.1:5580/`。

访问地址：`http://192.168.10.99:5580/`。未登录会转到 `/login`。

## 密钥与数据

- `LLM_API_KEY` 只在 `~/.config/moa/env`。用的是本仓库 `.env` 末尾被注释的 DeepSeek 密钥，Base URL 为 `https://api.deepseek.com/v1`，模型 `deepseek-chat`。这把密钥不能配 DashScope 的地址。
- 账号 `luxiang` 对 `MOA_complete` 和测试目录的源码、`.env`、`inputspace`、`outputspace`、`web_frontend/data`，以及 `MOA_complete` 的 `runtime`、`workspace`、`~/.config/moa` 有读写 ACL。目录属主仍是 `chenyihang`。
- 每天 03:20 备份到 `~/.local/share/moa-institute-backup/`。家目录剩余空间低于 30 GiB 时只备份会话库。

## 共用方式

对外网站使用 `MOA_complete/web_frontend/data` 里按账号分开的对话库。每个账号登录后只看到自己的会话。

## 启停

```bash
bash deploy/institute/run_persistent.sh status
bash deploy/institute/run_persistent.sh stop
bash deploy/institute/run_persistent.sh start
```

日志：`~/.config/moa/web.log`、`~/.config/moa/nginx/error.log`。

同一套部署文件在 `/data3/chenyihang/MOA_complete/deploy/institute/` 有一份副本。改完本仓库后执行：

```bash
bash deploy/institute/sync_deploy.sh
```

改 `site.conf` 后重新运行：

```bash
python3 deploy/institute/install_user_service.py
```
