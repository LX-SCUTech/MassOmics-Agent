"""Agent C 主入口：A 的方案 + B 的结果 → 图 + 报告。"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from agent_c.contract import CONTRACT_VERSION
from agent_c.figure_pipeline import (
    expand_supervised_figures,
    match_figures,
    render_jobs,
    supervised_producer_facts,
    write_captions_json,
)
from agent_c.plan_parser import parse_plan
from agent_c.report_builder import build_report_markdown, write_report
from agent_c.results_inventory import find_metadata_csv, inventory_results


def _plan_goal_text(parsed: dict[str, Any]) -> str:
    """从方案拼出用于文献匹配的目标上下文。"""
    parts: list[str] = []
    objective = str(parsed.get("objective") or "").strip()
    if objective:
        parts.append(objective)
    for fig in (parsed.get("required_visualization") or [])[:6]:
        if not isinstance(fig, dict):
            continue
        for key in ("title", "theme", "purpose"):
            val = str(fig.get(key) or "").strip()
            if val:
                parts.append(val)
    return "\n".join(parts)[:1200]


def _literature_summary(figures: list[dict[str, Any]], goal: str) -> dict[str, Any]:
    """汇总首次出图用到的文献样式来源，便于报告与前端追溯。"""
    matched: set[str] = set()
    journals: set[str] = set()
    warnings: list[str] = []
    n_lit = 0
    for fig in figures:
        style = fig.get("literature_style")
        if not isinstance(style, dict):
            continue
        if style.get("source") == "literature":
            n_lit += 1
        matched.update(str(m) for m in (style.get("matched") or []) if m)
        if style.get("journal"):
            journals.add(str(style["journal"]))
        for w in style.get("warnings") or []:
            if w not in warnings:
                warnings.append(str(w))
    return {
        "enabled": bool(journals),
        "goal_text": goal[:400],
        "n_figures_with_literature": n_lit,
        "matched_skills": sorted(matched),
        "palettes": sorted(journals),
        "warnings": warnings[:10],
    }


def _artifact_manifest_summary(results_dir: Path) -> dict[str, Any]:
    path = results_dir / "artifact_manifest.json"
    if not path.is_file():
        return {"feature_views": [], "method_audit_paths": []}
    payload = json.loads(path.read_text(encoding="utf-8"))
    views = payload.get("feature_views") or []
    summaries = []
    for view in views:
        if not isinstance(view, dict):
            continue
        summaries.append({
            "view_id": view.get("view_id"), "kind": view.get("kind"),
            "feature_count": view.get("feature_count", len(view.get("feature_ids") or [])),
            "sample_count": view.get("sample_count", len(view.get("sample_ids") or [])),
            "provenance_path": view.get("provenance_path") or view.get("feature_ids_path"),
        })
    audit_paths = list(dict.fromkeys(
        str(record["method_audit_path"])
        for record in payload.get("artifacts", [])
        if isinstance(record, dict) and record.get("method_audit_path")
    ))
    return {"feature_views": summaries, "method_audit_paths": audit_paths}


def _load_final_execution_plan(results_dir: Path) -> dict[str, Any] | None:
    """Build C's plan view from B's durable final facts, when present."""
    path = results_dir / "plan_final.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"无法读取最终执行计划 {path}: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("steps"), list):
        raise ValueError(f"最终执行计划格式无效: {path}")
    # Descriptive input scope may live in the executable planning document;
    # tool identities, parameters and success facts always come from final receipts.
    context = {}
    context_path = results_dir / "plan_execution.json"
    if "user_figure_intent" not in payload and context_path.is_file():
        candidate = json.loads(context_path.read_text(encoding="utf-8"))
        if isinstance(candidate, dict) and candidate.get("goal") == payload.get("goal"):
            context = candidate
    workflow = []
    for index, step in enumerate(payload["steps"], 1):
        if not isinstance(step, dict):
            continue
        execution = step.get("execution") or {}
        workflow.append({
            "step_id": step.get("step_number", index),
            "stage": str(execution.get("tool_name") or ", ".join(step.get("tool_candidates") or [])),
            "objective": str(step.get("purpose") or ""),
            "task": str(step.get("purpose") or ""),
            "operations": str(execution.get("method_identity") or execution.get("tool_name") or ""),
            "method_identity": str(execution.get("method_identity") or execution.get("tool_name") or ""),
            "tools": str(execution.get("tool_name") or ""),
            "execution_status": str(execution.get("status") or "pending"),
            "input": "; ".join(map(str, execution.get("input_paths") or [])),
            "output": "; ".join(map(str, execution.get("output_paths") or [])),
            "expected_output": "; ".join(map(str, execution.get("output_paths") or [])),
            "effective_parameters": execution.get("effective_parameters") or {},
            "input_paths": execution.get("input_paths") or [],
            "output_paths": execution.get("output_paths") or [],
            "metrics": execution.get("metrics") or {},
            "expected_invocations": step.get("expected_invocations") or [],
            "invocations": (list(step["invocations"].values()) if isinstance(step.get("invocations"), dict)
                            else execution.get("invocations") or []),
            "error": str(execution.get("error") or ""),
        })
    visualizations = parse_plan({
        "goal": payload.get("goal", ""),
        "required_visualization": payload.get("figure_hints") or [],
    }).get("required_visualization") or []
    from agent_c.report_manuscript import sanitize_user_text

    return {
        "figure_hints": payload.get("figure_hints") or [],
        "user_figure_intent": [
            {"source": record["source"], "text": sanitize_user_text(record["text"])}
            for record in payload.get("user_figure_intent") or []
        ],
        "objective": str(payload.get("goal") or ""),
        "data_understanding": str(payload.get("data_understanding") or context.get("data_understanding") or ""),
        "constraints": list(payload.get("constraints") or []),
        "workflow": workflow,
        "required_visualization": visualizations,
        "references": [],
        "reporting_plan": {"language": "zh", "sections": [], "notes": ""},
        "source": {"format": "plan_final", "path": str(path)},
        "warnings": [],
        "contract_version": CONTRACT_VERSION,
    }


def _restrict_inventory_to_successful_outputs(inventory: dict[str, Any], plan: dict[str, Any]) -> None:
    """Keep C's candidate plots inside paths recorded by successful B calls."""
    workflow = plan.get("workflow") or []
    if not workflow or not any(item.get("execution_status") for item in workflow):
        return
    roots: list[Path] = []
    for item in workflow:
        invocations = item.get("invocations") or []
        if invocations:
            outputs = [path for call in invocations if call.get("status") == "success"
                       for path in call.get("output_paths") or []]
        elif item.get("execution_status") == "success":
            outputs = item.get("output_paths") or []
        else:
            continue
        for raw in outputs:
            path = Path(str(raw))
            if path.is_file():
                roots.append(path.resolve().parent)
            elif path.is_dir():
                roots.append(path.resolve())

    def allowed(raw: str) -> bool:
        directory = Path(raw).resolve()
        return any(directory == root or root in directory.parents for root in roots)
    inventory["plottable"] = [item for item in inventory.get("plottable") or []
                              if allowed(item.get("data_dir") or "")]


def _record_supplied_references(results_dir: Path, goal: str, *, enabled: bool) -> None:
    """Put verified user-supplied reference files into the shared evidence ledger."""
    if not enabled or not goal:
        return
    from agent_c.report_manuscript import local_reference_evidence
    from plan.knowledge_service import append_evidence

    evidence = local_reference_evidence(goal, enabled=True)
    for source in evidence.get("sources") or []:
        path = Path(source["source_path"])
        try:
            body = path.read_bytes()
        except OSError:
            continue
        digest = hashlib.sha256(body).hexdigest()
        if digest != source.get("sha256"):
            continue
        match = re.search(
            rf"\[{re.escape(str(source.get('source_id') or ''))}\][^\n]*\nBackground source lines:\n(.*?)(?=\n\[L\d+\]|\Z)",
            evidence.get("text") or "", re.S,
        )
        passage = (match.group(1).strip() if match else "")
        if not passage:
            continue
        line_numbers = re.findall(r"(?m)^(\d+):", passage)
        append_evidence(results_dir, {
            "chunk_id": f"user-supplied:{digest}:{source.get('source_id')}",
            "source_id": source.get("source_id"),
            "source_path": str(path.resolve()),
            "title": source.get("title"),
            "source_content_hash": digest,
            "source_span": (f"lines {line_numbers[0]}-{line_numbers[-1]}" if line_numbers else "background excerpt"),
            "content_hash": hashlib.sha256(passage.encode("utf-8")).hexdigest(),
            "text": passage,
            "purpose": "user_supplied_reference",
        })


def run_agent_c(
    *,
    plan: str | Path | dict[str, Any] | None = None,
    results_dir: str | Path,
    output_dir: str | Path | None = None,
    metadata_csv: str | Path | None = None,
    figure_mode: str = "plan",
    language: str | None = None,
    use_llm: bool = False,
    goal_text: str = "",
    original_goal: str | None = None,
    user_description: str = "",
    project_root: str | Path | None = None,
    use_literature: bool = True,
    repro_recipe_id: str | None = None,
    export_publication: bool = True,
    report_only: bool = False,
) -> dict[str, Any]:
    """执行 C：按运行目录中的 ``plan_final.json`` 优先出图并写报告。

    Args:
        plan: 历史运行的 A 计划；有 ``plan_final.json`` 时由执行事实替代
        results_dir: B 的结果目录
        output_dir: C 产出目录，默认 ``<results_dir>/agent_c_output``
        metadata_csv: 样本分组表；空则在结果目录查找
        figure_mode: ``plan`` 只出方案中的图；``available`` 出所有可渲染结果；
            ``plan_then_available`` 先方案再补齐
        language: 报告/图注的 ``zh`` / ``en``；图内文字始终使用英文。
        use_llm: 为 true 时启用证据约束的完整科研正文写作；false 保留确定性摘要。
        goal_text: 分析目标上下文，用于匹配文献作图知识；空则退回方案 objective
        project_root: 文献 Skill 根目录；空则用包内推断
        use_literature: 首次出图是否套用文献样式（关闭时只用发表级基线）
        repro_recipe_id: 论文复现配方 ID（如 ``duyun_maojian_fochx_2026``）；指定时可用配方替代 plan
        report_only: 更新报告时复用清单记录的图片及其当前编辑版本。
        export_publication: 默认将本次生成的图打包为科研图册；独立旧图册入口可关闭以避免重复导出。
    """
    from agent_c.paper_reproduction import (
        checklist_inventory,
        load_repro_recipe,
        recipe_to_canonical_plan,
    )

    repro_checklist: dict[str, Any] | None = None
    preserved: dict[str, Any] = {}
    warnings: list[str] = []
    from agent_c.compat.knowledge import read_run_knowledge_context
    if repro_recipe_id and read_run_knowledge_context(results_dir)["knowledge_policy"] == "generic_only":
        raise ValueError("generic_only execution cannot load a reproduction recipe")
    results = Path(results_dir)
    from plan.knowledge_service import prepare_run_knowledge, read_evidence
    project_root = Path(__file__).resolve().parents[1]
    out = Path(output_dir) if output_dir else results / "agent_c_output"
    knowledge_dir = out if output_dir and out.resolve() != (results / "agent_c_output").resolve() else results
    prepare_run_knowledge(knowledge_dir, [project_root / "skills", project_root / "agent_c" / "skills"])
    shared_evidence = read_evidence(results)
    inv = inventory_results(results, metadata_csv=metadata_csv)
    try:
        from web_frontend.backend.agent_c.lx_preserved_features import index_run_tables

        index_run_tables(inv, results, metadata_csv)
    except Exception as exc:
        warnings.append(f"外部表登记未完成: {exc}")
    final_plan = None if repro_recipe_id else _load_final_execution_plan(results)
    if final_plan is not None:
        _restrict_inventory_to_successful_outputs(inv, final_plan)
    producer_facts = supervised_producer_facts(inv)
    if repro_recipe_id:
        recipe = load_repro_recipe(repro_recipe_id)
        parsed = recipe_to_canonical_plan(recipe)
    elif final_plan is not None:
        parsed = final_plan
        if not parsed.get("required_visualization"):
            figure_mode = "available"
    elif plan is not None:
        parsed = parse_plan(plan, producer_facts=producer_facts)
    else:
        raise ValueError("必须提供 plan 或 repro_recipe_id")
    parsed["references"] = []
    from agent_c.publication_defaults import publication_plan

    parsed = publication_plan(expand_supervised_figures(parsed, producer_facts))
    from agent_c.report_manuscript import research_context, sanitize_user_text

    original_report_goal = (parsed.get("objective", "") if final_plan is not None
                            else original_goal or goal_text or parsed.get("objective", ""))
    _record_supplied_references(knowledge_dir, original_report_goal, enabled=use_literature)
    initial_user_text = "\n".join(
        record["text"] for record in parsed.get("user_figure_intent", [])
        if record["source"] == "initial_prompt"
    )
    task_context = research_context(initial_user_text or original_report_goal)
    parsed["original_objective"] = initial_user_text or sanitize_user_text(original_report_goal)
    parsed["objective"] = task_context["objective"]
    if task_context["description"]:
        parsed["data_understanding"] = task_context["description"]
    from agent_c.compat.knowledge import read_run_knowledge_context

    knowledge_context = read_run_knowledge_context(results)
    if knowledge_dir != results:
        shared_evidence.extend(read_evidence(knowledge_dir))
    else:
        shared_evidence = read_evidence(results)
    knowledge_context["run_skill_index"] = str(knowledge_dir / "knowledge_index.json")
    knowledge_context["evidence_ledger"] = str(knowledge_dir / "evidence_ledger.jsonl")
    knowledge_context["evidence_count"] = len(shared_evidence)
    generic_only_run = knowledge_context["knowledge_policy"] == "generic_only"
    interpretation_literature = use_literature
    if generic_only_run:
        if repro_recipe_id:
            raise ValueError("generic_only execution cannot load a reproduction recipe")
        use_literature = False
    from agent_c.report_language import resolve_report_language

    language, language_source = resolve_report_language(
        original_goal=original_goal if original_goal is not None else goal_text,
        user_description=user_description, language=language, plan=parsed,
    )
    parsed.setdefault("reporting_plan", {})["language"] = language
    out.mkdir(parents=True, exist_ok=True)
    from agent_c.report_regeneration import load_report_snapshot

    snapshot = load_report_snapshot(results, out) if report_only else None
    reused_figures = snapshot["figures"] if snapshot is not None else None

    if repro_recipe_id:
        repro_checklist = checklist_inventory(recipe, inv)
    meta = metadata_csv or inv.get("metadata_csv") or find_metadata_csv(results)
    from agent_c.scientific_plot_data import PLOT_TYPES, prepare_scientific_views

    if reused_figures is None and any(f.get("plot_type") in PLOT_TYPES for f in parsed.get("required_visualization", [])):
        scientific_views = prepare_scientific_views(parsed, results, out, meta)
        inv["plottable"].extend(scientific_views["plottable"])
        inv["scientific_view_errors"] = {item["figure_id"]: item["reason"]
                                         for item in scientific_views["errors"]}
        inv["scientific_view_skips"] = scientific_views["not_applicable"]

    from web_frontend.backend.literature_plot_knowledge import effective_plot_goal_text

    goal = effective_plot_goal_text(user_message=goal_text, plan=parsed)
    figure_mode_effective = figure_mode
    from agent_c.report_insights import should_enable_insights

    insights_enabled = should_enable_insights(use_llm=use_llm, repro_recipe_id=repro_recipe_id)
    # 深度报告仍用 LLM 写解读；B 侧 ggplot 只进 existing_figures 附录。
    # 首次出图使用 C 的新版/语义渲染器，不能因为写报告就复制 mixOmics PNG。

    from agent_c.figure_checklist import (
        checklist_from_jobs,
        format_checklist_markdown,
        merge_repro_and_plan_checklist,
    )

    if reused_figures is not None:
        figures = reused_figures
        custom_figure_result = {"plan": snapshot.get("figure_plan") or {}, "figures": []}
    else:
        jobs = match_figures(parsed, inv, figure_mode=figure_mode_effective, producer_facts=producer_facts)
        figures = render_jobs(
            jobs,
            output_dir=out,
            metadata_csv=meta,
            language=language or "zh",
            figure_language="en",
            goal_text=goal,
            project_root=Path(project_root) if project_root else None,
            use_literature=use_literature,
            use_existing_when_available=insights_enabled and not use_literature and not generic_only_run,
            knowledge_context=knowledge_context,
        )
        from agent_c.custom_figures import plan_and_render_custom_figures

        custom_figure_result = plan_and_render_custom_figures(
            plan=parsed,
            inventory=inv,
            results_dir=results,
            output_dir=out,
            existing_figures=figures,
            goal_text=goal,
            knowledge_context=knowledge_context,
            enabled=insights_enabled,
            use_literature=use_literature,
        )
        figures.extend(custom_figure_result["figures"])
    from agent_c.plan_parser import resolve_plot_type

    for index, requirement in enumerate([] if reused_figures is not None else (parsed.get("figure_requirements") or []), 1):
        if requirement.get("applicability") != "blocked":
            continue
        blocked_plot_type = resolve_plot_type(requirement.get("chart_type") or "")
        if not blocked_plot_type:
            continue
        figures.append({
            "figure_id": f"Blocked_required_{index}",
            "name": requirement.get("name") or "",
            "title": requirement.get("name") or "",
            "plot_type": blocked_plot_type,
            "source_step": requirement.get("source_step") or 0,
            "reference_panel": requirement.get("reference_panel") or "",
            "plot_config_hint": requirement.get("plot_config_hint") or {},
            "status": "incomplete",
            "missing_reason": requirement.get("reason") or "Required abundance figure remains blocked",
        })
    # Coverage is computed after rendering, never solely from file availability.
    plan_checklist = checklist_from_jobs(figures, plan=parsed)
    figure_checklist = merge_repro_and_plan_checklist(plan_checklist, repro_checklist)
    figure_checklist_md = format_checklist_markdown(figure_checklist, language=language or "zh")
    from agent_c.report_execution_facts import bind_figure_execution_facts

    bind_figure_execution_facts(figures, zh=(language or "zh").lower().startswith("zh"))
    captions_path = write_captions_json(figures, out)
    warnings.extend(parsed.get("warnings") or [])
    warnings.extend(inv.get("warnings") or [])

    from agent_c.report_builder import prepare_report_figures
    from agent_c.report_view import (
        filter_existing_figures_for_report,
        list_existing_result_pngs,
    )

    existing_figures = filter_existing_figures_for_report(
        list_existing_result_pngs(results, exclude_under=out),
        figures=figures,
        results_dir=results,
    )
    supplement_mode = "all" if reused_figures is None and figure_mode_effective in {"available", "plan_then_available"} else "none"
    report_figures, incomplete_figures = prepare_report_figures(
        figures,
        supplement_existing=existing_figures,
        results_dir=results,
        language=language,
        supplement_mode=supplement_mode,
    )
    # Original tool PNGs may be raster-only: never claim their language was verified.
    from agent_c.plotting import plot_language as pl
    for figure in report_figures:
        quality = figure.setdefault("quality", {})
        if not quality.get("language") and figure.get("png"):
            audit = pl.audit_svg_text([Path(figure["png"]).with_suffix(".svg")])
            quality["language"] = audit
            if audit["status"] != "pass":
                warnings.append(f"{figure.get('figure_id')}: figure language {audit['status']}; "
                                "see quality.language (raster-only text needs review).")

    from agent_c.figure_data_narrative import enrich_figures_data_narrative
    from agent_c.figure_vision import attach_vision_to_figures

    enrich_figures_data_narrative(
        report_figures,
        results_dir=results,
        metadata_csv=meta,
        zh=language == "zh",
    )

    insights_payload: dict[str, Any] | None = None
    figure_interp: dict[str, dict[str, Any]] = {}
    from agent_c.report_insights import (
        figure_interpretations_index,
        generate_report_insights,
        merge_insights_into_report,
    )

    zh_report = (language or "zh").lower().startswith("zh")
    if insights_enabled:
        attach_vision_to_figures(
            report_figures,
            objective=str(parsed.get("objective") or goal),
        )
        try:
            insights_payload = generate_report_insights(
                plan=parsed,
                inventory=inv,
                figures=report_figures,
                goal_text=goal,
                language=language,
                use_literature=interpretation_literature,
                knowledge_context=knowledge_context,
            )
            figure_interp = figure_interpretations_index(insights_payload or {})
        except Exception as exc:
            warnings.append(f"深度解读失败: {exc}")

    from agent_c.report_insights import (
        collect_candidate_quality_facts as _collect_candidate_quality_facts,
        collect_execution_method_facts as _collect_execution_method_facts,
        collect_scope_coverage as _collect_scope_coverage,
    )

    execution_method_facts = _collect_execution_method_facts(results, parsed, out)
    scope_coverage = _collect_scope_coverage(results, out)
    candidate_quality = _collect_candidate_quality_facts(results)
    markdown = build_report_markdown(
        plan=parsed,
        inventory=inv,
        figures=report_figures,
        language=language,
        results_dir=results,
        figure_interpretations=figure_interp,
        incomplete_figures=incomplete_figures,
        insights_enabled=insights_enabled,
        method_facts=execution_method_facts,
    )
    from plan.knowledge_service import read_evidence

    evidence_ledger = read_evidence(results)
    parsed["references"] = [
        {"source_id": record.get("source_id"), "chunk_id": record.get("chunk_id"),
         "title": record.get("title") or record.get("source_id") or "Retrieved source",
         "source_path": record.get("source_path"),
         "source_span": record.get("source_span") or record.get("source_line"),
         "content_hash": record.get("content_hash")}
        for record in evidence_ledger
    ]
    if evidence_ledger:
        markdown += "\n\n## References\n\n"
        for index, record in enumerate(evidence_ledger, 1):
            title = str(record.get("title") or record.get("source_id") or "Retrieved source")
            source = str(record.get("source_path") or "")
            span = str(record.get("source_span") or record.get("source_line") or "")
            detail = " — ".join(value for value in (source, span) if value)
            markdown += f"[{index}] {title}" + (f". {detail}" if detail else "") + "\n"
    report_checklist = figure_checklist_md.translate(str.maketrans("", "", "📋✅⚠️"))
    markdown += "\n\n## Figure coverage\n\n" + report_checklist + "\n"

    from agent_c.figure_cards import build_figure_cards, write_figure_cards_json

    figure_cards = build_figure_cards(
        report_figures,
        figure_interp,
        results_root=results,
        zh=zh_report,
        insights_enabled=insights_enabled,
    )
    figure_cards_path = write_figure_cards_json(figure_cards, out)
    if insights_enabled and insights_payload:
        try:
            if insights_payload.get("markdown"):
                markdown = merge_insights_into_report(
                    markdown,
                    str(insights_payload["markdown"]),
                    zh=zh_report,
                )
                (out / "report_insights.json").write_text(
                    json.dumps(insights_payload, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            elif insights_payload.get("error"):
                warnings.append(f"深度解读未生成: {insights_payload['error']}")
                (out / "report_insights.json").write_text(
                    json.dumps(insights_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            warnings.append(f"深度解读合并失败: {exc}")

    from agent_c.report_insights import collect_method_assessment, format_method_assessment

    method_assessment = collect_method_assessment(
        parsed, results, out,
        method_facts=execution_method_facts,
        scope_coverage=scope_coverage,
        candidate_quality=candidate_quality,
    )
    markdown += "\n\n" + format_method_assessment(method_assessment)
    feedback_records = {}
    for name in ("original_plan.json", "revised_plan.json", "scientific_diagnostic.json", "replan_trace.json"):
        record_path = results / name
        if record_path.is_file():
            feedback_records[name] = json.loads(record_path.read_text(encoding="utf-8"))
    if feedback_records:
        markdown += "\n\n## 科学反馈与计划审计\n\n"
        markdown += "以下记录区分规划意图、执行诊断和修订决定；未观测指标不代表零值。\n\n"
        for name, record in feedback_records.items():
            markdown += f"- 完整记录：`{name}`\n"
        trace = feedback_records.get("replan_trace.json", {})
        for decision in trace.get("replans", []):
            markdown += f"\n- 阶段 {decision.get('trigger_phase', '')}：{decision.get('status', '')}。"
            markdown += str(decision.get("reason") or decision.get("error") or "；".join(decision.get("reasons", []))) + "\n"
        limitations = feedback_records.get("scientific_diagnostic.json", {}).get("limitations", [])
        if limitations:
            markdown += "\n首阶段诊断的缺失信息（后续是否补齐以最终产物为准）：\n\n"
            markdown += "\n".join(f"- {item}" for item in limitations[:12]) + "\n"
    (out / "method_assessment.json").write_text(
        json.dumps(method_assessment, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    from agent_c.report_model import write_reader_outputs
    from agent_c.report_builder import _clean_objective
    from agent_c.report_language import translate_report_objective

    objective_translation = translate_report_objective(
        _clean_objective(parsed["original_objective"]), language=language,
        enabled=insights_enabled, insights=insights_payload,
    )

    report_model, markdown, audit_path, model_path = write_reader_outputs(
        plan=parsed,
        inventory=inv, figures=report_figures,
        incomplete_figures=incomplete_figures, assessment=method_assessment,
        audit_markdown=markdown, output_dir=out, language=language,
        language_source=language_source, original_goal=parsed["original_objective"],
        objective_translation=objective_translation,
        insights=insights_payload, insights_enabled=insights_enabled, warnings=warnings,
    )
    report_model["language_source"] = language_source
    report_model["original_user_goal"] = initial_user_text or sanitize_user_text(
        original_goal if original_goal is not None else goal_text
    )
    model_path.write_text(json.dumps(report_model, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        from web_frontend.backend.agent_c.lx_preserved_features import apply_preserved_report

        markdown, preserved = apply_preserved_report(
            markdown=markdown,
            parsed=parsed,
            results=results,
            out=out,
            metadata_csv=meta,
            report_figures=report_figures,
            incomplete_figures=incomplete_figures,
            language=language,
            insights_enabled=insights_enabled,
            goal=goal,
            warnings=warnings,
        )
    except Exception as exc:
        warnings.append(f"保留功能适配未完成: {exc}")
    report_path = write_report(markdown, out)
    pdf_path = None
    try:
        from agent_c.pdf_export import report_model_to_pdf
        pdf_path = report_model_to_pdf(report_model, report_path.with_suffix(".pdf"),
                                      resource_dir=out, results_dir=results, markdown=markdown)
    except Exception as exc:
        warnings.append(f"PDF 未生成: {exc}")

    ok = [f for f in report_figures if f.get("status") in {"rendered", "copied_existing"}]
    rendered_by_c = [f for f in report_figures if f.get("status") == "rendered"]
    supplemented_existing = [f for f in report_figures if f.get("status") == "copied_existing"]
    from agent_c.figure_checklist import is_observed_score_inapplicable

    not_applicable_figures = [f for f in incomplete_figures if is_observed_score_inapplicable(f)]
    failed = [f for f in incomplete_figures if not is_observed_score_inapplicable(f)]
    if not report_figures:
        status = "failed"
    elif failed and ok:
        status = "partial"
    elif failed and not ok:
        status = "failed"
    else:
        status = "ok"

    required_formats = (parsed.get("reporting_plan") or {}).get("required_formats") or ["markdown"]
    format_paths = {"markdown": report_path, "pdf": pdf_path}
    missing_required_formats = [
        fmt for fmt in required_formats
        if not format_paths.get(fmt) or not Path(format_paths[fmt]).is_file()
        or Path(format_paths[fmt]).stat().st_size == 0
    ]
    if missing_required_formats:
        warnings.append("Required report formats missing: " + ", ".join(missing_required_formats))
        status = "partial" if ok else "failed"
    if inv.get("upstream_execution") in {"failed", "aborted"}:
        status = "failed"
    delivery_failures = []
    for figure in report_figures:
        quality = figure.get("quality") or {}
        collision = quality.get("collision") or figure.get("collision_audit") or {}
        if collision.get("verdict") == "FIX BEFORE DELIVERY" or collision.get("fail_count", 0):
            delivery_failures.append(f"{figure.get('figure_id')}: figure collision QA failed")
        if (figure.get("page_qa") or {}).get("total_fail", 0):
            delivery_failures.append(f"{figure.get('figure_id')}: paginated figure QA failed")
        if (figure.get("vision_observation") or {}).get("error"):
            delivery_failures.append(f"{figure.get('figure_id')}: vision interpretation failed")
    if insights_enabled and (insights_payload or {}).get("error"):
        delivery_failures.append("report interpretation failed: " + str(insights_payload["error"]))
    if delivery_failures:
        warnings.extend(delivery_failures)
        status = "partial" if ok else "failed"
    delivery_failures = []
    if report_model.get("presentation_status") == "partial":
        delivery_failures.append("report presentation incomplete")
    if pdf_path is None:
        delivery_failures.append("reader PDF export failed")
    for figure in report_figures:
        quality = figure.get("quality") or {}
        language_audit = quality.get("language") or {}
        if language_audit.get("status") == "fail":
            delivery_failures.append(f"{figure.get('figure_id')}: untranslated figure text")
        collision = quality.get("collision") or figure.get("collision_audit") or {}
        if collision.get("verdict") == "FIX BEFORE DELIVERY" or collision.get("fail_count", 0):
            delivery_failures.append(f"{figure.get('figure_id')}: figure collision QA failed")
        if (figure.get("page_qa") or {}).get("total_fail", 0):
            delivery_failures.append(f"{figure.get('figure_id')}: paginated figure QA failed")
        if (figure.get("vision_observation") or {}).get("error"):
            delivery_failures.append(f"{figure.get('figure_id')}: vision interpretation failed")
    if insights_enabled and (not insights_payload or insights_payload.get("error")):
        delivery_failures.append("report interpretation failed: " + str((insights_payload or {}).get("error") or "no validated interpretation"))
    if delivery_failures:
        warnings.extend(delivery_failures)
        if status != "failed":
            status = "partial" if ok else "failed"

    manifest = {
        "artifact_manifest_summary": _artifact_manifest_summary(results),
        "method_assessment": {
            "path": "method_assessment.json",
            "statistical_selection_count": len(method_assessment.get("statistical_selections") or []),
            "execution_audit_count": len(method_assessment.get("execution_audits") or []),
            "producer_count": len(method_assessment.get("producer_execution") or []),
        },
        "method_assessment_path": "method_assessment.json",
        "contract_validation": method_assessment.get("contract_validation"),
        "scientific_assessment": method_assessment.get("scientific_assessment"),
        "execution_method_facts": {
            "step_count": len(execution_method_facts.get("steps") or [])
            if isinstance(execution_method_facts, dict) else 0,
            "path": "method_assessment.json",
        },
        "scope_coverage": scope_coverage,
        "candidate_quality": candidate_quality,
        "contract_version": CONTRACT_VERSION,
        "upstream_execution": inv.get("upstream_execution", "unknown"),
        "upstream_failures": inv.get("upstream_failures", []),
        "status": status,
        "language": language,
        "figure_language": "en",
        "language_source": language_source,
        "presentation_status": report_model.get("presentation_status", "ok"),
        "missing_required_formats": missing_required_formats,
        "delivery_failures": delivery_failures,
        "plan_warnings": parsed.get("warnings") or [],
        "execution_plan": str(results / "plan_final.json") if final_plan is not None else None,
        "evidence_ledger": str(results / "evidence_ledger.jsonl"),
        "evidence_count": len(evidence_ledger),
        "references": [{"source_id": item.get("source_id"),
                        "chunk_id": item.get("chunk_id"),
                        "title": item.get("title"),
                        "source_path": item.get("source_path"),
                        "source_span": item.get("source_span"),
                        "content_hash": item.get("content_hash")}
                       for item in evidence_ledger],
        "results_dir": str(results.resolve()) if results.exists() else str(results),
        "output_dir": str(out.resolve()),
        "metadata_csv": str(meta) if meta else None,
        "figure_mode": figure_mode,
        "report_only": reused_figures is not None,
        "figures": [
            {
                "figure_id": f.get("figure_id"),
                "plot_type": f.get("plot_type"),
                "status": f.get("status"),
                "png": f.get("png"),
                "svg": f.get("svg"),
                "caption": f.get("caption"),
                "missing_reason": f.get("missing_reason"),
                "literature_style": f.get("literature_style"),
                "literature_evidence": f.get("literature_evidence"),
                "style_note": f.get("style_note"),
                "reference_panel": f.get("reference_panel"),
                "semantic_audit": f.get("semantic_audit"),
                "quality": f.get("quality"),
                "journal_export": f.get("journal_export"),
                "figure_language": f.get("language"),
                "language_audit": f.get("language_audit"),
                "layout_manifest": f.get("layout_manifest"),
                "data_dir": f.get("data_dir"),
                "source_artifact": (f.get("plot_config_hint") or {}).get("source_artifact"),
                "contrast_id": (f.get("plot_config_hint") or {}).get("contrast_id"),
                "groups": (f.get("plot_config_hint") or {}).get("groups"),
                "execution_facts": f.get("execution_facts"),
                "execution_fact_corrections": f.get("execution_fact_corrections"),
                "facts": f.get("facts"),
                "limitations": f.get("limitations"),
            }
            for f in figures
        ],
        "report_figures": [
            {
                "figure_id": card.get("figure_id"),
                "plot_type": card.get("plot_type"),
                "status": card.get("status"),
                "png": f.get("png"),
                "rel": card.get("rel"),
                "source": card.get("source"),
                "caption": card.get("caption"),
                "data_dir": f.get("data_dir"),
                "semantic_audit": f.get("semantic_audit"),
                "execution_facts": f.get("execution_facts"),
                "execution_fact_corrections": f.get("execution_fact_corrections"),
                "data_narrative": f.get("data_narrative"),
                "journal_export": f.get("journal_export"),
                "vision_observation": f.get("vision_observation"),
                "interpretation": figure_interp.get(str(f.get("figure_id") or "")),
            }
            for f, card in zip(report_figures, figure_cards)
        ],
        "figure_cards": str(figure_cards_path),
        "report_layout": "manuscript",
        "figure_plan": custom_figure_result["plan"],
        "literature_style": _literature_summary(figures, goal),
        "report": {
            "content_review": report_model.get("content_review"),
            "use_literature": interpretation_literature,
            "markdown": str(report_path),
            "audit_markdown": str(audit_path),
            "model_json": str(model_path),
            "schema_version": report_model["schema_version"],
            "pdf": str(pdf_path) if pdf_path else None,
            "insights_enabled": insights_enabled,
            "literature_evidence": (insights_payload or {}).get("context_snapshot", {}).get("literature_evidence"),
            "insights_json": str(out / "report_insights.json")
            if insights_payload and insights_payload.get("markdown")
            else None,
        },
        "captions": str(captions_path),
        "warnings": warnings,
        "n_rendered": len(rendered_by_c),
        "n_supplemented_existing": len(supplemented_existing),
        "n_report_figures": len(ok),
        "n_incomplete": len(failed),
        "n_not_applicable": len(not_applicable_figures),
        "not_applicable_figures": not_applicable_figures,
        "incomplete_figures": [
            {
                "plan_figure_id": f.get("plan_figure_id") or f.get("figure_id"),
                "plot_type": f.get("plot_type"),
                "status": f.get("status"),
                "missing_reason": f.get("missing_reason"),
            }
            for f in failed
        ],
        "figure_checklist": figure_checklist,
        "figure_checklist_md": figure_checklist_md,
    }
    if export_publication and reused_figures is None:
        from agent_c.runtime_publication import export_publication as export_current_figures

        try:
            publication = export_current_figures(
                figures, out, meta, language=language, figure_language="en"
            )
        except Exception as exc:
            publication = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        manifest["publication"] = publication
        if publication.get("status") in {"failed", "partial"}:
            warnings.append("科研图册导出未完整完成: " + str(publication.get("error") or
                             publication.get("limitations") or publication.get("status")))
            if manifest["status"] == "ok":
                manifest["status"] = "partial"
    if repro_checklist is not None:
        manifest["reproduction_checklist"] = repro_checklist
        manifest["repro_recipe_id"] = repro_recipe_id
    if preserved:
        manifest["report"].update(preserved.get("report") or {})
        manifest["preserved_features"] = preserved.get("summary") or []
    manifest_path = out / "agent_c_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest["manifest"] = str(manifest_path)
    parsed_path = out / "parsed_plan.json"
    parsed_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
    inv_path = out / "results_inventory.json"
    inv_path.write_text(json.dumps(inv, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
