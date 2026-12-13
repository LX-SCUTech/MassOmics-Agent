"""MassOmics-Agent 规划适配层：供 Web Agent A 调用。

在 WEB_AGENT_A_BACKEND=massomics 时：
1. 加载 MassOmics KnowledgeBase + 数据探测
2. 用 MassOmics Planner 系统提示 + Web LLM 生成 PlanDocument
3. 写入 plan_<timestamp>.json/.md 供 Agent B（MassOmics-Agent-B）与 Agent C 读取
4. 同步写出 analysis_plan.md 供网页评审；并映射为 local B 可执行任务（WEB_AGENT_B_BACKEND=local 时使用）

知识策略默认 ``generic_only``（与 CLI 一致），历史记忆隔离，并把策略写入
``knowledge_policy.json`` 供 C 读取。分阶段计划由 ``run_staged_massomics_plan`` 交给
共享 ``ActAgent`` 执行：B 产出科学诊断后 A 自动重规划，无需中间用户确认。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from web_frontend.backend.agent_backends import massomics_available, massomics_root

DEFAULT_KNOWLEDGE_POLICY = "generic_only"
KNOWLEDGE_POLICY_ENV = "MOA_KNOWLEDGE_POLICY"


class MassOmicsPlannerError(RuntimeError):
    """MassOmics 规划失败。"""


def normalize_knowledge_policy(value: Any) -> str:
    """Normalize a policy name with the shared retrieval rules when available."""
    try:
        from plan.retrieval import normalize_knowledge_policy as shared_normalize
    except Exception:  # pragma: no cover - only when the planner package is absent
        text = str(value if value is not None else "").strip().casefold()
        return DEFAULT_KNOWLEDGE_POLICY if text == DEFAULT_KNOWLEDGE_POLICY else "legacy"
    return shared_normalize(value)


def web_knowledge_policy() -> str:
    """Active Web knowledge policy; same default (generic-only) as the CLI."""
    raw = (os.environ.get(KNOWLEDGE_POLICY_ENV) or "").strip()
    if not raw:
        return DEFAULT_KNOWLEDGE_POLICY
    return normalize_knowledge_policy(raw)


def knowledge_policy_is_generic_only(policy: str | None = None) -> bool:
    active = web_knowledge_policy() if policy is None else normalize_knowledge_policy(policy)
    return active == DEFAULT_KNOWLEDGE_POLICY


def _join_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item).strip() for item in value if str(item).strip())
    return str(value)


def coerce_plan_document(raw: dict[str, Any]) -> dict[str, Any]:
    """把 LLM 偶尔写成 list 的路径字段收成 cyh PlanDocument 需要的字符串。"""
    out = dict(raw)
    out["goal"] = _join_str(out.get("goal"))
    steps_out: list[dict[str, Any]] = []
    for index, step in enumerate(out.get("steps") or []):
        if not isinstance(step, dict):
            continue
        tools = step.get("tools") or []
        if isinstance(tools, str):
            tools = [part.strip() for part in tools.split(",") if part.strip()]
        elif not isinstance(tools, list):
            tools = [str(tools)]
        steps_out.append(
            {
                **step,
                "step_number": int(step.get("step_number") or index + 1),
                "description": _join_str(step.get("description") or step.get("task")),
                "input_filename": step.get("input_filename") or "",
                "output_filename": step.get("output_filename") or "",
                "expected_output": _join_str(step.get("expected_output")),
                "tools": [str(item).strip() for item in tools if str(item).strip()],
            }
        )
    out["steps"] = steps_out
    return out


def _ensure_massomics_path(root: Path) -> None:
    s = str(root)
    if s not in sys.path:
        sys.path.insert(0, s)


def _load_knowledge_base(root: Path, *, knowledge_policy: str | None = None,
                         analysis_context: str = "expert",
                         knowledge_context: dict[str, Any] | None = None):
    _ensure_massomics_path(root)
    from plan.knowledge import KnowledgeBase
    import config as cfg

    policy = (web_knowledge_policy() if knowledge_policy is None
              else normalize_knowledge_policy(knowledge_policy))
    context = dict(knowledge_context) if knowledge_context is not None else cfg.knowledge_context(policy, analysis_context=analysis_context)
    policy = context["knowledge_policy"]
    kb_json = Path(cfg.KB_PATH)
    if not kb_json.is_file():
        raise MassOmicsPlannerError(f"缺少 MassOmics workflows.json: {kb_json}")
    chroma = Path(cfg.CHROMA_PATH)
    skills = root / "skills"
    collections = {
        "application": "lit_app",
        "workflow": "lit_wf",
        "param_kb": "param_kb",
    }
    kb = KnowledgeBase(
        str(kb_json),
        chroma_path=str(chroma) if chroma.is_dir() else None,
        collections=collections,
        skills_dir=str(skills) if skills.is_dir() else None,
        curated_chroma_path=cfg.prepare_knowledge_index(context["curated_chroma_path"]),
        tool_catalog_path=cfg.MOA_TOOL_CATALOG_PATH,
        knowledge_policy=policy,
        source_review_manifest=context["source_review_manifest"],
    )
    kb.knowledge_context = context
    return kb


def _load_memory(knowledge_policy: str | None = None):
    """Web memory isolation must match the CLI's generic-only behaviour."""
    from plan.memory import Memory

    policy = web_knowledge_policy() if knowledge_policy is None else knowledge_policy
    return Memory(isolated=knowledge_policy_is_generic_only(policy))


def _knowledge_audit_snapshot(kb):
    """Return admitted skill IDs and citation-only retrieval audit metadata."""
    try:
        allowed_skills = sorted({str(name) for name in kb.available_skills() if str(name)})
    except (AttributeError, TypeError, ValueError):
        allowed_skills = []
    retrieval_audit = []
    for row in getattr(kb, "retrieval_audit", []) or []:
        if not isinstance(row, dict):
            continue
        sources = []
        for source in row.get("sources", []) or []:
            if not isinstance(source, dict):
                continue
            sources.append({key: source[key] for key in (
                "source_id", "source_path", "chunk_id", "source_type", "evidence_kind", "content_hash"
            ) if key in source})
        retrieval_audit.append({key: row[key] for key in ("knowledge_policy", "purpose") if key in row}
                               | {"sources": sources})
    return {"allowed_skills": allowed_skills, "retrieval_audit": retrieval_audit}


def _completion_adapter(llm_client, *, temperature=0.0):
    """Create Agent A's role-aware adapter while keeping WebLLMClient the transport owner."""
    default_temperature = temperature
    def completion(messages, *, max_tokens=None, temperature=None, model=None, role=None):
        import config as cfg
        selected_role = role or "core_planner"
        settings = cfg.planning_role_config(selected_role)
        return llm_client.think_complete(
            messages,
            temperature=temperature if temperature is not None else default_temperature,
            max_tokens=settings["max_tokens"] if max_tokens is None else max_tokens,
            return_metadata=True,
            model=model or settings["model"],
            role=selected_role,
            response_format={"type": "json_object"},
        )
    return completion


def save_knowledge_policy(
    output_dir: Path,
    *,
    knowledge_policy: str | None = None,
    memory_isolated: bool | None = None,
    knowledge_context: dict[str, Any] | None = None,
    kb: Any = None,
    allowed_skills: list[str] | None = None,
    retrieval_audit: list[dict[str, Any]] | None = None,
    analysis_context: str = "expert",
) -> Path:
    """Record the active policy for Agent C and the Web review UI."""
    policy = (web_knowledge_policy() if knowledge_policy is None
              else normalize_knowledge_policy(knowledge_policy))
    import config as cfg
    context = knowledge_context or cfg.knowledge_context(policy, analysis_context=analysis_context)
    context = dict(context)
    snapshot = _knowledge_audit_snapshot(kb) if kb is not None else {}
    if allowed_skills is not None:
        snapshot["allowed_skills"] = sorted({str(name) for name in allowed_skills if str(name)})
    if retrieval_audit is not None:
        snapshot["retrieval_audit"] = retrieval_audit
    # Older call sites already pass the plan result's context. Preserve its
    # knowledge audit fields when serializing that same task record.
    for key in ("allowed_skills", "retrieval_audit"):
        if key in context and key not in snapshot:
            snapshot[key] = context[key]
    context.update(snapshot)
    policy = context["knowledge_policy"]
    isolated = (knowledge_policy_is_generic_only(policy) if memory_isolated is None
                else bool(memory_isolated))
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "knowledge_policy.json"
    path.write_text(
        json.dumps({**context, "knowledge_policy": policy, "memory_isolated": isolated},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path


def _inspect_data(upload_dir: str, goal: str) -> str:
    try:
        from plan.inspect_data import detect, recommend, render
    except ImportError as exc:
        raise RuntimeError(f"数据探测模块不可用: {exc}") from exc
    path = Path(upload_dir)
    if not path.is_dir():
        return ""
    try:
        files, overall = detect(str(path), recursive=True)
        steps = recommend(overall, goal, files)
        return render(files, overall, steps)
    except Exception as exc:
        raise RuntimeError(f"数据探测失败: {exc}") from exc


def _metadata_design(upload_dir: str) -> tuple[str, dict]:
    from agent_b.artifact_bridge import inspect_metadata_csv, inspect_metadata_design

    path = Path(upload_dir)
    roots = [path, path / "raw", path / "metadata", path.parent / "metadata"]
    candidates = [path / "metadata.csv", path.parent / "metadata.csv"]
    for root in roots:
        if root.is_dir():
            candidates.extend(sorted(root.glob("*.csv")))
    matches = {}
    for candidate in candidates:
        if not candidate.is_file():
            continue
        design = inspect_metadata_design(str(candidate))
        if "biological_groups" in design:
            matches[str(candidate.resolve())] = (inspect_metadata_csv(str(candidate)), design)
    if len(matches) > 1:
        raise ValueError("Multiple metadata CSVs found; select one explicit input scope")
    return next(iter(matches.values()), ("", {}))


def _inspect_metadata(upload_dir: str) -> str:
    return _metadata_design(upload_dir)[0]


def _planner_system_prompt() -> str:
    _ensure_massomics_path(massomics_root())
    from plan.planner import Planner

    return Planner.SYSTEM_PROMPT


def run_massomics_planning(
    *,
    user_message: str,
    goal: str,
    data_list: str,
    paths: dict[str, str],
    registered_tools: list[str],
    llm_client: Any,
    temperature: float = 0.0,
    project_root: Path | None = None,
    skill_context: str | None = None,
    prior_plan: dict[str, Any] | None = None,
) -> tuple[list[str], dict[str, Any], dict[str, Any]]:
    """执行 MassOmics 风格规划。

    Returns:
        tasks: Web B 可执行步骤（Use <tool> to ...）
        plan_doc: PlanDocument dict
        meta: 状态信息（skills/chroma/inspect 等）
    """
    root = massomics_root(project_root)
    if not massomics_available(project_root):
        raise MassOmicsPlannerError(f"MassOmics 规划模块不可用: {root}")

    from plan.schema import resolve_analysis_context
    analysis_context = resolve_analysis_context(
        os.environ.get("MOA_ANALYSIS_CONTEXT"), user_text=f"{goal}\n{user_message}")
    knowledge_policy = web_knowledge_policy()
    kb = _load_knowledge_base(root, knowledge_policy=knowledge_policy, analysis_context=analysis_context)
    memory = _load_memory(knowledge_policy)
    upload = paths.get("upload") or paths.get("inputspace") or "."
    goal_text = (goal or user_message or "").strip()
    inspect_txt = _inspect_data(upload, goal_text)
    meta_txt, metadata_design = _metadata_design(upload)
    from plan import validate_tools
    from plan.planner import Planner

    # Web auto-matched application snippets lack an exact reviewed source identity.
    # Generic tasks consume SkillLibrary admission instead of trusting this prose.
    skill_txt = "" if knowledge_policy == "generic_only" else (skill_context or "").strip()
    # Reuse CLI's generation, evidence revision and tool/data contract validation.
    # Only the model transport belongs to Web.
    completion = _completion_adapter(llm_client, temperature=temperature)

    planner = Planner(kb, memory=memory, completion=completion, analysis_context=analysis_context)
    data_profile = None
    try:
        from plan.inspect_data import build_report
        data_profile = build_report(upload, goal=goal_text, recursive=True)["overall"]
    except (OSError, ValueError):
        pass
    data_profile = {**(data_profile or {}),
                    "biological_groups": list(metadata_design.get("biological_groups", {})),
                    "control_groups": metadata_design.get("control_groups", [])}
    from plan.schema import UserFigureIntentSource

    # 原始用户消息单独传递，与 data_list/metadata 事实分开，来源边界由共享 Planner 构建。
    user_text = (user_message or goal_text or "").strip()
    description = "[数据文件事实，非用户要求]\n" + data_list + "\n[metadata事实，非用户要求]\n" + meta_txt
    references = (
        "用户提供的方法 Skill，仅作方法参考；用户目标、真实数据与已注册工具契约优先。\n" + skill_txt
        if skill_txt else ""
    )
    try:
        doc, tool_report = validate_tools.plan_with_tool_check(
            planner, str(root / "data" / "kb" / "workflows.json"),
            goal_text, upload, description, references=references,
            data_inspect=inspect_txt, data_profile=data_profile,
            user_description=user_text,
        )
        doc.user_figure_intent = [
            UserFigureIntentSource.model_validate(record)
            for record in (prior_plan or {}).get("user_figure_intent", [])
        ]
        if user_message:
            source = "plan_review" if prior_plan is not None else "initial_prompt"
            doc.user_figure_intent.append(UserFigureIntentSource(source=source, text=user_message))
        if prior_plan is not None:
            doc.plan_version = int(prior_plan.get("plan_version", 1)) + 1
        plan_dict = json.loads(doc.to_json())
    except (RuntimeError, ValueError) as exc:
        raise MassOmicsPlannerError(f"MassOmics 规划或契约校验失败: {exc}") from exc

    tasks = [str(step.get("description") or step.get("purpose") or "Analysis step")
             for step in plan_dict.get("steps", [])]

    knowledge_audit = _knowledge_audit_snapshot(kb)
    kb.knowledge_context = {**dict(getattr(kb, "knowledge_context", {}) or {}), **knowledge_audit}
    meta = {
        "backend": "massomics",
        "knowledge_context": kb.knowledge_context,
        "knowledge_policy": knowledge_policy,
        "memory_isolated": bool(memory.isolated),
        "rag_status": kb.rag_status(),
        "tool_validation": tool_report,
        "massomics_root": str(root),
        "matched_skills": kb.available_skills()[:8] if hasattr(kb, "available_skills") else [],
        "has_literature_rag": kb.has_literature() if hasattr(kb, "has_literature") else False,
        "data_inspect": bool(inspect_txt.strip()),
        "n_steps": len(plan_dict.get("steps") or []),
        "n_tasks_mapped": len(tasks),
        "injected_skill": bool(skill_txt),
    }
    return tasks, plan_dict, meta


def build_massomics_planner(
    *,
    llm_client: Any = None,
    temperature: float = 0.0,
    project_root: Path | None = None,
    analysis_context: str | None = None,
    knowledge_context: dict[str, Any] | None = None,
):
    """Build the shared Planner used by Web: generic-only KB + isolated Memory.

    Returns ``(planner, kb, memory, policy, root)``. ``completion`` is wired to the
    Web LLM transport when supplied; otherwise the shared default transport is used.
    """
    root = massomics_root(project_root)
    if not massomics_available(project_root):
        raise MassOmicsPlannerError(f"MassOmics 规划模块不可用: {root}")
    _ensure_massomics_path(root)
    from plan.schema import resolve_analysis_context
    analysis_context = resolve_analysis_context(analysis_context or os.environ.get("MOA_ANALYSIS_CONTEXT"))
    policy = knowledge_context["knowledge_policy"] if knowledge_context is not None else web_knowledge_policy()
    kb = _load_knowledge_base(root, knowledge_policy=policy, analysis_context=analysis_context,
                              knowledge_context=knowledge_context)
    memory = _load_memory(policy)
    from plan.planner import Planner

    completion = None
    if llm_client is not None:
        completion = _completion_adapter(llm_client, temperature=temperature)

    planner = Planner(kb, memory=memory, completion=completion, analysis_context=analysis_context)
    return planner, kb, memory, policy, root


def run_staged_massomics_plan(
    *,
    plan_doc: dict[str, Any],
    plan_path: str | Path,
    data_path: str | Path,
    metadata_path: str = "",
    data_description: str = "",
    outputspace: str | Path,
    run_output_dir: str = "",
    llm_client: Any = None,
    temperature: float = 0.0,
    project_root: Path | None = None,
    data_profile: dict | None = None,
) -> dict[str, Any]:
    """Execute a staged plan with the shared ``ActAgent`` and no middle prompts.

    This is the Web counterpart of ``agent_a.main``'s staged path: Agent A replans
    autonomously from B's ``scientific_diagnostic.json``; the user accepts the plan
    once and is never asked to approve intermediate tool/parameter decisions.
    """
    from plan.schema import PlanDocument

    plan = plan_doc if isinstance(plan_doc, PlanDocument) else PlanDocument(**dict(plan_doc))
    if not plan.is_staged():
        raise MassOmicsPlannerError(
            "run_staged_massomics_plan 只接受带 phase 的分阶段计划；旧计划请走一次性执行入口"
        )
    _ensure_massomics_path(massomics_root(project_root))
    from act_agent import ActAgent

    import config as cfg
    record_root = Path(run_output_dir) if run_output_dir else Path(plan_path).parent
    if not (record_root / "knowledge_policy.json").is_file():
        record_root = Path(plan_path).parent
    task_context = cfg.read_run_knowledge_context(record_root)
    planner, _kb, memory, policy, _root = build_massomics_planner(
        llm_client=llm_client, temperature=temperature, project_root=project_root,
        analysis_context=plan.analysis_context, knowledge_context=task_context,
    )
    # Resume the program-held task context; a new Web planner must not turn a
    # blind staged task into an expert reference-reading task during replanning.
    planner.analysis_context = plan.analysis_context
    planner._context_override = plan.analysis_context
    agent = ActAgent(
        plan,
        plan_path=str(plan_path),
        data_path=str(data_path),
        metadata_path=str(metadata_path or ""),
        data_description=str(data_description or ""),
        outputspace=str(Path(run_output_dir).resolve().parent if run_output_dir else outputspace),
        run_output_dir=str(run_output_dir or ""),
        planner=planner,
        data_profile=data_profile,
    )
    outcome = agent.run()
    if not isinstance(outcome, dict):
        outcome = {"status": "failed", "exit_code": 3, "run_dir": str(outputspace)}
    run_dir = Path(str(outcome.get("run_dir") or outputspace))
    for target in (run_dir, Path(outputspace)):
        try:
            save_knowledge_policy(target, knowledge_policy=policy,
                                  memory_isolated=memory.isolated,
                                  knowledge_context=getattr(_kb, "knowledge_context", None), kb=_kb)
        except OSError:
            continue
    outcome["knowledge_policy"] = policy
    outcome["memory_isolated"] = bool(memory.isolated)
    return outcome


def plan_document_from_web_plan(plan_payload: dict[str, Any]) -> dict[str, Any]:
    """把网页本地计划收成 MassOmics PlanDocument，供确认后的 B 读取。"""
    import re

    objective = str(plan_payload.get("objective") or "").strip()
    goal = objective.split("\n", 1)[0].strip() or "未命名分析"
    steps: list[dict[str, Any]] = []
    workflow = plan_payload.get("workflow") or []
    if isinstance(workflow, list) and workflow:
        for index, item in enumerate(workflow, start=1):
            if not isinstance(item, dict):
                continue
            task = str(item.get("task") or item.get("operations") or "").strip()
            tool = str(item.get("tools") or "").strip()
            if not tool:
                matched = re.match(r"Use\s+(\S+)", task)
                tool = matched.group(1) if matched else ""
            if not task or not tool:
                continue
            steps.append(
                {
                    "step_number": len(steps) + 1,
                    "description": task,
                    "input_filename": str(item.get("input") or ""),
                    "output_filename": str(item.get("output") or ""),
                    "tools": [tool],
                    "expected_output": str(item.get("expected_output") or ""),
                }
            )
    else:
        for task in plan_payload.get("executable_tasks") or []:
            text = str(task).strip()
            matched = re.match(r"Use\s+(\S+)", text)
            tool = matched.group(1) if matched else ""
            if not text or not tool:
                continue
            steps.append(
                {
                    "step_number": len(steps) + 1,
                    "description": text,
                    "tools": [tool],
                }
            )
    return {"goal": goal, "steps": steps, "plan_version": int(plan_payload.get("plan_version") or 1)}


def save_massomics_plan_files(
    output_dir: Path,
    plan_doc: dict[str, Any],
    *,
    knowledge_policy: str | None = None,
    memory_isolated: bool | None = None,
    knowledge_context: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    """写入 plan_<timestamp>.json/.md 到 outputspace，并记录知识策略供 C 读取。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    json_path = output_dir / f"plan_{ts}.json"
    md_path = output_dir / f"plan_{ts}.md"

    _ensure_massomics_path(massomics_root())
    from plan.schema import PlanDocument

    doc = PlanDocument(**plan_doc)
    json_path.write_text(doc.to_json(), encoding="utf-8")
    md_path.write_text(doc.to_markdown(), encoding="utf-8")
    from web_frontend.backend.plan_lock import register_plan_candidate
    register_plan_candidate(output_dir, json_path)
    save_knowledge_policy(output_dir, knowledge_policy=knowledge_policy,
                          memory_isolated=memory_isolated,
                          knowledge_context=knowledge_context,
                          analysis_context=str(getattr(doc, "analysis_context", "expert")))
    return json_path, md_path


def write_web_analysis_plan_from_massomics(
    output_dir: Path,
    *,
    plan_doc: dict[str, Any],
    tasks: list[str],
    data_understanding: str,
    user_message: str = "",
    project_root: Path | None = None,
) -> dict[str, Any]:
    """MassOmics 计划同步写 Web FR-2 analysis_plan.*，保证 B/C 契约不变。"""
    from web_frontend.backend.agent_a.plan_document import write_analysis_plan

    objective = str(plan_doc.get("goal") or "").strip()
    lock_path = output_dir / "analysis_plan.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8")) if lock_path.exists() else {}
    result = write_analysis_plan(
        output_dir,
        objective=objective,
        data_understanding=data_understanding,
        tasks=tasks,
        user_message=user_message or objective,
        project_root=project_root,
        plan_version=plan_doc.get("plan_version", 1),
        user_figure_intent=plan_doc.get("user_figure_intent", []),
        figure_hints=plan_doc.get("figure_hints", []),
    )
    for field in ("locked_plan_file", "locked_plan_version", "plan_sha256", "confirmed"):
        if field in lock:
            result[field] = lock[field]
    lock_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


__all__ = [
    "DEFAULT_KNOWLEDGE_POLICY",
    "MassOmicsPlannerError",
    "build_massomics_planner",
    "coerce_plan_document",
    "knowledge_policy_is_generic_only",
    "normalize_knowledge_policy",
    "run_massomics_planning",
    "run_staged_massomics_plan",
    "save_knowledge_policy",
    "save_massomics_plan_files",
    "web_knowledge_policy",
    "write_web_analysis_plan_from_massomics",
]
