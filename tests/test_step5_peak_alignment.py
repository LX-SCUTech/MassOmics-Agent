"""step5 峰对齐工具单元测试：FFT-based / DTW-based 跨运行保留时间校正。

覆盖公共契约（输入发现、输出产物、退化路径、错误处理、漂移恢复），
不依赖外部软件，纯 numpy/pandas 合成数据。

对应工具:
  - peak_alignment_fft_impl（metAlign 方法学：FFT 互相关位移估计）
  - peak_alignment_dtw_impl（Sakoe & Chiba 1978 + obiwarp：动态时间规整）

实现定位: src/tools/step5_peak_alignment.py
"""

import os

import numpy as np
import pandas as pd
import pytest

from src.tools.step5_peak_alignment import (
    peak_alignment_dtw_impl,
    peak_alignment_fft_impl,
)

# 公共契约列（与 _read_feature_table 一致）
_COLS = ["feature_id", "mz", "rt_med", "sample1", "sample2"]


def _write_table(path, rows):
    """写一张特征表 CSV（rows: dict 列表；列从 rows 推断，支持自定义列名）。"""
    pd.DataFrame(rows).to_csv(path, index=False)


def _mk_run(rt_shift, n=12, rng=None, rt_max=100.0):
    """构造一张运行级特征表：固定特征骨架 + 全局 RT 平移 + 强度噪声。

    feature_id 用统一的 F{i+1}（跨运行同 id 表示同一化合物），
    运行身份由文件名区分；便于按 feature_id 合并评估校正残差。
    """
    rng = rng or np.random.default_rng(0)
    mzs = np.round(100.0 + np.arange(n) * 10.0, 3)
    rts = np.round(np.linspace(5.0, rt_max, n) + rt_shift, 3)
    return [
        {
            "feature_id": f"F{i+1}",
            "mz": mzs[i],
            "rt_med": rts[i],
            "sample1": int(1000 + i * 31 + rng.integers(0, 50)),
            "sample2": int(900 + i * 27 + rng.integers(0, 50)),
        }
        for i in range(n)
    ]


def _make_pair_dir(tmp_path, rt_shift=8.0):
    """生成 2 运行输入目录（Layout A），返回输入目录路径。"""
    in_dir = tmp_path / "pair_in"
    in_dir.mkdir()
    _write_table(in_dir / "run_A.csv", _mk_run(0.0))
    _write_table(in_dir / "run_B.csv", _mk_run(rt_shift))
    return in_dir


def _align_residual(df, ref_run, qry_run):
    """按 feature_id 合并参考/查询运行，返回校正后残差（|ref_rt_med - qry_rt_corrected|）。"""
    ref = df[df["run_id"] == ref_run][["feature_id", "rt_med"]]
    qry = df[df["run_id"] == qry_run][["feature_id", "rt_corrected"]]
    merged = ref.merge(qry, on="feature_id")
    return (merged["rt_med"] - merged["rt_corrected"]).abs()


# ---------------------------------------------------------------- 输入发现


def test_discover_layout_a(tmp_path):
    in_dir = tmp_path / "layout_a"
    in_dir.mkdir()
    _write_table(in_dir / "r1.csv", _mk_run(0.0))
    _write_table(in_dir / "r2.csv", _mk_run(3.0))
    out_dir = tmp_path / "out_a"
    peak_alignment_fft_impl(str(in_dir), str(out_dir))
    assert (out_dir / "peak_alignment_fft_result.csv").exists()
    assert (out_dir / "peak_alignment_fft_report.txt").exists()


def test_discover_layout_b(tmp_path):
    in_dir = tmp_path / "layout_b"
    sub = in_dir / "tables"
    sub.mkdir(parents=True)
    _write_table(sub / "r1.csv", _mk_run(0.0))
    _write_table(sub / "r2.csv", _mk_run(3.0))
    out_dir = tmp_path / "out_b"
    peak_alignment_dtw_impl(str(in_dir), str(out_dir))
    assert (out_dir / "peak_alignment_dtw_result.csv").exists()


def test_single_table_degenerate(tmp_path):
    in_dir = tmp_path / "single"
    in_dir.mkdir()
    _write_table(in_dir / "only.csv", _mk_run(0.0))
    out_dir = tmp_path / "out_single"
    peak_alignment_fft_impl(str(in_dir), str(out_dir))
    df = pd.read_csv(out_dir / "peak_alignment_fft_result.csv")
    assert (df["rt_corrected"] == df["rt_med"]).all()


def test_missing_dir_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        peak_alignment_fft_impl(str(tmp_path / "nope"), str(tmp_path / "o1"))


def test_bad_columns_raises(tmp_path):
    in_dir = tmp_path / "bad"
    in_dir.mkdir()
    pd.DataFrame([{"a": 1}]).to_csv(in_dir / "x.csv", index=False)
    with pytest.raises(ValueError):
        peak_alignment_dtw_impl(str(in_dir), str(tmp_path / "o2"))


def test_reference_not_in_list_raises(tmp_path):
    in_dir = _make_pair_dir(tmp_path)
    with pytest.raises(ValueError):
        peak_alignment_fft_impl(
            str(in_dir), str(tmp_path / "o3"), reference_file="/no/such.csv"
        )


# ---------------------------------------------------------------- 输出契约


@pytest.mark.parametrize("impl,result_name", [
    (peak_alignment_fft_impl, "peak_alignment_fft_result.csv"),
    (peak_alignment_dtw_impl, "peak_alignment_dtw_result.csv"),
])
def test_output_contract(tmp_path, impl, result_name):
    in_dir = _make_pair_dir(tmp_path)
    out_dir = tmp_path / "out_c"
    impl(str(in_dir), str(out_dir))
    df = pd.read_csv(out_dir / result_name)
    # 合并结果包含两运行，含 rt_corrected / delta_rt / run_id 列
    assert set(df.columns).issuperset(
        {"feature_id", "mz", "rt_med", "rt_corrected", "delta_rt", "run_id"}
    )
    assert df["run_id"].nunique() == 2
    # delta_rt 数值语义 = rt_corrected - rt_med；参考运行（run_A）为 0
    assert np.allclose(df["delta_rt"], df["rt_corrected"] - df["rt_med"])
    assert (df.loc[df["run_id"] == "run_A.csv", "delta_rt"] == 0.0).all()
    # 每运行校正表：含 delta_rt；非参考运行有 warp 曲线，参考运行无
    corrected = sorted(f for f in os.listdir(out_dir) if f.endswith("_rt_corrected.csv"))
    assert len(corrected) == 2
    for f in corrected:
        cdf = pd.read_csv(out_dir / f)
        assert "delta_rt" in cdf.columns
    warps = sorted(f for f in os.listdir(out_dir) if f.endswith("_warp_curve.csv"))
    assert warps == ["run_B_warp_curve.csv"]
    wdf = pd.read_csv(out_dir / warps[0])
    assert list(wdf.columns) == ["rt_med", "rt_corrected", "delta_rt"]
    assert (wdf["rt_med"].diff().dropna() >= 0).all()  # 按 RT 升序
    # 报告文件
    report = [f for f in os.listdir(out_dir) if f.endswith("_report.txt")]
    assert len(report) == 1
    # 特征矩阵（宽表）：feature × 样本列，缺失为 NaN
    matrix = [f for f in os.listdir(out_dir) if f.endswith("_matrix.csv")]
    assert len(matrix) == 1
    mdf = pd.read_csv(out_dir / matrix[0])
    assert set(mdf.columns).issuperset({"feature_id", "mz", "rt_med", "sample1", "sample2"})
    assert len(mdf) == len(set(df["feature_id"]))  # 行 = feature 并集


def test_matrix_missing_semantics(tmp_path):
    """特征矩阵缺失语义：某运行未检出的特征 → 该运行样本列 NaN。"""
    in_dir = tmp_path / "miss_in"
    in_dir.mkdir()
    # run_A：全 12 特征；run_B：缺 F5（以不同样本列名区分两运行）
    rows_a = _mk_run(0.0)
    rows_b = [r for r in _mk_run(4.0) if r["feature_id"] != "F5"]
    _write_table(in_dir / "a.csv", [
        {"feature_id": r["feature_id"], "mz": r["mz"], "rt_med": r["rt_med"],
         "sA": r["sample1"]} for r in rows_a
    ])
    _write_table(in_dir / "b.csv", [
        {"feature_id": r["feature_id"], "mz": r["mz"], "rt_med": r["rt_med"],
         "sB": r["sample1"]} for r in rows_b
    ])
    out_dir = tmp_path / "out_miss"
    peak_alignment_dtw_impl(str(in_dir), str(out_dir))
    mdf = pd.read_csv(out_dir / "peak_alignment_dtw_matrix.csv")
    assert set(mdf.columns) == {"feature_id", "mz", "rt_med", "sA", "sB"}
    row = mdf[mdf["feature_id"] == "F5"].iloc[0]
    assert pd.notna(row["sA"])   # run_A 检出 F5
    assert pd.isna(row["sB"])    # run_B 未检出 F5 → NaN


# ---------------------------------------------------------------- 漂移恢复


def test_fft_recovers_global_shift(tmp_path):
    """FFT-based: 对已知全局 RT 平移，校正后与参考表对齐（误差应远小于原始平移）。"""
    in_dir = _make_pair_dir(tmp_path, rt_shift=8.0)
    out_dir = tmp_path / "out_fft"
    peak_alignment_fft_impl(str(in_dir), str(out_dir))
    df = pd.read_csv(out_dir / "peak_alignment_fft_result.csv")
    resid = _align_residual(df, "run_A.csv", "run_B.csv")
    assert resid.mean() < 4.0  # 校正后残差应远小于原始 8s 平移


def test_dtw_recovers_nonlinear_drift(tmp_path):
    """DTW-based: 对已知分段非线性漂移，校正后残差显著下降且校正函数单调。"""
    in_dir = tmp_path / "dtw_in"
    in_dir.mkdir()
    n = 25
    base_rts = np.linspace(5.0, 100.0, n)
    # 参考表：无漂移
    _write_table(
        in_dir / "ref.csv",
        [
            {
                "feature_id": f"F{i+1}",
                "mz": round(100.0 + (i % 8) * 12.0, 3),
                "rt_med": round(float(rt), 3),
                "sample1": 1000 + i,
                "sample2": 900 + i,
            }
            for i, rt in enumerate(base_rts)
        ],
    )
    # 查询表：注入分段漂移（前 40% +5s，后 60% +18s）→ 非线性
    drift = np.where(base_rts < 42.0, 5.0, 18.0)
    q_rts = base_rts + drift
    _write_table(
        in_dir / "qry.csv",
        [
            {
                "feature_id": f"F{i+1}",
                "mz": round(100.0 + (i % 8) * 12.0, 3),
                "rt_med": round(float(rt), 3),
                "sample1": 1100 + i,
                "sample2": 950 + i,
            }
            for i, rt in enumerate(q_rts)
        ],
    )
    out_dir = tmp_path / "out_dtw"
    # 两表特征数相同（均为 25），_pick_reference 按字典序会误选 qry.csv，
    # 显式指定参考表保证测试语义
    peak_alignment_dtw_impl(
        str(in_dir), str(out_dir), reference_file=str(in_dir / "ref.csv")
    )

    df = pd.read_csv(out_dir / "peak_alignment_dtw_result.csv")
    resid = _align_residual(df, "ref.csv", "qry.csv")
    # 校正后残差 vs 原始漂移量：应显著改善
    assert resid.mean() < 6.0
    assert resid.mean() < drift.mean() * 0.6
    # 校正函数单调不降（按 RT 升序的校正序列）
    qry = df[df["run_id"] == "qry.csv"].sort_values("rt_med")
    assert (np.diff(qry["rt_corrected"].to_numpy()) >= -0.01).all()