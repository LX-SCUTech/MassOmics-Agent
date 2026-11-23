"""Focused tests for the ``generic_only`` knowledge-isolation policy.

Covers the three surfaces that must exclude application/unknown provenance
before a prompt is built:

* provenance classification and retrieval compatibility (``plan.retrieval``);
* skill-library filtering and RAG request policy (``plan.knowledge``);
* isolated planner memory performing no shared reads or writes (``plan.memory``).

The legacy default must keep the historical behaviour.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from plan import memory as memory_module  # noqa: E402
from plan.knowledge import KnowledgeBase, _workflow_review_text  # noqa: E402
from plan.source_review import SCHEMA_VERSION, content_fingerprint  # noqa: E402
from plan.retrieval import (  # noqa: E402
    KNOWLEDGE_POLICY_GENERIC_ONLY,
    KNOWLEDGE_POLICY_LEGACY,
    HybridRetriever,
    RetrievalRequest,
    RetrievalResponse,
    classify_source_provenance,
    is_generic_source,
    normalize_knowledge_policy,
)


@pytest.fixture(autouse=True)
def isolated_review_manifest(monkeypatch):
    # A caller's production manifest must not decide synthetic fixture admission.
    monkeypatch.delenv("MOA_SOURCE_REVIEW_MANIFEST", raising=False)


def _approve_source(monkeypatch, tmp_path, source_path, text, source_type="tool_reference"):
    manifest = tmp_path / "trusted-review.json"
    payload = json.loads(manifest.read_text()) if manifest.exists() else {
        "schema_version": SCHEMA_VERSION, "entries": [],
    }
    digest = content_fingerprint(text)
    payload["entries"].append({
        "source_path": str(source_path), "content_hash": digest,
        "source_type": source_type, "review_status": "approved",
        "original_source": "https://example.org/general-method",
        "reviewer": "synthetic-fixture-reviewer", "reviewed_at": "2026-10-09",
        "scope": "Synthetic regression fixture, no scientific-source assertion",
    })
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv("MOA_SOURCE_REVIEW_MANIFEST", str(manifest))
    return {"source_path": str(source_path), "source_type": source_type,
            "content_hash": digest}


# ---------------------------------------------------------------------------
# Provenance classification (fail closed)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "metadata,expected",
    [
        ({"source_type": "tool_doc"}, "generic"),
        ({"source_type": "method"}, "unknown"),
        ({"evidence_kind": "workflow"}, "unknown"),
        ({"source_type": "tool_documentation", "evidence_kind": "unknown"}, "generic"),
        ({"source_type": "application"}, "application"),
        ({"source_type": "paper"}, "application"),
        ({"evidence_kind": "application_paper"}, "application"),
        # An application marker anywhere wins over a generic marker.
        ({"source_type": "method", "evidence_kind": "application_paper"}, "application"),
        ({"source_type": "mixed"}, "mixed"),
        ({"source_type": "hybrid", "evidence_kind": "method"}, "mixed"),
        ({}, "unknown"),
        ({"source_type": ""}, "unknown"),
        ({"source_type": "something_else"}, "unknown"),
        ({"evidence_kind": "unverified"}, "unknown"),
    ],
)
def test_classify_source_provenance(metadata, expected):
    assert classify_source_provenance(metadata) == expected


def test_is_generic_source_only_true_for_explicit_generic():
    assert is_generic_source({"source_type": "tool_doc"}) is True
    assert is_generic_source({"source_type": "application"}) is False
    assert is_generic_source({}) is False
    assert is_generic_source({"source_type": "mixed"}) is False
    assert is_generic_source({"source_type": "application", "evidence_kind": "method"}) is False


@pytest.mark.parametrize(
    "metadata,expected",
    [
        # Labels classify provenance; a DOI is an identity, not proof of application content.
        ({"source_type": "workflow", "source_path": "data/repro_recipes/r.json"}, "application"),
        ({"source_type": "workflow", "source_path": "data/paper_workflows/r.json"}, "application"),
        ({"source_type": "reference", "source_path": "x/literature_summary/r.md"}, "application"),
        ({"source_type": "method", "source_id": "doi:10.1234/abc"}, "generic"),
        ({"source_type": "method", "source_id": "10.5555/abc"}, "generic"),
        ({"source_path": "x/repro_recipes/r.json"}, "application"),
        ({"source_type": "workflow", "source_path": "tools/clean_flow.json"}, "generic"),
        ({"source_type": "reference", "source_path": "docs/api.md"}, "generic"),
        ({"source_type": "method", "source_path": "tools/method.md"}, "generic"),
        ({"source_type": "mixed", "source_path": "tools/x.json"}, "mixed"),
        # A self-declared clean flag cannot override an application identity.
        ({"source_type": "tool_doc", "source_path": "x/repro_recipes/r.json",
          "application_free": True}, "application"),
        ({"source_type": "application", "source_path": "x/repro_recipes/r.json",
          "application_free": True}, "application"),
    ],
)
def test_classify_source_provenance_identity_screen(metadata, expected):
    assert classify_source_provenance(metadata) == expected


# ---------------------------------------------------------------------------
# Policy normalization: legacy default preserved
# ---------------------------------------------------------------------------
def test_normalize_knowledge_policy_preserves_legacy_default():
    assert normalize_knowledge_policy(None) == KNOWLEDGE_POLICY_LEGACY
    assert normalize_knowledge_policy("") == KNOWLEDGE_POLICY_LEGACY
    assert normalize_knowledge_policy("legacy") == KNOWLEDGE_POLICY_LEGACY
    assert normalize_knowledge_policy("LEGACY") == KNOWLEDGE_POLICY_LEGACY
    assert normalize_knowledge_policy("generic_only") == KNOWLEDGE_POLICY_GENERIC_ONLY
    with pytest.raises(ValueError):
        normalize_knowledge_policy("everything")


def test_retrieval_request_defaults_to_legacy():
    assert RetrievalRequest(purpose="method", query="q").knowledge_policy == KNOWLEDGE_POLICY_LEGACY


# ---------------------------------------------------------------------------
# Retrieval compatibility gate
# ---------------------------------------------------------------------------
def _request(policy=KNOWLEDGE_POLICY_LEGACY):
    return RetrievalRequest(purpose="method", query="q", knowledge_policy=policy)


def test_compatible_legacy_allows_application_and_unknown():
    legacy = _request(KNOWLEDGE_POLICY_LEGACY)
    assert HybridRetriever._compatible({"source_type": "application"}, legacy) is True
    assert HybridRetriever._compatible({}, legacy) is True
    assert HybridRetriever._compatible({"source_type": "tool_doc"}, legacy) is True


def test_compatible_generic_only_excludes_application_mixed_unknown(tmp_path, monkeypatch):
    generic = _request(KNOWLEDGE_POLICY_GENERIC_ONLY)
    assert HybridRetriever._compatible({"source_type": "tool_doc"}, generic) is False
    assert HybridRetriever._compatible({"source_type": "method"}, generic) is False
    assert HybridRetriever._compatible({"source_type": "method", "source_path": "tools/method.md"}, generic) is False
    assert HybridRetriever._compatible({"source_type": "application"}, generic) is False
    assert HybridRetriever._compatible({"source_type": "mixed"}, generic) is False
    assert HybridRetriever._compatible({}, generic) is False
    assert HybridRetriever._compatible({"source_type": "unrecognised"}, generic) is False
    reviewed = _approve_source(monkeypatch, tmp_path, "methods/general.txt",
                               "General analytical method DOI:10.1234/algorithm",
                               source_type="method_general")
    assert HybridRetriever._compatible(reviewed, generic) is True
    assert HybridRetriever._compatible({**reviewed, "content_hash": "0" * 64}, generic) is False


def test_compatible_generic_only_still_honours_quarantine_and_stage(tmp_path, monkeypatch):
    generic = RetrievalRequest(
        purpose="method",
        query="q",
        analysis_stage="stats",
        knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY,
    )
    reviewed = _approve_source(monkeypatch, tmp_path, "tools/api.txt", "Tool API contract")
    assert HybridRetriever._compatible({**reviewed, "quarantined": True}, generic) is False
    assert HybridRetriever._compatible({**reviewed, "analysis_stage": "other"}, generic) is False
    assert HybridRetriever._compatible({**reviewed, "analysis_stage": "unspecified"}, generic) is True


# ---------------------------------------------------------------------------
# Skill-library filtering
# ---------------------------------------------------------------------------
def _write_skill(root: Path, name: str, source_type: str, keyword: str):
    skill_dir = root / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "metadata:\n"
        f"  source_type: {source_type}\n"
        "  keywords:\n"
        f"    - {keyword}\n"
        "---\n"
        f"# {name}\n\n## 流程总览\n{keyword} 流程说明。\n",
        encoding="utf-8",
    )


@pytest.fixture()
def skills_dir(tmp_path, monkeypatch):
    root = tmp_path / "skills"
    _write_skill(root, "app_skill", "application", "论文技巧")
    _write_skill(root, "generic_skill", "tool_doc", "通用工具")
    _write_skill(root, "unknown_skill", "something_else", "未分类技巧")
    source = root / "generic_skill" / "SKILL.md"
    _approve_source(monkeypatch, tmp_path, source, source.read_text(encoding="utf-8"))
    return root


@pytest.fixture()
def workflows_path(tmp_path):
    path = tmp_path / "workflows.json"
    path.write_text("[]", encoding="utf-8")
    return path


def test_skill_library_legacy_includes_everything(skills_dir, workflows_path):
    kb = KnowledgeBase(str(workflows_path), skills_dir=str(skills_dir))
    assert kb.knowledge_policy() == KNOWLEDGE_POLICY_LEGACY
    assert set(kb.available_skills()) == {"app_skill", "generic_skill", "unknown_skill"}
    assert set(kb._redis.skills) == {"app_skill", "generic_skill", "unknown_skill"}
    context = kb.as_prompt_context("论文技巧 通用工具 未分类技巧")
    assert "[Skill: app_skill]" in context
    assert "[Skill: generic_skill]" in context


def test_generic_only_excludes_application_and_unknown_skills(skills_dir, workflows_path):
    kb = KnowledgeBase(
        str(workflows_path),
        skills_dir=str(skills_dir),
        knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY,
    )
    assert kb.generic_only is True
    assert kb.available_skills() == ["generic_skill"]
    # The planner iterates ``_redis.skills`` directly, so filtered storage must
    # not contain the excluded skills at all.
    assert set(kb._redis.skills) == {"generic_skill"}
    context = kb.as_prompt_context("论文技巧 通用工具 未分类技巧")
    assert "[Skill: generic_skill]" in context
    assert "[Skill: app_skill]" not in context
    assert "[Skill: unknown_skill]" not in context


def test_generic_only_fails_closed_on_legacy_literature_collections(skills_dir, workflows_path):
    kb = KnowledgeBase(
        str(workflows_path),
        skills_dir=str(skills_dir),
        knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY,
    )
    # No curated RAG and no provenance metadata on legacy chroma collections.
    assert kb.search_literature("论文技巧") == ""


class _RecordingRetriever:
    def __init__(self):
        self.requests = []

    def retrieve(self, request):
        self.requests.append(request)
        return RetrievalResponse("insufficient", request, (), reason="test")


def test_generic_only_policy_is_passed_to_retrieval(workflows_path):
    kb = KnowledgeBase(
        str(workflows_path),
        knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY,
    )
    recorder = _RecordingRetriever()
    kb._retriever = recorder
    kb.search_literature("q")
    kb.search_param_kb("q")
    assert recorder.requests, "retrieval should have been attempted"
    assert all(
        request.knowledge_policy == KNOWLEDGE_POLICY_GENERIC_ONLY
        for request in recorder.requests
    )


def test_legacy_policy_is_passed_to_retrieval(workflows_path):
    kb = KnowledgeBase(str(workflows_path))
    recorder = _RecordingRetriever()
    kb._retriever = recorder
    kb.search_literature("q")
    assert all(
        request.knowledge_policy == KNOWLEDGE_POLICY_LEGACY
        for request in recorder.requests
    )


# ---------------------------------------------------------------------------
# Direct retrieval must not bypass the KnowledgeBase policy (AC-1)
# ---------------------------------------------------------------------------
def test_direct_retrieve_with_default_request_is_forced_generic(workflows_path):
    kb = KnowledgeBase(str(workflows_path), knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY)
    recorder = _RecordingRetriever()
    kb._retriever = recorder
    # The request default is legacy; the KnowledgeBase must enforce generic.
    kb.retrieve(RetrievalRequest(purpose="method", query="q"))
    assert len(recorder.requests) == 1
    assert recorder.requests[0].knowledge_policy == KNOWLEDGE_POLICY_GENERIC_ONLY


def test_direct_retrieve_legacy_stays_legacy(workflows_path):
    kb = KnowledgeBase(str(workflows_path))
    recorder = _RecordingRetriever()
    kb._retriever = recorder
    kb.retrieve(RetrievalRequest(purpose="method", query="q"))
    assert recorder.requests[0].knowledge_policy == KNOWLEDGE_POLICY_LEGACY


def test_explicit_generic_request_is_not_downgraded_by_legacy_kb(workflows_path):
    kb = KnowledgeBase(str(workflows_path))
    recorder = _RecordingRetriever()
    kb._retriever = recorder
    kb.retrieve(RetrievalRequest(
        purpose="method", query="q", knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY,
    ))
    assert recorder.requests[0].knowledge_policy == KNOWLEDGE_POLICY_GENERIC_ONLY


# ---------------------------------------------------------------------------
# Legacy chroma collections and param fallback fail closed
# ---------------------------------------------------------------------------
class _FakeCollection:
    def __init__(self):
        self.calls = 0

    def query(self, **kwargs):
        self.calls += 1
        return {
            "documents": [["doc body"]],
            "metadatas": [[{"title": "T", "pmcid": "P1", "tool": "t", "param": "p"}]],
        }


def test_search_collection_fails_closed_in_generic_only(workflows_path):
    kb = KnowledgeBase(str(workflows_path), knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY)
    col = _FakeCollection()
    kb._chroma_cols["application"] = col
    assert kb.search_collection("application", "q") == ""
    assert col.calls == 0


def test_search_collection_legacy_still_queries(workflows_path):
    kb = KnowledgeBase(str(workflows_path))
    col = _FakeCollection()
    kb._chroma_cols["application"] = col
    assert "P1" in kb.search_collection("application", "q")
    assert col.calls == 1


def test_legacy_param_fallback_fails_closed_in_generic_only(workflows_path):
    kb = KnowledgeBase(str(workflows_path), knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY)
    col = _FakeCollection()
    kb._chroma_cols["param_kb"] = col
    assert kb.search_param_kb("q") == ""
    assert col.calls == 0


def test_legacy_param_fallback_still_queries_legacy(workflows_path):
    kb = KnowledgeBase(str(workflows_path))
    col = _FakeCollection()
    kb._chroma_cols["param_kb"] = col
    assert "[t/p]" in kb.search_param_kb("q")
    assert col.calls == 1


# ---------------------------------------------------------------------------
# Workflow templates: contaminated generic-labelled recipes are dropped
# ---------------------------------------------------------------------------
_CONTAMINATED_WORKFLOWS = [
    {"name": "clean_flow", "description": "generic flow", "keywords": [],
     "domains": [], "steps": [], "source_type": "workflow",
     "source_path": "tools/clean_flow.json"},
    {"name": "tool_doc_flow", "description": "tool flow", "keywords": [],
     "domains": [], "steps": [], "source_type": "tool_doc"},
    {"name": "recipe", "description": "app recipe", "keywords": [],
     "domains": [], "steps": [], "source_type": "workflow",
     "source_path": "data/repro_recipes/recipe.json"},
    {"name": "paper_flow", "description": "paper", "keywords": [],
     "domains": [], "steps": [], "source_type": "workflow",
     "source_id": "doi:10.1234/abc"},
    {"name": "lit_summary", "description": "lit", "keywords": [],
     "domains": [], "steps": [], "source_path": "rag/literature_summary/x.md"},
    {"name": "mixed_flow", "description": "mixed", "keywords": [],
     "domains": [], "steps": [], "source_type": "mixed"},
    {"name": "unlabeled", "description": "no provenance", "keywords": [],
     "domains": [], "steps": []},
]


@pytest.fixture()
def contaminated_workflows_path(tmp_path, monkeypatch):
    path = tmp_path / "workflows.json"
    workflows = [dict(row) for row in _CONTAMINATED_WORKFLOWS]
    for row in workflows:
        if row["name"] in {"clean_flow", "tool_doc_flow"}:
            row.setdefault("source_path", "tools/" + row["name"] + ".json")
            _approve_source(monkeypatch, tmp_path, row["source_path"], _workflow_review_text(row))
    path.write_text(json.dumps(workflows, ensure_ascii=False), encoding="utf-8")
    return path


def test_generic_only_filters_contaminated_workflow_templates(contaminated_workflows_path):
    kb = KnowledgeBase(
        str(contaminated_workflows_path),
        knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY,
    )
    assert {w["name"] for w in kb.workflows} == {"clean_flow", "tool_doc_flow"}
    context = kb.as_templates_context("anything")
    assert "clean_flow" in context
    assert "recipe" not in context
    assert "paper_flow" not in context
    assert "literature_summary" not in context
    assert "mixed_flow" not in context
    assert "unlabeled" not in context


def test_legacy_keeps_all_workflow_templates(contaminated_workflows_path):
    kb = KnowledgeBase(str(contaminated_workflows_path))
    assert {w["name"] for w in kb.workflows} == {w["name"] for w in _CONTAMINATED_WORKFLOWS}


# ---------------------------------------------------------------------------
# Isolated memory: no shared reads or writes
# ---------------------------------------------------------------------------
def _shared_session(goal):
    return json.dumps({"goal": goal, "feedback": "不用在线平台", "final_tools": []},
                      ensure_ascii=False)


def test_isolated_memory_does_not_read_or_write_shared_sessions(tmp_path, monkeypatch):
    shared = tmp_path / "sessions.jsonl"
    original = _shared_session("existing goal") + "\n"
    shared.write_text(original, encoding="utf-8")
    monkeypatch.setattr(memory_module, "MEMORY_DIR", str(tmp_path))
    monkeypatch.setattr(memory_module, "SESSIONS", str(shared))

    mem = memory_module.Memory(isolated=True)
    assert mem.isolated is True
    assert mem.records == []                       # never read the shared log
    assert "existing goal" not in mem.similar_history("existing goal")

    mem.record_session(
        "new isolated goal",
        {"steps": [{"tools": ["local_tool"]}]},
        "不用在线平台",
        {"steps": [{"tools": ["local_tool"]}]},
    )
    # The record is visible in-process ...
    assert any(r["goal"] == "new isolated goal" for r in mem.records)
    assert "new isolated goal" in mem.similar_history("new isolated goal")
    # ... but the shared session log is byte-for-byte untouched.
    assert shared.read_text(encoding="utf-8") == original
    assert list(tmp_path.iterdir()) == [shared]


def test_legacy_memory_still_reads_and_writes_shared_sessions(tmp_path, monkeypatch):
    shared = tmp_path / "sessions.jsonl"
    shared.write_text(_shared_session("existing goal") + "\n", encoding="utf-8")
    monkeypatch.setattr(memory_module, "MEMORY_DIR", str(tmp_path))
    monkeypatch.setattr(memory_module, "SESSIONS", str(shared))

    mem = memory_module.Memory()
    assert mem.isolated is False
    assert any(r["goal"] == "existing goal" for r in mem.records)

    mem.record_session("legacy goal", {"steps": []}, "", {"steps": []})
    lines = shared.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[-1])["goal"] == "legacy goal"


def test_generic_labels_do_not_admit_unreviewed_skills(skills_dir, workflows_path, monkeypatch):
    monkeypatch.delenv("MOA_SOURCE_REVIEW_MANIFEST", raising=False)
    kb = KnowledgeBase(str(workflows_path), skills_dir=str(skills_dir),
                       knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY)
    assert kb.available_skills() == []
    assert "[Skill: generic_skill]" not in kb.as_prompt_context("通用工具")


def test_generic_labels_do_not_admit_unreviewed_templates(contaminated_workflows_path, monkeypatch):
    monkeypatch.delenv("MOA_SOURCE_REVIEW_MANIFEST", raising=False)
    kb = KnowledgeBase(str(contaminated_workflows_path),
                       knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY)
    assert kb.workflows == []
    assert "clean_flow" not in kb.as_templates_context("anything")
