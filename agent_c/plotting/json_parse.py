"""从 LLM 文本响应中提取唯一且完整的 JSON 对象。"""
from __future__ import annotations

import json


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def extract_first_json_object(text: str) -> dict:
    """提取一份完整对象。多份结果、数组和损坏内容均视为无效。"""
    if not isinstance(text, str) or not text.strip():
        return {}

    start = text.find("{")
    if start < 0:
        return {}
    try:
        value, end = json.JSONDecoder(object_pairs_hook=_unique_object).raw_decode(text, start)
    except ValueError:
        return {}

    # 先解出完整对象，再检查外部说明，避免把字符串中的括号或代码围栏当成分隔符。
    before, after = text[:start].rstrip(), text[end:].lstrip()
    if before.lower().endswith("```json"):
        before = before[:-4]
    if before.endswith("```") and after.startswith("```"):
        before, after = before[:-3], after[3:]
    if "```" in before or "```" in after or any(ch in before for ch in "[]}"):
        return {}
    if any(ch in after for ch in "[]{"):
        return {}
    return value
