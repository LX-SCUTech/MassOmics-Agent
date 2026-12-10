import pytest

from plan.patch import PlanPatch, PatchApplyError, apply_plan_patch, renumber_initial_plan, renumber_replanned_plan
from plan.schema import PlanDocument


def _plan():
    return PlanDocument.model_validate({
        "goal": "analyze",
        "execution_strategy": "staged_autonomous_replanning",
        "exploration_phase": "p1",
        "replanning_budget": 2,
        "steps": [
            {"step_number": 4, "phase": "p1", "stage": "statistics", "description": "one",
             "tools": ["statistics_pca"], "output_filename": "a.csv",
             "tool_parameters": {"statistics_pca": {"n_components": 2}},
             "parameter_evidence": [{"tool": "statistics_pca", "parameter": "n_components", "value": 2}]},
            {"step_number": 9, "phase": "p2", "stage": "statistics", "description": "two",
             "tools": ["statistics_pca"], "input_filename": "a.csv", "output_filename": "b.csv"},
        ],
        "visualizations": [{"name": "pca", "source_step": 9}],
        "figure_requirements": [{"name": "pca", "source_step": 9}],
        "method_trace": {"tool_decisions": [{"step_number": 9, "selected_tool": "statistics_pca"}]},
    })


def test_patch_batch_rolls_back_atomically_and_reports_operation_index():
    plan = _plan()
    patch = PlanPatch(patch_reason="bad batch", operations=[
        {"op": "update_step", "data": {"step_number": 4, "fields": {"description": "changed"}}},
        {"op": "update_step", "data": {"step_number": 9, "fields": {"step_number": 3}}},
    ])
    with pytest.raises(PatchApplyError) as error:
        apply_plan_patch(plan, patch)
    assert error.value.operation_index == 1
    assert plan.steps[0].description == "one"


def test_update_step_cleans_parameters_and_evidence_when_tools_change():
    updated = apply_plan_patch(_plan(), {
        "patch_reason": "switch tool",
        "operations": [{"op": "update_step", "data": {
            "step_number": 4, "fields": {"tools": ["statistics_pca"]}
        }}],
    })
    # Same selected tool retains its parameter values and evidence.
    assert updated.steps[0].tool_parameters["statistics_pca"]["n_components"] == 2


def test_remove_completed_and_dangling_steps_is_rejected():
    with pytest.raises(PatchApplyError, match="completed"):
        apply_plan_patch(_plan(), {"patch_reason": "remove", "operations": [
            {"op": "remove_step", "data": {"step_number": 4}}
        ]}, completed_keys={("p1", 4)})
    with pytest.raises(PatchApplyError, match="dangling"):
        apply_plan_patch(_plan(), {"patch_reason": "remove", "operations": [
            {"op": "remove_step", "data": {"step_number": 4}}
        ]})


def test_insert_and_plan_fields_obey_schema_and_allowlists():
    with pytest.raises(PatchApplyError):
        apply_plan_patch(_plan(), {"patch_reason": "insert", "operations": [{
            "op": "insert_step", "data": {"position": "after", "anchor_step_number": 9,
                "step": {"step_number": 7, "phase": "p1", "stage": "statistics",
                         "description": "bad phase insertion", "tools": ["statistics_pca"]}}
        }]})
    with pytest.raises(PatchApplyError, match="unsupported"):
        apply_plan_patch(_plan(), {"patch_reason": "field", "operations": [{
            "op": "update_plan_fields", "data": {"fields": {"goal": "changed"}}
        }]})


def test_replan_record_version_is_program_owned():
    updated = apply_plan_patch(_plan(), {"patch_reason": "record", "operations": [{
        "op": "append_replan_record", "data": {"record": {"version": 99, "reasons": ["why"]}}
    }]}, replanning=True)
    assert updated.replan_records[-1].version == 2


def test_insert_remove_and_tool_parameter_updates_are_supported():
    inserted = apply_plan_patch(_plan(), {"patch_reason": "insert", "operations": [{
        "op": "insert_step", "position": "after", "anchor_step_number": 4,
        "step": {"step_number": 6, "phase": "p1", "stage": "statistics",
                 "description": "middle", "tools": ["statistics_pca"]},
    }]})
    assert [step.description for step in inserted.steps] == ["one", "middle", "two"]
    updated = apply_plan_patch(_plan(), {"patch_reason": "parameters", "operations": [{
        "op": "update_tool_parameters", "step_number": 4, "tool": "statistics_pca",
        "set_parameters": {"n_components": 3}, "unset_parameters": [],
        "parameter_evidence": [{"tool": "statistics_pca", "parameter": "n_components",
                                "value": 3, "source_kind": "inferred"}],
    }]})
    assert updated.steps[0].tool_parameters["statistics_pca"]["n_components"] == 3
    assert [row.value for row in updated.steps[0].parameter_evidence] == [3]
    removable = _plan()
    removable.visualizations = []
    removable.figure_requirements = []
    removable.method_trace.tool_decisions = []
    removed = apply_plan_patch(removable, {"patch_reason": "remove", "operations": [{
        "op": "remove_step", "step_number": 9,
    }]})
    assert [step.step_number for step in removed.steps] == [4]


def test_full_replace_protects_completed_steps_during_replanning():
    replacement = _plan().model_dump(mode="json")
    replacement["steps"] = replacement["steps"][1:]
    with pytest.raises(PatchApplyError, match="completed"):
        apply_plan_patch(_plan(), {"patch_reason": "replace", "full_replace_plan": replacement},
                         completed_keys={("p1", 4)}, replanning=True)


def test_initial_and_replanned_renumbering_updates_all_references():
    initial, mapping = renumber_initial_plan(_plan())
    assert mapping == {4: 1, 9: 2}
    assert [s.step_number for s in initial.steps] == [1, 2]
    assert initial.visualizations[0].source_step == 2
    assert initial.figure_requirements[0].source_step == 2
    replanned, mapping = renumber_replanned_plan(_plan(), {("p1", 4)})
    assert mapping == {4: 4, 9: 5}
    assert [s.step_number for s in replanned.steps] == [4, 5]
    assert replanned.visualizations[0].source_step == 5


def test_changed_tool_drops_old_parameters_and_parameter_evidence():
    updated = apply_plan_patch(_plan(), {"patch_reason": "switch", "operations": [{
        "op": "update_step", "step_number": 4, "fields": {"tools": ["different_tool"]},
    }]})
    assert updated.steps[0].tool_parameters == {}
    assert updated.steps[0].parameter_evidence == []


def test_allowed_plan_fields_are_applied_without_changing_source():
    source = _plan()
    updated = apply_plan_patch(source, {"patch_reason": "document", "operations": [{
        "op": "update_plan_fields", "fields": {"risks": ["limited samples"],
            "method_trace.selection_basis": ["current evidence"]},
    }]})
    assert updated.risks == ["limited samples"]
    assert updated.method_trace.selection_basis == ["current evidence"]
    assert source.risks == []


def test_removing_step_rejects_orphaned_figure_and_decision_references():
    with pytest.raises(PatchApplyError, match="reference"):
        apply_plan_patch(_plan(), {"patch_reason": "remove", "operations": [{
            "op": "remove_step", "step_number": 9,
        }]})


def test_removing_first_phase_rebinds_exploration_after_same_batch_reconnect():
    source = _plan()
    revised = apply_plan_patch(source, {"patch_reason": "omit unused first phase", "operations": [
        {"op": "remove_step", "step_number": 4},
        {"op": "update_step", "step_number": 9, "fields": {"input_filename": "original.csv"}},
    ]})
    assert revised.exploration_phase == "p2"
    assert source.exploration_phase == "p1"
    assert revised.method_trace.execution_transformations[-1].summary == "Rebound empty exploration phase"


def test_renumbering_updates_plot_specs_and_nested_source_step_references():
    source = _plan().model_dump(mode="json")
    source["plot_specs"] = [{"plot_id": "pca", "chart_type": "scatter", "source_step": 9,
        "source_artifact": "statistics", "field_mapping": {"x": "PC1", "y": "PC2"},
        "output_file": "pca.png", "plot_config_hint": {"bindings": [{"source_step": 4}]}}]
    renumbered, mapping = renumber_initial_plan(source)
    assert mapping == {4: 1, 9: 2}
    assert renumbered.plot_specs[0].source_step == 2
    assert renumbered.plot_specs[0].plot_config_hint["bindings"][0]["source_step"] == 1


def test_renumbering_rejects_absent_completed_identity():
    with pytest.raises(PatchApplyError, match="completed"):
        renumber_replanned_plan(_plan(), {("p1", 999)})


def test_full_replace_cannot_change_program_owned_replanning_fields():
    replacement = _plan().model_dump(mode="json")
    replacement["replanning_budget"] = 20
    with pytest.raises(PatchApplyError, match="locked field replanning_budget"):
        apply_plan_patch(_plan(), {"patch_reason": "changed route", "full_replace_plan": replacement},
                         completed_keys={("p1", 4)}, replanning=True)


@pytest.mark.parametrize("evidence", [
    {"tool": "unselected_tool", "parameter": "n_components", "value": 3},
    {"tool": "statistics_pca", "parameter": "other_parameter", "value": 3},
    {"tool": "statistics_pca", "parameter": "n_components", "value": 4},
])
def test_parameter_updates_reject_evidence_for_other_tools_parameters_or_values(evidence):
    source = _plan()
    with pytest.raises(PatchApplyError, match="evidence"):
        apply_plan_patch(source, {"patch_reason": "parameter", "operations": [{
            "op": "update_tool_parameters", "step_number": 4, "tool": "statistics_pca",
            "set_parameters": {"n_components": 3}, "parameter_evidence": [evidence],
        }]})
    assert source.steps[0].tool_parameters["statistics_pca"]["n_components"] == 2


def test_parameter_unset_also_removes_old_parameter_evidence():
    result = apply_plan_patch(_plan(), {"patch_reason": "unset", "operations": [{
        "op": "update_tool_parameters", "step_number": 4, "tool": "statistics_pca",
        "unset_parameters": ["n_components"],
    }]})
    assert "n_components" not in result.steps[0].tool_parameters["statistics_pca"]
    assert result.steps[0].parameter_evidence == []


def test_renumbering_updates_skill_conflict_step_binding():
    source = _plan()
    source.method_trace.method_requirements = [{"step_number": 9, "tool": "statistics_pca",
        "parameter": "n_components", "status": "deviation", "decision_reason": "This step only"}]
    result, mapping = renumber_initial_plan(source)
    assert mapping[9] == 2
    assert result.method_trace.method_requirements[0]["step_number"] == 2


@pytest.mark.parametrize('replacement', [None, [], [{'tool': 'ms_preprocessing_xcms',
    'parameter': 'parameters.ppm', 'value': 12, 'source_kind': 'inferred'}]])
def test_nested_parameter_patch_clears_stale_leaf_evidence(replacement):
    source = PlanDocument(goal='task', steps=[{'step_number': 1, 'stage': 'feature_detection', 'description': 'Extract',
        'tools': ['ms_preprocessing_xcms'],
        'tool_parameters': {'ms_preprocessing_xcms': {'parameters': {'ppm': 8}}},
        'parameter_evidence': [{'tool': 'ms_preprocessing_xcms', 'parameter': 'parameters.ppm',
                                'value': 8, 'source_kind': 'skill', 'source': 'primary'}]}])
    data = {'step_number': 1, 'tool': 'ms_preprocessing_xcms'}
    if replacement is None:
        data['unset_parameters'] = ['parameters']
    else:
        data['set_parameters'] = {'parameters': {'ppm': 12}}
        data['parameter_evidence'] = replacement
    result = apply_plan_patch(source, {'patch_reason': 'Update nested argument', 'operations': [
        {'op': 'update_tool_parameters', 'data': data}]})
    evidence = result.steps[0].parameter_evidence
    assert [row.value for row in evidence] == ([12] if replacement else [])
    assert source.steps[0].parameter_evidence[0].value == 8


def test_sanitize_discards_only_unbound_decisions():
    from plan.planner import Planner
    source = _plan().model_dump(mode='json')
    source['method_trace']['tool_decisions'] += [{'step_number': None}, {'step_number': 999}]
    clean = Planner._sanitize_plan_dict(source)
    assert [r['step_number'] for r in clean['method_trace']['tool_decisions']] == [9]
    assert len(source['method_trace']['tool_decisions']) == 3


def test_remove_step_removes_its_decision_only():
    source = _plan()
    source.visualizations = []
    source.figure_requirements = []
    result = apply_plan_patch(source, {'patch_reason': 'remove', 'operations': [{'op': 'remove_step', 'step_number': 9}]})
    assert result.method_trace.tool_decisions == []
    assert source.method_trace.tool_decisions


@pytest.mark.parametrize('sets', [{'parameters.ppm': 12}, {'parameters': {'ppm': 12}}])
def test_nested_leaf_patch_preserves_siblings(sets):
    source = PlanDocument(goal='task', steps=[{'step_number': 1, 'stage': 'feature_detection', 'description': 'extract', 'tools': ['ms_preprocessing_xcms'], 'tool_parameters': {'ms_preprocessing_xcms': {'parameters': {'ppm': 8, 'snthresh': 10}}}}])
    result = apply_plan_patch(source, {'patch_reason': 'update', 'operations': [{'op':'update_tool_parameters','step_number':1,'tool':'ms_preprocessing_xcms','set_parameters':sets,'parameter_evidence':[{'tool':'ms_preprocessing_xcms','parameter':'parameters.ppm','value':12}]}]})
    assert result.steps[0].tool_parameters['ms_preprocessing_xcms']['parameters'] == {'ppm':12,'snthresh':10}
    result = apply_plan_patch(result, {'patch_reason':'unset','operations':[{'op':'update_tool_parameters','step_number':1,'tool':'ms_preprocessing_xcms','unset_parameters':['parameters.ppm']}]})
    assert result.steps[0].tool_parameters['ms_preprocessing_xcms']['parameters'] == {'snthresh':10}
    assert result.steps[0].parameter_evidence == []
