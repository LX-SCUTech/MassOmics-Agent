"""Web Agent A 生成供用户确认的分析计划，保存计划版本及知识策略。"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from src.run_directories import BEIJING, TIMESTAMP_FORMAT


class MassOmicsPlannerError(RuntimeError):
    """MassOmics 规划失败。"""


@dataclass
class WebPlanningAudit:
    """Keep the request's planner local until the caller checks cancellation."""
    phase: str = "initialization"
    planner: Any = None

    def failure_message(self, output_dir, error):
        from plan.planning_diagnostics import record_planning_failure

        if isinstance(error, MassOmicsPlannerError) and error.__cause__ is not None:
            error = error.__cause__
        root = Path(output_dir) / "planning_failures"
        details, saved, save_error = record_planning_failure(
            root, error, phase=self.phase, planner=self.planner)
        first = next(iter(details["violations"]), {})
        note = first.get("note") or first.get("type") or type(error).__name__
        if isinstance(error, OSError):
            note = error.strerror or type(error).__name__
        count = f"，尝试 {details['attempts']} 次" if details["attempts"] else ""
        message = f"规划失败（{details['phase']}{count}）：{str(note)[:300]}"
        if save_error:
            logging.getLogger(__name__).error("规划诊断保存失败 %s", save_error)
            return message + "。诊断保存失败。"
        return message + f"。诊断目录 {root.name}/{saved['planning_failure']['run_id']}"


def _completion_adapter(llm_client, *, temperature=0.0):
    """Create Agent A's role-aware adapter while keeping WebLLMClient the transport owner."""
    default_temperature = temperature
    def completion(messages, *, max_tokens=None, temperature=None, model=None, role=None):
        selected_role = role or "core_planner"
        if not model or max_tokens is None:
            import config as cfg
            settings = cfg.planning_role_config(selected_role)
            model = model or settings["model"]
            if max_tokens is None:
                max_tokens = settings["max_tokens"]
        return llm_client.think_complete(
            messages,
            temperature=temperature if temperature is not None else default_temperature,
            max_tokens=max_tokens,
            return_metadata=True,
            model=model,
            role=selected_role,
            response_format={"type": "json_object"},
        )
    return completion


def save_knowledge_policy(output_dir: Path, *, knowledge_context: dict[str, Any] | None = None) -> Path:
    from plan.knowledge_service import write_knowledge_context

    if knowledge_context is None:
        from config import knowledge_context as current_context
        knowledge_context = current_context()
    return write_knowledge_context(output_dir, knowledge_context)


def run_massomics_planning(
    *,
    user_message: str,
    goal: str,
    paths: dict[str, str],
    llm_client: Any,
    temperature: float = 0.0,
    data_description: str = "", references=None,
    prior_plan: dict[str, Any] | None = None,
    audit: WebPlanningAudit | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """返回共享规划器的正式计划和本次运行的知识快照。"""
    from plan import validate_tools
    from plan.inspect_data import inspect_planning_inputs, planning_input_facts
    from plan.knowledge import prepare_planning_knowledge, planning_knowledge_snapshot
    from plan.knowledge_service import ReferenceInput
    from plan.planner import Planner
    from plan.schema import PlanDocument, UserFigureIntentSource, resolve_analysis_context
    from web_frontend.backend.session_metadata import metadata_candidates, uploaded_metadata

    upload = paths.get("upload") or paths.get("inputspace")
    if not upload or not str(upload).strip() or not Path(upload).is_dir():
        raise MassOmicsPlannerError("缺少有效的会话输入目录")
    if not paths.get("outputspace") or not str(paths["outputspace"]).strip():
        raise MassOmicsPlannerError("缺少会话输出目录")

    prior = PlanDocument.model_validate(prior_plan) if prior_plan is not None else None
    # Web text never grants permission to open a server path.
    if not isinstance(references, ReferenceInput):
        references = ReferenceInput(references or "")
    if prior is None:
        goal_text = (goal or user_message).strip()
        analysis_context = resolve_analysis_context(
            os.environ.get("MOA_ANALYSIS_CONTEXT"), user_text=f"{goal_text}\n{data_description}")
    else:
        goal_text = prior.goal
        data_description = prior.method_trace.user_constraints
        analysis_context = prior.analysis_context
        if not references.notes.strip() and not references.files:
            references = None

    inspected = inspect_planning_inputs(upload, uploaded_metadata(upload), goal=goal_text,
        user_description=data_description, recursive=True, metadata_sources=metadata_candidates(upload).values())
    kb, memory, resources, warnings = prepare_planning_knowledge(
        paths["outputspace"], analysis_context, references, append_references=prior is not None)
    planner = Planner(kb, memory=memory, completion=_completion_adapter(llm_client, temperature=temperature),
                      analysis_context=analysis_context)
    if audit is not None:
        audit.planner = planner
        audit.phase = "generation" if prior is None else "review"
    try:
        if prior is None:
            doc, _ = validate_tools.plan_with_tool_check(
                planner, kb, goal_text, upload, planning_input_facts(inspected), references=references,
                data_inspect=inspected["report"], data_profile=inspected["overall"],
                user_description=data_description,
            )
            doc.user_figure_intent = UserFigureIntentSource.initial(user_message or goal_text, data_description)
        else:
            doc = planner.revise(prior, user_message, data_profile=inspected["overall"], references=references)
        from web_frontend.backend.workflow import volcano_request
        if volcano_request(user_message) == "refilter" and user_message not in doc.constraints:
            # Preserve the exact request for review and B, without deriving tool parameters.
            doc.constraints.append(user_message)
        if audit is not None:
            audit.phase = "finalization"
        plan_dict = doc.model_dump(mode="json")
    except (RuntimeError, ValueError) as exc:
        raise MassOmicsPlannerError(f"MassOmics 规划或契约校验失败: {exc}") from exc

    return plan_dict, planning_knowledge_snapshot(kb, memory, resources, warnings)


def save_massomics_plan_files(
    output_dir: Path,
    plan_doc: dict[str, Any],
    *,
    knowledge_context: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
) -> tuple[Path, Path]:
    """同一份候选生成版本文件和网页预览，最后发布未确认的索引。"""
    from plan.schema import PlanDocument
    from web_frontend.backend.plan_lock import register_plan_candidate

    doc = PlanDocument.model_validate(plan_doc)
    markdown = doc.to_markdown()
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(BEIJING).strftime(TIMESTAMP_FORMAT)
    json_path = output_dir / f"plan_{ts}.json"
    md_path = output_dir / f"plan_{ts}.md"
    with json_path.open("x", encoding="utf-8") as stream:
        stream.write(doc.to_json())
    with md_path.open("x", encoding="utf-8") as stream:
        stream.write(markdown)
    register_plan_candidate(output_dir, json_path, markdown=markdown)
    try:
        save_knowledge_policy(output_dir, knowledge_context=knowledge_context)
    except (OSError, ValueError, TypeError) as exc:
        note = f"知识配置保存失败（{type(exc).__name__}）"
        logging.getLogger(__name__).warning(note)
        if warnings is not None:
            warnings.append(note)
    return json_path, md_path
