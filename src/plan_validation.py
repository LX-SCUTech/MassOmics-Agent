"""核对执行工具和已绑定的输入，向 B 反馈可修正的参数问题。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from src.module_handoff import bound_input_paths, executor_owned_parameters
from src.output_layout import canonical_output_dir, tool_folder_name
from src.plan_parser import Stage
from src.tool_catalog import CATALOG_ENTRIES
from src.tool_registry import get_tool_registry


def input_path_issue(paths: dict[str, str], *, prepared: bool = False) -> str | None:
    """准备前允许工具适配层从目录提取文件，准备后核对实际文件。"""
    for key, path in paths.items():
        name = key.removeprefix("parameters.")
        if not os.path.exists(path):
            return f"输入 {key}='{path}' 不存在"
        if name in {"vip_input_dir", "ms2lda_dir"} and not os.path.isdir(path):
            return f"输入 {key}='{path}' 不是有效目录"
        if name == "metadata_csv" or (prepared and (
                name.endswith(("_csv", "_mgf", "_tsv", "_path", "_file")) or name == "input_feature_table")):
            if not os.path.isfile(path):
                return f"输入 {key}='{path}' 不是有效文件"
    return None


@dataclass
class ValidatedStage:
    """已核对的执行步骤，区分输入缺失和可由 B 纠正的科学参数。"""

    stage: str
    tool_name: str | None = None
    parameters: dict[str, Any] = field(default_factory=dict)
    output_dir: str | None = None
    category: str = "unknown"
    warnings: list[str] = field(default_factory=list)
    skipped: bool = False
    skip_reason: str | None = None
    parameter_issues: list[str] = field(default_factory=list)


def require_tool(stage: Stage, registry: dict[str, Any]) -> str:
    if not isinstance(stage.tool, str) or not stage.tool or stage.tool not in registry:
        raise ValueError(f"步骤 {stage.stage} 缺少明确工具或工具未注册: {stage.tool!r}")
    return stage.tool


def validate_stage(
    stage: Stage,
    registry: dict[str, Any] | None = None,
    *,
    run_output_dir: str = "",
) -> ValidatedStage:
    """检查已知信息。未选定的路线和输入由 B 在本步决定。"""
    from plan.param_domains import check_value_type

    reg = registry if registry is not None else get_tool_registry()
    tool_name = require_tool(stage, reg)
    info = reg[tool_name]
    schema = info.get("params") or {}
    params = dict(stage.parameters)
    result = ValidatedStage(stage.stage, tool_name, params, category=info.get("category") or "unknown")
    entry = next((e for e in CATALOG_ENTRIES if tool_name in e["mcp_tools"]), None)
    owned = executor_owned_parameters(entry, info, params) if entry else {"output_dir", "metadata_csv"}

    for key, value in params.items():
        error = check_value_type(schema.get(key), value, param=key)
        if error:
            message = f"工具参数 {tool_name}.{key}: {error}"
            if key in owned:
                raise ValueError(message)
            result.parameter_issues.append(message)

    issue = input_path_issue(bound_input_paths(tool_name, params))
    if issue:
        result.skipped = True
        result.skip_reason = issue
        result.warnings.append(issue)

    if "output_dir" in schema and run_output_dir:
        if result.category == "unknown":
            result.warnings.append(f"工具 '{tool_name}' 类别未知，output_dir 未规范化")
            return result
        folder = tool_folder_name(str(stage.extra.get("massomics_tool") or ""), mcp_tool=tool_name)
        result.output_dir = canonical_output_dir(run_output_dir, folder)
        old = params.get("output_dir")
        if old and old != result.output_dir:
            result.warnings.append(f"output_dir 规范化: {old} → {result.output_dir}")
        params["output_dir"] = result.output_dir
    return result
