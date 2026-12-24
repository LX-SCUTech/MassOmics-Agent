"""纵向模型的输入与设计校验。"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd


def _numeric_column(values: pd.Series, label: str) -> pd.Series:
    """先检查原始标量，避免混合列在数值转换时丢失类型信息。"""
    for value in values:
        if isinstance(value, (bool, np.bool_)):
            raise ValueError(f"{label} 不接受布尔值")
        if isinstance(value, (complex, np.complexfloating)):
            raise ValueError(f"{label} 不接受复数值")
    try:
        numeric = pd.to_numeric(values, errors="raise").astype(float)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 必须是数值列") from exc
    if not np.isfinite(numeric.to_numpy()).all():
        raise ValueError(f"{label} 含 NaN 或无穷值")
    return numeric


def _checked_labels(values: pd.Series, label: str) -> pd.Series:
    """只拒绝转成相同文本的不同类型标签，保留原始文本和前导零。"""
    seen: dict[str, type] = {}
    for value in values:
        text = str(value)
        kind = type(value.item()) if isinstance(value, np.generic) else type(value)
        if seen.setdefault(text, kind) is not kind:
            raise ValueError(f"{label} 含混合类型歧义，多个标签会转为 {text!r}")
    return values.astype(str)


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
    if data.columns.has_duplicates:
        duplicates = data.columns[data.columns.duplicated()].unique().tolist()
        raise ValueError(f"设计数据含重复列名: {duplicates}")
    columns = [outcome, factor_a, factor_b, *covariates]
    if subject is not None:
        columns.append(subject)
    if len(set(columns)) != len(columns):
        raise ValueError("outcome、因素、subject 和 covariates 必须是不同列")
    missing = [column for column in columns if column not in data.columns]
    if missing:
        raise ValueError(f"设计数据缺少列: {missing}")
    conflicts = sorted({"C", "Q"}.intersection(columns))
    if conflicts:
        raise ValueError(f"设计列名与 Patsy 公式函数冲突，请重命名这些列: {conflicts}")
    if data.empty:
        raise ValueError("设计数据为空")

    frame = data.loc[:, columns].copy()
    if frame.loc[:, columns].isna().any().any():
        missing_counts = frame.loc[:, columns].isna().sum()
        missing_counts = {str(k): int(v) for k, v in missing_counts.items() if v}
        raise ValueError(f"纵向模型不自动删除或填补缺失记录: {missing_counts}")
    frame[outcome] = _numeric_column(frame[outcome], f"outcome={outcome!r}")
    if frame[outcome].nunique() == 1:
        raise ValueError(f"结果列 {outcome!r} 为常量，无法估计变异或检验效应")

    for covariate in covariates:
        frame[covariate] = _numeric_column(frame[covariate], f"协变量 {covariate!r}")

    factors = [factor_a, factor_b]
    levels = {}
    for factor in factors:
        values = _checked_labels(frame[factor], f"因素 {factor!r}")
        if values.str.strip().eq("").any():
            raise ValueError(f"因素 {factor!r} 含空标签")
        frame[factor] = values.astype("category")
        levels[factor] = [str(value) for value in frame[factor].cat.categories]
        if len(levels[factor]) < 2:
            raise ValueError(f"因素 {factor!r} 至少需要两个水平")

    if subject is not None:
        subjects = _checked_labels(frame[subject], f"subject 列 {subject!r}")
        if subjects.str.strip().eq("").any():
            raise ValueError(f"subject 列 {subject!r} 含空标识")
        frame[subject] = subjects
        subject_count = int(subjects.nunique())
    else:
        subject_count = None

    info = {
        "outcome": outcome,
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
