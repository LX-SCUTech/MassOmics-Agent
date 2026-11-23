"""Regression tests: the generic ``heatmap_vip`` plot must stay readable on a full selection.

The legacy generic path drew every selected row into a single axes. The reported run had
about 1925 rows on one page and roughly 25k collision QA fails. The fix only adapts a
*large* generic selection into the existing ``annotated_heatmap`` view contract and renders
it through ``scientific_plots.render_annotated_heatmap`` pagination; small/zero selections
keep the legacy single-figure path.

These tests perform real matplotlib renders (no source-string assertions): they check the
prepared view keeps the exact loaded IDs/values, that the union of the pages equals the full
selection with no duplicated or dropped rows, that every PNG/SVG/PDF page file exists and is
discoverable by the existing gallery glob, and that the per-page PDF QA results are
aggregated instead of silently ignored.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent_c import figure_pipeline  # noqa: E402


# --------------------------------------------------------------------------- fixtures


def _write_vip_fixture(root: Path, n_features: int, n_samples: int = 8) -> pd.DataFrame:
    """Real generic heatmap_vip source: feature_id rows x sample columns + metadata."""
    rng = np.random.default_rng(20240517)
    feature_ids = [f"FT{index:05d}" for index in range(1, n_features + 1)]
    samples = [f"S{index:02d}" for index in range(1, n_samples + 1)]
    frame = pd.DataFrame(
        rng.normal(size=(n_features, n_samples)), index=feature_ids, columns=samples
    )
    frame.index.name = "feature_id"
    frame.to_csv(root / "heatmap_top_vip_matrix.csv")
    groups = ["Control", "Treated"]
    pd.DataFrame(
        {"Sample": samples, "ActualGroup": [groups[index % 2] for index in range(n_samples)]}
    ).to_csv(root / "metadata.csv", index=False)
    return frame


def _render_job(root: Path, hint: dict | None = None):
    jobs = [
        {
            "figure_id": "Figure 5",
            "plot_type": "heatmap_vip",
            "title": "VIP-selected features",
            "stem": "heatmap_vip",
            "status": "ready",
            "data_dir": str(root),
            "plot_config_hint": hint or {},
        }
    ]
    rendered = figure_pipeline.render_jobs(
        jobs,
        output_dir=root / "out",
        metadata_csv=root / "metadata.csv",
        use_literature=False,
        enable_quality_gates=True,
    )
    return rendered[0], root / "out" / "figures"


# --------------------------------------------------------------------------- routing


@pytest.mark.parametrize(
    "n_features,expected",
    [(0, False), (1, False), (60, False), (61, True), (125, True)],
)
def test_pagination_trigger_only_for_large_selections(n_features: int, expected: bool) -> None:
    frame = pd.DataFrame(np.zeros((n_features, 3)))
    assert figure_pipeline._heatmap_vip_should_paginate(frame) is expected


# --------------------------------------------------------------------------- prepared view


def test_prepared_view_keeps_exact_ids_values_and_leaves_features_unannotated(
    tmp_path: Path,
) -> None:
    frame = _write_vip_fixture(tmp_path, 67)
    view_dir = tmp_path / "figures" / "data_views" / "Figure_5"
    audit = figure_pipeline._build_heatmap_vip_view(
        frame,
        view_dir,
        source_file="heatmap_top_vip_matrix.csv",
        metadata_csv=tmp_path / "metadata.csv",
    )

    abundance = pd.read_csv(
        view_dir / "annotated_abundance.csv", index_col=0, dtype={"feature_id": str}
    )
    # Same IDs, same order, same values in the same shape; no transform applied.
    pd.testing.assert_frame_equal(abundance, frame, check_exact=False, rtol=1e-14, atol=1e-15)

    annotations = pd.read_csv(
        view_dir / "feature_annotations.csv", dtype=str, keep_default_na=False
    )
    assert list(annotations["feature_id"]) == list(frame.index)
    assert set(annotations["compound_name"]) == {""}
    assert set(annotations["VIP"]) == {""}  # unknown importance is never invented as 0
    assert set(annotations["annotation_source"]) == {"unannotated feature"}
    assert set(annotations["candidate_count"]) == {"0"}
    assert set(annotations["annotation_status"]) == {"unannotated"}

    metadata = pd.read_csv(tmp_path / "metadata.csv", dtype=str).fillna("")
    group_by_sample = dict(zip(metadata["Sample"], metadata["ActualGroup"]))
    samples = pd.read_csv(
        view_dir / "sample_annotations.csv", dtype=str, keep_default_na=False
    )
    assert list(samples["Sample"]) == list(frame.columns)
    assert list(samples["Group"]) == [group_by_sample[s] for s in frame.columns]

    assert audit["scope"] == "all_selected"
    assert audit["value_transform"] == "none"
    assert audit["n_features"] == 67
    assert audit["n_samples"] == frame.shape[1]
    assert audit["annotations"]["fabricated"] is False
    assert audit["sample_annotations"]["group_column"] == "ActualGroup"
    assert audit["sample_annotations"]["missing_samples"] == []
    assert (view_dir / "data_audit.json").is_file()


# --------------------------------------------------------------------------- full render


@pytest.mark.parametrize(
    "n_features,page_rows",
    [(67, [60, 7]), (125, [60, 60, 5])],
)
def test_large_heatmap_vip_renders_readable_full_selection_pages(
    tmp_path: Path, n_features: int, page_rows: list[int]
) -> None:
    frame = _write_vip_fixture(tmp_path, n_features)
    item, figures_dir = _render_job(tmp_path)

    assert item["status"] == "rendered", item.get("missing_reason")
    assert item["renderer"] == "scientific_matplotlib"
    assert item["render_plot_type"] == "annotated_heatmap"

    result = item["semantic_audit"]
    semantic = result["semantic_audit"]
    pagination = semantic["pagination"]

    assert pagination["total_selected_rows"] == n_features
    assert pagination["n_pages"] == len(page_rows)
    assert pagination["main_page_rows"] == 60
    assert pagination["auto_page_applied"] is True
    # Main preview is explicitly titled as the first page of the full selection.
    assert "page 1/" in semantic["title"]
    assert f"of {n_features} selected features" in semantic["title"]

    all_ids = set(frame.index.astype(str))
    id_sets = [set(page["feature_ids"]) for page in pagination["pages"]]
    assert set().union(*id_sets) == all_ids  # full coverage
    assert sum(len(ids) for ids in id_sets) == n_features  # no overlap / no duplicate rows
    assert [page["n_rows"] for page in pagination["pages"]] == page_rows

    for page in pagination["pages"]:
        for fmt in ("png", "svg", "pdf"):
            assert Path(page["outputs"][fmt]).is_file(), (page["page"], fmt)
    # Existing publication gallery discovers paginated exports through the *_page* glob.
    page_pdfs = [Path(page["outputs"]["pdf"]) for page in pagination["pages"]]
    assert len(page_pdfs) == len(page_rows)
    assert all("_page" in pdf.name for pdf in page_pdfs)
    assert set(page_pdfs) <= set(figures_dir.glob("*_page*.pdf"))

    # Labels are not hidden: one plain feature_id per displayed main-page row.
    assert len(semantic["row_labels"]) == pagination["main_page_rows"]
    assert all("VIP=" not in label for label in semantic["row_labels"])
    assert set(semantic["row_labels"]) <= all_ids
    assert semantic["row_label_mode"] == "feature_id"

    # Unless explicitly requested, no new row/column clustering is requested and no
    # additional value transform is claimed; shared color limits come from the full matrix.
    assert semantic["matrix"]["transform"].startswith("none") or "none" in semantic["matrix"]["transform"]
    assert pagination["shared_color_limits"]["vmin"] == semantic["matrix"]["vmin"]
    assert pagination["shared_color_limits"]["vmax"] == semantic["matrix"]["vmax"]

    adapter = item["adapter_audit"]
    assert adapter["pagination"]["union_matches_all"] is True
    assert adapter["pagination"]["no_duplicate_rows"] is True
    assert adapter["annotations_fabricated"] is False
    assert adapter["cluster_rows_requested"] is False
    assert adapter["cluster_columns_requested"] is False
    assert adapter["job_plot_type"] == "heatmap_vip"
    assert adapter["page_qa"] == item["page_qa"]
    assert Path(adapter["view_dir"]).is_dir()

    # QA is not disabled, and any failing page must be surfaced in the aggregate report.
    assert item["page_qa"]["n_pages"] == len(page_rows)
    for record in item["page_quality"]:
        if int(record.get("fail_count") or 0) > 0:
            assert record["page"] in item["page_qa"]["fail_pages"]
    if item["page_qa"]["fail_pages"]:
        assert any("FAIL" in note for note in item["limitations"])
    assert item["quality"]["collision"]["status"] in {"checked", "unverified", "error"}


def test_small_heatmap_vip_uses_audited_single_figure(tmp_path: Path, monkeypatch) -> None:
    # Force the matplotlib fallback so the test does not depend on vl-convert availability.
    monkeypatch.setitem(sys.modules, "vl_convert", None)
    _write_vip_fixture(tmp_path, 30, n_samples=6)
    item, figures_dir = _render_job(tmp_path)

    assert item["status"] == "rendered", item.get("missing_reason")
    assert item.get("renderer") == "scientific_matplotlib"
    assert item["semantic_audit"]["semantic_audit"]["counts"]["n_samples"] == 6
    assert item["plot_type"] == "heatmap_vip"
    assert (figures_dir / "data_views").exists()
