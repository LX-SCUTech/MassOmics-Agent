"""03 纵向与双因素分析宽表批量封装：复用单结局长表拟合与共享 BH-FDR。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.metadata_roles import resolve_metadata_roles, sample_name, sample_name_column, statistical_roles
from src.table_contracts import column_key, normalize_feature_table, read_table
from src.tools.statistics.univariate._two_group_core import bh_fdr

from .mixed_effects import run_mixed_effects
from .two_factor_anova import run_two_factor_anova

_OUTCOME_COL = "_moa_outcome_value"


def _load_metadata(metadata_csv: str | Path | pd.DataFrame) -> tuple[pd.DataFrame, str, list[str], dict[str, str]]:
    if isinstance(metadata_csv, pd.DataFrame):
        meta = metadata_csv.copy()
    else:
        meta = read_table(Path(metadata_csv))
    meta.columns = [str(c).strip().lstrip("\ufeff") for c in meta.columns]
    if meta.columns.has_duplicates:
        dups = meta.columns[meta.columns.duplicated()].unique().tolist()
        raise ValueError(f"metadata 含重复列名: {dups}")
    if meta.empty:
        raise ValueError("metadata 为空")
    sample_col = sample_name_column(meta)
    meta[sample_col] = meta[sample_col].map(sample_name)
    if meta[sample_col].eq("").any():
        raise ValueError("metadata 含空样本名")
    if meta[sample_col].duplicated().any():
        dups = meta.loc[meta[sample_col].duplicated(), sample_col].unique().tolist()
        raise ValueError(f"metadata 含重复样本名: {dups}")
    group_cols = [c for c in meta.columns if column_key(c) == "group"]
    if len(group_cols) == 1:
        eligibility = statistical_roles(meta, sample_col, group_cols[0])
        role_map = dict(zip(meta[sample_col].tolist(), eligibility))
    else:
        resolved, _, _ = resolve_metadata_roles(meta, sample_column=sample_col)
        if resolved is None:
            role_map = {s: "sample" for s in meta[sample_col].tolist()}
        else:
            role_map = {s: resolved.get(s, "sample") for s in meta[sample_col].tolist()}
    samples = meta[sample_col].tolist()
    return meta, sample_col, samples, role_map


def _load_wide_matrix(
    data: str | Path | pd.DataFrame | dict[str, Any],
    *,
    metadata_ids: list[str],
    role_map: dict[str, str],
) -> tuple[pd.DataFrame, list[str]]:
    if isinstance(data, pd.DataFrame):
        raw = data.copy()
    elif isinstance(data, dict):
        columns = data.get("columns")
        rows = data.get("rows")
        if not isinstance(columns, list) or not isinstance(rows, list):
            raise ValueError("宽表字典输入必须包含 columns 和 rows 列表")
        raw = pd.DataFrame(rows, columns=[str(c) for c in columns])
    else:
        path = Path(data)
        if not path.is_file():
            raise FileNotFoundError(f"宽表特征矩阵文件不存在: {path}")
        raw = read_table(path)
    frame, samples = normalize_feature_table(
        raw,
        require_samples=True,
        require_coordinates=False,
        metadata_ids=metadata_ids,
        roles=role_map,
        allow_missing_blanks=True,
    )
    if frame.empty:
        raise ValueError("宽表特征矩阵为空")
    return frame, samples


def _prepare_wide_inputs(
    data: str | Path | pd.DataFrame | dict[str, Any],
    metadata_csv: str | Path | pd.DataFrame,
    *,
    factor_a: str,
    factor_b: str,
    subject: str | None,
    covariates: Sequence[str],
    runner,
    runner_kwargs: dict[str, Any],
    feature_namespace: str,
    contrast_id: str,
) -> tuple[pd.DataFrame, pd.DataFrame, list[str], list[str], str]:
    meta_df, sample_col, meta_samples, role_map = _load_metadata(metadata_csv)
    matrix_df, matrix_samples = _load_wide_matrix(data, metadata_ids=meta_samples, role_map=role_map)

    design_cols = [factor_a, factor_b, *covariates]
    if subject is not None:
        design_cols.append(subject)
    if _OUTCOME_COL in design_cols or _OUTCOME_COL in meta_df.columns:
        raise ValueError(f"metadata 不得包含保留列名 {_OUTCOME_COL!r}")
    if len(set(design_cols)) != len(design_cols):
        raise ValueError("因素、subject 和 covariates 必须是不同列")
    missing_cols = [col for col in design_cols if col not in meta_df.columns]
    if missing_cols:
        raise ValueError(f"metadata 缺少设计列: {missing_cols}")

    selected_samples = [s for s in meta_samples if role_map.get(s) == "sample"]
    excluded_samples = [s for s in meta_samples if role_map.get(s) != "sample"]
    if not selected_samples:
        raise ValueError("排除 QC/blank 后没有可用的生物样本")
    missing_samples = [s for s in selected_samples if s not in matrix_samples]
    if missing_samples:
        raise ValueError(f"宽表特征矩阵缺少生物样本列: {missing_samples}")

    sample_meta = meta_df.set_index(sample_col).loc[selected_samples].reset_index()

    # Probe sample-level design validity once before iterating over features.
    probe_df = sample_meta.loc[:, design_cols].copy()
    probe_df[_OUTCOME_COL] = np.random.default_rng(0).standard_normal(len(selected_samples))
    runner(
        probe_df,
        outcome=_OUTCOME_COL,
        factor_a=factor_a,
        factor_b=factor_b,
        subject=subject,
        covariates=covariates,
        feature_namespace=feature_namespace,
        contrast_id=contrast_id,
        **runner_kwargs,
    )

    if "feature_id" not in matrix_df.columns:
        raise ValueError("宽表特征矩阵缺少 feature_id 列")
    return matrix_df, sample_meta, selected_samples, excluded_samples, sample_col


def _write_audit(output_dir: str | Path | None, audit: dict[str, Any]) -> str | None:
    if output_dir is None:
        return None
    target = Path(output_dir)
    if not target.is_dir():
        raise FileNotFoundError(f"output_dir 必须为已存在的运行目录: {target}")
    audit_path = target / "longitudinal_audit.json"
    if audit_path.exists() or audit_path.is_symlink():
        raise FileExistsError(f"拒绝覆盖已有审计文件: {audit_path}")
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return str(audit_path)


def _run_batch(
    data: str | Path | pd.DataFrame | dict[str, Any],
    *,
    metadata_csv: str | Path | pd.DataFrame,
    factor_a: str,
    factor_b: str,
    subject: str | None,
    covariates: Sequence[str],
    feature_namespace: str,
    contrast_id: str,
    runner,
    runner_kwargs: dict[str, Any],
    term_column: str,
    output_dir: str | Path | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    if not str(feature_namespace).strip() or not str(contrast_id).strip():
        raise ValueError("feature_namespace 和 contrast_id 必须显式提供")
    cov_tuple = tuple(covariates or ())
    matrix_df, sample_meta, selected_samples, excluded_samples, _ = _prepare_wide_inputs(
        data,
        metadata_csv,
        factor_a=factor_a,
        factor_b=factor_b,
        subject=subject,
        covariates=cov_tuple,
        runner=runner,
        runner_kwargs=runner_kwargs,
        feature_namespace=feature_namespace,
        contrast_id=contrast_id,
    )

    design_cols = [factor_a, factor_b, *cov_tuple]
    if subject is not None:
        design_cols.append(subject)
    base_design = sample_meta.loc[:, design_cols].copy()

    values_block = matrix_df.loc[:, selected_samples]
    feature_ids = matrix_df["feature_id"].astype(str).tolist()
    results: list[pd.DataFrame] = []
    failed_features: list[dict[str, str]] = []
    first_meta: dict[str, Any] | None = None

    for idx, feature_id in enumerate(feature_ids):
        long_df = base_design.copy()
        long_df[_OUTCOME_COL] = values_block.iloc[idx].to_numpy()
        try:
            table, meta = runner(
                long_df,
                outcome=_OUTCOME_COL,
                factor_a=factor_a,
                factor_b=factor_b,
                subject=subject,
                covariates=cov_tuple,
                feature_namespace=feature_namespace,
                contrast_id=contrast_id,
                **runner_kwargs,
            )
        except (ValueError, RuntimeError) as exc:
            failed_features.append({"feature_id": feature_id, "reason": str(exc)})
            continue
        if first_meta is None:
            first_meta = dict(meta)
        part = table.copy()
        part.insert(0, "feature_id", feature_id)
        results.append(part)

    n_total = len(feature_ids)
    n_tested = len(results)
    n_failed = len(failed_features)
    if n_tested == 0:
        preview = "; ".join(f"{item['feature_id']}: {item['reason']}" for item in failed_features[:5])
        raise RuntimeError(f"宽表批量分析中全部 {n_total} 个特征均失败: {preview}")

    combined = pd.concat(results, ignore_index=True)
    if term_column not in combined.columns or "pvalue" not in combined.columns:
        raise RuntimeError(f"单特征结果表缺少预期列 {term_column!r} 或 'pvalue'")
    padj = np.full(len(combined), np.nan, dtype=float)
    for _, group_idx in combined.groupby(term_column, observed=True, sort=False).groups.items():
        positions = np.asarray(list(group_idx), dtype=int)
        padj[positions] = bh_fdr(combined.loc[positions, "pvalue"].to_numpy(dtype=float))
    combined["padj"] = padj

    audit: dict[str, Any] = {
        **(first_meta or {}),
        "mode": "wide_feature_batch",
        "outcome": "feature_intensity",
        "feature_namespace": str(feature_namespace),
        "contrast_id": str(contrast_id),
        "n_features_total": n_total,
        "n_features_tested": n_tested,
        "n_features_failed": n_failed,
        "failed_features": failed_features,
        "n_samples_used": len(selected_samples),
        "excluded_non_sample_ids": excluded_samples,
        "fdr_method": "benjamini_hochberg",
        "fdr_scope": "per_term",
        "term_column": term_column,
    }
    audit_path = _write_audit(output_dir, audit)
    if audit_path is not None:
        audit["audit_path"] = audit_path
    return combined, audit


def run_two_factor_anova_batch(
    data: str | Path | pd.DataFrame | dict[str, Any],
    *,
    metadata_csv: str | Path | pd.DataFrame,
    factor_a: str,
    factor_b: str,
    subject: str | None = None,
    covariates: Sequence[str] = (),
    feature_namespace: str,
    contrast_id: str,
    output_dir: str | Path | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Run two-factor ANOVA (OLS or balanced AnovaRM) across all features in a wide matrix."""
    return _run_batch(
        data,
        metadata_csv=metadata_csv,
        factor_a=factor_a,
        factor_b=factor_b,
        subject=subject,
        covariates=covariates,
        feature_namespace=feature_namespace,
        contrast_id=contrast_id,
        runner=run_two_factor_anova,
        runner_kwargs={},
        term_column="effect",
        output_dir=output_dir,
    )


def run_mixed_effects_batch(
    data: str | Path | pd.DataFrame | dict[str, Any],
    *,
    metadata_csv: str | Path | pd.DataFrame,
    factor_a: str,
    factor_b: str,
    subject: str,
    covariates: Sequence[str] = (),
    feature_namespace: str,
    contrast_id: str,
    reml: bool = True,
    output_dir: str | Path | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Run subject random-intercept MixedLM across all features in a wide matrix."""
    return _run_batch(
        data,
        metadata_csv=metadata_csv,
        factor_a=factor_a,
        factor_b=factor_b,
        subject=subject,
        covariates=covariates,
        feature_namespace=feature_namespace,
        contrast_id=contrast_id,
        runner=run_mixed_effects,
        runner_kwargs={"reml": reml},
        term_column="term",
        output_dir=output_dir,
    )


__all__ = ["run_mixed_effects_batch", "run_two_factor_anova_batch"]
