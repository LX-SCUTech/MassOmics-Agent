"""Observable LC-MS feedback, donor scope and report joins on renamed data."""
import pandas as pd
import pytest

from plan.diagnostic import build_scientific_diagnostic
from plan.inspect_data import _scan_facts
from src.tool_quality import read_quality_summary
from src.tools.step6_missing_value_imputation import feature_filtering_and_missing_value_imputation_KNN_impl


def test_quality_summary_survives_run_summary_and_diagnostic(tmp_path):
    source = tmp_path / "xcms_quality_summary.txt"
    source.write_text("Peak width (rtmax-rtmin, s) quantiles: 0%=1 25%=2 50%=8.75 75%=10 100%=40\n"
                      "RT correction: median abs shift = 30.100s, max = 110.200s (n=20)\n"
                      "Features with matched MS2: 4 / 20 (20.0%)\n")
    metrics = read_quality_summary(source)
    from src.agent import build_run_summary
    summary = build_run_summary([{"tool": "x", "success": True, "result": {"metrics": metrics}}],
                                [], [], "goal", str(tmp_path))
    diagnostic = build_scientific_diagnostic(run_id="r", phase_id="p", artifacts=[], execution_summary=summary)
    assert diagnostic["quality_facts"]["peak_width"]["value"] == 8.75
    drift = diagnostic["quality_facts"]["rt_drift"]
    assert drift["value"]["median_abs_shift"] == 30.1
    assert "not residual" in drift["method"]
    assert diagnostic["quality_facts"]["ms2_pairing_rate"]["value"]["fraction"] == .2
    from_artifact = build_scientific_diagnostic(run_id="r", phase_id="p", artifacts=[str(source)])
    assert from_artifact["quality_facts"]["peak_width"]["unit"] == "seconds"
    assert not from_artifact["data_inventory"]["uninterpreted_artifacts"]["value"]


def test_actual_converted_acquisition_reaches_feedback(tmp_path):
    path = tmp_path / "arbitrary.mzML"
    path.write_text('<mzML><run startTimeStamp="2024-01-02T03:04:05Z"><spectrum>'
                    '<cvParam accession="MS:1000511" value="1"/>'
                    '<cvParam accession="MS:1000127"/><cvParam accession="MS:1000129"/>'
                    '</spectrum><spectrum><cvParam accession="MS:1000511" value="2"/>'
                    '</spectrum></run></mzML>')
    assert _scan_facts(str(path))["spectrum_counts"]["value"] == {"1": 1, "2": 1}
    diagnostic = build_scientific_diagnostic(run_id="r", phase_id="p", artifacts=[str(path)])
    assert diagnostic["data_inventory"]["polarity"]["value"] == ["negative"]
    acquired = diagnostic["data_inventory"]["converted_acquisition"][0]["scan_facts"]["acquisition_start"]
    assert acquired["value"] == "2024-01-02T03:04:05Z"


def test_gzip_acquisition_and_qc_alias_roles(tmp_path):
    import gzip

    path = tmp_path / "arbitrary.mzML.gz"
    with gzip.open(path, "wt") as handle:
        handle.write('<mzML><spectrum><cvParam accession="MS:1000511" value="1"/>'
                     '<cvParam accession="MS:1000130"/></spectrum></mzML>')
    metadata = tmp_path / "roles.csv"
    metadata.write_text("Sample,Group,SampleType\narbitrary,QC,Quality Control\n")
    diagnostic = build_scientific_diagnostic(run_id="r", phase_id="p", metadata_csv=str(metadata),
                                           artifacts=[str(path)])
    assert diagnostic["data_inventory"]["polarity"]["value"] == ["positive"]
    fact = diagnostic["data_inventory"]["converted_acquisition"][0]["scan_facts"]["spectrum_counts"]
    assert fact["unit"] == "spectra per MS level"
    assert fact["scope"]
    from plan.diagnostic import _sample_role_index
    assert _sample_role_index(str(metadata))[0] == {"arbitrary": "qc"}


def _inputs(tmp_path, frame):
    source = tmp_path / "input.csv"
    frame.to_csv(source, index=False)
    meta = tmp_path / "metadata.csv"
    meta.write_text("Sample,Group,SampleType\nA1,A,sample\nA2,A,sample\nB1,B,sample\nQ1,QC,QC\nQ2,QC,QC\n")
    return source, meta


def test_qc_is_not_a_donor_when_sample_only_selected(tmp_path):
    frame = pd.DataFrame({"feature_id": ["f1", "f2"], "mz": [100, 200], "rt_med": [1, 2],
                          "A1": [1, 10], "A2": [2, 20], "B1": [1.1, float("nan")],
                          "Q1": [1.1, 999], "Q2": [1.1, 999]})
    source, meta = _inputs(tmp_path, frame)
    results = {}
    for scope in ("all_nonblank", "sample_only"):
        target = tmp_path / scope
        feature_filtering_and_missing_value_imputation_KNN_impl(str(source), str(target),
            metadata_csv=str(meta), presence_filter=False, intensity_filter=False,
            background_ratio_filter=False, n_neighbors=1, neighbor_scope=scope)
        actual = pd.read_csv(target / "feature_table_filtered_imputed.csv").set_index("feature_id")
        results[scope] = actual.loc["f2", "B1"]
    assert results == {"all_nonblank": 999, "sample_only": 10}


def test_any_original_group_presence_preserves_specific_signal(tmp_path):
    frame = pd.DataFrame({"feature_id": ["common", "specific"], "mz": [100, 200], "rt_med": [1, 2],
                          "A1": [10, 20], "A2": [10, 20], "B1": [10, float("nan")],
                          "Q1": [10, 20], "Q2": [10, 20]})
    source, meta = _inputs(tmp_path, frame)
    counts = {}
    for scope in ("all_samples", "any_group"):
        target = tmp_path / scope
        feature_filtering_and_missing_value_imputation_KNN_impl(str(source), str(target),
            metadata_csv=str(meta), min_presence=.8, intensity_filter=False,
            background_ratio_filter=False, presence_scope=scope, impute_missing=False)
        counts[scope] = len(pd.read_csv(target / "feature_table_filtered_imputed.csv"))
    assert counts == {"all_samples": 1, "any_group": 2}


def test_qc_filter_uses_observed_values_before_imputation(tmp_path):
    frame = pd.DataFrame({"feature_id": ["stable", "unstable"], "mz": [100, 200], "rt_med": [1, 2],
                          "A1": [10, 10], "A2": [10, 10], "B1": [10, 10],
                          "Q1": [10, 1], "Q2": [10, 100]})
    source, meta = _inputs(tmp_path, frame)
    target = tmp_path / "filtered"
    feature_filtering_and_missing_value_imputation_KNN_impl(str(source), str(target),
        metadata_csv=str(meta), intensity_filter=False, background_ratio_filter=False, qc_rsd_max=.2)
    assert pd.read_csv(target / "feature_table_filtered_imputed.csv")["feature_id"].tolist() == ["stable"]


def test_standard_preprocessing_rejects_inactive_qc_zero_setting(tmp_path):
    with pytest.raises(ValueError, match="require explicit preprocessing_mode"):
        feature_filtering_and_missing_value_imputation_KNN_impl("unused", str(tmp_path), qc_zero_ratio_max=.2)


def test_explicit_background_subtraction_can_precede_knn_without_recipe(tmp_path):
    frame = pd.DataFrame({"feature_id": ["f1", "f2"], "mz": [100, 200], "rt_med": [1, 2],
                          "A1": [12, 20], "A2": [14, 22], "B1": [10, float("nan")],
                          "Q1": [12, 20], "Q2": [14, 22]})
    source, meta = _inputs(tmp_path, frame)
    target = tmp_path / "explicit"
    feature_filtering_and_missing_value_imputation_KNN_impl(str(source), str(target),
        metadata_csv=str(meta), background_subtract=2, presence_filter=False,
        intensity_filter=False, background_ratio_filter=False, neighbor_scope="sample_only", n_neighbors=1)
    actual = pd.read_csv(target / "feature_table_filtered_imputed.csv").set_index("feature_id")
    assert actual.loc["f1", "A1"] == 10
    assert actual.loc["f2", "B1"] == 18
    assert "Explicit constant background subtraction: 2" in (
        target / "feature_filtering_and_missing_value_imputation_summary.txt").read_text()


@pytest.mark.parametrize("input_layout", ["canonical", "ropls"])
def test_selected_candidates_include_original_group_direction_and_stats(tmp_path, input_layout):
    from agent_c.report_insights import collect_annotation_intersections
    stat = tmp_path / "stats"
    stat.mkdir()
    selected = pd.DataFrame({"Feature": ["001"], "VIP": [1.2], "pvalue": [.01]})
    selected.to_csv(stat / "vip_selected_features.csv", index=False)
    inputs = stat / ("_canonical_inputs" if input_layout == "canonical" else "_ropls_inputs")
    inputs.mkdir()
    feature_name = "statistical_input_features.csv" if input_layout == "canonical" else "ropls_features.csv"
    metadata_name = "statistical_input_metadata.csv" if input_layout == "canonical" else "ropls_metadata.csv"
    features = pd.DataFrame({"feature_id": ["001"], "mz": [100], "rt_med": [10],
                             "A1": [3], "B1": [1], "Q1": [100]})
    features.to_csv(inputs / feature_name, index=False)
    (inputs / metadata_name).write_text(
        "Sample,OriginalGroup,Role\nA1,GradeA,sample\nB1,GradeB,sample\nQ1,QC,qc\n")
    candidates = pd.DataFrame({"feature_id": ["001"], "match": ["L-Tyrosine"],
                               "ref_smiles": ["N[C@@H](Cc1ccc(O)cc1)C(O)=O"],
                               "query_precursor_mz": [182.081], "ref_precursor_mz": [182.0811], "score": [.95]})
    candidates.to_csv(tmp_path / "library_match_cosine_result.csv", index=False)
    out = tmp_path / "report"
    out.mkdir()
    result = collect_annotation_intersections(tmp_path, out)
    assert result["read_errors"] == []
    row = pd.read_csv(result["table"], dtype={"feature_id": str}).iloc[0]
    assert row["feature_id"] == "001"
    assert row["vip"] == 1.2
    assert row["highest_original_group"] == "GradeA"
    assert row["lowest_original_group"] == "GradeB"
    assert "mean_QC" not in row.index
    assert row["mean_GradeA"] == 3
    assert row["mean_GradeB"] == 1
    assert not any(column.endswith(("_x", "_y")) for column in row.index)
    assert row["chemical_class"]
    assert row["precursor_delta_ppm"] == pytest.approx(.5492, rel=.01)


def test_official_mzmine_inactive_parameter_rejected_before_execution():
    from plan.validate_tools import validate_plan

    plan = {"goal": "metabolomics", "steps": [{"step_number": 1, "stage": "feature_detection",
            "tools": ["MZMine-Pipeline"], "input_filename": "converted", "output_filename": "matrix",
            "tool_parameters": {"data_preprocessing_mzmine": {
                "workflow": "official", "min_height": 50000, "export_ms2": True}}}]}
    errors = validate_plan(plan, {"stage": "converted", "platform": "lcms"})
    branch = [row for row in errors if row.get("type") == "parameter_branch_contract"]
    assert len(branch) == 1
    assert branch[0]["original"] == ["min_height"]
    plan["steps"][0]["tool_parameters"]["data_preprocessing_mzmine"] = {
        "workflow": "official", "min_feature_height": 50000, "export_ms2": True}
    assert not [row for row in validate_plan(plan, {"stage": "converted", "platform": "lcms"})
                if row.get("type") == "parameter_branch_contract"]


def test_statistics_and_filter_audits_are_not_failed_or_zero_sample_matrices(tmp_path):
    decision = tmp_path / "feature_filtering_feature_decisions.csv"
    decision.write_text("feature_id,decision,reason\nf1,keep,retained\n")
    selected = tmp_path / "differential_feature_table.csv"
    selected.write_text("feature_id,mz,rt_med,vip,pvalue,padj\nf1,100,1,1.2,0.01,0.03\n")
    model = tmp_path / "plsda_metrics.csv"
    model.write_text("component,R2X,R2Y,Q2,pR2Y,pQ2\ncomp1,0.2,0.3,0.2,0.05,0.05\n")
    diagnostic = build_scientific_diagnostic(run_id="r", phase_id="model",
        artifacts=[str(decision), str(selected), str(model)])
    assert diagnostic["preprocessing_facts"]["feature_tables"] == []
    assert diagnostic["preprocessing_facts"]["decision_audits"][0]["facts"]["decision_counts"]["value"] == {"keep": 1}
    records = diagnostic["exploration_facts"]["statistical_outputs"]
    assert {row["role"] for row in records} == {"feature_statistics", "model_metrics"}
    metrics = next(row for row in records if row["role"] == "model_metrics")
    assert metrics["facts"]["component_metrics"]["value"][0]["R2Y"] == .3


def test_invalid_optional_library_smiles_remains_audited_without_stderr(capfd):
    from src.tools.step12_molecular_networking import _classify_by_smiles

    result = _classify_by_smiles("nan")
    assert result["smiles_valid"] is False
    assert result["rule_id"] == "invalid_smiles"
    assert capfd.readouterr().err == ""


def test_missing_external_reference_is_rejected_in_both_plan_contracts(tmp_path):
    from plan.validate_tools import validate_mcp_plan, validate_plan

    source = tmp_path / "custom_library.msp"
    plan = {"goal": "Annotate observed spectra", "steps": [{
        "step_number": 2, "stage": "library_matching", "tools": ["library_match_cosine"],
        "input_filename": "spectra", "output_filename": "annotation",
        "tool_parameters": {"library_match_cosine": {"reference_path": str(source)}}}]}
    for validate in (validate_plan, validate_mcp_plan):
        errors = [item for item in validate(plan) if item.get("type") == "external_reference_resource"]
        assert len(errors) == 1
        assert str(source) in errors[0]["note"]
        assert plan["steps"][0]["tool_parameters"]["library_match_cosine"]["reference_path"] == str(source)
    source.write_text("Name: example\nPrecursorMZ: 100\nNum Peaks: 1\n50 10\n")
    for validate in (validate_plan, validate_mcp_plan):
        assert not [item for item in validate(plan) if item.get("type") == "external_reference_resource"]


def test_preprocessing_mode_is_a_branch_not_a_transformation():
    from plan.planner import _format_param_with_domain
    from plan.validate_tools import UnsupportedToolParameterError, to_mcp_plan, validate_mcp_plan

    tool = "feature_filtering_and_missing_value_imputation_knn"
    payload = {"goal": "Handle missing values", "steps": [{"step_number": 1,
        "stage": "missing_value_imputation", "tools": [tool], "description": "Handle observed values",
        "input_filename": "features", "output_filename": "finite_features",
        "tool_parameters": {tool: {"preprocessing_mode": "log2"}}}]}
    with pytest.raises(UnsupportedToolParameterError, match="preprocessing_mode"):
        to_mcp_plan(payload)
    assert any("preprocessing_mode" in row.get("note", "") for row in validate_mcp_plan(payload))
    assert "standard | fixed_background_qc" in _format_param_with_domain([tool], "preprocessing_mode")
    for mode in ("standard", "fixed_background_qc"):
        payload["steps"][0]["tool_parameters"][tool]["preprocessing_mode"] = mode
        converted = to_mcp_plan(payload)
        assert converted["steps"][0]["tool_parameters"][tool]["preprocessing_mode"] == mode


def test_background_subtraction_boolean_cannot_become_intensity_one(tmp_path):
    from plan.param_domains import check_params_against_schema
    from src.tool_registry import get_tool_registry

    schema = get_tool_registry()["feature_filtering_and_missing_value_imputation_knn"]["params"]
    errors = check_params_against_schema(schema, {"background_subtract": True})
    assert errors and "background_subtract" in errors[0]
    assert not check_params_against_schema(schema, {"background_subtract": 1.0})
    assert not check_params_against_schema(schema, {"background_subtract": None})
    assert check_params_against_schema(schema, {"background_subtract": -2.0})
    assert not check_params_against_schema(schema, {"background_subtract": 0.0})
    with pytest.raises(ValueError, match="background_subtract"):
        feature_filtering_and_missing_value_imputation_KNN_impl("unused", str(tmp_path), background_subtract=True)
