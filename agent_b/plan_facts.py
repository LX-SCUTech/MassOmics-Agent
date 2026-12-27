"""Durable final-plan state and executor-owned successful-call facts.
   负责生成和更新 plan_final.json，记录 Agent B 实际执行了什么，以及执行结果如何。"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from agent_b.invocations import output_identities, result_hashes


def _public_parameters(parameters: dict[str, Any] | None) -> dict[str, Any]:
    """Keep execution facts useful without persisting materialized measurement arrays."""
    values = dict(parameters or {})
    for name in ("table", "data", "candidates"):
        values.pop(name, None)
    if isinstance(values.get("feature_ids"), list) and len(values["feature_ids"]) > 500:
        values.pop("feature_ids")
    return values


def _atomic_json(path: Path, value: Any) -> None:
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


def _bind_success(receipt, facts, run_dir):
    from src.result_tables import EVIDENCE_ROLES

    receipt["output_identities"] = output_identities(receipt, run_dir)
    hashes = result_hashes(receipt, run_dir)
    structured = facts.get("structured") or {}
    for entry in structured.get("files_created") or ():
        if isinstance(entry, dict) and entry.get("path") and entry.get("sha256"):
            root = Path(run_dir) / (entry.get("directory") or receipt.get("output_dir") or ".")
            path = str((root / entry["path"]).resolve())
            if path in hashes and hashes[path] != entry["sha256"]:
                raise ValueError(f"生产者交接后文件已变化，无法记录成功 {Path(path).name}")
    receipt["result_sha256"] = hashes
    receipt["evidence_roles"] = {path: EVIDENCE_ROLES[Path(path).name] for path in hashes
                                 if Path(path).name in EVIDENCE_ROLES}
    meta = structured.get("meta")
    if isinstance(meta, dict) and meta.get("contrast_definition"):
        receipt["contrast_definition"] = meta["contrast_definition"]


def record_invocation_result(run_dir, step_number, facts, *, expected_invocations=None):
    path = Path(run_dir) / "plan_final.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    step = next(item for item in plan["steps"] if item["step_number"] == step_number)
    if expected_invocations is not None:
        step["expected_invocations"] = list(dict.fromkeys(expected_invocations))
    if facts.get("invocation_key"):
        receipt = {key: value for key, value in facts.items() if key != "expected_invocations"}
        receipt["effective_parameters"] = _public_parameters(facts.get("effective_parameters"))
        if receipt.get("status") == "success":
            _bind_success(receipt, facts, run_dir)
        key = facts["invocation_key"]
        invocations = step.setdefault("invocations", {})
        previous = invocations.get(key)
        if previous and receipt.get("status") == "scientific_infeasible" and previous.get("status") in {"success", "failed"}:
            step.setdefault("execution_history", []).append(receipt)
        else:
            if previous and previous.get("status") in {"failed", "scientific_infeasible"}:
                step.setdefault("execution_history", []).append(previous)
            invocations[key] = receipt
    if "supervised_scope" in facts:
        step["supervised_scope"] = facts["supervised_scope"]
    if "group_review" in facts:
        step["group_review"] = facts["group_review"]
    if decision := facts.get("resume_decision"):
        from agent_b.invocations import invalidate_comparison

        step.setdefault("resume_decisions", []).append(decision)
        for key in decision["rerun_invocation_keys"]:
            previous = step["invocations"][key]
            step.setdefault("execution_history", []).append(previous)
            step["invocations"][key] = invalidate_comparison(previous, decision["reason"])
    refresh_invocations(step)
    _atomic_json(path, plan)
    return plan


def refresh_invocations(step):
    """Derive the step status and published paths only from its current comparisons."""
    invocations = step.get("invocations", {})
    expected = step.get("expected_invocations", [])
    statuses = [invocations.get(key, {}).get("status") for key in expected]
    status = "success" if expected and all(status == "success" for status in statuses) else "in_progress"
    if "failed" in statuses:
        status = "partial_failed"
    elif "scientific_infeasible" in statuses and set(statuses) <= {"success", "scientific_infeasible"}:
        status = "success" if "success" in statuses else "scientific_infeasible"
    execution = step.setdefault("execution", {})
    execution["status"] = status
    if status == "scientific_infeasible":
        reasons = list(dict.fromkeys(invocations[k]["error"] for k in expected))
        execution["error"] = "; ".join(reasons)
        tools = {invocations[k]["tool_name"] for k in expected}
        if len(tools) == 1:
            execution["tool_name"] = next(iter(tools))
    elif status != "partial_failed":
        execution.pop("error", None)
    step["execution"]["output_paths"] = list(dict.fromkeys(
        str(path) for key in expected if invocations.get(key, {}).get("status") == "success"
        for path in invocations[key].get("output_paths", [])))
    step["execution"]["invocations"] = [invocations[key] for key in expected if key in invocations]


def finalize_step_status(run_dir, step_number):
    return record_invocation_result(run_dir, step_number, {})


def initialize_final_plan(run_dir: str | Path, initial_plan: dict[str, Any], *, metadata_path=None,
                          plan_fingerprint=None) -> Path:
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
                      **{key: item[key] for key in ("mode", "allow_replacement", "selected_output_tool", "objective_evidence") if key in item},
                      **({"supervised_scope": item["supervised_scope"]} if item.get("supervised_scope") else {}),
                      "execution": {"status": "pending", "tool_name": "",
                                    "method_identity": "", "effective_parameters": {},
                                    "input_paths": [], "output_paths": [], "metrics": {}},
                      "execution_history": []})
    # User intent belongs to the confirmed source plan. Keep this copy
    # independent of route adaptation and subsequent execution receipts.
    metadata = {key: initial_plan[key] for key in ("user_figure_intent", "figure_hints", "method_trace", "tool_selection_version")
                if key in initial_plan}
    if plan_fingerprint:
        metadata["plan_fingerprint"] = plan_fingerprint
    if metadata_path:
        from src.metadata_roles import read_metadata
        from src.table_contracts import sample_name

        frame, roles, sample_col, _ = read_metadata(metadata_path)
        # Missing roles are evidence of an unknown cohort. A later sample sheet
        # cannot supply roles retroactively for an older execution.
        if existing is None or "sample_roles" in existing:
            metadata["sample_roles"] = roles
        if "group" in frame:
            names = frame[sample_col].map(sample_name)
            if names.duplicated().any() or not names.all():
                raise ValueError("metadata 样本名重复或为空")
            metadata["sample_groups"] = dict(zip(names, frame["group"].str.strip()))
    if existing and existing.get("sample_groups") != metadata.get("sample_groups"):
        raise ValueError("样本分组已改变，不能沿用原运行的执行记录")
    if existing and "sample_roles" in existing and existing["sample_roles"] != metadata.get("sample_roles"):
        raise ValueError("样本角色已改变，不能沿用原运行的执行记录")
    if existing is not None:
        missing = {key: value for key, value in metadata.items() if key not in existing}
        if metadata.get("user_figure_intent") and not existing.get("user_figure_intent"):
            missing["user_figure_intent"] = metadata["user_figure_intent"]
        if steps or missing:
            existing["steps"].extend(steps)
            existing.update(missing)
            _atomic_json(path, existing)
        return path
    _atomic_json(path, {"version": 1, **metadata, "goal": initial_plan.get("goal", ""),
                        "constraints": list(initial_plan.get("constraints") or []),
                        "steps": steps})
    return path


def _record_tool(step, name, receipt):
    receipts = step.setdefault("tool_receipts", {})
    active = step.setdefault("active_tools", list(receipts))
    receipts[name] = receipt
    if name not in active:
        active.append(name)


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
               "source_paths": list(facts.get("source_paths") or []),
               "output_paths": list(facts.get("output_paths") or []),
               "metrics": dict(facts.get("metrics") or {})}
    if not receipt["tool_name"]:
        raise ValueError("successful execution facts require the actual tool name")
    for key in ("execution_signature", "feature_views", "primary_artifact", "output_dir",
                "contrast_id", "preprocessing_leakage", "matrix_input", "runtime_version",
                "qc", "total_files", "warnings"):
        if key in facts:
            receipt[key] = facts[key]
    _bind_success(receipt, facts, run_dir)
    success = {"status": "success", **receipt}
    _record_tool(step, receipt["tool_name"], success)
    if not step.get("expected_invocations", step.get("invocations")):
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
                        input_paths=None, source_paths=None,
                        scientific: bool = False, tool_invoked: bool = False, failure_kind: str = "") -> dict[str, Any]:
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
    if input_paths is not None:
        receipt["input_paths"] = list(input_paths)
    if source_paths is not None:
        receipt["source_paths"] = list(source_paths)
    receipt["tool_invoked"] = bool(tool_invoked)
    if failure_kind:
        receipt["failure_kind"] = failure_kind
    if scientific:
        receipt.update(scientific_infeasible=True, skip_reason=message)
        step.setdefault("route_changes", []).append(
            {"action": "skip_scientific", "reason": message, "tool_name": tool_name})
    if tool_name:
        _record_tool(step, tool_name, receipt)
    if step.get("expected_invocations", step.get("invocations")):
        if scientific:
            refresh_invocations(step)
        else:
            step["execution"].update(status="partial_failed", error=message)
    else:
        step["execution"] = {**receipt}
    step.setdefault("execution_history", []).append(receipt)
    _atomic_json(path, plan)
    return plan


def current_calls(plan):
    """Return one current record per B task, including incomplete tasks."""
    if not isinstance(plan.get("steps"), list):
        raise ValueError("Missing final steps")
    for step in plan["steps"]:
        execution = step["execution"]
        number = step["step_number"]
        calls = step.get("invocations") or {
            call["invocation_key"]: call for call in execution.get("invocations", [])
        }
        expected = step.get("expected_invocations", list(calls))
        invocation_tools = set()
        if expected:
            for key in expected:
                call = calls.get(key, {"status": "missing"})
                if call.get("invocation_key", key) != key:
                    raise ValueError(f"Invocation mismatch: {key}")
                if call.get("tool_name"):
                    invocation_tools.add(call["tool_name"])
                yield number, key, call
        receipts = step.get("tool_receipts") or {}
        active = step.get("active_tools")
        if active is None:
            switches = [change for change in step.get("route_changes", []) if change["action"] == "switch_tool"]
            active = [switches[-1]["tool_name"]] if switches else list(receipts)
        if execution.get("status") == "skipped" or not active:
            if not expected:
                yield number, f"step-{number}", execution
            continue
        for name in active:
            if name in invocation_tools:
                continue
            call = receipts.get(name)
            if call is None:
                call = (execution if execution.get("tool_name") == name else
                        {"status": "missing", "tool_name": name})
            if call.get("tool_name") != name:
                raise ValueError(f"Tool receipt mismatch: {number}/{name}")
            key = f"step-{number}" if len(active) == 1 else f"step-{number}:{name}"
            yield number, key, call
        if not execution.get("tool_name") and execution.get("status") in {"failed", "scientific_infeasible"}:
            yield number, f"step-{number}:unassigned", execution


def seed_completed_steps(prepared: dict[str, Any], seed_root: Path, seed_final: dict[str, Any]) -> set[int]:
    """Identify steps from a prior run whose dependencies match and succeeded."""
    from plan.confirmation import CONFIRMED_PLAN

    seed_confirmed_path = seed_root / CONFIRMED_PLAN
    seed_deps: dict[int, Any] = {}
    if seed_confirmed_path.is_file():
        try:
            seed_confirmed = json.loads(seed_confirmed_path.read_text(encoding="utf-8"))
            for item in seed_confirmed.get("steps") or []:
                if isinstance(item, dict) and item.get("step_number") is not None:
                    seed_deps[int(item["step_number"])] = list(item.get("depends_on") or [])
        except (OSError, ValueError, TypeError):
            seed_deps = {}
    seed_facts = {
        int(step["step_number"]): step
        for step in seed_final.get("steps") or []
        if isinstance(step, dict) and step.get("step_number") is not None
    }
    eligible: set[int] = set()
    for step in prepared.get("steps") or []:
        if not isinstance(step, dict) or step.get("step_number") is None:
            continue
        number = int(step["step_number"])
        if number in seed_deps and seed_deps[number] != list(step.get("depends_on") or []):
            continue
        fact = seed_facts.get(number)
        if not fact:
            continue
        invocations = fact.get("invocations") if fact.get("expected_invocations", True) else None
        if invocations:
            if ((step.get("supervised_scope") or {}).get("permission") or {}).get("mode") == "conditional":
                continue  # Evidence and the optional fit belong to this confirmed run only.
            expected = fact.get("expected_invocations") or list(invocations)
            if expected and all((invocations.get(k) or {}).get("status") == "success" for k in expected):
                eligible.add(number)
            continue
        receipts = fact.get("tool_receipts") or {}
        tools = list(step.get("tools") or [])
        if receipts:
            complete = all if step.get("mode") == "comparison" else any
            if complete((receipts.get(t) or {}).get("status") == "success" for t in tools):
                eligible.add(number)
            continue
        if (fact.get("execution") or {}).get("status") == "success":
            eligible.add(number)
    return eligible
