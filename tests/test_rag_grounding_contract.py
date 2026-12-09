"""RAG state and evidence semantics across planning entry points; no remote LLM."""

import json
from types import SimpleNamespace

import pytest

from plan.knowledge import KnowledgeBase
from plan.planner import Planner
from plan.retrieval import RetrievalRequest, RetrievalResponse, RetrievalResult
from plan.schema import FigureRequirement, PlanDocument, PlotSpec


def _reviewed_reground_fixture(tmp_path, *, forged=False, dict_reference=False, review_manifest=None):
    from dataclasses import replace
    from plan.tool_decisions import refresh_tool_decisions
    state = {'chunk': 'chunk-1', 'status': 'ok'}
    kb = _kb(tmp_path, source_review_manifest=review_manifest)
    def retrieve(request):
        return RetrievalResponse(status=state['status'], request=request,
            results=(replace(_hit(), chunk_id=state['chunk']),) if state['status'] == 'ok' else ())
    kb._retriever = SimpleNamespace(retrieve=retrieve)
    response = {}
    planner = Planner(kb, completion=lambda messages: json.dumps(response))
    base = _plan()
    base.steps[0].tools = ['ms_preprocessing_xcms']
    base.steps[0].tool_parameters = {'ms_preprocessing_xcms': {'parameters': {'ppm': 15}}}
    plan = planner.reground(base, base.goal, 'mzML', {'platform': 'lcms'})
    if forged:
        plan.steps[0].evidence_refs.append(plan.steps[0].evidence_refs[0].model_copy(
            update={'chunk_id': 'never-retrieved'}))
    payload = plan.model_dump()
    payload['tool_selection_version'] = 1
    refresh_tool_decisions(payload)
    row = payload['method_trace']['tool_decisions'][0]
    row.update(decision_reason='A reviewed current method and cited evidence',
               evidence_sufficiency='limited', review_reason='Accept current method',
               knowledge_refs=['never-retrieved' if forged else 'chunk-1'])
    if dict_reference:
        row['knowledge_refs'] = [{'chunk_id': value} for value in row['knowledge_refs']]
    response['tool_decisions'] = [row]
    reviewed = planner.review_tool_decisions(PlanDocument(**payload))
    return planner, reviewed, state, retrieve


@pytest.mark.parametrize('dict_reference', [False, True])
def test_final_reground_preserves_reviewed_real_source_across_alias_bindings(tmp_path, dict_reference):
    from plan.validate_tools import to_mcp_plan
    from plan.tool_decisions import decision_errors
    planner, plan, state, _ = _reviewed_reground_fixture(tmp_path, dict_reference=dict_reference)
    # Match CLI's reviewed semantic -> executable aliases/bindings -> final reground.
    plan = PlanDocument(**to_mcp_plan(plan.model_dump()))
    state['chunk'] = 'chunk-2'
    result = planner.reground(plan, plan.goal, 'mzML', {'platform': 'lcms'})
    assert {r.chunk_id for r in result.steps[0].evidence_refs} == {'chunk-1', 'chunk-2'}
    assert result.method_trace.tool_decisions[0]['knowledge_refs'] == (
        [{'chunk_id': 'chunk-1'}] if dict_reference else ['chunk-1'])
    assert decision_errors(result.model_dump()) == []
    assert result.steps[0].confidence == 0


@pytest.mark.parametrize('change', ['parameters', 'index', 'unavailable', 'disabled'])
def test_reground_does_not_resurrect_sources_after_invalidating_changes(tmp_path, change):
    planner, plan, state, retrieve = _reviewed_reground_fixture(tmp_path)
    state['chunk'] = 'chunk-2'
    if change == 'parameters':
        next(iter(plan.steps[0].tool_parameters.values()))['parameters']['ppm'] = 25
    elif change == 'index':
        planner.kb._retriever = SimpleNamespace(retrieve=retrieve)
    elif change == 'unavailable':
        state['status'] = 'unavailable'
    else:
        planner.kb._retriever = None
    result = planner.reground(plan, plan.goal, 'mzML', {'platform': 'lcms'})
    assert 'chunk-1' not in {r.chunk_id for r in result.steps[0].evidence_refs}


def test_review_does_not_make_never_retrieved_source_trusted(tmp_path):
    from plan.tool_decisions import decision_errors
    planner, plan, state, _ = _reviewed_reground_fixture(tmp_path, forged=True)
    state['chunk'] = 'chunk-2'
    result = planner.reground(plan, plan.goal, 'mzML', {'platform': 'lcms'})
    assert 'never-retrieved' not in {r.chunk_id for r in result.steps[0].evidence_refs}
    assert any('not grounded' in e['note'] for e in decision_errors(result.model_dump()))


def test_reground_invalidates_approval_when_source_review_changes_in_place(tmp_path):
    manifest = tmp_path / 'source_reviews.json'
    manifest.write_text('{"revision":1}')
    planner, plan, state, _ = _reviewed_reground_fixture(tmp_path, review_manifest=str(manifest))
    state['chunk'] = 'chunk-2'
    manifest.write_text('{"revision":2}')
    result = planner.reground(plan, plan.goal, 'mzML', {'platform': 'lcms'})
    assert 'chunk-1' not in {r.chunk_id for r in result.steps[0].evidence_refs}


def _plan():
    return PlanDocument(goal="LC-MS feature detection", steps=[{
        "step_number": 1, "stage": "feature_detection", "description": "centWave",
        "tools": ["ms_preprocessing_xcms"], "tool_parameters": {"ms_preprocessing_xcms": {"parameters": {"ppm": 15}}},
    }])


def _hit():
    return RetrievalResult(
        chunk_id="chunk-1", text="centWave ppm 15 for LC-MS.",
        source_path="paper.txt", source_id="DOI:10.1/paper", title="Paper",
        source_type="paper", domain="method_param", platform="lcms",
        data_stage="converted", analysis_stage="feature_detection", tool="XCMS",
        quality_score=70, index_version="test", score=0.8, channels=("bm25",),
    )


def _kb(tmp_path, **kwargs):
    path = tmp_path / "workflows.json"
    path.write_text("[]")
    kb = KnowledgeBase(str(path), skills_dir=str(tmp_path / "no-skills"), **kwargs)
    kb.knowledge_context = {"knowledge_policy": "legacy", "source_review_manifest": ""}
    return kb


def test_missing_and_disabled_indexes_return_different_retrieval_states(tmp_path):
    request = RetrievalRequest(purpose="method", query="centWave")
    assert _kb(tmp_path).retrieve(request).status == "disabled"
    missing = _kb(tmp_path, curated_chroma_path=str(tmp_path / "absent"))
    assert missing.retrieve(request).status == "unavailable"


def test_query_failure_is_unavailable_without_exposing_exception(tmp_path):
    kb = _kb(tmp_path)

    def fail(request):
        raise RuntimeError("private-token-or-host-path")

    kb._retriever = SimpleNamespace(retrieve=fail)
    response = kb.retrieve(RetrievalRequest(purpose="method", query="centWave"))
    assert response.status == "unavailable"
    assert not response.results
    assert "private-token" not in json.dumps(response.to_dict())


def test_retrieval_score_never_becomes_scientific_confidence():
    plan = Planner._attach_evidence(_plan(), {1: [("method", _hit())]})
    step = plan.steps[0]
    assert step.confidence == 0.0
    assert step.relevance_score == 0.8
    assert step.evidence_status == "ok"
    assert step.evidence_refs[0].score_kind == "relevance_rank"
    assert step.evidence_refs[0].support == "retrieved"
    assert "检索候选" in plan.to_markdown()


def test_reground_clears_stale_evidence_when_rag_is_disabled(tmp_path):
    planner = object.__new__(Planner)
    planner.kb = _kb(tmp_path)
    plan = Planner._attach_evidence(_plan(), {1: [("method", _hit())]})
    plan = planner.reground(plan, plan.goal, "mzML")
    assert plan.steps[0].evidence_refs == []
    assert plan.steps[0].evidence_status == "disabled"


def test_generate_restores_extracted_figures_after_evidence_revision(monkeypatch, tmp_path):
    from plan import figure_requirements

    requirement = FigureRequirement(
        name="Paired assay", chart_type="correlation_heatmap", reference_panel="Fig. 8",
        applicability="blocked", reason="No paired measurements",
        plot_config_hint={"unavailable_observations": "No paired measurements"},
    )
    kb = _kb(tmp_path)
    kb._retriever = SimpleNamespace(retrieve=lambda request: RetrievalResponse(
        status="ok", request=request, results=(_hit(),),
    ))
    responses = [_plan().model_dump(), _plan().model_dump()]
    for response in responses:
        response.pop("figure_requirements")
    planner = Planner(kb, completion=lambda *_: json.dumps(responses.pop(0)))
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "registered tools")
    monkeypatch.setattr("plan.reference_processing.prepare_references",
                        lambda *a, **kw: ("本地参考资料: synthetic.md", []))
    monkeypatch.setattr(figure_requirements, "extract_reference_figures", lambda *args: {
        "figure_requirements": [requirement.model_dump()],
    })

    result = planner.generate(str(tmp_path), "mzML", _plan().goal, references="synthetic")

    assert not responses
    assert result.plot_specs == []
    assert result.figure_requirements == [requirement]
    assert result.steps[0].evidence_refs[0].chunk_id == "chunk-1"


@pytest.mark.parametrize("entrypoint", ["generate", "reground"])
@pytest.mark.parametrize("status", ["ok", "insufficient"])
def test_planning_entrypoints_attach_retrieval_evidence(monkeypatch, tmp_path, entrypoint, status):
    kb = _kb(tmp_path)
    kb._retriever = SimpleNamespace(retrieve=lambda request: RetrievalResponse(
        status=status, request=request, results=(_hit(),) if status == "ok" else (),
    ))
    plan = _plan()
    plan.plot_specs = [PlotSpec(
        plot_id="pca", chart_type="scatter", source_artifact="statistics",
        field_mapping={"x": "PC1", "y": "PC2"}, output_file="pca.png",
    )]
    planner = Planner(kb, completion=lambda *_: plan.to_json())
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "registered tools")
    requirement = FigureRequirement(name="PCA", chart_type="pca", reference_panel="Fig. 5A")
    if entrypoint == "generate":
        result = planner.generate(str(tmp_path), "mzML", plan.goal)
        # Executable plots are compiled from registered outputs, not model JSON.
        assert result.plot_specs == []
        item = result.steps[0]
        purpose = "method"
    else:
        planner._figure_requirements = [requirement]
        result = planner.reground(plan, plan.goal, "mzML")
        assert result.figure_requirements == [requirement]
        item = result.plot_specs[0]
        purpose = "figure"

    assert item.evidence_status == status
    assert item.confidence == 0.0
    assert item.relevance_score == (0.8 if status == "ok" else 0.0)
    if status == "ok":
        assert item.evidence_refs[0].chunk_id == "chunk-1"
        assert item.evidence_refs[0].source_path == "paper.txt"
        assert item.evidence_refs[0].purpose == purpose
    else:
        assert item.evidence_refs == []


@pytest.mark.parametrize("has_empty_requirements", [False, True])
def test_attach_plot_evidence_preserves_plan_without_instance_requirements(has_empty_requirements):
    planner = object.__new__(Planner)
    if has_empty_requirements:
        planner._figure_requirements = []
    requirement = FigureRequirement(name="Hierarchy", chart_type="hca_dendrogram")
    plan = PlanDocument(goal="Hierarchy", figure_requirements=[requirement])

    result = planner._attach_plot_evidence(plan, {})

    assert result.figure_requirements == [requirement]


def test_parameter_query_is_distinct_from_method_query():
    requests = []

    def retrieve(request):
        requests.append(request)
        return RetrievalResponse(status="insufficient", request=request, results=())

    planner = object.__new__(Planner)
    planner.kb = SimpleNamespace(retrieve=retrieve)
    planner._retrieve_step_evidence(_plan(), "feature detection", "LC-MS mzML")
    assert [r.purpose for r in requests] == ["method", "parameter"]
    assert requests[0].query != requests[1].query
    assert "ppm" in requests[1].query


def test_old_plan_confidence_is_readable_but_not_reinterpreted():
    plan = _plan().model_dump()
    plan["steps"][0]["confidence"] = 0.77
    restored = PlanDocument(**plan)
    assert restored.steps[0].confidence == 0.77
    assert restored.steps[0].evidence_status == "unverified"


def test_web_loader_uses_same_curated_path_and_catalog(monkeypatch, tmp_path):
    import config
    import plan.knowledge
    from web_frontend.backend.agent_a import massomics_planner as web

    (tmp_path / "data/kb").mkdir(parents=True)
    (tmp_path / "data/kb/workflows.json").write_text("[]")
    context = {"knowledge_policy": "generic_only", "curated_chroma_path": "/chosen/index",
               "source_review_manifest": "/chosen/reviews.json"}
    monkeypatch.setattr(config, "knowledge_context", lambda *_args, **_kwargs: dict(context))
    monkeypatch.setattr(config, "prepare_knowledge_index", lambda path: "/runtime" + path)
    monkeypatch.setattr(config, "KB_PATH", str(tmp_path / "data/kb/workflows.json"))
    monkeypatch.setattr(config, "MOA_TOOL_CATALOG_PATH", "/chosen/catalog")
    captured = {}

    def constructor(*args, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace()

    monkeypatch.setattr(plan.knowledge, "KnowledgeBase", constructor)
    web._load_knowledge_base(tmp_path)
    assert captured["curated_chroma_path"] == "/runtime/chosen/index"
    assert captured["source_review_manifest"] == "/chosen/reviews.json"
    assert captured["knowledge_policy"] == "generic_only"
    assert captured["tool_catalog_path"] == "/chosen/catalog"


def test_web_uses_shared_generation_and_constraint_check(monkeypatch, tmp_path):
    from plan import validate_tools
    from web_frontend.backend.agent_a import massomics_planner as web

    kb = _kb(tmp_path)
    monkeypatch.setattr(web, "massomics_available", lambda *_: True)
    monkeypatch.setattr(web, "massomics_root", lambda *_: tmp_path)
    monkeypatch.setattr(web, "_load_knowledge_base", lambda *_, **kwargs: kb)
    monkeypatch.setattr(web, "_inspect_data", lambda *_: "LC-MS")
    monkeypatch.setattr(web, "_inspect_metadata", lambda *_: "")
    monkeypatch.setattr(web, "plan_document_to_tasks", lambda *a, **kw: [])
    monkeypatch.setattr(Planner, "_tool_catalog_ctx", lambda *_: "tools contract")
    seen = []

    def check(planner, kb_path, goal, data_path, data_desc, **kwargs):
        seen.append((goal, data_desc, kwargs))
        return planner.generate(data_path, data_desc, goal, **kwargs), []

    monkeypatch.setattr(validate_tools, "plan_with_tool_check", check)

    class LLM:
        def think_complete(self, messages, **kwargs):
            role = kwargs.get("role")
            if role == "knowledge":
                return '{"action":"finalize","brief":{}}'
            if role == "core_planner":
                assert json.loads(messages[1]["content"])["tool_catalog"] == "tools contract"
                return '{"goal":"test","steps":[]}'
            if role == "scientific_reviewer":
                return '{"verdict":"pass","tool_decisions":[]}'
            assert role == "visualization_report"
            return '{}'

    _, plan, meta = web.run_massomics_planning(
        user_message="test", goal="test", data_list="mzML", paths={"upload": str(tmp_path)},
        registered_tools=[], llm_client=LLM(),
    )
    assert len(seen) == 1
    assert plan["goal"] == "test"
    assert meta["rag_status"]["status"] == "disabled"


def test_web_and_cli_apply_same_evidence_revision(monkeypatch, tmp_path):
    from plan import validate_tools
    from web_frontend.backend.agent_a import massomics_planner as web

    kb = _kb(tmp_path)
    kb._retriever = SimpleNamespace(retrieve=lambda request: RetrievalResponse(
        status="ok", request=request, results=(_hit(),),
    ))
    monkeypatch.setattr(Planner, "_tool_catalog_ctx", lambda *_: "registered tools")
    monkeypatch.setattr(web, "massomics_available", lambda *_: True)
    monkeypatch.setattr(web, "massomics_root", lambda *_: tmp_path)
    monkeypatch.setattr(web, "_load_knowledge_base", lambda *_, **kwargs: kb)
    monkeypatch.setattr(web, "_inspect_data", lambda *_: "")
    monkeypatch.setattr(web, "_inspect_metadata", lambda *_: "")
    monkeypatch.setattr(web, "plan_document_to_tasks", lambda *a, **kw: [])
    monkeypatch.setattr(validate_tools, "plan_with_tool_check", lambda planner, kb_path, goal, path, desc, **kw:
                        (planner.generate(path, desc, goal, **kw), []))
    initial = _plan().model_dump()
    class LLM:
        def __init__(self):
            self.prompts = []
            self.reviews = 0
            self.generated = False

        def think_complete(self, messages, **kwargs):
            role = kwargs.get("role")
            inputs = json.loads(messages[1]["content"])
            self.prompts.append((role, inputs))
            if role == "knowledge":
                return '{"action":"finalize","brief":{}}'
            if role == "core_planner" and not self.generated:
                self.generated = True
                return json.dumps(initial)
            if role == "core_planner":
                assert inputs["scientific_concerns"]
                return json.dumps({"patch_reason": "Review centWave mass tolerance", "operations": [{
                    "op": "update_tool_parameters", "step_number": 1,
                    "tool": "ms_preprocessing_xcms", "set_parameters": {"parameters": {"ppm": 12}},
                }]})
            if role == "scientific_reviewer":
                self.reviews += 1
                assert inputs["step_evidence"]["1"][0]["chunk_id"] == "chunk-1"
                if self.reviews == 1:
                    return json.dumps({"verdict": "revise", "scientific_concerns": [{
                        "step_number": 1, "field": "tool_parameters", "reason": "Review ppm using evidence",
                        "suggested_fix": "Set ppm to 12",
                    }]})
                from plan.tool_decisions import refresh_tool_decisions
                payload = inputs["plan"]
                payload["method_trace"]["tool_decisions"] = []
                refresh_tool_decisions(payload)
                rows = payload["method_trace"]["tool_decisions"]
                for row in rows:
                    row.update(decision_reason="Use reviewed LC-MS mass tolerance", evidence_sufficiency="limited",
                               review_reason="Reviewed retrieved centWave evidence", knowledge_refs=["chunk-1"])
                return json.dumps({"verdict": "pass", "tool_decisions": rows})
            assert role == "visualization_report"
            return '{}'

    cli_llm = LLM()
    cli = Planner(kb, completion=cli_llm.think_complete)
    expected = cli.generate(str(tmp_path), "mzML", "feature detection")
    web_llm = LLM()
    _, actual, _ = web.run_massomics_planning(
        user_message="feature detection", goal="feature detection", data_list="mzML",
        paths={"upload": str(tmp_path)}, registered_tools=[], llm_client=web_llm,
    )
    expected_roles = ["knowledge", "core_planner", "scientific_reviewer", "core_planner",
                      "scientific_reviewer", "visualization_report"]
    assert [role for role, _ in cli_llm.prompts] == [role for role, _ in web_llm.prompts] == expected_roles
    assert actual["steps"][0]["tool_parameters"] == expected.steps[0].tool_parameters == {"ms_preprocessing_xcms": {"parameters": {"ppm": 12}}}
    assert actual["steps"][0]["evidence_refs"] == [r.model_dump() for r in expected.steps[0].evidence_refs]
