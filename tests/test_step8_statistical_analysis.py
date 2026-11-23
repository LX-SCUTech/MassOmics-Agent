"""step8 统计分析工具单元测试：mixomics / metax / sklearn / dl / simca / metaboanalyst。

覆盖:
  - 共享辅助函数（_strip_ext / _load_feature_table / _load_metadata / _prepare_data /
    _bh_fdr(R p.adjust 对拍) / _vip_scores / _differential_stats / _significance /
    _build_diff_table / _resolve_metadata_csv / _resolve_kegg_col）
  - 工具行为纯 Python 路径（metax / sklearn / dl 直接引用 test_py 合成数据只读；
    mixomics 用 mock_subprocess_run 强制 R 失败走 Python 回退；metaboanalyst 用
    monkeypatch 模拟 MetaboAnalystR 缺失）
  - R 官方路径 integration（mixomics R 官方、simca ropls 二组成功、MetaboAnalystR
    4.3.0 单变量流程成功）；普通回归另覆盖 simca 多组真实 PLS 路由与真实 6 样本 code21 可见
  - 输出面补齐 contract（第 5 节，字段逐字以 step8_official_output_inventory.md 为准）：
    mixomics 6 个新 CSV + choice.ncomp、metax quant 表/4 散点/ROC/Venn/多组 note、
    simca score_plot/permutation/outlier/ortho（R 与 Python 回退）、metaboanalyst
    VIP/热图/富集说明、server.py 4 工具 description 输出清单静态抽查
  - MCP 注册签名与 impl 一致、prompt.py 类别映射

R 依赖的「期望 R 成功」用例带 integration 标记，环境无 Rscript 时自动 skip
（与 test_step6/step7 同风格）；「期望回退」用例不依赖 R 可用性，始终真实执行。

实现定位: src/tools/step8_statistical_analysis.py
"""

import inspect
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats as sp_stats
from sklearn.cross_decomposition import PLSRegression

import src.tools.step8_statistical_analysis as s8
from src.tools.step8_statistical_analysis import (
    _bh_fdr,
    _build_diff_table,
    _differential_stats,
    _load_feature_table,
    _load_metadata,
    _prepare_data,
    _resolve_kegg_col,
    _resolve_metadata_csv,
    _significance,
    _strip_ext,
    _vip_scores,
    statistical_analysis_dl_impl,
    statistical_analysis_metaboanalyst_impl,
    statistical_analysis_metax_impl,
    statistical_analysis_mixomics_impl,
    statistical_analysis_simca_impl,
    statistical_analysis_sklearn_impl,
)

ROOT = Path(__file__).resolve().parent.parent
IN_SYNTHETIC = ROOT / "test_py" / "StatisticalAnalysis" / "in" / "synthetic"
IN_REAL_2307 = ROOT / "test_py" / "StatisticalAnalysis" / "in" / "real" / "run_20260723_165533"
IN_REAL_2807 = ROOT / "test_py" / "StatisticalAnalysis" / "in" / "real" / "run_20260807_205709"

N_TRUE_DIFF = 40  # 合成数据真实差异特征数（true_diff_features.csv）
N_FEAT_SYNTH = 195  # 200 特征 - 5 个零方差特征（_prepare_data / R 脚本均删除）


# ===================== 测试数据构造 helpers =====================

def _make_input(tmp_path, X, groups, sample_suffix="", extra_meta=None):
    """写 feature_table_filtered_imputed.csv + metadata.csv；返回 input_dir 字符串。"""
    n_feat, n_samp = X.shape
    df = pd.DataFrame({
        "feature_id": [f"F{i + 1:03d}" for i in range(n_feat)],
        "mz": [100.0 + i for i in range(n_feat)],
        "rt_med": [5.0 + i * 0.1 for i in range(n_feat)],
    })
    cols = [f"s{i + 1:02d}{sample_suffix}" for i in range(n_samp)]
    for j, c in enumerate(cols):
        df[c] = X[:, j]
    df.to_csv(tmp_path / "feature_table_filtered_imputed.csv", index=False)
    meta = {"Sample": [f"s{i + 1:02d}{sample_suffix}" for i in range(len(groups))], "Group": groups}
    if extra_meta:
        for k, v in extra_meta.items():
            meta[k] = v
    pd.DataFrame(meta).to_csv(tmp_path / "metadata.csv", index=False)
    return str(tmp_path)


def _copy_synth(tmp_path, groups=None):
    """把合成数据复制进 tmp_path（可改写 metadata 组标签），返回 input_dir 字符串。"""
    shutil.copy(
        IN_SYNTHETIC / "feature_table_filtered_imputed.csv",
        tmp_path / "feature_table_filtered_imputed.csv",
    )
    meta = pd.read_csv(IN_SYNTHETIC / "metadata.csv")
    if groups is not None:
        meta["Group"] = groups
    meta.to_csv(tmp_path / "metadata.csv", index=False)
    return str(tmp_path)


def _true_diff_ids():
    return set(pd.read_csv(IN_SYNTHETIC / "true_diff_features.csv")["feature_id"])


def _rscript_or_skip():
    from src.tools._shared import _get_rscript

    try:
        return _get_rscript()
    except FileNotFoundError as e:
        pytest.skip(f"Rscript unavailable: {e}")


# ===================== 1. 共享辅助函数 =====================

def test_strip_ext():
    assert _strip_ext("DY-1-1.mzML") == "DY-1-1"
    assert _strip_ext("s1.raw") == "s1"
    assert _strip_ext("noext") == "noext"
    assert _strip_ext("a.b.c") == "a.b.c"  # 点号是样本身份的一部分，仅剥除已知文件后缀
    assert _strip_ext(123) == "123"  # 非字符串输入先 str()


def test_load_feature_table_ok_and_shape(tmp_path):
    X = np.ones((3, 4)) * np.arange(4)[None, :] + 1.0
    in_dir = _make_input(tmp_path, X, ["A"] * 4)
    df = _load_feature_table(in_dir)
    assert list(df.columns) == ["feature_id", "mz", "rt_med", "s01", "s02", "s03", "s04"]


def test_load_feature_table_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError, match="特征表不存在"):
        _load_feature_table(str(tmp_path))


def test_load_feature_table_too_few_cols_raises(tmp_path):
    pd.DataFrame({"feature_id": ["F1"], "mz": [1.0], "rt_med": [1.0]}).to_csv(
        tmp_path / "feature_table_filtered_imputed.csv", index=False)
    with pytest.raises(ValueError, match="列数过少"):
        _load_feature_table(str(tmp_path))


def test_load_metadata_case_insensitive(tmp_path):
    csv = tmp_path / "meta.csv"
    pd.DataFrame({"sample": ["s1", "s2"], "GROUP": ["A", "B"]}).to_csv(csv, index=False)
    meta = _load_metadata(str(csv))
    assert list(meta.columns) == ["Sample", "Group"]
    assert meta["Group"].tolist() == ["A", "B"]


def test_load_metadata_missing_col_raises(tmp_path):
    csv = tmp_path / "meta.csv"
    pd.DataFrame({"Sample": ["s1", "s2"]}).to_csv(csv, index=False)
    with pytest.raises(ValueError, match="group"):
        _load_metadata(str(csv))


def test_load_metadata_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError, match="metadata_csv 不存在"):
        _load_metadata(str(tmp_path / "nope.csv"))


def test_prepare_data_alignment_log2_zero_var(tmp_path):
    """样本对齐（仅保留 metadata 命中列）、去零方差、log2(x+1)、feature_info 联动。"""
    rng = np.random.default_rng(3)
    X = rng.lognormal(mean=8.0, sigma=0.9, size=(4, 5))  # 特征 x 样本
    X[0, 2] = 3.0  # 样本 s3 的值设为 3.0（log2(3+1)=2）
    X[3, :] = 100.0  # 零方差特征 → 删除
    in_dir = _make_input(tmp_path, X, ["A", "A", "B", "B"])
    # metadata 只列 s1..s4（缺 s5），并多一个表中不存在的 s99
    meta = pd.read_csv(tmp_path / "metadata.csv")
    extra = pd.DataFrame({"Sample": ["s99"], "Group": ["A"]})
    pd.concat([meta, extra], ignore_index=True).to_csv(tmp_path / "metadata.csv", index=False)

    Xp, groups, feature_info = _prepare_data(in_dir, str(tmp_path / "metadata.csv"))
    assert Xp.shape == (3, 4)  # 4 特征 - 1 零方差；4 样本（s5 被 metadata 排除）
    assert Xp[0, 2] == pytest.approx(2.0)  # log2(3+1)
    assert list(groups.index) == ["s01", "s02", "s03", "s04"]
    assert len(feature_info) == 3
    assert feature_info["feature_id"].tolist() == ["F001", "F002", "F003"]


def test_prepare_data_strip_ext_alignment(tmp_path):
    """样本列名与 metadata 带扩展名（.mzML）时应互相剥扩展名对齐。"""
    X = np.random.default_rng(5).lognormal(mean=8.0, sigma=0.9, size=(3, 3))
    in_dir = _make_input(tmp_path, X, ["A", "A", "B"], sample_suffix=".mzML")
    Xp, groups, _fi = _prepare_data(in_dir, str(tmp_path / "metadata.csv"))
    assert Xp.shape == (3, 3)
    assert list(groups.index) == ["s01", "s02", "s03"]


def test_prepare_data_no_match_raises(tmp_path):
    X = np.random.default_rng(7).lognormal(mean=8.0, sigma=0.9, size=(3, 3))
    _make_input(tmp_path, X, ["A", "A", "B"])
    pd.DataFrame({"Sample": ["x1", "x2"], "Group": ["A", "B"]}).to_csv(
        tmp_path / "metadata.csv", index=False)
    with pytest.raises(ValueError, match="无法匹配"):
        _prepare_data(str(tmp_path), str(tmp_path / "metadata.csv"))


def test_mixomics_binary_r_script_preserves_requested_components(monkeypatch, tmp_path):
    """官方 plsda 不按 nlevels(Y)-1 截断；二组请求 2 个分量时 R 脚本应保留 2。"""
    captured = {}

    class _Proc:
        returncode = 20
        stdout = ""
        stderr = ""

    def fake_run(script):
        captured["script"] = script
        return _Proc()

    monkeypatch.setattr(s8, "_run_r_proc", fake_run)
    statistical_analysis_mixomics_impl(
        str(IN_SYNTHETIC), str(IN_SYNTHETIC / "metadata.csv"), str(tmp_path / "out"),
        ncomp_plsda=2,
    )
    plsda_block = captured["script"].split("plsda_res <- plsda(", 1)[1].split("scale = FALSE", 1)[0]
    assert "nlevels(Y) - 1" not in plsda_block
    assert "ncomp_plsda" in plsda_block


def test_mixomics_cv_uses_per_component_denominators(monkeypatch, tmp_path):
    """CV 错误率每个分量都按自己的样本总数归一化。"""
    class FakePLS:
        def __init__(self, n_components):
            self.n_components = n_components
            self.x_scores_ = np.zeros((8, n_components))

        def fit(self, x, y):
            return self

        def transform(self, x):
            # comp1 ties (half wrong); comp2 perfectly separates classes.
            return np.column_stack([np.zeros(len(x)), x[:, 0]])

    monkeypatch.setattr(s8, "PLSRegression", FakePLS)
    X = np.vstack([
        np.array([0.0] * 4 + [1.0] * 4),
        np.zeros(8),
    ])
    groups = pd.Series(["A"] * 4 + ["B"] * 4)
    s8._mixomics_cv_approx(
        X, groups, FakePLS(2), str(tmp_path), seed=1,
    )
    lines = (tmp_path / "plsda_cv_results.txt").read_text(encoding="utf-8").splitlines()
    start = lines.index("           approx") + 1
    overall = {row.split()[0]: float(row.split()[1]) for row in lines[start:start + 2]}
    assert overall["comp1"] == pytest.approx(0.5)
    assert overall["comp2"] == pytest.approx(0.0)


def test_sklearn_one_component_pca_plot_does_not_index_missing_ratio(tmp_path):
    """ncomp_pca=1 时组合图仍应生成，不访问不存在的 PC2 方差。"""
    X = np.arange(24 * 3, dtype=float).reshape(3, 24) + 1.0
    in_dir = _make_input(tmp_path, X, ["A"] * 12 + ["B"] * 12)
    out = tmp_path / "out"
    statistical_analysis_sklearn_impl(in_dir, str(out), metadata_csv=str(tmp_path / "metadata.csv"), ncomp_pca=1)
    assert (out / "statistical_analysis_sklearn_pca_plsda.png").is_file()


def test_bh_fdr_matches_r_padjust():
    """与 R p.adjust(c(...), 'fdr') 数值一致（含 NA 与 ties）。

    期望值来源：Rscript 一次运行
      p <- c(0.01,0.02,0.03,0.04,0.05,NA,0.5,0.7,0.9,0.9,0.11,0.22)
      p.adjust(p, "fdr")
    输出: 0.11 0.11 0.11 0.11 0.11 NA 0.6875 0.8555555... 0.9 0.9 0.2016666... 0.3457142...
    （本机实测两实现 max|diff| = 4.4e-11，纯浮点截断差）。
    """
    p = np.array([0.01, 0.02, 0.03, 0.04, 0.05, np.nan, 0.5, 0.7, 0.9, 0.9, 0.11, 0.22])
    expected = np.array([
        0.11, 0.11, 0.11, 0.11, 0.11, np.nan,
        0.6875, 0.8555555555555556, 0.9, 0.9, 0.20166666666666666, 0.3457142857142857,
    ])
    got = _bh_fdr(p)
    np.testing.assert_allclose(got, expected, rtol=1e-9, equal_nan=True)
    assert np.isnan(got[5])


def test_bh_fdr_monotone_and_clamped():
    """随机向量：非 NA 的 padj 按原始 p 排序后单调不减、且 ≤1；全 NA 全 NaN。"""
    rng = np.random.default_rng(42)
    p = rng.uniform(0.001, 0.5, 200)
    p[7] = p[13] = np.nan
    q = _bh_fdr(p)
    ok = ~np.isnan(q)
    ordered = q[ok][np.argsort(p[ok])]
    assert np.all(np.diff(ordered) >= 0), "BH-FDR 结果未单调化"
    assert np.nanmax(q) <= 1.0
    assert np.isnan(_bh_fdr([np.nan, np.nan])).all()
    assert _bh_fdr([]).size == 0


def test_vip_scores_shape_nonneg_single_target():
    """sklearn PLSRegression 单目标下 VIP 可算：形状=(n_features)、非负、非全零。"""
    rng = np.random.default_rng(11)
    X = rng.lognormal(mean=8.0, sigma=0.9, size=(60, 12))  # 60 特征 x 12 样本
    y = np.array([0.0] * 6 + [1.0] * 6)
    pls = PLSRegression(n_components=2)
    pls.fit(X.T, y)
    vip = _vip_scores(pls)
    assert vip.shape == (60,)
    assert np.all(vip >= 0)
    assert vip.sum() > 0


def test_mixomics_python_fallback_skips_supervised_models_for_single_replicate(tmp_path, monkeypatch):
    feature = tmp_path / "feature_table.csv"
    feature.write_text(
        "feature_id,mz,rt,S1,S2\nf1,100.1,20.0,10,12\nf2,101.1,21.0,5,7\n",
        encoding="utf-8",
    )
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS1,A\nS2,B\n", encoding="utf-8")
    output = tmp_path / "out"

    def fail_fit(*args, **kwargs):
        raise AssertionError("PLS-DA must not run for single-replicate groups")

    monkeypatch.setattr("src.tools.step8_statistical_analysis._fit_plsda", fail_fit)
    from src.tools.step8_statistical_analysis import _mixomics_python_fallback

    _mixomics_python_fallback(
        str(tmp_path), str(metadata), str(output), 2, 2, "autoscale", 10,
        1.0, 0.05, 0.05, 0.58, True, 123,
    )

    assert (output / "mixomics_skip_supervised.txt").is_file()
    assert (output / "pca_scores.csv").is_file()


def test_differential_stats_two_group_direction_and_welch():
    """两组 t/mannwhitney：stat/pvalue 可算；log2fc = 组2均值-组1均值（组按字母序）。"""
    rng = np.random.default_rng(13)
    X = np.zeros((4, 30))
    # 特征0: A 组样本高（2.0）、B 组低（0.0）→ log2fc = mean(B)-mean(A) < 0
    X[0, 15:] = 2.0
    X[0, :15] = 0.0
    X[0] += rng.normal(0, 0.3, 30)
    # 特征1: B 组高、A 组低 → log2fc > 0
    X[1, :15] = 2.0
    X[1, 15:] = 0.0
    X[1] += rng.normal(0, 0.3, 30)
    # 特征2/3: 无组差异（对照组）
    X[2] = rng.normal(0.0, 1.0, 30)
    X[3] = rng.normal(1.0, 1.0, 30)
    groups = ["B"] * 15 + ["A"] * 15  # 字母序 levels = [A, B]
    stat, pvalue, padj, log2fc = _differential_stats(X, groups, "t")
    assert log2fc[0] < 0 and log2fc[1] > 0  # log2fc = mean(组2=B) - mean(组1=A)
    # scipy ttest_ind(a, b) 统计量 = mean(a) - mean(b)（a=首字母序组）：stat 符号 = -log2fc 符号
    assert stat[0] > 0 and stat[1] < 0
    assert np.isfinite(pvalue[0]) and pvalue[0] < 0.05
    assert abs(log2fc[2]) < 0.5 and abs(log2fc[3]) < 0.5  # 无组差异特征 ≈ 0
    # Welch: 不等方差 t 检验（与 scipy 手动一致）
    v = X[0]
    g0, g1 = v[:15], v[15:]
    _, p_manual = sp_stats.ttest_ind(g0, g1, equal_var=False)
    assert pvalue[0] == pytest.approx(p_manual)
    # mannwhitney 同样可算且方向一致
    _st, _pv, _pa, lfc = _differential_stats(X, groups, "mannwhitney")
    assert lfc[0] < 0 and lfc[1] > 0
    assert np.all(np.isfinite(padj))


def test_differential_stats_anova_multigroup():
    """三组走 one-way ANOVA：log2fc 全 NaN、pvalue/padj 可算。"""
    rng = np.random.default_rng(17)
    f0 = np.concatenate([
        rng.normal(3.0, 0.5, 5), rng.normal(0.0, 0.5, 5), rng.normal(-3.0, 0.5, 5),
    ])  # 有组差异（A>C）
    f1 = rng.normal(0.0, 1.0, 15)  # 无组差异
    X = np.vstack([f0, f1])
    groups = ["A"] * 5 + ["B"] * 5 + ["C"] * 5
    stat, pvalue, padj, log2fc = _differential_stats(X, groups, "t")
    assert np.isnan(log2fc).all()
    assert np.isfinite(stat[0]) and pvalue[0] < 0.05
    assert pvalue[1] > 0.05  # 无差异特征 ANOVA p 不显著
    assert np.all(np.isfinite(padj))


def test_differential_stats_invalid_method_raises():
    X = np.array([[1.0, 2.0, 3.0, 4.0]] * 2)
    with pytest.raises(ValueError, match="test_method"):
        _differential_stats(X, ["A", "A", "B", "B"], "wilcox")


def test_significance_use_fdr_switch():
    """use_fdr=True 用 padj，False 用 pvalue；多组（log2fc 全 NaN）不叠加 |log2fc| 阈值。"""
    pvalue = np.array([1e-9, 1e-9, 1e-9, 1e-9])
    padj = np.array([0.001, 0.2, np.nan, 0.5])
    log2fc = np.array([1.0, 1.0, 1.0, 1.0])
    sig_fdr = _significance(pvalue, padj, log2fc, True, 0.05, 0.05, 0.58)
    sig_raw = _significance(pvalue, padj, log2fc, False, 0.05, 0.05, 0.58)
    assert sig_fdr.tolist() == [True, False, False, False]
    assert sig_raw.tolist() == [True, True, True, True]
    # 多组：log2fc 全 NaN → 仅 p 阈值判定
    multi = _significance(pvalue, padj, np.full(4, np.nan), True, 0.05, 0.05, 0.58)
    assert multi.tolist() == [True, False, False, False]
    # |log2fc| 阈值在两组时生效
    lfc_small = _significance(np.array([1e-9]), np.array([1e-9]), np.array([0.1]), True, 0.05, 0.05, 0.58)
    assert lfc_small.tolist() == [False]


def test_build_diff_table_columns():
    feature_info = pd.DataFrame({
        "feature_id": ["F1", "F2"], "mz": [100.0, 101.0], "rt_med": [5.0, 5.1],
    })
    df = _build_diff_table(
        feature_info,
        stat=np.array([1.0, 2.0]),
        pvalue=np.array([0.01, 0.2]),
        padj=np.array([0.02, 0.3]),
        log2fc=np.array([1.5, -0.1]),
        vip=np.array([2.0, 0.5]),
        significant=np.array([True, False]),
    )
    assert list(df.columns) == [
        "feature_id", "mz", "rt_med", "vip", "statistic", "pvalue", "padj", "log2fc", "significant",
    ]
    assert df["significant"].tolist() == [True, False]


def test_resolve_metadata_csv_explicit_and_auto(tmp_path):
    meta = tmp_path / "metadata.csv"
    meta.write_text("Sample,Group\ns1,A\n", encoding="utf-8")
    # 显式路径
    assert _resolve_metadata_csv(str(tmp_path), str(meta)) == str(meta)
    # 自动发现 metadata.csv
    assert _resolve_metadata_csv(str(tmp_path), None) == str(meta)
    # 自动发现别名（无 metadata.csv 时找 sample_metadata.csv）
    empty = tmp_path / "empty"
    empty.mkdir()
    alias = empty / "sample_metadata.csv"
    alias.write_text("Sample,Group\ns1,A\n", encoding="utf-8")
    assert _resolve_metadata_csv(str(empty), None) == str(alias)


def test_resolve_metadata_csv_missing_raises(tmp_path):
    with pytest.raises(FileNotFoundError, match="metadata_csv 不存在"):
        _resolve_metadata_csv(str(tmp_path), str(tmp_path / "nope.csv"))
    empty = tmp_path / "empty2"
    empty.mkdir()
    with pytest.raises(FileNotFoundError, match="未找到"):
        _resolve_metadata_csv(str(empty), None)


def test_resolve_kegg_col_aliases():
    for col in ("kegg_id", "kegg", "keggid", "kegg_compound_id", "kegg compound id"):
        df = pd.DataFrame({"feature_id": ["F1"], col: ["C00001"]})
        assert _resolve_kegg_col(df) == col
    df = pd.DataFrame({"feature_id": ["F1"], "KEGG": ["C00001"]})  # 大小写不敏感
    assert _resolve_kegg_col(df) == "KEGG"
    assert _resolve_kegg_col(pd.DataFrame({"feature_id": ["F1"]})) is None


# ===================== 2. metax / sklearn / dl（纯 Python 路径） =====================

def _assert_metax_sklearn_contract(out_dir, name_or_tool):
    result = out_dir / f"statistical_analysis_{name_or_tool}_result.csv"
    diff = out_dir / f"statistical_analysis_{name_or_tool}_differential.csv"
    summary = out_dir / f"statistical_analysis_{name_or_tool}_summary.txt"
    assert result.is_file() and diff.is_file() and summary.is_file()
    d = pd.read_csv(result)
    assert list(d.columns) == [
        "feature_id", "mz", "rt_med", "vip", "statistic", "pvalue", "padj", "log2fc", "significant",
    ]
    assert len(d) == N_FEAT_SYNTH
    diff_df = pd.read_csv(diff)
    assert len(diff_df) > 0
    assert (diff_df["significant"] & (diff_df["vip"] >= 1.0)).all()
    return d, summary.read_text(encoding="utf-8")


def test_metax_impl_synthetic(tmp_path):
    out = tmp_path / "out"
    statistical_analysis_metax_impl(str(IN_SYNTHETIC), str(out),
                                    metadata_csv=str(IN_SYNTHETIC / "metadata.csv"))
    d, summary = _assert_metax_sklearn_contract(out, "metax")
    assert (out / "statistical_analysis_metax_volcano_plot.png").is_file()  # 两组 → 火山图
    assert (out / "statistical_analysis_metax_pca_plot.png").is_file()
    assert (out / "statistical_analysis_metax_plsda_plot.png").is_file()
    assert (out / "statistical_analysis_metax_pca_scores.csv").is_file()
    # 显著特征数 > 0；40 真差异 TPR > 0
    sig = d[d["significant"]]
    assert len(sig) > 0
    tpr = len(set(sig["feature_id"]) & _true_diff_ids()) / N_TRUE_DIFF
    assert tpr > 0, f"合成数据 TPR 应为正，实际 {tpr:.3f}"
    assert "significant features" in summary


def test_sklearn_impl_synthetic(tmp_path):
    out = tmp_path / "out"
    statistical_analysis_sklearn_impl(str(IN_SYNTHETIC), str(out),
                                      metadata_csv=str(IN_SYNTHETIC / "metadata.csv"))
    d, summary = _assert_metax_sklearn_contract(out, "sklearn")
    assert (out / "statistical_analysis_sklearn_volcano_plot.png").is_file()
    assert (out / "statistical_analysis_sklearn_pca_plsda.png").is_file()
    sig = d[d["significant"]]
    assert len(sig) > 0
    tpr = len(set(sig["feature_id"]) & _true_diff_ids()) / N_TRUE_DIFF
    assert tpr > 0, f"合成数据 TPR 应为正，实际 {tpr:.3f}"


def test_dl_impl_contract(tmp_path):
    out = tmp_path / "out"
    statistical_analysis_dl_impl(str(IN_SYNTHETIC), str(out),
                                 metadata_csv=str(IN_SYNTHETIC / "metadata.csv"),
                                 n_estimators=100, cv_repeats=2)
    result = out / "statistical_analysis_dl_result.csv"
    preds = out / "statistical_analysis_dl_predictions.csv"
    cm = out / "statistical_analysis_dl_confusion_matrix.png"
    assert result.is_file() and preds.is_file() and cm.is_file()
    d = pd.read_csv(result)
    assert {"rank", "feature_id", "importance", "significant"} <= set(d.columns)
    assert len(d) == 195
    assert (d["rank"] == np.arange(1, len(d) + 1)).all()  # 按 importance 降序排名
    assert (d["rank"].diff().dropna() > 0).all()
    p = pd.read_csv(preds)
    assert {"repeat", "sample", "true_group", "predicted_group"} <= set(p.columns)
    assert len(p) > 0
    summary = (out / "statistical_analysis_dl_summary.txt").read_text(encoding="utf-8")
    assert "cv_accuracy" in summary
    assert "model_type: rf" in summary


def test_dl_impl_invalid_model_type_raises(tmp_path):
    with pytest.raises(ValueError, match="model_type"):
        statistical_analysis_dl_impl(str(IN_SYNTHETIC), str(tmp_path / "out"),
                                     metadata_csv=str(IN_SYNTHETIC / "metadata.csv"),
                                     model_type="xgb", n_estimators=50, cv_repeats=1)


def test_dl_impl_single_group_raises(tmp_path):
    in_dir = _copy_synth(tmp_path, groups=["Case"] * 24)
    with pytest.raises(ValueError, match="至少两个样本组"):
        statistical_analysis_dl_impl(in_dir, str(tmp_path / "out"),
                                     metadata_csv=str(tmp_path / "metadata.csv"),
                                     n_estimators=50, cv_repeats=1)


# ===================== 3. mixomics Python 回退 / metaboanalyst 近似路径 =====================

def test_mixomics_python_fallback_outputs(tmp_path, mock_subprocess_run):
    """mock_subprocess_run(returncode=20) 模拟 R 缺包 → 走 Python 近似回退，产物同名齐全。"""
    mock_subprocess_run(returncode=20)  # R 侧 quit(20) = 缺包约定
    out = tmp_path / "out"
    statistical_analysis_mixomics_impl(str(IN_SYNTHETIC), str(IN_SYNTHETIC / "metadata.csv"), str(out),
                                       ncomp_pca=3, ncomp_plsda=2, top_n_heatmap=20)
    for fname in (
        "pca_scores.csv", "plsda_scores.csv", "vip_scores.csv", "vip_scores_matrix.csv",
        "volcano_results.csv", "differential_metabolites.csv", "differential_metabolites_up.csv",
        "differential_metabolites_down.csv", "heatmap_top_vip.png", "differential_summary.txt",
        "pca_plot.png", "plsda_plot.png", "volcano_plot.png", "plsda_cv_results.txt",
        "sessionInfo.txt",
    ):
        assert (out / fname).is_file(), f"缺少回退产物 {fname}"
    # 回退特征数（去零方差后）
    pca = pd.read_csv(out / "pca_scores.csv", index_col=0)
    assert pca.shape[0] == 24  # 样本数
    assert len(pd.read_csv(out / "volcano_results.csv")) == N_FEAT_SYNTH
    assert len(pd.read_csv(out / "vip_scores.csv")) == N_FEAT_SYNTH
    assert "Python 近似回退" in (out / "sessionInfo.txt").read_text(encoding="utf-8")
    assert (out / "differential_summary.txt").read_text(encoding="utf-8").startswith("Differential metabolites: ")
    # 差异代谢物表含有 VIP 筛选列契约
    diff = pd.read_csv(out / "differential_metabolites.csv")
    assert {"Feature", "log2FC", "VIP", "padj"} <= set(diff.columns)


def test_metaboanalyst_python_path_outputs(tmp_path, monkeypatch):
    """MetaboAnalystR 缺失（探测返回 False）→ Python 近似回退：产物齐全 + summary 标注受限。"""
    monkeypatch.setattr(s8, "_run_metaboanalystr", lambda *a, **k: False)
    out = tmp_path / "out"
    statistical_analysis_metaboanalyst_impl(str(IN_SYNTHETIC), str(out),
                                            metadata_csv=str(IN_SYNTHETIC / "metadata.csv"))
    result = out / "statistical_analysis_metaboanalyst_result.csv"
    assert result.is_file()
    d = pd.read_csv(result)
    assert list(d.columns) == [
        "feature_id", "mz", "rt_med", "statistic", "log2fc", "pvalue", "padj", "significant",
    ]
    assert len(d) == N_FEAT_SYNTH
    assert (out / "statistical_analysis_metaboanalyst_volcano_plot.png").is_file()  # 两组 → 火山图
    assert (out / "statistical_analysis_metaboanalyst_pca_plot.png").is_file()
    assert (out / "statistical_analysis_metaboanalyst_plsda_plot.png").is_file()
    sketch = out / "statistical_analysis_metaboanalyst_enrichment_sketch.csv"
    assert sketch.is_file()
    assert "示意" in sketch.read_text(encoding="utf-8")  # 受限占位
    summary = (out / "statistical_analysis_metaboanalyst_summary.txt").read_text(encoding="utf-8")
    assert "restricted" in summary.splitlines()[0]
    assert "受限" in summary or "Python" in summary
    # Python 近似路径下未产生 MetaboAnalystR 官方输入（探测被 mock 短路）
    assert not (out / "statistical_analysis_metaboanalyst_input.csv").is_file()


def test_metaboanalystr_script_uses_installed_libraries_and_explicit_dpi(tmp_path, monkeypatch):
    """Configured external R libraries are added and the DPI default is explicit."""
    captured = {}

    def fake_run(script):
        captured["script"] = script
        return False

    monkeypatch.setattr(s8, "_run_r_script", fake_run)
    configured_rlib = tmp_path / "r-lib"
    configured_rlib.mkdir()
    monkeypatch.setenv("MOA_R_LIBS", str(configured_rlib))
    out = tmp_path / "out"
    out.mkdir()
    assert not s8._run_metaboanalystr(
        str(IN_SYNTHETIC), str(IN_SYNTHETIC / "metadata.csv"), str(out),
        "mannwhitney", 0.01, 0.02, 0.75, False, 123,
    )
    script = captured["script"]
    assert configured_rlib.as_posix() in script
    assert 'InitDataObjects("conc", "stat", FALSE, default.dpi = 72)' in script
    assert 'nonpar = TRUE, threshp = 0.01' in script
    assert 'pvalType = "raw"' in script
    assert 'tt.method = "wilcox"' in script
    assert 'abs(res_df$log2fc) >= 0.75' in script


# ===================== 4. R 官方路径（integration） =====================

@pytest.mark.integration
def test_metaboanalyst_impl_r_path(tmp_path):
    """Configured environment real-call path validates official output boundaries."""
    rscript = _rscript_or_skip()
    configured_libs = [str(path) for path in s8._resolve_r_libs()]
    lib_expr = ".libPaths(c(" + ", ".join(json.dumps(path) for path in configured_libs) + ", .libPaths())); " if configured_libs else ""
    version_probe = subprocess.run(
        [rscript, "-e", (
            lib_expr +
            'cat(as.character(packageVersion("MetaboAnalystR")))'
        )],
        capture_output=True, text=True, check=False,
    )
    assert version_probe.returncode == 0, version_probe.stderr
    assert version_probe.stdout.strip() == "4.3.0"
    out = tmp_path / "out"
    statistical_analysis_metaboanalyst_impl(
        str(IN_SYNTHETIC), str(out), metadata_csv=str(IN_SYNTHETIC / "metadata.csv"),
        padj_threshold=0.0,
    )

    summary = (out / "statistical_analysis_metaboanalyst_summary.txt").read_text(encoding="utf-8")
    assert summary.splitlines()[0] == "statistical_analysis_metaboanalyst (MetaboAnalystR)"
    result = pd.read_csv(out / "statistical_analysis_metaboanalyst_result.csv")
    assert list(result.columns) == [
        "feature_id", "mz", "rt_med", "statistic", "log2fc", "pvalue", "padj", "significant",
    ]
    assert len(result) == N_FEAT_SYNTH
    assert np.isfinite(result[["mz", "rt_med", "statistic", "log2fc", "pvalue", "padj"]]).all().all()
    assert not result["significant"].astype(bool).any()
    assert (out / "statistical_analysis_metaboanalyst_input.csv").is_file()
    for fallback_only in (
        "statistical_analysis_metaboanalyst_vip.csv",
        "statistical_analysis_metaboanalyst_heatmap.png",
        "statistical_analysis_metaboanalyst_enrichment_note.txt",
    ):
        assert not (out / fallback_only).exists()

@pytest.mark.integration
def test_mixomics_impl_r_path(tmp_path, capsys):
    """合成数据实际调用 R → mixOmics 官方路径成功：sessionInfo.txt 真实 R 会话。"""
    _rscript_or_skip()
    out = tmp_path / "out"
    statistical_analysis_mixomics_impl(str(IN_SYNTHETIC), str(IN_SYNTHETIC / "metadata.csv"), str(out),
                                       ncomp_pca=3, ncomp_plsda=2, top_n_heatmap=20)
    captured = capsys.readouterr()
    # server.py 模块级把 print() 重定向到 stderr（MCP 通道防污染）；若本会话早期
    # 已 import 过 server，impl 的 print 全部进 stderr，故断言需双通道兼容。
    assert "R 官方路径完成" in captured.out + captured.err
    session = (out / "sessionInfo.txt").read_text(encoding="utf-8")
    assert session.startswith("R version")  # 真实 R 会话信息（非回退占位）
    for fname in ("pca_plot.png", "pca_scores.csv", "plsda_scores.csv", "plsda_plot.png",
                  "plsda_cv_results.txt", "vip_scores.csv", "vip_scores_matrix.csv",
                  "volcano_results.csv", "volcano_plot.png", "differential_metabolites.csv",
                  "differential_summary.txt", "heatmap_top_vip.png"):
        assert (out / fname).is_file(), f"缺少 R 官方产物 {fname}"
    diff_summary = (out / "differential_summary.txt").read_text(encoding="utf-8")
    n_diff = int(diff_summary.split(":")[1].strip())
    assert len(pd.read_csv(out / "differential_metabolites.csv")) == n_diff
    # 输出面补齐（inventory §1）：6 个新增官方输出（R 官方路径）+ choice.ncomp 追加进 cv 文件
    for fname in ("pca_explained_variance.csv", "pca_loadings.csv",
                  "plsda_explained_variance.csv", "plsda_loadings.csv",
                  "plsda_loadings_star.csv", "plsda_auc.csv"):
        assert (out / fname).is_file(), f"缺少新增官方产物 {fname}"
    assert "$choice.ncomp" in (out / "plsda_cv_results.txt").read_text(encoding="utf-8")
    ev = pd.read_csv(out / "pca_explained_variance.csv")
    assert list(ev.columns) == ["component", "explained_variance", "cumulative"]
    vel = ev["explained_variance"].to_numpy(dtype=float)
    fin = np.isfinite(vel)
    assert fin.any() and (vel[fin] >= 0).all() and (vel[fin] <= 1).all()
    cum = ev["cumulative"].to_numpy(dtype=float)
    assert np.all(np.diff(cum) >= -1e-9)  # 官方 cum.var 单调不减
    assert len(pd.read_csv(out / "pca_loadings.csv")) == N_FEAT_SYNTH
    auc = pd.read_csv(out / "plsda_auc.csv")
    assert list(auc.columns) == ["component", "auc_label", "AUC.mean", "AUC.sd"]
    auc_mean = auc["AUC.mean"].to_numpy(dtype=float)
    assert (auc_mean > 0).all() and (auc_mean <= 1).all()  # perf(auc=TRUE) 均值 ∈ (0,1]


@pytest.mark.integration
def test_simca_impl_r_path(tmp_path):
    """合成二组数据走 R/ropls：model_summary 含 R2X(cum)/R2Y(cum)/Q2(cum)/pR2Y/pQ2。"""
    _rscript_or_skip()
    out = tmp_path / "out"
    statistical_analysis_simca_impl(str(IN_SYNTHETIC), str(out),
                                    metadata_csv=str(IN_SYNTHETIC / "metadata.csv"),
                                    n_permutations=10)  # permI 调小加速（impl 有 n_permutations 参数）
    summary = (out / "statistical_analysis_simca_summary.txt").read_text(encoding="utf-8")
    assert "R/ropls" in summary
    model_summary = pd.read_csv(out / "statistical_analysis_simca_model_summary.csv")
    for col in ("R2X(cum)", "R2Y(cum)", "Q2(cum)", "pR2Y", "pQ2"):
        assert col in model_summary["metric"].tolist(), f"model_summary 缺 {col}"
    result = out / "statistical_analysis_simca_result.csv"
    assert result.is_file()
    d = pd.read_csv(result)
    assert len(d) > 0
    assert {"feature_id", "vip", "loading_p1", "pcorr", "log2fc", "pvalue", "padj", "significant"} <= set(d.columns)
    assert {"n_permutations", "n_features_retained"} <= set(model_summary["metric"].tolist())
    # 输出面补齐（inventory §3）：score_plot / permutation / outlier / ortho（R/ropls 官方结构）
    assert (out / "statistical_analysis_simca_score_plot.png").is_file()
    perm = pd.read_csv(out / "statistical_analysis_simca_permutation.csv")
    assert list(perm.columns) == ["perm_i", "R2X(cum)", "R2Y(cum)", "Q2(cum)",
                                  "RMSEE", "pre", "ort", "sim"]  # suppLs$permMN 列名逐字
    assert len(perm) >= 2  # 第 1 行 = 真实模型 + permI 行
    assert float(perm["sim"].iloc[0]) == pytest.approx(1.0)
    assert (out / "statistical_analysis_simca_permutation_plot.png").is_file()
    odf = pd.read_csv(out / "statistical_analysis_simca_outlier_distances.csv")
    assert list(odf.columns) == ["sample", "score_distance", "orthogonal_distance",
                                 "sd_threshold", "od_threshold", "is_outlier"]  # .plotF 逐字
    assert len(odf) == 24 and set(odf["is_outlier"].astype(int).unique()) <= {0, 1}
    assert (out / "statistical_analysis_simca_outlier_plot.png").is_file()
    os_ = pd.read_csv(out / "statistical_analysis_simca_ortho_scores.csv", index_col=0)
    assert list(os_.columns) == ["to1"] and len(os_) == 24  # @orthoScoreMN
    ol_ = pd.read_csv(out / "statistical_analysis_simca_ortho_loadings.csv")
    assert list(ol_.columns) == ["Feature", "to1"] and len(ol_) == N_FEAT_SYNTH  # @orthoLoadingMN


def test_simca_multigroup_routes_to_real_plsda(tmp_path, monkeypatch):
    """Multiple groups preserve requested components and never enter Python OPLS."""
    from src.tools import ropls_plsda
    calls = []
    monkeypatch.setattr(ropls_plsda, "run_ropls_plsda", lambda **kw: calls.append(kw))
    def unexpected(*args, **kwargs):
        raise AssertionError("legacy OPLS/fallback must not run")
    monkeypatch.setattr(s8, "_run_r_script_code", unexpected)
    monkeypatch.setattr(s8, "_simca_python_fallback", unexpected)
    in_dir = _copy_synth(tmp_path, groups=["Case"] * 12 + ["Control"] * 8 + ["Treated"] * 4)
    statistical_analysis_simca_impl(in_dir, str(tmp_path / "out"),
        metadata_csv=str(tmp_path / "metadata.csv"), pred_components=4, n_permutations=200)
    assert len(calls) == 1
    assert calls[0]["pred_components"] == 4
    assert calls[0]["n_permutations"] == 200
    with pytest.raises(ValueError, match="two classes"):
        statistical_analysis_simca_impl(in_dir, str(tmp_path / "opls"),
            metadata_csv=str(tmp_path / "metadata.csv"), model_type="oplsda")


def test_simca_missing_backend_requires_explicit_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(s8, "_run_r_script_code", lambda script: 20)
    with pytest.raises(RuntimeError, match="dependency unavailable"):
        statistical_analysis_simca_impl(str(IN_SYNTHETIC), str(tmp_path / "out"),
            metadata_csv=str(IN_SYNTHETIC / "metadata.csv"))


def test_simca_plsda_forwards_validation_scope(tmp_path, monkeypatch):
    """validation_scope/step6 config must be forwarded to the real plsda backend."""
    from src.tools import ropls_plsda
    calls = []
    monkeypatch.setattr(ropls_plsda, "run_ropls_plsda", lambda **kw: calls.append(kw))
    in_dir = _copy_synth(tmp_path, groups=["Case"] * 12 + ["Control"] * 8 + ["Treated"] * 4)
    statistical_analysis_simca_impl(
        in_dir, str(tmp_path / "out"), metadata_csv=str(tmp_path / "metadata.csv"),
        component_selection="cv", max_components=3,
        validation_scope="fold_preprocessing", inner_folds=2,
        preprocessing_input_dir="/data/pre.csv", preprocessing_config={"k": 3},
    )
    assert len(calls) == 1
    assert calls[0]["validation_scope"] == "fold_preprocessing"
    assert calls[0]["inner_folds"] == 2
    assert calls[0]["preprocessing_input_dir"] == "/data/pre.csv"
    assert calls[0]["preprocessing_config"] == {"k": 3}
    with pytest.raises(ValueError, match="validation_scope"):
        statistical_analysis_simca_impl(
            in_dir, str(tmp_path / "out2"), metadata_csv=str(tmp_path / "metadata.csv"),
            validation_scope="bogus")


@pytest.mark.integration
@pytest.mark.skipif(not IN_REAL_2307.is_dir(), reason="真实 6 样本数据缺失")
def test_simca_real_6samples_surfaces_r_failure(tmp_path):
    """真实 215×6 数据：ropls 小样本失败（code=21）必须保持可见。"""
    out = tmp_path / "out"
    with pytest.raises(RuntimeError, match=r"code=21"):
        statistical_analysis_simca_impl(str(IN_REAL_2307), str(out),
                                        metadata_csv=str(IN_REAL_2307 / "metadata.csv"),
                                        n_permutations=10)


def test_mixomics_multigroup_skips_volcano_outputs(tmp_path, mock_subprocess_run):
    """多组（>2）输出 ANOVA 差异表，供下游 mummichog 使用。"""
    mock_subprocess_run(returncode=20)
    in_dir = _copy_synth(tmp_path, groups=["Case"] * 12 + ["Control"] * 8 + ["Treated"] * 4)
    out = tmp_path / "out"
    statistical_analysis_mixomics_impl(in_dir, str(tmp_path / "metadata.csv"), str(out),
                                       ncomp_pca=3, ncomp_plsda=2)
    for fname in ("pca_scores.csv", "plsda_scores.csv", "vip_scores.csv", "sessionInfo.txt"):
        assert (out / fname).is_file()
    assert not (out / "volcano_results.csv").exists()  # 多组无两组差异输出
    assert not (out / "differential_metabolites.csv").exists()
    differential = pd.read_csv(out / "differential_feature_table.csv")
    assert list(differential.columns) == [
        "feature_id", "mz", "rt_med", "vip", "statistic", "pvalue", "padj",
        "log2fc", "significant",
    ]
    assert len(differential) == N_FEAT_SYNTH
    assert differential["pvalue"].notna().all()
    assert differential["padj"].notna().all()
    assert differential["log2fc"].isna().all()


# ===================== 5. 输出面补齐 contract =====================
# 新增官方输出回归断言：字段名/列名逐字以
# temporary_script/statistical_research/step8_official_output_inventory.md 为准。
# R 官方路径用例复用第 4 节既有 integration（test_mixomics_impl_r_path /
# test_simca_impl_r_path / test_simca_multigroup_routes_to_real_plsda 已就地追加断言）。

def test_contract_mixomics_fallback_new_outputs(tmp_path, mock_subprocess_run):
    """输出面补齐 contract：mock R 失败 → Python 回退同样产出 6 个新 CSV（列名逐字）。"""
    mock_subprocess_run(returncode=20)  # R 侧 quit(20) = 缺包约定
    out = tmp_path / "out"
    statistical_analysis_mixomics_impl(str(IN_SYNTHETIC), str(IN_SYNTHETIC / "metadata.csv"), str(out),
                                       ncomp_pca=3, ncomp_plsda=1, top_n_heatmap=20)
    # pca/plsda 解释方差（官方 prop_expl_var$X / cum.var；plsda cumulative 为 cumsum 自算）
    for fname in ("pca_explained_variance.csv", "plsda_explained_variance.csv"):
        ev = pd.read_csv(out / fname)
        assert list(ev.columns) == ["component", "explained_variance", "cumulative"]
        vals = ev["explained_variance"].to_numpy(dtype=float)
        fin = np.isfinite(vals)
        assert fin.any() and (vals[fin] >= 0).all() and (vals[fin] <= 1).all()
        cum = ev["cumulative"].to_numpy(dtype=float)
        assert np.all(np.diff(cum[np.isfinite(cum)]) >= -1e-9)  # cumulative 单调不减
    # 载荷（官方 loadings$X / loadings.star[[1]]，第 1 列 Feature + 分量列）
    for fname, comp_prefix in (("pca_loadings.csv", "PC"), ("plsda_loadings.csv", "comp"),
                               ("plsda_loadings_star.csv", "comp")):
        ld = pd.read_csv(out / fname)
        assert ld.columns[0] == "Feature"
        comp_cols = list(ld.columns[1:])
        assert len(comp_cols) >= 1 and all(c.startswith(comp_prefix) for c in comp_cols)
        assert len(ld) == N_FEAT_SYNTH
    # plsda_auc.csv（官方 perf(auc=TRUE)：component, auc_label, AUC.mean, AUC.sd）
    auc = pd.read_csv(out / "plsda_auc.csv")
    assert list(auc.columns) == ["component", "auc_label", "AUC.mean", "AUC.sd"]
    am = auc["AUC.mean"].to_numpy(dtype=float)
    ok = np.isfinite(am)
    assert ok.any() and (am >= 0).all() and (am <= 1).all()
    # plsda_cv_results.txt 追加官方 choice.ncomp（最小错误率分量退化规则）
    assert "$choice.ncomp" in (out / "plsda_cv_results.txt").read_text(encoding="utf-8")


def test_contract_metax_quant_table_and_plots(tmp_path):
    """输出面补齐 contract：metax 两组 → 官方 quant 表（字段逐字）+ 4 散点 + ROC + Venn。"""
    out = tmp_path / "out"
    statistical_analysis_metax_impl(str(IN_SYNTHETIC), str(out),
                                    metadata_csv=str(IN_SYNTHETIC / "metadata.csv"))
    quant = pd.read_csv(out / "statistical_analysis_metax_quant_table.csv")
    assert list(quant.columns) == [
        "ID", "ratio", "t.test_p.value", "wilcox.test_p.value",
        "t.test_p.value_BHcorrect", "wilcox.test_p.value_BHcorrect",
        "roc", "lowROC", "upROC", "VIP", "sample",
    ]  # 官方 quant.txt 字段逐字（R/metaX.R:1483-1615 + R/ROC.R:73-74）
    assert len(quant) == N_FEAT_SYNTH
    ratio = quant["ratio"].to_numpy(dtype=float)
    fr = np.isfinite(ratio)
    assert fr.any() and ratio[fr].min() > 0  # 官方均值比 mean(case)/mean(control) > 0
    assert quant["sample"].nunique() == 1 and ":" in quant["sample"].iloc[0]  # 比较对 "<case>:<control>"
    # 4 张官方峰统计散点图 + log2ratio 直方图
    for name in ("ttest", "ttest_fdr", "wilcox", "wilcox_fdr"):
        assert (out / f"statistical_analysis_metax_log2fc_pvalue_{name}.png").is_file()
    assert (out / "statistical_analysis_metax_log2fc_hist.png").is_file()
    # 逐特征 ROC（官方 pROC AUC + bootstrap CI）
    roc = pd.read_csv(out / "statistical_analysis_metax_roc.csv")
    assert list(roc.columns) == ["feature_id", "auroc", "ci_low", "ci_high"]
    am = roc["auroc"].to_numpy(dtype=float)
    lo = roc["ci_low"].to_numpy(dtype=float)
    hi = roc["ci_high"].to_numpy(dtype=float)
    m = np.isfinite(am)
    assert m.any() and (am[m] >= 0).all() and (am[m] <= 1).all()  # auroc ∈ [0,1]
    assert (am[m] > 0).any()  # 数据含判别信号
    mc = m & np.isfinite(lo) & np.isfinite(hi)
    assert (lo[mc] <= am[mc]).all() and (hi[mc] >= am[mc]).all()  # lowROC ≤ auroc ≤ upROC
    # 显著性 Venn 集合（官方 sigA/sigB/sigC 定义）
    assert (out / "statistical_analysis_metax_significance_venn.png").is_file()
    sets = pd.read_csv(out / "statistical_analysis_metax_significance_sets.csv")
    assert list(sets.columns) == ["feature_id", "t_test_bh_sig", "wilcox_bh_sig",
                                  "vip_sig", "intersection"]
    assert len(sets) == N_FEAT_SYNTH
    # quant 表 roc 与独立 roc.csv 同源一致
    np.testing.assert_allclose(quant["roc"].to_numpy(dtype=float), am, equal_nan=True)


def test_contract_metax_multigroup_note(tmp_path):
    """输出面补齐 contract：metax 三组 → ratioPairs 逐对输出并写说明。"""
    in_dir = _copy_synth(tmp_path, groups=["Case"] * 12 + ["Control"] * 8 + ["Treated"] * 4)
    out = tmp_path / "out"
    statistical_analysis_metax_impl(in_dir, str(out), metadata_csv=str(tmp_path / "metadata.csv"))
    note = out / "statistical_analysis_metax_multigroup_note.txt"
    assert note.is_file()
    assert "ratioPairs" in note.read_text(encoding="utf-8")  # 官方多组逐对比较策略说明
    quant = pd.read_csv(out / "statistical_analysis_metax_quant_table.csv")
    assert len(quant) == 2 * N_FEAT_SYNTH
    assert set(quant["sample"]) == {"Control:Case", "Treated:Case"}


def test_metax_explicit_ratio_pair_controls_ratio_direction(tmp_path):
    """ratioPairs 冒号左侧为 case；quant ratio 必须按显式方向计算。"""
    X = np.array([
        [8.0, 10.0, 12.0, 10.0, 16.0, 20.0, 24.0, 20.0],
        [5.0] * 4 + [5.0] * 4,
    ])
    in_dir = _make_input(tmp_path, X, ["Control"] * 4 + ["Case"] * 4)
    out = tmp_path / "out"
    statistical_analysis_metax_impl(
        in_dir, str(out), metadata_csv=str(tmp_path / "metadata.csv"), ratio_pairs="Control:Case"
    )
    quant = pd.read_csv(out / "statistical_analysis_metax_quant_table.csv")
    assert quant["sample"].unique().tolist() == ["Control:Case"]
    assert quant.loc[quant["ID"] == "F001", "ratio"].iloc[0] == pytest.approx(0.5)
    _stat, p_manual = sp_stats.ttest_ind([8.0, 10.0, 12.0, 10.0], [16.0, 20.0, 24.0, 20.0], equal_var=False)
    assert quant.loc[quant["ID"] == "F001", "t.test_p.value"].iloc[0] == pytest.approx(p_manual)


def test_metax_multigroup_ratio_pairs_write_pairwise_outputs(tmp_path):
    """多组按显式 ratioPairs 逐对运行并合并 quant 表，不再走 ANOVA 跳过。"""
    in_dir = _copy_synth(tmp_path, groups=["Case"] * 8 + ["Control"] * 8 + ["Treated"] * 8)
    out = tmp_path / "out"
    statistical_analysis_metax_impl(
        in_dir, str(out), metadata_csv=str(tmp_path / "metadata.csv"),
        ratio_pairs="Case:Control;Treated:Control",
    )
    quant = pd.read_csv(out / "statistical_analysis_metax_quant_table.csv")
    assert set(quant["sample"].dropna().unique()) == {"Case:Control", "Treated:Control"}
    assert len(quant) == 2 * N_FEAT_SYNTH
    assert (out / "comparisons" / "Case_Control" / "statistical_analysis_metax_roc.csv").is_file()
    assert (out / "comparisons" / "Treated_Control" / "statistical_analysis_metax_roc.csv").is_file()


def test_non_dependency_r_failure_is_visible(monkeypatch):
    """非缺包 R 失败必须抛出并保留退出码/stderr，而不是静默 Python 回退。"""
    class _Proc:
        returncode = 7
        stdout = ""
        stderr = "model failed"

    monkeypatch.setattr(s8, "_run_r_proc", lambda script: _Proc())
    with pytest.raises(RuntimeError, match=r"code=7.*model failed"):
        s8._run_r_script("stop('model failed')")


def test_contract_simca_python_fallback_new_outputs(tmp_path, monkeypatch):
    """输出面补齐 contract：simca Python 回退（2 组，R 强制失败）→ 新输出同名存在。"""
    monkeypatch.setattr(s8, "_run_r_script_code", lambda r_script: 20)  # ropls 缺失约定
    out = tmp_path / "out"
    statistical_analysis_simca_impl(str(IN_SYNTHETIC), str(out),
                                    metadata_csv=str(IN_SYNTHETIC / "metadata.csv"),
                                    n_permutations=5, allow_python_fallback=True)
    # 回退无置换分布：同结构空表 + note
    perm = pd.read_csv(out / "statistical_analysis_simca_permutation.csv")
    assert list(perm.columns) == ["perm_i", "R2X(cum)", "R2Y(cum)", "Q2(cum)",
                                  "RMSEE", "pre", "ort", "sim"]
    assert len(perm) == 0
    assert (out / "statistical_analysis_simca_permutation.note.txt").is_file()
    assert (out / "statistical_analysis_simca_score_plot.png").is_file()
    odf = pd.read_csv(out / "statistical_analysis_simca_outlier_distances.csv")
    assert list(odf.columns) == ["sample", "score_distance", "orthogonal_distance",
                                 "sd_threshold", "od_threshold", "is_outlier"]
    assert len(odf) == 24 and set(odf["is_outlier"].astype(int).unique()) <= {0, 1}
    assert (out / "statistical_analysis_simca_outlier_plot.png").is_file()
    # OPLS-DA 回退含 1 个正交分量 → ortho 得分/载荷 CSV（官方 orthoScoreMN/orthoLoadingMN）
    os_ = pd.read_csv(out / "statistical_analysis_simca_ortho_scores.csv", index_col=0)
    assert list(os_.columns) == ["to1"] and len(os_) == 24
    ol_ = pd.read_csv(out / "statistical_analysis_simca_ortho_loadings.csv")
    assert list(ol_.columns) == ["Feature", "to1"] and len(ol_) == N_FEAT_SYNTH


def test_contract_metaboanalyst_vip_heatmap_note(tmp_path, monkeypatch):
    """输出面补齐 contract：metaboanalyst Python 近似 → vip.csv 降序 + 热图 + 富集说明。"""
    monkeypatch.setattr(s8, "_run_metaboanalystr", lambda *a, **k: False)
    out = tmp_path / "out"
    statistical_analysis_metaboanalyst_impl(str(IN_SYNTHETIC), str(out),
                                            metadata_csv=str(IN_SYNTHETIC / "metadata.csv"))
    vip = pd.read_csv(out / "statistical_analysis_metaboanalyst_vip.csv")
    assert list(vip.columns) == ["feature_id", "mz", "rt_med", "VIP"]  # Python surrogate 输出契约
    assert len(vip) == N_FEAT_SYNTH
    v = vip["VIP"].to_numpy(dtype=float)
    assert np.isfinite(v).all() and (v >= 0).all()
    assert (np.diff(v) <= 1e-12).all()  # surrogate VIP 降序
    assert v[0] > 0  # top VIP > 0
    assert (out / "statistical_analysis_metaboanalyst_heatmap.png").is_file()  # PlotHeatMap 近似
    note = out / "statistical_analysis_metaboanalyst_enrichment_note.txt"
    assert note.is_file()
    assert "kegg" in note.read_text(encoding="utf-8").lower()  # 说明缺 kegg_id 无法真实富集


def test_contract_mcp_descriptions_list_new_outputs():
    """输出面补齐 contract：server.py 4 个工具 description 已罗列新增输出文件名（静态抽查）。"""
    server_src = (ROOT / "src" / "mcp_server" / "server.py").read_text(encoding="utf-8")

    def tool_desc(name: str, impl: str) -> str:
        start = server_src.index(f'name="{name}"')
        return server_src[start: server_src.index(f"async def {impl}", start)]

    mix = tool_desc("statistical_analysis_mixomics", "statistical_analysis_mixomics_tool")
    for f in ("pca_explained_variance.csv", "pca_loadings.csv",
              "plsda_explained_variance.csv", "plsda_loadings.csv",
              "plsda_loadings_star.csv", "plsda_auc.csv"):
        assert f in mix, f"mixomics description 缺 {f}"
    metax = tool_desc("statistical_analysis_metax", "statistical_analysis_metax_tool")
    for f in ("statistical_analysis_metax_quant_table.csv",
              "statistical_analysis_metax_roc.csv",
              "statistical_analysis_metax_significance_venn.png",
              "statistical_analysis_metax_multigroup_note.txt"):
        assert f in metax, f"metax description 缺 {f}"
    sim = tool_desc("statistical_analysis_simca", "statistical_analysis_simca_tool")
    for f in ("statistical_analysis_simca_score_plot.png",
              "statistical_analysis_simca_permutation.csv",
              "statistical_analysis_simca_outlier_distances.csv",
              "statistical_analysis_simca_ortho_scores.csv"):
        assert f in sim, f"simca description 缺 {f}"
    mba = tool_desc("statistical_analysis_metaboanalyst", "statistical_analysis_metaboanalyst_tool")
    for f in ("statistical_analysis_metaboanalyst_vip.csv",
              "statistical_analysis_metaboanalyst_heatmap.png",
              "statistical_analysis_metaboanalyst_enrichment_note.txt"):
        assert f in mba, f"metaboanalyst description 缺 {f}"


# ===================== 6&7. MCP 签名一致性与类别映射 =====================

def test_mcp_params_match_impl():
    from src.mcp_server.server import (
        statistical_analysis_dl_tool,
        statistical_analysis_metaboanalyst_tool,
        statistical_analysis_metax_tool,
        statistical_analysis_mixomics_tool,
        statistical_analysis_simca_tool,
        statistical_analysis_sklearn_tool,
    )

    pairs = [
        (statistical_analysis_mixomics_tool, statistical_analysis_mixomics_impl),
        (statistical_analysis_metax_tool, statistical_analysis_metax_impl),
        (statistical_analysis_sklearn_tool, statistical_analysis_sklearn_impl),
        (statistical_analysis_dl_tool, statistical_analysis_dl_impl),
        (statistical_analysis_simca_tool, statistical_analysis_simca_impl),
        (statistical_analysis_metaboanalyst_tool, statistical_analysis_metaboanalyst_impl),
    ]
    for tool_fn, impl_fn in pairs:
        st, si = inspect.signature(tool_fn), inspect.signature(impl_fn)
        assert list(st.parameters) == list(si.parameters), (
            f"{tool_fn.__name__} 与 {impl_fn.__name__} 参数名不一致: "
            f"{list(st.parameters)} vs {list(si.parameters)}"
        )
        for name in st.parameters:
            pt, pi = st.parameters[name], si.parameters[name]
            assert pt.default == pi.default, (
                f"{tool_fn.__name__}.{name} 默认值 {pt.default} != impl {pi.default}"
            )


def test_mcp_output_dir_and_metadata_csv_contract():
    """6 个工具均含 output_dir；mixomics/metax/sklearn 的 metadata_csv 必填，
    simca/metaboanalyst 默认 None（自动发现）。"""
    from src.mcp_server.server import (
        statistical_analysis_dl_tool,
        statistical_analysis_metaboanalyst_tool,
        statistical_analysis_metax_tool,
        statistical_analysis_mixomics_tool,
        statistical_analysis_simca_tool,
        statistical_analysis_sklearn_tool,
    )

    all_tools = [
        statistical_analysis_mixomics_tool, statistical_analysis_metax_tool,
        statistical_analysis_sklearn_tool, statistical_analysis_dl_tool,
        statistical_analysis_simca_tool, statistical_analysis_metaboanalyst_tool,
    ]
    for fn in all_tools:
        assert "output_dir" in inspect.signature(fn).parameters, fn.__name__
        assert "metadata_csv" in inspect.signature(fn).parameters, fn.__name__
    for fn in (statistical_analysis_mixomics_tool, statistical_analysis_metax_tool,
               statistical_analysis_sklearn_tool):
        p = inspect.signature(fn).parameters["metadata_csv"]
        assert p.default is inspect.Parameter.empty, f"{fn.__name__}.metadata_csv 应为必填"
    for fn in (statistical_analysis_simca_tool, statistical_analysis_metaboanalyst_tool):
        assert inspect.signature(fn).parameters["metadata_csv"].default is None


def test_prompt_category_mapping():
    from src.prompt import _TOOL_CATEGORY_MAP

    for t in (
        "statistical_analysis_mixomics",
        "statistical_analysis_metax",
        "statistical_analysis_sklearn",
        "statistical_analysis_dl",
        "statistical_analysis_simca",
        "statistical_analysis_metaboanalyst",
    ):
        assert t in _TOOL_CATEGORY_MAP, t
        assert _TOOL_CATEGORY_MAP[t] == "statistical_analysis"


# ===================== 8. D1/D3 mixOmics 字段兼容与筛选子集 =====================
# 覆盖 AC05/06/07/08：解释方差新旧字段兼容与校验、全量/筛选子集分离、
# VIP 阈值边界与合法零命中、缺失 VIP 报错、多组不产出两组输出、
# vip_gt_1.csv 固定字面阈值、设计不足（仅 PCA）分支按实际范围校验。
# R 字段分支的静态断言只证明脚本兼容；真实 R 行为由主 Agent 运行 integration 验证。

def _binary_separated_input(tmp_path, n_feat=4, n_per=3):
    """每个特征两组强分离（t 检验显著、|log2FC| 大）。"""
    base = np.arange(1.0, n_feat + 1.0)[:, None]
    noise = np.array([0.0, 0.1, -0.1])[None, :n_per]
    X = np.hstack([base + noise, base * 40.0 + noise])
    return _make_input(tmp_path, X, ["A"] * n_per + ["B"] * n_per)


def _multigroup_separated_input(tmp_path, n_feat=4, n_per=4):
    """每个特征三组强分离（ANOVA 显著、log2fc 应为 NA）。"""
    base = np.arange(1.0, n_feat + 1.0)[:, None]
    noise = np.linspace(-0.1, 0.1, n_per)[None, :]
    X = np.hstack([base + noise, base + 50.0 + noise, base + 100.0 + noise])
    return _make_input(tmp_path, X, ["A"] * n_per + ["B"] * n_per + ["C"] * n_per)


def test_mixomics_r_script_uses_version_compatible_explained_variance_fields(monkeypatch, tmp_path):
    """D3/AC06：R 脚本兼容新旧字段、记录运行时 provenance、不再写死成功版本。"""
    captured = {}

    class _Proc:
        returncode = 20
        stdout = ""
        stderr = ""

    def fake_run(script):
        captured["script"] = script
        return _Proc()

    monkeypatch.setattr(s8, "_run_r_proc", fake_run)
    X = np.linspace(1.0, 8.0, 8 * 6).reshape(8, 6) + 1.0
    in_dir = _make_input(tmp_path, X, ["A"] * 3 + ["B"] * 3)
    out = tmp_path / "out"
    statistical_analysis_mixomics_impl(in_dir, str(tmp_path / "metadata.csv"), str(out))
    script = captured["script"]
    assert "resolve_expl_var" in script
    assert "prop_expl_var$X" in script
    assert "explained_variance$X" in script  # 旧版 PLS-DA 字段
    assert "explained_variance" in script   # 旧版 PCA 数值向量字段
    assert "mixomics_runtime_info.txt" in script
    assert "mixOmics 6.30.0" not in script  # 不写死成功版本提示


def test_validate_explained_variance_accepts_and_rejects(tmp_path):
    """AC06：错误对象（长度/非有限/越界/累计不一致）明确失败，不用其他字段掩盖。"""
    from src.tools.step8_statistical_analysis import _validate_explained_variance

    good = tmp_path / "good.csv"
    pd.DataFrame({
        "component": ["PC1", "PC2"],
        "explained_variance": [0.5, 0.25],
        "cumulative": [0.5, 0.75],
    }).to_csv(good, index=False)
    _validate_explained_variance(str(good), 2)

    bad_len = tmp_path / "bad_len.csv"
    pd.DataFrame({
        "component": ["PC1"], "explained_variance": [0.5], "cumulative": [0.5],
    }).to_csv(bad_len, index=False)
    with pytest.raises(ValueError, match="分量数"):
        _validate_explained_variance(str(bad_len), 2)

    bad_nan = tmp_path / "bad_nan.csv"
    pd.DataFrame({
        "component": ["PC1", "PC2"],
        "explained_variance": [0.5, np.nan],
        "cumulative": [0.5, 0.5],
    }).to_csv(bad_nan, index=False)
    with pytest.raises(ValueError, match="非有限"):
        _validate_explained_variance(str(bad_nan), 2)

    bad_range = tmp_path / "bad_range.csv"
    pd.DataFrame({
        "component": ["PC1", "PC2"],
        "explained_variance": [0.5, 1.5],
        "cumulative": [0.5, 2.0],
    }).to_csv(bad_range, index=False)
    with pytest.raises(ValueError, match="超出"):
        _validate_explained_variance(str(bad_range), 2)

    bad_sum = tmp_path / "bad_sum.csv"
    pd.DataFrame({
        "component": ["PC1", "PC2"],
        "explained_variance": [0.5, 0.25],
        "cumulative": [0.5, 0.9],
    }).to_csv(bad_sum, index=False)
    with pytest.raises(ValueError, match="cumulative"):
        _validate_explained_variance(str(bad_sum), 2)


def test_write_mixomics_multigroup_selection_boundary_and_no_binary_outputs(tmp_path):
    """AC07/AC08：多组联合筛选（含 VIP 阈值边界），只产出多组子集，无两组火山/差异表。"""
    in_dir = _multigroup_separated_input(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    pd.DataFrame({
        "Feature": ["F001", "F002", "F003", "F004"],
        "VIP": [2.0, 1.5, 1.0, 0.5],
    }).to_csv(out / "vip_scores.csv", index=False)
    n_groups = s8._write_mixomics_differential_table(
        in_dir, str(tmp_path / "metadata.csv"), str(out),
        1.0, 0.05, 0.05, 0.58, True,
    )
    assert n_groups == 3
    subset = pd.read_csv(out / "statistical_analysis_mixomics_differential.csv")
    assert list(subset.columns) == [
        "feature_id", "mz", "rt_med", "vip", "statistic", "pvalue", "padj", "log2fc", "significant",
    ]
    assert set(subset["feature_id"]) == {"F001", "F002", "F003"}  # vip >= 1.0 含边界
    assert subset["log2fc"].isna().all()  # 多组不伪造两组 FC
    full = pd.read_csv(out / "differential_feature_table.csv")
    assert list(full.columns) == [
        "feature_id", "mz", "rt_med", "vip", "statistic", "pvalue", "padj", "log2fc", "significant",
    ]
    assert len(full) == 4 and full["log2fc"].isna().all()
    assert not (out / "differential_metabolites.csv").exists()
    assert not (out / "volcano_results.csv").exists()
    summary = (out / "statistical_analysis_mixomics_summary.txt").read_text(encoding="utf-8")
    assert "vip_threshold: 1.0" in summary
    assert "selected features: 3" in summary


def test_write_mixomics_multigroup_zero_hit_is_legitimate(tmp_path):
    """AC07：多组联合筛选合法零命中 → 子集只含表头，全量表非空且摘要区分零命中。"""
    in_dir = _multigroup_separated_input(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    pd.DataFrame({
        "Feature": ["F001", "F002", "F003", "F004"],
        "VIP": [0.5, 0.6, 0.7, 0.8],
    }).to_csv(out / "vip_scores.csv", index=False)
    n_groups = s8._write_mixomics_differential_table(
        in_dir, str(tmp_path / "metadata.csv"), str(out),
        1.2, 0.05, 0.05, 0.58, True,
    )
    assert n_groups == 3
    subset = pd.read_csv(out / "statistical_analysis_mixomics_differential.csv")
    assert len(subset) == 0
    assert list(subset.columns) == [
        "feature_id", "mz", "rt_med", "vip", "statistic", "pvalue", "padj", "log2fc", "significant",
    ]
    assert len(pd.read_csv(out / "differential_feature_table.csv")) == 4
    summary = (out / "statistical_analysis_mixomics_summary.txt").read_text(encoding="utf-8")
    assert "vip_threshold: 1.2" in summary
    assert "selected features: 0" in summary
    assert "subset_file: statistical_analysis_mixomics_differential.csv" in summary


def test_write_mixomics_binary_native_subset_and_summary(tmp_path):
    """AC08：两组保留原生 differential_metabolites.csv 列约定，不额外生成多组子集。"""
    in_dir = _binary_separated_input(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    pd.DataFrame({
        "Feature": ["F001", "F002", "F003", "F004"],
        "VIP": [2.0, 1.2, 0.5, 1.0],
    }).to_csv(out / "vip_scores.csv", index=False)
    n_groups = s8._write_mixomics_differential_table(
        in_dir, str(tmp_path / "metadata.csv"), str(out),
        1.0, 0.05, 0.05, 0.58, True,
    )
    assert n_groups == 2
    subset = pd.read_csv(out / "differential_metabolites.csv")
    assert {"Feature", "log2FC", "pvalue", "padj", "neglog10p", "Significant", "VIP", "mz", "rt"} <= set(subset.columns)
    assert set(subset["Feature"]) == {"F001", "F002", "F004"}  # 阈值边界含等号，F003 低于阈值
    assert not (out / "statistical_analysis_mixomics_differential.csv").exists()
    full = pd.read_csv(out / "differential_feature_table.csv")
    assert len(full) == 4 and full["log2fc"].notna().all()
    assert (out / "differential_summary.txt").read_text(encoding="utf-8").startswith(
        "Differential metabolites: 3"
    )
    summary = (out / "statistical_analysis_mixomics_summary.txt").read_text(encoding="utf-8")
    assert "subset_file: differential_metabolites.csv" in summary
    assert "vip_gt_1.csv" in summary


def test_write_mixomics_missing_vip_raises(tmp_path):
    """AC07：缺失 VIP（缺文件或缺列）必须报错，不能当成合法零命中。"""
    in_dir = _multigroup_separated_input(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(ValueError, match="VIP"):
        s8._write_mixomics_differential_table(
            in_dir, str(tmp_path / "metadata.csv"), str(out),
            1.0, 0.05, 0.05, 0.58, True,
        )
    pd.DataFrame({"Feature": ["F001", "F002", "F003", "F004"]}).to_csv(
        out / "vip_scores.csv", index=False
    )
    with pytest.raises(ValueError, match="VIP"):
        s8._write_mixomics_differential_table(
            in_dir, str(tmp_path / "metadata.csv"), str(out),
            1.0, 0.05, 0.05, 0.58, True,
        )


def test_mixomics_fallback_vip_gt_1_is_literal_threshold(monkeypatch, tmp_path):
    """D1：vip_gt_1.csv 固定为字面 VIP>1，与 vip_threshold 参数无关。"""
    rng = np.random.default_rng(21)
    X = rng.lognormal(mean=8.0, sigma=0.7, size=(5, 6))
    in_dir = _make_input(tmp_path, X, ["A"] * 3 + ["B"] * 3)
    out = tmp_path / "out"
    monkeypatch.setattr(
        s8, "_vip_scores", lambda pls: np.array([2.0, 1.5, 1.0, 0.8, 0.5])
    )
    s8._mixomics_python_fallback(
        in_dir, str(tmp_path / "metadata.csv"), str(out),
        3, 2, "autoscale", 10, 0.5, 0.05, 0.05, 0.58, True, 123,
    )
    vip = pd.read_csv(out / "vip_scores.csv")
    gt = pd.read_csv(out / "vip_gt_1.csv")
    assert set(gt["Feature"]) == set(vip.loc[vip["VIP"] > 1.0, "Feature"])
    assert set(gt["Feature"]) == {"F001", "F002"}


def test_mixomics_impl_pca_only_branch_validates(monkeypatch, tmp_path):
    """D3：设计不足（每组 n=1）只输出 PCA 时，校验按实际范围通过而非要求 PLS-DA。"""
    class _Proc:
        returncode = 20
        stdout = ""
        stderr = ""

    monkeypatch.setattr(s8, "_run_r_proc", lambda script: _Proc())
    X = np.array([[1.0, 2.0], [3.0, 5.0]])
    in_dir = _make_input(tmp_path, X, ["A", "B"])
    out = tmp_path / "out"
    statistical_analysis_mixomics_impl(in_dir, str(tmp_path / "metadata.csv"), str(out))
    assert (out / "pca_scores.csv").is_file()
    assert (out / "pca_explained_variance.csv").is_file()
    assert (out / "mixomics_skip_supervised.txt").is_file()
    assert not (out / "plsda_scores.csv").exists()
    assert not (out / "differential_feature_table.csv").exists()


def test_mixomics_public_tool_preserves_leading_zero_feature_ids(tmp_path, mock_subprocess_run):
    """B1 回归（AC08）：数字串前导零 feature_id 经公共工具 Python 回退路径读写后必须保留。

    复现原缺陷：校验器用 pd.read_csv 读取全量表时把 001..020 推断成整数 1..20，
    再回读 vip_scores.csv（Feature 保留 001..020）时无法映射，误报缺失 VIP。
    20 特征 × 9 样本 × 3 组强制 Python 回退，覆盖全量表、VIP 与多组筛选子集。
    """
    mock_subprocess_run(returncode=20)  # R 侧 quit(20) = 缺包约定 → Python 回退
    n_feat, n_per = 20, 3
    rng = np.random.default_rng(101)
    X = rng.lognormal(mean=8.0, sigma=0.6, size=(n_feat, n_per * 3))
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    ids = [f"{i:03d}" for i in range(1, n_feat + 1)]
    frame = pd.DataFrame({
        "feature_id": ids,
        "mz": 100.0 + np.arange(n_feat, dtype=float),
        "rt_med": 5.0 + np.arange(n_feat, dtype=float) * 0.1,
    })
    for j in range(n_per * 3):
        frame[f"s{j + 1:02d}"] = X[:, j]
    frame.to_csv(in_dir / "feature_table_filtered_imputed.csv", index=False)
    pd.DataFrame({
        "Sample": [f"s{j + 1:02d}" for j in range(n_per * 3)],
        "Group": ["A"] * n_per + ["B"] * n_per + ["C"] * n_per,
    }).to_csv(in_dir / "metadata.csv", index=False)

    out = tmp_path / "out"
    statistical_analysis_mixomics_impl(
        str(in_dir), str(in_dir / "metadata.csv"), str(out),
        ncomp_pca=2, ncomp_plsda=2, top_n_heatmap=10,
    )

    # dtype=str 才能区分 "001" 与 "1"：读到 "001" 即证明输出保留前导零。
    full = pd.read_csv(out / "differential_feature_table.csv", dtype={"feature_id": str})
    assert full["feature_id"].tolist() == ids
    vip = pd.read_csv(out / "vip_scores.csv", dtype={"Feature": str})
    assert set(vip["Feature"]) == set(ids)
    subset = pd.read_csv(
        out / "statistical_analysis_mixomics_differential.csv",
        dtype={"feature_id": str},
    )
    assert list(subset.columns) == s8._MIXOMICS_FULL_COLUMNS
    assert set(subset["feature_id"]).issubset(set(ids))


def test_read_mixomics_vip_rejects_duplicate_feature_ids(tmp_path):
    """B1 回归：vip_scores.csv 重复 Feature 不能靠 dict 静默覆盖，必须报错。"""
    pd.DataFrame({
        "Feature": ["001", "001"],
        "VIP": [2.0, 3.0],
    }).to_csv(tmp_path / "vip_scores.csv", index=False)
    with pytest.raises(ValueError, match="重复"):
        s8._read_mixomics_vip(str(tmp_path), ["001"])


def test_validate_mixomics_outputs_rejects_duplicate_subset_ids(
    tmp_path, monkeypatch, mock_subprocess_run
):
    """B1 回归：筛选子集 feature_id 重复时，集合相等也不能静默通过一一对应契约。"""
    mock_subprocess_run(returncode=20)
    monkeypatch.setattr(
        s8, "_vip_scores", lambda pls: np.full(pls.x_weights_.shape[0], 2.0)
    )
    in_dir = _binary_separated_input(tmp_path)
    out = tmp_path / "out"
    statistical_analysis_mixomics_impl(in_dir, str(tmp_path / "metadata.csv"), str(out))

    subset_path = out / "differential_metabolites.csv"
    subset = pd.read_csv(subset_path, dtype={"Feature": str})
    assert len(subset) > 0, "强分离数据应至少选中一个特征"
    duplicated = pd.concat([subset, subset.iloc[[0]]], ignore_index=True)
    duplicated.to_csv(subset_path, index=False)

    with pytest.raises(ValueError, match="重复"):
        s8._validate_mixomics_outputs(str(out), True, 2, 1.0)

