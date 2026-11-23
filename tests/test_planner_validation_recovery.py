"""Planner 计划响应校验恢复回归（20260924）。

这些用例直接穿过真实的 ``Planner.generate`` / ``Planner.revise``，只固定模型传输
（``completion`` 注入），不 mock 被验证的恢复逻辑本身。覆盖：

- 首个候选的工具参数归属错误 / 不支持的值经后续合法响应恢复；
- JSON 解析错误与 schema 错误共享同一个 3 次响应预算；
- 耗尽后抛受控 ``PlanConstraintError``，带 phase/origin/attempts 与最后候选；
- 初稿、方法审阅、证据修订、两种 revise 来源都走同一路径；
- 模型传输错误不被当成候选错误重试；
- 确定性后处理产生的非法候选标记 ``origin=postprocess``，不吞错、不改原计划；
- 后处理注入函数自身抛出的程序错误向上传播，不被吞成“成功”；
- revise 只有最终后处理校验通过才提交来源与 figure_requirements；
- 非法科学参数不被静默替换（受控失败，而不是默认换值）。
"""

import json

import pytest

from plan.planner import Planner
from plan.retrieval import RetrievalRequest, RetrievalResponse, RetrievalResult
from plan.schema import PlanDocument
from plan.validate_tools import PlanConstraintError, _apply_skill_postprocess


class FixedCompletion:
    """按顺序返回固定响应文本，并记录每次请求的消息。"""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.messages = []

    def __call__(self, messages):
        self.messages.append(messages)
        if not self.outputs:
            raise AssertionError("模型请求次数超过固定响应序列")
        return self.outputs.pop(0)

    @property
    def prompts(self):
        return [item[-1]["content"] for item in self.messages]

    @property
    def calls(self):
        return len(self.messages)


class OfflineKnowledgeBase:
    """最小离线知识库：可注入一条合成检索证据，避免真实索引/网络。"""

    def __init__(self, hit=False):
        self._hit = hit
        self._redis = None

    def as_prompt_context(self, *args, **kwargs):
        return "synthetic kb context"

    def has_curated(self):
        return self._hit

    def retrieve(self, request: RetrievalRequest):
        if not self._hit:
            return RetrievalResponse(status="disabled", request=request, results=())
        return RetrievalResponse(status="ok", request=request, results=(_EVIDENCE,))

    def rag_status(self):
        return {"status": "disabled", "reason": "offline test"}


_EVIDENCE = RetrievalResult(
    chunk_id="chunk-1", text="centWave ppm 15 for LC-MS.",
    source_path="paper.txt", source_id="DOI:10.1/paper", title="Paper",
    source_type="paper", domain="method_param", platform="lcms",
    data_stage="converted", analysis_stage="feature_detection", tool="XCMS",
    quality_score=70, index_version="offline-test", score=0.8, channels=("bm25",),
)


def _planner(outputs, *, hit=False, monkeypatch=None):
    planner = Planner(OfflineKnowledgeBase(hit=hit), completion=FixedCompletion(outputs))
    if monkeypatch is not None:
        monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "registered tools")
    return planner


def _step(tools, params=None, *, number=1, stage="feature_detection"):
    return {
        "step_number": number,
        "stage": stage,
        "description": f"{stage} step",
        "input_filename": "input",
        "output_filename": "output",
        "tools": list(tools),
        "tool_parameters": params or {},
    }


def _plan_dict(step, *, goal="synthetic goal", trace=None):
    payload = {"goal": goal, "steps": [step]}
    if trace is not None:
        payload["method_trace"] = trace
    return payload


def _mixomics_pareto(number=4):
    return _plan_dict(_step(
        ["statistical_analysis_mixomics"],
        {"statistical_analysis_mixomics": {"scale_method": "pareto"}},
        number=number, stage="statistical_analysis",
    ))


def _valid_xcms(number=1):
    return _plan_dict(_step(["data_preprocessing_xcms"], {}, number=number))


# --------------------------------------------------------- 初稿恢复（AC1/AC2）


def test_generate_recovers_from_parameter_key_owned_by_unselected_tool(monkeypatch):
    """E1 回归：参数 key 拼错到未选中工具，第二次合法响应后恢复，且不丢科学目标。"""
    bad = _plan_dict(_step(
        ["convert_raw_to_mzml_msconvert"],
        {"convert_raw_to_mzconvert": {"input_format": "raw"}},
        stage="data_conversion",
    ))
    good = _plan_dict(_step(["convert_raw_to_mzml_msconvert"], {}, stage="data_conversion"))
    planner = _planner([json.dumps(bad), json.dumps(good)], monkeypatch=monkeypatch)

    result = planner.generate("/data/raw", "vendor raw", "convert and quantify metabolites")

    assert result.steps[0].tools == ["convert_raw_to_mzml_msconvert"]
    assert result.goal == "convert and quantify metabolites"
    assert planner._completion.calls == 2
    second = planner._completion.prompts[1]
    assert "convert_raw_to_mzconvert" in second
    assert "convert_raw_to_mzml_msconvert" in second
    assert "convert and quantify metabolites" in second


def test_generate_recovers_from_unsupported_scale_method(monkeypatch):
    """E2 回归：mixOmics 不支持 pareto，反馈合法值域后由模型自行修订。"""
    good = _plan_dict(_step(
        ["statistical_analysis_mixomics"],
        {"statistical_analysis_mixomics": {"scale_method": "autoscale"}},
        number=4, stage="statistical_analysis",
    ))
    planner = _planner([json.dumps(_mixomics_pareto()), json.dumps(good)],
                       monkeypatch=monkeypatch)

    result = planner.generate("/data/table", "feature table", "differential statistics")

    value = result.steps[0].tool_parameters["statistical_analysis_mixomics"]["scale_method"]
    assert value == "autoscale"
    assert planner._completion.calls == 2
    second = planner._completion.prompts[1]
    assert "步骤 4" in second
    assert "pareto" in second
    assert "autoscale" in second
    assert "differential statistics" in second


def test_response_budget_is_shared_between_json_and_schema(monkeypatch):
    """JSON 解析错误与 schema 错误共用 3 个候选，不嵌套成 3 × 3。"""
    planner = _planner(
        ['{"goal": broken', json.dumps(_mixomics_pareto()), json.dumps(_valid_xcms())],
        monkeypatch=monkeypatch,
    )

    result = planner.generate("/data/mzml", "mzML", "goal")

    assert result.steps[0].tools == ["data_preprocessing_xcms"]
    assert planner._completion.calls == 3
    prompts = planner._completion.prompts
    assert "合法 JSON" in prompts[1]
    assert "scale_method" in prompts[2]


def test_generate_stops_after_three_invalid_candidates(monkeypatch):
    """持续不合法时有限次数后受控失败，保留最后候选、阶段与原因，不再请求第四次。"""
    bad = json.dumps(_mixomics_pareto())
    planner = _planner([bad, bad, bad], monkeypatch=monkeypatch)

    with pytest.raises(PlanConstraintError) as raised:
        planner.generate("/data/table", "feature table", "original goal")

    assert planner._completion.calls == 3
    assert raised.value.phase == "initial"
    assert raised.value.origin == "model"
    assert raised.value.attempts == 3
    assert raised.value.candidate["steps"][0]["tool_parameters"][
        "statistical_analysis_mixomics"]["scale_method"] == "pareto"
    notes = " ".join(item["note"] for item in raised.value.violations)
    assert "pareto" in notes and "autoscale" in notes


def test_invalid_steps_container_is_reported_not_attribute_error(monkeypatch):
    """steps 容器形状非法必须走受控诊断，不能逃逸成 AttributeError。"""
    planner = _planner([json.dumps({"goal": "g", "steps": 5})] * 3, monkeypatch=monkeypatch)

    with pytest.raises(PlanConstraintError) as raised:
        planner.generate("/data", "x", "goal")

    assert planner._completion.calls == 3
    assert raised.value.violations[0]["type"] == "plan_schema"
    assert "steps" in raised.value.violations[0]["note"]


def test_late_malformed_responses_keep_last_parseable_candidate(monkeypatch):
    """schema 失败后再连续出现无法解析的响应，最终异常仍保留最近可解析候选。"""
    planner = _planner(
        [json.dumps(_mixomics_pareto()), "not json", "still not json"],
        monkeypatch=monkeypatch,
    )

    with pytest.raises(PlanConstraintError) as raised:
        planner.generate("/data/table", "feature table", "orig goal")

    assert planner._completion.calls == 3
    assert raised.value.attempts == 3
    assert raised.value.violations[0]["type"] == "json_parse"
    assert raised.value.candidate is not None
    assert raised.value.candidate["steps"][0]["tool_parameters"][
        "statistical_analysis_mixomics"]["scale_method"] == "pareto"


def test_second_prompt_reports_both_original_errors(monkeypatch):
    """同一候选同时含参数归属错误与非法值域时，反馈要同时给出两项原因。"""
    bad = {
        "goal": "orig goal",
        "steps": [
            _step(["convert_raw_to_mzml_msconvert"],
                  {"convert_raw_to_mzconvert": {"input_format": "raw"}},
                  number=1, stage="data_conversion"),
            _step(["statistical_analysis_mixomics"],
                  {"statistical_analysis_mixomics": {"scale_method": "pareto"}},
                  number=4, stage="statistical_analysis"),
        ],
    }
    good = _plan_dict(_step(["data_preprocessing_xcms"], {}, number=1))
    planner = _planner([json.dumps(bad), json.dumps(good)], monkeypatch=monkeypatch)

    result = planner.generate("/data", "vendor raw", "orig goal")

    assert planner._completion.calls == 2
    assert result.steps[0].tools == ["data_preprocessing_xcms"]
    second = planner._completion.prompts[1]
    assert "convert_raw_to_mzconvert" in second and "不在本步" in second
    assert "scale_method" in second and "pareto" in second
    assert "orig goal" in second


# ------------------------------------------------------------- 传输错误（AC11）


def test_transport_error_is_not_retried_as_candidate_error(monkeypatch):
    """认证/网络错误不能进候选修订循环，也不能被记成 JSON/schema 失败。"""
    calls = []

    def completion(messages):
        calls.append(messages)
        raise RuntimeError("auth failed")

    planner = Planner(OfflineKnowledgeBase(), completion=completion)
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "registered tools")

    with pytest.raises(RuntimeError, match="auth failed"):
        planner.generate("/data", "x", "goal")

    assert len(calls) == 1


# ------------------------------------------------------- 各阶段入口（AC2/AC4）


def test_method_review_recovers_and_uses_method_review_phase(monkeypatch):
    trace = {"method_requirements": [{
        "tool": "statistical_analysis_simca", "parameter": "scale_method",
        "requested_value": "pareto", "status": "required",
    }]}
    initial = _plan_dict(
        _step(["statistical_analysis_simca"], {}, number=4, stage="statistical_analysis"),
        trace=trace,
    )
    good_review = _plan_dict(_step(
        ["statistical_analysis_simca"],
        {"statistical_analysis_simca": {"scale_method": "pareto"}},
        number=4, stage="statistical_analysis",
    ))
    planner = _planner([json.dumps(initial), json.dumps(_mixomics_pareto()),
                        json.dumps(good_review)], monkeypatch=monkeypatch)

    result = planner.generate("/data/table", "feature table", "orig goal")

    assert planner._completion.calls == 3
    assert result.steps[0].tools == ["statistical_analysis_simca"]
    assert result.steps[0].tool_parameters["statistical_analysis_simca"][
        "scale_method"] == "pareto"
    assert "方法要求" in planner._completion.prompts[1]


def test_method_review_exhaustion_reports_phase(monkeypatch):
    trace = {"method_requirements": [{
        "tool": "statistical_analysis_simca", "parameter": "scale_method",
        "requested_value": "pareto", "status": "required",
    }]}
    initial = _plan_dict(
        _step(["statistical_analysis_simca"], {}, number=4, stage="statistical_analysis"),
        trace=trace,
    )
    bad = json.dumps(_mixomics_pareto())
    planner = _planner([json.dumps(initial), bad, bad, bad], monkeypatch=monkeypatch)

    with pytest.raises(PlanConstraintError) as raised:
        planner.generate("/data/table", "feature table", "orig goal")

    assert planner._completion.calls == 4  # 1 初稿 + 3 方法审阅候选
    assert raised.value.phase == "method_review"
    assert raised.value.origin == "model"
    assert raised.value.attempts == 3


def test_evidence_revision_exhaustion_reports_phase(monkeypatch):
    initial = json.dumps(_valid_xcms())
    bad = json.dumps(_mixomics_pareto())
    planner = _planner([initial, bad, bad, bad], hit=True, monkeypatch=monkeypatch)

    with pytest.raises(PlanConstraintError) as raised:
        planner.generate("/data/mzml", "mzML", "orig goal")

    assert planner._completion.calls == 4  # 1 初稿 + 3 证据修订候选
    assert raised.value.phase == "evidence_revision"
    assert raised.value.origin == "model"


def test_evidence_revision_recovers(monkeypatch):
    initial = json.dumps(_valid_xcms())
    good = json.dumps(_plan_dict(_step(
        ["data_preprocessing_xcms"], {"data_preprocessing_xcms": {"extract_ms2": True}}
    )))
    planner = _planner([initial, json.dumps(_mixomics_pareto()), good],
                       hit=True, monkeypatch=monkeypatch)

    result = planner.generate("/data/mzml", "mzML", "orig goal")

    assert planner._completion.calls == 3
    step = result.steps[0]
    assert step.tool_parameters["data_preprocessing_xcms"] == {"extract_ms2": True}
    assert step.evidence_refs and step.evidence_refs[0].chunk_id == "chunk-1"


def _revision_plan():
    return PlanDocument(goal="original goal", steps=[_step(["data_preprocessing_xcms"], {})])


def test_revise_user_revision_recovers_and_preserves_goal(monkeypatch):
    good = json.dumps(_plan_dict(_step(["data_preprocessing_xcms"], {}), goal="shortened"))
    bad = json.dumps(_plan_dict(_step(
        ["statistical_analysis_mixomics"],
        {"statistical_analysis_mixomics": {"scale_method": "pareto"}},
        number=4, stage="statistical_analysis",
    ), goal="shortened"))
    planner = _planner([bad, good], monkeypatch=monkeypatch)
    planner._original_goal = "original goal"

    result = planner.revise(_revision_plan(), "please adjust inputs", origin="user")

    assert planner._completion.calls == 2
    assert result.goal == "original goal"
    kinds = [item["kind"] for item in result.method_trace.input_provenance]
    assert "user_feedback" in kinds


def test_revise_validation_feedback_stays_program_provenance(monkeypatch):
    good = json.dumps(_plan_dict(_step(["data_preprocessing_xcms"], {})))
    planner = _planner([json.dumps(_mixomics_pareto()), good], monkeypatch=monkeypatch)

    result = planner.revise(_revision_plan(), "contract failures", origin="validation")

    kinds = [item["kind"] for item in result.method_trace.input_provenance]
    assert kinds == ["program_validation"]
    assert "user_feedback" not in kinds


def test_revise_user_exhaustion_reports_user_revision_phase(monkeypatch):
    bad = json.dumps(_mixomics_pareto())
    planner = _planner([bad, bad, bad], monkeypatch=monkeypatch)
    planner._original_goal = "original goal"

    with pytest.raises(PlanConstraintError) as raised:
        planner.revise(_revision_plan(), "fix it", origin="user")

    assert planner._completion.calls == 3
    assert raised.value.phase == "user_revision"
    assert raised.value.attempts == 3


def test_revise_validation_exhaustion_reports_contract_revision_phase(monkeypatch):
    bad = json.dumps(_mixomics_pareto())
    planner = _planner([bad, bad, bad], monkeypatch=monkeypatch)

    with pytest.raises(PlanConstraintError) as raised:
        planner.revise(_revision_plan(), "contract failures", origin="validation")

    assert raised.value.phase == "contract_revision"
    assert raised.value.origin == "model"


# ----------------------------------------------- 后处理边界（AC7 / 5.4 第二道）


def test_postprocess_invalid_candidate_is_marked_and_input_untouched(monkeypatch):
    """确定性注入使候选非法时标记 origin=postprocess，不吞错、不修改原计划。"""
    plan = _revision_plan()
    original = plan.model_dump()
    illegal = {
        "goal": "original goal",
        "steps": [{
            "step_number": 1, "stage": "feature_detection", "description": "injected",
            "tools": ["data_preprocessing_xcms"],
            "tool_parameters": {"not_a_selected_tool": {"ppm": 5}},
        }],
    }
    monkeypatch.setattr("plan.planner_extension.inject_skill_parameters",
                        lambda payload, skill_id, **kwargs: illegal)
    monkeypatch.setattr("plan.planner_postprocess.apply_tool_correction",
                        lambda payload, skill_id=None: payload)
    monkeypatch.setattr("plan.planner_postprocess.ensure_skill_workflow_completeness",
                        lambda payload, skill_id=None: payload)

    with pytest.raises(PlanConstraintError) as raised:
        _apply_skill_postprocess(plan, "synthetic-skill", phase="initial")

    assert raised.value.origin == "postprocess"
    assert raised.value.phase == "initial"
    assert raised.value.candidate["steps"][0]["tool_parameters"] == {
        "not_a_selected_tool": {"ppm": 5}
    }
    assert all("skill" in item for item in raised.value.violations)
    assert plan.model_dump() == original


def test_postprocess_without_skill_returns_same_plan():
    plan = _revision_plan()

    assert _apply_skill_postprocess(plan, None, phase="initial") is plan


# -------------------------------------------- 后处理程序错误不得吞掉（AC-2）


def _raise_inject(*args, **kwargs):
    raise RuntimeError("inject boom")


def test_plan_postprocess_propagates_injection_program_error(monkeypatch):
    """Planner 侧注入函数抛 RuntimeError 必须传播，不能 return 原计划假装成功。"""
    planner = _planner([], monkeypatch=monkeypatch)
    monkeypatch.setattr("plan.planner.inject_skill_parameters", _raise_inject)

    with pytest.raises(RuntimeError, match="inject boom"):
        planner._apply_plan_postprocess(
            _revision_plan(), "synthetic-skill", phase="initial", skill_text="synthetic body"
        )


def test_skill_postprocess_propagates_injection_program_error(monkeypatch):
    """validate_tools 侧同一注入错误也必须传播，不能被 except Exception 吞掉。"""
    monkeypatch.setattr("plan.planner_extension.inject_skill_parameters", _raise_inject)

    with pytest.raises(RuntimeError, match="inject boom"):
        _apply_skill_postprocess(_revision_plan(), "synthetic-skill", phase="initial")


# ------------------------------- 候选接受前不提交共享状态（AC-3 / 方案 5.5）


def test_failed_revision_does_not_commit_provenance_or_figure_requirements(monkeypatch):
    """revise 的最终后处理校验失败时，来源与图形需求必须保持修订前状态。"""
    from plan.schema import FigureRequirement

    plan = PlanDocument(
        goal="original goal",
        steps=[_step(["data_preprocessing_xcms"], {})],
        method_trace={"applied_skill": "synthetic-skill", "selection_basis": []},
    )
    response = _plan_dict(_step(["data_preprocessing_xcms"], {}), goal="shortened")
    response["figure_requirements"] = [{
        "name": "Paired assay", "chart_type": "correlation_heatmap",
        "reference_panel": "Fig. 8",
        "plot_config_hint": {"classification_method": "heuristic"},
    }]
    planner = _planner([json.dumps(response)], monkeypatch=monkeypatch)
    planner._original_goal = "original goal"
    planner._provenance = [{"kind": "user_input", "text": "keep me", "source": "user",
                            "group_requirement": ""}]
    planner._figure_requirements = [FigureRequirement(
        name="Paired assay", chart_type="correlation_heatmap", reference_panel="Fig. 8",
        plot_config_hint={})]
    monkeypatch.setattr("plan.planner.inject_skill_parameters", _raise_inject)

    with pytest.raises(RuntimeError, match="inject boom"):
        planner.revise(plan, "new feedback", origin="user")

    assert planner._provenance == [
        {"kind": "user_input", "text": "keep me", "source": "user", "group_requirement": ""}
    ]
    requirement = planner._figure_requirements[0]
    assert requirement.plot_config_hint == {}
    assert requirement.applicability == "applicable"
    # 输入计划本身未被修改
    assert plan.method_trace.applied_skill == "synthetic-skill"
    assert plan.method_trace.input_provenance == []


def test_successful_revision_commits_provenance_and_figure_requirements(monkeypatch):
    """对照：后处理校验通过后才提交来源与图形需求。"""
    from plan.schema import FigureRequirement

    plan = PlanDocument(goal="original goal", steps=[_step(["data_preprocessing_xcms"], {})])
    response = _plan_dict(_step(["data_preprocessing_xcms"], {}))
    response["figure_requirements"] = [{
        "name": "Paired assay", "chart_type": "correlation_heatmap",
        "reference_panel": "Fig. 8",
        "source_step": 1, "applicability": "applicable", "reason": "A binds the planned producer",
        "plot_config_hint": {"classification_method": "heuristic"},
    }]
    planner = _planner([json.dumps(response)], monkeypatch=monkeypatch)
    planner._original_goal = "original goal"
    planner._provenance = []
    planner._figure_requirements = [FigureRequirement(
        name="Paired assay", chart_type="correlation_heatmap", reference_panel="Fig. 8",
        source_step=0, applicability="blocked", reason="producer not yet planned",
        plot_config_hint={})]

    revised = planner.revise(plan, "apply feedback", origin="user")

    assert revised.figure_requirements[0].plot_config_hint == {
        "classification_method": "heuristic"
    }
    assert revised.figure_requirements[0].source_step == 1
    assert planner._figure_requirements[0].source_step == 1
    assert revised.figure_requirements[0].applicability == "applicable"
    assert revised.figure_requirements[0].reason == "A binds the planned producer"
    assert planner._figure_requirements[0].plot_config_hint == {
        "classification_method": "heuristic"
    }
    kinds = [item["kind"] for item in planner._provenance]
    assert kinds == ["user_feedback"]
