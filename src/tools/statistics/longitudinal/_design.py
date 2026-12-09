"""纵向模型的输入与设计校验。"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd


def prepare_design(
    data: pd.DataFrame,
    *,
    outcome: str,
    factor_a: str,
    factor_b: str,
    subject: str | None,
    covariates: Sequence[str] = (),
) -> tuple[pd.DataFrame, dict]:
    """校验完整设计，不丢行、不填值、不做隐式变换。"""
    if not isinstance(data, pd.DataFrame):
        raise TypeError("data 必须是 pandas.DataFrame，每行代表一个样本/时间点")
    columns = [outcome, factor_a, factor_b, *covariates]
    if subject is not None:
        columns.append(subject)
    if len(set(columns)) != len(columns):
        raise ValueError("outcome、因素、subject 和 covariates 必须是不同列")
    missing = [column for column in columns if column not in data.columns]
    if missing:
        raise ValueError(f"设计数据缺少列: {missing}")
    if data.empty:
        raise ValueError("设计数据为空")

    frame = data.loc[:, columns].copy()
    if frame.loc[:, columns].isna().any().any():
        missing_counts = frame.loc[:, columns].isna().sum()
        missing_counts = {str(k): int(v) for k, v in missing_counts.items() if v}
        raise ValueError(f"纵向模型不自动删除或填补缺失记录: {missing_counts}")
    try:
        frame[outcome] = pd.to_numeric(frame[outcome], errors="raise").astype(float)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"outcome={outcome!r} 必须是数值列") from exc
    if not np.isfinite(frame[outcome].to_numpy()).all():
        raise ValueError("outcome 含 NaN 或无穷值")

    for covariate in covariates:
        try:
            frame[covariate] = pd.to_numeric(frame[covariate], errors="raise").astype(float)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"协变量 {covariate!r} 必须是数值列") from exc
        if not np.isfinite(frame[covariate].to_numpy()).all():
            raise ValueError(f"协变量 {covariate!r} 含 NaN 或无穷值")

    factors = [factor_a, factor_b]
    levels = {}
    for factor in factors:
        values = frame[factor].astype(str)
        if values.str.strip().eq("").any():
            raise ValueError(f"因素 {factor!r} 含空标签")
        frame[factor] = values.astype("category")
        levels[factor] = [str(value) for value in frame[factor].cat.categories]
        if len(levels[factor]) < 2:
            raise ValueError(f"因素 {factor!r} 至少需要两个水平")

    if subject is not None:
        subjects = frame[subject].astype(str)
        if subjects.str.strip().eq("").any():
            raise ValueError(f"subject 列 {subject!r} 含空标识")
        frame[subject] = subjects
        subject_count = int(subjects.nunique())
    else:
        subject_count = int(len(frame))

    info = {
        "n_observations": int(len(frame)),
        "n_subjects": subject_count,
        "factor_levels": levels,
        "covariates": [str(value) for value in covariates],
        "missing_policy": "reject; no row dropping or imputation",
        "transform_applied": "none; input values are used as supplied",
    }
    return frame, info


def quoted(column: str) -> str:
    """Return a Patsy Q expression for a literal DataFrame column name."""
    return f"Q({column!r})"


def fixed_formula(outcome: str, factor_a: str, factor_b: str, covariates: Sequence[str]) -> str:
    terms = [f"C({quoted(factor_a)}) * C({quoted(factor_b)})"]
    terms.extend(quoted(name) for name in covariates)
    return f"{quoted(outcome)} ~ " + " + ".join(terms)
