#!/bin/bash
# 不依赖 linger：进程由 setsid / nginx 守护进程拉起，注销登录会话后仍在。
# 用法：run_persistent.sh start|stop|status
set -eu
CONF="${HOME}/.config/moa"
REPO="/data3/chenyihang/MOA_complete"
PY="/home/chenyihang/miniconda3/envs/MOA/bin/python"
NGINX_BIN="/usr/sbin/nginx"
WEB_PID="${CONF}/web.pid"

load_env() {
  while IFS= read -r line || [ -n "${line}" ]; do
    case "${line}" in
      ""|\#*) continue ;;
      [A-Za-z_]*=*) export "${line}" ;;
    esac
  done < "${CONF}/env"
}

web_alive() {
  [ -S "${CONF}/web.sock" ] || return 1
  [ -f "${WEB_PID}" ] || return 1
  kill -0 "$(cat "${WEB_PID}")" 2>/dev/null
}

nginx_alive() {
  [ -f "${CONF}/nginx/nginx.pid" ] || return 1
  kill -0 "$(cat "${CONF}/nginx/nginx.pid")" 2>/dev/null
}

start_web() {
  if web_alive; then
    return 0
  fi
  rm -f "${CONF}/web.sock"
  load_env
  cd "${REPO}"
  setsid "${PY}" -m uvicorn web_frontend.backend.webapp:app \
    --uds "${CONF}/web.sock" \
    --proxy-headers \
    --forwarded-allow-ips='*' \
    --no-server-header \
    >>"${CONF}/web.log" 2>&1 </dev/null &
  echo $! > "${WEB_PID}"
  i=0
  while [ "${i}" -lt 40 ]; do
    if [ -S "${CONF}/web.sock" ]; then
      return 0
    fi
    if ! kill -0 "$(cat "${WEB_PID}")" 2>/dev/null; then
      echo "uvicorn 已退出，见 ${CONF}/web.log" >&2
      return 1
    fi
    i=$((i + 1))
    sleep 1
  done
  echo "等待 unix socket 超时" >&2
  return 1
}

start_nginx() {
  "${NGINX_BIN}" -t -c "${CONF}/nginx.conf" -p "${CONF}/nginx"
  if nginx_alive; then
    "${NGINX_BIN}" -s reload -c "${CONF}/nginx.conf" -p "${CONF}/nginx"
    return 0
  fi
  "${NGINX_BIN}" -c "${CONF}/nginx.conf" -p "${CONF}/nginx"
}

cmd_start() {
  mkdir -p "${CONF}/nginx"
  systemctl --user stop moa-nginx.service moa-web.service 2>/dev/null || true
  start_web
  start_nginx
}

cmd_stop() {
  if nginx_alive; then
    "${NGINX_BIN}" -s quit -c "${CONF}/nginx.conf" -p "${CONF}/nginx" || true
  fi
  if [ -f "${WEB_PID}" ]; then
    kill "$(cat "${WEB_PID}")" 2>/dev/null || true
    rm -f "${WEB_PID}"
  fi
  rm -f "${CONF}/web.sock"
}

cmd_status() {
  if web_alive; then
    echo "web: running pid $(cat "${WEB_PID}")"
  else
    echo "web: stopped"
  fi
  if nginx_alive; then
    echo "nginx: running pid $(cat "${CONF}/nginx/nginx.pid")"
  else
    echo "nginx: stopped"
  fi
}

case "${1:-start}" in
  start) cmd_start ;;
  stop) cmd_stop ;;
  status) cmd_status ;;
  *)
    echo "用法: $0 start|stop|status" >&2
    exit 2
    ;;
esac
