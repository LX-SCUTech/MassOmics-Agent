#!/usr/bin/env python3
"""M1 独立执行入口（D11，FR-1.3 / FR-3.7）— 跳过 plan_phase，直接执行给定方案。

与主流程 `Agent.execution_phase` 共用同一执行核心 `src.executor.execute_plan`
（不复制逻辑）；方案为 JSON 或 md，自动识别（M2 `parse_plan`）。

用法:
    python run_executor.py --plan <plan.json|plan.md> \
        --data <输入数据目录> --metadata <metadata.csv> \
        [--outputspace <输出根目录>] [--max-retries 3]

产物（与主流程一致）:
    <outputspace>/<北京时间戳>/
        analysis_plan.json        方案副本存档（T1.7）
        run_log_<时间戳>.txt      双路日志
        <category>/<tool_name>/   各阶段结果
        run_summary.json          运行总结
"""

import argparse
import asyncio
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from src.artifact_manifest import ArtifactManifest, compact_manifest_payload  # noqa: E402
from src.executor import RunConfig, execute_plan, execution_status as classify_execution  # noqa: E402
from src.massomics_adapter import adapt_massomics_plan, adapt_plot_specs, is_massomics_plan  # noqa: E402
from src.plan_parser import parse_plan  # noqa: E402
from src.plot_contract import compile_registered_plot_specs  # noqa: E402
from src.run_directories import create_run_directory, existing_run_directory  # noqa: E402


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


def _json_compatible(value):
    """把 Stage 对象列表转成可序列化 dict（供方案存档）。"""
    if isinstance(value, list):
        return [_json_compatible(v) for v in value]
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return value


def _without_inline_matrices(value):
    """Keep plan snapshots and model state free of full matrix payloads."""
    if isinstance(value, list):
        return [_without_inline_matrices(item) for item in value]
    if isinstance(value, dict):
        return {key: _without_inline_matrices(item) for key, item in value.items()
                if not (key in {"table", "matrix"} and isinstance(item, dict)
                        and {"columns", "rows"} <= set(item))}
    return value


def _select_run_directory(output_root: str | Path, plan_path: str | Path,
                          run_output_dir: str | Path = "") -> Path:
    """Reuse the A run directory when executing its saved plan in a later process."""
    if run_output_dir:
        return existing_run_directory(output_root, run_output_dir)
    parent = Path(plan_path).expanduser().absolute().parent
    root = Path(output_root).expanduser().resolve()
    if parent.parent.resolve() == root:
        try:
            return existing_run_directory(root, parent)
        except ValueError:
            pass
    return create_run_directory(output_root)


def _select_resume_plan(run_dir: str | Path, requested_plan: str | Path) -> tuple[Path, bool]:
    """Select the durable execution document for a resumed A run.

    ``plan_initial.json`` is the immutable lightweight handoff and
    ``plan_final.json`` is the executor-owned fact ledger.  The executable
    MassOmics document remains ``plan_execution.json``; using it when it is
    present lets an independent process resume without replacing final facts.
    External plans and fresh runs continue to use the requested path.
    """
    root = Path(run_dir)
    requested = Path(requested_plan).expanduser().resolve()
    if requested.name in {"plan_initial.json", "plan_final.json", "plan_execution.json"}:
        execution = root / "plan_execution.json"
        if execution.is_file():
            return execution, True
    return requested, False


def _apply_final_plan_routes(document: dict[str, Any], run_dir: str | Path, *, final=None) -> tuple[dict[str, Any], set[int]]:
    """Overlay B's durable route choices and return successfully completed steps."""
    final_path = Path(run_dir) / "plan_final.json"
    if final is None:
        if not final_path.is_file():
            return document, set()
        final = json.loads(final_path.read_text(encoding="utf-8"))
    by_number = {int(step.get("step_number", 0)): step for step in final.get("steps", [])}
    original_steps = {int(step.get("step_number", index)): step
                      for index, step in enumerate(document.get("steps", []), 1)}
    restored = []
    for number, fact in by_number.items():
        step = original_steps.get(number)
        if step is None:
            from src.tool_catalog import CATALOG_ENTRIES

            candidate = fact.get("selected_tool") or next(iter(fact.get("tool_candidates") or []), "")
            entry = next((item for item in CATALOG_ENTRIES if candidate in item.get("mcp_tools", [])
                          or candidate == item.get("keyword")), {})
            step = {"step_number": number, "stage": str(fact.get("stage") or entry.get("stage") or "statistical_analysis"),
                    "description": fact.get("purpose", ""),
                    "tools": list(fact.get("tool_candidates") or []), "mode": "sequential",
                    "depends_on": list(fact.get("depends_on") or []),
                    "tool_parameters": {}}
            step.update(fact.get("route_fields") or {})
            if candidate and fact.get("parameters"):
                step["tool_parameters"] = {candidate: dict(fact["parameters"])}
        restored.append(step)
    restored.extend(step for number, step in original_steps.items() if number not in by_number)
    document["steps"] = restored
    completed: set[int] = set()
    for index, step in enumerate(document.get("steps", []), 1):
        number = int(step.get("step_number", index))
        fact = by_number.get(number) or {}
        execution_fact = fact.get("execution") or {}
        if step.get("mode") == "comparison" or fact.get("tool_receipts"):
            if any(row.get("status") == "success" for row in fact.get("tool_receipts", {}).values()):
                completed.add(number)
            if step.get("mode") == "comparison" or not any(
                    change.get("action") == "switch_tool" for change in fact.get("route_changes", [])):
                continue
        if fact.get("invocations") or fact.get("expected_invocations"):
            if fact.get("selected_tool") and len(step.get("tools", [])) == 1:
                step["tools"] = [fact["selected_tool"]]
            continue
        if not fact.get("selected_tool") and not execution_fact.get("tool_name") and len(step.get("tools", [])) > 1:
            continue
        selected = str((execution_fact.get("tool_name") if execution_fact.get("status") == "success" else "")
                       or fact.get("selected_tool")
                       or next(iter(fact.get("tool_candidates") or step.get("tools") or []), "")).strip()
        if selected:
            switch = next((change for change in reversed(fact.get("route_changes", []))
                           if change.get("action") == "switch_tool" and change.get("tool_name") == selected), None)
            if switch and fact.get("tool_receipts"):
                from agent_b.decision_agent import merge_parameters
                configured = dict(step.get("tool_parameters") or {})
                configured[selected] = merge_parameters(configured.get(selected, {}), switch.get("parameters") or {})
                step.update(selected_tool=selected, tools=[selected], tool_parameters=configured)
                continue
            step["selected_tool"] = selected
            step["tools"] = [selected]
            step["mode"] = "sequential"
            from src.module_handoff import MATRIX_DERIVED_PARAMETERS, executor_owned_parameters
            from src.tool_catalog import CATALOG_ENTRIES
            from src.tool_registry import get_tool_registry

            entry = next((item for item in CATALOG_ENTRIES if selected in item.get("mcp_tools", [])), None)
            effective = dict((execution_fact.get("effective_parameters")
                              if execution_fact.get("tool_name") == selected else None)
                             or fact.get("parameters") or {})
            if entry and effective:
                protected = executor_owned_parameters(entry, get_tool_registry().get(selected, {}), effective)
                protected.update(MATRIX_DERIVED_PARAMETERS)
                primary = entry.get("primary_input", {}).get("parameter")
                if isinstance(effective.get(primary), str) and effective[primary]:
                    step["input_filename"] = effective[primary]
                scientific = {key: value for key, value in effective.items() if key not in protected}
                if isinstance(scientific.get("parameters"), dict):
                    scientific["parameters"] = {key: value for key, value in scientific["parameters"].items()
                                                if key not in protected}
                tool_parameters = dict(step.get("tool_parameters") or {})
                tool_parameters[selected] = scientific
                step["tool_parameters"] = tool_parameters
        failed_attempts = [str(item.get("tool_name") or "") for item in fact.get("execution_history", [])
                           if item.get("status") == "failed" and item.get("tool_invoked", False)]
        attempted = list(dict.fromkeys(failed_attempts))
        attempted = [tool for tool in attempted if tool != selected]
        if attempted:
            step["attempted_tool_names"] = attempted
        else:
            step.pop("attempted_tool_names", None)
        if (fact.get("execution") or {}).get("status") in {"failed", "skipped"}:
            history = fact.get("execution_history") or []
            prior_error = next((str(item.get("error") or item.get("skip_reason") or "")
                                for item in reversed(history) if item.get("error") or item.get("skip_reason")), "")
            if not prior_error:
                changes = fact.get("route_changes") or []
                prior_error = next((str(item.get("reason") or "") for item in reversed(changes)
                                    if item.get("action") in {"switch_tool", "failed"}), "")
            if prior_error:
                step["resume_error"] = prior_error
        if (fact.get("execution") or {}).get("status") == "success":
            completed.add(number)
    return document, completed


def _prime_completed_artifacts(stages, completed: set[int], final_plan: dict[str, Any], manifest):
    """Seed the run manifest from verified receipts and omit completed tool calls."""
    facts = {int(step.get("step_number", 0)): step
             for step in final_plan.get("steps", []) if isinstance(step, dict)}
    from agent_b.invocations import stage_signature

    keep, dirty, invalid_sources = [], set(), set()
    for stage in stages:
        number = stage.extra.get("massomics_step_number")
        fact = facts.get(number, {})
        affected = (dirty.intersection(stage.extra.get("depends_on", []))
                    or invalid_sources.intersection(stage.extra.get("dependency_sources", [])))
        invocations = fact.get("invocations")
        execution = fact.get("tool_receipts", {}).get(stage.tool, fact.get("execution") or {})
        effective = execution.get("effective_parameters") or {}
        output_dir = execution.get("output_dir") or effective.get("output_dir")
        paths = [str(path) for path in execution.get("output_paths", [])
                 if output_dir and Path(path).resolve() != Path(output_dir).resolve()]
        if invocations and not affected:
            stage.extra["resume_invocations"] = invocations
        reusable = (not affected and not invocations and number in completed
                    and execution.get("status") == "success" and execution.get("tool_name") == stage.tool
                    and output_dir and Path(output_dir).is_dir() and paths
                    and all(Path(path).is_file() and Path(path).resolve().is_relative_to(Path(output_dir).resolve())
                            for path in paths)
                    and execution.get("execution_signature") == stage_signature(stage, effective, manifest))
        if not reusable:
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
    return keep


def _save_plan(run_dir: str, stages) -> str:
    path = os.path.join(run_dir, "analysis_plan.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(_without_inline_matrices(_json_compatible(stages)), f, ensure_ascii=False, indent=1)
    return path


def _save_json(path: str, value) -> str:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(_json_compatible(value), f, ensure_ascii=False, indent=2)
    return path


def _write_receipt(path: str, **payload) -> None:
    if not path:
        return
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    temp_path = path + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(temp_path, path)


def _phase_slug(phase_id: str) -> str:
    slug = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(phase_id or "")).strip("_")
    return slug or "phase"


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
    if parameter == "table" or parameter.endswith("_dir") or not parameter:
        kinds = {"linear": "preprocessing_linear", "scaled": "preprocessing_model",
                 "model": "preprocessing_model"}
        wanted = kinds.get(view)
        priorities = list(dict.fromkeys((wanted or kinds["linear"], kinds["linear"], kinds["model"])))
        published = {(str(item.get("kind") or ""), str(item["path"]))
                     for item in record.feature_views if item.get("path")}
        ordered = sorted(published, key=lambda item: (
            priorities.index(item[0]) if item[0] in priorities else len(priorities), item[1], item[0]))
        if available_views is not None:
            available_views.extend({"kind": kind, "path": filename} for kind, filename in ordered)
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
    from agent_b.data_probe import probe_table
    from agent_b.decision_agent import SingleStepDecisionAgent, StepAction
    from agent_b.route_editor import apply_action
    from plan.knowledge_service import load_skill_for_tool
    from src.llm_client import gateway_session_headers
    from src.tool_registry import get_tool_registry

    settings = cfg.planning_role_config("single_step_decision")
    client = OpenAI(api_key=cfg.MOA_PLANNING_API_KEY, base_url=cfg.MOA_PLANNING_BASE_URL,
                    default_headers=gateway_session_headers(cfg.MOA_PLANNING_BASE_URL),
                    timeout=600, max_retries=2)

    def completion(messages, **_options):
        response = client.chat.completions.create(model=settings["model"], messages=messages,
            max_tokens=settings["max_tokens"], temperature=settings["temperature"],
            response_format={"type": "json_object"},
            extra_body=settings["request_options"] or None)
        return response.choices[0].message.content or "{}"

    agent = SingleStepDecisionAgent(completion)
    registry = get_tool_registry()

    def decide(context):
        tool = str(context.get("tool_name") or "")
        info = registry.get(tool) or {}
        attempted = set(map(str, context.get("attempted_tool_names") or []))
        candidate_names = [str(name) for name in context.get("tool_candidates") or []
                           if str(name) != tool and str(name) not in attempted]
        raw_parameters = dict(context.get("parameters") or {})
        alternate_parameters = dict(context.get("alternative_tool_parameters") or {})
        for field in ("table", "data", "candidates", "feature_ids", "sample_ids"):
            raw_parameters.pop(field, None)
        from src.module_handoff import executor_owned_parameters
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
        dependencies = {}
        for source in context.get("dependency_sources") or []:
            record = artifact_manifest.identity(source) if artifact_manifest is not None else None
            dependencies[source] = ({"artifact_types": record.get("artifact_types", []),
                                     "files": [Path(item["path"]).name for item in record["files"][:20]]}
                                    if record else {})
            if artifact_manifest is not None and hasattr(artifact_manifest, "model_choices"):
                choices = artifact_manifest.model_choices(source)
                if choices:
                    dependencies[source]["supervised_models"] = choices
        dispatch = (selected_entry or {}).get("dispatch") or {}
        from src.module_handoff import check_input_sources, input_candidates
        state = {"ambiguous_inputs": input_candidates(selected_entry, raw_parameters, context, artifact_manifest),
            "goal": str(context.get("goal") or goal or "Execute the current analysis step"),
            "executor_owned_parameters": sorted(managed_parameters),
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
            "data_probe_parameter": context.get("data_probe_parameter", ""),
            "dependency_sources": dependencies,
            "data_facts": {}, "tool_contract": {"name": tool,
                "description": info.get("description", ""), "parameters": info.get("params", {}),
                "producer_parameter_contracts": producer_parameter_contracts(selected_entry)
                    if selected_entry and "parameters" in (info.get("params") or {}) else [],
                "dispatch": {"selector_parameters": dispatch["selector_parameters"], "routes": [
                    {key: route[key] for key in ("when", "primary_input", "additional_inputs",
                                                 "required_parameters", "parameters_required")}
                    for route in dispatch["routes"]]} if dispatch.get("selector_parameters") else {},
                "defaults": info.get("defaults", {})}, "tool_manual": [],
                    "last_result": context.get("last_result") or (
                        {"issues": [context.get("resume_error")]}
                        if context.get("resume_error") else None),
            "repeated_error_hint": context.get("repeated_error_hint", "")}
        state["step"]["pending_steps"] = context.get("pending_steps") or []
        probes = {}
        confirmed_selectors = {}
        contract = state["tool_contract"]
        contract["required"] = list(info.get("required", []))
        state["step"]["supervised_scope"] = context.get("supervised_scope")
        for _ in range(20):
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
            action = agent.decide(state)
            with Path(run_dir, "b_model_actions.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"step_number": context.get("step_number"),
                    "action": _without_inline_matrices(action.model_dump(mode="json")),
                    "last_result": state.get("last_result"),
                    "data_facts_status": state.get("data_facts", {}).get("status")},
                    ensure_ascii=False, default=str) + "\n")
            if action.action in {"switch_tool", "skip_scientific", "insert_step", "reorder_steps"} and not action.reason.strip():
                state["last_result"] = {"issues": [f"{action.action} requires a nonempty reason，请说明依据"]}
                continue
            if action.action == "inspect_data":
                requested_path = next((action.parameters.get(key) for key in
                    ("path", "input_dir", "metadata_csv") if action.parameters.get(key)), None)
                requested_path = str(requested_path or state.get("data_probe_path") or "")
                views = []
                probe_path = _decision_probe_path(
                    requested_path,
                    str(state.get("data_probe_parameter") or ""),
                    str((raw_parameters.get("parameters") or {}).get("view") or raw_parameters.get("view") or ""),
                    artifact_manifest, available_views=views,
                )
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
                state["data_facts"] = {**facts, "available_feature_views": views} if views else facts
                continue
            if action.action == "read_tool_manual":
                requested_tool = action.tool_name or tool
                state["tool_manual"] = load_skill_for_tool(run_dir, requested_tool)
                continue
            if action.action in {"execute", "retry", "switch_tool"}:
                requested_tool = action.tool_name or tool
                if action.action in {"execute", "retry"} and requested_tool != tool:
                    state["last_result"] = {"issues": ["更换工具必须使用 switch_tool 动作"]}
                    continue
                requested_info = registry.get(requested_tool) or {}
                from src.module_handoff import executor_owned_parameters
                from src.tool_catalog import CATALOG_ENTRIES
                entry = next((item for item in CATALOG_ENTRIES
                              if requested_tool in item.get("mcp_tools", [])), None)
                supplied = dict(action.parameters or {})
                scope = supplied.pop("supervised_scope", None)
                if scope is not None:
                    from plan.schema import SupervisedScope
                    if not entry or entry.get("submodule") != "supervised" or not context.get("supervised_scope"):
                        state["last_result"] = {"issues": ["没有可修正的监督范围"]}
                        continue
                    try:
                        original = SupervisedScope.model_validate(context["supervised_scope"])
                        scope = original.model_dump() | {"selected_pairs": scope["selected_pairs"]}
                        if original.opls_da_mode != "selected_pairs":
                            raise ValueError("只允许修正已选组对")
                        scope = SupervisedScope.model_validate(scope).model_dump(mode="json")
                    except (KeyError, TypeError, ValueError) as exc:
                        state["last_result"] = {"issues": [str(exc)]}
                        continue
                if not isinstance(supplied, dict):
                    state["last_result"] = {"issues": ["parameters 必须是对象"]}
                    continue
                if action.action == "switch_tool":
                    declared = dict(alternate_parameters.get(requested_tool) or {})
                    if isinstance(declared.get("parameters"), dict) and isinstance(supplied.get("parameters"), dict):
                        declared["parameters"] = {**declared["parameters"], **supplied["parameters"]}
                        supplied = {**declared, **{k: v for k, v in supplied.items() if k != "parameters"}}
                    else:
                        supplied = {**declared, **supplied}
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
                from agent_b.decision_agent import normalize_decision_parameters

                owned = (executor_owned_parameters(entry, requested_info, {})
                         if entry else {"output_dir", "metadata_csv"})
                if requested_tool == tool:
                    owned.update(managed_parameters)
                try:
                    supplied = normalize_decision_parameters(
                        supplied, requested_info,
                        producer_parameter_contracts(entry) if entry and "parameters" in requested_info.get("params", {}) else [],
                        base, executor_owned_parameters=owned,
                    )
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
                    requested_tool, supplied, raw_parameters, registry,
                    has_binding=bool(context.get("module_input_binding")))
                if validation_error:
                    state["last_result"] = {"issues": [validation_error]}
                    continue
                protected = (executor_owned_parameters(entry, requested_info,
                               {**raw_parameters, **supplied})
                             if entry else {"output_dir", "metadata_csv"})
                if entry and entry.get("primary_input", {}).get("parameter") == "table":
                    from src.module_handoff import MATRIX_DERIVED_PARAMETERS

                    protected.update(MATRIX_DERIVED_PARAMETERS)
                conflicts = sorted(name for name in protected & supplied.keys()
                                   if name not in raw_parameters or supplied[name] != raw_parameters[name])
                unknown = sorted(set(supplied) - set(requested_info.get("params", {})) - protected)
                if conflicts or unknown:
                    state["last_result"] = {"issues": [
                        *(f"执行器托管参数不能修改: {conflicts}" for _ in [0] if conflicts),
                        *(f"工具参数不在当前接口中: {unknown}" for _ in [0] if unknown)]}
                    continue
                from plan.param_domains import check_value_type
                invalid = []
                for name, value in supplied.items():
                    error = check_value_type((requested_info.get("params") or {}).get(name),
                                             value, param=name)
                    enum = (requested_info.get("params") or {}).get(name, {}).get("enum")
                    if error:
                        invalid.append(error)
                    elif enum and value not in enum:
                        invalid.append(f"{name} must be one of {enum}; got {value!r}")
                if invalid:
                    state["last_result"] = {"issues": invalid}
                    continue
                if action.action == "switch_tool":
                    if requested_tool not in candidate_names:
                        state["last_result"] = {"issues": [
                            f"Cannot switch to {requested_tool}; choose an available, untried tool: {candidate_names}"]}
                        continue
                    plan = apply_action(run_dir, {"action": action.action,
                                                  "step_number": context.get("step_number"),
                                                  "tool_name": requested_tool,
                                                  "parameters": action.parameters,
                                                  "reason": action.reason})
                    return {"action": action.action, "tool_name": requested_tool,
                            "parameters": action.parameters, "reason": action.reason,
                            "route_change": {"action": action.action,
                                             "step_number": context.get("step_number"),
                                             "tool_name": requested_tool,
                                             "parameters": action.parameters,
                                             "reason": action.reason}}
                return {"action": action.action, "tool_name": tool, "supervised_scope": scope,
                        "input_sources": action.input_sources, "parameters": action.parameters, "reason": action.reason}
            if action.action == "skip_scientific":
                apply_action(run_dir, {"action": action.action,
                                       "step_number": context.get("step_number"),
                                       "reason": action.reason})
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


# Sentinel phase for steps that already ran in an earlier phase; such stages are
# never selected again by staged phase selection.
COMPLETED_PHASE = "__completed__"


class PhaseMappingError(ValueError):
    """Execution stages cannot be mapped to the requested plan phase."""


def _stage_explicit_phase(stage) -> str:
    """Return a phase carried by the parsed stage, or "" when not present."""
    extra = getattr(stage, "extra", None)
    if isinstance(extra, dict):
        for key in ("phase", "plan_phase", "execution_phase"):
            value = extra.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    value = getattr(stage, "phase", "")
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(stage, dict):
        value = stage.get("phase")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _select_stages_by_phase(stages, phase_id: str, phase_hints) -> list:
    """Select one phase's stages from a full-plan execution plan.

    ``phase_hints`` is the phase of every plan step, in plan order, and is
    authoritative: stages are aligned to plan steps by order, with any shared
    preface stages (e.g. an auto-inserted conversion) assigned to the first
    phase. Steps already executed are sentinel-marked and can never be selected
    again. If a stage carries its own phase it must agree with the aligned hint,
    otherwise mapping is refused instead of guessed.
    """
    if stages and all(_stage_explicit_phase(stage) for stage in stages):
        selected = [stage for stage in stages if _stage_explicit_phase(stage) == phase_id]
        if not selected:
            raise PhaseMappingError(f"phase {phase_id!r} has no execution stages")
        return selected
    hints = [str(hint or "").strip() for hint in (phase_hints or [])]
    if not hints:
        raise PhaseMappingError("no phase hints supplied for phase selection")
    offset = len(stages) - len(hints)
    if offset < 0 or offset > 1:
        # Only a single auto-inserted preface stage (e.g. format conversion) is
        # tolerated; anything else means preflight reordered/merged steps.
        raise PhaseMappingError(
            f"execution stages ({len(stages)}) do not align with plan steps ({len(hints)}); "
            "refusing to guess phase mapping (expected 0 or 1 auto-inserted preface stage)"
        )
    phases = [hints[0]] * offset + hints
    for stage, phase in zip(stages, phases):
        explicit = _stage_explicit_phase(stage)
        if explicit and phase != COMPLETED_PHASE and explicit != phase:
            label = getattr(stage, "stage", "") or getattr(stage, "task", "")
            raise PhaseMappingError(
                f"stage {str(label)[:80]!r} declares phase {explicit!r} "
                f"but aligns to plan phase {phase!r}"
            )
    required = {hint for hint in hints if hint and hint != COMPLETED_PHASE}
    present = {phase for phase in phases}
    missing = sorted(required - present)
    if missing:
        raise PhaseMappingError(f"phases absent from execution plan: {missing}")
    selected = [stage for stage, phase in zip(stages, phases)
                if phase and phase != COMPLETED_PHASE and phase == phase_id]
    if not selected:
        raise PhaseMappingError(f"phase {phase_id!r} has no execution stages")
    return selected


def _stages_referencing_raw(stages) -> list[str]:
    """Return parameters pointing at vendor ``.raw`` inputs (conversion triggers)."""
    hits: list[str] = []
    for stage in stages:
        params = getattr(stage, "parameters", None)
        if not isinstance(params, dict):
            continue
        for key, value in params.items():
            values = value if isinstance(value, (list, tuple)) else [value]
            for item in values:
                if isinstance(item, str) and item.lower().rstrip().endswith(".raw"):
                    hits.append(f"{getattr(stage, 'stage', '') or '?'}:{key}={item}")
    return hits


def _snapshot_phase_artifacts(run_dir: str, phase_id: str, attempt: int = 1) -> list[str]:
    """Keep per-phase-attempt copies of the run evidence.

    Every staged ``execute_phase`` call overwrites ``analysis_plan.json`` /
    ``run_summary.json`` / ``artifact_manifest.json`` / ``execution_receipt.json``
    because it uses the shared execution core. Each attempt is stored under
    ``phase_attempts/<phase>/attempt_<n>/`` so later phases never overwrite
    earlier evidence.
    """
    if not run_dir or not phase_id:
        return []
    root = Path(run_dir)
    slug = _phase_slug(phase_id)
    target_dir = root / "phase_attempts" / slug / f"attempt_{int(attempt)}"
    target_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    for name in ("analysis_plan.json", "run_summary.json", "artifact_manifest.json",
                 "execution_receipt.json"):
        source = root / name
        if source.is_file():
            target = target_dir / name
            shutil.copy2(source, target)
            saved.append(str(target))
    log = root / f"run_log_{root.name}.txt"
    if log.is_file():
        target = target_dir / log.name
        shutil.copy2(log, target)
        saved.append(str(target))
    return saved


def _save_summary(
    run_dir: str,
    res,
    stages,
    goal_description: str = "",
    method_trace: dict | None = None,
    phase_id: str = "",
) -> str:
    from src.agent import build_run_summary

    stage_results = []
    for r in res.results:
        stage_results.append({
            "stage": r.stage,
            "tool": r.tool_name,
            "task": r.task,
            "success": r.status == "success",
            "status": r.status,
            "output_dir": r.output_dir,
            "skip_reason": r.skip_reason,
            "skip_kind": r.skip_kind,
            "issues": r.issues,
            "warnings": r.warnings,
            # D4：QC 诊断字段完整传递（issues/metrics 不再被裁剪），供 build_run_summary
            # 落盘为 qc_issues/qc_metrics；errors 仍由 structured 单独提供。
            "qc": r.qc and {
                "passed": r.qc.get("passed"),
                "rule_hits": r.qc.get("rule_hits"),
                "threshold_source": r.qc.get("threshold_source"),
                "issues": list(r.qc.get("issues") or []),
                "metrics": dict(r.qc.get("metrics") or {}),
            },
            "result": r.structured,
        })
    history = []
    for r in res.results:
        if r.status == "success":
            history.append({"role": "tool",
                            "content": f"Step [{r.stage}] SUCCESS. Tool: {r.tool_name}. "
                                       f"Output: {r.output_dir}. Metrics: {r.metrics}."})
    summary = build_run_summary(
        stage_results=stage_results,
        history_summary=history,
        tasks=[t.to_dict() for t in stages],
        goal_description=goal_description,
        run_output_dir=run_dir,
        llm_fallback_records=res.llm_fallback_records,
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
    summary["skip_reasons"] = [{"stage": r.stage, "kind": r.skip_kind or "dependency_blocked",
                                "reason": r.skip_reason} for r in res.results if r.status == "skipped"]
    summary["trials"] = res.trials
    if phase_id:
        summary["phase_id"] = phase_id
    path = os.path.join(run_dir, "run_summary.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    return path


def _adapt_execution_route(source_document, data_path, metadata_path):
    stages = adapt_massomics_plan(
        source_document, data_path=data_path, metadata_path=metadata_path
    )
    source_steps = {int(item.get("step_number", index)): item
                    for index, item in enumerate(source_document.get("steps") or [], 1)}
    for stage in stages:
        number = stage.extra.get("massomics_step_number")
        source_step = source_steps.get(int(number)) if number is not None else None
        stage.extra.update({
            "plan_goal": str(source_document.get("goal") or ""),
            "plan_constraints": list(source_document.get("constraints") or []),
            "step_description": str((source_step or {}).get("description") or
                                     (source_step or {}).get("purpose") or stage.task or ""),
            "data_probe_path": str((stage.extra.get("module_input_binding") or {}).get("source") or
                                    stage.parameters.get("input_dir") or
                                    (next(iter(stage.extra.get("dependency_sources") or []), "")
                                     if stage.extra.get("pending_dispatch") else "") or
                                    stage.parameters.get("metadata_csv") or metadata_path or ""),
            "data_probe_parameter": str((stage.extra.get("module_input_binding") or {}).get("parameter") or
                                         "input_dir"),
        })
    return stages


def main(argv: list[str] | None = None, *, run_output_dir: str = "",
         runtime_state: dict | None = None, artifact_manifest=None,
         initial_stage_output_dirs=None, allow_input_conversion: bool = True,
         select_phase: bool = False, phase_hints=None, phase_attempt: int = 1) -> int:
    ap = argparse.ArgumentParser(description="MOA 独立执行入口（跳过 plan_phase）")
    ap.add_argument("--plan", required=True, help="执行计划 JSON（plan_execution.json）")
    ap.add_argument("--data", required=True, help="输入数据目录（.raw/.mzML）")
    ap.add_argument("--metadata", default="", help="样本 metadata CSV 路径")
    ap.add_argument("--outputspace", default=os.path.join(ROOT, "outputspace"),
                    help="输出根目录（默认 outputspace/）")
    ap.add_argument("--goal", default="独立执行：按给定方案运行确定性分析管线", help="目标描述")
    ap.add_argument("--max-retries", type=int, default=20, help="单阶段最大探索动作数（默认 20）")
    ap.add_argument("--receipt", default="", help="机器可读执行回执 JSON 路径")
    ap.add_argument("--phase", default="",
                    help="分阶段执行的阶段标识（可选，仅用于标注与产物快照）")
    ap.add_argument("--phase-attempt", type=int, default=None,
                    help="同一阶段的第几次尝试（产物快照目录，默认 1）")
    args = ap.parse_args(argv)
    if args.phase_attempt is not None:
        phase_attempt = args.phase_attempt

    requested_plan = Path(args.plan).expanduser().resolve()
    resume_root = Path(run_output_dir).expanduser().resolve() if run_output_dir else requested_plan.parent
    plan_source, resumed_from_execution_plan = _select_resume_plan(resume_root, requested_plan)

    if plan_source.suffix.lower() != ".json":
        error = "执行只接受 JSON 计划；Markdown 仅作为只读展示文件"
        print(f"❌ {error}")
        _write_receipt(args.receipt, status="invalid_plan", exit_code=2, error=error)
        return 2

    # —— 方案装载（M2：.json 直接装载 / .md 走解析器）——
    if not plan_source.is_file():
        print(f"❌ 方案文件不存在: {plan_source}")
        _write_receipt(args.receipt, status="invalid_plan", exit_code=2,
                       error=f"方案文件不存在: {plan_source}")
        return 2
    try:
        source_document = None
        plot_specs = []
        if plan_source.suffix.lower() == ".json":
            with open(plan_source, encoding="utf-8") as plan_file:
                source_document = json.load(plan_file)
        massomics_plan = is_massomics_plan(source_document)
        if massomics_plan:
            completed_steps: set[int] = set()
            resume_final = None
            if resumed_from_execution_plan:
                final_path = resume_root / "plan_final.json"
                resume_final = json.loads(final_path.read_text(encoding="utf-8")) if final_path.is_file() else None
                if resume_final is not None:
                    source_document, completed_steps = _apply_final_plan_routes(
                        source_document, resume_root, final=resume_final)
            source_document = compile_registered_plot_specs(source_document)
            plot_specs = adapt_plot_specs(source_document)
            stages = _adapt_execution_route(source_document, args.data, args.metadata)
            if resume_final is not None:
                manifest = artifact_manifest or ArtifactManifest()
                stages = _prime_completed_artifacts(stages, completed_steps, resume_final, manifest)
                artifact_manifest = manifest
        else:
            stages = parse_plan(source_document if source_document is not None else str(plan_source))
    except (ValueError, json.JSONDecodeError) as e:
        print(f"❌ 方案解析失败: {e}")
        _write_receipt(args.receipt, status="invalid_plan", exit_code=2, error=str(e))
        return 2
    if not stages and massomics_plan and completed_steps and resume_final is not None:
        from agent_b.plan_facts import _atomic_json
        _atomic_json(resume_root / "plan_execution.json", source_document)
        manifest_path = resume_root / "artifact_manifest.json"
        payload = artifact_manifest.to_dict(compact=True, root=resume_root)
        payload.setdefault("feature_views", [])
        _atomic_json(manifest_path, payload)
        if runtime_state is not None:
            runtime_state["artifact_manifest"] = artifact_manifest
        _write_receipt(args.receipt, status="completed", exit_code=0, reused_steps=sorted(completed_steps),
                       run_dir=str(resume_root), artifact_manifest_path=str(manifest_path),
                       resumed_from_execution_plan=True)
        return 0
    if not stages:
        print("❌ 方案为空，无法执行（FR-7.2）")
        _write_receipt(args.receipt, status="invalid_plan", exit_code=2, error="方案为空")
        return 2
    source_label = f"{plan_source.name}"
    if resumed_from_execution_plan:
        source_label += "（从运行目录续跑）"
    print(f"📋 方案装载成功: {len(stages)} 阶段（来源: {source_label}）")

    # —— 分阶段：从完整计划的执行阶段中选择本阶段，绝不再单独预检片段 ——
    if select_phase and args.phase:
        try:
            stages = _select_stages_by_phase(stages, args.phase, phase_hints or [])
        except PhaseMappingError as exc:
            print(f"❌ 阶段映射失败: {exc}")
            _write_receipt(args.receipt, status="phase_mapping_error", exit_code=2,
                           error=str(exc), phase_id=args.phase,
                           phase_hints=list(phase_hints or []))
            return 2
        print(f"🧩 阶段选择 {args.phase}: {len(stages)} 阶段")
        if not allow_input_conversion:
            raw_refs = _stages_referencing_raw(stages)
            if raw_refs:
                message = (
                    "续跑阶段引用了 RAW 输入，说明上游产物未解析成功；"
                    "拒绝自动补插转换/重跑预处理并覆盖既有产物。"
                    f"命中: {raw_refs[:5]}"
                )
                print(f"❌ 上游产物未解析: {message}")
                _write_receipt(args.receipt, status="upstream_input_unresolved", exit_code=2,
                               error=message, phase_id=args.phase, raw_refs=raw_refs[:20])
                return 2

    if massomics_plan and resumed_from_execution_plan:
        from agent_b.plan_facts import _atomic_json
        _atomic_json(resume_root / "plan_execution.json", source_document)

    # —— 运行目录创建 + 双路日志 + 方案存档 ——
    run_dir = str(_select_run_directory(args.outputspace, plan_source, run_output_dir))
    from plan.knowledge_service import prepare_run_knowledge
    prepare_run_knowledge(run_dir, [os.path.join(ROOT, "skills"), os.path.join(ROOT, "agent_c", "skills")])
    successful_call_callback = None
    if massomics_plan:
        from agent_b.plan_facts import initialize_final_plan, record_step_failure, record_successful_step
        initialize_final_plan(run_dir, source_document)

        def successful_call_callback(facts):
            if facts.get("invocation_key") or "expected_invocations" in facts:
                from agent_b.plan_facts import record_invocation_result
                record_invocation_result(run_dir, int(facts["step_number"]), facts,
                                         expected_invocations=facts.get("expected_invocations"))
                return
            step_number = facts.get("step_number")
            if step_number is not None:
                if facts.get("status") == "success" or not facts.get("status"):
                    record_successful_step(run_dir, int(step_number), facts)
                else:
                    record_step_failure(run_dir, int(step_number),
                        error=str(facts.get("error") or facts.get("status")),
                        tool_name=str(facts.get("tool_name") or ""),
                        parameters=facts.get("effective_parameters") or {},
                        tool_invoked=bool(facts.get("tool_invoked")),
                        scientific=facts.get("status") == "scientific_infeasible")

        plan_copy = _save_json(os.path.join(run_dir, "analysis_plan.json"),
                               _without_inline_matrices(source_document))
        adapted_copy = _save_json(os.path.join(run_dir, "adapted_plan.json"), stages)
    else:
        plan_copy = _save_plan(run_dir, stages)
        adapted_copy = ""
    log_path = os.path.join(run_dir, f"run_log_{os.path.basename(run_dir)}.txt")
    tee = Tee(log_path)
    sys.stdout = tee
    sys.stderr = tee
    print(f"🚀 独立执行开始（run_dir: {run_dir}）")
    print(f"📋 方案副本: {plan_copy}")
    if adapted_copy:
        print(f"🔌 适配后方案: {adapted_copy}")

    # Carried across staged phases in-process: reusing the same object keeps
    # previously published artifacts resolvable instead of resetting each phase.
    manifest = artifact_manifest if artifact_manifest is not None else (
        ArtifactManifest() if massomics_plan else None)
    def adapt_edited_route(final_plan):
        from copy import deepcopy

        document, _ = _apply_final_plan_routes(deepcopy(source_document), run_dir, final=final_plan)
        return _adapt_execution_route(document, args.data, args.metadata)

    step_decision_callback = _build_step_decision_callback(
        run_dir, enabled=massomics_plan,
        goal=str(source_document.get("goal") or args.goal) if isinstance(source_document, dict) else args.goal,
        constraints=list(source_document.get("constraints") or []) if isinstance(source_document, dict) else [],
        artifact_manifest=manifest, adapt_route=adapt_edited_route,
    )
    cfg = RunConfig(
        run_output_dir=run_dir,
        metadata_csv_path=args.metadata,
        max_retries=args.max_retries,
        artifact_manifest=manifest,
        isolate_steps=select_phase,
        output_attempt=phase_attempt,
        successful_call_callback=successful_call_callback,
        step_decision_callback=step_decision_callback,
    )
    unsupported_run_config: list[str] = []
    run_config_fields = getattr(type(cfg), "__dataclass_fields__", {})
    for name, value in (("initial_stage_output_dirs", list(initial_stage_output_dirs or [])),
                        ("allow_input_conversion", bool(allow_input_conversion))):
        if name in run_config_fields:
            setattr(cfg, name, value)
        else:
            unsupported_run_config.append(name)
    if unsupported_run_config:
        print(f"⚠️  当前 src.executor.RunConfig 不支持: {', '.join(unsupported_run_config)}")

    t0 = time.time()
    try:
        res = asyncio.run(execute_plan(stages, config=cfg))
    except Exception as e:  # noqa: BLE001 — CLI 顶层统一兜底
        print(f"❌ 执行异常: {e}")
        _write_receipt(args.receipt, status="execution_error", exit_code=1,
                       run_dir=run_dir, error=str(e),
                       resumed_from_execution_plan=resumed_from_execution_plan)
        sys.stdout = tee.stdout
        sys.stderr = tee.stderr
        tee.file.close()
        return 1

    if massomics_plan:
        # Persist observed non-success outcomes beside executor-owned success
        # receipts. The summary is written later, but plan_final must already
        # describe failures when a run is resumed or inspected mid-run.
        from agent_b.plan_facts import record_step_failure
        from agent_b.route_editor import mark_skipped
        for result in res.results:
            step_number = None
            for stage in stages:
                if getattr(stage, "stage", "") == result.stage:
                    step_number = getattr(stage, "extra", {}).get("massomics_step_number")
                    break
            if step_number is None:
                # Route edits create new stage labels while retaining the
                # MassOmics step number in the `stage:number:tool` form.
                match = re.search(r":(\d+):[^:]+$", str(result.stage or ""))
                if match:
                    step_number = int(match.group(1))
            if step_number is None:
                continue
            if result.status == "failed":
                current = json.loads(Path(run_dir, "plan_final.json").read_text(encoding="utf-8"))
                final_step = next((item for item in current.get("steps", [])
                                   if item.get("step_number") == int(step_number)), {})
                if final_step.get("invocations") or final_step.get("execution", {}).get("status") in {"success", "failed", "scientific_infeasible"}:
                    continue
                issues = list(result.issues or [])
                errors = (result.structured or {}).get("errors", []) if isinstance(result.structured, dict) else []
                message = "; ".join(str(item) for item in (issues + list(errors)) if str(item).strip()) or "执行失败"
                record_step_failure(run_dir, int(step_number), error=message,
                                    tool_name=str(result.tool_name or ""), scientific=False)
            elif result.status == "skipped":
                current = json.loads(Path(run_dir, "plan_final.json").read_text(encoding="utf-8"))
                final_step = next((item for item in current.get("steps", [])
                                   if item.get("step_number") == int(step_number)), None)
                # The scientific decision adapter records its own reason and
                # classification before returning. Preserve that exact fact.
                if final_step and final_step.get("invocations"):
                    continue
                if not final_step or final_step.get("execution", {}).get("status") not in {
                        "skipped", "scientific_infeasible"}:
                    mark_skipped(run_dir, int(step_number),
                                 reason=result.skip_reason or "执行层跳过")

    print(f"\n⏱️  执行耗时 {time.time() - t0:.1f}s")
    print(f"== stats == {json.dumps(res.stats, ensure_ascii=False)}")
    print(f"aborted: {res.aborted} {res.abort_reason or ''}")
    for r in res.results:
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


    summary_path = _save_summary(
        run_dir,
        res,
        stages,
        goal_description=args.goal,
        method_trace=source_document.get("method_trace") if isinstance(source_document, dict) else None,
        phase_id=args.phase,
    )
    manifest_path = ""
    if res.artifact_manifest is not None:
        manifest_payload = compact_manifest_payload(res.artifact_manifest, run_dir)
        manifest_payload.setdefault("feature_views", [])
        manifest_path = _save_json(
            os.path.join(run_dir, "artifact_manifest.json"), manifest_payload
        )
        print(f"🧭 产物清单: {manifest_path}")
    print(f"📊 运行总结: {summary_path}")
    if runtime_state is not None:
        runtime_state["artifact_manifest"] = manifest
        runtime_state["stage_output_dirs"] = list(res.stage_output_dirs or [])
        runtime_state["unsupported_run_config"] = unsupported_run_config
    execution_status = classify_execution(res)
    succeeded = sum(1 for r in res.results if r.status == "success")
    failed = sum(1 for r in res.results if r.status == "failed")
    skipped = sum(1 for r in res.results if r.status == "skipped")
    receipt_stats = {**res.stats, "success": succeeded, "failed": failed, "skipped": skipped}
    print(f"🚀 独立执行完成（run_dir: {run_dir}）")
    print(f"🏁 执行状态: {execution_status}（成功 {succeeded} / 失败 {failed} / 跳过 {skipped}）")
    if res.aborted:
        print(f"   中止原因: {res.abort_reason or '(未记录)'}")
    exit_code = 0 if execution_status == "completed" else 3
    summary_payload = json.loads(open(summary_path, encoding="utf-8").read())
    summary_payload["execution_status"] = execution_status
    with open(summary_path, "w", encoding="utf-8") as summary_file:
        json.dump(summary_payload, summary_file, ensure_ascii=False, indent=2)
    _write_receipt(
        args.receipt,
        status=execution_status,
        exit_code=exit_code,
        run_dir=run_dir,
        summary_path=summary_path,
        artifact_manifest_path=manifest_path,
        plot_specs_count=len(plot_specs),
        stats=receipt_stats,
        phase_id=args.phase,
        phase_attempt=phase_attempt,
        stage_output_dirs=list(res.stage_output_dirs or []),
        unsupported_run_config=unsupported_run_config,
        resumed_from_execution_plan=resumed_from_execution_plan,
    )
    if args.phase:
        snapshots = _snapshot_phase_artifacts(run_dir, args.phase, phase_attempt)
        if snapshots:
            print(f"🧾 阶段快照({args.phase}#{phase_attempt}): {len(snapshots)} 个文件")
    sys.stdout = tee.stdout
    sys.stderr = tee.stderr
    tee.file.close()
    return exit_code


def run_execution(
    *,
    plan_path: str,
    data_path: str,
    metadata_path: str = "",
    outputspace: str = "",
    goal: str = "Execute a validated analysis plan",
    max_retries: int = 3,
    run_output_dir: str = "",
    phase_id: str = "",
    phase_attempt: int = 1,
    phase_hints=None,
    select_phase: bool = False,
    artifact_manifest=None,
    initial_stage_output_dirs=None,
    allow_input_conversion: bool = True,
) -> dict:
    """Run the existing CLI core in-process and return its machine-readable receipt.

    Optional args are source-compatible with the one-shot path. Staged callers
    additionally pass ``select_phase``/``phase_hints`` (execute one phase of a
    full-plan preflight), the live ``artifact_manifest`` and the accumulated
    ``initial_stage_output_dirs`` (carry completed upstream state forward).
    """
    output_root = os.path.abspath(outputspace or os.path.join(ROOT, "outputspace"))
    run_dir = (existing_run_directory(output_root, run_output_dir)
               if run_output_dir else create_run_directory(output_root))
    receipt_path = str(run_dir / "execution_receipt.json")
    argv = [
        "--plan", plan_path,
        "--data", data_path,
        "--outputspace", output_root,
        "--goal", goal,
        "--max-retries", str(max_retries),
        "--receipt", receipt_path,
    ]
    if metadata_path:
        argv.extend(["--metadata", metadata_path])
    if phase_id:
        argv.extend(["--phase", phase_id])
    if phase_attempt and phase_attempt != 1:
        argv.extend(["--phase-attempt", str(phase_attempt)])
    runtime_state: dict = {}
    exit_code = main(argv, run_output_dir=str(run_dir), runtime_state=runtime_state,
                     artifact_manifest=artifact_manifest,
                     initial_stage_output_dirs=initial_stage_output_dirs,
                     allow_input_conversion=allow_input_conversion,
                     select_phase=select_phase, phase_hints=phase_hints,
                     phase_attempt=phase_attempt)
    if not os.path.isfile(receipt_path):
        return {"status": "execution_error", "exit_code": exit_code,
                "error": "missing execution receipt"}
    with open(receipt_path, encoding="utf-8") as receipt_file:
        outcome = json.load(receipt_file)
    outcome["exit_code"] = exit_code
    outcome["receipt_path"] = receipt_path
    outcome["stage_output_dirs"] = runtime_state.get(
        "stage_output_dirs", list(initial_stage_output_dirs or []))
    if runtime_state.get("artifact_manifest") is not None:
        # Live object handed to the next phase; not part of the JSON receipt.
        outcome["artifact_manifest_object"] = runtime_state["artifact_manifest"]
    if runtime_state.get("unsupported_run_config"):
        outcome["unsupported_run_config"] = runtime_state["unsupported_run_config"]
    return outcome


def execute_phase(
    *,
    plan_path: str,
    data_path: str,
    metadata_path: str = "",
    outputspace: str = "",
    goal: str = "Execute one staged analysis phase",
    max_retries: int = 3,
    run_output_dir: str = "",
    phase_id: str = "",
    phase_attempt: int = 1,
    phase_hints=None,
    select_phase: bool = False,
    artifact_manifest=None,
    initial_stage_output_dirs=None,
    allow_input_conversion: bool = True,
) -> dict:
    """Execute one staged phase from a full-plan preflight into an existing run dir.

    Runs the selected phase's stages with the same ``execute_plan`` core as the
    one-shot path, carries the live manifest and accumulated stage output dirs
    forward, and stores the attempt's plan/summary/manifest/receipt/log under
    ``phase_attempts/<phase>/attempt_<n>/`` so later phases never overwrite
    earlier evidence.
    """
    outcome = run_execution(
        plan_path=plan_path,
        data_path=data_path,
        metadata_path=metadata_path,
        outputspace=outputspace,
        goal=goal,
        max_retries=max_retries,
        run_output_dir=run_output_dir,
        phase_id=phase_id,
        phase_attempt=phase_attempt,
        phase_hints=phase_hints,
        select_phase=select_phase,
        artifact_manifest=artifact_manifest,
        initial_stage_output_dirs=initial_stage_output_dirs,
        allow_input_conversion=allow_input_conversion,
    )
    outcome["phase_id"] = phase_id
    outcome["phase_attempt"] = phase_attempt
    return outcome


if __name__ == "__main__":
    sys.exit(main())
