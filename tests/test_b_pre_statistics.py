"""P04：02 pre_statistics 六步入口（run_qc_pipeline / run_batch_pipeline）行为测试。

前提说明
--------
本 checkout 是部分工作区：`src.quantitative_matrix`、`src.tool_capabilities`、
`src.run_directories`、`src.tools.shared.preprocessing`、`src.artifact_manifest` 都不在其中。
因此本文件**不**复制任何被依赖算法的数值实现，而是：

- 用 `monkeypatch` 把 step6 的 fit/transform、`preprocess_feature_matrix_impl`、
  共享 LOWESS/批内比例函数替换成**独立的参考实现**（只存在于测试内，用于验证编排与审计），
  这正是测试替身的职责，不是生产代码的第二份算法；
- 依赖缺失路径另有专门用例，验证会抛 `*Unavailable`（依赖问题），不会被伪装成数据状态。

本文件的测试替身刻意在实现上与被测编排**解耦**（例如审计键用 `{(feature, batch): v}` 形式），
以便暴露编排里对审计结构的误读。

运行命令（协调者执行）::

    <verified_python> -B -m pytest -p no:cacheprovider \
        tests/test_b_pre_statistics.py
"""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.tools.pre_statistics import _pipeline as core
from src.tools.pre_statistics.batch_pipeline import run_batch_pipeline
from src.tools.pre_statistics.qc_pipeline import run_qc_pipeline

# ============================================================ 测试数据
SAMPLES = ["S1", "S2", "S3", "S4", "S5", "S6"]
QC = ["Q1", "Q2", "Q3"]
BLANK = ["B1"]
# 进样序：QC 覆盖全体保留样本（非 blank）的首尾（Q1=1.0 最小、Q3=9.0 最大）；blank 在中间。
INJECTION = {"Q1": 1.0, "B1": 2.0, "S1": 3.0, "Q2": 4.0, "S2": 5.0, "S3": 6.0,
             "S4": 6.5, "S5": 8.0, "S6": 8.5, "Q3": 9.0}
# 3 个特征 × 10 个样本；正值、无 0，便于走完六步。
BASE = np.array(
    [
        [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0],
        [5.0, 7.0, 11.0, 13.0, 17.0, 19.0, 23.0, 29.0, 31.0, 37.0],
        [2.0, 4.0, 8.0, 16.0, 32.0, 64.0, 128.0, 256.0, 512.0, 900.0],
    ]
)
ALL_SAMPLES = QC[:1] + ["S1", "S2"] + QC[1:2] + ["S3", "S4"] + QC[2:3] + ["S5", "S6"] + BLANK


def build_feature_table(tmp_path, *, values=None, feature_ids=None, samples=None):
    """写 feature_table.csv + metadata.csv；返回 (input_dir, metadata_csv)。"""
    values = BASE if values is None else np.asarray(values, dtype=float)
    samples = list(ALL_SAMPLES) if samples is None else list(samples)
    if values.shape[1] != len(samples):
        raise ValueError("values 列数必须等于样本数（构建测试数据时）")
    source = tmp_path / "input"
    source.mkdir(exist_ok=True)
    ids = feature_ids or [f"F{i + 1}" for i in range(values.shape[0])]
    frame = pd.DataFrame(values, columns=samples)
    frame.insert(0, "rt_med", np.arange(len(ids), dtype=float) + 60.0)
    frame.insert(0, "mz", np.arange(len(ids), dtype=float) + 100.0)
    frame.insert(0, "feature_id", ids)
    frame.to_csv(source / "feature_table.csv", index=False)
    rows = []
    for sample in samples:
        if sample in QC:
            rows.append({"Sample": sample, "SampleType": "qc", "Group": "QC",
                         "InjectionOrder": INJECTION[sample]})
        elif sample in BLANK:
            rows.append({"Sample": sample, "SampleType": "blank", "Group": "blank",
                         "InjectionOrder": INJECTION[sample]})
        else:
            rows.append({"Sample": sample, "SampleType": "sample",
                         "Group": "A" if sample in {"S1", "S3", "S5"} else "B",
                         "InjectionOrder": INJECTION[sample]})
    metadata = source / "metadata.csv"
    pd.DataFrame(rows).to_csv(metadata, index=False)
    return source, metadata


def allocate_run(tmp_path, name="run_explicit"):
    """模拟 create_run_directory：存在且为空的一次运行目录。"""
    run = tmp_path / name
    run.mkdir()
    return run


#: 未完全混杂的批次设计：B1/B2 各自含 A、B 两组各 ≥1 个生物样本 + QC；blank 在 B1。
BATCH_DESIGN = {
    "Q1": "B1", "Q2": "B2", "Q3": "B1", "B1": "B1",
    "S1": "B1", "S3": "B1", "S5": "B2", "S2": "B2", "S4": "B1", "S6": "B2",
}


def apply_batches(metadata_csv, design=None):
    """按样本名写入 Batch 列（显式映射，不依赖行序）。"""
    design = design or BATCH_DESIGN
    meta = pd.read_csv(metadata_csv)
    meta["Batch"] = [design[s] for s in meta["Sample"]]
    meta.to_csv(metadata_csv, index=False)
    return meta


# ============================================================ 测试替身（只在本文件内）
def fake_implementation():
    """构造与生产编排解耦的 step6 / total_area 替身模块。"""
    step6 = types.ModuleType("fake_step6")
    feature_matrix = types.ModuleType("fake_feature_matrix")
    calls: dict[str, list] = {"fit": [], "transform": [], "total_area": []}

    def fit_feature_preprocessor(frame, sample_cols, metadata=None, config=None, states=None):
        calls["fit"].append({"columns": list(sample_cols), "config": dict(config or {})})
        keep = frame["feature_id"].astype(str).tolist()
        return {"feature_ids": keep, "train_samples": list(sample_cols),
                "donor_samples": list(sample_cols), "n_neighbors": 5,
                "excluded_reasons": {}, "config": dict(config or {})}

    def transform_feature_preprocessor(fitted, frame, sample_cols):
        calls["transform"].append({"columns": list(sample_cols)})
        out = frame.copy()
        mask = pd.DataFrame(False, index=out.feature_id.astype(str), columns=list(sample_cols))
        for column in sample_cols:
            missing = out[column].isna()
            if not missing.any():
                continue
            observed = out[column].dropna()
            replacement = float(observed.median()) if len(observed) else np.nan
            out.loc[missing, column] = replacement
            mask.loc[out.loc[missing, "feature_id"].astype(str), column] = True
        audit = {"imputed_mask": mask, "imputed_cells": int(mask.to_numpy().sum()),
                 "n_neighbors": 5, "test_samples_used_as_donors": []}
        return out, audit

    def _write_state_provenance(pre_frame, final_frame, sample_cols, output_dir, **kwargs):
        directory = Path(output_dir) / "_provenance"
        directory.mkdir(parents=True, exist_ok=True)
        return {"imputation_events": str(directory / "imputation_events.csv")}, None

    step6.fit_feature_preprocessor = fit_feature_preprocessor
    step6.transform_feature_preprocessor = transform_feature_preprocessor
    step6._write_state_provenance = _write_state_provenance
    step6.calls = calls

    def preprocess_feature_matrix_impl(input_dir, output_dir, metadata_csv=None, **kwargs):
        calls["total_area"].append(
            {"input_dir": input_dir, "kwargs": dict(kwargs), "metadata_csv": metadata_csv}
        )
        assert kwargs.get("normalization_method") == "total_area"
        assert kwargs.get("imputation_method") == "none"
        assert kwargs.get("min_presence") is None
        assert kwargs.get("intensity_scale") == "linear"
        # 复用上游输入目录里的特征表，按 blank 排除样本后做 total_area（测试参考实现）。
        source = Path(input_dir) / "feature_table.csv"
        table = pd.read_csv(source)
        meta = pd.read_csv(metadata_csv)
        meta["Sample"] = meta["Sample"].astype(str)
        roles = dict(zip(meta["Sample"], meta["SampleType"]))
        samples = [c for c in table.columns if c in roles and roles[c] != "blank"]
        values = table[samples].astype(float)
        sums = values.sum(axis=0)
        normalized = values.div(sums, axis=1)
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        out = table.copy()
        out[samples] = normalized
        out.to_csv(output / "feature_table.csv", index=False)
        nonzero = {c: (1.0 / sums[c]) for c in samples}
        headers = [{"sample_id": s, "denominator": float(sums[s])} for s in samples]
        pd.DataFrame(headers).to_csv(output / "normalization_denominators.csv", index=False)
        audit = {"normalization_method": "total_area", "normalization_history": ["total_area"],
                 "intensity_scale": "linear"}
        (output / "method_audit.json").write_text(json.dumps(audit), encoding="utf-8")
        pd.DataFrame({"feature_id": table.feature_id}).to_csv(output / "feature_decisions.csv",
                                                              index=False)
        del nonzero
        return {"status": "success", "feature_table": str(output / "feature_table.csv"),
                "output_dir": str(output)}

    feature_matrix.preprocess_feature_matrix_impl = preprocess_feature_matrix_impl
    feature_matrix.calls = calls
    return step6, feature_matrix, calls


def install_faked_modules(monkeypatch, *, step6=None, feature_matrix=None):
    default_step6, default_feature_matrix, calls = fake_implementation()
    step6 = step6 if step6 is not None else default_step6
    feature_matrix = feature_matrix if feature_matrix is not None else default_feature_matrix
    monkeypatch.setattr(core, "_load_step6", lambda: step6)
    monkeypatch.setattr(core, "_load_feature_matrix", lambda: feature_matrix)
    return step6, feature_matrix, calls


def reference_qc_rlsc(log_values, qc_mask, injection, *, frac=0.67, it=3):
    """测试参考 QC-RLSC 替身：用“对 QC 拟合的线性趋势”代替 LOWESS，只验证编排与审计，
    不是生产算法（生产数学属于共享模块，本 worker 不实现）。"""
    n_samples, n_features = log_values.shape
    trend = np.empty_like(log_values)
    ref = np.empty(n_features, dtype=float)
    qc_x = np.asarray(injection, dtype=float)[qc_mask]
    order = np.argsort(qc_x)
    qc_x = qc_x[order]
    for feature in range(n_features):
        qc_y = np.asarray(log_values[qc_mask, feature], dtype=float)[order]
        slope, intercept = np.polyfit(qc_x, qc_y, 1)
        trend[:, feature] = slope * np.asarray(injection, dtype=float) + intercept
        ref[feature] = float(np.median(trend[qc_mask, feature]))
    return {"trend": trend, "ref": ref,
            "audit": {"implementation": "test_reference_linear_trend", "frac": frac, "it": it}}


def reference_batch_ratio(values, batch_ids, *, return_audit=True):
    """测试参考批内正峰比例校正（与生产共享函数无关的独立实现）。"""
    values = np.asarray(values, dtype=float)
    batches = [str(b) for b in batch_ids]
    n_samples, n_features = values.shape
    reference = {}
    batch_median = {}
    multiplier = {}
    corrected = values.copy()
    for feature in range(n_features):
        positive = values[:, feature][values[:, feature] > 0]
        ref = float(np.median(positive)) if positive.size else 0.0
        reference[feature] = ref
        for batch in sorted(set(batches)):
            mask = np.array([b == batch for b in batches])
            measured = values[mask, feature][values[mask, feature] > 0]
            meas = float(np.median(measured)) if measured.size else 0.0
            batch_median[(feature, batch)] = meas
            mult = (ref / meas) if meas > 0 else 0.0
            multiplier[(feature, batch)] = mult
            corrected[mask, feature] = values[mask, feature] * mult
    feature_names = [f"F{i + 1}" for i in range(n_features)]
    audit = {
        "reference_median": {feature_names[i]: reference[i] for i in range(n_features)},
        "batch_median": {(feature_names[i], b): batch_median[(i, b)]
                         for i in range(n_features) for b in set(batches)},
        "multiplier": {(feature_names[i], b): multiplier[(i, b)]
                       for i in range(n_features) for b in set(batches)},
        "fit_sample_ids": [f"sample{j}" for j in range(n_samples)],
        "batch_ids": sorted(set(batches)),
    }
    return (corrected, audit) if return_audit else corrected


def install_shared(monkeypatch, *, fit=None, batch=None):
    """注入共享数学模块（本 checkout 无 src.tools.shared.preprocessing）。"""
    module = types.ModuleType("shared_preprocessing")
    module.fit_qc_rlsc_on_log = fit or reference_qc_rlsc
    module.batch_ratio_correct = batch or reference_batch_ratio
    parent = types.ModuleType("shared")
    parent.preprocessing = module
    tools = types.ModuleType("src.tools.shared")
    tools.preprocessing = module
    monkeypatch.setitem(sys.modules, "src.tools.shared", tools)
    monkeypatch.setitem(sys.modules, "src.tools.shared.preprocessing", module)
    return module


def remove_shared(monkeypatch):
    monkeypatch.setitem(sys.modules, "src.tools.shared.preprocessing", None)
    monkeypatch.setitem(sys.modules, "src.tools.shared", None)


@pytest.mark.parametrize("transform", ["log2", "log", "log10", "none"])
def test_legacy_metabogroups_qc_rlsc_uses_shared_lowess(transform):
    from src.tools.shared.preprocessing import fit_qc_rlsc_on_log
    from src.tools.step7_batch_effect_correction import _mg_norm_qc_rlsc

    injection = np.arange(1, 10, dtype=float)
    qc_mask = np.array([True, False, True, False, True, False, True, False, True])
    samples = [
        {"is_qc": bool(is_qc), "injection": float(order)}
        for order, is_qc in zip(injection, qc_mask)
    ]
    log_intensity = np.column_stack(
        [np.log(100.0) + 0.08 * injection, np.log(250.0) - 0.04 * injection]
    )
    linear_intensity = np.exp(log_intensity)
    if transform == "log2":
        values = np.log2(linear_intensity).T
        scale = np.log(2.0)
    elif transform == "log":
        values = log_intensity.T
        scale = 1.0
    elif transform == "log10":
        values = np.log10(linear_intensity).T
        scale = np.log(10.0)
    else:
        values = linear_intensity.T
        scale = None

    notes = []
    actual = _mg_norm_qc_rlsc(values, samples, notes, transform=transform)
    shared = fit_qc_rlsc_on_log(log_intensity, qc_mask, injection)
    expected = (
        shared["corrected_linear"].T
        if scale is None
        else (shared["corrected_log"] / scale).T
    )

    np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12)
    assert actual.shape == values.shape
    assert any("共享稳健 LOWESS" in note and "与 R 实现不声称数值等价" in note for note in notes)


# ============================================================ 1. 顺序固定
def test_qc_steps_have_fixed_six_step_order(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    assert [s["step"] for s in result["steps"]] == [1, 2, 3, 4, 5, 6]
    assert [s["name"] for s in result["steps"]] == [
        "filter_and_impute", "sample_normalization", "batch_drift_correction",
        "data_transformation", "scaling", "outlier_review"]
    assert [s["method"] for s in result["steps"]] == [
        "knn_imputation", "total_area", "qc_rlsc_lowess_v1", "log2", "uv",
        "pca_distance_outlier_review"]
    assert [s["status"] for s in result["steps"]] == ["success"] * 6
    assert result["status"] == "success"
    assert result["recipe"] == "qc_rlsc_v1"


def test_batch_steps_have_fixed_six_step_order(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    apply_batches(metadata)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_batch_pipeline(
        str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
        batch_column="Batch", group_column="Group",
        batch_effect_assumption="multiplicative",
        batch_effect_evidence="QC drift across runs plus PCA batch separation",
        contrast_id="A_vs_B")
    assert [s["step"] for s in result["steps"]] == [1, 2, 3, 4, 5, 6]
    assert [s["method"] for s in result["steps"]] == [
        "knn_imputation", "total_area", "batch_ratio_median", "log2", "uv",
        "pca_distance_outlier_review"]
    assert result["recipe"] == "batch_ratio_v1"
    assert result["status"] == "success"


# ============================================================ 3. step4 只一次 log2
def test_model_view_is_log2_linear_minus_mean_over_std(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    module_dir = Path(result["output_dir"]) / "pre_statistics"
    linear = pd.read_csv(module_dir / "feature_table_linear.csv").set_index("feature_id")
    model = pd.read_csv(module_dir / "feature_table_model.csv").set_index("feature_id")
    scaling = pd.read_csv(Path(result["output_dir"]) / "stages" / "scale" / "scaling_parameters.csv")
    samples = [c for c in linear.columns if c in set(ALL_SAMPLES) and c not in BLANK]
    rebuilt = (np.log2(linear.loc[model.index, samples]) - model.index.map(
        scaling.set_index("feature_id")["mean"]).to_numpy()[:, None]) / model.index.map(
        scaling.set_index("feature_id")["std"]).to_numpy()[:, None]
    np.testing.assert_allclose(model[samples].to_numpy(), rebuilt, atol=1e-12)
    assert result["steps"][3]["audit"]["log2_applications"] == 1
    assert result["steps"][4]["audit"]["reimputation_after_step4"] is False


def test_linear_view_is_positive_linear_and_log2_is_applied_once(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    module_dir = Path(result["output_dir"]) / "pre_statistics"
    linear = pd.read_csv(module_dir / "feature_table_linear.csv").set_index("feature_id")
    log2 = pd.read_csv(Path(result["output_dir"]) / "stages" / "transform" /
                       "feature_table_log2.csv").set_index("feature_id")
    positions = [s for s in ALL_SAMPLES if s not in BLANK]
    linear_values = linear[positions].to_numpy()
    # 线性正值（不是已经 log2 的值）。
    assert np.isfinite(linear_values).all() and (linear_values > 0).all()
    # 步骤 4 就是唯一一次 log2：log2 表 == log2(线性表)，且与线性表本身不同。
    np.testing.assert_allclose(log2[positions].to_numpy(), np.log2(linear_values), atol=1e-12)
    assert not np.allclose(log2[positions].to_numpy(), linear_values)
    assert result["steps"][4]["audit"]["reimputation_after_step4"] is False
    assert result["steps"][4]["output_scale"] == "scaled"
    assert result["steps"][3]["output_scale"] == "log2"
    assert result["steps"][2]["output_scale"] == "linear"


# ============================================================ 6. 分母非法
def test_batch_without_positive_values_fails_step3(tmp_path, monkeypatch):
    values = BASE.copy()
    # 批次 B2 的样本在 F1 上都没有正测值（置为 0，真实零）。QC/blank 全在 B1，保覆盖首尾。
    meta_batch = {"Q1": "B1", "B1": "B1", "S1": "B1", "Q2": "B1", "S2": "B2", "S3": "B1",
                  "S4": "B1", "S5": "B2", "S6": "B2", "Q3": "B1"}
    for sample, batch in meta_batch.items():
        if batch == "B2":
            values[0, list(ALL_SAMPLES).index(sample)] = 0.0
    source, metadata = build_feature_table(tmp_path, values=values)
    meta = pd.read_csv(metadata)
    meta["Batch"] = [meta_batch[s] for s in meta["Sample"]]
    meta.to_csv(metadata, index=False)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_batch_pipeline(
        str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
        batch_column="Batch", group_column="Group",
        batch_effect_assumption="multiplicative",
        batch_effect_evidence="QC drift across runs", contrast_id="A_vs_B")
    # 真实零不会在步骤 1 变正值 → 步骤 3 的批内正测中位数非法 → failed，且不裁剪、不加常数。
    assert result["status"] == "failed"
    assert result["failure"]["step"] == 3
    assert result["feature_views"] == []
    assert result["linear_view"] == ""


# ============================================================ 7. 重复归一化
def test_repeated_total_area_is_rejected(tmp_path, monkeypatch):
    """步骤 2 必须拒绝已含 total_area 历史的输入（复用既有规则），而非再次归一化。"""
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    first = run_qc_pipeline(str(source), str(allocate_run(tmp_path, "first")),
                            metadata_csv=str(metadata), contrast_id="A_vs_B")
    assert first["status"] == "success"
    normalized_dir = Path(first["output_dir"]) / "stages" / "normalize"
    assert (normalized_dir / "method_audit.json").is_file()

    def rejecting_total_area(input_dir, output_dir, metadata_csv=None, **kwargs):
        raise ValueError("Repeated total_area normalization is not a single normalization step")

    feature_matrix = types.ModuleType("fake_feature_matrix")
    feature_matrix.preprocess_feature_matrix_impl = rejecting_total_area
    install_faked_modules(monkeypatch, feature_matrix=feature_matrix)
    second = run_qc_pipeline(str(source), str(allocate_run(tmp_path, "second")),
                             metadata_csv=str(metadata), contrast_id="A_vs_B")
    assert second["status"] == "blocked"
    assert second["failure"]["step"] == 2
    assert "Repeated total_area" in second["steps"][1]["reason"]
    assert all(step["status"] == "not_applicable" for step in second["steps"][2:])
    assert second["feature_views"] == []


def test_input_directory_with_02_output_is_refused(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    first = run_qc_pipeline(str(source), str(allocate_run(tmp_path, "producer")),
                            metadata_csv=str(metadata), contrast_id="A_vs_B")
    assert first["status"] == "success"
    # 指向一次 02 运行的输出目录时拒绝再次六步，而不是二次 total_area。
    with pytest.raises(ValueError, match="02"):
        run_qc_pipeline(str(first["output_dir"]), str(allocate_run(tmp_path, "again")),
                        metadata_csv=str(metadata), contrast_id="A_vs_B")


# ============================================================ 状态：失败后不发布
def test_uv_constant_feature_fails_by_default_and_requires_explicit_exclusion(tmp_path, monkeypatch):
    values = BASE.copy()
    # 让 F2 在每个非 blank 样本中等于其余特征总和；total_area 后 F2 恒为 0.5，
    # 因此在步骤 4 的 log2 域仍为零方差。
    values[1, :] = values[0, :] + values[2, :]
    source, metadata = build_feature_table(tmp_path, values=values)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path, "fail")),
                             metadata_csv=str(metadata), contrast_id="A_vs_B")
    assert result["status"] == "failed"
    assert result["failure"]["step"] == 5
    assert result["feature_views"] == []
    module_dir = Path(result["output_dir"]) / "pre_statistics"
    assert not (module_dir / "feature_table_model.csv").exists()
    assert "零方差" in result["steps"][4]["reason"] or "zero variance" in result["steps"][4]["reason"]

    explicit = run_qc_pipeline(
        str(source), str(allocate_run(tmp_path, "exclude")), metadata_csv=str(metadata),
        contrast_id="A_vs_B", exclude_constant_features=True)
    assert explicit["status"] == "success"
    audit = explicit["steps"][4]["audit"]
    assert audit["excluded_from_model_view"] == ["F2"]
    assert audit["retained_in_linear_view"] == ["F2"]
    assert audit["constant_features"] == ["F2"]
    model_dir = Path(explicit["output_dir"]) / "pre_statistics"
    model = pd.read_csv(model_dir / "feature_table_model.csv").set_index("feature_id")
    linear = pd.read_csv(model_dir / "feature_table_linear.csv").set_index("feature_id")
    assert "F2" not in model.index
    assert "F2" in linear.index


def test_real_zero_is_preserved_and_blocks_the_log_domain_steps(tmp_path, monkeypatch):
    """真实零按 preserve_zero 保留为观测值（不被当成缺失填补），随后步骤 3/4 必须失败而非裁剪。"""
    values = BASE.copy()
    for index, sample in enumerate(ALL_SAMPLES):
        if sample.startswith("S") and index % 2 == 0:
            values[0, index] = 0.0
    source, metadata = build_feature_table(tmp_path, values=values)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             zero_policy="error", contrast_id="A_vs_B")
    step1 = result["steps"][0]
    assert step1["status"] == "success"
    assert step1["audit"]["zero_as_missing"] is False
    assert step1["audit"]["zero_cells"] > 0
    post = pd.read_csv(Path(result["output_dir"]) / "stages" / "filter_impute" /
                       "feature_table_post_impute.csv").set_index("feature_id")
    assert (post.loc["F1"] == 0).sum() > 0  # 0 没有被 KNN 改写成正值
    assert result["status"] == "failed"
    assert result["failure"]["step"] == 3
    assert "非正" in result["steps"][2]["reason"]
    assert all(step["status"] == "not_applicable" for step in result["steps"][3:])
    assert result["feature_views"] == []


@pytest.mark.parametrize("history_source", [None, "method", "processing"])
def test_step2_real_helper_uses_imputed_filtered_frame(tmp_path, history_source):
    source, metadata = build_feature_table(tmp_path)
    raw = pd.read_csv(source / "feature_table.csv")
    raw.loc[0, "S1"] = np.nan
    raw.to_csv(source / "feature_table.csv", index=False)
    before = (source / "feature_table.csv").read_bytes()
    # This is the preceding step's actual result: one row removed, one value filled.
    frame = raw.iloc[:2].copy()
    frame.loc[0, "S1"] = 123.0
    parties = [s for s in ALL_SAMPLES if s not in BLANK]
    frame[BLANK] = np.nan
    output = tmp_path / "stages" / "normalize"
    output.mkdir(parents=True)
    stage1_provenance = output.parent / "filter_impute" / "_provenance"
    stage1_provenance.mkdir(parents=True)
    states = pd.DataFrame("unknown", index=frame.feature_id, columns=parties)
    states.to_csv(stage1_provenance / "feature_measurement_state.csv", index_label="feature_id")
    if history_source == "method":
        (source / "method_audit.json").write_text(json.dumps({"normalization_history": ["total_area"]}))
    elif history_source == "processing":
        provenance = source / "_provenance"
        provenance.mkdir()
        (provenance / "processing_audit.json").write_text(json.dumps({
            "operations": [{"normalization_method": "total_area"}]}))
    step = core._new_steps("qc_rlsc_v1")[1]
    result = core._step2_total_area(frame, parties, metadata, output, step, [],
                                    source / "feature_table.csv", {"all_samples": ALL_SAMPLES})
    assert (source / "feature_table.csv").read_bytes() == before
    if history_source:
        assert result is None
        assert step["status"] == "blocked"
        assert "Repeated total_area" in step["reason"]
        return
    assert step["status"] == "success"
    assert result.feature_id.tolist() == frame.feature_id.tolist()
    np.testing.assert_allclose(result[parties], frame[parties].div(frame[parties].sum()))
    assert result[BLANK].isna().all().all()
    denominators = pd.read_csv(output / "normalization_denominators.csv").set_index("sample_id")
    np.testing.assert_allclose(denominators.loc[parties, "denominator"], frame[parties].sum())
    assert json.loads((output / "method_audit.json").read_text())["normalization_history"] == ["total_area"]
    normalized_states = pd.read_csv(output / "_provenance" / "feature_measurement_state.csv")
    assert (normalized_states[parties] == "unknown").all().all()


def test_zero_policy_step4_rejects_nonpositive_output(tmp_path, monkeypatch):
    """步骤 4 自身必须拒绝 ≤0 输出（不依赖步骤 3 的前置检查拦下所有情形）。"""
    frame = pd.DataFrame({"feature_id": ["F1", "F2"]})
    frame["S1"] = [1.0, 0.0]
    frame["S2"] = [1.0, 1.0]
    step = core._new_steps("qc_rlsc_v1")[3]
    log = []
    out_dir = tmp_path / "transform"
    out_dir.mkdir()
    returned = core._step4_log2(frame, ["S1", "S2"], {"zero_policy": "error"}, out_dir, step, log)
    assert returned is None
    assert step["status"] == "failed"
    assert step["audit"]["zero_cells"] == 1
    assert not (out_dir / "feature_table_log2.csv").exists()
    assert "≤0" in step["reason"] or "<=" in step["reason"]


# ============================================================ 全 NA 特征
def test_all_na_feature_fails_before_step1_filtering(tmp_path, monkeypatch):
    values = BASE.copy()
    values[2, :] = np.nan
    source, metadata = build_feature_table(tmp_path, values=values)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    assert result["status"] == "failed"
    assert result["failure"]["step"] == 1
    assert result["steps"][0]["audit"]["all_na_features"] == ["F3"]
    assert result["steps"][0]["audit"]["checked_before_filtering"] is True
    assert all(step["status"] == "not_applicable" for step in result["steps"][1:])
    # 步骤 1 未真正运行（没有 fit/transform 调用）。
    assert not (Path(result["output_dir"]) / "stages" / "filter_impute" / "feature_table_post_impute.csv").exists()


# ============================================================ 缺 metadata
def test_missing_metadata_column_is_rejected(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    meta = pd.read_csv(metadata).drop(columns=["SampleType"])
    meta.to_csv(metadata, index=False)
    with pytest.raises(ValueError, match="SampleType|Role"):
        run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                        contrast_id="A_vs_B")


def test_missing_metadata_file_is_rejected(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    with pytest.raises(FileNotFoundError, match="metadata_csv"):
        run_qc_pipeline(str(source), str(allocate_run(tmp_path)),
                        metadata_csv=str(tmp_path / "absent.csv"), contrast_id="A_vs_B")


def test_unresolved_sample_role_is_rejected(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    meta = pd.read_csv(metadata)
    meta = meta[meta["Sample"] != "S6"]  # S6 没有角色
    meta.to_csv(metadata, index=False)
    with pytest.raises(ValueError, match="角色的样本|角色|role"):
        run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                        contrast_id="A_vs_B")


# ============================================================ QC 条件
def test_missing_injection_order_blocks_step3(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    meta = pd.read_csv(metadata).drop(columns=["InjectionOrder"])
    meta.to_csv(metadata, index=False)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    assert result["status"] == "blocked"
    assert result["failure"]["step"] == 3
    assert all(step["status"] == "not_applicable" for step in result["steps"][3:])
    assert all(step["caused_by_step"] == 3 for step in result["steps"][3:])
    assert "进样序" in result["steps"][2]["reason"]


def test_qc_not_covering_injection_ends_blocks_step3(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    meta = pd.read_csv(metadata)
    # 把 Q1 推到已占用的 7.5 之前、S6 拉到更晚：QC 不再覆盖最后一个进样（S6=99）。
    meta.loc[meta["Sample"] == "Q1", "InjectionOrder"] = 1.0
    meta.loc[meta["Sample"] == "S6", "InjectionOrder"] = 99.0
    meta.to_csv(metadata, index=False)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    assert result["status"] == "blocked"
    assert result["failure"]["step"] == 3
    audit = result["steps"][2]["audit"]
    assert audit["qc_injection_max"] < audit["injection_max"]


def test_qc_blank_injection_outside_biological_range_does_not_block(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    meta = pd.read_csv(metadata)
    meta.loc[meta["Sample"] == "B1", "InjectionOrder"] = -10.0
    meta.to_csv(metadata, index=False)

    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")

    assert result["status"] == "success"
    assert result["steps"][2]["audit"]["injection_min"] == 1.0
    assert result["steps"][2]["audit"]["injection_max"] == 9.0
    output = Path(result["output_dir"]) / "pre_statistics"
    for name in ("feature_table_linear.csv", "feature_table_model.csv", "feature_table_pre_imputation.csv"):
        assert "B1" not in pd.read_csv(output / name).columns


def test_general_preprocessing_runs_without_qc_injection_or_batch(tmp_path, monkeypatch):
    from src.tools.pre_statistics.general_pipeline import run_general_pipeline

    source, metadata = build_feature_table(tmp_path, values=BASE[:, :6], samples=SAMPLES)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    meta = pd.read_csv(metadata).drop(columns="InjectionOrder")
    meta.to_csv(metadata, index=False)

    result = run_general_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                                  contrast_id="A_vs_B")

    assert result["status"] == "success"
    assert result["preprocessing_leakage"] == "no_drift_or_batch_correction"
    assert result["steps"][2]["method"] == "none_declared"
    assert result["steps"][2]["audit"]["correction_applied"] is False
    assert (Path(result["output_dir"]) / "pre_statistics" / "feature_table_linear.csv").is_file()
    assert (Path(result["output_dir"]) / "pre_statistics" / "feature_table_model.csv").is_file()
    for view in result["feature_views"]:
        assert "batch_ratio" not in view.get("transform_history", [])
        assert "qc_rlsc" not in view.get("transform_history", [])


def test_fewer_than_three_qc_blocks_step3(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    meta = pd.read_csv(metadata)
    meta.loc[meta["Sample"] == "Q3", "SampleType"] = "sample"
    meta.to_csv(metadata, index=False)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    assert result["status"] == "blocked"
    assert result["failure"]["step"] == 3
    assert "至少 3 个 QC" in result["steps"][2]["reason"]


def test_multiple_batches_block_qc_step3(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    meta = pd.read_csv(metadata)
    apply_batches(metadata)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B", batch_column="Batch")
    assert result["status"] == "blocked"
    assert result["failure"]["step"] == 3
    assert "不跨批" in result["steps"][2]["reason"]


def test_duplicate_injection_order_blocks(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    meta = pd.read_csv(metadata)
    meta.loc[meta["Sample"] == "S4", "InjectionOrder"] = 6.0  # 与 S3 重复
    meta.to_csv(metadata, index=False)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    assert result["status"] == "blocked"
    assert result["failure"]["step"] == 3
    assert "重复" in result["steps"][2]["reason"]


# ============================================================ 批次设计
def test_none_declared_batch_is_not_applicable_not_success(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    meta = pd.read_csv(metadata)
    meta["Batch"] = [BATCH_DESIGN[s] for s in meta["Sample"]]
    meta.to_csv(metadata, index=False)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_batch_pipeline(
        str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
        batch_column="Batch", batch_effect_assumption="none_declared",
        batch_effect_evidence="samples acquired in one continuous sequence, QC within 5%",
        contrast_id="A_vs_B")
    assert result["status"] == "not_applicable"
    assert result["steps"][2]["status"] == "not_applicable"
    assert result["failure"]["step"] == 3
    assert result["feature_views"] == []
    assert result["linear_view"] == ""
    assert result["preprocessing_leakage"] == "not_applicable"


def test_fully_confounded_batches_are_blocked(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    meta = pd.read_csv(metadata)
    # 组 A 全在 B1，组 B 全在 B2，QC 都在 B3 → 完全混杂。
    batch = {s: "B3" for s in QC}
    batch.update({"S1": "B1", "S3": "B1", "S5": "B1", "S2": "B2", "S4": "B2", "S6": "B2", "B1": "B3"})
    meta["Batch"] = [batch[s] for s in meta["Sample"]]
    meta.to_csv(metadata, index=False)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_batch_pipeline(
        str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
        batch_column="Batch", group_column="Group",
        batch_effect_assumption="multiplicative",
        batch_effect_evidence="QC shift between run days", contrast_id="A_vs_B")
    assert result["status"] == "blocked"
    assert result["failure"]["step"] == 3
    assert "混杂" in result["steps"][2]["reason"]


def test_single_batch_is_blocked(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    meta = pd.read_csv(metadata)
    meta["Batch"] = "B1"
    meta.to_csv(metadata, index=False)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_batch_pipeline(
        str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
        batch_column="Batch", group_column="Group",
        batch_effect_assumption="multiplicative",
        batch_effect_evidence="QC drift", contrast_id="A_vs_B")
    assert result["status"] == "blocked"
    assert result["failure"]["step"] == 3
    assert "单一批次" in result["steps"][2]["reason"]


# ============================================================ 5. 批内正峰比例
def test_batch_multiplier_uses_pooled_positive_median(tmp_path, monkeypatch):
    # B2 = {S2, S5, S6} 施加 2 倍乘性漂移；B1 = {S1, S3, S4} + QC（QC 覆盖首尾）。
    # 组 A = {S1,S3,S5}、组 B = {S2,S4,S6} → 两组都跨两个批次（不完全混杂）。
    design = {"Q1": "B1", "Q2": "B1", "Q3": "B1", "B1": "B1",
              "S1": "B1", "S3": "B1", "S4": "B1", "S2": "B2", "S5": "B2", "S6": "B2"}
    values = BASE.copy()
    for sample, batch in design.items():
        if batch == "B2":
            # 仅提升 B2 的 F1，避免对所有特征乘同一常数被步骤 2 total_area 完全抵消。
            values[0, list(ALL_SAMPLES).index(sample)] *= 20.0
    source, metadata = build_feature_table(tmp_path, values=values)
    meta = pd.read_csv(metadata)
    meta["Batch"] = [design[s] for s in meta["Sample"]]
    meta.to_csv(metadata, index=False)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_batch_pipeline(
        str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
        batch_column="Batch", group_column="Group",
        batch_effect_assumption="multiplicative",
        batch_effect_evidence="QC drift between run days", contrast_id="A_vs_B")
    assert result["status"] == "success"
    audit = result["steps"][2]["audit"]
    assert audit["median_of_batch_medians_used"] is False
    assert audit["formula_verified"].startswith("ref=median(pooled positive)")
    table = pd.read_csv(Path(result["output_dir"]) / "stages" / "correct" / "batch_ratio_audit.csv")
    per_feature = {}
    for row in table.itertuples(index=False):
        per_feature.setdefault(str(row.feature_id), {})[str(row.batch_id)] = float(row.multiplier)
    # 校正后每个批次的正测中位数都等于池化参考中位数（批间可比）。
    corrected = pd.read_csv(Path(result["output_dir"]) / "pre_statistics" /
                            "feature_table_linear.csv").set_index("feature_id")
    samples = [s for s in ALL_SAMPLES if s not in BLANK]
    for feature in corrected.index:
        ref = audit["reference_median"][feature]
        for batch in ("B1", "B2"):
            members = [s for s in samples if design[s] == batch]
            measured = float(np.median(corrected.loc[feature, members]))
            assert np.isclose(measured, ref, rtol=1e-9)
    # B2 的 F1 份额被提高，校正乘数应低于 B1；其余成分份额相应降低。
    assert per_feature["F1"]["B2"] < per_feature["F1"]["B1"]
    assert per_feature["F2"]["B2"] > per_feature["F2"]["B1"]
    assert per_feature["F3"]["B2"] > per_feature["F3"]["B1"]


def test_batch_ratio_sees_batch_pooled_reference_not_median_of_medians(tmp_path, monkeypatch):
    """共享函数把 ref 写成 median-of-batch-medians 时，本编排必须 failed（负向断言）。"""
    # 构造一个池化中位数 ≠ 中位数-中位数 的特征：B1 {1,1,10}，B2 {1,1,10} → 池化中位数 1，
    # 但各批中位数 1、中位数-中位数也是 1；改用 B1 {1,1,2}、B2 {100} → 池化中位数 1，
    # 中位数-中位数 = median([1,100]) = 50.5。
    values = np.array([
        [1.0, 1.0, 2.0, 100.0, 30.0, 1.0, 2.0, 3.0, 4.0, 5.0],
        [2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0],
        [3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0],
    ])
    source, metadata = build_feature_table(
        tmp_path, values=values, samples=["S1", "S2", "S3", "S4", "S5", "S6", "Q1", "Q2", "Q3", "B1"])
    meta = pd.read_csv(metadata)
    batch = {"S1": "B1", "S3": "B1", "S5": "B2", "S2": "B2", "S4": "B1", "S6": "B2",
             "Q1": "B1", "Q2": "B1", "Q3": "B1", "B1": "B1"}
    meta["Batch"] = [batch[s] for s in meta["Sample"]]
    meta.to_csv(metadata, index=False)

    def wrong_batch_ratio(values, batch_ids, *, return_audit=True):
        corrected, audit = reference_batch_ratio(values, batch_ids, return_audit=True)
        for feature in audit["reference_median"]:
            per_batch = [m for (f, _b), m in audit["batch_median"].items() if f == feature]
            audit["reference_median"][feature] = float(np.median(per_batch))
        return corrected, audit

    install_faked_modules(monkeypatch)
    install_shared(monkeypatch, batch=wrong_batch_ratio)
    result = run_batch_pipeline(
        str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
        batch_column="Batch", group_column="Group",
        batch_effect_assumption="multiplicative",
        batch_effect_evidence="QC drift", contrast_id="A_vs_B")
    assert result["status"] == "failed"
    assert result["failure"]["step"] == 3
    assert result["steps"][2]["audit"]["status"] == "inconsistent"
    assert result["feature_views"] == []


# ============================================================ 8. 泄漏标记
def test_qc_success_declares_qc_rlsc_upstream_leakage(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    assert result["status"] == "success"
    assert result["preprocessing_leakage"] == "qc_rlsc_upstream"
    views = {v["kind"]: v for v in result["feature_views"]}
    assert set(views) == {"preprocessing_linear", "preprocessing_model", "statistics_input"}
    assert views["preprocessing_model"]["preprocessing_leakage"] == "qc_rlsc_upstream"
    assert views["preprocessing_model"]["contrast_id"] == "A_vs_B"
    assert views["preprocessing_linear"]["intensity_scale"] == "linear"
    assert views["preprocessing_linear"]["contrast_id"] == "A_vs_B"
    # 下游 handoff 指向 pre_imputation（步骤 1 输出），而不是六步最终矩阵。
    downstream = Path(result["downstream_preprocessing_input_dir"])
    assert downstream.name == "feature_table_pre_imputation.csv"
    pre = pd.read_csv(downstream).set_index("feature_id")
    linear = pd.read_csv(Path(result["output_dir"]) / "pre_statistics" /
                         "feature_table_linear.csv").set_index("feature_id")
    assert not np.allclose(pre.loc[linear.index, "S1"].to_numpy(),
                           linear.loc[linear.index, "S1"].to_numpy())


def test_feature_views_carry_namespace_contrast_and_transform_history(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    model = next(v for v in result["feature_views"] if v["kind"] == "preprocessing_model")
    assert model["feature_namespace"].startswith("feature-space:")
    assert model["transform_history"] == ["total_area", "qc_rlsc", "log2", "uv"]
    assert model["intensity_scale"] == "log2"
    linear = next(v for v in result["feature_views"] if v["kind"] == "preprocessing_linear")
    assert linear["quantity"] == "qc_rlsc_corrected_intensity"
    # 03 可直接用 pre_imputation 视图的目录作为 preprocessing_input_dir。
    assert result["downstream_preprocessing_input_dir"]


# ============================================================ 共享模块与算法复用
def test_step3_uses_shared_function_and_calls_it_exactly_once_with_ln_input(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    seen = {}

    def spy_fit(log_values, qc_mask, injection, *, frac=0.67, it=3):
        seen["shape"] = log_values.shape
        seen["frac"] = frac
        seen["it"] = it
        seen["qc_mask"] = list(map(bool, qc_mask))
        seen["injection"] = list(map(float, injection))
        seen["log_values"] = np.array(log_values, dtype=float)
        return reference_qc_rlsc(log_values, qc_mask, injection, frac=frac, it=it)

    install_shared(monkeypatch, fit=spy_fit)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    assert result["status"] == "success"
    params = result["steps"][2]["parameters"]
    assert params["frac"] == 0.67 and params["frac_basis"] == "engineering_default"
    assert params["it"] == 3
    assert params["equivalence_claim"] == "variant_not_equivalent"
    assert params["log_base"] == "e" and params["back_transform"] == "exp"
    assert seen["frac"] == 0.67 and seen["it"] == 3
    # 共享函数收到的必须是步骤 2 线性输出的自然对数（log 域），不是线性值本身。
    linear_step2 = pd.read_csv(Path(result["output_dir"]) / "stages" / "normalize" /
                               "feature_table.csv")
    samples = [s for s in ALL_SAMPLES if s not in BLANK]
    np.testing.assert_allclose(
        seen["log_values"], np.log(linear_step2[samples].to_numpy(dtype=float).T), atol=1e-12
    )
    assert seen["log_values"].min() < 0
    assert not np.allclose(seen["log_values"], linear_step2[samples].to_numpy(dtype=float).T)
    assert result["steps"][2]["audit"]["statistical_sufficiency_claim"].startswith("none")


def test_step1_explicitly_disables_intensity_filter(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    step6, feature_matrix, calls = fake_implementation()
    install_faked_modules(monkeypatch, step6=step6, feature_matrix=feature_matrix)
    install_shared(monkeypatch)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    assert result["status"] == "success"
    assert calls["fit"], "step6.fit_feature_preprocessor 必须被调用"
    for entry in calls["fit"]:
        assert entry["config"]["intensity_filter"] is False
    assert result["steps"][0]["parameters"]["intensity_filter"] is False
    # 步骤 2 不得重复做存在率/强度过滤。
    for entry in calls["total_area"]:
        assert entry["kwargs"]["min_presence"] is None
        assert entry["kwargs"]["imputation_method"] == "none"


def test_missing_shared_module_is_a_dependency_error_not_data_status(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    remove_shared(monkeypatch)
    with pytest.raises(core.SharedPreprocessingUnavailable):
        run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                        contrast_id="A_vs_B")


def test_unverifiable_batch_audit_fails_rather_than_passing_silently(tmp_path, monkeypatch):
    def no_audit(values, batch_ids, *, return_audit=True):
        return reference_batch_ratio(values, batch_ids, return_audit=False), {}

    source, metadata = build_feature_table(tmp_path)
    apply_batches(metadata)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch, batch=no_audit)
    result = run_batch_pipeline(
        str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
        batch_column="Batch", group_column="Group",
        batch_effect_assumption="multiplicative",
        batch_effect_evidence="QC drift", contrast_id="A_vs_B")
    assert result["status"] == "failed"
    assert result["steps"][2]["audit"]["status"] == "unverifiable"


# ============================================================ 参数与目录约定
@pytest.mark.parametrize("kwargs, match", [
    ({"recipe": "other_v1"}, "recipe"),
    ({"zero_policy": "add_constant"}, "zero_policy"),
    ({"scaling": "pareto"}, "scaling"),
    ({"contrast_id": ""}, "contrast_id"),
])
def test_invalid_parameters_are_rejected_before_allocating(tmp_path, kwargs, match):
    source, metadata = build_feature_table(tmp_path)
    base = {"contrast_id": "A_vs_B"}
    base.update(kwargs)
    with pytest.raises(ValueError, match=match):
        run_qc_pipeline(str(source), str(tmp_path / "never"), metadata_csv=str(metadata), **base)
    assert not (tmp_path / "never").exists()


def test_non_empty_output_dir_is_refused(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    used = allocate_run(tmp_path, "used")
    (used / "keep.txt").write_text("existing run", encoding="utf-8")
    with pytest.raises(ValueError, match="非空|复用"):
        run_qc_pipeline(str(source), str(used), metadata_csv=str(metadata), contrast_id="A_vs_B")
    assert (used / "keep.txt").read_text(encoding="utf-8") == "existing run"


def test_missing_output_dir_uses_run_directory_allocator(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    created = {}

    def create_run_directory(root):
        created["root"] = str(root)
        path = Path(root) / "20261205_120000_000001"
        path.mkdir(parents=True)
        return str(path)

    monkeypatch.setitem(sys.modules, "src.run_directories",
                        types.SimpleNamespace(create_run_directory=create_run_directory))
    target = tmp_path / "outputspace" / "nested"
    target.parent.mkdir()
    result = run_qc_pipeline(str(source), str(target), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    assert created["root"] == str(target.parent)
    assert Path(result["output_dir"]).name == "20261205_120000_000001"
    assert result["output_dir"] == str(Path(created["root"]) / "20261205_120000_000001")


def test_audit_and_summary_are_written_with_true_parameters(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B", qc_rlsc_frac=0.5, qc_rlsc_it=2)
    audit = json.loads(Path(result["audit_path"]).read_text(encoding="utf-8"))
    assert audit["status"] == "success"
    assert audit["recipe"] == "qc_rlsc_v1"
    assert audit["contrast_id"] == "A_vs_B"
    assert audit["effective_parameters"]["qc_rlsc_frac"] == 0.5
    assert audit["effective_parameters"]["qc_rlsc_it"] == 2
    assert audit["effective_parameters"]["intensity_filter"] is False
    assert len(audit["steps"]) == 6
    assert audit["preprocessing_leakage"] == "qc_rlsc_upstream"
    summary = json.loads(Path(result["summary_path"]).read_text(encoding="utf-8"))
    assert summary["status"] == "success"
    assert Path(result["output_dir"], "pre_statistics", "pre_statistics.log").is_file()


def test_returned_fields_match_contract(tmp_path, monkeypatch):
    source, metadata = build_feature_table(tmp_path)
    install_faked_modules(monkeypatch)
    install_shared(monkeypatch)
    result = run_qc_pipeline(str(source), str(allocate_run(tmp_path)), metadata_csv=str(metadata),
                             contrast_id="A_vs_B")
    for field in ("status", "recipe", "steps", "linear_view", "model_view", "audit_path",
                  "feature_views", "preprocessing_leakage", "failure"):
        assert field in result
    assert result["linear_view"] == f"artifact://{Path(result['output_dir']).name}:linear"
    assert result["model_view"] == f"artifact://{Path(result['output_dir']).name}:model"
    assert result["failure"] is None
