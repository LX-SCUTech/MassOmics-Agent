"""Metadata coverage follows the selected acquisition scope, never nested datasets."""
from copy import deepcopy

import pytest

from agent_b.preflight import (
    _infer_blank_pattern,
    _statistics_input_finiteness,
    _validate_metadata_coverage,
    prepare_execution_plan,
)
from plan.inspect_data import detect
from src.acquisition_inputs import acquisition_inputs


def _metadata(path, samples):
    path.write_text("Sample,Group,SampleType\n" + "".join(
        f"{sample},A,{role}\n" for sample, role in samples))
    return path


def _raw(path):
    path.write_bytes(b"Finnigan Xcalibur Thermo raw fixture")
    return path


def test_tea_sized_scope_does_not_collect_nested_foreign_acquisitions_or_tables(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    samples = [(f"Tea_{i}", "sample") for i in range(15)]
    samples += [(f"QC_{i}", "qc") for i in range(5)]
    samples += [(f"BK_{i}", "blank") for i in range(11)]
    for sample, _role in samples:
        _raw(raw / f"{sample}.raw")
    foreign = raw / "independent_dataset"
    foreign.mkdir()
    _raw(foreign / "CSHneg_020621_1411.raw")
    (foreign / "feature_table.csv").write_text("feature_id,mz,rt_med,FOREIGN\nf,100,1,3\n")
    meta = _metadata(tmp_path / "metadata.csv", samples)
    result = _validate_metadata_coverage(str(raw), str(meta), acquisition_scope=True)
    assert result["raw_files"] == 31
    assert result["biological_samples_checked"] == 15
    assert result["discovery_scope"] == "direct_children"
    assert not any("independent_dataset" in path for path in result["input_paths"])
    files, _overall = detect(str(raw))
    discovered = {entry["path"] for entry in files if entry["stage"] in {"raw", "converted"}}
    assert discovered == {p.name for p in acquisition_inputs(raw)}


def test_unlabeled_biological_sample_in_the_selected_scope_still_fails(tmp_path):
    _raw(tmp_path / "S1.raw")
    _raw(tmp_path / "S2.raw")
    meta = _metadata(tmp_path / "metadata.csv", [("S1", "sample")])
    with pytest.raises(ValueError, match="S2"):
        _validate_metadata_coverage(str(tmp_path), str(meta), acquisition_scope=True)


def test_one_explicit_raw_file_does_not_expand_to_siblings(tmp_path):
    selected = _raw(tmp_path / "S1.raw")
    _raw(tmp_path / "unselected.raw")
    meta = _metadata(tmp_path / "metadata.csv", [("S1", "sample")])
    assert acquisition_inputs(selected) == [selected]
    result = _validate_metadata_coverage(str(selected), str(meta), acquisition_scope=True)
    assert result["raw_files"] == 1 and result["discovery_scope"] == "explicit_file"


@pytest.mark.parametrize("suffix", [".d", ".raw", ".wiff"])
def test_vendor_containers_are_atomic_including_an_explicit_container(tmp_path, suffix):
    source = tmp_path / f"S1{suffix}"
    source.mkdir()
    _raw(source / "internal_fragment.raw")
    (source / "feature_table.csv").write_text("not,a,sample,matrix\n")
    meta = _metadata(tmp_path / "metadata.csv", [("S1", "sample")])
    assert acquisition_inputs(tmp_path) == [source]
    for selected in (tmp_path, source):
        result = _validate_metadata_coverage(str(selected), str(meta), acquisition_scope=True)
        assert result["raw_files"] == 1
        assert result["input_paths"] == [str(source)]


def test_no_direct_samples_never_borrows_a_nested_dataset(tmp_path):
    root = tmp_path / "raw"
    source = root / "selected_subdirectory"
    source.mkdir(parents=True)
    _raw(source / "S1.raw")
    meta = _metadata(tmp_path / "metadata.csv", [("S1", "sample")])
    assert acquisition_inputs(root) == []
    with pytest.raises(ValueError, match="仅检查直接成员"):
        _validate_metadata_coverage(str(root), str(meta), acquisition_scope=True)
    assert _validate_metadata_coverage(str(root), str(meta))["status"] == "not_checked"
    # Explicit selection makes that directory the dataset, without a special-case name.
    assert _validate_metadata_coverage(str(source), str(meta), acquisition_scope=True)["raw_files"] == 1


def test_blank_filename_fallback_uses_the_same_selected_scope(tmp_path):
    _raw(tmp_path / "Blank-1.raw")
    nested = tmp_path / "other"
    nested.mkdir()
    _raw(nested / "Solvent-1.raw")
    assert _infer_blank_pattern(str(tmp_path), "") == (r"Blank\-", "raw_filename_blank_prefix")


def test_acquisition_stage_does_not_treat_a_stale_table_as_its_input(tmp_path):
    _raw(tmp_path / "S1.raw")
    (tmp_path / "feature_table.csv").write_text("feature_id,mz,rt_med,FOREIGN\nf,100,1,2\n")
    meta = _metadata(tmp_path / "metadata.csv", [("S1", "sample")])
    plan = {"goal": "convert selected acquisitions", "steps": [{"step_number": 1,
        "stage": "data_conversion", "tools": ["data_transformation_proteowizard"],
        "input_filename": str(tmp_path), "output_filename": "future_converted",
        "mode": "sequential"}]}
    before = deepcopy(plan)
    prepared, _changes = prepare_execution_plan(plan, data_path=str(tmp_path), metadata_path=str(meta))
    assert prepared["preflight"]["metadata_coverage"]["raw_files"] == 1
    assert plan == before


def test_real_matrix_columns_remain_strict_even_with_other_raw_files(tmp_path):
    (tmp_path / "feature_table.csv").write_text("feature_id,mz,rt_med,S1,S2\nf,100,1,2,3\n")
    _raw(tmp_path / "S1.raw")
    meta = _metadata(tmp_path / "metadata.csv", [("S1", "sample")])
    with pytest.raises(ValueError, match="样本未在 metadata 中标注.*s2"):
        _validate_metadata_coverage(str(tmp_path), str(meta))


def test_future_statistics_input_does_not_gain_a_matrix_from_the_raw_root(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    nested = raw / "other_dataset"
    nested.mkdir()
    (nested / "feature_table.csv").write_text("feature_id,mz,rt_med,FOREIGN\nf,100,1,2\n")
    future = str(tmp_path / "not_produced")
    statistics = {"input_filename": future, "tools": ["statistical_analysis_simca"],
                  "tool_parameters": {"statistical_analysis_simca": {}}}
    status, _detail = _statistics_input_finiteness(statistics, str(raw), {future})
    assert status == "unknown"
