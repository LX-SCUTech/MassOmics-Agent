"""Shared conditional scientific capabilities; signatures/defaults stay in MCP registry.

This module is deliberately data-only/pure: planning, preflight and runtime use
one rule set without importing R, pandas or model implementations.
"""
from __future__ import annotations

from copy import deepcopy
import json
import re


def feature_presence_facts(parameters=None, data_profile=None) -> dict:
    """Expose exact finite-sample >= filtering, without selecting a threshold."""
    import math

    p = parameters or {}
    threshold = p.get('min_presence')
    result = {'operator': '>=', 'threshold': threshold,
              'scope': p.get('presence_scope', 'all_samples'),
              'indicator': 'nonmissing after the declared missing-value policy; detected basis additionally requires detected state',
              'minimum_present': {}}
    fact = (data_profile or {}).get('replicates') or {}
    counts = fact.get('value') if fact.get('status') == 'observed' else None
    if (isinstance(threshold, bool) or not isinstance(threshold, (int, float))
            or not math.isfinite(threshold) or not 0 <= threshold <= 1
            or not isinstance(counts, dict) or not counts
            or any(isinstance(n, bool) or not isinstance(n, int) or n <= 0 for n in counts.values())):
        return result
    scopes = counts if result['scope'] in {'any_group', 'all_groups'} else {'all_samples': sum(counts.values())}
    for group, n in scopes.items():
        required = min(n, math.ceil(threshold * n))
        while required > 0 and (required - 1) / n >= threshold:
            required -= 1
        while required < n and required / n < threshold:
            required += 1
        if p.get('presence_rule') == 'count_gt_ceil_fraction':
            required = math.ceil(threshold * n) + 1
            result['operator'] = '> ceil(fraction*n)'
        result['minimum_present'][str(group)] = {'total': n, 'required': required,
            'preceding_ratio': (required - 1) / n if required else None,
            'preceding_passes': False if required else None}
    return result

_MATRIX_NORMALIZATION = {
    "input_types": ["quantitative_matrix"],
    "methods": ["internal_standard_ratio"],
    "output_type": "quantitative_matrix",
    "requirements": ["explicit matrix_schema or quantitative_matrix.schema.json",
                     "original mapped internal_standard features remain in input",
                     "verified linear intensity scale", "finite positive standard values"],
    "internal_standard_selection": "one mapped standard resolves uniquely; multiple require internal_standard_id",
    "notes": ["No imputation, CCMN, statistical fit or group changes",
              "Output has its own canonical schema and signal_ratio/linear provenance; downstream uses output sidecar, not source schema",
              "Scientific operation is selected and reviewed by A; SIMCA does not perform it"],
}

_SIMCA = {
    "input_types": ["feature_table", "quantitative_matrix"],
    "model_types": ["auto", "plsda", "oplsda"],
    "comparison_groups": "Optional two original biological Group labels for one OPLS fit; excludes other biological groups and BK/QC, without merging or renaming",
    "transform_methods": ["log2p1", "log10", "none"],
    "scale_methods": ["autoscale", "pareto", "center", "none"],
    "ortho_selection": ["fixed", "ropls_auto"],
    "univariate_backends": ["scipy", "r_stats"],
    "opls_cross_validation": "cv_folds is passed unchanged to ropls crossvalI; integer >=2 and less than the pair's biological sample count; no automatic lowering or substitution",
    "test_methods": ["legacy", "welch_t", "mannwhitney_u", "one_way_anova"],
    "effect_size_methods": ["legacy", "log2_mean_ratio", "log2_median_ratio"],
    "plsda": {"ortho_components": [None, 0]},
    "oplsda": {"biological_groups": 2, "pred_components": 1,
               "component_selection": "fixed", "max_components": None,
               "validation_scope": "fixed_matrix", "group_mapping": None},
    "quantitative_matrix": {"validation_scope": "fixed_matrix",
                             "mapping": "explicit matrix_schema or quantitative_matrix.schema.json"},
    "auto_resolution": "ortho_components=0 resolves to plsda; otherwise >2 effective biological groups resolves to plsda, exactly 2 to oplsda; unknown groups remain unresolved",
    "notes": ["PCA pca_sample_scope=sample_qc includes biological samples AND QC; sample includes biological samples only. Neither option is QC-only. Supervised models always exclude QC/blank controls",
              "matrix_schema only maps axes/column roles and excludes internal_standard features; it does NOT perform internal_standard normalization",
              "SIMCA does NOT perform KNN imputation or silently clean missing/nonfinite values; matrix validity and necessary preprocessing must be established separately",
              "Centered one-hot response rank is not the upper bound of PLS X predictive latent components; capacity depends on observed X rank and training samples, not category count minus one",
              "SIMCA is a supervised statistical adapter with PCA outputs, NOT a PCA-only or preprocessing-only tool; outputs are not a normalized input matrix for a subsequent fit",
              "An OPLS invocation produces OPLS results, NOT simultaneous PLS-DA results; distinct supported model invocations are needed when both are scientifically required",
              "PLS-DA requires ortho_components=None or 0 and supports fixed/cv prediction capacity selection; OPLS requires one predictive component and fixed_matrix/fixed capacity only; quantitative_matrix further restricts either model to fixed_matrix validation",
              "use_fc_threshold=None preserves legacy defaults, not False; binary quantitative_matrix with enabled FC requires explicit log2_mean_ratio or log2_median_ratio and verified linear ratio-scale values",
              "An unsupported scientific combination is not permission to drop FC, replace a model, merge groups, or change a transform without scientific justification and review",
              "log10 requires strictly positive input; log2p1 requires values in its valid domain; requested dimensions must respect actual sample/rank capacity",
              "FC needs a valid two-group effect; log2 ratio methods need a proven linear ratio-scale source; median ratios reject nonpositive observations without pseudocounts",
              "OPLS is a true ropls fit, never an alias for PLS", 
              "Runtime dependency availability and matrix validity are checked separately"],
}


# ---------------------------------------------------------------------------
# MZmine conditional capability (shared by planning, preflight and the tool)
# ---------------------------------------------------------------------------
# legacy GridMass + RANSAC 全流程专属参数；official（ADAP + MinimumSearch）不消费它们。
# 这些数值默认与注册签名一致，是“是否被显式改过”的判据，不是另一套 official 默认。
MZMINE_LEGACY_ONLY_PARAMETER_DEFAULTS = {
    "min_height": 1000.0,
    "mz_tolerance": 0.1,  # GridMass "M/Z Tolerance" 为绝对 m/z，非 ppm
    "min_peak_width": 0.05,
    "max_peak_width": 2.0,
    "smoothing_time": 0.0,
    "smoothing_mz": 0.0,
    "false_positive_ratio": 0.5,
    "ignore_times": None,
    "rt_tolerance": 0.2,
    "mz_tol_align": 0.01,
    "wavelet_scale_level": 30,
    "wavelet_window_pct": 50.0,
}

_MZMINE_WORKFLOWS = {
    "legacy": {
        "peak_detection": "GridMass 2D feature detection on MS1 only",
        "alignment": "RANSAC retention-time alignment (>=2 input files) then Join aligner",
        "gap_filling": "PeakFinder when gap_filling=True",
        "export": "CSVExportModularModule feature table; no MS2/MGF export",
    },
    "official": {
        "peak_detection": "ADAP Chromatogram Builder (MS1) then MinimumSearch feature resolver",
        "alignment": "Join aligner",
        "gap_filling": "PeakFinder when gap_filling=True",
        "export": "CSVExportModularModule feature table; optional GNPS FBMN MGF + paired CSV",
    },
}

# 仅声明 official 分支真实消费的参数名、语义与单位；数值默认和基础类型以 MCP 注册表为准。
_MZMINE_OFFICIAL_PARAMETERS = {
    "mass_detector": {"meaning": "mass detection algorithm: auto resolves profile input to Exact mass and centroided input to Centroid",
                      "unit": None},
    "ms1_noise_level": {"meaning": "MS1 mass detection noise level", "unit": "intensity"},
    "ms2_noise_level": {"meaning": "MS2 mass detection noise level", "unit": "intensity"},
    "min_consecutive_scans": {"meaning": "ADAP minimum consecutive scans above threshold", "unit": "scans"},
    "min_intensity_consecutive": {"meaning": "ADAP minimum intensity for consecutive scans", "unit": "intensity"},
    "min_absolute_height": {"meaning": "ADAP minimum absolute chromatogram height", "unit": "intensity"},
    "mz_tolerance_scan_to_scan": {"meaning": "ADAP scan-to-scan m/z accuracy, absolute part", "unit": "Da"},
    "mz_tolerance_scan_to_scan_ppm": {"meaning": "ADAP scan-to-scan m/z accuracy, relative part", "unit": "ppm"},
    "chromatographic_threshold": {"meaning": "MinimumSearch chromatographic threshold as a fraction of the chromatogram", "unit": "fraction 0-1"},
    "min_search_range_rt": {"meaning": "MinimumSearch minimum RT/mobility search range", "unit": "minutes"},
    "min_relative_height": {"meaning": "MinimumSearch minimum relative height", "unit": "fraction 0-1"},
    "min_feature_height": {"meaning": "MinimumSearch minimum absolute feature height", "unit": "intensity"},
    "min_ratio_peak_top_edge": {"meaning": "MinimumSearch minimum peak top/edge intensity ratio", "unit": "ratio"},
    "min_scans_per_peak": {"meaning": "MinimumSearch minimum data points per peak", "unit": "scans"},
    "peak_duration_min": {"meaning": "MinimumSearch peak duration lower bound", "unit": "minutes"},
    "peak_duration_max": {"meaning": "MinimumSearch peak duration upper bound", "unit": "minutes"},
    "rt_start": {"meaning": "Scan-filter retention-time lower bound applied to MS1 detection and ADAP; requires rt_end", "unit": "minutes"},
    "rt_end": {"meaning": "Scan-filter retention-time upper bound applied to MS1 detection and ADAP; requires rt_start", "unit": "minutes"},
    "isotope_mz_tol": {"meaning": "IsotopeFinder m/z tolerance, absolute part", "unit": "Da"},
    "isotope_mz_ppm_tol": {"meaning": "IsotopeFinder m/z tolerance, relative part", "unit": "ppm"},
    "isotope_rt_tol": {"meaning": "IsotopeGrouper RT tolerance; falls back to group_rt_tol when omitted", "unit": "minutes"},
    "isotope_max_charge": {"meaning": "IsotopeFinder/IsotopeGrouper maximum charge", "unit": "charge"},
    "isotope_monotonic_shape": {"meaning": "IsotopeGrouper monotonic shape requirement", "unit": None},
    "require_same_charge": {"meaning": "Join aligner requires the same charge state", "unit": None},
    "group_mz_tol": {"meaning": "Join aligner m/z tolerance, absolute part (also IsotopeGrouper intra-sample)", "unit": "Da"},
    "group_mz_ppm_tol": {"meaning": "Join aligner m/z tolerance, relative part (also IsotopeGrouper intra-sample)", "unit": "ppm"},
    "group_rt_tol": {"meaning": "Join aligner retention-time tolerance", "unit": "minutes"},
    "weight_mz": {"meaning": "Join aligner m/z weight in the match score", "unit": None},
    "weight_rt": {"meaning": "Join aligner RT weight in the match score", "unit": None},
    "gap_filling": {"meaning": "run PeakFinder after alignment; False exports the aligned list without gap filling", "unit": None},
    "gapfill_intensity_tol": {"meaning": "PeakFinder intensity tolerance", "unit": "fraction"},
    "gapfill_mz_tol": {"meaning": "PeakFinder m/z tolerance, absolute part", "unit": "Da"},
    "gapfill_rt_tol": {"meaning": "PeakFinder retention-time tolerance", "unit": "minutes"},
    "export_ms2": {"meaning": "export paired MS2 MGF and comprehensive CSV via GNPS FBMN", "unit": None},
    "export_ms2_format": {"meaning": "MS2 export format; only mgf is supported", "unit": None},
    "export_ms1_full": {"meaning": "also export the full MS1 feature table; False is a paired-only scope and requires export_ms2", "unit": None},
    "ms2_pairing_mz_tol": {"meaning": "MS1-to-MS2 precursor m/z tolerance, absolute part", "unit": "Da"},
    "ms2_pairing_mz_ppm_tol": {"meaning": "MS1-to-MS2 precursor m/z tolerance, relative part", "unit": "ppm"},
    "ms2_pairing_rt_tol": {"meaning": "MS2 pairing RT tolerance; ignored by MZmine when the filter mode is feature_edges", "unit": "minutes"},
    "ms2_pairing_rt_filter_mode": {"meaning": "MS2 pairing RT filter mode: feature_edges uses feature RT edges, tolerance reads ms2_pairing_rt_tol", "unit": None},
}

_MZMINE = {
    "workflows": _MZMINE_WORKFLOWS,
    "official_parameters": _MZMINE_OFFICIAL_PARAMETERS,
    "legacy_only_parameters": sorted(MZMINE_LEGACY_ONLY_PARAMETER_DEFAULTS),
    "mgf_export": {
        "requires": "workflow='official' and export_ms2=True",
        "format": "mgf",
        "paired_only_scope": "export_ms1_full=False is allowed only together with export_ms2=True",
        "note": "legacy does not export MGF; dropping MS2 export is not an automatic fallback for an unmet MGF requirement",
    },
    "inactive_parameter_rule": "under workflow='official' a legacy-only parameter is rejected only when its value differs from the registered legacy default; default values stay accepted and do not prove the setting took effect",
    "notes": ["Parameter names, numeric defaults and base types come from the MCP registry; this contract adds conditional meaning and units only",
              "workflow='legacy' ignores official-only parameters (rt_start/rt_end, isotope_rt_tol, isotope_monotonic_shape, require_same_charge, MS2 pairing and export_ms1_full) and keeps the GridMass + RANSAC results reproducible",
              "There is no silent numeric migration between legacy and official parameter names (for example min_height to min_absolute_height); A must select a real official parameter and update parameter_evidence",
              "Requested time parameters are recorded in minutes and are not converted from observed source widths in seconds"],
}


def parse_group_mapping(group_mapping, observed_groups) -> dict:
    """Parse the existing runtime mapping contract; controls may be observed keys."""
    observed = sorted({str(group) for group in observed_groups})
    if group_mapping is None:
        return {group: group for group in observed}
    if isinstance(group_mapping, str):
        mapping = json.loads(group_mapping.strip()) if group_mapping.strip() else {}
    elif isinstance(group_mapping, dict):
        mapping = group_mapping
    else:
        raise ValueError("group_mapping 必须是 dict、JSON 字符串或 None")
    if not isinstance(mapping, dict):
        raise ValueError("group_mapping JSON 必须是对象")
    mapping = {str(key): str(value) for key, value in mapping.items()}
    unknown = sorted(set(mapping) - set(observed))
    if unknown:
        raise ValueError(f"group_mapping 含 metadata 中不存在的组: {unknown}")
    if any(not value.strip() for value in mapping.values()):
        raise ValueError("group_mapping 不能把组映射为空标签")
    return {group: mapping.get(group, group) for group in observed}


def analysis_group_count(biological_groups, group_mapping=None, *, observed_groups=None) -> int:
    biological = [str(group) for group in biological_groups]
    mapping = parse_group_mapping(group_mapping, biological if observed_groups is None else observed_groups)
    return len({mapping[group] for group in biological})


def statistical_role(value, group) -> str:
    """BK/QC are reserved control groups in the statistical workflow."""
    reserved = {"bk": "blank", "qc": "qc"}.get(str(group).strip().casefold())
    return reserved or normalize_statistical_role(value)


def select_comparison_groups(biological_groups, comparison_groups=None) -> list[str]:
    biological = [str(group) for group in biological_groups
                  if str(group).strip().casefold() not in {"bk", "qc"}]
    if comparison_groups is None:
        return biological
    if (not isinstance(comparison_groups, list) or len(comparison_groups) != 2
            or any(not isinstance(group, str) for group in comparison_groups)
            or len(set(comparison_groups)) != 2):
        raise ValueError("comparison_groups requires exactly two distinct original biological Group labels")
    unknown = set(comparison_groups) - set(biological)
    if unknown:
        raise ValueError(f"comparison_groups contains unknown/non-biological groups: {sorted(unknown)}")
    return [group for group in biological if group in comparison_groups]


def resolve_statistical_model(parameters: dict | None, *, group_count: int | None = None) -> str:
    p = parameters or {}
    model = p.get("model_type", "auto")
    if model != "auto":
        return model
    if p.get("ortho_components") == 0:
        return "plsda"
    if group_count is None:
        return "auto"
    return "plsda" if group_count > 2 else "oplsda"


def normalize_statistical_role(value) -> str:
    text = str(value).strip().lower()
    if text in {"", "nan", "none", "na", "sample", "biological", "biological sample", "study sample", "subject"}:
        return "sample"
    if text in {"qc", "quality control", "qualitycontrol", "quality_control", "pool", "qcpool", "pooled qc"}:
        return "qc"
    if text in {"blank", "solvent", "empty", "blank sample", "method blank", "method_blank"}:
        return "blank"
    return text


def statistical_metadata_groups(metadata_path: str) -> tuple[list[str], list[str]]:
    """Read the runtime's exact Group/Role contract, returning biological/all groups."""
    from agent_c.compat.table_contracts import read_table
    metadata = read_table(metadata_path)
    columns = {str(column).strip().lower(): column for column in metadata.columns}
    if "sample" not in columns or "group" not in columns:
        raise ValueError("metadata 必须含 sample/group 列")
    role_column = next((columns[key] for key in ("sampletype", "sample_type", "role", "type", "class") if key in columns), None)
    groups = metadata[columns["group"]].astype(str).tolist()
    raw_roles = metadata[role_column] if role_column else ["sample"] * len(groups)
    roles = [statistical_role(value, group) for value, group in zip(raw_roles, groups)]
    return [group for group, role in zip(groups, roles) if role == "sample"], groups


def capability_contract(mcp_tool: str) -> dict:
    contracts = {"statistical_analysis_simca": _SIMCA,
                 "integrate_quantitative_matrices": {
                     "input_type": "quantitative_matrix_bundle", "output_type": "quantitative_matrix",
                     "requirements": ["version-1 explicit matrices manifest", "same cohort and identical sample ID sets", "explicit feature roles and original scale"],
                     "notes": ["No coordinate fabrication, imputation, name deduplication or cross-cohort join"]},
                 "statistical_analysis_pcatest": {
                     "input_types": ["feature_table", "quantitative_matrix"], "backend": "R/PCAtest",
                     "requirements": ["finite sample-by-feature matrix", "explicit biological roles", "official package 0.0.2 pinned source"],
                     "notes": ["Official internal center/scale; no extra transformation", "PCA structure significance is not biological group difference or validation of OPLS", "Global nonsignificance is valid; untested axes remain not_tested"]},
                 "map_compound_identifiers": {
                     "requirements": ["explicit mapping_csv and name fields", "unique current feature IDs", "producer-bound full statistics"],
                     "notes": ["Only unambiguous valid KEGG IDs accepted", "Coverage, ambiguity and source hashes audited", "Actual outputs: kegg_compound_annotation.csv (all input features, including unmapped/ambiguous), kegg_compound_annotation_accepted.csv (accepted subset), kegg_compound_mapping_audit.json. Quality checks must use the canonical role/file, not invent mapped_results.csv.", "If the requested query is the univariate set, explicitly bind selected_features_csv to that statistics producer through its exact artifact URI; this resolves univariate_selected_features.csv. Without this selection the mapping query scope is all input features; full/query coverage must be reported separately.", "For integrated IDs bind feature_mapping_csv to the actual matrix producer; use feature_mapping_name_column=original_name and input_name_column=None. Explicit input_name_column takes precedence and must be an actual compound-name field, not qualified feature IDs.", "Name mapping is not new MS/MS identification; no BH recomputation or VIP filtering"]},
                 "prepare_fella_database": {
                     "backend": "R/FELLA", "requirements": ["unique new snapshot path", "explicit graph source or online enablement"],
                     "notes": ["build_niter and seed recorded independently of analysis_niter", "Never overwrite existing resources"]},
                 "pathway_analysis_fella": {
                     "backend": "R/FELLA", "methods": ["diffusion"], "approximations": ["simulation", "normality"],
                     "requirements": ["fixed offline database with hashes", "explicit selected query and database/measured background"],
                     "notes": ["p_score is not BH-FDR; propagation cannot infer pathway activation/inhibition", "Full nodes and pathways-only tables separate; display limits do not truncate full results", "Nonempty query fully excluded by graph is invalid input, not zero significance", "No ORA or mock fallback"]},
                 "molecular_networking_fbmn": {
                     "parameter_semantics": {
                         "filter_precursor_window": {"acts_on": "fragment_peaks",
                             "meaning": "remove fragment peaks within +/-17 Da of each spectrum precursor; renormalize afterward"},
                         "max_precursor_shift": {"acts_on": "spectrum_pairs", "unit": "Da",
                             "meaning": "upper bound on absolute precursor mass difference of two network candidates; independent of precursor-fragment removal",
                             "nonpositive": "unlimited", "is_measurement_error_tolerance": False},
                         "fragment_tol": {"acts_on": "fragment_peak_matching", "unit": "Da"},
                         "precursor_tol_da": {"affects_edges": False, "meaning": "legacy compatibility field"},
                     },
                     "notes": ["Network precursor-pair mass range is not the precursor accuracy window of library annotation or the MS1-MS2 pairing tolerance",
                               "A measurement-error-scale pair limit restricts the graph to near-isobaric precursors; do not describe that scope as general cross-mass molecular-family coverage",
                               "Choose and disclose pair scope for the scientific question; identical units or upstream values do not justify transfer; no automatic threshold substitution",
                               "Pearson abundance filtering is separate from spectral similarity and uses missing abundance as zero in this local implementation",
                               "Edges are spectral similarity, not mechanisms, activity or structural confirmation"]},
                 "batch_effect_correction_metnormalizer": {
                     "input_types": ["feature_table"],
                     "minimum_qc_samples": 3,
                     "requirements": ["metadata covers every sample and identifies QC",
                                      "finite measurements and at least three positive QC observations for a trainable feature",
                                      "QC response must not be constant: native SVR cannot train a zero-variance target"],
                     "predictor_modes": {
                         "multiple=1": {"predictor": "measured injection order",
                                        "requires_injection_order": True,
                                        "order_requirement": "finite and unique for every retained sample"},
                         "multiple>=2": {"predictor": "top correlated feature intensities",
                                         "requires_injection_order": False,
                                         "minimum_features": 2,
                                         "uses_software_row_index_as_predictor": False},
                     },
                     "notes": ["Missing injection order or batch does not by itself block the correlated-feature mode",
                               "KNN-filled QC values are not measured QC evidence; a feature missing in all original QCs can become an artificial constant response and fail native SVR",
                               "When QC correction follows imputation, inspect original QC coverage and choose an explicit pre-imputation QC strategy: existing qc_detection_min and qc_measurement_basis can filter using declared extraction states; A chooses and justifies the fraction, never the host",
                               "qc_no_finite_feature_count and qc_constant_finite_feature_count describe the current saved matrix only; finite does not prove detected. Do not fix a constant response with jitter, silent passthrough or a different backend; explicitly justify any non-adoption of optional correction",
                               "Software row indices may fill the R sample.info interface but are not measured order or predictors in multiple>=2 mode",
                               "QC response correction is not synonymous with fitting a time-drift curve",
                               "Package loadability does not prove a successful or scientifically effective correction; inspect actual backend and QC evidence",
                               "R metNor and Python SVR fallback differ; actual backend and fallback must be disclosed; A may explicitly disable fallback"]},
                 "preprocess_feature_matrix": {
                     "input_types": ["feature_table", "quantitative_matrix"],
                     "output_type": "preprocessed_feature_table_directory",
                     "order": ["missing_interpretation", "presence", "qc", "intensity", "imputation", "total_area"],
                     "presence_basis": ["declared", "detected", "positive_value"],
                     "presence_rules": ["fraction_ge", "count_gt_ceil_fraction"],
                     "imputation_methods": ["none", "min_fraction"],
                     "parameter_semantics": {
                         "min_presence": "Biological presence fraction filter; disabled when omitted; basis and scope are separately declared",
                         "min_fraction": "Per-feature positive minimum multiplier for filling missing cells; not a presence fraction and does not filter features",
                         "normalization_method=total_area": "Requires every retained sample measurement finite before normalization; no implicit filling, and a later KNN step cannot satisfy this precondition",
                     },
                     "no_positive_policies": {
                         "error": "Default: fail when a retained feature has no positive prefill reference",
                         "exclude": "Only when explicitly selected by A: exclude and audit those feature IDs",
                     },
                     "normalization_methods": ["none", "total_area"],
                     "notes": ["Coordinate feature_table operations require explicit linear scale and roles; quantitative_matrix presence-only filtering preserves its declared scale",
                               "All operations disabled by default; zero_as_missing requires source evidence or an explicit assumption",
                               "declared presence is computational nonmissing, not original detected",
                               "Per-feature positive minimum uses explicit biological_only/all_nonblank reference scope",
                               "Raw-derived tables can contain entirely missing features; min_fraction alone cannot fill them. A must assess reference availability and choose or explicitly block an applicable strategy; no automatic policy, filter or value substitution",
                               "MZmine gap filling may leave missing measurements. A must establish finite input before total_area, select justified filling in this call, or explicitly block; scheduling KNN after total_area does not resolve missing input",
                               "No KNN, log transform, coordinate deduplication or internal-standard ratios",
                               "Positive-output guarantee is conditional on zero_as_missing, min_fraction and valid per-feature reference minima; runtime still checks actual values",
                               "Output is the downstream statistical input; audit records feature IDs, events and total-area denominators"]},
                 "feature_filtering_and_missing_value_imputation_knn": {
                     "presence_basis": ["legacy_finite", "detected", "detected_or_gapfilled"],
                     "notes": ["Active detected-basis presence/QC filters require known extraction-state evidence in the biological/QC scope; finite positive or zero values are not evidence of detection",
                               "Partial unknown states do not count as observed; known missing/gapfilled states can give a genuine negative filtering result",
                               "KNN fills missing NaN cells, preserves finite zeros and does not guarantee strictly positive/log10-valid output",
                               "A selects scientific basis and thresholds; unavailable evidence is not permission to change basis, fill zero or loosen filtering"]},
                 "normalize_quantitative_matrix": _MATRIX_NORMALIZATION,
                 "data_preprocessing_mzmine": _MZMINE}
    return deepcopy(contracts.get(mcp_tool, {}))


def mzmine_normalize_workflow(workflow) -> str:
    """Normalize the public MZmine workflow selector without importing the tool."""
    value = str(workflow).strip().lower()
    aliases = {"legacy": "legacy", "moa_legacy": "legacy", "official": "official"}
    if value not in aliases:
        raise ValueError("workflow 仅支持 'official' 或 'legacy'")
    return aliases[value]


def _mzmine_workflow_or_none(workflow) -> str | None:
    try:
        return mzmine_normalize_workflow(workflow)
    except ValueError:
        return None


def inactive_legacy_parameters(workflow: str, values: dict) -> list:
    """Return legacy-only MZmine parameters explicitly changed away from their default.

    Only non-default values are reported: the legacy defaults carry no information
    and are already accepted under ``workflow='official'`` for compatibility. An
    unknown workflow returns no inactive parameters; the entry-point validator
    reports the invalid selector itself.
    """
    if _mzmine_workflow_or_none(workflow) != "official":
        return []
    return [name for name, value in (values or {}).items()
            if name in MZMINE_LEGACY_ONLY_PARAMETER_DEFAULTS
            and value != MZMINE_LEGACY_ONLY_PARAMETER_DEFAULTS[name]]


def mzmine_capability_issues(parameters: dict | None) -> list[dict]:
    """Shared A/preflight/tool guard for conditional MZmine workflow facts.

    Pure and side-effect free: it never starts MZmine, creates output or changes
    values. Unknown/absent parameters fall back to the registered defaults.
    """
    p = parameters or {}
    issues = []
    try:
        workflow = mzmine_normalize_workflow(p.get("workflow", "legacy"))
    except ValueError as exc:
        return [{"status": "unsupported_capability", "parameter": "workflow", "note": str(exc)}]
    inactive = inactive_legacy_parameters(workflow, p)
    if inactive:
        issues.append({"status": "unsupported_capability", "parameter": "workflow",
                       "inactive_parameters": inactive,
                       "note": "workflow='official' does not consume these legacy GridMass/RANSAC "
                               "parameters; non-default values would be silently ignored. A must "
                               "explicitly revise the method and parameter evidence while preserving "
                               "user constraints; clearing values does not prove the requested settings "
                               "took effect. No silent numeric migration or workflow fallback."})
    export_ms2 = p.get("export_ms2", False)
    export_ms1_full = p.get("export_ms1_full", True)
    if export_ms2 and workflow != "official":
        issues.append({"status": "unsupported_capability", "parameter": "export_ms2",
                       "note": "MGF/MS2 export requires workflow='official'; legacy does not export MGF"})
    if export_ms2 and p.get("export_ms2_format", "mgf") != "mgf":
        issues.append({"status": "unsupported_capability", "parameter": "export_ms2_format",
                       "note": "only 'mgf' is supported for MS2 export"})
    if workflow == "official" and not export_ms2 and export_ms1_full is False:
        issues.append({"status": "unsupported_capability", "parameter": "export_ms1_full",
                       "note": "export_ms1_full=False is a paired-only scope that requires export_ms2=True"})
    return issues


def mzmine_capability_facts(parameters: dict | None) -> dict:
    """Describe the effective MZmine branch plus inactive parameters and issues.

    ``effective_workflow`` is the resolved selector ("official"/"legacy", default
    legacy when omitted); ``effective_branch`` carries the algorithm facts.
    Deliberately compact: full conditional semantics live in
    ``capability_contract("data_preprocessing_mzmine")``.
    """
    p = parameters or {}
    try:
        workflow = mzmine_normalize_workflow(p.get("workflow", "legacy"))
    except ValueError:
        workflow = None
    issues = mzmine_capability_issues(p)
    explicit = {name: p[name] for name in p
                if name in _MZMINE_OFFICIAL_PARAMETERS or name in MZMINE_LEGACY_ONLY_PARAMETER_DEFAULTS}
    inactive = inactive_legacy_parameters(workflow, p) if workflow else []
    return {
        "workflow": workflow,
        "effective_workflow": workflow,
        "effective_branch": _MZMINE_WORKFLOWS.get(workflow),
        "explicit_parameters": explicit,
        "inactive_parameters": inactive,
        "active_parameters": sorted(set(explicit) - set(inactive)),
        "export_ms2": bool(p.get("export_ms2", False)),
        "mgf_export": workflow == "official" and bool(p.get("export_ms2", False)),
        "quantitative_output_scope": (
            "full_ms1_including_features_without_ms2"
            if workflow == "official" and p.get("export_ms1_full", True)
            else "paired_ms2_only" if workflow == "official" else "legacy_feature_table"
        ),
        "quantitative_scope_note": "MS2 export does not filter the full MS1 quantitative view. If a reference filters to MS2-bearing rows, adopting the full MS1 view is a scope difference requiring a reason and disclosure.",
        "effective_ms2_pairing_rt": {
            "mode": p.get("ms2_pairing_rt_filter_mode", "feature_edges"),
            "tolerance_active": p.get("ms2_pairing_rt_filter_mode", "feature_edges") == "tolerance",
            "note": "feature_edges pairs within feature RT edges; the numeric RT tolerance is inactive in that mode",
        },
        "issues": issues,
    }


def feature_matrix_preprocessing_issues(parameters=None, *, state_facts=None) -> list[dict]:
    """Shared A/B parameter guard for the optional explicit matrix operation."""
    import math

    p = parameters or {}
    issues = []

    def fail(parameter, note):
        issues.append({"status": "data_precondition", "parameter": parameter, "note": note})

    domains = {
        "input_type": ("feature_table", ("feature_table", "quantitative_matrix")),
        "intensity_scale": ("unknown", ("linear",)),
        "missing_value_policy": ("preserve_zero", ("preserve_zero", "zero_as_missing")),
        "presence_basis": ("declared", ("declared", "detected", "positive_value")),
        "presence_rule": ("fraction_ge", ("fraction_ge", "count_gt_ceil_fraction")),
        "presence_scope": ("all_samples", ("all_samples", "any_group", "all_groups")),
        "imputation_method": ("none", ("none", "min_fraction")),
        "normalization_method": ("none", ("none", "total_area")),
        "no_positive_policy": ("error", ("error", "exclude")),
    }
    for name, (default, allowed) in domains.items():
        if name == "intensity_scale" and p.get("input_type") == "quantitative_matrix":
            continue
        if p.get(name, default) not in allowed:
            fail(name, f"{name} requires {allowed}; unknown scale is not linear evidence")
    if p.get("missing_value_policy") == "zero_as_missing" and not str(p.get("missing_value_basis") or "").strip():
        fail("missing_value_basis", "zero_as_missing requires source evidence or an explicitly labelled assumption")
    if p.get("presence_basis") == "positive_value" and not str(p.get("presence_evidence") or "").strip():
        fail("presence_evidence", "positive_value requires explicit computational criterion evidence; it is not original detection")
    if p.get("input_type") == "quantitative_matrix":
        for key, default in (("imputation_method", "none"), ("normalization_method", "none"), ("missing_value_policy", "preserve_zero")):
            if p.get(key, default) != default:
                fail(key, "quantitative_matrix supports filtering only")
        for key in ("qc_rsd_max", "min_intensity"):
            if p.get(key) is not None:
                fail(key, "quantitative_matrix supports presence filtering only")
    reference = p.get("imputation_reference_scope")
    if reference is not None and reference not in ("biological_only", "all_nonblank"):
        fail("imputation_reference_scope", "Expected biological_only or all_nonblank")
    if p.get("imputation_method") == "min_fraction" and reference is None:
        fail("imputation_reference_scope", "min_fraction requires explicit reference sample scope")
    for name, default, low, high, strict in (
        ("min_fraction", .2, 0, 1, True), ("min_presence", None, 0, 1, False),
        ("qc_rsd_max", None, 0, None, False), ("min_intensity", None, 0, None, False),
    ):
        value = p.get(name, default)
        if value is None:
            continue
        if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                or (value <= low if strict else value < low) or (high is not None and value > high)):
            fail(name, f"Invalid finite numeric {name}: {value!r}")
    facts = state_facts or {}
    if p.get("min_presence") is not None and p.get("presence_basis", "declared") == "detected":
        if facts.get("status") in {"invalid_state_contract", "binding_conflict"}:
            fail("presence_basis", facts.get("reason", "Invalid extraction-state contract"))
        elif facts.get("status") == "verified":
            scope = (facts.get("scopes") or {}).get("biological") or {}
            counts = scope.get("state_counts") or {}
            if not scope.get("available") or counts.get("unknown", 0):
                fail("presence_basis", "detected requires known biological measurement states; declared nonmissing is a different basis")
    return issues


def feature_matrix_chain_issues(steps, data_profile=None) -> list[dict]:
    """Check the declared producer's positivity promise, without borrowing raw facts as output facts.

    This is only a pre-execution feasibility guard. Materialized statistical
    inputs still undergo the ordinary numerical checks at runtime.
    """
    from agent_c.compat.table_contracts import bound_statistical_numeric_facts, statistical_primary_input

    issues = []
    prior = {}
    profile = data_profile or {}
    for step in steps or []:
        names = step.get("tools") or []
        parameters = step.get("tool_parameters") or {}
        if step.get("mode", "sequential") == "sequential":
            for position, name in enumerate(names):
                if name not in {"preprocess_feature_matrix", "Explicit matrix preprocessing"}:
                    continue
                values = parameters.get(name) or {}
                if (values.get("normalization_method") != "total_area"
                        or values.get("imputation_method", "none") != "none"):
                    continue
                later_fill = any(
                    tool in {"feature_filtering_and_missing_value_imputation_knn", "kNN"}
                    and (parameters.get(tool) or {}).get("impute_missing", True)
                    for tool in names[position + 1:])
                if not later_fill:
                    continue
                numeric = bound_statistical_numeric_facts(step, values, profile,
                                                          prior_outputs=prior)
                finite = (numeric.get("status") == "verified"
                          and (numeric.get("all_measurements") or {}).get("n_nonfinite") == 0)
                if not finite:
                    issues.append({"step": step.get("step_number"), "status": "error",
                        "type": "data_precondition", "tool": name, "parameter": "normalization_method",
                        "note": "Sequential total_area without imputation precedes KNN filling, "
                                "but its own input is not verified finite. MZmine gap filling does not "
                                "establish this precondition; a later tool cannot repair an earlier failure. "
                                "A must revise the actual tool order or justify an applicable operation "
                                "from evidence; no tool, parameter or order is changed automatically."})
        if step.get("stage") == "statistical_analysis":
            source = statistical_primary_input(step)
            producer = prior.get(source)
            if producer:
                producer_params = producer.get("tool_parameters") or {}
                selected = producer.get("selected_output_tool")
                names = producer.get("tools") or []
                params = next((producer_params.get(name, {}) for name in names
                               if name in {"preprocess_feature_matrix", "Explicit matrix preprocessing"}
                               and (not selected or selected == name)), None)
                if params is not None:
                    source_facts = bound_statistical_numeric_facts(producer, params, profile)
                    raw = source_facts.get("all_measurements") or {}
                    for tool, values in (step.get("tool_parameters") or {}).items():
                        if values.get("transform_method") != "log10":
                            continue
                        can_fill = params.get("imputation_method") == "min_fraction"
                        can_replace_zero = can_fill and params.get("missing_value_policy") == "zero_as_missing"
                        if source_facts.get("status") == "verified" and (
                            (raw.get("n_nonfinite", 0) and not can_fill)
                            or (raw.get("n_nonpositive", 0) and not can_replace_zero)
                        ):
                            issues.append({"step": step.get("step_number"), "status": "error",
                                "type": "data_precondition", "tool": tool, "parameter": "transform_method",
                                "note": "Upstream preprocess_feature_matrix cannot establish log10 positivity "
                                        "for the observed source with the selected missing/imputation policy; "
                                        "A must justify a positive-input operation or another scientific transform. "
                                        "No raw values are treated as materialized producer output."})
        outputs = step.get("output_filename") or []
        for output in [outputs] if isinstance(outputs, str) else outputs:
            prior[output] = step
            prior["artifact://" + output.removeprefix("artifact://")] = step
    return issues


def preprocessing_state_precondition_issues(parameters=None, *, state_facts=None) -> list[dict]:
    """Shared A/B/runtime guard; unmaterialized producer inputs defer checking."""
    p, facts = parameters or {}, state_facts or {}
    if p.get("preprocessing_mode", "standard") != "standard":
        return []
    checks = []
    if p.get("presence_filter", True) and p.get("presence_basis", "legacy_finite") != "legacy_finite":
        checks.append(("biological", "presence_basis"))
    if (p.get("qc_rsd_max") is not None or p.get("qc_detection_min") is not None) and p.get("qc_measurement_basis", "legacy_finite") != "legacy_finite":
        checks.append(("qc", "qc_measurement_basis"))
    if not checks:
        return []
    if facts.get("status") in {"invalid_state_contract", "binding_conflict"}:
        return [{"status": "data_precondition", "parameter": "measurement_states",
                 "note": facts.get("reason", "measurement-state binding rejected")}]
    if facts.get("status") != "verified":
        return []
    issues = []
    for scope, parameter in checks:
        evidence = (facts.get("scopes") or {}).get(scope, {})
        if not evidence.get("available"):
            issues.append({"status": "data_precondition", "parameter": parameter,
                "scope": scope, "available_basis": evidence.get("available_basis", ["legacy_finite"]),
                "evidence": evidence,
                "note": f"{parameter}={p.get(parameter)!r} requires known extraction-state evidence in {scope} scope; "
                        f"provenance_status={facts.get('provenance_status')}, state_counts={evidence.get('state_counts')}, "
                        f"available_basis={evidence.get('available_basis', ['legacy_finite'])}. "
                        "Unknown is not detected-negative; A must select an applicable scientific operation without silently changing basis or thresholds. KNN preserves finite zeros and cannot guarantee log10 positivity."})
    return issues


def matrix_normalization_capability_issues(parameters: dict | None, *, source_facts=None) -> list[dict]:
    p = parameters or {}
    if p.get("method", "internal_standard_ratio") not in _MATRIX_NORMALIZATION["methods"]:
        return [{"status": "unsupported_capability", "parameter": "method",
                 "note": "Matrix normalization supports internal_standard_ratio only; CCMN/imputation are not this operation"}]
    facts = source_facts or {}
    if facts.get("status") in {"binding_conflict", "invalid_matrix_contract"}:
        return [{"status": "data_precondition", "parameter": "matrix_schema",
                 "note": facts.get("reason", "Normalization input contract is invalid")}]
    if facts.get("status") == "verified":
        quantity = str(facts.get("quantity", "unknown")).strip().casefold()
        scale = str(facts.get("intensity_scale", "unknown")).strip().casefold()
        if quantity not in {"peak_area", "area", "peak_height", "intensity"} or scale not in {
            "linear", "linear peak area", "linear peak height", "linear intensity"
        }:
            return [{"status": "data_precondition", "parameter": "method",
                     "note": f"Internal-standard ratio requires verified unnormalized linear signal; "
                             f"source quantity={quantity}, intensity_scale={scale}, source={facts.get('source_path')}. "
                             "Unknown scale is not evidence for normalization; this tool is not an identity data-check operation."}]
        standards = list(facts.get("internal_standard_ids") or [])
        selected = p.get("internal_standard_id")
        if not standards:
            return [{"status": "data_precondition", "parameter": "internal_standard_id",
                     "available_internal_standard_ids": [],
                     "note": "Verified input has no declared internal standard; ratio normalization is unavailable, "
                             "not an identity data-check operation."}]
        if (selected is not None and str(selected) not in standards) or (selected is None and len(standards) != 1):
            return [{"status": "mapping_required", "parameter": "internal_standard_id",
                     "available_internal_standard_ids": standards,
                     "note": "Select an exact declared internal-standard ID; multiple standards require explicit selection."}]
    if p.get("matrix_schema") is not None:
        from agent_c.compat.quantitative_matrix import MatrixContractError, _schema
        try:
            schema = _schema(p["matrix_schema"])
        except MatrixContractError as exc:
            return [{"status": "mapping_required", "parameter": "matrix_schema", "note": str(exc)}]
        roles = schema.get("feature_roles")
        if isinstance(roles, dict):
            standards = [str(feature) for feature, role in roles.items() if role == "internal_standard"]
            selected = p.get("internal_standard_id")
            if (selected is not None and str(selected) not in standards) or (selected is None and len(standards) != 1):
                return [{"status": "mapping_required", "parameter": "internal_standard_id",
                         "available_internal_standard_ids": standards,
                         "note": "Use an exact declared internal_standard ID; one standard resolves uniquely, multiple require explicit selection, no standard means ratio normalization is unavailable. IDs are not renamed or inferred."}]
    return []


def explicit_transform_constraints(user_description: str = "", goal: str = "") -> dict:
    """Extract only direct, bounded prohibitions from the original user text.

    References, model rationales and Log2FC effect sizes are deliberately absent.
    A comparison such as 'log10 versus none' is not a prohibition.
    """
    prohibited, evidence = set(), []
    for text in (user_description, goal):
        for clause in re.split(r"[。；;\n!?！？]", str(text or "")):
            patterns = (
                (r"(?:不|禁止|不要|不得)(?:再|进行|做|使用|采用|重复|默认|\s)*(?:log10|常用对数)(?:变换|转换|转化)?", {"log10"}),
                (r"(?:不|禁止|不要|不得)(?:再|进行|做|使用|采用|重复|默认|\s)*(?:log(?!\s*2\s*fc)|对数)(?:变换|转换|转化)", {"log10", "log2p1"}),
                (r"\b(?:no|do\s+not|don['’]t|must\s+not|never)\s+(?:(?:repeat|default|apply|perform|use|a|the)\s+)*(?:log10)(?:\s*[- ]?transform(?:ation)?)?\b", {"log10"}),
                (r"\b(?:no|do\s+not|don['’]t|must\s+not|never)\s+(?:(?:repeat|default|apply|perform|use|a|the)\s+)*(?:log(?!2fc)|logarithmic)\s*[- ]?transform(?:ation)?\b", {"log10", "log2p1"}),
            )
            for pattern, methods in patterns:
                match = re.search(pattern, clause, flags=re.I)
                if match:
                    prohibited.update(methods)
                    evidence.append(match.group(0))
    return {"source": "original_user_description_and_goal", "prohibited_transform_methods": sorted(prohibited),
            "evidence": list(dict.fromkeys(evidence))}


def statistical_transform_applicability(parameters=None, *, group_count=None, numeric_facts=None,
                                        transform_constraints=None) -> dict:
    """Describe numeric feasibility, never select or rewrite a scientific method.

    Facts must already be bound to the actual input by the caller. Unknown
    producer inputs stay unknown; unresolved auto models expose both runtime
    scopes rather than borrowing the more permissive one as proof.
    """
    facts, constraints = numeric_facts or {}, transform_constraints or {}
    model = resolve_statistical_model(parameters, group_count=group_count)
    scope_names = (["globally_variable_measurements"] if model == "plsda" else
                   ["all_measurements"] if model == "oplsda" else
                   ["all_measurements", "globally_variable_measurements"])
    identity_keys = ("status", "input_path", "source_path", "source_sha256", "schema_sha256", "metadata_sha256",
                     "logical_input", "materialized_input", "transform_scope", "reason")
    result = {"source": {key: facts[key] for key in identity_keys if key in facts},
              "resolved_model": model, "scope_names": scope_names, "transforms": {},
              "interpretation": "Numeric feasibility only, not scientific suitability or a selected transform; "
                                "reference methods are not unconditional original-user requirements."}
    prohibited = set(constraints.get("prohibited_transform_methods") or [])
    raw_nonfinite = (facts.get("all_measurements") or {}).get("n_nonfinite")
    for transform in _SIMCA["transform_methods"]:
        domain_key = {"log10": "n_nonpositive", "log2p1": "n_le_minus_one"}.get(transform)
        scopes = []
        for name in scope_names:
            summary = facts.get(name) or {}
            required = {"n_nonfinite"} | ({domain_key} if domain_key else set())
            if facts.get("status") == "invalid_numeric_input":
                status = "invalid"
            elif facts.get("status") != "verified" or raw_nonfinite is None:
                status = "unknown"
            elif raw_nonfinite:
                # The runtime checks raw finiteness before PLS drops constants.
                status = "invalid"
            elif not required.issubset(summary):
                status = "unknown"
            elif summary.get("n_nonfinite", 0) or (domain_key and summary.get(domain_key, 0)):
                status = "invalid"
            else:
                status = "valid"
            scopes.append({"scope": name, "numeric_status": status,
                           "n_nonfinite": summary.get("n_nonfinite"),
                           "raw_input_n_nonfinite": raw_nonfinite,
                           "n_domain_invalid": summary.get(domain_key) if domain_key else None})
        statuses = {scope["numeric_status"] for scope in scopes}
        numeric_status = next(iter(statuses)) if len(statuses) == 1 else "conditional_on_model_scope"
        result["transforms"][transform] = {
            "numeric_status": numeric_status, "scopes": scopes,
            "domain": {"log10": "finite and >0", "log2p1": "finite and >-1", "none": "finite"}[transform],
            "prohibited_by_original_user": transform in prohibited,
            "user_constraint_evidence": constraints.get("evidence", []) if transform in prohibited else [],
            "applicable": False if transform in prohibited or numeric_status == "invalid" else
                          True if numeric_status == "valid" else None,
        }
    return result


def statistical_data_precondition_issues(parameters=None, *, group_count=None, numeric_facts=None,
                                        transform_constraints=None) -> list[dict]:
    p, facts = parameters or {}, numeric_facts or {}
    transform = p.get("transform_method", "log2p1")
    issues = []
    def fail(note):
        if facts.get("status") == "verified":
            applicability = statistical_transform_applicability(p, group_count=group_count,
                numeric_facts=facts, transform_constraints=transform_constraints)
            note += (" Source-bound registered transform numeric applicability (not a recommendation): "
                     + json.dumps(applicability, ensure_ascii=False))
        issues.append({"status": "data_precondition", "parameter": "transform_method", "note": note})
    constraints = transform_constraints or {}
    if transform in constraints.get("prohibited_transform_methods", []):
        fail(f"transform_method={transform} contradicts explicit original user constraint: {constraints.get('evidence', [])}")
    if facts.get("status") == "invalid_matrix_contract":
        issues.append({"status": "data_precondition", "parameter": "matrix_schema",
                       "note": facts["reason"]})
    if facts.get("status") == "binding_conflict":
        fail(facts["reason"])
    if facts.get("status") == "invalid_numeric_input":
        fail(facts["reason"])
    if facts.get("status") != "verified":
        return issues
    all_values = facts["all_measurements"]
    if all_values["n_nonfinite"]:
        fail(f"Input contains {all_values['n_nonfinite']} nonfinite values before any model transform")
        return issues
    model = resolve_statistical_model(p, group_count=group_count)
    scopes = ([facts["globally_variable_measurements"]] if model == "plsda" else
              [all_values] if model == "oplsda" else
              [all_values, facts["globally_variable_measurements"]])
    key = {"log10": "n_nonpositive", "log2p1": "n_le_minus_one"}.get(transform)
    if key and all(scope[key] > 0 for scope in scopes):
        domain = "finite strictly positive values (>0)" if transform == "log10" else "finite values >-1"
        fail(f"{transform} requires {domain}; verified {model} transform scope has invalid values "
             f"(counts={[scope[key] for scope in scopes]}, scope={facts['transform_scope']}, "
             f"source={facts['source_path']}, sha256={facts['source_sha256']}). "
             "A must explicitly revise and review the scientific plan; no implicit pseudocount or fallback. "
             "This observed invalid condition cannot be deferred by writing a future fallback in risks.")
    return issues


def statistical_capability_issues(parameters: dict | None, *, group_count: int | None = None,
                                 numeric_facts: dict | None = None,
                                 transform_constraints: dict | None = None) -> list[dict]:
    """Reject unsupported combinations without changing any scientific request.

    Omitted parameters use the existing MCP defaults relevant to these rules.
    Unknown group count is not guessed; runtime validates after controls/mapping.
    """
    p = parameters or {}
    issues = []
    def fail(parameter, note):
        issues.append({"status": "unsupported_capability", "parameter": parameter, "note": note})
    for key, domain in (("input_type", "input_types"), ("model_type", "model_types"),
                        ("transform_method", "transform_methods"), ("scale_method", "scale_methods"),
                        ("test_method", "test_methods"), ("effect_size_method", "effect_size_methods")):
        if key in p and p[key] not in _SIMCA[domain]:
            fail(key, f"{key}={p[key]!r} is unsupported; allowed={_SIMCA[domain]}")
    if p.get("ortho_selection", "fixed") not in {"fixed", "ropls_auto"}:
        fail("ortho_selection", "Expected fixed or ropls_auto")
    if p.get("ortho_selection") == "ropls_auto" and p.get("ortho_components") is not None:
        fail("ortho_components", "ropls_auto cannot specify fixed orthogonal capacity")
    if p.get("univariate_backend", "scipy") not in {"scipy", "r_stats"}:
        fail("univariate_backend", "Expected scipy or r_stats")
    if p.get("univariate_backend") == "r_stats" and p.get("test_method") != "mannwhitney_u":
        fail("test_method", "R stats backend currently requires explicit mannwhitney_u")
    if p.get("univariate_exact") is not None and not isinstance(p.get("univariate_exact"), bool):
        fail("univariate_exact", "Expected true, false or null")
    if "univariate_continuity" in p and not isinstance(p["univariate_continuity"], bool):
        fail("univariate_continuity", "Expected boolean")
    model = resolve_statistical_model(p, group_count=group_count)
    if p.get("comparison_groups") is not None:
        pair = p["comparison_groups"]
        try:
            select_comparison_groups(pair if isinstance(pair, list) else [], pair)
        except ValueError as exc:
            fail("comparison_groups", str(exc))
        if model not in {"auto", "oplsda"}:
            fail("comparison_groups", "comparison_groups is supported only for OPLS-DA; full-group PLS-DA omits it")
    if group_count is not None:
        if group_count < 2:
            fail("model_type", "Supervised analysis requires at least two biological groups")
        test = p.get("test_method", "legacy")
        if test in {"welch_t", "mannwhitney_u"} and group_count != 2:
            fail("test_method", f"{test} requires exactly two biological groups")
        if test == "one_way_anova" and group_count < 3:
            fail("test_method", "one_way_anova requires at least three biological groups")
        if p.get("use_fc_threshold") is True and group_count != 2:
            fail("use_fc_threshold", "FC threshold requires an explicit two-group effect")
        if p.get("effect_size_method") in {"log2_mean_ratio", "log2_median_ratio"} and group_count != 2:
            fail("effect_size_method", "log2 ratio effects require exactly two biological groups")
    fc_enabled = group_count == 2 if p.get("use_fc_threshold") is None else p.get("use_fc_threshold") is True
    if (fc_enabled and p.get("effect_size_method", "legacy") == "legacy"
            and (p.get("input_type", "feature_table") == "quantitative_matrix"
                 or p.get("transform_method", "log2p1") != "log2p1")):
        fail("effect_size_method", "new matrix/transform combinations require explicit log2_mean_ratio for FC, or use_fc_threshold=False")
    if model == "plsda" and p.get("ortho_selection") == "ropls_auto":
        fail("ortho_selection", "ropls_auto is OPLS-only")
    if model == "plsda" and p.get("ortho_components") not in _SIMCA["plsda"]["ortho_components"]:
        fail("ortho_components", "PLS-DA requires ortho_components=0 (or omitted None)")
    if model == "oplsda":
        if group_count is not None and group_count != 2:
            fail("model_type", "OPLS-DA requires exactly two biological groups")
        for key, expected in _SIMCA["oplsda"].items():
            if key == "biological_groups":
                continue
            defaults = {"pred_components": 1, "component_selection": "fixed", "max_components": None,
                        "validation_scope": "fixed_matrix", "group_mapping": None}
            if p.get(key, defaults[key]) != expected:
                fail(key, f"OPLS-DA requires {key}={expected!r}; PLS capacity/validation is not OPLS capability")
        ortho = p.get("ortho_components", 1)
        if ortho is not None and (isinstance(ortho, bool) or not isinstance(ortho, int) or ortho < 1):
            fail("ortho_components", "OPLS-DA requires a positive orthogonal capacity or None")
        if p.get("test_method") == "one_way_anova":
            fail("test_method", "Binary OPLS-DA cannot use the >=3-group one_way_anova contract")
    if p.get("input_type", "feature_table") == "quantitative_matrix" and p.get("validation_scope", "fixed_matrix") != "fixed_matrix":
        fail("validation_scope", "quantitative_matrix currently supports fixed_matrix validation only")
    if (p.get("validation_scope") == "fold_preprocessing" and p.get("component_selection", "fixed") == "fixed"
            and p.get("max_components") is not None):
        fail("max_components", "fold_preprocessing with fixed component_selection uses pred_components; max_components requires cv")
    issues.extend(statistical_data_precondition_issues(p, group_count=group_count,
        numeric_facts=numeric_facts, transform_constraints=transform_constraints))
    return issues


def require_statistical_capability(parameters: dict | None, *, group_count: int | None = None) -> None:
    issues = statistical_capability_issues(parameters, group_count=group_count)
    if issues:
        raise ValueError("unsupported_capability: " + "; ".join(item["note"] for item in issues))
