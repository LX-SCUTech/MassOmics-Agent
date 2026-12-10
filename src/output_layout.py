"""Agent B 会话内输出目录：outputspace/<对话名称>/<工具名称>/结果/。

对话名称由网页编排器的 outputspace 根目录承担（storage_slug）。
工具名称用 catalog keyword（CAMERA / mixOmics / SIRIUS），不用 MCP 长名。
结果文件写在工具目录下的 ``结果/``，计划与回执仍留在会话根。
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path

RESULTS_LEAF = "结果"

_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_SESSION_SKIP = frozenset(
    {
        "_abc_handoff",
        "agent_c_output",
        "edited_plots",
        "merged_figures",
        "__pycache__",
        ".git",
    }
)


def sanitize_tool_folder(name: str) -> str:
    text = _UNSAFE.sub("_", (name or "").strip())
    text = re.sub(r"\s+", "_", text)
    text = text.strip("._")
    return text or "unknown_tool"


@lru_cache(maxsize=1)
def mcp_to_keyword() -> dict[str, str]:
    path = Path(__file__).resolve().parent / "tool_catalog.json"
    mapping: dict[str, str] = {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return mapping
    for entry in data.get("tools") or []:
        if not isinstance(entry, dict):
            continue
        keyword = str(entry.get("keyword") or "").strip()
        if not keyword:
            continue
        for mcp in entry.get("mcp_tools") or []:
            name = str(mcp).strip()
            if name:
                mapping[name] = keyword
    return mapping


def tool_folder_name(keyword: str = "", *, mcp_tool: str = "") -> str:
    raw = (keyword or "").strip() or mcp_to_keyword().get(mcp_tool, "") or mcp_tool
    return sanitize_tool_folder(raw)


def canonical_output_dir(run_output_dir: str | os.PathLike[str], folder: str) -> str:
    return str(Path(run_output_dir) / sanitize_tool_folder(folder) / RESULTS_LEAF)


def step_output_root(run_output_dir: str | os.PathLike[str], step_number: int, attempt: int = 1) -> str:
    """Return a run-local root that isolates one plan step and invocation attempt."""
    number = int(step_number)
    attempt_number = int(attempt)
    if number < 1 or attempt_number < 1:
        raise ValueError("step_number and attempt must be positive integers")
    return str(Path(run_output_dir) / "steps" / f"step_{number}" / f"attempt_{attempt_number}")


def find_legacy_output_dir(
    run_output_dir: str | os.PathLike[str],
    mcp_tool: str,
) -> Path | None:
    """旧布局：<会话>/<category>/<mcp_tool>/。"""
    root = Path(run_output_dir)
    if not mcp_tool or not root.is_dir():
        return None
    for child in root.iterdir():
        if not child.is_dir() or child.name in _SESSION_SKIP:
            continue
        nested = child / mcp_tool
        if nested.is_dir() and nested.name == mcp_tool:
            return nested
    return None
