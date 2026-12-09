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
                             role_column: ["sample", "sample", "sample", "QC", "blank"],
                             "InjectionOrder": [2, 3, 4, 1, 5]})
    source = tmp_path / "features.csv"
    meta = tmp_path / "metadata.csv"
    frame.to_csv(source, index=False)
    metadata.to_csv(meta, index=False)
    return frame, metadata, source, meta


def plan(metadata_path):
    """Current public 01 -> fixed QC-RLSC 02 contract; private KNN tests stay separate."""
    return {"goal": "preprocess", "plot_specs": [], "steps": [
        {"step_number": 1, "stage": "feature_detection", "tools": ["ms_preprocessing_xcms"],
         "description": "Extract features", "mode": "sequential", "input_filename": "mzml",
         "output_filename": "not_yet_materialized_features"},
        {"step_number": 2, "stage": "statistical_analysis",
         "tools": ["pre_statistics_qc_pipeline"],
         "description": "QC-RLSC preprocessing", "mode": "sequential",
         "input_filename": ["not_yet_materialized_features", str(metadata_path)],
         "output_filename": "processed",
         "tool_parameters": {"pre_statistics_qc_pipeline": {
             "recipe": "qc_rlsc_v1", "contrast_id": "A_vs_B"}}},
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
    # Add two real QC rows so the current recipe has three QCs and endpoint coverage.
    metadata = pd.read_csv(meta)
    metadata = pd.concat([metadata, pd.DataFrame({
        "Sample": ["Q2", "Q3"], "Group": ["QC", "QC"], "Role": ["QC", "QC"],
        "InjectionOrder": [6, 7]})], ignore_index=True)
    metadata.to_csv(meta, index=False)
    document = plan(meta)
    execution, _ = prepare_execution_plan(document, data_path=str(acquisitions(tmp_path)),
                                           metadata_path=str(meta))
    assert [step["stage"] for step in execution["steps"]] == ["feature_detection", "statistical_analysis"]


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
    document = plan(meta)

    with pytest.raises(ValueError, match="sample|生物"):
        prepare_execution_plan(document, data_path=str(acquisitions(tmp_path)), metadata_path=str(meta))


def test_b_rejects_explicit_qc_filter_with_only_one_qc_before_peak_extraction(tmp_path):
    _, _, _, meta = inputs(tmp_path)
    document = plan(meta)
    # Current QC-RLSC always requires three QC samples; no retired qc_rsd_max option.

    with pytest.raises(ValueError, match="至少 3|at least 3"):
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
        prepare_execution_plan(plan(meta), data_path=str(acquisitions(tmp_path)), metadata_path=str(meta))


def _batch_preflight_plan(tmp_path, invalid=None):
    metadata = pd.DataFrame({"Sample": ["A1", "A2", "B1", "B2"],
                             "Role": ["sample"] * 4, "Group": ["A", "A", "B", "B"],
                             "Batch": ["first", "second", "first", "second"]})
    values = {"contrast_id": "A_vs_B", "batch_column": "Batch", "group_column": "Group",
              "batch_effect_assumption": "multiplicative", "batch_effect_evidence": "observed batch shift"}
    if invalid == "missing_role":
        metadata = metadata.drop(columns="Role")
    elif invalid == "unknown_role":
        metadata.loc[0, "Role"] = "unknown"
    elif invalid == "missing_batch_column":
        values["batch_column"] = "absent"
    elif invalid == "missing_group_column":
        values["group_column"] = "absent"
    elif invalid == "missing_batch_label":
        metadata.loc[0, "Batch"] = None
    elif invalid == "missing_group_label":
        metadata.loc[0, "Group"] = None
    elif invalid == "single_batch":
        metadata["Batch"] = "first"
    elif invalid == "confounded":
        metadata["Batch"] = metadata["Group"]
    elif invalid == "missing_evidence":
        values["batch_effect_evidence"] = " "
    meta = tmp_path / "batch_metadata.csv"
    metadata.to_csv(meta, index=False)
    name = "pre_statistics_batch_pipeline"
    values["metadata_csv"] = str(meta)
    document = {"goal": "Prepare an explicit batch design", "steps": [{
        "step_number": 1, "stage": "statistical_analysis", "tools": [name],
        "input_filename": ["future_features", str(meta)], "output_filename": "prepared",
        "tool_parameters": {name: values}}]}
    return document, meta


@pytest.mark.parametrize("invalid", ["missing_role", "unknown_role", "missing_batch_column",
    "missing_group_column", "missing_batch_label", "missing_group_label", "single_batch",
    "confounded", "missing_evidence"])
@pytest.mark.parametrize("boundary", ["a", "b"])
def test_batch_metadata_prerequisites_are_checked_by_a_and_b(tmp_path, invalid, boundary):
    from copy import deepcopy
    from plan.validate_tools import _metadata_role_errors

    document, meta = _batch_preflight_plan(tmp_path, invalid)
    before = deepcopy(document)
    if boundary == "a":
        errors = _metadata_role_errors(document, {"sample_roles": {"source": str(meta)}})
        assert errors, (invalid, errors)
    else:
        with pytest.raises(ValueError):
            prepare_execution_plan(document, metadata_path=str(meta))
    assert document == before


@pytest.mark.parametrize("include_blank", [False, True])
def test_valid_batch_design_passes_a_and_b_without_a_materialized_matrix(tmp_path, include_blank):
    from copy import deepcopy
    from plan.validate_tools import _metadata_role_errors

    document, meta = _batch_preflight_plan(tmp_path)
    if include_blank:
        metadata = pd.read_csv(meta)
        metadata = pd.concat([metadata, pd.DataFrame({"Sample": ["Blank1"], "Role": ["blank"],
            "Group": ["Blank"], "Batch": ["blank_only"]})], ignore_index=True)
        metadata.to_csv(meta, index=False)
    before_metadata = meta.read_bytes()
    before = deepcopy(document)
    assert _metadata_role_errors(document, {"sample_roles": {"source": str(meta)}}) == []
    prepared, _ = prepare_execution_plan(document, metadata_path=str(meta))
    assert prepared["steps"] == document["steps"]
    assert document == before
    assert meta.read_bytes() == before_metadata


@pytest.mark.parametrize("invalid", ["missing_order", "nonfinite_order", "duplicate_order",
    "uncovered_start", "uncovered_end", "multiple_batches", "missing_batch_column"])
def test_qc_existing_preflight_rejects_metadata_prerequisites(tmp_path, invalid):
    from copy import deepcopy

    _, _, _, meta = inputs(tmp_path)
    metadata = pd.read_csv(meta)
    metadata = pd.concat([metadata, pd.DataFrame({
        "Sample": ["Q2", "Q3"], "Group": ["QC", "QC"], "Role": ["qc", "qc"],
        "InjectionOrder": [6, 7]})], ignore_index=True)
    if invalid == "missing_order":
        metadata = metadata.drop(columns="InjectionOrder")
    elif invalid == "nonfinite_order":
        metadata["InjectionOrder"] = metadata["InjectionOrder"].astype(float)
        metadata.loc[0, "InjectionOrder"] = float("inf")
    elif invalid == "duplicate_order":
        metadata.loc[0, "InjectionOrder"] = 1
    elif invalid == "uncovered_start":
        metadata.loc[0, "InjectionOrder"] = 0
    elif invalid == "uncovered_end":
        metadata.loc[0, "InjectionOrder"] = 8
    elif invalid == "multiple_batches":
        metadata["Batch"] = ["first"] * (len(metadata) - 1) + ["second"]
    metadata.to_csv(meta, index=False)
    document = plan(meta)
    if invalid in {"multiple_batches", "missing_batch_column"}:
        document["steps"][1]["tool_parameters"]["pre_statistics_qc_pipeline"]["batch_column"] = "Batch"
    before = deepcopy(document)
    with pytest.raises(ValueError, match="QC-RLSC metadata_precondition"):
        prepare_execution_plan(document, metadata_path=str(meta))
    assert document == before


@pytest.mark.parametrize("invalid", ["missing_role", "unknown_role"])
def test_a_qc_metadata_roles_are_required_with_default_parameters(tmp_path, invalid):
    from plan.validate_tools import _metadata_role_errors

    _, metadata, _, meta = inputs(tmp_path)
    if invalid == "missing_role":
        metadata = metadata.drop(columns="Role")
    else:
        metadata.loc[0, "Role"] = "unknown"
    metadata.to_csv(meta, index=False)
    assert _metadata_role_errors(plan(meta), {"sample_roles": {"source": str(meta)}})


@pytest.mark.parametrize("tool", ["pre_statistics_qc_pipeline", "pre_statistics_batch_pipeline"])
@pytest.mark.parametrize("parameter,value", [
    ("recipe", "other_v1"), ("zero_policy", "add_constant"), ("scaling", "pareto"),
    ("presence_scope", "unknown"), ("missing_value_policy", "unknown"), ("contrast_id", " "),
])
@pytest.mark.parametrize("boundary", ["a", "mcp", "b"])
def test_six_step_recipe_parameters_rejected_before_execution(tmp_path, tool, parameter, value, boundary):
    from copy import deepcopy
    from plan.validate_tools import validate_plan, validate_mcp_plan

    document, meta = _batch_preflight_plan(tmp_path)
    if tool == "pre_statistics_qc_pipeline":
        _, metadata, _, meta = inputs(tmp_path)
        metadata = pd.concat([metadata, pd.DataFrame({"Sample": ["Q2", "Q3"],
            "Role": ["qc", "qc"], "Group": ["QC", "QC"], "InjectionOrder": [6, 7]})], ignore_index=True)
        metadata.to_csv(meta, index=False)
        document = plan(meta)
        document["steps"] = [document["steps"][1]]
    document["steps"][0]["tool_parameters"][tool][parameter] = value
    before = deepcopy(document)
    if boundary == "b":
        with pytest.raises(ValueError):
            prepare_execution_plan(document, metadata_path=str(meta))
    else:
        validate = validate_plan if boundary == "a" else validate_mcp_plan
        errors = validate(document, data_profile={"sample_roles": {"source": str(meta)}})
        assert any(row.get("parameter") == parameter for row in errors), errors
    assert document == before
