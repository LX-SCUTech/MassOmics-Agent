"""Resolve report language from original user prose, without network access."""

from __future__ import annotations

import re
from typing import Any


def normalize_language(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    alias = str(value).strip().lower().replace("_", "-")
    if alias in {"zh", "zh-cn", "zh-hans", "chinese"}:
        return "zh"
    if alias in {"en", "en-us", "en-gb", "english"}:
        return "en"
    raise ValueError(f"Unsupported report language: {value!r}; expected zh or en")


def detect_language(text: str | None) -> str | None:
    """Ignore quoted material, paths, identifiers and parameter-only inputs."""
    prose = str(text or "")
    prose = re.sub(r"```[\s\S]*?```|`[^`]*`", " ", prose)
    prose = re.sub(r"(?m)^\s*>.*$", " ", prose)
    prose = re.sub(r"\[[^\]]*\]\([^)]*\)", " ", prose)
    prose = re.sub(r"https?://\S+|(?:[A-Za-z]:)?[/\\][^\s，。；]+", " ", prose)
    prose = re.sub(r"\S+\.(?:csv|json|txt|md|pdf|mzml|raw|xlsx|png)\b", " ", prose, flags=re.I)
    prose = re.sub(r"\b[\w.-]+\s*=\s*\S+|\b\w*_\w*\b", " ", prose)
    if len(re.findall(r"[\u4e00-\u9fff]", prose)) >= 2:
        return "zh"
    words = re.findall(r"\b[A-Za-z]{2,}\b", prose)
    # A compound/feature name or an isolated software identifier is not prose.
    verbs = {
        "compare",
        "analyze",
        "analyse",
        "report",
        "assess",
        "identify",
        "evaluate",
        "investigate",
        "study",
        "explore",
        "determine",
        "generate",
        "contain",
        "contains",
        "include",
        "includes",
        "please",
        "reveal",
        "show",
        "explain",
        "summarize",
        "write",
        "create",
        "validate",
        "test",
        "check",
        "describe",
        "use",
        "find",
    }
    grammar = {"the", "of", "to", "in", "for", "with", "across", "between", "among", "this", "these"}
    lower = [word.lower() for word in words]
    if len(words) >= 3 and (verbs.intersection(lower) or grammar.intersection(lower)):
        return "en"
    return None


def resolve_report_language(
    *,
    original_goal: str | None = None,
    user_description: str | None = None,
    language: str | None = None,
    plan: dict[str, Any] | None = None,
    recorded_language: str | None = None,
) -> tuple[str, str]:
    """Return one effective language and its auditable source."""
    compatible = normalize_language(language)
    for source, text in (("user_goal", original_goal), ("user_description", user_description)):
        detected = detect_language(text)
        if detected:
            return detected, source
    plan = plan or {}
    for source, value in (
        ("recorded_report", recorded_language),
        ("compatibility_parameter", compatible),
        ("plan", (plan.get("reporting_plan") or {}).get("language")),
    ):
        normalized = normalize_language(value)
        if normalized:
            return normalized, source
    detected = detect_language(plan.get("objective") or plan.get("goal"))
    return (detected, "legacy_objective") if detected else ("zh", "default")


def original_task_text(messages: list[dict[str, Any]] | None) -> str:
    """Select the initiating user task, never a generated plan or final thanks."""
    for message in messages or []:
        if str(message.get("role", "")).lower() != "user":
            continue
        text = str(message.get("content") or "").strip()
        weak = {
            "thank you",
            "thanks",
            "generate report",
            "regenerate report",
            "confirm plan",
            "run",
            "谢谢",
            "生成报告",
            "写报告",
            "请重新生成报告",
            "谢谢，请重新生成报告",
            "按方案出图",
            "确认计划",
            "开始执行",
            "开始分析",
            "好的",
            "好",
        }
        if text.lower().strip("。.!！") in weak:
            continue
        if detect_language(text):
            return text
    return ""
