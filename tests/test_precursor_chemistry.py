"""precursor_chemistry 显式 formula/adduct 理论质量回归（离线、合成数据）。

覆盖 D5 §9.1 的安全子集：M±H/Na/NH4/K、失水、2M、多电荷、electron/自由基；
括号/同位素/带电荷 formula、未知元素、缺失 adduct 一律 unverified，不猜 H+。
数值断言使用 CLI 内置元素单同位素质量与电子质量，误差放 abs=1e-4。
"""

import math

import pytest

from src.tools.precursor_chemistry import (
    ELECTRON_MASS,
    parse_adduct,
    parse_formula,
    ppm_error,
    theoretical_precursor_mz,
    validate_ppm_tolerance,
)

# 已知正例（与设计/计划给出的目标一致）
MYRICETIN_FORMULA = "C15H10O8"
MYRICETIN_MZ = 319.0448437  # [M+H]+
SERINE_FORMULA = "C3H7NO3"
SERINE_MZ = 106.04987  # [M+H]+
PHENYLALANINE_FORMULA = "C9H11NO2"
PHENYLALANINE_MZ = 166.086255  # [M+H]+
GLUCOSE_FORMULA = "C6H12O6"


# ============================= parse_formula =============================


@pytest.mark.parametrize(
    "formula,mass",
    [
        (MYRICETIN_FORMULA, 318.0375673),
        (SERINE_FORMULA, 105.0425931),
        (PHENYLALANINE_FORMULA, 165.0789786),
        (GLUCOSE_FORMULA, 180.0633881),
        ("C6H12O2", 116.0837296),
        ("NaCl", 57.95862196),
    ],
)
def test_parse_formula_neutral_monoisotopic(formula, mass):
    result = parse_formula(formula)
    assert result.ok is True
    assert result.mass == pytest.approx(mass, abs=1e-4)
    assert result.reason == ""


@pytest.mark.parametrize(
    "formula",
    ["", "   ", "C6H12O2+", "[13C]C6H12O6", "C6H12O6·H2O", "C6H12O6(H2O)", "Xy2", "2CH4", "C6H12O2)"],
)
def test_parse_formula_unsupported_is_unverified(formula):
    result = parse_formula(formula)
    assert result.ok is False
    assert result.mass is None
    assert result.reason


# ============================= parse_adduct =============================


@pytest.mark.parametrize(
    "adduct,charge,multimer",
    [
        ("[M+H]+", 1, 1),
        ("[M-H]-", -1, 1),
        ("[M+Na]+", 1, 1),
        ("[M+NH4]+", 1, 1),
        ("[M+K]+", 1, 1),
        ("[2M+H]+", 1, 2),
        ("[M+2H]2+", 2, 1),
        ("[M+2Na]2+", 2, 1),
        ("[M+3H]3+", 3, 1),
        ("[M]+.", 1, 1),
        ("[M]-.", -1, 1),
    ],
)
def test_parse_adduct_safe_subset(adduct, charge, multimer):
    result = parse_adduct(adduct)
    assert result.ok is True, result.reason
    assert result.charge == charge
    assert result.multimer == multimer


def test_parse_adduct_water_loss_and_multimer_mass_delta():
    water_loss = parse_adduct("[M+H-H2O]+")
    assert water_loss.ok is True
    expected = 1.0078250319 - (2 * 1.0078250319 + 15.9949146221)
    assert water_loss.mod_delta == pytest.approx(expected, abs=1e-9)


@pytest.mark.parametrize(
    "adduct",
    ["", "[M+H]", "[M+H]+extra", "M+H", "[M+H]2", "(M+H)+", "[M+H]++", "[M+Q]+"],
)
def test_parse_adduct_unsupported_is_unverified(adduct):
    result = parse_adduct(adduct)
    assert result.ok is False
    assert result.reason


@pytest.mark.parametrize(
    "adduct,ionmode,charge,multimer",
    [
        ("M+H", "positive", 1, 1),
        ("M-H", "negative", -1, 1),
        ("M+Na", "positive", 1, 1),
        ("M+NH4", "positive", 1, 1),
        ("M+K", "positive", 1, 1),
        ("M+H-H2O", "positive", 1, 1),
        ("M-H2O+H", "positive", 1, 1),
        ("M-2H2O+H", "positive", 1, 1),
        ("2M+H", "positive", 1, 2),
        ("[M+H]", "positive", 1, 1),
        ("[M-H]", "negative", -1, 1),
    ],
)
def test_parse_adduct_real_library_dialects(adduct, ionmode, charge, multimer):
    """真实库声明式方言（裸 M+H / 缺末尾电荷的 [M+H]）必须可安全解释。"""
    result = parse_adduct(adduct, ionmode=ionmode)
    assert result.ok is True, result.reason
    assert result.charge == charge
    assert result.multimer == multimer
    assert result.normalized.startswith("[") and result.normalized.endswith(("+", "-"))


@pytest.mark.parametrize(
    "adduct,ionmode",
    [
        ("M", "positive"),          # 裸 M 不猜 H+
        ("[M]", "positive"),
        ("M+H", ""),                # mode 未声明 → unknown，不虚构极性
        ("[M+H]", ""),
        ("M-H", "positive"),        # 声明的负电荷与正 mode 冲突
        ("M+H", "negative"),
        ("M+2H", "positive"),       # 无显式电荷的多电荷方言不解释
        ("M+2H", ""),
        ("M+e", "positive"),        # 显式电子修饰歧义
        ("[M+e]+", "positive"),
    ],
)
def test_parse_adduct_dialect_must_not_fabricate(adduct, ionmode):
    assert parse_adduct(adduct, ionmode=ionmode).ok is False


def test_parse_adduct_declared_charge_must_match_modifier_charge():
    # [M+2H]+ 声明 +1 与修饰 +2 不一致 → unverified（安全拒绝）
    assert parse_adduct("[M+2H]+", ionmode="positive").ok is False
    # [M+2H]2+ 一致 → 保留
    assert parse_adduct("[M+2H]2+", ionmode="positive").ok is True


def test_parse_adduct_normalized_dialect():
    assert parse_adduct("M+H", ionmode="positive").normalized == "[M+H]+"
    assert parse_adduct("2M+Na", ionmode="positive").normalized == "[2M+Na]+"
    assert parse_adduct("M-H2O+H", ionmode="positive").normalized == "[M-H2O+H]+"


# ============================= theoretical_precursor_mz =============================


@pytest.mark.parametrize(
    "formula,adduct,expected",
    [
        (MYRICETIN_FORMULA, "[M+H]+", MYRICETIN_MZ),
        (SERINE_FORMULA, "[M+H]+", SERINE_MZ),
        (PHENYLALANINE_FORMULA, "[M+H]+", PHENYLALANINE_MZ),
    ],
)
def test_theoretical_positive_examples(formula, adduct, expected):
    result = theoretical_precursor_mz(formula, adduct, ionmode="positive")
    assert result.status == "verified", result.reason
    assert result.theoretical_mz == pytest.approx(expected, abs=1e-4)
    assert result.charge == 1


def test_theoretical_negative_and_multicharge_and_electron():
    # 负离子 [M-H]-
    negative = theoretical_precursor_mz(GLUCOSE_FORMULA, "[M-H]-", ionmode="negative")
    assert negative.status == "verified", negative.reason
    assert negative.charge == -1
    assert negative.theoretical_mz == pytest.approx(179.0561117, abs=1e-4)

    # 多电荷 [M+2H]2+
    multicharge = theoretical_precursor_mz(GLUCOSE_FORMULA, "[M+2H]2+", ionmode="positive")
    assert multicharge.status == "verified", multicharge.reason
    assert multicharge.charge == 2
    assert multicharge.theoretical_mz == pytest.approx(91.0389705, abs=1e-4)

    # 自由基阳离子 / electron：mz = M - m_e
    neutral = parse_formula(GLUCOSE_FORMULA)
    radical = theoretical_precursor_mz(GLUCOSE_FORMULA, "[M]+.", ionmode="positive")
    assert radical.status == "verified", radical.reason
    assert radical.theoretical_mz == pytest.approx(neutral.mass - ELECTRON_MASS, abs=1e-9)

    radical_negative = theoretical_precursor_mz(GLUCOSE_FORMULA, "[M]-.", ionmode="negative")
    assert radical_negative.status == "verified"
    assert radical_negative.charge == -1


def test_theoretical_water_loss_and_dimer():
    water_loss = theoretical_precursor_mz(GLUCOSE_FORMULA, "[M+H-H2O]+", ionmode="positive")
    assert water_loss.status == "verified"
    assert water_loss.theoretical_mz == pytest.approx(163.0600998, abs=1e-4)

    dimer = theoretical_precursor_mz(GLUCOSE_FORMULA, "[2M+H]+", ionmode="positive")
    assert dimer.status == "verified"
    assert dimer.theoretical_mz == pytest.approx(361.1340527, abs=1e-4)


@pytest.mark.parametrize(
    "formula,adduct,ionmode,reason_part",
    [
        ("", "[M+H]+", "positive", "formula"),
        (GLUCOSE_FORMULA, "", "positive", "adduct"),
        (GLUCOSE_FORMULA, "[M+Q]+", "positive", "unknown element"),
        (GLUCOSE_FORMULA, "[M+H]+", "negative", "conflicts"),
        (GLUCOSE_FORMULA, "[M-H]-", "positive", "conflicts"),
        ("[13C]C6H12O6", "[M+H]+", "positive", "formula"),
    ],
)
def test_theoretical_missing_or_conflicting_is_unverified(formula, adduct, ionmode, reason_part):
    result = theoretical_precursor_mz(formula, adduct, ionmode=ionmode)
    assert result.status == "unverified"
    assert result.theoretical_mz is None
    assert reason_part in result.reason


def test_missing_adduct_does_not_default_to_proton():
    """缺 adduct 不猜 H+：即使 formula 完整也必须 unverified。"""
    result = theoretical_precursor_mz(MYRICETIN_FORMULA, "", ionmode="positive")
    assert result.status == "unverified"
    assert result.theoretical_mz is None


def test_theoretical_dialects_match_bracket_form_and_keep_original_text():
    dialect = theoretical_precursor_mz(PHENYLALANINE_FORMULA, "M+H", ionmode="positive")
    bracketed = theoretical_precursor_mz(PHENYLALANINE_FORMULA, "[M+H]+", ionmode="positive")
    assert dialect.status == "verified", dialect.reason
    assert dialect.theoretical_mz == pytest.approx(bracketed.theoretical_mz, abs=1e-9)
    assert dialect.theoretical_mz == pytest.approx(PHENYLALANINE_MZ, abs=1e-4)
    assert dialect.adduct == "M+H"  # 原文本保留
    assert dialect.normalized_adduct == "[M+H]+"  # 规范化记录
    assert dialect.reason == ""

    no_charge = theoretical_precursor_mz(MYRICETIN_FORMULA, "[M+H]", ionmode="positive")
    assert no_charge.status == "verified", no_charge.reason
    assert no_charge.theoretical_mz == pytest.approx(MYRICETIN_MZ, abs=1e-4)

    negative = theoretical_precursor_mz(GLUCOSE_FORMULA, "M-H", ionmode="negative")
    assert negative.status == "verified", negative.reason
    assert negative.theoretical_mz == pytest.approx(179.0561117, abs=1e-4)


def test_theoretical_dialect_without_mode_is_unverified():
    result = theoretical_precursor_mz(GLUCOSE_FORMULA, "M+H", ionmode="")
    assert result.status == "unverified"
    assert "ion mode" in result.reason
    # 裸 M 不得被当作 [M+H]+
    assert theoretical_precursor_mz(GLUCOSE_FORMULA, "M", ionmode="positive").status == "unverified"


def test_charged_formula_is_not_compensated_by_adduct():
    """formula 自带电荷与 adduct 解释冲突 → unknown，不做双质子补偿。"""
    result = theoretical_precursor_mz("C15H11O8+", "[M+H]+", ionmode="positive")
    assert result.status == "unverified"
    assert result.theoretical_mz is None


# ============================= ppm_error / validate_ppm_tolerance =============================


def test_ppm_error_uses_theory_as_denominator():
    theory = 319.0448437
    assert ppm_error(319.04478, theory) == pytest.approx((319.04478 - theory) / theory * 1e6, abs=1e-9)
    # Serine 反例误差 ~148 ppm
    assert ppm_error(106.06557, 106.04987) == pytest.approx(147.9, abs=1.0)
    assert ppm_error(None, theory) is None
    assert ppm_error(319.0, 0.0) is None
    assert ppm_error(float("nan"), theory) is None


@pytest.mark.parametrize("value", [10.0, 5, 1e-3, 999999.0])
def test_validate_ppm_tolerance_accepts_finite_positive(value):
    assert validate_ppm_tolerance(value) == pytest.approx(float(value))


@pytest.mark.parametrize(
    "value",
    [None, 0, -1, -0.5, 1e6, 2e6, float("nan"), float("inf"), True, "10"],
)
def test_validate_ppm_tolerance_rejects_bad(value):
    with pytest.raises(ValueError):
        validate_ppm_tolerance(value)


def test_electron_mass_constant_is_finite_positive():
    assert math.isfinite(ELECTRON_MASS)
    assert ELECTRON_MASS > 0
