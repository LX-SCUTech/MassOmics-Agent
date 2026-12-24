"""会话工作流状态机：网页编排 A → 确认 → B → C。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from web_frontend.backend.agent_intent import (
    B_RERUN_RE,
    classify_frontend_intent,
    intent_text,
)

WAITING_INPUT = "WAITING_INPUT"
PLANNING = "PLANNING"
AWAITING_APPROVAL = "AWAITING_APPROVAL"
EXECUTING = "EXECUTING"
REPORTING = "REPORTING"
COMPLETED = "COMPLETED"
PARTIAL = "PARTIAL"
FAILED = "FAILED"
CANCELLING = "CANCELLING"

WorkflowStatus = Literal[
    "WAITING_INPUT",
    "PLANNING",
    "AWAITING_APPROVAL",
    "EXECUTING",
    "REPORTING",
    "COMPLETED",
    "PARTIAL",
    "FAILED",
    "CANCELLING",
]

ChatAction = Literal[
    "chat",
    "plan",
    "execute",
    "report",
    "visual",
    "refuse_unconfirmed",
    "refuse_visual_early",
    "clarify",
    "remind_confirm",
    "remind_rerun",
]

STATUS_LABELS_ZH = {
    WAITING_INPUT: "等待输入",
    PLANNING: "正在规划",
    AWAITING_APPROVAL: "待确认计划",
    EXECUTING: "正在执行分析",
    REPORTING: "正在出图/写报告",
    COMPLETED: "已完成",
    PARTIAL: "部分完成",
    FAILED: "执行失败",
    CANCELLING: "正在取消",
}

_CONFIRM_RE = re.compile(
    r"(?:"
    r"确认计划|确认执行|同意(?:本|该|此)?计划|按此执行|按这个执行|批准执行|"
    r"可以执行|开始执行|"
    r"confirm(?:\s+the)?\s+plan|approve(?:\s+the)?\s+plan"
    r")",
    re.IGNORECASE,
)

_START_WITHOUT_CONFIRM_RE = re.compile(
    r"(?:开始分析|执行分析|开始跑|跑一遍|运行工具|跑\s*XCMS|run analysis|start agent)",
    re.IGNORECASE,
)

_PLAN_REQUEST_RE = re.compile(
    r"(?:制定计划|生成计划|分析计划|帮我分析|做一次分析|差异代谢|分析目标|"
    r"非靶向|代谢组|比较.{0,20}(?:组|对照|处理)|Control|Treatment)",
    re.IGNORECASE,
)

_REVISION_RE = re.compile(
    r"(?:"
    r"(?:修订|修改|调整|更改|改动|改一下)(?:一下|当前|这个|原)?(?:分析)?(?:计划|方案)|改用|换成|增加一步|少做|"
    r"第.{0,4}步.{0,10}(?:改|删|加|换|移|取消|调整|去掉)|(?:删除|去掉|取消|调整|修改|改|删|替换)第.{0,4}步|"
    r"不要(?:做|跑|用|分子)|"
    r"(?:计划|方案).{0,8}(?:修改|调整|修订|改为|改成)|"
    r"(?:revise|modify|change|update) (?:the )?plan"
    r")",
    re.IGNORECASE,
)

_FIGURE_REVIEW_RE = re.compile(
    r"(?:加(?:上|一张|个)?|补(?:充|一张)?|改(?:成|为)|更换|去掉|取消|保留|想看|要看|画|绘制|输出|展示)"
    r"[^。！？\n]{0,60}(?:图|plot|heatmap|chart)|"
    r"(?:add|replace|remove|include|keep|draw|plot)\b[^.!?\n]{0,80}(?:plot|heatmap|chart|figure)",
    re.IGNORECASE,
)

_REPLAN_EXPLICIT_RE = re.compile(
    r"(?:重新(?:制定|生成)(?:一份|一个|分析)?(?:计划|方案)|重新规划|(?:再|重)写(?:一份|个)?计划)",
    re.IGNORECASE,
)


def normalize_status(value: str | None) -> WorkflowStatus:
    raw = (value or "").strip() or WAITING_INPUT
    if raw in STATUS_LABELS_ZH:
        return raw  # type: ignore[return-value]
    return WAITING_INPUT


def _command(text: str) -> str:
    return re.sub(r"^(?:请(?:你)?|我想|麻烦你?|please\s+)\s*", "", text, flags=re.I).rstrip(" 。.!！")


def is_plan_confirmation(user_message: str) -> bool:
    return bool(_CONFIRM_RE.fullmatch(_command(intent_text(user_message))))


_RERUN_COMMAND = re.compile(
    r"(?:(?:重新(?:运行|进行|做|执行)|重跑)(?:一遍|一次)?\s*(?:分析|原计划|当前计划|[A-Za-z][A-Za-z0-9_.-]*)?"
    r"|重新分析|从头执行|再来一遍|re-?run(?: analysis)?|run again)", re.I,
)


def session_has_result_figures(project_root: Path, storage_slug: str) -> bool:
    """仅考虑会话内用户图件和已发布的当前结果，不遍历历次尝试。"""
    from agent_c.delivery_history import active_results_root, current_delivery
    from web_frontend.backend.image_merge_registry import IMAGE_SUFFIXES
    from web_frontend.backend.session_storage import session_work_dir

    root = session_work_dir(project_root, storage_slug).resolve()
    def contains_image(folder):
        return folder.is_dir() and not folder.is_symlink() and any(
            path.suffix.lower() in IMAGE_SUFFIXES | {".svg"} and path.is_file()
            and not path.is_symlink() and not any(p.startswith(".") for p in path.relative_to(root).parts)
            and path.resolve().is_relative_to(root)
            for path in folder.rglob("*")
        )

    if any(contains_image(root / name) for name in ("edited_plots", "custom_figures", "merged_figures")):
        return True
    try:
        run = active_results_root(root)
        delivery = current_delivery(run / "agent_c_output")
        if delivery and delivery.is_relative_to(root) and contains_image(delivery / "figures"):
            return True
        for name in ("plan_final.json", "artifact_manifest.json"):
            if not (run / name).is_file():
                return False
        from agent_c.results_inventory import inventory_results
        return any(Path(item["path"]).suffix.lower() in IMAGE_SUFFIXES | {".svg"}
                   for item in inventory_results(run)["files"])
    except (OSError, ValueError):
        return False


def session_has_locked_plan(project_root: Path, storage_slug: str) -> bool:
    """是否已有可执行的锁定计划。"""
    from web_frontend.backend.plan_lock import validate_plan_lock
    from web_frontend.backend.session_storage import session_work_dir

    output_root = session_work_dir(project_root, storage_slug)
    try:
        validate_plan_lock(output_root)
        return True
    except ValueError:
        return False


def volcano_request(user_message: str) -> str:
    from agent_c.plotting.volcano_instruction import volcano_action
    return volcano_action(intent_text(user_message))


_NEGATION = r"(?:先别|不要|不用|不必|无需|暂不|不想|别|不|do not |don.t )\s*(?:再|重新)?"
_NO_REVISION = re.compile(
    _NEGATION + r"(?:修改|调整|修订|改动?|更改|重写|重新规划|规划|删除|去掉|替换|换成|改用|revise|modify|change)"
    r"(?=\s*(?:一下|当前|原|这个|分析)?(?:计划|方案|步骤|第.{0,4}步|(?:the )?plan)|[，,。；;\s]|$)"
    r"|(?:计划|方案|第.{0,4}步)\s*" + _NEGATION + r"(?:改|调整|修订|删|换)", re.I,
)
_NO_RUN = re.compile(_NEGATION + r"(?:分析|运行|执行|重跑|启动|确认|开始|生成报告|写报告|重写报告|批准|run|confirm|approve)", re.I)


def is_plan_revision(user_message: str) -> bool:
    text = intent_text(user_message)
    if _NO_REVISION.search(text):
        return False
    text = re.sub(r"(?:标题|图注)\s*换成", "", text)
    return bool(_REVISION_RE.search(text) or _REPLAN_EXPLICIT_RE.search(text)
                or volcano_request(text) == "refilter")


def route_chat_action(
    status: str | None,
    user_message: str,
    *,
    has_result_figures: bool = False,
    has_locked_plan: bool = False,
) -> ChatAction:
    """按会话阶段决定走 A / B / C / 拒绝 / 闲聊。"""
    st = normalize_status(status)
    text = intent_text(user_message)
    intent = classify_frontend_intent(user_message)
    visual = intent == "c_visual"
    if st in {EXECUTING, CANCELLING, PLANNING, REPORTING}:
        return "chat"

    if _NO_REVISION.search(text):
        return "clarify"
    request = volcano_request(text)
    if request == "refilter":
        return "plan"
    explicit_plan = bool(_REPLAN_EXPLICIT_RE.search(text) or
                         (_REVISION_RE.search(text) and re.search(r"计划|方案|步骤|第.{0,4}步|\bplan\b", text, re.I)))
    if request == "clarify" and not explicit_plan and (st != WAITING_INPUT or visual):
        return "clarify"
    if request == "reference" and not explicit_plan and has_result_figures and st != AWAITING_APPROVAL:
        return "visual"

    confirmation = is_plan_confirmation(text)
    rerun = _RERUN_COMMAND.fullmatch(_command(text))
    if confirmation:
        if st == AWAITING_APPROVAL or (st in {FAILED, COMPLETED, PARTIAL} and has_locked_plan):
            return "execute"
        return "chat"

    revision = is_plan_revision(text)
    if re.search(r"(?:吗|么|如何|为什么|能否|是否|怎么|[?？])", text) and (
        revision or _CONFIRM_RE.search(text) or B_RERUN_RE.search(text)
        or intent == "c_report" or _START_WITHOUT_CONFIRM_RE.search(text)
    ):
        return "clarify"
    if _NO_RUN.search(text) and not explicit_plan:
        return "clarify"
    if st == AWAITING_APPROVAL and re.search(r"(?:改成|替换为|替换成|换成|增加|删除|去掉|取消).{0,16}(?:分析|步骤|工具|检测|网络|注释|富集|统计|预处理|PCA|HCA)", text, re.I) and "标题" not in text:
        return "plan"
    if (st == AWAITING_APPROVAL and _FIGURE_REVIEW_RE.search(_CONFIRM_RE.sub("", text))
            and not (visual and "标题" in text)):
        return "plan"
    if revision and (not visual or explicit_plan):
        return "plan"
    if visual and not _CONFIRM_RE.search(text):
        return "visual" if has_result_figures or st in {COMPLETED, PARTIAL} else "refuse_visual_early"
    if _CONFIRM_RE.search(text) or (
        not rerun and (B_RERUN_RE.search(text) or _START_WITHOUT_CONFIRM_RE.search(text))
        and not _START_WITHOUT_CONFIRM_RE.fullmatch(_command(text))
        and intent != "c_report"
    ):
        if st == AWAITING_APPROVAL and _START_WITHOUT_CONFIRM_RE.search(text):
            return "refuse_unconfirmed"
        if st != WAITING_INPUT or _CONFIRM_RE.search(text):
            return "clarify"
    if st == AWAITING_APPROVAL and _START_WITHOUT_CONFIRM_RE.search(text):
        return "refuse_unconfirmed"
    if intent == "c_report":
        return "report"
    if st == AWAITING_APPROVAL:
        if intent in {"b_analysis", "c_from_results"} or _PLAN_REQUEST_RE.search(text):
            return "remind_confirm"
        return "chat"
    if st in {COMPLETED, PARTIAL, FAILED}:
        if _START_WITHOUT_CONFIRM_RE.fullmatch(_command(text)) and not rerun:
            return "remind_rerun" if has_locked_plan else "plan"
        if rerun:
            if st == FAILED and not has_locked_plan:
                return "plan"
            return "execute"
        if intent == "b_analysis" and has_locked_plan and _PLAN_REQUEST_RE.search(text):
            return "remind_rerun"
        if intent == "c_from_results" and not _PLAN_REQUEST_RE.search(text) and st != FAILED:
            return "report"
    if intent in {"b_analysis", "c_from_results"} or _PLAN_REQUEST_RE.search(text):
        return "plan"
    return "chat"


def report_status(report):
    return {"ok": COMPLETED, "partial": PARTIAL}.get((report or {}).get("status"), FAILED)
