"""03 statistics / univariate: 两组的独立方法（Welch t 与 Mann–Whitney U）。

独立可调用：本模块只做纯计算，不读文件、不写文件、不调用综合统计入口
（``statistical_analysis_sklearn_impl`` / mixOmics / ropls / SIMCA），
也**不触发**任何 PLS/PLS-DA 或综合 PCA。

输入域（显式）：

- ``values``：**已处理矩阵**（samples × features），行序与 ``sample_ids`` 一致，
  列序与 ``feature_ids`` 一致。矩阵必须已经由上游完成所需的变换/标度化，
  本模块**不**做 log、不缩放、不中心化、不填补；只检查“有限值”与“设计有效”。
- ``rows``：样本标记，长度必须等于 ``values`` 的行数。

设计域（显式）：**只能**接收恰好两个组。更少或更多的组不会静默改成别的检验，
而是 ``ValueError``（多组请用同目录的 ``multi_group.py``）。
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd
from scipy import stats as sp_stats

#: 本模块支持的两组检验方法名（确切算法名，不允许别名冒充）。
TWO_GROUP_TEST_METHODS: tuple[str, ...] = ("welch_t", "mannwhitney_u")

#: 结果表固定列。
RESULT_COLUMNS: tuple[str, ...] = (
    "feature_id",
    "statistic",
    "pvalue",
    "padj",
    "n",
    "n1",
    "n2",
    "mean_group1",
    "mean_group2",
    "group1_mean_minus_group2_mean",
    "fc_definition",
    "test_method",
    "fdr_method",
    "feature_namespace",
    "contrast_id",
    "group1",
    "group2",
)

#: 对比方向定义（写进返回元数据，供下游判断符号含义）。
CONTRAST_DEFINITION = (
    "group1=control, group2=treatment; "
    "group1_mean_minus_group2_mean = mean(group2) - mean(group1), "
    "computed on the declared analysis scale of the input matrix (no re-transform)"
)

#: 只有调用方显式声明输入来自线性视图时，比值才可证明；否则不伪造 FC。
FC_DEFINITION_PROVEN = "log2(mean_group2/mean_group1) on linear view (caller-declared)"
FC_DEFINITION_NOT_PROVEN = "not_proven (input scale not declared linear)"


def _as_matrix(values, feature_ids: Sequence[str], sample_ids: Sequence[str]) -> np.ndarray:
    """校验矩阵形状与有限性；不做任何数值变换。"""
    matrix = np.asarray(values, dtype=float)
    if matrix.ndim != 2:
        raise ValueError("values 必须是二维矩阵（samples × features）")
    if list(sample_ids) and matrix.shape[0] != len(sample_ids):
        raise ValueError(
            f"values 行数 {matrix.shape[0]} 与 sample_ids 长度 {len(sample_ids)} 不一致"
        )
    if list(feature_ids) and matrix.shape[1] != len(feature_ids):
        raise ValueError(
            f"values 列数 {matrix.shape[1]} 与 feature_ids 长度 {len(feature_ids)} 不一致"
        )
    if matrix.shape[1] == 0:
        raise ValueError("values 至少需要一个特征列")
    if not np.isfinite(matrix).all():
        raise ValueError(
            "输入矩阵含缺失或非有限值；本方法不填补、不绕过，需先显式处理或显式声明排除样本"
        )
    return matrix


def _resolve_two_groups(rows: Sequence[str], group1: str | None, group2: str | None):
    """解析恰好两组的标记，返回 (group1, group2, mask1, mask2)。

    显式给出 group1/group2 时按该方向；未给出时按字典序排序，保证可复现。
    """
    labels = np.asarray([str(r) for r in rows], dtype=object)
    if labels.size == 0:
        raise ValueError("样本标记为空")
    observed = list(dict.fromkeys(labels.tolist()))
    if len(observed) < 2:
        raise ValueError(
            f"两组检验至少需要 2 个不同的组，实际观察到 {len(observed)} 组: {observed}"
        )
    if len(observed) > 2:
        raise ValueError(
            "two_group 方法只接受正好 2 个组，实际观察到 "
            f"{len(observed)} 组: {observed}；多组请使用 multi_group 方法"
        )
    if group1 is None and group2 is None:
        g1, g2 = sorted(observed)
    elif group1 is None or group2 is None:
        raise ValueError("group1 与 group2 必须同时给出或同时缺省")
    else:
        g1, g2 = str(group1), str(group2)
        if g1 == g2:
            raise ValueError("group1 与 group2 不能相同")
        missing = [g for g in (g1, g2) if g not in set(observed)]
        if missing:
            raise ValueError(f"请求的组 {missing} 不在样本标记中；实际组: {observed}")
    mask1 = labels == g1
    mask2 = labels == g2
    return g1, g2, mask1, mask2


def _mannwhitney(values1: np.ndarray, values2: np.ndarray) -> tuple[float, float]:
    """scipy 原生双侧 Mann–Whitney U（精确 p 在无并列/小样本下，否则自动切换）。"""
    result = sp_stats.mannwhitneyu(values1, values2, alternative="two-sided")
    return float(result.statistic), float(result.pvalue)


def _welch(values1: np.ndarray, values2: np.ndarray) -> tuple[float, float]:
    """scipy 原生 Welch t（``equal_var=False``）；每组样本量 >= 2 才可算。"""
    if len(values1) < 2 or len(values2) < 2:
        raise ValueError(
            f"Welch 检验要求每组至少 2 个样本，实际 n1={len(values1)}, n2={len(values2)}"
        )
    result = sp_stats.ttest_ind(values1, values2, equal_var=False)
    return float(result.statistic), float(result.pvalue)


def run_two_group_test(
    values,
    feature_ids: Sequence[str],
    *,
    rows: Sequence[str],
    sample_ids: Sequence[str] | None = None,
    test_method: str = "welch_t",
    group1: str | None = None,
    group2: str | None = None,
    feature_namespace: str,
    contrast_id: str,
    fdr_method: str = "fdr_bh",
    linear_view: bool = False,
) -> tuple[pd.DataFrame, dict]:
    """对每个特征执行一个两组检验，返回 (结果表, 元数据)。

    Parameters
    ----------
    values : array-like, shape (n_samples, n_features)
        已处理矩阵；本函数不重复 log/scale。
    feature_ids : sequence of str
        与 ``values`` 列一一对应；用于结果表中的特征身份。
    rows : sequence of str
        每个样本的组标记（长度 == n_samples）。
    sample_ids : sequence of str, optional
        仅用于形状校验与审计（不写进结果表）。
    test_method : {"welch_t", "mannwhitney_u"}
        确切的检验算法；其他值 ``ValueError``。
    group1, group2 : str, optional
        对比方向。缺省时按字典序排序，保证可复现。
    feature_namespace : str
        特征身份命名空间（必填），写入元数据与结果表。
    contrast_id : str
        比较身份（必填），用于区分多次比较的输出。
    fdr_method : {"fdr_bh"}
        多重检验校正；目前只支持 BH-FDR（复用 step8 的 ``_bh_fdr`` 单一实现）。
    linear_view : bool
        调用方是否**显式声明**输入矩阵是线性视图。仅当为 True 时 ``fc_definition``
        标记为可证明的 ``log2(mean2/mean1)``；否则 ``not_proven`` 且不提供比值列。

    Returns
    -------
    (DataFrame, dict)
        结果表列见 ``RESULT_COLUMNS``（检验统计量、p、BH 校正 p、组均值与方向）。
        比值 FC 不在本表：本方法只提供均值差与对比方向元数据，FC 规则由 differential 模块负责。
    """
    if test_method not in TWO_GROUP_TEST_METHODS:
        raise ValueError(
            f"test_method 必须是 {TWO_GROUP_TEST_METHODS} 之一，收到 {test_method!r}"
        )
    if not str(feature_namespace).strip():
        raise ValueError("feature_namespace 必填")
    if not str(contrast_id).strip():
        raise ValueError("contrast_id 必填")
    if fdr_method != "fdr_bh":
        raise ValueError("目前仅支持 fdr_method='fdr_bh'")

    feature_ids = [str(f) for f in feature_ids]
    sample_ids = [str(s) for s in (sample_ids if sample_ids is not None else range(len(rows)))]
    matrix = _as_matrix(values, feature_ids, sample_ids)
    g1, g2, mask1, mask2 = _resolve_two_groups(rows, group1, group2)

    n1 = int(mask1.sum())
    n2 = int(mask2.sum())
    if test_method == "welch_t" and (n1 < 2 or n2 < 2):
        raise ValueError(
            f"Welch 检验要求每组至少 2 个样本，实际 n1={n1}, n2={n2}"
        )
    if test_method == "mannwhitney_u" and (n1 < 1 or n2 < 1):
        raise ValueError(f"Mann–Whitney 每组至少 1 个样本，实际 n1={n1}, n2={n2}")

    block1 = matrix[mask1]
    block2 = matrix[mask2]
    n_feat = matrix.shape[1]
    stat = np.full(n_feat, np.nan)
    pvalue = np.full(n_feat, np.nan)
    test = _welch if test_method == "welch_t" else _mannwhitney
    test_groups = (block2, block1) if test_method == "welch_t" else (block1, block2)
    for j in range(n_feat):
        # A t statistic is signed, so orient it as group2 minus group1.
        # Mann–Whitney's U is an unsigned rank statistic; retain group1 first.
        stat[j], pvalue[j] = test(test_groups[0][:, j], test_groups[1][:, j])

    # 复用唯一 BH-FDR 实现（R p.adjust(method="fdr") 数值一致）。
    from src.tools.step8_statistical_analysis import _bh_fdr

    padj = _bh_fdr(pvalue)

    mean1 = block1.mean(axis=0)
    mean2 = block2.mean(axis=0)
    fc_definition = FC_DEFINITION_PROVEN if linear_view else FC_DEFINITION_NOT_PROVEN
    result = pd.DataFrame(
        {
            "feature_id": feature_ids,
            "statistic": stat,
            "pvalue": pvalue,
            "padj": padj,
            "n": n1 + n2,
            "n1": n1,
            "n2": n2,
            "mean_group1": mean1,
            "mean_group2": mean2,
            "group1_mean_minus_group2_mean": mean2 - mean1,
            "fc_definition": fc_definition,
            "test_method": test_method,
            "fdr_method": fdr_method,
            "feature_namespace": str(feature_namespace),
            "contrast_id": str(contrast_id),
            "group1": g1,
            "group2": g2,
        }
    )
    result = result.loc[:, list(RESULT_COLUMNS)]
    meta = {
        "method": test_method,
        "method_family": "univariate_two_group_independent",
        "n_features": n_feat,
        "n_samples": int(matrix.shape[0]),
        "n1": n1,
        "n2": n2,
        "group1": g1,
        "group2": g2,
        "contrast_definition": CONTRAST_DEFINITION,
        "effect_sizes": {
            "group1_mean_minus_group2_mean": "mean(group2) - mean(group1) on the declared analysis scale",
            "fc": fc_definition,
        },
        "fc_provided": False,
        "fc_status": "declared_provable" if linear_view else "not_proven",
        "fdr_method": fdr_method,
        "fdr_scope": "all tested features",
        "feature_namespace": str(feature_namespace),
        "contrast_id": str(contrast_id),
        "transform_applied": "none (input is already-processed matrix)",
        "supervised_model_called": False,
        "pls_called": False,
    }
    return result, meta
