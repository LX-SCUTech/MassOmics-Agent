"""Explicit quantitative matrix mappings; no synthetic mass or retention time."""
from __future__ import annotations

import json
from pathlib import Path
from collections.abc import Mapping

import pandas as pd

from agent_c.compat.table_contracts import _numeric, column_key, read_table, sample_name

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
    if result.get("schema_version") != 1:
        raise MatrixContractError("matrix_schema.schema_version 必须为 1")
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
    if len(set(normalized_samples)) != len(samples):
        raise MatrixContractError("去除已知文件后缀后样本 ID 冲突")
    if any(c in {"feature_id", "mz", "rt_med"} for c in normalized_samples):
        raise MatrixContractError("样本名与规范属性字段冲突")
    roles = schema.get("feature_roles")
    if not isinstance(roles, Mapping) or set(roles) != set(features):
        raise MatrixContractError("feature_roles 必须为每个真实 feature ID 明确角色", "mapping_required")
    if any(role not in {"measurement", "internal_standard"} for role in roles.values()):
        raise MatrixContractError("feature_roles 只接受 measurement/internal_standard")
    selected = [i for i, f in enumerate(features) if roles[f] == "measurement"]
    if not selected:
        raise MatrixContractError("没有 measurement 特征")
    values = values.copy()
    values.columns = normalized_samples
    values.insert(0, "feature_id", features)
    if coordinates:
        if set(coordinates) - {"mz", "rt", "rt_unit"}:
            raise MatrixContractError("coordinates 有未知字段")
        for key, canonical in (("mz", "mz"), ("rt", "rt_med")):
            if coordinates.get(key):
                numeric = _numeric(frame[coordinates[key]], coordinates[key])
                if numeric.isna().any():
                    raise MatrixContractError(f"坐标 {key} 缺失")
                if key == "rt":
                    unit = coordinates.get("rt_unit")
                    if unit not in {"seconds", "minutes"}:
                        raise MatrixContractError("RT 单位必须明确为 seconds/minutes")
                    numeric = numeric * (60 if unit == "minutes" else 1)
                values[canonical] = numeric.to_numpy()
    if metadata is not None:
        sample_col = next((c for c in metadata if column_key(c) in {"sample", "sample_id"}), None)
        if sample_col is None:
            raise MatrixContractError("metadata 缺少 Sample/sample_id")
        metadata_ids = _ids(metadata[sample_col], "metadata sample_id")
        normalized_metadata = [sample_name(s) for s in metadata_ids]
        if len(set(normalized_metadata)) != len(normalized_metadata):
            raise MatrixContractError("metadata 样本规范化后重复")
        missing_samples = set(normalized_samples) - set(normalized_metadata)
        extra_samples = set(normalized_metadata) - set(normalized_samples)
        if missing_samples or extra_samples:
            raise MatrixContractError(f"metadata 样本不一致: missing={sorted(missing_samples)}, extra={sorted(extra_samples)}")
    result = values.iloc[selected].reset_index(drop=True)
    result = result[["feature_id", *[c for c in ("mz", "rt_med") if c in result], *normalized_samples]]
    details = {"matrix_schema": schema, "sample_metadata": clinical,
               "feature_metadata": attributes, "internal_standard_ids": [f for f in features if roles[f] == "internal_standard"],
               "internal_standard_matrix": values.iloc[[i for i, f in enumerate(features)
                                                         if roles[f] == "internal_standard"]].reset_index(drop=True),
               "source_feature_count": len(features), "coordinate_availability": {k: k in result for k in ("mz", "rt_med")}}
    return result, normalized_samples, details


def resolve_quantitative_matrix(input_path, matrix_schema=None, metadata_path=None):
    root = Path(input_path)
    parent = root if root.is_dir() else root.parent
    sidecar = parent / SCHEMA_FILE
    stored = _schema(sidecar) if sidecar.is_file() else None
    explicit = _schema(matrix_schema) if matrix_schema is not None else None
    if explicit is not None and stored is not None and explicit != stored:
        raise MatrixContractError("显式 matrix_schema 与伴随映射冲突")
    schema = explicit if explicit is not None else stored
    if root.is_dir():
        candidates = [root / name for name in ("feature_table.csv", "feature_table_filtered_imputed.csv") if (root / name).is_file()]
        if not candidates:
            raise FileNotFoundError(f"定量矩阵尚不存在: {root}")
        root = candidates[0]
    # Validate the header first; mapped IDs need not have a standard header.
    frame = read_table(root)
    mapping = _schema(schema)
    id_col = mapping.get("sample_id_column") or mapping.get("feature_id_column")
    if id_col in frame:
        import csv
        with root.open(encoding="utf-8-sig") as handle:
            header = handle.readline()
        csv.field_size_limit(max(csv.field_size_limit(), len(header)))
        sep = max((",", "\t", ";"), key=lambda s: len(next(csv.reader([header], delimiter=s))))
        # Ratio matrices can contain very small fractions. The default parser
        # truncates decimal strings near 1e-16 absolute; retain round-trip floats
        # locally without changing the stricter peak-table reader contract.
        frame = pd.read_csv(root, sep=sep, encoding="utf-8-sig", dtype={id_col: str},
                            float_precision="round_trip")
        frame.columns = [str(c).strip().lstrip("\ufeff") for c in frame.columns]
    metadata = read_table(metadata_path) if metadata_path else None
    result, samples, details = normalize_quantitative_matrix(frame, mapping, metadata)
    details["source_path"] = str(root.resolve())
    from agent_c.compat.measurement_provenance import load_feature_views, normalize_feature_entity
    views = []
    for view in load_feature_views(parent):
        path = Path(view["path"]) if view.get("path") else None
        if (path is None or path.resolve() == root.resolve()
                or (path.is_file() and path.parent.resolve() == parent.resolve()
                    and path.read_bytes() == root.read_bytes())):
            views.append(view)
    namespaces = {v["feature_namespace"] for v in views if v.get("feature_namespace")}
    if len(namespaces) > 1:
        raise MatrixContractError("定量矩阵绑定了相互矛盾的 feature namespaces")
    details["feature_namespace"] = next(iter(namespaces)) if namespaces else "feature-space:" + str(root.resolve())
    provenance = mapping.get("provenance") or {}
    if not isinstance(provenance, Mapping):
        raise MatrixContractError("matrix_schema provenance 必须为对象")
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
