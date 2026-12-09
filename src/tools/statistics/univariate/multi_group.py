"""03 statistics / univariate: 多组（>=3）的独立方法（单因素 ANOVA 与 Kruskal–Wallis）。

独立可调用：本模块只做纯计算，不读文件、不写文件、不调用综合统计入口
（``statistical_analysis_sklearn_impl`` / mixOmics / ropls / SIMCA），
也**不触发**任何 PLS/PLS-DA 或综合 PCA。

输入域（显式）：

- ``values``：**已处理矩阵**（samples × features），行序与 ``sample_ids`` 一致，
  列序与 ``feature_ids`` 一致。矩阵必须已经由上游完成所需的变换/标度化，
  本模块**不**做 log、不缩放、不中心化、不填补；只检查“有限值”与“设计有效”。
- ``rows``：样本标记，长度必须等于 ``values`` 的行数。

设计域（显式）：**只能**接收 >=3 个组。若观察到 2 组或 1 组，本模块**不会**静默退化为
两组检验（Welch / Mann–Whitney），而是 ``ValueError``；两组请用同目录的 ``two_group.py``。

多组方法**不**产出两组方向性的 FC：``fc_definition`` 恒为 ``"not_applicable"``，
只给各组的算术均值。如需组间两两对比，必须另行显式声明对比身份（contrast_id）。
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd
from scipy import stats as sp_stats

#: 本模块支持的多组检验方法名（确切算法名，不允许别名冒充）。
MULTI_GROUP_TEST_METHODS: tuple[str, ...] = ("one_way_anova", "kruskal_wallis")

#: 结果表固定列。
RESULT_COLUMNS: tuple[str, ...] = (
    "feature_id",
    "statistic",
    "pvalue",
    "padj",
    "n",
    "n_groups",
    "min_group_n",
    "group_n",
    "group_means",
    "fc_definition",
    "test_method",
    "fdr_method",
    "feature_namespace",
    "contrast_id",
    "groups",
)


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


def _validate_design(rows: Sequence[str], min_group_size: int):
    """校验 >=3 组且每组样本量足够；返回按字典序排序的组名列表。

    组序按字典序固定，保证结果可复现；不因组标签是数字而引入人为排序。
    """
    labels = np.asarray([str(r) for r in rows], dtype=object)
    if labels.size == 0:
        raise ValueError("样本标记为空")
    observed = sorted(set(labels.tolist()))
    if len(observed) < 3:
        raise ValueError(
            "multi_group 方法要求 >=3 个组，实际观察到 "
            f"{len(observed)} 组: {observed}；两组请使用 two_group 方法，"
            "本方法不会静默改用两组检验"
        )
    counts = {g: int((labels == g).sum()) for g in observed}
    too_small = {g: c for g, c in counts.items() if c < min_group_size}
    if too_small:
        raise ValueError(
            f"每组至少需要 {min_group_size} 个样本，实际样本量 {too_small}"
        )
    return observed, counts


def run_multi_group_test(
    values,
    feature_ids: Sequence[str],
    *,
    rows: Sequence[str],
    sample_ids: Sequence[str] | None = None,
    test_method: str = "one_way_anova",
    feature_namespace: str,
    contrast_id: str,
    fdr_method: str = "fdr_bh",
    min_group_size: int = 2,
) -> tuple[pd.DataFrame, dict]:
    """对每个特征执行一个多组检验，返回 (结果表, 元数据)。

    Parameters
    ----------
    values : array-like, shape (n_samples, n_features)
        已处理矩阵；本函数不重复 log/scale。
    feature_ids : sequence of str
        与 ``values`` 列一一对应。
    rows : sequence of str
        每个样本的组标记；必须 >=3 组且每组 >= ``min_group_size``。
    sample_ids : sequence of str, optional
        仅用于形状校验与审计。
    test_method : {"one_way_anova", "kruskal_wallis"}
        确切的检验算法；其他值 ``ValueError``。
        注意 ``kruskal_wallis`` 调用 scipy 默认（含并列校正）；``one_way_anova`` 为
        ``scipy.stats.f_oneway``（不假定等方差）。
    feature_namespace : str
        特征身份命名空间（必填）。
    contrast_id : str
        比较身份（必填）。
    fdr_method : {"fdr_bh"}
        仅支持 BH-FDR，复用 step8 的 ``_bh_fdr`` 单一实现。
    min_group_size : int
        每组最小样本量，默认 2（ANOVA 与 KW 在此门槛下均可计算）。

    Returns
    -------
    (DataFrame, dict)
        结果表列见 ``RESULT_COLUMNS``。多组方法不给方向性 FC，
        ``fc_definition`` 恒为 ``"not_applicable"``。
    """
    if test_method not in MULTI_GROUP_TEST_METHODS:
        raise ValueError(
            f"test_method 必须是 {MULTI_GROUP_TEST_METHODS} 之一，收到 {test_method!r}"
        )
    if not str(feature_namespace).strip():
        raise ValueError("feature_namespace 必填")
    if not str(contrast_id).strip():
        raise ValueError("contrast_id 必填")
    if fdr_method != "fdr_bh":
        raise ValueError("目前仅支持 fdr_method='fdr_bh'")
    if int(min_group_size) < 2:
        raise ValueError("min_group_size 必须 >= 2")

    feature_ids = [str(f) for f in feature_ids]
    sample_ids = [str(s) for s in (sample_ids if sample_ids is not None else range(len(rows)))]
    matrix = _as_matrix(values, feature_ids, sample_ids)
    labels = np.asarray([str(r) for r in rows], dtype=object)
    groups, counts = _validate_design(rows, int(min_group_size))

    blocks = [matrix[labels == g] for g in groups]
    n_feat = matrix.shape[1]
    stat = np.full(n_feat, np.nan)
    pvalue = np.full(n_feat, np.nan)
    for j in range(n_feat):
        columns = [block[:, j] for block in blocks]
        if test_method == "one_way_anova":
            stat[j], pvalue[j] = sp_stats.f_oneway(*columns)
        else:
            stat[j], pvalue[j] = sp_stats.kruskal(*columns)

    # 复用唯一 BH-FDR 实现（R p.adjust(method="fdr") 数值一致）。
    from src.tools.step8_statistical_analysis import _bh_fdr

    padj = _bh_fdr(pvalue)

    means = np.column_stack([block.mean(axis=0) for block in blocks])  # (n_feat, n_groups)
    group_n = ";".join(f"{g}:{counts[g]}" for g in groups)
    result = pd.DataFrame(
        {
            "feature_id": feature_ids,
            "statistic": stat,
            "pvalue": pvalue,
            "padj": padj,
            "n": int(matrix.shape[0]),
            "n_groups": len(groups),
            "min_group_n": int(min(counts.values())),
            "group_n": group_n,
            "group_means": [""] * n_feat,
            "fc_definition": "not_applicable",
            "test_method": test_method,
            "fdr_method": fdr_method,
            "feature_namespace": str(feature_namespace),
            "contrast_id": str(contrast_id),
            "groups": ";".join(groups),
        }
    )
    # 逐特征记录各组均值，保持列序与 groups 一致（可复验，不伪造组间方向）。
    result["group_means"] = [
        ";".join(f"{g}:{means[i, k]:.10g}" for k, g in enumerate(groups))
        for i in range(n_feat)
    ]
    result = result.loc[:, list(RESULT_COLUMNS)]
    meta = {
        "method": test_method,
        "method_family": "univariate_multi_group_independent",
        "n_features": n_feat,
        "n_samples": int(matrix.shape[0]),
        "n_groups": len(groups),
        "groups": groups,
        "group_counts": counts,
        "min_group_size": int(min_group_size),
        "contrast_definition": "omnibus test across all declared groups; no pairwise direction",
        "effect_sizes": {"fc": "not_applicable for multi-group tests"},
        "fc_provided": False,
        "fdr_method": fdr_method,
        "fdr_scope": "all tested features",
        "feature_namespace": str(feature_namespace),
        "contrast_id": str(contrast_id),
        "transform_applied": "none (input is already-processed matrix)",
        "supervised_model_called": False,
        "pls_called": False,
    }
    return result, meta
