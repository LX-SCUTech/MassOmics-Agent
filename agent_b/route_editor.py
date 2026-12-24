"""Structured route edits owned by Agent B.
   负责将 Agent B 在执行过程中做出的路线调整，正式写入 plan_final.json。

The executor owns observed execution receipts.  This module only applies the
small set of route changes that a single-step decision is allowed to request.
All writes are atomic so an interrupted retry cannot leave a partial plan.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent_b.plan_facts import _atomic_json


def _load(run_dir: str | Path) -> tuple[Path, dict[str, Any]]:
    path = Path(run_dir) / "plan_final.json"
    if not path.is_file():
        raise FileNotFoundError(path)
    return path, json.loads(path.read_text(encoding="utf-8"))


def _step(plan: dict[str, Any], step_number: int) -> dict[str, Any]:
    for item in plan.get("steps", []):
        if item.get("step_number") == step_number:
            return item
    raise ValueError(f"plan_final has no step {step_number}")


def _change(step: dict[str, Any], action: str, reason: str, **details: Any) -> None:
    reason = str(reason or "").strip()
    if not reason:
        raise ValueError(f"{action} requires a reason")
    step.setdefault("route_changes", []).append({"action": action, "reason": reason, **details})


def replacement_compatible(entry, option):
    """Match the task and data contract before B judges scientific suitability."""
    from src.tool_capabilities import capability_contract

    return (option["support_status"] == "supported" and option["module"] == entry["module"]
            and option["stage"] == entry["stage"]
            and option["primary_input"]["artifact_type"] == entry["primary_input"]["artifact_type"]
            and (option.get("submodule") == entry.get("submodule")
                 or option["primary_output"]["artifact_type"] == entry["primary_output"]["artifact_type"])
            and capability_contract(option["mcp_tools"][0]).get("model_scope")
            == capability_contract(entry["mcp_tools"][0]).get("model_scope"))


def available_tools(stage, entry, registry, *, failed):
    """Offer explicit alternatives first. Only a failed, open step may search the catalog."""
    from src.tool_catalog import CATALOG_ENTRIES
    from src.tool_capabilities import capability_contract

    extra = stage.extra
    tried = set(extra.get("attempted_tool_names", []))
    offered = list(extra.get("tool_candidates") or [stage.tool])
    if failed and extra.get("allow_replacement") and entry:
        offered.extend(option["mcp_tools"][0] for option in CATALOG_ENTRIES
                       if replacement_compatible(entry, option))
    scope = capability_contract(stage.tool).get("model_scope")
    return [name for name in dict.fromkeys(offered)
            if name in registry and name != stage.tool and name not in tried
            and capability_contract(name).get("model_scope") == scope]


def replace_tool(run_dir: str | Path, step_number: int, tool_name: str, *, reason: str,
                 parameters: dict[str, Any] | None = None, previous_tool: str = "", validate=None) -> dict[str, Any]:
    path, plan = _load(run_dir)
    step = _step(plan, step_number)
    tool_name = str(tool_name or "").strip()
    if not tool_name:
        raise ValueError("tool replacement requires a tool name")
    candidates = list(step.get("tool_candidates") or [])
    step.setdefault("original_tools", list(candidates))
    if tool_name not in candidates:
        candidates.append(tool_name)
    step["tool_candidates"] = candidates
    previous = previous_tool or step.get("selected_tool") or step["execution"].get("tool_name")
    active = step.get("active_tools", list(step.get("tool_receipts", {})))
    step["active_tools"] = [name for name in active if name not in (previous, tool_name)] + [tool_name]
    # Only receipts for the current selection can be reused. History stays intact.
    step.get("tool_receipts", {}).pop(tool_name, None)
    step["execution"] = {"status": "pending", "tool_name": tool_name}
    if step.get("invocations"):
        step["expected_invocations"] = []
    step["selected_tool"] = tool_name
    _change(step, "switch_tool", reason, previous_tool=previous, tool_name=tool_name, parameters=dict(parameters or {}))
    step["parameters"] = dict(parameters or {})
    if validate:
        validate(plan)
    _atomic_json(path, plan)
    return plan


def insert_step(run_dir: str | Path, *, after_step: int | None = None,
                step: dict[str, Any], reason: str, validate=None) -> dict[str, Any]:
    path, plan = _load(run_dir)
    steps = list(plan.get("steps") or [])
    if not isinstance(step, dict):
        raise ValueError("inserted step must be an object")
    next_number = max((int(item.get("step_number", 0)) for item in steps), default=0) + 1
    new_step = {
        "step_number": next_number,
        "purpose": str(step.get("purpose") or step.get("description") or ""),
        "reason": str(step.get("reason") or ""),
        "tool_candidates": list(step.get("tool_candidates") or step.get("tools") or []),
        "parameters": dict(step.get("parameters") or {}),
        "depends_on": list(step.get("depends_on", [] if after_step is None else [after_step])),
        "execution": {"status": "pending", "tool_name": "", "method_identity": "",
                       "effective_parameters": {}, "input_paths": [], "output_paths": [], "metrics": {}},
        "execution_history": [],
    }
    route_fields = {key: step[key] for key in ("stage", "mode", "input_filename", "output_filename",
                    "tool_parameters", "selected_output_tool", "supervised_scope", "phase") if key in step}
    if route_fields:
        new_step["route_fields"] = route_fields
    if not new_step["tool_candidates"]:
        raise ValueError("inserted step requires at least one tool candidate")
    index = len(steps)
    if after_step is not None:
        positions = {item.get("step_number"): i for i, item in enumerate(steps)}
        if after_step not in positions:
            raise ValueError(f"plan_final has no step {after_step}")
        index = positions[after_step] + 1
    steps.insert(index, new_step)
    plan["steps"] = steps
    _change(new_step, "insert_step", reason, after_step=after_step)
    if validate is not None:
        validate(plan)
    _atomic_json(path, plan)
    return plan


def reorder_steps(run_dir: str | Path, ordered_step_numbers: list[int], *, reason: str, validate=None) -> dict[str, Any]:
    path, plan = _load(run_dir)
    steps = list(plan.get("steps") or [])
    existing = [item.get("step_number") for item in steps]
    requested = [int(value) for value in ordered_step_numbers]
    if (not str(reason or "").strip() or len(set(existing)) != len(existing)
            or len(requested) != len(existing) or len(set(requested)) != len(requested)
            or set(requested) != set(existing)):
        raise ValueError("reorder must contain every existing step exactly once")
    by_number = {item["step_number"]: item for item in steps}
    plan["steps"] = [by_number[number] for number in requested]
    plan.setdefault("route_changes", []).append({"action": "reorder_steps", "reason": str(reason).strip(), "order": requested})
    if validate is not None:
        validate(plan)
    _atomic_json(path, plan)
    return plan


def mark_skipped(run_dir: str | Path, step_number: int, *, reason: str,
                 scientific: bool = False) -> dict[str, Any]:
    path, plan = _load(run_dir)
    step = _step(plan, step_number)
    _change(step, "skip_scientific" if scientific else "skip", reason)
    if step.get("invocations"):
        _atomic_json(path, plan)
        return plan
    step["execution"] = {"status": "skipped", "tool_name": "", "method_identity": "",
                          "effective_parameters": {}, "input_paths": [], "output_paths": [],
                          "metrics": {}, "skip_reason": str(reason).strip(),
                          "scientific_infeasible": bool(scientific)}
    _atomic_json(path, plan)
    return plan


def apply_action(run_dir: str | Path, action: dict[str, Any], *, step_number: int | None = None, validate=None) -> dict[str, Any]:
    """Apply a serialized :class:`StepAction` route edit."""
    name = str(action.get("action") or "")
    number = step_number if step_number is not None else action.get("step_number")
    if name == "switch_tool":
        return replace_tool(run_dir, int(number), action.get("tool_name", ""),
                            reason=action.get("reason", ""), parameters=action.get("parameters"),
                            previous_tool=action.get("previous_tool", ""), validate=validate)
    if name == "insert_step":
        return insert_step(run_dir, after_step=action.get("after_step", number), step=action.get("step") or action, reason=action.get("reason", ""), validate=validate)
    if name == "reorder_steps":
        return reorder_steps(run_dir, list(action.get("order") or action.get("ordered_step_numbers") or []), reason=action.get("reason", ""), validate=validate)
    if name == "skip_scientific":
        return mark_skipped(run_dir, int(number), reason=action.get("reason", ""), scientific=True)
    raise ValueError(f"unsupported route action: {name}")
