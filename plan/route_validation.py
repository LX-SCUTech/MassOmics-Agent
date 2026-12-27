"""Route-only validation shared by planning and execution adapters."""
from pathlib import Path
from typing import Any, get_args
from dataclasses import dataclass, field

from plan.schema import ExecutionMode, execution_mode, SupervisedScope, require_current_route, supervised_models
from plan.type_repair import find_entry
from src.tool_registry import planning_entries
from src.type_planner import artifact_compatible


@dataclass
class RouteValidationResult:
    errors: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    excluded_models: set[str] = field(default_factory=set)


def _check_requested_mapping(plan, scope, profile):
    permission = scope.permission
    mapping = scope.group_mapping
    if permission is None:
        if mapping:
            raise ValueError("分组映射缺少结构化授权，请重新审阅并确认分组范围")
        return
    records = (plan.get("method_trace") or {}).get("input_provenance", [])
    index = permission.source_index
    source = records[index] if isinstance(records, list) and index < len(records) else {}
    if not isinstance(source, dict):
        raise ValueError("授权来源记录不是有效消息")
    if (source.get("kind") not in {"user_input", "user_feedback"} or source.get("source") != "user"
            or not str(source.get("text", "")).strip()):
        raise ValueError("permission.source_index 必须指向 source_boundaries 中真实用户消息的零起始索引")
    groups = (profile or {}).get("biological_groups") or []
    allowed, protected = set(permission.allowed_groups), set(permission.protected_groups)
    controls = set((profile or {}).get("control_groups") or [])
    if (allowed & protected or (groups and (not allowed <= set(groups) or not protected <= set(groups) | controls))
            or any(not g.strip() for g in allowed | protected)):
        raise ValueError(f"分组范围冲突或超出 metadata 生物组 {groups}")
    last = max((i for i, row in enumerate(records) if isinstance(row, dict) and
                row.get("kind") == "user_feedback" and row.get("source") == "user"), default=index)
    if permission.mode in {"explicit", "conditional"} and last > index and permission.reviewed_through != last:
        raise ValueError(f"请结合用户修正重新判断是否撤销。保留授权时保留原来源，并标明 reviewed_through={last}")
    if permission.mode == "explicit":
        if not mapping or set(mapping) - allowed or any(v in protected for v in mapping.values()):
            raise ValueError("explicit 需要限定在 allowed_groups 的完整分组映射")
        if groups:
            scope.analysis_groups(groups, (profile or {}).get("control_groups", []))
            outside = set(groups) - allowed
            if outside.intersection(mapping.values()):
                raise ValueError("分组映射目标涉及未授权原组")
    elif mapping:
        raise ValueError("只有 explicit 授权可预先指定分组映射，条件式必须先保留原组")
    if permission.mode == "conditional" and (len(allowed) < 2 or not permission.condition.strip()):
        raise ValueError("conditional 需要列出至少两个可调生物组及可核验条件")


def profile_artifacts(profile: dict[str, Any] | None) -> set[str]:
    if not profile:
        return set()
    stage = str(profile.get("stage") or "")
    kinds = set(profile.get("kinds") or [])
    values = set()
    roles = profile.get("sample_roles") or {}
    if (roles.get("status") == "observed" and roles.get("value")
            and roles.get("source") and Path(roles["source"]).is_file()):
        values.add("sample_metadata_csv")
    if stage == "raw" or any(kind in kinds for kind in ("lcms_vendor_file", "lcms_vendor_dir")):
        values.add("raw_mass_spectrometry_directory")
        if profile.get("raw_vendors") == ["thermo"]:
            values.add("thermo_raw_directory")
    if stage == "converted" or "mzml" in kinds or any(kind.startswith("converted_") for kind in kinds):
        values.add("converted_mass_spectrometry_directory")
        for kind, artifact in (("converted_mzml", "mzml_directory"),
                               ("mzml", "mzml_directory"),
                               ("converted_mzxml", "mzxml_directory"),
                               ("converted_cdf", "cdf_directory")):
            if kind in kinds:
                values.add(artifact)
    if (not kinds and stage in {"table", "matrix", "peak"}) or kinds.intersection({"table_peak", "table_matrix", "feature_table"}) or any("feature_table" in kind for kind in kinds):
        values.add("feature_table_directory")
    if "table_quantitative_matrix" in kinds:
        values.add("quantitative_matrix")
    if "library_mgf" in kinds:
        values.update({"mgf_file", "spectra_directory"})
    if "table_statistics" in kinds:
        values.add("statistical_result_directory")
    if "table_annotated_statistics" in kinds:
        values.update({"statistical_result_directory", "annotated_feature_directory"})
    if "table_ranked" in kinds:
        values.add("ranked_feature_directory")
    if "table_importance" in kinds:
        values.add("feature_importance_directory")
    if "table_observations" in kinds:
        values.add("longitudinal_observation_table")
    if "table_candidates" in kinds:
        values.update({"annotation_candidate_table", "compound_annotation_directory"})
    if "table_pathway_hits" in kinds:
        values.add("annotated_compound_directory")
    if "table_annotation" in kinds:
        values.add("compound_annotation_directory")
    if "table_long_peaks" in kinds:
        values.add("peak_table_directory")
    if "table_annotated_matrix" in kinds:
        values.update({"feature_table_directory", "compound_annotation_directory"})
    if "statistical_result_directory" in values:
        values.add("statistical_result_csv")
    if stage == "processed_matrix":
        # The executor checks the selected view and actual axes before use.
        values.update({"processed_matrix", "processed_feature_sample_matrix"})
    mapping = profile.get("matrix_mapping") or {}
    if mapping.get("status") == "declared" and mapping.get("input_type") == "quantitative_matrix":
        values.difference_update({"feature_table_directory", "processed_matrix", "processed_feature_sample_matrix"})
        values.add("quantitative_matrix")
    return values


def _producer_output_types(producer_entries) -> set[str]:
    outputs: set[str] = set()
    for producer in producer_entries:
        outputs.add(producer["primary_output"]["artifact_type"])
        for key in ("additional_outputs", "conditional_outputs", "input_dependent_outputs"):
            outputs.update(port["artifact_type"] for port in producer.get(key) or [])
        outputs.update(
            route["primary_output"]["artifact_type"]
            for route in (producer.get("dispatch") or {}).get("routes") or []
        )
    # A paired CSV is a possible output here. ArtifactManifest.publish verifies
    # the actual feature identifiers and verify_feature_pair checks the MGF.
    if {"feature_table_directory", "mgf_file"} <= outputs:
        outputs.add("feature_table_csv")
    return outputs


def _expected_input_types(entries) -> list[str]:
    wanted: list[str] = []
    for entry in entries:
        for route in (entry.get("dispatch") or {}).get("routes") or [entry]:
            port = route.get("primary_input") or {}
            for name in [port.get("artifact_type"), *port.get("alternative_artifact_types", [])]:
                if name and name not in wanted:
                    wanted.append(name)
    return wanted


def _compatible_upstream_steps(entries, mode, current_pos, positions, producers) -> list[int]:
    candidates: list[int] = []
    for other, pos in positions.items():
        if pos >= current_pos:
            continue
        outs = _producer_output_types(producers[other])
        if not outs:
            continue
        checks = [_accepts_inputs(entry, outs) for entry in entries]
        if checks and (any(checks) if mode == "choice" else all(checks)):
            candidates.append(other)
    return sorted(candidates)


def _accepts_inputs(entry, supplied):
    """A dispatch is feasible if at least one complete route accepts these inputs."""
    for route in (entry.get("dispatch") or {}).get("routes") or [entry]:
        endpoints = [route["primary_input"], *(port for port in route.get("additional_inputs", [])
                     if port["parameter"] in route.get("required_parameters", [])
                     and port["parameter"] != "metadata_csv")]
        if all(any(artifact_compatible(actual, wanted, required_fields=port.get("required_fields", ()))
                   for actual in supplied
                   for wanted in [port["artifact_type"], *port.get("alternative_artifact_types", [])])
               for port in endpoints):
            return True
    return False


def validate_route(plan, *, data_profile=None, original_plan=None, completed_steps=None,
                   excluded_models=()):
    result = RouteValidationResult()

    def reject(kind, number=None, note=""):
        result.errors.append({"type": kind, "step": number, "note": note})

    if not isinstance(plan, dict):
        reject("structure", note="plan must be an object")
        return result
    try:
        require_current_route(plan)
        if original_plan is not None:
            require_current_route(original_plan)
    except ValueError as error:
        reject("historical_route", note=str(error))
        return result
    steps = plan.get("steps")
    if not str(plan.get("goal") or "").strip() or not isinstance(steps, list) or not steps:
        reject("structure", note="goal and steps are required")
        return result
    version = plan.get("tool_selection_version", 0)
    if type(version) is not int or version not in (0, 1, 2, 3):
        reject("tool_selection_version")
    entries = planning_entries()
    positions, modules, parents, output_owner, resolved = {}, {}, {}, {}, {}
    producers = {}
    enabled_models = set()

    def names(value):
        if isinstance(value, str):
            return [value] if value else []
        return value if isinstance(value, list) else []

    for position, step in enumerate(steps):
        if not isinstance(step, dict):
            reject("structure", note="steps must be objects")
            continue
        number = step.get("step_number")
        if type(number) is not int or number <= 0 or number in positions:
            reject("step_number", note="step numbers must be unique positive integers")
            continue
        positions[number] = position
        parents[number] = set()
        tools = step.get("tools")
        if not str(step.get("description") or step.get("purpose") or "").strip():
            reject("purpose", number)
        if not isinstance(tools, list) or not tools or any(not isinstance(tool, str) for tool in tools):
            reject("tools", number)
            tools = []
        if len(set(tools)) != len(tools):
            reject("duplicate_tool", number)
        matched = [item for tool in tools if (item := find_entry(None, tool, entries=entries))]
        from src.tool_catalog import resolve_dispatch_route
        from plan.schema import ObjectiveEvidence

        for i, entry in enumerate(matched):
            options = (step.get("tool_parameters") or {}).get(entry["mcp_tools"][0], {})
            selectors = (entry.get("dispatch") or {}).get("selector_parameters", ())
            if any(k in options for k in selectors):
                try:
                    route = resolve_dispatch_route(entry, options)
                    matched[i] = {**entry, **route, "dispatch": {}}
                except ValueError as exc:
                    reject("dispatch", number, str(exc))
        resolved[number] = matched
        if len({item["keyword"] for item in matched}) != len(matched) and len(set(tools)) == len(tools):
            reject("duplicate_tool", number)
        if len(matched) != len(tools):
            reject("unknown_tool", number)
        tool_modules = {entry.get("module") for entry in matched}
        if len(tool_modules) > 1:
            reject("mixed_module", number)
        module = next(iter(tool_modules), "")
        modules[number] = module
        if step.get("module") and step["module"] != module:
            reject("module_mismatch", number)
        if step.get("stage") and any(step["stage"] != entry["stage"] for entry in matched):
            reject("stage_mismatch", number)
        mode = execution_mode(step.get("mode", "sequential"), module, tools, version)
        if mode not in get_args(ExecutionMode) or type(step.get("allow_replacement", False)) is not bool:
            reject("mode", number)
        if mode in ("comparison", "choice") and len(tools) < 2:
            reject(mode, number, "择一或对比需要至少两个工具")
        selected = step.get("selected_output_tool")
        selected_entry = find_entry(None, selected, entries=entries) if isinstance(selected, str) else None
        if selected and selected_entry not in matched:
            reject("selected_output_tool", number)
        choose_one = mode == "choice"
        if data_profile and any("pre_statistics_qc_pipeline" in item["mcp_tools"] for item in matched):
            from src.tools.shared.acquisition import qc_applicability
            evidence = (data_profile.get("execution_evidence") or {}).get(str(number), [])
            sources = [item for item in evidence if item.get("producer_step") in step.get("depends_on", [])
                       and item.get("qc_applicability")]
            check = (sources[0]["qc_applicability"] if len(sources) == 1 else
                     {"status": "pending", "note": "多个上游矩阵，需先选择数据来源"} if sources else
                     qc_applicability(data_profile))
            if check["status"] != "ready":
                issue = {"type": "method_prerequisite", "step": number, **check}
                if check["status"] == "ineligible" and (not choose_one or selected_entry and "pre_statistics_qc_pipeline" in selected_entry["mcp_tools"]):
                    result.errors.append(issue)
                else:
                    result.warnings.append(issue)
        producers[number] = matched
        if selected_entry is not None:
            producers[number] = [selected_entry]
            if choose_one:
                resolved[number] = producers[number]
        for raw in step.get("objective_evidence") or []:
            try:
                claim = ObjectiveEvidence.model_validate(raw)
                available_types = [_producer_output_types([entry]) if not entry.get("dispatch") else set()
                                   for entry in producers[number]]
                if not available_types or not (all if choose_one else any)(
                        claim.artifact_type in types for types in available_types):
                    raise ValueError(f"{claim.objective}: {claim.artifact_type} 需要为分派工具指定 selectors，且属于已选方法输出 {[sorted(v) for v in available_types]}")
            except ValueError as exc:
                reject("objective_evidence", number, str(exc))
        models = supervised_models([entry["keyword"] for entry in matched])
        full_group = models.count("all_groups")
        if models or step.get("supervised_scope") is not None:
            try:
                raw_scope = step.get("supervised_scope")
                scope = SupervisedScope.model_validate(raw_scope if raw_scope is not None else {})
                disabled = set(excluded_models)
                if not scope.include_pls_da:
                    disabled.add("all_groups")
                if scope.opls_da_mode == "none":
                    disabled.add("two_groups")
                conflict = disabled.intersection(models)
                enabled_models.update(set(models) - conflict)
                if conflict:
                    result.excluded_models.update(conflict)
                    labels = "、".join(name for kind, name in (("all_groups", "PLS-DA"), ("two_groups", "OPLS-DA"))
                                      if kind in conflict)
                    raise ValueError(f"请移除已禁用的 {labels} 并修正相关依赖，禁止解除限制")
                if scope.group_mapping and (not full_group or full_group != len(matched)):
                    raise ValueError("分组合并或重命名只适用于单独的全组监督分析步骤")
                if scope.permission and (not full_group or (scope.permission.mode == "conditional" and len(matched) != 1)):
                    raise ValueError("permission 仅可设置在全组监督模型")
                if full_group:
                    _check_requested_mapping(plan, scope, data_profile)
                    if scope.permission and scope.permission.mode == "conditional" and not any(
                            entry.get("submodule") == "unsupervised" for prior, methods in resolved.items()
                            if prior != number for entry in methods):
                        raise ValueError("条件式合并需在原组监督模型前安排可比较的无监督样本分析，否则保持原组并说明限制")
                observed_groups = set((data_profile or {}).get("biological_groups") or [])
                if scope.opls_da_mode == "selected_pairs" and observed_groups and any(group not in observed_groups
                                           for pair in scope.selected_pairs for group in pair):
                    raise ValueError("所选组对包含 metadata 中不存在的组")
            except ValueError as error:
                reject("supervised_scope", number, str(error))
        for name in names(step.get("output_filename")):
            if name in output_owner:
                reject("duplicate_output_name", number, str(name))
            output_owner[name] = number
    # An independent, enabled step may legitimately use the same model.
    result.excluded_models.difference_update(enabled_models)
    profile = data_profile or {}
    available = profile_artifacts(profile) - {"sample_metadata_csv"}
    if "feature_table_directory" in available:
        # A supplied matrix can enter statistics directly. Only B verifies its view.
        available.update({"processed_matrix", "processed_feature_sample_matrix"})
    if len(positions) != len(steps):
        return result
    for step in steps:
        number = step["step_number"]
        dependencies = step.get("depends_on") or []
        if not isinstance(dependencies, list) or any(type(dependency) is not int for dependency in dependencies):
            reject("dependency", number)
            continue
        if len(set(dependencies)) != len(dependencies):
            result.warnings.append({"type": "duplicate_dependency", "step": number})
            dependencies = list(dict.fromkeys(dependencies))
            step["depends_on"] = dependencies
        combined = set(dependencies) | {output_owner[name] for name in names(step.get("input_filename")) if name in output_owner}
        for dependency in combined:
            if dependency not in positions:
                reject("dependency", number, "missing producer")
            elif positions[dependency] >= positions[number]:
                reject("forward_reference", number, str(dependency))
            else:
                parents[number].add(dependency)

    def ancestor(start, target, stop=None):
        pending, visited = list(parents[start]), set()
        while pending:
            number = pending.pop()
            if number in visited:
                continue
            visited.add(number)
            if modules[number] == stop:
                continue
            if modules[number] == target:
                return number
            pending.extend(parents[number])
        return None

    for step in steps:
        number = step["step_number"]
        module = modules[number]
        if module in {"01_ms_preprocessing", "02_pre_statistics"} and ancestor(number, module) is not None:
            reject("repeated_preprocessing", number)
        if module == "03_statistics" and ancestor(number, "01_ms_preprocessing", "02_pre_statistics") is not None:
            reject("missing_pre_statistics", number)
        explicit = names(step.get("input_filename"))
        external = any(name not in output_owner for name in explicit)
        supplied = set(available) if external or not parents[number] else set()
        for dependency in parents[number]:
            supplied.update(_producer_output_types(producers[dependency]))
        if not supplied:
            kinds = set(profile.get("kinds") or [])
            if kinds and kinds <= {"table_metadata", "invalid_mgf", "table_other"}:
                reject("input_type", number, "已检查的输入中没有可用的分析数据")
            continue
        if external and not available and not profile.get("kinds"):
            continue
        compatible = [_accepts_inputs(entry, supplied) for entry in resolved[number]]
        mode = execution_mode(step.get("mode", "sequential"), module, step.get("tools") or [], version)
        if compatible and not (any(compatible) if mode == "choice" else all(compatible)):
            expected = _expected_input_types(resolved[number])
            candidates = _compatible_upstream_steps(resolved[number], mode, positions[number], positions, producers)
            detail_parts = []
            if expected:
                detail_parts.append(f"需要 {expected}")
            if candidates:
                detail_parts.append(f"当前计划中步骤 {candidates} 可提供兼容输出")
            suffix = f"（{'；'.join(detail_parts)}）" if detail_parts else ""
            reject("input_type", number, f"输入类型 {sorted(supplied)} 无法满足该步骤{suffix}，请核对输入或上游依赖")
    multiple = len(profile.get("polarities") or []) >= 2 or len(profile.get("independent_datasets") or []) >= 2
    if not multiple:
        for module in ("01_ms_preprocessing", "02_pre_statistics"):
            branches = [number for number in positions if modules[number] == module]
            if len(branches) > 1 and all(ancestor(number, module) is None for number in branches):
                result.warnings.append({"type": "parallel_branch_notice", "module": module})
    if original_plan is not None:
        for key in ("goal", "constraints", "group_design_policy"):
            if plan.get(key) != original_plan.get(key):
                reject("locked_field", note=key)
        if (plan.get("method_trace") or {}).get("input_provenance", []) != (original_plan.get("method_trace") or {}).get("input_provenance", []):
            reject("locked_field", note="input_provenance")
        original_steps = {step["step_number"]: step for step in original_plan.get("steps", [])}
        new_steps = {step["step_number"]: step for step in steps}
        for number in original_steps.keys() | new_steps.keys():
            if (original_steps.get(number, {}).get("supervised_scope")
                    != new_steps.get(number, {}).get("supervised_scope")):
                reject("locked_field", number, "supervised_scope")
        for completed in completed_steps or []:
            number = completed.get("step_number")
            if new_steps.get(number) != original_steps.get(number):
                reject("completed_step", number)
    return result


def revision_issues(failures, profile, steps):
    """Keep B's original report separate from the verified current prerequisites."""
    observed = profile.get("execution_evidence") or {}
    targets = {step.step_number: step for step in steps}
    issues = []
    for failure in failures:
        number = failure.get("step")
        evidence = observed.get(str(number), [])
        step = targets.get(number)
        issue = dict(failure)
        if evidence and failure.get("tool_invoked") is False:
            issue["preflight_assessment"] = issue.pop("reason", "")
        if step and "pre_statistics_qc_pipeline" in step.tools and len(evidence) == 1:
            row = evidence[0]
            order = row.get("injection_order") or {}
            applicability = row.get("qc_applicability") or {}
            if (row.get("producer_step") in step.depends_on and order.get("status") == "observed"
                    and order.get("value") and not row.get("verification_issue")):
                issue["verified_prerequisites"] = {
                    "producer_step": row["producer_step"], "tool": row["tool"],
                    "order_source": order.get("method"), "order_verified": True,
                    "samples_with_order": len(order["value"]), "qc_applicability": applicability}
                if applicability.get("missing") == "single_batch" and failure.get("tool_invoked") is False:
                    # The original request stays in the receipt. A receives the measured cause.
                    issue.pop("preflight_assessment", None)
                    issue["reason"] = "已核实非空白样本的相对进样顺序与 QC 首尾覆盖。缺少单批证据。"
        issues.append(issue)
    return issues
