import json

import pytest

from agent_c.figure_checklist import checklist_from_jobs
from agent_c.plan_parser import parse_plan, resolve_plot_type
from plan.schema import PlanDocument


@pytest.mark.parametrize("selected,selected_permutations,valid", [
    ("SIMCA", 200, True), (None, 200, False), ("SIMCA", 0, False),
])
def test_permutation_view_uses_selected_comparison_output(selected, selected_permutations, valid):
    from plan.figure_requirements import validate_figure_dependencies

    plan = {"goal": "Compare observed groups", "steps": [{"step_number": 3,
        "stage": "statistical_analysis", "mode": "comparison", "tools": ["SIMCA", "mixOmics"],
        "selected_output_tool": selected, "tool_parameters": {
            "SIMCA": {"n_permutations": selected_permutations}, "mixOmics": {"n_permutations": 0}}}],
        "visualizations": [{"name": "PLS-DA permutation", "chart_type": "plsda_permutation", "source_step": 3}]}
    errors = validate_figure_dependencies(plan)
    assert (not errors) is valid
    if not valid:
        assert any("置换" in error["note"] for error in errors)


def test_reference_requirements_survive_template_preference_and_add_missing_tree():
    plan = PlanDocument(goal="Compare arbitrary experiments", figure_requirements=[
        {"name": "Sample hierarchy", "chart_type": "hca_dendrogram", "reference_panel": "Figure 9D"},
        {"name": "Paired assay", "chart_type": "correlation_heatmap", "applicability": "blocked",
         "reason": "No paired assay supplied"},
    ], plot_specs=[{
        "plot_id": "custom-pca", "chart_type": "scatter", "source_artifact": "statistics",
        "source_file": "pca_scores.csv", "field_mapping": {"x":"PC1","y":"PC2"},
        "output_file":"pca.png", "statistical_method":"PCA",
    }])
    parsed = parse_plan(plan.model_dump())
    assert [f['plot_type'] for f in parsed['required_visualization']] == ['pca', 'hca_dendrogram']
    assert parsed['required_visualization'][1]['reference_panel'] == 'Figure 9D'
    assert parsed['figure_requirements'][1]['reason'] == 'No paired assay supplied'


def test_no_paper_does_not_insert_scientific_figures():
    plan = parse_plan({'goal':'PCA only','steps':[], 'visualizations':[{'name':'PCA','chart_type':'pca'}]})
    assert [f['plot_type'] for f in plan['required_visualization']] == ['pca']


def test_same_reference_view_keeps_agent_configuration_without_duplicate():
    plan = parse_plan({'goal':'sample grouping','steps':[],
        'visualizations':[{'name':'HCA','chart_type':'hca_dendrogram','source_step':3,
                           'plot_config_hint':{'method':'average'}}],
        'figure_requirements':[{'name':'Hierarchy','chart_type':'hca_dendrogram',
                                'reference_panel':'Fig S7','plot_config_hint':{'components':3}}]})
    assert len(plan['required_visualization']) == 1
    figure = plan['required_visualization'][0]
    assert figure['plot_config_hint'] == {'method':'average','components':3}
    assert figure['source_step'] == 3


def test_failed_render_is_not_counted_as_complete():
    status = checklist_from_jobs([{'figure_id':'tree','status':'render_failed','missing_reason':'bad linkage'},
                                 {'figure_id':'PCA','status':'rendered'}])
    assert status['n_missing'] == 1
    assert status['completion_rate'] == 0.5


def test_generic_hca_available_without_recipe_env(monkeypatch):
    monkeypatch.delenv('MOA_REPRO_RECIPES_DIR',raising=False)
    assert resolve_plot_type('Hierarchical cluster analysis') == 'hca_dendrogram'
    assert resolve_plot_type('annotated_heatmap') == 'annotated_heatmap'


def test_annotated_views_require_planned_or_supplied_candidates(tmp_path):
    from plan.figure_requirements import validate_figure_dependencies

    plan={'steps':[{'stage':'network_analysis','tools':['molecular_networking_fbmn']}],
          'figure_requirements':[{'chart_type':'annotated_network','applicability':'applicable','plot_config_hint':{'classification_method':'heuristic'}}]}
    assert validate_figure_dependencies(plan)
    plan['steps'].append({'stage':'library_matching','tools':['library_match_cosine']})
    assert not validate_figure_dependencies(plan)
    plan['steps'].pop()
    table=tmp_path/'annotation.csv'
    table.write_text('feature_id,match\n1,example\n')
    plan['figure_requirements'][0]['plot_config_hint']={'annotation_file':str(table)}
    assert not validate_figure_dependencies(plan)
    assert not validate_figure_dependencies({'steps':[], 'visualizations':[{'chart_type':'pca'}]})


@pytest.mark.parametrize('row_hint', [{'row_label': 'feature_id'}, {}])
def test_selected_id_heatmap_does_not_require_spectra_or_candidates(row_hint):
    from plan.figure_requirements import validate_figure_dependencies

    request = {'chart_type': 'annotated_heatmap', 'source_step': 2,
               'plot_config_hint': {'selection': 'vip_only',
                                    'annotation_scope': 'all_selected', **row_hint}}
    plan = {'steps': [{'step_number': 2, 'stage': 'statistical_analysis', 'tools': ['SIMCA']}],
            'figure_requirements': [request], 'visualizations': [dict(request)]}
    assert validate_figure_dependencies(plan) == []


@pytest.mark.parametrize('hint', [
    {}, {'annotation_scope': 'annotated_only', 'row_label': 'feature_id'},
    {'annotation_scope': 'all_selected', 'row_label': 'compound_name'},
    {'annotation_scope': 'all_selected', 'row_label': 'annotated'},
])
def test_heatmap_requiring_annotation_still_rejects_missing_candidates(hint):
    from plan.figure_requirements import validate_figure_dependencies

    plan = {'steps': [], 'visualizations': [
        {'chart_type': 'annotated_heatmap', 'plot_config_hint': hint}]}
    assert any(error['type'] == 'figure_input_contract'
               for error in validate_figure_dependencies(plan))


def test_planning_advertises_registered_statistical_views_and_id_scope():
    from agent_c.plotting.plot_edit_registry import PLOT_SPECS
    from plan.figure_requirements import FIGURE_CAPABILITIES

    registered = {spec.plot_type: spec for spec in PLOT_SPECS}
    for kind in ('volcano', 'vip_bar', 'heatmap_vip'):
        assert kind in registered
        assert f'- {kind}:' in FIGURE_CAPABILITIES
        for filename in registered[kind].data_files:
            assert filename in FIGURE_CAPABILITIES
    assert 'annotation_scope=all_selected' in FIGURE_CAPABILITIES
    assert 'row_label=feature_id' in FIGURE_CAPABILITIES


def test_id_heatmap_scope_cannot_remove_structural_network_evidence_requirement():
    from plan.figure_requirements import validate_figure_dependencies

    plan = {'steps': [{'stage': 'network_analysis', 'tools': ['molecular_networking_fbmn']}],
            'visualizations': [{'chart_type': 'annotated_network', 'plot_config_hint': {
                'annotation_scope': 'all_selected', 'row_label': 'feature_id',
                'classification_method': 'heuristic'}}]}
    assert any('真实谱库候选名称/结构' in error['note']
               for error in validate_figure_dependencies(plan))


def test_blocked_reference_copied_to_visualizations_stays_a_limitation():
    request={'name':'Paired assay association','chart_type':'generic type','reference_panel':'Fig 8'}
    plan=parse_plan({'goal':'LCMS','steps':[], 'visualizations':[request],
                     'figure_requirements':[{**request,'applicability':'blocked','reason':'No paired measurements'}]})
    assert plan['required_visualization']==[]
    assert plan['figure_requirements'][0]['reason']=='No paired measurements'


def test_existing_class_request_without_provider_returns_choice_to_planner():
    from plan.figure_requirements import validate_figure_dependencies
    request={'chart_type':'chemical_class_bar','plot_config_hint':{'classification_method':'existing'}}
    plan={'steps':[{'stage':'network_analysis','tools':['molecular_networking_fbmn']}],
          'visualizations':[request]}
    errors=validate_figure_dependencies(plan)
    assert errors and 'heuristic' in errors[0]['note']
    assert request['plot_config_hint']['classification_method']=='existing'
    request['plot_config_hint']['classification_method']='heuristic'
    assert validate_figure_dependencies(plan)==[]


def test_combined_pca_hca_request_yields_two_real_jobs():
    plan=parse_plan({'goal':'Clustering','steps':[], 'visualizations':[
        {'name':'PCA and HCA','chart_type':'pca','source_step':3,
         'description':'PCA scores and hierarchical clustering','plot_config_hint':{'components':2}}]})
    assert [f['plot_type'] for f in plan['required_visualization']]==['pca','hca_dendrogram']
    assert plan['required_visualization'][1]['plot_config_hint']['components']==4


def test_planner_chosen_network_supersedes_initial_raw_stage_exclusion():
    v={'name':'Candidate network','chart_type':'annotated_network','reference_panel':'Figure X','source_step':4}
    plan=parse_plan({'goal':'network','steps':[], 'visualizations':[v],
                     'figure_requirements':[{**v,'source_step':0,'applicability':'not_applicable','reason':'No network yet'}]})
    assert len(plan['required_visualization'])==1
    assert plan['required_visualization'][0]['plot_type']=='annotated_network'
    assert plan['figure_requirements'][0]['applicability']=='applicable'


def test_generic_combined_plsda_keeps_both_score_and_permutation():
    plan=parse_plan({'goal':'validation','steps':[],'visualizations':[
        {'name':'PLS-DA and permutation test','chart_type':'generic type','source_step':2}]})
    assert {f['plot_type'] for f in plan['required_visualization']}=={'plsda','plsda_permutation'}


def test_selected_upstream_resolves_provisional_network_data_block():
    v={'name':'Candidate network','chart_type':'annotated_network','source_step':6}
    plan=parse_plan({'goal':'network','steps':[], 'visualizations':[v],
                    'figure_requirements':[{**v,'source_step':0,'applicability':'blocked','reason':'raw needs processing'}]})
    assert [f['plot_type'] for f in plan['required_visualization']]==['annotated_network']
    assert plan['figure_requirements'][0]['applicability']=='applicable'


def test_planned_classification_cannot_be_excluded_as_missing_intermediate():
    from plan.figure_requirements import validate_figure_dependencies
    plan = {'steps': [{'stage': 'network_analysis', 'tools': ['molecular_networking_fbmn']},
                      {'stage': 'library_matching', 'tools': ['library_match_cosine']}],
            'figure_requirements': [
                {'chart_type': 'chemical_class_bar', 'applicability': 'not_applicable',
                 'reason': 'No class column yet', 'plot_config_hint': {'classification_method': 'heuristic'}},
                {'chart_type': 'correlation_heatmap', 'applicability': 'blocked',
                 'reason': 'No paired assays'}]}
    errors = validate_figure_dependencies(plan)
    assert len(errors) == 1 and errors[0]['type'] == 'figure_applicability_conflict'
    plan['figure_requirements'][0]['applicability'] = 'applicable'
    assert validate_figure_dependencies(plan) == []


def test_caption_panels_are_independent_of_paper_and_keep_full_caption_context():
    from plan.figure_requirements import reference_caption_targets
    targets = reference_caption_targets('Introduction mentions Fig. 12.\n\n'
        '**Figure 12.** Arbitrary assay. (A) Heatmap. (B) Network.\n\n'
        '图 3：样本聚类树。')
    assert [t['reference_panel'] for t in targets] == ['Figure 12A', 'Figure 12B', '图 3']
    assert 'Arbitrary assay' in targets[1]['caption']


def test_caption_extraction_retries_only_missing_panels_and_prevents_fake_citations():
    from plan.figure_requirements import extract_reference_figures
    calls = []
    def chat(prompt, **kwargs):
        if prompt.startswith('只审查'):
            return {'input_audit': [{'audit_id': str(i), 'applicability': 'applicable',
                                     'reason': 'Derived from the input matrix'} for i in range(2)]}
        calls.append(prompt)
        return {'figure_requirements': [{'source_caption_id': f'caption_{len(calls)}',
            'name': 'Panel', 'chart_type': 'pca', 'applicability': 'applicable',
            'reference_panel': 'invented Figure 99'}]}
    result = extract_reference_figures(chat, '**Fig. 12.** (A) PCA. (B) HCA.', 'arbitrary data')
    assert [r['reference_panel'] for r in result['figure_requirements']] == ['Fig. 12A', 'Fig. 12B']
    assert '"source_caption_id": "caption_1"' not in calls[1]


def test_caption_extraction_cannot_silently_drop_unassessed_panels():
    import pytest
    from plan.figure_requirements import extract_reference_figures
    with pytest.raises(RuntimeError, match='Fig. 12B'):
        extract_reference_figures(lambda *a, **kw: {'figure_requirements': [
            {'source_caption_id': 'caption_1', 'chart_type': 'pca'}]},
            '**Fig. 12.** (A) PCA. (B) HCA.', 'arbitrary data')


def test_caption_uses_unambiguous_real_citation_if_auxiliary_id_omitted():
    from plan.figure_requirements import extract_reference_figures
    def chat(prompt, **kwargs):
        if prompt.startswith('只审查'):
            return {'input_audit': [{'audit_id': str(i), 'applicability': 'applicable',
                                     'reason': 'Derived from the input matrix'} for i in range(2)]}
        return {'figure_requirements': [
            {'reference_panel': 'Figure 12A', 'chart_type': 'pca'},
            {'reference_panel': 'Fig.12B', 'chart_type': 'hca_dendrogram'}]}
    result = extract_reference_figures(chat, '**Fig. 12.** (A) PCA. (B) HCA.', 'arbitrary data')
    assert [r['reference_panel'] for r in result['figure_requirements']] == ['Fig. 12A', 'Fig. 12B']


def test_reference_prose_budget_preserves_late_captions_once(tmp_path):
    from plan.planner import Planner
    from plan.figure_requirements import reference_caption_targets
    paper = tmp_path / 'arbitrary.md'
    paper.write_text('**Figure 2.** (A) Early plot.\n\n' + 'Long prose. ' * 200
                     + '\n\n**Figure 19.** (A) Late plot. (B) Other late plot.')
    context = Planner._reference_context(str(paper), max_chars=1000)
    assert len(context) <= 1000 + len(str(paper)) + 4
    assert [r['reference_panel'] for r in reference_caption_targets(context)] == [
        'Figure 2A', 'Figure 19A', 'Figure 19B']


def test_reference_chart_capability_without_observations_is_not_ready(tmp_path):
    from plan.figure_requirements import validate_figure_dependencies
    request = {'name': 'Independent measurement', 'chart_type': 'bar', 'reference_panel': 'Fig. 12',
               'description': 'Measured assay values', 'applicability': 'applicable'}
    plan = {'steps': [], 'figure_requirements': [request], 'visualizations': [dict(request)]}
    errors = validate_figure_dependencies(plan)
    assert errors and '观测值' in errors[0]['note']
    request['applicability'] = 'blocked'
    assert validate_figure_dependencies(plan) == []
    request['applicability'] = 'applicable'
    table = tmp_path / 'assay.csv'
    table.write_text('sample,value\na,1\n')
    request['plot_config_hint'] = {'data_file': str(table)}
    assert validate_figure_dependencies(plan) == []


def test_observation_audit_blocks_fake_heatmap_even_with_statistical_source():
    from plan.figure_requirements import audit_figure_observations
    requirements = [{'name': 'Independent assay', 'chart_type': 'annotated_heatmap',
                     'reference_panel': 'Fig. 12', 'applicability': 'applicable'}]
    result = audit_figure_observations(lambda *a, **kw: {'input_audit': [{
        'audit_id': '0', 'applicability': 'blocked', 'reason': 'No calibrated assay measurements'}]},
        requirements, 'Only relative feature abundances are supplied')
    plan = parse_plan({'goal': 'LCMS', **result, 'visualizations': [
        {**requirements[0], 'source_step': 5}]})
    assert plan['required_visualization'] == []
    assert plan['figure_requirements'][0]['applicability'] == 'blocked'


def test_observation_audit_requires_every_applicable_figure_to_be_reviewed():
    import pytest
    from plan.figure_requirements import audit_figure_observations
    with pytest.raises(RuntimeError, match='未完整审查'):
        audit_figure_observations(lambda *a, **kw: {'input_audit': []},
            [{'chart_type': 'pca', 'applicability': 'applicable'}], 'matrix data')


def test_derived_classification_block_can_be_resolved_by_planned_producers(monkeypatch):
    from plan.figure_requirements import audit_figure_observations, validate_figure_dependencies
    from plan.planner import Planner
    from plan.schema import FigureRequirement

    audit = audit_figure_observations(lambda *a, **kw: {'input_audit': [{
        'audit_id': '0', 'applicability': 'blocked', 'blocking_input_kind': 'pipeline_output',
        'reason': 'Candidate annotation and classification have not been generated yet'}]},
        [{'name': 'Candidate classes', 'chart_type': 'chemical_class_bar',
          'reference_panel': 'Fig. 4B', 'applicability': 'applicable'}], 'Raw LC-MS with sample metadata')
    requirement = FigureRequirement(**audit['figure_requirements'][0])
    assert 'unavailable_observations' not in requirement.plot_config_hint
    revised = {
        'goal': 'Candidate classes', 'steps': [
            {'step_number': 1, 'stage': 'library_matching', 'description': 'Retrieve candidate annotations',
             'tools': ['library_match_cosine']},
            {'step_number': 2, 'stage': 'network_analysis', 'description': 'Build candidate network',
             'tools': ['molecular_networking_fbmn']},
        ],
        'figure_requirements': [{**requirement.model_dump(), 'applicability': 'applicable',
            'reason': 'Use planned library candidates with disclosed heuristic classification',
            'plot_config_hint': {'classification_method': 'heuristic'}}],
    }
    planner = object.__new__(Planner)
    planner._figure_requirements = [requirement]
    monkeypatch.setattr(planner, '_completion', lambda *_: json.dumps(revised), raising=False)
    monkeypatch.setattr(planner, '_tool_catalog_ctx', lambda: 'registered tools')

    result = planner.revise(PlanDocument(goal='Candidate classes'), 'Add the required producers')

    assert result.figure_requirements[0].applicability == 'applicable'
    assert result.figure_requirements[0].plot_config_hint['classification_method'] == 'heuristic'
    assert validate_figure_dependencies(result.model_dump()) == []


def test_external_observation_block_remains_pinned():
    from plan.figure_requirements import audit_figure_observations

    result = audit_figure_observations(lambda *a, **kw: {'input_audit': [{
        'audit_id': '0', 'applicability': 'blocked', 'blocking_input_kind': 'external_measurement',
        'reason': 'No paired antioxidant assay'}]},
        [{'chart_type': 'correlation_heatmap', 'applicability': 'applicable'}], 'LC-MS intensities only')

    requirement = result['figure_requirements'][0]
    assert requirement['applicability'] == 'blocked'
    assert requirement['plot_config_hint']['unavailable_observations'] == 'No paired antioxidant assay'
