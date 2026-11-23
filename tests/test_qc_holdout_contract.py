"""T3 QC leave-one-out 留出契约回归。

证明的是“隔离与失效事实”，不是科学优胜：
  - 每个 fold 的 fit 只用其余 QC，heldout 不出现在 fit IDs / predictor 选择 / median；
  - heldout 目标强度扰动不改变任何 fold 的 predictor IDs、fit QC 或状态；
  - 生物样本数值不参与 fit/predict/median；
  - 非有限/非正预测不置 0、不计入有效覆盖；
  - QC 不足时不调用依赖 QC 的拟合，返回 unavailable；
  - baseline 明确为训练 QC 中位数。

实现定位: src/tools/step7_batch_effect_correction.py::evaluate_qc_correction
"""

import numpy as np
import pandas as pd
import pytest


def test_formal_correction_audit_does_not_call_invalid_zero_success():
    from src.tools.step7_batch_effect_correction import _per_feature_correction_audit

    frame = pd.DataFrame({"feature_id": ["lost", "unchanged", "scaled"],
                          "S1": [10., 0., 10.], "S2": [20., 20., 20.]})
    corrected = np.array([[0., 20.], [0., 20.], [5., 10.]])
    audit = _per_feature_correction_audit(frame, ["S1", "S2"], corrected, frame.feature_id,
                                         quantity_requires_positive=True)
    assert audit.correction_status.tolist() == ["invalid_output", "unchanged", "changed"]
    assert audit.positive_input_nonpositive_output.tolist() == [1, 0, 0]

from src.tools.step7_batch_effect_correction import evaluate_qc_correction

_QC = ["q1", "q2", "q3", "q4", "q5"]
_BIOLOGICAL = ["b1", "b2", "b3"]
_COLS = _QC + _BIOLOGICAL
_INJECTION = {"q1": 1, "q2": 3, "q3": 5, "q4": 7, "q5": 9, "b1": 2, "b2": 4, "b3": 6}


def _fixture(seed=1):
    rng = np.random.default_rng(seed)
    base = np.array([100., 120., 140., 160., 180., 110., 130., 150.])
    matrix = np.zeros((6, len(_COLS)))
    matrix[0] = base
    for i in range(1, 5):
        matrix[i] = matrix[0] * (1.0 + 0.05 * i) + rng.normal(0, 0.5, len(_COLS))
    matrix[5] = rng.lognormal(4.0, 0.2, len(_COLS))
    matrix = np.maximum(matrix, 1.0)
    frame = pd.DataFrame({
        "feature_id": [f"F{i+1}" for i in range(6)],
        "mz": [100.0 + i for i in range(6)],
        "rt_med": [1.0 + i for i in range(6)],
    })
    for j, col in enumerate(_COLS):
        frame[col] = matrix[:, j]
    samples = [
        {"sample": c, "is_qc": c in _QC, "injection": _INJECTION[c],
         "batch": None, "group": None, "annotated": True}
        for c in _COLS
    ]
    return frame, samples


def _evaluate(frame, samples, **kwargs):
    return evaluate_qc_correction(frame, _COLS, samples, predictor_count=3, **kwargs)


def test_every_fold_excludes_heldout_from_fit():
    frame, samples = _fixture()
    result = _evaluate(frame, samples)
    assert result["status"] == "limited"
    assert len(result["folds"]) == len(_QC)
    for fold in result["folds"]:
        assert fold["heldout_qc"] not in fold["fit_qc_ids"]
        assert set(fold["fit_qc_ids"]) == set(_QC) - {fold["heldout_qc"]}
    for record in result["records"]:
        assert record["fold"] not in record["fit_qc_ids"]
        assert set(record["fit_qc_ids"]) == set(_QC) - {record["fold"]}


def test_target_peak_never_used_as_its_own_predictor():
    frame, samples = _fixture()
    result = _evaluate(frame, samples)
    for record in result["records"]:
        assert record["feature_id"] not in record["predictor_ids"]


def test_heldout_perturbation_does_not_change_fit_or_predictors():
    frame, samples = _fixture()
    baseline = _evaluate(frame, samples)
    perturbed = frame.copy()
    mask = perturbed["feature_id"] == "F1"
    perturbed.loc[mask, "q3"] = perturbed.loc[mask, "q3"].iloc[0] * 25.0
    changed = _evaluate(perturbed, samples)

    def fingerprint(result, fold):
        return {
            (r["fold"], r["feature_id"]): (
                tuple(r["predictor_ids"]), tuple(r["fit_qc_ids"]), r["status"]
            )
            for r in result["records"] if r["fold"] == fold
        }

    # 改动 heldout QC 目标强度：该 fold 的 predictor IDs / fit QC / 状态不变。
    assert fingerprint(baseline, "q3") == fingerprint(changed, "q3")

    def record(result, fold, feature_id):
        return next(r for r in result["records"]
                    if r["fold"] == fold and r["feature_id"] == feature_id)

    base_record = record(baseline, "q3", "F1")
    changed_record = record(changed, "q3", "F1")
    assert base_record["predicted"] == pytest.approx(changed_record["predicted"])
    assert base_record["residual"] != pytest.approx(changed_record["residual"])


def test_missing_heldout_predictor_keeps_predictor_ids_and_fit(monkeypatch):
    """heldout predictor 缺测 → 用训练中位数占位，predictor 集合/scaler/fit 输入不变。

    旧实现用 heldout 可用性过滤 predictor（``np.isfinite(X[pi, held])``）：heldout 峰缺测会
    静默把该峰移出 predictor 组合，改变拟合维度并把 heldout 可用性泄漏进训练（已确认缺陷）。
    本测试锁定“predictor 是否可用只看训练 QC”的修正契约。
    """
    from sklearn.preprocessing import StandardScaler

    frame, samples = _fixture()
    fold = "q3"

    captured = []
    original_fit = StandardScaler.fit

    def recording_fit(self, X, y=None, **kwargs):
        values = np.asarray(X, dtype=float)
        captured.append(values.copy())
        assert np.isfinite(values).all(), "scaler 输入含 NaN/Inf：heldout 缺测污染了拟合"
        return original_fit(self, X, y, **kwargs)

    monkeypatch.setattr(StandardScaler, "fit", recording_fit)

    baseline = _evaluate(frame, samples)

    # 找一个在 fold=q3 被选中的 predictor 峰；把该峰在 heldout QC 的值置为缺失。
    victim = next(
        (pid for r in baseline["records"]
         if r["fold"] == fold and r["predictor_ids"] for pid in r["predictor_ids"]),
        None,
    )
    assert victim is not None, "fixture 应在 fold=q3 产生至少一个 predictor"

    perturbed = frame.copy()
    perturbed.loc[perturbed["feature_id"] == victim, fold] = np.nan
    captured.clear()
    changed = _evaluate(perturbed, samples)

    def fingerprint(result):
        # victim 自身作为 heldout 目标时缺测本就应改变状态；这里只比较 predictor/fit 侧事实。
        return {
            (r["fold"], r["feature_id"]): (
                tuple(r["predictor_ids"]), tuple(r["fit_qc_ids"]), r["status"],
                r["baseline_residual"], r["n_fit_qc"],
            )
            for r in result["records"]
            if r["fold"] == fold and r["feature_id"] != victim
        }

    # heldout predictor 缺测不改变其余记录的 predictor ID / fit QC / 状态 / 训练 baseline。
    assert fingerprint(baseline) == fingerprint(changed)

    # 缺测 predictor 仍保留在目标峰的 predictor 组合中（不再被 heldout 可用性剔除）。
    target_record = next(
        r for r in baseline["records"] if r["fold"] == fold and victim in r["predictor_ids"]
    )
    changed_target = next(
        r for r in changed["records"]
        if r["fold"] == fold and r["feature_id"] == target_record["feature_id"]
    )
    assert victim in changed_target["predictor_ids"]
    assert changed_target["predictor_ids"] == target_record["predictor_ids"]

    # 仍有拟合发生，且每次 scaler 输入都是有限的训练值。
    assert captured, "heldout predictor 缺测不应跳过全部拟合"
    assert all(np.isfinite(values).all() for values in captured)


def test_two_training_qc_reports_insufficient_not_nan():
    """每 fold 训练 QC < 3：状态如实记录，残差/整体统计为 None（JSON null），不写 NaN。"""
    frame, samples = _fixture()
    result = evaluate_qc_correction(
        frame, _COLS, samples, qc_samples=["q1", "q2", "q3"], predictor_count=3
    )
    assert result["status"] == "unavailable"
    assert result["n_qc"] == 3
    assert {r["status"] for r in result["records"]} == {"insufficient_training_qc"}
    for record in result["records"]:
        assert record["n_fit_qc"] == 2
        assert record["residual"] is None
        assert record["baseline_residual"] is None
    assert result["overall"]["n_evaluated"] == 0
    assert result["overall"]["valid_coverage"] == 0.0
    assert result["overall"]["median_abs_residual_baseline"] is None
    assert result["overall"]["median_abs_residual_correction"] is None


def test_biological_samples_do_not_enter_fit_or_median():
    frame, samples = _fixture()
    baseline = _evaluate(frame, samples)
    perturbed = frame.copy()
    for col in _BIOLOGICAL:
        perturbed[col] = perturbed[col] * 1e6
    changed = _evaluate(perturbed, samples)
    assert baseline["records"] == changed["records"]


def test_baseline_uses_training_qc_median_only():
    frame, samples = _fixture()
    result = _evaluate(frame, samples)
    by_feature = frame.set_index("feature_id")
    evaluated = [r for r in result["records"] if r["status"] == "evaluated"]
    assert evaluated
    for record in evaluated:
        train = [q for q in _QC if q != record["fold"]]
        values = by_feature.loc[record["feature_id"], train].to_numpy(dtype=float)
        values = values[values > 0]
        assert record["baseline_prediction"] == pytest.approx(float(np.median(values)))


def test_nonpositive_prediction_is_failure_not_zero(monkeypatch):
    from sklearn.svm import SVR

    frame, samples = _fixture()
    monkeypatch.setattr(SVR, "predict", lambda self, X: np.full(len(X), -1e6))
    result = _evaluate(frame, samples)
    assert result["status"] == "unavailable"
    assert all(r["status"] == "nonpositive_or_nonfinite_prediction" for r in result["records"])
    assert all(r["residual"] is None for r in result["records"])
    assert result["overall"]["n_evaluated"] == 0
    assert result["overall"]["valid_coverage"] == 0.0


def test_missing_heldout_is_recorded_not_imputed():
    frame, samples = _fixture()
    frame = frame.copy()
    frame.loc[frame["feature_id"] == "F1", "q3"] = np.nan
    result = _evaluate(frame, samples)
    record = next(r for r in result["records"] if r["fold"] == "q3" and r["feature_id"] == "F1")
    assert record["status"] == "heldout_not_observed_positive"
    assert record["residual"] is None


def test_single_qc_returns_unavailable_without_fitting(monkeypatch):
    from sklearn.svm import SVR

    frame, samples = _fixture()

    def must_not_fit(self, *args, **kwargs):
        raise AssertionError("依赖 QC 的拟合不应在 QC 不足时被调用")

    monkeypatch.setattr(SVR, "fit", must_not_fit)
    result = evaluate_qc_correction(frame, _COLS, samples, qc_samples=["q1"], predictor_count=3)
    assert result["status"] == "unavailable"
    assert result["n_qc"] == 1
    assert "fewer than two QC" in result["reason"]


def test_detected_basis_requires_states_and_marks_gapfilled_heldout():
    frame, samples = _fixture()
    with pytest.raises(RuntimeError, match="states"):
        evaluate_qc_correction(frame, _COLS, samples, qc_measurement_basis="detected")
    states = pd.DataFrame("detected", index=frame["feature_id"], columns=_COLS)
    states.loc["F1", "q3"] = "gap_filled"
    result = _evaluate(frame, samples, states=states, qc_measurement_basis="detected")
    record = next(r for r in result["records"] if r["fold"] == "q3" and r["feature_id"] == "F1")
    assert record["status"] == "heldout_not_observed_positive"


def test_extrapolated_qc_is_flagged():
    frame, samples = _fixture()
    # q1 进样序 1 是训练 QC 的最小值；把它留出时训练范围 [3,9]，不构成外推。
    # q5 进样序 9 留出时训练范围 [1,7]，同样在界内；人为把 q5 序改成 99 制造外推。
    samples = [dict(s) for s in samples]
    for s in samples:
        if s["sample"] == "q5":
            s["injection"] = 99
    result = _evaluate(frame, samples)
    fold = next(f for f in result["folds"] if f["heldout_qc"] == "q5")
    assert fold["extrapolation"] is True
    # q3 的进样序 5 落在训练 QC 范围 [1, 99] 内，不算外推。
    other = next(f for f in result["folds"] if f["heldout_qc"] == "q3")
    assert other["extrapolation"] is False
