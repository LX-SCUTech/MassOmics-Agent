"""02 前处理的共享纯数值组件（无 I/O、无全局状态、失败即抛异常）。

本模块只提供两个纯函数，供 02 六步管线（qc_pipeline / batch_pipeline）与测试共同导入：

- :func:`fit_qc_rlsc_on_log`：在 **ln 域** 逐特征拟合 QC 漂移曲线，返回全样本 trend 与 QC
  趋势参考值 ``ref``。返回校正后的对数值和线性值，不做 I/O，非有限与非法条件一律 ``ValueError``。
- :func:`batch_ratio_correct`：批内**正峰池化中位数**比例校正。参考中位数是全拟合样本正峰
  的池化中位数（不是“各批次中位数再取中位数”），乘以每批正值中位数之比，不加常数、不裁剪。

科学口径（已裁定，无歧义）：
- QC-RLSC 的拟合域是自然对数（``ln``），调用方传入自然对数值：
  ``L = ln(P) -> trend, ref = fit_qc_rlsc_on_log(L, ...) -> P_corr = exp(L - trend + ref)``。
  本模块的 ``corrected_log == log_values - trend + ref``，``corrected_linear == exp(corrected_log)``。
- ``frac`` 是 LOWESS 的样本比例参数，工程默认值为 0.67，
  **不是**从 R ``qcrlscR``（R ``loess``，默认 span 0.75 或最优 span）移植的参数；因此审计字段
  固定为 ``variant_not_equivalent``，不声称与任何 R 包逐位或分布等价。
- ``ref`` 定义为 ``median(trend[qc])``（**趋势在 QC 处的中位数**），不是观测 QC 值的中位数。
  该中心化约定与 qcrlscR 的 ``mean(observed QC log intensity)`` 不同，已在审计中声明。
- QC 必须至少 3 个，且 **最小进样序 <= 最小 t 且 最大进样序 >= 最大 t**（QC 覆盖全样本进样序
  范围的首尾）。这样 QC 范围内的 LOWESS 节点与真实插值区间一致，范围外只做端点延拓
  （``np.interp`` 边界钳制），不做外推、不引入未声明的模型。
- 进样序 ``t`` 的“真实有限唯一”在**样本层**判定：``t`` 全部有限、样本间互不相同；
  QC 行是样本行的子集，由样本层唯一性自动继承。
"""

from __future__ import annotations

from typing import Mapping, Sequence

import numpy as np
import pandas as pd

__all__ = ["fit_qc_rlsc_on_log", "batch_ratio_correct"]

__version__ = "1.0.0"

#: 审计口径标签：该实现是文档化的 LOWESS 变体，不与 R loess / qcrlscR 数值等价。
VARIANT_TAG = "variant_not_equivalent"
#: 自然对数（本模块只接受 ln 域输入；log/exp 都在本模块内或调用方显式完成）。
LOG_TRANSFORM_TAG = "ln/exp (natural log, explicit; no implicit base)"
#: ``frac`` 参数依据：工程默认，不是从参考实现移植。
FRAC_BASIS_TAG = "engineering_default"
#: ``ref`` 的中心化定义。
REF_DEFINITION_TAG = "median(trend[qc_mask])"

_MIN_QC = 3


# ---------------------------------------------------------------------------
# 输入校验 helper（全部抛 ValueError；不静默修补）
# ---------------------------------------------------------------------------
def _as_finite_2d(values, name: str) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    if arr.ndim != 2:
        raise ValueError(f"{name} 必须为 2-D (samples x features)，实际 ndim={arr.ndim}")
    if arr.shape[0] == 0 or arr.shape[1] == 0:
        raise ValueError(f"{name} 不能为空，实际 shape={arr.shape}")
    if not np.isfinite(arr).all():
        bad = np.argwhere(~np.isfinite(arr))
        first = tuple(int(i) for i in bad[0])
        raise ValueError(
            f"{name} 含非有限值（NaN/Inf），首个位置索引={first}，共 {int(bad.shape[0])} 个；"
            "拒绝静默修补"
        )
    return arr


def _as_mask(mask, n: int, name: str) -> np.ndarray:
    arr = np.asarray(mask)
    if arr.dtype != np.bool_:
        raise ValueError(f"{name} 必须是 bool 数组（不得用 0/1 整数冒充），实际 dtype={arr.dtype}")
    if arr.ndim != 1 or arr.shape[0] != n:
        raise ValueError(f"{name} 必须是长度 {n} 的 1-D bool，实际 shape={arr.shape}")
    return arr


def _as_t(t, n: int, name: str) -> np.ndarray:
    arr = np.asarray(t, dtype=float)
    if arr.ndim != 1 or arr.shape[0] != n:
        raise ValueError(f"{name} 必须是长度 {n} 的 1-D 数组，实际 shape={arr.shape}")
    if not np.isfinite(arr).all():
        raise ValueError(f"{name} 含非有限值；进样序必须真实有限")
    if np.unique(arr).size != n:
        raise ValueError(f"{name} 存在重复值（样本数 {n}，唯一值 {np.unique(arr).size}）；进样序必须唯一")
    return arr


def _check_frac_it(frac, it) -> tuple[float, int]:
    if isinstance(frac, bool) or not isinstance(frac, (int, float, np.integer, np.floating)):
        raise ValueError("frac 必须是有限数值")
    frac = float(frac)
    # LOWESS 的 frac 是局部窗口占比：必须位于 (0, 1]。
    if not np.isfinite(frac) or not (0.0 < frac <= 1.0):
        raise ValueError(f"frac 必须位于 (0, 1] 且有限，实际 {frac!r}")
    if isinstance(it, (bool, np.bool_)) or not isinstance(it, (int, np.integer)):
        raise ValueError(f"it 必须为非负整数，实际 {it!r}")
    it = int(it)
    if it < 0:
        raise ValueError(f"it 必须为非负整数，实际 {it}")
    return frac, it


# ---------------------------------------------------------------------------
# QC-RLSC（ln 域）
# ---------------------------------------------------------------------------
def _qc_holdout(y, t, frac, it, lowess):
    """Paired errors, using only the training observations in each interior fold."""
    if len(t) < _MIN_QC + 1:
        return [], []
    errors, baseline = [], []
    for k in np.linspace(1, len(t)-2, min(9, len(t)-2), dtype=int):
        keep = np.arange(len(t)) != k
        x, train = t[keep], y[keep]
        curve = lowess(train, x, frac=frac, it=it, return_sorted=False)
        prediction = np.interp(t[k], x, curve)
        if not np.isfinite(prediction):
            raise ValueError("QC 留出预测非有限")
        errors.append(abs(float(prediction - y[k])))
        baseline.append(abs(float(np.median(train) - y[k])))
    return errors, baseline


def _prediction_summary(errors, baseline, folds, variable, exact, interpolation):
    result = dict(holdout_count=max(folds, default=0), tested_features=len(folds),
                  variable_features=variable, exact_variable_features=exact,
                  interpolates_qc=bool(interpolation), interpolation_risk_features=interpolation,
                  predictions=len(errors), validation="unavailable",
                  scope="interior QC holdout after normalization, not external validation",
                  baseline="training QC log median, same feature and fold")
    if errors:
        model, constant = float(np.median(errors)), float(np.median(baseline))
        verdict = "no_improvement"
        if model < constant and not np.isclose(model, constant, atol=1e-10, rtol=1e-9):
            verdict = "improved"
        elif model > constant and np.all(np.asarray(errors) > np.asarray(baseline) + 1e-10):
            verdict = "consistently_worse"
        result.update(median_absolute_log_error=model, median_baseline_log_error=constant,
                      validation=verdict, worse_predictions=int(np.sum(np.asarray(errors) > np.asarray(baseline))))
    return result


def fit_qc_rlsc_on_log(
    log_values: np.ndarray,
    qc_mask: np.ndarray,
    injection: np.ndarray,
    *,
    frac: float = 0.67,
    it: int = 3,
    validation_features=None,
    observed_qc=None,
) -> dict:
    """在 **ln 域** 逐特征拟合 QC 漂移趋势并给出全样本校正结果与审计。

    参数
    ----
    log_values : ndarray (n_samples, n_features)
        已取自然对数的数据；必须全部有限（``ln`` 域内无 NaN/Inf）。
    qc_mask : ndarray (n_samples,) bool
        QC 行掩码。QC 行数必须 ``>= 3``，且 QC 覆盖全部样本进样序范围的首尾
        （``min(t[qc]) <= min(t)`` 且 ``max(t[qc]) >= max(t)``）。
    injection : ndarray (n_samples,) float
        进样序坐标 ``t``；必须有限且样本间唯一（允许非单调排列，内部按 ``t`` 排序）。
    frac : float, keyword-only, default 0.67
        LOWESS 窗口占比（工程默认，见模块 docstring）。
    it : int, keyword-only, default 3
        LOWESS 稳健重加权迭代次数。
    observed_qc : bool array, optional
        原始 QC 行 × 特征的可用观测掩码。提供时逐特征核验首尾与内部留出，
        无支持的特征保持基准。未提供时保留纯拟合接口用于数值诊断。

    返回
    ----
    dict
        ``trend`` (n_samples, n_features) 全样本趋势；
        ``ref`` (n_features,) ``median(trend[qc_mask])``；
        ``corrected_log = log_values - trend + ref``；
        ``corrected_linear = exp(corrected_log)``（全部有限且 > 0）；
        ``qc_mask``、``injection``、``fit_indices`` / ``fit_injection``（实际用作 LOWESS
        节点的 QC 索引与进样序，按 ``t`` 升序）、``interpolation_range``；
        ``parameters``（``frac``、``it``、``log_transform``、``ref_definition``、``frac_basis``）、
        ``audit``（``variant_not_equivalent``、原理与不声称的等价性）。

    失败
    ----
    ValueError：形状/类型不符、非有限、t 非唯一、QC < 3、QC 未覆盖 t 首尾、frac/it 非法、
    LOWESS 失败或产出非有限趋势。任何失败都不返回部分结果。
    """
    method_name = "fit_qc_rlsc_on_log"
    L = _as_finite_2d(log_values, f"{method_name}: log_values")
    n_samples, n_features = L.shape
    qc = _as_mask(qc_mask, n_samples, f"{method_name}: qc_mask")
    t = _as_t(injection, n_samples, f"{method_name}: injection")
    frac, it = _check_frac_it(frac, it)

    qc_idx = np.flatnonzero(qc)
    if qc_idx.size < _MIN_QC:
        raise ValueError(
            f"{method_name}: QC 样本至少 {_MIN_QC} 个，实际 {int(qc_idx.size)}；"
            "拒绝在 QC 不足时静默返回未校正数据"
        )
    t_qc = t[qc_idx]
    t_min, t_max = float(t.min()), float(t.max())
    if float(t_qc.min()) > t_min or float(t_qc.max()) < t_max:
        raise ValueError(
            f"{method_name}: QC 必须覆盖进样序首尾；"
            f"t 范围 [{t_min}, {t_max}]，QC 范围 [{float(t_qc.min())}, {float(t_qc.max())}]"
        )

    from statsmodels.nonparametric.smoothers_lowess import lowess

    order = np.argsort(t_qc, kind="stable")
    fit_idx = qc_idx[order]
    t_fit = t[fit_idx]

    guarded = observed_qc is not None
    valid = np.ones((len(qc_idx), n_features), dtype=bool) if not guarded else np.asarray(observed_qc)
    if valid.shape != (len(qc_idx), n_features) or valid.dtype != bool:
        raise ValueError("QC 观测掩码与矩阵不一致")
    valid = valid[order]
    eligible = np.ones(n_features, dtype=bool) if validation_features is None else np.asarray(validation_features, dtype=bool)
    if eligible.shape != (n_features,):
        raise ValueError("QC 验证特征范围与输入矩阵不一致")
    trend = np.zeros((n_samples, n_features), dtype=float)
    status = np.full(n_features, "corrected", dtype=object)
    errors, baseline, folds = [], [], []
    variable = exact = interpolation = 0
    error_by_feature = np.full((n_features, 2), np.nan)
    paired = np.full((n_features, 3), np.nan)
    for j in range(n_features):
        nodes = fit_idx[valid[:, j]]
        if len(nodes) < _MIN_QC:
            status[j] = "too_few_observations"
            continue
        if nodes[0] != fit_idx[0] or nodes[-1] != fit_idx[-1]:
            status[j] = "endpoint_missing"
            continue
        y, x = L[nodes, j], t[nodes]
        try:
            smoothed = lowess(y, x, frac=frac, it=it, return_sorted=True)
        except Exception as exc:  # 不吞异常：转成带上下文的 ValueError
            raise ValueError(
                f"{method_name}: 特征列 {j} LOWESS 拟合失败 ({type(exc).__name__}: {exc})"
            ) from exc
        smoothed = np.asarray(smoothed, dtype=float)
        if smoothed.shape != (len(nodes), 2) or not np.isfinite(smoothed).all():
            raise ValueError(
                f"{method_name}: 特征列 {j} LOWESS 返回形状/有限性非法 "
                f"(shape={smoothed.shape}, finite={bool(np.isfinite(smoothed).all())})"
            )
        if eligible[j]:
            changing = bool(np.ptp(y) > 1e-10)
            matches = changing and np.max(np.abs(y - smoothed[:, 1])) < 1e-10
            # Exact reproduction of an affine trend alone is not pointwise overfit.
            line = np.interp(x, x[[0, -1]], y[[0, -1]])
            risky = matches and np.max(np.abs(y - line)) > 1e-10
            variable += int(changing)
            exact += int(matches)
            interpolation += int(risky)
            e, b = _qc_holdout(y, x, frac, it, lowess)
            if e:
                errors.extend(e)
                baseline.extend(b)
                folds.append(len(e))
                error_by_feature[j] = np.median(e), np.median(b)
                # Folds share training points. This is a stability screen, not a test.
                gain = np.subtract(b, e)
                paired[j] = len(gain), gain.mean(), gain.std(ddof=1) / np.sqrt(len(gain))
            if guarded:
                if risky:
                    status[j] = "interpolation_risk"
                elif not e:
                    status[j] = "insufficient_validation"
                elif np.all(np.asarray(e) > np.asarray(b) + 1e-10):
                    status[j] = "consistently_worse"
                elif error_by_feature[j, 0] + 1e-10 >= error_by_feature[j, 1]:
                    status[j] = "no_improvement"
                elif paired[j, 1] <= paired[j, 2] + 1e-10:
                    status[j] = "uncertain_improvement"
        elif guarded:
            status[j] = "not_evaluated"
        if status[j] == "corrected":
            trend[:, j] = np.interp(t, smoothed[:, 0], smoothed[:, 1])

    if not np.isfinite(trend).all():
        raise ValueError(f"{method_name}: 趋势含非有限值")

    ref = np.median(trend[qc_idx], axis=0)
    if not np.isfinite(ref).all():
        raise ValueError(f"{method_name}: ref 含非有限值")

    corrected_log = L - trend + ref
    with np.errstate(over="ignore", invalid="ignore"):
        corrected_linear = np.exp(corrected_log)
    if not (np.isfinite(corrected_linear).all() and (corrected_linear > 0).all()):
        raise ValueError(
            f"{method_name}: exp 还原后有非有限或非正值（{int((~np.isfinite(corrected_linear)).sum())} 非有限，"
            f"{int((~(corrected_linear > 0)).sum())} 非正）；拒绝输出不可用线性值"
        )

    diagnostics = _prediction_summary(errors, baseline, folds, variable, exact, interpolation)
    return {
        "diagnostics": diagnostics,
        "fit_status": status,
        "feature_errors": error_by_feature,
        "paired_improvement": paired,
        "trend": trend,
        "ref": ref,
        "corrected_log": corrected_log,
        "corrected_linear": corrected_linear,
        "qc_mask": qc.copy(),
        "injection": t.copy(),
        "fit_indices": fit_idx.astype(int),
        "fit_injection": t_fit.copy(),
        "interpolation_range": (float(t_fit[0]), float(t_fit[-1])),
        "parameters": {
            "frac": frac,
            "it": it,
            "fit_domain": "ln",
            "log_transform": LOG_TRANSFORM_TAG,
            "ref_definition": REF_DEFINITION_TAG,
            "frac_basis": FRAC_BASIS_TAG if frac == 0.67 else "explicit",
            "smoother": "statsmodels.nonparametric.smoothers_lowess.lowess",
            "span_nodes": "qc_rows_only",
            "extrapolation": "none; endpoint hold via np.interp outside QC t range",
            "min_qc": _MIN_QC,
        },
        "audit": {
            "variant": VARIANT_TAG,
            "variant_not_equivalent": True,
            "not_equivalent_to": [
                "R stats::loess (default degree 2, span 0.75)",
                "qcrlscR::qc.rlsc (mean(observed QC log) centering, optional span optimization, "
                "log10 wrapper, outlier replacement, batch shifting)",
            ],
            "statement": (
                "Documented LOWESS variant on natural log QCs; span frac and centering are fixed "
                "engineering defaults. Exact numerical equivalence with any R implementation is "
                "not claimed or verified."
            ),
        },
    }


# ---------------------------------------------------------------------------
# 批内正峰比例校正
# ---------------------------------------------------------------------------
def batch_ratio_correct(
    values: np.ndarray,
    batch_ids: Sequence,
    *,
    sample_ids: Mapping[int, object] | None = None,
) -> dict:
    """全部样本参与拟合。每个特征按池化中位数与批内中位数的比值校正。

    输入为样本 × 特征正值矩阵和逐样本批次标签。sample_ids 只用于审计显示。
    返回校正矩阵、参考中位数、按 batch_ids 排列的批次中位数、乘数及方法记录。
    """
    method_name = "batch_ratio_correct"
    P = _as_finite_2d(values, f"{method_name}: values")
    n_samples, n_features = P.shape
    labels = list(batch_ids)
    if len(labels) != n_samples:
        raise ValueError(
            f"{method_name}: batch_ids 长度 {len(labels)} 与样本数 {n_samples} 不一致"
        )
    for i, label in enumerate(labels):
        if (not pd.api.types.is_scalar(label) or pd.isna(label)
                or (isinstance(label, str) and not label.strip())):
            raise ValueError(f"{method_name}: 样本 {i} 的批次标签缺失或非法")
    if (P <= 0).any():
        i, j = np.argwhere(P <= 0)[0]
        raise ValueError(f"{method_name}: 测值必须严格为正，样本 {i} 特征列 {j} 的值 <= 0")

    unique_batches: list = []
    seen = set()
    for label in labels:
        key = (type(label).__name__, label)
        if key not in seen:
            seen.add(key)
            unique_batches.append(label)
    batch_of = np.empty(n_samples, dtype=int)
    key_to_pos = {(type(b).__name__, b): k for k, b in enumerate(unique_batches)}
    for i, label in enumerate(labels):
        batch_of[i] = key_to_pos[(type(label).__name__, label)]
    members = [np.flatnonzero(batch_of == k) for k in range(len(unique_batches))]
    reference = np.median(P, axis=0)
    if not (np.isfinite(reference).all() and (reference > 0).all()):
        raise ValueError(f"{method_name}: 池化参考中位数非有限或非正")

    n_batches = len(unique_batches)
    batch_median = np.empty((n_batches, n_features), dtype=float)
    for k, rows in enumerate(members):
        batch_median[k] = np.median(P[rows], axis=0)

    if not (np.isfinite(batch_median).all() and (batch_median > 0).all()):
        bad = np.argwhere(~(np.isfinite(batch_median) & (batch_median > 0)))
        k, j = (int(v) for v in bad[0])
        raise ValueError(
            f"{method_name}: 批次 {unique_batches[k]!r} 特征列 {j} 无正测值/中位数非正；"
            "拒绝裁剪或加常数"
        )

    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        multiplier = reference[None, :] / batch_median
        corrected = P * multiplier[batch_of]
    if not (np.isfinite(multiplier).all() and (multiplier > 0).all()):
        raise ValueError(f"{method_name}: 乘数非有限或非正")
    if not (np.isfinite(corrected).all() and (corrected > 0).all()):
        raise ValueError(f"{method_name}: 校正后存在非有限或非正值；拒绝输出")

    return {
        "corrected": corrected,
        "reference_median": reference,
        "batch_median": batch_median,
        "multiplier": multiplier,
        "batch_ids": list(unique_batches),
        "fit_sample_ids": [(sample_ids or {}).get(i, i) for i in range(n_samples)],
        "parameters": {
            "reference_definition": (
                "median of all positive fit-sample measurements per feature (pooled), "
                "not the median of per-batch medians"
            ),
            "batch_median_definition": "median of per-batch measurements per feature (fit batches)",
            "multiplier_definition": "reference_median / batch_median",
            "formula": "P_corr[s in b] = P[s] * reference_median / batch_median[b]",
            "fit_scope": "all samples",
            "positive_validation": "strong: all fit-range values must be finite and > 0",
            "clipping": False,
            "constant_offset": False,
            "centering": "none",
        },
    }
