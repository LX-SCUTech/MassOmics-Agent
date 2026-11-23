"""Explicit heatmap science must reach the values and the actual renderer."""
import json

import numpy as np
import pandas as pd
import pytest

from agent_c.figure_pipeline import render_jobs
from agent_c.plotting.plot_theme import normalize_plot_config, merge_plot_config
from agent_c.scientific_plot_data import ViewError, prepare_generic_heatmap_view


def fixture(root):
    ids = ["001", "002", "003", "004"]
    values = pd.DataFrame(np.arange(16).reshape(4, 4) + 1., index=ids,
                          columns=["a", "b", "c", "d"])
    values.index.name = "feature_id"
    values.to_csv(root / "statistical_input_features.csv")
    pd.DataFrame({"feature_id": ids, "VIP": [2., 4., 3., 1.]}).to_csv(
        root / "vip_selected_features.csv", index=False)
    pd.DataFrame({"feature_id": ids[:2], "VIP": [2., 4.]}).to_csv(
        root / "statistical_analysis_simca_differential.csv", index=False)
    pd.DataFrame({"Sample": list("abcd"), "Group": ["A", "B", "A", "B"],
                  "SampleType": ["sample"] * 4}).to_csv(root / "metadata.csv", index=False)
    return values


def test_theme_preserves_explicit_science():
    hint = {"selection": "joint", "row_scale": "zscore", "transform": "none",
            "cluster_rows": False, "group_samples": True, "display_top_n": 2}
    config = normalize_plot_config(hint, plot_type="heatmap_vip")
    assert {k: config[k] for k in hint} == hint
    assert {k: merge_plot_config({}, hint)[k] for k in hint} == hint


def test_joint_view_zscores_exact_source_without_log(tmp_path):
    raw = fixture(tmp_path)
    prepare_generic_heatmap_view({"plot_config_hint": {"selection": "joint", "row_scale": "zscore"}},
                                 tmp_path, tmp_path / "view", tmp_path / "metadata.csv")
    actual = pd.read_csv(tmp_path / "view/annotated_abundance.csv", index_col=0,
                         dtype={"feature_id": str})
    expected = raw.iloc[:2].sub(raw.iloc[:2].mean(axis=1), axis=0).div(
        raw.iloc[:2].std(axis=1, ddof=0), axis=0)
    pd.testing.assert_frame_equal(actual, expected)
    audit = json.loads((tmp_path / "view/data_audit.json").read_text())
    assert audit["selection"] == "joint"
    assert audit["transform"] == "none"
    assert audit["row_scale"] == "zscore"


@pytest.mark.parametrize("transform", ["log2p1", "log10"])
def test_omitted_transform_preserves_actual_producer_scale_once(tmp_path, transform):
    raw = fixture(tmp_path)
    (tmp_path / "method_audit.json").write_text(json.dumps({"transform_method": transform}))
    prepare_generic_heatmap_view({"plot_config_hint": {"selection": "vip_only"}},
                                 tmp_path, tmp_path / "view", tmp_path / "metadata.csv")
    actual = pd.read_csv(tmp_path / "view/annotated_abundance.csv", index_col=0,
                         dtype={"feature_id": str})
    expected = np.log2(raw + 1) if transform == "log2p1" else np.log10(raw)
    pd.testing.assert_frame_equal(actual, expected)
    audit = json.loads((tmp_path / "view/data_audit.json").read_text())
    assert audit["transform"] == transform
    assert audit["transform_source"] == "producer_method_audit"
    assert audit["default_origin"] == "producer"


def test_log10_nonpositive_is_rejected_without_pseudocount(tmp_path):
    raw = fixture(tmp_path)
    raw.iloc[0, 0] = 0
    raw.to_csv(tmp_path / "statistical_input_features.csv")
    with pytest.raises(ViewError, match="log10"):
        prepare_generic_heatmap_view({"plot_config_hint": {"transform": "log10"}},
                                     tmp_path, tmp_path / "view", tmp_path / "metadata.csv")


def test_explicit_differential_source_implies_joint_unless_selection_conflicts(tmp_path):
    fixture(tmp_path)
    result = prepare_generic_heatmap_view({"plot_config_hint": {
        "source_file": "heatmap_differential_matrix.csv", "row_scale": "zscore"}},
        tmp_path, tmp_path / "view", tmp_path / "metadata.csv")
    assert result["audit"]["selection"] == "joint"
    assert result["audit"]["features"] == 2


@pytest.mark.parametrize("hint", [{"selection": "unknown"}, {"row_scale": "unknown"},
                                   {"cluster_columns": True}, {"group_samples": "false"},
                                   {"display_top_n": 2.5}, {"display_top_n": True},
                                   {"page_size": 0},
                                   {"selection": "joint", "source_file": "heatmap_top_vip_matrix.csv"}])
def test_unsupported_explicit_contract_rejected(tmp_path, hint):
    fixture(tmp_path)
    with pytest.raises(ViewError):
        prepare_generic_heatmap_view({"plot_config_hint": hint}, tmp_path, tmp_path / "view",
                                     tmp_path / "metadata.csv")


def test_small_explicit_heatmap_honors_topn_values_and_group_order(tmp_path):
    raw = fixture(tmp_path)
    job = {"figure_id": "H", "plot_type": "heatmap_vip", "data_dir": str(tmp_path),
           "status": "ready", "title": "VIP features", "plot_config_hint": {
               "selection": "vip_only", "display_top_n": 2, "row_label": "feature_id",
               "cluster_rows": False}}
    item = render_jobs([job], output_dir=tmp_path / "out", metadata_csv=tmp_path / "metadata.csv",
                       use_literature=False)[0]
    assert item["status"] == "rendered", item.get("missing_reason")
    semantic = item["semantic_audit"]["semantic_audit"]
    assert semantic["pagination"]["total_selected_rows"] == 4
    assert semantic["row_order"] == ["002", "003"]
    assert semantic["sample_order"] == ["a", "c", "b", "d"]
    assert semantic["column_ordering"] == "group"
    assert semantic["row_clustering"]["applied"] is False
    assert semantic["data_audit"]["transform"] == "none"
    assert semantic["data_audit"]["row_scale"] == "none"
    actual = pd.read_csv(tmp_path / "out/figures/data_views/H/annotated_abundance.csv",
                         index_col=0, dtype={"feature_id": str})
    pd.testing.assert_frame_equal(actual, raw)
    assert item["quality"]["collision"]["fail_count"] == 0
    from agent_c.figure_data_narrative import enrich_figures_data_narrative
    enrich_figures_data_narrative([item], results_dir=tmp_path, metadata_csv=tmp_path / "metadata.csv")
    assert item["data_narrative"]["stats"]["selection"] == "vip_only"
    assert item["data_narrative"]["stats"]["n_selected"] == 4
