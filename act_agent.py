"""In-process bridge from Agent A plans to Agent B execution.

Two execution modes share the same core (`run_executor` / `src.executor`):

- one-shot: legacy plans without phased steps run exactly as before;
- staged: plans with ``execution_strategy="staged_autonomous_replanning"`` run
  the exploration phase, write a structured ``scientific_diagnostic.json`` from
  real facts, let Agent A replan the remaining phases via
  ``Planner.replan_from_diagnostics``, and continue without intermediate user
  confirmation.

Correction guarantees for staged runs:

- the **complete** plan is preflighted once per plan version; execution then
  selects the requested phase's stages instead of preflighting a phase fragment
  (a fragment sees RAW inputs and silently re-inserts conversion/XCMS);
- the live ``ArtifactManifest`` and the accumulated ``stage_output_dirs`` are
  carried across phases so continuation does not start from scratch;
- a replan may revise already-executed work only when the program-owned replan
  record carries real diagnostic facts and reasons; the phase that changed and
  every dependent downstream phase are then invalidated as a conservative
  suffix (manifest references, stage output anchors, completed/attempted
  markers and the execution-plan cache are reset) and re-executed within the
  original budget;
- an upstream revision without diagnostic evidence is rejected explicitly;
- invalidated manifest references are removed from the live manifest but the
  physical files and per-attempt receipts stay on disk, so prior evidence is
  never deleted;
- unchanged work is reused only when the recorded input/params/tool-version
  fingerprint still matches; a repeated, already-seen scientific attempt halts
  instead of recomputing;
- replan/diagnostic failures make the outcome ``partial``/``failed``, never
  ``completed``;
- total phase executions and duplicate unchanged replans are bounded;
- each phase's plan/summary/manifest/receipt/log is kept under its own attempt
  directory so later phases never overwrite earlier evidence.
"""

from __future__ import annotations

import json
import copy
import os
import re
import shutil
import traceback
from pathlib import Path

import config as cfg
from agent_b.preflight import prepare_execution_plan
from plan.schema import PlanDocument
from run_executor import execute_phase, run_execution
from src.run_directories import create_run_directory, existing_run_directory

COMPLETED_PHASE = "__completed__"

_TOOL_FINGERPRINT_CACHE: dict[str, dict] = {}
_TOOL_REGISTRY: dict | None = None
_TOOL_REGISTRY_LOADED = False


def _file_stat_fingerprint(path: str | os.PathLike) -> dict:
    """Stat-only input identity; large RAW files are never hashed again.

    Files use size + mtime_ns, directories use their resolved path. Missing
    paths fall back to the literal value at the call site.
    """
    try:
        stat = os.stat(path)
    except OSError:
        return {}
    resolved = os.path.abspath(str(path))
    if os.path.isdir(path):
        return {"path": resolved, "directory": True,
                "files": [{"path": str(item.relative_to(Path(path))),
                           "size": item.stat().st_size, "mtime_ns": item.stat().st_mtime_ns}
                          for item in sorted(Path(path).rglob("*")) if item.is_file()]}
    return {"path": resolved, "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _tool_source_fingerprint(tool: str) -> dict:
    """Best-effort tool version/source identity, cached per process.

    The registry is resolved once. Within a single staged run a tool's
    implementation cannot change, so the tool name plus the resolved source
    stat is sufficient to prove same-run reuse of a completed step.
    """
    cached = _TOOL_FINGERPRINT_CACHE.get(tool)
    if cached is not None:
        return cached
    global _TOOL_REGISTRY, _TOOL_REGISTRY_LOADED
    if not _TOOL_REGISTRY_LOADED:
        _TOOL_REGISTRY_LOADED = True
        try:
            from src.tool_registry import get_tool_registry

            _TOOL_REGISTRY = get_tool_registry() or {}
        except Exception:  # noqa: BLE001 — registry is optional for fingerprinting
            _TOOL_REGISTRY = {}
    entry = (_TOOL_REGISTRY or {}).get(tool) or {}
    fingerprint: dict = {"tool": tool}
    fingerprint["registration"] = entry
    tool_root = Path(__file__).resolve().parent / "src"
    fingerprint["implementation"] = [_file_stat_fingerprint(path)
        for path in [tool_root / "mcp_server" / "server.py", *sorted((tool_root / "tools").glob("*.py"))]]
    for key in ("version", "tool_version"):
        if entry.get(key):
            fingerprint["version"] = str(entry[key])
            break
    for key in ("source", "source_path", "module", "file"):
        value = entry.get(key)
        if value:
            fingerprint["source"] = _file_stat_fingerprint(str(value)) or str(value)
            break
    _TOOL_FINGERPRINT_CACHE[tool] = fingerprint
    return fingerprint


def _read_json(path: str | os.PathLike) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _write_json(path: str | os.PathLike, value) -> str:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str),
                      encoding="utf-8")
    return str(target)


def _phase_slug(phase_id: str) -> str:
    slug = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(phase_id or "")).strip("_")
    return slug or "phase"


def _deep_merge(base: dict, extra: dict) -> dict:
    """Merge two run summaries without dropping earlier phases' evidence lists."""
    merged = dict(base)
    for key, value in extra.items():
        current = merged.get(key)
        if isinstance(current, list) and isinstance(value, list):
            merged[key] = current + value
        elif isinstance(current, dict) and isinstance(value, dict):
            merged[key] = _deep_merge(current, value)
        else:
            merged[key] = value
    return merged


class ActAgent:
    def __init__(
        self,
        plan: PlanDocument,
        *,
        plan_path: str = "",
        data_path: str = "",
        metadata_path: str = "",
        data_description: str = "",
        outputspace: str = "",
        run_output_dir: str = "",
        planner=None,
        data_profile: dict | None = None,
        max_retries: int = 3,
    ):
        self.plan = plan
        self.plan_path = plan_path
        self.data_path = data_path
        self.metadata_path = metadata_path
        self.data_description = data_description
        self.outputspace = outputspace or cfg.MOA_OUTPUTSPACE
        self.run_output_dir = run_output_dir
        # Planner is required only for autonomous replanning; a missing planner
        # marks the outcome degraded instead of pretending the run completed.
        self.planner = planner
        self.data_profile = dict(data_profile or {})
        self.max_retries = max_retries

        # Cross-phase runtime state.
        self._artifact_manifest = None
        self._stage_output_dirs: list[dict] = []
        self._executed_phases: set[str] = set()
        self._attempted_phases: set[str] = set()
        self._executed_records: dict[str, list[dict]] = {}
        self._execution_plan_cache: dict[int, tuple[str, list[str]]] = {}
        self._unsupported_run_config: list[str] = []
        # Reuse / invalidation bookkeeping (all in-memory, no persistent cache).
        self._executed_fingerprints: dict[tuple[str, int], str] = {}
        self._executed_phase_keys: dict[str, list[tuple[str, int]]] = {}
        self._phase_output_dirs: dict[str, list[dict]] = {}
        self._phase_manifest_names: dict[str, set[str]] = {}
        self._phase_attempts: dict[str, list[int]] = {}
        self._invalidated_attempts: list[dict] = []
        self._seen_plan_fingerprints: set[str] = set()
        self._plan_fingerprint_log: list[dict] = []

    # ------------------------------------------------------------------ 入口

    def run(self) -> dict:
        if self.plan.is_staged():
            return self.run_staged()
        return self.run_one_shot()

    def run_one_shot(self) -> dict:
        """Legacy path: execute the validated plan in a single run directory."""
        source_path = Path(self.plan_path)
        if not self.plan_path:
            raise ValueError("ActAgent requires a saved plan_path")
        if not source_path.is_file():
            raise FileNotFoundError(source_path)

        original = json.loads(source_path.read_text(encoding="utf-8"))
        execution, transformations = prepare_execution_plan(
            original,
            data_path=self.data_path,
            metadata_path=self.metadata_path,
            data_description=self.data_description,
            data_profile=self.data_profile,
        )
        staging = (existing_run_directory(self.outputspace, self.run_output_dir)
                   if self.run_output_dir else create_run_directory(self.outputspace))
        execution_path = staging / f"execution_plan_{source_path.stem}.json"
        execution_path.write_text(
            json.dumps(execution, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        outcome = run_execution(
            plan_path=str(execution_path),
            data_path=self.data_path,
            metadata_path=self.metadata_path,
            outputspace=self.outputspace,
            goal=self.plan.goal,
            max_retries=self.max_retries,
            run_output_dir=str(staging),
        )
        run_dir_value = str(outcome.get("run_dir") or "")
        if run_dir_value:
            run_dir = Path(run_dir_value)
            if run_dir.is_dir():
                shutil.copy2(source_path, run_dir / "original_plan.json")
                (run_dir / "plan_transformations.json").write_text(
                    json.dumps(transformations, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
        outcome["execution_plan_path"] = str(execution_path)
        return outcome

    # ------------------------------------------------------------------ 分阶段

    def run_staged(self) -> dict:
        """Run the exploration phase → diagnostic → autonomous replan → rest."""
        source_path = Path(self.plan_path)
        if not self.plan_path:
            raise ValueError("ActAgent requires a saved plan_path")
        if not source_path.is_file():
            raise FileNotFoundError(source_path)

        original_payload = json.loads(source_path.read_text(encoding="utf-8"))
        run_dir = (existing_run_directory(self.outputspace, self.run_output_dir)
                   if self.run_output_dir else create_run_directory(self.outputspace))
        os.makedirs(run_dir, exist_ok=True)
        _write_json(run_dir / "original_plan.json", original_payload)
        # Reset cross-phase state so a re-run of run_staged starts clean.
        self._artifact_manifest = None
        self._stage_output_dirs = []
        self._executed_phases = set()
        self._attempted_phases = set()
        self._executed_records = {}
        self._execution_plan_cache = {}
        self._unsupported_run_config = []
        self._executed_fingerprints = {}
        self._executed_phase_keys = {}
        self._phase_output_dirs = {}
        self._phase_manifest_names = {}
        self._phase_attempts = {}
        self._invalidated_attempts = []
        self._seen_plan_fingerprints = set()
        self._plan_fingerprint_log = []

        initial_phases = self.plan.ordered_phases()
        exploration = (self.plan.exploration_phase or "").strip()
        if exploration not in initial_phases:
            exploration = initial_phases[0]
        budget = max(0, int(self.plan.replanning_budget or 0))
        # Each replan may conservatively invalidate a suffix of at most
        # ``len(initial_phases)`` phases; keep the original replan budget as the
        # authority while allowing a suffix to actually re-run.
        max_phase_executions = max(1, len(initial_phases) * (budget + 1))
        initial_fingerprint = self._plan_fingerprint(self.plan)
        self._seen_plan_fingerprints.add(initial_fingerprint)
        self._plan_fingerprint_log.append({
            "plan_version": int(self.plan.plan_version or 1),
            "fingerprint": initial_fingerprint,
        })

        current_plan = self.plan
        phase_outcomes: list[dict] = []
        phase_attempts: list[dict] = []
        replans: list[dict] = []
        degraded_reasons: list[str] = []
        diagnostic_path = ""
        primary_diagnostic_path = ""
        revision_path = ""
        replan_error = ""
        observed_groups: dict = {}
        replan_attempts = 0
        diagnostic_count = 0
        budget_noted = False

        while True:
            remaining = [p for p in current_plan.ordered_phases()
                         if p not in self._attempted_phases]
            if not remaining:
                break
            if len(phase_attempts) >= max_phase_executions:
                degraded_reasons.append("phase_execution_bound_exceeded")
                replans.append({
                    "status": "halted", "reason":
                    f"phase execution bound {max_phase_executions} reached; stopping staged run",
                })
                break
            phase_id = remaining[0]
            if not phase_attempts and exploration in remaining:
                phase_id = exploration
            attempt = len(phase_attempts) + 1
            self._active_phase_execution_started = False
            try:
                outcome = self._execute_phase(current_plan, phase_id, run_dir, attempt)
            except Exception as exc:  # noqa: BLE001 — record, do not crash the staged run
                outcome = {
                    "status": ("phase_error" if self._active_phase_execution_started else "preflight_error"),
                    "exit_code": 3,
                    "phase_id": phase_id, "phase_attempt": attempt,
                    "error": f"{type(exc).__name__}: {exc}",
                    "error_type": type(exc).__name__,
                    "traceback": traceback.format_exc(),
                }
                # Preflight may fail before execute_phase creates any evidence.
                # Persist the failure before building diagnostics or replanning.
                snapshot = run_dir / "phase_attempts" / _phase_slug(phase_id) / f"attempt_{attempt}"
                failure = {**outcome, "tool_execution_started": self._active_phase_execution_started,
                           "execution_status": "failed"}
                for name in ("run_summary.json", "execution_receipt.json"):
                    target = snapshot / name
                    _write_json(target, {**_read_json(target), **failure})
                reason = "phase_execution_error" if self._active_phase_execution_started else "preflight_failed"
                degraded_reasons.append(f"{reason}:{phase_id}")
            phase_outcomes.append(outcome)
            phase_attempts.append({
                "phase_id": phase_id,
                "attempt": attempt,
                "status": outcome.get("status"),
                "exit_code": outcome.get("exit_code"),
                **({"error": outcome["error"], "error_type": outcome.get("error_type", "")}
                   if outcome.get("error") else {}),
            })
            self._attempted_phases.add(phase_id)
            self._phase_attempts.setdefault(phase_id, []).append(attempt)
            phase_completed = str(outcome.get("status")) == "completed"
            if str(outcome.get("status")) in {"phase_mapping_error", "upstream_input_unresolved"}:
                degraded_reasons.append(f"phase_execution_blocked:{phase_id}")
                replans.append({
                    "status": "halted", "trigger_phase": phase_id,
                    "reason": "phase selection/upstream artifact resolution blocked; "
                              "stopping staged run instead of re-running preprocessing",
                })
                break

            if phase_completed:
                # Only completed work becomes reusable input for replanning. The
                # recorded fingerprint is what a later replan must match to keep
                # this phase without recomputation.
                executed_steps = self._phase_plan(current_plan, [phase_id]).steps
                for step in executed_steps:
                    key = ((step.phase or "").strip(), step.step_number)
                    self._executed_fingerprints[key] = self._step_fingerprint(step)
                    phase_keys = self._executed_phase_keys.setdefault(phase_id, [])
                    if key not in phase_keys:
                        phase_keys.append(key)
                self._executed_phases.add(phase_id)
                self._executed_records[phase_id] = [{
                    "step_number": step.step_number,
                    "description": step.description,
                    "tools": list(step.tools),
                    "tool_parameters": step.tool_parameters,
                } for step in executed_steps]
                # Executed set changed: re-preflight so later phase selection
                # marks these steps as completed and never selects them again.
                self._execution_plan_cache = {}
            else:
                degraded_reasons.append(f"phase_failed:{phase_id}")

            diagnostic = None
            try:
                diagnostic, diagnostic_path = self._build_diagnostic(
                    run_dir, phase_id, diagnostic_count, attempt
                )
            except Exception as exc:  # noqa: BLE001 — diagnostics must not abort the run
                replans.append({
                    "status": "diagnostic_failed", "trigger_phase": phase_id,
                    "error": f"{type(exc).__name__}: {exc}",
                })
                degraded_reasons.append("diagnostic_failed")
            if diagnostic is not None:
                if diagnostic_count == 0:
                    primary_diagnostic_path = diagnostic_path
                diagnostic_count += 1
                if not observed_groups:
                    observed_groups = self._diagnostic_groups(diagnostic)

            if not [p for p in current_plan.ordered_phases()
                    if p not in self._attempted_phases]:
                break
            if replan_attempts >= budget:
                if not budget_noted:
                    reason = "replanning_budget exhausted; remaining phases executed as planned"
                    replans.append({
                        "status": "skipped", "trigger_phase": phase_id, "reason": reason,
                    })
                    budget_noted = True
                continue
            replan_attempts += 1

            if self.planner is None:
                replans.append({"status": "unavailable", "trigger_phase": phase_id,
                                "reason": "no planner supplied for autonomous replanning"})
                degraded_reasons.append("planner_unavailable")
                continue
            if diagnostic is None:
                replans.append({"status": "failed", "trigger_phase": phase_id,
                                "reason": "no diagnostic available; replanning skipped"})
                degraded_reasons.append("replan_without_diagnostic")
                continue
            try:
                revised = self.planner.replan_from_diagnostics(
                    current_plan, diagnostic, goal=self.plan.goal,
                    data_profile=self.data_profile,
                    executed=self._executed_context(),
                )
            except Exception as exc:  # noqa: BLE001 — explicit failure, never silent success
                replan_error = f"{type(exc).__name__}: {exc}"
                from plan.planning_diagnostics import describe_exception
                failure = describe_exception(exc, phase="replan_from_diagnostics")
                candidate = failure.pop("candidate", None)
                try:
                    failure_dir = run_dir / "replanning_failure" / f"attempt_{attempt}"
                    _write_json(failure_dir / "planning_failure.json", {
                        **failure, "status": "planning_failed", "trigger_phase": phase_id,
                        "downstream_executed": False,
                        "candidate_file": "failed_candidate.json" if candidate is not None else None,
                    })
                    if candidate is not None:
                        _write_json(failure_dir / "failed_candidate.json", candidate)
                    _write_json(failure_dir / "planning_prompt_audit.json",
                                getattr(self.planner, "prompt_audit", []) or [])
                    _write_json(failure_dir / "planning_attempts.json",
                                getattr(self.planner, "planning_attempts", []) or [])
                except Exception as save_exc:  # preserve the original planning failure
                    replan_error += f"; diagnostic save failed: {type(save_exc).__name__}: {save_exc}"
                replans.append({
                    "status": "failed", "trigger_phase": phase_id, "error": replan_error,
                    "reason": "replanning failed; stopped before executing unvalidated downstream steps",
                })
                degraded_reasons.append("replan_failed")
                break

            if not revised.ordered_phases() or not revised.is_staged():
                replans.append({
                    "status": "invalid", "trigger_phase": phase_id,
                    "error": "replanned plan has no usable phased steps",
                })
                degraded_reasons.append("replan_invalid")
                continue

            self._restore_artifact_aliases(current_plan, revised)
            changes = self._plan_changes(current_plan, revised)
            if not changes:
                # Do not recompute this attempt. A later phase still produces
                # new evidence and may use the remaining original budget.
                replans.append({
                    "status": "duplicate", "trigger_phase": phase_id,
                    "reason": "replanned plan is unchanged; no new scientific attempt",
                })
                continue
            invalidation = self._plan_invalidation(current_plan, revised)

            if invalidation["invalidated_attempted_phases"]:
                # An upstream revision is only accepted with program-owned
                # diagnostic facts and reasons; otherwise keep the current plan.
                facts, reasons = self._replan_evidence(revised)
                if not facts or not reasons:
                    replans.append({
                        "status": "rejected_unverified_upstream_change",
                        "trigger_phase": phase_id,
                        "error": "changing executed steps requires diagnostic facts and reasons",
                        "reason": "replan_records carries no program-owned diagnostic facts/reasons; "
                                  "keeping the current plan",
                        "upstream_invalidation": invalidation,
                    })
                    degraded_reasons.append("upstream_change_without_evidence")
                    continue
                invalidation["evidence"] = {
                    "diagnostic_facts": facts,
                    "reasons": reasons,
                }

            plan_fingerprint = self._plan_fingerprint(revised)
            if plan_fingerprint in self._seen_plan_fingerprints:
                replans.append({
                    "status": "duplicate", "trigger_phase": phase_id,
                    "reason": "replanned plan repeats an already-seen scientific attempt; "
                              "halting instead of recomputing",
                    "plan_fingerprint": plan_fingerprint,
                })
                continue

            applied: dict = {}
            if invalidation["invalidated_attempted_phases"]:
                applied = self._apply_invalidation(invalidation)
            self._seen_plan_fingerprints.add(plan_fingerprint)
            self._plan_fingerprint_log.append({
                "plan_version": int(revised.plan_version or 1),
                "fingerprint": plan_fingerprint,
            })

            previous_version = current_plan.plan_version
            current_plan = revised
            revision_path = self._save_revised_plan(run_dir, revised)
            replan_entry = {
                "status": "ok",
                "trigger_phase": phase_id,
                "original_plan_version": previous_version,
                "revised_plan_version": revised.plan_version,
                "diagnostic_path": os.path.basename(diagnostic_path),
                "plan_changes": changes,
                "reasons": [reason for record in revised.replan_records for reason in record.reasons],
                "plan_fingerprint": plan_fingerprint,
            }
            if invalidation["invalidated_attempted_phases"]:
                replan_entry["upstream_invalidation"] = {**invalidation, **applied}
            replans.append(replan_entry)

        if not revision_path:
            revision_path = str(run_dir / "revised_plan.json")
            (run_dir / "revised_plan.json").write_text(self.plan.to_json(), encoding="utf-8")

        # Keep the on-disk manifest in sync with the live one even when the run
        # stops right after an invalidation and before the next phase re-runs:
        # the file must never advertise stale upstream outputs.
        if self._artifact_manifest is not None:
            _write_json(run_dir / "artifact_manifest.json",
                        self._artifact_manifest.to_dict(compact=True, root=run_dir))

        # Invalidated attempts are history: only current (valid) attempts decide
        # the aggregate status, so a superseded failure does not fail the run and
        # a superseded success does not mask a later failure.
        invalidated_attempt_keys = {
            (str(item.get("phase_id") or ""), int(item.get("attempt") or 0))
            for item in self._invalidated_attempts
        }
        current_outcomes = [
            outcome for outcome in phase_outcomes
            if (str(outcome.get("phase_id") or ""),
                int(outcome.get("phase_attempt") or 1)) not in invalidated_attempt_keys
        ]
        phase_statuses = [str(item.get("status")) for item in current_outcomes]
        recovered_phases = (
            {str(item.get("phase_id")) for item in current_outcomes if item.get("status") == "completed"}
            - {str(item.get("phase_id")) for item in current_outcomes if item.get("status") != "completed"}
        ) & {phase for phase, _attempt in invalidated_attempt_keys}
        resolved_degraded_reasons = [
            reason for reason in degraded_reasons
            if reason.partition(":")[0] in {"phase_failed", "phase_execution_error", "preflight_failed"}
            and reason.partition(":")[2] in recovered_phases
        ]
        degraded_reasons = [reason for reason in degraded_reasons
                            if reason not in resolved_degraded_reasons]
        if not current_outcomes:
            aggregate_status = "failed"
        elif any(status != "completed" for status in phase_statuses):
            aggregate_status = "failed"
        elif degraded_reasons:
            # Replanning/diagnostics were unavailable or rejected: the executed
            # fallback was not scientifically re-validated, so never "completed".
            aggregate_status = "partial"
        else:
            aggregate_status = "completed"

        self._write_aggregate_summary(run_dir, phase_outcomes, aggregate_status)

        trace = {
            "schema_version": 1,
            "run_id": run_dir.name,
            "goal": self.plan.goal,
            "execution_strategy": self.plan.execution_strategy,
            "exploration_phase": exploration,
            "replanning_budget": budget,
            "max_phase_executions": max_phase_executions,
            "group_design_policy": self.plan.group_design_policy,
            "observed_metadata_groups": observed_groups,
            "executed_phases": sorted(self._executed_phases),
            "phase_attempts": phase_attempts,
            "replans": replans,
            "plan_fingerprints": self._plan_fingerprint_log,
            "invalidated_phase_attempts": self._invalidated_attempts,
            "replan_error": replan_error,
            "degraded_reasons": degraded_reasons,
            "resolved_degraded_reasons": resolved_degraded_reasons,
            "unsupported_run_config": self._unsupported_run_config,
            "scientific_fallback_unverified": bool(degraded_reasons),
            "scientific_validity": "requires_independent_assessment",
            "artifacts": {
                "original_plan": "original_plan.json",
                "revised_plan": os.path.basename(revision_path),
                "scientific_diagnostic": (os.path.basename(primary_diagnostic_path)
                                          if primary_diagnostic_path else ""),
            },
        }
        replan_trace_path = _write_json(run_dir / "replan_trace.json", trace)

        return {
            "status": aggregate_status,
            "exit_code": 0 if aggregate_status == "completed" else 3,
            "run_dir": str(run_dir),
            "execution_plan_path": next((item["execution_plan_path"] for item in reversed(phase_outcomes)
                                         if item.get("execution_plan_path")), revision_path),
            "original_plan_path": str(run_dir / "original_plan.json"),
            "revised_plan_path": revision_path,
            "diagnostic_path": (primary_diagnostic_path
                                or str(run_dir / "scientific_diagnostic.json")),
            "replan_trace_path": replan_trace_path,
            "replan_error": replan_error,
            "degraded_reasons": degraded_reasons,
            "phases": phase_attempts,
        }

    # ------------------------------------------------------------- 阶段执行

    def _execute_phase(self, plan: PlanDocument, phase_id: str, run_dir: Path,
                       attempt: int) -> dict:
        known_output_count = len(self._stage_output_dirs)
        known_manifest_names = (set(self._artifact_manifest.logical_names())
                                if self._artifact_manifest is not None else set())
        execution_path, phase_hints = self._preflight_full_plan(plan, run_dir)
        self._active_phase_execution_started = True
        outcome = execute_phase(
            plan_path=execution_path,
            data_path=self.data_path,
            metadata_path=self.metadata_path,
            outputspace=self.outputspace,
            goal=plan.goal,
            max_retries=self.max_retries,
            run_output_dir=str(run_dir),
            phase_id=phase_id,
            phase_attempt=attempt,
            phase_hints=phase_hints,
            select_phase=True,
            artifact_manifest=self._artifact_manifest,
            initial_stage_output_dirs=self._stage_output_dirs,
            allow_input_conversion=not self._attempted_phases,
        )
        manifest_object = outcome.pop("artifact_manifest_object", None)
        if manifest_object is not None:
            self._artifact_manifest = manifest_object
        unsupported = outcome.get("unsupported_run_config")
        if isinstance(unsupported, list) and unsupported:
            self._unsupported_run_config = sorted(set(self._unsupported_run_config) | set(unsupported))
        stage_output_dirs = outcome.get("stage_output_dirs")
        if isinstance(stage_output_dirs, list):
            self._stage_output_dirs = stage_output_dirs
        # Remember which execution anchors and logical artifacts this phase owns
        # so a later upstream revision can invalidate exactly this phase's suffix
        # without touching retained work. The executor appends this phase's new
        # anchors after the carried-over prefix, so slice by the known length.
        self._phase_output_dirs[phase_id] = list(
            self._stage_output_dirs[known_output_count:]
        )
        if self._artifact_manifest is not None:
            self._phase_manifest_names[phase_id] = (
                set(self._artifact_manifest.logical_names()) - known_manifest_names
            )
        outcome["phase_id"] = phase_id
        outcome["phase_attempt"] = attempt
        outcome["execution_plan_path"] = execution_path
        return outcome

    def _preflight_full_plan(self, plan: PlanDocument, run_dir: Path) -> tuple[str, list[str]]:
        """Preflight the complete plan once; return (execution path, phase hints).

        Preflighting a per-phase fragment is what re-introduced conversion/XCMS
        for phase 2, so the full plan is always preflighted together and phase
        selection happens on the resulting stages.
        """
        version = int(plan.plan_version or 1)
        cached = self._execution_plan_cache.get(version)
        if cached is not None:
            return cached
        payload = json.loads(plan.to_json())
        payload["execution_strategy"] = ""
        payload["exploration_phase"] = ""
        execution, transformations = prepare_execution_plan(
            copy.deepcopy(payload),
            data_path=self.data_path,
            metadata_path=self.metadata_path,
            data_description=self.data_description,
            data_profile=self.data_profile,
        )
        if execution.get("tool_selection_version"):
            from plan.tool_decisions import mark_changed_decisions, decision_errors
            mark_changed_decisions(payload, execution)
            if decision_errors(execution):
                if self.planner is None:
                    raise ValueError("Preflight changed tool parameters; A decision review is required")
                reviewed = self.planner.review_tool_decisions(PlanDocument(**execution))
                execution = json.loads(reviewed.to_json())
                plan.steps = reviewed.steps
                plan.method_trace = reviewed.method_trace
        execution_path = run_dir / f"execution_plan_full_v{version}.json"
        _write_json(execution_path, execution)
        _write_json(run_dir / f"plan_transformations_v{version}.json", transformations or [])
        hints = self._phase_hints_for(plan)
        cached = (str(execution_path), hints)
        self._execution_plan_cache[version] = cached
        return cached

    def _phase_hints_for(self, plan: PlanDocument) -> list[str]:
        """Phase per plan step in order; verified executed steps are never rerun.

        A step is marked completed only when its phase already completed **and**
        the recorded input/params/tool-version fingerprint still matches, so a
        step whose upstream inputs or parameters moved is recomputed instead of
        being silently reused.
        """
        hints: list[str] = []
        for step in plan.steps:
            phase = (step.phase or "").strip()
            key = (phase, step.step_number)
            if (phase in self._executed_phases
                    and self._executed_fingerprints.get(key) == self._step_fingerprint(step)):
                hints.append(COMPLETED_PHASE)
            else:
                hints.append(phase)
        return hints

    @staticmethod
    def _phase_plan(plan: PlanDocument, phases: list[str]) -> PlanDocument:
        """Deep-copy the plan with only the requested phases' steps."""
        phase_plan = plan.model_copy(deep=True)
        steps = phase_plan.steps_for_phases(phases)
        phase_plan.steps = steps
        phase_plan.execution_strategy = ""
        phase_plan.exploration_phase = ""
        step_numbers = {step.step_number for step in steps}
        phase_plan.plot_specs = [plot for plot in phase_plan.plot_specs
                                 if plot.source_step in step_numbers]
        return phase_plan

    # --------------------------------------------------- 步骤签名 / 复用指纹

    @staticmethod
    def _step_signature(step) -> str:
        return json.dumps({
            "phase": (step.phase or "").strip(),
            "step_number": step.step_number,
            "tools": list(step.tools),
            "parameters": step.tool_parameters,
            "input": step.input_filename,
            "output": step.output_filename,
        }, ensure_ascii=False, sort_keys=True, default=str)

    def _executed_context(self) -> list[dict]:
        """Executed phases/steps passed to A so it keeps them verbatim."""
        return [{"phase": phase, "steps": steps}
                for phase, steps in self._executed_records.items()]

    # ------------------------------------------- 指纹 / 上游失效
    def _restore_artifact_aliases(self, previous: PlanDocument, revised: PlanDocument) -> None:
        """Physical paths reported by B are aliases, not changed scientific inputs."""
        if self._artifact_manifest is None:
            return
        aliases = {}
        records = self._artifact_manifest.to_dict().get("artifacts", [])
        for step in previous.steps:
            if step.phase not in self._executed_phases:
                continue
            names = step.output_filename if isinstance(step.output_filename, list) else [step.output_filename]
            for record in records:
                if record.get("logical_name") not in names:
                    continue
                logical = record["logical_name"]
                aliases[str(record.get("output_dir"))] = logical
                if record.get("output_dir"):
                    aliases[os.path.realpath(str(record["output_dir"]))] = logical
                for path in record.get("files", []):
                    aliases[str(path)] = logical
                    aliases[os.path.realpath(str(path))] = logical
        def restore(value):
            if isinstance(value, list):
                return [restore(item) for item in value]
            if isinstance(value, str):
                if value in aliases:
                    return aliases[value]
                if os.path.exists(value):
                    return aliases.get(os.path.realpath(value), value)
            return value
        from plan.tool_decisions import step_fingerprint
        before = {step.step_number: step_fingerprint(step.model_dump()) for step in revised.steps}
        for step in revised.steps:
            step.input_filename = restore(step.input_filename)
            step.output_filename = restore(step.output_filename)
            after = step_fingerprint(step.model_dump())
            for decision in revised.method_trace.tool_decisions:
                if (decision.get("step_number") == step.step_number
                        and decision.get("step_fingerprint") == before[step.step_number]
                        and after != before[step.step_number]):
                    decision.setdefault("binding_transformations", []).append({
                        "kind": "manifest_physical_to_logical_alias", "aliases": aliases,
                        "previous_fingerprint": before[step.step_number]})
                    decision["step_fingerprint"] = after
                    if decision.get("reviewed_step_fingerprint") == before[step.step_number]:
                        decision["reviewed_step_fingerprint"] = after
        for plot in revised.plot_specs:
            plot.source_artifact = restore(plot.source_artifact)

    #
    # The plan-level signature deliberately excludes descriptive text, so a
    # wording-only edit never counts as a new scientific attempt. The fingerprint
    # adds the verified physical identity of the step's inputs and the tool
    # version/source, so reuse is only allowed for genuinely unchanged work.

    @staticmethod
    def _steps_by_phase(plan: PlanDocument) -> dict[str, list]:
        grouped: dict[str, list] = {}
        for step in plan.steps:
            grouped.setdefault((step.phase or "").strip(), []).append(step)
        return grouped

    def _input_fingerprint(self, value) -> list[dict]:
        values = value if isinstance(value, list) else [value]
        fingerprints: list[dict] = []
        manifest = self._artifact_manifest
        for item in values:
            if not isinstance(item, str) or not item.strip():
                fingerprints.append({"value": item})
                continue
            identity = manifest.identity(item) if manifest is not None else None
            if identity is not None:
                fingerprints.append({"artifact": identity})
                continue
            fingerprints.append({"path": _file_stat_fingerprint(item) or {"value": item}})
        return fingerprints

    def _step_fingerprint(self, step) -> str:
        """Deterministic reuse fingerprint for one plan step.

        Combines the recompute-relevant declared fields, the verified input
        identity (manifest record or file stat), and the tool source/version.
        Never hashes large RAW files.
        """
        payload = {
            "plan": self._step_signature(step),
            "inputs": self._input_fingerprint(step.input_filename),
            "tools": [_tool_source_fingerprint(str(tool)) for tool in (step.tools or [])],
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)

    @classmethod
    def _plan_fingerprint(cls, plan: PlanDocument) -> str:
        payload = {
            "phases": plan.ordered_phases(),
            "steps": [cls._step_signature(step) for step in plan.steps],
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)

    @staticmethod
    def _replan_evidence(plan: PlanDocument) -> tuple[list[str], list[str]]:
        """Program-owned diagnostic facts and decision reasons from replan_records.

        Only the latest plan version's records count: an upstream revision must
        be justified by the diagnostics that triggered *this* replan, not by
        facts accumulated from earlier replans.
        """
        version = int(plan.plan_version or 0)
        latest = [record for record in plan.replan_records
                  if int(record.version or 0) == version]
        if not latest:
            latest = list(plan.replan_records)
        facts: list[str] = []
        reasons: list[str] = []
        for record in latest:
            facts.extend(str(item) for item in record.diagnostic_facts if str(item).strip())
            reasons.extend(str(item) for item in record.reasons if str(item).strip())
        return list(dict.fromkeys(facts)), list(dict.fromkeys(reasons))

    def _step_change_records(self, phase: str, previous_steps: list,
                             revised_steps: list) -> list[dict]:
        previous = {step.step_number: step for step in previous_steps}
        revised = {step.step_number: step for step in revised_steps}
        records: list[dict] = []
        for number in sorted(set(previous) | set(revised)):
            old = previous.get(number)
            new = revised.get(number)
            old_fingerprint = self._step_fingerprint(old) if old is not None else ""
            new_fingerprint = self._step_fingerprint(new) if new is not None else ""
            if old_fingerprint == new_fingerprint:
                continue
            records.append({
                "phase": phase,
                "step_number": number,
                "change": ("removed" if new is None
                           else "added" if old is None else "modified"),
                "previous_signature": self._step_signature(old) if old is not None else "",
                "revised_signature": self._step_signature(new) if new is not None else "",
                "previous_fingerprint": old_fingerprint,
                "revised_fingerprint": new_fingerprint,
            })
        return records

    def _plan_invalidation(self, previous: PlanDocument, revised: PlanDocument) -> dict:
        """Conservative phase-suffix invalidation for an upstream revision.

        The earliest executed phase whose fingerprints changed (or the earliest
        phase-order divergence) invalidates that phase and every phase after it.
        Phases before the change are retained and their verified work is reused.
        """
        previous_phases = previous.ordered_phases()
        revised_phases = revised.ordered_phases()
        previous_steps = self._steps_by_phase(previous)
        revised_steps = self._steps_by_phase(revised)

        earliest: int | None = None
        cause = ""
        for index, phase in enumerate(previous_phases):
            if index >= len(revised_phases) or revised_phases[index] != phase:
                earliest = index
                cause = "phase_order_changed"
                break

        changed_steps: list[dict] = []
        for index, phase in enumerate(previous_phases):
            if phase not in self._attempted_phases:
                continue
            previous_fingerprints = [self._step_fingerprint(step)
                                     for step in previous_steps.get(phase, [])]
            revised_fingerprints = [self._step_fingerprint(step)
                                    for step in revised_steps.get(phase, [])]
            if previous_fingerprints == revised_fingerprints:
                continue
            changed_steps.extend(self._step_change_records(
                phase, previous_steps.get(phase, []), revised_steps.get(phase, [])))
            if earliest is None or index < earliest:
                earliest = index
                cause = "executed_step_changed"

        if earliest is None:
            return {
                "invalidated_phases": [],
                "invalidated_attempted_phases": [],
                "changed_steps": [],
                "cause": "",
            }
        suffix = list(previous_phases[earliest:])
        return {
            "invalidated_phases": suffix,
            "invalidated_attempted_phases": [phase for phase in suffix
                                             if phase in self._attempted_phases],
            "changed_steps": changed_steps,
            "cause": cause,
        }

    def _apply_invalidation(self, invalidation: dict) -> dict:
        """Drop invalidated references/markers; never delete files or receipts."""
        phases = invalidation["invalidated_attempted_phases"]
        recorded_dirs: list[dict] = []
        manifest_names: set[str] = set()
        invalidated_attempts: list[dict] = []
        for phase in phases:
            recorded_dirs.extend(self._phase_output_dirs.get(phase, []))
            manifest_names |= set(self._phase_manifest_names.get(phase, set()))
            for attempt in self._phase_attempts.get(phase, []):
                invalidated_attempts.append({"phase_id": phase, "attempt": attempt})

        removed_manifest: list[dict] = []
        if self._artifact_manifest is not None and manifest_names:
            removed_manifest = self._artifact_manifest.invalidate(
                logical_names=manifest_names,
            )
        # Match by concrete recorded entry so stage-naming changes do not break
        # invalidation; entries not recorded for this phase are retained.
        removed_dirs = [entry for entry in self._stage_output_dirs
                        if entry in recorded_dirs]
        self._stage_output_dirs = [entry for entry in self._stage_output_dirs
                                   if entry not in recorded_dirs]

        for phase in phases:
            self._executed_phases.discard(phase)
            self._attempted_phases.discard(phase)
            self._executed_records.pop(phase, None)
            for key in self._executed_phase_keys.pop(phase, []):
                self._executed_fingerprints.pop(key, None)
            self._phase_output_dirs.pop(phase, None)
            self._phase_manifest_names.pop(phase, None)
        self._invalidated_attempts.extend(invalidated_attempts)
        # Executed set changed: the cached preflight/hints are stale.
        self._execution_plan_cache = {}
        return {
            "invalidated_stage_output_dirs": removed_dirs,
            "invalidated_manifest_records": removed_manifest,
            "invalidated_phase_attempts": invalidated_attempts,
        }

    @staticmethod
    def _plan_changes(before: PlanDocument, after: PlanDocument) -> list[str]:
        changes: list[str] = []
        if {ActAgent._step_signature(s) for s in before.steps} != {
                ActAgent._step_signature(s) for s in after.steps}:
            changes.append("step set changed")
        if before.ordered_phases() != after.ordered_phases():
            changes.append("phase set changed")
        return changes

    # ------------------------------------------------------------- 诊断

    def _build_diagnostic(self, run_dir: Path, phase_id: str, index: int,
                          attempt: int = 1) -> tuple[dict, str]:
        from plan.diagnostic import build_scientific_diagnostic, save_scientific_diagnostic

        snapshot = run_dir / "phase_attempts" / _phase_slug(phase_id) / f"attempt_{attempt}"
        run_summary = _read_json(snapshot / "run_summary.json")
        if not run_summary:
            run_summary = _read_json(run_dir / "run_summary.json")
        diagnostic = build_scientific_diagnostic(
            run_id=run_dir.name,
            phase_id=phase_id,
            metadata_csv=self.metadata_path or "",
            data_path=self.data_path or "",
            artifacts=self._collect_artifacts(run_dir),
            execution_summary=run_summary,
            artifact_manifest=(self._artifact_manifest.to_dict()
                               if self._artifact_manifest is not None
                               else _read_json(run_dir / "artifact_manifest.json")),
        )
        if run_summary.get("error"):
            diagnostic["execution_failure"] = {
                key: run_summary[key] for key in
                ("status", "phase_id", "phase_attempt", "error", "error_type",
                 "tool_execution_started") if key in run_summary
            }
        inventory = diagnostic.get("data_inventory", {})
        for key in ("ms1_ms2", "profile_centroid", "polarity"):
            fact = inventory.get(key, {})
            if fact.get("status") == "observed":
                self.data_profile[key] = fact
        acquisition = inventory.get("converted_acquisition") or []
        if acquisition:
            self.data_profile["converted_acquisition"] = acquisition
        if index == 0:
            path = run_dir / "scientific_diagnostic.json"
        else:
            # Include the attempt so an invalidated attempt's diagnostic is kept
            # instead of being overwritten by a later recomputation.
            path = run_dir / (f"scientific_diagnostic_{_phase_slug(phase_id)}"
                              f"_attempt{int(attempt or 1)}.json")
        save_scientific_diagnostic(path, diagnostic)
        return diagnostic, str(path)

    @staticmethod
    def _diagnostic_groups(diagnostic: dict) -> dict:
        inventory = diagnostic.get("data_inventory") if isinstance(diagnostic, dict) else None
        fact = inventory.get("biological_groups") if isinstance(inventory, dict) else None
        value = fact.get("value") if isinstance(fact, dict) else None
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _collect_artifacts(run_dir: Path, *, limit: int = 2000) -> list[str]:
        manifest = _read_json(run_dir / "artifact_manifest.json")
        return list(dict.fromkeys(str(path) for record in manifest.get("artifacts", [])
                                  for path in record.get("files", [])))

    # ------------------------------------------------------------- 产物保存

    @staticmethod
    def _save_revised_plan(run_dir: Path, revised: PlanDocument) -> str:
        payload = revised.to_json()
        (run_dir / "revised_plan.json").write_text(payload, encoding="utf-8")
        versioned = run_dir / f"revised_plan_v{revised.plan_version}.json"
        versioned.write_text(payload, encoding="utf-8")
        return str(run_dir / "revised_plan.json")

    def _write_aggregate_summary(self, run_dir: Path, phase_outcomes: list[dict],
                                 status: str) -> None:
        """Merge per-phase attempt summaries so C sees every valid phase.

        Attempts that were invalidated by an upstream revision are excluded from
        the current summary (their machine outputs are no longer valid) but their
        snapshot files stay on disk and are referenced under
        ``invalidated_phase_attempts``.
        """
        invalidated = {(str(item.get("phase_id") or ""), int(item.get("attempt") or 0))
                       for item in self._invalidated_attempts}
        merged: dict = {}
        phase_entries: list[dict] = []
        invalidated_entries: list[dict] = []
        for outcome in phase_outcomes:
            phase_id = str(outcome.get("phase_id") or "")
            attempt = int(outcome.get("phase_attempt") or 1)
            slug = _phase_slug(phase_id)
            attempt_dir = run_dir / "phase_attempts" / slug / f"attempt_{attempt}"
            entry = {
                "phase_id": phase_id,
                "attempt": attempt,
                "status": outcome.get("status"),
                "exit_code": outcome.get("exit_code"),
                **({"error": outcome["error"], "error_type": outcome.get("error_type", "")}
                   if outcome.get("error") else {}),
                "summary_file": str((attempt_dir / "run_summary.json").relative_to(run_dir))
                if (attempt_dir / "run_summary.json").is_file() else
                (f"run_summary_{slug}.json" if (run_dir / f"run_summary_{slug}.json").is_file() else None),
                "receipt_file": str((attempt_dir / "execution_receipt.json").relative_to(run_dir))
                if (attempt_dir / "execution_receipt.json").is_file()
                else (f"execution_receipt_{slug}.json"
                      if (run_dir / f"execution_receipt_{slug}.json").is_file() else None),
            }
            if (phase_id, attempt) in invalidated:
                entry["reason"] = "invalidated by an upstream revision; retained only as history"
                invalidated_entries.append(entry)
                continue
            snapshot = _read_json(attempt_dir / "run_summary.json")
            if not snapshot:
                snapshot = _read_json(run_dir / f"run_summary_{slug}.json")
            if snapshot:
                snapshot.pop("phase_summaries", None)
                entry["trials"] = snapshot.get("trials") or {}
                merged = _deep_merge(merged, snapshot)
            phase_entries.append(entry)
        merged["phase_summaries"] = phase_entries
        usage = merged.get("tool_usage") or []
        merged["statistics"] = {
            "total_stages": len(usage),
            "successful": sum(item.get("status") == "success" for item in usage),
            "failed": sum(item.get("status") == "failed" for item in usage),
            "skipped": sum(item.get("status") == "skipped" for item in usage),
            "tools_used": list(dict.fromkeys(item.get("tool") for item in usage if item.get("tool"))),
        }
        merged["phases"] = phase_entries
        merged["trials"] = {key: value for phase in phase_entries
                            for key, value in (phase.get("trials") or {}).items()}
        if invalidated_entries:
            merged["invalidated_phase_attempts"] = invalidated_entries
        merged.pop("phase_id", None)
        merged["execution_strategy"] = "staged_autonomous_replanning"
        merged["upstream_execution"] = status
        merged["execution_status"] = status
        _write_json(run_dir / "run_summary.json", merged)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Execute an Agent A plan with Agent B")
    parser.add_argument("plan")
    parser.add_argument("--data", required=True)
    parser.add_argument("--metadata", default="")
    parser.add_argument("--outputspace", default="")
    args = parser.parse_args(argv)
    plan = PlanDocument(**json.loads(Path(args.plan).read_text(encoding="utf-8")))
    outcome = ActAgent(
        plan,
        plan_path=args.plan,
        data_path=args.data,
        metadata_path=args.metadata,
        outputspace=args.outputspace,
    ).run()
    return int(outcome.get("exit_code", 1))


if __name__ == "__main__":
    raise SystemExit(main())
