"""Resolve unique catalog names and read supplied references and parameters."""

from __future__ import annotations

import json
from typing import Any

from src.tool_catalog import CATALOG_ENTRIES


def catalog_entries() -> list[dict[str, Any]]:
    return CATALOG_ENTRIES


def find_entry(stage: str | None, name: str, *, entries=None) -> dict[str, Any] | None:
    """按目录唯一匹配工具名称、注册名或别名。已提供阶段时同时核对阶段。"""
    key = str(name or "").strip().casefold()
    if not key:
        return None
    matches = [
        entry for entry in (catalog_entries() if entries is None else entries)
        if (stage is None or entry.get("stage") == stage) and any(
            key == alias.strip().casefold()
            for alias in (entry["keyword"], *entry.get("aliases", []), *entry.get("mcp_tools", []))
        )
    ]
    return matches[0] if len(matches) == 1 else None


def normalize_reference_value(value: Any) -> Any:
    """Decode an unambiguous JSON string array, without inventing any paths."""
    if isinstance(value, str) and value.lstrip().startswith('['):
        try:
            decoded = json.loads(value)
        except (ValueError, TypeError):
            return value
        if isinstance(decoded, list) and all(isinstance(item, str) and item.strip() for item in decoded):
            return decoded
    return value


def as_names(value: Any) -> list[str]:
    value = normalize_reference_value(value)
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value]
    return []


def canonical_parameters(step: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Keep distinct tools separate, including earlier choices in a resumed step."""
    configured = step.get("tool_parameters", {})
    if not isinstance(configured, dict):
        raise ValueError("tool_parameters 必须是对象")
    result = {}
    for name, values in configured.items():
        entry = find_entry(step.get("stage") or None, name)
        if not entry or not isinstance(values, dict):
            raise ValueError(f"步骤 {step.get('step_number')} 工具参数没有对应的目录工具或格式错误: {name}")
        key = entry["keyword"]
        if key in result and result[key] != values:
            raise ValueError(f"同一工具的多个名称提供了冲突参数: {key}")
        result[key] = values
    return result


def step_params(step: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    return canonical_parameters(step).get(entry["keyword"], {})
