"""Review a confirmed optional pooling decision against the original fit and its peers."""
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from agent_b.invocations import planned_invocations
from plan.confirmation import plan_fingerprint, verify_confirmation
from plan.schema import SupervisedScope


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pair: list[str] = Field(description="One eligible pair, or [] to preserve all groups")
    reason: str = Field(min_length=1)


def review(agent, evidence):
    def validate(value):
        choice = Review.model_validate(value)
        valid = [r['groups'] for r in evidence['candidates']]
        if not choice.reason.strip() or choice.pair and choice.pair not in valid:
            raise ValueError(f"Give a reason and choose [] or one ordered eligible pair from {valid}")
        return choice.model_dump()

    return agent.ask({'goal': evidence['goal'], 'data_facts': evidence}, validator=validate,
        system_prompt="Assess the confirmed condition in context. Return JSON with pair and reason. "
        "Retain original groups (pair=[]) if any condition is unsupported, dispersion or study design "
        "argues against pooling, or evidence conflicts. A second exploratory fit cannot establish equivalence.",
        instruction=json.dumps(Review.model_json_schema(), ensure_ascii=False))


def candidates(facts, owner, allowed):
    models = {m['owner']: m for m in facts['models']}
    if len(models[owner]['groups']) < 3:
        return []
    eligible = []
    for relation in facts.get('sample_relationships', []):
        pair = relation['groups']
        observations = relation['observations']
        if not set(pair) <= set(allowed) or not any(o['owner'] == owner for o in observations):
            continue
        # Require corroboration in comparable biological samples, not an absolute score distance.
        peers = [o for o in observations if o['owner'] != owner]
        if not peers or not all(o.get('shared_cluster') or (
                o['owner'] in models and models[o['owner']]['method'] == 'statistics_unsupervised_pca') for o in peers):
            continue
        values = []
        for obs in observations:
            if 'distance_rank' not in obs:
                values.append(obs)
                continue
            model = models[obs['owner']]
            geom = model['geometry']
            spreads = [geom['within_rms'][g] for g in pair]
            if obs['distance_rank'] != 1 or None in spreads:
                break
            values.append(dict(obs, method=model['method'], axes=geom['axes'], within_rms=spreads,
                               distance=next(d['distance'] for d in geom['distances'] if d['groups'] == pair)))
        else:
            eligible.append(dict(groups=pair, observations=values))
    return eligible


def _evidence(root, number, scope, original, manifest):
    from agent_c.analysis_facts import build_facts
    from agent_c.results_inventory import inventory_results
    from src.artifact_manifest import compact_manifest_payload

    document = json.loads((root / 'plan_confirmed.json').read_text())
    final = json.loads((root / 'plan_final.json').read_text())
    step, = [s for s in document['steps'] if s['step_number'] == number]
    if (verify_confirmation(root, document) != final['plan_fingerprint'] or
            SupervisedScope.model_validate(step['supervised_scope']) != scope):
        raise ValueError('分组权限与确认计划不符')
    # Only use calls preceding this model, plus its original invocation. Recheck all table hashes.
    index = next(i for i, s in enumerate(final['steps']) if s['step_number'] == number)
    final['steps'] = final['steps'][:index + 1]
    final['steps'][-1]['expected_invocations'] = [original['invocation_key']]
    snapshot = compact_manifest_payload(manifest.to_dict(), root) if manifest is not None else None
    inventory = inventory_results(root, plan=final, manifest=snapshot)
    facts = build_facts(inventory)
    permission = scope.permission
    return dict(goal=document['goal'], permission=permission.model_dump(),
                instructions=[r['text'] for r in document['method_trace']['input_provenance']
                              if r.get('source') == 'user' and r.get('kind') in {'user_input','user_feedback'}],
                plan_fingerprint=final['plan_fingerprint'], original=original['invocation_key'],
                candidates=candidates(facts, original['invocation_key'], permission.allowed_groups))


def exploratory_row(stage, original, run_dir, *, manifest=None, decide=None, saved=None):
    scope = SupervisedScope.model_validate(stage.extra.get('supervised_scope') or {})
    if not scope.permission or scope.permission.mode != 'conditional' or original.get('group_mapping'):
        raise ValueError('Expected an original fit with conditional permission')
    number = stage.extra['massomics_step_number']
    evidence = _evidence(Path(run_dir), number, scope, original, manifest)
    digest = plan_fingerprint(evidence)
    if saved is None:
        choice = (decide({'group_review': evidence}) if decide and evidence['candidates'] else
                  dict(pair=[], reason='没有可核实且获准的组对，保留原始分组'))
        saved = dict(Review.model_validate(choice).model_dump(), evidence=evidence, sha256=digest)
    if (not isinstance(saved, dict) or saved.get('sha256') != digest or saved.get('evidence') != evidence
            or not isinstance(saved.get('reason'), str) or not saved['reason'].strip()):
        raise ValueError('分组判断依据已变化，需要复核原始模型')
    pair = Review.model_validate({key: saved[key] for key in ('pair', 'reason')}).pair
    if not pair:
        return None, saved
    if pair not in [row['groups'] for row in evidence['candidates']]:
        raise ValueError('所选组对不在可核实的确认范围内')
    label = '+'.join(pair)
    from src.tool_capabilities import statistical_metadata_groups
    _, observed = statistical_metadata_groups(stage.parameters.get('metadata_csv') or
                                               (stage.parameters.get('parameters') or {}).get('metadata_csv'))
    if label.casefold() in {name.casefold() for name in observed} or label in scope.permission.protected_groups:
        raise ValueError('合并标签与已有组冲突')
    adjusted, = planned_invocations(number, [original['tool_name']], original['groups'],
                                     {'group_mapping': dict.fromkeys(pair, label)})
    for key in ('model_samples', 'model_exclusions'):
        if key in original:
            adjusted[key] = original[key]
    adjusted.update(exploratory=True, original_contrast_id=original['contrast_id'], evidence_sha256=digest)
    return adjusted, saved


def reviewed_invocations(stage, cfg, rows, expected):
    """Resume the parent loop only after the original fit is published or verified."""
    yield from tuple(rows)
    permission = (stage.extra.get('supervised_scope') or {}).get('permission') or {}
    if permission.get('mode') != 'conditional' or len(rows) != 1 or not cfg.successful_call_callback:
        return
    try:
        adjusted, decision = exploratory_row(stage, rows[0], cfg.run_output_dir, manifest=cfg.artifact_manifest,
            decide=cfg.step_decision_callback, saved=stage.extra.get('group_review'))
        stage.extra['group_review'] = decision
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        adjusted, decision = None, {'pair': [], 'reason': f'无法核实调整，保留原组。{error}'}
    if adjusted:
        rows.append(adjusted)
        expected.append(adjusted['invocation_key'])
    cfg.successful_call_callback({'step_number': stage.extra['massomics_step_number'],
                                  'expected_invocations': expected, 'group_review': decision})
    if adjusted:
        yield adjusted
