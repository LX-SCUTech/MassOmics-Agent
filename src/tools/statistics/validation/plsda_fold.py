"""PLS-DA fold validation adapter; the existing producer owns all fold logic."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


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

    import pandas as pd

    metadata = pd.read_csv(metadata_csv)
    declared_columns = {"Role", group_column}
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

    from src.tools.plsda_validation import run_fold_preprocessing_validation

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
    audit = {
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
        "status": audit["status"],
        "backend_identity": audit["backend_identity"],
        "design_audit": audit["declared_design"],
        "design_audit_path": str(audit_path),
    }


__all__ = ["run_plsda_fold_validation"]
