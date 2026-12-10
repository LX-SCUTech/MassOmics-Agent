import asyncio
import json
import os
from types import SimpleNamespace

import pytest

from src.artifact_manifest import ARTIFACT_URI_PREFIX, ArtifactManifest
from src.executor import RunConfig, execute_plan
from agent_b.artifact_bridge import prepare_tool_args
from src.massomics_adapter import adapt_massomics_plan, adapt_plot_specs
from src.tool_catalog import get_catalog_entry
from src.tool_registry import get_tool_registry


def _registry(*tools):
    return {name: {"params": {"input_dir": {}, "output_dir": {}, "polarity": {}}, "required": []}
            for name in tools}


def _live_registry(*tools):
    registry = get_tool_registry()
    return {name: registry[name] for name in tools}


def _plan(steps):
    return {"goal": "test integration", "steps": steps}


@pytest.mark.parametrize("stage, tools", [
    ("feature_detection", ["ms_preprocessing_xcms", "ms_preprocessing_mzmine"]),
    ("statistical_analysis", ["pre_statistics_qc_pipeline", "pre_statistics_batch_pipeline"]),
])
def test_single_tool_stage_does_not_add_cross_submodule_candidates(stage, tools):
    stages = adapt_massomics_plan(_plan([{
        "step_number": 1,
        "stage": stage,
        "mode": "sequential",
        "input_filename": "raw",
        "output_filename": "features",
        "tools": tools,
    }]), data_path="/input/raw", registry=get_tool_registry())

    assert [item.tool for item in stages] == [tools[0]]
    assert stages[0].parameters["input_dir"] == "/input/raw"
    assert stages[0].extra["tool_candidates"] == [tools[0]]
    assert "features" in stages[0].extra["publish_artifacts"]


def test_missing_input_uses_declared_dependency_output_alias():
    stages = adapt_massomics_plan(_plan([
        {
            "step_number": 1, "stage": "data_conversion", "mode": "sequential",
            "tools": ["convert_raw_to_mzml_ThermoRawFileParser"], "output_filename": "mzml",
        },
        {
            "step_number": 2, "stage": "feature_detection", "mode": "sequential",
            "tools": ["ms_preprocessing_xcms"], "depends_on": [1], "output_filename": "features",
        },
    ]), data_path="/input/raw", registry=_registry(
        "convert_raw_to_mzml_ThermoRawFileParser", "ms_preprocessing_xcms",
    ))

    assert stages[1].parameters["input_dir"] == ARTIFACT_URI_PREFIX + "__step_1_tool_1"


def test_step_without_declared_dependency_does_not_chain_previous_step_output():
    stages = adapt_massomics_plan(_plan([
        {"step_number": 1, "stage": "data_conversion",
         "tools": ["ThermoRawFileParser"], "output_filename": "mzml"},
        {"step_number": 2, "stage": "data_conversion",
         "tools": ["ThermoRawFileParser"], "output_filename": "other_mzml"},
    ]), data_path="/input/raw", registry=_registry(
        "convert_raw_to_mzml_ThermoRawFileParser",
    ))

    assert stages[1].parameters["input_dir"] == ""


@pytest.mark.parametrize("input_names", [None, "mzml_a"])
def test_explicit_multiple_dependencies_are_preserved(input_names):
    stages = adapt_massomics_plan(_plan([
        {"step_number": 1, "stage": "data_conversion",
         "tools": ["ThermoRawFileParser"], "output_filename": "mzml_a"},
        {"step_number": 2, "stage": "data_conversion",
         "tools": ["ThermoRawFileParser"], "output_filename": "mzml_b"},
        {"step_number": 3, "stage": "library_matching", "tools": ["identification_gnps"],
         "depends_on": [1, 2], "input_filename": input_names,
         "tool_parameters": {"identification_gnps": {"operation": "fbmn"}}},
    ]), data_path="/input/raw", registry=_live_registry(
        "convert_raw_to_mzml_ThermoRawFileParser", "identification_gnps"))

    child = stages[2]
    assert child.parameters["input_mgf"] == ARTIFACT_URI_PREFIX + "__step_1_tool_1"
    assert child.parameters["input_feature_table"] == ARTIFACT_URI_PREFIX + "__step_2_tool_1"
    assert child.extra["depends_on"] == [1, 2]
    assert child.extra["dependency_artifacts"] == [
        ARTIFACT_URI_PREFIX + "__step_1_tool_1",
        ARTIFACT_URI_PREFIX + "__step_2_tool_1",
    ]


def test_multiple_tools_in_one_step_receive_the_same_declared_input():
    stages = adapt_massomics_plan(_plan([{
        "step_number": 1, "stage": "statistical_analysis",
        "tools": ["PLS-DA", "OPLS-DA"], "input_filename": "features",
        "output_filename": "models",
    }]), data_path="/input", registry=_registry(
        "statistics_supervised_pls_da", "statistics_supervised_opls_da",
    ))

    assert [stage.tool for stage in stages] == [
        "statistics_supervised_pls_da", "statistics_supervised_opls_da",
    ]
    assert stages[0].parameters["input_dir"] == stages[1].parameters["input_dir"] == "/input"


def test_tool_candidates_do_not_cross_catalog_submodules():
    stages = adapt_massomics_plan(_plan([{
        "step_number": 1, "stage": "statistical_analysis",
        "tools": ["statistics_unsupervised_pca"], "output_filename": "pca",
    }]), data_path="/input/features.csv", registry=get_tool_registry())

    assert set(stages[0].extra["tool_candidates"]) == {
        "statistics_unsupervised_pca", "statistics_unsupervised_hca",
    }


def test_downstream_missing_input_and_capability_facts_are_deferred_to_execution(monkeypatch):
    import plan.runtime_capabilities
    from plan.tool_decisions import refresh_tool_decisions

    def fail_if_preflighted(*args, **kwargs):
        raise AssertionError("B must observe capability at the current step, not plan startup")

    monkeypatch.setattr(plan.runtime_capabilities, "inspect_tool", fail_if_preflighted)
    document = {
        "goal": "g",
        "tool_selection_version": 1,
        "steps": [
            {"step_number": 1, "stage": "data_conversion", "tools": [
                "convert_raw_to_mzml_ThermoRawFileParser"], "output_filename": "mzml"},
            {"step_number": 2, "stage": "feature_detection", "tools": [
                "ms_preprocessing_xcms"], "depends_on": [1], "output_filename": "features"},
        ],
    }
    refresh_tool_decisions(document)
    for decision in document["method_trace"]["tool_decisions"]:
        decision.update(decision_reason="B will validate this tool against the live step",
                        evidence_sufficiency="limited")
    stages = adapt_massomics_plan(document, data_path="/input/raw", registry=_registry(
        "convert_raw_to_mzml_ThermoRawFileParser", "ms_preprocessing_xcms",
    ))

    assert stages[0].parameters["input_dir"] == "/input/raw"
    assert stages[1].parameters["input_dir"] == ARTIFACT_URI_PREFIX + "__step_1_tool_1"


def test_registered_mcp_names_are_accepted_directly(tmp_path):
    source = tmp_path / "features.csv"
    source.write_text("feature_id,S1\nf1,1\n", encoding="utf-8")
    stages = adapt_massomics_plan(_plan([{
        "step_number": 1,
        "stage": "statistical_analysis",
        "tools": ["statistics_unsupervised_pca"],
        "tool_parameters": {"statistics_unsupervised_pca": {"n_components": 3, "view": "scaled"}},
        "input_filename": str(source),
        "output_filename": "statistics",
    }]), data_path=str(source), registry=_live_registry("statistics_unsupervised_pca"))

    assert stages[0].tool == "statistics_unsupervised_pca"
    assert stages[0].parameters["n_components"] == 3
    assert stages[0].parameters["view"] == "scaled"
    assert stages[0].extra["module_input_binding"]["source"] == str(source)


def test_comparison_requires_selected_output_for_downstream():
    with pytest.raises(ValueError, match="selected_output_tool"):
        adapt_massomics_plan(_plan([
            {
                "step_number": 1, "stage": "feature_detection", "mode": "comparison",
                "tools": ["ms_preprocessing_xcms", "ms_preprocessing_mzmine"], "output_filename": "features",
            },
            {
                "step_number": 2, "stage": "statistical_analysis",
                "tools": ["pre_statistics_qc_pipeline"], "input_filename": "features",
            },
        ]), data_path="/input/raw", registry=_registry(
            "ms_preprocessing_xcms", "ms_preprocessing_mzmine",
            "pre_statistics_qc_pipeline",
        ))


def test_adapter_rejects_unsupported_and_executor_owned_parameters(monkeypatch):
    # The formal catalog has no unsupported entries. Isolate that rejection branch
    # with a copy; never change the shared catalog object or accept removed tools.
    import src.massomics_adapter as adapter

    with monkeypatch.context() as patch:
        entry = dict(get_catalog_entry("data_conversion", "ThermoRawFileParser"))
        entry["support_status"] = "unsupported"
        patch.setattr(adapter, "get_catalog_entry", lambda *args: entry)
        with pytest.raises(ValueError, match="当前不可执行"):
            adapt_massomics_plan(_plan([{
                "step_number": 1, "stage": "data_conversion", "tools": ["ThermoRawFileParser"]
            }]), data_path="/input/raw", registry={})

    with pytest.raises(ValueError, match="不在规范目录"):
        adapt_massomics_plan(_plan([{
            "step_number": 1, "stage": "data_conversion", "tools": ["Bruker timsconvert"]
        }]), data_path="/input/raw", registry={})

    with pytest.raises(ValueError, match="托管参数"):
        adapt_massomics_plan(_plan([{
            "step_number": 1, "stage": "feature_detection", "tools": ["ms_preprocessing_xcms"],
            "tool_parameters": {"ms_preprocessing_xcms": {"output_dir": "/tmp/escape"}},
        }]), data_path="/input/raw", registry=_registry("ms_preprocessing_xcms"))

    with pytest.raises(ValueError, match="托管参数"):
        adapt_massomics_plan(_plan([{
            "step_number": 1, "stage": "statistical_analysis", "tools": ["statistics_supervised_pls_da"],
            "tool_parameters": {"statistics_supervised_pls_da": {"metadata_csv": "/tmp/escape.csv"}},
        }]), data_path="/input/raw", metadata_path="/meta.csv", registry={
            "statistics_supervised_pls_da": {
                "params": {"input_dir": {}, "metadata_csv": {}, "output_dir": {}},
                "required": ["input_dir", "metadata_csv", "output_dir"],
            }
        })

    with pytest.raises(ValueError, match="重复工具"):
        adapt_massomics_plan(_plan([{
            "step_number": 1, "stage": "feature_detection",
            "tools": ["ms_preprocessing_xcms", "ms_preprocessing_xcms"],
        }]), data_path="/input/raw", registry=_registry("ms_preprocessing_xcms"))


def test_adapter_defers_parameter_type_errors_to_tool_execution():
    plan = _plan([{
        "step_number": 1, "stage": "statistical_analysis", "tools": ["pre_statistics_qc_pipeline"],
        "tool_parameters": {"pre_statistics_qc_pipeline": {"knn_neighbors": 1.5}},
        "input_filename": "features", "output_filename": "corrected",
    }])
    registry = _live_registry("pre_statistics_qc_pipeline")
    assert registry["pre_statistics_qc_pipeline"]["params"]["knn_neighbors"]["type"] == "integer"
    stages = adapt_massomics_plan(plan, data_path="/input", registry=registry)
    assert stages[0].parameters["knn_neighbors"] == 1.5

    for value in (5, 5.0, "5"):
        stages = adapt_massomics_plan(
            {"goal": "g", "steps": [dict(plan["steps"][0],
                tool_parameters={"pre_statistics_qc_pipeline": {"knn_neighbors": value}})]},
            data_path="/input", registry=registry,
        )
        assert stages[0].parameters["knn_neighbors"] == value


def test_required_metadata_and_multi_input_are_bound():
    registry = _live_registry("statistics_supervised_pls_da", "identification_gnps")
    stages = adapt_massomics_plan(_plan([
        {"step_number": 1, "stage": "statistical_analysis", "tools": ["statistics_supervised_pls_da"],
         "input_filename": "table", "output_filename": "stats"},
    ]), data_path="/input", metadata_path="/meta.csv", registry=registry)
    assert stages[0].parameters["metadata_csv"] == "/meta.csv"

    stages = adapt_massomics_plan(_plan([
        {"step_number": 1, "stage": "library_matching", "tools": ["identification_gnps"],
         "tool_parameters": {"identification_gnps": {"operation": "fbmn"}},
         "input_filename": ["spectra.mgf", "features.csv"], "output_filename": "network"},
    ]), data_path="/input", registry=registry)
    assert stages[0].parameters["input_mgf"] == "/input/spectra.mgf"
    assert stages[0].parameters["input_feature_table"] == "/input/features.csv"
    assert stages[0].parameters["operation"] == "fbmn"


def test_molnetenhancer_binds_two_network_files_and_annotation():
    stages = adapt_massomics_plan(_plan([{
        "step_number": 1, "stage": "library_matching", "tools": ["identification_gnps"],
        "tool_parameters": {"identification_gnps": {"operation": "annotation_propagation"}},
        "input_filename": ["network", "network", "annotations"],
        "output_filename": "enhanced",
    }]), data_path="/input", registry=_live_registry("identification_gnps"))
    assert stages[0].parameters == {
        "operation": "annotation_propagation",
        "network_edges_csv": "/input/network",
        "network_nodes_csv": "/input/network",
        "annotation_csv": "/input/annotations",
    }


def test_molnetenhancer_handoff_resolves_semantic_csv_names(tmp_path):
    network = tmp_path / "network"
    annotations = tmp_path / "annotations"
    network.mkdir()
    annotations.mkdir()
    (network / "fbmn_edges.csv").write_text("source,target\na,b\n", encoding="utf-8")
    (network / "fbmn_nodes.csv").write_text("feature_id\na\n", encoding="utf-8")
    (annotations / "differential_feature_table_library_match_clean&add.csv").write_text(
        "feature_id,compound_name\na,Alanine\n", encoding="utf-8"
    )

    prepared = prepare_tool_args(
        "molecular_networking_molnetenhancer",
        {
            "network_edges_csv": str(network),
            "network_nodes_csv": str(network),
            "annotation_csv": str(annotations),
        },
        run_output_dir=str(tmp_path / "run"),
    )
    assert prepared["network_edges_csv"].endswith("fbmn_edges.csv")
    assert prepared["network_nodes_csv"].endswith("fbmn_nodes.csv")
    assert prepared["annotation_csv"].endswith(
        "differential_feature_table_library_match_clean&add.csv"
    )


def test_later_step_preserves_explicit_absolute_input_path():
    stages = adapt_massomics_plan(_plan([
        {"step_number": 1, "stage": "feature_detection", "tools": ["ms_preprocessing_xcms"],
         "output_filename": "features"},
        {"step_number": 2, "stage": "statistical_analysis", "tools": ["pre_statistics_qc_pipeline"],
         "input_filename": "/shared/features", "output_filename": "imputed"},
    ]), data_path="/input", registry=_registry(
        "ms_preprocessing_xcms", "pre_statistics_qc_pipeline"
    ))
    assert stages[1].parameters["input_dir"] == "/shared/features"


def test_later_step_chains_when_input_matches_previous_declared_output():
    stages = adapt_massomics_plan(_plan([
        {"step_number": 1, "stage": "data_conversion", "tools": ["msconvert"],
         "input_filename": "/input/raw", "output_filename": "/input/mzml"},
        {"step_number": 2, "stage": "feature_detection", "tools": ["ms_preprocessing_xcms"],
         "input_filename": "/input/mzml", "output_filename": "/input/peaks"},
    ]), data_path="/input/raw", registry=_registry(
        "convert_raw_to_mzml_msconvert", "ms_preprocessing_xcms"
    ))

    assert stages[1].parameters["input_dir"] == (
        ARTIFACT_URI_PREFIX + "__step_1_tool_1"
    )


def test_manifest_resolves_directory_and_unique_file(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    result_file = out / "result.csv"
    result_file.write_text("a\n1\n", encoding="utf-8")
    manifest = ArtifactManifest()
    manifest.publish(
        ["features.csv"], producer_stage="S1", tool_name="tool", output_dir=str(out),
        structured={"files_created": [{"path": "result.csv", "directory": str(out)}]},
    )

    assert manifest.resolve("artifact://features.csv", "input_dir") == str(out)
    assert manifest.resolve("artifact://features.csv", "input_csv") == str(result_file)


def test_manifest_resolves_corrected_table_among_official_auxiliary_files(tmp_path):
    result = tmp_path / "batch_effect_correction_metnormalizer_result.csv"
    auxiliary = tmp_path / "data_svr_normalization.csv"
    metadata = tmp_path / "sample.info.csv"
    for path in (result, auxiliary, metadata):
        path.write_text("feature_id,mz,rt_med,S1\nf1,100,60,42\n")
    manifest = ArtifactManifest()
    manifest.publish(["corrected"], producer_stage="batch_correction", tool_name="batch_effect_correction_metnormalizer",
                     output_dir=str(tmp_path), structured={"files_created": [
                         {"path": p.name, "directory": str(tmp_path)} for p in (auxiliary, metadata, result)]})
    assert manifest.resolve("artifact://corrected", "input_feature_table") == str(result)


def test_executor_publishes_then_resolves_artifact(tmp_path):
    manifest = ArtifactManifest()
    seen = []
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()

    async def fake_call(tool_name, params):
        seen.append(dict(params))
        output_dir = params["output_dir"]
        os.makedirs(output_dir, exist_ok=True)
        filename = ("feature_table.csv" if tool_name == "ms_preprocessing_xcms"
                    else "feature_table_filtered_imputed.csv")
        path = os.path.join(output_dir, filename)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("feature_id,mz,rt,S1\nf1,100.1,20.0,1\n")
        payload = {
            "tool": tool_name, "success": True,
            "files_created": [{"path": filename, "directory": output_dir,
                               "size_bytes": os.path.getsize(path), "is_empty": False}],
            "total_files": 1, "total_size_bytes": os.path.getsize(path),
            "csv_summaries": {filename: {"columns": ["feature_id", "mz", "rt", "S1"], "column_count": 4,
                                                "row_count": 1}},
            "summary_contents": {}, "metrics": {}, "warnings": [], "errors": [],
        }
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(payload))],
                               isError=False)

    stages = adapt_massomics_plan(_plan([
        {"step_number": 1, "stage": "feature_detection", "tools": ["ms_preprocessing_xcms"],
         "output_filename": "features"},
        {"step_number": 2, "stage": "statistical_analysis", "tools": ["pre_statistics_qc_pipeline"],
         "input_filename": "features", "output_filename": "imputed"},
    ]), data_path=str(raw_dir), registry=_registry(
        "ms_preprocessing_xcms", "pre_statistics_qc_pipeline"
    ))
    result = asyncio.run(execute_plan(
        stages,
        config=RunConfig(run_output_dir=str(tmp_path / "run"), artifact_manifest=manifest),
        call_tool=fake_call,
    ))

    assert [item.status for item in result.results] == ["success", "success"]
    assert seen[1]["input_dir"].endswith(
        "_abc_handoff/pre_statistics_qc_pipeline/stats"
    )
    assert os.path.isfile(os.path.join(seen[1]["input_dir"], "feature_table.csv"))
    assert {item["logical_name"] for item in result.artifact_manifest["artifacts"]} >= {
        "features", "imputed"
    }
    assert [stage.extra["module"] for stage in stages] == [
        "01_ms_preprocessing", "02_pre_statistics",
    ]
    records = {item["logical_name"]: item for item in result.artifact_manifest["artifacts"]}
    assert records["features"]["module"] == "01_ms_preprocessing"
    assert records["imputed"]["module"] == "02_pre_statistics"
    assert [item["module"] for item in result.stage_output_dirs] == [
        "01_ms_preprocessing", "02_pre_statistics",
    ]
    assert result.artifact_manifest["schema_version"] == 3


def test_adapter_rejects_module_selection_errors_before_tool_execution():
    document = {"goal": "g", "tool_selection_version": 1, "steps": [{
        "step_number": 1, "stage": "feature_detection", "mode": "comparison",
        "tools": ["ms_preprocessing_xcms", "ms_preprocessing_mzmine"], "output_filename": "features",
    }]}
    from plan.tool_decisions import refresh_tool_decisions

    refresh_tool_decisions(document)
    for decision in document["method_trace"]["tool_decisions"]:
        decision.update(decision_reason="Test fixture deliberately requests two feature extractors",
                        evidence_sufficiency="sufficient")
    with pytest.raises(ValueError, match="最多选择一个") as error:
        adapt_massomics_plan(document, data_path="/input/raw", registry=_live_registry(
            "ms_preprocessing_xcms", "ms_preprocessing_mzmine"))
    assert "tool_decision" not in str(error.value)


def test_adapter_keeps_catalog_submodule_and_checks_declared_module():
    from plan.tool_decisions import refresh_tool_decisions

    step = {"step_number": 1, "stage": "statistical_analysis",
            "module": "03_statistics", "tools": ["statistics_unsupervised_pca"],
            "output_filename": "statistics"}
    document = {"goal": "g", "tool_selection_version": 1, "steps": [step]}
    refresh_tool_decisions(document)
    decision = document["method_trace"]["tool_decisions"][0]
    decision.update(decision_reason="Test fixture selects PCA for unsupervised exploration",
                    evidence_sufficiency="sufficient")
    stages = adapt_massomics_plan(document,
                                 data_path="/input/features.csv",
                                 registry=_registry("statistics_unsupervised_pca"))
    assert stages[0].extra["module"] == "03_statistics"
    assert stages[0].extra["submodule"] == "unsupervised"
    step["module"] = "04_identification"
    with pytest.raises(ValueError, match="声明模块"):
        adapt_massomics_plan(document, data_path="/input/features.csv", registry={})


def test_plot_specs_are_normalized_and_require_chart_fields():
    specs = adapt_plot_specs({
        "goal": "plot",
        "steps": [],
        "plot_specs": [{
            "plot_id": "volcano-1",
            "chart_type": "volcano",
            "source_artifact": "differential_results",
            "field_mapping": {"x": "log2fc", "y": "adjusted_p", "label": "metabolite"},
            "transforms": ["y=-log10(y)"],
            "thresholds": {"adjusted_p": 0.05, "abs_log2_fc": 1.0},
            "output_file": "volcano.png",
        }],
    })

    assert specs[0]["plot_id"] == "volcano-1"
    assert specs[0]["source_step"] == 0
    with pytest.raises(ValueError, match="字段映射"):
        adapt_plot_specs({"goal": "bad", "steps": [], "plot_specs": [{
            "plot_id": "bad", "chart_type": "heatmap", "source_artifact": "table",
            "field_mapping": {"row": "feature"}, "output_file": "heatmap.png",
        }]})


@pytest.mark.parametrize("output_file", ["../escape.png", "/tmp/escape.png", "plot.svg"])
def test_plot_specs_reject_unsafe_output_paths(output_file):
    with pytest.raises(ValueError, match="PNG 文件名"):
        adapt_plot_specs({"goal": "bad", "steps": [], "plot_specs": [{
            "plot_id": "bad", "chart_type": "bar", "source_artifact": "table",
            "field_mapping": {"x": "name", "y": "value"}, "output_file": output_file,
        }]})


def test_plot_specs_reject_unknown_transform():
    with pytest.raises(ValueError, match="不支持的变换"):
        adapt_plot_specs({"goal": "bad", "steps": [], "plot_specs": [{
            "plot_id": "bad", "chart_type": "scatter", "source_artifact": "table",
            "field_mapping": {"x": "a", "y": "b"},
            "transforms": ["run arbitrary code"], "output_file": "scatter.png",
        }]})
