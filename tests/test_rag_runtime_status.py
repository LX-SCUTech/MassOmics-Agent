import json

import chromadb

import agent_a
from plan.build_curated_rag import COLLECTIONS
from plan.embedding import NGramEmbedding
from plan.knowledge import KnowledgeBase


def _workflows(tmp_path):
    path = tmp_path / "workflows.json"
    path.write_text(json.dumps([{
        "name": "LC-MS workflow",
        "description": "LC-MS peak detection",
        "keywords": ["LC-MS"],
        "domains": ["untargeted"],
        "steps": ["peak detection"],
        "known_tools": ["XCMS"],
    }]), encoding="utf-8")
    return path


def test_knowledge_base_reports_missing_curated_rag_and_keeps_template_fallback(tmp_path):
    missing_index = tmp_path / "missing-index"
    kb = KnowledgeBase(
        str(_workflows(tmp_path)),
        curated_chroma_path=str(missing_index),
    )

    status = kb.rag_status()
    context = kb.as_prompt_context("LC-MS")

    assert status["status"] == "degraded"
    assert status["reason"] == "missing"
    assert status["collections"] == []
    assert "内置模板" in status["message"]
    assert "LC-MS workflow" in context
    assert not kb.has_curated()
    assert KnowledgeBase.inspect_rag(str(missing_index))["reason"] == "missing"


def test_knowledge_base_surfaces_manifest_failure_without_echoing_manifest_values(tmp_path):
    index = tmp_path / "index"
    index.mkdir()
    secret_marker = "secret-token-must-not-be-logged"
    (index / "index_manifest.json").write_text(
        json.dumps({"unexpected": secret_marker}),
        encoding="utf-8",
    )
    kb = KnowledgeBase(str(_workflows(tmp_path)), curated_chroma_path=str(index))

    status = kb.rag_status()

    assert status["status"] == "degraded"
    assert status["reason"] == "manifest_corrupt"
    assert secret_marker not in status["message"]
    assert kb.search_literature("LC-MS") == ""


def test_knowledge_base_reports_ready_versioned_collections(tmp_path):
    index = tmp_path / "index"
    client = chromadb.PersistentClient(path=str(index))
    embedding = NGramEmbedding()
    required = ("workflow", "method_param", "figure_report")
    for domain in required:
        client.create_collection(COLLECTIONS[domain], embedding_function=embedding)
    manifest = {
        "index_version": "test-v2.1",
        "embedding": {"name": embedding.name(), "dimension": 512},
        "collections": {
            domain: {"name": COLLECTIONS[domain], "count": 0}
            for domain in required
        },
    }
    (index / "index_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    kb = KnowledgeBase(str(_workflows(tmp_path)), curated_chroma_path=str(index))

    assert kb.rag_status() == {
        "status": "ready",
        "reason": "",
        "message": "文献 RAG 已加载。",
        "index_version": "test-v2.1",
        "collections": list(required),
    }
    assert kb.has_curated()
    assert KnowledgeBase.inspect_rag(str(index))["status"] == "ready"


def test_agent_a_prints_structured_degraded_rag_status(capsys):
    class FakeKnowledgeBase:
        def rag_status(self):
            return {
                "status": "degraded",
                "reason": "embedding_incompatible",
                "message": "文献 RAG 降级 [embedding_incompatible]；继续使用内置模板。",
                "index_version": "",
                "collections": [],
            }

    agent_a._print_rag_status(FakeKnowledgeBase())

    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "embedding_incompatible" in output
    assert "继续使用内置模板" in output
