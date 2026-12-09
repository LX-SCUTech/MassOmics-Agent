import json
from pathlib import Path

from act_agent import ActAgent
from plan.schema import PlanDocument, PlanStep


def test_act_agent_calls_b_in_process_and_preserves_both_plans(tmp_path, monkeypatch):
    source_path = tmp_path / "plan.json"
    outputspace = tmp_path / "outputspace"
    plan = PlanDocument(
        goal="test",
        steps=[PlanStep(
            step_number=1,
            stage="feature_detection",
            description="detect",
            tools=["ms_preprocessing_xcms"],
            input_filename="raw",
            output_filename="feature_table",
        )],
    )
    source_path.write_text(plan.to_json(), encoding="utf-8")
    seen = {}

    def fake_run_execution(**kwargs):
        seen.update(kwargs)
        run_dir = Path(kwargs["run_output_dir"])
        assert run_dir.is_dir()
        assert Path(kwargs["plan_path"]).parent == run_dir
        return {"status": "completed", "exit_code": 0, "run_dir": str(run_dir)}

    monkeypatch.setattr("act_agent.run_execution", fake_run_execution)

    outcome = ActAgent(
        plan,
        plan_path=str(source_path),
        data_path=str(tmp_path / "input"),
        outputspace=str(outputspace),
    ).run()

    assert outcome["status"] == "completed"
    run_dir = Path(outcome["run_dir"])
    assert list(outputspace.iterdir()) == [run_dir]
    assert Path(seen["plan_path"]).name.startswith("execution_plan_")
    assert json.loads((run_dir / "original_plan.json").read_text(encoding="utf-8"))["goal"] == "test"
    assert json.loads((run_dir / "plan_transformations.json").read_text(encoding="utf-8")) == []
