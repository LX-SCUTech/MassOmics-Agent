"""State evidence availability is distinct from measured values and negatives."""
import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from agent_b.preflight import prepare_execution_plan
from plan.inspect_data import statistical_numeric_facts
from plan.validate_tools import _preprocessing_state_errors
from src.measurement_provenance import (bound_preprocessing_state_facts,
    load_measurement_state, matrix_measurement_state_facts, write_measurement_provenance)
from src.tool_capabilities import preprocessing_state_precondition_issues
from src.tool_capabilities import statistical_data_precondition_issues
from src.tools.step6_missing_value_imputation import feature_filtering_and_missing_value_imputation_KNN_impl as knn


def fixture(tmp_path, states=None):
    source = tmp_path / "feature_table.csv"
    frame = pd.DataFrame({"feature_id": ["F1", "F2"], "mz": [100., 200.],
        "rt_med": [10., 20.], "S1": [0., 20.], "S2": [10., 25.],
        "Q1": [2., 3.], "Q2": [4., 5.]})
    frame.to_csv(source, index=False)
    meta = tmp_path / "metadata.csv"
    meta.write_text("Sample,Group,SampleType\nS1,A,sample\nS2,B,sample\nQ1,QC,qc\nQ2,QC,qc\n")
    if states is not None:
        sf = pd.DataFrame(states, index=frame.feature_id, columns=["S1", "S2", "Q1", "Q2"])
        write_measurement_provenance(frame, list(sf.columns), tmp_path,
            source_path=str(source), states=sf, namespace="native")
    return source, meta


def step(source, parameters):
    name = "feature_filtering_and_missing_value_imputation_knn"
    return {"step_number": 1, "stage": "missing_value_imputation", "tools": [name],
        "input_filename": str(source), "output_filename": "filtered",
        "mode": "sequential", "tool_parameters": {name: parameters}}


def current_recipe_fixture(tmp_path, states):
    """Current 02 recipe input; independent of the private KNN fixtures below."""
    source, meta = fixture(tmp_path)
    frame = pd.read_csv(source)
    frame["Q3"] = [6., 7.]
    frame.to_csv(source, index=False)
    meta.write_text("Sample,Group,SampleType,InjectionOrder\n"
                    "Q1,QC,qc,1\nS1,A,sample,2\nQ2,QC,qc,3\n"
                    "S2,B,sample,4\nQ3,QC,qc,5\n")
    if states is not None:
        sf = pd.DataFrame([row + ["unknown"] for row in states],
                          index=frame.feature_id, columns=["S1", "S2", "Q1", "Q2", "Q3"])
        write_measurement_provenance(frame, list(sf.columns), tmp_path,
            source_path=str(source), states=sf, namespace="native")
    return source, meta


@pytest.mark.parametrize("states", [None, [["unknown"] * 4] * 2])
def test_unknown_rejected_at_a_b_runtime_without_changing_values(tmp_path, states):
    from src.tools.pre_statistics.qc_pipeline import run_qc_pipeline

    source, meta = current_recipe_fixture(tmp_path, states)
    before = source.read_bytes()
    p = {"presence_basis": "detected", "contrast_id": "A_vs_B"}
    name = "pre_statistics_qc_pipeline"
    current = {"step_number": 1, "stage": "statistical_analysis", "tools": [name],
        "input_filename": [str(source), str(meta)], "output_filename": "filtered",
        "mode": "sequential", "tool_parameters": {name: p}}
    profile = statistical_numeric_facts(str(source), str(meta))
    facts = profile["measurement_state"]
    assert facts["scopes"]["biological"]["state_counts"]["unknown"] == 4
    assert preprocessing_state_precondition_issues(p, state_facts=facts)[0]["status"] == "data_precondition"
    assert _preprocessing_state_errors(current, profile)[0]["type"] == "data_precondition"
    result = run_qc_pipeline(str(source), str(tmp_path / "out"), metadata_csv=str(meta), **p)
    expected_status = "blocked" if states is None else "failed"
    assert result["status"] == expected_status, result
    assert result["failure"]["step"] == 1
    reason = "sidecar" if states is None else "data_precondition"
    assert reason in result["failure"]["reason"]
    assert not result["feature_views"] and not result["model_view"] and not result["linear_view"]
    assert source.read_bytes() == before
    with pytest.raises(ValueError, match="data_precondition"):
        prepare_execution_plan({"steps": [current]}, data_path=str(source), metadata_path=str(meta))
    assert source.read_bytes() == before


def test_scope_and_inactive_filters(tmp_path):
    source, meta = fixture(tmp_path, [["unknown", "unknown", "detected", "detected"]] * 2)
    facts = matrix_measurement_state_facts(source, metadata_path=meta)
    assert preprocessing_state_precondition_issues({"presence_basis": "detected"}, state_facts=facts)
    p = {"presence_filter": False, "presence_basis": "detected", "qc_detection_min": .5,
         "qc_measurement_basis": "detected"}
    assert not preprocessing_state_precondition_issues(p, state_facts=facts)
    knn(str(source), str(tmp_path / "out"), metadata_csv=str(meta), intensity_filter=False, **p)
    meta.write_text("Sample,Group,SampleType\nS1,A,sample\nS2,B,sample\nQ1,A,sample\nQ2,B,sample\n")
    facts = matrix_measurement_state_facts(source, metadata_path=meta)
    assert preprocessing_state_precondition_issues(p, state_facts=facts)[0]["scope"] == "qc"


def test_qc_unknown_cannot_borrow_biological_detection(tmp_path):
    source, meta = fixture(tmp_path, [["detected", "detected", "unknown", "unknown"]] * 2)
    facts = matrix_measurement_state_facts(source, metadata_path=meta)
    assert not preprocessing_state_precondition_issues({"presence_basis": "detected"}, state_facts=facts)
    p = {"qc_detection_min": .5, "qc_measurement_basis": "detected"}
    assert preprocessing_state_precondition_issues(p, state_facts=facts)[0]["scope"] == "qc"
    with pytest.raises(ValueError, match="data_precondition"):
        knn(str(source), str(tmp_path / "out"), metadata_csv=str(meta), intensity_filter=False, **p)


def test_known_qc_negative_keeps_filter_cause(tmp_path):
    source, meta = fixture(tmp_path, [["detected", "detected", "missing", "missing"]] * 2)
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="zero_features_after_filtering"):
        knn(str(source), str(out), metadata_csv=str(meta), intensity_filter=False,
            qc_measurement_basis="detected", qc_detection_min=.5)
    diagnostic = json.loads((out / "filtering_diagnostic.json").read_text())
    assert diagnostic["features_after_presence"] == 2
    reasons = pd.read_csv(diagnostic["feature_decisions"])
    assert "observed_qc_detection_below_0.5" in reasons.to_csv(index=False)


@pytest.mark.parametrize("known", ["missing", "gap_filled"])
@pytest.mark.parametrize("all_na_policy", ["error", "zero", "keep"])
def test_known_negative_is_zero_feature_diagnostic_not_all_na(tmp_path, known, all_na_policy):
    source, meta = fixture(tmp_path, [[known] * 4] * 2)
    facts = matrix_measurement_state_facts(source, metadata_path=meta)
    assert not preprocessing_state_precondition_issues({"presence_basis": "detected"}, state_facts=facts)
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="zero_features_after_filtering"):
        knn(str(source), str(out), metadata_csv=str(meta), presence_basis="detected",
            intensity_filter=False, all_na_policy=all_na_policy)
    diagnostic = json.loads((out / "filtering_diagnostic.json").read_text())
    assert diagnostic["features_before"] == 2
    assert diagnostic["features_after_presence"] == 0
    assert not (out / "feature_table_filtered_imputed.csv").exists()


def test_mixed_unknown_supported_and_finite_zero_preserved(tmp_path):
    source, meta = fixture(tmp_path, [["detected", "unknown", "detected", "detected"],
                                      ["detected"] * 4])
    out = tmp_path / "out"
    knn(str(source), str(out), metadata_csv=str(meta), presence_basis="detected",
        min_presence=.5, intensity_filter=False)
    result = pd.read_csv(out / "feature_table_filtered_imputed.csv")
    assert result.feature_id.tolist() == ["F1", "F2"]
    assert result.S1.iloc[0] == 0.


def test_state_namespace_and_stale_binding_fail_closed(tmp_path):
    source, meta = fixture(tmp_path, [["detected"] * 4] * 2)
    profile = statistical_numeric_facts(str(source), str(meta))
    statepath = tmp_path / "_provenance/feature_measurement_state.csv"
    statepath.write_text(statepath.read_text().replace("detected", "gap_filled"))
    assert bound_preprocessing_state_facts(step(source, {}), {}, profile)["status"] == "binding_conflict"
    auditpath = tmp_path / "_provenance/processing_audit.json"
    audit = json.loads(auditpath.read_text())
    audit["namespace"] = "other_namespace"
    auditpath.write_text(json.dumps(audit))
    with pytest.raises(ValueError, match="namespace"):
        load_measurement_state(tmp_path, ["F1", "F2"], ["S1", "S2"])


def test_future_producer_does_not_borrow_source_states(tmp_path):
    source, meta = fixture(tmp_path)
    profile = statistical_numeric_facts(str(source), str(meta))
    future = str(tmp_path / "future")
    facts = bound_preprocessing_state_facts(step(future, {}), {}, profile, prior_outputs={future})
    assert facts["status"] == "unavailable"
    assert not preprocessing_state_precondition_issues({"presence_basis": "detected"}, state_facts=facts)


def test_state_facts_exclude_clinical_and_internal_standard_values(tmp_path):
    source = tmp_path / "clinical.csv"
    source.write_text("Sample,Age,IS,F1\nS1,50,4,0\nS2,60,5,20\n")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group,SampleType\nS1,A,sample\nS2,B,sample\n")
    schema = {"schema_version": 1, "orientation": "sample_by_feature", "sample_id_column": "Sample",
        "feature_columns": ["IS", "F1"], "feature_roles": {"IS": "internal_standard", "F1": "measurement"},
        "metadata_columns": ["Age"], "coordinates": None}
    facts = matrix_measurement_state_facts(source, metadata_path=metadata,
        parameters={"input_type": "quantitative_matrix", "matrix_schema": schema})
    assert facts["status"] == "verified"
    assert facts["scopes"]["biological"]["n_cells"] == 2
    assert facts["state_counts"]["unknown"] == 2


def test_planner_handoff_exposes_state_precondition_and_no_positive_guarantee(tmp_path):
    from plan.planner import Planner
    source, meta = fixture(tmp_path)
    planner = object.__new__(Planner)
    planner._data_profile = statistical_numeric_facts(str(source), str(meta))
    p = {"presence_basis": "detected"}
    current = step(source, p)
    facts = planner._tool_capability_facts("feature_filtering_and_missing_value_imputation_knn", p, current, [current])
    assert facts["issues"][0]["status"] == "data_precondition"
    assert facts["measurement_state"]["scopes"]["biological"]["known_cells"] == 0
    assert "does not guarantee" in " ".join(facts["conditional_capability"]["notes"])


def test_real_ovarian_author_values_unchanged_and_unknown_evidence(tmp_path):
    source = Path("/data3/luxiang/Documents/Papers/MOA_medical_benchmarks/01_ovarian_cancer_MTBLS4861/data/moa_inputs/RP_POS/feature_table.csv")
    if not source.is_file():
        pytest.skip("local author matrix unavailable")
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    profile = statistical_numeric_facts(str(source), str(source.parent / "metadata.csv"))
    numeric, states = profile["matrix_numeric_facts"], profile["measurement_state"]
    assert numeric["all_measurements"]["shape"] == [3167, 74]
    assert numeric["all_measurements"]["n_zero"] == 127934
    assert states["scopes"]["biological"]["known_cells"] == 0
    assert len(states["scopes"]["biological"]["sample_ids"]) == 51
    assert _preprocessing_state_errors(step(source, {"presence_basis": "detected"}), profile)
    assert not _preprocessing_state_errors(step(source, {"presence_basis": "legacy_finite"}), profile)
    meta = str(source.parent / "metadata.csv")
    with pytest.raises(ValueError, match="data_precondition"):
        prepare_execution_plan({"steps": [step(source, {"presence_basis": "detected"})]},
                               data_path=str(source), metadata_path=meta)
    with pytest.raises(ValueError, match="data_precondition"):
        knn(str(source), str(tmp_path / "unknown"), metadata_csv=meta, presence_basis="detected")
    out = tmp_path / "finite_counterfactual"
    knn(str(source), str(out), metadata_csv=meta, presence_basis="legacy_finite",
        presence_filter=False, intensity_filter=False, background_ratio_filter=False)
    result = pd.read_csv(out / "feature_table_filtered_imputed.csv")
    assert len(result) == 3167
    assert int((result[numeric["sample_ids"]] == 0).sum().sum()) == 127934
    assert result[numeric["sample_ids"]].isna().sum().sum() == 0
    from src.table_contracts import matrix_numeric_facts
    actual = matrix_numeric_facts(out / "feature_table_filtered_imputed.csv", metadata_path=meta)
    assert statistical_data_precondition_issues({"model_type": "oplsda", "transform_method": "log10"}, numeric_facts=actual)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
