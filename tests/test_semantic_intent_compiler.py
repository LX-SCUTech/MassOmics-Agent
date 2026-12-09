import copy
import inspect
import json
from pathlib import Path

import pytest

from plan.validate_tools import (
    UnsupportedToolParameterError,
    compile_semantic_plan,
    enrich_plan_contracts,
    to_mcp_plan,
    validate_catalog_runtime,
    validate_mcp_plan,
    validate_plan,
)


_CATALOG_PATH = Path(__file__).resolve().parents[1] / "src" / "tool_catalog.json"


def _catalog() -> dict:
    return json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))


def _mcp_tools(stage: str) -> list[str]:
    """当前 catalog 中该 stage 的 canonical MCP 工具名（单一权威来源）。"""
    return [
        name
        for entry in _catalog()["tools"]
        if entry.get("stage") == stage and entry.get("support_status") == "supported"
        for name in entry.get("mcp_tools") or []
    ]


def _unknown_parameter(tool: str) -> str:
    """向真实运行时 MCP 注册表取一个该工具确实不接受的参数名（不虚构契约）。"""
    proper = set(validate_catalog_runtime()[tool]["params"])
    name = "ghost"
    while name in proper:
        name += "_"
    return name


def _mcp_step(step_number: int, stage: str, tool: str, *, description: str = "demo",
              input_filename: str | None = None,
              output_filename: str | None = None,
              tool_parameters: dict | None = None) -> dict:
    step = {
        "step_number": step_number,
        "stage": stage,
        "description": description,
        "tools": [tool],
    }
    if input_filename is not None:
        step["input_filename"] = input_filename
    if output_filename is not None:
        step["output_filename"] = output_filename
    if tool_parameters is not None:
        step["tool_parameters"] = tool_parameters
    return step


def test_canonical_fixtures_come_from_the_current_catalog():
    """本文件使用的 fixture 名必须来自当前 catalog，而不是抄写旧接口。"""

    catalog = _catalog()
    by_keyword = {entry["keyword"]: entry for entry in catalog["tools"]}

    for keyword in ("statistics_supervised_pls_da", "statistics_unsupervised_pca",
                    "statistics_differential_selection", "pathway_enrichment_mummichog",
                    "ms_preprocessing_xcms", "identification_gnps"):
        assert keyword in by_keyword, f"{keyword} 不在当前 catalog"
        assert by_keyword[keyword]["support_status"] == "supported"

    # 当前差异筛选消费矩阵和 metadata，只输出统计表，不再提取谱图。
    selection = by_keyword["statistics_differential_selection"]
    assert selection["primary_input"]["artifact_type"] == "feature_table_directory"
    assert selection["additional_inputs"][0]["artifact_type"] == "sample_metadata_csv"
    assert selection["primary_output"]["artifact_type"] == "statistical_result_directory"
    assert by_keyword["statistics_differential_selection"]["mcp_tools"] == [
        "statistics_differential_selection"]

    # 测试里引用的名字就是 catalog 给出的名字（enrichment 还有其它合法路由）。
    for stage, expected in (
        ("statistical_analysis", "statistics_supervised_pls_da"),
        ("statistical_analysis", "statistics_unsupervised_pca"),
        ("differential_feature_extraction", "statistics_differential_selection"),
        ("enrichment_analysis", "pathway_enrichment_mummichog"),
        ("enrichment_analysis", "pathway_enrichment_gsea"),
        ("feature_detection", "ms_preprocessing_xcms"),
        ("library_matching", "identification_gnps"),
    ):
        names = _mcp_tools(stage)
        assert expected in names, f"{expected} 不是 {stage} 的 canonical MCP 工具: {names}"
    # network_analysis 当前没有任何已支持入口：只能用 GNPS 的 fbmn 路由，
    # 这正是差异筛选案例那个历史故障分支。
    assert _mcp_tools("network_analysis") == []

    # to_mcp_plan 的映射规则：单一 MCP 名直接替换，多路由条目保留 keyword，
    # 因此测试不能假设"catalog keyword 一定有同名 MCP 工具"。
    single = {"steps": [{"step_number": 1, "stage": "statistical_analysis",
                         "tools": ["statistics_supervised_pls_da"]}]}
    assert to_mcp_plan(single)["steps"][0]["tools"] == ["statistics_supervised_pls_da"]
    multi = {"steps": [{"step_number": 1, "stage": "enrichment_analysis",
                        "tools": ["pathway_enrichment_ora"]}]}
    assert to_mcp_plan(multi)["steps"][0]["tools"] == ["pathway_enrichment_ora"]
    assert _mcp_tools("enrichment_analysis").count("pathway_enrichment_ora") == 1

    # 无等价入口的旧工具名必须不在 catalog 中（测试以 fail-closed 断言它们）。
    for legacy in ("mixOmics", "scikit-learn", "Cosine", "FBMN", "MolNetEnhancer",
                   "mummichog", "XCMS-Centwave", "extract_differential_features",
                   "MS-Finder", "ms_annotation", "metabolite_annotation",
                   "statistical_analysis_dl", "DeepLearning-based", "MissForest",
                   "data_preprocessing_xcms", "statistical_analysis_mixomics"):
        assert not any(
            legacy in {entry["keyword"], *(entry.get("aliases") or []),
                       *(entry.get("mcp_tools") or [])}
            for entry in catalog["tools"]
        ), f"旧名 {legacy} 仍出现在当前 catalog"


def _validate_tool(tool: str, stage: str) -> dict:
    # 只导入被测函数，避免把模块级 validate_catalog_runtime 别名当同义词使用。
    from plan.validate_tools import validate_tool as check

    return check(tool, stage)


def test_single_tool_group_comparison_compiles_as_one_sequential_call():
    """组间比较的单工具仍是 sequential；参数形状与 MCP 契约一致且不被编译改写。"""

    source = {"goal": "比较五个茶叶等级", "steps": [{
        "step_number": 1, "stage": "statistical_analysis",
        "tools": ["statistics_supervised_pls_da"],
        "mode": "comparison", "description": "PLS-DA比较五组",
        "input_filename": "features", "output_filename": "stats",
        "tool_parameters": {
            "statistics_supervised_pls_da": {"parameters": {"contrast_id": "tea_all"}},
        },
    }]}
    compiled = compile_semantic_plan(source)
    step = compiled["steps"][0]

    assert step["stage"] == "statistical_analysis"
    assert step["tools"] == ["statistics_supervised_pls_da"]
    assert step["mode"] == "sequential"
    assert step["selected_output_tool"] is None
    # 现行监督工具把科学参数放在 parameters 对象内；编译不得重排或丢弃形状。
    assert step["tool_parameters"] == {
        "statistics_supervised_pls_da": {"parameters": {"contrast_id": "tea_all"}},
    }
    assert source["steps"][0]["mode"] == "comparison"
    assert source["steps"][0]["tool_parameters"]["statistics_supervised_pls_da"] == {
        "parameters": {"contrast_id": "tea_all"},
    }

    profile = {"stage": "table", "kinds": ["feature_table"]}
    # validate_plan 对 canonical 工具先回一条 status=ok 判定，同时按现行契约
    # 判定该步的输入端口：PLS-DA 除特征表外还要求 metadata 输入，计划只声明了
    # 一个输入，因此必须失败封闭（报告输入数量不足），而不是产出"可用"计划。
    report = validate_plan(compiled, data_profile=profile)
    assert any(item["status"] == "ok" and item["tool"] == "statistics_supervised_pls_da"
               for item in report), report
    assert any(
        item["status"] == "error"
        and item["tool"] == "statistics_supervised_pls_da"
        and "输入数量不足" in item["note"]
        for item in report
    ), report
    mcp_report = validate_mcp_plan(to_mcp_plan(compiled), data_profile=profile)
    assert [item for item in mcp_report if item["status"] != "ok"] == []


def _method_level_plan():
    return {
        "goal": "筛选差异代谢物并进行通路富集",
        "steps": [
            {
                "step_number": 1,
                "stage": "data_normalization",
                "description": "对峰表进行 Pareto scaling",
                "input_filename": "feature_table",
                "output_filename": "normalized_table",
                "tools": ["pareto_scaling"],
            },
            {
                "step_number": 2,
                "stage": "univariate_statistics",
                "description": "Welch t-test and Benjamini-Hochberg FDR",
                "input_filename": "normalized_table",
                "output_filename": "univariate_results",
                "tools": ["t_test", "benjamini_hochberg_fdr"],
            },
            {
                "step_number": 3,
                "stage": "multivariate_statistics",
                "description": "PCA and PLS-DA with VIP",
                "input_filename": "univariate_results",
                "output_filename": "statistical_results",
                "tools": ["pca", "pls_da"],
            },
            {
                "step_number": 4,
                "stage": "biomarker_selection",
                "description": "multi-threshold filter and performance evaluation",
                "input_filename": "statistical_results",
                "output_filename": "differential_features",
                "tools": ["multi_threshold_filter", "performance_evaluation"],
            },
            {
                "step_number": 5,
                "stage": "pathway_enrichment",
                "description": "使用 mummichog 进行通路富集",
                "input_filename": "differential_features",
                "output_filename": "pathway_results",
                "tools": ["mummichog"],
            },
        ],
        "visualizations": [{"source_step": 3}],
        "plot_specs": [{"source_step": 4, "source_artifact": "differential_features"}],
    }


def test_method_level_steps_compile_to_catalog_steps():
    """方法级描述归并为一步统计，并解析为当前 canonical 统计工具。"""

    compiled = compile_semantic_plan(_method_level_plan())

    # 五个方法级步骤（Pareto/t 检验/FDR/PCA/PLS-DA/阈值筛选/性能评估）属同一统计动作。
    assert len(compiled["steps"]) == 2
    stat_step, enrichment_step = compiled["steps"]
    assert stat_step["stage"] == "statistical_analysis"
    # 方法名（pca/pls_da/...）本身不是工具：编译器按当前 catalog 把它们解析为
    # 两个 canonical 统计入口，并保留各自输入字段映射，而不是原样堆成工具名单。
    assert stat_step["tools"] == [
        "statistics_unsupervised_pca", "statistics_supervised_pls_da",
    ]
    parameters = stat_step["tool_parameters"]
    assert set(parameters) <= set(stat_step["tools"])
    # Welch t 检验与 BH-FDR 只传给支持这些选项的 PLS-DA 入口，且使用当前枚举值。
    pls_parameters = parameters["statistics_supervised_pls_da"]["parameters"]
    assert pls_parameters["test_method"] == "welch_t"
    assert pls_parameters["use_fdr"] is True
    pca_values = parameters.get("statistics_unsupervised_pca", {})
    pca_parameters = pca_values.get("parameters", {})
    assert "test_method" not in pca_parameters and "use_fdr" not in pca_parameters
    for values in parameters.values():
        nested = values.get("parameters") if isinstance(values.get("parameters"), dict) else {}
        for key in ("ncomp_pca", "ncomp_plsda", "model_type", "ratio_pairs"):
            assert key not in values and key not in nested
    # 当前 catalog 的 canonical 输入/输出字段映射（planner 未给 tool_parameters 键时
    # 编译器按 canonical 名建键，不沿用方法名）。
    pca_entry = next(entry for entry in _catalog()["tools"]
                     if entry.get("keyword") == "statistics_unsupervised_pca")
    pls_entry = next(entry for entry in _catalog()["tools"]
                     if entry.get("keyword") == "statistics_supervised_pls_da")
    assert pca_entry["primary_input"]["parameter"] == "table"
    assert pls_entry["primary_input"]["parameter"] == "input_dir"
    assert pls_entry["primary_output"]["parameter"] == "output_dir"
    assert enrichment_step["stage"] == "enrichment_analysis"
    # 唯一在现行 catalog 中的工具被解析为 canonical keyword（mummichog 别名）。
    assert enrichment_step["tools"] == ["pathway_enrichment_mummichog"]
    assert enrichment_step["input_filename"] == "differential_features"
    assert compiled["visualizations"][0]["source_step"] == 1
    assert compiled["plot_specs"][0]["source_step"] == 1


def test_unresolved_unknown_tool_cannot_compile_to_mcp():
    """已推导的方法保留为 canonical 工具；真正的未知工具必须保持可见并失败封闭。"""

    plan = _method_level_plan()
    # 方法级描述已解析为 canonical 统计工具，不是"未解析"：在它们保留的同时
    # 追加一个真正未知的工具，验证 unresolved 只能针对未知名字。
    plan["steps"].append({
        "step_number": 6,
        "stage": "statistical_analysis",
        "description": "使用 not_a_moa_tool 进行额外统计",
        "input_filename": "statistical_results",
        "output_filename": "extra_statistics",
        "tools": ["not_a_moa_tool"],
    })
    compiled = compile_semantic_plan(plan)
    assert len(compiled["steps"]) == 3
    assert compiled["steps"][0]["tools"] == [
        "statistics_unsupervised_pca", "statistics_supervised_pls_da",
    ]
    assert compiled["steps"][2]["tools"] == ["not_a_moa_tool"]
    report = validate_plan(compiled, data_profile={"stage": "table", "kinds": ["feature_table"]})

    # 推导出的 canonical 方法不是 unresolved：没有 fallback 指向它们。
    inferred = set(compiled["steps"][0]["tools"])
    assert not any(
        item["status"] == "fallback" and item.get("original") in inferred
        for item in report
    ), report
    # 只有真正未知的工具是 unresolved（fallback），预检不得把它当作可用工具。
    unresolved = [
        item for item in report
        if item["status"] == "fallback"
        and item.get("original") == "not_a_moa_tool"
        and "未匹配" in item["note"]
    ]
    assert len(unresolved) == 1
    # 唯一可执行的富集步骤不受影响。
    assert compiled["steps"][1]["tools"] == ["pathway_enrichment_mummichog"]

    # 预检/MCP 转换必须失败封闭，而不是产出可执行计划。
    preflight = enrich_plan_contracts(copy.deepcopy(compiled))
    assert any(item["status"] != "ok" for item in validate_plan(
        preflight, data_profile={"stage": "table", "kinds": ["feature_table"]}))
    try:
        mcp_plan = to_mcp_plan(compiled)
    except UnsupportedToolParameterError:
        # 绑定阶段即拒绝同样是失败封闭：未知工具不会进入可执行计划。
        return
    assert "not_a_moa_tool" in mcp_plan["steps"][2]["tools"]
    mcp_report = validate_mcp_plan(mcp_plan)
    assert any(item["status"] == "error" and item["tool"] == "not_a_moa_tool"
               for item in mcp_report), mcp_report
    # 富集步骤在 MCP 层保留 canonical 工具名，不由未知工具"带过"。
    assert mcp_plan["steps"][1]["tools"] == ["pathway_enrichment_mummichog"]


def test_unknown_tool_remains_visible_to_validation():
    plan = {"goal": "demo", "steps": [{
        "step_number": 1,
        "stage": "statistical_analysis",
        "description": "demo",
        "tools": ["not_a_moa_tool"],
    }]}
    report = validate_plan(plan)
    assert report[0]["status"] == "fallback"
    assert "未匹配" in report[0]["note"]


def test_annotation_stage_alias_does_not_invent_an_annotation_backend():
    """通用注释阶段归到现行 stage，但未注册的 `ms_annotation` 必须保持可见并失败封闭。"""

    plan = {
        "goal": "完成代谢物注释",
        "steps": [{
            "step_number": 2,
            "stage": "metabolite_annotation",
            "description": "对差异特征进行代谢物和 MS/MS 注释",
            "input_filename": "differential_features",
            "output_filename": "annotation_results",
            "tools": ["ms_annotation"],
        }],
    }

    compiled = compile_semantic_plan(plan)

    assert compiled["steps"][0]["stage"] == "library_matching"
    # 旧名不得被映射到某个谱库/结构鉴定入口（不隐式选择 Cosine 或别的后端）。
    assert compiled["steps"][0]["tools"] == ["ms_annotation"]
    report = validate_plan(compiled)
    fallback = [item for item in report if item["original"] == "ms_annotation"]
    assert fallback and fallback[0]["status"] == "fallback"
    assert "未匹配" in fallback[0]["note"]


def test_generic_annotation_does_not_select_structure_identification_software():
    plan = {
        "goal": "鉴定未知代谢物",
        "steps": [{
            "step_number": 1,
            "stage": "metabolite_annotation",
            "description": "对未知化合物进行结构鉴定",
            "tools": ["metabolite_annotation"],
        }],
    }

    compiled = compile_semantic_plan(plan)

    assert compiled["steps"][0]["stage"] == "unknown_identification"
    # 通用注释名不是 SIRIUS/CFM-ID 等结构鉴定软件，保持原文暴露给校验。
    assert compiled["steps"][0]["tools"] == ["metabolite_annotation"]
    assert all(tool != "identification_sirius" for tool in compiled["steps"][0]["tools"])
    fallback = [row for row in validate_plan(compiled)
                if row.get("original") == "metabolite_annotation"]
    assert fallback and fallback[0]["status"] == "fallback"


def test_canonical_annotation_stage_is_not_overridden_by_generic_description():
    plan = {
        "goal": "谱库匹配",
        "steps": [{
            "step_number": 1,
            "stage": "unknown_identification",
            "description": "对候选代谢物进行注释",
            "tools": [],
        }],
    }

    compiled = compile_semantic_plan(plan)

    assert compiled["steps"][0]["stage"] == "unknown_identification"
    assert compiled["steps"][0]["tools"] == []
    assert validate_plan(compiled)[0]["status"] == "error"


def test_canonical_pathway_stage_is_not_overridden_by_annotation_context():
    plan = {
        "goal": "通路分析",
        "steps": [{
            "step_number": 1,
            "stage": "pathway_analysis",
            "description": "基于代谢物注释结果进行通路分析",
            "tools": [],
        }],
    }

    compiled = compile_semantic_plan(plan)

    assert compiled["steps"][0]["stage"] == "pathway_analysis"
    assert compiled["steps"][0]["tools"] == []
    assert validate_plan(compiled)[0]["status"] == "error"


def test_unregistered_structure_identification_tool_remains_visible():
    """MS-Finder 已不在现行 catalog：不得回落到 SIRIUS/CFM-ID，必须以未匹配暴露。"""

    plan = {
        "goal": "未知物鉴定",
        "steps": [{
            "step_number": 1,
            "stage": "metabolite_annotation",
            "description": "使用 MS-Finder 进行结构鉴定",
            "tools": ["MS-Finder"],
        }],
    }

    compiled = compile_semantic_plan(plan)
    report = validate_plan(compiled)

    assert compiled["steps"][0]["stage"] == "unknown_identification"
    assert compiled["steps"][0]["tools"] == ["MS-Finder"]
    fallback = [row for row in report if row.get("original") == "MS-Finder"]
    assert fallback and fallback[0]["status"] == "fallback"
    assert "未匹配" in fallback[0]["note"]
    assert "当前不支持" not in fallback[0]["note"]


def test_legacy_internal_execution_names_are_not_silently_mapped():
    """旧内部执行名已从 catalog 移除：保留原文并失败封闭，而不是映射成新的 frontdoor。"""

    plan = {
        "goal": "统计并进行峰检测",
        "steps": [
            {
                "step_number": 1,
                "stage": "feature_detection",
                "description": "检测峰",
                "tools": ["data_preprocessing_xcms"],
            },
            {
                "step_number": 2,
                "stage": "statistical_analysis",
                "description": "统计分析",
                "tools": ["statistical_analysis_mixomics"],
            },
        ],
    }

    compiled = compile_semantic_plan(plan)

    # 两个旧名都不得被"修复"为 ms_preprocessing_xcms / statistics_supervised_pls_da，
    # 行为保持原文可见，由校验器报未匹配。
    assert [step["tools"] for step in compiled["steps"]] == [
        ["data_preprocessing_xcms"], ["statistical_analysis_mixomics"],
    ]
    report = validate_plan(compiled)
    fallbacks = {row.get("original"): row["note"] for row in report
                 if row.get("status") == "fallback" and row.get("original")}
    assert set(fallbacks) == {"data_preprocessing_xcms", "statistical_analysis_mixomics"}
    assert all("未匹配" in note for note in fallbacks.values())


def test_annotation_requires_spectra_while_enrichment_can_consume_statistics():
    """谱图注释不能消费统计结果；富集则可以按既有契约回接统计产物。"""

    plan = {
        "goal": "统计后进行质谱注释",
        "steps": [
            {
                "step_number": 1,
                "stage": "differential_feature_extraction",
                "description": "统计差异特征",
                "tools": ["statistics_differential_selection"],
                "input_filename": ["feature_table", "metadata.csv"],
                "output_filename": "statistics",
            },
            {
                "step_number": 2,
                "stage": "ms_annotation",
                "description": "MS/MS library annotation with the current GNPS library route",
                "tools": ["identification_gnps"],
                "input_filename": "statistics",
                "output_filename": "annotation",
                "tool_parameters": {"identification_gnps": {"operation": "library_search"}},
            },
            {
                "step_number": 3,
                "stage": "pathway_enrichment",
                "description": "mummichog pathway enrichment",
                "tools": ["pathway_enrichment_mummichog"],
                "input_filename": "annotation",
                "output_filename": "pathways",
            },
        ],
    }

    compiled = compile_semantic_plan(plan)
    report = validate_plan(
        compiled,
        data_profile={"stage": "table", "kinds": ["feature_table"]},
    )

    errors = [item for item in report if item["status"] == "error"]
    # 注释步骤必须因缺少谱图输入失败封闭（不是 network/富集等无关阶段）：
    # 当前 library_search 路由的真实契约是 differential_feature_directory，目录内需
    # 同时有 differential_spectra.mgf 和差异特征表，不能再期待旧的 spectra_directory。
    spectra_errors = [
        item for item in errors
        if item["tool"] == "identification_gnps"
        and "differential_feature_directory" in item["note"]
        and "differential_spectra.mgf" in item["note"]
    ]
    assert spectra_errors, f"注释步骤未因缺失谱图输入报错: {errors}"
    # catalog 权威来源：library_search 路由的输入类型与契约说明。
    gnps_entry = next(entry for entry in _catalog()["tools"]
                      if entry.get("keyword") == "identification_gnps")
    library_route = next(route for route in gnps_entry["dispatch"]["routes"]
                         if route["when"] == {"operation": "library_search"})
    assert library_route["primary_input"]["artifact_type"] == "differential_feature_directory"
    assert "differential_spectra.mgf" in library_route["primary_input"]["contract_note"]
    # 注释报错的工具身份是 identification_gnps，而不是 network/富集分支。
    assert not any(item["tool"] == "FBMN" for item in errors), errors
    # 富集步骤的输入被回接到最近的统计产物，而不是被注释步骤的输入名截走。
    assert compiled["steps"][2]["input_filename"] == "statistics"


def test_common_semantic_stage_aliases_do_not_select_default_software():
    cases = {
        "format_conversion": ("data_conversion", []),
        "peak_detection": ("feature_detection", []),
        "redundant_feature_filtering": ("redundant_filtering", []),
        "isotope_annotation": ("isotope_analysis", []),
        "retention_time_alignment": ("peak_alignment", []),
        "imputation": ("missing_value_imputation", []),
        "batch_effect_correction": ("batch_correction", []),
        "molecular_networking": ("network_analysis", []),
        "pathway_analysis": ("pathway_analysis", []),
    }
    for source_stage, expected in cases.items():
        compiled = compile_semantic_plan({
            "goal": "demo",
            "steps": [{"step_number": 1, "stage": source_stage, "description": "", "tools": []}],
        })
        step = compiled["steps"][0]
        assert (step["stage"], step["tools"]) == expected
        assert any(row["status"] == "error" and "unresolved" in row["note"]
                   for row in validate_plan(compiled))


def test_method_names_emitted_as_stages_compile_to_statistical_analysis():
    for source_stage in ["PCA", "PLS-DA", "t-test", "FDR", "Pareto scaling"]:
        compiled = compile_semantic_plan({
            "goal": "demo",
            "steps": [{
                "step_number": 1,
                "stage": source_stage,
                "description": source_stage,
                "tools": [],
            }],
        })
        step = compiled["steps"][0]
        assert step["stage"] == "statistical_analysis"
        assert step["tools"] == []
        assert any(row["status"] == "error" and "unresolved" in row["note"]
                   for row in validate_plan(compiled))


def test_natural_language_enrichment_and_library_aliases_compile():
    cases = {
        "functional_enrichment": ("enrichment_analysis", []),
        "overrepresentation_analysis": ("enrichment_analysis", []),
        "library_search": ("library_matching", []),
        "structure_identification": ("unknown_identification", []),
    }
    for source_stage, expected in cases.items():
        compiled = compile_semantic_plan({
            "goal": "demo",
            "steps": [{"step_number": 1, "stage": source_stage, "description": "", "tools": []}],
        })
        step = compiled["steps"][0]
        assert (step["stage"], step["tools"]) == expected
        assert any(row["status"] == "error" and "unresolved" in row["note"]
                   for row in validate_plan(compiled))


def test_separate_registered_statistics_keep_calls_and_reject_result_as_matrix():
    plan = {
        "goal": "多方法统计分析",
        "steps": [
            {
                "step_number": 1,
                "stage": "statistical_analysis",
                "description": "PCA",
                "input_filename": "feature_table",
                "output_filename": "pca_results",
                "tools": ["statistics_unsupervised_pca", "statistics_supervised_pls_da"],
                "tool_parameters": {
                    "statistics_unsupervised_pca": {"view": "raw"},
                    "statistics_supervised_pls_da": {"parameters": {"contrast_id": "ab"}},
                },
            },
            {
                "step_number": 2,
                "stage": "statistical_analysis",
                "description": "PLS-DA 和 VIP",
                "input_filename": "pca_results",
                "output_filename": "statistics",
                "tools": ["statistics_supervised_pls_da"],
                "tool_parameters": {
                    "statistics_supervised_pls_da": {"parameters": {"contrast_id": "ab"}},
                },
            },
        ],
    }

    compiled = compile_semantic_plan(plan)
    report = validate_plan(compiled, data_profile={"stage": "table", "kinds": ["feature_table"]})

    # 两次独立注册调用不被合并（连续两个已注册统计步骤各自保留输入/输出/参数）。
    assert len(compiled["steps"]) == 2
    assert compiled["steps"][0]["stage"] == "statistical_analysis"
    assert compiled["steps"][0]["tools"] == [
        "statistics_unsupervised_pca", "statistics_supervised_pls_da",
    ]
    assert compiled["steps"][0]["mode"] == "comparison"
    assert compiled["steps"][0]["selected_output_tool"] is None
    assert compiled["steps"][0]["output_filename"] == "pca_results"
    assert compiled["steps"][0]["tool_parameters"] == {
        "statistics_unsupervised_pca": {"view": "raw"},
        "statistics_supervised_pls_da": {"parameters": {"contrast_id": "ab"}},
    }
    assert compiled["steps"][1]["tools"] == ["statistics_supervised_pls_da"]
    assert compiled["steps"][1]["input_filename"] == "pca_results"
    # 统计结果目录不是可再次输入的矩阵：必须报错而不是被当成 feature_table。
    assert any(item["status"] == "error" for item in report)


def test_unknown_statistical_tool_is_not_hidden_by_compilation():
    plan = {
        "goal": "统计分析",
        "steps": [{
            "step_number": 1,
            "stage": "statistical_analysis",
            "description": "统计分析",
            "input_filename": "feature_table",
            "output_filename": "statistics",
            "tools": ["statistics_supervised_pls_da", "not_a_moa_tool"],
        }],
    }

    compiled = compile_semantic_plan(plan)
    report = validate_plan(compiled, data_profile={"stage": "table", "kinds": ["feature_table"]})

    # 混合已注册与未知工具时整步都不应被合并/改写，未知工具保持可见。
    assert compiled["steps"][0]["tools"] == ["statistics_supervised_pls_da", "not_a_moa_tool"]
    assert any(item["status"] == "fallback" and item.get("original") == "not_a_moa_tool"
               for item in report)


def test_network_and_enrichment_branches_use_their_required_upstream_artifacts():
    plan = {
        "goal": "峰表统计、谱图网络和通路富集",
        "steps": [
            {
                "step_number": 1,
                "stage": "feature_detection",
                "tools": ["ms_preprocessing_xcms"],
                "input_filename": "mzml",
                "output_filename": "xcms_features",
                "tool_parameters": {"ms_preprocessing_xcms": {"extract_ms2": True}},
            },
            {
                "step_number": 3,
                "stage": "statistical_analysis",
                "tools": ["statistics_supervised_pls_da"],
                "input_filename": "xcms_features",
                "output_filename": "statistics",
                "tool_parameters": {
                    "statistics_supervised_pls_da": {"parameters": {"contrast_id": "ab"}},
                },
            },
            {
                "step_number": 4,
                "stage": "differential_feature_extraction",
                "tools": ["statistics_differential_selection"],
                "input_filename": ["xcms_features", "xcms_features"],
                "output_filename": "differential_features",
            },
            {
                "step_number": 5,
                "stage": "library_matching",
                "tools": ["identification_gnps"],
                "input_filename": "xcms_features",
                "output_filename": "gnps_annotations",
                "tool_parameters": {"identification_gnps": {"operation": "library_search"}},
            },
            {
                "step_number": 6,
                "stage": "network_analysis",
                "tools": ["identification_gnps"],
                # 谱库匹配产物（compound_annotation_directory）不是 FBMN 输入；
                # FBMN 两个端口是 MGF + 特征表，fixture 按真实契约声明。
                "input_filename": ["xcms_features", "xcms_features"],
                "output_filename": "network",
                "tool_parameters": {"identification_gnps": {"operation": "fbmn"}},
            },
            {
                "step_number": 7,
                "stage": "enrichment_analysis",
                "tools": ["pathway_enrichment_mummichog"],
                "input_filename": "network",
                "output_filename": "pathways",
            },
        ],
    }

    compiled = compile_semantic_plan(plan)
    network = compiled["steps"][4]
    enrichment = compiled["steps"][5]

    # 差异筛选：统计产物 + 真正产 MGF 的上游（特征提取开启 extract_ms2）。
    assert compiled["steps"][2]["input_filename"] == ["xcms_features", "xcms_features"]
    # 当前 catalog 没有独立的 network_analysis 入口：网络步骤仍是
    # identification_gnps 的 fbmn 路由（不声称存在另一个网络工具）。
    assert network["stage"] == "library_matching"
    assert network["tools"] == ["identification_gnps"]
    assert network["tool_parameters"]["identification_gnps"] == {"operation": "fbmn"}
    # 当前 XCMS 输出同时声明 MGF 与特征表，由同一输出引用供两个类型端口读取。
    assert network["input_filename"] == ["xcms_features", "xcms_features"]
    # 谱库匹配产物不是 FBMN 的 MGF/特征表端口，不得被沿用。
    assert "gnps_annotations" not in network["input_filename"]
    # 富集消费最近的统计产物，而不是网络目录（_DIFFERENTIAL_ENRICHMENT_TOOLS
    # 含当前 canonical pathway_enrichment_mummichog）。
    assert enrichment["input_filename"] == "differential_features"
    # 该图路由检查覆盖来源绑定；其余工具步骤由各自的契约测试验证。


def test_fbmn_two_port_contract_requires_mgf_and_feature_table():
    """FBMN 端口契约直接取自当前 catalog：MGF + 特征表，谱库匹配产物不能顶替。"""

    gnps_entry = next(entry for entry in _catalog()["tools"]
                      if entry.get("keyword") == "identification_gnps")
    fbmn_route = next(route for route in gnps_entry["dispatch"]["routes"]
                      if route["when"] == {"operation": "fbmn"})
    assert fbmn_route["backend_tool"] == "FBMN"
    assert fbmn_route["primary_input"]["artifact_type"] == "mgf_file"
    assert [item["artifact_type"] for item in fbmn_route["additional_inputs"]] == [
        "feature_table_csv"]
    assert gnps_entry["primary_output"]["artifact_type"] == "compound_annotation_directory"


def test_molnetenhancer_route_gets_network_and_annotation_branches():
    plan = {
        "goal": "增强分子网络注释",
        "steps": [
            {
                "step_number": 1,
                "stage": "feature_detection",
                "tools": ["ms_preprocessing_xcms"],
                "input_filename": "mzml",
                "output_filename": "features",
                "tool_parameters": {"ms_preprocessing_xcms": {"extract_ms2": True}},
            },
            {
                "step_number": 2,
                "stage": "statistical_analysis",
                "tools": ["statistics_supervised_pls_da"],
                "input_filename": "features",
                "output_filename": "statistics",
                "tool_parameters": {
                    "statistics_supervised_pls_da": {"parameters": {"contrast_id": "ab"}},
                },
            },
            {
                "step_number": 3,
                "stage": "differential_feature_extraction",
                "tools": ["statistics_differential_selection"],
                "input_filename": ["features", "features"],
                "output_filename": "differential_features",
            },
            {
                "step_number": 4,
                "stage": "library_matching",
                "tools": ["identification_gnps"],
                "input_filename": "features",
                "output_filename": "annotations",
                "tool_parameters": {"identification_gnps": {"operation": "library_search"}},
            },
            {
                "step_number": 5,
                "stage": "network_analysis",
                "tools": ["identification_gnps"],
                "input_filename": "features",
                "output_filename": "network",
                "tool_parameters": {"identification_gnps": {"operation": "fbmn"}},
            },
            {
                "step_number": 6,
                "stage": "network_analysis",
                "tools": ["identification_gnps"],
                "input_filename": "annotations",
                "output_filename": "enhanced",
                "tool_parameters": {
                    "identification_gnps": {"operation": "annotation_propagation"},
                },
            },
        ],
    }

    compiled = compile_semantic_plan(plan)
    # FBMN 步骤按 catalog 契约绑定 MGF + 特征表（同一 xcms 生产者可同时给出两者）。
    assert compiled["steps"][4]["tool_parameters"]["identification_gnps"] == {"operation": "fbmn"}
    assert compiled["steps"][4]["input_filename"] == ["features", "features"]
    enhancer = compiled["steps"][5]

    # 当前 catalog 没有 network_analysis 入口，也没有独立的 MolNetEnhancer 工具：
    # 唯一的 annotation_propagation 路由只能经 library_matching 的
    # identification_gnps 调用。而不是保留 network_analysis 名字却声称执行网络工具。
    assert enhancer["stage"] == "library_matching"
    assert enhancer["tools"] == ["identification_gnps"]
    assert enhancer["tool_parameters"]["identification_gnps"]["operation"] == (
        "annotation_propagation")
    # 编译器本身不会替它补网络边/节点端口（不臆造网络产物）。
    assert enhancer["input_filename"] == "annotations"
    report = validate_plan(compiled, data_profile={"stage": "converted", "kinds": ["mzml"]})
    # 端口不足时必须失败封闭，而不是被当成可执行的增强网络。
    assert any(item["status"] == "error" and item["tool"] == "identification_gnps"
               for item in report), report


def test_annotation_propagation_consumes_network_and_annotation_branches():
    """annotation_propagation 的真实契约：边表 + 节点表 + 注释表三个输入。"""

    plan = {
        "goal": "增强分子网络注释",
        "steps": [
            {
                "step_number": 1,
                "stage": "feature_detection",
                "tools": ["ms_preprocessing_xcms"],
                "input_filename": "mzml",
                "output_filename": "features",
                "tool_parameters": {"ms_preprocessing_xcms": {"extract_ms2": True}},
            },
            {
                "step_number": 2,
                "stage": "library_matching",
                "tools": ["identification_gnps"],
                "input_filename": "features",
                "output_filename": "annotations",
                "tool_parameters": {"identification_gnps": {"operation": "library_search"}},
            },
            {
                "step_number": 3,
                "stage": "network_analysis",
                "tools": ["identification_gnps"],
                "input_filename": "features",
                "output_filename": "network",
                "tool_parameters": {"identification_gnps": {"operation": "fbmn"}},
            },
            {
                "step_number": 4,
                "stage": "library_matching",
                "tools": ["identification_gnps"],
                "input_filename": ["network", "network", "annotations"],
                "output_filename": "enhanced",
                "tool_parameters": {
                    "identification_gnps": {"operation": "annotation_propagation"},
                },
            },
        ],
    }

    compiled = compile_semantic_plan(plan)
    propagation = compiled["steps"][3]

    # 工具真实阶段是 library_matching；计划里 network_analysis 的写法会被纠正。
    assert propagation["stage"] == "library_matching"
    assert propagation["tool_parameters"]["identification_gnps"] == {
        "operation": "annotation_propagation"}
    # 编译器保留计划声明的三端口形态（network 节点/边 + 注释表）；不增删端口。
    assert propagation["input_filename"] == ["network", "network", "annotations"]
    # 封装校验按真实路由契约判定输入类型：若它把注释表当 network_edges_csv
    # 拒绝，也必须以 identification_gnps 的显式错误失败封闭，而不是静默通过。
    wrapped = validate_plan(compiled, data_profile={"stage": "converted", "kinds": ["mzml"]})
    wrapped_errors = [item for item in wrapped if item["status"] != "ok"]
    assert all(item["tool"] == "identification_gnps" for item in wrapped_errors), wrapped_errors

    # 三端口缺一不可：只给注释表时编译不补网络端口，由校验失败封闭。
    under_bound = copy.deepcopy(plan["steps"][3])
    under_bound["input_filename"] = "annotations"
    under_plan = compile_semantic_plan({"goal": "demo", "steps": [plan["steps"][2], under_bound]})
    report = validate_plan(under_plan, data_profile={"stage": "converted", "kinds": ["mzml"]})
    assert any(
        item["status"] == "error"
        and item["tool"] == "identification_gnps"
        and item.get("original") == ["annotations"]
        for item in report
    ), report


def test_fbmn_uses_differential_spectra_before_library_match_output():
    plan = {
        "goal": "差异特征分子网络",
        "steps": [
            {
                "step_number": 1,
                "stage": "feature_detection",
                "tools": ["ms_preprocessing_xcms"],
                "input_filename": "mzml",
                "output_filename": "features",
                "tool_parameters": {"ms_preprocessing_xcms": {"extract_ms2": True}},
            },
            {
                "step_number": 2,
                "stage": "statistical_analysis",
                "tools": ["statistics_supervised_pls_da"],
                "output_filename": "statistics",
                "tool_parameters": {
                    "statistics_supervised_pls_da": {"parameters": {"contrast_id": "ab"}},
                },
            },
            {
                "step_number": 3,
                "stage": "differential_feature_extraction",
                "tools": ["statistics_differential_selection"],
                "output_filename": "differential_features",
                "input_filename": ["statistics", "features"],
            },
            {
                "step_number": 4,
                "stage": "library_matching",
                "tools": ["identification_gnps"],
                "output_filename": "library_matches",
                "input_filename": "features",
                "tool_parameters": {"identification_gnps": {"operation": "library_search"}},
            },
            {
                "step_number": 5,
                "stage": "network_analysis",
                "tools": ["identification_gnps"],
                "input_filename": "library_matches",
                "output_filename": "network",
                "tool_parameters": {"identification_gnps": {"operation": "fbmn"}},
            },
        ],
    }

    compiled = compile_semantic_plan(plan)
    network = compiled["steps"][4]

    # 计划写的 library_matches 是谱库匹配产物（compound_annotation_directory），
    # 不是 FBMN 的谱图/矩阵端口；编译器按产物类型确定性重绑到满足契约的上游。
    library_entry = next(entry for entry in _catalog()["tools"]
                         if entry.get("keyword") == "identification_gnps")
    assert library_entry["primary_output"]["artifact_type"] == "compound_annotation_directory"
    assert network["tool_parameters"]["identification_gnps"] == {"operation": "fbmn"}
    # FBMN 的两个端口分别读取 XCMS 输出中的谱图与矩阵。
    assert network["input_filename"] == ["features", "features"]
    assert "library_matches" not in network["input_filename"]


def test_random_forest_is_not_turned_into_a_supported_statistical_tool():
    plan = {
        "goal": "随机森林分类",
        "steps": [{
            "step_number": 2,
            "stage": "machine_learning",
            "description": "Use random forest for feature importance",
            "input_filename": "feature_table",
            "output_filename": "rf_results",
            "tools": ["randomForest"],
        }],
    }

    compiled = compile_semantic_plan(plan)
    # machine_learning 归到 statistical_analysis；旧随机森林别名当前仍被解析为
    # "DeepLearning-based"，但该名字既不在 catalog 也不在 MCP 注册表。
    assert compiled["steps"][0]["stage"] == "statistical_analysis"
    assert compiled["steps"][0]["tools"] == ["DeepLearning-based"]
    assert not any(
        "DeepLearning-based" in {entry.get("keyword"), *(entry.get("mcp_tools") or [])}
        for entry in _catalog()["tools"]
    )
    assert "DeepLearning-based" not in validate_catalog_runtime()
    mcp_plan = to_mcp_plan(compiled)
    assert mcp_plan["steps"][0]["tools"] == ["DeepLearning-based"]
    report = validate_mcp_plan(mcp_plan)
    # MCP 计划必须失败封闭，而不是静默产出一个"可用"的随机森林调用。
    assert report
    assert any(item["status"] == "error" and item["tool"] == "DeepLearning-based"
               for item in report)
    assert any("合法工具" in item["note"] for item in report)
    # 计划语义校验同样把它报成未匹配工具（fallback），而不是可用工具。
    semantic = validate_plan(compiled)
    assert any(item["status"] == "fallback"
               and item.get("original") == "DeepLearning-based" for item in semantic)


def test_missforest_is_not_alias_for_the_generic_imputation_frontdoor():
    compiled = compile_semantic_plan({
        "goal": "填补缺失值",
        "steps": [{
            "step_number": 1,
            "stage": "missing_value_imputation",
            "description": "MissForest imputation",
            "tools": ["MissForest"],
        }],
    })
    mcp_plan = to_mcp_plan(compiled)

    assert mcp_plan["steps"][0]["stage"] == "missing_value_imputation"
    # 不存在 missing_value_imputation_missforest，也不得被替换为 kNN 配方。
    assert mcp_plan["steps"][0]["tools"] == ["MissForest"]
    report = validate_mcp_plan(mcp_plan)
    assert any(item["tool"] == "MissForest" and item["status"] == "error"
               for item in report)


def test_mcp_plan_rejects_wrong_stage_and_unknown_parameters():
    # canonical PLS-DA 入口：从当前 catalog 的 statistical_analysis 中取。
    pls_da = "statistics_supervised_pls_da"
    assert pls_da in _mcp_tools("statistical_analysis")
    ghost = _unknown_parameter(pls_da)
    assert ghost not in validate_catalog_runtime()[pls_da]["params"]

    plan = {
        "goal": "invalid",
        "steps": [{
            "step_number": 1,
            "stage": "missing_value_imputation",
            "description": "invalid",
            "tools": [pls_da],
            # 顶层 ghost 参数：与现行工具签名不符，必须被明确拒绝。
            "tool_parameters": {pls_da: {ghost: 1}},
        }],
    }

    report = validate_mcp_plan(plan)

    # 当前行为更严格：错放阶段的工具既报"未在运行时注册的 MCP 工具"（该阶段合法工具
    # 不含它，即 wrong-stage/unknown tool），也照常校验其参数并报未注册参数；
    # 两条错误必须同时出现，不能因为工具放错阶段就跳过参数检查。
    assert any("合法工具" in item["note"] for item in report), report
    wrong_stage = [item for item in report
                   if item["tool"] == pls_da and "合法工具" in item["note"]]
    assert wrong_stage, report
    misplaced_ghost = [
        item for item in report
        if item["tool"] == pls_da and f"包含未注册参数: ['{ghost}']" in item["note"]
    ]
    assert misplaced_ghost, f"validate_mcp_plan 在错误阶段未报告 ghost 参数: {report}"

    plan["steps"][0]["stage"] = "statistical_analysis"
    report = validate_mcp_plan(plan)
    # 阶段正确时只剩参数错误，不再有"合法工具"错误。
    assert not any("合法工具" in item["note"] for item in report), report
    ghost_errors = [item for item in report
                    if item["tool"] == pls_da and f"包含未注册参数: ['{ghost}']" in item["note"]]
    assert ghost_errors, f"validate_mcp_plan 未报告 ghost 参数: {report}"


def test_runtime_catalog_matches_registered_mcp_tools():
    registry = validate_catalog_runtime()
    assert "statistics_supervised_pls_da" in registry
    # 现行关键入口都以 canonical MCP 名注册在运行时。
    for name in ("statistics_differential_selection", "identification_gnps",
                 "pathway_enrichment_mummichog", "ms_preprocessing_xcms"):
        assert name in registry
    # 旧入口不得残留在运行时的 canonical 名字空间里。
    for legacy in ("statistical_analysis_dl", "extract_differential_features",
                   "missing_value_imputation_missforest"):
        assert legacy not in registry


def test_differential_extraction_uses_statistics_and_xcms_outputs():
    plan = {
        "goal": "differential MS2",
        "steps": [
            {"step_number": 1, "stage": "feature_detection",
             "tools": ["ms_preprocessing_xcms"],
             "input_filename": "mzml", "output_filename": "features"},
            {"step_number": 2, "stage": "statistical_analysis",
             "tools": ["statistics_supervised_pls_da"],
             "input_filename": "features", "output_filename": "stats"},
            {"step_number": 3, "stage": "differential_feature_extraction",
             "tools": ["statistics_differential_selection"],
             "input_filename": ["features", "metadata.csv"], "output_filename": "diff"},
        ],
    }

    compiled = compile_semantic_plan(plan)
    selection = compiled["steps"][2]

    assert selection["tools"] == ["statistics_differential_selection"]
    # 当前差异筛选消费矩阵与 metadata；有统计和 MGF 上游也必须保留这两个输入。
    assert selection["input_filename"] == ["features", "metadata.csv"]


def test_explicit_statistical_software_preserves_method_intent_and_preflight():
    plan = _method_level_plan()
    # 只选当前 canonical 监督统计入口；退休的 pareto_scaling 不再作为工具。
    plan["steps"][0]["tools"] = ["statistics_supervised_pls_da"]
    plan["steps"][0]["tool_parameters"] = {
        "statistics_supervised_pls_da": {"parameters": {"contrast_id": "tea_all"}},
    }
    # 描述仍保留 Pareto scaling / Welch t-test / BH-FDR 的方法意图。
    descriptions = " ".join(step["description"] for step in plan["steps"])
    assert "Pareto" in descriptions
    assert "t-test" in descriptions and "FDR" in descriptions
    assert not any(
        "pareto_scaling" in {entry.get("keyword"), *(entry.get("aliases") or []),
                             *(entry.get("mcp_tools") or [])}
        for entry in _catalog()["tools"]
    )
    compiled = compile_semantic_plan(plan)
    stat_step = compiled["steps"][0]

    # 显式选择的已注册统计工具独占该步，方法名不再作为可执行工具。
    assert stat_step["tools"] == ["statistics_supervised_pls_da"]
    values = stat_step["tool_parameters"]["statistics_supervised_pls_da"]
    nested = values["parameters"]
    # 显式 contrast_id 必须原样保留；方法级描述（Welch t-test + BH-FDR）会被
    # 编译为 test_method/use_fdr 推断字段，这是当前契约的一部分。
    assert nested["contrast_id"] == "tea_all"
    test_method = values["test_method"] if "test_method" in values else nested["test_method"]
    assert test_method == "welch_t"
    assert (values["use_fdr"] if "use_fdr" in values else nested["use_fdr"]) is True
    # 不存在的方法/容量参数不得被注入（PCA 名字只属于未注册后端）。
    for key in ("ncomp_pca", "ncomp_plsda", "model_type", "ratio_pairs"):
        assert key not in values and key not in nested

    # 预检可能仍会对不完整的必需输入报真实错误（metadata 端口未声明）；这属于
    # 输入契约失败，不是对 canonical 工具/推导参数的拒绝。这里不假定具体错误集合，
    # 但任何失败都必须指名当前 canonical 工具，且不得来自已被移除的 pareto_scaling。
    report = validate_plan(
        compiled, data_profile={"stage": "table", "kinds": ["feature_table"]})
    failures = [item for item in report
                if item["status"] != "ok" and item.get("step") == stat_step["step_number"]]
    assert all(item["tool"] == "statistics_supervised_pls_da" for item in failures), failures
    assert any(item["tool"] == "statistics_supervised_pls_da" for item in failures)

    execution = to_mcp_plan(compiled)
    assert execution["steps"][0]["tools"] == ["statistics_supervised_pls_da"]
    assert execution["steps"][0]["tool_parameters"] == {
        "statistics_supervised_pls_da": values,
    }
    # MCP 层参数签名校验必须通过（ghost/retired 参数不存在）。
    mcp_errors = validate_mcp_plan(execution)
    assert not any(item.get("step") == stat_step["step_number"]
                   for item in mcp_errors), mcp_errors
    # 统计工具不得被暗中插入缺失值填补步骤。
    assert not any(step["stage"] == "missing_value_imputation"
                   for step in execution["steps"])


@pytest.mark.parametrize("tool", ["statistics_supervised_pls_da", "statistics_supervised_opls_da"])
def test_method_prose_preserves_explicit_nested_statistics_parameters(tool):
    values = {"parameters": {"contrast_id": "A_vs_B", "test_method": "mannwhitney_u",
                             "use_fdr": False, "pred_components": 1}}
    plan = {"steps": [{"step_number": 1, "stage": "statistical_analysis",
                       "description": "Welch t-test and BH-FDR; PLS-DA scores",
                       "tools": [tool], "input_filename": "matrix", "output_filename": "stats",
                       "tool_parameters": {tool: copy.deepcopy(values)}}]}
    before = copy.deepcopy(plan)
    compiled = compile_semantic_plan(plan)
    assert compiled["steps"][0]["tool_parameters"][tool] == values
    assert to_mcp_plan(compiled)["steps"][0]["tool_parameters"][tool] == values
    assert compile_semantic_plan(compiled) == compiled
    assert plan == before


def test_ora_dispatch_preserves_selected_annotation_input():
    plan = {"steps": [
        _mcp_step(1, "statistical_analysis", "statistics_supervised_pls_da",
                  input_filename="matrix", output_filename="statistics"),
        _mcp_step(2, "library_matching", "identification_gnps",
                  input_filename="spectra", output_filename="annotations",
                  tool_parameters={"identification_gnps": {"operation": "library_search"}}),
        _mcp_step(3, "enrichment_analysis", "pathway_enrichment_ora",
                  input_filename="annotations", output_filename="pathways",
                  tool_parameters={"pathway_enrichment_ora": {
                      "backend": "clusterprofiler", "database": "kegg"}}),
    ]}
    before = copy.deepcopy(plan)
    compiled = compile_semantic_plan(plan)
    assert compiled["steps"][2]["input_filename"] == "annotations"
    assert to_mcp_plan(compiled)["steps"][2]["input_filename"] == "annotations"
    assert compile_semantic_plan(compiled) == compiled
    assert plan == before


def test_enrichment_repair_does_not_select_background_without_required_fields():
    plan = {"steps": [
        _mcp_step(1, "statistical_analysis", "statistics_supervised_pls_da",
                  input_filename="matrix", output_filename="incomplete_statistics"),
        _mcp_step(2, "library_matching", "identification_gnps",
                  input_filename="spectra", output_filename="network",
                  tool_parameters={"identification_gnps": {"operation": "classical_network"}}),
        _mcp_step(3, "enrichment_analysis", "pathway_enrichment_mummichog",
                  input_filename="network", output_filename="enrichment"),
    ]}
    # A may report the wrong branch, but cannot silently select a producer that
    # does not promise the full p-value background required by mummichog.
    compiled = compile_semantic_plan(plan)
    assert compiled["steps"][2]["input_filename"] == "network"
    errors = validate_plan(compiled)
    assert any(row.get("step") == 3 and row.get("status") == "error"
               and row.get("type") == "input_contract" for row in errors), errors


@pytest.mark.parametrize("tool,values", [
    ("statistics_univariate_two_group", {"test_method": "mannwhitney_u"}),
    ("statistics_univariate_multi_group", {"test_method": "kruskal_wallis"}),
])
def test_matrix_statistical_tools_keep_registered_top_level_parameters(tool, values):
    plan = {"steps": [_mcp_step(1, "statistical_analysis", tool,
                               tool_parameters={tool: values})]}
    compiled = compile_semantic_plan(plan)
    assert compiled["steps"][0]["tool_parameters"][tool] == values
    assert to_mcp_plan(compiled)["steps"][0]["tool_parameters"][tool] == values
    assert compile_semantic_plan(compiled) == compiled


def test_two_group_method_prose_uses_its_registered_fdr_contract():
    tool = "statistics_univariate_two_group"
    plan = {"steps": [_mcp_step(1, "statistical_analysis", tool,
                               description="Mann-Whitney with Benjamini-Hochberg FDR") ]}
    compiled = compile_semantic_plan(plan)
    values = compiled["steps"][0]["tool_parameters"][tool]
    assert values == {"test_method": "mannwhitney_u"}
    assert validate_catalog_runtime()[tool]["defaults"]["fdr_method"] == "fdr_bh"
    assert to_mcp_plan(compiled)["steps"][0]["tool_parameters"][tool] == values


def test_conflicting_explicit_flat_and_nested_parameters_are_rejected():
    tool = "statistics_supervised_pls_da"
    values = {"use_fdr": True, "parameters": {"use_fdr": False}}
    plan = {"steps": [_mcp_step(1, "statistical_analysis", tool,
                               tool_parameters={tool: values})]}
    before = copy.deepcopy(plan)
    compiled = compile_semantic_plan(plan)
    # Keep both conflicting explicit choices visible for rejection and repair.
    assert compiled["steps"][0]["tool_parameters"][tool] == values
    with pytest.raises(UnsupportedToolParameterError, match="use_fdr"):
        to_mcp_plan(compiled)
    assert any(row.get("status") == "error" and "use_fdr" in row.get("note", "")
               for row in validate_mcp_plan(compiled))
    assert plan == before


@pytest.mark.parametrize("operation,inputs", [
    ("fbmn", ["external_spectra.mgf", "external_features.csv"]),
    ("classical_network", "external_spectra.mgf"),
])
def test_network_repair_preserves_explicit_external_inputs(operation, inputs):
    tool = "identification_gnps"
    plan = {"steps": [
        _mcp_step(1, "feature_detection", "ms_preprocessing_xcms",
                  input_filename="mzml", output_filename="features",
                  tool_parameters={"ms_preprocessing_xcms": {"parameters": {"extract_ms2": True}}}),
        _mcp_step(2, "library_matching", tool, input_filename=inputs,
                  output_filename="network", tool_parameters={tool: {"operation": operation}}),
    ]}
    compiled = compile_semantic_plan(plan)
    assert compiled["steps"][1]["input_filename"] == inputs
    assert compile_semantic_plan(compiled) == compiled


def test_classical_network_preserves_selected_mgf_producer():
    producer = "ms_preprocessing_xcms"
    network = "identification_gnps"
    plan = {"steps": [
        _mcp_step(number, "feature_detection", producer, input_filename="mzml",
                  output_filename=output,
                  tool_parameters={producer: {"parameters": {"extract_ms2": True}}})
        for number, output in [(1, "selected_spectra"), (2, "other_spectra")]
    ] + [_mcp_step(3, "library_matching", network, input_filename="selected_spectra",
                  output_filename="network",
                  tool_parameters={network: {"operation": "classical_network"}})]}
    compiled = compile_semantic_plan(plan)
    assert compiled["steps"][2]["input_filename"] == "selected_spectra"
