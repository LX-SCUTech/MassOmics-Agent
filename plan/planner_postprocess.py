"""规划后处理 —— 按所选方法 Skill 的声明修正工具选择、补齐步骤。

最小侵入性设计，不影响 MOA 的智能推理。本模块**不含任何具体论文/品种知识**：
它只读"本次选中的 SKILL.md 声明了哪些 MCP 工具与参数"，据此决定偏好与补全。

硬约束（20260915）：
  任何确定性改写都必须先经 `plan.type_repair` 的类型图校验。
  - 工具替换（apply_tool_correction）：只在候选的**输出类型能满足直接下游**时替换，
    否则保留原工具并把原因写进 selection_basis，交由校验器报错。
  - 步骤注入（ensure_skill_workflow_completeness）：只在**真的存在 MGF 上游**时才注入
    library_matching / network_analysis，避免注入注定 skipped/failed 的步骤。
"""

from .skill_loader import declared_tools, tool_stage
from .type_repair import apply_tool_choice, choose_tool
from .runtime_capabilities import inspect_tool
from .tool_decisions import mark_changed_decisions
from copy import deepcopy

# 需要 MS2 谱图作为输入的下游 stage。skill 只要声明了其中之一，峰检测步就必须能产出 MGF，
# 否则这些步骤注定失败。这是类型契约事实，与具体 skill 无关。
MS2_CONSUMER_STAGES = frozenset(
    {"library_matching", "unknown_identification", "network_analysis"}
)

MS2_WORKFLOW_REQUIREMENT = {
    "step": None,
    "tool": "skill-declared MS2 consumer",
    "parameter": "input_mgf",
    "artifact_type": "mgf_file",
}


def _note(revised_dict: dict, text: str) -> None:
    revised_dict.setdefault("method_trace", {}).setdefault("selection_basis", []).append(text)


def apply_tool_correction(revised_dict: dict, saved_applied_skill: str | list[str] = None,
                          *, skill_declarations: dict[str, dict] | None = None) -> dict:
    """按硬契约筛选 Skill 提到的候选；顺序不是科学偏好。

    原工具可行时保持 A 选择；多个可行替代交 A，只有唯一硬契约路线才改写。
    skill 未声明任何 feature_detection 工具时不做任何改写。
    若 skill 同时声明了需要 MS2 的下游（库匹配/未知物鉴定/分子网络），
    则要求峰检测步能产出 MGF——这条约束由类型图判定，不看是哪个 skill。
    """
    # List calls are one phase of a batch; the host marks freshness after all phases.
    batched = isinstance(saved_applied_skill, list)
    skills = list(dict.fromkeys(saved_applied_skill if batched else [saved_applied_skill or ""]))
    declared = {}
    for skill in skills:
        declarations = skill_declarations[skill] if skill_declarations is not None else declared_tools(skill)
        for tool, parameters in declarations.items():
            merged = declared.setdefault(tool, {})
            for parameter, value in (parameters or {}).items():
                merged.setdefault(parameter, value)
    before_plan = deepcopy(revised_dict)
    if not declared:
        return revised_dict

    preferences = [tool for tool in declared if tool_stage(tool) == "feature_detection"]
    if not preferences:
        return revised_dict

    needs_ms2 = any(step.get("stage") in MS2_CONSUMER_STAGES for step in revised_dict.get("steps", []))
    extra_requirements = [MS2_WORKFLOW_REQUIREMENT] if needs_ms2 else []

    steps = revised_dict.get("steps", [])
    if not isinstance(steps, list) or not steps:
        return revised_dict

    for position, step in enumerate(steps):
        if not isinstance(step, dict) or str(step.get("stage") or "") != "feature_detection":
            continue
        before = [str(tool) for tool in step.get("tools") or []]
        choice = choose_tool(
            steps,
            position,
            list(dict.fromkeys([*before, *preferences])),
            extra_requirements=extra_requirements,
            runtime_facts={tool: inspect_tool(tool).to_dict()
                           for tool in dict.fromkeys([*before, *preferences])},
        )
        if choice.get("changed"):
            applied = apply_tool_choice(step, choice)
            display = (step.get("tools") or [""])[0]
            skill_params = declared.get(display) or {}
            if skill_params:
                parameters = step.setdefault("tool_parameters", {})
                parameters[display] = {**skill_params, **(parameters.get(display) or {})}
            note = (
                f"工具选择经类型图校验: 步骤{step.get('step_number')} "
                f"{', '.join(before)} → {', '.join(step.get('tools') or [])}"
                f"（候选取自 skill {saved_applied_skill} 声明及执行目录，"
                "候选必须同时满足下游输入类型"
                + ("与 MS2 需求" if needs_ms2 else "")
                + "，仅唯一可行路线允许确定性修复）"
            )
            if applied.get("dropped_params"):
                note += f"；已剔除不属于新工具的参数 {applied['dropped_params']}"
            if skill_params:
                note += f"；已按 skill 注入 {display} 的参数"
            _note(revised_dict, note)
        elif choice.get("tool") is None:
            _note(
                revised_dict,
                f"警告: 步骤{step.get('step_number')} 的峰检测工具没有满足下游的候选: "
                f"{choice.get('reason')}；保留原工具交由校验器处理",
            )
    if not batched:
        mark_changed_decisions(before_plan, revised_dict)
    return revised_dict


def ensure_skill_workflow_completeness(revised_dict: dict, saved_applied_skill: str | list[str] = None,
                                       *, skill_texts: dict[str, str] | None = None) -> dict:
    """Expose omitted methods to A instead of silently appending scientific steps."""
    if saved_applied_skill:
        from .planner_extension import inject_skill_parameters
        if skill_texts is None:
            revised_dict = inject_skill_parameters(revised_dict, saved_applied_skill)
        else:
            revised_dict = inject_skill_parameters(revised_dict, saved_applied_skill, skill_texts=skill_texts)
    return revised_dict
