"""Report language settings and offline display of existing documents."""

from __future__ import annotations

import re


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
    """Offline fallback for existing documents without a stored language."""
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
        "display",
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


def resolve_report_language(*, original_goal: str | None = None,
                            language: str | None = None) -> tuple[str, str]:
    """PDF export is offline. Only infer from the title if metadata is absent."""
    selected = normalize_language(language)
    if selected:
        return selected, "explicit"
    detected = detect_language(original_goal)
    return (detected, "title") if detected else ("zh", "default")


def evidence_role_label(role: str, zh: bool = True) -> str:
    """翻译面板角色。"""
    if zh:
        role_map = {
            "primary": "主要证据",
            "control": "对照/控制",
            "orthogonal": "正交验证",
            "mechanism": "机制解释",
            "boundary": "适用边界",
            "perturbation": "扰动实验",
        }
    else:
        role_map = {
            "primary": "Primary evidence",
            "control": "Control/Baseline",
            "orthogonal": "Orthogonal validation",
            "mechanism": "Mechanistic evidence",
            "boundary": "Boundary condition",
            "perturbation": "Perturbation test",
        }

    return role_map.get(str(role).lower(), role)
