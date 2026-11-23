import json
import shutil
from pathlib import Path

from plan.knowledge import KnowledgeBase
from plan.retrieval import RetrievalRequest
from plan.source_review import is_reviewed_generic_source


def test_published_generic_index_and_skill_have_only_reviewed_sources(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    profile = json.loads((root / "data/knowledge_config.json").read_text())["policies"]["generic_only"]
    published_index = root / profile["curated_chroma_path"]
    review_manifest = root / profile["source_review_manifest"]
    index = tmp_path / "index"
    shutil.copytree(published_index, index)
    monkeypatch.setenv("MOA_SOURCE_REVIEW_MANIFEST", str(review_manifest))
    workflows = tmp_path / "workflows.json"
    workflows.write_text("[]")
    kb = KnowledgeBase(str(workflows), curated_chroma_path=str(index),
                       skills_dir=str(root / "skills"), knowledge_policy="generic_only")
    assert kb.rag_status()["status"] == "ready"
    assert kb.available_skills() == [
        "autonomous-lcms", "lcms-input-workflow", "lcms-spectral-evidence",
        "lcms-statistics-validation", "paper-parameter-transfer",
    ]
    response = kb.retrieve(RetrievalRequest(purpose="method", query="XCMS retention time peak detection", top_k=7))
    assert response.results
    audit = []
    for row in response.results:
        assert is_reviewed_generic_source({"source_path": row.source_path, "content_hash": row.content_hash}, row.text)
        audit.append({"source_path": row.source_path, "content_hash": row.content_hash})
    (tmp_path / "generic_prompt_audit.json").write_text(json.dumps(audit, indent=2))
