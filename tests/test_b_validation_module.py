from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from src.tools.statistics.validation.permutation_design import (
    assess_subject_permutation_eligibility,
    require_permutation_eligibility,
)
from src.tools.statistics.validation.plsda_fold import run_plsda_fold_validation


def test_paired_subjects_stay_in_one_fold_using_producer_assignment():
    from src.tools.ropls_plsda import _subject_folds

    labels = np.array(["A", "B"] * 6, dtype=object)
    subjects = [f"P{i}" for i in range(6) for _ in range(2)]
    folds = _subject_folds(labels, subjects, n_folds=3, seed=19)
    for subject in set(subjects):
        positions = [i for i, value in enumerate(subjects) if value == subject]
        assert len(set(folds[positions].tolist())) == 1


def test_paired_permutation_uses_existing_exchangeability_rule():
    samples = [f"S{i}" for i in range(8)]
    subjects = {sample: f"P{i // 2}" for i, sample in enumerate(samples)}
    labels = ["A", "B"] * 4

    result = assess_subject_permutation_eligibility(
        labels, samples, subjects, declared_exchangeable=True
    )
    assert result["status"] == "applicable"
    assert result["mode"] == "within_subject"
    assert require_permutation_eligibility(
        labels, samples, subjects, declared_exchangeable=True
    ) == result


def test_undeclared_permutation_is_blocked_and_require_raises():
    samples = ["a1", "a2", "b1", "b2"]
    subjects = {"a1": "a", "a2": "a", "b1": "b", "b2": "b"}
    labels = ["A", "B", "A", "B"]
    result = assess_subject_permutation_eligibility(
        labels, samples, subjects, declared_exchangeable=False
    )
    assert result["status"] == "blocked"
    with pytest.raises(ValueError, match="not declared"):
        require_permutation_eligibility(
            labels, samples, subjects, declared_exchangeable=False
        )


def test_invalid_subject_mapping_is_rejected():
    with pytest.raises(ValueError, match="missing sample IDs"):
        assess_subject_permutation_eligibility(
            ["A", "B"], ["s1", "s2"], {"s1": "p1"},
            declared_exchangeable=True,
        )
    with pytest.raises(ValueError, match="missing sample IDs"):
        assess_subject_permutation_eligibility(
            ["A"], ["s1"], {"s1": None}, declared_exchangeable=True,
        )


def test_adapter_forwards_subject_design_and_records_audit(tmp_path, monkeypatch):
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({
        "Sample": ["s1", "s2"], "Role": ["sample", "sample"],
        "Group": ["A", "B"], "Subject": ["p1", "p1"], "Time": ["t0", "t1"],
    }).to_csv(metadata, index=False)
    output = tmp_path / "output"
    output.mkdir()
    observed = {}

    def fake_producer(output_dir, **kwargs):
        observed.update(kwargs)
        return {"available": True, "split_unit": "subject", "n_permutations_valid": 0}

    monkeypatch.setattr(
        "src.tools.plsda_validation.run_fold_preprocessing_validation", fake_producer
    )
    result = run_plsda_fold_validation(
        str(output), metadata_csv=str(metadata), input_dir=str(tmp_path),
        subject_column="Subject", time_column="Time", n_permutations=0,
    )
    assert observed["subject_column"] == "Subject"
    assert observed["subject_permutation_exchangeable"] is False
    assert result["status"] == "available"
    audit = json.loads((output / "plsda_validation_module_audit.json").read_text())
    assert audit["declared_design"] == {
        "subject_column": "Subject", "time_column": "Time", "group_column": "Group",
        "split_unit": "subject", "subject_permutation_exchangeable": False,
    }


def test_time_requires_subject_and_group_column_is_fixed(tmp_path):
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["s1"], "Role": ["sample"], "Group": ["A"], "Time": ["t0"]}).to_csv(
        metadata, index=False
    )
    with pytest.raises(ValueError, match="requires subject_column"):
        run_plsda_fold_validation(
            str(tmp_path / "output"), metadata_csv=str(metadata), time_column="Time"
        )
    with pytest.raises(ValueError, match="requires metadata column 'Group'"):
        run_plsda_fold_validation(
            str(tmp_path / "output"), metadata_csv=str(metadata), group_column="Condition"
        )


def test_adapter_preserves_producer_failure_and_does_not_write_success_audit(tmp_path, monkeypatch):
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["s1"], "Role": ["sample"], "Group": ["A"]}).to_csv(metadata, index=False)
    output = tmp_path / "output"
    output.mkdir()

    def fail(*args, **kwargs):
        raise RuntimeError("R/ropls failed")

    monkeypatch.setattr("src.tools.plsda_validation.run_fold_preprocessing_validation", fail)
    with pytest.raises(RuntimeError, match="R/ropls failed"):
        run_plsda_fold_validation(str(output), metadata_csv=str(metadata))
    assert not (output / "plsda_validation_module_audit.json").exists()
