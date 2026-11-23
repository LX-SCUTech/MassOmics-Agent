"""Focused tests for wiring the Web A/B entry points to the shared staged flow.

Scope (owned files):
- ``web_frontend/backend/agent_a/massomics_planner.py``
- ``web_frontend/backend/agent_b/execute_cli.py``
- ``web_frontend/backend/agent_b/massomics_executor.py``

These tests never run the real analysis pipeline. They assert:
1. the Web knowledge base uses the same generic-only policy and isolated memory;
2. a staged plan is executed by the shared ``ActAgent`` with a ``Planner`` and
   without intermediate user prompts;
3. the Web B receipt keeps the legacy ``status``/``had_tool_failure``/``stages``/
   ``n_stages`` contract while a legacy one-shot plan still routes as before;
4. generic-only disables application-literature plot styles and records the policy.
"""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _ensure_web_stubs() -> None:
    """Stub Web orchestrator modules that are irrelevant to the units under test."""
    try:
        importlib.import_module("web_frontend.backend.agent_a.massomics_tool_map")
    except Exception:
        module = ModuleType("web_frontend.backend.agent_a.massomics_tool_map")
        module.plan_document_to_tasks = lambda plan, **kwargs: []
        sys.modules["web_frontend.backend.agent_a.massomics_tool_map"] = module
    try:
        importlib.import_module("web_frontend.backend.agent_jobs")
    except Exception:
        module = ModuleType("web_frontend.backend.agent_jobs")
        module.is_cancelled = lambda event: False
        module.kill_session_processes = lambda session_id: None
        module.register_process = lambda session_id, pid: None
        module.unregister_process = lambda session_id, pid: None
        sys.modules["web_frontend.backend.agent_jobs"] = module


_ensure_web_stubs()

massomics_planner = importlib.import_module(
    "web_frontend.backend.agent_a.massomics_planner"
)
execute_cli = importlib.import_module("web_frontend.backend.agent_b.execute_cli")
massomics_executor = importlib.import_module(
    "web_frontend.backend.agent_b.massomics_executor"
)


def _staged_plan_doc(goal: str = "compare grade groups") -> dict:
    return {
        "goal": goal,
        "execution_strategy": "staged_autonomous_replanning",
        "exploration_phase": "phase_1",
        "replanning_budget": 1,
        "group_design_policy": "preserve_input",
        "steps": [
            {
                "step_number": 1,
                "stage": "exploration",
                "phase": "phase_1",
                "description": "数据准备与基础探索",
                "tools": ["xcms"],
                "mode": "sequential",
            },
            {
                "step_number": 2,
                "stage": "statistics",
                "phase": "phase_2",
                "description": "统计分析",
                "tools": ["mixOmics"],
                "mode": "sequential",
            },
        ],
    }


def _legacy_plan_doc() -> dict:
    return {
        "goal": "legacy one-shot",
        "steps": [
            {
                "step_number": 1,
                "stage": "statistics",
                "description": "统计分析",
                "tools": ["mixOmics"],
                "mode": "sequential",
            }
        ],
    }


# --------------------------------------------------------------------- policy


def test_web_knowledge_policy_defaults_to_generic_only(monkeypatch):
    monkeypatch.delenv(massomics_planner.KNOWLEDGE_POLICY_ENV, raising=False)
    assert massomics_planner.web_knowledge_policy() == "generic_only"
    assert massomics_planner.knowledge_policy_is_generic_only() is True


def test_web_knowledge_policy_honours_explicit_override(monkeypatch):
    monkeypatch.setenv(massomics_planner.KNOWLEDGE_POLICY_ENV, "legacy")
    assert massomics_planner.web_knowledge_policy() == "legacy"
    assert massomics_planner.knowledge_policy_is_generic_only() is False


def test_web_knowledge_base_passes_generic_only_policy(monkeypatch, tmp_path):
    monkeypatch.delenv(massomics_planner.KNOWLEDGE_POLICY_ENV, raising=False)
    root = tmp_path / "massomics"
    (root / "data" / "kb").mkdir(parents=True)
    (root / "data" / "kb" / "workflows.json").write_text("[]", encoding="utf-8")

    captured: dict = {}
    import plan.knowledge as knowledge

    class SpyKnowledgeBase:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(knowledge, "KnowledgeBase", SpyKnowledgeBase)
    monkeypatch.setitem(
        sys.modules,
        "config",
        SimpleNamespace(
            CURATED_CHROMA_PATH="", MOA_TOOL_CATALOG_PATH="",
            KB_PATH=str(root / "data" / "kb" / "workflows.json"),
            CHROMA_PATH=str(root / "data" / "chroma"),
            knowledge_context=lambda policy, **kwargs: {
                "knowledge_policy": policy, "curated_chroma_path": "", "source_review_manifest": ""},
            prepare_knowledge_index=lambda path: path,
        ),
    )

    kb = massomics_planner._load_knowledge_base(root)
    assert isinstance(kb, SpyKnowledgeBase)
    assert captured["knowledge_policy"] == "generic_only"


def test_load_memory_isolated_only_for_generic_only(monkeypatch):
    monkeypatch.delenv(massomics_planner.KNOWLEDGE_POLICY_ENV, raising=False)
    assert massomics_planner._load_memory("generic_only").isolated is True
    assert massomics_planner._load_memory("legacy").isolated is False


def test_build_web_planner_uses_isolated_memory_and_policy(monkeypatch, tmp_path):
    monkeypatch.delenv(massomics_planner.KNOWLEDGE_POLICY_ENV, raising=False)
    monkeypatch.setattr(massomics_planner, "massomics_available", lambda project_root=None: True)
    monkeypatch.setattr(massomics_planner, "massomics_root", lambda project_root=None: tmp_path)
    kb_sentinel = object()
    captured: dict = {}

    def fake_load_kb(root, *, knowledge_policy=None, analysis_context="expert", knowledge_context=None):
        captured["policy"] = knowledge_policy
        return kb_sentinel

    monkeypatch.setattr(massomics_planner, "_load_knowledge_base", fake_load_kb)

    fake_planner_module = ModuleType("plan.planner")

    class FakePlanner:
        def __init__(self, kb, memory=None, completion=None, analysis_context="expert"):
            captured["kb"] = kb
            captured["memory"] = memory

    fake_planner_module.Planner = FakePlanner
    monkeypatch.setitem(sys.modules, "plan.planner", fake_planner_module)

    planner, kb, memory, policy, root = massomics_planner.build_massomics_planner(
        project_root=tmp_path
    )
    assert isinstance(planner, FakePlanner)
    assert captured["policy"] == "generic_only"
    assert captured["kb"] is kb_sentinel
    assert memory.isolated is True
    assert policy == "generic_only"
    assert root == tmp_path


def test_save_plan_files_records_policy_for_c(monkeypatch, tmp_path):
    monkeypatch.delenv(massomics_planner.KNOWLEDGE_POLICY_ENV, raising=False)
    json_path, md_path = massomics_planner.save_massomics_plan_files(
        tmp_path, _legacy_plan_doc()
    )
    assert json_path.is_file() and md_path.is_file()
    recorded = json.loads((tmp_path / "knowledge_policy.json").read_text(encoding="utf-8"))
    import config
    expected = config.knowledge_context("generic_only", analysis_context="expert")
    assert recorded == {**expected, "memory_isolated": True}
    assert recorded["source_review_manifest"] == expected["source_review_manifest"]


# ------------------------------------------------------------ staged ActAgent


def test_run_staged_plan_calls_shared_act_agent_with_planner(monkeypatch, tmp_path):
    monkeypatch.delenv(massomics_planner.KNOWLEDGE_POLICY_ENV, raising=False)
    captured: dict = {}

    class FakeActAgent:
        def __init__(self, plan, **kwargs):
            captured["plan"] = plan
            captured["kwargs"] = kwargs

        def run(self):
            run_dir = tmp_path / "run"
            run_dir.mkdir(exist_ok=True)
            return {
                "status": "completed",
                "exit_code": 0,
                "run_dir": str(run_dir),
                "phases": [{"phase_id": "phase_1", "status": "completed"}],
            }

    fake_act = ModuleType("act_agent")
    fake_act.ActAgent = FakeActAgent
    monkeypatch.setitem(sys.modules, "act_agent", fake_act)

    sentinel_planner = SimpleNamespace()
    monkeypatch.setattr(
        massomics_planner,
        "build_massomics_planner",
        lambda **kwargs: (
            sentinel_planner, object(), SimpleNamespace(isolated=True), "generic_only", tmp_path,
        ),
    )

    plan_doc = _staged_plan_doc()
    plan_path = tmp_path / "plan_x.json"
    plan_path.write_text(json.dumps(plan_doc), encoding="utf-8")
    outcome = massomics_planner.run_staged_massomics_plan(
        plan_doc=plan_doc,
        plan_path=plan_path,
        data_path=tmp_path / "data",
        outputspace=tmp_path,
        project_root=tmp_path,
    )

    assert captured["kwargs"]["planner"] is sentinel_planner
    assert captured["plan"].is_staged()
    assert outcome["status"] == "completed"
    assert outcome["knowledge_policy"] == "generic_only"
    # Policy is recorded for C both in the run dir and the session outputspace.
    assert (tmp_path / "knowledge_policy.json").is_file()
    assert (tmp_path / "run" / "knowledge_policy.json").is_file()


def test_run_staged_plan_rejects_legacy_plan(monkeypatch, tmp_path):
    monkeypatch.setattr(
        massomics_planner,
        "build_massomics_planner",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("must not build planner")),
    )
    try:
        massomics_planner.run_staged_massomics_plan(
            plan_doc=_legacy_plan_doc(),
            plan_path=tmp_path / "plan.json",
            data_path=tmp_path,
            outputspace=tmp_path,
        )
    except massomics_planner.MassOmicsPlannerError:
        return
    raise AssertionError("legacy plan must not enter the staged runner")


# ------------------------------------------------------- receipt compatibility


def test_execute_cli_detects_staged_plan():
    assert execute_cli.is_staged_plan(_staged_plan_doc()) is True
    assert execute_cli.is_staged_plan(_legacy_plan_doc()) is False
    # strategy set but no phase -> still one-shot compatible
    assert execute_cli.is_staged_plan(
        {
            "goal": "g",
            "execution_strategy": "staged_autonomous_replanning",
            "steps": [{"step_number": 1, "tools": ["xcms"], "description": "d"}],
        }
    ) is False


def test_staged_receipt_keeps_legacy_fields(tmp_path):
    outcome = {
        "status": "partial",
        "run_dir": str(tmp_path / "run"),
        "phases": [{"phase_id": "phase_1", "status": "completed"}],
        "replan_error": "replan failed",
        "degraded_reasons": ["replan_failed"],
        "diagnostic_path": "scientific_diagnostic.json",
    }
    receipt = execute_cli.staged_receipt(
        outcome=outcome,
        plan_path=tmp_path / "plan.json",
        outputspace=tmp_path,
        b_root=tmp_path,
        knowledge_policy_value="generic_only",
    )
    for key in ("agent", "backend", "status", "had_tool_failure",
                "stages", "n_stages", "plan_path", "results_dir"):
        assert key in receipt
    assert receipt["status"] == "partial"
    assert receipt["had_tool_failure"] is True
    assert receipt["n_stages"] == 1
    assert receipt["stages"] == outcome["phases"]
    assert receipt["results_dir"] == str(tmp_path / "run")
    assert receipt["outputspace"] == str(tmp_path)
    assert receipt["run_dir"] == str(tmp_path / "run")
    assert receipt["knowledge_policy"] == "generic_only"
    assert receipt["abort_reason"] == "replan failed"


def test_execute_staged_plan_delegates_and_writes_receipt(monkeypatch, tmp_path):
    monkeypatch.delenv(execute_cli.KNOWLEDGE_POLICY_ENV, raising=False)
    calls: dict = {}

    def fake_runner(**kwargs):
        calls.update(kwargs)
        return {
            "status": "completed",
            "run_dir": str(tmp_path / "run"),
            "phases": [{"phase_id": "phase_1", "status": "completed"}],
        }

    monkeypatch.setattr(massomics_planner, "run_staged_massomics_plan", fake_runner)
    receipt_path = tmp_path / "agent_b_receipt.json"

    code = execute_cli._execute_staged_plan(
        document=_staged_plan_doc(),
        plan_path=tmp_path / "plan.json",
        data_path=tmp_path,
        metadata="",
        outputspace=tmp_path,
        receipt_path=receipt_path,
        b_root=tmp_path,
    )

    assert code == 0
    assert calls["plan_doc"]["execution_strategy"] == "staged_autonomous_replanning"
    payload = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert payload["status"] == "success"
    assert payload["had_tool_failure"] is False
    assert payload["n_stages"] == 1
    assert payload["knowledge_policy"] == "generic_only"


# ------------------------------------------------------------- B orchestrator


def test_literature_styles_disabled_under_generic_only(monkeypatch):
    monkeypatch.delenv(massomics_executor.KNOWLEDGE_POLICY_ENV, raising=False)
    assert massomics_executor.literature_styles_enabled() is False
    assert massomics_executor.literature_styles_enabled("generic_only") is False
    assert massomics_executor.literature_styles_enabled("legacy") is True


def test_record_knowledge_policy_writes_generic_only(tmp_path):
    path = massomics_executor._record_knowledge_policy(tmp_path, "generic_only")
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "knowledge_policy": "generic_only",
        "memory_isolated": True,
    }


def test_plan_is_staged_reads_plan_file(tmp_path):
    staged_path = tmp_path / "plan_20260924_1.json"
    staged_path.write_text(json.dumps(_staged_plan_doc()), encoding="utf-8")
    legacy_path = tmp_path / "plan_20260924_2.json"
    legacy_path.write_text(json.dumps(_legacy_plan_doc()), encoding="utf-8")

    assert massomics_executor._plan_is_staged(staged_path) is True
    assert massomics_executor._plan_is_staged(legacy_path) is False
