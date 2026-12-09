from plan.schema import PlanDocument, PlanStep
from plan.validate_tools import compile_semantic_plan, validate_mcp_plan, validate_plan


def _step(number, stage, tools, *, mode="sequential", module="", phase=""):
    return {
        "step_number": number,
        "stage": stage,
        "module": module,
        "phase": phase,
        "description": f"{stage} work",
        "tools": list(tools),
        "input_filename": "input",
        "output_filename": f"output_{number}",
        "mode": mode,
        "tool_parameters": {},
    }


def _selection_errors(plan):
    return [item for item in validate_plan(plan) if item.get("type") == "module_selection"]


def test_plan_step_keeps_module_separate_from_execution_phase():
    step = PlanStep(
        step_number=1,
        stage="statistical_analysis",
        module="03_statistics",
        phase="exploration",
        description="PCA",
        tools=["statistics_unsupervised_pca"],
    )

    assert step.module == "03_statistics"
    assert step.phase == "exploration"


def test_legacy_stage_is_normalized_with_source_and_module_recorded():
    compiled = compile_semantic_plan({
        "goal": "g",
        "steps": [_step(1, "Stage 1: Peak Detection", ["ms_preprocessing_xcms"])],
    })
    step = compiled["steps"][0]

    assert step["stage"] == "feature_detection"
    assert step["module"] == "01_ms_preprocessing"
    assert any("Stage 1: Peak Detection" in row and "feature_detection" in row
               for row in compiled["method_trace"]["selection_basis"])


def test_feature_detection_comparison_requires_one_tool():
    errors = _selection_errors({
        "goal": "g", "tool_selection_version": 1,
        "steps": [_step(1, "feature_detection", ["ms_preprocessing_xcms", "ms_preprocessing_mzmine"],
                        mode="comparison")],
    })

    assert len(errors) == 1
    assert "最多选择一个" in errors[0]["note"]


def test_retired_tools_are_rejected_without_becoming_current_methods():
    for stage, tool in [("feature_detection", "XCMS-Centwave"),
                        ("feature_detection", "data_preprocessing_xcms"),
                        ("library_matching", "library_match_cosine")]:
        plan = {"goal": "g", "steps": [_step(1, stage, [tool])]}
        compiled = compile_semantic_plan(plan)
        assert compiled["steps"][0]["tools"] == [tool]
        assert any(error.get("status") == "error" and error.get("tool") == tool
                   for error in validate_mcp_plan(compiled))


def test_pre_statistics_recipe_does_not_mix_recipes_or_statistics_module():
    two_recipes = _selection_errors({
        "goal": "g", "tool_selection_version": 1,
        "steps": [_step(1, "statistical_analysis", [
            "pre_statistics_qc_pipeline", "pre_statistics_batch_pipeline",
        ], mode="comparison")],
    })
    mixed_modules = _selection_errors({
        "goal": "g", "tool_selection_version": 1,
        "steps": [_step(1, "statistical_analysis", [
            "pre_statistics_qc_pipeline", "statistics_unsupervised_pca",
        ], mode="comparison")],
    })

    assert any("只能选择一个" in item["note"] for item in two_recipes)
    assert any("不能放在同一步" in item["note"] for item in mixed_modules)


def test_only_identification_and_pathway_modules_allow_multiple_tools():
    plans = [
        {"goal": "g", "steps": [_step(1, "statistical_analysis", [
            "statistics_unsupervised_pca", "statistics_unsupervised_hca",
        ], module="03_statistics", mode="comparison")]},
        {"goal": "g", "steps": [_step(1, "library_matching", [
            "identification_sirius", "identification_cfmid",
        ], module="04_identification", mode="comparison")]},
        {"goal": "g", "steps": [_step(1, "enrichment_analysis", [
            "pathway_enrichment_gsea", "pathway_enrichment_mummichog",
        ], module="05_pathway_enrichment", mode="comparison")]},
    ]

    plans[0]["steps"][0]["tool_parameters"] = {
        tool: {"contrast_id": "A_vs_B"} for tool in plans[0]["steps"][0]["tools"]
    }

    statistics_errors = _selection_errors(plans[0])
    assert any("03" in item["note"] and "一次" in item["note"] for item in statistics_errors)
    for plan in plans[1:]:
        assert _selection_errors(plan) == []

    compiled = compile_semantic_plan(plans[1])
    assert compiled["steps"][0]["tools"] == [
        "identification_sirius", "identification_cfmid",
    ]


def test_declared_module_must_match_selected_tools():
    errors = _selection_errors({
        "goal": "g",
        "steps": [_step(1, "statistical_analysis", ["statistics_unsupervised_pca"],
                        module="01_ms_preprocessing")],
    })

    assert any("声明模块" in item["note"] and "实际模块" in item["note"] for item in errors)


def _feature_step():
    step = _step(1, "feature_detection", ["ms_preprocessing_xcms"])
    step.update(input_filename="raw", output_filename="features")
    return step


def _statistics_step(source="features"):
    step = _step(3, "statistical_analysis", ["statistics_unsupervised_pca"])
    step.update(input_filename=source, output_filename="statistics")
    return step


def _recipe_step(source="features"):
    step = _step(2, "statistical_analysis", ["pre_statistics_qc_pipeline"])
    step.update(input_filename=source, output_filename="prepared")
    return step


def test_feature_extraction_and_identification_do_not_require_02():
    feature = _feature_step()
    identification = _step(2, "library_matching", ["identification_sirius"])
    identification.update(input_filename="features", output_filename="annotations")
    assert _selection_errors({"goal": "g", "tool_selection_version": 1,
                              "steps": [feature]}) == []
    assert _selection_errors({"goal": "g", "tool_selection_version": 1,
                              "steps": [feature, identification]}) == []


def test_statistics_branch_requires_its_own_02_recipe():
    errors = _selection_errors({"goal": "g", "tool_selection_version": 1,
                                "steps": [_feature_step(), _statistics_step()]})
    assert len(errors) == 1 and "02" in errors[0]["note"]
    assert _selection_errors({"goal": "g", "tool_selection_version": 1,
                              "steps": [_feature_step(), _recipe_step(),
                                        _statistics_step("prepared")]}) == []


def test_unrelated_csv_statistics_do_not_require_02_for_another_branch():
    assert _selection_errors({"goal": "g", "tool_selection_version": 1,
                              "steps": [_feature_step(),
                                        _statistics_step("/data/imported.csv")]}) == []


def test_unrelated_recipe_does_not_satisfy_statistics_branch_requirement():
    errors = _selection_errors({"goal": "g", "tool_selection_version": 1,
                                "steps": [_feature_step(),
                                          _recipe_step("/data/other.csv"),
                                          _statistics_step()]})
    assert len(errors) == 1 and "02" in errors[0]["note"]


def test_two_02_recipes_are_rejected_even_without_statistics():
    second = _recipe_step()
    second.update(step_number=3, tools=["pre_statistics_batch_pipeline"])
    errors = _selection_errors({"goal": "g", "tool_selection_version": 1,
                                "steps": [_recipe_step(), second]})
    assert any("最多选择一个" in item["note"] for item in errors)


def test_00_and_03_each_allow_only_one_tool_execution():
    conversion_a = _step(1, "data_conversion", ["msconvert"])
    conversion_b = _step(2, "data_conversion", ["ThermoRawFileParser"])
    conversion_b.update(input_filename="output_1", output_filename="output_2")
    conversion_errors = _selection_errors({"goal": "g", "tool_selection_version": 1,
                                           "steps": [conversion_a, conversion_b]})
    assert any("00" in item["note"] and "一次" in item["note"] for item in conversion_errors)

    statistics = _step(1, "statistical_analysis", [
        "statistics_unsupervised_pca", "statistics_unsupervised_hca",
    ], mode="comparison")
    statistics["tool_parameters"] = {
        "statistics_unsupervised_pca": {"contrast_id": "A_vs_B"},
        "statistics_unsupervised_hca": {"contrast_id": "A_vs_B"},
    }
    statistics_errors = _selection_errors({"goal": "g", "tool_selection_version": 1,
                                           "steps": [statistics]})
    assert any("03" in item["note"] and "一次" in item["note"] for item in statistics_errors)


def test_01_to_02_is_valid_and_02_is_one_six_step_pipeline_call():
    feature = _feature_step()
    recipe = _recipe_step("features")
    statistics = _statistics_step("prepared")

    assert _selection_errors({"goal": "g", "tool_selection_version": 1,
                              "steps": [feature, recipe, statistics]}) == []


def test_01_to_04_and_03_plus_04_to_05_dependencies_are_valid():
    conversion = _step(1, "data_conversion", ["msconvert"])
    conversion.update(input_filename="raw", output_filename="converted")
    feature = _feature_step()
    feature["step_number"] = 2
    feature["input_filename"] = "converted"
    identification = _step(2, "library_matching", ["identification_sirius"])
    identification["step_number"] = 3
    identification.update(input_filename="features", output_filename="annotations")
    recipe = _recipe_step("features")
    recipe["step_number"] = 4
    statistics = _statistics_step("prepared")
    statistics["step_number"] = 5
    pathway = _step(5, "enrichment_analysis", ["pathway_enrichment_gsea"])
    pathway["step_number"] = 6
    pathway.update(input_filename=["statistics", "annotations"], output_filename="pathways")

    assert _selection_errors({"goal": "g", "tool_selection_version": 1,
                              "steps": [conversion, feature, identification, recipe, statistics, pathway]}) == []


def test_fixed_flow_prompt_states_cardinality_and_legal_dependencies():
    from plan.planner import Planner

    prompt = Planner._preprocessing_operation_ctx()
    for required in ("00", "01", "02", "03", "04", "05", "一次", "01→02", "03+04→05", "六步"):
        assert required in prompt


def test_same_statistics_submodule_still_requires_contrast_id():
    step = _step(1, "statistical_analysis", [
        "statistics_unsupervised_pca", "statistics_unsupervised_hca"], mode="comparison")
    errors = _selection_errors({"goal": "g", "tool_selection_version": 1,
                                "steps": [step]})
    assert any("contrast_id" in item["note"] for item in errors)
    assert any("03" in item["note"] and "一次" in item["note"] for item in errors)


def test_legacy_plan_remains_legacy_after_repeated_compile_and_schema_round_trip():
    legacy = {"goal": "g", "steps": [_feature_step(), _statistics_step()]}
    assert _selection_errors(legacy) == []
    compiled = compile_semantic_plan(legacy)
    assert compiled["steps"][0]["module"] == "01_ms_preprocessing"
    assert _selection_errors(compiled) == []
    twice = compile_semantic_plan(compiled)
    assert _selection_errors(twice) == []
    assert _selection_errors(PlanDocument(**twice).model_dump()) == []


def test_declared_module_activates_rules_when_no_version_is_present():
    first, statistics = _feature_step(), _statistics_step()
    first["module"] = "01_ms_preprocessing"
    errors = _selection_errors({"goal": "g", "steps": [first, statistics]})
    assert len(errors) == 1 and "02" in errors[0]["note"]
