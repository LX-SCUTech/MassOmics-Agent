"""Repair proposals retain inspected sources without accepting invalid plans."""
from copy import deepcopy

import pytest

from plan import type_repair


@pytest.fixture
def synthetic_catalog(monkeypatch):
    """Synthetic generic algorithm catalog for tests bound to alternative_artifact_types.

    These entries only exercise the type-graph branch: a statistical adapter whose
    primary input is feature_table_directory and whose alternative quantitative
    matrix port consumes the bound matrix, plus an internal-standard ratio normalizer.
    The tool names are fixture names that deliberately do not match any real MCP tool,
    so no real scientific capability (SIMCA validation, matrix resolution) is claimed.
    The original ``quantitative_matrix`` binding in ``_bindings`` is a synthetic
    contract; ``evaluate_candidate`` and ``resolve_flow`` stay real (unmocked).
    """
    statistical_entry = {
        "keyword": "synthetic_statistical_adapter",
        "stage": "statistical_analysis",
        "support_status": "supported",
        "mcp_tools": ["synthetic_statistical_adapter"],
        "primary_input": {
            "parameter": "input_dir",
            "artifact_type": "feature_table_directory",
            "alternative_artifact_types": ["quantitative_matrix"],
        },
        "primary_output": {"parameter": "output_dir", "artifact_type": "statistical_result_directory"},
        "required_parameters": ["input_dir", "output_dir"],
    }
    normalizer_entry = {
        "keyword": "synthetic_matrix_normalizer",
        "stage": "matrix_normalization",
        "support_status": "supported",
        "mcp_tools": ["synthetic_matrix_normalizer"],
        "primary_input": {
            "parameter": "input_dir",
            "artifact_type": "feature_table_directory",
            "alternative_artifact_types": ["quantitative_matrix"],
        },
        "primary_output": {"parameter": "output_dir", "artifact_type": "quantitative_matrix"},
        "required_parameters": ["input_dir", "output_dir"],
    }
    entries = [statistical_entry, normalizer_entry]
    monkeypatch.setattr(type_repair, "catalog_entries", lambda: entries)
    return entries


def _step(number, source, *, tool="SIMCA", stage="statistical_analysis", params=None, output=None):
    return {"step_number": number, "stage": stage, "tools": [tool],
            "input_filename": source, "output_filename": output or f"out_{number}",
            "tool_parameters": {tool: params or {}}}


def _bindings(path="/study/source.tsv", *, mapped=True):
    mapping = {"status": "declared", "source": "/study/quantitative_matrix.schema.json",
               "matrix_schema": {"orientation": "feature_by_sample"}} if mapped else None
    return type_repair.bind_profile_source(path, {"quantitative_matrix"}, mapping)


def test_original_source_type_survives_unrelated_untyped_producer():
    steps = [_step(1, "/study/source.tsv", tool="unknown", stage="matrix_normalization"),
             _step(2, ["/study/source.tsv", "/study/metadata.csv"])]
    flow, _ = type_repair.resolve_flow(steps, {"quantitative_matrix"}, source_bindings=_bindings())
    assert flow[1]["input_types"] == {"quantitative_matrix"}
    assert flow[0]["output_types"] == set()


@pytest.mark.parametrize("source", ["out_1", "/study/metadata.csv", "/other/existing.csv"])
def test_unknown_output_metadata_and_arbitrary_files_do_not_inherit_primary_type(source):
    steps = [_step(1, "/study/source.tsv", tool="unknown", stage="matrix_normalization"),
             _step(2, source)]
    flow, _ = type_repair.resolve_flow(steps, {"quantitative_matrix"}, source_bindings=_bindings())
    assert not flow[1]["input_types"]


def test_two_source_bindings_keep_distinct_artifact_types():
    bindings = {**_bindings(), **type_repair.bind_profile_source("/study/spectra", {"spectra_directory"})}
    steps = [_step(1, "/study/spectra", tool="unknown"), _step(2, "/study/source.tsv")]
    flow, _ = type_repair.resolve_flow(steps, source_bindings=bindings)
    assert flow[0]["input_types"] == {"spectra_directory"}
    assert flow[1]["input_types"] == {"quantitative_matrix"}


def test_declared_invalid_output_takes_precedence_over_matching_source_path():
    steps = [_step(1, "/study/source.tsv", tool="unknown", output="/study/source.tsv"),
             _step(2, "/study/source.tsv")]
    flow, _ = type_repair.resolve_flow(steps, source_bindings=_bindings())
    assert not flow[1]["input_types"]


def test_missing_branch_is_visible_proposal_not_silent_parameter_or_model_repair(synthetic_catalog):
    steps = [_step(1, "/study/source.tsv", tool="unknown", stage="matrix_normalization"),
             _step(2, "/study/source.tsv", tool="synthetic_statistical_adapter",
                   params={"model_type": "oplsda", "ortho_components": 0})]
    original = deepcopy(steps)
    choice = type_repair.choose_tool(steps, 1, ["synthetic_statistical_adapter"], source_bindings=_bindings())
    proposal = next(c for c in choice["candidates"] if c["tool"] == "synthetic_statistical_adapter")
    assert proposal["requires_parameter_repair"]
    assert proposal["params"] == {"model_type": "oplsda", "ortho_components": 0,
                                  "input_type": "quantitative_matrix",
                                  "matrix_schema": "/study/quantitative_matrix.schema.json"}
    assert choice["tool"] is None and not choice["changed"]
    assert not type_repair.apply_tool_choice(steps[1], choice)["applied"]
    assert steps == original


def test_unmapped_external_matrix_does_not_gain_a_mapping_proposal(synthetic_catalog):
    choice = type_repair.choose_tool(
        [_step(1, "/study/source.tsv", tool="synthetic_statistical_adapter")], 0,
        ["synthetic_statistical_adapter"], source_bindings=_bindings(mapped=False))
    assert not choice["candidates"]


def test_producer_matrix_can_offer_explicit_branch_without_copying_raw_source_schema(synthetic_catalog):
    steps = [_step(1, "/study/source.tsv", stage="matrix_normalization",
                   tool="synthetic_matrix_normalizer", output="ratios"),
             _step(2, "ratios", tool="synthetic_statistical_adapter", params={"model_type": "plsda"})]
    choice = type_repair.choose_tool(steps, 1, ["synthetic_statistical_adapter"], source_bindings=_bindings())
    proposal = next(c for c in choice["candidates"] if c["tool"] == "synthetic_statistical_adapter")
    assert proposal["params"] == {"model_type": "plsda", "input_type": "quantitative_matrix"}
    assert proposal["requires_parameter_repair"]


@pytest.mark.parametrize("artifact,params", [
    ("feature_table_directory", {"model_type": "plsda"}),
    ("quantitative_matrix", {"model_type": "oplsda", "input_type": "quantitative_matrix"}),
])
def test_compatible_explicit_input_branch_is_kept(artifact, params, synthetic_catalog):
    steps = [_step(1, "/study/source.tsv", tool="synthetic_statistical_adapter", params=params)]
    choice = type_repair.choose_tool(steps, 0, ["synthetic_statistical_adapter"],
        source_bindings=type_repair.bind_profile_source("/study/source.tsv", {artifact}))
    assert choice["tool"] == "synthetic_statistical_adapter" and choice["kept_reason"] == "already_compatible"
    assert choice["params"] == params
    assert not choice["requires_parameter_repair"]


def test_explicit_incompatible_port_is_only_proposed_not_accepted(synthetic_catalog):
    steps = [_step(1, "/study/source.tsv", tool="synthetic_statistical_adapter",
                   params={"input_type": "feature_table"})]
    choice = type_repair.choose_tool(steps, 0, ["synthetic_statistical_adapter"],
                                     source_bindings=_bindings())
    assert choice["tool"] is None
    assert choice["candidates"][0]["requires_parameter_repair"]
    assert steps[0]["tool_parameters"]["synthetic_statistical_adapter"]["input_type"] == "feature_table"


@pytest.mark.parametrize("roles,selected,expected", [
    ({"IS label": "internal_standard", "x": "measurement"}, None, False),
    ({"IS label": "internal_standard"}, "IS label", False),
    ({"IS label": "internal_standard"}, "IS_label", True),
    ({"x": "measurement"}, None, True),
    ({"a": "internal_standard", "b": "internal_standard"}, None, True),
    ({"a": "internal_standard", "b": "internal_standard"}, "b", False),
])
def test_normalizer_discovery_checks_exact_declared_standard_roles(roles, selected, expected):
    from src.tool_capabilities import matrix_normalization_capability_issues
    params = {"matrix_schema": {"schema_version": 1, "feature_roles": roles},
              "internal_standard_id": selected}
    original = deepcopy(params)
    issues = matrix_normalization_capability_issues(params)
    assert bool(issues) is expected
    if issues:
        assert issues[0]["available_internal_standard_ids"] == [
            feature for feature, role in roles.items() if role == "internal_standard"]
    assert params == original
