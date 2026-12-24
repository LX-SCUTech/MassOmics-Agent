"""从网页会话和已确认方案中提取绘图目标。"""
from __future__ import annotations

from typing import Any


def session_goal_text(session: dict | None, messages: list[dict] | None) -> str:
    """从会话标题与近期用户消息拼分析目标上下文。"""
    parts: list[str] = []
    if session and not _is_weak_plot_goal(session.get("title")):
        parts.append(str(session["title"]).strip())
    for msg in messages or []:
        if str(msg.get("role") or "").lower() != "user":
            continue
        content = str(msg.get("content") or "").strip()
        if not _is_weak_plot_goal(content):
            parts.append(content)
    # 取最近几条，避免过长
    return "\n".join(dict.fromkeys(parts[:2] + parts[-4:]))


def _is_weak_plot_goal(text: str) -> bool:
    """执行口令（确认计划等）不能当文献匹配上下文。"""
    msg = (text or "").strip()
    if not msg:
        return True
    from web_frontend.backend.workflow import is_plan_confirmation

    if is_plan_confirmation(msg):
        return True
    weak = {
        "确认计划",
        "开始执行",
        "开始分析",
        "执行分析",
        "写报告",
        "按方案出图",
        "出图",
    }
    return msg in weak or msg.lower() in {"execute", "run", "report"}


def effective_plot_goal_text(
    *,
    user_message: str = "",
    plan: dict[str, Any] | None = None,
    session: dict | None = None,
    messages: list[dict] | None = None,
) -> str:
    """首次出图用的文献匹配上下文：方案目标优先，忽略「确认计划」口令。"""
    parts: list[str] = []
    if isinstance(plan, dict):
        objective = str(plan.get("goal") or plan.get("objective") or "").strip()
        if not _is_weak_plot_goal(objective):
            parts.append(objective)
        for record in (plan.get("user_figure_intent") or []):
            if isinstance(record, dict) and (value := str(record.get("text") or "").strip()):
                parts.append(value)
        if "figure_hints" in plan:
            figures = plan.get("figure_hints") or []
        else:
            figures = plan.get("required_visualization") or []
        for fig in figures[:6]:
            if not isinstance(fig, dict):
                continue
            for key in ("name", "description", "title", "theme", "purpose"):
                val = str(fig.get(key) or "").strip()
                if val:
                    parts.append(val)
    sess = session_goal_text(session, messages)
    if not plan and sess.strip():
        parts.append(sess.strip())
    msg = (user_message or "").strip()
    if msg and not _is_weak_plot_goal(msg):
        parts.insert(0,msg)
    seen: set[str] = set()
    ordered: list[str] = []
    for part in parts:
        if _is_weak_plot_goal(part):
            continue
        key = part
        if key in seen:
            continue
        seen.add(key)
        ordered.append(part)
    return "\n".join(ordered)

def run_goal_text(run, instruction=""):
    import json
    import logging
    plan = {}
    if run:
        try:
            path = run / "plan_final.json"
            if path.is_file() and not path.is_symlink():
                plan = json.loads(path.read_text(encoding="utf-8"))
        except (OSError,ValueError) as exc:
            logging.getLogger(__name__).warning("本次计划读取失败，跳过目标补充：%s",exc)
    return effective_plot_goal_text(user_message=instruction, plan=plan)


def image_goal_text(root, rel, instruction=""):
    """明确选取的历史图只读取自身所在运行的目标，不借用当前目标。"""
    from pathlib import Path
    from .plot_versioning import _recorded_source
    from src.run_directories import TIMESTAMP_PATTERN
    from src.active_artifacts import is_invalidated_artifact
    root = root.resolve()
    path = root / rel
    if (path.resolve() != path or not path.is_file() or not path.is_relative_to(root)
            or is_invalidated_artifact(path)):
        return run_goal_text(None, instruction)
    if path.is_relative_to(root / "edited_plots"):
        original = _recorded_source(root, rel)
        if not original:
            return run_goal_text(None, instruction)
        path = root / original
    if (path.resolve() != path or not path.is_file() or not path.is_relative_to(root)
            or is_invalidated_artifact(path)):
        return run_goal_text(None, instruction)
    first = path.relative_to(root).parts[0]
    run = root / first if TIMESTAMP_PATTERN.fullmatch(first) else root
    return run_goal_text(run, instruction)
