"""Actual figure cohorts and display limits, independent of fitted R models."""
from copy import deepcopy
import hashlib
import json
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
import pytest

from src.plot_contract import (pca_requested_scope, pca_sample_scope_errors,
    normalize_visualization_method_identities)
from plan.figure_requirements import validate_figure_dependencies
from agent_c.plan_parser import parse_plan
from agent_c.plotting.plot_renderer import load_scores_and_groups, load_vip_display_frame
from agent_c.plotting.plot_theme import normalize_plot_config, vip_display_top_n
from agent_c.plotting.semantic_plot_renderer import build_vegalite_spec


def pca_plan(scope="sample", description="展示所有样本（含QC）的PCA分布"):
    return {"goal": "PCA with quality controls", "steps": [{"step_number": 1,
        "stage": "statistical_analysis", "description": "real PCA and OPLS",
        "tools": ["statistical_analysis_simca"], "input_filename": "features", "output_filename": "stats",
        "tool_parameters": {"statistical_analysis_simca": {"model_type": "oplsda", "pca_sample_scope": scope}}}],
        "visualizations": [{"name": "PCA", "chart_type": "pca", "source_step": 1,
                             "description": description}]}


@pytest.mark.parametrize("text,scope", [
    ("展示所有样本（含QC）", "sample_qc"), ("PCA including QC", "sample_qc"),
    ("包括 QC 的PCA", "sample_qc"), ("不含QC", "sample"), ("不包含QC", "sample"),
    ("PCA excluding QC", "sample"), ("PCA without QC", "sample"),
    ("PCA not including QC", "sample"), ("PCA不要求含QC", None),
    ("PCA do not include QC", "sample"), ("PCA not include QC", "sample"),
    ("PCA未包含QC", "sample"),
    ("仅QC样本", "qc_only"), ("QC-only PCA", "qc_only"), ("only QC samples", "qc_only"),
    ("PCA质量评估", None), ("QC may be used", None), ("包含QC；另一面板排除QC", None),
    ("不仅QC", None), ("不能仅QC", None), ("not only QC", None),
    ("不折叠为仅QC", None), ("不排除QC", None),
    ("不伪造QC-only", None), ("不编造仅QC", None),
    ("不是只显示QC", None), ("not a QC-only plot", None),
    ("do not fabricate QC-only", None), ("无须生成QC-only", None),
    ("不包含空白，仅QC", "qc_only"), ("不包含空白仅QC", "qc_only"),
    ("不同等级非挥发性代谢物QC-only PCA", "qc_only"),
])
def test_only_unambiguous_qc_intent_is_extracted(text, scope):
    assert pca_requested_scope({"description": text})["scope"] == scope


@pytest.mark.parametrize('text', [
    '使用sample_qc范围（生物样本+QC，不折叠为仅QC）',
    '包含QC，不限制为仅QC',
    '包含QC，不排除QC',
    '生物样本与QC同图。不伪造QC-only，不改变监督模型身份',
    '包含QC；do not fabricate a QC-only plot',
])
def test_negated_cohort_restriction_does_not_contradict_sample_qc(text):
    item = {'description': text, 'plot_config_hint': {'pca_sample_scope': 'sample_qc'}}
    assert pca_requested_scope(item) == {'scope': 'sample_qc', 'source': 'structured'}
    with pytest.raises(ValueError, match='contradicts explicit figure'):
        pca_requested_scope({'description': '仅QC', 'plot_config_hint': {'pca_sample_scope': 'sample_qc'}})


def test_planner_and_c_reject_scope_mismatch_without_rewriting():
    bad = pca_plan()
    before = deepcopy(bad)
    assert pca_sample_scope_errors(bad)
    assert any(issue["type"] == "pca_sample_scope" for issue in validate_figure_dependencies(bad))
    with pytest.raises(ValueError, match="PCA figure requires sample scope"):
        parse_plan(bad)
    assert bad == before
    assert pca_sample_scope_errors({**bad, "visualizations": ["legacy PCA", *bad["visualizations"]]})
    good = pca_plan("sample_qc")
    assert not pca_sample_scope_errors(good)
    parsed = parse_plan(good)
    assert parsed["required_visualization"][0]["plot_config_hint"]["pca_sample_scope"] == "sample_qc"
    assert pca_sample_scope_errors(pca_plan("sample_qc", "仅QC样本的PCA"))
    structured = {"plot_config_hint": {"pca_sample_scope": "sample"}, "description": "PCA overview"}
    assert pca_requested_scope(structured) == {"scope": "sample", "source": "structured"}
    with pytest.raises(ValueError, match="contradicts explicit figure"):
        pca_requested_scope({**structured, "description": "PCA含QC"})
    with pytest.raises(ValueError, match="unsupported"):
        pca_requested_scope({"pca_sample_scope": "made_up"})
    # HCA may consume PCA scores then exclude controls; it is not a PCA view.
    hca = pca_plan("sample_qc", "HCA不含QC")
    hca["visualizations"][0].update(name="HCA", chart_type="hca_dendrogram",
                                    plot_config_hint={"source_file": "pca_scores.csv"})
    assert not pca_sample_scope_errors(hca)


def score_data(tmp_path, *, include_qc=False, role_column=True, group_named_qc=False):
    samples = ["S1", "S2"] + (["Q1"] if include_qc else [])
    roles = ["sample", "sample"] + (["qc"] if include_qc else [])
    meta = pd.DataFrame({"Sample": ["S1", "S2", "Q1"], "Group": ["QC" if group_named_qc else "A", "B", "pool"]})
    if role_column:
        meta["SampleType"] = ["sample", "sample", "qc"]
    metadata = tmp_path / "metadata.csv"
    meta.to_csv(metadata, index=False)
    frame = pd.DataFrame({"Sample": samples, "PC1": range(len(samples)),
                          "PC2": range(2, len(samples) + 2), "Group": ["A", "B"] + (["pool"] if include_qc else [])})
    if role_column:
        frame["Role"] = roles
    path = tmp_path / "pca_scores.csv"
    frame.to_csv(path, index=False)
    return path, metadata


def test_actual_score_rows_required_in_all_loader_consumers(tmp_path):
    path, metadata = score_data(tmp_path)
    before = (path.read_bytes(), metadata.read_bytes())
    config = {"title": "PCA including QC"}
    with pytest.raises(ValueError, match="actual score-row roles"):
        load_scores_and_groups(path, metadata, plot_config=config)
    with pytest.raises(ValueError, match="actual score-row roles"):
        build_vegalite_spec(plot_type="pca", data_dir=tmp_path, metadata_csv=metadata, plot_config=config)
    assert (path.read_bytes(), metadata.read_bytes()) == before
    path, metadata = score_data(tmp_path, include_qc=True)
    spec = build_vegalite_spec(plot_type="pca", data_dir=tmp_path, metadata_csv=metadata, plot_config=config)
    assert len(spec["data"]["values"]) == 3
    with pytest.raises(ValueError, match="actual score-row roles"):
        load_scores_and_groups(path, metadata, plot_config={"pca_sample_scope": "qc_only"})


def test_roles_missing_or_group_named_qc_are_not_fabricated(tmp_path):
    path, metadata = score_data(tmp_path, role_column=False)
    # Legacy unspecified cohort stays supported; an explicit QC claim needs evidence.
    assert load_scores_and_groups(path, metadata)[0].shape == (2, 2)
    with pytest.raises(ValueError, match="unknown"):
        load_scores_and_groups(path, metadata, plot_config={"pca_sample_scope": "sample_qc"})
    path, metadata = score_data(tmp_path, group_named_qc=True)
    assert load_scores_and_groups(path, metadata, plot_config={"pca_sample_scope": "sample"})[0].shape == (2, 2)
    with pytest.raises(ValueError, match="actual score-row roles"):
        load_scores_and_groups(path, metadata, plot_config={"pca_sample_scope": "sample_qc"})
    # Explicit metadata/embedded disagreements must not be resolved by guessing.
    frame = pd.read_csv(path)
    frame.loc[0, "Role"] = "qc"
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="contradicts metadata"):
        load_scores_and_groups(path, metadata, plot_config={"pca_sample_scope": "sample"})


def vip_data(tmp_path):
    path = tmp_path / "vip_scores.csv"
    pd.DataFrame({"Feature": [f"f{i:02}" for i in range(40)],
                  "VIP": np.linspace(.1, 2.5, 40)}).sample(frac=1, random_state=13).to_csv(path, index=False)
    return path


def test_vip_top20_actual_vega_svg_and_matplotlib_marks(tmp_path, monkeypatch):
    from agent_c.plotting.render_png import _render_vip_bar_png
    import matplotlib.axes
    import vl_convert as vlc
    path = vip_data(tmp_path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    config = normalize_plot_config({"display_top_n": 20}, plot_type="vip_bar")
    spec = build_vegalite_spec(plot_type="vip_bar", data_dir=tmp_path, metadata_csv=None, plot_config=config)
    values = spec["data"]["values"]
    assert len(values) == 20
    assert [x["vip"] for x in values] == sorted([x["vip"] for x in values], reverse=True)
    expected = pd.read_csv(path).sort_values("VIP", ascending=False).head(20).Feature.tolist()
    assert [x["feature"] for x in values] == expected
    svg = ET.fromstring(vlc.vegalite_to_svg(spec))
    bars = [x for x in svg.iter() if x.attrib.get("role") == "graphics-symbol" and x.attrib.get("aria-label", "").startswith("VIP:")]
    assert len(bars) == 20
    observed = []
    original = matplotlib.axes.Axes.barh
    def barh(self, y, width, *args, **kwargs):
        observed.append((list(y), list(width)))
        return original(self, y, width, *args, **kwargs)
    monkeypatch.setattr(matplotlib.axes.Axes, "barh", barh)
    _render_vip_bar_png(tmp_path, config, tmp_path / "vip.png")
    assert len(observed[0][0]) == 20 and observed[0][0] == expected[::-1]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


@pytest.mark.parametrize("value", [0, -1, True, False, 1.5, "20", None])
def test_invalid_vip_display_count_is_rejected_instead_of_ignored(tmp_path, value):
    vip_data(tmp_path)
    raw = {"display_top_n": value}
    with pytest.raises(ValueError, match="positive integer"):
        normalize_plot_config(raw, plot_type="vip_bar")
    with pytest.raises(ValueError, match="positive integer"):
        load_vip_display_frame(tmp_path, raw)
    with pytest.raises(ValueError, match="positive integer"):
        normalize_plot_config({"marks": {"top_n": value}}, plot_type="vip_bar")


def test_vip_legacy_default_alias_and_small_display_preserve_selection(tmp_path):
    path = vip_data(tmp_path)
    assert vip_display_top_n({}) == 30
    assert len(load_vip_display_frame(tmp_path, {})) == 30
    assert len(load_vip_display_frame(tmp_path, {"marks": {"top_n": 20}})) == 20
    assert len(load_vip_display_frame(tmp_path, {"display_top_n": 1})) == 1
    assert len(pd.read_csv(path)) == 40
    # A display ranking does not imply or apply a VIP>1 selection.
    assert (load_vip_display_frame(tmp_path, {})["VIP"] <= 1).any()
    with pytest.raises(ValueError, match="conflicts"):
        load_vip_display_frame(tmp_path, {"display_top_n": 20, "marks": {"top_n": 30}})
