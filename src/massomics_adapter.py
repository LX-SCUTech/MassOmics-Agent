"""Adapt a MassOmics PlanDocument into MOA atomic execution stages."""

from __future__ import annotations

import math
import os
from typing import Any

from src.artifact_manifest import ARTIFACT_URI_PREFIX
from src.plan_parser import Stage
from src.module_handoff import (
    COLLECTION_INPUTS, MATRIX_DERIVED_PARAMETERS, executor_owned_parameters, file_input_parameters,
)
from src.tool_catalog import CATALOG_ENTRIES, dispatch_selection_error, get_catalog_entry
from src.tool_registry import get_tool_registry

_MODES = {"sequential", "comparison"}
_MODULE_ALTERNATIVE_CAPABILITIES = {"04_identification", "05_pathway_enrichment"}


def select_artifact_source(endpoint, sources, output_types, *, required=True, ambiguous=None):
    from src.type_planner import artifact_compatible

    expected = [endpoint["artifact_type"], *endpoint.get("alternative_artifact_types", [])]
    excluded = endpoint.get("prefer_other_than")
    if excluded:
        preferred = [source for source in sources
                     if not any(artifact_compatible(kind, excluded)
                                for kind in output_types.get(str(source).removeprefix("artifact://"), set()))
                     and any(artifact_compatible(kind, wanted)
                             for kind in output_types.get(str(source).removeprefix("artifact://"), set())
                             for wanted in expected)]
        if preferred:
            sources = preferred
    if len(expected) > 1 and any(
        expected[0] in output_types.get(str(source).removeprefix("artifact://"), set())
        for source in sources
    ):
        expected = expected[:1]
    candidates = sorted(set(source for source in sources if any(
        artifact_compatible(actual, wanted) for actual in output_types.get(str(source).removeprefix("artifact://"), set())
        for wanted in expected)))
    if len(candidates) > 1 and ambiguous is not None:
        ambiguous[endpoint["parameter"]] = candidates
        return None
    if len(candidates) == 1:
        return candidates[0]
    if not candidates and not required:
        return None
    raise ValueError(f"Input {endpoint['parameter']} requires one unambiguous source; candidates={candidates}")
_PLOT_REQUIRED_FIELDS = {
    "volcano": {"x", "y"},
    "scatter": {"x", "y"},
    "bar": {"x", "y"},
    "heatmap": {"row", "column", "value"},
}
_PLOT_TRANSFORMS = {"x=log10(x)", "x=-log10(x)", "y=log10(y)", "y=-log10(y)"}


def is_massomics_plan(data: Any) -> bool:
    return isinstance(data, dict) and isinstance(data.get("steps"), list) and "goal" in data


def adapt_plot_specs(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate the artifact-bound plotting contract without resolving any files."""
    raw_specs = document.get("plot_specs") or []
    if not isinstance(raw_specs, list):
        raise ValueError("plot_specs 必须是列表")
    normalized: list[dict[str, Any]] = []
    plot_ids: set[str] = set()
    output_files: set[str] = set()
    for index, raw in enumerate(raw_specs, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"PlotSpec {index} 必须是对象")
        plot_id = str(raw.get("plot_id") or "").strip()
        chart_type = str(raw.get("chart_type") or "").strip().lower()
        source_artifact = str(raw.get("source_artifact") or "").strip()
        source_file = str(raw.get("source_file") or "").strip()
        output_file = str(raw.get("output_file") or "").strip()
        if not plot_id or not source_artifact:
            raise ValueError(f"PlotSpec {index} 缺少 plot_id 或 source_artifact")
        if chart_type not in _PLOT_REQUIRED_FIELDS:
            raise ValueError(f"PlotSpec {plot_id} 的图类型不受支持: {chart_type}")
        if os.path.basename(output_file) != output_file or not output_file.lower().endswith(".png"):
            raise ValueError(f"PlotSpec {plot_id} 的 output_file 必须是安全的 PNG 文件名")
        if source_file and (
            os.path.basename(source_file) != source_file or not source_file.lower().endswith(".csv")
        ):
            raise ValueError(f"PlotSpec {plot_id} 的 source_file 必须是安全的 CSV 文件名")
        if plot_id in plot_ids or output_file in output_files:
            raise ValueError(f"PlotSpec 的 plot_id 和 output_file 必须唯一: {plot_id}")

        field_mapping = raw.get("field_mapping") or {}
        if not isinstance(field_mapping, dict) or not all(
            isinstance(key, str) and isinstance(value, str) and value.strip()
            for key, value in field_mapping.items()
        ):
            raise ValueError(f"PlotSpec {plot_id} 的字段映射必须是非空字符串对象")
        missing = sorted(_PLOT_REQUIRED_FIELDS[chart_type] - set(field_mapping))
        if missing:
            raise ValueError(f"PlotSpec {plot_id} 的字段映射缺少角色: {missing}")

        transforms = raw.get("transforms") or []
        if not isinstance(transforms, list) or not all(isinstance(item, str) for item in transforms):
            raise ValueError(f"PlotSpec {plot_id} 的 transforms 必须是字符串列表")
        unsupported = sorted(set(transforms) - _PLOT_TRANSFORMS)
        if unsupported:
            raise ValueError(f"PlotSpec {plot_id} 包含不支持的变换: {unsupported}")

        sort_by = str(raw.get("sort_by") or "").strip()
        sort_order = str(raw.get("sort_order") or "asc").strip().lower()
        if sort_order not in {"asc", "desc"}:
            raise ValueError(f"PlotSpec {plot_id} 的 sort_order 必须是 asc 或 desc")
        if sort_by and sort_by not in field_mapping.values():
            raise ValueError(f"PlotSpec {plot_id} 的 sort_by 必须引用字段映射中的列")
        limit = raw.get("limit")
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000
        ):
            raise ValueError(f"PlotSpec {plot_id} 的 limit 必须是 1 到 1000 的整数")

        thresholds = raw.get("thresholds") or {}
        if not isinstance(thresholds, dict):
            raise ValueError(f"PlotSpec {plot_id} 的 thresholds 必须是数值对象")
        clean_thresholds: dict[str, float] = {}
        for name, value in thresholds.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"PlotSpec {plot_id} 的阈值必须是有限数值: {name}")
            clean_thresholds[str(name)] = float(value)

        normalized.append({
            "plot_id": plot_id,
            "chart_type": chart_type,
            "source_step": int(raw.get("source_step") or 0),
            "source_artifact": source_artifact,
            "source_file": source_file,
            "field_mapping": {key: value.strip() for key, value in field_mapping.items()},
            "transforms": list(transforms),
            "thresholds": clean_thresholds,
            "sort_by": sort_by,
            "sort_order": sort_order,
            "limit": limit,
            "statistical_method": str(raw.get("statistical_method") or "").strip(),
            "output_file": output_file,
            "title": str(raw.get("title") or "").strip(),
            "caption": str(raw.get("caption") or "").strip(),
            "evidence_refs": list(raw.get("evidence_refs") or []),
            "confidence": float(raw.get("confidence") or 0.0),
        })
        plot_ids.add(plot_id)
        output_files.add(output_file)
    return normalized


def _names(value: Any, field: str, step_number: int) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        names = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, list) and all(isinstance(item, str) for item in value):
        names = [item.strip() for item in value if item.strip()]
    else:
        raise ValueError(f"步骤 {step_number} 的 {field} 必须是字符串或字符串列表")
    return names


#: Catalog stage -> five-module label, used only when a step declares no module.
#: Kept in sync with ``plan.validate_tools._MODULE_BY_STAGE``.
_MODULE_BY_STAGE = {
    "data_conversion": "01_ms_preprocessing",
    "feature_detection": "01_ms_preprocessing",
    "redundant_filtering": "01_ms_preprocessing",
    "isotope_analysis": "01_ms_preprocessing",
    "peak_alignment": "01_ms_preprocessing",
    "missing_value_imputation": "02_pre_statistics",
    "batch_correction": "02_pre_statistics",
    "matrix_normalization": "02_pre_statistics",
    "statistical_analysis": "03_statistics",
    "differential_feature_extraction": "03_statistics",
    "library_matching": "04_identification",
    "unknown_identification": "04_identification",
    "network_analysis": "04_identification",
    "enrichment_analysis": "05_pathway_enrichment",
    "pathway_analysis": "05_pathway_enrichment",
}


def _entry_module(entry: dict[str, Any]) -> str:
    """The module a resolved catalog entry belongs to (record module, else stage)."""
    return str(entry.get("module") or _MODULE_BY_STAGE.get(str(entry.get("stage") or "")) or "")


def _resolve_entry(stage: str, keyword: str, step_number: int) -> dict[str, Any]:
    try:
        entry = get_catalog_entry(stage, keyword)
    except KeyError as exc:
        from plan.type_repair import find_entry

        entry = find_entry(stage, keyword)
        if entry is None:
            raise ValueError(f"步骤 {step_number} 的工具不在规范目录中: {stage}/{keyword}") from exc
    if entry["support_status"] != "supported":
        raise ValueError(f"步骤 {step_number} 的工具当前不可执行: {entry['keyword']}")
    return entry


def _declared_alternatives(raw_step: dict, entry: dict, *, parameters: dict,
                           tool_parameters: dict, registry: dict, step_number: int,
                           source_types: set[str], output_types: dict[str, set[str]],
                           source_for_input) -> tuple[list[str], dict[str, dict]]:
    """Resolve only declared alternatives against one effective operation contract."""
    from src.type_planner import _required_input_endpoints, artifact_compatible, effective_entry

    names = raw_step.get("alternative_tools", [])
    if not isinstance(names, list) or any(not isinstance(name, str) or not name.strip() for name in names):
        raise ValueError(f"步骤 {step_number} 的 alternative_tools 必须是非空名称的列表")
    module = _entry_module(entry)
    if names and module not in _MODULE_ALTERNATIVE_CAPABILITIES:
        raise ValueError(f"步骤 {step_number} 的 module {module} 不支持 alternative_tools")
    primary = entry["primary_input"]
    declared = raw_step.get("input_artifact_type")
    if "input_artifact_type" in raw_step:
        if not isinstance(declared, str) or not declared.strip():
            raise ValueError(f"步骤 {step_number} 的 input_artifact_type 必须是非空字符串")
    input_artifacts = raw_step.get("input_artifacts", {})
    if not isinstance(input_artifacts, dict) or any(
        not isinstance(role, str) or not isinstance(binding, dict)
        or not isinstance(binding.get("source"), str) or not binding["source"]
        or not isinstance(binding.get("artifact_type"), str) or not binding["artifact_type"]
        for role, binding in input_artifacts.items()
    ):
        raise ValueError(f"步骤 {step_number} 的 input_artifacts 必须声明每个角色的 source 和 artifact_type")
    if declared:
        if source_types and not any(artifact_compatible(actual, declared) for actual in source_types):
            raise ValueError(f"步骤 {step_number} 的 input_artifact_type 与上游产物不兼容: {declared}")
        source_types = {declared}
    source_types = source_types or {primary["artifact_type"]}
    if names and not any(artifact_compatible(actual, primary["artifact_type"]) for actual in source_types):
        raise ValueError(f"步骤 {step_number} 的输入与 {entry['keyword']} 不兼容: {sorted(source_types)}")
    candidates, configured = [], {}
    for name in names:
        matches = [item for item in CATALOG_ENTRIES
                   if name in {item["keyword"], *item.get("aliases", []), *item.get("mcp_tools", [])}]
        if len(matches) != 1:
            raise ValueError(f"步骤 {step_number} 的 alternative_tools 工具无法唯一解析: {name}")
        alternate = matches[0]
        keyword = alternate["keyword"]
        context = f"步骤 {step_number} 的 alternative_tools {keyword}"
        if _entry_module(alternate) != module:
            raise ValueError(f"{context} 超出 module {module}")
        mcp = alternate["mcp_tools"][0]
        if alternate.get("support_status") != "supported" or mcp not in registry:
            raise ValueError(f"{context} 当前不可执行或未注册")
        params = tool_parameters.get(name, tool_parameters.get(keyword, {}))
        if not isinstance(params, dict):
            raise ValueError(f"{context} 的参数必须是对象")
        params = dict(params)
        unknown = set(params) - set(registry[mcp].get("params", {}))
        if unknown:
            raise ValueError(f"{context} 包含未知参数: {sorted(unknown)}")
        if dispatch_selection_error(alternate, params):
            if executor_owned_parameters(alternate, registry[mcp], params).intersection(params):
                raise ValueError(f"{context} 不能设置执行器托管参数")
            if mcp not in candidates and mcp != entry["mcp_tools"][0]:
                candidates.append(mcp)
                configured[mcp] = params
            continue
        try:
            alternate = effective_entry(alternate, params)
        except ValueError as exc:
            selectors = alternate.get("dispatch", {}).get("selector_parameters", [])
            raise ValueError(f"{context} dispatch {selectors}: {exc}") from exc
        controlled = executor_owned_parameters(alternate, registry[mcp], params).intersection(params)
        if controlled:
            raise ValueError(f"{context} 不能设置执行器托管参数: {sorted(controlled)}")
        target = alternate["primary_input"]
        if not any(artifact_compatible(actual, target["artifact_type"]) for actual in source_types):
            raise ValueError(f"{context} 输入不兼容: {sorted(source_types)} -> {target['artifact_type']}")
        for endpoint in _required_input_endpoints(alternate, registry)[1:]:
            parameter, expected = endpoint["parameter"], endpoint["artifact_type"]
            binding = input_artifacts.get(parameter, {})
            actual = binding.get("artifact_type")
            bound = binding.get("source")
            if not actual or not artifact_compatible(actual, expected) or not bound:
                raise ValueError(f"{context} 缺少兼容的必需输入 {parameter}: {expected}")
            resolved = source_for_input(bound)
            known = output_types.get(str(resolved).removeprefix(ARTIFACT_URI_PREFIX), set())
            if known and not any(artifact_compatible(kind, actual) for kind in known):
                raise ValueError(f"{context} 输入 {parameter} 与上游产物不兼容: {actual}")
            params[parameter] = resolved
        if target["parameter"] != primary["parameter"]:
            params[target["parameter"]] = parameters.get(primary["parameter"], "")
        if mcp not in candidates and mcp != entry["mcp_tools"][0]:
            candidates.append(mcp)
            configured[mcp] = params
    return candidates, configured


def adapt_massomics_plan(
    document: dict[str, Any],
    *,
    data_path: str,
    metadata_path: str = "",
    registry: dict[str, Any] | None = None,
) -> list[Stage]:
    """Validate and expand MassOmics steps into deterministic MOA stages."""
    if not is_massomics_plan(document):
        raise ValueError("不是有效的 MassOmics PlanDocument：缺少 goal 或 steps")
    # An explicitly supplied empty registry is a deliberate capability boundary in tests
    # and callers; do not silently replace it with the live MCP registry.
    registry = get_tool_registry() if registry is None else registry
    from plan.route_validation import validate_route

    from copy import deepcopy
    canonical_route = deepcopy(document)
    for step in canonical_route.get("steps", []):
        stage = str(step.get("stage") or "")
        step.setdefault("description", step.get("purpose") or stage)
        entries = [_resolve_entry(stage, name, step.get("step_number")) for name in step.get("tools", [])]
        step["tools"] = [entry["mcp_tools"][0] for entry in entries]
        if step.get("selected_output_tool"):
            step["selected_output_tool"] = _resolve_entry(stage, step["selected_output_tool"], step["step_number"])["mcp_tools"][0]
    errors = validate_route(canonical_route).errors
    if errors:
        raise ValueError("; ".join(f"{error['type']}: {error['note']}" for error in errors))
    steps = deepcopy(document["steps"])
    for step in steps:
        step["depends_on"] = list(dict.fromkeys(step.get("depends_on") or []))
    if not steps:
        raise ValueError("MassOmics 计划为空：没有可执行步骤")

    adapted: list[Stage] = []
    prior_output_tokens: dict[str, str] = {}
    step_output_tokens: dict[int, str] = {}
    output_types: dict[str, set[str]] = {}

    def remember_output_aliases(names: list[str], token: str | None) -> None:
        if not token:
            return
        for name in names:
            prior_output_tokens[name] = token
            if os.path.isabs(name):
                prior_output_tokens[os.path.normpath(name)] = token

    for step_index, raw_step in enumerate(steps):
        if not isinstance(raw_step, dict):
            raise ValueError(f"步骤 {step_index + 1} 必须是对象")
        step_number = int(raw_step.get("step_number", step_index + 1))
        stage = str(raw_step.get("stage") or "").strip()
        tools = raw_step.get("tools") or []
        if not stage:
            raise ValueError(f"步骤 {step_number} 缺少 stage")
        if not isinstance(tools, list) or not tools or not all(isinstance(t, str) for t in tools):
            raise ValueError(f"步骤 {step_number} 的 tools 必须是非空字符串列表")
        mode = str(raw_step.get("mode") or "sequential")
        if mode not in _MODES:
            raise ValueError(f"步骤 {step_number} 的 mode 必须是 sequential 或 comparison")
        if mode == "comparison" and len(tools) < 2:
            raise ValueError(f"步骤 {step_number} 的 comparison 至少需要两个工具")

        entries = [_resolve_entry(stage, keyword, step_number) for keyword in tools]
        canonical_tools = [entry["keyword"] for entry in entries]
        if len(set(canonical_tools)) != len(canonical_tools):
            raise ValueError(f"步骤 {step_number} 的 tools 包含重复工具")
        selected = raw_step.get("selected_output_tool")
        if selected is not None:
            selected_entry = _resolve_entry(stage, str(selected), step_number)
            selected = selected_entry["keyword"]
            if selected not in canonical_tools:
                raise ValueError(f"步骤 {step_number} 的 selected_output_tool 不在 tools 中")
        trial_config = raw_step.get("trial")
        if trial_config is not None and not isinstance(trial_config, dict):
            raise ValueError(f"步骤 {step_number} 的 trial 必须是对象")
        if trial_config is not None:
            trial_config = dict(trial_config)
            if not trial_config.get("unresolved_question"):
                raise ValueError("trial requires an explicit unresolved_question")
            trial_config["require_representative_subset"] = True
            if stage not in {"feature_detection", "data_conversion"}:
                raise ValueError("trial 首批仅支持 LC-MS 特征提取或必要前处理")
            trial_candidates = trial_config.get("candidates", canonical_tools)
            if not isinstance(trial_candidates, list) or not trial_candidates:
                raise ValueError(f"步骤 {step_number} 的 trial.candidates 必须是非空列表")
            trial_candidates = [_resolve_entry(stage, str(candidate), step_number)["keyword"]
                                for candidate in trial_candidates]
            unknown_candidates = set(str(x) for x in trial_candidates) - set(canonical_tools)
            if unknown_candidates:
                raise ValueError(f"步骤 {step_number} 的 trial 候选不在 tools 中: {sorted(unknown_candidates)}")
            max_candidates = trial_config.get("max_candidates", 2)
            if isinstance(max_candidates, bool) or not isinstance(max_candidates, int) or max_candidates < 1:
                raise ValueError("trial.max_candidates must be a positive task limit")
            if len(set(map(str, trial_candidates))) > max_candidates:
                raise ValueError("trial candidate count exceeds the declared task limit")
            if max_candidates != 2 and not trial_config.get("budget_adjustment_reason"):
                raise ValueError("trial candidate-limit adjustment requires budget_adjustment_reason")
            trial_config["max_candidates"] = max_candidates
            trial_config["candidates"] = [t for t in canonical_tools if t in set(map(str, trial_candidates))]
            if selected is None and trial_config.get("selected_output_tool"):
                selected = _resolve_entry(stage, str(trial_config["selected_output_tool"]), step_number)["keyword"]
                if selected not in canonical_tools:
                    raise ValueError(f"步骤 {step_number} 的 trial.selected_output_tool 不在 tools 中")
            trial_config.setdefault("budget_seconds", 1800)
            if not isinstance(trial_config["budget_seconds"], int) or trial_config["budget_seconds"] <= 0:
                raise ValueError(f"步骤 {step_number} 的 trial.budget_seconds 必须为正整数")
            if trial_config["budget_seconds"] != 1800 and not trial_config.get("budget_adjustment_reason"):
                raise ValueError("trial 调整时间预算必须在运行前记录 budget_adjustment_reason")
            trial_config.setdefault("representative_inputs", {})
            trial_config.setdefault("metrics", [
                "peak_shape", "qc_repeatability", "blank_contamination",
                "missing_rate", "rt_alignment", "ms2_pairing",
            ])
        if mode == "comparison" and selected is None and trial_config is None and any(
            step_number in later.get("depends_on", [])
            or set(_names(later.get("input_filename"), "input_filename", later["step_number"]))
            & set(_names(raw_step.get("output_filename"), "output_filename", step_number)
                  or [f"step_{step_number}_output"])
            for later in steps[step_index + 1:]
        ):
            raise ValueError(f"步骤 {step_number} 的 comparison 有下游步骤，必须指定 selected_output_tool")

        input_names = _names(raw_step.get("input_filename"), "input_filename", step_number)
        output_names = _names(raw_step.get("output_filename"), "output_filename", step_number)
        if not output_names:
            output_names = [f"step_{step_number}_output"]
        tool_parameters = raw_step.get("tool_parameters") or {}
        if not isinstance(tool_parameters, dict):
            raise ValueError(f"步骤 {step_number} 的 tool_parameters 必须是对象")

        selected_token: str | None = None

        def source_for_input(name: str) -> str:
            if name.startswith(ARTIFACT_URI_PREFIX):
                return name
            token = prior_output_tokens.get(name)
            if token is None and os.path.isabs(name):
                token = prior_output_tokens.get(os.path.normpath(name))
            if token:
                return ARTIFACT_URI_PREFIX + token
            return _input_source(name, step_index=step_index, data_path=data_path)

        stage_entries = list(zip(tools, entries))
        if trial_config is not None:
            allowed = set(trial_config["candidates"])
            stage_entries = [(requested, entry) for requested, entry in stage_entries
                             if entry["keyword"] in allowed]
        single_tool_stage = (
            mode != "comparison" and trial_config is None and len(stage_entries) > 1
            and (stage in {"data_conversion", "feature_detection"}
                 or all(_entry_module(entry) == "02_pre_statistics" for _, entry in stage_entries))
        )
        if single_tool_stage:
            selected_entry = stage_entries[0]
            stage_entries = [selected_entry]
            alternate_tools = [entry for _, entry in list(zip(tools, entries))[1:]]
        else:
            alternate_tools = []
        declared_module = str(raw_step.get("module") or "").strip()
        for tool_index, (requested_keyword, entry) in enumerate(stage_entries):
            keyword = entry["keyword"]
            mcp_tool = entry["mcp_tools"][0]
            module = declared_module or _entry_module(entry)
            if mcp_tool not in registry:
                raise ValueError(f"步骤 {step_number} 映射的 MCP 工具未注册: {mcp_tool}")
            configured = tool_parameters.get(requested_keyword, tool_parameters.get(keyword, {}))
            if not isinstance(configured, dict):
                raise ValueError(f"步骤 {step_number} 工具 {keyword} 的参数必须是对象")
            params = dict(configured)
            from src.type_planner import effective_entry

            pending = bool(dispatch_selection_error(entry, params))
            if not pending:
                entry = effective_entry(entry, params)
            primary_input = entry["primary_input"]["parameter"]
            required = list(dict.fromkeys([*registry[mcp_tool].get("required", []),
                                           *entry.get("required_parameters", [])]))
            file_inputs = file_input_parameters(entry, registry[mcp_tool], params)
            nested = params.get("parameters") or {}
            if not isinstance(nested, dict):
                raise ValueError(f"步骤 {step_number} 的生产者 parameters 必须是对象")
            owned = executor_owned_parameters(entry, registry[mcp_tool], params)
            controlled = sorted(owned.intersection(params) | {f"parameters.{key}" for key in nested
                                                               if f"parameters.{key}" in owned})
            if controlled:
                raise ValueError(
                    f"步骤 {step_number} 工具 {keyword} 不能设置执行器托管参数: {controlled}"
                )
            unknown = sorted(set(params) - set(registry[mcp_tool].get("params", {})))
            if unknown:
                raise ValueError(f"步骤 {step_number} 工具 {keyword} 包含未知参数: {unknown}")
            if (metadata_path and "metadata_csv" in entry.get("resource_parameters", [])
                    and "parameters" in registry[mcp_tool].get("params", {})):
                params["parameters"] = {"metadata_csv": metadata_path, **nested}

            dependencies = raw_step.get("depends_on") or []
            dependency_tokens = [
                step_output_tokens[number]
                for number in dependencies
                if number in step_output_tokens
            ]
            dependency_sources = list(dict.fromkeys(
                ARTIFACT_URI_PREFIX + token for token in dependency_tokens
            ))

            sources = list(dict.fromkeys([*(source_for_input(name) for name in input_names), *dependency_sources]))
            routes = entry["dispatch"]["routes"] if pending else [entry]
            requirements = [endpoint for route in routes
                            for endpoint in [route["primary_input"], *route.get("additional_inputs", [])]
                            if endpoint is route["primary_input"] or endpoint["parameter"] in route.get("required_parameters", [])]
            from src.type_planner import artifact_compatible

            for upstream in adapted:
                aliases = upstream.extra["publish_artifacts"]
                if not any(ARTIFACT_URI_PREFIX + alias in sources for alias in aliases):
                    continue
                producer = next(item for item in CATALOG_ENTRIES if upstream.tool in item["mcp_tools"])
                for condition in producer.get("conditional_outputs", []):
                    if any(artifact_compatible(condition["artifact_type"], kind)
                           for endpoint in requirements
                           for kind in [endpoint["artifact_type"], *endpoint.get("alternative_artifact_types", [])]):
                        upstream.extra.setdefault("required_output_options", {}).update(condition["when"])
                        for alias in aliases:
                            output_types[alias].add(condition["artifact_type"])
            ambiguous = {}

            def select_input(endpoint, options, *, required=True):
                return select_artifact_source(endpoint, options, output_types,
                                              required=required, ambiguous=ambiguous)

            if pending:
                if not sources and step_index == 0:
                    sources = [data_path]
                source = ""
            elif params.get(primary_input):
                source = params[primary_input]
            elif step_index == 0:
                source = _first_input_source(
                    input_names[0] if input_names else "", data_path=data_path,
                    primary_parameter=primary_input,
                )
            elif any(item["parameter"].startswith("parameters.") for item in entry.get("additional_inputs", [])) and dependency_sources:
                secondary = next(item for item in entry["additional_inputs"]
                                 if item["parameter"].startswith("parameters."))
                source = select_input({**entry["primary_input"],
                    "prefer_other_than": secondary["artifact_type"]}, sources)
            elif input_names:
                source = source_for_input(input_names[0])
            elif dependency_sources:
                source = select_input(entry["primary_input"], dependency_sources)
            else:
                source = ""
            input_binding = None
            if pending:
                required = []
            elif primary_input in COLLECTION_INPUTS:
                input_binding = {"parameter": primary_input, "source": source,
                                 "requires_rows": "rows" in required,
                                 "tool_name": mcp_tool}
            elif primary_input not in ambiguous:
                params[primary_input] = source

            # Bind additional required file inputs from the remaining logical input names.
            # output_dir is executor-owned; metadata_csv is injected from the CLI.
            if metadata_path and "metadata_csv" in registry[mcp_tool].get("params", {}):
                params.setdefault("metadata_csv", metadata_path)
            remaining_inputs = [name for name in input_names[1:]]
            bound_dependency_sources = {
                source_for_input(name) for name in input_names
            }
            remaining_inputs.extend(
                dependency_source for dependency_source in dependency_sources
                if dependency_source not in bound_dependency_sources
                and dependency_source != source
            )
            for required_name in required:
                if required_name in {primary_input, "output_dir", "metadata_csv"} or required_name not in file_inputs:
                    continue
                if required_name in params:
                    continue
                if remaining_inputs and input_names:
                    params[required_name] = source_for_input(remaining_inputs.pop(0))

            conditional_inputs = {}
            for endpoint in ([] if pending else entry.get("additional_inputs", [])):
                name = endpoint["parameter"]
                if endpoint.get("when"):
                    candidate = select_input(endpoint, [item for item in sources if item != source],
                                                       required=False)
                    if candidate:
                        conditional_inputs[name] = {"source": candidate, "when": endpoint["when"]}
                    continue
                if name.startswith("parameters."):
                    selected_source = select_input(
                        endpoint, [item for item in sources if item != source], required=False)
                    if selected_source:
                        params.setdefault("parameters", {}).setdefault(name.split(".", 1)[1], selected_source)
                    continue
                if name not in params and name != "metadata_csv":
                    candidates = [source_for_input(value) for value in remaining_inputs]
                    selected_source = (candidates[0] if input_names and candidates else
                        select_input(endpoint, candidates, required=name in required))
                    if selected_source:
                        params[name] = selected_source
            deferred = {primary_input} if input_binding else set()
            if primary_input == "table":
                deferred.update(MATRIX_DERIVED_PARAMETERS)
            elif primary_input == "labels":
                deferred.add("samples")

            internal_token = f"__step_{step_number}_tool_{tool_index + 1}"
            candidate_tools = [mcp_tool]
            for candidate_entry in CATALOG_ENTRIES:
                if (_entry_module(entry) not in _MODULE_ALTERNATIVE_CAPABILITIES
                        and _entry_module(candidate_entry) == _entry_module(entry)
                        and candidate_entry.get("stage") == entry.get("stage")
                        and candidate_entry.get("submodule", "") == entry.get("submodule", "")
                        and candidate_entry.get("support_status") == "supported"):
                    candidate_mcp = (candidate_entry.get("mcp_tools") or [""])[0]
                    if candidate_mcp in registry and candidate_mcp not in candidate_tools:
                        candidate_tools.append(candidate_mcp)
            for alternate_entry in alternate_tools:
                candidate_mcp = (alternate_entry.get("mcp_tools") or [""])[0]
                if (
                    _entry_module(alternate_entry) == _entry_module(entry)
                    and alternate_entry.get("submodule", "") == entry.get("submodule", "")
                    and candidate_mcp in registry
                    and candidate_mcp not in candidate_tools
                ):
                    candidate_tools.append(candidate_mcp)
            declared_candidates, alternative_parameters = _declared_alternatives(
                raw_step, entry, parameters=params, tool_parameters=tool_parameters,
                registry=registry, step_number=step_number,
                source_types=output_types.get(str(source).removeprefix(ARTIFACT_URI_PREFIX), set()),
                output_types=output_types, source_for_input=source_for_input,
            )
            candidate_tools.extend(name for name in declared_candidates if name not in candidate_tools)
            publish = [internal_token]
            if mode == "sequential" and tool_index == len(stage_entries) - 1 and trial_config is None:
                publish.extend(output_names)
            elif mode == "comparison":
                publish.extend(f"{name}#{keyword}" for name in output_names)
                if selected == keyword and trial_config is None:
                    publish.extend(output_names)
            elif trial_config is not None:
                # Trial outputs stay addressable by candidate only.  The executor publishes
                # the ordinary output aliases after an explicit selection is finalized.
                publish.extend(f"{name}#{keyword}" for name in output_names)
            if trial_config is not None:
                # Trial artifacts are diagnostic evidence, never formal manifest inputs.
                publish = []

            provenance = {
                ARTIFACT_URI_PREFIX + alias: {
                    "step_number": upstream.extra["massomics_step_number"],
                    "tool_name": upstream.tool, "description": upstream.extra["step_description"],
                    "artifact_types": sorted(output_types.get(alias, ())),
                    "reference": ARTIFACT_URI_PREFIX + alias,
                }
                for upstream in adapted for alias in upstream.extra["publish_artifacts"]
                if ARTIFACT_URI_PREFIX + alias in sources
            }
            adapted.append(Stage(
                stage=f"{stage}:{step_number}:{keyword}",
                mode="standard",
                task=f"Use {mcp_tool} for MassOmics step {step_number}",
                parameters=params,
                expected_output=str(raw_step.get("expected_output") or raw_step.get("expected_result") or ""),
                quality_check=str(raw_step.get("quality_check") or ""),
                tool=mcp_tool,
                extra={
                    "phase": str(raw_step.get("phase") or ""),
                    "massomics_step_number": step_number,
                    "massomics_stage": stage,
                    "massomics_mode": mode,
                    "depends_on": list(dependencies),
                    "dependency_artifacts": dependency_sources,
                    "source_provenance": provenance,
                    "ambiguous_inputs": {name: [provenance[ref] for ref in refs]
                                         for name, refs in ambiguous.items()},
                    "explicit_sources": [source_for_input(name) for name in input_names],
                    "dependency_sources": sources,
                    "conditional_inputs": conditional_inputs,
                    "pending_dispatch": pending,
                    "step_description": raw_step.get("description") or raw_step.get("purpose") or "",
                    "massomics_tool": keyword,
                    "step_tools": [item[1]["mcp_tools"][0] for item in stage_entries],
                    "step_model_aliases": [*output_names, *[f"__step_{step_number}_tool_{index + 1}"
                        for index in range(len(stage_entries))]],
                    "supervised_scope": raw_step.get("supervised_scope"),
                    "module": module,
                    "module_method": entry.get("entry_kind") == "module_method",
                    "submodule": str(entry.get("submodule") or ""),
                    "tool_selection_version": int(document.get("tool_selection_version") or 0),
                    "publish_artifacts": list(dict.fromkeys(publish)),
                    "tool_candidates": candidate_tools,
                    "resume_error": str(raw_step.get("resume_error") or ""),
                    "attempted_tool_names": list(raw_step.get("attempted_tool_names") or []),
                },
            ))
            if input_binding:
                adapted[-1].extra["module_input_binding"] = input_binding
            if alternative_parameters:
                adapted[-1].extra["alternative_tool_parameters"] = alternative_parameters
                if "input_artifact_type" in raw_step:
                    adapted[-1].extra["input_artifact_type"] = raw_step["input_artifact_type"]
                if "input_artifacts" in raw_step:
                    adapted[-1].extra["input_artifacts"] = {
                        role: {**binding, "source": source_for_input(binding["source"])}
                        for role, binding in raw_step["input_artifacts"].items()
                    }
            from src.type_planner import output_artifacts

            produced_types = output_artifacts(entry, params)
            if pending:
                produced_types = {route["primary_output"]["artifact_type"] for route in routes}
            for name in [internal_token, *publish]:
                output_types[name] = produced_types
            if trial_config is not None:
                adapted[-1].extra["trial"] = {
                    **trial_config,
                    "group": f"step_{step_number}",
                    "candidate": keyword,
                    "output_names": list(output_names),
                    "selected_output_tool": selected,
                }
            if mode == "comparison" and selected == keyword and trial_config is None:
                selected_token = internal_token
            step_token = internal_token if trial_config is None else None

        remember_output_aliases(
            output_names,
            selected_token if mode == "comparison" else step_token,
        )
        token = selected_token if mode == "comparison" else step_token
        if token:
            step_output_tokens[step_number] = token
    return adapted


def _input_source(name: str, *, step_index: int, data_path: str) -> str:
    if step_index == 0:
        if os.path.isabs(name) or os.path.exists(name):
            return name
        if os.path.isdir(data_path) or not os.path.splitext(data_path)[1]:
            return os.path.join(data_path, name)
        return name
    if os.path.isabs(name) or os.path.exists(name):
        return name
    return ARTIFACT_URI_PREFIX + name


def _first_input_source(name: str, *, data_path: str, primary_parameter: str) -> str:
    if primary_parameter == "input_dir" or not name:
        return data_path
    if os.path.isfile(data_path):
        return data_path
    if os.path.isabs(name) or os.path.exists(name):
        return name
    if os.path.isdir(data_path) or not os.path.splitext(data_path)[1]:
        return os.path.join(data_path, name)
    return name
