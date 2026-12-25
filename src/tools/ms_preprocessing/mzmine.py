# src/tools/ms_preprocessing/mzmine.py
# MZmine 平台族业务实现（P03 模块身份迁移的唯一实现位置）。
# 正式入口为 data_preprocessing_mzmine_impl。
# 族内共享 MZmine 可执行/jar 定位封装 _resolve_mzmine_binary（FR-S.5）。
import contextlib
import csv
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
from xml.sax.saxutils import escape

from inspect import signature
from copy import deepcopy
from ..shared.runtime_helpers import glob_ci


# Launcher paths are preferred over the application JAR.  A JAR is not an
# executable argv[0] on Unix; the launchers also provide the JVM options and
# classpath expected by the MZmine distribution.
_MZMINE_LAUNCHER_GLOBS = (
    # MOA conda 环境中的版本与当前 Python/MCP 运行时一致，优先于历史便携版。
    "~/.conda/envs/moa/bin/mzmine",
    "~/anaconda/envs/*/bin/mzmine",
    "~/MZmine*/bin/mzmine",
    "~/MZmine*/bin/MZmine",
    "~/mzmine*/bin/mzmine",
    "~/mzmine*/bin/MZmine",
    "/opt/MZmine*/bin/mzmine",
    "/opt/MZmine*/bin/MZmine",
    "/opt/mzmine*/bin/mzmine",
    "/opt/mzmine*/bin/MZmine",
    "/usr/local/MZmine*/bin/mzmine",
    "/usr/local/MZmine*/bin/MZmine",
    # Local portable distribution. Only trust this known install, never arbitrary run outputs.
    "~/MOA_LX_TST/outputspace/20261208_145342_872686/mzmine/app/bin/mzmine",
)

# GridMass "M/Z Tolerance" 官方默认值：绝对 m/z（DoubleParameter，非 ppm）。
# 本机 MZmine 4.7.30 jar 字节码验证：默认 0.1，探针网格间距 = 2×容差。
# 作为单一来源供 _impl 签名与 server.py 注册面共用，避免默认值漂移。
GRIDMASS_MZ_TOLERANCE = 0.1


def _resolve_mzmine_binary(mzmine_path: str) -> str:
    """解析 MZmine 可执行/jar 路径（族内 4 工具共享封装，FR-S.5）。

    优先级:
      1. 调用方显式传入的可执行文件；默认 "mzmine" 先解析系统 PATH
      2. 环境变量 MZMINE_PATH 指定的可执行文件（JAR 会尝试映射到同发行版 launcher）
      3. 常见安装位置中的 launcher glob
     全部未命中时回退为命令名——保持依赖系统 PATH 的行为，但绝不返回非可执行 JAR。
    """
    if mzmine_path and mzmine_path != "mzmine":
        if os.path.isfile(mzmine_path) and not os.access(mzmine_path, os.X_OK):
            launcher = _launcher_for_mzmine_jar(mzmine_path)
            if launcher:
                return launcher
            raise ValueError(
                f"MZmine 路径不是可执行文件: {mzmine_path!r}。"
                "请传入发行版 bin/mzmine（或 bin/MZmine）launcher，而不是 .jar。"
            )
        return mzmine_path
    path_binary = shutil.which("mzmine") or shutil.which("MZmine")
    if path_binary:
        return path_binary
    env_path = os.environ.get("MZMINE_PATH")
    if env_path:
        if os.path.isfile(env_path) and not os.access(env_path, os.X_OK):
            launcher = _launcher_for_mzmine_jar(env_path)
            if launcher:
                return launcher
            raise ValueError(
                f"MZMINE_PATH 指向不可执行文件: {env_path!r}。"
                "请改为 MZmine 的 bin launcher 路径。"
            )
        return env_path
    for pattern in _MZMINE_LAUNCHER_GLOBS:
        matches = sorted(
            p for p in glob.glob(os.path.expanduser(pattern))
            if os.path.isfile(p) and os.access(p, os.X_OK)
        )
        if matches:
            return matches[0]
    # Do not fall back to _MZMINE_JAR_GLOBS: invoking a JAR directly raises
    # PermissionError and bypasses the distribution's launcher configuration.
    return mzmine_path


def _launcher_for_mzmine_jar(jar_path: str) -> str | None:
    """Return a sibling MZmine launcher for an application JAR, if present."""
    jar_abs = os.path.abspath(os.path.expanduser(jar_path))
    app_dir = os.path.dirname(jar_abs)
    install_dir = os.path.dirname(os.path.dirname(app_dir))
    for name in ("mzmine", "MZmine"):
        candidate = os.path.join(install_dir, "bin", name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


# ============ 双版本族公共封装（认证能力取决于发行版与运行环境） ============
# MZmine 4.x 的无头批处理可能要求有效 .mzuser，版本探测成功不能作为可执行证据。
# 认证拦截由 _AUTH_KEYWORDS 识别并转为阶段失败，而不是伪装为已完成的分析。
_DEFAULT_MZMINE_VERSION = "4"

# MZmine.io 认证拦截关键词（4.7.30 对解卷积/导出/rawdata 导出全部门控）。
_AUTH_KEYWORDS = ("Invalid user", "You need to be logged in", "no valid license",
                  "Service restricted", "Requires user login", "No valid user")


class _MZmineAuthError(RuntimeError):
    """MZmine.io 认证拦截（仅 4.x）。3.9.0 无此问题。

    _impl 捕获后保留中间结果和错误文件，但转换为对上层可见的失败。
    """


def _detect_mzmine_version(mzmine_path: str, requested: str = "auto") -> str:
    """解析 MZmine 主版本号，返回 "3" 或 "4"（失败回退 _DEFAULT_MZMINE_VERSION）。

    优先级:
      1. 显式 requested（"3"/"3.9"/"3.9.0"→"3"；"4"/"4.7"/"4.7.30"→"4"）
      2. 可执行路径版本标记（如 "/home/.../mzmine-3.9.0/bin/mzmine" → "3"）
      3. 运行 "[binary, --version]" 探测首行（timeout 8s；任何异常回退默认 "4"，
         因此 4.7.30 默认 conda 启动器即使探测失败也落回正确版本）
    """
    if requested != "auto":
        r = str(requested)
        if r.startswith("3"):
            return "3"
        if r.startswith("4"):
            return "4"
        raise ValueError(
            f"无法识别的 MZmine 版本: {requested!r}（可选 '3'/'4'，或 '3.9'/'4.7.30' 等）"
        )
    m = re.search(r"mzmine[^/\\]*?[_-]?([34])\.\d", mzmine_path, re.IGNORECASE)
    if m:
        return m.group(1)
    try:
        probe = subprocess.run(
            [mzmine_path, "--version"], capture_output=True, text=True, timeout=8,
            env={**os.environ, "JAVA_TOOL_OPTIONS": "-Xverify:none"},
        )
        head = (probe.stdout or "") + (probe.stderr or "")
    except Exception:  # noqa: BLE001 探测失败不影响主流程
        head = ""
    # 启动日志可能先输出 Java 版本（例如 23.x），不能用通用数字正则优先匹配。
    explicit = re.search(r"(?:mzmine\s+version|jpackage\.app-version)[=:\s\"]+([34])\.\d",
                         head, re.IGNORECASE)
    if explicit:
        return explicit.group(1)
    m = re.search(r"\b([34])\.\d", head)
    return m.group(1) if m else _DEFAULT_MZMINE_VERSION


def _standardize_mzmine_feature_table(csv_path: str) -> None:
    """标准化 MZmine 特征表：字段兼容性处理。

    MZmine 4.x 输出的特征表存在两类兼容性问题：
    1. 主键列名为 'id'，而 MOA 生态系统其他工具期望 'feature_id'
    2. 样本列带 'datafile:样本名:指标' 前缀，统计工具期望简化格式

    此函数在 MZmine 执行完成后自动标准化：
    - 'id' → 'feature_id'
    - 'datafile:S1.mzML:area' → 'S1.mzML' (仅保留样本名，取 area 指标)

    Parameters
    ----------
    csv_path : str
        MZmine 输出的特征表 CSV 文件路径。

    Notes
    -----
    - 原地修改文件
    - 每个样本有多个指标列（area/height/rt等），仅保留 area 列作为定量
    - 如果已标准化则跳过
    """
    try:
        import pandas as pd
        df = pd.read_csv(csv_path)

        modified = False

        # 1. 主键列重命名：id → feature_id
        if "id" in df.columns and "feature_id" not in df.columns:
            df.rename(columns={"id": "feature_id"}, inplace=True)
            modified = True
            print(f"  [标准化] 已重命名 'id' → 'feature_id': {os.path.basename(csv_path)}")

        # 2. 样本列前缀清理：datafile:样本名:指标 → 样本名
        # 策略：每个样本保留 area 列（主要定量指标），丢弃其他指标列
        rename_map = {}
        cols_to_drop = []

        for col in df.columns:
            if col.startswith("datafile:"):
                parts = col.split(":")
                if len(parts) >= 3:
                    sample_name = parts[1]  # 提取样本名
                    metric = parts[2]       # 指标类型

                    # 仅保留 area 列，其他指标列丢弃
                    if metric == "area":
                        rename_map[col] = sample_name
                    else:
                        cols_to_drop.append(col)

        if rename_map:
            df.rename(columns=rename_map, inplace=True)
            modified = True
            print(f"  [标准化] 已提取 {len(rename_map)} 个样本的 area 列")

        if cols_to_drop:
            df.drop(columns=cols_to_drop, inplace=True)
            modified = True
            print(f"  [标准化] 已移除 {len(cols_to_drop)} 个冗余指标列")

        # 保存修改
        if modified:
            df.to_csv(csv_path, index=False)

    except Exception as e:
        # 不影响主流程，仅记录警告
        print(f"  [警告] 特征表标准化失败 {csv_path}: {e}")


# ============ RT 范围 / MS2 配对 / 运行证据的已核实序列化 ============
# 本机 MZmine 4.3 ScanSelectionParameter.java:186 读取 `retention_time`，并由
# XMLUtils.parseDoubleRange 解析 <retention_time><min>..</min><max>..</max></retention_time>。
# 写成 `rt_range` 字符串（旧实现的缺陷）会被 loader 静默忽略，RT 过滤从未生效。
# 因此这里只生成已核实的 retention_time 结构；范围必须双边有限且 start <= end。
_MS2_PAIRING_RT_FILTER_ALIASES = {
    "feature_edges": "Use feature edges",
    "use feature edges": "Use feature edges",
    "edges": "Use feature edges",
    "use_feature_edges": "Use feature edges",
    "tolerance": "Use tolerance",
    "use tolerance": "Use tolerance",
    "use_tolerance": "Use tolerance",
}


def _validate_rt_range(rt_start, rt_end) -> tuple[float, float] | None:
    """校验可选 RT 范围，返回规范化后的 ``rt_start``（供 Scan filters 使用）。

    规则（已核实 XML 语义）:
      - 两者都缺省 -> 不限制 RT，返回 None；
      - 只给一端 -> 报错（范围必须双边有限，单边在 MZmine 4.3 无定义）；
      - 非有限值或 start > end -> 报错。
    """
    if rt_start is None and rt_end is None:
        return None
    if rt_start is None or rt_end is None:
        raise ValueError(
            "rt_start 与 rt_end 必须同时提供（MZmine ScanSelection retention_time "
            "范围须双边有限）"
        )
    try:
        start = float(rt_start)
        end = float(rt_end)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"rt_start/rt_end 必须是数值，收到 {rt_start!r}/{rt_end!r}"
        ) from exc
    if not math.isfinite(start) or not math.isfinite(end):
        raise ValueError(f"rt_start/rt_end 必须是有限数值，收到 {rt_start!r}/{rt_end!r}")
    if start < 0 or end < 0:
        raise ValueError(f"rt_start/rt_end 不能为负，收到 {rt_start!r}/{rt_end!r}")
    if start > end:
        raise ValueError(f"rt_start 不能大于 rt_end，收到 {rt_start!r} > {rt_end!r}")
    return (start, end)


def _normalize_ms2_pairing_rt_filter_mode(value) -> str:
    """把公开的 RT 过滤模式归一化为 MZmine 4.3 的 unique id。"""
    key = str(value).strip().lower()
    if key not in _MS2_PAIRING_RT_FILTER_ALIASES:
        raise ValueError(
            "ms2_pairing_rt_filter_mode 仅支持 'feature_edges' 或 'tolerance'，"
            f"收到 {value!r}"
        )
    return _MS2_PAIRING_RT_FILTER_ALIASES[key]


def _scan_filter_xml(ms_level: int, rt_start=None, rt_end=None,
                     indent: str = "        ") -> str:
    """生成已核实的 Scan filters（ScanSelectionParameter）XML 片段。

    仅使用 ``retention_time/min/max`` 结构（本机 4.3 实证）；绝不生成 ``rt_range``
    字符串。``rt_start``/``rt_end`` 缺省时不写 RT 限制（保留通用默认）。
    """
    lines = [
        f'{indent}<parameter name="Scan filters">',
        f"{indent}    <ms_level>{ms_level}</ms_level>",
    ]
    if rt_start is not None and rt_end is not None:
        lines.extend([
            f"{indent}    <retention_time>",
            f"{indent}        <min>{rt_start}</min>",
            f"{indent}        <max>{rt_end}</max>",
            f"{indent}    </retention_time>",
        ])
    lines.append(f"{indent}</parameter>")
    return "\n".join(lines)


def _double_range_xml(name: str, min_value, max_value, indent: str = "        ") -> str:
    """生成 DoubleRangeParameter 的已核实 XML（唯一 ``min``/``max`` 子节点）。

    本机 4.7.30 与 4.3.0 官方源码的 ``DoubleRangeParameter.loadValueFromXML`` 都要求
    唯一 ``<min>``/``<max>`` 子节点；写成 ``"<min> - <max>"`` 文本会被 loader 静默忽略
    并回落模块默认值（基线实测：请求 peak duration 0.0-1.0，日志实际加载
    ``[0.0..10.0]``）。所有共享该类型的入口都必须走本函数，避免同因序列化缺陷遗留。
    """
    return "\n".join([
        f'{indent}<parameter name="{name}">',
        f"{indent}    <min>{min_value}</min>",
        f"{indent}    <max>{max_value}</max>",
        f"{indent}</parameter>",
    ])


# 关键范围参数的三段审计：requested -> serialized(落盘 XML) -> observed(运行日志)。
# 键为 MZmine 参数名，值为 requested_parameters 中对应的 (min 字段, max 字段)。
# 只审计本次真正请求的参数，避免把未使用的模块默认值误报为不一致。
_CRITICAL_RANGE_PARAMETERS = {
    "Peak duration range (min/mobility)": ("peak_duration_min", "peak_duration_max"),
    "Min-max width time (min)": ("min_peak_width", "max_peak_width"),
}

# MZmine 运行日志打印范围参数的形式（如 "Peak duration range (min/mobility): [0.0..10.0]"）。
_OBSERVED_RANGE_RE = re.compile(
    r"\[\s*(?P<min>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*\.\.\s*"
    r"(?P<max>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*\]"
)


def _range_close(left, right, rel_tol: float = 1e-6, abs_tol: float = 1e-9) -> bool:
    """比较两个 [min, max] 对是否数值一致。"""
    try:
        return (math.isclose(float(left[0]), float(right[0]), rel_tol=rel_tol, abs_tol=abs_tol)
                and math.isclose(float(left[1]), float(right[1]), rel_tol=rel_tol,
                                 abs_tol=abs_tol))
    except (TypeError, ValueError, IndexError):
        return False


def _collect_serialized_parameters(batch_file: str) -> dict:
    """从真正落盘的 batch XML 读取关键范围参数，作为 serialized 证据。

    XML 缺失或无法解析时返回空 dict（不阻断调用方；证据文件仍会写盘）。
    """
    import xml.etree.ElementTree as ET

    serialized: dict = {}
    try:
        root = ET.parse(batch_file).getroot()
    except (OSError, ET.ParseError):
        return serialized
    for element in root.iter("parameter"):
        name = element.get("name")
        if name not in _CRITICAL_RANGE_PARAMETERS:
            continue
        min_element = element.find("min")
        max_element = element.find("max")
        if len(element.findall("min")) == 1 and len(element.findall("max")) == 1:
            serialized[name] = {
                "min": (min_element.text or "").strip(),
                "max": (max_element.text or "").strip(),
            }
        else:
            serialized[name] = {
                "text": (element.text or "").strip() or None,
                "structure": "missing_min_max",
            }
    return serialized


def _collect_observed_parameters(log_text: str) -> dict:
    """从 MZmine 运行日志回读关键范围参数；只认日志中已打印的确切参数名。

    未打印的字段不会出现在返回值里，由 ``_audit_parameters`` 标为 unverified，
    不能用退出码 0 替代回读证据。
    """
    observed: dict = {}
    if not log_text:
        return observed
    for line in log_text.splitlines():
        for name in _CRITICAL_RANGE_PARAMETERS:
            index = line.find(name)
            if index < 0:
                continue
            match = _OBSERVED_RANGE_RE.search(line[index + len(name):])
            if not match:
                continue
            observed.setdefault(name, []).append(
                [float(match.group("min")), float(match.group("max"))])
    return observed


def _audit_parameters(requested_parameters: dict | None, serialized: dict,
                      observed: dict) -> tuple[list[dict], list[dict]]:
    """比较 requested / serialized / observed，返回 (逐项审计, 关键不一致)。

    状态语义:
      - consistent: 请求值已按 <min>/<max> 序列化，且日志回读一致；
      - mismatch: 序列化结构错误，或回读值与请求/序列化值不一致（应阻止下游）；
      - not_serialized: 对应模块未出现在本次 batch（参数不适用，不算失败）；
      - unverified: 已正确序列化但日志未打印该参数，不能声称软件已加载。
    """
    checks: list[dict] = []
    mismatches: list[dict] = []
    requested_parameters = requested_parameters or {}
    for name, (min_key, max_key) in _CRITICAL_RANGE_PARAMETERS.items():
        if min_key not in requested_parameters and max_key not in requested_parameters:
            continue
        requested = None
        if min_key in requested_parameters and max_key in requested_parameters:
            requested = [float(requested_parameters[min_key]), float(requested_parameters[max_key])]
        serialized_value = serialized.get(name)
        observed_values = observed.get(name) or []
        record = {
            "parameter": name,
            "requested": requested,
            "serialized": serialized_value,
            "observed": observed_values or None,
        }
        if serialized_value is None:
            record["status"] = "not_serialized"
            record["note"] = "该参数未出现在本次 batch XML（对应模块可能未启用），不作为失败"
        elif serialized_value.get("structure") == "missing_min_max":
            record["status"] = "mismatch"
            record["note"] = (
                "序列化缺少唯一 <min>/<max> 子节点，DoubleRange loader 会忽略并回落默认值")
            mismatches.append(record)
        elif requested is None:
            record["status"] = "unverified"
            record["note"] = "requested 未提供完整 min/max，无法核对序列化与回读值"
        else:
            serialized_pair = [float(serialized_value["min"]), float(serialized_value["max"])]
            if not _range_close(serialized_pair, requested):
                record["status"] = "mismatch"
                record["note"] = "serialized 与 requested 不一致"
                mismatches.append(record)
            elif not observed_values:
                record["status"] = "unverified"
                record["note"] = (
                    "未在 MZmine 运行日志中观察到该参数，不能仅凭退出码判为已生效")
            elif not all(_range_close(value, requested) for value in observed_values):
                record["status"] = "mismatch"
                record["note"] = "运行日志回读值与请求/序列化值不一致"
                mismatches.append(record)
            else:
                record["status"] = "consistent"
                record["note"] = "requested、serialized 与运行日志 observed 一致"
        checks.append(record)
    return checks, mismatches


def _extract_mzmine_version_from_log(log_text: str) -> str:
    """从 MZmine 运行日志提取精确软件版本；无法确定时返回 "unknown"。

    与 ``_detect_mzmine_version``（只区分 3/4 家族）不同，这里保留完整的 x.y.z，
    用作运行证据。缺失时明确标记 unknown，不猜测版本。
    """
    if not log_text:
        return "unknown"
    patterns = (
        r"jpackage\.app-version=([0-9]+(?:\.[0-9]+)+)",
        r"mzmine\s+version[=:\s\"]+([0-9]+(?:\.[0-9]+)+)",
        r"starting\s+mzmine\s+([0-9]+(?:\.[0-9]+)+)",
        r"\bmzmine[ _-]([0-9]+\.[0-9]+\.[0-9]+)\b",
    )
    for pattern in patterns:
        match = re.search(pattern, log_text, re.IGNORECASE)
        if match:
            return match.group(1)
    return "unknown"


def _write_batch_xml(output_dir: str, label: str, batch_xml: str) -> str:
    """把批处理 XML 持久化到输出目录（启动失败也必须保留）。"""
    path = os.path.join(output_dir, f"{label}_batch.mzbatch")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(batch_xml)
    return path


def _verify_final_rt(csv_files: list[str], rt_start, rt_end) -> None:
    bounds = _validate_rt_range(rt_start, rt_end)
    if bounds is None:
        return
    for path in csv_files:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames or []
            columns = [c for c in ("rt", "retention time", "row retention time", "rt_range:min", "rt_range:max")
                       if c in fields]
            if not columns:
                raise RuntimeError(f"Cannot verify requested RT range: no RT column in {path}")
            for row in reader:
                for column in columns:
                    value = float(row[column])
                    if not math.isfinite(value) or not bounds[0] - 1e-6 <= value <= bounds[1] + 1e-6:
                        raise RuntimeError(f"MZmine exported RT outside requested range {bounds}: {column}={value}")


def _write_run_parameters(path: str, requested_version: str, log_version: str,
                          run_parameters: dict | None,
                          serialized_parameters: dict | None = None,
                          observed_parameters: dict | None = None,
                          parameter_audit: list | None = None,
                          critical_mismatches: list | None = None) -> None:
    """写运行参数证据，明确区分"请求参数"与"软件回读值"。

    MZmine 批处理不提供完整的参数回读通道，因此 effective 值只能来自落盘的 batch
    XML（serialized）；只有运行日志真实打印过的关键参数才记为 observed，其余明确
    标为 unverified，脚本不能把写入 XML 等同于软件确认生效。
    """
    payload = {
        "mzmine_version_requested": requested_version,
        "mzmine_version_from_run_log": log_version,
        "version_source": "run_log" if log_version != "unknown" else "unknown",
        "requested_parameters": run_parameters or {},
        "serialized_parameters": serialized_parameters or {},
        "observed_parameters": observed_parameters or {},
        "parameter_audit": parameter_audit or [],
        "critical_mismatches": critical_mismatches or [],
        "effective_parameters_source": (
            "serialized batch XML; observed from MZmine run log where printed; "
            "otherwise unverified"
        ),
        "software_readback": bool(observed_parameters),
        "note": "requested 为调用方传入值；serialized 为落盘 XML；observed 为日志回读。"
                "未回读的字段为 unverified，勿仅凭退出码判成功",
    }
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True,
                      default=str)
    except OSError:
        pass


def _mass_detection_steps(version: str, detector_name: str, ms1_noise: float,
                          ms2_noise: float, step_start: int,
                          wavelet_scale_level: int = 30,
                          wavelet_window_pct: float = 50.0,
                          rt_start: float | None = None,
                          rt_end: float | None = None) -> str:
    """生成 MassDetection 步骤 XML 片段。

    双版本统一: 3.9.0 与 4.x 的 MassDetectionParameters 均含 "Scan filters"/"MS level
    filter"（jar 字节码实证，2026-08-18），故两版本都按 MS level 拆分 MS1/MS2 两步，
    使 ms2_noise 在 3.x 同样生效（旧实现 3.x 单步无过滤、ms2_noise 静默失效）。
    step_start 为第一步编号（导入恒为 Step 1）。

    rt_start/rt_end 只作用于 MS1（MS1 检测是下游构建与最终特征的入口）；MS2 全 RT
    兼容，不写 retention_time。

    wavelet 检测器（"Wavelet transform"）官方参数还有 "Scale level"（Integer）与
    "Wavelet window size (%)"（Percent），两版构造器均无内嵌默认值——不显式写入时
    WaveletMassDetector 直接拆箱 NPE（实测字节码确认，G5）。30 / 50.0 为工程默认
    （MZmine 2 惯例），按数据可调。Centroid / Exact mass 仅需 Noise level（与官方一致）。
    """
    detector_extra = ""
    if detector_name == "Wavelet transform":
        # PercentParameter 内部为 0-1 分数：50% 序列化为 0.5（实测 4.7.30，
        # 写 "50.0" 会触发 "value must be in the range 0.0 - 100.0%" 校验失败）
        detector_extra = f"""
                <parameter name="Scale level">{wavelet_scale_level}</parameter>
                <parameter name="Wavelet window size (%)">{wavelet_window_pct / 100}</parameter>"""
    detector_module = f"""
        <parameter name="Mass detector" selected_item="{detector_name}">
            <module name="{detector_name}">
                <parameter name="Noise level">{{noise}}</parameter>{detector_extra}
            </module>
        </parameter>"""

    ms1_step = detector_module.replace("{noise}", str(ms1_noise))
    ms2_step = detector_module.replace("{noise}", str(ms2_noise))
    ms1_filters = _scan_filter_xml(1, rt_start, rt_end)
    ms2_filters = _scan_filter_xml(2)
    return f"""
    <!-- ===== Step {step_start}: MS1 质量检测（centroiding） ===== -->
    <batchstep method="io.github.mzmine.modules.dataprocessing.featdet_massdetection.MassDetectionModule"
               parameter_version="1">
        <parameter name="Raw data files" type="BATCH_LAST_FILES"/>
        <!-- ScanSelectionParameter XML 序列化实测（2026-08-18, 4.7.30）:
             新格式子元素需 selected="<选项 unique id>"（MS1 的 id 为 "MS1, level = 1"，
             旧代码写 "MS1" 被静默忽略、过滤回落 All MS levels——MS1/MS2 拆分从未真正生效）；
             legacy 数字格式 <ms_level>N</ms_level> 两版本均可解析，选用之。
             RT 约束只用 retention_time/min/max（4.3 ScanSelectionParameter.java:186 读取），
             写 rt_range 字符串会被静默忽略 -->
{ms1_filters}{ms1_step}
    </batchstep>

    <!-- ===== Step {step_start + 1}: MS2 质量检测（全 RT 兼容，不写 retention_time） ===== -->
    <batchstep method="io.github.mzmine.modules.dataprocessing.featdet_massdetection.MassDetectionModule"
               parameter_version="1">
        <parameter name="Raw data files" type="BATCH_LAST_FILES"/>
{ms2_filters}{ms2_step}
    </batchstep>"""


def _resolve_mzmine_cli_token() -> str | None:
    """按环境变量或默认文件解析 MZmine 4.x 无头 CLI Token（不打印凭据）。"""
    direct = os.environ.get("MZMINE_CLI_TOKEN", "").strip()
    if direct:
        return direct
    token_file = os.environ.get("MZMINE_CLI_TOKEN_FILE", "").strip() or os.path.expanduser("~/.mzmine/cli_token.txt")
    if not os.path.isfile(token_file):
        return None
    try:
        with open(token_file, encoding="utf-8-sig") as handle:
            raw = handle.read()
    except OSError:
        return None
    lines = [ln.strip().strip("`").strip() for ln in raw.splitlines()
             if ln.strip() and not ln.strip().startswith("```")]
    lines = [ln for ln in lines if ln]
    return lines[0] if len(lines) == 1 and " " not in lines[0] else None


def _redact_secret(text: str, secret: str | None) -> str:
    """将日志与异常消息中的 CLI Token 替换为占位符。"""
    if secret and text:
        return text.replace(secret, "<REDACTED_CLI_TOKEN>")
    return text


def _build_mzmine_cmd(binary: str, batch_file: str, version: str,
                      mzmine_memory: str = "none", mzmine_temp: str | None = None,
                      mzmine_user: str | None = None,
                      threads: int | None = None,
                      ignore_parameter_warnings: bool = True,
                      cli_token: str | None = None) -> list[str]:
    """按版本族构建 MZmine 命令行。--ignore-parameter-warnings、-user 与 --cli-token 仅 4.x 适用。"""
    cmd = [binary, "-batch", batch_file]
    if version == "4" and ignore_parameter_warnings:
        cmd.append("--ignore-parameter-warnings")
    if mzmine_memory:
        cmd.extend(["-m", mzmine_memory])
    if mzmine_temp:
        cmd.extend(["-t", os.path.abspath(mzmine_temp)])
    if mzmine_user:
        if version == "4":
            cmd.extend(["-user", os.path.abspath(mzmine_user)])
        else:
            print("  [警告] MZmine 3.x 无需用户认证，忽略 mzmine_user 参数", file=sys.stderr)
    elif cli_token and version == "4":
        cmd.extend(["--cli-token", cli_token])
    if threads is not None:
        cmd.extend(["--threads", str(threads)])
    return cmd


def _effective_threads(version: str, n_files: int, threads: int | None) -> int | None:
    """4.x 多文件并发导入的安全线程数（用户决策 2026-08-18）。

    实测（2026-08-18, 4.7.30 conda 版）: 双文件并发导入（threads=4）触发 JVM SIGSEGV
    （hs_err: SIGSEGV in dlerror, libdl.so.2，发生于两个 MSDKmzMLImportTask 并发解析时），
    threads=1 稳定。官方文档仅把线程数作为性能参数、未提及此缺陷，故本机对策为
    version=4 且多文件且未显式传 threads 时强制 1；显式传参则尊重用户。
    """
    if version == "4" and threads is None and n_files > 1:
        print("  [提示] MZmine 4.x 多文件并发导入存在 mzML 解析并发 bug（实测 JVM SIGSEGV），"
              "已强制 threads=1；如需并行请显式传 threads 参数")
        return 1
    return threads


_MZMINE_NOISE_MARKERS = (
    "ResponseProcessCookies -- Invalid cookie header:",
)


def _detect_available_memory_bytes() -> int | None:
    """探测当前进程可用内存上限（兼容 cgroup v2/v1 配额与宿主机物理内存）。"""
    candidates: list[int] = []

    def _parse_limit(path: str) -> None:
        try:
            raw = open(path, encoding="utf-8").read().strip()
        except OSError:
            return
        if not raw or raw == "max":
            return
        try:
            val = int(raw)
        except ValueError:
            return
        # cgroup v1 常见无限制哨兵值（约 2^63）
        if 0 < val < (1 << 60):
            candidates.append(val)

    # cgroup v2: 按当前进程所属路径逐级向上查找 memory.max
    try:
        cg_lines = open("/proc/self/cgroup", encoding="utf-8").read().splitlines()
    except OSError:
        cg_lines = []
    for line in cg_lines:
        parts = line.split(":", 2)
        if len(parts) == 3 and parts[0] == "0":
            rel = parts[2].strip("/")
            cur = os.path.join("/sys/fs/cgroup", rel) if rel else "/sys/fs/cgroup"
            while True:
                _parse_limit(os.path.join(cur, "memory.max"))
                if os.path.normpath(cur) == "/sys/fs/cgroup":
                    break
                parent = os.path.dirname(cur)
                if parent == cur:
                    break
                cur = parent

    _parse_limit("/sys/fs/cgroup/memory.max")
    _parse_limit("/sys/fs/cgroup/memory/memory.limit_in_bytes")

    try:
        for line in open("/proc/meminfo", encoding="utf-8"):
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                if kb > 0:
                    candidates.append(kb * 1024)
                break
    except (OSError, ValueError, IndexError):
        pass

    return min(candidates) if candidates else None


def _safe_mzmine_heap_mb(mem_limit_bytes: int | None) -> int | None:
    """按可用配额为 JVM 预留内存映射页缓存空间（默认 45%，上限 32 GB）。"""
    if mem_limit_bytes is None or mem_limit_bytes <= 0:
        return None
    total_mb = mem_limit_bytes // (1024 * 1024)
    if total_mb <= 0:
        return None
    heap_mb = min(32768, max(2048, int(total_mb * 0.45)))
    # 若容器本身配额极小，不超过配额的 60%
    max_allowed = max(1, int(total_mb * 0.60))
    return min(heap_mb, max_allowed)


def _build_mzmine_java_tool_options(
    *,
    tmp_home: str | None = None,
    tmp_dir: str | None = None,
    mem_limit_bytes: int | None = None,
    existing_opts: str | None = None,
) -> str:
    """构造 MZmine 启动用 JAVA_TOOL_OPTIONS（保留已有参数并补齐堆上限与临时目录）。"""
    base = (os.environ.get("JAVA_TOOL_OPTIONS", "") if existing_opts is None else existing_opts).strip()
    parts = [base] if base else []
    if "-Xverify:" not in base:
        parts.append("-Xverify:none")
    if tmp_home and "-Duser.home=" not in base:
        parts.append(f"-Duser.home={tmp_home}")
    if tmp_dir and "-Djava.io.tmpdir=" not in base:
        parts.append(f"-Djava.io.tmpdir={os.path.abspath(tmp_dir)}")
    if "-Xmx" not in base:
        heap_mb = _safe_mzmine_heap_mb(mem_limit_bytes)
        if heap_mb is not None:
            parts.append(f"-Xmx{heap_mb}m")
    return " ".join(parts)


def _filter_mzmine_noise(text: str) -> str:
    """过滤无诊断价值的 HTTP Cookie 警告，突出真实任务与内存日志。"""
    if not text:
        return ""
    kept = [
        line for line in text.splitlines()
        if not any(marker in line for marker in _MZMINE_NOISE_MARKERS)
    ]
    return "\n".join(kept).strip() or text.strip()


def _format_mzmine_oom_hint(
    returncode: int,
    mem_limit_bytes: int | None,
    heap_mb: int | None,
    batch_file: str,
) -> str:
    """识别退出码 137/-9（SIGKILL，常见于内存配额超限）并生成可读诊断。"""
    if returncode not in (137, -9):
        return ""
    file_count = 0
    total_bytes = 0
    try:
        batch_text = open(batch_file, encoding="utf-8", errors="replace").read()
        for match in re.findall(r"<file>([^<]+)</file>", batch_text):
            fp = match.strip()
            if fp and os.path.isfile(fp):
                file_count += 1
                total_bytes += os.path.getsize(fp)
    except OSError:
        pass
    details = []
    if mem_limit_bytes is not None:
        details.append(f"探测内存配额 {mem_limit_bytes / (1024 ** 3):.1f} GB")
    if heap_mb is not None:
        details.append(f"JVM 堆上限 {heap_mb} MB")
    if file_count > 0:
        details.append(f"输入 {file_count} 个文件共 {total_bytes / (1024 ** 3):.2f} GB")
    meta = f"（{'，'.join(details)}）" if details else ""
    return (
        f"进程疑似因内存超限被系统强杀（退出码 {returncode} / SIGKILL）{meta}。"
        "若输入为未质心化轮廓谱，建议上游改用质心谱（peak_picking=true）、减小批处理规模，"
        "或核查用户组内存配额。"
    )


def _write_error_txt(output_dir: str, label: str,
                     result: subprocess.CompletedProcess,
                     secret: str | None = None,
                     oom_hint: str = "") -> None:
    """失败时写 error.txt（退出码 + OOM 诊断 + 过滤噪声后的 stderr/stdout 尾部）。"""
    try:
        raw = _redact_secret(((result.stderr or "") + (result.stdout or "")).strip(), secret)
        tail = _filter_mzmine_noise(raw)[-2000:]
        with open(os.path.join(output_dir, "error.txt"), "w", encoding="utf-8") as f:
            f.write(f"MZmine {label} 批处理失败 (退出码 {result.returncode})\n\n")
            if oom_hint:
                f.write(oom_hint + "\n\n")
            f.write(tail)
    except OSError:
        pass


def _write_quality_summary(output_dir: str, label: str, csv_files: list[str]) -> None:
    """成功后写 {label}_quality_summary.txt（诊断性，非门控）。

    MZmine 批处理不输出峰计数，从导出 CSV 计算：n_features / m/z 范围 / RT 范围 /
    强度统计——XCMS 质量摘要的诚实等价物。解析失败仅告警，不阻断主流程。

    D2 计数契约：完整 MS1 视图与配对 MS2 视图（``*_quant_full.csv``）共享 ID 空间，
    唯一 MS1 计数只取可确定的 full view，绝不把两个视图相加；无唯一 full view 时
    明确 unavailable。
    """

    def _col_index(header: list[str], keyword: str) -> int | None:
        for i, c in enumerate(header):
            if keyword.lower() in c.lower():
                return i
        return None

    def _num(fields: list[str], i: int | None):
        if i is None:
            return None
        try:
            return float(fields[i])
        except (IndexError, ValueError, TypeError):
            return None

    # 4.7.30 默认 CSV 导出含带逗号的引号字段（联合对齐的原始峰描述等），
    # 朴素 split(",") 会错列（G9, 2026-08-18 实测: 52 字段 vs 表头 48），
    # 必须用 csv.reader 解析。
    try:
        ordered = sorted(csv_files)
        full_tables = [path for path in ordered if not path.endswith("_quant_full.csv")]
        paired_tables = [path for path in ordered if path.endswith("_quant_full.csv")]
        stat_tables = full_tables or paired_tables
        mz_vals: list[float] = []
        rt_vals: list[float] = []
        inten_vals: list[float] = []
        per_file: list[str] = []
        rate_vals: list[float] = []
        n_aligned: list[int] = []
        n_extra: list[int] = []
        n_detected = 0
        n_estimated = 0
        full_rows = 0
        paired_rows = 0
        full_id_sets: list[set] = []
        for path in stat_tables:
            with open(path, encoding="utf-8", errors="replace", newline="") as f:
                rows_iter = [row for row in csv.reader(f) if row and any(
                    cell.strip() for cell in row)]
            if not rows_iter:
                continue
            header = rows_iter[0]
            # m/z 列: 优先 "m/z"（旧格式），其次 MZmine 4.7.30 的 "mz_range:min"/"mz"
            idx_mz = _col_index(header, "m/z") or _col_index(header, "mz_range:min") \
                or _col_index(header, ":mz") or _col_index(header, "mz")
            # RT 列: "retention time"（旧格式）或 4.7.30 的 "rt_range:min"/"rt"
            idx_rt = _col_index(header, "retention time") or _col_index(header, "rt_range:min") \
                or _col_index(header, "rt")
            idx_inten = _col_index(header, "height")
            if idx_inten is None:
                idx_inten = _col_index(header, "intensity")
            idx_rate = _col_index(header, "alignment_scores:rate")
            idx_n_aligned = _col_index(header, "alignment_scores:aligned_features_n")
            idx_n_extra = _col_index(header, "alignment_scores:align_extra_features")
            idx_states = [i for i, c in enumerate(header)
                          if c.lower().endswith(":feature_state")]
            idx_id = next((i for i, c in enumerate(header)
                           if c.strip().lower() in {"id", "feature_id", "row id", "row_id"}), None)
            file_ids: set = set()
            rows = 0
            for fields in rows_iter[1:]:
                rows += 1
                if idx_id is not None and idx_id < len(fields):
                    file_ids.add(fields[idx_id].strip())
                v = _num(fields, idx_mz)
                if v is not None:
                    mz_vals.append(v)
                v = _num(fields, idx_rt)
                if v is not None:
                    rt_vals.append(v)
                v = _num(fields, idx_inten)
                if v is not None:
                    inten_vals.append(v)
                v = _num(fields, idx_rate)
                if v is not None:
                    rate_vals.append(v)
                v = _num(fields, idx_n_aligned)
                if v is not None:
                    n_aligned.append(v)
                v = _num(fields, idx_n_extra)
                if v is not None:
                    n_extra.append(v)
                for i in idx_states:
                    if i < len(fields):
                        st = fields[i].strip().upper()
                        if st == "DETECTED":
                            n_detected += 1
                        elif st == "ESTIMATED":
                            n_estimated += 1
            if path in full_tables:
                full_rows += rows
                full_id_sets.append(file_ids)
            per_file.append(f"  {os.path.basename(path)}: {rows} 特征"
                            + (" [paired MS2]" if path in paired_tables else " [full MS1]"))
        # paired 视图单独计数，绝不并入 full MS1 的质量统计或唯一计数。
        for path in paired_tables:
            try:
                with open(path, encoding="utf-8", errors="replace", newline="") as f:
                    rows_iter = [row for row in csv.reader(f) if row and any(
                        cell.strip() for cell in row)]
            except OSError:
                continue
            paired_rows += max(0, len(rows_iter) - 1)
        # 唯一 MS1 计数只在恰好一个 full view 时可确定；多个 full view 的 row ID
        # 各自独立（常从 1 开始），相加会制造重复计数。
        unique_full = None
        if len(full_tables) == 1:
            unique_full = len(full_id_sets[0]) if full_id_sets and full_id_sets[0] else full_rows
        out = [f"MZmine {label} 质量摘要（诊断性，非门控）", ""]
        if not full_tables and paired_tables:
            out.append(f"特征总数(paired MS2 行数): {paired_rows}")
        else:
            out.append(f"特征总数(full MS1 行数): {full_rows}")
        if unique_full is not None:
            out.append(f"唯一 MS1 特征数: {unique_full}")
        else:
            out.append("唯一 MS1 特征数: unavailable（full view 不唯一，多个视图不能相加）")
        if paired_tables:
            out.append(f"配对 MS2 特征数: {paired_rows}（不得与 full MS1 相加）")
        if mz_vals:
            out.append(f"m/z 范围: {min(mz_vals):.4f} - {max(mz_vals):.4f}")
        if rt_vals:
            out.append(f"RT 范围 (min): {min(rt_vals):.4f} - {max(rt_vals):.4f}")
        if inten_vals:
            med = sorted(inten_vals)[len(inten_vals) // 2]
            out.append(f"强度: min={min(inten_vals):.0f}, median={med:.0f}, "
                       f"max={max(inten_vals):.0f}")
        # 对齐质量列（MZmine 4.x CSV 导出自带；仅当列存在时统计，缺失则跳过）
        if rate_vals:
            out.append(f"对齐率: median={sorted(rate_vals)[len(rate_vals)//2]:.3f}, "
                       f"min={min(rate_vals):.3f}, max={max(rate_vals):.3f}")
        if n_aligned:
            out.append(f"对齐特征数: median={sorted(n_aligned)[len(n_aligned)//2]:.0f}")
        if n_extra:
            out.append(f"额外特征数: median={sorted(n_extra)[len(n_extra)//2]:.0f}")
        if n_detected or n_estimated:
            out.append(f"峰状态: DETECTED={n_detected}, ESTIMATED(gap填充)={n_estimated}")
        out.append("分文件:")
        out.extend(per_file)
        with open(os.path.join(output_dir, f"{label}_quality_summary.txt"),
                  "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
    except Exception as e:  # noqa: BLE001 诊断文件失败不阻断主流程
        print(f"  [警告] 质量摘要生成失败: {e}")


def _write_mzmine_provenance(output_dir: str, label: str, csv_files: list[str]):
    """从 MZmine 原生导出提取测量状态，写 ``_provenance/`` 与 feature views。

    状态必须在任何显式定量列裁剪之前、按原生 ``:feature_state`` 列读取；没有该列的
    旧导出一律 unknown，绝不因为数值有限就宣称 detected。full MS1 与 paired MS2
    视图分别登记，唯一计数不求和。身份或来源契约失败不能作为成功输出继续。
    """
    try:
        from src.measurement_provenance import (
            build_feature_view,
            feature_view_counts,
            measurement_state_from_frame,
            write_feature_views,
            write_measurement_provenance,
        )
        from src.table_contracts import normalize_feature_table, read_table
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("MZmine measurement provenance module unavailable") from exc

    full_tables = [path for path in csv_files if not path.endswith("_quant_full.csv")]
    paired_tables = [path for path in csv_files if path.endswith("_quant_full.csv")]
    namespace = f"mzmine:{os.path.realpath(output_dir)}:{label}"
    views: list[dict] = []
    try:
        for path in full_tables:
            try:
                frame, samples = normalize_feature_table(read_table(path), require_samples=False)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"MZmine provenance cannot bind feature table {path}") from exc
            states = measurement_state_from_frame(frame, samples)
            result = write_measurement_provenance(
                frame, samples, output_dir, source_path=path, states=states,
                kind="ms1_full", namespace=namespace,
                operations={"producer": "mzmine", "label": label, "quantity": "area",
                            "intensity_scale": "linear", "rt_unit": "seconds"},
            )
            views.append(result["view"])
        for path in paired_tables:
            try:
                frame, samples = normalize_feature_table(read_table(path), require_samples=False)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"MZmine provenance cannot bind paired table {path}") from exc
            mgf = path.removesuffix("_quant_full.csv") + ".mgf"
            views.append(build_feature_view(
                view_id=f"{namespace}:ms2_paired", path=path, kind="ms2_paired",
                feature_ids=frame.feature_id.tolist(), sample_ids=samples,
                namespace=namespace, quantity="area", intensity_scale="linear",
                rt_unit="seconds",
                extra={"mgf_path": mgf if os.path.isfile(mgf) else ""}))
        if not views:
            return None
        write_feature_views(output_dir, views)
        counts = feature_view_counts(views)
        print(f"  [provenance] feature views: unique MS1={counts['unique_ms1_features']}, "
              f"paired MS2={counts['ms2_paired_features']}")
        return {"feature_views": views, "counts": counts}
    except Exception as exc:  # noqa: BLE001 伴随产物失败不改写已成功的提峰结论
        raise RuntimeError("MZmine measurement provenance contract failed") from exc


def _run_mzmine_batch(binary: str, batch_file: str, version: str, label: str,
                      output_dir: str, suffix: str,
                      mzmine_memory: str = "none", mzmine_temp: str | None = None,
                      mzmine_user: str | None = None,
                      threads: int | None = None,
                      ignore_parameter_warnings: bool = True,
                      run_parameters: dict | None = None) -> list[str]:
    """执行 MZmine 批处理并校验产物（收拢 4 工具重复的 subprocess 逻辑）。

    成功返回产出 CSV 列表并写质量摘要。失败写 error.txt：
      - 认证被拦截（仅 4.x）抛 _MZmineAuthError，由 _impl 转换为阶段可见失败
      - 其余抛 RuntimeError

    运行证据（无论成功/失败/启动失败都保留）:
      - ``{label}_mzmine_log.txt``: 完整 stdout+stderr；启动失败写异常摘要
      - ``{label}_parameters.json``: requested / serialized(落盘 XML) / observed(日志回读)
        三段审计；未回读字段标 unverified，关键范围参数不一致时显式失败
      - batch XML 由 ``_write_batch_xml`` 在调用本函数前写入输出目录
    """
    # MCP 注册面使用 mzuser_file，而底层实现历史上使用 mzmine_user；
    # 环境变量便于在无交互运行时注入认证文件，不把凭据写入计划 JSON。
    if not mzmine_user:
        mzmine_user = os.environ.get("MZMINE_USER_FILE") or None
    import tempfile as _tempfile
    cli_token = None if mzmine_user else _resolve_mzmine_cli_token()
    mem_limit_bytes = _detect_available_memory_bytes()
    heap_mb = _safe_mzmine_heap_mb(mem_limit_bytes)
    log_path = os.path.join(output_dir, f"{label}_mzmine_log.txt")
    params_path = os.path.join(output_dir, f"{label}_parameters.json")
    print(f"  执行 MZmine 批处理（{label}）...")
    try:
        with contextlib.ExitStack() as stack:
            effective_temp = mzmine_temp or stack.enter_context(
                _tempfile.TemporaryDirectory(prefix="moa_mz_tmp_")
            )
            cmd = _build_mzmine_cmd(
                binary, batch_file, version, mzmine_memory, effective_temp, mzmine_user, threads,
                ignore_parameter_warnings=ignore_parameter_warnings,
                cli_token=cli_token,
            )
            if cli_token and version == "4" and sys.platform.startswith("linux"):
                import shutil as _shutil
                tmp_home = stack.enter_context(_tempfile.TemporaryDirectory(prefix="moa_mz_home_"))
                run_env = {
                    **os.environ,
                    "JAVA_TOOL_OPTIONS": _build_mzmine_java_tool_options(
                        tmp_home=tmp_home,
                        tmp_dir=effective_temp,
                        mem_limit_bytes=mem_limit_bytes,
                    ),
                    "XDG_DATA_HOME": os.path.join(tmp_home, ".local", "share"),
                }
                if _shutil.which("dbus-run-session") and _shutil.which("gnome-keyring-daemon"):
                    exec_cmd = [
                        "dbus-run-session", "--", "sh", "-c",
                        'eval "$(printf "\\n" | gnome-keyring-daemon --unlock --components=secrets 2>/dev/null || true)"; exec "$@"',
                        "_", *cmd,
                    ]
                else:
                    exec_cmd = cmd
                result = subprocess.run(exec_cmd, capture_output=True, text=True, env=run_env)
            else:
                run_env = {
                    **os.environ,
                    "JAVA_TOOL_OPTIONS": _build_mzmine_java_tool_options(
                        tmp_dir=effective_temp,
                        mem_limit_bytes=mem_limit_bytes,
                    ),
                }
                result = subprocess.run(cmd, capture_output=True, text=True, env=run_env)
    except OSError as exc:
        # 启动失败（二进制不可执行/不存在）也保留日志与参数证据
        try:
            with open(log_path, "w", encoding="utf-8") as handle:
                handle.write(f"MZmine {label} 启动失败: {exc}\n")
        except OSError:
            pass
        _write_run_parameters(
            params_path, version, "unknown", run_parameters,
            serialized_parameters=_collect_serialized_parameters(batch_file),
        )
        raise
    stderr_text = _redact_secret(result.stderr or "", cli_token)
    stdout_text = _redact_secret(result.stdout or "", cli_token)
    combined = stderr_text + stdout_text
    try:
        with open(log_path, "w", encoding="utf-8") as handle:
            handle.write(combined)
    except OSError:
        pass
    log_version = _extract_mzmine_version_from_log(combined)
    serialized_parameters = _collect_serialized_parameters(batch_file)
    observed_parameters = _collect_observed_parameters(combined)
    parameter_audit, critical_mismatches = _audit_parameters(
        run_parameters, serialized_parameters, observed_parameters)
    _write_run_parameters(
        params_path, version, log_version, run_parameters,
        serialized_parameters=serialized_parameters,
        observed_parameters=observed_parameters,
        parameter_audit=parameter_audit,
        critical_mismatches=critical_mismatches,
    )
    if log_version != "unknown":
        print(f"  MZmine 精确版本（运行日志）: {log_version}")
    auth_failure = any(kw.lower() in combined.lower() for kw in _AUTH_KEYWORDS)
    fatal_log = any(marker in combined for marker in (
        "SEVERE", "Error while running batch", "MissingMassListException",
        "java.util.concurrent.CancellationException",
    ))
    if result.returncode == 0 and (auth_failure or fatal_log):
        _write_error_txt(output_dir, label, result, secret=cli_token)
        if auth_failure:
            raise _MZmineAuthError(combined[-2000:])
        raise RuntimeError(f"MZmine {label} 失败：退出码为 0 但日志包含致命错误: {combined[-1000:]}")
    if result.returncode != 0:
        oom_hint = _format_mzmine_oom_hint(
            result.returncode, mem_limit_bytes, heap_mb, batch_file,
        )
        _write_error_txt(output_dir, label, result, secret=cli_token, oom_hint=oom_hint)
        stderr_clean = _filter_mzmine_noise(stderr_text)
        print(f"  [stderr] {stderr_clean[-500:]}")
        if any(kw.lower() in combined.lower() for kw in _AUTH_KEYWORDS):
            raise _MZmineAuthError((stderr_clean or _filter_mzmine_noise(combined))[-2000:])
        tail = (stderr_clean or _filter_mzmine_noise(combined)).strip()[-1000:]
        msg = f"MZmine {label} 失败 (退出码 {result.returncode})"
        if oom_hint:
            msg = f"{msg}: {oom_hint}"
            raise RuntimeError(f"{msg}\n{tail}" if tail else msg)
        raise RuntimeError(f"{msg}: {tail}" if tail else msg)
    if critical_mismatches:
        # 关键参数在运行日志中与请求/序列化值不一致：该步骤不可用于下游，
        # 保留错误证据并显式失败，而不是只凭退出码 0 报告方法已落实。
        _write_error_txt(output_dir, label, result, secret=cli_token)
        raise RuntimeError(
            f"MZmine {label} 参数审计失败（实际加载值与请求不一致）: "
            + json.dumps(critical_mismatches, ensure_ascii=False))
    csv_files = sorted(glob.glob(os.path.join(output_dir, f"feature_table_{suffix}_*.csv")))
    if not csv_files:
        raise RuntimeError(
            f"[MZmine-{label}] 处理退出码为 0 但未生成任何特征表 CSV，请检查 MZmine 日志"
        )
    for csv_file in csv_files:
        _validate_feature_csv(csv_file)
    _write_quality_summary(output_dir, label, csv_files)
    _write_mzmine_provenance(output_dir, label, csv_files)
    return csv_files


def _read_feature_rows(table: str) -> list:
    """读取特征表 CSV（保留 4.7.30 的带逗号引号字段，须用 csv.DictReader）。"""
    with open(table, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _feature_row_ids(rows: list) -> list:
    """提取 MZmine 各导出的 feature ID 列（CSV 导出为 id，FBMN 为 row ID/feature_id）。"""
    return [row.get("id") or row.get("row ID") or row.get("feature_id") for row in rows]


def _validate_feature_geometry(rows: list, label: str) -> list:
    """校验单张特征表的 ID 唯一性与 m/z/RT 数值有效性，返回 ID 列表。"""
    ids = _feature_row_ids(rows)
    mz_values = [row.get("mz") or row.get("m/z") or row.get("mz_range:min") for row in rows]
    rt_values = [
        row.get("rt") or row.get("retention time") or row.get("rt_range:min")
        for row in rows
    ]
    try:
        valid_mz = all(math.isfinite(float(value)) and float(value) > 0 for value in mz_values)
        valid_rt = all(math.isfinite(float(value)) and float(value) >= 0 for value in rt_values)
    except (TypeError, ValueError):
        valid_mz = valid_rt = False
    if not rows or not all(ids) or len(set(ids)) != len(ids) or not valid_mz or not valid_rt:
        raise RuntimeError(f"{label} 缺少有效的 feature ID、m/z 或 RT")
    return ids


def _validate_ms2_exports(csv_files: list[str], require_full_ms1: bool = False) -> None:
    """分别校验官方 LC-MS/MS 导出的完整 MS1 与配对 MS2 双视图。

    两类产物的契约不同，不能混在同一循环里：
      - 完整 MS1 表 ``feature_table_{suffix}_{}.csv``：导出全部特征行，ID 唯一、m/z/RT 有效；
      - 配对 MS2 表 ``*_quant_full.csv`` 与同名 ``.mgf``：同一特征列表导出，row ID/FEATURE_ID
        集合一致且无重复，并且每个配对 ID 都存在于完整 MS1 表（共享 ID 空间）。
    ``require_full_ms1=True`` 时缺少完整 MS1 表直接失败；默认兼容逐文件 ADAP 配对导出。deliberate paired-only
    scope（``export_ms1_full=False``）调用方传 False，此时只校验配对视图。
    """
    full_tables = [table for table in csv_files if not table.endswith("_quant_full.csv")]
    paired_tables = [table for table in csv_files if table.endswith("_quant_full.csv")]
    full_ids: set = set()
    for table in full_tables:
        full_ids.update(_validate_feature_geometry(
            _read_feature_rows(table), "MZmine 完整 MS1 特征表"))
    if require_full_ms1 and not full_tables:
        raise RuntimeError("MZmine LC-MS/MS 缺少完整 MS1 特征表 (feature_table_*_*.csv)")
    if not paired_tables:
        raise RuntimeError("MZmine LC-MS/MS 缺少配对 FBMN CSV/MGF")
    from src.tools.shared.mgf import read_spectra

    for table in paired_tables:
        mgf = table.removesuffix("_quant_full.csv") + ".mgf"
        if not os.path.isfile(mgf):
            raise RuntimeError(f"MZmine LC-MS/MS 缺少 MGF: {mgf}")
        ids = _validate_feature_geometry(_read_feature_rows(table), "MZmine LC-MS/MS CSV")
        try:
            spectra = list(read_spectra(mgf))
        except ValueError as exc:
            raise RuntimeError(f"MZmine LC-MS/MS MGF 无效: {exc}") from exc
        spectrum_ids = [spectrum.feature_id for spectrum in spectra]
        if (len(set(spectrum_ids)) != len(spectrum_ids) or set(ids) != set(spectrum_ids)):
            raise RuntimeError("MZmine LC-MS/MS CSV/MGF ID 不匹配或重复")
        if full_ids and not set(ids) <= full_ids:
            raise RuntimeError("MZmine LC-MS/MS 配对 ID 不在完整 MS1 特征表的 ID 集合中")


def _build_gridmass_batch_xml(
    mzml_files: list,
    output_dir: str,
    min_height: float,
    mz_tolerance: float,
    min_peak_width: float,
    max_peak_width: float,
    smoothing_time: float,
    smoothing_mz: float,
    false_positive_ratio: float,
    ignore_times: str | None,
    suffix: str,
) -> str:
    """
    构建仅包含 GridMass 峰检测和导出的 MZmine 批处理 XML。
    MZmine 4.x 使用模块的 Java 全限定类名作为 method 属性。
    兼容 MZmine 4.7.x+，通过 --ignore-parameter-warnings 容忍版本间参数差异。
    """

    # "False+: Ignore times" 参数在本机 MZmine 4.7.30 中仍存在（格式 "time1-time2, time3-time4"）。
    # None 时不写入，MZmine 使用默认 "0-0"（不忽略任何时间区间）。
    ignore_times_element = ""
    if ignore_times:
        ignore_times_element = (
            f'\n        <parameter name="False+: Ignore times">{ignore_times}</parameter>'
        )

    # 构造输入文件列表，MZmine 批处理中每个文件用 <file> 元素表示
    file_elements = "\n".join(
        f'        <file>{escape(os.path.abspath(f))}</file>' for f in mzml_files
    )
    peak_width_range_xml = _double_range_xml(
        "Min-max width time (min)", min_peak_width, max_peak_width)

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<batch>
    <!-- ===== Step 1: 导入原始数据 ===== -->
    <batchstep method="io.github.mzmine.modules.io.import_rawdata_all.AllSpectralDataImportModule"
               parameter_version="1">
        <parameter name="File names">
{file_elements}
        </parameter>
        <parameter name="Spectral library files"/>
    </batchstep>

    <!-- ===== Step 2: GridMass 2D 峰检测（4.x 需要 MZmine.io 认证；3.9.0 无认证）===== -->
    <batchstep method="io.github.mzmine.modules.dataprocessing.featdet_gridmass.GridMassModule"
               parameter_version="1">
        <parameter name="Raw data files" type="BATCH_LAST_FILES"/>
        <!-- 官方校验 "Grid Mass module is only suitable for MS level 1 data"；
             显式锁定 MS1（2026-08-18 补；ms_level 用 legacy 数字格式，新格式 selected
             属性需完整选项 id "MS1, level = 1" 才会生效） -->
        <parameter name="Scan filters">
            <ms_level>1</ms_level>
        </parameter>
        <parameter name="Minimum height">{min_height}</parameter>
        <parameter name="M/Z Tolerance">{mz_tolerance}</parameter>
        {peak_width_range_xml}
        <parameter name="Smoothing time (min)">{smoothing_time}</parameter>
        <parameter name="Smoothing m/z">{smoothing_mz}</parameter>
        <parameter name="False+: Intensity similarity ratio">{false_positive_ratio}</parameter>{ignore_times_element}
        <parameter name="Suffix">{suffix}</parameter>
    </batchstep>

    <!-- ===== Step 3: 导出特征表为 CSV（MZmine 4.x: CSVExportModularModule）===== -->
    <!-- 注意: 4.x 的 CSVExportModularModule 需要 MZmine.io 认证；3.9.0 无认证 -->
    <batchstep method="io.github.mzmine.modules.io.export_features_csv.CSVExportModularModule"
               parameter_version="1">
        <parameter name="Feature lists" type="BATCH_LAST_FEATURELISTS"/>
        <parameter name="Filename">
            <current_file>{output_dir}/feature_table_{suffix}_{{}}.csv</current_file>
        </parameter>
        <parameter name="Field separator">,</parameter>
    </batchstep>
</batch>
"""
    return xml


def _mzml_spectrum_mode(mzml_path: str) -> str:
    """Return profile, centroid, or unknown from mzML spectrum CV terms."""
    import xml.etree.ElementTree as ET
    try:
        for _event, elem in ET.iterparse(mzml_path, events=("end",)):
            if elem.tag.rsplit("}", 1)[-1] != "spectrum":
                continue
            for cv_param in elem.iter():
                if cv_param.tag.rsplit("}", 1)[-1] != "cvParam":
                    continue
                accession = cv_param.attrib.get("accession", "")
                name = cv_param.attrib.get("name", "").lower()
                if accession == "MS:1000128" or name == "profile spectrum":
                    return "profile"
                if accession == "MS:1000127" or name == "centroid spectrum":
                    return "centroid"
            return "unknown"
    except (OSError, ET.ParseError):
        return "unknown"
    return "unknown"


def _mzml_has_profile_spectrum(mzml_path: str) -> bool:
    """Compatibility helper returning True only for confirmed profile data."""
    return _mzml_spectrum_mode(mzml_path) == "profile"


def _resolve_adap_mass_detector(mzml_files: list[str], requested: str = "auto") -> str:
    """Resolve detector while preserving unknown and mixed input evidence."""
    aliases = {
        "auto": None, "centroid": "Centroid", "exact_mass": "Exact mass",
        "exact mass": "Exact mass", "wavelet": "Wavelet transform",
        "wavelet transform": "Wavelet transform",
    }
    key = str(requested).strip().lower()
    if key not in aliases:
        raise ValueError("mass_detector 仅支持 'auto'、'centroid'、'exact_mass' 或 'wavelet'")
    modes = [_mzml_spectrum_mode(path) for path in mzml_files]
    known = {mode for mode in modes if mode != "unknown"}
    if len(known) > 1:
        raise ValueError("输入 mzML 同时包含 profile 和 centroid 谱，无法为全部文件选择单一质量检测器")
    detector = aliases[key]
    if detector is None:
        if not known:
            raise ValueError("无法从 mzML 谱图元数据确认 profile/centroid，请由 Agent B 明确选择 mass_detector")
        return "Exact mass" if "profile" in known else "Centroid"
    if known == {"profile"} and detector == "Centroid":
        raise ValueError("检测到 profile mzML，但显式选择了 centroid，请改用 exact_mass 或重新转换")
    if known == {"centroid"} and detector == "Exact mass":
        raise ValueError("检测到 centroid mzML，但显式选择了 exact_mass，请改用 centroid 或重新提供 profile")
    return detector


# Only names are stored here. Values come from the public implementation.
_LEGACY_PARAMETERS = (
    'min_height', 'mz_tolerance', 'min_peak_width', 'max_peak_width',
    'smoothing_time', 'smoothing_mz', 'false_positive_ratio', 'ignore_times',
    'rt_tolerance', 'mz_tol_align', 'wavelet_scale_level', 'wavelet_window_pct',
)

_MZMINE_WORKFLOWS = {
    "legacy": {
        "peak_detection": "GridMass 2D feature detection on MS1 only",
        "alignment": "RANSAC retention-time alignment (>=2 input files) then Join aligner",
        "gap_filling": "PeakFinder when gap_filling=True",
        "export": "CSVExportModularModule feature table; no MS2/MGF export",
    },
    "official": {
        "peak_detection": "ADAP Chromatogram Builder (MS1) then MinimumSearch feature resolver",
        "alignment": "Join aligner",
        "gap_filling": "PeakFinder when gap_filling=True",
        "export": "CSVExportModularModule feature table; optional GNPS FBMN MGF + paired CSV",
    },
}

# 仅声明 official 分支真实消费的参数名、语义与单位；数值默认和基础类型以 MCP 注册表为准。
_MZMINE_OFFICIAL_PARAMETERS = {
    "mass_detector": {"meaning": "mass detection algorithm: auto resolves profile input to Exact mass and centroided input to Centroid",
                      "unit": None},
    "ms1_noise_level": {"meaning": "MS1 mass detection noise level", "unit": "intensity"},
    "ms2_noise_level": {"meaning": "MS2 mass detection noise level", "unit": "intensity"},
    "min_consecutive_scans": {"meaning": "ADAP minimum consecutive scans above threshold", "unit": "scans"},
    "min_intensity_consecutive": {"meaning": "ADAP minimum intensity for consecutive scans", "unit": "intensity"},
    "min_absolute_height": {"meaning": "ADAP minimum absolute chromatogram height", "unit": "intensity"},
    "mz_tolerance_scan_to_scan": {"meaning": "ADAP scan-to-scan m/z accuracy, absolute part", "unit": "Da"},
    "mz_tolerance_scan_to_scan_ppm": {"meaning": "ADAP scan-to-scan m/z accuracy, relative part", "unit": "ppm"},
    "chromatographic_threshold": {"meaning": "MinimumSearch chromatographic threshold as a fraction of the chromatogram", "unit": "fraction 0-1"},
    "min_search_range_rt": {"meaning": "MinimumSearch minimum RT/mobility search range", "unit": "minutes"},
    "min_relative_height": {"meaning": "MinimumSearch minimum relative height", "unit": "fraction 0-1"},
    "min_feature_height": {"meaning": "MinimumSearch minimum absolute feature height", "unit": "intensity"},
    "min_ratio_peak_top_edge": {"meaning": "MinimumSearch minimum peak top/edge intensity ratio", "unit": "ratio"},
    "min_scans_per_peak": {"meaning": "MinimumSearch minimum data points per peak", "unit": "scans"},
    "peak_duration_min": {"meaning": "MinimumSearch peak duration lower bound", "unit": "minutes"},
    "peak_duration_max": {"meaning": "MinimumSearch peak duration upper bound", "unit": "minutes"},
    "rt_start": {"meaning": "Scan-filter retention-time lower bound applied to MS1 detection and ADAP; requires rt_end", "unit": "minutes"},
    "rt_end": {"meaning": "Scan-filter retention-time upper bound applied to MS1 detection and ADAP; requires rt_start", "unit": "minutes"},
    "isotope_mz_tol": {"meaning": "IsotopeFinder m/z tolerance, absolute part", "unit": "Da"},
    "isotope_mz_ppm_tol": {"meaning": "IsotopeFinder m/z tolerance, relative part", "unit": "ppm"},
    "isotope_rt_tol": {"meaning": "IsotopeGrouper RT tolerance; falls back to group_rt_tol when omitted", "unit": "minutes"},
    "isotope_max_charge": {"meaning": "IsotopeFinder/IsotopeGrouper maximum charge", "unit": "charge"},
    "isotope_monotonic_shape": {"meaning": "IsotopeGrouper monotonic shape requirement", "unit": None},
    "require_same_charge": {"meaning": "Join aligner requires the same charge state", "unit": None},
    "group_mz_tol": {"meaning": "Join aligner m/z tolerance, absolute part (also IsotopeGrouper intra-sample)", "unit": "Da"},
    "group_mz_ppm_tol": {"meaning": "Join aligner m/z tolerance, relative part (also IsotopeGrouper intra-sample)", "unit": "ppm"},
    "group_rt_tol": {"meaning": "Join aligner retention-time tolerance", "unit": "minutes"},
    "weight_mz": {"meaning": "Join aligner m/z weight in the match score", "unit": None},
    "weight_rt": {"meaning": "Join aligner RT weight in the match score", "unit": None},
    "gap_filling": {"meaning": "run PeakFinder after alignment; False exports the aligned list without gap filling", "unit": None},
    "gapfill_intensity_tol": {"meaning": "PeakFinder intensity tolerance", "unit": "fraction"},
    "gapfill_mz_tol": {"meaning": "PeakFinder m/z tolerance, absolute part", "unit": "Da"},
    "gapfill_rt_tol": {"meaning": "PeakFinder retention-time tolerance", "unit": "minutes"},
    "export_ms2": {"meaning": "export paired MS2 MGF and comprehensive CSV via GNPS FBMN", "unit": None},
    "export_ms2_format": {"meaning": "MS2 export format; only mgf is supported", "unit": None},
    "export_ms1_full": {"meaning": "also export the full MS1 feature table; False is a paired-only scope and requires export_ms2", "unit": None},
    "ms2_pairing_mz_tol": {"meaning": "MS1-to-MS2 precursor m/z tolerance, absolute part", "unit": "Da"},
    "ms2_pairing_mz_ppm_tol": {"meaning": "MS1-to-MS2 precursor m/z tolerance, relative part", "unit": "ppm"},
    "ms2_pairing_rt_tol": {"meaning": "MS2 pairing RT tolerance; ignored by MZmine when the filter mode is feature_edges", "unit": "minutes"},
    "ms2_pairing_rt_filter_mode": {"meaning": "MS2 pairing RT filter mode: feature_edges uses feature RT edges, tolerance reads ms2_pairing_rt_tol", "unit": None},
}

_MZMINE = {
    "workflows": _MZMINE_WORKFLOWS,
    "official_parameters": _MZMINE_OFFICIAL_PARAMETERS,
    "legacy_only_parameters": sorted(_LEGACY_PARAMETERS),
    "mgf_export": {
        "requires": "workflow='official' and export_ms2=True",
        "format": "mgf",
        "paired_only_scope": "export_ms1_full=False is allowed only together with export_ms2=True",
        "note": "legacy does not export MGF; dropping MS2 export is not an automatic fallback for an unmet MGF requirement",
    },
    "inactive_parameter_rule": "under workflow='official' a legacy-only parameter is rejected only when its value differs from the registered legacy default; default values stay accepted and do not prove the setting took effect",
    "notes": ["Parameter names, numeric defaults and base types come from the producer signature; this contract adds conditional meaning and units only",
              "workflow='legacy' ignores official-only parameters (rt_start/rt_end, isotope_rt_tol, isotope_monotonic_shape, require_same_charge, MS2 pairing and export_ms1_full) and keeps the GridMass + RANSAC results reproducible",
              "There is no silent numeric migration between legacy and official parameter names (for example min_height to min_absolute_height); Agent B selects the applicable parameter for the chosen workflow",
              "Requested time parameters are recorded in minutes and are not converted from observed source widths in seconds"],
}


def parameter_conditions():
    """Expose route-specific semantics alongside the real defaults to Agent B."""
    return deepcopy(_MZMINE)


def _validate_mzmine_workflow(workflow) -> str:
    """Normalize the public MZmine workflow selector."""
    value = str(workflow).strip().lower()
    aliases = {"legacy": "legacy", "moa_legacy": "legacy", "official": "official"}
    if value not in aliases:
        raise ValueError("workflow 仅支持 'official' 或 'legacy'")
    return aliases[value]



def _inactive_legacy_parameters(workflow: str, values: dict) -> list:
    if workflow != "official":
        return []
    parameters = signature(data_preprocessing_mzmine_impl).parameters
    return [key for key in _LEGACY_PARAMETERS
            if key in values and values[key] != parameters[key].default]


def _validate_mzmine_numeric_parameters(**values: float) -> None:
    """Reject invalid ranges before serializing values into a batch file."""
    for name, value in values.items():
        if value is None:
            continue
        try:
            numeric = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} 必须是数值，收到 {value!r}") from exc
        if numeric < 0:
            raise ValueError(f"{name} 不能小于 0，收到 {value!r}")


def _validate_feature_csv(path: str) -> None:
    """Validate the minimum observable contract of an exported feature table."""
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        rows = csv.reader(f)
        header = next(rows, None)
        if not header:
            raise RuntimeError(f"特征表为空: {path}")
        normalized = {column.strip().lower() for column in header}
        has_mz = any(name in normalized for name in ("mz", "m/z", "mz_range:min"))
        has_rt = any(name in normalized for name in ("rt", "retention time", "rt_range:min"))
        if not has_mz or not has_rt:
            raise RuntimeError(
                f"特征表缺少必要列 (m/z, RT): {path}; 实际列: {header}"
            )
        first_data_row = next((row for row in rows if row and any(cell.strip() for cell in row)), None)
        if first_data_row is None:
            raise RuntimeError(f"特征表没有数据行: {path}")


def peak_detection_mzmine_gridmass_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    min_height: float = 1000.0,
    mz_tolerance: float = GRIDMASS_MZ_TOLERANCE,
    min_peak_width: float = 0.05,
    max_peak_width: float = 2.0,
    smoothing_time: float = 0.0,
    smoothing_mz: float = 0.0,
    false_positive_ratio: float = 0.5,
    ignore_times: str | None = None,
    suffix: str = "gridmass",
    mzmine_path: str = "mzmine",
    mzmine_memory: str = "none",
    mzmine_temp: str | None = None,
    mzmine_user: str | None = None,
    threads: int | None = None,
    mzmine_version: str = "auto",
) -> None:
    """
    使用 MZmine 3/4 的 GridMass 算法对 LC-MS 数据进行 2D 峰检测。

    GridMass 是一种基于网格探针的特征检测算法：
    - 在整个色谱 2D 空间（m/z × RT）上均匀放置探针网格
    - 每个探针在局部矩形区域内寻找局部最大值并迭代移动
    - 收敛到同一最大值的探针合并为一个特征
    - 合并后的探针定义特征的 m/z 边界和时间边界

    适用于高分辨 LC-MS 非靶向代谢组学数据。

    Parameters
    ----------
    input_dir : str
        包含 .mzML 文件的输入目录。
    output_dir : str
        输出目录，保存峰检测结果（CSV 特征表）。
    file_pattern : str, default="*.mzML"
        mzML 文件匹配模式。
    min_height : float, default=1000.0
        最小峰强度阈值，低于此值的信号被视为噪声。
        官方默认 20.0（接近基线校正分布 95% 的建议值）；1000.0 为 MOA 工程默认（高丰度
        靶向，会漏低丰度峰），保留差异说明、不改默认。
    mz_tolerance : float, default=0.1
        m/z 容差（绝对 m/z，非 ppm），探针合并判定的质量精度。官方默认 0.1。
    min_peak_width : float, default=0.05
        最小色谱峰宽度（分钟）。官方默认区间 0.1–3.0；0.05–2.0 为工程默认。
    max_peak_width : float, default=2.0
        最大色谱峰宽度（分钟）。
    smoothing_time : float, default=0.0
        保留时间维度的平滑窗口（分钟），0 表示不平滑。官方默认 0.05。
    smoothing_mz : float, default=0.0
        m/z 维度的平滑窗口，0 表示不平滑。官方默认 0.05。
    false_positive_ratio : float, default=0.5
        假阳性强度相似度比率，用于合并伪影特征。官方默认 0.5。
    ignore_times : str, optional
        要排除的时间范围，格式 "timeA-timeB, timeC-timeD"。
    suffix : str, default="gridmass"
        输出峰列表的名称后缀。
    mzmine_path : str, default="mzmine"
        MZmine 可执行文件路径。
    mzmine_memory : str, default="none"
        MZmine 内存策略: "none", "all", "features", "centroids", "raw", "masses_features"。
    mzmine_temp : str, optional
        MZmine 临时目录（用于内存映射文件），建议使用快速 SSD。
    threads : int, optional
        并行线程数，None 表示自动检测。
    mzmine_version : str, default="auto"
        MZmine 版本族: "3"（3.9.0，无认证，推荐）/ "4"（4.7.30，认证门控）。
        "auto" 时按路径标记或 --version 探测自动识别，失败回退 "4"。
    """

    print("\n[MZmine-GridMass] 开始 2D 峰检测...")
    print(f"  输入目录: {input_dir}")
    print(f"  最小峰高: {min_height}")
    print(f"  m/z 容差: {mz_tolerance} (绝对 m/z)")
    print(f"  峰宽范围: {min_peak_width} - {max_peak_width} min")

    os.makedirs(output_dir, exist_ok=True)
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)

    # 查找输入文件
    mzml_files = glob_ci(input_abs, file_pattern)
    if not mzml_files:
        raise FileNotFoundError(f"在 {input_abs} 中未找到匹配 {file_pattern} 的 .mzML 文件")

    binary = _resolve_mzmine_binary(mzmine_path)
    version = _detect_mzmine_version(binary, mzmine_version)
    threads = _effective_threads(version, len(mzml_files), threads)
    print(f"  找到 {len(mzml_files)} 个输入文件")
    print(f"  MZmine 版本族: {version}"
          f"（{'3.9.0 无认证' if version == '3' else '4.7.30 认证门控'}）")

    # 构建 MZmine 批处理 XML 配置文件 (.mzbatch)
    # 批处理步骤: 导入数据 → GridMass 峰检测 → 导出特征表
    # （GridMass 直接读取原始扫描，不需要前置质量检测；仅支持 MS1；XML 双版本一致）
    batch_xml = _build_gridmass_batch_xml(
        mzml_files=mzml_files,
        output_dir=output_abs,
        min_height=min_height,
        mz_tolerance=mz_tolerance,
        min_peak_width=min_peak_width,
        max_peak_width=max_peak_width,
        smoothing_time=smoothing_time,
        smoothing_mz=smoothing_mz,
        false_positive_ratio=false_positive_ratio,
        ignore_times=ignore_times,
        suffix=suffix,
    )

    # 批处理 XML 持久化到输出目录（MZmine 启动失败也保留）
    batch_file = _write_batch_xml(output_abs, "GridMass", batch_xml)

    try:
        csv_files = _run_mzmine_batch(
            binary, batch_file, version, "GridMass", output_abs, suffix,
            mzmine_memory=mzmine_memory, mzmine_temp=mzmine_temp,
            mzmine_user=mzmine_user, threads=threads,
        )
        print(f"  特征表已保存: {len(csv_files)} 个文件")
        for csv_file in csv_files:
            print(f"    {os.path.basename(csv_file)} ({os.path.getsize(csv_file):,} bytes)")

        # 保留 MZmine 原生输出；下游通过共享表格契约生成内存规范视图。

        print("[MZmine-GridMass] 峰检测完成")
    except _MZmineAuthError as e:
        print(f"  [警告] MZmine GridMass 峰检测被 MZmine.io 认证拦截（仅 4.x）：{e}")
        print("  解决方案:")
        print("    1. 推荐使用无认证 MZmine 3.9.0（mzmine_version='3'）")
        print("    2. 或提供 .mzuser 登录文件（mzmine_user 参数）")
        print("  [MZmine-GridMass] 峰检测因认证限制失败")
        raise RuntimeError(f"MZmine GridMass authentication blocked: {e}") from e


def _build_full_pipeline_batch_xml(
    mzml_files: list,
    output_dir: str,
    mass_detector: str,
    ms1_noise_level: float,
    ms2_noise_level: float,
    min_height: float,
    mz_tolerance: float,
    min_peak_width: float,
    max_peak_width: float,
    rt_tolerance: float,
    mz_tol_align: float,
    group_mz_tol: float,
    group_rt_tol: float,
    gapfill_intensity_tol: float,
    gapfill_mz_tol: float,
    gapfill_rt_tol: float,
    suffix: str,
    mzmine_version: str = "4",
    smoothing_time: float = 0.0,
    smoothing_mz: float = 0.0,
    false_positive_ratio: float = 0.5,
    ignore_times: str | None = None,
    require_same_charge: bool = False,
    weight_mz: float = 5.0,
    weight_rt: float = 1.0,
    include_ransac: bool = True,
    wavelet_scale_level: int = 30,
    wavelet_window_pct: float = 50.0,
    gap_filling: bool = True,
) -> str:
    """
    构建 MZmine LC-MS 非靶向代谢组全流程批处理 XML（适配 MZmine 3.9.0 / 4.x）。
    包含: 导入 → 质量检测 → GridMass 峰检测 → RT 对齐（RANSAC，多文件）→ 峰分组
    → 缺失填充 → 导出

    版本差异（2026-08-18 双版本实测/字节码校准）:
        - 质量检测: 两版本均按 MS level 拆分 MS1/MS2 两步（3.9.0 同样支持 Scan filters，
          旧注释"3.9.0 无 Scan filters"错误）
        - m/z 容差参数名两版本统一 "m/z tolerance (sample-to-sample)"（3.9.0 的
        - JoinAligner / gapfill 的 "Retention time tolerance" 两版本均有
          （3.9.0 缺写会导致校验失败/NPE）
        - smoothing_time / smoothing_mz / false_positive_ratio / ignore_times 此前
          在全流程中硬编码 0.0/0.0/0.5/缺省，现接线为参数（与 GridMass 单工具一致）
        - include_ransac=False（单文件输入）时跳过 RANSAC 步骤：RANSAC 需要 ≥2 个
          特征列表建模型，单文件下无样本间偏差可建模
    """

    file_elements = "\n".join(
        f'        <file>{escape(os.path.abspath(f))}</file>' for f in mzml_files
    )
    peak_width_range_xml = _double_range_xml(
        "Min-max width time (min)", min_peak_width, max_peak_width)

    # 质量检测算法名称映射（MZmine 4.x 使用简短名称）
    mass_detector_map = {
        "centroid": "Centroid",
        "exact_mass": "Exact mass",
        "wavelet": "Wavelet transform",
    }
    detector_name = mass_detector_map.get(mass_detector, mass_detector)

    # 双版本统一两步质量检测（MS1/MS2 拆分），恒为 2 步
    n_massdet = 2
    step_gridmass = 2 + n_massdet
    step_ransac = step_gridmass + 1
    # include_ransac=False（单文件）时 Join 紧随 GridMass，注释编号相应前移
    step_join = step_ransac + (1 if include_ransac else 0)
    step_gapfill = step_join + 1
    step_export = step_gapfill + (1 if gap_filling else 0)
    mass_detection_xml = _mass_detection_steps(
        mzmine_version, detector_name, ms1_noise_level, ms2_noise_level, step_start=2,
        wavelet_scale_level=wavelet_scale_level, wavelet_window_pct=wavelet_window_pct)

    mz_tol_param = "m/z tolerance (sample-to-sample)"
    rt_tol_join = (
        f'\n        <parameter name="Retention time tolerance" '
        f'unit="MINUTES">{group_rt_tol}</parameter>')
    rt_tol_gapfill = (
        f'\n        <parameter name="Retention time tolerance" '
        f'unit="MINUTES">{gapfill_rt_tol}</parameter>')
    ignore_times_element = ""
    if ignore_times:
        ignore_times_element = (
            f'\n        <parameter name="False+: Ignore times">{ignore_times}</parameter>'
        )

    # gap filling 开关（T3）：关闭时 XML 不含 PeakFinder，导出 JoinAligner 的
    # {suffix}_grouped 对齐表；开启时保持既有 PeakFinder 与 *gapfilled 契约。
    export_pattern = "*gapfilled" if gap_filling else f"*{suffix}_grouped"
    if gap_filling:
        gapfill_step = f'''
    <!-- ===== Step {step_gapfill}: 缺失峰填充（MZmine 4.x: gapfill_peakfinder）===== -->
    <!-- 参数名来源: PeakFinderParameters bytecode -->
    <batchstep method="io.github.mzmine.modules.dataprocessing.gapfill_peakfinder.PeakFinderModule"
               parameter_version="1">
        <parameter name="Feature lists" type="NAME_PATTERN">
            <name_pattern>{suffix}_grouped</name_pattern>
        </parameter>
        <parameter name="Intensity tolerance">{gapfill_intensity_tol}</parameter>
        <parameter name="{mz_tol_param}">
            <absolutetolerance>{gapfill_mz_tol}</absolutetolerance>
            <ppmtolerance>0</ppmtolerance>
        </parameter>{rt_tol_gapfill}
        <parameter name="RT correction">false</parameter>
        <parameter name="Name suffix">gapfilled</parameter>
    </batchstep>'''
    else:
        gapfill_step = ""

    ransac_step = ""
    if include_ransac:
        ransac_step = f"""
    <!-- ===== Step {step_ransac}: 保留时间对齐（RANSAC aligner, MZmine 4.x: align_ransac）===== -->
    <!-- 参数名来源: RansacAlignerParameters bytecode -->
    <batchstep method="io.github.mzmine.modules.dataprocessing.align_ransac.RansacAlignerModule"
               parameter_version="1">
        <parameter name="Feature lists" type="BATCH_LAST_FEATURELISTS"/>
        <parameter name="{mz_tol_param}">
            <absolutetolerance>{mz_tol_align}</absolutetolerance>
            <ppmtolerance>0</ppmtolerance>
        </parameter>
        <parameter name="RT tolerance" unit="MINUTES">{rt_tolerance}</parameter>
        <parameter name="RT tolerance after correction" unit="MINUTES">0.1</parameter>
        <parameter name="RANSAC iterations">2000</parameter>
        <parameter name="Minimum number of points">0.2</parameter>
        <parameter name="Threshold value">0.15</parameter>
        <parameter name="Linear model">false</parameter>
        <parameter name="Require same charge state">{str(require_same_charge).lower()}</parameter>
        <parameter name="Feature list name">{suffix}_aligned</parameter>
    </batchstep>"""

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<batch>
    <!-- ===== Step 1: 导入原始数据 ===== -->
    <batchstep method="io.github.mzmine.modules.io.import_rawdata_all.AllSpectralDataImportModule"
               parameter_version="1">
        <parameter name="File names">
{file_elements}
        </parameter>
        <parameter name="Spectral library files"/>
    </batchstep>
{mass_detection_xml}

    <!-- ===== Step {step_gridmass}: GridMass 2D 峰检测（4.x 需要 MZmine.io 认证；3.9.0 无认证）===== -->
    <batchstep method="io.github.mzmine.modules.dataprocessing.featdet_gridmass.GridMassModule"
               parameter_version="1">
        <parameter name="Raw data files" type="BATCH_LAST_FILES"/>
        <!-- 官方校验 "Grid Mass module is only suitable for MS level 1 data"，
             显式锁定 MS1（legacy ms_level 数字格式） -->
        <parameter name="Scan filters">
            <ms_level>1</ms_level>
        </parameter>
        <parameter name="Minimum height">{min_height}</parameter>
        <parameter name="M/Z Tolerance">{mz_tolerance}</parameter>
        {peak_width_range_xml}
        <parameter name="Smoothing time (min)">{smoothing_time}</parameter>
        <parameter name="Smoothing m/z">{smoothing_mz}</parameter>
        <parameter name="False+: Intensity similarity ratio">{false_positive_ratio}</parameter>{ignore_times_element}
        <parameter name="Suffix">{suffix}</parameter>
    </batchstep>
{ransac_step}
    <!-- ===== Step {step_join}: 峰对齐 / 分组（Join aligner, MZmine 4.x: align_join）===== -->
    <batchstep method="io.github.mzmine.modules.dataprocessing.align_join.JoinAlignerModule"
               parameter_version="1">
        <parameter name="Feature lists" type="BATCH_LAST_FEATURELISTS"/>
        <parameter name="{mz_tol_param}">
            <absolutetolerance>{group_mz_tol}</absolutetolerance>
            <ppmtolerance>0</ppmtolerance>
        </parameter>{rt_tol_join}
        <parameter name="Weight for m/z">{weight_mz}</parameter>
        <parameter name="Weight for RT">{weight_rt}</parameter>
        <parameter name="Feature list name">{suffix}_grouped</parameter>
    </batchstep>{gapfill_step}

    <!-- ===== Step {step_export}: 导出特征定量表（MZmine 4.x: CSVExportModularModule）===== -->
    <!-- 注意: 4.x 的 CSVExportModularModule 需要 MZmine.io 认证；3.9.0 无认证 -->
    <batchstep method="io.github.mzmine.modules.io.export_features_csv.CSVExportModularModule"
               parameter_version="1">
        <parameter name="Feature lists" type="NAME_PATTERN">
            <name_pattern>{export_pattern}</name_pattern>
        </parameter>
        <parameter name="Filename">
            <current_file>{output_dir}/feature_table_{suffix}_{{}}.csv</current_file>
        </parameter>
        <parameter name="Field separator">,</parameter>
    </batchstep>
</batch>
"""
    return xml


def _build_official_pipeline_batch_xml(
    mzml_files: list,
    output_dir: str,
    mass_detector: str,
    ms1_noise_level: float,
    ms2_noise_level: float,
    min_consecutive_scans: int = 5,
    min_intensity_consecutive: float = 0.0,
    min_absolute_height: float = 1000.0,
    mz_tolerance_scan_to_scan: float = 0.002,
    mz_tolerance_scan_to_scan_ppm: float = 10.0,
    chromatographic_threshold: float = 0.85,
    min_search_range_rt: float = 0.05,
    min_relative_height: float = 0.0,
    min_feature_height: float = 1000.0,
    min_ratio_peak_top_edge: float = 1.7,
    min_scans_per_peak: int = 3,
    peak_duration_min: float = 0.0,
    peak_duration_max: float = 10.0,
    rt_start: float | None = None,
    rt_end: float | None = None,
    isotope_elements: str = "H,C,N,O,S",
    isotope_mz_tol: float = 0.0005,
    isotope_mz_ppm_tol: float = 10.0,
    isotope_rt_tol: float | None = None,
    isotope_max_charge: int = 1,
    isotope_monotonic_shape: bool = False,
    require_same_charge: bool = False,
    group_mz_tol: float = 0.005,
    group_mz_ppm_tol: float = 5.0,
    group_rt_tol: float = 0.2,
    weight_mz: float = 5.0,
    weight_rt: float = 1.0,
    gapfill_intensity_tol: float = 0.2,
    gapfill_mz_tol: float = 0.005,
    gapfill_mz_ppm_tol: float = 5.0,
    gapfill_rt_tol: float = 0.2,
    suffix: str = "mzmine_official",
    export_ms2: bool = False,
    export_ms2_format: str = "mgf",
    export_ms1_full: bool = True,
    ms2_pairing_mz_tol: float = 0.01,
    ms2_pairing_mz_ppm_tol: float = 10.0,
    ms2_pairing_rt_tol: float = 0.2,
    ms2_pairing_rt_filter_mode: str = "feature_edges",
    mzmine_version: str = "4",
    gap_filling: bool = True,
) -> str:
    """Build MZmine's recommended LC-MS feature-processing workflow.

    This intentionally remains separate from ``_build_full_pipeline_batch_xml`` so
    existing GridMass results remain reproducible under the legacy workflow.

    gap_filling:
      - True（默认，保持既有行为）: JoinAligner 后运行 PeakFinder，导出 ``*gapfilled``；
      - False: XML 不包含 PeakFinder，导出 JoinAligner 的 ``{suffix}_grouped`` 对齐表。
      开关只影响补峰步骤与导出选表，不改变 KNN、UNKNOWN→0、QC 过滤等下游策略。

    export_ms2 / export_ms1_full（双视图导出契约）:
      - export_ms2=True 且 export_ms1_full=True（默认）: 同一特征列表先后导出
        (1) 完整 MS1 表 ``feature_table_{suffix}_{}.csv``（CSVExportModularModule，全部行），
        (2) 配对 MS2 视图 ``feature_table_{suffix}_{}_quant_full.csv`` + 同名 ``.mgf``
        （GnpsFbmnExportAndSubmitModule，Filter rows=ONLY WITH MS2）。两者共享 row ID 空间，
        配对视图是完整 MS1 表的子集，由 ``_validate_ms2_exports`` 分别校验。
      - export_ms1_full=False: 仅导出配对 MS2 视图（deliberate paired-only scope），
        必须与 export_ms2=True 搭配；export_ms2=False 时只导出完整 MS1 表。

    RT 约束（rt_start/rt_end）:
      - 同时作用于 MS1 质量检测与 ADAP 色谱构建的 Scan filters；MS1 是下游构建与
        最终导出行的入口，因此最终特征 RT 也被真实约束（不是事后截断）。
      - MS2 质量检测保持全 RT 兼容，不写 retention_time。
      - 两者需同时提供，双边有限且 start <= end；缺省则不限制（保留通用默认）。
      - 序列化只用 4.3 已核实的 ``<retention_time><min>..</min><max>..</max></retention_time>``，
        绝不写 ``rt_range`` 字符串。
    """
    _validate_mzmine_numeric_parameters(
        ms1_noise_level=ms1_noise_level, ms2_noise_level=ms2_noise_level,
        min_consecutive_scans=min_consecutive_scans,
        min_intensity_consecutive=min_intensity_consecutive,
        min_absolute_height=min_absolute_height,
        mz_tolerance_scan_to_scan=mz_tolerance_scan_to_scan,
        mz_tolerance_scan_to_scan_ppm=mz_tolerance_scan_to_scan_ppm,
        chromatographic_threshold=chromatographic_threshold,
        min_search_range_rt=min_search_range_rt,
        min_relative_height=min_relative_height,
        min_feature_height=min_feature_height,
        min_ratio_peak_top_edge=min_ratio_peak_top_edge,
        min_scans_per_peak=min_scans_per_peak,
        peak_duration_min=peak_duration_min, peak_duration_max=peak_duration_max,
        isotope_mz_tol=isotope_mz_tol, isotope_mz_ppm_tol=isotope_mz_ppm_tol,
        isotope_max_charge=isotope_max_charge, group_mz_tol=group_mz_tol,
        group_mz_ppm_tol=group_mz_ppm_tol, group_rt_tol=group_rt_tol,
        gapfill_intensity_tol=gapfill_intensity_tol, gapfill_mz_tol=gapfill_mz_tol,
        gapfill_mz_ppm_tol=gapfill_mz_ppm_tol, gapfill_rt_tol=gapfill_rt_tol,
        weight_mz=weight_mz, weight_rt=weight_rt,
        ms2_pairing_mz_tol=ms2_pairing_mz_tol, ms2_pairing_mz_ppm_tol=ms2_pairing_mz_ppm_tol,
        ms2_pairing_rt_tol=ms2_pairing_rt_tol,
    )
    rt_range = _validate_rt_range(rt_start, rt_end)
    if isotope_rt_tol is not None:
        _validate_mzmine_numeric_parameters(isotope_rt_tol=isotope_rt_tol)
    else:
        # 未显式给出时沿用 group_rt_tol，保持既有行为（不改默认）
        isotope_rt_tol = group_rt_tol
    if int(min_consecutive_scans) < 1:
        raise ValueError("min_consecutive_scans 必须大于等于 1")
    if int(min_scans_per_peak) < 1:
        raise ValueError("min_scans_per_peak 必须大于等于 1")
    if peak_duration_max < peak_duration_min:
        raise ValueError("peak_duration_max 不能小于 peak_duration_min")
    if not 0 <= chromatographic_threshold <= 1:
        raise ValueError("chromatographic_threshold 必须在 0 到 1 之间")
    if not 0 <= min_relative_height <= 1:
        raise ValueError("min_relative_height 必须在 0 到 1 之间")
    if weight_mz == 0 and weight_rt == 0:
        raise ValueError("weight_mz 与 weight_rt 不能同时为 0")
    detector_map = {
        "centroid": "Centroid", "exact_mass": "Exact mass",
        "exact mass": "Exact mass", "wavelet": "Wavelet transform",
        "wavelet transform": "Wavelet transform",
    }
    detector_key = str(mass_detector).strip().lower()
    if detector_key == "auto":
        detector_name = "Centroid"
    elif detector_key in detector_map:
        detector_name = detector_map[detector_key]
    else:
        raise ValueError("mass_detector 仅支持 'auto'、'centroid'、'exact_mass' 或 'wavelet'")

    file_elements = "\n".join(
        f'        <file>{escape(os.path.abspath(f))}</file>' for f in mzml_files
    )
    mass_detection_xml = _mass_detection_steps(
        mzmine_version, detector_name, ms1_noise_level, ms2_noise_level, step_start=2,
        rt_start=rt_range[0] if rt_range else None,
        rt_end=rt_range[1] if rt_range else None)
    adap_scan_filters = _scan_filter_xml(
        1, rt_range[0] if rt_range else None, rt_range[1] if rt_range else None)
    mz_tol_scan = (
        f'<parameter name="Scan to scan accuracy (m/z)">'
        f'<absolutetolerance>{mz_tolerance_scan_to_scan}</absolutetolerance>'
        f'<ppmtolerance>{mz_tolerance_scan_to_scan_ppm}</ppmtolerance></parameter>')
    mz_tol_group = (
        f'<parameter name="m/z tolerance (sample-to-sample)">'
        f'<absolutetolerance>{group_mz_tol}</absolutetolerance>'
        f'<ppmtolerance>{group_mz_ppm_tol}</ppmtolerance></parameter>')
    mz_tol_gap = (
        f'<parameter name="m/z tolerance (sample-to-sample)">'
        f'<absolutetolerance>{gapfill_mz_tol}</absolutetolerance>'
        f'<ppmtolerance>{gapfill_mz_ppm_tol}</ppmtolerance></parameter>')
    peak_duration_range_xml = _double_range_xml(
        "Peak duration range (min/mobility)", peak_duration_min, peak_duration_max)

    # gap filling 开关（T3）：关闭时不写 PeakFinder，导出 JoinAligner 的对齐表；
    # 开启时保持既有 PeakFinder 容差与 *gapfilled 产物契约。开关不影响 KNN、
    # UNKNOWN→0、QC 过滤等下游缺失值策略。
    export_pattern = "*gapfilled" if gap_filling else f"*{suffix}_grouped"
    if gap_filling:
        gapfill_step = f'''
    <batchstep method="io.github.mzmine.modules.dataprocessing.gapfill_peakfinder.PeakFinderModule" parameter_version="1">
        <parameter name="Feature lists" type="NAME_PATTERN"><name_pattern>*{suffix}_grouped</name_pattern></parameter>
        <parameter name="Intensity tolerance">{gapfill_intensity_tol}</parameter>
        {mz_tol_gap}
        <parameter name="Retention time tolerance" unit="MINUTES">{gapfill_rt_tol}</parameter>
        <parameter name="RT correction">false</parameter>
        <parameter name="Name suffix">gapfilled</parameter>
    </batchstep>'''
    else:
        gapfill_step = ""

    # MS2 导出：对齐后的特征列表 → GNPS FBMN 同步导出 MGF + comprehensive CSV。
    # 论文用的就是这条路径（MzMine 官方流程 + GnpsFbmnExportAndSubmitModule），
    # 同一次运行内 csv row ID 与 MGF FEATURE_ID 一一对应，跨工具拼接无法做到这一点。
    # 关闭 gap filling 时导出 JoinAligner 的 *_grouped 表，仍保持 CSV/MGF ID 对应。
    if export_ms2 and export_ms2_format != "mgf":
        raise ValueError(
            f"export_ms2_format 仅支持 'mgf' (GnpsFbmnExportAndSubmitModule)，收到 {export_ms2_format!r}"
        )
    if not export_ms2 and not export_ms1_full:
        raise ValueError(
            "export_ms1_full=False 仅用于 export_ms2=True 的 deliberate paired-only 导出；"
            "export_ms2=False 时必须保持 export_ms1_full=True（导出完整 MS1 表）"
        )
    pairing_parameters = _ms2_pairing_parameters(
        mz_tol=ms2_pairing_mz_tol, mz_ppm_tol=ms2_pairing_mz_ppm_tol,
        rt_tol=ms2_pairing_rt_tol, rt_filter_mode=ms2_pairing_rt_filter_mode,
    ) if export_ms2 else ""
    resolver_parameter_version = "2" if export_ms2 else "1"
    if export_ms2:
        # 双视图：完整 MS1 表（全部行）与配对 MS2 表/MGF（ONLY WITH MS2）来自同一特征列表，
        # 默认同时导出；export_ms1_full=False 时只保留配对视图。
        export_step = ""
        if export_ms1_full:
            export_step += _csv_export_step(
                export_pattern, output_dir, suffix, "完整 MS1 特征表导出")
        export_step += _fbmn_export_step(
            export_pattern, output_dir, suffix, "配对 MS2 与 MGF 导出")
    else:
        export_step = _csv_export_step(
            export_pattern, output_dir, suffix, "完整 MS1 特征表导出")

    return f'''<?xml version="1.0" encoding="UTF-8"?>
<batch>
    <batchstep method="io.github.mzmine.modules.io.import_rawdata_all.AllSpectralDataImportModule" parameter_version="1">
        <parameter name="File names">{file_elements}</parameter>
        <parameter name="Spectral library files"/>
    </batchstep>
{mass_detection_xml}
    <batchstep method="io.github.mzmine.modules.dataprocessing.featdet_adapchromatogrambuilder.ModularADAPChromatogramBuilderModule" parameter_version="1">
        <parameter name="Raw data files" type="BATCH_LAST_FILES"/>
{adap_scan_filters}
        <parameter name="Minimum consecutive scans">{min_consecutive_scans}</parameter>
        <parameter name="Minimum intensity for consecutive scans">{min_intensity_consecutive}</parameter>
        <parameter name="Minimum absolute height">{min_absolute_height}</parameter>
        {mz_tol_scan}
        <parameter name="Suffix">{suffix}_eic</parameter>
    </batchstep>
    <batchstep method="io.github.mzmine.modules.dataprocessing.featdet_chromatogramdeconvolution.minimumsearch.MinimumSearchFeatureResolverModule" parameter_version="{resolver_parameter_version}">
        <parameter name="Feature lists" type="NAME_PATTERN"><name_pattern>*{suffix}_eic*</name_pattern></parameter>
        <parameter name="Suffix">{suffix}_resolved</parameter>
        <parameter name="Original feature list">KEEP</parameter>{pairing_parameters}
        <parameter name="Dimension">Retention time</parameter>
        <parameter name="Chromatographic threshold">{chromatographic_threshold}</parameter>
        <parameter name="Minimum search range RT/Mobility (absolute)">{min_search_range_rt}</parameter>
        <parameter name="Minimum relative height">{min_relative_height}</parameter>
        <parameter name="Minimum absolute height">{min_feature_height}</parameter>
        <parameter name="Min ratio of peak top/edge">{min_ratio_peak_top_edge}</parameter>
        {peak_duration_range_xml}
        <parameter name="Minimum scans (data points)">{min_scans_per_peak}</parameter>
    </batchstep>
    <batchstep method="io.github.mzmine.modules.dataprocessing.filter_isotopefinder.IsotopeFinderModule" parameter_version="1">
        <parameter name="Feature lists" type="BATCH_LAST_FEATURELISTS"/>
        <parameter name="Chemical elements">{isotope_elements}</parameter>
        <parameter name="m/z tolerance"><absolutetolerance>{isotope_mz_tol}</absolutetolerance><ppmtolerance>{isotope_mz_ppm_tol}</ppmtolerance></parameter>
        <parameter name="Maximum charge">{isotope_max_charge}</parameter>
    </batchstep>
    <batchstep method="io.github.mzmine.modules.dataprocessing.filter_isotopegrouper.IsotopeGrouperModule" parameter_version="1">
        <parameter name="Feature lists" type="BATCH_LAST_FEATURELISTS"/>
        <parameter name="Name suffix">deisotoped</parameter>
        <parameter name="m/z tolerance (intra-sample)"><absolutetolerance>{group_mz_tol}</absolutetolerance><ppmtolerance>{group_mz_ppm_tol}</ppmtolerance></parameter>
        <parameter name="Retention time tolerance" unit="MINUTES">{isotope_rt_tol}</parameter>
        <parameter name="Monotonic shape">{str(isotope_monotonic_shape).lower()}</parameter>
        <parameter name="Never remove feature with MS2">true</parameter>
        <parameter name="Maximum charge">{isotope_max_charge}</parameter>
        <parameter name="Representative isotope">Most intense</parameter>
        <parameter name="Original feature list">REMOVE</parameter>
    </batchstep>
    <batchstep method="io.github.mzmine.modules.dataprocessing.align_join.JoinAlignerModule" parameter_version="1">
        <parameter name="Feature lists" type="BATCH_LAST_FEATURELISTS"/>
        {mz_tol_group}
        <parameter name="Retention time tolerance" unit="MINUTES">{group_rt_tol}</parameter>
        <parameter name="Weight for m/z">{weight_mz}</parameter>
        <parameter name="Weight for RT">{weight_rt}</parameter>
        <parameter name="Require same charge state">{str(require_same_charge).lower()}</parameter>
        <parameter name="Feature list name">{suffix}_grouped</parameter>
    </batchstep>{gapfill_step}
{export_step}
</batch>
'''


# ============ 原始来源信号事实（伴随观测，独立于特征表） ============
# data_preprocessing_mzmine 的伴随事实：在解析/启动 MZmine 之前，用与 import CV 检查
# 同样有界、低成本的方式读取本次真实输入的 mzML，记录"当下原始 MS1 信号"事实。它不
# 改变任何 MZmine 科学参数、不新增固定 MCP 流水线阶段、不自动回退软件，也不是特征矩阵
# 或统计输入。结果写 output_dir/MZ_source_signal_audit.json，原始中间产物只落在
# output_dir/_provenance/source_signal_diagnostics/，不新增对外导出的 MS1 矩阵。
MZ_SOURCE_SIGNAL_AUDIT_NAME = "MZ_source_signal_audit.json"
MZ_SOURCE_SIGNAL_PROVENANCE_DIRNAME = "_provenance"
MZ_SOURCE_SIGNAL_DIRNAME = "source_signal_diagnostics"
MZ_SOURCE_SIGNAL_MAX_FEATURES = 40
MZ_SOURCE_SIGNAL_MAX_SAMPLES = 3
MZ_SOURCE_SIGNAL_MAX_SEED_SCANS = 500
MZ_SOURCE_SIGNAL_MZ_TOL_PPM = 10.0
MZ_SOURCE_SIGNAL_RT_HALF_WINDOW_SECONDS = 60.0

_MZML_SURVEY_SUFFIXES = (".mzml", ".mzml.gz")
_MZ_SOURCE_SIGNAL_LIMITATION = (
    "local FWHM is a local EIC half-height width in seconds of the sampled raw trace, "
    "not the requested resolver peak duration in minutes; no automatic MZmine "
    "time-parameter change and no noise/target labelling"
)
_MZ_SOURCE_SIGNAL_NOTE = (
    "generic current-input MS1 raw facts only; they do not prove MS2, library matching or "
    "instrument mass calibration. Requested MZmine time parameters (minutes) are recorded "
    "exactly as requested and are a distinct quantity from observed source widths (seconds)."
)


def _is_surveyable_mzml(path: str) -> bool:
    """True only for top-level ``.mzML``/``.mzML.gz`` inputs this reader can survey."""
    return os.path.basename(path).casefold().endswith(_MZML_SURVEY_SUFFIXES)


def _write_mz_source_signal_audit(path: str, payload: dict) -> None:
    """Persist the fact; an audit write failure must remain visible."""
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True,
                  default=str)


def _observe_mz_source_signals(
    input_dir: str,
    output_dir: str,
    mzml_files: list[str],
    *,
    metadata_csv: str | None,
    inspect_source_signals: bool,
    workflow: str,
    peak_duration_min: float,
    peak_duration_max: float,
    min_peak_width: float,
    max_peak_width: float,
) -> dict:
    """Record the current raw MS1 source fact alongside (not instead of) the MZmine run.

    Runs the existing bounded :func:`collect_lcms_source_signal_survey` on the *current*
    input with the declared metadata and the default budgets (40 seeds / 3 samples /
    500 scans), then writes ``output_dir/MZ_source_signal_audit.json``.  It is deliberately
    non-authoritative: it never changes a scientific MZmine parameter, never adds a fixed
    MCP pipeline stage, never falls back to another tool and expected input failures do not block the original
    MZmine run.  Requested MZmine time parameters are copied *in minutes*, while the
    survey's local FWHM stays in *seconds* under ``widths_by_role``; the two are never
    collapsed, because a local EIC half-height width is not a full resolver peak duration.

    Status is one of:
      - ``available``   real seeds and EIC points observed, check fwhm_status for widths;
      - ``unavailable`` no usable seeds or incomplete EIC observations;
      - ``limited``     input is a native format MZmine accepts but this reader cannot
                        XML-survey; the original MZmine run still continues;
      - ``disabled``    the caller explicitly turned the optional inspection off.
    """
    audit_path = os.path.join(output_dir, MZ_SOURCE_SIGNAL_AUDIT_NAME)
    payload: dict = {
        "tool": "mzmine_source_signal_observation",
        "version": "1.0",
        "source_input_dir": os.path.abspath(input_dir),
        "source_files": [os.path.basename(path) for path in mzml_files],
        "survey_path": None,
        "survey_audit_path": None,
        "seeds_csv_path": None,
        "status": "unavailable",
        "reason": "",
        "source_parameters": {
            "metadata_csv": str(metadata_csv) if metadata_csv else None,
            "inspect_source_signals": bool(inspect_source_signals),
            "max_features": MZ_SOURCE_SIGNAL_MAX_FEATURES,
            "max_samples": MZ_SOURCE_SIGNAL_MAX_SAMPLES,
            "max_seed_scans": MZ_SOURCE_SIGNAL_MAX_SEED_SCANS,
            "mz_tol_ppm": MZ_SOURCE_SIGNAL_MZ_TOL_PPM,
            "rt_half_window_seconds": MZ_SOURCE_SIGNAL_RT_HALF_WINDOW_SECONDS,
            "ion_mode": None,
            "budget_basis": "bounded default 40 seed features / 3 samples / 500 scans",
        },
        "requested_mzmine_time_parameters": {
            "workflow": workflow,
            "peak_duration_min": peak_duration_min,
            "peak_duration_max": peak_duration_max,
            "min_peak_width": min_peak_width,
            "max_peak_width": max_peak_width,
            "peak_duration_unit": "MINUTES",
            "peak_width_unit": "MINUTES",
            "unchanged": True,
            "note": ("recorded exactly as requested in minutes; never converted from the "
                     "observed source seconds and never auto-corrected"),
        },
        "seed_sampling": None,
        "status_basis": "seed_sampling_and_eic_points",
        "eic_counts": None,
        "fwhm_status": None,
        "fwhm_reason": None,
        "observed_source_width_unit": "seconds",
        "widths_by_role": None,
        "eic_status": None,
        "eic_reason": None,
        "limitation": _MZ_SOURCE_SIGNAL_LIMITATION,
        "note": _MZ_SOURCE_SIGNAL_NOTE,
        "not_an_aligned_matrix": True,
        "not_a_statistics_input": True,
    }

    if not isinstance(inspect_source_signals, bool):
        raise ValueError("inspect_source_signals must be a boolean")
    if not inspect_source_signals:
        payload["status"] = "disabled"
        payload["reason"] = ("source signal inspection disabled by caller "
                             "(inspect_source_signals=False)")
        _write_mz_source_signal_audit(audit_path, payload)
        return payload

    if not any(_is_surveyable_mzml(path) for path in mzml_files):
        payload["status"] = "limited"
        payload["reason"] = (
            "no current top-level .mzML/.mzML.gz input; native formats accepted by MZmine "
            "cannot be XML-surveyed, so no raw MS1 source fact is claimed; the original "
            "MZmine run continues"
        )
        _write_mz_source_signal_audit(audit_path, payload)
        return payload

    survey_dir = os.path.join(
        output_dir, MZ_SOURCE_SIGNAL_PROVENANCE_DIRNAME, MZ_SOURCE_SIGNAL_DIRNAME)
    payload["survey_path"] = survey_dir
    # 延迟导入：仅在真正需要调查时才引入 numpy/table_contracts 依赖链，保持 MZmine 模块
    # 导入面不变；调用方关闭时完全不引入。
    import xml.etree.ElementTree as ET
    import zlib

    from src.tools.ms_preprocessing.diagnostics.signal_diagnostics import MzMLDecodeError
    from src.tools.ms_preprocessing.diagnostics.source_signal_survey import (
        SourceSurveyInputError, collect_lcms_source_signal_survey)

    try:
        survey = collect_lcms_source_signal_survey(
            input_dir=os.path.abspath(input_dir),
            input_files=[os.path.abspath(path) for path in mzml_files],
            output_dir=survey_dir,
            metadata_csv=str(metadata_csv) if metadata_csv else None,
            max_features=MZ_SOURCE_SIGNAL_MAX_FEATURES,
            max_samples=MZ_SOURCE_SIGNAL_MAX_SAMPLES,
            max_seed_scans=MZ_SOURCE_SIGNAL_MAX_SEED_SCANS,
            mz_tol_ppm=MZ_SOURCE_SIGNAL_MZ_TOL_PPM,
            rt_half_window_seconds=MZ_SOURCE_SIGNAL_RT_HALF_WINDOW_SECONDS,
        )
    except (MzMLDecodeError, SourceSurveyInputError, OSError, EOFError,
            zlib.error, ET.ParseError, UnicodeDecodeError) as exc:
        # Only the survey's declared "current input cannot be surveyed" failures become an
        # honest ``unavailable`` fact: binary decoding, unreadable data, or its documented
        # input-shape error (e.g. duplicate normalized mzML identities).  Any other
        # exception - a genuine programming bug - still propagates.
        payload["status"] = "unavailable"
        payload["reason"] = f"raw source survey unavailable: {type(exc).__name__}: {exc}"
        payload["error_type"] = type(exc).__name__
        _write_mz_source_signal_audit(audit_path, payload)
        return payload

    sampling = survey.get("raw_seed_sampling") or {}
    seed_status = survey.get("seed_status")
    payload["survey_audit_path"] = survey.get("seed_audit_path")
    payload["seeds_csv_path"] = survey.get("seed_csv_path")
    payload["eic_status"] = survey.get("eic_status")
    payload["eic_reason"] = survey.get("eic_reason")
    for key in ("eic_counts", "fwhm_status", "fwhm_reason"):
        payload[key] = survey[key]
    payload["status"] = ("available" if seed_status == "available" and survey.get("eic_status") == "available"
                         else "unavailable")
    payload["reason"] = (survey.get("seed_reason") or survey.get("eic_reason")
                         or survey["fwhm_reason"])
    payload["seed_sampling"] = {
        "source_file": sampling.get("source_file"),
        "selection_mode": sampling.get("selection_mode"),
        "selection_reason": sampling.get("selection_reason"),
        "status": seed_status,
        "reason": survey.get("seed_reason"),
        "seed_count": survey.get("seed_count"),
        "observed_ms1_scans": sampling.get("observed_ms1_scans"),
        "observed_ms1_scans_with_known_rt": sampling.get("observed_ms1_scans_with_known_rt"),
        "observed_polarity": sampling.get("observed_polarity"),
        "polarity_status": sampling.get("polarity_status"),
        "full_rt_start_seconds": sampling.get("full_rt_start_seconds"),
        "full_rt_end_seconds": sampling.get("full_rt_end_seconds"),
        "selected_count": sampling.get("selected_count"),
        "selected_rt_start_seconds": sampling.get("selected_rt_start_seconds"),
        "selected_rt_end_seconds": sampling.get("selected_rt_end_seconds"),
        "rt_bin_count": sampling.get("rt_bin_count"),
    }

    # The survey's own audit is the source of truth for widths_by_role and the detailed
    # sampling record; a missing/unreadable audit leaves the fact unknown, never zero.
    survey_audit: dict = {}
    seed_audit_path = survey.get("seed_audit_path")
    if seed_audit_path and os.path.isfile(seed_audit_path):
        try:
            with open(seed_audit_path, encoding="utf-8") as handle:
                survey_audit = json.load(handle)
        except (OSError, ValueError) as exc:
            raise ValueError(f"Unreadable source signal audit: {seed_audit_path}") from exc
    survey_sampling = survey_audit.get("seed_sampling") or {}
    for key in ("status", "reason", "observed_polarity", "polarity_status",
                "full_rt_start_seconds", "full_rt_end_seconds", "selected_ordinals",
                "seed_candidate_count"):
        if key in survey_sampling:
            payload["seed_sampling"][key] = survey_sampling[key]
    payload["widths_by_role"] = survey_audit.get("widths_by_role")

    _write_mz_source_signal_audit(audit_path, payload)
    return payload


def data_preprocessing_mzmine_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    # 质量检测参数
    mass_detector: str = "auto",
    ms1_noise_level: float = 1000.0,
    ms2_noise_level: float = 100.0,
    # 官方 ADAP + MinimumSearch 工作流参数
    min_consecutive_scans: int = 5,
    min_intensity_consecutive: float = 0.0,
    min_absolute_height: float = 1000.0,
    mz_tolerance_scan_to_scan: float = 0.002,
    mz_tolerance_scan_to_scan_ppm: float = 10.0,
    chromatographic_threshold: float = 0.85,
    min_search_range_rt: float = 0.05,
    min_relative_height: float = 0.0,
    min_feature_height: float = 1000.0,
    min_ratio_peak_top_edge: float = 1.7,
    min_scans_per_peak: int = 3,
    peak_duration_min: float = 0.0,
    peak_duration_max: float = 10.0,
    # RT 范围 / 同位素 / 对齐电荷（已核实 XML 序列化）
    rt_start: float | None = None,
    rt_end: float | None = None,
    isotope_mz_tol: float = 0.0005,
    isotope_mz_ppm_tol: float = 10.0,
    isotope_rt_tol: float | None = None,
    isotope_max_charge: int = 1,
    isotope_monotonic_shape: bool = False,
    require_same_charge: bool = False,
    group_mz_ppm_tol: float = 5.0,
    weight_mz: float = 5.0,
    weight_rt: float = 1.0,
    # GridMass 峰检测参数
    min_height: float = 1000.0,
    mz_tolerance: float = GRIDMASS_MZ_TOLERANCE,
    min_peak_width: float = 0.05,
    max_peak_width: float = 2.0,
    smoothing_time: float = 0.0,
    smoothing_mz: float = 0.0,
    false_positive_ratio: float = 0.5,
    ignore_times: str | None = None,
    # 保留时间对齐参数
    rt_tolerance: float = 0.2,
    mz_tol_align: float = 0.01,
    # 峰对齐（分组）参数
    group_mz_tol: float = 0.01,
    group_rt_tol: float = 0.2,
    # 缺失峰填充参数
    gapfill_intensity_tol: float = 0.2,
    gapfill_mz_tol: float = 0.01,
    gapfill_rt_tol: float = 0.2,
    # 通用参数
    suffix: str = "mzmine",
    mzmine_path: str = "mzmine",
    mzmine_memory: str = "none",
    mzmine_temp: str | None = None,
    mzmine_user: str | None = None,
    threads: int | None = None,
    mzmine_version: str = "auto",
    wavelet_scale_level: int = 30,
    wavelet_window_pct: float = 50.0,
    workflow: str = "legacy",
    export_ms2: bool = False,
    export_ms2_format: str = "mgf",
    export_ms1_full: bool = True,
    ms2_pairing_mz_tol: float = 0.01,
    ms2_pairing_mz_ppm_tol: float = 10.0,
    ms2_pairing_rt_tol: float = 0.2,
    ms2_pairing_rt_filter_mode: str = "feature_edges",
    # 补峰开关（T3）：True 保持既有补峰行为；False 不写 PeakFinder，导出对齐表
    gap_filling: bool = True,
    # 伴随原始信号事实（可选，默认开启）：本次运行真实输入的有界 MS1 来源事实，写
    # output_dir/MZ_source_signal_audit.json；调用方可用 inspect_source_signals=False
    # 节省资源。metadata_csv 为声明式角色元数据；角色缺失时记为 unavailable，不猜测 QC。
    metadata_csv: str | None = None,
    inspect_source_signals: bool = True,
) -> None:
    """
    使用 MZmine 3/4 完成 LC-MS 非靶向代谢组学数据预处理全流程。

    处理流程:
    1. 导入 mzML 原始数据
    2. MS1 质量检测（centroiding）
    3. MS2 质量检测（centroiding）
    4. GridMass 2D 峰检测（仅 MS1）
    5. 保留时间对齐（RANSAC aligner）
    6. 峰对齐 / 分组（Join aligner）
    7. 缺失峰填充（gap filling，可用 gap_filling 关闭）
    8. 导出特征定量表（CSV）

    适用于 LC-MS 非靶向代谢组学，不适用于 GC-MS。

    Parameters
    ----------
    input_dir : str
        包含 .mzML 文件的输入目录。
    output_dir : str
        输出目录，保存特征定量表。
    file_pattern : str, default="*.mzML"
        mzML 文件匹配模式。
    mass_detector : str, default="auto"
        质量检测算法: "auto"、"centroid"（质心化）, "exact_mass", "wavelet"。
        auto 遵循 MZmine 规则：profile 使用 Exact mass，centroid 使用 Centroid。
    ms1_noise_level : float, default=1000.0
        MS1 质量检测的噪声水平阈值。
    ms2_noise_level : float, default=100.0
        MS2 质量检测的噪声水平阈值。
    min_consecutive_scans, min_intensity_consecutive, min_absolute_height :
        workflow="official" 时 ADAP Chromatogram Builder 的峰构建阈值。
    chromatographic_threshold, min_search_range_rt, min_relative_height,
    min_feature_height, min_ratio_peak_top_edge, min_scans_per_peak,
    peak_duration_min, peak_duration_max :
        workflow="official" 时 MinimumSearch 解卷积参数。
    min_height : float, default=1000.0
        GridMass 峰检测最小强度阈值。
    mz_tolerance : float, default=0.1
        GridMass m/z 容差（绝对 m/z，非 ppm）。官方默认 0.1。
    min_peak_width : float, default=0.05
        最小色谱峰宽度（分钟）。
    max_peak_width : float, default=2.0
        最大色谱峰宽度（分钟）。
    smoothing_time : float, default=0.0
        GridMass 保留时间维度平滑窗口（分钟），0 表示关闭平滑。
        官方默认 0.05；0.0 为本工具工程默认（关闭平滑），docstring 保留差异说明。
    smoothing_mz : float, default=0.0
        GridMass m/z 维度平滑窗口，官方默认 0.05；0.0 为工程默认（关闭）。
    false_positive_ratio : float, default=0.5
        GridMass 假阳性强度相似度比率（官方默认 0.5）。
    ignore_times : str, optional
        GridMass "False+: Ignore times"，格式 "timeA-timeB, timeC-timeD"；
        None 时不写该参数（官方默认 "0-0" 不忽略任何区间）。
    rt_tolerance : float, default=0.2
        保留时间对齐容差（分钟）。
    mz_tol_align : float, default=0.01
        对齐的 m/z 容差（Da）。
    group_mz_tol : float, default=0.01
        峰分组的 m/z 容差（Da）。
    group_rt_tol : float, default=0.2
        峰分组的保留时间容差（分钟）。
    gapfill_intensity_tol : float, default=0.2
        缺失峰填充的强度容差。
    gapfill_mz_tol : float, default=0.01
        缺失峰填充的 m/z 容差（Da）。
    gapfill_rt_tol : float, default=0.2
        缺失峰填充的保留时间容差（分钟）。
    gap_filling : bool, default=True
        是否执行缺失峰填充。True（默认）保持既有行为：JoinAligner 后运行 PeakFinder
        并导出 ``*gapfilled`` 列表；False 时不写 PeakFinder，导出 JoinAligner 的
        ``{suffix}_grouped`` 对齐表。该开关只影响补峰与导出选表，不改变 KNN、
        UNKNOWN→0、QC 过滤等下游缺失值策略。
    metadata_csv : str, optional
        可选声明式角色元数据表（Sample/Group/Role 等）。仅用于原始来源事实的角色归属；
        角色缺失时记为 ``unavailable``，不猜测 QC，也不新增特征表前置条件。
    inspect_source_signals : bool, default=True
        是否附带采集原始 MS1 来源事实。True（默认）在解析/启动 MZmine 之前，用本次真实
        输入执行有界调查（默认 40 seeds / 3 samples / 500 scans），写
        ``MZ_source_signal_audit.json``；False 时记录 ``disabled`` 原因并完全跳过，供
        资源受限调用方关闭。该事实不改变任何科学参数、不新增固定流水线阶段、不自动
        回退软件，也不阻断原 MZmine 运行。
    suffix : str, default="mzmine"
        输出峰列表的名称后缀。
    mzmine_path : str, default="mzmine"
        MZmine 可执行文件路径。
    mzmine_memory : str, default="none"
        MZmine 内存策略。
    mzmine_temp : str, optional
        MZmine 临时目录。
    threads : int, optional
        并行线程数。4.x 多文件且未显式传参时强制为 1（mzML 解析并发 bug，实测
        JVM SIGSEGV，见 _effective_threads）。
    mzmine_version : str, default="auto"
        MZmine 版本族: "3" 或 "4"；4.x 是否需要 .mzuser 取决于发行版与运行环境。
        "auto" 时按路径标记或 --version 探测自动识别，失败回退 "4"。
    wavelet_scale_level : int, default=30
        mass_detector="wavelet" 时的 "Scale level"（官方参数无内嵌默认，不写必 NPE）。
        30 为工程默认（MZmine 2 惯例），按数据可调。
    wavelet_window_pct : float, default=50.0
        mass_detector="wavelet" 时的 "Wavelet window size (%)"。50.0 为工程默认。
    workflow : str, default="legacy"
        "legacy" 保留既有 GridMass + RANSAC 流程；"official" 使用官方推荐的
        ADAP + resolver + isotope finder/grouper + Join + gap filling 流程。
    rt_start, rt_end : float, optional
        workflow="official" 的 RT 范围（分钟）。两者需同时提供、双边有限且
        rt_start <= rt_end；缺省不限制。真实作用于 MS1 质量检测与 ADAP 色谱构建的
        Scan filters（4.3 已核实 retention_time/min/max），因此最终导出特征也被约束；
        MS2 质量检测保持全 RT 兼容。
    isotope_rt_tol : float, optional
        IsotopeGrouper 的 RT 容差；缺省沿用 group_rt_tol（保持既有默认）。
    isotope_monotonic_shape : bool, default=False
        IsotopeGrouper 的 "Monotonic shape"（官方默认 False）。
    require_same_charge : bool, default=False
        JoinAligner 的 "Require same charge state"（官方默认 False）。
    ms2_pairing_mz_tol, ms2_pairing_mz_ppm_tol : float
        MS/MS scan pairing 前体容差（"MS1 to MS2 precursor tolerance (m/z)"）。
    ms2_pairing_rt_tol : float, default=0.2
        ms2_pairing_rt_filter_mode="tolerance" 时 MS/MS scan pairing 的固定 RT 容差；
        模式为 "feature_edges" 时该数值被 MZmine 忽略。
    ms2_pairing_rt_filter_mode : str, default="feature_edges"
        "feature_edges" 或 "tolerance"；序列化为 selected="Use feature edges"/
        "Use tolerance"。
    export_ms1_full : bool, default=True
        仅在 workflow="official" 且 export_ms2=True 时生效。True（默认）在配对 MS2
        MGF/CSV 之外同时导出完整 MS1 表 ``feature_table_{suffix}_{}.csv``（全部行，两个
        视图共享 row ID 空间，配对 ID 是完整表的子集）；False 表示 deliberate paired-only
        scope，只导出 ``*_quant_full.csv`` + ``.mgf``。export_ms2=False 时必须保持 True。
    legacy 参数（min_height / mz_tolerance / min_peak_width / max_peak_width /
    smoothing_time / smoothing_mz / false_positive_ratio / ignore_times / rt_tolerance /
    mz_tol_align / wavelet_scale_level / wavelet_window_pct）:
        workflow="official" 不消费这些 GridMass/RANSAC 参数；传入非默认值会在 MZmine
        执行前抛 ValueError，避免被静默忽略。默认值与 workflow="legacy" 时不变。

    Outputs
    -------
    - feature_table_{suffix}.csv: 完整特征定量表
    - export_ms2=True 且 export_ms1_full=True 时另产出 feature_table_{suffix}_*_quant_full.csv
      与同名 .mgf（仅含配对 MS2 的行）
    - MZ_source_signal_audit.json: 原始 MS1 来源事实（独立于特征表，见
      inspect_source_signals）；原始中间产物位于 ``_provenance/source_signal_diagnostics/``，
      不新增对外导出的 MS1 矩阵，既有原生导出与 provenance 视图不变。
    """

    workflow = _validate_mzmine_workflow(workflow)
    if export_ms2 and workflow != "official":
        raise ValueError("MZmine MS2 export requires workflow='official'; legacy does not export MGF")
    inactive_legacy = _inactive_legacy_parameters(workflow, locals())
    if inactive_legacy:
        raise ValueError(
            "workflow='official' 不消费以下 legacy GridMass/RANSAC 参数，非默认值会被忽略: "
            + ", ".join(inactive_legacy)
            + "；请保持默认、移除这些参数，或改用 workflow='legacy'"
        )
    print("\n[MZmine] 开始 LC-MS 非靶向代谢组数据预处理全流程...")
    print(f"  输入目录: {input_dir}")
    if not isinstance(gap_filling, bool):
        raise ValueError("gap_filling must be bool")
    print("  工作流: 官方推荐" if workflow == "official" else "  工作流: MOA legacy")
    print("  峰检测算法: ADAP Chromatogram Builder" if workflow == "official" else "  峰检测算法: GridMass")
    print("  对齐方法: Join aligner" if workflow == "official" else "  对齐方法: RANSAC + Join aligner")
    print(f"  补峰(gap filling): {'开启' if gap_filling else '关闭'}")

    os.makedirs(output_dir, exist_ok=True)
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)

    mzml_files = glob_ci(input_abs, file_pattern)
    if not mzml_files:
        raise FileNotFoundError(f"在 {input_abs} 中未找到匹配 {file_pattern} 的 .mzML 文件")

    # 伴随事实：先于 MZmine 解析/启动（也先于任何科学参数序列化）采集本次真实输入的原始
    # MS1 来源事实，因此即使 MZmine 二进制缺失、认证失败或参数审计失败，事实仍然保留。
    # 该调用只写审计证据，不改变 MZmine 科学参数、不新增流水线阶段、不阻断主流程。
    _observe_mz_source_signals(
        input_abs,
        output_abs,
        mzml_files,
        metadata_csv=metadata_csv,
        inspect_source_signals=inspect_source_signals,
        workflow=workflow,
        peak_duration_min=peak_duration_min,
        peak_duration_max=peak_duration_max,
        min_peak_width=min_peak_width,
        max_peak_width=max_peak_width,
    )

    if workflow == "official":
        detector_name = _resolve_adap_mass_detector(mzml_files, mass_detector)
        # 先构建并落盘 XML，再解析二进制：即使 MZmine 启动失败也保留批处理证据。
        # mzmine_version 只影响两版本一致的 mass detection，精确版本从运行日志记录。
        batch_xml = _build_official_pipeline_batch_xml(
            mzml_files=mzml_files,
            output_dir=output_abs,
            mass_detector=detector_name,
            ms1_noise_level=ms1_noise_level,
            ms2_noise_level=ms2_noise_level,
            min_consecutive_scans=min_consecutive_scans,
            min_intensity_consecutive=min_intensity_consecutive,
            min_absolute_height=min_absolute_height,
            mz_tolerance_scan_to_scan=mz_tolerance_scan_to_scan,
            mz_tolerance_scan_to_scan_ppm=mz_tolerance_scan_to_scan_ppm,
            chromatographic_threshold=chromatographic_threshold,
            min_search_range_rt=min_search_range_rt,
            min_relative_height=min_relative_height,
            min_feature_height=min_feature_height,
            min_ratio_peak_top_edge=min_ratio_peak_top_edge,
            min_scans_per_peak=min_scans_per_peak,
            peak_duration_min=peak_duration_min,
            peak_duration_max=peak_duration_max,
            rt_start=rt_start,
            rt_end=rt_end,
            isotope_mz_tol=isotope_mz_tol,
            isotope_mz_ppm_tol=isotope_mz_ppm_tol,
            isotope_rt_tol=isotope_rt_tol,
            isotope_max_charge=isotope_max_charge,
            isotope_monotonic_shape=isotope_monotonic_shape,
            require_same_charge=require_same_charge,
            group_mz_ppm_tol=group_mz_ppm_tol,
            weight_mz=weight_mz,
            weight_rt=weight_rt,
            group_mz_tol=group_mz_tol,
            group_rt_tol=group_rt_tol,
            gapfill_intensity_tol=gapfill_intensity_tol,
            gapfill_mz_tol=gapfill_mz_tol,
            gapfill_rt_tol=gapfill_rt_tol,
            gap_filling=gap_filling,
            suffix=suffix,
            export_ms2=export_ms2,
            export_ms2_format=export_ms2_format,
            export_ms1_full=export_ms1_full,
            ms2_pairing_mz_tol=ms2_pairing_mz_tol,
            ms2_pairing_mz_ppm_tol=ms2_pairing_mz_ppm_tol,
            ms2_pairing_rt_tol=ms2_pairing_rt_tol,
            ms2_pairing_rt_filter_mode=ms2_pairing_rt_filter_mode,
            mzmine_version="4",
        )
        batch_file = _write_batch_xml(output_abs, "DataPreprocessingOfficial", batch_xml)
        binary = _resolve_mzmine_binary(mzmine_path)
        version = _detect_mzmine_version(binary, mzmine_version)
        threads = _effective_threads(version, len(mzml_files), threads)
        print(f"  质量检测器: {detector_name}")
        print(f"  找到 {len(mzml_files)} 个输入文件，MZmine 版本族: {version}")
        run_parameters = {
            "workflow": workflow,
            "mass_detector": detector_name,
            "ms1_noise_level": ms1_noise_level,
            "ms2_noise_level": ms2_noise_level,
            "min_consecutive_scans": min_consecutive_scans,
            "min_intensity_consecutive": min_intensity_consecutive,
            "min_absolute_height": min_absolute_height,
            "mz_tolerance_scan_to_scan": mz_tolerance_scan_to_scan,
            "mz_tolerance_scan_to_scan_ppm": mz_tolerance_scan_to_scan_ppm,
            "chromatographic_threshold": chromatographic_threshold,
            "min_search_range_rt": min_search_range_rt,
            "min_relative_height": min_relative_height,
            "min_feature_height": min_feature_height,
            "min_ratio_peak_top_edge": min_ratio_peak_top_edge,
            "min_scans_per_peak": min_scans_per_peak,
            "peak_duration_min": peak_duration_min,
            "peak_duration_max": peak_duration_max,
            "rt_start": rt_start,
            "rt_end": rt_end,
            "isotope_mz_tol": isotope_mz_tol,
            "isotope_mz_ppm_tol": isotope_mz_ppm_tol,
            "isotope_rt_tol": isotope_rt_tol,
            "isotope_monotonic_shape": isotope_monotonic_shape,
            "isotope_max_charge": isotope_max_charge,
            "require_same_charge": require_same_charge,
            "group_mz_tol": group_mz_tol,
            "group_mz_ppm_tol": group_mz_ppm_tol,
            "group_rt_tol": group_rt_tol,
            "weight_mz": weight_mz,
            "weight_rt": weight_rt,
            "gapfill_intensity_tol": gapfill_intensity_tol,
            "gapfill_mz_tol": gapfill_mz_tol,
            "gapfill_rt_tol": gapfill_rt_tol,
            "gap_filling": gap_filling,
            "export_ms2": export_ms2,
            "export_ms2_format": export_ms2_format,
            "export_ms1_full": export_ms1_full,
            "ms2_pairing_mz_tol": ms2_pairing_mz_tol,
            "ms2_pairing_mz_ppm_tol": ms2_pairing_mz_ppm_tol,
            "ms2_pairing_rt_tol": ms2_pairing_rt_tol,
            "ms2_pairing_rt_filter_mode": ms2_pairing_rt_filter_mode,
        }
        try:
            csv_files = _run_mzmine_batch(
                binary, batch_file, version, "DataPreprocessingOfficial", output_abs, suffix,
                mzmine_memory=mzmine_memory, mzmine_temp=mzmine_temp,
                mzmine_user=mzmine_user, threads=threads,
                # MZmine 4.7.x rejects hand-authored batch files as legacy
                # parameter sets when this compatibility flag is disabled.
                ignore_parameter_warnings=True,
                run_parameters=run_parameters,
            )
            _verify_final_rt(csv_files, rt_start, rt_end)
            print(f"  官方工作流特征表已保存: {len(csv_files)} 个文件")
            for csv_file in csv_files:
                print(f"    {os.path.basename(csv_file)} ({os.path.getsize(csv_file):,} bytes)")
            if export_ms2:
                # 分开校验完整 MS1 表与配对 MS2 表/MGF：配对 ID 必须落在完整 MS1 的 ID
                # 空间内且与 MGF 一致；deliberate paired-only scope（export_ms1_full=False）
                # 只校验配对视图，不把“没有完整表”误判为缺陷。
                _validate_ms2_exports(csv_files, require_full_ms1=export_ms1_full)
        except Exception:
            print(f"  [证据] 已保留批处理 XML 与运行日志: {batch_file}")
            raise
        return

    binary = _resolve_mzmine_binary(mzmine_path)
    version = _detect_mzmine_version(binary, mzmine_version)
    threads = _effective_threads(version, len(mzml_files), threads)
    print(f"  找到 {len(mzml_files)} 个输入文件")
    print(f"  MZmine 版本族: {version}"
          f"（{'3.9.0 无认证' if version == '3' else '4.7.30 认证门控'}）")
    # 单文件输入: RANSAC 需要 ≥2 个特征列表建模型，跳过该步骤（多文件不受影响）
    include_ransac = len(mzml_files) > 1
    if not include_ransac:
        print("  提示: 单文件输入，跳过 RANSAC 保留时间对齐步骤（需 ≥2 文件）")

    legacy_mass_detector = "centroid" if str(mass_detector).strip().lower() == "auto" else mass_detector
    # legacy GridMass 流程不消费官方 ADAP 流程新增参数；显式报出被忽略项，避免静默丢失。
    official_only = {
        "rt_start": (rt_start, None),
        "rt_end": (rt_end, None),
        "isotope_rt_tol": (isotope_rt_tol, None),
        "isotope_monotonic_shape": (isotope_monotonic_shape, False),
        "require_same_charge": (require_same_charge, False),
        "ms2_pairing_mz_tol": (ms2_pairing_mz_tol, 0.01),
        "ms2_pairing_mz_ppm_tol": (ms2_pairing_mz_ppm_tol, 10.0),
        "ms2_pairing_rt_tol": (ms2_pairing_rt_tol, 0.2),
        "ms2_pairing_rt_filter_mode": (ms2_pairing_rt_filter_mode, "feature_edges"),
        "export_ms1_full": (export_ms1_full, True),
    }
    ignored_official = [
        name for name, (value, default) in official_only.items() if value != default
    ]
    if ignored_official:
        print("  [警告] legacy 工作流不支持以下官方流程参数，已忽略: "
              + ", ".join(ignored_official))
    batch_xml = _build_full_pipeline_batch_xml(
        mzml_files=mzml_files,
        output_dir=output_abs,
        mass_detector=legacy_mass_detector,
        ms1_noise_level=ms1_noise_level,
        ms2_noise_level=ms2_noise_level,
        min_height=min_height,
        mz_tolerance=mz_tolerance,
        min_peak_width=min_peak_width,
        max_peak_width=max_peak_width,
        rt_tolerance=rt_tolerance,
        mz_tol_align=mz_tol_align,
        group_mz_tol=group_mz_tol,
        group_rt_tol=group_rt_tol,
        gapfill_intensity_tol=gapfill_intensity_tol,
        gapfill_mz_tol=gapfill_mz_tol,
        gapfill_rt_tol=gapfill_rt_tol,
        suffix=suffix,
        mzmine_version=version,
        smoothing_time=smoothing_time,
        smoothing_mz=smoothing_mz,
        false_positive_ratio=false_positive_ratio,
        ignore_times=ignore_times,
        require_same_charge=False,
        weight_mz=weight_mz,
        weight_rt=weight_rt,
        include_ransac=include_ransac,
        wavelet_scale_level=wavelet_scale_level,
        wavelet_window_pct=wavelet_window_pct,
        gap_filling=gap_filling,
    )

    batch_file = _write_batch_xml(output_abs, "DataPreprocessing", batch_xml)

    # legacy 路径同样保存 requested 参数，供 requested/serialized/observed 审计使用。
    legacy_run_parameters = {
        "workflow": workflow,
        "mass_detector": legacy_mass_detector,
        "ms1_noise_level": ms1_noise_level,
        "ms2_noise_level": ms2_noise_level,
        "min_height": min_height,
        "mz_tolerance": mz_tolerance,
        "min_peak_width": min_peak_width,
        "max_peak_width": max_peak_width,
        "smoothing_time": smoothing_time,
        "smoothing_mz": smoothing_mz,
        "false_positive_ratio": false_positive_ratio,
        "ignore_times": ignore_times,
        "rt_tolerance": rt_tolerance,
        "mz_tol_align": mz_tol_align,
        "group_mz_tol": group_mz_tol,
        "group_rt_tol": group_rt_tol,
        "gapfill_intensity_tol": gapfill_intensity_tol,
        "gapfill_mz_tol": gapfill_mz_tol,
        "gapfill_rt_tol": gapfill_rt_tol,
        "gap_filling": gap_filling,
        "include_ransac": include_ransac,
    }

    try:
        csv_files = _run_mzmine_batch(
            binary, batch_file, version, "DataPreprocessing", output_abs, suffix,
            mzmine_memory=mzmine_memory, mzmine_temp=mzmine_temp,
            mzmine_user=mzmine_user, threads=threads,
            run_parameters=legacy_run_parameters,
        )
        print(f"  特征定量表已保存: {len(csv_files)} 个文件")
        for csv_file in csv_files:
            print(f"    {os.path.basename(csv_file)} ({os.path.getsize(csv_file):,} bytes)")
        print("[MZmine] 数据预处理全流程完成")
    except _MZmineAuthError as e:
        print(f"  [警告] MZmine 数据预处理被 MZmine.io 认证拦截（仅 4.x）：{e}")
        print("    已成功: 数据导入, MS1/MS2 质量检测")
        print("    失败步骤: GridMass 峰检测 或 CSV 导出（需认证）")
        print("    未执行步骤: RANSAC 对齐, Join 对齐"
              + (", Gap 填充" if gap_filling else "（未请求 Gap 填充）"))
        print("  解决方案:")
        print("    1. 推荐使用无认证 MZmine 3.9.0（mzmine_version='3'）")
        print("    2. 或提供 .mzuser 登录文件（mzmine_user 参数）")
        print("  [MZmine] 预处理流程因认证限制中止")
        raise RuntimeError(f"MZmine DataPreprocessing authentication blocked: {e}") from e


_FBMN_EXPORT_MODULE = (
    "io.github.mzmine.modules.io.export_features_gnps.fbmn.GnpsFbmnExportAndSubmitModule"
)


def _ms2_pairing_parameters(mz_tol: float = 0.01, mz_ppm_tol: float = 10.0,
                            rt_tol: float = 0.2,
                            rt_filter_mode: str = "feature_edges") -> str:
    """MinimumSearch resolver 的 MS/MS scan pairing 参数块（开启 MS2 导出时必需）。

    没有它，解卷积后的特征不会带 MS2 关联，后续 GNPS 导出拿不到谱图。

    已核实字段（本机 4.3 GroupMS2Parameters / loader）:
      - 前体容差字段名 "MS1 to MS2 precursor tolerance (m/z)"，内嵌
        absolutetolerance/ppmtolerance；
      - RT 过滤是带 selected unique id 的参数："Use tolerance" 时读取数值，
        "Use feature edges" 时忽略数值。旧实现固定写 selected="Use feature edges"
        并把数值当固定容差，语义错误。
    """
    mode = _normalize_ms2_pairing_rt_filter_mode(rt_filter_mode)
    return f"""
        <parameter name="MS/MS scan pairing" selected="true">
            <parameter name="MS1 to MS2 precursor tolerance (m/z)">
                <absolutetolerance>{mz_tol}</absolutetolerance>
                <ppmtolerance>{mz_ppm_tol}</ppmtolerance>
            </parameter>
            <parameter name="Retention time filter" selected="{mode}" unit="MINUTES">{rt_tol}</parameter>
            <parameter name="Minimum relative feature height" selected="true">0.25</parameter>
            <parameter name="Minimum required signals" selected="true">1</parameter>
            <parameter name="Limit by ion mobility edges">false</parameter>
            <parameter name="Merge MS/MS spectra (TIMS)">false</parameter>
            <parameter name="Minimum signal intensity (absolute, TIMS)" selected="false">250.0</parameter>
            <parameter name="Minimum signal intensity (relative, TIMS)" selected="true">0.01</parameter>
        </parameter>"""


def _csv_export_step(feature_pattern: str, output_dir: str, suffix: str, step_label: str) -> str:
    """导出完整特征表（全部行）的 CSVExportModularModule 步骤。

    与 ``_fbmn_export_step`` 使用同一 ``feature_pattern``，因此完整 MS1 表与配对的
    ``*_quant_full.csv``/``.mgf`` 来自同一特征列表、共享 row ID 空间。此步骤不加
    ``Filter rows`` 过滤，保留全部特征行（含未配到 MS2 的 MS1 行）。
    """
    return f"""
    <!-- ===== {step_label}: 导出完整 MS1 特征表（全部行） ===== -->
    <batchstep method="io.github.mzmine.modules.io.export_features_csv.CSVExportModularModule" parameter_version="1">
        <parameter name="Feature lists" type="NAME_PATTERN"><name_pattern>{feature_pattern}</name_pattern></parameter>
        <parameter name="Filename"><current_file>{output_dir}/feature_table_{suffix}_{{}}.csv</current_file></parameter>
        <parameter name="Field separator">,</parameter>
    </batchstep>"""


def _fbmn_export_step(feature_pattern: str, output_dir: str, suffix: str, step_label: str) -> str:
    """GNPS FBMN 同步导出：同一特征列表导出配对的 MGF 与 comprehensive CSV。

    用 ``GnpsFbmnExportAndSubmitModule``（不是 AdapMgfExportModule —— 后者是 GC 同位素
    图案导出，不能作为 LC-MS/MS 谱）。``Filter rows=ONLY WITH MS2`` 保证 MGF 的
    FEATURE_ID 与 CSV 的 row ID 一一对应；``Submit to GNPS`` 关闭，不联网提交。
    """
    return f"""
    <!-- ===== {step_label}: 导出配对 LC-MS/MS MGF 和 CSV ===== -->
    <batchstep method="{_FBMN_EXPORT_MODULE}" parameter_version="2">
        <parameter name="Feature lists" type="NAME_PATTERN">
            <name_pattern>{feature_pattern}</name_pattern>
        </parameter>
        <parameter name="Filename">
            <current_file>{output_dir}/feature_table_{suffix}_{{}}.mgf</current_file>
        </parameter>
        <parameter name="Merge MS/MS (experimental)" selected="false"/>
        <parameter name="Filter rows">ONLY WITH MS2</parameter>
        <parameter name="Feature intensity">Area</parameter>
        <parameter name="CSV export">COMPREHENSIVE</parameter>
        <parameter name="Submit to GNPS" selected="false"/>
        <parameter name="Open folder">false</parameter>
    </batchstep>"""


def _build_adap_batch_xml(
    mzml_files: list,
    output_dir: str,
    ms1_noise_level: float,
    ms2_noise_level: float,
    min_consecutive_scans: int,
    min_intensity_consecutive: float,
    min_absolute_height: float,
    mz_tolerance_scan_to_scan: float,
    min_feature_height: float,
    min_relative_height: float,
    peak_duration_min: float,
    peak_duration_max: float,
    suffix: str,
    skip_resolver: bool = False,
    export_ms2: bool = False,
    export_ms2_format: str = "mgf",
    mzmine_version: str = "4",
    chromatographic_threshold: float = 0.95,
    min_search_range_rt: float = 0.05,
    min_ratio_peak_top_edge: float = 0.0,
    mass_detector: str = "Centroid",
    mz_tolerance_scan_to_scan_ppm: float = 0.0,
    rt_start: float | None = None,
    rt_end: float | None = None,
    ms2_pairing_mz_tol: float = 0.01,
    ms2_pairing_mz_ppm_tol: float = 10.0,
    ms2_pairing_rt_tol: float = 0.2,
    ms2_pairing_rt_filter_mode: str = "feature_edges",
) -> str:
    """
    构建 MZmine ADAP 峰检测与解卷积批处理 XML（适配 MZmine 3.9.0 / 4.x）。

    skip_resolver=True（默认，无认证降级路径）:
        导入 → 质量检测 → ModularADAPChromatogramBuilder → CSV 导出 EIC 特征
    skip_resolver=False:
        导入 → 质量检测 → ModularADAPChromatogramBuilder → Resolver → CSV 导出
    export_ms2=True:
        必须 skip_resolver=False；以 resolver MS/MS scan pairing 关联碎片谱，再用
        FBMN 同步导出 MGF 和 comprehensive CSV（相同 row ID，仅含有 MS2 的行）。
        配对前体容差与 RT 过滤模式可配置（默认 0.01 Da / 10 ppm、feature RT edges），
        不复用色谱构建容差。不支持 MSP；不提交 GNPS，不合并 MS/MS。
        此处只构建导出契约，不保证输入含可配对谱图或整个批处理已经执行成功。

    rt_start/rt_end 只作用于 MS1 质量检测与 ADAP 构建的 Scan filters（4.3 已核实的
    ``retention_time/min/max`` 结构）；MS2 全 RT 兼容。

    版本差异（2026-08-18 双版本 jar 字节码校准）:
        - 质量检测: 两版本均按 MS level 拆分 MS1/MS2 两步（3.9.0 同样支持 Scan filters）
        - ADAP m/z 容差参数名两版本统一 "Scan to scan accuracy (m/z)"（4.7.30 全 jar
          无 "m/z tolerance (scan-to-scan)" 该名，旧 4.x 分支会被 --ignore-parameter-warnings
          静默忽略、容差回落模块默认 0.002 Da/10 ppm——G1 静默改参 bug 已修复）
        - MinimumSearch resolver 的 "Dimension" 两版本均有（3.9.0 旧注释错误）

    MZmine 4.x 认证要求:
        是否要求 MZmine.io .mzuser 由发行版与运行环境决定。认证阻塞时会保留工具日志
        并抛出阶段错误；不得把版本探测成功当作批处理成功。

    resolver 参数默认值说明: Chromatographic threshold / Minimum search range /
    Min ratio of peak top/edge 的官方默认分别为 0.85 / 0.05 / 1.7。本工具默认
    0.95 / 0.05 / 0.0（ct 更严、ratio 不设峰顶/边缘比，属工程选择；msr 已从 0.0
    修正为官方 0.05——0.0 实测必空表）。按数据可调。
    """

    if export_ms2:
        if export_ms2_format != "mgf":
            raise ValueError(f"export_ms2_format 仅支持 LC-MS/MS 'mgf'，收到 {export_ms2_format!r}")
        if skip_resolver:
            raise ValueError("LC-MS/MS export_ms2 需要 skip_resolver=False 以执行 MS/MS scan pairing")

    _validate_mzmine_numeric_parameters(
        ms2_pairing_mz_tol=ms2_pairing_mz_tol, ms2_pairing_mz_ppm_tol=ms2_pairing_mz_ppm_tol,
        ms2_pairing_rt_tol=ms2_pairing_rt_tol,
    )
    rt_range = _validate_rt_range(rt_start, rt_end)

    file_elements = "\n".join(
        f'        <file>{escape(os.path.abspath(f))}</file>' for f in mzml_files
    )

    # MZmine 4.x 模块 Java 全限定类名（拆出常量以缩短 XML 模板物理行，输出内容不变）
    minsearch_resolver_module = (
        "io.github.mzmine.modules.dataprocessing.featdet_chromatogramdeconvolution."
        "minimumsearch.MinimumSearchFeatureResolverModule"
    )
    adap_chrom_builder_module = (
        "io.github.mzmine.modules.dataprocessing.featdet_adapchromatogrambuilder."
        "ModularADAPChromatogramBuilderModule"
    )
    # 注意：MZmine 4.x 不再提供 ADAP 小波（CWT）解卷积模块（GitHub issue #1817），
    # 解卷积统一使用 MinimumSearchFeatureResolver（局部最小值法）。
    # 原 ADAP 的 S/N、小波参数（sn_threshold/sn_estimator/coefficient_area_threshold
    # /rt_wavelet_min/max）无法映射到该 resolver，已从签名移除。

    n_massdet = 2
    adap_step = 2 + n_massdet
    resolver_step_no = adap_step + 1
    csv_step_no = adap_step + 1 + (0 if skip_resolver else 1)
    mass_detection_xml = _mass_detection_steps(
        mzmine_version, mass_detector, ms1_noise_level, ms2_noise_level, step_start=2,
        rt_start=rt_range[0] if rt_range else None,
        rt_end=rt_range[1] if rt_range else None)
    adap_scan_filters = _scan_filter_xml(
        1, rt_range[0] if rt_range else None, rt_range[1] if rt_range else None)
    # 官方参数名（3.9.0 / 4.7.30 一致）: "Scan to scan accuracy (m/z)"
    adap_mz_tol_param = "Scan to scan accuracy (m/z)"
    dimension_line = '\n        <parameter name="Dimension">Retention time</parameter>'
    peak_duration_range_xml = _double_range_xml(
        "Peak duration range (min/mobility)", peak_duration_min, peak_duration_max)
    pairing_parameters = _ms2_pairing_parameters(
        mz_tol=ms2_pairing_mz_tol, mz_ppm_tol=ms2_pairing_mz_ppm_tol,
        rt_tol=ms2_pairing_rt_tol, rt_filter_mode=ms2_pairing_rt_filter_mode,
    ) if export_ms2 else ""

    # 构建 resolver 步骤（可选）
    resolver_step = ""
    csv_feature_pattern = f"*{suffix}_eic*"  # 无 resolver 时导出 EIC 特征
    if not skip_resolver:
        csv_feature_pattern = f"*{suffix}"   # 有 resolver 时导出解卷积后特征
        resolver_step = f"""
    <!-- ===== Step {resolver_step_no}: MinimumSearch feature resolver —— 解卷积 ===== -->
    <batchstep method="{minsearch_resolver_module}"
               parameter_version="{'2' if export_ms2 else '1'}">
        <parameter name="Feature lists" type="NAME_PATTERN">
            <name_pattern>*{suffix}_eic*</name_pattern>
        </parameter>
        <parameter name="Suffix">{suffix}</parameter>
        <parameter name="Original feature list">KEEP</parameter>{dimension_line}{pairing_parameters}
        <parameter name="Chromatographic threshold">{chromatographic_threshold}</parameter>
        <parameter name="Minimum search range RT/Mobility (absolute)">{min_search_range_rt:.3f}</parameter>
        <parameter name="Minimum relative height">{min_relative_height}</parameter>
        <parameter name="Minimum absolute height">{min_feature_height}</parameter>
        <parameter name="Min ratio of peak top/edge">{min_ratio_peak_top_edge:.2f}</parameter>
        {peak_duration_range_xml}
        <parameter name="Minimum scans (data points)">3</parameter>
    </batchstep>"""

    export_step = f"""
    <!-- ===== Step {csv_step_no}: 导出特征表为 CSV ===== -->
    <batchstep method="io.github.mzmine.modules.io.export_features_csv.CSVExportModularModule"
               parameter_version="1">
        <parameter name="Feature lists" type="NAME_PATTERN">
            <name_pattern>{csv_feature_pattern}</name_pattern>
        </parameter>
        <parameter name="Filename">
            <current_file>{output_dir}/feature_table_{suffix}_{{}}.csv</current_file>
        </parameter>
        <parameter name="Field separator">,</parameter>
    </batchstep>"""
    if export_ms2:
        export_step = _fbmn_export_step(
            csv_feature_pattern, output_dir, suffix, f"Step {csv_step_no}"
        )

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<batch>
    <!-- ===== Step 1: 导入原始数据 ===== -->
    <batchstep method="io.github.mzmine.modules.io.import_rawdata_all.AllSpectralDataImportModule"
               parameter_version="1">
        <parameter name="File names">
{file_elements}
        </parameter>
        <parameter name="Spectral library files"/>
    </batchstep>
{mass_detection_xml}

    <!-- ===== Step {adap_step}: ADAP Chromatogram Builder —— 构建 EIC（MZmine 4.x: ModularADAP）===== -->
    <batchstep method="{adap_chrom_builder_module}"
               parameter_version="1">
        <parameter name="Raw data files" type="BATCH_LAST_FILES"/>
        <!-- 显式锁定 MS1 避免 MS2 扫描进入 EIC 构建（legacy ms_level 数字格式）；
             RT 约束只用已核实的 retention_time/min/max -->
{adap_scan_filters}
        <parameter name="Minimum consecutive scans">{min_consecutive_scans}</parameter>
        <parameter name="Minimum intensity for consecutive scans">{min_intensity_consecutive}</parameter>
        <parameter name="Minimum absolute height">{min_absolute_height}</parameter>
        <parameter name="{adap_mz_tol_param}">
            <absolutetolerance>{mz_tolerance_scan_to_scan}</absolutetolerance>
            <ppmtolerance>{mz_tolerance_scan_to_scan_ppm}</ppmtolerance>
        </parameter>
        <parameter name="Suffix">{suffix}_eic</parameter>
    </batchstep>{resolver_step}

{export_step}
</batch>
"""
    return xml


def peak_detection_mzmine_adap_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    # 质量检测参数
    ms1_noise_level: float = 1000.0,
    ms2_noise_level: float = 100.0,
    # ADAP Chromatogram Builder 参数
    min_consecutive_scans: int = 5,
    min_intensity_consecutive: float = 3000.0,
    min_absolute_height: float = 10000.0,
    mz_tolerance_scan_to_scan: float = 0.003,
    # ADAP Resolver 参数 (仅 skip_resolver=False 时使用)
    min_feature_height: float = 10000.0,
    peak_duration_min: float = 0.01,
    peak_duration_max: float = 10.0,
    min_relative_height: float = 0.0,
    chromatographic_threshold: float = 0.95,
    min_search_range_rt: float = 0.05,
    min_ratio_peak_top_edge: float = 0.0,
    # RT 范围（已核实 retention_time/min/max；缺省不限制）
    rt_start: float | None = None,
    rt_end: float | None = None,
    # MS/MS 谱图导出（可选，默认关闭）
    export_ms2: bool = False,
    export_ms2_format: str = "mgf",
    ms2_pairing_mz_tol: float = 0.01,
    ms2_pairing_mz_ppm_tol: float = 10.0,
    ms2_pairing_rt_tol: float = 0.2,
    ms2_pairing_rt_filter_mode: str = "feature_edges",
    # 通用参数
    suffix: str = "adap",
    mzmine_path: str = "mzmine",
    mzmine_memory: str = "none",
    mzmine_temp: str | None = None,
    mzmine_user: str | None = None,
    threads: int | None = None,
    skip_resolver: bool = True,
    mzmine_version: str = "auto",
    mass_detector: str = "auto",
    mz_tolerance_scan_to_scan_ppm: float = 0.0,
) -> None:
    """
    使用 MZmine 4 的 ADAP（Automated Data Analysis Pipeline）算法对 LC-MS 数据进行
    色谱峰检测与解卷积。

    ADAP 流程包含三个阶段：
    1. 质量检测——profile 输入自动使用 Exact mass，centroid 输入使用 Centroid
    2. ADAP Chromatogram Builder —— 从质谱扫描中构建提取离子色谱图（EIC）
    3. 可选 MinimumSearch Resolver —— 局部最小值法对 EIC 进行解卷积
       （MZmine 4.x 已移除 ADAP 小波/CWT 解卷积模块，见 GitHub issue #1817；
        本实现以 MinimumSearchFeatureResolver 替代）

    MZmine 版本族说明（2026-08-18 实测更正）:
        - 4.7.30（默认）: 本机 mzmine-community 构建实测解卷积/导出无需 MZmine.io 认证
          （旧注释"需认证"仅适用于部分发行版构建；如遇认证拦截见错误分支提示）。
        - 3.9.0（mzmine_version="3"）: 无认证门控；本机便携版批处理任务无法启动
          （环境阻塞实录见 test_py/MZmine/sections/ 验证记录）。

    Parameters
    ----------
    ...
    mass_detector : str, default="auto"
        质量检测器。可选 ``auto``、``centroid``、``exact_mass`` 或 ``wavelet``。
        ``auto`` 根据 mzML 首个 spectrum 的官方 profile/centroid CV 元数据选择；
        profile 数据显式选择 centroid 会报错；Exact mass 是 profile HRMS 的官方路径。
    mz_tolerance_scan_to_scan_ppm : float, default=0.0
        ADAP scan-to-scan m/z tolerance 的 ppm 分量。保留 0.0 默认以兼容既有结果；
        Orbitrap 数据可按官方建议设置 5-10 ppm，与绝对容差共同生效。
    mzmine_user : str, optional
        MZmine.io 用户文件路径 (.mzuser), 用于需要认证的模块。
    threads : int, optional
        并行线程数。MZmine 4.7.30 多文件并发导入存在 mzML 解析并发 bug（实测 JVM
        SIGSEGV），未显式传参时多文件默认强制 1（见 _effective_threads）。
    skip_resolver : bool, default=True
        是否跳过 Resolver 解卷积步骤（无认证降级路径；有认证环境可设 False 完整解卷积）。
    min_relative_height : float, default=0.0
        MinimumSearch Resolver 的 "Minimum relative height"（相对最高峰的比值 0-1）。
        仅 skip_resolver=False 时生效。
    chromatographic_threshold : float, default=0.95
        Resolver 的 "Chromatographic threshold"。官方默认 0.85；0.95 为工程默认。
    min_search_range_rt : float, default=0.05
        Resolver 的 "Minimum search range RT/Mobility (absolute)"（官方默认 0.05）。
        2026-08-18 实测: 0.0（旧工程默认）使 MinimumSearch 搜索窗口零宽，任何数据
        解卷积必产出空表（DY-1-1 实测 0 特征 vs 0.05 时 755 特征），故默认改为官方值。
    min_ratio_peak_top_edge : float, default=0.0
        Resolver 的 "Min ratio of peak top/edge"。官方默认 1.7；0.0 表示不设峰顶/边缘比。
    export_ms2 : bool, default=False
        是否使用 FBMN 同步导出 LC-MS/MS MGF 和 CSV；必须 skip_resolver=False。
        仅导出有配对 MS2 的行，CSV row ID 与 MGF FEATURE_ID/SCANS 一致。
    export_ms2_format : str, default="mgf"
        仅支持 "mgf" (GnpsFbmnExportAndSubmitModule)；"msp" 明确报错。
    mzmine_version : str, default="auto"
        MZmine 版本族: "3" 或 "4"；4.x 是否需要 .mzuser 取决于发行版与运行环境。
        "auto" 时按路径标记或 --version 探测自动识别，失败回退 "4"。

    Outputs
    -------
    - export_ms2=False: feature_table_{suffix}_{feature_list}.csv，完整 CSV 特征表。
    - export_ms2=True: feature_table_{suffix}_{feature_list}.mgf 及同基名 _quant_full.csv。
      ID 在每对文件内对应，不保证跨 feature list 唯一；构建 XML 不代表真实 MS2 导出成功。
    """

    resolver_status = "跳过（默认仅输出 EIC）" if skip_resolver else "启用（MinimumSearch）"
    print(f"\n[MZmine-ADAP] 开始 ADAP 峰检测{'（无解卷积）' if skip_resolver else '与解卷积'}...")
    print(f"  输入目录: {input_dir}")
    print(f"  色谱构建: min_consecutive_scans={min_consecutive_scans}")
    print(f"  解卷积: {resolver_status}")
    print(f"  峰宽范围: {peak_duration_min} - {peak_duration_max} min")
    if skip_resolver:
        print("  提示: 默认只输出 ADAP EIC，未执行 MinimumSearch 解卷积；")
        print("        如需解卷积，请设置 skip_resolver=False（发行版若要求认证会明确报错）")

    os.makedirs(output_dir, exist_ok=True)
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)

    mzml_files = glob_ci(input_abs, file_pattern)
    if not mzml_files:
        raise FileNotFoundError(f"在 {input_abs} 中未找到匹配 {file_pattern} 的 .mzML 文件")

    detector_name = _resolve_adap_mass_detector(mzml_files, mass_detector)
    print(f"  质量检测器: {detector_name}")

    binary = _resolve_mzmine_binary(mzmine_path)
    version = _detect_mzmine_version(binary, mzmine_version)
    threads = _effective_threads(version, len(mzml_files), threads)
    print(f"  找到 {len(mzml_files)} 个输入文件")
    print(f"  MZmine 版本族: {version}"
          f"（{'3.x' if version == '3' else '4.x'}；认证由具体发行版决定）")

    batch_xml = _build_adap_batch_xml(
        mzml_files=mzml_files,
        output_dir=output_abs,
        ms1_noise_level=ms1_noise_level,
        ms2_noise_level=ms2_noise_level,
        min_consecutive_scans=min_consecutive_scans,
        min_intensity_consecutive=min_intensity_consecutive,
        min_absolute_height=min_absolute_height,
        mz_tolerance_scan_to_scan=mz_tolerance_scan_to_scan,
        min_feature_height=min_feature_height,
        min_relative_height=min_relative_height,
        peak_duration_min=peak_duration_min,
        peak_duration_max=peak_duration_max,
        suffix=suffix,
        skip_resolver=skip_resolver,
        export_ms2=export_ms2,
        export_ms2_format=export_ms2_format,
        mzmine_version=version,
        chromatographic_threshold=chromatographic_threshold,
        min_search_range_rt=min_search_range_rt,
        min_ratio_peak_top_edge=min_ratio_peak_top_edge,
        mass_detector=detector_name,
        mz_tolerance_scan_to_scan_ppm=mz_tolerance_scan_to_scan_ppm,
        rt_start=rt_start,
        rt_end=rt_end,
        ms2_pairing_mz_tol=ms2_pairing_mz_tol,
        ms2_pairing_mz_ppm_tol=ms2_pairing_mz_ppm_tol,
        ms2_pairing_rt_tol=ms2_pairing_rt_tol,
        ms2_pairing_rt_filter_mode=ms2_pairing_rt_filter_mode,
    )

    batch_file = _write_batch_xml(output_abs, "ADAP", batch_xml)

    run_parameters = {
        "mass_detector": detector_name,
        "ms1_noise_level": ms1_noise_level,
        "ms2_noise_level": ms2_noise_level,
        "min_consecutive_scans": min_consecutive_scans,
        "min_intensity_consecutive": min_intensity_consecutive,
        "min_absolute_height": min_absolute_height,
        "mz_tolerance_scan_to_scan": mz_tolerance_scan_to_scan,
        "mz_tolerance_scan_to_scan_ppm": mz_tolerance_scan_to_scan_ppm,
        "min_feature_height": min_feature_height,
        "min_relative_height": min_relative_height,
        "peak_duration_min": peak_duration_min,
        "peak_duration_max": peak_duration_max,
        "chromatographic_threshold": chromatographic_threshold,
        "min_search_range_rt": min_search_range_rt,
        "min_ratio_peak_top_edge": min_ratio_peak_top_edge,
        "rt_start": rt_start,
        "rt_end": rt_end,
        "skip_resolver": skip_resolver,
        "export_ms2": export_ms2,
        "export_ms2_format": export_ms2_format,
        "ms2_pairing_mz_tol": ms2_pairing_mz_tol,
        "ms2_pairing_mz_ppm_tol": ms2_pairing_mz_ppm_tol,
        "ms2_pairing_rt_tol": ms2_pairing_rt_tol,
        "ms2_pairing_rt_filter_mode": ms2_pairing_rt_filter_mode,
    }

    try:
        csv_files = _run_mzmine_batch(
            binary, batch_file, version, "ADAP", output_abs, suffix,
            mzmine_memory=mzmine_memory, mzmine_temp=mzmine_temp,
            mzmine_user=mzmine_user, threads=threads,
            run_parameters=run_parameters,
        )
        print(f"  特征表已保存: {len(csv_files)} 个文件")
        for csv_file in csv_files:
            print(f"    {os.path.basename(csv_file)} ({os.path.getsize(csv_file):,} bytes)")
        if export_ms2:
            # ADAP 工具是显式的 paired-only MS2 导出路径（docstring 已声明只输出有配对
            # MS2 的行），没有完整 MS1 表，因此只校验配对 CSV/MGF 视图。
            _validate_ms2_exports(csv_files, require_full_ms1=False)

        # 保留 MZmine 原生输出；下游通过共享表格契约生成内存规范视图。

        print(f"[MZmine-ADAP] 峰检测{'与解卷积' if not skip_resolver else ''}完成")
    except _MZmineAuthError as e:
        print(f"  [警告] MZmine ADAP 处理被 MZmine.io 认证拦截（仅 4.x）：{e}")
        if skip_resolver:
            print("    已成功: 数据导入, MS1/MS2 质量检测, ADAP 色谱构建")
            print("    失败步骤: CSV 导出（需认证）")
        else:
            print("    已成功: 数据导入, MS1/MS2 质量检测, ADAP 色谱构建")
            print("    失败步骤: Feature Resolver 解卷积（需认证）")
        if export_ms2:
            print("    另注: MS/MS 谱图导出（mgf/msp）在 4.x 同样可能被认证拦截")
        print("  解决方案:")
        print("    1. 推荐使用无认证 MZmine 3.9.0（mzmine_version='3'），可完整启用解卷积")
        print("    2. 或提供 .mzuser 登录文件（mzmine_user 参数）")
        print("  [MZmine-ADAP] 峰检测已完成（导出因认证限制失败）")
        raise RuntimeError(f"MZmine ADAP authentication blocked: {e}") from e


def _build_joint_aligner_batch_xml(
    mzml_files: list,
    output_dir: str,
    ms1_noise_level: float,
    ms2_noise_level: float,
    min_height: float,
    mz_tolerance: float,
    min_peak_width: float,
    max_peak_width: float,
    align_mz_tol: float,
    align_rt_tol: float,
    weight_mz: float,
    weight_rt: float,
    require_same_charge: bool,
    require_same_id: bool,
    compare_isotope_pattern: bool,
    compare_spectra_similarity: bool,
    suffix: str,
    mzmine_version: str = "4",
    smoothing_time: float = 0.0,
    smoothing_mz: float = 0.0,
    false_positive_ratio: float = 0.5,
    ignore_times: str | None = None,
    align_mz_ppm_tol: float = 9999999.0,
) -> str:
    """
    构建 MZmine JointAligner 特征对齐批处理 XML（适配 MZmine 3.9.0 / 4.x）。
    流程: 导入 → 质量检测 → GridMass 峰检测 → Join Aligner 跨样本对齐 → 导出 CSV

    版本差异（2026-08-18 双版本 jar 字节码校准）:
        - 质量检测: 两版本均按 MS level 拆分 MS1/MS2 两步
        - m/z 容差参数名两版本统一 "m/z tolerance (sample-to-sample)"
        - "Retention time tolerance" 两版本均有（3.9.0 缺写会导致 RTToleranceParameter
          校验失败/拆箱 NPE——G1 修复，旧注释"3.9.0 评分制无 RT 容差"错误）
        - Compare isotope pattern / spectra similarity 为 OptionalModuleParameter，
          XML 必须用 selected 属性（旧实现写纯文本布尔值，开启被 loader 静默忽略——
          G4 修复）；嵌套子参数缺省时取模块默认
        - align_mz_ppm_tol: m/z 容差 ppm 分量。2026-08-18 实测校正语义：ppm=9999999
          （既有工程默认）≠"ppm 关闭、仅绝对容差生效"——该量级下 m/z 维度实际放开
          （实测 ppm5 时行数 6306→8894；abs 0.01→0.005 在 ppm=9999999 下无影响）。
    """

    file_elements = "\n".join(
        f'        <file>{escape(os.path.abspath(f))}</file>' for f in mzml_files
    )
    peak_width_range_xml = _double_range_xml(
        "Min-max width time (min)", min_peak_width, max_peak_width)

    n_massdet = 2
    step_gridmass = 2 + n_massdet
    step_join = step_gridmass + 1
    step_export = step_join + 1
    mass_detection_xml = _mass_detection_steps(
        mzmine_version, "Centroid", ms1_noise_level, ms2_noise_level, step_start=2)

    mz_tol_param = "m/z tolerance (sample-to-sample)"
    rt_tol_join = (
        f'\n        <parameter name="Retention time tolerance" '
        f'unit="MINUTES">{align_rt_tol}</parameter>')
    ignore_times_element = ""
    if ignore_times:
        ignore_times_element = (
            f'\n        <parameter name="False+: Ignore times">{ignore_times}</parameter>'
        )

    # OptionalModuleParameter 序列化: selected 属性 + 嵌套子参数（缺省=模块默认值）
    compare_isotope_xml = (
        f'\n        <parameter name="Compare isotope pattern" selected="{str(compare_isotope_pattern).lower()}">'
        '\n            <parameter name="Isotope m/z tolerance">'
        '\n                <absolutetolerance>0.001</absolutetolerance>'
        '\n                <ppmtolerance>10.0</ppmtolerance>'
        '\n            </parameter>'
        '\n        </parameter>')
    compare_spectra_xml = (
        f'\n        <parameter name="Compare spectra similarity" selected="{str(compare_spectra_similarity).lower()}">'
        '\n            <parameter name="Spectral m/z tolerance">'
        '\n                <absolutetolerance>0.001</absolutetolerance>'
        '\n                <ppmtolerance>10.0</ppmtolerance>'
        '\n            </parameter>'
        '\n            <parameter name="MS level">2</parameter>'
        '\n        </parameter>')

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<batch>
    <!-- ===== Step 1: 导入原始数据 ===== -->
    <batchstep method="io.github.mzmine.modules.io.import_rawdata_all.AllSpectralDataImportModule"
               parameter_version="1">
        <parameter name="File names">
{file_elements}
        </parameter>
        <parameter name="Spectral library files"/>
    </batchstep>
{mass_detection_xml}

    <!-- ===== Step {step_gridmass}: GridMass 峰检测（4.x 需要 MZmine.io 认证；3.9.0 无认证）===== -->
    <batchstep method="io.github.mzmine.modules.dataprocessing.featdet_gridmass.GridMassModule"
               parameter_version="1">
        <parameter name="Raw data files" type="BATCH_LAST_FILES"/>
        <!-- 官方校验 "Grid Mass module is only suitable for MS level 1 data"，
             显式锁定 MS1（legacy ms_level 数字格式） -->
        <parameter name="Scan filters">
            <ms_level>1</ms_level>
        </parameter>
        <parameter name="Minimum height">{min_height}</parameter>
        <parameter name="M/Z Tolerance">{mz_tolerance}</parameter>
        {peak_width_range_xml}
        <parameter name="Smoothing time (min)">{smoothing_time}</parameter>
        <parameter name="Smoothing m/z">{smoothing_mz}</parameter>
        <parameter name="False+: Intensity similarity ratio">{false_positive_ratio}</parameter>{ignore_times_element}
        <parameter name="Suffix">{suffix}_detected</parameter>
    </batchstep>

    <!-- ===== Step {step_join}: Join Aligner 跨样本对齐（MZmine 4.x: align_join）===== -->
    <!-- 参数名来源: JoinAlignerParameters 字节码逆向 -->
    <batchstep method="io.github.mzmine.modules.dataprocessing.align_join.JoinAlignerModule"
               parameter_version="1">
        <parameter name="Feature lists" type="BATCH_LAST_FEATURELISTS"/>
        <parameter name="{mz_tol_param}">
            <absolutetolerance>{align_mz_tol}</absolutetolerance>
            <ppmtolerance>{align_mz_ppm_tol}</ppmtolerance>
        </parameter>{rt_tol_join}
        <parameter name="Weight for m/z">{weight_mz}</parameter>
        <parameter name="Weight for RT">{weight_rt}</parameter>
        <parameter name="Require same charge state">{str(require_same_charge).lower()}</parameter>
        <parameter name="Require same ID">{str(require_same_id).lower()}</parameter>
        {compare_isotope_xml}{compare_spectra_xml}
        <parameter name="Feature list name">{suffix}</parameter>
    </batchstep>

    <!-- ===== Step {step_export}: 导出对齐后特征表（MZmine 4.x: CSVExportModularModule, 4.x 需认证）===== -->
    <batchstep method="io.github.mzmine.modules.io.export_features_csv.CSVExportModularModule"
               parameter_version="1">
        <parameter name="Feature lists" type="NAME_PATTERN">
            <name_pattern>*{suffix}</name_pattern>
        </parameter>
        <parameter name="Filename">
            <current_file>{output_dir}/feature_table_{suffix}_{{}}.csv</current_file>
        </parameter>
        <parameter name="Field separator">,</parameter>
    </batchstep>
</batch>
"""
    return xml


def align_features_mzmine_joint_aligner_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    # 峰检测参数（对齐前需要先检测峰）
    ms1_noise_level: float = 1000.0,
    ms2_noise_level: float = 100.0,
    min_height: float = 1000.0,
    mz_tolerance: float = GRIDMASS_MZ_TOLERANCE,
    min_peak_width: float = 0.05,
    max_peak_width: float = 2.0,
    # Join Aligner 参数
    align_mz_tol: float = 0.01,
    align_rt_tol: float = 0.5,
    align_mz_ppm_tol: float = 9999999.0,
    weight_mz: float = 5.0,
    weight_rt: float = 1.0,
    require_same_charge: bool = False,
    require_same_id: bool = False,
    compare_isotope_pattern: bool = False,
    compare_spectra_similarity: bool = False,
    # GridMass 峰检测参数（对齐前需要先检测峰）
    smoothing_time: float = 0.0,
    smoothing_mz: float = 0.0,
    false_positive_ratio: float = 0.5,
    ignore_times: str | None = None,
    # 通用参数
    suffix: str = "joint_aligned",
    mzmine_path: str = "mzmine",
    mzmine_memory: str = "none",
    mzmine_temp: str | None = None,
    mzmine_user: str | None = None,
    threads: int | None = None,
    mzmine_version: str = "auto",
) -> None:
    """
    使用 MZmine 3/4 的 Join Aligner 对 LC-MS 特征进行跨样本对齐。

    Join Aligner 是 MZmine 中最常用的特征对齐方法，基于二维匹配评分算法
    将不同样本中检测到的同一代谢物的特征归入同一个对齐组：

    相似度评分公式:
        score = (1 - Δmz/mzTol) × weight_mz + (1 - Δrt/rtTol) × weight_rt

    每个特征列表行定义一个二维 (m/z × RT) 对齐窗口，窗口内的候选特征
    按评分最高者进行匹配。

    此工具包含完整的预处理-对齐流程：
    1. 导入 mzML 数据
    2. MS1 + MS2 质量检测
    3. GridMass 峰检测（各样本独立）
    4. Join Aligner 跨样本对齐
    5. 导出对齐后的特征表

    适用场景：
    - 多样本 LC-MS 非靶向代谢组学中，校正不同样本间的保留时间漂移
    - 将多个样本中代表同一化合物的特征归入同一行

    Parameters
    ----------
    input_dir : str
        包含 .mzML 文件的输入目录。
    output_dir : str
        输出目录，保存对齐后的特征表。
    file_pattern : str, default="*.mzML"
        mzML 文件匹配模式。
    ms1_noise_level : float, default=1000.0
        MS1 质量检测噪声水平。
    ms2_noise_level : float, default=100.0
        MS2 质量检测噪声水平。
    min_height : float, default=1000.0
        GridMass 峰检测最小强度。
    mz_tolerance : float, default=0.1
        GridMass 峰检测 m/z 容差（绝对 m/z，非 ppm）。官方默认 0.1。
    min_peak_width : float, default=0.05
        最小峰宽（分钟）。
    max_peak_width : float, default=2.0
        最大峰宽（分钟）。
    align_mz_tol : float, default=0.01
        对齐时 m/z 容差（Da），对齐窗口的 m/z 半宽。
    align_rt_tol : float, default=0.5
        对齐时保留时间容差（分钟），对齐窗口的 RT 半宽。必须 > 0。
    align_mz_ppm_tol : float, default=9999999.0
        对齐时 m/z 容差的 ppm 分量（官方 loader 缺省 0.001 Da + 5 ppm）。
        2026-08-18 实测校正：9999999.0 为既有工程默认，该量级下 m/z 维度实际放开
        （实测 ppm5 行数 6306→8894；abs 0.01→0.005 在 ppm=9999999 下无影响，说明
        匹配窗口由 ppm 主导）；按仪器精度可调（如 5.0）。
    weight_mz : float, default=5.0
        m/z 匹配在评分中的权重。通常 m/z 权重高于 RT 权重。
        （官方无模块级默认；4.x Batch Wizard 预设为 100/0。5/1 为工程默认，
        使 RT 以 0.5 min 窗口参与评分且 m/z 主导。）
    weight_rt : float, default=1.0
        RT 匹配在评分中的权重。weight_mz 与 weight_rt 不能同时为 0。
    require_same_charge : bool, default=False
        是否仅允许相同电荷状态的特征对齐。
    require_same_id : bool, default=False
        是否仅允许具有相同化合物标识的特征对齐。
    compare_isotope_pattern : bool, default=False
        是否在同位素模式维度上比较相似度（OptionalModuleParameter 序列化已修复，
        开启时真实生效）。
    compare_spectra_similarity : bool, default=False
        是否在 MS1/MS2 谱图维度上比较相似度。
    smoothing_time : float, default=0.0
        GridMass 保留时间维度平滑窗口（分钟），0 关闭平滑（官方默认 0.05）。
    smoothing_mz : float, default=0.0
        GridMass m/z 维度平滑窗口（官方默认 0.05）。
    false_positive_ratio : float, default=0.5
        GridMass 假阳性强度相似度比率（官方默认 0.5）。
    ignore_times : str, optional
        GridMass "False+: Ignore times"，格式 "timeA-timeB, timeC-timeD"。
    suffix : str, default="joint_aligned"
        输出峰列表的名称后缀。
    mzmine_path : str, default="mzmine"
        MZmine 可执行文件路径。
    mzmine_memory : str, default="none"
        MZmine 内存策略。
    mzmine_temp : str, optional
        MZmine 临时目录。
    threads : int, optional
        并行线程数。4.x 多文件且未显式传参时强制为 1（mzML 解析并发 bug，见
        _effective_threads）。
    mzmine_version : str, default="auto"
        MZmine 版本族: "3" 或 "4"；4.x 是否需要 .mzuser 取决于发行版与运行环境。
        "auto" 时按路径标记或 --version 探测自动识别，失败回退 "4"。

    Outputs
    -------
    - feature_table_{suffix}.csv: 对齐后的特征表，同一代谢物在不同样本中的特征被归入同一行
    """

    print("\n[MZmine-JointAligner] 开始跨样本特征对齐...")
    print(f"  输入目录: {input_dir}")
    print(f"  对齐窗口: m/z={align_mz_tol} Da, RT={align_rt_tol} min")
    print(f"  评分权重: m/z={weight_mz}, RT={weight_rt}")

    # 镜像 JoinAlignerTask 的官方校验（字节码 "Cannot align with both rt and mz weight 0"）
    if align_rt_tol <= 0:
        raise ValueError(f"align_rt_tol 必须 > 0，收到 {align_rt_tol}")
    if weight_mz == 0 and weight_rt == 0:
        raise ValueError("weight_mz 与 weight_rt 不能同时为 0（官方 JoinAlignerTask 校验）")

    os.makedirs(output_dir, exist_ok=True)
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)

    mzml_files = glob_ci(input_abs, file_pattern)
    if not mzml_files:
        raise FileNotFoundError(f"在 {input_abs} 中未找到匹配 {file_pattern} 的 .mzML 文件")
    if len(mzml_files) < 2:
        print("  提示: 单文件输入，Join Aligner 单列表直通，输出为单样本特征表"
              "（跨样本对齐需 ≥2 文件）")

    binary = _resolve_mzmine_binary(mzmine_path)
    version = _detect_mzmine_version(binary, mzmine_version)
    threads = _effective_threads(version, len(mzml_files), threads)
    print(f"  找到 {len(mzml_files)} 个输入文件")
    print(f"  MZmine 版本族: {version}"
          f"（{'3.9.0 无认证' if version == '3' else '4.7.30 认证门控'}）")

    batch_xml = _build_joint_aligner_batch_xml(
        mzml_files=mzml_files,
        output_dir=output_abs,
        ms1_noise_level=ms1_noise_level,
        ms2_noise_level=ms2_noise_level,
        min_height=min_height,
        mz_tolerance=mz_tolerance,
        min_peak_width=min_peak_width,
        max_peak_width=max_peak_width,
        align_mz_tol=align_mz_tol,
        align_rt_tol=align_rt_tol,
        weight_mz=weight_mz,
        weight_rt=weight_rt,
        require_same_charge=require_same_charge,
        require_same_id=require_same_id,
        compare_isotope_pattern=compare_isotope_pattern,
        compare_spectra_similarity=compare_spectra_similarity,
        suffix=suffix,
        mzmine_version=version,
        smoothing_time=smoothing_time,
        smoothing_mz=smoothing_mz,
        false_positive_ratio=false_positive_ratio,
        ignore_times=ignore_times,
        align_mz_ppm_tol=align_mz_ppm_tol,
    )

    batch_file = _write_batch_xml(output_abs, "JointAligner", batch_xml)

    try:
        csv_files = _run_mzmine_batch(
            binary, batch_file, version, "JointAligner", output_abs, suffix,
            mzmine_memory=mzmine_memory, mzmine_temp=mzmine_temp,
            mzmine_user=mzmine_user, threads=threads,
        )
        print(f"  对齐后特征表已保存: {len(csv_files)} 个文件")
        for csv_file in csv_files:
            print(f"    {os.path.basename(csv_file)} ({os.path.getsize(csv_file):,} bytes)")
        print("[MZmine-JointAligner] 特征对齐完成")
    except _MZmineAuthError as e:
        print(f"  [警告] MZmine JointAligner 特征对齐被 MZmine.io 认证拦截（仅 4.x）：{e}")
        print("    已成功: 数据导入, MS1/MS2 质量检测")
        print("    失败步骤: GridMass 峰检测（需认证）")
        print("  解决方案:")
        print("    1. 推荐使用无认证 MZmine 3.9.0（mzmine_version='3'）")
        print("    2. 或提供 .mzuser 登录文件（mzmine_user 参数）")
        print("  [MZmine-JointAligner] 特征对齐因认证限制中止")
        raise RuntimeError(f"MZmine JointAligner authentication blocked: {e}") from e


def collect_output_metrics(output_dir):
    """从本次实际产物提取指标，缺少可选记录时不推断。"""
    metrics = {}
    import json
    from pathlib import Path

    source_audit = Path(output_dir) / "MZ_source_signal_audit.json"
    if source_audit.is_file():
        observation = json.loads(source_audit.read_text())
        if not isinstance(observation, dict) or not observation.get("status"):
            raise ValueError(f"Invalid source signal audit: {source_audit}")
        metrics["source_signal_observation"] = {
            "status": "observed" if observation.get("status") == "available" else "unavailable",
            "value": observation, "source": str(source_audit),
            "method": "bounded actual MS1 source survey independent of retained MZmine features",
            "unit": "seconds for local FWHM; minutes for requested resolver duration",
            "scope": "sampled source files/scan seeds and explicit metadata roles",
            "reason": observation.get("reason", ""),
        }
    return metrics
