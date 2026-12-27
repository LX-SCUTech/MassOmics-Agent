"""Interactive command-line workflow for planning, execution and reporting."""

import json
import os
from pathlib import Path

import config as cfg
from act_agent import ActAgent, _lightweight_plan_payload, save_confirmed_plan
from agent_c.b_handoff import can_start_report
from agent_c.runner import run_agent_c
from plan import planning_diagnostics, validate_tools
from plan.knowledge import KnowledgeBase, prepare_planning_knowledge, save_planning_knowledge
from plan.planner import Planner
from plan.reviewer import PlanReviewCancelled, review_loop
from plan.schema import SupervisedScope, UserFigureIntentSource, tool_selection_markdown
from src.run_directories import create_run_directory


class MetadataPathError(ValueError):
    """用户输入的 metadata 路径无法解析为单个 CSV 文件。"""


def _resolve_metadata_path(raw: str) -> str:
    """把用户输入的 metadata 路径解析为单个 CSV 文件路径。

    - 空串/纯空白：返回 ""（表示用户未提供 metadata，保持既有行为）
    - 普通文件：原样返回（含相对路径，保持向后兼容）
    - 目录：目录内不递归地恰好有 1 个 ``.csv`` 时返回该 CSV 路径；
      0 个或多个 ``.csv`` 时抛 :class:`MetadataPathError`
    - 其它（路径不存在/既非文件也非目录）：抛 :class:`MetadataPathError`

    目录含歧义时宁可提前失败，也不要把目录当 CSV 传给下游工具。
    """
    text = (raw or "").strip()
    if not text:
        return ""
    if os.path.isfile(text):
        return text
    if os.path.isdir(text):
        candidates = sorted(
            name for name in os.listdir(text)
            if name.lower().endswith(".csv") and os.path.isfile(os.path.join(text, name))
        )
        if len(candidates) == 1:
            return os.path.join(text, candidates[0])
        if not candidates:
            raise MetadataPathError(f"目录内没有 .csv 文件: {text}")
        raise MetadataPathError(
            f"目录内有 {len(candidates)} 个 .csv 文件，无法确定用哪个: {text}"
            f"（{', '.join(candidates)}）"
        )
    raise MetadataPathError(f"路径不存在或既不是文件也不是目录: {text}")


def _print_rag_status(kb: KnowledgeBase) -> None:
    status = kb.rag_status()
    if status["status"] == "ready":
        collections = ", ".join(status["collections"])
        print(f"  文献 RAG 已加载 [{status['index_version']}]: {collections}")
    else:
        print(f"  {status['message']}")


def _report_planning_failure(label, exc, planner, run_dir, *, phase):
    details, saved, save_error = planning_diagnostics.record_planning_failure(
        cfg.MOA_OUTPUTSPACE, exc, phase=phase, planner=planner, run_dir=run_dir)
    count = f"，已尝试 {details['attempts']} 次" if details["attempts"] else ""
    print(f"\n{label}失败（阶段 {details['phase']}，来源 {details['origin']}{count}）")
    print("  status=planning_failed，executed=false，未执行 B/C。")
    for item in details["violations"]:
        position = f"Step {item.get('step')}" if item.get("step") else "计划级"
        tool = item.get("tool") or item.get("path") or ""
        note = item.get("note")
        print(f"  - {position}: {tool} ({note})" if tool else f"  - {position}: {note}")
    if saved is not None:
        if files := saved["planning_failure"]["plan_files_present"]:
            print("  运行目录中已有文件（未核验确认状态）：" + "、".join(files))
        print(f"  诊断时间(北京时间): {saved['planning_failure']['created_at']}")
        if saved.get("candidate_file"):
            print(f"  失败候选(仅诊断，未执行): {saved['candidate_file']}")
        else:
            print("  失败候选: 无（未捕获，planning_failure.json candidate_file=null）")
        print(f"  完整诊断目录: {saved['run_dir']}")
    else:
        print(f"  诊断保存失败: {save_error}；原错误如上，未改为成功。")


def _prepare_knowledge(run_dir, analysis_context, refs):
    kb, memory, resources, warnings = prepare_planning_knowledge(run_dir, analysis_context, refs)
    _print_rag_status(kb)
    for warning in warnings:
        print(f"  [警告] {warning}")
    return kb, memory, resources, warnings


def _inspect_inputs(data_path, metadata_path, goal, user_description):
    from plan import inspect_data
    inspected = inspect_data.inspect_planning_inputs(
        data_path, metadata_path, goal=goal, user_description=user_description, recursive=True)
    report = inspected["report"]
    print(f"\n{report}")
    return inspect_data.planning_input_facts(inspected), inspected["overall"], report


def _write_json(path, data):
    with path.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, default=str)


def _save_initial_plan(final, run_dir):
    plan = save_confirmed_plan(final, run_dir)
    (run_dir / "plan_initial.md").write_text(_plan_markdown(plan), encoding="utf-8")
    print(f"\n计划已保存: {run_dir / 'plan_confirmed.json'}")


def _plan_markdown(plan):
    lines = [f"# {plan.goal}", ""]
    if plan.constraints:
        lines.extend(["## 用户约束", "", *(f"- {item}" for item in plan.constraints), ""])
    lines.extend(["## 分析路线", ""])
    for step in plan.steps:
        label = f"- 步骤 {step.step_number} · {step.purpose}"
        if step.reason:
            label += f"（{step.reason}）"
        if step.selected_output_tool:
            label += f"；选定输出工具：{step.selected_output_tool}"
        if step.depends_on:
            label += f"；依赖步骤：{', '.join(map(str, step.depends_on))}"
        lines.append(label)
        if step.tool_candidates:
            selection, replacement = tool_selection_markdown(
                step.mode, step.tool_candidates, version=plan.tool_selection_version,
                allow_replacement=step.allow_replacement, selected_output_tool=step.selected_output_tool,
            )
            lines.append(f"  - {selection}")
            if replacement:
                lines.append(f"  - {replacement}")
        if step.selectors:
            lines.append("  - " + ", ".join(f"{k}={v}" for k, v in step.selectors.items()))
        lines.extend(f"  - {e.objective} → {e.artifact_type}" for e in step.objective_evidence)
        scope = step.supervised_scope or SupervisedScope()
        lines.extend(f"  - {line}" for line in scope.review_lines(step.tool_candidates))
    if plan.limitations:
        lines.extend(["", "## 限制", *plan.limitations])
    if plan.user_figure_intent:
        lines.extend(["", "## 用户原始要求与审阅意见"])
        for record in plan.user_figure_intent:
            label = record.label
            lines.extend(["", f"**{label}**", "", record.text])
    if plan.figure_hints:
        lines.extend(["", "## 图表方向（供参考）", ""])
        lines.extend(f"- {item.name}: {item.description}" for item in plan.figure_hints)
    return "\n".join(lines) + "\n"


def main():
    print("MOA 代谢组学分析")
    try:
        data_path = input(f"数据文件或目录（项目输入目录 {cfg.MOA_INPUTSPACE}）: ").strip()
        if not data_path:
            raise ValueError("数据路径不能为空。")
        metadata_path = _resolve_metadata_path(input("metadata CSV 路径（可选）: "))
        data_path = str(Path(data_path).expanduser().resolve(strict=True))
        user_description = input("数据描述（简要说明数据类型和条件）: ")
        user_goal = input("分析目标: ")
        goal = user_goal.strip()
        if not goal:
            raise ValueError("分析目标不能为空。")
        references = input("参考文献或检索式（可选）: ").strip()
        description, profile, report = _inspect_inputs(data_path, metadata_path, goal, user_description)
    except MetadataPathError as exc:
        print(f"metadata CSV 无法解析: {exc}")
        return 2
    except (OSError, ValueError, EOFError, KeyboardInterrupt, validate_tools.CatalogRuntimeError) as exc:
        print(f"无法开始规划: {exc or '输入已结束。'}")
        return 2

    from plan.schema import resolve_analysis_context
    run_dir = None
    planner = None
    phase, label = "initialization", "规划初始化"
    try:
        run_dir = create_run_directory(cfg.MOA_OUTPUTSPACE)
        analysis_context = resolve_analysis_context(
            os.environ.get("MOA_ANALYSIS_CONTEXT"), user_text=f"{goal}\n{user_description}")
        kb, memory, resources, warnings = _prepare_knowledge(run_dir, analysis_context, references)
        planner = Planner(kb, memory=memory, analysis_context=analysis_context)
        phase, label = "generation", "计划生成"
        draft, _ = validate_tools.plan_with_tool_check(
            planner, kb, goal, data_path, description, references=references,
            data_inspect=report, data_profile=profile, user_description=user_description)
        draft.user_figure_intent = UserFigureIntentSource.initial(user_goal, user_description)
        for item in draft.method_trace.planning_warnings:
            if item.get("type") in {"reference_warning", "knowledge_degraded"}:
                print(f"  [警告] {item['note']}")
        phase, label = "review", "计划确认"
        final, feedbacks = review_loop(planner, draft)
        phase, label = "finalization", "计划定稿"
        _write_json(run_dir / "planning_prompt_audit.json", getattr(planner, "prompt_audit", []))
        try:
            _write_json(run_dir / "reference_processing_audit.json", getattr(planner, "_reference_audit", []))
        except (OSError, ValueError, TypeError) as exc:
            print(f"  [警告] 文献审计保存失败（{type(exc).__name__}）")
        _save_initial_plan(final, run_dir)
        try:
            memory.record_session(goal=goal, draft=draft.model_dump(mode="json"),
                                  feedback="；".join(feedbacks), final=final.model_dump(mode="json"))
        except (OSError, ValueError, TypeError) as exc:
            warning = f"历史会话保存失败: {exc}"
            warnings.append(warning)
            print(f"  [警告] {warning}")
        try:
            save_planning_knowledge(run_dir, kb, memory, resources, warnings)
        except (OSError, ValueError, TypeError) as exc:
            print(f"  [警告] 知识配置保存失败（{type(exc).__name__}）")
    except (PlanReviewCancelled, KeyboardInterrupt) as exc:
        print(f"分析已取消。{exc}")
        if run_dir is not None:
            _save_workflow_receipt(run_dir, {"status": "cancelled", "exit_code": 2, "phase": phase})
        return 2
    except Exception as exc:
        _report_planning_failure(label, exc, planner, run_dir, phase=phase)
        return 2

    return _execute_confirmed_plan(final, run_dir, data_path=data_path, metadata_path=metadata_path)


def _execute_confirmed_plan(plan, run_dir, *, data_path, metadata_path):
    try:
        outcome = ActAgent(
            plan, data_path=data_path, metadata_path=metadata_path,
            outputspace=cfg.MOA_OUTPUTSPACE, run_output_dir=str(run_dir)).run()
        if (not isinstance(outcome, dict) or not isinstance(outcome.get("status"), str)
                or not isinstance(outcome.get("exit_code"), int)):
            raise ValueError("B 未返回有效执行回执")
    except (Exception, KeyboardInterrupt) as exc:
        outcome = {"status": "execution_error", "exit_code": 3, "run_dir": str(run_dir),
                   "error": f"{type(exc).__name__}: {exc}"}
    outcome["agent_b_status"] = outcome["status"]
    if can_start_report(outcome):
        _finish_reporting(outcome)
    elif outcome["status"] == "completed" and outcome.get("report_error"):
        outcome.update(status="partial", exit_code=3)
    else:
        print(f"[B] 状态: {outcome['status']}。{outcome.get('error', '')}")
    return _save_workflow_receipt(run_dir, outcome)


def _save_workflow_receipt(run_dir, outcome):
    try:
        _write_json(run_dir / "full_workflow_receipt.json", outcome)
    except OSError as exc:
        print(f"全流程回执无法保存: {exc}")
        return outcome["exit_code"] or 3
    return outcome["exit_code"]


def _finish_reporting(outcome):
    print("\n[C] 开始生成图表与报告……", flush=True)
    try:
        from agent_c.cli import print_delivery

        report = run_agent_c(results_dir=outcome["run_dir"])
        outcome["agent_c"] = report
        print_delivery(report)
    except (Exception, KeyboardInterrupt) as exc:
        report = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        outcome.setdefault("agent_c", report)
    status = report.get("status")
    publication = report.get("publication")
    pub_status = publication.get("status") if isinstance(publication, dict) else None
    if status != "ok":
        outcome["exit_code"] = outcome.get("exit_code") or 3
        if outcome["status"] == "completed":
            outcome["status"] = "partial" if status == "partial" else "report_failed"
    elif pub_status in {"partial", "failed"}:
        outcome["exit_code"] = outcome.get("exit_code") or 3
        if outcome["status"] == "completed":
            outcome["status"] = "partial" if pub_status == "partial" else "report_failed"
    if error := report.get("error"):
        outcome["report_error"] = error
        print(f"[C] 图表或报告生成失败: {error}")
    if outcome["status"] == "completed":
        print("规划、执行、图表与报告全流程完成。", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
