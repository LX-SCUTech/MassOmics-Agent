import pytest

from agent_b.preflight import prepare_execution_plan
from plan.validate_tools import (
    compile_semantic_plan,
    to_mcp_plan,
    validate_catalog_runtime,
    validate_mcp_plan,
    validate_plan,
)


def test_single_tool_group_comparison_compiles_as_one_sequential_call():
    source = {"goal": "比较五个茶叶等级", "steps": [{
        "step_number": 1, "stage": "statistical_analysis", "tools": ["mixOmics"],
        "mode": "comparison", "description": "PLS-DA比较五组", "input_filename": "features",
        "output_filename": "stats", "tool_parameters": {"mixOmics": {"ncomp_plsda": 2}},
    }]}
    compiled = compile_semantic_plan(source)
    assert compiled["steps"][0]["mode"] == "sequential"
    assert compiled["steps"][0]["tool_parameters"]["mixOmics"]["ncomp_plsda"] == 2
    assert source["steps"][0]["mode"] == "comparison"
    assert validate_mcp_plan(to_mcp_plan(compiled)) == []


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
    compiled = compile_semantic_plan(_method_level_plan())

    assert [(step["stage"], step["tools"]) for step in compiled["steps"]] == [
        ("statistical_analysis", []),
        ("enrichment_analysis", ["mummichog"]),
    ]
    assert compiled["steps"][0]["tool_parameters"] == {}
    assert compiled["steps"][1]["input_filename"] == "differential_features"
    assert compiled["visualizations"][0]["source_step"] == 1
    assert compiled["plot_specs"][0]["source_step"] == 1


def test_method_only_plan_remains_unresolved_and_preflight_rejects_it():
    compiled = compile_semantic_plan(_method_level_plan())
    report = validate_plan(compiled, data_profile={"stage": "table", "kinds": ["feature_table"]})
    assert any(item["status"] == "error" and "unresolved" in item["note"] for item in report)

    with pytest.raises(ValueError, match="must define stage and tools"):
        prepare_execution_plan(compiled)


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


def test_annotation_method_alias_does_not_implicitly_select_cosine():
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
    assert compiled["steps"][0]["tools"] == ["ms_annotation"]
    assert any(item["status"] == "fallback" for item in validate_plan(compiled))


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
    assert compiled["steps"][0]["tools"] == ["metabolite_annotation"]
    assert any(row["status"] == "fallback" for row in validate_plan(compiled))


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


def test_registered_but_unsupported_annotation_tool_remains_visible():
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
    assert report[0]["status"] == "fallback"
    assert "当前不支持" in report[0]["note"]


def test_internal_execution_names_are_normalized_to_catalog_keywords():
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

    assert [step["tools"] for step in compiled["steps"]] == [["XCMS-Centwave"], ["mixOmics"]]
    assert all(item["status"] == "ok" for item in validate_plan(compiled))


def test_annotation_requires_spectra_while_enrichment_can_consume_statistics():
    plan = {
        "goal": "统计后进行质谱注释",
        "steps": [
            {
                "step_number": 1,
                "stage": "statistical_analysis",
                "description": "统计差异特征",
                "tools": ["mixOmics"],
                "input_filename": "feature_table",
                "output_filename": "statistics",
            },
            {
                "step_number": 2,
                "stage": "ms_annotation",
                "description": "MS/MS library annotation with explicitly selected Cosine",
                "tools": ["Cosine"],
                "input_filename": "statistics",
                "output_filename": "annotation",
            },
            {
                "step_number": 3,
                "stage": "pathway_enrichment",
                "description": "mummichog pathway enrichment",
                "tools": ["mummichog"],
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
    assert len(errors) == 1
    assert errors[0]["tool"] == "Cosine"
    assert "spectra_directory" in errors[0]["note"]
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
                "tools": ["mixOmics", "scikit-learn"],
            },
            {
                "step_number": 2,
                "stage": "statistical_analysis",
                "description": "PLS-DA 和 VIP",
                "input_filename": "pca_results",
                "output_filename": "statistics",
                "tools": ["scikit-learn"],
            },
        ],
    }

    compiled = compile_semantic_plan(plan)
    report = validate_plan(compiled, data_profile={"stage": "table", "kinds": ["feature_table"]})

    assert len(compiled["steps"]) == 2
    assert compiled["steps"][0]["stage"] == "statistical_analysis"
    assert compiled["steps"][0]["tools"] == ["mixOmics", "scikit-learn"]
    assert compiled["steps"][0]["mode"] == "comparison"
    assert compiled["steps"][0]["selected_output_tool"] is None
    assert compiled["steps"][0]["output_filename"] == "pca_results"
    assert compiled["steps"][1]["tools"] == ["scikit-learn"]
    assert compiled["steps"][1]["input_filename"] == "pca_results"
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
            "tools": ["mixOmics", "not_a_moa_tool"],
        }],
    }

    compiled = compile_semantic_plan(plan)
    report = validate_plan(compiled, data_profile={"stage": "table", "kinds": ["feature_table"]})

    assert compiled["steps"][0]["tools"] == ["mixOmics", "not_a_moa_tool"]
    assert any(item["status"] == "fallback" for item in report)


def test_network_and_enrichment_branches_use_their_required_upstream_artifacts():
    plan = {
        "goal": "峰表统计、谱图网络和通路富集",
        "steps": [
            {
                "step_number": 1,
                "stage": "feature_detection",
                    "tools": ["XCMS-Centwave"],
                    "input_filename": "mzml",
                    "output_filename": "xcms_features",
                    "tool_parameters": {"data_preprocessing_xcms": {"extract_ms2": True}},
            },
            {
                "step_number": 2,
                "stage": "missing_value_imputation",
                "tools": ["kNN"],
                "input_filename": "xcms_features",
                "output_filename": "imputed_features",
            },
            {
                "step_number": 3,
                "stage": "statistical_analysis",
                "tools": ["mixOmics"],
                "input_filename": "imputed_features",
                "output_filename": "statistics",
            },
            {
                "step_number": 4,
                "stage": "differential_feature_extraction",
                "tools": ["extract_differential_features"],
                "input_filename": ["statistics", "xcms_features"],
                "output_filename": "differential_features",
            },
            {
                "step_number": 5,
                "stage": "library_matching",
                "tools": ["Cosine"],
                "input_filename": "xcms_features",
                "output_filename": "library_matches",
            },
            {
                "step_number": 6,
                "stage": "network_analysis",
                "tools": ["FBMN"],
                "input_filename": "library_matches",
                "output_filename": "network",
            },
            {
                "step_number": 7,
                "stage": "enrichment_analysis",
                "tools": ["mummichog"],
                "input_filename": "network",
                "output_filename": "pathways",
            },
        ],
    }

    compiled = compile_semantic_plan(plan)
    network = compiled["steps"][5]
    enrichment = compiled["steps"][6]

    assert network["input_filename"] == ["differential_features", "imputed_features"]
    assert enrichment["input_filename"] == "statistics"
    report = validate_plan(compiled, data_profile={"stage": "converted", "kinds": ["mzml"]})
    assert all(item["status"] == "ok" for item in report)


def test_molnetenhancer_gets_network_and_annotation_branches():
    plan = {
        "goal": "增强分子网络注释",
        "steps": [
            {
                "step_number": 1,
                "stage": "feature_detection",
                    "tools": ["XCMS-Centwave"],
                    "input_filename": "mzml",
                    "output_filename": "features",
                    "tool_parameters": {"data_preprocessing_xcms": {"extract_ms2": True}},
            },
            {
                "step_number": 2,
                "stage": "statistical_analysis",
                "tools": ["mixOmics"],
                "input_filename": "features",
                "output_filename": "statistics",
            },
            {
                "step_number": 3,
                "stage": "differential_feature_extraction",
                "tools": ["extract_differential_features"],
                "input_filename": ["statistics", "features"],
                "output_filename": "differential_features",
            },
            {
                "step_number": 4,
                "stage": "library_matching",
                "tools": ["Cosine"],
                "input_filename": "features",
                "output_filename": "annotations",
            },
            {
                "step_number": 5,
                "stage": "network_analysis",
                "tools": ["FBMN"],
                "input_filename": "features",
                "output_filename": "network",
            },
            {
                "step_number": 6,
                "stage": "network_analysis",
                "tools": ["MolNetEnhancer"],
                "input_filename": "annotations",
                "output_filename": "enhanced",
            },
        ],
    }

    compiled = compile_semantic_plan(plan)
    enhancer = compiled["steps"][5]
    assert enhancer["input_filename"] == ["network", "network", "annotations"]
    report = validate_plan(compiled, data_profile={"stage": "converted", "kinds": ["mzml"]})
    assert all(item["status"] == "ok" for item in report)


def test_fbmn_uses_differential_spectra_before_library_match_output():
    plan = {
        "goal": "差异特征分子网络",
        "steps": [
            {
                "step_number": 1,
                "stage": "statistical_analysis",
                "tools": ["mixOmics"],
                "output_filename": "statistics",
            },
            {
                "step_number": 2,
                "stage": "missing_value_imputation",
                "tools": ["kNN"],
                "input_filename": "features",
                "output_filename": "imputed_features",
            },
            {
                "step_number": 3,
                "stage": "differential_feature_extraction",
                "tools": ["extract_differential_features"],
                "output_filename": "differential_features",
            },
            {
                "step_number": 4,
                "stage": "library_matching",
                "tools": ["Cosine"],
                "output_filename": "library_matches",
            },
            {
                "step_number": 5,
                "stage": "network_analysis",
                "tools": ["FBMN"],
                "input_filename": "library_matches",
                "output_filename": "network",
            },
        ],
    }

    compiled = compile_semantic_plan(plan)

    assert compiled["steps"][4]["input_filename"] == [
        "differential_features",
        "imputed_features",
    ]


def test_machine_learning_random_forest_compiles_to_registered_mcp_tool():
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
    assert compiled["steps"][0]["stage"] == "statistical_analysis"
    assert compiled["steps"][0]["tools"] == ["DeepLearning-based"]
    mcp_plan = to_mcp_plan(compiled)
    assert mcp_plan["steps"][0]["tools"] == ["statistical_analysis_dl"]
    assert mcp_plan["steps"][0]["tool_parameters"] == {
        "statistical_analysis_dl": {"model_type": "rf"}
    }
    assert validate_mcp_plan(mcp_plan) == []


def test_missforest_remains_a_missing_value_imputation_tool():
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
    assert mcp_plan["steps"][0]["tools"] == ["missing_value_imputation_missforest"]


def test_mcp_plan_rejects_wrong_stage_and_unknown_parameters():
    plan = {
        "goal": "invalid",
        "steps": [{
            "step_number": 1,
            "stage": "missing_value_imputation",
            "description": "invalid",
            "tools": ["statistical_analysis_dl"],
            "tool_parameters": {"statistical_analysis_dl": {"ghost": 1}},
        }],
    }

    report = validate_mcp_plan(plan)

    assert any("合法工具" in item["note"] for item in report)

    plan["steps"][0]["stage"] = "statistical_analysis"
    report = validate_mcp_plan(plan)
    assert any("未注册参数" in item["note"] for item in report)


def test_runtime_catalog_matches_registered_mcp_tools():
    registry = validate_catalog_runtime()
    assert "statistical_analysis_dl" in registry


def test_differential_extraction_uses_statistics_and_xcms_outputs():
    plan = {
        "goal": "differential MS2",
        "steps": [
            {"step_number": 1, "stage": "feature_detection", "tools": ["XCMS-Centwave"],
             "input_filename": "mzml", "output_filename": "features"},
            {"step_number": 2, "stage": "statistical_analysis", "tools": ["mixOmics"],
             "input_filename": "features", "output_filename": "stats"},
            {"step_number": 3, "stage": "differential_feature_extraction",
             "tools": ["extract_differential_features"],
             "input_filename": ["stats", "filtered_matrix"], "output_filename": "diff"},
        ],
    }

    compiled = compile_semantic_plan(plan)

    assert compiled["steps"][2]["input_filename"] == ["stats", "features"]


def test_explicit_statistical_software_preserves_method_intent_and_preflight():
    plan = _method_level_plan()
    plan["steps"][0]["tools"] = ["mixOmics", "pareto_scaling"]
    compiled = compile_semantic_plan(plan)
    assert compiled["steps"][0]["tools"] == ["mixOmics"]
    assert compiled["steps"][0]["tool_parameters"]["mixOmics"] == {
        "use_fdr": True, "ncomp_pca": 5, "ncomp_plsda": 2,
    }
    assert all(row["status"] == "ok" for row in validate_plan(
        compiled, data_profile={"stage": "table", "kinds": ["feature_table"]}))
    execution, changes = prepare_execution_plan(compiled)
    assert execution["steps"][0]["tools"] == ["mixOmics"]
    assert not any(step["stage"] == "missing_value_imputation" for step in execution["steps"])
    assert any(change["type"] == "defer_boundary_check" for change in changes)
