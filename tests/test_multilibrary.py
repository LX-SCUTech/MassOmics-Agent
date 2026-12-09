"""Public tool boundary for explicit multi-library manifests."""
import json

import pandas as pd
import pytest

from src.tools.step10_library_matching import library_match_cosine_impl


def setup_inputs(tmp_path):
    query = tmp_path / 'query'
    query.mkdir()
    (query / 'differential_spectra.mgf').write_text(
        'BEGIN IONS\nFEATURE_ID=001\nPEPMASS=150\n40 30\n60 100\n80 20\nEND IONS\n')
    (query / 'differential_feature_table.csv').write_text('feature_id,mz\n001,150\n')
    return query


def spectrum(name='Compound', mode='Positive', precursor=150):
    return (f'Name: {name}\nPrecursorMZ: {precursor}\nIONMODE: {mode}\n'
            'INCHIKEY: ABC\nSMILES: CC\nComment: DB#=R1; origin=test\n'
            'Num Peaks: 3\n40 30\n60 100\n80 20\n\n')


def manifest(tmp_path, mode='positive'):
    (tmp_path / 'a.msp').write_text(spectrum())
    (tmp_path / 'b.msp').write_text(spectrum() + spectrum('Negative', 'Negative'))
    path = tmp_path / 'library.json'
    path.write_text(json.dumps({'schema_version': 1, 'name': 'test-union', 'ion_mode': mode,
        'libraries': [{'id': 'A', 'path': 'a.msp'}, {'id': 'B', 'path': 'b.msp'}]}))
    return path


def test_manifest_union_dedup_provenance_and_polarity(tmp_path):
    query = setup_inputs(tmp_path)
    path = manifest(tmp_path)
    out = tmp_path / 'result'
    library_match_cosine_impl(str(query), str(out), str(path), min_score=0.7)
    rows = pd.read_csv(out / 'library_match_cosine_result.csv', dtype={'feature_id': str})
    assert rows.feature_id.tolist() == ['001']
    assert rows['match'].tolist() == ['Compound']
    assert 'A' in rows.iloc[0].ref_sources and 'B' in rows.iloc[0].ref_sources
    audit = json.loads((out / 'reference_library_audit.json').read_text())
    assert audit['ion_mode'] == 'positive'
    assert len(audit['libraries']) == 2
    assert audit['deduplicated_spectra'] == 1
    assert audit['duplicates_removed'] == 1


@pytest.mark.parametrize('failure', ['missing', 'checksum', 'invalid_mode'])
def test_explicit_manifest_error_never_falls_back(tmp_path, failure):
    query = setup_inputs(tmp_path)
    path = manifest(tmp_path)
    data = json.loads(path.read_text())
    if failure == 'missing':
        data['libraries'][1]['path'] = 'absent.msp'
    elif failure == 'checksum':
        data['libraries'][0]['sha256'] = '0' * 64
    else:
        data['ion_mode'] = 'bogus'
    path.write_text(json.dumps(data))
    with pytest.raises((ValueError, FileNotFoundError)):
        library_match_cosine_impl(str(query), str(tmp_path / 'out'), str(path))


def test_plain_msp_keeps_existing_result_contract(tmp_path):
    query = setup_inputs(tmp_path)
    path = tmp_path / 'single.msp'
    path.write_text(spectrum())
    out = tmp_path / 'out'
    library_match_cosine_impl(str(query), str(out), str(path), min_score=0.7)
    rows = pd.read_csv(out / 'library_match_cosine_result.csv', dtype={'feature_id': str})
    assert rows.feature_id.tolist() == ['001']
    assert rows['match'].tolist() == ['Compound']
    assert rows.ref_id.tolist() == ['Compound']


def test_planner_lists_installed_manifest_without_changing_defaults(tmp_path, monkeypatch):
    from plan.planner import Planner
    from plan.planner_extension import _default_reference_library

    path = manifest(tmp_path)
    monkeypatch.setattr('plan.planner._local_library_root', lambda: tmp_path)
    monkeypatch.delenv('MOA_REFERENCE_LIBRARY', raising=False)
    ctx = object.__new__(Planner)._reference_library_ctx()
    assert str(path) in ctx
    assert 'positive' in ctx and '"id": "A"' in ctx and '"id": "B"' in ctx
    assert _default_reference_library().endswith('.msp')
    (tmp_path / 'b.msp').rename(tmp_path / 'b.unavailable')
    assert object.__new__(Planner)._reference_library_ctx() == ''


def test_report_and_plot_keep_multi_library_source(tmp_path):
    from agent_c.report_insights import collect_method_assessment, format_method_assessment
    from agent_c.scientific_plot_data import _load_annotations

    query = setup_inputs(tmp_path)
    path = manifest(tmp_path)
    out = tmp_path / 'Cosine'
    library_match_cosine_impl(str(query), str(out), str(path), min_score=0.7)
    result = out / 'library_match_cosine_result.csv'
    annotations = _load_annotations(result)
    assert 'A' in annotations.iloc[0].ref_sources
    assert annotations.iloc[0].annotation_source == 'A'
    assessment = collect_method_assessment({}, tmp_path)
    assert any(a['path'].endswith('reference_library_audit.json') for a in assessment['execution_audits'])
    report = format_method_assessment(assessment)
    assert 'A, B' in report and 'FDR' in report


def test_mcp_reference_path_reaches_manifest_engine(tmp_path):
    import asyncio

    from src.mcp_server.server import mcp

    query = setup_inputs(tmp_path)
    path = manifest(tmp_path)
    tool = mcp._tool_manager._tools['library_match_cosine']
    asyncio.run(tool.fn(input_dir=str(query), output_dir=str(tmp_path / 'registered'),
                        reference_path=str(path), min_score=0.7))
    assert (tmp_path / 'registered/reference_library_audit.json').is_file()


def test_manifest_filters_explicit_ei_and_dedups_reordered_peaks(tmp_path):
    query = setup_inputs(tmp_path)
    path = manifest(tmp_path)
    same = spectrum().replace('40 30\n60 100\n80 20', '80 20\n40 30\n60 100')
    ei = spectrum('EI').replace('Num Peaks:', 'INSTRUMENTTYPE: GC-EI\nNum Peaks:')
    (tmp_path / 'b.msp').write_text(same + ei)
    out = tmp_path / 'out'
    library_match_cosine_impl(str(query), str(out), str(path), min_score=0.7)
    frame = pd.read_csv(out / 'library_match_cosine_result.csv')
    assert len(frame) == 1
    sources = json.loads(frame.iloc[0].ref_sources)
    assert {s['library'] for s in sources} == {'A', 'B'}
    assert all(s['accession'] == 'R1' and s['name'] == 'Compound' for s in sources)


def test_placeholder_identity_does_not_collapse_distinct_names(tmp_path):
    query = setup_inputs(tmp_path)
    path = manifest(tmp_path)
    for name, compound in [('a', 'CompoundA'), ('b', 'CompoundB')]:
        (tmp_path / f'{name}.msp').write_text(spectrum(compound).replace('INCHIKEY: ABC', 'INCHIKEY: N/A')
                                           .replace('SMILES: CC', 'SMILES: N/A'))
    out = tmp_path / 'out'
    library_match_cosine_impl(str(query), str(out), str(path), min_score=0.7)
    assert len(pd.read_csv(out / 'library_match_cosine_result.csv')) == 2


def test_negative_manifest_and_malformed_file(tmp_path):
    query = setup_inputs(tmp_path)
    path = manifest(tmp_path, mode='negative')
    out = tmp_path / 'negative'
    library_match_cosine_impl(str(query), str(out), str(path), min_score=0.7)
    assert pd.read_csv(out / 'library_match_cosine_result.csv')['match'].tolist() == ['Negative']
    (tmp_path / 'a.msp').write_text('<html>download failed</html>')
    with pytest.raises(ValueError):
        library_match_cosine_impl(str(query), str(tmp_path / 'invalid'), str(path))


def test_manifest_precursor_index_preserves_gate_and_order():
    from src.tools.reference_library import PrecursorWindowIndex
    from src.tools.step10_library_matching import _precursor_filtered, _Spectrum

    refs = [_Spectrum(str(i), mz, [(30, 10)]) for i, mz in enumerate([100.02, 99.98, 100, 100.03])]
    for q in [100, 99.999999999, None, float('nan')]:
        query = _Spectrum('q', q, [])
        expected = [r.feature_id for r in refs if not _precursor_filtered(query, r, 0.02)]
        actual = [r.feature_id for r in PrecursorWindowIndex(refs, 0.02).candidates(q)]
        assert actual == expected


def spectrum_with_chemistry(formula, adduct='[M+H]+', name='Compound', precursor=150):
    """同 identity/前体/峰，但显式 formula/adduct 可不同 → 测化学兼容去重。"""
    return (f'Name: {name}\nPrecursorMZ: {precursor}\nIONMODE: Positive\n'
            f'FORMULA: {formula}\nPRECURSORTYPE: {adduct}\n'
            'INCHIKEY: ABC\nSMILES: CC\nComment: DB#=R1; origin=test\n'
            'Num Peaks: 3\n40 30\n60 100\n80 20\n\n')


def _write_manifest(tmp_path, library_paths, mode='positive'):
    path = tmp_path / 'chem_library.json'
    path.write_text(json.dumps({'schema_version': 1, 'name': 'chem-union', 'ion_mode': mode,
        'libraries': [{'id': f'L{i}', 'path': p} for i, p in enumerate(library_paths)]}))
    return path


def test_manifest_same_chemistry_still_merges_synonym_names(tmp_path):
    """同一化学声明 + 不同化合物名/inchi 相同 → 仍按 identity 合并（同义词不判冲突）。"""
    query = setup_inputs(tmp_path)
    (tmp_path / 'a.msp').write_text(spectrum_with_chemistry('C6H12O2', name='CompoundA'))
    (tmp_path / 'b.msp').write_text(spectrum_with_chemistry('C6H12O2', name='CompoundB'))
    path = _write_manifest(tmp_path, ['a.msp', 'b.msp'])
    out = tmp_path / 'out'
    library_match_cosine_impl(str(query), str(out), str(path), min_score=0.7)
    frame = pd.read_csv(out / 'library_match_cosine_result.csv')
    assert len(frame) == 1
    sources = json.loads(frame.iloc[0].ref_sources)
    assert {s['library'] for s in sources} == {'L0', 'L1'}
    audit = json.loads((out / 'reference_library_audit.json').read_text())
    assert audit['dedup_policy_version'] == '2'
    assert audit['chemical_conflicts'] == 0


def test_manifest_chemical_conflict_keeps_distinct_and_marks_unknown(tmp_path):
    """同谱同前体但显式 formula 冲突：保留 distinct 并标 metadata_conflict/unknown，
    不能分别择其中符合 query 者当可靠。"""
    query = setup_inputs(tmp_path)
    (tmp_path / 'a.msp').write_text(spectrum_with_chemistry('C6H12O2', name='CompoundA'))
    (tmp_path / 'b.msp').write_text(spectrum_with_chemistry('C7H14O2', name='CompoundB'))
    path = _write_manifest(tmp_path, ['a.msp', 'b.msp'])
    out = tmp_path / 'out'
    library_match_cosine_impl(str(query), str(out), str(path), min_score=0.7)
    assert len(pd.read_csv(out / 'library_match_cosine_result.csv')) == 0
    unverified = pd.read_csv(out / 'library_match_cosine_candidate_unverified.csv')
    assert len(unverified) == 2
    assert unverified['ref_id'].nunique() == 2
    assert set(unverified['mass_status']) == {'metadata_conflict'}
    assert set(unverified['reason']) == {'library_metadata_conflict'}
    assert set(unverified['evidence_type']) == {'metadata_conflict_candidate'}
    conflicts = pd.read_csv(out / 'reference_library_chemical_conflicts.csv')
    assert len(conflicts) == 2
    assert conflicts['spectral_group'].nunique() == 1
    assert set(conflicts['formula']) == {'C6H12O2', 'C7H14O2'}
    audit = json.loads((out / 'reference_library_audit.json').read_text())
    assert audit['chemical_conflicts'] == 1
    assert audit['conflict_spectra'] == 2
    assert audit['duplicates_removed'] == 0


def test_manifest_adduct_conflict_keeps_records_distinct(tmp_path):
    query = setup_inputs(tmp_path)
    (tmp_path / 'a.msp').write_text(spectrum_with_chemistry('C6H12O2', adduct='[M+H]+'))
    (tmp_path / 'b.msp').write_text(spectrum_with_chemistry('C6H12O2', adduct='[M+Na]+'))
    path = _write_manifest(tmp_path, ['a.msp', 'b.msp'])
    out = tmp_path / 'out'
    library_match_cosine_impl(str(query), str(out), str(path), min_score=0.7)
    assert len(pd.read_csv(out / 'library_match_cosine_result.csv')) == 0
    unverified = pd.read_csv(out / 'library_match_cosine_candidate_unverified.csv')
    assert len(unverified) == 2
    assert set(unverified['mass_status']) == {'metadata_conflict'}
    audit = json.loads((out / 'reference_library_audit.json').read_text())
    assert audit['chemical_conflicts'] == 1
    provenance = pd.read_csv(out / 'reference_provenance.csv')
    assert set(provenance['adduct']) == {'[M+H]+', '[M+Na]+'}


def test_theoretical_mode_metadata_conflict_marked_unknown(tmp_path):
    query = setup_inputs(tmp_path)
    (tmp_path / 'a.msp').write_text(spectrum_with_chemistry('C6H12O2'))
    (tmp_path / 'b.msp').write_text(spectrum_with_chemistry('C7H14O2'))
    path = _write_manifest(tmp_path, ['a.msp', 'b.msp'])
    out = tmp_path / 'theoretical'
    library_match_cosine_impl(
        str(query), str(out), str(path), min_score=0.7,
        precursor_mass_policy='theoretical', precursor_ppm_tolerance=10.0,
    )
    assert len(pd.read_csv(out / 'library_match_cosine_result.csv')) == 0
    unverified = pd.read_csv(out / 'library_match_cosine_candidate_unverified.csv')
    assert set(unverified['mass_status']) == {'metadata_conflict'}
    assert all('conflicting' in str(v) for v in unverified['metadata_conflict_reason'])
    query_audit = pd.read_csv(out / 'library_match_cosine_query_audit.csv')
    assert query_audit.iloc[0]['status'] == 'unverified_only'
    assert int(query_audit.iloc[0]['n_metadata_conflicts']) == 2


def test_theoretical_index_uses_theory_not_record_value(tmp_path):
    """库值舍入正例必须经理论索引保留；可计算冲突排除。"""
    from src.tools.reference_library import TheoreticalPrecursorIndex
    from src.tools.step10_library_matching import _Spectrum

    rounded = _Spectrum('rounded', 319.0, [(1, 1)], formula='C15H10O8', adduct='[M+H]+', ionmode='positive')
    conflicting = _Spectrum('conflict', 106.05, [(1, 1)], formula='C3H7NO3', adduct='[M+H]+', ionmode='positive')
    index = TheoreticalPrecursorIndex([rounded, conflicting], ppm_tolerance=10.0, da_tolerance=0.02)
    kept = index.candidates(319.04478)
    assert [ref.feature_id for ref, _theory, _err in kept] == ['rounded']
    conflicts = index.screening_candidates(106.06557)
    assert [ref.feature_id for ref, _theory, _err in conflicts] == ['conflict']
