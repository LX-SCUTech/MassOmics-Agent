from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from agent_c import report_insights, runner
from agent_c.plotting import literature_plot_knowledge, literature_rag


@pytest.fixture(autouse=True)
def isolate_retriever_cache():
    literature_rag.clear_retriever_cache()
    yield
    literature_rag.clear_retriever_cache()


@dataclass(frozen=True)
class _FakeRequest:
    purpose: str
    query: str
    platform: str = ""
    data_stage: str = ""
    analysis_stage: str = ""
    top_k: int = 6
    candidate_k: int = 30
    knowledge_policy: str = "generic_only"


def _install_fake_retrieval(monkeypatch, *, chroma_path: Path):
    created: list[Path] = []
    requests: list[_FakeRequest] = []

    class FakeRetriever:
        def __init__(self, path, **kwargs):
            created.append(Path(path))

        def retrieve(self, request):
            requests.append(request)
            result = SimpleNamespace(
                chunk_id="figure-report:paper-1:0",
                text="Use restrained colors and label both axes.",
                source_path="papers/paper-1.md",
                source_id="paper-1",
                title="Metabolomics figure guidance",
                source_type="paper",
                domain="figure_report",
                platform="LC-MS",
                data_stage="processed",
                analysis_stage="statistics",
                tool="",
                quality_score=90,
                index_version="v2.1",
                score=0.91,
                channels=("bm25", "dense"),
            )
            return SimpleNamespace(status="ok", results=(result,))

    config_module = ModuleType("config")
    config_module.CURATED_CHROMA_PATH = str(chroma_path)
    config_module.prepare_knowledge_index = lambda path: path
    config_module.read_run_knowledge_context = lambda *_: {
        "curated_chroma_path": str(chroma_path), "knowledge_policy": "generic_only",
        "source_review_manifest": "", "review_fingerprint": "missing"}
    retrieval_module = ModuleType("plan.retrieval")
    retrieval_module.HybridRetriever = FakeRetriever
    retrieval_module.RetrievalRequest = _FakeRequest
    from agent_c.compat import knowledge
    monkeypatch.setattr(knowledge, "read_run_knowledge_context", config_module.read_run_knowledge_context)
    monkeypatch.setattr(knowledge, "prepare_knowledge_index", config_module.prepare_knowledge_index)
    from agent_c.compat import retrieval
    monkeypatch.setattr(retrieval, "HybridRetriever", retrieval_module.HybridRetriever)
    monkeypatch.setattr(retrieval, "RetrievalRequest", retrieval_module.RetrievalRequest)
    literature_rag.clear_retriever_cache()
    return created, requests


def test_retrieve_literature_uses_configured_curated_rag_and_caches_retriever(
    tmp_path, monkeypatch
):
    chroma_path = tmp_path / "curated-v2.1"
    created, requests = _install_fake_retrieval(
        monkeypatch, chroma_path=chroma_path
    )

    first = literature_rag.retrieve_literature(
        "PCA axis and palette guidance", purpose="figure", top_k=2
    )
    second = literature_rag.retrieve_literature(
        "interpret these observed results", purpose="interpretation", top_k=3
    )

    assert created == [chroma_path]
    assert [request.purpose for request in requests] == ["figure", "interpretation"]
    assert [request.top_k for request in requests] == [2, 3]
    assert first["mode"] == "curated"
    assert "Use restrained colors" in first["text"]
    assert first["sources"] == [
        {
            "chunk_id": "figure-report:paper-1:0",
            "source_id": "paper-1",
            "source_path": "papers/paper-1.md",
            "title": "Metabolomics figure guidance",
            "source_type": "paper",
            "domain": "figure_report",
            "index_version": "v2.1",
            "score": 0.91,
        }
    ]
    assert second["error"] is None
    assert first["status"] == "ok"
    assert set(first) == {"text", "mode", "sources", "error", "status", "reason", "context_status"}


def test_retrieve_literature_degrades_when_curated_rag_is_unavailable(
    tmp_path, monkeypatch
):
    class BrokenRetriever:
        def __init__(self, _path, **kwargs):
            raise RuntimeError("broken curated index")

    config_module = ModuleType("config")
    config_module.CURATED_CHROMA_PATH = str(tmp_path / "broken")
    config_module.prepare_knowledge_index = lambda path: path
    config_module.read_run_knowledge_context = lambda *_: {
        "curated_chroma_path": str(tmp_path / "broken"), "knowledge_policy": "generic_only"}
    retrieval_module = ModuleType("plan.retrieval")
    retrieval_module.HybridRetriever = BrokenRetriever
    retrieval_module.RetrievalRequest = _FakeRequest
    from agent_c.compat import knowledge
    monkeypatch.setattr(knowledge, "read_run_knowledge_context", config_module.read_run_knowledge_context)
    monkeypatch.setattr(knowledge, "prepare_knowledge_index", config_module.prepare_knowledge_index)
    from agent_c.compat import retrieval
    monkeypatch.setattr(retrieval, "HybridRetriever", retrieval_module.HybridRetriever)
    monkeypatch.setattr(retrieval, "RetrievalRequest", retrieval_module.RetrievalRequest)
    literature_rag.clear_retriever_cache()

    payload = literature_rag.retrieve_literature("PCA styling", purpose="figure")

    assert payload["text"] == ""
    assert payload["mode"] == "empty"
    assert payload["sources"] == []
    assert payload["status"] == "unavailable"
    assert "RuntimeError" in payload["error"]


def test_resource_root_is_used_by_standalone_agent_c(monkeypatch, tmp_path):
    monkeypatch.delenv("MOA_CURATED_CHROMA_PATH", raising=False)
    monkeypatch.setenv("MOA_RESOURCE_ROOT", str(tmp_path))
    import config
    from agent_c.compat import knowledge
    monkeypatch.setattr(config, "RESOURCE_ROOT", tmp_path)
    monkeypatch.setattr(knowledge, "CURATED_CHROMA_PATH", str(config._default_curated_chroma()))

    profile = tmp_path / "knowledge.json"
    profile.write_text(json.dumps({"policies": {}}))
    monkeypatch.setenv("MOA_KNOWLEDGE_CONFIG", str(profile))
    assert literature_rag._curated_chroma_path() == str(tmp_path / "chroma_v2_2")


def test_manifest_change_at_same_path_invalidates_retriever_cache(monkeypatch, tmp_path):
    created, _ = _install_fake_retrieval(monkeypatch, chroma_path=tmp_path)
    manifest = tmp_path / "index_manifest.json"
    manifest.write_text('{"index_version":"old"}')
    literature_rag.retrieve_literature("PCA")
    manifest.write_text('{"index_version":"new"}')
    literature_rag.retrieve_literature("PCA")
    assert created == [tmp_path, tmp_path]


def test_c_disabled_rag_is_distinct_from_unavailable(monkeypatch):
    config = ModuleType("config")
    config.read_run_knowledge_context = lambda *_: {"curated_chroma_path": ""}
    from agent_c.compat import knowledge
    monkeypatch.setattr(knowledge, "read_run_knowledge_context", config.read_run_knowledge_context)
    payload = literature_rag.retrieve_literature("PCA")
    assert payload["status"] == payload["mode"] == "disabled"
    assert payload["error"] is None


def test_plot_literature_query_uses_figure_purpose(monkeypatch):
    calls = []

    def fake_retrieve(query, **kwargs):
        calls.append((query, kwargs))
        return {
            "text": "figure evidence",
            "mode": "curated",
            "sources": [{"source_id": "paper-figure"}],
            "error": None,
        }

    monkeypatch.setattr(literature_plot_knowledge, "plot_rag_enabled", lambda: True)
    monkeypatch.setattr(literature_rag, "retrieve_literature", fake_retrieve)

    payload = literature_plot_knowledge.supplement_plot_literature_rag(
        plot_type="pca", goal_text="compare groups"
    )

    assert calls[0][1]["purpose"] == "figure"
    assert payload["mode"] == "curated"
    assert payload["sources"] == [{"source_id": "paper-figure"}]


def test_report_context_keeps_result_facts_separate_from_interpretation_evidence(
    monkeypatch, tmp_path
):
    calls = []

    def fake_retrieve(query, **kwargs):
        calls.append((query, kwargs))
        return {
            "text": "Published studies treat this pattern as hypothesis-generating.",
            "mode": "curated",
            "sources": [
                {
                    "source_id": "paper-interpretation",
                    "source_path": "papers/interpretation.md",
                    "index_version": "v2.1",
                }
            ],
            "error": None,
        }

    monkeypatch.setattr(literature_rag, "retrieve_literature", fake_retrieve)
    inventory = {
        "results_dir": str(tmp_path),
        "result_summary": "B observed 7 significant features.",
        "files": [],
    }
    figures = [
        {
            "figure_id": "Figure 1",
            "plot_type": "volcano",
            "status": "rendered",
            "facts": ["Significant=7"],
        }
    ]

    context = report_insights.collect_report_context(
        plan={"objective": "compare groups"},
        inventory=inventory,
        figures=figures,
    )

    assert calls[0][1]["purpose"] == "interpretation"
    assert context["result_facts"]["result_summary_excerpt"] == (
        "B observed 7 significant features."
    )
    assert context["result_facts"]["figures"][0]["facts"] == ["Significant=7"]
    assert context["literature_evidence"]["text"].startswith("Published studies")
    assert context["literature_evidence"]["sources"][0]["source_id"] == (
        "paper-interpretation"
    )


def test_report_context_degrades_to_facts_when_interpretation_rag_fails(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        literature_rag,
        "retrieve_literature",
        lambda *_args, **_kwargs: {
            "text": "",
            "mode": "empty",
            "sources": [],
            "error": "index unavailable",
        },
    )

    context = report_insights.collect_report_context(
        plan={"objective": "compare groups"},
        inventory={"results_dir": str(tmp_path), "result_summary": "B facts remain."},
        figures=[],
    )

    assert context["result_facts"]["result_summary_excerpt"] == "B facts remain."
    assert context["literature_evidence"] == {
        "text": "",
        "mode": "empty",
        "sources": [],
        "error": "index unavailable",
        "supplied_errors": [],
    }


def test_runner_preserves_report_literature_sources(monkeypatch, tmp_path):
    evidence = {
        "text": "interpretation evidence",
        "mode": "curated",
        "sources": [{"source_id": "paper-1", "index_version": "v2.1"}],
        "error": None,
    }
    captured = {}

    def fake_generate_report_insights(**kwargs):
        captured.update(kwargs)
        return {
            "markdown": "## 结果解读与科研意义\n\n基于结果事实。\n",
            "context_snapshot": {"literature_evidence": evidence},
            "figure_interpretations": [],
        }

    monkeypatch.setattr(
        report_insights, "generate_report_insights", fake_generate_report_insights
    )
    monkeypatch.setattr(
        "agent_c.figure_vision.attach_vision_to_figures",
        lambda *_args, **_kwargs: None,
    )
    from agent_c import pdf_export
    export = pdf_export.report_model_to_pdf
    exported = []
    def export_pdf(*args, **kwargs):
        path = export(*args, **kwargs)
        exported.append(path)
        return path
    monkeypatch.setattr(pdf_export, "report_model_to_pdf", export_pdf)

    manifest = runner.run_agent_c(
        plan={"goal": "compare groups", "steps": [], "visualizations": []},
        results_dir=tmp_path,
        use_llm=True,
        use_literature=True,
    )

    assert exported and exported[0].read_bytes().startswith(b"%PDF-")
    assert captured["use_literature"] is True
    assert manifest["report"]["literature_evidence"] == evidence


def test_disabled_report_literature_never_queries_index(monkeypatch, tmp_path):
    monkeypatch.setattr(literature_rag, "retrieve_literature", lambda *args, **kwargs: pytest.fail("RAG disabled"))
    context = report_insights.collect_report_context(
        plan={"objective": "compare"}, inventory={"results_dir": str(tmp_path)},
        figures=[], use_literature=False,
    )
    assert context["literature_evidence"]["mode"] == "disabled"


def test_interpretation_evidence_reaches_llm_prompt(monkeypatch, tmp_path):
    evidence = {"text": "Context, not an observation.", "mode": "curated", "sources": [{"source_id": "paper-1"}], "error": None}
    monkeypatch.setattr(literature_rag, "retrieve_literature", lambda *args, **kwargs: evidence)
    messages_seen = []

    class FakeClient:
        def think_complete(self, messages, **kwargs):
            messages_seen.extend(messages)
            return '{"summary":"Observed seven features."}'

    output = report_insights.generate_report_insights(
        plan={"objective": "compare"}, inventory={"results_dir": str(tmp_path), "result_summary": "7 features"},
        figures=[], llm_client=FakeClient(),
    )
    assert "Context, not an observation." in messages_seen[1]["content"]
    assert "paper-1" in messages_seen[1]["content"]
    assert output["context_snapshot"]["result_facts"]["result_summary_excerpt"] == "7 features"


def test_report_retries_incomplete_json_with_original_scientific_context(tmp_path):
    calls = []
    class FakeClient:
        def think_complete(self, messages, **kwargs):
            calls.append(list(messages))
            if len(calls) == 1:
                return '{"summary":"Known observations","next_steps":[]'
            return json.dumps({"summary": "Known observations", "key_findings": ["No paired assays"],
                "manuscript_sections": {
                    "abstract": "No paired assays.", "introduction": "Assay scope is limited.",
                    "methods": "Observed supplied results.", "discussion": "Further assays are needed.",
                    "conclusion": "No paired assays.", "results": [{"title": "Assay scope",
                        "text": "No paired assays.", "figure_ids": ["Figure 1"],
                        "evidence_refs": ["figure:Figure 1/data_narrative"]}]}})
    result = report_insights.generate_report_insights(
        plan={'objective': 'Only supported findings'}, inventory={'results_dir': str(tmp_path)},
        figures=[{'figure_id': 'Figure 1', 'status': 'rendered', 'facts': ['No paired assays']}],
        llm_client=FakeClient(), use_literature=False)
    assert len(calls) == 2 and 'error' not in result
    assert result['key_findings'] == ['No paired assays']
    assert calls[1][:2] == calls[0]
    assert '不得补造' in calls[1][-1]['content']


def test_report_repeated_invalid_json_remains_visible_and_bounded(tmp_path):
    calls = []
    class FakeClient:
        def think_complete(self, messages, **kwargs):
            calls.append(1)
            return '{"summary":"unfinished"'
    result = report_insights.generate_report_insights(
        plan={'objective': 'compare'}, inventory={'results_dir': str(tmp_path)},
        figures=[], llm_client=FakeClient(), use_literature=False)
    assert len(calls) == 2
    assert result['error'] and result['markdown'] == ''


def test_real_curated_index_keeps_figure_and_interpretation_domains_separate(tmp_path, monkeypatch):
    import chromadb

    from plan.build_curated_rag import COLLECTIONS
    from plan.embedding import NGramEmbedding

    index = tmp_path / "curated"
    client = chromadb.PersistentClient(path=str(index))
    embedding = NGramEmbedding()
    domains = ("workflow", "method_param", "figure_report")
    for domain in domains:
        collection = client.create_collection(COLLECTIONS[domain], embedding_function=embedding)
        collection.add(
            ids=[domain], documents=[f"PCA metabolomics interpretation figure guidance {domain}"],
            metadatas=[{
                "source_path": f"papers/{domain}.md", "source_id": domain, "title": domain,
                "source_type": "paper", "domain": domain, "index_version": "test-c-contract",
                "platform": "unspecified", "data_stage": "unspecified", "analysis_stage": "unspecified",
                "tool": "", "quality_score": 90, "quarantined": False,
            }],
        )
    (index / "index_manifest.json").write_text(json.dumps({
        "index_version": "test-c-contract", "embedding": {"name": embedding.name(), "dimension": 512},
        "collections": {domain: {"name": COLLECTIONS[domain], "count": 1} for domain in domains},
    }), encoding="utf-8")
    config = ModuleType("config")
    config.CURATED_CHROMA_PATH = str(index)
    config.prepare_knowledge_index = lambda path: path
    config.read_run_knowledge_context = lambda *_: {
        "curated_chroma_path": str(index), "knowledge_policy": "legacy"}
    from agent_c.compat import knowledge
    monkeypatch.setattr(knowledge, "read_run_knowledge_context", config.read_run_knowledge_context)
    if hasattr(config, "prepare_knowledge_index"):
        monkeypatch.setattr(knowledge, "prepare_knowledge_index", config.prepare_knowledge_index)
    figure = literature_rag.retrieve_literature("PCA metabolomics figure guidance", purpose="figure")
    interpretation = literature_rag.retrieve_literature("PCA metabolomics interpretation", purpose="interpretation")
    assert figure["mode"] == interpretation["mode"] == "curated"
    assert {source["domain"] for source in figure["sources"]} == {"figure_report"}
    assert {source["domain"] for source in interpretation["sources"]} == {"method_param"}
    assert all(not Path(source["source_path"]).is_absolute() for source in figure["sources"])
