"""Bounded LC-MS candidate trial bookkeeping.

The controller deliberately does not rank scientific quality; it only enforces
the declared budget and keeps candidate outputs isolated from formal inputs.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable
from pathlib import Path
import csv
import json


TERMINAL = {"selected", "unresolved", "blocked", "budget_exhausted", "cancelled"}


def representative_subset(input_dir: str, metadata_csv: str, destination: str) -> dict:
    """Select real metadata rows and expose only their corresponding input files."""
    if not metadata_csv:
        raise ValueError("trial requires explicit metadata sample roles")
    with open(metadata_csv, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    columns = {key.strip().lower(): key for key in fields}
    sample = columns.get("sample") or columns.get("sample_id")
    group = columns.get("group")
    role = next((columns[key] for key in ("sampletype", "sample_type", "role", "type") if key in columns), None)
    if not sample or not group or not role:
        raise ValueError("trial requires metadata Sample, Group and explicit Role columns")
    order = next((columns[key] for key in ("injection_order", "run_order", "order") if key in columns), None)
    batch = columns.get("batch")
    root = Path(input_dir)
    if not root.is_dir():
        raise ValueError("trial input_dir is not a directory")
    paths = {p.name: p for p in root.iterdir() if p.is_file() or p.is_dir()}
    matched = []
    seen_samples: set[str] = set()
    for row in rows:
        identity = str(row[sample]).strip()
        if not identity or identity in {".", ".."} or Path(identity).name != identity:
            raise ValueError("trial metadata sample identity must be a single safe name")
        if identity in seen_samples:
            raise ValueError("trial metadata contains duplicate sample identity")
        seen_samples.add(identity)
        candidates = [p for p in paths.values() if p.name == identity or p.stem == identity]
        if len(candidates) == 1:
            matched.append((row, candidates[0]))
    if not matched:
        raise ValueError("trial metadata has no unambiguous matching input files")
    def sorting(item):
        row, path = item
        try:
            rank = float(row[order]) if order else 0.0
        except (TypeError, ValueError):
            rank = 0.0
        return (rank, str(row[sample]), path.name)
    pools = {}
    for item in matched:
        row, _ = item
        kind = row[role].strip().lower()
        if kind in {"qc", "quality control", "pool"}:
            bucket = "qc"
        elif kind in {"blank", "solvent"}:
            bucket = "blank"
        elif kind in {"sample", "biological", "bio"}:
            bucket = "biological:" + row[group]
        else:
            continue
        pools.setdefault(bucket, []).append(item)
    selected = {}
    for bucket, pool in sorted(pools.items()):
        pool = sorted(pool, key=sorting)
        count = min(3 if bucket == "qc" else 1, len(pool))
        indices = {round(i * (len(pool) - 1) / max(count - 1, 1)) for i in range(count)}
        if batch:
            for value in sorted({r[batch] for r, _ in pool}):
                indices.add(next(i for i, (r, _) in enumerate(pool) if r[batch] == value))
        for index in indices:
            row, path = pool[index]
            selected[path.name] = (row, path)
    if not selected:
        raise ValueError("trial has no samples with verified metadata roles")
    for _, path in selected.values():
        resolved = path.resolve()
        if root.resolve() not in resolved.parents and resolved != root.resolve():
            raise ValueError("trial input escapes declared input_dir")
    target = Path(destination)
    if target.exists():
        raise ValueError("trial subset destination already exists")
    target.mkdir(parents=True, exist_ok=False)
    data = target / "inputs"
    data.mkdir()
    selected_rows = []
    for name, (row, path) in sorted(selected.items()):
        resolved = path.resolve()
        (data / name).symlink_to(resolved, target_is_directory=path.is_dir())
        selected_rows.append(row)
    subset_metadata = target / "metadata.csv"
    with subset_metadata.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(selected_rows)
    audit = {"input_dir": str(data), "metadata_csv": str(subset_metadata),
             "sample_ids": [r[sample] for r in selected_rows],
             "roles": {key: sum(1 for r, _ in selected.values() if r[role].strip().lower() in
                        ({"qc", "quality control", "pool"} if key == "qc" else {"blank", "solvent"}))
                       for key in ("qc", "blank")},
             "order_coverage": "observed" if order else "unavailable",
             "batch_coverage": "observed" if batch else "unavailable",
             "full_injection_records": rows, "formal_input_bound": False}
    (target / "sampling_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return audit


def collect_trial_quality(output_dir: str, metadata_path: str = "", input_dir: str = "") -> dict[str, dict[str, Any]]:
    """Collect observation-only candidate quality facts from declared artifacts."""
    from plan.trial_quality import collect_trial_quality as collect
    return collect(output_dir, metadata_path=metadata_path, input_dir=input_dir)


def record_trial_selection(trials: dict, decisions: list[dict]) -> dict:
    """Record A's post-trial choice; no subset artifact becomes a formal input."""
    from copy import deepcopy
    result = deepcopy(trials)
    for group, trial in result.items():
        if trial.get("status") in {"blocked", "budget_exhausted", "cancelled"}:
            continue
        step = str(group).removeprefix("step_")
        rows = [row for row in decisions if str(row.get("step_number")) == step
                and row.get("evidence_sufficiency") in {"sufficient", "limited"}
                and row.get("decision_reason") and row.get("status") != "stale"]
        selected = [row for row in rows if row.get("selected_tool") in trial.get("candidates", [])]
        if len(selected) != 1:
            continue
        row = selected[0]
        if not any(run.get("candidate") == row["selected_tool"] and run.get("status") == "success"
                   for run in trial.get("runs", [])):
            continue
        trial.update(status="selected", selected=row["selected_tool"],
                     selected_output_tool=row["selected_tool"],
                     selection_reason=row["decision_reason"], formal_input_binding=False,
                     trial_stop="selected")
    return result


@dataclass
class TrialController:
    candidates: list[str]
    budget_seconds: int = 1800
    max_candidates: int = 2
    runs: list[dict[str, Any]] = field(default_factory=list)
    status: str = "pending"
    selection_reason: str = ""

    def __post_init__(self) -> None:
        self.candidates = list(dict.fromkeys(str(c) for c in self.candidates if str(c).strip()))
        # Two remains the legacy task default, not a permanent scientific limit.
        self.candidates = self.candidates[: max(int(self.max_candidates), 0)]
        if not self.candidates or self.budget_seconds <= 0:
            self.status = "blocked"

    def record(self, result: dict[str, Any]) -> dict[str, Any]:
        """Record one already executed candidate without executing it again.

        The async executor uses this hook because MCP calls are awaitable.  It has the same
        one-run and isolation guarantees as :meth:`execute`.
        """
        if self.status in TERMINAL:
            return dict(result)
        candidate = str(result.get("candidate") or "")
        if candidate not in self.candidates or any(r.get("candidate") == candidate for r in self.runs):
            return {**result, "recorded": False, "output_isolated": True, "formal_input_bound": False}
        item = dict(result)
        item["candidate"] = candidate
        item["output_isolated"] = True
        item["formal_input_bound"] = False
        self.runs.append(item)
        if item.get("cancelled"):
            self.status = "cancelled"
        return item

    def finalize(self, *, selected: str | None = None, reason: str = "") -> dict[str, Any]:
        """Close the trial after all permitted candidate calls have been made."""
        if self.status in {"cancelled", "blocked", "budget_exhausted"}:
            return self.summary()
        elapsed = sum(max(int(r.get("elapsed_seconds") or 0), 0) for r in self.runs)
        if elapsed >= self.budget_seconds and len(self.runs) < len(self.candidates):
            self.status = "budget_exhausted"
        else:
            marked = [r.get("candidate") for r in self.runs if r.get("selected")]
            selected = selected or (marked[0] if len(marked) == 1 else None)
            if selected in self.candidates and any(r.get("candidate") == selected
                    and r.get("status", "success") == "success" for r in self.runs):
                self.status = "selected"
                self.selection_reason = reason
                for item in self.runs:
                    item["selected"] = item.get("candidate") == selected
                    item["formal_input_bound"] = False
            else:
                self.status = "blocked" if not self.runs or all(
                    r.get("status") in {"failed", "skipped"} for r in self.runs) else "unresolved"
        return self.summary()

    def execute(self, runner: Callable[[str, int], dict[str, Any]], *, elapsed_seconds: int = 0) -> dict[str, Any]:
        if self.status in TERMINAL:
            return self.summary()
        if elapsed_seconds >= self.budget_seconds:
            self.status = "budget_exhausted"
            return self.summary()
        remaining = self.budget_seconds - elapsed_seconds
        for index, candidate in enumerate(self.candidates):
            if index >= 2 or remaining <= 0:
                self.status = "budget_exhausted"
                break
            result = dict(runner(candidate, remaining))
            result.setdefault("candidate", candidate)
            result = self.record(result)
            consumed = int(result.get("elapsed_seconds") or 0)
            remaining -= max(consumed, 0)
            if result.get("cancelled"):
                self.status = "cancelled"
                break
            if remaining <= 0:
                self.status = "budget_exhausted"
                break
        if self.status == "pending":
            self.finalize()
        return self.summary()

    def summary(self) -> dict[str, Any]:
        selected_candidate = next((r.get("candidate") for r in self.runs if r.get("selected")), None) \
            if self.status == "selected" else None
        return {
            "status": self.status,
            "budget_seconds": self.budget_seconds,
            "candidates": list(self.candidates),
            "runs": list(self.runs),
            "selected": selected_candidate,
            "selected_output_tool": selected_candidate,
            "manifest": [r.get("manifest") for r in self.runs if r.get("manifest")],
            "selection_reason": self.selection_reason,
            "trial_stop": self.status,
            "formal_input_binding": False,
        }
