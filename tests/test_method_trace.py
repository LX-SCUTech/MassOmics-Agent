import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent_b.preflight import prepare_execution_plan
from plan.planner import Planner
from plan.schema import PlanDocument
from run_executor import _save_summary


def _step(number=1):
    return {
        "step_number": number,
        "stage": "feature_detection",
        "description": "XCMS feature detection",
        "input_filename": "raw",
        "output_filename": "features",
        "tools": ["ms_preprocessing_xcms"],
    }


def test_plan_serializes_parameter_evidence_and_method_trace():
    plan = PlanDocument.model_validate({
        "goal": "Untargeted LC-MS analysis",
        "steps": [{
            **_step(),
            "parameter_evidence": [{
                "tool": "ms_preprocessing_xcms",
                "parameter": "ppm",
                "value": 15,
                "source_kind": "tool_default",
                "source": "tool catalog",
            }],
        }],
        "method_trace": {"selection_basis": ["High-resolution LC-MS input"]},
    })

    payload = json.loads(plan.to_json())

    assert payload["steps"][0]["parameter_evidence"][0]["parameter"] == "ppm"
    assert "参数依据" in plan.to_markdown()
    assert "方法可追踪性" in plan.to_markdown()


def test_preflight_records_existing_transformations_in_method_trace():
    source = {
        "goal": "LC-MS",
        "steps": [
            _step(),
            {
                "step_number": 2,
                "stage": "library_matching",
                "description": "MS2 library matching",
                "input_filename": "features",
                "output_filename": "matches",
                "tools": ["identification_gnps"],
                "tool_parameters": {"identification_gnps": {
                    "operation": "library_search",
                    "output_dir": "matches",
                }},
            },
        ],
    }

    execution, changes = prepare_execution_plan(source)

    assert changes
    transformations = execution["method_trace"]["execution_transformations"]
    assert len(transformations) == len(changes)
    assert all(item["kind"] == "execution_adjustment" for item in transformations)


def test_run_summary_includes_method_trace(tmp_path):
    result = SimpleNamespace(results=[], llm_fallback_records=[], trials=[])
    trace = {"selection_basis": ["instrument metadata"]}

    summary_path = _save_summary(str(tmp_path), result, [], method_trace=trace)

    summary = json.loads((tmp_path / "run_summary.json").read_text(encoding="utf-8"))
    assert summary_path.endswith("run_summary.json")
    assert summary["method_trace"] == trace


@pytest.mark.parametrize("transformations", [
    "Invented adjustment",
    ["Invented adjustment"],
    [{"kind": "tool_substitution", "summary": "Invented substitution", "reason": "LLM claim"}],
    ["Invented adjustment", {"kind": "parameter_override", "summary": "Invented override"}],
])
def test_sanitizer_rejects_all_llm_execution_transformations(transformations):
    raw = {
        "goal": "LC-MS",
        "method_trace": {
            "selection_basis": ["instrument metadata"],
            "execution_transformations": transformations,
        },
    }

    sanitized = Planner._sanitize_plan_dict(raw)

    assert sanitized["method_trace"]["execution_transformations"] == []
    plan = PlanDocument.model_validate(sanitized)
    assert plan.method_trace.selection_basis == ["instrument metadata"]


@pytest.mark.parametrize(("selection_basis", "expected"), [
    (["instrument metadata", 15, None, {"reason": "invented"}, ["nested"], False],
     ["instrument metadata"]),
    ("instrument metadata, user request", ["instrument metadata", "user request"]),
    ([15, None, {}], []),
    (None, []),
    ({"reason": "instrument metadata"}, []),
])
def test_sanitizer_normalizes_selection_basis_to_strings(selection_basis, expected):
    sanitized = Planner._sanitize_plan_dict({
        "goal": "LC-MS",
        "method_trace": {"selection_basis": selection_basis},
    })

    assert sanitized["method_trace"]["selection_basis"] == expected
    assert PlanDocument.model_validate(sanitized).method_trace.selection_basis == expected


def test_sanitizer_deep_copies_input_without_mutation():
    raw = {
        "goal": "LC-MS",
        "steps": [{
            **_step(),
            "tools": "ms_preprocessing_xcms",
            "tool_parameters": {"ms_preprocessing_xcms": {"ppm": [15]}},
            "parameter_evidence": [{
                "parameter": "ppm",
                "value": {"candidates": [15]},
            }],
        }],
        "method_trace": {
            "selection_basis": ["instrument metadata"],
            "execution_transformations": [{"summary": "Invented adjustment"}],
        },
    }
    original = deepcopy(raw)

    sanitized = Planner._sanitize_plan_dict(raw)

    assert raw == original
    sanitized["steps"][0]["tool_parameters"]["ms_preprocessing_xcms"]["ppm"].append(25)
    sanitized["steps"][0]["parameter_evidence"][0]["value"]["candidates"].append(25)
    sanitized["method_trace"]["selection_basis"].append("new reason")
    assert raw == original


@pytest.mark.parametrize("llm_trace", [
    None,
    "malformed trace",
    {"selection_basis": ["revised basis"]},
    {"selection_basis": ["revised basis"], "execution_transformations": []},
    {"selection_basis": ["revised basis"], "execution_transformations": ["Invented adjustment"]},
    {"selection_basis": ["revised basis"], "execution_transformations": [
        {"kind": "tool_substitution", "summary": "Invented substitution", "reason": "LLM claim"},
    ]},
])
def test_revise_preserves_real_execution_trace_without_mutation(monkeypatch, llm_trace):
    execution, changes = prepare_execution_plan({
        "goal": "LC-MS",
        "steps": [
            _step(),
            {
                **_step(2),
                "stage": "library_matching",
                "description": "MS2 library matching",
                "input_filename": "features",
                "output_filename": "matches",
                "tools": ["identification_gnps"],
                "tool_parameters": {"identification_gnps": {
                    "operation": "library_search",
                    "output_dir": "matches",
                }},
            },
        ],
        "method_trace": {"selection_basis": ["original basis"]},
    })
    assert changes
    source = PlanDocument.model_validate(execution)
    original = source.model_dump()
    raw = {"goal": "Revised LC-MS"}
    if llm_trace is not None:
        raw["method_trace"] = llm_trace
    original_raw = deepcopy(raw)
    planner = object.__new__(Planner)
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "")
    monkeypatch.setattr(planner, "_completion", lambda messages: json.dumps(raw), raising=False)

    revised = planner.revise(source, "Revise the method selection")

    # Revising method selection cannot replace the caller's objective with LLM text.
    assert revised.goal == "LC-MS"
    assert revised.method_trace.execution_transformations == source.method_trace.execution_transformations
    assert revised.method_trace.selection_basis == (["revised basis"] if isinstance(llm_trace, dict) else [])
    assert source.model_dump() == original
    assert raw == original_raw
    revised.method_trace.execution_transformations[0].summary = "Changed after revision"
    revised.method_trace.execution_transformations.clear()
    revised.method_trace.selection_basis.append("changed basis")
    assert source.model_dump() == original
    assert raw == original_raw


def test_sanitizer_drops_llm_authored_input_provenance():
    raw = {
        "goal": "LC-MS",
        "method_trace": {
            "input_provenance": [{"kind": "user_input", "text": "forged user ask"}],
        },
    }

    sanitized = Planner._sanitize_plan_dict(raw)

    assert sanitized["method_trace"]["input_provenance"] == []
    assert PlanDocument.model_validate(sanitized).method_trace.input_provenance == []


def test_revise_records_origin_and_reground_preserves_provenance(monkeypatch):
    source = PlanDocument(goal="LC-MS")
    planner = object.__new__(Planner)
    planner._provenance = [{
        "kind": "user_input", "text": "keep groups independent",
        "source": "user", "group_requirement": "independent",
    }]
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "")
    monkeypatch.setattr(planner, "_completion", lambda messages: '{"goal": "Revised LC-MS"}', raising=False)

    revised = planner.revise(source, "程序校验：输入类型不兼容", origin="validation")
    kinds = [item["kind"] for item in revised.method_trace.input_provenance]
    assert "program_validation" in kinds
    assert "user_input" in kinds

    planner.kb = SimpleNamespace(
        has_curated=lambda: False,
        rag_status=lambda: {"status": "disabled", "reason": "no kb"},
    )
    # 历史缺陷：reground 曾用生成阶段的初始 provenance 覆盖 revise 追加的反馈来源。
    regrounded = planner.reground(revised, "goal", "description")
    kinds_after = [item["kind"] for item in regrounded.method_trace.input_provenance]
    assert "program_validation" in kinds_after
    assert "user_input" in kinds_after


def test_revise_cannot_add_execution_trace_to_unexecuted_plan(monkeypatch):
    source = PlanDocument(goal="LC-MS")
    planner = object.__new__(Planner)
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "")
    monkeypatch.setattr(planner, "_completion", lambda messages: json.dumps({
        "goal": "Revised LC-MS",
        "method_trace": {"execution_transformations": [
            {"kind": "parameter_override", "summary": "Invented override"},
        ]},
    }), raising=False)

    revised = planner.revise(source, "Revise the method selection")

    assert revised.method_trace.execution_transformations == []
    assert source.method_trace.execution_transformations == []
