"""M2 方案解析模块：将 A 的方案解析为统一的结构化阶段列表。

支持三种输入（`parse_plan` 统一入口）：
- dict/list：进程内已解析的 JSON 方案（主流程 plan_phase 直接传）；
- .json 文件路径：读入 analysis_plan.json 并校验为阶段列表；
- .md 文本/文件：按 FR-1.2 / D19 契约的 md 解析器（备用，不接入主流程）。

统一输出：`List[Stage]`，字段对齐 FR-1.1 与现有 analysis_plan.json 实测结构。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

_KNOWN_FIELDS = (
    "stage", "mode", "literature_source", "task", "parameters",
    "expected_output", "quality_check", "tool", "input", "output",
)


@dataclass
class Stage:
    """统一阶段对象（FR-1.1 / design §5.1）。

    `tool`/`input`/`output` 为 md 方案显式字段（JSON 方案通常无，靠
    task 文本的 "Use <tool>" 表述解析工具名）；`extra` 保留 JSON 方案中的
    未知扩展字段，to_dict 时原样带回，保证方案信息不丢失。
    """

    stage: str = ""
    mode: str = "standard"
    literature_source: str | None = None
    task: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    expected_output: str = ""
    quality_check: str = ""
    tool: str | None = None
    input: str | None = None
    output: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Stage:
        if not isinstance(d, dict):
            raise ValueError(f"阶段必须是 dict，实际为 {type(d).__name__}")
        params = d.get("parameters")
        if params is None:
            params = {}
        elif not isinstance(params, dict):
            raise ValueError(
                f"stage '{d.get('stage', '?')}' 的 parameters 必须是 dict，"
                f"实际为 {type(params).__name__}"
            )
        stage = cls(
            stage=str(d.get("stage", "")),
            mode=str(d.get("mode", "standard")) or "standard",
            literature_source=d.get("literature_source"),
            task=str(d.get("task", "")),
            parameters=dict(params),
            expected_output=str(d.get("expected_output", "")),
            quality_check=str(d.get("quality_check", "")),
            tool=d.get("tool"),
            input=d.get("input"),
            output=d.get("output"),
        )
        for k, v in d.items():
            if k not in _KNOWN_FIELDS:
                stage.extra[k] = v
        return stage

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "stage": self.stage,
            "mode": self.mode,
            "task": self.task,
            "parameters": self.parameters,
        }
        if self.literature_source:
            out["literature_source"] = self.literature_source
        if self.expected_output:
            out["expected_output"] = self.expected_output
        if self.quality_check:
            out["quality_check"] = self.quality_check
        if self.tool:
            out["tool"] = self.tool
        if self.input:
            out["input"] = self.input
        if self.output:
            out["output"] = self.output
        out.update(self.extra)
        return out


def load_json_plan(data: dict | list) -> list[Stage]:
    """装载 JSON 方案为统一阶段列表。

    兼容两种外形：纯阶段列表 `[{...}, ...]`，或包装 dict `{"plan": [...]}`。
    空列表 / 非列表 / 阶段缺 stage 字段时抛出明确错误（FR-7.2）。
    """
    if isinstance(data, dict):
        inner = data.get("plan", data.get("stages"))
        if isinstance(inner, list):
            data = inner
        else:
            raise ValueError("JSON 方案必须是阶段列表（或含 'plan'/'stages' 的列表）")
    if not isinstance(data, list):
        raise ValueError(f"JSON 方案必须是阶段列表，实际为 {type(data).__name__}")
    if not data:
        raise ValueError("方案为空：没有可执行的阶段（FR-7.2）")
    stages: list[Stage] = []
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"阶段 {i} 必须是 dict，实际为 {type(item).__name__}")
        stage = Stage.from_dict(item)
        if not stage.stage:
            raise ValueError(f"阶段 {i} 缺少 'stage' 字段（FR-1.1）")
        stages.append(stage)
    return stages


def _extract_tool_from_field(value: str) -> str | None:
    """从 `- 工具:` 值中提取规范工具名（含中文说明容错）。

    例：`msconvert (数据转换)` → `msconvert`；`convert_raw_to_mzml_msconvert` → 原样。
    纯中文/无英文标识符时返回 None，交 M3 兜底。
    """
    if not value:
        return None
    m = re.search(r"[A-Za-z][A-Za-z0-9_.]*", value)
    return m.group(0) if m else None


def _parse_param_line(value: str) -> dict[str, Any]:
    """解析 `- 参数:` 行：JSON 模式优先，失败回退 k=v 宽松模式。

    非法写法一律回退空 dict，不崩溃（T2.6）。
    """
    v = value.strip()
    if not v:
        return {}
    # 去掉可能的代码块围栏
    v = re.sub(r"^```(?:json)?\s*|\s*```$", "", v)
    if v.startswith("{") or v.startswith("["):
        try:
            parsed = json.loads(v)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    # 宽松模式：k=v, k=v（值支持数字/布尔/引号字符串/列表；括号内逗号不切分）
    params: dict[str, Any] = {}
    for seg in _split_top_level(v, ","):
        seg = seg.strip()
        if not seg or "=" not in seg:
            continue
        key, _, raw = seg.partition("=")
        key = key.strip()
        raw = raw.strip()
        if not key:
            continue
        params[key] = _coerce_scalar(raw)
    return params


def _split_top_level(s: str, sep: str = ",") -> list[str]:
    """按分隔符切分，忽略出现在方括号/圆括号内的分隔符（如 prefilter=[3, 100]）。"""
    parts: list[str] = []
    depth = 0
    cur: list[str] = []
    for ch in s:
        if ch in "[(":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if ch == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if cur or parts:
        parts.append("".join(cur))
    return parts


def _coerce_scalar(raw: str) -> Any:
    """宽松参数值解析：数字 / true/false / None / 引号字符串 / 列表，否则原样字符串。"""
    raw = raw.strip()
    low = raw.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("none", "null"):
        return None
    if raw.startswith('"') and raw.endswith('"') and len(raw) >= 2:
        return raw[1:-1]
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1]
        return [_coerce_scalar(x) for x in inner.split(",") if x.strip()]
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    if re.fullmatch(r"-?\d+\.\d+([eE][+-]?\d+)?", raw):
        return float(raw)
    return raw


def parse_md_plan(text: str) -> list[Stage]:
    """按 FR-1.2 / D19 契约解析 md 方案为统一阶段列表。

    支持：
    - 顶层 `# 分析方案` 与元信息（目标/输入/日期，仅透传不消费）；
    - `## Stage N: 阶段名` 小节；字段 `- 工具:` / `- 参数:` / `- 输入:` /
      `- 输出:` / `- 预期输出:` / `- 质检:` / `- 文献:` / `- 任务:`；
    - 参数 JSON 与 k=v 双模式；中文工具名容错；缺字段留空不报错。
    """
    if not text.strip():
        raise ValueError("方案为空：md 文本无内容（FR-7.2）")

    sections = re.split(r"^##\s+", text, flags=re.MULTILINE)
    stages: list[Stage] = []
    meta: dict[str, str] = {}

    for section in sections:
        section = section.strip()
        if not section:
            continue
        lines = section.splitlines()
        header = lines[0].strip()
        if re.match(r"^Stage\s+\d+\s*[:.\-—–]", header, re.IGNORECASE) or header.lower().startswith("stage"):
            stage = _parse_stage_section(header, lines[1:])
            stages.append(stage)
        else:
            # 顶层（# 分析方案 + 元信息）
            for line in lines:
                if re.match(r"^-\s*\w+[^\w]*[:：]", line):
                    k, v = re.split(r"[:：]", line, maxsplit=1)
                    meta[k.strip().lstrip("-").strip()] = v.strip()
    if not stages:
        raise ValueError("md 方案中没有 `## Stage N:` 阶段小节（FR-7.2）")
    # 顶层元信息透传给每个阶段（T2.4），主流程不消费
    if meta:
        for st in stages:
            st.extra.setdefault("plan_meta", meta)
    return stages


def _parse_stage_section(header: str, body_lines: list[str]) -> Stage:
    stage = Stage(stage=header.strip())
    fields: dict[str, Any] = {}
    task_parts: list[str] = []
    for line in body_lines:
        line = line.strip()
        m = re.match(r"^-\s*(工具|参数|输入|输出|预期输出|质检|文献|来源|任务|模式)\s*[:：]\s*(.*)$", line)
        if not m:
            if line and not line.startswith("#"):
                # 未匹配字段的行并入任务文本（多行任务描述）
                task_parts.append(line)
            continue
        key, value = m.group(1), m.group(2).strip()
        if key == "工具":
            stage.tool = _extract_tool_from_field(value)
        elif key == "参数":
            params = _parse_param_line(value)
            if params:
                fields["parameters"] = params
        elif key == "输入":
            stage.input = value
        elif key == "输出":
            stage.output = value
        elif key == "预期输出":
            stage.expected_output = value
        elif key == "质检":
            stage.quality_check = value
        elif key in ("文献", "来源"):
            stage.literature_source = value
        elif key == "任务":
            task_parts.append(value)
        elif key == "模式":
            stage.mode = value or "standard"
    if task_parts:
        stage.task = "\n".join(p for p in task_parts if p).strip()
    stage.parameters = fields.get("parameters", {})
    # 输入/输出字段在无独立 task 时组装为任务描述（与 JSON 方案语义一致）
    if not stage.task:
        segs = []
        if stage.tool:
            segs.append(f"Use {stage.tool}")
        if stage.input:
            segs.append(f"input: {stage.input}")
        if stage.output:
            segs.append(f"output: {stage.output}")
        stage.task = " ".join(segs)
    return stage


def parse_plan(plan_source: dict | list | str | os.PathLike) -> list[Stage]:
    """统一入口：识别输入类型（dict/list / 文件路径 / md 文本）。

    - dict/list → JSON 装载；
    - 存在的文件路径 → 按扩展名 .json 装载、其余走 md 解析器；
    - 其余字符串 → 视为 md 文本走解析器。
    """
    if isinstance(plan_source, (dict, list)):
        return load_json_plan(plan_source)

    s: str
    if isinstance(plan_source, os.PathLike):
        s = os.fspath(plan_source)
    else:
        s = str(plan_source)

    if os.path.isfile(s):
        with open(s, encoding="utf-8") as f:
            content = f.read()
        ext = os.path.splitext(s)[1].lower()
        if ext == ".json":
            try:
                data = json.loads(content)
            except json.JSONDecodeError as e:
                raise ValueError(f"方案文件 JSON 解析失败: {e}") from e
            return load_json_plan(data)
        return parse_md_plan(content)

    return parse_md_plan(s)
