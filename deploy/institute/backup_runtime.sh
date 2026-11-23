#!/bin/bash
# 备份会话库，并在家目录剩余空间足够时增量备份 inputspace / outputspace。
set -euo pipefail

ROOT="/data3/chenyihang/MOA_complete"
DEST_ROOT="/home/chenyihang/.local/share/moa-institute-backup"
STAMP="$(date +%Y%m%d)"
DEST="${DEST_ROOT}/${STAMP}"
PREV="$(find "${DEST_ROOT}" -mindepth 1 -maxdepth 1 -type d ! -name "${STAMP}" 2>/dev/null | sort | tail -1 || true)"

mkdir -p "${DEST}"
chmod 700 "${DEST_ROOT}" "${DEST}"

install -m 600 "${ROOT}/web_frontend/data/sessions.sqlite3" "${DEST}/sessions.sqlite3"

avail_kb="$(df -Pk "${DEST_ROOT}" | awk 'NR==2 {print $4}')"
# 低于 30 GiB 时只留会话库，避免家目录盘（当前约 96%）被原始数据备份写满。
if [[ "${avail_kb}" -lt $((30 * 1024 * 1024)) ]]; then
  echo "skip inputspace/outputspace backup: avail_kb=${avail_kb}" | tee "${DEST}/SKIPPED.txt"
  chmod 600 "${DEST}/SKIPPED.txt"
  exit 0
fi

link_opt=()
if [[ -n "${PREV}" && -d "${PREV}/inputspace" ]]; then
  link_opt=(--link-dest "${PREV}")
fi

rsync -a --numeric-ids "${link_opt[@]}" "${ROOT}/inputspace" "${ROOT}/outputspace" "${DEST}/"
chmod 700 "${DEST}/inputspace" "${DEST}/outputspace" || true
echo "backup ok ${DEST}"
