"""Read the execution receipt associated with an explicitly selected result directory."""

import json
from pathlib import Path
from typing import Any


def execution_context(results_dir: Path) -> dict:
    context: dict[str, Any] = {"upstream_execution": "unknown", "upstream_failures": []}
    final = results_dir / "plan_final.json"
    if final.is_file():
        payload = json.loads(final.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("steps"), list):
            records = [step.get("execution") or {} for step in payload["steps"] if isinstance(step, dict)]
            failures = [row for row in records if row.get("status") == "failed"]
            scientific = [row for row in records if row.get("status") == "scientific_infeasible"]
            unfinished = [row for row in records if row.get("status") not in {"success", "scientific_infeasible"}]
            context.update(
                upstream_execution=("failed" if failures else "incomplete" if unfinished else
                                    "completed_with_scientific_limits" if scientific else "completed"),
                upstream_failures=failures,
                scientific_infeasible=scientific,
                execution_source=str(final),
            )
            return context
    summary = results_dir / "run_summary.json"
    if not summary.is_file():
        return context
    try:
        payload = json.loads(summary.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return context
    except (OSError, ValueError):
        return context
    context["upstream_execution"] = str(payload.get("execution_status") or "unknown")
    context["upstream_failures"] = [
        row for row in (payload.get("tool_usage") or [])
        if isinstance(row, dict) and (row.get("success") is False or row.get("status") == "failed")
    ]
    return context
