# step10 谱库匹配：7 个 library_match_* 算法工具
# GNPS 谱库余弦匹配（spectral_annotation）已随 M17 迁出至 src/tools/GNPS.py（GNPS 软件平台族）。
# ruff: noqa: E501  # 内嵌 R 脚本 f-string 长行（legacy 限流，仅豁免行长度）
import bisect
import json
import math
import os
import pickle
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pandas as pd

from src.tools.precursor_chemistry import theoretical_precursor_mz, validate_ppm_tolerance

# =====================================================================
# 谱库匹配算法工具（T9.10.3 ~ T9.10.10）
#   7 个 library_match_* 算法工具 + 统一回退策略（T9.10.10）。
#   官方规范对齐：本文件按 temporary_script/step10_official_audit/ 三份审计报告
#   （audit_01_classic_algorithms / audit_02_matchms_ecosystem / audit_03_blink_msbert）
#   逐差距编号（CS/JS/SE/S2V/M2D/BLK/MSB）修正，公式与 API 出处见各函数 docstring。
#
#   输入：input_dir 含 differential_spectra.mgf（查询谱）+
#         differential_feature_table.csv；参考谱库经 reference_path 配置。
#   输出：<工具名>_result.csv（D23 命名），列含 feature_id / match / score 等；
#         另写 <工具名>_mode.txt 显式记录实际所用匹配模式。
#   回退约定（FR-T4 / T9.10.10）：权重/模型不可得时统一回退经典算法
#         （cosine 或 spectral_entropy），实际模式写入结果 CSV 与 mode.txt，
#         工具始终可运行，不做静默降级。
#
#   7 个工具、默认参数与官方出处（mz_tol_da 均按审计统一为 0.02 Da）：
#     library_match_cosine           —— modified cosine；Watrous 2012 PNAS
#                                        doi:10.1073/pnas.1203689109 + GNPS
#                                        spectrum_alignment.py；intensity_power
#                                        默认 0.5（sqrt 变换，CS1）；0.02 Da 对标
#                                        GNPS 高分辨推荐值（官方低分辨默认 0.5 Da，CS4）
#     library_match_jaccard          —— 容差 Jaccard（带容差谱级 Jaccard 无统一官方
#                                        出处，官方仅 matchms IntersectMz 无容差语义；
#                                        JS6）；intensity_power 仅保留签名不再生效（JS3）
#     library_match_spectral_entropy —— Li 2021 Nat. Methods
#                                        doi:10.1038/s41592-021-01231-y + ms_entropy
#                                        1.5.0；加权默认 weighted=True（SE6），
#                                        noise_threshold=0.01（SE3）
#     library_match_spec2vec         —— Huber 2021 Nat. Mach. Intell.
#                                        doi:10.1038/s42256-020-00234-6；官方预处理链
#                                        + 归一化（S2V-1/2），allowed_missing_percentage
#                                        默认 10.0（S2V-3）
#     library_match_ms2deepscore     —— Huber 2021 J. Cheminform.
#                                        doi:10.1186/s13321-021-00558-4；官方权重为
#                                        dual-mode 单 .pt（M2D-1/2）
#     library_match_blink            —— REM-BLINK 官方仓库 Philipbear/blink（BLK-1）；
#                                        BLK-7 离子模式参考库过滤未实现（docstring 记录局限）
#     library_match_msbert           —— Lai 2024 Anal. Chem.
#                                        doi:10.1021/acs.analchem.4c02426（MSB-2/3/5）
# =====================================================================


@dataclass
class _Spectrum:
    """轻量谱图数据结构（m/z + 强度峰列表 + 参考库元数据）。

    元数据字段（inchi_key/smiles/formula/ionmode）供 MSP 参考谱库解析携带
    （GNPS/MoNA 库头字段：INCHIKEY/SMILES/FORMULA/IONMODE），落入结果 CSV
    供下游定性使用；MGF 查询谱无这些字段（保持默认空串）。
    """

    feature_id: str
    precursor_mz: float | None
    peaks: list[tuple[float, float]]
    name: str = ""
    inchi_key: str = ""
    smiles: str = ""
    formula: str = ""
    ionmode: str = ""
    # manifest 多谱库模式附加字段（单文件 MSP/MGF 查询谱默认空，不进入 plain 结果列）：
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
    # 构造不变：query MGF 默认空串；参考谱库由 MSP 的 FORMULA/PRECURSORTYPE|ADDUCT
    # 与原始前体文本填入。缺失 adduct 不猜 H+，交给 precursor_chemistry 返回 unverified。
    adduct: str = ""
    charge: str = ""
    precursor_mz_text: str = ""
    # 同谱 formula/adduct 冲突（manifest 去重检测）：保留 distinct 但标 unknown，
    # 不可分别按 query 择优当可靠证据。
    metadata_conflict: bool = False
    metadata_conflict_reason: str = ""


def _parse_mgf(path: str) -> list[_Spectrum]:
    """纯 Python 解析 MGF：优先 FEATURE_ID，其次 TITLE、SCANS。

    D5 §9.1：读取 IONMODE 与 CHARGE（原样保留为文本；**不**把 CHARGE 当作完整
    adduct），以及显式 ADDUCT/PRECURSORTYPE 头与原始 PEPMASS 文本。
    """
    spectra: list[_Spectrum] = []
    cur_feature = ""
    cur_title = ""
    cur_scans = ""
    cur_precursor: float | None = None
    cur_precursor_text = ""
    cur_peaks: list[tuple[float, float]] = []
    cur_ionmode = ""
    cur_charge = ""
    cur_adduct = ""
    with open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            low = line.lower()
            if low.startswith("begin ions"):
                cur_feature = ""
                cur_title = ""
                cur_scans = ""
                cur_precursor = None
                cur_precursor_text = ""
                cur_peaks = []
                cur_ionmode = ""
                cur_charge = ""
                cur_adduct = ""
            elif low.startswith("title="):
                cur_title = line.split("=", 1)[1].strip()
            elif low.startswith("feature_id="):
                cur_feature = line.split("=", 1)[1].strip()
            elif low.startswith("scans="):
                cur_scans = line.split("=", 1)[1].strip()
            elif low.startswith("pepmass="):
                cur_precursor_text = line.split("=", 1)[1].strip()
                try:
                    cur_precursor = float(cur_precursor_text.split()[0])
                except (ValueError, IndexError):
                    cur_precursor = None
            elif low.startswith("ionmode="):
                cur_ionmode = _normalize_ionmode(line.split("=", 1)[1].strip())
            elif low.startswith("charge="):
                # MGF CHARGE 只是电荷文本，不是完整 adduct；保留原文供审计
                cur_charge = line.split("=", 1)[1].strip()
            elif low.startswith(("adduct=", "precursortype=")):
                cur_adduct = line.split("=", 1)[1].strip()
            elif low.startswith("end ions"):
                spectra.append(
                    _Spectrum(
                        cur_feature or cur_title or cur_scans or f"spec_{len(spectra)}",
                        cur_precursor,
                        cur_peaks,
                        ionmode=cur_ionmode,
                        adduct=cur_adduct,
                        charge=cur_charge,
                        precursor_mz_text=cur_precursor_text,
                    )
                )
            else:
                parts = line.split()
                if len(parts) >= 2:
                    try:
                        mz = float(parts[0])
                        intensity = float(parts[1])
                    except ValueError:
                        continue
                    if mz > 0 and intensity > 0:
                        cur_peaks.append((mz, intensity))
    return spectra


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
        return int(float(text))
    except (TypeError, ValueError):
        return None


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

    非有限（nan/inf）前体按缺失处理、非有限峰直接丢弃，并在 stats 中留痕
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
                if stats is not None and precursor_value is not None and not math.isfinite(precursor_value):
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
                    if stats is not None and not (math.isfinite(mz) and math.isfinite(intensity)):
                        # 非有限峰（nan/inf）不计入，并在 audit 中留痕
                        if stats is not None:
                            stats["non_finite_peaks"] = stats.get("non_finite_peaks", 0) + 1
                        continue
                    if mz > 0 and intensity > 0:
                        cur_peaks.append((mz, intensity))
    flush()
    return spectra


def _load_spectra_auto(path: str) -> list[_Spectrum]:
    """按扩展名自动选择 MGF/MSP 解析器。"""
    if os.path.splitext(path)[1].lower() == ".mgf":
        return _parse_mgf(path)
    return _parse_msp(path)


def _builtin_reference() -> list[_Spectrum]:
    """内置小参考谱库（常见代谢物 MS/MS 近似谱）。

    当未提供任何参考谱库时用于保持工具可运行，匹配结果仅供参考。
    """
    return [
        _Spectrum("ref_valine", 118.0863, [(55.05, 30), (72.08, 100), (118.09, 20)], "valine"),
        _Spectrum("ref_leucine", 132.1019, [(44.05, 30), (69.07, 20), (86.10, 100)], "leucine"),
        _Spectrum("ref_phenylalanine", 166.0863, [(77.04, 20), (91.05, 40), (103.05, 30), (120.08, 100)], "phenylalanine"),
        _Spectrum("ref_tryptophan", 205.0972, [(77.04, 10), (118.07, 30), (146.06, 40), (159.09, 20), (188.07, 100)], "tryptophan"),
        _Spectrum("ref_histidine", 156.0768, [(83.06, 30), (93.05, 15), (110.07, 100), (156.08, 20)], "histidine"),
        _Spectrum("ref_malic_acid", 133.0137, [(71.01, 40), (73.03, 30), (115.00, 100)], "malic_acid"),
        _Spectrum("ref_citric_acid", 191.0192, [(85.03, 40), (87.01, 30), (111.01, 40), (129.02, 30), (173.01, 20)], "citric_acid"),
        _Spectrum("ref_adenine", 136.0618, [(94.04, 30), (119.04, 60), (136.06, 100)], "adenine"),
    ]


def _load_reference_spectra(reference_path: str | None, input_dir: str) -> tuple[list[_Spectrum], str]:
    """加载参考谱库。

    搜索顺序：
      1. reference_path 显式指定（存在性校验）
      2. input_dir 下的 reference_library.msp / .mgf
      3. 内置小样本（含明确告警，保证工具始终可运行）

    返回 (参考谱列表, 参考源描述字符串)。
    """
    if reference_path:
        if not os.path.isfile(reference_path):
            raise FileNotFoundError(f"参考谱库文件不存在: {reference_path}")
        refs = _load_spectra_auto(reference_path)
        if not refs:
            raise RuntimeError(f"参考谱库文件未解析出谱图: {reference_path}")
        return refs, reference_path

    for candidate in ("reference_library.msp", "reference_library.mgf", "library_reference.msp"):
        path = os.path.join(input_dir, candidate)
        if os.path.isfile(path):
            refs = _load_spectra_auto(path)
            if refs:
                return refs, path

    builtin = _builtin_reference()
    print(
        f"  [WARNING] 未提供参考谱库（reference_path 缺省），使用内置小样本 "
        f"({len(builtin)} 条），匹配结果仅供参考。"
    )
    return builtin, "builtin_sample"


def _repo_root() -> str:
    """返回仓库根目录（本文件位于 src/tools/ 下）。"""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")


def _is_manifest_reference(reference_path: str | None) -> bool:
    """reference_path 是否为多谱库 manifest（.json）；不在此处 import helper，
    避免 step10 <-> reference_library 循环 import（helper 在运行期惰性加载）。"""
    return bool(reference_path) and str(reference_path).lower().endswith(".json")


def _first_existing(paths: list[str]) -> str | None:
    for path in paths:
        if os.path.exists(path):
            return path
    return None


# ---------------------- 相似度函数（纯 Python） ----------------------

def _match_candidates(
    peaks_a: list[tuple[float, float]],
    peaks_b: list[tuple[float, float]],
    mz_tol_da: float,
    weight_a: list[float] | None = None,
    weight_b: list[float] | None = None,
    shifts: list[float] | None = None,
) -> list[tuple[float, int, int]]:
    """收集全部容差窗口候选匹配（CS2/CS5）。

    对齐 GNPS find_match_peaks_efficient（spectrum_alignment.py:29-47）：对 a 侧
    每个峰，在按 m/z 升序排序的 b 侧峰列表上，用 stdlib bisect 找
    [mz - shift - tol - 1e-6, mz - shift + tol + 1e-6] 窗口内全部候选
    （adj_tolerance = tol + 1e-6，规避浮点边界，CS5）；shifts 支持多位移并集
    （GNPS score_alignment 的零位移 + 位移匹配并集，:95-110）。
    候选权重 = weight_a[i] * weight_b[j]（GNPS alignment_to_match :69-77）；
    权重缺省取 1.0（二元集合语义，供 jaccard 使用）。
    返回 [(权重积, a 索引, b 索引), ...]，按权重积降序。
    """
    if mz_tol_da <= 0 or not peaks_a or not peaks_b:
        return []
    adj_tolerance = mz_tol_da + 1e-6  # CS5
    shift_list = shifts if shifts is not None else [0.0]
    order_b = sorted(range(len(peaks_b)), key=lambda j: peaks_b[j][0])
    b_mz = [peaks_b[j][0] for j in order_b]
    w_a = weight_a if weight_a is not None else [1.0] * len(peaks_a)
    w_b = weight_b if weight_b is not None else [1.0] * len(peaks_b)
    candidates: list[tuple[float, int, int]] = []
    for i, (mz_a, intensity_a) in enumerate(peaks_a):
        if mz_a <= 0 or intensity_a <= 0 or w_a[i] == 0.0:
            continue
        for shift in shift_list:
            lo = bisect.bisect_left(b_mz, mz_a - shift - adj_tolerance)
            hi = bisect.bisect_right(b_mz, mz_a - shift + adj_tolerance)
            for jj in range(lo, hi):
                j = order_b[jj]
                if peaks_b[j][1] <= 0 or w_b[j] == 0.0:
                    continue
                candidates.append((w_a[i] * w_b[j], i, j))
    candidates.sort(key=lambda t: t[0], reverse=True)
    return candidates


def _greedy_one_to_one(candidates: list[tuple[float, int, int]]) -> list[tuple[int, int]]:
    """按权重积降序贪心一对一选取匹配对（CS2/JS4）。

    对齐 GNPS score_alignment（:110-125）与 matchms score_best_matches
    （spectrum_similarity_functions.py:96-103）：每个峰至多匹配一次。
    返回匹配峰对 (a 索引, b 索引) 列表。
    """
    used_a: set[int] = set()
    used_b: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _weight, i, j in candidates:
        if i in used_a or j in used_b:
            continue
        used_a.add(i)
        used_b.add(j)
        pairs.append((i, j))
    return pairs


def _find_matching_peak_pairs(
    peaks_a: list[tuple[float, float]],
    peaks_b: list[tuple[float, float]],
    mz_tol_da: float,
    weight_a: list[float] | None = None,
    weight_b: list[float] | None = None,
    shift: float = 0.0,
) -> list[tuple[int, int]]:
    """容差窗口贪心一对一峰匹配内核（CS2/JS2/SE5）。

    排序 m/z 数组 + stdlib bisect 找 [mz-tol-1e-6, mz+tol+1e-6] 窗口候选
    （参照 GNPS find_match_peaks_efficient），按权重积降序贪心一对一
    （参照 GNPS score_alignment / matchms find_matches + score_best_matches）。
    权重缺省取 1.0（二元集合语义，供 jaccard 使用）。返回匹配峰对 (i, j) 列表，
    供 cosine / jaccard / entropy 复用（CS2/JS2/SE5）。
    """
    candidates = _match_candidates(peaks_a, peaks_b, mz_tol_da, weight_a, weight_b, [shift])
    return _greedy_one_to_one(candidates)


def _count_matching_peaks(
    peaks_q: list[tuple[float, float]],
    peaks_r: list[tuple[float, float]],
    mz_tol_da: float,
) -> int:
    """统计两谱容差窗口内**一对一**匹配峰数（审计 4.2-5）。

    复用贪心匹配内核（CS2/JS2/SE5），口径与 min_match_peaks 过滤、结果列
    n_matched_peaks 统一（不再使用分箱交并）。
    """
    return len(_find_matching_peak_pairs(peaks_q, peaks_r, mz_tol_da))


def _cosine_similarity(
    peaks_q: list[tuple[float, float]],
    peaks_r: list[tuple[float, float]],
    mz_tol_da: float,
    mz_power: float = 0.0,
    intensity_power: float = 0.5,  # CS1: 官方 sqrt 变换
    use_precursor_shift: bool = False,  # CS6: 前体质量位移匹配
    precursor_mz_q: float | None = None,
    precursor_mz_r: float | None = None,
) -> float:
    """Modified-cosine 相似度（CS1-8；GNPS + Watrous 2012 PNAS）。

    官方出处：Watrous J. et al., PNAS 2012, 109(26):E1743-E1752,
    doi:10.1073/pnas.1203689109；GNPS 官方实现
    mwang87/GNPS_sharedcode spectrum_alignment.py
    （sqrt_normalize_spectrum / find_match_peaks_efficient / score_alignment）。

    算法步骤（与官方一致，CS1/CS3）：
      1. 匹配**前**对全谱计算权重 w_i = mz_i^mz_power * I_i^intensity_power
         （默认 intensity_power=0.5，即 sqrt 变换），并做 L2 归一化
         （除以 sqrt(Σw²)）；等价于 GNPS sqrt_normalize_spectrum 的
         w_i = sqrt(I_i) / sqrt(ΣI_j)；
      2. 容差窗口贪心一对一匹配（_find_matching_peak_pairs，CS2），
         边界用 tol + 1e-6（CS5）；
      3. 分数 = Σ 匹配峰权重积，匹配后**不**二次归一化（CS3，GNPS
         score_alignment 直接返回 total_score）。

    use_precursor_shift（CS6）：启用时按 matchms ModifiedCosineGreedy 语义，
    当 |pm_q - pm_r| > tol 时叠加质量位移匹配（零位移与位移匹配并集后统一贪心）。
    """
    if mz_tol_da <= 0 or not peaks_q or not peaks_r:
        return 0.0
    wq = [
        (mz ** mz_power) * (intensity ** intensity_power) if (mz > 0 and intensity > 0) else 0.0
        for mz, intensity in peaks_q
    ]
    wr = [
        (mz ** mz_power) * (intensity ** intensity_power) if (mz > 0 and intensity > 0) else 0.0
        for mz, intensity in peaks_r
    ]
    norm_q = math.sqrt(sum(w * w for w in wq))
    norm_r = math.sqrt(sum(w * w for w in wr))
    if norm_q == 0.0 or norm_r == 0.0:
        return 0.0
    wq_n = [w / norm_q for w in wq]
    wr_n = [w / norm_r for w in wr]
    shifts = [0.0]
    if use_precursor_shift and precursor_mz_q is not None and precursor_mz_r is not None:
        mass_shift = precursor_mz_r - precursor_mz_q  # matchms ModifiedCosineGreedy：pm_ref - pm_query
        if abs(mass_shift) > mz_tol_da:
            # 内核 shift 作用于 b（ref）侧峰（候选条件 mz_b+shift ∈ [mz_a-tol, mz_a+tol]），
            # 与 GNPS（shift = pm1-pm2，spec1 侧窗口）及 matchms（spec2 侧叠加 mass_shift）等价
            shifts.append(-mass_shift)
    candidates = _match_candidates(peaks_q, peaks_r, mz_tol_da, wq_n, wr_n, shifts)
    pairs = _greedy_one_to_one(candidates)
    return sum(wq_n[i] * wr_n[j] for i, j in pairs)


def _jaccard_similarity(
    peaks_q: list[tuple[float, float]],
    peaks_r: list[tuple[float, float]],
    mz_tol_da: float,
    intensity_power: float = 1.0,  # 保留签名兼容；不再参与计算（JS3）
) -> float:
    """容差 Jaccard：J = m / (n_A + n_B - m)（JS1/JS2/JS4/JS6）。

    谱级带容差 Jaccard 无统一官方出处（JS6）：matchms 官方仅有 IntersectMz
    （无容差、m/z 精确相等的交并比）与分子指纹 Jaccard（FingerprintSimilarity，
    与质谱峰无关）。本实现为容差推广：以容差窗口贪心一对一匹配峰数 m
    （复用 cosine 匹配内核），J = m / (n_A + n_B - m)，即 |∩|/|∪| 的容差版本。
    集合语义为二元（峰存在即算），强度不参与（JS3）；intensity_power 仅保留
    参数签名、不再生效。
    """
    if mz_tol_da <= 0 or not peaks_q or not peaks_r:
        return 0.0
    pairs = _find_matching_peak_pairs(peaks_q, peaks_r, mz_tol_da)
    m = len(pairs)
    denominator = len(peaks_q) + len(peaks_r) - m
    if denominator <= 0:
        return 0.0
    return m / denominator


def _clean_spectrum_peaks(
    peaks: list[tuple[float, float]],
    mz_tol_da: float,
    noise_threshold: float = 0.01,
    min_mz: float = -1.0,
    max_mz: float = -1.0,
    max_peak_num: int = -1,
) -> list[tuple[float, float]]:
    """谱干净化预处理（SE3/SE4/SE7，对齐 ms_entropy clean_spectrum 核心步骤）。

    步骤（ms_entropy 1.5.0 tools.py clean_spectrum :5-112 / centroid_spectrum
    :115-144）：
      1. 剔除空峰（mz<=0 或 I<=0）；
      2. m/z 范围裁剪 min_mz / max_mz（-1 禁用，SE7）；
      3. 质心合并（SE4）：相邻峰 m/z 间距 <= 窗宽则合并，合并后 m/z = 强度加权
         平均、强度 = 求和（迭代直至间距 >= 窗宽）；相似度口径下窗宽 =
         2×容差（entropy.py:65 max(2*ms2_tolerance_in_da, ...)）；
      4. 相对去噪（SE3）：I < noise_threshold * max(I) 剔除，noise_threshold=0 禁用；
      5. 峰数上限 max_peak_num（-1 不裁，SE7）；
      6. 强度归一化到 ΣI=1（SE2 的等权混合前置条件）。
    """
    if mz_tol_da <= 0:
        return []
    cleaned = [(mz, intensity) for mz, intensity in peaks if mz > 0 and intensity > 0]
    if not cleaned:
        return []
    if min_mz > 0:
        cleaned = [(mz, intensity) for mz, intensity in cleaned if mz >= min_mz]
    if max_mz > 0:
        cleaned = [(mz, intensity) for mz, intensity in cleaned if mz <= max_mz]
    if not cleaned:
        return []
    merge_window = 2.0 * mz_tol_da  # SE4: 去同位素/去重复峰窗宽 = 2×容差
    ordered = sorted(cleaned, key=lambda p: p[0])
    merged: list[tuple[float, float]] = []
    idx = 0
    n = len(ordered)
    while idx < n:
        mz, intensity = ordered[idx]
        idx += 1
        while idx < n and ordered[idx][0] - mz <= merge_window:
            nxt_mz, nxt_int = ordered[idx]
            total_int = intensity + nxt_int
            mz = (mz * intensity + nxt_mz * nxt_int) / total_int  # 强度加权平均 m/z
            intensity = total_int
            idx += 1
        merged.append((mz, intensity))
    if noise_threshold and noise_threshold > 0:
        max_intensity = max(intensity for _mz, intensity in merged)
        merged = [
            (mz, intensity)
            for mz, intensity in merged
            if intensity >= noise_threshold * max_intensity
        ]
    if not merged:
        return []
    if max_peak_num and max_peak_num > 0 and len(merged) > max_peak_num:
        merged = sorted(merged, key=lambda p: p[1], reverse=True)[:max_peak_num]
    total = sum(intensity for _mz, intensity in merged)
    if total <= 0:
        return []
    return [(mz, intensity / total) for mz, intensity in merged]


def _apply_entropy_weight(cleaned: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """熵强度加权（SE6，ms_entropy apply_weight_to_intensity entropy.py:186-224）。

    入参已干净化并归一化 ΣI=1；先求 nat 熵 S = -Σ I·ln I（官方熵函数用 ln，
    SE1），若 S < 3 则 w = 0.25 + 0.25*S，I ← I^w，再归一化 ΣI=1；否则原样返回。
    """
    if not cleaned:
        return cleaned
    entropy = 0.0
    for _mz, intensity in cleaned:
        entropy -= intensity * math.log(intensity)  # nat 单位
    if entropy >= 3.0:
        return cleaned
    weight = 0.25 + 0.25 * entropy
    rearranged = [(_mz, intensity ** weight) for _mz, intensity in cleaned]
    total = sum(intensity for _mz, intensity in rearranged)
    if total <= 0:
        return cleaned
    return [(_mz, intensity / total) for _mz, intensity in rearranged]


def _spectral_entropy_similarity(
    peaks_q: list[tuple[float, float]],
    peaks_r: list[tuple[float, float]],
    mz_tol_da: float,
    noise_threshold: float = 0.01,  # SE3
    min_mz: float = -1.0,  # SE7
    max_mz: float = -1.0,  # SE7
    max_peak_num: int = -1,  # SE7
    weighted: bool = True,  # SE6
) -> float:
    """谱熵相似度（SE1-9；Li 2021 Nat. Methods doi:10.1038/s41592-021-01231-y）。

    官方出处：Li Y. et al., Nat. Methods 18:1524-1531 (2021)，
    doi:10.1038/s41592-021-01231-y（注意 ms_entropy 包 docstring 中的 doi
    误写为 10.1038/s41592-021-01331-z，以此处规范 doi 为准，SE1）；官方实现
    ms_entropy 1.5.0 calculate_entropy_similarity（entropy.py:6-81）。

    算法步骤（与官方一致）：
      1. 两谱各自干净化（SE3/SE4/SE7）并归一化 ΣI=1 —— 等权 1/2 混合前提
         （SE2 必修：直接累加原始强度会按标度偏置混合权重）；
      2. 默认加权变体（SE6，官方当前默认入口）：逐谱计算 nat 熵 S，S < 3 时
         w = 0.25 + 0.25*S、I ← I^w、再归一化；
      3. 容差窗口一对一匹配峰对（SE5，复用 _find_matching_peak_pairs），
         Similarity = ½·Σ_{匹配峰对} [I_AB·log₂I_AB − I_A·log₂I_A − I_B·log₂I_B]
         （ms_entropy 双指针窗口公式 entropy.py:161-182）；该式与论文式
         1 − (2S_AB − S_A − S_B)/ln4 严格等价，用 log2 时 ln4 退化分母为 ÷2
         （SE1/SE8）；结果防御性裁剪至 [0,1]（SE9）。
    """
    if mz_tol_da <= 0 or not peaks_q or not peaks_r:
        return 0.0
    cleaned_q = _clean_spectrum_peaks(peaks_q, mz_tol_da, noise_threshold, min_mz, max_mz, max_peak_num)
    cleaned_r = _clean_spectrum_peaks(peaks_r, mz_tol_da, noise_threshold, min_mz, max_mz, max_peak_num)
    if not cleaned_q or not cleaned_r:
        return 0.0
    if weighted:
        cleaned_q = _apply_entropy_weight(cleaned_q)
        cleaned_r = _apply_entropy_weight(cleaned_r)
    pairs = _find_matching_peak_pairs(cleaned_q, cleaned_r, mz_tol_da)
    similarity = 0.0
    for i, j in pairs:
        inten_a = cleaned_q[i][1]
        inten_b = cleaned_r[j][1]
        inten_ab = inten_a + inten_b
        similarity += (
            inten_ab * math.log2(inten_ab)
            - inten_a * math.log2(inten_a)
            - inten_b * math.log2(inten_b)
        )
    similarity /= 2.0
    return max(0.0, min(1.0, similarity))  # SE9: 防御性裁剪（官方数值天然落 [0,1]）


# ---------------------- matchms 生态辅助 ----------------------

_matchms_spectrum_cache: dict[tuple[int, str | None], tuple[_Spectrum, Any | None]] = {}
_conversion_warned: set[int] = set()


def _to_matchms_spectrum(s: _Spectrum, ion_mode: str | None = None) -> Any | None:
    """将 _Spectrum 转为 matchms.Spectrum（供 spec2vec / ms2deepscore 使用）。

    套用官方预处理链（S2V-2/M2D-3，spec2vec 0.9.1 官方 docstring）：
      default_filters → normalize_intensities（S2V-1：最大峰=1.0，spec2vec 包内
      对未归一化强度有硬断言 intensities.max()<=1，直传原始强度会触发断言而恒 0）→
      select_by_mz(mz_from=0, mz_to=1000)（[mz_from, mz_to) 边界语义）→
      select_by_intensity(intensity_from=0.01) →
      require_minimum_number_of_peaks(n_required=5)。
    default_filters 为 matchms 0.33.0 的元数据链（已实测对 compound_name /
    precursor_mz 最小元数据不抛错）；若链上异常（数据/元数据问题）或过滤后峰数
    不足，返回 None 并由调用方记 0 分。
    峰先按 m/z 升序排序再构造（matchms/官方模型要求 m/z 有序；实测部分参考谱库
    存在未排序峰，未排序会致逐对打分在 DL 路径被跳过——M2D-3 补充）。
    ion_mode（ms2deepscore 官方 dual-mode 模型 settings.additional_metadata
    要求 ionmode 字段，取值 'positive'/'negative'）：非 None 时注入 metadata
    ["ionmode"]（M2D-4 修复：此前缺注入致 pretrained 模式逐对抛错、结果全 0）；
    spec2vec 路径不传（其模型无该要求）。
    转换结果按 (对象身份, ion_mode) 缓存（缓存持有原对象引用，避免跨运行 id 复用
    误命中；谱对象在一次运行内稳定存活）。
    """
    cache_key = (id(s), ion_mode)
    entry = _matchms_spectrum_cache.get(cache_key)
    if entry is not None and entry[0] is s:
        return entry[1]
    import numpy as np
    from matchms import Spectrum

    ordered = sorted((p for p in s.peaks if p[0] > 0 and p[1] > 0), key=lambda p: p[0])
    mzs = np.asarray([p[0] for p in ordered], dtype=float)
    intensities = np.asarray([p[1] for p in ordered], dtype=float)
    metadata: dict[str, object] = {
        "compound_name": s.name or s.feature_id,
        "precursor_mz": s.precursor_mz,
    }
    if ion_mode is not None:
        metadata["ionmode"] = ion_mode  # M2D-4: ms2deepscore 模型要求的元数据字段
    spectrum: Any | None = Spectrum(mz=mzs, intensities=intensities, metadata=metadata)
    try:
        from matchms.filtering import (
            default_filters,
            normalize_intensities,
            require_minimum_number_of_peaks,
            select_by_intensity,
            select_by_mz,
        )

        spectrum = default_filters(spectrum)
        spectrum = normalize_intensities(spectrum)  # S2V-1
        spectrum = select_by_mz(spectrum, mz_from=0, mz_to=1000)
        spectrum = select_by_intensity(spectrum, intensity_from=0.01)
        spectrum = require_minimum_number_of_peaks(spectrum, n_required=5)
    except Exception as exc:
        if id(s) not in _conversion_warned:
            _conversion_warned.add(id(s))
            print(
                f"  [WARNING] 谱 {s.name or s.feature_id} 的 matchms 官方预处理链失败: "
                f"{exc}（数据/元数据问题，相似度记 0，非权重问题）"
            )
        spectrum = None
    _matchms_spectrum_cache[cache_key] = (s, spectrum)
    return spectrum


# ---------------------- 深度学习工具：权重检测 + 回退 ----------------------

def _load_spec2vec(
    spec2vec_model_path: str | None,
    intensity_weighting_power: float = 0.5,
    allowed_missing_percentage: float = 10.0,  # S2V-3: 官方默认（Spec2Vec.__init__ 默认 10）
) -> tuple[Any | None, str, str]:
    """加载 spec2vec 预训练权重（gensim Word2Vec）。

    返回 (scorer or None, mode, reason)。
    权重缺失/加载失败时 mode='spec2vec_fallback_cosine'，由调用方回退 cosine。
    参数说明（S2V-3）：intensity_weighting_power=0.5 为论文值（官方构造默认 0，
    论文与官方示例用 0.5，保留）；allowed_missing_percentage=10.0 为官方默认。
    候选文件名与加载方式（gensim.models.Word2Vec.load）已核实与官方 zenodo
    权重一致（S2V-4：需与 .model 同目录的 .wv.vectors.npy / .trainables.syn1neg.npy）。
    """
    candidates: list[str] = []
    if spec2vec_model_path:
        candidates.append(spec2vec_model_path)
    root = _repo_root()
    candidates += [
        os.path.join(root, "models", "spec2vec", "spec2vec_AllPositive_ratio05_filtered_201101_iter_15.model"),
        os.path.join(root, "models", "spec2vec", "spec2vec_UniqueInchikeys_ratio05_filtered_iter_50.model"),
    ]
    model_file = _first_existing(candidates)
    if model_file is None:
        return (
            None,
            "spec2vec_fallback_cosine",
            "未找到 spec2vec 预训练权重（官方权重需放置于 models/spec2vec/ 或经 spec2vec_model_path 指定）",
        )
    try:
        import gensim
        from spec2vec import Spec2Vec

        w2v = gensim.models.Word2Vec.load(model_file)
        scorer = Spec2Vec(
            w2v,
            intensity_weighting_power=intensity_weighting_power,
            allowed_missing_percentage=allowed_missing_percentage,
            progress_bar=False,
        )
        return scorer, "spec2vec_pretrained", model_file
    except Exception as exc:  # 权重格式/版本不兼容等
        return None, "spec2vec_fallback_cosine", f"spec2vec 权重加载失败({model_file}): {exc}"


_pair_warnings: set[tuple[str, str]] = set()


def _warn_once(key: tuple[str, str], message: str) -> None:
    """按 (工具, 特征) 键去重打印告警，避免逐谱对刷屏。"""
    if key in _pair_warnings:
        return
    _pair_warnings.add(key)
    print(f"  [WARNING] {message}")


def _spec2vec_similarity(scorer: Any, q: _Spectrum, r: _Spectrum) -> float:
    """spec2vec 单对打分（S2V-5：异常不可静默）。

    预处理失败/峰数不足或打分异常时打印可见告警并记 0 分——明确区分「权重已加载
    但打分失败（数据预处理/词表问题）」与「权重缺失回退 cosine」，不把数据问题
    伪装成回退。
    """
    q_spec = _to_matchms_spectrum(q)
    r_spec = _to_matchms_spectrum(r)
    if q_spec is None:
        _warn_once(("spec2vec_none", q.feature_id), f"spec2vec 查询谱 {q.feature_id} 经官方预处理后不足 5 个峰或预处理失败，相似度记 0（数据问题，非权重问题）")
        return 0.0
    if r_spec is None:
        _warn_once(("spec2vec_none", r.feature_id), f"spec2vec 参考谱 {r.name or r.feature_id} 经官方预处理后不足 5 个峰或预处理失败，相似度记 0（数据问题，非权重问题）")
        return 0.0
    try:
        return float(scorer.pair(r_spec, q_spec))
    except Exception as exc:
        _warn_once(("spec2vec_exc", r.feature_id), f"spec2vec 权重已加载但打分失败(q={q.feature_id}, r={r.name or r.feature_id}): {exc}（数据预处理/词表问题，非权重缺失）")
        return 0.0


def _load_ms2deepscore(ms2deepscore_model_path: str | None, ion_mode: str) -> tuple[Any | None, str, str]:
    """加载 ms2deepscore 预训练权重（matchms 生态，Huber 2021 J. Cheminform.
    doi:10.1186/s13321-021-00558-4）。

    返回 (scorer or None, mode, reason)。
    权重缺失/加载失败时 mode='ms2deepscore_fallback_spectral_entropy'。

    版本说明（M2D-1/2/5，ms2deepscore 2.7.2 实测）：
      - 官方现代权重为 dual-mode 单一 ms2deepscore_model.pt（一个模型覆盖正负
        离子）；候选列表仅保留 torch 权重，keras 时代的 .h5 权重在 2.7.2 的
        load_model 下必然 UnpicklingError，故删除 h5 分支（M2D-1/2）。
      - ion_mode 参数保留兼容，不再用于拼文件名，仅在 mode/日志文本中体现。
      - 2.x 无 MS2DeepScoreModel 类；binner（PeakBinner）内置于模型，分箱参数
        来自 checkpoint 内嵌 settings；load_model 的 allow_legacy=True 的 legacy
        分支仅兼容 torch pickle（weights_only=False），保留无害（M2D-5）。
    加载成功后校验 settings.additional_metadata（M2D-4）。
    """
    candidates: list[str] = []
    if ms2deepscore_model_path:
        candidates.append(ms2deepscore_model_path)
    root = _repo_root()
    candidates += [
        os.path.join(root, "models", "ms2deepscore", "ms2deepscore_model.pt"),
    ]
    model_file = _first_existing(candidates)
    if model_file is None:
        return (
            None,
            "ms2deepscore_fallback_spectral_entropy",
            "未找到 ms2deepscore 预训练权重（官方 torch 权重需放置于 models/ms2deepscore/ 或经 ms2deepscore_model_path 指定；keras h5 权重在 2.7.2 不可加载，M2D-1）",
        )
    try:
        from ms2deepscore import MS2DeepScore
        from ms2deepscore.models import load_model

        # M2D-5: allow_legacy=True 仅兼容 torch pickle（legacy 分支 weights_only=False）
        model = load_model(model_file, allow_legacy=True)
        scorer = MS2DeepScore(model, progress_bar=False)
        # M2D-4: checkpoint 内嵌 additional_metadata 非空时，送入谱的 metadata
        # 需带足对应字段，否则嵌入计算缺字段报错/错值
        model_settings = getattr(model, "model_settings", None)
        additional_metadata = getattr(model_settings, "additional_metadata", None)
        if additional_metadata:
            print(
                f"  [WARNING] ms2deepscore 模型 settings.additional_metadata 非空"
                f"（{additional_metadata}）。已在 _to_matchms_spectrum 按 ion_mode"
                f"={ion_mode} 注入 ionmode 字段；若清单含其他字段，送入谱需由原"
                f"数据自带对应 metadata（M2D-4）。"
            )
        return scorer, "ms2deepscore_pretrained", model_file
    except Exception as exc:
        return None, "ms2deepscore_fallback_spectral_entropy", f"ms2deepscore 权重加载失败({model_file}): {exc}"


def _ms2deepscore_similarity(scorer: Any, q: _Spectrum, r: _Spectrum, ion_mode: str) -> float:
    """ms2deepscore 单对打分（M2D-3：异常不可静默，同 S2V-5 原则）。

    ion_mode（M2D-4）：官方 dual-mode 模型要求谱 metadata 带 ionmode 字段，
    透传给 _to_matchms_spectrum 注入（'positive'/'negative'）。
    """
    q_spec = _to_matchms_spectrum(q, ion_mode)
    r_spec = _to_matchms_spectrum(r, ion_mode)
    if q_spec is None:
        _warn_once(("ms2deepscore_none", q.feature_id), f"ms2deepscore 查询谱 {q.feature_id} 经官方预处理后不足 5 个峰或预处理失败，相似度记 0（数据问题，非权重问题）")
        return 0.0
    if r_spec is None:
        _warn_once(("ms2deepscore_none", r.feature_id), f"ms2deepscore 参考谱 {r.name or r.feature_id} 经官方预处理后不足 5 个峰或预处理失败，相似度记 0（数据问题，非权重问题）")
        return 0.0
    try:
        return float(scorer.pair(r_spec, q_spec))
    except Exception as exc:
        _warn_once(("ms2deepscore_exc", r.feature_id), f"ms2deepscore 权重已加载但打分失败(q={q.feature_id}, r={r.name or r.feature_id}): {exc}（数据预处理问题，非权重缺失）")
        return 0.0


_BLINK_MODEL_CANDIDATES = (
    os.path.join("blink", "models"),
    os.path.join("models", "blink"),
    "models",
)
# REM-BLINK 官方预训练模型训练所用 mass_diffs（官方 README「Training Lists」，
# 正负模型相同且含顺序；16 值 → 内部补负 31 维；BLK-2 已逐值核实与官方一致，勿改）
BLINK_MASS_DIFFS = [
    0.0, 14.0157, 12.0, 15.9949, 2.01565, 27.9949, 26.0157, 18.0106,
    30.0106, 42.0106, 1.9792, 17.00284, 24.0, 13.97925, 1.00794, 40.0313,
]


def _resolve_blink_model(explicit: str | None, env_key: str, filename: str) -> str | None:
    if explicit:
        return os.path.abspath(os.path.expanduser(explicit))
    configured = os.environ.get(env_key, "").strip()
    if configured:
        return os.path.abspath(os.path.expanduser(configured))
    root = _repo_root()
    return _first_existing(
        [os.path.join(root, directory, filename) for directory in _BLINK_MODEL_CANDIDATES]
    )


def _load_blink(blink_pos_model: str | None, blink_neg_model: str | None, ion_mode: str) -> tuple[Any | None, str, str]:
    """加载 BLINK（REM-BLINK）官方预训练 RandomForest 模型。

    返回 (加载资源 or None, mode, reason)。资源为 (blink 模块, regressor, ion_mode) 元组。
    包或权重缺失、权重与当前 sklearn 不兼容时 mode='blink_fallback_cosine'。
    """
    if ion_mode not in ("positive", "negative"):
        ion_mode = "positive"
    try:
        import blink as _blink_mod
    except Exception as exc:
        return None, "blink_fallback_cosine", f"blink 包不可用: {exc}"
    pos_model = _resolve_blink_model(
        blink_pos_model, "MOA_BLINK_POS_MODEL", "positive_random_forest.pickle"
    )
    neg_model = _resolve_blink_model(
        blink_neg_model, "MOA_BLINK_NEG_MODEL", "negative_random_forest.pickle"
    )
    model_path = pos_model if ion_mode == "positive" else neg_model
    if not model_path or not os.path.isfile(model_path):
        return None, "blink_fallback_cosine", f"BLINK 预训练模型不存在: {model_path}"
    try:
        with open(model_path, "rb") as fh:
            regressor = pickle.load(fh)
    except Exception as exc:
        try:
            import sklearn

            sklearn_version = sklearn.__version__
        except Exception:
            sklearn_version = "?"
        return (
            None,
            "blink_fallback_cosine",
            f"BLINK 预训练模型加载失败({model_path}): {exc}。"
            f"官方权重由 sklearn 1.0.2 训练（官方 environment.yml 固定 "
            f"scikit-learn=1.0.2），当前 sklearn {sklearn_version} 不兼容"
            f"（建议在 sklearn<=1.2 环境运行，或按官方 16 个 mass_diffs 顺序"
            f"重训/重导出模型）（BLK-1）",
        )
    return (_blink_mod, regressor, ion_mode), "blink_pretrained", model_path


def _blink_array(s: _Spectrum) -> Any:
    """将 _Spectrum 转为 blink 所需 (2, n) 数组（行 0 = m/z，行 1 = 强度）。"""
    import numpy as np

    mzs = [p[0] for p in s.peaks]
    intensities = [p[1] for p in s.peaks]
    return np.asarray([mzs, intensities], dtype=float)


def _blink_score_all(
    queries: list[_Spectrum],
    references: list[_Spectrum],
    resource: Any,
    min_predict: float,
) -> list[tuple[int, int, float, dict[str, object]]]:
    """BLINK 批量全对全打分：返回 [(q_idx, r_idx, rem_predicted_score, extra), ...]。

    extra（BLK-5 补齐官方 make_rem_df 维度分数）：
      rem_neutral_loss_score / rem_neutral_loss_matches（官方 neutral_loss 列）；
      rem_massdiff_scores_json / rem_massdiff_matches_json（官方 31 维
      mass-diff 分数/匹配数，JSON 键为官方列名的 diff 值）。
    resource 为 _load_blink 返回的 (blink 模块, regressor, ion_mode)。
    """
    import json

    _blink_mod, regressor, _ion_mode = resource
    # 过滤空谱（blink 对空谱强度范数为 inf，需避免），并记录原始索引映射
    q_idx_map = [i for i, s in enumerate(queries) if s.peaks]
    r_idx_map = [i for i, s in enumerate(references) if s.peaks]
    q_spec = [_blink_array(queries[i]) for i in q_idx_map]
    r_spec = [_blink_array(references[i]) for i in r_idx_map]
    q_pmzs = [queries[i].precursor_mz if queries[i].precursor_mz is not None else 0.0 for i in q_idx_map]
    r_pmzs = [references[i].precursor_mz if references[i].precursor_mz is not None else 0.0 for i in r_idx_map]

    discretized = _blink_mod.discretize_spectra(
        q_spec,
        r_spec,
        q_pmzs,
        r_pmzs,
        network_score=True,
        tolerance=0.01,
        bin_width=0.001,
        intensity_power=0.5,
        trim_empty=False,
        remove_duplicates=False,
        mass_diffs=BLINK_MASS_DIFFS,
    )
    scores = _blink_mod.score_sparse_spectra(discretized)
    stacked, counts = _blink_mod.stack_network_matrices(
        scores,
        filter_min_score=0.2,
        filter_min_matches=3,
        filter_override_matches=5,
    )
    rem_scores, predicted_rows = _blink_mod.rem_predict(
        stacked,
        scores,
        regressor,
        min_predicted_score=min_predict,
    )
    score_rem_df, matches_rem_df = _blink_mod.make_rem_df(
        rem_scores,
        counts,
        predicted_rows,
        mass_diffs=BLINK_MASS_DIFFS,
    )
    out: list[tuple[int, int, float, dict[str, object]]] = []
    for _idx, row in score_rem_df.iterrows():
        q_idx = int(row["query"])
        r_idx = int(row["ref"])
        pred = float(row["rem_predicted_score"])
        if q_idx >= len(q_idx_map) or r_idx >= len(r_idx_map):
            continue
        # 官方列名约定：'{diff}_score' ×31 + neutral_loss_score + rem_predicted_score
        # （make_rem_df 源码；matches 侧 '{diff}_matches' + neutral_loss_matches）
        massdiff_scores = {
            c[: -len("_score")]: round(float(row[c]), 6)
            for c in score_rem_df.columns
            if c.endswith("_score") and c not in ("rem_predicted_score", "neutral_loss_score")
        }
        match_row = matches_rem_df.iloc[_idx]
        massdiff_matches = {
            c[: -len("_matches")]: int(match_row[c])
            for c in matches_rem_df.columns
            if c.endswith("_matches") and c != "neutral_loss_matches"
        }
        extra: dict[str, object] = {
            "rem_neutral_loss_score": (
                round(float(row["neutral_loss_score"]), 6)
                if "neutral_loss_score" in score_rem_df.columns
                else None
            ),
            "rem_neutral_loss_matches": (
                int(match_row["neutral_loss_matches"])
                if "neutral_loss_matches" in matches_rem_df.columns
                else None
            ),
            "rem_massdiff_scores_json": json.dumps(massdiff_scores),
            "rem_massdiff_matches_json": json.dumps(massdiff_matches),
        }
        out.append((q_idx_map[q_idx], r_idx_map[r_idx], pred, extra))
    return out


def _msbert_checkpoint_complete(model_dir: str) -> tuple[bool, str]:
    """MS-BERT checkpoint 目录完整性校验（MSB-5）。

    完整 checkpoint = config.json + 权重文件（model.safetensors 或
    pytorch_model.bin 任一）+ tokenizer 文件（tokenizer.json / vocab.txt /
    tokenizer_config.json 任一）。返回 (是否完整, 不完整原因)。
    """
    if not os.path.isfile(os.path.join(model_dir, "config.json")):
        return False, "缺 config.json"
    if not any(
        os.path.isfile(os.path.join(model_dir, w))
        for w in ("model.safetensors", "pytorch_model.bin")
    ):
        return False, "缺权重文件（model.safetensors 或 pytorch_model.bin 任一）"
    if not any(
        os.path.isfile(os.path.join(model_dir, t))
        for t in ("tokenizer.json", "vocab.txt", "tokenizer_config.json")
    ):
        return False, "缺 tokenizer 文件（tokenizer.json / vocab.txt / tokenizer_config.json 任一）"
    return True, ""


def _load_msbert(msbert_model_dir: str | None) -> tuple[Any | None, str, str]:
    """检测 MS-BERT 本地 checkpoint（HuggingFace transformers 格式）。

    官方出处（审计核实，MSB-2/3）：Lai Z. et al. "MSBERT: Embedding Tandem Mass
    Spectra into Chemically Rational Space by Mask Learning and Contrastive
    Learning", Anal. Chem. 2024, 96(42):16599-16608,
    doi:10.1021/acs.analchem.4c02426，PMID 39397717。
    官方权重托管于 HuggingFace（本环境网络不可达）。若用户在 models/msbert/
    或显式 msbert_model_dir 提供兼容 checkpoint（config.json + 权重文件 +
    tokenizer 文件，MSB-5），则以 MS-BERT 嵌入余弦参与匹配；否则回退
    spectral_entropy 并记录受限原因。
    已知局限（MSB-2/3）：token 化（'{mz:.4f}_{intensity:.1f}' 拼接）与
    mean-pooling 为**近似实现**，待官方 checkpoint/推理代码逐字段对齐；
    当前环境 HF 不可达故维持回退。
    """
    candidates: list[str] = []
    if msbert_model_dir:
        candidates.append(msbert_model_dir)
    root = _repo_root()
    candidates.append(os.path.join(root, "models", "msbert"))
    model_dir: str | None = None
    incomplete_reason: str = ""
    for candidate in candidates:
        if not os.path.isdir(candidate):
            continue
        complete, why = _msbert_checkpoint_complete(candidate)
        if complete:
            model_dir = candidate
            break
        incomplete_reason = f"{candidate} 目录不完整: {why}"
    if model_dir is None:
        if incomplete_reason:
            reason = (
                "MS-BERT checkpoint 目录不完整: "
                + incomplete_reason
                + "（完整目录需 config.json + 权重文件 + tokenizer 文件，MSB-5）"
            )
        else:
            reason = (
                "未找到 MS-BERT checkpoint（HuggingFace 权重不可达，需本地提供 "
                "models/msbert/ 或 msbert_model_dir，含 config.json + 权重 + tokenizer 文件）"
            )
        return None, "msbert_fallback_spectral_entropy", reason
    try:
        from transformers import AutoModel, AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
        model = AutoModel.from_pretrained(model_dir, local_files_only=True)
        model.eval()
        return (tokenizer, model), "msbert_pretrained", model_dir
    except Exception as exc:
        return None, "msbert_fallback_spectral_entropy", f"MS-BERT checkpoint 加载失败({model_dir}): {exc}"


def _msbert_embedding(s: _Spectrum, tokenizer: Any, model: Any) -> Any:
    """MS-BERT 嵌入：峰序列→token→mean-pooled 隐向量（近似约定，骨架实现）。"""
    import torch

    tokens: list[str] = []
    for mz, intensity in s.peaks:
        tokens.append(f"{mz:.4f}_{intensity:.1f}")
    encoded = tokenizer(
        " ".join(tokens),
        return_tensors="pt",
        truncation=True,
        max_length=512,
    )
    with torch.no_grad():
        outputs = model(**encoded)
    hidden = outputs.last_hidden_state
    mask = encoded["attention_mask"].unsqueeze(-1)
    pooled = (hidden * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1)
    return pooled[0]


def _msbert_similarity(resource: Any, q: _Spectrum, r: _Spectrum) -> float:
    import torch

    tokenizer, model = resource
    try:
        emb_q = _msbert_embedding(q, tokenizer, model)
        emb_r = _msbert_embedding(r, tokenizer, model)
        cos = torch.nn.functional.cosine_similarity(
            emb_q.unsqueeze(0), emb_r.unsqueeze(0)
        ).item()
        return float(cos)
    except Exception:
        return 0.0


# ---------------------- 公共匹配引擎 + 结果落盘 ----------------------

_RESULT_COLUMNS = [
    "feature_id",
    "query_precursor_mz",
    "match",
    "ref_id",
    "ref_precursor_mz",
    "score",
    "n_matched_peaks",
    "mode",
    # 参考库化合物元数据（MSP 头字段，GNPS/MoNA 库；查询谱 MGF 无此字段）
    "ref_smiles",
    "ref_inchikey",
    "ref_formula",
    "ref_ionmode",
    # BLINK（REM-BLINK）官方 make_rem_df 的维度分数（仅 pretrained 批量路径有值）：
    #   官方 33 列输出在通用 8 列格式中的保留——31 维 mass-diff 分数/匹配数以 JSON
    #   列落盘（键为官方列名的 diff 值），neutral loss 分数/匹配数独立列（BLK-5 补齐）
    "rem_neutral_loss_score",
    "rem_neutral_loss_matches",
    "rem_massdiff_scores_json",
    "rem_massdiff_matches_json",
]

# manifest 多谱库模式追加列（单文件 MSP/MGF 结果不加，保持既有列契约）：
#   ref_library   —— 来源库 id（完全重复合并时取 manifest 顺序首个来源库）
#   ref_accession —— 原始 accession/来源标识
#   ref_sources   —— 全部来源 JSON 列表（含 library/path/index）
_MANIFEST_RESULT_COLUMNS = ["ref_library", "ref_accession", "ref_sources"]


def _make_row(
    q: _Spectrum,
    r: _Spectrum,
    score: float,
    n_match: int,
    mode: str,
    extra: dict[str, object] | None = None,
    manifest: bool = False,
) -> dict[str, object]:
    """构造结果行（D23 命名 + 参考库元数据 + BLINK 维度分数 extra）。

    extra 为 BLINK pretrained 批量路径的维度分数（rem_* 键）；其他工具/回退
    路径不传，rem_* 列留空。
    manifest 为 True（多谱库 manifest 模式）时追加 ref_library/ref_accession/
    ref_sources 三列；单文件模式不加列，保持既有结果契约。
    match 始终优先原化合物名（manifest 模式 name 缺失时退回 accession，最后才是
    技术 ref_id）；ref_id 为 manifest 模式全库唯一的稳定技术 ID。
    """
    match_name = r.name
    if not match_name and manifest:
        match_name = r.accession
    row: dict[str, object] = {
        "feature_id": q.feature_id,
        "query_precursor_mz": q.precursor_mz,
        "match": match_name or r.feature_id,
        "ref_id": r.feature_id,
        "ref_precursor_mz": r.precursor_mz,
        "score": round(score, 6),
        "n_matched_peaks": n_match,
        "mode": mode,
        "ref_smiles": r.smiles,
        "ref_inchikey": r.inchi_key,
        "ref_formula": r.formula,
        "ref_ionmode": r.ionmode,
        "rem_neutral_loss_score": (extra or {}).get("rem_neutral_loss_score"),
        "rem_neutral_loss_matches": (extra or {}).get("rem_neutral_loss_matches"),
        "rem_massdiff_scores_json": (extra or {}).get("rem_massdiff_scores_json"),
        "rem_massdiff_matches_json": (extra or {}).get("rem_massdiff_matches_json"),
    }
    if manifest:
        row["ref_library"] = r.library
        row["ref_accession"] = r.accession
        row["ref_sources"] = r.sources
    return row


def _precursor_filtered(q: _Spectrum, r: _Spectrum, precursor_mz_tol_da: float | None) -> bool:
    """启用前体容差时排除缺失、无效或超过容差的记录。"""
    if precursor_mz_tol_da is None or precursor_mz_tol_da <= 0:
        return False
    if any(value is None or not math.isfinite(value) or value <= 0
           for value in (q.precursor_mz, r.precursor_mz)):
        return True
    return abs(q.precursor_mz - r.precursor_mz) > precursor_mz_tol_da


def _write_result_csv(
    path: str,
    rows: list[dict[str, object]],
    extra_columns: list[str] | None = None,
) -> None:
    """写结果 CSV（空结果时仅写表头；extra_columns 为 manifest 模式追加列）。"""
    if rows:
        df = pd.DataFrame(rows)
        df = df.sort_values(["feature_id", "score"], ascending=[True, False]).reset_index(drop=True)
    else:
        df = pd.DataFrame(columns=_RESULT_COLUMNS + list(extra_columns or ()))
    df.to_csv(path, index=False)


def _write_mode_txt(
    path: str,
    result_name: str,
    mode: str,
    ref_source: str,
    reason: str,
) -> None:
    """显式记录实际所用匹配模式（T9.10.10，供主 Agent 运行总结消费）。"""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"tool={result_name}\n")
        fh.write(f"actual_mode={mode}\n")
        fh.write(f"reference_source={ref_source}\n")
        if reason:
            fh.write(f"reason={reason}\n")


# ---------------------- 注释质量审计列（D5 §9.3） ----------------------
# 现有 16 列结果表保持不变；新化学字段只进 sidecar 审计，不改变结果列契约。
_AUDIT_COLUMNS = [
    "feature_id", "ref_id",
    "precursor_delta_da", "precursor_delta_ppm",
    "configured_precursor_tolerance_da", "configured_fragment_tolerance_da",
    "evidence_level", "precursor_constraint_active",
    "mass_status", "mass_policy", "formula", "adduct", "charge",
    "adduct_normalized", "adduct_parse_reason",
    "library_delta_da", "library_delta_ppm",
    "theoretical_mz", "theoretical_delta_da", "theoretical_delta_ppm",
    "configured_ppm_tolerance", "precursor_mass_parameter_source",
    "query_precursor_text", "reference_precursor_text",
    "score", "n_matched_peaks", "evidence_type",
]
_REJECTION_COLUMNS = [
    "feature_id", "query_precursor_mz", "ref_id", "ref_precursor_mz",
    "reason", "mass_status", "mass_policy", "formula", "adduct", "charge",
    "adduct_normalized", "adduct_parse_reason",
    "score", "n_matched_peaks",
    "library_delta_da", "library_delta_ppm",
    "theoretical_mz", "theoretical_delta_da", "theoretical_delta_ppm",
    "configured_precursor_tolerance_da", "configured_ppm_tolerance",
    "min_match_peaks", "min_score", "top_k", "evidence_type",
    "query_precursor_text", "reference_precursor_text",
]
_UNVERIFIED_COLUMNS = [
    "feature_id", "query_precursor_mz", "ref_id", "ref_precursor_mz",
    "reason", "mass_status", "mass_policy", "formula", "adduct", "charge",
    "adduct_normalized", "adduct_parse_reason", "metadata_conflict_reason",
    "score", "n_matched_peaks",
    "library_delta_da", "library_delta_ppm", "evidence_type",
    "query_precursor_text", "reference_precursor_text",
]
_QUERY_AUDIT_COLUMNS = [
    "feature_id", "query_precursor_mz", "query_precursor_text",
    "query_formula", "query_adduct", "query_charge",
    "mass_policy", "configured_ppm_tolerance", "configured_precursor_tolerance_da",
    "configured_fragment_tolerance_da", "min_score", "min_match_peaks", "top_k",
    "n_theoretical_window", "n_mass_conflicts", "n_unverified_window",
    "n_metadata_conflict_window",
    "n_pass", "n_rejected", "n_unverified", "n_metadata_conflicts", "n_pass_identities",
    "status", "reference_source",
]

for _audit_columns in (_AUDIT_COLUMNS, _REJECTION_COLUMNS, _UNVERIFIED_COLUMNS, _QUERY_AUDIT_COLUMNS):
    _audit_columns.append("feature_namespace")


def _evidence_type(mass_status: str, precursor_constraint_active: bool, analog_evidence: bool) -> str:
    """候选证据类型：exact/理论质量可行 vs 仅库值 vs 冲突/未验证，单列不混同。"""
    if mass_status == "metadata_conflict":
        return "metadata_conflict_candidate"
    if mass_status == "unverified_chemistry":
        return "unverified_chemistry_candidate"
    if analog_evidence:
        return "analog_shifted_spectral_candidate"
    if mass_status == "theoretical_pass":
        return "theoretical_mass_verified_candidate"
    if not precursor_constraint_active:
        return "analog_spectral_candidate"
    return "library_precursor_gated_candidate"


def _write_json_payload(path: str, payload: dict[str, object]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def _run_library_match(
    input_dir: str,
    output_dir: str,
    result_name: str,
    mode: str,
    reference_path: str | None,
    min_score: float,
    top_k: int,
    min_match_peaks: int,
    mz_tol_da: float,
    precursor_mz_tol_da: float | None,
    reason: str = "",
    sim: Callable[[_Spectrum, _Spectrum], float] | None = None,
    batch_scorer: Callable[
        [list[_Spectrum], list[_Spectrum]],
        list[tuple[int, int, float, dict[str, object]]],
    ]
    | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
    analog_evidence: bool = False,
) -> None:
    """公共匹配引擎：加载查询/参考谱，统一质量索引/门控/打分/排序/top_k，写结果与审计。

    参数
    ----
    sim : Callable[[_Spectrum, _Spectrum], float] or None
        逐对相似度函数。当 batch_scorer 提供时忽略。
    batch_scorer : Callable or None
        批量全对全打分（当前唯一调用方 BLINK），返回
        [(q_idx, r_idx, score, extra)]；extra（dict）为维度分数 rem_*，
        落入结果 CSV（BLK-5 补齐）。
    precursor_mass_policy : {"legacy_da", "theoretical"}
        质量政策。``legacy_da``（默认，兼容旧 API）沿用库记录值与
        ``precursor_mz_tol_da``；``theoretical`` 对显式 formula+adduct 可计算的
        reference 用理论 m/z 索引并按 ppm 门控（不可先按库记录 0.02 Da 筛）。
    precursor_ppm_tolerance : float or None
        理论误差门槛（ppm，有限且 0<ppm<1e6）。仅在 theoretical 模式下必需。
    precursor_mass_parameter_source : str
        门槛科学来源审计（由主 Agent 的 A 决策接线；实现层允许为空）。
    analog_evidence : bool
        该工具的相似度是否为 analog/neutral-loss 语义（如 cosine 前体位移）；
        True 时证据类型单列，不冒称 exact 身份。

    统一顺序：模式/极性→质量索引→理论/库质量门控→真实相似度与匹配峰→阈值→
    排序→top_k。可计算理论冲突必须排除（不能由库记录舍入救回）；不可解析记录仅
    经库值粗筛后单列 ``*_candidate_unverified.csv``，不占 pass top_k。新化学字段
    只写入 sidecar（candidate_audit/rejections/unverified/query_audit/method_audit），
    保持 16 列结果表不变。
    """
    os.makedirs(output_dir, exist_ok=True)
    if precursor_mass_policy not in ("legacy_da", "theoretical"):
        raise ValueError(
            f"precursor_mass_policy 非法: {precursor_mass_policy!r}"
            "（仅支持 'legacy_da' 或 'theoretical'）"
        )
    theoretical_active = precursor_mass_policy == "theoretical"
    validated_ppm: float | None = None
    if theoretical_active:
        try:
            validated_ppm = validate_ppm_tolerance(precursor_ppm_tolerance)
        except ValueError as exc:
            raise ValueError(
                "precursor_mass_policy='theoretical' 需要有效的 precursor_ppm_tolerance: "
                f"{exc}"
            ) from exc

    query_mgf = os.path.join(input_dir, "differential_spectra.mgf")
    feature_csv = os.path.join(input_dir, "differential_feature_table.csv")
    if not os.path.isfile(query_mgf):
        raise FileNotFoundError(f"differential_spectra.mgf not found in input_dir: {input_dir}")
    if not os.path.isfile(feature_csv):
        raise FileNotFoundError(f"differential_feature_table.csv not found in input_dir: {input_dir}")

    queries = _parse_mgf(query_mgf)
    from src.measurement_provenance import load_feature_views
    input_views = load_feature_views(input_dir)
    namespaces = {v.get("feature_namespace") for v in input_views if v.get("feature_namespace")}
    if len(namespaces) > 1:
        raise ValueError("Query spectral views have conflicting feature namespaces")
    query_namespace = next(iter(namespaces)) if namespaces else ""
    # manifest 多谱库（reference_path 为 .json）走显式 helper：严格校验、过滤、
    # 全局去重、写审计/来源表；失败不回退。单文件 MSP/MGF 保持原加载路径。
    manifest_mode = _is_manifest_reference(reference_path)
    from src.tools.reference_library import (
        PrecursorWindowIndex,
        TheoreticalPrecursorIndex,
        load_manifest_library,
    )

    if manifest_mode:
        manifest_result = load_manifest_library(reference_path, output_dir)
        references = manifest_result.spectra
        ref_source = manifest_result.source_description
    else:
        references, ref_source = _load_reference_spectra(reference_path, input_dir)
    if not queries:
        raise RuntimeError("查询谱为空：differential_spectra.mgf 未解析出任何谱图")
    # manifest 模式：被模式/类型严格过滤或去重后为空视为「无命中」，输出空结果表；
    # 单文件模式保持原有「参考谱库为空」报错行为。
    if not references and not manifest_mode:
        raise RuntimeError("参考谱库为空：无法进行谱库匹配")

    # ---- 化学证据分类：可计算（理论索引）vs 不可解析/冲突（库值粗筛 + unverified） ----
    chemistry = {
        id(reference): theoretical_precursor_mz(
            getattr(reference, "formula", ""),
            getattr(reference, "adduct", ""),
            ionmode=getattr(reference, "ionmode", ""),
        )
        for reference in references
    }
    # 同谱 formula/adduct 冲突的记录必须标 unknown，不能各自按 query 择优当可靠。
    metadata_conflict_ids = {
        id(reference) for reference in references if getattr(reference, "metadata_conflict", False)
    }
    unverifiable = [
        r for r in references
        if chemistry[id(r)].status != "verified" or id(r) in metadata_conflict_ids
    ]
    position_of = {id(reference): index for index, reference in enumerate(references)}

    record_tolerance_active = precursor_mz_tol_da is not None and precursor_mz_tol_da > 0
    theory_index: Any | None = None
    legacy_record_index: Any | None = None
    unverifiable_record_index: Any | None = None
    if theoretical_active:
        da_screen = float(precursor_mz_tol_da) if record_tolerance_active else None
        theory_index = TheoreticalPrecursorIndex(
            references, ppm_tolerance=validated_ppm, da_tolerance=da_screen
        )
        if manifest_mode and record_tolerance_active:
            unverifiable_record_index = PrecursorWindowIndex(unverifiable, precursor_mz_tol_da)
    elif manifest_mode and record_tolerance_active:
        legacy_record_index = PrecursorWindowIndex(references, precursor_mz_tol_da)

    def _record_candidates(query: _Spectrum, refs: list[_Spectrum], index: Any | None) -> list[_Spectrum]:
        if index is not None:
            return index.candidates(query.precursor_mz)
        if record_tolerance_active:
            return [r for r in refs if not _precursor_filtered(query, r, precursor_mz_tol_da)]
        return list(refs)

    batch_lookup: dict[tuple[int, int], tuple[float, dict[str, object] | None]] = {}
    use_batch = batch_scorer is not None
    if batch_scorer is not None:
        for item in batch_scorer(queries, references):
            q_idx, r_idx = int(item[0]), int(item[1])
            if not (0 <= q_idx < len(queries) and 0 <= r_idx < len(references)):
                continue
            extra = item[3] if len(item) > 3 else None
            batch_lookup[(q_idx, r_idx)] = (float(item[2]), extra)
    elif sim is None:
        raise ValueError("sim 与 batch_scorer 至少提供一个")

    narrow_window = theoretical_active or record_tolerance_active
    rows: list[dict[str, object]] = []
    audit_rows: list[dict[str, object]] = []
    rejection_rows: list[dict[str, object]] = []
    unverified_rows: list[dict[str, object]] = []
    query_audit_rows: list[dict[str, object]] = []

    for q_idx, q in enumerate(queries):
        # ---- 质量索引阶段：得到窄窗候选（pass/conflict）与不可解析粗筛候选 ----
        specs: dict[int, tuple[_Spectrum, float | None, float | None, str]] = {}
        if theoretical_active and theory_index is not None:
            for reference, theory, error in theory_index.screening_candidates(q.precursor_mz):
                specs[position_of[id(reference)]] = (reference, theory, error, "theoretical_conflict")
            for reference, theory, error in theory_index.candidates(q.precursor_mz):
                specs[position_of[id(reference)]] = (reference, theory, error, "theoretical_pass")
            for reference in _record_candidates(q, unverifiable, unverifiable_record_index):
                status = (
                    "metadata_conflict"
                    if id(reference) in metadata_conflict_ids
                    else "unverified_chemistry"
                )
                specs.setdefault(position_of[id(reference)], (reference, None, None, status))
        else:
            for reference in _record_candidates(q, references, legacy_record_index):
                status = "metadata_conflict" if id(reference) in metadata_conflict_ids else "legacy"
                specs[position_of[id(reference)]] = (reference, None, None, status)

        ordered_specs = [specs[index] for index in sorted(specs)]
        # 统计（query audit）
        n_theoretical_window = sum(1 for spec in ordered_specs if spec[3] == "theoretical_pass")
        n_mass_conflicts = sum(1 for spec in ordered_specs if spec[3] == "theoretical_conflict")
        n_unverified_window = sum(
            1 for spec in ordered_specs if spec[3] in ("unverified_chemistry", "metadata_conflict")
        )
        n_metadata_conflict_window = sum(
            1 for spec in ordered_specs if spec[3] == "metadata_conflict"
        )

        scored_pass: list[tuple[float, int, _Spectrum, dict[str, object] | None, dict[str, object]]] = []
        n_pass = 0
        n_rejected = 0
        n_unverified = 0
        n_metadata_conflicts = 0
        pass_identities: set[str] = set()

        for reference, theory, error, mass_status in ordered_specs:
            if use_batch:
                entry = batch_lookup.get((q_idx, position_of[id(reference)]))
                if entry is None:
                    continue
                score, extra = entry
            else:
                try:
                    score = float(sim(q, reference))  # type: ignore[misc]
                except Exception:
                    continue
                extra = None
            if not math.isfinite(score):
                continue
            n_match = _count_matching_peaks(q.peaks, reference.peaks, mz_tol_da)
            query_mz, ref_mz = q.precursor_mz, reference.precursor_mz
            query_valid = query_mz is not None and math.isfinite(query_mz) and query_mz > 0
            ref_valid = ref_mz is not None and math.isfinite(ref_mz) and ref_mz > 0
            library_delta_da = (query_mz - ref_mz) if (query_valid and ref_valid) else None
            library_delta_ppm = (
                (query_mz - ref_mz) / query_mz * 1e6 if (query_valid and ref_valid) else None
            )
            theoretical_delta_da = None
            theoretical_delta_ppm = None
            if theory is not None and query_valid:
                theoretical_delta_da = query_mz - theory
                theoretical_delta_ppm = error if error is not None else (query_mz - theory) / theory * 1e6
            chem = chemistry[id(reference)]
            base: dict[str, object] = {
                "feature_id": q.feature_id,
                "feature_namespace": query_namespace,
                "query_precursor_mz": query_mz,
                "ref_id": reference.feature_id,
                "ref_precursor_mz": ref_mz,
                "precursor_delta_da": abs(library_delta_da) if library_delta_da is not None else None,
                "precursor_delta_ppm": (
                    abs(library_delta_ppm) if library_delta_ppm is not None else None
                ),
                "configured_precursor_tolerance_da": precursor_mz_tol_da,
                "configured_fragment_tolerance_da": mz_tol_da,
                "evidence_level": "spectral_library_candidate",
                "precursor_constraint_active": record_tolerance_active,
                "mass_status": mass_status,
                "mass_policy": precursor_mass_policy,
                "formula": chem.formula,
                "adduct": chem.adduct,
                "charge": chem.charge,
                "adduct_normalized": chem.normalized_adduct,
                "adduct_parse_reason": chem.reason,
                "metadata_conflict_reason": getattr(reference, "metadata_conflict_reason", ""),
                "library_delta_da": library_delta_da,
                "library_delta_ppm": library_delta_ppm,
                "theoretical_mz": theory,
                "theoretical_delta_da": theoretical_delta_da,
                "theoretical_delta_ppm": theoretical_delta_ppm,
                "configured_ppm_tolerance": validated_ppm,
                "precursor_mass_parameter_source": precursor_mass_parameter_source,
                "query_precursor_text": getattr(q, "precursor_mz_text", ""),
                "reference_precursor_text": getattr(reference, "precursor_mz_text", ""),
                "evidence_type": _evidence_type(mass_status, record_tolerance_active, analog_evidence),
            }
            if mass_status == "theoretical_conflict":
                # 可计算理论冲突：不得由库记录舍入救回，保留拒绝证据
                n_rejected += 1
                if narrow_window:
                    rejection_rows.append({
                        **base,
                        "reason": "theoretical_ppm_exceeds_tolerance",
                        "score": round(score, 6),
                        "n_matched_peaks": n_match,
                        "min_match_peaks": min_match_peaks,
                        "min_score": min_score,
                        "top_k": top_k,
                    })
                continue
            if mass_status in ("unverified_chemistry", "metadata_conflict"):
                if record_tolerance_active and _precursor_filtered(q, reference, precursor_mz_tol_da):
                    continue
                if n_match < min_match_peaks or score < min_score:
                    n_rejected += 1
                    reason = (
                        "below_min_match_peaks" if n_match < min_match_peaks else "below_min_score"
                    )
                    if narrow_window:
                        rejection_rows.append({**base, "reason": reason, "score": round(score, 6),
                                               "n_matched_peaks": n_match, "min_match_peaks": min_match_peaks,
                                               "min_score": min_score, "top_k": top_k})
                    continue
                if mass_status == "metadata_conflict":
                    n_metadata_conflicts += 1
                    unverified_reason = "library_metadata_conflict"
                else:
                    unverified_reason = "unresolvable_chemistry_metadata"
                n_unverified += 1
                unverified_rows.append({
                    **base,
                    "reason": unverified_reason,
                    "score": round(score, 6),
                    "n_matched_peaks": n_match,
                })
                continue
            if n_match < min_match_peaks or score < min_score:
                n_rejected += 1
                reason = "below_min_match_peaks" if n_match < min_match_peaks else "below_min_score"
                if narrow_window:
                    rejection_rows.append({**base, "reason": reason, "score": round(score, 6),
                                           "n_matched_peaks": n_match, "min_match_peaks": min_match_peaks,
                                           "min_score": min_score, "top_k": top_k})
                continue
            scored_pass.append((score, n_match, reference, extra, base))
            n_pass += 1
            identity = reference.inchi_key or reference.smiles or reference.name or reference.feature_id
            pass_identities.add(identity)

        scored_pass.sort(key=lambda item: item[0], reverse=True)
        for score, n_match, reference, extra, base in scored_pass[:top_k]:
            rows.append(_make_row(q, reference, score, n_match, mode, extra, manifest=manifest_mode))
            audit_rows.append({**base, "score": round(score, 6), "n_matched_peaks": n_match})

        if n_pass > 0:
            status = "hit"
        elif n_unverified > 0:
            status = "unverified_only"
        elif n_mass_conflicts > 0 or n_rejected > 0:
            status = "rejected_all"
        else:
            status = "no_library_window"
        query_audit_rows.append({
            "feature_id": q.feature_id,
            "feature_namespace": query_namespace,
            "query_precursor_mz": q.precursor_mz,
            "query_precursor_text": getattr(q, "precursor_mz_text", ""),
            "query_formula": getattr(q, "formula", ""),
            "query_adduct": getattr(q, "adduct", ""),
            "query_charge": getattr(q, "charge", ""),
            "mass_policy": precursor_mass_policy,
            "configured_ppm_tolerance": validated_ppm,
            "configured_precursor_tolerance_da": precursor_mz_tol_da,
            "configured_fragment_tolerance_da": mz_tol_da,
            "min_score": min_score,
            "min_match_peaks": min_match_peaks,
            "top_k": top_k,
            "n_theoretical_window": n_theoretical_window,
            "n_mass_conflicts": n_mass_conflicts,
            "n_unverified_window": n_unverified_window,
            "n_metadata_conflict_window": n_metadata_conflict_window,
            "n_pass": n_pass,
            "n_rejected": n_rejected,
            "n_unverified": n_unverified,
            "n_metadata_conflicts": n_metadata_conflicts,
            "n_pass_identities": len(pass_identities),
            "status": status,
            "reference_source": ref_source,
        })

    out_csv = os.path.join(output_dir, f"{result_name}_result.csv")
    _write_result_csv(
        out_csv,
        rows,
        extra_columns=_MANIFEST_RESULT_COLUMNS if manifest_mode else None,
    )
    out_mode = os.path.join(output_dir, f"{result_name}_mode.txt")
    _write_mode_txt(out_mode, result_name, mode, ref_source, reason)

    pd.DataFrame(audit_rows, columns=_AUDIT_COLUMNS).to_csv(
        os.path.join(output_dir, f"{result_name}_candidate_audit.csv"), index=False
    )
    pd.DataFrame(rejection_rows, columns=_REJECTION_COLUMNS).to_csv(
        os.path.join(output_dir, f"{result_name}_candidate_rejections.csv"), index=False
    )
    pd.DataFrame(unverified_rows, columns=_UNVERIFIED_COLUMNS).to_csv(
        os.path.join(output_dir, f"{result_name}_candidate_unverified.csv"), index=False
    )
    # 每个实际 query 都给命中/无库窗口/分数不足/质量冲突/仅未验证/多身份状态。
    # 命名说明：设计文档写 annotation_query_audit.csv；此处用 <tool>_query_audit.csv
    # 以避免 7 个工具共用 output_dir 时互相覆盖（每工具一份、按 feature_id 连接）。
    pd.DataFrame(query_audit_rows, columns=_QUERY_AUDIT_COLUMNS).to_csv(
        os.path.join(output_dir, f"{result_name}_query_audit.csv"), index=False
    )
    _write_json_payload(
        os.path.join(output_dir, f"{result_name}_method_audit.json"),
        {
            "tool": result_name,
            "actual_mode": mode,
            "reference_source": ref_source,
            "mass_policy": precursor_mass_policy,
            "precursor_mz_tol_da": precursor_mz_tol_da,
            "precursor_ppm_tolerance": validated_ppm,
            "precursor_mass_parameter_source": precursor_mass_parameter_source,
            "fragment_mz_tol_da": mz_tol_da,
            "min_score": min_score,
            "min_match_peaks": min_match_peaks,
            "top_k": top_k,
            "analog_evidence": analog_evidence,
            "manifest_mode": manifest_mode,
            "n_queries": len(queries),
            "n_references": len(references),
            "n_verified_chemistry_references": len(references) - len(unverifiable),
            "n_unverifiable_chemistry_references": len(unverifiable) - len(metadata_conflict_ids),
            "n_metadata_conflict_references": len(metadata_conflict_ids),
            "n_result_rows": len(rows),
            "n_mass_conflict_rejections": sum(
                1 for row in rejection_rows if row.get("reason") == "theoretical_ppm_exceeds_tolerance"
            ),
            "n_rejection_rows": len(rejection_rows),
            "n_unverified_rows": len(unverified_rows),
            "n_metadata_conflict_rows": sum(
                1 for row in unverified_rows if row.get("reason") == "library_metadata_conflict"
            ),
        },
    )

    print(f"\n[{result_name}] 完成 (实际模式: {mode})")
    print(f"  查询谱 {len(queries)} 条 | 参考谱 {len(references)} 条 ({ref_source}) | 匹配行 {len(rows)} 条")
    print(f"  结果文件: {out_csv}")
    print(f"  模式记录: {out_mode}")


# ---------------------- 7 个 library_match_* 工具实现 ----------------------

def library_match_jaccard_impl(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    mz_tol_da: float = 0.02,  # JS5: 与 cosine 统一容差默认
    min_match_peaks: int = 3,
    min_score: float = 0.2,
    top_k: int = 3,
    intensity_power: float = 1.0,  # JS3: 保留签名，不再生效（官方 Jaccard 为二元集合语义）
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """Jaccard 谱库匹配（纯 Python，容差 Jaccard：J = m / (n_A + n_B - m)）。

    Parameters
    ----------
    input_dir : str
        含 differential_spectra.mgf 与 differential_feature_table.csv 的输入目录。
    output_dir : str
        结果输出目录。
    reference_path : str, optional
        参考谱库（MSP/MGF）路径；缺省时搜索 input_dir 下 reference_library.*，
        仍无则用内置小样本（结果仅供参考）。
    mz_tol_da : float, default=0.02
        峰匹配容差（Da，JS5）。
    min_match_peaks : int, default=3
        至少的**一对一**匹配峰数（审计 4.2-5 口径统一）。
    min_score : float, default=0.2
        保留的最小 Jaccard 相似度。
    top_k : int, default=3
        每个查询特征保留的匹配数。
    intensity_power : float, default=1.0
        【不再生效】仅保留参数签名兼容（JS3）：官方 Jaccard 为二元集合语义，
        强度不参与计算。
    precursor_mz_tol_da : float, optional
        前体 m/z 过滤窗（Da）；None 表示不做前体过滤。

    Notes
    -----
    JS6：谱级带容差 Jaccard 无统一官方出处；官方仅有 matchms IntersectMz
    （无容差、精确 m/z 交并比）与分子指纹 Jaccard（FingerprintSimilarity，
    与质谱峰无关）。本实现为容差推广：容差窗口贪心一对一匹配峰数 m
    （复用 cosine 匹配内核），J = m / (n_A + n_B - m)。

    Outputs
    -------
    <output_dir>/library_match_jaccard_result.csv : 匹配结果表（D23）
    <output_dir>/library_match_jaccard_mode.txt   : 实际模式记录
    """

    def sim(q: _Spectrum, r: _Spectrum) -> float:
        return _jaccard_similarity(q.peaks, r.peaks, mz_tol_da)

    _run_library_match(
        input_dir,
        output_dir,
        "library_match_jaccard",
        "jaccard",
        reference_path,
        min_score,
        top_k,
        min_match_peaks,
        mz_tol_da,
        precursor_mz_tol_da,
        reason="",
        sim=sim,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )


def library_match_cosine_impl(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    mz_tol_da: float = 0.02,  # CS4: 高分辨推荐容差（GNPS 官方低分辨默认 0.5 Da）
    min_match_peaks: int = 3,
    min_score: float = 0.2,
    top_k: int = 3,
    mz_power: float = 0.0,
    intensity_power: float = 0.5,  # CS1: sqrt 变换
    precursor_mz_tol_da: float | None = 0.02,
    use_precursor_shift: bool = False,  # CS6: 前体质量位移匹配
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """Cosine 谱库匹配（纯 Python，modified-cosine：sqrt 变换 + 容差窗口贪心一对一）。

    官方出处（CS1-8）：Watrous J. et al., PNAS 2012, 109(26):E1743-E1752,
    doi:10.1073/pnas.1203689109；GNPS 官方实现 mwang87/GNPS_sharedcode
    spectrum_alignment.py（sqrt_normalize_spectrum / find_match_peaks_efficient /
    score_alignment）。mz_tol_da 默认 0.02 Da 对标 GNPS 高分辨推荐值
    （官方低分辨工作流默认 0.5 Da，networking.md 参数表；CS4）。
    min_match_peaks 语义为**一对一**匹配峰数（审计 4.2-5 口径统一）。

    参数语义同 library_match_jaccard_impl，额外：
    mz_power : float, default=0.0
        m/z 加权指数（modified-cosine 的 m/z power，GNPS 主流程默认 0）。
    precursor_mz_tol_da : float or None, default=0.02
        前体 m/z 过滤窗（Da）；排除缺失/无效前体和窗外参考谱。
        显式传 None 或非正数可关闭过滤，用于类似物检索。
    use_precursor_shift : bool, default=False
        启用前体质量位移匹配（CS6，按 matchms ModifiedCosineGreedy 语义）：
        |pm_q - pm_r| > mz_tol_da 时叠加位移峰匹配（零位移与位移匹配并集）。
    """
    def sim(q: _Spectrum, r: _Spectrum) -> float:
        return _cosine_similarity(
            q.peaks,
            r.peaks,
            mz_tol_da,
            mz_power,
            intensity_power,
            use_precursor_shift=use_precursor_shift,
            precursor_mz_q=q.precursor_mz,
            precursor_mz_r=r.precursor_mz,
        )

    _run_library_match(
        input_dir,
        output_dir,
        "library_match_cosine",
        "cosine",
        reference_path,
        min_score,
        top_k,
        min_match_peaks,
        mz_tol_da,
        precursor_mz_tol_da,
        reason="",
        sim=sim,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
        analog_evidence=use_precursor_shift,
    )


def library_match_spectral_entropy_impl(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    mz_tol_da: float = 0.02,  # SE11: 官方 ms2_tolerance_in_da 默认
    min_score: float = 0.3,
    top_k: int = 3,
    precursor_mz_tol_da: float | None = None,
    noise_threshold: float = 0.01,  # SE3: 相对去噪阈值（0 禁用）
    min_mz: float = -1.0,  # SE7: m/z 范围裁剪（-1 禁用）
    max_mz: float = -1.0,  # SE7
    max_peak_num: int = -1,  # SE7: 峰数上限（-1 不裁）
    weighted: bool = True,  # SE6: 熵强度加权变体（官方默认入口）
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """谱熵相似度谱库匹配（纯 Python，Li 2021 谱熵，对峰覆盖度不敏感）。

    官方出处（SE1-9）：Li Y. et al., Nat. Methods 18:1524-1531 (2021)，
    doi:10.1038/s41592-021-01231-y；官方实现 ms_entropy 1.5.0
    calculate_entropy_similarity。

    参数语义同 library_match_jaccard_impl；谱熵工具不要求最小共享峰数。
    新增参数（对应审计编号，公式细节见 _spectral_entropy_similarity）：
    noise_threshold : float, default=0.01
        相对去噪阈值：I < noise_threshold * max(I) 剔除（0 禁用，SE3）。
    min_mz / max_mz : float, default=-1
        m/z 范围裁剪（-1 禁用，SE7）。
    max_peak_num : int, default=-1
        峰数上限（-1 不裁，SE7）。
    weighted : bool, default=True
        熵强度加权变体：逐谱 nat 熵 S，S<3 时 w=0.25+0.25*S、I←I^w、再归一化
        （SE6，官方当前默认入口）。
    """
    def sim(q: _Spectrum, r: _Spectrum) -> float:
        return _spectral_entropy_similarity(
            q.peaks,
            r.peaks,
            mz_tol_da,
            noise_threshold=noise_threshold,
            min_mz=min_mz,
            max_mz=max_mz,
            max_peak_num=max_peak_num,
            weighted=weighted,
        )

    _run_library_match(
        input_dir,
        output_dir,
        "library_match_spectral_entropy",
        "spectral_entropy",
        reference_path,
        min_score,
        top_k,
        0,
        mz_tol_da,
        precursor_mz_tol_da,
        reason="",
        sim=sim,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )


def library_match_spec2vec_impl(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    spec2vec_model_path: str | None = None,
    mz_tol_da: float = 0.01,
    min_score: float = 0.2,
    top_k: int = 3,
    intensity_weighting_power: float = 0.5,
    allowed_missing_percentage: float = 10.0,  # S2V-3: 官方默认
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """Spec2Vec 谱库匹配（FR-T4；Huber 2021 Nat. Mach. Intell.
    doi:10.1038/s42256-020-00234-6）。

    优先加载官方预训练权重（gensim Word2Vec，matchms 生态）；权重缺失/加载
    失败时回退 cosine，实际模式写入结果与 mode.txt。
    输入谱经官方预处理链（S2V-1/2：normalize_intensities 等）后送入 pair；
    打分异常按 S2V-5 打印可见告警（数据问题），不伪装成权重回退。
    """
    scorer, mode, reason = _load_spec2vec(spec2vec_model_path, intensity_weighting_power, allowed_missing_percentage)
    if scorer is None:

        def sim(q: _Spectrum, r: _Spectrum) -> float:
            # CS1: 回退 cosine 与余弦工具口径统一（sqrt 变换 + 容差窗口单一一对一匹配）
            return _cosine_similarity(q.peaks, r.peaks, mz_tol_da)

    else:

        def sim(q: _Spectrum, r: _Spectrum) -> float:
            return _spec2vec_similarity(scorer, q, r)

    _run_library_match(
        input_dir,
        output_dir,
        "library_match_spec2vec",
        mode,
        reference_path,
        min_score,
        top_k,
        0,
        mz_tol_da,
        precursor_mz_tol_da,
        reason=reason,
        sim=sim,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )


def library_match_ms2deepscore_impl(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    ms2deepscore_model_path: str | None = None,
    mz_tol_da: float = 0.01,
    ion_mode: str = "positive",
    min_score: float = 0.5,
    top_k: int = 3,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """MS2DeepScore 谱库匹配（matchms 生态；Huber 2021 J. Cheminform.
    doi:10.1186/s13321-021-00558-4）。

    优先加载官方 torch 预训练权重（dual-mode 单一 ms2deepscore_model.pt，
    一个模型覆盖正负离子，M2D-1/2）；缺失或加载失败时回退 spectral_entropy，
    实际模式写入结果与 mode.txt。输入谱经与 spec2vec 相同的官方预处理链
    （M2D-3：normalize_intensities + m/z 窗 + 峰数下限）。
    """
    scorer, mode, reason = _load_ms2deepscore(ms2deepscore_model_path, ion_mode)
    if scorer is None:

        def sim(q: _Spectrum, r: _Spectrum) -> float:
            return _spectral_entropy_similarity(q.peaks, r.peaks, mz_tol_da)

    else:

        def sim(q: _Spectrum, r: _Spectrum) -> float:
            return _ms2deepscore_similarity(scorer, q, r, ion_mode)  # M2D-4: 注入 ionmode 元数据

    _run_library_match(
        input_dir,
        output_dir,
        "library_match_ms2deepscore",
        mode,
        reference_path,
        min_score,
        top_k,
        0,
        mz_tol_da,
        precursor_mz_tol_da,
        reason=reason,
        sim=sim,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )


def library_match_blink_impl(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    blink_pos_model: str | None = None,
    blink_neg_model: str | None = None,
    ion_mode: str = "positive",
    min_predicted_score: float = 0.005,
    top_k: int = 3,
    mz_tol_da: float = 0.01,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """BLINK（REM-BLINK）谱库匹配。

    优先集成官方预训练 RandomForest 权重（全对全批量打分）；包或权重缺失、
    权重与当前 sklearn 不兼容时回退 cosine，实际模式写入结果与 mode.txt。
    已知局限（BLK-7）：官方 CLI 会按查询离子模式剔除相反 ionmode 的参考谱
    （blink.py main() L281-290）；因参考谱元数据无 ionmode 字段、实现成本高，
    本工具未复刻该过滤——若参考库混合正负离子模式，REM 分数可能受异模式对污染。
    权重加载失败时的 reason 含 sklearn 版本兼容提示（BLK-1）。
    """
    resource, mode, reason = _load_blink(blink_pos_model, blink_neg_model, ion_mode)
    batch_scorer: Callable[  # noqa: E731
        [list[_Spectrum], list[_Spectrum]],
        list[tuple[int, int, float, dict[str, object]]],
    ] | None = None
    if resource is None:
        sim: Callable[[_Spectrum, _Spectrum], float] | None = lambda q, r: _cosine_similarity(q.peaks, r.peaks, mz_tol_da)  # noqa: E731
        min_score = 0.0
    else:
        sim = None

        def _blink_batch(
            queries: list[_Spectrum],
            references: list[_Spectrum],
        ) -> list[tuple[int, int, float, dict[str, object]]]:
            return _blink_score_all(queries, references, resource, min_predicted_score)

        batch_scorer = _blink_batch
        min_score = 0.0

    _run_library_match(
        input_dir,
        output_dir,
        "library_match_blink",
        mode,
        reference_path,
        min_score,
        top_k,
        0,
        mz_tol_da,
        precursor_mz_tol_da,
        reason=reason,
        sim=sim,
        batch_scorer=batch_scorer,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )


def library_match_msbert_impl(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    msbert_model_dir: str | None = None,
    mz_tol_da: float = 0.01,
    min_score: float = 0.5,
    top_k: int = 3,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """MS-BERT 谱库匹配（Lai 2024 Anal. Chem. doi:10.1021/acs.analchem.4c02426）。

    官方权重托管于 HuggingFace（本环境网络不可达）。若提供本地 checkpoint
    （models/msbert/ 或 msbert_model_dir，需 config.json + 权重文件 +
    tokenizer 文件，MSB-5），以 MS-BERT 嵌入余弦匹配；否则回退 spectral_entropy
    并记录受限原因（T9.10.9 / FR-T4）。
    已知局限（MSB-2/3）：token 化与池化为**近似实现**，待官方 checkpoint/
    推理代码逐字段对齐；当前环境 HF 不可达故维持回退路径。
    """
    resource, mode, reason = _load_msbert(msbert_model_dir)
    if resource is None:

        def sim(q: _Spectrum, r: _Spectrum) -> float:
            return _spectral_entropy_similarity(q.peaks, r.peaks, mz_tol_da)

    else:

        def sim(q: _Spectrum, r: _Spectrum) -> float:
            return _msbert_similarity(resource, q, r)

    _run_library_match(
        input_dir,
        output_dir,
        "library_match_msbert",
        mode,
        reference_path,
        min_score,
        top_k,
        0,
        mz_tol_da,
        precursor_mz_tol_da,
        reason=reason,
        sim=sim,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )
