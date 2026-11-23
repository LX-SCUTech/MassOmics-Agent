"""多谱库清单（manifest）加载、过滤、去重与审计 helper（step10 谱库匹配）。

清单契约（schema_version=1）::

    {
      "schema_version": 1,
      "name": "union-2026",
      "ion_mode": "positive" | "negative" | "any",
      "libraries": [
        {"id": "A", "path": "a.msp", "sha256": "<64 hex>", "url": "https://..."}
      ]
    }

边界与约定
----------
- ``path`` 相对 manifest 文件所在目录解析；文件缺失显式报错。
- 当前多库仅支持 MSP；其他扩展名（含 MGF）显式 ``ValueError``，不回退。
- schema_version 非 1 / ion_mode 非法 / id 缺失或重复 / sha256 非法或校验失败 /
  libraries 非法：全部显式失败，不回退到单文件或内置小样本。
- 正/负模式严格过滤「未知 ionmode」与「相反模式」；``any`` 保留原模式，
  且去重键含 ionmode，不跨模式去重。
- 显式排除 GC/EI/non-MS2 谱：IONMODE / IONIZATION / INSTRUMENTTYPE 按 token
  精确匹配 ``ei``/``gc``/``electron``（含 GCMS/EIMS 连写变体，避免把 ESI /
  electrospray 误判为 EI），或 MSLEVEL 已解析且不等于 2。
- 非有限（nan/inf）峰与前体在解析期排除并写入 audit；某库无任何合法可解析谱时
  显式 ``ValueError``（按极性过滤后为空仍合法，表示「无命中」）。
- 完全重复 = 原前体 + 排序峰对 + identity(InChIKey 否则 SMILES 否则 name，
  占位符 N/A/NA/none/nan/null 视为无值) + ionmode + 显式化学签名
  (formula/adduct 可解析时取理论质量与 adduct 化学量，否则回落原文)；重复保留全部来源
  （JSON 落入 ref_sources，含 library/path/index/name/accession），
  不同异构体/谱不合并。
- 化学兼容校验（dedup 政策 v2）：同谱层键但显式 formula/adduct 冲突的记录不合并为
  首条，各自保留并写入 ``reference_library_chemical_conflicts.csv``；不同名字/同义词
  仍按 identity 正常合并，不一律判冲突。
- 理论质量索引：``TheoreticalPrecursorIndex`` 只索引显式 formula+adduct 可计算的理论
  m/z，避免库值舍入（如 319.0）在绝对 Da 预筛时丢掉正例；不可解析记录由调用方走库值
  粗筛并单列 unverified。
- 库按 manifest 顺序；输出 ``reference_library_audit.json`` /
  ``reference_provenance.csv`` / ``reference_library_duplicates.csv`` /
  ``reference_library_chemical_conflicts.csv``。

本模块只依赖 stdlib + step10 的 ``_Spectrum`` / ``_parse_msp``（后者的 import 放在
此模块顶层没有循环风险：step10 仅在运行期惰性 import 本模块）。
"""

from __future__ import annotations

import bisect
import csv
import hashlib
import json
import math
import os
import re
from dataclasses import dataclass
from typing import Any

from src.tools.precursor_chemistry import (
    parse_adduct,
    parse_formula,
    ppm_error,
    theoretical_precursor_mz,
)
from src.tools.step10_library_matching import _parse_msp

_SUPPORTED_SCHEMA_VERSION = 1
# 去重政策版本：v2 起去重键包含显式 formula/adduct，化学声明冲突不再合并为首条
_DEDUP_POLICY_VERSION = "2"
_VALID_ION_MODES = ("positive", "negative", "any")
_HEX_DIGITS = set("0123456789abcdef")
_MSP_EXTENSION = ".msp"
# GC/EI 类型判断的显式 token（按分隔符切词后精确匹配；连写变体见 _token_is_gc_ei）
_EXCLUDED_ION_TOKENS = frozenset({"ei", "gc", "electron"})
# identity 中视为「无值」的占位符（大小写不敏感）
_EMPTY_IDENTITY_TOKENS = frozenset({"", "n/a", "na", "none", "nan", "null"})
_TOKEN_SPLITTER = re.compile(r"[^a-z0-9]+")
# bisect 窗口安全边界：先放宽窗口再以精确 abs 门槛复核（规避浮点边界丢候选）
_BISECT_MARGIN = 1e-9
# 精确复核的浮点松弛：只用于同一误差定义下的边界，不扩大科学允许误差
_PPM_EPS = 1e-9
_DA_EPS = 1e-9
_PROVENANCE_FILENAME = "reference_provenance.csv"
_DUPLICATE_FILENAME = "reference_library_duplicates.csv"
_CONFLICT_FILENAME = "reference_library_chemical_conflicts.csv"
_AUDIT_FILENAME = "reference_library_audit.json"

# 完全重复键：identity + 原前体 + 排序后峰对 + ionmode + 显式化学签名
_DedupKey = tuple[str, float | None, tuple[tuple[float, float], ...], str, tuple[Any, ...]]

_PROVENANCE_COLUMNS = [
    "ref_id",
    "library",
    "source_libraries",
    "name",
    "accession",
    "ionmode",
    "precursor_mz",
    "inchi_key",
    "smiles",
    "formula",
    "adduct",
    "charge",
    "n_sources",
    "source_path",
    "source_index",
    "ref_sources",
]
_DUPLICATE_COLUMNS = [
    "ref_id",
    "library",
    "source_path",
    "source_index",
    "name",
    "accession",
    "ionmode",
    "precursor_mz",
    "ref_sources",
]
_CONFLICT_COLUMNS = [
    "spectral_group",
    "ref_id",
    "library",
    "source_path",
    "source_index",
    "name",
    "accession",
    "ionmode",
    "precursor_mz",
    "formula",
    "adduct",
    "chemical_signature",
    "ref_sources",
]


def is_manifest_path(reference_path: str | None) -> bool:
    """reference_path 是否为多谱库 manifest（以 .json 结尾）。"""
    return bool(reference_path) and str(reference_path).lower().endswith(".json")


@dataclass
class ManifestLibrary:
    """manifest 加载结果：去重后的参考谱 + 审计/来源记录。"""

    reference_path: str
    name: str
    ion_mode: str
    spectra: list[Any]
    audit: dict[str, Any]
    provenance: list[dict[str, Any]]
    duplicates: list[dict[str, Any]]
    source_description: str


@dataclass
class _LibraryEntry:
    id: str
    rel_path: str
    resolved_path: str
    sha256: str
    url: str
    spectra: list[Any]
    stats: dict[str, int]
    # selected 保留 (原谱在库内的序号, 谱对象)，来源审计需用原始序号而非过滤后序号
    selected: list[tuple[int, Any]]
    excluded_by_ion_mode: int
    excluded_non_ms2_gc_ei: int
    duplicates_removed: int = 0
    contributed: int = 0


# =====================================================================
# 基础工具
# =====================================================================


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _valid_precursor(value: Any) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number) and number > 0


def _normalized_mode(value: str | None) -> str:
    return (value or "").strip().lower()


def _clean_identity_value(value: Any) -> str:
    """identity 候选值清洗：去除 N/A / NA / none / nan / null 等占位符（大小写不敏感）。"""
    text = str(value or "").strip()
    if text.lower() in _EMPTY_IDENTITY_TOKENS:
        return ""
    return text


def _identity(s: Any) -> str:
    """identity：先清洗占位符，再取 InChIKey 否则 SMILES 否则 name（全空时返回空串）。"""
    for value in (s.inchi_key, s.smiles, s.name):
        cleaned = _clean_identity_value(value)
        if cleaned:
            return cleaned
    return ""


def _chemical_signature(s: Any) -> tuple[Any, ...]:
    """显式化学声明签名：可解析时用理论质量/adduct 化学量，否则回落到原文。

    旧去重键没有 formula/adduct，导致「同谱但化学声明冲突」的记录被合并为首条。
    v2 把化学签名并入去重键：声明不同即保持 distinct（未知 vs 已知也不静默合并）。
    不同名字/同义词（identity 落在 InChIKey/SMILES/name）不因此判冲突。
    """
    formula_text = (getattr(s, "formula", "") or "").strip()
    adduct_text = (getattr(s, "adduct", "") or "").strip()
    if formula_text:
        parsed_formula = parse_formula(formula_text)
        formula_sig: tuple[Any, ...] = (
            ("mass", round(parsed_formula.mass, 6))
            if parsed_formula.ok and parsed_formula.mass is not None
            else ("raw", formula_text.casefold())
        )
    else:
        formula_sig = ("none",)
    if adduct_text:
        parsed_adduct = parse_adduct(adduct_text, ionmode=getattr(s, "ionmode", ""))
        adduct_sig: tuple[Any, ...] = (
            ("chem", parsed_adduct.multimer, round(parsed_adduct.mod_delta, 6), parsed_adduct.charge)
            if parsed_adduct.ok
            else ("raw", adduct_text.casefold())
        )
    else:
        adduct_sig = ("none",)
    return (formula_sig, adduct_sig)


def _dedup_key(s: Any) -> _DedupKey:
    """完全重复键：identity + 原前体 + **排序后**峰对 + ionmode + 显式化学签名。

    峰对先按 (m/z, 强度) 排序，保证同一组峰不同排列的谱视为完全重复。化学声明
    （formula/adduct）纳入键，声明冲突的同谱记录不再合并为首条。
    """
    precursor = None if s.precursor_mz is None else float(s.precursor_mz)
    peaks = tuple(sorted((float(mz), float(intensity)) for mz, intensity in s.peaks))
    return (_identity(s), precursor, peaks, _normalized_mode(s.ionmode), _chemical_signature(s))


def _spectral_key(key: _DedupKey) -> tuple[Any, ...]:
    """去掉化学签名的谱层键，用于识别「同谱化学冲突」。"""
    return key[:4]


def _stable_ref_id(key: _DedupKey) -> str:
    """由完全重复键派生稳定、全库不碰撞的 ref_id（内容哈希，跨运行稳定）。"""
    payload = json.dumps(
        {
            "identity": key[0],
            "precursor_mz": key[1],
            "peaks": [list(peak) for peak in key[2]],
            "ionmode": key[3],
            "chemistry": key[4],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return "ref_" + hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def _stable_spectral_id(spectral_key: tuple[Any, ...]) -> str:
    """谱层键的稳定短哈希（冲突审计分组用）。"""
    payload = json.dumps(
        {
            "identity": spectral_key[0],
            "precursor_mz": spectral_key[1],
            "peaks": [list(peak) for peak in spectral_key[2]],
            "ionmode": spectral_key[3],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return "spec_" + hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def _type_tokens(*values: Any) -> set[str]:
    """将 IONMODE / IONIZATION / INSTRUMENT 等值按非字母数字切分为小写 token 集合。"""
    tokens: set[str] = set()
    for value in values:
        for token in _TOKEN_SPLITTER.split(_normalized_mode(value)):
            if token:
                tokens.add(token)
    return tokens


def _token_is_gc_ei(token: str) -> bool:
    """token 是否为 GC/EI 指示（含 GCMS / EIMS 等连写变体）。

    更严格的 token 语义避免把 ``ESI`` / ``electrospray`` 误判为 EI：
    ``esi`` 不以 ``ei`` 开头、``electrospray`` 不以 ``electron`` 开头，均不命中。
    """
    if token in _EXCLUDED_ION_TOKENS:
        return True
    return token in {"gcms", "gcmsms", "eims", "eimsms", "electronionization", "electronimpact"}


def _is_gc_ei_or_non_ms2(s: Any) -> bool:
    """显式排除 GC/EI/non-MS2 谱。

    - IONMODE / IONIZATION / INSTRUMENT(TYPE) 的 token 命中 ``ei`` / ``gc`` /
      ``electron``（含 GCMS/EIMS 连写）视为 EI/GC；
    - MSLEVEL 已解析且不等于 2 视为非 MS2（未提供 MSLEVEL 时按 MS2 处理）。
    """
    tokens = _type_tokens(
        getattr(s, "ionmode", ""),
        getattr(s, "ionization", ""),
        getattr(s, "instrument", ""),
    )
    if any(_token_is_gc_ei(token) for token in tokens):
        return True
    ms_level = getattr(s, "ms_level", None)
    return ms_level is not None and ms_level != 2


def _select_for_mode(
    spectra: list[Any],
    ion_mode: str,
) -> tuple[list[tuple[int, Any]], int, int]:
    """按 manifest ion_mode 过滤；返回 (保留 (原序号, 谱) 列表, 模式排除数, 类型排除数)。

    正/负模式严格保留同名模式，未知 ionmode 与相反模式均排除；any 保留全部模式。
    保留的原谱序号用于来源审计（index 必须来自原谱而非过滤后序号）。
    """
    selected: list[tuple[int, Any]] = []
    excluded_mode = 0
    excluded_type = 0
    for index, s in enumerate(spectra):
        if _is_gc_ei_or_non_ms2(s):
            excluded_type += 1
            continue
        mode = _normalized_mode(s.ionmode)
        if ion_mode in ("positive", "negative") and mode != ion_mode:
            excluded_mode += 1
            continue
        selected.append((index, s))
    return selected, excluded_mode, excluded_type


def _write_json(path: str, payload: dict[str, Any]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def _write_csv(path: str, columns: list[str], rows: list[dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


class PrecursorWindowIndex:
    """按前体 m/z 排序的参考谱索引，用 bisect 取窗口内候选。

    语义与现行 ``precursor_mz_tol_da`` 门槛严格一致：仅保留前体有效（有限且 >0）
    的参考谱，窗口为闭区间 ``[q-tol, q+tol]``；查询前体缺失/无效时无候选。
    用于避免大库逐查询全扫；未启用前体过滤（None/<=0）时不应构造本索引。

    实现要点：bisect 只用放宽了安全边界的窗口（避免浮点边界丢候选），命中后再用
    精确 ``abs(diff) <= tol`` 复核；候选按 reference 传入顺序（manifest 原引用
    顺序）返回，保证同分情况下 top_k 选取与逐条扫描路径一致。
    """

    def __init__(self, references: list[Any], tolerance_da: float):
        self._tolerance = float(tolerance_da)
        pairs = [
            (float(r.precursor_mz), position, r)
            for position, r in enumerate(references)
            if _valid_precursor(r.precursor_mz)
        ]
        pairs.sort(key=lambda item: (item[0], item[1]))
        self._mz = [item[0] for item in pairs]
        self._positions = [item[1] for item in pairs]
        self._refs = [item[2] for item in pairs]

    def candidates(self, query_precursor_mz: float | None) -> list[Any]:
        if not _valid_precursor(query_precursor_mz):
            return []
        query = float(query_precursor_mz)  # type: ignore[arg-type]
        margin = max(_BISECT_MARGIN, abs(query) * 1e-12, self._tolerance * 1e-9)
        lower = query - self._tolerance - margin
        upper = query + self._tolerance + margin
        low = bisect.bisect_left(self._mz, lower)
        high = bisect.bisect_right(self._mz, upper)
        hits: list[tuple[int, Any]] = []
        for offset in range(low, high):
            mz = self._mz[offset]
            if abs(mz - query) <= self._tolerance:  # 精确门槛复核
                hits.append((self._positions[offset], self._refs[offset]))
        hits.sort(key=lambda item: item[0])  # 恢复 manifest 原引用顺序
        return [ref for _position, ref in hits]


class TheoreticalPrecursorIndex:
    """可计算 reference 的理论 m/z 索引（设计 D5 §9.2）。

    只索引显式 formula+adduct 可计算（``theoretical_precursor_mz`` 返回 verified）的
    reference，并按 **理论 m/z**（而非库记录值）用 bisect 建窗。这避免了库值舍入
    （如 Myricetin 记 319.0、理论 319.0448437）在 absolute-Da 预筛时丢掉正例。

    - ``candidates(q)``：ppm 通过窗。p = ppm/1e6，理论质量闭区间
      ``[q/(1+p), q/(1-p)]``，命中后用统一定义
      ``(q-theory)/theory*1e6`` 精确复核。
    - ``screening_candidates(q)``：可选的更宽 Da 粗筛窗（在理论质量上），用于把
      「质量冲突」候选记录进拒绝审计，而不是让它们静默消失。未提供 Da 容差时返回空。

    两个方法都保持 manifest 原引用顺序，浮点边界先放宽再精确复核。
    """

    def __init__(
        self,
        references: list[Any],
        ppm_tolerance: float | None = None,
        da_tolerance: float | None = None,
    ):
        if ppm_tolerance is None and da_tolerance is None:
            raise ValueError("TheoreticalPrecursorIndex 需要 ppm_tolerance 或 da_tolerance 之一")
        self._tol_ppm: float | None = None
        self._p: float | None = None
        if ppm_tolerance is not None:
            tol_ppm = float(ppm_tolerance)
            if not math.isfinite(tol_ppm) or tol_ppm <= 0 or tol_ppm >= 1e6:
                raise ValueError("ppm_tolerance 必须是有限且 0<ppm<1e6")
            self._tol_ppm = tol_ppm
            self._p = tol_ppm / 1e6
        self._tol_da: float | None = None
        if da_tolerance is not None:
            tol_da = float(da_tolerance)
            if not math.isfinite(tol_da) or tol_da <= 0:
                raise ValueError("da_tolerance 必须是有限正数")
            self._tol_da = tol_da

        entries: list[tuple[float, int, Any]] = []
        for position, reference in enumerate(references):
            # 同谱 formula/adduct 冲突的记录标记为 metadata_conflict，不可当作可靠
            # 质量证据进入理论索引（否则会各自按 query 择优，掩盖库元数据矛盾）。
            if getattr(reference, "metadata_conflict", False):
                continue
            precursor = theoretical_precursor_mz(
                getattr(reference, "formula", ""),
                getattr(reference, "adduct", ""),
                ionmode=getattr(reference, "ionmode", ""),
            )
            if precursor.status == "verified" and precursor.theoretical_mz is not None:
                entries.append((float(precursor.theoretical_mz), position, reference))
        entries.sort(key=lambda item: (item[0], item[1]))
        self._mz = [item[0] for item in entries]
        self._positions = [item[1] for item in entries]
        self._refs = [item[2] for item in entries]

    def _window(self, query: float, lower: float, upper: float) -> list[tuple[int, Any, float]]:
        margin = max(_BISECT_MARGIN, abs(query) * 1e-12, abs(upper - lower) * 1e-12)
        low = bisect.bisect_left(self._mz, lower - margin)
        high = bisect.bisect_right(self._mz, upper + margin)
        return [
            (self._positions[offset], self._refs[offset], self._mz[offset])
            for offset in range(low, high)
        ]

    def candidates(self, query_precursor_mz: float | None) -> list[tuple[Any, float, float | None]]:
        """ppm 通过窗候选：返回 [(ref, theoretical_mz, error_ppm), ...]（原引用顺序）。"""
        if self._p is None or not _valid_precursor(query_precursor_mz):
            return []
        query = float(query_precursor_mz)  # type: ignore[arg-type]
        lower = query / (1.0 + self._p)
        upper = query / (1.0 - self._p)
        hits: list[tuple[int, Any, float, float | None]] = []
        for position, reference, theory in self._window(query, lower, upper):
            error = ppm_error(query, theory)
            if error is not None and abs(error) <= self._tol_ppm + _PPM_EPS:  # type: ignore[operator]
                hits.append((position, reference, theory, error))
        hits.sort(key=lambda item: item[0])
        return [(reference, theory, error) for _position, reference, theory, error in hits]

    def screening_candidates(self, query_precursor_mz: float | None) -> list[tuple[Any, float, float | None]]:
        """Da 粗筛窗候选（在理论质量上）；用于拒绝审计。未配置 Da 容差时为空。"""
        if self._tol_da is None or not _valid_precursor(query_precursor_mz):
            return []
        query = float(query_precursor_mz)  # type: ignore[arg-type]
        hits: list[tuple[int, Any, float, float | None]] = []
        for position, reference, theory in self._window(query, query - self._tol_da, query + self._tol_da):
            if abs(query - theory) <= self._tol_da + _DA_EPS:
                hits.append((position, reference, theory, ppm_error(query, theory)))
        hits.sort(key=lambda item: item[0])
        return [(reference, theory, error) for _position, reference, theory, error in hits]


# =====================================================================
# manifest 校验 / 加载 / 去重
# =====================================================================


def _load_manifest_dict(manifest_path: str) -> dict[str, Any]:
    if not os.path.isfile(manifest_path):
        raise FileNotFoundError(f"参考谱库 manifest 不存在: {manifest_path}")
    try:
        with open(manifest_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise ValueError(f"参考谱库 manifest JSON 解析失败: {manifest_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"参考谱库 manifest 必须是 JSON 对象: {manifest_path}")
    return data


def _validate_manifest(data: dict[str, Any], manifest_path: str) -> tuple[str, str, list[dict[str, Any]]]:
    schema_version = data.get("schema_version")
    if schema_version != _SUPPORTED_SCHEMA_VERSION:
        raise ValueError(
            f"不支持的 manifest schema_version={schema_version!r}"
            f"（仅支持 {_SUPPORTED_SCHEMA_VERSION}）: {manifest_path}"
        )
    ion_mode = data.get("ion_mode")
    if ion_mode not in _VALID_ION_MODES:
        raise ValueError(
            f"manifest ion_mode 非法: {ion_mode!r}"
            f"（仅支持 {_VALID_ION_MODES}）: {manifest_path}"
        )
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        name = os.path.basename(manifest_path)
    libraries = data.get("libraries")
    if not isinstance(libraries, list) or not libraries:
        raise ValueError(f"manifest libraries 必须是非空列表: {manifest_path}")
    return str(name), str(ion_mode), libraries


def load_manifest_library(reference_path: str, output_dir: str) -> ManifestLibrary:
    """加载 manifest 多谱库，严格校验、过滤、去重，并写出审计与来源表。

    失败路径（文件缺失 / schema / ion_mode / id / sha256 / 非 MSP）一律显式抛错，
    不回退到单文件或内置样本。
    """
    manifest_path = os.path.abspath(reference_path)
    data = _load_manifest_dict(manifest_path)
    name, ion_mode, libraries = _validate_manifest(data, manifest_path)
    manifest_dir = os.path.dirname(manifest_path)

    entries: list[_LibraryEntry] = []
    seen_ids: set[str] = set()
    for position, raw in enumerate(libraries):
        if not isinstance(raw, dict):
            raise ValueError(f"manifest libraries[{position}] 必须是对象: {manifest_path}")
        lib_id = raw.get("id")
        if not isinstance(lib_id, str) or not lib_id.strip():
            raise ValueError(f"manifest libraries[{position}].id 必须是非空字符串: {manifest_path}")
        lib_id = lib_id.strip()
        if lib_id in seen_ids:
            raise ValueError(f"manifest library id 重复: {lib_id!r}: {manifest_path}")
        seen_ids.add(lib_id)

        rel_path = raw.get("path")
        if not isinstance(rel_path, str) or not rel_path.strip():
            raise ValueError(f"manifest library {lib_id!r}.path 必须是非空字符串: {manifest_path}")
        rel_path = rel_path.strip()
        resolved = os.path.normpath(os.path.join(manifest_dir, rel_path))
        if not os.path.isfile(resolved):
            raise FileNotFoundError(
                f"manifest library {lib_id!r} 文件不存在: {resolved}（path={rel_path}）"
            )
        extension = os.path.splitext(resolved)[1].lower()
        if extension != _MSP_EXTENSION:
            raise ValueError(
                f"manifest library {lib_id!r} 格式 {extension or '<none>'} 不支持："
                f"当前多谱库仅支持 MSP（{_MSP_EXTENSION}）: {resolved}"
            )

        digest = _sha256_file(resolved)
        expected = raw.get("sha256")
        if expected is not None:
            if (
                not isinstance(expected, str)
                or len(expected) != 64
                or any(ch not in _HEX_DIGITS for ch in expected.lower())
            ):
                raise ValueError(
                    f"manifest library {lib_id!r} sha256 非法（需 64 位十六进制）: {expected!r}"
                )
            if digest.lower() != expected.lower():
                raise ValueError(
                    f"manifest library {lib_id!r} sha256 校验失败: 期望 {expected.lower()}，"
                    f"实际 {digest}: {resolved}"
                )

        stats: dict[str, int] = {}
        spectra = _parse_msp(resolved, stats)
        if not spectra:
            # 无任何合法可解析谱的坏 MSP 不允许静默当「零命中」；
            # 注意：正常解析但被极性/类型过滤后为空仍是合法的「无命中」。
            raise ValueError(
                f"manifest library {lib_id!r} 未解析出任何合法谱图"
                f"（无有效峰或全部为非有限/非法数据）: {resolved}"
            )
        selected, excluded_mode, excluded_type = _select_for_mode(spectra, ion_mode)
        url = raw.get("url")
        entries.append(
            _LibraryEntry(
                id=lib_id,
                rel_path=rel_path,
                resolved_path=resolved,
                sha256=digest,
                url=str(url) if url is not None else "",
                spectra=spectra,
                stats=stats,
                selected=selected,
                excluded_by_ion_mode=excluded_mode,
                excluded_non_ms2_gc_ei=excluded_type,
            )
        )

    # ---- 全局去重（按 manifest 顺序；完全重复保留全部来源） ----
    canonical_order: list[_DedupKey] = []
    canonical: dict[_DedupKey, Any] = {}
    sources_by_key: dict[_DedupKey, list[dict[str, Any]]] = {}
    duplicate_events: list[tuple[_DedupKey, str, dict[str, Any], Any]] = []

    for entry in entries:
        for original_index, spectrum in entry.selected:
            # index 为原谱在该库内的序号（非过滤/去重后序号）；来源表必须可追溯到
            # accession 与化合物 name，不能只有 path/index。
            source = {
                "library": entry.id,
                "path": entry.rel_path,
                "resolved_path": entry.resolved_path,
                "index": original_index,
                "name": spectrum.name,
                "accession": spectrum.accession,
            }
            key = _dedup_key(spectrum)
            if key in canonical:
                sources_by_key[key].append(source)
                duplicate_events.append((key, entry.id, source, spectrum))
                entry.duplicates_removed += 1
            else:
                canonical[key] = spectrum
                canonical_order.append(key)
                sources_by_key[key] = [source]
                entry.contributed += 1

    ref_id_by_key: dict[_DedupKey, str] = {}
    used_ids: set[str] = set()
    for key in canonical_order:
        ref_id = _stable_ref_id(key)
        if ref_id in used_ids:
            suffix = 2
            while f"{ref_id}_{suffix}" in used_ids:
                suffix += 1
            ref_id = f"{ref_id}_{suffix}"
        used_ids.add(ref_id)
        ref_id_by_key[key] = ref_id
        spectrum = canonical[key]
        spectrum.feature_id = ref_id  # 技术 ID 全库唯一；name 保持化合物名
        spectrum.library = sources_by_key[key][0]["library"]
        spectrum.sources = json.dumps(sources_by_key[key], ensure_ascii=False)

    provenance_rows: list[dict[str, Any]] = []
    for key in canonical_order:
        spectrum = canonical[key]
        sources = sources_by_key[key]
        provenance_rows.append(
            {
                "ref_id": ref_id_by_key[key],
                "library": sources[0]["library"],
                "source_libraries": ";".join(dict.fromkeys(src["library"] for src in sources)),
                "name": spectrum.name,
                "accession": spectrum.accession,
                "ionmode": spectrum.ionmode,
                "precursor_mz": spectrum.precursor_mz,
                "inchi_key": spectrum.inchi_key,
                "smiles": spectrum.smiles,
                "formula": spectrum.formula,
                "adduct": getattr(spectrum, "adduct", ""),
                "charge": getattr(spectrum, "charge", ""),
                "n_sources": len(sources),
                "source_path": sources[0]["path"],
                "source_index": sources[0]["index"],
                "ref_sources": json.dumps(sources, ensure_ascii=False),
            }
        )

    duplicate_rows: list[dict[str, Any]] = []
    for key, library_id, source, spectrum in duplicate_events:
        duplicate_rows.append(
            {
                "ref_id": ref_id_by_key[key],
                "library": library_id,
                "source_path": source["path"],
                "source_index": source["index"],
                "name": spectrum.name,
                "accession": spectrum.accession,
                "ionmode": spectrum.ionmode,
                "precursor_mz": spectrum.precursor_mz,
                "ref_sources": json.dumps(sources_by_key[key], ensure_ascii=False),
            }
        )

    # ---- 化学兼容校验：同谱层键但显式化学声明不同 → 不合并，写冲突审计 ----
    spectral_groups: dict[tuple[Any, ...], list[_DedupKey]] = {}
    for key in canonical_order:
        spectral_groups.setdefault(_spectral_key(key), []).append(key)
    conflict_groups = {
        spectral_key: keys
        for spectral_key, keys in spectral_groups.items()
        if len({key[4] for key in keys}) > 1
    }
    conflict_rows: list[dict[str, Any]] = []
    for spectral_key, keys in conflict_groups.items():
        group_id = _stable_spectral_id(spectral_key)
        for key in keys:
            spectrum = canonical[key]
            # 标 unknown：同谱多个化学声明不能各自按 query 择优当可靠候选。
            spectrum.metadata_conflict = True
            spectrum.metadata_conflict_reason = (
                f"identical spectrum with conflicting formula/adduct declarations "
                f"(spectral_group={group_id})"
            )
            sources = sources_by_key[key]
            conflict_rows.append(
                {
                    "spectral_group": group_id,
                    "ref_id": ref_id_by_key[key],
                    "library": sources[0]["library"],
                    "source_path": sources[0]["path"],
                    "source_index": sources[0]["index"],
                    "name": spectrum.name,
                    "accession": spectrum.accession,
                    "ionmode": spectrum.ionmode,
                    "precursor_mz": spectrum.precursor_mz,
                    "formula": spectrum.formula,
                    "adduct": getattr(spectrum, "adduct", ""),
                    "chemical_signature": json.dumps(key[4], ensure_ascii=False, default=str),
                    "ref_sources": json.dumps(sources, ensure_ascii=False),
                }
            )

    library_audits = [
        {
            "id": entry.id,
            "path": entry.rel_path,
            "resolved_path": entry.resolved_path,
            "sha256": entry.sha256,
            "url": entry.url,
            "spectra_loaded": len(entry.spectra),
            "spectra_selected": len(entry.selected),
            "spectra_dropped_empty_peaks": entry.stats.get("empty_peaks", 0),
            "non_finite_peaks_removed": entry.stats.get("non_finite_peaks", 0),
            "non_finite_precursors_excluded": entry.stats.get("non_finite_precursors", 0),
            "invalid_precursor": sum(
                1 for s in entry.spectra if not _valid_precursor(s.precursor_mz)
            ),
            "excluded_by_ion_mode": entry.excluded_by_ion_mode,
            "excluded_non_ms2_gc_ei": entry.excluded_non_ms2_gc_ei,
            "duplicates_removed": entry.duplicates_removed,
            "contributed_unique_spectra": entry.contributed,
        }
        for entry in entries
    ]
    audit: dict[str, Any] = {
        "schema_version": _SUPPORTED_SCHEMA_VERSION,
        "name": name,
        "ion_mode": ion_mode,
        "reference_path": manifest_path,
        "libraries": library_audits,
        "total_spectra_loaded": sum(len(entry.spectra) for entry in entries),
        "total_spectra_selected": sum(len(entry.selected) for entry in entries),
        "deduplicated_spectra": len(canonical_order),
        "duplicates_removed": len(duplicate_events),
        "dedup_policy_version": _DEDUP_POLICY_VERSION,
        "chemical_conflicts": len(conflict_groups),
        "conflict_spectra": sum(len(keys) for keys in conflict_groups.values()),
    }

    os.makedirs(output_dir, exist_ok=True)
    _write_json(os.path.join(output_dir, _AUDIT_FILENAME), audit)
    _write_csv(
        os.path.join(output_dir, _PROVENANCE_FILENAME),
        _PROVENANCE_COLUMNS,
        provenance_rows,
    )
    _write_csv(
        os.path.join(output_dir, _DUPLICATE_FILENAME),
        _DUPLICATE_COLUMNS,
        duplicate_rows,
    )
    _write_csv(
        os.path.join(output_dir, _CONFLICT_FILENAME),
        _CONFLICT_COLUMNS,
        conflict_rows,
    )

    spectra = [canonical[key] for key in canonical_order]
    return ManifestLibrary(
        reference_path=manifest_path,
        name=name,
        ion_mode=ion_mode,
        spectra=spectra,
        audit=audit,
        provenance=provenance_rows,
        duplicates=duplicate_rows,
        source_description=f"manifest:{manifest_path}",
    )
