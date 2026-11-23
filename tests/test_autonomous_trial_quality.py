"""Regressions for the observation-only trial quality metrics.

The fixtures are synthetic tables written to ``tmp_path``.  They pin the exact
missing/QC/blank/MS2 ratios, prove that unmeasurable fields stay ``unavailable``
instead of being invented, and check that metadata roles are only taken from explicit
metadata columns.  This worker wrote the tests; the coordinator runs them.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from plan.trial_quality import ALL_METRICS, collect_trial_quality

_METADATA_HEADER = "Sample,Group,Role"


def _write_table(path: Path, header: str, rows: list[list[object]]) -> Path:
    body = "\n".join(",".join("" if cell is None else str(cell) for cell in row) for row in rows)
    path.write_text(header + "\n" + body + "\n", encoding="utf-8")
    return path


def _base_feature_table(tmp_path: Path) -> Path:
    return _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,S1,S2,S3",
        [
            ["f1", 100.1, 1.0, 10, 11, 12],
            ["f2", 100.2, 2.0, 20, 21, 22],
        ],
    )


def _qc_feature_table(tmp_path: Path, roles: list[str]) -> Path:
    header = "feature_id,mz,rt_med,S1,S2," + ",".join(roles)
    columns = ["R1", "R2", "R3"][: len(roles)]
    rows = [
        ["f1", 1.0, 1.0, 5, 5, *[10 for _ in columns]],
        ["f2", 2.0, 2.0, 5, 5, *([10, 20, 30][: len(columns)])],
    ]
    return _write_table(tmp_path / "feature_table.csv", header, rows)


# ---------------------------------------------------------------------------
# contract
# ---------------------------------------------------------------------------
def test_return_contract_has_exactly_eleven_metrics_with_provenance(tmp_path):
    table = _base_feature_table(tmp_path)
    result = collect_trial_quality(str(tmp_path))

    assert set(result) == set(ALL_METRICS)
    assert len(result) == 11
    for name, fact in result.items():
        assert set(fact) == {"status", "value", "source", "method", "reason"}, name
        assert fact["status"] in {"observed", "unavailable"}, name
        assert fact["source"], f"{name}.source must be explicit"
        assert fact["method"], f"{name}.method must be explicit"
        if fact["status"] == "observed":
            assert fact["value"] is not None, name
            assert fact["reason"] == "", name
        else:
            assert fact["value"] is None, name
            assert fact["reason"], f"{name}.reason must explain the missing value"
    assert Path(result["missing_rate"]["source"]).name == table.name


def test_no_ranking_or_tool_preference_keys(tmp_path):
    _base_feature_table(tmp_path)
    result = collect_trial_quality(str(tmp_path))
    forbidden = {"score", "rank", "ranking", "selected", "best", "winner", "preferred"}
    assert forbidden.isdisjoint(result)


def test_unknown_output_dir_marks_every_metric_unavailable(tmp_path):
    result = collect_trial_quality(str(tmp_path / "does_not_exist"))
    assert set(result) == set(ALL_METRICS)
    assert all(fact["status"] == "unavailable" for fact in result.values())
    assert all(fact["reason"] for fact in result.values())


# ---------------------------------------------------------------------------
# feature x sample matrix: missing + intensity
# ---------------------------------------------------------------------------
def test_missing_rate_and_intensity_distribution_are_exact(tmp_path):
    _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,S1,S2,S3",
        [
            ["f1", 100.1, 1.0, 1, 2, 3],
            ["f2", 100.2, 2.0, "", 4, 6],
        ],
    )
    result = collect_trial_quality(str(tmp_path))
    missing = result["missing_rate"]
    intensity = result["intensity_distribution"]

    assert missing["status"] == "observed"
    assert missing["value"]["missing_count"] == 1
    assert missing["value"]["total_cells"] == 6
    assert missing["value"]["fraction"] == pytest.approx(1 / 6)
    assert math.isfinite(missing["value"]["fraction"])

    assert intensity["status"] == "observed"
    assert intensity["value"]["count"] == 5
    assert intensity["value"]["min"] == pytest.approx(1.0)
    assert intensity["value"]["median"] == pytest.approx(3.0)
    assert intensity["value"]["max"] == pytest.approx(6.0)


def test_peak_width_noise_shape_are_not_invented_from_intensity(tmp_path):
    _base_feature_table(tmp_path)
    result = collect_trial_quality(str(tmp_path))

    for name in ("peak_width", "noise", "peak_shape"):
        fact = result[name]
        assert fact["status"] == "unavailable", name
        assert fact["value"] is None
        assert "no explicit" in fact["reason"], name
    assert "intensity matrix cannot measure noise" in result["noise"]["reason"]
    assert "intensity matrix cannot measure peak_width" in result["peak_width"]["reason"]


def test_peak_width_is_observed_from_an_explicit_column(tmp_path):
    _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,peak_width,S1,S2",
        [
            ["f1", 1.0, 1.0, 0.5, 10, 10],
            ["f2", 2.0, 2.0, 1.5, 10, 10],
        ],
    )
    fact = collect_trial_quality(str(tmp_path))["peak_width"]

    assert fact["status"] == "observed"
    assert fact["value"]["count"] == 2
    assert fact["value"]["min"] == pytest.approx(0.5)
    assert fact["value"]["median"] == pytest.approx(1.0)
    assert fact["value"]["max"] == pytest.approx(1.5)


# ---------------------------------------------------------------------------
# explicit drift / alignment columns
# ---------------------------------------------------------------------------
def test_rt_drift_uses_explicit_corrected_minus_raw(tmp_path):
    _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,rt_corrected,rt_raw,S1,S2",
        [
            ["f1", 100.1, 1.0, 1.5, 1.0, 10, 10],
            ["f2", 100.2, 2.0, 3.0, 2.5, 10, 10],
        ],
    )
    fact = collect_trial_quality(str(tmp_path))["rt_drift"]

    assert fact["status"] == "observed"
    assert fact["value"]["count"] == 2
    assert fact["value"]["median"] == pytest.approx(0.5)
    assert "rt_corrected" in fact["method"]


def test_rt_alignment_reads_prefixed_alignment_column(tmp_path):
    _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,alignment_scores:score,S1,S2",
        [
            ["f1", 100.1, 1.0, 0.9, 10, 10],
            ["f2", 100.2, 2.0, 0.8, 10, 10],
        ],
    )
    fact = collect_trial_quality(str(tmp_path))["rt_alignment"]

    assert fact["status"] == "observed"
    assert fact["value"]["count"] == 2
    assert fact["value"]["median"] == pytest.approx(0.85)


# ---------------------------------------------------------------------------
# QC repeatability
# ---------------------------------------------------------------------------
def test_qc_repeatability_requires_three_matched_qc_samples(tmp_path):
    metadata = _write_table(
        tmp_path / "metadata.csv",
        _METADATA_HEADER,
        [
            ["S1", "A", "Sample"], ["S2", "A", "Sample"],
            ["R1", "QC", "QC"], ["R2", "QC", "QC"],
        ],
    )
    _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,S1,S2,R1,R2",
        [
            ["f1", 1.0, 1.0, 5, 5, 10, 10],
            ["f2", 2.0, 2.0, 5, 5, 10, 20],
        ],
    )
    fact = collect_trial_quality(str(tmp_path), metadata_path=str(metadata))["qc_repeatability"]

    assert fact["status"] == "unavailable"
    assert fact["value"] is None
    assert ">=3" in fact["reason"]


def test_qc_repeatability_exact_rsd_from_metadata_roles(tmp_path):
    metadata = _write_table(
        tmp_path / "metadata.csv",
        _METADATA_HEADER,
        [
            ["S1", "A", "Sample"], ["S2", "A", "Sample"],
            ["R1", "QC", "QC"], ["R2", "QC", "QC"], ["R3", "QC", "QC"],
        ],
    )
    _qc_feature_table(tmp_path, ["R1", "R2", "R3"])
    fact = collect_trial_quality(str(tmp_path), metadata_path=str(metadata))["qc_repeatability"]

    assert fact["status"] == "observed"
    assert fact["value"]["qc_sample_count"] == 3
    assert fact["value"]["count"] == 2
    assert fact["value"]["min"] == pytest.approx(0.0)
    assert fact["value"]["max"] == pytest.approx(0.5)
    assert fact["value"]["median"] == pytest.approx(0.25)
    assert "ddof=1" in fact["method"]


def test_roles_are_not_guessed_from_sample_names(tmp_path):
    metadata = _write_table(tmp_path / "metadata.csv", "Sample,Group",
                            [["S1", "A"], ["QC1", "QC"], ["QC2", "QC"], ["QC3", "QC"]])
    _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,S1,QC1,QC2,QC3",
        [
            ["f1", 1.0, 1.0, 5, 10, 10, 10],
            ["f2", 2.0, 2.0, 5, 10, 20, 30],
        ],
    )
    fact = collect_trial_quality(str(tmp_path), metadata_path=str(metadata))["qc_repeatability"]

    assert fact["status"] == "unavailable"
    assert "Role" in fact["reason"]


# ---------------------------------------------------------------------------
# blank contamination
# ---------------------------------------------------------------------------
def test_blank_contamination_is_an_exact_ratio_without_labels(tmp_path):
    metadata = _write_table(
        tmp_path / "metadata.csv",
        _METADATA_HEADER,
        [
            ["S1", "A", "Sample"], ["S2", "A", "Sample"], ["Blank1", "Blank", "Blank"],
        ],
    )
    _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,S1,S2,Blank1",
        [
            ["f1", 1.0, 1.0, 10, 10, 5],
            ["f2", 2.0, 2.0, 10, 10, 0],
        ],
    )
    fact = collect_trial_quality(str(tmp_path), metadata_path=str(metadata))["blank_contamination"]

    assert fact["status"] == "observed"
    assert fact["value"]["blank_sample_count"] == 1
    assert fact["value"]["biological_sample_count"] == 2
    assert fact["value"]["count"] == 2
    assert fact["value"]["min"] == pytest.approx(0.0)
    assert fact["value"]["max"] == pytest.approx(0.5)
    assert fact["value"]["median"] == pytest.approx(0.25)
    assert "no pollution label" in fact["method"]


def test_blank_contamination_unavailable_without_blank_role(tmp_path):
    metadata = _write_table(
        tmp_path / "metadata.csv",
        _METADATA_HEADER,
        [["S1", "A", "Sample"], ["S2", "A", "Sample"]],
    )
    _base_feature_table(tmp_path)
    fact = collect_trial_quality(str(tmp_path), metadata_path=str(metadata))["blank_contamination"]

    assert fact["status"] == "unavailable"
    assert "found blank=0" in fact["reason"]


# ---------------------------------------------------------------------------
# MS2 pairing and library availability
# ---------------------------------------------------------------------------
def test_ms2_pairing_is_an_exact_fraction_over_declared_features(tmp_path):
    _write_table(
        tmp_path / "feature_table.csv",
        "feature_id,mz,rt_med,S1,S2",
        [
            ["f1", 1.0, 1.0, 10, 10],
            ["f2", 2.0, 2.0, 10, 10],
            ["f3", 3.0, 3.0, 10, 10],
        ],
    )
    _write_table(
        tmp_path / "ms2_feature_links.csv",
        "feature_id,spectrum_id",
        [["f1", "sp1"], ["f2", "sp2"]],
    )
    (tmp_path / "spectra.mgf").write_text(
        "BEGIN IONS\nTITLE=a\n100.0 5.0\nEND IONS\n"
        "BEGIN IONS\nTITLE=b\nEND IONS\n",
        encoding="utf-8",
    )
    fact = collect_trial_quality(str(tmp_path))["ms2_pairing"]

    assert fact["status"] == "observed"
    assert fact["value"]["feature_count"] == 3
    assert fact["value"]["linked_feature_count"] == 2
    assert fact["value"]["pairing_fraction"] == pytest.approx(2 / 3)
    assert fact["value"]["ms2_spectrum_count"] == 2
    assert Path(fact["source"]).name == "ms2_feature_links.csv"


def test_ms2_pairing_unavailable_without_a_feature_table(tmp_path):
    _write_table(
        tmp_path / "ms2_feature_links.csv",
        "feature_id,spectrum_id",
        [["f1", "sp1"]],
    )
    fact = collect_trial_quality(str(tmp_path))["ms2_pairing"]

    assert fact["status"] == "unavailable"
    assert "feature table" in fact["reason"]


def test_library_labels_do_not_prove_resource_availability(tmp_path):
    _write_table(
        tmp_path / "ms2_feature_links.csv",
        "feature_id,spectrum_id,library",
        [["f1", "sp1", "GNPS"], ["f2", "sp2", ""]],
    )
    fact = collect_trial_quality(str(tmp_path))["library_availability"]

    assert fact["status"] == "unavailable"
    assert "not installed" in fact["reason"]

    _write_table(
        tmp_path / "ms2_feature_links.csv",
        "feature_id,spectrum_id",
        [["f1", "sp1"]],
    )
    unknown = collect_trial_quality(str(tmp_path))["library_availability"]
    assert unknown["status"] == "unavailable"
    assert "no explicit library" in unknown["reason"]


def test_actual_library_load_audit_proves_availability(tmp_path):
    import json
    (tmp_path / "reference_library_audit.json").write_text(json.dumps({
        "total_spectra_loaded": 3, "libraries": [{"name": "synthetic"}]}))
    (tmp_path / "ms2_feature_links.csv").write_text("feature_id,scan\nf1,1\n")
    fact = collect_trial_quality(str(tmp_path))["library_availability"]
    assert fact["status"] == "observed"
    assert fact["value"]["available"] is True


# ---------------------------------------------------------------------------
# isolation: only the current candidate declared tables are read
# ---------------------------------------------------------------------------
def test_only_declared_tables_in_output_dir_are_read(tmp_path):
    _base_feature_table(tmp_path)
    # A non-declared file that would otherwise answer peak_width/noise.
    _write_table(
        tmp_path / "peak_metrics.csv",
        "feature_id,peak_width,noise",
        [["f1", 0.5, 1.0], ["f2", 1.5, 2.0]],
    )
    result = collect_trial_quality(str(tmp_path))

    assert result["peak_width"]["status"] == "unavailable"
    assert result["noise"]["status"] == "unavailable"


def test_input_dir_is_not_read_as_a_candidate_artifact(tmp_path):
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    _write_table(
        input_dir / "feature_table.csv",
        "feature_id,mz,rt_med,peak_width,S1,S2",
        [["f1", 1.0, 1.0, 0.5, 10, 10]],
    )
    output_dir = tmp_path / "candidate"
    output_dir.mkdir()
    result = collect_trial_quality(str(output_dir), input_dir=str(input_dir))

    assert all(fact["status"] == "unavailable" for fact in result.values())
    assert result["peak_width"]["value"] is None
