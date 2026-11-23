import json
from pathlib import Path

import pytest

from act_agent import ActAgent
from plan.schema import PlanDocument, PlanStep
from src.quantitative_matrix import MatrixContractError, resolve_quantitative_matrix


def _matrix(tmp_path):
    table = tmp_path / "matrix.csv"
    table.write_text("ID,S1,S2\nf1,1,2\n")
    schema = {"schema_version": 1, "orientation": "feature_by_sample", "feature_id_column": "ID",
              "sample_columns": ["S1", "S2"], "feature_roles": {"f1": "measurement"},
              "metadata_columns": [], "coordinates": None}
    return table, schema


def test_schema_file_path_is_equivalent_to_object_and_json_text(tmp_path):
    table, schema = _matrix(tmp_path)
    mapping = tmp_path / "mapping.json"
    mapping.write_text(json.dumps(schema))
    expected, _, _ = resolve_quantitative_matrix(table, schema)
    for value in (json.dumps(schema), str(mapping), mapping):
        actual, _, _ = resolve_quantitative_matrix(table, value)
        assert actual.equals(expected)


@pytest.mark.parametrize("content", ["[]", "null", "{bad", '{"schema_version":2}', '"mapping.json"'])
def test_invalid_schema_file_does_not_fall_back_to_sidecar(tmp_path, content):
    table, schema = _matrix(tmp_path)
    (tmp_path / "quantitative_matrix.schema.json").write_text(json.dumps(schema))
    mapping = tmp_path / "mapping.json"
    mapping.write_text(content)
    with pytest.raises(MatrixContractError):
        resolve_quantitative_matrix(table, str(mapping))


def test_schema_file_conflict_and_missing_are_explicit(tmp_path):
    table, schema = _matrix(tmp_path)
    (tmp_path / "quantitative_matrix.schema.json").write_text(json.dumps(schema))
    mapping = tmp_path / "mapping.json"
    mapping.write_text(json.dumps({**schema, "feature_id_column": "other"}))
    with pytest.raises(MatrixContractError, match="冲突"):
        resolve_quantitative_matrix(table, str(mapping))
    with pytest.raises(MatrixContractError):
        resolve_quantitative_matrix(table, str(tmp_path / "missing.json"))


def test_staged_preflight_exception_is_persisted_before_diagnostic(tmp_path, monkeypatch):
    message = "invalid_input: matrix_schema path cannot be read"
    plan = PlanDocument(goal="test", execution_strategy="staged_autonomous_replanning",
                        exploration_phase="phase_1", replanning_budget=0,
                        steps=[PlanStep(step_number=1, phase="phase_1", stage="statistical_analysis",
                                        description="stats", tools=["statistical_analysis_simca"],
                                        input_filename="matrix.csv", output_filename="stats")])
    path = tmp_path / "plan.json"
    path.write_text(plan.to_json())
    monkeypatch.setattr(ActAgent, "_execute_phase", lambda *args: (_ for _ in ()).throw(ValueError(message)))
    result = ActAgent(plan, plan_path=str(path), data_path=str(tmp_path / "matrix.csv"),
                      outputspace=str(tmp_path / "output")).run()
    assert result["status"] == "failed"
    assert message in result["phases"][0]["error"]
    root = Path(result["run_dir"])
    trace = json.loads((root / "replan_trace.json").read_text())
    summary = json.loads((root / "run_summary.json").read_text())
    entry = summary["phase_summaries"][0]
    assert message in entry["error"]
    assert message in trace["phase_attempts"][0]["error"]
    assert message in json.loads((root / entry["summary_file"]).read_text())["error"]
    assert message in json.loads((root / entry["receipt_file"]).read_text())["error"]
    diagnostic = json.loads(Path(result["diagnostic_path"]).read_text())
    assert message in json.dumps(diagnostic)


def test_exception_after_execution_starts_preserves_real_attempt_evidence(tmp_path, monkeypatch):
    plan = PlanDocument(goal="test", execution_strategy="staged_autonomous_replanning",
                        exploration_phase="phase_1", replanning_budget=0,
                        steps=[PlanStep(step_number=1, phase="phase_1", stage="statistical_analysis",
                                        description="stats", tools=["statistical_analysis_simca"],
                                        input_filename="matrix.csv", output_filename="stats")])
    path = tmp_path / "plan.json"
    path.write_text(plan.to_json())
    monkeypatch.setattr(ActAgent, "_preflight_full_plan", lambda *args: (str(path), []))

    def fail_execution(**kwargs):
        snapshot = Path(kwargs["run_output_dir"]) / "phase_attempts/phase_1/attempt_1"
        snapshot.mkdir(parents=True)
        (snapshot / "run_summary.json").write_text(json.dumps({"tool_usage": [{"tool": "actual_tool", "status": "success"}]}))
        raise RuntimeError("after tool dispatch")

    monkeypatch.setattr("act_agent.execute_phase", fail_execution)
    result = ActAgent(plan, plan_path=str(path), outputspace=str(tmp_path / "output")).run()
    root = Path(result["run_dir"])
    summary = json.loads((root / "phase_attempts/phase_1/attempt_1/run_summary.json").read_text())
    assert result["phases"][0]["status"] == "phase_error"
    assert summary["tool_execution_started"] is True
    assert summary["tool_usage"] == [{"tool": "actual_tool", "status": "success"}]
    assert summary["error"] == "RuntimeError: after tool dispatch"
