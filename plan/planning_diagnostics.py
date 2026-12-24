"""Persist controllable A-stage planning failures without success side effects.

A CLI/Web run may fail while generating, reviewing or finalizing a plan.  Those
failures must leave an auditable, timestamped diagnostic run plus a concise
terminal summary instead of a giant JSON dump.  Only diagnostics are written
here: no ``save_plan`` call, no successful memory record and no B/C launch.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.run_directories import BEIJING, create_run_directory

SCHEMA_VERSION = 1
FAILURE_STATUS = "planning_failed"
FAILURE_FILE = "planning_failure.json"
CANDIDATE_FILE = "failed_candidate.json"
PROMPT_AUDIT_FILE = "planning_prompt_audit.json"
ATTEMPTS_FILE = "planning_attempts.jsonl"
NOT_CAPTURED = "not_captured"


def beijing_timestamp() -> str:
    """Current Beijing time, microsecond precision with an explicit +08:00 offset."""
    return datetime.now(BEIJING).isoformat(timespec="microseconds")


def _write_json(path: Path, payload: Any) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, default=str)


def _planning_attempt_rows(planner: Any) -> list[dict]:
    """Export the planner's task-local history; never reconstruct missing history."""
    rows = getattr(planner, "planning_attempts", None)
    if rows:
        return [dict(row) for row in rows]
    return [{
        "captured": False,
        "status": NOT_CAPTURED,
        "note": "planner 未提供 planning_attempts 记录，缺失历史不被重建",
    }]


def describe_exception(exc: Exception, *, phase: str = "") -> dict:
    """Normalize any controllable failure into JSON-safe diagnostic fields."""
    from plan.validate_tools import PlanConstraintError
    if isinstance(exc, PlanConstraintError):
        return {
            "phase": exc.phase or phase,
            "origin": exc.origin or "model",
            "attempts": int(exc.attempts or 0),
            "violations": list(exc.violations or []),
            "candidate": exc.candidate,
        }
    if isinstance(exc, ValidationError):
        violations = []
        for item in exc.errors(include_input=False, include_context=False, include_url=False):
            location = ".".join(str(part) for part in item.get("loc", ()))
            violations.append({
                "step": 0, "type": "schema", "tool": "", "path": location,
                "note": str(item.get("msg", "")),
            })
        return {"phase": phase or "schema", "origin": "validation_error",
                "attempts": 0, "violations": violations, "candidate": None}
    return {
        "phase": phase or "unknown",
        "origin": f"exception:{type(exc).__name__}",
        "attempts": 0,
        "violations": [{
            "step": 0, "type": "exception", "tool": "", "path": "",
            "note": f"{type(exc).__name__}: {exc}",
        }],
        "candidate": None,
    }


def record_planning_failure(output_root, exc, *, phase, planner=None, run_dir=None):
    """Report one failed request or route, keeping the full audit separate."""
    from plan.validate_tools import PlanConstraintError

    details = describe_exception(exc, phase=phase)
    rows = getattr(planner, "planning_attempts", None)
    if rows and phase in {"generation", "review"} and not isinstance(exc, PlanConstraintError):
        last = rows[-1]
        # Knowledge failures are handled as warnings before route generation.
        if last.get("agent_role") == "core_planner" and last.get("status") in {
            "request_failed", "truncated", "rejected", "context_budget_exceeded",
        }:
            details.update(phase=last["agent_role"], attempts=last.get("candidate_attempt", 0))
    try:
        saved = save_planning_failure(output_root, planner=planner, run_dir=run_dir, **details)
    except (OSError, ValueError, TypeError) as error:
        return details, None, f"{type(error).__name__}: {error}"
    return details, saved, None


def save_planning_failure(output_root: Any, *, phase: str, origin: str = "",
                          attempts: int = 0, violations: list | None = None,
                          candidate: Any = None, planner: Any = None,
                          run_dir: Path | None = None) -> dict:
    """Write failure records in the current run or allocate a diagnostic run.

    ``OSError`` is intentionally not swallowed: the caller keeps the original
    failure and reports that diagnostics could not be saved.
    """
    from plan.confirmation import CONFIRMED_PLAN, PLAN_CONFIRMATION

    run_dir = Path(run_dir) if run_dir is not None else create_run_directory(output_root)
    violations = list(violations or [])
    prompt_audit = list(getattr(planner, "prompt_audit", None) or [])
    attempt_rows = _planning_attempt_rows(planner)

    candidate_name = None
    if candidate is not None:
        candidate_name = CANDIDATE_FILE
        _write_json(run_dir / CANDIDATE_FILE, candidate)

    with open(run_dir / ATTEMPTS_FILE, "w", encoding="utf-8") as handle:
        for row in attempt_rows:
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    _write_json(run_dir / PROMPT_AUDIT_FILE, prompt_audit)

    payload = {
        "schema_version": SCHEMA_VERSION,
        "status": FAILURE_STATUS,
        "executed": False,
        "created_at": beijing_timestamp(),
        "run_id": run_dir.name,
        "phase": phase,
        "origin": origin,
        "attempts": int(attempts or 0),
        "planning_attempts_recorded": sum(row.get("captured") is not False for row in attempt_rows),
        "planning_attempts_captured": bool(getattr(planner, "planning_attempts", None)),
        "prompt_audit_captured": bool(prompt_audit),
        "plan_files_present": [name for name in (CONFIRMED_PLAN, PLAN_CONFIRMATION)
                               if (run_dir / name).is_file()],
        "logical_requests": int(getattr(planner, "_logical_request_count", 0) or 0),
        "violations": violations,
        "candidate_file": candidate_name,
        "artifacts": {
            "planning_failure": FAILURE_FILE,
            "failed_candidate": candidate_name,
            "planning_prompt_audit": PROMPT_AUDIT_FILE,
            "planning_attempts": ATTEMPTS_FILE,
        },
    }
    _write_json(run_dir / FAILURE_FILE, payload)
    return {
        "run_dir": str(run_dir),
        "failure_file": str(run_dir / FAILURE_FILE),
        "candidate_file": str(run_dir / candidate_name) if candidate_name else None,
        "planning_failure": payload,
    }
