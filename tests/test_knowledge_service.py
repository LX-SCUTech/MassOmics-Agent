import json
import hashlib
from pathlib import Path

import pytest

from plan.knowledge_service import (
    append_evidence,
    append_reference_passages,
    load_skill_for_tool,
    prepare_run_knowledge,
    read_evidence,
)
from plan.skill_loader import workflow_reference_skills


def test_run_skill_index_separates_workflow_and_exact_tool_manuals(tmp_path):
    skills = tmp_path / 'skills'
    (skills / 'paper-case').mkdir(parents=True)
    (skills / 'official-pca').mkdir(parents=True)
    (skills / 'paper-case' / 'SKILL.md').write_text('# Paper case\n')
    (skills / 'official-pca' / 'SKILL.md').write_text(
        '---\nkind: tool_documentation\ntools:\n  - statistics_pca\n---\n# PCA manual\n')
    run = tmp_path / 'run'

    index = prepare_run_knowledge(run, [skills])

    assert index['tool_manuals'] == {'statistics_pca': ['official-pca']}
    assert workflow_reference_skills(skills) == ['paper-case']
    assert [row['name'] for row in load_skill_for_tool(run, 'statistics_pca')] == ['official-pca']
    evidence = read_evidence(run)
    assert evidence[0]['source_id'] == 'official-pca'
    assert evidence[0]['purpose'] == 'tool_documentation'
    assert evidence[0]['content_hash'] == hashlib.sha256(
        (skills / 'official-pca' / 'SKILL.md').read_bytes()).hexdigest()
    assert load_skill_for_tool(run, 'statistics_pls') == []
    assert json.loads((run / 'knowledge_index.json').read_text()) == index


def test_repository_preprocessing_manuals_index_by_active_tool_name(tmp_path):
    skills = Path(__file__).resolve().parents[1] / 'skills' / 'software-params'
    index = prepare_run_knowledge(tmp_path / 'run', [skills])

    assert index['tool_manuals']['ms_preprocessing_openms'] == [
        'kenar-2014-featurefindermetabo', 'rost-2016-openms2', 'sturm-2008-openms'
    ]
    assert index['tool_manuals']['ms_preprocessing_mzmine'] == [
        'heuckeroth-2024-reproducible-processing', 'pluskal-2010-mzmine2',
        'schmid-2023-mzmine3'
    ]
    assert index['tool_manuals']['ms_preprocessing_xcms'] == [
        'mclean-2020-autotuner', 'naser-2019-credentialing', 'tautenhahn-2008-centwave'
    ]
    assert index['tool_manuals']['convert_raw_to_mzml_msconvert'] == [
        'kessner-2008-msconvert'
    ]
    assert index['tool_manuals']['convert_raw_to_mzml_ThermoRawFileParser'] == [
        'hulstaert-2020-thermorawfileparser'
    ]


def test_evidence_ledger_is_append_only_idempotent_and_detects_conflicts(tmp_path):
    body = 'evidence'
    record = {'chunk_id': 'chunk-1', 'source_id': 'paper-1', 'source_path': '/ref/paper.md',
              'source_span': '12-15', 'content_hash': hashlib.sha256(body.encode()).hexdigest(), 'text': body}

    append_evidence(tmp_path, record)
    append_evidence(tmp_path, record)
    assert read_evidence(tmp_path) == [record]

    with pytest.raises(ValueError, match='conflicting evidence identity'):
        append_evidence(tmp_path, {**record, 'text': 'changed',
                                   'content_hash': hashlib.sha256(b'changed').hexdigest()})


def test_user_reference_passages_keep_source_locator_and_content_hash(tmp_path):
    body = 'A sourced method paragraph.'
    source_hash = hashlib.sha256(b'complete source').hexdigest()
    context = f'local refs\n[来源 paper.md:b7 lines:12-14]\n\n{body}\n\n'
    audit = [{'source_path': '/references/paper.md', 'source_hash': source_hash}]

    append_reference_passages(tmp_path, context, audit)

    row = read_evidence(tmp_path)[0]
    assert row['source_path'] == '/references/paper.md'
    assert row['source_span'] == 'b7 lines:12-14'
    assert row['content_hash'] == hashlib.sha256(body.encode()).hexdigest()
