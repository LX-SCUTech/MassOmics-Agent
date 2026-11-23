"""Tests for the observation-only scientific diagnostics in ``plan/diagnostic.py``.

The fixtures are synthetic tables written to ``tmp_path``; they exercise meaningful
NaN/zero/inf cells, QC/blank roles and absent artifacts.  They are written so the
coordinator can run them once a pytest profile exists; this worker did not execute
them.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from plan.diagnostic import build_scientific_diagnostic, save_scientific_diagnostic


def _write_table(path: Path, header: str, rows: list[list[object]]) -> Path:
    body = "\n".join(",".join(str(cell) for cell in row) for row in rows)
    path.write_text(header + "\n" + body + "\n", encoding="utf-8")
    return path


def _record(records: list[dict], name: str) -> dict:
    for record in records:
        if Path(record["source"]).name == name:
            return record
    raise AssertionError(f"no record for {name}; got {[r['source'] for r in records]}")


def _feature_table(diag: dict, name: str) -> dict:
    return _record(diag["preprocessing_facts"]["feature_tables"], name)


# ---------------------------------------------------------------------------
# feature-table facts
# ---------------------------------------------------------------------------
def test_feature_table_metrics_distinguish_nan_and_zero(tmp_path):
    table = _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,S1,S2,S3,S4",
        [
            ["f1", 100.1, 1.0, 10, 0, "", 20],
            ["f2", 100.2, 2.0, 5, 5, 5, 5],
            ["f3", 100.3, 3.0, 0, 1, 2, 3],
        ],
    )
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1", artifacts=[str(table)])
    record = _feature_table(diag, "feature_table.csv")
    facts = record["facts"]

    assert record["status"] == "observed"
    assert facts["n_features"]["value"] == 3
    assert facts["n_samples"]["value"] == 4
    assert facts["missing_count"]["value"] == 1
    assert facts["zero_count"]["value"] == 2
    assert facts["missing_fraction"]["value"] == pytest.approx(1 / 12)
    assert facts["zero_fraction"]["value"] == pytest.approx(2 / 12)
    assert facts["nonfinite_count"]["value"] == 0
    assert facts["raw_nonfinite_count"]["value"] == 0
    assert facts["all_missing_feature_count"]["value"] == 0
    assert facts["duplicate_profile_feature_count"]["value"] == 0

    for key in ("missing_count", "missing_fraction", "zero_count", "zero_fraction",
                "nonfinite_count"):
        for field in ("source", "method", "unit", "scope"):
            assert facts[key][field], f"{key}.{field} must carry provenance"


def test_nonfinite_table_is_failed_not_unavailable(tmp_path):
    table = _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,S1,S2",
        [
            ["f1", 100.1, 1.0, "inf", 2.0],
            ["f2", 100.2, 2.0, 3.0, 4.0],
        ],
    )
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1", artifacts=[str(table)])
    record = _feature_table(diag, "feature_table.csv")

    assert record["status"] == "failed"
    assert record["error"]
    assert record["facts"]["raw_nonfinite_count"]["status"] == "observed"
    assert record["facts"]["raw_nonfinite_count"]["value"] >= 1
    assert record["facts"]["missing_count"]["status"] == "failed"
    assert record["facts"]["missing_count"]["value"] is None


def test_internal_validation_matrices_do_not_become_scientific_inputs(tmp_path):
    visible = _write_table(tmp_path / "feature_table.csv", "feature_id,mz,rt_med,S1,S2",
                           [["F", 100, 30, 1000, 1200]])
    internal = tmp_path / "_plsda_fold_inputs" / "perm1"
    internal.mkdir(parents=True)
    train = _write_table(internal / "train.csv", "feature_id,mz,rt_med,S1,S2",
                         [["F", 100, 30, 1000, 1200]])
    diagnostic = build_scientific_diagnostic(run_id="r", phase_id="statistics",
                                             artifacts=[str(visible), str(train)])
    assert [row["source"] for row in diagnostic["preprocessing_facts"]["feature_tables"]] == [str(visible)]
    assert train.is_file()


def test_planning_summary_bounds_large_record_containers_and_keeps_failure_counts():
    from copy import deepcopy
    from plan.planner import Planner

    records = [{"status": "failed" if i == 999 else "observed",
                "facts": {"n": {"status": "observed", "value": i,
                                "source": ["long/source/path"] * 1000,
                                "method": "read actual current artifact", "unit": "rows", "scope": "run"}}}
               for i in range(1000)]
    diagnostic = {"tables": records, "quality": {"status": "failed", "value": None,
                                                   "source": "actual failure", "method": "decode"}}
    original = deepcopy(diagnostic)
    lines = Planner._diagnostic_fact_lines(diagnostic)
    assert len("\n".join(lines).encode()) < 30000
    assert any("record_count=1000" in line and "'failed': 1" in line for line in lines)
    assert any("actual failure" in line and "failed" in line for line in lines)
    assert diagnostic == original


def test_empty_and_duplicate_profiles_are_exposed_to_quality_feedback(tmp_path):
    table = _write_table(tmp_path / "feature_table.csv", "feature_id,mz,rt_med,S1,S2", [
        ["empty", 100, 1, "", ""],
        ["a", 200, 2, 10, 20], ["b", 300, 3, 10, 20],
    ])
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1", artifacts=[str(table)])
    facts = _record(diag["quality_facts"]["feature_tables"], "feature_table.csv")["facts"]
    assert facts["all_missing_feature_count"]["value"] == 1
    assert facts["duplicate_profile_feature_count"]["value"] == 2


def test_per_artifact_feature_counts_do_not_mix_stages(tmp_path):
    first = _write_table(
        tmp_path / "raw_feature_table.csv",
        "feature_id,mz,rt_med,S1,S2",
        [["f1", 1.0, 1.0, 1, 2], ["f2", 2.0, 2.0, 3, 4]],
    )
    second = _write_table(
        tmp_path / "imputed_feature_table.csv",
        "feature_id,mz,rt_med,S1,S2",
        [["g1", 1.0, 1.0, 1, 2], ["g2", 2.0, 2.0, 3, 4], ["g3", 3.0, 3.0, 5, 6]],
    )
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1",
                                       artifacts=[str(first), str(second)])
    records = diag["preprocessing_facts"]["feature_tables"]
    assert len(records) == 2
    counts = {Path(r["source"]).name: r["facts"]["n_features"]["value"] for r in records}
    assert counts == {"raw_feature_table.csv": 2, "imputed_feature_table.csv": 3}

    summary = diag["preprocessing_facts"]["feature_counts"]
    assert summary["status"] == "observed"
    assert {Path(e["source"]).name: e["n_features"] for e in summary["value"]} == counts


# ---------------------------------------------------------------------------
# metadata, QC and blank facts
# ---------------------------------------------------------------------------
def test_metadata_excludes_qc_and_blank_from_biological_groups(tmp_path):
    metadata = _write_table(
        tmp_path / "metadata.csv",
        "Sample,Group,SampleType",
        [
            ["S1", "A", "Sample"], ["S2", "A", "Sample"],
            ["S3", "B", "Sample"], ["S4", "B", "Sample"],
            ["QC1", "QC", "QC"], ["QC2", "QC", "QC"], ["Blank1", "Blank", "Blank"],
        ],
    )
    table = _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,S1,S2,S3,S4,QC1,QC2,Blank1",
        [
            ["f1", 100.1, 1.0, 10, 11, 12, 13, 10, 10, 2],
            ["f2", 100.2, 2.0, 20, 21, 22, 23, 20, 20, 4],
            ["f3", 100.3, 3.0, 30, 31, 32, 33, 30, 30, 6],
        ],
    )
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1",
                                       metadata_csv=str(metadata), artifacts=[str(table)])
    inventory = diag["data_inventory"]

    assert inventory["biological_groups"]["value"] == {"A": 2, "B": 2}
    assert "QC" not in inventory["biological_groups"]["value"]
    assert "Blank" not in inventory["biological_groups"]["value"]
    assert inventory["sample_roles"]["value"]["qc"] == 2
    assert inventory["sample_roles"]["value"]["blank"] == 1
    assert len(inventory["sample_design"]["value"]) == 7
    assert inventory["sample_design"]["value"][0]["Group"] == "A"

    record = _feature_table(diag, "feature_table.csv")
    coverage = record["facts"]["sample_coverage"]["value"]
    assert coverage["matched_samples"] == 7
    assert coverage["metadata_samples"] == 7
    assert coverage["fraction"] == pytest.approx(1.0)
    assert record["facts"]["qc_rsd"]["status"] == "observed"
    assert record["facts"]["blank_intensity_ratio"]["status"] == "observed"

    assert diag["model_readiness"]["min_group_n"]["value"] == 2
    assert record["facts"]["supervised_ready"]["value"] is True


def test_qc_rsd_uses_ddof1_and_positive_finite_mean(tmp_path):
    metadata = _write_table(
        tmp_path / "metadata.csv",
        "Sample,Group,SampleType",
        [["S1", "A", "Sample"], ["S2", "A", "Sample"],
         ["QC1", "QC", "QC"], ["QC2", "QC", "QC"]],
    )
    table = _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,S1,S2,QC1,QC2",
        [
            ["f1", 1.0, 1.0, 1, 1, 10, 20],
            ["f2", 2.0, 2.0, 1, 1, 5, 15],
            ["f3", 3.0, 3.0, 1, 1, -5, 5],
            ["f4", 4.0, 4.0, 1, 1, 5, ""],
        ],
    )
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1",
                                       metadata_csv=str(metadata), artifacts=[str(table)])
    record = _feature_table(diag, "feature_table.csv")
    rsd = record["facts"]["qc_rsd"]

    assert rsd["status"] == "observed"
    assert rsd["value"]["count"] == 2  # f3 has mean 0, f4 has a single QC value
    expected_median = (math.sqrt(50) / 15 + math.sqrt(50) / 10) / 2
    assert rsd["value"]["median"] == pytest.approx(expected_median)
    assert "ddof=1" in rsd["method"]


def test_blank_intensity_ratio_is_numeric_without_pollution_labels(tmp_path):
    metadata = _write_table(
        tmp_path / "metadata.csv",
        "Sample,Group,SampleType",
        [["S1", "A", "Sample"], ["S2", "A", "Sample"], ["Blank1", "Blank", "Blank"]],
    )
    table = _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,S1,S2,Blank1",
        [
            ["f1", 1.0, 1.0, 10, 10, 5],
            ["f2", 2.0, 2.0, 10, 10, 0],
        ],
    )
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1",
                                       metadata_csv=str(metadata), artifacts=[str(table)])
    ratio = _feature_table(diag, "feature_table.csv")["facts"]["blank_intensity_ratio"]

    assert ratio["status"] == "observed"
    assert ratio["value"]["count"] == 2
    assert ratio["value"]["median"] == pytest.approx(0.25)
    assert set(ratio["value"]) == {"count", "min", "p25", "median", "p75", "max"}
    assert ratio["unit"] == "ratio"


def test_missing_vs_invalid_metadata(tmp_path):
    missing = build_scientific_diagnostic(run_id="r", phase_id="phase_1",
                                          metadata_csv=str(tmp_path / "nope.csv"))
    assert missing["data_inventory"]["metadata_csv"]["status"] == "unavailable"
    assert missing["data_inventory"]["biological_groups"]["value"] is None

    invalid = _write_table(tmp_path / "meta_bad.csv", "Sample,Block", [["S1", "x"]])
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1",
                                       metadata_csv=str(invalid))
    assert diag["data_inventory"]["metadata_csv"]["status"] == "failed"
    assert diag["data_inventory"]["biological_groups"]["status"] == "failed"
    assert diag["data_inventory"]["biological_groups"]["value"] is None


# ---------------------------------------------------------------------------
# annotation / MS2
# ---------------------------------------------------------------------------
def test_annotation_coverage_and_ambiguity_use_explicit_denominator(tmp_path):
    annotation = _write_table(
        tmp_path / "annotation_result.csv",
        "feature_id,compound_name",
        [["f1", "A"], ["f2", "B"], ["f2", "C"], ["f3", ""]],
    )
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1",
                                       artifacts=[str(annotation)])
    record = _record(diag["annotation_facts"]["annotation_tables"], "annotation_result.csv")
    facts = record["facts"]

    assert facts["denominator"]["value"] == 4
    assert facts["annotated_feature_count"]["value"] == 3
    assert facts["coverage_fraction"]["value"] == pytest.approx(0.75)
    assert facts["ambiguous_feature_count"]["value"] == 1
    assert facts["ambiguity_fraction"]["value"] == pytest.approx(0.25)

    coverage = diag["annotation_facts"]["library_coverage"]
    assert coverage["status"] == "unavailable"
    assert coverage["value"] is None
    assert facts["annotation_row_fill_fraction"]["value"] == pytest.approx(0.75)


def test_library_coverage_uses_all_query_feature_ids_not_candidate_rows(tmp_path):
    annotation = _write_table(tmp_path / "annotation_result.csv", "feature_id,compound_name",
                              [["f1", "A"], ["f1", "B"]])
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text("".join(
        f"BEGIN IONS\nFEATURE_ID=f{i}\nPEPMASS=100\n50 10\nEND IONS\n"
        for i in range(1, 11)), encoding="utf-8")
    diag = build_scientific_diagnostic(run_id="r", phase_id="p",
                                     artifacts=[str(annotation), str(mgf)])
    coverage = diag["annotation_facts"]["library_coverage"]["value"][0]
    assert coverage["annotated_feature_count"] == 1
    assert coverage["denominator"] == 10
    assert coverage["coverage_fraction"] == pytest.approx(.1)


def test_mgf_counts_only_declared_files(tmp_path):
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text(
        "BEGIN IONS\nTITLE=a\n100.0 5.0\nEND IONS\n"
        "BEGIN IONS\nTITLE=b\nEND IONS\n",
        encoding="utf-8",
    )
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1", artifacts=[str(mgf)])
    record = _record(diag["annotation_facts"]["ms2_spectra"], "spectra.mgf")

    assert record["status"] == "observed"
    assert record["facts"]["ms2_spectrum_count"]["value"] == 2
    assert diag["annotation_facts"]["ms2_spectrum_count"]["value"]["total"] == 2


# ---------------------------------------------------------------------------
# existing PCA/HCA outputs
# ---------------------------------------------------------------------------
def test_pca_and_hca_facts_reuse_existing_outputs(tmp_path):
    scores = _write_table(
        tmp_path / "pca_scores.csv", "Sample,PC1,PC2",
        [["S1", 1.0, 2.0], ["S2", 3.0, 4.0]],
    )
    variance = _write_table(
        tmp_path / "pca_explained_variance.csv", "component,explained_variance",
        [["PC1", 0.5], ["PC2", 0.3]],
    )
    hca = _write_table(
        tmp_path / "hca_distances.csv", "pair,distance",
        [["a", 1.0], ["b", 2.0], ["c", 3.0]],
    )
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1",
                                       artifacts=[str(scores), str(variance), str(hca)])

    pca_record = _record(diag["exploration_facts"]["pca"], "pca_scores.csv")
    assert pca_record["facts"]["n_components"]["value"] == 2
    assert pca_record["facts"]["n_samples"]["value"] == 2

    variance_record = _record(diag["exploration_facts"]["pca"], "pca_explained_variance.csv")
    assert variance_record["facts"]["explained_variance"]["value"] == [0.5, 0.3]
    summary = diag["exploration_facts"]["pca_explained_variance"]
    assert summary["status"] == "observed"
    assert summary["value"][0]["explained_variance"] == [0.5, 0.3]

    hca_record = _record(diag["exploration_facts"]["hca"], "hca_distances.csv")
    assert hca_record["facts"]["distances"]["value"]["count"] == 3
    assert "no re-clustering" in hca_record["facts"]["distances"]["method"]
    assert diag["exploration_facts"]["hca_distances"]["status"] == "observed"


# ---------------------------------------------------------------------------
# absent / uninterpreted / execution
# ---------------------------------------------------------------------------
def test_absent_metrics_are_null_unavailable_not_zero():
    diag = build_scientific_diagnostic(run_id="r", phase_id="phase_1", artifacts=[])

    assert diag["preprocessing_facts"]["feature_counts"]["status"] == "unavailable"
    assert diag["preprocessing_facts"]["feature_counts"]["value"] is None
    assert diag["exploration_facts"]["pca_explained_variance"]["value"] is None
    assert diag["annotation_facts"]["ms2_spectrum_count"]["value"] is None
    assert diag["execution_facts"]["tool_usage"]["value"] is None
    assert diag["data_inventory"]["biological_groups"]["value"] is None


def test_uninterpreted_artifact_and_execution_summary(tmp_path):
    notes = _write_table(tmp_path / "notes.csv", "a,b", [["1", "2"]])
    diag = build_scientific_diagnostic(
        run_id="r", phase_id="phase_1", artifacts=[str(notes)],
        execution_summary={"tool_usage": {
            "xcms": {"success": True, "status": "completed",
                     "qc_metrics": {"peaks": 10}, "output_dir": "/out/xcms"},
            "sirius": {"success": False, "status": "failed", "output_dir": None},
        }},
    )
    uninterpreted = diag["data_inventory"]["uninterpreted_artifacts"]["value"]
    assert any(Path(item["source"]).name == "notes.csv" for item in uninterpreted)
    assert any("notes.csv" in limitation for limitation in diag["limitations"])

    usage = diag["execution_facts"]["tool_usage"]["value"]
    assert {entry["tool"] for entry in usage} == {"xcms", "sirius"}
    assert diag["execution_facts"]["failed_tool_count"]["value"] == 1


def test_save_roundtrip(tmp_path):
    diag = build_scientific_diagnostic(run_id="r1", phase_id="phase_1", artifacts=[])
    target = tmp_path / "out" / "scientific_diagnostic.json"
    written = save_scientific_diagnostic(target, diag)
    loaded = json.loads(Path(written).read_text(encoding="utf-8"))

    assert loaded["run_id"] == "r1"
    assert loaded["phase_id"] == "phase_1"
    assert loaded["schema_version"] == 1
