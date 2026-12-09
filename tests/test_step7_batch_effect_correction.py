"""step7 批次效应校正工具单元测试：WaveICA / MetNormalizer / MetaboGroupS。

覆盖：
  - 输入解析（_load_feature_table / _load_metadata / _annotate_samples）
  - WaveICA Python 近似路径（多批次 ANOVA、无批次进样序回归、group 保护不抛错）与 impl 冒烟
  - MetNormalizer Python 等价路径（multiple=5/1、dimension1 语义、无 QC 降级）与 R 官方 metNor（integration）
  - MetNormalizer R 官方产物保留（metnormalizer_official_output/ 4 官方文件 + input/）+ 逐峰 RSD 对比（integration）
  - WaveICA R 官方 1.0 / 2.0 路径（integration，真实 Rscript + rlib_B）
  - MetaboGroupS 官方流程（auto 选优、指定方法、无 QC 跳过、无 group 降级、预处理 NA/0 处理）
    + 组熵表独立 CSV（method×组字段、is_best、与 summary 数值一致）
  - MCP 参数签名与 impl 一致、旧参数（group_align / svr_gamma=0.01）已移除
  - prompt.py 类别映射存在

R 依赖用例带 integration 标记：环境无 Rscript 时自动 skip（与 test_step6 同风格）。

实现定位: src/tools/step7_batch_effect_correction.py
"""

import inspect
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest


def test_official_metnor_failure_preserves_actual_r_error_and_logs(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from src.tools import step7_batch_effect_correction as tool

    frame = pd.DataFrame({'feature_id': ['F1', 'F2'], 'mz': [100., 200.],
                          'rt_med': [20., 30.], 'Q1': [1., 2.], 'Q2': [2., 3.],
                          'Q3': [3., 4.], 'S1': [4., 5.]})
    columns = ['Q1', 'Q2', 'Q3', 'S1']
    samples = [{'is_qc': name.startswith('Q'), 'injection': index + 1}
               for index, name in enumerate(columns)]
    monkeypatch.setattr(tool, '_r_available', lambda name: True)
    monkeypatch.setattr(tool, '_run_r', lambda *args, **kwargs: SimpleNamespace(
        returncode=1, stdout='R_METNOR_ERR: predict.svm: Model is empty!',
        stderr='Package loading warning'))
    with pytest.raises(RuntimeError, match='Model is empty'):
        tool._r_metnormalizer(frame, columns, samples, str(tmp_path), threads=4)
    assert (tmp_path / 'metnormalizer_r_attempt_1_stdout.log').read_text().startswith('R_METNOR_ERR')
    assert (tmp_path / 'metnormalizer_r_attempt_2_stderr.log').read_text() == 'Package loading warning'
    assert (tmp_path / '_metnor_r/data.csv').is_file()


def test_measured_acquisition_order_supplements_metadata_without_batch_guess(tmp_path):
    from src.tools.step7_batch_effect_correction import _load_metadata

    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["Q1", "Q2"], "Group": ["QC", "QC"],
                  "is_qc": [True, True]}).to_csv(metadata, index=False)
    acquisition = tmp_path / "acquisition.csv"
    pd.DataFrame({"sample_id": ["Q1", "Q2"], "acquisition_order": [1, 3],
                  "order_status": ["observed_from_timestamp"] * 2}).to_csv(acquisition, index=False)
    info = _load_metadata(str(metadata), ["Q1", "Q2"], None, None, None, None,
                          acquisition_csv=str(acquisition))
    assert info["meta"]["_injection"].tolist() == [1, 3]
    assert info["meta"]["_batch"].isna().all()
    pd.DataFrame({"Sample": ["Q1", "Q2"], "Injection_Order": [3, 2]}).to_csv(metadata, index=False)
    with pytest.raises(ValueError, match="conflicts"):
        _load_metadata(str(metadata), ["Q1", "Q2"], None, None, None, None,
                        acquisition_csv=str(acquisition))

from src.tools.step7_batch_effect_correction import (
    _annotate_samples,
    _load_feature_table,
    _load_metadata,
    _metabogroups_python,
    _metnormalizer_python,
    _waveica_python,
    batch_effect_correction_metabogroups_impl,
    batch_effect_correction_metnormalizer_impl,
    batch_effect_correction_waveica_impl,
    evaluate_qc_correction,
)

ROOT = Path(__file__).resolve().parent.parent
IN_REAL_1212 = ROOT / "test_py" / "BatchEffectCorrection" / "in" / "real" / "1212x6"


def test_annotate_samples_normalizes_missing_and_numeric_group_labels():
    groups = ["case", float("nan"), None, "nan", " None ", 7]
    meta = pd.DataFrame({
        "_sample": [f"s{i}" for i in range(len(groups))],
        "_batch": ["A"] * len(groups),
        "_group": groups,
        "_is_qc": [False] * len(groups),
        "_injection": [None] * len(groups),
    })

    samples = _annotate_samples(meta["_sample"].tolist(), {"meta": meta})

    assert [sample["group"] for sample in samples] == [
        "case", None, None, None, None, "7"
    ]


# ===================== 测试数据构造 helpers =====================

def _synth(n_feat, n_samp, seed, col_factors=None, drift_slope=0.0):
    """合成强度矩阵（features × samples），可选列（样本）乘性偏移与进样序漂移。"""
    rng = np.random.default_rng(seed)
    X = rng.lognormal(mean=8.0, sigma=0.9, size=(n_feat, n_samp))
    if drift_slope:
        X = X * (1.0 + drift_slope * np.arange(1, n_samp + 1))[None, :]
    if col_factors:
        for factor, idxs in col_factors.items():
            X[:, idxs] = X[:, idxs] * factor
    return X


def _make_pair(tmp_path, X, batches, groups=None, is_qc=None, injection=None):
    """写 feature_table.csv + metadata.csv 到 tmp_path/in，返回 (in_dir, df, sample_cols)。"""
    n_feat, n_samp = X.shape
    df = pd.DataFrame(
        {
            "feature_id": [f"F{i+1:03d}" for i in range(n_feat)],
            "mz": [100.0 + i for i in range(n_feat)],
            "rt_med": [5.0 + i * 0.1 for i in range(n_feat)],
        }
    )
    cols = [f"s{i+1:02d}" for i in range(n_samp)]
    for j, c in enumerate(cols):
        df[c] = X[:, j]
    meta = {"Sample": cols}
    if batches is not None:
        meta["Batch"] = batches
    if groups is not None:
        meta["Group"] = groups
    if is_qc is not None:
        meta["is_qc"] = is_qc
    if injection is not None:
        meta["injection"] = injection
    in_dir = tmp_path / "in"
    in_dir.mkdir(exist_ok=True)
    df.to_csv(in_dir / "feature_table.csv", index=False)
    pd.DataFrame(meta).to_csv(in_dir / "metadata.csv", index=False)
    return in_dir, df, cols


def _load_samples(in_dir):
    """按 impl 的解析链路把输入目录解析成 (df, sample_cols, samples)。"""
    csv = in_dir / "feature_table.csv"
    if not (in_dir / "feature_table.csv").is_file():
        csv = in_dir
    df, sample_cols = _load_feature_table(csv)
    meta_info = _load_metadata(in_dir / "metadata.csv", sample_cols, None, None, None, None)
    samples = _annotate_samples(sample_cols, meta_info)
    return df, sample_cols, samples


def _force_python(monkeypatch):
    """把 _r_available 短路为 False，迫使 impl 走 Python 算法路径（不依赖 R）。"""
    import src.tools.step7_batch_effect_correction as s7

    monkeypatch.setattr(s7, "_r_available", lambda pkg: False)


def _check_result_contract(out_dir, tool, n_features, allow_zero=False):
    result = out_dir / f"{tool}_result.csv"
    summary = out_dir / f"{tool}_summary.txt"
    assert result.is_file(), f"缺少 {result}"
    assert summary.is_file(), f"缺少 {summary}"
    d = pd.read_csv(result)
    assert len(d) == n_features, f"输出特征数 {len(d)} != 输入 {n_features}"
    sample_cols = [c for c in d.columns if c not in ("feature_id", "mz", "rt_med")]
    assert len(sample_cols) > 0, "无样本列"
    mat = d[sample_cols].to_numpy(dtype=float)
    if allow_zero:
        assert np.isfinite(mat).all(), f"存在非有限值 {int((~np.isfinite(mat)).sum())} 个（metnormalizer 允许 0，不允许 NaN/Inf）"
    else:
        assert np.isfinite(mat).all(), f"存在非有限值 {int((~np.isfinite(mat)).sum())} 个"
    return d, summary.read_text(encoding="utf-8")


# ===================== 1. 输入解析 =====================

def test_load_feature_table_missing_feature_id_raises(tmp_path):
    csv = tmp_path / "t.csv"
    pd.DataFrame(
        {"name": ["F1", "F2"], "s1": [1.0, 2.0], "s2": [3.0, 4.0]}
    ).to_csv(csv, index=False)
    with pytest.raises(ValueError, match="feature_id"):
        _load_feature_table(csv)


def test_load_feature_table_compound_alias(tmp_path):
    csv = tmp_path / "t.csv"
    pd.DataFrame(
        {"compound": ["F1", "F2"], "mz": [100.0, 200.0], "rt": [10.0, 20.0], "s1": [1.0, 2.0]}
    ).to_csv(csv, index=False)
    df, sample_cols = _load_feature_table(csv)
    assert "feature_id" in df.columns
    assert (df["feature_id"] == ["F1", "F2"]).all()
    assert sample_cols == ["s1"]


def test_load_feature_table_strips_extension_and_numeric(tmp_path):
    csv = tmp_path / "t.csv"
    pd.DataFrame(
        {"feature_id": ["F1", "F2"], "mz": [100.0, 200.0], "rt_med": [1.0, 2.0],
         "s1.mzML": ["1.5", "2.5"], "s2.raw": ["3", "4"]}
    ).to_csv(csv, index=False)
    df, sample_cols = _load_feature_table(csv)
    assert sample_cols == ["s1", "s2"]
    assert pd.api.types.is_float_dtype(df["s1"])
    assert df["s1"].tolist() == [1.5, 2.5]
    assert df["s2"].tolist() == [3.0, 4.0]


def test_load_metadata_alias_and_qc_parsing(tmp_path):
    """别名（sample_name/batch_id/condition/injection）解析 + QC 值 TRUE/1/qc → True。"""
    X = _synth(5, 4, 1)
    in_dir, _df, sample_cols = _make_pair(
        tmp_path, X, batches=["B1", "B1", "B2", "B2"],
        is_qc=["TRUE", "1", "qc", "FALSE"], injection=[1, 2, 3, 4],
    )
    # 别名化重写：用 sample_name/batch_id/condition 列名
    ft = pd.read_csv(in_dir / "feature_table.csv")
    meta = pd.DataFrame(
        {
            "sample_name": [c + ".mzML" for c in sample_cols],
            "batch_id": ["B1", "B1", "B2", "B2"],
            "condition": ["case", "case", "control", "control"],
            "is_qc": ["TRUE", "1", "qc", "FALSE"],
            "injection": [1, 2, 3, 4],
        }
    )
    meta.to_csv(in_dir / "metadata.csv", index=False)
    _df2, sample_cols2 = _load_feature_table(in_dir / "feature_table.csv")
    info = _load_metadata(in_dir / "metadata.csv", sample_cols2, None, None, None, None)
    assert info["batch_col"] == "batch_id"
    assert info["group_col"] == "condition"
    assert info["qc_col"] == "is_qc"
    assert info["injection_col"] == "injection"
    samples = _annotate_samples(sample_cols2, info)
    assert [s["is_qc"] for s in samples] == [True, True, True, False]
    assert [s["batch"] for s in samples] == ["B1", "B1", "B2", "B2"]
    assert [s["group"] for s in samples] == ["case", "case", "control", "control"]


def test_load_metadata_no_sample_col_raises(tmp_path):
    csv = tmp_path / "meta.csv"
    pd.DataFrame({"foo": ["a", "b"]}).to_csv(csv, index=False)
    with pytest.raises(ValueError, match="样本名列"):
        _load_metadata(csv, ["s1", "s2"], None, None, None, None)


def test_load_metadata_no_intersection_raises(tmp_path):
    csv = tmp_path / "meta.csv"
    pd.DataFrame({"Sample": ["X1", "X2"], "Batch": ["B1", "B2"]}).to_csv(csv, index=False)
    with pytest.raises(ValueError, match="无交集"):
        _load_metadata(csv, ["s1", "s2"], None, None, None, None)


@pytest.mark.parametrize("field", ["batch_column", "group_column", "qc_column", "injection_column"])
def test_load_metadata_explicit_missing_column_is_actionable(tmp_path, field):
    csv = tmp_path / "meta.csv"
    pd.DataFrame({"Sample": ["s1"], "Group": ["case"]}).to_csv(csv, index=False)
    kwargs = dict(batch_column=None, group_column=None, qc_column=None, injection_column=None)
    kwargs[field] = "missing_column"
    with pytest.raises(ValueError, match=field + ".*missing_column"):
        _load_metadata(csv, ["s1"], **kwargs)


def test_annotate_samples_unannotated_recorded(tmp_path):
    X = _synth(3, 3, 2)
    in_dir, _df, sample_cols = _make_pair(
        tmp_path, X, batches=["B1", "B1", "B1"],
        groups=["case", "case", "control"], is_qc=[False, False, False],
    )
    # 元数据只含 s1、s2，缺 s3
    meta = pd.read_csv(in_dir / "metadata.csv").iloc[:2]
    meta.to_csv(in_dir / "metadata.csv", index=False)
    df, sample_cols2 = _load_feature_table(in_dir / "feature_table.csv")
    info = _load_metadata(in_dir / "metadata.csv", sample_cols2, None, None, None, None)
    samples = _annotate_samples(sample_cols2, info)
    assert samples[2]["annotated"] is False
    assert samples[2]["batch"] is None and samples[2]["group"] is None
    assert samples[0]["annotated"] is True
    assert samples[0]["batch"] == "B1"


# ===================== 2. WaveICA Python 路径 =====================

def test_waveica_python_multibatch(tmp_path):
    """多批次合成小数据：Python 路径跑通、形状/有限性。"""
    n_feat, n_samp = 12, 12
    batches = ["A"] * 4 + ["B"] * 4 + ["C"] * 4
    X = _synth(
        n_feat, n_samp, seed=3,
        col_factors={1.0: [0, 1, 2, 3], 2.0: [4, 5, 6, 7], 0.5: [8, 9, 10, 11]},
        drift_slope=0.02,
    )
    in_dir, _df, sample_cols = _make_pair(
        tmp_path, X, batches=batches,
        groups=["case"] * 6 + ["control"] * 6,
        is_qc=[False] * n_samp, injection=list(range(1, n_samp + 1)),
    )
    df, sample_cols2, samples = _load_samples(in_dir)
    corrected, notes = _waveica_python(df, sample_cols2, samples)
    assert corrected.shape == (n_feat, n_samp)
    assert np.isfinite(corrected).all()
    assert isinstance(notes, list) and len(notes) >= 1


def test_waveica_python_group_protection_runs(tmp_path):
    """有 group 保护时（含与 batch、group 均相关的成分）不抛错且输出有效。"""
    n_feat, n_samp = 16, 16
    batches = ["A"] * 8 + ["B"] * 8
    X = _synth(n_feat, n_samp, seed=7, col_factors={1.0: list(range(8)), 2.0: list(range(8, 16))}, drift_slope=0.03)
    in_dir, _df, sample_cols = _make_pair(
        tmp_path, X, batches=batches,
        groups=["case"] * 8 + ["control"] * 8,
        is_qc=[False] * n_samp, injection=list(range(1, n_samp + 1)),
    )
    df, sample_cols2, samples = _load_samples(in_dir)
    corrected, notes = _waveica_python(df, sample_cols2, samples)
    assert corrected.shape == (n_feat, n_samp)
    assert np.isfinite(corrected).all()
    assert any("group" in n for n in notes)  # group 保护逻辑执行过（保留/未识别均会注明）


def test_waveica_python_injection_drift_no_batch(tmp_path):
    """无批次 + 进样序：Python 漂移路径跑通。"""
    n_feat, n_samp = 10, 8
    X = _synth(n_feat, n_samp, seed=5, drift_slope=0.05)
    in_dir, _df, sample_cols = _make_pair(
        tmp_path, X, batches=None,
        groups=None, is_qc=[False] * n_samp, injection=list(range(1, n_samp + 1)),
    )
    df, sample_cols2, samples = _load_samples(in_dir)
    corrected, notes = _waveica_python(df, sample_cols2, samples)
    assert corrected.shape == (n_feat, n_samp)
    assert np.isfinite(corrected).all()
    assert any("进样序" in n or "漂移" in n for n in notes)


def test_waveica_impl_smoke_python_path(tmp_path, monkeypatch):
    """impl 级冒烟（强制 Python 路径）：result.csv / summary.txt 契约。"""
    _force_python(monkeypatch)
    n_feat, n_samp = 10, 8
    X = _synth(n_feat, n_samp, seed=11, col_factors={1.0: [0, 1, 2, 3], 3.0: [4, 5, 6, 7]})
    in_dir, _df, _cols = _make_pair(
        tmp_path, X, batches=["A"] * 4 + ["B"] * 4,
        groups=["case"] * 4 + ["control"] * 4,
        is_qc=[False] * n_samp, injection=list(range(1, n_samp + 1)),
    )
    out_dir = tmp_path / "out"
    batch_effect_correction_waveica_impl(str(in_dir), str(out_dir), metadata_csv=str(in_dir / "metadata.csv"))
    d, summary = _check_result_contract(out_dir, "batch_effect_correction_waveica", n_feat)
    assert "校正方法" in summary
    assert "批次相关成分识别" in summary  # Python 路径注解


# ===================== 3. MetNormalizer =====================

def _metnor_input(tmp_path, seed=13, n_feat=24, n_samp=12, qc_rows=3, **pair_kw):
    batches = ["A"] * 6 + ["B"] * 6
    is_qc = [True] * qc_rows + [False] * (n_samp - qc_rows)
    X = _synth(n_feat, n_samp, seed=seed, col_factors={1.0: list(range(5)), 1.8: list(range(5, 10))}, drift_slope=0.02)
    in_dir, _df, sample_cols = _make_pair(
        tmp_path, X, batches=batches,
        groups=["case"] * n_samp, is_qc=is_qc,
        injection=list(range(1, n_samp + 1)), **pair_kw,
    )
    return in_dir


def test_metnormalizer_python_multiple5(tmp_path):
    in_dir = _metnor_input(tmp_path)
    df, sample_cols, samples = _load_samples(in_dir)
    out, notes = _metnormalizer_python(df, sample_cols, samples, multiple=5)
    assert out.shape == (24, 12)
    assert np.isfinite(out).all()
    assert (out >= 0).all()
    assert any("multiple=5" in n for n in notes)


def test_metnormalizer_python_multiple1(tmp_path):
    in_dir = _metnor_input(tmp_path, seed=17)
    df, sample_cols, samples = _load_samples(in_dir)
    out, notes = _metnormalizer_python(df, sample_cols, samples, multiple=1)
    assert out.shape == (24, 12)
    assert np.isfinite(out).all()
    assert (out >= 0).all()
    assert any("multiple=1" in n for n in notes)


def test_metnormalizer_python_no_qc_degradation(tmp_path):
    """无 QC 时降级（批次中位数对齐）不抛错。"""
    in_dir = _metnor_input(tmp_path, qc_rows=0)
    df, sample_cols, samples = _load_samples(in_dir)
    out, notes = _metnormalizer_python(df, sample_cols, samples, multiple=5)
    assert out.shape == (24, 12)
    assert np.isfinite(out).all()
    assert any("中位数对齐" in n for n in notes)


def test_metnormalizer_python_dimension1_semantics(tmp_path):
    """dimension1=True 输出 = dimension1=False 输出 × 原始 QC 逐峰中位数。"""
    in_dir = _metnor_input(tmp_path, seed=23)
    df, sample_cols, samples = _load_samples(in_dir)
    X = df[sample_cols].to_numpy(dtype=float)
    qc_idx = [i for i, s in enumerate(samples) if s["is_qc"]]
    qc_med = np.nanmedian(X[:, qc_idx], axis=1)
    out_t, _n1 = _metnormalizer_python(df, sample_cols, samples, multiple=5, dimension1=True)
    out_f, _n2 = _metnormalizer_python(df, sample_cols, samples, multiple=5, dimension1=False)
    mask = out_f > 0
    assert mask.any()
    assert np.allclose(out_t[mask], (out_f * qc_med[:, None])[mask], rtol=1e-6)


@pytest.mark.parametrize("qc_count", [0, 2])
def test_metnormalizer_public_rejects_insufficient_qc(tmp_path, monkeypatch, qc_count):
    _force_python(monkeypatch)
    in_dir = _metnor_input(tmp_path, qc_rows=qc_count)
    with pytest.raises(ValueError, match="QC.*3"):
        batch_effect_correction_metnormalizer_impl(
            str(in_dir), str(tmp_path / "out"), metadata_csv=str(in_dir / "metadata.csv"))
    assert not (tmp_path / "out" / "batch_effect_correction_metnormalizer_result.csv").exists()


@pytest.mark.parametrize("bad_value", [np.nan, np.inf])
def test_metnormalizer_public_rejects_unimputed_values(tmp_path, monkeypatch, bad_value):
    _force_python(monkeypatch)
    in_dir = _metnor_input(tmp_path)
    df = pd.read_csv(in_dir / "feature_table.csv")
    df.loc[0, "s01"] = bad_value
    df.to_csv(in_dir / "feature_table.csv", index=False)
    with pytest.raises(ValueError, match="NaN/Inf.*填补|无限值"):
        batch_effect_correction_metnormalizer_impl(
            str(in_dir), str(tmp_path / "out"), metadata_csv=str(in_dir / "metadata.csv"))


def test_metnormalizer_public_requires_real_order_for_multiple1(tmp_path, monkeypatch):
    _force_python(monkeypatch)
    in_dir = _metnor_input(tmp_path)
    meta = pd.read_csv(in_dir / "metadata.csv").drop(columns="injection")
    meta.to_csv(in_dir / "metadata.csv", index=False)
    with pytest.raises(ValueError, match="multiple=1.*真实.*进样"):
        batch_effect_correction_metnormalizer_impl(
            str(in_dir), str(tmp_path / "out"), metadata_csv=str(in_dir / "metadata.csv"), multiple=1)


def test_metnormalizer_python_uses_only_selected_predictors(tmp_path, monkeypatch):
    from sklearn.svm import SVR

    in_dir = _metnor_input(tmp_path)
    df, cols, samples = _load_samples(in_dir)
    widths = []
    original_fit = SVR.fit

    def record_fit(self, X, y, **kwargs):
        widths.append(X.shape[1])
        return original_fit(self, X, y, **kwargs)

    monkeypatch.setattr(SVR, "fit", record_fit)
    _metnormalizer_python(df, cols, samples, multiple=5)
    assert widths == [5] * len(df)


def test_metnormalizer_python_preserves_untrainable_feature(tmp_path):
    in_dir = _metnor_input(tmp_path)
    df, cols, samples = _load_samples(in_dir)
    df.loc[0, cols[:3]] = [0.0, 3.0, 4.0]
    before = df.loc[0, cols].to_numpy(dtype=float)
    result, _notes = _metnormalizer_python(df, cols, samples)
    np.testing.assert_allclose(result[0], before)


def test_metnormalizer_public_does_not_report_success_when_all_fits_fail(tmp_path, monkeypatch):
    from sklearn.svm import SVR

    _force_python(monkeypatch)
    in_dir = _metnor_input(tmp_path)

    def fail_fit(self, X, y, **kwargs):
        raise ValueError("synthetic solver failure")

    monkeypatch.setattr(SVR, "fit", fail_fit)
    with pytest.raises(RuntimeError, match="未成功校正任何特征"):
        batch_effect_correction_metnormalizer_impl(
            str(in_dir), str(tmp_path / "out"), metadata_csv=str(in_dir / "metadata.csv"))


@pytest.mark.integration
def test_metnormalizer_impl_r_path(tmp_path):
    """合成小数据走 R 官方 metNor：summary 出现官方标识。"""
    _rscript_or_skip()
    in_dir = _metnor_input(tmp_path, seed=29)
    out_dir = tmp_path / "out_r"
    batch_effect_correction_metnormalizer_impl(
        str(in_dir), str(out_dir), metadata_csv=str(in_dir / "metadata.csv"), multiple=5,
    )
    _d, summary = _check_result_contract(out_dir, "batch_effect_correction_metnormalizer", 24, allow_zero=True)
    assert "R 官方 metNor" in summary


@pytest.mark.integration
def test_metnormalizer_impl_r_path_official_output(tmp_path):
    """R 官方 metNor 成功：官方产物目录保留（4 官方文件 + input/ 复现输入）；
    summary 含「逐峰 RSD 对比」且校正后 RSD 中位数来自官方 CSV 列（有限、0-100 区间）；
    result.csv 契约（列名/顺序）与改造前一致。"""
    import re

    _rscript_or_skip()
    in_dir = _metnor_input(tmp_path, seed=53)
    out_dir = tmp_path / "out_r"
    batch_effect_correction_metnormalizer_impl(
        str(in_dir), str(out_dir), metadata_csv=str(in_dir / "metadata.csv"), multiple=5,
    )
    # result.csv 契约不变：列名/顺序 = feature_id,mz,rt_med + 样本列（与输入一致）
    d, summary = _check_result_contract(out_dir, "batch_effect_correction_metnormalizer", 24, allow_zero=True)
    assert list(d.columns) == ["feature_id", "mz", "rt_med"] + [f"s{i:02d}" for i in range(1, 13)]

    # 官方产物整目录保留（4 个官方文件 + input/ 复现输入）
    off = out_dir / "metnormalizer_official_output"
    for fn in ("data_svr_normalization.csv", "data_svr_normalization",
               "RSD compare plot.pdf", "normalization_file"):
        assert (off / fn).is_file(), f"官方产物缺失: {off / fn}"
    assert (off / "input" / "data.csv").is_file()
    assert (off / "input" / "sample.info.csv").is_file()

    # 逐峰 RSD 对比：4 行（校正后全部样本 / 校正后 QC / 校正前全部样本 / 校正前 QC）
    assert "逐峰 RSD 对比" in summary
    assert "官方输出" in summary
    assert "本脚本计算" in summary
    assert "官方 R 产物保留" in summary
    nums = []
    for ln in summary.splitlines():
        if "校正后 RSD" in ln or "校正前 RSD" in ln:
            m = re.findall(r"([\d.]+)", ln)
            assert m, f"RSD 行无数值: {ln}"
            nums.append(float(m[-1]))
    assert len(nums) == 4, f"RSD 对比行数 != 4: {nums}"
    for v in nums:
        assert np.isfinite(v) and 0.0 <= v <= 100.0, f"RSD 中位数越界: {v}"

    # 校正后 RSD 中位数必须等于官方 CSV sample.nor.rsd / QC.nor.rsd 的中位数
    off_csv = pd.read_csv(off / "data_svr_normalization.csv")
    assert float(np.nanmedian(off_csv["sample.nor.rsd"])) == pytest.approx(nums[0], abs=0.01)
    assert float(np.nanmedian(off_csv["QC.nor.rsd"])) == pytest.approx(nums[1], abs=0.01)
    # 校正前 RSD 为本脚本从输入原始强度计算（QC 样本 std/mean*100），独立复算校验
    df_in = pd.read_csv(in_dir / "feature_table.csv")
    qc_cols = [f"s{i:02d}" for i in range(1, 4)]  # _metnor_input: 前 3 样本为 QC
    X = df_in[qc_cols].to_numpy(dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        rsd = X.std(axis=1) / X.mean(axis=1) * 100.0
    assert float(np.nanmedian(rsd)) == pytest.approx(nums[3], abs=0.01)


# ===================== 4. MetaboGroupS =====================

def _mg_input(tmp_path, seed=31, n_feat=20, n_samp=12, qc_rows=2):
    X = _synth(n_feat, n_samp, seed=seed, col_factors={1.0: list(range(6)), 1.5: list(range(6, 12))}, drift_slope=0.02)
    groups = (["case"] * 5) + (["control"] * 5) + ([None] * qc_rows)
    is_qc = [False] * 10 + [True] * qc_rows
    batches = ["A"] * 6 + ["B"] * 6
    in_dir, _df, _cols = _make_pair(
        tmp_path, X, batches=batches,
        groups=groups, is_qc=is_qc, injection=list(range(1, n_samp + 1)),
    )
    return in_dir


def test_metabogroups_auto_synthetic(tmp_path):
    in_dir = _mg_input(tmp_path)
    out_dir = tmp_path / "out"
    batch_effect_correction_metabogroups_impl(str(in_dir), str(out_dir), metadata_csv=str(in_dir / "metadata.csv"))
    d, summary = _check_result_contract(out_dir, "batch_effect_correction_metabogroups", 20)
    assert "组熵表" in summary
    assert "自动选优" in summary
    assert "最优方法" in summary
    # 组熵表中应包含 7 方法行
    for m in ("median", "standard", "vsn", "ruv_random", "qc_svr", "eigenms", "qc_rlsc"):
        assert m in summary, f"组熵表缺少方法 {m}"


def test_metabogroups_method_median_single(tmp_path):
    in_dir = _mg_input(tmp_path)
    out_dir = tmp_path / "out"
    batch_effect_correction_metabogroups_impl(
        str(in_dir), str(out_dir), metadata_csv=str(in_dir / "metadata.csv"), method="median",
    )
    d, summary = _check_result_contract(out_dir, "batch_effect_correction_metabogroups", 20)
    assert "指定方法: median" in summary
    assert "自动选优" not in summary


def test_metabogroups_entropy_csv(tmp_path):
    """组熵表独立 CSV：method×组字段齐全、is_best 恰好 1 个（auto）、
    与 summary 组熵表数值一致（抽样比对一行）；result.csv 契约不变。"""
    import re

    in_dir = _mg_input(tmp_path)
    out_dir = tmp_path / "out"
    batch_effect_correction_metabogroups_impl(str(in_dir), str(out_dir), metadata_csv=str(in_dir / "metadata.csv"))
    d, summary = _check_result_contract(out_dir, "batch_effect_correction_metabogroups", 20)
    assert list(d.columns) == ["feature_id", "mz", "rt_med"] + [f"s{i:02d}" for i in range(1, 13)]

    csv_path = out_dir / "batch_effect_correction_metabogroups_group_entropy.csv"
    assert csv_path.is_file(), f"组熵 CSV 缺失: {csv_path}"
    g = pd.read_csv(csv_path)
    # 组列：QC（无组标签 QC 样本的伪组）+ case + control；组间熵列；is_best 标记。
    # _mg_input 仅 2 个 QC → QC-SVR/QC-RLSC 按"QC<3 跳过"，可评方法为其余 5 个
    assert list(g.columns) == ["method", "QC", "case", "control", "intergroup_entropy", "is_best"]
    assert set(g["method"]) == {"median", "standard", "vsn", "ruv_random", "eigenms"}
    assert g["is_best"].sum() == 1, f"is_best 应为恰好 1 个: {g['is_best'].tolist()}"

    # is_best 行 = summary 里的最优方法
    m_best = re.search(r"最优方法: (\S+)", summary)
    assert m_best, "summary 缺最优方法"
    assert g.loc[g["is_best"] == 1, "method"].iloc[0] == m_best.group(1)

    # 抽样比对一行（eigenms）：CSV 数值与 summary 组熵表行一致
    row = g[g["method"] == "eigenms"].iloc[0]
    tbl = None
    for ln in summary.splitlines():
        parts = [p for p in re.split(r"\s{2,}", ln.strip()) if p]
        if len(parts) == 5 and parts[0].split()[-1] == "eigenms":
            tbl = parts
            break
    assert tbl, "summary 组熵表缺 eigenms 行"
    assert float(row["QC"]) == pytest.approx(float(tbl[1]), abs=1e-3)
    assert float(row["case"]) == pytest.approx(float(tbl[2]), abs=1e-3)
    assert float(row["control"]) == pytest.approx(float(tbl[3]), abs=1e-3)
    assert float(row["intergroup_entropy"]) == pytest.approx(float(tbl[4]), abs=1e-3)

    # 单方法模式：只有 1 行且 is_best=1
    out_dir2 = tmp_path / "out2"
    batch_effect_correction_metabogroups_impl(
        str(in_dir), str(out_dir2), metadata_csv=str(in_dir / "metadata.csv"), method="vsn",
    )
    g2 = pd.read_csv(out_dir2 / "batch_effect_correction_metabogroups_group_entropy.csv")
    assert len(g2) == 1 and g2["method"].iloc[0] == "vsn" and g2["is_best"].iloc[0] == 1


@pytest.mark.skipif(not IN_REAL_1212.is_dir(), reason="真实 1212x6 测试数据缺失")
def test_metabogroups_no_qc_real_1212x6(tmp_path):
    """无 QC 数据（真实 1212x6）：QC 方法跳过、剩余方法评估完成。"""
    out_dir = tmp_path / "out"
    batch_effect_correction_metabogroups_impl(str(IN_REAL_1212), str(out_dir),
                                              metadata_csv=str(IN_REAL_1212 / "metadata.csv"))
    n_in = len(pd.read_csv(IN_REAL_1212 / "feature_table.csv"))
    d, summary = _check_result_contract(out_dir, "batch_effect_correction_metabogroups", n_in)
    assert ("跳过" in summary) or ("QC 样本不足" in summary) or ("无 QC" in summary)
    assert "组熵表" in summary
    assert "最优方法" in summary


def test_metabogroups_no_group_degradation(tmp_path):
    """无 group 元数据：明确降级提示并按 median 输出（实现行为）。"""
    n_feat, n_samp = 12, 8
    X = _synth(n_feat, n_samp, seed=37)
    in_dir, _df, _cols = _make_pair(
        tmp_path, X, batches=["A"] * 4 + ["B"] * 4,
        groups=None, is_qc=[False] * n_samp, injection=list(range(1, n_samp + 1)),
    )
    out_dir = tmp_path / "out"
    batch_effect_correction_metabogroups_impl(str(in_dir), str(out_dir), metadata_csv=str(in_dir / "metadata.csv"))
    d, summary = _check_result_contract(out_dir, "batch_effect_correction_metabogroups", n_feat)
    assert "无组信息" in summary
    assert "按 median 归一化输出" in summary


def test_metabogroups_preprocess_na_zero(tmp_path):
    """0→NA、NA>50% 特征被删（输出保留原值）、KNN 填补后保留特征无 NaN。"""
    n_feat, n_samp = 10, 6
    X = _synth(n_feat, n_samp, seed=41)
    # F0001: 4/6 NA → 删除（保留原始值含 NaN）
    X[0, :4] = np.nan
    # F0002: 2/6 NaN + 2 个 0 → 0→NA 后 NA 比例 4/6？ 0 也算缺失 → 会被删；改用 0 与 NA 合计 <50%
    X[1, 0] = 0.0
    X[1, 1] = np.nan
    # F0003: 1/6 NA ≤50% → 保留并填补
    X[2, 0] = np.nan
    in_dir, df, sample_cols = _make_pair(
        tmp_path, X, batches=["A"] * 3 + ["B"] * 3,
        groups=["case"] * 3 + ["control"] * 3,
        is_qc=[False] * n_samp, injection=list(range(1, n_samp + 1)),
    )
    _df, sample_cols2, samples = _load_samples(in_dir)
    out, notes = _metabogroups_python(df, sample_cols2, samples, transform="log2")
    assert out.shape == (n_feat, n_samp)
    # 被删特征（F0001，NA 67%）原样保留
    assert np.isnan(out[0]).sum() == 4
    # 保留特征无 NaN
    assert np.isfinite(out[1:]).all(), f"保留特征存在 NaN: {np.isnan(out[1:]).sum()} 个"
    assert any("删除 NA 比例>50% 的特征（9/10 保留）" in n for n in notes)


# ===================== 5&6. MCP 参数一致性与兼容性 =====================


def test_mcp_params_match_impl():
    from src.mcp_server.server import (
        batch_effect_correction_metabogroups_tool,
        batch_effect_correction_metnormalizer_tool,
        batch_effect_correction_waveica_tool,
    )

    pairs = [
        (batch_effect_correction_waveica_tool, batch_effect_correction_waveica_impl),
        (batch_effect_correction_metnormalizer_tool, batch_effect_correction_metnormalizer_impl),
        (batch_effect_correction_metabogroups_tool, batch_effect_correction_metabogroups_impl),
    ]
    for tool_fn, impl_fn in pairs:
        st, si = inspect.signature(tool_fn), inspect.signature(impl_fn)
        extra = [p for p in st.parameters if p not in si.parameters]
        assert not extra, (
            f"{tool_fn.__name__} 有 impl 不支持的参数: {extra}"
        )
        missing = [p for p in si.parameters if p not in st.parameters]
        assert not missing, (
            f"{impl_fn.__name__} 的参数尚未在 MCP 接线: {missing}"
        )
        # 已接线参数保持与 impl 相同的相对顺序
        assert list(st.parameters) == [p for p in si.parameters if p in st.parameters], (
            f"{tool_fn.__name__} 与 impl 共有参数顺序不一致: "
            f"{list(st.parameters)} vs {[p for p in si.parameters if p in st.parameters]}"
        )
        for name in st.parameters:
            pt, pi = st.parameters[name], si.parameters[name]
            assert pt.default == pi.default, (
                f"{tool_fn.__name__}.{name} 默认值 {pt.default} != impl {pi.default}"
            )


def test_old_params_removed():
    """三个 impl 不再接受旧参数 group_align；metnormalizer 的 svr_gamma 默认 None（非 0.01）。"""
    for fn in (
        batch_effect_correction_waveica_impl,
        batch_effect_correction_metnormalizer_impl,
        batch_effect_correction_metabogroups_impl,
    ):
        assert "group_align" not in inspect.signature(fn).parameters, fn.__name__
    sig = inspect.signature(batch_effect_correction_metnormalizer_impl)
    assert sig.parameters["svr_gamma"].default is None
    assert sig.parameters["multiple"].default == 5
    assert sig.parameters["epsilon"].default == 0.1
    assert sig.parameters["dimension1"].default is True


def test_prompt_category_mapping():
    from src.prompt import _TOOL_CATEGORY_MAP

    for t in (
        "batch_effect_correction_waveica",
        "batch_effect_correction_metnormalizer",
        "batch_effect_correction_metabogroups",
    ):
        assert t in _TOOL_CATEGORY_MAP, t
        assert _TOOL_CATEGORY_MAP[t] == "batch_effect_correction"


# ===================== helpers =====================

def _rscript_or_skip():
    from src.tools._shared import _get_rscript

    try:
        return _get_rscript()
    except FileNotFoundError as e:
        pytest.skip(f"Rscript unavailable: {e}")


# ---------- WaveICA R 官方路径（integration） ----------

@pytest.mark.integration
def test_waveica_r1_impl_multibatch(tmp_path):
    """多批次合成数据走 R 官方 1.0 路径。"""
    _rscript_or_skip()
    n_feat, n_samp = 12, 9
    X = _synth(n_feat, n_samp, seed=43, col_factors={1.0: [0, 1, 2], 2.0: [3, 4, 5], 0.5: [6, 7, 8]})
    batches = ["A"] * 3 + ["B"] * 3 + ["C"] * 3
    in_dir, _df, _cols = _make_pair(
        tmp_path, X, batches=batches,
        groups=["case", "control", "case"] * 3,
        is_qc=[False] * n_samp, injection=list(range(1, n_samp + 1)),
    )
    out_dir = tmp_path / "out"
    batch_effect_correction_waveica_impl(str(in_dir), str(out_dir), metadata_csv=str(in_dir / "metadata.csv"))
    _check_result_contract(out_dir, "batch_effect_correction_waveica", n_feat)
    d, summary = _check_result_contract(out_dir, "batch_effect_correction_waveica", n_feat)
    assert "R 官方 1.0" in summary


@pytest.mark.integration
def test_waveica_r2_impl_no_batch(tmp_path):
    """无批次列、仅进样序 → R 官方 2.0 路径。"""
    _rscript_or_skip()
    n_feat, n_samp = 12, 9
    X = _synth(n_feat, n_samp, seed=47, drift_slope=0.05)
    in_dir, _df, _cols = _make_pair(
        tmp_path, X, batches=None,
        groups=None, is_qc=[False] * n_samp, injection=list(range(1, n_samp + 1)),
    )
    out_dir = tmp_path / "out"
    batch_effect_correction_waveica_impl(str(in_dir), str(out_dir), metadata_csv=str(in_dir / "metadata.csv"))
    d, summary = _check_result_contract(out_dir, "batch_effect_correction_waveica", n_feat)
    assert "R 官方 2.0" in summary


# ===================== QC leave-one-out 独立评价（D3/T3） =====================

_QC_COLS = ["q1", "q2", "q3", "q4", "q5", "b1", "b2", "b3"]
_QC_INJ = {"q1": 1, "q2": 3, "q3": 5, "q4": 7, "q5": 9, "b1": 2, "b2": 4, "b3": 6}


def _qc_eval_fixture(seed=0):
    rng = np.random.default_rng(seed)
    base = np.array([100., 120., 140., 160., 180., 110., 130., 150.])
    X = np.zeros((6, len(_QC_COLS)))
    X[0] = base
    for i in range(1, 5):
        X[i] = X[0] * (1.0 + 0.05 * i) + rng.normal(0, 0.5, len(_QC_COLS))
    X[5] = rng.lognormal(4.0, 0.2, len(_QC_COLS))
    X = np.maximum(X, 1.0)
    frame = pd.DataFrame({
        "feature_id": [f"F{i+1}" for i in range(6)],
        "mz": [100.0 + i for i in range(6)],
        "rt_med": [1.0 + i for i in range(6)],
    })
    for j, col in enumerate(_QC_COLS):
        frame[col] = X[:, j]
    samples = [
        {"sample": c, "is_qc": c.startswith("q"), "injection": _QC_INJ[c],
         "batch": None, "group": None, "annotated": True}
        for c in _QC_COLS
    ]
    return frame, samples, ["q1", "q2", "q3", "q4", "q5"]


def test_qc_leave_one_out_folds_isolate_heldout():
    frame, samples, qc = _qc_eval_fixture()
    result = evaluate_qc_correction(frame, _QC_COLS, samples, predictor_count=3)
    assert result["status"] == "limited"
    assert result["backend"] == "python_sklearn_svr"
    assert result["n_qc"] == 5
    assert len(result["folds"]) == 5
    for fold in result["folds"]:
        assert len(fold["fit_qc_ids"]) == 4
        assert fold["heldout_qc"] not in fold["fit_qc_ids"]
        assert fold["fit_qc_ids"] == [q for q in qc if q != fold["heldout_qc"]]
    for record in result["records"]:
        assert record["fold"] not in record["fit_qc_ids"]
        assert record["feature_id"] not in record["predictor_ids"]


def test_qc_heldout_perturbation_changes_only_that_fold_evaluation():
    frame, samples, _qc = _qc_eval_fixture()
    baseline = evaluate_qc_correction(frame, _QC_COLS, samples, predictor_count=3)
    perturbed = frame.copy()
    perturbed.loc[perturbed["feature_id"] == "F1", "q3"] = (
        perturbed.loc[perturbed["feature_id"] == "F1", "q3"].iloc[0] * 10.0
    )
    changed = evaluate_qc_correction(perturbed, _QC_COLS, samples, predictor_count=3)

    def fingerprint(result, fold):
        return {
            (r["fold"], r["feature_id"]): (
                tuple(r["predictor_ids"]), tuple(r["fit_qc_ids"]), r["status"]
            )
            for r in result["records"] if r["fold"] == fold
        }

    # heldout fold 的 predictor IDs / fit QC / 状态不因该 heldout 目标强度改变
    assert fingerprint(baseline, "q3") == fingerprint(changed, "q3")

    def record(result, fold, feature_id):
        return next(r for r in result["records"]
                    if r["fold"] == fold and r["feature_id"] == feature_id)

    base_record = record(baseline, "q3", "F1")
    changed_record = record(changed, "q3", "F1")
    # 目标峰不作为自身 predictor，因此预测不变，只有 observed/residual 改变
    assert base_record["predicted"] == pytest.approx(changed_record["predicted"])
    assert base_record["residual"] != pytest.approx(changed_record["residual"])


def test_qc_evaluation_does_not_use_biological_samples():
    frame, samples, _qc = _qc_eval_fixture()
    baseline = evaluate_qc_correction(frame, _QC_COLS, samples, predictor_count=3)
    perturbed = frame.copy()
    for col in ("b1", "b2", "b3"):
        perturbed[col] = perturbed[col] * 1e6
    changed = evaluate_qc_correction(perturbed, _QC_COLS, samples, predictor_count=3)
    assert baseline["records"] == changed["records"]


def test_qc_baseline_is_training_qc_median():
    frame, samples, _qc = _qc_eval_fixture()
    result = evaluate_qc_correction(frame, _QC_COLS, samples, predictor_count=3)
    by_feature = frame.set_index("feature_id")
    evaluated = [r for r in result["records"] if r["status"] == "evaluated"]
    assert evaluated
    for record in evaluated:
        train = [q for q in _QC_COLS if q != record["fold"] and q.startswith("q")]
        values = by_feature.loc[record["feature_id"], train].to_numpy(dtype=float)
        values = values[values > 0]
        assert record["baseline_prediction"] == pytest.approx(float(np.median(values)))


def test_qc_missing_heldout_not_evaluated():
    frame, samples, _qc = _qc_eval_fixture()
    frame = frame.copy()
    frame.loc[frame["feature_id"] == "F1", "q3"] = np.nan
    result = evaluate_qc_correction(frame, _QC_COLS, samples, predictor_count=3)
    record = next(r for r in result["records"] if r["fold"] == "q3" and r["feature_id"] == "F1")
    assert record["status"] == "heldout_not_observed_positive"
    assert record["residual"] is None


def test_qc_single_qc_is_unavailable():
    frame, samples, _qc = _qc_eval_fixture()
    result = evaluate_qc_correction(frame, _QC_COLS, samples, qc_samples=["q1"], predictor_count=3)
    assert result["status"] == "unavailable"
    assert result["n_qc"] == 1


def test_qc_detected_basis_requires_states():
    frame, samples, _qc = _qc_eval_fixture()
    with pytest.raises(RuntimeError, match="states"):
        evaluate_qc_correction(frame, _QC_COLS, samples, qc_measurement_basis="detected")


def test_qc_detected_basis_excludes_gapfilled_target():
    frame, samples, _qc = _qc_eval_fixture()
    states = pd.DataFrame("detected", index=frame["feature_id"], columns=_QC_COLS)
    states.loc["F1", "q3"] = "gap_filled"
    legacy = evaluate_qc_correction(frame, _QC_COLS, samples, predictor_count=3)
    detected = evaluate_qc_correction(
        frame, _QC_COLS, samples, predictor_count=3,
        states=states, qc_measurement_basis="detected",
    )
    legacy_record = next(r for r in legacy["records"] if r["fold"] == "q3" and r["feature_id"] == "F1")
    detected_record = next(r for r in detected["records"] if r["fold"] == "q3" and r["feature_id"] == "F1")
    assert legacy_record["status"] == "evaluated"
    assert detected_record["status"] == "heldout_not_observed_positive"


def test_qc_nonpositive_prediction_is_failure_not_zero(monkeypatch):
    from sklearn.svm import SVR

    frame, samples, _qc = _qc_eval_fixture()
    monkeypatch.setattr(SVR, "predict", lambda self, X: np.full(len(X), -1e6))
    result = evaluate_qc_correction(frame, _QC_COLS, samples, predictor_count=3)
    assert result["status"] == "unavailable"
    assert result["records"]
    assert all(r["status"] == "nonpositive_or_nonfinite_prediction" for r in result["records"])
    assert all(r["residual"] is None for r in result["records"])
    assert result["overall"]["n_evaluated"] == 0


# ===================== 实际后端与逐 feature 审计 =====================

def test_metnormalizer_qc_leave_one_out_outputs(tmp_path, monkeypatch):
    import json

    _force_python(monkeypatch)
    in_dir = _metnor_input(tmp_path, qc_rows=5)
    out = tmp_path / "out"
    batch_effect_correction_metnormalizer_impl(
        str(in_dir), str(out), metadata_csv=str(in_dir / "metadata.csv"),
        qc_validation="leave_one_out", multiple=5,
    )
    for name in (
        "batch_effect_correction_metnormalizer_qc_evaluation.json",
        "batch_effect_correction_metnormalizer_qc_evaluation_records.csv",
        "batch_effect_correction_metnormalizer_qc_evaluation_per_qc.csv",
        "batch_effect_correction_metnormalizer_qc_evaluation_per_feature.csv",
        "qc_correction_feature_audit.csv",
        "batch_effect_correction_metnormalizer_backend_audit.json",
    ):
        assert (out / name).is_file(), f"缺少 {name}"
    audit = json.loads(
        (out / "batch_effect_correction_metnormalizer_backend_audit.json").read_text(encoding="utf-8")
    )
    assert audit["backend_used"] == "python_variant"
    assert audit["implementation_is_official"] is False
    summary = (out / "batch_effect_correction_metnormalizer_summary.txt").read_text(encoding="utf-8")
    assert "leave-one-out" in summary
    assert "每 QC 不恶化门槛" in summary


def test_metnormalizer_strict_backend_raises_without_fallback(tmp_path, monkeypatch):
    import src.tools.step7_batch_effect_correction as s7

    in_dir = _metnor_input(tmp_path, qc_rows=5)

    def boom(*args, **kwargs):
        raise RuntimeError("synthetic R failure")

    monkeypatch.setattr(s7, "_r_metnormalizer", boom)
    with pytest.raises(RuntimeError, match="严格模式"):
        batch_effect_correction_metnormalizer_impl(
            str(in_dir), str(tmp_path / "out"), metadata_csv=str(in_dir / "metadata.csv"),
            allow_backend_fallback=False,
        )


def test_backend_audit_records_python_variant(tmp_path, monkeypatch):
    import json

    _force_python(monkeypatch)
    n_feat, n_samp = 10, 8
    X = _synth(n_feat, n_samp, seed=11, col_factors={1.0: [0, 1, 2, 3], 3.0: [4, 5, 6, 7]})
    in_dir, _df, _cols = _make_pair(
        tmp_path, X, batches=["A"] * 4 + ["B"] * 4,
        groups=["case"] * 4 + ["control"] * 4,
        is_qc=[False] * n_samp, injection=list(range(1, n_samp + 1)),
    )
    out_dir = tmp_path / "out"
    batch_effect_correction_waveica_impl(
        str(in_dir), str(out_dir), metadata_csv=str(in_dir / "metadata.csv")
    )
    audit = json.loads(
        (out_dir / "batch_effect_correction_waveica_backend_audit.json").read_text(encoding="utf-8")
    )
    assert audit["backend_used"] == "python_variant"
    assert audit["r_attempted"] is True
    assert (out_dir / "batch_effect_correction_waveica_feature_correction_audit.csv").is_file()
