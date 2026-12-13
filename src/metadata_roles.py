"""Shared semantic sample roles for planning and preprocessing boundaries."""

from __future__ import annotations

import pandas as pd

from src.table_contracts import sample_name

METADATA_SAMPLE_COL_ALIASES = (
    "Sample", "sample", "SampleName", "sample_name", "sampleID", "SampleID", "sample_id", "样本名", "样本",
)
METADATA_ROLE_COL_ALIASES = (
    "SampleType", "sample_type", "Role", "role", "Type", "type", "Class", "class",
)
_ROLE_VALUES = {
    **dict.fromkeys(("sample", "biological", "biological sample", "subject", "study sample"), "sample"),
    **dict.fromkeys(("qc", "quality control", "quality_control", "pool"), "qc"),
    **dict.fromkeys(("blank", "solvent", "background"), "blank"),
}


def _column(metadata, explicit, aliases, label):
    if explicit is not None:
        if explicit not in metadata.columns:
            raise ValueError(f"{label} '{explicit}' 不存在于 metadata 列: {list(metadata.columns)}")
        return explicit
    columns = {str(c).strip().casefold(): c for c in metadata.columns}
    return next((columns[a.casefold()] for a in aliases if a.casefold() in columns), None)


def _positive_qc_flags(metadata):
    column = next((c for c in metadata if str(c).strip().casefold() == "is_qc"), None)
    if column is None:
        return [False] * len(metadata)
    return metadata[column].astype(str).str.strip().str.casefold().isin(
        {"true", "1", "1.0", "yes", "t"}).tolist()


def resolve_metadata_roles(metadata: pd.DataFrame, sample_cols, *, sample_column=None,
                           role_column=None, sample_aliases=None, role_aliases=None):
    """Return (normalized sample -> semantic role or None, sample column, role column).

    Explicit column bindings take precedence and never silently fall back.
    Unknown role values remain unknown. A boolean is_qc flag alone cannot prove
    biological/blank roles; with semantic roles, its true values mark QC unless
    the caller explicitly bound a role column.
    """
    sample_col = _column(metadata, sample_column,
                         sample_aliases or METADATA_SAMPLE_COL_ALIASES, "sample_column")
    if sample_col is None:
        raise ValueError(f"metadata 缺少样本名列，实际列: {list(metadata.columns)}")
    role_col = _column(metadata, role_column,
                       role_aliases or METADATA_ROLE_COL_ALIASES, "role_column")
    if role_col is None:
        return None, sample_col, None
    names = metadata[sample_col].map(sample_name)
    if names.duplicated().any():
        duplicate = sorted({str(v) for v in names[names.duplicated()]})
        raise ValueError(f"metadata 样本名重复，无法确定角色: {duplicate}")
    roles = {name: _ROLE_VALUES.get(str(value).strip().casefold())
             for name, value in zip(names, metadata[role_col])}
    if role_column is None:
        for name, flag in zip(names, _positive_qc_flags(metadata)):
            if flag:
                roles[name] = "qc"
    return roles, sample_col, role_col


def statistical_roles(metadata, sample_column, group_column):
    """Use the legacy biological default only for unmarked statistical samples.

    Positive QC flags override even an explicit sample label.
    """
    from src.tool_capabilities import statistical_role

    roles, _, role_column = resolve_metadata_roles(metadata, [], sample_column=sample_column)
    flags = _positive_qc_flags(metadata)
    result = []
    for i, (sample, group) in enumerate(zip(metadata[sample_column], metadata[group_column])):
        raw = metadata[role_column].iloc[i] if role_column else "sample"
        role = (roles or {}).get(sample_name(sample)) or raw
        if flags[i]:
            role = "qc"
        result.append(statistical_role(role, group))
    return result


def roles_for_columns(sample_cols, roles):
    """Resolve matrix columns without guessing roles from filenames or groups."""
    role_by_col = {c: (roles or {}).get(sample_name(c)) for c in sample_cols}
    return role_by_col, [c for c in sample_cols if role_by_col[c] is None]


def validate_preprocessing_roles(metadata, parameters=None):
    """Validate metadata prerequisites even before the feature matrix exists."""
    p = parameters or {}
    required = (p.get("neighbor_scope") == "sample_only" or p.get("presence_scope") == "any_group"
                or p.get("qc_rsd_max") is not None or p.get("qc_detection_min") is not None
                or p.get("role_column") is not None or p.get("sample_column") is not None)
    if metadata is None:
        if required:
            raise ValueError("kNN 所选参数需要明确 metadata sample/qc/blank 角色")
        return
    roles, sample_col, _ = resolve_metadata_roles(
        metadata, [], sample_column=p.get("sample_column"), role_column=p.get("role_column"))
    if roles is None:
        if required:
            raise ValueError("kNN 所选参数需要明确 metadata 角色列，例如 SampleType 或 Role")
        return
    unresolved = [name for name, role in roles.items() if role is None]
    if unresolved:
        raise ValueError(f"metadata 样本缺少明确 sample/qc/blank 角色: {unresolved}")
    if "sample" not in roles.values():
        raise ValueError("metadata 角色未标记任何 biological/sample 样本")
    if ((p.get("qc_rsd_max") is not None or p.get("qc_detection_min") is not None)
            and sum(role == "qc" for role in roles.values()) < 2):
        raise ValueError("kNN QC 过滤需要至少 2 个明确 qc 角色样本")
    if p.get("presence_scope") == "any_group":
        if "Group" not in metadata.columns:
            raise ValueError("presence_scope=any_group requires explicit metadata Group")
        biological = metadata[sample_col].map(sample_name).map(roles).eq("sample")
        if metadata.loc[biological, "Group"].isna().any():
            raise ValueError("presence_scope=any_group requires nonmissing biological groups")


def validate_batch_preprocessing_metadata(metadata, parameters):
    """Reuse the batch producer's metadata decisions before a matrix exists."""
    from copy import deepcopy
    from src.tools.pre_statistics.batch_pipeline import BATCH_ASSUMPTIONS, prepare_batch_recipe
    from src.tools.pre_statistics._pipeline import _batch_design_precondition

    validate_preprocessing_roles(metadata, {**parameters, "neighbor_scope": "sample_only"})
    for name in ("batch_column", "batch_effect_evidence"):
        if not isinstance(parameters.get(name), str) or not parameters[name].strip():
            raise ValueError(f"{name} is required and must be a non-empty string")
    if parameters.get("batch_effect_assumption") not in BATCH_ASSUMPTIONS:
        raise ValueError(f"batch_effect_assumption must be one of {BATCH_ASSUMPTIONS}")
    if parameters.get("batch_effect_assumption") == "multiplicative" and not (
        isinstance(parameters.get("group_column"), str) and parameters["group_column"].strip()
    ):
        raise ValueError("batch_effect_assumption='multiplicative' requires group_column")
    roles, sample_column, _ = resolve_metadata_roles(
        metadata, [], role_column=parameters.get("role_column"))
    indexed = metadata.copy()
    indexed[sample_column] = indexed[sample_column].map(sample_name)
    indexed = indexed.set_index(sample_column)
    samples = [sample for sample in indexed.index if roles.get(sample) != "blank"]
    indexed = indexed.loc[samples]
    context = {"group_column": None, **deepcopy(parameters), "samples": samples,
               "role_by_col": roles, "effective_parameters": {}}
    result = prepare_batch_recipe(context, None, samples, indexed, roles)
    if result.get("blocked"):
        raise ValueError("batch metadata_precondition: " + result["blocked"]["reason"])
    design = _batch_design_precondition(context["effective_parameters"]["step2_sample_ids"], context)
    if design.get("status") == "blocked":
        raise ValueError("batch metadata_precondition: " + design["reason"])
