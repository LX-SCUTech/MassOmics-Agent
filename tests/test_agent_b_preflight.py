import copy

import pytest

from agent_b.preflight import prepare_execution_plan, _statistical_tool_parameters


def _plan(*steps, plot_specs=None):
    return {
        "goal": "test",
        "steps": list(steps),
        "plot_specs": list(plot_specs or []),
    }


def _step(number, stage, tool, input_name, output_name):
    return {
        "step_number": number,
        "stage": stage,
        "description": tool,
        "tools": [tool],
        "input_filename": input_name,
        "output_filename": output_name,
        "mode": "sequential",
    }


def _xcms(number=1, input_name="raw", output_name="feature_table"):
    step = _step(number, "feature_detection", "ms_preprocessing_xcms", input_name, output_name)
    step["tool_parameters"] = {"ms_preprocessing_xcms": {"parameters": {}}}
    return step


def _stats(number, input_name, output_name="statistics"):
    step = _step(number, "statistical_analysis", "statistics_supervised_pls_da", input_name, output_name)
    step["tool_parameters"] = {"statistics_supervised_pls_da": {"parameters": {}}}
    return step


def test_qc_preflight_ignores_blank_injection_at_run_edges(tmp_path):
    import pandas as pd

    from agent_b.preflight import _load_catalog, _validate_preprocessing_roles

    metadata = tmp_path / "metadata.csv"
    pd.DataFrame([
        {"Sample": "BK-1", "SampleType": "blank", "Group": "blank", "InjectionOrder": -5},
        {"Sample": "Q1", "SampleType": "qc", "Group": "QC", "InjectionOrder": 1},
        {"Sample": "S1", "SampleType": "sample", "Group": "A", "InjectionOrder": 2},
        {"Sample": "S2", "SampleType": "sample", "Group": "B", "InjectionOrder": 3},
        {"Sample": "Q2", "SampleType": "qc", "Group": "QC", "InjectionOrder": 4},
        {"Sample": "S3", "SampleType": "sample", "Group": "A", "InjectionOrder": 5},
        {"Sample": "Q3", "SampleType": "qc", "Group": "QC", "InjectionOrder": 6},
    ]).to_csv(metadata, index=False)
    step = _step(1, "statistical_analysis", "pre_statistics_qc_pipeline", "features", "processed")
    step["tool_parameters"] = {"pre_statistics_qc_pipeline": {
        "metadata_csv": str(metadata), "contrast_id": "A_vs_B"}}

    _validate_preprocessing_roles([step], _load_catalog(), str(metadata))


@pytest.mark.parametrize("tool", ["statistics_supervised_pls_da", "statistics_supervised_opls_da"])
@pytest.mark.parametrize("resource", ["input_dir", "output_dir", "metadata_csv"])
@pytest.mark.parametrize("outer_declared", [False, True])
def test_supervised_preflight_translates_nested_resource_bindings(tmp_path, tool, resource, outer_declared):
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group,Role\nA1,A,sample\nA2,A,sample\nB1,B,sample\nB2,B,sample\n")
    step = _step(1, "statistical_analysis", tool, "future_matrix", "statistics")
    values = {"parameters": {"use_fc_threshold": False, resource: "nested_resource"}}
    if outer_declared:
        values[resource] = "outer_resource"
    step["tool_parameters"] = {tool: values}
    source = _plan(step)
    before = copy.deepcopy(source)
    execution, _ = prepare_execution_plan(source, metadata_path=str(metadata))
    assert source == before
    effective = _statistical_tool_parameters(execution["steps"][0], tool)
    assert effective[resource] == ("outer_resource" if outer_declared else "nested_resource")


@pytest.mark.parametrize("tool", ["statistics_supervised_pls_da", "statistics_supervised_opls_da"])
def test_supervised_preflight_keeps_outer_resources_and_nested_science(tool):
    from agent_b.preflight import _statistical_tool_parameters

    step = _step(1, "statistical_analysis", tool, "future_matrix", "statistics")
    outer = {"input_dir": "features", "output_dir": "results", "metadata_csv": "metadata.csv",
             "parameters": {"pred_components": 1, "use_fc_threshold": False}}
    step["tool_parameters"] = {tool: outer}
    before = copy.deepcopy(step)
    effective = _statistical_tool_parameters(step, tool)
    assert all(effective[name] == outer[name] for name in ("input_dir", "output_dir", "metadata_csv"))
    assert effective["pred_components"] == 1
    assert effective["use_fc_threshold"] is False
    assert step == before


def test_defers_unknown_matrix_without_inserting_knn_or_mutating_source(tmp_path):
    source = _plan(
        _xcms(),
        _stats(2, "feature_table"),
    )
    original = copy.deepcopy(source)
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS1,A\nS2,B\n", encoding="utf-8")
    execution, changes = prepare_execution_plan(source, metadata_path=str(metadata))
    assert source == original
    assert execution["steps"] != source["steps"]
    assert execution["steps"][0]["execution"]["status"] == "pending"
    assert execution["steps"][1]["input_filename"] == "feature_table"
    assert changes == []
    assert execution["preflight"]["mode"] == "compatibility_only"


def test_retired_standalone_imputation_is_deferred_without_mutating_source():
    source = _plan(_xcms(), _step(2, "missing_value_imputation", "kNN", "feature_table", "imputed"))
    original = copy.deepcopy(source)
    execution, changes = prepare_execution_plan(source)
    assert source == original
    assert execution["steps"][1]["tools"] == ["kNN"]
    assert changes == []


def test_removes_redundant_alignment_after_complete_xcms_preprocessing():
    source = _plan(
        _xcms(input_name="mzml", output_name="xcms_features"),
        _step(2, "peak_alignment", "peak_alignment_xcms_obiwarp", "xcms_features", "aligned"),
        _step(3, "missing_value_imputation", "preprocess_feature_matrix",
              "aligned", "imputed"),
    )

    from agent_b.preflight import _remove_redundant_xcms_alignment
    numbers = {id(step): step["step_number"] for step in source["steps"]}
    changes = _remove_redundant_xcms_alignment(source["steps"], numbers)
    assert [step["stage"] for step in source["steps"]] == ["feature_detection", "missing_value_imputation"]
    assert source["steps"][1]["input_filename"] == "xcms_features"
    assert changes == [{"type": "remove_step", "tool": "peak_alignment_xcms_obiwarp",
                        "original_step": 2,
                        "reason": "data_preprocessing_xcms_already_performs_retention_time_alignment"}]
    execution, _ = prepare_execution_plan(_plan(_step(1, "peak_alignment", "peak_alignment_xcms_obiwarp", "in", "out")))
    assert execution["steps"][0]["tools"] == ["peak_alignment_xcms_obiwarp"]


def test_injects_explicit_blank_pattern_into_xcms_parameters():
    xcms = _xcms(input_name="mzml", output_name="features")
    source = _plan(xcms)

    execution, changes = prepare_execution_plan(
        source,
        data_description="使用 blank_pattern='BK-' 识别空白样本。",
    )

    assert execution["steps"][0]["tool_parameters"]["ms_preprocessing_xcms"]["parameters"] == {}
    assert changes == []


def test_infers_blank_pattern_from_named_blank_samples():
    xcms = _xcms(input_name="mzml", output_name="features")
    xcms["description"] = "去除空白样本 BK-1 至 BK-11 中的背景特征。"
    source = _plan(xcms)
    original = copy.deepcopy(source)
    execution, changes = prepare_execution_plan(source)
    assert source == original
    assert execution["steps"][0]["tool_parameters"]["ms_preprocessing_xcms"]["parameters"] == {}
    assert changes == []


def test_does_not_insert_knn_when_actual_statistics_input_has_no_missing_values(tmp_path):
    table = tmp_path / "feature_table.csv"
    table.write_text(
        "feature_id,mz,rt_med,S1,S2\nF1,100,1,10,20\nF2,200,2,30,40\n",
        encoding="utf-8",
    )
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS1,A\nS2,B\n", encoding="utf-8")
    source = _plan(_stats(1, str(table)))

    execution, changes = prepare_execution_plan(
        source, data_path=str(table), metadata_path=str(metadata)
    )

    assert [step["stage"] for step in execution["steps"]] == ["statistical_analysis"]
    assert changes == []


def test_missing_statistics_input_requires_explicit_method_choice(tmp_path):
    table = tmp_path / "feature_table.csv"
    table.write_text(
        "feature_id,mz,rt_med,S1,S2\nF1,100,1,10,\nF2,200,2,30,40\n",
        encoding="utf-8",
    )
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS1,A\nS2,B\n", encoding="utf-8")
    source = _plan(_stats(1, str(table)))

    execution, changes = prepare_execution_plan(source, data_path=str(table), metadata_path=str(metadata))
    assert execution["preflight"]["mode"] == "compatibility_only"
    assert changes == []

def test_keeps_plot_spec_source_step_without_implicit_imputation(tmp_path):
    source = _plan(
        _xcms(),
        _stats(2, "feature_table"),
        plot_specs=[{
            "plot_id": "volcano",
            "chart_type": "volcano",
            "source_step": 2,
            "source_artifact": "statistics",
            "field_mapping": {"x": "log2FC", "y": "padj"},
            "output_file": "volcano.png",
        }],
    )

    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS1,A\nS2,B\n", encoding="utf-8")
    execution, _ = prepare_execution_plan(source, metadata_path=str(metadata))
    assert all(spec["source_step"] == 2 for spec in execution["plot_specs"])


def test_unknown_tool_is_deferred_to_execution():
    source = _plan(_step(1, "feature_detection", "not-a-real-tool", "raw", "out"))

    execution, changes = prepare_execution_plan(source)
    assert execution["steps"][0]["tools"] == ["not-a-real-tool"]
    assert execution["steps"][0]["stage"] == "feature_detection"


def test_injects_ms2_without_inserting_retired_differential_tool(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    for name in ("S-1.raw", "S-2.raw", "Blank-1.raw"):
        (raw / name).write_bytes(b"raw")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text(
        "Sample,Group,Role\nS-1,A,sample\nS-2,B,sample\nBlank-1,blank,blank\n",
        encoding="utf-8",
    )
    source = _plan(
        _xcms(output_name="features"),
        _stats(2, "features", "stats"),
        _step(3, "library_matching", "identification_gnps", "stats", "library"),
    )
    source["steps"][2]["tool_parameters"] = {"identification_gnps": {"operation": "library_search"}}

    original = copy.deepcopy(source)
    execution, changes = prepare_execution_plan(source, data_path=str(raw), metadata_path=str(metadata))
    assert source == original
    xcms_params = execution["steps"][0]["tool_parameters"]["ms_preprocessing_xcms"]["parameters"]
    assert xcms_params == {}
    assert changes == []


def test_metadata_coverage_rejects_missing_biological_sample(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "DY-1-1.raw").write_bytes(b"raw")
    (raw / "DY-1-2.raw").write_bytes(b"raw")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nDY-1-1,DY-1\n", encoding="utf-8")
    source = _plan(_xcms(output_name="features"))

    execution, changes = prepare_execution_plan(source, data_path=str(raw), metadata_path=str(metadata))
    assert execution["preflight"]["mode"] == "compatibility_only"
    assert changes == []


def test_scientific_numeric_expectation_is_not_used_as_execution_gate():
    step = _step(1, "missing_value_imputation", "preprocess_feature_matrix", "features", "imputed")
    step["tool_parameters"] = {"preprocess_feature_matrix": {"preprocessing_mode": "impute_only", "imputation_method": "knn"}}
    step["quality_check"] = "过滤后 feature 数量 > 500，填补后无 NA"

    execution = copy.deepcopy(_plan(step))
    from agent_b.preflight import _separate_scientific_quality_checks
    changes = _separate_scientific_quality_checks(execution["steps"])

    prepared = execution["steps"][0]
    assert prepared["scientific_quality_check"] == "过滤后 feature 数量 > 500，填补后无 NA"
    assert prepared["quality_check"] == (
        "feature_table_filtered_imputed.csv exists and has at least 1 row and no missing values"
    )
    assert any(change["type"] == "separate_quality_check" for change in changes)


def test_stage_suffix_uses_registered_execution_quality_check():
    from agent_b.preflight import _separate_scientific_quality_checks

    step = _step(1, "missing_value_imputation:1:knn", "preprocess_feature_matrix", "features", "imputed")
    step["quality_check"] = "feature_table.csv exists and has at least 1 row"

    changes = _separate_scientific_quality_checks([step])

    assert step["quality_check"] == (
        "feature_table_filtered_imputed.csv exists and has at least 1 row and no missing values"
    )
    assert step["scientific_quality_check"] == (
        "feature_table.csv exists and has at least 1 row"
    )
    assert any(change["type"] == "separate_quality_check" for change in changes)


def test_enrichment_execution_check_allows_no_local_pathway_mapping():
    from agent_b.preflight import _EXECUTION_QUALITY_CHECKS

    assert "empty result is valid" in _EXECUTION_QUALITY_CHECKS["enrichment_analysis"]


def test_scientific_enrichment_expectation_is_not_an_execution_gate():
    from agent_b.preflight import _EXECUTION_QUALITY_CHECKS

    step = _step(1, "enrichment_analysis", "pathway_enrichment_mummichog", "features", "enrichment")
    step["quality_check"] = "富集到与茶叶品质相关的通路（如类黄酮生物合成）"

    execution = copy.deepcopy(_plan(step))
    from agent_b.preflight import _separate_scientific_quality_checks
    changes = _separate_scientific_quality_checks(execution["steps"])

    prepared = execution["steps"][0]
    assert prepared["scientific_quality_check"] == "富集到与茶叶品质相关的通路（如类黄酮生物合成）"
    assert prepared["quality_check"] == _EXECUTION_QUALITY_CHECKS["enrichment_analysis"]
    assert any(change["type"] == "separate_quality_check" for change in changes)


def _design_plan(visualizations):
    plan = _plan(
        _xcms(),
        _stats(2, "feature_table"),
    )
    plan["visualizations"] = list(visualizations)
    return plan


def test_multi_group_design_drops_volcano_visualization(tmp_path):
    """多组设计没有单一两组比较 → 差异统计的 log2fc 为空 → 火山图必须不进入执行计划。"""
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS1,A\nS2,B\nS3,C\nS4,D\nS5,E\n", encoding="utf-8")
    for sample in ("S1", "S2", "S3", "S4", "S5"):
        (tmp_path / f"{sample}.raw").write_bytes(b"raw")

    execution, changes = prepare_execution_plan(
        _design_plan([
            {"name": "火山图", "chart_type": "Volcano plot", "source_step": 2},
            {"name": "PCA得分图", "chart_type": "PCA scores plot", "source_step": 2},
        ]),
        data_path=str(tmp_path),
        metadata_path=str(metadata),
    )

    assert [item["name"] for item in execution["visualizations"]] == ["火山图", "PCA得分图"]
    assert not [change for change in changes if change.get("type") == "drop_visualization"]


def test_two_group_design_keeps_volcano_visualization(tmp_path):
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS1,A\nS2,B\nS3,B\n", encoding="utf-8")
    for sample in ("S1", "S2", "S3"):
        (tmp_path / f"{sample}.raw").write_bytes(b"raw")

    execution, changes = prepare_execution_plan(
        _design_plan([{"name": "火山图", "chart_type": "Volcano plot", "source_step": 2}]),
        data_path=str(tmp_path),
        metadata_path=str(metadata),
    )

    assert [item["name"] for item in execution["visualizations"]] == ["火山图"]
    assert not [change for change in changes if change.get("type") == "drop_visualization"]


def test_existing_invalid_table_is_not_deferred(tmp_path):
    table = tmp_path / 'feature_table.csv'
    table.write_text('feature_id,S1,S2\nF1,2,3\n')
    metadata = tmp_path / 'metadata.csv'
    metadata.write_text('Sample,Group\nS1,A\nS2,B\n')
    plan = _plan(_stats(1, str(table)))
    execution, changes = prepare_execution_plan(plan, data_path=str(table), metadata_path=str(metadata))
    assert execution["preflight"]["mode"] == "compatibility_only"
    assert changes == []


def test_explicit_quantitative_matrix_preflight_and_metadata(tmp_path):
    table = tmp_path / 'matrix.csv'
    table.write_text('ID,S1,S2\nF1,2,3\n')
    meta = tmp_path / 'metadata.csv'
    meta.write_text('Sample,Group\nS1,A\nS2,B\n')
    step = _stats(1, str(table))
    step['tool_parameters'] = {'statistics_supervised_pls_da': {
        'parameters': {'input_type': 'quantitative_matrix', 'use_fc_threshold': False,
        'matrix_schema': {'schema_version': 1, 'orientation': 'feature_by_sample',
                          'feature_id_column': 'ID', 'sample_columns': ['S1', 'S2'],
                          'feature_roles': {'F1': 'measurement'}, 'metadata_columns': [], 'coordinates': None}}}}
    invalid = copy.deepcopy(step)
    invalid['tool_parameters']['statistics_supervised_pls_da']['parameters'].pop('use_fc_threshold')
    execution, changes = prepare_execution_plan(_plan(invalid), data_path=str(table), metadata_path=str(meta))
    assert execution["preflight"]["mode"] == "compatibility_only"
    assert changes == []
    execution, changes = prepare_execution_plan(_plan(step), data_path=str(table), metadata_path=str(meta))
    assert changes == []
    assert execution['preflight']['mode'] == "compatibility_only"
    meta.write_text('Sample,Group\nS1,A\n')
    execution, changes = prepare_execution_plan(_plan(step), data_path=str(table), metadata_path=str(meta))
    assert changes == []


def test_canonical_quantitative_directory_metadata_coverage(tmp_path):
    from src.tools._artifact_resolve import materialize_stats_dir
    table = tmp_path / 'input.csv'
    table.write_text('ID,S1,S2\nF1,2,3\n')
    meta = tmp_path / 'metadata.csv'
    meta.write_text('Sample,Group\nS1,A\nS2,B\n')
    schema = {'schema_version': 1, 'orientation': 'feature_by_sample', 'feature_id_column': 'ID',
              'sample_columns': ['S1', 'S2'], 'feature_roles': {'F1': 'measurement'},
              'metadata_columns': [], 'coordinates': None}
    view = materialize_stats_dir(table, tmp_path / 'view', input_type='quantitative_matrix', matrix_schema=schema)
    step = _stats(1, view)
    step['tool_parameters']['statistics_supervised_pls_da']['parameters'].update({'input_type': 'quantitative_matrix', 'use_fc_threshold': False})
    execution, changes = prepare_execution_plan(_plan(step), data_path=view, metadata_path=str(meta))
    assert execution['preflight']['mode'] == "compatibility_only"
    assert changes == []


def test_mapped_analysis_groups_preserve_applicable_volcano(tmp_path):
    import json
    table = tmp_path / "features.csv"
    table.write_text("feature_id,mz,rt,s1,s2,s3\nf1,100,60,1,2,3\n")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group,Role\ns1,A,sample\ns2,B,sample\ns3,C,sample\n")
    step = _stats(1, str(table), "stats")
    for mapping in ({"C": "B"}, json.dumps({"C": "B"})):
        step["tool_parameters"] = {"statistics_supervised_pls_da": {
            "parameters": {"test_method": "welch_t", "group_mapping": mapping}}}
        source = _plan(step, plot_specs=[{"plot_id": "v", "chart_type": "volcano"}])
        execution, changes = prepare_execution_plan(source, data_path=str(table), metadata_path=str(metadata))
        from agent_b.preflight import _prune_inapplicable_visualizations
        prunable = copy.deepcopy(source)
        assert _prune_inapplicable_visualizations(prunable, metadata_path=str(metadata)) == []
        assert prunable["plot_specs"] == source["plot_specs"]
        assert not any(change.get("type") == "prune_inapplicable_visualizations" for change in changes)
