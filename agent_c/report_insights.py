"""Agent C 报告深度解读：基于方案 + B 结果 + 出图事实，LLM 生成意义/价值分析。

写报告（``use_llm=True``）时启用；论文复现同样允许有证据的解读。
"""
from __future__ import annotations

import json
import hashlib
import math
import re
from pathlib import Path
from typing import Any

from agent_c.plotting.json_parse import extract_first_json_object
from src.table_contracts import FEATURE_ALIASES
from agent_c.compat.table_contracts import FEATURE_ALIASES

INSIGHTS_SYSTEM = """你是代谢组学/质谱数据分析报告助手。你的任务是根据用户提供的**分析方案、结果文件清单、图表事实**，
撰写完整、紧凑的科研论文式报告。按研究发现组织正文，图表作为论证依据。

硬性规则：
1. 只能依据给定上下文推理；不得编造未出现的 p 值、VIP、样本数、显著特征名。
2. 区分「已产出文件/图表事实」与「方案中的预期观察」；后者不得写成已证实结论。
3. 说明分析**做了什么、能回答什么问题、对科研或应用有什么价值**；语气客观、科研写作风格。
4. 若数据不足，明确写「当前结果不足以支持……」，并建议补哪些分析。
5. 用用户消息中指定的目标语言输出 JSON（不要 markdown 代码块），结构：
{
  "title": "准确概括研究对象和问题的简洁标题，不声称首次或因果",
  "summary": "2-4 句总体概述",
  "manuscript_sections": {
    "abstract": "目的、实际方法、关键结果与边界；只使用上下文中的运行事实",
    "introduction": "仅依据 literature_evidence 写背景和研究依据；来源不足时明确说明，不杜撰研究空白",
    "methods": "按实际样本设计、预处理、统计和候选注释写连贯文字，保留关键参数",
    "results": [{"title": "研究发现主题", "text": "综合证据说明结果，用文内图号引用，不逐图写小节",
                 "figure_ids": ["Figure 1"], "evidence_refs": ["figure:Figure 1/data_narrative"],
                 "figure_layout": {"groups": [{"figure_ids": ["Figure 1"], "layout": "single", "size": "standard"}]}}],
    "discussion": "综合结果并讨论解释、替代解释及边界；与事实不符的数量由确定性验证回退",
    "conclusion": "仅回答证据支持的研究目标"
  },
  "key_findings": ["要点1", "要点2", ...],
  "figure_interpretations": [
    {
      "figure_id": "Figure 1",
      "plot_type": "pca",
      "what_it_shows": "结合数据支撑与读图观察，本图在结果层面的含义（2-3 句）",
      "link_to_objective": "与分析目标的对应关系（1 句）",
      "caveats": "解读边界或样本量等 caution（1 句）"
    }
  ],
  "analysis_role": "本分析在整体研究中的作用（1 段）",
  "scientific_value": "科学意义（1 段）",
  "application_value": "潜在应用或决策价值（1 段，若无则写暂无）",
  "limitations": ["局限1", ...],
  "next_steps": ["建议1", ...]
}
6. results 按研究发现合并相关图件，主文选择必要的代表图；其余图保留在附件，不要求逐图解读。figure_ids 只能引用已完成图。
本次每个结果块明确评估并输出 figure_layout（旧调用可省略）={"groups":[{"figure_ids":["Figure 1","Figure 2"],"layout":"pair"}]}。
布局只组织本块已有 figure_ids，不增加、删除或重排入选图；未分组图独立展示。
支持 single（1图，可选size=compact/standard/full）、pair（2图并排）、grid2（3–4图两列）、
grid2_last_full（3或5图，最后一图跨列）。仅将同一发现的互补证据组合，不机械拼接相邻图。
密集热图、VIP长标签、复杂网络或已有多面板图保持single/full；不以减少页数牺牲可读性。
不同样本范围、模型或比较不得暗示为同一分析；范围不明确时保留单图。无需组图时明确输出 single 布局，不省略评估结果。
每个结果块的 evidence_refs 必须使用 source_facts 的键或 figure:<figure_id>/data_narrative，且与该块引用的图一致。
无图结果块同样必须提供非空 evidence_refs；缺少支持证据的方法说明与范围限制放入方法或讨论，不单列为结果发现。
联合筛选规则必须完整保留实际的显著性、效应门槛和VIP条件；若use_fc_threshold=True，相关结果与讨论中描述联合选集时明确写出实际abs(log2FC)门槛。缺少该门槛会被拒收。
置换p值未达到实际显著性阈值时，不能声称模型在置换设计下优于随机标签；分别解释高拟合指标、内部Q2和不显著置换证据，不以拟合指标替代置换检验。
用（图N）引用本块图，主文图号由程序重排。结果不设“统计结果”小节，不写路径、QA日志、运行计数、提示词。
以肯定句说明现有结果支持的发现；重要边界集中到讨论，不逐图重复“不能说明/不是……而是……”。保留真实零结果、负效应和无显著差异。
引言背景逐段使用给定文献的 [source_id] 引用；没有依据不写研究空白。启发式类别明确写“候选/启发式分类”，
不得把类别名称当作结构确证；Benzenoids 等类别保留原标签以避免误译。Q²按实际交叉验证范围解释，不能称训练拟合。
摘要先交代实际比较对象，再用一句话给出最重要的观察。只保留影响理解的数量或效应，不逐项汇报模型指标、
筛选中间计数或变量排名。结果段先说哪些样本、特征或候选类别呈现何种模式，再用最少的定量证据和图号支撑。
得分图没有可靠分组依据时只描述可核实的范围。区分实际分析组与计划比较、特征与已鉴定化合物。
检验、校正与关键筛选标准集中在方法；轴解释比例等读图所需信息留在图注，完整参数和诊断留给执行审计。
讨论解释发现的意义及最影响解读的局限，结论直接回答研究问题。各节避免重复同一串数字。
主文通常选4–6张代表图，按信息需要决定；其余图在完整附件保留。摘要单段，结果合并为少数发现主题。
7. 高R²/Q²或置换p值小不能证明「无过拟合」「不存在过拟合风险」或外部预测可靠；只可说明在当前验证设计下优于随机标签基线，仍需独立验证。只有实际执行记录证明做过QC校正时，才讨论该校正是否在训练折内部；不得臆造未执行的批次校正。不得把特征筛选称作化合物确证鉴定。
8. Group 标签只是 metadata 标识，未提供编码含义时不得推断高低等级、优劣或加工顺序。横断面分组差异不能证明加工引起的代谢演变、代谢流或生化因果。
8. 原始样本组与监督分析组可以不同；按实际group_map及其来源解释。没有原文依据，不得称「被迫/强制合并」、归因为低丰度或程序限制。共表型相关系数仅衡量聚类树对距离的拟合，不证明生物学稳定性；碎片相似边不证明生化通路。
9. 主体叙述区分 fact（有源可核对的观察）、inference（有依据的推断）与 hypothesis（可检验假设）。未验证假设不因“尚未验证”本身而错误，但必须标明为 hypothesis；不得把候选注释、理论质量可行或计划阈值写成确证事实。
10. 方法参数/阈值等数字由程序渲染；不得新造或改写方法数值。可选输出 claims 数组，每项含 statement、type、source_fact；type=fact 必须引用程序给出的 source_fact。
11. 按 feature_entities 的实际类型描述特征；protein/peptide不解释为小分子，unknown称为特征。源给定名称不是本次质谱鉴定；化学结构、类别和机制解释须另有适用实体类型与实际化学证据，不能凭名称补推。按 differential_statistics 的真实检验尺度与效应公式解释，任意尺度均值差不能称真实log2倍数变化。
12. 没有创新性比较证据，不宣称“首次系统揭示/描绘”。当前分组关联不能写成加工或采摘“导致/驱动代谢重塑”；可作为明确标记、需独立实验检验的假设。热图的视觉模式不能独立验证候选筛选的生物学合理性或机制。
13. 化学类别图的Direct/Heuristic是classification_source的类别证据分组，Direct=0不等于谱库匹配数为0。谱库候选按候选审计计数，类别Unknown不等同于没有谱库候选；候选名称或SMILES的类别推断不构成结构确证。
9. 主体叙述区分 fact（有源可核对的观察）、inference（有依据的推断）与 hypothesis（可检验假设）。未验证假设不因“尚未验证”本身而错误，但必须标明为 hypothesis；不得把候选注释、理论质量可行或计划阈值写成确证事实。
10. 方法参数/阈值等数字由程序渲染；不得新造或改写方法数值。manuscript_sections 中的定量主张必须逐字依据 result_facts/source_facts；引言的来源必须能对应 literature_evidence.sources。可选输出 claims 数组，每项含 statement、type、source_fact；type=fact 必须引用程序给出的 source_fact。
11. 按 feature_entities 的实际类型描述特征；protein/peptide不解释为小分子，unknown称为特征。源给定名称不是本次质谱鉴定；化学结构、类别和机制解释须另有适用实体类型与实际化学证据，不能凭名称补推。按 differential_statistics 的真实检验尺度与效应公式解释，任意尺度均值差不能称真实log2倍数变化。
12. 没有创新性比较证据，不宣称“首次系统揭示/描绘”。当前分组关联不能写成加工或采摘“导致/驱动代谢重塑”；可作为明确标记、需独立实验检验的假设。热图的视觉模式不能独立验证候选筛选的生物学合理性或机制。
13. 化学类别图的Direct/Heuristic是classification_source的类别证据分组，Direct=0不等于谱库匹配数为0。谱库候选按候选审计计数，类别Unknown不等同于没有谱库候选；候选名称或SMILES的类别推断不构成结构确证。
"""


def collect_report_context(
    *,
    plan: dict[str, Any],
    inventory: dict[str, Any],
    figures: list[dict[str, Any]],
    goal_text: str = "",
    use_literature: bool = True,
    knowledge_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """汇总供 LLM 使用的结构化上下文（不含臆造统计）。"""
    from agent_c.report_manuscript import local_reference_evidence, research_context, sanitize_user_text

    task = research_context(str(plan.get("original_objective") or plan.get("objective") or goal_text))
    ctx: dict[str, Any] = {
        "objective": task["objective"],
        "goal_text": sanitize_user_text(goal_text or "").strip()[:800],
        "user_figure_intent": plan.get("user_figure_intent") or [],
        "data_understanding": (task["description"] or plan.get("data_understanding") or "").strip()[:1200],
        "workflow_steps": [],
        "expected_results": (plan.get("expected_results") or "").strip()[:800],
        "interpretation_guideline": (plan.get("interpretation_guideline") or "").strip()[:600],
        "result_summary_excerpt": (inventory.get("result_summary") or "").strip()[:1500],
        "results_dir": str(inventory.get("results_dir") or ""),
        "n_files": len(inventory.get("files") or []),
        "standard_files": {
            k: v for k, v in (inventory.get("standard_files") or {}).items() if v
        },
        "plottable_types": [
            str(p.get("plot_type")) for p in (inventory.get("plottable") or []) if p.get("plot_type")
        ],
        "figures": [],
        "quantitative_hints": [],
        "existing_result_pngs": [],
    }
    from agent_c.report_skills import load_report_skills

    ctx["reporting_skills"] = load_report_skills("manuscript_writing")
    ctx["method_assessment"] = collect_method_assessment(plan, Path(ctx["results_dir"]))
    # Only consume records from this run; these are evidence, not new analyses.
    feedback_records = {}
    for name in ("original_plan.json", "revised_plan.json", "scientific_diagnostic.json", "replan_trace.json"):
        record_path = Path(ctx["results_dir"]) / name
        if record_path.is_file():
            feedback_records[name] = json.loads(record_path.read_text(encoding="utf-8"))
    ctx["scientific_feedback"] = feedback_records
    for step in plan.get("workflow") or []:
        if isinstance(step, dict):
            ctx["workflow_steps"].append(
                {
                    "stage": step.get("stage") or step.get("step_id") or step.get("name"),
                    "task": step.get("task") or step.get("description") or step.get("operations"),
                    "output": step.get("output") or step.get("expected_output"),
                }
            )
        elif step:
            ctx["workflow_steps"].append({"task": str(step)[:200]})

    from agent_c.report_layout import image_metadata

    for fig in figures:
        ctx["figures"].append(
            {
                "figure_id": fig.get("figure_id"),
                "title": fig.get("title"),
                "plot_type": fig.get("plot_type"),
                "status": fig.get("status"),
                "purpose": fig.get("purpose") or fig.get("theme"),
                "expected_observation": fig.get("expected_observation"),
                "facts": fig.get("facts") or [],
                "missing_reason": fig.get("missing_reason"),
                "caption_excerpt": (fig.get("caption") or "")[:400],
                "data_narrative": fig.get("data_narrative") or {},
                "execution_facts": fig.get("execution_facts") or {},
                "vision_observation": fig.get("vision_observation") or {},
                "image_geometry": image_metadata(fig.get("png")),
                "has_internal_panels": bool(fig.get("has_internal_panels") or (fig.get("custom_spec") or {}).get("panels")),
                "deterministic_facts": _figure_deterministic_facts(fig),
                "quality": _compact_quality_for_model(fig.get("quality") or {}),
            }
        )
    ctx["figure_deterministic_facts"] = figure_deterministic_facts(figures)
    ctx["method_assessment"]["category_evidence"] = [
        row for fig in figures
        for row in ((fig.get("data_narrative") or {}).get("stats") or {}).get("category_records") or []
    ]
    assessment = ctx.get("method_assessment") or {}
    ctx["source_facts"] = build_source_fact_index(
        method_facts=assessment.get("execution_method_facts"),
        scope_coverage=assessment.get("scope_coverage"),
        candidate_quality=assessment.get("candidate_quality"),
        figures=figures,
    )

    ctx["quantitative_hints"] = _scan_quantitative_hints(
        Path(str(inventory.get("results_dir") or ""))
    )
    try:
        from agent_c.report_view import list_existing_result_pngs

        root = Path(str(inventory.get("results_dir") or ""))
        ctx["existing_result_pngs"] = [
            str(x.get("rel") or x.get("name"))
            for x in list_existing_result_pngs(root, exclude_under=root / "agent_c_output")
        ][:20]
    except Exception:
        pass
    ctx["result_facts"] = {
        key: ctx[key]
        for key in ("result_summary_excerpt", "figures", "quantitative_hints", "standard_files", "n_files")
    }
    evidence = {"text": "", "mode": "disabled", "sources": [], "error": None}
    if use_literature:
        from agent_c.plotting.literature_rag import retrieve_literature

        query = "\n".join(
            str(ctx.get(key) or "") for key in ("objective", "goal_text", "result_summary_excerpt")
        ).strip()
        evidence = retrieve_literature(query, purpose="interpretation",
                                       knowledge_context=knowledge_context,
                                       results_dir=inventory.get("results_dir"))
    supplied = local_reference_evidence(
        str(plan.get("original_objective") or plan.get("objective") or goal_text), enabled=use_literature
    )
    if supplied["sources"]:
        evidence["text"] = supplied["text"] + "\n" + evidence.get("text", "")
        evidence["sources"] = supplied["sources"] + evidence.get("sources", [])
        evidence["mode"] = "supplied_and_curated"
    evidence["supplied_errors"] = supplied["errors"]
    ctx["literature_evidence"] = evidence
    return ctx


def _compact_quality_for_model(quality: dict) -> dict:
    """Keep all quality decisions/counts; raw collision findings stay in artifacts."""
    compact = dict(quality)
    collision = compact.get("collision")
    if isinstance(collision, dict):
        collision = dict(collision)
        detail = collision.pop("detail", None)
        if isinstance(detail, dict):
            collision["detail_summary"] = {key: detail[key] for key in
                ("pdf", "page_count", "visible_text_box_count", "verdict", "summary", "auditable")
                if key in detail}
            collision["raw_findings_in_artifact"] = True
            collision["findings_count"] = len(detail.get("findings") or [])
        compact["collision"] = collision
    return compact


def _scan_quantitative_hints(results_dir: Path) -> list[str]:
    """从常见结果 CSV 读取可核对计数，供 LLM 引用。"""
    hints: list[str] = []
    if results_dir == Path(".") or not results_dir.is_dir():
        return hints
    try:
        import pandas as pd
    except ImportError:
        return hints

    scans = [
        ("volcano_results.csv", lambda df: _volcano_hint(df)),
        ("vip_scores.csv", lambda df: _vip_hint(df)),
        ("pca_scores.csv", lambda df: _scores_hint(df, "PCA")),
        ("plsda_scores.csv", lambda df: _scores_hint(df, "PLS-DA")),
        ("oplsda_scores.csv", lambda df: _scores_hint(df, "OPLS-DA")),
        ("kegg_compound_enrich.csv", lambda df: f"KEGG 富集表 {len(df)} 行"),
        ("network_nodes.csv", lambda df: _network_nodes_hint(df)),
        ("network_edges.csv", lambda df: f"网络边 {len(df)} 条"),
        ("tea_constituents.csv", lambda df: _tea_constituents_hint(df)),
        ("bioactivity_assays.csv", lambda df: f"生物活性 {len(df)} 行"),
        ("sensory_scores.csv", lambda df: f"感官评分 {len(df)} 行"),
        ("hca_matrix.csv", lambda df: f"HCA 矩阵 {len(df)}×{len(df.columns)}"),
        ("correlation_matrix.csv", lambda df: f"相关矩阵 {len(df)} 变量"),
        ("plsda_permutation.csv", lambda df: f"PLS-DA 实际置换 {len(df)} 次（专用表不含原模型行）；横轴置换索引，不是响应相似度sim"),
        ("statistical_analysis_simca_permutation.csv", _opls_permutation_hint),
        ("plsda_metrics.csv", _model_metrics_hint),
        ("statistical_analysis_simca_model_summary.csv", _model_metrics_hint),
        ("pcatest_global.csv", _pcatest_hint),
        ("pcatest_axes.csv", _pcatest_hint),
        ("pathway_analysis_fella_result.csv", _fella_hint),
        ("vip_selected_features.csv", lambda df: f"按配置VIP-only筛选 {len(df)} 个特征"),
        ("statistical_analysis_mixomics_differential.csv", lambda df: f"按配置显著性与VIP联合筛选 {len(df)} 个特征（零命中合法）"),
        ("statistical_analysis_simca_differential.csv", lambda df: f"按配置显著性与VIP联合筛选 {len(df)} 个特征（零命中合法）"),
        ("fbmn_nodes.csv", lambda df: _network_nodes_hint(df)),
        ("fbmn_edges.csv", lambda df: f"FBMN网络边 {len(df)} 条"),
        ("mass2motifs.csv", lambda df: f"Mass2Motif {len(df)} 条"),
        ("enhanced_nodes.csv", lambda df: f"注释节点 {len(df)} 个"),
    ]
    from src.active_artifacts import current_artifact_filter
    is_current = current_artifact_filter(results_dir)
    from agent_c.compat.active_artifacts import current_artifact_filter
    is_current = current_artifact_filter(results_dir)
    for name, fn in scans:
        for path in sorted(results_dir.rglob(name)):
            if not is_current(path):
                continue
            if any(part in {"agent_c_output", "_canonical_inputs", "_abc_handoff", "_failed_attempts"}
                   for part in path.relative_to(results_dir).parts):
                continue
            try:
                df = pd.read_csv(path)
                if name == "statistical_analysis_simca_permutation.csv":
                    from src.plot_contract import supervised_permutation_schema

                    dedicated = path.parent / "plsda_permutation.csv"
                    if supervised_permutation_schema(df.columns) == "plsda" and dedicated.is_file():
                        native = pd.read_csv(dedicated)
                        if (len(df) == len(native) + 1 and not df.empty
                                and float(df.iloc[0]["permutation"]) == 0.
                                and df.iloc[1:].reset_index(drop=True).equals(native)):
                            continue  # One producer's compatibility view, not a second model.
                        hints.append(f"{path.relative_to(results_dir)}: PLS-DA兼容与专用置换表不一致，不能合并为已验证模型证据")
                        continue
                if name == "statistical_analysis_simca_permutation.csv":
                    from agent_c.compat.plot_contract import supervised_permutation_schema

                    dedicated = path.parent / "plsda_permutation.csv"
                    if supervised_permutation_schema(df.columns) == "plsda" and dedicated.is_file():
                        native = pd.read_csv(dedicated)
                        if (len(df) == len(native) + 1 and not df.empty
                                and float(df.iloc[0]["permutation"]) == 0.
                                and df.iloc[1:].reset_index(drop=True).equals(native)):
                            continue  # One producer's compatibility view, not a second model.
                        hints.append(f"{path.relative_to(results_dir)}: PLS-DA兼容与专用置换表不一致，不能合并为已验证模型证据")
                        continue
                msg = fn(df)
                if msg:
                    hints.append(f"{path.relative_to(results_dir)}: {msg}")
            except (OSError, ValueError, KeyError):
                continue
    return hints[:24]


def _volcano_hint(df) -> str:
    n = len(df)
    parts = [f"{n} 特征"]
    if "Significant" in df.columns:
        sig = int(df["Significant"].fillna(False).astype(bool).sum())
        parts.append(f"Significant={sig}")
    if "p_value" in df.columns:
        parts.append(f"p<0.05 约 {int((df['p_value'] < 0.05).sum())} 个")
    return "；".join(parts)


def _vip_hint(df) -> str:
    n = len(df)
    if "VIP" in df.columns:
        high = int((df["VIP"].astype(float) > 1).sum())
        return f"{n} 行，VIP>1 约 {high} 个"
    return f"{n} 行"


def _opls_permutation_hint(df) -> str:
    from agent_c.compat.plot_contract import supervised_permutation_schema

    method = supervised_permutation_schema(df.columns)
    if method == "plsda":
        if df.empty or float(df.iloc[0]["permutation"]) != 0.:
            return "PLS-DA 兼容置换表缺少首行原模型标识，当前不可作真实置换证据"
        return (f"PLS-DA 兼容置换表 {len(df)} 行，首行permutation=0为原模型，实际置换 {len(df) - 1} 次；"
                "横轴置换索引，指标最终成分R2Y/Q2；不是OPLS响应相似度sim")
    if method != "oplsda":
        return "通用置换表schema未知或冲突，无法确定PLS/OPLS身份，当前不可作真实置换证据"
    if df.empty:
        return "OPLS-DA 置换表为空，没有实际置换分布，不能作模型验证证据"
    if not float(df.iloc[0]["sim"]) == 1.:
        return "OPLS-DA 置换表缺少原生sim/R2Y/Q2或首行原模型标识，当前不可作真实置换证据"
    return (f"OPLS-DA 原生ropls置换表 {len(df)} 行，首行为原模型，实际置换 {len(df) - 1} 次；"
            "横轴响应相似度sim，指标累计R2Y/Q2；未估计回归截距")


def _scores_hint(df, label: str) -> str:
    groups = ""
    column = "OriginalGroup" if label == "PCA" and "OriginalGroup" in df else "Group"
    if column in df.columns:
        vc = df[column].astype(str).value_counts()
        groups = "，分组 " + " / ".join(f"{k}×{v}" for k, v in vc.items())
    return f"{label} 得分 {len(df)} 行{groups}"


def _model_metrics_hint(df) -> str:
    if {"metric", "value"} <= set(df.columns):
        rows = df[["metric", "value"]].dropna()
        return "监督模型指标 " + "；".join(
            f"{row.metric}={row.value}" for row in rows.itertuples())
    if "component" in df.columns and not df.empty:
        from agent_c.model_components import select_final_component_row

        try:
            row, final_index = select_final_component_row(df)
        except ValueError as exc:
            return (f"PLS-DA 指标表 {len(df)} 行；最终成分行无法唯一确定"
                    f"（{exc}），不能报告单一模型指标")
        return f"PLS-DA 最终成分验证行（comp{final_index}）: {row}"
    return f"模型指标表 {len(df)} 行"


def _pcatest_hint(df) -> str:
    columns = {str(column).strip().casefold(): column for column in df.columns}
    probability = next((columns[name] for name in
                        ("p_value", "pvalue", "p", "p.value", "permutation_p", "perm_p",
                         "p_perm", "permutation_p_value")
                        if name in columns), None)
    if probability is None:
        return f"PCAtest 表 {len(df)} 行；缺少 p 值列，不能报告结构检验结果"
    import pandas as pd
    p = pd.to_numeric(df[probability], errors="coerce")
    reported = int(p.notna().sum())
    zero_n = int((p == 0).sum())
    global_table = "test" in columns and "axis" not in columns
    scope = ("全局统计量（" + "/".join(df[columns["test"]].astype(str)) + "）"
             if global_table else "轴")
    boundary = "全局统计量不是主成分轴；逐轴结果必须另读轴表。" if global_table else "逐轴p值不是全局Psi/Phi的p值。"
    return (f"PCAtest 表 {len(df)} 行，{reported} 个{scope}有报告 p 值"
            f"（其中 {zero_n} 个 p=0；p=0 表示无超越，保留为 0）；"
            + boundary + "检验多变量结构，不是组间差异检验，也不提供方向")


def _fella_hint(df) -> str:
    if "node_type" not in df.columns:
        return f"FELLA 表 {len(df)} 行；缺少 node_type，不能把全部行称为通路"
    counts = df["node_type"].astype(str).str.strip().str.casefold().value_counts()
    pathway_n = int(counts.get("pathway", 0) + counts.get("pathways", 0))
    other = len(df) - pathway_n
    return (f"FELLA 表 {len(df)} 行：pathway {pathway_n} 个，"
            f"module/enzyme/reaction 等其它节点 {other} 个；p_score 不是 BH-FDR，且无方向")


def _network_nodes_hint(df) -> str:
    msg = f"网络节点 {len(df)} 个"
    for col in ("Family", "family"):
        if col in df.columns:
            msg += f"，{df[col].nunique()} 个家族"
            break
    return msg


def _tea_constituents_hint(df) -> str:
    parts = [f"茶叶成分 {len(df)} 行"]
    if "metric" in df.columns:
        parts.append("指标 " + "/".join(df["metric"].astype(str).unique()[:4]))
    return "；".join(parts)


# 每图确定性事实：只来自图卡/data_narrative/data_audit，不用 LLM 生成。
_FIGURE_FACT_KEYS = (
    "plot_type",
    "selection",
    "selection_scope",
    "selection_file",
    "n_selected",
    "selected_count",
    "n_features",
    "n_candidates",
    "candidate_rows",
    "n_annotated",
    "annotated_count",
    "intersection_features",
    "n_samples",
)


def _load_figure_data_audit(fig: dict[str, Any]) -> dict[str, Any]:
    data_dir = fig.get("data_dir")
    if not data_dir:
        return {}
    path = Path(str(data_dir)) / "data_audit.json"
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _figure_deterministic_facts(fig: dict[str, Any]) -> dict[str, Any]:
    """提取一张图的确定性筛选/计数事实，供 LLM 约束与冲突回退。"""
    from agent_c.report_execution_facts import figure_execution_facts

    facts: dict[str, Any] = {"execution": figure_execution_facts(fig)}
    if fig.get("figure_id"):
        facts["figure_id"] = str(fig["figure_id"])
    if fig.get("plot_type"):
        facts["plot_type"] = str(fig["plot_type"])

    narrative = fig.get("data_narrative") if isinstance(fig.get("data_narrative"), dict) else {}
    stats = narrative.get("stats") if isinstance(narrative.get("stats"), dict) else {}
    for key in _FIGURE_FACT_KEYS:
        if stats.get(key) is not None:
            facts[key] = stats[key]
    for key in ("selection", "selection_scope", "selected_count", "n_selected", "n_features",
                "n_samples", "candidate_rows", "n_candidates"):
        if fig.get(key) is not None:
            facts.setdefault(key, fig[key])

    audit = _load_figure_data_audit(fig)
    if audit:
        selection = audit.get("selection")
        if isinstance(selection, str) and selection.strip():
            facts.setdefault("selection", selection.strip())
        elif isinstance(selection, dict):
            for key in ("scope", "selection", "file", "selection_file"):
                if selection.get(key) is not None:
                    facts.setdefault("selection" if key == "scope" else key, selection[key])
        selected_ids = audit.get("selected_ids")
        if isinstance(selected_ids, int):
            facts.setdefault("n_selected", selected_ids)
        elif isinstance(selected_ids, list):
            facts.setdefault("selected_ids", [str(x) for x in selected_ids])
            facts.setdefault("n_selected", len(selected_ids))
        annotated_ids = audit.get("annotated_selected_ids")
        if isinstance(annotated_ids, int):
            facts.setdefault("n_annotated", annotated_ids)
        elif isinstance(annotated_ids, list):
            facts.setdefault("annotated_selected_ids", [str(x) for x in annotated_ids])
            facts.setdefault("n_annotated", len(annotated_ids))
        for key in ("selected_count", "n_selected", "n_features", "n_candidates", "candidate_rows", "n_samples"):
            if audit.get(key) is not None:
                facts.setdefault(key, audit[key])
    if facts.get("n_selected") == 0:
        facts["empty_selection"] = True
    return facts


def figure_deterministic_facts(figures: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for fig in figures:
        fid = str(fig.get("figure_id") or "").strip()
        if fid:
            out[fid] = _figure_deterministic_facts(fig)
    return out


def deterministic_figure_sentence(facts: dict[str, Any], *, zh: bool = True) -> str:
    """把确定性事实渲染为一句可回退的图注，不含模型推断。"""
    if facts.get("empty_selection"):
        return ("当前筛选口径下无特征入选（零命中），本图不呈现热图内容。"
                if zh else "No features passed the configured selection; no heatmap content.")
    parts: list[str] = []
    if facts.get("selection"):
        parts.append(("筛选口径 " if zh else "Selection ") + str(facts["selection"]))
    if facts.get("n_selected") is not None:
        parts.append(f"入选特征 {facts['n_selected']} 个" if zh else f"{facts['n_selected']} selected features")
    if facts.get("n_annotated") is not None:
        parts.append(f"其中 {facts['n_annotated']} 个有注释候选" if zh else f"{facts['n_annotated']} annotated")
    if facts.get("candidate_rows") is not None:
        parts.append(f"候选行 {facts['candidate_rows']} 条" if zh else f"{facts['candidate_rows']} candidate rows")
    if facts.get("n_samples") is not None:
        parts.append(f"样本 {facts['n_samples']} 个" if zh else f"{facts['n_samples']} samples")
    if not parts:
        return ("本图未提供可核对的筛选计数。" if zh else "No auditable selection counts were provided.")
    return "；".join(parts) + "。"


def _marked_numbers(text: str, markers: tuple[str, ...]) -> set[int]:
    """只抽取被显式选择标记（来自/入选/selected…）限定的数字，避免误判注释计数。"""
    found: set[int] = set()
    for marker in markers:
        for match in re.finditer(
            rf"(\d+)\s*(?:个|条|features?|特征)?\s*{re.escape(marker)}", text, re.IGNORECASE
        ):
            found.add(int(match.group(1)))
        for match in re.finditer(rf"{re.escape(marker)}\s*[:：]?\s*(\d+)", text, re.IGNORECASE):
            found.add(int(match.group(1)))
    return found


def _figure_fact_conflicts(text: str, facts: dict[str, Any]) -> list[str]:
    """检查单图 LLM 文本与确定性事实的局部冲突（只在有据可查时报告）。"""
    conflicts: list[str] = []
    lowered = str(text).lower()
    selection = str(facts.get("selection") or "").lower()
    if "vip" in selection and ("联合" in text or "joint" in lowered):
        conflicts.append("selection_scope")
    if "joint" in selection and ("vip-only" in lowered or "仅vip" in lowered or "仅 vip" in lowered):
        conflicts.append("selection_scope")
    for key in ("n_selected", "selected_count"):
        value = facts.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            claimed = _marked_numbers(text, ("来自", "from", "入选", "selected"))
            if any(number != int(value) for number in claimed):
                conflicts.append(key)
    if facts.get("empty_selection") and any(
        token in text for token in ("富集", "显著", "代表性", "上调", "下调", "enriched")
    ):
        conflicts.append("empty_selection")
    return conflicts


def apply_deterministic_figure_fallback(
    parsed: dict[str, Any],
    figures: list[dict[str, Any]],
    *,
    zh: bool = True,
) -> list[dict[str, Any]]:
    """只回退与确定性事实冲突的 figure_interpretations 条目，保留其它已审阅解读。"""
    facts_by_id = figure_deterministic_facts(figures)
    items = parsed.get("figure_interpretations")
    if not isinstance(items, list):
        items = []
    corrections: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        fid = str(item.get("figure_id") or "").strip()
        facts = facts_by_id.get(fid)
        if not facts or fid in seen:
            continue
        seen.add(fid)
        text = " ".join(str(item.get(key) or "") for key in ("what_it_shows", "link_to_objective", "caveats"))
        conflicts = _figure_fact_conflicts(text, facts)
        if conflicts:
            item["what_it_shows"] = deterministic_figure_sentence(facts, zh=zh)
            item["caveats"] = ("LLM 解读与图件确定性事实冲突，已按事实回退；其余图不受影响。"
                               if zh else "LLM text conflicted with audited figure facts; reverted to facts only.")
            item["_deterministic_fallback"] = True
            item["_conflicts"] = conflicts
            corrections.append({"figure_id": fid, "conflicts": conflicts})
    if corrections:
        parsed["figure_interpretations"] = items
        parsed["deterministic_corrections"] = corrections
    return corrections


def _compact_model_audit(value: Any) -> Any:
    """Project bulk audit lists for the model; preserve complete local evidence.

    Parameters, counts, sample roles and source paths remain available. Long
    feature/cell lists carry explicit omissions and a digest, not an implicit
    sample presented as the complete result.
    """
    if isinstance(value, dict):
        return {key: _compact_model_audit(item) for key, item in value.items()}
    if isinstance(value, list):
        if len(value) > 128:
            encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf-8')
            return {
                "model_context_projection": "long audit list; preview is not a distribution",
                "item_count": len(value),
                "omitted_items": len(value) - 5,
                "sha256": hashlib.sha256(encoded).hexdigest(),
                "preview": [_compact_model_audit(item) for item in value[:5]],
            }
        return [_compact_model_audit(item) for item in value]
    return value


def _build_user_prompt(ctx: dict[str, Any], *, zh: bool = True) -> str:
    from agent_c.report_manuscript import writing_context

    ctx = writing_context(ctx)
    lang = "请用中文撰写。" if zh else "Write in English."
    assessment = dict(ctx.get("method_assessment") or {})
    if "execution_audits" in assessment:
        assessment["execution_audits"] = _compact_model_audit(assessment["execution_audits"])
    return (
        f"{lang}\n\n"
        "【适用写作技能：必须执行】\n"
        + "\n\n".join(str(skill.get("text") or "") for skill in ctx.get("reporting_skills") or [])
        + "\n\n"
        "【分析目标】\n"
        f"{ctx.get('objective') or ctx.get('goal_text') or '（未提供）'}\n\n"
        "【用户原始要求与审阅意见】\n"
        f"{json.dumps(ctx.get('user_figure_intent') or [], ensure_ascii=False)}\n\n"
        "【数据理解】\n"
        f"{ctx.get('data_understanding') or '（未提供）'}\n\n"
        "【工作流步骤】\n"
        + json.dumps(ctx.get("workflow_steps") or [], ensure_ascii=False, separators=(",", ": "))
        + "\n\n【结果目录概况】\n"
        f"文件数 {ctx.get('n_files')}；可出图类型 {', '.join(ctx.get('plottable_types') or []) or '无'}\n"
        f"标准映射 {json.dumps(ctx.get('standard_files') or {}, ensure_ascii=False)}\n\n"
        "【定量提示（来自 CSV，可引用）】\n"
        + ("\n".join(f"- {h}" for h in ctx.get("quantitative_hints") or []) or "（无）")
        + "\n\n【B 侧已有 PNG（可解读，路径相对 results_dir）】\n"
        + ("\n".join(f"- {p}" for p in ctx.get("existing_result_pngs") or []) or "（无）")
        + "\n\n【图表与事实】\n"
        + json.dumps(
            [_compact_model_audit(f) for f in ctx.get("figures") or []], ensure_ascii=False, separators=(",", ": ")
        )
        + ("\n状态为 missing_data/missing_metadata 的图件必须标缺，不得描述为已产出结果。\n" if zh else
           "\nFigures marked missing_data/missing_metadata must be labelled missing; do not describe them as produced results.\n")
        + "\n\n【每图确定性事实（不得与之矛盾；冲突时以本节为准）】\n"
        + json.dumps(ctx.get("figure_deterministic_facts") or {}, ensure_ascii=False, separators=(",", ": "))
        + "\n\n【B 结果摘要摘录】\n"
        f"{ctx.get('result_summary_excerpt') or '（无）'}\n\n"
        "【方案解读指南（计划意图，不证明已执行；不得当作已应用事实）】\n"
        f"{ctx.get('interpretation_guideline') or '只陈述可核对事实，不过度推断。'}\n"
        + "\n【程序渲染的方法数字（由程序给出，不得改写；如需在 claims 中引用，source_fact 必须使用下列键）】\n"
        + json.dumps(_compact_model_audit(ctx.get("source_facts") or {}), ensure_ascii=False, separators=(",", ": "))
        + "\n\n【方法落实与结果可比性（执行成功不等于复现成功；后续建议须有假设与信息收益）】\n"
        + "执行审计的长列表以样例、完整项数、明确省略数和完整列表SHA256呈现；"
        "全量证据保留在对应本地审计路径。不得从样例推断完整分布，数量结论使用显式counts。\n"
        + json.dumps(assessment, ensure_ascii=False, separators=(",", ": "))
        + "\n【文献解释证据：仅供背景与解释，不是本次实验观察；引用须来自 sources】\n"
        + json.dumps(ctx.get("literature_evidence") or {}, ensure_ascii=False, separators=(",", ": "))
        + "\n\n【claims 输出要求】\n"
        + ("可选输出 claims 数组，每项 {statement, type, source_fact, alternative, verification}。"
           "type 只能是 fact/inference/hypothesis。凡 type=fact 必须给出上方存在的 source_fact；"
           "无法给出源事实的陈述只能标为 inference。未验证机制/身份须标为 hypothesis，"
           "不会因“尚未验证”本身被判错；但虚构参数、把候选称作确证化合物、"
           "在未执行 target-decoy 时声称 FDR、或把计划阈值当实测值，仍会被纠正。"
           if zh else
           "Optionally emit a claims array; each item {statement, type, source_fact, alternative, verification}. "
           "type is fact/inference/hypothesis. type=fact requires an available source_fact above. "
           "Unverified mechanisms/identities must be hypothesis and are not penalized for being unverified.")
    )


def apply_grouping_fact_fallback(parsed: dict, assessment: dict, *, zh: bool = True) -> list[dict]:
    """Replace unsupported coercion claims with the observed analysis mapping."""
    mappings = []
    for audit in assessment.get("execution_audits") or []:
        facts = audit.get("facts") or {}
        if isinstance(facts.get("group_map"), dict):
            mappings.append(facts["group_map"])
    if not mappings:
        return []
    mapping = mappings[0]
    encoded = json.dumps(mapping, ensure_ascii=False, sort_keys=True)
    sources = [r.get("source") for r in assessment.get("requirements") or []
               if r.get("parameter") == "group_mapping" and r.get("source")]
    replacement = ((f"原始样本组与分析组分别保留；实际分析映射为 {encoded}。"
                    f"方法依据：{', '.join(dict.fromkeys(sources)) or '来源尚未确认'}。"
                    "不能据此推断样本低丰度或被迫合并，合并模型也不能单独证明被合并原组的判别能力。")
                   if zh else f"Original and analysis groups are distinct; observed mapping: {encoded}. "
                   "The mapping does not establish forced merging or low abundance, "
                   "or discrimination within merged groups.")
    corrections = []

    def visit(value, path):
        if isinstance(value, str) and re.search(
                r"(?:被迫|强制).{0,15}合并|(?:forced|compelled).{0,25}merg", value, re.I):
            corrections.append({"path": path, "original": value, "reason": "unsupported_grouping_cause"})
            return replacement
        if isinstance(value, list):
            return [visit(item, f"{path}[{i}]") for i, item in enumerate(value)]
        if isinstance(value, dict):
            return {key: visit(item, f"{path}.{key}") for key, item in value.items()}
        return value

    for key in list(parsed):
        parsed[key] = visit(parsed[key], key)
    if corrections:
        parsed["grouping_corrections"] = corrections
    return corrections


def generate_report_insights(
    *,
    plan: dict[str, Any],
    inventory: dict[str, Any],
    figures: list[dict[str, Any]],
    goal_text: str = "",
    language: str | None = None,
    llm_client: Any | None = None,
    temperature: float = 0.2,
    use_literature: bool = True,
    knowledge_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """调用 LLM 生成解读 JSON；失败时返回 error 字段。"""
    zh = (language or "zh").lower().startswith("zh")
    from agent_c.report_execution_facts import bind_figure_execution_facts, apply_execution_fact_fallback

    bind_figure_execution_facts(figures, zh=zh)
    ctx = collect_report_context(
        plan=plan,
        inventory=inventory,
        figures=figures,
        goal_text=goal_text,
        use_literature=use_literature,
        knowledge_context=knowledge_context,
    )
    payload: dict[str, Any] = {"source": "llm_demo", "context_snapshot": ctx}
    model_calls: list[dict[str, Any]] = []
    semantic_errors: list[str] = []

    def review_candidate(candidate):
        """Return concrete corrections for the same bounded drafting retry."""
        probe = json.loads(json.dumps(candidate, ensure_ascii=False))
        assessment = ctx.get("method_assessment") or {}
        corrections = []
        corrections += apply_deterministic_figure_fallback(probe, figures, zh=zh)
        corrections += apply_method_fact_fallback(
            probe, assessment.get("execution_method_facts") or {},
            candidate_facts=assessment.get("candidate_quality"), zh=zh)
        corrections += apply_statistical_selection_fallback(
            probe, assessment.get("statistical_selections") or [], zh=zh)
        corrections += apply_execution_fact_fallback(probe, figures, zh=zh)
        corrections += apply_claim_source_validation(probe, ctx.get("source_facts") or {}, zh=zh)
        corrections += apply_feature_entity_interpretation_fallback(
            probe, assessment, zh=zh,
            literature_sources=(ctx.get("literature_evidence") or {}).get("sources") or [])
        errors = [f"{c.get('path')}: {c.get('reason') or c.get('conflicts')}; "
                  f"rewrite this unsupported sentence: {c.get('original', '')}"
                  for c in corrections if str(c.get("path") or "").startswith("manuscript_sections")
                  and c.get("conflicts") != ["category_evidence_not_library_hits"]]
        literature = (ctx.get("literature_evidence") or {}).get("sources") or []
        ids = [str(source.get("source_id") or "") for source in literature]
        intro = str((candidate.get("manuscript_sections") or {}).get("introduction") or "")
        if any(ids) and not any(sid and f"[{sid}]" in intro for sid in ids):
            errors.append("introduction must cite supplied literature IDs, e.g. [L1]")
        return errors

    try:
        if llm_client is None:
            from agent_c.plotting.web_llm import WebLLMClient

            llm_client = WebLLMClient()
        messages = [
            {"role": "system", "content": INSIGHTS_SYSTEM},
            {"role": "user", "content": _build_user_prompt(ctx, zh=zh)},
        ]
        parsed = {}
        for attempt in range(2):
            try:
                raw = llm_client.think_complete(messages, temperature=temperature, max_tokens=8192)
            finally:
                metadata = getattr(llm_client, "last_response_metadata", {}) or {}
                model_calls.append({
                    "attempt": attempt + 1,
                    "requested_model": getattr(llm_client, "model", None),
                    "temperature": temperature,
                    **{key: metadata[key] for key in (
                        "status", "model", "requested_model", "response_model", "temperature",
                        "stream_chunks", "content_chunks", "content_chars", "reasoning_channel_seen",
                        "finish_reason", "usage", "token_budget") if key in metadata},
                })
                payload["model_calls"] = model_calls
            parsed = extract_first_json_object(str(raw or ""))
            from agent_c.report_manuscript import validate_sections

            section_errors = validate_sections(
                parsed.get("manuscript_sections"), figures, ctx.get("source_facts") or {}
            )
            semantic_errors = review_candidate(parsed) if isinstance(parsed.get("manuscript_sections"), dict) else []
            section_errors += semantic_errors
            payload.setdefault("manuscript_reviews", []).append({
                "attempt": attempt + 1, "errors": section_errors,
                "sections": parsed.get("manuscript_sections") if section_errors else None,
            })
            if (parsed.get("summary") or parsed.get("key_findings")) and not section_errors:
                break
            if attempt == 0:
                messages += [
                    {"role": "assistant", "content": str(raw or "")},
                    {"role": "user", "content": "上一次响应未满足完整报告合同：" + "; ".join(section_errors) + "。"
                     "请依据原始图件事实重新输出完整合法JSON，确保所有括号闭合。"
                     "按研究发现组织结果段落，补齐methods与results，引用有效图和证据，不逐图复述，"
                     "联合选集明确称联合选集并交代实际阈值；类别用可能/候选类别表达，背景引用给定来源。"
                     "Direct类别证据数与谱库候选数分别描述；结果只陈述有据的发现，边界放讨论。"
                     "必须重写指出的句子，不得原样返回；涉及类别时在类别名称前明确写‘可能归为’，"
                    "joint_selection_requires_effect_gate表示联合选集描述漏写实际效应门槛；"
                    "请从原始方法审计提取实际use_fc_threshold及log2fc_threshold，"
                    "在该结果或讨论段明确补全，禁止降低或删除门槛。"
                     "把结果段中‘需要注意’等解释边界整句移至讨论。Benzenoids 保留英文，不译成苯丙烷类。"
                     "不得补造结论，不要输出JSON以外的文字。"},
                ]
    except Exception as exc:
        from agent_c.compat.llm_errors import safe_llm_error_summary

        payload["error"] = safe_llm_error_summary(exc)
        payload["markdown"] = ""
        return payload

    if not raw or not str(raw).strip():
        payload["error"] = "LLM 返回为空"
        payload["markdown"] = ""
        return payload

    if not parsed.get("summary") and not parsed.get("key_findings"):
        payload["error"] = "LLM JSON 缺少 summary/key_findings"
        payload["raw"] = str(raw)[:2000]
        payload["markdown"] = ""
        return payload

    # 每张图的选择口径/计数事实优先；只回退与事实冲突的局部段落。
    assessment = ctx.get("method_assessment") or {}
    method_facts = assessment.get("execution_method_facts") or {}
    corrections = apply_deterministic_figure_fallback(parsed, figures, zh=zh)
    method_corrections = apply_method_fact_fallback(
        parsed, method_facts, candidate_facts=assessment.get("candidate_quality"), zh=zh)
    selection_corrections = apply_statistical_selection_fallback(
        parsed, assessment.get("statistical_selections") or [], zh=zh)
    execution_corrections = apply_execution_fact_fallback(parsed, figures, zh=zh)
    claim_corrections = apply_claim_source_validation(parsed, ctx.get("source_facts") or {}, zh=zh)
    summary_table_corrections = reconcile_summary_with_final_tables(
        parsed, Path(str(ctx.get("results_dir") or ".")), zh=zh)
    apply_grouping_fact_fallback(parsed, assessment, zh=zh)
    entity_corrections = apply_feature_entity_interpretation_fallback(
        parsed, assessment, zh=zh,
        literature_sources=(ctx.get("literature_evidence") or {}).get("sources") or [])
    remove_unsupported_grade_order(parsed, ctx)
    from agent_c.report_manuscript import validate_sections

    section_errors = validate_sections(parsed.get("manuscript_sections"), figures, ctx.get("source_facts") or {})
    section_errors += semantic_errors
    payload["content_review"] = {"status": "partial" if section_errors else "pass", "errors": section_errors}
    if section_errors:
        payload["error"] = "Manuscript contract: " + "; ".join(section_errors)
    else:
        payload.update(parsed)
    payload["model_calls"] = model_calls
    if corrections:
        payload["deterministic_corrections"] = corrections
    if method_corrections:
        payload["method_fact_corrections"] = method_corrections
    if selection_corrections:
        payload["statistical_selection_corrections"] = selection_corrections
    if execution_corrections:
        payload["execution_fact_corrections"] = execution_corrections
    if claim_corrections:
        payload["claim_source_corrections"] = claim_corrections
    if summary_table_corrections:
        payload["summary_table_corrections"] = summary_table_corrections
    if entity_corrections:
        payload["feature_entity_corrections"] = entity_corrections
    payload["markdown"] = "" if section_errors else format_insights_markdown(parsed, zh=zh)
    return payload


def remove_unsupported_grade_order(parsed: dict, context: dict) -> list[dict]:
    """Opaque metadata group codes do not establish high/low quality grades."""
    feedback = context.get("scientific_feedback") or {}
    diagnostic = feedback.get("scientific_diagnostic.json") or {}
    inventory = diagnostic.get("data_inventory") or {}
    groups = (inventory.get("biological_groups") or {}).get("value") or {}
    if not groups:
        return []
    rows = (inventory.get("sample_design") or {}).get("value") or []
    original = feedback.get("original_plan.json") or {}
    trusted = "\n".join(str(item.get("text") or "") for item in
                        (original.get("method_trace") or {}).get("input_provenance", [])
                        if item.get("kind") == "user_input")
    labels = r"最高等级|最低等级|高等级|低等级|中等级|低级别|高级别|高品质|低品质"
    pattern = re.compile(rf"({labels})\s*[（(]([^）)]+)[）)]")
    meanings = {"high": {"high", "higher", "highest", "高", "最高等级", "高等级", "高级别", "高品质"},
                "low": {"low", "lower", "lowest", "低", "最低等级", "低等级", "低级别", "低品质"},
                "middle": {"middle", "medium", "中", "中等级"}}
    bound: dict[str, set[str]] = {}

    def kind(value):
        text = str(value).strip().casefold()
        return next((name for name, values in meanings.items() if text in values), None)

    def mentioned(text):
        return [str(group) for group in groups if re.search(
            rf"(?<![A-Za-z0-9_-]){re.escape(str(group))}(?![A-Za-z0-9_-])", text)]

    for row in rows:
        group = str(row.get("Group") or row.get("group") or "")
        if group not in groups:
            continue
        for key, value in row.items():
            if str(key).casefold() in {"grade", "grade_name", "rank", "level", "quality_grade"}:
                meaning = kind(value)
                if meaning:
                    bound.setdefault(group, set()).add(meaning)
    for match in pattern.finditer(trusted):
        prefix = re.split(r"[。；;\n]", trusted[max(0, match.start() - 16):match.start()])[-1]
        if re.search(r"不能|不应|不要|不得|禁止|并非", prefix):
            continue
        for group in mentioned(match[2]):
            bound.setdefault(group, set()).add(kind(match[1]))

    def supported(label, identities):
        return bool(identities) and all(bound.get(group) == {kind(label)} for group in identities)

    bare = re.compile(rf"(?<![高低中最])(?:{labels})(?!\s*[（(])")
    corrections = []
    def visit(value, path):
        if isinstance(value, str):
            def replace(match):
                identities = mentioned(match[2])
                return match[2] if identities and not supported(match[1], identities) else match[0]

            clean = pattern.sub(replace, value)
            identities = mentioned(value)
            if identities:
                clean = bare.sub(lambda match: match[0] if supported(match[0], identities) else "这些组", clean)
            if clean != value:
                corrections.append({"path": path, "original": value, "replacement": clean,
                                    "reason": "grade_claim_not_supported_for_group"})
            return clean
        if isinstance(value, list):
            return [visit(item, f"{path}[{i}]") for i, item in enumerate(value)]
        if isinstance(value, dict):
            return {key: visit(item, f"{path}.{key}") for key, item in value.items()}
        return value
    for key in ("summary", "key_findings", "figure_interpretations", "analysis_role",
                "scientific_value", "application_value", "limitations", "next_steps",
                "manuscript_sections"):
        if key in parsed:
            parsed[key] = visit(parsed[key], key)
    if corrections:
        parsed["grade_order_corrections"] = corrections
    return corrections


# ---------------------------------------------------------------------------
# D7：实际方法事实、候选范围与证据
#
# 事实来源优先级：执行审计（`_provenance/processing_audit.json` / `*method_audit*.json`）
# 高于运行计划。计划只表示意图，缺执行证据时明确标记“未证明已执行”，不当作当前事实。
# ---------------------------------------------------------------------------

_METHOD_FACT_SPECS: dict[str, dict[str, Any]] = {
    "min_peaks": {
        "aliases": ("min_peaks", "minpeaks", "min_peaks_per_feature", "minimum_peaks",
                    "min_matched_peaks", "min_match_peaks", "min_peaks_threshold",
                    "matched_peaks_min"),
        "label_zh": "最小匹配峰数", "label_en": "min matched peaks", "unit": "peaks", "numeric": True,
    },
    "score_threshold": {
        "aliases": ("score_threshold", "min_score", "score_cutoff", "min_match_score",
                    "matching_score_threshold", "cosine_threshold", "score_threshold_value"),
        "label_zh": "相似度/评分阈值", "label_en": "score threshold", "unit": "score", "numeric": True,
    },
    "ppm_tolerance": {
        "aliases": ("precursor_ppm_tolerance", "ppm_tolerance", "configured_ppm_tolerance",
                    "mz_tol_ppm", "mz_tolerance_ppm", "mass_tolerance_ppm",
                    "precursor_mass_tolerance_ppm"),
        "label_zh": "前体质量容差", "label_en": "precursor ppm tolerance", "unit": "ppm", "numeric": True,
    },
    "top_k": {
        "aliases": ("top_k", "topk", "max_candidates", "candidate_top_k"),
        "label_zh": "候选 top-k", "label_en": "candidate top-k", "unit": "candidates", "numeric": True,
    },
    "adduct": {
        "aliases": ("adduct", "adducts", "best_adduct", "adduct_policy", "precursor_adduct"),
        "label_zh": "加合物", "label_en": "adduct", "unit": None, "numeric": False,
    },
    "formula": {
        "aliases": ("formula_policy", "molecular_formula", "formula_source", "formula"),
        "label_zh": "分子式/来源", "label_en": "formula source", "unit": None, "numeric": False,
    },
    "theoretical_delta_ppm": {
        "aliases": ("theoretical_delta_ppm", "theory_delta_ppm", "theoretical_ppm",
                    "theory_error_ppm", "theoretical_error_ppm"),
        "label_zh": "理论质量误差", "label_en": "theoretical delta ppm", "unit": "ppm", "numeric": True,
    },
    "library_delta_ppm": {
        "aliases": ("library_delta_ppm", "library_ppm", "library_error_ppm"),
        "label_zh": "库记录质量误差", "label_en": "library delta ppm", "unit": "ppm", "numeric": True,
    },
    "background": {
        "aliases": ("background", "background_mode", "blank_mode", "blank_filter",
                    "blank_strategy", "blank_correction", "background_strategy"),
        "label_zh": "背景/空白处理", "label_en": "background/blank handling", "unit": None, "numeric": False,
    },
    "selection": {
        "aliases": ("selection", "selection_scope", "selection_mode", "feature_selection",
                    "selected_by", "selection_file"),
        "label_zh": "特征筛选口径", "label_en": "feature selection", "unit": None, "numeric": False,
    },
    "validation_scope": {
        "aliases": ("validation_scope", "validation_mode", "model_validation",
                    "validation_protocol", "validation"),
        "label_zh": "验证范围", "label_en": "validation scope", "unit": None, "numeric": False,
    },
    "presence_basis": {
        "aliases": ("presence_basis", "qc_measurement_basis", "detection_basis"),
        "label_zh": "检出依据", "label_en": "presence basis", "unit": None, "numeric": False,
    },
    "target_decoy_fdr": {
        "aliases": ("target_decoy", "target_decoy_fdr", "annotation_fdr", "target_decoy_status",
                    "fdr"),
        "label_zh": "注释 FDR(target-decoy)", "label_en": "annotation FDR (target-decoy)",
        "unit": None, "numeric": False,
    },
    "qc_backend": {
        "aliases": ("backend_used",), "label_zh": "QC/批次实际后端",
        "label_en": "QC/batch backend", "unit": None, "numeric": False,
    },
    "xcms_grouping_scope": {
        "aliases": ("xcms_grouping_scope", "grouping_scope"), "label_zh": "XCMS 检测分组口径",
        "label_en": "XCMS detection grouping scope", "unit": None, "numeric": False,
    },
    "group_ppm": {
        "aliases": ("group_ppm_effective",), "label_zh": "XCMS 质量分组 ppm 项",
        "label_en": "XCMS mass grouping ppm term", "unit": "ppm", "numeric": True,
    },
    "group_bin_size": {
        "aliases": ("group_bin_size_effective",), "label_zh": "XCMS 质量分组 Da 底限",
        "label_en": "XCMS mass grouping Da floor", "unit": "Da", "numeric": True,
    },
    "qc_evaluation_backend": {
        "aliases": ("implementation_variant",), "label_zh": "QC 留出评价变体",
        "label_en": "QC held-out evaluation variant", "unit": None, "numeric": False,
    },
    "qc_valid_coverage": {
        "aliases": ("valid_coverage",), "label_zh": "QC 留出有效覆盖",
        "label_en": "QC held-out valid coverage", "unit": "fraction", "numeric": True,
    },
    "qc_invalid_output_features": {
        "aliases": ("invalid_output_features",), "label_zh": "QC/批次无效输出特征",
        "label_en": "QC/batch invalid output features", "unit": "features", "numeric": True,
    },
    "random_seed": {
        "aliases": ("random_seed", "seed", "r_seed", "permutation_seed", "analysis_seed"),
        "label_zh": "随机种子", "label_en": "random seed", "unit": None, "numeric": True,
    },
    "cv_folds": {
        "aliases": ("cv_folds", "n_folds", "nfold", "k_folds", "cross_validation_folds",
                    "cv_fold_count", "cv", "effective_crossvalI", "native_crossvalI",
                    "cv_folds_requested"),
        "label_zh": "交叉验证折数", "label_en": "CV folds", "unit": "folds", "numeric": True,
    },
    "auto_ortho": {
        "aliases": ("auto_ortho", "auto_orthogonal", "ortho_auto"),
        "label_zh": "auto ortho 标志", "label_en": "auto ortho flag",
        "unit": None, "numeric": False,
    },
    "ortho_selection": {
        "aliases": ("ortho_selection", "orthogonal_selection", "ortho_mode", "selection_method"),
        "label_zh": "正交分量选择方式", "label_en": "orthogonal component selection",
        "unit": None, "numeric": False,
    },
    "ortho_components_used": {
        "aliases": ("orthogonal_components_used", "ortho_components_used", "n_ortho_used",
                    "used_ortho_components", "pred_ortho"),
        "label_zh": "实际使用正交分量数", "label_en": "orthogonal components used",
        "unit": "components", "numeric": True,
    },
    "ortho_components_resolved": {
        "aliases": ("orthogonal_components_resolved", "ortho_components_resolved",
                    "n_ortho_resolved", "resolved_ortho_components", "orthogonal_components",
                    "n_ortho", "ortho_components", "ortho_count"),
        "label_zh": "解析得到正交分量数", "label_en": "orthogonal components resolved",
        "unit": "components", "numeric": True,
    },
    "univariate_test": {
        "aliases": ("univariate_test", "test_method", "univariate_method", "r_test",
                    "statistical_test"),
        "label_zh": "单变量检验方法", "label_en": "univariate test", "unit": None, "numeric": False,
    },
    "univariate_backend": {
        "aliases": ("univariate_backend",),
        "label_zh": "单变量检验后端", "label_en": "univariate backend", "unit": None, "numeric": False,
    },
    "mapping_scope": {
        "aliases": ("mapping_scope", "id_mapping_scope"),
        "label_zh": "ID 映射范围", "label_en": "ID mapping scope", "unit": None, "numeric": False,
    },
    "mapping_query_coverage": {
        "aliases": ("mapping_query_coverage",),
        "label_zh": "名称映射查询覆盖率", "label_en": "name mapping query coverage", "unit": "fraction", "numeric": True,
    },
    "mapping_full_coverage": {
        "aliases": ("mapping_full_coverage",),
        "label_zh": "名称映射全量覆盖率", "label_en": "name mapping full coverage", "unit": "fraction", "numeric": True,
    },
    "fella_database": {
        "aliases": ("database_dir", "fella_database", "database_version", "snapshot_id",
                    "kegg_version", "database"),
        "label_zh": "FELLA 数据库/版本", "label_en": "FELLA database/version",
        "unit": None, "numeric": False,
    },
    "fella_background": {
        "aliases": ("background_scope", "fella_background"),
        "label_zh": "FELLA 背景范围", "label_en": "FELLA background scope",
        "unit": None, "numeric": False,
    },
    "fella_analysis_niter": {
        "aliases": ("analysis_niter", "fella_analysis_niter"),
        "label_zh": "FELLA 分析迭代预算", "label_en": "FELLA analysis niter",
        "unit": "iterations", "numeric": True,
    },
    "fella_build_niter": {
        "aliases": ("build_niter", "fella_build_niter"),
        "label_zh": "FELLA 建库迭代预算", "label_en": "FELLA build niter",
        "unit": "iterations", "numeric": True,
    },
    "permutation_intercept": {
        "aliases": ("permutation_intercept", "r2_intercept", "q2_intercept", "intercept"),
        "label_zh": "置换回归截距", "label_en": "permutation regression intercept",
        "unit": None, "numeric": True,
    },
}

_PLANNED_MIN_PEAKS_RE = re.compile(
    r"(?:匹配峰|matched\s+peaks?|min(?:imum)?[_ ]?peaks?)[^\d]{0,10}(\d+)", re.IGNORECASE)
_PLANNED_HITS_RE = re.compile(
    r"(?:相似度|评分阈值|match(?:ing)?\s+score|score)[^\d]{0,10}(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)", re.IGNORECASE)

_PLAN_TEXT_KEYS = (
    "objective", "data_understanding", "expected_results", "interpretation_guideline",
    "tools_required", "workflow", "interpretations", "assumptions", "risks", "notes",
    "method_trace",
)


def _read_json_file(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _iter_nested_items(payload: Any, path: str = "$"):
    if isinstance(payload, dict):
        for key, value in payload.items():
            yield str(key), value, f"{path}.{key}"
            if isinstance(value, (dict, list)):
                yield from _iter_nested_items(value, f"{path}.{key}")
    elif isinstance(payload, list):
        for index, value in enumerate(payload):
            if isinstance(value, (dict, list)):
                yield from _iter_nested_items(value, f"{path}[{index}]")


def _unwrap_fact_value(value: Any) -> Any:
    if isinstance(value, dict):
        for key in ("value", "actual_value", "effective_value", "resolved_value",
                    "mode", "name", "selected", "policy", "threshold", "status",
                    "result", "effective", "resolved", "executed", "actual",
                    "folds", "enabled", "dir", "version", "scope", "path"):
            candidate = value.get(key)
            if candidate is not None and not isinstance(candidate, (dict, list)):
                return candidate
        for key in ("parameters", "params", "config", "facts", "actual", "effective"):
            if isinstance(value.get(key), dict):
                unwrapped = _unwrap_fact_value(value[key])
                if unwrapped is not None:
                    return unwrapped
        return None
    if isinstance(value, list):
        if not value:
            return None
        return _unwrap_fact_value(value[0]) if isinstance(value[0], (dict, list)) else value[0]
    return value


_FACT_NAME_KEYS = ("name", "parameter", "param", "parameter_name", "fact", "key",
                   "field", "metric", "label")
_FACT_VALUE_KEYS = ("value", "actual_value", "effective_value", "resolved_value",
                    "selected", "mode", "result", "effective", "resolved", "executed",
                    "actual", "threshold")


def _iter_named_fact_records(payload: Any, path: str = "$"):
    """Yield (fact_name, fact_value, path) from audit records like {"name": "seed", ...}."""
    if isinstance(payload, dict):
        for name_key in _FACT_NAME_KEYS:
            name = payload.get(name_key)
            if not isinstance(name, str) or not name.strip():
                continue
            for value_key in _FACT_VALUE_KEYS:
                if value_key in payload and not isinstance(payload[value_key], (dict, list)):
                    yield name.strip(), payload[value_key], f"{path}.{name_key}"
                    break
        for key, value in payload.items():
            if isinstance(value, (dict, list)):
                yield from _iter_named_fact_records(value, f"{path}.{key}")
    elif isinstance(payload, list):
        for index, value in enumerate(payload):
            if isinstance(value, (dict, list)):
                yield from _iter_named_fact_records(value, f"{path}[{index}]")


def _search_fact(payload: Any, aliases: tuple[str, ...]) -> tuple[Any, str | None]:
    wanted = {alias.casefold() for alias in aliases}
    for key, value, path in _iter_nested_items(payload):
        if key.casefold() not in wanted:
            continue
        unwrapped = _unwrap_fact_value(value)
        if unwrapped is None or str(unwrapped).strip() == "":
            continue
        return unwrapped, path
    for name, value, path in _iter_named_fact_records(payload):
        if name.casefold() not in wanted:
            continue
        if value is None or str(value).strip() == "":
            continue
        return value, f"{path}[name={name}]"
    return None, None


def _to_number(value: Any) -> float | None:
    """Parse a numeric value strictly: full-string float, reject NaN/Inf and embedded digits.

    ``"1e-3"`` → 0.001; ``"NaN"`` / ``"inf"`` → None; ``"data2"`` → None (no regex digit extraction).
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _canonical_method_value(name: str, value: Any) -> Any:
    """Normalize a raw audit value so background/selection/validation tokens are comparable."""
    text = "" if value is None else str(value)
    low = text.casefold()
    if name == "background":
        if "subtract" in low or "deduct" in low or "扣" in text:
            return "blank_subtraction"
        if "ratio" in low or "比值" in text:
            return "blank_ratio_filter"
        if low.strip() in {"none", "off", "no", "skipped", "未校正"}:
            return "none"
        return text.strip() or None
    if name == "selection":
        if "vip" in low and "joint" not in low and "intersection" not in low:
            return "vip_only"
        if "joint" in low or "intersection" in low or "联合" in text or "交集" in text:
            return "joint"
        if "sig" in low or "significant" in low:
            return "significance_only"
        return text.strip() or None
    if name == "validation_scope":
        if "fold" in low or "nested" in low:
            return "fold_preprocessing"
        if "fixed" in low:
            return "fixed_matrix"
        return text.strip() or None
    if name == "target_decoy_fdr":
        if value is True:
            return "computed"
        if value is False or "not_computed" in low or low.strip() in {"none", "no", "false", "skipped"}:
            return "not_computed"
        return text.strip() or None
    if name in {"min_peaks", "top_k", "random_seed", "cv_folds",
                "ortho_components_used", "ortho_components_resolved",
                "fella_analysis_niter", "fella_build_niter", "permutation_intercept"}:
        number = _to_number(value)
        return int(number) if number is not None and float(number).is_integer() else (
            number if number is not None else text.strip() or None)
    if name in {"score_threshold", "ppm_tolerance", "theoretical_delta_ppm", "library_delta_ppm"}:
        number = _to_number(value)
        return number if number is not None else text.strip() or None
    return value if isinstance(value, (int, float, bool)) else (text.strip() or None)


def _plan_text(plan: dict[str, Any] | None) -> str:
    if not isinstance(plan, dict):
        return ""
    parts: list[str] = []

    def visit(value: Any) -> None:
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, (int, float)):
            parts.append(str(value))
        elif isinstance(value, dict):
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    for key in _PLAN_TEXT_KEYS:
        visit(plan.get(key))
    return "\n".join(parts)


def _planned_method_values(
    plan: dict[str, Any] | None, producer: str | None = None,
) -> dict[str, dict[str, Any]]:
    planned: dict[str, dict[str, Any]] = {}
    workflow = (plan or {}).get("workflow") or (plan or {}).get("steps") or []
    scoped = [item for item in workflow if isinstance(item, dict) and item.get("tools")]
    if producer and scoped:
        # A threshold in another tool's prose is not this producer's intent.
        matching = []
        for item in scoped:
            tools = item["tools"]
            tools = [part.strip() for part in tools.split(",")] if isinstance(tools, str) else tools
            if producer in tools:
                matching.append(item)
                params = (item.get("tool_parameters") or {}).get(producer) or {}
                for name, spec in _METHOD_FACT_SPECS.items():
                    value, _ = _search_fact(params, spec["aliases"])
                    if value is not None:
                        planned.setdefault(name, {"value": _canonical_method_value(name, value),
                            "source": f"plan.workflow.{item.get('step_id', item.get('step_number'))}.{producer}"})
        # Do not infer a tool's parameters from a combined multi-tool description.
        single_tool_text = []
        for item in matching:
            tools = item["tools"]
            tools = [part.strip() for part in tools.split(",")] if isinstance(tools, str) else tools
            if len(tools) == 1:
                single_tool_text.append(item)
        plan = {"workflow": single_tool_text}
    if isinstance(plan, dict):
        trace = plan.get("method_trace") if isinstance(plan.get("method_trace"), dict) else {}
        for requirement in trace.get("method_requirements") or []:
            if not isinstance(requirement, dict):
                continue
            parameter = str(requirement.get("parameter") or "").casefold().replace(" ", "_")
            value = requirement.get("requested_value")
            if value is None:
                continue
            for name, spec in _METHOD_FACT_SPECS.items():
                if parameter in {alias.casefold() for alias in spec["aliases"]}:
                    planned.setdefault(name, {
                        "value": _canonical_method_value(name, value),
                        "source": f"plan.method_trace.{requirement.get('parameter')}",
                    })
    text = _plan_text(plan)
    min_match = _PLANNED_MIN_PEAKS_RE.search(text)
    if min_match:
        planned.setdefault("min_peaks", {"value": int(min_match.group(1)),
                                         "source": "plan text (匹配峰)"})
    if "score_threshold" not in planned:
        hits_match = _PLANNED_HITS_RE.search(text)
        if hits_match:
            planned.setdefault("score_threshold", {"value": float(hits_match.group(1)),
                                                   "source": "plan text (score)"})
    return planned


def _method_fact_sources(results_dir: Path) -> list[tuple[Path, str]]:
    """Return method-audit JSON files ordered by trust priority (actual execution first)."""
    results = Path(results_dir)
    if results == Path(".") or not results.is_dir():
        return []
    from agent_c.compat.active_artifacts import current_artifact_filter
    is_current = current_artifact_filter(results)
    excluded = {"agent_c_output", "_canonical_inputs", "_abc_handoff", "_failed_attempts"}
    ordered: list[tuple[Path, str]] = []
    seen: set[Path] = set()

    def add(path: Path, kind: str) -> None:
        resolved = path.resolve()
        if resolved in seen or not path.is_file():
            return
        if excluded.intersection(path.relative_to(results).parts):
            return
        if not is_current(path):
            return
        seen.add(resolved)
        ordered.append((path, kind))

    add(results / "_provenance" / "processing_audit.json", "processing_audit")
    for path in sorted(results.rglob("processing_audit.json")):
        add(path, "processing_audit")
    for path in sorted(results.rglob("*method_audit*.json")):
        add(path, "method_audit")
    for path in sorted(results.rglob("kegg_compound_mapping_audit.json")):
        add(path, "identifier_mapping_audit")
    for path in sorted(results.rglob("*effective_parameters.json")):
        add(path, "effective_parameters")
    for pattern in ("*backend_audit.json", "*qc_evaluation.json", "grouping_audit.json"):
        for path in sorted(results.rglob(pattern)):
            add(path, "qc_execution_audit")
    return ordered


def _same_fact_value(left: Any, right: Any) -> bool:
    left_number, right_number = _to_number(left), _to_number(right)
    if left_number is not None and right_number is not None:
        return abs(left_number - right_number) < 1e-9
    return left == right


_GENERIC_AUDIT_CONTAINERS = frozenset({
    "_provenance", "_canonical_inputs", "_abc_handoff", "_failed_attempts",
    "provenance", "steps",
})


def _declared_text(payload: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _source_identity(
    path: Path, payload: dict[str, Any], results: Path
) -> tuple[str, str | None, str]:
    """Return ``(producer identity, declared tool, identity status)`` for one audit.

    The stage/attempt directory is the producer identity, so two steps that
    declare the same tool never merge; the declared tool is returned separately
    for plan matching and is never conflated with the producer. A generic
    container (``_provenance``, bare ``steps``) is not a producer: it is flagged
    ``unscoped`` so it cannot silently resolve a conflict against a specific fit.
    """
    tool = _declared_text(payload, ("tool", "tool_name", "producer"))
    step = _declared_text(payload, ("step_id", "step"))
    declared = _declared_text(payload, ("module", "name"))
    try:
        rel = path.relative_to(results)
    except ValueError:
        rel = path
    parts = rel.parent.parts
    original_parts = parts
    # Sidecar audits describe the same fitted producer as its main audit.
    # A nested provenance folder must not turn contradictory fit facts into
    # supposedly independent producers.
    while parts and parts[-1].casefold() in {"_provenance", "provenance", "_canonical_inputs"}:
        parts = parts[:-1]
    if original_parts and not parts:
        return rel.parent.as_posix(), tool or declared, "unscoped"
    if any(part.casefold() not in _GENERIC_AUDIT_CONTAINERS for part in parts):
        return Path(*parts).as_posix(), tool or declared, "stage"
    if step:
        return ("/".join((*parts, step)) if parts else step), tool or declared, "stage"
    if tool:
        return tool, tool, "tool"
    if declared:
        return declared, declared, "declared"
    if parts:
        return rel.parent.as_posix(), None, "unscoped"
    return rel.stem, None, "root"


def _source_producer(path: Path, payload: dict[str, Any], results: Path) -> str:
    """Producer identity only (compatibility accessor for ``_source_identity``)."""
    return _source_identity(path, payload, results)[0]


_CV_EFFECTIVE_FIELDS = (
    "effective_crossvalI",
    "effective_cv_folds",
    "effective_folds",
    "effective_n_folds",
)
_CV_REQUEST_FIELDS = (
    "native_crossvalI",
    "requested_crossvalI",
    "cv_folds_requested",
    "native_n_folds",
)


def _cv_folds_fact(payload: dict) -> tuple:
    """Prefer the executed fold count over the native/requested configuration.

    An OPLS audit can record ``native_crossvalI=7`` (the request default) next to
    ``effective_crossvalI=4`` (what ran). Dict iteration order must not decide
    which one becomes the report fact, so effective fields are searched first.
    """
    for field in _CV_EFFECTIVE_FIELDS:
        value, source = _search_fact(payload, (field,))
        if value is not None:
            return value, source, 2
    observed = tuple(
        alias for alias in _METHOD_FACT_SPECS["cv_folds"]["aliases"]
        if alias not in _CV_EFFECTIVE_FIELDS and alias not in _CV_REQUEST_FIELDS
    )
    value, source = _search_fact(payload, observed)
    if value is not None:
        return value, source, 1
    for field in _CV_REQUEST_FIELDS:
        value, source = _search_fact(payload, (field,))
        if value is not None:
            return value, source, 0
    return None, None, 0


def _executed_method_fact(payload: dict, name: str, aliases: tuple[str, ...]) -> tuple:
    """Bind effective tests and mapping roles to their actual audit fields."""
    if name == "cv_folds":
        return _cv_folds_fact(payload)
    if name in {"univariate_test", "univariate_backend"}:
        scoped = (("differential_statistics", "effective_test_method"),
                  ("univariate_selection", "effective_test_method")) if name == "univariate_test" else (
                     ("differential_statistics", "univariate_backend"), ("univariate_selection", "backend"))
        for section, field in scoped:
            record = payload.get(section) or {}
            if isinstance(record, dict) and record.get(field) not in (None, ""):
                return record[field], f"{section}.{field}", 1
    if name in {"mapping_scope", "mapping_query_coverage", "mapping_full_coverage"}:
        if payload.get("tool") != "map_compound_identifiers":
            return None, None, 0
        section, field = {
            "mapping_scope": ("selection", "scope"),
            "mapping_query_coverage": ("coverage", "query_coverage"),
            "mapping_full_coverage": ("coverage", "full_feature_coverage"),
        }[name]
        record = payload.get(section) or {}
        if isinstance(record, dict) and record.get(field) not in (None, ""):
            return record[field], f"{section}.{field}", 1
    value, source = _search_fact(payload, aliases)
    return value, source, 0


def _distinct_fact_values(entries: list[dict[str, Any]]) -> list[Any]:
    distinct: list[Any] = []
    for entry in entries:
        if not any(_same_fact_value(entry["value"], seen) for seen in distinct):
            distinct.append(entry["value"])
    return distinct


def _presence_basis_entries(
    path: Path, payload: dict[str, Any], results: Path,
) -> list[tuple[Any, str, str, str | None, str]]:
    """Keep presence facts in their executed substage/operation, including copies.

    The six-step summary's effective presence setting belongs to filtering;
    its normalization sidecar can be copied into the summary directory. Use
    explicit audit/output references to recover those stages. Never use a
    value or list index as an operation identity: disagreements within the
    same operation must remain visible.
    """
    producer, tool, status = _source_identity(path, payload, results)

    def referenced_identity(value: Any, *, directory: bool = False) -> tuple | None:
        if not isinstance(value, str) or not value.strip():
            return None
        target = Path(value)
        if not target.is_absolute():
            target = results / target
        try:
            target.resolve().relative_to(results.resolve())
        except ValueError:
            return None
        if directory:
            target = target / "method_audit.json"
        return _source_identity(target.resolve(), {}, results.resolve())

    # preprocess_feature_matrix audits retain their original output directory
    # when copied to pre_statistics as a recipe sidecar.
    if payload.get("tool") == "preprocess_feature_matrix":
        effective = payload.get("effective_parameters") or {}
        identity = referenced_identity(effective.get("output_dir"), directory=True)
        if identity:
            producer, _, status = identity

    contexts: list[tuple[dict, str, str, str]] = []
    root = dict(payload)
    filtering_identity = None
    if payload.get("tool") == "pre_statistics":
        root.pop("steps", None)
        for index, step in enumerate(payload.get("steps") or []):
            if not isinstance(step, dict):
                continue
            name = _declared_text(step, ("name", "operation", "step_id"))
            links = step.get("artifact_paths") or {}
            identity = (referenced_identity(links.get("audit_path"))
                        or referenced_identity(links.get("method_audit")))
            scoped = identity[0] if identity else f"{producer}/operation:{name}" if name else producer
            scoped_status = identity[2] if identity else status
            contexts.append((step, f"$.steps[{index}]", scoped, scoped_status))
            if name == "filter_and_impute":
                filtering_identity = (scoped, scoped_status)
    operations = root.pop("operations", [])
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            continue
        name = _declared_text(operation, ("operation", "name", "step_id", "method"))
        # A single preprocess operation is the same stage as its method audit.
        scoped = (producer if name == "preprocess_feature_matrix" and len(operations) == 1
                  else f"{producer}/operation:{name}" if name else producer)
        contexts.append((operation, f"$.operations[{index}]", scoped, status))
    root_producer, root_status = filtering_identity or (producer, status)
    contexts.insert(0, (root, "$", root_producer, root_status))
    entries = []
    aliases = _METHOD_FACT_SPECS["presence_basis"]["aliases"]
    for context, prefix, scoped, scoped_status in contexts:
        # Collect every occurrence, so a contradictory nested value cannot be
        # hidden behind the first effective_parameters match.
        for key, value, source_path in _iter_nested_items(context):
            if key.casefold() not in aliases:
                continue
            value = _unwrap_fact_value(value)
            if value is not None and str(value).strip():
                entries.append((value, prefix + source_path[1:], scoped, tool, scoped_status))
        for name, value, source_path in _iter_named_fact_records(context):
            if name.casefold() in aliases and value is not None and str(value).strip():
                entries.append((value, prefix + source_path[1:] + f"[name={name}]",
                                scoped, tool, scoped_status))
    return entries


def _group_by_producer(entries: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        grouped.setdefault(str(entry.get("producer") or "").strip(), []).append(entry)
    return grouped


def _values_by_producer(entries: list[dict[str, Any]]) -> dict[str, list[Any]]:
    return {producer: [entry["value"] for entry in group]
            for producer, group in _group_by_producer(entries).items()}


def _producer_scope_conflicts(entries: list[dict[str, Any]]) -> list[str]:
    """Reasons a differing parameter cannot be resolved into per-producer facts.

    Distinct identified producers each keep their own documented value: two
    different models/stages legitimately execute different folds or tests. A
    conflict inside one producer, a missing producer identity (including a
    generic ``unscoped`` container such as ``_provenance``) or an unsourced entry
    stays unresolved and must not be presented as a settled parameter.
    """
    reasons: list[str] = []
    for producer, group in _group_by_producer(entries).items():
        if not producer or any(
                str(entry.get("producer_status") or "") == "unscoped" for entry in group):
            reasons.append("missing_producer_identity")
            continue
        if len(_distinct_fact_values(group)) > 1:
            reasons.append("same_producer_conflict")
        if any(not entry.get("source") or not entry.get("source_path") for entry in group):
            reasons.append("incomplete_source")
    return list(dict.fromkeys(reasons))


def collect_execution_method_facts(
    results_dir: str | Path,
    plan: dict[str, Any] | None = None,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Read actual method facts from execution audits; keep plan values as unverified intent.

    Producer identity is the stage/attempt audit directory, with the declared tool
    kept separately for plan matching. Multiple producers are not collapsed with
    first-wins: a parameter that differs only across identified producers keeps one
    producer-scoped value per source (``scope='per_producer'``, ``resolved=True``)
    instead of one global value; a conflict inside one producer, a generic
    ``unscoped`` container, a missing identity or an unsourced value stays
    ``ambiguous``/unresolved with per-source entries.
    """
    results = Path(results_dir)
    sources = _method_fact_sources(results)
    collected: dict[str, list[dict[str, Any]]] = {name: [] for name in _METHOD_FACT_SPECS}
    actual_per_tool: dict[str, dict[str, Any]] = {}
    source_records: list[dict[str, Any]] = []
    producer_priorities = {}
    for path, kind in sources:
        payload = _read_json_file(path)
        if not payload:
            continue
        producer, producer_tool, producer_status = _source_identity(path, payload, results)
        rel = str(path.relative_to(results)) if results != Path(".") else str(path)
        source_records.append({"path": rel, "kind": kind, "producer": producer,
                               "tool": producer_tool, "producer_status": producer_status})
        tool_facts = actual_per_tool.setdefault(producer, {})
        for name, spec in _METHOD_FACT_SPECS.items():
            if name == "presence_basis":
                for value, matched_path, scoped, scoped_tool, scoped_status in _presence_basis_entries(
                        path, payload, results):
                    canonical = _canonical_method_value(name, value)
                    collected[name].append({
                        "value": canonical, "raw_value": value,
                        "source": rel, "source_kind": kind, "source_path": matched_path,
                        "producer": scoped, "producer_tool": scoped_tool,
                        "producer_status": scoped_status, "unit": spec.get("unit"),
                        "execution_priority": 0,
                    })
                    actual_per_tool.setdefault(scoped, {}).setdefault(name, canonical)
                    producer_priorities[(scoped, name)] = 0
                continue
            value, matched_path, priority = _executed_method_fact(payload, name, spec["aliases"])
            if value is None:
                continue
            canonical = _canonical_method_value(name, value)
            collected[name].append({
                "value": canonical,
                "raw_value": value if isinstance(value, (str, int, float, bool)) else str(value),
                "source": rel,
                "source_kind": kind,
                "source_path": matched_path,
                "producer": producer,
                "producer_tool": producer_tool,
                "producer_status": producer_status,
                "unit": spec.get("unit"),
                "execution_priority": priority,
            })
            if priority > producer_priorities.get((producer, name), -1):
                tool_facts[name] = canonical
                producer_priorities[(producer, name)] = priority
    actual: dict[str, dict[str, Any]] = {}
    ambiguous: list[dict[str, Any]] = []
    for name, spec in _METHOD_FACT_SPECS.items():
        entries = collected[name]
        # An effective executed field supersedes a request/configuration fact
        # only for that same producer. A value shared by every identified
        # producer is one observed fact; otherwise each producer keeps its own.
        entries = [entry for entry in entries
                   if entry["execution_priority"] == producer_priorities[(entry["producer"], name)]]
        if not entries:
            continue
        distinct = _distinct_fact_values(entries)
        by_source = [{"producer": entry["producer"], "value": entry["value"],
                      "source": entry["source"], "source_path": entry["source_path"],
                      "producer_status": entry["producer_status"]}
                     for entry in entries]
        if len(distinct) == 1:
            first = entries[0]
            actual[name] = {
                "value": first["value"], "raw_value": first["raw_value"],
                "source": first["source"], "source_kind": first["source_kind"],
                "source_path": first["source_path"], "producer": first["producer"],
                "producer_tool": first["producer_tool"],
                "producer_status": first["producer_status"],
                "unit": spec.get("unit"), "status": "observed", "by_source": by_source,
            }
        else:
            unresolved = _producer_scope_conflicts(entries)
            resolved = not unresolved
            actual[name] = {
                "value": None, "unit": spec.get("unit"), "status": "ambiguous",
                "by_source": by_source,
                "by_producer": {producer: (values[0] if len(values) == 1 else values)
                                for producer, values in _values_by_producer(entries).items()},
                "reason": "multiple_producers_disagree",
                "scope": "per_producer" if resolved else "unresolved",
                "resolved": resolved,
                "unresolved_reasons": unresolved,
            }
            ambiguous.append({"fact": name, "label": spec.get("label_zh") or name,
                              "values": [{"producer": entry["producer"], "value": entry["value"],
                                          "source": entry["source"]} for entry in entries],
                              "resolved": resolved,
                              "unresolved_reasons": unresolved})
    if plan is None:
        adapted = results / "adapted_plan.json"
        plan = _read_json_file(adapted) or None
    planned = _planned_method_values(plan)
    if any(isinstance(item, dict) and item.get("tools")
           for item in (plan or {}).get("workflow", (plan or {}).get("steps", []))):
        # Compare only intent bound to the declared tool of each observed fact.
        planned = {name: item for name, actual_item in actual.items()
                   if actual_item.get("producer")
                   for key, item in _planned_method_values(
                       plan, actual_item.get("producer_tool") or actual_item["producer"]).items()
                   if key == name}
    conflicts: list[dict[str, Any]] = []
    planned_not_executed: list[dict[str, Any]] = []
    for name, planned_item in planned.items():
        spec = _METHOD_FACT_SPECS.get(name, {})
        planned_value = planned_item.get("value")
        if name not in actual:
            planned_not_executed.append({
                "fact": name, "label": spec.get("label_zh") or name,
                "planned_value": planned_value, "source": planned_item.get("source"),
                "reason": "no_execution_evidence",
            })
            continue
        if actual[name].get("status") == "ambiguous":
            planned_not_executed.append({
                "fact": name, "label": spec.get("label_zh") or name,
                "planned_value": planned_value, "source": planned_item.get("source"),
                "reason": "actual_ambiguous",
            })
            continue
        actual_value = actual[name]["value"]
        same = planned_value == actual_value
        if spec.get("numeric") and planned_value is not None and actual_value is not None:
            left, right = _to_number(planned_value), _to_number(actual_value)
            same = left is not None and right is not None and abs(left - right) < 1e-9
        if not same:
            conflicts.append({
                "fact": name, "label": spec.get("label_zh") or name,
                "planned_value": planned_value, "actual_value": actual_value,
                "actual_source": actual[name].get("source"), "plan_source": planned_item.get("source"),
            })
            planned_not_executed.append({
                "fact": name, "label": spec.get("label_zh") or name,
                "planned_value": planned_value, "source": planned_item.get("source"),
                "reason": "actual_differs",
            })
    has_observed = any(item.get("status") == "observed" for item in actual.values())
    if has_observed and ambiguous:
        status = "partial"
    elif has_observed:
        status = "observed"
    elif ambiguous:
        status = "ambiguous"
    else:
        status = "unavailable"
    return {
        "status": status,
        "actual": actual,
        "actual_per_tool": actual_per_tool,
        "ambiguous": ambiguous,
        "producer_scoped": [item["fact"] for item in ambiguous if item.get("resolved")],
        "unresolved_conflicts": [item["fact"] for item in ambiguous if not item.get("resolved")],
        "planned": planned,
        "planned_not_executed": planned_not_executed,
        "conflicts": conflicts,
        "source_files": [record["path"] for record in source_records],
        "sources": source_records,
        "read_errors": [],
        "execution_basis": "execution audit" if actual else "no execution audit found",
        "notes": [
            "实际方法阈值来自执行审计；计划值仅表示意图，未获执行证据时不作为当前事实。",
            "多 producer 同一参数取值不同则为 ambiguous，不取首个审计作为全局事实。",
            "已识别的不同 producer 各自保留带来源的取值（scope=per_producer）；"
            "同一 producer 内冲突、producer 身份缺失或来源缺失则为 unresolved。",
        ],
    }


def format_execution_method_table(method_facts: dict[str, Any], *, zh: bool = True) -> list[str]:
    lines: list[str] = []
    actual = (method_facts or {}).get("actual") or {}
    title = "### 实际执行方法事实（来自执行审计）" if zh else "### Actual executed method facts (from execution audit)"
    if not actual:
        return [title, "",
                ("未找到执行审计；实际方法阈值 unavailable，计划值不作为当前事实。"
                 if zh else "No execution audit found; actual method thresholds are unavailable."),
                ""]
    lines += [title, "",
              ("| 事实 | 实际值 | 来源 | 状态 |" if zh else "| Fact | Actual | Source | Status |"),
              "|---|---|---|---|"]
    for name, spec in _METHOD_FACT_SPECS.items():
        if name not in actual:
            continue
        item = actual[name]
        label = spec.get("label_zh") if zh else spec.get("label_en")
        if item.get("status") == "ambiguous":
            value_cell = (
                "ambiguous（多 producer 取值不同，按来源分列，不合并为全局值）" if zh
                else "ambiguous (producers differ; listed per source, not a global value)"
            ) if item.get("resolved") else (
                "ambiguous（同一 producer 内冲突、身份或来源缺失，未解决）" if zh
                else "ambiguous (unresolved: same-producer conflict or missing identity/source)"
            )
            source_cell = "；".join(f"{entry.get('producer')}={entry.get('value')}"
                                    for entry in item.get("by_source") or [])
            lines.append(f"| {label} | {value_cell} | `{source_cell}` | ambiguous |")
            continue
        value = item.get("value")
        if isinstance(value, float):
            value = f"{value:g}"
        lines.append(f"| {label} | {value} | `{item.get('source')}` | observed |")
    ambiguous = (method_facts or {}).get("ambiguous") or []
    if ambiguous:
        lines.append("")
        lines.append(("**多 producer 参数不一致（不取首个审计作为全局事实）：**" if zh
                      else "**Parameter differs across producers (no first-wins global fact):**"))
        for item in ambiguous:
            values = "；".join(f"{entry.get('producer')}={entry.get('value')}"
                               for entry in item.get("values") or [])
            scope_note = ("（按 producer 作用域分别成立）" if zh
                          else " (valid per producer scope)") if item.get("resolved") else (
                          "（unresolved：{}）".format(
                              ", ".join(item.get("unresolved_reasons") or []) or "unresolved")
                          if zh else
                          " (unresolved: {})".format(
                              ", ".join(item.get("unresolved_reasons") or []) or "unresolved"))
            lines.append(f"- {item.get('label')}：{values}{scope_note}")
    unobserved = [name for name in _METHOD_FACT_SPECS
                  if name not in actual]
    if unobserved:
        labels = [(_METHOD_FACT_SPECS[n].get("label_zh") if zh else _METHOD_FACT_SPECS[n].get("label_en"))
                  for n in unobserved]
        lines.append("")
        lines.append(("- 执行审计未提供：" + "、".join(labels) + "（状态 unavailable，不按计划填充）。"
                      if zh else "- Not provided by the execution audit: " + ", ".join(labels)))
    not_executed = (method_facts or {}).get("planned_not_executed") or []
    if not_executed:
        lines.append("")
        lines.append(("**计划阈值（未证明已执行，不得当作当前事实）：**" if zh
                      else "**Planned thresholds (not proven executed):**"))
        for item in not_executed:
            reason = {"no_execution_evidence": "无执行证据",
                      "actual_differs": "与执行审计不一致",
                      "actual_ambiguous": "执行审计为 ambiguous（多 producer 不一致）",
                      }.get(item.get("reason"), item.get("reason"))
            lines.append(f"- {item.get('label')}：计划 {item.get('planned_value')}"
                         f"（来源 {item.get('source')}；{reason}）")
    conflicts = (method_facts or {}).get("conflicts") or []
    for item in conflicts:
        lines.append(f"- 事实冲突：{item.get('label')} 计划 {item.get('planned_value')}"
                     f" vs 实际 {item.get('actual_value')}（实际来源 `{item.get('actual_source')}`）。")
    return lines + [""]


def _read_feature_id_file(path: Path) -> set[str] | None:
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return None
    stripped = text.strip()
    if not stripped:
        return set()
    first_line = text.splitlines()[0] if text.splitlines() else ""
    looks_header = bool(re.fullmatch(
        r"\s*(?:feature[_ ]?id|feature|id|peak_id|row_id|compound|ref_id)\s*",
        first_line, re.IGNORECASE))
    if "," in first_line or "\t" in first_line or looks_header:
        try:
            import pandas as pd
            frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        except (OSError, ValueError):
            return None
        identity = _first_column(frame, tuple(FEATURE_ALIASES["feature_id"]))
        if identity is None:
            return None
        return {str(value).strip() for value in frame[identity] if str(value).strip()}
    return {line.strip() for line in text.splitlines() if line.strip()}


def _load_feature_views(results_dir: Path) -> tuple[list[dict[str, Any]], str | None]:
    results = Path(results_dir)
    candidates = [results / "_provenance" / "feature_views.json", results / "feature_views.json"]
    for candidate in candidates:
        if not candidate.is_file():
            continue
        payload = _read_json_file(candidate)
        views = (payload.get("feature_views") or payload.get("views")) if isinstance(payload, dict) else None
        if isinstance(views, list) and views:
            return _inherit_view_namespaces(views), str(candidate.relative_to(results))
    manifest = results / "artifact_manifest.json"
    if manifest.is_file():
        payload = _read_json_file(manifest)
        views = payload.get("feature_views")
        if not views:
            views = [view for record in payload.get("artifacts", [])
                     for view in record.get("feature_views", [])]
        if isinstance(views, list) and views:
            return _inherit_view_namespaces(views), "artifact_manifest.json"
    return [], None


def collect_feature_entity_facts(results_dir: Path) -> dict[str, Any]:
    """Consume typed feature views without guessing biological entities from labels."""
    views, source = _load_feature_views(results_dir)
    allowed = {"mass_feature", "small_molecule", "peptide", "protein", "other", "unknown"}
    entities: dict[tuple[str, str], dict[str, Any]] = {}
    conflicts = []
    for view in views:
        default = view.get("feature_entity") or {}
        if not isinstance(default, dict):
            default = {}
        overrides = default.get("by_feature") or {}
        namespace = str(view.get("feature_namespace") or "")
        for feature in view.get("feature_ids") or []:
            feature = str(feature)
            fact = overrides.get(feature, default)
            if not isinstance(fact, dict):
                fact = {}
            kind = fact.get("type", "unknown")
            origin = fact.get("source", "unknown")
            if kind not in allowed or origin not in {"declared", "observed"} or not fact.get("evidence_ref"):
                kind, origin = "unknown", "unknown"
            record = {"type": kind, "source": origin, "evidence_ref": fact.get("evidence_ref", "")}
            key = (namespace, feature)
            old = entities.get(key)
            if old and old["type"] != kind and "unknown" not in {old["type"], kind}:
                conflicts.append({"feature_namespace": namespace, "feature_id": feature,
                                  "types": sorted({old["type"], kind})})
                record = {"type": "unknown", "source": "unknown", "evidence_ref": ""}
            elif old and kind == "unknown":
                record = old
            entities[key] = record
    counts = {kind: sum(fact["type"] == kind for fact in entities.values()) for kind in sorted(allowed)}
    return {"status": "observed" if entities else "unavailable", "views_source": source,
            "counts": counts, "conflicts": conflicts,
            "interpretation_boundary": "类型声明不等于鉴定置信度；unknown称特征，protein/peptide不作小分子化学解释；化学结论另需实际证据。"}


def _view_namespace(view: dict[str, Any]) -> str | None:
    for key in ("feature_namespace", "namespace", "producer_namespace", "view_namespace"):
        value = view.get(key)
        if value not in (None, ""):
            return str(value)
    return None


def _inherit_view_namespaces(views: list[Any]) -> list[dict[str, Any]]:
    """Fill a view's missing namespace from its declared parents (T1 parent inheritance)."""
    by_id = {str(view.get("view_id")): view for view in views
             if isinstance(view, dict) and view.get("view_id")}
    resolving: set[str] = set()

    def resolve(view: dict[str, Any]) -> str | None:
        namespace = _view_namespace(view)
        if namespace:
            return namespace
        view_id = str(view.get("view_id") or "")
        if view_id in resolving:
            return None
        resolving.add(view_id)
        for parent_id in view.get("parent_view_ids") or []:
            parent = by_id.get(str(parent_id))
            if parent is not None:
                namespace = resolve(parent)
                if namespace:
                    return namespace
        resolving.discard(view_id)
        return None

    for view in views:
        if isinstance(view, dict) and not _view_namespace(view):
            namespace = resolve(view)
            if namespace:
                view["feature_namespace"] = namespace
    return views


def _view_feature_ids(view: dict[str, Any], results_dir: Path) -> dict[str, Any]:
    namespace = _view_namespace(view)
    ids: set[str] | None = None
    source: str | None = None
    inline = view.get("feature_ids")
    if isinstance(inline, list):
        ids = {str(value).strip() for value in inline if str(value).strip()}
        source = "inline feature_ids"
    ids_path = view.get("feature_ids_path") or view.get("ids_path")
    if ids is None and ids_path:
        candidate = Path(str(ids_path))
        if not candidate.is_absolute():
            candidate = Path(results_dir) / candidate
        loaded = _read_feature_id_file(candidate)
        if loaded is not None:
            ids = loaded
            source = str(ids_path)
    if ids is None and view.get("path"):
        candidate = Path(str(view["path"]))
        if not candidate.is_absolute():
            candidate = Path(results_dir) / candidate
        loaded = _read_feature_id_file(candidate)
        if loaded is not None:
            ids = loaded
            source = str(view.get("path"))
    if ids is None:
        return {"status": "unavailable", "reason": "no_computable_feature_ids",
                "namespace": namespace, "ids": set(), "source": None}
    return {"status": "available", "reason": None, "namespace": namespace,
            "ids": ids, "source": source}


def _candidate_audit_paths(results_dir: Path) -> list[Path]:
    results = Path(results_dir)
    if results == Path(".") or not results.is_dir():
        return []
    from agent_c.compat.active_artifacts import current_artifact_filter
    is_current = current_artifact_filter(results)
    excluded = {"agent_c_output", "_canonical_inputs", "_abc_handoff", "_failed_attempts"}
    candidates = set(results.rglob("*candidate_audit*.csv"))
    for audit in results.rglob("annotation_candidates_audit.json"):
        candidates.add(audit.with_name("annotation_candidates.csv"))
    paths: list[Path] = []
    for path in sorted(candidates):
        name = path.name.casefold()
        if "rejection" in name or "unverified" in name:
            continue
        if (not path.is_file() or not is_current(path)
                or excluded.intersection(path.relative_to(results).parts)):
            continue
        paths.append(path)
    return paths


def _first_column(frame, aliases) -> Any | None:
    wanted = {str(alias).casefold() for alias in aliases}
    for column in frame.columns:
        if str(column).strip().casefold() in wanted:
            return column
    return None


def _candidate_audit_frames(results_dir: Path) -> list[tuple[Path, Any]]:
    try:
        import pandas as pd
    except ImportError:
        return []
    frames: list[tuple[Path, Any]] = []
    for path in _candidate_audit_paths(results_dir):
        try:
            frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        except (OSError, ValueError):
            continue
        if frame.empty:
            continue
        identity = _first_column(frame, tuple(FEATURE_ALIASES["feature_id"]))
        if identity is None:
            continue
        if identity != "feature_id":
            frame = frame.rename(columns={identity: "feature_id"})
        diagnostic = pd.Series(False, index=frame.index)
        status = _first_column(frame, ("identity_status", "candidate_status", "status"))
        if status:
            diagnostic |= frame[status].astype(str).str.casefold().isin(
                {"no_candidates", "diagnostic", "error", "timeout", "no_ranked_output"})
        raw = _first_column(frame, ("cfm_id_raw",))
        if raw:
            diagnostic |= frame[raw].fillna("").astype(str).str.match(
                r"^(?:NO_CANDIDATES|NO_RANKED_OUTPUT|TIMEOUT|ERROR)(?:\b|:)", case=False)
        frame = frame.loc[~diagnostic].copy()
        if frame.empty:
            continue
        frames.append((path, frame))
    return frames


def _candidate_row_value(row, aliases) -> Any:
    for alias in aliases:
        for column in row.index:
            if str(column).strip().casefold() == alias.casefold():
                value = str(row[column]).strip()
                return value or None
    return None


def _derive_candidate_status(row: dict[str, Any]) -> str:
    """Canonical candidate evidence status.

    A configured threshold is required before a theoretical delta can be called
    consistent; a theory error without a threshold stays ``threshold_unknown``.
    """
    status = (row.get("status") or "").casefold()
    mass_status = (row.get("mass_status") or "").casefold()
    if row.get("rejected"):
        return "rejected"
    if "metadata_conflict" in mass_status:
        return "metadata_conflict"
    if "theoretical_conflict" in mass_status or "theory_conflict" in mass_status:
        return "theory_conflict"
    if "legacy" in mass_status:
        return "legacy"
    if "unverified" in mass_status:
        return "unverified"
    if any(token in status for token in ("reject", "excluded", "fail")):
        return "rejected"
    if "conflict" in status and "theoretical" not in status:
        return "rejected"
    theory = row.get("theoretical_delta_ppm")
    library = row.get("library_delta_ppm")
    threshold = row.get("ppm_threshold")
    if theory is not None:
        if threshold is None:
            return "threshold_unknown"
        if abs(theory) > threshold:
            return "theory_conflict"
        if status in {"verified", "confirmed"} and row.get("formula") and row.get("adduct"):
            return "verified"
        return "theoretical_consistent"
    if row.get("identity_status") == "putative_candidate" or row.get("library_source"):
        return "library_only_unverified"
    if library is not None:
        return "library_only_unverified"
    if status in {"verified", "confirmed"}:
        # No computable quality evidence: an explicit label alone cannot confirm identity.
        return "unverified"
    return "unknown"


def collect_candidate_quality_facts(results_dir: str | Path) -> dict[str, Any]:
    """Read candidate audits; theoretical error decides quality, library rounding stays separate."""
    results = Path(results_dir)
    frames = _candidate_audit_frames(results)
    rows: list[dict[str, Any]] = []
    for path, frame in frames:
        for _, series in frame.iterrows():
            identity = str(series.get("feature_id") or "").strip()
            if not identity:
                continue
            row = {
                "feature_id": identity,
                "namespace": _candidate_row_value(series, ("feature_namespace", "namespace",
                                                           "producer_namespace")),
                "status": _candidate_row_value(series, ("quality_status", "evidence_status",
                                                        "annotation_status", "candidate_status",
                                                        "status")),
                "identity_status": _candidate_row_value(series, ("identity_status",)),
                "library_source": _candidate_row_value(series, ("library_source", "annotation_source",
                                                                 "source_library", "tool")),
                "mass_status": _candidate_row_value(series, ("mass_status", "mass_quality_status")),
                "rejected": bool(str(_candidate_row_value(series, ("rejected", "is_rejected")) or "")
                                 .strip().casefold() in {"1", "true", "yes"}),
                "formula": _candidate_row_value(series, ("formula", "molecular_formula", "ref_formula")),
                "adduct": _candidate_row_value(series, ("adduct", "precursor_adduct", "best_adduct")),
                "chemical_class": _candidate_row_value(series, ("chemical_class", "category", "class")),
                "theoretical_delta_ppm": _to_number(_candidate_row_value(
                    series, ("theoretical_delta_ppm", "theory_delta_ppm", "theoretical_ppm",
                             "theory_error_ppm", "theoretical_error_ppm"))),
                "library_delta_ppm": _to_number(_candidate_row_value(
                    series, ("library_delta_ppm", "library_ppm", "library_error_ppm",
                             "precursor_delta_ppm"))),
                "ppm_threshold": _to_number(_candidate_row_value(
                    series, ("configured_ppm_tolerance", "ppm_threshold", "effective_threshold_ppm",
                             "precursor_ppm_tolerance", "ppm_tolerance", "threshold_ppm"))),
                "source": str(path.relative_to(results)) if results != Path(".") else str(path),
            }
            row["derived_status"] = _derive_candidate_status(row)
            rows.append(row)
    counts = {
        "candidate_rows": len(rows),
        "features_with_candidate": len({row["feature_id"] for row in rows}),
        "verified": sum(1 for row in rows if row["derived_status"] == "verified"),
        "theoretical_consistent": sum(1 for row in rows if row["derived_status"] == "theoretical_consistent"),
        "library_only_unverified": sum(1 for row in rows if row["derived_status"] == "library_only_unverified"),
        "unverified": sum(1 for row in rows if row["derived_status"] == "unverified"),
        "unknown": sum(1 for row in rows if row["derived_status"] == "unknown"),
        "threshold_unknown": sum(1 for row in rows if row["derived_status"] == "threshold_unknown"),
        "legacy": sum(1 for row in rows if row["derived_status"] == "legacy"),
        "theory_conflict": sum(1 for row in rows if row["derived_status"] == "theory_conflict"),
        "metadata_conflict": sum(1 for row in rows if row["derived_status"] == "metadata_conflict"),
        "rejected": sum(1 for row in rows if row["derived_status"] == "rejected"),
    }
    multi_candidate = sum(1 for _feature, group in _group_by_feature(rows) if len(group) > 1)
    class_overlap: dict[str, int] = {}
    for row in rows:
        name = row.get("chemical_class") or "Unknown"
        class_overlap[name] = class_overlap.get(name, 0) + 1
    multi_class_features = sum(
        1 for _feature, group in _group_by_feature(rows)
        if len({row.get("chemical_class") or "Unknown" for row in group}) > 1)
    theory_rows = [row for row in rows if row["theoretical_delta_ppm"] is not None]
    library_rows = [row for row in rows if row["library_delta_ppm"] is not None]
    notes = [
        "理论质量误差只说明质量可行，不排除异构体、共隔离或库元数据错误；库记录舍入误差不混同理论误差。",
        "无理论误差而只有库记录误差的候选保持未验证，不因库舍入落在阈值内而升级为确证。",
    ]
    if not theory_rows:
        notes.append("当前审计无可计算理论质量误差；候选质量状态保持未验证/未知。")
    return {
        "status": "observed" if rows else "unavailable",
        "counts": counts,
        "multi_candidate_features": multi_candidate,
        "class_overlap": class_overlap,
        "multi_class_features": multi_class_features,
        "two_errors": {
            "theoretical_delta_ppm": {"n": len(theory_rows),
                                      "source": "candidate_audit.theoretical_delta_ppm"},
            "library_delta_ppm": {"n": len(library_rows),
                                  "source": "candidate_audit.library_delta_ppm"},
        },
        "fdr_computed": any("fdr" in str(row.get("status") or "").casefold() or "target_decoy" in
                            str(row.get("status") or "").casefold() for row in rows),
        "unknown_features": sorted({row["feature_id"] for row in rows
                                    if row["derived_status"] in {"unknown", "unverified",
                                                                 "library_only_unverified",
                                                                 "threshold_unknown", "legacy"}})[:20],
        "rejected_reasons": sorted({row.get("status") or row.get("mass_status") for row in rows
                                    if row["derived_status"] in {"rejected", "theory_conflict",
                                                                 "metadata_conflict"}
                                    and (row.get("status") or row.get("mass_status"))}),
        "source_files": [str(path.relative_to(results)) if results != Path(".") else str(path)
                         for path, _ in frames],
        "notes": notes,
    }


def _group_by_feature(rows: list[dict[str, Any]]):
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["feature_id"], []).append(row)
    return grouped.items()


def _coverage_metric(metric_id: str, formula: str, numerator, denominator, *, label_zh: str,
                     label_en: str, selection: str | None = None, reason: str | None = None) -> dict[str, Any]:
    if reason is not None:
        return {"id": metric_id, "formula": formula, "label_zh": label_zh, "label_en": label_en,
                "selection": selection, "status": "unavailable", "reason": reason,
                "numerator": None, "denominator": None, "ratio": None}
    if denominator in (None, 0):
        return {"id": metric_id, "formula": formula, "label_zh": label_zh, "label_en": label_en,
                "selection": selection, "status": "unavailable", "reason": "zero_denominator",
                "numerator": numerator, "denominator": denominator, "ratio": None}
    return {"id": metric_id, "formula": formula, "label_zh": label_zh, "label_en": label_en,
            "selection": selection, "status": "available", "reason": None,
            "numerator": numerator, "denominator": denominator,
            "ratio": numerator / denominator}


def collect_scope_coverage(results_dir: str | Path, output_dir: str | Path | None = None) -> dict[str, Any]:
    """Compute coverage from real unique-feature sets, never from candidate row self-division."""
    results = Path(results_dir)
    views, views_source = _load_feature_views(results)
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for view in views:
        if isinstance(view, dict):
            kind = str(view.get("kind") or "").casefold()
            by_kind.setdefault(kind, []).append(view)

    def pick(kind: str) -> dict[str, Any] | None:
        options = by_kind.get(kind) or []
        unique = {(str(v.get("view_id")), str(v.get("path"))): v for v in options}
        options = list(unique.values())
        if len(options) == 1:
            return options[0]
        if kind == "statistics_input":
            parent_ids = {str(parent) for view in views
                          if view.get("kind") in {"vip_selected", "joint_selected"}
                          for parent in view.get("parent_view_ids", [])}
            selected = [view for view in options if str(view.get("view_id")) in parent_ids]
            if len(selected) == 1:
                return selected[0]
        # Multiple current producers cannot be resolved by filename iteration order.
        return None

    def resolve(kind: str) -> dict[str, Any]:
        view = pick(kind)
        if view is None:
            return {"status": "unavailable", "reason": "missing_view", "namespace": None,
                    "ids": set(), "source": None}
        return _view_feature_ids(view, results)

    input_view = resolve("statistics_input")
    ms2_view = resolve("ms2_paired")
    selection_views = {
        "vip_only": resolve("vip_selected"),
        "joint": resolve("joint_selected"),
    }

    audit_frames = _candidate_audit_frames(results)
    accepted_by_namespace: dict[str | None, set[str]] = {}
    audit_namespaces: set[str] = set()
    audit_namespace_missing = False
    for _path, frame in audit_frames:
        namespace_col = _first_column(frame, ("feature_namespace", "namespace", "producer_namespace"))
        status_col = _first_column(frame, ("quality_status", "evidence_status", "annotation_status",
                                           "candidate_status", "status"))
        mass_col = _first_column(frame, ("mass_status", "mass_quality_status"))
        rejected_col = _first_column(frame, ("rejected", "is_rejected"))
        for _, series in frame.iterrows():
            identity = str(series.get("feature_id") or "").strip()
            if not identity:
                continue
            namespace = str(series.get(namespace_col)).strip() if namespace_col else ""
            if not namespace:
                audit_namespace_missing = True
            else:
                audit_namespaces.add(namespace)
            status = str(series.get(status_col) or "").casefold() if status_col else ""
            mass_status = str(series.get(mass_col) or "").casefold() if mass_col else ""
            rejected = str(series.get(rejected_col) or "").casefold() in {"1", "true", "yes"}
            evidence = status + " " + mass_status
            if rejected or any(token in evidence for token in ("reject", "conflict", "excluded", "fail")):
                continue
            accepted_by_namespace.setdefault(namespace or None, set()).add(identity)
    if audit_frames and audit_namespace_missing:
        # A namespace-free candidate audit cannot be joined to a namespaced view.
        accepted_by_namespace = {}

    def same_namespace(*views_to_check) -> tuple[bool, str | None]:
        namespaces = [view.get("namespace") for view in views_to_check]
        if any(namespace in (None, "") for namespace in namespaces):
            return False, "missing_namespace"
        if len(set(namespaces)) != 1:
            return False, "namespace_mismatch"
        return True, None

    def intersect(*views_to_check):
        if any(view.get("status") != "available" for view in views_to_check):
            return None, "missing_view"
        ok, reason = same_namespace(*views_to_check)
        if not ok:
            return None, reason
        sets = [view["ids"] for view in views_to_check]
        return set.intersection(*sets), None

    metrics: list[dict[str, Any]] = []
    unavailable: list[dict[str, Any]] = []
    candidate_namespace_missing = bool(audit_frames) and audit_namespace_missing
    # MS2 coverage over statistics input: |U∩M|/|U|
    inter, reason = intersect(input_view, ms2_view)
    if reason is None:
        metric = _coverage_metric("ms2_over_input", "|U∩M|/|U|", len(inter), len(input_view["ids"]),
                                  label_zh="统计输入特征的 MS2 覆盖",
                                  label_en="MS2 coverage over statistics input")
    else:
        metric = _coverage_metric("ms2_over_input", "|U∩M|/|U|", None, None,
                                  label_zh="统计输入特征的 MS2 覆盖",
                                  label_en="MS2 coverage over statistics input", reason=reason)
    metrics.append(metric)
    if metric["status"] == "unavailable":
        unavailable.append({"metric": "ms2_over_input", "reason": metric["reason"]})
    # Annotation coverage over MS2: |A∩M|/|M|
    m_ns = ms2_view.get("namespace")
    a_ids = accepted_by_namespace.get(m_ns, set()) if m_ns else set()
    if ms2_view.get("status") != "available":
        annotation_reason = "missing_view"
    elif m_ns in (None, ""):
        annotation_reason = "missing_namespace"
    elif not audit_frames:
        annotation_reason = "missing_candidates"
    elif candidate_namespace_missing:
        annotation_reason = "missing_namespace"
    elif audit_namespaces and m_ns not in audit_namespaces:
        annotation_reason = "namespace_mismatch"
    else:
        annotation_reason = None
    if annotation_reason is None:
        metric = _coverage_metric("annotation_of_ms2", "|A∩M|/|M|",
                                  len(a_ids & ms2_view["ids"]), len(ms2_view["ids"]),
                                  label_zh="MS2 特征的注释覆盖",
                                  label_en="annotation coverage over MS2")
    else:
        metric = _coverage_metric("annotation_of_ms2", "|A∩M|/|M|", None, None,
                                  label_zh="MS2 特征的注释覆盖",
                                  label_en="annotation coverage over MS2", reason=annotation_reason)
    metrics.append(metric)
    if metric["status"] == "unavailable":
        unavailable.append({"metric": "annotation_of_ms2", "reason": metric["reason"]})
    # Selection coverage metrics per selection set.
    for label, selection in selection_views.items():
        s_ns = selection.get("namespace")
        a_for_s = accepted_by_namespace.get(s_ns, set()) if s_ns else set()
        if selection.get("status") != "available":
            reason = "missing_view"
        elif s_ns in (None, ""):
            reason = "missing_namespace"
        elif not audit_frames:
            reason = "missing_candidates"
        elif candidate_namespace_missing:
            reason = "missing_namespace"
        elif audit_namespaces and s_ns not in audit_namespaces:
            reason = "namespace_mismatch"
        else:
            reason = None
        if reason is None:
            metric = _coverage_metric(
                f"selected_with_candidate.{label}", "|S∩A|/|S|",
                len(selection["ids"] & a_for_s), len(selection["ids"]),
                label_zh=f"已入选特征有候选（{label}）",
                label_en=f"selected features with a candidate ({label})", selection=label)
        else:
            metric = _coverage_metric(
                f"selected_with_candidate.{label}", "|S∩A|/|S|", None, None,
                label_zh=f"已入选特征有候选（{label}）",
                label_en=f"selected features with a candidate ({label})",
                selection=label, reason=reason)
        metrics.append(metric)
        if metric["status"] == "unavailable":
            unavailable.append({"metric": metric["id"], "reason": metric["reason"]})
        # |S∩M∩A|/|S∩M| requires S, M, A in one namespace.
        if selection.get("status") != "available" or ms2_view.get("status") != "available":
            reason2 = "missing_view"
        else:
            ok, reason2 = same_namespace(selection, ms2_view)
            if ok and not audit_frames:
                reason2 = "missing_candidates"
            elif ok and candidate_namespace_missing:
                reason2 = "missing_namespace"
            elif ok and audit_namespaces and s_ns not in audit_namespaces:
                reason2 = "namespace_mismatch"
        if reason2 is None:
            numerator = len(selection["ids"] & ms2_view["ids"] & a_for_s)
            denominator = len(selection["ids"] & ms2_view["ids"])
            metric2 = _coverage_metric(
                f"selected_ms2_candidate.{label}", "|S∩M∩A|/|S∩M|", numerator, denominator,
                label_zh=f"已入选且有 MS2 的候选覆盖（{label}）",
                label_en=f"MS2+candidate coverage among selected ({label})", selection=label)
        else:
            metric2 = _coverage_metric(
                f"selected_ms2_candidate.{label}", "|S∩M∩A|/|S∩M|", None, None,
                label_zh=f"已入选且有 MS2 的候选覆盖（{label}）",
                label_en=f"MS2+candidate coverage among selected ({label})",
                selection=label, reason=reason2)
        metrics.append(metric2)
        if metric2["status"] == "unavailable":
            unavailable.append({"metric": metric2["id"], "reason": metric2["reason"]})

    audit_rows = [row for _path, frame in audit_frames for _, row in frame.iterrows()]
    multi_candidate = 0
    if audit_rows:
        counts: dict[str, int] = {}
        for row in audit_rows:
            identity = str(row.get("feature_id") or "").strip()
            counts[identity] = counts.get(identity, 0) + 1
        multi_candidate = sum(1 for value in counts.values() if value > 1)
    available = [metric for metric in metrics if metric["status"] == "available"]
    status = "available" if available and not unavailable else ("partial" if available else "unavailable")
    return {
        "status": status,
        "views_source": views_source,
        "namespaces": {
            "U": input_view.get("namespace"), "M": ms2_view.get("namespace"),
            "S_vip": selection_views["vip_only"].get("namespace"),
            "S_joint": selection_views["joint"].get("namespace"),
        },
        "counts": {
            "U": len(input_view["ids"]) if input_view.get("status") == "available" else None,
            "M": len(ms2_view["ids"]) if ms2_view.get("status") == "available" else None,
            "A": len({identity for ids in accepted_by_namespace.values() for identity in ids}),
        },
        "metrics": metrics,
        "unavailable": unavailable,
        "candidate_rows": len(audit_rows),
        "multi_candidate_features": multi_candidate,
        "evidence_note": ("coverage 分母为真实 unique feature 集合；跨 namespace 不 join，"
                          "零分母/缺母集返回 unavailable，不用候选行自除。"),
    }


def format_scope_coverage_section(scope: dict[str, Any], *, zh: bool = True) -> list[str]:
    lines = [("### 候选与范围覆盖（真实 unique 集合）" if zh
              else "### Candidate and scope coverage (real unique sets)"), ""]
    if (scope or {}).get("status") == "unavailable" and not scope.get("metrics"):
        return lines + [("无可用 feature_views/候选审计；覆盖 unavailable。" if zh
                         else "No feature views or candidate audit; coverage unavailable."), ""]
    lines += [("| 指标 | 公式 | 分子/分母 | 结果 |" if zh else "| Metric | Formula | n/d | Result |"),
              "|---|---|---|---|"]
    for metric in scope.get("metrics") or []:
        label = metric.get("label_zh") if zh else metric.get("label_en")
        if metric.get("status") == "available":
            result = f"{metric['numerator']}/{metric['denominator']} = {metric['ratio']:.3f}"
        else:
            result = f"unavailable（{metric.get('reason')}）"
        nd = (f"{metric.get('numerator')}/{metric.get('denominator')}"
              if metric.get("numerator") is not None else "-")
        lines.append(f"| {label} | `{metric.get('formula')}` | {nd} | {result} |")
    ns = scope.get("namespaces") or {}
    lines.append("")
    namespace_template = ("namespace：U=`{}`，M=`{}`，S(vip)=`{}`，S(joint)=`{}`。"
                          if zh else "namespaces: U=`{}`, M=`{}`, S(vip)=`{}`, S(joint)=`{}`。")
    lines.append(namespace_template.format(
        ns.get("U"), ns.get("M"), ns.get("S_vip"), ns.get("S_joint")))
    if scope.get("multi_candidate_features"):
        lines.append(("多候选 feature（可重叠计数）：{} 个；候选行 {} 条。".format(
            scope["multi_candidate_features"], scope.get("candidate_rows"))
            if zh else "Multi-candidate features: {}; candidate rows {}.".format(
                scope["multi_candidate_features"], scope.get("candidate_rows"))))
    if scope.get("evidence_note"):
        lines.append(scope["evidence_note"])
    return lines + [""]


def format_candidate_quality_section(quality: dict[str, Any], *, zh: bool = True) -> list[str]:
    lines = [("### 候选质量与证据状态" if zh else "### Candidate quality and evidence status"), ""]
    if (quality or {}).get("status") != "observed":
        return lines + [("未找到候选审计表；候选质量 unavailable。" if zh
                         else "No candidate audit found; candidate quality unavailable."), ""]
    counts = quality.get("counts") or {}
    if zh:
        lines.append(f"- 候选行 {counts.get('candidate_rows')} 条，覆盖 feature "
                     f"{counts.get('features_with_candidate')} 个；多候选 feature "
                     f"{quality.get('multi_candidate_features')} 个。")
        lines.append(f"- 理论质量一致（仅质量可行）{counts.get('theoretical_consistent')}；"
                     f"来源标记已验证且质量一致 {counts.get('verified')}（不等于标准品结构确证）；仅库记录误差（未验证）"
                     f"{counts.get('library_only_unverified')}；阈值未知（不可称通过）"
                     f"{counts.get('threshold_unknown')}；legacy {counts.get('legacy')}；"
                     f"未知/未验证 {counts.get('unknown')} + {counts.get('unverified')}；"
                     f"理论冲突 {counts.get('theory_conflict')}；元数据冲突 "
                     f"{counts.get('metadata_conflict')}；拒绝 {counts.get('rejected')}。")
    else:
        lines.append(f"- {counts.get('candidate_rows')} candidate rows over "
                     f"{counts.get('features_with_candidate')} features; "
                     f"{quality.get('multi_candidate_features')} multi-candidate features.")
        lines.append(f"- theoretical-consistent (mass feasible only): "
                     f"{counts.get('theoretical_consistent')}; source-marked verified and mass-consistent "
                     f"(not structural confirmation): {counts.get('verified')}; "
                     f"library-only unverified: {counts.get('library_only_unverified')}; "
                     f"threshold unknown (cannot claim pass): {counts.get('threshold_unknown')}; "
                     f"legacy: {counts.get('legacy')}; "
                     f"unknown/unverified: {counts.get('unknown')} + {counts.get('unverified')}; "
                     f"theory conflict: {counts.get('theory_conflict')}; metadata conflict: "
                     f"{counts.get('metadata_conflict')}; rejected: {counts.get('rejected')}.")
    two_errors = quality.get("two_errors") or {}
    lines.append(("双误差：理论误差 {} 行，库记录误差 {} 行；库记录舍入不混同理论误差。"
                  if zh else "Two errors: theoretical {} rows, library {} rows.").format(
        (two_errors.get("theoretical_delta_ppm") or {}).get("n"),
        (two_errors.get("library_delta_ppm") or {}).get("n")))
    if quality.get("class_overlap"):
        overlap = "、".join(f"{k}×{v}" for k, v in sorted(quality["class_overlap"].items()))
        lines.append(("类别重叠（候选行计数，可重叠）：" + overlap + "。类别不唯一/重叠不合并为同一身份。"
                      if zh else "Category overlap (row counts): " + overlap))
    if quality.get("multi_class_features"):
        lines.append(("同一 feature 有多个候选类别的数量：" + str(quality["multi_class_features"])
                      + "（明示重叠，不强行归一类）。" if zh
                      else "Features with multiple candidate categories: "
                           + str(quality["multi_class_features"])))
    if not quality.get("fdr_computed"):
        lines.append(("注释 FDR：not_computed（未执行 target-decoy，不得声称注释 FDR）。"
                      if zh else "Annotation FDR: not_computed."))
    for note in quality.get("notes") or []:
        lines.append(f"- {note}")
    return lines + [""]


def build_source_fact_index(
    method_facts: dict[str, Any] | None = None,
    scope_coverage: dict[str, Any] | None = None,
    candidate_quality: dict[str, Any] | None = None,
    figures: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministic index of program-rendered facts a structured claim may cite."""
    index: dict[str, Any] = {}
    for name, item in ((method_facts or {}).get("actual") or {}).items():
        if item.get("status") == "ambiguous":
            continue
        index[f"method.{name}"] = item.get("value")
    for metric in (scope_coverage or {}).get("metrics") or []:
        if metric.get("status") == "available":
            index[f"coverage.{metric.get('id')}"] = metric.get("ratio")
    for name, value in ((candidate_quality or {}).get("counts") or {}).items():
        index[f"candidate.{name}"] = value
    for fid, facts in (figure_deterministic_facts(figures or []) if figures else {}).items():
        for key, value in facts.items():
            if key != "figure_id":
                index[f"figure.{fid}.{key}"] = value
    for figure in figures or []:
        fid = str(figure.get("figure_id") or "")
        for key, value in ((figure.get("data_narrative") or {}).get("stats") or {}).items():
            index.setdefault(f"figure.{fid}.{key}", value)
    return index


def apply_feature_entity_interpretation_fallback(
    parsed: dict, assessment: dict, *, zh: bool = True, literature_sources: list[dict] | None = None
) -> list[dict]:
    """Names and unknown entity declarations do not establish chemical classes."""
    entities = assessment.get("feature_entities") or {}
    counts = entities.get("counts") or {}
    quality = assessment.get("candidate_quality") or {}
    # This aggregate evidence can support a qualified candidate-class discussion only
    # when the entire feature universe is typed and actual class evidence is present.
    typed = counts.get("small_molecule", 0) > 0 and not any(
        value for key, value in counts.items() if key != "small_molecule")
    evidence = (quality.get("status") == "observed" and quality.get("source_files")
                and (quality.get("counts") or {}).get("verified", 0) > 0)
    classes = quality.get("class_overlap") or {}
    category_rows = assessment.get("category_evidence") or []
    patterns = ((r"氨基酸|amino[ -]?acids?", r"氨基酸|amino[ -]?acid"),
                (r"酰基肉碱|acylcarnitines?", r"酰基肉碱|acylcarnitine"),
                (r"核苷酸|nucleotides?", r"核苷酸|nucleotide"))
    corrections = []
    for key in ("scientific_value", "application_value", "summary", "key_findings", "manuscript_sections"):
        def visit(value, path):
            if isinstance(value, str):
                if path == "manuscript_sections.introduction" and literature_sources:
                    ids = [str(s.get("source_id") or "") for s in literature_sources]
                    if any(sid and f"[{sid}]" in value for sid in ids):
                        return value
                sentences = re.split(r"(?<=[。！？!?])", value)
                for index, sentence in enumerate(sentences):
                    hits = [evidence_pattern for pattern, evidence_pattern in patterns
                            if re.search(pattern, sentence, re.I)]
                    if not hits:
                        continue
                    # Bind qualification to each class mention. A later "mechanism
                    # may change" does not qualify an earlier "contains amino acids".
                    def class_qualified(match):
                        before, after = sentence[:match.start()], sentence[match.end():]
                        return bool(re.search(
                            r"(?:可能|或许|尚未确认|不能确认|无法确认|不能确定|无法确定|尚不能确定|不能据此确认)"
                            r"(?:属于|归为|是|为)?\s*$|"
                            r"(?:候选|启发式(?:规则)?(?:推断|分类)?(?:为|的)?)\s*$|"
                            r"(?:may|might|could)\s+(?:be|belong to)\s+(?:the\s+)?$",
                            before, re.I) or re.match(
                            r"(?:衍生物)?(?:类别|身份|归属)?(?:仅|只)?(?:是|为)?"
                            r"(?:假设|待验证|尚未验证|未确认|候选|启发式)|"
                            r"\s*(?:class(?:ification)?\s+)?(?:is\s+)?(?:hypothetical|unverified)",
                            after, re.I))
                    qualified = all(class_qualified(match) for pattern, _ in patterns
                                    for match in re.finditer(pattern, sentence, re.I))
                    supported = typed and evidence and all(any(
                        re.search(pattern, str(label), re.I) and n > 0
                        for label, n in classes.items()) for pattern in hits)
                    # Qualified reporting of an observed heuristic category is
                    # distinct from asserting a feature's confirmed identity.
                    candidate_scope = bool(re.search(r"启发式|候选注释|候选分类|candidate|heuristic", value, re.I))
                    category_supported = candidate_scope and all(any(
                        re.search(pattern, str(row.get("chemical_class") or ""), re.I)
                        and float(row.get("count") or 0) > 0
                        and row.get("classification_source") not in {None, "unknown"}
                        for row in category_rows) for pattern in hits)
                    supported = supported or category_supported
                    if qualified or supported:
                        continue
                    replacement = ("这些已保存的候选特征反映组间统计关联；特征名称和 unknown 实体状态不足以确定化学类别，相关身份及生物学假设仍需独立鉴定和验证。" if zh else
                                   "The saved candidate features describe between-group statistical associations. Names and unknown entity status do not establish chemical classes; identity and biological hypotheses require independent identification and validation.")
                    corrections.append({"path": path, "original": sentence, "replacement": replacement,
                                        "reason": "chemical_class_not_supported_by_entity_evidence"})
                    # Keep unrelated explicit hypotheses and limitations in the
                    # same sentence; replace only the unsupported class clause.
                    clauses = re.split(r"([，,；;])", sentence)
                    for clause_index in range(0, len(clauses), 2):
                        if any(re.search(pattern, clauses[clause_index], re.I)
                               for pattern, _ in patterns):
                            clauses[clause_index] = replacement
                    sentences[index] = "".join(clauses)
                    corrections[-1]["replacement"] = sentences[index]
                return "".join(sentences)
            if isinstance(value, list):
                return [visit(item, f"{path}[{i}]") for i, item in enumerate(value)]
            if isinstance(value, dict):
                return {name: visit(item, f"{path}.{name}") for name, item in value.items()}
            return value
        if key in parsed:
            parsed[key] = visit(parsed[key], key)
    return corrections


def _statistical_selection_sentence(item: dict, *, zh: bool = True) -> str:
    rule = item.get("differential_statistics") or {}
    vip = f"VIP {rule.get('vip_operator', 'unknown')} {rule.get('vip_threshold', 'unknown')}"
    significance = (f"BH-FDR < {rule.get('padj_threshold', 'unknown')}" if rule.get("use_fdr") is True
                    else f"p < {rule.get('pvalue_threshold', 'unknown')}" if rule.get("use_fdr") is False
                    else "significance threshold unknown")
    effect = (f"；abs({rule.get('effect_label', 'effect')}) >= {rule.get('log2fc_threshold', 'unknown')}"
              if rule.get("use_fc_threshold") is True else
              "；FC gate disabled" if rule.get("use_fc_threshold") is False else "；FC gate unknown")
    statuses = item.get("selection_statuses") or {}
    def saved(key):
        count = item.get(key)
        if statuses and statuses.get(key) != "observed":
            return "unverified (unknown)"
        return str(count) if count is not None else "unverified"
    univariate = ((f"单变量集合 {saved('n_univariate')} 个特征（{significance}）；" if zh else
                   f"{saved('n_univariate')} univariate features ({significance}); ")
                  if "n_univariate" in item else "")
    if zh:
        return (f"来源 `{item['source']}`：{univariate}VIP-only 集合 {saved('n_vip_only')} 个特征（{vip}）；"
                f"最终联合集合 {saved('n_selected')} 个特征（{vip}；{significance}{effect}）。")
    return (f"Source `{item['source']}`: {univariate}{saved('n_vip_only')} VIP-only features ({vip}); "
            f"{saved('n_selected')} final joint features ({vip}; {significance}{effect}).")


def apply_statistical_selection_fallback(parsed: dict, selections: list[dict], *, zh: bool = True) -> list[dict]:
    """Bind numeric selection claims to audited producer-local sets, never reselect rows."""
    observed = [item for item in selections if item.get("status") == "observed"]
    if not selections:
        return []
    corrections = []
    receipts = " ".join(
        _statistical_selection_sentence(item, zh=zh) if item.get("status") == "observed" or item.get("selection_statuses") else
        (f"来源 `{item['source']}` 的已保存选集与审计计数尚未核对一致，选集数量保持 unknown。" if zh else
         f"Source `{item['source']}`: saved selections and audit counts disagree or are unavailable; selection counts remain unknown.")
        for item in selections)

    def visit(value, path):
        if isinstance(value, str):
            conflicts = []
            # A paragraph can correctly describe both saved sets. Bind each
            # count to its own clause; an unrelated VIP-only label must not
            # exempt a later, incorrectly labelled joint count.
            for claim in re.split(r"[。；;，,\n]", value):
                numbers = {int(number) for number in re.findall(r"(?<![\d.])(\d+)(?![\d.])", claim)}
                feature_claim = bool(re.search(r"特征|features?|代谢物|metabolites?|集合|选集", claim, re.I))
                if not feature_claim:
                    continue
                joint = bool(re.search(r"联合|joint|交集|差异|differential|显著|significant", claim, re.I))
                vip_only = bool(re.search(r"VIP[ -]?only|仅(?:按)?\s*VIP", claim, re.I))
                vip_only = vip_only or (not joint and bool(re.search(
                    r"VIP\s*(?:>=|≥|>|<=|≤|<)\s*\d+(?:\.\d+)?", claim, re.I)))
                if any(any(item.get(key) in numbers and status != "observed"
                           for key, status in item["selection_statuses"].items())
                       if item.get("selection_statuses") else
                       item.get("status") != "observed" and
                       bool(numbers.intersection({item.get("n_vip_only"), item.get("n_selected")}))
                       for item in selections):
                    conflicts.append("unverified_saved_selection")
                if joint and not vip_only and any(
                        (item.get("selection_statuses") or {}).get("n_selected") not in {None, "observed"}
                        and numbers.intersection({item.get("n_vip_only"), item.get("n_selected")})
                        for item in selections):
                    conflicts.append("unverified_joint_selection")
                for item in observed:
                    if item["n_vip_only"] != item["n_selected"] and item["n_vip_only"] in numbers and not vip_only:
                        conflicts.append("vip_only_count_not_joint")
                    if item["n_selected"] in numbers and joint and not vip_only:
                        rule = item.get("differential_statistics") or {}
                        if (item.get("n_univariate") is not None
                                and item["n_univariate"] != item["n_selected"]
                                and item["n_univariate"] not in numbers
                                and not re.search(r"联合|joint", claim, re.I)):
                            conflicts.append("joint_count_requires_distinct_univariate_context")
                        if rule.get("use_fc_threshold") is True and not re.search(r"FC|effect|效应", claim, re.I):
                            # Counts may follow the explicitly declared common
                            # rule in a different clause of the same paragraph.
                            thresholds = {x.get("differential_statistics", {}).get("log2fc_threshold")
                                          for x in observed
                                          if x.get("differential_statistics", {}).get("use_fc_threshold") is True}
                            threshold = rule.get("log2fc_threshold")
                            common_gate = (len(thresholds) == 1 and threshold is not None
                                           and re.search(r"FC|log2\s*mean\s*ratio|effect|效应", value, re.I)
                                           and re.search(r"(?:>=|≥)\s*" + re.escape(str(threshold)) + r"(?![\d.])", value))
                            if not common_gate:
                                conflicts.append("joint_selection_requires_effect_gate")
            if conflicts:
                corrections.append({"path": path, "original": value, "replacement": receipts,
                                    "conflicts": sorted(set(conflicts))})
                return receipts
            return value
        if isinstance(value, list):
            return [visit(item, f"{path}[{index}]") for index, item in enumerate(value)]
        if isinstance(value, dict):
            return {key: visit(item, f"{path}.{key}") for key, item in value.items()}
        return value

    for key in ("summary", "key_findings", "figure_interpretations", "analysis_role", "scientific_value",
                "application_value", "limitations", "next_steps", "claims", "manuscript_sections"):
        if key in parsed:
            parsed[key] = visit(parsed[key], key)
    return corrections


def apply_method_fact_fallback(
    parsed: dict[str, Any],
    method_facts: dict[str, Any] | None,
    *,
    candidate_facts: dict[str, Any] | None = None,
    zh: bool = True,
) -> list[dict[str, Any]]:
    """Correct deterministic method claims that contradict the execution audit."""
    actual = (method_facts or {}).get("actual") or {}
    background = (actual.get("background") or {}).get("value")
    selection = (actual.get("selection") or {}).get("value")
    min_peaks = (actual.get("min_peaks") or {}).get("value")
    validation = (actual.get("validation_scope") or {}).get("value")
    fdr = (actual.get("target_decoy_fdr") or {}).get("value")
    quality = candidate_facts or {}
    corrections: list[dict[str, Any]] = []

    def replace_text(text: str) -> tuple[str, list[str]]:
        hits: list[str] = []
        updated = text
        if background == "blank_ratio_filter" and re.search(r"背景扣除|扣除背景|blank\s+subtract|subtract", updated, re.I):
            updated = re.sub(r"背景扣除|扣除背景|blank\s+subtract(?:ion)?|subtract(?:ion)?",
                             "比值过滤（blank ratio filter，非数值扣除）", updated, flags=re.I)
            hits.append("background_ratio_not_subtraction")
        if selection == "vip_only" and re.search(r"联合筛选|joint|交集筛选|intersection", updated, re.I):
            updated = re.sub(r"联合筛选|joint(?:ly)?|交集筛选|intersection",
                             "VIP-only 筛选", updated, flags=re.I)
            hits.append("selection_vip_only_not_joint")
        if validation == "fixed_matrix" and re.search(r"嵌套|nested|外层\s*OOF|outer\s+fold", updated, re.I):
            updated = re.sub(r"嵌套(?:交叉)?验证|nested(?:\s+cv)?|外层\s*OOF|outer\s+fold",
                             "固定矩阵验证", updated, flags=re.I)
            hits.append("validation_fixed_matrix_not_nested")
        cv_folds = (actual.get("cv_folds") or {}).get("value")
        if isinstance(cv_folds, (int, float)) and cv_folds > 1:
            parts = re.split(r"(?<=[。！？；!?;])", updated)
            for index, part in enumerate(parts):
                if (re.search(r"Q[²2]", part, re.I)
                        and re.search(r"仅(?:反映|表示|说明)[^，,。；;]{0,30}训练[^，,。；;]{0,20}拟合", part)):
                    clauses = re.split(r"([，,])", part)
                    for clause_index in range(0, len(clauses), 2):
                        if re.search(r"仅(?:反映|表示|说明)[^，,。；;]{0,30}训练[^，,。；;]{0,20}拟合", clauses[clause_index]):
                            clauses[clause_index] = (
                                f"R²描述模型拟合；Q²来自实际{cv_folds:g}折内部交叉验证，置换检验评价当前标签随机化基线，不能据此保证外部预测性能"
                                if zh else
                                f"R² describes model fit; Q² comes from the recorded {cv_folds:g}-fold internal cross-validation, while permutation tests assess the current randomized-label baseline. External prediction remains unverified")
                    parts[index] = "".join(clauses)
                    hits.append("cross_validated_q2_not_training_fit")
            updated = "".join(parts)
        if isinstance(min_peaks, int):
            for match in re.finditer(r"(?:匹配峰|matched\s+peaks?)[^\d]{0,8}(\d+)", updated, re.I):
                if int(match.group(1)) != min_peaks:
                    updated = updated.replace(match.group(0),
                                              match.group(0).replace(match.group(1), str(min_peaks)), 1)
                    hits.append("min_peaks_actual")
        if fdr == "not_computed" and re.search(r"(?:注释\s*FDR|annotation\s+FDR|错误发现率)\s*(?:已|为|=|：|:)?",
                                               updated):
            if not re.search(r"not_computed|未(?:执行|计算)", updated):
                updated += "（注释 FDR：not_computed，未执行 target-decoy，不得声称 FDR）"
                hits.append("fdr_not_computed")
        intercept = (actual.get("permutation_intercept") or {}).get("value")
        if intercept is None:
            boundary = ("未计算置换回归截距；不能据此判断是否存在过拟合。"
                        if zh else
                        "No permutation regression intercept was computed; it cannot be used "
                        "to rule out overfitting.")
            parts = re.split(r"(?<=[。！？；!?;])", updated)
            changed = False
            for index, part in enumerate(parts):
                if (re.search(r"截距|intercept", part, re.I)
                        and re.search(r"置换|permutation", part, re.I)):
                    parts[index] = boundary
                    changed = True
            if changed:
                updated = "".join(parts)
                hits.append("permutation_intercept_not_estimated")
        return updated, hits

    def visit(value: Any, path: str) -> Any:
        if isinstance(value, str):
            updated, hits = replace_text(value)
            if hits:
                corrections.append({"path": path, "original": value, "replacement": updated,
                                    "conflicts": hits})
            return updated
        if isinstance(value, list):
            return [visit(item, f"{path}[{index}]") for index, item in enumerate(value)]
        if isinstance(value, dict):
            return {key: visit(item, f"{path}.{key}") for key, item in value.items()}
        return value

    for key in list(parsed):
        if key == "claims":
            continue
        parsed[key] = visit(parsed[key], key)
    if corrections:
        parsed["method_fact_corrections"] = corrections
    return corrections


def _interpretation_boundary_conflicts(text: str) -> list[str]:
    """Identify unsupported assertions, preserving explicit hypotheses/caveats."""
    patterns = {
        "novelty_not_established": r"首次(?:系统|全面|揭示|发现|解析|证实|描绘|报道)",
        "group_association_not_causation": (
            r"(?:加工|采摘|等级|分级)[^。！？；\n]{0,50}(?:导致|驱动|引起|决定)"
            r"[^。！？；\n]{0,60}(?:代谢|成分|生化|通路|重塑)"),
        "heatmap_not_biological_validation": (
            r"热图[^。！？；\n]{0,50}(?:验证|证实|证明)"
            r"[^。！？；\n]{0,60}(?:生物学|机制|通路)"),
    }
    conflicts = []
    for reason, pattern in patterns.items():
        for match in re.finditer(pattern, text):
            clause_start = max(text.rfind(mark, 0, match.start()) for mark in "，,；;。\n") + 1
            qualifier = text[clause_start:match.end()]
            if not re.search(r"不能|无法|不足以|尚未|未(?:核验|验证|证明)|不(?:宣称|代表|等同|构成|验证|证实|证明)|"
                             r"并非|没有|假设|可能|或许|推测|有待|尚待|需要[^。；]*验证", qualifier):
                conflicts.append(reason)
                break
    return conflicts


def apply_claim_source_validation(
    parsed: dict[str, Any],
    source_facts: dict[str, Any] | None,
    *,
    zh: bool = True,
) -> list[dict[str, Any]]:
    """A structured claim typed as fact must cite an available source fact.

    Unverified hypotheses are preserved; unsourced "facts", invented FDR and
    over-stated confirmation are corrected and recorded.
    """
    claims = parsed.get("claims")
    if not isinstance(claims, list):
        claims = []
    sources = source_facts or {}
    class_figure = any(key.endswith(".plot_type") and value == "chemical_class_bar"
                       for key, value in sources.items())
    matched_features = _to_number(sources.get("candidate.features_with_candidate"))

    def conflicts_for(text: str) -> list[str]:
        conflicts = _interpretation_boundary_conflicts(text)
        zero_match = re.search(r"(?:直接|谱库)匹配(?:数量|数|命中数)?\s*(?:为|是|=)\s*(?:零|0)", text)
        if (class_figure and matched_features is not None and matched_features > 0
                and re.search(r"分类|类别|启发式|heuristic|classif", text, re.I)
                and zero_match
                and not re.search(r"不能|不应|不等于|不代表|不意味着|并非|并不|不得|not\s+equivalent",
                                  text[max(0, zero_match.start() - 45):zero_match.start()], re.I)):
            conflicts.append("category_evidence_not_library_hits")
        return conflicts

    verified_candidates = sources.get("candidate.verified")
    fdr_available = any(str(key).endswith("target_decoy_fdr") or key == "method.target_decoy_fdr"
                        for key in sources)
    corrections: list[dict[str, Any]] = []
    for index, claim in enumerate(claims):
        if not isinstance(claim, dict):
            continue
        text = str(claim.get("statement") or claim.get("text") or "")
        claim_type = str(claim.get("type") or "").strip().casefold()
        source_fact = str(claim.get("source_fact") or "").strip()
        conflicts = conflicts_for(text)
        if conflicts and claim_type != "hypothesis":
            claim["type"] = "hypothesis"
            claim["_downgraded"] = "unsupported_interpretation"
            claim_type = "hypothesis"
            corrections.append({"index": index, "reason": "unsupported_interpretation",
                                "conflicts": conflicts, "original": text})
        if claim_type == "fact":
            if not source_fact or source_fact not in sources:
                claim["type"] = "inference"
                claim["_downgraded"] = "unsourced_fact"
                corrections.append({"index": index, "reason": "unsourced_fact",
                                    "original_type": "fact", "original": text})
        low = text.casefold()
        if re.search(r"fdr|错误发现率|q-?value", low) and not fdr_available:
            claim["_fdr_not_computed"] = True
            if claim_type in {"fact", "inference"} and claim.get("type") != "hypothesis":
                claim["type"] = "hypothesis"
            corrections.append({"index": index, "reason": "fdr_not_computed", "original": text})
        if re.search(r"确证|confirmed|conclusively identified|identity proven", low):
            if not verified_candidates:
                claim["_identity_unconfirmed"] = True
                if claim.get("type") != "hypothesis":
                    claim["type"] = "hypothesis"
                corrections.append({"index": index, "reason": "identity_not_confirmed",
                                    "original": text})
    boundaries = {
        "novelty_not_established": ("本次分析仅描述当前样本及已执行方法覆盖的结果，未核验首次性。" if zh
                                    else "This analysis describes the current samples; novelty has not been established."),
        "group_association_not_causation": ("分组差异是关联观察，当前结果不足以证明加工或采摘引起代谢重塑。" if zh
                                            else "Group differences are associations, not evidence of processing or picking causing metabolic remodelling."),
        "heatmap_not_biological_validation": ("热图展示所选特征的相对丰度模式，不构成生物学合理性或筛选正确性的独立验证。" if zh
                                               else "A heatmap displays selected abundance patterns; it is not independent biological validation."),
        "category_evidence_not_library_hits": (
            (f"谱库检索为 {int(matched_features)} 个特征提供候选注释；"
             "Direct 和 Heuristic 表示化学类别的证据来源。" if zh else
             f"Library searches provided candidate annotations for {int(matched_features)} features; "
             "Direct and Heuristic label the evidence sources for chemical categories.")
            if matched_features is not None else
            ("Direct 和 Heuristic 表示化学类别的证据来源。" if zh else
             "Direct and Heuristic label the evidence sources for chemical categories.")),
    }

    def visit(value: Any, path: str) -> Any:
        if isinstance(value, str):
            parts = re.split(r"(?<=[。！？；!?;])", value)
            for index, sentence in enumerate(parts):
                conflicts = conflicts_for(sentence)
                if conflicts:
                    replacement = " ".join(boundaries[reason] for reason in conflicts)
                    corrections.append({"path": path, "reason": "unsupported_interpretation",
                                        "conflicts": conflicts, "original": sentence,
                                        "replacement": replacement})
                    parts[index] = replacement
            return "".join(parts)
        if isinstance(value, list):
            return [visit(item, f"{path}[{index}]") for index, item in enumerate(value)]
        if isinstance(value, dict):
            return {key: visit(item, f"{path}.{key}") for key, item in value.items()}
        return value

    for key in list(parsed):
        if key not in {"claims", "next_steps", "limitations"} and not key.endswith("_corrections"):
            parsed[key] = visit(parsed[key], key)
    if corrections:
        parsed["claim_source_corrections"] = corrections
    return corrections


def _unique_current_table(
    results: Path, name: str, *, explicit_source: str | Path | None = None
) -> tuple[Path | None, Any, str, list[Path]]:
    import pandas as pd

    if explicit_source is not None:
        path = Path(explicit_source)
        if not path.is_absolute():
            path = results / path
        if not path.is_file():
            return None, None, "missing_explicit_source", [path]
        candidates = [path]
    else:
        if (results / "artifact_manifest.json").is_file():
            from agent_c.compat.active_artifacts import current_artifact_filter
            is_current = current_artifact_filter(results)
        else:
            def is_current(_path):
                return True
        candidates = []
        for path in sorted(results.rglob(name)):
            if not is_current(path):
                continue
            if any(part in {"agent_c_output", "_canonical_inputs", "_abc_handoff", "_failed_attempts"}
                   for part in path.relative_to(results).parts):
                continue
            candidates.append(path)
    if not candidates:
        return None, None, "missing", []
    if len(candidates) > 1:
        return None, None, "ambiguous", candidates
    try:
        frame = pd.read_csv(candidates[0])
    except (OSError, ValueError, pd.errors.EmptyDataError):
        return None, None, "read_error", candidates
    if frame.empty:
        return None, None, "empty", candidates
    return candidates[0], frame, "unique", candidates


def reconcile_summary_with_final_tables(
    parsed: dict[str, Any],
    results_dir: str | Path,
    *,
    zh: bool = True,
    fella_source: str | Path | None = None,
    pcatest_source: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Keep the prose summary consistent with the final result tables.

    In particular, FELLA's table contains pathways plus modules/enzymes/reactions.
    A total row count is not a pathway count, and ``p_score`` is not BH-FDR.
    Only one current producer table is eligible; multiple candidates are reported
    as unverified and leave the prose unchanged.  The correction is deterministic
    and records every replacement.
    """
    results = Path(results_dir)
    if results == Path(".") or not results.is_dir():
        return []
    corrections: list[dict[str, Any]] = []
    summary = str(parsed.get("summary") or "").strip()
    fella_path, fella, fella_status, fella_candidates = _unique_current_table(
        results, "pathway_analysis_fella_result.csv", explicit_source=fella_source)
    if fella_status == "ambiguous":
        corrections.append({
            "path": "summary", "reason": "fella_source_ambiguous",
            "status": "unverified", "original": summary, "replacement": summary,
            "candidates": [str(path) for path in fella_candidates],
        })
    elif fella is not None and "node_type" in fella.columns:
        node_type = fella["node_type"].astype(str).str.strip().str.casefold()
        pathway_n = int(node_type.isin({"pathway", "pathways"}).sum())
        total = int(len(fella))
        other = total - pathway_n

        def fix_pathway_claim(text: str, path: str = "summary") -> str:
            def replace(match: re.Match) -> str:
                claimed = int(match.group(1))
                if claimed != total or total == pathway_n:
                    return match.group(0)
                replacement = (f"{total} 个结果节点（其中 {pathway_n} 个 pathway）"
                               if zh else
                               f"{total} result nodes ({pathway_n} pathways)")
                corrections.append({
                    "path": path, "reason": "fella_pathway_vs_total_nodes",
                    "original": match.group(0), "replacement": replacement,
                    "source": str(fella_path),
                })
                return replacement

            parts = re.split(r"(?<=[。！？；!?;])", text)
            for index, sentence in enumerate(parts):
                if re.search(r"fella", sentence, re.I):
                    parts[index] = re.sub(
                        r"(\d+)\s*(?:个|条|种)?\s*(?:通路|pathways?)",
                        replace, sentence, flags=re.I)
            return "".join(parts)

        updated = fix_pathway_claim(summary)
        if re.search(r"fella", updated, re.I):
            if zh:
                note = (f"程序核对：FELLA 表共 {total} 个结果节点（pathway {pathway_n} 个；"
                        f"module/enzyme/reaction 等 {other} 个），p_score 不是 BH-FDR，"
                        "且不提供激活/抑制方向。")
            else:
                note = (f"Program check: FELLA has {total} result nodes ({pathway_n} pathways; "
                        f"{other} modules/enzymes/reactions). p_score is not BH-FDR "
                        "and no direction is reported.")
            if "FELLA 表共" not in updated and "FELLA has" not in updated:
                updated = (updated + "\n\n" + note).strip()
                corrections.append({"path": "summary", "reason": "fella_table_note",
                                    "original": summary, "replacement": updated,
                                    "source": str(fella_path)})
        if updated != summary:
            parsed["summary"] = updated
        findings = parsed.get("key_findings")
        if isinstance(findings, list):
            parsed["key_findings"] = [
                fix_pathway_claim(str(item), f"key_findings[{index}]")
                if isinstance(item, str) else item
                for index, item in enumerate(findings)
            ]
    pcatest_path, pcatest, pcatest_status, pcatest_candidates = _unique_current_table(
        results, "pcatest_axes.csv", explicit_source=pcatest_source)
    if pcatest_status == "ambiguous":
        current_summary = str(parsed.get("summary") or "")
        corrections.append({
            "path": "summary", "reason": "pcatest_source_ambiguous",
            "status": "unverified", "original": current_summary,
            "replacement": current_summary,
            "candidates": [str(path) for path in pcatest_candidates],
        })
    elif pcatest is not None:
        p_columns = [c for c in pcatest.columns
                     if str(c).strip().casefold() in
                     {"p_value", "pvalue", "p", "p.value", "permutation_p", "perm_p",
                      "p_perm", "permutation_p_value"}]
        if p_columns:
            p = __import__("pandas").to_numeric(pcatest[p_columns[0]], errors="coerce")
            n_reported = int(p.notna().sum())
            n_zero = int((p == 0).sum())
            # A global Psi/Phi p-value cannot identify significant PC axes.
            # Correct the observed conflation without rewriting valid separate
            # global/axis statements or inventing a significance threshold.
            findings = parsed.get("key_findings")
            if isinstance(findings, list):
                for index, item in enumerate(findings):
                    if (isinstance(item, str) and re.search(r"pcatest|pca\s*test", item, re.I)
                            and re.search(r"全局[^。；;.!?]{0,24}(?:前\s*\d+\s*个?\s*(?:主成分|PC)|\d+\s*个主成分)", item, re.I)):
                        replacement = (f"PCAtest 逐轴表共 {len(pcatest)} 行，{n_reported} 个轴有报告 p 值"
                                       f"（其中 {n_zero} 个 p=0）。全局 Psi/Phi 统计量不是逐轴检验，"
                                       "不能用全局 p 值判定指定主成分轴显著；这些结构检验均不是组间差异检验。"
                                       if zh else f"PCAtest's axis table has {len(pcatest)} rows and {n_reported} reported "
                                       f"p-values ({n_zero} zero). Global Psi/Phi tests cannot identify significant "
                                       "PC axes; these structural tests do not test group differences.")
                        findings[index] = replacement
                        corrections.append({"path": f"key_findings[{index}]",
                                            "reason": "pcatest_global_axis_conflation", "original": item,
                                            "replacement": replacement, "source": str(pcatest_path)})
            current = str(parsed.get("summary") or "")
            if re.search(r"pcatest|pca\s*test|pca\s*结构检验", current, re.I):
                if zh:
                    note = (f"程序核对：PCAtest 轴表共 {len(pcatest)} 行，{n_reported} 个轴有报告 p 值"
                            f"（其中 {n_zero} 个 p=0）；p=0 表示置换分布中无超越，"
                            "保留原始 0，并在 tooltip 记录 n_exceed/n_distribution 与分辨率，"
                            "不能改写成有限 p；该检验只描述多变量结构，不报告组间差异或方向。")
                else:
                    note = (f"Program check: PCAtest has {len(pcatest)} rows and {n_reported} "
                            f"axes with reported p-values ({n_zero} with p=0). A zero count means "
                            "no exceedance in the permutation distribution; it remains raw p=0, "
                            "with n_exceed/n_distribution and resolution in the tooltip, and is "
                            "not converted to a finite p-value. The test describes multivariate "
                            "structure, not group differences or direction.")
                if "PCAtest 轴表" not in current and "PCAtest has" not in current:
                    parsed["summary"] = (current + "\n\n" + note).strip()
                    corrections.append({"path": "summary", "reason": "pcatest_structure_note",
                                        "original": current, "replacement": parsed["summary"],
                                        "source": str(pcatest_path)})
    return corrections


def format_claim_sections(insights: dict[str, Any], *, zh: bool = True) -> list[str]:
    claims = insights.get("claims")
    if not isinstance(claims, list) or not claims:
        return []
    buckets = {"fact": [], "inference": [], "hypothesis": []}
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        text = str(claim.get("statement") or claim.get("text") or "").strip()
        if not text:
            continue
        buckets.setdefault(str(claim.get("type") or "inference").casefold(), []).append(claim)
    labels = {"fact": "事实（有源）" if zh else "Fact (sourced)",
              "inference": "推断" if zh else "Inference",
              "hypothesis": "假设（待验证）" if zh else "Hypothesis (unverified)"}
    lines: list[str] = []
    for key in ("fact", "inference", "hypothesis"):
        items = buckets.get(key) or []
        if not items:
            continue
        lines += [f"### {labels[key]}" if zh else f"### {labels[key]}", ""]
        for claim in items:
            text = str(claim.get("statement") or claim.get("text")).strip()
            source = str(claim.get("source_fact") or "").strip()
            suffix = f"（源：`{source}`）" if source else ""
            if claim.get("_downgraded") == "unsourced_fact":
                suffix += "（原标记为事实但无源，已降为推断）"
            lines.append(f"- {text}{suffix}")
        lines.append("")
    return lines


def format_planned_conflict_notes(method_facts: dict[str, Any] | None, *, zh: bool = True) -> list[str]:
    conflicts = (method_facts or {}).get("conflicts") or []
    if not conflicts:
        return []
    lines = [] if zh else []
    for item in conflicts:
        if zh:
            lines.append(
                f"- 方案指南/计划中的「{item.get('label')} {item.get('planned_value')}」"
                f"与执行审计不一致（实际 {item.get('actual_value')}，来源 `{item.get('actual_source')}`）；"
                "该计划值不视为已应用。")
        else:
            lines.append(
                f"- Planned {item.get('label')} {item.get('planned_value')} conflicts with the "
                f"execution audit (actual {item.get('actual_value')}, `{item.get('actual_source')}`).")
    return lines


def format_insights_markdown(insights: dict[str, Any], *, zh: bool = True) -> str:
    """把 insights JSON 渲染为报告 Markdown 章节。"""
    title = "## 结果解读与科研意义" if zh else "## Results interpretation"
    lines = [
        title,
        "",
        "> "
        + (
            "本节由 LLM 根据方案与结果文件事实生成；正式发表前请人工核对。"
            if zh
            else "LLM-generated section; verify before publication."
        ),
        "",
    ]
    summary = str(insights.get("summary") or "").strip()
    if summary:
        lines += [summary, ""]

    def _section(h: str, key: str, *, bullets: bool = False) -> None:
        val = insights.get(key)
        if not val:
            return
        lines.append(f"### {h}")
        lines.append("")
        if bullets and isinstance(val, list):
            for item in val:
                if str(item).strip():
                    lines.append(f"- {item}")
        elif isinstance(val, list):
            lines.append("\n".join(str(x) for x in val if str(x).strip()))
        else:
            lines.append(str(val).strip())
        lines.append("")

    if zh:
        _section("主要发现", "key_findings", bullets=True)
        _section("分析作用", "analysis_role")
        _section("科学意义", "scientific_value")
        _section("应用与决策价值", "application_value")
        _section("局限", "limitations", bullets=True)
        _section("后续建议", "next_steps", bullets=True)
    else:
        _section("Key findings", "key_findings", bullets=True)
        _section("Role of this analysis", "analysis_role")
        _section("Scientific significance", "scientific_value")
        _section("Application value", "application_value")
        _section("Limitations", "limitations", bullets=True)
        _section("Next steps", "next_steps", bullets=True)

    lines += format_claim_sections(insights, zh=zh)
    return "\n".join(lines).rstrip() + "\n"


def figure_interpretations_index(insights: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """figure_id → 逐图解读条目。"""
    out: dict[str, dict[str, Any]] = {}
    for item in insights.get("figure_interpretations") or []:
        if not isinstance(item, dict):
            continue
        fid = str(item.get("figure_id") or "").strip()
        if fid:
            out[fid] = item
    return out


def format_figure_interpretation_block(item: dict[str, Any] | None, *, zh: bool = True) -> str:
    if not item:
        return ""
    head = "#### 图意解读\n\n" if zh else "#### Figure interpretation\n\n"
    lines = [head]
    for key, label in (
        ("what_it_shows", "本图说明" if zh else "What this figure shows"),
        ("link_to_objective", "与目标关系" if zh else "Relation to objective"),
        ("relation_to_goal", "与目标关系" if zh else "Relation to objective"),
        ("caveats", "解读边界" if zh else "Caveats"),
    ):
        val = str(item.get(key) or "").strip()
        if val and not any(val in ln for ln in lines[1:]):
            lines.append(f"- **{label}**：{val}")
    return "\n".join(lines) + "\n" if len(lines) > 1 else ""


def merge_insights_into_report(base_markdown: str, insights_md: str, *, zh: bool = True) -> str:
    """在「科学解读」章节前插入 AI 解读块。"""
    if not insights_md.strip():
        return base_markdown
    anchor = "## 科学解读" if zh else "## Scientific Interpretation"
    if anchor in base_markdown:
        return base_markdown.replace(anchor, insights_md.rstrip() + "\n\n" + anchor, 1)
    anchor2 = "## 结论" if zh else "## Conclusion"
    if anchor2 in base_markdown:
        return base_markdown.replace(anchor2, insights_md.rstrip() + "\n\n" + anchor2, 1)
    return base_markdown.rstrip() + "\n\n" + insights_md


def _relative_key(path: Path, results_dir: Path) -> str:
    try:
        return Path(path).resolve().relative_to(Path(results_dir).resolve()).as_posix()
    except ValueError:
        return str(path)


def _feature_view_namespace_index(results_dir: Path) -> tuple[dict[str, str], dict[str, set[str]]]:
    """Map view file paths → namespace, and view kind → namespaces (for boundary checks)."""
    path_index: dict[str, str] = {}
    kind_index: dict[str, set[str]] = {}
    root = Path(results_dir)
    if not root.is_dir():
        return path_index, kind_index
    from agent_c.compat.active_artifacts import is_invalidated_artifact

    for sidecar in sorted(root.rglob("feature_views.json")):
        relative_parts = sidecar.relative_to(root).parts
        if (is_invalidated_artifact(sidecar)
                or {"agent_c_output", "_canonical_inputs", "_abc_handoff", "_failed_attempts"}
                .intersection(relative_parts)):
            continue
        payload = _read_json_file(sidecar)
        views = payload.get("feature_views") or payload.get("views") if isinstance(payload, dict) else None
        if not isinstance(views, list):
            continue
        for view in _inherit_view_namespaces(views):
            if not isinstance(view, dict):
                continue
            namespace = _view_namespace(view)
            kind = str(view.get("kind") or "").casefold()
            if namespace:
                kind_index.setdefault(kind, set()).add(namespace)
            for key in ("path", "feature_ids_path"):
                raw = view.get(key)
                if not raw:
                    continue
                candidate = Path(str(raw))
                if not candidate.is_absolute():
                    candidate = sidecar.parent / candidate
                if namespace:
                    path_index[_relative_key(candidate, root)] = namespace
    return path_index, kind_index


def _annotation_namespace(annotation: Path, results_dir: Path) -> tuple[str | None, str]:
    """Resolve an annotation producer namespace from its sibling candidate audit.

    Returns ``("MULTI", source)`` when the audit mixes namespaces, so the caller
    refuses to guess rather than joining by numeric feature_id.
    """
    import pandas as pd

    tables = [annotation] + _sibling_candidate_audits(annotation)
    for table in tables:
        try:
            frame = pd.read_csv(table, dtype=str, keep_default_na=False)
        except (OSError, ValueError):
            continue
        if frame.empty:
            continue
        column = _first_column(frame, ("feature_namespace", "namespace", "producer_namespace"))
        if column is None:
            continue
        values = {str(value).strip() for value in frame[column] if str(value).strip()}
        source = _relative_key(table, results_dir)
        if len(values) == 1:
            return next(iter(values)), source
        if len(values) > 1:
            return "MULTI", source
    audit_json = annotation.with_name("annotation_candidates_audit.json")
    if audit_json.is_file():
        audit = _read_json_file(audit_json)
        namespace = str(audit.get("feature_namespace") or "").strip()
        if namespace:
            return namespace, _relative_key(audit_json, results_dir)
    if not audit_json.is_file() and not _sibling_candidate_audits(annotation):
        return "MISSING_AUDIT", ""
    return None, ""


def _sibling_candidate_audits(annotation: Path) -> list[Path]:
    audits: list[Path] = []
    if not annotation.parent.is_dir():
        return audits
    for path in sorted(annotation.parent.glob("*candidate_audit*.csv")):
        name = path.name.casefold()
        if "rejection" in name or "unverified" in name:
            continue
        audits.append(path)
    return audits


def _selection_namespace(
    selection: Path, kind: str, results_dir: Path,
    path_index: dict[str, str], kind_index: dict[str, set[str]],
) -> tuple[str | None, str]:
    entry = path_index.get(_relative_key(selection, results_dir))
    if entry:
        return entry, "view_path"
    kind_key = {"VIP-only": "vip_selected", "joint": "joint_selected"}.get(kind)
    namespaces = {ns for ns in kind_index.get(kind_key or "", set()) if ns}
    if len(namespaces) == 1:
        return next(iter(namespaces)), "view_kind"
    if len(namespaces) > 1:
        return "MULTI", "view_kind"
    return None, "unresolved"


def _per_feature_candidate_quality(annotation: Path, results_dir: Path):
    """Bind chemistry evidence to the exact feature and library candidate."""
    import pandas as pd

    rows: list[dict[str, Any]] = []
    for table in _sibling_candidate_audits(annotation):
        try:
            frame = pd.read_csv(table, dtype=str, keep_default_na=False)
        except (OSError, ValueError):
            continue
        if frame.empty:
            continue
        identity = _first_column(frame, tuple(FEATURE_ALIASES["feature_id"]))
        if identity is None:
            continue
        if identity != "feature_id":
            frame = frame.rename(columns={identity: "feature_id"})
        for _, series in frame.iterrows():
            feature_id = str(series.get("feature_id") or "").strip()
            if not feature_id:
                continue
            row = {
                "feature_id": feature_id,
                "ref_id": _candidate_row_value(series, ("ref_id", "reference_id", "candidate_id")),
                "status": _candidate_row_value(series, ("quality_status", "evidence_status",
                                                        "annotation_status", "candidate_status",
                                                        "status")),
                "mass_status": _candidate_row_value(series, ("mass_status", "mass_quality_status")),
                "theoretical_delta_ppm": _to_number(_candidate_row_value(
                    series, ("theoretical_delta_ppm", "theory_delta_ppm", "theoretical_ppm",
                             "theory_error_ppm", "theoretical_error_ppm"))),
                "library_delta_ppm": _to_number(_candidate_row_value(
                    series, ("library_delta_ppm", "library_ppm", "library_error_ppm",
                             "precursor_delta_ppm"))),
                "ppm_threshold": _to_number(_candidate_row_value(
                    series, ("configured_ppm_tolerance", "ppm_threshold", "effective_threshold_ppm",
                             "precursor_ppm_tolerance", "ppm_tolerance", "threshold_ppm"))),
                "formula": _candidate_row_value(series, ("formula", "molecular_formula", "ref_formula")),
                "adduct": _candidate_row_value(series, ("adduct", "precursor_adduct", "best_adduct")),
            }
            row["derived_status"] = _derive_candidate_status(row)
            rows.append(row)
    if not rows:
        return None
    records: list[dict[str, Any]] = []
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault((row["feature_id"], row["ref_id"] or ""), []).append(row)
    for (feature_id, ref_id), group in grouped.items():
        statuses = {row["derived_status"] for row in group}
        if statuses & {"theory_conflict", "metadata_conflict", "rejected"}:
            quality_status = "conflict"
        elif "verified" in statuses:
            quality_status = "verified"
        elif "theoretical_consistent" in statuses:
            quality_status = "theoretical_consistent"
        elif "threshold_unknown" in statuses:
            quality_status = "threshold_unknown"
        elif statuses & {"library_only_unverified", "unverified", "legacy"}:
            quality_status = "unverified"
        else:
            quality_status = "unknown"
        theory = [row["theoretical_delta_ppm"] for row in group
                  if row["theoretical_delta_ppm"] is not None]
        library = [row["library_delta_ppm"] for row in group
                   if row["library_delta_ppm"] is not None]
        records.append({
            "feature_id": feature_id,
            "ref_id": ref_id,
            "candidate_quality_status": quality_status,
            "candidate_theoretical_delta_ppm": min(theory, key=abs) if theory else None,
            "candidate_library_delta_ppm": min(library, key=abs) if library else None,
            "candidate_mass_status": "|".join(sorted(
                {row["mass_status"] for row in group if row["mass_status"]})),
            "candidate_confirmed": False,
            "candidate_unverified": quality_status in {"unverified", "threshold_unknown", "unknown"},
        })
    return pd.DataFrame(records)


def collect_annotation_intersections(results_dir: Path, output_dir: Path | None = None) -> dict:
    """Join selected feature IDs to spectral candidates without claiming identification."""
    import pandas as pd

    excluded = {"agent_c_output", "_canonical_inputs", "_abc_handoff", "_failed_attempts"}
    from src.active_artifacts import current_artifact_filter
    is_current = current_artifact_filter(results_dir)
    from agent_c.compat.active_artifacts import current_artifact_filter
    is_current = current_artifact_filter(results_dir)
    def paths(pattern):
        if results_dir == Path(".") or not results_dir.is_dir():
            return []
        return [p for p in sorted(results_dir.rglob(pattern))
                if is_current(p) and not excluded.intersection(p.relative_to(results_dir).parts)]

    facts, rows, errors, boundary = [], [], [], []
    view_path_index, view_kind_index = _feature_view_namespace_index(results_dir)
    selections = [(p, kind) for name, kind in (
        ("vip_selected_features.csv", "VIP-only"),
        ("statistical_analysis_simca_differential.csv", "joint"),
        ("statistical_analysis_mixomics_differential.csv", "joint"),
    ) for p in paths(name)]
    for selection in paths("differential_selection_selected.csv"):
        audit = selection.with_name("differential_selection_audit.json")
        audit_facts = _read_json_file(audit) if audit.is_file() else {}
        rule = str(audit_facts.get("selection_rule") or "").casefold()
        if rule == "statistics_and_vip":
            selections.append((selection, "joint"))
        elif rule == "statistics":
            selections.append((selection, "statistically significant"))
    annotations = paths("library_match_*_result.csv") + paths("annotation_candidates.csv")
    for annotation in dict.fromkeys(annotations):
        try:
            candidates = pd.read_csv(annotation, dtype={"feature_id": str})
            if "feature_id" not in candidates:
                continue
            candidates = candidates.dropna(subset=["feature_id"])
            annotation_ns, annotation_ns_source = _annotation_namespace(annotation, results_dir)
            for selection, kind in selections:
                selection_ns, selection_ns_source = _selection_namespace(
                    selection, kind, results_dir, view_path_index, view_kind_index)
                boundary_status = None
                if annotation_ns in {"MULTI", "MISSING_AUDIT"} or selection_ns == "MULTI":
                    boundary_status = "ambiguous_namespace"
                elif annotation_ns and selection_ns:
                    if annotation_ns != selection_ns:
                        boundary_status = "namespace_mismatch"
                elif annotation_ns or selection_ns:
                    boundary_status = "namespaced_legacy_mix"
                if boundary_status:
                    boundary.append({
                        "selection": kind,
                        "selection_file": _relative_key(selection, results_dir),
                        "annotation_file": _relative_key(annotation, results_dir),
                        "selection_namespace": selection_ns,
                        "annotation_namespace": annotation_ns,
                        "selection_namespace_source": selection_ns_source,
                        "annotation_namespace_source": annotation_ns_source,
                        "status": "unavailable", "reason": (
                            "missing_candidate_audit" if annotation_ns == "MISSING_AUDIT"
                            else boundary_status)})
                    continue
                legacy = not annotation_ns and not selection_ns
                if legacy:
                    boundary.append({
                        "selection": kind,
                        "selection_file": _relative_key(selection, results_dir),
                        "annotation_file": _relative_key(annotation, results_dir),
                        "selection_namespace": None, "annotation_namespace": None,
                        "status": "legacy_allowed", "reason": "legacy_no_namespace"})
                selected = pd.read_csv(selection, dtype=str)
                from agent_c.compat.table_contracts import FEATURE_ALIASES, column_key
                identity = next((c for c in selected if column_key(c) in FEATURE_ALIASES["feature_id"]), None)
                if identity:
                    selected = selected.rename(columns={identity: "feature_id"})
                    selected["feature_id"] = selected["feature_id"].astype(str)
                if "VIP" in selected and "vip" not in selected:
                    selected = selected.rename(columns={"VIP": "vip"})
                for name in ("vip", "pvalue", "padj", "statistic", "log2fc"):
                    if name in selected:
                        selected[name] = pd.to_numeric(selected[name], errors="coerce")
                if "feature_id" not in selected:
                    continue
                ids = set(selected["feature_id"].dropna())
                matched = candidates[candidates["feature_id"].isin(ids)].copy()
                stat_columns = [c for c in selected.columns if c not in matched.columns or c == "feature_id"]
                matched = matched.merge(selected[stat_columns], on="feature_id", how="left", validate="many_to_one")
                matched["candidate_count_for_feature"] = matched["feature_id"].map(
                    candidates["feature_id"].value_counts())
                from src.tools.step12_molecular_networking import _classify_compound
                classes, class_sources, structure_validation = [], [], []
                for _, row in matched.iterrows():
                    name = row.get("match")
                    if pd.isna(name) or not name:
                        name = row.get("compound_name")
                    smiles = row.get("ref_smiles")
                    if pd.isna(smiles) or not smiles:
                        smiles = row.get("smiles")
                    category, class_source, _ = _classify_compound(
                        name=name, smiles=smiles)
                    classes.append(category.get("category") or "Unknown")
                    class_sources.append(class_source)
                    structure_validation.append(category.get("input_structure_validation", ""))
                matched["chemical_class"] = classes
                matched["chemical_class_source"] = class_sources
                matched["candidate_structure_validation"] = structure_validation
                # Attach actual candidate quality from the sibling audit; theory error
                # takes priority but never upgrades a candidate to a confirmed identity.
                quality_frame = _per_feature_candidate_quality(annotation, results_dir)
                if quality_frame is not None and not quality_frame.empty:
                    keys = ["feature_id"]
                    if "ref_id" in matched and quality_frame["ref_id"].astype(str).str.len().any():
                        keys.append("ref_id")
                        matched["ref_id"] = matched["ref_id"].fillna("").astype(str)
                    else:
                        # Without candidate identity, a multi-candidate feature cannot
                        # inherit another candidate's chemistry or confirmed label.
                        quality_frame = quality_frame[
                            quality_frame["feature_id"].map(candidates["feature_id"].value_counts()).eq(1)
                        ].drop(columns="ref_id")
                    overlap = [c for c in quality_frame.columns
                               if c in matched.columns and c not in keys]
                    if overlap:
                        matched = matched.drop(columns=overlap)
                    matched = matched.merge(quality_frame, on=keys, how="left",
                                            validate="many_to_one")
                for column in ("candidate_quality_status", "candidate_theoretical_delta_ppm",
                               "candidate_library_delta_ppm", "candidate_mass_status",
                               "candidate_confirmed", "candidate_unverified"):
                    if column not in matched.columns:
                        matched[column] = None
                matched["selection_namespace"] = selection_ns
                matched["annotation_namespace"] = annotation_ns
                matched["namespace_status"] = "legacy_no_namespace" if legacy else "matched"
                if {"query_precursor_mz", "ref_precursor_mz"} <= set(matched.columns):
                    query = pd.to_numeric(matched["query_precursor_mz"], errors="coerce")
                    reference = pd.to_numeric(matched["ref_precursor_mz"], errors="coerce")
                    matched["precursor_delta_ppm"] = (query - reference).abs() / query.where(query > 0) * 1e6
                # Read the precise statistics input, preserving original groups
                # and excluding controls. The transformed ropls view is explicit
                # when a raw canonical input has not been published.
                matrix = selection.parent / "_canonical_inputs" / "statistical_input_features.csv"
                metadata = selection.parent / "_canonical_inputs" / "statistical_input_metadata.csv"
                if not matrix.is_file():
                    matrix = selection.parent / "_ropls_inputs" / "ropls_features.csv"
                    metadata = selection.parent / "_ropls_inputs" / "ropls_metadata.csv"
                if matrix.is_file() and metadata.is_file():
                    from agent_c.compat.table_contracts import normalize_feature_table, sample_name
                    abundance, sample_columns = normalize_feature_table(
                        pd.read_csv(matrix, dtype={"feature_id": str}), require_coordinates=False)
                    design = pd.read_csv(metadata)
                    group_col = "OriginalGroup" if "OriginalGroup" in design else "Group"
                    role_col = next((c for c in ("Role", "SampleType", "sample_type") if c in design), None)
                    if role_col and group_col in design and "Sample" in design:
                        design["Sample"] = design["Sample"].map(sample_name)
                        biological = design[role_col].astype(str).str.lower().isin(
                            {"sample", "biological", "study sample"})
                        design = design[biological]
                        means = abundance[["feature_id"]].copy()
                        mean_columns = []
                        for group, records in design.groupby(group_col, sort=True):
                            columns = [s for s in records["Sample"] if s in sample_columns]
                            if not columns:
                                continue
                            column = "mean_" + str(group)
                            means[column] = abundance[columns].mean(axis=1)
                            mean_columns.append(column)
                        if mean_columns:
                            means["highest_original_group"] = (
                                means[mean_columns].idxmax(axis=1).str.removeprefix("mean_"))
                            means["lowest_original_group"] = (
                                means[mean_columns].idxmin(axis=1).str.removeprefix("mean_"))
                            matched = matched.merge(means, on="feature_id", how="left", validate="many_to_one")
                            matched["abundance_source"] = str(matrix.relative_to(results_dir))
                            matched["abundance_scale"] = (
                                "statistics input before model transformation" if "_canonical_inputs" in matrix.parts
                                else "ropls model input after declared transformation")
                source = str(annotation.relative_to(results_dir))
                selected_source = str(selection.relative_to(results_dir))
                facts.append({"selection": kind, "selection_file": selected_source,
                              "annotation_file": source, "selected_features": len(ids),
                              "annotated_features": int(candidates["feature_id"].nunique()),
                              "intersection_features": int(matched["feature_id"].nunique()),
                              "candidate_rows": len(matched),
                              "selection_namespace": selection_ns,
                              "annotation_namespace": annotation_ns,
                              "namespace_status": "legacy_no_namespace" if legacy else "matched"})
                matched["selection"] = kind
                matched["selection_file"] = selected_source
                matched["annotation_file"] = source
                rows.append(matched)
        except (OSError, ValueError, KeyError) as exc:
            errors.append(f"{annotation.name}: {exc}")
    output = None
    nonempty_rows = [frame for frame in rows if not frame.empty]
    combined = pd.concat(nonempty_rows, ignore_index=True) if nonempty_rows else pd.DataFrame()
    if output_dir is not None and not combined.empty:
        output = output_dir / "annotated_selected_features.csv"
        combined.to_csv(output, index=False)
    limitations = []
    if any(item.get("status") == "legacy_allowed" for item in boundary):
        limitations.append("legacy 无 namespace 旧产物按旧行为联表，已标注限制；不得与 namespaced 新 producer 混用。")
    blocked = [item for item in boundary if item.get("status") == "unavailable"]
    if blocked:
        limitations.append("存在 namespace 不匹配/缺失的候选联表，已阻断，未输出该对的身份与丰度表。")
    return {"comparisons": facts, "table": str(output) if output else None,
            "preview": combined.head(20).fillna("").to_dict(orient="records"),
            "namespace_boundary": boundary,
            "evidence_level": "谱库候选匹配，未经标准品确证；同一特征可有多个候选。",
            "limitations": limitations,
            "read_errors": errors}


def collect_method_assessment(
    plan: dict,
    results_dir: Path,
    output_dir: Path | None = None,
    *,
    method_facts: dict[str, Any] | None = None,
    scope_coverage: dict[str, Any] | None = None,
    candidate_quality: dict[str, Any] | None = None,
) -> dict:
    """Separate process status from scientific evidence, even without an LLM."""
    errors = []

    def read_json(path):
        if not path.is_file():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"{path.name}: {exc}")
            return {}

    summary = read_json(results_dir / "run_summary.json")
    adapted = read_json(results_dir / "adapted_plan.json")
    # B's adapted plan can be a legacy list of executable stages.
    adapted_trace = adapted.get("method_trace") if isinstance(adapted, dict) else None
    trace = adapted_trace or plan.get("method_trace") or {}
    requirements = [dict(item) for item in trace.get("method_requirements") or []]
    from agent_c.compat.planning import _same_parameter_value

    for item in requirements:
        if item.get("status") == "deviation" and _same_parameter_value(
            item.get("tool", ""), item.get("parameter", ""),
            item.get("actual_value"), item.get("requested_value")
        ):
            item["status"] = "planned"
            item["reason"] = "配置值在 MCP 类型转换后等价；执行落实仍需产物证据"
    gaps = [r for r in requirements if r.get("status") != "planned"]
    runtime_adjustments = [
        {"tool": item.get("tool"), "summary": warning}
        for item in summary.get("tool_usage") or []
        for warning in item.get("warnings") or [] if "FR-2.2" in str(warning)
    ]
    statistics = summary.get("statistics") or {}
    final = read_json(results_dir / "plan_final.json")
    if isinstance(final, dict) and isinstance(final.get("steps"), list):
        executions = [step.get("execution") or {} for step in final["steps"] if isinstance(step, dict)]
        statuses = [item.get("status", "pending") for item in executions]
        statistics = {
            "total_stages": len(executions),
            "successful": statuses.count("success"),
            "failed": statuses.count("failed"),
            "skipped": statuses.count("skipped") + statuses.count("scientific_infeasible"),
            "scientific_infeasible": statuses.count("scientific_infeasible"),
            "pending": statuses.count("pending"),
            "tools_used": sorted({str(item["tool_name"]) for item in executions
                                  if item.get("status") == "success" and item.get("tool_name")}),
            "source": "plan_final.json",
            "latest_invocation": dict(statistics),
        }
    total = statistics.get("total_stages", 0)
    execution = "unknown"
    if total:
        execution = "success" if statistics.get("successful") == total else "incomplete"
    audits = []
    from src.active_artifacts import current_artifact_filter
    is_current = current_artifact_filter(results_dir)
    from agent_c.compat.active_artifacts import current_artifact_filter
    is_current = current_artifact_filter(results_dir)
    for pattern in ("*effective_parameters.json", "*method_audit.json", "*validation_summary.json",
                    "*backend_audit.json", "*qc_evaluation.json", "*fold_validation_audit.json",
                    "*_parameters.json", "reference_library_audit.json"):
        paths = sorted(results_dir.rglob(pattern)) if results_dir != Path(".") and results_dir.is_dir() else []
        for path in paths:
            if not is_current(path) or "agent_c_output" in path.relative_to(results_dir).parts:
                continue
            audits.append({"path": str(path.relative_to(results_dir)), "facts": read_json(path)})
    if results_dir != Path(".") and results_dir.is_dir():
        for path in sorted(results_dir.rglob("plsda_validation_audit.txt")):
            if is_current(path) and "agent_c_output" not in path.relative_to(results_dir).parts:
                try:
                    audits.append({"path": str(path.relative_to(results_dir)),
                                   "facts": {"model_validation": path.read_text(encoding="utf-8")}})
                except OSError as exc:
                    errors.append(str(exc))
    if method_facts is None:
        method_facts = collect_execution_method_facts(results_dir, plan, output_dir)
    if scope_coverage is None:
        scope_coverage = collect_scope_coverage(results_dir, output_dir)
    if candidate_quality is None:
        candidate_quality = collect_candidate_quality_facts(results_dir)
    statistical_selections = []
    for item in audits:
        audit = item.get("facts") or {}
        counts = audit.get("counts") or {}
        if not all(isinstance(counts.get(key), int) and not isinstance(counts[key], bool)
                   for key in ("n_vip_only", "n_selected")):
            continue
        directory = (results_dir / item["path"]).parent
        files = audit.get("selective_outputs") or {}
        selection_files = {
            "n_vip_only": files.get("vip_only_file", "vip_selected_features.csv"),
            "n_selected": files.get("joint_subset_file", "statistical_analysis_simca_differential.csv"),
        }
        # Counts are checked against saved sets, not recomputed from p/VIP/effect thresholds.
        try:
            import pandas as pd
            matching = all(len(pd.read_csv(directory / filename)) == counts[key]
                           for key, filename in selection_files.items())
        except (OSError, ValueError):
            matching = False
        statistical_selections.append({
            "source": item["path"], "status": "observed" if matching else "unverified",
            "n_vip_only": counts["n_vip_only"], "n_selected": counts["n_selected"],
            "selection_files": selection_files,
            "differential_statistics": audit.get("differential_statistics") or {},
        })
    if method_facts is None:
        method_facts = collect_execution_method_facts(results_dir, plan, output_dir)
    if scope_coverage is None:
        scope_coverage = collect_scope_coverage(results_dir, output_dir)
    if candidate_quality is None:
        candidate_quality = collect_candidate_quality_facts(results_dir)
    statistical_selections = []
    for item in audits:
        audit = item.get("facts") or {}
        counts = audit.get("counts") or {}
        if not all(isinstance(counts.get(key), int) and not isinstance(counts[key], bool)
                   for key in ("n_vip_only", "n_selected")):
            continue
        directory = (results_dir / item["path"]).parent
        files = audit.get("selective_outputs") or {}
        selection_files = {
            "n_vip_only": files.get("vip_only_file", "vip_selected_features.csv"),
            "n_selected": files.get("joint_subset_file", "statistical_analysis_simca_differential.csv"),
        }
        counts = dict(counts)
        univariate = audit.get("univariate_selection") or {}
        if isinstance(univariate, dict) and "n_selected" in univariate:
            counts["n_univariate"] = univariate["n_selected"]
            selection_files["n_univariate"] = univariate.get("selected_table")
        # Each producer-local saved set is checked independently; never reselect.
        import pandas as pd
        statuses = {}
        for key, filename in selection_files.items():
            try:
                path = directory / filename if isinstance(filename, str) else None
                valid = (isinstance(counts.get(key), int) and not isinstance(counts[key], bool)
                         and path is not None and path.resolve().parent == directory.resolve()
                         and len(pd.read_csv(path)) == counts[key])
            except (OSError, ValueError, TypeError):
                valid = False
            statuses[key] = "observed" if valid else "unverified"
        matching = all(status == "observed" for status in statuses.values())
        statistical_selections.append({
            "source": item["path"], "status": "observed" if matching else "unverified",
            "n_vip_only": counts["n_vip_only"], "n_selected": counts["n_selected"],
            "selection_files": selection_files, "selection_statuses": statuses,
            **({"n_univariate": counts["n_univariate"]} if "n_univariate" in counts else {}),
            "differential_statistics": audit.get("differential_statistics") or {},
        })
    return {
        "execution_status": execution,
        "execution_counts": statistics,
        "method_status": "gaps_identified" if gaps or runtime_adjustments else "requires_execution_evidence",
        "runtime_parameter_adjustments": runtime_adjustments,
        "comparability_status": "not_established",
        "requirements": requirements,
        "method_gaps": gaps,
        "execution_transformations": trace.get("execution_transformations") or [],
        "execution_audits": audits,
        "statistical_selections": statistical_selections,
        "differential_statistics": [{"source": item["path"], **item["facts"]["differential_statistics"]}
                                    for item in audits if isinstance(item.get("facts"), dict)
                                    and isinstance(item["facts"].get("differential_statistics"), dict)],
        "execution_method_facts": method_facts,
        "scope_coverage": scope_coverage,
        "feature_entities": collect_feature_entity_facts(results_dir),
        "candidate_quality": candidate_quality,
        "contract_validation": {
            "method_fact_source": method_facts.get("status"),
            "feature_views_source": scope_coverage.get("views_source"),
            "coverage_unavailable": scope_coverage.get("unavailable") or [],
            "candidate_quality_source": candidate_quality.get("status"),
        },
        "scientific_assessment": {
            "supported": (candidate_quality.get("counts") or {}).get("verified"),
            "inconclusive": {
                "theoretical_consistent": (candidate_quality.get("counts") or {}).get("theoretical_consistent"),
                "library_only_unverified": (candidate_quality.get("counts") or {}).get("library_only_unverified"),
            },
            "unsupported": {
                "theory_conflict": (candidate_quality.get("counts") or {}).get("theory_conflict"),
                "rejected": (candidate_quality.get("counts") or {}).get("rejected"),
            },
            "unknown": (candidate_quality.get("counts") or {}).get("unknown"),
            "note": "能力完成/科学证据/未知分列；阴性或未知不等于软件失败。",
        },
        "planned_not_executed": method_facts.get("planned_not_executed") or [],
        "method_conflicts": method_facts.get("conflicts") or [],
        "result_facts": _scan_quantitative_hints(results_dir),
        "annotation_intersections": collect_annotation_intersections(results_dir, output_dir),
        "reported_targets": plan.get("reproduction_target") or {},
        "limitations": [
            "工具/图表完成率仅证明执行或出图，不证明论文方法已落实或结果等价。",
            "计划参数不等于软件有效参数；需结合执行审计、模型验证与资源可得性判断。",
            "零差异可以是合法科学结果；应诊断分组、预处理、模型与谱库限制，不按命中数量调阈值。",
            "置换显著及较高R²/Q²不能证明不存在过拟合或外部预测可靠；若实际存在上游全样本QC校正，应核对其是否纳入训练折，独立样本验证仍必要。",
            "实际方法阈值以执行审计为准；未获执行证据的计划值不视为已应用。",
        ],
        "read_errors": errors,
    }


def format_method_assessment(assessment: dict) -> str:
    lines = ["## 执行、方法与结果可比性", "",
             f"- 执行状态：{assessment['execution_status']}；{assessment['execution_counts']}",
             f"- 方法落实：{assessment['method_status']}。",
             "- 结果可比性：尚未证明；执行成功不能替代论文复现证据。", ""]
    contract = assessment.get("contract_validation") or {}
    if contract:
        lines.append(f"- 契约校验：方法事实来源={contract.get('method_fact_source')}；"
                     f"feature_views 来源={contract.get('feature_views_source')}；"
                     f"覆盖不可用 {len(contract.get('coverage_unavailable') or [])} 项。")
    scientific = assessment.get("scientific_assessment") or {}
    if scientific:
        lines.append(f"- 科学评估：supported={scientific.get('supported')}；"
                     f"inconclusive={scientific.get('inconclusive')}；"
                     f"unsupported={scientific.get('unsupported')}；"
                     f"unknown={scientific.get('unknown')}（能力完成/科学证据/未知分列）。")
    lines.append("")
    entities = assessment.get("feature_entities") or {}
    if entities:
        lines.append(f"- 特征实体事实：{entities.get('status')}；类型计数={entities.get('counts')}；"
                     f"来源={entities.get('views_source') or 'unavailable'}。")
        lines.append(f"- 解释边界：{entities.get('interpretation_boundary')}")
        if entities.get("conflicts"):
            lines.append("- 特征实体声明存在冲突，相关特征保持 unknown，不能作化学身份解释。")
        lines.append("")
    for statistics in assessment.get("differential_statistics") or []:
        lines.append(f"- 单变量检验：{statistics.get('effective_test_method')}；"
                     f"检验尺度={statistics.get('test_scale')}；BH家族={statistics.get('bh_family_size')}。")
        lines.append(f"- 效应量：{statistics.get('effect_label')}；"
                     f"组2={statistics.get('group2')} 相对组1={statistics.get('group1')}；"
                     f"FC门槛启用={statistics.get('use_fc_threshold')}（来源 `{statistics.get('source')}`）。")
    for selection in assessment.get("statistical_selections") or []:
        if selection.get("status") == "observed":
            lines.append("- " + _statistical_selection_sentence(selection))
        else:
            lines.append(f"- 来源 `{selection['source']}` 的选集计数与文件尚未核对一致，不作为已验证计数。")
    method_facts = assessment.get("execution_method_facts") or {}
    lines += format_execution_method_table(method_facts, zh=True)
    scope = assessment.get("scope_coverage") or {}
    if scope.get("metrics") or scope.get("status") == "unavailable":
        lines += format_scope_coverage_section(scope, zh=True)
    quality = assessment.get("candidate_quality") or {}
    if quality.get("counts") or quality.get("status") == "unavailable":
        lines += format_candidate_quality_section(quality, zh=True)
    contract = assessment.get("contract_validation") or {}
    if contract:
        lines.append(f"- 契约校验：方法事实来源={contract.get('method_fact_source')}；"
                     f"feature_views 来源={contract.get('feature_views_source')}；"
                     f"覆盖不可用 {len(contract.get('coverage_unavailable') or [])} 项。")
    scientific = assessment.get("scientific_assessment") or {}
    if scientific:
        lines.append(f"- 科学评估：supported={scientific.get('supported')}；"
                     f"inconclusive={scientific.get('inconclusive')}；"
                     f"unsupported={scientific.get('unsupported')}；"
                     f"unknown={scientific.get('unknown')}（能力完成/科学证据/未知分列）。")
    lines.append("")
    entities = assessment.get("feature_entities") or {}
    if entities:
        lines.append(f"- 特征实体事实：{entities.get('status')}；类型计数={entities.get('counts')}；"
                     f"来源={entities.get('views_source') or 'unavailable'}。")
        lines.append(f"- 解释边界：{entities.get('interpretation_boundary')}")
        if entities.get("conflicts"):
            lines.append("- 特征实体声明存在冲突，相关特征保持 unknown，不能作化学身份解释。")
        lines.append("")
    for statistics in assessment.get("differential_statistics") or []:
        lines.append(f"- 单变量检验：{statistics.get('effective_test_method')}；"
                     f"检验尺度={statistics.get('test_scale')}；BH家族={statistics.get('bh_family_size')}。")
        lines.append(f"- 效应量：{statistics.get('effect_label')}；"
                     f"组2={statistics.get('group2')} 相对组1={statistics.get('group1')}；"
                     f"FC门槛启用={statistics.get('use_fc_threshold')}（来源 `{statistics.get('source')}`）。")
    for selection in assessment.get("statistical_selections") or []:
        if selection.get("status") == "observed" or selection.get("selection_statuses"):
            lines.append("- " + _statistical_selection_sentence(selection))
        else:
            lines.append(f"- 来源 `{selection['source']}` 的选集计数与文件尚未核对一致，不作为已验证计数。")
    method_facts = assessment.get("execution_method_facts") or {}
    lines += format_execution_method_table(method_facts, zh=True)
    scope = assessment.get("scope_coverage") or {}
    if scope.get("metrics") or scope.get("status") == "unavailable":
        lines += format_scope_coverage_section(scope, zh=True)
    quality = assessment.get("candidate_quality") or {}
    if quality.get("counts") or quality.get("status") == "unavailable":
        lines += format_candidate_quality_section(quality, zh=True)
    for requirement in assessment["method_gaps"]:
        lines.append(f"- 方法缺口：{requirement.get('tool')}.{requirement.get('parameter')}；"
                     f"要求 {requirement.get('requested_value')!r}；实际 {requirement.get('actual_value')!r}；"
                     f"状态 {requirement.get('status')}；{requirement.get('reason', '')}；"
                     f"决策 {requirement.get('decision', '待判断')}：{requirement.get('decision_reason', '')}")
    lines += [f"- 执行参数调整：{item['tool']}；{item['summary']}"
              for item in assessment.get("runtime_parameter_adjustments", [])]
    lines += [f"- 实际结果：{fact}" for fact in assessment["result_facts"]]
    intersections = assessment.get("annotation_intersections") or {}
    for item in intersections.get("comparisons", []):
        namespace_note = ""
        if item.get("namespace_status") == "legacy_no_namespace":
            namespace_note = "（legacy 无 namespace，已标注限制）"
        lines.append(f"- 注释交集（{item['selection']}）：筛选 {item['selected_features']} 个特征，"
                     f"其中 {item['intersection_features']} 个有谱库候选、共 {item['candidate_rows']} 条候选匹配；"
                     f"来源 `{item['selection_file']}` × `{item['annotation_file']}`"
                     f"（namespace {item.get('selection_namespace')} × {item.get('annotation_namespace')}）"
                     f"{namespace_note}。")
    boundary = intersections.get("namespace_boundary") or []
    for item in boundary:
        if item.get("status") == "legacy_allowed":
            lines.append(f"- 候选联表边界（{item.get('selection')}）：legacy 无 namespace，按旧行为允许；"
                         "限制已标注，不与 namespaced 新 producer 混合。")
        else:
            lines.append(f"- 候选联表已阻断（{item.get('selection')}）：{item.get('reason')}"
                         f"（selection namespace={item.get('selection_namespace')}，"
                         f"annotation namespace={item.get('annotation_namespace')}）；"
                         "不按 numeric feature_id 输出身份或丰度。")
    if intersections.get("comparisons"):
        lines.append("- 注释证据边界：" + intersections["evidence_level"])
    if intersections.get("table"):
        table_name = Path(intersections["table"]).name
        lines.append(f"- 完整候选、统计量、化学类别和原组均值表：[{table_name}]({table_name})。")
    if intersections.get("preview"):
        lines += ["", "### 差异候选与原始组方向（前20条展示）", "",
                  "类别来自候选名称/结构规则；组均值来自实际分析输入，不表示绝对含量。"
                  "最高/最低仅为描述，不代替成对显著性检验。完整集合见CSV。"
                  "候选质量来自候选审计：理论误差优先但不等同确证，未验证单列。", "",
                  "|筛选|特征|候选名称|化学类别|候选质量|理论误差ppm|库误差ppm|VIP|前体误差ppm|最高原组|最低原组|",
                  "|---|---|---|---|---|---:|---:|---:|---:|---|---|"]
        for row in intersections["preview"]:
            values = [row.get(key, "") for key in (
                "selection", "feature_id", "match", "chemical_class", "candidate_quality_status",
                "candidate_theoretical_delta_ppm", "candidate_library_delta_ppm", "vip",
                "precursor_delta_ppm", "highest_original_group", "lowest_original_group")]
            lines.append("|" + "|".join(str(value).replace("|", "/").replace("\n", " ") for value in values) + "|")
    lines += [f"- 注释交集读取问题：{err}" for err in intersections.get("read_errors", [])]
    lines += [f"- 候选联表限制：{item}" for item in intersections.get("limitations", [])]
    for audit in assessment["execution_audits"]:
        if Path(audit["path"]).name == "reference_library_audit.json":
            facts = audit.get("facts") or {}
            names = [str(item.get("id") or item.get("library") or "")
                     for item in facts.get("libraries") or []]
            lines.append(f"- 实际公共谱库：{', '.join(names)}；模式 {facts.get('ion_mode')}；"
                         f"去重后参考谱 {facts.get('deduplicated_spectra')}；"
                         f"完全重复移除 {facts.get('duplicates_removed')}。审计：`{audit['path']}`。")
            lines.append("- 多库匹配边界：候选表保留ref_library/ref_accession/ref_sources；"
                         "跨库重复不是独立验证，唯一特征数不等于独立化合物数；未估计target-decoy FDR。")
        model = audit.get("facts", {}).get("model_validation")
        if model:
            lines.append("\n模型验证审计（" + audit["path"] + "）：\n\n```text\n" + model.strip() + "\n```\n")
    lines += [f"- 限制：{item}" for item in assessment["limitations"]]
    lines += [f"- 证据读取问题：{item}" for item in assessment["read_errors"]]
    return "\n".join(lines) + "\n"


def should_enable_insights(*, use_llm: bool, repro_recipe_id: str | None) -> bool:
    """启用由用户选项决定；复现任务仍可进行证据约束的解读。"""
    return bool(use_llm)


__all__ = [
    "collect_report_context",
    "figure_deterministic_facts",
    "deterministic_figure_sentence",
    "apply_deterministic_figure_fallback",
    "figure_interpretations_index",
    "format_figure_interpretation_block",
    "generate_report_insights",
    "format_insights_markdown",
    "merge_insights_into_report",
    "should_enable_insights",
    "collect_execution_method_facts",
    "format_execution_method_table",
    "collect_scope_coverage",
    "format_scope_coverage_section",
    "collect_candidate_quality_facts",
    "format_candidate_quality_section",
    "build_source_fact_index",
    "apply_method_fact_fallback",
    "apply_claim_source_validation",
    "format_planned_conflict_notes",
]
