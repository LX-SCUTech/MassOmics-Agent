import json

import pytest

from agent_b.plan_facts import initialize_final_plan, record_step_failure, record_successful_step
from agent_b.route_editor import apply_action, insert_step, mark_skipped, reorder_steps, replace_tool


def _plan(tmp_path):
    initialize_final_plan(tmp_path, {"goal": "demo", "steps": [
        {"step_number": 1, "purpose": "prepare", "tools": ["old_tool"]},
        {"step_number": 2, "purpose": "model", "tools": ["model_tool"], "depends_on": [1]},
    ]})


def _read(tmp_path):
    return json.loads((tmp_path / "plan_final.json").read_text(encoding="utf-8"))


def test_route_editor_replaces_inserts_and_reorders(tmp_path):
    _plan(tmp_path)
    replace_tool(tmp_path, 1, "new_tool", reason="old tool rejected the observed input")
    insert_step(tmp_path, after_step=1, step={"purpose": "repair", "tools": ["repair_tool"]}, reason="add a compatible conversion")
    plan = _read(tmp_path)
    assert plan["steps"][0]["selected_tool"] == "new_tool"
    inserted = plan["steps"][1]
    assert inserted["tool_candidates"] == ["repair_tool"]
    reorder_steps(tmp_path, [2, inserted["step_number"], 1], reason="run model before final preparation")
    assert [row["step_number"] for row in _read(tmp_path)["steps"]] == [2, inserted["step_number"], 1]


def test_route_editor_records_scientific_skip_and_failure(tmp_path):
    _plan(tmp_path)
    mark_skipped(tmp_path, 2, reason="sample count is insufficient for the requested model", scientific=True)
    record_step_failure(tmp_path, 1, error="column Group was not found", tool_name="old_tool", parameters={"x": 1})
    plan = _read(tmp_path)
    assert plan["steps"][1]["execution"]["scientific_infeasible"] is True
    assert plan["steps"][0]["execution"]["status"] == "failed"


def test_successful_receipt_updates_selected_tool_to_actual_method(tmp_path):
    _plan(tmp_path)
    record_successful_step(tmp_path, 1, {"tool_name": "new_tool", "method_identity": "new_tool"})
    step = _read(tmp_path)["steps"][0]
    assert step["selected_tool"] == "new_tool"
    assert step["execution"]["tool_name"] == "new_tool"


def test_route_editor_rejects_incomplete_or_unreasoned_changes(tmp_path):
    _plan(tmp_path)
    with pytest.raises(ValueError):
        replace_tool(tmp_path, 1, "", reason="x")
    with pytest.raises(ValueError):
        reorder_steps(tmp_path, [1], reason="bad order")
    with pytest.raises(ValueError):
        reorder_steps(tmp_path, [1, 1], reason="duplicate step")
    with pytest.raises(ValueError):
        reorder_steps(tmp_path, [2, 1], reason="")
    with pytest.raises(ValueError):
        mark_skipped(tmp_path, 1, reason="")
    with pytest.raises(ValueError):
        apply_action(tmp_path, {"action": "unknown", "reason": "x"}, step_number=1)
