"""P04 共享前处理纯数值组件：固定解析数据与失败边界测试。

被测模块：``src.tools.shared.preprocessing``（``fit_qc_rlsc_on_log``、``batch_ratio_correct``）。

约定：
- 全部数值数据都是解析可算的固定值（``P_i = 100 * 2**(i-1)``、``ln(2)`` 步长、``1600`` 参考），
  不依赖随机数。
- 测试不得 skip/xfail：任何失败都要以断言或 ``pytest.raises`` 暴露。
- 只做纯函数断言；不调用 step7、不写盘。
"""

import math

import numpy as np
import pytest

from src.tools.shared.preprocessing import (
    FRAC_BASIS_TAG,
    LOG_TRANSFORM_TAG,
    REF_DEFINITION_TAG,
    VARIANT_TAG,
    batch_ratio_correct,
    fit_qc_rlsc_on_log,
)

RTOL = 1e-8

# 固定 oracle：P_i = 100 * 2**(i-1), i = 1..9（几何级数）。
ORACLE_P = np.array([100.0 * 2.0 ** (i - 1) for i in range(1, 10)], dtype=float)
ORACLE_LOG = np.log(ORACLE_P)
ORACLE_T = np.arange(1, 10, dtype=float)
ORACLE_QC = np.array([True, False, True, False, True, False, True, False, True])
ORACLE_REF = math.log(1600.0)  # 中位元素 P_5 = 1600，ln 为直线故 ref == ln(1600)


def _oracle_matrix(n_features=3):
    return np.repeat(ORACLE_LOG[:, None], n_features, axis=1)


# ---------------------------------------------------------------------------
# QC-RLSC：固定 oracle 1600
# ---------------------------------------------------------------------------
def test_qc_rlsc_fixed_oracle_all_corrected_1600():
    log_values = _oracle_matrix(3)
    out = fit_qc_rlsc_on_log(log_values, ORACLE_QC, ORACLE_T, frac=0.67, it=3)

    # 形状：samples x features
    assert out["trend"].shape == (9, 3)
    assert out["ref"].shape == (3,)
    assert out["corrected_log"].shape == (9, 3)
    assert out["corrected_linear"].shape == (9, 3)

    # ln(P) 是 t 的直线：低通滤波后的趋势处处等于 ln(P)，
    # ref = median(trend[QC]) = ln(1600)，故 L - trend + ref == ln(1600) 精确成立。
    np.testing.assert_allclose(out["ref"], ORACLE_REF, rtol=RTOL, atol=0.0)
    np.testing.assert_allclose(out["trend"], log_values, rtol=RTOL, atol=1e-9)
    np.testing.assert_allclose(out["corrected_log"], ORACLE_REF, rtol=RTOL, atol=1e-9)
    np.testing.assert_allclose(out["corrected_linear"], 1600.0, rtol=RTOL)
    assert np.isfinite(out["corrected_linear"]).all()
    assert (out["corrected_linear"] > 0).all()


def test_qc_rlsc_formula_is_ln_chain_and_audit_tags():
    log_values = _oracle_matrix(2)
    out = fit_qc_rlsc_on_log(log_values, ORACLE_QC, ORACLE_T)

    # 线性恢复公式：exp(log(P) - trend + ref)，显式自然对数/指数。
    expected_linear = np.exp(log_values - out["trend"] + out["ref"])
    np.testing.assert_allclose(out["corrected_linear"], expected_linear, rtol=RTOL)
    # 常量对齐：exp(log(1600)) == 1600
    assert abs(float(out["corrected_linear"][0, 0]) - 1600.0) <= 1600.0 * RTOL

    params = out["parameters"]
    assert params["frac"] == 0.67
    assert params["it"] == 3
    assert params["fit_domain"] == "ln"
    assert params["log_transform"] == LOG_TRANSFORM_TAG
    assert params["ref_definition"] == REF_DEFINITION_TAG
    assert params["frac_basis"] == FRAC_BASIS_TAG

    audit = out["audit"]
    assert audit["variant"] == VARIANT_TAG
    assert audit["variant_not_equivalent"] is True
    assert audit["not_equivalent_to"]  # 必须明确列出不声称等价的参考实现


def test_qc_rlsc_constant_no_drift_is_identity():
    # 恒定（无漂移）数据：趋势 == 常量，ref == 常量 → 校正前后完全一致。
    value = math.log(250.0)
    log_values = np.full((7, 4), value)
    t = np.array([10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0])
    qc = np.array([True, False, True, False, True, False, True])

    out = fit_qc_rlsc_on_log(log_values, qc, t)
    np.testing.assert_allclose(out["trend"], value, rtol=RTOL, atol=1e-12)
    np.testing.assert_allclose(out["ref"], value, rtol=RTOL, atol=1e-12)
    np.testing.assert_allclose(out["corrected_log"], log_values, rtol=RTOL, atol=1e-12)
    np.testing.assert_allclose(out["corrected_linear"], 250.0, rtol=RTOL)


def test_qc_rlsc_recovers_injected_ln_ratio_drift_on_qcs():
    # 已知乘性漂移 d(t) = 2**((t-5)/8) 注入 ln 域：QC 处趋势 == ln(P)+ln d(t)，
    # 校正后 QC 回到 ref = median(trend[QC])（即 P=1600 的 ln 中心）。
    t = ORACLE_T.copy()
    drift_ln = (t - 5.0) / 8.0 * math.log(2.0)
    log_values = (ORACLE_LOG + drift_ln)[:, None]
    out = fit_qc_rlsc_on_log(log_values, ORACLE_QC, t)

    qc_trend = out["trend"][ORACLE_QC, 0]
    expected_qc_trend = ORACLE_LOG[ORACLE_QC] + drift_ln[ORACLE_QC]
    np.testing.assert_allclose(qc_trend, expected_qc_trend, rtol=RTOL, atol=1e-9)
    assert out["ref"][0] == pytest.approx(ORACLE_REF, rel=RTOL)
    np.testing.assert_allclose(out["corrected_log"][ORACLE_QC, 0], out["ref"][0], rtol=RTOL, atol=1e-9)
    # 底数等价：ln 域减法 == 线性域乘法比值
    linear = np.exp(log_values)
    np.testing.assert_allclose(out["corrected_linear"], linear * np.exp(out["ref"]) / np.exp(out["trend"]), rtol=1e-12)


def test_qc_rlsc_base_equivalence_exp_of_log():
    # 线性输入 P 经 ln 进入，exp 还原；与“乘性比值”代数一致（同一底数 e）。
    p = np.array([[10.0], [40.0], [160.0], [640.0], [2560.0]])
    log_values = np.log(p)
    t = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
    qc = np.array([True, False, True, False, True])
    out = fit_qc_rlsc_on_log(log_values, qc, t)
    expected = np.exp(np.log(p) - out["trend"] + out["ref"])
    np.testing.assert_allclose(out["corrected_linear"], expected, rtol=1e-12)
    assert (out["corrected_linear"] > 0).all()


def test_qc_rlsc_unsorted_injection_same_as_sorted():
    rng_perm = np.array([4, 0, 7, 2, 8, 1, 5, 3, 6])
    log_values = _oracle_matrix(2)
    t = ORACLE_T.copy()
    qc = ORACLE_QC.copy()

    out_sorted = fit_qc_rlsc_on_log(log_values, qc, t)
    out_shuffled = fit_qc_rlsc_on_log(log_values[rng_perm], qc[rng_perm], t[rng_perm])

    np.testing.assert_allclose(out_shuffled["corrected_log"], out_sorted["corrected_log"][rng_perm], rtol=1e-9)
    np.testing.assert_allclose(out_shuffled["ref"], out_sorted["ref"], rtol=1e-9)
    assert out_sorted["fit_indices"].tolist() == [0, 2, 4, 6, 8]


# ---------------------------------------------------------------------------
# QC-RLSC：负向用例（只允许 ValueError 路径）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "log_values, qc_mask, injection, match",
    [
        # QC 少于 3 个
        (_oracle_matrix(2), np.array([True, False, True] + [False] * 6), ORACLE_T, "QC"),
        # QC 未覆盖首尾（最小 t 不是 QC）
        (_oracle_matrix(2), np.array([False, True, True, False, True, False, True, False, True]), ORACLE_T, "首尾"),
        # QC 未覆盖首尾（最大 t 不是 QC）
        (_oracle_matrix(2), np.array([True, False, True, False, True, False, True, True, False]), ORACLE_T, "首尾"),
        # QC mask 不是 bool
        (_oracle_matrix(2), ORACLE_QC.astype(int), ORACLE_T, "bool"),
        # QC mask 长度不符
        (_oracle_matrix(2), ORACLE_QC[:-1], ORACLE_T, "长度"),
        # 进样序含 NaN
        (_oracle_matrix(2), ORACLE_QC, np.array([1, 2, 3, 4, np.nan, 6, 7, 8, 9.0]), "有限"),
        # 进样序含 inf
        (_oracle_matrix(2), ORACLE_QC, np.array([1, 2, 3, 4, 5, 6, 7, 8, np.inf]), "有限"),
        # 进样序重复
        (_oracle_matrix(2), ORACLE_QC, np.array([1, 2, 3, 4, 4, 6, 7, 8, 9.0]), "唯一"),
        # 进样序长度不符
        (_oracle_matrix(2), ORACLE_QC, ORACLE_T[:-1], "长度"),
        # ln 输入含 NaN
        (np.where(np.arange(9)[:, None] == 2, np.nan, _oracle_matrix(2)), ORACLE_QC, ORACLE_T, "非有限"),
        # ln 输入含 inf
        (np.where(np.arange(9)[:, None] == 5, np.inf, _oracle_matrix(2)), ORACLE_QC, ORACLE_T, "非有限"),
        # 不是 2-D
        (_oracle_matrix(2)[:, 0], ORACLE_QC, ORACLE_T, "2-D"),
    ],
)
def test_qc_rlsc_invalid_inputs_raise_value_error(log_values, qc_mask, injection, match):
    with pytest.raises(ValueError, match=match):
        fit_qc_rlsc_on_log(log_values, qc_mask, injection)


@pytest.mark.parametrize(
    "kwargs, match",
    [
        ({"frac": 0.0}, "frac"),
        ({"frac": 1.5}, "frac"),
        ({"frac": float("nan")}, "frac"),
        ({"it": -1}, "it"),
        ({"it": 1.5}, "it"),
        ({"it": True}, "it"),
    ],
)
def test_qc_rlsc_invalid_frac_it_raise_value_error(kwargs, match):
    with pytest.raises(ValueError, match=match):
        fit_qc_rlsc_on_log(_oracle_matrix(2), ORACLE_QC, ORACLE_T, **kwargs)


# ---------------------------------------------------------------------------
# batch_ratio_correct：池化中位数 / 不等批规模 / 负向用例
# ---------------------------------------------------------------------------
# 设计：特征 0、1。批次 A = 样本 0..3，批次 B = 样本 4..6（不等批规模 4 vs 3）。
_BATCH_VALUES = np.array(
    [
        # f0,   f1
        [60.0, 10.0],
        [80.0, 20.0],
        [100.0, 30.0],
        [40.0, 40.0],
        [20.0, 100.0],
        [60.0, 200.0],
        [100.0, 300.0],
    ],
    dtype=float,
)
_BATCH_LABELS = ["A", "A", "A", "A", "B", "B", "B"]
# f0: 池化 7 个测值排序 [20,40,60,60,80,100,100] → 池化中位数 60；
#     批次 A 中位数 70，批次 B 中位数 60 → 乘数 A 6/7、B 1。
_BATCH_REF_F0 = 60.0
_BATCH_MULT_F0 = [60.0 / 70.0, 60.0 / 60.0]
# f1: 池化 7 个测值排序 [10,20,30,40,100,200,300] → 池化中位数 40；
#     批次 A 中位数 25，批次 B 中位数 200 → 乘数 A 40/25、B 40/200。
_BATCH_REF_F1 = 40.0
_BATCH_MULT_F1 = [40.0 / 25.0, 40.0 / 200.0]


def test_batch_ratio_pooled_reference_and_multipliers():
    out = batch_ratio_correct(_BATCH_VALUES, _BATCH_LABELS)

    assert out["batch_ids"] == ["A", "B"]
    np.testing.assert_allclose(out["reference_median"], [_BATCH_REF_F0, _BATCH_REF_F1], rtol=RTOL)
    np.testing.assert_allclose(out["batch_median"][:, 0], [70.0, 60.0], rtol=RTOL)
    np.testing.assert_allclose(out["batch_median"][:, 1], [25.0, 200.0], rtol=RTOL)
    np.testing.assert_allclose(out["multiplier"][:, 0], _BATCH_MULT_F0, rtol=RTOL)
    np.testing.assert_allclose(out["multiplier"][:, 1], _BATCH_MULT_F1, rtol=RTOL)

    expected = _BATCH_VALUES.copy()
    expected[:4] *= np.array([_BATCH_MULT_F0[0], _BATCH_MULT_F1[0]])
    expected[4:] *= np.array([_BATCH_MULT_F0[1], _BATCH_MULT_F1[1]])
    np.testing.assert_allclose(out["corrected"], expected, rtol=RTOL)
    assert (out["corrected"] > 0).all() and np.isfinite(out["corrected"]).all()

    # 校正后每批中位数 == 池化参考（构造性质）
    np.testing.assert_allclose(np.median(out["corrected"][:4], axis=0), out["reference_median"], rtol=RTOL)
    np.testing.assert_allclose(np.median(out["corrected"][4:], axis=0), out["reference_median"], rtol=RTOL)

    assert out["fit_sample_ids"] == list(range(7))
    assert out["inference_sample_ids"] == []
    audit = out["parameters"]
    assert audit["clipping"] is False
    assert audit["constant_offset"] is False
    assert audit["centering"] == "none"


def test_batch_ratio_is_not_median_of_batch_medians():
    # 负向断言：不等批规模时，池化中位数(60) != 批次中位数再取中位数((70+60)/2 = 65)。
    out = batch_ratio_correct(_BATCH_VALUES, _BATCH_LABELS)
    batch_medians = np.array([70.0, 60.0])
    median_of_medians = float(np.median(batch_medians))
    assert median_of_medians == 65.0
    assert out["reference_median"][0] == pytest.approx(60.0, rel=RTOL)
    assert out["reference_median"][0] != pytest.approx(median_of_medians, rel=RTOL)
    wrong_multiplier = median_of_medians / batch_medians
    assert not np.allclose(out["multiplier"][:, 0], wrong_multiplier, rtol=1e-6)

    # 逐样本池化等价校验：手动重算池化中位数
    pooled = np.median(_BATCH_VALUES[:, 0])
    assert out["reference_median"][0] == pytest.approx(float(pooled), rel=RTOL)


def test_batch_ratio_partial_fit_scope_rejects_incomplete_batch():
    # 只用批次 A 的 4 个样本拟合：批次 B 完全在拟合集外 → ValueError（不推断、不静默透传）。
    with pytest.raises(ValueError, match="拟合样本集外"):
        batch_ratio_correct(_BATCH_VALUES, _BATCH_LABELS, fit_sample_ids=[0, 1, 2, 3])

    # 批次 D 存在于数据中但不在拟合集内 → 同样拒绝。
    values = np.vstack([_BATCH_VALUES, [[50.0, 50.0]]])
    labels = _BATCH_LABELS + ["D"]
    with pytest.raises(ValueError, match="拟合样本集外"):
        batch_ratio_correct(values, labels, fit_sample_ids=list(range(7)))


def test_batch_ratio_fit_mask_matches_index_list_and_names():
    out_list = batch_ratio_correct(_BATCH_VALUES, _BATCH_LABELS, fit_sample_ids=[0, 1, 2, 3, 4, 5, 6])
    out_mask = batch_ratio_correct(_BATCH_VALUES, _BATCH_LABELS, fit_mask=np.ones(7, dtype=bool))
    np.testing.assert_allclose(out_list["corrected"], out_mask["corrected"], rtol=1e-15)
    np.testing.assert_allclose(out_list["multiplier"], out_mask["multiplier"], rtol=1e-15)

    # sample_ids 映射只改变审计字段名，不改变数值
    names = {i: f"S{i}" for i in range(7)}
    out_named = batch_ratio_correct(_BATCH_VALUES, _BATCH_LABELS, sample_ids=names)
    assert out_named["fit_sample_ids"] == [f"S{i}" for i in range(7)]
    np.testing.assert_allclose(out_named["corrected"], out_list["corrected"], rtol=1e-15)


def test_batch_ratio_known_multiplicative_batches_aligned():
    # 已知乘性批次效应：B 批整体 ×4，A 批 ×1；两批各 3 个样本（等规模）。
    # 契约口径：每个批次都被映射到池化参考中位数，而不是恢复效应前的 A 批量级。
    base = np.array([[10.0, 20.0], [20.0, 40.0], [30.0, 60.0]])
    values = np.vstack([base, base * 4.0])
    labels = ["A"] * 3 + ["B"] * 3
    out = batch_ratio_correct(values, labels)
    pooled = np.array([35.0, 70.0])
    batch_medians = np.array([[20.0, 40.0], [80.0, 160.0]])
    expected_multiplier = pooled[None, :] / batch_medians
    np.testing.assert_allclose(out["reference_median"], pooled, rtol=RTOL)
    np.testing.assert_allclose(out["batch_median"], batch_medians, rtol=RTOL)
    np.testing.assert_allclose(out["multiplier"], expected_multiplier, rtol=RTOL)
    np.testing.assert_allclose(np.median(out["corrected"][:3], axis=0), pooled, rtol=RTOL)
    np.testing.assert_allclose(np.median(out["corrected"][3:], axis=0), pooled, rtol=RTOL)


@pytest.mark.parametrize(
    "values, batch_ids, kwargs, match",
    [
        # 拟合范围内含 0（不裁剪、不加常数）
        (np.array([[0.0, 1.0], [1.0, 2.0]]), ["A", "A"], {}, "<= 0"),
        # 拟合范围内含负值
        (np.array([[-1.0, 1.0], [1.0, 2.0]]), ["A", "A"], {}, "<= 0"),
        # 非有限值
        (np.array([[np.nan, 1.0], [1.0, 2.0]]), ["A", "A"], {}, "非有限"),
        # 拟合集只覆盖批次 A：批次 B 不完整 → 报错
        (np.array([[1.0], [2.0], [3.0], [4.0]]), ["A", "A", "B", "B"], {"fit_sample_ids": [0, 1]}, "拟合样本集外"),
        # batch_ids 长度不符
        (np.array([[1.0], [2.0]]), ["A"], {}, "长度"),
        # 批次标签缺失（None）
        (np.array([[1.0], [2.0]]), ["A", None], {}, "缺失"),
        # 批次标签缺失（NaN）
        (np.array([[1.0], [2.0]]), ["A", float("nan")], {}, "缺失"),
        # 批次标签缺失（空串）
        (np.array([[1.0], [2.0]]), ["A", "  "], {}, "缺失"),
        # 拟合样本索引越界
        (np.array([[1.0], [2.0]]), ["A", "A"], {"fit_sample_ids": [0, 5]}, "越界"),
        # 拟合样本索引重复
        (np.array([[1.0], [2.0]]), ["A", "A"], {"fit_sample_ids": [0, 0]}, "重复"),
        # 拟合样本索引非整数
        (np.array([[1.0], [2.0]]), ["A", "A"], {"fit_sample_ids": [0.5, 1]}, "整数"),
        # 空拟合集
        (np.array([[1.0], [2.0]]), ["A", "A"], {"fit_sample_ids": []}, "不能为空"),
        # fit_mask 与 fit_sample_ids 互斥
        (np.array([[1.0], [2.0]]), ["A", "A"], {"fit_sample_ids": [0, 1], "fit_mask": np.ones(2, dtype=bool)}, "互斥"),
        # fit_sample_ids 字符串非法
        (np.array([[1.0], [2.0]]), ["A", "A"], {"fit_sample_ids": "some"}, "'all'"),
    ],
)
def test_batch_ratio_invalid_inputs_raise_value_error(values, batch_ids, kwargs, match):
    with pytest.raises(ValueError, match=match):
        batch_ratio_correct(values, batch_ids, **kwargs)


def test_batch_ratio_batch_without_positive_measurement_fails():
    # 批次 B 的特征 0 全为非正 → 拟合范围零值校验先报错（不裁剪）。
    values = np.array([[10.0, 5.0], [20.0, 5.0], [0.0, 6.0], [0.0, 7.0]])
    with pytest.raises(ValueError, match="<= 0"):
        batch_ratio_correct(values, ["A", "A", "B", "B"])


def test_batch_ratio_zero_variance_is_finite_and_exact():
    # 常量特征（零方差）：乘数为 1，输出与输入逐位一致；不制造伪变化。
    values = np.full((4, 2), 7.0)
    out = batch_ratio_correct(values, ["A", "A", "B", "B"])
    np.testing.assert_array_equal(out["multiplier"], np.ones((2, 2)))
    np.testing.assert_array_equal(out["corrected"], values)
