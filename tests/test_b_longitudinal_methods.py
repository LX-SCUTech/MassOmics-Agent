from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.tools.statistics.longitudinal.mixed_effects import run_mixed_effects
from src.tools.statistics.longitudinal.two_factor_anova import run_two_factor_anova


def _repeated_frame(n_subjects: int = 12) -> pd.DataFrame:
    rows = []
    rng = np.random.default_rng(1204)
    for subject in range(n_subjects):
        treatment = "control" if subject < n_subjects // 2 else "treated"
        subject_offset = rng.normal(0, 0.3)
        for visit in ("baseline", "followup"):
            for condition in ("A", "B"):
                value = (
                    2.0
                    + (treatment == "treated") * 0.7
                    + (visit == "followup") * 0.5
                    + (condition == "B") * 0.2
                    + (treatment == "treated" and visit == "followup") * 0.4
                    + subject_offset
                    + rng.normal(0, 0.15)
                )
                rows.append({
                    "subject": f"s{subject:02d}",
                    "treatment": treatment,
                    "visit": visit,
                    "condition": condition,
                    "age": 20 + subject,
                    "value": value,
                })
    return pd.DataFrame(rows)


def test_two_factor_anova_uses_type_ii_ols_for_independent_rows():
    data = _repeated_frame()
    # Independent mode treats each row as independent by contract; omit subject.
    table, audit = run_two_factor_anova(
        data,
        outcome="value",
        factor_a="treatment",
        factor_b="visit",
        covariates=("age",),
        feature_namespace="fixture",
        contrast_id="treatment_by_visit",
    )

    assert set(table.effect) == {
        "C(Q('treatment'))",
        "C(Q('visit'))",
        "C(Q('treatment')):C(Q('visit'))",
        "Q('age')",
        "Residual",
    }
    assert audit["backend_identity"] == "statsmodels.OLS + type-II ANOVA"
    assert audit["design"] == "independent_observations"
    assert audit["n_observations"] == len(data)
    assert audit["transform_applied"] == "none; input values are used as supplied"


def test_two_factor_anova_repeated_measurement_is_subject_blocked_and_balanced():
    data = _repeated_frame()
    table, audit = run_two_factor_anova(
        data,
        outcome="value",
        factor_a="visit",
        factor_b="condition",
        subject="subject",
        feature_namespace="fixture",
        contrast_id="visit_by_condition",
    )

    assert {"visit", "condition", "visit:condition"} <= set(table.effect)
    assert audit["backend_identity"] == "statsmodels.AnovaRM"
    assert audit["design"] == "balanced_two_within_subject_factors"
    assert audit["n_subjects"] == 12


def test_repeated_anova_rejects_unbalanced_or_duplicate_subject_cells():
    data = _repeated_frame()
    incomplete = data.drop(data.index[0])
    with pytest.raises(ValueError, match="完整且相同"):
        run_two_factor_anova(
            incomplete,
            outcome="value",
            factor_a="visit",
            factor_b="condition",
            subject="subject",
            feature_namespace="fixture",
            contrast_id="unbalanced",
        )

    duplicate = pd.concat([data, data.iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match="恰有一条记录"):
        run_two_factor_anova(
            duplicate,
            outcome="value",
            factor_a="visit",
            factor_b="condition",
            subject="subject",
            feature_namespace="fixture",
            contrast_id="duplicate",
        )


def test_repeated_anova_rejects_covariates_and_missing_values():
    data = _repeated_frame()
    with pytest.raises(ValueError, match="不支持 covariates"):
        run_two_factor_anova(
            data,
            outcome="value",
            factor_a="visit",
            factor_b="condition",
            subject="subject",
            covariates=("age",),
            feature_namespace="fixture",
            contrast_id="covariate_not_supported",
        )

    data.loc[0, "value"] = np.nan
    with pytest.raises(ValueError, match="不自动删除或填补"):
        run_mixed_effects(
            data,
            outcome="value",
            factor_a="treatment",
            factor_b="visit",
            subject="subject",
            feature_namespace="fixture",
            contrast_id="missing_value",
        )


def test_mixed_effects_keeps_subject_random_intercept_and_reports_actual_method():
    table, audit = run_mixed_effects(
        _repeated_frame(),
        outcome="value",
        factor_a="treatment",
        factor_b="visit",
        subject="subject",
        covariates=("age",),
        feature_namespace="fixture",
        contrast_id="treatment_by_visit",
    )

    assert "estimate" in table.columns and "pvalue" in table.columns
    assert audit["backend_identity"] == "statsmodels.MixedLM"
    assert audit["random_effects"] == {"group": "subject", "structure": "random_intercept"}
    assert audit["converged"] is True
    assert audit["n_subjects"] == 12


def test_mixed_effects_rejects_one_observation_per_subject():
    data = pd.DataFrame({
        "subject": [f"s{i:02d}" for i in range(8)],
        "treatment": ["control"] * 4 + ["treated"] * 4,
        "visit": ["baseline", "followup"] * 4,
        "value": np.arange(8, dtype=float),
    })
    with pytest.raises(ValueError, match="至少有两条观测"):
        run_mixed_effects(
            data,
            outcome="value",
            factor_a="treatment",
            factor_b="visit",
            subject="subject",
            feature_namespace="fixture",
            contrast_id="single_observation",
        )
