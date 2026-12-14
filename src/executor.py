"""M4 确定性执行引擎：按方案阶段顺序确定性执行（方案优先，LLM 兜底）。

`execute_plan(stages, ...) -> RunResult` 是主流程（agent.execution_phase）与
`run_executor.py` 共用的执行核心（FR-3.7），不复制逻辑。每步核心循环：
M3 校验 → 组装参数 → M8 MCP 调用 → M5 QC 判定 → 纯程序化修正重试 → 落盘。

职责覆盖 FR-3.1~3.7：
  FR-3.1/3.2 方案优先：参数取方案 parameters + MCP 签名 / 模板默认值补全
  FR-3.3 LLM 兜底   M3 无法确定工具名时调用注入的 llm_fallback（唯一触发点）
  FR-3.4 comparison 对同组多个工具依次执行，输出互不覆盖
  FR-3.5 跳过规则   skip_condition / 计划标记无需执行
  FR-3.6 输入转换   .raw 输入且无转换阶段时自动补转换阶段
  FR-3.7 共享核心   run_executor 与 agent.execution_phase 共用本模块

失败处理（FR-7.1/7.2）：单阶段连续失败超重试上限 → 清理 + 跳过 + 记录原因，
继续后续阶段；方案为空直接中止，无成功阶段则置 aborted 由调用方清理。
"""

from __future__ import annotations

import inspect
import asyncio
import json
import math
import os
import re
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from agent_b.decision_agent import merge_parameters
from typing import Any

MAX_ROUTE_CHANGES = 20
DEFAULT_MCP_TOOL_TIMEOUT_SECONDS = 3600


def _mcp_tool_timeout_seconds() -> float:
    raw = os.environ.get("MOA_MCP_TOOL_TIMEOUT_SECONDS", str(DEFAULT_MCP_TOOL_TIMEOUT_SECONDS))
    try:
        timeout = float(raw)
    except (TypeError, ValueError):
        return float(DEFAULT_MCP_TOOL_TIMEOUT_SECONDS)
    return timeout if math.isfinite(timeout) and timeout > 0 else float(DEFAULT_MCP_TOOL_TIMEOUT_SECONDS)


async def _call_mcp_with_timeout(call, *args):
    timeout = _mcp_tool_timeout_seconds()
    try:
        return await asyncio.wait_for(call(*args), timeout=timeout)
    except asyncio.TimeoutError as exc:
        raise TimeoutError(f"MCP call timed out after {timeout:g} seconds") from exc


def _route_change_limit_reached(stats: dict[str, Any]) -> bool:
    return stats.get("route_changes", 0) >= MAX_ROUTE_CHANGES

from agent_b.artifact_bridge import prepare_tool_args
from plan.param_domains import normalize_param
from src.artifact_manifest import ArtifactManifest
from src.pipeline_template import PIPELINE_TEMPLATE
from src.plan_parser import Stage
from src.run_directories import create_run_directory
from src.module_handoff import (
    materialize_module_input, normalize_callable_result, prepare_module_outputs,
    snapshot_output_files,
)
from src.plan_validation import ValidatedStage, validate_stage
from src.quality_engine import apply_retry_fix, run_quality_checks
from src.tool_registry import get_tool_registry
from plan.trial import TrialController, representative_subset, collect_trial_quality
from plan.runtime_capabilities import inspect_tool

# 装配层不做值域归一化的参数：执行器托管/路径类，由 prepare_tool_args 负责重写
_DOMAIN_NORMALIZE_SKIP = {"input_dir", "output_dir", "metadata_csv"}

# 需要 ground truth metadata_csv 的工具（缺失时由执行器注入）
_TOOLS_REQUIRING_METADATA = {
    "preprocess_feature_matrix",
    "normalize_quantitative_matrix",
    "data_preprocessing_xcms",
    "data_preprocessing_mzmine",
    "peak_alignment_xcms_obiwarp",
    "peak_alignment_xcms_loess_peakgroups",
    "statistical_analysis_metax",
    "statistical_analysis_mixomics",
    "statistical_analysis_sklearn",
    "statistical_analysis_simca",
    "statistical_analysis_dl",
    "molecular_networking_fbmn",
    "statistics_supervised_pls_da",
    "statistics_supervised_opls_da",
    "pre_statistics_qc_pipeline",
    "pre_statistics_batch_pipeline",
    "pre_statistics_general_pipeline",
}

# FR-2.3/3.6 输入路径参数键（与 plan_validation._INPUT_PATH_KEYS 对齐）
_INPUT_PATH_KEYS = (
    "input_dir",
    "input_mgf",
    "input_feature_table",
    "input_csv",
    "differential_csv",
    "metadata_csv",
)

# FR-3.6 转换阶段可用工具（按优先序）
_CONVERSION_TOOLS = (
    "convert_raw_to_mzml_msconvert",
    "convert_raw_to_mzml_ThermoRawFileParser",
    "convert_raw_to_mzml_OpenMS_FileConverter",
    "data_transformation_proteowizard",
)

CallTool = Callable[[str, dict[str, Any]], Awaitable[Any]]
CancelTool = Callable[[str, dict[str, Any]], Awaitable[Any]]


@dataclass
class RunConfig:
    """执行配置：独立入口与主流程共用。"""

    run_output_dir: str = ""
    metadata_csv_path: str = ""
    max_retries: int = 3
    # 回归对比用：把计划里的历史运行前缀重映射到本次运行目录（如
    # {"/outputspace/run_20260805_150423": "/outputspace/run_<新时间戳>"}）
    path_remap: dict[str, str] = field(default_factory=dict)
    artifact_manifest: ArtifactManifest | None = None
    initial_stage_output_dirs: list[dict[str, Any]] = field(default_factory=list)
    allow_input_conversion: bool = True
    isolate_steps: bool = False
    output_attempt: int = 1
    cancel_tool: CancelTool | None = None
    successful_call_callback: Callable[[dict[str, Any]], None] | None = None
    step_decision_callback: Callable[[dict[str, Any]], dict[str, Any]] | None = None


@dataclass
class StageResult:
    """单个阶段的执行结果（成功 / 失败 / 跳过）。"""

    stage: str
    status: str  # success / failed / skipped / route_changed
    tool_name: str | None = None
    task: str = ""
    output_dir: str | None = None
    warnings: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    skip_reason: str | None = None
    skip_kind: str | None = None
    qc: dict[str, Any] | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    # 工具原始结构化结果（供 M7 落盘 / 报告层消费）
    structured: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"stage": self.stage, "status": self.status}
        for key, val in (
            ("tool_name", self.tool_name),
            ("task", self.task),
            ("output_dir", self.output_dir),
            ("skip_reason", self.skip_reason),
            ("skip_kind", self.skip_kind),
        ):
            if val:
                out[key] = val
        if self.warnings:
            out["warnings"] = self.warnings
        if self.issues:
            out["issues"] = self.issues
        if self.qc is not None:
            out["qc"] = {
                "passed": self.qc.get("passed"),
                "rule_hits": self.qc.get("rule_hits"),
                "threshold_source": self.qc.get("threshold_source"),
            }
        if self.metrics:
            out["metrics"] = self.metrics
        return out


@dataclass
class RunResult:
    """整条管线的执行结果。"""

    results: list[StageResult]
    stage_output_dirs: list[dict[str, Any]]
    stats: dict[str, Any]
    aborted: bool = False
    abort_reason: str | None = None
    # M11 兜底审计记录（FR-3.3 / T11.5）：每笔兜底触发与结果，供运行总结落盘
    llm_fallback_records: list[dict[str, Any]] = field(default_factory=list)
    artifact_manifest: dict[str, Any] | None = None
    trials: dict[str, dict[str, Any]] = field(default_factory=dict)


def execution_status(run):
    if getattr(run, "aborted", False):
        return "aborted"
    results = [r for r in getattr(run, "results", []) if r.status != "route_changed"]
    if any(r.status == "failed" for r in results):
        return "failed"
    success = any(r.status == "success" for r in results)
    if any(r.status == "skipped" and getattr(r, "skip_kind", None) not in {"scientific_infeasible", "optional_skipped"}
           for r in results):
        return "partial" if success else "failed"
    if not success and (not results or any(r.skip_kind != "scientific_infeasible" for r in results)):
        return "failed"
    return "completed"


# ---------------------------------------------------------------- 参数组装


def _apply_path_remap(params: dict[str, Any], remap: dict[str, str]) -> dict[str, Any]:
    """把计划里的历史运行路径前缀重映射到本次运行目录（回归对比）。"""
    if not remap:
        return params
    out = dict(params)
    for k, v in out.items():
        if isinstance(v, str):
            for old, new in remap.items():
                if old in v:
                    out[k] = v.replace(old, new)
                    break
    return out


def _assemble_parameters(
    tool_name: str,
    params: dict[str, Any],
    reg: dict[str, Any],
    metadata_csv_path: str,
) -> dict[str, Any]:
    """FR-3.1/3.2 参数组装：方案参数优先，缺失用 MCP 签名 / 模板默认值补全。

    在补默认值**之前**做一次值域归一化（plan/param_domains）：把合法别名
    （如 CAMERA 的 polarity="POS"）转成规范值，真非法值直接抛 ValueError 而不是
    透传给工具。这是 `run_executor.py` 直跑路径的唯一防线——该入口不构造
    PlanDocument，因此不经过 plan/schema.py 的 validator。

    参考 run_20260916_161223：polarity="POS" 一路透传到 R 侧，CAMERA 的
    findAdducts() 报 "polarity mode unknown"，第 3 步失败、下游 4 步连锁跳过。
    """
    out = dict(params)
    for name in list(out.keys()):
        if name in _DOMAIN_NORMALIZE_SKIP:
            continue
        out[name] = normalize_param(tool_name, name, out[name])
    info = reg.get(tool_name) or {}
    for k, v in (info.get("defaults") or {}).items():
        out.setdefault(k, v)
    for st in PIPELINE_TEMPLATE.get("stages", []):
        if tool_name in st.get("valid_tools", []):
            for k, conf in (st.get("key_params") or {}).items():
                out.setdefault(k, conf.get("default"))
            break
    if tool_name in _TOOLS_REQUIRING_METADATA and metadata_csv_path and not out.get("metadata_csv"):
        if os.path.isfile(metadata_csv_path):
            out["metadata_csv"] = metadata_csv_path
        else:
            print(f"  [警告] metadata_csv 不是文件，已跳过注入: {metadata_csv_path}")
    return out


# ---------------------------------------------------------------- 跳过规则


def _skip_reason(stage: Stage) -> str | None:
    """FR-3.5 跳过规则：计划标记无需执行 / skip_condition 字段。"""
    task = (stage.task or "").strip()
    tl = task.lower()
    if task.startswith("N/A"):
        return "计划标记 N/A"
    if "no additional tool execution required" in tl or "no tool execution required" in tl:
        return "计划标记无需工具执行"
    if not task:
        return "task 为空"
    if stage.extra.get("skip_condition"):
        return f"skip_condition: {stage.extra['skip_condition']}"
    return None


# ---------------------------------------------------------------- 结果解析


def _parse_tool_result(result: Any, tool_name: str) -> tuple[dict[str, Any], bool]:
    """把 M8 返回解析为结构化结果 dict（供 R1~R7 消费）+ MCP 协议级 isError。"""
    mcp_is_error = bool(getattr(result, "isError", False))
    if hasattr(result, "content") and result.content:
        texts = [b.text for b in result.content if getattr(b, "type", "") == "text"]
        result_text = "\n".join(texts) if texts else str(result)
    else:
        result_text = str(result)

    structured: dict[str, Any] | None = None
    try:
        parsed = json.loads(result_text)
        if isinstance(parsed, dict):
            structured = parsed
    except (json.JSONDecodeError, TypeError):
        structured = None

    if structured is not None:
        return structured, mcp_is_error

    # 非 JSON（纯文本 / 旧格式）：组装最小结构化结果，让 R1 能判定失败
    errors: list[str] = []
    stripped = result_text.strip()
    if not stripped:
        errors.append("工具返回空结果")
    elif stripped.lower().startswith("error"):
        errors.append(stripped if len(stripped) <= 8000 else stripped[:2000] + "\n…\n" + stripped[-6000:])
    return {
        "tool": tool_name,
        "success": not errors and not mcp_is_error,
        "files_created": [],
        "total_files": 0,
        "total_size_bytes": 0,
        "csv_summaries": {},
        "summary_contents": {},
        "metrics": {},
        "warnings": [],
        "errors": errors,
    }, mcp_is_error


# ---------------------------------------------------------------- 清理


def _clean_failed_output_dir(
    output_dir: Any,
    run_output_dir: str,
    stage_output_dirs: list[dict[str, Any]],
    *,
    attempt_number: int = 1,
) -> None:
    """Move a failed step's output into this run before retrying."""
    if not output_dir or not run_output_dir:
        return
    out_abs = os.path.abspath(str(output_dir))
    run_abs = os.path.abspath(run_output_dir)
    run_real = Path(run_abs).resolve()
    known = {str(Path(s["output_dir"]).resolve()) for s in stage_output_dirs if s.get("output_dir")}
    if (out_abs == run_abs or not Path(out_abs).is_relative_to(Path(run_abs))
            or not Path(out_abs).resolve().is_relative_to(run_real)
            or any(parent.is_symlink() for parent in (Path(out_abs), *Path(out_abs).parents)
                   if parent != Path(run_abs) and parent.is_relative_to(Path(run_abs)))
            or not os.path.isdir(out_abs)):
        return
    if any(out_abs == path or out_abs.startswith(path + os.sep)
           or path.startswith(out_abs + os.sep) for path in known if path):
        return
    if not any(Path(out_abs).iterdir()):
        return
    relative = os.path.relpath(out_abs, run_abs)
    archive_number = int(attempt_number)
    archived = os.path.join(run_abs, "_invalidated", f"retry_{archive_number}", relative)
    while os.path.lexists(archived):
        archive_number += 1
        archived = os.path.join(run_abs, "_invalidated", f"retry_{archive_number}", relative)
    if (not Path(archived).resolve().is_relative_to(run_real)
            or any(parent.is_symlink() for parent in (Path(archived), *Path(archived).parents)
                   if parent != Path(run_abs) and parent.is_relative_to(Path(run_abs)))):
        raise ValueError(f"failed attempt archive escapes run directory: {archived}")
    os.makedirs(os.path.dirname(archived), exist_ok=True)
    os.replace(out_abs, archived)
    Path(archived, "attempt.json").write_text(json.dumps({
        "run_dir": run_abs, "source": out_abs, "destination": archived,
        "attempt": int(attempt_number), "archive_number": archive_number,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.makedirs(out_abs, exist_ok=False)


class _RecoverablePreparationError(ValueError):
    """B can repair a scientific parameter or view selection before execution."""


def _decision_parameter_error(tool_name: str, overrides: dict[str, Any], base: dict[str, Any],
                              registry: dict[str, Any], *, has_binding: bool) -> str | None:
    from plan.param_domains import check_value_type
    from src.module_handoff import MATRIX_DERIVED_PARAMETERS, executor_owned_parameters
    from src.tool_catalog import CATALOG_ENTRIES, dispatch_selection_error, required_producer_parameter_error

    info = registry.get(tool_name) or {}
    entry = next((item for item in CATALOG_ENTRIES if tool_name in item.get("mcp_tools", [])), None)
    if entry is None:
        protected = {name for name in overrides if name in {"input_dir", "output_dir", "metadata_csv"}
                     or name.endswith(("_dir", "_csv", "_file", "_path", "_mgf"))}
    else:
        route_error = dispatch_selection_error(entry, {**base, **overrides})
        if route_error:
            return route_error
        try:
            protected = executor_owned_parameters(entry, info, {**base, **overrides})
        except ValueError as exc:
            return str(exc)
    if has_binding:
        protected.update(MATRIX_DERIVED_PARAMETERS)
    for name in protected & overrides.keys():
        if name not in base or overrides[name] != base[name]:
            return f"B cannot replace executor-owned parameter {name!r}"
    nested = overrides.get("parameters")
    if isinstance(nested, dict):
        nested_base = base.get("parameters") or {}
        inner_protected = protected | {key.split(".", 1)[1] for key in protected if key.startswith("parameters.")}
        for name in inner_protected & nested.keys():
            if name not in nested_base or nested[name] != nested_base[name]:
                return f"B cannot replace executor-owned parameter parameters.{name}"
    schema = info.get("params") or {}
    unknown = sorted(set(overrides) - set(schema) - protected)
    if unknown:
        return f"unknown parameters for {tool_name}: {unknown}"
    for name, value in overrides.items():
        if name in protected:
            continue
        error = check_value_type(schema.get(name), value, param=name)
        if error:
            return error
        definition = schema.get(name) or {}
        choices = definition.get("enum")
        if choices and value not in choices:
            return f"{name} must be one of {choices}; got {value!r}"
    if {"fc_definition", "test_method", "use_fc_threshold"} <= schema.keys():
        from src.tools.statistics.differential.feature_selection import validate_fc_contract

        values = {**base, **overrides}
        groups = values.get("comparison_groups")
        count = len(set(groups)) if isinstance(groups, list) and all(isinstance(group, str) for group in groups) else 0
        try:
            validate_fc_contract(values.get("test_method"), values.get("fc_definition"),
                                 values.get("use_fc_threshold"), count)
        except ValueError as exc:
            return str(exc)
    if entry and "parameters" in schema:
        return required_producer_parameter_error(entry, {**base, **overrides}, outer=schema, managed=protected)
    return None


def _prepare_attempt_parameters(st: Stage, tool_name: str, raw_parameters: dict[str, Any],
                                vs: ValidatedStage, cfg: RunConfig,
                                registry: dict[str, Any], input_sources=None) -> dict[str, Any]:
    params = dict(raw_parameters)
    for name in ("metadata_csv", "output_dir"):
        for container in (None, "parameters"):
            bound = vs.parameters if not container else vs.parameters.get(container) or {}
            if bound.get(name):
                current = params if not container else dict(params.get(container) or {})
                if name in current and current[name] != bound[name]:
                    raise _RecoverablePreparationError(f"不能覆盖托管参数 {name}")
                current[name] = bound[name]
                if container:
                    params[container] = current
    for path, value in st.extra.get("required_output_options", {}).items():
        outer, separator, field = path.partition(".")
        if separator:
            params[outer] = {**(params.get(outer) or {}), field: value}
        else:
            params[outer] = value
    if vs.output_dir:
        params["output_dir"] = vs.output_dir
    binding = st.extra.get("module_input_binding")
    if st.extra.get("ambiguous_inputs") or st.extra.get("pending_dispatch") or input_sources:
        from src.module_handoff import input_candidates, check_input_sources
        from src.tool_catalog import CATALOG_ENTRIES

        entry = next(item for item in CATALOG_ENTRIES if tool_name in item["mcp_tools"])
        choices = input_candidates(entry, params, st.extra, cfg.artifact_manifest)
        try:
            check_input_sources(choices, input_sources or {})
        except ValueError as exc:
            raise _RecoverablePreparationError(str(exc)) from exc
        if not st.extra.get("pending_dispatch"):
            for name, ref in (input_sources or {}).items():
                if binding and name == binding["parameter"]:
                    binding = {**binding, "source": ref}
                elif name.startswith("parameters."):
                    params["parameters"] = {**(params.get("parameters") or {}), name.split(".", 1)[1]: ref}
                else:
                    params[name] = ref
            unused = {item["reference"] for rows in choices.values() for item in rows}
            unused.difference_update((input_sources or {}).values())
            unused.difference_update(v for v in [*params.values(), *(params.get("parameters") or {}).values()]
                                     if isinstance(v, str))
            if unused:
                vs.warnings.append(f"当前工具未消费顺序依赖 {sorted(unused)}")
    if st.extra.get("pending_dispatch"):
        from src.module_handoff import bind_dispatch_inputs
        from src.tool_catalog import CATALOG_ENTRIES, dispatch_selection_error

        entry = next(item for item in CATALOG_ENTRIES if tool_name in item["mcp_tools"])
        if error := dispatch_selection_error(entry, params):
            raise _RecoverablePreparationError(error)
        try:
            params = bind_dispatch_inputs(entry, params, st.extra.get("dependency_sources", []),
                                          cfg.artifact_manifest, cfg.metadata_csv_path,
                                          (registry.get(tool_name) or {}).get("params", {}),
                                          order_only=set(st.extra.get("dependency_artifacts", []))
                                          - set(st.extra.get("explicit_sources", [])), warnings=vs.warnings,
                                          input_sources=input_sources)
        except (ValueError, TypeError) as exc:
            raise _RecoverablePreparationError(str(exc)) from exc
    if cfg.step_decision_callback is not None:
        violation = _decision_parameter_error(tool_name, params, params, registry,
                                              has_binding=bool(binding))
        if violation:
            raise _RecoverablePreparationError(violation)
        info = registry.get(tool_name) or {}
        derived = set()
        if binding:
            derived.add(str(binding.get("parameter") or ""))
            if binding.get("parameter") == "table":
                from src.module_handoff import MATRIX_DERIVED_PARAMETERS

                derived.update(MATRIX_DERIVED_PARAMETERS)
            if binding.get("requires_rows"):
                derived.add("rows")
        managed = {"output_dir", "metadata_csv", *(entry for entry in derived if entry)}
        required_missing = [name for name in info.get("required", [])
                            if name not in params and name not in managed
                            and "default" not in (info.get("params") or {}).get(name, {})]
        if required_missing:
            raise _RecoverablePreparationError(
                f"missing scientific parameters for {tool_name}: {sorted(required_missing)}")
        from plan.param_domains import normalize_param
        for name, value in list(params.items()):
            if name in managed or name == "parameters":
                continue
            try:
                params[name] = normalize_param(tool_name, name, value)
            except (ValueError, TypeError) as exc:
                raise _RecoverablePreparationError(str(exc)) from exc
    if binding:
        if cfg.path_remap:
            binding = _apply_path_remap(dict(binding), cfg.path_remap)
        if binding.get("parameter") == "table" and not params.get("view") and not params.get("linear_view"):
            if tool_name in {"statistics_unsupervised_pca", "statistics_unsupervised_hca"}:
                raise _RecoverablePreparationError("missing scientific parameter view: choose linear or scaled")
        from src.module_handoff import GroupSelectionError, ViewSelectionError

        try:
            params = materialize_module_input(
                dict(binding), params, manifest=cfg.artifact_manifest,
                metadata_path=cfg.metadata_csv_path,
            )
        except (ViewSelectionError, GroupSelectionError) as exc:
            raise _RecoverablePreparationError(str(exc)) from exc
    try:
        params = _assemble_parameters(tool_name, params, registry, cfg.metadata_csv_path)
    except (ValueError, TypeError) as exc:
        raise _RecoverablePreparationError(str(exc)) from exc
    if cfg.artifact_manifest is not None:
        for name, endpoint in st.extra.get("conditional_inputs", {}).items():
            if all(params.get(k) == v for k, v in endpoint["when"].items()):
                params[name] = endpoint["source"]
            else:
                params.pop(name, None)
        try:
            params = cfg.artifact_manifest.resolve_parameters(params)
        except ValueError as exc:
            raise _RecoverablePreparationError(str(exc)) from exc
    schema = (registry.get(tool_name) or {}).get("params") or {}
    if cfg.step_decision_callback is not None:
        required = set((registry.get(tool_name) or {}).get("required") or [])
        missing = sorted(required - set(params))
        if missing:
            raise _RecoverablePreparationError(f"missing required parameters for {tool_name}: {missing}")
        from plan.param_domains import check_value_type

        for name, value in params.items():
            if name not in schema:
                raise _RecoverablePreparationError(f"unknown parameter for {tool_name}: {name}")
            error = check_value_type(schema.get(name), value, param=name)
            if error:
                raise _RecoverablePreparationError(error)
            choices = (schema.get(name) or {}).get("enum")
            if choices and value not in choices:
                raise _RecoverablePreparationError(f"{name} must be one of {choices}; got {value!r}")
    from src.module_handoff import ViewSelectionError

    try:
        params = prepare_tool_args(tool_name, params, run_output_dir=cfg.run_output_dir)
    except ViewSelectionError as exc:
        raise _RecoverablePreparationError(str(exc)) from exc
    params = prepare_module_outputs(tool_name, params, schema)
    if bool(st.extra.get("module_method")) and params.get("output_dir"):
        params["output_dir"] = os.path.abspath(params["output_dir"])
    if not tool_name.startswith("pre_statistics_"):
        from src.measurement_provenance import copy_acquisition_provenance

        copy_acquisition_provenance(params.get("input_dir"), params.get("output_dir"))
    return params


# ---------------------------------------------------------------- FR-3.6 输入转换


def _ensure_input_conversion(
    stages: list[Stage],
    reg: dict[str, Any],
) -> tuple[list[Stage], str]:
    """FR-3.6：方案直接引用 .raw 而下游需 mzML 且无转换阶段时，前置补转换阶段。"""
    has_conversion = any(
        any(ct in (s.task or "") for ct in _CONVERSION_TOOLS) for s in stages
    )
    refs_raw = any(
        isinstance(v, str) and v.lower().rstrip().endswith(".raw")
        for s in stages
        for v in (s.parameters or {}).values()
    )
    if not refs_raw or has_conversion:
        return stages, ""

    available = [t for t in _CONVERSION_TOOLS if t in reg]
    raw_dir = ""
    for s in stages:
        for v in (s.parameters or {}).values():
            if isinstance(v, str) and v.lower().rstrip().endswith(".raw"):
                raw_dir = os.path.dirname(v.rstrip("/"))
                break
        if raw_dir:
            break
    if not available:
        return stages, "输入含 .raw 但无可用转换工具，未补转换阶段"
    if not raw_dir:
        return stages, "输入含 .raw 但无法定位原始数据目录，未补转换阶段"

    tool = available[0]
    conv = Stage(
        stage="Stage 0: Format Conversion (auto-inserted)",
        mode="standard",
        task=f"Use {tool} to convert raw files to mzML",
        parameters={"input_dir": raw_dir},
        expected_output="mzML files",
        quality_check="contains ≥1 mzML files",
    )
    return [conv, *stages], f"自动补插转换阶段: {tool} (input_dir={raw_dir})"


def _extract_all_tools(task: str, reg: dict[str, Any]) -> list[str]:
    """comparison 模式：返回 task 文本中出现的所有已注册工具（最具体优先）。

    与 resolve_tool_name 同理，排除路径段/文件扩展名上下文内的命中，避免输入/输出
    路径中嵌入的工具名被误当作比较对象。
    """
    return [
        t
        for t in sorted(reg.keys(), key=len, reverse=True)
        if re.search(rf"(?i)(?<![a-z0-9_./]){re.escape(t)}(?![a-z0-9_])", task)
    ]


def _stage_from_route_edit(raw_step: dict[str, Any], template: Stage) -> Stage:
    candidates = list(raw_step.get("tool_candidates") or [])
    tool_name = str(raw_step.get("selected_tool") or (candidates[0] if candidates else "")).strip()
    if not tool_name:
        raise ValueError("inserted B step requires a selected registered tool")
    step_number = int(raw_step.get("step_number"))
    params = raw_step.get("parameters") or {}
    if not isinstance(params, dict):
        raise ValueError("inserted B step parameters must be an object")
    return Stage(
        stage=f"Agent B recovery:{step_number}:{tool_name}", mode="standard",
        task=f"Use {tool_name} for Agent B recovery step {step_number}",
        parameters=dict(params), expected_output=str(raw_step.get("purpose") or ""),
        tool=tool_name,
        extra={"massomics_step_number": step_number, "massomics_tool": tool_name,
               "module_method": tool_name.startswith(("ms_preprocessing_", "statistics_", "pre_statistics_")),
               "_b_route_replay": False},
    )


# ---------------------------------------------------------------- 单阶段执行


def _check_model_audit(directory, contrast_id):
    from src.tools.statistics.supervised._adapter import ANSWER_FILE

    audit = json.loads((Path(directory) / ANSWER_FILE).read_text(encoding="utf-8"))
    if not isinstance(audit, dict) or audit.get("status") != "ok" or audit.get("contrast_id") != contrast_id:
        raise ValueError(f"监督模型审计与预期 contrast_id 不一致 {contrast_id}")


async def _execute_supervised_invocations(st, vs, cfg, reg, call_tool, stage_output_dirs, stats, parameters):
    from copy import deepcopy
    from dataclasses import replace
    from agent_b.invocations import biological_groups, execution_signature, planned_invocations, reusable_invocation, upstream_identities

    metadata = parameters.get("metadata_csv") or (parameters.get("parameters") or {}).get("metadata_csv") or cfg.metadata_csv_path
    groups = biological_groups(metadata)
    number = st.extra.get("massomics_step_number", 0)
    rows = planned_invocations(number, st.extra.get("step_tools") or [vs.tool_name], groups,
                               st.extra.get("supervised_scope"))
    expected = [row["invocation_key"] for row in rows]
    if cfg.successful_call_callback is not None:
        cfg.successful_call_callback({"step_number": number, "expected_invocations": expected})
    selected_rows = [row for row in rows if row["tool_name"] == vs.tool_name]
    receipts = st.extra.get("resume_invocations") or {}
    outputs = []
    for row in selected_rows:
        child_parameters = deepcopy(parameters)
        inner = dict(child_parameters.get("parameters") or {})
        child_parameters["parameters"] = inner
        inner["contrast_id"] = row["contrast_id"]
        if row["pairwise"]:
            inner["comparison_groups"] = row["groups"]
        child_root = Path(vs.output_dir or parameters["output_dir"]) / row["contrast_id"]
        child_parameters["output_dir"] = str(child_root)
        signature = execution_signature(vs.tool_name, row["groups"], child_parameters,
                                        upstream_identities(parameters, cfg.artifact_manifest))
        aliases = [f"{name}__{row['contrast_id']}" for name in st.extra.get("publish_artifacts", [])]
        previous = receipts.get(row["invocation_key"], {})
        if reusable_invocation(previous, signature):
            directory = previous["output_dir"]
            try:
                _check_model_audit(directory, row["contrast_id"])
            except (ValueError, OSError) as exc:
                return StageResult(st.stage, "failed", tool_name=vs.tool_name, issues=[str(exc)])
            structured = previous.get("structured") or {"files_created": previous["output_paths"]}
            if cfg.artifact_manifest is not None:
                cfg.artifact_manifest.publish(aliases, producer_stage=st.stage, tool_name=vs.tool_name,
                    output_dir=directory, structured=structured, contrast_id=row["contrast_id"], module="03_statistics")
            outcome = StageResult(stage=st.stage, status="success", tool_name=vs.tool_name,
                                  output_dir=directory, structured=structured)
        else:
            child = deepcopy(st)
            child.extra.update(supervised_invocation=row["contrast_id"], publish_artifacts=aliases)
            child.parameters = child_parameters
            child_vs = replace(vs, parameters=child_parameters, output_dir=str(child_root))

            def record(facts, invocation=row, invocation_signature=signature):
                if cfg.successful_call_callback is not None:
                    cfg.successful_call_callback({**facts, **invocation, "step_number": number,
                        "status": facts.get("status", "success"), "execution_signature": invocation_signature,
                        "model_identity": facts.get("method_identity") or invocation["tool_name"],
                        "output_dir": (facts.get("effective_parameters") or {}).get("output_dir", str(child_root)),
                        "expected_invocations": expected})

            child_cfg = replace(cfg, step_decision_callback=None, successful_call_callback=record)
            outcome = await _execute_stage(child, child_vs, child_cfg, reg, call_tool, stage_output_dirs, stats)
        if outcome.status != "success":
            return outcome
        if cfg.artifact_manifest is not None:
            cfg.artifact_manifest.register_step_model(number, {**row, "output_dir": outcome.output_dir,
                "logical_name": aliases[0] if aliases else "", "view_kind": "statistics_input"},
                aliases=st.extra.get("step_model_aliases", st.extra.get("publish_artifacts", [])))
        outputs.append(outcome)
    if not outputs:
        return StageResult(stage=st.stage, status="skipped", tool_name=vs.tool_name, skip_kind="scientific_infeasible", skip_reason="supervised scope excludes tool")
    return StageResult(stage=st.stage, status="success", tool_name=vs.tool_name,
        output_dir=outputs[-1].output_dir, structured={"success": True,
        "invocations": [outcome.to_dict() for outcome in outputs],
        "files_created": [path for outcome in outputs for path in (outcome.structured or {}).get("files_created", [])]})


async def _execute_stage(
    st: Stage,
    vs: ValidatedStage,
    cfg: RunConfig,
    reg: dict[str, Any],
    call_tool: CallTool,
    stage_output_dirs: list[dict[str, Any]],
    stats: dict[str, Any],
) -> StageResult:
    """组装参数 → MCP 调用 → QC 判定 → 纯程序化修正重试（≤max_retries）。"""
    tool_name = vs.tool_name or ""
    from src.tool_catalog import CATALOG_ENTRIES

    current_entry = next((entry for entry in CATALOG_ENTRIES
                          if tool_name in entry.get("mcp_tools", [])), None)
    module_method = bool(st.extra.get("module_method") or
                         (current_entry and current_entry.get("entry_kind") == "module_method"))
    last_qc: dict[str, Any] | None = None
    attempts = 0
    repeated_errors: dict[str, int] = {}
    tool_invoked = False
    current_parameters = dict(vs.parameters)
    from src.tool_catalog import CATALOG_ENTRIES

    dispatch_entry = next((entry for entry in CATALOG_ENTRIES
                           if tool_name in entry.get("mcp_tools", []) and entry.get("dispatch")), None)
    if dispatch_entry:
        declared = (st.extra.get("alternative_tool_parameters") or {}).get(tool_name) or {}
        for selector in dispatch_entry["dispatch"]["selector_parameters"]:
            if selector not in current_parameters and selector in declared:
                current_parameters[selector] = declared[selector]
    params = dict(current_parameters)
    structured = None
    while attempts < cfg.max_retries:
        attempts += 1
        input_sources = {}
        if cfg.step_decision_callback is not None and not (
                attempts == 1 and st.extra.get("_b_route_replay")):
            try:
                decision = cfg.step_decision_callback({
                    "stage": st.stage, "tool_name": tool_name, "parameters": dict(current_parameters),
                    "step_number": st.extra.get("massomics_step_number"),
                    "supervised_scope": st.extra.get("supervised_scope"),
                    "module_input_binding": st.extra.get("module_input_binding"),
                    "tool_candidates": list(st.extra.get("tool_candidates") or [tool_name]),
                    "alternative_tool_parameters": dict(st.extra.get("alternative_tool_parameters") or {}),
                    "goal": st.extra.get("plan_goal", ""),
                    "constraints": list(st.extra.get("plan_constraints") or []),
                    "description": st.extra.get("step_description", st.task),
                    "expected_output": st.expected_output,
                    "data_probe_path": st.extra.get("data_probe_path", ""),
                    "data_probe_parameter": st.extra.get("data_probe_parameter", ""),
                    "ambiguous_inputs": st.extra.get("ambiguous_inputs", {}),
                    "source_provenance": st.extra.get("source_provenance", {}),
                    "pending_dispatch": st.extra.get("pending_dispatch", False),
                    "dependency_sources": list(st.extra.get("dependency_sources") or []),
                    "attempted_tool_names": list(st.extra.get("attempted_tool_names") or []),
                    "resume_error": st.extra.get("resume_error", ""),
                    "pending_steps": st.extra.get("_pending_steps", []),
                    "finished_stage_labels": st.extra.get("_finished_stage_labels", []),
                    "route_change_limit_reached": _route_change_limit_reached(stats),
                    "attempt": attempts, "last_result": last_qc,
                    "repeated_error_hint": "相同错误已连续出现三次，请调整参数或方法。"
                        if max(repeated_errors.values(), default=0) >= 3 else "",
                })
                action = str(decision.get("action") or "execute")
                if action == "skip_scientific":
                    reason = str(decision.get("reason") or "科学条件不满足")
                    if cfg.successful_call_callback is not None:
                        cfg.successful_call_callback({"step_number": st.extra.get("massomics_step_number"),
                            "status": "scientific_infeasible", "tool_name": tool_name,
                            "error": reason, "effective_parameters": current_parameters})
                    return StageResult(stage=st.stage, status="skipped", tool_name=tool_name,
                        task=st.task, skip_reason=reason, skip_kind="scientific_infeasible")
                if action in {"insert_step", "reorder_steps"}:
                    return StageResult(stage=st.stage, status="route_changed", tool_name=tool_name,
                        task=st.task, structured={"route_change": decision.get("route_change") or {}})
                if action not in {"execute", "retry", "switch_tool"}:
                    raise ValueError(f"unsupported B step action at executor boundary: {action}")
                overrides = decision.get("parameters") or {}
                if not isinstance(overrides, dict):
                    raise ValueError("B step decision parameters must be an object")
                requested_tool = str(decision.get("tool_name") or tool_name)
                if action != "switch_tool" and requested_tool != tool_name:
                    raise ValueError("tool changes must use the switch_tool action")
                if action == "switch_tool":
                    candidate_tools = set(map(str, st.extra.get("tool_candidates") or [tool_name]))
                    if requested_tool not in candidate_tools:
                        last_qc = {"passed": False, "issues": [f"tool {requested_tool} is not an allowed alternative"]}
                        continue
                    target_schema = (reg.get(requested_tool) or {}).get("params", {})
                    allowed = set(target_schema)
                    declared = dict((st.extra.get("alternative_tool_parameters") or {}).get(requested_tool) or {})
                    target_base = {key: value for key, value in current_parameters.items()
                                   if key in allowed and key != "parameters"}
                    target_base.update(declared)
                    changed = {name for name in overrides if name in current_parameters
                               and overrides[name] != current_parameters[name]}
                    if changed & {"input_dir", "metadata_csv", "output_dir"}:
                        violation = f"B cannot replace executor-owned paths: {sorted(changed)}"
                    elif set(overrides) - allowed:
                        violation = f"unknown parameters for {requested_tool}: {sorted(set(overrides) - allowed)}"
                    else:
                        violation = _decision_parameter_error(requested_tool, overrides, target_base,
                            reg, has_binding=bool(st.extra.get("module_input_binding")))
                else:
                    violation = _decision_parameter_error(tool_name, overrides, current_parameters, reg,
                        has_binding=bool(st.extra.get("module_input_binding")))
                if violation:
                    last_qc = {"passed": False, "issues": [violation]}
                    continue
                if action == "switch_tool":
                    return StageResult(stage=st.stage, status="route_changed", tool_name=tool_name,
                        task=st.task, structured={"route_change": decision.get("route_change") or {
                            "action": action, "tool_name": requested_tool,
                            "parameters": {name: value for name, value in overrides.items()
                                           if name not in {"input_dir", "metadata_csv", "output_dir"}},
                            "reason": decision.get("reason", "")},
                            "attempted_tool_names": [tool_name] if tool_invoked else []})
                if decision.get("supervised_scope") is not None:
                    st.extra["supervised_scope"] = decision["supervised_scope"]
                input_sources = decision.get("input_sources", {})
                current_parameters = merge_parameters(current_parameters, overrides)
            except Exception as exc:
                stats["failed"] = stats.get("failed", 0) + 1
                failed = StageResult(stage=st.stage, status="failed", tool_name=tool_name,
                    task=st.task, output_dir=vs.output_dir,
                    issues=[f"单步决策失败: {exc}"])
                if cfg.successful_call_callback is not None:
                    cfg.successful_call_callback({"step_number": st.extra.get("massomics_step_number"),
                        "status": "failed", "tool_name": tool_name,
                        "error": f"单步决策失败: {exc}", "effective_parameters": current_parameters})
                return failed
        try:
            params = _prepare_attempt_parameters(st, tool_name, current_parameters, vs, cfg, reg,
                                                 **({"input_sources": input_sources} if input_sources else {}))
        except (OSError, ValueError, TypeError) as exc:
            recoverable = isinstance(exc, _RecoverablePreparationError)
            if recoverable and cfg.step_decision_callback is not None and attempts < cfg.max_retries:
                last_qc = {"passed": False, "issues": [f"输入准备需要修正: {exc}"]}
                continue
            message = f"输入准备失败: {exc}"
            stats["failed"] = stats.get("failed", 0) + 1
            failed = StageResult(stage=st.stage, status="failed", tool_name=tool_name,
                task=st.task, output_dir=vs.output_dir, issues=[message],
                structured={"tool": tool_name, "success": False, "files_created": [],
                            "total_files": 0, "total_size_bytes": 0,
                            "csv_summaries": {}, "errors": [message]})
            if cfg.successful_call_callback is not None:
                cfg.successful_call_callback({"step_number": st.extra.get("massomics_step_number"),
                    "status": "failed", "tool_name": tool_name, "error": message,
                    "effective_parameters": current_parameters})
            return failed
        if (tool_name in {"statistics_supervised_pls_da", "statistics_supervised_opls_da"}
                and not st.extra.get("supervised_invocation")):
            from src.module_handoff import GroupSelectionError
            try:
                return await _execute_supervised_invocations(st, vs, cfg, reg, call_tool, stage_output_dirs, stats, params)
            except GroupSelectionError as exc:
                last_qc = {"passed": False, "issues": [str(exc)]}
                continue
        try:
            actual_output = str(params.get("output_dir") or vs.output_dir or "")
            if actual_output and module_method:
                os.makedirs(actual_output, exist_ok=True)
            before_files = snapshot_output_files(actual_output) if actual_output and module_method else {}
            tool_invoked = True
            result = await _call_mcp_with_timeout(call_tool, tool_name, params)
        except Exception as e:  # MCP 调用层异常（连接/序列化失败等）
            structured = {
                "tool": tool_name,
                "success": False,
                "files_created": [],
                "total_files": 0,
                "total_size_bytes": 0,
                "csv_summaries": {},
                "summary_contents": {},
                "metrics": {},
                "warnings": [],
                "errors": [f"MCP 调用异常: {e}"],
            }
            mcp_is_error = True
        else:
            structured, mcp_is_error = _parse_tool_result(result, tool_name)
            try:
                structured = normalize_callable_result(structured, output_dir=actual_output, before=before_files)
                if st.extra.get("supervised_invocation") and structured.get("success") and not mcp_is_error:
                    _check_model_audit(actual_output, st.extra["supervised_invocation"])
                if st.extra.get("required_output_options") and structured.get("success"):
                    from src.artifact_manifest import is_valid_mgf
                    published = ArtifactManifest._extract_files(structured, actual_output)
                    if not any(path.lower().endswith(".mgf") and is_valid_mgf(path) for path in published):
                        raise ValueError("下游需要 MGF，生产者未发布合法谱图，请检查输入和导出参数或说明科学限制")
            except (OSError, ValueError, TypeError) as exc:
                structured = {**structured, "success": False, "errors": [f"模块结果衔接失败: {exc}"],
                              "files_created": [], "total_files": 0, "csv_summaries": {}}

        qc = run_quality_checks(
            structured,
            quality_check_text=st.quality_check,
            params=params,
            mcp_is_error=mcp_is_error,
        )
        qc["tool_name"] = tool_name
        last_qc = qc

        if qc["passed"]:
            actual_out = str(params.get("output_dir") or "")
            if cfg.artifact_manifest is not None:
                try:
                    cfg.artifact_manifest.publish(
                        list(st.extra.get("publish_artifacts") or []),
                        producer_stage=st.stage,
                        tool_name=tool_name,
                        output_dir=actual_out or str(vs.output_dir or ""),
                        structured=structured,
                        parameters=params,
                        # Five-module annotations come from the plan step (adapter
                        # ``Stage.extra``); undeclared steps stay "" (legacy).
                        module=str(st.extra.get("module") or ""),
                        submodule=str(st.extra.get("submodule") or ""),
                        contrast_id=str(st.extra.get("supervised_invocation") or structured.get("contrast_id") or params.get("contrast_id") or ""),
                        preprocessing_leakage=str(structured.get("preprocessing_leakage") or ""),
                    )
                except ValueError as exc:
                    stats["failed"] = stats.get("failed", 0) + 1
                    return StageResult(
                        stage=st.stage,
                        status="failed",
                        tool_name=tool_name,
                        task=st.task,
                        output_dir=actual_out or vs.output_dir,
                        issues=[str(exc)],
                        qc=qc,
                        structured=structured,
                    )
            if actual_out:
                input_paths = {k: v for k, v in params.items() if k in _INPUT_PATH_KEYS}
                record = {
                    "stage": st.stage,
                    "tool": tool_name,
                    "output_dir": actual_out,
                    "inputs": input_paths,
                }
                for key in ("module", "submodule"):
                    if st.extra.get(key):
                        record[key] = str(st.extra[key])
                stage_output_dirs.append(record)
            if cfg.successful_call_callback is not None:
                input_paths = [str(value) for key, value in params.items()
                               if key in _INPUT_PATH_KEYS and isinstance(value, (str, os.PathLike))]
                output_paths = [str(Path(actual_out).resolve())] if actual_out else []
                created = structured.get("files_created") or []
                if isinstance(created, (str, os.PathLike)):
                    created = [created]
                for value in created:
                    if isinstance(value, dict):
                        file_path = value.get("path")
                        file_root = value.get("directory") or actual_out
                        if file_path:
                            candidate = Path(file_path)
                            if not candidate.is_absolute() and file_root:
                                candidate = Path(file_root) / candidate
                            output_paths.append(str(candidate.resolve()))
                        continue
                    if not isinstance(value, (str, os.PathLike)):
                        continue
                    candidate = Path(value)
                    if not candidate.is_absolute() and actual_out:
                        candidate = Path(actual_out) / candidate
                    output_paths.append(str(candidate.resolve()))
                from agent_b.invocations import stage_signature
                cfg.successful_call_callback({
                    "step_number": st.extra.get("massomics_step_number"),
                    "tool_name": tool_name,
                    "output_dir": actual_out,
                    "execution_signature": stage_signature(st, params, cfg.artifact_manifest),
                    "primary_artifact": structured.get("primary_artifact") or
                                        (structured.get("metrics") or {}).get("primary_artifact"),
                    "contrast_id": structured.get("contrast_id") or params.get("contrast_id") or "",
                    "preprocessing_leakage": structured.get("preprocessing_leakage") or "",
                    "feature_views": ArtifactManifest._extract_feature_views(structured, actual_out or ""),
                    "method_identity": st.extra.get("massomics_tool") or tool_name,
                    "effective_parameters": params,
                    "input_paths": input_paths,
                    "output_paths": list(dict.fromkeys(output_paths)),
                    "metrics": dict(structured.get("metrics") or qc.get("metrics") or {}),
                    "structured": structured,
                })
            stats["success"] = stats.get("success", 0) + 1
            return StageResult(
                stage=st.stage,
                status="success",
                tool_name=tool_name,
                task=st.task,
                output_dir=actual_out or vs.output_dir,
                # FR-2.2 的参数回退（值域/类型）只存在于 vs.warnings；成功路径若丢弃它，
                # "模板把非法值改回默认值"就变成静默改值（run_20260917_144141 的 multiple=1.5
                # 修复后必须能在 run_summary 里看到这次回退）。
                warnings=list(vs.warnings),
                qc=qc,
                metrics=qc.get("metrics", {}),
                structured=structured,
            )

        # 失败 → 纯程序化修正（FR-4.4），LLM 不参与
        error_fingerprint = json.dumps([tool_name, params, qc.get("issues"), structured.get("errors")],
                                       sort_keys=True, ensure_ascii=False, default=str)
        repeated_errors[error_fingerprint] = repeated_errors.get(error_fingerprint, 0) + 1
        # Keep the final attempt's outputs for diagnosis; there is no next
        # invocation whose outputs need a clean directory.
        if attempts >= cfg.max_retries:
            break
        if cfg.successful_call_callback is not None:
            cfg.successful_call_callback({"step_number": st.extra.get("massomics_step_number"),
                "status": "failed", "tool_name": tool_name, "tool_invoked": tool_invoked,
                "error": "; ".join(qc.get("issues") or structured.get("errors") or ["工具执行失败"]),
                "effective_parameters": params})
        fix = apply_retry_fix(qc, params, stage_output_dirs)
        action = fix["action"]
        if action != "no_fix" or cfg.step_decision_callback is not None:
            _clean_failed_output_dir(params.get("output_dir"), cfg.run_output_dir,
                                     stage_output_dirs, attempt_number=attempts)
        params = fix["params"]
        for name, value in params.items():
            if name in current_parameters and name not in {"output_dir", "input_dir", "metadata_csv", "table"}:
                current_parameters[name] = value
        if action == "no_fix":
            if cfg.step_decision_callback is None:
                break
            # The deterministic retry layer has no safe parameter change. Let
            # B observe this tool error on its next action instead of turning
            # a recoverable engineering error into an immediate step failure.

    stats["failed"] = stats.get("failed", 0) + 1
    failed = StageResult(
        stage=st.stage,
        status="failed",
        tool_name=tool_name,
        task=st.task,
        output_dir=vs.output_dir,
        issues=list(last_qc.get("issues", [])) if last_qc else [],
        qc=last_qc,
        structured=structured,
    )
    if cfg.successful_call_callback is not None:
        cfg.successful_call_callback({"step_number": st.extra.get("massomics_step_number"),
            "status": "failed", "tool_name": tool_name,
            "error": "; ".join(failed.issues) or "工具执行失败",
            "tool_invoked": tool_invoked,
            "effective_parameters": params})
    return failed


# ---------------------------------------------------------------- 主循环


async def _execute_with(
    plan_stages: list[Stage],
    cfg: RunConfig,
    call_tool: CallTool,
    llm_fallback: Callable[..., Any] | None,
) -> RunResult:
    reg = get_tool_registry()
    stats: dict[str, Any] = {
        "total_stages": len(plan_stages),
        "success": 0,
        "skipped": 0,
        "failed": 0,
        "llm_fallback_calls": 0,
    }
    fallback_records: list[dict[str, Any]] = []
    trial_controllers: dict[str, TrialController] = {}
    trial_subsets: dict[str, dict[str, Any]] = {}
    trial_results: dict[str, dict[str, Any]] = {}
    trial_started: dict[str, float] = {}
    trial_output_dirs: list[dict[str, Any]] = []
    # Preserve ordinary comparison behavior. Explicit trial comparisons expand into
    # individual calls so the same group controller bounds every MCP invocation.
    expanded_stages: list[Stage] = []
    for original in plan_stages:
        meta = original.extra.get("trial")
        if original.mode == "comparison" and isinstance(meta, dict):
            tools = list(meta.get("candidates") or _extract_all_tools(original.task or "", reg))[:2]
            for candidate in tools:
                expanded_stages.append(replace(
                    original, mode="standard", tool=candidate,
                    extra={**original.extra, "trial": {**meta, "candidates": tools,
                           "group": meta.get("group") or original.stage,
                           "candidate": candidate}},
                ))
        else:
            expanded_stages.append(original)
    plan_stages = expanded_stages

    conv_note = None
    if cfg.allow_input_conversion and not any(
            stage.extra.get("tool_selection_version") for stage in plan_stages):
        plan_stages, conv_note = _ensure_input_conversion(plan_stages, reg)
    if conv_note:
        stats["input_conversion"] = conv_note

    stage_output_dirs: list[dict[str, Any]] = list(cfg.initial_stage_output_dirs)
    results: list[StageResult] = []

    for stage_index, st in enumerate(plan_stages):
        trial_meta = st.extra.get("trial") if isinstance(st.extra, dict) else None
        if isinstance(trial_meta, dict):
            trial_group = str(trial_meta.get("group") or st.stage)
            trial_controllers.setdefault(trial_group, TrialController(
                candidates=list(trial_meta.get("candidates") or [st.tool]),
                budget_seconds=int(trial_meta.get("budget_seconds") or 1800),
                max_candidates=int(trial_meta.get("max_candidates", 2)),
            ))
        if not isinstance(trial_meta, dict) and any(
                isinstance(value, str) and any(
                    value == str(record.get("output_dir") or "") or
                    value.startswith(str(record.get("output_dir") or "") + os.sep)
                    for record in trial_output_dirs if record.get("output_dir"))
                for value in st.parameters.values()):
            results.append(StageResult(stage=st.stage, status="skipped", tool_name=st.tool,
                                       skip_reason="trial outputs cannot be formal downstream inputs"))
            stats["skipped"] += 1
            continue
        # FR-3.5 计划标记跳过
        reason = _skip_reason(st)
        if reason:
            results.append(StageResult(stage=st.stage, status="skipped", skip_reason=reason,
                                       skip_kind="optional_skipped" if st.task.strip() else "input_missing"))
            stats["skipped"] += 1
            continue

        # 回归对比：把计划里的历史运行路径前缀重映射到本次运行目录
        if cfg.path_remap:
            st.parameters = _apply_path_remap(st.parameters, cfg.path_remap)
        if cfg.artifact_manifest is not None:
            try:
                # Resolve declared path references before legacy filesystem
                # validation can relocate them to an unrelated recent stage.
                # Collection matrices remain unmaterialized until B executes.
                st.extra["_logical_parameters"] = st.parameters
                st.parameters = cfg.artifact_manifest.resolve_parameters(st.parameters)
                binding_source = (st.extra.get("module_input_binding") or {}).get("source", "")
                if str(binding_source).startswith("artifact://") and cfg.artifact_manifest.identity(binding_source) is None:
                    raise ValueError(f"逻辑产物尚未生成: {binding_source}")
            except (OSError, ValueError, TypeError) as exc:
                results.append(StageResult(stage=st.stage, status="skipped", tool_name=st.tool,
                                           skip_reason=str(exc), skip_kind="dependency_blocked"))
                stats["skipped"] += 1
                continue
        # FR-2.x M3 程序化校验
        step_root = cfg.run_output_dir
        if isinstance(trial_meta, dict):
            group = re.sub(r"[^A-Za-z0-9_.-]", "_", str(trial_meta.get("group") or st.stage))
            candidate = re.sub(r"[^A-Za-z0-9_.-]", "_", str(trial_meta.get("candidate") or st.tool or "candidate"))
            # Every candidate receives a separate root; no candidate directory is reused by
            # the formal pipeline or by another candidate.
            step_root = os.path.join(cfg.run_output_dir, "trials", group, candidate)
            if trial_meta.get("require_representative_subset"):
                try:
                    if group not in trial_subsets:
                        source = str(st.parameters.get("input_dir") or "")
                        trial_subsets[group] = representative_subset(
                            source, cfg.metadata_csv_path,
                            os.path.join(cfg.run_output_dir, "trials", group, "representative_subset"))
                    st.parameters["input_dir"] = trial_subsets[group]["input_dir"]
                    st.parameters["metadata_csv"] = trial_subsets[group]["metadata_csv"]
                    trial_meta["sampling_audit"] = trial_subsets[group]
                except (OSError, ValueError) as exc:
                    trial_controllers[str(trial_meta.get("group") or st.stage)].status = "blocked"
                    trial_results[str(trial_meta.get("group") or st.stage)] = trial_controllers[
                        str(trial_meta.get("group") or st.stage)].summary()
                    results.append(StageResult(stage=st.stage, status="skipped", tool_name=st.tool,
                                               skip_reason=f"trial_stop: blocked: {exc}"))
                    stats["skipped"] += 1
                    continue
        if st.extra.get("massomics_step_number") is not None and not isinstance(trial_meta, dict):
            from src.output_layout import step_output_root

            step_root = step_output_root(cfg.run_output_dir,
                int(st.extra["massomics_step_number"]), cfg.output_attempt)
        elif cfg.isolate_steps and not isinstance(trial_meta, dict):
            step_id = re.sub(r"[^A-Za-z0-9_.-]", "_", st.stage)
            step_root = os.path.join(step_root, "steps", step_id, f"attempt_{cfg.output_attempt}")
        vs = validate_stage(
            st, registry=reg, stage_output_dirs=stage_output_dirs, run_output_dir=step_root
        )

        # FR-3.3 LLM 兜底（唯一触发场景）
        if vs.needs_llm_fallback:
            if llm_fallback is None:
                results.append(
                    StageResult(
                        stage=st.stage,
                        status="skipped",
                        skip_reason="工具名未解析且无 LLM 兜底可用",
                        warnings=vs.warnings,
                    )
                )
                stats["skipped"] += 1
                continue
            stats["llm_fallback_calls"] = stats.get("llm_fallback_calls", 0) + 1
            fb = llm_fallback(st, stage_output_dirs)
            if inspect.isawaitable(fb):
                fb = await fb
            fb_dict = dict(fb or {})
            # M11 兜底审计记录（T11.5）：工具名 + 参数落盘，供运行总结查证
            fallback_records.append({
                "stage": st.stage,
                "requested_task": (st.task or "")[:200],
                "tool_name": fb_dict.get("tool_name"),
                "parameters": fb_dict.get("parameters"),
            })
            if not fb_dict.get("tool_name"):
                results.append(
                    StageResult(
                        stage=st.stage,
                        status="skipped",
                        skip_reason="LLM 兜底未返回工具名",
                        warnings=vs.warnings,
                    )
                )
                stats["skipped"] += 1
                continue
            st2 = Stage(
                stage=st.stage,
                mode=st.mode,
                task=st.task,
                parameters=fb_dict.get("parameters", {}),
                expected_output=st.expected_output,
                quality_check=st.quality_check,
                tool=fb_dict.get("tool_name"),
            )
            # 兜底结果仍过 M3 程序化校验（FR-3.3）
            vs = validate_stage(
                st2,
                registry=reg,
                stage_output_dirs=stage_output_dirs,
                run_output_dir=cfg.run_output_dir,
            )
            st = st2

        if vs.skipped:
            results.append(
                StageResult(
                    stage=st.stage,
                    status="skipped",
                    skip_reason=vs.skip_reason, skip_kind="input_missing",
                    warnings=vs.warnings,
                )
            )
            stats["skipped"] += 1
            if isinstance(trial_meta, dict):
                trial_controllers[trial_group].record({
                    "candidate": str(trial_meta.get("candidate") or st.tool or ""),
                    "status": "skipped", "reason": vs.skip_reason, "elapsed_seconds": 0,
                })
            continue

        # FR-3.4 comparison 模式：同组多工具依次执行，输出互不覆盖
        if st.mode == "comparison":
            tools = _extract_all_tools(st.task or "", reg)
            for t in tools:
                stt = Stage(
                    stage=f"{st.stage} ({t})",
                    mode=st.mode,
                    task=st.task,
                    parameters=dict(st.parameters),
                    expected_output=st.expected_output,
                    quality_check=st.quality_check,
                    tool=t,
                )
                vst = validate_stage(
                    stt,
                    registry=reg,
                    stage_output_dirs=stage_output_dirs,
                    run_output_dir=cfg.run_output_dir,
                )
                if vst.skipped:
                    results.append(
                        StageResult(
                            stage=stt.stage,
                            status="skipped",
                            skip_reason=vst.skip_reason,
                            warnings=vst.warnings,
                        )
                    )
                    stats["skipped"] += 1
                    continue
                results.append(
                    await _execute_stage(stt, vst, cfg, reg, call_tool, stage_output_dirs, stats)
                )
            continue

        started = time.monotonic() if isinstance(trial_meta, dict) else 0.0
        if isinstance(trial_meta, dict):
            group = str(trial_meta.get("group") or st.stage)
            controller = trial_controllers.setdefault(group, TrialController(
                candidates=list(trial_meta.get("candidates") or [st.tool]),
                budget_seconds=int(trial_meta.get("budget_seconds") or 1800),
                max_candidates=int(trial_meta.get("max_candidates", 2)),
            ))
            trial_started.setdefault(group, started)
            candidate = str(trial_meta.get("candidate") or st.tool or "")
            trial_stage = str(st.extra.get("massomics_stage") or st.stage.split(":", 1)[0])
            if trial_stage not in {"feature_detection", "data_conversion"} or (
                    (controller.budget_seconds != 1800 or controller.max_candidates != 2)
                    and not trial_meta.get("budget_adjustment_reason")):
                controller.status = "blocked"
                trial_results[group] = controller.summary()
                results.append(StageResult(stage=st.stage, status="skipped", tool_name=st.tool,
                                           skip_reason="trial scope or budget adjustment evidence missing"))
                stats["skipped"] += 1
                continue
            remaining = controller.budget_seconds - (started - trial_started[group])
            if controller.status in {"budget_exhausted", "cancelled", "blocked"} or remaining <= 0:
                if remaining <= 0:
                    controller.status = "budget_exhausted"
                trial_results[group] = controller.summary()
                results.append(StageResult(stage=st.stage, status="skipped", tool_name=st.tool,
                                           skip_reason="trial_stop: " + controller.status))
                stats["skipped"] += 1
                continue
            if candidate not in controller.candidates or any(r.get("candidate") == candidate for r in controller.runs):
                results.append(StageResult(stage=st.stage, status="skipped", tool_name=st.tool,
                                           skip_reason="trial candidate excluded or already executed"))
                stats["skipped"] += 1
                continue
            capability = inspect_tool(candidate, parameters=st.parameters)
            if capability.status == "unavailable":
                controller.status = "blocked"
                trial_results[group] = controller.summary()
                results.append(StageResult(stage=st.stage, status="skipped", tool_name=st.tool,
                                           skip_reason="trial_stop: blocked runtime capability: " + "; ".join(capability.reasons)))
                stats["skipped"] += 1
                continue
            trial_cfg = replace(cfg, max_retries=1, artifact_manifest=None)
            try:
                stage_result = await asyncio.wait_for(
                    _execute_stage(st, vs, trial_cfg, reg, call_tool, trial_output_dirs, stats),
                    timeout=remaining,
                )
            except asyncio.TimeoutError:
                if cfg.cancel_tool is not None:
                    try:
                        cancellation = cfg.cancel_tool(st.tool, dict(st.parameters))
                        if inspect.isawaitable(cancellation):
                            await cancellation
                    except Exception as exc:  # cancellation evidence must remain visible
                        controller.status = "blocked"
                        trial_results[group] = controller.summary()
                        stage_result = StageResult(stage=st.stage, status="failed", tool_name=st.tool,
                                                   output_dir=vs.output_dir,
                                                   issues=[f"trial cancellation failed: {exc}"])
                        stats["failed"] += 1
                        results.append(stage_result)
                        continue
                controller.status = "budget_exhausted"
                stage_result = StageResult(stage=st.stage, status="failed", tool_name=st.tool,
                                           output_dir=vs.output_dir, issues=["trial_stop: budget_exhausted"])
                stats["failed"] += 1
            except asyncio.CancelledError:
                controller.status = "cancelled"
                trial_results[group] = controller.summary()
                return RunResult(results=results, stage_output_dirs=stage_output_dirs, stats=stats,
                                 trials=trial_results)
        else:
            pending = plan_stages[stage_index:]
            finished = {r.stage for r in results if r.status != "route_changed"}
            prior = plan_stages[:stage_index]
            st.extra["_pending_steps"] = sorted(
                {s.extra["massomics_step_number"] for s in pending if s.extra.get("massomics_step_number") is not None}
                - {s.extra.get("massomics_step_number") for s in prior
                   if s.stage in finished})
            st.extra["_finished_stage_labels"] = sorted(finished)
            stage_result = await _execute_stage(st, vs, cfg, reg, call_tool, stage_output_dirs, stats)
        if stage_result.status == "route_changed":
            if _route_change_limit_reached(stats):
                stats["failed"] = stats.get("failed", 0) + 1
                stage_result.status = "failed"
                stage_result.issues.append(
                    f"B 路线变更已达到单次运行上限 {MAX_ROUTE_CHANGES}，拒绝继续修改路线"
                )
                results.append(stage_result)
                continue
            change = (stage_result.structured or {}).get("route_change") or {}
            inserted = change.get("inserted_step") if isinstance(change, dict) else None
            rebuilt = change.pop("pending_stages", None)
            if rebuilt is not None:
                remaining = [item for item in plan_stages[stage_index:]
                             if item.extra.get("massomics_step_number") not in st.extra["_pending_steps"]]
                plan_stages[stage_index + 1:] = [*remaining, *rebuilt]
                stats["route_changes"] = stats.get("route_changes", 0) + 1
                results.append(stage_result)
            elif isinstance(inserted, dict):
                try:
                    replay = replace(st, extra={**st.extra, "_b_route_replay": True})
                    plan_stages[stage_index + 1:stage_index + 1] = [
                        _stage_from_route_edit(inserted, st), replay]
                    stats["route_changes"] = stats.get("route_changes", 0) + 1
                except (TypeError, ValueError) as exc:
                    stats["failed"] = stats.get("failed", 0) + 1
                    stage_result.status = "failed"
                    stage_result.issues.append(f"B 路线变更无法执行: {exc}")
                    results.append(stage_result)
            elif isinstance(change, dict) and change.get("action") == "switch_tool":
                replacement = str(change.get("tool_name") or "").strip()
                if not replacement:
                    stage_result.status = "failed"
                    stage_result.issues.append("B 路线变更缺少替换工具名")
                    stats["failed"] = stats.get("failed", 0) + 1
                    results.append(stage_result)
                    continue
                target_info = reg.get(replacement)
                if target_info is None:
                    stage_result.status = "failed"
                    stage_result.issues.append(f"B 选择的替代工具未注册: {replacement}")
                    stats["failed"] = stats.get("failed", 0) + 1
                    results.append(stage_result)
                    continue
                allowed = set((target_info.get("params") or {}).keys())
                clean_parameters = {key: value for key, value in (st.parameters or {}).items()
                                    if key in allowed and key != "parameters"}
                clean_parameters.update((st.extra.get("alternative_tool_parameters") or {}).get(replacement) or {})
                requested_parameters = change.get("parameters") or {}
                if isinstance(requested_parameters, dict):
                    clean_parameters = merge_parameters(clean_parameters, requested_parameters)
                step_number = st.extra.get("massomics_step_number")
                stage_name = str(st.extra.get("massomics_stage") or st.stage.split(":", 1)[0])
                switched_stage = f"{stage_name}:{step_number}:{replacement}" if step_number is not None else st.stage
                attempted_tools = set(map(str, st.extra.get("attempted_tool_names") or []))
                attempted_tools.update(map(str, (stage_result.structured or {}).get("attempted_tool_names") or []))
                attempted_tools.discard("")
                from src.tool_catalog import CATALOG_ENTRIES

                replacement_entry = next((entry for entry in CATALOG_ENTRIES
                                          if replacement in entry.get("mcp_tools", [])), None)
                step_tools = list(dict.fromkeys(
                    replacement if name == st.tool else name for name in st.extra.get("step_tools") or [st.tool]))
                extra = {**st.extra, "step_tools": step_tools}
                if extra.get("module_input_binding"):
                    extra["module_input_binding"] = {**extra["module_input_binding"], "tool_name": replacement,
                                                     "requires_rows": "rows" in target_info.get("required", [])}
                switched = replace(st, stage=switched_stage, tool=replacement,
                                   task=f"Use {replacement} for {stage_name}",
                                   parameters=clean_parameters,
                                   extra={**extra, "massomics_tool": replacement,
                                          "pending_dispatch": bool((replacement_entry or {}).get(
                                              "dispatch", {}).get("selector_parameters")),
                                          "attempted_tool_names": sorted(attempted_tools),
                                          "resume_error": str(change.get("reason") or ""),
                                          "module_method": bool(replacement_entry and
                                              replacement_entry.get("entry_kind") == "module_method"),
                                          "_b_route_replay": False})
                plan_stages.insert(stage_index + 1, switched)
                stats["route_changes"] = stats.get("route_changes", 0) + 1
            elif isinstance(change, dict) and change.get("action") == "reorder_steps":
                try:
                    order = [int(item) for item in (change.get("order") or [])]
                    requested_reason = str(change.get("reason") or "").strip()
                    if not requested_reason or len(order) != len(set(order)):
                        raise ValueError("重排步骤必须包含原因且步骤编号不能重复")
                except (TypeError, ValueError) as exc:
                    stage_result.status = "failed"
                    stage_result.issues.append(f"B 路线重排无效: {exc}")
                    stats["failed"] = stats.get("failed", 0) + 1
                    results.append(stage_result)
                    continue
                pending = [st, *plan_stages[stage_index + 1:]]
                indexed = [(index, item) for index, item in enumerate(pending)
                           if item.extra.get("massomics_step_number") is not None]
                by_number = {}
                for _, item in indexed:
                    by_number.setdefault(int(item.extra["massomics_step_number"]), []).append(item)
                if not set(by_number).issubset(set(order)):
                    stage_result.status = "failed"
                    stage_result.issues.append("B 路线重排必须包含全部待执行步骤且不能重复")
                    stats["failed"] = stats.get("failed", 0) + 1
                    results.append(stage_result)
                    continue
                ordered_indexes = {index for index, _item in indexed}
                reordered = [replace(item, extra={**item.extra, "_b_route_replay": False})
                             for number in order for item in by_number.get(number, [])]
                remainder = [item for index, item in enumerate(pending) if index not in ordered_indexes]
                plan_stages[stage_index + 1:] = reordered + remainder
                stats["route_changes"] = stats.get("route_changes", 0) + 1
                results.append(stage_result)
            else:
                stats["failed"] = stats.get("failed", 0) + 1
                stage_result.status = "failed"
                stage_result.issues.append("B 路线变更没有可执行操作")
                results.append(stage_result)
            continue

        results.append(stage_result)

        if isinstance(trial_meta, dict):
            group = str(trial_meta.get("group") or st.stage)
            controller = trial_controllers[group]
            candidate = str(trial_meta.get("candidate") or stage_result.tool_name or st.tool or "")
            # A chooses after observing trial diagnostics; a pre-run hint is
            # not a completed scientific comparison.
            selected_hint = None
            record = {
                "candidate": candidate,
                "elapsed_seconds": max(0, int(time.monotonic() - started)),
                "selected": bool(selected_hint and str(selected_hint) == candidate),
                "output_dir": stage_result.output_dir,
                "tool_name": stage_result.tool_name,
                "structured": stage_result.structured or {},
                "manifest": {
                    "candidate": candidate,
                    "output_dir": stage_result.output_dir,
                    "files": (stage_result.structured or {}).get("files_created", []),
                },
                "status": stage_result.status,
                "metrics": stage_result.metrics,
                "sampling_audit": trial_meta.get("sampling_audit", {"status": "unavailable"}),
                "quality_facts": collect_trial_quality(
                    str(stage_result.output_dir or ""),
                    metadata_path=str(st.parameters.get("metadata_csv") or cfg.metadata_csv_path),
                    input_dir=str(trial_meta.get("input_dir") or ""),
                ) if stage_result.status == "success" and stage_result.output_dir else {},
            }
            if controller.status == "budget_exhausted":
                record["output_isolated"] = True
                record["formal_input_bound"] = False
                controller.runs.append(record)
            else:
                controller.record(record)
            trial_results[group] = controller.summary()
            next_meta = None
            if stage_index + 1 < len(plan_stages):
                nxt = plan_stages[stage_index + 1]
                next_meta = nxt.extra.get("trial") if isinstance(nxt.extra, dict) else None
            if not isinstance(next_meta, dict) or str(next_meta.get("group") or nxt.stage) != group:
                if controller.status not in {"budget_exhausted", "cancelled", "blocked"}:
                    controller.finalize(selected=str(selected_hint) if selected_hint else None)
                trial_results[group] = controller.summary()

    for group, controller in trial_controllers.items():
        if controller.status == "pending":
            controller.finalize()
        trial_results[group] = controller.summary()

    # FR-7.2 中止判定：尝试执行但无任何成功阶段
    aborted = stats["success"] == 0 and stats["failed"] > 0
    abort_reason = "所有执行阶段均失败，管线中止（FR-7.2）" if aborted else None

    for result in results:
        if result.status == "skipped" and not result.skip_kind:
            result.skip_kind = "dependency_blocked"
    run = RunResult(
        results=results,
        stage_output_dirs=stage_output_dirs,
        stats=stats,
        aborted=aborted,
        abort_reason=abort_reason,
        llm_fallback_records=fallback_records,
        artifact_manifest=cfg.artifact_manifest.to_dict() if cfg.artifact_manifest else None,
        trials=trial_results,
    )
    run.stats["execution_status"] = execution_status(run)
    return run


async def execute_plan(
    stages: Sequence[Stage | dict[str, Any]],
    *,
    config: RunConfig | None = None,
    call_tool: CallTool | None = None,
    llm_fallback: Callable[..., Any] | None = None,
) -> RunResult:
    """M4 执行核心统一入口（FR-3.7）。

    Args:
        stages: M2 统一阶段列表（Stage 或 plan JSON dict）；
        config: 运行配置（run 目录 / metadata / 重试次数 / 路径重映射）；
        call_tool: MCP 调用可调用对象（async (name, args) -> 工具返回）；
            None 时自行打开 MCP stdio 会话（独立入口场景）；
        llm_fallback: 工具名兜底（唯一 LLM 触发点）；None 时无法解析工具名的
            阶段直接跳过并记录。

    Returns:
        RunResult：每阶段结果 + 跨阶段锚定表 + 统计 + 是否中止。
    """
    cfg = config or RunConfig()
    if not stages:
        raise ValueError("方案为空：没有可执行的阶段（FR-7.2）")

    plan_stages: list[Stage] = []
    for s in stages:
        if isinstance(s, Stage):
            plan_stages.append(s)
        else:
            plan_stages.append(Stage.from_dict(s))

    if call_tool is not None:
        return await _execute_with(plan_stages, cfg, call_tool, llm_fallback)

    # 独立入口场景：自行打开 MCP 客户端会话
    from mcp import ClientSession, StdioServerParameters, stdio_client
    from src.tool_registry import assert_runtime_unchanged, assert_session_registry

    assert_runtime_unchanged()
    from src.platform_utils import mcp_stdio_parameters

    params = StdioServerParameters(**mcp_stdio_parameters(agent_label="execution"))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await assert_session_registry(session)
            async def _call(name: str, args: dict[str, Any]) -> Any:
                assert_runtime_unchanged()
                if any(stage.extra.get("trial") and stage.tool == name for stage in plan_stages):
                    from src.trial_process import isolated_tool_call
                    return await isolated_tool_call(name, args)
                return await _call_mcp_with_timeout(session.call_tool, name, args)

            return await _execute_with(plan_stages, cfg, _call, llm_fallback)
