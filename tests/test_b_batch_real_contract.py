"""Batch recipe uses the actual shared numeric contract and biological design."""
import pandas as pd

from src.tools.pre_statistics import _pipeline as core


def _run(tmp_path, *, confounded):
    samples = ['A1', 'A2', 'Q1', 'Q2', 'B1', 'B2', 'Q3', 'Q4']
    groups = {s: ('QC' if s.startswith('Q') else s[0]) for s in samples}
    batches = {s: ('b1' if i < 4 else 'b2') for i, s in enumerate(samples)}
    if not confounded:
        batches.update(A2='b2', B1='b1')
    frame = pd.DataFrame({'feature_id': ['f1', 'f2'], **{
        sample: [10.0 + i, 30.0 + 2 * i] for i, sample in enumerate(samples)}})
    params = {'batch_values': batches, 'group_values': groups, 'batch_column': 'Batch',
              'group_column': 'Group', 'batch_effect_assumption': 'multiplicative',
              'batch_effect_evidence': 'fixed synthetic validation',
              'role_by_col': {s: ('qc' if s.startswith('Q') else 'sample') for s in samples}}
    step = {'parameters': {}, 'audit': {}, 'artifact_paths': {}, 'status': 'pending', 'reason': ''}
    result = core._step3_batch_ratio(frame, samples, params, tmp_path, step, [])
    return frame, result, step


def test_real_batch_helper_accepts_crossed_biological_design(tmp_path):
    frame, result, step = _run(tmp_path, confounded=False)
    assert step['status'] == 'success', step['reason']
    assert result is not None
    assert result.feature_id.tolist() == frame.feature_id.tolist()
    assert set(result.columns) == set(frame.columns)
    assert (tmp_path / 'batch_ratio_audit.csv').is_file()
    assert step['audit']['status'] == 'consistent'


def test_pooled_qc_cannot_make_confounded_biological_groups_comparable(tmp_path):
    _, result, step = _run(tmp_path, confounded=True)
    assert result is None
    assert step['status'] == 'blocked'
    assert '混杂' in step['reason']
    assert not list(tmp_path.iterdir())
