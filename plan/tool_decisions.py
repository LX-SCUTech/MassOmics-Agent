"""Identity and freshness checks; scientific trade-offs remain with planner A."""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Any

from plan.type_repair import find_entry, step_params


def refresh_tool_decisions(plan: dict[str, Any]) -> dict[str, Any]:
    """Fill missing audit fields without rewriting A's scientific decision.

    Existing conclusions, contradictory identities and stale records must
    survive compilation so validation can reject them.  Missing scientific
    justification remains empty/unresolved until A actually reviews it;
    retrieving a chunk is not evidence of a sufficient decision.
    """
    if not isinstance(plan, dict) or not plan.get("tool_selection_version"):
        return plan
    trace = plan.setdefault("method_trace", {})
    if not isinstance(trace, dict):
        trace = {}
        plan["method_trace"] = trace
    decisions = trace.setdefault("tool_decisions", [])
    if not isinstance(decisions, list):
        return plan  # malformed supplied records must not be silently repaired
    for step in plan.get("steps") or []:
        if not isinstance(step, dict):
            continue
        stage = str(step.get("stage") or "")
        number = step.get("step_number")
        entries = [entry for tool in step.get("tools") or []
                   if (entry := find_entry(stage, str(tool))) is not None]
        candidates = [entry["keyword"] for entry in entries]
        rows = [row for row in decisions if isinstance(row, dict)
                and row.get("step_number") == number]
        for entry in entries:
            selected = entry["keyword"]
            row = next((row for row in rows
                        if find_entry(stage, str(row.get("selected_tool") or "")) == entry), None)
            if row is None:
                # Preserve contradictory/stale rows and add the missing final
                # tool record; row-count/identity checks still expose the error.
                row = {"step_number": number, "selected_tool": selected}
                decisions.append(row)
            mcp_tools = entry.get("mcp_tools") or []
            mcp = mcp_tools[0] if len(mcp_tools) == 1 else "unavailable"
            defaults = {
                "stage": stage,
                "candidates": list(candidates),
                "reason_selected_tool": selected,
                "mcp_tool": mcp,
                "backend": entry.get("backend") or mcp,
                "parameters": deepcopy(step_params(step, entry)),
                "data_facts": ["unavailable"],
                "knowledge_refs": [],
                "rejected_reasons": {},
                "decision_reason": "",
                "evidence_sufficiency": "unresolved",
                "trial_evidence": [],
                "step_fingerprint": step_fingerprint(step),
            }
            for key, value in defaults.items():
                row.setdefault(key, value)
    return plan


def complete_equivalent_replacement_parameters(plan: dict) -> list[dict]:
    """Complete omitted duplicate fields only after the declared parameters agree.

    The decision's full parameters must already match the current step. Explicit
    contradictions or unknown keys remain for strict validation; this never selects
    a parameter, backend or scientific method.
    """
    steps = {step.get("step_number"): step for step in plan.get("steps") or []}
    records = []
    for row in (plan.get("method_trace") or {}).get("tool_decisions") or []:
        step = steps.get(row.get("step_number"))
        if not step:
            continue
        entry = find_entry(str(step.get("stage") or ""), str(row.get("selected_tool") or ""))
        if not entry or entry["keyword"] != "SIMCA":
            continue
        actual = step_params(step, entry)
        replacement = row.get("replacement")
        if row.get("parameters") != actual or not isinstance(replacement, dict):
            continue
        duplicate = replacement.get("parameters", {})
        if not isinstance(duplicate, dict):
            continue
        if any(key not in actual or value != actual[key] for key, value in duplicate.items()):
            continue
        omitted = sorted(set(actual) - set(duplicate))
        if omitted:
            replacement["parameters"] = deepcopy(actual)
            records.append({"step_number": step["step_number"], "omitted_duplicate_keys": omitted,
                            "reason": "Current step and decision parameters agree; only duplicate representation completed"})
    return records


def bind_review_contracts(plan: dict) -> None:
    """Bind omitted mechanical fields to the reviewed snapshot, never overwrite conflicts.

    New reviews express scientific acceptance/reasons. Legacy explicit parameter
    copies remain validated and may not be used to alter the executable step.
    Only this real model-review ingress may register fresh program fingerprints.
    """
    steps = {s.get("step_number"): s for s in plan.get("steps") or []}
    for row in (plan.get("method_trace") or {}).get("tool_decisions") or []:
        step = steps.get(row.get("step_number"))
        if not step:
            continue
        stage = str(step.get("stage") or "")
        entry = find_entry(stage, str(row.get("selected_tool") or ""))
        if not entry or entry not in [find_entry(stage, t) for t in step.get("tools") or []]:
            continue
        names = entry.get("mcp_tools") or []
        mcp = names[0] if len(names) == 1 else "unavailable"
        for key, value in {"stage": stage, "mcp_tool": mcp,
                           "backend": entry.get("backend") or mcp,
                           "parameters": step_params(step, entry)}.items():
            row.setdefault(key, deepcopy(value))
        replacement = row.get("replacement")
        if entry["keyword"] == "SIMCA" and isinstance(replacement, dict):
            replacement.setdefault("commercial_software", False)
            replacement.setdefault("backend", entry.get("backend") or mcp)
            replacement.setdefault("parameters", deepcopy(step_params(step, entry)))
        if row.get("review_reason"):
            fingerprint = step_fingerprint(step)
            row["step_fingerprint"] = fingerprint
            row["reviewed_step_fingerprint"] = fingerprint
            row.pop("status", None)
            row.pop("stale_reason", None)


def step_fingerprint(step: dict[str, Any]) -> str:
    entries = [find_entry(str(step.get("stage") or ""), name) for name in step.get("tools") or []]
    payload = {
        "stage": step.get("stage"),
        "tools": [entry["keyword"] if entry else name
                  for entry, name in zip(entries, step.get("tools") or [])],
        "parameters": {entry["keyword"]: step_params(step, entry) for entry in entries if entry},
        "input": step.get("input_filename"), "output": step.get("output_filename"),
        "selected": (find_entry(str(step.get("stage") or ""), str(step.get("selected_output_tool") or "")) or {}).get("keyword"),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def mark_changed_decisions(before: dict, after: dict) -> None:
    old = {s.get("step_number"): s for s in before.get("steps") or []}
    new = {s.get("step_number"): s for s in after.get("steps") or []}
    for decision in (after.get("method_trace") or {}).get("tool_decisions") or []:
        number = decision.get("step_number")
        if number not in old or number not in new or step_fingerprint(old[number]) != step_fingerprint(new[number]):
            decision["status"] = "stale"
            decision["stale_reason"] = "Tool, parameters, bindings or step identity changed; A must review again"


def accept_model_reviews(plan: dict) -> None:
    """Accept an explicit A review of the exact current step at model ingress.

    Compilation never calls this function: a matching identity is not itself
    proof that A reviewed changed parameters or bindings.
    """
    steps = {step.get("step_number"): step for step in plan.get("steps") or []}
    for row in (plan.get("method_trace") or {}).get("tool_decisions") or []:
        step = steps.get(row.get("step_number"))
        if not step or not row.get("review_reason") or not row.get("decision_reason"):
            continue
        fingerprint = step_fingerprint(step)
        if row.get("reviewed_step_fingerprint") != fingerprint:
            continue
        # Retain contradictions for decision_errors; only freshness is restored.
        row.pop("status", None)
        row.pop("stale_reason", None)
        row["step_fingerprint"] = fingerprint


def decision_errors(document: dict, registry: dict | None = None) -> list[dict]:
    decisions = (document.get("method_trace") or {}).get("tool_decisions") or []
    strict = bool(document.get("tool_selection_version"))
    if not strict and not decisions:
        return []  # Legacy plans remain readable, with no claim of verified choices.
    if registry is None:
        from src.tool_registry import get_tool_registry
        registry = get_tool_registry()
    errors = []

    def fail(number: int, note: str) -> None:
        errors.append({"step": number, "status": "error", "type": "tool_decision", "tool": "", "note": note})

    numbers = {s.get("step_number") for s in document.get("steps") or []}
    for decision in decisions:
        if decision.get("step_number") not in numbers:
            fail(decision.get("step_number", 0), "tool_decision references an absent step")
    for step in document.get("steps") or []:
        number = step.get("step_number", 0)
        stage = str(step.get("stage") or "")
        entries = [find_entry(stage, tool) for tool in step.get("tools") or []]
        rows = [d for d in decisions if d.get("step_number") == number]
        if strict and len(rows) != len(entries):
            fail(number, "Each final executable tool requires one tool_decision")
        seen = set()
        for row in rows:
            if row.get("status") == "stale":
                fail(number, "tool_decision is stale; A must refresh it. "
                     f"Review current step and set reviewed_step_fingerprint={step_fingerprint(step)} "
                     "with review_reason; regenerate identity, parameters and decision_reason")
                continue
            entry = find_entry(stage, str(row.get("selected_tool") or ""))
            if not entry or entry not in entries or row.get("stage") != stage:
                fail(number, "Selected tool/stage contradicts final step tools")
                continue
            name = entry["keyword"]
            if name in seen:
                fail(number, "Duplicate final tool_decision")
            seen.add(name)
            mcp = row.get("mcp_tool")
            if mcp not in entry.get("mcp_tools", []) or mcp not in registry:
                fail(number, "MCP identity contradicts catalog/registry")
            reason_tool = find_entry(stage, str(row.get("reason_selected_tool") or row.get("selected_tool") or ""))
            if reason_tool != entry:
                fail(number, f"Structured reason conclusion contradicts selected tool; expected {name}. "
                     f"reason_selected_tool must be exactly {name!r}; actual={row.get('reason_selected_tool')!r}. "
                     "Put explanation in decision_reason, not the tool identity field.")
            if not row.get("backend") or row.get("backend") != entry.get("backend", mcp):
                fail(number, f"Backend contradicts executable catalog backend; expected {entry.get('backend') or mcp}")
            if strict:
                for key in ("candidates", "data_facts", "knowledge_refs", "rejected_reasons", "trial_evidence"):
                    if key not in row:
                        fail(number, f"Missing decision field: {key}")
                if not row.get("decision_reason") or row.get("evidence_sufficiency") not in {"sufficient", "limited", "unresolved"}:
                    fail(number, "Decision requires reason and evidence sufficiency")
                candidates = [find_entry(stage, str(c)) for c in row.get("candidates") or []]
                if entry not in candidates:
                    fail(number, "Selected tool absent from candidates")
                if row.get("evidence_sufficiency") == "unresolved" and not step.get("trial"):
                    fail(number, "Unresolved selection cannot execute without bounded trial")
            if row.get("parameters", {}) != step_params(step, entry):
                fail(number, "Decision parameters contradict executable step")
            references = {r.get("chunk_id") for r in step.get("evidence_refs") or []}
            for ref in row.get("knowledge_refs") or []:
                identity = ref.get("chunk_id") if isinstance(ref, dict) else ref
                if identity not in references:
                    expected = sorted(value for value in references if value)
                    fail(number, "Decision knowledge reference is not grounded in this step's retrieved evidence: "
                         f"missing={identity!r}; allowed_chunk_ids={expected}. "
                         "Use only an allowed chunk_id, or add the retrieved evidence to this step before review; "
                         "do not copy a reference from another step or from the general knowledge context.")
            if row.get("step_fingerprint") and row["step_fingerprint"] != step_fingerprint(step):
                fail(number, "Decision fingerprint is stale")
            if name == "SIMCA":
                replacement = row.get("replacement") or {}
                if replacement.get("commercial_software") is not False or replacement.get("backend") != row.get("backend"):
                    fail(number, "SIMCA requires explicit local replacement identity: "
                         f"expected backend={row.get('backend')!r}, commercial_software=False; "
                         f"actual backend={replacement.get('backend')!r}, "
                         f"commercial_software={replacement.get('commercial_software')!r}. "
                         "backend is an exact machine identifier; move version/path/explanation to differences. "
                         "At model-review ingress omitted identity fields are bound from the reviewed tool contract.")
                for key in ("method_correspondence", "parameters", "validation", "differences"):
                    if key not in replacement or replacement[key] in (None, "", []):
                        fail(number, f"SIMCA replacement missing {key}")
                if replacement.get("parameters") != step_params(step, entry):
                    fail(number, "SIMCA replacement parameters mismatch")
    return errors
