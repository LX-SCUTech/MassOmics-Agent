"""Regression tests for the current-run publication exporter.

These tests exercise the real defects from first review: the structured
``outputs.pages`` finalize contract (no path globbing), HTML values, this-call
zip enumeration (no stale rerun files), the ``index`` alias, and the strict
composite source/threshold/renderer validation.
"""

import inspect
import json
import zipfile
from pathlib import Path

import pytest

import agent_c.runtime_publication as rp


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _fitz():
    try:
        import pymupdf as fitz

        return fitz
    except ImportError:
        try:
            import fitz

            return fitz
        except ImportError:
            return None


def _require_pdf():
    fitz = _fitz()
    if fitz is None:
        pytest.skip("PyMuPDF not available")
    return fitz


def _write_pdf(path: Path, label: str) -> None:
    fitz = _fitz()
    assert fitz is not None
    path.parent.mkdir(parents=True, exist_ok=True)
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), label)
    document.save(str(path))
    document.close()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _figure(
    tmp_path,
    filename,
    plot_type,
    *,
    figure_id=None,
    data_dir=None,
    caption="",
    facts=None,
    status="rendered",
    semantic=None,
    quality=None,
):
    art = tmp_path / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    png = art / f"{filename}.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + filename.encode("utf-8"))
    svg = art / f"{filename}.svg"
    svg.write_text(f"<svg><text>{filename}</text></svg>", encoding="utf-8")
    return {
        "figure_id": figure_id or filename,
        "plot_type": plot_type,
        "status": status,
        "png": str(png),
        "svg": str(svg),
        "data_dir": str(data_dir) if data_dir else None,
        "caption": caption,
        "facts": list(facts or []),
        "semantic_audit": semantic or {},
        "quality": quality or {},
    }


def _composite_inputs(tmp_path):
    """Build a fully valid, same-source composite fixture."""
    stats = tmp_path / "stats"
    hca = tmp_path / "hca"
    heat = tmp_path / "heat"
    _write(stats / "pca_scores.csv", "Sample,PC1,PC2,PC3,PC4\ns1,0,1,0,0\ns2,1,0,0,0\n")
    _write(stats / "plsda_scores.csv", "Sample,PC1,PC2\ns1,0,1\ns2,1,0\n")
    _write(stats / "plsda_permutation.csv", "R2Y_last_component,Q2_last_component\n0.1,0.0\n0.2,0.1\n")
    _write(stats / "plsda_metrics.csv", "R2Y,Q2\n0.9,0.8\n")
    _write(stats / "vip_selected_features.csv", "feature_id,VIP\nf1,1.5\nf2,1.3\n")

    hca_audit = hca / "data_audit.json"
    _write(hca / "hca_linkage.csv", "a,b,c,d\n0,1,0.5,2\n")
    _write(hca / "hca_samples.csv", "Sample\ns1\ns2\n")
    _write(
        hca_audit,
        json.dumps(
            {"input": str(stats / "pca_scores.csv"), "components_used": 4, "method": "ward", "metric": "euclidean"}
        ),
    )

    heat_audit = heat / "data_audit.json"
    _write(heat / "annotated_abundance.csv", "feature_id,s1,s2\nf1,1,2\nf2,3,4\n")
    _write(heat / "feature_annotations.csv", "feature_id,VIP\nf1,1.2\nf2,0.9\n")
    _write(heat / "sample_annotations.csv", "Sample,Group\ns1,A\ns2,B\n")
    _write(heat / "unrelated_big.csv", "not,relevant\na,b\n")
    _write(
        heat_audit,
        json.dumps(
            {
                "annotation_scope": "all_selected",
                "selection": "vip_only",
                "selection_file": str(stats / "vip_selected_features.csv"),
                "transform": "log2p1",
                "row_scale": "zscore",
                "vip_threshold": 1.2,
            }
        ),
    )

    figures = [
        _figure(tmp_path, "pca_art", "pca", figure_id="PCA", data_dir=stats),
        _figure(tmp_path, "pls_art", "plsda", figure_id="PLS-DA", data_dir=stats),
        _figure(tmp_path, "hca_art", "hca_dendrogram", figure_id="HCA", data_dir=hca),
        _figure(tmp_path, "heat_art", "annotated_heatmap", figure_id="VIP heatmap", data_dir=heat),
    ]
    heat_config = Path(figures[3]["png"]).with_suffix(".plot_config.json")
    _write(heat_config, json.dumps({"palette": {"A": "#111111", "B": "#222222"}, "vip_threshold": 1.2}))
    return figures, {
        "stats": stats,
        "hca": hca,
        "heat": heat,
        "hca_audit": hca_audit,
        "heat_audit": heat_audit,
        "heat_config": heat_config,
    }


def _install_composite_stubs(monkeypatch, captured=None):
    def fake_render(
        figures_dir, pca, pls, matrix, annotations, groups, palette, perm, metrics, hca_samples, tree, **options
    ):
        if captured is not None:
            captured.update(palette=palette, groups=groups, matrix=matrix, **options)
        for base in rp.COMPOSITE_BASES:
            for ext in ("png", "svg", "pdf"):
                (Path(figures_dir) / f"{base}.{ext}").write_bytes(b"panel")
        return ["f1"], 0.05

    monkeypatch.setattr(rp, "_composite_renderer", lambda: fake_render)
    monkeypatch.setattr(rp, "_scores_loader", lambda: lambda *a, **k: ("scores", ["A", "B"]))


# ---------------------------------------------------------------------------
# skip / basic packaging
# ---------------------------------------------------------------------------
def test_empty_run_returns_skipped_without_writing(tmp_path):
    result = rp.export_publication([], tmp_path / "out", None)
    assert result["status"] == "skipped"
    assert result["reason"]
    assert result["index"] is None and result["index_html"] is None
    assert not (tmp_path / "out" / "publication").exists()


def test_current_network_focus_tables_and_plot_config_are_packaged(tmp_path):
    figure = _figure(tmp_path, "network", "annotated_network")
    png = Path(figure["png"])
    _write_pdf(png.with_suffix(".pdf"), "network")
    config = png.with_suffix(".plot_config.json")
    config.write_text('{"focus_top_n":8}')
    focus = png.with_suffix(".focus_nodes.csv")
    focus.write_text("feature_id,structure_number\nF001,1\n")
    figure["semantic_audit"] = {"outputs": {"focus_nodes_csv": str(focus)}}
    result = rp.export_publication([figure], tmp_path / "out")
    sources = {entry["source"] for entry in result["data_files"]}
    assert {str(focus.resolve()), str(config.resolve())} <= sources
    with zipfile.ZipFile(result["zip"]) as zipped:
        entry = next(x for x in result["data_files"] if x["source"] == str(focus.resolve()))
        assert zipped.read(entry["dest"]).decode().endswith("F001,1\n")


def test_rendered_figures_packaged_unique_and_index_alias(tmp_path):
    figure_dir = tmp_path / "run"
    figure_dir.mkdir()
    figures = [
        _figure(tmp_path, "one", "vip_bar", figure_id="Figure 1", data_dir=figure_dir, caption="first"),
        _figure(tmp_path, "two", "volcano", figure_id="Figure 1", data_dir=figure_dir, caption="second"),
    ]
    result = rp.export_publication(figures, tmp_path / "out", None)

    assert result["status"] in {"ok", "partial"}
    assert result["index"] == result["index_html"]
    assert result["counts"]["independent_figures"] == 2
    dests = [entry["dest"]["png"] for entry in result["figures"]]
    assert len(dests) == 2 and len(set(dests)) == 2
    assert set((tmp_path / "out").iterdir()) == {tmp_path / "out" / "publication"}

    with zipfile.ZipFile(result["zip"]) as archive:
        names = archive.namelist()
    assert all(dest in names for dest in dests)
    assert "publication_manifest.json" in names and "index.html" in names


# ---------------------------------------------------------------------------
# real pagination contract
# ---------------------------------------------------------------------------
def test_finalize_outputs_pages_copy_all_three_formats_with_metadata(tmp_path):
    fitz = _require_pdf()
    heat = tmp_path / "heat"
    _write(heat / "data_audit.json", json.dumps({"annotation_scope": "all_selected", "selection": "vip_only"}))
    pages = {}
    for ext in ("png", "svg", "pdf"):
        path = heat / f"page_1.{ext}"
        if ext == "pdf":
            _write_pdf(path, "page 1")
        else:
            _write(path, f"<{ext}>")
        pages[ext] = str(path)
    # A stale glob-style page must NOT be picked up.
    _write(heat / "page_999.pdf", "stale")

    figure = _figure(tmp_path, "all95", "annotated_heatmap", figure_id="All95", data_dir=heat)
    figure["semantic_audit"] = {
        "outputs": {"pages": [{"page": 1, "n_rows": 35, "feature_ids": ["f1", "f2"], "outputs": dict(pages)}]}
    }

    result = rp.export_publication([figure], tmp_path / "out", None)

    record = result["figures"][0]["pages"][0]
    assert record["n_rows"] == 35
    assert record["feature_ids"] == ["f1", "f2"]
    assert set(record["dest"]) == {"png", "svg", "pdf"}
    assert record["missing_formats"] == []
    assert len(result["figures"][0]["pages"]) == 1  # stale page not globbed in

    with zipfile.ZipFile(result["zip"]) as archive:
        names = archive.namelist()
    for dest in record["dest"].values():
        assert dest in names
    assert not any("999" in name for name in names)

    index = Path(result["index"]).read_text(encoding="utf-8")
    assert "Page 1" in index and "35 rows" in index
    with fitz.open(result["pdf"]) as document:
        assert document.page_count >= 1


def test_pagination_alternative_path_is_parsed(tmp_path):
    _require_pdf()
    view = tmp_path / "view"
    _write(view / "hca_samples.csv", "Sample\ns1\n")
    page = view / "pag.pdf"
    _write_pdf(page, "paginated")
    figure = _figure(tmp_path, "heat", "annotated_heatmap", figure_id="Heat", data_dir=view)
    figure["semantic_audit"] = {
        "semantic_audit": {
            "pagination": {
                "pages": [
                    {
                        "page": 2,
                        "n_rows": 35,
                        "feature_ids": ["f9"],
                        "outputs": {"png": None, "svg": None, "pdf": str(page)},
                    }
                ]
            }
        }
    }
    result = rp.export_publication([figure], tmp_path / "out", None)
    record = result["figures"][0]["pages"][0]
    assert record["page"] == 2
    assert "pdf" in record["dest"]


def test_missing_declared_page_file_is_recorded_as_error(tmp_path):
    _require_pdf()
    view = tmp_path / "view"
    _write(view / "data_audit.json", json.dumps({"annotation_scope": "all_selected", "selection": "vip_only"}))
    good = view / "page_1.svg"
    _write(good, "<svg/>")
    figure = _figure(tmp_path, "heat", "annotated_heatmap", figure_id="Heat", data_dir=view)
    figure["semantic_audit"] = {
        "outputs": {
            "pages": [
                {
                    "page": 1,
                    "n_rows": 10,
                    "feature_ids": ["f1"],
                    "outputs": {"png": str(view / "missing.png"), "svg": str(good), "pdf": str(view / "missing.pdf")},
                }
            ]
        }
    }
    result = rp.export_publication([figure], tmp_path / "out", None)
    record = result["figures"][0]["pages"][0]
    assert set(record["missing_formats"]) == {"png", "pdf"}
    assert any("page 1" in item for item in result["limitations"])


# ---------------------------------------------------------------------------
# stale rerun / this-call zip
# ---------------------------------------------------------------------------
def test_rerun_zip_excludes_stale_files_and_stale_pdf(tmp_path):
    out = tmp_path / "out"
    stale_figure = out / "publication" / "figures" / "old_stale.png"
    stale_data = out / "publication" / "data" / "old_table.csv"
    stale_pdf = out / "publication" / "Scientific_figures.pdf"
    for path in (stale_figure, stale_data, stale_pdf):
        _write(path, "stale")

    figure = _figure(tmp_path, "fresh", "vip_bar", figure_id="Fresh", caption="fresh")
    result = rp.export_publication([figure], out, None)

    assert result["pdf"] is None
    with zipfile.ZipFile(result["zip"]) as archive:
        names = archive.namelist()
    assert not any("old_stale" in name for name in names)
    assert not any("old_table" in name for name in names)
    assert "Scientific_figures.pdf" not in names
    assert all("old_" not in item["dest"] for item in result["zip_entries"])


# ---------------------------------------------------------------------------
# HTML safety / values
# ---------------------------------------------------------------------------
def test_html_escapes_and_emits_meta_values(tmp_path):
    figure = _figure(
        tmp_path,
        "escape",
        "vip_bar",
        caption="<script>alert('x')</script> & <b>bold</b>",
        facts=["<img src=x onerror=1>"],
    )
    result = rp.export_publication([figure], tmp_path / "out", None)
    index = Path(result["index"]).read_text(encoding="utf-8")
    assert "<b>Caption</b>" in index and "<b>Facts</b>" in index
    assert "&lt;script&gt;alert" in index
    assert "<script>alert" not in index
    assert "<img src=x onerror=1>" not in index


def test_unrelated_view_files_are_not_copied(tmp_path):
    view = tmp_path / "view"
    _write(view / "data_audit.json", json.dumps({"annotation_scope": "all_selected", "selection": "vip_only"}))
    _write(view / "feature_annotations.csv", "feature_id,VIP\nf1,1.0\n")
    _write(view / "unrelated_big.csv", "x\n1\n")
    figure = _figure(tmp_path, "heat", "annotated_heatmap", figure_id="Heat", data_dir=view)
    result = rp.export_publication([figure], tmp_path / "out", None)
    sources = {item["source"] for item in result["data_files"]}
    assert str((view / "feature_annotations.csv").resolve()) in sources
    assert str((view / "unrelated_big.csv").resolve()) not in sources


# ---------------------------------------------------------------------------
# composite validation
# ---------------------------------------------------------------------------
def test_composite_valid_sources_render_and_use_stored_palette(tmp_path, monkeypatch):
    figures, _ = _composite_inputs(tmp_path)
    captured = {}
    _install_composite_stubs(monkeypatch, captured)

    result = rp.export_publication(figures, tmp_path / "out", None)

    assert result["composite"]["status"] == "rendered"
    assert result["counts"]["composite_figures"] == 2
    assert captured["palette"]["A"] == "#111111" and captured["palette"]["B"] == "#222222"
    assert result["composite"]["sources"]["vip_selected_features"].endswith("vip_selected_features.csv")
    with zipfile.ZipFile(result["zip"]) as archive:
        names = archive.namelist()
    for rel in result["composite"]["outputs"]:
        assert rel in names


def test_composite_requires_all_six_renderer_outputs(tmp_path, monkeypatch):
    figures, _ = _composite_inputs(tmp_path)

    def partial_render(figures_dir, *args, **kwargs):
        for base in rp.COMPOSITE_BASES:
            (Path(figures_dir) / f"{base}.png").write_bytes(b"only-png")
        return ["f1"], 0.0

    monkeypatch.setattr(rp, "_composite_renderer", lambda: partial_render)
    monkeypatch.setattr(rp, "_scores_loader", lambda: lambda *a, **k: ("scores", ["A", "B"]))

    result = rp.export_publication(figures, tmp_path / "out", None)

    assert result["composite"]["status"] == "failed"
    assert "six outputs" in result["composite"]["reason"]
    assert any("composite five-panel figure failed" in item for item in result["limitations"])


def test_composite_rerun_does_not_reuse_previous_success_outputs(tmp_path, monkeypatch):
    figures, _ = _composite_inputs(tmp_path)
    _install_composite_stubs(monkeypatch)
    first = rp.export_publication(figures, tmp_path / "out", None)
    assert first["composite"]["status"] == "rendered"
    monkeypatch.setattr(rp, "_composite_renderer", lambda: lambda *a, **k: None)
    second = rp.export_publication(figures, tmp_path / "out", None)
    assert second["composite"]["status"] == "failed"
    with zipfile.ZipFile(second["zip"]) as zipped:
        assert not set(first["composite"]["outputs"]) & set(zipped.namelist())


def test_composite_respects_explicit_opt_out(tmp_path, monkeypatch):
    figures, _ = _composite_inputs(tmp_path)
    Path(figures[0]["png"]).with_suffix(".plot_config.json").write_text('{"publication_style": false}')
    monkeypatch.setattr(rp, "_composite_renderer", lambda: pytest.fail("disabled renderer was called"))
    result = rp.export_publication(figures, tmp_path / "out", None)
    assert result["composite"]["status"] == "not_applicable"
    assert "disabled" in result["composite"]["reason"]


def test_composite_rejects_non_vip_selection(tmp_path, monkeypatch):
    figures, _ = _composite_inputs(tmp_path)
    audit = json.loads((tmp_path / "heat" / "data_audit.json").read_text(encoding="utf-8"))
    audit["selection"] = "joint_selected"
    _write(tmp_path / "heat" / "data_audit.json", json.dumps(audit))
    monkeypatch.setattr(rp, "_composite_renderer", lambda: pytest.fail("renderer must not be called"))

    result = rp.export_publication(figures, tmp_path / "out", None)

    assert result["composite"]["status"] == "not_applicable"
    assert "selection=vip_only" in result["composite"]["reason"]


@pytest.mark.parametrize("threshold", [None, 3.0])
def test_composite_uses_declared_threshold_or_omits_unknown_line(tmp_path, monkeypatch, threshold):
    figures, paths = _composite_inputs(tmp_path)
    audit = json.loads(paths["heat_audit"].read_text(encoding="utf-8"))
    config = json.loads(paths["heat_config"].read_text(encoding="utf-8"))
    audit.pop("vip_threshold", None)
    config.pop("vip_threshold", None)
    if threshold is not None:
        audit["vip_threshold"] = threshold
    _write(paths["heat_audit"], json.dumps(audit))
    _write(paths["heat_config"], json.dumps(config))
    captured = {}
    _install_composite_stubs(monkeypatch, captured)

    result = rp.export_publication(figures, tmp_path / "out", None)

    assert result["composite"]["status"] == "rendered"
    assert captured["vip_threshold"] == threshold


def test_composite_rejects_mismatched_pca_and_pls_source(tmp_path, monkeypatch):
    figures, paths = _composite_inputs(tmp_path)
    other_pls = tmp_path / "other_stats"
    for name in (
        "pca_scores.csv",
        "plsda_scores.csv",
        "plsda_permutation.csv",
        "plsda_metrics.csv",
        "vip_selected_features.csv",
    ):
        _write(other_pls / name, (paths["stats"] / name).read_text(encoding="utf-8"))
    figures[1]["data_dir"] = str(other_pls)
    monkeypatch.setattr(rp, "_composite_renderer", lambda: pytest.fail("renderer must not be called"))

    result = rp.export_publication(figures, tmp_path / "out", None)

    assert result["composite"]["status"] == "not_applicable"
    assert "same analysis source" in result["composite"]["reason"]


def test_composite_rejects_mismatched_selection_file(tmp_path, monkeypatch):
    figures, paths = _composite_inputs(tmp_path)
    audit = json.loads(paths["heat_audit"].read_text(encoding="utf-8"))
    audit["selection_file"] = str(tmp_path / "elsewhere" / "vip_selected_features.csv")
    _write(paths["heat_audit"], json.dumps(audit))
    monkeypatch.setattr(rp, "_composite_renderer", lambda: pytest.fail("renderer must not be called"))

    result = rp.export_publication(figures, tmp_path / "out", None)

    assert result["composite"]["status"] == "not_applicable"
    assert "selection_file" in result["composite"]["reason"]


def test_composite_rejects_hca_input_outside_chosen_pca(tmp_path, monkeypatch):
    figures, paths = _composite_inputs(tmp_path)
    audit = json.loads(paths["hca_audit"].read_text(encoding="utf-8"))
    audit["input"] = str(paths["hca"] / "hca_samples.csv")
    _write(paths["hca_audit"], json.dumps(audit))
    monkeypatch.setattr(rp, "_composite_renderer", lambda: pytest.fail("renderer must not be called"))

    result = rp.export_publication(figures, tmp_path / "out", None)

    assert result["composite"]["status"] == "not_applicable"
    assert "HCA data_audit.input" in result["composite"]["reason"]


def test_composite_caption_uses_actual_hca_components(tmp_path, monkeypatch):
    figures, paths = _composite_inputs(tmp_path)
    audit = json.loads(paths["hca_audit"].read_text(encoding="utf-8"))
    audit["components_used"] = 3
    _write(paths["hca_audit"], json.dumps(audit))
    captured = {}
    _install_composite_stubs(monkeypatch, captured)

    result = rp.export_publication(figures, tmp_path / "out", None)

    assert result["composite"]["status"] == "rendered"
    assert captured["hca_label"] == "Ward / euclidean (PC1–PC3)"


def test_composite_rejects_mismatched_sample_scope(tmp_path, monkeypatch):
    figures, paths = _composite_inputs(tmp_path)
    _write(paths["heat"] / "sample_annotations.csv", "Sample,Group\ns1,A\ns3,B\n")
    monkeypatch.setattr(rp, "_composite_renderer", lambda: pytest.fail("renderer must not be called"))

    result = rp.export_publication(figures, tmp_path / "out", None)

    assert result["composite"]["status"] == "not_applicable"
    assert "PLS-DA scope" in result["composite"]["reason"]


def test_composite_zero_selected_rows_is_skipped(tmp_path, monkeypatch):
    figures, paths = _composite_inputs(tmp_path)
    _write(paths["heat"] / "annotated_abundance.csv", "feature_id,s1,s2\n")
    monkeypatch.setattr(rp, "_composite_renderer", lambda: pytest.fail("renderer must not be called"))

    result = rp.export_publication(figures, tmp_path / "out", None)

    assert result["composite"]["status"] == "skipped"
    assert "zero selected" in result["composite"]["reason"]


# ---------------------------------------------------------------------------
# call boundaries (not self-reported booleans)
# ---------------------------------------------------------------------------
def test_export_does_not_call_agent_b_c_or_recreate_run_dirs(tmp_path, monkeypatch):
    runner = pytest.importorskip("agent_c.runner")
    calls = []

    def _boom(*args, **kwargs):
        calls.append("run_agent_c")
        raise AssertionError("export must not call run_agent_c")

    monkeypatch.setattr(runner, "run_agent_c", _boom)
    try:
        import agent_c.publication_bundle as bundle

        monkeypatch.setattr(bundle, "run_agent_c", _boom)
        if hasattr(bundle, "build_bundle"):
            monkeypatch.setattr(bundle, "build_bundle", _boom)
    except Exception:
        pass

    figures, _ = _composite_inputs(tmp_path)
    _install_composite_stubs(monkeypatch)

    rp.export_publication(figures, tmp_path / "out", None)

    assert calls == []


def test_exporter_source_has_no_fixed_run_or_run_directory_helpers():
    source = inspect.getsource(rp)
    assert "create_run_directory" not in source
    assert "outputspace" not in source
    assert "from agent_c.runner import" not in source


def test_observed_one_axis_fit_is_documented_without_failing_other_publication(tmp_path):
    import hashlib
    from agent_c.figure_checklist import is_observed_score_inapplicable
    from agent_c.report_builder import build_report_markdown

    source = tmp_path / "plsda_scores.csv"
    source.write_text("Sample,comp1\ns1,1\ns2,2\n")
    omitted = {"figure_id": "one_axis", "plot_type": "plsda", "status": "not_applicable",
               "data_dir": str(tmp_path),
               "missing_reason": "Only one real component; two-dimensional scores are not applicable.",
               "semantic_audit": {"available_score_axes": ["comp1"], "n_score_components": 1,
                                  "score_source": str(source),
                                  "score_source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()}}
    assert is_observed_score_inapplicable(omitted)
    other = _figure(tmp_path, "real_pca", "pca")
    pdf = Path(other["png"]).with_suffix(".pdf")
    _write_pdf(pdf, "real figure")
    other["pdf"] = str(pdf)
    publication = rp.export_publication([other, omitted], tmp_path / "out")
    assert publication["status"] == "ok", publication.get("limitations")
    assert len(publication["figures"]) == 1
    assert publication["not_applicable_figures"][0]["figure_id"] == "one_axis"
    markdown = build_report_markdown(plan={}, inventory={}, figures=[], incomplete_figures=[omitted])
    assert "不适用的二维得分图" in markdown
    assert omitted["missing_reason"] in markdown
    assert "未完成图表（方案）" not in markdown
    source.write_text("Sample,comp1,comp2\ns1,1,2\n")
    assert not is_observed_score_inapplicable(omitted)
    publication = rp.export_publication([other, omitted], tmp_path / "changed")
    assert publication["status"] == "partial"
