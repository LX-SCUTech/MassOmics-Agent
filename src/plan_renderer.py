"""M12 方案渲染模块：将结构化分析方案（JSON tasks）渲染为 A→B 主契约 markdown。

渲染端与 `plan_parser.parse_md_plan` 解析端对称（FR-C.1 / FR-C.3）：
JSON tasks → md → `parse_md_plan` 解析后与原 tasks 语义一致，由单测保证。
JSON 保留为内部表示与存档（FR-C.4）。

对外接口：
    render_tasks_to_md(tasks, meta=None) -> str   # 纯函数，无全局状态
"""

from __future__ import annotations

import datetime
import json
import re
from typing import Any

from src.plan_parser import _extract_tool_from_field

# stage 字段若已形如 "Stage N: Name"（N 为数字，后接冒号/点/横线/破折号），
# 渲染时去掉前缀、按输入顺序重新编号，保证与 parse_md_plan 的 header 规则对称。
_PREFIX_RE = re.compile(r"^Stage\s+\d+\s*[:.\-—–]", re.IGNORECASE)


def _stage_header(index: int, stage_name: str) -> str:
    """生成 `## Stage N: 名称` 小节头（序号从 1 递增）。

    stage 字段已含 "Stage N:" 前缀时剥离后重新编号；否则原样保留。
    """
    name = str(stage_name)
    if _PREFIX_RE.match(name):
        name = _PREFIX_RE.sub("", name).strip()
    return f"## Stage {index}: {name}"


def _resolve_tool(task: dict[str, Any]) -> str:
    """从阶段 dict 解析规范工具名：显式 `tool` 字段优先，否则任务文本。

    显式 tool 经 `_extract_tool_from_field` 归一化（去中文注解），保证渲染值
    与 `parse_md_plan` 回读一致；任务文本优先取 "Use <tool>" 后的 token，
    回退到首个英文字母开头的标识符；都找不到返回空串（`- 工具:` 留空）。
    """
    tool_val = task.get("tool")
    if tool_val:
        extracted = _extract_tool_from_field(str(tool_val))
        if extracted:
            return extracted
    text = str(task.get("task", ""))
    m = re.search(r"\bUse\s+([A-Za-z][A-Za-z0-9_.]*)", text, re.IGNORECASE)
    if m:
        return m.group(1)
    m = re.search(r"[A-Za-z][A-Za-z0-9_.]*", text)
    if m:
        return m.group(0)
    return ""


def _render_stage(index: int, task: dict[str, Any]) -> str:
    """渲染单个阶段小节（FR-C.1 字段全覆盖）。"""
    lines: list[str] = []
    lines.append(_stage_header(index, task.get("stage", "")))
    # `- 任务:` 必须为阶段首个字段：多行内容按行续写，解析端按行序回拼，不折损
    task_text = str(task.get("task", ""))
    task_lines = task_text.split("\n")
    lines.append(f"- 任务: {task_lines[0]}")
    lines.extend(task_lines[1:])
    lines.append(f"- 工具: {_resolve_tool(task)}")
    params = task.get("parameters")
    if not isinstance(params, dict):
        params = {}
    lines.append(f"- 参数: {json.dumps(params, ensure_ascii=False)}")
    if task.get("input"):
        lines.append(f"- 输入: {task['input']}")
    if task.get("output"):
        lines.append(f"- 输出: {task['output']}")
    lines.append(f"- 预期输出: {task.get('expected_output', '')}")
    lines.append(f"- 质检: {task.get('quality_check', '')}")
    mode = str(task.get("mode") or "standard")
    lines.append(f"- 模式: {mode}")
    literature_source = task.get("literature_source")
    if literature_source:
        lines.append(f"- 文献: {literature_source}")
    return "\n".join(lines)


def render_tasks_to_md(tasks: list[dict], meta: dict | None = None) -> str:
    """将结构化分析方案渲染为 A→B 主契约 markdown 文本（FR-C.1 / FR-C.2）。

    `tasks` 为阶段 dict 列表；`meta` 可选，含 `goal`/`goal_description`、
    `data_list` 与可选 `date`（缺省取当天，YYYY-MM-DD）。

    空方案抛 `ValueError("方案为空")`。
    """
    if not tasks:
        raise ValueError("方案为空")

    m = meta or {}
    goal = str(m.get("goal") or m.get("goal_description") or "")
    data_list = str(m.get("data_list") or "")
    date = str(m.get("date") or datetime.date.today().isoformat())

    blocks: list[str] = []
    blocks.append(f"# 分析方案\n- 目标: {goal}\n- 数据: {data_list}\n- 日期: {date}")
    for i, task in enumerate(tasks, start=1):
        blocks.append(_render_stage(i, task))
    return "\n\n".join(blocks) + "\n"
