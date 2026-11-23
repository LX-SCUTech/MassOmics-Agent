"""M14 方案修订模块：用户意见驱动的单 LLM 修订（D-05）+ 修订后程序化校验（FR-A.9）。

输入 = 原方案（tasks）+ 用户修改意见（自由文本）+ 上下文（PIPELINE_TEMPLATE /
Skill / 工具注册表）。仅一次 LLM 调用路径（不重跑双 LLM 交叉验证，D-05）；
修订结果经 M3 程序化校验后交 M12 重新渲染展示（FR-A.4）。

对外接口：
    revise_plan(original_tasks, feedback, *, llm_client, prompt_generator,
                run_output_dir=None, skill_context="", metadata=None,
                registry=None, max_retries=2) -> dict
        -> {"tasks": [...], "validation": {"passed", "issues", "stage_results"},
            "revision_note", "llm_calls"}
    validate_revised_plan(tasks, *, registry=None, run_output_dir="") -> dict
        -> {"passed": bool, "issues": list[str], "stage_results": list[dict]}

设计说明：
- 修订 prompt 复用规划体系（PIPELINE_TEMPLATE 约束 + M8 工具清单 + Skill 上下文 +
  原方案 JSON + 用户意见），输出固定格式 {"plan": [...]}，与 plan_prompt 的 JSON 契约一致。
- LLM 输出后处理镜像 agent 后处理：JSON 块提取（含 \\' 转义修复）、字段校验、
  清理（内心独白 / 空条目）并重新编号；被清理条目记入问题清单，不静默丢弃（T14.6）。
- 程序化校验复用 M3 validate_stage（工具存在性 / 参数约束 / 依赖定位），无新增校验逻辑。
- 单 LLM 调用不可解析时最多重试 max_retries 次，仍失败抛 PlanRevisionError。
"""

from __future__ import annotations

import json
import re
from typing import Any

from src.pipeline_template import PIPELINE_TEMPLATE
from src.plan_parser import Stage
from src.plan_validation import validate_stage
from src.tool_registry import get_tool_registry

# 与 agent._clean_and_validate_plan 对齐的 LLM 内心独白检测模式。
_MONOLOGUE_PATTERNS = [
    r"So\s+Stage\s+\d+\s+is\s+omitted",
    r"this stage is\s+\*+\s*omitted",
    r"Correction:",
    r"But wait",
    r"Re-evaluating",
    r"Final plan has\s+\d+\s+stages",
    r"no\s+FBMN\s+stage",
    r"Confirmed\.",
    r"therefore.*omit",
    r"this stage is\s+\*optional\*",
]
_MONOLOGUE_RE = re.compile("|".join(_MONOLOGUE_PATTERNS), re.IGNORECASE)

# 阶段编号前缀：用于重编号时剥离旧序号并捕获阶段名（对齐 plan_renderer._PREFIX_RE）。
_STAGE_PREFIX_RE = re.compile(r"^Stage\s+\d+\s*[:.\-—–]\s*(.+)", re.IGNORECASE)

_RETRY_HINT = (
    "Your previous output was not valid JSON. Respond with ONLY valid JSON matching "
    'the fixed format: {"plan": [...]}. Do not add any other text.'
)


class PlanRevisionError(ValueError):
    """方案修订错误：原方案/反馈非法，或 LLM 输出经重试仍不可解析。"""


def _extract_json(response: str) -> Any | None:
    """提取响应中的 JSON 内容（镜像 agent._extract_json，含 \\' 转义修复）。

    ① 整体已是合法 JSON（对象/数组）直接解析；
    ② 否则截取大括号对象；失败再截取 JSON 数组；
    ③ 含 \\' 转义的非法 JSON 做一次修复重试；均失败返回 None。
    """
    if not response:
        return None
    try:
        return json.loads(response.strip())
    except json.JSONDecodeError:
        pass
    candidates: list[str] = []
    start = response.find("{")
    end = response.rfind("}") + 1
    if start >= 0 and end > start:
        candidates.append(response[start:end])
    start = response.find("[")
    end = response.rfind("]") + 1
    if start >= 0 and end > start:
        candidates.append(response[start:end])
    for json_str in candidates:
        try:
            return json.loads(json_str)
        except json.JSONDecodeError:
            try:
                return json.loads(json_str.replace("\\'", "'"))
            except json.JSONDecodeError:
                continue
    return None


def _extract_tasks(parsed: Any) -> list[Any] | None:
    """从解析结果提取阶段列表：{'plan': [...]} / {'stages': [...]} / 裸数组。

    解析结果不含任何阶段列表时返回 None（触发重试）。
    """
    if isinstance(parsed, dict):
        for key in ("plan", "stages"):
            val = parsed.get(key)
            if isinstance(val, list):
                return val
        return None
    if isinstance(parsed, list):
        return parsed
    return None


def _clean_and_validate_plan(raw_tasks: list[Any], issues: list[str]) -> list[dict[str, Any]]:
    """清洗 LLM 原始输出（镜像 agent._clean_and_validate_plan），删除项记入 issues。

    丢弃：非 dict、缺 stage、task 含内心独白、task 为空、
    expected_output 与 quality_check 均为空；剩余条目按 "Stage N: 名称" 重新编号。
    """
    cleaned: list[dict[str, Any]] = []
    for i, entry in enumerate(raw_tasks):
        idx = f"阶段 {i + 1}"
        if not isinstance(entry, dict):
            issues.append(f"{idx}: 不是 dict（实际 {type(entry).__name__}），已忽略")
            continue
        stage_raw = str(entry.get("stage") or "").strip()
        task = str(entry.get("task") or "").strip()
        expected = str(entry.get("expected_output") or "").strip()
        quality = str(entry.get("quality_check") or "").strip()
        if not stage_raw:
            issues.append(f"{idx}: 缺少 'stage' 字段，已忽略")
            continue
        if _MONOLOGUE_RE.search(task):
            issues.append(f"{idx} [{stage_raw}]: task 含 LLM 内心独白，已忽略")
            continue
        if not task:
            issues.append(f"{idx} [{stage_raw}]: task 为空，已忽略")
            continue
        if not expected and not quality:
            issues.append(f"{idx} [{stage_raw}]: expected_output 与 quality_check 均为空，已忽略")
            continue
        cleaned.append(entry)

    for new_idx, entry in enumerate(cleaned):
        old = str(entry.get("stage") or "")
        name_match = _STAGE_PREFIX_RE.match(old)
        name = name_match.group(1).strip() if name_match else old.strip()
        if not name:
            issues.append(f"阶段 {new_idx + 1} [{old}]: stage 缺少阶段名")
            name = old.strip() or "(unnamed)"
        entry["stage"] = f"Stage {new_idx + 1}: {name}"
    return cleaned


def _format_tools_info(registry: dict[str, Any]) -> list[dict[str, Any]]:
    """M8 注册表 → prompt 的工具清单（name/category/default_params 紧凑摘要）。"""
    out = [
        {
            "name": name,
            "category": info.get("category", "unknown"),
            "default_params": info.get("defaults") or {},
        }
        for name, info in registry.items()
    ]
    return sorted(out, key=lambda t: t["name"])


def _format_template_constraints() -> str:
    """PIPELINE_TEMPLATE → 人类可读约束文本（阶段 valid_tools + 参数约束 + 工具覆盖）。"""
    lines: list[str] = ["—— Pipeline stage template（工具与参数约束）——"]
    for s in PIPELINE_TEMPLATE.get("stages", []):
        lines.append(
            f"  Stage {s.get('id')} {s.get('name')}: "
            f"valid_tools={s.get('valid_tools') or []}, key_params={s.get('key_params') or {}}"
        )
    constraints = PIPELINE_TEMPLATE.get("parameter_constraints", {})
    lines.append("—— Global parameter constraints ——")
    for pname, c in constraints.items():
        if pname == "tool_overrides":
            continue
        lines.append(f"  {pname}: {c}")
    tool_overrides = constraints.get("tool_overrides") or {}
    if tool_overrides:
        lines.append("—— Tool-specific parameter overrides（优先于全局约束）——")
        for tool, params in tool_overrides.items():
            lines.append(f"  {tool}: {params}")
    return "\n".join(lines)


def _build_revision_prompt(
    original_tasks: list[dict[str, Any]],
    feedback: str,
    *,
    metadata: dict[str, Any] | None,
    tools_info: list[dict[str, Any]],
    constraints_text: str,
    skill_context: str,
    outputspace: str,
    goal: str,
) -> dict[str, Any]:
    """组装修订 prompt：原方案 + 用户意见 + 模板/Skill/工具上下文（T14.2）。

    返回固定格式 dict prompt（对齐 plan_prompt 的 JSON 契约：{"plan": [...]}）。
    """
    meta = metadata or {}
    prompt: dict[str, Any] = {
        "role": (
            "You are a Metabolomics Expert. A human reviewer gave revision feedback on a "
            "structured analysis plan. Revise the plan accordingly and return the FULL "
            "revised plan as JSON."
        ),
        "rules": [
            "You should only respond in JSON format with the fixed format below.",
            "Your JSON response should only be enclosed in double quotes and you can "
            "have only one JSON in your response.",
            "You should not write anything else except for your JSON response.",
            "Revise the ORIGINAL PLAN strictly according to the USER REVISION FEEDBACK, "
            "which has the highest priority.",
            "Preserve every stage the user did NOT ask to change: keep stage, mode, task, "
            "parameters, expected_output, quality_check, literature_source verbatim.",
            "If the feedback asks to remove a stage, DELETE the entire entry.",
            "If the feedback asks to add or change a stage, only use registered tools "
            "from 'available tools information'.",
            "Every tool parameter MUST be within the bounds of 'Pipeline template "
            "parameter constraints'. If a user-suggested value is out of range, clamp it "
            "to the nearest valid value.",
            "Every plan entry MUST have non-empty task, expected_output, quality_check, "
            "and a parameters JSON object.",
            "mode MUST be one of: 'literature', 'standard', 'comparison'. Keep the "
            "existing mode unless the feedback changes it.",
            "literature_source carries the RAG methodology context — preserve citations "
            "unless the feedback changes the tool/parameter provenance.",
            "Output the FULL revised plan array — not only the stages you changed.",
        ],
        "🎯 USER INSTRUCTION": goal or "(未提供实验目标)",
        "ORIGINAL PLAN (current version — revise this)": json.dumps(
            original_tasks, ensure_ascii=False, indent=2
        ),
        "🎯 USER REVISION FEEDBACK (must be applied — highest priority)": feedback,
        "available tools information": tools_info,
        "Pipeline template parameter constraints": constraints_text,
        "outputspace": outputspace,
        "fixed format for JSON response": {
            "plan": [
                {
                    "stage": "stage number and name, e.g. 'Stage 1: Format Conversion'",
                    "mode": "one of: 'literature', 'standard', 'comparison'",
                    "literature_source": "if mode=literature: REQUIRED citation from RAG. "
                    "Omit if mode=standard.",
                    "task": "detailed description: use [exact_tool_name] to do [task], "
                    "input from [source] output to [destination]",
                    "parameters": "JSON object of structured tool parameters; keys/values "
                    "MUST match the 'task' text.",
                    "expected_output": "what files and key metrics should be generated.",
                    "quality_check": "MACHINE-VERIFIABLE checks only (file existence, "
                    "CSV row counts, numeric ranges).",
                }
            ]
        },
    }
    if skill_context:
        skill_key = "🎯 Skill: Scenario-Specific Parameter Consensus (MATCHED, equal priority with RAG)"
        prompt[skill_key] = skill_context
    if meta.get("data_list"):
        prompt["input data"] = meta["data_list"]
    metadata_csv = meta.get("metadata_csv") or meta.get("metadata_path")
    if metadata_csv:
        prompt["metadata_file_path"] = metadata_csv
    metadata_description = meta.get("metadata_description")
    if metadata_description:
        prompt["metadata_description"] = metadata_description
    return prompt


def _generate_with_retry(
    llm_client: Any,
    prompt: dict[str, Any],
    max_retries: int = 2,
) -> tuple[list[Any], str, int]:
    """单 LLM 调用（D-05）：输出不可解析时最多重试 max_retries 次。

    Returns:
        (tasks, raw_response, attempts)：attempts 为实际 LLM 调用次数。
    重试仍失败抛 PlanRevisionError。
    """
    messages: list[dict[str, str]] = [{"role": "user", "content": str(prompt)}]
    last_error = ""
    for _ in range(max_retries + 1):
        resp = llm_client.think(messages)
        if resp is None:
            last_error = "LLM 无响应（返回 None）"
            messages.append({"role": "user", "content": _RETRY_HINT})
            continue
        raw = str(resp).strip()
        if not raw:
            last_error = "LLM 返回空文本"
            messages.append({"role": "user", "content": _RETRY_HINT})
            continue
        tasks = _extract_tasks(_extract_json(raw))
        if tasks is not None:
            return tasks, raw, len(messages)
        last_error = "LLM 输出无法解析为固定 JSON 格式 {'plan': [...]}"
        messages.append({"role": "user", "content": _RETRY_HINT})
    raise PlanRevisionError(f"方案修订失败：{last_error}（已尝试 {max_retries + 1} 次）")


def validate_revised_plan(
    tasks: list[dict[str, Any]],
    *,
    registry: dict[str, Any] | None = None,
    run_output_dir: str = "",
) -> dict[str, Any]:
    """FR-A.9 修订后程序化校验（复用 M3 validate_stage，无新增校验逻辑）。

    检查工具解析 / 工具存在性（FR-2.1）/ 参数越界（FR-2.2）/ 依赖定位（FR-2.3）/
    输出目录规范化（FR-2.4）。

    Returns:
        {"passed": bool, "issues": list[str], "stage_results": list[dict]}
        issues 为人类可读问题清单，供 M13 展示给用户。
    """
    reg = registry if registry is not None else get_tool_registry()
    issues: list[str] = []
    stage_results: list[dict[str, Any]] = []
    for i, item in enumerate(tasks):
        idx = f"阶段 {i + 1}"
        if not isinstance(item, dict):
            issues.append(f"{idx}: 不是 dict（实际 {type(item).__name__}），无法校验")
            continue
        if not str(item.get("stage") or "").strip():
            issues.append(f"{idx}: 缺少 'stage' 字段")
        stage_label = str(item.get("stage") or "").strip() or idx
        try:
            stage = Stage.from_dict(item)
        except ValueError as e:
            issues.append(f"{idx} [{stage_label}]: 字段非法 — {e}")
            continue
        vs = validate_stage(stage, registry=reg, run_output_dir=run_output_dir)
        if vs.needs_llm_fallback:
            issues.append(f"{idx} [{stage_label}]: 无法解析工具名（task 未含已注册工具），需 LLM 兜底")
        if vs.skipped:
            issues.append(f"{idx} [{stage_label}]: {vs.skip_reason or '阶段被跳过'}")
        for w in vs.warnings:
            issues.append(f"{idx} [{stage_label}]: {w}")
        stage_results.append(vs.to_dict())
    return {"passed": not issues, "issues": issues, "stage_results": stage_results}


def revise_plan(
    original_tasks: list[dict[str, Any]],
    feedback: str,
    *,
    llm_client: Any,
    prompt_generator: Any,
    run_output_dir: str | None = None,
    skill_context: str = "",
    metadata: dict[str, Any] | None = None,
    registry: dict[str, Any] | None = None,
    max_retries: int = 2,
) -> dict[str, Any]:
    """用户意见驱动的单 LLM 修订（D-05）+ 修订后程序化校验（FR-A.9）。

    Args:
        original_tasks: 原方案（阶段 dict 列表）。
        feedback: 用户自由文本修改意见（必填，不能为空）。
        llm_client: 复用 LLM 客户端（含 think(messages) -> str，可 mock）。
        prompt_generator: 复用 PromptGenerator 实例（仅取共享上下文属性，可 mock）。
        run_output_dir: 本次运行根目录（可选，用于输出目录规范化提示）。
        skill_context: 触发器匹配的场景 Skill 文本（可选，与 RAG 平级的上下文）。
        metadata: 可选实验上下文 dict（goal/goal_description、data_list、
                  metadata_csv/metadata_path、metadata_description）。
        registry: M8 注册表（默认懒加载真实注册表；测试注入假注册表）。
        max_retries: LLM 输出不可解析时的重试次数（默认 2）。

    Returns:
        dict: {
            "tasks": 修订后（清洗后）方案，供 M12 重新渲染；
            "validation": {"passed", "issues", "stage_results"}；
            "revision_note": 修订说明（供 M13 写入 plan_review_log.json）；
            "llm_calls": 实际 LLM 调用次数（D-05 常规为 1）。
        }
        校验失败时 validation["passed"]=False 且 tasks 仍保留修订方案，供用户查看。
    """
    if not isinstance(original_tasks, list) or not original_tasks:
        raise PlanRevisionError("原方案不能为空（须为阶段 dict 列表）")
    if not isinstance(feedback, str) or not feedback.strip():
        raise PlanRevisionError("用户修改意见不能为空")

    meta = metadata or {}
    reg = registry if registry is not None else get_tool_registry()

    # —— 组装修订 prompt：原方案 + 意见 + 模板/Skill/工具上下文（T14.2）——
    goal = str(
        meta.get("goal")
        or meta.get("goal_description")
        or (getattr(prompt_generator, "goal_description", None) if prompt_generator is not None else None)
        or ""
    )
    output_base = run_output_dir or (
        getattr(prompt_generator, "outputspace", None) if prompt_generator is not None else None
    ) or ""
    outputspace = (
        f"All output files MUST go under {output_base}/<category>/<tool_name>/."
        if output_base
        else "Output directory not provided."
    )
    prompt = _build_revision_prompt(
        original_tasks,
        feedback,
        metadata=meta,
        tools_info=_format_tools_info(reg),
        constraints_text=_format_template_constraints(),
        skill_context=skill_context,
        outputspace=outputspace,
        goal=goal,
    )

    # —— 单 LLM 生成（D-05，不可解析最多重试 max_retries 次）——
    raw_tasks, _raw_response, llm_calls = _generate_with_retry(
        llm_client, prompt, max_retries=max_retries
    )

    # —— JSON 后处理清理（复用 agent 后处理语义），删除项记入 issues ——
    issues: list[str] = []
    tasks = _clean_and_validate_plan(raw_tasks, issues)

    # —— 修订后程序化校验（FR-A.9，复用 M3）——
    validation = validate_revised_plan(
        tasks, registry=reg, run_output_dir=run_output_dir or ""
    )
    all_issues = issues + validation["issues"]
    return {
        "tasks": tasks,
        "validation": {
            "passed": not all_issues,
            "issues": all_issues,
            "stage_results": validation["stage_results"],
        },
        "revision_note": "已按用户修改意见完成 A 侧单 LLM 修订（D-05），修订后方案待审核展示。",
        "llm_calls": llm_calls,
    }
