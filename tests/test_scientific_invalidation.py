"""Regression tests for bounded upstream invalidation in the staged ActAgent.

Covers the scientific-feedback design §8 requirements:

- a changed already-executed step invalidates its dependent downstream suffix
  while earlier verified work is preserved and reused;
- an unchanged replan never recomputes finished work;
- a repeated (already-seen) scientific attempt halts instead of looping;
- upstream revisions without program-owned diagnostic facts/reasons are rejected;
- wording-only description edits are not recomputation;
- invalidated manifest references are dropped but no file/receipt is deleted.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import run_executor
from act_agent import ActAgent
from plan.schema import PlanDocument, ReplanRecord
from src.executor import execute_plan
from src.mcp_server.server import _format_tool_result

# Current public B endpoints: 01 full XCMS frontdoor, the single 02 complete
# recipe (filtering + KNN imputation before any consumer view), and the 03 PCA
# consumer of that view (a second 02 on a 02 output is not a legal input).
XCMS = "ms_preprocessing_xcms"
STATS = "pre_statistics_qc_pipeline"
PCA = "statistics_unsupervised_pca"


def _metadata_csv(tmp_path):
    """Sample table shared by every step; 02 is bound to it as a real input."""
    meta = tmp_path / "metadata.csv"
    meta.write_text(
        "Sample,Group,SampleType,is_qc,InjectionOrder\n"
        "Q1,QC,QC,true,1\nA,G1,sample,false,2\nB,G2,sample,false,3\n"
        "Q2,QC,QC,true,4\nQ3,QC,QC,true,5\n",
        encoding="utf-8",
    )
    return meta


def _recipe(meta):
    """Real nested parameters of the 02 recipe (required fields + explicit view basis)."""
    return {
        # contrast_id identifies the published consumer views.
        "contrast_id": "G1_vs_G2",
        # The recipe emits a scaled consumer view (unique preprocessing_model).
        "scaling": "uv",
    }


def _steps(data, meta):
    """01 extraction, one complete 02 recipe, then a 03 consumer of that view.

    Current B forbids feeding one 02 output into another 02 (the catalog input
    contract says the upstream table cannot be another 02 output), so the
    downstream phase consumes the 02 ``preprocessing_model`` view through
    03 ``statistics_unsupervised_pca`` (``view="scaled"``, no second scaling).
    """
    recipe = _recipe(meta)
    return [
        {"step_number": 1, "phase": "prepare", "stage": "feature_detection",
         "module": "01_ms_preprocessing",
         "description": "Extract features", "tools": [XCMS],
         "input_filename": str(data), "output_filename": "features",
         # Current 01 frontdoor forwards producer options through ``parameters``.
         "tool_parameters": {XCMS: {"parameters": {"ppm": 10}}}},
        {"step_number": 2, "phase": "analyze", "stage": "statistical_analysis",
         "module": "02_pre_statistics",
         "description": "Impute observed missingness then preprocess",
         "tools": [STATS],
         "input_filename": "features", "output_filename": "finite_features",
         "tool_parameters": {STATS: dict(recipe)}},
        {"step_number": 3, "phase": "report", "stage": "statistical_analysis",
         "module": "03_statistics",
         "description": "Unsupervised PCA of the scaled preprocessed view",
         "tools": [PCA],
         # The logical producer alias exposes its unique scaled consumer view.
         "input_filename": "finite_features",
         "output_filename": "pca_scores",
         "tool_parameters": {PCA: {"view": "scaled", "n_components": 2}}},
    ]


def _tool_result(name, out, index):
    """Shape each public tool's real response for the generic executor protocol.

    All three producers return JSON text.
      * ``ms_preprocessing_xcms`` carries an ``_format_tool_result`` payload whose
        ``files_created`` entries are only relative paths.
      * ``pre_statistics_qc_pipeline`` is a ``python_callable`` payload. Its real
        producer publishes a scaled consumer view 0 (``preprocessing_model``):
        per run ``publication/contrast_*/`` holds ``processed_feature_matrix.csv``,
        ``quantitative_matrix.schema.json`` (feature_ids/sample_ids) and
        ``preprocessing_qc.csv``. The view path is relative, so the manifest binds
        it to files this call actually produced, and ``feature_views[0]["path"]``
        is what step 3 binds as its matrix input.
      * ``statistics_unsupervised_pca`` is a ``python_callable`` payload whose real
        ``result`` holds nested score/loading tables plus ``explained_variance``
        and ``meta``; it writes no files unless ``scores_csv``/``loadings_csv``
        are requested, so the fake result is inlined and nothing is declared.
        No ``feature_views`` are invented; the PCA output is not a matrix view.
    """
    if name == XCMS:
        payload = json.loads(_format_tool_result(name, [str(out)]))
        payload["tool"] = name
    elif name == STATS:
        contrast = "G1_vs_G2"
        view_dir = out / "publication" / f"contrast_{contrast}"
        view_dir.mkdir(parents=True, exist_ok=True)
        (view_dir / "processed_feature_matrix.csv").write_text(
            "feature_id,A,B\n"
            "F1,10.0,15.0\n"
            "F2,20.0,25.0\n",
            encoding="utf-8",
        )
        (view_dir / "preprocessing_qc.csv").write_text(
            "feature_id,A,B\n"
            "F1,10.0,15.0\n"
            "F2,20.0,25.0\n",
            encoding="utf-8",
        )
        schema = {
            "schema_version": 1,
            "contrast_id": contrast,
            "feature_namespace": "fixture_namespace",
            "feature_ids": ["F1", "F2"],
            "sample_ids": ["A", "B"],
            "quantity": "processed_intensity",
            "intensity_scale": "uv",
        }
        (view_dir / "quantitative_matrix.schema.json").write_text(
            json.dumps(schema), encoding="utf-8")
        payload = {
            "tool": name,
            "execution_kind": "python_callable",
            "external_runtime_claimed": False,
            "recipe_identity": "qc_rlsc_v1",
            "external_runtime": "python_only",
            "result": {
                "status": "success",
                "contrast_id": contrast,
                "recipe": "qc_rlsc_v1",
                # Attempt identity of the simulated producer run.
                "attempt": index,
                "feature_views": [{
                    "view_id": f"{contrast}:preprocessing_model",
                    "kind": "preprocessing_model",
                    "path": "publication/contrast_G1_vs_G2/processed_feature_matrix.csv",
                    "feature_namespace": "fixture_namespace",
                    "feature_ids": ["F1", "F2"],
                    "sample_ids": ["A", "B"],
                    "intensity_scale": "uv",
                    "contrast_id": contrast,
                }],
            },
        }
    else:
        assert name == PCA, name
        payload = {
            "tool": name,
            "execution_kind": "python_callable",
            "external_runtime_claimed": False,
            "result": {
                "scores": {"type": "table", "columns": ["PC1", "PC2"],
                           "index": ["A", "B"],
                           "rows": [[1.0 + index, -1.0], [-1.0, 1.0 + index]]},
                "loadings": {"type": "table", "columns": ["PC1", "PC2"],
                             "index": ["F1", "F2"],
                             "rows": [[0.7, -0.7], [0.7, 0.7]]},
                "explained_variance": {"PC1": 0.6, "PC2": 0.4},
                "meta": {"view": "scaled", "scale": "none",
                         "n_components": 2, "supervised_model_called": False,
                         "attempt": index},
                "written": {},
            },
        }
    return SimpleNamespace(isError=False, content=[SimpleNamespace(
        type="text", text=json.dumps(payload))])


def _step(plan, number):
    return next(step for step in plan.steps if step.step_number == number)


def test_completed_producer_symlink_alias_is_same_input_and_output(tmp_path):
    from copy import deepcopy
    from src.artifact_manifest import ArtifactManifest

    output = tmp_path / "physical" / "features"
    output.mkdir(parents=True)
    table = output / "feature_table.csv"
    table.write_text("feature_id,mz,rt_med,S1\nF1,100,30,1000\n")
    link = tmp_path / "project_runtime"
    link.symlink_to(output.parent, target_is_directory=True)
    plan = PlanDocument(goal="Current data exploration", steps=[{
        "step_number": 1, "phase": "extract", "stage": "feature_detection",
        "module": "01_ms_preprocessing",
        "description": "Extract measured features", "tools": [XCMS],
        "input_filename": str(tmp_path / "raw"), "output_filename": "features",
        # Producer options are nested under the frontdoor's ``parameters`` dict.
        "tool_parameters": {XCMS: {"parameters": {"ppm": 10}}},
    }, {
        "step_number": 2, "phase": "analyse", "stage": "statistical_analysis",
        "module": "02_pre_statistics",
        "description": "Prepare statistics", "tools": [STATS],
        "input_filename": "features", "output_filename": "prepared",
        "tool_parameters": {STATS: _recipe(_metadata_csv(tmp_path))},
    }])
    revised = deepcopy(plan)
    revised.steps[0].output_filename = str(link / "features")
    revised.steps[1].input_filename = str(link / "features" / "feature_table.csv")
    agent = ActAgent.__new__(ActAgent)
    agent._artifact_manifest = ArtifactManifest()
    agent._artifact_manifest.publish(["features"], producer_stage="feature_detection",
        tool_name=XCMS, output_dir=str(output), structured={
            "files_created": [{"path": "feature_table.csv", "directory": str(output)}]})
    agent._executed_phases = {"extract"}
    agent._restore_artifact_aliases(plan, revised)
    assert revised.steps[0].output_filename == "features"
    assert revised.steps[1].input_filename == "features"
    assert revised.steps[0].tool_parameters == plan.steps[0].tool_parameters
    assert agent._step_fingerprint(plan.steps[0]) == agent._step_fingerprint(revised.steps[0])


def _build_plan(tmp_path, *, budget=2):
    data = tmp_path / "mzml"
    data.mkdir()
    (data / "A.mzML").write_text("fixture", encoding="utf-8")
    meta = _metadata_csv(tmp_path)
    plan = PlanDocument(**{
        "goal": "Compare groups",
        "execution_strategy": "staged_autonomous_replanning",
        "exploration_phase": "prepare",
        "replanning_budget": budget,
        "steps": _steps(data, meta),
    })
    source = tmp_path / "plan.json"
    source.write_text(plan.to_json(), encoding="utf-8")
    return plan, source, data, meta


def _install_fake_execution(monkeypatch):
    calls = []

    async def fake_tool(name, args):
        out = Path(args["output_dir"])
        out.mkdir(parents=True, exist_ok=True)
        index = len(calls) + 1
        calls.append((name, dict(args)))
        if name == XCMS:
            # Only the 01 table carries coordinates (mz/rt); 02 and 03 outputs do not.
            (out / "feature_table.csv").write_text(
                "feature_id,mz,rt,A,B\nF1,100,20,10,15\nF2,200,30,20,25\n",
                encoding="utf-8",
            )
        # A marker that no later attempt touches: proves invalidation removed
        # references, not files.
        (out / f"attempt_marker_{index}.txt").write_text(f"call {index}", encoding="utf-8")
        return _tool_result(name, out, index)

    async def real_core(stages, config):
        return await execute_plan(stages, config=config, call_tool=fake_tool)

    monkeypatch.setattr(run_executor, "execute_plan", real_core)
    return calls


def _run(tmp_path, plan, source, data, meta, planner):
    return ActAgent(
        plan,
        plan_path=str(source),
        data_path=str(data),
        metadata_path=str(meta),
        outputspace=str(tmp_path / "outputs"),
        planner=planner,
    ).run()


class _SuffixChangePlanner:
    """First replan adjusts a future phase, second revises an executed phase."""

    def __init__(self):
        self.calls = 0

    def replan_from_diagnostics(self, original, diagnostic, **kwargs):
        self.calls += 1
        revised = original.model_copy(deep=True)
        revised.plan_version = int(original.plan_version) + 1
        if self.calls == 1:
            _step(revised, 3).output_filename = "final_after_new_evidence"
        elif self.calls == 2:
            _step(revised, 2).output_filename = "finite_features_v2"
            # Move the 03 consumer with the changed 02 producer: the PCA step
            # keeps consuming the 02 view's table, never a second 02 run.
            _step(revised, 3).input_filename = "finite_features_v2"
            revised.replan_records = [ReplanRecord(
                version=revised.plan_version,
                trigger_phase="analyze",
                adopted_methods=["knn imputation on observed missingness"],
                diagnostic_facts=["preprocessing_facts.xcms: missing_rate=0.12"],
                reasons=["observed missingness requires a new finite matrix"],
            )]
        return revised


class _UnchangedPlanner:
    def replan_from_diagnostics(self, original, diagnostic, **kwargs):
        revised = original.model_copy(deep=True)
        revised.plan_version = int(original.plan_version) + 1
        return revised


class _RepeatingUpstreamPlanner:
    """Revises an executed phase once, then repeats the same attempt."""

    def __init__(self):
        self.calls = 0

    def replan_from_diagnostics(self, original, diagnostic, **kwargs):
        self.calls += 1
        revised = original.model_copy(deep=True)
        if self.calls == 1:
            revised.plan_version = int(original.plan_version) + 1
            _step(revised, 1).output_filename = "features_v2"
            _step(revised, 2).input_filename = "features_v2"
            revised.replan_records = [ReplanRecord(
                version=revised.plan_version,
                trigger_phase="prepare",
                diagnostic_facts=["quality_facts: blank overlap observed"],
                reasons=["blank contamination requires recomputing features"],
            )]
        return revised


class _NoEvidencePlanner:
    """Revises executed work without program-owned diagnostic evidence."""

    def replan_from_diagnostics(self, original, diagnostic, **kwargs):
        revised = original.model_copy(deep=True)
        revised.plan_version = int(original.plan_version) + 1
        _step(revised, 1).output_filename = "features_v2"
        _step(revised, 2).input_filename = "features_v2"
        return revised


class _DescriptionOnlyPlanner:
    def replan_from_diagnostics(self, original, diagnostic, **kwargs):
        revised = original.model_copy(deep=True)
        revised.plan_version = int(original.plan_version) + 1
        _step(revised, 1).description = "Extract features (wording reworded only)"
        return revised


def test_upstream_change_invalidates_suffix_and_preserves_earlier(tmp_path, monkeypatch):
    plan, source, data, meta = _build_plan(tmp_path, budget=2)
    calls = _install_fake_execution(monkeypatch)
    outcome = _run(tmp_path, plan, source, data, meta, _SuffixChangePlanner())

    assert outcome["status"] == "completed", outcome
    names = [name for name, _ in calls]
    # prepare ran once and was preserved; analyze re-ran once (02 again, never a
    # second 02 consuming 02); report's 03 PCA ran once on the new 02 view.
    assert names == [XCMS, STATS, STATS, PCA], calls
    assert names.count(STATS) == 2, calls
    assert names.count(PCA) == 1, calls

    root = Path(outcome["run_dir"])
    trace = json.loads((root / "replan_trace.json").read_text(encoding="utf-8"))
    invalidating = [entry for entry in trace["replans"] if entry.get("upstream_invalidation")]
    assert len(invalidating) == 1, trace["replans"]
    invalidation = invalidating[0]["upstream_invalidation"]
    assert invalidation["cause"] == "executed_step_changed"
    assert invalidation["invalidated_attempted_phases"] == ["analyze"]
    assert invalidation["invalidated_phases"] == ["analyze", "report"]
    assert invalidation["changed_steps"]
    assert invalidation["invalidated_manifest_records"]
    assert invalidation["evidence"]["diagnostic_facts"]

    # The invalidated attempt's files and receipts are untouched.
    first_analyze_dir = Path(calls[1][1]["output_dir"])
    assert (first_analyze_dir / "attempt_marker_2.txt").is_file()
    assert (root / "phase_attempts" / "analyze" / "attempt_2" /
            "run_summary.json").is_file()

    # Manifest exposes only current valid outputs; stale references are gone.
    manifest = json.loads((root / "artifact_manifest.json").read_text(encoding="utf-8"))
    logical = {item["logical_name"] for item in manifest["artifacts"]}
    assert "features" in logical
    assert "finite_features_v2" in logical
    assert "finite_features" not in logical

    # Invalidated attempt excluded from the current aggregate summary.
    summary = json.loads((root / "run_summary.json").read_text(encoding="utf-8"))
    assert len(summary["tool_usage"]) == 3, summary["tool_usage"]
    invalidated_attempts = summary["invalidated_phase_attempts"]
    assert invalidated_attempts[0]["phase_id"] == "analyze"


def test_unchanged_replan_does_not_recompute(tmp_path, monkeypatch):
    plan, source, data, meta = _build_plan(tmp_path, budget=1)
    calls = _install_fake_execution(monkeypatch)
    outcome = _run(tmp_path, plan, source, data, meta, _UnchangedPlanner())

    assert outcome["status"] == "completed", outcome
    assert [name for name, _ in calls] == [XCMS, STATS, PCA], calls

    root = Path(outcome["run_dir"])
    trace = json.loads((root / "replan_trace.json").read_text(encoding="utf-8"))
    assert any(entry.get("status") == "duplicate" for entry in trace["replans"])
    assert not trace["invalidated_phase_attempts"]
    assert "invalidated_phase_attempts" not in json.loads(
        (root / "run_summary.json").read_text(encoding="utf-8"))


def test_unchanged_early_replan_allows_new_later_phase_evidence(tmp_path, monkeypatch):
    plan, source, data, meta = _build_plan(tmp_path, budget=2)
    calls = _install_fake_execution(monkeypatch)

    class Planner:
        def __init__(self):
            self.phases = []

        def replan_from_diagnostics(self, original, diagnostic, **kwargs):
            self.phases.append(diagnostic['phase_id'])
            revised = original.model_copy(deep=True)
            if diagnostic['phase_id'] == 'analyze':
                revised.plan_version += 1
                _step(revised, 3).output_filename = 'final_after_new_evidence'
            return revised

    planner = Planner()
    outcome = _run(tmp_path, plan, source, data, meta, planner)
    assert outcome['status'] == 'completed', outcome
    assert planner.phases == ['prepare', 'analyze']
    assert [name for name, _ in calls] == [XCMS, STATS, PCA]
    trace = json.loads((Path(outcome['run_dir']) / 'replan_trace.json').read_text())
    assert any(row.get('trigger_phase') == 'analyze' and row.get('status') == 'ok'
               for row in trace['replans'])
    assert not trace['invalidated_phase_attempts']


def test_recovered_invalidated_failure_is_history_not_current_degradation(tmp_path, monkeypatch):
    plan, source, data, meta = _build_plan(tmp_path, budget=2)
    calls = []

    async def fake_tool(name, args):
        calls.append((name, dict(args)))
        out = Path(args['output_dir'])
        out.mkdir(parents=True, exist_ok=True)
        if name == STATS and len(calls) == 2:
            # The 02 recipe aborts before publishing any consumer view.
            return SimpleNamespace(isError=True, content=[SimpleNamespace(
                type='text', text='Actual fitting error; no matrix produced')])
        if name == XCMS:
            (out / 'feature_table.csv').write_text('feature_id,mz,rt,A,B\nF1,100,20,10,15\n')
        return _tool_result(name, out, len(calls))

    async def real_core(stages, config):
        return await execute_plan(stages, config=config, call_tool=fake_tool)

    monkeypatch.setattr(run_executor, 'execute_plan', real_core)

    class Planner:
        def replan_from_diagnostics(self, original, diagnostic, **kwargs):
            revised = original.model_copy(deep=True)
            if diagnostic['phase_id'] == 'analyze':
                revised.plan_version += 1
                # 02 owns KNN + filtering as one fixed recipe; the only explicit
                # fitting knob exposed by the current public signature is
                # knn_neighbors (there is no separate kNN tool anymore).
                _step(revised, 2).tool_parameters = {
                    STATS: {**_recipe(meta), 'knn_neighbors': 3}}
                revised.replan_records = [ReplanRecord(
                    version=revised.plan_version, trigger_phase='analyze',
                    diagnostic_facts=['execution_facts: actual fitting failure'],
                    reasons=['explicit changed fitting configuration after new failure'])]
            return revised

    outcome = _run(tmp_path, plan, source, data, meta, Planner())
    assert outcome['status'] == 'completed', outcome
    assert [name for name, _ in calls] == [XCMS, STATS, STATS, PCA]
    root = Path(outcome['run_dir'])
    trace = json.loads((root / 'replan_trace.json').read_text())
    assert any(row['phase_id'] == 'analyze' for row in trace['invalidated_phase_attempts'])
    assert 'phase_failed:analyze' not in outcome['degraded_reasons']
    receipt = json.loads((root / 'phase_attempts/analyze/attempt_2/execution_receipt.json').read_text())
    assert receipt['status'] == 'aborted'
    assert receipt['exit_code'] != 0


def test_duplicate_scientific_attempt_halts(tmp_path, monkeypatch):
    plan, source, data, meta = _build_plan(tmp_path, budget=2)
    calls = _install_fake_execution(monkeypatch)
    outcome = _run(tmp_path, plan, source, data, meta, _RepeatingUpstreamPlanner())

    assert outcome["status"] == "completed", outcome
    names = [name for name, _ in calls]
    # prepare was recomputed exactly once after the upstream revision and then
    # the repeated attempt halted instead of looping. Only the 01 phase re-ran:
    # the repeated upstream revision is never accepted, so the 02/03 suffix keeps
    # its single execution at the SUPERSEDED attempt above.
    assert names.count(XCMS) == 2, calls
    assert names.count(STATS) == 1, calls
    assert names.count(PCA) == 1, calls

    root = Path(outcome["run_dir"])
    trace = json.loads((root / "replan_trace.json").read_text(encoding="utf-8"))
    assert any(entry.get("status") == "duplicate" for entry in trace["replans"])
    revision = [entry for entry in trace["replans"] if entry.get("upstream_invalidation")]
    assert revision and revision[0]["upstream_invalidation"][
        "invalidated_attempted_phases"] == ["prepare"]


def test_upstream_change_without_evidence_is_rejected(tmp_path, monkeypatch):
    plan, source, data, meta = _build_plan(tmp_path, budget=2)
    calls = _install_fake_execution(monkeypatch)
    outcome = _run(tmp_path, plan, source, data, meta, _NoEvidencePlanner())

    # Explicit failure: the unverified change is rejected, never applied.
    assert outcome["status"] == "partial", outcome
    assert [name for name, _ in calls] == [XCMS, STATS, PCA], calls
    assert "upstream_change_without_evidence" in outcome["degraded_reasons"]

    root = Path(outcome["run_dir"])
    trace = json.loads((root / "replan_trace.json").read_text(encoding="utf-8"))
    rejected = [entry for entry in trace["replans"]
                if entry.get("status") == "rejected_unverified_upstream_change"]
    assert rejected, trace["replans"]
    assert not trace["invalidated_phase_attempts"]


def test_description_edit_is_not_recomputation(tmp_path, monkeypatch):
    plan, source, data, meta = _build_plan(tmp_path, budget=1)
    calls = _install_fake_execution(monkeypatch)
    outcome = _run(tmp_path, plan, source, data, meta, _DescriptionOnlyPlanner())

    assert outcome["status"] == "completed", outcome
    assert [name for name, _ in calls] == [XCMS, STATS, PCA], calls
    trace = json.loads(
        (Path(outcome["run_dir"]) / "replan_trace.json").read_text(encoding="utf-8"))
    assert any(entry.get("status") == "duplicate" for entry in trace["replans"])
    assert not trace["invalidated_phase_attempts"]
