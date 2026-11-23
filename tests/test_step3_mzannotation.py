"""mzAnnotation 双引擎调度器单元测试：R 脚本生成 + calc 往返 + 记法归一化 + Python 回退 + 参数校验。

不运行真实 R（离线套件）：拦截 subprocess.run 捕获临时 R 脚本（仿 test_xcms.py::
_capture_r_script），monkeypatch _r_pkg_available 保证 engine="auto" 确定性走 R 路径；
Python 回退与契约 writer（_mzannotation_build_outputs）直接用合成峰表验证。

测试覆盖（T3.3）：
  1. R 脚本生成 — library(mzAnnotation)/relationshipCalculator + 按极性选 adduct 集
  2. calc_mz/calc_molecular_mass 正反往返（对齐官方 calcMZ/calcM，首参是中性质量）
  3. _normalize_adduct_notation 记法归一化 + 契约 CSV 无 1+/1- 残留
  4. engine="python" 回退产出合并契约 + summary；T1.7 后对 [M+K]+/[M+H-H2O] 关系标冗余
  5. _validate_step3_params 非法值抛 ValueError，合法不抛
"""

import os
import subprocess
import time
import types

import pandas as pd
import pytest

from src.tools.step3_redundant_feature_filtering import (
    _EXTENDED_ADDUCT_RULES,
    _mzannotation_build_outputs,
    _mzannotation_r_script,
    _normalize_adduct_notation,
    _validate_step3_params,
    calc_molecular_mass,
    calc_mz,
    redundant_feature_filtering_mzannotation_impl,
)


def _write_feature_table(dir_path: str, name: str, rows: list) -> str:
    """写一张单样本峰表 CSV（feature_id/mz/rt/intensity）。"""
    path = os.path.join(dir_path, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write("feature_id,mz,rt,intensity\n")
        for fid, mz_val, intensity in rows:
            f.write(f"{fid},{mz_val:.9f},1.0,{intensity}\n")
    return path


def _k_h2o_feature_rows() -> list:
    """3 特征，共享中性质量 100.0：F1 [M+H]+（准分子）/ F2 [M+K]+（非准分子）/
    F3 [M+H-H2O]+（源内产物中性丢失）。T1.7 探针的冗余触发场景。"""
    M0 = 100.0
    return [
        ("F1", calc_mz(M0, "[M+H]+", polarity="positive"), 5000),
        ("F2", calc_mz(M0, "[M+K]+", polarity="positive"), 500),
        ("F3", calc_mz(M0, "[M+H-H2O]+", polarity="positive"), 4000),
    ]


def _write_large_feature_table(dir_path: str, name: str = "sampleA.csv", n: int = 1200) -> str:
    """写一张特征数 n 的单样本峰表（n=1200 时 1200×39 正 adduct = 46800 候选，
    超过 _MZANN_R_MAX_CANDIDATES=45000 的尺寸守卫阈值，触发 R 路径降级）。"""
    path = os.path.join(dir_path, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write("feature_id,mz,rt,intensity\n")
        for i in range(n):
            f.write(f"F{i},{100.0 + i * 0.1:.6f},1.0,{1000.0 + i}\n")
    return path


# ============================= R 脚本生成（mock subprocess） =============================


def _capture_mzannotation_r_script(monkeypatch: pytest.MonkeyPatch) -> dict:
    """拦截 subprocess.run，在临时 R 文件被删除前读走内容。

    argv 布局：argv[0]=Rscript, argv[1]=临时 R 脚本, argv[2]=peaktab,
    argv[3]=raw_csv, argv[4]=adduct_rules_csv, argv[-1]=polarity。
    按位置写出 raw/adduct_rules CSV（0 行 raw → R 路径走"无关系对"分支），
    保证 _mzannotation_r_impl 能读到输出不中断。
    """
    captured: dict = {}

    class _FakeRun:
        def __call__(self, argv, **kwargs):
            captured["argv"] = list(argv)
            with open(argv[1], encoding="utf-8") as f:
                captured["script"] = f.read()
            with open(argv[3], "w", encoding="utf-8") as fh:
                fh.write("m/z1,m/z2,Adduct1,Adduct2,Isotope1,Isotope2,"
                         "Transformation1,Transformation2,Error\n")
            with open(argv[4], "w", encoding="utf-8") as fh:
                fh.write("Name,Charge,xM,Add\n")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _FakeRun())
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._get_rscript", lambda: "/fake/Rscript"
    )
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )
    return captured


@pytest.fixture
def r_mzannotation_capture(tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch):
    """运行 redundant_feature_filtering_mzannotation_impl（R 被 mock，engine="auto" 走 R），
    返回捕获的 {"script", "argv"}。"""

    def _run(polarity: str = "positive", **overrides) -> dict:
        in_dir = tmp_path / "input"
        in_dir.mkdir(exist_ok=True)
        _write_feature_table(str(in_dir), "sampleA.csv", _k_h2o_feature_rows())
        captured = _capture_mzannotation_r_script(monkeypatch)
        params = {
            "input_dir": str(in_dir),
            "output_dir": str(tmp_path / "out"),
            "polarity": polarity,
        }
        params.update(overrides)
        redundant_feature_filtering_mzannotation_impl(**params)
        assert "script" in captured, "subprocess.run 未被调用（未捕获到 R 脚本）"
        return captured

    return _run


def _assert_r_script_core(s: str) -> None:
    assert "library(mzAnnotation)" in s
    assert "relationshipCalculator(" in s
    assert "mzAnnotation::relationshipCalculator(" in s
    assert "adduct_names()" in s
    assert 'if (polarity == "positive")' in s
    # 统一 9 列 schema 裁剪（0 行 11 列 / ≥1 行 9 列差异）
    assert '"m/z1", "m/z2"' in s


def test_mzannotation_r_script_generation_positive(r_mzannotation_capture):
    """验证点：R 路径生成的脚本含 mzAnnotation 官方 API，正极性经运行时分支
    过滤 `+$` 结尾 adduct（[M+H]+ 类），polarity 以 R CLI 参数传入。"""
    cap = r_mzannotation_capture(polarity="positive")
    s = cap["script"]
    _assert_r_script_core(s)
    assert r'grepl("\\+$", all_adducts)' in s  # 正离子：Name 以 + 结尾
    assert cap["argv"][-1] == "positive"


def test_mzannotation_r_script_generation_negative(r_mzannotation_capture):
    """验证点：负极性运行时分支过滤 `-$` 结尾 adduct（[M-H]- 类），polarity 传入 R。"""
    cap = r_mzannotation_capture(polarity="negative")
    s = cap["script"]
    _assert_r_script_core(s)
    assert r'grepl("-$", all_adducts)' in s  # 负离子：Name 以 - 结尾
    assert cap["argv"][-1] == "negative"


def test_mzannotation_r_script_direct_branches():
    """直接单元断言脚本生成器：正负极性分支与 adduct 集过滤都内嵌在脚本中
    （R 运行时按 CLI polarity 选择），确保 58 条官方规则按电荷后缀取子集。"""
    s = _mzannotation_r_script(polarity="positive", limit=0.001)
    assert "library(mzAnnotation)" in s
    assert r'grepl("\\+$", all_adducts)' in s
    assert r'grepl("-$", all_adducts)' in s
    assert "relationshipCalculator(\n  mz = mz,\n  limit = limit,\n  adducts = adducts\n)" in s
    assert "adduct_rules()" in s


# ============================= calc_mz / calc_molecular_mass 往返 =============================


@pytest.mark.parametrize(
    "adduct,polarity",
    [
        ("[M+H]+", "positive"),
        ("[M+Na]+", "positive"),
        ("[M+K]+", "positive"),
        ("[2M+H]+", "positive"),
        ("[2M+K]+", "positive"),
        ("[M+H-H2O]+", "positive"),
        ("[M+2H]2+", "positive"),
        ("[M+3Na]3+", "positive"),
        ("[M-H]-", "negative"),
        ("[M+Cl]-", "negative"),
        ("[2M-H]-", "negative"),
        ("[M-2H]2-", "negative"),
        ("[M-3H]3-", "negative"),
    ],
)
def test_calc_mz_molecular_mass_roundtrip(adduct: str, polarity: str):
    """验证点：calc_mz(M, adduct) → mz 再 calc_molecular_mass(mz, adduct) → M 往返一致，
    覆盖单电荷/多电荷/二聚体加合物。"""
    M = 300.12345
    mz = calc_mz(M, adduct, polarity=polarity)
    M_back = calc_molecular_mass(mz, adduct, polarity=polarity)
    assert M_back == pytest.approx(M, rel=1e-12)


def test_calc_roundtrip_all_extended_adduct_rules():
    """验证点：_EXTENDED_ADDUCT_RULES 全部 57 条规则（T1.7 对齐官方 adduct_rules()）往返一致。"""
    for pol, rules in _EXTENDED_ADDUCT_RULES.items():
        polarity = "positive" if pol == "pos" else "negative"
        M = 250.5
        for adduct in rules:
            mz = calc_mz(M, adduct, polarity=polarity)
            M_back = calc_molecular_mass(mz, adduct, polarity=polarity)
            assert M_back == pytest.approx(M, rel=1e-10), f"{pol}: {adduct}"


def test_calc_mz_first_arg_is_neutral_mass():
    """验证点：对齐官方 calcMZ 语义——第一个参数是中性质量 M（不是 m/z）。"""
    assert calc_mz(100.0, "[M+H]+") == pytest.approx(101.007276632, abs=1e-9)
    assert calc_mz(100.0, "[M+K]+") == pytest.approx(138.96315853, abs=1e-9)
    assert calc_mz(100.0, "[M+H-H2O]+") == pytest.approx(82.99671195, abs=1e-9)


def test_calc_mz_uses_official_add_semantics_for_multiple_charge():
    """Official Add is applied in m/z space, not divided by charge."""
    assert calc_mz(1000.0, "[M+2H]2+") == pytest.approx(501.007276632, abs=1e-9)
    assert calc_mz(1000.0, "[M+3H]3+") == pytest.approx(334.340609965, abs=1e-9)


def test_calc_unknown_adduct_raises():
    with pytest.raises(ValueError):
        calc_mz(100.0, "[M+NOPE]+")
    with pytest.raises(ValueError):
        calc_molecular_mass(101.0, "[M+NOPE]+")


# ============================= 记法归一化（T1.7） =============================


def test_normalize_adduct_notation_single_charge():
    assert _normalize_adduct_notation("[M+H]1+") == "[M+H]+"
    assert _normalize_adduct_notation("[M-H]1-") == "[M-H]-"
    assert _normalize_adduct_notation("[M+NH4]1+") == "[M+NH4]+"


def test_normalize_adduct_notation_multi_charge_preserved():
    assert _normalize_adduct_notation("[M+3Na]3+") == "[M+3Na]3+"
    assert _normalize_adduct_notation("[M+2H]2+") == "[M+2H]2+"
    assert _normalize_adduct_notation("[M-3H]3-") == "[M-3H]3-"


def test_normalize_adduct_notation_idempotent():
    assert _normalize_adduct_notation("[M+H]+") == "[M+H]+"
    normalized = _normalize_adduct_notation("[M+H]1+")
    assert _normalize_adduct_notation(normalized) == normalized


def test_normalize_adduct_notation_passthrough():
    assert _normalize_adduct_notation("M") == "M"
    assert _normalize_adduct_notation("") == ""
    # 复合假设串（末段无电荷数字）原样返回
    assert _normalize_adduct_notation("[M+H]+ + [13C]") == "[M+H]+ + [13C]"


def test_build_outputs_strips_1plus_notation(tmp_path):
    """验证点：契约 writer 的 best_adduct 记法归一化兜底——R 路径可能输出 [M+H]1+，
    写入逐样本/合并 CSV 前统一为 [M+H]+，无 1+/1- 残留。"""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    df = pd.DataFrame(
        {
            "feature_id": ["F1", "F2"],
            "mz": [101.0, 139.0],
            "best_adduct": ["[M+H]1+", "[M+K]1+"],
            "neutral_mass": [100.0, 100.0],
            "num_annotations": [1, 1],
            "is_redundant": [False, True],
            "redundancy_reason": ["", "non_quasi_molecular_ion"],
        }
    )
    _mzannotation_build_outputs(
        output_dir=str(out_dir),
        input_dir=str(tmp_path / "in"),
        annotated_frames=[("sampleA", df)],
        sample_stats={
            "sampleA": {
                "total_features": 2,
                "annotated_features": 2,
                "adduct_types": 2,
                "feature_pairs": 1,
                "redundant_features": 1,
                "non_redundant_features": 1,
                "total_hypotheses": 1,
            }
        },
        polarity="positive",
        ppm=5.0,
        mzabs=0.001,
        max_annotations_per_feature=5,
        include_isotopes=True,
        include_transformations=True,
        n_adduct_rules=39,
        t_start=time.time() - 1.0,
    )
    merged = pd.read_csv(out_dir / "all_mzannotation_annotated.csv")
    assert list(merged["best_adduct"]) == ["[M+H]+", "[M+K]+"]
    assert not merged["best_adduct"].astype(str).str.contains(r"1[+-]").any()
    annotated = pd.read_csv(out_dir / "sampleA_mzannotation_annotated.csv")
    assert "[M+H]1+" not in set(annotated["best_adduct"])
    assert (out_dir / "sampleA_mzannotation_redundant.csv").exists()
    assert (out_dir / "mzannotation_summary.txt").exists()


# ============================= Python 回退（engine="python"） =============================


@pytest.fixture
def python_fallback_out(tmp_path: pytest.TempPathFactory):
    """运行 engine="python"（F1 [M+H]+ / F2 [M+K]+ / F3 [M+H-H2O]+），返回 output_dir。"""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    _write_feature_table(str(in_dir), "sampleA.csv", _k_h2o_feature_rows())
    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="python", polarity="positive"
    )
    return out_dir


def test_python_fallback_produces_contract(python_fallback_out):
    """验证点：engine="python" 在合成特征表产出合并契约 + summary + 逐样本文件。"""
    merged_csv = python_fallback_out / "all_mzannotation_annotated.csv"
    summary_txt = python_fallback_out / "mzannotation_summary.txt"
    annotated_csv = python_fallback_out / "sampleA_mzannotation_annotated.csv"
    assert merged_csv.exists()
    assert summary_txt.exists()
    assert annotated_csv.exists()
    merged = pd.read_csv(merged_csv)
    assert {
        "feature_id", "mz", "best_adduct", "neutral_mass", "num_annotations",
        "is_redundant", "redundancy_reason",
    } <= set(merged.columns)
    summary = summary_txt.read_text(encoding="utf-8")
    assert "mzAnnotation" in summary
    assert "总特征数: 3" in summary
    assert "样本数: 1" in summary


def test_python_fallback_marks_k_and_ips_redundant(python_fallback_out):
    """验证点（T1.7 探针）：python 回退对含 [M+K]+/[M+H-H2O] 关系的表能标冗余，
    不再是 0 冗余；redundancy_reason 覆盖 non_quasi_molecular_ion 与 in_source_product。"""
    merged = pd.read_csv(python_fallback_out / "all_mzannotation_annotated.csv")
    redundant = merged[merged["is_redundant"].astype(bool)]
    assert len(redundant) >= 2
    reasons = {
        reason
        for value in redundant["redundancy_reason"].fillna("")
        for reason in value.split(";")
        if reason
    }
    assert "in_source_product" in reasons
    assert "non_quasi_molecular_ion" in reasons
    # 准分子离子 [M+H]+ 保持非冗余
    quasi = merged[merged["feature_id"] == "F1"]
    assert not quasi["is_redundant"].astype(bool).any()


def test_python_fallback_output_no_1plus_residue(python_fallback_out):
    """验证点：python 回退产出的合并注释表 adduct 列无 1+/1- 残留。"""
    merged = pd.read_csv(python_fallback_out / "all_mzannotation_annotated.csv")
    assert not merged["best_adduct"].astype(str).str.contains(r"1[+-]").any()


def test_python_writes_official_relationship_tables(python_fallback_out):
    """Python 路径正式输出官方关系对字段，并附加样本及 feature 追溯键。"""
    sample = pd.read_csv(python_fallback_out / "sampleA_mzannotation_relationships.csv")
    merged = pd.read_csv(python_fallback_out / "all_mzannotation_relationships.csv")
    expected = [
        "sample", "feature_id1", "feature_id2", "m/z1", "m/z2",
        "Adduct1", "Adduct2", "Isotope1", "Isotope2",
        "Transformation1", "Transformation2", "Error", "Error_ppm",
    ]
    assert list(sample.columns) == expected
    assert list(merged.columns) == expected
    assert not sample.empty
    assert sample["Error"].ge(0).all()
    assert sample["Error_ppm"].ge(0).all()
    assert sample["feature_id1"].notna().all()
    assert sample["feature_id2"].notna().all()
    assert sample["Adduct1"].str.contains(r"\]1[+-]$").any()


def test_python_fallback_does_not_confirm_isolated_candidate(tmp_path):
    """单峰只能生成理论候选，不能形成 observed relationship 或正式注释。"""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    _write_feature_table(
        str(in_dir),
        "isolated.csv",
        [("F1", calc_mz(100.0, "[M+H]+", polarity="positive"), 5000)],
    )

    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="python", polarity="positive"
    )

    annotated = pd.read_csv(out_dir / "isolated_mzannotation_annotated.csv")
    row = annotated.iloc[0]
    assert pd.isna(row["best_adduct"])
    assert pd.isna(row["neutral_mass"])
    assert row["num_annotations"] == 0
    assert not bool(row["is_redundant"])

    candidates = pd.read_csv(out_dir / "isolated_mzannotation_hypotheses.csv")
    assert not candidates.empty
    assert candidates["mass_error_ppm"].isna().all()


def test_python_fallback_confirms_only_features_in_observed_pairs(tmp_path):
    """关系对成员获得正式注释；同表中未匹配的 feature 保持未注释。"""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    _write_feature_table(
        str(in_dir),
        "mixed.csv",
        [
            ("F1", calc_mz(100.0, "[M+H]+", polarity="positive"), 5000),
            ("F2", calc_mz(100.0, "[M+K]+", polarity="positive"), 500),
            ("isolated", 501.234567, 1000),
        ],
    )

    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="python", polarity="positive",
        include_isotopes=False, include_transformations=False,
    )

    annotated = pd.read_csv(out_dir / "mixed_mzannotation_annotated.csv").set_index("feature_id")
    assert annotated.loc[["F1", "F2"], "best_adduct"].notna().all()
    assert (annotated.loc[["F1", "F2"], "num_annotations"] > 0).all()
    assert pd.isna(annotated.loc["isolated", "best_adduct"])
    assert pd.isna(annotated.loc["isolated", "neutral_mass"])
    assert annotated.loc["isolated", "num_annotations"] == 0
    assert not bool(annotated.loc["isolated", "is_redundant"])


def test_python_fallback_relationship_error_uses_two_neutral_masses(tmp_path):
    """候选只有参与观测关系后才有误差，且误差来自关系两侧 neutral mass 之差。"""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    neutral_a = 100.0
    neutral_b = 100.0004
    _write_feature_table(
        str(in_dir),
        "mass_error.csv",
        [
            ("F1", calc_mz(neutral_a, "[M+H]+", polarity="positive"), 5000),
            ("F2", calc_mz(neutral_b, "[M+Na]+", polarity="positive"), 500),
        ],
    )

    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="python", polarity="positive",
        include_isotopes=False, include_transformations=False,
    )

    candidates = pd.read_csv(out_dir / "mass_error_mzannotation_hypotheses.csv")
    observed = candidates[
        ((candidates["feature_idx"] == 0) & (candidates["adduct"] == "[M+H]+"))
        | ((candidates["feature_idx"] == 1) & (candidates["adduct"] == "[M+Na]+"))
    ]
    expected_ppm = abs(neutral_a - neutral_b) / ((neutral_a + neutral_b) / 2) * 1e6
    assert len(observed) == 2
    assert observed["mass_error_ppm"].notna().all()
    assert observed["mass_error_ppm"].tolist() == pytest.approx([expected_ppm] * 2, rel=1e-6)


def test_python_relationship_search_crosses_rounding_bucket_boundary(tmp_path):
    """Neutral masses within tolerance must match even when round(mass, 1) differs."""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    neutral_a = 100.0499
    neutral_b = 100.0501
    _write_feature_table(
        str(in_dir),
        "bucket_boundary.csv",
        [
            ("F1", calc_mz(neutral_a, "[M+H]+"), 5000),
            ("F2", calc_mz(neutral_b, "[M+Na]+"), 500),
        ],
    )

    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="python",
        polarity="positive", include_isotopes=False, include_transformations=False,
    )

    candidates = pd.read_csv(out_dir / "bucket_boundary_mzannotation_hypotheses.csv")
    observed = candidates[
        ((candidates["feature_idx"] == 0) & (candidates["adduct"] == "[M+H]+"))
        | ((candidates["feature_idx"] == 1) & (candidates["adduct"] == "[M+Na]+"))
    ]
    assert len(observed) == 2
    assert observed["mass_error_ppm"].notna().all()


def test_python_fallback_negative_mode(tmp_path):
    """验证点：负极性回退可跑通，且 [M+Cl]-（非准分子、更弱）被标冗余。"""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    _write_feature_table(
        str(in_dir),
        "sampleB.csv",
        [
            ("F1", calc_mz(200.0, "[M-H]-", polarity="negative"), 5000),
            ("F2", calc_mz(200.0, "[M+Cl]-", polarity="negative"), 500),
        ],
    )
    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="python", polarity="negative"
    )
    merged = pd.read_csv(out_dir / "all_mzannotation_annotated.csv")
    assert (out_dir / "mzannotation_summary.txt").exists()
    redundant = merged[merged["is_redundant"].astype(bool)]
    assert len(redundant) >= 1
    assert set(redundant["feature_id"]) == {"F2"}


def test_python_fallback_isolated_feature_remains_unannotated(tmp_path):
    """A theoretical adduct candidate is not an observed mzAnnotation relationship."""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    _write_feature_table(str(in_dir), "sampleA.csv", [("F1", 101.007276632, 1000)])

    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="python", polarity="positive"
    )

    row = pd.read_csv(out_dir / "all_mzannotation_annotated.csv").iloc[0]
    assert pd.isna(row["best_adduct"]) or row["best_adduct"] == ""
    assert pd.isna(row["neutral_mass"])
    assert row["num_annotations"] == 0
    assert not bool(row["is_redundant"])


def test_python_relationship_without_coelution_does_not_remove_feature(tmp_path):
    """Exact-mass candidates far apart in RT are annotations, not redundant signals."""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    table = pd.DataFrame(
        {
            "feature_id": ["F1", "F2"],
            "mz": [calc_mz(100.0, "[M+H]+"), calc_mz(100.0, "[M+K]+")],
            "rt": [10.0, 100.0],
            "intensity": [5000, 500],
        }
    )
    table.to_csv(in_dir / "sampleA.csv", index=False)

    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="python", polarity="positive"
    )

    result = pd.read_csv(out_dir / "all_mzannotation_annotated.csv")
    assert not result["is_redundant"].astype(bool).any()


def test_r_relationship_without_coelution_does_not_remove_feature(tmp_path, monkeypatch):
    """R relationshipCalculator evidence also requires coelution before removal."""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    mz_h = calc_mz(100.0, "[M+H]+")
    mz_k = calc_mz(100.0, "[M+K]+")
    pd.DataFrame(
        {
            "feature_id": ["F1", "F2"],
            "mz": [mz_h, mz_k],
            "rt": [10.0, 100.0],
            "intensity": [5000, 500],
        }
    ).to_csv(in_dir / "sampleA.csv", index=False)

    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )

    def _fake_run(_script, *args):
        raw_csv, rules_csv = args[1], args[2]
        pd.DataFrame(
            {
                "m/z1": [mz_h], "m/z2": [mz_k],
                "Adduct1": ["[M+H]1+"], "Adduct2": ["[M+K]1+"],
                "Isotope1": [None], "Isotope2": [None],
                "Transformation1": [None], "Transformation2": [None],
                "Error": [0.0],
            }
        ).to_csv(raw_csv, index=False)
        pd.DataFrame(
            {
                "Name": ["[M+H]1+", "[M+K]1+"],
                "Charge": [1, 1], "xM": [1, 1],
                "Add": [1.007276632, 38.96315853],
            }
        ).to_csv(rules_csv, index=False)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._run_rscript", _fake_run
    )
    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="r", polarity="positive"
    )

    result = pd.read_csv(out_dir / "all_mzannotation_annotated.csv")
    assert not result["is_redundant"].astype(bool).any()
    relationships = pd.read_csv(out_dir / "sampleA_mzannotation_relationships.csv")
    assert list(relationships.columns) == [
        "sample", "feature_id1", "feature_id2", "m/z1", "m/z2",
        "Adduct1", "Adduct2", "Isotope1", "Isotope2",
        "Transformation1", "Transformation2", "Error", "Error_ppm",
    ]
    assert len(relationships) == 1
    assert relationships.loc[0, "feature_id1"] == "F1"
    assert relationships.loc[0, "feature_id2"] == "F2"
    assert relationships.loc[0, "Error"] == pytest.approx(0.0)


def test_r_neutral_mass_uses_official_calculate_ms_formula(tmp_path, monkeypatch):
    """R rule Add is subtracted from m/z before multiplying by Charge."""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    neutral_mass = 100.0
    mz_2h = neutral_mass / 2 + 1.007276632
    mz_h = neutral_mass + 1.007276632
    pd.DataFrame(
        {
            "feature_id": ["F2H", "FH"],
            "mz": [mz_2h, mz_h], "rt": [10.0, 10.0],
            "intensity": [1000, 5000],
        }
    ).to_csv(in_dir / "sampleA.csv", index=False)
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )

    def _fake_run(_script, *args):
        pd.DataFrame(
            {
                "m/z1": [mz_2h], "m/z2": [mz_h],
                "Adduct1": ["[M+2H]2+"], "Adduct2": ["[M+H]1+"],
                "Isotope1": [None], "Isotope2": [None],
                "Transformation1": [None], "Transformation2": [None],
                "Error": [0.0],
            }
        ).to_csv(args[1], index=False)
        pd.DataFrame(
            {
                "Name": ["[M+2H]2+", "[M+H]1+"],
                "Charge": [2, 1], "xM": [1, 1],
                "Add": [1.007276632, 1.007276632],
            }
        ).to_csv(args[2], index=False)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._run_rscript", _fake_run
    )
    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="r", polarity="positive"
    )

    result = pd.read_csv(out_dir / "all_mzannotation_annotated.csv").set_index("feature_id")
    assert result.loc["F2H", "neutral_mass"] == pytest.approx(neutral_mass, abs=1e-4)


def test_r_relationships_are_refiltered_with_pair_specific_tolerance(tmp_path, monkeypatch):
    """A high-mass peak must not widen ppm tolerance for unrelated low-mass pairs."""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    neutral_a = 100.0
    neutral_b = 100.005
    mz_h = calc_mz(neutral_a, "[M+H]+")
    mz_na = calc_mz(neutral_b, "[M+Na]+")
    pd.DataFrame(
        {
            "feature_id": ["F1", "F2", "HIGH"],
            "mz": [mz_h, mz_na, 2000.0],
            "rt": [10.0, 10.0, 100.0],
            "intensity": [5000, 500, 100],
        }
    ).to_csv(in_dir / "sampleA.csv", index=False)
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )

    def _fake_run(_script, *args):
        pd.DataFrame(
            {
                "m/z1": [mz_h], "m/z2": [mz_na],
                "Adduct1": ["[M+H]1+"], "Adduct2": ["[M+Na]1+"],
                "Isotope1": [None], "Isotope2": [None],
                "Transformation1": [None], "Transformation2": [None],
                "Error": [abs(neutral_a - neutral_b)],
            }
        ).to_csv(args[1], index=False)
        pd.DataFrame(
            {
                "Name": ["[M+H]1+", "[M+Na]1+"],
                "Charge": [1, 1], "xM": [1, 1],
                "Add": [1.007276632, 22.98922127],
            }
        ).to_csv(args[2], index=False)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._run_rscript", _fake_run
    )
    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="r", polarity="positive",
        ppm=5.0, mzabs=0.001,
    )

    result = pd.read_csv(out_dir / "all_mzannotation_annotated.csv").set_index("feature_id")
    assert pd.isna(result.loc["F1", "best_adduct"])
    assert pd.isna(result.loc["F2", "best_adduct"])


def test_r_generation_limit_covers_multiple_charge_neutral_mass(tmp_path, monkeypatch):
    """R candidate generation limit must be based on possible neutral mass, not max m/z."""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    mz_2h = calc_mz(1000.0, "[M+2H]2+")
    mz_3h = calc_mz(1000.004, "[M+3H]3+")
    pd.DataFrame(
        {
            "feature_id": ["F2H", "F3H"], "mz": [mz_2h, mz_3h],
            "rt": [10.0, 10.0], "intensity": [5000, 500],
        }
    ).to_csv(in_dir / "sampleA.csv", index=False)
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )

    def _fake_run(_script, *args):
        assert float(args[3]) >= 0.005
        pd.DataFrame(
            columns=[
                "m/z1", "m/z2", "Adduct1", "Adduct2", "Isotope1", "Isotope2",
                "Transformation1", "Transformation2", "Error",
            ]
        ).to_csv(args[1], index=False)
        pd.DataFrame(
            columns=["Name", "Charge", "xM", "Add"]
        ).to_csv(args[2], index=False)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._run_rscript", _fake_run
    )
    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="r",
        polarity="positive", ppm=5.0, mzabs=0.001,
    )


@pytest.mark.parametrize(
    "adduct_a,adduct_b,mz_a,mz_b,kwargs",
    [
        (
            "[M+2H]2+", "[M+H]1+",
            100.0 / 2 + 1.007276632, 100.0 + 1.007276632,
            {"charge_range": (1, 1)},
        ),
        (
            "[M+H]1+", "[M+Na]1+",
            100.0 + 1.007276632, 100.0 + 22.98922127,
            {"mass_range": (200.0, 300.0)},
        ),
        (
            "[M+H]1+", "[M+Na]1+",
            100.0 + 1.007276632, 100.0 + 22.98922127,
            {"min_oidscore": 0.95},
        ),
    ],
)
def test_r_relationships_honor_public_filters(
    tmp_path, monkeypatch, adduct_a, adduct_b, mz_a, mz_b, kwargs
):
    """R relationships must honor charge, neutral-mass, and project score filters."""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    pd.DataFrame(
        {
            "feature_id": ["F1", "F2"], "mz": [mz_a, mz_b],
            "rt": [10.0, 10.0], "intensity": [5000, 500],
        }
    ).to_csv(in_dir / "sampleA.csv", index=False)
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )

    rule_values = {
        "[M+2H]2+": (2, 1, 1.007276632),
        "[M+H]1+": (1, 1, 1.007276632),
        "[M+Na]1+": (1, 1, 22.98922127),
    }

    def _fake_run(_script, *args):
        pd.DataFrame(
            {
                "m/z1": [mz_a], "m/z2": [mz_b],
                "Adduct1": [adduct_a], "Adduct2": [adduct_b],
                "Isotope1": [None], "Isotope2": [None],
                "Transformation1": [None], "Transformation2": [None],
                "Error": [0.0],
            }
        ).to_csv(args[1], index=False)
        names = list(dict.fromkeys([adduct_a, adduct_b]))
        pd.DataFrame(
            {
                "Name": names,
                "Charge": [rule_values[x][0] for x in names],
                "xM": [rule_values[x][1] for x in names],
                "Add": [rule_values[x][2] for x in names],
            }
        ).to_csv(args[2], index=False)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._run_rscript", _fake_run
    )
    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="r",
        polarity="positive", **kwargs,
    )

    result = pd.read_csv(out_dir / "all_mzannotation_annotated.csv")
    assert result["best_adduct"].isna().all()
    assert (result["num_annotations"] == 0).all()


def test_r_max_annotations_per_feature_is_enforced(tmp_path, monkeypatch):
    """R relationships are deduplicated and truncated per feature."""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    mz_f1 = calc_mz(100.0, "[M+H]+")
    mz_f2 = calc_mz(100.0, "[M+Na]+")
    second_neutral = mz_f1 - 22.98922127
    mz_f3 = second_neutral + 1.007276632
    pd.DataFrame(
        {
            "feature_id": ["F1", "F2", "F3"],
            "mz": [mz_f1, mz_f2, mz_f3],
            "rt": [10.0, 10.0, 10.0], "intensity": [5000, 500, 400],
        }
    ).to_csv(in_dir / "sampleA.csv", index=False)
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )

    def _fake_run(_script, *args):
        pd.DataFrame(
            {
                "m/z1": [mz_f1, mz_f1], "m/z2": [mz_f2, mz_f3],
                "Adduct1": ["[M+H]1+", "[M+Na]1+"],
                "Adduct2": ["[M+Na]1+", "[M+H]1+"],
                "Isotope1": [None, None], "Isotope2": [None, None],
                "Transformation1": [None, None], "Transformation2": [None, None],
                "Error": [0.0, 0.0],
            }
        ).to_csv(args[1], index=False)
        pd.DataFrame(
            {
                "Name": ["[M+H]1+", "[M+Na]1+"],
                "Charge": [1, 1], "xM": [1, 1],
                "Add": [1.007276632, 22.98922127],
            }
        ).to_csv(args[2], index=False)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._run_rscript", _fake_run
    )
    redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), engine="r",
        polarity="positive", max_annotations_per_feature=1,
    )

    result = pd.read_csv(out_dir / "all_mzannotation_annotated.csv").set_index("feature_id")
    assert result.loc["F1", "num_annotations"] == 1


# ============================= 引擎调度 =============================


def test_engine_r_unavailable_raises(tmp_path, monkeypatch):
    """验证点：engine="r" 但 R 包不可用 → RuntimeError（不静默回退）。"""
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: False
    )
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    with pytest.raises(RuntimeError, match="engine='r'"):
        redundant_feature_filtering_mzannotation_impl(
            input_dir=str(in_dir), output_dir=str(tmp_path / "out"), engine="r"
        )


def test_size_guard_auto_falls_back_python(tmp_path, monkeypatch, capsys):
    """验证点：候选数(特征×adduct)超 R long-vector 上限时，engine="auto" 回退 Python，
    不触发任何 R 调用（subprocess.run 设守卫直接断言失败）。"""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    _write_large_feature_table(str(in_dir))
    # auto 优先解析到 R（包可用），随后被尺寸守卫改判为 Python
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )
    calls = []

    def _py_spy(**kwargs):
        calls.append(kwargs)
        return "PYTHON_FALLBACK"

    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._mzannotation_python_impl", _py_spy
    )

    class _NoRun:
        def __call__(self, *args, **kwargs):
            raise AssertionError("auto 尺寸守卫应回退 Python，不应触发 R subprocess.run")

    monkeypatch.setattr(subprocess, "run", _NoRun())

    result = redundant_feature_filtering_mzannotation_impl(
        input_dir=str(in_dir), output_dir=str(tmp_path / "out"), engine="auto"
    )
    assert result == "PYTHON_FALLBACK"
    assert len(calls) == 1
    # server.py 导入会把 builtins.print 全局重定向到 stderr，全量运行时可能落在 stderr
    captured = capsys.readouterr()
    assert "回退 Python" in captured.out or "回退 Python" in captured.err


def test_size_guard_engine_r_raises(tmp_path, monkeypatch):
    """验证点：engine="r" 且候选数超限 → RuntimeError 给出清晰原因（不静默回退）。"""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    _write_large_feature_table(str(in_dir))
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )
    with pytest.raises(RuntimeError, match="无法处理当前数据规模"):
        redundant_feature_filtering_mzannotation_impl(
            input_dir=str(in_dir), output_dir=str(tmp_path / "out"), engine="r"
        )


# ============================= 参数校验 =============================


@pytest.mark.parametrize(
    "bad_kwargs",
    [
        {"min_oidscore": 50},  # 越界 0~1
        {"min_oidscore": -0.1},
        {"ppm": 0},  # 正数
        {"ppm": -5.0},
        {"mzabs": -0.1},  # 非负数
        {"max_annotations_per_feature": 0},  # >= 1
        {"include_isotopes": "yes"},  # bool
        {"charge_range": (3, 1)},  # lo > hi
        {"charge_range": [1]},  # 长度 != 2
    ],
)
def test_validate_step3_params_invalid(bad_kwargs: dict):
    with pytest.raises(ValueError):
        _validate_step3_params("mzAnnotation", bad_kwargs)


def test_validate_step3_params_valid():
    _validate_step3_params(
        "mzAnnotation",
        {
            "ppm": 5.0,
            "mzabs": 0.001,
            "max_annotations_per_feature": 5,
            "include_isotopes": True,
            "min_oidscore": 0.3,
            "charge_range": (1, 3),
        },
    )
    # 空 kwargs（全部走默认值）也合法
    _validate_step3_params("mzAnnotation", {})


def test_validate_step3_params_unknown_tool():
    with pytest.raises(ValueError, match="未知工具"):
        _validate_step3_params("NoSuchTool", {})


def test_impl_propagates_validation_error(tmp_path):
    """验证点：非法参数经调度器抛 ValueError（engine="python" 不触 R）。"""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    with pytest.raises(ValueError, match="min_oidscore"):
        redundant_feature_filtering_mzannotation_impl(
            input_dir=str(in_dir), output_dir=str(tmp_path / "out"),
            engine="python", min_oidscore=50,
        )
    with pytest.raises(ValueError, match="ppm"):
        redundant_feature_filtering_mzannotation_impl(
            input_dir=str(in_dir), output_dir=str(tmp_path / "out"),
            engine="python", ppm=0,
        )
