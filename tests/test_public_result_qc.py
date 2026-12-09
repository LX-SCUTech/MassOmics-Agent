"""Actual public result adapters and QC; synthetic files are labelled fixtures."""
import asyncio
import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from src.module_handoff import normalize_callable_result
from src.quality_engine import run_quality_checks


MUM_RESULT = 'enrichment_analysis_mummichog_result.csv'
MUM_SUMMARY = 'enrichment_analysis_mummichog_summary.txt'
MUM_DIAGNOSTIC = 'mummichog_sig_mz.txt'
MUM_HEADER = 'pathway,pathway_size,overlap_size,overlap_ratio,pvalue,padj,overlap_empirical_compounds,overlap_features\n'
NATIVE = 'feature_table_mzmine_full.csv'
MATRIX = 'id,mz,rt,datafile:sample.mzML:area\n17,123.45,1,1000\n'


def _frontdoor(directory, public='ms_preprocessing_mzmine', operation=None):
    from src.mcp_server.registrations.frontdoors import _result
    from src.tool_catalog import CATALOG_ENTRIES, resolve_dispatch_route
    selectors = {'operation': operation} if operation else {}
    entry = next(entry for entry in CATALOG_ENTRIES if public in entry['mcp_tools'])
    route = resolve_dispatch_route(entry, selectors)
    implementation = route['implementation']
    return json.loads(_result(public, route['legacy_tool'], str(directory),
        implementation['module'], implementation['callable'], {},
        backend_tool=route['backend_tool'], **selectors))


@pytest.mark.parametrize('check', ['feature_table.csv >=1 rows',
    "feature_table_mzmine_full.csv contains columns 'FeatureID', 'RT', 'MZ', 'Intensity'"])
def test_public_mzmine_preserves_native_role_and_actual_semantic_columns(tmp_path, check):
    (tmp_path / NATIVE).write_text(MATRIX)
    result = _frontdoor(tmp_path)
    before = copy.deepcopy(result)
    qc = run_quality_checks(result, check)
    assert qc['passed'], qc['issues']
    assert qc['metrics']['target_csv'] == NATIVE
    assert result == before
    assert result['tool'] == 'ms_preprocessing_mzmine'


@pytest.mark.parametrize('operation', ['classical_network', 'fbmn'])
@pytest.mark.parametrize('kind', ['edges', 'nodes'])
def test_public_gnps_network_operations_keep_only_their_real_file_aliases(tmp_path, operation, kind):
    (tmp_path / f'fbmn_{kind}.csv').write_text('id,value\n001,1\n')
    result = _frontdoor(tmp_path, 'identification_gnps', operation)
    qc = run_quality_checks(result, f'network.{kind}.csv >=1 rows', params={'operation': operation})
    assert qc['passed'], qc['issues']
    assert qc['metrics']['target_csv'] == f'fbmn_{kind}.csv'
    assert result['tool'] == 'identification_gnps'


@pytest.mark.parametrize('public,operation', [('ms_preprocessing_mzmine', None), ('identification_gnps', 'fbmn')])
@pytest.mark.parametrize('invalid', ['missing-identity', 'backend-mismatch', 'implementation-mismatch', 'caller-only-backend'])
def test_public_aliases_do_not_trust_free_form_backend_metadata(tmp_path, public, operation, invalid):
    (tmp_path / NATIVE).write_text(MATRIX)
    (tmp_path / 'fbmn_edges.csv').write_text('id,value\n001,1\n')
    result = _frontdoor(tmp_path, public, operation)
    params = {'operation': operation} if operation else {}
    if invalid in {'missing-identity', 'caller-only-backend'}:
        result.pop('backend_identity')
    elif invalid == 'backend-mismatch':
        result['backend_identity']['backend_tool'] = 'unrelated'
    else:
        result['implementation'] = 'src.tools.unrelated.fake'
    if invalid == 'caller-only-backend':
        params.update(backend='data_preprocessing_mzmine', backend_tool='FBMN',
                      legacy_tool='molecular_networking_fbmn')
        result['backend_tool'] = 'data_preprocessing_mzmine'
    check = 'feature_table.csv exists' if operation is None else 'network.edges.csv exists'
    qc = run_quality_checks(result, check, params=params)
    assert not qc['passed']
    assert qc['rule_hits']['R4'] is False


@pytest.mark.parametrize('operation', ['library_search', 'annotation_propagation', 'unknown', 'library_match'])
def test_gnps_other_or_retired_operations_cannot_borrow_network_aliases(tmp_path, operation):
    (tmp_path / 'fbmn_edges.csv').write_text('id,value\n001,1\n')
    result = _frontdoor(tmp_path, 'identification_gnps', 'fbmn')
    result['backend_identity']['operation'] = operation
    assert not run_quality_checks(result, 'network.edges.csv exists', params={'operation': operation})['passed']


def test_gnps_executor_operation_must_match_result_identity(tmp_path):
    (tmp_path / 'fbmn_edges.csv').write_text('id,value\n001,1\n')
    result = _frontdoor(tmp_path, 'identification_gnps', 'fbmn')
    assert not run_quality_checks(result, 'network.edges.csv exists', params={'operation': 'classical_network'})['passed']


@pytest.mark.parametrize('case', ['exact-empty', 'custom-target', 'threshold', 'ambiguous',
                                  'missing-samples', 'invented-column', 'actual-na', 'missing-file'])
def test_public_mzmine_retains_strict_file_schema_and_quantity_checks(tmp_path, case):
    content = MATRIX
    if case == 'missing-samples':
        content = 'id,mz,rt\n17,123.45,1\n'
    if case == 'actual-na':
        content = MATRIX.replace(',1000\n', ',\n')
    (tmp_path / NATIVE).write_text(content)
    check = 'feature_table.csv >=1 rows'
    if case == 'exact-empty':
        (tmp_path / 'feature_table.csv').write_text('id,mz,rt\n')
    elif case == 'custom-target':
        check = 'required_custom.csv exists'
    elif case == 'threshold':
        check = 'feature_table.csv >=100 rows'
    elif case == 'ambiguous':
        (tmp_path / 'feature_table_mzmine_other.csv').write_text(MATRIX)
    elif case == 'missing-samples':
        check = "feature_table.csv contains column 'Intensity'"
    elif case == 'invented-column':
        check = "feature_table.csv contains column 'invented_column'"
    elif case == 'actual-na':
        check = 'feature_table.csv >=1 rows no missing'
    result = _frontdoor(tmp_path)
    if case == 'missing-file':
        result['files_created'][0]['path'] = 'missing.csv'
    qc = run_quality_checks(result, check)
    assert not qc['passed'], qc
    if case == 'exact-empty':
        assert qc['metrics']['target_csv'] == 'feature_table.csv'
    if case == 'actual-na':
        assert qc['rule_hits']['R6'] is False


def test_public_mzmine_generic_matrix_keeps_complete_ms1_view(tmp_path):
    (tmp_path / NATIVE).write_text(MATRIX)
    (tmp_path / 'feature_table_mzmine_full_quant_full.csv').write_text(MATRIX)
    qc = run_quality_checks(_frontdoor(tmp_path), 'feature_table.csv exists')
    assert qc['passed'], qc['issues']
    assert qc['metrics']['target_csv'] == NATIVE


def _normalized_mummichog_fixture(tmp_path, *, empty_sig=True):
    from src.mcp_server.registrations.pathway_enrichment import _pathway_result
    from src.run_directories import create_run_directory
    root = Path(create_run_directory(tmp_path))
    (root / MUM_RESULT).write_text(MUM_HEADER)
    (root / MUM_DIAGNOSTIC).write_text('' if empty_sig else '100.0')
    (root / MUM_SUMMARY).write_text('tool: enrichment_analysis_mummichog\n'
        'implementation: fixture-only result adapter proof\nresult_rows: 0\n'
        f'note: sig_mz={0 if empty_sig else 1}, fixture-only\n')
    payload = json.loads(_pathway_result('pathway_enrichment_mummichog', str(root), {}))
    return root, normalize_callable_result(payload, output_dir=str(root), before={})


def _record(result, name):
    return next(entry for entry in result['files_created'] if Path(entry['path']).name == name)


def _replace_fixture_file(root, result, name, text):
    path = root / name
    path.write_text(text)
    entry = _record(result, name)
    entry.update(size_bytes=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    if name == MUM_SUMMARY:
        result['summary_contents'][name] = text[:3000]


@pytest.mark.parametrize('empty_sig', [False, True], ids=['min-gs-filtered', 'no-significant-mz'])
def test_mummichog_normalizer_preserves_actual_summary_and_bounded_zero_role(tmp_path, empty_sig):
    root, result = _normalized_mummichog_fixture(tmp_path, empty_sig=empty_sig)
    assert result['summary_contents'][MUM_SUMMARY] == (root / MUM_SUMMARY).read_text()[:3000]
    qc = run_quality_checks(result, "pathway_enrichment.csv exists; summary contains 'result_rows: 0'")
    assert qc['passed'], qc['issues']
    assert qc['rule_hits']['R3'] and qc['rule_hits']['R7']
    for requirement in ['pathway_enrichment.csv >=1 rows', 'pathway_enrichment.csv non-empty']:
        strict = run_quality_checks(result, requirement)
        assert strict['passed'] is False
        assert strict['rule_hits']['R4'] is False


@pytest.mark.parametrize('invalid', ['unpublished-summary', 'missing-summary', 'empty-summary',
    'wrong-directory', 'wrong-output-root', 'wrong-tool', 'missing-result-rows',
    'nonzero-result-rows', 'duplicate-result-rows', 'duplicate-tool', 'metadata-summary-only',
    'summary-hash', 'result-hash', 'diagnostic-hash', 'missing-diagnostic',
    'wrong-diagnostic-directory', 'sig-one', 'sig-ten', 'missing-sig', 'duplicate-sig',
    'empty-main', 'missing-main', 'unpublished-main', 'nonempty-diagnostic', 'diagnostic-size-metadata',
    'malformed-header', 'actual-row-mismatch', 'metadata-row-mismatch',
    'metadata-column-mismatch', 'other-empty', 'hidden-empty', 'other-tool', 'cosine-evidence'])
def test_public_mummichog_zero_proof_rejects_forged_or_inconsistent_artifacts(tmp_path, invalid):
    root, result = _normalized_mummichog_fixture(tmp_path)
    summary = (root / MUM_SUMMARY).read_text()
    if invalid == 'unpublished-summary':
        result['files_created'] = [item for item in result['files_created'] if Path(item['path']).name != MUM_SUMMARY]
    elif invalid == 'missing-summary':
        _record(result, MUM_SUMMARY)['path'] = str(root / 'absent-summary.txt')
    elif invalid == 'empty-summary':
        _replace_fixture_file(root, result, MUM_SUMMARY, '')
    elif invalid == 'wrong-directory':
        _record(result, MUM_SUMMARY)['directory'] = str(tmp_path)
    elif invalid == 'wrong-output-root':
        result['result']['output_dir'] = str(tmp_path)
    elif invalid == 'wrong-tool':
        _replace_fixture_file(root, result, MUM_SUMMARY, summary.replace('tool: enrichment_analysis_mummichog', 'tool: unrelated'))
    elif invalid == 'missing-result-rows':
        _replace_fixture_file(root, result, MUM_SUMMARY, summary.replace('result_rows: 0\n', ''))
    elif invalid == 'nonzero-result-rows':
        _replace_fixture_file(root, result, MUM_SUMMARY, summary.replace('result_rows: 0', 'result_rows: 1'))
    elif invalid == 'duplicate-result-rows':
        _replace_fixture_file(root, result, MUM_SUMMARY, summary + 'result_rows: 1\n')
    elif invalid == 'duplicate-tool':
        _replace_fixture_file(root, result, MUM_SUMMARY, summary + 'tool: unrelated\n')
    elif invalid == 'metadata-summary-only':
        _replace_fixture_file(root, result, MUM_SUMMARY, 'unrelated actual summary\n')
        result['summary_contents'][MUM_SUMMARY] = summary
    elif invalid.endswith('-hash'):
        name = {'summary-hash': MUM_SUMMARY, 'result-hash': MUM_RESULT, 'diagnostic-hash': MUM_DIAGNOSTIC}[invalid]
        _record(result, name)['sha256'] = '0' * 64
    elif invalid == 'missing-diagnostic':
        result['files_created'] = [item for item in result['files_created'] if Path(item['path']).name != MUM_DIAGNOSTIC]
    elif invalid == 'wrong-diagnostic-directory':
        _record(result, MUM_DIAGNOSTIC)['directory'] = str(tmp_path)
    elif invalid in {'sig-one', 'sig-ten', 'missing-sig', 'duplicate-sig'}:
        replacement = {'sig-one': 'sig_mz=1', 'sig-ten': 'sig_mz=10',
                       'missing-sig': 'count=0', 'duplicate-sig': 'sig_mz=0; sig_mz=1'}[invalid]
        _replace_fixture_file(root, result, MUM_SUMMARY, summary.replace('sig_mz=0', replacement))
    elif invalid == 'empty-main':
        _replace_fixture_file(root, result, MUM_RESULT, '')
    elif invalid == 'missing-main':
        _record(result, MUM_RESULT)['path'] = str(root / 'absent-main.csv')
    elif invalid == 'unpublished-main':
        result['files_created'] = [item for item in result['files_created'] if Path(item['path']).name != MUM_RESULT]
    elif invalid == 'nonempty-diagnostic':
        _replace_fixture_file(root, result, MUM_DIAGNOSTIC, '100.0')
    elif invalid == 'diagnostic-size-metadata':
        _record(result, MUM_DIAGNOSTIC)['size_bytes'] = 5
    elif invalid == 'malformed-header':
        _replace_fixture_file(root, result, MUM_RESULT, 'pathway,unrelated\n')
    elif invalid == 'actual-row-mismatch':
        _replace_fixture_file(root, result, MUM_RESULT, MUM_HEADER + 'P1,2,1,0.5,0.1,0.2,C00001,001\n')
    elif invalid == 'metadata-row-mismatch':
        result['csv_summaries'][MUM_RESULT]['row_count'] = 1
    elif invalid == 'metadata-column-mismatch':
        result['csv_summaries'][MUM_RESULT]['columns'] = ['pathway', 'pvalue']
    elif invalid in {'other-empty', 'hidden-empty'}:
        extra = root / 'unrelated.txt'; extra.write_text('')
        result['files_created'].append({'path': str(extra), 'directory': str(root),
            'size_bytes': 5 if invalid == 'hidden-empty' else 0})
    elif invalid == 'other-tool':
        result['tool'] = 'pathway_enrichment_gsea'
    elif invalid == 'cosine-evidence':
        _replace_fixture_file(root, result, MUM_SUMMARY, 'actual_mode=cosine\n')
    qc = run_quality_checks(result)
    assert qc['passed'] is False, (invalid, qc)
    # A forged positive metadata row count must not bypass the explicit bound.
    assert run_quality_checks(result, 'pathway_enrichment.csv >=1 rows')['passed'] is False


@pytest.mark.parametrize('empty_sig', [False, True], ids=['min-gs-filtered', 'no-significant-mz'])
def test_actual_public_mummichog_python_producer_reaches_qc_without_manual_summary(tmp_path, monkeypatch, empty_sig):
    from src.tools.pathway_enrichment import _enrichment as producer
    from src.mcp_server.server import mcp
    from src.run_directories import create_run_directory
    from src.mcp_server.registrations._legacy_result import _format_tool_result
    source = tmp_path / 'synthetic-statistical-result.csv'
    source.write_text('feature_id,mz,pvalue,statistic,kegg_id\n'
                      f'001,100,{0.9 if empty_sig else 0.01},0.1,C00001\n'
                      '002,200,0.8,0.2,C00002\n')
    which = producer.shutil.which
    find_spec = importlib.util.find_spec
    monkeypatch.setattr(producer.shutil, 'which', lambda name, *a, **k: None if name == 'mummichog' else which(name, *a, **k))
    monkeypatch.setattr(importlib.util, 'find_spec', lambda name, *a, **k: None if name == 'mummichog' else find_spec(name, *a, **k))
    monkeypatch.setattr(producer, '_load_compound_pathway', lambda: (
        {'C00001': {'P-fixture'}, 'C00002': {'P-fixture'}},
        {'P-fixture': {'C00001', 'C00002'}}))
    root = Path(create_run_directory(tmp_path))
    parameters = {'min_gs': 1 if empty_sig else 3, 'n_perm': 3}
    raw = asyncio.run(mcp._tool_manager._tools['pathway_enrichment_mummichog'].fn(
        input_dir=str(source), output_dir=str(root), parameters=parameters))
    payload = json.loads(raw)
    assert payload['tool'] == 'pathway_enrichment_mummichog'
    legacy = json.loads(_format_tool_result('enrichment_analysis_mummichog', [str(root)]))
    old_qc = run_quality_checks(legacy)
    assert old_qc['passed'] is (not empty_sig)
    result = normalize_callable_result(payload, output_dir=str(root), before={})
    qc = run_quality_checks(result, "pathway_enrichment.csv exists; summary contains 'result_rows: 0'",
                            params={'output_dir': str(root), 'parameters': parameters})
    assert qc['passed'], qc['issues']
    assert result['csv_summaries'][MUM_RESULT]['row_count'] == 0
    assert result['summary_contents'][MUM_SUMMARY] == (root / MUM_SUMMARY).read_text()[:3000]
    assert ('sig_mz=0' in result['summary_contents'][MUM_SUMMARY]) is empty_sig
    assert ((root / MUM_DIAGNOSTIC).stat().st_size == 0) is empty_sig
    assert not run_quality_checks(result, 'pathway_enrichment.csv >=1 rows')['passed']


DIFF_SELECTED = 'differential_selection_selected.csv'
DIFF_BACKGROUND = 'differential_selection_statistics.csv'
DIFF_AUDIT = 'differential_selection_audit.json'


def _actual_differential_result(tmp_path, *, zero=True, untestable=False):
    """Actual public wrapper/algorithm; deterministic synthetic values, no algorithm mocks."""
    import numpy as np
    import pandas as pd
    from src.mcp_server.server import mcp
    from src.run_directories import create_run_directory
    source = tmp_path / 'synthetic-input'; source.mkdir()
    low = np.array([10., 11., 12., 9., 10.5, 11.5])
    high = np.array([40., 44., 38., 42., 45., 39.])
    values = np.array([np.r_[low, high], np.r_[low, low],
                       np.ones(12) if untestable else np.r_[low + 5, low + 5],
                       np.r_[low + 100, low + 101]])
    samples = [f'S{i:02d}' for i in range(12)]
    frame = pd.DataFrame(values, columns=samples)
    frame.insert(0, 'feature_id', ['001', '002', '003', '004'])
    frame.insert(1, 'mz', [100., 150., 200., 250.])
    frame.insert(2, 'rt', [30., 60., 90., 120.])
    frame.to_csv(source / 'feature_table_filtered_imputed.csv', index=False)
    metadata = source / 'metadata.csv'
    pd.DataFrame({'Sample': samples, 'Group': ['A'] * 6 + ['B'] * 6,
                  'Role': ['sample'] * 12}).to_csv(metadata, index=False)
    root = Path(create_run_directory(tmp_path))
    raw = asyncio.run(mcp._tool_manager._tools['statistics_differential_selection'].fn(
        input_dir=str(source), output_dir=str(root), metadata_csv=str(metadata),
        contrast_id='B_vs_A', contrast='A vs B', fc_definition='log2_mean_ratio',
        fdr_method='benjamini_hochberg', test_method='welch_t', use_fdr=True,
        use_fc_threshold=True, pvalue_threshold=.05, padj_threshold=1e-12 if zero else .05,
        log2fc_threshold=.58, intensity_scale='linear peak area'))
    payload = json.loads(raw)
    return root, normalize_callable_result(payload, output_dir=str(root), before={})


def _write_differential_audit(root, result, audit):
    result['result']['audit'] = copy.deepcopy(audit)
    _replace_fixture_file(root, result, DIFF_AUDIT, json.dumps(audit))


def _write_differential_table(root, result, name, frame):
    _replace_fixture_file(root, result, name, frame.to_csv(index=False))
    result['csv_summaries'][name] = {'row_count': len(frame), 'columns': frame.columns.tolist()}


@pytest.mark.parametrize('zero', [False, True], ids=['selected-with-empty-down', 'zero-selected'])
def test_actual_differential_public_producer_selects_primary_with_legal_zero_proof(tmp_path, zero):
    import pandas as pd
    root, result = _actual_differential_result(tmp_path, zero=zero)
    audit = result['result']['audit']
    assert (audit['n_selected'] == 0) is zero
    assert audit['n_features_total'] == 4
    assert pd.read_csv(root / 'differential_selection_down.csv').empty
    assert Path(result['primary_artifact']) == root / DIFF_SELECTED
    qc = run_quality_checks(result)
    assert qc['passed'], qc['issues']
    assert qc['metrics']['target_csv'] == DIFF_SELECTED
    assert qc['metrics']['target_csv_rows'] == audit['n_selected']
    explicit = run_quality_checks(result, f'{DIFF_SELECTED} exists')
    assert explicit['passed'], explicit['issues']
    assert run_quality_checks(result, f'{DIFF_BACKGROUND} >=1 rows')['passed']
    assert not run_quality_checks(result, 'required_custom.csv exists')['passed']
    if zero:
        for text in [f'{DIFF_SELECTED} >=1 rows', f'{DIFF_SELECTED} non-empty']:
            strict = run_quality_checks(result, text)
            assert not strict['passed'] and not strict['rule_hits']['R4']
    else:
        # An explicit empty directional target retains its conservative bound.
        assert not run_quality_checks(result, 'differential_selection_down.csv >=1 rows')['passed']


def test_actual_zero_selection_preserves_untestable_background(tmp_path):
    root, result = _actual_differential_result(tmp_path, untestable=True)
    audit = result['result']['audit']
    assert audit['n_untestable'] == 1
    assert audit['untestable_feature_ids'] == ['003']
    qc = run_quality_checks(result)
    assert qc['passed'], qc['issues']
    assert (root / DIFF_BACKGROUND).is_file()


def test_selection_zero_role_does_not_confuse_significant_with_vip_selected_fixture(tmp_path):
    """QC evidence fixture only; does not claim a VIP model was executed."""
    from src.table_contracts import read_table
    root, result = _actual_differential_result(tmp_path, zero=False)
    background = read_table(root / DIFF_BACKGROUND)
    assert result['result']['audit']['n_significant'] > 0
    background['selected'] = False
    background['vip'] = .1
    _write_differential_table(root, result, DIFF_BACKGROUND, background)
    _write_differential_table(root, result, DIFF_SELECTED, background.iloc[0:0])
    audit = copy.deepcopy(result['result']['audit'])
    audit.update(n_selected=0, selection_rule='statistics_and_vip', vip_threshold=1.,
                 vip_operator='>=', vip_source='explicit-QC-evidence-fixture',
                 selection_rule_text='significant AND finite VIP comparison')
    _write_differential_audit(root, result, audit)
    qc = run_quality_checks(result)
    assert qc['passed'], qc['issues']
    assert audit['n_significant'] > audit['n_selected']


@pytest.mark.parametrize('selection_rule', ['statistics', 'unknown_rule', 'statistics_only'])
def test_differential_qc_rejects_false_zero_or_unknown_selection_rule(tmp_path, selection_rule):
    """Corrupt actual nonzero outputs while keeping published hashes and counts coherent."""
    from src.table_contracts import read_table
    root, result = _actual_differential_result(tmp_path, zero=False)
    valid = run_quality_checks(result)
    assert valid['passed'], valid['issues']
    audit = copy.deepcopy(result['result']['audit'])
    assert audit['n_selected'] == audit['n_significant'] > 0
    background = read_table(root / DIFF_BACKGROUND)
    background['selected'] = False
    _write_differential_table(root, result, DIFF_BACKGROUND, background)
    _write_differential_table(root, result, DIFF_SELECTED, background.iloc[0:0])
    audit.update(n_selected=0, selection_rule=selection_rule)
    _write_differential_audit(root, result, audit)
    for expectation in ['', f'{DIFF_SELECTED} exists', f'{DIFF_BACKGROUND} >=1 rows']:
        qc = run_quality_checks(result, expectation)
        assert not qc['passed'], (selection_rule, expectation, qc)
        assert not qc['rule_hits']['R4']


@pytest.mark.parametrize('invalid', ['missing-main', 'unpublished-main', 'bad-main-header',
    'main-hash', 'background-hash', 'audit-hash', 'missing-audit', 'unpublished-audit',
    'audit-status', 'audit-selected-count', 'audit-total-count', 'audit-boolean-count',
    'audit-significant-count', 'audit-untestable-count', 'audit-method', 'audit-retained',
    'background-selected-marker', 'background-status', 'metadata-row', 'metadata-columns',
    'wrong-directory', 'wrong-audit-output', 'inline-only-audit', 'redirected-primary',
    'duplicate-main', 'main-actual-rows', 'empty-background'])
def test_differential_zero_requires_actual_main_background_and_consistent_audit(tmp_path, invalid):
    from src.table_contracts import read_table
    root, result = _actual_differential_result(tmp_path)
    audit = copy.deepcopy(result['result']['audit'])
    if invalid == 'missing-main':
        _record(result, DIFF_SELECTED)['path'] = str(root / 'absent-main.csv')
    elif invalid == 'unpublished-main':
        result['files_created'] = [entry for entry in result['files_created'] if Path(entry['path']).name != DIFF_SELECTED]
    elif invalid == 'bad-main-header':
        _replace_fixture_file(root, result, DIFF_SELECTED, 'feature_id,unrelated\n')
    elif invalid.endswith('-hash'):
        name = {'main-hash': DIFF_SELECTED, 'background-hash': DIFF_BACKGROUND, 'audit-hash': DIFF_AUDIT}[invalid]
        _record(result, name)['sha256'] = '0' * 64
    elif invalid == 'missing-audit':
        _record(result, DIFF_AUDIT)['path'] = str(root / 'absent-audit.json')
    elif invalid == 'unpublished-audit':
        result['files_created'] = [entry for entry in result['files_created'] if Path(entry['path']).name != DIFF_AUDIT]
    elif invalid.startswith('audit-'):
        changes = {'audit-status': {'status': 'unknown'},
                   'audit-selected-count': {'n_selected': 1},
                   'audit-total-count': {'n_features_total': 5},
                   'audit-boolean-count': {'n_selected': False},
                   'audit-significant-count': {'n_significant': 1},
                   'audit-untestable-count': {'n_untestable': 1},
                   'audit-method': {'statistics_implementation': 'unrelated.method'},
                   'audit-retained': {'all_features_retained_in_background': False}}
        audit.update(changes[invalid]); _write_differential_audit(root, result, audit)
    elif invalid in {'background-selected-marker', 'background-status'}:
        frame = read_table(root / DIFF_BACKGROUND)
        frame.loc[0, 'selected' if invalid == 'background-selected-marker' else 'selection_status'] = True if invalid == 'background-selected-marker' else 'significant'
        _write_differential_table(root, result, DIFF_BACKGROUND, frame)
    elif invalid == 'metadata-row':
        result['csv_summaries'][DIFF_SELECTED]['row_count'] = 1
    elif invalid == 'metadata-columns':
        result['csv_summaries'][DIFF_SELECTED]['columns'] = ['feature_id', 'pvalue']
    elif invalid == 'wrong-directory':
        _record(result, DIFF_BACKGROUND)['directory'] = str(tmp_path)
    elif invalid == 'wrong-audit-output':
        audit['outputs']['selected'] = str(root / DIFF_BACKGROUND)
        _write_differential_audit(root, result, audit)
    elif invalid == 'inline-only-audit':
        result['result']['audit']['n_features_total'] = 5
    elif invalid == 'redirected-primary':
        result['primary_artifact'] = str(root / DIFF_BACKGROUND)
    elif invalid == 'duplicate-main':
        result['files_created'].append(copy.deepcopy(_record(result, DIFF_SELECTED)))
    elif invalid == 'main-actual-rows':
        _write_differential_table(root, result, DIFF_SELECTED, read_table(root / DIFF_BACKGROUND).iloc[:1])
    elif invalid == 'empty-background':
        _write_differential_table(root, result, DIFF_BACKGROUND, read_table(root / DIFF_BACKGROUND).iloc[0:0])
    qc = run_quality_checks(result)
    assert not qc['passed'], (invalid, qc)
    assert not qc['rule_hits']['R4']
    assert not run_quality_checks(result, f'{DIFF_SELECTED} >=1 rows')['passed']
    # Explicit background cannot conceal an invalid method publication.
    assert not run_quality_checks(result, f'{DIFF_BACKGROUND} >=1 rows')['passed']


def test_differential_normalizer_cannot_borrow_background_when_main_absent(tmp_path):
    from src.run_directories import create_run_directory
    root = Path(create_run_directory(tmp_path))
    (root / DIFF_BACKGROUND).write_text('feature_id,pvalue\n001,0.1\n')
    payload = {'tool': 'statistics_differential_selection', 'execution_kind': 'python_callable',
               'result': {'audit': {'output_dir': str(root), 'outputs': {'selected': str(root / DIFF_SELECTED)}}}}
    with pytest.raises(ValueError, match='selected'):
        normalize_callable_result(payload, output_dir=str(root), before={})


def test_other_method_cannot_borrow_differential_zero_role(tmp_path):
    _, result = _actual_differential_result(tmp_path)
    result['tool'] = 'other-method'
    assert not run_quality_checks(result, f'{DIFF_SELECTED} exists')['passed']
