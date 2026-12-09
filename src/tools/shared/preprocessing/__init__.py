"""02 前处理的共享纯数值组件（无 I/O、无全局状态、失败即抛异常）。

本模块只提供两个纯函数，供 02 六步管线（qc_pipeline / batch_pipeline）与测试共同导入：

- :func:`fit_qc_rlsc_on_log`：在 **ln 域** 逐特征拟合 QC 漂移曲线，返回全样本 trend 与 QC
  趋势参考值 ``ref``。不做 log/exp、不做 I/O，非有限与非法条件一律 ``ValueError``。
- :func:`batch_ratio_correct`：批内**正峰池化中位数**比例校正。参考中位数是全拟合样本正峰
  的池化中位数（不是“各批次中位数再取中位数”），乘以每批正值中位数之比，不加常数、不裁剪。

科学口径（已裁定，无歧义）：
- QC-RLSC 的拟合域是自然对数（``ln``），线性域的完整链由调用方完成：
  ``L = ln(P) -> trend, ref = fit_qc_rlsc_on_log(L, ...) -> P_corr = exp(L - trend + ref)``。
  本模块的 ``corrected_log == log_values - trend + ref``，``corrected_linear == exp(corrected_log)``。
- ``frac`` 是 LOWESS 的样本比例参数（``frac_basis="engineering_default"``），是工程默认值，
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

__all__ = ["fit_qc_rlsc_on_log", "batch_ratio_correct"]

__version__ = "1.0.0"

_AUDIT_VERSION = "shared_preprocessing_numerics/1"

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
def fit_qc_rlsc_on_log(
    log_values: np.ndarray,
    qc_mask: np.ndarray,
    injection: np.ndarray,
    *,
    frac: float = 0.67,
    it: int = 3,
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

    trend = np.empty((n_samples, n_features), dtype=float)
    for j in range(n_features):
        y = L[fit_idx, j]
        try:
            smoothed = lowess(y, t_fit, frac=frac, it=it, return_sorted=True)
        except Exception as exc:  # 不吞异常：转成带上下文的 ValueError
            raise ValueError(
                f"{method_name}: 特征列 {j} LOWESS 拟合失败 ({type(exc).__name__}: {exc})"
            ) from exc
        smoothed = np.asarray(smoothed, dtype=float)
        if smoothed.shape != (fit_idx.size, 2) or not np.isfinite(smoothed).all():
            raise ValueError(
                f"{method_name}: 特征列 {j} LOWESS 返回形状/有限性非法 "
                f"(shape={smoothed.shape}, finite={bool(np.isfinite(smoothed).all())})"
            )
        # 只在 LOWESS 节点范围内插值；范围外用端点值（np.interp 钳制），不做外推。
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

    return {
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
            "frac_basis": FRAC_BASIS_TAG,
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
    fit_sample_ids: Sequence[int] | str = "all",
    fit_mask: np.ndarray | None = None,
    sample_ids: Mapping[int, object] | None = None,
) -> dict:
    """批内正峰**池化中位数**比例校正（乘法，无截断、无加常数）。

    对每个特征 ``f`` 和批次 ``b``（``b`` 的所有样本必须都在拟合样本集内）：

    ``ref_f        = median(P[f, s] for s in fit_samples and P[f, s] > 0)``  （池化所有正拟合测值）
    ``meas[f, b]   = median(P[f, s] for s in fit_samples with batch b and P[f, s] > 0)``
    ``mult[f, b]   = ref_f / meas[f, b]``
    ``P_corr[f, s] = P[f, s] * mult[f, batch(s)]``（``s`` in ``b``，含拟合集外的推断样本）

    参考中位数**不是**“各批次中位数再取中位数”；不等批规模时两者数值不同（见测试）。

    参数
    ----
    values : ndarray (n_samples, n_features) float
        线性强度；必须全部有限，且拟合范围内的测值必须 ``> 0``（强校验，零/负直接报错）。
    batch_ids : sequence of length n_samples
        每个样本的批次标签；不得为缺失值（``None``/NaN/空串）。
    fit_sample_ids : {"all"} | sequence[int], keyword-only, default "all"
        拟合样本（“目标样本集”）：取中位数的范围。
    fit_mask : ndarray (n_samples,) bool, keyword-only, optional
        ``fit_sample_ids="all"`` 的等价布尔写法；与 ``fit_sample_ids`` 互斥。
    sample_ids : Mapping[int, object], keyword-only, optional
        行索引 → 外部样本名，仅用于审计输出 ``fit_sample_ids``/``inference_sample_ids``。

    返回
    ----
    dict
        ``corrected`` (n_samples, n_features)；
        ``reference_median`` (n_features,)；``batch_median`` (n_batches, n_features)；
        ``multiplier`` (n_batches, n_features)``；``batch_ids``（唯一批次，按首次出现顺序）；
        ``fit_sample_ids``（拟合样本的索引或名称）、``inference_sample_ids``（拟合集外样本）；
        ``fit_mask``；``parameters``（公式、池化口径、无裁剪/无加常数、无中心化）。

    失败
    ----
    ValueError：形状/批次/拟合范围非法、拟合范围内非正值或非有限值、批次标签缺失、
    某特征池化正测为空或非有限、某批某特征无正值、乘数非有限或非正、输出非有限或非正。
    """
    method_name = "batch_ratio_correct"
    P = _as_finite_2d(values, f"{method_name}: values")
    n_samples, n_features = P.shape
    if isinstance(fit_mask, np.ndarray) and fit_mask.dtype != np.bool_:
        raise ValueError(f"{method_name}: fit_mask 必须是 bool 数组，实际 dtype={fit_mask.dtype}")

    labels = list(batch_ids)
    if len(labels) != n_samples:
        raise ValueError(
            f"{method_name}: batch_ids 长度 {len(labels)} 与样本数 {n_samples} 不一致"
        )
    for i, label in enumerate(labels):
        missing = label is None
        if not missing:
            try:
                missing = bool(label != label)  # NaN（float）或 pandas NA
            except (TypeError, ValueError):
                missing = False
        if missing or (isinstance(label, str) and not label.strip()):
            raise ValueError(f"{method_name}: 样本 {i} 的批次标签缺失；不推断批次")

    # ---- 拟合范围 ----
    if fit_mask is not None:
        if fit_sample_ids != "all":
            raise ValueError(f"{method_name}: fit_mask 与 fit_sample_ids 互斥，只能给一个")
        fit_flag = _as_mask(fit_mask, n_samples, f"{method_name}: fit_mask")
    elif isinstance(fit_sample_ids, str):
        if fit_sample_ids != "all":
            raise ValueError(
                f"{method_name}: fit_sample_ids 只接受 'all' 或索引序列，实际 {fit_sample_ids!r}"
            )
        fit_flag = np.ones(n_samples, dtype=bool)
    else:
        requested = list(fit_sample_ids)
        if not requested:
            raise ValueError(f"{method_name}: fit_sample_ids 不能为空")
        bad = [s for s in requested if isinstance(s, (bool, np.bool_)) or not isinstance(s, (int, np.integer))]
        if bad:
            raise ValueError(f"{method_name}: fit_sample_ids 必须为整数行索引，非法项 {bad[:5]}")
        idx = np.asarray(requested, dtype=np.int64)
        if ((idx < 0) | (idx >= n_samples)).any():
            raise ValueError(f"{method_name}: fit_sample_ids 越界（样本数 {n_samples}）")
        if np.unique(idx).size != idx.size:
            raise ValueError(f"{method_name}: fit_sample_ids 存在重复索引")
        fit_flag = np.zeros(n_samples, dtype=bool)
        fit_flag[idx] = True

    if not fit_flag.any():
        raise ValueError(f"{method_name}: 拟合样本集为空")
    fit_pos = np.flatnonzero(fit_flag)
    P_fit = P[fit_pos]
    if not (P_fit > 0).all():
        bad_cells = np.argwhere(~(P_fit > 0))
        i, j = (int(v) for v in bad_cells[0])
        raise ValueError(
            f"{method_name}: 拟合范围内存在 <= 0 的测值，首个 (样本 {int(fit_pos[i])}, 特征列 {j})"
            f"={float(P_fit[i, j])!r}，共 {int(bad_cells.shape[0])} 个；"
            "比例校正只接受正有限测值，不裁剪、不加常数"
        )

    # ---- 批次结构：每个批次必须完全落在拟合样本集内 ----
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
    for label, rows in zip(unique_batches, members):
        outside = rows[~fit_flag[rows]]
        if outside.size:
            raise ValueError(
                f"{method_name}: 批次 {label!r} 含拟合样本集外的样本 {outside.tolist()[:5]}；"
                "每个批次必须完全位于拟合样本集内"
            )

    # ---- 池化参考中位数（所有正拟合测值；不是 batch median-of-medians） ----
    reference = np.median(P_fit, axis=0)  # 拟合范围内全部 > 0，故池化正测 == 全部拟合测值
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

    def _names(rows: np.ndarray) -> list:
        if sample_ids is None:
            return [int(r) for r in rows]
        return [sample_ids.get(int(r), int(r)) for r in rows]

    inference_rows = np.flatnonzero(~fit_flag)
    return {
        "corrected": corrected,
        "reference_median": reference,
        "batch_median": batch_median,
        "multiplier": multiplier,
        "batch_ids": list(unique_batches),
        "fit_sample_ids": _names(fit_pos),
        "inference_sample_ids": _names(inference_rows),
        "fit_mask": fit_flag.copy(),
        "parameters": {
            "reference_definition": (
                "median of all positive fit-sample measurements per feature (pooled), "
                "not the median of per-batch medians"
            ),
            "batch_median_definition": "median of per-batch measurements per feature (fit batches)",
            "multiplier_definition": "reference_median / batch_median",
            "formula": "P_corr[s in b] = P[s] * reference_median / batch_median[b]",
            "fit_scope": "fit_sample_ids (default: all samples)",
            "batch_scope": "every batch must lie fully inside the fit sample set",
            "positive_validation": "strong: all fit-range values must be finite and > 0",
            "clipping": False,
            "constant_offset": False,
            "centering": "none",
        },
    }
