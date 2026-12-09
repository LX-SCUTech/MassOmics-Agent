"""类型感知的确定性计划修复。

设计原则（本轮系统性修复的核心）：
  **任何改写工具、改写输入、注入步骤的确定性逻辑，都必须先过一次类型图。**

类型图的两半：
  - 节点/端口：`src/tool_catalog.json`（每个工具的 primary_input / additional_inputs /
    primary_output / input_dependent_outputs / conditional_outputs）。
  - 兼容判定：`src.type_planner.artifact_compatible` / `output_artifacts`。

本模块只做"读图 + 判断 + 确定性建议"，不改判定规则本身（`src/type_planner.py` 不动）。
"""

from __future__ import annotations

import json
import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

import config as cfg
from plan.param_domains import check_value_type, normalize_param
from src.type_planner import artifact_compatible, effective_entry, output_artifacts

MATRIX_TYPES = frozenset({
    "feature_table_directory",
    "filtered_feature_table_directory",
    "aligned_feature_table_directory",
    "imputed_feature_table_directory",
    "batch_corrected_feature_table_directory",
})


@lru_cache(maxsize=4)
def _catalog(path: str | None = None) -> dict[str, Any]:
    try:
        with open(path or cfg.MOA_TOOL_CATALOG_PATH, encoding="utf-8") as catalog_file:
            data = json.load(catalog_file)
    except (OSError, json.JSONDecodeError):
        return {"stages": {}, "tools": []}
    return data if isinstance(data, dict) else {"stages": {}, "tools": []}


def catalog_entries() -> list[dict[str, Any]]:
    return [entry for entry in _catalog().get("tools", []) if isinstance(entry, dict)]


def entry_names(entry: dict[str, Any]) -> set[str]:
    return {
        str(entry.get("keyword") or ""),
        *(str(name) for name in entry.get("aliases") or []),
        *(str(name) for name in entry.get("mcp_tools") or []),
    } - {""}


def find_entry(stage: str, name: str) -> dict[str, Any] | None:
    """按 stage + 任意别名（keyword / MCP 名 / alias）查条目。"""
    if not name:
        return None
    for entry in catalog_entries():
        if str(entry.get("stage") or "") != stage:
            continue
        if str(name) in entry_names(entry):
            return entry
    # Case changes are mechanical spelling variants, never a fuzzy scientific
    # tool substitution. Ambiguous names remain unresolved.
    matches = [entry for entry in catalog_entries()
               if str(entry.get("stage") or "") == stage
               and str(name).strip().casefold() in {n.strip().casefold() for n in entry_names(entry)}]
    return matches[0] if len(matches) == 1 else None


def endpoints(entry: dict[str, Any], parameters: dict | None = None) -> list[dict[str, Any]]:
    dispatched = bool(entry.get("dispatch"))
    try:
        entry = effective_entry(entry, parameters)
    except ValueError:
        return []
    additional = entry.get("additional_inputs") or []
    if dispatched:
        additional = [item for item in additional
                      if item["parameter"] in entry.get("required_parameters", [])
                      or (parameters or {}).get(item["parameter"]) is not None]
    result = [dict(entry["primary_input"]), *additional]
    if ((parameters or {}).get("input_type") == "quantitative_matrix"
            and "quantitative_matrix" in result[0].get("alternative_artifact_types", [])):
        result[0]["artifact_type"] = "quantitative_matrix"
    return result


def normalize_reference_value(value: Any) -> Any:
    """Decode an unambiguous JSON string array, without inventing any paths."""
    if isinstance(value, str) and value.lstrip().startswith('['):
        try:
            decoded = json.loads(value)
        except (ValueError, TypeError):
            return value
        if isinstance(decoded, list) and all(isinstance(item, str) and item.strip() for item in decoded):
            return decoded
    return value


def as_names(value: Any) -> list[str]:
    value = normalize_reference_value(value)
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value]
    return []


def step_params(step: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    configured = step.get("tool_parameters") or {}
    if not isinstance(configured, dict):
        return {}
    for name in (entry.get("keyword"), *(entry.get("mcp_tools") or []), *(entry.get("aliases") or [])):
        values = configured.get(name)
        if isinstance(values, dict):
            return values
    matches = [value for name, value in configured.items()
               if isinstance(value, dict) and find_entry(str(entry.get("stage") or ""), str(name)) == entry]
    if len(matches) == 1:
        return matches[0]
    return {}


def step_entries(step: dict[str, Any]) -> list[dict[str, Any]]:
    stage = str(step.get("stage") or "")
    return [
        entry for entry in (find_entry(stage, str(tool)) for tool in step.get("tools") or [])
        if entry is not None
    ]


def bind_profile_source(data_path: str, artifacts: set[str],
                        matrix_mapping: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """Bind inspected facts to the exact original source, never arbitrary CSVs."""
    if not data_path:
        return {}
    binding: dict[str, Any] = {"artifact_types": sorted(artifacts)}
    mapping = matrix_mapping or {}
    if mapping.get("status") == "declared" and mapping.get("matrix_schema"):
        binding["matrix_schema"] = mapping.get("source") or mapping["matrix_schema"]
    return {str(Path(data_path).resolve()): binding}


def normalization_source_facts(step: dict[str, Any], parameters: dict | None = None, *,
                               source_bindings: dict[str, dict[str, Any]] | None = None,
                               prior_outputs=()) -> dict[str, Any]:
    """Observe only this bound matrix; future outputs never borrow raw-source facts."""
    from src.quantitative_matrix import SCHEMA_FILE, resolve_quantitative_matrix

    parameters = parameters or {}
    bindings = source_bindings or {}
    metadata = parameters.get("metadata_csv") or parameters.get("metadata_path")
    names = [name for name in as_names(step.get("input_filename"))
             if not metadata or Path(name).resolve() != Path(metadata).resolve()]
    prior = {str(Path(name).resolve()) for name in prior_outputs}
    matched = []
    for name in names:
        key = str(Path(name).resolve())
        binding = bindings.get(key) or {}
        if key in prior and binding.get("status") != "observed":
            return {"status": "unavailable", "reason": "producer input not observed/materialized",
                    "logical_input": name}
        if binding.get("status") in {"binding_conflict", "invalid_matrix_contract"}:
            return {"status": binding["status"], "reason": binding.get("reason", "source binding rejected")}
        if "quantitative_matrix" in binding.get("artifact_types", []):
            matched.append((name, binding))
    if len(matched) != 1:
        return {"status": "binding_conflict" if len(matched) > 1 else "unavailable",
                "reason": "normalization needs one explicitly bound quantitative matrix"}
    name, binding = matched[0]
    source = Path(binding.get("source_path") or name)
    explicit_input = parameters.get("input_dir")
    if explicit_input and Path(explicit_input).resolve() not in {Path(name).resolve(), source.resolve()}:
        return {"status": "binding_conflict", "reason": "input_dir conflicts with the step's bound source"}
    if source.is_dir():
        source = next((source / filename for filename in
                       ("feature_table.csv", "feature_table_filtered_imputed.csv")
                       if (source / filename).is_file()), source)
    if not source.is_file():
        return {"status": "unavailable", "reason": "bound quantitative matrix is not materialized",
                "source_path": str(source)}
    schema = parameters.get("matrix_schema")
    if schema is None:
        schema = binding.get("matrix_schema")
    try:
        watched = {source.resolve(), source.parent.resolve() / SCHEMA_FILE}
        if metadata:
            watched.add(Path(metadata).resolve())
        if isinstance(schema, (str, Path)) and not str(schema).lstrip().startswith("{"):
            watched.add(Path(schema).resolve())
        hashes = {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in watched if path.is_file()}
        _frame, _samples, details = resolve_quantitative_matrix(
            source, matrix_schema=schema, metadata_path=metadata)
        if any(not Path(path).is_file() or hashlib.sha256(Path(path).read_bytes()).hexdigest() != digest
               for path, digest in hashes.items()):
            return {"status": "binding_conflict", "reason": "bound matrix/schema/metadata changed during inspection"}
        source_hash = hashes[str(source.resolve())]
        if binding.get("source_sha256") and binding["source_sha256"] != source_hash:
            return {"status": "binding_conflict", "reason": "bound source hash no longer matches inspection"}
        return {"status": "verified", "source_path": details["source_path"],
                "source_sha256": source_hash, "matrix_schema": details["matrix_schema"],
                "quantity": details["quantity"], "intensity_scale": details["intensity_scale"],
                "internal_standard_ids": details["internal_standard_ids"]}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {"status": "invalid_matrix_contract", "source_path": str(source),
                "reason": f"{type(exc).__name__}: {exc}"}


def resolve_flow(
    steps: list[dict[str, Any]], profile_artifacts: set[str] | None = None,
    *, source_bindings: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, tuple[int, str]]]:
    """按 `validate_plan` 的语义逐步骤传播产物类型。

    Returns
        (per_step, declared)
        per_step[i] = {"input_types", "output_types", "entries", "step"}
        declared[output_filename] = (step_number, tool)
    """
    declared: dict[str, set[str]] = {}
    producers: dict[str, tuple[int, str]] = {}
    current: set[str] = set(profile_artifacts or ())
    per_step: list[dict[str, Any]] = []
    for position, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        entries = step_entries(step)
        input_names = as_names(step.get("input_filename"))
        referenced = {artifact for name in input_names for artifact in declared.get(name, set())}
        bound_inputs = [source_bindings.get(str(Path(name).resolve()), {})
                        for name in input_names if name not in declared] if source_bindings is not None else []
        if source_bindings is not None:
            # An unrelated producer does not erase inspected source identity.
            # Declared outputs (including invalid/untyped ones) take precedence;
            # metadata and uninspected paths never borrow the primary input type.
            step_input = referenced | {artifact for binding in bound_inputs
                                       for artifact in binding.get("artifact_types", [])}
        else:
            step_input = referenced if declared else (referenced or set(current))
        outputs: set[str] = set()
        for entry in entries:
            outputs |= output_artifacts(entry, step_params(step, entry), input_artifacts=step_input)
        mode = step.get("mode", "sequential")
        if mode == "comparison":
            selected = step.get("selected_output_tool")
            selected_entry = find_entry(str(step.get("stage") or ""), str(selected)) if selected else None
            current = (
                set(output_artifacts(selected_entry, step_params(step, selected_entry),
                                     input_artifacts=step_input))
                if selected_entry else set(outputs)
            )
        else:
            current = set(outputs)
        per_step.append({
            "position": position,
            "step": step,
            "entries": entries,
            "input_types": set(step_input),
            "produced_input_types": referenced,
            "source_bindings": bound_inputs,
            "output_types": set(current),
        })
        tool_label = ", ".join(str(tool) for tool in step.get("tools") or [])
        for name in as_names(step.get("output_filename")):
            declared[name] = set(current)
            producers[name] = (int(step.get("step_number") or position + 1), tool_label)
    return per_step, producers


def potential_output_types(
    steps: list[dict[str, Any]], position: int, profile_artifacts: set[str] | None = None,
) -> set[str]:
    """某一步"按需开启条件产物后"可能产出的全部类型（用于找可用的上游来源）。"""
    per_step, _ = resolve_flow(steps, profile_artifacts)
    item = next((entry for entry in per_step if entry["position"] == position), None)
    if item is None:
        return set()
    types = set(item["output_types"])
    for entry in item["entries"]:
        types.update(str(condition["artifact_type"]) for condition in entry.get("conditional_outputs") or [])
    return types


def find_producer(
    steps: list[dict[str, Any]], artifact_type: str, profile_artifacts: set[str] | None = None,
) -> tuple[str, int] | None:
    """返回最近一个能产出（含按需开关）`artifact_type` 的步骤 (output_filename, step_number)。"""
    for position in range(len(steps) - 1, -1, -1):
        step = steps[position]
        if not isinstance(step, dict):
            continue
        names = as_names(step.get("output_filename"))
        if not names:
            continue
        types = potential_output_types(steps, position, profile_artifacts)
        if any(artifact_compatible(actual, artifact_type) for actual in types):
            return names[0], int(step.get("step_number") or position + 1)
    return None


def matrix_producer(
    steps: list[dict[str, Any]], profile_artifacts: set[str] | None = None,
) -> tuple[str, int] | None:
    """返回最近一个能产出跨样本矩阵（feature_table_directory 兼容）的步骤。"""
    for position in range(len(steps) - 1, -1, -1):
        types = potential_output_types(steps, position, profile_artifacts)
        if not any(artifact_compatible(actual, "feature_table_directory") for actual in types):
            continue
        names = as_names((steps[position] or {}).get("output_filename"))
        if names:
            return names[0], int((steps[position] or {}).get("step_number") or position + 1)
    return None


def downstream_requirements(
    steps: list[dict[str, Any]], position: int, output_names: list[str],
) -> list[dict[str, Any]]:
    """后续步骤中，直接引用 `output_names` 的输入端口需求。"""
    requirements: list[dict[str, Any]] = []
    if not output_names:
        return requirements
    wanted = set(output_names)
    for downstream_position in range(position + 1, len(steps)):
        step = steps[downstream_position]
        if not isinstance(step, dict):
            continue
        input_names = as_names(step.get("input_filename"))
        if not wanted.intersection(input_names):
            continue
        for entry in step_entries(step):
            for index, endpoint in enumerate(endpoints(entry, step_params(step, entry))):
                name = input_names[index] if index < len(input_names) else ""
                if name and name in wanted:
                    requirements.append({
                        "step": step.get("step_number"),
                        "tool": entry.get("keyword"),
                        "parameter": endpoint.get("parameter"),
                        "artifact_type": endpoint.get("artifact_type"),
                    })
                    # A pass-through filter cannot turn per-run peaks into an aligned
                    # matrix. Propagate its conditional matrix contract back to the
                    # producer instead of choosing a superficially compatible tool.
                    dependents = entry.get("input_dependent_outputs") or []
                    if dependents:
                        later = downstream_requirements(
                            steps, downstream_position, as_names(step.get("output_filename"))
                        )
                        primary = entry["primary_output"]["artifact_type"]
                        for need in later:
                            if artifact_compatible(primary, need["artifact_type"]):
                                continue
                            for dependent in dependents:
                                if artifact_compatible(dependent["artifact_type"], need["artifact_type"]):
                                    requirements.append({**need, "artifact_type": dependent["input_artifact_type"]})

    return requirements


def _requirements_met(output_types: set[str], requirements: list[dict[str, Any]]) -> tuple[bool, str]:
    for requirement in requirements:
        expected = requirement["artifact_type"]
        if not any(artifact_compatible(actual, expected) for actual in output_types):
            return False, (
                f"step {requirement['step']} 的 {requirement.get('tool')} 需要 "
                f"{expected}，候选只产出 {sorted(output_types)}"
            )
    return True, ""


def _params_enabling_conditional_outputs(
    entry: dict[str, Any], params: dict[str, Any], input_types: set[str],
    requirements: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """若只差某个参数开关就能满足下游，返回补全后的参数。"""
    if not requirements:
        return dict(params)
    base = dict(params)
    if _requirements_met(output_artifacts(entry, base, input_artifacts=input_types), requirements)[0]:
        return base
    for condition in entry.get("conditional_outputs") or []:
        when = condition.get("when") or {}
        if not when:
            continue
        # A chooses the scientific workflow; output completion may only enable
        # exports for an already selected workflow, never switch its algorithm.
        from copy import deepcopy
        from src.type_planner import _parameter_value

        workflow_key = next((key for key in when if key.split(".")[-1] == "workflow"), None)
        if workflow_key and _parameter_value(base, workflow_key) != when[workflow_key]:
            continue
        candidate = deepcopy(base)
        for key, value in when.items():
            target = candidate
            parts = key.split(".")
            for part in parts[:-1]:
                target = target.setdefault(part, {})
            target[parts[-1]] = value
        if _requirements_met(output_artifacts(entry, candidate, input_artifacts=input_types), requirements)[0]:
            return candidate
    return None


def evaluate_candidate(
    entry: dict[str, Any], step: dict[str, Any], input_types: set[str],
    output_names: list[str], requirements: list[dict[str, Any]],
) -> tuple[bool, dict[str, Any], str]:
    """判断候选工具能否（在必要时补开关后）满足直接下游。"""
    params = step_params(step, entry)
    enriched = _params_enabling_conditional_outputs(entry, params, input_types, requirements)
    if enriched is None:
        outputs = output_artifacts(entry, params, input_artifacts=input_types)
        ok, reason = _requirements_met(outputs, requirements)
        return False, params, reason or "候选无法通过补参数满足下游"
    ok, reason = _requirements_met(
        output_artifacts(entry, enriched, input_artifacts=input_types), requirements
    )
    if not ok:
        return False, enriched, reason
    return True, enriched, ""


def choose_tool(
    steps: list[dict[str, Any]], position: int, preferences: list[str],
    *, profile_artifacts: set[str] | None = None,
    extra_requirements: list[dict[str, Any]] | None = None,
    runtime_facts: dict[str, dict[str, Any]] | None = None,
    source_bindings: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """按硬契约筛选；保留 A 的合法选择，多条可行替代交回 A。

    extra_requirements 用于表达"工作流层面的额外需求"，例如 skill 要求后续必须有
    library_matching / network_analysis，就需要该步能产出 mgf_file。

    Returns dict with keys: tool / entry / params / changed / reason / kept_reason
    """
    per_step, _ = resolve_flow(steps, profile_artifacts, source_bindings=source_bindings)
    target = next((item for item in per_step if item["position"] == position), None)
    if target is None:
        return {"tool": None, "reason": "步骤不存在"}
    step = target["step"]
    stage = str(step.get("stage") or "")
    current_tools = [str(tool) for tool in step.get("tools") or []]
    current = current_tools[-1] if current_tools else ""
    output_names = as_names(step.get("output_filename"))
    requirements = downstream_requirements(steps, position, output_names)
    if extra_requirements:
        requirements = [*requirements, *extra_requirements]
    input_types = target["input_types"]

    ordered: list[str] = []
    for name in preferences:
        if name and name not in ordered:
            ordered.append(name)
    if current and current not in ordered:
        ordered.append(current)
    for entry in catalog_entries():
        if entry.get("stage") == stage and entry.get("keyword") not in ordered:
            ordered.append(entry["keyword"])

    failures: list[str] = []
    feasible: list[dict[str, Any]] = []
    for name in ordered:
        entry = find_entry(stage, name)
        if entry is None:
            failures.append(f"{name}: 不在 catalog 的 {stage} 阶段")
            continue
        if entry.get("support_status") != "supported":
            failures.append(f"{name}: support_status={entry.get('support_status')}")
            continue
        capability = (runtime_facts or {}).get(entry["keyword"], {})
        if capability.get("status") == "unavailable":
            failures.append(f"{name}: missing runtime dependency: {capability.get('reasons', [])}")
            continue
        configured = step_params(step, entry)
        proposals = [configured]
        primary = entry["primary_input"]
        # Discovery may propose an explicitly declared alternative port. It
        # never silently validates or applies that parameter change to a plan.
        if ("quantitative_matrix" in primary.get("alternative_artifact_types", [])
                and "quantitative_matrix" in input_types
                and configured.get("input_type") != "quantitative_matrix"):
            schemas = [binding["matrix_schema"] for binding in target["source_bindings"]
                       if "quantitative_matrix" in binding.get("artifact_types", [])
                       and binding.get("matrix_schema")]
            if len(schemas) == 1 or "quantitative_matrix" in target["produced_input_types"]:
                proposal = {**configured, "input_type": "quantitative_matrix"}
                if len(schemas) == 1 and not configured.get("matrix_schema"):
                    proposal["matrix_schema"] = schemas[0]
                proposals.append(proposal)
        compatible = [params for params in proposals if all(
            any(artifact_compatible(actual, endpoint["artifact_type"]) for actual in input_types)
            for endpoint in endpoints(entry, params))]
        missing_inputs = [
            endpoint["artifact_type"] for endpoint in endpoints(entry, step_params(step, entry))
            if not any(artifact_compatible(actual, endpoint["artifact_type"]) for actual in input_types)
        ]
        if not compatible:
            failures.append(f"{name}: 输入不匹配（需要 {missing_inputs}，实际 {sorted(input_types)}）")
            continue
        proposed = compatible[0]
        candidate_step = {**step, "tool_parameters": {entry["keyword"]: proposed}}
        ok, params, reason = evaluate_candidate(entry, candidate_step, input_types, output_names, requirements)
        if not ok:
            failures.append(f"{name}: {reason}")
            continue
        source_applicability = {}
        if "normalize_quantitative_matrix" in entry.get("mcp_tools", []):
            from src.tool_capabilities import matrix_normalization_capability_issues

            prior_outputs = [output for previous in steps[:position]
                             for output in as_names(previous.get("output_filename"))]
            source_facts = normalization_source_facts(step, params,
                source_bindings=source_bindings, prior_outputs=prior_outputs)
            issues = matrix_normalization_capability_issues(params, source_facts=source_facts)
            if issues:
                failures.append(f"{name}: " + json.dumps(issues, ensure_ascii=False))
                continue
            source_applicability = {
                "requires_source_validation": source_facts.get("status") != "verified",
                "source_facts": source_facts,
            }
        feasible.append({
            "tool": entry["keyword"],
            "entry": entry,
            "params": params,
            "requires_parameter_repair": proposed != configured,
            **source_applicability,
            "changed": entry["keyword"] != current and proposed == configured,
            "reason": ("候选需要A显式选择输入分支/映射并重新校验" if proposed != configured
                       else "" if entry["keyword"] != current else "当前工具已满足下游，无需改写"),
            "kept_reason": "already_compatible" if entry["keyword"] == current and proposed == configured else "",
        })
    # Keep A's existing valid choice. Order is never scientific evidence.
    kept = next((item for item in feasible if not item["requires_parameter_repair"]
                 and not item.get("requires_source_validation")
                 and item["tool"] == (find_entry(stage, current) or {}).get("keyword")), None)
    if kept:
        return {**kept, "candidates": feasible, "rejected_reasons": failures}
    if (len(feasible) == 1 and not feasible[0]["requires_parameter_repair"]
            and not feasible[0].get("requires_source_validation")):
        return {**feasible[0], "reason": "Only candidate meeting hard contracts", "candidates": feasible,
                "rejected_reasons": failures}
    return {"tool": None, "entry": None, "params": {}, "changed": False,
            "status": "unresolved" if feasible else "blocked", "candidates": feasible,
            "rejected_reasons": failures,
            "reason": ("Candidate applicability requires materialized source validation; A must decide"
                       if any(item.get("requires_source_validation") for item in feasible)
                       else "Multiple feasible candidates; A must decide" if feasible
                       else "；".join(failures) or "无可用候选")}



@lru_cache(maxsize=1)
def _registry() -> dict[str, Any]:
    try:
        from src.tool_registry import get_tool_registry

        return get_tool_registry()
    except Exception:  # noqa: BLE001 - 无注册表时退化为"不过滤参数"
        return {}


def accepted_params(tool_name: str) -> set[str]:
    """该 MCP 工具接受的参数名（换工具时用它剔除不属于新工具的参数）。"""
    params = (_registry().get(tool_name) or {}).get("params") or {}
    return set(params) if isinstance(params, dict) else set()


def apply_tool_choice(step: dict[str, Any], choice: dict[str, Any]) -> dict[str, Any]:
    """把 choose_tool 的结果写回步骤（工具名、参数键、selected_output_tool）。

    Returns
        {"applied": bool, "dropped_params": [...]} —— 被剔除的参数属于旧工具，不能带给新工具。
    """
    if not choice.get("changed") or not choice.get("tool"):
        return {"applied": False, "dropped_params": []}
    old_tools = [str(tool) for tool in step.get("tools") or []]
    stage = str(step.get("stage") or "")
    new_entry = choice["entry"]
    new_name = choice["tool"]
    mcp_names = [str(name) for name in new_entry.get("mcp_tools") or []]
    display = mcp_names[0] if len(mcp_names) == 1 else new_name

    parameters = step.get("tool_parameters")
    parameters = parameters if isinstance(parameters, dict) else {}
    carried: dict[str, Any] = {}
    for old in old_tools:
        old_entry = find_entry(stage, old) or {}
        names = {old, str(old_entry.get("keyword") or "")}
        names.update(str(name) for name in old_entry.get("mcp_tools") or [])
        names.update(str(name) for name in old_entry.get("aliases") or [])
        names.discard("")
        for key in sorted(names):
            values = parameters.get(key)
            if isinstance(values, dict):
                carried = {**carried, **values}
                parameters.pop(key, None)

    allowed = accepted_params(display)
    kept = {key: value for key, value in carried.items() if not allowed or key in allowed}
    dropped = sorted(set(carried) - set(kept))
    merged = {
        **kept,
        **{key: value for key, value in (choice.get("params") or {}).items()
           if not allowed or key in allowed},
    }
    parameters[display] = merged
    step["tool_parameters"] = parameters
    step["tools"] = [display]
    if step.get("selected_output_tool"):
        step["selected_output_tool"] = display
    evidence = step.get("parameter_evidence")
    if isinstance(evidence, list):
        for item in evidence:
            if isinstance(item, dict) and str(item.get("tool")) in set(old_tools):
                item["tool"] = display
    return {"applied": True, "dropped_params": dropped}


def sanitize_tool_parameters(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """删除 MCP 工具不接受的参数，并归一化参数值；记录每一项改动（不是静默丢弃）。

    规划模型经常凭语义发明参数名（例如给 MetNormalizer 写 `qc_value`）。这类参数进不了
    执行器，若静默留下会让「计划声称的参数」与「实际执行的参数」分叉；若直接让规划失败，
    又会因为模型每轮都可能再犯而耗尽修订轮次。这里做确定性清理并把结果写进 method_trace，
    同时删除对应的 parameter_evidence，保证计划不声称使用了未生效的参数。

    另外做**参数值域归一化**（plan/param_domains）：模型常把枚举值写成常见别名，例如
    CAMERA 的 `polarity` 写成 `"POS"`（工具只接受 `"positive"`）。run_20260916_161223
    正是因此让第 3 步失败、下游 4 步因 artifact 链断裂全部跳过。归一化在此完成（计划层
    是显式清洗步骤）；真非法值**不**在此改动，留给 plan/schema.py 的 validator 报错，
    避免"校验器偷偷改值"导致落盘计划与内存计划分叉。

    还做**参数值类型回退**（MCP 注册表 schema 驱动）：integer 参数收到小数（例如
    MetNormalizer 的 `multiple=1.5`）时值域表无法表达，回退注册表默认值并同样留痕
    ——见 run_20260917_144141 的四道门全放行分析。
    """
    changes: list[dict[str, Any]] = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        parameters = step.get("tool_parameters")
        if not isinstance(parameters, dict):
            continue
        stage = str(step.get("stage") or "")
        for tool_name in step.get("tools") or []:
            entry = find_entry(stage, str(tool_name))
            if entry is None:
                continue
            mcp_names = [str(name) for name in entry.get("mcp_tools") or []]
            display = mcp_names[0] if len(mcp_names) == 1 else str(entry.get("keyword") or "")
            values = parameters.get(display)
            if not isinstance(values, dict):
                values = parameters.get(str(entry.get("keyword") or ""))
            if not isinstance(values, dict):
                continue

            # —— 1. 删除工具不接受的参数名 ——
            allowed = accepted_params(display)
            unknown = sorted(key for key in values if key not in allowed) if allowed else []
            if unknown:
                for key in unknown:
                    values.pop(key, None)
                evidence = step.get("parameter_evidence")
                if isinstance(evidence, list):
                    step["parameter_evidence"] = [
                        item for item in evidence
                        if not (
                            isinstance(item, dict)
                            and str(item.get("tool")) in {display, str(entry.get("keyword") or "")}
                            and str(item.get("parameter")) in set(unknown)
                        )
                    ]
                changes.append({
                    "type": "drop_unknown_parameters",
                    "step": step.get("step_number"),
                    "tool": entry.get("keyword"),
                    "dropped": unknown,
                })

            # —— 2. 归一化参数值（合法别名 → 规范值；真非法值留待 validator 报错）——
            normalized: dict[str, Any] = {}
            for key, value in list(values.items()):
                try:
                    new_value = normalize_param(display, key, value)
                except ValueError:
                    continue
                if new_value != value:
                    values[key] = new_value
                    normalized[key] = {"from": value, "to": new_value}
            if normalized:
                changes.append({
                    "type": "normalize_parameter_values",
                    "step": step.get("step_number"),
                    "tool": entry.get("keyword"),
                    "normalized": normalized,
                })

            # —— 3. 归一化参数值类型（注册表 schema 驱动）——
            # run_20260917_144141：规划把 MetNormalizer 的 multiple（签名 int = 5，
            # 语义"取 top-N 个最相关 QC 峰"）写成 1.5。值域表无法表达"整数"，
            # 计划层三道门与执行层一道门全部放行，FastMCP 抛 int_from_float，
            # 第 5 步未执行、下游 3 步连锁跳过。
            # 处置与参数名清理一致：确定性回退到注册表默认值并记录到 method_trace，
            # 同时删除对应的 parameter_evidence，保证"计划声称的参数"="实际执行的参数"。
            # 无默认值可用时才留给 validator 报错（触发规划修订）。
            schema_params = (_registry().get(display) or {}).get("params") or {}
            retyped: dict[str, Any] = {}
            numeric_strings: dict[str, Any] = {}
            for key, value in list(values.items()):
                schema = schema_params.get(key)
                if not isinstance(schema, dict):
                    continue
                branches = schema.get("anyOf") or [schema]
                types = {branch.get("type") for branch in branches if isinstance(branch, dict)} - {"null"}
                if isinstance(value, str) and types in ({"integer"}, {"number"}) and check_value_type(schema, value) is None:
                    try:
                        observed = float(value.strip())
                        numeric = int(observed) if types == {"integer"} else observed
                    except (ValueError, OverflowError):
                        continue
                    values[key] = numeric
                    numeric_strings[key] = {"from": value, "to": numeric}
                    continue
                if check_value_type(schema, value, param=str(key)) is None:
                    continue
                if any(branch.get("type") == "boolean"
                       for branch in (schema.get("anyOf") or [schema]) if isinstance(branch, dict)):
                    # A fractional threshold is not consent to enable/disable a
                    # scientific operation. Keep it for tool-contract revision.
                    continue
                fallback = schema.get("default")
                if fallback is None or check_value_type(schema, fallback, param=str(key)):
                    continue  # 无可用默认值 → 留给 validator 报错
                values[key] = fallback
                retyped[key] = {"from": value, "to": fallback}

            if numeric_strings:
                changes.append({"type": "normalize_parameter_values", "step": step.get("step_number"),
                                "tool": entry.get("keyword"), "normalized": numeric_strings})
            if retyped:
                evidence = step.get("parameter_evidence")
                if isinstance(evidence, list):
                    step["parameter_evidence"] = [
                        item for item in evidence
                        if not (
                            isinstance(item, dict)
                            and str(item.get("tool")) in {display, str(entry.get("keyword") or "")}
                            and str(item.get("parameter")) in set(retyped)
                        )
                    ]
                changes.append({
                    "type": "coerce_parameter_types",
                    "step": step.get("step_number"),
                    "tool": entry.get("keyword"),
                    "coerced": retyped,
                    "reason": "参数值类型与 MCP 工具签名不符，回退注册表默认值",
                })
    return changes


def enable_required_conditional_outputs(
    steps: list[dict[str, Any]], profile_artifacts: set[str] | None = None,
) -> list[dict[str, Any]]:
    """当下游需要某个条件产物（如 MGF）而产出工具只差一个参数开关时，确定性补上开关。

    这是"参数丢失 → MGF 缺失 → 执行期失败"这一类分叉的机械修复：只补 catalog 明确声明的
    conditional_outputs 开关，不发明任何参数。
    """
    changes: list[dict[str, Any]] = []
    for _round in range(3):
        per_step, _ = resolve_flow(steps, profile_artifacts)
        changed = False
        for item in per_step:
            step = item["step"]
            output_names = as_names(step.get("output_filename"))
            requirements = downstream_requirements(steps, item["position"], output_names)
            if not requirements:
                continue
            for entry in item["entries"]:
                params = step_params(step, entry)
                if _requirements_met(
                    output_artifacts(entry, params, input_artifacts=item["input_types"]), requirements
                )[0]:
                    continue
                enriched = _params_enabling_conditional_outputs(
                    entry, params, item["input_types"], requirements
                )
                if enriched is None or enriched == params:
                    continue
                parameters = step.get("tool_parameters")
                parameters = parameters if isinstance(parameters, dict) else {}
                for name in (entry.get("keyword"), *(entry.get("mcp_tools") or []),
                             *(entry.get("aliases") or [])):
                    if isinstance(parameters.get(name), dict):
                        parameters[name] = dict(enriched)
                        break
                else:
                    mcp_names = [str(name) for name in entry.get("mcp_tools") or []]
                    key = mcp_names[0] if mcp_names else str(entry.get("keyword") or "")
                    parameters[key] = dict(enriched)
                step["tool_parameters"] = parameters
                changes.append({
                    "type": "enable_conditional_output",
                    "step": step.get("step_number"),
                    "tool": entry.get("keyword"),
                    "added": {key: value for key, value in enriched.items() if params.get(key) != value},
                })
                changed = True
        if not changed:
            break
    return changes
