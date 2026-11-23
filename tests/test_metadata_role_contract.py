"""Metadata roles must mean the same thing to A, B and KNN preprocessing."""

import numpy as np
import pandas as pd
import pytest

from agent_b.artifact_bridge import inspect_metadata_design
from agent_b.preflight import prepare_execution_plan
from plan.inspect_data import metadata_facts
from src.tools.step6_missing_value_imputation import (
    feature_filtering_and_missing_value_imputation_KNN_impl as run_knn,
    fit_feature_preprocessor,
    transform_feature_preprocessor,
)


SAMPLES = ["A1", "A2", "B1", "Q1", "Blank1"]
CONFIG = dict(min_presence=.8, intensity_filter=False, background_ratio_filter=False,
              n_neighbors=1, neighbor_scope="sample_only", presence_scope="any_group")


def inputs(tmp_path, role_column="Role"):
    frame = pd.DataFrame({
        "feature_id": ["common", "group_specific"], "mz": [100., 200.],
        "rt_med": [1., 2.], "A1": [1., 10.], "A2": [2., 20.],
        "B1": [1.1, np.nan], "Q1": [1.1, 999.], "Blank1": [1.1, 999.],
    })
    metadata = pd.DataFrame({"Sample": SAMPLES, "Group": ["A", "A", "B", "QC", "Blank"],
                             role_column: ["sample", "sample", "sample", "QC", "blank"]})
    source = tmp_path / "features.csv"
    meta = tmp_path / "metadata.csv"
    frame.to_csv(source, index=False)
    metadata.to_csv(meta, index=False)
    return frame, metadata, source, meta


def plan():
    return {"goal": "preprocess", "plot_specs": [], "steps": [
        {"step_number": 1, "stage": "feature_detection", "tools": ["data_preprocessing_xcms"],
         "description": "Extract features", "mode": "sequential", "input_filename": "mzml",
         "output_filename": "not_yet_materialized_features"},
        {"step_number": 2, "stage": "missing_value_imputation",
         "tools": ["feature_filtering_and_missing_value_imputation_knn"],
         "description": "Preprocess", "mode": "sequential",
         "input_filename": "not_yet_materialized_features", "output_filename": "imputed",
         "tool_parameters": {"feature_filtering_and_missing_value_imputation_knn": dict(CONFIG)}},
    ]}


def acquisitions(tmp_path):
    raw = tmp_path / "mzml"
    raw.mkdir()
    for sample in SAMPLES:
        (raw / f"{sample}.mzML").write_text('<mzML><spectrum><cvParam accession="MS:1000511" value="1"/></spectrum></mzML>')
    return raw


@pytest.mark.parametrize("role_column", ["Role", "SampleType", "role", "sample_type"])
def test_role_aliases_preserve_knn_donor_and_group_filter_semantics(tmp_path, role_column):
    frame, metadata, source, meta = inputs(tmp_path, role_column)
    original_metadata = meta.read_bytes()
    target = tmp_path / "processed"
    run_knn(str(source), str(target), metadata_csv=str(meta), **CONFIG)
    actual = pd.read_csv(target / "feature_table_filtered_imputed.csv").set_index("feature_id")

    assert actual.index.tolist() == ["common", "group_specific"]
    assert "Blank1" not in actual.columns
    assert actual.loc["group_specific", "B1"] == pytest.approx(10.)
    assert actual.loc["group_specific", "Q1"] == 999.
    fitted = fit_feature_preprocessor(frame, SAMPLES, metadata=metadata, config=CONFIG)
    assert fitted["donor_samples"] == ["A1", "A2", "B1"]
    transformed, audit = transform_feature_preprocessor(fitted, frame, ["A1", "A2", "B1", "Q1"])
    assert audit["donor_samples"] == ["A1", "A2", "B1"]
    pd.testing.assert_frame_equal(
        transformed.set_index("feature_id")[["A1", "A2", "B1", "Q1"]],
        actual[["A1", "A2", "B1", "Q1"]],
    )
    assert meta.read_bytes() == original_metadata


def test_a_facts_and_b_preflight_accept_the_same_role_metadata_before_peak_extraction(tmp_path):
    _, _, _, meta = inputs(tmp_path)
    design = inspect_metadata_design(str(meta))
    facts = metadata_facts(str(meta))
    assert design["biological_groups"] == facts["replicates"]["value"] == {"A": 2, "B": 1}
    assert facts["sample_roles"]["value"] == dict(zip(SAMPLES, ["sample", "sample", "sample", "qc", "blank"]))
    document = plan()
    execution, _ = prepare_execution_plan(document, data_path=str(acquisitions(tmp_path)),
                                           metadata_path=str(meta))
    assert [step["stage"] for step in execution["steps"]] == ["feature_detection", "missing_value_imputation"]


def test_explicit_role_column_overrides_auto_alias_without_changing_metadata():
    from src.metadata_roles import resolve_metadata_roles

    metadata = pd.DataFrame({"Sample": ["A1"], "SampleType": ["QC"], "Role": ["sample"]})
    original = metadata.copy(deep=True)
    roles, sample_column, role_column = resolve_metadata_roles(metadata, ["A1"], role_column="Role")
    assert (roles, sample_column, role_column) == ({"A1": "sample"}, "Sample", "Role")
    pd.testing.assert_frame_equal(metadata, original)


def test_is_qc_supplements_default_roles_but_cannot_override_explicit_binding():
    from src.metadata_roles import resolve_metadata_roles

    metadata = pd.DataFrame({"Sample": ["A1", "Q1"], "Role": ["sample", "sample"],
                             "is_qc": [False, True]})
    default_roles, _, _ = resolve_metadata_roles(metadata, ["A1", "Q1"])
    explicit_roles, _, _ = resolve_metadata_roles(metadata, ["A1", "Q1"], role_column="Role")
    assert default_roles == {"A1": "sample", "Q1": "qc"}
    assert explicit_roles == {"A1": "sample", "Q1": "sample"}


def test_boolean_is_qc_alone_cannot_prove_biological_roles(tmp_path):
    from src.metadata_roles import resolve_metadata_roles, roles_for_columns

    _, metadata, source, meta = inputs(tmp_path)
    metadata = metadata.drop(columns="Role")
    metadata["is_qc"] = [False, False, False, True, False]
    metadata.to_csv(meta, index=False)
    roles, _, role_column = resolve_metadata_roles(metadata, SAMPLES)
    assert roles is None
    assert role_column is None
    assert roles_for_columns(SAMPLES, roles)[1] == SAMPLES
    explicit_roles, _, _ = resolve_metadata_roles(metadata, SAMPLES, role_column="is_qc")
    assert roles_for_columns(SAMPLES, explicit_roles)[1] == SAMPLES
    with pytest.raises(ValueError, match="role|角色|SampleType"):
        run_knn(str(source), str(tmp_path / "refused_boolean"), metadata_csv=str(meta), **CONFIG)


def test_a_boolean_qc_flag_alone_does_not_create_biological_or_control_roles(tmp_path):
    _, metadata, _, meta = inputs(tmp_path)
    metadata = metadata.drop(columns="Role")
    metadata["is_qc"] = [False, False, False, True, False]
    metadata.to_csv(meta, index=False)

    design = inspect_metadata_design(str(meta))

    assert design["roles"] == {"unknown": len(SAMPLES)}
    assert design["biological_groups"] == {}


def test_b_rejects_all_qc_metadata_for_default_knn_before_peak_extraction(tmp_path):
    _, metadata, _, meta = inputs(tmp_path)
    metadata["Role"] = "QC"
    metadata.to_csv(meta, index=False)
    document = plan()
    document["steps"][1]["tool_parameters"]["feature_filtering_and_missing_value_imputation_knn"] = {}

    with pytest.raises(ValueError, match="sample|生物"):
        prepare_execution_plan(document, data_path=str(acquisitions(tmp_path)), metadata_path=str(meta))


def test_b_rejects_explicit_qc_filter_with_only_one_qc_before_peak_extraction(tmp_path):
    _, _, _, meta = inputs(tmp_path)
    document = plan()
    document["steps"][1]["tool_parameters"]["feature_filtering_and_missing_value_imputation_knn"] = {"qc_rsd_max": .2}

    with pytest.raises(ValueError, match="至少 2|at least 2"):
        prepare_execution_plan(document, data_path=str(acquisitions(tmp_path)), metadata_path=str(meta))


@pytest.mark.parametrize("invalid", ["explicit_column", "unknown_role", "duplicate_sample"])
def test_strict_knn_rejects_ambiguous_or_invalid_roles(tmp_path, invalid):
    _, metadata, source, meta = inputs(tmp_path)
    kwargs = {"role_column": "Role"}
    if invalid == "explicit_column":
        kwargs["role_column"] = "DoesNotExist"
    elif invalid == "unknown_role":
        metadata.loc[0, "Role"] = "unknown"
    else:
        duplicate = metadata.iloc[[0]].copy()
        duplicate["Sample"] = "A1.mzML"
        metadata = pd.concat([metadata, duplicate], ignore_index=True)
    metadata.to_csv(meta, index=False)
    with pytest.raises(ValueError):
        run_knn(str(source), str(tmp_path / "refused"), metadata_csv=str(meta), **CONFIG, **kwargs)


@pytest.mark.parametrize("invalid", ["missing_role", "unknown_role"])
def test_b_rejects_missing_roles_even_when_upstream_peak_table_does_not_exist(tmp_path, invalid):
    _, metadata, _, meta = inputs(tmp_path)
    if invalid == "missing_role":
        metadata = metadata.drop(columns="Role")
    else:
        metadata.loc[0, "Role"] = "unknown"
    metadata.to_csv(meta, index=False)
    with pytest.raises(ValueError, match="role|角色|SampleType"):
        prepare_execution_plan(plan(), data_path=str(acquisitions(tmp_path)), metadata_path=str(meta))
