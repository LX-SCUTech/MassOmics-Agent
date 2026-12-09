"""C retains real consensus candidates, conflicts and unmodified MSI evidence."""
import json
import pandas as pd
from src.tools.identification.consensus import build_candidate_consensus_evidence
from web_frontend.backend.agent_c.bio_targets import load_annotations, build_bio_targets
from web_frontend.backend.agent_c.bio_interpretation import compact_pack


def test_real_consensus_conflicting_candidates_survive_c(tmp_path):
    output = tmp_path / 'identification_annotation_consensus'
    output.mkdir()
    rows = pd.DataFrame([
        dict(feature_namespace='test:feature', feature_id='001', tool='library_match_cosine',
             match='L-proline', inchikey='ONIBWKKTOPOVIA-BYPYZUCNSA-N', score=.88, msi_level='2'),
        dict(feature_namespace='test:feature', feature_id='001', tool='sirius_annotation',
             match='caffeine', inchikey='RYYVLZVUVIJVGH-UHFFFAOYSA-N', SiriusScore=95.5, msi_level='1'),
    ])
    produced = build_candidate_consensus_evidence(rows, tools=['library_match_cosine', 'sirius_annotation'])
    for key, value in produced.items():
        if isinstance(value, pd.DataFrame):
            value.to_csv(output / f'result_{key}.csv', index=False)
    (tmp_path / 'replan_trace.json').write_text('{}')
    (tmp_path / 'artifact_manifest.json').write_text(json.dumps({'artifacts':[
        dict(output_dir=str(output), contrast_id='case_vs_control', attempt_id='current')]}))
    annotations, _ = load_annotations(tmp_path)
    annotation = annotations['001']
    assert len(annotation['candidates']) == 2 and len(annotation['conflicts']) == 1
    assert annotation['status'] == 'conflicting_candidates'
    assert annotation['name'] == '' and annotation['searchable'] is False
    assert {r['evidence']['msi_level'] for r in annotation['candidates']} == {'1', '2'}
    assert {r['evidence']['tool'] for r in annotation['candidates']} == {'library_match_cosine', 'sirius_annotation'}
    assert annotation['candidates'][0]['evidence']['score'] == '0.88'
    assert annotation['candidates'][1]['evidence']['SiriusScore'] == '95.5'
    assert all(r['contrast_id'] == 'case_vs_control' for r in annotation['candidates'])
    pack = build_bio_targets(tmp_path)
    facts = [f for f in pack['result_facts'] if f['kind'] == 'annotation_candidate']
    assert len(facts) == 2
    assert all('MSI' in f['text'] and '冲突' in f['text'] for f in facts)
    assert {r['evidence']['compound_name'] for r in compact_pack(pack)['annotation_candidates']} == {'L-proline', 'caffeine'}
    assert not any(e['kind'] == 'compound' for e in pack['entities'])


def test_conflict_evidence_stays_in_its_namespace_and_comparison(tmp_path):
    records = []
    for contrast, namespace, names in [('one', 'peaks:A', ['L-proline', 'caffeine']),
                                        ('two', 'peaks:B', ['L-glutamate'])]:
        out = tmp_path / ('annotation_' + contrast)
        out.mkdir()
        rows = pd.DataFrame([dict(feature_id='001', feature_namespace=namespace,
            tool='library_match_cosine', match=name, score=.8,
            inchikey=key, msi_level='2') for name, key in zip(names, [
                'ONIBWKKTOPOVIA-BYPYZUCNSA-N', 'RYYVLZVUVIJVGH-UHFFFAOYSA-N'])])
        value = build_candidate_consensus_evidence(rows, tools=['library_match_cosine'])
        for key, frame in value.items():
            if isinstance(frame, pd.DataFrame):
                frame.to_csv(out / f'result_{key}.csv', index=False)
        records.append(dict(output_dir=str(out), contrast_id=contrast, attempt_id='current'))
    (tmp_path / 'replan_trace.json').write_text('{}')
    (tmp_path / 'artifact_manifest.json').write_text(json.dumps({'artifacts': records}))
    pack = build_bio_targets(tmp_path)
    facts = [f for f in pack['result_facts'] if f['kind'] == 'annotation_candidate']
    assert len(facts) == 3
    one = [f for f in facts if '比较 one；' in f['text']]
    two = [f for f in facts if '比较 two；' in f['text']]
    assert len(one) == 2 and all('冲突记录 1' in f['text'] for f in one)
    assert len(two) == 1 and '冲突记录 0' in two[0]['text']
    for candidate in pack['annotation_candidates']:
        assert len(candidate['conflicts']) == (1 if candidate['contrast_id'] == 'one' else 0)


def test_actual_evidence_assembler_preserves_candidates_and_conflicts(tmp_path):
    from web_frontend.backend.agent_c.bio_literature import build_bio_evidence
    test_real_consensus_conflicting_candidates_survive_c(tmp_path)
    targets = build_bio_targets(tmp_path)
    pack = build_bio_evidence(tmp_path, tmp_path / "report", mode="off")
    assert pack["annotation_candidates"] == targets["annotation_candidates"]
    assert pack["annotation_conflicts"] == targets["annotation_conflicts"]
    assert compact_pack(pack)["annotation_conflicts"] == targets["annotation_conflicts"]
    saved = json.loads(open(pack["path"]).read())
    assert len(saved["annotation_candidates"]) == 2
