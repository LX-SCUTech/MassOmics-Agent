"""Route-only validation shared by planning and execution adapters."""
from copy import deepcopy
from dataclasses import dataclass, field

from plan.schema import SupervisedScope
from src.tool_catalog import CATALOG_ENTRIES
from src.type_planner import artifact_compatible


@dataclass
class RouteValidationResult:
    errors: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)


def validate_route(plan, *, data_profile=None, original_plan=None, completed_steps=None):
    result = RouteValidationResult()

    def reject(kind, number=None, note=""):
        result.errors.append({"type": kind, "step": number, "note": note})

    if not isinstance(plan, dict):
        reject("structure", note="plan must be an object")
        return result
    steps = plan.get("steps")
    if not str(plan.get("goal") or "").strip() or not isinstance(steps, list) or not steps:
        reject("structure", note="goal and steps are required")
        return result
    entries = {name: entry for entry in CATALOG_ENTRIES if entry.get("support_status") == "supported"
               for name in [entry["keyword"], *entry.get("mcp_tools", [])]}
    positions, modules, parents, output_owner, resolved = {}, {}, {}, {}, {}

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
        matched = [entries[tool] for tool in tools if tool in entries]
        resolved[number] = matched
        if len(matched) != len(tools):
            reject("unknown_tool", number)
        tool_modules = {entry.get("module") for entry in matched}
        stages = {entry.get("stage") for entry in matched}
        if len(tool_modules) != 1 or len(stages) != 1:
            reject("mixed_module", number)
        module = next(iter(tool_modules), "")
        modules[number] = module
        if step.get("module") and step["module"] != module:
            reject("module_mismatch", number)
        if step.get("stage") and step["stage"] not in stages:
            reject("stage_mismatch", number)
        mode = step.get("mode", "sequential")
        if mode not in {"sequential", "comparison"}:
            reject("mode", number)
        if mode == "comparison" and len(tools) < 2:
            reject("comparison", number)
        if step.get("selected_output_tool") and step["selected_output_tool"] not in tools:
            reject("selected_output_tool", number)
        if mode == "sequential" and module in {"01_ms_preprocessing", "02_pre_statistics"} and len(tools) > 1:
            reject("single_tool_stage", number)
        if step.get("supervised_scope") is not None:
            try:
                SupervisedScope.model_validate(step["supervised_scope"])
            except ValueError as error:
                reject("supervised_scope", number, str(error))
        for name in names(step.get("output_filename")):
            if name in output_owner:
                reject("duplicate_output_name", number, str(name))
            output_owner[name] = number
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
        external = any(name not in output_owner for name in names(step.get("input_filename")))
        if parents[number] and not external:
            supplied = set()
            for dependency in parents[number]:
                for entry in resolved[dependency]:
                    supplied.add(entry.get("primary_output", {}).get("artifact_type", ""))
                    supplied.update(output.get("artifact_type", "") for output in entry.get("conditional_outputs", []))
            for entry in resolved[number]:
                required = set(entry.get("required_parameters", []))
                endpoints = [entry.get("primary_input", {}), *entry.get("additional_inputs", [])]
                for endpoint in endpoints:
                    parameter = endpoint.get("parameter")
                    if parameter not in required or parameter in {"metadata_csv", "output_dir"}:
                        continue
                    expected = [endpoint.get("artifact_type", ""), *endpoint.get("alternative_artifact_types", [])]
                    if not any(artifact_compatible(actual, wanted) for actual in supplied for wanted in expected):
                        reject("input_type", number, str(parameter))
    profile = data_profile or {}
    multiple = len(profile.get("polarities") or []) >= 2 or len(profile.get("independent_datasets") or []) >= 2
    if not multiple:
        for module in ("01_ms_preprocessing", "02_pre_statistics"):
            branches = [number for number in positions if modules[number] == module]
            if len(branches) > 1 and all(ancestor(number, module) is None for number in branches):
                result.warnings.append({"type": "parallel_branch_notice", "module": module})
    if original_plan is not None:
        for key in ("goal", "constraints", "replanning_budget", "execution_strategy", "exploration_phase", "group_design_policy"):
            if plan.get(key) != original_plan.get(key):
                reject("locked_field", note=key)
        if (plan.get("method_trace") or {}).get("input_provenance", []) != (original_plan.get("method_trace") or {}).get("input_provenance", []):
            reject("locked_field", note="input_provenance")
        original_steps = {step["step_number"]: step for step in original_plan.get("steps", [])}
        new_steps = {step["step_number"]: step for step in steps}
        for completed in completed_steps or []:
            number = completed.get("step_number")
            if deepcopy(new_steps.get(number)) != deepcopy(original_steps.get(number)):
                reject("completed_step", number)
    return result
