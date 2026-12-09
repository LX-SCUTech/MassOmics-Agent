"""Runtime finite-input guards use active nested statistics and observed files."""
from copy import deepcopy

import pytest

from plan.diagnostic import build_scientific_diagnostic, finite_input_issues
from plan.type_repair import find_entry


@pytest.mark.parametrize('invalid_cell,observed_fact', [('', 'missing_count'), ('inf', 'nonfinite_count')])
def test_active_nested_statistics_reject_observed_nonfinite_matrix(tmp_path, invalid_cell, observed_fact):
    tool = 'statistics_unsupervised_pca'
    entry = find_entry('statistical_analysis', tool)
    assert entry['support_status'] == 'supported'
    assert entry['module_methods'][tool]['file'] == 'src/tools/statistics/unsupervised/pca.py'
    table = tmp_path / 'feature_table.csv'
    step = {'step_number': 8, 'phase': 'statistics', 'stage': 'statistical_analysis',
            'tools': [tool], 'input_filename': str(table), 'output_filename': 'pca_scores',
            'tool_parameters': {tool: {'view': 'scaled', 'feature_ids': ['f1', 'f2'],
                                       'feature_namespace': 'offline:runtime_guard'}}}

    def observed(cell):
        table.write_text('feature_id,mz,rt_med,S1,S2,S3,S4\n'
                         f'f1,100.1,20,1,{cell},3,4\n'
                         'f2,200.2,40,2,3,4,5\n')
        return build_scientific_diagnostic(run_id='offline_guard', phase_id='prepared',
                                          data_path=str(table), artifacts=[str(table)])

    finite = observed('2')
    assert finite_input_issues([step], finite) == []
    diagnostic = observed(invalid_cell)
    record = next(row for row in diagnostic['preprocessing_facts']['feature_tables']
                  if row['source'] == str(table))
    if invalid_cell == 'inf':
        # The input contract rejects Inf before claiming normalized observations.
        assert record['status'] == 'failed'
        assert record['facts']['raw_nonfinite_count']['value'] > 0
        assert record['facts'][observed_fact]['status'] == 'failed'
    else:
        assert record['facts'][observed_fact]['value'] > 0
    before = deepcopy(diagnostic)
    issues = finite_input_issues([step], diagnostic)
    assert len(issues) == 1 and issues[0]['step'] == 8 and issues[0]['tool'] == tool
    assert diagnostic == before


@pytest.mark.parametrize('tool', ['pre_statistics_qc_pipeline', 'pre_statistics_batch_pipeline'])
def test_current_pre_statistics_defers_missing_only_on_its_pending_dependency(tool):
    source = '/observed/feature_table.csv'
    diagnostic = {'preprocessing_facts': {'feature_tables': [{
        'source': source, 'status': 'observed', 'facts': {
            'missing_count': {'status': 'observed', 'value': 1},
            'nonfinite_count': {'status': 'observed', 'value': 0}}}]}}
    preparation = {'step_number': 1, 'phase': 'p', 'stage': 'statistical_analysis',
                   'tools': [tool], 'input_filename': source, 'output_filename': 'prepared',
                   'tool_parameters': {tool: {'metadata_csv': '/observed/metadata.csv',
                                              'contrast_id': 'A_vs_B'}}}
    consumer = {'step_number': 2, 'phase': 'p', 'stage': 'statistical_analysis',
                'tools': ['statistics_supervised_pls_da'], 'input_filename': 'prepared',
                'output_filename': 'scores'}
    assert finite_input_issues([preparation, consumer], diagnostic) == []
    unrelated = deepcopy(consumer)
    unrelated['input_filename'] = source
    assert [row['step'] for row in finite_input_issues([preparation, unrelated], diagnostic)] == [2]
    assert finite_input_issues([preparation, consumer], diagnostic, completed_keys={('p', 1)})
    for status, missing, nonfinite in [('observed', 1, 1), ('failed', None, None),
                                      ('unavailable', None, None)]:
        invalid = deepcopy(diagnostic)
        record = invalid['preprocessing_facts']['feature_tables'][0]
        record['status'] = status
        record['facts'] = {name: {'status': status, 'value': value}
                           for name, value in [('missing_count', missing), ('nonfinite_count', nonfinite)]}
        assert finite_input_issues([preparation, consumer], invalid)
