"""规划期系统性问题回归（20260915）。

覆盖四类曾经"静默出错"的行为：
1. 参数往返：compile_semantic_plan 重命名工具后，tool_parameters 不能再被 to_mcp_plan 丢空。
2. 未注册参数必须显式报错，不能静默丢弃。
3. 确定性工具改写必须过类型图：不得把峰检测改到无法满足下游的工具上。
4. 输入接线必须看类型：不能把特征表当作 MGF 接给 network_analysis。
"""

import json

import pytest

from plan import type_repair
from plan import validate_tools as vt
from plan.planner_postprocess import apply_tool_correction, ensure_skill_workflow_completeness
from plan.validate_tools import (
    UnsupportedToolParameterError,
    compile_semantic_plan,
    to_mcp_plan,
    validate_catalog_runtime,
    validate_plan,
)


def _step(number, stage, tools, input_name, output_name, params=None):
    values = json.loads(json.dumps(params or {}))
    for tool in tools:
        if tool in {"ms_preprocessing_xcms", "ms_preprocessing_mzmine", "ms_preprocessing_openms",
                    "identification_sirius"} and tool in values and "parameters" not in values[tool]:
            values[tool] = {"parameters": values[tool]}
        if tool == "identification_gnps":
            stage = "library_matching"
            values.setdefault(tool, {}).setdefault("operation", "classical_network")
        if tool == "pre_statistics_qc_pipeline":
            stage = "statistical_analysis"
    return {"step_number": number, "stage": stage, "description": f"{stage} step",
            "tools": list(tools), "input_filename": input_name, "output_filename": output_name,
            "mode": "sequential", "tool_parameters": values}


def test_mcp_named_parameters_survive_compile_and_mcp_conversion():
    plan = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["ms_preprocessing_xcms"], "mzml", "features",
              {"ms_preprocessing_xcms": {"extract_ms2": True, "blank_pattern": "BK\\-"}}),
    ]}

    compiled = compile_semantic_plan(json.loads(json.dumps(plan)))
    mcp = to_mcp_plan(compiled)

    assert mcp["steps"][0]["tools"] == ["ms_preprocessing_xcms"]
    assert mcp["steps"][0]["tool_parameters"]["ms_preprocessing_xcms"] == {
        "parameters": {"extract_ms2": True, "blank_pattern": "BK\\-"},
    }


def test_keyword_named_parameters_are_still_accepted():
    plan = {"goal": "g", "steps": [
        _step(1, "statistical_analysis", ["PLS-DA"], "matrix", "stats",
              {"PLS-DA": {"parameters": {"n_permutations": 10}}})]}
    mcp = to_mcp_plan(compile_semantic_plan(plan))
    assert mcp["steps"][0]["tool_parameters"]["statistics_supervised_pls_da"] == {
        "parameters": {"n_permutations": 10}}


def test_parameter_evidence_tool_name_follows_tool_rename():
    plan = {"goal": "g", "steps": [
        _step(1, "statistical_analysis", ["PLS-DA"], "matrix", "stats",
              {"PLS-DA": {"parameters": {"n_permutations": 10}}})]}
    plan["steps"][0]["parameter_evidence"] = [
        {"tool": "PLS-DA", "parameter": "parameters.n_permutations", "value": 10}]
    compiled = compile_semantic_plan(plan)
    mcp = to_mcp_plan(compiled)
    assert mcp["steps"][0]["tools"] == ["statistics_supervised_pls_da"]
    assert mcp["steps"][0]["tool_parameters"] == {
        "statistics_supervised_pls_da": {"parameters": {"n_permutations": 10}}}
    assert mcp["steps"][0]["parameter_evidence"][0]["tool"] == "statistics_supervised_pls_da"


def test_unknown_parameters_fail_loudly_instead_of_disappearing():
    plan = {"goal": "g", "steps": [
        _step(1, "statistical_analysis", ["pre_statistics_qc_pipeline"], "matrix", "qc",
              {"pre_statistics_qc_pipeline": {"invented_noise_level": 10000}})]}
    with pytest.raises(UnsupportedToolParameterError, match="invented_noise_level"):
        to_mcp_plan(compile_semantic_plan(plan))


def test_skill_parameter_names_exist_in_registry():
    """SKILL.md 里声明的参数名必须都在对应 MCP 工具的注册参数表内。

    通用契约：参数从 SKILL.md 的 yaml/json 代码块按「工具名 -> 参数」解析，
    不依赖 skill id 白名单；未注册的参数名必须被丢弃（写进计划也传不到执行器）。
    """
    from plan.planner_extension import extract_skill_parameters
    from plan.skill_loader import declared_tools, load_skill_text
    from src.tool_registry import get_tool_registry

    registry = get_tool_registry()
    text = load_skill_text("duyun-maojian-lcms-fochx-2026")
    assert text, "应能从技能库按 skill 名读到 SKILL.md"

    injected = extract_skill_parameters(text, "duyun-maojian-lcms-fochx-2026")

    assert injected, "该 skill 的 SKILL.md 声明了参数块，抽取结果不应为空"
    assert set(injected) == set(declared_tools("duyun-maojian-lcms-fochx-2026"))
    for tool, params in injected.items():
        assert tool in registry, f"{tool} 未注册"
        unknown = sorted(set(params) - set(registry[tool].get("params", {})))
        assert not unknown, f"{tool} 存在未注册参数: {unknown}"


def test_skill_without_param_blocks_declares_nothing():
    """没有参数块的 skill（当前 79/80）返回空表，而不是被硬编码塞进别人的参数。"""
    from plan.skill_loader import declared_tools

    assert declared_tools("keemun-lcms-untargeted-2023") == {}
    assert declared_tools("") == {}
    assert declared_tools("no-such-skill") == {}


# ---------------------------------------------------------------- 类型感知改写


def _duyun_plan(feature_tool="ms_preprocessing_mzmine"):
    return {"goal": "g", "steps": [
        _step(1, "data_conversion", ["convert_raw_to_mzml_msconvert"], "/raw", "01_mzml"),
        _step(2, "feature_detection", [feature_tool], "01_mzml", "02_peaks"),
        _step(3, "redundant_filtering", ["pre_statistics_qc_pipeline"], "02_peaks", "03_cam"),
        _step(4, "missing_value_imputation",
              ["pre_statistics_qc_pipeline"], "03_cam", "04_imputed"),
        _step(5, "statistical_analysis", ["statistics_supervised_pls_da"], "04_imputed", "05_stats"),
        _step(6, "library_matching", ["identification_sirius"], "02_peaks", "06_annotation"),
    ]}


def test_apply_tool_correction_never_creates_an_unreachable_branch(monkeypatch):
    from plan import runtime_capabilities, planner_postprocess
    monkeypatch.setattr(planner_postprocess, "inspect_tool", lambda tool, **kwargs:
                        runtime_capabilities.Capability(tool, "test", None, "unknown"))
    plan = {"goal": "g", "steps": [
        _step(1, "data_conversion", ["convert_raw_to_mzml_msconvert"], "raw", "mzml"),
        _step(2, "feature_detection", ["ms_preprocessing_openms"], "mzml", "features"),
        _step(3, "library_matching", ["identification_sirius"], "features", "annotations")]}
    corrected = apply_tool_correction(plan, "duyun-maojian-lcms-fochx-2026")
    # OpenMS has no declared MS2 output. XCMS is the one compatible current route;
    # choosing another workflow would require A's explicit scientific decision.
    assert corrected["steps"][1]["tools"] == ["ms_preprocessing_xcms"]
    type_repair.enable_required_conditional_outputs(corrected["steps"])
    assert corrected["steps"][1]["tool_parameters"]["ms_preprocessing_xcms"]["parameters"]["extract_ms2"] is True
    assert not [item for item in validate_plan(corrected) if item["status"] != "ok"]


def test_apply_tool_correction_honours_skill_declared_tool_when_mgf_available(monkeypatch):
    from plan import runtime_capabilities, planner_postprocess
    monkeypatch.setattr(planner_postprocess, "inspect_tool", lambda tool, **kwargs:
                        runtime_capabilities.Capability(tool, "test", None, "unknown"))
    plan = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["ms_preprocessing_xcms"], "mzml", "features",
              {"ms_preprocessing_xcms": {"extract_ms2": True}}),
        _step(2, "library_matching", ["identification_sirius"], "features", "annotations")]}
    original = json.loads(json.dumps(plan["steps"]))
    corrected = apply_tool_correction(plan, "duyun-maojian-lcms-fochx-2026")
    assert corrected["steps"] == original
    assert not corrected["steps"][0].get("selected_output_tool")


def test_apply_tool_correction_ignores_skills_without_declared_tools():
    """未声明任何 MCP 工具的 skill（含不存在的 skill 名）不应触发任何改写。"""
    plan = _duyun_plan()

    for skill in ("some-other-skill", "keemun-lcms-untargeted-2023", "", None):
        untouched = apply_tool_correction(json.loads(json.dumps(plan)), skill)
        assert untouched["steps"][1]["tools"] == ["ms_preprocessing_mzmine"], skill


def test_conditional_switch_enabled_only_when_downstream_needs_it():
    without_ms2 = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["ms_preprocessing_xcms"], "mzml", "features"),
        _step(2, "statistical_analysis", ["statistics_supervised_pls_da"], "features", "stats"),
    ]}
    changes = type_repair.enable_required_conditional_outputs(without_ms2["steps"])
    assert changes == []

    with_ms2 = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["ms_preprocessing_xcms"], "mzml", "features"),
        _step(2, "library_matching", ["identification_sirius"], "features", "annotation"),
    ]}
    changes = type_repair.enable_required_conditional_outputs(with_ms2["steps"])

    assert changes and changes[0]["added"] == {"parameters": {"extract_ms2": True}}
    assert with_ms2["steps"][0]["tool_parameters"]["ms_preprocessing_xcms"]["parameters"]["extract_ms2"] is True


def test_network_step_is_not_wired_to_a_feature_table():
    """FBMN 的 input_mgf 曾被接成特征表：必须只在存在真实 MGF 产出者时才接线。"""
    plan = _duyun_plan()
    compiled = compile_semantic_plan(json.loads(json.dumps(plan)))

    network = [step for step in compiled["steps"] if step["stage"] == "network_analysis"]
    assert not network, "没有 MGF 上游时不应凭空出现 network_analysis 输入接线"

    peak_only = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["ms_preprocessing_mzmine"], "mzml", "peaks"),
        _step(2, "network_analysis", ["identification_gnps"], "peaks", "network"),
    ]}
    compiled_peak = compile_semantic_plan(json.loads(json.dumps(peak_only)))
    # The current network operation cannot consume a matrix as its MGF input.
    assert compiled_peak["steps"][1]["input_filename"] == "peaks"
    failures = [item for item in validate_plan(compiled_peak) if item["status"] != "ok"]
    assert any("mgf_file" in item["note"] for item in failures)


def test_unknown_parameters_are_dropped_and_recorded_not_silently_kept():
    tool = "pre_statistics_qc_pipeline"
    steps = [_step(1, "statistical_analysis", [tool], "matrix", "qc",
                   {tool: {"qc_value": 0.3, "qc_rlsc_frac": 0.5}})]
    steps[0]["parameter_evidence"] = [
        {"tool": tool, "parameter": "qc_value", "value": 0.3},
        {"tool": tool, "parameter": "qc_rlsc_frac", "value": 0.5}]
    changes = type_repair.sanitize_tool_parameters(steps)
    assert changes == [{"type": "drop_unknown_parameters", "step": 1,
                        "tool": tool, "dropped": ["qc_value"]}]
    assert steps[0]["tool_parameters"][tool] == {"qc_rlsc_frac": 0.5}
    assert [item["parameter"] for item in steps[0]["parameter_evidence"]] == ["qc_rlsc_frac"]
    to_mcp_plan(compile_semantic_plan({"goal": "g", "steps": steps}))


def test_fractional_integer_parameter_is_coerced_and_unclaimed():
    # Current QC adapter still declares an integer default in the public registry.
    tool = "pre_statistics_qc_pipeline"
    steps = [_step(5, "statistical_analysis", [tool], "features", "qc",
                   {tool: {"qc_rlsc_it": 1.5, "qc_rlsc_frac": 0.5}})]
    steps[0]["parameter_evidence"] = [
        {"tool": tool, "parameter": "qc_rlsc_it", "value": 1.5},
        {"tool": tool, "parameter": "qc_rlsc_frac", "value": 0.5}]
    changes = type_repair.sanitize_tool_parameters(steps)
    assert [c["type"] for c in changes] == ["coerce_parameter_types"]
    assert changes[0]["coerced"] == {"qc_rlsc_it": {"from": 1.5, "to": 3}}
    assert steps[0]["tool_parameters"][tool] == {"qc_rlsc_it": 3, "qc_rlsc_frac": 0.5}
    assert [item["parameter"] for item in steps[0]["parameter_evidence"]] == ["qc_rlsc_frac"]
    to_mcp_plan(compile_semantic_plan({"goal": "g", "steps": steps}))


def test_integral_float_parameter_is_left_alone():
    tool = "pre_statistics_qc_pipeline"
    steps = [_step(5, "statistical_analysis", [tool], "matrix", "qc", {tool: {"qc_rlsc_it": 3.0}})]
    assert type_repair.sanitize_tool_parameters(steps) == []
    assert steps[0]["tool_parameters"][tool]["qc_rlsc_it"] == 3.0


def test_skill_omissions_are_visible_without_silent_step_insertion(monkeypatch):
    # The old paper-specific fixture is absent from the generic knowledge corpus.
    # Keep the contract proof using an anonymous executable method declaration.
    monkeypatch.setattr("plan.skill_loader.load_skill_text", lambda name: (
        "```yaml\nidentification_gnps:\n  operation: fbmn\n  parameters:\n    min_cosine: 0.7\n```"))
    plan = _duyun_plan(feature_tool="ms_preprocessing_xcms")
    plan["steps"] = plan["steps"][:2]
    plan["steps"][1]["tool_parameters"] = {"ms_preprocessing_xcms": {"parameters": {"extract_ms2": True}}}
    original = json.loads(json.dumps(plan["steps"]))
    result = ensure_skill_workflow_completeness(plan, "synthetic-method-omission")
    assert result["steps"] == original
    assert any(r["tool"] == "identification_gnps" and r["status"] == "not_planned"
               for r in result["method_trace"]["method_requirements"])


def test_completeness_does_not_inject_without_an_mgf_producer():
    """OpenMS 没有声明 MGF 条件产物，不应注入依赖 MS2 的步骤。"""
    plan = {"goal": "g", "steps": [
        _step(1, "data_conversion", ["convert_raw_to_mzml_msconvert"], "/raw", "01_mzml"),
        _step(2, "feature_detection", ["ms_preprocessing_openms"], "01_mzml", "02_peaks"),
    ]}

    injected = ensure_skill_workflow_completeness(plan, "duyun-maojian-lcms-fochx-2026")
    stages = [step["stage"] for step in injected["steps"]]
    gaps = injected["method_trace"]["method_requirements"]

    assert "library_matching" not in stages and "network_analysis" not in stages
    assert any(r["status"] == "not_planned" for r in gaps)


def test_omitted_network_does_not_force_adap_ms2_export():
    plan = {"goal": "g", "steps": [
        _step(1, "data_conversion", ["convert_raw_to_mzml_msconvert"], "/raw", "01_mzml"),
        _step(2, "feature_detection", ["ms_preprocessing_mzmine"], "01_mzml", "02_peaks"),
    ]}
    result = ensure_skill_workflow_completeness(plan, "duyun-maojian-lcms-fochx-2026")
    assert len(result["steps"]) == 2
    assert type_repair.enable_required_conditional_outputs(result["steps"]) == []


def test_skill_postprocess_is_reapplied_after_revision(tmp_path):
    """revise 保留Skill追踪和方法缺口，但不悄悄撤销智能体的工具/步骤选择。"""
    from plan.schema import PlanDocument

    metadata = tmp_path / "metadata.csv"
    metadata.write_text("sample,group\nA,control\nB,treated\n")
    from plan.validate_tools import _apply_skill_postprocess, plan_with_tool_check

    class RevisingPlanner:
        def __init__(self, first, second):
            self.first = first
            self.second = second
            self.revisions = []

        def generate(self, *args, **kwargs):
            return PlanDocument(**self.first)

        def revise(self, plan, feedback, origin="user"):
            self.revisions.append(feedback)
            return PlanDocument(**self.second)

        def reground(self, plan, *args, **kwargs):
            return plan

    def plan_dict(steps, applied_skill):
        return {"goal": "g", "steps": steps,
                "method_trace": {"applied_skill": applied_skill, "selection_basis": []}}

    first = plan_dict([
        _step(1, "feature_detection", ["ms_preprocessing_mzmine"], "mzml", "peaks",
              {"ms_preprocessing_mzmine": {"invented_parameter": True}}),
        _step(2, "statistical_analysis", ["statistics_supervised_pls_da"], ["peaks", str(metadata)], "stats"),
    ], "duyun-maojian-lcms-fochx-2026")
    second = plan_dict([
        _step(1, "feature_detection", ["ms_preprocessing_xcms"], "mzml", "features",
              {"ms_preprocessing_xcms": {"extract_ms2": True}}),
        _step(2, "statistical_analysis", ["statistics_supervised_pls_da"], ["features", str(metadata)], "stats"),
    ], None)

    planner = RevisingPlanner(first, second)
    document, _ = plan_with_tool_check(planner, "", "goal", "/data", "desc", max_rounds=2)
    payload = json.loads(document.to_json())

    assert planner.revisions, "第一轮应当失败并触发 revise"
    stages = [step["stage"] for step in payload["steps"]]
    assert "library_matching" not in stages and "network_analysis" not in stages
    assert any(r["status"] == "not_planned" for r in payload["method_trace"]["method_requirements"])
    assert payload["method_trace"]["applied_skill"] == "duyun-maojian-lcms-fochx-2026"
    assert _apply_skill_postprocess(document, None) is document


def test_fabricated_input_path_is_rewired_to_a_compatible_producer():
    plan = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["ms_preprocessing_xcms"], "/data/mzml", "/out/features",
              {"ms_preprocessing_xcms": {"extract_ms2": True}}),
        _step(2, "library_matching", ["identification_sirius"],
              "/fabricated/outputspace/mgf_file", "/out/annotations")]}
    compiled = compile_semantic_plan(plan)
    assert compiled["steps"][1]["input_filename"] == "/out/features"
    assert not [item for item in validate_plan(compiled) if item["status"] != "ok"]


def test_real_external_paths_are_never_rewired():
    plan = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["ms_preprocessing_xcms"], "/data/raw", "/out/01_feature_table"),
        _step(2, "statistical_analysis", ["statistics_supervised_pls_da"],
              "/out/01_feature_table", "/out/02_stats"),
    ]}

    compiled = compile_semantic_plan(json.loads(json.dumps(plan)))

    assert compiled["steps"][0]["input_filename"] == "/data/raw"


@pytest.mark.parametrize('ambiguous', [False, True])
def test_library_annotation_uses_unique_spectra_not_network_output(ambiguous):
    steps = [_step(1, 'feature_detection', ['ms_preprocessing_xcms'], '/data/mzml', 'spectra1',
                   {'ms_preprocessing_xcms': {'extract_ms2': True}})]
    if ambiguous:
        steps.append(_step(2, 'feature_detection', ['ms_preprocessing_xcms'], '/data/mzml', 'spectra2',
                           {'ms_preprocessing_xcms': {'extract_ms2': True}}))
    steps += [_step(len(steps)+1, 'network_analysis', ['identification_gnps'],
                    ['spectra1', 'spectra1'], 'network'),
              _step(len(steps)+2, 'library_matching', ['identification_sirius'], 'network', 'annotations')]
    compiled = compile_semantic_plan({'goal': 'Annotated network', 'steps': steps})
    assert compiled['steps'][-1]['input_filename'] == ('network' if ambiguous else 'spectra1')
    changes = (compiled.get('method_trace') or {}).get('execution_transformations', [])
    assert any('谱图输入' in item['summary'] for item in changes) is (not ambiguous)


def test_library_annotation_keeps_valid_external_spectra(tmp_path):
    spectra = tmp_path / 'provided.mgf'
    spectra.write_text('BEGIN IONS\nPEPMASS=100\n50 1\nEND IONS\n')
    compiled = compile_semantic_plan({'goal': 'Annotate supplied spectra', 'steps': [
        _step(1, 'feature_detection', ['ms_preprocessing_xcms'], '/data/mzml', 'spectra1',
              {'ms_preprocessing_xcms': {'extract_ms2': True}}),
        _step(2, 'library_matching', ['identification_sirius'], str(spectra), 'annotations')]})
    assert compiled['steps'][-1]['input_filename'] == str(spectra)


def test_annotation_binding_sees_ms2_export_enabled_during_candidate_preparation():
    from plan.schema import PlanDocument
    document = PlanDocument(**{'goal': 'Annotated network', 'steps': [
        _step(1, 'feature_detection', ['ms_preprocessing_mzmine'], '/data/mzml', 'peaks',
              {'ms_preprocessing_mzmine': {'workflow': 'official'}}),
        _step(2, 'network_analysis', ['identification_gnps'], ['peaks', 'peaks'], 'network'),
        _step(3, 'library_matching', ['identification_sirius'], 'network', 'annotations')]})
    enriched, mcp, failures = vt._prepare_candidate(document, None)
    assert not failures, failures
    assert mcp is not None
    assert enriched['steps'][-1]['input_filename'] == 'peaks'
    assert mcp['steps'][0]['tool_parameters']['ms_preprocessing_mzmine']['parameters']['export_ms2'] is True


@pytest.mark.parametrize('parameters', [{}, {'workflow': 'legacy'}])
def test_ms2_contract_repair_does_not_switch_default_or_explicit_legacy_workflow(parameters):
    from plan.schema import PlanDocument

    document = PlanDocument(**{'goal': 'Annotated network', 'steps': [
        _step(1, 'feature_detection', ['ms_preprocessing_mzmine'], '/data/mzml', 'peaks',
              {'ms_preprocessing_mzmine': parameters}),
        _step(2, 'network_analysis', ['identification_gnps'], ['peaks', 'peaks'], 'network'),
        _step(3, 'library_matching', ['identification_sirius'], 'network', 'annotations')]})

    enriched, mcp, failures = vt._prepare_candidate(document, None)

    assert mcp is None
    assert any(item.get('type') == 'input_contract' and item.get('step') == 2
               for item in failures)
    actual = enriched['steps'][0]['tool_parameters'].get('ms_preprocessing_mzmine', {}).get('parameters', {})
    assert actual == parameters
    assert not actual.get('export_ms2')


# ---------------------------------------------------------------- 报错可操作性

def test_incompatible_input_error_names_producer_and_alternatives(tmp_path):
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("sample,group\nA,control\nB,treated\n")
    plan = {"goal": "g", "steps": [
        _step(1, "data_conversion", ["convert_raw_to_mzml_msconvert"], "raw", "mzml"),
        _step(2, "statistical_analysis", ["pre_statistics_qc_pipeline"], ["mzml", str(metadata)], "qc")]}
    failures = [item for item in validate_plan(plan) if item["status"] != "ok"]
    assert failures
    notes = "\n".join(item["note"] for item in failures)
    assert "步骤 1" in notes
    assert "mzML" in notes or "mzml" in notes
    assert "ms_preprocessing_xcms" in notes


def test_mzmine_pipeline_entry_is_registered_and_resolvable():
    from plan.validate_tools import _find_any_supported

    entry = _find_any_supported("ms_preprocessing_mzmine")
    assert entry is not None and entry["keyword"] == "ms_preprocessing_mzmine"
    assert entry["primary_output"]["artifact_type"] == "feature_table_directory"
    assert _find_any_supported("ms_preprocessing_mzmine")["keyword"] == "ms_preprocessing_mzmine"


def test_catalog_runtime_is_consistent():
    registry = validate_catalog_runtime()
    assert registry, "live MCP registry 不应为空"


# ---------------------------------------------------------------- 绘图契约


def test_heatmap_visualization_yields_a_contract_valid_plot_spec(tmp_path):
    """实测故障：计划里出现热图时，模板的 field_mapping 为空 → 整份计划报 Step 0: plot_specs。"""
    from plan.schema import PlanDocument

    metadata = tmp_path / "metadata.csv"
    metadata.write_text("sample,group\nA,control\nB,treated\n")
    from plan.validate_tools import plan_with_tool_check

    class FakePlanner:
        def __init__(self, plan):
            self.plan = plan
            self.revisions = []

        def generate(self, *args, **kwargs):
            return PlanDocument(**self.plan)

        def revise(self, plan, feedback, origin="user"):
            self.revisions.append(feedback)
            return plan

        def reground(self, plan, *args, **kwargs):
            return plan

    plan = {
        "goal": "g",
        "visualizations": [
            {"name": "PCA得分图", "chart_type": "PCA scores plot", "source_step": 2},
            {"name": "差异代谢物热图", "chart_type": "Heatmap", "source_step": 2},
        ],
        "steps": [
            _step(1, "feature_detection", ["ms_preprocessing_xcms"], "mzml", "features",
                  {"ms_preprocessing_xcms": {"extract_ms2": True}}),
            _step(2, "statistical_analysis", ["statistics_supervised_pls_da"], ["features", str(metadata)], "stats"),
        ],
    }

    planner = FakePlanner(plan)
    document, _ = plan_with_tool_check(planner, "", "goal", "/data", "desc", max_rounds=2)
    payload = json.loads(document.to_json())
    specs = {spec["plot_id"]: spec for spec in payload.get("plot_specs") or []}

    assert planner.revisions == [], "绘图契约不合规时不应逼 LLM 修订"
    heatmap = next(spec for spec in specs.values() if spec["chart_type"] == "heatmap")
    assert set(heatmap["field_mapping"]) == {"row", "column", "value"}
    assert not [item for item in vt.validate_mcp_plan(payload) if item["status"] != "ok"]


def test_template_contract_mismatch_degrades_instead_of_failing(monkeypatch, tmp_path):
    """模板与绘图契约不一致时：剔除该 spec 并留痕，而不是让整份计划失败。"""
    import copy as _copy

    metadata = tmp_path / "metadata.csv"
    metadata.write_text("sample,group\nA,control\nB,treated\n")

    from plan.schema import PlanDocument
    from plan import validate_tools as validate_module

    class FakePlanner:
        def __init__(self, plan):
            self.plan = plan
            self.revisions = []

        def generate(self, *args, **kwargs):
            return PlanDocument(**self.plan)

        def revise(self, plan, feedback, origin="user"):
            self.revisions.append(feedback)
            return plan

        def reground(self, plan, *args, **kwargs):
            return plan

    def broken_compile(document):
        broken = _copy.deepcopy(document)
        broken["plot_specs"] = [{
            "plot_id": "bad_heatmap", "chart_type": "heatmap", "source_artifact": "stats",
            "source_file": "heatmap_top_vip_matrix.csv", "field_mapping": {}, "output_file": "bad_heatmap.png",
        }]
        return broken

    monkeypatch.setattr(validate_module, "compile_registered_plot_specs", broken_compile)

    plan = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["ms_preprocessing_xcms"], "mzml", "features",
              {"ms_preprocessing_xcms": {"extract_ms2": True}}),
        _step(2, "statistical_analysis", ["statistics_supervised_pls_da"], ["features", str(metadata)], "stats"),
    ]}

    document, _ = validate_module.plan_with_tool_check(
        FakePlanner(plan), "", "goal", "/data", "desc", max_rounds=2
    )
    payload = json.loads(document.to_json())

    assert payload["plot_specs"] == []
    summaries = [item["summary"] for item in payload["method_trace"]["execution_transformations"]]
    assert any("bad_heatmap" in summary for summary in summaries)


# ------------------------------------------------- 参数值域归一化（20260916 回归）


class TestParameterDomainNormalization:
    """Shared enum alias handling remains available after retiring CAMERA."""

    def test_alias_is_normalized_and_recorded(self):
        from plan.param_domains import normalize_tool_parameters
        parameters = {"polarity": "POS"}
        normalized = normalize_tool_parameters("", parameters)
        assert normalized == {"polarity": "positive"}
        assert parameters == {"polarity": "POS"}

    @pytest.mark.parametrize("alias", ["POS", "Pos", "pos", "POSITIVE", "+", "esi+"])
    def test_all_polarity_aliases_normalized(self, alias):
        from plan.param_domains import normalize_param
        assert normalize_param("", "polarity", alias) == "positive"

    def test_canonical_value_is_untouched(self):
        tool = "pre_statistics_qc_pipeline"
        steps = [_step(1, "statistical_analysis", [tool], "features", "qc",
                       {tool: {"presence_basis": "legacy_finite"}})]
        assert type_repair.sanitize_tool_parameters(steps) == []
        assert steps[0]["tool_parameters"][tool]["presence_basis"] == "legacy_finite"

    def test_illegal_value_is_left_for_validator(self):
        tool = "pre_statistics_qc_pipeline"
        steps = [_step(1, "statistical_analysis", [tool], "features", "qc",
                       {tool: {"presence_basis": "POSS"}})]
        type_repair.sanitize_tool_parameters(steps)
        assert steps[0]["tool_parameters"][tool]["presence_basis"] == "POSS"
        with pytest.raises(UnsupportedToolParameterError, match="presence_basis"):
            to_mcp_plan(compile_semantic_plan({"goal": "g", "steps": steps}))

    def test_manifest_view_normalizes_end_to_end(self, tmp_path):
        from plan.schema import PlanDocument
        tool = "pre_statistics_qc_pipeline"
        metadata = tmp_path / "metadata.csv"
        metadata.write_text("sample,group\nA,control\nB,treated\n")
        document = PlanDocument(goal="g", steps=[_step(
            1, "statistical_analysis", [tool], ["features", str(metadata)], "qc",
            {tool: {"qc_rlsc_frac": "0.5", "contrast_id": "treated_vs_control"}})])
        enriched, mcp, failures = vt._prepare_candidate(document, None)
        assert not failures, failures
        assert mcp["steps"][0]["tool_parameters"][tool]["qc_rlsc_frac"] == 0.5
        summaries = [item["summary"] for item in enriched["method_trace"]["execution_transformations"]]
        assert any("qc_rlsc_frac" in summary for summary in summaries), summaries


class TestPlanSchemaParamDomains:
    @staticmethod
    def _document(tool, params):
        from plan.schema import PlanDocument
        return PlanDocument(goal="g", steps=[{
            "step_number": 1, "stage": "statistical_analysis", "description": "d",
            "tools": [tool], "tool_parameters": {tool: params}}])

    def test_alias_accepted_by_validator(self):
        # Alias acceptance is exercised above through the shared enum API;
        # the current QC public tool uses canonical presence_basis values.
        doc = self._document("pre_statistics_qc_pipeline", {"presence_basis": "legacy_finite"})
        assert doc.steps[0].tool_parameters["pre_statistics_qc_pipeline"]["presence_basis"] == "legacy_finite"

    def test_illegal_value_rejected_by_validator(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError, match="presence_basis"):
            self._document("pre_statistics_qc_pipeline", {"presence_basis": "POSS"})

    def test_params_for_unselected_tool_rejected(self):
        from pydantic import ValidationError
        from plan.schema import PlanDocument
        with pytest.raises(ValidationError, match="不在本步"):
            PlanDocument(
                goal="g", steps=[{"step_number": 1, "stage": "statistical_analysis",
                                  "description": "d", "tools": ["pre_statistics_qc_pipeline"],
                                  "tool_parameters": {"ms_preprocessing_mzmine": {"parameters": {}}}}])

    def test_unconstrained_params_pass(self):
        doc = self._document("pre_statistics_qc_pipeline", {"qc_rlsc_frac": 0.5})
        assert doc.steps[0].tool_parameters["pre_statistics_qc_pipeline"]["qc_rlsc_frac"] == 0.5


def test_nested_producer_domain_rejects_illegal_grouping_scope():
    plan = {"goal": "g", "steps": [_step(
        1, "feature_detection", ["ms_preprocessing_xcms"], "mzml", "features",
        {"ms_preprocessing_xcms": {"grouping_scope": "POSS"}})]}
    errors = vt._dispatch_plan_errors(plan)
    assert any("grouping_scope" in item["note"] for item in errors), errors
