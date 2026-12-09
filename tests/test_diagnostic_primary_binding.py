"""Observed matrix identity follows B's primary contract, including dual views."""
from copy import deepcopy
import hashlib
from pathlib import Path

import pandas as pd
import pytest

from plan.diagnostic import build_scientific_diagnostic, finite_input_issues, materialized_source_bindings


def _case(tmp_path, *, fault=None):
    root = tmp_path / 'xcms'
    root.mkdir()
    full = root / 'feature_table.csv'
    frame = pd.DataFrame({'feature_id': ['001', '002'], 'mz': [100., 200.], 'rt_med': [10., 20.],
                          'S1.mzML': [1., float('nan')], 'S2.mzML': [2., 4.]})
    if fault == 'collision':
        frame['S1.raw'] = [1., 2.]
    if fault == 'inf':
        frame.loc[0, 'S1.mzML'] = float('inf')
    frame.to_csv(full, index=False)
    ms1 = root / 'feature_table_ms1.csv'
    ms1.write_bytes(full.read_bytes())
    paired = root / 'feature_table_ms2.csv'
    frame.iloc[:1].to_csv(paired, index=False)
    if fault == 'bad_primary':
        full.write_text('feature_id,mz,rt_med,S1.mzML,S2.mzML\n001,broken,10,1,2\n')
    view = {'kind': 'statistics_input', 'path': str(full), 'feature_ids': ['001', '002'],
            'sample_ids': ['S1', 'S2'], 'feature_namespace': 'current:xcms'}
    if fault == 'identity':
        view['sample_ids'] = ['S1', 'unrelated']
    logical = str(tmp_path / 'approved_output')
    files = [str(p) for p in (full, ms1, paired)]
    manifest = {'artifacts': [{'logical_name': logical, 'producer_stage': 'feature_detection:2:XCMS',
        'tool_name': 'ms_preprocessing_xcms', 'output_dir': str(root), 'files': files,
        'feature_views': [view]}]}
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='phase_1', artifacts=files,
                                            artifact_manifest=manifest)
    steps = [dict(step_number=2, phase='phase_1', stage='feature_detection',
                  tools=['ms_preprocessing_xcms'], input_filename='converted', output_filename=logical),
             dict(step_number=3, phase='phase_2', stage='statistical_analysis',
                  tools=['pre_statistics_qc_pipeline'], input_filename=logical,
                  output_filename='future_imputed', tool_parameters={
                      'pre_statistics_qc_pipeline': {'recipe': 'qc_rlsc_v1', 'knn_neighbors': 5}}),
             dict(step_number=4, phase='phase_2', stage='statistical_analysis',
                  tools=['statistics_supervised_pls_da'], input_filename='future_imputed', output_filename='stats',
                  tool_parameters={'statistics_supervised_pls_da': {'parameters': {'contrast_id': 'A_vs_B', 'comparison_groups': ['A', 'B']}}})]
    return full, ms1, paired, logical, diagnostic, steps


def test_peak_manifest_normalized_ids_preserve_real_headers_and_missingness(tmp_path):
    full, _, _, _, diagnostic, _ = _case(tmp_path)
    record = next(r for r in diagnostic['preprocessing_facts']['feature_tables'] if r['source'] == str(full))
    assert record['status'] == 'observed' and record['role'] == 'feature_table'
    assert record['facts']['sample_names']['value'] == ['S1', 'S2']
    assert record['facts']['missing_count']['value'] == 1
    assert 'S1.mzML' in pd.read_csv(full).columns
    assert not (full.parent / 'quantitative_matrix.schema.json').exists()


def test_exact_files_bind_themselves_and_directory_uses_runtime_primary(tmp_path):
    full, ms1, paired, logical, diagnostic, _ = _case(tmp_path)
    bindings = materialized_source_bindings(diagnostic)
    for file in (full, ms1, paired):
        assert bindings[str(file)]['sources'] == [str(file)]
        assert bindings[str(file)]['source_path'] == str(file)
    for alias in (logical, str(full.parent)):
        assert bindings[alias]['sources'] == [str(full)]
        assert bindings[alias]['status'] == 'observed'


def test_completed_primary_to_real_future_imputer_defers_without_inventing_facts(tmp_path):
    full, _, _, _, diagnostic, steps = _case(tmp_path)
    original = deepcopy(diagnostic)
    digest = hashlib.sha256(full.read_bytes()).hexdigest()
    assert finite_input_issues(steps, diagnostic, completed_keys={('phase_1', 2)}) == []
    assert diagnostic == original and hashlib.sha256(full.read_bytes()).hexdigest() == digest
    direct = deepcopy(steps)
    direct[-1]['input_filename'] = str(full)
    assert finite_input_issues(direct, diagnostic, completed_keys={('phase_1', 2)})
    renamed = deepcopy(steps)
    renamed[0]['output_filename'] = renamed[1]['input_filename'] = str(tmp_path / 'llm_new_name')
    assert finite_input_issues(renamed, diagnostic, completed_keys={('phase_1', 2)})


@pytest.mark.parametrize('fault', ['collision', 'identity', 'inf', 'bad_primary'])
def test_failed_canonical_is_not_hidden_by_readable_siblings(tmp_path, fault):
    full, _, _, logical, diagnostic, steps = _case(tmp_path, fault=fault)
    primary = next(r for r in diagnostic['preprocessing_facts']['feature_tables'] if r['source'] == str(full))
    assert primary['status'] == 'failed'
    bindings = materialized_source_bindings(diagnostic)
    assert bindings[logical]['status'] == 'binding_conflict'
    assert finite_input_issues(steps, diagnostic, completed_keys={('phase_1', 2)})


@pytest.mark.parametrize('fault', ['namespace', 'producer', 'failed_producer', 'undeclared_primary', 'no_primary'])
def test_alias_never_combines_unrelated_or_ambiguous_matrices(tmp_path, fault):
    full, ms1, paired, logical, diagnostic, steps = _case(tmp_path)
    if fault == 'namespace':
        diagnostic['artifact_bindings'][0]['feature_views'].append({
            'path': str(paired), 'feature_namespace': 'other:namespace', 'kind': 'statistics_input'})
    elif fault == 'producer':
        other = deepcopy(diagnostic['artifact_bindings'][0])
        other['producer_stage'] = 'feature_detection:another:XCMS'
        diagnostic['artifact_bindings'].append(other)
    elif fault == 'failed_producer':
        diagnostic['artifact_bindings'][0]['success'] = False
    elif fault == 'undeclared_primary':
        diagnostic['artifact_bindings'][0]['files'].remove(str(full))
        diagnostic['preprocessing_facts']['feature_tables'] = [r for r in
            diagnostic['preprocessing_facts']['feature_tables'] if r['source'] != str(full)]
    else:
        # Remove canonical without deleting: the two remaining views have no
        # registered primary filename; runtime must reject the ambiguity.
        full.rename(tmp_path / 'retained_primary.csv')
        diagnostic['artifact_bindings'][0]['files'].remove(str(full))
        diagnostic['preprocessing_facts']['feature_tables'] = [r for r in
            diagnostic['preprocessing_facts']['feature_tables'] if r['source'] != str(full)]
    assert materialized_source_bindings(diagnostic)[logical]['status'] == 'binding_conflict'
    assert finite_input_issues(steps, diagnostic, completed_keys={('phase_1', 2)})


@pytest.mark.parametrize('field,value', [('status', 'failed'), ('success', False)])
def test_manifest_failure_fact_survives_observation_and_blocks_binding(tmp_path, field, value):
    full, ms1, paired, logical, _, steps = _case(tmp_path)
    manifest = {'artifacts': [{'logical_name': logical, 'output_dir': str(full.parent),
        'producer_stage': 'feature_detection:2:XCMS', 'tool_name': 'ms_preprocessing_xcms',
        'files': [str(full), str(ms1), str(paired)], field: value,
        'feature_views': [{'path': str(full), 'kind': 'statistics_input',
            'feature_ids': ['001', '002'], 'sample_ids': ['S1', 'S2'],
            'feature_namespace': 'current:xcms'}]}]}
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='phase_1',
        artifacts=[str(full), str(ms1), str(paired)], artifact_manifest=manifest)
    assert diagnostic['artifact_bindings'][0][field] == value
    # Existing readable bytes remain observed; failed producer identity prevents
    # them from becoming the selected input through an alias or an exact file.
    record = next(r for r in diagnostic['preprocessing_facts']['feature_tables'] if r['source'] == str(full))
    assert record['status'] == 'observed' and record['facts']['missing_count']['value'] == 1
    bindings = materialized_source_bindings(diagnostic)
    assert bindings[logical]['status'] == bindings[str(full)]['status'] == 'binding_conflict'
    assert finite_input_issues(steps, diagnostic, completed_keys={('phase_1', 2)})
