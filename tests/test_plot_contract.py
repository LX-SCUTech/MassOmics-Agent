from plan.schema import PlanDocument
from src.massomics_adapter import adapt_massomics_plan, adapt_plot_specs
from src.plot_contract import compile_registered_plot_specs


def _statistics_plan():
    return {
        "goal": "PCA and random forest",
        "steps": [{
            "step_number": 1,
            "stage": "statistical_analysis",
            "description": "statistics",
            "input_filename": "features",
            "output_filename": "statistics",
            "tools": ["statistical_analysis_mixomics", "statistical_analysis_dl"],
            "mode": "comparison",
            "selected_output_tool": "statistical_analysis_mixomics",
            "tool_parameters": {
                "statistical_analysis_mixomics": {},
                "statistical_analysis_dl": {"model_type": "rf"},
            },
        }],
        "plot_specs": [{
            "plot_id": "rf_importance_bar",
            "chart_type": "bar",
            "source_step": 1,
            "source_artifact": "feature_importance",
            "field_mapping": {"x": "Importance", "y": "Feature"},
            "transforms": ["top_n:20", "sort_desc:Importance"],
            "output_file": "rf_importance_bar.png",
        }],
    }


def test_compiler_replaces_llm_plot_specs_with_registered_templates():
    compiled = compile_registered_plot_specs(_statistics_plan())

    specs = adapt_plot_specs(compiled)
    assert {spec["plot_id"] for spec in specs} == {
        "step_1_mixomics_pca",
        "step_1_dl_feature_importance",
    }
    rf = next(spec for spec in specs if spec["plot_id"].endswith("feature_importance"))
    assert rf["source_artifact"] == "statistics#DeepLearning-based"
    assert rf["source_file"] == "statistical_analysis_dl_result.csv"
    assert rf["field_mapping"] == {"x": "feature_id", "y": "importance"}
    assert rf["transforms"] == []
    assert rf["sort_by"] == "importance"
    assert rf["sort_order"] == "desc"
    assert rf["limit"] == 20


def test_compiled_plot_contract_survives_plan_document_serialization():
    payload = compile_registered_plot_specs(_statistics_plan())

    serialized = PlanDocument(**payload).model_dump()
    rf = next(
        spec for spec in serialized["plot_specs"]
        if spec["plot_id"].endswith("feature_importance")
    )
    assert rf["source_file"] == "statistical_analysis_dl_result.csv"
    assert rf["sort_by"] == "importance"
    assert rf["limit"] == 20


def test_compiled_sources_are_published_by_execution_adapter():
    compiled = compile_registered_plot_specs(_statistics_plan())
    registry = {
        name: {
            "params": {
                "input_dir": {}, "output_dir": {}, "metadata_csv": {},
                "model_type": {},
            },
            "required": ["input_dir", "metadata_csv", "output_dir"],
        }
        for name in ("statistical_analysis_mixomics", "statistical_analysis_dl")
    }

    stages = adapt_massomics_plan(
        compiled, data_path="/input", metadata_path="/metadata.csv", registry=registry
    )

    published = {
        name
        for stage in stages
        for name in stage.extra["publish_artifacts"]
    }
    assert {
        spec["source_artifact"] for spec in compiled["plot_specs"]
    } <= published
