"""Legacy images cannot replace auditable numerical heatmap consumption."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from agent_c.figure_pipeline import render_jobs
from agent_c.report_execution_facts import bind_figure_execution_facts, apply_execution_fact_fallback


def source(root, samples=8):
    ids = [f"case_{i:03d}" for i in range(samples)]
    values = pd.DataFrame(np.arange(3 * samples).reshape(3, samples) / 7,
                          index=["0001", "long_feature_2", "feature3"], columns=ids)
    values.index.name = "feature_id"
    values.to_csv(root / "heatmap_top_vip_matrix.csv")
    pd.DataFrame({"Sample": ids, "Group": ["case"] * (samples - 1) + ["QC"],
                  "SampleType": ["sample"] * (samples - 1) + ["qc"]}).to_csv(root / "metadata.csv", index=False)
    return values


def render(root, existing=None):
    return render_jobs([{"figure_id": "legacy", "plot_type": "heatmap_vip", "status": "ready",
                         "title": "Ranked feature display", "data_dir": str(root),
                         "existing_png": str(existing) if existing else None}],
                       output_dir=root / "out", metadata_csv=root / "metadata.csv",
                       use_existing_when_available=True, use_literature=False)[0]


def test_unaudited_existing_image_is_redrawn_without_changing_selection(tmp_path):
    expected = source(tmp_path)
    old = tmp_path / "old.png"
    old.write_bytes(b"unaudited legacy image")
    f = render(tmp_path, old)
    assert f["status"] == "rendered", f.get("missing_reason")
    assert f["renderer"] == "scientific_matplotlib"
    audit = f["semantic_audit"]["semantic_audit"]
    assert audit["counts"]["n_selected_features"] == 3
    assert audit["counts"]["n_samples"] == 8
    assert f["quality"]["collision"]["fail_count"] == 0
    view = Path(f["adapter_audit"]["view_dir"])
    actual = pd.read_csv(view / "annotated_abundance.csv", index_col=0, dtype={"feature_id": str})
    pd.testing.assert_frame_equal(actual, expected)
    meta = pd.read_csv(view / "sample_annotations.csv")
    assert meta.iloc[-1]["SampleType"] == "qc"
    assert old.read_bytes() == b"unaudited legacy image"


def test_bad_numerical_source_cannot_fall_back_to_existing_png(tmp_path):
    source(tmp_path)
    (tmp_path / "heatmap_top_vip_matrix.csv").write_text("feature_id,a\nf,not-a-number\n")
    old = tmp_path / "old.png"
    old.write_bytes(b"legacy")
    f = render(tmp_path, old)
    assert f["status"] == "render_failed"
    assert "finite numeric" in f["missing_reason"]


def test_unbound_sample_metadata_cannot_be_reported_as_success(tmp_path):
    source(tmp_path)
    pd.DataFrame({"Sample": ["unrelated"], "Group": ["wrong"]}).to_csv(tmp_path / "metadata.csv", index=False)
    f = render(tmp_path)
    assert f["status"] == "render_failed"
    assert "does not bind" in f["missing_reason"]


def test_authoritative_count_and_ranked_scope_correct_vision_claims(tmp_path):
    f = {"figure_id": "H", "plot_type": "heatmap_vip", "data_dir": str(tmp_path),
         "semantic_audit": {"counts": {"n_samples": 116, "n_selected_features": 8},
                            "data_audit": {"selection": "vip_display_source", "features": 8}}}
    bind_figure_execution_facts([f])
    prose = {"figure_interpretations": [{"figure_id": "H", "visible_patterns": [
        "8个特征和117个样本。", "全部满足VIP>1。"]}]}
    changes = apply_execution_fact_fallback(prose, [f])
    assert len(changes) == 2
    assert "117" not in json.dumps(prose, ensure_ascii=False)
    assert "116" in json.dumps(prose, ensure_ascii=False)


def test_explicit_saved_selection_uses_provided_scale_once_when_raw_is_absent(tmp_path):
    from agent_c.scientific_plot_data import prepare_generic_heatmap_view
    raw = source(tmp_path)
    provided = np.log2(raw + 1)
    provided.to_csv(tmp_path / "heatmap_top_vip_matrix.csv")
    (tmp_path / "method_audit.json").write_text(json.dumps({"transform_method": "log2p1"}))
    pd.DataFrame({"feature_id": list(raw.index[:2]), "VIP": [2., 3.]}).to_csv(
        tmp_path / "vip_selected_features.csv", index=False)
    outcome = prepare_generic_heatmap_view({"plot_config_hint": {"selection": "vip_only"}},
                                           tmp_path, tmp_path / "view", tmp_path / "metadata.csv")
    actual = pd.read_csv(tmp_path / "view/annotated_abundance.csv", index_col=0, dtype={"feature_id": str})
    # Explicit scientific selections exclude QC as required by their existing biological scope.
    pd.testing.assert_frame_equal(actual, provided.iloc[:2, :-1])
    assert outcome["audit"]["display_source"] == "as_provided"
    assert outcome["audit"]["transform"] == "log2p1"
    assert outcome["audit"]["annotation_evidence_status"] == "unavailable"


def test_provided_scale_cannot_substitute_for_incompatible_requested_transform(tmp_path):
    import pytest
    from agent_c.scientific_plot_data import prepare_generic_heatmap_view, ViewError
    source(tmp_path)
    (tmp_path / "method_audit.json").write_text(json.dumps({"transform_method": "log2p1"}))
    with pytest.raises(ViewError, match="provided display scale"):
        prepare_generic_heatmap_view({"plot_config_hint": {"selection": "vip_only", "transform": "log10"}},
                                     tmp_path, tmp_path / "view", tmp_path / "metadata.csv")


def test_display_hints_do_not_reselect_ranked_rows_by_vip_threshold(tmp_path):
    raw = source(tmp_path)
    (tmp_path / "method_audit.json").write_text(json.dumps({"transform_method": "none"}))
    pd.DataFrame({"feature_id": [raw.index[0]], "VIP": [2.]}).to_csv(tmp_path / "vip_selected_features.csv", index=False)
    f = render_jobs([{"figure_id": "display", "plot_type": "heatmap_vip", "status": "ready",
                      "data_dir": str(tmp_path), "plot_config_hint": {"cluster_rows": False,
                      "row_scale": "zscore", "group_samples": False}}],
                    output_dir=tmp_path / "out", metadata_csv=tmp_path / "metadata.csv", use_literature=False)[0]
    assert f["status"] == "rendered", f.get("missing_reason")
    assert f["semantic_audit"]["semantic_audit"]["counts"]["n_selected_features"] == 3
    view = Path(f["adapter_audit"]["view_dir"])
    actual = pd.read_csv(view / "annotated_abundance.csv", index_col=0, dtype={"feature_id": str})
    expected = raw.sub(raw.mean(axis=1), axis=0).div(raw.std(axis=1, ddof=0), axis=0)
    pd.testing.assert_frame_equal(actual, expected)


def test_absent_identification_evidence_stays_unknown_in_narrative(tmp_path):
    from agent_c.figure_data_narrative import build_figure_data_narrative
    (tmp_path / "data_audit.json").write_text(json.dumps({"selection": "vip_display_source",
        "selected_ids": 8, "n_samples": 116, "annotated_selected_ids": 0,
        "annotation_evidence_status": "unavailable"}))
    pd.DataFrame({"feature_id": ["a"], "candidate_count": [0]}).to_csv(tmp_path / "feature_annotations.csv", index=False)
    result = build_figure_data_narrative("annotated_heatmap", tmp_path)
    assert result["stats"]["candidate_rows"] is None
    assert "n_annotated" not in result["stats"]
    assert result["stats"]["n_samples"] == 116


def test_explicit_topn_uses_real_producer_vip_without_threshold_reselection(tmp_path):
    values = source(tmp_path)
    pd.DataFrame({"Feature": list(values.index), "VIP": [.2, .4, .8]}).to_csv(tmp_path / "vip_scores.csv", index=False)
    (tmp_path / "method_audit.json").write_text(json.dumps({"transform_method": "none"}))
    f = render_jobs([{"figure_id": "top", "plot_type": "heatmap_vip", "status": "ready",
                     "data_dir": str(tmp_path), "plot_config_hint": {"display_top_n": 1}}],
                   output_dir=tmp_path / "out", metadata_csv=tmp_path / "metadata.csv", use_literature=False)[0]
    assert f["status"] == "rendered", f.get("missing_reason")
    audit = f["semantic_audit"]["semantic_audit"]
    assert audit["counts"]["n_selected_features"] == 3
    assert audit["row_order"] == ["feature3"]
    assert audit["data_audit"]["selection"] == "vip_display_source"
    assert audit["data_audit"]["vip_source"]["sha256"]


def test_report_assembly_keeps_the_audited_heatmap_instead_of_legacy_png(tmp_path, monkeypatch):
    from agent_c.report_view import apply_preferred_png_to_figures
    audit_png = tmp_path / "audited.png"
    legacy_png = tmp_path / "legacy.png"
    audit_png.write_bytes(b"audited")
    legacy_png.write_bytes(b"legacy")
    monkeypatch.setattr('agent_c.report_view.preferred_png_for_plot_type', lambda *a, **k: legacy_png)
    f = {"plot_type": "heatmap_vip", "status": "rendered", "png": str(audit_png), "semantic_audit": {"observed": True}}
    apply_preferred_png_to_figures([f], tmp_path)
    assert f["png"] == str(audit_png)


def test_report_retains_pca_and_opls_images_from_their_audited_producers(tmp_path, monkeypatch):
    from agent_c.report_view import apply_preferred_png_to_figures
    legacy = tmp_path / "other_producer.png"
    legacy.write_bytes(b"unrelated producer")
    lookups = []
    monkeypatch.setattr('agent_c.report_view.preferred_png_for_plot_type',
                        lambda *a, **k: lookups.append(a) or legacy)
    figures = []
    for step, kind in ((2, "pca"), (3, "oplsda")):
        producer = tmp_path / f"producer_{step}"
        producer.mkdir()
        png = producer / f"{kind}.png"
        png.write_bytes(f"audited {kind} from step {step}".encode())
        figures.append({"plot_type": kind, "status": "rendered", "source_step": step,
                        "data_dir": str(producer), "png": str(png),
                        "semantic_audit": {"producer": str(producer)}})
    original = [dict(f) for f in figures]
    apply_preferred_png_to_figures(figures, tmp_path)
    assert figures == original
    assert not lookups


def test_bound_missing_plot_cannot_be_rescued_by_another_producer(tmp_path, monkeypatch):
    from agent_c.report_view import apply_preferred_png_to_figures
    legacy = tmp_path / "other_producer.png"
    legacy.write_bytes(b"unrelated producer")
    lookups = []
    monkeypatch.setattr('agent_c.report_view.preferred_png_for_plot_type',
                        lambda *a, **k: lookups.append(a) or legacy)
    monkeypatch.setattr('agent_c.figure_data_narrative.plot_data_files_available', lambda *a: True)
    bindings = [{"source_step": 9}, {"plot_config_hint": {"source_artifact": "missing_opls"}},
                {"data_dir": str(tmp_path / "missing_producer")}]
    figures = [{"plot_type": "oplsda", "status": "missing_data",
                "missing_reason": "requested producer has no score table", **binding}
               for binding in bindings]
    original = [dict(f) for f in figures]
    apply_preferred_png_to_figures(figures, tmp_path)
    assert figures == original
    assert not lookups
    # Historical unbound callers keep their explicitly permitted image fallback.
    unbound = {"plot_type": "pca", "status": "missing_data"}
    apply_preferred_png_to_figures([unbound], tmp_path)
    assert unbound["status"] == "copied_existing"
    assert unbound["png"] == str(legacy)
    assert len(lookups) == 1
