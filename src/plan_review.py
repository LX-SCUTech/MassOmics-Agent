"""M13 审核门模块：主流程 plan_phase 与 execution_phase 之间的用户审核门（D-08）。

终端分级展示 md 方案（FR-A.2）、处理用户命令（同意/意见/编辑/取消/帮助，
FR-A.3）、驱动修订循环（D-06 无上限可取消）、维护审核留痕
`plan_review_log.json`（FR-A.7，结构见 design §5.3），批准后经 M2
`parse_md_plan` 解析为 Stage 列表提交 B（FR-A.10）。**仅主流程生效**（D-09）：
`run_executor.py` / `run_regression_v2.py` 不经过本模块，行为不变。

审核门为纯编排，零新增校验逻辑（FR-A.9）：编辑提交后的程序化校验全部复用
M2 `parse_md_plan` + M3 `validate_stage`（内部复用 `is_registered` /
`validate_params_against_template` / 依赖定位），不引入第二套校验。

对外接口：
    ReviewOutcome                          — 审核结论（approved / aborted，含批准后方案）
    render_and_save_plan(tasks, run_output_dir, ...) -> str   # M12 渲染 + 落盘（T12.6）
    validate_edited_md(md_text, ...) -> dict                   # 编辑后程序化校验（FR-A.9）
    run_review_gate(...) -> ReviewOutcome                      # 审核门主循环（Agent.run 调用）
"""

from __future__ import annotations

import datetime
import difflib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.plan_parser import Stage, parse_md_plan
from src.plan_renderer import render_tasks_to_md
from src.plan_validation import validate_stage
from src.tool_registry import get_tool_registry

# —— 命令别名（FR-A.3：中文 / 英文均支持）——
_APPROVE_CMDS = {"同意", "approve"}
_EDIT_CMDS = {"编辑", "edit"}
_ABORT_CMDS = {"取消", "abort"}
_HELP_CMDS = {"帮助", "help"}

# 分页行数（FR-A.2 友好分页，非一次刷屏）
_PAGE_LINES = 40

_HELP_TEXT = """── 审核门命令 ──────────────────────────────────────────
  同意 / approve    批准当前方案，进入执行阶段（B）
  编辑 / edit       打开 analysis_plan.md 直接编辑，保存后程序化校验
  取消 / abort      终止本次运行（二次确认后生效，不进入 B/C）
  帮助 / help       显示本帮助
  其他任意文本      作为修改意见，交 A 单 LLM 修订后重新展示
  空行              重新显示方案摘要
──────────────────────────────────────────────────────"""

InputFn = Callable[[str], str]
EditFn = Callable[[str, str], str]


@dataclass
class ReviewOutcome:
    """审核门结论（FR-A.10）：`approved` / `aborted`，含批准后方案。

    `tasks` 为批准后方案（阶段 dict 列表），经 `Stage.to_dict()` 转换，
    字段与 plan_phase 产出一致（stage/mode/literature_source/task/parameters/
    expected_output/quality_check，md 显式 tool/input/output 原样带回），
    `execution_phase` 可直接消费（`execute_plan` 内部 `Stage.from_dict`）。
    """

    outcome: str = "aborted"  # "approved" | "aborted"
    tasks: list[dict[str, Any]] | None = None
    stages: list[Stage] | None = None
    plan_review_log_path: str | None = None
    approved_plan_md: str | None = None
    approved_plan_json: str | None = None
    message: str = ""


# ======================================================================
# 基础工具函数
# ======================================================================


def _now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _is_interactive() -> bool:
    """stdin 是否 TTY：非交互 / piped 输入自动续页（测试与 e2e 不挂起）。"""
    try:
        return bool(sys.stdin.isatty())
    except (AttributeError, OSError):
        return False


def _read_line(input_fn: InputFn | None, prompt: str) -> str | None:
    """读取一行命令；EOF 返回 None。"""
    if input_fn is not None:
        try:
            return input_fn(prompt)
        except EOFError:
            return None
    try:
        return input(prompt)
    except EOFError:
        return None


def _make_diff(before: str, after: str) -> str:
    """简单行级 diff（编辑留痕用，edit_diff）。"""
    if before == after:
        return ""
    diff = list(
        difflib.unified_diff(
            before.splitlines(),
            after.splitlines(),
            fromfile="before",
            tofile="after",
            lineterm="",
        )
    )
    return "\n".join(diff)


def _make_default_edit(input_fn: InputFn | None) -> EditFn:
    """默认编辑器：`$EDITOR` 环境变量优先，缺省 here-doc 粘贴回退。

    真实终端建议设置 `$EDITOR`；测试注入 `edit_fn` 覆盖。
    """

    def _edit(md_text: str, path: str) -> str:
        editor = os.environ.get("EDITOR")
        if editor:
            fd, tmp = tempfile.mkstemp(suffix=".md")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(md_text)
                subprocess.call([editor, tmp])  # noqa: S603, S607 — 用户自选编辑器
                with open(tmp, encoding="utf-8") as f:
                    return f.read()
            finally:
                os.unlink(tmp)
        print("未设置 $EDITOR，请粘贴完整编辑后的 md 内容，以单独一行 EOF 结束：")
        lines: list[str] = []
        while True:
            line = _read_line(input_fn, "> ")
            if line is None or line.strip().upper() == "EOF":
                break
            lines.append(line)
        return "\n".join(lines)

    return _edit


def _top_summary(tasks: list[dict[str, Any]], goal: str, data_list: str) -> str:
    return (
        f"── 方案摘要 ────────────────────────────────\n"
        f"  目标: {goal}\n"
        f"  数据: {data_list}\n"
        f"  阶段数: {len(tasks)}\n"
        f"──────────────────────────────────────────────"
    )


def _paginated_blocks(md_text: str, page_lines: int = _PAGE_LINES) -> list[str]:
    lines = md_text.rstrip("\n").split("\n")
    return ["\n".join(lines[i : i + page_lines]) for i in range(0, len(lines), page_lines)]


def display_plan(
    md_text: str,
    *,
    tasks: list[dict[str, Any]],
    goal: str = "",
    data_list: str = "",
    input_fn: InputFn | None = None,
    interactive: bool | None = None,
) -> None:
    """终端分级展示（FR-A.2）：顶层摘要 + 逐页 md 全文（工具/参数/输入/输出/预期输出/质检）。

    交互模式每页"按回车继续"；非交互（stdin EOF / piped）自动续页不阻塞。
    """
    print(_top_summary(tasks, goal, data_list))
    interactive_flag = _is_interactive() if interactive is None else interactive
    blocks = _paginated_blocks(md_text)
    for idx, block in enumerate(blocks):
        print(block)
        if idx < len(blocks) - 1 and interactive_flag:
            _read_line(input_fn, "—— 按回车继续 —— ")


# ======================================================================
# 渲染 + 程序化校验（零新增校验逻辑，FR-A.9）
# ======================================================================


def render_and_save_plan(
    tasks: list[dict[str, Any]],
    run_output_dir: str,
    *,
    goal: str = "",
    data_list: str = "",
    date: str | None = None,
) -> str:
    """M12 渲染 + 落盘 `analysis_plan.md`（T12.6 / FR-C.1）。

    meta 与 `render_tasks_to_md` 约定一致：`goal` / `data_list` / `date`。
    """
    os.makedirs(run_output_dir, exist_ok=True)
    date_s = date or datetime.date.today().isoformat()
    md_text = render_tasks_to_md(tasks, meta={"goal": goal, "data_list": data_list, "date": date_s})
    path = os.path.join(run_output_dir, "analysis_plan.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(md_text)
    return md_text


def validate_edited_md(
    md_text: str,
    *,
    registry: dict[str, Any] | None = None,
    run_output_dir: str = "",
) -> dict[str, Any]:
    """FR-A.9 编辑提交后的程序化校验（**零新增校验逻辑**，复用 M2/M3）。

    依次校验：md 可解析（`parse_md_plan`）、阶段非空、每阶段工具为已注册
    （`validate_stage` 内部 `is_registered`）、参数在模板约束范围
    （`validate_params_against_template`）、依赖文件可定位（`validate_stage` FR-2.3）。

    Returns:
        {"passed": bool, "issues": list[str], "stages": list[Stage]}
    """
    reg = registry if registry is not None else get_tool_registry()
    try:
        stages = parse_md_plan(md_text)
    except ValueError as e:
        return {"passed": False, "issues": [f"md 解析失败: {e}"], "stages": []}
    if not stages:
        return {"passed": False, "issues": ["方案为空：md 中没有阶段"], "stages": []}
    issues: list[str] = []
    for i, st in enumerate(stages, start=1):
        label = st.stage or f"阶段 {i}"
        vs = validate_stage(st, registry=reg, run_output_dir=run_output_dir)
        if vs.needs_llm_fallback:
            issues.append(f"[{label}] 无法解析工具名（task 未含已注册工具），需 LLM 兜底")
        if vs.skipped:
            issues.append(f"[{label}] {vs.skip_reason or '阶段被跳过'}")
        for w in vs.warnings:
            issues.append(f"[{label}] {w}")
    return {"passed": not issues, "issues": issues, "stages": stages}


# ======================================================================
# 审核留痕（FR-A.7，结构见 design §5.3）
# ======================================================================


class ReviewLog:
    """`plan_review_log.json` 留痕：每轮动作追加，多轮可完整回溯。"""

    def __init__(self, run_id: str, created: str, path: str):
        self.run_id = run_id
        self.created = created
        self.path = path
        self.rounds: list[dict[str, Any]] = []
        self.final: dict[str, Any] = {}

    def add_round(
        self,
        *,
        action: str,
        feedback: str | None = None,
        plan_version: str | None = None,
        edit_diff: str | None = None,
        revision_note: str | None = None,
        validation: dict[str, Any] | None = None,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "round": len(self.rounds) + 1,
            "action": action,
            "feedback": feedback,
            "plan_version": plan_version,
            "edit_diff": edit_diff,
            "revision_note": revision_note,
            "validation": validation or {"passed": True, "issues": []},
            "timestamp": timestamp or _now_str(),
        }
        self.rounds.append(entry)
        return entry

    def set_final(
        self,
        outcome: str,
        approved_plan_md: str | None = None,
        approved_plan_json: str | None = None,
    ) -> None:
        self.final = {
            "outcome": outcome,
            "approved_plan_md": approved_plan_md,
            "approved_plan_json": approved_plan_json,
        }

    def save(self) -> str:
        payload: dict[str, Any] = {
            "run_id": self.run_id,
            "created": self.created,
            "rounds": self.rounds,
            "final": self.final,
        }
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return self.path


# ======================================================================
# 审核门主循环
# ======================================================================


class ReviewGate:
    """审核门状态机：展示 → 命令分发 → 循环（D-06 无上限可取消）。

    以类组织命令路径，共享运行上下文（run 目录 / 注册表 / 日志 / 渲染参数），
    便于测试注入与可读性。
    """

    def __init__(
        self,
        tasks: list[dict[str, Any]],
        run_output_dir: str,
        *,
        goal: str = "",
        data_list: str = "",
        llm_client: Any = None,
        prompt_generator: Any = None,
        registry: dict[str, Any] | None = None,
        skill_context: str = "",
        metadata: dict[str, Any] | None = None,
        edit_fn: EditFn | None = None,
        input_fn: InputFn | None = None,
        interactive: bool | None = None,
        max_revision_retries: int = 2,
    ):
        self.tasks = tasks
        self.run_output_dir = run_output_dir
        self.goal = goal
        self.data_list = data_list
        self.llm_client = llm_client
        self.prompt_generator = prompt_generator
        self.registry = registry if registry is not None else get_tool_registry()
        self.skill_context = skill_context
        self.metadata = metadata
        self.input_fn = input_fn
        self.interactive = _is_interactive() if interactive is None else interactive
        self.max_revision_retries = max_revision_retries
        self.edit_fn = edit_fn if edit_fn is not None else _make_default_edit(input_fn)

        self.md_path = os.path.join(run_output_dir, "analysis_plan.md")
        self.json_path = os.path.join(run_output_dir, "analysis_plan.json")
        self.log_path = os.path.join(run_output_dir, "plan_review_log.json")
        run_id = os.path.basename(run_output_dir.rstrip(os.sep)) or _now_str()
        self.log = ReviewLog(run_id, _now_str(), self.log_path)

        # 当前方案状态（md 为展示/编辑/批准的唯一来源；tasks 为修订输入基线）
        self.current_md = render_and_save_plan(
            tasks, run_output_dir, goal=goal, data_list=data_list
        )
        self.current_tasks = [dict(t) for t in tasks]
        # 当前 md 是否已通过完整程序化校验。渲染器产物结构完好置 True；
        # 编辑校验失败后置 False，阻止直接批准未通过校验的编辑版方案。
        self.current_ok = True

    # ---------- 命令路径 ----------

    def _approve(
        self,
        md_text: str,
        *,
        action: str = "approve",
        edit_diff: str | None = None,
    ) -> ReviewOutcome | None:
        """批准路径（FR-A.10）：批准版 md 存档 → parse_md_plan → 更新 tasks → 提交 B。

        返回 ReviewOutcome(approved) 或 None（未通过校验，留在循环）。
        """
        if not self.current_ok:
            # 直接编辑后未通过校验时，批准须先复核程序化校验（防止批准损坏方案）
            validation = validate_edited_md(
                md_text, registry=self.registry, run_output_dir=self.run_output_dir
            )
            if not validation["passed"]:
                print("❌ 当前方案未通过程序化校验，无法批准：")
                for issue in validation["issues"]:
                    print(f"   • {issue}")
                self.log.add_round(
                    action=action,
                    plan_version=self.md_path,
                    edit_diff=edit_diff,
                    validation={"passed": False, "issues": validation["issues"]},
                )
                self.log.save()
                return None
        try:
            stages = parse_md_plan(md_text)
        except ValueError as e:
            print(f"❌ 方案解析失败，无法批准: {e}")
            self.log.add_round(
                action=action,
                plan_version=self.md_path,
                edit_diff=edit_diff,
                validation={"passed": False, "issues": [f"md 解析失败: {e}"]},
            )
            self.log.save()
            return None
        if not stages:
            print("❌ 方案为空，无法批准（FR-7.2）。")
            return None
        tasks = [s.to_dict() for s in stages]

        with open(self.md_path, "w", encoding="utf-8") as f:
            f.write(md_text)
        with open(self.json_path, "w", encoding="utf-8") as f:
            json.dump(tasks, f, ensure_ascii=False, indent=2)

        self.log.add_round(
            action=action,
            plan_version=self.md_path,
            edit_diff=edit_diff,
            validation={"passed": True, "issues": []},
        )
        self.log.set_final(
            "approved",
            approved_plan_md=self.md_path,
            approved_plan_json=self.json_path,
        )
        self.log.save()

        print(f"✅ 方案已批准（{len(tasks)} 阶段），进入执行阶段（B）。")
        return ReviewOutcome(
            outcome="approved",
            tasks=tasks,
            stages=stages,
            plan_review_log_path=self.log_path,
            approved_plan_md=self.md_path,
            approved_plan_json=self.json_path,
            message=f"方案已批准，共 {len(tasks)} 个阶段",
        )

    def _handle_edit(self) -> tuple[ReviewOutcome | None, str, list[dict[str, Any]], bool] | None:
        """编辑路径（FR-A.5）：打开 md 直接编辑 → 提交后程序化校验。

        通过 → 视同批准提交 B；失败 → 展示错误清单，用户可继续编辑或交 A 修订。
        Returns:
            (outcome, new_md, new_tasks, new_ok)；outcome 非 None 表示已批准/终止。
        """
        print(f"📝 请编辑方案文件: {self.md_path}")
        edited = self.edit_fn(self.current_md, self.md_path)
        if edited is None:
            edited = ""
        edited = str(edited)
        # 编辑内容始终写回 md_path，用户可继续编辑同一文件
        with open(self.md_path, "w", encoding="utf-8") as f:
            f.write(edited)
        diff = _make_diff(self.current_md, edited)

        validation = validate_edited_md(
            edited, registry=self.registry, run_output_dir=self.run_output_dir
        )
        if validation["passed"]:
            outcome = self._approve(edited, action="edit_submit", edit_diff=diff)
            if outcome is not None:
                return outcome, edited, [], True
            return None, self.current_md, self.current_tasks, self.current_ok

        # 校验失败：展示错误清单（不静默丢弃，FR-A.5）
        print("❌ 编辑后的方案未通过程序化校验：")
        for issue in validation["issues"]:
            print(f"   • {issue}")
        self.log.add_round(
            action="edit_submit",
            plan_version=self.md_path,
            edit_diff=diff,
            validation={"passed": False, "issues": validation["issues"]},
        )
        self.log.save()

        new_md = edited
        new_tasks = self.current_tasks
        new_ok = False
        if edited.strip():
            try:
                new_tasks = [s.to_dict() for s in parse_md_plan(edited)]
            except ValueError:
                new_tasks = self.current_tasks
        print("可输入 edit 继续编辑、输入修改意见交 A 修订，或使用 同意/取消/帮助。")
        return None, new_md, new_tasks, new_ok

    def _handle_abort(self) -> ReviewOutcome | None:
        """取消路径（FR-A.6）：二次确认后终止，不进入 B/C，方案保留并标记未批准。"""
        print("⚠️  确认取消本次运行？将不进入执行与报告阶段，方案文件保留并标记未批准。（y/n）")
        ans = _read_line(self.input_fn, "取消确认 > ")
        if ans is None:
            return None  # EOF：不确认，回到主循环
        if ans.strip().lower() in ("y", "yes", "是", "确认", "取消"):
            self.log.add_round(
                action="abort",
                plan_version=self.md_path,
                validation={"passed": True, "issues": []},
            )
            self.log.set_final("aborted")
            self.log.save()
            print("🛑 已取消本次运行。方案文件保留在运行目录（未批准）。")
            return ReviewOutcome(
                outcome="aborted",
                plan_review_log_path=self.log_path,
                message="用户取消运行",
            )
        print("取消已撤回，继续审核。")
        return None

    def _handle_feedback(self, feedback: str) -> None:
        """修改意见路径（FR-A.4）：M14 单 LLM 修订 → 程序化校验 → 通过则重渲染展示。

        校验失败展示问题清单，原方案不变（不静默丢弃，T14.6）。
        """
        from src.plan_revision import PlanRevisionError, revise_plan

        if self.llm_client is None:
            print("⚠️  未配置 LLM 客户端，无法执行 A 修订。请使用 编辑 或 同意/取消。")
            self.log.add_round(
                action="revise_request",
                feedback=feedback,
                plan_version=self.md_path,
                validation={"passed": False, "issues": ["未配置 LLM 客户端"]},
            )
            self.log.save()
            return

        print(f"🔁 正在按修改意见调用 A 侧单 LLM 修订... 意见: {feedback}")
        try:
            result = revise_plan(
                self.current_tasks,
                feedback,
                llm_client=self.llm_client,
                prompt_generator=self.prompt_generator,
                run_output_dir=self.run_output_dir,
                skill_context=self.skill_context,
                metadata=self.metadata,
                registry=self.registry,
                max_retries=self.max_revision_retries,
            )
        except PlanRevisionError as e:
            print(f"❌ 修订失败: {e}")
            self.log.add_round(
                action="revise_request",
                feedback=feedback,
                plan_version=self.md_path,
                revision_note=None,
                validation={"passed": False, "issues": [str(e)]},
            )
            self.log.save()
            return

        validation = result["validation"]
        self.log.add_round(
            action="revise_request",
            feedback=feedback,
            plan_version=self.md_path,
            revision_note=result.get("revision_note"),
            validation={"passed": validation["passed"], "issues": validation["issues"]},
        )
        self.log.save()

        if not validation["passed"]:
            print("❌ 修订后方案未通过程序化校验，问题清单：")
            for issue in validation["issues"]:
                print(f"   • {issue}")
            print("原方案保持不变。可输入新的修改意见继续修订，或使用 编辑/同意/取消。")
            return

        # 通过 → M12 重新渲染 → 再展示
        self.current_tasks = result["tasks"]
        self.current_md = render_and_save_plan(
            self.current_tasks, self.run_output_dir, goal=self.goal, data_list=self.data_list
        )
        self.current_ok = True
        print("✅ 修订完成并通过校验，重新展示方案：")
        display_plan(
            self.current_md,
            tasks=self.current_tasks,
            goal=self.goal,
            data_list=self.data_list,
            input_fn=self.input_fn,
            interactive=self.interactive,
        )

    # ---------- 主循环 ----------

    def run(self) -> ReviewOutcome:
        print("🛡️  审核门：请审阅方案，输入命令或修改意见（帮助/help 查看命令）。")
        display_plan(
            self.current_md,
            tasks=self.current_tasks,
            goal=self.goal,
            data_list=self.data_list,
            input_fn=self.input_fn,
            interactive=self.interactive,
        )

        while True:
            line = _read_line(self.input_fn, "审核 > ")
            if line is None:  # EOF：无更多输入，终止本次运行
                print("⚠️  输入流结束（EOF），本次运行中止。")
                self.log.add_round(
                    action="abort",
                    plan_version=self.md_path,
                    validation={"passed": True, "issues": []},
                )
                self.log.set_final("aborted")
                self.log.save()
                return ReviewOutcome(
                    outcome="aborted",
                    plan_review_log_path=self.log_path,
                    message="输入流结束（EOF），运行中止",
                )

            raw = line.strip()
            if not raw:
                print(_top_summary(self.current_tasks, self.goal, self.data_list))
                continue
            low = raw.lower()

            if low in _APPROVE_CMDS:
                outcome = self._approve(self.current_md)
                if outcome is not None:
                    return outcome
                continue
            if low in _EDIT_CMDS:
                result = self._handle_edit()
                if result is None:
                    continue
                outcome, new_md, new_tasks, new_ok = result
                if outcome is not None:
                    return outcome
                self.current_md, self.current_tasks, self.current_ok = (
                    new_md,
                    new_tasks,
                    new_ok,
                )
                continue
            if low in _ABORT_CMDS:
                outcome = self._handle_abort()
                if outcome is not None:
                    return outcome
                continue
            if low in _HELP_CMDS:
                print(_HELP_TEXT)
                continue
            # 其余输入视为修改意见 → M14 修订
            self._handle_feedback(raw)


def run_review_gate(
    tasks: list[dict[str, Any]],
    run_output_dir: str,
    *,
    goal: str = "",
    data_list: str = "",
    llm_client: Any = None,
    prompt_generator: Any = None,
    registry: dict[str, Any] | None = None,
    skill_context: str = "",
    metadata: dict[str, Any] | None = None,
    edit_fn: EditFn | None = None,
    input_fn: InputFn | None = None,
    interactive: bool | None = None,
    max_revision_retries: int = 2,
) -> ReviewOutcome:
    """审核门主循环（FR-A.2/A.3/A.6/A.7/A.10，D-06/D-08），由 `Agent.run()` 调用。

    Args:
        tasks: plan_phase 产出的方案（阶段 dict 列表）。
        run_output_dir: 本次运行目录（analysis_plan.md/json、plan_review_log.json 落位）。
        goal / data_list: 顶层元信息（渲染与修订上下文）。
        llm_client / prompt_generator: 意见修订（M14）复用的 LLM 客户端与
            PromptGenerator 实例（Agent 传入复用实例，测试可 mock）。
        registry: M8 注册表（默认懒加载真实注册表；测试注入假注册表）。
        skill_context: 触发器匹配的场景 Skill 文本（可选）。
        metadata: 修订上下文 dict（goal/data_list/metadata_csv 等）。
        edit_fn: 直接编辑函数 `(current_md, path) -> edited_md`；默认 $EDITOR / here-doc。
        input_fn: 命令行读取函数 `(prompt) -> str`；默认 `input()`（测试可 mock）。
        interactive: 分页是否等待回车；None 时按 stdin 是否 TTY 自动判断
            （非交互/piped 输入自动续页，测试与 e2e 不挂起）。
        max_revision_retries: M14 修订 LLM 输出不可解析时的重试次数。

    Returns:
        ReviewOutcome：approved（含批准后方案 tasks/stages）或 aborted。
    """
    gate = ReviewGate(
        tasks,
        run_output_dir,
        goal=goal,
        data_list=data_list,
        llm_client=llm_client,
        prompt_generator=prompt_generator,
        registry=registry,
        skill_context=skill_context,
        metadata=metadata,
        edit_fn=edit_fn,
        input_fn=input_fn,
        interactive=interactive,
        max_revision_retries=max_revision_retries,
    )
    return gate.run()
