"""PLS-DA fold validation adapter; the existing producer owns all fold logic."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


EXISTING_IMPLEMENTATION = "src.tools.statistics.validation._fold_validation.run_fold_preprocessing_validation"
FORWARDED_PARAMETERS = (
    "transform_method", "scale_method", "pred_components", "component_selection",
    "max_components", "cv_folds", "inner_folds", "seed", "n_permutations",
    "vip_threshold", "vip_strict", "preprocessing_config",
    "preprocessor_applies_transform", "preprocessor_applies_scale",
)


def run_plsda_fold_validation(
    output_dir: str,
    *,
    metadata_csv: str,
    input_dir: str | None = None,
    preprocessing_input_dir: str | None = None,
    subject_column: str | None = None,
    time_column: str | None = None,
    group_column: str = "Group",
    subject_permutation_exchangeable: bool = False,
    **parameters: Any,
) -> dict[str, Any]:
    """Run the established nested validation with an explicit design audit.

    ``time_column`` is recorded as sample-design metadata; it does not change
    the existing PLS-DA model. Repeated samples are kept together by the
    producer when ``subject_column`` is declared. The producer remains the
    source of truth for fold fitting, subject splitting, permutations, and
    R/ropls execution.
    """
    if not os.path.isfile(metadata_csv):
        raise FileNotFoundError(f"metadata_csv does not exist: {metadata_csv}")
    if group_column != "Group":
        raise ValueError(
            "the existing fold-validation producer requires metadata column 'Group'; "
            "custom group columns are not supported"
        )

    from src.table_contracts import read_table, sample_name
    from src.metadata_roles import resolve_metadata_roles

    metadata = read_table(metadata_csv)
    roles, sample_column, _ = resolve_metadata_roles(metadata, [])
    if roles is None:
        raise ValueError("metadata is missing declared design columns: Role")
    metadata["Role"] = metadata[sample_column].map(lambda value: roles[sample_name(value)])
    declared_columns = {group_column}
    if subject_column is not None:
        declared_columns.add(subject_column)
    if time_column is not None:
        declared_columns.add(time_column)
    missing_columns = sorted(declared_columns - set(metadata.columns))
    if missing_columns:
        raise ValueError(f"metadata is missing declared design columns: {missing_columns}")
    if time_column is not None and subject_column is None:
        raise ValueError("time_column requires subject_column so repeated samples remain grouped")
    if subject_column is not None:
        subject_values = metadata.loc[metadata["Role"].astype(str) == "sample", subject_column]
        if subject_values.isna().any() or subject_values.astype(str).str.strip().eq("").any():
            raise ValueError("subject_column must be present for every biological sample")
    if time_column is not None:
        time_values = metadata.loc[metadata["Role"].astype(str) == "sample", time_column]
        if time_values.isna().any() or time_values.astype(str).str.strip().eq("").any():
            raise ValueError("time_column must be present for every biological sample")

    output = Path(output_dir)
    if not output.is_dir():
        raise FileNotFoundError(
            f"output_dir must be an allocated existing run directory: {output_dir}"
        )
    if (output / "plsda_validation_module_audit.json").exists():
        raise FileExistsError("validation module audit already exists; use a fresh run directory")

    from src.tools.statistics.validation._fold_validation import run_fold_preprocessing_validation

    result = run_fold_preprocessing_validation(
        output_dir,
        input_dir=input_dir,
        metadata_csv=metadata_csv,
        preprocessing_input_dir=preprocessing_input_dir,
        subject_column=subject_column,
        subject_permutation_exchangeable=subject_permutation_exchangeable,
        **parameters,
    )
    available = bool(result.get("available"))
    reasons = []
    if not available:
        for failure in result.get("failures", []):
            reason = failure.get("reason") or failure.get("error")
            if reason:
                reasons.append(f"{failure.get('stage', 'fold validation')}: {reason}")
        if not reasons:
            reasons.append("未完成全部外层验证，无法估计 Q2")
    requested = result.get("n_permutations_requested", 0)
    valid = result.get("n_permutations_valid", 0)
    if valid < requested:
        reasons.append(f"有效置换不足（{valid}/{requested}），无法计算置换 P 值")
    explanation = {"reason": "；".join(dict.fromkeys(reasons))} if reasons else {}
    audit = {
        **explanation,
        "validation_scope": "fold_preprocessing",
        "status": "available" if available else "unavailable",
        "method_identity": "PLS-DA fold preprocessing validation",
        "backend_identity": "R/ropls",
        "backend_execution_evidence": "plsda_fold_validation_audit.txt",
        "declared_design": {
            "subject_column": subject_column,
            "time_column": time_column,
            "group_column": group_column,
            "split_unit": "subject" if subject_column is not None else "sample",
            "subject_permutation_exchangeable": bool(subject_permutation_exchangeable),
        },
        "producer_audit": "plsda_fold_validation_audit.json",
        "producer_summary": {
            key: result.get(key)
            for key in (
                "available",
                "split_unit",
                "subject_permutation_eligibility",
                "n_permutations_requested",
                "n_permutations_valid",
            )
        },
    }
    audit_path = output / "plsda_validation_module_audit.json"
    with audit_path.open("x", encoding="utf-8") as handle:
        json.dump(audit, handle, ensure_ascii=False, indent=2, default=str, allow_nan=False)
        handle.write("\n")
    return {
        **result,
        **explanation,
        "status": audit["status"],
        "backend_identity": audit["backend_identity"],
        "design_audit": audit["declared_design"],
        "design_audit_path": str(audit_path),
    }


__all__ = ["run_plsda_fold_validation"]
