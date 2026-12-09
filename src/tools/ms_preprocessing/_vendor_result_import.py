"""Strict conversion of vendor-exported feature tables to MOA's matrix format.

These adapters import files created by vendor software; they do not run that
software or claim that the exported data were processed by MOA.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.table_contracts import read_table


_REQUIRED_COLUMNS = {"feature_id", "mz", "rt_med"}


def import_vendor_feature_table(
    *,
    source_tool: str,
    input_file: str,
    output_dir: str,
    feature_id_column: str,
    mz_column: str,
    rt_column: str,
    sample_columns: dict[str, str],
    rt_unit: str,
) -> dict:
    """Convert a manually exported vendor table using explicit column choices.

    Retention-time units are mandatory because vendor exports differ. The caller
    maps each output sample name to exactly one source column; no columns or units
    are guessed. Only the requested identifiers, coordinates and intensities are
    written to MOA's feature matrix.
    """
    source = Path(input_file).expanduser().resolve()
    target_dir = Path(output_dir).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Vendor result table does not exist: {source}")
    if not target_dir.is_dir():
        raise FileNotFoundError(f"Output directory must already exist: {target_dir}")
    if rt_unit not in {"seconds", "minutes"}:
        raise ValueError("rt_unit must be explicitly set to 'seconds' or 'minutes'")
    if not isinstance(sample_columns, dict) or not sample_columns:
        raise ValueError("sample_columns must map output sample names to source columns")
    output_samples = list(sample_columns)
    input_samples = list(sample_columns.values())
    if any(not isinstance(name, str) or not name.strip() for name in output_samples + input_samples):
        raise ValueError("sample and source column names must be non-empty strings")
    if len(set(output_samples)) != len(output_samples) or len(set(input_samples)) != len(input_samples):
        raise ValueError("sample names and source sample columns must be unique")
    reserved = _REQUIRED_COLUMNS.intersection(output_samples)
    if reserved:
        raise ValueError(f"sample names cannot overwrite required columns: {sorted(reserved)}")

    suffix = source.suffix.casefold()
    if suffix in {".csv", ".tsv", ".txt"}:
        frame = read_table(source)
    elif suffix in {".xlsx", ".xls"}:
        frame = pd.read_excel(source)
    else:
        raise ValueError("Supported vendor exports are CSV, TSV, TXT, XLSX, and XLS")
    mapping = {
        "feature_id": feature_id_column,
        "mz": mz_column,
        "rt_med": rt_column,
        **sample_columns,
    }
    missing = [column for column in mapping.values() if column not in frame.columns]
    if missing:
        raise ValueError(f"Mapped source columns were not found: {missing}")
    if len(set(mapping.values())) != len(mapping):
        raise ValueError("Each output field must map to a distinct source column")

    result = pd.DataFrame({
        "feature_id": frame[feature_id_column].astype("string").str.strip(),
        "mz": pd.to_numeric(frame[mz_column], errors="coerce"),
        "rt_med": pd.to_numeric(frame[rt_column], errors="coerce"),
    })
    if result["feature_id"].isna().any() or result["feature_id"].eq("").any():
        raise ValueError("Feature identifiers must be present")
    if result["feature_id"].duplicated().any():
        raise ValueError("Feature identifiers must be unique; align or resolve duplicates first")
    for output_name, input_name in sample_columns.items():
        source_values = frame[input_name]
        numeric = pd.to_numeric(source_values, errors="coerce")
        nonempty = source_values.notna() & source_values.astype(str).str.strip().ne("")
        if (numeric.isna() & nonempty).any():
            raise ValueError(f"Sample intensity column {input_name!r} contains non-numeric values")
        if numeric.dropna().lt(0).any():
            raise ValueError(f"Sample intensity column {input_name!r} contains negative values")
        result[output_name] = numeric

    coordinates = result[["mz", "rt_med"]].to_numpy(dtype=float)
    if not np.isfinite(coordinates).all():
        raise ValueError("m/z and retention-time coordinates must be numeric and present")
    if not (coordinates[:, 0] > 0).all() or not (coordinates[:, 1] >= 0).all():
        raise ValueError("m/z must be positive and retention time must be non-negative")
    for output_name in output_samples:
        values = result[output_name].dropna().to_numpy(dtype=float)
        if not np.isfinite(values).all():
            raise ValueError(f"Sample intensity column {output_name!r} contains non-finite values")
    if rt_unit == "minutes":
        result["rt_med"] *= 60.0

    feature_path = target_dir / "feature_table.csv"
    manifest_path = target_dir / "feature_table.import.json"
    if feature_path.exists() or manifest_path.exists():
        raise FileExistsError(f"Refusing to overwrite an existing import result in {target_dir}")
    result.to_csv(feature_path, index=False)
    manifest = {
        "schema_version": 1,
        "import_type": "vendor_result_table",
        "source_tool": source_tool,
        "source_file": str(source),
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "retention_time_input_unit": rt_unit,
        "retention_time_output_unit": "seconds",
        "column_mapping": mapping,
        "feature_count": len(result),
        "sample_names": output_samples,
        "execution_claim": "imported_existing_vendor_export; vendor software was not run by this adapter",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"status": "imported", "feature_table": str(feature_path), "manifest": str(manifest_path),
            "feature_count": len(result), "sample_names": output_samples}
