#!/bin/bash
# 给有 root 的管理员执行：只放行指定内网访问本机 TCP 5580（MassAgent 网页）。
# 只增删本脚本自己加的 ufw 规则（注释 MassAgent-5580）。不动其他端口和已有规则，不启停 ufw，不改默认策略。
# 当前 5580 已由管理员放行，平时不必运行本脚本。
#
#   sudo bash firewall-institute.sh                  按同目录 site.conf 的 ALLOW_CIDRS 生效
#   sudo bash firewall-institute.sh 192.168.10.0/24  按命令行给出的网段生效，可写多个
#   sudo bash firewall-institute.sh --dry-run        只列出将要做的改动，不修改
#   sudo bash firewall-institute.sh --remove         删除本脚本加过的全部规则
#
# 可以重复执行：网段没变时不做改动；网段变了会补上缺的，删掉本脚本以前加的多余规则。
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
export LC_ALL=C

PORT=5580
TAG="MassAgent-5580"
LEGACY_TAG="MassAgent web"
UFW=/usr/sbin/ufw
IPT=/usr/sbin/iptables
PY=/usr/bin/python3
SITE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/site.conf"

MODE=apply
CIDR_ARGS=()
for arg in "$@"; do
  case "${arg}" in
    --dry-run) MODE=dry-run ;;
    --remove) MODE=remove ;;
    -*)
      echo "未知参数：${arg}" >&2
      exit 2
      ;;
    *) CIDR_ARGS+=("${arg}") ;;
  esac
done

if [[ "$(id -u)" -ne 0 ]]; then
  echo "需要 root。请执行：sudo bash $0 [--dry-run | --remove] [网段 ...]" >&2
  exit 1
fi

if [[ ! -x "${UFW}" ]] || [[ "$("${UFW}" status | sed -n '1p')" != "Status: active" ]]; then
  echo "ufw 未安装或未启用。本脚本不会替你启用 ufw，未做任何修改。" >&2
  exit 3
fi

normalize_cidrs() {
  "${PY}" - "$@" <<'EOF'
import ipaddress
import sys

allowed = [ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
result = []
for raw in sys.argv[1:]:
    try:
        net = ipaddress.IPv4Network(raw, strict=False)
    except ValueError:
        sys.exit(f"网段格式不对：{raw}")
    if net.prefixlen < 16 or not any(net.subnet_of(a) for a in allowed):
        sys.exit(f"只接受 10/8、172.16/12、192.168/16 以内且不宽于 /16 的内网网段：{raw}")
    # ufw 把 /32 显示成单个地址，这里写成同样的形式，重复执行时才能对上
    text = str(net.network_address) if net.prefixlen == 32 else str(net)
    if text not in result:
        result.append(text)
if not result:
    sys.exit("没有可用的网段")
print(" ".join(result))
EOF
}

WANT=()
declare -A WANTED=()
SOURCE=""
if [[ "${MODE}" == remove ]]; then
  if [[ ${#CIDR_ARGS[@]} -gt 0 ]]; then
    echo "--remove 不接受网段参数" >&2
    exit 2
  fi
else
  if [[ ${#CIDR_ARGS[@]} -eq 0 ]]; then
    if [[ ! -f "${SITE}" ]]; then
      echo "找不到 ${SITE}，请在命令行写出网段" >&2
      exit 2
    fi
    # 只取 ALLOW_CIDRS 这一行，不 source：site.conf 属于普通用户，不能以 root 执行其中内容
    line="$(sed -n 's/^ALLOW_CIDRS=//p' "${SITE}" | tail -n 1)"
    line="${line//\"/}"
    line="${line//\'/}"
    read -r -a CIDR_ARGS <<< "${line}"
    SOURCE="site.conf"
  else
    SOURCE="命令行"
  fi
  normalized="$(normalize_cidrs "${CIDR_ARGS[@]}")"
  read -r -a WANT <<< "${normalized}"
  for cidr in "${WANT[@]}"; do
    WANTED["${cidr}"]=1
  done
fi

# 输出 "编号 网段"，只认本脚本加的 5580/tcp 放行规则
list_ours() {
  local re line
  re="^\[ *([0-9]+)\] +${PORT}/tcp +ALLOW( IN)? +([0-9./]+) +# (${TAG}|${LEGACY_TAG}) *\$"
  while IFS= read -r line; do
    if [[ "${line}" =~ ${re} ]]; then
      echo "${BASH_REMATCH[1]} ${BASH_REMATCH[3]}"
    fi
  done < <("${UFW}" status numbered)
}

# 读 list_ours 的输出，打印要删的规则：不在目标网段里的，以及同一网段的重复规则
stale_rules() {
  declare -A seen=()
  local num cidr
  while read -r num cidr; do
    [[ -n "${num}" ]] || continue
    if [[ -n "${WANTED[${cidr}]:-}" && -z "${seen[${cidr}]:-}" ]]; then
      seen["${cidr}"]=1
    else
      echo "${num} ${cidr}"
    fi
  done
}

missing_cidrs() {
  local current cidr
  current=" $(list_ours | awk '{print $2}' | tr '\n' ' ') "
  for cidr in "${WANT[@]}"; do
    [[ "${current}" == *" ${cidr} "* ]] || echo "${cidr}"
  done
}

# 直接写在 INPUT 链里的 5580 规则会先于 ufw 生效，和这里的放行范围冲突
raw_input_rules() {
  "${IPT}" -S INPUT | grep -E "^-A INPUT( -s [0-9./]+)? -p tcp -m tcp --dport ${PORT} -j (ACCEPT|DROP)\$" || true
}

mapfile -t TO_ADD < <(missing_cidrs)
mapfile -t TO_DEL < <(list_ours | stale_rules)
mapfile -t RAW < <(raw_input_rules)

if [[ "${MODE}" != remove ]]; then
  echo "目标网段（来自${SOURCE}）：${WANT[*]}"
fi
for cidr in "${TO_ADD[@]}"; do
  echo "  新增：允许 ${cidr} 访问 tcp/${PORT}"
done
for item in "${TO_DEL[@]}"; do
  echo "  删除：本脚本加过的 ${item#* } -> tcp/${PORT}"
done
for rule in "${RAW[@]}"; do
  echo "  删除：INPUT 链里的 ${rule}"
done
if [[ ${#TO_ADD[@]} -eq 0 && ${#TO_DEL[@]} -eq 0 && ${#RAW[@]} -eq 0 ]]; then
  echo "  已是目标状态，无需改动"
fi

if [[ "${MODE}" == dry-run ]]; then
  echo "（--dry-run：未做任何修改）"
  exit 0
fi

for cidr in "${TO_ADD[@]}"; do
  "${UFW}" allow proto tcp from "${cidr}" to any port "${PORT}" comment "${TAG}"
done

# 追加规则不改变已有编号。删除从大到小进行，删前再核对编号仍指向同一条规则
mapfile -t TO_DEL < <(list_ours | stale_rules | sort -rn)
for item in "${TO_DEL[@]}"; do
  current="$(list_ours)"
  if grep -qxF -- "${item}" <<< "${current}"; then
    "${UFW}" --force delete "${item%% *}"
  fi
done

for rule in "${RAW[@]}"; do
  read -r -a spec <<< "${rule#-A INPUT }"
  "${IPT}" -D INPUT "${spec[@]}"
done

echo "---- ufw 中与 tcp/${PORT} 有关的规则 ----"
rules="$("${UFW}" status numbered | grep -E "^\[ *[0-9]+\] +${PORT}(/tcp)? " || true)"
echo "${rules:-（无）}"
others="$(grep -vE "# (${TAG}|${LEGACY_TAG}) *\$" <<< "${rules}" || true)"
if [[ -n "${others}" ]]; then
  echo "注意：上面有不是本脚本加的 ${PORT} 规则，未改动，它们可能放宽了访问范围。"
fi
broad="$("${UFW}" status numbered | grep -E '^\[ *[0-9]+\] +Anywhere +ALLOW( IN)? ' || true)"
if [[ -n "${broad}" ]]; then
  echo "注意：以下已有规则放行了所有端口，对应来源也能访问 ${PORT}（未改动）："
  echo "${broad}"
fi
echo "规则保存在 ufw 配置中，重启后仍在。撤销：sudo bash $0 --remove"
