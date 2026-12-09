"""Real ActAgent staged state/fingerprints with an active converter and offline B."""
import json
from pathlib import Path

import pytest

import act_agent
from act_agent import ActAgent
from plan.schema import PlanDocument, ReplanRecord
from plan.type_repair import find_entry
from src.artifact_manifest import ArtifactManifest


@pytest.mark.parametrize('change', ['unchanged', 'unverified', 'justified'])
def test_active_converter_staged_reuse_and_suffix_invalidation(tmp_path, monkeypatch, change):
    tool = 'convert_raw_to_mzml_msconvert'
    assert find_entry('data_conversion', tool)['support_status'] == 'supported'
    raw = tmp_path / 'raw'
    raw.mkdir()
    (raw / 'sample.raw').write_bytes(b'offline acquisition')
    plan = PlanDocument(goal='Preserve conversion provenance',
        execution_strategy='staged_autonomous_replanning', exploration_phase='prepare', replanning_budget=2,
        steps=[{'step_number': number, 'phase': phase, 'stage': 'data_conversion',
                'description': f'Convert independent acquisition for {phase}', 'tools': [tool],
                'input_filename': str(raw), 'output_filename': f'{phase}_mzml',
                'tool_parameters': {tool: {'peak_picking': False}}}
               for number, phase in [(7, 'prepare'), (8, 'analyze'), (9, 'report')]])
    source = tmp_path / 'plan.json'
    source.write_text(plan.to_json())
    calls = []

    def preflight(self, current, run_dir):
        path = run_dir / f'offline_b_v{current.plan_version}.json'
        path.write_text(current.to_json())
        return str(path), current.ordered_phases()

    def execute_phase(**kwargs):
        current = PlanDocument.model_validate_json(Path(kwargs['plan_path']).read_text())
        phase = kwargs['phase_id']
        step = next(row for row in current.steps if row.phase == phase)
        calls.append((phase, step.step_number, step.tool_parameters[tool]['peak_picking']))
        output = Path(kwargs['run_output_dir']) / f'offline_output_{len(calls)}'
        output.mkdir()
        artifact = output / 'sample.mzML'
        artifact.write_text('<mzML/>')
        manifest = kwargs['artifact_manifest'] or ArtifactManifest()
        manifest.publish([step.output_filename], producer_stage='data_conversion', tool_name=tool,
                         output_dir=str(output), structured={'files_created': [
                             {'path': artifact.name, 'directory': str(output)}]})
        return {'status': 'completed', 'exit_code': 0, 'artifact_manifest_object': manifest,
                'stage_output_dirs': [*kwargs['initial_stage_output_dirs'], {'output_dir': str(output)}]}

    def diagnostic(self, run_dir, phase, index, attempt):
        facts = {'phase_id': phase, 'conversion': {'output_count': {
            'value': 1, 'status': 'observed', 'source': 'offline B receipt'}}}
        path = run_dir / f'diagnostic_{attempt}.json'
        path.write_text(json.dumps(facts))
        return facts, str(path)

    class Planner:
        def replan_from_diagnostics(self, original, facts, **kwargs):
            revised = original.model_copy(deep=True)
            if facts['phase_id'] != 'analyze' or change == 'unchanged':
                return revised
            assert [row['step_number'] for phase in kwargs['executed'] for row in phase['steps']] == [7, 8]
            revised.plan_version += 1
            revised.steps[1].tool_parameters[tool]['peak_picking'] = True
            if change == 'justified':
                revised.replan_records.append(ReplanRecord(version=revised.plan_version,
                    diagnostic_facts=['conversion.output_count=1 [observed; offline B receipt]'],
                    reasons=['Change peak_picking from false to true to test centroid output explicitly']))
            return revised

    monkeypatch.setattr(ActAgent, '_preflight_full_plan', preflight)
    monkeypatch.setattr(ActAgent, '_build_diagnostic', diagnostic)
    monkeypatch.setattr(act_agent, 'execute_phase', execute_phase)
    outcome = ActAgent(plan, plan_path=str(source), data_path=str(raw),
                       outputspace=str(tmp_path / 'runs'), planner=Planner()).run()
    trace = json.loads(Path(outcome['replan_trace_path']).read_text())
    if change == 'justified':
        assert outcome['status'] == 'completed', outcome
        assert calls == [('prepare', 7, False), ('analyze', 8, False),
                         ('analyze', 8, True), ('report', 9, False)]
        invalidation = next(row['upstream_invalidation'] for row in trace['replans']
                            if row.get('status') == 'ok' and row.get('upstream_invalidation'))
        assert invalidation['invalidated_attempted_phases'] == ['analyze']
        assert invalidation['invalidated_phases'] == ['analyze', 'report']
        assert invalidation['invalidated_manifest_records']
        assert trace['invalidated_phase_attempts'] == [{'phase_id': 'analyze', 'attempt': 2}]
    else:
        assert calls == [('prepare', 7, False), ('analyze', 8, False), ('report', 9, False)]
        assert not trace['invalidated_phase_attempts']
        if change == 'unverified':
            assert outcome['status'] == 'partial'
            assert 'upstream_change_without_evidence' in outcome['degraded_reasons']
        else:
            assert outcome['status'] == 'completed', outcome
