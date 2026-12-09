import copy

import pandas as pd
import pytest

from agent_b.preflight import prepare_execution_plan
from src.massomics_adapter import adapt_massomics_plan
from src.tools.step8_statistical_analysis import _load_metadata


def _step(n, stage, tool, source, output):
    return dict(step_number=n, stage=stage, tools=[tool], input_filename=source,
                output_filename=output, description=tool, mode="sequential")


def _inputs(tmp_path):
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["qc1", "s1", "qc2", "s2", "qc3"],
                  "Group": ["QC", "A", "QC", "B", "QC"],
                  "SampleType": ["qc", "sample", "qc", "sample", "qc"],
                  "is_qc": [True, False, True, False, True],
                  "InjectionOrder": [1, 2, 3, 4, 5]}).to_csv(metadata, index=False)
    data = tmp_path / "mzml"
    data.mkdir()
    for sample in ("s1", "s2", "qc1", "qc2", "qc3"):
        (data / f"{sample}.mzML").write_text("synthetic acquisition input")
    return data, metadata


def _current_plan():
    feature = _step(1, "feature_detection", "ms_preprocessing_xcms", "mzml", "features")
    feature["tool_parameters"] = {"ms_preprocessing_xcms": {"parameters": {"extract_ms2": True}}}
    correction = _step(2, "statistical_analysis", "pre_statistics_qc_pipeline", "features", "corrected")
    correction["tool_parameters"] = {"pre_statistics_qc_pipeline": {"contrast_id": "A_vs_B"}}
    statistics = _step(3, "statistical_analysis", "statistics_supervised_pls_da", "corrected", "stats")
    statistics["tool_parameters"] = {"statistics_supervised_pls_da": {"parameters": {}}}
    return {"goal": "test", "steps": [feature, correction, statistics],
            "visualizations": [{"source_step": 3, "chart_type": "plsda", "name": "PLS-DA"}]}


def test_qc_correction_binds_metadata_without_inserting_imputation(tmp_path):
    data, metadata = _inputs(tmp_path)
    source = _current_plan()
    original = copy.deepcopy(source)
    execution, changes = prepare_execution_plan(source, data_path=str(data), metadata_path=str(metadata))
    assert source == original
    assert [s["tools"] for s in execution["steps"]] == [
        ["ms_preprocessing_xcms"], ["pre_statistics_qc_pipeline"], ["statistics_supervised_pls_da"]]
    assert [s["step_number"] for s in execution["steps"]] == [1, 2, 3]
    assert execution["steps"][1]["input_filename"] == "features"
    assert execution["steps"][2]["input_filename"] == "corrected"
    assert execution["visualizations"] == source["visualizations"]
    assert not any(change.get("type") == "insert_step" for change in changes)
    adapted = adapt_massomics_plan(execution, data_path=str(data), metadata_path=str(metadata))
    assert [stage.tool for stage in adapted] == [
        "ms_preprocessing_xcms", "pre_statistics_qc_pipeline", "statistics_supervised_pls_da"]
    for stage in adapted[1:]:
        assert stage.parameters["metadata_csv"] == str(metadata)
    assert adapted[1].parameters["contrast_id"] == "A_vs_B"


def test_statistical_metadata_excludes_explicit_controls(tmp_path):
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["a", "b", "q", "blank"], "Group": ["A", "B", "QC", "Blank"],
                  "SampleType": ["sample", "sample", "qc", "blank"]}).to_csv(metadata, index=False)
    assert _load_metadata(metadata)["Sample"].tolist() == ["a", "b"]


def test_current_recipe_keeps_explicit_order_and_consumers(tmp_path):
    data, metadata = _inputs(tmp_path)
    source = _current_plan()
    network = _step(4, "library_matching", "identification_gnps", "features", "network")
    network["tool_parameters"] = {"identification_gnps": {"operation": "classical_network"}}
    source["steps"].append(network)
    original = copy.deepcopy(source)
    execution, changes = prepare_execution_plan(source, data_path=str(data), metadata_path=str(metadata))
    assert source == original
    assert [s["tools"] for s in execution["steps"]] == [s["tools"] for s in source["steps"]]
    assert [s["input_filename"] for s in execution["steps"]] == ["mzml", "features", "corrected", "features"]
    assert [s["output_filename"] for s in execution["steps"]] == ["features", "corrected", "stats", "network"]
    assert [s["step_number"] for s in execution["steps"]] == [1, 2, 3, 4]
    assert execution["visualizations"] == original["visualizations"]
    assert not any(change.get("type") == "insert_step" for change in changes)
    adapted = adapt_massomics_plan(execution, data_path=str(data), metadata_path=str(metadata))
    assert adapted[-1].tool == "identification_gnps"
    assert adapted[-1].parameters["operation"] == "classical_network"


def test_private_qc_helper_preserves_legacy_knn_order_but_public_gate_rejects_it():
    # Direct helper proof only: these retired tools are not a public execution route.
    from agent_b.preflight import _prepare_qc_correction

    source = {"goal": "test", "steps": [
        _step(1, "feature_detection", "ms_preprocessing_xcms", "mzml", "features"),
        _step(2, "batch_correction", "MetNormalizer", "features", "corrected"),
        _step(3, "missing_value_imputation", "kNN", "corrected", "imputed"),
        _step(4, "statistical_analysis", "statistics_supervised_pls_da", "imputed", "stats"),
    ], "visualizations": [{"source_step": 4, "chart_type": "plsda", "name": "PLS-DA"}]}
    original = copy.deepcopy(source)
    changes = _prepare_qc_correction(source["steps"], "")
    assert source == original
    assert [s["input_filename"] for s in source["steps"]] == ["mzml", "features", "corrected", "imputed"]
    assert changes == [{"type": "defer_boundary_check", "tool": "MetNormalizer",
                        "check": "correction_input_finiteness",
                        "reason": "correction_input_not_materialized_at_preflight",
                        "on_failure": "return_to_agent_no_implicit_zero_fill"}]
    with pytest.raises(ValueError, match="MetNormalizer"):
        prepare_execution_plan(source)
    assert source == original
    standalone = {"goal": "test", "steps": [source["steps"][2]]}
    with pytest.raises(ValueError, match="kNN"):
        prepare_execution_plan(standalone)
    assert standalone["steps"] == [original["steps"][2]]
