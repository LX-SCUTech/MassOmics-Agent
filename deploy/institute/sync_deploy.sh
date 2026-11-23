#!/bin/bash
# 以 agent_py_V2.0 的 deploy/institute 为源，同步到 MOA_complete。
set -eu
SRC="/data3/chenyihang/massagent/agent_py_V2.0/deploy/institute/"
DST="/data3/chenyihang/MOA_complete/deploy/institute/"
mkdir -p "${DST}"
rsync -a --delete "${SRC}" "${DST}"
echo "已同步 ${SRC} -> ${DST}"
