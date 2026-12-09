"""Active B scripts remain visible and scientifically bound in A planning."""
import pytest

from plan import validate_tools
from plan.inspect_data import metadata_facts
from plan.planner import Planner
from src.tool_catalog import TOOL_CATALOG
from src.type_planner import TypePlanner


def test_observed_metadata_makes_new_pre_statistics_reachable(tmp_path, monkeypatch):
    # This test proves catalog edges from measured metadata, independently of
    # which external preprocessing binaries are installed on the test host.
    monkeypatch.setattr("src.type_planner.runtime_available", lambda entry, parameters=None: True)
    metadata = tmp_path / 'metadata.csv'
    metadata.write_text('Sample,Group,SampleType\nS1,A,sample\nQ1,QC,qc\n')
    profile = {'stage':'converted','kinds':['converted_mzml'], **metadata_facts(str(metadata))}
    artifacts = validate_tools._profile_artifacts(profile)
    assert 'sample_metadata_csv' in artifacts
    reachable = TypePlanner(TOOL_CATALOG['tools']).reachable(artifacts, allow_conditional=True)
    assert {'pre_statistics_qc_pipeline','pre_statistics_batch_pipeline'} <= reachable


def test_metadata_artifact_requires_observed_existing_source(tmp_path):
    profile = {'sample_roles':{'status':'observed','source':str(tmp_path/'missing.csv'), 'value':{'S1':'sample'}}}
    assert 'sample_metadata_csv' not in validate_tools._profile_artifacts(profile)
    profile['sample_roles']['status'] = 'unavailable'
    assert 'sample_metadata_csv' not in validate_tools._profile_artifacts(profile)


@pytest.mark.parametrize('tool,recipe', [
    ('pre_statistics_qc_pipeline','qc_rlsc_v1'),
    ('pre_statistics_batch_pipeline','batch_ratio_v1'),
])
def test_fixed_recipe_total_area_is_an_actual_operation(tool, recipe):
    step = {'step_number':1,'stage':'statistical_analysis','tools':[tool],
        'description':'执行总峰面积归一化。', 'tool_parameters':{tool:{'recipe':recipe}}}
    assert not any(e.get('parameter') == 'total_area_normalization'
                   for e in validate_tools._scientific_operation_errors({'steps':[step]}))
    step['tool_parameters'][tool]['recipe'] = 'unregistered_recipe'
    assert any(e.get('parameter') == 'total_area_normalization'
               for e in validate_tools._scientific_operation_errors({'steps':[step]}))


@pytest.mark.parametrize('tool,recipe', [
    ('pre_statistics_qc_pipeline', 'qc_rlsc_v1'),
    ('pre_statistics_batch_pipeline', 'batch_ratio_v1'),
])
@pytest.mark.parametrize('description', [
    '执行配方内的PCA质控检查。',
    '执行配方内的主成分分析质控检查。',
])
def test_fixed_recipe_pca_text_does_not_inject_unsupported_pca_components(tool, recipe, description):
    # The 02 recipes expose PCA through their own fields: the description's PCA
    # word must not add ncomp_pca=5, which sanitizing then removes on every
    # compile and which marks the reviewed step stale again. The explicit recipe
    # is a legal parameter of a supported entry and must survive untouched.
    step = {'step_number': 1, 'stage': 'statistical_analysis', 'tools': [tool],
            'description': description, 'tool_parameters': {tool: {'recipe': recipe}}}
    _, parameters = validate_tools._stat_tools_and_parameters([step])
    assert 'ncomp_pca' not in parameters
    assert parameters == {'recipe': recipe}


@pytest.mark.parametrize('tool,recipe', [
    ('pre_statistics_qc_pipeline', 'qc_rlsc_v1'),
    ('pre_statistics_batch_pipeline', 'batch_ratio_v1'),
])
def test_fixed_recipe_keeps_explicit_legal_pca_component_count(tool, recipe):
    step = {'step_number': 1, 'stage': 'statistical_analysis', 'tools': [tool],
            'description': 'PCA 质控。',
            'tool_parameters': {tool: {'recipe': recipe, 'pca_n_components': 3}}}
    _, parameters = validate_tools._stat_tools_and_parameters([step])
    assert parameters == {'recipe': recipe, 'pca_n_components': 3}


@pytest.mark.parametrize('tool,recipe', [
    ('pre_statistics_qc_pipeline', 'qc_rlsc_v1'),
    ('pre_statistics_batch_pipeline', 'batch_ratio_v1'),
])
def test_fixed_recipe_without_pca_text_still_infers_no_pca_components(tool, recipe):
    step = {'step_number': 1, 'stage': 'statistical_analysis', 'tools': [tool],
            'description': '执行t检验与FDR校正。',
            'tool_parameters': {tool: {'recipe': recipe}}}
    _, parameters = validate_tools._stat_tools_and_parameters([step])
    assert 'ncomp_pca' not in parameters
    # Unrelated existing inference is untouched.
    assert parameters == {'recipe': recipe, 'test_method': 't', 'use_fdr': True}


def test_current_pca_keeps_registered_capacity_without_legacy_injection():
    step = {'step_number': 1, 'stage': 'statistical_analysis', 'tools': ['statistics_unsupervised_pca'],
            'description': '进行PCA主成分分析。'}
    _, parameters = validate_tools._stat_tools_and_parameters([step])
    assert parameters == {}
    step['tool_parameters'] = {'statistics_unsupervised_pca': {'n_components': 2}}
    _, parameters = validate_tools._stat_tools_and_parameters([step])
    assert parameters == {'n_components': 2}


def test_planner_guidance_only_recommends_active_02_scripts():
    text = Planner.SYSTEM_PROMPT + Planner._preprocessing_operation_ctx()
    assert 'preprocess_feature_matrix' not in text
    assert 'pre_statistics_qc_pipeline' in text
    assert 'pre_statistics_batch_pipeline' in text
    assert 'total_area' in text


def test_system_prompt_recommends_active_statistics_and_pathway_entries():
    from src.result_tables import STATISTICAL_OUTPUT_ROLES_PROMPT
    # Historical output filenames remain valid compatibility evidence, not tool recommendations.
    guidance = Planner.SYSTEM_PROMPT.removesuffix(STATISTICAL_OUTPUT_ROLES_PROMPT)
    assert 'statistical_analysis_simca' not in guidance
    assert 'enrichment_analysis_mummichog' not in guidance
    assert 'statistics_supervised_pls_da' in Planner.SYSTEM_PROMPT
    assert 'statistics_supervised_opls_da' in Planner.SYSTEM_PROMPT
    assert 'pathway_enrichment_mummichog' in Planner.SYSTEM_PROMPT


@pytest.mark.parametrize('missing', [False, True])
def test_supervised_module_contrasts_use_the_callable_nested_parameters(missing):
    steps = []
    for number, tool in enumerate(['statistics_supervised_pls_da', 'statistics_supervised_opls_da'], 1):
        parameters = {} if missing else {'contrast_id': 'all_groups' if number == 1 else 'A_vs_B'}
        steps.append({'step_number': number, 'stage': 'statistical_analysis',
                      'module': '03_statistics', 'tools': [tool],
                      'tool_parameters': {tool: {'parameters': parameters}}})
    errors = validate_tools._module_selection_errors(
        {'goal': 'g', 'tool_selection_version': 1, 'steps': steps})
    contrast_errors = [error for error in errors if 'contrast_id' in error.get('note', '')]
    assert bool(contrast_errors) is missing


@pytest.mark.parametrize('declared', [None, False, True])
def test_current_opls_planning_requires_the_actual_explicit_fc_policy(declared):
    tool = 'statistics_supervised_opls_da'
    parameters = {'comparison_groups': ['A', 'B']}
    if declared is not None:
        parameters['use_fc_threshold'] = declared
    step = {'step_number': 1, 'stage': 'statistical_analysis', 'tools': [tool],
            'tool_parameters': {tool: {'parameters': parameters}}}
    errors = validate_tools._statistical_parameter_errors(
        step, {'biological_groups': ['A', 'B']})
    assert any(error.get('parameter') == 'use_fc_threshold' for error in errors) is (declared is None)


@pytest.mark.parametrize('tool', ['statistics_supervised_pls_da', 'statistics_supervised_opls_da'])
def test_supervised_discovery_exposes_every_accepted_option(tool, monkeypatch):
    from src.tool_catalog import producer_parameter_contracts
    from src.tool_registry import get_tool_registry
    from plan import runtime_capabilities

    entry = next(entry for entry in TOOL_CATALOG['tools'] if entry['keyword'] == tool)
    contract, = producer_parameter_contracts(entry)
    accepted = validate_tools._supervised_parameter_names(tool)
    assert set(contract['parameters']) == accepted
    assert not contract['accepts_extra_parameters']
    for name, field in contract['parameters'].items():
        assert field.get('annotation'), name
        assert 'default' in field, name
    assert contract['parameters']['pred_components']['default'] == 1
    assert contract['parameters']['n_permutations']['default'] == 100
    assert set(contract['reserved_parameters']) == {'input_dir', 'output_dir', 'metadata_csv'}
    assert contract['conditions']
    description = get_tool_registry()[tool]['description']
    assert all('"' + name + '"' in description for name in accepted)

    monkeypatch.setattr(runtime_capabilities, 'inspect_tool', lambda name, **kwargs:
        runtime_capabilities.Capability(name, 'fixture', None, 'unknown'))
    planner = Planner.__new__(Planner)
    planner._data_profile = {'biological_groups': ['A', 'B']}
    facts = planner._tool_capability_facts(tool)
    assert facts['nested_defaults']['pred_components'] == 1
    assert facts['nested_defaults']['n_permutations'] == 100
    assert set(facts['nested_parameter_contract']['parameters']) == accepted
