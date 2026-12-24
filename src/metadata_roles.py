"""Shared semantic sample roles for planning and preprocessing boundaries."""

from __future__ import annotations

import csv

import pandas as pd

from src.table_contracts import METADATA_SAMPLE_COL_ALIASES, column_key, read_table_header, sample_name

METADATA_ROLE_COL_ALIASES = (
    "SampleType", "sample_type", "Role", "role", "Type", "type", "Class", "class",
)
_ROLE_VALUES = {
    **dict.fromkeys(("sample", "biological", "biological sample", "subject", "study sample"), "sample"),
    **dict.fromkeys(("qc", "quality control", "quality_control", "qualitycontrol", "pool", "qcpool", "pooled qc"), "qc"),
    **dict.fromkeys(("blank", "solvent", "background", "empty", "blank sample", "method blank", "method_blank"), "blank"),
}


def read_sample_sheet(path):
    """Read identities as text, including leading zeroes, before selecting any samples."""
    delimiter, _ = read_table_header(path)
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=delimiter, strict=True)
        header = next(reader, [])
        rows = [row for row in reader if row]
    columns = [name.strip().casefold() for name in header]
    if not rows or not columns or len(set(columns)) != len(columns):
        raise ValueError("metadata 为空或列名重复")
    if any(len(row) != len(columns) for row in rows):
        raise ValueError("metadata 行的列数与表头不一致")
    return pd.DataFrame(rows, columns=[name.strip() for name in header]), header


def normalize_role(value):
    return _ROLE_VALUES.get(str(value).strip().casefold())


def sample_name_column(frame):
    aliases = {column_key(c) for c in METADATA_SAMPLE_COL_ALIASES}
    columns = [c for c in frame if column_key(c) in aliases]
    if len(columns) != 1:
        raise ValueError(f"metadata 必须含唯一的样本名列，实际识别到 {columns}")
    return columns[0]


def matrix_metadata(path, *, role_column=None):
    """Read all samples independently of comparison and role selection."""
    frame, _ = read_sample_sheet(path)
    sample = sample_name_column(frame)
    roles, _, _ = resolve_metadata_roles(frame, sample_column=sample, role_column=role_column)
    return frame, frame[sample].map(sample_name).tolist(), roles or {}


def read_metadata(path):
    """Preserve literal IDs and group labels across planning and execution."""
    frame, header = read_sample_sheet(path)
    frame.columns = frame.columns.str.casefold()
    roles, sample_col, _ = resolve_metadata_roles(frame)
    return frame, roles, sample_col, header


def _column(metadata, explicit, aliases, label):
    if explicit is not None:
        if explicit not in metadata.columns:
            raise ValueError(f"{label} '{explicit}' 不存在于 metadata 列: {list(metadata.columns)}")
        return explicit
    columns = {str(c).strip().casefold(): c for c in metadata.columns}
    return next((columns[a.casefold()] for a in aliases if a.casefold() in columns), None)


def _qc_flags(metadata):
    column = _column(metadata, None, ("is_qc",), "is_qc")
    if column is None:
        return [None] * len(metadata)
    values = {**dict.fromkeys(("true", "1", "1.0", "yes", "t"), True),
              **dict.fromkeys(("false", "0", "0.0", "no", "f"), False)}
    return [values.get(str(v).strip().casefold()) for v in metadata[column]]


_RESERVED_GROUPS = {"bk": "blank", "qc": "qc"}


def resolve_metadata_roles(metadata: pd.DataFrame, sample_cols=None, *, sample_column=None,
                           role_column=None, sample_aliases=None, role_aliases=None):
    """Validate the full sheet before any subset. Only a semantic label proves a role."""
    sample_col = (sample_name_column(metadata) if sample_column is None and not sample_aliases
                  else _column(metadata, sample_column, sample_aliases or METADATA_SAMPLE_COL_ALIASES, "sample_column"))
    if sample_col is None:
        raise ValueError(f"metadata 缺少样本名列，实际列: {list(metadata.columns)}")
    names = metadata[sample_col].fillna("").map(sample_name)
    if not names.all():
        raise ValueError("metadata 样本名为空")
    if names.duplicated().any():
        raise ValueError(f"metadata 样本名重复 (duplicate normalized sample identity): {names[names.duplicated()].tolist()}")
    aliases = role_aliases or METADATA_ROLE_COL_ALIASES
    role_col = _column(metadata, role_column, aliases, "role_column")
    keys = {alias.casefold() for alias in aliases}
    columns = ([role_col] if role_column is not None else
               [c for c in metadata if str(c).strip().casefold() in keys])
    group = _column(metadata, None, ("Group", "BiologicalGroup", "biological_group"), "Group")
    roles = {}
    for pos, (name, flag) in enumerate(zip(names, _qc_flags(metadata))):
        row = metadata.iloc[pos]
        declared = {c: normalize_role(row[c]) for c in columns}
        known = {r for r in declared.values() if r}
        if len(known) > 1:
            raise ValueError(f"样本 {name} 角色列冲突: {declared}")
        role = next(iter(known), None)
        reserved = _RESERVED_GROUPS.get(str(row[group]).strip().casefold()) if group else None
        if reserved and role and reserved != role:
            raise ValueError(f"样本 {name} 的 {group}={row[group]} 与角色列 {declared} 冲突")
        if flag is not None and (role or reserved) and flag != ((role or reserved) == "qc"):
            raise ValueError(f"样本 {name} 的 is_qc={flag} 与分组或角色列 {declared} 冲突")
        roles[name] = role
    return roles if role_col is not None else None, sample_col, role_col


def statistical_roles(metadata, sample_column, group_column):
    """Unmarked samples can enter ordinary statistics without becoming observed roles."""
    roles, _, _ = resolve_metadata_roles(metadata, sample_column=sample_column)
    result = []
    for sample, group, flag in zip(metadata[sample_column], metadata[group_column], _qc_flags(metadata)):
        reserved = _RESERVED_GROUPS.get(str(group).strip().casefold())
        role = roles.get(sample_name(sample)) if roles is not None else "sample"
        result.append(reserved or ("qc" if flag else role))
    return result


def statistical_metadata(path):
    """One identity-preserving group table for invocation planning and the backends."""
    frame, _ = read_sample_sheet(path)
    sample = sample_name_column(frame)
    group = _column(frame, None, ("Group",), "group")
    if group is None:
        raise ValueError("metadata 必须含 Group 列")
    names = frame[sample].map(sample_name)
    roles = statistical_roles(frame, sample, group)
    for name, label, role in zip(names, frame[group], roles):
        if not role or (role == "sample" and not label.strip()):
            raise ValueError(f"监督分析无法确定样本 {name} 的角色或分组")
    marked = _column(frame, None, (*METADATA_ROLE_COL_ALIASES, "is_qc"), "role")
    return pd.DataFrame({"Sample": names, "Group": frame[group], "Role": roles}), marked is not None


def roles_for_columns(sample_cols, roles):
    """Resolve matrix columns without guessing roles from filenames or groups."""
    role_by_col = {c: (roles or {}).get(sample_name(c)) for c in sample_cols}
    return role_by_col, [c for c in sample_cols if role_by_col[c] is None]
