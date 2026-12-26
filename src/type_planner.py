"""Shared input and output types for route planning, execution and publication."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def effective_entry(entry: dict[str, Any], parameters: dict[str, Any] | None = None) -> dict[str, Any]:
    """Apply only the explicitly selected dispatch operation's artifact contract."""
    if not entry.get("dispatch"):
        return entry
    from src.tool_catalog import resolve_dispatch_route

    route = resolve_dispatch_route(entry, parameters, strict=True)
    selected = {**entry, **{key: value for key, value in route.items() if key != "when"}}
    selected.pop("dispatch", None)
    return selected


def artifact_compatible(actual: str, expected: str, *, required_fields=()) -> bool:
    """Check artifact roles; conditional table fields are checked at the read boundary."""
    if actual == expected:
        return True
    # Module 02 publishes explicit linear/model views; the executor still
    # requires a unique selected view and validates its real table and identity.
    if actual == "preprocessed_feature_table_directory" and expected in {
        "processed_matrix", "processed_feature_sample_matrix", "feature_table_directory",
    }:
        return True
    if expected == "statistical_result_csv" and actual == "statistical_result_directory":
        # Only a complete table with the requested statistics can be consumed.
        return True
    if expected == "spectra_directory" and actual == "mgf_file":
        return True
    if expected == "spectra_directory" and actual == "differential_feature_directory":
        return True
    if expected == "mgf_file" and actual == "differential_feature_directory":
        return True
    if expected in {"network_edges_csv", "network_nodes_csv"} and actual in {
        "molecular_network_directory", "enhanced_molecular_network_directory",
    }:
        return True
    if expected == "annotation_csv" and actual in {
        "compound_annotation_directory", "annotated_feature_directory",
        "annotated_compound_directory", "annotation_candidates",
    }:
        return True
    if expected == "ranked_feature_directory" and actual in {
        "statistical_result_directory", "statistical_result_csv", "annotated_feature_directory",
    }:
        return True
    if expected == "statistical_result_directory" and actual == "univariate_result_csv":
        # Both registered univariate methods return p-values without coordinates or ratios.
        return not {"mz", "log2fc", "significant"}.intersection(required_fields)
    if expected == "statistical_result_directory" and actual in {"annotated_feature_directory", "statistical_result_csv"}:
        return True
    if expected == "annotation_candidate_table" and actual in {
        "compound_annotation_directory", "annotated_compound_directory",
    }:
        # Planning can retain candidate producers. Only a published table can be read.
        return True
    if expected == "annotated_compound_directory" and actual in {
        "compound_annotation_directory", "annotated_feature_directory", "annotation_candidates",
    }:
        return True
    return False


def _parameter_value(parameters: dict[str, Any], key: str) -> Any:
    value = parameters
    for part in key.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def output_artifacts(
    entry: dict[str, Any],
    parameters: dict[str, Any] | None = None,
    *,
    input_artifacts: Iterable[str] | None = None,
) -> set[str]:
    parameters = parameters or {}
    selectors = entry.get("dispatch", {}).get("selector_parameters", [])
    if selectors and not any(key in parameters for key in selectors):
        return set()  # Planning can leave the operation to B.
    entry = effective_entry(entry, parameters)
    result = {entry["primary_output"]["artifact_type"]}
    result.update(item["artifact_type"] for item in entry.get("additional_outputs", []))
    input_artifacts = set(input_artifacts or [])
    for dependent in entry.get("input_dependent_outputs", []):
        if any(artifact_compatible(actual, dependent["input_artifact_type"]) for actual in input_artifacts):
            result.add(dependent["artifact_type"])
    for condition in entry.get("conditional_outputs", []):
        if all(type(_parameter_value(parameters, key)) is type(value) and _parameter_value(parameters, key) == value
               for key, value in condition["when"].items()):
            result.add(condition["artifact_type"])
    return result
