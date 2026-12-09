"""P05 03 方法入口：supervised / differential / visualization。

覆盖（全部为纯 Python、确定性）：

- supervised：两个 adapter 的方法身份、参数原样转发、OPLS 拒绝虚构折内验证、
  缺 R 证据时不声明成功（替身后端，不证明 R 数值）。
- differential：与 scipy 稳定实现及既有 step8 计算对拍；两组方向；FDR 开关；
  阈值；全量背景保留；未检验特征；显式契约缺失时失败；VIP 规则缺 VIP 时失败。
- visualization：既有火山渲染器收到的坐标/颜色/参考线就是原始值；热图 PNG 由
  精确已知矩阵生成，并核对像素与轴方向。

R 后端真实数值执行由 P13 测试代理实测；此处的替身证据记为 stub。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.measurement_provenance import write_feature_views  # noqa: E402
from src.tools import step8_statistical_analysis as s8  # noqa: E402
from src.tools.statistics.differential import feature_selection as fs  # noqa: E402
from src.tools.statistics.supervised import opls_da, pls_da  # noqa: E402
from src.tools.statistics.visualization import plots as viz  # noqa: E402


# --------------------------------------------------------------------------- helpers


def _write_backend_evidence(output_dir: Path, *, exit_code: int = 0, version: str = "1.38.0"):
    (output_dir / "ropls_runtime_info.txt").write_text(
        f"backend=R/ropls\nropls_version={version}\n", encoding="utf-8")
    (output_dir / "ropls_plsda.log").write_text(
        f"$ Rscript script.R\n# exit_code={exit_code}\n", encoding="utf-8")


def _feature_input(tmp_path: Path, values: np.ndarray, groups, roles=None,
                   feature_ids=None, mz=None, rt=None) -> tuple[str, str, list[str]]:
    n_feat = values.shape[0]
    feature_ids = feature_ids or [f"F{i:03d}" for i in range(n_feat)]
    samples = [f"S{i:02d}" for i in range(values.shape[1])]
    frame = pd.DataFrame({"feature_id": feature_ids,
                          "mz": mz if mz is not None else np.arange(n_feat) + 100.0,
                          "rt_med": rt if rt is not None else np.arange(n_feat) + 10.0})
    for index, sample in enumerate(samples):
        frame[sample] = values[:, index]
    table_path = tmp_path / "feature_table_filtered_imputed.csv"
    frame.to_csv(table_path, index=False)
    metadata = pd.DataFrame({
        "Sample": samples, "Group": groups,
        "Role": roles if roles is not None else ["sample"] * len(samples)})
    metadata_path = tmp_path / "metadata.csv"
    metadata.to_csv(metadata_path, index=False)
    return str(table_path), str(metadata_path), samples


def _selection(**overrides):
    kwargs = dict(
        contrast_id="B_vs_A", contrast="A vs B", fc_definition="log2_mean_ratio",
        fdr_method="benjamini_hochberg", test_method="welch_t", use_fdr=True,
        use_fc_threshold=True, pvalue_threshold=0.05, padj_threshold=0.05,
        log2fc_threshold=0.58, intensity_scale="linear peak area")
    kwargs.update(overrides)
    return kwargs


def _two_group_values(tmp_path):
    """F0: B 组上调且差异显著; F1: A 组上调; F2: 无差异; F3: 差值显著但倍数小。"""
    base = np.array([
        [[10., 11., 12., 9., 10.5, 11.5], [40., 44., 38., 42., 45., 39.]],
        [[40., 44., 38., 42., 45., 39.], [10., 11., 12., 9., 10.5, 11.5]],
        [[20., 22., 19., 21., 23., 20.], [20.5, 21., 19.5, 22., 21., 20.]],
        [[1.0, 1.01, 0.99, 1.0, 1.02, 0.98], [1.2, 1.21, 1.19, 1.2, 1.22, 1.18]],
    ])
    values = np.concatenate((base[:, 0, :], base[:, 1, :]), axis=1)
    groups = ["A"] * 6 + ["B"] * 6
    return values, groups


# ---------------------------------------------------------------- supervised: adapters


@pytest.mark.parametrize('method', ['plsda', 'oplsda'])
def test_supervised_contrast_is_audited_without_reaching_numeric_backend(tmp_path, monkeypatch, method):
    _, metadata, _ = _supervised_inputs(tmp_path)
    output = tmp_path / method
    captured = {}

    def backend(**kwargs):
        captured.update(kwargs)
        _write_backend_evidence(Path(kwargs['output_dir']))
        return {'backend': 'R/ropls'}

    if method == 'plsda':
        monkeypatch.setattr('src.tools.ropls_plsda.run_ropls_plsda', backend)
        run = pls_da.run_pls_da
        parameters = {}
    else:
        monkeypatch.setattr(s8, 'statistical_analysis_simca_impl', backend)
        run = opls_da.run_opls_da
        parameters = {'use_fc_threshold': False}
    run(str(tmp_path), str(output), metadata, contrast_id='A_vs_B', **parameters)
    audit = json.loads((output / 'statistics_supervised_adapter.json').read_text())
    assert audit['status'] == 'ok' and audit['contrast_id'] == 'A_vs_B'
    assert 'contrast_id' not in captured


def test_supervised_identities_name_existing_implementations_only():
    assert pls_da.BACKEND_IDENTITY == opls_da.BACKEND_IDENTITY == "R/ropls"
    assert "PLS2" in pls_da.METHOD_IDENTITY and pls_da.METHOD_IDENTITY.startswith("PLS-DA")
    assert opls_da.METHOD_IDENTITY.startswith("OPLS-DA")
    assert pls_da.EXISTING_IMPLEMENTATION == "src.tools.ropls_plsda.run_ropls_plsda"
    assert opls_da.EXISTING_IMPLEMENTATION.endswith("statistical_analysis_simca_impl")
    for module in (pls_da, opls_da):
        source = Path(module.__file__).read_text(encoding="utf-8")
        for forbidden in ("PLSRegression", "np.linalg", "ttest_ind", "f_oneway", "_bh_fdr"):
            assert forbidden not in source
    assert opls_da.SUPPORTED_VALIDATION_SCOPES == ("fixed_matrix",)


def _supervised_inputs(tmp_path):
    rng = np.random.default_rng(2024)
    values = rng.lognormal(5, 0.4, (6, 12))
    values[0, 6:] *= 3.0
    return _feature_input(tmp_path, values, ["A"] * 6 + ["B"] * 6)


def test_pls_da_forwards_parameters_unchanged(tmp_path, monkeypatch):
    _, metadata, _ = _supervised_inputs(tmp_path)
    captured = {}

    def fake_run_ropls_plsda(**kwargs):
        _write_backend_evidence(Path(kwargs["output_dir"]))
        captured.update(kwargs)
        return {"status": "ok", "backend": "R/ropls", "counts": {"n_features": 6}}

    monkeypatch.setattr("src.tools.ropls_plsda.run_ropls_plsda", fake_run_ropls_plsda)
    output = tmp_path / "pls"
    result = pls_da.run_pls_da(str(tmp_path), str(output), metadata, pred_components=2,
                               n_permutations=7, validation_scope="fold_preprocessing",
                               component_selection="cv", max_components=3, seed=11)
    assert captured["metadata_csv"] == metadata
    assert captured["pred_components"] == 2 and captured["n_permutations"] == 7
    assert captured["validation_scope"] == "fold_preprocessing"
    assert captured["component_selection"] == "cv" and captured["max_components"] == 3
    assert captured["seed"] == 11
    audit = json.loads((output / "statistics_supervised_adapter.json").read_text())
    assert audit["status"] == "ok"
    assert audit["method"] == "plsda" and audit["backend_identity"] == "R/ropls"
    assert audit["validation_scope"] == "fold_preprocessing"
    assert audit["adapter_computes_statistics"] is False
    assert audit["evidence"]["ropls_version"] == "1.38.0"
    assert result["adapter_audit"].endswith("statistics_supervised_adapter.json")


@pytest.mark.parametrize("unknown", ["fdr_typo", "model_type", "comparison_groups"])
def test_pls_da_rejects_unknown_parameters_before_backend(tmp_path, monkeypatch, unknown):
    _, metadata, _ = _supervised_inputs(tmp_path)
    monkeypatch.setattr("src.tools.ropls_plsda.run_ropls_plsda",
                        lambda **_: pytest.fail("backend must not run"))
    output = tmp_path / "pls"
    with pytest.raises(ValueError, match="unknown PLS-DA parameters"):
        pls_da.run_pls_da(str(tmp_path), str(output), metadata,
                          **{unknown: {"fdr_typo": True, "model_type": "oplsda", "comparison_groups": ["A", "B"]}[unknown]})
    audit = json.loads((output / "statistics_supervised_adapter.json").read_text())
    assert audit["status"] == "rejected" and unknown in audit["rejection_reason"]


def test_missing_backend_evidence_is_unverified_not_success(tmp_path, monkeypatch):
    _, metadata, _ = _supervised_inputs(tmp_path)
    monkeypatch.setattr("src.tools.ropls_plsda.run_ropls_plsda",
                        lambda **_: {"status": "ok", "backend": "R/ropls"})
    output = tmp_path / "pls"
    with pytest.raises(RuntimeError, match="cannot confirm"):
        pls_da.run_pls_da(str(tmp_path), str(output), metadata)
    audit = json.loads((output / "statistics_supervised_adapter.json").read_text())
    assert audit["status"] == "unverified" and audit["evidence"]["status"] == "unverified"


@pytest.mark.parametrize("backend", ["Python/OPLS approximation", "R/mixOmics"])
def test_backend_identity_mismatch_is_rejected(tmp_path, monkeypatch, backend):
    _, metadata, _ = _supervised_inputs(tmp_path)

    def fake(**kwargs):
        _write_backend_evidence(Path(kwargs["output_dir"]))
        return {"status": "ok", "backend": backend}

    monkeypatch.setattr("src.tools.ropls_plsda.run_ropls_plsda", fake)
    output = tmp_path / "pls"
    with pytest.raises(RuntimeError, match="identity"):
        pls_da.run_pls_da(str(tmp_path), str(output), metadata)
    assert json.loads((output / "statistics_supervised_adapter.json").read_text())[
        "status"] == "unverified"


def test_failed_r_run_is_audited_and_reraised(tmp_path, monkeypatch):
    _, metadata, _ = _supervised_inputs(tmp_path)

    def failing(**kwargs):
        _write_backend_evidence(Path(kwargs["output_dir"]), exit_code=1)
        raise RuntimeError("ropls R script failed (exit=1)")

    monkeypatch.setattr("src.tools.ropls_plsda.run_ropls_plsda", failing)
    output = tmp_path / "pls"
    with pytest.raises(RuntimeError, match="exit=1"):
        pls_da.run_pls_da(str(tmp_path), str(output), metadata)
    audit = json.loads((output / "statistics_supervised_adapter.json").read_text())
    assert audit["status"] == "backend_error"
    assert audit["evidence"]["r_exit_code"] == 1


def test_pls_da_runs_real_input_validation_before_the_backend(tmp_path):
    """No monkeypatch of the backend: the real run_ropls_plsda validates inputs first."""
    _, metadata, _ = _feature_input(tmp_path, np.ones((3, 4)), ["A", "A", "B", "B"])
    output = tmp_path / "pls"
    with pytest.raises(ValueError, match="零方差"):
        pls_da.run_pls_da(str(tmp_path), str(output), metadata)
    audit = json.loads((output / "statistics_supervised_adapter.json").read_text())
    assert audit["status"] == "backend_error"
    assert "零方差" in audit["backend_error"]
    assert audit["evidence"]["status"] == "unverified"


def test_pls_da_passes_missing_backend_dependency_through(tmp_path, monkeypatch):
    _, metadata, _ = _supervised_inputs(tmp_path)

    def missing(**kwargs):
        raise RuntimeError("ropls 后端不可用：未找到 Rscript")

    monkeypatch.setattr("src.tools.ropls_plsda.run_ropls_plsda", missing)
    output = tmp_path / "pls"
    with pytest.raises(RuntimeError, match="Rscript"):
        pls_da.run_pls_da(str(tmp_path), str(output), metadata)
    audit = json.loads((output / "statistics_supervised_adapter.json").read_text())
    assert audit["status"] == "backend_error" and audit["evidence"]["status"] == "unverified"


def test_opls_runs_through_simca_entry_with_opls_identity(tmp_path, monkeypatch):
    _, metadata, _ = _supervised_inputs(tmp_path)
    captured = {}

    def fake_simca(**kwargs):
        _write_backend_evidence(Path(kwargs["output_dir"]))
        captured.update(kwargs)
        return {"status": "ok", "backend": "R/ropls", "commercial_software": False}

    monkeypatch.setattr("src.tools.step8_statistical_analysis.statistical_analysis_simca_impl",
                        fake_simca)
    output = tmp_path / "opls"
    result = opls_da.run_opls_da(str(tmp_path), str(output), metadata,
                                 ortho_components=2, use_fc_threshold=False,
                                 comparison_groups=["A", "B"])
    assert captured["model_type"] == "oplsda"
    assert captured["comparison_groups"] == ["A", "B"]
    assert captured["validation_scope"] == "fixed_matrix"
    assert captured["component_selection"] == "fixed"
    assert captured["allow_python_fallback"] is False
    assert captured["ortho_components"] == 2 and captured["use_fc_threshold"] is False
    audit = json.loads((output / "statistics_supervised_adapter.json").read_text())
    assert audit["method"] == "oplsda" and audit["status"] == "ok"
    assert audit["comparison_groups"] == ["A", "B"]
    assert result["backend"] == "R/ropls"


@pytest.mark.parametrize("request_kwargs,match", [
    ({"validation_scope": "fold_preprocessing"}, "does not implement fold-internal validation"),
    ({"component_selection": "cv"}, "requires PLS-DA"),
    ({"preprocessing_config": {"scale_method": "autoscale"}}, "fold-local preprocessing"),
    ({"allow_python_fallback": True}, "never accepts the Python approximation"),
    ({"model_type": "plsda"}, "unknown OPLS-DA parameters"),
    ({"use_fc_threshold": None}, "use_fc_threshold"),
    ({"random_new_flag": 1}, "unknown OPLS-DA parameters"),
])
def test_opls_never_fakes_validation_capabilities(tmp_path, monkeypatch, request_kwargs, match):
    _, metadata, _ = _supervised_inputs(tmp_path)
    monkeypatch.setattr("src.tools.step8_statistical_analysis.statistical_analysis_simca_impl",
                        lambda **_: pytest.fail("backend must not run"))
    output = tmp_path / "opls"
    with pytest.raises(ValueError, match=match):
        opls_da.run_opls_da(str(tmp_path), str(output), metadata, **request_kwargs)
    audit = json.loads((output / "statistics_supervised_adapter.json").read_text())
    assert audit["status"] == "rejected"
    assert audit["validation_scope"] in {"fixed_matrix", "fold_preprocessing"}


# ---------------------------------------------------------------- differential selection


def test_selection_matches_scipy_oracle_with_explicit_direction(tmp_path):
    values, groups = _two_group_values(tmp_path)
    _, metadata, samples = _feature_input(tmp_path, values, groups)
    output = tmp_path / "diff"
    audit = fs.select_differential_features(str(tmp_path), str(output),
                                            metadata_csv=metadata, **_selection())
    table = pd.read_csv(output / fs.STATISTICS_FILE, dtype={"feature_id": str})
    assert len(table) == values.shape[0]  # full background kept
    assert set(table["feature_id"]) == {f"F{i:03d}" for i in range(values.shape[0])}
    transformed = np.log2(values + 1.0)
    expected_p = [stats.ttest_ind(row[6:], row[:6], equal_var=False).pvalue for row in transformed]
    np.testing.assert_allclose(table["pvalue"].to_numpy(), expected_p, rtol=1e-12)
    expected_fc = np.log2(values[:, 6:].mean(1) / values[:, :6].mean(1))
    np.testing.assert_allclose(table["fc"].to_numpy(), expected_fc, rtol=1e-12)
    # direction: levels sorted -> "B minus A"; F000 is up in B, F001 is up in A.
    by_id = table.set_index("feature_id")
    assert by_id.loc["F000", "fc"] > 0 and by_id.loc["F001", "fc"] < 0
    assert audit["effect_direction"] == "B minus A"
    assert audit["comparison_groups"] == ["A", "B"]
    assert audit["comparison_samples"] == samples
    selected = pd.read_csv(output / fs.SELECTED_FILE, dtype={"feature_id": str})
    up = pd.read_csv(output / fs.UP_FILE, dtype={"feature_id": str})
    down = pd.read_csv(output / fs.DOWN_FILE, dtype={"feature_id": str})
    assert set(down["feature_id"]) == {"F001"} and "F001" not in set(up["feature_id"])
    assert "F000" in set(up["feature_id"])
    assert set(up["feature_id"]) | set(down["feature_id"]) == set(selected["feature_id"])
    # F003: strongly different but a small fold change, so the FC rule excludes it.
    assert by_id.loc["F003", "pvalue"] < 0.05 and not by_id.loc["F003", "selected"]
    assert by_id.loc["F002", "selection_status"] == "not_significant"


def test_selection_padj_matches_benjamini_hochberg_oracle(tmp_path):
    values, groups = _two_group_values(tmp_path)
    _, metadata, _ = _feature_input(tmp_path, values, groups)
    output = tmp_path / "diff"
    fs.select_differential_features(str(tmp_path), str(output), metadata_csv=metadata,
                                    **_selection())
    table = pd.read_csv(output / fs.STATISTICS_FILE)
    expected = s8._bh_fdr(table["pvalue"].to_numpy())
    np.testing.assert_allclose(table["padj"].to_numpy(), expected, rtol=1e-12, equal_nan=True)
    # Independent reference: R p.adjust(method="fdr") semantics on the same p-values.
    p = np.sort(table["pvalue"].to_numpy())
    m = len(p)
    q = np.minimum.accumulate((p * m / np.arange(1, m + 1))[::-1])[::-1]
    assert np.allclose(np.sort(table["padj"].to_numpy()), np.minimum(q, 1.0))


def test_fdr_off_uses_raw_p_only(tmp_path):
    values, groups = _two_group_values(tmp_path)
    _, metadata, _ = _feature_input(tmp_path, values, groups)
    output = tmp_path / "diff"
    with pytest.raises(ValueError, match="use_fdr and fdr_method disagree"):
        fs.select_differential_features(
            str(tmp_path), str(output), metadata_csv=metadata,
            **_selection(use_fdr=False))
    audit = fs.select_differential_features(
        str(tmp_path), str(output), metadata_csv=metadata,
        **_selection(use_fdr=False, fdr_method="none", padj_threshold=1.0))
    table = pd.read_csv(output / fs.STATISTICS_FILE)
    assert table["padj"].isna().all()
    assert audit["fdr_method"] == "none"
    expected = (table["pvalue"] < 0.05) & (np.abs(table["fc"]) >= 0.58)
    assert (table["significant"].to_numpy() == expected.to_numpy()).all()


def test_strict_padj_threshold_can_give_legal_zero_hits_with_background(tmp_path):
    values, groups = _two_group_values(tmp_path)
    _, metadata, _ = _feature_input(tmp_path, values, groups)
    output = tmp_path / "diff"
    audit = fs.select_differential_features(
        str(tmp_path), str(output), metadata_csv=metadata,
        **_selection(padj_threshold=1e-12))
    selected = pd.read_csv(output / fs.SELECTED_FILE)
    background = pd.read_csv(output / fs.STATISTICS_FILE)
    assert selected.empty and len(background) == values.shape[0]
    assert audit["n_selected"] == 0 and audit["all_features_retained_in_background"] is True
    assert (output / fs.UP_FILE).is_file() and (output / fs.DOWN_FILE).is_file()


def test_non_finite_measurements_are_rejected_not_silently_dropped(tmp_path):
    # A blank/invalid measurement must not silently become a zero hit or a "not significant" row.
    values = np.array([[10., 11., 12., 9., 10.5, 11.5, 40., 44., 38., 42., 45., 39.],
                       [np.nan, 1., 1., 1., 1., 1., 1., 1., 1., 1., 1., 1.]])
    groups = ["A"] * 6 + ["B"] * 6
    _, metadata, _ = _feature_input(tmp_path, values, groups)
    with pytest.raises(ValueError, match="missing/non-finite"):
        fs.select_differential_features(str(tmp_path), str(tmp_path / "diff"),
                                        metadata_csv=metadata, **_selection())


def test_untestable_is_not_not_significant():
    table = pd.DataFrame({"feature_id": ["a", "b", "c"],
                          "pvalue": [0.001, np.nan, 0.5]})
    status = fs.selection_status(table["pvalue"].to_numpy(),
                                 np.array([True, False, False]))
    assert status.tolist() == ["significant", "untestable", "not_significant"]
    audit = fs.summarize_selection(table["feature_id"].tolist(), status, selected=[True, False, False])
    assert audit["untestable_feature_ids"] == ["b"]
    assert audit["n_untestable"] == 1 and audit["n_not_significant"] == 1


def test_contrast_must_name_the_compared_levels(tmp_path):
    values, groups = _two_group_values(tmp_path)
    _, metadata, _ = _feature_input(tmp_path, values, groups)
    with pytest.raises(ValueError, match="must name both compared levels"):
        fs.select_differential_features(str(tmp_path), str(tmp_path / "diff"),
                                        metadata_csv=metadata,
                                        **_selection(contrast="other comparison"))


@pytest.mark.parametrize("overrides,match", [
    ({"contrast_id": "  "}, "contrast_id"),
    ({"contrast_id": None}, "contrast_id"),
    ({"use_fdr": False}, "use_fdr and fdr_method disagree"),
    ({"padj_threshold": 0.0}, "padj_threshold"),
    ({"fc_definition": "ratio"}, "fc_definition"),
    ({"fdr_method": "bonferroni"}, "fdr_method"),
    ({"contrast": ""}, "contrast"),
    ({"test_method": "legacy"}, "test_method"),
    ({"use_fc_threshold": None}, "use_fc_threshold"),
    ({"pvalue_threshold": None}, "pvalue_threshold"),
    ({"log2fc_threshold": -1.0}, "log2fc_threshold"),
    ({"selection_rule": "top_n"}, "selection_rule"),
])
def test_missing_explicit_contract_fails(tmp_path, overrides, match):
    values, groups = _two_group_values(tmp_path)
    _, metadata, _ = _feature_input(tmp_path, values, groups)
    with pytest.raises(ValueError, match=match):
        fs.select_differential_features(str(tmp_path), str(tmp_path / "diff"),
                                        metadata_csv=metadata, **_selection(**overrides))


def test_log2_mean_ratio_requires_linear_source(tmp_path):
    values, groups = _two_group_values(tmp_path)
    _, metadata, _ = _feature_input(tmp_path, values, groups)
    with pytest.raises(ValueError, match="linear intensity source"):
        fs.select_differential_features(str(tmp_path), str(tmp_path / "diff"),
                                        metadata_csv=metadata,
                                        **_selection(intensity_scale="log2(x+1) values"))


def test_difference_definition_must_declare_transform_scale(tmp_path):
    values, groups = _two_group_values(tmp_path)
    _, metadata, _ = _feature_input(tmp_path, values, groups)
    with pytest.raises(ValueError, match="declare the transform scale"):
        fs.select_differential_features(
            str(tmp_path), str(tmp_path / "diff"), metadata_csv=metadata,
            **_selection(fc_definition="difference_of_transformed_means",
                         intensity_scale="log2 values"))
    audit = fs.select_differential_features(
        str(tmp_path), str(tmp_path / "diff2"), metadata_csv=metadata,
        **_selection(fc_definition="difference_of_transformed_means",
                     contrast="A vs B on the log2p1 transformed scale",
                     intensity_scale="log2 transformed values"))
    table = pd.read_csv(tmp_path / "diff2" / fs.STATISTICS_FILE)
    transformed = np.log2(values + 1.0)
    np.testing.assert_allclose(table["fc"].to_numpy(),
                               transformed[:, 6:].mean(1) - transformed[:, :6].mean(1))
    assert audit["fc_definition"] == "difference_of_transformed_means"


def test_qc_samples_never_enter_and_three_groups_require_anova(tmp_path):
    values, groups = _two_group_values(tmp_path)
    roles = ["sample"] * 12 + ["qc"] * 2
    polluted = np.hstack([values, values[:, :2] * 100])
    _, metadata, _ = _feature_input(tmp_path, polluted, groups + ["QC", "QC"], roles=roles)
    output = tmp_path / "diff"
    audit = fs.select_differential_features(str(tmp_path), str(output),
                                            metadata_csv=metadata, **_selection())
    assert audit["comparison_samples"] == [f"S{i:02d}" for i in range(12)]
    assert audit["comparison_group_sizes"] == {"A": 6, "B": 6}
    assert audit["n_zero_cells_in_used_samples"] == 0
    table = pd.read_csv(output / fs.STATISTICS_FILE)
    transformed = np.log2(values + 1.0)
    expected = [stats.ttest_ind(r[6:], r[:6], equal_var=False).pvalue for r in transformed]
    np.testing.assert_allclose(table["pvalue"].to_numpy(), expected, rtol=1e-12)

    three = tmp_path / "three"
    three.mkdir()
    _feature_input(three, np.hstack([values, values[:, :6]]),
                   groups + ["C"] * 6)
    with pytest.raises(ValueError, match="one_way_anova"):
        fs.select_differential_features(str(three), str(three / "out"),
                                        metadata_csv=str(three / "metadata.csv"),
                                        **_selection(transform_method="none"))
    audit = fs.select_differential_features(
        str(three), str(three / "out"), metadata_csv=str(three / "metadata.csv"),
        **_selection(test_method="one_way_anova", use_fc_threshold=False,
                     contrast="A vs B vs C log2p1 transform",
                     fc_definition="difference_of_transformed_means"))
    assert audit["comparison_groups"] == ["A", "B", "C"]
    assert audit["effect_direction"] == "not defined"


def test_upstream_transform_disagreement_fails(tmp_path):
    values, groups = _two_group_values(tmp_path)
    _, metadata, samples = _feature_input(tmp_path, values, groups)
    write_feature_views(str(tmp_path), [{
        "view_id": "ns:statistics_input", "kind": "statistics_input",
        "feature_namespace": "ns", "feature_ids": [f"F{i:03d}" for i in range(4)],
        "sample_ids": samples, "transform_method": "none"}])
    with pytest.raises(ValueError, match="convert once"):
        fs.select_differential_features(str(tmp_path), str(tmp_path / "diff"),
                                        metadata_csv=metadata, **_selection())


def test_vip_rule_requires_real_vip_view(tmp_path):
    values, groups = _two_group_values(tmp_path)
    _, metadata, samples = _feature_input(tmp_path, values, groups)
    with pytest.raises(ValueError, match="without VIP"):
        fs.select_differential_features(str(tmp_path), str(tmp_path / "diff"),
                                        metadata_csv=metadata,
                                        **_selection(selection_rule="statistics_and_vip"))
    vip = pd.DataFrame({"feature_id": [f"F{i:03d}" for i in range(4)], "vip": [2.0, 0.5, 1.5, 1.1]})
    vip.to_csv(tmp_path / "vip_selected_features.csv", index=False)
    write_feature_views(str(tmp_path), [{
        "view_id": "ns:vip_selected", "kind": "vip_selected", "feature_namespace": "ns",
        "feature_ids": vip["feature_id"].tolist(), "sample_ids": samples,
        "path": str(tmp_path / "vip_selected_features.csv")}])
    output = tmp_path / "vip"
    audit = fs.select_differential_features(
        str(tmp_path), str(output), metadata_csv=metadata,
        **_selection(selection_rule="statistics_and_vip"))
    table = pd.read_csv(output / fs.STATISTICS_FILE, dtype={"feature_id": str}).set_index("feature_id")
    assert table.loc["F001", "significant"] and table.loc["F001", "vip"] == 0.5
    assert not table.loc["F001", "selected"]     # significant but VIP below threshold
    assert table.loc["F000", "selected"]
    assert audit["vip_operator"] == ">="


def test_step9_remains_the_only_spectrum_extractor():
    source = Path(fs.__file__).read_text(encoding="utf-8")
    implementation = source.split('"""', 2)[-1]
    assert "mgf" not in implementation.lower()    # no spectrum writing/reading here
    assert '"step9_spectrum_extraction_performed": False' in source.split('"""', 2)[-1]
    audit = fs.select_differential_features.__doc__ or ""
    assert audit  # documented contract, not a silent default


# ---------------------------------------------------------------- visualization


class _FakeAxes:
    def __init__(self):
        self.scatter_calls, self.vlines, self.hlines = [], [], []

    def scatter(self, x, y, **kwargs):
        self.scatter_calls.append((np.asarray(x, dtype=float), np.asarray(y, dtype=float), kwargs))

    def axvline(self, x, **kwargs):
        self.vlines.append(x)

    def axhline(self, y, **kwargs):
        self.hlines.append(y)

    def set_xlabel(self, *_args, **_kwargs):
        pass

    set_ylabel = set_title = set_xlabel


class _FakeFigure:
    def tight_layout(self):
        pass

    def savefig(self, path, dpi=None):
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\nvolcano")


class _FakePyplot:
    """Records what the existing renderer was handed by patching module-level ``plt``."""

    def __init__(self):
        self.axes = _FakeAxes()

    def subplots(self, **_kwargs):
        return _FakeFigure(), self.axes

    def close(self, *_args, **_kwargs):
        pass


def test_volcano_renders_existing_values_without_transformation(tmp_path):
    statistics = pd.DataFrame({
        "feature_id": ["001", "002", "003"],
        "log2fc": [1.5, -0.2, np.log2(1.5)],
        "pvalue": [0.001, 0.4, 0.02],
        "padj": [0.003, 0.6, 0.03],
        "significant": [True, False, True],
    })
    statistics.to_csv(tmp_path / "stats.csv", index=False)
    fake = _FakePyplot()
    result = viz.render_volcano(
        str(tmp_path / "stats.csv"), str(tmp_path / "volcano.png"),
        contrast="B vs A", method_identity="R/ropls PLS-DA (ropls 1.38.0)",
        pvalue_threshold=0.05, log2fc_threshold=0.58,
        expected_feature_ids=["001", "002", "003"], figure_axes=fake)
    assert len(fake.axes.scatter_calls) == 1
    x, y, _ = fake.axes.scatter_calls[0]
    np.testing.assert_array_equal(x, statistics["log2fc"].to_numpy())
    np.testing.assert_allclose(y, -np.log10(statistics["pvalue"].to_numpy()))
    colors = list(fake.axes.scatter_calls[0][2]["c"])
    assert colors == ["#d62728", "#7f7f7f", "#d62728"]
    assert fake.axes.vlines == [-0.58, 0.58]
    assert fake.axes.hlines == [-np.log10(0.05)]
    assert (tmp_path / "volcano.png").exists()
    assert result["values_transformed_by_renderer"] is False
    assert result["n_significant"] == 2 and result["feature_ids"] == ["001", "002", "003"]
    assert result["method_identity"] == "R/ropls PLS-DA (ropls 1.38.0)"
    assert result["contrast"] == "B vs A"


@pytest.mark.parametrize("overrides,match", [
    ({"contrast": " "}, "contrast"),
    ({"method_identity": ""}, "method_identity"),
    ({"expected_feature_ids": ["001", "404"]}, "expected_feature_ids"),
    ({"expected_feature_ids": ["001", "001"]}, "duplicated"),
    ({"pvalue_threshold": None}, "pvalue_threshold"),
    ({"log2fc_threshold": float("nan")}, "log2fc_threshold"),
    ({"pvalue_threshold": 1.5}, "pvalue_threshold"),
])
def test_volcano_rejects_missing_identity(tmp_path, overrides, match):
    pd.DataFrame({"feature_id": ["001", "002"], "log2fc": [1.0, -1.0],
                  "pvalue": [0.01, 0.2], "significant": [True, False]}).to_csv(
        tmp_path / "stats.csv", index=False)
    kwargs = dict(contrast="B vs A", method_identity="R/ropls PLS-DA",
                  pvalue_threshold=0.05, log2fc_threshold=0.58)
    kwargs.update(overrides)
    with pytest.raises((ValueError, TypeError), match=match):
        viz.render_volcano(str(tmp_path / "stats.csv"), str(tmp_path / "v.png"),
                           figure_axes=_FakePyplot(), **kwargs)


def test_volcano_rejects_missing_columns_and_nonpositive_p(tmp_path):
    pd.DataFrame({"feature_id": ["001"], "log2fc": [1.0], "pvalue": [0.0],
                  "significant": [True]}).to_csv(tmp_path / "a.csv", index=False)
    with pytest.raises(ValueError, match="non-positive"):
        viz.render_volcano(str(tmp_path / "a.csv"), str(tmp_path / "a.png"),
                           contrast="B vs A", method_identity="R/ropls",
                           pvalue_threshold=0.05, log2fc_threshold=0.58,
                           figure_axes=_FakePyplot())
    pd.DataFrame({"feature_id": ["001"], "log2fc": [1.0]}).to_csv(tmp_path / "b.csv", index=False)
    with pytest.raises(ValueError, match="required columns"):
        viz.render_volcano(str(tmp_path / "b.csv"), str(tmp_path / "b.png"),
                           contrast="B vs A", method_identity="R/ropls",
                           pvalue_threshold=0.05, log2fc_threshold=0.58,
                           figure_axes=_FakePyplot())


def test_heatmap_png_shows_explicit_matrix_orientation(tmp_path):
    # 3x3 matrix; the value pattern is asymmetric so row/column orientation is observable.
    matrix = pd.DataFrame([[0.0, 1.0, 2.0], [2.0, 1.0, 0.0], [1.0, 2.0, 0.0]],
                          index=pd.Index(["001", "002", "003"], name="feature_id"),
                          columns=["s1", "s2", "s3"])
    matrix.to_csv(tmp_path / "matrix.csv")
    result = viz.render_heatmap(
        str(tmp_path / "matrix.csv"), str(tmp_path / "heatmap.png"),
        feature_ids=["003", "001"], sample_ids=["s3", "s1"],
        contrast="B vs A", method_identity="R/ropls PLS-DA",
        intensity_scale="log2(x+1) transformed intensity")
    assert (tmp_path / "heatmap.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    import matplotlib.image as mpimg
    pixels = mpimg.imread(str(tmp_path / "heatmap.png"))
    assert pixels.shape[0] > 100 and pixels.shape[1] > 100
    assert result["matrix_shape"] == [2, 2]
    assert result["feature_ids"] == ["003", "001"] and result["sample_ids"] == ["s3", "s1"]
    # reordering axes must not change the underlying values
    reordered = matrix.loc[["003", "001"], ["s3", "s1"]].to_numpy()
    assert result["value_range"] == [float(reordered.min()), float(reordered.max())]
    assert result["values_transformed_by_renderer"] is False
    assert result["intensity_scale"] == "log2(x+1) transformed intensity"


def test_heatmap_pixels_reproduce_the_matrix_exactly(tmp_path, monkeypatch):
    """The rendered image must equal the explicit sub-matrix passed to ``imshow``."""

    class _Canvas:
        images = []

        def __init__(self, figure):
            self.figure = figure

        def draw(self):
            self.figure.canvas.draw()

        def print_png(self, path, dpi=None):
            figure = self.figure
            axes = figure.axes[0]
            _Canvas.images.append(np.array(axes.images[0].get_array(), dtype=float))
            assert [t.get_text() for t in axes.get_yticklabels()] == ["002", "001"]
            assert [t.get_text() for t in axes.get_xticklabels()] == ["s2", "s1"]
            assert axes.images[0].get_cmap().name == "RdBu_r"
            figure.savefig(path, dpi=dpi)

    monkeypatch.setattr("matplotlib.backends.backend_agg.FigureCanvasAgg", _Canvas)
    matrix = pd.DataFrame(np.array([[0.0, 1.0, 2.0], [3.0, 5.0, 8.0], [13.0, 21.0, 34.0]]),
                          index=pd.Index(["001", "002", "003"], name="feature_id"),
                          columns=["s1", "s2", "s3"])
    matrix.to_csv(tmp_path / "matrix.csv")
    viz.render_heatmap(str(tmp_path / "matrix.csv"), str(tmp_path / "heatmap.png"),
                       feature_ids=["002", "001"], sample_ids=["s2", "s1"],
                       contrast="B vs A", method_identity="R/ropls PLS-DA",
                       intensity_scale="log2(x+1) transformed intensity")
    assert (tmp_path / "heatmap.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    np.testing.assert_array_equal(_Canvas.images[0],
                                  matrix.loc[["002", "001"], ["s2", "s1"]].to_numpy())


@pytest.mark.parametrize("overrides,match", [
    ({"feature_ids": ["001", "999"]}, "lacks explicit feature ids"),
    ({"sample_ids": ["s1", "s9"]}, "lacks explicit sample ids"),
    ({"feature_ids": ["001", "001"]}, "duplicated"),
    ({"feature_ids": []}, "non-empty"),
    ({"sample_ids": "s1"}, "explicit sequence"),
    ({"intensity_scale": " "}, "intensity_scale"),
    ({"method_identity": ""}, "method_identity"),
])
def test_heatmap_rejects_identity_mismatch(tmp_path, overrides, match):
    pd.DataFrame([[1.0, 2.0], [3.0, 4.0]], index=pd.Index(["001", "002"], name="feature_id"),
                 columns=["s1", "s2"]).to_csv(tmp_path / "matrix.csv")
    kwargs = dict(feature_ids=["001", "002"], sample_ids=["s1", "s2"], contrast="B vs A",
                  method_identity="R/ropls", intensity_scale="linear intensity")
    kwargs.update(overrides)
    with pytest.raises(ValueError, match=match):
        viz.render_heatmap(str(tmp_path / "matrix.csv"), str(tmp_path / "h.png"), **kwargs)
    assert not (tmp_path / "h.png").exists()


def test_heatmap_rejects_non_finite_without_imputation(tmp_path):
    pd.DataFrame([[1.0, np.nan], [3.0, 4.0]], index=pd.Index(["001", "002"], name="feature_id"),
                 columns=["s1", "s2"]).to_csv(tmp_path / "matrix.csv")
    with pytest.raises(ValueError, match="non-finite"):
        viz.render_heatmap(str(tmp_path / "matrix.csv"), str(tmp_path / "h.png"),
                           feature_ids=["001", "002"], sample_ids=["s1", "s2"],
                           contrast="B vs A", method_identity="R/ropls",
                           intensity_scale="linear intensity")


def _explicit_vip_fixture(tmp_path):
    values, groups = _two_group_values(tmp_path)
    _, metadata, samples = _feature_input(tmp_path, values, groups, feature_ids=["001", "002", "003", "004"])
    ids = ["001", "002", "003", "004"]
    namespace = "test:shared-input"
    view = {"kind": "statistics_input", "feature_namespace": namespace,
            "feature_ids": ids, "sample_ids": samples}
    write_feature_views(tmp_path, [view])
    model = tmp_path / "model"
    model.mkdir()
    write_feature_views(model, [view])
    pd.DataFrame({"feature_id": ids, "vip": [1.1, 1.8, 2.0, 3.0]}).to_csv(
        model / "statistical_analysis_simca_result.csv", index=False)
    # 上游保存的高阈值子集不足以支持当前1.0阈值；必须读取完整VIP表。
    (model / "vip_selected_features.csv").write_text("feature_id,vip\n002,1.8\n")
    (model / "statistics_supervised_adapter.json").write_text(json.dumps({"status": "ok", "contrast_id": "B_vs_A"}))
    (model / "method_audit.json").write_text(json.dumps({"levels_y": ["A", "B"]}))
    return metadata, model, view


def test_joint_selection_reads_independent_model_full_vip_table(tmp_path):
    metadata, model, _ = _explicit_vip_fixture(tmp_path)
    output = tmp_path / "joint"
    fs.select_differential_features(str(tmp_path), str(output), metadata_csv=metadata,
        **_selection(selection_rule="statistics_and_vip", vip_threshold=1.0, vip_input_dir=str(model)))
    selected = pd.read_csv(output / fs.SELECTED_FILE, dtype={"feature_id": str})
    assert set(selected.feature_id) == {"001", "002"}
    full = pd.read_csv(output / fs.STATISTICS_FILE, dtype={"feature_id": str})
    assert len(full) == 4 and set(full.feature_id) == {"001", "002", "003", "004"}


@pytest.mark.parametrize("defect,match", [("namespace", "namespace"), ("contrast", "contrast_id"),
    ("groups", "groups"), ("samples", "sample identities"), ("feature_ids", "feature identities")])
def test_joint_selection_rejects_wrong_model_before_numerical_statistics(tmp_path, monkeypatch, defect, match):
    metadata, model, view = _explicit_vip_fixture(tmp_path)
    if defect in {"namespace", "samples", "feature_ids"}:
        if defect == "namespace":
            view["feature_namespace"] = "other:input"
        elif defect == "samples":
            view["sample_ids"] = []
        else:
            view["feature_ids"] = ["001"]
        write_feature_views(model, [view])
    elif defect == "contrast":
        (model / "statistics_supervised_adapter.json").write_text(json.dumps({"status": "ok", "contrast_id": "other"}))
    else:
        (model / "method_audit.json").write_text(json.dumps({"levels_y": ["A", "C"]}))
    monkeypatch.setattr(s8, "_ropls_differential_stats", lambda *a, **kw: pytest.fail("numeric backend must not run"))
    with pytest.raises(ValueError, match=match):
        fs.select_differential_features(str(tmp_path), str(tmp_path / "joint"), metadata_csv=metadata,
            **_selection(selection_rule="statistics_and_vip", vip_input_dir=str(model)))


@pytest.mark.parametrize("exit_code", [0, 20, 21])
def test_real_opls_producer_records_backend_exit_for_adapter(tmp_path, monkeypatch, exit_code):
    """Producer exit receipt crosses the actual producer→adapter boundary (stub R only)."""
    input_dir, metadata, _ = _supervised_inputs(tmp_path)
    output = tmp_path / "opls-evidence"
    monkeypatch.setattr(s8, "_run_r_script_code", lambda script: exit_code)
    def complete(*args, **kwargs):
        (Path(args[2]) / "ropls_runtime_info.txt").write_text("ropls_version=1.38.0\n")
    monkeypatch.setattr(s8, "_complete_ropls_opls_outputs", complete)
    if exit_code == 0:
        result = opls_da.run_opls_da(input_dir, str(output), metadata,
            use_fc_threshold=False, n_permutations=0)
        assert result["backend"] == "R/ropls"
        audit = json.loads((output / "statistics_supervised_adapter.json").read_text())
        assert audit["status"] == "ok"
        assert audit["evidence"]["r_exit_code"] == 0
    else:
        with pytest.raises(RuntimeError):
            opls_da.run_opls_da(input_dir, str(output), metadata,
                use_fc_threshold=False, n_permutations=0)
    log = (output / "ropls_plsda.log").read_text()
    assert f"exit_code={exit_code}" in log
    assert "model_type=oplsda" in log
