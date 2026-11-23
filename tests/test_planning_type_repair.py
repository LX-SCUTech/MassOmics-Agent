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
    return {
        "step_number": number,
        "stage": stage,
        "description": f"{stage} step",
        "tools": list(tools),
        "input_filename": input_name,
        "output_filename": output_name,
        "mode": "sequential",
        "tool_parameters": params or {},
    }


# ---------------------------------------------------------------- 参数往返


def test_mcp_named_parameters_survive_compile_and_mcp_conversion():
    plan = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["data_preprocessing_xcms"], "mzml", "features",
              {"data_preprocessing_xcms": {"extract_ms2": True, "blank_pattern": "BK\\-"}}),
    ]}

    compiled = compile_semantic_plan(json.loads(json.dumps(plan)))
    mcp = to_mcp_plan(compiled)

    assert mcp["steps"][0]["tools"] == ["data_preprocessing_xcms"]
    assert mcp["steps"][0]["tool_parameters"]["data_preprocessing_xcms"] == {
        "extract_ms2": True, "blank_pattern": "BK\\-",
    }


def test_keyword_named_parameters_are_still_accepted():
    plan = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["XCMS-Centwave"], "mzml", "features",
              {"XCMS-Centwave": {"extract_ms2": True}}),
    ]}

    mcp = to_mcp_plan(compile_semantic_plan(json.loads(json.dumps(plan))))

    assert mcp["steps"][0]["tool_parameters"]["data_preprocessing_xcms"] == {"extract_ms2": True}


def test_parameter_evidence_tool_name_follows_tool_rename():
    plan = {"goal": "g", "steps": [
        _step(1, "redundant_filtering", ["redundant_feature_filtering_camera"], "peaks", "filtered",
              {"redundant_feature_filtering_camera": {"ppm": 10}}),
    ]}
    plan["steps"][0]["parameter_evidence"] = [
        {"tool": "redundant_feature_filtering_camera", "parameter": "ppm", "value": 10},
    ]

    compiled = compile_semantic_plan(json.loads(json.dumps(plan)))

    assert compiled["steps"][0]["tools"] == ["CAMERA"]
    assert compiled["steps"][0]["tool_parameters"] == {"CAMERA": {"ppm": 10}}
    assert compiled["steps"][0]["parameter_evidence"][0]["tool"] == "CAMERA"


def test_unknown_parameters_fail_loudly_instead_of_disappearing():
    """duyun skill 曾注入 noise_level_ms1/min_height/min_scans 三个不存在的参数名。"""
    plan = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["peak_detection_mzmine_adap"], "mzml", "peaks",
              {"peak_detection_mzmine_adap": {"noise_level_ms1": 10000}}),
    ]}

    with pytest.raises(UnsupportedToolParameterError, match="noise_level_ms1"):
        to_mcp_plan(compile_semantic_plan(json.loads(json.dumps(plan))))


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


def _duyun_plan(feature_tool="peak_detection_mzmine_adap"):
    return {"goal": "g", "steps": [
        _step(1, "data_conversion", ["convert_raw_to_mzml_msconvert"], "/raw", "01_mzml"),
        _step(2, "feature_detection", [feature_tool], "01_mzml", "02_peaks"),
        _step(3, "redundant_filtering", ["redundant_feature_filtering_camera"], "02_peaks", "03_cam"),
        _step(4, "missing_value_imputation",
              ["feature_filtering_and_missing_value_imputation_knn"], "03_cam", "04_imputed"),
        _step(5, "statistical_analysis", ["statistical_analysis_mixomics"], "04_imputed", "05_stats"),
        _step(6, "library_matching", ["library_match_cosine"], "02_peaks", "06_annotation"),
    ]}


def test_apply_tool_correction_never_creates_an_unreachable_branch(monkeypatch):
    from plan import runtime_capabilities
    from plan import planner_postprocess
    monkeypatch.setattr(planner_postprocess, "inspect_tool", lambda tool, **kwargs:
                        runtime_capabilities.Capability(tool, "test", None, "unknown"))
    plan = _duyun_plan()
    # Explicitly permit the official MZmine workflow: the default legacy
    # workflow cannot supply the competing matrix/MS2 route.
    plan["steps"][1]["tool_parameters"] = {
        "data_preprocessing_mzmine": {"workflow": "official"},
    }

    corrected = apply_tool_correction(plan, "duyun-maojian-lcms-fochx-2026")
    feature_step = corrected["steps"][1]

    # Multiple matrix/MS2-capable routes require A to choose. The compiler
    # must expose the incompatible route rather than choose a preferred tool.
    assert feature_step["tools"] == ["peak_detection_mzmine_adap"]
    assert [item for item in validate_plan(corrected) if item["status"] != "ok"]


def test_apply_tool_correction_honours_skill_declared_tool_when_mgf_available(monkeypatch):
    from plan import runtime_capabilities
    from plan import planner_postprocess
    monkeypatch.setattr(planner_postprocess, "inspect_tool", lambda tool, **kwargs:
                        runtime_capabilities.Capability(tool, "test", None, "unknown"))
    """skill 要求 Cosine/FBMN → 峰检测必须能出 MGF。

    MZmine 完整流程现在通过 export_ms2 产出配对 MGF（见 src/tools/MZmine.py），
    因此它既满足下游类型又满足 MS2 需求，应被选中而不是回退到 XCMS。
    """
    plan = _duyun_plan()
    plan["steps"][1]["tool_parameters"] = {
        "data_preprocessing_mzmine": {"workflow": "official"},
    }

    corrected = apply_tool_correction(plan, "duyun-maojian-lcms-fochx-2026")
    step = corrected["steps"][1]

    assert step["tools"] == ["peak_detection_mzmine_adap"]
    assert not step.get("selected_output_tool")
    assert any("Multiple feasible" in reason or "无可用候选" in reason
               for reason in corrected.get("method_trace", {}).get("selection_basis", []))


def test_apply_tool_correction_ignores_skills_without_declared_tools():
    """未声明任何 MCP 工具的 skill（含不存在的 skill 名）不应触发任何改写。"""
    plan = _duyun_plan()

    for skill in ("some-other-skill", "keemun-lcms-untargeted-2023", "", None):
        untouched = apply_tool_correction(json.loads(json.dumps(plan)), skill)
        assert untouched["steps"][1]["tools"] == ["peak_detection_mzmine_adap"], skill


def test_conditional_switch_enabled_only_when_downstream_needs_it():
    without_ms2 = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["data_preprocessing_xcms"], "mzml", "features"),
        _step(2, "statistical_analysis", ["statistical_analysis_mixomics"], "features", "stats"),
    ]}
    changes = type_repair.enable_required_conditional_outputs(without_ms2["steps"])
    assert changes == []

    with_ms2 = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["data_preprocessing_xcms"], "mzml", "features"),
        _step(2, "library_matching", ["library_match_cosine"], "features", "annotation"),
    ]}
    changes = type_repair.enable_required_conditional_outputs(with_ms2["steps"])

    assert changes and changes[0]["added"] == {"extract_ms2": True}
    assert with_ms2["steps"][0]["tool_parameters"]["data_preprocessing_xcms"]["extract_ms2"] is True


def test_network_step_is_not_wired_to_a_feature_table():
    """FBMN 的 input_mgf 曾被接成特征表：必须只在存在真实 MGF 产出者时才接线。"""
    plan = _duyun_plan()
    compiled = compile_semantic_plan(json.loads(json.dumps(plan)))

    network = [step for step in compiled["steps"] if step["stage"] == "network_analysis"]
    assert not network, "没有 MGF 上游时不应凭空出现 network_analysis 输入接线"

    peak_only = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["peak_detection_mzmine_adap"], "mzml", "peaks"),
        _step(2, "network_analysis", ["molecular_networking_fbmn"], "peaks", "network"),
    ]}
    compiled_peak = compile_semantic_plan(json.loads(json.dumps(peak_only)))
    # 找不到矩阵来源时不覆盖计划已声明的输入；由校验器给出类型不兼容与输入数量不足
    assert compiled_peak["steps"][1]["input_filename"] == "peaks"
    failures = [item for item in validate_plan(compiled_peak) if item["status"] != "ok"]
    assert any("mgf_file" in item["note"] for item in failures)


def test_unknown_parameters_are_dropped_and_recorded_not_silently_kept():
    """模型发明参数名（如 MetNormalizer 的 qc_value）不能拖垮整个计划，但也必须留痕。"""
    steps = [
        _step(1, "batch_correction", ["batch_effect_correction_metnormalizer"], "features", "bc",
              {"batch_effect_correction_metnormalizer": {"qc_value": 0.3, "svr_c": 1.0}}),
    ]
    steps[0]["parameter_evidence"] = [
        {"tool": "batch_effect_correction_metnormalizer", "parameter": "qc_value", "value": 0.3},
        {"tool": "batch_effect_correction_metnormalizer", "parameter": "svr_c", "value": 1.0},
    ]

    changes = type_repair.sanitize_tool_parameters(steps)

    assert changes == [{
        "type": "drop_unknown_parameters",
        "step": 1,
        "tool": "MetNormalizer",
        "dropped": ["qc_value"],
    }]
    assert steps[0]["tool_parameters"]["batch_effect_correction_metnormalizer"] == {"svr_c": 1.0}
    assert [item["parameter"] for item in steps[0]["parameter_evidence"]] == ["svr_c"]
    # 清理后必须能过 MCP 参数白名单
    to_mcp_plan(compile_semantic_plan({"goal": "g", "steps": steps}))


def test_fractional_integer_parameter_is_coerced_and_unclaimed():
    """run_20260917_144141：MetNormalizer 的 `multiple`（签名 int=5，语义"取 top-N 个
    最相关 QC 峰"）被写成 1.5。值域表无法表达"整数"，四道门全部放行，FastMCP 抛
    int_from_float，第 5 步未执行、下游 3 步连锁跳过。

    计划层的处置：确定性回退注册表默认值（5）并删除对应的 parameter_evidence，
    保证「计划声称的参数」=「实际执行的参数」，且不是静默改值（写入 method_trace）。
    """
    steps = [
        _step(5, "batch_correction", ["MetNormalizer"], "features", "bc",
              {"MetNormalizer": {"multiple": 1.5, "qc_column": "is_qc"}}),
    ]
    steps[0]["parameter_evidence"] = [
        {"tool": "MetNormalizer", "parameter": "multiple", "value": 1.5},
        {"tool": "MetNormalizer", "parameter": "qc_column", "value": "is_qc"},
    ]

    changes = type_repair.sanitize_tool_parameters(steps)

    assert [c["type"] for c in changes] == ["coerce_parameter_types"]
    assert changes[0]["coerced"] == {"multiple": {"from": 1.5, "to": 5}}
    assert steps[0]["tool_parameters"]["MetNormalizer"]["multiple"] == 5
    assert steps[0]["tool_parameters"]["MetNormalizer"]["qc_column"] == "is_qc"
    assert [item["parameter"] for item in steps[0]["parameter_evidence"]] == ["qc_column"]
    # 回退后的计划必须能过 MCP 参数白名单
    to_mcp_plan(compile_semantic_plan({"goal": "g", "steps": steps}))


def test_integral_float_parameter_is_left_alone():
    """5.0 是 pydantic 能接受的形式，不能被改写（避免把可跑通的计划改成另一个值）。"""
    steps = [
        _step(5, "batch_correction", ["MetNormalizer"], "features", "bc",
              {"MetNormalizer": {"multiple": 5.0}}),
    ]

    changes = type_repair.sanitize_tool_parameters(steps)

    assert changes == []
    assert steps[0]["tool_parameters"]["MetNormalizer"]["multiple"] == 5.0


# ---------------------------------------------------------------- 步骤注入


def test_skill_omissions_are_visible_without_silent_step_insertion(monkeypatch):
    # The old paper-specific fixture is absent from the generic knowledge corpus.
    # Keep the contract proof using an anonymous executable method declaration.
    monkeypatch.setattr("plan.skill_loader.load_skill_text", lambda name: (
        "```yaml\nmolecular_networking_fbmn:\n  min_cosine: 0.7\n```"))
    plan = _duyun_plan(feature_tool="data_preprocessing_xcms")
    plan["steps"] = plan["steps"][:2]
    plan["steps"][1]["tool_parameters"] = {"data_preprocessing_xcms": {"extract_ms2": True}}
    original = json.loads(json.dumps(plan["steps"]))
    result = ensure_skill_workflow_completeness(plan, "synthetic-method-omission")
    assert result["steps"] == original
    assert any(r["tool"] == "molecular_networking_fbmn" and r["status"] == "not_planned"
               for r in result["method_trace"]["method_requirements"])


def test_completeness_does_not_inject_without_an_mgf_producer():
    """KPIC 只有峰表产物、没有任何 MGF 条件产物 → 不应注入依赖 MS2 的步骤。"""
    plan = {"goal": "g", "steps": [
        _step(1, "data_conversion", ["convert_raw_to_mzml_msconvert"], "/raw", "01_mzml"),
        _step(2, "feature_detection", ["data_preprocessing_kpic"], "01_mzml", "02_peaks"),
    ]}

    injected = ensure_skill_workflow_completeness(plan, "duyun-maojian-lcms-fochx-2026")
    stages = [step["stage"] for step in injected["steps"]]
    gaps = injected["method_trace"]["method_requirements"]

    assert "library_matching" not in stages and "network_analysis" not in stages
    assert any(r["status"] == "not_planned" for r in gaps)


def test_omitted_network_does_not_force_adap_ms2_export():
    plan = {"goal": "g", "steps": [
        _step(1, "data_conversion", ["convert_raw_to_mzml_msconvert"], "/raw", "01_mzml"),
        _step(2, "feature_detection", ["peak_detection_mzmine_adap"], "01_mzml", "02_peaks"),
    ]}
    result = ensure_skill_workflow_completeness(plan, "duyun-maojian-lcms-fochx-2026")
    assert len(result["steps"]) == 2
    assert type_repair.enable_required_conditional_outputs(result["steps"]) == []


def test_skill_postprocess_is_reapplied_after_revision():
    """revise 保留Skill追踪和方法缺口，但不悄悄撤销智能体的工具/步骤选择。"""
    from plan.schema import PlanDocument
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
        _step(1, "feature_detection", ["peak_detection_mzmine_adap"], "mzml", "peaks"),
        _step(2, "statistical_analysis", ["statistical_analysis_mixomics"], "peaks", "stats"),
    ], "duyun-maojian-lcms-fochx-2026")
    second = plan_dict([
        _step(1, "feature_detection", ["data_preprocessing_xcms"], "mzml", "features",
              {"data_preprocessing_xcms": {"extract_ms2": True}}),
        _step(2, "statistical_analysis", ["statistical_analysis_mixomics"], "features", "stats"),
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
    """模型为 MS2 步骤凭空写的路径（实测 <outputspace>/mgf_file）必须被改接到真实上游。"""
    plan = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["data_preprocessing_xcms"], "/data/mzml", "/out/01_feature_table",
              {"data_preprocessing_xcms": {"extract_ms2": True}}),
        _step(2, "redundant_filtering", ["redundant_feature_filtering_camera"],
              "/out/01_feature_table", "/out/02_filtered"),
        _step(3, "statistical_analysis", ["statistical_analysis_mixomics"],
              "/out/02_filtered", "/out/03_stats"),
        _step(4, "library_matching", ["library_match_cosine"],
              "/data2/luxiang/MOA_complete/outputspace/mgf_file", "/out/04_annot"),
    ]}

    compiled = compile_semantic_plan(json.loads(json.dumps(plan)))

    assert compiled["steps"][3]["input_filename"] == "/out/01_feature_table"
    assert not [item for item in validate_plan(plan) if item["status"] != "ok"]


def test_real_external_paths_are_never_rewired():
    plan = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["data_preprocessing_xcms"], "/data/raw", "/out/01_feature_table"),
        _step(2, "statistical_analysis", ["statistical_analysis_mixomics"],
              "/out/01_feature_table", "/out/02_stats"),
    ]}

    compiled = compile_semantic_plan(json.loads(json.dumps(plan)))

    assert compiled["steps"][0]["input_filename"] == "/data/raw"


@pytest.mark.parametrize('ambiguous', [False, True])
def test_library_annotation_uses_unique_spectra_not_network_output(ambiguous):
    steps = [_step(1, 'feature_detection', ['data_preprocessing_xcms'], '/data/mzml', 'spectra1',
                   {'data_preprocessing_xcms': {'extract_ms2': True}})]
    if ambiguous:
        steps.append(_step(2, 'feature_detection', ['data_preprocessing_xcms'], '/data/mzml', 'spectra2',
                           {'data_preprocessing_xcms': {'extract_ms2': True}}))
    steps += [_step(len(steps)+1, 'network_analysis', ['molecular_networking_fbmn'],
                    ['spectra1', 'spectra1'], 'network'),
              _step(len(steps)+2, 'library_matching', ['library_match_cosine'], 'network', 'annotations')]
    compiled = compile_semantic_plan({'goal': 'Annotated network', 'steps': steps})
    assert compiled['steps'][-1]['input_filename'] == ('network' if ambiguous else 'spectra1')
    changes = (compiled.get('method_trace') or {}).get('execution_transformations', [])
    assert any('谱图输入' in item['summary'] for item in changes) is (not ambiguous)


def test_library_annotation_keeps_valid_external_spectra(tmp_path):
    spectra = tmp_path / 'provided.mgf'
    spectra.write_text('BEGIN IONS\nPEPMASS=100\n50 1\nEND IONS\n')
    compiled = compile_semantic_plan({'goal': 'Annotate supplied spectra', 'steps': [
        _step(1, 'feature_detection', ['data_preprocessing_xcms'], '/data/mzml', 'spectra1',
              {'data_preprocessing_xcms': {'extract_ms2': True}}),
        _step(2, 'library_matching', ['library_match_cosine'], str(spectra), 'annotations')]})
    assert compiled['steps'][-1]['input_filename'] == str(spectra)


def test_annotation_binding_sees_ms2_export_enabled_during_candidate_preparation():
    from plan.schema import PlanDocument
    document = PlanDocument(**{'goal': 'Annotated network', 'steps': [
        _step(1, 'feature_detection', ['data_preprocessing_mzmine'], '/data/mzml', 'peaks',
              {'data_preprocessing_mzmine': {'workflow': 'official'}}),
        _step(2, 'network_analysis', ['molecular_networking_fbmn'], ['peaks', 'peaks'], 'network'),
        _step(3, 'library_matching', ['library_match_cosine'], 'network', 'annotations')]})
    enriched, mcp, failures = vt._prepare_candidate(document, None)
    assert not failures, failures
    assert mcp is not None
    assert enriched['steps'][-1]['input_filename'] == 'peaks'
    assert mcp['steps'][0]['tool_parameters']['data_preprocessing_mzmine']['export_ms2'] is True


@pytest.mark.parametrize('parameters', [{}, {'workflow': 'legacy'}])
def test_ms2_contract_repair_does_not_switch_default_or_explicit_legacy_workflow(parameters):
    from plan.schema import PlanDocument

    document = PlanDocument(**{'goal': 'Annotated network', 'steps': [
        _step(1, 'feature_detection', ['data_preprocessing_mzmine'], '/data/mzml', 'peaks',
              {'data_preprocessing_mzmine': parameters}),
        _step(2, 'network_analysis', ['molecular_networking_fbmn'], ['peaks', 'peaks'], 'network'),
        _step(3, 'library_matching', ['library_match_cosine'], 'network', 'annotations')]})

    enriched, mcp, failures = vt._prepare_candidate(document, None)

    assert mcp is None
    assert any(item.get('type') == 'input_contract' and item.get('step') == 2
               for item in failures)
    actual = enriched['steps'][0]['tool_parameters'].get('MZMine-Pipeline', {})
    assert actual == parameters
    assert not actual.get('export_ms2')


# ---------------------------------------------------------------- 报错可操作性

def test_incompatible_input_error_names_producer_and_alternatives():
    plan = {"goal": "g", "steps": [
        _step(1, "feature_detection", ["peak_detection_mzmine_adap"], "mzml", "02_peaks"),
        _step(2, "redundant_filtering", ["redundant_feature_filtering_camera"], "02_peaks",
              "03_filtered_feature_table"),
        _step(3, "batch_correction", ["batch_effect_correction_metnormalizer"],
              "03_filtered_feature_table", "04_bc"),
    ]}

    failures = [item for item in validate_plan(plan) if item["status"] != "ok"]

    assert failures, "峰表分支进入 MetNormalizer 必须失败"
    note = failures[0]["note"]
    assert "步骤 2" in note
    assert "逐运行峰表" in note
    assert "data_preprocessing_xcms" in note


# ---------------------------------------------------------------- catalog 契约


def test_mzmine_pipeline_entry_is_registered_and_resolvable():
    from plan.validate_tools import _find_any_supported

    entry = _find_any_supported("mzmine_complete_workflow")
    assert entry is not None and entry["keyword"] == "MZMine-Pipeline"
    assert entry["primary_output"]["artifact_type"] == "feature_table_directory"
    assert _find_any_supported("data_preprocessing_mzmine")["keyword"] == "MZMine-Pipeline"


def test_catalog_runtime_is_consistent():
    registry = validate_catalog_runtime()
    assert registry, "live MCP registry 不应为空"


# ---------------------------------------------------------------- 绘图契约


def test_heatmap_visualization_yields_a_contract_valid_plot_spec():
    """实测故障：计划里出现热图时，模板的 field_mapping 为空 → 整份计划报 Step 0: plot_specs。"""
    from plan.schema import PlanDocument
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
            _step(1, "feature_detection", ["data_preprocessing_xcms"], "mzml", "features",
                  {"data_preprocessing_xcms": {"extract_ms2": True}}),
            _step(2, "statistical_analysis", ["statistical_analysis_mixomics"], "features", "stats"),
        ],
    }

    planner = FakePlanner(plan)
    document, _ = plan_with_tool_check(planner, "", "goal", "/data", "desc", max_rounds=2)
    payload = json.loads(document.to_json())
    specs = {spec["plot_id"]: spec for spec in payload.get("plot_specs") or []}

    assert planner.revisions == [], "绘图契约不合规时不应逼 LLM 修订"
    heatmap = next(spec for plot_id, spec in specs.items() if plot_id.endswith("mixomics_heatmap"))
    assert set(heatmap["field_mapping"]) == {"row", "column", "value"}
    assert not [item for item in vt.validate_mcp_plan(payload) if item["status"] != "ok"]


def test_template_contract_mismatch_degrades_instead_of_failing(monkeypatch):
    """模板与绘图契约不一致时：剔除该 spec 并留痕，而不是让整份计划失败。"""
    import copy as _copy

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
        _step(1, "feature_detection", ["data_preprocessing_xcms"], "mzml", "features",
              {"data_preprocessing_xcms": {"extract_ms2": True}}),
        _step(2, "statistical_analysis", ["statistical_analysis_mixomics"], "features", "stats"),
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
    """polarity="POS" 曾导致 CAMERA 阶段失败、下游 4 步连锁跳过。

    run_20260916_161223 的计划里 CAMERA 的 polarity 是 "POS"，而工具只接受
    "positive" —— R 侧 findAdducts() 报 "polarity mode unknown"。这里锁定计划层
    的两个行为：合法别名被归一化（不是拒绝、也不是透传），真非法值被拒绝。
    """

    @staticmethod
    def _camera_step(polarity_value):
        return _step(
            3, "redundant_filtering", ["redundant_feature_filtering_camera"],
            "features", "filtered",
            {"redundant_feature_filtering_camera": {"polarity": polarity_value}},
        )

    def test_alias_is_normalized_and_recorded(self):
        """POS → positive，并在 method_trace 留下归一化记录（可观测，非静默）。"""
        steps = [self._camera_step("POS")]
        changes = type_repair.sanitize_tool_parameters(steps)

        assert steps[0]["tool_parameters"]["redundant_feature_filtering_camera"]["polarity"] == "positive"
        normalizations = [c for c in changes if c["type"] == "normalize_parameter_values"]
        assert normalizations, f"缺少归一化记录: {changes}"
        assert normalizations[0]["normalized"]["polarity"] == {"from": "POS", "to": "positive"}

    @pytest.mark.parametrize("alias", ["POS", "Pos", "pos", "POSITIVE", "+", "esi+"])
    def test_all_polarity_aliases_normalized(self, alias):
        steps = [self._camera_step(alias)]
        type_repair.sanitize_tool_parameters(steps)
        assert steps[0]["tool_parameters"]["redundant_feature_filtering_camera"]["polarity"] == "positive"

    def test_canonical_value_is_untouched(self):
        """已是规范值时不产生改动记录（避免噪音）。"""
        steps = [self._camera_step("positive")]
        changes = type_repair.sanitize_tool_parameters(steps)
        assert not [c for c in changes if c["type"] == "normalize_parameter_values"]

    def test_illegal_value_is_left_for_validator(self):
        """真非法值不由清洗步骤改动，留给 schema validator 报错（避免偷偷改值）。"""
        steps = [self._camera_step("POSS")]
        type_repair.sanitize_tool_parameters(steps)
        assert steps[0]["tool_parameters"]["redundant_feature_filtering_camera"]["polarity"] == "POSS"

    def test_manifest_view_normalizes_end_to_end(self):
        """经 _prepare_candidate（编译→修复→契约→MCP）后 polarity 已是规范值。"""
        from plan.schema import PlanDocument

        plan = {
            "goal": "g",
            "steps": [
                _step(1, "redundant_filtering", ["redundant_feature_filtering_camera"],
                      "features", "filtered",
                      {"redundant_feature_filtering_camera": {"polarity": "POS", "cor_eic_th": 0.75}}),
            ],
        }
        enriched, mcp_plan, failures = vt._prepare_candidate(PlanDocument(**plan), data_profile=None)
        polarity = mcp_plan["steps"][0]["tool_parameters"]["redundant_feature_filtering_camera"]["polarity"]
        assert polarity == "positive"
        summaries = [
            item["summary"]
            for item in enriched["method_trace"]["execution_transformations"]
        ]
        assert any("归一化" in summary for summary in summaries), summaries
        assert not [f for f in failures if f["status"] != "ok"], failures


class TestPlanSchemaParamDomains:
    """plan/schema.py 的 tool_parameters validator（覆盖 web/直构 PlanDocument 路径）。"""

    @staticmethod
    def _document(tool, params):
        from plan.schema import PlanDocument

        return PlanDocument(goal="g", steps=[{
            "step_number": 1, "stage": "redundant_filtering", "description": "d",
            "tools": [tool], "tool_parameters": {tool: params},
        }])

    def test_alias_accepted_by_validator(self):
        """合法别名（POS）视为合法：拒绝会让"LLM 写 POS 就规划失败"，过度约束。"""
        doc = self._document("redundant_feature_filtering_camera", {"polarity": "POS"})
        assert doc.steps[0].tool_parameters["redundant_feature_filtering_camera"]["polarity"] == "POS"

    def test_illegal_value_rejected_by_validator(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError, match="polarity"):
            self._document("redundant_feature_filtering_camera", {"polarity": "POSS"})

    def test_params_for_unselected_tool_rejected(self):
        """参数挂到本步未选中的工具上 → 拒绝（执行器永远读不到它）。"""
        from pydantic import ValidationError
        from plan.schema import PlanDocument

        with pytest.raises(ValidationError, match="不在本步"):
            PlanDocument(goal="g", steps=[{
                "step_number": 1, "stage": "redundant_filtering", "description": "d",
                "tools": ["redundant_feature_filtering_camera"],
                "tool_parameters": {"data_preprocessing_mzmine": {"workflow": "official"}},
            }])

    def test_unconstrained_params_pass(self):
        doc = self._document("redundant_feature_filtering_camera",
                             {"ppm": 12.5, "cor_eic_th": 0.8, "filter_by_ips": False})
        assert doc.steps[0].tool_parameters["redundant_feature_filtering_camera"]["ppm"] == 12.5
