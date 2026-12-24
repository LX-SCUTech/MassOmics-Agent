"""测量来源与范围契约（D1/D2）：状态、处理审计和 feature view。

数值矩阵接口保持不变：``normalize_feature_table(...) -> (frame, samples)``。
生产者在本轮显式列裁剪之前读取原生提取状态，并把伴随产物写到工具输出目录下的
``_provenance/``，避免 CSV 目录扫描把状态/事件侧表误当成丰度矩阵。

守恒的状态语义：

- ``detected``     ：真实检测到的峰/峰组（MZmine ``DETECTED``）
- ``gap_filled``   ：提峰阶段补出的峰（MZmine ``ESTIMATED``；XCMS ``is_filled``）
- ``missing``      ：原生明确标为缺失（MZmine ``UNKNOWN``）
- ``unknown``      ：没有可核验来源（旧表、未知 token、可证明不了归属）

数值是否为 0/有限**不**决定状态；只有原生状态字段和真实填峰归属可以决定。
"""
from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.table_contracts import is_state_column, read_table, sample_name, state_column_prefix, table_sha256

DETECTED = "detected"
GAP_FILLED = "gap_filled"
MISSING = "missing"
UNKNOWN = "unknown"
MEASUREMENT_STATES: tuple[str, ...] = (DETECTED, GAP_FILLED, MISSING, UNKNOWN)

PROVENANCE_DIR = "_provenance"
STATE_FILE = "feature_measurement_state.csv"
EVENTS_FILE = "imputation_events.csv"
AUDIT_FILE = "processing_audit.json"
VIEWS_FILE = "feature_views.json"
ACQUISITION_FILE = "acquisition_samples.csv"
FEATURE_IDS_FILE = "feature_ids.txt"

PROVENANCE_SCHEMA_VERSION = 1

#: view kind 是固定枚举（D2），下游只按这些语义解释范围。
FEATURE_VIEW_KINDS: tuple[str, ...] = (
    "ms1_full",
    "ms2_paired",
    "statistics_input",
    "vip_selected",
    "joint_selected",
    # 五模块视图（契约 §5.2）。附加字段（contrast_id/transform_history/identity_key）
    # 一律经 ``build_feature_view(extra=...)`` 传入，不新增构造参数。
    # 这些 kind 不参与 ms1/ms2 唯一计数（见 ``feature_view_counts``）。
    "preprocessing_linear",        # 02 步骤 3 输出，线性正值
    "preprocessing_model",         # 02 步骤 5 输出，已 log2 一次
    "statistics_full",             # 03 全量统计背景
    "statistics_significant",      # 03 显著子集
    "annotation_candidates",       # 04 候选长表（extra: identity_key="inchikey27"）
    "statistics_annotation_join",  # 03+04 关联长表
)

EVENT_COLUMNS: tuple[str, ...] = (
    "feature_namespace",
    "feature_id",
    "sample_id",
    "method",
    "step_id",
    "previous_value_origin",
    "fit_sample_ids_ref",
)

# 原生 token → canonical state。未知 token 不是 missing，而是 unknown。
_NATIVE_STATE_TOKENS: dict[str, str] = {
    "detected": DETECTED,
    "estimated": GAP_FILLED,
    "gap_filled": GAP_FILLED,
    "gapfilled": GAP_FILLED,
    "gap_fill": GAP_FILLED,
    "interpolated": GAP_FILLED,
    "unknown": UNKNOWN,
    "missing": MISSING,
    "absent": MISSING,
}

_EMPTY_TOKENS = {"", "na", "n/a", "nan", "none", "<na>", "null", "nil", "-"}


def _string_id(value: object) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return ""
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return str(int(value))
    text = str(value).strip()
    if text.casefold() in _EMPTY_TOKENS:
        return ""
    return text


def normalize_sample_id(value: object) -> str:
    """样本身份：去掉目录并只剥离已知文件后缀，与 ``table_contracts.sample_name`` 一致。"""
    text = str(value).strip().lstrip("\ufeff").replace("\\", "/")
    text = text.rsplit("/", 1)[-1]
    return sample_name(text)


def map_native_state(token: object) -> str:
    """把原生状态 token 映射为 canonical state；未知 token 诚实降级为 unknown。"""
    if token is None:
        return UNKNOWN
    if isinstance(token, float) and np.isnan(token):
        return UNKNOWN
    text = str(token).strip()
    # Native MZmine UNKNOWN means no detected/gap-filled feature. Lowercase
    # canonical unknown means provenance is unavailable; they are not equal.
    if text == "UNKNOWN":
        return MISSING
    if text.casefold() in _EMPTY_TOKENS:
        return UNKNOWN
    key = text.casefold().replace(" ", "_").replace("-", "_")
    return _NATIVE_STATE_TOKENS.get(key, UNKNOWN)


def state_column_sample(column: object) -> str | None:
    prefix = state_column_prefix(column)
    return normalize_sample_id(prefix) if prefix else None


def _sample_ids(values):
    if isinstance(values, (str, bytes)):
        raise ValueError("sample_ids 必须是样本列表")
    result = ["" if pd.isna(v) else normalize_sample_id(v) for v in values]
    if not all(result) or len(result) != len(set(result)):
        raise ValueError("sample_ids 样本身份为空或归一化后重复")
    return result


def _dedupe(values: Iterable[str]) -> list[str]:
    seen: list[str] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen


def measurement_state_from_frame(
    frame: pd.DataFrame,
    sample_cols: Iterable[str],
    *,
    feature_col: str = "feature_id",
) -> pd.DataFrame:
    """读取原生状态列，返回 ``feature_id`` 为索引、sample 为列的 canonical 状态表。

    - 只按 feature_id/sample 身份绑定，不按行序或数值推断；
    - 未知 token 记录在 ``states.attrs['unmapped_state_tokens']`` 并映射为 unknown；
    - 没有状态列的旧表整体得到 unknown（不升级为 detected）。
    """
    if not isinstance(frame, pd.DataFrame):
        raise TypeError("measurement_state_from_frame 需要 pandas.DataFrame")
    feature_ids = [_string_id(value) for value in frame[feature_col].tolist()] \
        if feature_col in frame.columns else []
    if not feature_ids:
        raise ValueError(f"测量状态需要 feature 身份列 {feature_col!r}")
    if any(not value for value in feature_ids):
        raise ValueError("feature_id 不能为空，无法绑定测量状态")
    if len(set(feature_ids)) != len(feature_ids):
        raise ValueError("feature_id 重复，无法绑定测量状态")

    samples = _sample_ids(sample_cols)
    states = pd.DataFrame(UNKNOWN, index=pd.Index(feature_ids, name="feature_id"),
                          columns=samples, dtype=object)
    bound: dict[str, str] = {}
    global_columns: list[str] = []
    unresolved: list[dict[str, Any]] = []
    raw_tokens: set[str] = set()

    for column in frame.columns:
        if not is_state_column(column):
            continue
        sample = state_column_sample(column)
        if sample is None:
            global_columns.append(str(column))
            continue
        if sample not in states.columns:
            unresolved.append({"column": str(column), "sample": sample})
            continue
        if sample in bound:
            raise ValueError(f"样本 {sample!r} 有多个原生状态列: {bound[sample]!r} 与 {column!r}")
        bound[sample] = str(column)

    for sample in samples:
        column = bound.get(sample)
        if column is None:
            continue
        series = frame[column]
        mapped = []
        for value in series.tolist():
            text = "" if value is None else str(value).strip()
            state = map_native_state(value)
            if state == UNKNOWN and text and text.casefold() not in _EMPTY_TOKENS:
                raw_tokens.add(text)
            mapped.append(state)
        states[sample] = mapped

    if global_columns:
        states.attrs["global_state_columns"] = list(global_columns)
    states.attrs["state_columns"] = dict(bound)
    states.attrs["unmapped_state_tokens"] = sorted(raw_tokens)
    states.attrs["unresolved_state_columns"] = unresolved
    return states


def _find_provenance_dir(input_dir: str | os.PathLike[str]) -> Path | None:
    root = Path(input_dir)
    if root.is_file():
        root = root.parent
    candidate = root / PROVENANCE_DIR
    if candidate.is_dir():
        return candidate
    if root.name == PROVENANCE_DIR and root.is_dir():
        return root
    return None


def load_feature_views(input_dir: str | os.PathLike[str], *, strict: bool = False,
                       allow_metadata_only: bool = False) -> list[dict[str, Any]]:
    """读取生产者写下的 ``_provenance/feature_views.json``（不存在返回空列表）。"""
    prov = _find_provenance_dir(input_dir)
    if prov is None:
        return []
    path = prov / VIEWS_FILE
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if path.is_symlink():
            raise
        return []
    except (OSError, ValueError) as exc:
        raise ValueError(f"来源记录损坏或无法读取: {path}") from exc
    views = payload.get("views") if isinstance(payload, dict) else None
    def valid_view(v):
        if not isinstance(v, dict) or not isinstance(v.get("kind"), str) or not v["kind"]:
            return False
        if not v.get("path") and (not strict or (allow_metadata_only and not v["kind"].startswith("preprocessing_"))):
            return True
        return isinstance(v.get("path"), str) and bool(v["path"])

    if not isinstance(views, list) or not all(valid_view(v) for v in views):
        raise ValueError(f"Invalid feature views: {path}")
    return views


def load_table_views(source, *, require_preprocessing=False):
    """Use only this producer's records. Raw tables need no 02 sidecars."""
    root = Path(source)
    if root.is_file():
        root = root.parent
    module = root / "pre_statistics"
    if module.is_dir():
        root = module
        require_preprocessing = True
    require_preprocessing |= ((root / "pre_statistics.log").is_file() or
                              (root / "feature_table_pre_imputation.csv").is_file() or
                              (root / "feature_table_linear.csv").is_file() and
                              (root / "feature_table_model.csv").is_file())
    path = root / PROVENANCE_DIR / VIEWS_FILE
    if require_preprocessing and not path.is_file():
        raise ValueError(f"02 来源记录缺失: {path}")
    try:
        views = load_feature_views(root, strict=True, allow_metadata_only=not require_preprocessing)
    except (OSError, ValueError) as exc:
        raise ValueError(f"来源记录损坏或无法读取: {path}") from exc
    if require_preprocessing and not any(
            v["kind"] in {"preprocessing_linear", "preprocessing_model"} for v in views):
        raise ValueError(f"02 来源记录缺少线性表或建模表声明: {path}")
    return views


def verified_view_path(view, root):
    """Check the selected file before consuming it, including materialized copies."""
    path = Path(view["path"]).resolve()
    if not path.is_file() or not path.is_relative_to(Path(root).resolve()):
        raise ValueError(f"正式预处理视图缺失或越过输入目录: {path}")
    if view.get("sha256") and table_sha256(path) != view["sha256"]:
        raise ValueError(f"数据表内容与来源记录不符: {path}")
    return path


def select_table_view(source, views, *, kind=None):
    """A table may serve both MS1 and statistics. Only one record travels downstream."""
    source = Path(source).resolve()
    matches = [v for v in views if v.get("path") and Path(v["path"]).resolve() == source]
    if not matches:
        if views:
            raise ValueError(f"来源记录没有绑定所选数据表: {source}")
        return {}
    for view in matches:
        verified_view_path(view, source.parent)
        if not isinstance(view.get("feature_ids"), list) or not isinstance(view.get("sample_ids"), list):
            raise ValueError("生产者视图缺少特征或样本名单 feature_ids / sample_ids")
        _sample_ids(view["sample_ids"])
    if len(matches) == 1:
        return matches[0]
    if len(matches) != 2 or {v["kind"] for v in matches} != {"ms1_full", "statistics_input"}:
        raise ValueError("输入文件对应多个生产者视图，无法确定身份")
    left, right = matches
    for field in ("feature_namespace", "feature_ids", "sample_ids"):
        if not left.get(field) or left[field] != right.get(field):
            raise ValueError(f"同一张表的 {field} 声明冲突")
    for field in ("quantity", "intensity_scale", "rt_unit", "feature_entity", "source_path",
                  "measurement_state_path", "processing_audit_path", "measurement_state_sha256"):
        values = [v[field] for v in matches if v.get(field) and v[field] != "unknown"]
        if len(values) == 2 and values[0] != values[1]:
            raise ValueError(f"同一张表的 {field} 来源冲突")
    return next(v for v in matches if v["kind"] == ("ms1_full" if kind == "ms1_full" else "statistics_input"))


def _read_processing_audit(input_dir: str | os.PathLike[str]) -> dict[str, Any]:
    prov = _find_provenance_dir(input_dir)
    if prov is None:
        return {}
    path = prov / AUDIT_FILE
    if not path.exists() and not path.is_symlink():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"处理记录损坏或无法读取: {path}") from exc
    if (not isinstance(payload, dict) or not payload
            or ("namespace" in payload and not isinstance(payload["namespace"], str))):
        raise ValueError(f"处理记录必须是非空对象: {path}")
    return payload


def _coerce_states(
    states: pd.DataFrame,
    feature_ids: Sequence[str],
    sample_ids: Sequence[str],
) -> pd.DataFrame:
    if not isinstance(states, pd.DataFrame):
        raise TypeError("states 必须是 pandas.DataFrame（feature_id × sample）")
    frame = states.copy()
    if "feature_id" in frame.columns:
        frame = frame.set_index("feature_id")
    index = [_string_id(value) for value in frame.index]
    if any(not value for value in index) or len(set(index)) != len(index):
        raise ValueError("states 的 feature 身份为空或重复")
    columns = _sample_ids(frame.columns)
    frame.index = index
    frame.columns = columns
    missing_features = [value for value in feature_ids if value not in frame.index]
    if missing_features:
        raise ValueError(f"states 缺少 feature: {missing_features[:5]}")
    missing_samples = [value for value in sample_ids if value not in columns]
    if missing_samples:
        raise ValueError(f"states 缺少 sample: {missing_samples[:5]}")
    frame = frame.loc[list(feature_ids), list(sample_ids)]
    canonical = frame.copy()
    for column in canonical.columns:
        canonical[column] = [map_native_state(value) for value in canonical[column].tolist()]
    canonical.index = pd.Index(list(feature_ids), name="feature_id")
    return canonical


def load_measurement_state(
    input_dir: str | os.PathLike[str],
    feature_ids: Iterable[object],
    sample_ids: Iterable[object],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """读取并可核验的测量状态。

    验证 feature/sample 身份、唯一性与枚举；真正的不匹配抛 ``ValueError``。
    找不到状态文件时返回全 unknown（旧输入诚实降级），meta 中记录 ``absent``。
    """
    requested_features = [_string_id(value) for value in feature_ids]
    if any(not value for value in requested_features):
        raise ValueError("feature_ids 含空身份")
    if len(set(requested_features)) != len(requested_features):
        raise ValueError("feature_ids 重复")
    requested_samples = _sample_ids(sample_ids)

    def _unknown_states(status: str, path: str | None, reason: str) -> tuple[pd.DataFrame, dict]:
        frame = pd.DataFrame(UNKNOWN, index=pd.Index(requested_features, name="feature_id"),
                             columns=requested_samples, dtype=object)
        return frame, {
            "status": status,
            "path": path,
            "reason": reason,
            "namespace": None,
            "n_features": len(requested_features),
            "n_samples": len(requested_samples),
            "state_counts": state_counts(frame),
        }

    prov = _find_provenance_dir(input_dir)
    if prov is None:
        return _unknown_states("absent", None, "no _provenance directory")
    audit = _read_processing_audit(input_dir)
    views = load_feature_views(input_dir)
    path = prov / STATE_FILE
    if not path.is_file():
        if (path.is_symlink() or path.exists() or audit.get("measurement_state_path")
                or any(v.get("measurement_state_path") and not v.get("pre_imputation") for v in views)):
            raise ValueError(f"声明的测量状态缺失或无法读取: {path}")
        return _unknown_states("absent", None, f"{STATE_FILE} not found")

    frame = read_table(path)
    if "feature_id" not in frame.columns:
        raise ValueError(f"测量状态缺少 feature_id 列: {path}")
    ids = [_string_id(value) for value in frame["feature_id"].tolist()]
    if any(not value for value in ids):
        raise ValueError(f"测量状态 feature_id 为空: {path}")
    if len(set(ids)) != len(ids):
        raise ValueError(f"测量状态 feature_id 重复: {path}")

    sample_columns: list[str] = []
    rename: dict[str, str] = {}
    for column in frame.columns:
        if column == "feature_id":
            continue
        normalized = normalize_sample_id(column)
        if not normalized:
            raise ValueError(f"测量状态含空 sample 列: {column!r}")
        if normalized in sample_columns:
            raise ValueError(f"测量状态 sample 列归一化后重复: {normalized!r}")
        sample_columns.append(normalized)
        rename[column] = normalized
    frame = frame.rename(columns=rename)
    frame["feature_id"] = ids
    frame = frame.set_index("feature_id")

    available_features = set(ids)
    unknown_features = [value for value in requested_features if value not in available_features]
    if unknown_features:
        raise ValueError(f"测量状态缺少请求的 feature（身份不匹配）: {unknown_features[:5]}")
    missing_samples = [value for value in requested_samples if value not in sample_columns]
    if missing_samples:
        raise ValueError(f"测量状态缺少请求的 sample（身份不匹配）: {missing_samples[:5]}")

    selected = frame.loc[requested_features, requested_samples]
    canonical = pd.DataFrame(index=pd.Index(requested_features, name="feature_id"),
                             columns=requested_samples, dtype=object)
    invalid: set[str] = set()
    for column in requested_samples:
        values = []
        for value in selected[column].tolist():
            state = map_native_state(value)
            text = "" if value is None else str(value).strip()
            if state == UNKNOWN and text.casefold() not in _EMPTY_TOKENS and text.casefold() not in {
                "unknown",
            }:
                invalid.add(text)
            values.append(state)
        canonical[column] = values
    if invalid:
        raise ValueError(f"测量状态含非法枚举值: {sorted(invalid)[:5]}")

    # XCMS initially writes only the native state table. Once registered,
    # a state must be attributable to the producer and its declared axes.
    if Path(input_dir).is_file() and views:
        views = [select_table_view(input_dir, views)]
    elif views:
        for view in views:
            if view.get("sha256"):
                verified_view_path(view, prov.parent)
    matching = [v for v in views if isinstance(v.get("feature_ids"), list)
                and isinstance(v.get("sample_ids"), list)
                and set(requested_features) <= set(map(str, v["feature_ids"]))
                and set(requested_samples) <= set(_sample_ids(v["sample_ids"]))]
    if (prov / VIEWS_FILE).exists() and not matching:
        raise ValueError("测量状态与来源声明的特征或样本身份不匹配")
    namespaces = {view.get("feature_namespace") for view in matching}
    if matching and (not audit.get("namespace") or namespaces != {audit["namespace"]}):
        raise ValueError("测量状态 namespace 与当前 feature view 不匹配")
    if audit and not matching:
        raise ValueError("测量状态有处理记录但缺少对应的来源声明")
    if "sample_ids" in audit and set(_sample_ids(audit["sample_ids"])) != set(sample_columns):
        raise ValueError("处理记录的 sample_ids 与测量状态不匹配")
    if audit.get("feature_ids_count", len(ids)) != len(ids):
        raise ValueError("处理记录的 feature_ids_count 与测量状态不匹配")
    for record in [audit, *matching]:
        if record.get("measurement_state_sha256") and record["measurement_state_sha256"] != table_sha256(path):
            raise ValueError("测量状态摘要与来源记录不匹配")
    meta = {
        "status": "observed",
        "path": str(path),
        "reason": "",
        "namespace": audit.get("namespace") or None,
        "kind": audit.get("kind") or None,
        "n_features": len(requested_features),
        "n_samples": len(requested_samples),
        "sample_ids": list(requested_samples),
        "state_counts": state_counts(canonical),
    }
    return canonical, meta


def state_counts(states: pd.DataFrame) -> dict[str, int]:
    """整表状态计数（仅 canonical 枚举）。"""
    counts = {state: 0 for state in MEASUREMENT_STATES}
    for value in states.to_numpy().ravel().tolist():
        counts[value] = counts.get(value, 0) + 1
    return counts


def measurement_state_availability(states: pd.DataFrame, *, scopes: Mapping,
                                   metadata: Mapping | None = None) -> dict:
    """Describe extraction evidence, independently of numeric intensity values.

    Known missing/gap-filled cells are usable evidence (possibly negative for a
    detected-only filter). Partial unknown coverage stays explicit, not fatal.
    """
    meta = dict(metadata or {})
    result = {"status": "verified", "provenance_status": meta.get("status", "provided"),
              "namespace": meta.get("namespace"), "source": meta.get("path"),
              "state_counts": state_counts(states), "scopes": {}}
    for name, columns in scopes.items():
        selected = states.loc[:, list(columns)]
        counts = state_counts(selected)
        known = sum(counts.get(token, 0) for token in (DETECTED, GAP_FILLED, MISSING))
        result["scopes"][name] = {"sample_ids": list(columns), "state_counts": counts,
            "n_cells": int(selected.size), "known_cells": known,
            "available": bool(selected.size and known),
            "coverage": known / selected.size if selected.size else 0.0,
            "available_basis": ["legacy_finite"] +
                (["detected", "detected_or_gapfilled"] if known else [])}
    return result


def matrix_measurement_state_facts(input_path, *, metadata_path=None, parameters=None,
                                   numeric_facts=None) -> dict:
    """Read state evidence bound to the same explicit measurement matrix as A/B.

    The numeric reader establishes axes/clinical/internal-standard exclusions;
    its values never manufacture extraction states. Evidence is reread, not
    trusted from an old profile or another not-yet-materialized producer.
    """
    import hashlib
    from src.table_contracts import matrix_numeric_facts
    from src.metadata_roles import resolve_metadata_roles as _resolve_metadata_roles, roles_for_columns as _roles_for_columns
    p = parameters or {}
    numeric = numeric_facts if numeric_facts is not None else matrix_numeric_facts(
        input_path, input_type=p.get("input_type", "feature_table"),
        matrix_schema=p.get("matrix_schema"), metadata_path=metadata_path)
    if numeric.get("status") != "verified":
        return {"status": numeric.get("status", "unavailable"), "reason": numeric.get("reason")}
    try:
        samples = list(numeric["sample_ids"])
        source = Path(numeric["source_path"])
        def digest(path):
            return hashlib.sha256(path.read_bytes()).hexdigest() if path and path.is_file() else None
        provenance_dir = _find_provenance_dir(source.parent)
        companions = ([provenance_dir / name for name in (STATE_FILE, AUDIT_FILE, VIEWS_FILE)]
                      if provenance_dir else [])
        companion_hashes = {str(path): digest(path) for path in companions}
        states, meta = load_measurement_state(source, numeric["feature_ids"], samples)
        roles = {}
        if metadata_path:
            from src.metadata_roles import read_sample_sheet
            sheet, _ = read_sample_sheet(metadata_path)
            roles, _, _ = _resolve_metadata_roles(sheet, sample_column=p.get("sample_column"),
                                                   role_column=p.get("role_column"))
        by_column, missing = _roles_for_columns(samples, roles)
        scopes = {"biological": [s for s in samples if by_column[s] == "sample"],
                  "qc": [s for s in samples if by_column[s] == "qc"],
                  "blank": [s for s in samples if by_column[s] == "blank"],
                  "unknown": missing}
        if digest(source) != numeric.get("source_sha256") or (metadata_path and
                digest(Path(metadata_path)) != numeric.get("metadata_sha256")):
            raise ValueError("source or metadata changed during extraction-state inspection")
        if any(digest(Path(path)) != expected for path, expected in companion_hashes.items()):
            raise ValueError("extraction-state companions changed during inspection")
        facts = measurement_state_availability(states, scopes=scopes, metadata=meta)
        facts.update(source_path=str(source), source_sha256=numeric.get("source_sha256"),
            metadata_path=numeric.get("metadata_path"), metadata_sha256=numeric.get("metadata_sha256"),
            schema_sha256=numeric.get("schema_sha256"), sample_ids_sha256=numeric.get("sample_ids_sha256"),
            feature_ids_sha256=numeric.get("feature_ids_sha256"))
        sidecar = Path(meta["path"]) if meta.get("path") else None
        facts["state_sha256"] = hashlib.sha256(sidecar.read_bytes()).hexdigest() if sidecar else None
        facts["companion_sha256"] = companion_hashes
        return facts
    except (ValueError, OSError, KeyError) as exc:
        return {"status": "invalid_state_contract", "reason": str(exc)}


def detected_support(states: pd.DataFrame) -> pd.Series:
    """每 feature 的“原始检出支持”数：只统计 detected。"""
    mask = states.eq(DETECTED)
    return mask.sum(axis=1).astype(int)


def _events_from_mask(
    imputed_mask: object,
    feature_ids: Sequence[str],
    sample_ids: Sequence[str],
    states: pd.DataFrame,
    namespace: str | None,
    operations: object,
) -> list[dict[str, Any]] | None:
    if imputed_mask is None:
        return None
    method = ""
    step_id = ""
    fit_ref = ""
    if isinstance(operations, Mapping):
        method = str(operations.get("method") or operations.get("imputation_method") or "")
        step_id = str(operations.get("step_id") or operations.get("stage") or "")
        fit_ref = str(operations.get("fit_sample_ids_ref") or "")

    lookup: dict[tuple[str, str], bool] = {}
    if isinstance(imputed_mask, pd.DataFrame):
        frame = imputed_mask.copy()
        if "feature_id" in frame.columns:
            frame = frame.set_index("feature_id")
        frame.index = [_string_id(value) for value in frame.index]
        frame.columns = _sample_ids(frame.columns)
        if (frame.index.has_duplicates or set(frame.index) != set(feature_ids)
                or set(frame.columns) != set(sample_ids)):
            raise ValueError("imputed_mask 特征或样本身份不一致")
        imputed_mask = frame.loc[list(feature_ids), list(sample_ids)].to_numpy()
    if isinstance(imputed_mask, Mapping):
        features, samples = set(feature_ids), set(sample_ids)
        for key, value in imputed_mask.items():
            if not isinstance(key, tuple) or len(key) != 2:
                raise ValueError("imputed_mask 字典的键必须是 (feature_id, sample_id)")
            pair = (_string_id(key[0]), normalize_sample_id(key[1]))
            if pair[0] not in features or pair[1] not in samples or pair in lookup:
                raise ValueError(f"imputed_mask 含未知或重复身份: {pair}")
            if not isinstance(value, (bool, np.bool_)):
                raise ValueError("imputed_mask 必须是布尔值")
            lookup[pair] = value
    else:
        array = np.asarray(imputed_mask)
        if array.shape != (len(feature_ids), len(sample_ids)):
            raise ValueError("imputed_mask 尺寸与特征和样本数不一致")
        if array.dtype.kind != "b" and not all(isinstance(x, (bool, np.bool_)) for x in array.flat):
            raise ValueError("imputed_mask 必须是布尔值")
        for i, j in zip(*np.nonzero(array)):
            lookup[feature_ids[i], sample_ids[j]] = True

    rows: list[dict[str, Any]] = []
    for feature_id in feature_ids:
        for sample_id in sample_ids:
            if not lookup.get((feature_id, sample_id), False):
                continue
            previous = states.at[feature_id, sample_id] if feature_id in states.index \
                and sample_id in states.columns else UNKNOWN
            rows.append({
                "feature_namespace": namespace or "",
                "feature_id": feature_id,
                "sample_id": sample_id,
                "method": method,
                "step_id": step_id,
                "previous_value_origin": previous,
                "fit_sample_ids_ref": fit_ref,
            })
    return rows


def _write_events(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(list(rows), columns=list(EVENT_COLUMNS))
    frame.to_csv(path, index=False)


def _write_state(path: Path, states: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = states.copy()
    out.index = pd.Index([str(value) for value in out.index], name="feature_id")
    out.reset_index().to_csv(path, index=False)


def normalize_feature_entity(value: object, feature_ids: Iterable[object] = ()) -> dict[str, Any]:
    """Validate declared entity facts without deriving identity from labels."""
    if value is None:
        return {"type": "unknown", "source": "unknown", "evidence_ref": ""}
    if not isinstance(value, Mapping):
        raise ValueError("feature_entity 必须为对象")
    result = dict(value)
    if result.get("type") not in {"mass_feature", "small_molecule", "peptide", "protein", "other", "unknown"}:
        raise ValueError("feature_entity.type 不受支持")
    if result.get("source") not in {"observed", "declared", "unknown"}:
        raise ValueError("feature_entity.source 不受支持")
    if result["source"] == "unknown":
        if result["type"] != "unknown" or result.get("evidence_ref"):
            raise ValueError("未知 feature_entity 不能带有已确定类型或证据")
        result["evidence_ref"] = ""
    elif not result.get("evidence_ref"):
        raise ValueError("已声明 feature_entity 必须提供 evidence_ref")
    by_feature = result.get("by_feature", {})
    if not isinstance(by_feature, Mapping):
        raise ValueError("feature_entity.by_feature 必须为真实 feature ID 映射")
    ids = set(str(value) for value in feature_ids)
    if ids and set(by_feature) - ids:
        raise ValueError("feature_entity.by_feature 引用了未知 feature ID")
    if by_feature:
        result["by_feature"] = {str(key): normalize_feature_entity(item) for key, item in by_feature.items()}
    return result


def build_feature_view(
    *,
    view_id: str,
    path: str = "",
    kind: str,
    feature_ids: Iterable[object] = (),
    sample_ids: Iterable[object] = (),
    namespace: str | None = None,
    feature_ids_path: str | None = None,
    measurement_state_path: str | None = None,
    processing_audit_path: str | None = None,
    parent_view_ids: Iterable[str] = (),
    quantity: str = "unknown",
    intensity_scale: str = "unknown",
    rt_unit: str = "seconds",
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """构造 D2 定义的 feature view 记录。"""
    if kind not in FEATURE_VIEW_KINDS:
        raise ValueError(f"feature view kind 必须是 {FEATURE_VIEW_KINDS} 之一，收到 {kind!r}")
    ids = _dedupe(_string_id(value) for value in feature_ids if _string_id(value))
    samples = _sample_ids(sample_ids)
    view: dict[str, Any] = {
        "view_id": str(view_id),
        "path": str(path or ""),
        "kind": kind,
        "feature_namespace": namespace or "",
        "feature_ids": ids,
        "feature_ids_path": str(feature_ids_path or ""),
        "sample_ids": samples,
        "quantity": str(quantity or "unknown"),
        "intensity_scale": str(intensity_scale or "unknown"),
        "rt_unit": str(rt_unit or "unknown"),
        "measurement_state_path": str(measurement_state_path or ""),
        "processing_audit_path": str(processing_audit_path or ""),
        "parent_view_ids": [str(value) for value in parent_view_ids],
    }
    if extra:
        for key, value in extra.items():
            if key == "feature_entity":
                value = normalize_feature_entity(value, ids)
            view.setdefault(str(key), value)
    return view


def write_feature_views(output_dir: str | os.PathLike[str], views: Sequence[Mapping[str, Any]]) -> str:
    """写 ``_provenance/feature_views.json`` 并返回路径。"""
    prov = Path(output_dir) / PROVENANCE_DIR
    prov.mkdir(parents=True, exist_ok=True)
    path = prov / VIEWS_FILE
    payload = {"schema_version": PROVENANCE_SCHEMA_VERSION,
               "views": [dict(view) for view in views]}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
                    encoding="utf-8")
    return str(path)


def _unique_view_count(views: Sequence[Mapping[str, Any]], kind: str) -> tuple[int | None, str]:
    matched = [view for view in views if view.get("kind") == kind]
    if not matched:
        return None, "absent"
    if len(matched) > 1:
        namespaces = {str(view.get("feature_namespace") or "") for view in matched}
        if len(namespaces) > 1:
            return None, "cross_namespace"
        return None, "ambiguous_multiple_views"
    ids = {str(value) for value in (matched[0].get("feature_ids") or [])}
    if not ids and matched[0].get("path"):
        return None, "ids_unavailable"
    return len(ids), "observed"


def feature_view_counts(views: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """从 feature views 得到唯一计数。

    双视图（full MS1 + paired MS2）不能相加：唯一 MS1 计数只取可确定的 full view；
    存在多个/跨 namespace 的 full view 时返回 unavailable，而不是求和。
    只有 ``ms1_full`` / ``ms2_paired`` 参与计数；其余 kind（含 §5.2 新 kind）只被忽略，
    既不累加也不进入 ``ms2_subset_of_full``。``cross_namespace`` 仍按全部视图报告。
    """
    views = list(views or [])
    unique_full, full_status = _unique_view_count(views, "ms1_full")
    ms2_paired, ms2_status = _unique_view_count(views, "ms2_paired")
    full_views = [view for view in views if view.get("kind") == "ms1_full"]
    subset: bool | None = None
    if unique_full is not None and ms2_paired is not None:
        full_ids = {str(value) for value in (full_views[0].get("feature_ids") or [])}
        paired_views = [view for view in views if view.get("kind") == "ms2_paired"]
        paired_ids = {str(value) for value in (paired_views[0].get("feature_ids") or [])}
        full_namespace = full_views[0].get("feature_namespace")
        paired_namespace = paired_views[0].get("feature_namespace")
        if full_namespace and full_namespace == paired_namespace:
            subset = paired_ids <= full_ids
    namespaces = {str(view.get("feature_namespace") or "") for view in views}
    return {
        "status": full_status if full_status == "observed" else "unavailable",
        "unique_ms1_features": unique_full,
        "ms2_paired_features": ms2_paired,
        "ms2_subset_of_full": subset,
        "full_view_status": full_status,
        "ms2_view_status": ms2_status,
        "cross_namespace": len({value for value in namespaces if value}) > 1,
        "sum_forbidden": True,
    }


def _known_intensity_unit(record: object) -> str | None:
    if not isinstance(record, Mapping) or not isinstance(record.get("units"), Mapping):
        return None
    value = record["units"].get("intensity")
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("units.intensity 必须为字符串")
    value = value.strip()
    return None if value.casefold() in _EMPTY_TOKENS | {"unknown"} else value


def _resolve_intensity_unit(operations: object, extra: object,
                            parents: Sequence[Mapping[str, Any]],
                            feature_ids: Sequence[str], namespace: str,
                            quantity: str) -> str | None:
    explicit = {_known_intensity_unit(record) for record in (operations, extra)} - {None}
    if len(explicit) > 1:
        raise ValueError("operations and extra have conflicting intensity units")
    if explicit:
        return next(iter(explicit))
    # Unknown quantities and unbound IDs cannot establish dimensional continuity.
    if quantity.casefold() in _EMPTY_TOKENS | {"unknown"}:
        return None
    inherited: set[str] = set()
    for parent in parents:
        parent_ids = {str(value) for value in parent.get("feature_ids") or []}
        if (not parent_ids or not set(feature_ids).issubset(parent_ids)
                or parent.get("feature_namespace") != namespace
                or parent.get("quantity") != quantity):
            continue
        unit = _known_intensity_unit(parent)
        if unit is not None:
            inherited.add(unit)
    if len(inherited) > 1:
        raise ValueError("Parent views have conflicting intensity units")
    return next(iter(inherited)) if inherited else None


def write_measurement_provenance(
    frame: pd.DataFrame,
    sample_cols: Iterable[str],
    output_dir: str | os.PathLike[str],
    *,
    source_path: str = "",
    parent_dir: str | None = None,
    states: pd.DataFrame | None = None,
    kind: str = "statistics_input",
    operations: object = None,
    imputed_mask: object = None,
    namespace: str | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """写测量状态、处理审计、稀疏插补事件和 feature view。

    - ``states=None`` 且给了 ``parent_dir``：从父目录沿用状态（canonical 传播）；
    - ``states=None`` 且无父状态：从 frame 的原生状态列读取，无来源则为 unknown；
    - ``imputed_mask`` 只产生稀疏的 ``imputation_events.csv``，**不**改提取状态，
      也不把来源改成 detected；
    - ``normalize_feature_table`` 接口不变，本函数只产生伴随产物。
    """
    if kind not in FEATURE_VIEW_KINDS:
        raise ValueError(f"kind 必须是 {FEATURE_VIEW_KINDS} 之一，收到 {kind!r}")
    if not isinstance(frame, pd.DataFrame):
        raise TypeError("frame 必须是 pandas.DataFrame")
    if "feature_id" not in frame.columns:
        raise ValueError("frame 缺少 feature_id 列，无法绑定测量状态")
    feature_ids = [_string_id(value) for value in frame["feature_id"].tolist()]
    if any(not value for value in feature_ids) or len(set(feature_ids)) != len(feature_ids):
        raise ValueError("frame.feature_id 为空或重复，无法绑定测量状态")
    sample_ids = _sample_ids(sample_cols)
    parents = load_feature_views(parent_dir) if parent_dir else []
    if parents and Path(parent_dir).is_file():
        parents = [select_table_view(parent_dir, parents, kind=kind)]
    parents = [v for v in parents if set(feature_ids) <= set(map(str, v.get("feature_ids") or []))
               and (not v.get("sample_ids") or set(sample_ids) <= set(_sample_ids(v["sample_ids"])))]

    if states is None:
        if parent_dir:
            states, meta = load_measurement_state(parent_dir, feature_ids, sample_ids)
        else:
            states = measurement_state_from_frame(frame, sample_ids)
            meta = {"status": "derived_from_frame", "reason": "", "namespace": namespace}
    else:
        meta = {"status": "provided", "reason": "", "namespace": namespace}
    if namespace is None and meta.get("namespace"):
        namespace = str(meta["namespace"])
    if namespace is None and parent_dir:
        parent_namespaces = {str(v.get("feature_namespace")) for v in parents if v.get("feature_namespace")}
        if len(parent_namespaces) > 1:
            raise ValueError("Parent measurement views have conflicting feature namespaces")
        if parent_namespaces:
            namespace = next(iter(parent_namespaces))
    if namespace:
        if meta.get("namespace") and meta["namespace"] != namespace and (states != UNKNOWN).any().any():
            raise ValueError("父级测量状态 namespace 与当前来源不一致")
        parents = [v for v in parents if v.get("feature_namespace") == namespace]
    if namespace is None:
        namespace = "feature-space:" + str(Path(source_path or output_dir).resolve())
    quantity = (str(operations.get("quantity")) if isinstance(operations, Mapping)
                and operations.get("quantity") else "unknown")
    intensity_unit = _resolve_intensity_unit(operations, extra, parents, feature_ids,
                                             namespace, quantity)
    canonical_states = _coerce_states(states, feature_ids, sample_ids)

    prov_dir = Path(output_dir) / PROVENANCE_DIR
    prov_dir.mkdir(parents=True, exist_ok=True)
    state_path = prov_dir / STATE_FILE
    events_path = prov_dir / EVENTS_FILE
    audit_path = prov_dir / AUDIT_FILE
    ids_path = prov_dir / FEATURE_IDS_FILE

    events = _events_from_mask(imputed_mask, feature_ids, sample_ids, canonical_states,
                               namespace, operations)
    if events is None and (events_path.exists() or events_path.is_symlink()):
        existing = read_table(events_path)
        if list(existing.columns) != list(EVENT_COLUMNS):
            raise ValueError(f"插补事件表字段不完整: {events_path}")
        if (not existing.feature_id.isin(feature_ids).all()
                or not existing.sample_id.map(normalize_sample_id).isin(sample_ids).all()):
            raise ValueError(f"插补事件表身份与当前矩阵不符: {events_path}")
        event_count = len(existing)
    else:
        _write_events(events_path, events or [])
        event_count = len(events or [])
    _write_state(state_path, canonical_states)
    ids_path.write_text("\n".join(feature_ids) + "\n", encoding="utf-8")

    operations_list: list[dict[str, Any]] = []
    if isinstance(operations, Mapping):
        operations_list = [dict(operations)]
    elif operations is not None:
        operations_list = [dict(item) if isinstance(item, Mapping) else {"value": item}
                           for item in operations]

    audit = {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "kind": kind,
        "namespace": namespace or "",
        "source_path": os.path.abspath(source_path) if source_path else "",
        "parent_dir": os.path.abspath(parent_dir) if parent_dir else None,
        "measurement_state_path": str(state_path),
        "measurement_state_sha256": table_sha256(state_path),
        "imputation_events_path": str(events_path),
        "feature_ids_path": str(ids_path),
        "feature_ids_count": len(feature_ids),
        "sample_ids": list(sample_ids),
        "state_counts": state_counts(canonical_states),
        "detected_feature_count": int((detected_support(canonical_states) > 0).sum()),
        "imputed_events": event_count,
        "operations": operations_list,
        "units": {"rt": "seconds", "intensity": intensity_unit or "unknown"},
        "parent_state_status": meta.get("status"),
        "note": (
            "extraction state is preserved; imputation events describe value origin only. "
            "finite values or zeros do not by themselves prove detection."
        ),
    }
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True),
                          encoding="utf-8")

    parent_view_ids: list[str] = []
    if parent_dir:
        for parent_view in parents:
            if parent_view.get("kind") == kind:
                value = parent_view.get("view_id")
                if value and value not in parent_view_ids:
                    parent_view_ids.append(str(value))
    view_extra: dict[str, Any] = {}
    if parent_dir:
        entities = []
        for parent_view in parents:
            if not isinstance(parent_view.get("feature_entity"), Mapping):
                continue
            parent_ids = set(str(value) for value in parent_view.get("feature_ids") or [])
            if parent_ids and not set(feature_ids).issubset(parent_ids):
                continue
            entity = normalize_feature_entity(parent_view["feature_entity"], parent_ids)
            if entity.get("by_feature"):
                entity["by_feature"] = {key: value for key, value in entity["by_feature"].items()
                                        if key in set(feature_ids)}
            entities.append(entity)
        if entities:
            if any(value != entities[0] for value in entities[1:]):
                raise ValueError("Parent views have conflicting feature_entity declarations")
            view_extra["feature_entity"] = entities[0]
    if extra:
        if ("feature_entity" in view_extra and "feature_entity" in extra
                and view_extra["feature_entity"] != extra["feature_entity"]):
            raise ValueError("feature_entity conflicts with declared upstream view")
        view_extra.update(extra)
    if source_path and Path(source_path).is_file():
        view_extra["sha256"] = table_sha256(Path(source_path))
    if intensity_unit is not None:
        view_extra["units"] = {**(view_extra.get("units") or {}), "intensity": intensity_unit}
    view = build_feature_view(
        view_id=f"{namespace}:{kind}:{Path(output_dir).resolve()}",
        path=os.path.abspath(source_path) if source_path else "",
        kind=kind,
        feature_ids=feature_ids,
        sample_ids=sample_ids,
        namespace=namespace,
        feature_ids_path=str(ids_path),
        measurement_state_path=str(state_path),
        processing_audit_path=str(audit_path),
        parent_view_ids=parent_view_ids,
        quantity=quantity,
        intensity_scale=str(operations.get("intensity_scale")) if isinstance(operations, Mapping)
        and operations.get("intensity_scale") else "unknown",
        rt_unit=str(operations.get("rt_unit")) if isinstance(operations, Mapping)
        and operations.get("rt_unit") else "seconds",
        extra=view_extra,
    )
    write_feature_views(output_dir, [view])
    if parent_dir:
        copy_acquisition_provenance(parent_dir, output_dir)
    return {
        "state_path": str(state_path),
        "events_path": str(events_path),
        "audit_path": str(audit_path),
        "views_path": str(prov_dir / VIEWS_FILE),
        "view": view,
        "states": canonical_states,
    }


def write_acquisition_samples(output_dir: str | os.PathLike[str],
                              records: Sequence[Mapping[str, Any]]) -> str:
    """写 ``_provenance/acquisition_samples.csv``（采集时间/顺序事实，不改 metadata）。"""
    prov = Path(output_dir) / PROVENANCE_DIR
    prov.mkdir(parents=True, exist_ok=True)
    path = prov / ACQUISITION_FILE
    columns = ("sample_id", "source", "timestamp_raw", "timestamp_utc",
               "utc_offset_minutes", "timezone_status", "acquisition_order",
               "order_status", "reason")
    frame = pd.DataFrame([dict(record) for record in records], columns=list(columns))
    frame.to_csv(path, index=False)
    return str(path)


def copy_acquisition_provenance(input_dir, output_dir) -> str | None:
    """Carry the declared upstream acquisition evidence; never search other runs."""
    import shutil

    if not input_dir or not output_dir:
        return None
    source_prov = _find_provenance_dir(input_dir)
    if source_prov is None:
        return None
    source = source_prov / ACQUISITION_FILE
    if not source.is_file():
        return None
    target = Path(output_dir) / PROVENANCE_DIR / ACQUISITION_FILE
    if source.resolve() == target.resolve():
        return str(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.read_bytes() != source.read_bytes():
        raise ValueError("Acquisition evidence conflicts with the declared upstream artifact")
    shutil.copy2(source, target)
    return str(target)
