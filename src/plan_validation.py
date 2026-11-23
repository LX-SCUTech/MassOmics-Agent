"""M3 方案校验模块：FR-2.0~2.4 纯程序化静态校验（不调用 LLM）。

`validate_stage(stage, registry, stage_output_dirs, run_output_dir)` 对每个阶段
做执行前校验，产出规范化阶段指令（`ValidatedStage`）或跳过 / 待 LLM 兜底判定：

  FR-2.0 工具名解析   结构化 tool 字段 → task 文本注册表匹配 → 标记需 LLM 兜底
  FR-2.1 工具存在性   必须已在 M8 注册表；否则跳过该阶段并告警
  FR-2.2 参数合法性   validate_params_against_template 越界回退模板建议值
  FR-2.3 依赖存在性   输入路径缺失 → stage_output_dirs 跨阶段重定位；仍缺 → 跳过
  FR-2.4 目录规范化   output_dir = <run_output_dir>/<category>/<tool_name>/

唯一 LLM 触发点不在本模块：解析不出工具名时置 `needs_llm_fallback`，交由 M11
兜底，兜底结果仍须再过本模块校验（FR-3.3）。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

from src.pipeline_template import validate_params_against_template
from src.output_layout import canonical_output_dir, tool_folder_name
from src.plan_parser import Stage
from src.quality_engine import _relocate
from src.tool_registry import get_tool_registry

# FR-2.3 需要存在性校验的输入路径参数键（对齐 agent._INPUT_PATH_KEYS + metadata_csv）
_INPUT_PATH_KEYS = (
    "input_dir",
    "input_mgf",
    "input_feature_table",
    "input_csv",
    "differential_csv",
    "metadata_csv",
)


@dataclass
class ValidatedStage:
    """M3 校验结果：规范化阶段指令，或跳过 / 待 LLM 兜底判定。"""

    stage: str
    tool_name: str | None = None
    parameters: dict[str, Any] = field(default_factory=dict)
    output_dir: str | None = None
    category: str | None = None
    warnings: list[str] = field(default_factory=list)
    skipped: bool = False
    skip_reason: str | None = None
    needs_llm_fallback: bool = False
    tool_source: str | None = None  # structured_field / task_text / llm_fallback

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "stage": self.stage,
            "skipped": self.skipped,
            "needs_llm_fallback": self.needs_llm_fallback,
            "parameters": self.parameters,
            "warnings": self.warnings,
        }
        for key, val in (
            ("tool_name", self.tool_name),
            ("output_dir", self.output_dir),
            ("category", self.category),
            ("skip_reason", self.skip_reason),
            ("tool_source", self.tool_source),
        ):
            if val:
                out[key] = val
        return out


def resolve_tool_name(stage: Stage, registry: dict[str, Any]) -> tuple[str | None, str | None]:
    """FR-2.0 工具名解析：结构化 `tool` 字段 → task 文本注册表匹配。

    Returns:
        (tool_name, source)：source ∈ {"structured_field", "task_text", None}。
        返回 (None, None) 表示未解析出 → 调用方应标记 needs_llm_fallback。
    """
    if stage.tool:
        return str(stage.tool).strip(), "structured_field"
    task = (stage.task or "").strip()
    if not task:
        return None, None
    names = sorted(registry.keys(), key=len, reverse=True)
    # ① 优先解析 "Use <tool> to ..." 指令主体中的工具名。
    #    注意：LLM 生成的任务文本常内嵌输入/输出绝对路径（如
    #    .../data_conversion/convert_raw_to_mzml_msconvert/），全词匹配会把路径段里的
    #    工具名也算进来，且因更长而胜出，导致工具选择错误。指令主体是任务语义的
    #    权威来源，路径中的工具名只是 I/O 引用，必须排除。
    m = re.search(r"(?i)\buse\s+([a-z][a-z0-9_]*)", task)
    if m:
        token = m.group(1).lower()
        prefix_hits = [t for t in names if t.lower().startswith(token)]
        if prefix_hits:
            return max(prefix_hits, key=len), "task_text"
    # ② 全词匹配注册工具名，取最长；排除路径段/文件扩展名上下文内的命中
    #    （负向前瞻/后顾挡住 `/`、`.`、字母数字、下划线，避免路径引用误匹配）
    hits = [
        t
        for t in names
        if re.search(rf"(?i)(?<![a-z0-9_./]){re.escape(t)}(?![a-z0-9_])", task)
    ]
    if hits:
        return max(hits, key=len), "task_text"
    return None, None


def validate_stage(
    stage: Stage,
    registry: dict[str, Any] | None = None,
    stage_output_dirs: list[dict[str, Any]] | None = None,
    run_output_dir: str = "",
) -> ValidatedStage:
    """FR-2.0~2.4 执行前静态校验单个阶段。不调用 LLM。

    Args:
        stage: M2 统一阶段（plan_parser.Stage）；
        registry: M8 注册表（{tool_name: {...}}）；None 时懒加载真实注册表；
        stage_output_dirs: 已成功阶段输出目录锚定表（跨阶段重定位用）；
        run_output_dir: 本次运行根目录（FR-2.4 输出目录规范化的前缀）。
    """
    reg = registry if registry is not None else get_tool_registry()
    warnings: list[str] = []
    corrected = dict(stage.parameters or {})

    # — FR-2.0 工具名解析 —
    tool_name, source = resolve_tool_name(stage, reg)
    if not tool_name:
        return ValidatedStage(
            stage=stage.stage,
            parameters=corrected,
            warnings=warnings,
            needs_llm_fallback=True,
        )

    # — FR-2.1 工具存在性 —
    if tool_name not in reg:
        return ValidatedStage(
            stage=stage.stage,
            tool_name=tool_name,
            parameters=corrected,
            skipped=True,
            skip_reason=f"工具 '{tool_name}' 未注册（FR-2.1），该阶段跳过",
            warnings=[f"FR-2.1: 工具 '{tool_name}' 不在注册表", *warnings],
        )

    # Reviewed plans own their scientific parameters. Template ranges are
    # recommendations, not the executable MCP contract, and must not rewrite
    # a choice already approved by A. Legacy unreviewed stages retain FR-2.2.
    reviewed = stage.extra.get("tool_selection_version") == 1
    if reviewed:
        from plan.param_domains import check_value_type

        for pname, value in corrected.items():
            schema = (reg[tool_name].get("params") or {}).get(pname)
            error = check_value_type(schema, value, param=pname)
            if error:
                raise ValueError(f"Reviewed tool parameter {tool_name}.{pname}: {error}")

    # — FR-2.2 模板建议（已审阅参数仅提示；旧阶段保留兼容回退） —
    validation = validate_params_against_template(stage.stage, tool_name, corrected)
    for v in validation.get("violations", []):
        pname, suggested = v.get("param"), v.get("suggested")
        if reviewed:
            warnings.append(
                f"FR-2.2: 已审阅参数 {pname}={corrected.get(pname)} 超出模板建议 "
                f"({v.get('constraint')})；保留已审阅值，实际合法性以MCP/后端契约为准"
            )
            continue
        if pname in corrected and suggested is not None:
            old = corrected[pname]
            corrected[pname] = suggested
            warnings.append(f"FR-2.2: 参数 {pname}={old} 越界 → 回退模板建议值 {suggested}")

    # — FR-2.3 依赖文件存在性（缺失按跨阶段锚定重定位，仍缺 → 跳过） —
    for key in _INPUT_PATH_KEYS:
        val = corrected.get(key)
        if not val:
            continue
        val_s = str(val)
        if os.path.exists(val_s):
            continue
        resolved = _relocate(stage_output_dirs or [], key, val_s)
        if resolved:
            corrected[key] = resolved
            warnings.append(f"FR-2.3: 输入路径 '{key}' 重定位: {val_s} → {resolved}")
        else:
            return ValidatedStage(
                stage=stage.stage,
                tool_name=tool_name,
                parameters=corrected,
                skipped=True,
                skip_reason=f"输入 {key}='{val_s}' 不存在且无法重定位（FR-2.3）",
                warnings=[f"FR-2.3: 输入 {key} 缺失且无法定位", *warnings],
            )

    # — FR-2.4 输出目录规范化 —
    info = reg.get(tool_name) or {}
    params_schema = info.get("params") or {}
    category = info.get("category") or "unknown"
    output_dir: str | None = None
    if "output_dir" in params_schema and run_output_dir:
        if category == "unknown":
            warnings.append(f"FR-2.4: 工具 '{tool_name}' 类别未知，output_dir 未规范化")
        else:
            folder = tool_folder_name(
                str(stage.extra.get("massomics_tool") or ""), mcp_tool=tool_name
            )
            canonical = canonical_output_dir(run_output_dir, folder)
            old = corrected.get("output_dir")
            corrected["output_dir"] = canonical
            output_dir = canonical
            if old and old != canonical:
                warnings.append(f"FR-2.4: output_dir 规范化: {old} → {canonical}")

    return ValidatedStage(
        stage=stage.stage,
        tool_name=tool_name,
        parameters=corrected,
        output_dir=output_dir,
        category=category,
        warnings=warnings,
        tool_source=source,
    )
