"""Current producer identities bind figures and saved statistical selection facts."""
import json
from pathlib import Path

import pandas as pd
import pytest

from agent_c.figure_pipeline import match_figures
from agent_c.figure_data_narrative import enrich_figures_data_narrative
from agent_c.report_insights import (
    apply_statistical_selection_fallback, collect_method_assessment, format_method_assessment,
)


def fixture(tmp_path):
    records, candidates = [], []
    for step in (1, 3):
        directory = tmp_path / str(step)
        directory.mkdir()
        (directory / "pca_scores.csv").write_text(f"Sample,PC1\nS1,{step}\n")
        records.append({"logical_name": f"stats{step}", "producer_stage": f"statistical_analysis:{step}:SIMCA",
                        "output_dir": str(directory)})
        candidates.append({"plot_type": "pca", "data_dir": str(directory), "data_files": ["pca_scores.csv"]})
    return {"artifact_manifest": {"artifacts": records}, "plottable": candidates}


def plan(step=0, artifact=None):
    return {"required_visualization": [{"figure_id": "A", "plot_type": "pca", "source_step": step,
        "plot_config_hint": {"source_artifact": artifact} if artifact else {}}]}


@pytest.mark.parametrize("step", [1, 3])
def test_same_tool_producers_bind_exact_step(tmp_path, step):
    inventory = fixture(tmp_path)
    job = match_figures(plan(step), inventory)[0]
    assert job["status"] == "ready"
    assert Path(job["data_dir"]) == tmp_path / str(step)


def test_alias_and_symlink_are_one_physical_producer(tmp_path):
    inventory = fixture(tmp_path)
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path / "3", target_is_directory=True)
    record = dict(inventory["artifact_manifest"]["artifacts"][1], logical_name="alias", output_dir=str(alias))
    inventory["artifact_manifest"]["artifacts"].append(record)
    inventory["plottable"].append(dict(inventory["plottable"][1], data_dir=str(alias)))
    assert match_figures(plan(3, "alias"), inventory)[0]["status"] == "ready"


@pytest.mark.parametrize("step,artifact", [(2, None), (3, "stats1"), (1, "missing")])
def test_explicit_conflicting_or_unknown_identity_fails_closed(tmp_path, step, artifact):
    inventory = fixture(tmp_path)
    inventory["plottable"] = inventory["plottable"][:1]
    assert match_figures(plan(step, artifact), inventory)[0]["status"] == "missing_data"


def test_no_source_unique_legacy_behavior(tmp_path):
    inventory = fixture(tmp_path)
    inventory["plottable"] = inventory["plottable"][:1]
    assert match_figures(plan(), inventory)[0]["status"] == "ready"


def test_prepared_view_cannot_override_conflicting_identity(tmp_path):
    inventory = fixture(tmp_path)
    prepared = tmp_path / "prepared"
    prepared.mkdir()
    (prepared / "data_audit.json").write_text(json.dumps({"input": str(tmp_path / "1/pca_scores.csv")}))
    inventory["plottable"].append({"figure_id": "A", "plot_type": "pca", "data_dir": str(prepared), "data_files": []})
    assert match_figures(plan(3, "stats1"), inventory)[0]["status"] == "missing_data"
    job = match_figures(plan(1, "stats1"), inventory)[0]
    assert job["status"] == "ready" and Path(job["data_dir"]) == prepared


def test_missing_figure_does_not_borrow_other_producer_narrative(tmp_path):
    pd.DataFrame({"Sample": ["S1"], "PC1": [1]}).to_csv(tmp_path / "pca_scores.csv", index=False)
    figures = [{"plot_type": "pca", "status": "missing_data", "source_step": 2}]
    enrich_figures_data_narrative(figures, results_dir=tmp_path)
    assert figures[0]["data_narrative"]["stats"] == {}


def test_joint_heatmap_narrative_uses_saved_transform(tmp_path):
    pd.DataFrame({"feature_id": ["A"], "S1": [2.], "S2": [3.]}).to_csv(
        tmp_path / "heatmap_differential_matrix.csv", index=False)
    (tmp_path / "method_audit.json").write_text(json.dumps({"transform_method": "log10"}))
    figures = [{"plot_type": "heatmap_vip", "status": "rendered", "data_dir": str(tmp_path),
                "plot_config_hint": {"source_file": "heatmap_differential_matrix.csv"}}]
    enrich_figures_data_narrative(figures, results_dir=tmp_path)
    narrative = figures[0]["data_narrative"]
    assert narrative["stats"]["selection"] == "joint"
    assert "log10(x)" in " ".join(narrative["bullets"])
    assert "log2(x+1)" not in " ".join(narrative["bullets"])


def _selection(tmp_path):
    directory = tmp_path / "model"
    directory.mkdir()
    pd.DataFrame({"feature_id": ["A", "B", "C"]}).to_csv(directory / "vip_selected_features.csv", index=False)
    pd.DataFrame({"feature_id": ["A", "B"]}).to_csv(directory / "statistical_analysis_simca_differential.csv", index=False)
    (directory / "method_audit.json").write_text(json.dumps({
        "counts": {"n_vip_only": 3, "n_selected": 2},
        "differential_statistics": {"use_fdr": True, "padj_threshold": .05, "vip_threshold": 1,
            "vip_operator": ">=", "use_fc_threshold": True, "log2fc_threshold": .58,
            "effect_label": "difference of transformed means"}}))
    return collect_method_assessment({}, tmp_path)


def test_saved_vip_only_and_joint_sets_are_separate_report_facts(tmp_path):
    assessment = _selection(tmp_path)
    facts = assessment["statistical_selections"]
    assert facts[0]["status"] == "observed"
    parsed = {"summary": "按VIP与BH-FDR联合筛选3个差异特征。", "scientific_value": "3个差异特征提示机制。",
              "key_findings": ["VIP-only集合有3个特征。", "最终联合筛选2个特征。"]}
    corrections = apply_statistical_selection_fallback(parsed, facts)
    assert len(corrections) == 3
    assert "最终联合集合 2" in parsed["summary"] and "VIP-only 集合 3" in parsed["summary"]
    assert "abs(difference of transformed means) >= 0.58" in parsed["summary"]
    assert parsed["key_findings"][0] == "VIP-only集合有3个特征。"
    rendered = format_method_assessment(assessment)
    assert "来源 `model/method_audit.json`" in rendered and "最终联合集合 2" in rendered


def test_mismatched_saved_count_stays_unverified_not_reselected(tmp_path):
    assessment = _selection(tmp_path)
    pd.DataFrame({"feature_id": ["A"]}).to_csv(tmp_path / "model/statistical_analysis_simca_differential.csv", index=False)
    assessment = collect_method_assessment({}, tmp_path)
    assert assessment["statistical_selections"][0]["status"] == "unverified"
    parsed = {"summary": "3个差异特征"}
    assert apply_statistical_selection_fallback(parsed, assessment["statistical_selections"])
    assert "unknown" in parsed["summary"]


def test_report_generation_applies_selection_guard_without_an_api(tmp_path):
    from agent_c.report_insights import generate_report_insights
    _selection(tmp_path)

    class Client:
        def think_complete(self, *args, **kwargs):
            return json.dumps({"summary": "联合筛选得到3个差异特征。", "key_findings": ["VIP-only有3个特征。"]})

    result = generate_report_insights(plan={}, inventory={"results_dir": str(tmp_path)}, figures=[],
                                     use_literature=False, llm_client=Client())
    assert "error" not in result
    assert "最终联合集合 2" in result["summary"]
    assert "abs(difference of transformed means) >= 0.58" in result["markdown"]
    assert result["statistical_selection_corrections"]
