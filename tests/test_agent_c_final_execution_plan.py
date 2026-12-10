import json


def test_final_plan_becomes_canonical_report_context_and_limits_plot_sources(tmp_path):
    from agent_c.runner import _load_final_execution_plan, _restrict_inventory_to_successful_outputs

    success = tmp_path / "successful-tool"
    nested_success = success / "plots"
    failed = tmp_path / "failed-tool"
    outside = tmp_path / "unrecorded-tool"
    for directory in (success, nested_success, failed, outside):
        directory.mkdir()
        (directory / "pca_scores.csv").write_text("Sample,PC1,PC2\na,1,2\n")
    (success / "result.csv").write_text("value\n1\n")
    final_plan = {
        "goal": "Compare actual groups",
        "steps": [
            {"step_number": 1, "purpose": "Fit OPLS", "tool_candidates": ["plsda"],
             "execution": {"status": "success", "tool_name": "oplsda", "method_identity": "OPLS-DA",
                           "effective_parameters": {"orthogonal_components": 1},
                           "output_paths": [str(success / "result.csv")]}},
            {"step_number": 2, "purpose": "Failed PCA", "tool_candidates": ["pca"],
             "execution": {"status": "failed", "tool_name": "pca", "output_paths": [str(failed)]}},
        ],
    }
    (tmp_path / "plan_final.json").write_text(json.dumps(final_plan), encoding="utf-8")

    parsed = _load_final_execution_plan(tmp_path)
    inventory = {"plottable": [
        {"plot_type": "pca", "data_dir": str(success)},
        {"plot_type": "pca", "data_dir": str(nested_success)},
        {"plot_type": "pca", "data_dir": str(tmp_path)},
        {"plot_type": "pca", "data_dir": str(failed)},
        {"plot_type": "pca", "data_dir": str(outside)},
    ]}
    _restrict_inventory_to_successful_outputs(inventory, parsed)

    assert parsed["objective"] == "Compare actual groups"
    assert parsed["required_visualization"] == []
    assert parsed["workflow"][0]["operations"] == "OPLS-DA"
    assert parsed["workflow"][0]["effective_parameters"] == {"orthogonal_components": 1}
    assert [item["data_dir"] for item in inventory["plottable"]] == [str(success), str(nested_success)]

    from agent_c.report_builder import build_report_markdown

    report = build_report_markdown(plan=parsed, inventory={"files": [], "plottable": []},
                                   figures=[], method_facts={})
    assert "OPLS-DA" in report
    assert "执行状态: success" in report
    assert '"orthogonal_components": 1' in report
    assert str(success / "result.csv") in report


def test_c_cli_prefers_final_plan_over_initial_plan(tmp_path):
    from agent_c.cli import find_plan_file

    (tmp_path / "plan_initial.json").write_text("{}", encoding="utf-8")
    (tmp_path / "analysis_plan.json").write_text("{}", encoding="utf-8")
    final = tmp_path / "plan_final.json"
    final.write_text("{}", encoding="utf-8")

    assert find_plan_file(tmp_path, None, tmp_path) == final


def test_supplied_reference_excerpt_is_verified_and_recorded_in_shared_ledger(tmp_path):
    import hashlib

    from agent_c.runner import _record_supplied_references
    from plan.knowledge_service import read_evidence

    source = tmp_path / "paper.md"
    body = "# Study\n## Background\nA sourced finding.\n## Methods\nDetails.\n"
    source.write_text(body, encoding="utf-8")
    _record_supplied_references(tmp_path, f"参考文献/资料：{source}", enabled=True)

    records = read_evidence(tmp_path)
    assert len(records) == 1
    assert records[0]["source_path"] == str(source.resolve())
    assert records[0]["source_content_hash"] == hashlib.sha256(body.encode()).hexdigest()
    assert "A sourced finding." in records[0]["text"]
    assert "Details." not in records[0]["text"]
