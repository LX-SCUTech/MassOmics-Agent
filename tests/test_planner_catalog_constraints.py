import json

import pytest

from plan.planner import Planner
from plan.schema import PlanDocument
from plan.validate_tools import PlanConstraintError, plan_with_tool_check


def _plan(stage="machine_learning", tool="randomForest"):
    return PlanDocument(**{
        "goal": "random forest classification",
        "steps": [{
            "step_number": 1,
            "stage": stage,
            "description": "random forest feature importance",
            "input_filename": "feature_table",
            "output_filename": "statistics",
            "tools": [tool],
        }],
    })


class FakePlanner:
    def __init__(self, plan):
        self.plan = plan
        self.revisions = []
        self.origins = []
        self.generate_kwargs = {}

    def generate(self, *args, **kwargs):
        self.generate_kwargs = kwargs
        return self.plan

    def revise(self, plan, feedback, origin="user"):
        self.revisions.append(feedback)
        self.origins.append(origin)
        return self.plan

    def reground(self, plan, *args, **kwargs):
        return plan


def test_plan_constraint_error_keeps_legacy_shape_and_adds_metadata():
    """旧的 ``PlanConstraintError(violations, candidate=...)`` 调用必须继续可用。"""
    error = PlanConstraintError(
        [{"step": 1, "tool": "not_a_moa_tool", "note": "未知工具"}],
        candidate={"steps": []},
    )

    assert error.violations[0]["note"] == "未知工具"
    assert error.candidate == {"steps": []}
    assert error.phase == ""
    assert error.origin == "model"
    assert error.attempts == 0
    assert "not_a_moa_tool" in str(error)


def test_unregistered_random_forest_intent_is_rejected_without_inventing_entry():
    planner = FakePlanner(_plan())

    with pytest.raises(PlanConstraintError, match="DeepLearning-based") as raised:
        plan_with_tool_check(planner, "", "goal", "/data", "table", max_rounds=1)

    assert len(planner.revisions) == 1
    assert planner.origins == ["validation"]
    assert "DeepLearning-based" in planner.revisions[0]
    assert raised.value.candidate["steps"][0]["tools"] == ["DeepLearning-based"]
    assert planner.generate_kwargs.get("user_description") is None


def test_unknown_tool_never_returns_as_a_final_plan():
    planner = FakePlanner(_plan("statistical_analysis", "not_a_moa_tool"))

    with pytest.raises(PlanConstraintError, match="not_a_moa_tool") as raised:
        plan_with_tool_check(
            planner, "", "goal", "/data", "table", max_rounds=2
        )

    assert len(planner.revisions) == 2
    # 自动校验失败必须以 validation 来源修订，不能包装成用户意见。
    assert planner.origins == ["validation", "validation"]
    assert all('"step": 1' in feedback and '"tool": "not_a_moa_tool"' in feedback
               for feedback in planner.revisions)
    assert "statistics_supervised_pls_da" in planner.revisions[0]
    assert raised.value.candidate["steps"][0]["tools"] == ["not_a_moa_tool"]


def test_registered_tool_in_wrong_stage_reports_actual_contract():
    from plan.validate_tools import validate_tool

    report = validate_tool("batch_effect_correction_metnormalizer", "feature_detection")
    assert report["status"] != "ok"
    assert "feature_detection" in report["note"]
    assert "stage=feature_detection" in report["note"]
    assert "未匹配" in report["note"]


def test_planner_constraint_context_uses_registered_mcp_names():
    planner = object.__new__(Planner)

    context = planner._tool_catalog_ctx()

    assert "statistics_supervised_pls_da" in context
    assert "statistical_analysis_dl" not in context
    assert "tools 必须逐字使用下列已注册 MCP 名称" in context


def test_planner_context_exposes_mapping_prerequisites_from_catalog():
    planner = object.__new__(Planner)
    planner._data_profile = {"stage": "table", "kinds": ["table_statistics"]}
    context = planner._tool_catalog_ctx()
    assert "输入必需字段: pvalue" in context
    assert "pathway_enrichment_ora" in context


def test_group_mapping_diagnostics_distinguish_mapping_from_metadata_column():
    from plan.planner import _format_param_with_domain
    from plan.validate_tools import _group_mapping_error

    hint = _format_param_with_domain(["statistical_analysis_mixomics"], "group_mapping")
    assert "省略" in hint and "不是列名" in hint and "不是分组名称数组" in hint
    for wrong in ("Group", ["A", "B"]):
        error = _group_mapping_error({}, {"step_number": 1}, "statistical_analysis_mixomics",
                                     wrong, ["A", "B"], {})
        assert error is not None
        assert "省略group_mapping" in error["note"]
        assert error["original"] == wrong


def test_planner_discards_llm_authored_executable_plot_specs():
    sanitized = Planner._sanitize_plan_dict({
        "goal": "plot",
        "steps": [],
        "plot_specs": [{"transforms": ["top_n:20"]}],
    })

    assert sanitized["plot_specs"] == []


def _grouping_plan(mapping, *, applied_skill=None, evidence=None, provenance=None):
    plan = {
        "goal": "Compare independent biological groups",
        "steps": [{
            "step_number": 1, "stage": "statistical_analysis", "description": "PCA and PLS-DA",
            "input_filename": "feature_table", "output_filename": "statistics",
            "tools": ["statistics_supervised_pls_da"],
            "tool_parameters": {"statistics_supervised_pls_da": {"parameters": {"group_mapping": mapping}}},
        }],
    }
    if evidence is not None:
        plan["steps"][0]["parameter_evidence"] = evidence
    trace = {}
    if applied_skill:
        trace["applied_skill"] = applied_skill
    if provenance is not None:
        trace["input_provenance"] = provenance
    if trace:
        plan["method_trace"] = trace
    return plan


def _study_design_errors(plan, groups=("A", "B", "C"), profile=None):
    from plan.validate_tools import _group_mapping_error

    if not groups:
        return []  # No metadata group facts means there is no mapping contract to enforce.
    step = plan["steps"][0]
    tool = step["tools"][0]
    parameters = step["tool_parameters"][tool].get("parameters", {})
    mapping = parameters.get("group_mapping")
    if not mapping:
        return []  # Omitting group_mapping preserves the original metadata labels.
    error = _group_mapping_error(
        plan, step, tool, mapping, list(groups),
        {"stage": "table", "biological_groups": list(groups), **(profile or {})},
    )
    return [error] if error else []


@pytest.mark.parametrize("mapping", [
    {"A": "Merged", "B": "Merged"},
    '{"A": "Merged", "B": "Merged"}',
    {"A": "B"},  # A joins unlisted B; that is a merge and needs a traceable basis.
    {"A": ""},
    "not-json",
])
def test_metadata_design_rejects_collapsed_statistical_groups(mapping):
    plan = _grouping_plan(mapping)
    errors = _study_design_errors(plan)
    assert len(errors) == 1
    assert errors[0]["status"] == "error"
    assert "metadata" in errors[0]["note"]


@pytest.mark.parametrize("mapping", [None, {}, "", {"A": "X", "B": "Y", "C": "Z"}])
def test_metadata_design_accepts_independent_groups(mapping):
    plan = _grouping_plan(mapping)
    assert _study_design_errors(plan) == []


def test_explicit_plan_without_metadata_design_keeps_group_mapping():
    plan = _grouping_plan({"A": "Merged", "B": "Merged"})

    # A mapping cannot be assessed without metadata declaring the input groups.
    assert _study_design_errors(plan, groups=[]) == []


def _skill_mapping_evidence(mapping, source="paper-skill"):
    return [{
        "tool": "statistics_supervised_pls_da", "parameter": "group_mapping",
        "value": mapping, "source_kind": "skill", "source": source, "rationale": "paper groups",
    }]


def test_applied_skill_alone_is_not_enough_to_merge_groups():
    """历史缺陷：只要 applied_skill 非空就当作合并依据。"""
    plan = _grouping_plan({"A": "Merged", "B": "Merged"}, applied_skill="paper-skill")

    assert len(_study_design_errors(plan)) == 1


def test_merge_accepted_with_skill_group_mapping_evidence(monkeypatch):
    monkeypatch.setattr("plan.validate_tools._skill_declared_group_mapping",
                        lambda name: {"A": "Merged", "B": "Merged"} if name == "paper-skill" else None)
    plan = _grouping_plan(
        {"A": "Merged", "B": "Merged"}, applied_skill="paper-skill",
        evidence=_skill_mapping_evidence({"A": "Merged", "B": "Merged"}),
    )

    assert _study_design_errors(plan) == []


def test_skill_evidence_with_unmatched_source_is_not_a_basis():
    """方法身份由程序选定的 applied_skill 校验，模型不能伪造。"""
    plan = _grouping_plan(
        {"A": "Merged", "B": "Merged"}, applied_skill="paper-skill",
        evidence=_skill_mapping_evidence({"A": "Merged", "B": "Merged"}, source="forged-skill"),
    )

    assert len(_study_design_errors(plan)) == 1


def test_merge_accepted_from_program_built_user_provenance():
    plan = _grouping_plan(
        {"A": "Merged", "B": "Merged"},
        provenance=[{
            "kind": "user_input", "text": "请把A和B合并为一个分析组",
            "source": "user", "group_requirement": "merge",
        }],
    )

    assert _study_design_errors(plan) == []


def test_forged_user_provided_evidence_without_original_text_is_agent_inference():
    plan = _grouping_plan(
        {"A": "Merged", "B": "Merged"},
        evidence=[{
            "tool": "statistics_supervised_pls_da", "parameter": "group_mapping",
            "value": {"A": "Merged", "B": "Merged"},
            "source_kind": "user_provided", "source": "用户要求", "rationale": "claimed",
        }],
    )

    assert len(_study_design_errors(plan)) == 1


def test_program_validation_feedback_is_not_a_grouping_basis():
    plan = _grouping_plan(
        {"A": "Merged", "B": "Merged"}, applied_skill="paper-skill",
        provenance=[{
            "kind": "program_validation", "text": "group_mapping 合并了分组",
            "source": "program_validation", "group_requirement": "",
        }],
    )

    assert len(_study_design_errors(plan)) == 1


def test_partial_mapping_into_unlisted_group_accepted_with_basis(monkeypatch):
    monkeypatch.setattr("plan.validate_tools._skill_declared_group_mapping",
                        lambda name: {"A": "B"} if name == "paper-skill" else None)
    plan = _grouping_plan(
        {"A": "B"}, applied_skill="paper-skill",
        evidence=_skill_mapping_evidence({"A": "B"}),
    )

    assert _study_design_errors(plan) == []


def test_explicit_user_independent_requirement_rejects_merge():
    plan = _grouping_plan(
        {"A": "Merged", "B": "Merged"}, applied_skill="paper-skill",
        evidence=_skill_mapping_evidence({"A": "Merged", "B": "Merged"}),
        provenance=[{
            "kind": "user_input", "text": "保持各组独立，不要合并",
            "source": "user", "group_requirement": "independent",
        }],
    )

    assert len(_study_design_errors(plan)) == 1


def test_control_role_from_metadata_explicit_roles_is_rejected():
    plan = _grouping_plan({"A": "Merged", "B": "Merged"})
    errors = _study_design_errors(plan, profile={
        "group_roles": {"A": "qc", "B": "sample", "C": "sample"},
    })
    assert len(errors) == 1
    assert "控制" in errors[0]["note"]


def test_plan_with_tool_check_forwards_raw_user_description():
    valid = _plan("statistical_analysis", "statistics_univariate_two_group")
    valid.steps[0].input_filename = ["feature_table", "sample_metadata"]
    planner = FakePlanner(valid)

    plan_with_tool_check(
        planner, "", "goal", "/data", "table", user_description="raw user text",
    )

    assert planner.generate_kwargs.get("user_description") == "raw user text"


def test_metadata_design_excludes_controls_and_preserves_summary(tmp_path):
    from agent_b.artifact_bridge import inspect_metadata_csv, inspect_metadata_design

    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group,SampleType\nS1,A,sample\nS2,B,sample\nQC1,QC,qc\nBK1,Blank,blank\n")

    design = inspect_metadata_design(str(metadata))

    assert design["biological_groups"] == {"A": 1, "B": 1}
    assert design["n_samples"] == 4
    assert "生物样本分组={'A': 1, 'B': 1}" in inspect_metadata_csv(str(metadata))


# ------------------------------------------------- 参数值域注入（20260916 回归）


class TestParamDomainInCatalog:
    """规划 prompt 必须给出枚举参数的合法取值。

    run_20260916_161223 里 LLM 把 CAMERA 的 polarity 写成 "POS"（工具只接受
    "positive"），根因之一是目录只列参数**名**、不列取值，模型只能靠语义猜。
    """

    def test_domain_values_are_rendered_next_to_param_name(self):
        from plan.planner import _format_param_with_domain

        tools = ["redundant_feature_filtering_camera"]
        assert _format_param_with_domain(tools, "polarity") == "polarity（取值: positive | negative）"
        assert _format_param_with_domain(tools, "engine") == "engine（取值: auto | r | python）"

    def test_params_without_domain_render_plain(self):
        """未登记值域的参数保持原样，不给模型无谓噪音。"""
        from plan.planner import _format_param_with_domain

        tools = ["redundant_feature_filtering_camera"]
        assert _format_param_with_domain(tools, "ppm") == "ppm"
        assert _format_param_with_domain(["library_match_cosine"], "top_k") == "top_k"

    def test_ion_mode_and_model_type_domains_rendered(self):
        from plan.planner import _format_param_with_domain

        assert _format_param_with_domain(
            ["library_match_ms2deepscore"], "ion_mode"
        ) == "ion_mode（取值: positive | negative）"
        assert _format_param_with_domain(
            ["statistics_supervised_pls_da"], "model_type"
        ) == "model_type"

    def test_prompt_forbids_alias_spellings(self):
        """prompt 明确禁止 POS/NEG 这类写法（与工具名"逐字使用"约束同级）。"""
        context = object.__new__(Planner)._tool_catalog_ctx()
        assert "禁止改写为缩写" in context
        assert "不要写 POS" in context
        assert "positive" in context and "negative" in context

    def test_scale_hint_reuses_registered_domains_instead_of_hardcoding(self):
        """scale_method 的可取值按各工具真实值域渲染，不再宣称 Pareto 全局不可用。"""
        context = object.__new__(Planner)._tool_catalog_ctx()
        assert "Pareto/帕累托 在本项目中不可用" not in context
        assert "只有 autoscale 与 none" not in context
        assert "statistics_supervised_pls_da" in context
        assert "pareto" in context


def test_later_real_user_grouping_feedback_wins():
    plan = _grouping_plan({"A": "B"}, provenance=[
        {"kind": "user_input", "text": "不要合并分组"},
        {"kind": "user_feedback", "text": "现在请合并A和B"},
    ])
    assert _study_design_errors(plan) == []


def test_skill_partition_cannot_hide_an_unstated_merge():
    from plan.validate_tools import _mapping_matches_skill
    assert _mapping_matches_skill({"A": "B"}, {"A": "X", "B": "X"}, ["A", "B", "C"])
    assert not _mapping_matches_skill({"A": "B", "C": "B"}, {"A": "B"}, ["A", "B", "C"])


def test_model_user_claim_is_inferred_even_with_fabricated_source():
    from plan.planner import Planner
    raw = {"steps": [{"parameter_evidence": [{"parameter": "group_mapping", "value": {"A": "B"},
            "source_kind": "user_provided", "source": "user says so"}]}],
           "method_trace": {"applied_skill": "fabricated", "input_provenance": [{"kind": "user_input"}]}}
    clean = Planner._sanitize_plan_dict(raw)
    assert clean["steps"][0]["parameter_evidence"][0]["source_kind"] == "inferred"
    assert not clean["method_trace"].get("applied_skill")
    assert clean["method_trace"]["input_provenance"] == []


@pytest.mark.parametrize("value", [None, 0, -1, float("nan"), float("inf"), "bad"])
def test_theoretical_library_policy_requires_valid_explicit_ppm(value):
    from plan.validate_tools import validate_plan

    params = {"precursor_mass_policy": "theoretical"}
    if value is not None:
        params["precursor_ppm_tolerance"] = value
    plan = _plan("library_matching", "identification_gnps").model_dump()
    plan["steps"][0]["tool_parameters"] = {"identification_gnps": {
        "operation": "library_search", "parameters": params}}
    result = validate_plan(plan)
    assert any(x.get("type") == "library_mass_parameter_contract" for x in result)
    assert "precursor_ppm_tolerance" not in params if value is None else params["precursor_ppm_tolerance"] is value


@pytest.mark.parametrize("params", [
    {"precursor_mass_policy": "theoretical", "precursor_ppm_tolerance": 10},
    {"precursor_mass_policy": "legacy"},
])
def test_library_mass_policy_keeps_legal_choices_without_forcing_tolerance(params):
    from plan.validate_tools import validate_plan

    plan = _plan("library_matching", "identification_gnps").model_dump()
    plan["steps"][0]["tool_parameters"] = {"identification_gnps": {
        "operation": "library_search", "parameters": params}}
    assert not any(x.get("type") == "library_mass_parameter_contract" for x in validate_plan(plan))


@pytest.mark.parametrize("kind", ["chemical_class_distribution", "化学类别条形图"])
def test_class_distribution_requires_actual_classification_artifact(kind):
    from plan.figure_requirements import validate_figure_dependencies

    plan = {"steps": [{"stage": "library_matching", "tools": ["library_match_cosine"]}],
            "visualizations": [{"chart_type": kind, "source_step": 1,
                                "reference_panel": "library_match_cosine_result.csv"}]}
    assert any("chemical_class_distribution requires actual" in e["note"]
               for e in validate_figure_dependencies(plan))


def test_supplied_real_class_counts_can_be_plotted(tmp_path):
    from plan.figure_requirements import validate_figure_dependencies

    table = tmp_path / "chemical_class_distribution.csv"
    table.write_text("chemical_category,count_in_family\nUnknown,2\n")
    plan = {"visualizations": [{"chart_type": "chemical_class_distribution",
                               "plot_config_hint": {"data_file": str(table)}}]}
    assert validate_figure_dependencies(plan) == []
