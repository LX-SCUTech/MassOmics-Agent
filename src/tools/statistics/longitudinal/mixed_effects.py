"""03 longitudinal mixed-effects regression with a subject random intercept."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from ._design import fixed_formula, prepare_design


def run_mixed_effects(
    data: pd.DataFrame,
    *,
    outcome: str,
    factor_a: str,
    factor_b: str,
    subject: str,
    covariates: Sequence[str] = (),
    feature_namespace: str,
    contrast_id: str,
    reml: bool = True,
) -> tuple[pd.DataFrame, dict]:
    """Fit ``outcome ~ factor_a * factor_b + covariates`` with random subject intercepts.

    Factors are categorical; covariates must be finite numeric columns. At least
    three subjects and some repeated observations are required. Single-observation
    subjects are retained. The function rejects missing/non-finite inputs and rank-deficient
    fixed-effect designs. It raises when the fitted optimizer does not converge.
    No transformation, imputation, row dropping, or alternative backend is used.
    """
    if not str(feature_namespace).strip() or not str(contrast_id).strip():
        raise ValueError("feature_namespace 和 contrast_id 必须显式提供")
    if not isinstance(reml, bool):
        raise TypeError("reml 必须是 bool")
    frame, info = prepare_design(
        data,
        outcome=outcome,
        factor_a=factor_a,
        factor_b=factor_b,
        subject=subject,
        covariates=covariates,
    )
    if info["n_subjects"] < 3:
        raise ValueError("随机截距混合模型至少需要三个 subject")
    counts = frame.groupby(subject, observed=True).size()
    if not counts.ge(2).any():
        raise ValueError("随机截距无法与残差区分，需有受试者至少有两条观测")

    formula = fixed_formula(outcome, factor_a, factor_b, covariates)
    import statsmodels.formula.api as smf

    model = smf.mixedlm(formula, data=frame, groups=frame[subject], re_formula="1")
    if int(np.linalg.matrix_rank(model.exog)) < int(model.exog.shape[1]):
        raise ValueError("混合效应模型固定效应设计矩阵秩不足；因素或协变量存在完全共线")
    if len(frame) <= model.exog.shape[1]:
        raise ValueError("混合效应模型残差自由度不足，无法估计方差")
    # BFGS avoids a known L-BFGS singular-Hessian failure on identifiable
    # random-intercept designs while retaining gradient-based optimization.
    fitted = model.fit(reml=reml, method="bfgs", maxiter=500, disp=False)
    if not bool(fitted.converged):
        raise RuntimeError("statsmodels MixedLM 未收敛；没有返回可解释的模型结果")

    variances = [float(fitted.cov_re.iloc[0, 0]), float(fitted.scale)]
    if not np.isfinite(variances).all() or variances[0] < 0 or variances[1] <= 0:
        raise RuntimeError("MixedLM 返回无效的随机截距方差或残差方差")
    ci = fitted.conf_int()
    table = pd.DataFrame({
        "term": fitted.fe_params.index.astype(str),
        "estimate": fitted.fe_params.to_numpy(dtype=float),
        "std_error": fitted.bse_fe.to_numpy(dtype=float),
        "z_value": fitted.tvalues.loc[fitted.fe_params.index].to_numpy(dtype=float),
        "pvalue": fitted.pvalues.loc[fitted.fe_params.index].to_numpy(dtype=float),
        "ci_low": ci.loc[fitted.fe_params.index, 0].to_numpy(dtype=float),
        "ci_high": ci.loc[fitted.fe_params.index, 1].to_numpy(dtype=float),
    })
    if not np.isfinite(table[["estimate", "std_error", "z_value", "pvalue", "ci_low", "ci_high"]].to_numpy()).all():
        raise RuntimeError("MixedLM 返回非有限固定效应结果")

    info.update({
        "method": "mixed_effects",
        "backend_identity": "statsmodels.MixedLM",
        "formula": formula,
        "random_effects": {"group": subject, "structure": "random_intercept"},
        "subject_column": subject,
        "factor_a": factor_a,
        "factor_b": factor_b,
        "feature_namespace": str(feature_namespace),
        "contrast_id": str(contrast_id),
        "estimation": "REML" if reml else "ML",
        "optimizer": "BFGS",
        "test_distribution": "asymptotic normal z test",
        "converged": True,
        "n_subjects_by_observation": {str(key): int(value) for key, value in counts.items()},
        "random_intercept_variance": variances[0],
        "residual_variance": variances[1],
    })
    return table, info
