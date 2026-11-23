"""把 Agent A（cyh PlanDocument）的步骤工具名对齐到 origin/B 的 tool_catalog。

A 的 schema 没有强制 ``stage``，工具名也常是 ``xcms`` / ``mixomics``；
B 的 ``adapt_massomics_plan`` 要求 catalog 内的 stage + keyword。
此模块只改交接 JSON，不把 A/B 合成一个 Agent。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_FOLD = re.compile(r"[^a-z0-9]+")

# 规划侧常用别名 → B catalog canonical keyword
EXTRA_ALIASES: dict[str, str] = {
    "xcms": "XCMS-Centwave",
    "xcmscentwave": "XCMS-Centwave",
    "xcmscli": "XCMS-Centwave",
    "mixomics": "mixOmics",
    "ropls": "mixOmics",
    "opls": "mixOmics",
    "knn": "kNN",
    "imputation": "kNN",
    "featurefilter": "kNN",
    "kegg": "KEGG",
    "gnps": "GNPS",
    "fbmn": "FBMN",
    "ms2lda": "MS2LDA",
    "deepmass": "DeepMASS",
    "msconvert": "msconvert",
    "proteowizard": "ProteoWizard",
    "thermorawfileparser": "ThermoRawFileParser",
    "camera": "CAMERA",
    "sirius": "SIRIUS",
    "molnetenhancer": "MolNetEnhancer",
}

_IMPUTE_KEYWORDS = frozenset({"kNN", "MissForest", "Bayesian PCA"})
_STATS_KEYWORDS = frozenset(
    {"mixOmics", "metaX", "scikit-learn", "SIMCA", "DeepLearning-based"}
)


def fold_name(name: str) -> str:
    return _FOLD.sub("", (name or "").lower())


def load_tool_catalog(path: str | Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("tools"), list):
        raise ValueError(f"无效的 tool_catalog: {path}")
    return data


def supported_catalog_mcp_names(catalog: dict[str, Any] | None = None) -> set[str]:
    """目录里标记为 supported、并且写了 MCP 名的工具。"""
    if catalog is None:
        path = Path(__file__).resolve().parents[3] / "src" / "tool_catalog.json"
        catalog = load_tool_catalog(path)
    names: set[str] = set()
    for entry in _index_catalog(catalog):
        if entry.get("support_status") != "supported":
            continue
        for name in entry.get("mcp_tools") or []:
            text = str(name).strip()
            if text:
                names.add(text)
    return names


def _registered_mcp_names() -> set[str]:
    """读取当前进程里实际注册的 MCP 工具名。读不到时返回空集。"""
    try:
        from src.tool_registry import get_tool_registry

        return set(get_tool_registry())
    except Exception:
        return set()


def _index_catalog(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    tools = catalog.get("tools") or []
    return [t for t in tools if isinstance(t, dict)]


def resolve_catalog_entry(
    name: str,
    catalog: dict[str, Any],
    *,
    stage_hint: str = "",
) -> dict[str, Any] | None:
    """按 keyword / alias / MCP 工具名 / 额外别名解析 catalog 条目。"""
    raw = (name or "").strip()
    if not raw:
        return None
    entries = _index_catalog(catalog)
    stage_hint = (stage_hint or "").strip()

    def _in_stage(entry: dict[str, Any]) -> bool:
        return not stage_hint or str(entry.get("stage") or "") == stage_hint

    folded = fold_name(raw)
    extra_kw = EXTRA_ALIASES.get(folded)
    if extra_kw is None:
        if "thermoraw" in folded:
            extra_kw = "ThermoRawFileParser"
        elif "proteowizard" in folded or "fileconverter" in folded:
            extra_kw = "ProteoWizard"
        elif folded == "msconvert" or folded.endswith("msconvert"):
            extra_kw = "msconvert"

    exact: list[dict[str, Any]] = []
    alias_hits: list[dict[str, Any]] = []
    mcp_hits: list[dict[str, Any]] = []
    extra_hits: list[dict[str, Any]] = []
    for entry in entries:
        if not _in_stage(entry):
            continue
        keyword = str(entry.get("keyword") or "")
        aliases = [str(a) for a in (entry.get("aliases") or []) if str(a).strip()]
        mcp_tools = [str(t) for t in (entry.get("mcp_tools") or []) if str(t).strip()]
        if keyword == raw or fold_name(keyword) == folded:
            exact.append(entry)
            continue
        if raw in aliases or fold_name(raw) in {fold_name(a) for a in aliases}:
            alias_hits.append(entry)
            continue
        if raw in mcp_tools or folded in {fold_name(t) for t in mcp_tools}:
            mcp_hits.append(entry)
            continue
        if extra_kw and (keyword == extra_kw or fold_name(keyword) == fold_name(extra_kw)):
            extra_hits.append(entry)

    for group in (exact, alias_hits, extra_hits, mcp_hits):
        supported = [e for e in group if e.get("support_status") == "supported"]
        chosen = supported or group
        if len(chosen) == 1:
            return chosen[0]
        if len(chosen) > 1:
            return chosen[0]
    return None


def normalize_plan_for_b(
    document: dict[str, Any],
    catalog: dict[str, Any],
    mcp_registry: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """返回可交给 ``adapt_massomics_plan`` 的 PlanDocument，以及警告。"""
    if not isinstance(document, dict):
        raise ValueError("计划必须是对象")
    warnings: list[str] = []
    registered = set(mcp_registry) if mcp_registry is not None else _registered_mcp_names()
    steps_in = document.get("steps") or []
    if not isinstance(steps_in, list) or not steps_in:
        raise ValueError("MassOmics 计划为空：没有可执行步骤")

    out_steps: list[dict[str, Any]] = []
    for index, raw in enumerate(steps_in):
        if not isinstance(raw, dict):
            raise ValueError(f"步骤 {index + 1} 必须是对象")
        step_number = int(raw.get("step_number") or index + 1)
        tools_raw = raw.get("tools") or []
        if isinstance(tools_raw, str):
            tools_raw = [part.strip() for part in tools_raw.split(",") if part.strip()]
        if not isinstance(tools_raw, list):
            tools_raw = []

        stage_hint = str(raw.get("stage") or "").strip()
        mapped: list[str] = []
        resolved_stage = stage_hint
        for tool in tools_raw:
            tool_name = str(tool).strip()
            entry = resolve_catalog_entry(tool_name, catalog, stage_hint=stage_hint)
            if entry is None and tool_name in registered:
                raise ValueError(
                    f"步骤 {step_number} 工具 {tool_name!r} 已在 MCP 注册，"
                    "但 tool_catalog 没有对应条目，不能执行。"
                    "请先把该工具写入 src/tool_catalog.json。"
                )
            if entry is None:
                warnings.append(f"步骤 {step_number} 工具 {tool_name!r} 不在 B 的 tool_catalog，已跳过")
                continue
            mapped.append(str(entry["keyword"]))
            if not resolved_stage:
                resolved_stage = str(entry.get("stage") or "")

        if not mapped:
            warnings.append(f"步骤 {step_number} 没有可映射到 B 的工具，整步跳过")
            continue
        if not resolved_stage:
            warnings.append(f"步骤 {step_number} 缺少 stage，且无法从工具名推断")

        mode = str(raw.get("mode") or "sequential").strip() or "sequential"
        out_steps.append(
            {
                **{k: v for k, v in raw.items() if k not in {"tools", "stage", "mode"}},
                "step_number": step_number,
                "description": str(raw.get("description") or raw.get("task") or "").strip(),
                "tools": mapped,
                "stage": resolved_stage,
                "mode": mode,
            }
        )

    normalized = dict(document)
    normalized["steps"] = _ensure_imputation_before_stats(out_steps, catalog, warnings)
    _enable_ms2_export(normalized["steps"], catalog, warnings)
    _chain_step_filenames(normalized["steps"])
    _bind_additional_inputs(normalized["steps"], catalog)
    return normalized, warnings


_MS2_INPUTS = {"mgf_file", "spectra_directory"}
_MS2_STAGES = {"library_matching", "unknown_identification", "network_analysis"}


def _step_needs_ms2(step: dict[str, Any], catalog: dict[str, Any]) -> str:
    for tool in step.get("tools") or []:
        entry = resolve_catalog_entry(str(tool), catalog, stage_hint=str(step.get("stage") or ""))
        if not entry:
            continue
        if str(entry.get("stage") or "") in _MS2_STAGES:
            return str(entry.get("keyword") or tool)
        artifacts = []
        primary = entry.get("primary_input") or {}
        if isinstance(primary, dict) and primary.get("artifact_type"):
            artifacts.append(str(primary["artifact_type"]))
        for extra in entry.get("additional_inputs") or []:
            if isinstance(extra, dict) and extra.get("artifact_type"):
                artifacts.append(str(extra["artifact_type"]))
        if _MS2_INPUTS.intersection(artifacts):
            return str(entry.get("keyword") or tool)
    return ""


def _enable_ms2_export(
    steps: list[dict[str, Any]],
    catalog: dict[str, Any],
    warnings: list[str],
) -> None:
    """下游工具需要 MGF 时，给已有的 XCMS 峰检测打开二级谱导出。"""
    needing = []
    for step in steps:
        name = _step_needs_ms2(step, catalog)
        if name and name not in needing:
            needing.append(name)
    if not needing:
        return
    for step in steps:
        tools = [str(tool) for tool in step.get("tools") or []]
        key = next((tool for tool in tools if tool in {"XCMS-Centwave", "data_preprocessing_xcms"}), "")
        if not key:
            continue
        params = step.setdefault("tool_parameters", {})
        if not isinstance(params, dict):
            params = {}
            step["tool_parameters"] = params
        current = params.get(key)
        if not isinstance(current, dict):
            current = {}
            params[key] = current
        if current.get("extract_ms2") is True:
            return
        current["extract_ms2"] = True
        warnings.append(
            "下游需要二级谱（"
            + "、".join(needing)
            + "），已为峰检测打开 extract_ms2，导出 spectra.mgf。"
        )
        return
    warnings.append(
        "下游需要二级谱（"
        + "、".join(needing)
        + "），计划里没有 XCMS 峰检测步骤，无法自动打开二级谱导出。"
    )


def _step_keywords(step: dict[str, Any]) -> list[str]:
    tools = step.get("tools") or []
    return [str(t) for t in tools]


def _ensure_imputation_before_stats(
    steps: list[dict[str, Any]],
    catalog: dict[str, Any],
    warnings: list[str],
) -> list[dict[str, Any]]:
    """mixOmics 硬编码 feature_table_filtered_imputed.csv；A 常跳过 kNN。"""
    first_stats: int | None = None
    has_impute_before = False
    for index, step in enumerate(steps):
        keys = set(_step_keywords(step))
        if keys & _IMPUTE_KEYWORDS and first_stats is None:
            has_impute_before = True
        if keys & _STATS_KEYWORDS and first_stats is None:
            first_stats = index
            break
    if first_stats is None or has_impute_before:
        return steps
    knn = resolve_catalog_entry("kNN", catalog)
    if knn is None:
        return steps
    insert = {
        "step_number": first_stats + 1,
        "description": "缺失值填补（自动补步：mixOmics 需要 feature_table_filtered_imputed.csv）",
        "tools": [str(knn["keyword"])],
        "stage": str(knn.get("stage") or "missing_value_imputation"),
        "mode": "sequential",
        "input_filename": "",
        "output_filename": "imputed_feature_table",
        "expected_output": "feature_table_filtered_imputed.csv",
    }
    out = list(steps)
    out.insert(first_stats, insert)
    for index, step in enumerate(out, start=1):
        step["step_number"] = index
    warnings.append("已在统计分析前自动插入 kNN 填补，避免把 XCMS/CAMERA 表直接交给 mixOmics")
    return out


def _unique_output_name(name: str, used: set[str]) -> str:
    candidate = name
    suffix = 2
    while candidate in used:
        candidate = f"{name}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def _chain_step_filenames(steps: list[dict[str, Any]]) -> None:
    """后一步的 input_filename 指向前一步逻辑产物名，供 B adapter 跨步衔接。"""
    previous_out = ""
    used: set[str] = set()
    for index, step in enumerate(steps):
        out_name = _primary_output_name(step.get("output_filename"))
        if not out_name:
            out_name = f"step_{step.get('step_number') or index + 1}_output"
        out_name = _unique_output_name(out_name, used)
        step["output_filename"] = out_name
        if index > 0 and previous_out:
            step["input_filename"] = previous_out
        previous_out = out_name


def _filename_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value or "").strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def _primary_output_name(value: Any) -> str:
    names = _filename_list(value)
    return names[0] if names else ""


def _latest_output(history: list[dict[str, str]], stages: set[str]) -> str:
    for item in reversed(history):
        if item.get("stage") in stages and item.get("output"):
            return item["output"]
    return ""


def _bind_additional_inputs(steps: list[dict[str, Any]], catalog: dict[str, Any]) -> None:
    """给目录里声明了第二输入的工具补上上游逻辑产物。

    跨步衔接只保留上一步的主产物。extract_differential_features 还要 MGF，
    FBMN 还要特征表；缺了这两项时 adapter 会在执行前直接拒绝。
    """
    history: list[dict[str, str]] = []
    for step in steps:
        tools = step.get("tools") or []
        keyword = str(tools[0]).strip() if tools else ""
        entry = resolve_catalog_entry(
            keyword, catalog, stage_hint=str(step.get("stage") or ""),
        ) if keyword else None
        names = _filename_list(step.get("input_filename"))
        if entry:
            primary = str((entry.get("primary_input") or {}).get("parameter") or "")
            if primary == "input_mgf":
                source = _latest_output(history, {"feature_detection"})
                if source:
                    names = [source]
            extras: list[str] = []
            for extra in entry.get("additional_inputs") or []:
                if not isinstance(extra, dict):
                    continue
                param = str(extra.get("parameter") or "")
                if param == "input_mgf":
                    source = _latest_output(history, {"feature_detection"})
                elif param in {"input_feature_table", "feature_table"}:
                    source = _latest_output(
                        history, {"missing_value_imputation", "feature_detection"},
                    )
                else:
                    source = history[-1]["output"] if history else ""
                if source and source not in names and source not in extras:
                    extras.append(source)
            combined = names[:1] + extras
            if len(combined) > 1:
                step["input_filename"] = combined
            elif combined:
                step["input_filename"] = combined[0]
        history.append({
            "output": _primary_output_name(step.get("output_filename")),
            "stage": str(step.get("stage") or (entry or {}).get("stage") or ""),
        })


__all__ = [
    "EXTRA_ALIASES",
    "fold_name",
    "load_tool_catalog",
    "normalize_plan_for_b",
    "resolve_catalog_entry",
]
