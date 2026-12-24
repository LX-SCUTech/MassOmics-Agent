"""网页 A 规划与 B 执行。会话入口负责在开始规划前撤销旧确认。"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import AsyncIterator, Awaitable, Callable, Optional

from src.platform_utils import normalize_display_path
from web_frontend.backend.agent_jobs import is_cancelled, run_bound_executor
from web_frontend.backend.session_storage import analysis_workspace
from web_frontend.backend.web_llm import WebLLMClient


def build_session_paths(
    session_id: str,
    project_root: Path,
    storage_slug: Optional[str] = None,
) -> dict[str, str]:
    slug = storage_slug or session_id
    upload_path, base_path = analysis_workspace(project_root, slug)
    return {
        "upload": normalize_display_path(upload_path),
        "outputspace": normalize_display_path(base_path),
    }


_PLAN_REVIEW_FOOTER = (
    "\n\n---\n\n"
    "请审阅上述计划后回复 **确认计划**；修改意见将重新规划。未确认前不会执行。\n"
)


def _plan_preview_for_chat(preview: str) -> str:
    """计划正文后附审阅提示；若文末已有「确认计划」则不再重复。"""
    body = (preview or "").rstrip()
    if not body:
        return _PLAN_REVIEW_FOOTER
    if "确认计划" in body[-1200:]:
        return body + "\n"
    return body + _PLAN_REVIEW_FOOTER


def _plan_with_supplement(plan, paths, material):
    """Keep the worker's temporary knowledge private through cancellation or failure."""
    from contextlib import ExitStack
    from tempfile import TemporaryDirectory
    from plan.knowledge_service import (
        INDEX_FILE, ReferenceInput, copy_run_knowledge, read_evidence, read_skill_index,
    )

    output = Path(paths["outputspace"])
    index = output / INDEX_FILE
    with ExitStack() as cleanup:
        try:
            stage = Path(cleanup.enter_context(TemporaryDirectory(prefix="moa-review-")))
            previous = index.read_bytes() if index.exists() else None
            copy_run_knowledge(output, stage)
            known = {row["chunk_id"] for row in read_evidence(stage)}
        except (ValueError, OSError, TypeError) as exc:
            document, knowledge = plan(paths, ReferenceInput(""))
            knowledge["warnings"].append(f"无法核对原有文献，已保留原记录并跳过补充资料（{type(exc).__name__}）")
            return document, knowledge, None
        document, knowledge = plan({**paths, "outputspace": str(stage)}, material)
        if not knowledge.get("run_skill_index"):
            return document, knowledge, None
        knowledge["run_skill_index"] = str(index)
        try:
            added = [row for row in read_evidence(stage) if row["chunk_id"] not in known]
            pending = previous, read_skill_index(stage), added
        except (ValueError, OSError, TypeError) as exc:
            knowledge["warnings"].append(f"补充文献核对失败，保留原索引（{type(exc).__name__}）")
            pending = None
        return document, knowledge, pending


async def stream_agent_pipeline(
    *, user_message: str, session_id: str, storage_slug: Optional[str] = None,
    project_root: Path, model: Optional[str] = None,
    temperature: float = 0.0, llm_api_key: Optional[str] = None, llm_base_url: Optional[str] = None,
    cancel_event: Optional[asyncio.Event] = None,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
    mode: str = "full",
    is_plan_review: bool = False, resume_attempt: str | None = None,
    goal: str | None = None, data_description: str = "",
    references: str = "", reference_ids: list[str] | None = None,
) -> AsyncIterator[dict]:
    from web_frontend.backend.agent_a.massomics_planner import (
        WebPlanningAudit, run_massomics_planning, save_massomics_plan_files,
    )
    from web_frontend.backend.agent_b.massomics_executor import stream_massomics_b_execution
    from web_frontend.backend.plan_lock import validate_plan_lock

    async def should_stop():
        return is_cancelled(cancel_event) or (is_disconnected is not None and await is_disconnected())

    if await should_stop():
        yield {"cancelled": True}
        return
    if mode == "execute":
        try:
            upload, output = await asyncio.to_thread(analysis_workspace, project_root, storage_slug or session_id)
            paths = {"upload": str(upload), "outputspace": str(output)}
            locked_path, document = validate_plan_lock(output)
        except ValueError as error:
            yield {"error": str(error)}
            return
        async for event in stream_massomics_b_execution(paths=paths, session_id=session_id,
            plan_path=locked_path, goal_text=document["goal"],
            resume_attempt=resume_attempt,
            cancel_event=cancel_event, should_stop=should_stop):
            yield event
        return

    paths = build_session_paths(session_id, project_root, storage_slug=storage_slug)
    output = Path(paths["outputspace"])
    audit = WebPlanningAudit()
    try:
        prior_plan = None
        if is_plan_review:
            _, prior_plan = validate_plan_lock(paths["outputspace"], require_confirmed=False)
        # 上传阶段已准备样本表，规划只读取本次输入，不再改写已确认的分组。
        llm = WebLLMClient(model=model, api_key=llm_api_key, base_url=llm_base_url)
        yield {"delta": "正在生成分析计划，请在生成后确认。\n"}
        from web_frontend.backend.reference_files import session_references
        material, warnings = session_references(Path(paths["outputspace"]), references, reference_ids or [])
        for warning in warnings:
            yield {"delta": warning + "\n"}

        def plan(planning_paths, sources):
            return run_massomics_planning(user_message=user_message if is_plan_review else goal or user_message,
                goal=goal or user_message,
                data_description=data_description, references=sources,
                paths=planning_paths, llm_client=llm, temperature=temperature,
                prior_plan=prior_plan, audit=audit)

        def prepare():
            if is_plan_review and (material.files or material.notes):
                return _plan_with_supplement(plan, paths, material)
            return (*plan(paths, material), None)

        cancelled, result = await run_bound_executor(
            prepare,
            session_id=session_id, cancel_event=cancel_event, should_stop=should_stop)
        if cancelled or await should_stop():
            yield {"cancelled": True}
            return
        audit.phase = "finalization"
        document, knowledge, pending = result
        if not document.get("steps"):
            raise ValueError("规划没有返回分析步骤")
        notes = list(knowledge.get("warnings", []))
        notes.extend(item["note"] for item in document.get("method_trace", {}).get("planning_warnings", [])
                     if item.get("type") in {"reference_warning", "knowledge_degraded"} and item.get("note"))
        _json_path, markdown_path = save_massomics_plan_files(
            output, document, knowledge_context=knowledge, warnings=notes)
        if pending is not None:
            from plan.knowledge_service import publish_knowledge_revision
            try:
                publish_knowledge_revision(output, *pending)
            except (OSError, ValueError, TypeError) as exc:
                notes.append(f"补充文献未完整登记，原索引保留（{type(exc).__name__}）")
        for note in dict.fromkeys(notes):
            if note not in warnings:
                yield {"delta": note + "\n"}
        yield {"delta": _plan_preview_for_chat(markdown_path.read_text(encoding="utf-8"))}
        yield {"plan_ready": True, "n_steps": len(document["steps"])}
    except Exception as error:
        yield {"error": audit.failure_message(output, error)}
