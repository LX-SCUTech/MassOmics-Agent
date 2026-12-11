"""Resolve report language and translate objectives at the language boundary."""

from __future__ import annotations

import json
import re
from typing import Any


def valid_objective_translation(record: Any, original: str, *, language: str) -> bool:
    """Accept only a source-bound translation in the requested language."""
    if not isinstance(record, dict):
        return False
    text = record.get("text")
    return (
        record.get("original") == original
        and record.get("language") == language
        and record.get("status") == "translated"
        and isinstance(text, str)
        and bool(text.strip())
        and text.strip() != original.strip()
        and detect_language(text) == language
        and set(re.findall(r"\d+(?:\.\d+)?", original)) == set(re.findall(r"\d+(?:\.\d+)?", text))
    )


def translate_report_objective(
    original: str, *, language: str, enabled: bool,
    insights: dict | None = None, llm_client: Any | None = None,
) -> dict:
    """Reuse an explicit translation or request one; never infer it from results.

    The reader model remains pure. Failure records retain the original and keep
    its language gate active; translation does not certify scientific findings.
    """
    language = normalize_language(language) or "zh"
    record = {"original": original, "language": language, "text": "", "status": "untranslated"}
    if not original or detect_language(original) in {None, language}:
        return {**record, "text": original, "status": "observed"}
    if not enabled:
        return record
    existing = (insights or {}).get("objective_translation")
    if not (insights or {}).get("error") and valid_objective_translation(existing, original, language=language):
        return {**existing, "source": "report_insights:objective_translation"}
    try:
        if llm_client is None:
            from agent_c.plotting.web_llm import WebLLMClient

            llm_client = WebLLMClient()
        raw = llm_client.think_complete([
            {"role": "system", "content": (
                "Translate the supplied research objective faithfully into the requested language. "
                "Preserve every task, qualifier, sample role, identifier and numeric value; "
                "keep numeric values as digits. Do not add results, claim execution, summarize, "
                "or replace the objective with a language warning. Return JSON only with fields "
                "original (exact input), language (requested code), text (complete translation)."
            )},
            {"role": "user", "content": json.dumps(
                {"original": original, "language": language}, ensure_ascii=False,
            )},
        ], temperature=0, max_tokens=4096)
        response = dict(getattr(llm_client, "last_response_metadata", {}) or {})
        record.update(source="objective_translation_llm", response=response)
        if response.get("finish_reason") == "length":
            raise ValueError("objective translation response truncated")
        candidate = json.loads(str(raw or ""))
        if not isinstance(candidate, dict):
            raise ValueError("objective translation must be an object")
        candidate["status"] = "translated"
        if not valid_objective_translation(candidate, original, language=language):
            raise ValueError("objective translation failed source/language/numeric validation")
        return {**record, "text": candidate["text"].strip(), "status": "translated"}
    except Exception as exc:
        from agent_c.compat.llm_errors import safe_llm_error_summary

        return {**record, "status": "failed", "error": safe_llm_error_summary(exc)}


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
