"""A receives actual conditional capabilities, defaults and current model facts."""
from copy import deepcopy
from pathlib import Path
import json

import pytest

from plan.planner import Planner
from plan.schema import PlanDocument
from src.tool_registry import get_tool_registry


def _planner(groups=("LN", "N")):
    planner = object.__new__(Planner)
    planner._data_profile = {"stage": "table", "kinds": ["table_quantitative_matrix"],
                             "biological_groups": list(groups), "control_groups": ["QC"]}
    planner._input_constraints = "Preserve author values and explicit model choice"
    return planner


def test_metnormalizer_contract_distinguishes_predictor_modes_without_a_recipe():
    from src.tool_capabilities import capability_contract
    contract = capability_contract('batch_effect_correction_metnormalizer')
    assert contract['predictor_modes']['multiple=1']['requires_injection_order'] is True
    assert contract['predictor_modes']['multiple>=2']['requires_injection_order'] is False
    assert contract['predictor_modes']['multiple>=2']['uses_software_row_index_as_predictor'] is False
    assert contract['minimum_qc_samples'] == 3
    text = Planner._preprocessing_operation_ctx()
    assert 'multiple>=2' in text and '不要求进样顺序' in text
    assert 'background_subtract=1000' not in text


def test_explicit_matrix_handoff_uses_current_table_resolver_names():
    from src.tools._artifact_resolve import FEATURE_TABLE_CANDIDATES
    facts = _planner()._tool_capability_facts('preprocess_feature_matrix', {})
    resolution = facts['input_resolution']
    assert resolution['accepted_table_filenames'] == list(FEATURE_TABLE_CANDIDATES)
    assert 'feature_table_lcms_preprocessed.csv' in resolution['accepted_table_filenames']
    assert resolution['explicit_table_file_allowed'] is True


def test_network_review_knows_host_resolves_producer_directories(tmp_path):
    from agent_b.artifact_bridge import prepare_tool_args

    source = tmp_path / 'producer'
    source.mkdir()
    (source / 'spectra.mgf').write_text('BEGIN IONS\nFEATURE_ID=F1\nPEPMASS=100\n50 1\nEND IONS\n')
    (source / 'feature_table.csv').write_text('feature_id,mz,rt_med,S1\nF1,100,20,1000\n')
    actual = prepare_tool_args('molecular_networking_fbmn',
                                   {'input_dir': str(source)},
                                   run_output_dir=str(tmp_path / 'run'))
    assert Path(actual['input_mgf']).is_file()
    assert Path(actual['input_feature_table']).is_file()
    facts = _planner()._tool_capability_facts('molecular_networking_fbmn', {})
    assert facts['input_resolution']['producer_directory_allowed'] is True
    assert facts['input_resolution']['runtime_resolves_mgf_and_matrix'] is True


def test_network_pair_scope_is_independent_of_precursor_fragment_removal():
    from src.tool_capabilities import capability_contract
    contract = capability_contract('molecular_networking_fbmn')
    semantics = contract['parameter_semantics']
    assert semantics['filter_precursor_window']['acts_on'] == 'fragment_peaks'
    assert semantics['max_precursor_shift']['acts_on'] == 'spectrum_pairs'
    assert semantics['precursor_tol_da']['affects_edges'] is False
    planner = _planner()
    parameters = {'max_precursor_shift': 123., 'filter_precursor_window': True, 'fragment_tol': .03}
    before = deepcopy(parameters)
    enabled = planner._tool_capability_facts('molecular_networking_fbmn', parameters)['effective_network_scope']
    disabled = planner._tool_capability_facts('molecular_networking_fbmn',
        {**parameters, 'filter_precursor_window': False})['effective_network_scope']
    assert enabled['precursor_pair_limit_da'] == disabled['precursor_pair_limit_da'] == 123.
    assert enabled['removed_precursor_fragment_half_window_da'] == 17.
    assert disabled['removed_precursor_fragment_half_window_da'] is None
    assert enabled['fragment_match_tolerance_da'] == .03
    assert parameters == before


def test_qc_detection_and_pls_response_rank_are_explicit_non_equivalences():
    planner = _planner(groups=('A', 'B', 'C', 'D', 'E'))
    qc = planner._tool_capability_facts('feature_filtering_and_missing_value_imputation_knn', {
        'preprocessing_mode': 'standard', 'qc_detection_min': .9, 'qc_measurement_basis': 'legacy_finite'})
    assert qc['effective_operations']['qc_detection_min'] == .9
    assert qc['effective_operations']['legacy_finite_zero_is_nonmissing'] is True
    assert qc['effective_operations']['qc_detection_is_zero_ratio_filter'] is False
    stats = planner._tool_capability_facts('statistical_analysis_simca', {'model_type': 'plsda'})
    assert stats['class_response_rank_is_predictive_capacity_limit'] is False


def test_presence_capability_exposes_real_finite_sample_boundary():
    planner = _planner(groups=('G',))
    planner._data_profile['replicates'] = {'status': 'observed', 'value': {'G': 3}}
    facts = planner._tool_capability_facts('preprocess_feature_matrix', {
        'intensity_scale': 'linear', 'min_presence': .67, 'presence_scope': 'any_group'})
    assert facts['presence_filter']['operator'] == '>='
    assert facts['presence_filter']['minimum_present']['G']['required'] == 3
    assert facts['presence_filter']['minimum_present']['G']['preceding_ratio'] == 2 / 3


def test_mzmine_handoff_exposes_same_inactive_values_without_rewriting():
    from src.tool_capabilities import inactive_legacy_parameters
    parameters = {"workflow": "official", "export_ms2": True, "min_height": 5000., "mz_tolerance": .02}
    before = deepcopy(parameters)
    facts = _planner()._tool_capability_facts("data_preprocessing_mzmine", parameters)
    assert facts["effective_workflow"] == "official"
    assert facts["explicit_parameters"] == parameters
    assert facts["inactive_parameters"] == inactive_legacy_parameters("official", parameters)
    assert facts["inactive_parameters"] == ["min_height", "mz_tolerance"]
    assert facts["issues"] and facts["mgf_export"]
    assert "official_parameters" in facts["conditional_capability"]
    assert parameters == before


def test_mzmine_scope_and_pairing_active_branch_are_exposed():
    full = _planner()._tool_capability_facts('data_preprocessing_mzmine', {
        'workflow': 'official', 'export_ms2': True, 'export_ms1_full': True,
        'ms2_pairing_rt_tol': .1})
    paired = _planner()._tool_capability_facts('data_preprocessing_mzmine', {
        'workflow': 'official', 'export_ms2': True, 'export_ms1_full': False,
        'ms2_pairing_rt_filter_mode': 'tolerance', 'ms2_pairing_rt_tol': .1})
    assert full['quantitative_output_scope'] == 'full_ms1_including_features_without_ms2'
    assert paired['quantitative_output_scope'] == 'paired_ms2_only'
    assert full['effective_ms2_pairing_rt']['tolerance_active'] is False
    assert paired['effective_ms2_pairing_rt']['tolerance_active'] is True


def test_catalog_exposes_full_registered_defaults_and_effective_auto_model():
    context = _planner()._tool_catalog_ctx()
    assert '"use_fc_threshold": null' in context
    assert '"effect_size_method": "legacy"' in context
    assert '"resolved_model": "oplsda"' in context
    assert '"analysis_group_count": 2' in context
    assert "internal_standard normalization" in context
    assert "PCA-only" in context
    assert "KNN" in context


@pytest.mark.parametrize("parameters,groups,resolved,count", [
    ({"model_type": "auto", "pred_components": 2}, ["LN", "N"], "oplsda", 2),
    ({"model_type": "auto", "ortho_components": 0}, ["LN", "N"], "plsda", 2),
    ({"model_type": "oplsda", "group_mapping": '{"C":"B"}'}, ["A", "B", "C"], "oplsda", 2),
])
def test_handoff_uses_shared_resolution_without_rewriting_parameters(parameters, groups, resolved, count):
    before = deepcopy(parameters)
    facts = _planner(groups)._tool_capability_facts("statistical_analysis_simca", parameters)
    assert facts["resolved_model"] == resolved
    assert facts["analysis_group_count"] == count
    assert facts["registered_parameters"] == get_tool_registry()["statistical_analysis_simca"]["params"]
    assert facts["registered_defaults"]["use_fc_threshold"] is None
    assert parameters == before
    if parameters.get("pred_components") == 2:
        assert any(issue["parameter"] == "pred_components" for issue in facts["issues"])


def test_narrow_repair_prompt_contains_current_shared_facts_and_keeps_decisions(monkeypatch):
    planner = _planner()
    parameters = {"input_type": "quantitative_matrix", "model_type": "oplsda",
                  "pred_components": 1, "validation_scope": "fold_preprocessing",
                  "use_fc_threshold": True, "effect_size_method": "legacy"}
    plan = PlanDocument(goal="Compare actual LN/N; do not relabel PLS or fabricate normalization",
                        steps=[{"step_number": 1, "phase": "statistics", "stage": "statistical_analysis",
                                "description": "Real OPLS", "tools": ["SIMCA"],
                                "input_filename": "matrix.csv", "output_filename": "stats",
                                "tool_parameters": {"SIMCA": parameters}}])
    before = plan.to_json()
    prompts = []
    class Captured(Exception):
        pass
    def capture(prompt, **kwargs):
        prompts.append(prompt)
        raise Captured
    monkeypatch.setattr(planner, "_chat_json", capture)
    with pytest.raises(Captured):
        planner.repair_compiled_contracts(plan, [{"step": 1, "type": "statistical_parameter_contract"}])
    prompt = prompts[0]
    assert '"registered_defaults"' in prompt
    assert '"use_fc_threshold": null' in prompt
    assert '"resolved_model": "oplsda"' in prompt
    assert '"parameter": "validation_scope"' in prompt
    assert '"parameter": "effect_size_method"' in prompt
    assert "internal_standard normalization" in prompt
    assert "PCA-only" in prompt
    assert "KNN" in prompt
    assert "不得为修复输入输出而将OPLS替换为PLS" in prompt
    assert plan.to_json() == before


def test_contract_errors_identify_effective_model_and_parameter():
    from plan.validate_tools import _statistical_parameter_errors
    errors = _statistical_parameter_errors(
        {"step_number": 1, "tools": ["SIMCA"],
         "tool_parameters": {"SIMCA": {"model_type": "auto", "pred_components": 2}}},
        {"biological_groups": ["LN", "N"]})
    issue = next(item for item in errors if item.get("parameter") == "pred_components")
    assert issue["resolved_model"] == "oplsda"
    assert issue["analysis_group_count"] == 2


@pytest.mark.parametrize("model,explicit_capacity,expected", [
    ("oplsda", None, None), ("oplsda", 1, 1), ("oplsda", 2, 2), ("plsda", None, "registered_default"),
])
def test_pls_contrast_text_cannot_change_explicit_opls_capacity(model, explicit_capacity, expected):
    from plan.validate_tools import compile_semantic_plan, _statistical_parameter_errors
    parameters = {"model_type": model}
    if explicit_capacity is not None:
        parameters["pred_components"] = explicit_capacity
    payload = {"goal": "Compare two groups", "steps": [{
        "step_number": 1, "phase": "statistics", "stage": "statistical_analysis",
        "description": "不能用PLS-DA代替OPLS-DA", "tools": ["SIMCA"],
        "input_filename": "features", "output_filename": "statistics",
        "tool_parameters": {"SIMCA": parameters}}]}
    compiled = compile_semantic_plan(payload)
    step = compiled["steps"][0]
    values = next(iter(step["tool_parameters"].values()))
    if expected == "registered_default":
        from src.tool_registry import get_tool_registry
        expected = get_tool_registry()["statistical_analysis_simca"]["defaults"]["pred_components"]
    if model == "plsda" and explicit_capacity is None:
        from src.tool_registry import get_tool_registry
        assert values.get("pred_components", get_tool_registry()["statistical_analysis_simca"]["defaults"]["pred_components"]) == expected
    else:
        assert values.get("pred_components") == expected
    assert values["model_type"] == model
    errors = _statistical_parameter_errors(step, {"biological_groups": ["LN", "N"]})
    assert bool(errors) == (model == "oplsda" and explicit_capacity == 2)


def test_scientific_review_receives_current_step_resolved_model(monkeypatch):
    planner = _planner()
    plan = PlanDocument(goal="Review the actual model", steps=[{
        "step_number": 1, "stage": "statistical_analysis", "tools": ["SIMCA"], "description": "Review actual PLS",
        "input_filename": "features", "output_filename": "statistics",
        "tool_parameters": {"SIMCA": {"model_type": "auto", "ortho_components": 0}}}])
    prompts = []
    class Captured(Exception):
        pass
    def capture(prompt, **kwargs):
        prompts.append(prompt)
        raise Captured
    monkeypatch.setattr(planner, "_chat_json", capture)
    with pytest.raises(Captured):
        planner.review_tool_decisions(plan)
    contract = json.loads(prompts[0].split("最终身份契约：", 1)[1].split("\n当前数据事实：", 1)[0])[0]
    assert contract["capability_facts"]["resolved_model"] == "plsda"
    assert contract["parameters"] == {"model_type": "auto", "ortho_components": 0}


@pytest.mark.parametrize("capacity", [1, 2])
def test_explicit_legacy_capacity_alias_remains_a_scientific_request(capacity):
    from plan.validate_tools import _stat_tools_and_parameters, _statistical_parameter_errors
    _, values = _stat_tools_and_parameters([{
        "stage": "statistical_analysis", "description": "OPLS, cannot replace with PLS-DA",
        "tools": ["SIMCA"], "tool_parameters": {"SIMCA": {"model_type": "oplsda", "ncomp_plsda": capacity}}}])
    assert values == {"model_type": "oplsda", "pred_components": capacity}
    errors = _statistical_parameter_errors({"tools": ["SIMCA"], "tool_parameters": {"SIMCA": values}},
                                          {"biological_groups": ["LN", "N"]})
    assert bool(errors) == (capacity == 2)


def test_plan_revision_context_carries_actual_current_model_not_catalog_default():
    planner = _planner()
    plan = PlanDocument(goal="Actual PLS fit", steps=[{
        "step_number": 1, "stage": "statistical_analysis", "description": "Keep actual PLS capacity",
        "tools": ["SIMCA"], "input_filename": "features", "output_filename": "statistics",
        "tool_parameters": {"SIMCA": {"model_type": "plsda", "ortho_components": 0, "pred_components": 2}}}])
    before = plan.to_json()
    rows = json.loads(planner._plan_capability_ctx(plan).split("：", 1)[1])
    assert rows[0]["capability_facts"]["resolved_model"] == "plsda"
    assert rows[0]["capability_facts"]["explicit_parameters"]["pred_components"] == 2
    assert plan.to_json() == before


@pytest.mark.parametrize("orthogonal,allowed", [(None, True), (0, True), (1, False)])
def test_published_pls_condition_and_checker_share_orthogonal_capacity(orthogonal, allowed):
    from src.tool_capabilities import capability_contract, statistical_capability_issues
    facts = _planner()._tool_capability_facts("statistical_analysis_simca", {
        "model_type": "plsda", "ortho_components": orthogonal})
    published = capability_contract("statistical_analysis_simca")["plsda"]["ortho_components"]
    assert published == [None, 0]
    assert facts["conditional_capability"]["plsda"]["ortho_components"] == published
    issues = statistical_capability_issues({"model_type": "plsda", "ortho_components": orthogonal}, group_count=2)
    assert not any(issue["parameter"] == "ortho_components" for issue in issues) if allowed else any(
        issue["parameter"] == "ortho_components" for issue in issues)


def test_pls_checker_consumes_published_owner_condition(monkeypatch):
    from src import tool_capabilities
    monkeypatch.setitem(tool_capabilities._SIMCA["plsda"], "ortho_components", [None])
    assert tool_capabilities.capability_contract("statistical_analysis_simca")["plsda"]["ortho_components"] == [None]
    issues = tool_capabilities.statistical_capability_issues({"model_type": "plsda", "ortho_components": 0}, group_count=2)
    assert any(issue["parameter"] == "ortho_components" for issue in issues)
