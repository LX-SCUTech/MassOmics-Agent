"""Planning failures must stop the CLI before memory, saved plans or Agent B.

Controllable planning failures are allowed (and required) to leave a timestamped
diagnostic run directory; they must still never record memory, save a successful
plan or launch Agent B/C.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import agent_a
from plan import inspect_data, planning_diagnostics, validate_tools
from plan.schema import PlanDocument


@pytest.fixture
def cli_planning(monkeypatch, tmp_path):
    effects = []
    monkeypatch.setenv("MOA_ANALYSIS_CONTEXT", "expert")
    monkeypatch.setattr(agent_a.cfg, "MOA_OUTPUTSPACE", str(tmp_path))
    monkeypatch.setattr(agent_a.cfg, "knowledge_context", lambda **kwargs: {
        "analysis_context": "expert", "knowledge_policy": "generic_only",
        "curated_chroma_path": "", "source_review_manifest": "",
        "enabled_method_packages": [], "method_packages": [],
    })
    monkeypatch.setattr(agent_a.cfg, "prepare_knowledge_index", lambda path: path)
    document = PlanDocument(goal="compare groups", steps=[{
        "step_number": 1, "description": "statistics", "stage": "statistical_analysis",
        "tools": ["statistical_analysis_mixomics"],
    }])
    monkeypatch.setattr(agent_a, "KnowledgeBase", lambda *a, **k: SimpleNamespace(
        rag_status=lambda: {"status": "disabled", "message": "offline"},
        available_skills=lambda: [],
    ))
    def isolated_memory(*, isolated):
        assert isolated is True
        return SimpleNamespace(
            isolated=isolated, records=[],
            record_session=lambda **kwargs: effects.append("memory"),
        )
    monkeypatch.setattr(agent_a, "Memory", isolated_memory)
    monkeypatch.setattr(agent_a, "Planner", lambda *a, **k: SimpleNamespace(
        reground=lambda plan, *a: plan,
    ))
    monkeypatch.setattr(inspect_data, "detect", lambda *a: ([], {}))
    monkeypatch.setattr(inspect_data, "recommend", lambda *a: [])
    monkeypatch.setattr(inspect_data, "render", lambda *a: "synthetic input")
    monkeypatch.setattr(validate_tools, "plan_with_tool_check", lambda *a, **k: (document, []))
    monkeypatch.setattr(agent_a, "review_loop", lambda *a: (document, []))
    for name in ("compile_semantic_plan", "to_mcp_plan", "compile_registered_plot_specs", "enrich_plan_contracts"):
        monkeypatch.setattr(validate_tools, name, lambda value: value)
    for name in ("validate_plan", "validate_mcp_plan"):
        monkeypatch.setattr(validate_tools, name, lambda *a, **k: [])
    monkeypatch.setattr(agent_a, "save_plan", lambda *a: effects.append("save"))
    monkeypatch.setattr(agent_a, "ActAgent", lambda *a, **k: effects.append("execute"))
    answers = iter([str(tmp_path), "", "synthetic LC-MS", "compare groups", ""])
    monkeypatch.setattr("builtins.input", lambda *a: next(answers))
    return effects


def _diagnostic_run(root: Path) -> Path:
    runs = sorted(path for path in Path(root).iterdir() if path.is_dir())
    assert len(runs) == 1, [str(path) for path in runs]
    return runs[0]


def _raising(exc):
    def fail(*args, **kwargs):
        raise exc
    return fail


def test_cli_length_exhaustion_writes_diagnostics_and_exits_two(cli_planning, monkeypatch, tmp_path):
    from plan.agents.base import PlanningOutputTruncatedError
    monkeypatch.setattr(validate_tools, 'plan_with_tool_check',
                        _raising(PlanningOutputTruncatedError('core_planner: output truncated after 3 attempts')))
    assert agent_a.main() == 2
    assert cli_planning == []
    payload = _failure_payload(_diagnostic_run(tmp_path))
    assert payload['origin'] == 'exception:PlanningOutputTruncatedError'
    assert payload['executed'] is False


def _failure_payload(run: Path) -> dict:
    return json.loads((run / "planning_failure.json").read_text(encoding="utf-8"))


def _attempt_lines(run: Path) -> list[dict]:
    text = (run / "planning_attempts.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def test_cli_saves_sdk_timeout_audit_without_starting_analysis(cli_planning, monkeypatch, tmp_path):
    import httpx
    from openai import APITimeoutError

    def fail(planner, *args, **kwargs):
        planner._request_audit_context = {"phase": "evidence_revision"}
        planner.prompt_audit = [{"messages": [{"role": "user", "content": "actual request"}]}]
        planner.planning_attempts = [{"phase": "evidence_revision", "status": "request_failed",
                                     "violations": [{"type": "request_error", "note": "timeout"}]}]
        raise APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))
    monkeypatch.setattr(validate_tools, "plan_with_tool_check", fail)
    assert agent_a.main() == 2
    assert cli_planning == []
    run = _diagnostic_run(tmp_path)
    payload = _failure_payload(run)
    assert payload["phase"] == "evidence_revision"
    assert payload["executed"] is False
    assert payload["origin"] == "exception:APITimeoutError"
    assert payload["prompt_audit_captured"] is True
    assert _attempt_lines(run)[0]["status"] == "request_failed"


@pytest.mark.parametrize("phase", ["initial", "user_revision"])
def test_cli_reports_candidate_failure_with_diagnostics(
        cli_planning, monkeypatch, capsys, tmp_path, phase):
    failure = validate_tools.PlanConstraintError([{
        "step": 4, "tool": "statistical_analysis_mixomics", "note": "scale_method=pareto is unsupported",
    }], candidate={"goal": "compare groups"})
    failure.phase = phase
    failure.origin = "plan_schema"
    failure.attempts = 3

    def fail(*args, **kwargs):
        raise failure

    if phase == "initial":
        monkeypatch.setattr(validate_tools, "plan_with_tool_check", fail)
    else:
        monkeypatch.setattr(agent_a, "review_loop", fail)
    assert agent_a.main() == 2
    output = capsys.readouterr().out
    assert phase in output and "3" in output
    assert "scale_method=pareto" in output
    assert "status=planning_failed" in output and "executed=false" in output
    assert "LLM 未返回可解析的 JSON" not in output
    assert cli_planning == []

    run = _diagnostic_run(tmp_path)
    assert str(run) in output
    payload = _failure_payload(run)
    assert payload["status"] == "planning_failed"
    assert payload["executed"] is False
    assert payload["phase"] == phase
    assert payload["attempts"] == 3
    assert payload["candidate_file"] == "failed_candidate.json"
    assert payload["created_at"].endswith("+08:00")
    assert payload["violations"][0]["note"] == "scale_method=pareto is unsupported"
    candidate = json.loads((run / "failed_candidate.json").read_text(encoding="utf-8"))
    assert candidate == {"goal": "compare groups"}
    assert isinstance(json.loads((run / "planning_prompt_audit.json").read_text(encoding="utf-8")), list)
    assert _attempt_lines(run)[0]["status"] == planning_diagnostics.NOT_CAPTURED


@pytest.mark.parametrize("failure_kind", ["tool_parameter", "schema"])
def test_cli_finalization_failure_is_controlled(
        cli_planning, monkeypatch, capsys, tmp_path, failure_kind):
    def invalid(payload):
        if failure_kind == "tool_parameter":
            raise validate_tools.UnsupportedToolParameterError("unregistered parameter example")
        payload["steps"][0]["tool_parameters"] = {
            "statistical_analysis_mixomics": {"scale_method": "pareto"},
        }
        return payload

    monkeypatch.setattr(validate_tools, "to_mcp_plan", invalid)
    assert agent_a.main() == 2
    output = capsys.readouterr().out
    assert "计划" in output and "失败" in output
    assert "LLM 未返回可解析的 JSON" not in output
    assert cli_planning == []

    payload = _failure_payload(_diagnostic_run(tmp_path))
    assert payload["status"] == "planning_failed"
    assert payload["phase"] == "finalization"
    assert payload["candidate_file"] is None


def test_cli_no_candidate_is_marked_uncaptured(cli_planning, monkeypatch, capsys, tmp_path):
    failure = validate_tools.PlanConstraintError(
        [{"step": 0, "type": "exception", "note": "no candidate produced"}], candidate=None)
    failure.phase = "user_revision"
    failure.origin = "model"
    failure.attempts = 2
    monkeypatch.setattr(validate_tools, "plan_with_tool_check", _raising(failure))

    assert agent_a.main() == 2
    output = capsys.readouterr().out
    assert "未捕获" in output
    assert cli_planning == []

    run = _diagnostic_run(tmp_path)
    assert not (run / "failed_candidate.json").exists()
    payload = _failure_payload(run)
    assert payload["candidate_file"] is None
    assert _attempt_lines(run)[0]["captured"] is False


def test_cli_diagnostic_write_failure_keeps_original_error(
        cli_planning, monkeypatch, capsys, tmp_path):
    failure = validate_tools.PlanConstraintError([{
        "step": 4, "tool": "statistical_analysis_mixomics", "note": "scale_method=pareto is unsupported",
    }], candidate={"goal": "compare groups"})
    failure.phase = "initial"
    failure.origin = "plan_schema"
    failure.attempts = 3
    monkeypatch.setattr(validate_tools, "plan_with_tool_check", _raising(failure))

    def broken_directory(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(planning_diagnostics, "create_run_directory", broken_directory)
    assert agent_a.main() == 2
    output = capsys.readouterr().out
    assert "scale_method=pareto" in output
    assert "诊断保存失败" in output and "disk full" in output
    assert cli_planning == []
    assert not any(path.is_dir() for path in Path(tmp_path).iterdir())


def test_cli_json_parse_failure_is_saved(cli_planning, monkeypatch, capsys, tmp_path):
    failure = validate_tools.PlanConstraintError([{
        "step": 0, "type": "json_parse", "tool": "", "path": "",
        "note": "模型响应无法解析为 JSON: bad payload",
    }], candidate=None)
    failure.phase = "initial"
    failure.origin = "model"
    failure.attempts = 3
    monkeypatch.setattr(validate_tools, "plan_with_tool_check", _raising(failure))

    assert agent_a.main() == 2
    output = capsys.readouterr().out
    assert "模型响应无法解析为 JSON" in output
    assert "LLM 未返回可解析的 JSON" not in output
    assert cli_planning == []
    payload = _failure_payload(_diagnostic_run(tmp_path))
    assert payload["violations"][0]["type"] == "json_parse"


def test_cli_final_validation_failure_is_controlled(cli_planning, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(validate_tools, "validate_mcp_plan", lambda *a, **k: [{
        "status": "error", "step": 5, "tool": "statistical_analysis_mixomics",
        "note": "mcp capability mismatch",
    }])
    assert agent_a.main() == 2
    output = capsys.readouterr().out
    assert "mcp capability mismatch" in output
    assert cli_planning == []

    run = _diagnostic_run(tmp_path)
    payload = _failure_payload(run)
    assert payload["phase"] == "final_validation"
    assert payload["candidate_file"] == "failed_candidate.json"
    assert (run / "failed_candidate.json").is_file()


def test_diagnostics_export_actual_attempts_and_request_phases(tmp_path):
    from src.run_directories import TIMESTAMP_PATTERN
    planner = SimpleNamespace(
        prompt_audit=[{"phase": "compiled_contract_repair", "logical_request": 4,
                       "candidate_attempt": 2, "messages": [{"role": "user", "content": "actual request"}]}],
        planning_attempts=[{"phase": "compiled_contract", "outer_round": 3,
                            "candidate": {"steps": []}, "violations": [{"note": "actual failure"}]}],
        _planning_outer_round=3, _logical_request_count=4)
    saved = planning_diagnostics.save_planning_failure(
        tmp_path, phase="contract", origin="contract", attempts=3,
        violations=[{"note": "actual failure"}], candidate={"steps": []}, planner=planner)
    run = Path(saved["run_dir"])
    assert TIMESTAMP_PATTERN.fullmatch(run.name)
    payload = _failure_payload(run)
    assert payload["outer_round"] == 3 and payload["logical_requests"] == 4
    assert payload["planning_attempts_captured"] and payload["prompt_audit_captured"]
    assert _attempt_lines(run) == planner.planning_attempts
    assert json.loads((run / "planning_prompt_audit.json").read_text()) == planner.prompt_audit
    assert not (run / "original_plan.json").exists()
