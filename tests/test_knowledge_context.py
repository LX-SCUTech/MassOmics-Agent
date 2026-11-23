"""Regression proofs for task-local knowledge resources and admission."""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

from plan.knowledge import SkillLibrary, parse_skill_md
from plan.source_review import content_fingerprint, is_reviewed_generic_source


def _config(tmp_path):
    # Execute only knowledge configuration functions, never credential setup.
    tree = ast.parse((Path(__file__).parents[1] / "config.py").read_text())
    names = {"knowledge_paths", "_knowledge_file_hash", "knowledge_context", "read_run_knowledge_context"}
    module = ast.Module(body=[node for node in tree.body if isinstance(node, ast.FunctionDef)
                             and node.name in names], type_ignores=[])
    namespace = {"Path": Path, "os": os, "json": json, "hashlib": hashlib,
                 "PROJECT_ROOT": tmp_path, "CURATED_CHROMA_PATH": str(tmp_path / "legacy")}
    exec(compile(module, "knowledge-config", "exec"), namespace)
    return SimpleNamespace(**{name: namespace[name] for name in names})


def _review(path, source, body, approved=True):
    path.write_text(json.dumps({"schema_version": "moa-source-review-v1", "entries": [{
        "source_path": source, "content_hash": content_fingerprint(body),
        "source_type": "method_general", "review_status": "approved" if approved else "pending",
        "original_source": "official tutorial", "reviewer": "reviewer", "reviewed_at": "2026-10-14",
        "scope": "method knowledge",
    }]}))
    return str(path)


def test_two_task_manifests_do_not_borrow_process_review(tmp_path, monkeypatch):
    root = tmp_path / "skills"
    skill = root / "reusable" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    body = "---\nsource_type: method_general\ndescription: >\n  reusable peak alignment\n---\n# Alignment\n"
    skill.write_text(body)
    first = _review(tmp_path / "first.json", str(skill), body)
    second = _review(tmp_path / "second.json", str(skill), body, approved=False)
    monkeypatch.setenv("MOA_SOURCE_REVIEW_MANIFEST", first)
    accepted = SkillLibrary(str(root), knowledge_policy="generic_only", source_review_manifest=first)
    rejected = SkillLibrary(str(root), knowledge_policy="generic_only", source_review_manifest=second)
    assert accepted.enabled_names() == ["reusable"]
    assert rejected.enabled_names() == []
    monkeypatch.setenv("MOA_SOURCE_REVIEW_MANIFEST", second)
    assert accepted.enabled_names() == ["reusable"]
    assert rejected.enabled_names() == []
    skill.write_text(body + "changed")
    assert not is_reviewed_generic_source({"source_path": str(skill), "source_type": "method_general"},
                                          skill.read_text(), manifest_path=first)


def test_blind_forces_generic_before_resource_selection(tmp_path, monkeypatch):
    profile = tmp_path / "knowledge.json"
    profile.write_text(json.dumps({"policies": {
        "generic_only": {"curated_chroma_path": "reviewed", "source_review_manifest": "reviews.json"},
        "legacy": {"curated_chroma_path": "application"},
    }}))
    monkeypatch.setenv("MOA_KNOWLEDGE_CONFIG", str(profile))
    monkeypatch.setenv("MOA_KNOWLEDGE_POLICY", "legacy")
    monkeypatch.delenv("MOA_CURATED_CHROMA_PATH", raising=False)
    monkeypatch.delenv("MOA_SOURCE_REVIEW_MANIFEST", raising=False)
    cfg = _config(tmp_path)
    context = cfg.knowledge_context(analysis_context="benchmark_blind")
    assert context["knowledge_policy"] == "generic_only"
    assert context["curated_chroma_path"] == str(tmp_path / "reviewed")
    assert "MOA_SOURCE_REVIEW_MANIFEST" not in os.environ
    fallback = cfg.read_run_knowledge_context(tmp_path / "missing-run")
    assert fallback["knowledge_policy"] == "generic_only"
    assert fallback["context_status"] == "legacy_context_unverified"


def test_c_holds_task_resources_and_rejects_changed_review(tmp_path, monkeypatch):
    monkeypatch.delenv("MOA_SOURCE_REVIEW_MANIFEST", raising=False)
    cfg = _config(tmp_path)
    index = tmp_path / "index"
    index.mkdir()
    (index / "index_manifest.json").write_text('{"index_version":"v1"}')
    review = tmp_path / "review.json"
    review.write_text('{}')
    context = {"knowledge_policy": "generic_only", "analysis_context": "expert",
               "curated_chroma_path": str(index), "source_review_manifest": str(review),
               "index_fingerprint": cfg._knowledge_file_hash(str(index / "index_manifest.json")),
               "review_fingerprint": cfg._knowledge_file_hash(str(review))}
    (tmp_path / "knowledge_policy.json").write_text(json.dumps(context))
    monkeypatch.setenv("MOA_SOURCE_REVIEW_MANIFEST", str(tmp_path / "other.json"))
    assert cfg.read_run_knowledge_context(tmp_path)["source_review_manifest"] == str(review)
    review.write_text('{"changed":true}')
    import pytest
    with pytest.raises(ValueError, match="source review changed"):
        cfg.read_run_knowledge_context(tmp_path)


def test_skill_bom_and_late_applicability_are_available(tmp_path):
    skill = tmp_path / "reusable" / "SKILL.md"
    skill.parent.mkdir()
    skill.write_text("\ufeff---\nsource_type: method_general\ndescription: >\n  alignment guidance\n---\n"
                     "# Alignment\n## Background\n" + "background " * 300 +
                     "\n## 适用条件与边界\nRequires QC; not for targeted MRM.\n## 验证\nCheck RT residuals.\n")
    parsed = parse_skill_md(str(skill))
    assert parsed["metadata"]["source_type"] == "method_general"
    library = SkillLibrary(str(skill.parent.parent))
    summary = library._essence(parsed)
    assert "Requires QC" in summary and "RT residuals" in summary
    assert "background background" not in summary


def test_b_preserves_a_task_snapshot_and_c_reads_same_resources(tmp_path, monkeypatch):
    from web_frontend.backend.agent_b.massomics_executor import _record_knowledge_policy
    cfg = _config(tmp_path)
    context = {"knowledge_policy": "generic_only", "analysis_context": "benchmark_blind",
               "memory_isolated": True, "curated_chroma_path": str(tmp_path / "task-index"),
               "source_review_manifest": str(tmp_path / "task-reviews.json"), "index_version": "task-v1"}
    path = tmp_path / "knowledge_policy.json"
    path.write_text(json.dumps(context))
    _record_knowledge_policy(tmp_path, "legacy")
    assert json.loads(path.read_text()) == context
    assert cfg.read_run_knowledge_context(tmp_path)["source_review_manifest"] == context["source_review_manifest"]


def test_web_and_c_consume_same_real_policy_resolution(tmp_path, monkeypatch):
    import sys
    from web_frontend.backend.agent_a import massomics_planner
    import plan.knowledge
    cfg = _config(tmp_path)
    profile = tmp_path / "knowledge.json"
    profile.write_text(json.dumps({"policies": {"generic_only": {
        "curated_chroma_path": "reviewed", "source_review_manifest": "reviews.json"}}}))
    monkeypatch.setenv("MOA_KNOWLEDGE_CONFIG", str(profile))
    monkeypatch.delenv("MOA_CURATED_CHROMA_PATH", raising=False)
    monkeypatch.delenv("MOA_SOURCE_REVIEW_MANIFEST", raising=False)
    cfg.KB_PATH = str(tmp_path / "workflows.json")
    Path(cfg.KB_PATH).write_text("[]")
    cfg.CHROMA_PATH = str(tmp_path / "runtime")
    cfg.MOA_TOOL_CATALOG_PATH = ""
    cfg.prepare_knowledge_index = lambda path: "runtime-copy:" + path
    captured = {}
    class BoundaryKnowledgeBase:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)
    monkeypatch.setitem(sys.modules, "config", cfg)
    monkeypatch.setattr(plan.knowledge, "KnowledgeBase", BoundaryKnowledgeBase)
    cli_context = cfg.knowledge_context("legacy", analysis_context="benchmark_blind")
    web = massomics_planner._load_knowledge_base(tmp_path, knowledge_policy="legacy", analysis_context="benchmark_blind")
    assert web.knowledge_context == cli_context
    assert captured["knowledge_policy"] == "generic_only"
    assert captured["source_review_manifest"] == cli_context["source_review_manifest"]
    assert captured["curated_chroma_path"] == "runtime-copy:" + cli_context["curated_chroma_path"]
    massomics_planner.save_knowledge_policy(tmp_path, knowledge_context=web.knowledge_context)
    c_context = cfg.read_run_knowledge_context(tmp_path)
    assert all(c_context[key] == cli_context[key] for key in cli_context)


def test_staged_web_replanning_reuses_original_record_over_new_environment(tmp_path, monkeypatch):
    import sys
    from web_frontend.backend.agent_a import massomics_planner as web
    cfg = _config(tmp_path)
    monkeypatch.setitem(sys.modules, "config", cfg)
    monkeypatch.setenv("MOA_KNOWLEDGE_POLICY", "legacy")
    monkeypatch.setenv("MOA_CURATED_CHROMA_PATH", str(tmp_path / "different-index"))
    monkeypatch.setenv("MOA_SOURCE_REVIEW_MANIFEST", str(tmp_path / "different-review"))
    context = {"knowledge_policy": "generic_only", "analysis_context": "expert",
               "curated_chroma_path": str(tmp_path / "original-index"),
               "source_review_manifest": str(tmp_path / "original-review")}
    (tmp_path / "knowledge_policy.json").write_text(json.dumps(context))
    plan = {"goal": "compare", "execution_strategy": "staged_autonomous_replanning",
            "exploration_phase": "phase_1", "steps": [{"step_number": 1, "phase": "phase_1",
            "stage": "exploration", "description": "explore", "tools": ["xcms"]}]}
    captured = {}
    def build(**kwargs):
        captured.update(kwargs)
        task = kwargs["knowledge_context"]
        return SimpleNamespace(), SimpleNamespace(knowledge_context=task), SimpleNamespace(isolated=True), task["knowledge_policy"], tmp_path
    monkeypatch.setattr(web, "build_massomics_planner", build)
    monkeypatch.setattr(web, "massomics_root", lambda *_: tmp_path)
    class NoExecution:
        def __init__(self, *args, **kwargs):
            pass
        def run(self):
            return {"run_dir": str(tmp_path), "status": "completed"}
    monkeypatch.setitem(sys.modules, "act_agent", SimpleNamespace(ActAgent=NoExecution))
    result = web.run_staged_massomics_plan(plan_doc=plan, plan_path=tmp_path / "plan.json",
                                          data_path=tmp_path, outputspace=tmp_path)
    assert result["knowledge_policy"] == "generic_only"
    assert captured["knowledge_context"]["curated_chroma_path"] == context["curated_chroma_path"]
    assert captured["knowledge_context"]["source_review_manifest"] == context["source_review_manifest"]
    assert cfg.read_run_knowledge_context(tmp_path)["curated_chroma_path"] == context["curated_chroma_path"]
