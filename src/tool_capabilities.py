"""Shared group handling and runtime checks for statistics and preprocessing."""
from __future__ import annotations

from copy import deepcopy
import json


# Actual model parameter domains used by both supervised implementations.
_SUPERVISED = {
    "input_types": ["feature_table", "quantitative_matrix"],
    "model_types": ["auto", "plsda", "oplsda"],
    "transform_methods": ["log2p1", "log10", "none"],
    "scale_methods": ["autoscale", "pareto", "center", "none"],
    "test_methods": ["legacy", "welch_t", "mannwhitney_u", "one_way_anova"],
    "effect_size_methods": ["legacy", "log2_mean_ratio"],
    "plsda": {"ortho_components": [None, 0]},
    "oplsda": {"biological_groups": 2, "pred_components": 1,
               "component_selection": "fixed", "max_components": None,
               "validation_scope": "fixed_matrix", "group_mapping": None},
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
    """Expose the shared sample labels to plot consumers, preserving unknowns."""
    from src.metadata_roles import normalize_role
    return normalize_role(value) or str(value).strip().casefold()


def statistical_metadata_groups(metadata_path: str, *, sample_facts=None) -> tuple[list[str], list[str]]:
    from src.metadata_roles import statistical_metadata

    frame, _ = statistical_metadata(metadata_path)
    if sample_facts is not None:
        sample_facts.update({name: (group, role) for name, group, role in frame.itertuples(index=False, name=None)})
    return frame.loc[frame.Role == "sample", "Group"].tolist(), frame.Group.tolist()


def capability_contract(mcp_tool: str, parameters: dict | None = None) -> dict:
    from src.tool_catalog import CATALOG_ENTRIES, resolve_dispatch_route

    entry = next((entry for entry in CATALOG_ENTRIES if mcp_tool in entry["mcp_tools"]), None)
    if entry and not entry.get("dispatch", {}).get("selector_parameters"):
        from src.tool_catalog import producer_parameter_contracts
        contracts = producer_parameter_contracts(entry)
        if len(contracts) != 1:
            return {}
        conditions = contracts[0].get("conditions", {})
        if "model_identity" in conditions:
            return {**conditions, "model_type": conditions["model_identity"]}
        return conditions
    if entry and entry.get("dispatch"):
        route = resolve_dispatch_route(entry, parameters, strict=False)
        if route is None:
            return {}
        mcp_tool = route["when"].get("operation", mcp_tool)
    contracts = {
        "fbmn": {
            "parameter_semantics": {
                "filter_precursor_window": {"acts_on": "fragment_peaks",
                    "meaning": "remove fragment peaks within +/-17 Da of each spectrum precursor; renormalize afterward"},
                "max_precursor_shift": {"acts_on": "spectrum_pairs", "unit": "Da",
                    "meaning": "upper bound on absolute precursor mass difference of two network candidates; independent of precursor-fragment removal",
                    "nonpositive": "unlimited", "is_measurement_error_tolerance": False},
                "fragment_tol": {"acts_on": "fragment_peak_matching", "unit": "Da"},
            },
            "notes": ["Network precursor-pair mass range is not the precursor accuracy window of library annotation or the MS1-MS2 pairing tolerance",
                      "A measurement-error-scale pair limit restricts the graph to near-isobaric precursors; do not describe that scope as general cross-mass molecular-family coverage",
                      "Choose and disclose pair scope for the scientific question; identical units or upstream values do not justify transfer; no automatic threshold substitution",
                      "Pearson abundance filtering is separate from spectral similarity and uses paired positive finite measurements only",
                      "Edges are spectral similarity, not mechanisms, activity or structural confirmation"]},
    }
    return deepcopy(contracts.get(mcp_tool, {}))


def preprocessing_state_precondition_issues(parameters=None, *, state_facts=None) -> list[dict]:
    """Check the measurement evidence used by the preprocessing tool."""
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
                        "Unknown is not detected-negative; Agent B must select an applicable scientific operation without silently changing basis or thresholds. KNN preserves finite zeros and cannot guarantee log10 positivity."})
    return issues


def statistical_capability_issues(parameters: dict | None, *, group_count: int | None = None) -> list[dict]:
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
        if key in p and p[key] not in _SUPERVISED[domain]:
            fail(key, f"{key}={p[key]!r} is unsupported; allowed={_SUPERVISED[domain]}")
    # The real ropls backend accepts exactly these values; a non-string (e.g. None,
    # False) is not a legal selector. Omitted keeps its registered default.
    if "validation_scope" in p:
        scope = p["validation_scope"]
        allowed = ropls_validation_scopes()
        if isinstance(scope, str) and scope in allowed:
            pass
        elif not isinstance(scope, str):
            fail("validation_scope", f"validation_scope={scope!r} is unsupported; "
                                     f"a string selector is required, allowed={allowed}")
        else:
            fail("validation_scope", f"validation_scope={scope!r} is unsupported; allowed={allowed}")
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
        if p.get("effect_size_method") == "log2_mean_ratio" and group_count != 2:
            fail("effect_size_method", "log2_mean_ratio requires exactly two biological groups")
    fc_enabled = group_count == 2 if p.get("use_fc_threshold") is None else p.get("use_fc_threshold") is True
    if (fc_enabled and p.get("effect_size_method", "legacy") == "legacy"
            and (p.get("input_type", "feature_table") == "quantitative_matrix"
                 or p.get("transform_method", "log2p1") != "log2p1")):
        fail("effect_size_method", "new matrix/transform combinations require explicit log2_mean_ratio for FC, or use_fc_threshold=False")
    if model == "plsda" and p.get("ortho_components") not in _SUPERVISED["plsda"]["ortho_components"]:
        fail("ortho_components", "PLS-DA requires ortho_components=0 (or omitted None)")
    if model == "oplsda":
        if group_count is not None and group_count != 2:
            fail("model_type", "OPLS-DA requires exactly two biological groups")
        for key, expected in _SUPERVISED["oplsda"].items():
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
    return issues


def ropls_validation_scopes() -> list[str]:
    """Read the real R backend's validation_scope domain (its parameter contract)."""
    from src.tools.statistics.supervised._ropls import _VALIDATION_SCOPES
    return sorted(_VALIDATION_SCOPES)


def require_statistical_capability(parameters: dict | None, *, group_count: int | None = None) -> None:
    issues = statistical_capability_issues(parameters, group_count=group_count)
    if issues:
        raise ValueError("unsupported_capability: " + "; ".join(item["note"] for item in issues))
