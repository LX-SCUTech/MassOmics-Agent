"""Observable source/producer and transform-domain contracts, without API or R."""
import numpy as np
import pandas as pd
import pytest

from src.table_contracts import matrix_numeric_facts, bound_statistical_numeric_facts
from src.tool_capabilities import (statistical_data_precondition_issues,
    explicit_transform_constraints, statistical_capability_issues)


def table(tmp_path, values=((0, 0), (2, 3))):
    path = tmp_path / "matrix.csv"
    pd.DataFrame({"feature_id": ["f1", "f2"], "mz": [100, 200], "rt_med": [1, 2],
                  "S1": [values[0][0], values[1][0]], "S2": [values[0][1], values[1][1]]}).to_csv(path, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["S1", "S2"], "Group": ["A", "B"], "Role": ["sample", "qc"]}).to_csv(metadata, index=False)
    return path, metadata


def issues(facts, transform="log10", model="oplsda"):
    return statistical_data_precondition_issues({"model_type": model, "transform_method": transform}, numeric_facts=facts)


def test_global_constant_scope_matches_runtime_and_includes_qc(tmp_path):
    path, meta = table(tmp_path)
    facts = matrix_numeric_facts(path, metadata_path=meta)
    assert facts["status"] == "verified"
    assert facts["all_measurements"]["n_zero"] == 2
    assert facts["globally_variable_measurements"]["n_zero"] == 0
    assert issues(facts)
    assert not issues(facts, model="plsda")
    assert not issues(facts, model="auto")  # unresolved auto must not falsely reject feasible PLS
    path, meta = table(tmp_path, ((1, 0), (2, 3)))
    assert issues(matrix_numeric_facts(path, metadata_path=meta), model="plsda")


@pytest.mark.parametrize("value,transform,reject", [(1, "log10", False), (0, "log10", True),
    (-0.5, "log2p1", False), (-1, "log2p1", True), (-2, "log2p1", True), (-2, "none", False),
    (np.nan, "none", True), (np.inf, "none", True)])
def test_numeric_domains(tmp_path, value, transform, reject):
    path, meta = table(tmp_path, ((value, 1), (2, 3)))
    facts = matrix_numeric_facts(path, metadata_path=meta)
    assert bool(issues(facts, transform)) == reject
    assert bool(issues(bound_statistical_numeric_facts({"input_filename": str(path)}, {},
        {"matrix_numeric_facts": facts}), transform)) == reject


def test_source_hash_schema_samples_and_producer_binding(tmp_path):
    path, meta = table(tmp_path)
    original = matrix_numeric_facts(path, metadata_path=meta)
    profile = {"matrix_numeric_facts": original}
    step = {"input_filename": str(path)}
    assert bound_statistical_numeric_facts(step, {}, profile)["status"] == "verified"
    assert bound_statistical_numeric_facts({"input_filename": [str(path), str(meta)]}, {}, profile)["status"] == "verified"
    assert bound_statistical_numeric_facts({"input_filename": [str(path), "unknown.csv"]}, {}, profile)["status"] == "unavailable"
    path.write_text(path.read_text().replace("2,3", "4,3"))
    assert bound_statistical_numeric_facts(step, {}, profile)["status"] == "binding_conflict"
    output = tmp_path / "produced.csv"
    deferred = bound_statistical_numeric_facts({"input_filename": str(output)}, {}, profile, prior_outputs=[str(output)])
    assert deferred["status"] == "unavailable"
    assert not issues(deferred)
    deferred_list = bound_statistical_numeric_facts({"input_filename": [str(output), str(meta)]}, {}, profile,
                                                   prior_outputs=[str(output)])
    assert deferred_list["reason"] == "producer input not materialized"
    # Existing producer is read itself and never borrows raw zeros/hash facts.
    frame = pd.read_csv(path).replace({0: 1})
    frame.to_csv(output, index=False)
    assert not issues(bound_statistical_numeric_facts({"input_filename": str(output)}, {}, profile,
                                                     prior_outputs=[str(output)]))
    # Even exact source-name collision follows producer, not stale source facts.
    assert bound_statistical_numeric_facts(step, {}, profile, prior_outputs=[str(path)])["status"] == "verified"


def test_quantitative_roles_never_infer_clinical_or_standard(tmp_path):
    path = tmp_path / "matrix.csv"
    pd.DataFrame({"Sample": ["S1", "S2"], "Age": [-100, -200], "IS": [0, 0], "met": [2, 3]}).to_csv(path, index=False)
    schema = {"schema_version": 1, "orientation": "sample_by_feature", "sample_id_column": "Sample",
              "feature_columns": ["IS", "met"], "metadata_columns": ["Age"],
              "feature_roles": {"IS": "internal_standard", "met": "measurement"}}
    facts = matrix_numeric_facts(path, input_type="quantitative_matrix", matrix_schema=schema)
    assert facts["status"] == "verified"
    assert facts["feature_ids"] == ["met"]
    assert facts["all_measurements"]["minimum_finite"] == 2
    assert not issues(facts)
    assert matrix_numeric_facts(path, input_type="quantitative_matrix")["status"] == "unavailable"
    profile = {"matrix_numeric_facts": facts}
    changed = {**schema, "feature_roles": {"IS": "measurement", "met": "measurement"}}
    assert bound_statistical_numeric_facts({"input_filename": str(path)},
        {"input_type": "quantitative_matrix", "matrix_schema": changed}, profile)["status"] == "binding_conflict"
    # Materialized coordinate-free producer directories use their own sidecar;
    # strict peak-table resolution must not reject or bypass this input.
    import json
    produced = tmp_path / "produced"
    produced.mkdir()
    pd.read_csv(path).to_csv(produced / "feature_table.csv", index=False)
    (produced / "quantitative_matrix.schema.json").write_text(json.dumps(schema))
    actual = bound_statistical_numeric_facts({"input_filename": str(produced)},
        {"input_type": "quantitative_matrix"}, profile, prior_outputs=[str(produced)])
    assert actual["status"] == "verified"
    assert actual["all_measurements"]["minimum_finite"] == 2


def test_metadata_binding_rejects_duplicate_missing_and_changed_samples(tmp_path):
    path, meta = table(tmp_path)
    original = matrix_numeric_facts(path, metadata_path=meta)
    pd.DataFrame({"Sample": ["S1", "S1"], "Group": ["A", "B"]}).to_csv(meta, index=False)
    assert matrix_numeric_facts(path, metadata_path=meta)["status"] == "unavailable"
    path, meta = table(tmp_path)
    meta.write_text(meta.read_text().replace("sample", "blank"))
    assert bound_statistical_numeric_facts({"input_filename": str(path)}, {},
        {"matrix_numeric_facts": original})["status"] == "binding_conflict"


def test_raw_files_not_opened(tmp_path, monkeypatch):
    path = tmp_path / "sample.mzML"
    path.write_text("not a matrix")
    from pathlib import Path
    monkeypatch.setattr(Path, "read_bytes", lambda self: pytest.fail("raw file read"))
    assert matrix_numeric_facts(path)["status"] == "unavailable"


@pytest.mark.parametrize("text,prohibited", [
    ("不重复默认log变换", ["log10", "log2p1"]), ("不要进行log10变换", ["log10"]),
    ("Do not log-transform the abundance matrix", ["log10", "log2p1"]),
    ("no log10 transformation", ["log10"]), ("比较log10与none；计算Log2FC", []),
    ("不要计算Log2FC效应量", []), ("原文使用log10变换", []),
])
def test_only_explicit_original_transform_prohibitions(text, prohibited):
    constraint = explicit_transform_constraints(text)
    assert constraint["prohibited_transform_methods"] == prohibited
    assert bool(statistical_data_precondition_issues({"transform_method": "log10"},
        transform_constraints=constraint)) == bool(prohibited)
    assert not statistical_data_precondition_issues({"transform_method": "none"}, transform_constraints=constraint)


def test_legacy_calls_and_unknown_facts_keep_prior_contract():
    parameters = {"model_type": "plsda", "ortho_components": 0}
    assert statistical_capability_issues(parameters) == statistical_capability_issues(parameters, numeric_facts=None)
    assert not issues({"status": "unavailable"})


def test_semantic_mcp_planner_and_b_share_source_bound_rejection(tmp_path):
    from copy import deepcopy
    from plan.validate_tools import validate_plan, validate_mcp_plan
    from plan.planner import Planner
    from agent_b.preflight import prepare_execution_plan
    path, meta = table(tmp_path, ((1, 0), (2, 3)))
    # Group B is biological for model capability; QC scope was proven above.
    pd.DataFrame({"Sample": ["S1", "S2"], "Group": ["A", "B"]}).to_csv(meta, index=False)
    profile = {"stage": "table", "kinds": ["table_peak"], "biological_groups": ["A", "B"],
               "matrix_numeric_facts": matrix_numeric_facts(path, metadata_path=meta)}
    params = {"model_type": "oplsda", "transform_method": "log10", "use_fc_threshold": False}
    step = {"step_number": 1, "stage": "statistical_analysis", "description": "actual matrix",
            "tools": ["SIMCA"], "input_filename": str(path), "output_filename": "stats",
            "tool_parameters": {"SIMCA": params}}
    semantic = {"goal": "Compare A/B", "steps": [step]}
    assert any(issue.get("type") == "data_precondition" for issue in validate_plan(semantic, profile))
    mcp_step = {**step, "tools": ["statistical_analysis_simca"],
                "tool_parameters": {"statistical_analysis_simca": params}}
    mcp = {"goal": "Compare A/B", "steps": [mcp_step]}
    before = deepcopy(mcp)
    assert any(issue.get("type") == "data_precondition" for issue in validate_mcp_plan(mcp, profile))
    planner = object.__new__(Planner)
    planner._data_profile = profile
    handoff = planner._tool_capability_facts("statistical_analysis_simca", params, step, [step])
    assert any(issue["status"] == "data_precondition" for issue in handoff["issues"])
    assert "feature_ids" not in handoff["numeric_facts"]
    with pytest.raises(ValueError, match="data_precondition"):
        prepare_execution_plan(mcp, data_path=str(path), metadata_path=str(meta), data_profile=profile)
    assert mcp == before
    mcp_step["input_filename"] = [str(path), str(meta)]
    assert any(issue.get("type") == "data_precondition" for issue in validate_mcp_plan(mcp, profile))
    with pytest.raises(ValueError, match="data_precondition"):
        prepare_execution_plan(mcp, data_path=str(path), metadata_path=str(meta), data_profile=profile)


def test_b_original_constraints_dont_parse_enriched_or_model_goal(tmp_path):
    from agent_b.preflight import prepare_execution_plan
    path, meta = table(tmp_path, ((1, 2), (2, 3)))
    pd.DataFrame({"Sample": ["S1", "S2"], "Group": ["A", "B"]}).to_csv(meta, index=False)
    params = {"model_type": "oplsda", "transform_method": "log2p1", "use_fc_threshold": False}
    plan = {"goal": "Do not log-transform (model text)", "steps": [{"step_number": 1,
        "stage": "statistical_analysis", "description": "model rationale", "tools": ["statistical_analysis_simca"],
        "input_filename": str(path), "output_filename": "stats", "tool_parameters": {"statistical_analysis_simca": params}}]}
    # A referenced/model/enriched statement is not original user authority.
    prepare_execution_plan(plan, data_path=str(path), metadata_path=str(meta), data_description="不要log变换(参考文字)")
    with pytest.raises(ValueError, match="original user constraint"):
        prepare_execution_plan(plan, data_path=str(path), metadata_path=str(meta),
            data_profile={"transform_constraints": explicit_transform_constraints("不重复默认log变换")})


def test_a_b_producer_list_defers_instead_of_reading_metadata_or_raw_zero(tmp_path):
    from plan.validate_tools import _statistical_parameter_errors
    from agent_b.preflight import prepare_execution_plan
    path, meta = table(tmp_path, ((1, 0), (2, 3)))
    pd.DataFrame({"Sample": ["S1", "S2"], "Group": ["A", "B"]}).to_csv(meta, index=False)
    produced = str(tmp_path / "not_materialized")
    params = {"model_type": "oplsda", "transform_method": "log10", "use_fc_threshold": False}
    stats = {"step_number": 2, "stage": "statistical_analysis", "description": "after explicit preprocessing",
        "tools": ["statistical_analysis_simca"], "input_filename": [produced, str(meta)],
        "output_filename": "stats", "tool_parameters": {"statistical_analysis_simca": params}}
    profile = {"matrix_numeric_facts": matrix_numeric_facts(path, metadata_path=meta)}
    assert not _statistical_parameter_errors(stats, profile, [produced])
    prep = {"step_number": 1, "stage": "missing_value_imputation", "description": "explicit selected preprocessing",
        "tools": ["feature_filtering_and_missing_value_imputation_knn"], "input_filename": str(path), "output_filename": produced}
    execution, changes = prepare_execution_plan({"goal": "real producer boundary", "steps": [prep, stats]},
        data_path=str(path), metadata_path=str(meta), data_profile=profile)
    assert any(change["type"] == "defer_boundary_check" for change in changes)
    assert execution["steps"][1]["tool_parameters"]["statistical_analysis_simca"]["transform_method"] == "log10"


def test_sample_id_metadata_alias_is_supported(tmp_path):
    path, meta = table(tmp_path)
    pd.read_csv(meta).rename(columns={"Sample": "sample_id"}).to_csv(meta, index=False)
    assert matrix_numeric_facts(path, metadata_path=meta)["status"] == "verified"


def test_initial_raw_directory_cannot_borrow_unrelated_nested_csv(tmp_path, monkeypatch):
    from plan.inspect_data import statistical_numeric_facts
    raw = tmp_path / "raw"
    unrelated = raw / "other_dataset"
    unrelated.mkdir(parents=True)
    (raw / "S1.mzML").write_text("instrument acquisition")
    table(unrelated)
    def forbidden(*args, **kwargs):
        pytest.fail("initial raw directory must not invoke a numeric reader or table resolver")
    monkeypatch.setattr("src.table_contracts.matrix_numeric_facts", forbidden)
    monkeypatch.setattr("src.tools._artifact_resolve.resolve_feature_table_csv", forbidden)
    for profile in ({}, {"stage": "raw", "kinds": ["vendor_raw", "table_peak"]},
                    {"stage": "table", "kinds": ["converted_mzml", "table_peak"]},
                    {"stage": "table", "kinds": ["lcms_vendor_dir", "table_peak"]}):
        result = statistical_numeric_facts(str(raw), inspection=profile)
        assert result["matrix_numeric_facts"]["status"] == "unavailable"
