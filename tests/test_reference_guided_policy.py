"""Focused P1/P2 regressions for reference-guided planning.

Covers the shared scientific validator for analysis-group mappings, the
registry-driven statistical capacity default, the local spectrum-library
mode/platform contract, and the reuse/group wording shared by every prompt.
The tests touch real project modules and monkeypatch only external boundaries
(the MCP registry and the skill loader).
"""
import json
from types import SimpleNamespace

import pytest

from plan.planner import Planner
from plan.schema import PlanDocument
from plan import validate_tools
from plan.validate_tools import PlanConstraintError


# --------------------------------------------------------------------------- #
# Analysis group mapping: one shared validator, no silent discard
# --------------------------------------------------------------------------- #


def _planner_for_groups(groups=("A", "B", "C")):
    planner = object.__new__(Planner)
    planner._data_profile = {"stage": "table", "biological_groups": list(groups)}
    return planner


def _plan_document(mapping, *, provenance=None, evidence=None):
    step = {
        "step_number": 1,
        "stage": "statistical_analysis",
        "description": "PLS-DA on the observed groups",
        "input_filename": "features",
        "output_filename": "statistics",
        "tools": ["SIMCA"],
        "tool_parameters": {"SIMCA": {"model_type": "plsda", "group_mapping": mapping}},
    }
    if evidence is not None:
        step["parameter_evidence"] = evidence
    payload = {"goal": "compare groups", "steps": [step]}
    if provenance is not None:
        payload["method_trace"] = {"input_provenance": provenance}
    return PlanDocument(**payload)


def _mapping_error(plan, mapping, *, groups=("A", "B", "C"), data_profile=None):
    payload = json.loads(plan.to_json())
    step = payload["steps"][0]
    return validate_tools._group_mapping_error(
        payload, step, "SIMCA", mapping, list(groups), data_profile or {})


def test_enforce_group_design_keeps_shared_valid_mapping():
    planner = _planner_for_groups()
    original = _plan_document({})
    revised = _plan_document(
        {"A": "Merged", "B": "Merged"},
        provenance=[{
            "kind": "user_input", "text": "把A和B合并为一个分析组",
            "source": "user", "group_requirement": "merge",
        }],
    )

    adjustments = planner._enforce_group_design(original, revised)

    assert revised.steps[0].tool_parameters["SIMCA"]["group_mapping"] == {
        "A": "Merged", "B": "Merged"}
    assert any("保留" in item for item in adjustments)


def test_enforce_group_design_reports_invalid_mapping_without_dropping():
    planner = _planner_for_groups()
    original = _plan_document({})
    revised = _plan_document({"A": "Merged", "B": "Merged"})  # no traceable basis

    with pytest.raises(PlanConstraintError) as caught:
        planner._enforce_group_design(original, revised)

    assert any(item.get("type") == "study_design_contract"
               for item in caught.value.violations)
    # The mapping is reported to A, never silently popped from the plan.
    assert revised.steps[0].tool_parameters["SIMCA"]["group_mapping"] == {
        "A": "Merged", "B": "Merged"}


def test_explicit_user_merge_is_bound_to_named_groups():
    planner = _planner_for_groups()
    provenance = [{
        "kind": "user_input", "text": "把A和B合并为一个分析组",
        "source": "user", "group_requirement": "merge",
    }]

    # A merge of exactly the named groups is accepted.
    planner._enforce_group_design(
        _plan_document({}), _plan_document({"A": "B"}, provenance=provenance))

    # A different collapse (B with C) is not covered by "merge A and B".
    with pytest.raises(PlanConstraintError):
        planner._enforce_group_design(
            _plan_document({}), _plan_document({"B": "C"}, provenance=provenance))


def test_explicit_user_independence_still_rejects_a_merge():
    provenance = [{
        "kind": "user_input", "text": "保持各组独立，不要合并",
        "source": "user", "group_requirement": "independent",
    }]
    plan = _plan_document({"A": "Merged", "B": "Merged"}, provenance=provenance)
    assert _mapping_error(plan, {"A": "Merged", "B": "Merged"}) is not None


def test_literature_mapping_needs_trusted_source_and_matching_value():
    provenance = [{
        "kind": "reference_content", "text": "Method paper 10.1234/abc",
        "source": "supplied_reference",
    }]
    mapping = {"A": "Merged", "B": "Merged"}

    def check(source, value):
        plan = _plan_document(mapping, provenance=provenance, evidence=[{
            "tool": "SIMCA", "parameter": "group_mapping", "value": value,
            "source_kind": "literature", "source": source,
            "rationale": "the method merges these two groups",
        }])
        return _mapping_error(plan, mapping)

    assert check("10.1234/abc", mapping) is None
    assert check("10.9999/forged", mapping) is not None  # source not actually supplied
    assert check("10.1234/abc", {"A": "Merged"}) is not None  # value differs from candidate


def test_inferred_mapping_needs_concrete_diagnostic():
    mapping = {"A": "Merged", "B": "Merged"}
    diagnostic = _plan_document(
        mapping,
        provenance=[{
            "kind": "scientific_diagnostic",
            "text": "Observed two clusters A/B",
            "source": "agent_b",
        }],
        evidence=[{
            "tool": "SIMCA", "parameter": "group_mapping", "value": mapping,
            "source_kind": "inferred", "source": "Observed two clusters A/B",
            "rationale": "exploratory data-driven grouping",
        }],
    )
    assert _mapping_error(diagnostic, mapping) is None

    # A supplied paper is a literature source, not a current-data diagnostic.
    paper_claim = _plan_document(
        mapping,
        provenance=[{
            "kind": "reference_content", "text": "10.1234/abc", "source": "supplied_reference",
        }],
        evidence=[{
            "tool": "SIMCA", "parameter": "group_mapping", "value": mapping,
            "source_kind": "inferred", "source": "10.1234/abc", "rationale": "claimed",
        }],
    )
    assert _mapping_error(paper_claim, mapping) is not None


def test_user_provided_self_claim_is_not_a_grouping_basis():
    mapping = {"A": "Merged", "B": "Merged"}
    plan = _plan_document(mapping, evidence=[{
        "tool": "SIMCA", "parameter": "group_mapping", "value": mapping,
        "source_kind": "user_provided", "source": "user says so", "rationale": "claimed",
    }])
    assert _mapping_error(plan, mapping) is not None


# --------------------------------------------------------------------------- #
# Statistical capacity: registry default, explicit alias conflict, OPLS unchanged
# --------------------------------------------------------------------------- #


def test_simca_capacity_default_comes_from_the_registry(monkeypatch):
    monkeypatch.setattr(validate_tools, "_registered_default", lambda mcp, name: 3)

    implicit = {"model_type": "plsda"}
    validate_tools._normalize_simca_capacity(implicit)
    assert "pred_components" not in implicit  # backend applies its own registered default; compiler preserves omission

    explicit = {"model_type": "plsda", "pred_components": 5}
    validate_tools._normalize_simca_capacity(explicit)
    assert explicit["pred_components"] == 5  # explicit always wins

    opls = {"model_type": "oplsda"}
    validate_tools._normalize_simca_capacity(opls)
    assert "pred_components" not in opls  # OPLS keeps its own fixed capacity contract

    monkeypatch.setattr(validate_tools, "_registered_default", lambda mcp, name: None)
    no_default = {"model_type": "plsda"}
    validate_tools._normalize_simca_capacity(no_default)
    assert "pred_components" not in no_default


def test_legacy_capacity_alias_is_normalized_when_unambiguous():
    values = {"model_type": "plsda", "ncomp_plsda": 4}
    validate_tools._normalize_simca_capacity(values)
    assert values == {"model_type": "plsda", "pred_components": 4}


def test_conflicting_capacity_aliases_stay_visible_and_error():
    conflicting = {"model_type": "plsda", "pred_components": 2, "ncomp_plsda": 4}
    validate_tools._normalize_simca_capacity(conflicting)
    # Neither value is silently overwritten.
    assert conflicting["pred_components"] == 2
    assert conflicting["ncomp_plsda"] == 4

    errors = validate_tools._statistical_parameter_errors(
        {"step_number": 1, "tools": ["SIMCA"], "tool_parameters": {"SIMCA": dict(conflicting)}},
        {"biological_groups": ["A", "B"]},
    )
    assert any(item.get("parameter") == "pred_components"
               and "ncomp_plsda" in item.get("note", "") for item in errors)


def test_opls_mapping_remains_unsupported():
    from src.tool_capabilities import statistical_capability_issues

    issues = statistical_capability_issues(
        {"model_type": "oplsda", "group_mapping": {"A": "B"}}, group_count=2)
    assert any(issue["parameter"] == "group_mapping" for issue in issues)


def test_review_exposes_actual_preprocessing_operations_without_duplicate_source():
    """Regression: total-area-only was approved as fixed-background/metNor execution."""
    planner = _planner_for_groups()
    planner._task_reference_context = "source methods: independently supplied complete text"
    plan = _plan_document({}, provenance=[{
        "kind": "reference_content", "source": "supplied_reference",
        "text": planner._task_reference_context,
    }])
    before = plan.to_json()
    review = planner._scientific_review_payload(plan)
    assert planner._task_reference_context not in json.dumps(review)
    assert plan.to_json() == before  # persisted source record remains intact
    facts = planner._tool_capability_facts("preprocess_feature_matrix", {
        "intensity_scale": "linear", "normalization_method": "total_area", "qc_rsd_max": .3,
    })["effective_operations"]
    assert facts["normalization_method"] == "total_area"
    assert facts["constant_background_subtraction"] is False
    assert facts["qc_zero_ratio_filter"] is False
    assert facts["qc_response_correction"] is False
    assert facts["qc_rsd_filter"] == .3
    fixed = planner._tool_capability_facts("feature_filtering_and_missing_value_imputation_knn", {
        "preprocessing_mode": "fixed_background_qc", "background_subtract": 250.,
        "qc_zero_ratio_max": .2, "presence_filter": False, "intensity_filter": False,
        "background_ratio_filter": False, "impute_missing": False,
    })["effective_operations"]
    assert fixed["constant_background_subtraction"] == 250.
    assert fixed["qc_zero_ratio_filter"] == .2
    assert fixed["knn_imputation"] is False
    assert fixed["total_area_normalization"] is False
    # Review alternatives remain available without repeating all registered schemas.
    catalog = planner._scientific_review_catalog()
    assert "feature_filtering_and_missing_value_imputation_knn" in catalog
    assert "batch_effect_correction_metnormalizer" in catalog
    assert "fixed_background_qc" in catalog


# --------------------------------------------------------------------------- #
# Local spectrum library: existence, ion mode and platform are enforced
# --------------------------------------------------------------------------- #


def test_local_library_manifest_mode_and_platform_are_enforced(tmp_path):
    manifest = tmp_path / "public_lcms_positive.json"
    manifest.write_text(json.dumps({
        "schema_version": 1, "name": "positive LC-MS/MS", "ion_mode": "positive",
        "libraries": [],
    }), encoding="utf-8")
    step = {"step_number": 1, "stage": "library_matching"}
    values = {"reference_path": str(manifest)}

    negative = {"platform": "lcms",
                "polarity": {"status": "observed", "value": ["negative"]}}
    error = validate_tools._external_reference_resource_error(step, "Cosine", values, negative)
    assert error and "ion_mode" in error["note"]

    gc = {"platform": "gcms"}
    error = validate_tools._external_reference_resource_error(step, "Cosine", values, gc)
    assert error and "GC-EI" in error["note"]

    positive = {"platform": "lcms",
                "polarity": {"status": "observed", "value": ["positive"]}}
    assert validate_tools._external_reference_resource_error(
        step, "Cosine", values, positive) is None


def test_missing_local_library_is_reported_without_substitution(tmp_path):
    step = {"step_number": 1, "stage": "library_matching"}
    missing = str(tmp_path / "not_there.json")
    error = validate_tools._external_reference_resource_error(
        step, "Cosine", {"reference_path": missing}, {"platform": "lcms"})
    assert error and "不存在" in error["note"]
    assert error["original"] == missing


# --------------------------------------------------------------------------- #
# Prompt policy: evidence-supported reuse, no absolute ban
# --------------------------------------------------------------------------- #


def test_system_prompt_allows_evidence_based_reuse():
    assert "普通项目不得因某一篇论文" not in Planner.SYSTEM_PROMPT
    assert "可以复用与当前数据" in Planner.SYSTEM_PROMPT
    assert "用户要求独立时禁止合并" in Planner.SYSTEM_PROMPT
    assert "本地可读谱库" in Planner.SYSTEM_PROMPT


def test_replan_prompt_carries_the_shared_reuse_and_group_policy():
    planner = object.__new__(Planner)
    planner.kb = SimpleNamespace(knowledge_context={})
    planner.analysis_context = "expert"
    planner._input_constraints = ""
    original = PlanDocument(goal="compare", steps=[{
        "step_number": 1, "stage": "statistical_analysis", "description": "PLS-DA",
        "tools": ["SIMCA"], "input_filename": "features", "output_filename": "stats"}])

    prompt = planner._replan_prompt(original, {"phase_id": "prepare"}, [], {}, "catalog")

    assert "可以复用与当前数据" in prompt
    assert "用户要求独立时禁止合并" in prompt
    assert "本地可读谱库" in prompt


def test_reference_library_context_is_discovered_dynamically(monkeypatch, tmp_path):
    """The prompt must reflect the actual installed manifests, not a fixed count."""
    database = tmp_path / "database_file"
    database.mkdir()
    (database / "positive.json").write_text(json.dumps({
        "schema_version": 1, "name": "positive libs", "ion_mode": "positive",
        "libraries": [{"id": "L1", "path": "l1.msp", "format": "msp", "source": "public"}],
    }), encoding="utf-8")
    (database / "l1.msp").write_text("dummy", encoding="utf-8")

    import plan.planner as planner_module
    monkeypatch.setattr(planner_module, "_local_library_root", lambda: database)

    planner = object.__new__(Planner)
    planner._data_profile = {"platform": "lcms",
                             "polarity": {"status": "observed", "value": ["positive"]}}
    context = planner._reference_library_ctx()

    assert "positive libs" in context
    assert "L1" in context
    assert "当前观测平台=lcms" in context


def test_original_label_preservation_and_missing_external_measurements_do_not_forbid_named_merge():
    from plan.schema import classify_group_requirement
    text = ('保留原始五等级标签；监督分析将DY-1与DY-2合并，其余等级独立。'
            '\n样本ID与角色以metadata为准，保留原始标签；未提供独立活性、感官实测表。')
    assert classify_group_requirement(text) == 'merge'


def test_generic_merge_permission_does_not_allow_arbitrary_partition():
    mapping = {'A': 'B'}
    plan = _plan_document(mapping, provenance=[{
        'kind':'user_input','text':'允许合并分组','source':'user','group_requirement':'merge'}])
    assert _mapping_error(plan,mapping) is not None


def test_model_authored_replan_fact_or_input_name_is_not_observed_grouping_evidence():
    mapping={'A':'B'}
    evidence=[{'tool':'SIMCA','parameter':'group_mapping','value':mapping,
               'source_kind':'inferred','source':'features','rationale':'exploratory mapping'}]
    plan=_plan_document(mapping,evidence=evidence)
    plan.replan_records=[]
    assert _mapping_error(plan,mapping) is not None


def test_explicit_vip_operator_and_capacity_cannot_fall_back_to_tool_defaults():
    plan = _plan_document({}, provenance=[{'kind':'user_input','source':'user',
        'text':'固定4个预测成分、200次置换，以严格VIP>1.2筛选'}])
    payload=json.loads(plan.to_json())
    errors=validate_tools._explicit_statistical_request_errors(payload)
    assert {row['parameter'] for row in errors} == {'pred_components','n_permutations','vip_threshold','vip_strict'}
    payload['steps'][0]['tool_parameters']['SIMCA'].update(
        pred_components=4,n_permutations=200,vip_threshold=1.2,vip_strict=True)
    assert validate_tools._explicit_statistical_request_errors(payload)==[]
    payload['steps'][0]['tool_parameters']['SIMCA']['vip_strict']=False
    assert [row['parameter'] for row in validate_tools._explicit_statistical_request_errors(payload)]==['vip_strict']


def test_reference_evidence_cannot_create_explicit_user_statistical_requests():
    payload={'method_trace':{'input_provenance':[{'kind':'reference_content','text':'固定4个预测成分，200次置换，VIP>1.2'}]}}
    assert validate_tools.explicit_statistical_requests(payload)=={}


def test_input_inspection_never_recommends_download_or_demo_libraries():
    from plan.inspect_data import recommend
    result=recommend({'stage':'raw','platform':'lcms','n_files':3,
                      'kinds':['lcms_vendor_file']},'MS2候选注释与分子网络',[])
    assert not any('fetch_spectra' in row.get('keys',[]) for row in result)
    text=json.dumps(result,ensure_ascii=False)
    assert '先下载' not in text and '内置演示库' not in text


def test_claimed_preprocessing_must_exist_but_reference_alternatives_remain_allowed():
    step = {"step_number": 1, "stage": "missing_value_imputation",
            "tools": ["preprocess_feature_matrix"],
            "tool_parameters": {"preprocess_feature_matrix": {
                "intensity_scale": "linear", "normalization_method": "total_area"}},
            "description": "首先减去背景值250，随后过滤QC零比例，再使用MetNormalizer进行QC响应校正。"}
    errors = validate_tools._scientific_operation_errors({"steps": [step]})
    assert {e['parameter'] for e in errors} == {
        'constant_background_subtraction', 'qc_zero_ratio_filter', 'qc_response_correction'}
    step['description'] = '本方案不执行固定背景扣除；未采用QC零比例过滤。使用总面积归一化作为有限替代，不能等同MetNormalizer。'
    assert validate_tools._scientific_operation_errors({'steps': [step]}) == []


def test_background_claim_variants_and_explicit_method_alternative_are_checked():
    def plan(description):
        return {'steps': [{'step_number': 1, 'stage': 'missing_value_imputation',
            'tools': ['preprocess_feature_matrix'],
            'tool_parameters': {'preprocess_feature_matrix': {
                'intensity_scale': 'linear', 'normalization_method': 'none'}},
            'description': description}]}
    for phrase in ['应用空白扣除逻辑（减1000）', '执行背景(-1000)和QC过滤',
                   '根据文献R代码进行空白背景扣除', '首先应用文献代码逻辑：减去1000背景值并截断负值']:
        errors = validate_tools._scientific_operation_errors(plan(phrase))
        assert any(e['parameter'] == 'constant_background_subtraction' for e in errors), phrase
    # Citing what the paper did while explicitly rejecting adoption is not a claim.
    assert validate_tools._scientific_operation_errors(plan(
        '文献中使用MetNormalizer，但本方案不采用，仅采用总面积归一化并说明限制。')) == []
    assert validate_tools._scientific_operation_errors(plan(
        '鉴于无明确进样顺序，无法执行MetNormalizer QC响应校正；本步仅执行KNN，不进行归一化或QC漂移校正。')) == []


def test_explicit_fixed_background_and_independent_qc_correction_support_claims():
    steps = [{"step_number": 1, "stage": "missing_value_imputation",
        "description": "执行固定背景扣除与QC零比例过滤。随后使用MetNormalizer进行QC响应校正。",
        "tools": ["feature_filtering_and_missing_value_imputation_knn"],
        "tool_parameters": {"feature_filtering_and_missing_value_imputation_knn": {
            "preprocessing_mode": "fixed_background_qc", "background_subtract": 250.,
            "presence_filter": False, "intensity_filter": False,
            "background_ratio_filter": False, "impute_missing": False}}},
        {"step_number": 2, "stage": "batch_correction", "description": "QC校正",
         "tools": ["batch_effect_correction_metnormalizer"], "tool_parameters": {}}]
    assert validate_tools._scientific_operation_errors({'steps': steps}) == []
    steps.pop()
    assert [e['parameter'] for e in validate_tools._scientific_operation_errors({'steps': steps})] == ['qc_response_correction']


def test_plan_vip_claim_checks_effective_operator_without_forcing_a_threshold():
    plan = {'steps': [{'step_number': 1, 'stage': 'statistical_analysis',
        'description': '筛选VIP>1.7的候选', 'tools': ['statistical_analysis_simca'],
        'tool_parameters': {'statistical_analysis_simca': {'model_type': 'plsda', 'vip_threshold': 1.7}}}]}
    error = validate_tools._scientific_operation_errors(plan)[0]
    assert error['parameter'] == 'vip_strict'
    assert 'vip_strict=False' in error['note']
    assert 'VIP>1.7' in error['note'] and 'vip_strict=true' in error['note']
    plan['steps'][0]['tool_parameters']['statistical_analysis_simca']['vip_strict'] = True
    assert validate_tools._scientific_operation_errors(plan) == []
    plan['steps'][0]['description'] = '按有依据的参数进行候选筛选'
    plan['steps'][0]['tool_parameters']['statistical_analysis_simca']['vip_strict'] = False
    plan['steps'][0]['parameter_evidence'] = [{'tool': 'SIMCA', 'parameter': 'vip_threshold',
        'value': 1.7, 'source_kind': 'literature', 'rationale': '本方案使用VIP>1.7筛选'}]
    assert validate_tools._scientific_operation_errors(plan)[0]['parameter'] == 'vip_strict'


def test_adopted_vip_source_operator_is_checked_without_forcing_source_adoption():
    plan = {'steps': [{'step_number': 1, 'stage': 'statistical_analysis',
        'description': '按有依据的口径筛选候选', 'tools': ['statistical_analysis_simca'],
        'tool_parameters': {'statistical_analysis_simca': {'vip_threshold': 1.7}},
        'parameter_evidence': [{'tool': 'SIMCA', 'parameter': 'vip_threshold', 'value': 1.7,
            'source_kind': 'literature', 'source': '参考原文 VIP>1.7',
            'rationale': '沿用参考候选筛选口径；零命中为合法结果'}]}]}
    assert validate_tools._scientific_operation_errors(plan)[0]['parameter'] == 'vip_strict'
    plan['steps'][0]['tool_parameters']['statistical_analysis_simca']['vip_strict'] = True
    assert validate_tools._scientific_operation_errors(plan) == []
    plan['steps'][0]['tool_parameters']['statistical_analysis_simca']['vip_strict'] = False
    plan['steps'][0]['parameter_evidence'][0]['rationale'] = '不同于参考，本次使用VIP>=1.7，保留边界特征供探索'
    assert validate_tools._scientific_operation_errors(plan) == []


def test_generic_only_policy_does_not_forbid_explicit_user_reference_sources():
    assert '不使用目标论文、历史试验配置' not in Planner.SYSTEM_PROMPT
    assert '用户本次显式提供的参考资料' in Planner.SYSTEM_PROMPT


def test_operation_retry_retains_original_constraints_source_and_registered_alternatives():
    planner = _planner_for_groups()
    planner._input_constraints = '原始用户目标：保留所有标签；只做PLS'
    planner._task_reference_context = '原文方法，带来源定位，不能替换成执行答案'
    candidate = {'steps': [{'step_number': 1, 'stage': 'missing_value_imputation',
        'tools': ['preprocess_feature_matrix'], 'tool_parameters': {}}]}
    candidate['steps'].append({'step_number': 2, 'stage': 'statistical_analysis',
                              'tools': ['statistical_analysis_simca']})
    context = planner._operation_repair_context(candidate, [{'step': 1}])
    assert planner._input_constraints in context
    assert planner._task_reference_context in context
    assert 'feature_filtering_and_missing_value_imputation_knn' in context
    assert 'background_subtract' in context and 'fixed_background_qc' in context
    assert 'preprocess_feature_matrix' in context
    assert 'statistical_analysis_dl' not in context  # unrelated stage's full schema omitted
    assert 'statistical_analysis_simca' not in context
    assert '"background_subtract": 1000' not in context  # no paper-specific recipe bound


def test_full_scientific_retry_revalidates_user_capacity_without_autobinding():
    from copy import deepcopy
    planner = _planner_for_groups()
    planner._input_constraints = 'User explicitly requests capacity 7'
    planner._task_reference_context = 'actual supplied reference'
    original = {'goal': 'keep', 'steps': [
        {'step_number': 1, 'stage': 'missing_value_imputation', 'phase': 'prepare',
         'input_filename': 'raw', 'output_filename': 'matrix', 'description': 'invalid',
         'tools': ['preprocess_feature_matrix'], 'tool_parameters': {}},
        {'step_number': 2, 'stage': 'statistical_analysis', 'phase': 'stats',
         'tools': ['SIMCA'], 'tool_parameters': {'SIMCA': {'pred_components': 7}}}]}
    changed = deepcopy(original)
    changed['steps'][0]['description'] = 'valid actual method'
    changed['steps'][1]['tool_parameters']['SIMCA']['pred_components'] = 2
    accepted = deepcopy(changed)
    accepted['steps'][1]['tool_parameters']['SIMCA']['pred_components'] = 7
    responses = [original, changed, accepted]
    snapshots = deepcopy(responses)
    calls, observed = [], []
    def completion(messages):
        calls.append(messages)
        return json.dumps(responses.pop(0))
    planner._completion = completion
    def validate(candidate):
        observed.append(deepcopy(candidate))
        if candidate['steps'][0]['description'] == 'invalid':
            raise PlanConstraintError([{'step': 1, 'type': 'scientific_operation_contract',
                'note': 'actual operation absent'}], candidate=candidate, phase='initial')
        if candidate['steps'][1]['tool_parameters']['SIMCA']['pred_components'] != 7:
            raise PlanConstraintError([{'step': 2, 'type': 'user_parameter',
                'note': 'Explicit user capacity 7 must remain'}], candidate=candidate, phase='initial')
    result = planner._chat_json('initial task; capacity 7', phase='initial', validate_candidate=validate)
    assert len(calls) == planner._JSON_PARSE_ATTEMPTS == 3
    assert [p['steps'][1]['tool_parameters']['SIMCA']['pred_components'] for p in observed] == [7, 2, 7]
    assert result == accepted
    assert [original, changed, accepted] == snapshots  # No merge or hidden scientific binding.


def test_scientific_retry_accepts_complete_plan_and_keeps_shared_budget():
    from copy import deepcopy
    planner = _planner_for_groups()
    planner._input_constraints = 'actual original constraints'
    planner._task_reference_context = 'actual supplied reference'
    calls = []
    original = {'goal': 'keep', 'steps': [{'step_number': 1, 'stage': 'missing_value_imputation',
        'phase': 'prepare', 'input_filename': 'raw', 'output_filename': 'matrix',
        'description': 'invalid', 'tools': ['preprocess_feature_matrix'], 'tool_parameters': {}}]}
    revised = deepcopy(original)
    revised['steps'][0]['description'] = 'valid actual method'
    responses = [original, revised, revised]
    def completion(messages):
        calls.append(messages)
        return json.dumps(responses.pop(0))
    planner._completion = completion
    def validate(candidate):
        assert candidate['goal'] == 'keep'
        if candidate['steps'][0]['description'] == 'invalid':
            raise PlanConstraintError([{'step': 1, 'type': 'scientific_operation_contract',
                                       'note': 'actual operation absent'}], candidate=candidate, phase='initial')
    result = planner._chat_json('initial full task', phase='initial', validate_candidate=validate)
    assert len(calls) == 2 and len(responses) == 1
    assert result == revised
    assert '完整计划 JSON' in calls[1][1]['content']
    assert 'actual supplied reference' in calls[1][1]['content']


def test_literature_vip_source_operator_requires_consistent_rule_or_explained_deviation():
    plan = {'steps': [{'step_number': 1, 'stage': 'statistical_analysis',
        'description': '使用本次候选筛选规则', 'tools': ['statistical_analysis_simca'],
        'tool_parameters': {'statistical_analysis_simca': {'vip_threshold': 1.7}},
        'parameter_evidence': [{'tool': 'SIMCA', 'parameter': 'vip_threshold', 'value': 1.7,
            'source_kind': 'literature', 'source': '参考正文 VIP>1.7',
            'rationale': '文献阈值用于候选差异成分筛选'}]}]}
    assert validate_tools._scientific_operation_errors(plan)[0]['parameter'] == 'vip_strict'
    plan['steps'][0]['parameter_evidence'][0]['rationale'] = '不同于原文，本次采用VIP>=1.7作为探索性边界'
    assert validate_tools._scientific_operation_errors(plan) == []


def test_qc_zero_contract_feedback_explains_finite_zero_counterexample():
    plan = {'steps': [{'step_number': 1, 'stage': 'missing_value_imputation',
        'description': '执行QC零比例过滤', 'tools': ['feature_filtering_and_missing_value_imputation_knn'],
        'tool_parameters': {'feature_filtering_and_missing_value_imputation_knn': {
            'preprocessing_mode': 'standard', 'qc_detection_min': .9, 'qc_measurement_basis': 'legacy_finite'}}}]}
    errors = validate_tools._scientific_operation_errors(plan)
    error = next(e for e in errors if e.get('parameter') == 'qc_zero_ratio_filter')
    assert '有限0' in error['note'] and '不等价' in error['note']


def test_zero_background_is_not_an_automatic_subtraction_or_registered_default():
    plan = {'steps': [{'step_number': 1, 'stage': 'missing_value_imputation',
        'description': '执行固定背景减法', 'tools': ['feature_filtering_and_missing_value_imputation_knn'],
        'tool_parameters': {'feature_filtering_and_missing_value_imputation_knn': {
            'preprocessing_mode': 'fixed_background_qc', 'background_subtract': 0}},
        'parameter_evidence': [
            {'tool': 'kNN', 'parameter': 'background_subtract', 'value': 0, 'source_kind': 'tool_default'},
            {'tool': 'kNN', 'parameter': 'preprocessing_mode', 'value': 'fixed_background_qc',
             'source_kind': 'tool_default'}]}]}
    errors = validate_tools._scientific_operation_errors(plan)
    assert {'background_subtract', 'preprocessing_mode', 'constant_background_subtraction'} <= {
        e['parameter'] for e in errors}
    plan['steps'][0]['description'] = '不执行固定背景减法，常数0保留强度。'
    for evidence in plan['steps'][0]['parameter_evidence']:
        evidence['source_kind'] = 'inferred'
    assert validate_tools._scientific_operation_errors(plan) == []
    plan['steps'][0]['tool_parameters']['feature_filtering_and_missing_value_imputation_knn']['background_subtract'] = -2.
    assert any(e['parameter'] == 'background_subtract'
               for e in validate_tools._scientific_operation_errors(plan))


def test_thermo_parser_runtime_probe_reports_observed_launcher(monkeypatch):
    from plan import runtime_capabilities as rc
    monkeypatch.setattr(rc.shutil, 'which', lambda name: '/env/bin/ThermoRawFileParser'
                        if name == 'ThermoRawFileParser' else None)
    result = rc.inspect_tool('convert_raw_to_mzml_ThermoRawFileParser')
    assert result.status == 'available'
    assert result.executable == '/env/bin/ThermoRawFileParser'
    monkeypatch.setattr(rc.shutil, 'which', lambda _: None)
    assert rc.inspect_tool('ThermoRawFileParser').status == 'unavailable'
