"""Agent B 执行器。按计划解析输入、调用工具、质检并记录实际结果。

失败时隔离本次输出，按重试上限和质检结果处理。Agent B 可根据失败证据
调整科学参数或在合法来源中选择输入，路径与分组由执行器托管。
"""

from __future__ import annotations

import asyncio
import errno
import json
import math
import os
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from agent_b.decision_agent import merge_parameters
from agent_b.invocations import check_model_audit, retain_verified_models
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
from src.artifact_manifest import ARTIFACT_URI_PREFIX, ArtifactManifest, missing_step_artifacts
from src.plan_parser import Stage
from src.runtime_identity import RuntimeCapabilityError, assert_runtime_unchanged, pinned_runtime, verify_server_version
from src.module_handoff import (
    materialize_module_input, normalize_callable_result, prepare_module_outputs,
    bound_input_paths, producer_errors, snapshot_output_files,
)
from src.plan_validation import ValidatedStage, require_tool, input_path_issue, validate_stage
from src.quality_engine import run_quality_checks
from src.table_contracts import RetentionTimeUnitConflict
from src.tool_registry import get_tool_registry

# 装配层不做值域归一化的参数：执行器托管/路径类，由 prepare_tool_args 负责重写
_DOMAIN_NORMALIZE_SKIP = {"input_dir", "output_dir", "metadata_csv"}

CallTool = Callable[[str, dict[str, Any]], Awaitable[Any]]


@dataclass
class RunConfig:
    """执行配置：独立入口与主流程共用。"""

    run_output_dir: str = ""
    metadata_csv_path: str = ""
    max_retries: int = 3
    artifact_manifest: ArtifactManifest | None = None
    output_attempt: int = 1
    successful_call_callback: Callable[[dict[str, Any]], None] | None = None
    step_decision_callback: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    accepted_switch_callback: Callable[[dict[str, Any]], Stage | None] | None = None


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
    structured: dict[str, Any] | None = None
    reused: bool = False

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
    artifact_manifest: dict[str, Any] | None = None
    final_stages: list[Stage] = field(default_factory=list)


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


def _assemble_parameters(
    tool_name: str,
    params: dict[str, Any],
    reg: dict[str, Any],
    metadata_csv_path: str,
) -> dict[str, Any]:
    """只规范已有值并绑定托管元数据。"""
    out = dict(params)
    for name in list(out.keys()):
        if name in _DOMAIN_NORMALIZE_SKIP:
            continue
        out[name] = normalize_param(tool_name, name, out[name])
    schema = reg.get(tool_name, {}).get("params", {})
    if "metadata_csv" in schema and metadata_csv_path and not out.get("metadata_csv"):
        if os.path.isfile(metadata_csv_path):
            out["metadata_csv"] = metadata_csv_path
        elif os.path.isdir(metadata_csv_path):
            print(f"  [警告] metadata_csv 不是文件，已跳过注入: {metadata_csv_path}")
        else:
            raise ValueError(f"指定的 metadata_csv 不是有效文件: {metadata_csv_path}")
    return out


# ---------------------------------------------------------------- 结果解析


def _truncate_error_message(message: str, limit: int = 2000) -> str:
    """保留错误头部来源说明与尾部关键异常，避免启动提示挤掉真正原因。"""
    if len(message) <= limit:
        return message
    marker = "\n...[中间内容已省略]...\n"
    head_len = min(450, limit // 3)
    tail_len = max(200, limit - head_len - len(marker))
    if head_len + len(marker) + tail_len > limit:
        head_len = max(0, limit - len(marker) - tail_len)
    return message[:head_len] + marker + message[-tail_len:]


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

    message = result_text.strip() or "工具返回空结果"
    raise ValueError(f"工具未返回 JSON 对象: {_truncate_error_message(message, 2000)}")


# ---------------------------------------------------------------- 清理


def _clean_failed_output_dir(
    output_dir: Any,
    run_output_dir: str,
    stage_output_dirs: list[dict[str, Any]],
    *,
    attempt_number: int = 1,
) -> None:
    """Isolate a failed invocation's files, including the last attempt."""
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
    out_real = Path(out_abs).resolve()
    if any(out_real.is_relative_to(path) or Path(path).is_relative_to(out_real) for path in known):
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
    record = Path(archived, "attempt.json")
    suffix = 0
    while os.path.lexists(record):
        suffix += 1
        record = Path(archived, f"attempt_{suffix}.json")
    with record.open("x", encoding="utf-8") as stream:
        json.dump({
            "run_dir": run_abs, "source": out_abs, "destination": archived,
            "attempt": int(attempt_number), "archive_number": archive_number,
        }, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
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
    if has_binding and entry and entry["primary_input"]["parameter"] == "table":
        protected.update(MATRIX_DERIVED_PARAMETERS)
    for name in protected & overrides.keys():
        if name not in base or overrides[name] != base[name]:
            return f"B cannot replace executor-owned parameter {name!r}"
    nested = overrides.get("parameters")
    if "parameters" in overrides and not isinstance(nested, dict):
        return "parameters must be an object"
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
                                registry: dict[str, Any], input_sources=None, matrix_input=None) -> dict[str, Any]:
    from src.tool_catalog import CATALOG_ENTRIES

    entry = next((item for item in CATALOG_ENTRIES if tool_name in item["mcp_tools"]), {})
    source_paths = []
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
        target = dict(params.get(outer) or {}) if separator else params
        key = field if separator else outer
        if key in target and (type(target[key]) is not type(value) or target[key] != value):
            raise _RecoverablePreparationError(
                f"下游产物要求 {path}={value!r}，与已选值 {target[key]!r} 冲突，请重新选择参数或工具")
        target[key] = value
        if separator:
            params[outer] = target
    if vs.output_dir:
        params["output_dir"] = vs.output_dir
    binding = st.extra.get("module_input_binding")
    files = st.extra.get("external_files") or {}
    selected_files = {}
    paired_table = None
    if files or st.extra.get("ambiguous_inputs") or st.extra.get("pending_dispatch") or input_sources:
        from src.module_handoff import input_candidates, check_input_sources, selected_input_files

        try:
            choices = input_candidates(entry, params, st.extra, cfg.artifact_manifest)
            input_sources = {} if input_sources is None else input_sources
            check_input_sources(choices, input_sources)
            input_sources, selected_files = selected_input_files(choices, input_sources or {}, cfg.artifact_manifest)
            paired_table = selected_files.pop("paired_table", None)
        except ValueError as exc:
            raise _RecoverablePreparationError(str(exc)) from exc
        if not st.extra.get("pending_dispatch"):
            session = {**files, **st.extra.get("optional_files", {})}
            for name, ref in (input_sources or {}).items():
                ref = selected_files.get(name) or session.get(ref, ref)
                if binding and name == binding["parameter"]:
                    binding = {**binding, "source": ref}
                elif name.startswith("parameters."):
                    params["parameters"] = {**(params.get("parameters") or {}), name.split(".", 1)[1]: ref}
                else:
                    params[name] = ref
            unused = {item.get("producer_reference", item["reference"]) for rows in choices.values()
                      for item in rows if item["reference"].startswith(ARTIFACT_URI_PREFIX)}
            unused.difference_update((input_sources or {}).values())
            unused.difference_update(v for v in [*params.values(), *(params.get("parameters") or {}).values()]
                                     if isinstance(v, str))
            if unused:
                vs.warnings.append(f"当前工具未消费顺序依赖 {sorted(unused)}")
    if st.extra.get("pending_dispatch"):
        from src.module_handoff import bind_dispatch_inputs
        from src.tool_catalog import dispatch_selection_error

        if error := dispatch_selection_error(entry, params):
            raise _RecoverablePreparationError(error)
        try:
            params = bind_dispatch_inputs(entry, params, st.extra.get("dependency_sources", []),
                                          cfg.artifact_manifest, cfg.metadata_csv_path,
                                          (registry.get(tool_name) or {}).get("params", {}),
                                          order_only=set(st.extra.get("dependency_artifacts", []))
                                          - set(st.extra.get("explicit_sources", [])), warnings=vs.warnings,
                                          input_sources=input_sources, external_files=files,
                                          optional_files=st.extra.get("optional_files"), selected_files=selected_files)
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
        if binding and binding.get("parameter") == "table":
            managed.add("view")  # Verified against actual matrix provenance below.
        required_missing = [name for name in info.get("required", [])
                            if name not in params and name not in managed
                            and "default" not in (info.get("params") or {}).get(name, {})]
        if required_missing:
            raise _RecoverablePreparationError(
                f"missing scientific parameters for {tool_name}: {sorted(required_missing)}")
    if binding:
        from src.module_handoff import GroupSelectionError, ViewSelectionError

        try:
            params = materialize_module_input(
                dict(binding), params, manifest=cfg.artifact_manifest, matrix_input=matrix_input,
                metadata_path=cfg.metadata_csv_path, source_paths=source_paths,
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
            # 监督子任务使用筛选后的副本，核对登记时必须使用制作副本前的原路径。
            original = st.extra.get("_bound_artifact_paths")
            if original:
                from src.module_handoff import defer_file_selection
                resolved = cfg.artifact_manifest.resolve_parameters(defer_file_selection(st, cfg.artifact_manifest))
                current = bound_input_paths(tool_name, resolved)
                for name, path in original.items():
                    if current.get(name) != path:
                        raise ValueError(f"输入 {name} 的原绑定已变化: {path}")
            params = cfg.artifact_manifest.resolve_parameters(params)
            if params.get("input_dir"):
                cfg.artifact_manifest.verify_preprocessed_input(params["input_dir"])
        except ValueError as exc:
            raise _RecoverablePreparationError(str(exc)) from exc
    try:
        bound = bound_input_paths(tool_name, params, include_resources=True)
    except ValueError as exc:
        raise _RecoverablePreparationError(str(exc)) from exc
    source_paths.extend(bound.values())
    if paired_table:
        source_paths.append(paired_table)
    if issue := input_path_issue(bound):
        raise _RecoverablePreparationError(issue)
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
    try:
        params = prepare_tool_args(tool_name, params, run_output_dir=cfg.run_output_dir,
                                   matrix_input=matrix_input, metadata_path=cfg.metadata_csv_path,
                                   manifest=cfg.artifact_manifest, paired_table=paired_table)
        if matrix_input is not None and "view" in schema and params.get("input_dir"):
            from src.measurement_provenance import load_table_views
            selected = [v for v in load_table_views(params["input_dir"])
                        if v["kind"] in {"preprocessing_linear", "preprocessing_model"}]
            if len(selected) == 1:
                item = selected[0]
                matrix_input.update(path=item["path"], source_path=item.get("source_path"),
                                    sha256=item.get("sha256"), kind=item["kind"], view_id=item.get("view_id"))
    except ValueError as exc:
        raise _RecoverablePreparationError(str(exc)) from exc
    if matrix_input and matrix_input.get("source_path"):
        source_paths.append(matrix_input["source_path"])
    st.extra["_source_paths"] = list(dict.fromkeys(map(str, source_paths)))
    try:
        params = prepare_module_outputs(tool_name, params, schema)
    except ValueError as exc:
        raise _RecoverablePreparationError(str(exc)) from exc
    if bool(st.extra.get("module_method")) and params.get("output_dir"):
        params["output_dir"] = os.path.abspath(params["output_dir"])
    return params


# ---------------------------------------------------------------- 单阶段执行


def _scientific_skip(st, tool_name, cfg, stats, reason, parameters):
    stats["skipped"] = stats.get("skipped", 0) + 1
    if cfg.successful_call_callback is not None:
        facts = {"step_number": st.extra.get("massomics_step_number"),
                 "status": "scientific_infeasible", "tool_name": tool_name, "error": reason,
                 "skip_reason": reason, "scientific_infeasible": True, "effective_parameters": parameters}
        for row in st.extra.get("pending_invocations") or [{}]:
            cfg.successful_call_callback({**facts, **row})
    return StageResult(stage=st.stage, status="skipped", tool_name=tool_name,
                       task=st.task, skip_reason=reason, skip_kind="scientific_infeasible")


async def _execute_supervised_invocations(st, vs, cfg, reg, call_tool, stage_output_dirs, stats, parameters,
                                          rows, matrix_input,
                                          *, rerun_contrast_ids=None, resume_reason=""):
    from copy import deepcopy
    from dataclasses import replace
    from agent_b.invocations import (
        invalidate_comparison, model_aliases, register_model,
        restore_model, stage_signature,
    )
    from src.module_handoff import GroupSelectionError

    number = st.extra.get("massomics_step_number", 0)
    expected = [row["invocation_key"] for row in rows]
    selected_rows = [row for row in rows if row["tool_name"] == vs.tool_name]
    receipts = dict(st.extra.get("resume_invocations") or {})
    verified = set(st.extra.get("verified_invocations", []))
    active_verified = {row["contrast_id"]: row["invocation_key"]
                       for row in selected_rows if row["invocation_key"] in verified}
    requested = set(rerun_contrast_ids or [])
    if requested - active_verified.keys() or (requested and not resume_reason.strip()):
        raise GroupSelectionError("只能重跑当前比较范围内已核验的比较组，且须提供理由")
    rerun = [key for contrast, key in active_verified.items() if contrast in requested]
    retained = [key for contrast, key in active_verified.items() if contrast not in requested]
    if cfg.successful_call_callback is not None:
        facts = {"step_number": number, "expected_invocations": expected,
                 "supervised_scope": st.extra.get("supervised_scope")}
        if active_verified and rerun_contrast_ids is not None:
            facts["resume_decision"] = {"tool_name": vs.tool_name, "reason": resume_reason,
                                        "rerun_invocation_keys": rerun,
                                        "reused_invocation_keys": retained}
        cfg.successful_call_callback(facts)
    retain_verified_models(st, cfg.artifact_manifest, retained)
    for key in rerun:
        receipts[key] = invalidate_comparison(receipts[key], resume_reason)
    outputs = []
    from agent_b.group_review import reviewed_invocations
    for index, row in enumerate(reviewed_invocations(st, cfg, selected_rows, expected)):
        child_parameters = deepcopy(parameters)
        inner = dict(child_parameters.get("parameters") or {})
        child_parameters["parameters"] = inner
        inner["contrast_id"] = row["contrast_id"]
        if row.get("group_mapping"):
            inner["group_mapping"] = row["group_mapping"]
        if row["pairwise"]:
            inner["comparison_groups"] = row["groups"]
        child_root = Path(vs.output_dir or parameters["output_dir"]) / row["contrast_id"]
        child_parameters["output_dir"] = str(child_root)
        aliases = model_aliases(st, row)
        previous = receipts.get(row["invocation_key"], {})
        if row["invocation_key"] in retained or (previous and restore_model(
                st, row, previous, cfg.artifact_manifest, cfg.run_output_dir, effective=child_parameters)):
            if row["invocation_key"] not in retained:
                retained.append(row["invocation_key"])
            outputs.append(StageResult(stage=st.stage, status="success", tool_name=vs.tool_name,
                                       output_dir=previous["output_dir"], structured=previous.get("structured")))
            continue
        child = deepcopy(st)
        child.extra.update(supervised_invocation=row["contrast_id"], publish_artifacts=aliases)
        child.parameters = child_parameters
        child_vs = replace(vs, parameters=child_parameters, output_dir=str(child_root))

        saved = {}

        def record(facts, invocation=row):
            if cfg.successful_call_callback is not None:
                if "source_paths" in facts:
                    facts["source_paths"] = st.extra.get("_source_paths", facts["source_paths"])
                if matrix_input and facts.get("matrix_input"):
                    # The child reads a filtered copy. Preserve the original input and exclusions.
                    facts["matrix_input"] = {**facts["matrix_input"], **matrix_input}
                saved.clear()
                saved.update({**facts, **invocation, "step_number": number,
                    "status": facts.get("status", "success"), "execution_signature": stage_signature(
                        st, facts.get("effective_parameters") or child_parameters, cfg.artifact_manifest),
                    "model_identity": facts.get("method_identity") or invocation["tool_name"],
                    "output_dir": (facts.get("effective_parameters") or {}).get("output_dir", str(child_root)),
                    "expected_invocations": expected})
                cfg.successful_call_callback(dict(saved))

        # 有 B 时重试预算归父步骤，子任务不再额外重复三次。
        child_cfg = replace(cfg, step_decision_callback=None, successful_call_callback=record,
                            max_retries=1 if cfg.step_decision_callback else cfg.max_retries)
        outcome = await _execute_stage(child, child_vs, child_cfg, reg, call_tool, stage_output_dirs, stats)
        if outcome.status != "success":
            pending = [item for item in selected_rows[index:] if item["invocation_key"] not in retained]
            st.extra.update(resume_invocations=receipts, verified_invocations=retained,
                            pending_invocations=pending, pending_comparisons=[
                                {"groups": item["groups"], "contrast_id": item["contrast_id"]} for item in pending])
            return outcome
        register_model(st, row, outcome.output_dir, cfg.artifact_manifest)
        receipts[row["invocation_key"]] = saved or {
            "output_dir": outcome.output_dir, "structured": outcome.structured,
            "effective_parameters": child_parameters, **row}
        retained.append(row["invocation_key"])
        outputs.append(outcome)
    return StageResult(stage=st.stage, status="success", tool_name=vs.tool_name,
        output_dir=outputs[-1].output_dir, structured={"success": True,
        "invocations": [outcome.to_dict() for outcome in outputs],
        "files_created": [path for outcome in outputs for path in (outcome.structured or {}).get("files_created", [])]})


def _failure_key(parameters, input_sources, qc):
    """只比较本步相邻两次决策，排除执行器装载的表格和样本数据。"""
    options = {k: v for k, v in parameters.items()
               if k not in {"table", "data", "rows", "candidates", "feature_ids", "sample_ids", "output_dir"}}
    return options, input_sources, qc.get("issues")


def _validate_result_fields(structured, output_dir):
    """在质检和发布前核对共用字段，避免摘要阶段才发现返回值不完整。"""
    for field in ("summary_contents", "metrics"):
        if not isinstance(structured.get(field, {}), dict):
            raise ValueError(f"{field} 应为对象")
    for field in ("errors", "warnings"):
        values = structured.get(field, [])
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError(f"{field} 应为文本列表")
    files = structured.get("files_created", [])
    if not isinstance(files, list):
        raise ValueError("files_created 应为文件列表")
    for index, item in enumerate(files):
        if isinstance(item, str) and Path(item).is_absolute():
            # 独立调用也允许直接返回文件绝对路径，按实际文件补齐质检信息。
            path = Path(ArtifactManifest._extract_files({"files_created": [item]}, output_dir)[0])
            files[index] = {"directory": str(path.parent), "path": path.name, "size_bytes": path.stat().st_size}
        elif not isinstance(item, dict) or not item.get("path"):
            raise ValueError(f"files_created[{index}] 缺少文件路径")


def _check_result(st, tool_name, params, result, output_dir, before):
    payload, mcp_error = _parse_tool_result(result, tool_name)
    if payload.get("execution_kind") == "python_callable" and type(payload.get("success", True)) is not bool:
        raise ValueError("工具返回的 success 必须是布尔值")
    structured = normalize_callable_result(payload, output_dir=output_dir, before=before)
    _validate_result_fields(structured, output_dir)
    result = payload.get("producer_result", payload.get("result"))
    producer = result if isinstance(result, dict) else payload
    if structured.get("success") is True and payload.get("execution_kind") != "python_callable":
        errors = producer_errors(payload) + producer_errors(result)
        if errors:
            structured = {**structured, "success": False, "errors": errors}
    if structured.get("success") is True and not mcp_error:
        if contrast := st.extra.get("supervised_invocation"):
            check_model_audit(output_dir, contrast)
        if st.extra.get("required_output_options"):
            from src.artifact_manifest import is_valid_mgf

            files = ArtifactManifest._extract_files(structured, output_dir)
            if not any(path.lower().endswith(".mgf") and is_valid_mgf(path) for path in files):
                raise ValueError("下游需要 MGF，生产者未发布合法谱图，请检查输入和导出参数或说明科学限制")
    qc = run_quality_checks(structured, quality_check_text=st.quality_check,
                            params=params, mcp_is_error=mcp_error)
    qc["tool_name"] = tool_name
    if (not mcp_error and producer.get("status") == "not_applicable"
            and (not structured.get("files_created") or all(qc["rule_hits"][rule] for rule in ("R2", "R3")))):
        failure = producer.get("failure")
        reason = failure.get("reason") if isinstance(failure, dict) else producer.get("reason")
        issue = f"当前方法不适用（not_applicable）：{reason or '未提供具体原因'}。请选择其他合法方法或申请修订计划。"
        qc.update(passed=False, failure_kind="not_applicable", issues=[issue], retry={"action": "no_fix"})
    if (not mcp_error and tool_name.startswith("pre_statistics_")
            and producer.get("status") in {"blocked", "not_applicable"} and producer.get("failure")):
        failure = producer["failure"]
        qc.update(passed=False, issues=[failure["reason"]], failure_kind="input_not_satisfied",
                  retry={"action": "no_fix"})
        if producer.get("recipe") == "qc_rlsc_v1" and failure["step"] == 3:
            audit = producer["steps"][2]["audit"]
            qc["failure_kind"] = "method_review" if audit.get("qc_validation") else "method_prerequisite"
            qc["method_evidence"] = {k: audit[k] for k in ("qc_summary", "qc_validation", "qc_warning",
                                      "qc_state_counts", "qc_statistical_imputations", "order_source") if k in audit}
    return structured, qc


def _publish_success(st, vs, cfg, tool_name, params, inputs, call_paths, matrix_input,
                     structured, qc, stage_output_dirs):
    """产物通过校验且回执保存成功，才对后续步骤可见。"""
    output = str(params.get("output_dir") or vs.output_dir or "")
    metrics = {**(structured.get("metrics") or {}), **(qc.get("metrics") or {})}
    warnings = list(dict.fromkeys([*vs.warnings, *(structured.get("warnings") or [])]))
    contrast = structured.get("contrast_id") or params.get("contrast_id") or ""
    leakage = structured.get("preprocessing_leakage") or ""
    modules = {key: str(st.extra[key]) for key in ("module", "submodule") if st.extra.get(key)}

    def save_receipt():
        if cfg.successful_call_callback is None:
            return
        from agent_b.invocations import stage_signature

        paths = [str(Path(output).resolve())] if output else []
        paths.extend(ArtifactManifest._extract_files(structured, output))
        cfg.successful_call_callback({
            "step_number": st.extra.get("massomics_step_number"), "tool_name": tool_name,
            "output_dir": output, "output_paths": list(dict.fromkeys(paths)),
            "execution_signature": stage_signature(st, params, cfg.artifact_manifest),
            "primary_artifact": structured.get("primary_artifact") or metrics.get("primary_artifact"),
            "contrast_id": contrast, "preprocessing_leakage": leakage,
            "feature_views": ArtifactManifest._extract_feature_views(structured, output),
            "method_identity": st.extra.get("massomics_tool") or tool_name,
            "effective_parameters": params, **call_paths,
            **({"matrix_input": matrix_input} if matrix_input else {}),
            "metrics": metrics, "structured": structured, "warnings": warnings,
            "total_files": structured.get("total_files"),
            "qc": {k: qc[k] for k in ("passed", "rule_hits", "threshold_source", "issues", "metrics") if k in qc},
        })

    if cfg.artifact_manifest is None:
        save_receipt()
    else:
        cfg.artifact_manifest.publish(
            list(st.extra.get("publish_artifacts") or []), producer_stage=st.stage,
            tool_name=tool_name, output_dir=output, structured=structured, parameters=params,
            **modules, contrast_id=str(st.extra.get("supervised_invocation") or contrast),
            preprocessing_leakage=str(leakage), before_publish=save_receipt)
    if output:
        stage_output_dirs.append({"stage": st.stage, "tool": tool_name, "output_dir": output,
                                  "inputs": inputs, **modules})
    return StageResult(stage=st.stage, status="success", tool_name=tool_name, task=st.task,
                       output_dir=output or None, warnings=warnings, qc=qc, metrics=metrics, structured=structured)


_MISSING_COMPOUND_ID_MARKERS = (
    "缺少 kegg_id",
    "没有有效 KEGG 映射",
    "没有有效 kegg_id",
    "缺少 hmdb_id",
    "缺少 compound",
)


def _unbound_annotation_candidates_hint(
    stage: Stage,
    params: dict[str, Any],
    selected_sources: dict[str, str] | None,
    manifest: Any,
    issues: Sequence[str],
) -> str:
    joined = " ".join(str(item) for item in issues)
    if not any(marker in joined for marker in _MISSING_COMPOUND_ID_MARKERS):
        return ""
    port = "parameters.annotation_candidates_dir"
    if (selected_sources or {}).get(port):
        return ""
    nested = params.get("parameters")
    if isinstance(nested, dict) and nested.get("annotation_candidates_dir"):
        return ""
    rows: list[dict[str, Any]] = []
    if manifest is not None:
        try:
            from src.module_handoff import input_source_choices
            choices = input_source_choices(stage, params, manifest)
            rows = list(choices.get(port) or [])
        except Exception:
            rows = []
    if not rows:
        rows = list((stage.extra.get("ambiguous_inputs") or {}).get(port) or [])
    refs = list(dict.fromkeys(str(r["reference"]) for r in rows if isinstance(r, dict) and r.get("reference")))
    if not refs:
        return ""
    return (
        f"本次调用未在 input_sources 中绑定可选注释端口 {port}（可用候选：{refs}）；"
        "执行器不会自动绑定可选端口，请在 input_sources 中选择该端口后重试，不要直接重规划。"
    )


async def _execute_stage(
    st: Stage,
    vs: ValidatedStage,
    cfg: RunConfig,
    reg: dict[str, Any],
    call_tool: CallTool,
    stage_output_dirs: list[dict[str, Any]],
    stats: dict[str, Any],
) -> StageResult:
    """组装参数 → MCP 调用 → QC 判定 → 有限重试（≤max_retries）。"""
    needs_choice = bool(st.extra.get("requires_tool_choice"))
    if needs_choice and cfg.step_decision_callback is None:
        return StageResult(stage=st.stage, status="failed", tool_name=st.tool,
                           issues=["多候选步骤需要 Agent B 明确选择工具"])
    tool_name = vs.tool_name or ""
    from agent_b.invocations import InsufficientGroups, reusable_comparison_evidence, stage_invocations
    from src.module_handoff import GroupSelectionError
    from src.tool_catalog import CATALOG_ENTRIES

    current_entry = next((entry for entry in CATALOG_ENTRIES
                          if tool_name in entry.get("mcp_tools", [])), None)
    module_method = bool(st.extra.get("module_method") or
                         (current_entry and current_entry.get("entry_kind") == "module_method"))
    last_qc: dict[str, Any] | None = st.extra.get("input_failure")
    if vs.parameter_issues and not last_qc:
        last_qc = {"passed": False, "issues": list(vs.parameter_issues)}
    attempts = 0
    previous_failure = None
    repeated_hint = ""
    engineering_error = (st.extra.get("resume_failure") or {}).get("failure_kind") == "engineering"
    tool_invoked = False
    preparation_failed = bool(vs.parameter_issues)
    current_parameters = dict(vs.parameters)
    if current_entry and current_entry.get("dispatch"):
        declared = (st.extra.get("alternative_tool_parameters") or {}).get(tool_name) or {}
        for selector in current_entry["dispatch"]["selector_parameters"]:
            if selector not in current_parameters and selector in declared:
                current_parameters[selector] = declared[selector]
    params = dict(current_parameters)
    structured = None
    call_paths = {}
    while attempts < cfg.max_retries:
        assert_runtime_unchanged()
        attempts += 1
        input_sources = {}
        rerun_contrast_ids, resume_reason = None, ""
        call_paths = {}
        if cfg.step_decision_callback is not None:
            try:
                from agent_b.route_editor import available_tools, preflight_evidence

                failed = tool_invoked or tool_name in st.extra.get("attempted_tool_names", [])
                evidence = failed or preparation_failed or bool(st.extra.get("input_failure") or st.extra.get("resume_failure"))
                missing = missing_step_artifacts(st.extra, cfg.artifact_manifest)
                if missing:
                    evidence = True
                    last_qc = last_qc or {"passed": False, "issues": [f"missing_input: {uri}" for uri in missing]}
                approved = set(st.extra.get("tool_candidates") or [tool_name])
                proof = None
                if (not failed and st.extra.get("allow_replacement")
                        and st.extra.get("tool_selection_version", 0) >= 3 and current_entry
                        and current_entry["module"] != "02_pre_statistics"):
                    exports = st.extra.get("output_options_by_tool")
                    proof = preflight_evidence(tool_name, current_parameters,
                        missing_exports=bool(exports and tool_name not in exports))
                alternatives = available_tools(st, current_entry, reg, failed=failed, evidence=proof)
                decision = cfg.step_decision_callback({
                    "replacement_evidence": proof,
                    "single_batch_declaration": st.extra.get("single_batch_declaration"),
                    "stage": st.stage, "tool_name": tool_name, "parameters": dict(current_parameters),
                    "step_number": st.extra.get("massomics_step_number"),
                    "supervised_scope": st.extra.get("supervised_scope"),
                    "reusable_comparisons": reusable_comparison_evidence(st),
                    "pending_comparisons": st.extra.get("pending_comparisons", []),
                    "module_input_binding": st.extra.get("module_input_binding"),
                    "requires_tool_choice": needs_choice,
                    "output_options_by_tool": st.extra.get("output_options_by_tool", {}),
                    "tool_candidates": [tool_name, *alternatives],
                    "massomics_mode": st.extra.get("massomics_mode"),
                    "scheduled_tools": st.extra.get("_scheduled_tools", []),
                    "allow_replacement": st.extra.get("allow_replacement", False),
                    "recovery_options": [t for t in alternatives if t not in st.extra.get("tool_candidates", [])],
                    "failure_evidence": evidence,
                    "alternative_tool_parameters": dict(st.extra.get("alternative_tool_parameters") or {}),
                    "goal": st.extra.get("plan_goal", ""),
                    "user_instructions": st.extra.get("user_instructions", []),
                    "constraints": list(st.extra.get("plan_constraints") or []),
                    "description": st.extra.get("step_description", st.task),
                    "expected_output": st.expected_output,
                    "data_probe_path": st.extra.get("data_probe_path", ""),
                    "data_probe_parameter": st.extra.get("data_probe_parameter", ""),
                    "external_files": st.extra.get("external_files", {}),
                    "optional_files": st.extra.get("optional_files", {}),
                    "ambiguous_inputs": st.extra.get("ambiguous_inputs", {}),
                    "source_provenance": st.extra.get("source_provenance", {}),
                    "pending_dispatch": st.extra.get("pending_dispatch", False),
                    "dependency_sources": list(st.extra.get("dependency_sources") or []),
                    "attempted_tool_names": list(st.extra.get("attempted_tool_names") or []),
                    "resume_error": st.extra.get("resume_error", ""),
                    "pending_steps": st.extra.get("_pending_steps", []),
                    "downstream_steps": list(st.extra.get("_downstream_steps") or []),
                    "finished_stage_labels": st.extra.get("_finished_stage_labels", []),
                    "route_change_limit_reached": _route_change_limit_reached(stats),
                    "attempt": attempts, "last_result": last_qc or st.extra.get("resume_failure"),
                    "repeated_error_hint": repeated_hint,
                })
                prior_failure, previous_failure, repeated_hint = previous_failure, None, ""
                action = str(decision.get("action") or "execute")
                if action == "request_replan":
                    if not str(decision.get("reason") or "").strip():
                        last_qc = {"passed": False, "issues": ["request_replan 需要说明具体依据"]}
                        continue
                    stats["failed"] = stats.get("failed", 0) + 1
                    return StageResult(stage=st.stage, status="failed", tool_name=tool_name,
                        issues=list(dict.fromkeys([decision["reason"], *((last_qc or {}).get("issues") or [])])),
                        structured={"request_replan": decision["reason"], "tool_invoked": tool_invoked,
                                    "method_evidence": (last_qc or {}).get("method_evidence"),
                                    "failure_kind": (last_qc or {}).get("failure_kind") or
                                    ("execution_failure" if tool_invoked else "preflight_replan")})
                if action == "skip_scientific":
                    if engineering_error or preparation_failed:
                        last_qc = last_qc or st.extra.get("resume_failure")
                        continue
                    if st.extra.get("input_failure"):
                        last_qc = st.extra["input_failure"]
                        continue
                    reason = str(decision.get("reason") or "科学条件不满足")
                    return _scientific_skip(st, tool_name, cfg, stats, reason, current_parameters)
                if action in {"insert_step", "reorder_steps"}:
                    return StageResult(stage=st.stage, status="route_changed", tool_name=tool_name,
                        task=st.task, structured={"route_change": decision.get("route_change") or {}})
                overrides = decision.get("parameters", {})
                if action not in {"execute", "retry", "switch_tool"} or not isinstance(overrides, dict):
                    last_qc = {"passed": False, "issues": ["请提供合法操作与参数对象"]}
                    continue
                if needs_choice and not decision.get("tool_name"):
                    last_qc = {"passed": False, "issues": ["多候选步骤必须明确填写 tool_name"]}
                    continue
                requested_tool = str(decision.get("tool_name") or tool_name)
                switching = action == "switch_tool"
                violation = None
                if decision.get("supervised_scope") is not None:
                    violation = "B 不得修改已确认的监督分组范围"
                elif switching and (requested_tool not in alternatives or _route_change_limit_reached(stats)):
                    violation = f"不能切换到 {requested_tool}，请保持确认的比较范围并选择未尝试的候选 {alternatives}"
                elif switching and not str(decision.get("reason") or "").strip():
                    violation = "请说明更换工具的理由"
                elif not switching and requested_tool != tool_name:
                    violation = "tool changes must use the switch_tool action"
                elif (exports := st.extra.get("output_options_by_tool")) and requested_tool not in exports and not (
                        switching and cfg.accepted_switch_callback):
                    violation = f"下游产物要求只能由这些候选工具满足: {list(exports)}"
                elif not switching or overrides:
                    base = (st.extra.get("alternative_tool_parameters", {}).get(requested_tool, {})
                            if switching else current_parameters)
                    violation = _decision_parameter_error(requested_tool, overrides, base, reg,
                        has_binding=bool(st.extra.get("module_input_binding")))
                if violation:
                    last_qc = {"passed": False, "issues": [violation]}
                    continue
                if switching:
                    change = {"action": action, "step_number": st.extra.get("massomics_step_number"),
                              "previous_tool": tool_name, "tool_name": requested_tool,
                              "parameters": overrides, "reason": decision["reason"]}
                    if not failed and st.extra.get("tool_selection_version", 0) >= 3:
                        change["preflight"] = True
                        if requested_tool not in approved:
                            change["evidence"] = proof
                    if cfg.accepted_switch_callback:
                        try:
                            replacement_stage = cfg.accepted_switch_callback(change)
                            if replacement_stage is not None:
                                change = {**change, "stage": replacement_stage}
                        except (ValueError, KeyError, TypeError) as exc:
                            last_qc = {"passed": False, "issues": [f"替换不满足当前计划: {exc}"]}
                            continue
                    return StageResult(stage=st.stage, status="route_changed", tool_name=tool_name,
                        task=st.task, structured={"route_change": change,
                            "attempted_tool_names": [tool_name] if tool_invoked else []})
                if st.extra.get("input_failure"):
                    last_qc = st.extra["input_failure"]
                    continue
                input_sources = decision.get("input_sources", {})
                rerun_contrast_ids = decision.get("rerun_contrast_ids")
                resume_reason = str(decision.get("reason") or "")
                current_parameters = merge_parameters(current_parameters, overrides)
            except RuntimeCapabilityError:
                raise
            except Exception as exc:
                stats["failed"] = stats.get("failed", 0) + 1
                failed = StageResult(stage=st.stage, status="failed", tool_name=tool_name,
                    task=st.task, output_dir=vs.output_dir,
                    issues=[f"单步决策失败: {exc}"])
                if cfg.successful_call_callback is not None:
                    cfg.successful_call_callback({"step_number": st.extra.get("massomics_step_number"),
                        "status": "failed", "tool_name": tool_name,
                        "failure_kind": "engineering", "error": f"单步决策失败: {exc}", "effective_parameters": current_parameters})
                return failed
        try:
            matrix_input = {}
            options = {"input_sources": input_sources} if input_sources else {}
            if cfg.successful_call_callback:
                options["matrix_input"] = matrix_input
            params = _prepare_attempt_parameters(st, tool_name, current_parameters, vs, cfg, reg, **options)
            inputs = bound_input_paths(tool_name, params, include_resources=True)
            if issue := input_path_issue(inputs, prepared=True):
                raise _RecoverablePreparationError(issue)
            if not st.extra.get("supervised_invocation") and (
                    "group_mapping" in params or "group_mapping" in (params.get("parameters") or {})):
                raise ValueError("group_mapping 只能来自确认计划的 supervised_scope")
            rows = None
            if (current_entry and current_entry.get("submodule") == "supervised"
                    and not st.extra.get("supervised_invocation")):
                metadata = (params.get("metadata_csv") or (params.get("parameters") or {}).get("metadata_csv")
                            or cfg.metadata_csv_path)
                rows = stage_invocations(st, metadata, required_tool=tool_name, matrix_input=matrix_input)
        except InsufficientGroups as exc:
            return _scientific_skip(st, tool_name, cfg, stats, str(exc), current_parameters)
        except GroupSelectionError as exc:
            last_qc = {"passed": False, "issues": [str(exc)]}
            continue
        except (OSError, ValueError, TypeError) as exc:
            preparation_failed = True
            recoverable = isinstance(exc, (OSError, _RecoverablePreparationError, RetentionTimeUnitConflict)) or bool(
                st.extra.get("external_files") or st.extra.get("pending_dispatch")
                or st.extra.get("ambiguous_inputs"))
            transient = isinstance(exc, OSError) and (
                isinstance(exc, (TimeoutError, FileExistsError, InterruptedError, BlockingIOError))
                or exc.errno in {errno.EIO, errno.ESTALE, errno.ETIMEDOUT, errno.EBUSY})
            if attempts < cfg.max_retries and (transient or (recoverable and cfg.step_decision_callback is not None)):
                last_qc = {"passed": False, "failure_kind": "engineering", "issues": [f"输入准备需要修正: {exc}"]}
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
                    "status": "failed", "tool_name": tool_name, "error": message, "failure_kind": "engineering",
                    "effective_parameters": current_parameters})
            return failed
        if rows is not None:
            try:
                outcome = await _execute_supervised_invocations(
                    st, vs, cfg, reg, call_tool, stage_output_dirs, stats, params, rows, matrix_input,
                    rerun_contrast_ids=rerun_contrast_ids, resume_reason=resume_reason)
                if outcome.status != "failed" or not cfg.step_decision_callback or attempts >= cfg.max_retries:
                    return outcome
                # 子任务已独立记录失败，父步骤尚有决策机会。
                stats["failed"] -= 1
                tool_invoked = True
                preparation_failed = False
                last_qc = outcome.qc or {"passed": False, "issues": outcome.issues, "failure_kind": "engineering"}
                engineering_error = last_qc.get("failure_kind") == "engineering"
                continue
            except GroupSelectionError as exc:
                last_qc = {"passed": False, "issues": [str(exc)]}
                continue
        assert_runtime_unchanged()
        actual_output = str(params.get("output_dir") or vs.output_dir or "")
        invoked_this_attempt = False
        phase = "准备工具输出目录"
        try:
            if actual_output and module_method:
                os.makedirs(actual_output, exist_ok=True)
            before_files = snapshot_output_files(actual_output) if actual_output and module_method else {}
            call_paths = {"input_paths": list(dict.fromkeys(inputs.values())),
                          "source_paths": st.extra.get("_source_paths", [])}
            phase = "MCP 调用"
            tool_invoked = invoked_this_attempt = True
            stats.setdefault("dispatches", []).append({"stage": st.stage, "tool": tool_name})
            stats["tool_calls"] = stats.get("tool_calls", 0) + 1
            result = await _call_mcp_with_timeout(call_tool, tool_name, params)
            phase = "工具结果解析和质检"
            structured, qc = _check_result(st, tool_name, params, result, actual_output, before_files)
            if qc["passed"]:
                phase = "保存成功回执和登记产物"
                if (current_entry or {}).get("primary_output", {}).get("artifact_type") != "preprocessed_feature_table_directory":
                    from src.measurement_provenance import copy_acquisition_provenance

                    copy_acquisition_provenance(params.get("input_dir"), actual_output)
                outcome = _publish_success(st, vs, cfg, tool_name, params, inputs, call_paths,
                                           matrix_input, structured, qc, stage_output_dirs)
                stats["success"] = stats.get("success", 0) + 1
                return outcome
        except RuntimeCapabilityError:
            if invoked_this_attempt and phase == "MCP 调用":
                stats["dispatches"].pop()
                stats["tool_calls"] -= 1
            raise
        except Exception as exc:
            message = f"{phase}异常: {type(exc).__name__}: {exc}"
            structured = {"tool": tool_name, "success": False, "errors": [message], "files_created": []}
            qc = {"passed": False, "tool_name": tool_name, "issues": [message],
                  "failure_kind": "engineering", "retry": {"action": "no_fix"}}
            hint = _unbound_annotation_candidates_hint(
                st, params, input_sources, cfg.artifact_manifest, qc["issues"]
            )
            if hint:
                qc["issues"].append(hint)
                qc["retry"] = {"action": "retry"}
        last_qc = qc
        preparation_failed = False
        engineering_error = qc.get("failure_kind") == "engineering"
        # 只移动这次实际调用的输出。比较子任务传入的是各自的子目录。
        if invoked_this_attempt:
            _clean_failed_output_dir(actual_output, cfg.run_output_dir, stage_output_dirs,
                                     attempt_number=attempts)
        if cfg.step_decision_callback and attempts < cfg.max_retries:
            previous_failure = _failure_key(current_parameters, input_sources, qc)
            if previous_failure == prior_failure:
                repeated_hint = (f"相同参数连续出现同一错误，还可尝试 {cfg.max_retries - attempts} 次。"
                                 "请根据失败证据调整参数、改用合适的方法或申请修订计划。")
        if attempts >= cfg.max_retries:
            break
        if qc["retry"]["action"] == "no_fix" and cfg.step_decision_callback is None:
            break
        if cfg.successful_call_callback is not None:
            cfg.successful_call_callback({"step_number": st.extra.get("massomics_step_number"),
                "status": "failed", "tool_name": tool_name, "tool_invoked": bool(call_paths),
                "failure_kind": qc.get("failure_kind", ""),
                "error": "; ".join(qc.get("issues") or structured.get("errors") or ["工具执行失败"]),
                "effective_parameters": params, **call_paths})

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
            "tool_invoked": bool(call_paths),
            "failure_kind": "engineering" if engineering_error or preparation_failed else (last_qc or {}).get("failure_kind", ""),
            "effective_parameters": params, **call_paths})
    return failed


# ---------------------------------------------------------------- 主循环


def _blocked_by_replan(
    stage: Stage,
    issues: Sequence[str],
    blocked_steps: set[int],
    manifest: Any,
) -> bool:
    if not blocked_steps:
        return False
    current_no = stage.extra.get("massomics_step_number")
    active = set(blocked_steps)
    if current_no is not None:
        try:
            active.discard(int(current_no))
        except (TypeError, ValueError):
            pass
    if not active:
        return False
    for raw_dep in stage.extra.get("depends_on") or ():
        try:
            if int(raw_dep) in active:
                return True
        except (TypeError, ValueError):
            continue
    markers = tuple(f"__step_{n}_" for n in active)
    if any(marker in str(issue) for issue in issues for marker in markers):
        return True
    for ref in stage.extra.get("dependency_sources") or ():
        ref_text = str(ref)
        if any(marker in ref_text for marker in markers):
            if manifest is None or not ref_text.startswith(ARTIFACT_URI_PREFIX) or manifest.identity(ref_text) is None:
                return True
    return False


async def _execute_with(
    plan_stages: list[Stage],
    cfg: RunConfig,
    call_tool: CallTool,
) -> RunResult:
    reg = get_tool_registry()
    stats: dict[str, Any] = {
        "total_stages": len(plan_stages),
        "success": 0,
        "skipped": 0,
        "failed": 0,
    }
    for stage in plan_stages:
        require_tool(stage, reg)

    stage_output_dirs: list[dict[str, Any]] = []
    final_stages = []
    results: list[StageResult] = []
    replan_blocked_steps: set[int] = set()

    for stage_index, st in enumerate(plan_stages):
        final_stages.append(st)
        if cfg.artifact_manifest is not None:
            try:
                # 保留原登记引用，便于每次尝试复核已展开的路径。
                from src.module_handoff import defer_file_selection
                logical = defer_file_selection(st, cfg.artifact_manifest)
                st.parameters = cfg.artifact_manifest.resolve_parameters(logical)
                st.extra.setdefault("_bound_artifact_paths", bound_input_paths(st.tool, st.parameters))
                binding_source = (st.extra.get("module_input_binding") or {}).get("source", "")
                if str(binding_source).startswith(ARTIFACT_URI_PREFIX) and cfg.artifact_manifest.identity(binding_source) is None:
                    raise ValueError(f"逻辑产物尚未生成: {binding_source}")
            except (OSError, ValueError, TypeError) as exc:
                issues = [str(exc)]
                if not cfg.step_decision_callback or _blocked_by_replan(st, issues, replan_blocked_steps, cfg.artifact_manifest):
                    reason = (
                        f"上游步骤已触发重规划，缺少必需输入: {issues[0]}"
                        if cfg.step_decision_callback and replan_blocked_steps
                        else issues[0]
                    )
                    results.append(StageResult(stage=st.stage, status="skipped", tool_name=st.tool,
                                               skip_reason=reason, skip_kind="dependency_blocked"))
                    stats["skipped"] += 1
                    if cfg.step_decision_callback and replan_blocked_steps and st.extra.get("massomics_step_number") is not None:
                        replan_blocked_steps.add(int(st.extra["massomics_step_number"]))
                    continue
                st.extra["input_failure"] = {"passed": False, "failure_kind": "input_not_satisfied", "issues": issues}
        # FR-2.x M3 程序化校验
        step_root = cfg.run_output_dir
        if st.extra.get("massomics_step_number") is not None:
            from src.output_layout import next_step_output_root

            step_root = next_step_output_root(cfg.run_output_dir,
                int(st.extra["massomics_step_number"]), cfg.output_attempt)
        vs = validate_stage(st, registry=reg, run_output_dir=step_root)

        if vs.parameter_issues and cfg.step_decision_callback is None:
            raise ValueError("；".join(vs.parameter_issues))

        if vs.skipped and cfg.step_decision_callback and st.extra.get("massomics_step_number") and vs.tool_name in reg:
            if _blocked_by_replan(st, [vs.skip_reason], replan_blocked_steps, cfg.artifact_manifest):
                results.append(
                    StageResult(
                        stage=st.stage,
                        status="skipped",
                        tool_name=st.tool,
                        skip_reason=f"上游步骤已触发重规划，缺少必需输入: {vs.skip_reason}",
                        skip_kind="dependency_blocked",
                        warnings=vs.warnings,
                    )
                )
                stats["skipped"] += 1
                replan_blocked_steps.add(int(st.extra["massomics_step_number"]))
                continue
            st.extra.setdefault("input_failure", {"passed": False, "failure_kind": "input_not_satisfied", "issues": [vs.skip_reason]})
            vs.skipped = False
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
            continue

        pending = plan_stages[stage_index:]
        finished = {r.stage for r in results if r.status != "route_changed"}
        prior = plan_stages[:stage_index]
        st.extra["_pending_steps"] = sorted(
            {s.extra["massomics_step_number"] for s in pending if s.extra.get("massomics_step_number") is not None}
            - {s.extra.get("massomics_step_number") for s in prior
               if s.stage in finished})
        st.extra["_finished_stage_labels"] = sorted(finished)
        current_step_no = st.extra.get("massomics_step_number")
        if current_step_no is not None and len(st.extra.get("step_tools", ())) > 1:
            status = {r.stage: r.status for r in results}
            st.extra["_scheduled_tools"] = [
                {"tool": item.tool, "status": "current" if item is st else status.get(item.stage, "pending"),
                 "responsibility": reg.get(item.tool, {}).get("description", "")[:380]}
                for item in plan_stages if item.extra.get("massomics_step_number") == current_step_no]
        downstream_steps = []
        seen_downstream = set()
        for future in plan_stages[stage_index + 1:]:
            f_step = future.extra.get("massomics_step_number")
            if current_step_no is not None and f_step == current_step_no:
                continue
            key = (f_step, future.stage)
            if key in seen_downstream:
                continue
            seen_downstream.add(key)
            f_candidates = []
            for cand in [future.tool, *(future.extra.get("alternative_tools") or [])]:
                if cand and cand not in f_candidates:
                    f_candidates.append(cand)
            downstream_steps.append({
                "step_number": f_step,
                "stage": future.stage,
                "primary_tool": future.tool,
                "candidate_tools": f_candidates,
            })
            if len(downstream_steps) >= 3:
                break
        st.extra["_downstream_steps"] = downstream_steps
        resume_failure = st.extra.get("resume_failure")
        if resume_failure and cfg.step_decision_callback and _blocked_by_replan(
            st, resume_failure.get("issues") or (), replan_blocked_steps, cfg.artifact_manifest
        ):
            results.append(
                StageResult(
                    stage=st.stage,
                    status="skipped",
                    tool_name=st.tool,
                    skip_reason="上游步骤已触发重规划，跳过下游重试",
                    skip_kind="dependency_blocked",
                )
            )
            stats["skipped"] += 1
            if st.extra.get("massomics_step_number") is not None:
                replan_blocked_steps.add(int(st.extra["massomics_step_number"]))
            continue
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
            rebuilt = change.pop("pending_stages", None)
            if rebuilt is not None:
                remaining = [item for item in plan_stages[stage_index:]
                             if item.extra.get("massomics_step_number") not in st.extra["_pending_steps"]]
                plan_stages[stage_index + 1:] = [*remaining, *rebuilt]
            elif isinstance(change, dict) and change.get("action") == "switch_tool":
                switched = change.pop("stage", None)
                if switched is None:
                    # Standalone Stage callers do not have a persisted plan to reload.
                    replacement = change["tool_name"]
                    declared = st.extra.get("alternative_tool_parameters", {}).get(replacement, {})
                    previous = bound_input_paths(st.tool, st.parameters)
                    accepted = bound_input_paths(replacement, {**st.parameters, **declared})
                    inherited = {key: value for key, value in previous.items()
                                 if key in accepted and key in reg[replacement]["params"]}
                    extra = {**st.extra, "requires_tool_choice": False, "massomics_tool": replacement,
                             "step_tools": [replacement],
                             "required_output_options": st.extra.get("output_options_by_tool", {}).get(replacement, {})}
                    for key in ("verified_invocations", "resume_invocations", "pending_comparisons", "resume_failure",
                                "input_failure", "_logical_parameters", "_bound_artifact_paths", "_source_paths"):
                        extra.pop(key, None)
                    switched = replace(st, tool=replacement, task=f"Use {replacement}", extra=extra,
                        parameters=merge_parameters({**inherited, **declared}, change["parameters"]))
                    if binding := switched.extra.get("module_input_binding"):
                        switched.extra["module_input_binding"] = {**binding, "tool_name": replacement,
                            "requires_rows": "rows" in reg[replacement].get("required", [])}
                if st.extra.get("tool_selection_version", 0) >= 3:
                    switched.extra["switched_from"] = [*st.extra.get("switched_from", []), st.tool]
                switched.extra["attempted_tool_names"] = sorted(set(st.extra.get("attempted_tool_names", []))
                    | set(stage_result.structured["attempted_tool_names"])
                    | set(switched.extra.get("attempted_tool_names", [])))
                retain_verified_models(st, cfg.artifact_manifest, [])
                plan_stages.insert(stage_index + 1, switched)
            else:
                stats["failed"] = stats.get("failed", 0) + 1
                stage_result.status = "failed"
                stage_result.issues.append("B 路线变更没有可执行操作")
            if stage_result.status == "route_changed":
                final_stages.pop()
                stats["route_changes"] = stats.get("route_changes", 0) + 1

        if (stage_result.structured or {}).get("request_replan") and st.extra.get("massomics_step_number") is not None:
            replan_blocked_steps.add(int(st.extra["massomics_step_number"]))
        results.append(stage_result)

    # FR-7.2 中止判定：尝试执行但无任何成功阶段
    aborted = stats["success"] == 0 and stats["failed"] > 0
    abort_reason = "所有执行阶段均失败，管线中止（FR-7.2）" if aborted else None

    for result in results:
        if result.status == "skipped" and not result.skip_kind:
            result.skip_kind = "dependency_blocked"
    stats["total_stages"] = len(final_stages)
    run = RunResult(
        results=results, final_stages=final_stages,
        stage_output_dirs=stage_output_dirs,
        stats=stats,
        aborted=aborted,
        abort_reason=abort_reason,
        artifact_manifest=cfg.artifact_manifest.to_dict() if cfg.artifact_manifest else None,
    )
    run.stats["execution_status"] = execution_status(run)
    return run


async def execute_plan(
    stages: Sequence[Stage],
    *,
    config: RunConfig | None = None,
    call_tool: CallTool | None = None,
) -> RunResult:
    """执行适配后的步骤。未提供调用函数时打开独立 MCP 会话。"""
    cfg = config or RunConfig()
    if not stages:
        raise ValueError("方案为空：没有可执行的阶段（FR-7.2）")

    plan_stages = list(stages)
    if any(not isinstance(stage, Stage) or stage.extra.get("trial") is not None
           for stage in plan_stages):
        raise ValueError("旧列表和试跑计划只读，执行器只接受已适配的正式 Stage")

    if call_tool is not None:
        return await _execute_with(plan_stages, cfg, call_tool)

    # 独立入口场景：自行打开 MCP 客户端会话
    from mcp import ClientSession, StdioServerParameters, stdio_client
    from src.platform_utils import mcp_stdio_parameters
    from src.tool_registry import assert_session_registry

    with pinned_runtime():
        params = StdioServerParameters(**mcp_stdio_parameters(agent_label="execution"))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                verify_server_version(await session.initialize())
                await assert_session_registry(session)
                return await _execute_with(plan_stages, cfg, session.call_tool)
