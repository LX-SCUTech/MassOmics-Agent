import copy

import pandas as pd

from agent_b.preflight import prepare_execution_plan
from src.massomics_adapter import adapt_massomics_plan
from src.tools.step8_statistical_analysis import _load_metadata


def _step(n, stage, tool, source, output):
    return dict(step_number=n, stage=stage, tools=[tool], input_filename=source,
                output_filename=output, description=tool, mode="sequential")


def test_qc_correction_binds_metadata_without_inserting_imputation(tmp_path):
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["s1", "s2", "qc1", "qc2", "qc3"],
                  "Group": ["A", "B", "QC", "QC", "QC"],
                  "is_qc": [False, False, True, True, True]}).to_csv(metadata, index=False)
    raw = tmp_path / "raw"
    raw.mkdir()
    for sample in ("s1", "s2", "qc1", "qc2", "qc3"):
        (raw / f"{sample}.raw").write_bytes(b"synthetic acquisition input")
    correction = _step(2, "batch_correction", "MetNormalizer", "features", "corrected")
    correction["tool_parameters"] = {"MetNormalizer": {"qc_column": "QC"}}
    source = {"goal": "test", "steps": [
        _step(1, "feature_detection", "MZMine-Pipeline", "raw", "features"),
        correction,
        _step(3, "statistical_analysis", "mixOmics", "corrected", "stats"),
    ], "visualizations": [{"source_step": 3, "chart_type": "pca", "name": "PCA"}]}
    original = copy.deepcopy(source)
    execution, changes = prepare_execution_plan(source, data_path=str(tmp_path / "raw"), metadata_path=str(metadata))
    assert source == original
    assert [s["stage"] for s in execution["steps"]] == [
        "feature_detection", "batch_correction", "statistical_analysis"]
    assert execution["steps"][1]["input_filename"] == "features"
    assert execution["steps"][2]["input_filename"] == "corrected"
    assert execution["steps"][1]["tool_parameters"]["MetNormalizer"]["qc_column"] == "is_qc"
    assert execution["visualizations"][0]["source_step"] == 3
    assert changes
    adapted = adapt_massomics_plan(execution, data_path=str(tmp_path / "raw"), metadata_path=str(metadata))
    for stage in adapted:
        if stage.tool in {"batch_effect_correction_metnormalizer",
                          "feature_filtering_and_missing_value_imputation_knn"}:
            assert stage.parameters["metadata_csv"] == str(metadata)


def test_statistical_metadata_excludes_explicit_controls(tmp_path):
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["a", "b", "q", "blank"], "Group": ["A", "B", "QC", "Blank"],
                  "SampleType": ["sample", "sample", "qc", "blank"]}).to_csv(metadata, index=False)
    assert _load_metadata(metadata)["Sample"].tolist() == ["a", "b"]


def test_existing_downstream_knn_keeps_explicit_order_and_consumers():
    source = {"goal": "test", "steps": [
        _step(1, "feature_detection", "MZMine-Pipeline", "raw", "features"),
        _step(2, "batch_correction", "MetNormalizer", "features", "corrected"),
        _step(3, "missing_value_imputation", "kNN", "corrected", "imputed"),
        _step(4, "statistical_analysis", "mixOmics", "imputed", "stats"),
        _step(5, "network_analysis", "FBMN", ["features", "imputed"], "network"),
    ]}
    execution, _ = prepare_execution_plan(source)
    assert [s["stage"] for s in execution["steps"]] == [
        "feature_detection", "batch_correction", "missing_value_imputation", "statistical_analysis",
        "network_analysis"]
    assert execution["steps"][1]["input_filename"] == "features"
    assert execution["steps"][2]["input_filename"] == "corrected"
    assert execution["steps"][3]["input_filename"] == "imputed"
    assert execution["steps"][4]["input_filename"] == ["features", "imputed"]
