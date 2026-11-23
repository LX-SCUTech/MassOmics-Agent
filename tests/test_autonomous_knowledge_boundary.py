"""Regression coverage for the generic-only evidence boundary.

These tests exercise the public retrieval, template, skill and direct-result
entry points independently of a built Chroma index.
"""

import json
from pathlib import Path

from plan.knowledge import KnowledgeBase, SkillLibrary
from plan.knowledge import _workflow_review_text
from plan.retrieval import (
    KNOWLEDGE_POLICY_GENERIC_ONLY,
    RetrievalRequest,
    RetrievalResponse,
    RetrievalResult,
    HybridRetriever,
    classify_source_provenance,
)
from plan.skill_loader import declared_tools, load_skill_text
from plan.source_review import SCHEMA_VERSION, content_fingerprint, is_reviewed_generic_source


def _workflows(tmp_path: Path) -> Path:
    path = tmp_path / "workflows.json"
    path.write_text(json.dumps([
        {"name": "reviewed-tool", "source_type": "tool_reference", "description": "MZmine"},
        {"name": "reviewed-method", "source_type": "method_general", "description": "QC"},
        {"name": "unknown", "description": "unverified"},
        {"name": "recipe", "source_type": "reproduction_recipe", "description": "paper"},
    ]), encoding="utf-8")
    return path


def _approve(monkeypatch, tmp_path, source_path, text, source_type="method_general"):
    path = tmp_path / "trusted-review.json"
    records = json.loads(path.read_text()) if path.exists() else {"schema_version": SCHEMA_VERSION, "entries": []}
    records["entries"].append({
        "source_path": str(source_path), "content_hash": content_fingerprint(text),
        "source_type": source_type, "review_status": "approved",
        "original_source": "https://example.org/method", "reviewer": "test-reviewer",
        "reviewed_at": "2026-10-08", "scope": "synthetic policy regression only",
    })
    path.write_text(json.dumps(records), encoding="utf-8")
    monkeypatch.setenv("MOA_SOURCE_REVIEW_MANIFEST", str(path))


def test_labels_and_doi_are_not_approval(tmp_path, monkeypatch):
    monkeypatch.delenv("MOA_SOURCE_REVIEW_MANIFEST", raising=False)
    assert classify_source_provenance({"source_type": "tool_reference", "source_id": "DOI:10.1/tool"}) == "generic"
    assert classify_source_provenance({"source_type": "method_general", "source_id": "DOI:10.1/method"}) == "generic"
    assert classify_source_provenance({"source_type": "application_paper"}) == "application"
    assert classify_source_provenance({"source_type": "mixed"}) == "mixed"
    assert classify_source_provenance({}) == "unknown"

    for label in ("tool_reference", "method_general", "unknown"):
        assert not is_reviewed_generic_source({
            "source_type": label, "source_path": "clean.txt", "reviewed": True,
            "review_status": "approved", "application_free": True,
        }, "Application paper patient samples and author-specific settings.")
    kb = KnowledgeBase(str(_workflows(tmp_path)), knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY)
    assert kb.workflows == []
    assert kb.search_templates("anything") == []


def test_application_prose_cannot_be_admitted_by_mistyped_review(tmp_path, monkeypatch):
    text = "Application paper: we recruited 32 patient samples and used author-specific parameters."
    _approve(monkeypatch, tmp_path, "renamed-tool.txt", text, "tool_reference")
    assert not is_reviewed_generic_source({"source_path": "renamed-tool.txt", "source_type": "tool_reference"}, text)
    assert not is_reviewed_generic_source({"source_path": "renamed-tool.txt", "source_type": "mixed"}, text)


class _Retriever:
    def retrieve(self, request):
        app = RetrievalResult(
            chunk_id="app", text="application", source_path="paper.txt",
            source_id="DOI:10.1/app", title="app", source_type="application_paper",
            domain="method_param", platform="", data_stage="", analysis_stage="",
            tool="", quality_score=0, index_version="x", score=0.0, channels=(),
        )
        return RetrievalResponse("ok", request, (app,))


def test_direct_retrieve_filters_untrusted_results_even_from_custom_retriever(tmp_path, monkeypatch):
    monkeypatch.delenv("MOA_SOURCE_REVIEW_MANIFEST", raising=False)
    kb = KnowledgeBase(str(_workflows(tmp_path)), knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY)
    kb._retriever = _Retriever()
    response = kb.retrieve(RetrievalRequest(purpose="method", query="q"))
    assert response.status == "insufficient"
    assert response.results == ()


def test_skill_loader_has_an_explicit_generic_only_gate(tmp_path, monkeypatch):
    root = tmp_path / "skills"
    (root / "reviewed").mkdir(parents=True)
    (root / "reviewed" / "SKILL.md").write_text(
        "---\nmetadata:\n  source_type: method_general\n---\n# reviewed\n", encoding="utf-8"
    )
    (root / "paper_recipe").mkdir()
    (root / "paper_recipe" / "SKILL.md").write_text(
        "---\nmetadata:\n  source_type: application_paper\n---\n# paper_recipe\n", encoding="utf-8"
    )
    monkeypatch.setenv("MOA_SKILLS_DIR", str(root))
    _approve(monkeypatch, tmp_path, root / "reviewed" / "SKILL.md",
             (root / "reviewed" / "SKILL.md").read_text())
    assert load_skill_text("reviewed", knowledge_policy="generic_only")
    assert load_skill_text("paper_recipe", knowledge_policy="generic_only") == ""
    assert load_skill_text("paper_recipe")
    assert declared_tools("paper_recipe", knowledge_policy="generic_only") == {}
    assert SkillLibrary(str(root), knowledge_policy="generic_only").enabled_names() == ["reviewed"]


def test_reviewed_method_doi_is_allowed_and_content_changes_revoke_admission(tmp_path, monkeypatch):
    text = "General peak detection method. DOI:10.1234/algorithm"
    metadata = {"source_path": "methods/algorithm.txt", "source_type": "method_general",
                "source_id": "DOI:10.1234/algorithm", "content_hash": content_fingerprint(text)}
    _approve(monkeypatch, tmp_path, metadata["source_path"], text)
    assert is_reviewed_generic_source(metadata, text)
    assert HybridRetriever._compatible(metadata, RetrievalRequest(
        purpose="method", query="peak detection", knowledge_policy="generic_only"))
    assert not is_reviewed_generic_source(metadata, text.replace("DOI:10.1234/algorithm", ""))
    assert not is_reviewed_generic_source({**metadata, "source_path": "renamed.txt"}, text)
    assert not is_reviewed_generic_source(metadata, text + " Patient-specific settings.")


def test_template_storage_and_direct_results_share_trusted_review_gate(tmp_path, monkeypatch):
    workflows = _workflows(tmp_path)
    body = {"name": "verified", "description": "QC method", "source_type": "method_general",
            "source_path": "templates/qc.json"}
    workflows.write_text(json.dumps([body]), encoding="utf-8")
    _approve(monkeypatch, tmp_path, body["source_path"], _workflow_review_text(body))
    kb = KnowledgeBase(str(workflows), knowledge_policy="generic_only")
    assert len(kb.workflows) == 1
    kb.workflows.append({"name": "forged", "source_type": "tool_reference"})
    assert [row["name"] for row in kb.search_templates("anything")] == ["verified"]
    result = _Retriever().retrieve(RetrievalRequest(purpose="method", query="q")).results[0]
    method = result.__class__(**{**result.__dict__, "source_type": "method_general",
                               "source_path": "methods/general.txt", "text": "General method DOI:10.1234/method"})
    _approve(monkeypatch, tmp_path, method.source_path, method.text)
    kb._retriever = type("Retriever", (), {"retrieve": lambda self, request: RetrievalResponse("ok", request, (method,))})()
    assert kb.retrieve(RetrievalRequest(purpose="method", query="q")).results == (method,)
