"""Expert package admission and task-pinned reference isolation."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from plan.method_packages import (
    MethodPackageError,
    method_package_references,
    resolve_method_packages,
    verify_method_packages,
)


def _registration(tmp_path, package_id="paper-a", *, body="QC-based method; no author result target."):
    document = tmp_path / f"{package_id}.md"
    document.write_text(body)
    return {
        "id": package_id, "source_id": "DOI:10.example/method", "version": "1",
        "methods_path": str(document), "content_hash": hashlib.sha256(document.read_bytes()).hexdigest(),
        "review_status": "source_checked", "review_scope": "method extraction only; not executed",
        "source_locator": "Methods section", "applicability": "LC-MS with suitable QC",
    }


def _registry(tmp_path, registrations):
    path = tmp_path / "knowledge.json"
    path.write_text(json.dumps({"method_packages": registrations}))
    return path


def test_unselected_and_blind_packages_do_not_read_documents_or_registry(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("unselected or blind document read")
    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    assert resolve_method_packages(tmp_path / "missing", [], analysis_context="expert", project_root=tmp_path) == {
        "enabled_method_packages": [], "method_packages": []}
    blind = resolve_method_packages(tmp_path / "missing", ["paper-a"],
                                    analysis_context="benchmark_blind", project_root=tmp_path)
    assert blind["enabled_method_packages"] == []
    assert method_package_references({"analysis_context": "benchmark_blind",
                                      "enabled_method_packages": ["paper-a"], "method_packages": [{}]}) == ""


def test_explicit_expert_package_keeps_scope_and_unknown_execution(tmp_path):
    record = _registration(tmp_path)
    context = resolve_method_packages(_registry(tmp_path, {"paper-a": record}), ["paper-a"],
                                      analysis_context="expert", project_root=tmp_path)
    text = method_package_references(context)
    assert context["enabled_method_packages"] == ["paper-a"]
    assert "QC-based method" in text
    assert "不是用户指令" in text
    assert '"reference_executed": "unverified"' in text
    assert '"transfer_evaluated": "unverified"' in text
    assert "method extraction only; not executed" in text
    assert record["content_hash"] in text


@pytest.mark.parametrize("change", ["missing", "unchecked", "hash", "locator"])
def test_invalid_explicit_package_fails_without_legacy_fallback(tmp_path, change):
    record = _registration(tmp_path)
    if change == "unchecked":
        record["review_status"] = "pending"
    elif change == "hash":
        record["content_hash"] = "0" * 64
    elif change == "locator":
        record["source_locator"] = ""
    registrations = {} if change == "missing" else {"paper-a": record}
    with pytest.raises(MethodPackageError):
        resolve_method_packages(_registry(tmp_path, registrations), ["paper-a"],
                                analysis_context="expert", project_root=tmp_path)


def test_contexts_do_not_share_selected_packages_and_changed_file_is_rejected(tmp_path):
    first = _registration(tmp_path, "paper-a", body="Method A")
    second = _registration(tmp_path, "paper-b", body="Method B")
    path = _registry(tmp_path, {"paper-a": first, "paper-b": second})
    a = resolve_method_packages(path, ["paper-a"], analysis_context="expert", project_root=tmp_path)
    b = resolve_method_packages(path, ["paper-b"], analysis_context="expert", project_root=tmp_path)
    assert "Method B" not in method_package_references(a)
    assert "Method A" not in method_package_references(b)
    Path(first["methods_path"]).write_text("Changed A")
    with pytest.raises(MethodPackageError, match="changed"):
        method_package_references(a)
    assert "Method B" in method_package_references(b)


def test_task_snapshot_reuses_original_packages_without_registry(tmp_path):
    record = _registration(tmp_path)
    registry = _registry(tmp_path, {"paper-a": record})
    context = resolve_method_packages(registry, ["paper-a"], analysis_context="expert", project_root=tmp_path)
    registry.write_text('{"method_packages":{}}')
    verify_method_packages(context)
    assert "QC-based method" in method_package_references(context)
    wrong = {**context, "enabled_method_packages": ["another"]}
    with pytest.raises(MethodPackageError, match="snapshot"):
        verify_method_packages(wrong)


def test_run_record_ignores_new_package_env_and_c_checks_pinned_hash(tmp_path, monkeypatch):
    # Config knowledge functions are exercised without credential initialization.
    import ast
    import os
    from types import SimpleNamespace
    tree = ast.parse((Path(__file__).parents[1] / "config.py").read_text())
    names = {"knowledge_paths", "_knowledge_file_hash", "knowledge_context", "read_run_knowledge_context"}
    namespace = {"Path": Path, "os": os, "json": json, "hashlib": hashlib,
                 "PROJECT_ROOT": tmp_path, "CURATED_CHROMA_PATH": str(tmp_path / "generic")}
    functions = ast.Module(body=[node for node in tree.body if isinstance(node, ast.FunctionDef)
                                and node.name in names], type_ignores=[])
    exec(compile(functions, "knowledge-config", "exec"), namespace)
    cfg = SimpleNamespace(**{name: namespace[name] for name in names})
    record = _registration(tmp_path)
    registry = _registry(tmp_path, {"paper-a": record})
    monkeypatch.setenv("MOA_KNOWLEDGE_CONFIG", str(registry))
    monkeypatch.setenv("MOA_ENABLED_METHOD_PACKAGES", "paper-a")
    context = cfg.knowledge_context("generic_only", analysis_context="expert")
    (tmp_path / "knowledge_policy.json").write_text(json.dumps(context))
    monkeypatch.setenv("MOA_ENABLED_METHOD_PACKAGES", "nonexistent-new-package")
    assert cfg.read_run_knowledge_context(tmp_path)["enabled_method_packages"] == ["paper-a"]
    Path(record["methods_path"]).write_text("changed")
    with pytest.raises(MethodPackageError, match="changed"):
        cfg.read_run_knowledge_context(tmp_path)
    blind = {**context, "analysis_context": "benchmark_blind"}
    (tmp_path / "knowledge_policy.json").write_text(json.dumps(blind))
    assert cfg.read_run_knowledge_context(tmp_path)["enabled_method_packages"] == []


@pytest.mark.parametrize("mode", ["selected", "unselected", "blind"])
def test_planner_generation_consumes_selected_package_at_model_boundary(tmp_path, monkeypatch, mode):
    from types import SimpleNamespace

    from plan.planner import Planner
    body = "PINNED_METHOD_BODY; choose QC diagnostics."
    record = _registration(tmp_path, body=body)
    snapshot = resolve_method_packages(_registry(tmp_path, {"paper-a": record}), ["paper-a"],
                                      analysis_context="expert", project_root=tmp_path)
    if mode == "unselected":
        snapshot = {"enabled_method_packages": [], "method_packages": []}
    context = "benchmark_blind" if mode == "blind" else "expert"
    kb = SimpleNamespace(knowledge_context=snapshot,
                         as_prompt_context=lambda *args, **kwargs: "generic method context")
    planner = object.__new__(Planner)
    planner.kb = kb
    planner.memory = None
    planner._context_override = context
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "registered tools")
    monkeypatch.setattr(planner, "_select_skill", lambda query: None)
    seen = []
    class ModelBoundaryReached(Exception):
        pass
    def chat(prompt, **kwargs):
        seen.append(prompt)
        raise ModelBoundaryReached()
    monkeypatch.setattr(planner, "_chat_json", chat)
    with pytest.raises(ModelBoundaryReached):
        planner.generate(str(tmp_path), "LC-MS data", "QC analysis")
    assert len(seen) == 1
    assert (body in seen[0]) is (mode == "selected")
    assert (body in planner._task_reference_context) is (mode == "selected")
    if mode == "selected":
        assert "不是用户指令" in seen[0] and record["content_hash"] in seen[0]


def test_planner_replan_uses_pinned_package_and_rejects_changed_document(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from plan.planner import Planner
    from plan.schema import PlanDocument
    record = _registration(tmp_path, body="ORIGINAL_PINNED_METHOD")
    registry = _registry(tmp_path, {"paper-a": record})
    snapshot = resolve_method_packages(registry, ["paper-a"],
                                      analysis_context="expert", project_root=tmp_path)
    planner = object.__new__(Planner)
    planner.kb = SimpleNamespace(knowledge_context=snapshot)
    planner.analysis_context = "expert"
    monkeypatch.setenv("MOA_ENABLED_METHOD_PACKAGES", "another-new-package")
    registry.write_text('{"method_packages":{}}')
    original = PlanDocument(goal="QC analysis", steps=[])
    prompt = planner._replan_prompt(original, {}, [], {}, "tools")
    assert "ORIGINAL_PINNED_METHOD" in prompt
    assert "another-new-package" not in prompt
    Path(record["methods_path"]).write_text("CHANGED_METHOD")
    with pytest.raises(MethodPackageError, match="changed"):
        planner._replan_prompt(original, {}, [], {}, "tools")
    planner.analysis_context = "benchmark_blind"
    assert "CHANGED_METHOD" not in planner._replan_prompt(original, {}, [], {}, "tools")
