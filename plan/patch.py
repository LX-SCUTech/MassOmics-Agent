"""Atomic plan patch operations and deterministic step-number finalization."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from pydantic import BaseModel, Field, ValidationError, model_validator

from plan.schema import ParameterEvidence, PlanDocument, PlanStep


class PatchOp(BaseModel):
    op: str
    data: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def normalize_payload(cls, value):
        # Accept both the compact {op, data} envelope and the design document's
        # flat operation payloads ({op, step_number, ...}).
        if isinstance(value, dict) and "data" not in value:
            value = {"op": value.get("op", value.get("type", value.get("operation"))),
                     "data": {key: item for key, item in value.items()
                              if key not in {"op", "type", "operation"}}}
        return value


class PlanPatch(BaseModel):
    patch_reason: str
    operations: list[PatchOp] = Field(default_factory=list)
    full_replace_plan: dict[str, Any] | None = None


class PatchApplyError(ValueError):
    def __init__(self, message: str, operation_index: int | None = None):
        self.operation_index = operation_index
        super().__init__((f"operation {operation_index}: " if operation_index is not None else "") + message)


_STEP_FIELDS = {"description", "stage", "module", "depends_on", "supervised_scope", "phase", "input_filename", "output_filename", "tools",
                "expected_output", "mode", "selected_output_tool", "trial", "quality_check",
                "applicability", "assumptions"}
_PLAN_FIELDS = {"risks", "assumptions", "references", "method_trace.method_requirements",
                "method_trace.selection_basis"}
_LOCKED = {"goal", "analysis_context", "execution_strategy", "exploration_phase", "replanning_budget",
           "group_design_policy", "plan_version", "method_trace.input_provenance"}


def _as_dict(plan):
    return plan.model_dump(mode="json") if isinstance(plan, PlanDocument) else deepcopy(plan)


def _index(doc, number):
    if isinstance(number, bool) or not isinstance(number, int):
        raise ValueError("step_number must be an integer")
    for i, step in enumerate(doc.get("steps", [])):
        if step.get("step_number") == number:
            return i
    raise ValueError(f"step {number} does not exist")


def _aliases(step, tool):
    from plan.type_repair import find_entry
    entry = find_entry(str(step.get("stage") or ""), str(tool))
    return ({str(value) for value in [entry.get("keyword"), *(entry.get("mcp_tools") or []),
                                      *(entry.get("aliases") or [])] if value}
            if entry else {str(tool)})


def _apply(doc, op, completed, replanning, version):
    name, data = op.op, op.data
    if name == "update_step":
        number, fields = data.get("step_number"), data.get("fields")
        if not isinstance(number, int) or not isinstance(fields, dict) or set(fields) - _STEP_FIELDS:
            raise ValueError("update_step requires step_number and allowed fields")
        step = doc["steps"][_index(doc, number)]
        step.update(deepcopy(fields))
        if "tools" in fields:
            keep = set().union(*(_aliases(step, tool) for tool in step.get("tools") or []))
            parameters = step.get("tool_parameters") or {}
            step["tool_parameters"] = {key: value for key, value in parameters.items() if key in keep}
            step["parameter_evidence"] = [row for row in step.get("parameter_evidence") or []
                                           if row.get("tool") in keep]
    elif name == "update_tool_parameters":
        number, tool = data.get("step_number"), data.get("tool")
        step = doc["steps"][_index(doc, number)]
        aliases = _aliases(step, tool)
        selected_aliases = set().union(*(_aliases(step, item) for item in step.get("tools") or []))
        if not aliases & selected_aliases:
            raise ValueError(f"tool {tool!r} is not selected")
        sets, unsets = data.get("set_parameters", {}), data.get("unset_parameters", [])
        if not isinstance(sets, dict) or not isinstance(unsets, list):
            raise ValueError("invalid parameter update")
        if any(not isinstance(param, str) for param in [*sets, *unsets]):
            raise ValueError("parameter names must be strings")
        params = step.setdefault("tool_parameters", {})
        key = next((item for item in aliases if item in params), tool)
        values = params.setdefault(key, {})
        normalized = {}
        for param, value in sets.items():
            if param == 'parameters' and isinstance(value, dict):
                for leaf, item in value.items():
                    path = 'parameters.' + leaf
                    if path in normalized or path in sets:
                        raise ValueError('duplicate nested parameter update')
                    normalized[path] = item
            else:
                normalized[param] = value
        def parts(param):
            path = param.split('.')
            if len(path) > 1 and (len(path) != 2 or path[0] != 'parameters' or not path[1]):
                raise ValueError('only parameters.<leaf> nested paths are supported')
            return path
        for param in unsets:
            path = parts(param)
            target = values.get('parameters') if len(path) == 2 else values
            if isinstance(target, dict):
                target.pop(path[-1], None)
        for param, value in normalized.items():
            path = parts(param)
            target = values.setdefault('parameters', {}) if len(path) == 2 else values
            if not isinstance(target, dict):
                raise ValueError('parameters must be an object for leaf updates')
            target[path[-1]] = deepcopy(value)
        touched = set(normalized) | set(unsets)
        evidence = step.setdefault("parameter_evidence", [])
        evidence[:] = [row for row in evidence if not (row.get("tool") in aliases and any(
            row.get("parameter") == param or str(row.get("parameter", "")).startswith(param + ".")
            for param in touched))]
        for item in data.get("parameter_evidence", []):
            row = ParameterEvidence.model_validate(item).model_dump(mode="json")
            parameter = row["parameter"]
            present, value = parameter in normalized, normalized.get(parameter)
            if row["tool"] not in aliases or not present or row["value"] != value:
                raise ValueError("parameter evidence must match this tool and its updated parameter value")
            evidence.append(row)
    elif name == "insert_step":
        position, anchor = data.get("position"), data.get("anchor_step_number")
        step = PlanStep.model_validate(data.get("step")).model_dump(mode="json")
        steps = doc.setdefault("steps", [])
        if position == "append":
            offset = len(steps)
        elif position in {"before", "after"}:
            offset = _index(doc, anchor) + (position == "after")
        else:
            raise ValueError("position must be before, after, or append")
        steps.insert(offset, step)
    elif name == "remove_step":
        number = data.get("step_number")
        index = _index(doc, number)
        step = doc["steps"][index]
        if (step.get("phase", ""), number) in completed:
            raise ValueError("cannot remove a completed step")
        doc["steps"].pop(index)
        trace = doc.get('method_trace') or {}
        if isinstance(trace.get('tool_decisions'), list):
            trace['tool_decisions'] = [row for row in trace['tool_decisions']
                                       if row.get('step_number') != number]
    elif name == "update_plan_fields":
        fields = data.get("fields")
        if not isinstance(fields, dict) or set(fields) - _PLAN_FIELDS:
            raise ValueError("update_plan_fields contains unsupported fields")
        if replanning and set(fields) & _LOCKED:
            raise ValueError("replanning cannot modify locked fields")
        trace = doc.setdefault("method_trace", {})
        for key, value in fields.items():
            if key.startswith("method_trace."):
                trace[key.split(".", 1)[1]] = deepcopy(value)
            else:
                doc[key] = deepcopy(value)
    elif name == "append_replan_record":
        record = deepcopy(data.get("record", data))
        record["version"] = version + 1
        doc.setdefault("replan_records", []).append(record)
    elif name == "full_replace":
        replacement = data.get("plan") or data.get("full_replace_plan")
        if not isinstance(replacement, dict):
            raise ValueError("full_replace requires plan")
        if replanning:
            retained = {(s.get("phase", ""), s.get("step_number")) for s in replacement.get("steps", [])}
            if completed - retained:
                raise ValueError(f"full_replace removes completed steps: {sorted(completed-retained)}")
        doc.clear()
        doc.update(deepcopy(replacement))
    else:
        raise ValueError(f"unknown operation {name!r}")


def apply_plan_patch(current_plan, patch, *, completed_keys=(), replanning=False):
    """Apply all operations to a private candidate and validate once at commit."""
    source = _as_dict(current_plan)
    patch = patch if isinstance(patch, PlanPatch) else PlanPatch.model_validate(patch)
    candidate = deepcopy(source)
    version = int(source.get("plan_version", 1))
    completed = set(completed_keys)
    operations = list(patch.operations)
    if patch.full_replace_plan is not None:
        if operations:
            raise PatchApplyError("full_replace_plan cannot be combined with operations", 0)
        operations = [PatchOp(op="full_replace", data={"plan": patch.full_replace_plan})]
    for index, op in enumerate(operations):
        try:
            _apply(candidate, op, completed, replanning, version)
        except Exception as exc:
            raise PatchApplyError(str(exc), index) from exc
    try:
        def names(value):
            return {value} if isinstance(value, str) and value else set(value or [])

        numbers = [step["step_number"] for step in candidate.get("steps", [])]
        if len(set(numbers)) != len(numbers):
            raise ValueError("step numbers must be unique")
        present = {(step.get("phase", ""), step["step_number"]) for step in candidate.get("steps", [])}
        if completed - present:
            raise ValueError("patch removes or changes the identity of completed steps")
        _validate_references(candidate, set(numbers))
        old_outputs = set().union(*(names(step.get("output_filename")) for step in source.get("steps", [])))
        new_outputs = set().union(*(names(step.get("output_filename")) for step in candidate.get("steps", [])))
        removed_outputs = old_outputs - new_outputs
        for step in candidate.get("steps", []):
            if names(step.get("input_filename")) & removed_outputs:
                raise ValueError(f"patch leaves downstream input dangling at step {step['step_number']}")
        if candidate.get("execution_strategy") == "staged_autonomous_replanning" and not replanning:
            closed_phases = set()
            previous_phase = None
            for step in candidate.get("steps", []):
                phase = step.get("phase", "")
                if phase != previous_phase:
                    if phase in closed_phases:
                        raise ValueError("patch must retain contiguous execution phases")
                    closed_phases.add(previous_phase)
                    previous_phase = phase
            first_phase = next((step.get("phase") for step in candidate.get("steps", [])), "")
            if first_phase and candidate.get("exploration_phase") != first_phase:
                old_phase = candidate.get("exploration_phase")
                if any(step.get("phase") == old_phase for step in candidate.get("steps", [])):
                    raise ValueError("patch must retain dependency-ordered exploration phase")
                candidate["exploration_phase"] = first_phase
                candidate.setdefault("method_trace", {}).setdefault("execution_transformations", []).append({
                    "kind": "execution_adjustment", "summary": "Rebound empty exploration phase",
                    "reason": f"{old_phase} -> {first_phase}",
                })
        if replanning:
            for field in _LOCKED:
                def read(doc):
                    return ((doc.get("method_trace") or {}).get(field.split(".")[1])
                            if field.startswith("method_trace.") else doc.get(field))
                if read(source) != read(candidate):
                    raise ValueError(f"replanning cannot modify locked field {field}")
        from plan.type_repair import sanitize_tool_parameters
        changes = sanitize_tool_parameters(candidate.get("steps") or [])
        if changes:
            import json
            candidate.setdefault("method_trace", {}).setdefault("execution_transformations", []).append({
                "kind": "execution_adjustment", "summary": "Sanitized patch parameters",
                "reason": json.dumps(changes, ensure_ascii=False),
            })
        from plan.tool_decisions import mark_changed_decisions
        mark_changed_decisions(source, candidate)
        old = {step["step_number"]: step for step in source.get("steps", [])}
        from plan.tool_decisions import step_fingerprint
        for step in candidate.get("steps", []):
            previous = old.get(step["step_number"])
            if previous is None or step_fingerprint(previous) != step_fingerprint(step):
                step.update(evidence_refs=[], evidence_status="unverified", confidence=0.0, relevance_score=0.0)
        return PlanDocument.model_validate(candidate)
    except (ValidationError, ValueError, TypeError, KeyError) as exc:
        raise PatchApplyError(f"patch batch rejected: {exc}", len(patch.operations)) from exc


def renumber_steps(plan, *, completed_keys=(), preserve_completed=False):
    """Return a validated plan and old-to-new step map."""
    doc = _as_dict(plan)
    steps = doc.get("steps") or []
    completed = set(completed_keys)
    identities = {(step.get("phase", ""), step["step_number"]) for step in steps}
    if preserve_completed and completed - identities:
        raise PatchApplyError("renumbering cannot remove completed step identities")
    if len({step["step_number"] for step in steps}) != len(steps):
        raise PatchApplyError("renumbering requires unique source step numbers")
    _validate_references(doc, {step["step_number"] for step in steps})
    ceiling = max((s["step_number"] for s in steps
                   if preserve_completed and (s.get("phase", ""), s["step_number"]) in completed), default=0)
    next_number = ceiling + 1 if preserve_completed else 1
    mapping = {}
    for step in steps:
        old = step["step_number"]
        if preserve_completed and (step.get("phase", ""), old) in completed:
            new = old
        else:
            new = next_number
            next_number += 1
        step["step_number"] = new
        mapping[old] = new
    for step in steps:
        step["depends_on"] = [mapping[number] for number in step.get("depends_on", [])]
    for field in ("tool_decisions", "method_requirements"):
        for decision in (doc.get("method_trace") or {}).get(field) or []:
            if decision.get("step_number") in mapping:
                decision["step_number"] = mapping[decision["step_number"]]
    for key in ("visualizations", "figure_requirements", "plot_specs", "proposed_core_figures"):
        _remap_source_steps(doc.get(key) or [], mapping)
    return PlanDocument.model_validate(doc), mapping


def _remap_source_steps(value, mapping):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "source_step" and item in mapping:
                value[key] = mapping[item]
            elif isinstance(item, (dict, list)):
                _remap_source_steps(item, mapping)
    elif isinstance(value, list):
        for item in value:
            _remap_source_steps(item, mapping)


def _validate_references(doc, numbers):
    def check(value):
        if isinstance(value, dict):
            source = value.get("source_step")
            if source not in (None, 0) and source not in numbers:
                raise PatchApplyError(f"source_step reference {source} has no retained step")
            for item in value.values():
                if isinstance(item, (dict, list)):
                    check(item)
        elif isinstance(value, list):
            for item in value:
                check(item)
    for key in ("visualizations", "figure_requirements", "plot_specs", "proposed_core_figures"):
        check(doc.get(key) or [])
    for decision in (doc.get("method_trace") or {}).get("tool_decisions") or []:
        if decision.get("step_number") not in numbers:
            raise PatchApplyError(f"tool_decision reference {decision.get('step_number')} has no retained step")


def renumber_initial_plan(plan):
    return renumber_steps(plan)


def renumber_replanned_plan(plan, completed_keys):
    return renumber_steps(plan, completed_keys=completed_keys, preserve_completed=True)
