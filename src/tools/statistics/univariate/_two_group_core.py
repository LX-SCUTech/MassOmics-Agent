"""正式两组检验共用计算。输入为同一分析尺度下的两个样本向量。"""

import numpy as np
from scipy import stats as sp_stats


def bh_fdr(pvalues):
    """Benjamini–Hochberg adjustment, excluding non-finite p-values."""
    values = np.asarray(pvalues, dtype=float)
    adjusted = np.full(values.shape, np.nan, dtype=float)
    valid = np.isfinite(values)
    if np.any(valid):
        if np.any((values[valid] < 0) | (values[valid] > 1)):
            raise ValueError("p-values must be in [0, 1]")
        indices = np.flatnonzero(valid)
        order = np.argsort(values[valid], kind="mergesort")
        ranked = values[valid][order] * len(indices) / np.arange(1, len(indices) + 1)
        ranked = np.minimum.accumulate(ranked[::-1])[::-1]
        adjusted[indices[order]] = np.minimum(ranked, 1.0)
    return adjusted


def mannwhitney_u(group1, group2):
    """U 对应第一组。SciPy 不返回分支名，按其文档记录 auto 的逐特征选择。"""
    result = sp_stats.mannwhitneyu(group1, group2, alternative="two-sided", method="auto")
    small = min(len(group1), len(group2)) <= 8
    exact = small and np.unique(np.concatenate((group1, group2))).size == len(group1) + len(group2)
    return float(result.statistic), float(result.pvalue), "exact" if exact else "asymptotic"


def welch_t(group1, group2):
    """始终按第二组减第一组计算，与均值差方向一致。"""
    result = sp_stats.ttest_ind(group2, group1, equal_var=False)
    return float(result.statistic), float(result.pvalue)
