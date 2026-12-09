"""New public frontdoors preserve operation-specific planning and actual handoffs."""
import asyncio
import copy
import json
from pathlib import Path

import pandas as pd
import pytest

from src.tool_catalog import CATALOG_ENTRIES
from src.type_planner import effective_entry, output_artifacts


def _entry(name):
    return next(entry for entry in CATALOG_ENTRIES if name in entry['mcp_tools'])


def _plan(name, parameters, inputs):
    entry = _entry(name)
    plan = {'goal': 'actual public module handoff', 'tool_selection_version': 1, 'steps': [{
        'step_number': 1, 'stage': entry['stage'], 'module': entry['module'], 'tools': [name],
        'tool_parameters': {name: parameters}, 'input_filename': inputs, 'output_filename': 'result'}]}
    from plan.tool_decisions import refresh_tool_decisions
    refresh_tool_decisions(plan)
    decision = plan['method_trace']['tool_decisions'][0]
    decision.update(decision_reason='Exercise the explicitly selected actual producer on this fixture',
                    evidence_sufficiency='limited', data_facts=['Fixture inputs are explicit local files'])
    return plan


@pytest.mark.parametrize('operation,primary,additional,output', [
    ('library_search', 'input_dir', [], 'annotated_compound_directory'),
    ('classical_network', 'input_mgf', [], 'molecular_network_directory'),
    ('fbmn', 'input_mgf', ['input_feature_table'], 'molecular_network_directory'),
    ('annotation_propagation', 'network_edges_csv', ['network_nodes_csv'], 'enhanced_molecular_network_directory'),
])
def test_selected_operation_has_only_its_actual_artifact_contract(operation, primary, additional, output):
    from plan.type_repair import endpoints
    entry = _entry('identification_gnps')
    before = copy.deepcopy(entry)
    parameters = {'operation': operation}
    selected = effective_entry(entry, parameters)
    assert selected['primary_input']['parameter'] == primary
    assert [port['parameter'] for port in endpoints(entry, parameters)] == [primary, *additional]
    assert output_artifacts(entry, parameters) == {output}
    assert entry == before


@pytest.mark.parametrize('selection', [{}, {'operation': 'unknown'}, {'operation': 'library_match', 'method': 'cosine'}])
def test_unselected_or_retired_operation_has_no_outputs(selection):
    from plan.runtime_capabilities import inspect_tool
    entry = _entry('identification_gnps')
    with pytest.raises(ValueError):
        effective_entry(entry, selection)
    assert output_artifacts(entry, selection) == set()
    assert inspect_tool('identification_gnps', parameters=selection).status == ('unknown' if not selection else 'unavailable')


def test_nested_export_contract_preserves_chosen_mzmine_workflow():
    from plan.type_repair import _params_enabling_conditional_outputs
    entry = _entry('ms_preprocessing_mzmine')
    assert 'mgf_file' not in output_artifacts(entry, {'parameters': {'workflow': 'legacy', 'export_ms2': True}})
    assert 'mgf_file' in output_artifacts(entry, {'parameters': {'workflow': 'official', 'export_ms2': True}})
    required = [{'artifact_type': 'mgf_file', 'step': 2, 'tool': 'identification_gnps'}]
    assert _params_enabling_conditional_outputs(entry, {'parameters': {'workflow': 'legacy'}}, set(), required) is None
    supplied = {'parameters': {'workflow': 'official', 'min_feature_height': 123.}}
    enabled = _params_enabling_conditional_outputs(entry, supplied, set(), required)
    assert enabled['parameters']['workflow'] == 'official'
    assert enabled['parameters']['export_ms2'] is True
    assert enabled['parameters']['min_feature_height'] == 123.
    assert 'export_ms2' not in supplied['parameters']


@pytest.mark.parametrize('backend,database,namespace', [
    ('metaboanalyst_style', 'kegg', 'statistical_result_directory'),
    ('clusterprofiler', 'kegg', 'annotated_compound_directory'),
    ('clusterprofiler', 'hmdb', 'annotated_compound_directory'),
    ('clusterprofiler', 'biocyc', 'annotated_compound_directory'),
    ('reactome', 'reactome', 'annotated_compound_directory'),
])
def test_ora_selection_uses_explicit_database_contract(backend, database, namespace):
    selected = effective_entry(_entry('pathway_enrichment_ora'), {'backend': backend, 'database': database})
    assert selected['primary_input']['artifact_type'] == namespace
    assert selected['legacy_tool'] not in {name for entry in CATALOG_ENTRIES for name in entry['mcp_tools']}


def test_ora_missing_explicit_resource_is_unavailable_before_backend_probe(tmp_path):
    from plan.runtime_capabilities import inspect_resources
    capability = inspect_resources('pathway_enrichment_ora', parameters={
        'backend': 'clusterprofiler', 'database': 'hmdb',
        'parameters': {'hmdb_pathway_tsv': str(tmp_path / 'missing.tsv')}})
    assert capability.status == 'unavailable'
    assert any('不存在' in reason or 'Missing' in reason or 'missing' in reason for reason in capability.reasons)


@pytest.mark.parametrize('retired', ['data_preprocessing_xcms', 'library_match_cosine',
    'molecular_networking_fbmn', 'statistics_validation_subject_permutation'])
def test_retired_public_names_reject_adapter_requests(retired, tmp_path):
    from src.massomics_adapter import adapt_massomics_plan
    from src.tool_registry import get_tool_registry
    plan = _plan('identification_gnps', {'operation': 'classical_network'}, str(tmp_path))
    # Old plan protocol remains readable, but cannot reactivate retired names.
    plan['tool_selection_version'] = 0
    plan.pop('method_trace')
    plan['steps'][0]['stage'] = ('feature_detection' if retired.startswith('data_preprocessing_')
                                else 'network_analysis' if retired.startswith('molecular_networking_')
                                else 'statistical_analysis' if retired.startswith('statistics_') else 'library_matching')
    plan['steps'][0].pop('module')
    plan['steps'][0]['tools'] = [retired]
    plan['steps'][0]['tool_parameters'] = {retired: {}}
    with pytest.raises(ValueError):
        adapt_massomics_plan(plan, data_path=str(tmp_path), registry=get_tool_registry())


def test_fbmn_adapter_binds_two_inputs_and_preserves_scientific_envelope(tmp_path):
    from src.massomics_adapter import adapt_massomics_plan
    from src.tool_registry import get_tool_registry
    mgf, matrix = tmp_path / 'spectra.mgf', tmp_path / 'feature_table.csv'
    mgf.write_text('BEGIN IONS\nTITLE=001\nSCANS=001\nPEPMASS=100\n50 10\nEND IONS\n')
    matrix.write_text('feature_id,mz,rt_med,S1,S2\n001,100,60,10,20\n')
    plan = _plan('identification_gnps', {'operation': 'fbmn', 'parameters': {'fragment_tol': .017}}, [str(mgf), str(matrix)])
    stage = adapt_massomics_plan(plan, data_path=str(mgf), registry=get_tool_registry())[0]
    assert stage.parameters['input_mgf'] == str(mgf)
    assert stage.parameters['input_feature_table'] == str(matrix)
    assert stage.parameters['parameters'] == {'fragment_tol': .017}
    assert 'input_dir' not in stage.parameters


def test_public_xcms_preflight_writes_nested_parameters_and_never_injects_retired_tool(tmp_path):
    from agent_b.preflight import _inject_xcms_requirements, _inject_differential_extraction
    plan = _plan('ms_preprocessing_xcms', {}, str(tmp_path))
    plan['steps'].append(_plan('identification_sirius', {}, 'result')['steps'][0])
    _inject_xcms_requirements(plan, plan['steps'], data_path=str(tmp_path), metadata_path='')
    values = plan['steps'][0]['tool_parameters']['ms_preprocessing_xcms']
    assert values['parameters']['extract_ms2'] is True
    assert 'extract_ms2' not in values
    assert _inject_differential_extraction(plan['steps']) == []
    assert all('extract_differential_features' not in step['tools'] for step in plan['steps'])


def _execute(plan, source, root):
    from src.artifact_manifest import ArtifactManifest
    from src.executor import RunConfig, execute_plan
    from src.massomics_adapter import adapt_massomics_plan
    from src.mcp_server.server import mcp
    from src.tool_registry import get_tool_registry
    stages = adapt_massomics_plan(plan, data_path=str(source), registry=get_tool_registry())
    async def call(name, parameters):
        return await mcp._tool_manager._tools[name].fn(**parameters)
    manifest = ArtifactManifest()
    run = asyncio.run(execute_plan(stages, call_tool=call,
        config=RunConfig(run_output_dir=str(root), artifact_manifest=manifest,
                         max_retries=1, allow_input_conversion=False)))
    return run, manifest


@pytest.mark.parametrize('agreement', [False, True], ids=['all-conflicting', 'all-agreeing'])
def test_actual_public_consensus_executor_files_reach_c_without_manual_serialization(tmp_path, agreement):
    from web_frontend.backend.agent_c.bio_targets import load_annotations
    source = tmp_path / 'candidates.csv'
    pd.DataFrame([
        dict(feature_namespace='n', feature_id='001', tool='identification_gnps',
             match='L-proline', inchikey='ONIBWKKTOPOVIA-BYPYZUCNSA-N', score=.88, msi_level='2'),
        dict(feature_namespace='n', feature_id='001', tool='identification_sirius',
             match='L-proline' if agreement else 'caffeine',
             inchikey='ONIBWKKTOPOVIA-BYPYZUCNSA-N' if agreement else 'RYYVLZVUVIJVGH-UHFFFAOYSA-N',
             SiriusScore=95.5, msi_level='1'),
    ]).to_csv(source, index=False)
    before = source.read_bytes()
    root = tmp_path / 'run'
    plan = _plan('identification_annotation_consensus',
                 {'tools': ['identification_gnps', 'identification_sirius']}, str(source))
    run, manifest = _execute(plan, source, root)
    assert run.results[0].status == 'success', run.results[0].to_dict()
    (root / 'artifact_manifest.json').write_text(json.dumps(manifest.to_dict()))
    (root / 'replan_trace.json').write_text('{}')
    annotations, _ = load_annotations(root)
    assert set(annotations) == {'001'}
    assert annotations['001']['status'] == ('multiple_candidates' if agreement else 'conflicting_candidates')
    record = manifest.to_dict()['artifacts'][0]
    assert Path(record['primary_artifact']).name == 'result_candidates_long.csv'
    assert run.results[0].qc['metrics']['target_csv'] == 'result_candidates_long.csv'
    assert any(Path(name).name == 'result_agreements.csv' for name in record['files'])
    assert any(Path(name).name == 'result_conflicts.csv' for name in record['files'])
    candidates = annotations['001']['candidates']
    assert len(candidates) == 2
    assert {item['evidence']['msi_level'] for item in candidates} == {'1', '2'}
    assert {item['evidence']['tool'] for item in candidates} == {'identification_gnps', 'identification_sirius'}
    assert source.read_bytes() == before


@pytest.mark.parametrize('missing', [False, True], ids=['empty-primary', 'missing-primary'])
def test_consensus_empty_or_missing_primary_cannot_borrow_nonempty_agreement(tmp_path, missing):
    from src.module_handoff import normalize_callable_result
    from src.quality_engine import run_quality_checks
    candidate = tmp_path / 'result_candidates_long.csv'
    candidate.write_text('feature_namespace,feature_id,tool,inchikey\n')
    payload = {'tool': 'identification_annotation_consensus', 'execution_kind': 'python_callable', 'result': {
        'agreements': {'type': 'table', 'columns': ['feature_id'], 'index': ['0'], 'index_name': None, 'rows': [['001']]}}}
    if missing:
        with pytest.raises(ValueError, match='candidates_long'):
            normalize_callable_result(payload, output_dir=str(tmp_path), before={})
    else:
        payload['result']['candidates_long'] = {'csv_path': str(candidate)}
        structured = normalize_callable_result(payload, output_dir=str(tmp_path), before={})
        qc = run_quality_checks(structured, quality_check_text='', params={})
        assert qc['passed'] is False
        assert qc['rule_hits']['R4'] is False
        assert qc['metrics']['target_csv'] == 'result_candidates_long.csv'


@pytest.mark.parametrize('invalid', ['unpublished', 'missing-file', 'missing-summary', 'wrong-directory', 'ambiguous-summary'])
def test_consensus_qc_rejects_invalid_primary_declarations(tmp_path, invalid):
    from src.quality_engine import run_quality_checks
    primary = tmp_path / 'result_candidates_long.csv'
    primary.write_text('feature_id\n001\n')
    audit = tmp_path / 'result_agreements.csv'
    audit.write_text('feature_id\n001\n')
    files = [{'path': str(path), 'directory': str(tmp_path), 'size_bytes': path.stat().st_size}
             for path in [primary, audit]]
    summaries = {path.name: {'row_count': 1, 'columns': ['feature_id']} for path in [primary, audit]}
    if invalid == 'unpublished':
        files = files[1:]
    elif invalid == 'missing-file':
        primary = tmp_path / 'absent.csv'
        files[0]['path'] = str(primary)
    elif invalid == 'missing-summary':
        summaries.pop(primary.name)
    elif invalid == 'wrong-directory':
        files[0]['directory'] = str(tmp_path / 'unrelated')
    else:
        summaries[str(primary)] = summaries[primary.name]
    result = {'tool': 'identification_annotation_consensus', 'success': True,
              'primary_artifact': str(primary), 'files_created': files,
              'total_files': len(files), 'csv_summaries': summaries}
    qc = run_quality_checks(result, quality_check_text='', params={})
    assert qc['rule_hits']['R4'] is False
    assert qc['passed'] is False
    # A caller's explicit target retains precedence over the default primary role.
    explicit = run_quality_checks(result, quality_check_text='result_agreements.csv contains >=1 rows', params={})
    assert explicit['metrics']['target_csv'] == audit.name
    assert explicit['rule_hits']['R4'] is True
