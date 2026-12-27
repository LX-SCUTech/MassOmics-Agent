"""Explicit, auditable preprocessing of coordinate-bearing linear feature tables."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.measurement_provenance import (
    ACQUISITION_FILE, PROVENANCE_DIR, EVENT_COLUMNS, EVENTS_FILE,
    load_feature_views, load_measurement_state, measurement_state_from_frame, write_measurement_provenance,
)
from src.table_contracts import normalize_feature_table, read_table, sample_name
from src.quantitative_matrix import SCHEMA_FILE
from src.metadata_roles import (
    resolve_metadata_roles as _resolve_metadata_roles, roles_for_columns as _roles_for_columns,
)
from src.tools.shared.artifact_resolve import resolve_feature_table_csv


def _choice(value, name, choices):
    if value not in choices:
        raise ValueError(f"{name} must be one of {choices}; got {value!r}")


def _number(value, name, low, high=None, *, strict_low=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value):
        raise ValueError(f"{name} must be finite numeric")
    if (value <= low if strict_low else value < low) or (high is not None and value > high):
        raise ValueError(f"{name} outside permitted range")


def retained_imputation_events(parents, features, samples, namespace):
    """Read verified events within the current matrix axes."""
    history = []
    for parent in parents:
        path = parent / PROVENANCE_DIR / EVENTS_FILE
        if not path.is_file():
            continue
        events = read_table(path, text_columns=EVENT_COLUMNS)
        if tuple(events.columns) != EVENT_COLUMNS:
            raise ValueError(f"填补事件字段不完整: {path}")
        if events.empty:
            continue
        if not events.feature_namespace.isin(["", namespace]).all():
            raise ValueError(f"填补事件的特征来源不一致: {path}")
        history.append(events.loc[events.feature_id.isin(features) & events.sample_id.isin(samples)])
    return pd.concat(history, ignore_index=True) if history else pd.DataFrame(columns=EVENT_COLUMNS)


def carry_imputation_events(parents, output, features, samples, namespace):
    """Keep earlier imputation events for retained identities, separate from local additions."""
    combined = retained_imputation_events(parents, features, samples, namespace)
    if combined.empty:
        return 0
    directory = output / PROVENANCE_DIR
    combined.to_csv(directory / EVENTS_FILE, index=False)
    audit_path = directory / "processing_audit.json"
    if audit_path.is_file():
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        audit.update(imputed_events=len(combined), imputation_events_path=str(directory / EVENTS_FILE))
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(combined)


def preprocess_feature_matrix_impl(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    intensity_scale: str = "unknown",
    missing_value_policy: str = "preserve_zero",
    missing_value_basis: str | None = None,
    presence_basis: str = "declared",
    min_presence: float | None = None,
    presence_scope: str = "all_samples",
    imputation_method: str = "none",
    min_fraction: float = 0.2,
    imputation_reference_scope: str | None = None,
    no_positive_policy: str = "error",
    normalization_method: str = "none",
    qc_rsd_max: float | None = None,
    min_intensity: float | None = None,
    role_column: str | None = None,
) -> dict:
    """Filter, optionally fill per-feature missing values, and normalize total area.

    Zero interpretation is local and declared, never extraction-state evidence.
    All filters are disabled unless selected. Presence uses biological samples;
    blanks are excluded and QC measurements retained. No log or scaling occurs.
    """
    parameters = dict(locals())
    if intensity_scale != "linear":
        raise ValueError("intensity_scale must explicitly be linear; unknown/log scales are unsupported")
    _choice(missing_value_policy, "missing_value_policy", ("preserve_zero", "zero_as_missing"))
    _choice(presence_basis, "presence_basis", ("declared", "detected"))
    _choice(presence_scope, "presence_scope", ("all_samples", "any_group"))
    _choice(imputation_method, "imputation_method", ("none", "min_fraction"))
    _choice(no_positive_policy, "no_positive_policy", ("error", "exclude"))
    _choice(normalization_method, "normalization_method", ("none", "total_area"))
    _number(min_fraction, "min_fraction", 0, 1, strict_low=True)
    if min_presence is not None:
        _number(min_presence, "min_presence", 0, 1)
    for name, value in (("qc_rsd_max", qc_rsd_max), ("min_intensity", min_intensity)):
        if value is not None:
            _number(value, name, 0)
    if imputation_reference_scope is not None:
        _choice(imputation_reference_scope, "imputation_reference_scope", ("biological_only", "all_nonblank"))
    if imputation_method == "min_fraction" and imputation_reference_scope is None:
        raise ValueError("min_fraction requires explicit imputation_reference_scope")
    if missing_value_policy == "zero_as_missing" and (
        not isinstance(missing_value_basis, str) or not missing_value_basis.strip()
    ):
        raise ValueError("zero_as_missing requires missing_value_basis evidence or explicit assumption")

    source = Path(resolve_feature_table_csv(input_dir)).resolve()
    parent = source.parent
    output = Path(output_dir).resolve()
    if output == parent or output in source.parents:
        raise ValueError("output_dir cannot overwrite the source directory or an ancestor")
    targets = ["feature_table.csv", "method_audit.json", "feature_decisions.csv",
               "imputation_events.csv", "normalization_denominators.csv", "_provenance"]
    provenance_target = output / PROVENANCE_DIR
    acquisition_source = parent / PROVENANCE_DIR / ACQUISITION_FILE
    acquisition_target = provenance_target / ACQUISITION_FILE
    # The executor carries acquisition evidence before calling the tool. It
    # is input provenance, not an earlier preprocessing result. Permit only
    # that exact upstream file; every other prior artifact remains protected.
    carried_acquisition_only = (
        provenance_target.is_dir()
        and {item.name for item in provenance_target.iterdir()} == {ACQUISITION_FILE}
        and acquisition_source.is_file() and acquisition_target.is_file()
        and acquisition_target.read_bytes() == acquisition_source.read_bytes()
    )
    if (any((output / name).exists() for name in targets if name != PROVENANCE_DIR)
            or (provenance_target.exists() and not carried_acquisition_only)):
        raise ValueError("output_dir already contains preprocessing artifacts; use a new directory")
    if (parent / SCHEMA_FILE).exists():
        raise ValueError("quantitative_matrix is unsupported; real coordinate-bearing feature_table required")
    upstream_audit = parent / "method_audit.json"
    normalization_history = []
    if upstream_audit.is_file():
        upstream = json.loads(upstream_audit.read_text(encoding="utf-8"))
        upstream_params = upstream.get("effective_parameters") or upstream.get("parameters") or {}
        normalization_history = list(upstream.get("normalization_history") or [])
        if upstream.get("normalization_method") == "total_area" or upstream_params.get("normalization_method") == "total_area":
            if "total_area" not in normalization_history:
                normalization_history.append("total_area")
    processing_path = parent / "_provenance" / "processing_audit.json"
    if processing_path.is_file():
        processing = json.loads(processing_path.read_text(encoding="utf-8"))
        for operation in processing.get("operations") or []:
            for method in operation.get("normalization_history") or []:
                if method not in normalization_history:
                    normalization_history.append(method)
            if operation.get("normalization_method") == "total_area" and "total_area" not in normalization_history:
                normalization_history.append("total_area")
    if normalization_method == "total_area" and "total_area" in normalization_history:
        raise ValueError("Repeated total_area normalization is not a single normalization step")

    frame, samples = normalize_feature_table(read_table(source))
    frame["feature_id"] = frame.feature_id.astype(str)
    frame = frame.set_index("feature_id", drop=False)
    coordinates = frame[["mz", "rt_med"]].to_numpy(dtype=float)
    if not np.isfinite(coordinates).all() or (coordinates[:, 0] <= 0).any() or (coordinates[:, 1] < 0).any():
        raise ValueError("Real finite mz > 0 and rt_med >= 0 coordinates required")
    if frame.empty:
        raise ValueError("Input feature table is empty")
    values = frame[samples].to_numpy(dtype=float)
    if np.isinf(values).any() or (values < 0).any():
        raise ValueError("Linear measurements cannot contain negative values or Inf")
    metadata_path = Path(metadata_csv).resolve() if metadata_csv else parent / "metadata.csv"
    if not metadata_path.is_file():
        raise ValueError("Explicit metadata sample roles required: supply metadata_csv or sibling metadata.csv")
    metadata = read_table(metadata_path)
    roles, sample_col, role_col = _resolve_metadata_roles(metadata, samples, role_column=role_column)
    role_by_col, unresolved = _roles_for_columns(samples, roles)
    if unresolved:
        raise ValueError(f"Explicit metadata roles missing or invalid for samples: {unresolved}")
    metadata = metadata.assign(**{sample_col: metadata[sample_col].map(sample_name)}).set_index(sample_col)
    biological = [s for s in samples if role_by_col[s] == "sample"]
    qc = [s for s in samples if role_by_col[s] == "qc"]
    blanks = [s for s in samples if role_by_col[s] == "blank"]
    retained_samples = [s for s in samples if s not in blanks]
    if not biological:
        raise ValueError("At least one explicitly biological sample is required")
    groups: dict[str, list[str]] = {}
    if min_presence is not None and presence_scope == "any_group":
        group_col = next((c for c in ("Group", "group") if c in metadata.columns), None)
        if group_col is None or metadata.loc[biological, group_col].isna().any():
            raise ValueError("any_group requires explicit biological Group metadata")
        for sample in biological:
            group = str(metadata.loc[sample, group_col]).strip()
            if not group:
                raise ValueError("Biological Group cannot be empty")
            groups.setdefault(group, []).append(sample)
    if qc_rsd_max is not None and len(qc) < 2:
        raise ValueError("qc_rsd_max requires at least two explicitly QC samples")

    all_ids = frame.feature_id.tolist()
    for view in load_feature_views(str(parent)):
        if set(all_ids).issubset(set(map(str, view.get("feature_ids") or []))):
            upstream_scale = str(view.get("intensity_scale") or "unknown").strip().casefold()
            if upstream_scale not in {"linear", "unknown", ""}:
                raise ValueError(f"Known non-linear upstream intensity_scale {upstream_scale!r} contradicts linear declaration")
    states, state_meta = load_measurement_state(str(parent), all_ids, samples)
    if state_meta["status"] == "absent":
        states = measurement_state_from_frame(frame.reset_index(drop=True), samples)
        invalid = set(states.attrs.get("unmapped_state_tokens", [])) - {"unknown"}
        if invalid:
            raise ValueError(f"Invalid measurement state tokens: {sorted(invalid)}")
    if min_presence is not None and presence_basis == "detected" and states[biological].eq("unknown").any().any():
        raise ValueError("detected presence filtering requires known biological measurement state; unknown is not detected")
    frame = frame.drop(columns=blanks)
    samples = retained_samples
    original = frame.copy()
    if missing_value_policy == "zero_as_missing":
        frame[samples] = frame[samples].mask(frame[samples].eq(0))
    stages = []
    reasons: dict[str, list[str]] = {feature: [] for feature in all_ids}
    metrics: dict[str, dict] = {}

    def record(name, before, scope, **details):
        stages.append({"step": name, "input_feature_ids": before, "output_feature_ids": frame.feature_id.tolist(),
                       "input_count": len(before), "output_count": len(frame), "sample_ids": list(scope), **details})

    def exclude(mask, reason):
        nonlocal frame
        for feature in frame.index[mask]:
            reasons[feature].append(reason)
        frame = frame.loc[~mask].copy()
        if frame.empty:
            raise ValueError(f"Empty output after {reason}; excluded feature IDs: {all_ids}")

    record("input_and_roles", all_ids, samples, excluded_blank_sample_ids=blanks,
           biological_sample_ids=biological, qc_sample_ids=qc)
    record("missing_value_interpretation", all_ids, samples, policy=missing_value_policy, basis=missing_value_basis)
    before = frame.feature_id.tolist()
    if min_presence is not None:
        indicator = frame[biological].notna()
        if presence_basis == "detected":
            indicator &= states.loc[frame.index, biological].eq("detected")
        ratios = pd.DataFrame({g: indicator[cols].mean(axis=1) for g, cols in groups.items()}) if groups else indicator.mean(axis=1).to_frame("all_samples")
        score = ratios.max(axis=1)
        for feature in frame.index:
            metrics.setdefault(feature, {})["presence_ratios"] = ratios.loc[feature].to_dict()
        exclude(score < min_presence, "below_min_presence")
    record("presence_filter", before, biological, presence_basis=presence_basis, groups=groups)
    before = frame.feature_id.tolist()
    if qc_rsd_max is not None:
        mean = frame[qc].mean(axis=1)
        rsd = frame[qc].std(axis=1, ddof=1) / mean
        enough = frame[qc].notna().sum(axis=1) >= 2
        for feature, rsd_value in rsd.items():
            metrics.setdefault(feature, {})["qc_rsd"] = float(rsd_value) if np.isfinite(rsd_value) else None
        exclude(~enough | ~np.isfinite(rsd) | (rsd > qc_rsd_max), "qc_rsd_excluded")
    record("qc_filter", before, qc, calculation="sample_std(ddof=1)/mean; computational nonmissing; finite zero retained under preserve_zero; <2 observations or zero mean excluded")
    before = frame.feature_id.tolist()
    if min_intensity is not None:
        mean = frame[biological].mean(axis=1)
        for feature, mean_value in mean.items():
            metrics.setdefault(feature, {})["mean_intensity"] = float(mean_value) if np.isfinite(mean_value) else None
        exclude(mean.isna() | (mean < min_intensity), "below_min_intensity")
    record("intensity_filter", before, biological, calculation="biological arithmetic mean of computational nonmissing; no observations excluded")
    before = frame.feature_id.tolist()
    reference = biological if imputation_reference_scope == "biological_only" else samples
    events = []
    imputed_mask = pd.DataFrame(False, index=frame.index, columns=samples)
    if imputation_method == "min_fraction":
        minima = frame[reference].where(frame[reference] > 0).min(axis=1)
        no_positive = minima.isna()
        if no_positive.any() and no_positive_policy == "error":
            raise ValueError(f"No positive prefill reference values for feature IDs: {minima.index[no_positive].tolist()}")
        if no_positive.any():
            exclude(no_positive, "no_positive_reference")
        for feature in frame.index:
            replacement = float(minima[feature] * min_fraction)
            if not np.isfinite(replacement) or replacement <= 0:
                raise ValueError(f"Invalid or underflowed imputation replacement for feature {feature}")
            for sample in samples:
                if pd.isna(frame.at[feature, sample]):
                    original_value = original.at[feature, sample]
                    events.append({"feature_id": feature, "sample_id": sample,
                                   "original_value": float(original_value) if pd.notna(original_value) else None,
                                   "replacement_value": replacement, "reference_min_positive": float(minima[feature]),
                                   "method": "min_fraction", "original_state": states.at[feature, sample]})
                    frame.at[feature, sample] = replacement
                    imputed_mask.at[feature, sample] = True
        imputed_mask = imputed_mask.loc[frame.index]
    record("imputation", before, reference if imputation_method != "none" else [], event_count=len(events))
    before = frame.feature_id.tolist()
    denominators = []
    if normalization_method == "total_area":
        if not np.isfinite(frame[samples].to_numpy(dtype=float)).all():
            raise ValueError("total_area requires all retained measurements finite; declare imputation for missing values")
        sums = frame[samples].sum(axis=0)
        if not np.isfinite(sums.to_numpy()).all() or (sums <= 0).any():
            raise ValueError(f"total_area denominator must be finite and > 0: {sums.to_dict()}")
        for sample in samples:
            denominators.append({"sample_id": sample, "denominator": float(sums[sample]),
                                 "feature_count": len(frame), "feature_ids": json.dumps(before)})
        normalized = frame[samples].div(sums, axis=1)
        if ((frame[samples] > 0) & normalized.eq(0)).any().any():
            raise ValueError("total_area underflow: 归一化将正测值变为零")
        frame[samples] = normalized
    record("normalization", before, samples, method=normalization_method, denominator_feature_ids=before)
    record("output", before, samples)

    audit = {"schema_version": 1, "tool": "preprocess_feature_matrix", "primary_artifact": "feature_table.csv", "effective_parameters": parameters,
             "source_path": str(source), "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
             "metadata_path": str(metadata_path), "metadata_sha256": hashlib.sha256(metadata_path.read_bytes()).hexdigest(),
             "input_feature_ids": all_ids, "output_feature_ids": frame.feature_id.tolist(),
             "sample_ids": samples, "sample_roles": role_by_col, "steps": stages,
             "state_source": state_meta, "quantity": "relative_peak_area" if normalization_method == "total_area" else "intensity",
             "intensity_scale": "linear", "normalization_method": normalization_method,
             "normalization_history": normalization_history + (["total_area"] if normalization_method == "total_area" else []),
             "unknowns": ["Finite values and declared missingness do not prove extraction detection.",
                          "Coordinate collisions are retained records, not inferred independent peaks."],
             "coordinate_collision_feature_ids": frame.loc[frame.duplicated(["mz", "rt_med"], keep=False), "feature_id"].tolist()}
    output.mkdir(parents=True, exist_ok=True)
    feature_path = output / "feature_table.csv"
    frame.to_csv(feature_path, index=False)
    pd.DataFrame([{"feature_id": feature, "retained": feature in frame.index,
                   "exclusion_reasons": json.dumps(reasons[feature]),
                   "metrics": json.dumps(metrics.get(feature, {}), allow_nan=False)} for feature in all_ids]).to_csv(output / "feature_decisions.csv", index=False)
    pd.DataFrame(events, columns=["feature_id", "sample_id", "original_value", "replacement_value",
                                 "reference_min_positive", "method", "original_state"]).to_csv(output / "imputation_events.csv", index=False)
    pd.DataFrame(denominators, columns=["sample_id", "denominator", "feature_count", "feature_ids"]).to_csv(output / "normalization_denominators.csv", index=False)
    pre = output / "_provenance"
    pre.mkdir(exist_ok=True)
    original.to_csv(pre / "source_measurement_matrix.csv", index=False)
    provenance = write_measurement_provenance(
        frame.reset_index(drop=True), samples, str(output), source_path=str(feature_path), parent_dir=str(parent),
        states=states.loc[frame.index, samples], kind="statistics_input", imputed_mask=imputed_mask.loc[frame.index],
        operations={"method": "preprocess_feature_matrix", "normalization_method": normalization_method,
                    "normalization_history": audit["normalization_history"],
                    "intensity_scale": "linear", "quantity": audit["quantity"], "effective_parameters": parameters})
    audit["new_imputed_events"] = len(events)
    audit["cumulative_imputed_events"] = carry_imputation_events(
        (parent, output), output, frame.index, samples, provenance["view"]["feature_namespace"]
    )
    (output / "method_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    outputs = {name.removesuffix(".csv").removesuffix(".json"): str(output / name) for name in targets if name != "_provenance"}
    outputs.update({k: v for k, v in provenance.items() if isinstance(v, str)})
    return {"status": "success", "output_dir": str(output), "feature_table": str(feature_path),
            "primary_artifact": "feature_table.csv",
            "outputs": outputs, "n_features": len(frame), "n_samples": len(samples),
            "feature_views": [provenance["view"]]}
