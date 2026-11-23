"""Read the execution receipt associated with an explicitly selected result directory."""

import json
from pathlib import Path
from typing import Any


def execution_context(results_dir: Path) -> dict:
    context: dict[str, Any] = {"upstream_execution": "unknown", "upstream_failures": []}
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
