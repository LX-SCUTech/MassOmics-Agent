"""Explicit quantitative matrix mappings; no synthetic mass or retention time."""
from __future__ import annotations

import json
from pathlib import Path
from collections.abc import Mapping

import pandas as pd

from src.metadata_roles import read_sample_sheet, resolve_metadata_roles
from src.table_contracts import (
    _numeric, check_rt_unit, check_sample_scope, column_key, read_table, sample_name, table_sha256,
)

SCHEMA_FILE = "quantitative_matrix.schema.json"


class MatrixContractError(ValueError):
    def __init__(self, message: str, status: str = "invalid_input"):
        super().__init__(message)
        self.status = status


def _ids(values, label):
    values = ["" if pd.isna(v) else str(v).strip() for v in values]
    if any(not v for v in values) or len(set(values)) != len(values):
        raise MatrixContractError(f"{label} 为空或重复")
    return values


def _schema(value):
    mapping_supplied = value is not None

    def read_schema_file(path):
        try:
            if not path.is_file():
                raise MatrixContractError(f"matrix_schema 文件不存在或不是普通文件: {path}")
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, ValueError) as exc:
            raise MatrixContractError(f"matrix_schema 文件不能读取为 JSON 对象: {path}: {exc}") from exc

    if isinstance(value, Path):
        value = read_schema_file(value)
    elif isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            # A string is either JSON text or an explicit existing local file;
            # an invalid explicit mapping never falls back to a source sidecar.
            value = read_schema_file(Path(value))
    if not isinstance(value, Mapping):
        if not mapping_supplied:
            raise MatrixContractError("quantitative_matrix 需要显式 matrix_schema", "mapping_required")
        raise MatrixContractError("matrix_schema 必须为 JSON 对象")
    result = dict(value)
    if type(result.get("schema_version")) is not int or result["schema_version"] != 1:
        raise MatrixContractError("matrix_schema.schema_version 必须为 1")
    for key in ("feature_columns", "sample_columns", "metadata_columns"):
        columns = result.get(key, [])
        if not isinstance(columns, list) or not all(isinstance(c, str) and c.strip() for c in columns):
            raise MatrixContractError(f"matrix_schema.{key} 必须是非空列名组成的列表")
    for key in ("sample_id_column", "feature_id_column"):
        column = result.get(key)
        if column is not None and (not isinstance(column, str) or not column.strip()):
            raise MatrixContractError(f"matrix_schema.{key} 必须是非空列名")
    coordinates = result.get("coordinates")
    if coordinates is not None:
        if not isinstance(coordinates, Mapping):
            raise MatrixContractError("matrix_schema.coordinates 必须为对象")
        for key, column in coordinates.items():
            if key not in {"mz", "rt", "rt_unit"} or (column is not None and (
                    not isinstance(column, str) or not column.strip())):
                raise MatrixContractError(f"matrix_schema.coordinates.{key} 无效")
    if not isinstance(result.get("provenance", {}), Mapping):
        raise MatrixContractError("matrix_schema.provenance 必须为对象")
    return result


def normalize_quantitative_matrix(frame, matrix_schema, metadata=None):
    """Return (feature×sample frame, sample IDs, mapping details), without imputation.

    Internal standards stay in the source and mapping, but are excluded from the
    statistical measurement view. Clinical columns are returned separately.
    """
    schema = _schema(matrix_schema)
    columns = [str(c).strip() for c in frame.columns]
    if len({column_key(c) for c in columns}) != len(columns):
        raise MatrixContractError("矩阵表头有重复或规范化名称冲突")
    frame = frame.copy()
    frame.columns = columns
    orientation = schema.get("orientation")
    meta_columns = list(schema.get("metadata_columns") or [])
    coordinates = schema.get("coordinates")
    if coordinates is not None and orientation != "feature_by_sample":
        raise MatrixContractError("sample_by_feature 坐标不能映射为样本行上的列")
    coordinate_columns = [coordinates[k] for k in ("mz", "rt") if coordinates and coordinates.get(k)]
    if orientation == "sample_by_feature":
        id_column = schema.get("sample_id_column")
        features = list(schema.get("feature_columns") or [])
        if schema.get("feature_id_column") or schema.get("sample_columns"):
            raise MatrixContractError("sample_by_feature 不接受 feature_id_column/sample_columns")
        if not id_column or not features:
            raise MatrixContractError("必须明确 sample_id_column 和 feature_columns", "mapping_required")
        axis_columns = [id_column, *features]
    elif orientation == "feature_by_sample":
        id_column = schema.get("feature_id_column")
        sample_columns = list(schema.get("sample_columns") or [])
        if schema.get("sample_id_column") or schema.get("feature_columns"):
            raise MatrixContractError("feature_by_sample 不接受 sample_id_column/feature_columns")
        if not id_column or not sample_columns:
            raise MatrixContractError("必须明确 feature_id_column 和 sample_columns", "mapping_required")
        axis_columns = [id_column, *sample_columns]
    else:
        raise MatrixContractError("orientation 必须明确为 sample_by_feature 或 feature_by_sample", "mapping_required")
    all_columns = [*axis_columns, *meta_columns, *coordinate_columns]
    if len(all_columns) != len(set(all_columns)):
        raise MatrixContractError("标识、测量、metadata 和坐标列不能重叠")
    missing = set(all_columns) - set(columns)
    unclassified = set(columns) - set(all_columns)
    if missing:
        raise MatrixContractError(f"matrix_schema 引用不存在的列: {sorted(missing)}")
    if unclassified:
        raise MatrixContractError(f"矩阵列角色未分类: {sorted(unclassified)}", "mapping_required")
    if orientation == "sample_by_feature":
        samples = _ids(frame[id_column], "sample_id")
        values = frame[features].apply(lambda col: _numeric(col, str(col.name))).T
        clinical = frame[[id_column, *meta_columns]].copy()
        clinical = clinical.rename(columns={id_column: "Sample"})
        attributes = pd.DataFrame({"feature_id": features})
    else:
        features = _ids(frame[id_column], "feature_id")
        samples = _ids(sample_columns, "sample_id")
        values = frame[sample_columns].apply(lambda col: _numeric(col, str(col.name)))
        clinical = pd.DataFrame()
        attributes = frame[[id_column, *meta_columns]].rename(columns={id_column: "feature_id"})
    normalized_samples = [sample_name(s) for s in samples]
    if not all(normalized_samples) or len(set(normalized_samples)) != len(samples):
        raise MatrixContractError("去除已知文件后缀后样本 ID 冲突")
    if any(c in {"feature_id", "mz", "rt_med"} for c in normalized_samples):
        raise MatrixContractError("样本名与规范属性字段冲突")
    roles = schema.get("feature_roles")
    if not isinstance(roles, Mapping) or set(roles) != set(features):
        raise MatrixContractError("feature_roles 必须为每个真实 feature ID 明确角色", "mapping_required")
    if any(role not in ("measurement", "internal_standard") for role in roles.values()):
        raise MatrixContractError("feature_roles 只接受 measurement/internal_standard")
    selected = [i for i, f in enumerate(features) if roles[f] == "measurement"]
    if not selected:
        raise MatrixContractError("没有 measurement 特征")
    values = values.copy()
    values.columns = normalized_samples
    values.insert(0, "feature_id", features)
    if coordinates:
        for key, canonical in (("mz", "mz"), ("rt", "rt_med")):
            if coordinates.get(key):
                numeric = _numeric(frame[coordinates[key]], coordinates[key])
                if numeric.isna().any():
                    raise MatrixContractError(f"坐标 {key} 缺失")
                if key == "rt":
                    unit = coordinates.get("rt_unit")
                    if unit not in {"seconds", "minutes"}:
                        raise MatrixContractError("RT 单位必须明确为 seconds/minutes")
                    check_rt_unit(coordinates[key], [unit == "minutes"])
                    numeric = numeric * (60 if unit == "minutes" else 1)
                values[canonical] = numeric.to_numpy()
    if metadata is not None:
        try:
            _, sample_col, _ = resolve_metadata_roles(metadata)
            normalized_metadata = metadata[sample_col].map(sample_name).tolist()
            check_sample_scope(normalized_samples, normalized_metadata)
        except ValueError as exc:
            raise MatrixContractError(f"metadata 样本不一致: {exc}") from exc
    result = values.iloc[selected].reset_index(drop=True)
    result = result[["feature_id", *[c for c in ("mz", "rt_med") if c in result], *normalized_samples]]
    details = {"matrix_schema": schema, "sample_metadata": clinical,
               "feature_metadata": attributes, "internal_standard_ids": [f for f in features if roles[f] == "internal_standard"],
               "internal_standard_matrix": values.iloc[[i for i, f in enumerate(features)
                                                         if roles[f] == "internal_standard"]].reset_index(drop=True),
               "source_feature_count": len(features), "coordinate_availability": {k: k in result for k in ("mz", "rt_med")}}
    return result, normalized_samples, details


_TABLE_NAMES = ("feature_table.csv", "feature_table_filtered_imputed.csv")


def require_unmapped_table(source):
    root = Path(source)
    if ((root.parent if root.is_file() else root) / SCHEMA_FILE).is_file():
        raise MatrixContractError("输入已声明 quantitative_matrix，请使用支持此映射的工具并明确 input_type")


def quantitative_table_path(source):
    root = Path(source)
    if not root.is_dir():
        return root
    candidates = [root / name for name in _TABLE_NAMES if (root / name).is_file()]
    if not candidates:
        raise MatrixContractError(f"定量矩阵尚不存在，请明确指定文件: {root}")
    if len(candidates) > 1 and table_sha256(candidates[0]) != table_sha256(candidates[1]):
        raise MatrixContractError("目录存在不同的定量矩阵，请明确指定输入文件")
    return candidates[0]


def resolve_quantitative_matrix(input_path, matrix_schema=None, metadata_path=None):
    root = Path(input_path)
    parent = root if root.is_dir() else root.parent
    sidecar = parent / SCHEMA_FILE
    stored = _schema(sidecar) if sidecar.is_file() else None
    explicit = _schema(matrix_schema) if matrix_schema is not None else None
    if explicit is not None and stored is not None and explicit != stored:
        raise MatrixContractError("显式 matrix_schema 与伴随映射冲突")
    schema = explicit if explicit is not None else stored
    root = quantitative_table_path(root)
    mapping = _schema(schema)
    id_col = mapping.get("sample_id_column") or mapping.get("feature_id_column")
    frame = read_table(root, text_columns=[id_col])
    metadata = read_sample_sheet(metadata_path)[0] if metadata_path else None
    result, samples, details = normalize_quantitative_matrix(frame, mapping, metadata)
    details["source_path"] = str(root.resolve())
    from src.measurement_provenance import load_feature_views, normalize_feature_entity, select_table_view

    declared = load_feature_views(parent, strict=True, allow_metadata_only=True)
    bound = root
    if declared and root.name in _TABLE_NAMES:
        # Only the two canonical aliases may refer to the same registered copy.
        other = next(parent / name for name in _TABLE_NAMES if name != root.name)
        registered = {Path(v["path"]).resolve() for v in declared if v.get("path")}
        if root.resolve() not in registered and other.resolve() in registered:
            if not other.is_file() or table_sha256(root) != table_sha256(other):
                raise MatrixContractError("定量矩阵副本与登记表内容不一致")
            bound = other
    views = []
    if declared:
        try:
            view = select_table_view(bound, declared)
            check_sample_scope(samples, view_ids=view.get("sample_ids", []))
        except ValueError as exc:
            raise MatrixContractError(str(exc)) from exc
        if view.get("feature_ids") != result.feature_id.tolist() or not view.get("feature_namespace"):
            raise MatrixContractError("定量矩阵与来源记录的 feature_ids 或 feature_namespace 不一致")
        views.append(view)
    details["feature_namespace"] = views[0]["feature_namespace"] if views else "feature-space:" + str(root.resolve())
    details["bound_path"] = str(bound.resolve())
    provenance = mapping.get("provenance") or {}
    for field in ("quantity", "intensity_scale", "feature_entity"):
        known = [v[field] for v in views if field in v and v[field] not in (None, "unknown")]
        if field in provenance:
            known.append(provenance[field])
        if known and any(value != known[0] for value in known[1:]):
            raise MatrixContractError(f"{field} 来源声明冲突", "mapping_required")
        details[field] = known[0] if known else ({"type": "unknown", "source": "unknown", "evidence_ref": ""} if field == "feature_entity" else "unknown")
    entity = normalize_feature_entity(details["feature_entity"], mapping["feature_roles"])
    if entity.get("by_feature"):
        entity["by_feature"] = {key: value for key, value in entity["by_feature"].items()
                                if key in set(result.feature_id)}
    details["feature_entity"] = entity
    return result, samples, details


def canonical_matrix_schema(frame, samples):
    return {"schema_version": 1, "orientation": "feature_by_sample", "sample_id_column": None,
            "feature_id_column": "feature_id", "sample_columns": list(samples), "feature_columns": [],
            "feature_roles": {str(f): "measurement" for f in frame.feature_id}, "metadata_columns": [],
            "coordinates": ({"mz": "mz" if "mz" in frame else None, "rt": "rt_med" if "rt_med" in frame else None,
                             "rt_unit": "seconds"} if "mz" in frame or "rt_med" in frame else None)}
