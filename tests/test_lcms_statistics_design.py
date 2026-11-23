"""step8 mixOmics 统计设计控制测试（阶段三 1-5）。

覆盖（不依赖真实 Rscript；R 同后端 predict 验证由主 Agent 的固定 profile 真机执行）：
- 可配置分析分组映射：保留全部生物样本与原始等级，模型使用分析分组；
- 样本角色：监督模型硬排除 QC/blank，QC 仅在 pca_sample_scope='sample_qc' 时进入 PCA；
- transform/scale/center：center=False 显式拒绝并解释，非法取值拒绝；
- 四成分最终累积 VIP、严格 > 可选、VIP-only 与联合筛选、合法空集且不静默填 0；
- 多分类 Python 回退使用 one-hot，类别重命名/排列不改变本质判别与 VIP；
- n_permutations 默认 0、显式 200 时 R 脚本含同后端 predict 与置换；seed/折/编码审计。
"""

import inspect

import numpy as np
import pandas as pd
import pytest

import src.tools.step8_statistical_analysis as s8


# ===================== helpers =====================

def _write_feature_table(tmp_path, X, sample_names):
    from pathlib import Path

    Path(tmp_path).mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame({
        "feature_id": [f"F{i + 1:03d}" for i in range(X.shape[0])],
        "mz": 100.0 + np.arange(X.shape[0]),
        "rt_med": 5.0 + 0.1 * np.arange(X.shape[0]),
    })
    for j, name in enumerate(sample_names):
        frame[name] = X[:, j]
    frame.to_csv(tmp_path / "feature_table_filtered_imputed.csv", index=False)
    return frame


def _write_metadata(tmp_path, samples, groups, roles=None):
    meta = {"Sample": list(samples), "Group": list(groups)}
    if roles is not None:
        meta["sampletype"] = list(roles)
    pd.DataFrame(meta).to_csv(tmp_path / "metadata.csv", index=False)


def _simple_case(tmp_path, X, groups, roles=None):
    samples = [f"S{i + 1:02d}" for i in range(X.shape[1])]
    _write_feature_table(tmp_path, X, samples)
    _write_metadata(tmp_path, samples, groups, roles)
    return samples


# ===================== 1. 分组映射与角色 =====================

def test_group_mapping_preserves_original_levels_and_analysis_groups(tmp_path):
    X = np.array([
        [10.0, 11.0, 50.0, 51.0, 90.0, 91.0],
        [90.0, 91.0, 10.0, 11.0, 50.0, 51.0],
    ])
    samples = [f"S{i + 1:02d}" for i in range(6)]
    _write_feature_table(tmp_path, X, samples)
    # 原始 5 个等级，其中 DY-1/DY-2 合并为 Group4（对应图 5 的四组）。
    _write_metadata(
        tmp_path, samples,
        ["DY-1", "DY-2", "DY-3", "DY-4", "DY-5", "DY-5"],
    )
    mapping = {
        "DY-1": "Group4", "DY-2": "Group4", "DY-3": "Group2",
        "DY-4": "Group1", "DY-5": "Group3",
    }
    view = s8._prepare_mixomics_data(
        str(tmp_path), str(tmp_path / "metadata.csv"), str(tmp_path / "out"),
        "log2p1", mapping, "sample",
    )
    assert list(view["original_groups"]) == ["DY-1", "DY-2", "DY-3", "DY-4", "DY-5", "DY-5"]
    assert list(view["analysis_groups"]) == ["Group4", "Group4", "Group2", "Group1", "Group3", "Group3"]
    # 全部生物样本保留（不因映射丢样本）。
    assert view["X"].shape[1] == 6
    # 原始等级完整保留在映射文件。
    group_map = pd.read_csv(tmp_path / "out" / "_canonical_inputs"
                            / "statistical_input_group_map.csv")
    assert set(group_map["Group"]) == {"DY-1", "DY-2", "DY-3", "DY-4", "DY-5"}


def test_group_mapping_rejects_unknown_group(tmp_path):
    X = np.ones((2, 4))
    _simple_case(tmp_path, X, ["A", "A", "B", "B"])
    with pytest.raises(ValueError, match="不存在"):
        s8._parse_group_mapping({"NOPE": "X"}, pd.Series(["A", "B"]))


def test_qc_and_blank_are_role_separated(tmp_path):
    X = np.arange(2 * 10, dtype=float).reshape(2, 10) + 1.0
    samples = [f"S{i + 1:02d}" for i in range(10)]
    _write_feature_table(tmp_path, X, samples)
    _write_metadata(
        tmp_path, samples,
        ["A", "A", "A", "B", "B", "B", "QC", "QC", "Blank", "Blank"],
        roles=["sample", "sample", "sample", "sample", "sample", "sample",
               "qc", "qc", "blank", "blank"],
    )
    meta = str(tmp_path / "metadata.csv")

    sample_scope = s8._prepare_mixomics_data(
        str(tmp_path), meta, str(tmp_path / "o1"), "log2p1", None, "sample")
    qc_scope = s8._prepare_mixomics_data(
        str(tmp_path), meta, str(tmp_path / "o2"), "log2p1", None, "sample_qc")

    assert sample_scope["pca_mask"].sum() == 6          # 仅生物样本
    assert "qc" not in list(sample_scope["roles"][sample_scope["pca_mask"]])
    assert qc_scope["pca_mask"].sum() == 8              # 生物 + QC
    assert "blank" not in list(qc_scope["roles"][qc_scope["pca_mask"]])
    # blank 永不进入任何 PCA 范围
    assert not np.any(qc_scope["pca_mask"] & (qc_scope["roles"] == "blank"))


def test_supervised_differential_table_excludes_qc_and_blank(tmp_path):
    rng = np.random.default_rng(3)
    X = rng.lognormal(6.0, 0.2, size=(5, 10))
    X[0, 6:8] += 50.0   # QC/blank 上的巨大人为差异不应影响监督统计
    samples = [f"S{i + 1:02d}" for i in range(10)]
    _write_feature_table(tmp_path, X, samples)
    _write_metadata(
        tmp_path, samples,
        ["A", "A", "A", "B", "B", "B", "QC", "QC", "Blank", "Blank"],
        roles=["sample"] * 6 + ["qc", "qc", "blank", "blank"],
    )
    out = tmp_path / "out"
    out.mkdir()
    pd.DataFrame({"Feature": [f"F{i + 1:03d}" for i in range(5)],
                  "VIP": [2.0] * 5}).to_csv(out / "vip_scores.csv", index=False)
    s8._write_mixomics_differential_table(
        str(tmp_path), str(tmp_path / "metadata.csv"), str(out),
        1.0, 0.05, 0.05, 0.58, True,
    )
    full = pd.read_csv(out / "differential_feature_table.csv")
    assert len(full) == 5
    summary = (out / "statistical_analysis_mixomics_summary.txt").read_text(encoding="utf-8")
    assert "n_samples: 6" in summary
    assert "supervised_scope: Role=='sample' only" in summary


# ===================== 2. 变换/缩放/中心化 =====================

def test_center_false_is_rejected_with_explanation(tmp_path):
    with pytest.raises(ValueError, match="center=False"):
        s8.statistical_analysis_mixomics_impl(
            str(tmp_path), str(tmp_path / "metadata.csv"),
            str(tmp_path / "out"), center=False,
        )


@pytest.mark.parametrize(
    "kwargs, match",
    [
        ({"transform_method": "sqrt"}, "transform_method"),
        ({"pca_sample_scope": "everything"}, "pca_sample_scope"),
        ({"n_permutations": -1}, "n_permutations"),
        ({"cv_folds": 1}, "cv_folds"),
    ],
)
def test_invalid_design_parameters_rejected(tmp_path, kwargs, match):
    with pytest.raises(ValueError, match=match):
        s8.statistical_analysis_mixomics_impl(
            str(tmp_path), str(tmp_path / "metadata.csv"),
            str(tmp_path / "out"), **kwargs,
        )


def test_new_design_defaults_keep_old_cost_and_scope():
    sig = inspect.signature(s8.statistical_analysis_mixomics_impl)
    assert sig.parameters["n_permutations"].default == 0
    assert sig.parameters["pca_sample_scope"].default == "sample"
    assert sig.parameters["group_mapping"].default is None
    assert sig.parameters["vip_strict"].default is False
    assert sig.parameters["center"].default is True
    assert sig.parameters["transform_method"].default == "log2p1"
    assert sig.parameters["ncomp_plsda"].default == 2


# ===================== 3. VIP-only / 联合筛选 / 严格符 / 空集 =====================

def _run_differential(tmp_path, X, groups, vip_values, *,
                      vip_threshold=1.2, vip_strict=False):
    samples = _simple_case(tmp_path, X, groups)
    out = tmp_path / "out"
    out.mkdir()
    pd.DataFrame({
        "Feature": [f"F{i + 1:03d}" for i in range(len(vip_values))],
        "VIP": vip_values,
    }).to_csv(out / "vip_scores.csv", index=False)
    s8._write_mixomics_differential_table(
        str(tmp_path), str(tmp_path / "metadata.csv"), str(out),
        vip_threshold, 0.05, 0.05, 0.58, True,
        vip_strict=vip_strict,
    )
    return out, samples


def test_vip_only_and_joint_selection_are_separate_views(tmp_path):
    X = np.array([
        [100.0, 101.0, 99.0, 10.0, 11.0, 9.0],   # 强差异
        [10.0, 11.0, 9.0, 100.0, 101.0, 99.0],   # 强差异
        [50.0, 51.0, 49.0, 50.0, 51.0, 49.0],    # 无差异
    ])
    groups = ["A", "A", "A", "B", "B", "B"]
    out, _ = _run_differential(tmp_path, X, groups, [2.0, 1.5, 0.5])
    vip_only = pd.read_csv(out / "vip_selected_features.csv", dtype={"feature_id": str})
    assert set(vip_only["feature_id"]) == {"F001", "F002"}
    joint = pd.read_csv(out / "differential_metabolites.csv", dtype={"Feature": str})
    assert set(joint["Feature"]) == {"F001", "F002"}
    summary = (out / "statistical_analysis_mixomics_summary.txt").read_text(encoding="utf-8")
    assert "vip_only_file: vip_selected_features.csv" in summary
    assert "vip_operator: >=" in summary


def test_vip_strict_operator_is_optional(tmp_path):
    X = np.array([
        [100.0, 101.0, 99.0, 10.0, 11.0, 9.0],
        [10.0, 11.0, 9.0, 100.0, 101.0, 99.0],
        [50.0, 51.0, 49.0, 50.0, 51.0, 49.0],
    ])
    groups = ["A", "A", "A", "B", "B", "B"]
    # F001 VIP 恰好等于阈值 1.2。
    out_ge, _ = _run_differential(tmp_path / "ge", X, groups, [1.2, 1.5, 0.5])
    ge = pd.read_csv(out_ge / "vip_selected_features.csv", dtype={"feature_id": str})
    assert "F001" in set(ge["feature_id"])

    out_gt, _ = _run_differential(tmp_path / "gt", X, groups, [1.2, 1.5, 0.5],
                                  vip_strict=True)
    gt = pd.read_csv(out_gt / "vip_selected_features.csv", dtype={"feature_id": str})
    assert "F001" not in set(gt["feature_id"])
    assert "F002" in set(gt["feature_id"])
    summary = (out_gt / "statistical_analysis_mixomics_summary.txt").read_text(encoding="utf-8")
    assert "vip_operator: >" in summary


def test_empty_joint_selection_is_header_only_not_zero_filled(tmp_path):
    X = np.array([
        [100.0, 101.0, 99.0, 10.0, 11.0, 9.0],
        [10.0, 11.0, 9.0, 100.0, 101.0, 99.0],
    ])
    groups = ["A", "A", "A", "B", "B", "B"]
    out, _ = _run_differential(tmp_path, X, groups, [0.5, 0.4], vip_threshold=1.2)
    subset = pd.read_csv(out / "differential_metabolites.csv")
    assert len(subset) == 0
    vip_only = pd.read_csv(out / "vip_selected_features.csv", dtype={"feature_id": str})
    assert len(vip_only) == 0
    full = pd.read_csv(out / "differential_feature_table.csv")
    assert len(full) == 2 and full["pvalue"].notna().all()
    assert (full["vip"] < 1.2).all()          # 没有伪造 0 VIP
    matrix = pd.read_csv(out / "heatmap_differential_matrix.csv", index_col=0)
    assert matrix.empty and len(matrix.columns) == 6


# ===================== 4. 多分类 one-hot 与类别重命名无关 =====================

def _predicted_classes(X, groups, ncomp=2):
    pls, levels, _ = s8._fit_plsda(X, groups, ncomp)
    pred = np.asarray(pls.predict(X.T))
    if pred.ndim == 1:
        pred = pred[:, None]
    idx = np.argmax(pred, axis=1)
    return [str(levels[i]) for i in idx], pls


def test_multiclass_onehot_prediction_invariant_to_class_renaming():
    rng = np.random.default_rng(21)
    X = np.vstack([
        rng.normal(0.0, 0.1, size=12),
        rng.normal(5.0, 0.1, size=12),
        rng.normal(10.0, 0.1, size=12),
    ])
    class_of_sample = np.array([0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2])
    labels_a = np.array(["A", "B", "C"])
    labels_b = np.array(["Z", "X", "Y"])       # 重命名后 np.unique 排序顺序不同
    groups_a = labels_a[class_of_sample]
    groups_b = labels_b[class_of_sample]

    pred_a, pls_a = _predicted_classes(X, groups_a)
    pred_b, pls_b = _predicted_classes(X, groups_b)

    # 还原到类别序号后判别本质一致。
    idx_a = [list(labels_a).index(p) for p in pred_a]
    idx_b = [list(labels_b).index(p) for p in pred_b]
    assert idx_a == idx_b
    # VIP 对指示矩阵列排列不变。
    np.testing.assert_allclose(s8._vip_scores(pls_a), s8._vip_scores(pls_b), atol=1e-10)


def test_multiclass_fit_uses_indicator_matrix_not_ordinal():
    groups = np.array(["A", "A", "B", "B", "C", "C"])
    X = np.arange(18, dtype=float).reshape(3, 6) + 1.0
    _, levels, y = s8._fit_plsda(X, groups, ncomp=2)
    assert list(levels) == ["A", "B", "C"]
    assert y.shape == (6, 3)                    # 多分类 one-hot，而非单列序数
    assert np.array_equal(y.sum(axis=1), np.ones(6))


# ===================== 5. R 同后端验证与置换审计 =====================

def _capture_r_script(monkeypatch, tmp_path, **kwargs):
    captured = {}

    class _Proc:
        returncode = 20
        stdout = ""
        stderr = ""

    def fake_run(script):
        captured["script"] = script
        return _Proc()

    monkeypatch.setattr(s8, "_run_r_proc", fake_run)
    X = np.vstack([
        np.linspace(0, 1, 6),
        np.linspace(1, 0, 6),
        np.linspace(0.5, 0.5, 6),
        np.linspace(0.2, 0.9, 6),
    ])
    _simple_case(tmp_path, X, ["A", "A", "B", "B", "C", "C"])
    s8.statistical_analysis_mixomics_impl(
        str(tmp_path), str(tmp_path / "metadata.csv"), str(tmp_path / "out"),
        **kwargs,
    )
    return captured["script"]


def test_r_script_uses_same_backend_predict_and_four_components(monkeypatch, tmp_path):
    script = _capture_r_script(
        monkeypatch, tmp_path, ncomp_plsda=4, n_permutations=200, ncomp_pca=3,
    )
    assert "predict(model, newdata = newdata)$predict" in script
    assert "pr <- predict_indicators(m, prep$test)" in script
    assert "pr[, , h]" in script
    assert "ncomp_plsda" in script
    assert "n_permutations <- 200" in script
    assert "cv_folds <- 5" in script
    assert "model.matrix(~ Y - 1)" in script          # one-hot Y 编码
    assert "training-fold internal" in script
    assert "simca_equivalence=FALSE" in script
    # 监督块显式使用分析分组、且不把 QC/blank 混入。
    assert "bio_samples" in script


def test_r_script_default_cost_is_zero_permutations(monkeypatch, tmp_path):
    script = _capture_r_script(monkeypatch, tmp_path)
    assert "n_permutations <- 0" in script
    assert "pca_sample_scope" in script
    assert '"sample"' in script
