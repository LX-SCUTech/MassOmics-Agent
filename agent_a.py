import json
import os
from pathlib import Path

from pydantic import ValidationError
from openai import APIError

import config as cfg
from act_agent import ActAgent
from agent_c.runner import run_agent_c
from plan import planning_diagnostics, validate_tools
from plan.knowledge import KnowledgeBase
from plan.manifest import save_plan
from plan.memory import Memory
from plan.planner import Planner
from plan.reviewer import review_loop
from plan.schema import LightweightPlan, LightweightPlanStep, UserFigureIntentSource
from src.run_directories import create_run_directory


class MetadataPathError(ValueError):
    """用户输入的 metadata 路径无法解析为单个 CSV 文件。"""


def _lightweight_plan_payload(plan):
    """Serialize the immutable A handoff without execution parameters or paths."""
    steps = []
    for step in plan.steps:
        description = step.description or step.expected_output
        purpose = step.expected_output or description
        reason = description[len(purpose):].lstrip(" —") if description.startswith(purpose) else ""
        steps.append(LightweightPlanStep(purpose=purpose, reason=reason,
            step_number=step.step_number, phase=step.phase,
            tool_candidates=list(step.tools), depends_on=list(step.depends_on),
            mode=step.mode, selected_output_tool=step.selected_output_tool,
            supervised_scope=step.supervised_scope))
    return LightweightPlan(goal=plan.goal, constraints=list(plan.constraints), steps=steps,
        user_figure_intent=list(plan.user_figure_intent), figure_hints=list(plan.figure_hints))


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


def _emit_planning_failure(label: str, *, phase: str, origin: str, attempts: int,
                           violations: list, candidate, saved: dict | None,
                           save_error: str | None) -> None:
    """Concise terminal summary; the full candidate JSON stays in the run directory."""
    print(f"\n{label}失败（阶段: {phase or 'plan_schema'}；来源: {origin or '未知'}；"
          f"已尝试 {attempts} 次）")
    print("  status=planning_failed，executed=false，未写入成功计划，未执行 B/C。")
    for item in violations:
        position = f"Step {item.get('step')}" if item.get("step") else "计划级"
        tool = item.get("tool") or item.get("path") or ""
        note = item.get("note")
        print(f"  - {position}: {tool} ({note})" if tool else f"  - {position}: {note}")
    if saved is not None:
        print(f"  诊断时间(北京时间): {saved['planning_failure']['created_at']}")
        if saved.get("candidate_file"):
            print(f"  失败候选(仅诊断，未执行): {saved['candidate_file']}")
        else:
            print("  失败候选: 无（未捕获，planning_failure.json candidate_file=null）")
        print(f"  完整诊断目录: {saved['run_dir']}")
    else:
        print(f"  诊断保存失败: {save_error}；原错误如上，未改为成功。")


def _report_planning_failure_details(label: str, planner, **details) -> None:
    """Persist diagnostics, then print them; a write failure never hides the original error."""
    try:
        saved = planning_diagnostics.save_planning_failure(
            cfg.MOA_OUTPUTSPACE, planner=planner, **details)
        save_error = None
    except OSError as write_error:
        saved = None
        save_error = f"{type(write_error).__name__}: {write_error}"
    _emit_planning_failure(label, saved=saved, save_error=save_error, **details)


def _report_planning_failure(label: str, exc: Exception, planner, *, phase: str = "") -> None:
    if isinstance(exc, APIError):
        phase = getattr(planner, "_request_audit_context", {}).get("phase", phase)
    _report_planning_failure_details(
        label, planner,
        **planning_diagnostics.describe_exception(exc, phase=phase or label))


def main():
    print("代谢组学智能体 (v0.2 规划模块 + 文献RAG + 文献流程技能库 + 可视化/报告方案)")
    print("-" * 50)
    data_path = input(
        "数据路径(请指定 /MOA_complete/inputspace 下的具体文件或子目录): "
    ).strip()
    if not data_path:
        print("数据路径不能为空。")
        return 2
    metadata_input = input("metadata CSV 路径(可选): ").strip()
    try:
        metadata_path = _resolve_metadata_path(metadata_input)
    except MetadataPathError as exc:
        print(f"metadata CSV 无法解析: {exc}")
        return 2
    if metadata_path and metadata_path != metadata_input:
        print(f"  metadata CSV 已解析(输入为目录): {metadata_path}")
    data_desc = input("数据描述 (简要说明数据类型/条件): ").strip()
    # 原始用户数据描述与后续追加的 metadata/程序事实分开保存：来源边界由共享
    # Planner 依据真实原文构建，CLI 不再向描述里注入分组策略指令。
    user_data_desc = data_desc
    goal = input("分析目标: ").strip()
    if not goal:
        print("分析目标不能为空。")
        return
    refs = input("可选-参考文献/资料(中文/英文检索式或备注，回车跳过): ").strip()
    try:
        validate_tools.validate_catalog_runtime()
    except validate_tools.CatalogRuntimeError as exc:
        print(f"\nMOA 能力配置无效，已停止规划: {exc}")
        return 2
    biological_groups = []
    metadata_design = {}
    if metadata_path:
        from agent_b.artifact_bridge import inspect_metadata_csv, inspect_metadata_design

        metadata_design = inspect_metadata_design(metadata_path)
        biological_groups = list(metadata_design.get("biological_groups", {}))
        data_desc += "\n[metadata事实，程序读取，非用户要求]\n" + inspect_metadata_csv(metadata_path)
        data_desc += (
            "\n[程序约束，非用户要求] 元数据路径: " + metadata_path
            + "。以该文件实际列为准；QC标志列优先is_qc，其次SampleType。"
            "SampleType=qc/blank为控制样本角色；QC校正和统计需要适合所选方法的矩阵。"
            "数值有限不证明已质控；先核查测量状态、空白、QC和处理来源，再选择适用过滤、插补或校正。"
            "已完成适用质控且无缺失的输入可直接分析；实际缺失由智能体明确选择处理方法。"
            "未提供的批次、进样顺序和活性/感官实测值不可臆造。"
        )
        if biological_groups:
            # 只附 metadata 事实（组名与组内n）；控制样本已按 metadata 角色排除。
            # 是否合并分析组由分析目标、方法证据与数据决定，不在此处强制。
            data_desc += (
                "\n本次比较分组的metadata事实："
                + json.dumps(biological_groups, ensure_ascii=False)
                + "（生物样本Group及组内n；控制样本已按metadata角色排除）。"
            )

    from plan.schema import resolve_analysis_context
    analysis_context = resolve_analysis_context(
        os.environ.get("MOA_ANALYSIS_CONTEXT"), user_text=f"{goal}\n{user_data_desc}")
    knowledge_resources = cfg.knowledge_context(analysis_context=analysis_context)
    run_dir = create_run_directory(cfg.MOA_OUTPUTSPACE)
    from plan.knowledge_service import prepare_run_knowledge
    skill_index = prepare_run_knowledge(run_dir, [
        os.path.join(os.path.dirname(__file__), 'skills'),
        os.path.join(os.path.dirname(__file__), 'agent_c', 'skills'),
    ], refs)
    knowledge_resources['run_skill_index'] = str(run_dir / 'knowledge_index.json')
    knowledge_policy = knowledge_resources["knowledge_policy"]
    print(f"  通用知识索引: {knowledge_resources['curated_chroma_path']}")
    print(f"  来源核验清单: {knowledge_resources['source_review_manifest'] or 'unavailable'}")
    runtime_index = cfg.prepare_knowledge_index(knowledge_resources["curated_chroma_path"])
    print(f"  知识索引运行副本: {runtime_index}")
    kb = KnowledgeBase(cfg.KB_PATH, chroma_path=cfg.CHROMA_PATH,
                       collections=cfg.CHROMA_COLLECTIONS,
                       skills_dir=os.path.join(os.path.dirname(__file__), "skills"),
                       curated_chroma_path=runtime_index,
                       tool_catalog_path=cfg.MOA_TOOL_CATALOG_PATH,
                       knowledge_policy=knowledge_policy,
                       source_review_manifest=knowledge_resources["source_review_manifest"])
    kb.knowledge_context = knowledge_resources
    kb.run_dir = Path(run_dir)
    _print_rag_status(kb)
    skills = kb.available_skills()
    if skills:
        print(f"  文献流程技能库已加载: {len(skills)} 个 skill ({', '.join(skills)})")
    mem = Memory(isolated=knowledge_policy == "generic_only")
    print(f"  知识策略: {knowledge_policy}；历史记忆隔离: {mem.isolated}")
    if mem.records:
        print(f"  记忆已加载: {len(mem.records)} 条历史会话")
    planner = Planner(kb, memory=mem, analysis_context=analysis_context)
    print(f"  分析语境: {analysis_context}")
    try:
        from plan import inspect_data
        i_files, i_overall = inspect_data.detect(data_path)
        i_overall.update(inspect_data.quantitative_matrix_facts(data_path, metadata_path))
        i_overall.update(inspect_data.statistical_numeric_facts(
            data_path, metadata_path, i_overall.get("matrix_mapping"), inspection=i_overall))
        i_overall.update(inspect_data.metadata_facts(metadata_path))
        i_steps = inspect_data.recommend(i_overall, goal, i_files)
        print("\n[数据探测] 依据实际文件内容识别:")
        print(inspect_data.render(i_files, i_overall, i_steps))
        print("-" * 50)
        i_report = inspect_data.render(i_files, i_overall, i_steps)
        i_profile = i_overall
    except Exception as e:
        print(f"  (数据探测跳过: {e})")
        i_report = ""
        i_profile = None
    from src.tool_capabilities import explicit_transform_constraints
    i_profile = {**(i_profile or {}), "transform_constraints": explicit_transform_constraints(user_data_desc, goal)}
    if biological_groups:
        i_profile = {**(i_profile or {}), "biological_groups": biological_groups,
                     "control_groups": metadata_design.get("control_groups", [])}
    try:
        draft, t_report = validate_tools.plan_with_tool_check(
            planner, cfg.KB_PATH, goal, data_path, data_desc, references=refs,
            data_inspect=i_report, data_profile=i_profile,
            user_description=user_data_desc)
    except validate_tools.PlanConstraintError as exc:
        _report_planning_failure("计划生成", exc, planner, phase="generation")
        return 2
    except validate_tools.CatalogRuntimeError as exc:
        print(f"\nMOA 能力配置无效，已停止规划: {exc}")
        return 2
    except (RuntimeError, ValidationError, APIError) as exc:
        _report_planning_failure("计划生成", exc, planner, phase="generation")
        return 2
    n_failed = sum(1 for r in t_report if r["status"] != "ok")
    if n_failed:
        print(f"  [D] 计划校验: 仍有 {n_failed} 个不可执行问题。")
    try:
        draft.user_figure_intent = [
            UserFigureIntentSource(source="initial_prompt", text=text)
            for text in (goal, user_data_desc) if text
        ]
        final, feedbacks = review_loop(planner, draft)
    except (RuntimeError, ValidationError, APIError) as exc:
        _report_planning_failure("计划复审", exc, planner, phase="review")
        return 2
    try:
        initial_plan = _lightweight_plan_payload(final)
        initial_payload = initial_plan.model_dump(mode="json")
    except (RuntimeError, ValueError, APIError) as exc:
        _report_planning_failure("计划定稿", exc, planner, phase="finalization")
        return 2
    # 记录会话(短期+长期偏好)
    mem.record_session(
        goal=goal,
        draft=json.loads(draft.to_json()),
        feedback="; ".join(feedbacks) if feedbacks else "",
        final=json.loads(final.to_json()),
    )
    with open(os.path.join(run_dir, "knowledge_policy.json"), "w", encoding="utf-8") as policy_file:
        json.dump({**knowledge_resources, "analysis_context": analysis_context,
                   "knowledge_policy": knowledge_policy, "memory_isolated": mem.isolated,
                   "allowed_skills": kb.available_skills(), "retrieval_audit": getattr(kb, "retrieval_audit", [])}, policy_file, ensure_ascii=False, indent=2)
    with open(os.path.join(run_dir, "planning_prompt_audit.json"), "w", encoding="utf-8") as audit_file:
        json.dump(getattr(planner, "prompt_audit", []), audit_file, ensure_ascii=False, indent=2)
    with open(run_dir / "reference_processing_audit.json", "w", encoding="utf-8") as reference_file:
        json.dump(getattr(planner, "_reference_audit", []), reference_file, ensure_ascii=False, indent=2)
    path = str(run_dir / "plan_initial.json")
    with open(path, "w", encoding="utf-8") as plan_file:
        json.dump(initial_payload, plan_file, ensure_ascii=False, indent=2)
    from agent_b.plan_facts import initialize_final_plan
    initialize_final_plan(run_dir, initial_payload)
    with open(run_dir / "plan_initial.md", "w", encoding="utf-8") as plan_file:
        plan_file.write(f"# {initial_plan.goal}\n\n")
        if initial_plan.constraints:
            plan_file.write("## 用户约束\n\n" + "\n".join(f"- {item}" for item in initial_plan.constraints) + "\n\n")
        plan_file.write("## 分析路线\n\n")
        for number, step in enumerate(initial_plan.steps, 1):
            plan_file.write(f"{number}. {step.purpose}")
            if step.reason:
                plan_file.write(f"（{step.reason}）")
            if step.tool_candidates:
                plan_file.write(f"；候选工具：{', '.join(step.tool_candidates)}")
            if step.depends_on:
                plan_file.write(f"；依赖步骤：{', '.join(map(str, step.depends_on))}")
            plan_file.write("\n")
        if initial_plan.user_figure_intent:
            plan_file.write("\n## 用户原始要求与审阅意见\n\n")
            for record in initial_plan.user_figure_intent:
                label = "初始输入" if record.source == "initial_prompt" else "计划审阅"
                plan_file.write(f"**{label}**\n\n{record.text}\n\n")
        if initial_plan.figure_hints:
            plan_file.write("\n## 图表方向（供参考）\n\n")
            plan_file.write("\n".join(
                f"- {item.name}: {item.description}" for item in initial_plan.figure_hints) + "\n")
    execution_plan_path = str(run_dir / "plan_execution.json")
    with open(execution_plan_path, "w", encoding="utf-8") as plan_file:
        json.dump(json.loads(final.to_json()), plan_file, ensure_ascii=False, indent=2)
    if os.environ.get("MOA_PLANS_DIR", "").strip():
        save_plan(final, cfg.PLANS_DIR)
    print(f"\n计划已保存: {path}")

    act = ActAgent(final, plan_path=execution_plan_path, data_path=data_path, metadata_path=metadata_path,
                   data_description=data_desc,
                   outputspace=cfg.MOA_OUTPUTSPACE, run_output_dir=str(run_dir),
                   planner=planner, data_profile=i_profile)
    outcome = act.run()
    with open(os.path.join(run_dir, "planning_prompt_audit.json"), "w", encoding="utf-8") as audit_file:
        json.dump(getattr(planner, "prompt_audit", []), audit_file, ensure_ascii=False, indent=2)
    if isinstance(outcome, dict) and outcome.get("phases"):
        print("  分阶段自主执行: " + "；".join(
            f"{item.get('phase_id')}={item.get('status')}" for item in outcome["phases"]))
        if outcome.get("diagnostic_path"):
            print(f"  科学诊断: {outcome['diagnostic_path']}")
        if outcome.get("replan_trace_path"):
            print(f"  重规划记录: {outcome['replan_trace_path']}")
        if outcome.get("replan_error"):
            print(f"  [警告] 自主重规划失败，未执行未经校验的后续步骤: {outcome['replan_error']}")
    if isinstance(outcome, dict) and outcome.get("status") in {"completed", "partial", "failed"} and outcome.get("run_dir"):
        _finish_reporting(outcome, path, metadata_path)
    if isinstance(outcome, dict):
        with open(os.path.join(run_dir, "full_workflow_receipt.json"), "w", encoding="utf-8") as receipt_file:
            json.dump(outcome, receipt_file, ensure_ascii=False, indent=2, default=str)
    return int(outcome.get("exit_code", 1)) if isinstance(outcome, dict) else int(outcome)


def _finish_reporting(outcome, plan_path, metadata_path):
    """让 C 的完成状态、产物和失败原因在交互入口中可见。"""
    print("\n[C] 开始生成图表与报告……", flush=True)
    try:
        report = run_agent_c(
            plan=os.path.join(outcome["run_dir"], "plan_final.json"),
            results_dir=outcome["run_dir"],
            output_dir=os.path.join(outcome["run_dir"], "agent_c_output"),
            metadata_csv=metadata_path or None,
            project_root=os.path.dirname(__file__),
            use_literature=True,
            use_llm=True,
        )
        outcome["agent_c"] = report
        status = report.get("status")
        print(f"[C] 状态: {status}；已生成 {report.get('n_rendered', 0)} 张图；"
              f"未完成 {report.get('n_incomplete', 0)} 张图。")
        for label, value in (report.get("report") or {}).items():
            if label in {"markdown", "pdf"} and value:
                print(f"  {label}: {value}")
        if report.get("manifest"):
            print(f"  图表与报告清单: {report['manifest']}")
        publication = report.get("publication") or {}
        for key, label in (("index", "科研图浏览页"), ("pdf", "科研图册"), ("zip", "科研图下载包")):
            if publication.get(key):
                print(f"  {label}: {publication[key]}")
        if publication.get("composite"):
            composite = publication["composite"]
            print(f"  组合图: {composite.get('status')}；{composite.get('reason') or ''}")
        from agent_c.figure_checklist import is_observed_score_inapplicable

        not_applicable = [figure for figure in report.get("figures") or []
                          if is_observed_score_inapplicable(figure)]
        for figure in not_applicable:
            print(f"  不适用 {figure.get('figure_id')}: {figure['missing_reason']}")
        render_errors = [figure for figure in report.get("figures") or []
                         if figure.get("missing_reason") and not is_observed_score_inapplicable(figure)]
        if status != "ok" or render_errors or publication.get("status") in {"failed", "partial"}:
            outcome["status"] = "report_failed"
            outcome["exit_code"] = 3
            for figure in render_errors:
                print(f"  渲染诊断 {figure.get('figure_id')}: {figure['missing_reason']}")
            for figure in report.get("incomplete_figures") or []:
                print(f"  未完成 {figure.get('plan_figure_id') or figure.get('plot_type')}: "
                      f"{figure.get('missing_reason') or figure.get('status')}")
            for warning in report.get("warnings") or []:
                print(f"  {warning}")
            if publication.get("error"):
                print(f"  科研图册导出失败: {publication['error']}")
        elif outcome.get("status") == "completed":
            print("规划、执行、图表与报告全流程完成。", flush=True)
        else:
            print("报告已汇总部分执行事实；全流程尚未完成。", flush=True)
    except Exception as exc:  # noqa: BLE001
        outcome["status"] = "report_failed"
        outcome["exit_code"] = 3
        outcome["report_error"] = str(exc)
        print(f"[C] 图表/报告生成失败: {type(exc).__name__}: {exc}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
