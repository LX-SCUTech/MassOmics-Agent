"""The explicit normalization route preserves matrix types and source roles."""
import asyncio
from copy import deepcopy

import pandas as pd
import pytest

from agent_b.artifact_bridge import prepare_tool_args
from agent_b.preflight import prepare_execution_plan
from plan.planner import Planner
from plan.validate_tools import compile_semantic_plan, to_mcp_plan, validate_plan
from src.quantitative_matrix import SCHEMA_FILE, resolve_quantitative_matrix
from src.tool_catalog import CATALOG_ENTRIES
from src.tool_registry import get_tool_registry
from src.type_planner import TypePlanner


def _source(tmp_path):
    path = tmp_path / "source.csv"
    pd.DataFrame({"patient": ["s1", "s2", "s3", "s4"], "Age": [20, 30, 40, 50],
                  "M1": [12., 20., 42., 16.], "M2": [2., 10., 21., 4.],
                  "IS": [2., 5., 7., 2.]}).to_csv(path, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["s1", "s2", "s3", "s4"], "Group": ["A", "A", "B", "B"]}).to_csv(metadata, index=False)
    schema = {"schema_version": 1, "orientation": "sample_by_feature", "sample_id_column": "patient",
              "feature_columns": ["M1", "M2", "IS"], "metadata_columns": ["Age"],
              "feature_roles": {"M1": "measurement", "M2": "measurement", "IS": "internal_standard"},
              "coordinates": None, "provenance": {"quantity": "peak_area", "intensity_scale": "linear"}}
    return path, metadata, schema


def _chain(schema):
    return {"goal": "Explicit internal-standard ratios then genuine PLS-DA", "steps": [
        {"step_number": 1, "stage": "matrix_normalization", "tools": ["normalize_quantitative_matrix"],
         "description": "Explicit internal-standard ratios", "input_filename": "source.csv", "output_filename": "ratios",
         "tool_parameters": {"normalize_quantitative_matrix": {"matrix_schema": schema}}},
        {"step_number": 2, "stage": "statistical_analysis", "tools": ["statistical_analysis_simca"],
         "description": "Genuine PLS-DA", "input_filename": "ratios", "output_filename": "statistics",
         "tool_parameters": {"statistical_analysis_simca": {"input_type": "quantitative_matrix", "model_type": "plsda",
               "ortho_components": 0, "use_fc_threshold": False, "cv_folds": 2}}}]}


def test_registry_catalog_and_planner_show_matrix_route():
    registry = get_tool_registry()["normalize_quantitative_matrix"]
    assert registry["category"] == "matrix_normalization"
    assert registry["defaults"]["method"] == "internal_standard_ratio"
    assert set(registry["required"]) == {"input_dir", "output_dir"}
    graph = TypePlanner(CATALOG_ENTRIES)
    assert {"Internal-standard ratio", "SIMCA"} <= graph.available({"quantitative_matrix"})
    assert "Internal-standard ratio" not in graph.available({"statistical_result_directory"})
    assert "kNN" not in graph.available({"quantitative_matrix"})
    planner = object.__new__(Planner)
    planner._data_profile = {"kinds": ["table_quantitative_matrix"], "biological_groups": ["A", "B"]}
    context = planner._tool_catalog_ctx()
    assert "matrix_normalization: normalize_quantitative_matrix" in context
    assert '"methods": ["internal_standard_ratio"]' in context
    assert "output sidecar" in context
    assert planner._tool_capability_facts("normalize_quantitative_matrix", {"method": "ccmn"})["issues"]


@pytest.mark.parametrize("tool", ["normalize_quantitative_matrix", "statistical_analysis_simca"])
def test_executor_binds_ground_truth_metadata_for_normalizer(tmp_path, tool):
    from src.executor import _assemble_parameters
    path, metadata, schema = _source(tmp_path)
    bound = _assemble_parameters(tool,
        {"input_dir": str(path), "matrix_schema": schema}, get_tool_registry(), str(metadata))
    assert bound["metadata_csv"] == str(metadata)
    if tool == "normalize_quantitative_matrix":
        assert bound["method"] == "internal_standard_ratio"
    else:
        bound["input_type"] = "quantitative_matrix"
        prepared = prepare_tool_args(tool, bound, run_output_dir=str(tmp_path / "run"))
        assert prepared["metadata_csv"] == str(metadata)
        frame, samples, _ = resolve_quantitative_matrix(prepared["input_dir"], prepared["matrix_schema"], prepared["metadata_csv"])
        assert samples == ["s1", "s2", "s3", "s4"]
        assert list(frame.feature_id) == ["M1", "M2"]


def test_normalization_compiles_separately_and_preflights_original_mapping(tmp_path):
    path, metadata, schema = _source(tmp_path)
    plan = _chain(schema)
    before = deepcopy(plan)
    compiled = compile_semantic_plan(plan)
    assert [s["stage"] for s in compiled["steps"]] == ["matrix_normalization", "statistical_analysis"]
    mcp = to_mcp_plan(compiled)
    assert mcp["steps"][0]["tools"] == ["normalize_quantitative_matrix"]
    errors = validate_plan(compiled, {"kinds": ["table_quantitative_matrix"], "biological_groups": ["A", "B"]})
    assert not [e for e in errors if e.get("type") in {"input_contract", "output_contract", "parameter_branch_contract"}], errors
    execution, _ = prepare_execution_plan(mcp, data_path=str(path), metadata_path=str(metadata))
    assert execution["preflight"]["metadata_coverage"]["table_samples"] == 4
    assert plan == before


def test_mcp_source_normalization_then_stats_bridge_uses_output_sidecar(tmp_path):
    from src.mcp_server.server import normalize_quantitative_matrix_tool
    path, metadata, schema = _source(tmp_path)
    args = {"input_dir": str(path), "output_dir": str(tmp_path / "ratios"),
            "metadata_csv": str(metadata), "matrix_schema": schema}
    bound = prepare_tool_args("normalize_quantitative_matrix", args, run_output_dir=str(tmp_path / "run"))
    assert bound["input_dir"] == str(path)  # IS must not disappear into a statistics-only view
    asyncio.run(normalize_quantitative_matrix_tool(**bound))
    stats = prepare_tool_args("statistical_analysis_simca", {"input_dir": args["output_dir"],
        "input_type": "quantitative_matrix", "metadata_csv": str(metadata)}, run_output_dir=str(tmp_path / "run"))
    frame, samples, details = resolve_quantitative_matrix(stats["input_dir"], stats["matrix_schema"], str(metadata))
    assert list(frame.feature_id) == ["M1", "M2"]
    assert list(frame[samples].iloc[0]) == [6., 4., 6., 8.]
    assert details["quantity"] == "signal_ratio"
    assert stats["matrix_schema"]["orientation"] == "feature_by_sample"
    assert "mz" not in frame and "rt_med" not in frame
    assert (tmp_path / "ratios" / SCHEMA_FILE).is_file()
    with pytest.raises(ValueError, match="冲突"):
        prepare_tool_args("statistical_analysis_simca", {"input_dir": args["output_dir"],
            "input_type": "quantitative_matrix", "matrix_schema": schema}, run_output_dir=str(tmp_path / "run"))
    with pytest.raises(ValueError):
        prepare_tool_args("feature_filtering_and_missing_value_imputation_knn", {"input_dir": args["output_dir"]}, run_output_dir=str(tmp_path / "run"))


def test_ccmn_and_statistical_output_as_matrix_remain_rejected(tmp_path):
    _, _, schema = _source(tmp_path)
    plan = _chain(schema)
    plan["steps"][0]["tool_parameters"]["normalize_quantitative_matrix"]["method"] = "ccmn"
    errors = validate_plan(plan, {"kinds": ["table_quantitative_matrix"]})
    assert any(e.get("type") == "parameter_branch_contract" for e in errors)
    fake = _chain(schema)
    fake["steps"][0]["stage"] = "statistical_analysis"
    fake["steps"][0]["tools"] = ["SIMCA"]
    fake["steps"][0]["phase"] = "preprocessing"
    fake["steps"][1]["phase"] = "statistics"
    fake["steps"][0]["tool_parameters"] = {"SIMCA": {"input_type": "quantitative_matrix", "use_fc_threshold": False}}
    errors = validate_plan(fake, {"kinds": ["table_quantitative_matrix"]})
    assert any(e.get("type") == "input_contract" for e in errors), errors
