#!/usr/bin/env python3
"""Run Agent B from a JSON execution plan using the shared CLI and Web core."""

import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from src.artifact_manifest import ArtifactManifest, compact_manifest_payload  # noqa: E402
from src.executor import RunConfig, RunResult, StageResult, execute_plan, execution_status as classify_execution  # noqa: E402
from src.massomics_adapter import adapt_massomics_plan, is_massomics_plan  # noqa: E402
from agent_b.plan_facts import _atomic_json  # noqa: E402
from src.run_directories import create_run_directory, existing_run_directory  # noqa: E402
from src.runtime_identity import RuntimeCapabilityError, pinned_runtime, producer_version  # noqa: E402


from agent_b.plan_facts import seed_completed_steps as _seed_completed_steps  # noqa: E402
from plan.confirmation import (  # noqa: E402
    CONFIRMED_PLAN, LEGACY_PLAN_FILES, PLAN_CONFIRMATION, plan_fingerprint, save_confirmed_document,
    verify_confirmation, execution_fingerprint,
)


class Tee:
    """双路日志：终端 + 文件（与主流程一致）。"""

    def __init__(self, filepath: str):
        self.file = open(filepath, "a", encoding="utf-8")
        self.stdout = sys.stdout
        self.stderr = sys.stderr

    def write(self, message: str) -> None:
        self.stdout.write(message)
        self.file.write(message)
        self.file.flush()

    def flush(self) -> None:
        self.stdout.flush()
        self.file.flush()

    def fileno(self) -> int:
        # MCP stdio_client 会把父进程 stderr 传给服务器子进程，Popen 需要 fileno
        if hasattr(self.stderr, "fileno"):
            return self.stderr.fileno()
        return 2


def _without_inline_matrices(value):
    """Keep full matrix payloads out of model action logs."""
    if isinstance(value, list):
        return [_without_inline_matrices(item) for item in value]
    if isinstance(value, dict):
        return {key: _without_inline_matrices(item) for key, item in value.items()
                if not (key in {"table", "matrix"} and isinstance(item, dict)
                        and {"columns", "rows"} <= set(item))}
    return value


def _select_run_directory(output_root, plan_path, run_output_dir="") -> Path:
    """Only a current timestamp run may be reused. Never relaunch a historical run."""
    root = Path(output_root).expanduser().resolve()
    parent = Path(plan_path).expanduser().resolve().parent
    if (parent / "analysis_plan.json").is_file() and not (parent / "plan_final.json").is_file():
        raise ValueError("网页会话计划请通过确认入口启动")
    if run_output_dir:
        directory = existing_run_directory(root, run_output_dir)
        if parent != directory:
            raise ValueError("指定计划与运行目录不一致")
        return directory
    if parent != root and parent.is_relative_to(root):
        return existing_run_directory(root, parent)
    if parent.parent.name == "outputspace" or any((parent / name).exists() for name in (
            "plan_final.json", "artifact_manifest.json", "run_summary.json")):
        raise ValueError("只能在原时间戳目录及对应的输出根目录中续跑")
    return create_run_directory(root)


def _select_resume_plan(run_dir, requested_plan) -> tuple[Path, bool]:
    root = Path(run_dir).resolve()
    requested = Path(requested_plan).expanduser().resolve()
    confirmed = root / CONFIRMED_PLAN
    if os.path.lexists(confirmed) or os.path.lexists(root / PLAN_CONFIRMATION):
        if confirmed.is_symlink() or requested != confirmed or not confirmed.is_file():
            raise ValueError("只能执行本目录原确认计划")
        return confirmed, True
    if any(os.path.lexists(root / name) for name in LEGACY_PLAN_FILES):
        raise ValueError("旧计划只读，请重新生成并确认分析路线")
    return requested, False


def _tool_entry(tool):
    from src.tool_catalog import CATALOG_ENTRIES

    for entry in CATALOG_ENTRIES:
        if tool in entry["mcp_tools"] or tool == entry["keyword"]:
            return entry
    raise ValueError(f"执行记录含未注册工具 {tool}")


def _route_options(tool, parameters, *, registry=None):
    """Never replay executor-owned fields as scientific options."""
    from src.module_handoff import MATRIX_DERIVED_PARAMETERS, executor_owned_parameters
    from src.tool_registry import get_tool_registry

    entry = _tool_entry(tool)
    if registry is None:
        registry = get_tool_registry()
    info = registry.get(entry["mcp_tools"][0], {})
    owned = executor_owned_parameters(entry, info, parameters)
    if entry["primary_input"]["parameter"] == "table":
        owned.update(MATRIX_DERIVED_PARAMETERS)
    owned.update({"comparison_groups", "contrast_id", "sample_groups"})
    owned.update(key.removeprefix("parameters.") for key in list(owned))
    options = {k: v for k, v in parameters.items() if k not in owned}
    if isinstance(options.get("parameters"), dict):
        options["parameters"] = {k: v for k, v in options["parameters"].items() if k not in owned}
    return options


def _inserted_step(fact):
    tools = fact.get("tool_candidates") or []
    if not isinstance(tools, list) or not tools:
        raise ValueError("新增步骤缺少候选工具")
    fields = dict(fact.get("route_fields") or {})
    if fields.get("supervised_scope"):
        raise ValueError("新增步骤不能自行指定监督分组范围，请修改并重新确认计划")
    stages = {_tool_entry(tool)["stage"] for tool in tools}
    stage = fields.get("stage") or fact.get("stage")
    if len(stages) != 1 or (stage and stage not in stages):
        raise ValueError("新增步骤的工具和阶段不一致")
    stage, = stages
    for name in ("input_filename", "output_filename"):
        fields.pop(name, None)
    if fields.get("tool_parameters"):
        fields["tool_parameters"] = {tool: _route_options(tool, options)
                                     for tool, options in fields["tool_parameters"].items()}
    return {"step_number": fact["step_number"], "description": fact.get("purpose", ""),
            "tools": tools, "depends_on": fact.get("depends_on", []), **fields, "stage": stage}


def _apply_final_plan_routes(document, run_dir, *, final=None):
    """Replay only explicit edits. Actual results stay separate from the approved plan."""
    if final is None:
        path = Path(run_dir) / "plan_final.json"
        if not path.is_file():
            return document, set()
        final = json.loads(path.read_text(encoding="utf-8"))
    from plan.schema import execution_mode
    from plan.type_repair import find_entry

    original = {int(step["step_number"]): step for step in document["steps"]}
    restored, completed, seen = [], set(), set()
    for fact in final["steps"]:
        number = int(fact["step_number"])
        if number in seen:
            raise ValueError(f"执行记录重复步骤 {number}")
        seen.add(number)
        step = dict(original[number]) if number in original else _inserted_step(fact)
        if (fact.get("supervised_scope") is not None and
                fact["supervised_scope"] != step.get("supervised_scope")):
            raise ValueError(f"步骤 {number} 执行记录与确认计划的分组范围不一致")
        restored.append(step)
        execution = fact.get("execution") or {}
        receipts = fact.get("tool_receipts") or {}
        history = fact.get("execution_history") or []
        changes = fact.get("route_changes") or []
        if execution.get("status") == "success" or any(r.get("status") == "success" for r in receipts.values()):
            completed.add(number)
        attempts = [*history, *receipts.values(), *(fact.get("invocations") or {}).values()]
        attempted = list(dict.fromkeys(row["tool_name"] for row in attempts
            if row.get("status") == "failed" and row.get("tool_invoked") and row.get("tool_name")))
        if attempted:
            step["attempted_tool_names"] = attempted
        if execution.get("status") in {"failed", "skipped", "partial_failed", "scientific_infeasible"}:
            step["resume_error"] = (execution.get("error") or execution.get("skip_reason")
                or next((row["error"] for row in reversed(history) if row.get("error")), "")
                or next((row["reason"] for row in reversed(changes) if row.get("reason")), ""))
        module = step.get("module") or (find_entry(None, step["tools"][0]) or {}).get("module")
        mode = execution_mode(step.get("mode", "sequential"), module, step["tools"],
                              document.get("tool_selection_version", 0))
        if mode == "comparison" or mode == "sequential" and len(step["tools"]) > 1:
            continue
        switch = next((c for c in reversed(changes) if c.get("action") == "switch_tool"), None)
        selected = (switch or {}).get("tool_name") or fact.get("selected_tool")
        if selected:
            _tool_entry(selected)
        if selected:
            if document.get("tool_selection_version", 0) >= 2:
                alternatives = {find_entry(None, t)["mcp_tools"][0] for t in step["tools"]}
                fixed = step.get("selected_output_tool")
                if fixed and selected != find_entry(None, fixed)["mcp_tools"][0]:
                    raise ValueError(f"步骤 {number} 不能替换指定的输出工具")
                if switch:
                    from agent_b.route_editor import replay_switches

                    step["switched_from"] = replay_switches(
                        step, changes, attempted, document["tool_selection_version"])
                elif selected not in alternatives:
                    raise ValueError(f"步骤 {number} 未授权的工具选择")
            if switch or not receipts and not fact.get("invocations"):
                step.update(selected_tool=selected, tools=[selected], mode="sequential")

        parameters = (switch or {}).get("parameters") or fact.get("parameters")
        if parameters:
            if not selected and len(step["tools"]) != 1:
                raise ValueError(f"步骤 {number} 的参数缺少对应工具")
            tool = selected or step["tools"][0]
            from agent_b.decision_agent import merge_parameters

            from plan.type_repair import canonical_parameters
            configured = canonical_parameters(step)
            entry = find_entry(step.get("stage") or None, tool)
            if entry is None:
                raise ValueError(f"续跑步骤 {number} 的工具名称无法核实: {tool}")
            key = entry["keyword"]
            configured[key] = merge_parameters(configured.get(key, {}), _route_options(key, parameters))
            step["tool_parameters"] = configured
    if not original.keys() <= seen:
        raise ValueError("执行记录缺少原计划步骤，无法续跑")
    return {**document, "steps": restored}, completed


from agent_b.data_probe import discover_local_spectral_libraries as _discover_local_spectral_libraries


def _step_failure_matches_current_code(row: dict[str, Any], tool_name: str) -> bool:
    """Return False only when a recorded failure clearly came from an older code version."""
    recorded = str(row.get("code_version") or "").strip()
    if not recorded:
        return True
    try:
        from src.runtime_identity import producer_version
        current = str(producer_version(tool_name) or "").strip()
    except Exception:
        return True
    return (not current) or (recorded == current)


def _copy_seeded_step_facts(target_root: Path, seed_root: Path, seed_final: dict[str, Any],
                            all_stages, pending_stages) -> None:
    """Copy verified reused step receipts into the new run's plan_final.json read-only from seed_root."""
    from copy import deepcopy
    from agent_b.plan_facts import refresh_invocations

    target_path = target_root / "plan_final.json"
    target_final = json.loads(target_path.read_text(encoding="utf-8"))
    target_final["seed_from_run_dir"] = str(seed_root)
    seed_facts = {
        int(step["step_number"]): step
        for step in seed_final.get("steps") or []
        if isinstance(step, dict) and step.get("step_number") is not None
    }
    target_steps = {
        int(step["step_number"]): step
        for step in target_final.get("steps") or []
        if isinstance(step, dict) and step.get("step_number") is not None
    }
    pending_keys = {(s.extra.get("massomics_step_number"), s.tool) for s in pending_stages}
    reused_by_step: dict[int, list[str]] = {}
    for stage in all_stages:
        num = stage.extra.get("massomics_step_number")
        if num is None or (num, stage.tool) in pending_keys:
            continue
        reused_by_step.setdefault(int(num), []).append(stage.tool)

    seed_tag = str(seed_root)
    for num, tools in reused_by_step.items():
        s_fact = seed_facts.get(num)
        t_step = target_steps.get(num)
        if not s_fact or not t_step:
            continue
        t_step["reused_from_run_dir"] = seed_tag
        if s_fact.get("invocations") and s_fact.get("expected_invocations", True):
            copied_inv = {}
            for k, v in s_fact["invocations"].items():
                if v.get("tool_name") in tools and v.get("status") == "success":
                    row = deepcopy(v)
                    row["reused_from_run_dir"] = seed_tag
                    copied_inv[k] = row
            if copied_inv:
                t_step["invocations"] = copied_inv
                t_step["expected_invocations"] = list(copied_inv)
                refresh_invocations(t_step)
                continue
        s_receipts = s_fact.get("tool_receipts") or {}
        t_receipts = t_step.setdefault("tool_receipts", {})
        last_exec = None
        for tool in tools:
            rec = s_receipts.get(tool)
            if not isinstance(rec, dict) or rec.get("status") != "success":
                exec_rec = s_fact.get("execution") or {}
                if exec_rec.get("tool_name") == tool and exec_rec.get("status") == "success":
                    rec = exec_rec
            if isinstance(rec, dict) and rec.get("status") == "success":
                copied = deepcopy(rec)
                copied["reused_from_run_dir"] = seed_tag
                t_receipts[tool] = copied
                last_exec = copied
        if last_exec is not None:
            t_step["execution"] = deepcopy(last_exec)
            t_step["active_tools"] = list(t_receipts)
    _atomic_json(target_path, target_final)


def _prime_completed_artifacts(stages, completed: set[int], final_plan: dict[str, Any], manifest, *, run_dir=None, seed_mode: bool = False):
    """Seed the run manifest from verified receipts and omit completed tool calls."""
    facts = {int(step.get("step_number", 0)): step
             for step in final_plan.get("steps", []) if isinstance(step, dict)}
    from agent_b.invocations import prime_models, reusable_invocation, stage_signature

    keep, dirty, invalid_sources = [], set(), set()
    invalidated = False
    for stage in stages:
        number = stage.extra.get("massomics_step_number")
        fact = facts.get(number, {})
        affected = (dirty.intersection(stage.extra.get("depends_on", []))
                    or invalid_sources.intersection(stage.extra.get("dependency_sources", [])))
        invocations = fact.get("invocations") if fact.get("expected_invocations", True) else None
        if invocations and run_dir and stage.extra.get("submodule") == "supervised":
            reused, changed = prime_models(stage, fact, manifest, run_dir,
                                           affected=affected or (seed_mode and number not in completed))
            invalidated |= changed
            if reused:
                continue
        execution = fact.get("tool_receipts", {}).get(stage.tool, fact.get("execution") or {})
        effective = execution.get("effective_parameters") or {}
        output_dir = execution.get("output_dir") or effective.get("output_dir")
        paths = [str(path) for path in execution.get("output_paths", [])
                 if output_dir and Path(path).resolve() != Path(output_dir).resolve()]
        if invocations and not run_dir and not affected:
            stage.extra["resume_invocations"] = invocations
        reusable = (not affected and not invocations and number in completed
                    and execution.get("tool_name") == stage.tool
                    and reusable_invocation(execution, stage_signature(stage, effective, manifest), run_dir=run_dir))
        if not reusable:
            if not invocations and execution.get("status") == "success" and execution.get("tool_name") == stage.tool:
                pending = {"status": "pending", "tool_name": stage.tool}
                if stage.tool in fact.get("tool_receipts", {}):
                    fact["tool_receipts"][stage.tool] = pending
                if fact["execution"].get("tool_name") == stage.tool:
                    fact["execution"] = pending
                invalidated = True
            failures = [] if seed_mode else [
                row for row in (invocations or {stage.tool: execution}).values()
                if row.get("status") == "failed" and row.get("tool_name") == stage.tool
                and _step_failure_matches_current_code(row, stage.tool)
            ]
            if failures:
                stage.extra["resume_failure"] = {
                    "failure_kind": "engineering" if any(row.get("failure_kind") == "engineering"
                                                          for row in failures) else failures[-1].get("failure_kind", ""),
                    "issues": [row["error"] for row in failures if row.get("error")],
                    "previous_attempts": [
                        {"tool_name": stage.tool, "contrast_id": row.get("contrast_id"),
                         "effective_parameters": _route_options(stage.tool, row.get("effective_parameters") or {})}
                        for row in failures]}
            dirty.add(number)
            invalid_sources.update("artifact://" + alias for alias in stage.extra.get("publish_artifacts", []))
            keep.append(stage)
            continue
        views = execution.get("feature_views") or []
        root = Path(output_dir).resolve()
        published_files = {Path(path).resolve() for path in paths}
        for view in views:
            view_path = Path(view.get("path") or "")
            if not view_path.is_absolute():
                view_path = root / view_path
            if not view_path.resolve().is_relative_to(root) or view_path.resolve() not in published_files:
                raise ValueError(f"已完成步骤 {number} 的视图不属于已发布产物: {view_path}")
        manifest.publish(list(stage.extra.get("publish_artifacts") or []),
            producer_stage=stage.stage, tool_name=str(execution.get("tool_name") or stage.tool),
            output_dir=output_dir,
            structured={"files_created": paths, "success": True, "feature_views": views,
                        "primary_artifact": execution.get("primary_artifact")},
            contrast_id=execution.get("contrast_id", ""),
            preprocessing_leakage=execution.get("preprocessing_leakage", ""),
            module=str(stage.extra.get("module") or ""),
            submodule=str(stage.extra.get("submodule") or ""),
            parameters=execution.get("effective_parameters") or {})
    if run_dir and invalidated and not seed_mode:
        _atomic_json(Path(run_dir) / "plan_final.json", final_plan)
        _save_manifest(Path(run_dir), manifest.to_dict())
    return keep


def _archive_previous_summary(root):
    """A resumed attempt may stop before it can publish a fresh summary."""
    summary = root / "run_summary.json"
    if not summary.exists():
        return
    archive = root / "_invalidated"
    if archive.is_symlink() or summary.is_symlink() or not summary.is_file():
        raise ValueError("无法在本次运行目录内归档上次摘要")
    archive.mkdir(exist_ok=True)
    destination = Path(tempfile.mkdtemp(dir=archive, prefix="summary_"))
    summary.rename(destination / summary.name)


def _save_json(path, value) -> str:
    _atomic_json(Path(path), value)
    return str(path)


def _decision_probe_path(path: str, parameter: str, view: str, artifact_manifest=None, *,
                         available_views: list[dict[str, str]] | None = None) -> str:
    """Resolve only the published table path needed for bounded B inspection."""
    from src.artifact_manifest import ARTIFACT_URI_PREFIX

    if not path.startswith(ARTIFACT_URI_PREFIX) or artifact_manifest is None:
        return path
    logical_name = path[len(ARTIFACT_URI_PREFIX):]
    record = getattr(artifact_manifest, "_records", {}).get(logical_name)
    if record is None:
        return ""
    if parameter in {"table", "matrix_csv"} or parameter.endswith("_dir") or not parameter:
        kinds = {"linear": "preprocessing_linear", "scaled": "preprocessing_model",
                 "model": "preprocessing_model"}
        wanted = "statistics_input" if view == "pre_imputation" else kinds.get(view)
        priorities = list(dict.fromkeys((wanted or kinds["linear"], kinds["linear"], kinds["model"])))
        published = {(str(item.get("kind") or ""), str(item["path"]))
                     for item in record.feature_views if item.get("path")}
        if view == "pre_imputation":
            published = {(kind, name) for kind, name in published if kind == wanted}
            if not published:
                return ""
        elif any(kind in kinds.values() for kind, _ in published):
            published = {(kind, name) for kind, name in published if kind in kinds.values()}
        ordered = sorted(published, key=lambda item: (
            priorities.index(item[0]) if item[0] in priorities else len(priorities), item[1], item[0]))
        if available_views is not None:
            scales = {(v.get("kind"), str(v.get("path"))): v.get("intensity_scale")
                      for v in record.feature_views if v.get("intensity_scale")}
            available_views.extend({"kind": kind, "path": filename,
                                    **({"intensity_scale": scales[kind, filename]}
                                       if (kind, filename) in scales else {})}
                                   for kind, filename in ordered)
        if ordered:
            chosen = wanted or ordered[0][0]
            matches = [filename for kind, filename in ordered if kind == chosen]
            return matches[0] if len(matches) == 1 else ""
    try:
        return artifact_manifest.resolve(path, parameter or "input_dir")
    except (OSError, ValueError, TypeError):
        return ""


def _build_step_decision_callback(run_dir: str, *, enabled: bool,
                                  goal: str = "", constraints: list[str] | None = None,
                                  artifact_manifest=None, adapt_route=None):
    if not enabled:
        return None
    import config as cfg
    from openai import OpenAI
    from agent_b.data_probe import probe_table, summarize_input, qc_decision_issue
    from agent_b.decision_agent import (SingleStepDecisionAgent, merge_parameters, normalize_decision_parameters,
                                        apply_reference_options, reference_options)
    from agent_b.route_editor import apply_action
    from plan.agents.base import request_role_completion
    from src.llm_security import model_request_errors
    from src.llm_session import gateway_session_headers
    from src.tool_registry import get_tool_registry
    from src.module_handoff import _table_evidence, check_input_sources, executor_owned_parameters, input_candidates

    settings = cfg.planning_role_config("single_step_decision")
    with model_request_errors():
        client = OpenAI(api_key=cfg.MOA_PLANNING_API_KEY, base_url=cfg.MOA_PLANNING_BASE_URL,
                        default_headers=gateway_session_headers(cfg.MOA_PLANNING_BASE_URL),
                        timeout=600, max_retries=2)

    def completion(messages, **_options):
        return request_role_completion(
            client, model=settings["model"], messages=messages,
            max_tokens=settings["max_tokens"], temperature=settings["temperature"],
            response_format={"type": "json_object"},
            extra_body=settings["request_options"] or None)

    agent = SingleStepDecisionAgent(completion)
    registry = get_tool_registry()

    def decide(context):
        if "group_review" in context:
            from agent_b.group_review import review
            return review(agent, context["group_review"])
        tool = str(context.get("tool_name") or "")
        info = registry.get(tool) or {}
        attempted = set(map(str, context.get("attempted_tool_names") or []))
        candidate_names = [str(name) for name in context.get("tool_candidates") or []
                           if str(name) != tool and str(name) not in attempted]
        raw_parameters = dict(context.get("parameters") or {})
        alternate_parameters = dict(context.get("alternative_tool_parameters") or {})
        for field in ("table", "data", "candidates", "feature_ids", "sample_ids"):
            raw_parameters.pop(field, None)
        from src.tool_catalog import CATALOG_ENTRIES, dispatch_selection_error, producer_parameter_contracts
        selected_entry = next((entry for entry in CATALOG_ENTRIES
                               if tool in entry.get("mcp_tools", [])), None)
        if selected_entry and selected_entry.get("dispatch"):
            declared = alternate_parameters.get(tool) or {}
            for selector in selected_entry["dispatch"]["selector_parameters"]:
                if selector not in raw_parameters and selector in declared:
                    raw_parameters[selector] = declared[selector]
        managed_parameters = (executor_owned_parameters(selected_entry, info, raw_parameters)
                              if selected_entry else {"output_dir", "metadata_csv"})
        if selected_entry and selected_entry.get("primary_input", {}).get("parameter") == "table":
            from src.module_handoff import MATRIX_DERIVED_PARAMETERS

            managed_parameters.update(MATRIX_DERIVED_PARAMETERS)
        managed_parameters.update((context.get("output_options_by_tool") or {}).get(tool, {}))
        dependencies = {}
        for source in context.get("dependency_sources") or []:
            record = artifact_manifest.identity(source) if artifact_manifest is not None else None
            dependencies[source] = ({"tool_name": record.get("tool_name"), "artifact_types": record.get("artifact_types", []),
                                     "table_evidence": _table_evidence(record["files"]),
                                     "files": [Path(item["path"]).name for item in record["files"][:20]]}
                                    if record else {})
            if record and (context.get("module_input_binding") or {}).get("parameter") == "candidates":
                from src.tool_catalog import candidate_source
                if label := candidate_source(record):
                    dependencies[source]["candidate_source"] = label
            if artifact_manifest is not None and hasattr(artifact_manifest, "model_choices"):
                choices = artifact_manifest.model_choices(source)
                if choices:
                    dependencies[source]["supervised_models"] = choices
        dispatch = (selected_entry or {}).get("dispatch") or {}
        def resolve_probe(path):
            views = []
            primary = (selected_entry or {}).get("primary_input", {})
            view = ("pre_imputation" if primary.get("artifact_type") == "preprocessed_feature_table_directory"
                    else str(raw_parameters.get("view") or ""))
            parameter = str(context.get("data_probe_parameter") or "")
            if tool.startswith("pre_statistics_") and parameter == "input_dir":
                parameter = "feature_table"
            resolved = _decision_probe_path(
                path, parameter,
                view, artifact_manifest, available_views=views)
            return resolved, views

        probe_path, views = resolve_probe(str(context.get("data_probe_path") or ""))
        if len(views) > 1 and not raw_parameters.get("view"):
            previews = [summarize_input(v["path"]) for v in views[:4]]
            facts = {"status": "ambiguous_input", "previews": previews}
            polarities = sorted({p for item in previews for p in (item.get("observed_polarities") or [])})
            if polarities:
                facts["observed_polarities"] = polarities
        else:
            facts = summarize_input(probe_path) if probe_path else {"status": "missing_input"}
        measured = {}
        if (tool or "").startswith("pre_statistics_") and probe_path:
            from agent_b.data_probe import preprocessing_evidence
            measured = preprocessing_evidence(probe_path, raw_parameters.get("metadata_csv"),
                                              declaration=context.get("single_batch_declaration"))
            facts.update(measured)
        if views:
            facts["available_feature_views"] = views
        try:
            from plan.knowledge_service import load_skill_for_tool
            manuals = load_skill_for_tool(run_dir, tool)
        except Exception as exc:  # An optional manual cannot block a tool call.
            print(f"⚠️  {tool} 手册读取失败，{type(exc).__name__} {exc}")
            manuals = []
        if not manuals:
            print(f"⚠️  {tool} 没有可用的官方手册，使用数据摘要和工具接口判断参数。")

        active_contracts = (producer_parameter_contracts(selected_entry)
                            if selected_entry and "parameters" in info.get("params", {}) else [])
        state = {"ambiguous_inputs": input_candidates(selected_entry, raw_parameters, context, artifact_manifest),
            "goal": str(context.get("goal") or goal or "Execute the current analysis step"),
            "executor_owned_parameters": sorted(managed_parameters),
            "user_instructions": context.get("user_instructions", []),
            "constraints": list(context.get("constraints") or constraints or []),
            "step": {"stage": context.get("stage"), "tool_name": tool,
                     "description": context.get("description", ""),
                     "expected_output": context.get("expected_output", ""),
                     "attempt": context.get("attempt")},
            "selected_tool": tool,
            "alternative_tools": candidate_names,
            "alternative_tool_parameters": alternate_parameters,
            "attempted_tool_names": sorted(attempted),
            "route_context": {"selected_tool": tool, "alternative_tools": candidate_names,
                              "attempted_tool_names": sorted(attempted)},
            "current_parameters": raw_parameters,
            "data_probe_path": context.get("data_probe_path", ""),
            "dependency_sources": dependencies,
            "data_facts": facts, "manual_query_results": [], "knowledge_query_results": [],
            "tool_contract": {"name": tool,
                "description": info.get("description", ""), "parameters": info.get("params", {}),
                "primary_input": (selected_entry or {}).get("primary_input", {}),
                "limitations": (selected_entry or {}).get("limitations", []),
                "producer_parameter_contracts": [
                    {**route, "parameters": dict(route["parameters"])} for route in active_contracts],
                "dispatch": {"selector_parameters": dispatch["selector_parameters"], "routes": [
                    {key: route[key] for key in ("when", "primary_input", "additional_inputs",
                                                 "required_parameters", "parameters_required")}
                    for route in dispatch["routes"]]} if dispatch.get("selector_parameters") else {},
                "defaults": info.get("defaults", {})}, "tool_manual": manuals,
                    "last_result": context.get("last_result") or (
                        {"issues": [context.get("resume_error")]}
                        if context.get("resume_error") else None),
            "repeated_error_hint": context.get("repeated_error_hint", "")}
        if tool == "pre_statistics_qc_pipeline" and not state["last_result"]:
            state["last_result"] = qc_decision_issue(measured, raw_parameters)
        if exports := context.get("output_options_by_tool"):
            state["step"]["required_exports"] = {
                "instruction": "只能选择下列满足下游产物要求的工具，导出选项由执行器设置。",
                "options_by_tool": exports,
            }
        if context.get("requires_tool_choice"):
            state["step"]["tool_choice"] = (
                "必须明确填写 tool_name。从候选中选择当前工具用 execute，选择其他工具用 switch_tool。")
        state["step"]["pending_steps"] = context.get("pending_steps") or []
        state["step"].update(mode=context.get("massomics_mode"), scheduled_tools=context.get("scheduled_tools", []))
        state["step"]["allow_replacement"] = context.get("allow_replacement", False)
        from src.artifact_manifest import missing_step_artifacts

        missing = missing_step_artifacts(context, artifact_manifest)
        state["step"]["can_request_replan"] = True
        if missing:
            state["step"]["missing_input"] = missing
        if context.get("downstream_steps"):
            state["route_context"]["downstream_steps"] = list(context["downstream_steps"])
        if context.get("replacement_evidence"):
            state["route_context"]["replacement_evidence"] = context["replacement_evidence"]
        if context.get("recovery_options"):
            state["route_context"]["recovery_options"] = [
                {"tool": name, "description": registry[name].get("description", ""),
                 "input": _tool_entry(name)["primary_input"], "output": _tool_entry(name)["primary_output"]}
                for name in context["recovery_options"] if name in candidate_names]
        if "library_paths" in (info.get("params") or {}):
            local_libs = _discover_local_spectral_libraries()
            if local_libs:
                state["route_context"]["local_spectral_libraries"] = local_libs
        probes = {}
        confirmed_selectors = {}
        contract = state["tool_contract"]
        contract["required"] = list(info.get("required", []))
        # The model sees each public option once, at the same level used for execution.
        for producer in contract["producer_parameter_contracts"]:
            for key in list(producer["parameters"]):
                if key in info.get("params", {}):
                    field = producer["parameters"].pop(key)
                    if field.get("default") is not None:
                        producer.setdefault("outer_defaults", {})[key] = field["default"]
        state["step"]["supervised_scope"] = context.get("supervised_scope")
        reusable = context.get("reusable_comparisons") or []
        if reusable:
            state["step"]["reusable_comparisons"] = [
                {**row, "effective_parameters": _route_options(tool, row["effective_parameters"], registry=registry)}
                for row in reusable]
            state["step"]["pending_comparisons"] = context["pending_comparisons"]
        rechecked = False
        for _ in range(20):
            state["executor_owned_parameters"] = sorted(managed_parameters.difference(state["ambiguous_inputs"]))
            options = state["current_parameters"]
            contract["missing_required_parameters"] = [
                key for key in contract["required"]
                if key not in managed_parameters and options.get(key) is None]
            for producer in contract["producer_parameter_contracts"]:
                producer["applicable"] = all(options.get(k) == v for k, v in producer["when"].items())
                producer["missing_required_parameters"] = [
                    f"parameters.{key}" for key, field in producer["parameters"].items()
                    if field["required"] and key not in info.get("params", {})
                    and key not in managed_parameters and (options.get("parameters") or {}).get(key) is None]
            contract["reference_defaults"] = reference_options(
                info, active_contracts,
                options, managed_parameters)
            action = agent.decide(state)
            with Path(run_dir, "b_model_actions.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"step_number": context.get("step_number"),
                    "action": _without_inline_matrices(action.model_dump(mode="json")),
                    "last_result": state.get("last_result"),
                    "tool_name": tool, "tool_manuals": [row["name"] for row in manuals],
                    "data_facts_status": state["data_facts"].get("status")},
                    ensure_ascii=False, default=str) + "\n")
            if action.action in {"switch_tool", "skip_scientific", "insert_step", "reorder_steps", "request_replan"} and not action.reason.strip():
                state["last_result"] = {"issues": [f"{action.action} requires a nonempty reason，请说明依据"]}
                continue
            if action.action == "request_replan":
                if not rechecked and context.get("scheduled_tools") and not missing and not context.get("last_result"):
                    rechecked = True
                    state["last_result"] = {"issues": [f"核对 step.scheduled_tools。仅说明 {tool} 自身无法完成的职责及依据，其他分支独立执行。"]}
                    continue
                return {"action": action.action, "reason": action.reason}
            if action.action == "inspect_data":
                requested_path = next((action.parameters.get(key) for key in
                    ("path", "input_dir", "metadata_csv") if action.parameters.get(key)), None)
                requested_path = str(requested_path or state.get("data_probe_path") or "")
                if requested_path and not requested_path.startswith(("artifact://", "input://")) and "%" in requested_path:
                    from urllib.parse import unquote
                    if not Path(requested_path).expanduser().exists():
                        decoded_path = unquote(requested_path)
                        if Path(decoded_path).expanduser().exists():
                            requested_path = decoded_path
                allowed = {context.get("data_probe_path"), *dependencies, raw_parameters.get("metadata_csv")}
                files = {**(context.get("external_files") or {}), **(context.get("optional_files") or {})}
                def _is_inside_allowed_dir(candidate: str) -> bool:
                    if not candidate or candidate.startswith(("artifact://", "input://")):
                        return False
                    try:
                        resolved_candidate = Path(candidate).expanduser().resolve()
                    except OSError:
                        return False
                    root_dirs: list[Path] = []
                    for root_item in (*allowed, *files.values()):
                        text = str(root_item or "").strip()
                        if not text:
                            continue
                        if text.startswith("artifact://"):
                            if artifact_manifest is not None:
                                rec = artifact_manifest.identity(text)
                                if rec and rec.get("output_dir"):
                                    root_dirs.append(Path(rec["output_dir"]))
                            try:
                                resolved_probe, _ = resolve_probe(text)
                            except Exception:
                                resolved_probe = ""
                            if resolved_probe:
                                rp = Path(resolved_probe).expanduser().resolve()
                                root_dirs.append(rp if rp.is_dir() else rp.parent)
                            continue
                        if text.startswith("input://"):
                            continue
                        root_dirs.append(Path(text))
                    for root_item in root_dirs:
                        try:
                            root_dir = root_item.expanduser().resolve()
                            if root_dir.is_dir() and resolved_candidate.is_relative_to(root_dir):
                                return True
                        except (OSError, ValueError):
                            continue
                    return False

                if tool and requested_path not in allowed and requested_path not in files and not _is_inside_allowed_dir(requested_path):
                    state["last_result"] = {"issues": ["只能查看本步骤已提供的输入编号或登记来源"]}
                    continue
                probe_path, views = resolve_probe(files.get(requested_path, requested_path))
                probe_path = str(Path(probe_path).expanduser().resolve()) if probe_path.strip() else ""
                probe_key = probe_path or requested_path
                if probe_key in probes:
                    facts = probes[probe_key]
                    hint = (f"禁止重复探测 {probe_key!r}（上次状态：{facts['status']}）。"
                            "请依据现有事实和工具契约选择 execute、switch_tool，或说明科学上不可行并选择 skip_scientific；"
                            "仅在需要新证据时探测不同文件。")
                    state["last_result"] = {"issues": [hint]}
                    state["repeated_error_hint"] = hint
                else:
                    try:
                        facts = probe_table(probe_path)
                    except (OSError, ValueError) as exc:
                        facts = {"status": "read_error", "path": probe_path, "reason": str(exc)}
                    probes[probe_key] = facts
                state["data_facts"] = {**measured, **facts, **({"available_feature_views": views} if views else {})}
                continue
            if action.action == "read_tool_manual":
                try:
                    from plan.knowledge_service import query_tool_manual
                    query_result = query_tool_manual(
                        run_dir,
                        tool,
                        action.manual_query,
                        scope=action.manual_scope,
                    )
                except Exception as exc:
                    query_result = {
                        "status": "error", "tool_name": tool,
                        "message": f"手册查询暂时失败（{type(exc).__name__}）。请修改查询或继续依据工具接口和数据判断。",
                        "matches": [],
                    }
                if query_result.get("status") == "ok":
                    state["manual_query_results"] = [
                        *state.get("manual_query_results", []), query_result
                    ][-4:]
                    state["last_result"] = {
                        "manual_query": query_result,
                        "issues": [query_result.get("message") or "已返回手册查询结果。"],
                    }
                else:
                    state["last_result"] = {
                        "manual_query": query_result,
                        "issues": [query_result.get("message") or "手册查询没有返回结果。"],
                    }
                continue
            if action.action in {"read_knowledge", "search_papers"}:
                try:
                    if action.action == "search_papers":
                        from src.paper_search import search_papers
                        query_result = search_papers(run_dir, action.knowledge_query,
                                                     [state[k] for k in ("goal", "user_instructions", "constraints")])
                    else:
                        from plan.knowledge_service import query_run_knowledge
                        query_result = query_run_knowledge(run_dir, action.knowledge_query)
                except Exception as exc:
                    query_result = {
                        "status": "error", "query": action.knowledge_query,
                        "message": f"论文或流程技能查询失败（{type(exc).__name__}）。可改写查询或继续依据工具契约和数据判断。",
                        "matches": [],
                    }
                if query_result.get("status") == "ok":
                    state["knowledge_query_results"] = [
                        *state.get("knowledge_query_results", []), query_result
                    ][-4:]
                state["last_result"] = {
                    "knowledge_query": query_result,
                    "issues": [query_result.get("message") or "论文或流程技能查询完成。"],
                }
                continue
            if action.action in {"execute", "retry", "switch_tool"}:
                if context.get("requires_tool_choice") and not action.tool_name:
                    state["last_result"] = {"issues": [state["step"]["tool_choice"]]}
                    continue
                requested_tool = action.tool_name or tool
                if action.action in {"execute", "retry"} and requested_tool != tool:
                    state["last_result"] = {"issues": ["更换工具必须使用 switch_tool 动作"]}
                    continue
                if action.action == "switch_tool":
                    if requested_tool not in candidate_names or context.get("route_change_limit_reached"):
                        state["last_result"] = {"issues": [
                            f"当前要求、已尝试工具或切换次数不允许改用 {requested_tool}，可用候选 {candidate_names}"]}
                        continue
                    if not action.parameters:
                        return {"action": action.action, "tool_name": requested_tool,
                                "parameters": {}, "reason": action.reason}
                if requested_tool == "pre_statistics_qc_pipeline":
                    issue = qc_decision_issue(measured, {**raw_parameters, **action.parameters})
                    if issue:
                        state["last_result"] = issue
                        continue
                requested_info = registry.get(requested_tool) or {}
                entry = next((item for item in CATALOG_ENTRIES
                              if requested_tool in item.get("mcp_tools", [])), None)
                supplied = dict(action.parameters or {})
                if action.action == "switch_tool":
                    supplied = merge_parameters(alternate_parameters.get(requested_tool) or {}, supplied)
                selectors = (entry or {}).get("dispatch", {}).get("selector_parameters", [])
                base = raw_parameters if requested_tool == tool else {}
                if selectors:
                    supplied = {**confirmed_selectors.get(requested_tool, {}), **supplied}
                if entry and (route_error := dispatch_selection_error(entry, {**base, **supplied})):
                    state["last_result"] = {"issues": [route_error, f"重试时请保留顶层分派选择器 {selectors}"]}
                    continue
                if selectors:
                    choice = {key: supplied.get(key, base.get(key)) for key in selectors}
                    confirmed_selectors[requested_tool] = choice
                    supplied = {**choice, **supplied}
                    if requested_tool == tool:
                        state["current_parameters"] = {**raw_parameters, **choice}
                owned = (executor_owned_parameters(entry, requested_info, {})
                         if entry else {"output_dir", "metadata_csv"})
                if requested_tool == tool:
                    owned.update(managed_parameters)
                try:
                    contracts = active_contracts
                    if requested_tool != tool:
                        contracts = (producer_parameter_contracts(entry) if entry
                                     and "parameters" in requested_info.get("params", {}) else [])
                    supplied = normalize_decision_parameters(
                        supplied, requested_info, contracts, base, executor_owned_parameters=owned)
                    if action.action in {"execute", "retry"}:
                        references = reference_options(
                            requested_info, contracts, merge_parameters(base, supplied), owned)
                        supplied = apply_reference_options(
                            supplied, base, references, action.use_reference_defaults)
                except ValueError as exc:
                    issues = [str(exc)]
                    if selectors:
                        issues.append(f"重试时请保留顶层分派选择器 {confirmed_selectors[requested_tool]}")
                    state["last_result"] = {"issues": issues}
                    continue
                if requested_tool == tool:
                    choices = input_candidates(entry, {**base, **supplied}, context, artifact_manifest)
                    state["ambiguous_inputs"] = choices
                    try:
                        check_input_sources(choices, action.input_sources)
                    except ValueError as exc:
                        state["last_result"] = {"issues": [str(exc)]}
                        continue
                action.parameters = supplied
                from src.executor import _decision_parameter_error

                validation_error = _decision_parameter_error(
                    requested_tool, supplied, base, registry,
                    has_binding=bool(context.get("module_input_binding"))
                        or (entry or {}).get("primary_input", {}).get("parameter") == "table")
                if validation_error:
                    state["last_result"] = {"issues": [validation_error]}
                    continue
                if action.action == "switch_tool":
                    return {"action": action.action, "tool_name": requested_tool,
                            "parameters": action.parameters, "reason": action.reason}
                rerun = action.rerun_contrast_ids
                if reusable and (rerun is None or not action.reason.strip()):
                    state["last_result"] = {"issues": ["请列出要重跑的已完成比较组 ID（全部复用填 []），并说明理由"]}
                    continue
                if rerun and set(rerun) - {row["contrast_id"] for row in reusable}:
                    state["last_result"] = {"issues": ["只能选择当前工具可复用的比较组 ID"]}
                    continue
                return {"action": action.action, "tool_name": tool,
                        "input_sources": action.input_sources, "parameters": action.parameters, "reason": action.reason,
                        "rerun_contrast_ids": rerun}
            if action.action == "skip_scientific":
                return {"action": action.action, "reason": action.reason}
            if action.action in {"insert_step", "reorder_steps"}:
                edit = {**action.parameters, "action": action.action,
                        "step_number": context.get("step_number"), "reason": action.reason}
                if adapt_route is None or context.get("route_change_limit_reached"):
                    state["last_result"] = {"issues": ["当前无法编辑路线，请执行、切换工具或科学跳过。"]}
                    continue
                route_change = {"action": action.action, "reason": action.reason}
                try:
                    pending = set(context.get("pending_steps") or [])
                    if not pending:
                        raise ValueError("没有可编辑的待执行步骤")
                    current = json.loads(Path(run_dir, "plan_final.json").read_text(encoding="utf-8"))
                    old_order = [row["step_number"] for row in current["steps"]]
                    if action.action == "reorder_steps":
                        order = list(map(int, edit.get("order") or edit.get("ordered_step_numbers") or []))
                        edit["order"] = order
                        if len(order) == len(pending) and set(order) == pending:
                            pending_order = iter(order)
                            edit["order"] = [next(pending_order) if n in pending else n for n in old_order]

                    def validate(candidate):
                        rows = candidate["steps"]
                        prior = [row["step_number"] for row in rows if row["step_number"] in old_order]
                        if [n for n in prior if n not in pending] != [n for n in old_order if n not in pending]:
                            raise ValueError("不能改变已执行步骤的相对顺序")
                        if any(n not in pending and prior[i] != n for i, n in enumerate(old_order)):
                            raise ValueError("不能移动已执行步骤")
                        first_pending = next(i for i, n in enumerate(old_order) if n in pending)
                        if [row["step_number"] for row in rows[:first_pending]] != old_order[:first_pending]:
                            raise ValueError("不能在已执行步骤之前插入")
                        rebuilt = adapt_route(candidate)
                        new_numbers = {row["step_number"] for row in rows} - set(old_order)
                        route_change["pending_stages"] = [stage for stage in rebuilt
                            if stage.extra.get("massomics_step_number") in pending | new_numbers
                            and stage.stage not in context.get("finished_stage_labels", [])]
                        if not route_change["pending_stages"]:
                            raise ValueError("路线编辑后没有可执行步骤")

                    apply_action(run_dir, edit, validate=validate)
                except (ValueError, TypeError, KeyError) as exc:
                    state["last_result"] = {"issues": [f"路线编辑无效: {exc}"]}
                    continue
                return {"action": action.action, "reason": action.reason,
                        "route_change": route_change}
            raise ValueError("route changes require the B plan editor")
        raise RuntimeError(f"B decision action budget exhausted: {state.get('last_result')}")

    return decide


def _save_summary(
    run_dir: str,
    res,
    stages,
    goal_description: str = "",
    method_trace: dict | None = None,
    *, stats=None, resume_stats=None,
) -> str:
    from src.run_summary import build_run_summary, stage_record

    summary = build_run_summary(
        stage_results=[stage_record(r) for r in res.results if r.status != "route_changed"],
        dispatches=res.stats.get("dispatches", []),
        tasks=[t.to_dict() for t in stages],
        goal_description=goal_description,
        run_output_dir=run_dir,
    )
    if method_trace:
        summary["method_trace"] = json.loads(json.dumps(method_trace))
        for decision in summary["method_trace"].get("tool_decisions") or []:
            for result in res.results:
                if result.tool_name == decision.get("mcp_tool"):
                    backend = (result.structured or {}).get("metrics", {}).get("backend")
                    if backend:
                        decision["actual_backend"] = backend
                        if backend != decision.get("backend"):
                            decision["status"] = "stale"
                            decision["stale_reason"] = "Actual execution backend differs from planned backend"
    summary["route_changes"] = [
        {"stage": r.stage, **(r.structured or {}).get("route_change", {})}
        for r in res.results if r.status == "route_changed"]
    summary["execution_status"] = classify_execution(res)
    if stats is not None:
        summary["execution_status"] = stats["execution_status"]
        summary["statistics"].update(total_stages=stats["total_stages"], successful=stats["success"],
                                     failed=stats["failed"], skipped=stats["skipped"], pending=stats["pending"])
        summary["resume_stats"] = resume_stats
    return _save_json(Path(run_dir) / "run_summary.json", summary)


def _user_instructions(document):
    """Keep original requests and their revisions separate from planning advice."""
    trace = document.get("method_trace") or {}
    rows = [row for row in trace.get("input_provenance", []) if row.get("source") == "user"]
    initial = [row["text"] for row in rows if row.get("kind") == "user_input" and row.get("text")]
    feedback = [row["text"] for row in rows if row.get("kind") == "user_feedback" and row.get("text")]
    intent = document.get("user_figure_intent") or []
    if not initial:
        initial = [row["text"] for row in intent if row.get("source") in ("initial_prompt", "user_description")
                   and row.get("text")]
    constraint = trace.get("user_constraints")
    facts = {row.get("text") for row in trace.get("input_provenance", []) if row.get("kind") == "data_fact"}
    if constraint and constraint not in facts and not any(constraint in text for text in initial):
        initial.append(constraint)
    return initial + (feedback or [row["text"] for row in intent
                                   if row.get("source") == "plan_review" and row.get("text")])


def _adapt_execution_route(source_document, data_path, metadata_path, metadata_sources=(), *, approved=None):
    stages = adapt_massomics_plan(
        source_document, data_path=data_path, metadata_path=metadata_path, metadata_sources=metadata_sources
    )
    source_steps = {int(item.get("step_number", index)): item
                    for index, item in enumerate(source_document.get("steps") or [], 1)}
    approved_steps = {row["step_number"]: row for row in (approved or {}).get("steps", [])}
    instructions = _user_instructions(source_document)
    from src.tools.shared.acquisition import verified_batch_declaration
    declaration = verified_batch_declaration(
        (source_document.get("method_trace") or {}).get("input_provenance"), metadata_path, dataset=data_path)
    for stage in stages:
        number = stage.extra.get("massomics_step_number")
        source_step = source_steps.get(int(number)) if number is not None else None
        if number in approved_steps and source_step.get("selected_tool"):
            from plan.schema import execution_mode
            from plan.type_repair import find_entry

            prior = approved_steps[number]
            mode = execution_mode(prior.get("mode", "sequential"), stage.extra["module"], prior["tools"],
                                  approved.get("tool_selection_version", 0))
            if mode == "choice" and not prior.get("selected_output_tool"):
                names = [find_entry(None, t)["mcp_tools"][0] for t in prior["tools"]]
                stage.extra["tool_candidates"] = list(dict.fromkeys([stage.tool, *names]))
        if stage.tool == "pre_statistics_qc_pipeline":
            stage.parameters.pop("single_batch_declaration", None)
            if declaration:
                stage.parameters["single_batch_declaration"] = declaration
        if declaration and stage.tool.startswith("pre_statistics_"):
            stage.extra["single_batch_declaration"] = declaration
        sources = stage.extra.get("dependency_sources") or []
        stage.extra.update({
            "user_instructions": instructions,
            "plan_goal": str(source_document.get("goal") or ""),
            "plan_constraints": list(source_document.get("constraints") or []),
            "step_description": str((source_step or {}).get("description") or
                                     (source_step or {}).get("purpose") or stage.task or ""),
            "data_probe_path": str((stage.extra.get("module_input_binding") or {}).get("source") or
                                    stage.parameters.get("input_dir") or
                                    (sources[0] if len(sources) == 1 else "")),
            "data_probe_parameter": str((stage.extra.get("module_input_binding") or {}).get("parameter") or
                                         "input_dir"),
        })
    return stages


def _read_route(root, requested):
    from agent_b.preflight import require_current_route

    if requested.suffix.lower() != ".json" or not requested.is_file():
        raise ValueError(f"需要存在的 JSON 执行计划，Markdown 仅供查看。收到 {requested}")
    source, saved = _select_resume_plan(root, requested)
    if not saved and (root / "plan_final.json").exists():
        raise ValueError("缺少原确认计划，无法验证续跑计划")
    document = json.loads(source.read_text(encoding="utf-8"))
    if not is_massomics_plan(document) or not document["steps"] or any(
            not isinstance(step, dict) or not isinstance(step.get("tools"), list) or not step["tools"] or not step.get("stage")
            or not step.get("step_number") for step in document["steps"]):
        raise ValueError("仅支持包含 goal、steps 和明确工具的执行计划，旧方案只读")
    require_current_route(document)
    fingerprint = execution_fingerprint(root, document, saved=saved)
    final_path = root / "plan_final.json"
    final = None
    if final_path.exists():
        final = json.loads(final_path.read_text(encoding="utf-8"))
        if not isinstance(final, dict) or not isinstance(final.get("steps"), list) or not final["steps"]:
            raise ValueError("plan_final.json 执行记录无效，无法续跑")
        if any(not isinstance(row, dict) or not isinstance(row.get("execution"), dict)
               or not row["execution"].get("status") for row in final["steps"]):
            raise ValueError("执行记录缺少步骤状态，无法续跑")
        if not final.get("plan_fingerprint"):
            raise ValueError("执行记录缺少确认计划指纹，不能续跑")
        if final["plan_fingerprint"] != fingerprint:
            raise ValueError("已确认计划与执行记录的指纹不一致，不能续跑")
    return document, fingerprint, final, saved


def _resume_version_warnings(final):
    """Reuse decisions rely on inputs, parameters and actual output files, not code-version warning spam."""
    return []


def _receipt_paths(root, requested, receipt_path):
    default = root / "execution_receipt.json"
    if default == requested or default.is_symlink():
        raise ValueError("正式回执不能覆盖计划或符号链接")
    if not receipt_path:
        return [default]
    target = Path(receipt_path).expanduser().absolute()
    if target == default:
        return [default]
    if target.is_symlink():
        raise ValueError("回执副本不能写入符号链接")
    target = target.resolve()
    if (target == requested or target.is_relative_to(root.parent)
            or any((parent / "plan_final.json").exists() or parent.name == "outputspace"
                   for parent in target.parents)):
        raise ValueError("回执副本必须保存在运行目录之外，且不能覆盖计划")
    return [default, target]


def _write_receipt(paths, outcome):
    if len(paths) == 2:
        try:
            paths[1].parent.mkdir(parents=True, exist_ok=True)
            _atomic_json(paths[1], outcome)
        except OSError as exc:
            outcome.update(_error_receipt(exc))
    _atomic_json(paths[0], outcome)
    outcome["receipt_path"] = str(paths[0])


def run_execution(*, plan_path: str, data_path: str, metadata_path: str = "",
                  metadata_sources=(),
                  outputspace: str = "", goal: str = "", max_retries: int = RunConfig.max_retries,
                  run_output_dir: str = "", receipt_path: str = "", attempt_id: str = "",
                  confirm_revision: str = "", seed_from_run_dir: str = "") -> dict:
    """One entry for CLI and Web, including all-reused runs and error receipts."""
    from agent_b.plan_facts import initialize_final_plan

    receipt = None
    root = None
    tee = None
    manifest = None
    resumed = False
    resume_warnings = []
    validating = True
    try:
        requested = Path(plan_path).expanduser().resolve()
        if Path(plan_path).expanduser().is_symlink():
            raise ValueError("请直接指定原计划文件")
        if requested.name in LEGACY_PLAN_FILES:
            raise ValueError("旧计划只读，请重新生成并确认分析路线")
        output_root = outputspace or Path(ROOT, "outputspace")
        if confirm_revision:
            prior = existing_run_directory(output_root, requested.parent)
            record = json.loads((prior / "execution_receipt.json").read_text(encoding="utf-8"))
            if (run_output_dir or (prior.parent / "analysis_plan.json").exists()
                    or record.get("run_dir") != str(prior)
                    or record.get("status") != "awaiting_confirmation"
                    or requested.name != record.get("revision_file")
                    or confirm_revision != record.get("revision_fingerprint")):
                raise ValueError("请使用本次待确认计划和对应指纹，网页计划须在网页确认")
            root = create_run_directory(output_root)
            if not seed_from_run_dir:
                seed_from_run_dir = str(prior)
        else:
            root = _select_run_directory(output_root, requested, run_output_dir)
        paths = _receipt_paths(root, requested, receipt_path)
        resumed = (root / "plan_final.json").exists()
        if requested.parent != root:  # New run. Invalid history must stay untouched.
            receipt = paths
        with pinned_runtime():
            original, fingerprint, final, saved = _read_route(root, requested)
            if final is not None:
                resume_warnings = _resume_version_warnings(final)
                for warning in resume_warnings:
                    print(f"⚠️  {warning}")
            if confirm_revision and fingerprint != confirm_revision:
                raise ValueError("修订计划在确认前已变化，请重新审阅")
            from agent_b.preflight import prepare_execution_plan

            prepared = prepare_execution_plan(original)[0]
            document, completed = (_apply_final_plan_routes(prepared, root, final=final)
                                   if resumed else (prepared, set()))
            stages = _adapt_execution_route(document, data_path, metadata_path, metadata_sources, approved=prepared)
            if not stages:
                raise ValueError("执行计划为空")
            if not saved:
                save_confirmed_document(root, original)
            initialize_final_plan(root, prepared, metadata_path=metadata_path, plan_fingerprint=fingerprint)
            manifest = ArtifactManifest()
            all_stages = stages
            if resumed:
                stages = _prime_completed_artifacts(stages, completed, final, manifest, run_dir=root)
                if stages:
                    _archive_previous_summary(root)
            elif seed_from_run_dir:
                from copy import deepcopy
                seed_root = Path(seed_from_run_dir).expanduser().resolve()
                if (not seed_root.is_dir() or seed_root == root.resolve()
                        or seed_root.parent != root.resolve().parent
                        or not (seed_root / "plan_final.json").is_file()):
                    raise ValueError("前置运行目录无效或不属于当前会话，无法复用历史步骤")
                seed_final = json.loads((seed_root / "plan_final.json").read_text(encoding="utf-8"))
                seed_completed = _seed_completed_steps(prepared, seed_root, seed_final)
                if seed_completed:
                    stages = _prime_completed_artifacts(
                        stages, seed_completed, deepcopy(seed_final), manifest,
                        run_dir=seed_root, seed_mode=True,
                    )
                    _copy_seeded_step_facts(root, seed_root, seed_final, all_stages, stages)
                    _save_manifest(root, manifest.to_dict())
            receipt = paths
            validating = False
            if stages:
                tee = Tee(root / f"run_log_{root.name}.txt")
                sys.stdout = sys.stderr = tee
                res = _execute(root, stages, manifest, prepared, data_path, metadata_path,
                               document.get("goal") or goal, max_retries, metadata_sources)
            else:
                res = RunResult([], [], {})
            outcome = _finish_run(root, all_stages, stages, res, manifest, document,
                                  inputs=(data_path, metadata_path, metadata_sources))
    except (Exception, KeyboardInterrupt) as exc:
        outcome = _error_receipt(exc, validating)
        if outcome.get("runtime_blocked") and root and not validating:
            outcome["progress_saved"] = (root / "plan_final.json").is_file()
        if manifest is not None and not validating:
            try:
                outcome["artifact_manifest_path"] = _save_manifest(root, manifest.to_dict())
            except (OSError, ValueError, TypeError) as write_error:
                outcome["manifest_error"] = str(write_error)
    finally:
        if tee is not None:
            sys.stdout, sys.stderr = tee.stdout, tee.stderr
            tee.file.close()
    outcome["resumed_from_execution_plan"] = resumed
    if resume_warnings:
        outcome["resume_warnings"] = resume_warnings
    if root:
        outcome["run_dir"] = str(root)
    if attempt_id:
        outcome["attempt_id"] = attempt_id
    if receipt:
        try:
            _write_receipt(receipt, outcome)
        except (OSError, TypeError, ValueError) as exc:
            outcome.update(_error_receipt(exc))
    return outcome


def _error_receipt(exc, validating=False):
    # AnyIO can wrap the pre-call check in nested task groups during shutdown.
    cause = exc
    while len(getattr(cause, "exceptions", ())) == 1:
        cause = cause.exceptions[0]
    if isinstance(cause, RuntimeCapabilityError):
        exc = cause
    error_type = type(exc).__name__
    error = str(exc).strip() or error_type
    frames = traceback.extract_tb(exc.__traceback__)
    frame = frames[-1] if frames else None
    location = f"{Path(frame.filename).name}:{frame.lineno} ({frame.name})" if frame else error_type
    invalid = validating and isinstance(exc, (ValueError, KeyError, TypeError, AttributeError, FileNotFoundError))
    print(f"❌ {location} {error_type} {error}")
    return {**({"runtime_blocked": True} if isinstance(exc, RuntimeCapabilityError) else {}),
            "status": "invalid_plan" if invalid else "execution_error",
            "exit_code": 2 if invalid else 1, "error_type": error_type,
            "error": error, "error_location": location}


def _save_manifest(root, payload):
    compact = compact_manifest_payload(payload, root)
    compact.setdefault("feature_views", [])
    return _save_json(root / "artifact_manifest.json", compact)


def _execute(root, stages, manifest, source_document, data_path, metadata_path, goal, max_retries,
             metadata_sources=()):
    from agent_b.plan_facts import record_invocation_result, record_step_failure, record_successful_step
    from agent_b.route_editor import apply_action

    run_dir = str(root)
    print(f"🚀 执行开始（run_dir: {run_dir}）")
    try:
        from plan.knowledge_service import prepare_run_knowledge
        prepare_run_knowledge(root)
    except Exception as exc:  # Only optional knowledge is allowed to fail here.
        print(f"⚠️  可选知识索引初始化失败，{type(exc).__name__} {exc}")

    executed_invocations = set()

    def record(facts):
        number = facts.get("step_number")
        if number is None:
            raise ValueError("执行回执缺少步骤编号")
        status = facts.get("status") or "success"
        if status == "success" and facts.get("tool_name"):
            facts = {**facts, "runtime_version": producer_version(facts["tool_name"])}
        if facts.get("invocation_key") or "expected_invocations" in facts:
            if facts.get("invocation_key") and status != "scientific_infeasible":
                executed_invocations.add(facts["invocation_key"])
            record_invocation_result(root, int(number), facts, expected_invocations=facts.get("expected_invocations"))
        elif status == "success":
            record_successful_step(root, int(number), facts)
        else:
            record_step_failure(root, int(number), error=str(facts.get("error") or status),
                                tool_name=str(facts.get("tool_name") or ""),
                                parameters=facts.get("effective_parameters") or {},
                                input_paths=facts.get("input_paths"), source_paths=facts.get("source_paths"),
                                tool_invoked=bool(facts.get("tool_invoked")),
                                failure_kind=facts.get("failure_kind", ""),
                                scientific=status == "scientific_infeasible")

    def adapt_edited_route(final_plan):
        document, _ = _apply_final_plan_routes(source_document, root, final=final_plan)
        return _adapt_execution_route(document, data_path, metadata_path, metadata_sources, approved=source_document)

    def accept_switch(change):
        number = change["step_number"]

        def validate(candidate):
            nonlocal switched
            rebuilt = adapt_edited_route(candidate)
            switched, = [s for s in rebuilt if s.extra["massomics_step_number"] == number]
            if switched.tool != change["tool_name"]:
                raise ValueError("替换后的工具与申请不一致")

        switched = None
        apply_action(run_dir, change, validate=validate)
        return switched

    cfg = RunConfig(
        run_output_dir=run_dir, metadata_csv_path=metadata_path, max_retries=max_retries,
        artifact_manifest=manifest, successful_call_callback=record,
        accepted_switch_callback=accept_switch,
        step_decision_callback=_build_step_decision_callback(
            run_dir, enabled=True, goal=goal, constraints=source_document.get("constraints"),
            artifact_manifest=manifest, adapt_route=adapt_edited_route),
    )
    t0 = time.time()
    res = asyncio.run(execute_plan(stages, config=cfg))
    _record_unreported_results(run_dir, res.final_stages or stages, res.results)
    print(f"\n⏱️  执行耗时 {time.time() - t0:.1f}s")
    res.stats["executed_invocations"] = len(executed_invocations)
    print(f"aborted: {res.aborted} {res.abort_reason or ''}")
    for r in res.results:
        if (r.structured or {}).get("request_replan"):
            print(f"  申请修订 {r.stage} | {'已调用' if r.structured['tool_invoked'] else '未调用'} "
                  f"{r.tool_name} | {r.structured['request_replan']}")
            continue
        print(f"  {r.status:8s} {r.stage} | tool={r.tool_name} | out={r.output_dir}")
        if r.status == "failed":
            # D4：failed 必须打印具体 issue（QC 失败原因），不能只有 rule_hits
            stage_issues = list(r.issues or [])
            if stage_issues:
                for issue in stage_issues:
                    print(f"           ❌ issue: {issue}")
            else:
                print("           ❌ issue: (无具体 issue，见 errors/qc_issues)")
            # 工具自身错误单独打印，与 QC issue 区分来源
            tool_errors = r.structured.get("errors") if isinstance(r.structured, dict) else None
            for err in tool_errors or []:
                if err not in stage_issues:
                    print(f"           ⚠️ tool error: {err}")
        elif r.status == "skipped":
            # D4：skipped 打印 skip_reason；上游未通过/未登记的说明来自执行器，不臆测
            print(f"           ⏭️  skip_reason: {r.skip_reason or '(未记录)'}")
        if r.qc:
            print(f"           QC rule_hits={json.dumps(r.qc.get('rule_hits', {}), ensure_ascii=False)}")
            for issue in r.qc.get("issues") or []:
                if issue not in (r.issues or []):
                    print(f"           QC issue: {issue}")

    return res


def _request_revision(root, final, requests, *, inputs=None):
    """Persist a draft separately. The current confirmation remains immutable."""
    from agent_b.plan_facts import current_calls
    from plan.planner import Planner
    from plan.schema import PlanDocument
    from uuid import uuid4

    original = json.loads((root / CONFIRMED_PLAN).read_text(encoding="utf-8"))
    if verify_confirmation(root, original) != final["plan_fingerprint"]:
        raise ValueError("执行记录与确认计划不一致")
    current, _ = _apply_final_plan_routes(original, root, final=final)
    by_step = {step["step_number"]: set() for step in final["steps"]}
    for step in final["steps"]:
        if step.get("execution", {}).get("status") in {"failed", "partial_failed"}:
            by_step[step["step_number"]].add("failed")
    for number, _, call in current_calls(final):
        by_step.setdefault(number, set()).add(call.get("status", "missing"))
    requested_steps = {item["step"] for item in requests if item.get("step") is not None}
    completed = {
        number for number, statuses in by_step.items()
        if "success" in statuses
        and not (statuses - {"success", "skipped", "scientific_infeasible"})
        and number not in requested_steps
    }
    from agent_b.data_probe import revision_profile
    from plan.inspect_data import inspect_planning_inputs

    data, metadata, sources = inputs or ("", "", ())
    profile = inspect_planning_inputs(data, metadata, recursive=True, metadata_sources=sources)["overall"] if data else {}
    if data:
        profile["dataset_path"] = data
    planner = Planner(kb=None)
    try:
        planner._data_profile = revision_profile(final, requests, metadata=metadata, original=profile)
        draft = planner.orchestrator.revise_after_failure(PlanDocument.model_validate(current), requests, completed)
    finally:
        if planner.client:
            planner.client.close()
    target = root / f"plan_revision_{uuid4().hex}.json"
    payload = draft.model_dump(mode="json")
    _atomic_json(target, payload)
    return target.name, plan_fingerprint(payload)


def _finish_run(root, stages, pending, res, manifest, document, *, inputs=None):
    from agent_b.plan_facts import current_calls

    final = json.loads((root / "plan_final.json").read_text(encoding="utf-8"))
    by_step = {step["step_number"]: set() for step in final["steps"]}
    successful, comparisons = {}, {}
    for step in final["steps"]:
        if step["execution"]["status"] == "partial_failed":
            by_step[step["step_number"]].add("failed")
    for number, _, call in current_calls(final):
        by_step[number].add(call["status"])
        if call["status"] == "success":
            key = number, call["tool_name"]
            successful[key] = call
            if call.get("invocation_key"):
                comparisons.setdefault(key, {})[call["contrast_id"]] = call
    pending_labels = {stage.stage for stage in pending}
    reused = [stage for stage in stages if stage.stage not in pending_labels]
    pending_numbers = {stage.extra["massomics_step_number"] for stage in pending}
    reused_numbers = sorted({stage.extra["massomics_step_number"] for stage in reused} - pending_numbers)
    order_by_number = {number: i for i, number in enumerate(by_step)}
    stages = sorted([*reused, *(res.final_stages or pending)],
                    key=lambda s: order_by_number[s.extra["massomics_step_number"]])
    for stage in reused:
        number = stage.extra["massomics_step_number"]
        last = successful[number, stage.tool]
        res.results.append(StageResult(stage.stage, "success", tool_name=stage.tool, task=stage.task,
            output_dir=last.get("output_dir"), metrics=last.get("metrics", {}),
            reused=True, qc=last.get("qc"), warnings=last.get("warnings", []),
            structured={"metrics": last.get("metrics", {}), "total_files": last.get("total_files")}))
    order = {stage.stage: i for i, stage in enumerate(stages)}
    res.results.sort(key=lambda item: -1 if item.status == "route_changed" else order.get(item.stage, len(order)))
    stats = {"total_stages": len(by_step), "success": 0, "failed": 0, "skipped": 0, "pending": 0}
    stage_numbers = {stage.stage: stage.extra["massomics_step_number"] for stage in stages}
    preflight = {_result_step_number(r, stage_numbers) for r in res.results
                 if (r.structured or {}).get("request_replan") and not r.structured.get("tool_invoked")}
    if preflight:
        stats["preflight_replans"] = len(preflight)
    for number, statuses in by_step.items():
        if number in preflight:
            stats["pending"] += 1
        elif statuses & {"failed", "partial_failed"}:
            stats["failed"] += 1
        elif not statuses or statuses - {"success", "skipped", "scientific_infeasible"}:
            stats["pending"] += 1
        elif "success" in statuses:
            stats["success"] += 1
        else:
            stats["skipped"] += 1
    reused_labels = {stage.stage for stage in reused}
    for result in res.results:
        key = _result_step_number(result, stage_numbers), result.tool_name
        if key in comparisons and result.status == "success":
            from src.run_summary import comparison_summary

            details = comparison_summary(comparisons[key])
            result.structured = {**(result.structured or {}), **details}
            result.metrics = details["metrics"]
            result.qc = None
            result.warnings = details["warnings"]
    executed_numbers = {_result_step_number(result, stage_numbers) for result in res.results
                        if result.status in {"success", "failed"} and result.stage not in reused_labels
                        and _result_step_number(result, stage_numbers) not in preflight}
    resume_stats = {
        "reused_steps": len(reused_numbers),
        "executed_steps": len(executed_numbers - {None}),
        "reused_invocations": sum(len(s.extra.get("verified_invocations", [])) for s in stages),
        "executed_invocations": res.stats.get("executed_invocations", 0),
        "tool_calls": res.stats.get("tool_calls", 0),
    }
    execution_status = classify_execution(res)
    if any((r.structured or {}).get("request_replan") for r in res.results):
        execution_status = "revision_requested"
    if execution_status == "completed" and (stats["failed"] or stats["pending"]):
        execution_status = "failed"
    stats["execution_status"] = execution_status
    manifest_path = _save_manifest(root, res.artifact_manifest if res.artifact_manifest is not None else manifest.to_dict())
    summary_path = _save_summary(str(root), res, stages, goal_description=document.get("goal", ""),
                                 method_trace=document.get("method_trace"), stats=stats, resume_stats=resume_stats)
    print(f"📊 运行总结: {summary_path}")
    print(f"🏁 执行状态: {execution_status}（成功 {stats['success']} / 失败 {stats['failed']} / 跳过 {stats['skipped']}）")
    exit_code = 0 if execution_status == "completed" else 3
    outcome = dict(status=execution_status, exit_code=exit_code, summary_path=summary_path,
                   artifact_manifest_path=manifest_path, stats=stats, resume_stats=resume_stats,
                   reused_steps=reused_numbers, stage_output_dirs=list(res.stage_output_dirs or []))
    if skipped := [r for r in res.results if r.skip_kind == "scientific_infeasible"]:
        outcome["scientific_skips"] = [{"tool_name": r.tool_name, "reason": r.skip_reason} for r in skipped]
    if exit_code:
        reasons = [str(issue) for result in res.results if result.status == "failed"
                   for issue in result.issues or (result.structured or {}).get("errors", [])]
        reasons.extend(r.skip_reason for r in res.results if r.status == "skipped" and r.skip_reason)
        outcome["error"] = res.abort_reason or "; ".join(reasons) or execution_status
    requests = [{"type": r.structured.get("failure_kind", "execution_failure"),
                 "tool_invoked": bool(r.structured.get("tool_invoked")), "step": _result_step_number(r, stage_numbers),
                 "reason": r.structured["request_replan"], "issues": r.issues,
                 "method_evidence": r.structured.get("method_evidence")}
                for r in res.results if (r.structured or {}).get("request_replan")]
    if requests:
        outcome["revision_requests"] = requests
        try:
            draft, fingerprint = _request_revision(root, final, requests, inputs=inputs)
        except Exception as exc:
            outcome["error"] += f"。A 修订失败，原计划和执行进度已保留。{type(exc).__name__}: {exc}"
        else:
            outcome.update(status="awaiting_confirmation", revision_file=draft, revision_fingerprint=fingerprint,
                           error=" / ".join(f"步骤 {q['step']}（{'已调用' if q['tool_invoked'] else '未调用'}）{q['reason']}" for q in requests)
                           + f"。A 已生成待确认计划 {draft}。原执行记录已保留。")
            print(outcome["error"])
    return outcome


def _result_step_number(result, numbers):
    if result.stage in numbers:
        return numbers[result.stage]
    match = re.search(r":(\d+):[^:]+$", str(result.stage))
    return int(match.group(1)) if match else None


def _record_unreported_results(run_dir, stages, results):
    """Capture failures before invocation and skips without replacing audited facts."""
    from agent_b.plan_facts import record_step_failure
    from agent_b.route_editor import mark_skipped

    numbers = {stage.stage: stage.extra.get("massomics_step_number") for stage in stages}
    current = json.loads(Path(run_dir, "plan_final.json").read_text(encoding="utf-8"))
    facts = {step["step_number"]: step for step in current["steps"]}
    for result in results:
        if result.status not in {"failed", "skipped"}:
            continue
        number = _result_step_number(result, numbers)
        if number is None:
            raise ValueError(f"执行结果缺少步骤编号 {result.stage}")
        step = facts[number]
        if step.get("expected_invocations", step.get("invocations")):
            if result.status == "failed" and step["execution"]["status"] != "partial_failed":
                message = "; ".join(result.issues) or "监督分析执行失败"
                record_step_failure(run_dir, number, error=message, tool_name=str(result.tool_name or ""))
            continue
        if result.status == "skipped":
            if result.skip_kind == "scientific_infeasible":
                tool = str(result.tool_name or "")
                prior = step.get("tool_receipts", {}).get(tool, {})
                if prior.get("status") != "scientific_infeasible":
                    record_step_failure(run_dir, number, tool_name=tool, scientific=True,
                                        error=result.skip_reason or "科学条件不满足")
                continue
            if step["execution"]["status"] not in {"skipped", "scientific_infeasible"}:
                mark_skipped(run_dir, number, reason=result.skip_reason or "执行层跳过",
                             skip_kind=result.skip_kind)
            continue
        tool = str(result.tool_name or "")
        recorded = step.get("tool_receipts", {}).get(tool) or {}
        if recorded.get("status") in {"success", "failed", "scientific_infeasible"}:
            continue
        errors = (result.structured or {}).get("errors") or []
        message = "; ".join(str(item) for item in [*result.issues, *errors] if item)
        details = result.structured or {}
        record_step_failure(run_dir, number, error=message or "执行失败", tool_name=tool,
                            tool_invoked=bool(details.get("tool_invoked")),
                            failure_kind=details.get("failure_kind", ""))


def main(argv: list[str] | None = None, *, run_output_dir: str = "") -> int:
    ap = argparse.ArgumentParser(description="MOA 独立执行入口")
    ap.add_argument("--plan", required=True, help="确认计划 JSON（续跑请使用原目录的 plan_confirmed.json）")
    ap.add_argument("--data", required=True, help="输入数据目录（.raw/.mzML）")
    ap.add_argument("--metadata", default="", help="样本 metadata CSV 路径")
    ap.add_argument("--outputspace", default=os.path.join(ROOT, "outputspace"),
                    help="输出根目录（默认 outputspace/）")
    ap.add_argument("--goal", default="独立执行：按给定方案运行确定性分析管线", help="目标描述")
    ap.add_argument("--max-retries", type=int, default=RunConfig.max_retries,
                    help="单步执行最大尝试次数（默认 %(default)s）")
    ap.add_argument("--confirm-revision", default="", help="审阅 A 的修订计划后，用原回执的 revision_fingerprint 确认并另开分析")
    ap.add_argument("--receipt", default="", help="机器可读执行回执 JSON 路径")
    args = ap.parse_args(argv)

    outcome = run_execution(plan_path=args.plan, data_path=args.data, metadata_path=args.metadata,
                            outputspace=args.outputspace, goal=args.goal, max_retries=args.max_retries,
                            run_output_dir=run_output_dir, receipt_path=args.receipt,
                            confirm_revision=args.confirm_revision)
    if outcome.get("revision_fingerprint"):
        print(f"审阅修订文件后，将 --plan 指向该文件，并附加 --confirm-revision {outcome['revision_fingerprint']}")
    return outcome["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
