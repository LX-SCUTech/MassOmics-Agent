"""Heatmap requests retain scientific selection and display identity through A to C."""
import copy

import numpy as np
import pandas as pd
import pytest

from agent_c.figure_pipeline import render_jobs
from agent_c.plan_adapter import normalize_massomics_plan
from agent_c.scientific_plot_data import ViewError, prepare_generic_heatmap_view
from plan.schema import PlanDocument
from src.plot_contract import compile_registered_plot_specs


# The heatmap provenance is a real PLS-DA producer; identity comes from the
# registered catalog tool and its nested `parameters`, not from SIMCA model_type.
HEATMAP_TOOL = "statistics_supervised_pls_da"


def plan(requests):
    return {"goal": "compare groups", "steps": [{
        "step_number": 2, "stage": "statistical_analysis", "description": "statistics",
        "tools": [HEATMAP_TOOL],
        "input_filename": "matrix", "output_filename": "statistics",
        "tool_parameters": {
            HEATMAP_TOOL: {"parameters": {"ortho_components": 0}},
        },
    }], "visualizations": requests}


def heatmap(hint=None, **updates):
    return {"name": "Differential feature heatmap", "chart_type": "heatmap_vip",
            "source_step": 2, "description": "差异特征热图", "plot_config_hint": hint or {},
            **updates}


def compile_adapt(requests):
    compiled = compile_registered_plot_specs(plan(requests))
    serialized = PlanDocument(**compiled).model_dump()
    canonical = normalize_massomics_plan(serialized)
    return compiled, serialized, [f for f in canonical["required_visualization"]
                                  if f["plot_type"] == "heatmap_vip"]


def test_explicit_vip_selection_wins_over_differential_prose_and_reference_panel():
    compiled, serialized, figures = compile_adapt([heatmap({"selection": "vip_only"},
        reference_panel="heatmap_differential_matrix.csv")])
    spec = next(s for s in compiled["plot_specs"] if s["chart_type"] == "heatmap")
    assert spec["plot_id"] == "step_2_plsda_heatmap"
    assert spec["source_step"] == 2 and spec["source_artifact"] == "statistics"
    assert spec["source_file"] == "heatmap_top_vip_matrix.csv"
    assert serialized["plot_specs"][0]["plot_config_hint"]["selection"] == "vip_only"
    assert len(figures) == 1
    assert figures[0]["plot_config_hint"]["source_file"] == "heatmap_top_vip_matrix.csv"
    assert figures[0]["plot_config_hint"]["selection"] == "vip_only"


def test_same_producer_distinct_selections_and_display_controls_survive_roundtrip():
    hints = [{"selection": "vip_only", "row_scale": "none", "display_top_n": 2},
             {"selection": "joint", "row_scale": "zscore", "display_top_n": 1},
             {"selection": "vip_only", "row_scale": "zscore", "display_top_n": 1}]
    _, serialized, figures = compile_adapt([heatmap(hint) for hint in hints])
    assert len(figures) == 3
    assert len({s["plot_id"] for s in serialized["plot_specs"]}) == 3
    assert len({s["output_file"] for s in serialized["plot_specs"]}) == 3
    assert [s["plot_config_hint"] for s in serialized["plot_specs"]] == hints
    assert [{k: f["plot_config_hint"][k] for k in hint} for f, hint in zip(figures, hints)] == hints
    assert [f["plot_config_hint"]["source_file"] for f in figures] == [
        "heatmap_top_vip_matrix.csv", "heatmap_differential_matrix.csv", "heatmap_top_vip_matrix.csv"]


def test_requirements_do_not_overwrite_same_producer_different_heatmap():
    data = plan([heatmap({"selection": "vip_only", "row_scale": "none"})])
    data["figure_requirements"] = [heatmap({"selection": "joint", "row_scale": "zscore"})]
    compiled = PlanDocument(**compile_registered_plot_specs(data)).model_dump()
    figures = [f for f in normalize_massomics_plan(compiled)["required_visualization"]
               if f["plot_type"] == "heatmap_vip"]
    assert len(figures) == 2
    assert [(f["plot_config_hint"]["selection"], f["plot_config_hint"]["row_scale"])
            for f in figures] == [("vip_only", "none"), ("joint", "zscore")]


def test_no_hint_keeps_single_legacy_differential_source():
    _, serialized, figures = compile_adapt([heatmap()])
    assert serialized["plot_specs"][0]["source_file"] == "heatmap_differential_matrix.csv"
    assert len(figures) == 1
    assert "selection" not in figures[0]["plot_config_hint"]


def test_explicit_source_selection_conflict_is_not_repaired_or_hidden(tmp_path):
    hint = {"selection": "vip_only", "source_file": "heatmap_differential_matrix.csv"}
    _, _, figures = compile_adapt([heatmap(copy.deepcopy(hint))])
    assert len(figures) == 1
    assert {k: figures[0]["plot_config_hint"][k] for k in hint} == hint
    with pytest.raises(ViewError, match="contradicts explicit selection"):
        prepare_generic_heatmap_view(figures[0], tmp_path, tmp_path / "view")


def test_two_compiled_views_render_their_own_selection_and_scale(tmp_path):
    raw = pd.DataFrame(np.arange(16).reshape(4, 4) + 1.,
                       index=["f1", "f2", "f3", "f4"], columns=["s1", "s2", "s3", "s4"])
    raw.index.name = "feature_id"
    raw.to_csv(tmp_path / "statistical_input_features.csv")
    pd.DataFrame({"feature_id": raw.index, "VIP": [2., 3., 2., 4.]}).to_csv(
        tmp_path / "vip_selected_features.csv", index=False)
    # Historical B output filename consumed by the heatmap renderer; kept as-is
    # because the data contract, not the producer name, defines the artifact.
    pd.DataFrame({"feature_id": raw.index[:2], "VIP": [2., 3.]}).to_csv(
        tmp_path / "statistical_analysis_simca_differential.csv", index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": raw.columns, "Group": ["A", "B", "A", "B"],
                  "SampleType": ["sample"] * 4}).to_csv(metadata, index=False)
    hints = [{"selection": "vip_only", "row_scale": "none", "cluster_rows": False},
             {"selection": "joint", "row_scale": "zscore", "cluster_rows": False}]
    _, _, figures = compile_adapt([heatmap(hint) for hint in hints])
    rendered = render_jobs([{**f, "status": "ready", "data_dir": str(tmp_path)} for f in figures],
                           output_dir=tmp_path / "out", metadata_csv=metadata,
                           use_literature=False, use_existing_when_available=False)
    assert len(rendered) == 2
    expected = [raw, raw.iloc[:2].sub(raw.iloc[:2].mean(axis=1), axis=0).div(
        raw.iloc[:2].std(axis=1, ddof=0), axis=0)]
    for figure, hint, values in zip(rendered, hints, expected):
        assert figure["status"] == "rendered", figure.get("missing_reason")
        audit = figure["semantic_audit"]["semantic_audit"]["data_audit"]
        assert audit["selection"] == hint["selection"]
        assert audit["row_scale"] == hint["row_scale"]
        actual = pd.read_csv(figure["adapter_audit"]["view_dir"] + "/annotated_abundance.csv", index_col=0)
        pd.testing.assert_frame_equal(actual.sort_index(axis=1), values.sort_index(axis=1))
        assert figure["quality"]["collision"]["fail_count"] == 0
        assert figure["quality"]["collision"]["warn_count"] == 0
