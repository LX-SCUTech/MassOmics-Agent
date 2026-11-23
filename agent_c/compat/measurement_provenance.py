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

from agent_c.compat.table_contracts import read_table, sample_name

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
    "univariate_selected",
    "joint_selected",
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

_STATE_COLUMN_SUFFIXES = ("feature_state", "measurement_state", "measurementstate")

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


def is_state_column(column: object) -> bool:
    """状态列识别：``feature_state`` / ``S1:feature_state`` / ``datafile:S1.mzML:feature_state``。"""
    key = str(column).strip().casefold().replace(" ", "_")
    return any(
        key == suffix or key.endswith(":" + suffix) or key.endswith("_" + suffix)
        for suffix in _STATE_COLUMN_SUFFIXES
    )


def state_column_sample(column: object) -> str | None:
    """从状态列名解析样本身份；无样本前缀（全局状态列）返回 ``None``。"""
    text = str(column).strip()
    low = text.casefold()
    for suffix in _STATE_COLUMN_SUFFIXES:
        if not low.endswith(suffix):
            continue
        prefix = text[: len(text) - len(suffix)].rstrip(":_ ")
        if not prefix:
            return None
        if prefix.casefold().startswith("datafile:"):
            prefix = prefix[len("datafile:"):]
        prefix = prefix.rsplit(":", 1)[-1]
        return normalize_sample_id(prefix)
    return None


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

    samples = _dedupe(normalize_sample_id(value) for value in sample_cols)
    if any(not value for value in samples):
        raise ValueError("sample_id 不能为空，无法绑定测量状态")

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
        column = bound.get(sample) or (global_columns[0] if global_columns else None)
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

    if len(global_columns) > 1:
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


def load_feature_views(input_dir: str | os.PathLike[str]) -> list[dict[str, Any]]:
    """读取生产者写下的 ``_provenance/feature_views.json``（不存在返回空列表）。"""
    prov = _find_provenance_dir(input_dir)
    if prov is None:
        return []
    path = prov / VIEWS_FILE
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    views = payload.get("views") if isinstance(payload, dict) else None
    if not isinstance(views, list):
        return []
    return [dict(view) for view in views if isinstance(view, dict)]


def update_abundance_view_audit(output_dir: str | os.PathLike[str], *,
                                matrix_path: str | os.PathLike[str],
                                metadata_path: str | os.PathLike[str],
                                statistics_path: str | os.PathLike[str],
                                producer_id: str | None = None) -> dict[str, Any]:
    """Publish the producer-bound evidence needed by sample-level abundance C views."""
    root = Path(output_dir).resolve()
    audit_path = root / "method_audit.json"
    if not audit_path.is_file():
        raise FileNotFoundError(f"missing producer method audit: {audit_path}")
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    matrix = Path(matrix_path).resolve()
    metadata = Path(metadata_path).resolve()
    statistics = Path(statistics_path).resolve()
    for path in (matrix, metadata, statistics):
        path.relative_to(root)
        if not path.is_file():
            raise FileNotFoundError(path)
    meta = pd.read_csv(metadata, dtype=str)
    if "Sample" not in meta:
        raise ValueError("abundance audit metadata needs Sample")
    sample_ids = meta["Sample"].astype(str).tolist()
    if (meta["Sample"].isna().any() or any(not value.strip() for value in sample_ids)
            or len(set(sample_ids)) != len(sample_ids)):
        raise ValueError("abundance audit metadata has empty or duplicate sample identities")
    source_matrix = pd.read_csv(matrix, dtype={"feature_id": str})
    if ("feature_id" not in source_matrix or source_matrix["feature_id"].isna().any()
            or source_matrix["feature_id"].astype(str).str.strip().eq("").any()
            or source_matrix["feature_id"].astype(str).duplicated().any()):
        raise ValueError("abundance audit matrix has empty or duplicate feature identities")
    missing_samples = sorted(set(sample_ids) - set(source_matrix.columns))
    if missing_samples:
        raise ValueError(f"abundance audit matrix lacks metadata sample columns: {missing_samples}")
    # The statistical producer may retain raw per-file MZmine attributes beside
    # sample intensities. Publish a role-bound matrix with only feature identity,
    # coordinates and exact metadata sample columns; never reinterpret attributes
    # as samples or use the transformed model matrix for display abundance.
    abundance_matrix = root / PROVENANCE_DIR / "abundance_input_matrix.csv"
    matrix_columns = ["feature_id", *[column for column in ("mz", "rt_med")
                                      if column in source_matrix.columns], *sample_ids]
    source_matrix.loc[:, matrix_columns].to_csv(abundance_matrix, index=False)
    matrix = abundance_matrix.resolve()
    role = meta.get("Role", pd.Series("sample", index=meta.index)).astype(str).str.strip().str.casefold()
    group_column = "AnalysisGroup" if "AnalysisGroup" in meta else "Group"
    if group_column not in meta:
        raise ValueError("abundance audit metadata needs AnalysisGroup or Group")
    biological = meta.loc[role == "sample"]
    groups = list(dict.fromkeys(biological[group_column].astype(str).tolist()))
    evidence = dict(audit.get("differential_statistics") or {})
    if len(groups) > 2 and evidence.get("effective_test_method") != "one_way_anova":
        raise ValueError("Multi-group abundance requires the producer's actual omnibus ANOVA audit")
    evidence["comparison_scope"] = "omnibus" if len(groups) > 2 else "pairwise"
    audit["differential_statistics"] = evidence
    audit["abundance_view"] = {
        "schema_version": 1,
        "producer_id": producer_id or str(root),
        "feature_namespace": next(iter({v.get("feature_namespace") for v in load_feature_views(root) if v.get("feature_namespace")}), "unknown"),
        "matrix": {"path": str(matrix.relative_to(root)), "sha256": _sha256_file(matrix)},
        "role_metadata": {"path": str(metadata.relative_to(root)), "sha256": _sha256_file(metadata)},
        "full_statistics": {"path": str(statistics.relative_to(root)), "sha256": _sha256_file(statistics)},
        "feature_ids": pd.read_csv(statistics, dtype={"feature_id": str})["feature_id"].astype(str).tolist(),
        "sample_ids": biological["Sample"].astype(str).tolist(),
        "group_order": groups,
        "group_mapping": audit.get("group_map") or {},
        "transform_method": audit.get("transform_method", evidence.get("test_transform", "unknown")),
        "test_transform": evidence.get("test_transform") or (
            "none" if evidence.get("univariate_backend") == "r_stats"
            else audit.get("transform_method", "unknown")),
        "scale_method": audit.get("scale_method", audit.get("test_scale", "unknown")),
        "test_method": evidence.get("effective_test_method", evidence.get("test_method", "unknown")),
        "comparison_scope": evidence["comparison_scope"],
        "selection_rule": "A-selected exact feature IDs from this full producer family",
        "sample_role_rule": "Role == sample; QC/blank excluded",
        "matrix_scale": "untransformed source values",
        "test_scale": evidence.get("test_scale", "unknown"),
        "use_fdr": evidence.get("use_fdr"),
    }
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return audit["abundance_view"]


def read_abundance_view_audit(output_dir: str | os.PathLike[str]) -> dict[str, Any]:
    """Verify a versioned producer bundle without searching for substitute files."""
    root = Path(output_dir).resolve()
    audit_path = root / "method_audit.json"
    method = json.loads(audit_path.read_text(encoding="utf-8"))
    view = method.get("abundance_view")
    if not isinstance(view, dict) or view.get("schema_version") != 1:
        raise ValueError("Versioned abundance_view evidence is unavailable")
    if view.get("producer_id") != str(root):
        raise ValueError("Abundance producer identity mismatch")
    paths = {}
    for key in ("matrix", "role_metadata", "full_statistics"):
        record = view.get(key) or {}
        path = (root / str(record.get("path") or "")).resolve()
        path.relative_to(root)
        if not path.is_file() or _sha256_file(path) != record.get("sha256"):
            raise ValueError(f"Abundance source digest mismatch: {key}")
        paths[key] = path
    matrix = pd.read_csv(paths["matrix"], dtype={"feature_id": str})
    stats = pd.read_csv(paths["full_statistics"], dtype={"feature_id": str})
    metadata = pd.read_csv(paths["role_metadata"], dtype=str)
    for frame, column in ((matrix, "feature_id"), (stats, "feature_id"), (metadata, "Sample")):
        if (column not in frame or frame[column].isna().any()
                or frame[column].astype(str).str.strip().eq("").any()
                or frame[column].duplicated().any()):
            raise ValueError(f"Invalid abundance identity: {column}")
    family = stats.feature_id.tolist()
    if set(family) != set(matrix.feature_id) or family != view.get("feature_ids"):
        raise ValueError("Abundance matrix/statistics/audit feature family mismatch")
    if not {"Role", "OriginalGroup", "AnalysisGroup"} <= set(metadata):
        raise ValueError("Abundance role metadata lacks explicit producer roles/groups")
    if not set(metadata.Role) <= {"sample", "qc", "blank"}:
        raise ValueError("Invalid abundance sample role")
    samples = metadata.Sample.tolist()
    if set(matrix.columns) != {"feature_id", *samples, *[c for c in ("mz", "rt_med") if c in matrix]}:
        raise ValueError("Abundance matrix sample scope differs from producer role metadata")
    biological = metadata.loc[metadata.Role == "sample"]
    if biological.Sample.tolist() != view.get("sample_ids"):
        raise ValueError("Abundance biological sample identities differ from audit")
    groups = view.get("group_order") or []
    if (len(groups) < 2 or len(set(groups)) != len(groups)
            or set(groups) != set(biological.AnalysisGroup)):
        raise ValueError("Abundance analysis groups differ from producer audit")
    mapping = view.get("group_mapping") or {}
    expected = metadata.OriginalGroup.map(lambda group: str(mapping.get(group, group)))
    if not expected.equals(metadata.AnalysisGroup):
        raise ValueError("Abundance analysis group mapping differs from producer audit")
    evidence = method.get("differential_statistics") or {}
    if (view.get("test_method") != evidence.get("effective_test_method")
            or view.get("test_scale") != evidence.get("test_scale", "unknown")
            or view.get("test_transform") != (evidence.get("test_transform") or (
                "none" if evidence.get("univariate_backend") == "r_stats"
                else method.get("transform_method", "unknown")))
            or view.get("transform_method") != method.get("transform_method")
            or view.get("matrix_scale") != "untransformed source values"
            or evidence.get("use_fdr") is not True):
        raise ValueError("Abundance method/scale/FDR evidence mismatch")
    if len(groups) > 2 and (evidence.get("effective_test_method") != "one_way_anova"
                           or evidence.get("comparison_scope") != "omnibus"):
        raise ValueError("Audited omnibus test is required for multiple groups")
    for name in ("pvalue", "padj"):
        values = pd.to_numeric(stats[name], errors="raise").to_numpy(dtype=float)
        if np.isinf(values).any() or ((np.isfinite(values)) & ((values < 0) | (values > 1))).any():
            raise ValueError(f"Invalid full-family {name}")
    valid_p = np.isfinite(stats.pvalue.to_numpy(dtype=float))
    if (not np.array_equal(valid_p, np.isfinite(stats.padj.to_numpy(dtype=float)))
            or evidence.get("bh_family_size") != int(valid_p.sum())):
        raise ValueError("Abundance finite BH family disagrees with method audit")
    return {"method": method, "view": view, "paths": paths,
            "matrix": matrix, "metadata": metadata, "statistics": stats}


def _sha256_file(path: Path) -> str:
    import hashlib
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_processing_audit(input_dir: str | os.PathLike[str]) -> dict[str, Any]:
    prov = _find_provenance_dir(input_dir)
    if prov is None:
        return {}
    path = prov / AUDIT_FILE
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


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
    columns = _dedupe(normalize_sample_id(value) for value in frame.columns)
    if len(columns) != len(frame.columns):
        raise ValueError("states 的样本身份归一化后重复")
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
    requested_samples = _dedupe(normalize_sample_id(value) for value in sample_ids)
    if any(not value for value in requested_samples):
        raise ValueError("sample_ids 含空身份")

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
            "state_counts": {state: 0 for state in MEASUREMENT_STATES},
        }

    prov = _find_provenance_dir(input_dir)
    if prov is None:
        return _unknown_states("absent", None, "no _provenance directory")
    path = prov / STATE_FILE
    if not path.is_file():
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

    audit = _read_processing_audit(input_dir)
    # A state file is not transferable evidence just because IDs happen to
    # coincide. If a producer declares a matching view, its namespace must bind
    # to the state audit as well.
    matching = [view for view in load_feature_views(input_dir)
                if set(requested_features).issubset(set(map(str, view.get("feature_ids") or [])))
                and set(requested_samples).issubset(set(view.get("sample_ids") or []))]
    namespaces = {view.get("feature_namespace") for view in matching if view.get("feature_namespace")}
    if namespaces and (len(namespaces) != 1 or audit.get("namespace") not in namespaces):
        raise ValueError("测量状态 namespace 与当前 feature view 不匹配")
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
    from agent_c.compat.table_contracts import matrix_numeric_facts
    from agent_c.compat.metadata_roles import resolve_metadata_roles as _resolve_metadata_roles, roles_for_columns as _roles_for_columns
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
        states, meta = load_measurement_state(source.parent, numeric["feature_ids"], samples)
        biological, qc = list(samples), []
        if metadata_path:
            roles, _, _ = _resolve_metadata_roles(read_table(metadata_path), samples,
                sample_column=p.get("sample_column"), role_column=p.get("role_column"))
            if roles is not None:
                roles, missing = _roles_for_columns(samples, roles)
                if missing:
                    raise ValueError(f"metadata sample roles unavailable: {missing}")
                biological = [s for s in samples if roles[s] == "sample"]
                qc = [s for s in samples if roles[s] == "qc"]
        if digest(source) != numeric.get("source_sha256") or (metadata_path and
                digest(Path(metadata_path)) != numeric.get("metadata_sha256")):
            raise ValueError("source or metadata changed during extraction-state inspection")
        if any(digest(Path(path)) != expected for path, expected in companion_hashes.items()):
            raise ValueError("extraction-state companions changed during inspection")
        facts = measurement_state_availability(states, scopes={"biological": biological, "qc": qc}, metadata=meta)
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


def bound_preprocessing_state_facts(step, parameters, profile=None, *, prior_outputs=()) -> dict:
    from agent_c.compat.table_contracts import bound_statistical_numeric_facts
    profile = profile or {}
    numeric = bound_statistical_numeric_facts(step, parameters, profile, prior_outputs=prior_outputs)
    metadata = parameters.get("metadata_csv") or parameters.get("metadata_path") or numeric.get("metadata_path")
    facts = matrix_measurement_state_facts(numeric.get("source_path"), metadata_path=metadata,
        parameters=parameters, numeric_facts=numeric)
    original = profile.get("measurement_state") or {}
    if (numeric.get("source_path") == original.get("source_path")
            and original.get("status") == "verified" and facts.get("status") == "verified"):
        if any(original.get(key) != facts.get(key) for key in
               ("source_sha256", "state_sha256", "companion_sha256", "namespace", "metadata_sha256", "schema_sha256")):
            return {"status": "binding_conflict", "reason": "inspected extraction-state binding changed; re-inspect this actual matrix"}
    return facts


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
        frame.columns = [normalize_sample_id(value) for value in frame.columns]
        frame = frame.reindex(index=list(feature_ids), columns=list(sample_ids))
        for feature_id, row in zip(frame.index.tolist(), frame.to_numpy()):
            for sample_id, value in zip(frame.columns.tolist(), row.tolist()):
                lookup[(feature_id, sample_id)] = bool(value) if not pd.isna(value) else False
    elif isinstance(imputed_mask, Mapping):
        for key, value in imputed_mask.items():
            if not isinstance(key, (tuple, list)) or len(key) != 2:
                raise ValueError("imputed_mask 字典的键必须是 (feature_id, sample_id)")
            lookup[(_string_id(key[0]), normalize_sample_id(key[1]))] = bool(value)
    else:
        array = np.asarray(imputed_mask)
        if array.ndim != 2:
            raise ValueError("imputed_mask 需要二维布尔结构（DataFrame 或 dict）")
        for i, feature_id in enumerate(feature_ids):
            for j, sample_id in enumerate(sample_ids):
                if i < array.shape[0] and j < array.shape[1]:
                    lookup[(feature_id, sample_id)] = bool(array[i, j])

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
    samples = _dedupe(normalize_sample_id(value) for value in sample_ids)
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
    sample_ids = _dedupe(normalize_sample_id(value) for value in sample_cols)
    parents = load_feature_views(parent_dir) if parent_dir else []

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

    _write_state(state_path, canonical_states)
    ids_path.write_text("\n".join(feature_ids) + "\n", encoding="utf-8")

    events = _events_from_mask(imputed_mask, feature_ids, sample_ids, canonical_states,
                               namespace, operations)
    if events is None:
        # 生产者可能已经写过真实稀疏事件（如 XCMS is_filled）；没有就只保证表头存在。
        if not events_path.is_file():
            _write_events(events_path, [])
        event_count = 0
        if events_path.is_file():
            try:
                with events_path.open(encoding="utf-8") as handle:
                    event_count = max(0, sum(1 for _ in handle) - 1)
            except OSError:
                event_count = 0
    else:
        _write_events(events_path, events)
        event_count = len(events)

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
