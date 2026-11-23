"""Optional metadata-aware feature grouping tests for the three XCMS pipelines.

The generated R code is never executed here. The Python planner returns the exact
per-file assignment that the R lookup performs by normalized sample identity, so a
renamed or reordered metadata/file set is observable behaviourally instead of by
matching source strings alone.

Covered contracts:
  * ``pooled`` keeps the legacy single-group R grouping and never emits metadata;
  * ``metadata_groups`` binds metadata-declared Group labels to the R-discovered files
    by normalized identity, excluding ``blank`` roles and preserving ``qc`` groups;
  * missing/duplicate/unknown identities, a null Group, an unknown role and an invalid
    scope fail before any R subprocess (no silent fallback to pooled grouping);
  * the shared grouping fragment is used by all three pipeline callers and escapes R
    string literals safely.
"""

import json
import re
import subprocess
import types
import shutil
from pathlib import Path

import pandas as pd
import pytest

from src.tools.XCMS import (
    _build_metadata_grouping,
    _normalize_sample_id,
    _render_grouping_r,
    _resolve_xcms_grouping,
    data_preprocessing_xcms_impl,
    peak_alignment_xcms_loess_peakgroups_impl,
    peak_alignment_xcms_obiwarp_impl,
)


@pytest.mark.integration
def test_metadata_grouping_fragment_runs_in_real_r_with_shuffled_files(tmp_path):
    if not shutil.which("Rscript"):
        pytest.skip("Real Rscript is unavailable")
    from src.tools._shared import _get_rscript

    metadata = _write_metadata(tmp_path / "metadata.csv", [
        {"Sample": "A.raw", "Group": 'G"one', "SampleType": "sample"},
        {"Sample": "B", "Group": "G2", "SampleType": "sample"},
        {"Sample": "Q", "Group": "Pool", "SampleType": "qc"},
        {"Sample": "BL", "Group": "Blank", "SampleType": "blank"},
        {"Sample": "Unused", "Group": "unused", "SampleType": "sample"},
    ])
    plan = _build_metadata_grouping(str(metadata), ["A.mzML", "B.mzML", "Q.mzML", "BL.mzML"])
    fragment = _render_grouping_r({"scope": "metadata_groups", "plan": plan, "audit": {}})
    output = tmp_path / "actual.csv"
    script = tmp_path / "grouping.R"
    script.write_text('mzml_files <- c("Q.mzML", "B.mzML", "BL.mzML", "A.mzML")\n'
                      'blank_pattern <- "does_not_match"\n' + fragment +
                      'write.csv(data.frame(file=basename(mzml_files),group=sample_groups), ' +
                      json.dumps(str(output)) + ', row.names=FALSE)\n')
    result = subprocess.run([_get_rscript(), str(script)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    actual = pd.read_csv(output).set_index("file")
    assert actual.loc["A.mzML", "group"] == 'G"one'
    assert actual.loc["B.mzML", "group"] == "G2"
    assert actual.loc["Q.mzML", "group"] == "Pool"
    assert pd.isna(actual.loc["BL.mzML", "group"])


def _write_metadata(path, rows):
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def _assigned_groups(plan):
    return {item["input_file"]: item["assigned_group"] for item in plan["assignments"]}


# ============================= identity normalization =============================


def test_normalize_sample_id_strips_directory_and_mzml_suffix():
    assert _normalize_sample_id("/runs/A/Sample-01.mzML") == "sample-01"
    assert _normalize_sample_id("Sample-01") == "sample-01"
    assert _normalize_sample_id("Sample-01.MZML") == "sample-01"
    # Only the acquisition suffix is stripped; other dots are part of the identity.
    assert _normalize_sample_id("Sample-01.v2") == "sample-01.v2"


# ============================= planner behaviour =============================


def test_metadata_grouping_aligns_by_identity_not_order(tmp_path):
    """Renamed/reordered metadata rows and a shuffled file list must not move groups."""
    meta = _write_metadata(tmp_path / "meta.csv", [
        {"Sample": "B", "Group": "KO", "SampleType": "sample"},
        {"Sample": "A", "Group": "WT", "SampleType": "sample"},
        {"Sample": "Q", "Group": "WT", "SampleType": "qc"},
        {"Sample": "BLK", "Group": "WT", "SampleType": "blank"},
    ])
    files = ["A.mzML", "Q.mzML", "BLK.mzML", "B.mzML"]
    plan = _build_metadata_grouping(str(meta), files)

    assert _assigned_groups(plan) == {
        "A.mzML": "WT", "Q.mzML": "WT", "BLK.mzML": None, "B.mzML": "KO"}
    records = {item["input_file"]: item for item in plan["assignments"]}
    assert records["Q.mzML"]["role"] == "qc"
    assert records["BLK.mzML"]["excluded_from_grouping"] is True
    assert plan["groups"] == ["KO", "WT"]
    assert plan["qc_groups"] == ["WT"]

    reordered = _build_metadata_grouping(str(meta), ["B.mzML", "BLK.mzML", "Q.mzML", "A.mzML"])
    assert _assigned_groups(reordered) == _assigned_groups(plan)


def test_metadata_identity_tolerates_paths_and_extension(tmp_path):
    meta = _write_metadata(tmp_path / "meta.csv", [
        {"Sample": "runs/A.mzML", "Group": "G1"},
        {"Sample": "b", "Group": "G2"},
    ])
    plan = _build_metadata_grouping(str(meta), ["A.mzML", "b.mzML"])
    assert [item["assigned_group"] for item in plan["assignments"]] == ["G1", "G2"]


def test_blank_pattern_is_limited_fallback_without_roles(tmp_path):
    meta = _write_metadata(tmp_path / "meta.csv", [
        {"Sample": "A", "Group": "G1"},
        {"Sample": "B", "Group": "G2"},
    ])
    plan = _build_metadata_grouping(str(meta), ["A.mzML", "B.mzML"])
    assert plan["role_source"] == "filename_blank_pattern"
    assert plan["metadata_blank_ids"] == []
    fragment = _render_grouping_r({"scope": "metadata_groups", "plan": plan, "audit": {}})
    assert "grep(blank_pattern, basename(mzml_files), ignore.case = TRUE)" in fragment
    assert "no role or group inference" in fragment


# ============================= pre-R validation =============================


def test_duplicate_metadata_identity_rejected(tmp_path):
    meta = _write_metadata(tmp_path / "meta.csv", [
        {"Sample": "A", "Group": "G1"},
        {"Sample": "A.mzML", "Group": "G2"},
    ])
    with pytest.raises(ValueError, match="duplicate normalized sample identity"):
        _build_metadata_grouping(str(meta), ["A.mzML"])


def test_missing_metadata_identity_rejected(tmp_path):
    meta = _write_metadata(tmp_path / "meta.csv", [{"Sample": "A", "Group": "G1"}])
    with pytest.raises(ValueError, match="no entry for input file"):
        _build_metadata_grouping(str(meta), ["A.mzML", "B.mzML"])


def test_superset_metadata_unused_rows_are_audited_for_subset_trials(tmp_path):
    meta = _write_metadata(tmp_path / "meta.csv", [
        {"Sample": "A", "Group": "G1"},
        {"Sample": "C", "Group": "G1"},
    ])
    plan = _build_metadata_grouping(str(meta), ["A.mzML"])
    assert plan["unused_metadata_ids"] == ["c"]
    assert plan["ordered_ids"] == ["a"]
    assert plan["groups"] == ["G1"]


def test_null_group_rejected(tmp_path):
    meta = _write_metadata(tmp_path / "meta.csv", [{"Sample": "A", "Group": ""}])
    with pytest.raises(ValueError, match="Group is missing/null"):
        _build_metadata_grouping(str(meta), ["A.mzML"])


def test_unknown_role_rejected(tmp_path):
    meta = _write_metadata(tmp_path / "meta.csv", [
        {"Sample": "A", "Group": "G1", "SampleType": "standard"},
    ])
    with pytest.raises(ValueError, match="unsupported SampleType/Role"):
        _build_metadata_grouping(str(meta), ["A.mzML"])


def test_invalid_scope_rejected(tmp_path):
    with pytest.raises(ValueError, match="Unsupported grouping_scope"):
        _resolve_xcms_grouping(None, "banana", str(tmp_path), "*.mzML", "Blank", 0.5, 2)


def test_metadata_groups_requires_metadata_csv(tmp_path):
    (tmp_path / "input").mkdir()
    with pytest.raises(ValueError, match="requires metadata_csv"):
        _resolve_xcms_grouping(
            None, "metadata_groups", str(tmp_path / "input"), "*.mzML", "Blank", 0.5, 2)


# ============================= R fragment rendering =============================


def test_pooled_scope_ignores_metadata_and_missing_input_dir(tmp_path):
    grouping = _resolve_xcms_grouping(
        str(tmp_path / "ignored.csv"), "pooled", str(tmp_path / "missing"), "*.mzML",
        "Blank", 0.25, 3)
    assert grouping["scope"] == "pooled"
    assert grouping["audit"]["requested_scope"] == "pooled"
    assert grouping["audit"]["actual_scope"] == "pooled"
    assert grouping["audit"]["thresholds"] == {"min_fraction": 0.25, "min_samples": 3}
    assert grouping["audit"]["group_dictionary"]["label_informed"] is False
    fragment = _render_grouping_r(grouping)
    assert "sample_groups <- rep(1L, length(mzml_files))" in fragment
    assert "sample_groups[blank_idx] <- NA_integer_" in fragment
    assert "normalize_sample_id" not in fragment
    assert "metadata" not in fragment.lower()


def test_metadata_fragment_binds_by_normalized_identity(tmp_path):
    meta = _write_metadata(tmp_path / "meta.csv", [
        {"Sample": "A", "Group": "WT"},
        {"Sample": "B", "Group": "KO"},
    ])
    plan = _build_metadata_grouping(str(meta), ["B.mzML", "A.mzML"])
    fragment = _render_grouping_r({"scope": "metadata_groups", "plan": plan, "audit": {}})
    # Values are safely quoted and keyed by the R-discovered file identity, not by a
    # Python listing order.
    assert 'metadata_ids <- c("a", "b")' in fragment
    assert 'metadata_groups_vec <- c("WT", "KO")' in fragment
    assert "tools::file_path_sans_ext(x)" in fragment
    assert "file_ids <- normalize_sample_id(basename(mzml_files))" in fragment
    assert "metadata_pos <- match(file_ids, metadata_ids)" in fragment
    assert "sample_groups <- metadata_groups_vec[metadata_pos]" in fragment
    assert "sample_groups[blank_idx] <- NA_character_" in fragment


def test_metadata_fragment_escapes_r_literals(tmp_path):
    meta = _write_metadata(tmp_path / "meta.csv", [
        {"Sample": 'A"quote', "Group": "G\\1"},
    ])
    plan = _build_metadata_grouping(str(meta), ['A"quote.mzML'])
    fragment = _render_grouping_r({"scope": "metadata_groups", "plan": plan, "audit": {}})
    assert 'metadata_ids <- c("a\\"quote")' in fragment      # quote is backslash-escaped
    assert 'metadata_groups_vec <- c("G\\\\1")' in fragment  # backslash is doubled for R


# ============================= pipeline integration (R mocked) =============================


def _capture_script(monkeypatch, tmp_path, impl, **overrides):
    """Run a pipeline with subprocess.run mocked and return the captured R script."""
    captured: dict = {}

    class _FakeRun:
        def __call__(self, argv, **kwargs):
            captured["argv"] = argv
            with open(argv[1], encoding="utf-8") as handle:
                captured["script"] = handle.read()
            root = Path(re.search(
                r'^output_dir <- "([^"]+)"', captured["script"], re.M).group(1))
            (root / "_provenance").mkdir(parents=True, exist_ok=True)
            (root / "feature_table.csv").write_text(
                "feature_id,mz,rt_med,S1,S2\nF1,100,10,1000,1100\n", encoding="utf-8")
            (root / "_provenance" / "feature_measurement_state.csv").write_text(
                "feature_id,S1,S2\nF1,detected,detected\n", encoding="utf-8")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _FakeRun())
    monkeypatch.setattr("src.tools.XCMS._get_rscript", lambda: "/fake/Rscript")
    params = {"input_dir": str(tmp_path / "input"), "output_dir": str(tmp_path / "out")}
    params.update(overrides)
    impl(**params)
    return captured


def _metadata_inputs(tmp_path):
    in_dir = tmp_path / "input"
    in_dir.mkdir(exist_ok=True)
    for name in ("WT1.mzML", "WT2.mzML", "KO1.mzML", "QC1.mzML", "BLK1.mzML"):
        (in_dir / name).write_text("", encoding="utf-8")
    meta = _write_metadata(tmp_path / "meta.csv", [
        {"Sample": "WT1", "Group": "WT", "SampleType": "sample"},
        {"Sample": "WT2", "Group": "WT", "SampleType": "sample"},
        {"Sample": "KO1", "Group": "KO", "SampleType": "sample"},
        {"Sample": "QC1", "Group": "WT", "SampleType": "qc"},
        {"Sample": "BLK1", "Group": "WT", "SampleType": "blank"},
    ])
    return in_dir, meta


def test_preprocessing_pooled_script_has_no_metadata(tmp_path, monkeypatch):
    captured = _capture_script(monkeypatch, tmp_path, data_preprocessing_xcms_impl)
    assert "sample_groups <- rep(1L, length(mzml_files))" in captured["script"]
    assert "metadata_ids" not in captured["script"]
    audit = json.loads((tmp_path / "out" / "grouping_audit.json").read_text(encoding="utf-8"))
    assert audit["requested_scope"] == "pooled"
    assert audit["actual_scope"] == "pooled"
    assert audit["group_dictionary"]["label_informed"] is False


def test_preprocessing_metadata_groups_script_and_audit(tmp_path, monkeypatch):
    _, meta = _metadata_inputs(tmp_path)
    captured = _capture_script(
        monkeypatch, tmp_path, data_preprocessing_xcms_impl,
        metadata_csv=str(meta), grouping_scope="metadata_groups")
    script = captured["script"]
    assert "metadata_ids <- c(" in script
    assert "metadata_groups_vec <- c(" in script
    assert "match(file_ids, metadata_ids)" in script
    assert "sample_groups <- metadata_groups_vec[metadata_pos]" in script

    audit = json.loads((tmp_path / "out" / "grouping_audit.json").read_text(encoding="utf-8"))
    assert audit["requested_scope"] == "metadata_groups"
    assert audit["actual_scope"] == "metadata_groups"
    assert audit["groups"] == ["KO", "WT"]
    assert audit["qc_support_group_boundary"] == ["WT"]
    assert audit["blank_source"] == "metadata_role:blank"
    processing = json.loads((tmp_path / "out" / "_provenance" / "processing_audit.json").read_text())
    assert processing["operations"][0]["xcms_grouping_scope"] == "metadata_groups"
    assert audit["group_dictionary"]["label_informed"] is True
    assert audit["group_dictionary"]["independent_raw_chain_validation"] is False
    by_file = {item["input_file"]: item for item in audit["samples"]}
    assert by_file["KO1.mzML"]["assigned_group"] == "KO"
    assert by_file["QC1.mzML"]["assigned_group"] == "WT"
    assert by_file["BLK1.mzML"]["excluded_from_grouping"] is True


@pytest.mark.parametrize("impl", [
    peak_alignment_xcms_obiwarp_impl,
    peak_alignment_xcms_loess_peakgroups_impl,
])
def test_alignment_pipelines_share_metadata_grouping(tmp_path, monkeypatch, impl):
    _, meta = _metadata_inputs(tmp_path)
    captured = _capture_script(
        monkeypatch, tmp_path, impl,
        metadata_csv=str(meta), grouping_scope="metadata_groups")
    assert "sample_groups <- metadata_groups_vec[metadata_pos]" in captured["script"]
    audit = json.loads((tmp_path / "out" / "grouping_audit.json").read_text(encoding="utf-8"))
    assert audit["actual_scope"] == "metadata_groups"
    assert audit["groups"] == ["KO", "WT"]


class _ForbiddenRun:
    def __init__(self):
        self.called = False

    def __call__(self, *args, **kwargs):
        self.called = True
        raise AssertionError("R must not run when metadata validation fails")


def test_metadata_groups_without_metadata_fails_before_r(tmp_path, monkeypatch):
    (tmp_path / "input").mkdir()
    forbidden = _ForbiddenRun()
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr("src.tools.XCMS._get_rscript", lambda: "/fake/Rscript")
    with pytest.raises(ValueError, match="requires metadata_csv"):
        data_preprocessing_xcms_impl(
            input_dir=str(tmp_path / "input"), output_dir=str(tmp_path / "out"),
            grouping_scope="metadata_groups")
    assert forbidden.called is False


def test_metadata_groups_missing_actual_input_identity_fails_before_r(tmp_path, monkeypatch):
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    (in_dir / "A.mzML").write_text("", encoding="utf-8")
    meta = _write_metadata(tmp_path / "meta.csv", [
        {"Sample": "GHOST", "Group": "G1"},
    ])
    forbidden = _ForbiddenRun()
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr("src.tools.XCMS._get_rscript", lambda: "/fake/Rscript")
    with pytest.raises(ValueError, match="no entry for input file"):
        data_preprocessing_xcms_impl(
            input_dir=str(in_dir), output_dir=str(tmp_path / "out"),
            metadata_csv=str(meta), grouping_scope="metadata_groups")
    assert forbidden.called is False
