"""Explicit single internal-standard ratios for declared linear quantitative matrices."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.measurement_provenance import write_measurement_provenance
from src.quantitative_matrix import (SCHEMA_FILE, MatrixContractError,
                                    canonical_matrix_schema, resolve_quantitative_matrix)


def normalize_quantitative_matrix_impl(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    matrix_schema: dict | str | None = None,
    method: str = "internal_standard_ratio",
    internal_standard_id: str | None = None,
) -> dict:
    """Divide each measurement by one explicitly declared internal standard.

    This operation does not calibrate concentrations, impute values, identify
    compounds, or estimate CCMN. The ordinary matrix reader never applies it.
    """
    if method != "internal_standard_ratio":
        raise MatrixContractError("method 只支持 internal_standard_ratio", "unsupported_capability")
    matrix, samples, details = resolve_quantitative_matrix(input_dir, matrix_schema, metadata_csv)
    standards = details["internal_standard_ids"]
    if internal_standard_id is None:
        if len(standards) != 1:
            raise MatrixContractError("需要唯一声明的内标，或显式 internal_standard_id", "mapping_required")
        effective_standard = standards[0]
    else:
        effective_standard = str(internal_standard_id)
        if effective_standard not in standards:
            raise MatrixContractError("internal_standard_id 必须对应真实 internal_standard 角色", "mapping_required")
    quantity = str(details["quantity"]).strip().casefold()
    scale = str(details["intensity_scale"]).strip().casefold()
    if quantity not in {"peak_area", "area", "peak_height", "intensity"} or scale not in {
        "linear", "linear peak area", "linear peak height", "linear intensity"
    }:
        raise MatrixContractError("内标比值需要明确未归一化的 linear peak_area/peak_height/intensity；未知、对数、浓度或比值尺度不支持", "unsupported_capability")
    numerator = matrix[samples].to_numpy(dtype=float)
    standard_matrix = details["internal_standard_matrix"]
    denominator = standard_matrix.loc[standard_matrix.feature_id == effective_standard, samples].to_numpy(dtype=float)[0]
    if not np.isfinite(numerator).all() or (numerator < 0).any():
        raise MatrixContractError("measurement 必须全部 finite 且非负；不隐式插补")
    if not np.isfinite(denominator).all() or (denominator <= 0).any():
        raise MatrixContractError("所有保留样本的内标必须 finite 且严格大于零；不隐式插补")
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        ratios = numerator / denominator[np.newaxis, :]
    if not np.isfinite(ratios).all():
        raise MatrixContractError("内标比值溢出，拒绝非有限结果")
    output = Path(output_dir).resolve()
    source = Path(details["source_path"])
    if output == source.parent.resolve() or output in source.parents:
        raise MatrixContractError("output_dir 不能覆盖源矩阵所在目录或其父目录")
    # Validate everything before materializing outputs; never overwrite a prior run.
    targets = [output / "feature_table.csv", output / SCHEMA_FILE, output / "method_audit.json",
               output / "_provenance"]
    if any(path.exists() for path in targets):
        raise MatrixContractError("output_dir 已含归一化产物；请提供新的工具输出目录")
    result = matrix.copy()
    result[samples] = ratios
    output.mkdir(parents=True, exist_ok=True)
    provenance_dir = output / "_provenance"
    provenance_dir.mkdir(exist_ok=True)
    feature_path = output / "feature_table.csv"
    result.to_csv(feature_path, index=False)
    schema = canonical_matrix_schema(result, samples)
    schema["provenance"] = {"quantity": "signal_ratio", "intensity_scale": "linear",
                            "units": {"intensity": "dimensionless"},
                            "feature_entity": details["feature_entity"]}
    (output / SCHEMA_FILE).write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
    source_bytes = source.read_bytes()
    (provenance_dir / "source_matrix.csv").write_bytes(source_bytes)
    matrix.to_csv(provenance_dir / "source_measurement_matrix.csv", index=False)
    standard_matrix.to_csv(provenance_dir / "source_internal_standard_matrix.csv", index=False)
    pd.DataFrame({"sample_id": samples, "internal_standard_id": effective_standard,
                  "value": denominator}).to_csv(provenance_dir / "internal_standard_denominator.csv", index=False)
    for label in ("sample_metadata", "feature_metadata"):
        frame = details[label]
        if len(frame.columns):
            frame.to_csv(provenance_dir / f"source_{label}.csv", index=False)
    audit = {
        "schema_version": 1, "method": method,
        "requested_internal_standard_id": internal_standard_id,
        "effective_internal_standard_id": effective_standard,
        "source_path": str(source), "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
        "source_matrix_schema": details["matrix_schema"],
        "source_quantity": details["quantity"], "source_intensity_scale": details["intensity_scale"],
        "formula": "output[feature,sample] = source_signal[feature,sample] / source_signal[internal_standard_id,sample]",
        "quantity": "signal_ratio", "intensity_scale": "linear",
        "units": {"intensity": "dimensionless"},
        "feature_namespace": details["feature_namespace"],
        "measurement_feature_ids": list(result.feature_id), "sample_ids": samples,
        "excluded_internal_standard_ids": standards,
        "imputation": "none", "absolute_concentration": False,
        "note": "Single-standard ratios only; not CCMN or calibration. Detection/identification status is not inferred.",
    }
    audit_path = output / "method_audit.json"
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    provenance = write_measurement_provenance(
        result, samples, str(output), source_path=str(feature_path), parent_dir=str(source.parent),
        kind="statistics_input", namespace=details["feature_namespace"], operations=audit,
        extra={"feature_entity": details["feature_entity"], "units": {"intensity": "dimensionless"}})
    outputs = {"feature_table": str(feature_path), "matrix_schema": str(output / SCHEMA_FILE),
               "method_audit": str(audit_path), **{key: value for key, value in provenance.items()
                                                  if isinstance(value, str)}}
    return {"status": "success", "output_dir": str(output), "feature_table": str(feature_path),
            "method": method, "internal_standard_id": effective_standard,
            "n_features": len(result), "n_samples": len(samples), "outputs": outputs}
