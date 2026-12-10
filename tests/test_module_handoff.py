"""Input and return contracts at the real module/executor boundary."""
import asyncio
import json
from pathlib import Path

import pandas as pd
import pytest

from src.artifact_manifest import ArtifactManifest
from src.module_handoff import materialize_module_input, normalize_callable_result, snapshot_output_files


def _matrix(tmp_path):
    path = tmp_path / "feature_table.csv"
    path.write_text("feature_id,S1,S2,S3,S4\n001,1,3,5,7\n002,4,2,8,5\n003,2,6,3,9\n")
    return path


def _binding(path, *, name="table", rows=False):
    return {"source": str(path), "parameter": name, "requires_rows": rows}


def _payload(result):
    return {"tool": "actual_method", "execution_kind": "python_callable", "result": result}


def test_matrix_materialization_preserves_values_and_sample_identity(tmp_path):
    path = _matrix(tmp_path)
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS4,B\nS2,A\nS1,A\nS3,B\n")
    params = materialize_module_input(_binding(path, rows=True), {"feature_namespace": "run:test"},
                                      metadata_path=str(metadata))
    assert params["feature_ids"] == ["001", "002", "003"]
    assert params["sample_ids"] == ["S1", "S2", "S3", "S4"]
    assert params["rows"] == ["A", "A", "B", "B"]
    assert params["table"] == {"columns": ["001", "002", "003"],
                               "rows": [[1, 4, 2], [3, 2, 6], [5, 8, 3], [7, 5, 9]]}


@pytest.mark.parametrize("overrides,match", [
    ({}, "namespace"),
    ({"feature_namespace": "run:test", "feature_ids": ["bad"]}, "feature_ids"),
    ({"feature_namespace": "run:test", "sample_ids": ["wrong"]}, "sample_ids"),
])
def test_matrix_materialization_rejects_missing_or_conflicting_identity(tmp_path, overrides, match):
    with pytest.raises(ValueError, match=match):
        materialize_module_input(_binding(_matrix(tmp_path)), overrides)


def test_matrix_rejects_metadata_mismatch_and_missing_groups(tmp_path):
    path = _matrix(tmp_path)
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS1,A\nS2,A\nS3,B\nother,B\n")
    with pytest.raises(ValueError, match="样本集合"):
        materialize_module_input(_binding(path, rows=True), {"feature_namespace": "n"}, metadata_path=str(metadata))
    with pytest.raises(ValueError, match="rows"):
        materialize_module_input(_binding(path, rows=True), {"feature_namespace": "n"})


def test_group_statistics_excludes_qc_and_blank_from_matrix_and_rows(tmp_path):
    path = tmp_path / "feature_table.csv"
    path.write_text("feature_id,Q1,S1,S2,Q2,S3,S4,BK1\nf1,100,1,2,110,3,4,999\n")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text(
        "Sample,Group,SampleType\nQ1,QC,qc\nS1,A,sample\nS2,A,sample\n"
        "Q2,QC,qc\nS3,B,sample\nS4,B,sample\nBK1,blank,blank\n")
    binding = {"source": str(path), "parameter": "table", "requires_rows": True,
               "tool_name": "statistics_univariate_two_group"}

    params = materialize_module_input(binding, {"feature_namespace": "n"},
                                      metadata_path=str(metadata))

    assert params["sample_ids"] == ["S1", "S2", "S3", "S4"]
    assert params["rows"] == ["A", "A", "B", "B"]
    assert params["table"]["rows"] == [[1], [2], [3], [4]]


def test_explicit_long_table_preserves_column_order_and_observations(tmp_path):
    path = tmp_path / "long.csv"
    path.write_text("sample_id,time,group,outcome\n001,1,A,2.5\n002,2,B,3.5\n")
    params = materialize_module_input(_binding(path, name="data"), {"outcome": "outcome"})
    assert params["data"] == {"columns": ["sample_id", "time", "group", "outcome"],
                               "rows": [["001", 1, "A", 2.5], ["002", 2, "B", 3.5]]}


def test_labels_bind_real_metadata_and_preserve_explicit_subject_design(tmp_path):
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS1,01\nS2,02\n")
    design = {"subject_of_sample": {"S1": "P1", "S2": "P2"}, "declared_exchangeable": True}
    params = materialize_module_input(_binding(metadata, name="labels"), design)
    assert params == {**design, "samples": ["S1", "S2"], "labels": ["01", "02"]}


def _manifest(tmp_path):
    path = _matrix(tmp_path)
    scaled = tmp_path / "feature_table_model.csv"
    scaled.write_text(path.read_text())
    manifest = ArtifactManifest()
    views = [{"view_id": kind, "kind": kind, "path": str(csv), "feature_ids": ["001", "002", "003"],
              "sample_ids": ["S1", "S2", "S3", "S4"], "feature_namespace": "n", "contrast_id": "A_vs_B"}
             for kind, csv in [("preprocessing_linear", path), ("preprocessing_model", scaled)]]
    manifest.publish(["prepared", path.name], producer_stage="02", tool_name="pre_statistics_qc_pipeline",
                     output_dir=str(tmp_path), structured={"files_created": [{"path": str(path)}, {"path": str(scaled)}],
                                                           "feature_views": views})
    return manifest, path


def test_artifact_view_selection_requires_explicit_unique_view(tmp_path):
    manifest, path = _manifest(tmp_path)
    binding = _binding("artifact://prepared")
    with pytest.raises(ValueError, match="显式 view"):
        materialize_module_input(binding, {"feature_namespace": "n"}, manifest=manifest)
    params = materialize_module_input(binding, {"view": "linear"}, manifest=manifest)
    assert params["feature_namespace"] == "n"
    assert params["contrast_id"] == "A_vs_B"
    assert params["table"]["rows"][0] == [1, 4, 2]
    with pytest.raises(ValueError, match="view"):
        materialize_module_input(_binding("artifact://" + path.name), {"view": "scaled"}, manifest=manifest)


def test_explicit_view_cannot_borrow_metadata_from_unrelated_artifact(tmp_path):
    manifest, _ = _manifest(tmp_path)
    other = tmp_path / "unrelated.csv"
    other.write_text("feature_id,S1,S2\nabc,2,3\n")
    manifest.publish(["unrelated"], producer_stage="import", tool_name="import", output_dir=str(tmp_path),
                     structured={"files_created": [{"path": str(other)}]})
    with pytest.raises(ValueError, match="view"):
        materialize_module_input(_binding("artifact://unrelated"), {"view": "linear"}, manifest=manifest)


@pytest.mark.parametrize("result", [None, {}, [], ""])
def test_callable_result_rejects_absent_values(tmp_path, result):
    with pytest.raises(ValueError, match="result"):
        normalize_callable_result(_payload(result), output_dir=str(tmp_path), before={})


@pytest.mark.parametrize("status", ["blocked", "failed", "unknown", "not_applicable"])
def test_callable_result_preserves_failure_states(tmp_path, status):
    result = normalize_callable_result(_payload({"status": status, "reason": "real producer reason"}),
                                       output_dir=str(tmp_path), before={})
    assert result["success"] is False
    assert status in result["errors"][0]
    assert json.loads((tmp_path / "python_callable_result.json").read_text())["result"]["status"] == status


def test_callable_tables_preserve_named_index_and_real_values(tmp_path):
    table = {"type": "table", "columns": ["PC1"], "index": ["S1", "S2"],
             "index_name": "sample_id", "rows": [[1.25], [-1.25]]}
    payload = _payload({"scores": table, "explained_variance": [0.8]})
    result = normalize_callable_result(payload, output_dir=str(tmp_path), before={})
    frame = pd.read_csv(tmp_path / "result_scores.csv")
    assert frame.to_dict("list") == {"sample_id": ["S1", "S2"], "PC1": [1.25, -1.25]}
    assert result["success"]
    assert result["result"] == payload["result"]
    assert result["csv_summaries"]["result_scores.csv"]["row_count"] == 2
    assert all(Path(item["path"]).is_file() and item["sha256"] for item in result["files_created"])
    from src.quality_engine import run_quality_checks
    assert run_quality_checks(result, quality_check_text="", params={})["passed"]


@pytest.mark.parametrize("kind", ["outside", "missing", "hash", "overwrite"])
def test_result_paths_and_existing_files_are_verified(tmp_path, kind):
    out = tmp_path / "output"
    out.mkdir()
    target = out / "result.csv"
    target.write_text("value\n1\n")
    before = snapshot_output_files(str(out))
    if kind == "outside":
        target = tmp_path / "outside.csv"
        target.write_text("value\n1\n")
    elif kind == "missing":
        target = out / "missing.csv"
    elif kind == "overwrite":
        (out / "python_callable_result.json").write_text("existing")
    result = {"csv_path": str(target)}
    if kind == "hash":
        result["sha256"] = "wrong"
    with pytest.raises(ValueError):
        normalize_callable_result(_payload(result), output_dir=str(out), before=before)


def test_result_rejects_modification_of_existing_files(tmp_path):
    existing = tmp_path / "existing.csv"
    existing.write_text("a\n1\n")
    before = snapshot_output_files(str(tmp_path))
    existing.write_text("a\n2\n")
    with pytest.raises(ValueError, match="修改已有"):
        normalize_callable_result(_payload({"value": 2}), output_dir=str(tmp_path), before=before)


def test_legacy_result_is_unchanged(tmp_path):
    result = {"success": False, "errors": ["original failure"]}
    assert normalize_callable_result(result, output_dir=str(tmp_path), before={}) is result


def test_written_status_table_does_not_turn_blocked_into_success(tmp_path):
    path = tmp_path / "eligibility.csv"
    path.write_text("status,reason\nblocked,design not exchangeable\n")
    result = normalize_callable_result(_payload({"csv_path": str(path)}), output_dir=str(tmp_path), before={})
    assert result["success"] is False
    assert "blocked" in result["errors"][0]


def _real_tools():
    from src.mcp_server.server import mcp
    from src.tool_registry import get_tool_registry
    return mcp._tool_manager._tools, get_tool_registry()


def _execute_real(plan, input_path, output_root, metadata_path=""):
    from src.executor import RunConfig, execute_plan
    from src.massomics_adapter import adapt_massomics_plan
    tools, registry = _real_tools()
    stages = adapt_massomics_plan(plan, data_path=str(input_path), metadata_path=metadata_path, registry=registry)
    async def call(name, params):
        return await tools[name].fn(**params)
    manifest = ArtifactManifest()
    run = asyncio.run(execute_plan(stages, call_tool=call,
        config=RunConfig(run_output_dir=str(output_root), metadata_csv_path=metadata_path,
                         artifact_manifest=manifest, max_retries=1, allow_input_conversion=False)))
    return run, manifest, stages


def _single_method(method, params, filename):
    return {"goal": "real module execution", "steps": [{"step_number": 1, "stage": "statistical_analysis",
            "tools": [method], "tool_parameters": {method: params}, "input_filename": str(filename),
            "output_filename": "statistics"}]}


def test_executor_runs_real_registered_pca_with_real_schema(tmp_path):
    path = _matrix(tmp_path)
    run, manifest, stages = _execute_real(_single_method("statistics_unsupervised_pca",
        {"view": "linear", "feature_namespace": "n", "n_components": 2, "scale": "none"}, path),
        path, tmp_path / "run")
    assert stages[0].extra["module_input_binding"]["parameter"] == "table"
    assert run.results[0].status == "success", run
    structured = run.results[0].structured
    assert structured["execution_kind"] == "python_callable"
    assert structured["result"]["meta"]["supervised_model_called"] is False
    record = next(item for item in manifest.to_dict()["artifacts"] if item["logical_name"] == "statistics")
    assert record["module"] == "03_statistics"
    assert any(Path(name).name == "scores.csv" for name in record["files"])
    scores = pd.read_csv(next(name for name in record["files"] if Path(name).name == "scores.csv"))
    assert scores.iloc[:, 0].tolist() == ["S1", "S2", "S3", "S4"]


def test_executor_runs_real_two_group_with_explicit_scientific_parameters(tmp_path):
    path = _matrix(tmp_path)
    run, manifest, _ = _execute_real(_single_method("statistics_univariate_two_group", {
        "feature_namespace": "n", "contrast_id": "A_vs_B", "feature_ids": ["001", "002", "003"],
        "rows": ["A", "A", "B", "B"], "linear_view": True}, path), path, tmp_path / "run")
    assert run.results[0].status == "success", run
    record = manifest.to_dict()["artifacts"][0]
    assert record["contrast_id"] == "A_vs_B"
    result = pd.read_csv(next(name for name in record["files"] if Path(name).name == "differential_feature_table.csv"), dtype={"feature_id": str})
    assert result.feature_id.tolist() == ["001", "002", "003"]
    assert result.feature_namespace.unique().tolist() == ["n"]
    assert result.padj.notna().all()
    from web_frontend.backend.agent_c.bio_targets import _load_stats
    root = tmp_path / "run"
    (root / "replan_trace.json").write_text("{}", encoding="utf-8")
    (root / "artifact_manifest.json").write_text(json.dumps(manifest.to_dict()), encoding="utf-8")
    stats, sources, status = _load_stats(root)
    assert status["status"] == "present", status
    assert set(stats) == set(result.feature_id)
    assert len(sources) == 1
    for row in result.itertuples(index=False):
        assert stats[row.feature_id]["pvalue"] == pytest.approx(row.pvalue)
        assert stats[row.feature_id]["padj"] == pytest.approx(row.padj)


def test_python_backup_preserves_real_subject_eligibility_block(tmp_path):
    from src.tools.statistics.validation import assess_subject_permutation_eligibility
    from src.quality_engine import run_quality_checks
    result = assess_subject_permutation_eligibility(
        ["A", "B"], ["S1", "S2"], {"S1": "P1", "S2": "P2"}, declared_exchangeable=False)
    assert result["status"] == "blocked"
    structured = normalize_callable_result(_payload(result), output_dir=str(tmp_path), before={})
    assert structured["result"] == result
    assert any("blocked" in error for error in structured["errors"])
    qc = run_quality_checks(structured)
    assert qc["passed"] is False
    assert qc["rule_hits"]["R1"] is False


def test_executor_runs_real_02_pipeline_then_pca_using_producer_view(tmp_path):
    import numpy as np
    samples = ["Q1", "S1", "S2", "Q2", "S3", "S4", "Q3"]
    path = tmp_path / "feature_table.csv"
    values = np.array([[10, 13, 19, 17, 22, 26, 23], [30, 38, 27, 35, 42, 31, 40],
                       [8, 5, 11, 10, 7, 14, 12], [17, 21, 15, 19, 26, 18, 22]], dtype=float)
    frame = pd.DataFrame(values, columns=samples)
    frame.insert(0, "rt_med", [60., 70., 80., 90.])
    frame.insert(0, "mz", [100., 120., 140., 160.])
    frame.insert(0, "feature_id", ["001", "002", "003", "004"])
    frame.to_csv(path, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": samples, "Group": ["QC", "A", "A", "QC", "B", "B", "QC"],
        "SampleType": ["qc", "sample", "sample", "qc", "sample", "sample", "qc"],
        "InjectionOrder": list(range(1, 8))}).to_csv(metadata, index=False)
    plan = {"goal": "preprocess then PCA", "steps": [
        {"step_number": 1, "stage": "statistical_analysis", "tools": ["pre_statistics_qc_pipeline"],
         "tool_parameters": {"pre_statistics_qc_pipeline": {"contrast_id": "A_vs_B", "pca_n_components": 2}},
         "input_filename": str(path), "output_filename": "prepared"},
        {"step_number": 2, "stage": "statistical_analysis", "tools": ["statistics_unsupervised_pca"],
         "tool_parameters": {"statistics_unsupervised_pca": {"view": "scaled", "scale": "none", "n_components": 2}},
         "input_filename": "prepared", "output_filename": "pca"},
    ]}
    run, manifest, _ = _execute_real(plan, path, tmp_path / "run", metadata_path=str(metadata))
    assert [stage.status for stage in run.results] == ["success", "success"], run
    records = manifest.to_dict()["artifacts"]
    prepared = next(record for record in records if record["logical_name"] == "prepared")
    assert {view["kind"] for view in prepared["feature_views"]} >= {"preprocessing_linear", "preprocessing_model"}
    assert prepared["contrast_id"] == "A_vs_B"
    assert prepared["preprocessing_leakage"] == "qc_rlsc_upstream"
    pca = run.results[1].structured["result"]["meta"]
    model_view = next(view for view in prepared["feature_views"] if view["kind"] == "preprocessing_model")
    assert pca["feature_namespace"] == model_view["feature_namespace"]
    assert pca["sample_ids"] == model_view["sample_ids"]
    assert pca["contrast_id"] == "A_vs_B"
    assert pca["view"] == "scaled"


def test_output_filenames_replace_only_schema_null_defaults():
    from src.module_handoff import prepare_module_outputs
    params = {"output_dir": "/allocated", "scores_csv": None, "loadings_csv": "custom.csv", "scale": "none"}
    prepared = prepare_module_outputs("statistics_unsupervised_pca", params,
                                      {"scores_csv": {}, "loadings_csv": {}})
    assert prepared == {**params, "scores_csv": "scores.csv"}
    assert params["scores_csv"] is None


def test_result_rejects_output_symlink_escape(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    external = tmp_path / "external.csv"
    external.write_text("value\n42\n")
    (output / "link.csv").symlink_to(external)
    with pytest.raises(ValueError, match="链接"):
        snapshot_output_files(str(output))


def test_namespace_in_csv_cannot_conflict_with_explicit_namespace(tmp_path):
    path = tmp_path / "matrix.csv"
    path.write_text("feature_id,feature_namespace,S1,S2\n001,source,1,2\n")
    with pytest.raises(ValueError, match="namespace"):
        materialize_module_input(_binding(path), {"feature_namespace": "wrong"})


def test_result_accepts_producer_cwd_relative_path_only_inside_output(tmp_path):
    import os
    target = tmp_path / "table.csv"
    target.write_text("value\n1\n")
    relative = os.path.relpath(target, Path.cwd())
    result = normalize_callable_result(_payload({"csv_path": relative}), output_dir=str(tmp_path), before={})
    assert result["success"]
    assert any(Path(item["path"]) == target for item in result["files_created"])


@pytest.mark.parametrize("tool,parameters", [
    ("pre_statistics_qc_pipeline", {"contrast_id": "A_vs_B"}),
    ("statistics_unsupervised_pca", {"feature_ids": ["001"], "view": "linear", "feature_namespace": "n"}),
    ("statistics_univariate_two_group", {"feature_ids": ["001"], "rows": ["A", "B"],
                                          "feature_namespace": "n", "contrast_id": "A_vs_B"}),
    ("statistics_longitudinal_two_factor_anova", {"outcome": "abundance", "factor_a": "time", "factor_b": "group",
                                                "feature_namespace": "n", "contrast_id": "A_vs_B"}),
    ("identification_annotation_consensus", {"tools": ["gnps", "sirius"]}),
])
def test_real_schema_mcp_compilation_preserves_required_scientific_parameters(tool, parameters):
    from plan.validate_tools import to_mcp_plan, validate_mcp_plan
    stage = "library_matching" if tool == "identification_annotation_consensus" else "statistical_analysis"
    plan = {"goal": "scientific parameter preservation", "steps": [{"step_number": 1, "stage": stage,
        "tools": [tool], "tool_parameters": {tool: parameters}, "input_filename": "real_input", "output_filename": "output"}]}
    converted = to_mcp_plan(plan)
    assert converted["steps"][0]["tool_parameters"][tool] == parameters
    assert validate_mcp_plan(converted) == []


def test_retired_subject_precheck_name_is_rejected_without_losing_parameters():
    from plan.validate_tools import to_mcp_plan, validate_mcp_plan
    parameters = {"samples": ["S1", "S2"], "subject_of_sample": {"S1": "P1", "S2": "P2"},
                  "declared_exchangeable": False}
    tool = "statistics_validation_subject_permutation"
    converted = to_mcp_plan(_single_method(tool, parameters, "real_input"))
    assert converted["steps"][0]["tool_parameters"][tool] == parameters
    errors = validate_mcp_plan(converted)
    assert any(error["tool"] == tool and error["status"] == "error" for error in errors)
    assert converted["steps"][0]["tool_parameters"][tool] == parameters


def test_compilation_and_adapter_share_executor_file_bindings():
    from src.module_handoff import executor_owned_parameters
    entry = {"primary_input": {"parameter": "table"},
             "additional_inputs": [{"parameter": "subject_of_sample", "artifact_type": "subject_mapping"},
                                   {"parameter": "metadata_csv", "artifact_type": "sample_metadata_csv"}]}
    required = ["table", "feature_ids", "rows", "feature_namespace", "contrast_id", "subject_of_sample"]
    assert executor_owned_parameters(entry, {"required": required}) == {"table", "metadata_csv", "output_dir"}


def test_declared_fixed_resources_remain_explicit_without_tool_name_exceptions():
    from src.module_handoff import executor_owned_parameters, file_input_parameters
    entry = {"primary_input": {"parameter": "input_dir"},
             "resource_parameters": ["model_path", "fixed_reference_csv"]}
    signature = {"required": ["input_dir", "output_dir", "sample_csv", "model_path", "fixed_reference_csv"]}
    assert file_input_parameters(entry, signature) == {"input_dir", "output_dir", "sample_csv"}
    assert executor_owned_parameters(entry, signature) == {"input_dir", "output_dir", "metadata_csv", "sample_csv"}


@pytest.mark.parametrize("tool", ["pathway_enrichment_topology", "pathway_enrichment_network"])
def test_real_graph_schema_compilation_and_adapter_preserve_fixed_resources(tool):
    from plan.validate_tools import to_mcp_plan, validate_mcp_plan
    from src.massomics_adapter import adapt_massomics_plan
    from src.tool_registry import get_tool_registry
    parameters = {"species": "Homo sapiens", "pathway_id": "R-HSA-123",
                  "archive_path": "/fixed/reference.zip", "manifest_path": "/fixed/reference.json"}
    plan = {"goal": "explicit graph resources", "steps": [{"step_number": 1, "stage": "enrichment_analysis",
        "tools": [tool], "tool_parameters": {tool: parameters}, "input_filename": "/input/compounds.csv",
        "output_filename": "graph"}]}
    converted = to_mcp_plan(plan)
    assert converted["steps"][0]["tool_parameters"][tool] == parameters
    assert validate_mcp_plan(converted) == []
    stages = adapt_massomics_plan(converted, data_path="/input/compounds.csv", registry=get_tool_registry())
    assert stages[0].parameters["archive_path"] == "/fixed/reference.zip"
    assert stages[0].parameters["manifest_path"] == "/fixed/reference.json"


def test_catalog_runtime_rejects_resource_parameter_missing_from_registered_schema(monkeypatch):
    from plan import validate_tools
    entry = {"keyword": "resource_method", "stage": "statistical_analysis", "support_status": "supported",
             "mcp_tools": ["resource_method"], "resource_parameters": ["reference_path"],
             "primary_input": {"parameter": "input_dir"}, "primary_output": {"parameter": "output_dir"}}
    catalog = {"stages": {"statistical_analysis": {"mcp_category": "statistical_analysis"}}, "tools": [entry]}
    registry = {"resource_method": {"category": "statistical_analysis", "required": [],
                                     "params": {"input_dir": {}, "output_dir": {}}}}
    monkeypatch.setattr(validate_tools, "_catalog", lambda: catalog)
    monkeypatch.setattr(validate_tools, "_runtime_registry", lambda: registry)
    with pytest.raises(validate_tools.CatalogRuntimeError, match="reference_path"):
        validate_tools.validate_catalog_runtime()
