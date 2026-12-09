"""03 两因素 ANOVA，支持独立组或完整平衡的双因素组内设计。"""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from ._design import fixed_formula, prepare_design, quoted


def run_two_factor_anova(
    data: pd.DataFrame,
    *,
    outcome: str,
    factor_a: str,
    factor_b: str,
    subject: str | None = None,
    covariates: Sequence[str] = (),
    feature_namespace: str,
    contrast_id: str,
) -> tuple[pd.DataFrame, dict]:
    """Fit a two-factor ANOVA and return its term table and design audit.

    With ``subject=None``, rows are assumed independent and Type-II OLS ANOVA is
    used.  With ``subject`` set, both factors are within-subject factors and the
    function uses ``statsmodels.stats.anova.AnovaRM``.  The repeated-measures
    design must be balanced, with exactly one observation per subject/factor
    combination.  Covariates are supported only in the independent OLS mode.

    Input data must already use the intended measurement scale. Missing rows are
    rejected; this function never transforms, imputes, or silently drops data.
    """
    if not str(feature_namespace).strip() or not str(contrast_id).strip():
        raise ValueError("feature_namespace 和 contrast_id 必须显式提供")
    frame, info = prepare_design(
        data,
        outcome=outcome,
        factor_a=factor_a,
        factor_b=factor_b,
        subject=subject,
        covariates=covariates,
    )

    if subject is not None:
        if covariates:
            raise ValueError("AnovaRM 不支持 covariates；有协变量时请使用 run_mixed_effects")
        if info["n_subjects"] < 2:
            raise ValueError("重复测量 ANOVA 至少需要两个 subject")
        cell_keys = [subject, factor_a, factor_b]
        if frame.duplicated(cell_keys).any():
            raise ValueError("重复测量 ANOVA 每个 subject×factor_a×factor_b 组合必须恰有一条记录")
        observed_cells = frame.groupby([factor_a, factor_b], observed=True).size()
        expected_cells = len(info["factor_levels"][factor_a]) * len(info["factor_levels"][factor_b])
        if len(observed_cells) != expected_cells:
            raise ValueError("重复测量 ANOVA 必须包含所有 factor_a×factor_b 组合")
        subject_cells = frame.groupby(subject, observed=True).size()
        if not subject_cells.eq(expected_cells).all():
            raise ValueError("重复测量 ANOVA 要求每个 subject 都有完整且相同的因素组合")
        from statsmodels.stats.anova import AnovaRM

        fitted = AnovaRM(
            frame,
            depvar=outcome,
            subject=subject,
            within=[factor_a, factor_b],
        ).fit()
        table = fitted.anova_table.reset_index().rename(
            columns={"index": "effect", "F Value": "statistic", "Num DF": "df_num",
                     "Den DF": "df_den", "Pr > F": "pvalue"}
        )
        method = "statsmodels.AnovaRM"
        formula = f"{quoted(outcome)} ~ C({quoted(factor_a)}) * C({quoted(factor_b)}); subject={quoted(subject)}"
        design = "balanced_two_within_subject_factors"
    else:
        import statsmodels.api as sm
        import statsmodels.formula.api as smf

        formula = fixed_formula(outcome, factor_a, factor_b, covariates)
        model = smf.ols(formula, data=frame).fit()
        if int(model.model.exog.shape[1]) != int(model.model.rank):
            raise ValueError("两因素 ANOVA 设计矩阵秩不足；因素或协变量存在完全共线")
        raw = sm.stats.anova_lm(model, typ=2)
        table = raw.rename(columns={"sum_sq": "sum_sq", "df": "df_num", "F": "statistic", "PR(>F)": "pvalue"})
        table.insert(0, "effect", table.index.astype(str))
        table["df_den"] = float(model.df_resid)
        table = table.reset_index(drop=True)
        method = "statsmodels.OLS + type-II ANOVA"
        design = "independent_observations"

    info.update({
        "method": "two_factor_anova",
        "backend_identity": method,
        "formula": formula,
        "design": design,
        "subject_column": subject,
        "factor_a": factor_a,
        "factor_b": factor_b,
        "feature_namespace": str(feature_namespace),
        "contrast_id": str(contrast_id),
    })
    return table, info
