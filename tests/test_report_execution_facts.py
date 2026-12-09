"""D7 修复回归：实际方法事实、候选范围覆盖、候选质量与 LLM 声明校正。

不调用真实 LLM。所有断言只针对确定性程序事实，未实际运行的部分不声称通过。
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from agent_c.report_builder import build_report_markdown
from agent_c.report_insights import (
    _to_number,
    apply_claim_source_validation,
    apply_method_fact_fallback,
    build_source_fact_index,
    collect_annotation_intersections,
    collect_candidate_quality_facts,
    collect_execution_method_facts,
    collect_feature_entity_facts,
    collect_scope_coverage,
    format_candidate_quality_section,
    format_execution_method_table,
    format_scope_coverage_section,
)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_report_prompt_bounds_feature_audits_without_losing_method_facts():
    from copy import deepcopy
    from agent_c.report_insights import _build_user_prompt

    assessment = {
        "execution_status": "incomplete",
        "execution_method_facts": {"actual": {
            "n_permutations": {"value": 200, "status": "observed"},
            "vip_threshold": {"value": 1.2, "status": "observed"},
        }},
        "execution_audits": [{"path": "steps/preprocessing/method_audit.json", "facts": {
            "effective_parameters": {"min_presence": 0.66, "imputation_method": "min_fraction"},
            "counts": {"input": 20477, "output": 17483},
            "input_feature_ids": [str(i) for i in range(20477)],
            "steps": [{"operation": "presence_filter", "decisions": [
                {"feature_id": str(i), "keep": i < 17483, "reason": "observed count"}
                for i in range(20477)]}],
        }}],
        "limitations": ["Internal validation only; no external predictive validation."],
    }
    original = deepcopy(assessment)
    prompt = _build_user_prompt({"method_assessment": assessment,
                                "source_facts": {"method.n_permutations": 200}}, zh=True)
    assert len(prompt) < 80000
    for text in ["steps/preprocessing/method_audit.json", '"min_presence": 0.66',
                 '"input": 20477', '"output": 17483', '"method.n_permutations": 200',
                 "Internal validation only", "sha256", "omitted_items"]:
        assert text in prompt
    assert assessment == original  # Complete local evidence remains unchanged.


@pytest.mark.parametrize("entity_type", ["protein", "unknown"])
def test_typed_matrix_entities_reach_report_assessment(tmp_path, entity_type):
    from agent_c.report_insights import collect_method_assessment, format_method_assessment
    _write_json(tmp_path / "_provenance" / "feature_views.json", {"feature_views": [{
        "view_id": "stats", "kind": "statistics_input", "feature_namespace": "NS1",
        "feature_ids": ["001", "002"], "feature_entity": {
            "type": entity_type, "source": "declared" if entity_type != "unknown" else "unknown",
            "evidence_ref": "input schema" if entity_type != "unknown" else ""}}]})
    assessment = collect_method_assessment({"workflow": []}, tmp_path)
    assert assessment["feature_entities"]["counts"][entity_type] == 2
    rendered = format_method_assessment(assessment)
    assert "特征实体事实" in rendered and "类型声明不等于鉴定置信度" in rendered
    assert "unknown称特征" in rendered


def test_entity_label_without_evidence_is_unknown(tmp_path):
    _write_json(tmp_path / "_provenance" / "feature_views.json", {"feature_views": [{
        "view_id": "stats", "feature_ids": ["glucose"],
        "feature_entity": {"type": "small_molecule", "source": "declared"}}]})
    facts = collect_feature_entity_facts(tmp_path)
    assert facts["counts"]["unknown"] == 1
    assert facts["counts"]["small_molecule"] == 0


def test_audited_fc_disabled_does_not_reselect_volcano(tmp_path):
    from agent_c.plotting.volcano_data import load_volcano_frame
    frame = pd.DataFrame({"Feature": ["A", "B"], "log2FC": [.01, 2.],
                          "pvalue": [.001, .001], "Significant": [True, False]})
    frame.to_csv(tmp_path / "volcano_results.csv", index=False)
    _write_json(tmp_path / "method_audit.json", {"input_type": "quantitative_matrix",
        "differential_statistics": {"use_fc_threshold": False,
                                    "effect_label": "difference of transformed means"}})
    shown, _, _, cutoff = load_volcano_frame(tmp_path, {})
    assert cutoff is None
    assert shown["_status"].tolist() == ["Upregulated", "Not significant"]
    assert shown.attrs["effect_label"] == "difference of transformed means"


def test_volcano_reference_lines_use_producer_thresholds(tmp_path):
    from agent_c.plotting.volcano_data import load_volcano_frame
    pd.DataFrame({"log2FC": [2.], "pvalue": [.1], "Significant": [True]}).to_csv(
        tmp_path / "volcano_results.csv", index=False)
    _write_json(tmp_path / "method_audit.json", {"differential_statistics": {
        "use_fdr": False, "pvalue_threshold": .2, "log2fc_threshold": 1.5,
        "use_fc_threshold": True, "effect_label": "difference of transformed means"}})
    _, _, p_cut, fc_cut = load_volcano_frame(tmp_path, {})
    assert p_cut == .2 and fc_cut == 1.5


def test_ropls_quantitative_zero_selection_requires_matching_audit(tmp_path):
    from agent_c.plotting.volcano_data import load_heatmap_frame
    full = pd.DataFrame({"feature_id": ["A", "B"], "vip": [.1, .2],
                         "statistic": [.1, .2], "pvalue": [.8, .9], "padj": [.9, .9],
                         "log2fc": [.01, .02], "significant": [False, False]})
    full.to_csv(tmp_path / "differential_feature_table.csv", index=False)
    full.iloc[:0].to_csv(tmp_path / "statistical_analysis_simca_differential.csv", index=False)
    pd.DataFrame(columns=["feature_id", "S1", "S2"]).to_csv(
        tmp_path / "heatmap_differential_matrix.csv", index=False)
    audit = {"backend": "R/ropls", "input_type": "quantitative_matrix",
             "counts": {"n_features": 2, "n_selected": 0}}
    _write_json(tmp_path / "method_audit.json", audit)
    shown = load_heatmap_frame(tmp_path, {"source_file": "heatmap_differential_matrix.csv"})
    assert shown.empty
    assert shown.attrs["empty_differential_evidence"]["selected_count"] == 0
    audit["counts"]["n_selected"] = 1
    _write_json(tmp_path / "method_audit.json", audit)
    with pytest.raises(ValueError, match="counts"):
        load_heatmap_frame(tmp_path, {"source_file": "heatmap_differential_matrix.csv"})


def test_heatmap_preserves_producer_transformation_label(tmp_path):
    from agent_c.plotting.volcano_data import load_heatmap_frame
    pd.DataFrame({"feature_id": ["001"], "S1": [2.], "S2": [3.]}).to_csv(
        tmp_path / "heatmap_differential_matrix.csv", index=False)
    _write_json(tmp_path / "method_audit.json", {"transform_method": "log10"})
    shown = load_heatmap_frame(tmp_path, {"source_file": "heatmap_differential_matrix.csv"})
    assert shown.index.tolist() == ["001"]
    assert shown.attrs["value_label"] == "log10(x)"


def _metric(scope: dict, metric_id: str) -> dict:
    for metric in scope["metrics"]:
        if metric["id"] == metric_id:
            return metric
    raise AssertionError(f"metric {metric_id} not found")


def _processing_audit(tmp_path: Path, **parameters) -> None:
    payload = {
        "version": 1,
        "steps": [
            {"step_id": "presence_filter", "operation": "presence_filter",
             "parameters": {"min_peaks": parameters.get("min_peaks", 3),
                            "presence_basis": "detected"}},
            {"step_id": "background", "operation": "blank_filter",
             "parameters": {"background": parameters.get("background", "blank_ratio")}},
            {"step_id": "library_match", "operation": "candidate_search",
             "parameters": {"selection": parameters.get("selection", "vip_only"),
                            "ppm_tolerance": parameters.get("ppm_tolerance", 10),
                            "top_k": parameters.get("top_k", 5)}},
        ],
        "validation": {"validation_scope": parameters.get("validation_scope", "fixed_matrix")},
    }
    _write_json(tmp_path / "_provenance" / "processing_audit.json", payload)


# ---------------------------------------------------------------------------
# AC-1：执行审计优先，计划阈值不误作当前事实
# ---------------------------------------------------------------------------
def test_actual_min_peaks_wins_over_planned_threshold(tmp_path):
    _processing_audit(tmp_path, min_peaks=3)
    plan = {"objective": "比较两组",
            "interpretation_guideline": "可靠注释需匹配峰≥7，评分阈值≥0.85"}
    facts = collect_execution_method_facts(tmp_path, plan)
    assert facts["status"] == "observed"
    assert facts["actual"]["min_peaks"]["value"] == 3
    assert facts["actual"]["background"]["value"] == "blank_ratio_filter"
    assert facts["actual"]["selection"]["value"] == "vip_only"
    assert facts["actual"]["validation_scope"]["value"] == "fixed_matrix"
    conflicts = {item["fact"]: item for item in facts["conflicts"]}
    assert conflicts["min_peaks"]["planned_value"] == 7
    assert conflicts["min_peaks"]["actual_value"] == 3
    # 计划值单独列为未执行意图，不作为当前事实。
    not_executed = {item["fact"] for item in facts["planned_not_executed"]}
    assert "min_peaks" in not_executed
    assert "score_threshold" in not_executed
    table = "\n".join(format_execution_method_table(facts, zh=True))
    assert "最小匹配峰数" in table and "| 3 |" in table
    assert "计划 7" in table


def test_no_execution_audit_does_not_promote_plan(tmp_path):
    plan = {"objective": "x", "interpretation_guideline": "匹配峰≥7"}
    facts = collect_execution_method_facts(tmp_path, plan)
    assert facts["actual"] == {}
    assert facts["status"] == "unavailable"
    rendered = "\n".join(format_execution_method_table(facts, zh=True))
    assert "unavailable" in rendered
    assert "不将计划值当作当前事实" in rendered or "计划值不作为当前事实" in rendered


def test_network_plan_threshold_is_not_compared_with_library_audit(tmp_path):
    _write_json(tmp_path / "library_method_audit.json", {
        "tool": "library_match_cosine", "min_match_peaks": 3, "min_score": .7})
    plan = {"workflow": [
        {"tools": "molecular_networking_fbmn", "task": "matched peaks >= 6"},
        {"tools": "library_match_cosine", "task": "Score >= 0.7"}],
        "interpretation_guideline": "fbmn_nodes.csv: matched peaks >= 6; library score >= 0.7"}
    facts = collect_execution_method_facts(tmp_path, plan)
    assert facts["conflicts"] == []
    assert facts["planned"]["score_threshold"]["value"] == .7
    assert "min_peaks" not in facts["planned"]


def test_same_tool_decimal_threshold_conflict_remains_visible(tmp_path):
    _write_json(tmp_path / "library_method_audit.json", {
        "tool": "library_match_cosine", "min_match_peaks": 3, "min_score": .7})
    plan = {"workflow": [
        {"tools": "molecular_networking_fbmn", "task": "matched peaks >= 6"},
        {"tools": "library_match_cosine", "task": "matched peaks >= 5; Score >= 0.85"}]}
    facts = collect_execution_method_facts(tmp_path, plan)
    conflicts = {item["fact"]: item for item in facts["conflicts"]}
    assert conflicts["min_peaks"]["planned_value"] == 5
    assert conflicts["min_peaks"]["actual_value"] == 3
    assert conflicts["score_threshold"]["planned_value"] == .85
    assert conflicts["score_threshold"]["actual_value"] == .7


def test_structured_tool_parameters_reach_report_comparison(tmp_path):
    from agent_c.plan_parser import parse_plan
    _write_json(tmp_path / "library_method_audit.json", {
        "tool": "library_match_cosine", "min_match_peaks": 3, "min_score": .7})
    raw = {"goal": "compare groups", "steps": [{"step_number": 1,
        "description": "谱库注释", "tools": ["library_match_cosine"],
        "input_filename": "spectra", "output_filename": "annotations",
        "tool_parameters": {"library_match_cosine": {"min_score": .85}}}]}
    plan = parse_plan(raw)
    facts = collect_execution_method_facts(tmp_path, plan)
    assert facts["planned"]["score_threshold"]["value"] == .85
    assert facts["conflicts"][0]["actual_value"] == .7


def test_hit_count_is_not_score_threshold(tmp_path):
    facts = collect_execution_method_facts(tmp_path, {
        "interpretation_guideline": "命中数>=5; hits >= 10"})
    assert "score_threshold" not in facts["planned"]


def test_report_marks_planned_guideline_not_applied(tmp_path):
    _processing_audit(tmp_path, min_peaks=3, selection="vip_only")
    plan = {"objective": "x", "interpretation_guideline": "匹配峰≥7，命中≥5",
            "workflow": [], "interpretations": [{"target": "F1", "criteria": "已确证"}]}
    facts = collect_execution_method_facts(tmp_path, plan)
    md = build_report_markdown(
        plan=plan,
        inventory={"results_dir": str(tmp_path), "files": []},
        figures=[],
        method_facts=facts,
    )
    assert "方案计划指南（执行前意图）" in md
    assert "实际执行方法事实" in md
    assert "最小匹配峰数" in md and "实际 3" in md
    # 计划指南仍展示，但明确不证明已应用。
    assert "不证明已实际应用" in md


def test_blank_ratio_not_called_subtraction():
    parsed = {"summary": "已做背景扣除，随后建模。", "key_findings": ["背景扣除有效"]}
    facts = {"actual": {"background": {"value": "blank_ratio_filter", "source": "a.json"}}}
    corrections = apply_method_fact_fallback(parsed, facts)
    assert corrections
    assert "背景扣除" not in parsed["summary"]
    assert "比值过滤" in parsed["summary"]
    assert "background_ratio_not_subtraction" in parsed["method_fact_corrections"][0]["conflicts"]


def test_vip_only_not_called_joint():
    parsed = {"summary": "采用联合筛选得到特征。", "key_findings": []}
    facts = {"actual": {"selection": {"value": "vip_only", "source": "a.json"}}}
    apply_method_fact_fallback(parsed, facts)
    assert "联合筛选" not in parsed["summary"]
    assert "VIP-only" in parsed["summary"]


# ---------------------------------------------------------------------------
# AC-2：真实 unique 集合覆盖、namespace、分母
# ---------------------------------------------------------------------------
def _feature_views(tmp_path: Path, **overrides) -> None:
    views = [
        {"view_id": "stats", "kind": "statistics_input",
         "feature_namespace": overrides.get("u_ns", "NS1"),
         "feature_ids": overrides.get("U", [f"F{i}" for i in range(1, 11)])},
        {"view_id": "ms2", "kind": "ms2_paired",
         "feature_namespace": overrides.get("m_ns", "NS1"),
         "feature_ids": overrides.get("M", ["F1", "F2"])},
        {"view_id": "vip", "kind": "vip_selected",
         "feature_namespace": overrides.get("s_ns", "NS1"),
         "feature_ids": overrides.get("S", [f"F{i}" for i in range(1, 11)])},
    ]
    _write_json(tmp_path / "_provenance" / "feature_views.json", {"feature_views": views})


def _candidate_audit(tmp_path: Path, rows: list[dict]) -> None:
    frame = pd.DataFrame(rows)
    frame.to_csv(tmp_path / "library_match_cosine_candidate_audit.csv", index=False)


def test_two_of_ten_ms2_and_candidate_coverage(tmp_path):
    _feature_views(tmp_path)
    _candidate_audit(tmp_path, [
        {"feature_id": "F1", "feature_namespace": "NS1", "quality_status": "verified",
         "theoretical_delta_ppm": 2.0, "ppm_threshold": 10, "formula": "C6H12O6", "adduct": "[M+H]+"},
    ])
    scope = collect_scope_coverage(tmp_path)
    assert _metric(scope, "ms2_over_input")["ratio"] == 2 / 10
    assert _metric(scope, "annotation_of_ms2")["ratio"] == 1 / 2
    assert _metric(scope, "selected_with_candidate.vip_only")["ratio"] == 1 / 10
    # 10 个已入选里只有 2 个有 MS2，其中 1 个有候选 → 1/2，第二名为 unknown。
    assert _metric(scope, "selected_ms2_candidate.vip_only")["ratio"] == 1 / 2


def test_namespace_mismatch_is_unavailable_not_cross_join(tmp_path):
    # U 与 M 的 ID 完全重合，但 namespace 不同：禁止按数字 ID join。
    _feature_views(tmp_path, U=["F1", "F2"], M=["F1", "F2"], u_ns="NS1", m_ns="NS2")
    scope = collect_scope_coverage(tmp_path)
    metric = _metric(scope, "ms2_over_input")
    assert metric["status"] == "unavailable"
    assert metric["reason"] == "namespace_mismatch"


def test_candidate_row_self_division_is_not_used_as_denominator(tmp_path):
    _feature_views(tmp_path, U=["F1"], M=["F1"], S=["F1"])
    _candidate_audit(tmp_path, [
        {"feature_id": "F1", "feature_namespace": "NS1", "quality_status": "unverified"}
        for _ in range(5)
    ])
    scope = collect_scope_coverage(tmp_path)
    assert scope["candidate_rows"] == 5
    assert scope["multi_candidate_features"] == 1
    metric = _metric(scope, "selected_with_candidate.vip_only")
    assert metric["numerator"] == 1 and metric["denominator"] == 1
    assert metric["ratio"] == 1.0


def test_missing_candidate_namespace_is_unavailable(tmp_path):
    _feature_views(tmp_path)
    _candidate_audit(tmp_path, [
        {"feature_id": "F1", "quality_status": "verified",
         "theoretical_delta_ppm": 2.0, "ppm_threshold": 10}
    ])
    scope = collect_scope_coverage(tmp_path)
    metric = _metric(scope, "annotation_of_ms2")
    assert metric["status"] == "unavailable" and metric["reason"] == "missing_namespace"


def test_zero_denominator_is_unavailable(tmp_path):
    _feature_views(tmp_path, U=[], M=[])
    _candidate_audit(tmp_path, [{"feature_id": "F1", "feature_namespace": "NS1"}])
    scope = collect_scope_coverage(tmp_path)
    metric = _metric(scope, "ms2_over_input")
    assert metric["status"] == "unavailable"
    assert metric["reason"] == "zero_denominator"


# ---------------------------------------------------------------------------
# AC-3：候选质量、双误差、未知、类别重叠
# ---------------------------------------------------------------------------
def test_theoretical_error_decides_and_library_rounding_stays_unverified(tmp_path):
    _candidate_audit(tmp_path, [
        {"feature_id": "F1", "feature_namespace": "NS1", "quality_status": "verified",
         "theoretical_delta_ppm": 2.0, "ppm_threshold": 10, "formula": "C6H12O6", "adduct": "[M+H]+"},
        {"feature_id": "F2", "library_delta_ppm": 8.5, "ppm_threshold": 10},
        {"feature_id": "F3", "theoretical_delta_ppm": 120.0, "ppm_threshold": 10},
        {"feature_id": "F4", "quality_status": "unknown"},
        # 库记录误差越界，但理论误差在阈值内：理论优先，不判冲突。
        {"feature_id": "F5", "library_delta_ppm": 100.0, "theoretical_delta_ppm": 2.0,
         "ppm_threshold": 10, "formula": "C7H6O2", "adduct": "[M-H]-"},
    ])
    quality = collect_candidate_quality_facts(tmp_path)
    counts = quality["counts"]
    assert counts["verified"] == 1
    assert counts["library_only_unverified"] == 1
    assert counts["theory_conflict"] == 1
    assert counts["unknown"] == 1
    assert counts["theoretical_consistent"] == 1
    # 仅库记录误差的候选不得因落回阈值而升级为确证。
    assert "F2" in quality["unknown_features"]
    assert "F1" not in quality["unknown_features"]
    section = "\n".join(format_candidate_quality_section(quality, zh=True))
    assert "库记录舍入不混同理论误差" in section
    assert "not_computed" in section


def test_category_overlap_is_explicit(tmp_path):
    _candidate_audit(tmp_path, [
        {"feature_id": "F1", "feature_namespace": "NS1", "chemical_class": "flavonoid"},
        {"feature_id": "F1", "feature_namespace": "NS1", "chemical_class": "phenolic"},
    ])
    quality = collect_candidate_quality_facts(tmp_path)
    assert quality["multi_candidate_features"] == 1
    assert quality["multi_class_features"] == 1
    section = "\n".join(format_candidate_quality_section(quality, zh=True))
    assert "类别重叠" in section


# ---------------------------------------------------------------------------
# AC-3/AC-4：hypothesis 不被剥夺、无源 fact 降级、虚构 FDR/确证被纠正
# ---------------------------------------------------------------------------
def test_unsourced_fact_downgraded_but_hypothesis_kept():
    parsed = {"claims": [
        {"statement": "匹配峰为 3", "type": "fact"},
        {"statement": "该代谢通路可解释组间差异", "type": "hypothesis"},
        {"statement": "匹配峰为 3", "type": "fact", "source_fact": "method.min_peaks"},
    ]}
    sources = {"method.min_peaks": 3}
    corrections = apply_claim_source_validation(parsed, sources)
    assert parsed["claims"][0]["type"] == "inference"
    assert parsed["claims"][0]["_downgraded"] == "unsourced_fact"
    assert parsed["claims"][1]["type"] == "hypothesis"
    assert "_downgraded" not in parsed["claims"][1]
    assert parsed["claims"][2]["type"] == "fact"
    assert [c["reason"] for c in corrections] == ["unsourced_fact"]


def test_fabricated_fdr_and_confirmation_are_corrected():
    parsed = {"claims": [
        {"statement": "注释 FDR 已通过 target-decoy 控制", "type": "fact",
         "source_fact": "method.min_peaks"},
        {"statement": "该化合物身份已确证", "type": "inference"},
    ]}
    corrections = apply_claim_source_validation(parsed, {"method.min_peaks": 3})
    reasons = {c["reason"] for c in corrections}
    assert "fdr_not_computed" in reasons
    assert "identity_not_confirmed" in reasons
    assert parsed["claims"][0]["type"] == "hypothesis"
    assert parsed["claims"][0]["_fdr_not_computed"] is True


def test_source_fact_index_exposes_program_numbers(tmp_path):
    _processing_audit(tmp_path, min_peaks=3)
    facts = collect_execution_method_facts(tmp_path, {"objective": "x"})
    index = build_source_fact_index(method_facts=facts,
                                    candidate_quality={"counts": {"verified": 2}})
    assert index["method.min_peaks"] == 3
    assert index["candidate.verified"] == 2


def test_generate_insights_validates_claims_with_mock_llm(tmp_path):
    from unittest.mock import MagicMock

    from agent_c.report_insights import generate_report_insights

    _processing_audit(tmp_path, min_peaks=3)
    # Current drafting contract requires a complete manuscript and explicit figure evidence.
    observation = "合成样本概览记录。"
    figure = {"figure_id": "Figure 1", "plot_type": "pca", "status": "copied_existing",
              "data_narrative": {"bullets": [observation]}}
    response = {
        "summary": observation, "key_findings": [observation],
        "figure_interpretations": [{"figure_id": "Figure 1", "what_it_shows": observation,
                                    "caveats": "仅用于内容合同测试。"}],
        "manuscript_sections": {
            "abstract": "核对合成样本概览记录。", "introduction": "未提供背景证据。",
            "methods": "依据提供的图件记录整理。",
            "results": [{"title": "样本概览", "text": observation, "figure_ids": ["Figure 1"],
                         "evidence_refs": ["figure:Figure 1/data_narrative"]}],
            "discussion": "记录仅用于内容合同测试。", "conclusion": "仅覆盖提供的记录。",
        },
        "analysis_role": "整理记录。", "scientific_value": "本例不评价科学准确性。",
        "application_value": "仅用于合同测试。", "limitations": ["仅提供合成图件。"],
        "next_steps": ["核验真实样本。"],
        "claims": [
            {"statement": "匹配峰为 7", "type": "fact"},
            {"statement": "该机制仍需验证", "type": "hypothesis"},
        ],
    }
    mock = MagicMock(model="fixture", last_response_metadata={})
    mock.think_complete.return_value = json.dumps(response, ensure_ascii=False)
    out = generate_report_insights(
        plan={"objective": "x"},
        inventory={"results_dir": str(tmp_path), "files": []},
        figures=[figure], llm_client=mock, use_literature=False,
    )
    assert "error" not in out, out
    claims = out["claims"]
    assert claims[0]["type"] == "inference"
    assert claims[1]["type"] == "hypothesis"
    assert "假设" in out["markdown"]


# ---------------------------------------------------------------------------
# AC-2 渲染：unavailable 明确，不出现假的 100%
# ---------------------------------------------------------------------------
def test_scope_section_marks_unavailable(tmp_path):
    scope = collect_scope_coverage(tmp_path)
    section = "\n".join(format_scope_coverage_section(scope, zh=True))
    assert "unavailable" in section
    assert "100%" not in section


# ---------------------------------------------------------------------------
# 修正回归：严格数值解析、T2 字段、多 producer、联表 namespace 边界
# ---------------------------------------------------------------------------
def test_parse_numeric_is_strict_not_regex():
    assert _to_number("1e-3") == pytest.approx(0.001)
    assert _to_number("-2.5") == -2.5
    assert _to_number("3") == 3.0
    assert _to_number("NaN") is None
    assert _to_number("inf") is None
    assert _to_number("Infinity") is None
    assert _to_number("data2") is None
    assert _to_number("10 ppm") is None
    assert _to_number(True) is None


def test_t2_mass_status_and_configured_ppm_fields(tmp_path):
    _candidate_audit(tmp_path, [
        {"feature_id": "F1", "mass_status": "theoretical_pass",
         "theoretical_delta_ppm": 2.0, "configured_ppm_tolerance": 10},
        {"feature_id": "F2", "mass_status": "theoretical_conflict",
         "theoretical_delta_ppm": 120.0, "configured_ppm_tolerance": 10},
        {"feature_id": "F3", "mass_status": "legacy", "library_delta_ppm": 8.5},
        {"feature_id": "F4", "mass_status": "unverified_chemistry"},
        # Theory error with no configured threshold must not be called a pass.
        {"feature_id": "F5", "mass_status": "theoretical_pass", "theoretical_delta_ppm": 2.0},
        {"feature_id": "F6", "mass_status": "metadata_conflict"},
    ])
    quality = collect_candidate_quality_facts(tmp_path)
    counts = quality["counts"]
    assert counts["theoretical_consistent"] == 1
    assert counts["theory_conflict"] == 1
    assert counts["legacy"] == 1
    assert counts["unverified"] == 1
    assert counts["threshold_unknown"] == 1
    assert counts["metadata_conflict"] == 1
    section = "\n".join(format_candidate_quality_section(quality, zh=True))
    assert "阈值未知（不可称通过）" in section


def test_theory_error_without_threshold_is_not_consistent(tmp_path):
    _candidate_audit(tmp_path, [
        {"feature_id": "F1", "mass_status": "theoretical_pass", "theoretical_delta_ppm": 1e-3},
    ])
    quality = collect_candidate_quality_facts(tmp_path)
    assert quality["counts"]["threshold_unknown"] == 1
    assert quality["counts"]["theoretical_consistent"] == 0


def test_multi_producer_threshold_is_ambiguous(tmp_path):
    (tmp_path / "toolA").mkdir()
    (tmp_path / "toolB").mkdir()
    _write_json(tmp_path / "toolA" / "method_audit.json",
                {"tool": "toolA", "parameters": {"min_peaks": 3}})
    _write_json(tmp_path / "toolB" / "method_audit.json",
                {"tool": "toolB", "parameters": {"min_peaks": 7}})
    facts = collect_execution_method_facts(tmp_path)
    item = facts["actual"]["min_peaks"]
    assert item["status"] == "ambiguous"
    assert item["value"] is None
    assert {entry["value"] for entry in item["by_source"]} == {3, 7}
    assert facts["actual_per_tool"]["toolA"]["min_peaks"] == 3
    assert facts["actual_per_tool"]["toolB"]["min_peaks"] == 7
    table = "\n".join(format_execution_method_table(facts, zh=True))
    assert "ambiguous" in table


def test_multiple_annotation_tools_use_own_threshold(tmp_path):
    pd.DataFrame([{"feature_id": "F1", "mass_status": "theoretical_pass",
                   "theoretical_delta_ppm": 50.0, "configured_ppm_tolerance": 10}]).to_csv(
        tmp_path / "toolA_candidate_audit.csv", index=False)
    pd.DataFrame([{"feature_id": "F1", "mass_status": "theoretical_pass",
                   "theoretical_delta_ppm": 50.0, "configured_ppm_tolerance": 100}]).to_csv(
        tmp_path / "toolB_candidate_audit.csv", index=False)
    quality = collect_candidate_quality_facts(tmp_path)
    # Each row is judged against its own configured threshold, never a first-seen one.
    assert quality["counts"]["theory_conflict"] == 1
    assert quality["counts"]["theoretical_consistent"] == 1


def _write_selection_and_annotation(tmp_path, selection_ns, annotation_ns):
    views = []
    if selection_ns:
        views.append({"kind": "vip_selected", "feature_namespace": selection_ns,
                      "path": "vip_selected_features.csv"})
    if views:
        _write_json(tmp_path / "_provenance" / "feature_views.json", {"feature_views": views})
    pd.DataFrame({"feature_id": ["F1"], "vip": [2.0]}).to_csv(
        tmp_path / "vip_selected_features.csv", index=False)
    pd.DataFrame({"feature_id": ["F1"], "match": ["Compound"], "ref_smiles": ["CC"]}).to_csv(
        tmp_path / "library_match_cosine_result.csv", index=False)
    audit = {"feature_id": "F1", "mass_status": "theoretical_pass",
             "theoretical_delta_ppm": 1.0, "configured_ppm_tolerance": 10}
    if annotation_ns:
        audit["feature_namespace"] = annotation_ns
    pd.DataFrame([audit]).to_csv(tmp_path / "library_match_cosine_candidate_audit.csv", index=False)


def test_annotated_join_blocked_on_cross_namespace(tmp_path):
    _write_selection_and_annotation(tmp_path, "NS1", "NS2")
    result = collect_annotation_intersections(tmp_path)
    assert result["table"] is None
    assert result["comparisons"] == []
    reasons = {item["reason"] for item in result["namespace_boundary"]}
    assert "namespace_mismatch" in reasons
    assert result["preview"] == []


def test_annotated_join_blocked_on_namespaced_legacy_mix(tmp_path):
    _write_selection_and_annotation(tmp_path, "NS1", None)
    result = collect_annotation_intersections(tmp_path)
    assert result["table"] is None
    reasons = {item["reason"] for item in result["namespace_boundary"]}
    assert "namespaced_legacy_mix" in reasons


def test_feature_view_namespace_inherited_from_parent(tmp_path):
    _write_json(tmp_path / "_provenance" / "feature_views.json", {"feature_views": [
        {"view_id": "full", "kind": "statistics_input", "feature_namespace": "NS1",
         "feature_ids": ["F1"]},
        {"view_id": "vip", "kind": "vip_selected", "parent_view_ids": ["full"],
         "feature_ids": ["F1"]},
    ]})
    scope = collect_scope_coverage(tmp_path)
    assert scope["namespaces"]["S_vip"] == "NS1"


def test_coverage_excludes_theoretical_conflict_candidate(tmp_path):
    _feature_views(tmp_path, U=["F1"], M=["F1"], S=["F1"])
    _candidate_audit(tmp_path, [
        {"feature_id": "F1", "feature_namespace": "NS1", "mass_status": "theoretical_conflict",
         "theoretical_delta_ppm": 120.0, "configured_ppm_tolerance": 10},
    ])
    scope = collect_scope_coverage(tmp_path)
    metric = _metric(scope, "selected_with_candidate.vip_only")
    assert metric["numerator"] == 0 and metric["denominator"] == 1


def test_unverified_label_is_never_read_as_verified_substring(tmp_path):
    _candidate_audit(tmp_path, [{"feature_id": "F1", "quality_status": "unverified",
                               "theoretical_delta_ppm": 2, "ppm_threshold": 10,
                               "formula": "C6H12O6", "adduct": "[M+H]+"}])
    counts = collect_candidate_quality_facts(tmp_path)["counts"]
    assert counts["verified"] == 0
    assert counts["theoretical_consistent"] == 1


def test_qc_execution_backend_and_invalid_output_are_actual_report_facts(tmp_path):
    _write_json(tmp_path / "batch_effect_correction_metnormalizer_backend_audit.json",
                {"tool": "batch_effect_correction_metnormalizer", "backend_used": "r_official",
                 "invalid_output_features": 2})
    _write_json(tmp_path / "batch_effect_correction_metnormalizer_qc_evaluation.json",
                {"backend": "python_sklearn_svr", "implementation_variant": "training_qc_predictors",
                 "overall": {"valid_coverage": .8}})
    actual = collect_execution_method_facts(tmp_path)["actual"]
    assert actual["qc_backend"]["value"] == "r_official"
    assert actual["qc_evaluation_backend"]["value"] == "training_qc_predictors"
    assert actual["qc_invalid_output_features"]["value"] == 2
    assert actual["qc_valid_coverage"]["value"] == .8


def test_collision_details_do_not_expand_report_model_request(tmp_path):
    from agent_c.report_insights import collect_report_context, _build_user_prompt

    findings = [{"geometry": "large diagnostic detail " * 200, "severity": "fail"} for _ in range(20000)]
    quality = {"pdf": "source.pdf", "collision": {"verdict": "FIX BEFORE DELIVERY", "fail_count": 20000,
               "detail": {"pdf": "source.pdf", "page_count": 1, "summary": {"fail": 20000}, "findings": findings}}}
    context = collect_report_context(plan={}, inventory={"results_dir": str(tmp_path)},
                                     figures=[{"figure_id": "large", "quality": quality}], use_literature=False)
    prompt = _build_user_prompt(context, zh=True)
    assert len(prompt.encode("utf-8")) < 100000
    fact = context["figures"][0]["quality"]["collision"]
    assert fact["fail_count"] == 20000
    assert fact["verdict"] == "FIX BEFORE DELIVERY"
    assert fact["findings_count"] == 20000
    assert quality["collision"]["detail"]["findings"] is findings


def test_candidate_chemistry_is_not_shared_between_same_feature_candidates(tmp_path):
    from agent_c.report_insights import _per_feature_candidate_quality

    annotation = tmp_path / "library_match_cosine_result.csv"
    pd.DataFrame({"feature_id": ["F1"], "ref_id": ["good"]}).to_csv(annotation, index=False)
    _candidate_audit(tmp_path, [
        {"feature_id": "F1", "ref_id": "good", "mass_status": "theoretical_pass",
         "theoretical_delta_ppm": 2, "configured_ppm_tolerance": 10},
        {"feature_id": "F1", "ref_id": "bad", "mass_status": "theoretical_conflict",
         "theoretical_delta_ppm": 120, "configured_ppm_tolerance": 10},
    ])
    quality = _per_feature_candidate_quality(annotation, tmp_path).set_index("ref_id")
    assert quality.loc["good", "candidate_quality_status"] == "theoretical_consistent"
    assert quality.loc["good", "candidate_theoretical_delta_ppm"] == 2
    assert quality.loc["bad", "candidate_quality_status"] == "conflict"
    assert quality.loc["bad", "candidate_theoretical_delta_ppm"] == 120
    assert not quality["candidate_confirmed"].any()
