"""Typed future matrix production is deferred, never observed-finite."""
from copy import deepcopy
from pathlib import Path

import pytest

from plan.diagnostic import finite_input_issues
from plan.type_repair import find_entry
from src.type_planner import artifact_compatible


def _step(number, stage, tool, source, output):
    return {'step_number': number, 'phase': 'conversion' if number == 1 else 'future', 'stage': stage,
            'tools': [tool], 'input_filename': source, 'output_filename': output}


def _fixture(tmp_path, tool='ms_preprocessing_xcms'):
    acquisition = tmp_path / 'converted'
    acquisition.mkdir()
    mzml = acquisition / 'S1.mzML'
    mzml.write_text('<mzML><run id="synthetic-path-only-fixture"/></mzML>')
    diagnostic = {'preprocessing_facts': {'feature_tables': []},
                  'data_inventory': {
                      'converted_acquisition': [{'source': str(mzml), 'scan_facts': {}}],
                      'declared_artifacts': {'status': 'observed', 'value': [{'source': str(mzml), 'exists': True}]}},
                  'artifact_bindings': [{'logical_name': 'converted', 'output_dir': str(acquisition),
                                         'files': [str(mzml)]}]}
    steps = [_step(1, 'data_conversion', 'convert_raw_to_mzml_ThermoRawFileParser', 'raw', 'converted'),
             _step(2, 'feature_detection', tool, 'converted', 'features'),
             _step(3, 'statistical_analysis', 'pre_statistics_qc_pipeline',
                   'features', 'finite_features'),
             _step(4, 'statistical_analysis', 'statistics_unsupervised_pca', 'finite_features', 'statistics')]
    steps[-1]['tool_parameters'] = {'statistics_unsupervised_pca': {'view': 'scaled'}}
    return steps, diagnostic


@pytest.mark.parametrize('tool', ['ms_preprocessing_xcms', 'ms_preprocessing_mzmine'])
def test_legal_unexecuted_acquisition_to_matrix_chain_is_deferred_without_finite_facts(tmp_path, tool):
    steps, diagnostic = _fixture(tmp_path, tool)
    entries = [find_entry(step['stage'], step['tools'][0]) for step in steps]
    assert all(entries)
    assert all(artifact_compatible(left['primary_output']['artifact_type'], right['primary_input']['artifact_type'])
               for left, right in zip(entries, entries[1:]))
    original = deepcopy(diagnostic)
    assert finite_input_issues(steps, diagnostic, completed_keys={('conversion', 1)}) == []
    assert diagnostic == original
    assert diagnostic['preprocessing_facts']['feature_tables'] == []


@pytest.mark.parametrize('status,missing,nonfinite', [('unavailable', None, None), ('failed', None, None),
                                                    ('observed', 1, 0), ('observed', 0, 1)])
def test_existing_unusable_matrix_wins_over_pending_producer(tmp_path, status, missing, nonfinite):
    steps, diagnostic = _fixture(tmp_path)
    # Use the producer's output alias itself: never defer past its existing invalid output.
    diagnostic['preprocessing_facts']['feature_tables'] = [{'source': 'features', 'status': status, 'facts': {
        'missing_count': {'status': status, 'value': missing},
        'nonfinite_count': {'status': status, 'value': nonfinite}}}]
    # Direct consumer ensures actual missingness is not handled by a genuine pending imputer.
    steps[-1]['input_filename'] = 'features'
    assert finite_input_issues(steps, diagnostic, completed_keys={('conversion', 1)})


def test_completed_matrix_producer_without_output_is_not_pending(tmp_path):
    steps, diagnostic = _fixture(tmp_path)
    assert finite_input_issues(steps, diagnostic, completed_keys={('conversion', 1), ('future', 2)})


@pytest.mark.parametrize('fault', ['missing_file', 'failed_acquisition', 'unreadable_scan', 'missing_inventory',
                                 'unregistered_producer', 'peak_only_output', 'unregistered_imputer', 'wrong_input',
                                 'unknown_acquisition', 'failed_binding'])
def test_future_deferral_requires_real_observed_acquisition_and_registered_valid_edges(tmp_path, fault):
    steps, diagnostic = _fixture(tmp_path)
    record = diagnostic['data_inventory']['converted_acquisition'][0]
    if fault == 'missing_file':
        record['source'] = str(tmp_path / 'absent.mzML')
        diagnostic['artifact_bindings'][0]['files'] = [record['source']]
        diagnostic['data_inventory']['declared_artifacts']['value'][0]['source'] = record['source']
    elif fault == 'failed_acquisition':
        record['status'] = 'failed'
    elif fault == 'unreadable_scan':
        record['scan_facts'] = {'polarity': {'status': 'unavailable', 'reason': 'scan metadata unreadable: ParseError'}}
    elif fault == 'unknown_acquisition':
        record['status'] = 'unavailable'
    elif fault == 'failed_binding':
        diagnostic['artifact_bindings'][0]['success'] = False
    elif fault == 'missing_inventory':
        diagnostic['data_inventory']['declared_artifacts'] = {'status': 'unavailable', 'value': None}
    elif fault == 'unregistered_producer':
        steps[1]['tools'] = ['invented_extractor']
    elif fault == 'peak_only_output':
        steps[1]['tools'] = ['peak_detection_mzmine_gridmass']
    elif fault == 'unregistered_imputer':
        steps[2]['tools'] = ['statistical_analysis_sklearn']
    else:
        steps[1]['input_filename'] = 'unobserved_source'
    assert finite_input_issues(steps, diagnostic, completed_keys={('conversion', 1)})


def test_stage_name_alone_cannot_handle_actual_missing_matrix():
    steps = [_step(2, 'missing_value_imputation', 'statistical_analysis_sklearn', 'matrix', 'finite'),
             _step(3, 'statistical_analysis', 'statistical_analysis_sklearn', 'finite', 'statistics')]
    diagnostic = {'preprocessing_facts': {'feature_tables': [{'source': 'matrix', 'status': 'observed', 'facts': {
        'missing_count': {'status': 'observed', 'value': 1}, 'nonfinite_count': {'status': 'observed', 'value': 0}}}]}}
    assert finite_input_issues(steps, diagnostic)


def test_input_dependent_registered_matrix_output_uses_actual_upstream_types(tmp_path, monkeypatch):
    from plan import type_repair

    steps, diagnostic = _fixture(tmp_path)
    # The current public catalog has no standalone alignment entry. Keep this
    # generic graph-algorithm regression with an explicitly synthetic entry;
    # the preceding tests cover the actual public 01 -> 02 -> 03 edges.
    alignment_entry = {
        'keyword': 'fixture_alignment', 'stage': 'peak_alignment',
        'mcp_tools': ['fixture_alignment'], 'support_status': 'supported',
        'primary_input': {'parameter': 'input_dir', 'artifact_type': 'feature_table_directory'},
        'primary_output': {'parameter': 'output_dir', 'artifact_type': 'alignment_result_directory'},
        'input_dependent_outputs': [{'input_artifact_type': 'feature_table_directory',
                                     'artifact_type': 'aligned_feature_table_directory'}],
    }
    original_catalog = type_repair.catalog_entries()
    monkeypatch.setattr(type_repair, 'catalog_entries', lambda: [*original_catalog, alignment_entry])
    alignment = _step(3, 'peak_alignment', 'fixture_alignment', 'features', 'aligned')
    steps[2]['step_number'] = 4
    steps[2]['input_filename'] = 'aligned'
    steps[-1]['step_number'] = 5
    steps.insert(2, alignment)
    assert finite_input_issues(steps, diagnostic, completed_keys={('conversion', 1)}) == []
    # The same named producer cannot promise a matrix when its actual input
    # type does not activate the conditional output edge.
    alignment['input_filename'] = 'converted'
    assert finite_input_issues(steps, diagnostic, completed_keys={('conversion', 1)})


def test_registered_selected_producer_alias_is_preserved(tmp_path):
    steps, diagnostic = _fixture(tmp_path)
    steps[1].update(mode='comparison', selected_output_tool='ms_preprocessing_xcms')
    assert finite_input_issues(steps, diagnostic, completed_keys={('conversion', 1)}) == []
