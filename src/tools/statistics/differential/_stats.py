"""Shared multiple-testing and differential statistics calculations."""
from __future__ import annotations

import numpy as np
from scipy import stats as sp_stats

from src.tools.statistics.univariate._two_group_core import bh_fdr, mannwhitney_u, welch_t


def effect_scale(definition, transform):
    if definition == "not_applicable":
        return "not_applicable"
    if definition == "log2_mean_ratio":
        return "log2(mean(group2)/mean(group1))"
    return f"difference of transformed means ({transform})"


def _ropls_differential_stats(
    X, groups, *, test_method="legacy", raw=None, effect_size_method="legacy",
    linear_scale=False, group_order=None, calculation_methods=None, test_values=None,
):
    """Calculate feature tests in an explicitly ordered group design.

    ``legacy`` preserves the historical Welch test on transformed, unscaled
    values. For OPLS legacy, pass the fitted
    scaled matrix as test_values, retaining unscaled means for the effect.
    """
    matrix = np.asarray(X, dtype=float)
    labels = np.asarray(groups, dtype=object)
    if matrix.ndim != 2 or labels.ndim != 1 or matrix.shape[1] != labels.size:
        raise ValueError("X must be features × samples and match groups")
    if not np.isfinite(matrix).all():
        raise ValueError("statistics input contains non-finite values")
    observed = list(dict.fromkeys(labels.tolist()))
    levels = list(group_order) if group_order is not None else sorted(observed)
    if len(levels) != len(observed) or set(levels) != set(observed):
        raise ValueError("comparison group order does not match actual samples")
    methods = []
    statistic = np.full(matrix.shape[0], np.nan)
    pvalue = np.full(matrix.shape[0], np.nan)
    effect = np.full(matrix.shape[0], np.nan)
    if test_method not in {"legacy", "welch_t", "mannwhitney_u", "one_way_anova"}:
        raise ValueError(f"unsupported test_method {test_method!r}")
    if len(levels) < 2:
        raise ValueError("at least two groups are required")
    if (test_method == "one_way_anova") != (len(levels) >= 3) and test_method != "legacy":
        raise ValueError("one_way_anova requires >=3 groups; two-group methods require exactly two")

    tests = matrix if test_values is None else np.asarray(test_values, dtype=float)
    if tests.shape != matrix.shape or not np.isfinite(tests).all():
        raise ValueError("test matrix must match the finite effect matrix")
    legacy_method = "welch_t" if len(levels) == 2 else "one_way_anova"
    for i, blocks in enumerate(zip(*(tests[:, labels == level] for level in levels))):
        method = legacy_method if test_method == "legacy" else test_method
        minimum = 1 if method == "mannwhitney_u" else 2
        if min(map(len, blocks)) < minimum:
            methods.append("untestable")
            continue
        if method == "welch_t":
            if test_method == "legacy" and test_values is not None:
                # R t.test rejects effectively constant observations.
                se = np.sqrt(sum(np.var(b, ddof=1) / len(b) for b in blocks))
                if se <= 0 or se < 10 * np.finfo(float).eps * max(abs(b.mean()) for b in blocks):
                    methods.append("untestable")
                    continue
            if len(levels) != 2:
                raise ValueError("Welch test requires exactly two groups")
            statistic[i], pvalue[i] = welch_t(*blocks)
        elif method == "mannwhitney_u":
            statistic[i], pvalue[i], method = mannwhitney_u(*blocks)
        elif np.ptp(matrix[i]) > 0:
            statistic[i], pvalue[i] = sp_stats.f_oneway(*blocks)
        methods.append(method if np.isfinite(pvalue[i]) else "untestable")

    if len(levels) == 2:
        effect = matrix[:, labels == levels[1]].mean(axis=1) - matrix[:, labels == levels[0]].mean(axis=1)
    if effect_size_method == "log2_mean_ratio":
        raw_matrix = np.asarray(raw, dtype=float) if raw is not None else None
        if len(levels) != 2 or raw_matrix is None or not linear_scale:
            raise ValueError("log2_mean_ratio requires two groups and a proven linear source")
        raw_blocks = [raw_matrix[:, labels == level] for level in levels]
        means = [block.mean(axis=1) for block in raw_blocks]
        if any(not np.isfinite(v).all() or np.any(v <= 0) for v in means):
            raise ValueError("log2_mean_ratio requires finite positive group means")
        effect = np.log2(means[1]) - np.log2(means[0])
    elif effect_size_method != "legacy":
        raise ValueError(f"unsupported effect_size_method {effect_size_method!r}")
    if calculation_methods is not None:
        calculation_methods.extend(methods)
    return statistic, pvalue, bh_fdr(pvalue), effect


def _significance(pvalue, padj, effect, use_fdr, pvalue_threshold,
                  padj_threshold, log2fc_threshold, *, use_fc_threshold: bool):
    if not isinstance(use_fc_threshold, bool):
        raise ValueError("use_fc_threshold must be a boolean")
    pvalues = np.asarray(padj if use_fdr else pvalue, dtype=float)
    threshold = padj_threshold if use_fdr else pvalue_threshold
    selected = np.isfinite(pvalues) & (pvalues < threshold)
    if use_fc_threshold:
        effects = np.asarray(effect, dtype=float)
        selected &= np.isfinite(effects) & (np.abs(effects) >= log2fc_threshold)
    return selected
