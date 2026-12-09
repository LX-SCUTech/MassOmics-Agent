"""Observable contracts for score regions and publication exports."""

import json

import numpy as np
import pytest


def test_region_keeps_real_coordinates_and_handles_small_groups():
    from agent_c.plotting.score_regions import score_regions

    xy = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [5.0, 5.0], [5.0, 5.0]])
    original = xy.copy()
    regions, audit = score_regions(
        xy, ["A", "A", "A", "B", "B"], {"global": "covariance", "groups": "hull", "level": 0.95}
    )
    np.testing.assert_array_equal(xy, original)
    assert audit["n_samples"] == 5
    assert audit["global"]["interpretation"] == "descriptive Gaussian score contour; not a mean confidence interval"
    hull = next(r for r in regions if r["group"] == "A")
    assert set(map(tuple, hull["vertices"][:-1])) == {(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)}
    assert audit["groups"]["B"]["method"] == "degenerate_range"
    assert all(np.isfinite(r["vertices"]).all() for r in regions)


def test_regions_reject_nonfinite_and_invalid_level():
    from agent_c.plotting.score_regions import score_regions

    with pytest.raises(ValueError):
        score_regions(np.array([[0.0, np.nan]]), ["A"], {"global": "covariance"})
    with pytest.raises(ValueError):
        score_regions(np.eye(2), ["A", "B"], {"level": 1.2})


def test_region_configuration_survives_normalize_and_merge():
    from agent_c.plotting.plot_theme import merge_plot_config, normalize_plot_config

    raw = {
        "publication_style": True,
        "score_region": {"global": "covariance", "groups": "hull"},
        "row_label": "feature_id",
        "annotation_scope": "all_selected",
        "page_size": 35,
    }
    normalized = normalize_plot_config(raw, plot_type="pca")
    assert normalized["score_region"] == raw["score_region"]
    merged = merge_plot_config(normalized, {"score_region": {"groups": "none"}})
    assert merged["score_region"] == {"global": "covariance", "groups": "none"}
    assert merged["annotation_scope"] == "all_selected"


def test_planner_visualization_options_reach_c():
    from agent_c.plan_adapter import _visualization_to_figure

    options = {"publication_style": True, "score_region": {"global": "covariance"}}
    figure = _visualization_to_figure({"name": "PCA", "chart_type": "pca", "plot_config": options}, 1)
    assert figure["plot_config_hint"] == options


def test_semantic_publication_path_exports_shared_region_geometry(tmp_path):
    from agent_c.plotting.plot_theme import normalize_plot_config
    from agent_c.plotting.semantic_plot_renderer import build_vegalite_spec, write_semantic_outputs

    (tmp_path / "pca_scores.csv").write_text("Sample,PC1,PC2\ns1,0,0\ns2,2,1\ns3,1,3\n")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\ns1,A\ns2,A\ns3,B\n")
    cfg = normalize_plot_config({"publication_style": True, "score_region": {"global": "covariance"}}, plot_type="pca")
    spec = build_vegalite_spec(plot_type="pca", data_dir=tmp_path, metadata_csv=metadata, plot_config=cfg)
    assert spec["usermeta"]["score_region_audit"]["n_samples"] == 3
    result = write_semantic_outputs(png_path=tmp_path / "render.png", plot_config=cfg, vega_spec=spec)
    assert result[2].is_file()
    assert "<image" not in result[2].read_text()
    audit = json.loads((tmp_path / "render.render_audit.json").read_text())
    assert audit["global"] == spec["usermeta"]["score_region_audit"]["global"]


def test_publication_score_export_has_vector_text_and_audited_sample_ids(tmp_path):
    from agent_c.plotting.plot_renderer import render_score_plot_png

    path = tmp_path / "pca.png"
    render_score_plot_png(
        scores=np.array([[0.0, 0.0], [2.0, 1.0], [1.0, 3.0], [4.0, -1.0]]),
        groups=["A", "A", "B", "B"],
        sample_names=["s1", "s2", "s3", "s4"],
        axis_names=["PC1 (40%)", "PC2 (20%)"],
        plot_config={
            "publication_style": True,
            "components": [1, 2],
            "title": "PCA",
            "figure_size": [5, 4],
            "score_region": {"global": "covariance", "groups": "hull"},
        },
        output_path=path,
    )
    assert path.is_file() and path.with_suffix(".pdf").is_file()
    svg = path.with_suffix(".svg").read_text()
    assert "<text" in svg and "<image" not in svg
    audit = json.loads(path.with_suffix(".render_audit.json").read_text())
    assert audit["samples"] == ["s1", "s2", "s3", "s4"]
    assert audit["coordinates"] == [[0.0, 0.0], [2.0, 1.0], [1.0, 3.0], [4.0, -1.0]]
    assert all(p["leader_line"] for p in audit["label_positions"])
    assert [p["anchor"] for p in audit["label_positions"]] == audit["coordinates"]


def test_dense_labels_are_measured_at_their_final_positions(tmp_path):
    from agent_c.plotting.plot_renderer import render_score_plot_png
    from agent_c.quality_gates.collision_detection import audit_pdf

    centers = [[-14, -15], [-11, -13], [3, 38], [40, -11], [-18, 2], [0, -1]]
    points, labels, groups = [], [], []
    for group, center in enumerate(centers):
        for replicate, offset in enumerate([[-0.4, -0.2], [0, 0], [0.4, 0.2]]):
            points.append(np.array(center) + offset)
            labels.append(f"S{group + 1}.{replicate + 1}")
            groups.append(f"G{group + 1}")
    path = tmp_path / "dense.png"
    render_score_plot_png(
        scores=np.asarray(points),
        groups=groups,
        sample_names=labels,
        axis_names=["PC1", "PC2"],
        output_path=path,
        plot_config={
            "publication_style": True,
            "figure_size": [7.1, 5.2],
            "components": [1, 2],
            "show_sample_labels": True,
        },
    )
    result = audit_pdf(path.with_suffix(".pdf"))
    collisions = [f for f in result["findings"] if f["text"] in labels and f["severity"] == "FAIL"]
    assert not collisions, collisions


def test_group_summary_is_compact_and_uses_real_group_counts(tmp_path):
    from agent_c.plotting.plot_renderer import render_score_plot_png

    path = tmp_path / "summary.png"
    render_score_plot_png(
        scores=np.array([[0.0, 0.0], [1.0, 1.0], [5.0, 5.0], [6.0, 5.0]]),
        groups=["A", "A", "B", "B"],
        sample_names=["a1", "a2", "b1", "b2"],
        axis_names=["PC1", "PC2"],
        output_path=path,
        plot_config={
            "publication_style": True,
            "components": [1, 2],
            "show_sample_labels": False,
            "show_group_summary": True,
        },
    )
    audit = json.loads(path.with_suffix(".render_audit.json").read_text())
    assert {item["group"]: item["n"] for item in audit["group_summaries"]} == {"A": 2, "B": 2}
    assert audit["group_summaries"][0]["center"] == [0.5, 0.5]


def test_score_label_placement_prunes_disjoint_strokes_without_dropping_labels(monkeypatch):
    import matplotlib.pyplot as plt

    from agent_c.plotting.publication_scores import _place_labels
    from agent_c.quality_gates import collision_detection

    exact = collision_detection.segment_intersects_rect
    calls = []

    def counted(segment, rect):
        calls.append((segment, rect))
        return exact(segment, rect)

    monkeypatch.setattr(collision_detection, "segment_intersects_rect", counted)
    fig, ax = plt.subplots(figsize=(7, 5))
    try:
        ax.set_xlim(-2, 2)
        ax.set_ylim(-2, 2)
        # All 999 stroked segments are outside every candidate box. They must
        # contribute zero crossings without 999 exact tests per candidate.
        ax.plot(np.linspace(100, 101, 1000), np.full(1000, 100.0))
        audit = _place_labels(ax, np.array([[0.0, 0.0]]), ["sample_001"], ["black"], 8)
        assert not calls
        assert len(ax.texts) == 1
        assert audit[0]["sample"] == "sample_001"
        assert audit[0]["anchor"] == [0.0, 0.0]
        assert audit[0]["leader_line"]
        assert audit[0]["placement_cost"] < 1e7
    finally:
        plt.close(fig)


@pytest.mark.parametrize("n_samples, expected", [(4, "all"), (116, "group_summary")])
def test_automatic_labels_keep_every_score_point_and_identifier(n_samples, expected):
    import matplotlib.pyplot as plt

    from agent_c.publication_defaults import publication_config
    from agent_c.plotting.publication_scores import draw_score_panel

    rng = np.random.default_rng(23)
    scores = rng.normal(size=(n_samples, 2))
    samples = [f"sample_{i}" for i in range(n_samples)]
    groups = ["case" if i < n_samples // 2 else "control" for i in range(n_samples)]
    fig, ax = plt.subplots(figsize=(7.1, 4))
    try:
        audit = draw_score_panel(ax, scores, groups, samples, ["PC1", "PC2"], publication_config("pca"))
        assert audit["samples"] == samples
        assert audit["groups_per_sample"] == groups
        np.testing.assert_array_equal(audit["coordinates"], scores)
        assert sum(len(collection.get_offsets()) for collection in ax.collections) == n_samples
        assert audit["sample_label_mode"]["resolved"] == expected
        if expected == "all":
            assert [item["sample"] for item in audit["label_positions"]] == samples
        else:
            assert audit["label_positions"] == []
            assert {item["group"]: item["n"] for item in audit["group_summaries"]} == {
                "case": n_samples // 2, "control": n_samples - n_samples // 2}
    finally:
        plt.close(fig)


def test_explicit_all_and_none_modes_do_not_apply_density_budget():
    import matplotlib.pyplot as plt

    from agent_c.publication_defaults import publication_config
    from agent_c.plotting.publication_scores import _resolve_label_mode

    fig, ax = plt.subplots()
    try:
        samples = [f"sample_{i}" for i in range(116)]
        for flag, expected in ((True, "all"), (False, "none")):
            audit = _resolve_label_mode(ax, samples, 8, publication_config("pca", {"show_sample_labels": flag}))
            assert audit["resolved"] == expected
            assert audit["reason"] == "explicit_or_legacy_choice"
        with pytest.raises(ValueError, match="sample_label_mode"):
            _resolve_label_mode(ax, samples, 8, {"sample_label_mode": "random_subset"})
    finally:
        plt.close(fig)


@pytest.mark.parametrize("show_labels", [False, True])
def test_simca_pdf_honors_explicit_sample_labels_without_edit_instruction(tmp_path, show_labels):
    import fitz
    from agent_c.plotting.simca_score_plot import render_simca_score_png

    samples = ["LabelProbe_A", "LabelProbe_B", "LabelProbe_C"]
    output = tmp_path / "simca.png"
    render_simca_score_png(
        scores=np.array([[0.0, 0.0], [2.0, 1.0], [1.0, 3.0]]),
        groups=["A", "A", "B"], sample_names=samples,
        axis_names=["PC1", "PC2"], plot_type="pca",
        plot_config={"show_sample_labels": show_labels, "ellipse": False},
        output_path=output,
    )
    with fitz.open(output.with_suffix(".pdf")) as document:
        text = "\n".join(page.get_text() for page in document)
    assert all((sample in text) == show_labels for sample in samples)
