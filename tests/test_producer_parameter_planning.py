"""Planner checks the real producer behind a generic parameters object."""
from copy import deepcopy

import pytest

from plan import validate_tools


def _plan(tool, stage, parameters):
    return {"goal": "Check callable parameters", "steps": [{
        "step_number": 1, "stage": stage, "tools": [tool],
        "input_filename": "upstream", "output_filename": "output",
        "tool_parameters": {tool: {
            "input_dir": "upstream", "output_dir": "output",
            "parameters": parameters,
        }},
    }]}


@pytest.mark.parametrize("tool,stage,parameters,unknown", [
    ("identification_cfmid", "library_matching", {"reference_path": "library.json"}, "reference_path"),
    ("pathway_enrichment_mummichog", "enrichment_analysis", {"mapping_file": "mapping.tsv"}, "mapping_file"),
    ("pathway_enrichment_mummichog", "enrichment_analysis", {"pvalue_threshold": .05}, "pvalue_threshold"),
])
def test_real_producer_rejects_unknown_nested_names_without_rewriting(tool, stage, parameters, unknown):
    plan = _plan(tool, stage, parameters)
    before = deepcopy(plan)
    errors = validate_tools._dispatch_plan_errors(plan)
    assert any(unknown in row["note"] for row in errors)
    assert plan == before


@pytest.mark.parametrize("tool,stage,parameters", [
    ("identification_cfmid", "library_matching", {"ionization": "[M+H]+", "ppm_tol": 10.0}),
    ("pathway_enrichment_mummichog", "enrichment_analysis", {"pvalue_cutoff": .05, "n_perm": 100}),
    ("ms_preprocessing_xcms", "feature_detection", {"grouping_scope": "pooled", "n_cores": 2}),
])
def test_actual_optional_producer_parameters_remain_accepted(tool, stage, parameters):
    assert validate_tools._dispatch_plan_errors(_plan(tool, stage, parameters)) == []


@pytest.mark.parametrize("parameters", [None, {}, {"grouping_scope": "metadata_groups"}])
def test_xcms_grouping_requires_nested_metadata_only_when_selected(parameters):
    values = {} if parameters is None else parameters
    errors = validate_tools._dispatch_plan_errors(_plan("ms_preprocessing_xcms", "feature_detection", values))
    assert any("metadata_csv" in row["note"] for row in errors) is (values.get("grouping_scope") == "metadata_groups")


@pytest.mark.parametrize("parameters", [False, [], "unexpected"])
def test_generic_nested_parameters_must_be_an_object(parameters):
    errors = validate_tools._dispatch_plan_errors(_plan("pathway_enrichment_mummichog", "enrichment_analysis", parameters))
    assert any("object" in row["note"] for row in errors)


def test_selected_route_does_not_accept_another_gnps_operations_parameters():
    plan = _plan("identification_gnps", "library_matching", {"seed_score_min": .7})
    values = plan["steps"][0]["tool_parameters"]["identification_gnps"]
    values["operation"] = "library_search"
    assert any("seed_score_min" in row["note"] for row in validate_tools._dispatch_plan_errors(plan))


def test_xcms_explicit_grouping_metadata_is_accepted(tmp_path):
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS1,A\n")
    plan = _plan("ms_preprocessing_xcms", "feature_detection", {
        "grouping_scope": "metadata_groups", "metadata_csv": str(metadata)})
    assert validate_tools._dispatch_plan_errors(plan) == []


def test_nested_producer_enum_is_checked_before_dispatch():
    plan = _plan("ms_preprocessing_xcms", "feature_detection", {"grouping_scope": "POSS"})
    errors = validate_tools._dispatch_plan_errors(plan)
    assert any("grouping_scope" in row["note"] and "POSS" in row["note"] for row in errors)


def test_msconvert_without_parameter_block_uses_registered_scan_default():
    plan = {"goal": "Convert raw input", "steps": [{"step_number": 1,
        "stage": "data_conversion", "tools": ["msconvert"],
        "input_filename": "raw", "output_filename": "mzml"}]}
    before = deepcopy(plan)
    errors = validate_tools.validate_plan(plan)
    assert not any("ms_level filters" in row.get("note", "") for row in errors)
    assert plan == before


@pytest.mark.parametrize("validator", [validate_tools.validate_plan, validate_tools.validate_mcp_plan])
def test_both_plan_boundaries_reject_invalid_nested_fields(validator):
    plan = _plan("identification_cfmid", "library_matching", {"reference_path": "library.json"})
    assert any(row.get("type") == "dispatch_contract" and "reference_path" in row["note"]
               for row in validator(plan))


def test_planner_displays_authoritative_nested_producer_fields(monkeypatch):
    from plan.planner import Planner
    from plan import runtime_capabilities

    # This proves prompt schemas, independently of installed external binaries.
    monkeypatch.setattr(runtime_capabilities, "inspect_tool", lambda name, **kwargs:
        runtime_capabilities.Capability(name, "fixture", None, "unknown"))
    monkeypatch.setattr(runtime_capabilities, "inspect_candidates", lambda _names: {})
    monkeypatch.setattr(Planner, "_reference_library_ctx", lambda self: "")
    planner = Planner.__new__(Planner)
    planner._data_profile = {"stage": "converted", "kinds": ["converted_mzml"]}
    text = planner._tool_catalog_ctx()
    assert "src.tools.identification.cfmid.cfm_id_annotation" in text
    assert '"ppm_tol": {"required": false' in text
    assert '"pvalue_cutoff": {"required": false' in text
    assert "parameters.metadata_csv" in text
    assert "Feature_ID, SMILES" in text


@pytest.mark.parametrize("tool,recipe", [
    ("pre_statistics_qc_pipeline", "qc_rlsc_v1"),
    ("pre_statistics_batch_pipeline", "batch_ratio_v1"),
])
def test_reviewed_recipe_remains_fresh_after_another_compile(tool, recipe):
    from plan.tool_decisions import bind_review_contracts, step_fingerprint
    from plan.type_repair import sanitize_tool_parameters

    step = {"step_number": 1, "stage": "statistical_analysis", "tools": [tool],
            "description": "执行完整六步并进行PCA质量复核。", "input_filename": "features",
            "output_filename": "matrix", "tool_parameters": {tool: {
                "recipe": recipe, "pca_n_components": 3}}}
    plan = validate_tools.compile_semantic_plan({"goal": "Check recipe review", "steps": [step]})
    sanitize_tool_parameters(plan["steps"])
    plan["method_trace"] = {"tool_decisions": [{"step_number": 1, "selected_tool": tool,
                                               "review_reason": "Review actual fixed recipe"}]}
    bind_review_contracts(plan)
    fingerprint = step_fingerprint(plan["steps"][0])
    repeated = validate_tools.compile_semantic_plan(plan)
    assert sanitize_tool_parameters(repeated["steps"]) == []
    assert step_fingerprint(repeated["steps"][0]) == fingerprint
    assert repeated["method_trace"]["tool_decisions"][0].get("status") != "stale"


def test_catalog_keeps_each_supervised_nested_contract_once(monkeypatch):
    import json
    from plan.planner import Planner
    from plan import runtime_capabilities
    from plan.validate_tools import _find_any_supported
    from src.tool_catalog import producer_parameter_contracts
    monkeypatch.setattr(runtime_capabilities, 'inspect_tool', lambda name, **kwargs:
        runtime_capabilities.Capability(name, 'fixture', None, 'unknown'))
    monkeypatch.setattr(runtime_capabilities, 'inspect_candidates', lambda names: [])
    monkeypatch.setattr(Planner, '_reference_library_ctx', lambda self: '')
    planner = Planner.__new__(Planner)
    planner._data_profile = {'stage': 'converted', 'kinds': ['converted_mzml']}
    text = planner._tool_catalog_ctx()
    assert '"nested_parameter_contract"' not in text
    capability_rows = [json.loads(line[line.index('{'):]) for line in text.splitlines()
                       if line.startswith('    完整注册参数/默认值')]
    compacted_rows = [row for row in capability_rows
                       if 'parameters 内层选项见下方完整生产者契约。' in row['description']]
    assert len(compacted_rows) == 2
    for name in ('statistics_supervised_pls_da', 'statistics_supervised_opls_da'):
        contract, = producer_parameter_contracts(_find_any_supported(name))
        assert text.count(json.dumps(contract, ensure_ascii=False)) == 1
        assert all(contract['producer'] not in row['description'] for row in compacted_rows)
