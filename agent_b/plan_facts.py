"""Durable final-plan state and executor-owned successful-call facts."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def _public_parameters(parameters: dict[str, Any] | None) -> dict[str, Any]:
    """Keep execution facts useful without persisting materialized measurement arrays."""
    values = dict(parameters or {})
    for name in ("table", "data", "candidates"):
        values.pop(name, None)
    for name, value in list(values.items()):
        if name in {"rows", "feature_ids", "sample_ids"} and isinstance(value, list) and len(value) > 500:
            values.pop(name)
    return values


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=f".{path.name}.", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def record_invocation_result(run_dir, step_number, facts, *, expected_invocations=None):
    path = Path(run_dir) / "plan_final.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    step = next(item for item in plan["steps"] if item["step_number"] == step_number)
    if expected_invocations is not None:
        step["expected_invocations"] = list(dict.fromkeys(expected_invocations))
    if facts.get("invocation_key"):
        receipt = dict(facts)
        receipt["effective_parameters"] = _public_parameters(facts.get("effective_parameters"))
        step.setdefault("invocations", {})[facts["invocation_key"]] = receipt
    invocations = step.get("invocations", {})
    expected = step.get("expected_invocations", [])
    statuses = [invocations.get(key, {}).get("status") for key in expected]
    status = "success" if expected and all(status == "success" for status in statuses) else "in_progress"
    if any(status in {"failed", "scientific_infeasible"} for status in statuses):
        status = "partial_failed"
    step.setdefault("execution", {})["status"] = status
    step["execution"]["output_paths"] = list(dict.fromkeys(
        str(path) for key in expected for path in invocations.get(key, {}).get("output_paths", [])))
    step["execution"]["invocations"] = [invocations[key] for key in expected if key in invocations]
    _atomic_json(path, plan)
    return plan


def finalize_step_status(run_dir, step_number):
    return record_invocation_result(run_dir, step_number, {})


def initialize_final_plan(run_dir: str | Path, initial_plan: dict[str, Any]) -> Path:
    root = Path(run_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "plan_final.json"
    existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    existing_numbers = {int(step["step_number"]) for step in (existing or {}).get("steps", [])}
    steps = []
    for number, item in enumerate(initial_plan.get("steps") or [], 1):
        step_number = item.get("step_number") or number
        if int(step_number) in existing_numbers:
            continue
        steps.append({"step_number": step_number,
                      "purpose": item.get("purpose") or item.get("expected_output") or item.get("description", ""),
                      "reason": item.get("reason", ""),
                      "tool_candidates": list(item.get("tool_candidates") or item.get("tools") or []),
                      "depends_on": list(item.get("depends_on") or []),
                      "execution": {"status": "pending", "tool_name": "",
                                    "method_identity": "", "effective_parameters": {},
                                    "input_paths": [], "output_paths": [], "metrics": {}},
                      "execution_history": []})
    # User intent belongs to the confirmed source plan. Keep this copy
    # independent of route adaptation and subsequent execution receipts.
    metadata = {key: initial_plan[key] for key in ("user_figure_intent", "figure_hints")
                if key in initial_plan}
    if existing is not None:
        missing = {key: value for key, value in metadata.items() if key not in existing}
        if steps or missing:
            existing["steps"].extend(steps)
            existing.update(missing)
            _atomic_json(path, existing)
        return path
    _atomic_json(path, {"version": 1, **metadata, "goal": initial_plan.get("goal", ""),
                        "constraints": list(initial_plan.get("constraints") or []),
                        "steps": steps})
    return path


def record_successful_step(run_dir: str | Path, step_number: int,
                           facts: dict[str, Any]) -> dict[str, Any]:
    path = Path(run_dir) / "plan_final.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    step = next((item for item in plan.get("steps", [])
                 if item.get("step_number") == step_number), None)
    if step is None:
        raise ValueError(f"plan_final has no step {step_number}")
    receipt = {"tool_name": str(facts.get("tool_name") or ""),
               "method_identity": str(facts.get("method_identity") or facts.get("tool_name") or ""),
               "effective_parameters": _public_parameters(facts.get("effective_parameters")),
               "input_paths": list(facts.get("input_paths") or []),
               "output_paths": list(facts.get("output_paths") or []),
               "metrics": dict(facts.get("metrics") or {})}
    if not receipt["tool_name"]:
        raise ValueError("successful execution facts require the actual tool name")
    for key in ("execution_signature", "feature_views", "primary_artifact", "output_dir", "contrast_id", "preprocessing_leakage"):
        if key in facts:
            receipt[key] = facts[key]
    success = {"status": "success", **receipt}
    step.setdefault("tool_receipts", {})[receipt["tool_name"]] = success
    if not step.get("invocations"):
        step["execution"] = success
        step["selected_tool"] = receipt["tool_name"]
    step.setdefault("execution_history", []).append(receipt)
    if receipt["tool_name"] not in step["tool_candidates"]:
        step["route_change"] = {"tool_name": receipt["tool_name"],
                                 "reason": "successful executor receipt superseded the initial candidates"}
    _atomic_json(path, plan)
    return plan


def record_step_failure(run_dir: str | Path, step_number: int, *, error: str,
                        tool_name: str = "", parameters: dict[str, Any] | None = None,
                        scientific: bool = False, tool_invoked: bool = False) -> dict[str, Any]:
    """Persist an observed failure without inventing a successful result."""
    path = Path(run_dir) / "plan_final.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    step = next((item for item in plan.get("steps", []) if item.get("step_number") == step_number), None)
    if step is None:
        raise ValueError(f"plan_final has no step {step_number}")
    message = str(error or "").strip()
    if not message:
        raise ValueError("failure requires an error summary")
    receipt = {"status": "scientific_infeasible" if scientific else "failed",
               "tool_name": str(tool_name or ""), "error": message,
               "effective_parameters": _public_parameters(parameters)}
    receipt["tool_invoked"] = bool(tool_invoked)
    if tool_name:
        step.setdefault("tool_receipts", {})[tool_name] = receipt
    if not step.get("invocations"):
        step["execution"] = {**receipt}
    step.setdefault("execution_history", []).append(receipt)
    _atomic_json(path, plan)
    return plan
