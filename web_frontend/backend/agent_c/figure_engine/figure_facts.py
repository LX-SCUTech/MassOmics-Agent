"""统一的图表事实。数字只来自结果文件，不从图上估计。"""
from __future__ import annotations

from typing import Any

LEVELS = frozenset({"measured", "computed", "statistical", "visual"})


def make_fact(
    fact_id: str,
    fact_type: str,
    value: Any,
    source: str,
    level: str,
) -> dict[str, Any]:
    if level not in LEVELS:
        raise ValueError(f"unknown fact level: {level}")
    return {
        "fact_id": fact_id,
        "fact_type": fact_type,
        "value": value,
        "source": source,
        "level": level,
    }


def make_figure_facts(
    *,
    figure_id: str,
    figure_type: str,
    files: list[str],
    metadata: dict[str, Any] | None = None,
    facts: list[dict[str, Any]] | None = None,
    limitations: list[str] | None = None,
) -> dict[str, Any]:
    """validation.status 只表示文件是否读全，不表示通过了显著性检验。"""
    limits = list(limitations or [])
    return {
        "figure_id": figure_id,
        "figure_type": figure_type,
        "data_source": {"files": files},
        "metadata": metadata or {},
        "facts": list(facts or []),
        "observations": [],
        "limitations": limits,
        "validation": {
            "status": "incomplete" if limits else "recorded",
            "warnings": limits,
        },
    }
