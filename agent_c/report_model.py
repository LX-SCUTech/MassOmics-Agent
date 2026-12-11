"""Versioned, evidence-bound reader content shared by CLI, Web, Markdown and PDF.

This module consumes C facts; it never runs analysis, selects features or calls a model.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from agent_c.report_builder import _analysis_scope_lines, _clean_objective
from agent_c.report_language import valid_objective_translation
from agent_c.report_presentation import (
    build_presentation,
    localize_known_text,
    objective_is_foreign,
)

SCHEMA_VERSION = "c-manuscript-report/3.2"


def _unique(items):
    return list(dict.fromkeys(str(x).strip() for x in items if str(x).strip()))


def _join(items):
    return "；".join(str(x).rstrip("。；;") for x in items)


def _display(value):
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)


def _conservative_objective(zh: bool) -> str:
    return (
        "本次分析目标原文与报告语言不一致；正文以已执行方法与已验证结果为主，"
        "不声称已完整还原原目标（原文见审计）。"
        if zh
        else "The original objective is not in the report language; the body relies on executed "
        "methods and verified results and does not claim a complete restoration of the original "
        "goal (original text retained in the audit)."
    )


def _untranslated_notice(zh: bool) -> str:
    return (
        "另有方法限制尚未完成语言转换，科学解释因此不完整；原文保留在审计报告。"
        if zh
        else "Some method limitations are not yet available in the report language, so the "
        "scientific interpretation is incomplete; the original text is retained in the audit report."
    )


def _untranslated_placeholder(zh: bool) -> str:
    return (
        "有一项方法限制未能以报告语言呈现（原文见审计报告）。"
        if zh
        else "A method limitation could not be rendered in the report language "
        "(original wording in the audit report)."
    )


def build_report_model(
    *,
    plan: dict,
    inventory: dict,
    figures: list[dict],
    incomplete_figures: list[dict] | None = None,
    method_assessment: dict | None = None,
    language: str | None = None,
    language_source: str | None = None,
    original_goal: str | None = None,
    objective_translation: dict | None = None,
    insights: dict | None = None,
    insights_enabled: bool = False,
    warnings: list[str] | None = None,
) -> dict:
    """Use current validated figure facts, never planned observations, as answers."""
    assessment = method_assessment or {}
    method = assessment.get("execution_method_facts") or {}
    zh = (language or (plan.get("reporting_plan") or {}).get("language") or "zh").startswith("zh")
    original_objective = str(original_goal or plan.get("original_objective") or plan.get("objective") or "")
    raw_objective = _clean_objective(original_objective)
    objective_status = "observed"
    if not raw_objective:
        objective = (
            "未提供分析目标；不能从图型推测研究问题。"
            if zh
            else "No objective supplied; research questions cannot be inferred from plot types."
        )
    elif objective_is_foreign(raw_objective, zh=zh):
        if valid_objective_translation(objective_translation, raw_objective, language="zh" if zh else "en"):
            objective = objective_translation["text"].strip()
            objective_status = "translated"
        else:
            objective = _conservative_objective(zh)
            objective_status = "conservative_untranslated"
    else:
        objective = raw_objective
    if len(objective) > 400:
        # Detailed execution instructions belong in the audited plan, not the lead.
        objective = re.split(r"(?<=[。.!?！？])\s*", objective, maxsplit=1)[0]
    untranslated: list[dict] = []

    def localize(text, source: str) -> str:
        shown, fully_rendered = localize_known_text(text, zh=zh)
        if not fully_rendered:
            # The original wording is audited; the body keeps only a target-language pointer.
            untranslated.append({"original": str(text), "source": source})
            return _untranslated_placeholder(zh)
        return shown

    limitations = []
    if inventory.get("upstream_execution") in {"failed", "aborted"}:
        limitations.append(
            f"上游执行未完成，当前结果不足以支持完整目标。Upstream execution: {inventory.get('upstream_execution')}."
            if zh
            else "Upstream execution is incomplete; the full objective cannot be answered."
        )
    # Existing scope gate retains missing measurements that materially affect the goal.
    limitations += [x for x in _analysis_scope_lines(plan, inventory, zh=zh) if x and not x.startswith("#")]
    if method.get("planned_not_executed"):
        names = [x.get("label") or x.get("fact") or "method" for x in method["planned_not_executed"]]
        limitations.append(
            ("计划方法缺少落实证据：" if zh else "Planned methods lack execution evidence: ") + ", ".join(names)
        )
    for key in ("method_gaps", "method_conflicts", "runtime_parameter_adjustments"):
        for item in assessment.get(key) or []:
            label = item.get("label") or item.get("parameter") or item.get("fact") or item.get("tool") or "method"
            # Keep raw planned/effective parameter records in the audit; the
            # reader describes their scientific consequence without a key dump.
            label_text = str(label).lower()
            if any(term in label_text for term in ("validation", "fold", "component")):
                consequence = ("方法偏差：计划中的验证要求未获完整执行证据，预测可靠性须按实际内部验证解释。" if zh
                               else "Method deviation: planned validation requirements lack complete execution evidence; predictive reliability follows the actual internal validation.")
            elif any(term in label_text for term in ("qc", "normal", "background", "presence")):
                consequence = ("方法偏差：预处理或质量控制与参考要求存在未核实之处；漂移、背景及缺失值处理的可比性受限，详见审计。" if zh
                               else "Method deviation: preprocessing or QC differs from unverified reference requirements; comparability of drift, background and missing-value handling is limited; see audit.")
            elif any(term in label_text for term in ("reference", "cosine", "matched", "library")):
                consequence = ("方法偏差：谱库或分子网络与参考要求存在替代或证据缺口；候选匹配不代表结构确证，详见审计。" if zh
                               else "Method deviation: library/network requirements involve substitutions or evidence gaps; candidate matches do not confirm structures; see audit.")
            else:
                consequence = ("方法偏差：部分参考方法与实际执行尚未完成逐项一致性核验，不据此宣称完整复现；原参数与来源见审计。" if zh
                               else "Method deviation: some reference methods have not been fully reconciled with execution; complete reproduction is not established; raw parameters and sources are audited.")
            limitations.append(consequence)
    scope = assessment.get("scope_coverage") or {}
    if scope.get("blocked_cross_namespace") or scope.get("namespace_conflicts"):
        limitations.append(
            "候选与丰度集合的命名空间不一致，不能跨集合推断身份或覆盖率。"
            if zh
            else "Candidate and abundance namespaces differ; cross-set identity/coverage is not established."
        )
    intersections = assessment.get("annotation_intersections") or {}
    limitations += intersections.get("limitations") or []
    for record in assessment.get("execution_audits") or []:
        data = record.get("facts") or {}
        if not isinstance(data, dict):
            continue
        if (
            data.get("status") in {"failed", "incomplete", "aborted"}
            or data.get("passed") is False
            or data.get("qc_passed") is False
        ):
            limitations.append(
                ("质量/方法审计未通过：" if zh else "Quality/method audit failed: ")
                + str(record.get("path"))
                + "; "
                + str(data.get("reason") or data.get("error") or data.get("status") or "failed")
            )
        for text in data.get("limitations") or []:
            limitations.append(str(text))
    if assessment.get("feature_entities"):
        limitations.append(assessment["feature_entities"].get("interpretation_boundary", ""))
    limitations += [str(x) for x in (assessment.get("limitations") or [])]
    for err in assessment.get("read_errors") or []:
        limitations.append(("证据读取不完整：" if zh else "Incomplete evidence read: ") + str(err))
    if insights_enabled and insights and not insights.get("error"):
        limitations += insights.get("limitations") or []
    if insights_enabled and (not insights or insights.get("error")):
        limitations.append(
            "解释未完成，以下只保留可核对事实。"
            if zh
            else "Interpretation incomplete; only verifiable facts are retained."
        )
    limitations += [w for w in warnings or [] if any(s in w.lower() for s in ("失败", "未生成", "failed", "error"))]
    findings: list[dict] = []
    groups: dict[str, list[dict]] = {}
    plans = {str(f.get("figure_id")): f for f in plan.get("required_visualization", []) if isinstance(f, dict)}
    for fig in figures:
        fid = str(fig.get("figure_id") or "")
        planned_id = str(fig.get("plan_figure_id") or fid)
        spec = plans.get(planned_id, {})
        if not fig.get("plan_figure_id"):
            matching = [item for item in plans.values() if item.get("plot_type") == fig.get("plot_type")]
            spec = matching[0] if len(matching) == 1 else {}
        # Purpose/interpretation is a plan-supplied question, not a conclusion.
        question = str(spec.get("purpose") or fig.get("purpose") or "").strip()
        if (
            not question
            or question.startswith(("来源", "source Step", "Step ", "展示", "绘制", "生成", "输出"))
            or any(term in question for term in ("箱线图", "plot_config", "-log10", "白底", "配色"))
        ):
            # Plot instructions are not research questions or observed methods.
            question = objective
        if re.search(r"[A-Za-z_]+\s*=|\.csv\b", question):
            questions_by_type = {
                "pca": ("样本整体结构及质量控制样本表现如何？", "What sample structure and QC pattern were observed?"),
                "hca_dendrogram": ("样本在描述性聚类中有哪些相似性？", "What sample similarities appear in descriptive clustering?"),
                "plsda": ("监督模型如何描述实际样本分组？", "How does the supervised model describe the observed groups?"),
                "plsda_permutation": ("内部置换验证能支持什么结论？", "What does internal permutation validation support?"),
                "vip_bar": ("哪些特征对当前监督模型贡献较大？", "Which features contribute most to the current supervised model?"),
                "annotated_heatmap": ("实际入选特征的丰度模式如何？", "What abundance patterns occur in the observed selection?"),
                "annotated_network": ("谱相似网络和候选注释支持哪些结构联系？", "What structural relationships are supported by spectral networks and candidate annotations?"),
                "chemical_class_bar": ("候选化学类别及未分类部分有多少？", "How many candidate chemical classes and unclassified features were observed?"),
            }
            question = questions_by_type.get(str(fig.get("plot_type")), (objective, objective))[0 if zh else 1]
        narrative = fig.get("data_narrative") or {}
        data_source = fig.get("data_path") or fig.get("data_dir")
        facts = _unique(narrative.get("bullets") or narrative.get("sentences") or list(fig.get("facts") or []))
        raw_narrative_facts = list(facts)
        stats = narrative.get("stats") or {}
        if fig.get("plot_type") == "volcano" and stats.get("differential_statistics"):
            rule = stats["differential_statistics"]
            count = stats.get("n_features")
            facts = [(f"差异检验覆盖 {count} 个特征；比较组 {rule.get('group2')} 相对参照组 {rule.get('group1')}，实际检验、阈值和效应尺度见统计结果。" if zh else
                      f"Difference testing covers {count} features; {rule.get('group2')} is compared with reference {rule.get('group1')}. Actual tests, thresholds and effect scales are reported in the statistical results.")]
        if fig.get("plot_type") == "feature_abundance":
            semantic = fig.get("semantic_audit") or {}
            semantic = semantic.get("semantic_audit") or semantic
            if semantic.get("comparison_scope") == "omnibus":
                facts = ["多组丰度图沿用全family校正后的总体组间检验 BH q；不是两两比较。每个生物样本点均保留，展示子集不重新检验。" if zh else
                         "The multi-group abundance plot retains the full-family omnibus BH q, which is not a pairwise comparison. Every biological sample is shown; the displayed subset is not retested."]
            else:
                facts = ["丰度图保留每个生物样本点，并沿用完整检验家族的校正后 p 值；未对展示子集重新检验。" if zh else
                         "The abundance plot retains each biological sample and the adjusted p values from the full testing family; the displayed subset is not retested."]
        read_errors = [
            x
            for x in facts
            if any(
                s in x for s in ("出错", "未安装", "无法读取", "未找到", "未绑定唯一", "暂无结构化", "无可用", "缺少")
            )
        ]
        facts = [x for x in facts if x not in read_errors]
        bounds = list(fig.get("limitations") or []) + read_errors
        pt = str(fig.get("plot_type") or "")
        if pt in {"pca", "plsda", "oplsda", "plsda_scores", "oplsda_scores"}:
            bounds.append(
                "得分与组轮廓仅描述样本结构，不是组间显著性检验，也不证明外部预测可靠。"
                if zh
                else "Scores and group contours describe sample structure; "
                "they are not group significance tests or external prediction validation."
            )
        if pt in {"vip", "volcano", "heatmap", "kegg", "network"}:
            bounds.append(
                "筛选或候选注释不等于结构确证；组间关联不证明因果、代谢流或机制。"
                if zh
                else "Selection/candidate annotation is not structural confirmation; "
                "association does not establish causation, flux or mechanism."
            )
        quality = fig.get("quality") or {}
        collision = quality.get("collision") or fig.get("collision_audit") or {}
        if collision.get("fail_count", 0) or collision.get("verdict") == "FIX BEFORE DELIVERY":
            bounds.append(
                "图件质量检查失败，需复核后使用。" if zh else "Figure quality check failed; review before use."
            )
        if (fig.get("page_qa") or {}).get("total_fail", 0):
            bounds.append("图件分页检查失败。" if zh else "Figure pagination check failed.")
        limitations += [f"{fid}: {x}" for x in bounds if x in read_errors or "失败" in x]
        interp = fig.get("interpretation") or {}
        if insights_enabled and insights:
            from agent_c.report_insights import figure_interpretations_index

            interp = figure_interpretations_index(insights).get(fid) or interp
        else:
            interp = {}
        explanation = _unique([interp.get("what_it_shows", ""), interp.get("link_to_objective", "")])
        if interp.get("caveats"):
            bounds.append(interp["caveats"])
        if not explanation:
            explanation = [
                (
                    "这些事实界定该问题的观测范围；未计算或未验证的生物学解释仍为证据不足。"
                    if zh
                    else "These facts define the observed scope; "
                    "uncomputed or unvalidated biological explanations remain unsupported."
                )
            ]
        finding = {
            "figure_id": fid,
            "plan_figure_id": planned_id,
            "question": question,
            "plot_type": pt,
            "caption": str(fig.get("caption") or ""),
            "image": str(fig.get("png") or ""),
            "has_internal_panels": bool(fig.get("has_internal_panels") or (fig.get("custom_spec") or {}).get("panels")),
            "status": "partial" if facts else "insufficient_evidence",
            "facts": [
                {
                    "text": t,
                    "source": data_source or "results_inventory.json",
                    "source_ref": f"figure:{fid}/data_narrative",
                    "stats": narrative.get("stats") or {},
                }
                for t in facts
            ],
            "raw_narrative_facts": raw_narrative_facts,
            "execution_facts": fig.get("execution_facts") or {},
            "explanation": [localize(text, f"figure:{fid}/interpretation") for text in explanation],
            "limitations": _unique(localize(text, f"figure:{fid}/limitations") for text in bounds),
        }
        findings.append(finding)
        groups.setdefault(question, []).append(finding)
    incomplete = incomplete_figures or []
    from agent_c.figure_checklist import is_observed_score_inapplicable

    for fig in incomplete:
        if is_observed_score_inapplicable(fig):
            continue
        fid = str(fig.get("plan_figure_id") or fig.get("figure_id") or "")
        spec = plans.get(fid, {})
        question = str(spec.get("purpose") or spec.get("title") or objective)
        groups.setdefault(question, [])
        limitations.append(
            f"{fid}: " + str(fig.get("missing_reason") or ("关键图未完成" if zh else "Required figure incomplete"))
        )
    # Preserve original objective as a distinct overall question, including unmet parts.
    questions = [
        {
            "id": "Q0",
            "text": objective,
            "status": "partial" if any(f["facts"] for f in findings) else "insufficient_evidence",
            "answer_direction": "observed_scope_only",
            "figure_ids": [f["figure_id"] for f in findings],
            "answer": _join(f["facts"][0]["text"] for f in findings if f["facts"])
            or ("证据不足，不能回答原问题。" if zh else "Insufficient evidence to answer the objective."),
        }
    ]
    for i, (question, fs) in enumerate(groups.items(), 1):
        evidence = [fact["text"] for f in fs for fact in f["facts"]]
        questions.append(
            {
                "id": f"Q{i}",
                "text": question,
                "status": "partial" if evidence else "insufficient_evidence",
                "answer_direction": "observed_scope_only" if evidence else "unknown",
                "answer": _join(evidence)
                or (
                    "证据不足；未完成或未提供有效数据。"
                    if zh
                    else "Insufficient evidence; valid data are absent or incomplete."
                ),
                "figure_ids": [f["figure_id"] for f in fs],
            }
        )
    methods = [
        {
            "name": k,
            "value": v.get("value"),
            "unit": v.get("unit"),
            "source": v.get("source"),
            "source_path": v.get("source_path"),
        }
        for k, v in (method.get("actual") or {}).items()
        if isinstance(v, dict) and v.get("status") == "observed"
    ]
    for index, stats in enumerate(assessment.get("differential_statistics") or [], 1):
        # Each audit owns its own comparison/scale; do not invent a global value.
        for key in (
            "group1",
            "group2",
            "effect_label",
            "test_scale",
            "effective_test_method",
            "use_fdr",
            "padj_threshold",
            "use_fc_threshold",
            "log2fc_threshold",
            "vip_threshold",
            "vip_operator",
            "univariate_family_size",
        ):
            if stats.get(key) is not None:
                methods.append(
                    {
                        "name": f"comparison {index} · {key}",
                        "value": stats[key],
                        "unit": None,
                        "source": stats.get("source"),
                        "source_path": f"$.differential_statistics.{key}",
                    }
                )
    if method.get("ambiguous"):
        limitations.append(
            "不同执行来源的方法值不一致，不能作为全局参数；详见审计。"
            if zh
            else "Method values differ across producers and cannot be treated as global parameters; see audit."
        )
    supporting_evidence = []
    for item in assessment.get("statistical_selections") or []:
        if (item.get("selection_statuses") or {}).get("n_univariate") != "observed":
            continue
        stats = item.get("differential_statistics") or {}
        n = item.get("n_univariate")
        denominator = stats.get("univariate_family_size") or stats.get("bh_family_size")
        if denominator is None:
            continue
        text = (
            f"保存的单变量差异集：{n}/{denominator} 个特征；VIP-only 集 {item.get('n_vip_only', 'unknown')} 个；"
            f"显著性与 VIP 联合集 {item.get('n_selected', 'unknown')} 个。三者是不同集合，不能互换。"
            if zh
            else f"Saved univariate set: {n}/{denominator} features; VIP-only: {item.get('n_vip_only', 'unknown')}; "
            f"significance/VIP joint set: {item.get('n_selected', 'unknown')}. These sets are not interchangeable."
        )
        supporting_evidence.append({"label": "统计选集" if zh else "Statistical selection", "text": text, "source": item.get("source")})
        questions[0]["answer"] += "；" + text
    limitations = _unique(localize(text, "limitations") for text in limitations)

    presentation = build_presentation(
        inventory=inventory,
        figures=figures,
        assessment=assessment,
        zh=zh,
    )
    reasons = list(presentation.get("reasons") or [])
    limitations += [localize(text, "presentation") for text in presentation.get("limitations") or []]
    if untranslated:
        limitations.append(_untranslated_notice(zh))
        reasons.append({
            "code": "untranslated_limitation",
            "detail": f"{len(untranslated)} fragment(s) retained in the audit",
        })
    if objective_status == "conservative_untranslated":
        reasons.append({
            "code": "objective_not_in_report_language",
            "detail": "conservative target-language objective; original text in the audit",
        })
    if insights_enabled and (not insights or insights.get("error")):
        reasons.append({
            "code": "interpretation_incomplete",
            "detail": str((insights or {}).get("error") or "no validated interpretation"),
        })
    presentation_status = "partial" if reasons else "ok"
    limitations = _unique(limitations)
    if not limitations:
        limitations = [
            "结论仅限当前数据和已验证事实；缺少证据不等于不存在差异。"
            if zh
            else "Conclusions are limited to verified facts; missing evidence is not evidence of no difference."
        ]
    limitations.sort(key=lambda text: 0 if any(term in text for term in ("训练折", "外部", "QC", "未完成", "失败", "fold", "external", "incomplete", "failed")) else 1)
    critical = [
        text
        for text in limitations
        if any(
            term in text
            for term in (
                "未通过",
                "失败",
                "未完成",
                "偏差",
                "缺少落实证据",
                "不一致",
                "不匹配",
                "未提供",
                "incomplete",
                "failed",
                "deviation",
            )
        )
    ]
    summary_limitations = _unique(critical + limitations[:2])
    summary = _join(f["facts"][0]["text"] for f in findings if f["facts"]) or questions[0]["answer"]
    selections = [x["text"] for x in supporting_evidence if x["label"] in {"Statistical selection", "统计选集"}]
    if selections:
        summary = _join(selections) + "；" + summary
    llm_sections = (
        (insights or {}).get("manuscript_sections")
        if isinstance(insights, dict) and not insights.get("error") else {}
    )
    llm_sections = llm_sections if isinstance(llm_sections, dict) else {}
    literature = ((insights or {}).get("context_snapshot") or {}).get("literature_evidence") or {}
    if not literature and isinstance((insights or {}).get("literature_evidence"), dict):
        literature = insights["literature_evidence"]
    literature_sources = literature.get("sources") or []
    references = list(plan.get("references") or [])
    for source in literature_sources:
        if isinstance(source, dict) and source not in references:
            references.append(source)
    observed_results = _join(
        fact["text"] for finding in findings for fact in finding.get("facts") or []
    )
    from agent_c.report_manuscript import evidence_blocks, method_prose, statistical_blocks, validate_sections

    actual_methods = method_prose(presentation, zh=zh)
    result_blocks = llm_sections.get("results") or []
    if not isinstance(result_blocks, list):
        result_blocks = []
    source_facts = ((insights or {}).get("context_snapshot") or {}).get("source_facts") or {}
    block_errors = validate_sections(llm_sections, figures, source_facts) if result_blocks else []
    if block_errors:
        result_blocks = []
        llm_sections = {}
        presentation_status = "partial"
        reasons.append({"code": "manuscript_contract", "detail": "; ".join(block_errors)})
    if not result_blocks:
        result_blocks = evidence_blocks(findings, zh=zh)
        if not result_blocks:
            result_blocks = statistical_blocks(presentation, zh=zh)
    candidate_counts = []
    if not llm_sections:
        selections = assessment.get("statistical_selections") or []
        for selection in selections:
            if (selection.get("selection_statuses") or {}).get("n_selected") != "observed":
                continue
            rule = selection.get("differential_statistics") or {}
            g1, g2 = rule.get("group1"), rule.get("group2")
            count = selection.get("n_selected")
            if type(count) is not int or count < 0 or (not (g1 and g2) and len(selections) != 1):
                continue
            candidate_counts.append(count)
            comparison = (f"{g1} 与 {g2} 的比较中" if zh else f"In the comparison of {g1} and {g2}") if g1 and g2 else (
                "在实际纳入分析的样本中" if zh else "Among the samples analysed")
            result_blocks.append({
                "title": "候选特征筛选" if zh else "Candidate feature selection",
                "text": (f"{comparison}，{count} 个特征同时满足差异检验和变量重要性筛选条件。"
                         if zh else f"{comparison}, {count} features met both the differential-test and variable-importance criteria."),
                "figure_ids": [], "evidence_refs": [selection["source"]] if selection.get("source") else [],
            })
    intro = str(llm_sections.get("introduction") or "").strip()
    discussion = str(llm_sections.get("discussion") or "").strip()
    conclusion = str(llm_sections.get("conclusion") or "").strip()
    abstract = str(llm_sections.get("abstract") or "").strip()
    report_title = str(llm_sections.get("title") or (insights or {}).get("title") or "").strip()[:200]
    if report_title:
        report_title, title_rendered = localize_known_text(report_title, zh=zh)
        if not title_rendered:
            untranslated.append({"original": str(llm_sections.get("title") or ""), "source": "manuscript_sections:title"})
            report_title = "科学报告" if zh else "Scientific report"
    if not intro:
        intro = objective
    if not discussion:
        discussion = (
            "当前证据仅支持已观察到的结果；生物学解释、因果关系和外推范围须结合独立证据评估。"
            if zh
            else "The current evidence supports only the observed results; biological interpretation, causality and generalization require independent evidence."
        )
    lead = result_blocks[0]["text"] if result_blocks else ""
    if len(candidate_counts) == 1:
        lead = result_blocks[-1]["text"]
    if not conclusion and candidate_counts:
        if any(candidate_counts):
            conclusion = ("联合筛选为独立样本复核提供了一组候选特征。" if zh else
                          "Joint screening identified candidate features for follow-up in independent samples.")
        else:
            conclusion = ("本次联合筛选未得到符合条件的候选特征。" if zh else
                          "No candidate features met the joint selection criteria.")
    if not conclusion:
        conclusion = lead or ("现有结果尚不足以回答研究问题。" if zh else
                              "The available results do not resolve the research question.")
    if not abstract:
        abstract = " ".join(filter(None, [objective, lead]))
    result_refs = list(dict.fromkeys(ref for block in result_blocks for ref in block.get("evidence_refs", []) if ref))
    manuscript_sections = {
        "abstract": {"text": abstract, "status": "drafted" if insights_enabled and llm_sections.get("abstract") else "evidence_summary",
                     "evidence_refs": result_refs},
        "introduction": {"text": intro, "status": "drafted" if llm_sections.get("introduction") else "background_missing",
                         "evidence_refs": [str(item.get("doi") or item.get("source") or "") for item in literature_sources if isinstance(item, dict)]},
        "methods": {"text": str(llm_sections.get("methods") or actual_methods),
                    "status": "observed" if actual_methods else "execution_evidence_missing",
                    "evidence_refs": [item.get("source") for item in methods if item.get("source")]},
        "results": {"text": observed_results or lead or ("证据不足，暂无可报告结果。" if zh else "Insufficient evidence for reportable results."),
                    "blocks": result_blocks,
                    "status": "observed" if result_blocks or observed_results else "insufficient_evidence",
                    "evidence_refs": result_refs},
        "discussion": {"text": discussion, "status": "drafted" if llm_sections.get("discussion") else "bounded_fallback",
                       "evidence_refs": result_refs},
        "conclusion": {"text": conclusion, "status": "drafted" if llm_sections.get("conclusion") else "evidence_summary",
                       "evidence_refs": result_refs},
        "limitations": {"text": _join(limitations), "status": "observed", "evidence_refs": []},
    }
    for name, item in manuscript_sections.items():
        source = f"manuscript_sections:{name}"
        rendered, fully_rendered = localize_known_text(item.get("text") or "", zh=zh)
        if not fully_rendered:
            untranslated.append({"original": item.get("text") or "", "source": source})
            rendered = _untranslated_placeholder(zh)
        item["text"] = rendered
    main_figures = []
    for block in result_blocks:
        for fid in block.get("figure_ids") or []:
            if fid not in main_figures and any(f["figure_id"] == fid and f["image"] for f in findings):
                main_figures.append(fid)
    return {
        "schema_version": SCHEMA_VERSION,
        "language": "zh" if zh else "en",
        "language_source": language_source,
        "title": report_title or ("科学报告" if zh else "Scientific report"),
        "objective": objective,
        "objective_status": objective_status,
        "original_objective": original_objective,
        "objective_translation": objective_translation,
        "summary": summary,
        "questions": questions,
        "findings": findings,
        "main_text_figures": [{"figure_id": fid, "number": i + 1} for i, fid in enumerate(main_figures)],
        "scope": {
            "upstream_execution": inventory.get("upstream_execution", "unknown"),
            "feature_entities": assessment.get("feature_entities") or {},
            "sample_groups": [
                f.get("data_narrative", {}).get("stats", {}).get("groups")
                for f in figures
                if f.get("data_narrative", {}).get("stats", {}).get("groups")
            ],
        },
        "methods": methods,
        "presentation": {
            "status": presentation_status,
            "reasons": reasons,
            "methods": presentation.get("method_items") or [],
            "statistics": presentation.get("statistics") or [],
            "audit_items": presentation.get("method_audit_items") or [],
            "unmapped_method_facts": presentation.get("unmapped_method_facts") or [],
            "untranslated_limitations": _unique(item["original"] for item in untranslated),
            "untranslated_audit": untranslated,
            "refs": presentation.get("refs") or {},
        },
        "presentation_status": presentation_status,
        "supporting_evidence": supporting_evidence,
        "limitations": limitations,
        "summary_limitations": summary_limitations,
        "next_steps": (
            [
                "针对上述未完成问题补齐实测数据和有效产物；核对方法偏差后再解释。",
                "候选身份及预测能力分别用标准品与独立样本验证。",
            ]
            if zh
            else [
                "Supply measurements and valid outputs for unanswered questions; "
                "resolve method deviations before interpretation.",
                "Validate candidate identities and prediction using standards and independent samples, respectively.",
            ]
        ),
        "references": references,
        "reader_limitations": (
            _unique((insights or {}).get("limitations") or [])
            + [text for text in limitations if any(k in text for k in ("失败", "未通过", "Upstream execution"))]
            + (["部分计划要求缺少相应实测数据，完整缺项记录见执行审计。" if zh else
                "Some planned requirements lack corresponding measurements; the full gap list is in the audit."]
               if incomplete else [])
            if llm_sections else limitations
        ),
        "manuscript_sections": manuscript_sections,
        "audit_markdown": "audit_report.md",
        "insights_enabled": insights_enabled,
        "content_review": ({"status": "partial", "errors": block_errors} if block_errors else
                           (insights or {}).get("content_review") or {
                               "status": "evidence_only" if not insights_enabled else "partial", "errors": []
                           }),
    }


def render_report_markdown(model: dict) -> str:
    """Pure presentation; PDF uses this exact content, never cached sidecars."""
    version = str(model.get("schema_version") or "")
    if version.startswith("c-manuscript-report/3"):
        return _render_manuscript_markdown(model)
    if version.startswith("c-reader-report/1") or "presentation" not in model:
        return _render_v1_markdown(model)
    text = _render_v2_markdown(model)
    return text if model["language"] == "zh" else text.translate(str.maketrans({"；": "; ", "，": ", ", "：": ": ", "。": ". "}))


def _render_manuscript_markdown(model: dict) -> str:
    """Render current manuscripts as findings; historical v3 keeps its layout."""
    if model.get("schema_version") == "c-manuscript-report/3":
        return _render_legacy_manuscript_markdown(model)
    from agent_c.report_manuscript import render_results

    zh = model["language"] == "zh"
    sections = model.get("manuscript_sections") or {}
    cited = set(re.findall(r"\[([A-Za-z][A-Za-z0-9_-]*)\]", json.dumps(sections, ensure_ascii=False)))
    references = [ref for ref in model.get("references") or []
                  if not isinstance(ref, dict) or ref.get("source_id") in cited or ref.get("doi")]

    def citations(text):
        for number, ref in enumerate(references, 1):
            if isinstance(ref, dict) and ref.get("source_id"):
                text = text.replace(f"[{ref['source_id']}]", f"[{number}]")
        return text
    names = [("abstract", "摘要", "Abstract"), ("introduction", "引言", "Introduction"),
             ("methods", "材料与方法", "Materials and Methods")]
    lines = [f"# {model['title']}", ""]
    for key, chinese, english in names:
        lines += [f"## {chinese if zh else english}", "", str((sections.get(key) or {}).get("text") or
                  ("未获得可核验资料。" if zh else "Verifiable evidence is unavailable.")), ""]
    lines += ["## 结果" if zh else "## Results", ""]
    lines += render_results(model, zh=zh) or [
        "证据不足，暂无可报告结果。" if zh else "No reportable result is available.", ""
    ]
    for key, chinese, english in [("discussion", "讨论", "Discussion"), ("conclusion", "结论", "Conclusion")]:
        lines += [f"## {chinese if zh else english}", "", str((sections.get(key) or {}).get("text") or ""), ""]
        if key == "discussion":
            # Failures and missing measurements remain visible; exhaustive technical
            # qualifications are available in the unabridged audit/model.
            limits = list(dict.fromkeys(model.get("reader_limitations", model.get("limitations")) or []))
            visible = [x for x in limits if not re.search(r"(?:steps|outputspace|inputspace)/|\.(?:csv|json|txt)\b|plot_config|PDF 碰撞", x, re.I)]
            if visible:
                lines += ["### 局限性" if zh else "### Limitations", "", _join(visible), ""]
    lines += ["## 参考文献" if zh else "## References", ""]
    for i, ref in enumerate(references, 1):
        label = (str(ref.get("title") or ref.get("doi") or ref.get("source_id") or "Source")
                 if isinstance(ref, dict) else str(ref))
        lines += [f"{i}. {label}", ""]
    if not references:
        lines += ["本次未提供经核验的参考文献。" if zh else "No verified references were supplied.", ""]
    if (model.get("content_review") or {}).get("status") != "pass":
        lines += ["报告形式：已保存结果的证据摘要。" if zh else
                  "Report form: evidence summary of saved results.", ""]
    lines += ["[完整图件与执行审计](audit_report.md)" if zh else
              "[Complete figures and execution audit](audit_report.md)", ""]
    return citations("\n".join(lines))


def _render_legacy_manuscript_markdown(model: dict) -> str:
    """Render a fixed manuscript structure from evidence-bound section blocks."""
    zh = model["language"] == "zh"
    sections = model.get("manuscript_sections") or {}
    title = str(model.get("title") or ("科学报告" if zh else "Scientific report"))

    def section_text(name: str, fallback: str) -> str:
        item = sections.get(name) or {}
        text = str(item.get("text") or "").strip()
        return text or fallback

    lines = [f"# {title}", "", "## 摘要" if zh else "## Abstract", "",
             section_text("abstract", model.get("summary") or ""), "",
             ("**关键词：** " if zh else "**Keywords:** ") + ("代谢组学；质谱" if zh else "metabolomics; mass spectrometry"), "",
             "## 引言" if zh else "## Introduction", "",
             section_text("introduction", model.get("objective") or ""), "",
             "## 材料与方法" if zh else "## Materials and Methods", ""]
    methods = model.get("methods") or []
    if methods:
        lines += ["| 方法/参数 | 本次运行记录 | 来源 |" if zh else "| Method/parameter | Observed value | Source |",
                  "|---|---|---|"]
        for item in methods:
            lines.append(f"| {_cell(item.get('name', ''))} | {_cell(_display(item.get('value')))} | {_cell(item.get('source') or '未记录' if zh else item.get('source') or 'not recorded')} |")
        lines.append("")
    else:
        lines += ["未获得可核验的实际方法记录；计划参数不视为已执行方法。" if zh else
                  "No verifiable execution method record is available; planned parameters are not treated as executed methods.", ""]
    lines += [section_text("methods", ""), "", "## 结果" if zh else "## Results", ""]
    findings = model.get("findings") or []
    if findings:
        for finding in findings:
            fig_id = str(finding.get("figure_id") or "")
            question = str(finding.get("question") or model.get("objective") or "")
            lines += [f"### {question}", ""]
            for fact in finding.get("facts") or []:
                lines += [str(fact.get("text") or ""), ""]
            if finding.get("image"):
                lines += [f"![{fig_id}]({finding['image']})", "",
                          f"**{('图 ' + fig_id[7:]) if zh and fig_id.startswith('Figure ') else fig_id}**",
                          str(finding.get("caption") or ""), ""]
            if finding.get("explanation"):
                lines += [_join(finding["explanation"]), ""]
            if finding.get("limitations"):
                lines += [("解释边界：" if zh else "Interpretation boundary: ") + _join(finding["limitations"]), ""]
    else:
        lines += [section_text("results", "证据不足，暂无可报告结果。" if zh else "Insufficient evidence for reportable results."), ""]
    if model.get("supporting_evidence"):
        lines += ["### 统计结果" if zh else "### Statistical results", "",
                  "| 证据 | 本次结果与解释边界 |" if zh else "| Evidence | Observed result and boundary |", "|---|---|"]
        lines += [f"| {_cell(item['label'])} | {_cell(item['text'])} |" for item in model["supporting_evidence"]]
        lines.append("")
    statistics = (model.get("presentation") or {}).get("statistics") or []
    if statistics:
        lines += ["### 统计结果" if zh else "### Statistical results", ""]
        for section in statistics:
            title = section["title"][0] if zh else section["title"][1]
            lines += [f"#### {title}", "",
                      "| 指标 | 结果 | 含义与边界 |" if zh else "| Metric | Result | Meaning and boundary |",
                      "|---|---|---|"]
            for item in section.get("items") or []:
                boundary = _join([item.get("meaning") or ""] + list(item.get("limitations") or []))
                lines.append(f"| {_cell(item.get('label') or '')} | {_cell(item.get('display_value') or '')} | {_cell(boundary)} |")
            lines.append("")
    lines += ["## 讨论" if zh else "## Discussion", "",
              section_text("discussion", "当前证据仅支持已观察到的结果。" if zh else "Current evidence supports only the observed results."), ""]
    limitations = model.get("limitations") or []
    if limitations:
        lines += ["### 局限性" if zh else "### Limitations", ""]
        lines += [f"- {item}" for item in limitations]
        lines.append("")
    lines += ["## 结论" if zh else "## Conclusion", "",
              section_text("conclusion", model["questions"][0]["answer"]), ""]
    lines += ["## 参考文献" if zh else "## References", ""]
    if model.get("references"):
        lines += [f"{index}. {_display(item)}" for index, item in enumerate(model["references"], 1)]
    else:
        lines += ["本次未提供经核验的参考文献。" if zh else "No verified references were supplied."]
    lines += ["", "## 报告状态" if zh else "## Report status", "",
              ("本报告按论文结构组织，尚非投稿稿件。执行审计和完整来源索引见" if zh else
               "This report uses a manuscript structure and is not a submission-ready manuscript. Execution audit and full source index: ")
              + " [audit_report.md](audit_report.md).", ""]
    return "\n".join(lines)


def _render_questions_and_findings(model: dict, zh: bool) -> list[str]:
    lines = [
        "## 分析问题与数据范围" if zh else "## Questions and data scope",
        "",
    ]
    for groups in model["scope"]["sample_groups"][:1]:
        lines += [("实际图表样本分组：" if zh else "Observed figure sample groups: ") + "、".join(f"{key}: {value}" for key, value in groups.items()), ""]
    entity = model["scope"].get("feature_entities") or {}
    if entity.get("status") == "observed":
        lines += [
            ("实体类型（不等于鉴定等级）：" if zh else "Entity types (not identification confidence): ")
            + "、".join(f"{({'small_molecule': '小分子', 'protein': '蛋白质', 'peptide': '肽', 'mass_feature': '质谱特征', 'unknown': '未知类型', 'other': '其他'}.get(key, key) if zh else key.replace('_', ' '))}: {value}" for key, value in (entity.get("counts") or {}).items() if value),
            "",
        ]
    lines += ["| 问题 | 回答状态 | 证据图 |" if zh else "| Question | Answer status | Figures |", "|---|---|---|"]
    for q in model["questions"]:
        # The full objective is already printed above; avoid a giant table cell.
        label = "原始分析目标" if zh else "Original objective"
        text = label if q["id"] == "Q0" else q["text"]
        status = (
            {"partial": "部分回答", "answered": "已回答", "insufficient_evidence": "证据不足"}.get(
                q["status"], q["status"]
            )
            if zh
            else q["status"]
        )
        lines += [f"| {q['id']}: {_cell(text)} | {status} | {', '.join(('图' + f[7:]) if zh and f.startswith('Figure ') else f for f in q['figure_ids']) or '—'} |"]
    lines += ["", "## 主要发现" if zh else "## Main findings", ""]
    embedded = set()
    for q in model["questions"][1:]:
        lines += [f"### {q['id']} · {q['text']}", "", ("**回答：** " if zh else "**Answer:** ") + q["answer"], ""]
        for fid in q["figure_ids"]:
            if fid in embedded:
                lines += [fid, ""]
                continue
            embedded.add(fid)
            f = next(x for x in model["findings"] if x["figure_id"] == fid)
            if f["image"]:
                lines += [f"![{fid}]({f['image']})", "", f"**{('图' + fid[7:]) if zh and fid.startswith('Figure ') else fid}**", ""]
            lines += [("解释：" if zh else "Interpretation: ") + _join(f["explanation"]), ""]
            lines += [("边界：" if zh else "Limits: ") + _join(f["limitations"]), ""] if f["limitations"] else []
            lines += [("证据来源索引：" if zh else "Evidence source index: ") + f"report_model.json → {fid}/facts", ""]
    return lines


def _render_v1_markdown(model: dict) -> str:
    """Render a legacy ``c-reader-report/1`` model without inventing v2 fields."""
    zh = model["language"] == "zh"
    lines = [
        f"# {model['title']}",
        "",
        "## 摘要" if zh else "## Summary",
        "",
        ("**目标：** " if zh else "**Objective:** ") + model["objective"],
        "",
        ("**主要回答：** " if zh else "**Main answer:** ") + model["summary"],
        "",
        ("**关键限制：** " if zh else "**Key limitations:** ")
        + _join(model.get("summary_limitations") or model["limitations"][:3]),
        "",
    ]
    lines += _render_questions_and_findings(model, zh)
    if model.get("supporting_evidence"):
        lines += [
            "## 统计证据与验证" if zh else "## Statistical evidence and validation",
            "",
            "| 证据 | 实际结果及解释边界 |" if zh else "| Evidence | Observed result and boundary |",
            "|---|---|",
        ]
        lines += [f"| {_cell(x['label'])} | {_cell(x['text'])} |" for x in model["supporting_evidence"]]
        lines += [""]
    lines += ["## 方法概览" if zh else "## Methods overview", ""]
    if model["methods"]:
        lines += [
            "| 实际方法/参数 | 有效值 |" if zh else "| Observed method/parameter | Effective value |",
            "|---|---|",
        ]
        lines += [
            f"| {_cell(x['name'])} | {_cell(_display(x['value']))} {_cell(x.get('unit') or '')} |"
            for x in model["methods"]
        ]
    else:
        lines += [
            "未获得足够执行审计，不把计划参数写成实际方法。"
            if zh
            else "Execution evidence is insufficient; planned parameters are not reported as applied."
        ]
    lines += ["", "## 结论与下一步" if zh else "## Conclusions and next steps", "", model["questions"][0]["answer"], ""]
    lines += [f"- {x}" for x in model["limitations"] + model["next_steps"]]
    if model["references"]:
        lines += ["", "## 参考文献" if zh else "## References", ""] + [f"- {_display(x)}" for x in model["references"]]
    lines += [
        "",
        "## 证据追溯" if zh else "## Evidence trace",
        "",
        "完整方法事实、计划冲突、未完成项与文件索引见 [审计报告](audit_report.md)；逐项来源见 report_model.json。"
        if zh
        else "Full method facts, plan conflicts, incomplete work and file index: "
        "[audit report](audit_report.md); individual sources: report_model.json.",
        "",
    ]
    return "\n".join(lines)


def _render_v2_markdown(model: dict) -> str:
    """Reader body from v2 presentation items: meaning/boundary, never a raw parameter dump."""
    zh = model["language"] == "zh"
    presentation = model["presentation"]
    lines = [
        f"# {model['title']}",
        "",
        "## 摘要" if zh else "## Summary",
        "",
        ("**目标：** " if zh else "**Objective:** ") + model["objective"],
        "",
        ("**主要回答：** " if zh else "**Main answer:** ") + model["summary"],
        "",
        ("**关键限制：** " if zh else "**Key limitations:** ")
        + _join(model.get("summary_limitations") or model["limitations"][:3]),
        "",
    ]
    lines += _render_questions_and_findings(model, zh)
    if model.get("supporting_evidence"):
        lines += [
            "## 统计证据与验证" if zh else "## Statistical evidence and validation",
            "",
            "| 证据 | 实际结果及解释边界 |" if zh else "| Evidence | Observed result and boundary |",
            "|---|---|",
        ]
        lines += [f"| {_cell(x['label'])} | {_cell(x['text'])} |" for x in model["supporting_evidence"]]
        lines += [""]
    sections = presentation.get("statistics") or []
    if sections:
        lines += ["## 统计结果" if zh else "## Statistical results", ""]
        for section in sections:
            title = section["title"][0] if zh else section["title"][1]
            lines += [f"### {title}", ""]
            lines += [
                "| 指标 | 结果 | 含义与边界 |" if zh else "| Metric | Result | Meaning and boundary |",
                "|---|---|---|",
            ]
            for item in section.get("items") or []:
                label = f"{item['label']} [{item.get('ref') or ''}]".strip()
                boundary = _join([item.get("meaning") or ""] + list(item.get("limitations") or []))
                lines += [f"| {_cell(label)} | {_cell(item.get('display_value') or '')} | {_cell(boundary)} |"]
            for note in section.get("notes") or []:
                lines += ["", f"> {note}"]
            lines += ["", ("来源编号对照见审计报告与 report_model.json。" if zh
                           else "Source-number mapping: audit report and report_model.json."), ""]
    lines += ["## 方法概览" if zh else "## Methods overview", ""]
    method_items = presentation.get("methods") or []
    if method_items:
        for item in method_items:
            lines += [f"- **{item['label']}**：{item['display_value']}" if zh
                      else f"- **{item['label']}**: {item['display_value']}"]
        boundaries = _unique(text for item in method_items for text in item.get("limitations") or [])
        if boundaries:
            lines += ["", ("**方法边界：** " if zh else "**Method boundaries:** ") + _join(boundaries)]
        lines += [
            "",
            ("完整复现参数（随机种子、软件版本与未映射字段）见 [审计报告](audit_report.md) 与 report_model.json。"
             if zh else
             "Full reproduction parameters (random seed, software version, unmapped fields) are in the "
             "[audit report](audit_report.md) and report_model.json."),
            "",
        ]
    else:
        lines += [
            "未获得足够执行审计，不把计划参数写成实际方法。"
            if zh
            else "Execution evidence is insufficient; planned parameters are not reported as applied.",
            "",
        ]
    lines += ["## 结论与下一步" if zh else "## Conclusions and next steps", "", model["questions"][0]["answer"], ""]
    lines += [f"- {x}" for x in model["limitations"] + model["next_steps"]]
    if model["references"]:
        lines += ["", "## 参考文献" if zh else "## References", ""] + [f"- {_display(x)}" for x in model["references"]]
    lines += [
        "",
        "## 证据追溯" if zh else "## Evidence trace",
        "",
        "完整方法事实、计划冲突、未完成项与文件索引见 [审计报告](audit_report.md)；逐项来源见 report_model.json。"
        if zh
        else "Full method facts, plan conflicts, incomplete work and file index: "
        "[audit report](audit_report.md); individual sources: report_model.json.",
        "",
    ]
    return "\n".join(lines)


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def write_reader_outputs(
    *,
    plan,
    inventory,
    figures,
    incomplete_figures,
    assessment,
    audit_markdown,
    output_dir,
    language=None,
    language_source=None,
    original_goal=None,
    objective_translation=None,
    insights=None,
    insights_enabled=False,
    warnings=None,
):
    out = Path(output_dir)
    model = build_report_model(
        plan=plan,
        inventory=inventory,
        figures=figures,
        incomplete_figures=incomplete_figures,
        method_assessment=assessment,
        language=language,
        language_source=language_source,
        original_goal=original_goal,
        objective_translation=objective_translation,
        insights=insights,
        insights_enabled=insights_enabled,
        warnings=warnings,
    )
    model = json.loads(json.dumps(model, ensure_ascii=False))
    for finding in model["findings"]:
        if finding["image"]:
            finding["image"] = os.path.relpath(Path(finding["image"]).resolve(), out.resolve())
    from agent_c.report_layout import prepare_report_layout

    prepare_report_layout(model, output_dir=out)
    # Full file index is intentionally unbounded in audit, never in the reader body.
    audit = "# 完整执行审计 / Execution audit\n\n" + audit_markdown
    audit += "\n\n## 完整结果文件索引 / Full result file index\n\n| File | Bytes |\n|---|---|\n"
    audit += "\n".join(f"| {_cell(x.get('rel', ''))} | {x.get('size', '')} |" for x in inventory.get("files") or [])
    audit += (
        "\n\n## 当前结构化方法与范围事实\n\n```json\n"
        + json.dumps(assessment, ensure_ascii=False, indent=2)
        + "\n```\n"
    )
    # Raw values, unmapped fields and untranslated originals stay retrievable here.
    audit += (
        "\n\n## 方法与统计展示映射 / Presentation mapping\n\n```json\n"
        + json.dumps(
            {
                "schema_version": model["schema_version"],
                "language": model.get("language"),
                "language_source": model.get("language_source"),
                "objective_status": model.get("objective_status"),
                "original_objective": model.get("original_objective"),
                "objective_translation": model.get("objective_translation"),
                "presentation_status": model.get("presentation_status"),
                "presentation": model.get("presentation"),
                "raw_methods": model.get("methods"),
                "figure_layout": model.get("figure_layout"),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n```\n"
    )
    audit_path = out / "audit_report.md"
    model_path = out / "report_model.json"
    audit_path.write_text(audit, encoding="utf-8")
    model_path.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
    return model, render_report_markdown(model), audit_path, model_path
