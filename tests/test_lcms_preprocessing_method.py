"""LC-MS 前处理与 Agent B 边界回归测试（阶段二 2-4）。

覆盖：
  - step6 SI 前处理（lcms_preprocessing_si_impl）：按 metadata 列名映射 sample/QC/blank、
    固定背景扣除、负值置零、删全零、QC 零值比例严格 <、排 blank、不填补、逐 feature 原因、
    NA/Inf 明确拒绝；
  - step6 KNN 工具：背景比值/检出/强度/填补四个开关可独立关闭，默认兼容既有方法，
    全 NA 不再静默置 0（需显式 all_na_policy）；
  - agent_b/preflight：有限矩阵不自动追加 kNN/过滤，未生成矩阵延迟边界检查，
    缺失/非有限值交回 Agent（不静默填 0）；
  - step7 MetNormalizer：真实 metNor 后端与 SI 参数（minfrac/optimization/threads）可配置。

实现定位:
  src/tools/step6_missing_value_imputation.py
  src/tools/step7_batch_effect_correction.py
  agent_b/preflight.py
"""

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("sklearn")

from src.tools.step6_missing_value_imputation import (  # noqa: E402
    feature_filtering_and_missing_value_imputation_KNN_impl,
    lcms_preprocessing_si_impl,
)


# ===================== helpers =====================


@pytest.mark.parametrize('constant', [-2.0, True])
def test_fixed_background_rejects_addition_and_boolean_before_reading_input(tmp_path, constant):
    with pytest.raises(ValueError, match='background_subtract'):
        lcms_preprocessing_si_impl('unused', str(tmp_path), 'unused_metadata.csv', background_subtract=constant)

def _write_csv(path, columns, rows):
    pd.DataFrame(rows, columns=columns).to_csv(path, index=False)


def test_metnormalizer_correlated_predictors_do_not_require_injection_order():
    from src.tools.step7_batch_effect_correction import _validate_metnormalizer_input
    columns = ['q1', 'q2', 'q3', 's1', 's2']
    frame = pd.DataFrame([[1., 2., 3., 4., 5.], [2., 4., 6., 8., 10.]], columns=columns)
    samples = [{'sample': name, 'is_qc': i < 3, 'annotated': True, 'injection': None}
               for i, name in enumerate(columns)]
    _validate_metnormalizer_input(frame, columns, samples, multiple=5)
    with pytest.raises(ValueError, match='真实、有限且唯一的进样顺序'):
        _validate_metnormalizer_input(frame, columns, samples, multiple=1)


def test_finite_qc_detection_is_not_zero_intensity_ratio_even_with_five_qcs(tmp_path):
    qc_names = [f'q{i}' for i in range(5)]
    source = tmp_path / 'feature_table.csv'
    metadata = tmp_path / 'metadata.csv'
    pd.DataFrame({'feature_id': ['zero_qcs', 'positive_qcs'], 'mz': [100., 101.],
                  'rt_med': [1., 2.], 's1': [2000., 2200.], 's2': [2300., 2500.],
                  **{name: [0., 3000.] for name in qc_names}, 'blank': [0., 0.]}).to_csv(source, index=False)
    pd.DataFrame({'Sample': ['s1', 's2', *qc_names, 'blank'],
                  'SampleType': ['sample', 'sample', *(['qc'] * 5), 'blank']}).to_csv(metadata, index=False)
    standard, fixed = tmp_path / 'standard', tmp_path / 'fixed'
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(source), str(standard), metadata_csv=str(metadata),
        presence_filter=False, intensity_filter=False, background_ratio_filter=False,
        impute_missing=False, qc_detection_min=.9, qc_measurement_basis='legacy_finite')
    lcms_preprocessing_si_impl(str(source), str(fixed), str(metadata),
                              background_subtract=0., qc_zero_ratio_max=.1)
    assert 'zero_qcs' in set(pd.read_csv(standard / 'feature_table_filtered_imputed.csv')['feature_id'])
    assert 'zero_qcs' not in set(pd.read_csv(fixed / 'feature_table_lcms_preprocessed.csv')['feature_id'])


def _read_decisions(path):
    return pd.read_csv(path)


# ===================== 1. SI 前处理 =====================

def _si_fixture(tmp_path):
    input_csv = tmp_path / "feature_table.csv"
    _write_csv(
        input_csv,
        ["feature_id", "mz", "rt_med", "s1", "s2", "qc1", "qc2", "blank1"],
        [
            # 减 1000 后无 0：保留
            ["keep", 100.0, 1.0, 1500.0, 1600.0, 1550.0, 1520.0, 1200.0],
            # s2 减后为负 → 置 0；sample+QC 非全零 → 保留
            ["negzero", 101.0, 1.1, 1200.0, 800.0, 1500.0, 1500.0, 1000.0],
            # sample+QC 减后全为 0 → 删全零
            ["allzero", 102.0, 1.2, 1000.0, 900.0, 1000.0, 1000.0, 50.0],
            # QC 零值比例 1/2=0.5 ≥ 0.1 → 排除
            ["qczero", 103.0, 1.3, 1100.0, 1100.0, 1000.0, 1200.0, 100.0],
            # QC 无 0 → 保留
            ["qc_ok", 104.0, 1.4, 1300.0, 1300.0, 1400.0, 1400.0, 0.0],
        ],
    )
    metadata_csv = tmp_path / "metadata.csv"
    _write_csv(
        metadata_csv,
        ["Sample", "SampleType"],
        [
            ["s1.raw", "Sample"], ["s2.raw", "Sample"],
            ["qc1.raw", "QC"], ["qc2.raw", "QC"],
            ["blank1.raw", "Blank"],
        ],
    )
    return input_csv, metadata_csv


def test_si_preprocessing_applies_paper_rules_and_records_reasons(tmp_path):
    input_csv, metadata_csv = _si_fixture(tmp_path)
    output = tmp_path / "out"
    lcms_preprocessing_si_impl(
        str(input_csv), str(output), str(metadata_csv),
        background_subtract=1000.0, qc_zero_ratio_max=0.1,
    )
    result = pd.read_csv(output / "feature_table_lcms_preprocessed.csv")
    assert result["feature_id"].tolist() == ["keep", "negzero", "qc_ok"]
    # 排 blank：blank 列不进入输出
    assert "blank1" not in result.columns
    assert not any(str(c).startswith("datafile:") for c in result.columns)
    # 负值置零
    assert result.loc[result.feature_id == "negzero", "s2"].iloc[0] == 0.0
    # 固定背景扣除
    assert result.loc[result.feature_id == "keep", "s1"].iloc[0] == 500.0
    assert result.loc[result.feature_id == "keep", "qc1"].iloc[0] == 550.0
    # 不填补：输出无 NaN
    sample_cols = ["s1", "s2", "qc1", "qc2"]
    assert np.isfinite(result[sample_cols].to_numpy(dtype=float)).all()

    # 逐 feature 保留/排除原因
    decisions = _read_decisions(output / "lcms_preprocessing_si_feature_decisions.csv")
    by_id = decisions.set_index("feature_id")
    assert by_id.loc["keep", "decision"] == "keep"
    assert by_id.loc["negzero", "decision"] == "keep"
    assert by_id.loc["allzero", "decision"] == "excluded"
    assert "all_zero" in by_id.loc["allzero", "reason"]
    assert by_id.loc["qczero", "decision"] == "excluded"
    assert "qc_zero_ratio" in by_id.loc["qczero", "reason"]

    summary = (output / "lcms_preprocessing_si_summary.txt").read_text(encoding="utf-8")
    assert "Imputation: none" in summary
    assert "Blank 样本" in summary
    assert "严格 < 0.1" in summary


def test_si_qc_zero_ratio_is_strictly_less_than(tmp_path):
    """QC 零值比例恰好等于阈值（0.1）应被排除（严格 <）。"""
    n_qc = 10
    qc_cols = [f"qc{i:02d}" for i in range(n_qc)]
    columns = ["feature_id", "mz", "rt_med", "s1", *qc_cols]
    boundary = [2000.0 if i > 0 else 1000.0 for i in range(n_qc)]  # 减 1000 后 1 个 0
    clean = [2000.0] * n_qc
    _write_csv(
        tmp_path / "feature_table.csv", columns,
        [
            ["boundary", 100.0, 1.0, 2000.0, *boundary],
            ["clean", 101.0, 1.1, 2000.0, *clean],
        ],
    )
    _write_csv(
        tmp_path / "metadata.csv", ["Sample", "SampleType"],
        [["s1", "Sample"]] + [[c, "QC"] for c in qc_cols],
    )
    output = tmp_path / "out"
    lcms_preprocessing_si_impl(
        str(tmp_path / "feature_table.csv"), str(output), str(tmp_path / "metadata.csv"),
        background_subtract=1000.0, qc_zero_ratio_max=0.1,
    )
    result = pd.read_csv(output / "feature_table_lcms_preprocessed.csv")
    assert result["feature_id"].tolist() == ["clean"]
    decisions = _read_decisions(output / "lcms_preprocessing_si_feature_decisions.csv")
    boundary_row = decisions[decisions.feature_id == "boundary"].iloc[0]
    assert boundary_row["decision"] == "excluded"
    # 0.1 不满足 < 0.1
    assert boundary_row["qc_zero_ratio"] == pytest.approx(0.1)


def test_si_rejects_missing_and_infinite_values(tmp_path):
    input_csv, metadata_csv = _si_fixture(tmp_path)
    table = pd.read_csv(input_csv)
    table.loc[0, "s1"] = np.nan
    table.to_csv(input_csv, index=False)
    with pytest.raises(ValueError, match="缺失"):
        lcms_preprocessing_si_impl(
            str(input_csv), str(tmp_path / "out"), str(metadata_csv)
        )

    table = pd.read_csv(input_csv)
    table.loc[0, "s1"] = np.inf
    table.to_csv(input_csv, index=False)
    with pytest.raises(ValueError):
        lcms_preprocessing_si_impl(
            str(input_csv), str(tmp_path / "out2"), str(metadata_csv)
        )


def test_si_blank_missing_does_not_block_sample_qc_path(tmp_path):
    """blank 已明确排除：其缺失值不应阻塞只处理 sample+QC 的 SI 流程。"""
    input_csv, metadata_csv = _si_fixture(tmp_path)
    table = pd.read_csv(input_csv)
    table["blank1"] = np.nan
    table.to_csv(input_csv, index=False)
    output = tmp_path / "out"
    lcms_preprocessing_si_impl(
        str(input_csv), str(output), str(metadata_csv),
        background_subtract=1000.0, qc_zero_ratio_max=0.1,
    )
    result = pd.read_csv(output / "feature_table_lcms_preprocessed.csv")
    assert result["feature_id"].tolist() == ["keep", "negzero", "qc_ok"]
    assert "blank1" not in result.columns


def test_si_metadata_column_mapping_can_be_explicit(tmp_path):
    input_csv, metadata_csv = _si_fixture(tmp_path)
    meta = pd.read_csv(metadata_csv).rename(
        columns={"Sample": "sample_name", "SampleType": "role"}
    )
    meta.to_csv(metadata_csv, index=False)
    output = tmp_path / "out"
    lcms_preprocessing_si_impl(
        str(input_csv), str(output), str(metadata_csv),
        sample_column="sample_name", role_column="role",
    )
    result = pd.read_csv(output / "feature_table_lcms_preprocessed.csv")
    assert result["feature_id"].tolist() == ["keep", "negzero", "qc_ok"]


def test_si_requires_metadata_roles(tmp_path):
    input_csv, metadata_csv = _si_fixture(tmp_path)
    meta = pd.read_csv(metadata_csv).drop(columns=["SampleType"])
    meta.to_csv(metadata_csv, index=False)
    with pytest.raises(ValueError, match="SampleType/Role"):
        lcms_preprocessing_si_impl(
            str(input_csv), str(tmp_path / "out"), str(metadata_csv)
        )


# ===================== 2. KNN 独立开关 =====================

def _knn_matrix(tmp_path):
    input_csv = tmp_path / "feature_table.csv"
    _write_csv(
        input_csv,
        ["feature_id", "mz", "rt_med", "a", "b", "c"],
        [
            ["full", 100.0, 1.0, 5000.0, 6000.0, 7000.0],
            ["sparse", 101.0, 1.1, np.nan, np.nan, 5000.0],
            ["low", 102.0, 1.2, 10.0, 20.0, 30.0],
        ],
    )
    return input_csv


def test_knn_presence_and_intensity_filters_can_be_disabled(tmp_path):
    input_csv = _knn_matrix(tmp_path)
    out = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(out),
        min_presence=0.8, min_intensity=1000.0,
        presence_filter=False, intensity_filter=False, impute_missing=False,
    )
    result = pd.read_csv(out / "feature_table_filtered_imputed.csv")
    assert set(result["feature_id"]) == {"full", "sparse", "low"}
    summary = (out / "feature_filtering_and_missing_value_imputation_summary.txt").read_text(encoding="utf-8")
    assert "Presence filter: disabled" in summary
    assert "Intensity filter: disabled" in summary
    assert "Imputation disabled" in summary


def test_knn_imputation_can_be_disabled_and_preserves_nan(tmp_path):
    input_csv = _knn_matrix(tmp_path)
    out = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(out),
        min_presence=0.0, min_intensity=0.0, impute_missing=False,
    )
    result = pd.read_csv(out / "feature_table_filtered_imputed.csv")
    assert result.loc[result.feature_id == "sparse", ["a", "b"]].isna().all().all()


def test_knn_background_ratio_filter_can_be_disabled(tmp_path):
    input_csv = tmp_path / "feature_table.csv"
    _write_csv(
        input_csv,
        ["feature_id", "mz", "rt_med", "s1", "s2", "blank1"],
        [
            ["keep", 100.0, 1.0, 1000.0, 1000.0, 0.0],
            ["bg", 101.0, 1.1, 1000.0, 1000.0, 900.0],
        ],
    )
    metadata_csv = tmp_path / "metadata.csv"
    _write_csv(
        metadata_csv, ["Sample", "SampleType"],
        [["s1", "Sample"], ["s2", "Sample"], ["blank1", "Blank"]],
    )
    out = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(out), metadata_csv=str(metadata_csv),
        min_presence=0.0, min_intensity=0.0, n_neighbors=1,
        background_ratio_filter=False, impute_missing=False,
    )
    result = pd.read_csv(out / "feature_table_filtered_imputed.csv")
    # 背景比值过滤关闭：bg 不再因比值被排除；blank 列始终排除
    assert "blank1" not in result.columns
    assert set(result["feature_id"]) == {"keep", "bg"}
    summary = (out / "feature_filtering_and_missing_value_imputation_summary.txt").read_text(encoding="utf-8")
    assert "background_ratio_filter: False" in summary
    assert "Blank columns excluded" in summary


def _all_na_input(tmp_path):
    input_csv = tmp_path / "feature_table.csv"
    _write_csv(
        input_csv,
        ["feature_id", "mz", "rt_med", "a", "b"],
        [
            ["F1", 100.0, 1.0, 1000.0, 2000.0],
            ["F2", 101.0, 1.1, 3000.0, 4000.0],
        ],
    )
    table = pd.read_csv(input_csv)
    table["b"] = [np.nan, np.nan]
    table.to_csv(input_csv, index=False)
    return input_csv


def test_knn_all_na_column_no_longer_silently_zero_filled(tmp_path):
    input_csv = _all_na_input(tmp_path)
    with pytest.raises(ValueError, match="全 NA"):
        feature_filtering_and_missing_value_imputation_KNN_impl(
            str(input_csv), str(tmp_path / "out"),
            min_presence=0.0, min_intensity=0.0, n_neighbors=1,
        )


def test_knn_all_na_column_zero_fill_requires_explicit_policy(tmp_path):
    input_csv = _all_na_input(tmp_path)
    out = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(out),
        min_presence=0.0, min_intensity=0.0, n_neighbors=1,
        all_na_policy="zero",
    )
    result = pd.read_csv(out / "feature_table_filtered_imputed.csv")
    assert result["b"].tolist() == [0.0, 0.0]
    summary = (out / "feature_filtering_and_missing_value_imputation_summary.txt").read_text(encoding="utf-8")
    assert "all_na_policy='zero'" in summary


def test_knn_all_na_column_keep_policy_preserves_nan(tmp_path):
    input_csv = _all_na_input(tmp_path)
    out = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(out),
        min_presence=0.0, min_intensity=0.0, n_neighbors=1,
        all_na_policy="keep",
    )
    result = pd.read_csv(out / "feature_table_filtered_imputed.csv")
    assert result["b"].isna().all()


def test_knn_all_na_column_keep_policy_with_scale_preserves_nan_and_order(tmp_path):
    """keep 策略下全 NA 列必须排除出 KNN（sklearn keep_empty_features=True 会返回 0），
    scale=True 也不能把该列变成均值，且输出列顺序与输入一致。"""
    input_csv = tmp_path / "feature_table.csv"
    _write_csv(
        input_csv,
        ["feature_id", "mz", "rt_med", "a", "allna", "b"],
        [
            ["F1", 100.0, 1.0, 1000.0, np.nan, 2000.0],
            ["F2", 101.0, 1.1, 3000.0, np.nan, 4000.0],
            ["F3", 102.0, 1.2, np.nan, np.nan, 6000.0],
        ],
    )
    out = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(out),
        min_presence=0.0, min_intensity=0.0, n_neighbors=1,
        all_na_policy="keep", scale=True,
    )
    result = pd.read_csv(out / "feature_table_filtered_imputed.csv")
    assert list(result.columns) == ["feature_id", "mz", "rt_med", "a", "allna", "b"]
    assert result["allna"].isna().all()
    # keep 策略不隐式置 0，也不因 scale 变成列均值
    assert not (result["allna"] == 0).any()
    assert np.isfinite(result[["a", "b"]].to_numpy(dtype=float)).all()
    summary = (out / "feature_filtering_and_missing_value_imputation_summary.txt").read_text(encoding="utf-8")
    assert "all_na_policy: keep" in summary
    assert "excluded from KNN" in summary or "排除" in summary


def test_knn_decisions_csv_records_exclusion_reasons(tmp_path):
    input_csv = _knn_matrix(tmp_path)
    out = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(out),
        min_presence=0.8, min_intensity=1000.0, impute_missing=False,
    )
    decisions = _read_decisions(
        out / "feature_filtering_and_missing_value_imputation_feature_decisions.csv"
    )
    by_id = decisions.set_index("feature_id")
    assert by_id.loc["sparse", "decision"] == "excluded"
    assert "presence" in by_id.loc["sparse", "reason"]
    assert by_id.loc["low", "decision"] == "excluded"
    assert "intensity" in by_id.loc["low", "reason"]
    assert by_id.loc["full", "decision"] == "keep"


# ===================== 3. Agent B preflight 边界 =====================

def _plan(*steps):
    return {"goal": "test", "steps": list(steps), "plot_specs": []}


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


# 当前公开 01 -> 02 -> 03 链（src/tool_catalog.json）：01 ms_preprocessing_xcms
# (mzml_directory -> feature_table_directory) -> 02 pre_statistics_qc_pipeline
# (feature_table_directory + 第二路 metadata_csv -> preprocessed_feature_table_directory)
# -> 03 statistics_unsupervised_pca（view=scaled）。
PCA_TOOL = "statistics_unsupervised_pca"
QC_PIPELINE_TOOL = "pre_statistics_qc_pipeline"
XCMS_TOOL = "ms_preprocessing_xcms"


def _metadata_csv(tmp_path, samples=("S1", "S2")):
    """真实 tmp metadata 文件：唯一 Sample 与 Group 字段，样本与矩阵列一致。"""
    metadata = tmp_path / "metadata.csv"
    _write_csv(
        metadata, ["Sample", "Group", "SampleType", "InjectionOrder"],
        [[name, "QC" if name.startswith("qc") else ("A" if index % 2 == 0 else "B"),
          "QC" if name.startswith("qc") else "sample", index + 1]
         for index, name in enumerate(samples)],
    )
    return metadata


def _pca_plan(table, *, view):
    step = _step(1, "statistical_analysis", PCA_TOOL, str(table), "statistics")
    step["tool_parameters"] = {PCA_TOOL: {"view": view}}
    return _plan(step)


def test_preflight_does_not_auto_insert_knn_for_finite_matrix(tmp_path):
    from agent_b.preflight import prepare_execution_plan

    table = tmp_path / "feature_table.csv"
    table.write_text(
        "feature_id,mz,rt_med,S1,S2\nF1,100,1,10,20\nF2,200,2,30,40\n",
        encoding="utf-8",
    )
    # 现成表直接由当前 03 PCA 读取（processed_matrix 与 feature_table_directory 兼容）。
    source = _pca_plan(table, view="linear")
    execution, changes = prepare_execution_plan(source, data_path=str(table))
    assert [s["stage"] for s in execution["steps"]] == ["statistical_analysis"]
    assert changes == []
    assert not any(s["stage"] == "missing_value_imputation" for s in execution["steps"])
    assert execution["steps"][0]["tools"] == [PCA_TOOL]
    assert execution["steps"][0]["tool_parameters"][PCA_TOOL]["view"] == "linear"


def test_preflight_defers_boundary_check_for_unmaterialized_matrix(tmp_path):
    from agent_b.preflight import prepare_execution_plan

    metadata = _metadata_csv(tmp_path, samples=("qc1", "s1", "s2", "qc2", "qc3"))
    pca_step = _pca_plan("qc_preprocessed", view="scaled")["steps"][0]
    pca_step["step_number"] = 3
    source = _plan(
        _step(1, "feature_detection", XCMS_TOOL, "raw", "feature_table"),
        _step(2, "statistical_analysis", QC_PIPELINE_TOOL, ["feature_table", str(metadata)], "qc_preprocessed"),
        pca_step,
    )
    source["steps"][1]["tool_parameters"] = {QC_PIPELINE_TOOL: {"contrast_id": "A_vs_B"}}
    execution, changes = prepare_execution_plan(source, metadata_path=str(metadata))
    assert [s["stage"] for s in execution["steps"]] == [
        "feature_detection", "statistical_analysis", "statistical_analysis",
    ]
    # 未来产物尚未物化：不插入填补步骤、不预填任何值，边界检查推迟到执行期。
    assert not any(s["stage"] == "missing_value_imputation" for s in execution["steps"])
    assert [s["tools"] for s in execution["steps"]] == [[XCMS_TOOL], [QC_PIPELINE_TOOL], [PCA_TOOL]]
    assert execution["steps"][2]["tool_parameters"][PCA_TOOL]["view"] == "scaled"
    deferred = [c for c in changes if c.get("type") == "defer_boundary_check"]
    assert deferred
    # defer_boundary_check 记录没有 stage 键，只断言其真实字段。
    assert all(c.get("check") == "statistics_input_finiteness" for c in deferred)
    assert all(c.get("on_failure") == "return_to_agent_no_implicit_zero_fill" for c in deferred)
    assert execution["preflight"]["deferred_boundary_checks"] == deferred


def _incomplete_matrix(tmp_path, unusable):
    """真实特征表目录；unusable 写入 S1 单元格（空=NaN 缺失，inf=非有限值）。"""
    source_dir = tmp_path / "features"
    source_dir.mkdir()
    (source_dir / "feature_table.csv").write_text(
        "feature_id,mz,rt_med,S1,S2\n"
        f"F1,100,1,10,{unusable}\n"
        "F2,200,2,30,40\n",
        encoding="utf-8",
    )
    return source_dir


def test_preflight_missing_matrix_is_handed_back_not_filled(tmp_path):
    from agent_b.preflight import prepare_execution_plan

    source_dir = _incomplete_matrix(tmp_path, "")
    source = _pca_plan(source_dir, view="scaled")
    with pytest.raises(ValueError, match="缺失值"):
        prepare_execution_plan(source, data_path=str(source_dir))


def test_preflight_nonfinite_matrix_is_handed_back(tmp_path):
    from agent_b.preflight import prepare_execution_plan

    source_dir = _incomplete_matrix(tmp_path, "inf")
    source = _pca_plan(source_dir, view="scaled")
    with pytest.raises(ValueError, match="非有限值"):
        prepare_execution_plan(source, data_path=str(source_dir))


def _qc_metadata(tmp_path):
    metadata = tmp_path / "metadata.csv"
    metadata.write_text(
        "Sample,SampleType\n"
        "s1,Sample\ns2,Sample\n"
        "qc1,QC\nqc2,QC\nqc3,QC\n",
        encoding="utf-8",
    )
    return metadata


def test_qc_correction_no_longer_inserts_imputation(tmp_path):
    from agent_b.preflight import _prepare_qc_correction

    metadata = _qc_metadata(tmp_path)
    correction = {
        "step_number": 1, "stage": "batch_correction", "tools": ["MetNormalizer"],
        "input_filename": "features", "output_filename": "corrected", "tool_parameters": {},
    }
    steps = [correction]
    changes = _prepare_qc_correction(steps, str(metadata), data_path="")
    assert steps == [correction]
    assert not any(s.get("stage") == "missing_value_imputation" for s in steps)
    assert any(c.get("type") == "defer_boundary_check" for c in changes)


def test_qc_correction_accepts_finite_input_without_imputation(tmp_path):
    from agent_b.preflight import _prepare_qc_correction

    metadata = _qc_metadata(tmp_path)
    source = tmp_path / "features"
    source.mkdir()
    (source / "feature_table.csv").write_text(
        "feature_id,mz,rt_med,s1,s2,qc1,qc2,qc3\n"
        "F1,100,1,10,20,30,40,50\nF2,200,2,11,21,31,41,51\n",
        encoding="utf-8",
    )
    correction = {
        "step_number": 1, "stage": "batch_correction", "tools": ["MetNormalizer"],
        "input_filename": str(source), "output_filename": "corrected", "tool_parameters": {},
    }
    steps = [correction]
    changes = _prepare_qc_correction(steps, str(metadata), data_path="")
    assert not any(s.get("stage") == "missing_value_imputation" for s in steps)
    assert any(c.get("type") == "verified_finite_input" for c in changes)


def test_qc_correction_rejects_missing_input(tmp_path):
    from agent_b.preflight import _prepare_qc_correction

    metadata = _qc_metadata(tmp_path)
    source = tmp_path / "features"
    source.mkdir()
    (source / "feature_table.csv").write_text(
        "feature_id,mz,rt_med,s1,s2,qc1,qc2,qc3\n"
        "F1,100,1,10,,30,40,50\nF2,200,2,11,21,31,41,51\n",
        encoding="utf-8",
    )
    correction = {
        "step_number": 1, "stage": "batch_correction", "tools": ["MetNormalizer"],
        "input_filename": str(source), "output_filename": "corrected", "tool_parameters": {},
    }
    with pytest.raises(ValueError, match="缺失值"):
        _prepare_qc_correction([correction], str(metadata), data_path="")


# ===================== 4. step7 metNor SI 参数 =====================

def test_metnormalizer_impl_exposes_si_parameters():
    import inspect

    from src.tools.step7_batch_effect_correction import (
        batch_effect_correction_metnormalizer_impl,
    )

    sig = inspect.signature(batch_effect_correction_metnormalizer_impl)
    assert sig.parameters["minfrac_qc"].default == 0.0
    assert sig.parameters["minfrac_sample"].default == 0.0
    assert sig.parameters["optimization"].default is True
    assert sig.parameters["threads"].default == 3
    assert sig.parameters["multiple"].default == 5


def test_metnormalizer_r_script_receives_si_parameters(tmp_path, monkeypatch):
    import src.tools.step7_batch_effect_correction as s7

    monkeypatch.setattr(s7, "_r_available", lambda pkg: True)

    class _Fake:
        returncode = 1
        stdout = ""
        stderr = "synthetic failure"

    scripts = []

    def fake_run(script, timeout=900):
        scripts.append(script)
        return _Fake()

    monkeypatch.setattr(s7, "_run_r", fake_run)

    df = pd.DataFrame({
        "feature_id": ["F1"], "mz": [100.0], "rt_med": [1.0],
        "s1": [10.0], "s2": [20.0], "s3": [30.0], "s4": [40.0],
    })
    samples = [
        {"sample": s, "batch": None, "group": None, "is_qc": s != "s4",
         "injection": i + 1, "annotated": True}
        for i, s in enumerate(["s1", "s2", "s3", "s4"])
    ]
    with pytest.raises(RuntimeError, match="synthetic failure"):
        s7._r_metnormalizer(
            df, ["s1", "s2", "s3", "s4"], samples, str(tmp_path),
            multiple=5, threads=4, minfrac_qc=0.5, minfrac_sample=0.25, optimization=False,
        )
    assert any(
        "minfrac.qc = 0.5" in script
        and "minfrac.sample = 0.25" in script
        and "optimization = FALSE" in script
        and "multiple = 5" in script
        and "threads = 4" in script
        for script in scripts
    )


def test_metnormalizer_impl_validates_si_parameters(tmp_path):
    from src.tools.step7_batch_effect_correction import (
        batch_effect_correction_metnormalizer_impl,
    )

    with pytest.raises(ValueError, match="minfrac_qc"):
        batch_effect_correction_metnormalizer_impl(
            str(tmp_path), str(tmp_path / "out"), minfrac_qc=2.0
        )
    with pytest.raises(ValueError, match="threads"):
        batch_effect_correction_metnormalizer_impl(
            str(tmp_path), str(tmp_path / "out"), threads=0
        )
