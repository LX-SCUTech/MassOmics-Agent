"""A validates each observed producer's mapping before B executes statistics."""
import hashlib
import json
from copy import deepcopy

import pandas as pd
import pytest

from agent_b.artifact_bridge import prepare_tool_args
from plan.diagnostic import build_scientific_diagnostic, materialized_source_bindings
from plan.validate_tools import _statistical_parameter_errors
from src.quantitative_matrix import resolve_quantitative_matrix
from src.table_contracts import bound_statistical_numeric_facts


def _case(tmp_path):
    root = tmp_path / "produced"
    root.mkdir()
    table = root / "feature_table.csv"
    table.write_text("feature_id,S1,S2\nf1,1,2\nf2,3,4\n")
    schema = {"schema_version": 1, "orientation": "feature_by_sample",
              "feature_id_column": "feature_id", "sample_columns": ["S1", "S2"],
              "feature_roles": {"f1": "measurement", "f2": "measurement"}}
    sidecar = root / "quantitative_matrix.schema.json"
    sidecar.write_text(json.dumps(schema))
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["S1", "S2"], "Group": ["A", "B"]}).to_csv(metadata, index=False)
    logical = str(tmp_path / "logical_output")
    diagnostic = build_scientific_diagnostic(run_id="r", phase_id="p", artifacts=[str(table)],
        artifact_manifest={"artifacts": [{"logical_name": logical, "output_dir": str(root),
                                          "files": [str(table), str(sidecar)]}]})
    profile = {"materialized_inputs": materialized_source_bindings(diagnostic), "biological_groups": ["A", "B"]}
    return table, sidecar, schema, metadata, logical, profile, diagnostic


@pytest.mark.parametrize("model", ["plsda", "oplsda"])
@pytest.mark.parametrize("mapping", [None, "current", "old"])
def test_each_model_validates_its_own_producer_before_b(tmp_path, model, mapping):
    table, sidecar, schema, metadata, logical, profile, _ = _case(tmp_path)
    values = {"input_type": "quantitative_matrix", "model_type": model,
              "ortho_components": 0 if model == "plsda" else 1,
              "use_fc_threshold": False, "metadata_csv": str(metadata)}
    if mapping == "current":
        values["matrix_schema"] = str(sidecar)
    elif mapping == "old":
        values["matrix_schema"] = {"schema_version": 1, "orientation": "sample_by_feature",
            "sample_id_column": "patient", "feature_columns": ["f1", "f2", "IS"],
            "feature_roles": {"f1": "measurement", "f2": "measurement", "IS": "internal_standard"}}
    step = {"step_number": 2, "stage": "statistical_analysis", "tools": ["statistical_analysis_simca"],
            "input_filename": logical, "tool_parameters": {"statistical_analysis_simca": values}}
    before = deepcopy(step)
    errors = _statistical_parameter_errors(step, profile, [logical])
    contract = [error for error in errors if error.get("type") == "matrix_input_contract"]
    assert bool(contract) == (mapping == "old"), errors
    assert step == before
    if contract:
        assert contract[0]["current_matrix_schema"] == str(sidecar)
        with pytest.raises(ValueError, match="冲突"):
            prepare_tool_args("statistical_analysis_simca", {**values, "input_dir": str(table.parent)},
                              run_output_dir=str(tmp_path / "run"))
    else:
        before_hash = hashlib.sha256(table.read_bytes()).hexdigest()
        facts = bound_statistical_numeric_facts(step, values, profile, prior_outputs=[logical])
        assert facts["status"] == "verified" and facts["all_measurements"]["shape"] == [2, 2]
        prepared = prepare_tool_args("statistical_analysis_simca", {**values, "input_dir": str(table.parent)},
                                     run_output_dir=str(tmp_path / "run"))
        frame, samples, _ = resolve_quantitative_matrix(prepared["input_dir"], prepared["matrix_schema"], metadata)
        assert frame[samples].shape == (2, 2)
        assert hashlib.sha256(table.read_bytes()).hexdigest() == before_hash


def test_unmaterialized_and_unrelated_branches_never_borrow_mapping(tmp_path):
    _, _, schema, metadata, logical, profile, _ = _case(tmp_path)
    missing = str(tmp_path / "other_producer")
    params = {"input_type": "quantitative_matrix", "matrix_schema": schema, "metadata_csv": str(metadata)}
    facts = bound_statistical_numeric_facts({"input_filename": missing}, params, profile, prior_outputs=[missing])
    assert facts["status"] == "unavailable" and facts["reason"] == "producer input not materialized"
    facts = bound_statistical_numeric_facts({"input_filename": missing}, params, profile)
    assert facts["status"] == "unavailable" and "not bound" in facts["reason"]


def test_multiple_observed_matrices_for_one_alias_stay_conflict(tmp_path):
    table, _, _, _, logical, _, diagnostic = _case(tmp_path)
    second = deepcopy(diagnostic["preprocessing_facts"]["feature_tables"][0])
    second["source"] = str(tmp_path / "second.csv")
    diagnostic["preprocessing_facts"]["feature_tables"].append(second)
    diagnostic["artifact_bindings"][0]["files"].append(second["source"])
    bindings = materialized_source_bindings(diagnostic)
    assert bindings[logical]["status"] == "binding_conflict"
    facts = bound_statistical_numeric_facts({"input_filename": logical}, {"input_type": "quantitative_matrix"},
                                          {"materialized_inputs": bindings}, prior_outputs=[logical])
    assert facts["status"] == "binding_conflict"


def test_other_consumer_cannot_borrow_first_producer_mapping(tmp_path):
    table, sidecar, schema, metadata, logical, profile, _ = _case(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    second = other / "feature_table.csv"
    second.write_text("feature_id,S1,S2\nf3,4,5\n")
    other_schema = {**schema, "feature_roles": {"f3": "measurement"}}
    (other / "quantitative_matrix.schema.json").write_text(json.dumps(other_schema))
    alias = str(tmp_path / "second_alias")
    profile["materialized_inputs"][alias] = {"status": "observed", "source_path": str(second),
        "matrix_schema": str(other / "quantitative_matrix.schema.json")}
    params = {"input_type": "quantitative_matrix", "metadata_csv": str(metadata)}
    first = bound_statistical_numeric_facts({"input_filename": logical}, params, profile)
    second_facts = bound_statistical_numeric_facts({"input_filename": alias}, params, profile)
    assert first["feature_ids"] == ["f1", "f2"]
    assert second_facts["feature_ids"] == ["f3"]
    conflict = bound_statistical_numeric_facts({"input_filename": alias},
        {**params, "matrix_schema": str(sidecar)}, profile)
    assert conflict["status"] == "binding_conflict"
    assert conflict["current_matrix_schema"] == str(other / "quantitative_matrix.schema.json")


def test_replan_publishes_materialized_binding_before_model_call(tmp_path, monkeypatch):
    from plan.planner import Planner
    from plan.schema import PlanDocument
    _, sidecar, _, _, logical, profile, diagnostic = _case(tmp_path)
    planner = object.__new__(Planner)
    planner._data_profile = {"kinds": ["table_quantitative_matrix"]}
    planner._source_bindings = {"raw_source": {"matrix_schema": "raw_schema"}}
    monkeypatch.setattr(planner, "_provenance_snapshot", lambda plan: [])
    monkeypatch.setattr(planner, "_record_provenance", lambda *args: None)
    monkeypatch.setattr(planner, "_replan_prompt", lambda *args, **kwargs: str(args[2]))
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "")
    monkeypatch.setattr(planner, "_plan_capability_ctx", lambda plan: "")
    class StopBeforeAPI(Exception):
        pass
    def capture(prompt, **kwargs):
        assert str(sidecar) in prompt
        assert planner._data_profile["materialized_inputs"][logical]["source_path"]
        assert planner._source_bindings[logical]["matrix_schema"] == str(sidecar)
        assert planner._source_bindings["raw_source"]["matrix_schema"] == "raw_schema"
        raise StopBeforeAPI
    monkeypatch.setattr(planner, "_chat_plan", capture)
    with pytest.raises(StopBeforeAPI):
        planner.replan_from_diagnostics(PlanDocument(goal="test", steps=[]), diagnostic)
