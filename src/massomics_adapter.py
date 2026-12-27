"""Adapt a MassOmics PlanDocument into MOA atomic execution stages."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from src.artifact_manifest import ARTIFACT_URI_PREFIX
from src.plan_parser import Stage
from src.module_handoff import (
    COLLECTION_INPUTS, executor_owned_parameters, external_ports, optional_session_files, session_files,
)
from src.tool_catalog import CATALOG_ENTRIES, dispatch_selection_error
from src.tool_registry import get_tool_registry


def select_artifact_source(endpoint, sources, output_types, *, required=True, ambiguous=None):
    from src.type_planner import artifact_compatible

    expected = [endpoint["artifact_type"], *endpoint.get("alternative_artifact_types", [])]
    excluded = endpoint.get("prefer_other_than")
    if excluded:
        preferred = [source for source in sources
                     if not any(artifact_compatible(kind, excluded)
                                for kind in output_types.get(str(source).removeprefix("artifact://"), set()))
                     and any(artifact_compatible(kind, wanted, required_fields=endpoint.get("required_fields", ()))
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
        artifact_compatible(actual, wanted, required_fields=endpoint.get("required_fields", ())) for actual in output_types.get(str(source).removeprefix("artifact://"), set())
        for wanted in expected)))
    if len(candidates) > 1 and ambiguous is not None:
        ambiguous[endpoint["parameter"]] = candidates
        return None
    if len(candidates) == 1:
        return candidates[0]
    if not candidates and not required:
        return None
    raise ValueError(f"Input {endpoint['parameter']} requires one unambiguous source; candidates={candidates}")


def is_massomics_plan(data: Any) -> bool:
    return isinstance(data, dict) and isinstance(data.get("steps"), list) and "goal" in data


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


def _entry_module(entry: dict[str, Any]) -> str:
    return entry["module"]


def _resolve_entry(stage: str, keyword: str, step_number: int) -> dict[str, Any]:
    from plan.type_repair import find_entry

    entry = find_entry(stage, keyword)
    if entry is None:
        raise ValueError(f"步骤 {step_number} 的工具不在规范目录中: {stage}/{keyword}")
    if entry["support_status"] != "supported":
        raise ValueError(f"步骤 {step_number} 的工具当前不可执行: {entry['keyword']}")
    return entry


def _check_configured_parameters(entry, params, registry, step_number):
    keyword = entry["keyword"]
    mcp_tool = entry["mcp_tools"][0]
    if mcp_tool not in registry:
        raise ValueError(f"步骤 {step_number} 映射的 MCP 工具未注册: {mcp_tool}")
    nested = params.get("parameters", {})
    if not isinstance(nested, dict):
        raise ValueError(f"步骤 {step_number} 的生产者 parameters 必须是对象")
    owned = executor_owned_parameters(entry, registry[mcp_tool], params)
    nested_owned = {key.removeprefix("parameters.") for key in owned if key.startswith("parameters.")}
    if entry.get("submodule") == "supervised" or entry.get("dispatch"):
        nested_owned.update(owned)
    controlled = sorted(owned.intersection(params) | {f"parameters.{key}" for key in nested_owned & nested.keys()})
    if controlled:
        raise ValueError(
            f"步骤 {step_number} 工具 {keyword} 不能设置执行器托管参数: {controlled}"
        )
    unknown = sorted(set(params) - set(registry[mcp_tool].get("params", {})))
    if unknown:
        raise ValueError(f"步骤 {step_number} 工具 {keyword} 包含未知参数: {unknown}")


def _require_outputs(stage, requirements, output_types, compatible):
    """Match conditional exports separately for each switchable producer."""
    candidates = stage.extra["tool_candidates"]
    for entry in CATALOG_ENTRIES:
        tool = entry["mcp_tools"][0]
        if tool not in candidates:
            continue
        for condition in entry.get("conditional_outputs", []):
            kind = condition["artifact_type"]
            if not any(compatible(kind, wanted) for port in requirements
                       for wanted in [port["artifact_type"], *port.get("alternative_artifact_types", [])]):
                continue
            options = stage.extra.setdefault("output_options_by_tool", {}).setdefault(tool, {})
            options.update(condition["when"])
            if tool == stage.tool:
                stage.extra["required_output_options"] = options
            for alias in stage.extra["publish_artifacts"]:
                output_types[alias].add(kind)


def adapt_massomics_plan(
    document: dict[str, Any],
    *,
    data_path: str,
    metadata_path: str = "",
    metadata_sources=(),
    registry: dict[str, Any] | None = None,
) -> list[Stage]:
    """Validate and expand MassOmics steps into deterministic MOA stages."""
    if not is_massomics_plan(document):
        raise ValueError("不是有效的 MassOmics PlanDocument：缺少 goal 或 steps")
    # An explicitly supplied empty registry is a deliberate capability boundary in tests
    # and callers; do not silently replace it with the live MCP registry.
    registry = get_tool_registry() if registry is None else registry
    from plan.route_validation import validate_route
    from plan.schema import execution_mode

    from copy import deepcopy
    from plan.type_repair import canonical_parameters
    canonical_route = deepcopy(document)
    for index, step in enumerate(canonical_route["steps"], 1):
        if not isinstance(step, dict):
            raise ValueError(f"步骤 {index} 必须是对象")
        tools = step.get("tools")
        if not isinstance(tools, list) or not tools or not all(isinstance(t, str) and t.strip() for t in tools):
            raise ValueError(f"步骤 {index} 的 tools 必须是非空字符串列表")
        stage = str(step.get("stage") or "").strip()
        step.setdefault("description", step.get("purpose") or stage)
        entries = [_resolve_entry(stage, name, step.get("step_number")) for name in tools]
        step["tool_parameters"] = canonical_parameters(step)
        step["tools"] = [entry["mcp_tools"][0] for entry in entries]
        if step.get("selected_output_tool"):
            step["selected_output_tool"] = _resolve_entry(stage, step["selected_output_tool"], step.get("step_number"))["mcp_tools"][0]
    profile = None
    mapped = any(isinstance(step.get("supervised_scope"), dict) and (
                     step["supervised_scope"].get("group_mapping") or step["supervised_scope"].get("permission"))
                 for step in canonical_route["steps"])
    if mapped and metadata_path:
        from src.tool_capabilities import statistical_metadata_groups
        groups, observed = statistical_metadata_groups(metadata_path)
        profile = {"biological_groups": list(dict.fromkeys(groups)), "control_groups": set(observed) - set(groups)}
    errors = validate_route(canonical_route, data_profile=profile).errors
    if errors:
        raise ValueError("; ".join(f"{error['type']}: {error['note']}" for error in errors))
    steps = canonical_route["steps"]
    for step in steps:
        step["depends_on"] = list(dict.fromkeys(step.get("depends_on") or []))
    if not steps:
        raise ValueError("MassOmics 计划为空：没有可执行步骤")

    adapted: list[Stage] = []
    prior_output_tokens: dict[str, list[str]] = {}
    step_output_tokens: dict[int, list[str]] = {}
    output_types: dict[str, set[str]] = {}

    def remember_output_aliases(names: list[str], tokens: list[str]) -> None:
        if not tokens:
            return
        for name in names:
            prior_output_tokens[name] = list(tokens)
            if os.path.isabs(name):
                prior_output_tokens[os.path.normpath(name)] = list(tokens)

    for step_index, raw_step in enumerate(steps):
        step_number = int(raw_step.get("step_number", step_index + 1))
        stage = str(raw_step.get("stage") or "").strip()
        tools = raw_step.get("tools") or []
        if not stage:
            raise ValueError(f"步骤 {step_number} 缺少 stage")
        version = document.get("tool_selection_version", 0)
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
        input_names = _names(raw_step.get("input_filename"), "input_filename", step_number)
        output_names = _names(raw_step.get("output_filename"), "output_filename", step_number)
        if not output_names:
            output_names = [f"step_{step_number}_output"]
        tool_parameters = raw_step["tool_parameters"]
        for candidate in entries:
            _check_configured_parameters(candidate, tool_parameters.get(candidate["keyword"], {}),
                                         registry, step_number)

        outputs = []

        def source_options_for_input(name: str) -> list[str]:
            tokens = prior_output_tokens.get(name.removeprefix(ARTIFACT_URI_PREFIX))
            if tokens is None and os.path.isabs(name):
                tokens = prior_output_tokens.get(os.path.normpath(name))
            if tokens:
                return [ARTIFACT_URI_PREFIX + token for token in tokens]
            if name.startswith(ARTIFACT_URI_PREFIX):
                return [name]
            return [_input_source(name, data_path=data_path)]

        stage_entries = list(zip(tools, entries))
        mode = execution_mode(raw_step.get("mode", "sequential"), entries[0]["module"], tools, version)
        choose_one = mode == "choice"
        if choose_one:
            # One stage carries all alternatives. Only B can authorize a call.
            if selected:
                stage_entries = [item for item in stage_entries if item[1]["keyword"] == selected]
            else:
                # Check the whole route with each proposed source before presenting choices.
                if raw_step.get("depends_on") or any(step_number in s["depends_on"] for s in steps):
                    def usable(option):
                        trial = deepcopy(canonical_route)
                        trial["steps"][step_index]["selected_output_tool"] = option["mcp_tools"][0]
                        return not validate_route(trial, data_profile=profile).errors

                    entries = [option for option in entries if usable(option)]
                    if not entries:
                        raise ValueError(f"步骤 {step_number} 没有同时满足上下游输入要求的候选工具")
                stage_entries = [(entries[0]["mcp_tools"][0], entries[0])]
        declared_module = str(raw_step.get("module") or "").strip()
        for tool_index, (_, entry) in enumerate(stage_entries):
            keyword = entry["keyword"]
            mcp_tool = entry["mcp_tools"][0]
            module = declared_module or _entry_module(entry)
            params = dict(tool_parameters.get(keyword, {}))
            from src.type_planner import effective_entry

            dispatched = bool(entry.get("dispatch"))
            pending = bool(dispatch_selection_error(entry, params))
            if not pending:
                entry = effective_entry(entry, params)
            primary_input = entry["primary_input"]["parameter"]
            required = list(dict.fromkeys([*registry[mcp_tool].get("required", []),
                                           *entry.get("required_parameters", [])]))
            nested = params.get("parameters", {})
            if (metadata_path and "metadata_csv" in entry.get("resource_parameters", [])
                    and "parameters" in registry[mcp_tool].get("params", {})):
                params["parameters"] = {"metadata_csv": metadata_path, **nested}

            dependencies = raw_step.get("depends_on") or []
            dependency_tokens = [
                token
                for number in dependencies
                for token in step_output_tokens.get(number, [])
            ]
            dependency_sources = list(dict.fromkeys(
                ARTIFACT_URI_PREFIX + token for token in dependency_tokens
            ))

            explicit_sources = [source for name in input_names for source in source_options_for_input(name)]
            sources = list(dict.fromkeys([*explicit_sources, *dependency_sources]))
            # A paired table is confirmed only at publication. An explicit
            # operation still owns its output type while its inputs are pending.
            routes = entry["dispatch"]["routes"] if pending else [entry]
            bind_later = pending or (
                dispatched and not sources and os.path.isdir(data_path)
                and any(port["parameter"] in required and port["parameter"] != "metadata_csv"
                        for port in entry.get("additional_inputs", []))
            ) or (
                bool(sources) and all(ref.startswith(ARTIFACT_URI_PREFIX) for ref in sources)
                and any(port["artifact_type"] in {"feature_table_csv", "annotation_csv"}
                        for port in entry.get("additional_inputs", []))
            )
            requirements = [endpoint for route in routes
                            for endpoint in [route["primary_input"], *route.get("additional_inputs", [])]
                            if endpoint is route["primary_input"] or endpoint["parameter"] in route.get("required_parameters", [])]
            from src.type_planner import artifact_compatible

            for upstream in adapted:
                aliases = upstream.extra["publish_artifacts"]
                if not any(ARTIFACT_URI_PREFIX + alias in sources for alias in aliases):
                    continue
                _require_outputs(upstream, requirements, output_types, artifact_compatible)
            ambiguous = {}

            def select_input(endpoint, options, *, required=True):
                return select_artifact_source(endpoint, options, output_types,
                                              required=required, ambiguous=ambiguous)

            candidate_sources = []
            if primary_input == "candidates" and any(ref.startswith(ARTIFACT_URI_PREFIX) for ref in sources):
                candidate_sources = [ref for ref in sources if select_input(
                    entry["primary_input"], [ref], required=False)]
                if not candidate_sources:
                    raise ValueError("缺少提供候选结构的上游步骤")
                source = candidate_sources[0]
            elif bind_later:
                if not sources:
                    sources = [data_path]
                source = ""
            elif params.get(primary_input):
                source = params[primary_input]
            elif not sources:
                source = data_path
            elif dependency_sources and any(
                    item["parameter"].removeprefix("parameters.") == "annotation_candidates_dir"
                    for item in entry.get("additional_inputs", [])):
                secondary = next(item for item in entry["additional_inputs"]
                                 if item["parameter"].removeprefix("parameters.") == "annotation_candidates_dir")
                source = select_input({**entry["primary_input"],
                    "prefer_other_than": secondary["artifact_type"]}, sources)
            elif input_names:
                candidates = source_options_for_input(input_names[0])
                source = (candidates[0] if len(candidates) == 1 and not candidates[0].startswith(ARTIFACT_URI_PREFIX) else
                          select_input(entry["primary_input"], candidates))
            elif dependency_sources:
                source = select_input(entry["primary_input"], dependency_sources)
            else:
                source = ""
            if (source == data_path and primary_input == "input_dir"
                    and entry["primary_input"]["artifact_type"] in {
                        "raw_mass_spectrometry_directory", "thermo_raw_directory", "mzml_directory",
                        "converted_mass_spectrometry_directory", "mzxml_directory", "cdf_directory"}):
                from src.acquisition_inputs import acquisition_root
                source = str(acquisition_root(source)) if source else source
            external_files = {}
            if not dependency_sources and not any(ref.startswith(ARTIFACT_URI_PREFIX) for ref in sources):
                if len(explicit_sources) > 1:
                    files = [Path(ref) for ref in explicit_sources]
                else:
                    root = explicit_sources[0] if explicit_sources else data_path
                    files = session_files(root, metadata_path, metadata_sources)
                if files:
                    choices = {f"input://{i}": str(path) for i, path in enumerate(files, 1)}
                    if bind_later:
                        external_files = choices
                    elif primary_input in COLLECTION_INPUTS or not entry.get("additional_inputs") or len(explicit_sources) < 2:
                        refs = external_ports(entry, choices).get(primary_input, [])
                        if len(refs) == 1:
                            source = choices[refs[0]]
                        elif len(refs) > 1:
                            external_files = choices
                            source = ""
            input_binding = None
            if bind_later:
                required = []
            elif primary_input in COLLECTION_INPUTS or (
                    primary_input == "matrix_csv" and (primary_input in ambiguous or
                    str(source).startswith(ARTIFACT_URI_PREFIX))):
                input_binding = {"parameter": primary_input, "source": source,
                                 "requires_rows": "rows" in required,
                                 "tool_name": mcp_tool}
                if candidate_sources:
                    input_binding["sources"] = candidate_sources
            elif primary_input not in ambiguous and not external_files:
                params[primary_input] = source

            if metadata_path and "metadata_csv" in registry[mcp_tool].get("params", {}):
                params["metadata_csv"] = metadata_path

            # External file lists are ordered by the explicit route ports. Artifact
            # references instead bind by type, regardless of dependency order.
            external = iter(item for item in explicit_sources[1:] if not item.startswith(ARTIFACT_URI_PREFIX))
            conditional_inputs = {}
            for endpoint in ([] if bind_later else entry.get("additional_inputs", [])):
                name = endpoint["parameter"]
                if endpoint["artifact_type"] == "id_mapping_csv":
                    continue
                if endpoint.get("when"):
                    candidate = select_input(endpoint, [item for item in sources if item != source],
                                                       required=False)
                    if candidate:
                        conditional_inputs[name] = {"source": candidate, "when": endpoint["when"]}
                    continue
                if (name not in required and name != "metadata_csv" and sources
                        and all(ref.startswith(ARTIFACT_URI_PREFIX) for ref in sources)):
                    options = [ref for ref in sources if ref != source]
                    candidate = select_input(endpoint, options, required=False)
                    if candidate:
                        ambiguous[name] = [candidate]
                    continue
                if name.startswith("parameters."):
                    selected_source = select_input(
                        endpoint, [item for item in sources if item != source], required=False)
                    if selected_source:
                        params.setdefault("parameters", {}).setdefault(name.split(".", 1)[1], selected_source)
                    continue
                if name not in params and name != "metadata_csv":
                    selected_source = next(external, None)
                    if not selected_source:
                        options = ([item for item in sources if item != source]
                                   if name == "annotation_candidates_dir" else sources)
                        selected_source = select_input(endpoint, options, required=name in required)
                    if selected_source:
                        params[name] = selected_source
            internal_token = f"__step_{step_number}_tool_{tool_index + 1}"
            fixed_tool = selected is not None or len(stage_entries) > 1
            candidate_tools = [mcp_tool]
            if choose_one and not selected:
                candidate_tools = [item["mcp_tools"][0] for item in entries]
                if missing := set(candidate_tools) - registry.keys():
                    raise ValueError(f"步骤 {step_number} 的候选工具未注册: {sorted(missing)}")
            publish = [internal_token]
            if mode == "comparison" or len(stage_entries) > 1:
                publish.extend(f"{name}#{keyword}" for name in output_names)
                if selected == keyword:
                    publish.extend(output_names)
            else:
                publish.extend(output_names)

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
                    "allow_replacement": not fixed_tool and raw_step.get("allow_replacement", False),
                    "depends_on": list(dependencies),
                    "dependency_artifacts": dependency_sources,
                    "source_provenance": provenance,
                    "ambiguous_inputs": {name: [provenance[ref] for ref in refs]
                                         for name, refs in ambiguous.items()},
                    "explicit_sources": explicit_sources,
                    "external_files": external_files,
                    "optional_files": optional_session_files(
                        routes, data_path, metadata_path, metadata_sources, external_files),
                    "dependency_sources": sources,
                    "conditional_inputs": conditional_inputs,
                    "pending_dispatch": bind_later,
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
                    "requires_tool_choice": choose_one and not selected,
                    "resume_error": str(raw_step.get("resume_error") or ""),
                    "switched_from": list(raw_step.get("switched_from") or []),
                    "attempted_tool_names": list(raw_step.get("attempted_tool_names") or []),
                },
            ))
            if choose_one and not selected:
                adapted[-1].extra["alternative_tool_parameters"] = {
                    option["mcp_tools"][0]: dict(tool_parameters[option["keyword"]])
                    for option in entries if tool_parameters.get(option["keyword"])
                }
            if input_binding:
                adapted[-1].extra["module_input_binding"] = input_binding
            from src.type_planner import output_artifacts

            produced_types = output_artifacts(entry, params)
            if pending:
                produced_types = {route["primary_output"]["artifact_type"] for route in routes}
            if choose_one and not selected:
                for option in entries:
                    options = tool_parameters.get(option["keyword"], {})
                    if dispatch_selection_error(option, options):
                        produced_types.update(r["primary_output"]["artifact_type"] for r in option["dispatch"]["routes"])
                    else:
                        produced_types.update(output_artifacts(option, options))
            for name in [internal_token, *publish]:
                output_types[name] = produced_types
            if mode == "comparison" or len(stage_entries) > 1:
                remember_output_aliases([f"{name}#{keyword}" for name in output_names], [internal_token])
                if selected is None or selected == keyword:
                    outputs.append(internal_token)
            else:
                outputs = [internal_token]

        step_output_tokens[step_number] = outputs
        remember_output_aliases(output_names, outputs)
    return adapted


def _input_source(name: str, *, data_path: str) -> str:
    path = Path(name)
    if path.is_absolute():
        return name
    root = Path(data_path)
    if not data_path or ".." in path.parts:
        raise ValueError(f"相对输入必须属于本次授权的输入范围: {name}")
    if root.is_file():
        if name != root.name:
            raise ValueError(f"本次只提供了文件 {root.name}，无法使用 {name}")
        return data_path
    candidate = root if path == Path(root.name) and not (root / path).exists() else root / path
    if not candidate.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"相对输入越过本次输入目录: {name}")
    return str(candidate)
