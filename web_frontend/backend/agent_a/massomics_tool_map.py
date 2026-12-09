"""MassOmics 规划工具名 → Web MCP 工具名映射（供 Agent B 本地执行）。

映射规则（工具身份不得被静默改写）：
- 只有语义等价（同一工具 / 同一实现的不同写法）的别名才允许映射；
- 不同平台（如 MS-DIAL、SIMCA、MetaboAnalyst、ropls/OPLS）不互相代替，
  即使"功能相近"也不允许改写，必须显式报错并给出可选工具；
- 不做子串猜测：未登记的名称不会因为包含某个已登记名称就被替换。
"""
from __future__ import annotations

import re
from typing import Any

# MassOmics tools/ 目录名或 Planner 常用别名 → web_frontend ALLOWED 工具
# 仅保留经核对为同一实现（同一脚本/同一 R 后端）的等价写法。
MASSOMICS_TO_WEB: dict[str, str] = {
    "xcms": "data_preprocessing_xcms",
    "xcms_cli": "data_preprocessing_xcms",
    "mzmine": "data_preprocessing_mzmine",
    "openms": "data_preprocessing_openms",
    "mixomics": "statistical_analysis_mixomics",
    "knn": "feature_filtering_and_missing_value_imputation_knn",
    "gnps": "molecular_networking_gnps",
    "fbmn": "molecular_networking_fbmn",
    "ms2lda": "molecular_networking_ms2lda",
    "kegg": "kegg_compound_enrichment",
    "deepmass": "deepmass_annotation",
    "thermorawfileparser": "convert_raw_to_mzml_ThermoRawFileParser",
    "msconvert": "convert_raw_to_mzml_msconvert",
    "openms_fileconverter": "convert_raw_to_mzml_OpenMS_FileConverter",
    "openms_featurefindermetabo": "feature_detection_openms",
    "openms_peakpickerhires": "peak_picking_openms",
    "camera": "redundant_feature_filtering_camera",
}

# 语义不等价的请求工具 → 可供用户手动选择的已实现工具。
# 键为归一化名称；这些提示不代表工具语义等价，也不会用于自动替换。
NON_EQUIVALENT_TOOLS: dict[str, tuple[str, ...]] = {
    # 独立的峰检测/注释平台，不是 MZmine。
    "msdial": ("data_preprocessing_mzmine", "data_preprocessing_xcms",
               "data_preprocessing_openms"),
    # ropls 是 mixOmics 之外的独立 R 后端（OPLS-DA/PLS-DA），不能当作 mixOmics。
    "ropls": ("statistical_analysis_mixomics",),
    "opls": ("statistical_analysis_mixomics",),
    "oplsda": ("statistical_analysis_mixomics",),
    # SIMCA 兼容入口走 ropls 后端，与 mixOmics 不是同一实现。
    "simca": ("statistical_analysis_mixomics",),
    # MetaboAnalyst 有独立注册的统计算法，不是 mixOmics。
    "metaboanalyst": ("statistical_analysis_mixomics",),
}

# 仅用于描述推断提示的登记名（不做子串替换为目标工具）。
_DESCRIPTION_HINTS: dict[str, str] = dict(MASSOMICS_TO_WEB)
_DESCRIPTION_WORKFLOW_TOOLS = {
    "data_preprocessing_xcms",
    "data_preprocessing_openms",
    "data_preprocessing_mzmine",
}

_NORM = {re.sub(r"[^a-z0-9]+", "", k): v for k, v in MASSOMICS_TO_WEB.items()}


class NonEquivalentToolError(ValueError):
    """请求的工具与可执行工具语义不等价；禁止静默替换。"""

    def __init__(self, requested: str, alternatives: tuple[str, ...] = ()) -> None:
        self.requested = requested
        self.alternatives = tuple(alternatives)
        alt = (
            " If you choose a different supported workflow, request it explicitly: "
            + " / ".join(self.alternatives) + "."
            if self.alternatives
            else " No alternative is selected automatically; request a supported tool explicitly."
        )
        super().__init__(
            f"Requested tool {requested!r} has no semantically equivalent registered "
            f"implementation and is not substituted automatically.{alt}"
        )


class UnsupportedToolError(ValueError):
    """An explicitly requested tool has no available implementation."""

    def __init__(self, requested: str) -> None:
        self.requested = requested
        super().__init__(
            f"Requested tool {requested!r} is not registered for execution; "
            "the step was refused instead of being dropped or replaced."
        )


def _normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def _contains_name(text: str, name: str) -> bool:
    """Match an exact name across punctuation/spacing, never inside a word."""
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    target = _normalize(name)
    if not target:
        return bool(name and name.lower() in (text or "").lower())
    for start in range(len(tokens)):
        for end in range(start + 1, len(tokens) + 1):
            candidate = "".join(tokens[start:end])
            if candidate == target or re.sub(r"\d+$", "", candidate) == target:
                return True
    return False


def _non_equivalent_match(name: str) -> str | None:
    for key in NON_EQUIVALENT_TOOLS:
        if _contains_name(name, key):
            return key
    return None


def is_non_equivalent(name: str) -> bool:
    """该请求名是否是已知的不等价平台（不得替换）。"""
    return _non_equivalent_match(name) is not None


def non_equivalent_alternatives(name: str) -> tuple[str, ...]:
    key = _non_equivalent_match(name)
    return NON_EQUIVALENT_TOOLS.get(key, ()) if key else ()


def resolve_web_mcp_tool(name: str, registered: set[str]) -> str | None:
    """把 MassOmics 步骤里的工具名映射到 Web 已注册 MCP 名。

    - 原名已注册 → 原样返回；
    - 别名在 ``MASSOMICS_TO_WEB`` 且目标已注册 → 返回目标（同一实现的等价写法）；
    - 已知不等价平台 → 抛 ``NonEquivalentToolError``；
    - 其他未知名称 → 返回 ``None``（不猜测）。
    """
    raw = (name or "").strip()
    if not raw:
        return None
    if raw in registered:
        return raw
    non_equivalent = _non_equivalent_match(raw)
    if non_equivalent:
        raise NonEquivalentToolError(name, NON_EQUIVALENT_TOOLS[non_equivalent])
    key = _normalize(raw)
    for lookup in (key, re.sub(r"\d+$", "", key)):
        if lookup and lookup in _NORM:
            mapped = _NORM[lookup]
            if mapped in registered:
                return mapped
    return None


def _abs_path(base: str, fragment: str) -> str:
    frag = (fragment or "").strip().strip("`")
    if not frag or frag in {"-", "—"}:
        return base
    if frag.startswith("/"):
        return frag
    return f"{base.rstrip('/')}/{frag.lstrip('/')}"


def _vip_from_text(text: str) -> str | None:
    t = text or ""
    m = re.search(r"vip_threshold\s*[=:]\s*([0-9.]+)", t, re.I)
    if m:
        return m.group(1)
    m = re.search(r"VIP\s*>\s*([0-9.]+)", t, re.I)
    if m:
        return m.group(1)
    return None


def _step_tool_values(step: dict[str, Any]) -> list[str]:
    tools = step.get("tools") or []
    if isinstance(tools, str):
        tools = [t.strip() for t in tools.split(",") if t.strip()]
    return [str(t) for t in tools]


def step_to_executable_task(
    step: dict[str, Any],
    *,
    paths: dict[str, str],
    registered: set[str],
) -> str | None:
    """MassOmics PlanStep → Web B 可执行的 ``Use <tool> to ...`` 字符串。

    步骤显式声明的名义工具若不可用且无可证等价的已登记工具，会拒绝生成任务；
    不会改判为描述中猜出的其他工具。
    只有步骤本身没有任何名义工具时，才按描述提示已登记工具。
    """
    nominal = _step_tool_values(step)
    web_tool = None
    if nominal:
        resolved = [resolve_web_mcp_tool(tool, registered) for tool in nominal]
        unresolved = [tool for tool, mapped in zip(nominal, resolved) if not mapped]
        if unresolved:
            raise UnsupportedToolError(unresolved[0])
        unique_tools = set(resolved)
        if len(unique_tools) > 1:
            raise UnsupportedToolError(", ".join(nominal))
        web_tool = resolved[0]
    if not web_tool:
        desc_low = str(step.get("description") or "").lower()
        # 描述里出现的已知不等价平台同样不得被替换。
        for name, alts in NON_EQUIVALENT_TOOLS.items():
            if _contains_name(desc_low, name):
                raise NonEquivalentToolError(name, alts)
        for hint, mapped in sorted(
            _DESCRIPTION_HINTS.items(), key=lambda item: len(_normalize(item[0])), reverse=True
        ):
            if mapped in _DESCRIPTION_WORKFLOW_TOOLS and not any(
                _contains_name(desc_low, cue)
                for cue in ("preprocessing", "pipeline", "全流程", "预处理")
            ):
                continue
            if (
                _contains_name(desc_low, hint)
                and mapped in registered
            ):
                web_tool = mapped
                break
    if not web_tool:
        return None

    desc = str(step.get("description") or step.get("task") or "run analysis step").strip()
    upload = paths.get("upload") or paths.get("inputspace") or "."
    output = paths.get("outputspace") or "."
    inp = _abs_path(upload, str(step.get("input_filename") or ""))
    out = _abs_path(output, str(step.get("output_filename") or ""))

    if web_tool in {
        "convert_raw_to_mzml_msconvert",
        "convert_raw_to_mzml_ThermoRawFileParser",
    }:
        return (
            f"Use {web_tool} to convert .raw files in {inp} to mzML format in {out}"
        )
    if web_tool == "data_preprocessing_xcms":
        return (
            f"Use {web_tool} to process mzML files from {inp} "
            f"to generate feature table in {out}"
        )
    if web_tool == "feature_filtering_and_missing_value_imputation_knn":
        return (
            f"Use {web_tool} to filter low-prevalence features and impute missing values "
            f"in {inp}, output to {out}"
        )
    if web_tool == "statistical_analysis_mixomics":
        meta = _abs_path(upload, "metadata.csv")
        vip = _vip_from_text(desc)
        vip_part = f", vip_threshold={vip}" if vip else ""
        return (
            f"Use {web_tool} to perform PCA and differential analysis using metadata.csv "
            f"from {meta}, input_dir={inp}, output_dir={out}, group_column=Group{vip_part}"
        )
    return f"Use {web_tool} to {desc} input={inp} output={out}"


def plan_document_to_tasks(
    plan: dict[str, Any],
    *,
    paths: dict[str, str],
    registered: set[str],
) -> list[str]:
    tasks: list[str] = []
    for step in plan.get("steps") or []:
        if not isinstance(step, dict):
            continue
        task = step_to_executable_task(step, paths=paths, registered=registered)
        if task and task not in tasks:
            tasks.append(task)
    return tasks


__all__ = [
    "MASSOMICS_TO_WEB",
    "NON_EQUIVALENT_TOOLS",
    "NonEquivalentToolError",
    "UnsupportedToolError",
    "is_non_equivalent",
    "non_equivalent_alternatives",
    "resolve_web_mcp_tool",
    "step_to_executable_task",
    "plan_document_to_tasks",
]
