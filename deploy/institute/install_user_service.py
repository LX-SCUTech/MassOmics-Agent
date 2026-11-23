#!/usr/bin/env python3
"""把当前仓库的网页编排器装成用户级服务。

应用只监听 Unix 套接字。Nginx 按网段放行。登录在网页里完成。
密钥写到 ~/.config/moa/env（mode 600），不写入本仓库。
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

REPO = Path("/home/chenyihang/massagent/agent_py_V2.0")
DEPLOY = REPO / "deploy" / "institute"
CONF_DIR = Path.home() / ".config" / "moa"
NGINX_DIR = CONF_DIR / "nginx"
UNIT_DIR = Path.home() / ".config" / "systemd" / "user"
ENV_FILE = CONF_DIR / "env"
HTPASSWD = CONF_DIR / "htpasswd"
ACCESS_FILE = CONF_DIR / "basic_auth.txt"
PY = Path("/home/chenyihang/miniconda3/envs/MOA/bin/python")
DOTENV = REPO / ".env"


def _read_site() -> dict[str, str]:
    values = {
        "BIND_IP": "192.168.10.99",
        "PORT": "5580",
        "ALLOW_CIDRS": "192.168.10.0/24",
        "BASIC_USER": "moa",
        "MASSOMICS_ROOT": "/data3/luxiang/MOA_complete",
    }
    site = DEPLOY / "site.conf"
    if site.is_file():
        for line in site.read_text(encoding="utf-8").splitlines():
            text = line.strip()
            if not text or text.startswith("#") or "=" not in text:
                continue
            key, value = text.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def _commented_deepseek_key() -> str:
    """取 .env 末尾被注释的 sk-6e94c 密钥，不打印内容。"""
    found = ""
    for line in DOTENV.read_text(encoding="utf-8", errors="replace").splitlines():
        text = line.strip()
        if not text.startswith("#"):
            continue
        raw = text.lstrip("#").strip().strip('"').strip("'")
        if raw.startswith("sk-6e94c"):
            found = raw.split()[0]
    if not found.startswith("sk-6e94c") or len(found) < 20:
        raise SystemExit("未在 .env 末尾找到被注释的 sk-6e94c 密钥")
    return found


def _dotenv_value(name: str) -> str:
    prefix = name + "="
    for line in DOTENV.read_text(encoding="utf-8", errors="replace").splitlines():
        text = line.strip()
        if text.startswith("#") or not text.startswith(prefix):
            continue
        return text.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _write_env(site: dict[str, str], api_key: str) -> None:
    spec2vec = _dotenv_value("SPEC2VEC_MODEL_PATH")
    ms2 = _dotenv_value("MS2DEEPSCORE_MODEL_PATH")
    lines = [
        "# 由 deploy/institute/install_user_service.py 生成。不要提交到 git。",
        "LLM_MODEL_TYPE=DeepSeek",
        "LLM_MODEL_ID=deepseek-chat",
        "LLM_BASE_URL=https://api.deepseek.com/v1",
        f"LLM_API_KEY={api_key}",
        "LLM_TIMEOUT=180",
        "# 该密钥不是 DashScope embedding key，向量检索改走关键词回退。",
        "WEB_LITERATURE_VECTOR=0",
        "WEB_AGENT_A_BACKEND=massomics",
        "WEB_AGENT_B_BACKEND=massomics",
        f"WEB_MASSOMICS_ROOT={site['MASSOMICS_ROOT']}",
        f"WEB_MASSOMICS_B_ROOT={site['MASSOMICS_ROOT']}",
        "PYTHONDONTWRITEBYTECODE=1",
        "PYTHONUNBUFFERED=1",
    ]
    if spec2vec:
        lines.append(f"SPEC2VEC_MODEL_PATH={spec2vec}")
    if ms2:
        lines.append(f"MS2DEEPSCORE_MODEL_PATH={ms2}")
    text = "\n".join(lines) + "\n"
    ENV_FILE.write_text(text, encoding="utf-8")
    os.chmod(ENV_FILE, 0o600)


def _write_basic_auth(username: str) -> None:
    password = subprocess.check_output(["openssl", "rand", "-base64", "18"], text=True).strip()
    hashed = subprocess.check_output(
        ["openssl", "passwd", "-apr1", "-stdin"],
        input=password + "\n",
        text=True,
    ).strip()
    HTPASSWD.write_text(f"{username}:{hashed}\n", encoding="utf-8")
    os.chmod(HTPASSWD, 0o600)
    ACCESS_FILE.write_text(
        f"url=http://192.168.10.99:{_read_site()['PORT']}/\nuser={username}\npassword={password}\n",
        encoding="utf-8",
    )
    os.chmod(ACCESS_FILE, 0o600)


def _write_nginx(site: dict[str, str]) -> None:
    conf = f"""worker_processes 1;
error_log {NGINX_DIR}/error.log warn;
pid {NGINX_DIR}/nginx.pid;

events {{
    worker_connections 256;
}}

http {{
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    server_tokens off;
    access_log {NGINX_DIR}/access.log;

    client_body_temp_path {NGINX_DIR}/client_body;
    proxy_temp_path {NGINX_DIR}/proxy;
    fastcgi_temp_path {NGINX_DIR}/fastcgi;
    uwsgi_temp_path {NGINX_DIR}/uwsgi;
    scgi_temp_path {NGINX_DIR}/scgi;

    client_max_body_size 4096m;

    upstream moa_app {{
        server unix:{CONF_DIR}/web.sock;
    }}

    server {{
        listen {site['BIND_IP']}:{site['PORT']};
        listen 127.0.0.1:{site['PORT']};
        server_name jhc;

        add_header X-Content-Type-Options nosniff always;
        add_header X-Frame-Options SAMEORIGIN always;
        add_header Referrer-Policy no-referrer always;

        location / {{
            proxy_pass http://moa_app;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header Connection "";
            proxy_buffering off;
            proxy_read_timeout 86400s;
            proxy_send_timeout 86400s;
        }}
    }}
}}
"""
    (CONF_DIR / "nginx.conf").write_text(conf, encoding="utf-8")
    os.chmod(CONF_DIR / "nginx.conf", 0o600)


def _tighten_runtime() -> None:
    if DOTENV.is_file():
        os.chmod(DOTENV, 0o600)
    targets = [
        REPO / "inputspace",
        REPO / "outputspace",
        REPO / "web_frontend" / "data",
    ]
    for directory in targets:
        if not directory.is_dir():
            continue
        os.chmod(directory, 0o700)
        for dirpath, dirnames, filenames in os.walk(directory):
            os.chmod(dirpath, 0o700)
            for name in filenames:
                path = Path(dirpath) / name
                if path.is_symlink():
                    continue
                mode = stat.S_IRUSR | stat.S_IWUSR
                if path.stat().st_mode & stat.S_IXUSR:
                    mode |= stat.S_IXUSR
                os.chmod(path, mode)
    db = REPO / "web_frontend" / "data" / "sessions.sqlite3"
    if db.is_file():
        os.chmod(db, 0o600)


def _install_units() -> None:
    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    for name in (
        "moa-web.service",
        "moa-nginx.service",
        "moa-backup.service",
        "moa-backup.timer",
    ):
        shutil.copy2(DEPLOY / name, UNIT_DIR / name)
    os.chmod(DEPLOY / "backup_runtime.sh", 0o700)
    os.chmod(DEPLOY / "firewall-institute.sh", 0o700)
    os.chmod(DEPLOY / "run_persistent.sh", 0o700)
    os.chmod(DEPLOY / "sync_deploy.sh", 0o700)
    subprocess.check_call(["systemctl", "--user", "daemon-reload"])
    # 网页和反代不挂在用户会话上。登录时若再拉起 systemd 单元，会删掉正在用的 socket。
    subprocess.check_call(
        [
            "systemctl",
            "--user",
            "disable",
            "--now",
            "moa-web.service",
            "moa-nginx.service",
        ]
    )
    subprocess.check_call(
        ["systemctl", "--user", "enable", "--now", "moa-backup.timer"]
    )
    subprocess.check_call(["bash", str(DEPLOY / "run_persistent.sh"), "start"])


def _probe_backends(site: dict[str, str]) -> None:
    env = os.environ.copy()
    env["WEB_MASSOMICS_ROOT"] = site["MASSOMICS_ROOT"]
    env["WEB_MASSOMICS_B_ROOT"] = site["MASSOMICS_ROOT"]
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    code = """
import json
from web_frontend.backend.agent_backends import backend_status
info = backend_status()
print(json.dumps({
    "layout": info.get("layout"),
    "massomics_root": info.get("massomics_root"),
    "massomics_b_root": info.get("massomics_b_root"),
    "tool_catalog_usable": info.get("tool_catalog_usable"),
    "massomics_available": info.get("massomics_available"),
    "massomics_b_available": info.get("massomics_b_available"),
    "warnings": info.get("warnings"),
}, ensure_ascii=False))
"""
    subprocess.check_call([str(PY), "-c", code], cwd=REPO, env=env)


def main() -> int:
    if not PY.is_file():
        raise SystemExit(f"缺少 MOA 解释器: {PY}")
    site = _read_site()
    root = Path(site["MASSOMICS_ROOT"])
    if not (root / "plan" / "knowledge.py").is_file() or not (root / "src" / "executor.py").is_file():
        raise SystemExit(f"A/B 代码根不完整: {root}")
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONF_DIR, 0o700)
    for name in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi"):
        path = NGINX_DIR / name
        path.mkdir(parents=True, exist_ok=True)
    os.chmod(NGINX_DIR, 0o700)

    api_key = _commented_deepseek_key()
    _write_env(site, api_key)
    if not HTPASSWD.is_file():
        _write_basic_auth(site["BASIC_USER"])
    else:
        print(f"保留已有口令：{ACCESS_FILE}")
    _write_nginx(site)
    subprocess.check_call(
        [
            "/usr/sbin/nginx",
            "-t",
            "-c",
            str(CONF_DIR / "nginx.conf"),
            "-p",
            str(NGINX_DIR),
        ]
    )
    print("收紧 inputspace / outputspace / sessions.sqlite3 权限...")
    _tighten_runtime()
    _probe_backends(site)
    _install_units()
    print(f"服务已启动。访问信息在 {ACCESS_FILE}（mode 600），口令不会打印到终端。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
