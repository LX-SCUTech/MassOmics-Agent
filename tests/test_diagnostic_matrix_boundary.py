"""Quantitative diagnostics and finite-input guard share explicit artifact boundaries."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from plan.diagnostic import build_scientific_diagnostic


def _quant(tmp_path, *, values=(1.0, 2.0), internal_standard=False):
    tmp_path.mkdir(parents=True, exist_ok=True)
    ids = ['001', '002'] + (['IS'] if internal_standard else [])
    frame = pd.DataFrame({'feature_id': ids, 'S1': [values[0], 3.0] + ([10.0] if internal_standard else []),
                          'S2': [values[1], 4.0] + ([20.0] if internal_standard else [])})
    path = tmp_path / 'feature_table.csv'
    frame.to_csv(path, index=False)
    schema = {'schema_version': 1, 'orientation': 'feature_by_sample',
              'feature_id_column': 'feature_id', 'sample_columns': ['S1', 'S2'],
              'feature_roles': {fid: 'internal_standard' if fid == 'IS' else 'measurement' for fid in ids},
              'metadata_columns': [], 'coordinates': None,
              'provenance': {'quantity': 'signal_ratio', 'intensity_scale': 'linear',
                             'feature_entity': {'type': 'unknown', 'source': 'unknown', 'evidence_ref': ''}}}
    (tmp_path / 'quantitative_matrix.schema.json').write_text(json.dumps(schema))
    return path


def _record(diag, path):
    return next(record for record in diag['preprocessing_facts']['feature_tables']
                if Path(record['source']).resolve() == path.resolve())


@pytest.mark.parametrize('internal_standard', [False, True])
def test_quantitative_sidecar_counts_real_measurements_without_mass_or_rt(tmp_path, internal_standard):
    path = _quant(tmp_path, internal_standard=internal_standard)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='p', artifacts=[str(path)])
    record = _record(diagnostic, path)
    assert record['status'] == 'observed', record
    assert record['role'] == 'quantitative_matrix'
    assert record['facts']['n_features']['value'] == 2
    assert record['facts']['n_samples']['value'] == 2
    assert record['facts']['missing_count']['value'] == 0
    assert record['facts']['nonfinite_count']['value'] == 0
    contract = record['facts']['matrix_contract']['value']
    assert contract['feature_ids'] == ['001', '002']
    assert contract['feature_entity']['type'] == 'unknown'
    assert contract['coordinate_availability'] == {'mz': False, 'rt_med': False}
    assert contract['internal_standard_ids'] == (['IS'] if internal_standard else [])
    assert record['facts']['qc_rsd']['status'] == 'unavailable'
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()


def test_quantitative_missing_is_observed_and_provenance_is_auxiliary(tmp_path):
    path = _quant(tmp_path, values=(float('nan'), 0))
    auxiliary = path.parent / '_provenance' / 'source_matrix.csv'
    auxiliary.parent.mkdir()
    auxiliary.write_text('sample,clinical\nA,NA\n')
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='p', artifacts=[str(path), str(auxiliary)])
    assert len(diagnostic['preprocessing_facts']['feature_tables']) == 1
    facts = _record(diagnostic, path)['facts']
    assert facts['missing_count']['value'] == 1
    assert facts['zero_count']['value'] == 1
    assert facts['missing_fraction']['value'] == 0.25


def test_peak_without_mapping_stays_strict_and_inf_is_failed(tmp_path):
    plain = tmp_path / 'feature_table.csv'
    plain.write_text('feature_id,S1,S2\n001,1,2\n')
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='p', artifacts=[str(plain)])
    assert _record(diagnostic, plain)['status'] == 'failed'
    quant = _quant(tmp_path / 'quant', values=(float('inf'), 2))
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='p', artifacts=[str(quant)])
    record = _record(diagnostic, quant)
    assert record['status'] == 'failed'
    assert record['facts']['raw_nonfinite_count']['value'] == 1
    assert record['facts']['missing_count']['value'] is None


def _step(number, source, output, stage='statistical_analysis'):
    tool = 'feature_filtering_and_missing_value_imputation_knn' if stage == 'missing_value_imputation' else 'statistical_analysis_simca'
    return {'step_number': number, 'phase': 'p', 'stage': stage, 'tools': [tool],
            'input_filename': source, 'output_filename': output}


def _facts(source, missing=0, nonfinite=0, status='observed'):
    return {'source': source, 'status': status, 'facts': {
        'missing_count': {'value': missing, 'status': status},
        'nonfinite_count': {'value': nonfinite, 'status': status}}}


def _guard(steps, diagnostic, completed=()):
    from plan.diagnostic import finite_input_issues
    return finite_input_issues(steps, diagnostic, completed_keys=set(completed))


def test_guard_binds_exact_input_and_manifest_alias_not_other_branches(tmp_path):
    good = tmp_path / 'good' / 'feature_table.csv'
    bad = tmp_path / 'bad' / 'feature_table.csv'
    diagnostic = {'preprocessing_facts': {'feature_tables': [_facts(str(bad), missing=10), _facts(str(good))]},
                  'artifact_bindings': [{'logical_name': 'finite_branch', 'output_dir': str(good.parent),
                                         'files': [str(good)]}]}
    assert _guard([_step(2, 'finite_branch', 'stats')], diagnostic) == []
    assert _guard([_step(2, str(good.parent), 'stats')], diagnostic) == []
    assert _guard([_step(2, str(bad), 'stats')], diagnostic)
    assert _guard([_step(2, 'unknown_matrix', 'stats')], diagnostic)


@pytest.mark.parametrize('status,missing,nonfinite', [('unavailable', None, None), ('failed', None, None),
                                                    ('observed', 1, 0), ('observed', 0, 1)])
def test_guard_does_not_upgrade_unknown_missing_or_inf(status, missing, nonfinite):
    diagnostic = {'preprocessing_facts': {'feature_tables': [_facts('/data/matrix.csv', missing, nonfinite, status)]}}
    assert _guard([_step(2, '/data/matrix.csv', 'stats')], diagnostic)


def test_only_dependency_imputation_can_satisfy_pending_finite_input():
    diagnostic = {'preprocessing_facts': {'feature_tables': [_facts('/raw/table.csv', missing=1)]}}
    unrelated = _step(1, '/other/table.csv', 'other_finite', 'missing_value_imputation')
    assert _guard([unrelated, _step(2, '/raw/table.csv', 'stats')], diagnostic)
    related = _step(1, '/raw/table.csv', 'finite', 'missing_value_imputation')
    assert _guard([related, _step(2, 'finite', 'stats')], diagnostic) == []
    assert _guard([related, _step(2, 'finite', 'stats')], diagnostic, [('p', 1)])


def test_manifest_quantitative_declaration_is_bound_not_guessed(tmp_path):
    path = _quant(tmp_path)
    manifest = {'artifacts': [{'logical_name': 'normalized', 'output_dir': str(path.parent),
                               'files': [str(path)], 'feature_views': [{'path': str(path),
                                                                        'kind': 'statistics_input'}]}]}
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='p', artifacts=[str(path)],
                                             artifact_manifest=manifest)
    assert diagnostic['artifact_bindings'][0]['logical_name'] == 'normalized'
    assert _guard([_step(2, 'normalized', 'stats')], diagnostic) == []


def test_pending_imputation_cannot_repair_unknown_or_schema_failed_source():
    pending = _step(1, '/unknown/table.csv', 'finite', 'missing_value_imputation')
    diagnostic = {'preprocessing_facts': {'feature_tables': [_facts('/failed/table.csv', None, None, 'failed')]}}
    assert _guard([pending, _step(2, 'finite', 'stats')], diagnostic)
    pending['input_filename'] = '/failed/table.csv'
    assert _guard([pending, _step(2, 'finite', 'stats')], diagnostic)


def test_invalid_sidecar_never_falls_back_to_peak_contract(tmp_path):
    path = _quant(tmp_path)
    sidecar = path.parent / 'quantitative_matrix.schema.json'
    schema = json.loads(sidecar.read_text())
    schema['feature_roles']['001'] = 'unclassified'
    sidecar.write_text(json.dumps(schema))
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='p', artifacts=[str(path)])
    record = _record(diagnostic, path)
    assert record['status'] == 'failed'
    assert 'resolve_quantitative_matrix' in record['error']
    assert record['facts']['missing_count']['value'] is None


def test_sample_by_feature_clinical_metadata_not_counted_as_measurements(tmp_path):
    path = tmp_path / 'author.csv'
    path.write_text('Sample,Age,analyte,IS\nS1,NA,3,100\nS2,60,4,100\n')
    schema = {'schema_version': 1, 'orientation': 'sample_by_feature', 'sample_id_column': 'Sample',
              'feature_columns': ['analyte', 'IS'], 'metadata_columns': ['Age'],
              'feature_roles': {'analyte': 'measurement', 'IS': 'internal_standard'}}
    (tmp_path / 'quantitative_matrix.schema.json').write_text(json.dumps(schema))
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='p', artifacts=[str(path)])
    record = _record(diagnostic, path)
    assert record['status'] == 'observed'
    assert record['facts']['n_features']['value'] == 1
    assert record['facts']['missing_count']['value'] == 0
    assert record['facts']['matrix_contract']['value']['quantity'] == 'unknown'


def test_differential_statistics_table_is_not_an_invalid_peak_matrix(tmp_path):
    path = tmp_path / 'differential_feature_table.csv'
    path.write_text('feature_id,vip,statistic,pvalue,padj,log2fc,significant\nf1,1.3,2.4,0.02,0.04,1.1,True\n')
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='stats', artifacts=[str(path)])
    assert diagnostic['preprocessing_facts']['feature_tables'] == []
    records = diagnostic['exploration_facts']['statistical_outputs']
    assert records[0]['role'] == 'feature_statistics'
    assert records[0]['facts']['n_features']['value'] == 1
    assert not any('Missing required column: mz' in item for item in diagnostic['limitations'])


def test_missing_coordinates_measurement_table_with_vip_stays_invalid(tmp_path):
    path = tmp_path / 'feature_table.csv'
    path.write_text('feature_id,vip,S1,S2\nf1,1.3,1.0,2.0\n')
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='stats', artifacts=[str(path)])
    assert _record(diagnostic, path)['status'] == 'failed'


def test_manifest_measurement_view_without_sidecar_uses_declared_real_axes(tmp_path):
    path = tmp_path / '_provenance' / 'statistical_input_features.csv'
    path.parent.mkdir()
    path.write_text('feature_id,S1,S2\n001,1.0,2.0\n002,3.0,4.0\n')
    view = {'path': str(path), 'kind': 'statistics_input', 'feature_ids': ['001', '002'],
            'sample_ids': ['S1', 'S2'], 'feature_namespace': 'real:source',
            'quantity': 'unknown', 'intensity_scale': 'unknown',
            'feature_entity': {'type': 'unknown', 'source': 'unknown', 'evidence_ref': ''}}
    (path.parent / 'feature_views.json').write_text(json.dumps({'views': [view]}))
    manifest = {'artifacts': [{'logical_name': 'stats', 'output_dir': str(tmp_path),
                               'files': [str(path)], 'feature_views': [view]}]}
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='stats', artifacts=[str(path)],
                                             artifact_manifest=manifest)
    record = _record(diagnostic, path)
    assert record['status'] == 'observed'
    assert record['facts']['missing_count']['value'] == 0
    assert record['facts']['matrix_contract']['value']['feature_namespace'] == 'real:source'
    assert record['facts']['matrix_contract']['value']['feature_ids'] == ['001', '002']


def test_manifest_axis_declaration_mismatch_is_failed_not_inferred(tmp_path):
    path = tmp_path / 'statistical_input_features.csv'
    path.write_text('feature_id,S1,S2\n001,1,2\n')
    manifest = {'artifacts': [{'logical_name': 'stats', 'output_dir': str(tmp_path), 'files': [str(path)],
                               'feature_views': [{'path': str(path), 'kind': 'statistics_input',
                                                  'feature_ids': ['002'], 'sample_ids': ['S1', 'S2']}]}]}
    diagnostic = build_scientific_diagnostic(run_id='r', phase_id='stats', artifacts=[str(path)],
                                             artifact_manifest=manifest)
    assert _record(diagnostic, path)['status'] == 'failed'


def test_manifest_statistical_auxiliary_outputs_do_not_claim_measurement_finiteness(tmp_path):
    outputs = {
        'oplsda_loadings.csv': 'feature_id,p1\nf1,0.4\n',
        'heatmap_top_vip_matrix.csv': 'feature_id,S1,S2\nf1,0.2,0.3\n',
        'oplsda_scores.csv': 'sample,t1,to1\nS1,0.2,0.4\n',
        'ropls_runtime_info.txt': 'ropls_version=1.38.0\n',
    }
    paths=[]
    for name,text in outputs.items():
        path=tmp_path/name
        path.write_text(text)
        paths.append(str(path))
    manifest={'artifacts':[{'logical_name':'statistics', 'producer_stage':'statistical_analysis:1:SIMCA',
                             'files':paths,'output_dir':str(tmp_path)}]}
    diagnostic=build_scientific_diagnostic(run_id='r',phase_id='statistics',artifacts=paths,
                                           artifact_manifest=manifest)
    assert diagnostic['preprocessing_facts']['feature_tables']==[]
    assert not any('Missing required column' in value for value in diagnostic['limitations'])
    assert _guard([_step(2,'statistics','next_model')],diagnostic)
    assert diagnostic['preprocessing_facts']['feature_counts']['status']=='unavailable'


def test_statistical_manifest_does_not_hide_actual_invalid_peak_table(tmp_path):
    path=tmp_path/'feature_table.csv'
    path.write_text('feature_id,S1,S2\nf1,1,2\n')
    manifest={'artifacts':[{'logical_name':'statistics','producer_stage':'statistical_analysis:1:SIMCA',
                             'files':[str(path)],'output_dir':str(tmp_path)}]}
    diagnostic=build_scientific_diagnostic(run_id='r',phase_id='statistics',artifacts=[str(path)],
                                           artifact_manifest=manifest)
    assert _record(diagnostic,path)['status']=='failed'


def test_unscoped_or_unmeasured_count_cannot_prove_actual_input_finite():
    unscoped = {'preprocessing_facts': {'feature_tables': [{'facts': {
        'missing_count': {'status': 'observed', 'value': 0}}}]}}
    assert _guard([_step(2, '/actual/matrix.csv', 'stats')], unscoped)
    incomplete = {'preprocessing_facts': {'feature_tables': [{'source': '/actual/matrix.csv', 'facts': {
        'missing_count': {'status': 'observed', 'value': 0}}}]}}
    assert _guard([_step(2, '/actual/matrix.csv', 'stats')], incomplete)


@pytest.mark.parametrize('sample_ids', [['S1', 'S1'], ['S1', {'invalid': 'S2'}]])
def test_invalid_manifest_axes_are_reported_failed_without_crashing(tmp_path, sample_ids):
    path=tmp_path/'statistical_input_features.csv'
    path.write_text('feature_id,S1,S2\nf1,1,2\n')
    manifest={'artifacts':[{'logical_name':'stats','files':[str(path)],'output_dir':str(tmp_path),
        'feature_views':[{'path':str(path),'kind':'statistics_input','feature_ids':['f1'],
                           'sample_ids':sample_ids}]}]}
    diagnostic=build_scientific_diagnostic(run_id='r',phase_id='p',artifacts=[str(path)],
                                           artifact_manifest=manifest)
    record=_record(diagnostic,path)
    assert record['status']=='failed'
    assert 'manifest measurement' in record['error']
    assert record['facts']['missing_count']['value'] is None
