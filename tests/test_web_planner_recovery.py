"""Web transport must use shared candidate recovery and stop mapping on rejection."""

import json
from types import SimpleNamespace

import pytest

from plan import validate_tools
from plan.knowledge import KnowledgeBase
from plan.planner import Planner
from web_frontend.backend.agent_a import massomics_planner as web


@pytest.mark.parametrize("recovers", [True, False])
def test_web_shared_candidate_recovery(tmp_path, monkeypatch, recovers):
    # This regression explicitly exercises the fixed-response compatibility
    # facade. The four-role path is covered by test_planning_multi_integration.
    original_init = Planner.__init__
    def compatibility_init(self, *args, **kwargs):
        original_init(self, *args, **{**kwargs, 'multi_agent': False})
    monkeypatch.setattr(Planner, '__init__', compatibility_init)
    knowledge = tmp_path / "workflows.json"
    knowledge.write_text("[]", encoding="utf-8")
    kb = KnowledgeBase(str(knowledge), skills_dir=str(tmp_path / "no-skills"))
    kb.knowledge_context = {"knowledge_policy": "generic_only", "source_review_manifest": ""}
    monkeypatch.setattr(web, "massomics_available", lambda *_: True)
    monkeypatch.setattr(web, "massomics_root", lambda *_: tmp_path)
    monkeypatch.setattr(web, "_load_knowledge_base", lambda *_, **kwargs: kb)
    monkeypatch.setattr(web, "_inspect_data", lambda *_: "synthetic feature table")
    monkeypatch.setattr(web, "_metadata_design", lambda *_: ("", {}))
    monkeypatch.setattr(Planner, "_tool_catalog_ctx", lambda *_: "registered tools")
    mapped = []

    def map_tasks(plan, **kwargs):
        mapped.append(plan)
        return ["validated task"]

    monkeypatch.setattr(web, "plan_document_to_tasks", map_tasks)

    # This boundary proves Web -> real Planner -> response validation. Data/tool
    # compilation is independently exercised by the catalog/type-repair tests.
    def generate(planner, _kb, goal, path, description, **kwargs):
        return planner.generate(path, description, goal, **kwargs), []

    monkeypatch.setattr(validate_tools, "plan_with_tool_check", generate)
    bad = {"goal": "model paraphrase", "steps": [{
        "step_number": 4, "description": "statistics", "stage": "statistical_analysis",
        "tools": ["statistical_analysis_mixomics"],
        "tool_parameters": {"statistical_analysis_mixomics": {"scale_method": "pareto"}},
    }]}
    good = json.loads(json.dumps(bad))
    good["steps"][0]["tool_parameters"]["statistical_analysis_mixomics"]["scale_method"] = "autoscale"
    responses = [bad, good] if recovers else [bad, bad, bad]
    prompts = []

    def complete(messages, **kwargs):
        prompts.append(messages[-1]["content"])
        return json.dumps(responses.pop(0))

    inputs = dict(user_message="compare grade profiles", goal="compare grade profiles",
                  data_list="synthetic.csv", paths={"upload": str(tmp_path)},
                  registered_tools=["statistical_analysis_mixomics"],
                  llm_client=SimpleNamespace(think_complete=complete))
    if recovers:
        tasks, plan, _meta = web.run_massomics_planning(**inputs)
        assert tasks == ["validated task"]
        assert len(mapped) == 1
        assert plan["goal"] == "compare grade profiles"
        assert len(prompts) == 2
        assert "pareto" in prompts[1] and "scale_method" in prompts[1]
    else:
        with pytest.raises(web.MassOmicsPlannerError, match="scale_method") as raised:
            web.run_massomics_planning(**inputs)
        assert isinstance(raised.value.__cause__, validate_tools.PlanConstraintError)
        assert raised.value.__cause__.attempts == 3
        assert raised.value.__cause__.phase == "initial"
        assert raised.value.__cause__.violations
        assert "initial" in str(raised.value)
        assert len(prompts) == 3
        assert mapped == []
