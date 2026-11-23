"""One-dimensional fitted models must never become duplicated-axis 2D plots."""
import numpy as np
import pandas as pd
import pytest

from agent_c.figure_pipeline import render_jobs
from agent_c.plotting.plot_renderer import build_echarts_option, score_component_indices
from agent_c.plotting.plot_theme import normalize_plot_config
from agent_c.plotting.semantic_plot_renderer import build_vegalite_spec


@pytest.mark.parametrize("kind,axis", [("pca", "PC1"), ("plsda", "comp1")])
def test_single_real_component_is_explicitly_not_applicable(tmp_path, kind, axis):
    pd.DataFrame({"Sample": ["s1", "s2", "s3"], axis: [1., 2., 3.]}).to_csv(
        tmp_path / f"{kind}_scores.csv", index=False)
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\ns1,A\ns2,A\ns3,B\n")
    figure = render_jobs([{"figure_id": "one", "plot_type": kind, "status": "ready",
                          "data_dir": str(tmp_path)}], output_dir=tmp_path / "out",
                         metadata_csv=metadata, use_existing_when_available=False,
                         use_literature=False)[0]
    assert figure["status"] == "not_applicable"
    assert figure["semantic_audit"]["n_score_components"] == 1
    assert "未重复第一轴" in figure["missing_reason"]
    assert not figure.get("png")
    from agent_c.figure_checklist import checklist_from_jobs, is_observed_score_inapplicable
    assert is_observed_score_inapplicable(figure)
    checklist = checklist_from_jobs([figure])
    assert checklist["n_missing"] == 0
    assert checklist["n_not_applicable"] == 1
    config = normalize_plot_config({}, plot_type=kind)
    with pytest.raises(ValueError, match="two distinct existing components"):
        build_vegalite_spec(plot_type=kind, data_dir=tmp_path,
                            metadata_csv=metadata, plot_config=config)
    with pytest.raises(ValueError, match="two distinct existing components"):
        build_echarts_option(scores=np.ones((3, 1)), groups=["A", "A", "B"],
                             sample_names=["s1", "s2", "s3"], axis_names=[axis],
                             plot_config=config)


@pytest.mark.parametrize("components", [[1, 1], [1, 3], [0, 2]])
def test_requested_missing_or_duplicate_axis_is_not_silently_replaced(components):
    with pytest.raises(ValueError, match="two distinct existing components"):
        score_component_indices(np.ones((3, 2)), {"components": components})


def test_two_real_axes_preserve_explicit_order():
    assert score_component_indices(np.ones((3, 2)), {"components": [2, 1]}) == (1, 0)


def test_unsupported_not_applicable_claim_does_not_hide_missing_plot(tmp_path):
    from agent_c.figure_checklist import checklist_from_jobs, is_observed_score_inapplicable

    figure = {"status": "not_applicable", "plot_type": "plsda",
              "missing_reason": "no score data", "semantic_audit": {
                  "n_score_components": 1, "available_score_axes": ["comp1"]}}
    assert not is_observed_score_inapplicable(figure)
    assert checklist_from_jobs([figure])["n_missing"] == 1


@pytest.mark.parametrize("csv", ["Sample,comp1,comp2\ns1,1,2\n",
                                 "Sample,comp1\ns1,NaN\n",
                                 "Sample,comp1\ns1,1\ns1,2\n"])
def test_matching_hash_cannot_make_false_one_axis_audit_authoritative(tmp_path, csv):
    import hashlib
    from agent_c.figure_checklist import is_observed_score_inapplicable

    source = tmp_path / "plsda_scores.csv"
    source.write_text(csv)
    figure = {"status": "not_applicable", "plot_type": "plsda", "missing_reason": "one axis",
              "data_dir": str(tmp_path),
              "semantic_audit": {"n_score_components": 1, "available_score_axes": ["comp1"],
                                 "score_source": str(source),
                                 "score_source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()}}
    assert not is_observed_score_inapplicable(figure)


def test_single_axis_from_other_producer_cannot_exempt_this_figure(tmp_path):
    import hashlib
    from agent_c.figure_checklist import is_observed_score_inapplicable

    other = tmp_path / "other"
    other.mkdir()
    source = other / "plsda_scores.csv"
    source.write_text("Sample,comp1\ns1,1\n")
    (tmp_path / "plsda_scores.csv").write_text("Sample,comp1,comp2\ns1,1,2\n")
    figure = {"status": "not_applicable", "plot_type": "plsda", "data_dir": str(tmp_path),
              "missing_reason": "one axis", "semantic_audit": {
                  "n_score_components": 1, "available_score_axes": ["comp1"],
                  "score_source": str(source),
                  "score_source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()}}
    assert not is_observed_score_inapplicable(figure)
