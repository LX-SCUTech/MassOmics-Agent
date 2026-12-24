"""Agent B 的编号步骤写入 <B运行目录>/steps/step_N/attempt_M/<工具关键词>/结果/。

命令行 A、B 共用运行目录。网页在会话输出目录下分配 B 运行目录，明确续跑时复用。
M 由执行器指定，单步重试可沿用同一编号。部分比较按 contrast_id 再分子目录。
最终计划及产物清单留在 B 运行目录，供 C 读取。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

RESULTS_LEAF = "结果"

_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_tool_folder(name: str) -> str:
    text = _UNSAFE.sub("_", (name or "").strip())
    text = re.sub(r"\s+", "_", text)
    text = text.strip("._")
    return text or "unknown_tool"


def tool_folder_name(keyword: str = "", *, mcp_tool: str = "") -> str:
    if not (keyword or "").strip() and mcp_tool:
        from src.tool_catalog import CATALOG_ENTRIES

        keyword = next((entry["keyword"] for entry in CATALOG_ENTRIES
                        if mcp_tool in entry["mcp_tools"]), mcp_tool)
    return sanitize_tool_folder(keyword)


def canonical_output_dir(run_output_dir: str | os.PathLike[str], folder: str) -> str:
    return str(Path(run_output_dir) / sanitize_tool_folder(folder) / RESULTS_LEAF)


def step_output_root(run_output_dir: str | os.PathLike[str], step_number: int, attempt: int = 1) -> str:
    """Return a run-local root that isolates one plan step and invocation attempt."""
    number = int(step_number)
    attempt_number = int(attempt)
    if number < 1 or attempt_number < 1:
        raise ValueError("step_number and attempt must be positive integers")
    return str(Path(run_output_dir) / "steps" / f"step_{number}" / f"attempt_{attempt_number}")


def next_step_output_root(run_output_dir: str, step_number: int, attempt: int = 1) -> str:
    """续跑重算使用空闲编号，保留此前成功或中断的输出。"""
    root = Path(step_output_root(run_output_dir, step_number, attempt))
    while os.path.lexists(root):
        attempt += 1
        root = root.with_name(f"attempt_{attempt}")
    return str(root)
