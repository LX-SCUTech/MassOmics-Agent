"""Staged phase contracts, contract repair and supervised model identity.

Current public statistics contract (``src/tool_catalog.json``): supervised
models are selected by the registered MCP tool name
``statistics_supervised_opls_da`` / ``statistics_supervised_pls_da`` and their
scientific parameters live in the nested ``parameters`` object. ``model_type``
no longer switches identity and the retired ``SIMCA`` / ``MZMine-ADAP``
keywords no longer exist.

A current 03 invocation declares *two* inputs, ordered exactly like the
catalog endpoints: the primary ``input_dir`` (the processed matrix, artifact
``feature_table_directory``) and the additional ``metadata_csv`` (artifact
``sample_metadata_csv``). The metadata is therefore a plain path in
``input_filename``, never an executor-owned key inside ``tool_parameters``.

Positive fixtures use real files created under ``tmp_path``; the inspected
source binding and the metadata role facts are supplied the way the planner
supplies them, so every hard check (``choose_tool`` screening,
``compile_semantic_plan``, ``validate_plan``, ``to_mcp_plan``,
``validate_mcp_plan``) runs unmocked. Only the model completion is injected.
"""
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from plan.planner import Planner
from plan.schema import PlanDocument
from plan.type_repair import bind_profile_source, resolve_flow
from plan.validate_tools import (
    PlanConstraintError, _profile_artifacts, compile_semantic_plan,
    to_mcp_plan, validate_mcp_plan, validate_tool,
)

CATALOG = Path(__file__).resolve().parents[1] / "src" / "tool_catalog.json"

OPLS = "statistics_supervised_opls_da"
FEATURE_DETECTION = "ms_preprocessing_mzmine"
# Retired in the current catalog: no supported entry carries these names.
RETIRED_TOOL = "SIMCA"
RETIRED_FEATURE_DETECTION = "MZMine-ADAP"

# The retained scientific choice: model identity is the tool name; transform,
# scaling and the predictive/orthogonal capacities are nested parameters.
# ``comparison_groups`` only names the two original metadata groups: it merges
# and renames nothing, and it keeps OPLS-DA's exactly-two-group requirement
# independent of how many groups future fixtures observe.
OPLS_PARAMETERS = {"transform_method": "none", "scale_method": "pareto",
                   "pred_components": 1, "ortho_components": 1,
                   "use_fc_threshold": False,
                   "comparison_groups": ["Control", "Treatment"]}

# Executor-owned keys the catalog declares for this entry. They must arrive
# through ``input_filename`` ordering, never through ``tool_parameters``.
EXECUTOR_OWNED = ("input_dir", "output_dir", "metadata_csv")


def _opls_parameters(**overrides):
    return {**deepcopy(OPLS_PARAMETERS), **overrides}


def _write_matrix(path, samples=("S1", "S2", "S3", "S4"), features=("F1", "F2", "F3")):
    """Real feature-by-sample table accepted by the current public entry."""
    rows = ["feature_id,mz,rt_med," + ",".join(samples)]
    for index, feature in enumerate(features):
        rows.append(f"{feature},{100 + index},{1 + index}," +
                    ",".join(str(100 + 10 * index + column + 1)
                             for column in range(len(samples))))
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def _write_metadata(path, labelled=True):
    """Real two-group sample metadata; ``labelled=False`` leaves groups unknown."""
    if labelled:
        rows = ["sample,group,Batch", "S1,Control,B1", "S2,Control,B1",
                "S3,Treatment,B1", "S4,Treatment,B1"]
    else:
        rows = ["sample,Batch", "S1,B1", "S2,B1", "S3,B1", "S4,B1"]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def _inputs(matrix, metadata=None):
    """Two inputs in catalog endpoint order: processed matrix, then metadata."""
    names = [str(matrix)]
    if metadata is not None:
        names.append(str(metadata))
    return names


def _step(number, phase, matrix, metadata=None):
    return {"step_number": number, "phase": phase, "stage": "statistical_analysis",
            # OPLS-DA runs only the OPLS model this entry names; no PCA claim.
            "description": "OPLS-DA supervised fit of the processed matrix",
            "tools": [OPLS], "input_filename": _inputs(matrix, metadata),
            "output_filename": f"statistics_{number}",
            "tool_parameters": {OPLS: {"parameters": _opls_parameters()}}}


def _plan(matrix, metadata=None):
    return {"goal": "Explore observed matrix without a log transform",
            "steps": [_step(1, "phase_1", matrix, metadata), _step(2, "phase_2", matrix, metadata)],
            "execution_strategy": "staged_autonomous_replanning", "exploration_phase": "phase_1",
            "replanning_budget": 2}


def _profile(matrix, metadata=None):
    """Data profile the way the planner observes it: inspected, then bound."""
    profile = {"stage": "table", "kinds": ["table_peak"],
               "biological_groups": ["Control", "Treatment"]}
    if metadata is not None:
        profile["sample_roles"] = {"status": "observed", "source": str(metadata),
                                   "value": {"Control": 2, "Treatment": 2}}
    return profile


def _planner(matrix, metadata=None, *replies):
    """Real Planner with one scripted completion per logical request."""
    requests = []
    responses = iter(replies)

    def completion(messages):
        requests.append(messages)
        return json.dumps(next(responses))

    planner = Planner(SimpleNamespace(generic_only=True), completion=completion)
    planner._data_profile = _profile(matrix, metadata)
    planner._source_bindings = bind_profile_source(str(matrix), {"feature_table_directory"})
    return planner, requests


def _repair(planner, plan, failures):
    """Run the real narrow contract repair on an already-validated document."""
    document = PlanDocument(**plan)
    return planner.repair_compiled_contracts(document, failures)


def _assert_opls_identity(document, position=0):
    step = document.steps[position]
    assert step.tools == [OPLS]
    assert set(step.tool_parameters) == {OPLS}
    wrapper = step.tool_parameters[OPLS]
    parameters = wrapper["parameters"]
    assert "model_type" not in wrapper and "model_type" not in parameters
    assert not set(EXECUTOR_OWNED) & set(wrapper), "executor-owned keys belong to input_filename"
    assert not set(EXECUTOR_OWNED) & set(parameters)
    return parameters


def _assert_both_inputs(document, matrix, metadata, position=0):
    """Two declared inputs, ordered as the catalog endpoints, both real files."""
    names = document.steps[position].input_filename
    assert names == _inputs(matrix, metadata)
    assert len(names) == 2
    assert Path(names[0]).is_file() and Path(names[1]).is_file()


def _assert_real_compile_passes(planner, plan):
    """Positive precondition: the candidate itself passes the real hard checks."""
    from plan.validate_tools import _prepare_candidate

    enriched, mcp_plan, failures = _prepare_candidate(PlanDocument(**plan), planner._data_profile)
    assert failures == [], failures
    assert mcp_plan is not None
    return enriched, mcp_plan


def test_semantic_compilation_preserves_distinct_phase_boundaries(tmp_path):
    matrix = _write_matrix(tmp_path / "processed_matrix.csv")
    metadata = _write_metadata(tmp_path / "sample_metadata.csv")
    original = _plan(matrix, metadata)
    PlanDocument(**original)
    compiled = compile_semantic_plan(original)
    assert [(s["step_number"], s["phase"]) for s in compiled["steps"]] == [(1, "phase_1"), (2, "phase_2")]
    assert [s["tools"] for s in compiled["steps"]] == [[OPLS], [OPLS]]
    # Two inputs survive compilation in endpoint order for every step.
    assert [s["input_filename"] for s in compiled["steps"]] == [
        _inputs(matrix, metadata), _inputs(matrix, metadata)]
    PlanDocument(**compiled)
    assert compile_semantic_plan(compiled)["steps"] == compiled["steps"]
    assert original == _plan(matrix, metadata)


def test_contract_repair_rebinds_removed_empty_exploration_phase(tmp_path):
    matrix = _write_matrix(tmp_path / "processed_matrix.csv")
    metadata = _write_metadata(tmp_path / "sample_metadata.csv")
    original = _plan(matrix, metadata)
    original["steps"][0].update(stage="feature_detection", tools=[FEATURE_DETECTION],
        description="Unnecessary feature detection on an existing feature matrix", tool_parameters={},
        input_filename=[str(matrix)], output_filename="peaks")
    candidate = deepcopy(original["steps"][1])
    # The retained scientific choice is unchanged; the first phase disappears
    # because its only invalid preprocessing step was removed by A.
    planner, requests = _planner(matrix, metadata, {"steps": [candidate]})
    result = _repair(planner, original, [{
        "step": 1, "tool": FEATURE_DETECTION, "type": "input_contract", "status": "error",
        "note": "input requires converted mzML; observed input is an existing feature matrix"}])
    assert result.exploration_phase == "phase_2"
    assert result.steps[0].phase == "phase_2"
    assert _assert_opls_identity(result) == _opls_parameters()
    _assert_both_inputs(result, matrix, metadata)
    assert any(item.kind == "execution_adjustment" and "exploration_phase" in item.summary
               for item in result.method_trace.execution_transformations)
    assert len(requests) == 1
    # The repaired document went through the real MCP conversion and hard checks.
    mcp_plan = to_mcp_plan(json.loads(result.to_json()))
    assert mcp_plan["steps"][0]["tools"] == [OPLS]
    # Tool approval is performed by the later independent scientific review.
    hard_errors = [row for row in validate_mcp_plan(mcp_plan, planner._data_profile)
                   if row.get("type") != "tool_decision"]
    assert hard_errors == [], hard_errors


def test_contract_repair_receives_trusted_original_constraints(tmp_path):
    matrix = _write_matrix(tmp_path / "processed_matrix.csv")
    metadata = _write_metadata(tmp_path / "sample_metadata.csv")
    original = _plan(matrix, metadata)
    original["steps"] = original["steps"][:1]
    planner, requests = _planner(matrix, metadata, {"steps": deepcopy(original["steps"])})
    planner._input_constraints = "USER-SOURCE-ONLY: already log transformed; no additional log"
    planner._provenance = [{"kind": "user_input", "source": "user",
                            "text": "TRUE-USER-REQUIREMENT: use measured matrix"}]
    result = _repair(planner, original, [{
        "step": 1, "type": "input_contract", "status": "error", "note": "Confirm matrix input"}])
    assert len(requests) == 1
    system, user = requests[0][0]["content"], requests[0][1]["content"]
    # The trusted caller text is verbatim in one rendered prompt; only the model
    # system prompt may carry the repair guidance.
    assert planner._input_constraints in user
    assert "TRUE-USER-REQUIREMENT: use measured matrix" in user
    assert "无关" in system + user and "科学参数" in system + user
    # Original constraints changed no scientific parameter or declared input.
    assert _assert_opls_identity(result) == _opls_parameters()
    _assert_both_inputs(result, matrix, metadata)


def test_contract_repair_accepts_a_legal_processed_matrix_and_metadata_candidate(tmp_path):
    # The real 03 contract needs both inputs; a one-input candidate is invalid
    # and the two-input candidate must pass the unmocked hard checks.
    matrix = _write_matrix(tmp_path / "processed_matrix.csv")
    metadata = _write_metadata(tmp_path / "sample_metadata.csv")
    original = _plan(matrix, metadata)
    original["steps"] = original["steps"][:1]
    legal = deepcopy(original["steps"])
    illegal = deepcopy(original["steps"])
    illegal[0]["input_filename"] = [str(matrix)]
    planner, requests = _planner(matrix, metadata, {"steps": illegal}, {"steps": legal})
    result = _repair(planner, original, [{
        "step": 1, "tool": OPLS, "type": "input_contract", "status": "error",
        "note": "输入数量不足：工具 statistics_supervised_opls_da 需要 2 个输入"}])
    # First candidate was rejected by real validation, the second was accepted.
    assert len(requests) == 2
    assert "输入数量不足" in requests[1][1]["content"]
    _assert_both_inputs(result, matrix, metadata)
    assert _assert_opls_identity(result) == _opls_parameters()


@pytest.mark.parametrize("same_source", [True, False], ids=["same_source", "distinct_sources"])
def test_same_phase_registered_statistical_calls_remain_distinct(tmp_path, same_source):
    # Same phase and, in the first case, the very same two inputs: independence
    # must come from the separate invocations, not from differing sources.
    matrix = _write_matrix(tmp_path / "processed_matrix.csv")
    other_matrix = _write_matrix(tmp_path / "processed_matrix_b.csv",
                                 samples=("S5", "S6", "S7", "S8"))
    metadata = _write_metadata(tmp_path / "sample_metadata.csv")
    original = _plan(matrix, metadata)
    original["steps"][1]["phase"] = "phase_1"
    original["steps"][1]["tool_parameters"] = {
        OPLS: {"parameters": _opls_parameters(pred_components=1, ortho_components=2)}}
    if not same_source:
        original["steps"][1]["input_filename"] = _inputs(other_matrix, metadata)
    compiled = compile_semantic_plan(original)
    assert len(compiled["steps"]) == 2
    assert [step["phase"] for step in compiled["steps"]] == ["phase_1", "phase_1"]
    assert [step["output_filename"] for step in compiled["steps"]] == ["statistics_1", "statistics_2"]
    assert [step["tools"] for step in compiled["steps"]] == [[OPLS], [OPLS]]
    # Each invocation keeps its own scientific parameters and its own inputs.
    assert [step["tool_parameters"][OPLS]["parameters"] for step in compiled["steps"]] == [
        original["steps"][0]["tool_parameters"][OPLS]["parameters"],
        original["steps"][1]["tool_parameters"][OPLS]["parameters"]]
    expected_inputs = (_inputs(matrix, metadata) if same_source
                       else _inputs(other_matrix, metadata))
    assert [step["input_filename"] for step in compiled["steps"]] == [
        _inputs(matrix, metadata), expected_inputs]
    if same_source:
        assert compiled["steps"][0]["input_filename"] == compiled["steps"][1]["input_filename"]
    PlanDocument(**compiled)


def test_unphased_registered_calls_keep_invocations_and_model_identity(tmp_path):
    matrix = _write_matrix(tmp_path / "processed_matrix.csv")
    metadata = _write_metadata(tmp_path / "sample_metadata.csv")
    original = _plan(matrix, metadata)
    original.pop("execution_strategy")
    original.pop("exploration_phase")
    for step in original["steps"]:
        step.pop("phase")
    compiled = compile_semantic_plan(original)
    assert len(compiled["steps"]) == 2
    assert [step["tools"] for step in compiled["steps"]] == [[OPLS], [OPLS]]
    assert all(step["tool_parameters"] == {OPLS: {"parameters": _opls_parameters()}}
               for step in compiled["steps"])
    # Without phasing nothing else may force a merge: each invocation keeps its
    # own output and both inputs, so no unphased assumption array is required.
    assert [step["output_filename"] for step in compiled["steps"]] == ["statistics_1", "statistics_2"]
    assert [step["input_filename"] for step in compiled["steps"]] == [
        _inputs(matrix, metadata), _inputs(matrix, metadata)]
    assert not any("PLS-DA" in text for text in compiled["steps"][0].get("assumptions", []))
    PlanDocument(**compiled)


def test_existing_but_reordered_exploration_anchor_remains_invalid(tmp_path):
    matrix = _write_matrix(tmp_path / "processed_matrix.csv")
    metadata = _write_metadata(tmp_path / "sample_metadata.csv")
    original = _plan(matrix, metadata)
    original["steps"] = list(reversed(original["steps"]))
    with pytest.raises(ValidationError, match="exploration_phase must be the first"):
        PlanDocument(**original)


def test_contract_repair_does_not_rebind_a_retained_reordered_anchor(tmp_path):
    matrix = _write_matrix(tmp_path / "processed_matrix.csv")
    metadata = _write_metadata(tmp_path / "sample_metadata.csv")
    original = _plan(matrix, metadata)
    reordered = {"steps": list(reversed(deepcopy(original["steps"])))}
    planner, requests = _planner(matrix, metadata, reordered, reordered, reordered)
    with pytest.raises(PlanConstraintError, match="exploration_phase must be the first") as caught:
        _repair(planner, original, [{
            "step": 1, "type": "input_contract", "status": "error", "note": "Confirm matrix input"}])
    assert len(requests) == 3
    assert caught.value.candidate["exploration_phase"] == "phase_1"


def test_retired_identities_and_current_two_input_contract(tmp_path):
    # Migration guard: the fixtures above must stay on the current public
    # contract; re-adding the retired names would otherwise pass silently.
    for retired in (RETIRED_TOOL, RETIRED_FEATURE_DETECTION):
        assert validate_tool(retired, "statistical_analysis")["status"] == "fallback"
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    assert not any(entry["keyword"] == RETIRED_TOOL for entry in catalog["tools"])
    assert not any(entry["keyword"] == RETIRED_FEATURE_DETECTION for entry in catalog["tools"])
    opls = next(entry for entry in catalog["tools"] if entry["keyword"] == OPLS)
    assert opls["stage"] == "statistical_analysis" and opls["mcp_tools"] == [OPLS]
    # The entry really declares two ordered endpoints: matrix, then metadata.
    assert [(item["parameter"], item["artifact_type"])
            for item in (opls["primary_input"], *opls["additional_inputs"])] == [
        ("input_dir", "feature_table_directory"), ("metadata_csv", "sample_metadata_csv")]
    # The nested names used by the fixtures are producer parameters of this
    # entry, not of some other backend.
    from src.tools.statistics.supervised.opls_da import FORWARDED_PARAMETERS
    assert set(OPLS_PARAMETERS) <= set(FORWARDED_PARAMETERS)


def test_positive_candidate_passes_real_hard_checks(tmp_path):
    # Known group labels are checked against a real metadata file; no group
    # facts are invented to make the fixture pass.
    matrix = _write_matrix(tmp_path / "processed_matrix.csv")
    metadata = _write_metadata(tmp_path / "sample_metadata.csv")
    plan = _plan(matrix, metadata)
    plan["steps"] = plan["steps"][:1]
    planner, _ = _planner(matrix, metadata)
    enriched, mcp_plan = _assert_real_compile_passes(planner, plan)
    step = enriched["steps"][0]
    assert step["tools"] == [OPLS]
    assert set(step["tool_parameters"]) == {OPLS}
    assert mcp_plan["steps"][0]["tools"] == [OPLS]
    # Metadata is a declared input port, never an executor-owned parameter key.
    assert mcp_plan["steps"][0]["input_filename"] == _inputs(matrix, metadata)
    assert not set(EXECUTOR_OWNED) & set(mcp_plan["steps"][0]["tool_parameters"][OPLS])
    # Explicit source bindings carry each independently inspected input type.
    bindings = {**planner._source_bindings,
                **bind_profile_source(str(metadata), {"sample_metadata_csv"})}
    flow, _ = resolve_flow([step], _profile_artifacts(planner._data_profile),
                           source_bindings=bindings)
    assert flow[0]["input_types"] == {"feature_table_directory", "sample_metadata_csv"}
