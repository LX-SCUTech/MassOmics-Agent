"""MSP 参考谱解析与多库来源元数据。"""

import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass
class _Spectrum:
    """参考谱的峰列表、前体信息与来源记录。"""

    feature_id: str
    precursor_mz: float | None
    peaks: list[tuple[float, float]]
    name: str = ""
    inchi_key: str = ""
    smiles: str = ""
    formula: str = ""
    ionmode: str = ""
    # manifest 多谱库模式附加字段：
    #   library   —— 来源库 id（manifest libraries[].id）
    #   accession —— 原始 accession（ACCESSION / DB# / origin 等头字段）
    #   sources   —— 全部来源的 JSON 列表（完全重复合并时保留）
    #   ms_level / ionization / instrument —— 用于显式排除 GC/EI/non-MS2
    #     （ionization 取 IONIZATION/IONIZATION MODE；instrument 取
    #      INSTRUMENTTYPE/INSTRUMENT/INSTRUMENT TYPE 等头字段）
    library: str = ""
    accession: str = ""
    sources: str = ""
    ms_level: int | None = None
    ionization: str = ""
    instrument: str = ""
    # 显式化学质量元数据（D5 §9.1）。全部带默认值并追加在末尾，保持既有位置参数
    # 构造不变。参考谱库由 MSP 的 FORMULA/PRECURSORTYPE|ADDUCT
    # 与原始前体文本填入。缺失 adduct 不猜 H+，交给 precursor_chemistry 返回 unverified。
    adduct: str = ""
    charge: str = ""
    precursor_mz_text: str = ""
    # 同谱 formula/adduct 冲突（manifest 去重检测）：保留 distinct 但标 unknown，
    # 不可分别按 query 择优当可靠证据。
    metadata_conflict: bool = False
    metadata_conflict_reason: str = ""


def _normalize_ionmode(value: str) -> str:
    """MSP IONMODE 头归一化：'Positive'/'positive'/'P' → 'positive'；
    'Negative'/'negative'/'N' → 'negative'；其余原样返回。"""
    v = value.strip().lower()
    if v.startswith("pos") or v == "p":
        return "positive"
    if v.startswith("neg") or v == "n":
        return "negative"
    return value.strip()


def _parse_ms_level(value: str) -> int | None:
    """解析 MSP MSLEVEL / MS LEVEL 头：'2' / 'MS2' → 2；不可解析返回 None。"""
    text = value.strip().lower()
    if text.startswith("ms"):
        text = text[2:]
    try:
        level = Decimal(text)
    except InvalidOperation:
        return None
    # 用十进制原值判断，避免浮点舍入将小数变成 MS2。限制指数以免展开超大整数。
    if not level.is_finite() or level.adjusted() > 308 or level != level.to_integral_value():
        return None
    return int(level)


def _comment_accession(value: str) -> str:
    """从 MSP Comment 头中提取 accession 类子字段（DB#= / accession= / origin=）。"""
    for part in value.split(";"):
        key, sep, sub = part.partition("=")
        if not sep:
            continue
        if key.strip().lower() in ("db#", "accession", "origin", "library"):
            sub = sub.strip()
            if sub:
                return sub
    return ""


def _parse_msp(path: str, stats: dict[str, int] | None = None) -> list[_Spectrum]:
    """纯 Python 解析 MSP：提取 NAME / PRECURSORMZ|PEPMASS / Num Peaks / 峰列表。

    同时解析参考库化合物元数据头（INCHIKEY|InChIKey / SMILES / FORMULA|Formula /
    IONMODE|Ion_mode|IonMode / IONIZATION|Ionization Mode /
    INSTRUMENTTYPE|Instrument|Instrument Type），大小写与命名变体兼容 GNPS、
    MoNA 与 GC/EI 库方言，落入 _Spectrum 元数据字段（供 manifest 的类型过滤；
    ionization/instrument 不进入结果 CSV）。

    D5 §9.1：同时读取显式 PRECURSORTYPE|ADDUCT（保留原文，缺失不猜 H+）、
    CHARGE 原文与 PrecursorMZ/PEPMASS 原始文本，供 precursor_chemistry 判定质量
    证据；不把 CHARGE 当完整 adduct。

    非有限（nan/inf）前体按缺失处理、非有限峰直接丢弃。传入 stats 时记录计数
    （``non_finite_precursors`` / ``non_finite_peaks``）。

    stats 非 None 时记录解析统计：``empty_peaks`` 为有内容但无有效峰而被丢弃的
    谱块数（manifest 审计的「无效谱计数」）。
    """
    spectra: list[_Spectrum] = []
    cur_name = ""
    cur_precursor: float | None = None
    cur_precursor_text = ""
    cur_peaks: list[tuple[float, float]] = []
    cur_inchi_key = ""
    cur_smiles = ""
    cur_formula = ""
    cur_ionmode = ""
    cur_accession = ""
    cur_ms_level: int | None = None
    cur_ionization = ""
    cur_instrument = ""
    cur_adduct = ""
    cur_charge = ""
    in_peaks = False

    def flush() -> None:
        nonlocal cur_name, cur_precursor, cur_precursor_text, cur_peaks, in_peaks
        nonlocal cur_inchi_key, cur_smiles, cur_formula, cur_ionmode
        nonlocal cur_accession, cur_ms_level, cur_ionization, cur_instrument
        nonlocal cur_adduct, cur_charge
        if cur_peaks:
            spectra.append(
                _Spectrum(
                    cur_name or f"spec_{len(spectra)}",
                    cur_precursor,
                    cur_peaks,
                    cur_name,
                    cur_inchi_key,
                    cur_smiles,
                    cur_formula,
                    cur_ionmode,
                    accession=cur_accession,
                    ms_level=cur_ms_level,
                    ionization=cur_ionization,
                    instrument=cur_instrument,
                    adduct=cur_adduct,
                    charge=cur_charge,
                    precursor_mz_text=cur_precursor_text,
                )
            )
        elif stats is not None and (
            cur_name or cur_precursor is not None or cur_inchi_key
            or cur_smiles or cur_formula or cur_ionmode or cur_ionization
            or cur_instrument or cur_adduct or cur_charge
        ):
            stats["empty_peaks"] = stats.get("empty_peaks", 0) + 1
        cur_name = ""
        cur_precursor = None
        cur_precursor_text = ""
        cur_peaks = []
        cur_inchi_key = ""
        cur_smiles = ""
        cur_formula = ""
        cur_ionmode = ""
        cur_accession = ""
        cur_ms_level = None
        cur_ionization = ""
        cur_instrument = ""
        cur_adduct = ""
        cur_charge = ""
        in_peaks = False

    with open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(("Name:", "NAME:")):
                flush()
                cur_name = line.split(":", 1)[1].strip()
                in_peaks = False
            elif line.lower().startswith(("precursormz:", "pepmass:")):
                cur_precursor_text = line.split(":", 1)[1].strip()
                try:
                    precursor_value: float | None = float(cur_precursor_text.split()[0])
                except (ValueError, IndexError):
                    precursor_value = None
                if precursor_value is not None and not math.isfinite(precursor_value):
                    # 非有限前体（nan/inf）一律按缺失处理并计入审计
                    if stats is not None:
                        stats["non_finite_precursors"] = stats.get("non_finite_precursors", 0) + 1
                    precursor_value = None
                cur_precursor = precursor_value
            elif line.lower().startswith("num peaks:"):
                in_peaks = True
            elif not in_peaks and ":" in line:
                key, _, value = line.partition(":")
                key_low = key.strip().lower()
                if key_low in ("inchi key", "inchikey", "inchi_key"):
                    cur_inchi_key = value.strip()
                elif key_low == "smiles":
                    cur_smiles = value.strip()
                elif key_low in ("formula",):
                    cur_formula = value.strip()
                elif key_low in ("ionmode", "ion mode", "ion_mode"):
                    cur_ionmode = _normalize_ionmode(value)
                elif key_low in ("accession", "db#", "database id", "spectrum id", "spectrumid", "origin"):
                    cur_accession = value.strip()
                elif key_low in ("mslevel", "ms level", "ms_level"):
                    cur_ms_level = _parse_ms_level(value)
                elif key_low in ("ionization", "ionization mode", "ionization_mode"):
                    cur_ionization = value.strip()
                elif key_low in (
                    "precursortype",
                    "precursor type",
                    "precursor_type",
                    "adduct",
                    "iontype",
                    "ion type",
                    "ion_type",
                ):
                    cur_adduct = value.strip()
                elif key_low in ("charge", "charges", "charge state", "charge_state"):
                    # CHARGE 只是电荷文本；是否可作 adduct 由显式 PRECURSORTYPE/ADDUCT 决定
                    cur_charge = value.strip()
                elif key_low in (
                    "instrumenttype",
                    "instrument type",
                    "instrument_type",
                    "instrument",
                ):
                    # GC/EI 库常只在 INSTRUMENT(TYPE) 头标注离子化方式，参与类型判断
                    cur_instrument = (cur_instrument + " " + value.strip()).strip()
                elif key_low == "comment":
                    comment_accession = _comment_accession(value)
                    if comment_accession:
                        cur_accession = comment_accession
            elif in_peaks:
                parts = line.split()
                if len(parts) >= 2:
                    try:
                        mz = float(parts[0])
                        intensity = float(parts[1])
                    except ValueError:
                        continue
                    if not (math.isfinite(mz) and math.isfinite(intensity)):
                        # 非有限峰（nan/inf）不计入，并在 audit 中留痕
                        if stats is not None:
                            stats["non_finite_peaks"] = stats.get("non_finite_peaks", 0) + 1
                        continue
                    if mz > 0 and intensity > 0:
                        cur_peaks.append((mz, intensity))
    flush()
    return spectra
