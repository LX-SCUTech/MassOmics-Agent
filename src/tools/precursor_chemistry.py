"""显式前体化学：中性分子式 + adduct → 理论 m/z（设计 D5 §9.1/§9.2）。

本模块只从**显式声明**的中性分子式与明确 adduct 声明计算理论质量；不猜 H+、
不为未支持语法编造解析器。所有失败返回 ``unverified`` 状态与原因字符串，调用方
据此把记录放入独立证据集，而不是与质量已验证候选混成同一等级。

支持的显式 adduct 方言（真实公共库常见写法；安全子集，不穷举）：

- 方括号 + 末尾电荷：``[M+H]+`` / ``[M-H]-`` / ``[M+Na]+`` / ``[M+NH4]+`` /
  ``[M+K]+`` / ``[M+2H]2+`` / ``[M+H-H2O]+`` / ``[M]+.`` / ``[M]-.``；
- 方括号缺末尾电荷：``[M+H]`` / ``[M-H]``（需要 library IONMODE 明确，据声明式
  与 mode 推断单电荷，并记录理由）；
- 裸方言：``M+H`` / ``M-H`` / ``M+Na`` / ``M+NH4`` / ``M+K`` / ``M+H-H2O`` /
  ``M-H2O+H`` / ``M-2H2O+H`` / ``2M+H``（需要 IONMODE 明确；只解释单电荷，
  多电荷必须显式写末尾电荷如 ``[M+2H]2+``）。

安全边界（不得放松）：

- 只有 ``CHARGE`` 文本、裸 ``M``、缺失 adduct 一律 **不** 默认 H+；
- mode 未知时无明确电荷的方言 → ``unverified``，不虚构极性；
- 显式电荷与修饰电荷不一致（如 ``[M+2H]+``）→ ``unverified``；
- 显式 ``±e`` 电子修饰与末尾电荷并用会有电子双扣歧义 → ``unverified``；
  常见自由基 ``[M]+.`` / ``[M]-.`` 的电子修正仍然正确；
- formula 已带电荷（如 ``C15H11O8+``）或含括号/同位素/未知元素 → ``unverified``，
  不与 adduct 做双质子补偿。

理论 m/z 约定（含电荷与电子质量）::

    mz = (multimer * neutral_mass + Σ(sign * count * atom_mass) - z * m_e) / |z|

质谱理论误差统一定义为 ``(query_mz - theoretical_mz)/theoretical_mz*1e6``，
分母是理论质量，不能替换为库记录值或 query。

本模块不 import step10/reference_library，可安全被两者在顶层导入。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

__all__ = [
    "ELECTRON_MASS",
    "AdductResult",
    "FormulaResult",
    "TheoreticalPrecursor",
    "parse_adduct",
    "parse_formula",
    "ppm_error",
    "theoretical_precursor_mz",
    "validate_ppm_tolerance",
]

#: 电子质量（u）。
ELECTRON_MASS = 0.000548579909

#: 元素单同位素质量（u）。这是安全子集，不穷举周期表。
_MONOISOTOPIC_MASSES: dict[str, float] = {
    "H": 1.0078250319,
    "Li": 7.01600455,
    "B": 11.0093055,
    "C": 12.0,
    "N": 14.0030740052,
    "O": 15.9949146221,
    "F": 18.99840320,
    "Na": 22.98976928,
    "Mg": 23.98504170,
    "Al": 26.98153863,
    "Si": 27.97692653,
    "P": 30.97376151,
    "S": 31.97207069,
    "Cl": 34.96885268,
    "K": 38.96370649,
    "Ca": 39.96259098,
    "Mn": 54.93804510,
    "Fe": 55.93493750,
    "Co": 58.93319500,
    "Ni": 57.93534290,
    "Cu": 62.92959750,
    "Zn": 63.92914220,
    "As": 74.92159650,
    "Se": 79.91652180,
    "Br": 78.91833710,
    "Rb": 84.91178970,
    "Sr": 87.90561250,
    "Mo": 97.90540780,
    "Ag": 106.90509700,
    "I": 126.90447300,
    "Cs": 132.90545190,
    "Ba": 137.90524720,
    "Sn": 119.90219660,
}

# 视为「1 价正电荷载体」的修饰（NH4 为 N+H4）。用于裸/缺电荷方言的电荷推断，
# 避免把 M+H-H2O 这类净质量为负的合理加合物误判为负离子。
_CHARGE_CARRIER_1 = (
    {"H": 1},
    {"Na": 1},
    {"K": 1},
    {"Li": 1},
    {"Ag": 1},
    {"Cs": 1},
    {"Rb": 1},
    {"N": 1, "H": 4},  # NH4
)

_FORMULA_TOKEN = re.compile(r"([A-Z][a-z]?)([0-9]*)")
_ADDUCT_BRACKET = re.compile(r"^\[(?P<inner>.+)\](?P<rest>.*)$")
_ADDUCT_MULTIMER = re.compile(r"^(?P<multimer>[0-9]*)M(?P<mods>.*)$")
_ADDUCT_MOD = re.compile(r"(?P<sign>[+-])(?P<body>[0-9]*[A-Za-z][A-Za-z0-9]*)")
_ADDUCT_CHARGE = re.compile(r"^(?P<before>[0-9]*)(?P<sign>[+-])(?P<after>[0-9]*)$")
_MOD_BODY = re.compile(r"^(?P<mult>[0-9]*)(?P<formula>.+)$")


@dataclass(frozen=True)
class FormulaResult:
    """中性分子式解析结果。``ok=False`` 时 ``mass`` 为 None、``reason`` 非空。"""

    ok: bool
    mass: float | None
    formula: str
    reason: str = ""


@dataclass(frozen=True)
class AdductResult:
    """adduct 解析结果；``ok=True`` 时 charge/multimer/mod_delta/normalized 有效。"""

    ok: bool
    charge: int | None
    multimer: int
    mod_delta: float
    adduct: str
    reason: str = ""
    normalized: str = ""


@dataclass(frozen=True)
class TheoreticalPrecursor:
    """显式 formula+adduct 的理论前体结果。

    ``status`` 取 ``"verified"``（可计算，质量可行）或 ``"unverified"``（不可计算，
    原因见 ``reason``）。``adduct`` 保留原文，``normalized_adduct`` 为规范化写法。
    质量可行只说明质量可行，不排除异构体/共隔离/库元数据错误。
    """

    status: str
    theoretical_mz: float | None
    charge: int | None
    adduct: str
    formula: str
    reason: str = ""
    normalized_adduct: str = ""


def _formula_elements(text: str) -> tuple[dict[str, int] | None, str]:
    """解析简单元素计数；不支持方括号/同位素/电荷与未知元素。"""
    if not text:
        return None, "empty formula"
    counts: dict[str, int] = {}
    position = 0
    for match in _FORMULA_TOKEN.finditer(text):
        if match.start() != position:
            return None, f"unsupported formula segment {text[position:match.start()]!r}"
        symbol = match.group(1)
        if symbol not in _MONOISOTOPIC_MASSES:
            return None, f"unknown element {symbol!r}"
        count_text = match.group(2)
        count = int(count_text) if count_text else 1
        if count <= 0:
            return None, f"non-positive count for {symbol}"
        counts[symbol] = counts.get(symbol, 0) + count
        position = match.end()
    if not counts or position != len(text):
        return None, f"formula {text!r} not fully parseable"
    return counts, ""


def _formula_mass(text: str) -> tuple[float | None, str]:
    counts, reason = _formula_elements(text)
    if counts is None:
        return None, reason
    return sum(_MONOISOTOPIC_MASSES[symbol] * count for symbol, count in counts.items()), ""


def _charge_contribution(sign: int, elements: dict[str, int], count: int) -> int:
    """修饰对电荷的贡献：H±/碱金属/NH4 计 1 价，其余中性修饰计 0。"""
    for carrier in _CHARGE_CARRIER_1:
        if elements == carrier:
            if sign > 0:
                return count
            return -count if carrier == {"H": 1} else 0
    return 0


def _charge_suffix(charge: int) -> str:
    sign = "+" if charge > 0 else "-"
    return sign if abs(charge) == 1 else f"{abs(charge)}{sign}"


def _adduct_fail(adduct: str, reason: str) -> AdductResult:
    return AdductResult(False, None, 1, 0.0, adduct, reason, "")


def parse_formula(formula: str) -> FormulaResult:
    """解析显式中性分子式；括号/同位素/带电荷/未知元素返回 ``ok=False``。"""
    text = (formula or "").strip()
    if not text:
        return FormulaResult(False, None, "", "empty formula")
    if any(ch in text for ch in "[](){}"):
        return FormulaResult(
            False, None, text, "unsupported formula syntax (brackets/parentheses/isotopes)"
        )
    if any(ch in text for ch in "+-·."):
        return FormulaResult(
            False, None, text, "formula carries charge/radical/hydrate; neutral formula required"
        )
    mass, reason = _formula_mass(text)
    if mass is None:
        return FormulaResult(False, None, text, reason)
    return FormulaResult(True, mass, text, "")


def _parse_charge_suffix(rest: str, adduct: str) -> tuple[int | None, str]:
    """解析末尾电荷后缀（可带自由基点）。返回 (charge or None, error)。"""
    radical = rest.endswith((".", "·"))
    charge_part = rest[:-1] if radical else rest
    charge_part = charge_part.strip()
    if not charge_part:
        return None, ""
    match = _ADDUCT_CHARGE.match(charge_part)
    if match is None:
        return None, f"unsupported charge suffix {rest!r}"
    before, sign_text, after = match.group("before"), match.group("sign"), match.group("after")
    if before and after:
        return None, f"ambiguous charge {charge_part!r}"
    digits = before or after
    magnitude = int(digits) if digits else 1
    if magnitude <= 0:
        return None, "non-positive charge"
    return (magnitude if sign_text == "+" else -magnitude), ""


def parse_adduct(adduct: str, *, ionmode: str = "") -> AdductResult:
    """解析显式 adduct（含真实库 ``M+H`` 等方言）；不猜 H+、不虚构极性。

    ``ionmode`` 为库里显式声明的极性（positive/negative）；缺失电荷的方言必须
    依赖它推断单电荷，否则返回 ``unverified``。
    """
    text = (adduct or "").strip()
    if not text:
        return _adduct_fail("", "empty adduct")
    normalized_mode = (ionmode or "").strip().lower()
    if normalized_mode.startswith("pos"):
        mode_sign = 1
    elif normalized_mode.startswith("neg"):
        mode_sign = -1
    else:
        mode_sign = 0

    explicit_charge: int | None = None
    if text.startswith("["):
        bracket = _ADDUCT_BRACKET.match(text)
        if bracket is None:
            return _adduct_fail(text, "unbalanced brackets in adduct")
        core = bracket.group("inner")
        explicit_charge, charge_error = _parse_charge_suffix(bracket.group("rest"), text)
        if charge_error:
            return _adduct_fail(text, charge_error)
    else:
        core = text

    multimer_match = _ADDUCT_MULTIMER.match(core)
    if multimer_match is None:
        return _adduct_fail(text, "adduct must contain an M term")
    multimer_text = multimer_match.group("multimer")
    multimer = int(multimer_text) if multimer_text else 1
    if multimer <= 0:
        return _adduct_fail(text, "non-positive multimer")
    mods_text = multimer_match.group("mods")

    delta = 0.0
    charge_hint = 0
    consumed = 0
    for mod in _ADDUCT_MOD.finditer(mods_text):
        if mod.start() != consumed:
            return _adduct_fail(text, f"unsupported adduct segment {mods_text[consumed:mod.start()]!r}")
        consumed = mod.end()
        mod_sign = 1 if mod.group("sign") == "+" else -1
        body_match = _MOD_BODY.match(mod.group("body"))
        if body_match is None:
            return _adduct_fail(text, f"unsupported adduct modifier {mod.group('body')!r}")
        mult_text = body_match.group("mult")
        mult = int(mult_text) if mult_text else 1
        if mult <= 0:
            return _adduct_fail(text, f"non-positive modifier count in {mod.group('body')!r}")
        body_formula = body_match.group("formula")
        if body_formula == "e":
            # 显式 ±e 与末尾电荷并用会产生电子双扣歧义 → 安全拒绝
            return _adduct_fail(
                text, "explicit electron modifier is unsupported (ambiguous electron accounting)"
            )
        body_mass, reason = _formula_mass(body_formula)
        if body_mass is None:
            return _adduct_fail(text, reason)
        elements, element_reason = _formula_elements(body_formula)
        if elements is None:
            return _adduct_fail(text, element_reason)
        delta += mod_sign * mult * body_mass
        charge_hint += _charge_contribution(mod_sign, elements, mult)
    if consumed != len(mods_text):
        return _adduct_fail(text, f"unsupported adduct segment {mods_text[consumed:]!r}")

    if explicit_charge is not None:
        if charge_hint != 0 and abs(charge_hint) != abs(explicit_charge):
            return _adduct_fail(
                text,
                f"declared charge {explicit_charge:+d} inconsistent with modifier charge {charge_hint:+d}",
            )
        if charge_hint != 0 and (charge_hint > 0) != (explicit_charge > 0):
            return _adduct_fail(
                text,
                f"declared charge sign inconsistent with modifier charge {charge_hint:+d}",
            )
        charge = explicit_charge
    else:
        if mode_sign == 0:
            return _adduct_fail(
                text, "ion mode is required to interpret an adduct that omits an explicit charge"
            )
        if charge_hint == 0:
            return _adduct_fail(text, "cannot infer charge from adduct modifiers")
        if abs(charge_hint) != 1:
            # 声明式方言只解释单电荷；多电荷必须显式写末尾电荷（如 [M+2H]2+）。
            return _adduct_fail(
                text,
                "only single-charge adduct dialects are supported without an explicit charge",
            )
        if (charge_hint > 0) != (mode_sign > 0):
            return _adduct_fail(
                text, f"adduct charge {charge_hint:+d} conflicts with ion mode {normalized_mode!r}"
            )
        charge = charge_hint

    multimer_label = "" if multimer == 1 else str(multimer)
    normalized = f"[{multimer_label}M{mods_text}]{_charge_suffix(charge)}"
    return AdductResult(True, charge, multimer, delta, text, "", normalized)


def theoretical_precursor_mz(
    formula: str,
    adduct: str,
    *,
    ionmode: str = "",
) -> TheoreticalPrecursor:
    """由显式 formula+adduct 计算理论 m/z；任何不确定都返回 ``unverified``。"""
    formula_result = parse_formula(formula)
    if not formula_result.ok or formula_result.mass is None:
        return TheoreticalPrecursor(
            "unverified", None, None, (adduct or "").strip(), formula_result.formula,
            formula_result.reason,
        )
    adduct_result = parse_adduct(adduct, ionmode=ionmode)
    if not adduct_result.ok or adduct_result.charge is None:
        return TheoreticalPrecursor(
            "unverified", None, None, adduct_result.adduct, formula_result.formula,
            adduct_result.reason, adduct_result.normalized,
        )
    normalized_mode = (ionmode or "").strip().lower()
    if normalized_mode.startswith("pos") and adduct_result.charge < 0:
        return TheoreticalPrecursor(
            "unverified", None, adduct_result.charge, adduct_result.adduct,
            formula_result.formula, "adduct charge conflicts with positive ion mode",
            adduct_result.normalized,
        )
    if normalized_mode.startswith("neg") and adduct_result.charge > 0:
        return TheoreticalPrecursor(
            "unverified", None, adduct_result.charge, adduct_result.adduct,
            formula_result.formula, "adduct charge conflicts with negative ion mode",
            adduct_result.normalized,
        )
    denominator = abs(adduct_result.charge)
    theoretical = (
        adduct_result.multimer * formula_result.mass
        + adduct_result.mod_delta
        - adduct_result.charge * ELECTRON_MASS
    ) / denominator
    if not math.isfinite(theoretical) or theoretical <= 0.0:
        return TheoreticalPrecursor(
            "unverified", None, adduct_result.charge, adduct_result.adduct,
            formula_result.formula, "computed theoretical m/z is not finite/positive",
            adduct_result.normalized,
        )
    return TheoreticalPrecursor(
        "verified", theoretical, adduct_result.charge, adduct_result.adduct,
        formula_result.formula, "", adduct_result.normalized,
    )


def ppm_error(query_mz: Any, theoretical_mz: Any) -> float | None:
    """统一理论误差 ``(query-theory)/theory*1e6``；无效输入返回 None。"""
    if isinstance(query_mz, bool) or not isinstance(query_mz, (int, float)):
        return None
    if isinstance(theoretical_mz, bool) or not isinstance(theoretical_mz, (int, float)):
        return None
    query = float(query_mz)
    theory = float(theoretical_mz)
    if not math.isfinite(query) or not math.isfinite(theory) or query <= 0.0 or theory <= 0.0:
        return None
    return (query - theory) / theory * 1e6


def validate_ppm_tolerance(value: Any) -> float:
    """校验 ppm 门槛：有限且 ``0 < ppm < 1e6``（即 ``0 < p < 1``）。bool 不算 1。"""
    if value is None or isinstance(value, bool):
        raise ValueError("ppm tolerance must be a finite number in (0, 1e6)")
    if not isinstance(value, (int, float)):
        raise ValueError("ppm tolerance must be a finite number in (0, 1e6)")
    ppm = float(value)
    if not math.isfinite(ppm) or ppm <= 0.0 or ppm >= 1e6:
        raise ValueError("ppm tolerance must be a finite number in (0, 1e6)")
    return ppm
