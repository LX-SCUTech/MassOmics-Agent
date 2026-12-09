"""A receives actual conditional capabilities, defaults and fixed PLS/OPLS facts.

Authority for the current statistical identity (supersedes this module's old
auto-model / SIMCA-only fixtures):

* ``src/tool_catalog.json`` — the public supervised entries are
  ``statistics_supervised_pls_da`` (all-group PLS-DA) and
  ``statistics_supervised_opls_da`` (one OPLS-DA per unordered pair; a two-group
  design runs OPLS-DA only).  The MCP name fixes the model; ``model_type`` is
  forbidden and all scientific fields live in the tool's ``parameters`` object
  (``src/tools/statistics/supervised/{pls_da,opls_da}.py``,
  ``plan/validate_tools.py::_statistical_parameter_errors``).
* ``plan/planner.py::Planner.SYSTEM_PROMPT`` — the same identity/route rule for
  initial planning, repair and review.
* ``src/tool_capabilities.py::_SIMCA`` / ``statistical_capability_issues`` —
  shared model semantics (OPLS: ``pred_components=1``, fixed capacity,
  ``validation_scope='fixed_matrix'``; PLS: ``ortho_components`` in (None, 0)).
  Those two names are the *forwarding targets* inside the supervised adapters,
  not Planner-facing tools, so no Planner handoff test uses them.
* ``src/tools/pre_statistics/qc_pipeline.py`` (``qc_rlsc_v1``) and
  ``batch_pipeline.py`` (``batch_ratio_v1``) — the only registered 02 recipes;
  the planner context must describe exactly these six steps.

Hard boundary: every Planner handoff test drives the real prompt builders
(``repair_compiled_contracts``, ``review_tool_decisions``,
``_tool_capability_facts``) with the current MCP names and asserts the caller's
nested parameters come back unchanged.  ``statistics_supervised_*`` currently
falls through ``_tool_capability_facts`` (``plan/planner.py``, the
``mcp_name != "statistical_analysis_simca"`` early return), so the
"effective_parameters" assertions fail until that A->B adapter gap is fixed.
"""
from copy import deepcopy
from pathlib import Path
import json

import pytest

from plan.planner import Planner
from plan.schema import PlanDocument
from plan.validate_tools import _find_any_supported
from src.tool_registry import get_tool_registry


def _planner(groups=("LN", "N")):
    planner = object.__new__(Planner)
    planner._data_profile = {"stage": "table", "kinds": ["table_quantitative_matrix"],
                             "biological_groups": list(groups), "control_groups": ["QC"]}
    planner._input_constraints = "Preserve author values and explicit model choice"
    return planner


def _supervised(mcp_name):
    """Registry record of a current supervised entry point (identity by tool name)."""
    return get_tool_registry()[mcp_name]


def test_planning_prompts_use_current_frontdoors_and_nested_export_conditions():
    planner = _planner()
    planner._data_profile = {"stage": "converted", "kinds": ["converted_mzml"]}
    context = planner._tool_catalog_ctx()
    for text in (Planner.SYSTEM_PROMPT, context):
        assert "ms_preprocessing_xcms" in text
        assert "parameters.extract_ms2=true" in text
        assert "parameters.workflow=official" in text
        assert "parameters.export_ms2=true" in text
        assert "必须选择 XCMS-Centwave" not in text
    assert "extract_differential_features 是差异谱图提取" not in context
    assert "必须使用 statistical_analysis_dl" not in context
    assert "可调用入口以当前目录为准" in context


def _tool_parameters(mcp_name, **parameters):
    """The current public call shape: identity is the MCP name, science is nested."""
    return {mcp_name: {"parameters": dict(parameters)}}


def test_metnormalizer_contract_distinguishes_predictor_modes_without_a_recipe():
    from src.tool_capabilities import capability_contract
    contract = capability_contract('batch_effect_correction_metnormalizer')
    assert contract['predictor_modes']['multiple=1']['requires_injection_order'] is True
    assert contract['predictor_modes']['multiple>=2']['requires_injection_order'] is False
    assert contract['predictor_modes']['multiple>=2']['uses_software_row_index_as_predictor'] is False
    assert contract['minimum_qc_samples'] == 3


def test_pre_statistics_context_publishes_only_the_two_fixed_recipes():
    """The old MetNormalizer/background recipe context is replaced by the real 02 scripts."""
    from src.tools.pre_statistics.batch_pipeline import RECIPE as BATCH_RECIPE
    from src.tools.pre_statistics.qc_pipeline import RECIPE as QC_RECIPE

    text = Planner._preprocessing_operation_ctx()
    assert QC_RECIPE == "qc_rlsc_v1" and BATCH_RECIPE == "batch_ratio_v1"
    for line in (f"pre_statistics_qc_pipeline(recipe={QC_RECIPE})",
                 f"pre_statistics_batch_pipeline(recipe={BATCH_RECIPE})",
                 "完整六步脚本",            # filter/KNN -> total_area -> correct -> log2 -> UV -> PCA
                 "至少3个QC",             # real QC-RLSC precondition
                 "真实唯一有限进样顺序",
                 "批内中位数比例校正",     # real batch_ratio_v1 step 3
                 "knn_neighbors是正整数",
                 "scaling为uv或auto",
                 "zero_policy仅error",
                 "禁止原表旁路或重复变换"):
        assert line in text, line
    # No 02 recipe performs constant background subtraction, QC zero-ratio filtering,
    # minimum-positive filling or batch-effect correction via MetNormalizer.
    assert "background_subtract=1000" not in text
    assert "MetNormalizer" not in text
    assert "multiple>=2" not in text
    assert "不要求进样顺序" not in text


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


def test_qc_detection_is_exposed_as_a_real_non_equivalence():
    planner = _planner(groups=('A', 'B', 'C', 'D', 'E'))
    qc = planner._tool_capability_facts('feature_filtering_and_missing_value_imputation_knn', {
        'preprocessing_mode': 'standard', 'qc_detection_min': .9, 'qc_measurement_basis': 'legacy_finite'})
    assert qc['effective_operations']['qc_detection_min'] == .9
    assert qc['effective_operations']['qc_detection_measurement_basis'] == 'legacy_finite'
    assert qc['effective_operations']['legacy_finite_zero_is_nonmissing'] is True
    assert qc['effective_operations']['qc_detection_is_zero_ratio_filter'] is False
    # A declared legacy_finite basis needs no measurement-state evidence.
    assert not any(issue.get('parameter') == 'qc_measurement_basis' for issue in qc['issues'])
    # fixed_background_qc is the only mode with a zero-ratio filter; it is not
    # what standard mode does, and the threshold is then not used as detection.
    fixed = planner._tool_capability_facts('feature_filtering_and_missing_value_imputation_knn', {
        'preprocessing_mode': 'fixed_background_qc', 'qc_detection_min': .9})
    assert fixed['effective_operations']['qc_zero_ratio_filter'] == .1
    assert fixed['effective_operations']['qc_detection_min'] is None
    assert fixed['effective_operations']['knn_imputation'] is False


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


def test_catalog_exposes_full_registered_defaults_and_fixed_supervised_identity(tmp_path):
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group,SampleType\nS1,A,sample\nS2,B,sample\n")
    planner = _planner()
    planner._data_profile.update(kinds=["feature_table"], sample_roles={
        "status": "observed", "value": {"S1": "sample", "S2": "sample"}, "source": str(metadata)})
    context = planner._tool_catalog_ctx()
    # Defaults are the real registry defaults, not a recipe. This nested field
    # is exposed by each producer contract and need not be repeated as null.
    assert '"pred_components"' in context
    facts = _planner()._tool_capability_facts("statistics_supervised_pls_da")
    assert "legacy" in facts["conditional_capability"]["effect_size_methods"]
    # The public tool fixes identity and the shared ropls contract supplies limits.
    assert '"resolved_model": "plsda"' in context
    assert '"resolved_model": "oplsda"' in context
    # Real nested producer fields of the two supervised entries.
    assert "statistics_supervised_pls_da" in context
    assert "statistics_supervised_opls_da" in context
    assert "parameters对象内部的实际生产者字段" in context
    assert '"pred_components"' in context
    # Conditional capability notes stay visible (unpromoted to unconditional facts).
    assert "internal_standard normalization" in context
    assert "PCA-only" in context
    assert "KNN" in context


def _assert_registry_handoff(mcp_name, parameters):
    """Boundary shared by every current-entry handoff test."""
    requested = {"parameters": deepcopy(parameters)}
    snapshot = deepcopy(requested)
    facts = _planner(["A", "B", "C"])._tool_capability_facts(mcp_name, requested)
    registered = _supervised(mcp_name)
    assert facts["registered_parameters"] == registered["params"]
    assert facts["registered_defaults"] == registered["defaults"]
    assert facts["required_parameters"] == registered["required"]
    assert facts["description"] == registered["description"]
    assert facts["conditional_capability"]["oplsda"]["pred_components"] == 1
    assert facts["resolved_model"] == ("plsda" if mcp_name == "statistics_supervised_pls_da" else "oplsda")
    assert "effective_parameters" in facts
    # The caller's request came back unchanged (no injection, no model_type).
    assert requested == snapshot
    return facts


@pytest.mark.parametrize("mcp_name,parameters,nested", [
    ("statistics_supervised_pls_da", {"pred_components": 2}, True),
    ("statistics_supervised_opls_da", {"pred_components": 1, "use_fc_threshold": False}, True),
    ("statistics_supervised_pls_da", {"pred_components": 2, "model_type": "plsda"}, False),
])
def test_handoff_passes_current_supervised_parameters_without_rewriting(mcp_name, parameters, nested):
    """A must receive the exact B request: identity from the name, science nested.

    ``nested=False`` is the old SIMCA-shaped flat request.  The handoff may
    forward it (a planner-shape problem is reported by the caller-side rules),
    but it must never be "repaired" into nested parameters or a silent model.
    """
    before = deepcopy(parameters)
    facts = _assert_registry_handoff(mcp_name, parameters)
    # Current entry points must actually explain the effective model + capacity,
    # like the legacy entry does for every other capability branch.
    assert "effective_parameters" in facts, (
        f"Planner._tool_capability_facts has no effective-parameter facts for {mcp_name}; "
        "the A->B handoff currently returns only registry data, so the Planner cannot "
        "verify the fixed PLS/OPLS identity or the nested numeric contract")
    # The nested producer fields are described by the registry (the science fields'
    # real defaults), not by a Planner-side recipe (exact equality in the helper).
    assert parameters == before
    assert _find_any_supported(mcp_name)["stage"] == "statistical_analysis"


def test_both_current_supervised_entries_are_reachable_and_fix_the_model():
    """Identity comes from the name; the shared rules still describe the model."""
    from src.tool_capabilities import statistical_capability_issues

    for mcp_name, model in (("statistics_supervised_pls_da", "plsda"),
                            ("statistics_supervised_opls_da", "oplsda")):
        assert _find_any_supported(mcp_name)["mcp_tools"] == [mcp_name]
        pred = [issue["parameter"] for issue in statistical_capability_issues(
            {"model_type": model, "pred_components": 2}, group_count=2)]
        assert ("pred_components" in pred) == (model == "oplsda")
        assert any(issue["parameter"] == "model_type" for issue in statistical_capability_issues(
            {"model_type": model, "pred_components": 2}, group_count=1))
    # The two current identities are distinct entries with their own MCP name.
    assert (_find_any_supported("statistics_supervised_pls_da")["keyword"]
            != _find_any_supported("statistics_supervised_opls_da")["keyword"])


def test_supervisor_contract_requires_nested_parameters_and_rejects_model_type():
    from plan.validate_tools import _statistical_parameter_errors
    profile = {"biological_groups": ["LN", "N"]}
    step = {"step_number": 1, "tools": ["statistics_supervised_pls_da"],
            "tool_parameters": _tool_parameters("statistics_supervised_pls_da", pred_components=2)}
    assert _statistical_parameter_errors(step, profile) == []
    # A non-nested (old SIMCA-shaped) request is rejected, not reinterpreted.
    flat = {"step_number": 1, "tools": ["statistics_supervised_pls_da"],
            "tool_parameters": {"statistics_supervised_pls_da": {"pred_components": 2,
                                                                 "model_type": "plsda"}}}
    errors = _statistical_parameter_errors(flat, profile)
    assert any(issue["type"] == "statistical_parameter_contract" for issue in errors)
    # OPLS-DA keeps fixed capacity 1 and an explicit FC decision.
    opls = {"step_number": 1, "tools": ["statistics_supervised_opls_da"],
            "tool_parameters": _tool_parameters("statistics_supervised_opls_da",
                                                pred_components=1, use_fc_threshold=False)}
    assert _statistical_parameter_errors(opls, profile) == []
    opls_missing_fc = {"step_number": 1, "tools": ["statistics_supervised_opls_da"],
                       "tool_parameters": _tool_parameters(
                           "statistics_supervised_opls_da", pred_components=1,
                           use_fc_threshold=None)}
    assert any(issue["parameter"] == "use_fc_threshold"
               for issue in _statistical_parameter_errors(opls_missing_fc, profile))


def test_narrow_repair_prompt_contains_current_shared_facts_and_keeps_decisions(monkeypatch):
    from plan.type_repair import find_entry, step_params

    planner = _planner()
    parameters = {"pred_components": 1, "validation_scope": "fixed_matrix",
                  "use_fc_threshold": False, "effect_size_method": "legacy",
                  "comparison_groups": ["LN", "N"]}
    step = {"step_number": 1, "phase": "phase_1", "stage": "statistical_analysis",
            "description": "Real OPLS pair",
            "tools": ["statistics_supervised_opls_da"],
            "input_filename": "matrix.csv", "output_filename": "stats",
            "tool_parameters": _tool_parameters("statistics_supervised_opls_da", **parameters)}
    entry = find_entry("statistical_analysis", "statistics_supervised_opls_da")
    # Whatever compilation/repair does, the scientific values stay the caller's.
    assert step_params(step, entry)["parameters"] == parameters
    plan = PlanDocument(goal="Compare actual LN/N; do not relabel PLS or fabricate normalization",
                        steps=[step])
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
    assert '"resolved_model": "oplsda"' in prompt
    assert '"pred_components"' in prompt
    # The selected (current) tool's real nested parameters appear unchanged.
    assert '"parameters": {"pred_components": 1' in prompt
    assert '"validation_scope": "fixed_matrix"' in prompt
    assert '"effect_size_method": "legacy"' in prompt
    assert "statistics_supervised_opls_da" in prompt
    assert "internal_standard normalization" in prompt
    assert "PCA-only" in prompt
    assert "KNN" in prompt
    assert "不得为修复输入输出而将OPLS替换为PLS" in prompt
    assert plan.to_json() == before
    # The repair view must expose the effective model of the *current* entry, not
    # only its raw registry schema (same A->B gap as the capability facts).
    candidates = json.loads(prompt.split("硬约束候选：", 1)[1].split("\n当前步骤：", 1)[0])
    step_view = candidates["1"]
    assert step_view["selected"], "repair prompt lost the selected current tool"
    selected = step_view["selected"][0]
    assert selected["mcp_tools"] == ["statistics_supervised_opls_da"]
    assert selected["parameters"]["parameters"] == parameters
    assert "effective_parameters" in selected["capability_facts"], (
        "repair prompt carries no effective PLS/OPLS parameters for "
        "statistics_supervised_opls_da; A cannot verify the fixed OPLS identity")


@pytest.mark.parametrize("mcp_name,parameters,should_fail", [
    ("statistics_supervised_opls_da",
     {"pred_components": 1, "use_fc_threshold": False, "validation_scope": "fixed_matrix"}, False),
    # OPLS keeps exactly one predictive component; PLS capacity is not OPLS capability.
    ("statistics_supervised_opls_da",
     {"pred_components": 2, "use_fc_threshold": False}, True),
    ("statistics_supervised_pls_da",
     {"pred_components": 2, "effect_size_method": "legacy"}, False),
])
def test_contract_errors_identify_current_tool_model_and_parameter(mcp_name, parameters, should_fail):
    from plan.validate_tools import _statistical_parameter_errors
    before = deepcopy(parameters)
    errors = _statistical_parameter_errors(
        {"step_number": 1, "tools": [mcp_name],
         "tool_parameters": _tool_parameters(mcp_name, **parameters)},
        {"biological_groups": ["LN", "N"]})
    assert bool(errors) == should_fail
    pred = [item for item in errors if item.get("parameter") == "pred_components"]
    if pred:
        assert pred[0]["resolved_model"] == "oplsda"
        assert pred[0]["analysis_group_count"] == 2
        assert "OPLS-DA requires pred_components=1" in pred[0]["note"]
    assert parameters == before


@pytest.mark.parametrize("mcp_name,explicit_capacity,expected", [
    ("statistics_supervised_opls_da", None, "registered_default"),  # fixed capacity: A must state 1
    ("statistics_supervised_opls_da", 1, 1),
    ("statistics_supervised_opls_da", 2, 2),
    ("statistics_supervised_pls_da", None, "registered_default"),
    ("statistics_supervised_pls_da", 2, 2),
])
def test_contrast_text_cannot_change_explicit_capacity(mcp_name, explicit_capacity, expected):
    from plan.validate_tools import compile_semantic_plan, _statistical_parameter_errors
    parameters = {"use_fc_threshold": False}
    if explicit_capacity is not None:
        parameters["pred_components"] = explicit_capacity
    payload = {"goal": "Compare two groups", "steps": [{
        "step_number": 1, "phase": "phase_1", "stage": "statistical_analysis",
        "description": "不能用PLS-DA代替OPLS-DA", "tools": [mcp_name],
        "input_filename": "features", "output_filename": "statistics",
        "tool_parameters": _tool_parameters(mcp_name, **parameters)}]}
    compiled = compile_semantic_plan(payload)
    step = compiled["steps"][0]
    assert step["tools"] == [mcp_name]
    values = next(iter(step["tool_parameters"].values()))
    # The nested science is copied verbatim; the name alone fixes the model.
    assert values["parameters"] == parameters
    assert "model_type" not in values and "model_type" not in values["parameters"]
    if expected == "registered_default":
        assert "pred_components" not in values["parameters"]
    else:
        assert values["parameters"]["pred_components"] == expected
    errors = _statistical_parameter_errors(step, {"biological_groups": ["LN", "N"]})
    # OPLS keeps pred_components=1; a PLS-style capacity of 2 is not substituted.
    assert bool(errors) == (mcp_name == "statistics_supervised_opls_da" and explicit_capacity == 2)


def test_scientific_review_receives_current_step_fixed_identity_and_nested_parameters(monkeypatch):
    planner = _planner()
    parameters = {"pred_components": 2, "ortho_components": 0}
    plan = PlanDocument(goal="Review the actual model", steps=[{
        "step_number": 1, "stage": "statistical_analysis", "tools": ["statistics_supervised_pls_da"],
        "description": "Review actual all-group PLS",
        "input_filename": "features", "output_filename": "statistics",
        "tool_parameters": _tool_parameters("statistics_supervised_pls_da", **parameters)}])
    before = plan.to_json()
    prompts = []
    class Captured(Exception):
        pass
    def capture(prompt, **kwargs):
        prompts.append(prompt + "\n" + str(kwargs.get("system_prompt", "")))
        raise Captured
    monkeypatch.setattr(planner, "_chat_json", capture)
    with pytest.raises(Captured):
        planner.review_tool_decisions(plan)
    contract = json.loads(prompts[0].split("最终身份契约：", 1)[1].split("\n当前数据事实：", 1)[0])[0]
    assert contract["mcp_tool"] == "statistics_supervised_pls_da"
    assert contract["selected_tool"] == "statistics_supervised_pls_da"
    assert contract["parameters"] == {"parameters": parameters}
    assert '"mcp_tool": "statistical_analysis_simca"' not in prompts[0]
    assert "例如SIMCA" not in prompts[0]
    # Router-supplied fields are not sent back as a second source of truth.
    assert contract["capability_facts"]["resolved_model"] == "plsda"
    assert contract["capability_facts"]["explicit_parameters"] == parameters
    assert "registered_parameters" not in contract["capability_facts"]
    assert plan.to_json() == before


@pytest.mark.parametrize("capacity", [1, 2])
def test_explicit_legacy_capacity_alias_remains_a_scientific_request(capacity):
    from plan.validate_tools import _stat_tools_and_parameters, _statistical_parameter_errors
    _, values = _stat_tools_and_parameters([{
        "stage": "statistical_analysis", "description": "OPLS, cannot replace with PLS-DA",
        "tools": ["statistics_supervised_opls_da"],
        "tool_parameters": _tool_parameters("statistics_supervised_opls_da",
                                            pred_components=capacity, use_fc_threshold=False)}])
    # Capacity is a scientific request: reported before and after compilation.
    opls_contract = _planner()._tool_capability_facts("statistics_supervised_opls_da", {
        "parameters": {"use_fc_threshold": False}})["conditional_capability"]
    assert opls_contract["oplsda"]["pred_components"] == 1
    errors = _statistical_parameter_errors({"tools": ["statistics_supervised_opls_da"],
        "tool_parameters": _tool_parameters("statistics_supervised_opls_da",
                                            pred_components=capacity, use_fc_threshold=False)},
        {"biological_groups": ["LN", "N"]})
    assert any(issue.get("parameter") == "pred_components" for issue in errors) == (capacity == 2)
    assert bool(errors) == (capacity == 2)
    if errors:
        assert all(issue["type"] == "statistical_parameter_contract" for issue in errors)
    assert values["parameters"]["pred_components"] == capacity


def test_plan_revision_context_carries_actual_current_model_not_catalog_default():
    planner = _planner()
    plan = PlanDocument(goal="Actual PLS fit", steps=[{
        "step_number": 1, "stage": "statistical_analysis", "description": "Keep actual PLS capacity",
        "tools": ["statistics_supervised_pls_da"], "input_filename": "features",
        "output_filename": "statistics",
        "tool_parameters": _tool_parameters("statistics_supervised_pls_da",
                                            pred_components=2, ortho_components=0)}])
    before = plan.to_json()
    rows = json.loads(planner._plan_capability_ctx(plan).split("：", 1)[1])
    assert len(rows) == 1
    assert rows[0]["mcp_tool"] == "statistics_supervised_pls_da"
    assert rows[0]["capability_facts"]["resolved_model"] == "plsda"
    assert plan.to_json() == before


@pytest.mark.parametrize("orthogonal,allowed", [(None, True), (0, True), (1, False)])
def test_published_pls_condition_and_checker_share_orthogonal_capacity(orthogonal, allowed):
    """Shared PLS model semantics (contract source, not a Planner-facing identity).

    The PLS-DA adapter ``src/tools/statistics/supervised/pls_da.py`` forwards to
    ``ropls::opls(orthoI = 0)``; ``_SIMCA['plsda']`` is the published condition
    for that semantic.  The Planner never routes to this name any more, so this
    test only asserts the shared contract and its checker agree.
    """
    from src.tool_capabilities import capability_contract, statistical_capability_issues
    published = capability_contract("statistical_analysis_simca")["plsda"]["ortho_components"]
    assert published == [None, 0]
    issues = statistical_capability_issues({"model_type": "plsda", "ortho_components": orthogonal}, group_count=2)
    assert not any(issue["parameter"] == "ortho_components" for issue in issues) if allowed else any(
        issue["parameter"] == "ortho_components" for issue in issues)
    # The current public PLS-DA entry has no such selector: orthoI=0 is its method.
    from src.tools.statistics.supervised import pls_da
    assert pls_da.METHOD == "plsda" and "ortho_components" not in pls_da.FORWARDED_PARAMETERS
    # ...so the Planner-facing PLS entry must not expose that selector either.
    facts = _planner()._tool_capability_facts(
        "statistics_supervised_pls_da", _tool_parameters("statistics_supervised_pls_da",
                                                          pred_components=2))
    assert "ortho_components" not in facts["registered_parameters"]
    assert "ortho_components" not in facts["conditional_capability"]


@pytest.mark.parametrize("model,scope", [
    ("plsda", None), ("plsda", "fixed_matrix"), ("plsda", "fold_preprocessing"),
    ("oplsda", "fixed_matrix"),
])
def test_omitted_or_legal_validation_scope_keeps_supported_behavior(model, scope):
    from src.tool_capabilities import statistical_capability_issues
    parameters = {"model_type": model, "transform_method": "none"}
    if scope is not None:
        parameters["validation_scope"] = scope
    issues = statistical_capability_issues(parameters, group_count=3)
    assert not any(issue["parameter"] == "validation_scope" for issue in issues)


@pytest.mark.parametrize("scope", ["none", "", "Fixed_Matrix", "independent_test", None, False, 0])
def test_unknown_validation_scope_is_rejected_with_real_allowed_values(scope):
    from src.tool_capabilities import statistical_capability_issues
    from src.tools.statistics.supervised.opls_da import SUPPORTED_VALIDATION_SCOPES
    from src.tools.statistics.supervised._ropls import _VALIDATION_SCOPES
    allowed = sorted(_VALIDATION_SCOPES)
    assert allowed == ["fixed_matrix", "fold_preprocessing"]
    # PLS-DA (run_pls_da) keeps both scopes; OPLS-DA only the fixed matrix.
    assert SUPPORTED_VALIDATION_SCOPES == ("fixed_matrix",)
    parameters = {"model_type": "plsda", "validation_scope": scope}
    before = deepcopy(parameters)
    issues = statistical_capability_issues(parameters, group_count=3)
    matched = [issue for issue in issues if issue["parameter"] == "validation_scope"]
    assert len(matched) == 1
    assert matched[0]["status"] == "unsupported_capability"
    assert repr(allowed) in matched[0]["note"]
    assert parameters == before


def test_validation_scope_rejection_leaves_real_opls_fixed_matrix_only_restriction():
    from src.tool_capabilities import statistical_capability_issues
    issues = statistical_capability_issues({
        "model_type": "oplsda", "pred_components": 1, "validation_scope": "fold_preprocessing"},
        group_count=2)
    opls = [issue for issue in issues if issue["parameter"] == "validation_scope"]
    assert len(opls) == 1
    assert "OPLS-DA requires validation_scope='fixed_matrix'" in opls[0]["note"]


@pytest.mark.parametrize("scope", ["none", "fold_preprocessing"])
def test_quantitative_matrix_validation_scope_rejection_is_not_rewritten(scope):
    from src.tool_capabilities import statistical_capability_issues
    parameters = {"model_type": "plsda", "input_type": "quantitative_matrix",
                  "validation_scope": scope, "effect_size_method": "log2_mean_ratio"}
    before = deepcopy(parameters)
    issues = statistical_capability_issues(parameters, group_count=2)
    matched = [issue for issue in issues if issue["parameter"] == "validation_scope"]
    assert matched
    assert all("fixed_matrix" in issue["note"] for issue in matched)
    assert parameters == before


def test_planner_handoff_reports_unknown_validation_scope_without_rewriting():
    """The current OPLS-DA handoff must expose the real scope rejection, not drop it.

    Replaces the old ``statistical_analysis_simca`` call of this test: the
    Planner now talks to ``statistics_supervised_*`` only, so the shared
    validation-scope guard (``statistical_capability_issues``) has to reach A
    through the current entry as well.
    """
    from src.tool_capabilities import statistical_capability_issues
    from src.tools.statistics.supervised._ropls import _VALIDATION_SCOPES

    parameters = {"pred_components": 1, "use_fc_threshold": False, "validation_scope": "none"}
    before = deepcopy(parameters)
    # Ground truth from the shared guard the supervised adapters forward to.
    expected = [issue for issue in statistical_capability_issues(
        {"model_type": "oplsda", **parameters}, group_count=2)
        if issue["parameter"] == "validation_scope"]
    assert expected and repr(sorted(_VALIDATION_SCOPES)) in expected[0]["note"]

    facts = _planner()._tool_capability_facts(
        "statistics_supervised_opls_da",
        {"parameters": deepcopy(parameters)})
    matched = [issue for issue in facts.get("issues", [])
               if issue["parameter"] == "validation_scope"]
    assert matched, (
        "Planner._tool_capability_facts drops the real validation_scope rejection for "
        "statistics_supervised_opls_da; the current entry never reaches the shared "
        "statistical capability branch")
    assert repr(sorted(_VALIDATION_SCOPES)) in matched[0]["note"]
    assert matched[0]["note"] == expected[0]["note"]
    # Rejecting the request never rewrites it.
    assert parameters == before


@pytest.mark.parametrize("mcp_name,parameters,rejected_parameter", [
    ("statistics_supervised_opls_da",
     {"pred_components": 2, "use_fc_threshold": False}, "pred_components"),
    ("statistics_supervised_pls_da",
     {"pred_components": 2, "use_fc_threshold": True, "effect_size_method": "log2_mean_ratio",
      "input_type": "quantitative_matrix", "validation_scope": "fold_preprocessing"},
     "validation_scope"),
])
def test_current_handoff_surfaces_shared_rule_rejections(mcp_name, parameters, rejected_parameter):
    """Forbidden combinations must be visible to A, never silently accepted."""
    from src.tool_capabilities import statistical_capability_issues

    before = deepcopy(parameters)
    facts = _planner()._tool_capability_facts(
        mcp_name, {"parameters": deepcopy(parameters)})
    issues = facts.get("issues") or []
    assert any(issue["parameter"] == rejected_parameter for issue in issues), (
        f"{mcp_name}: capability facts do not report the rejected {rejected_parameter!r}; "
        "A would receive an apparently valid request")
    # Cross-check against the shared contract, not a test-local rule copy.
    model = "oplsda" if mcp_name == "statistics_supervised_opls_da" else "plsda"
    assert any(issue["parameter"] == rejected_parameter for issue in
               statistical_capability_issues({"model_type": model, **parameters}, group_count=2))
    assert parameters == before


def test_pls_checker_consumes_published_owner_condition(monkeypatch):
    from copy import deepcopy as _copy

    from src import tool_capabilities
    # The contract is a process-global source of truth: restore it afterwards so
    # later tests in this session still see the published [None, 0].
    monkeypatch.setattr(tool_capabilities, "_SIMCA", _copy(tool_capabilities._SIMCA))
    tool_capabilities._SIMCA["plsda"]["ortho_components"] = [None]
    assert tool_capabilities.capability_contract("statistical_analysis_simca")["plsda"]["ortho_components"] == [None]
    issues = tool_capabilities.statistical_capability_issues({"model_type": "plsda", "ortho_components": 0}, group_count=2)
    assert any(issue["parameter"] == "ortho_components" for issue in issues)
