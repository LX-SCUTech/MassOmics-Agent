"""Deterministic artifact-type graph derived from the semantic tool catalog."""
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


def artifact_compatible(actual: str, expected: str) -> bool:
    """Check artifact roles; conditional table fields are checked at the read boundary."""
    if actual == expected:
        return True
    # Module 02 publishes explicit linear/model views; the executor still
    # requires a unique selected view and validates its real table and identity.
    if expected == "processed_matrix" and actual == "preprocessed_feature_table_directory":
        return True
    if expected == "peak_table_directory" and actual in {
        "preprocessed_feature_table_directory",
        "feature_table_directory", "filtered_feature_table_directory", "aligned_feature_table_directory",
        "imputed_feature_table_directory", "batch_corrected_feature_table_directory",
        "rt_corrected_peak_table_directory", "filtered_peak_table_directory",
    }:
        return True
    if expected == "feature_table_directory" and actual in {
        "preprocessed_feature_table_directory",
        "filtered_feature_table_directory", "aligned_feature_table_directory",
        "imputed_feature_table_directory", "batch_corrected_feature_table_directory",
    }:
        return True
    if expected == "mzml_directory" and actual == "centroided_mzml_directory":
        return True
    if expected == "openms_spectrometry_directory" and actual in {
        "mzml_directory", "mzxml_directory", "centroided_mzml_directory",
    }:
        return True
    if expected == "spectra_directory" and actual == "mgf_file":
        return True
    if expected == "spectra_directory" and actual == "differential_feature_directory":
        return True
    if expected == "mgf_file" and actual == "differential_feature_directory":
        return True
    if expected == "differential_feature_table_csv" and actual in {
        "statistical_result_directory", "feature_importance_directory", "differential_feature_directory",
    }:
        return True
    if expected in {"network_edges_csv", "network_nodes_csv"} and actual in {
        "molecular_network_directory", "enhanced_molecular_network_directory",
    }:
        return True
    if expected == "annotation_csv" and actual in {
        "library_match_directory", "compound_annotation_directory", "annotated_feature_directory",
    }:
        return True
    if expected == "ranked_feature_directory" and actual in {
        "statistical_result_directory", "statistical_result_csv", "annotated_feature_directory",
    }:
        return True
    if expected == "statistical_result_directory" and actual in {"annotated_feature_directory", "statistical_result_csv"}:
        return True
    if expected == "annotated_compound_directory" and actual in {
        "compound_annotation_directory", "library_match_directory", "annotated_feature_directory", "annotation_candidates",
    }:
        return True
    return False


# Kept for callers that previously imported the graph's private checker.
_strict_compatible = artifact_compatible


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
    try:
        entry = effective_entry(entry, parameters)
    except ValueError:
        return set()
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


def runtime_available(entry: dict[str, Any], parameters: dict[str, Any] | None = None) -> bool:
    """Reject observed missing binary/model/resource prerequisites; preserve unknown conditions."""
    if entry.get("support_status") != "supported":
        return False
    names = set(entry.get("mcp_tools", []))
    try:
        effective_entry(entry, parameters)
    except ValueError:
        return False
    from plan.runtime_capabilities import inspect_tool

    capability = inspect_tool(entry.get("keyword") or next(iter(names), ""), parameters=parameters)
    return capability is None or capability.status != "unavailable"


def _required_input_endpoints(entry: dict[str, Any], registry: dict[str, Any],
                              parameters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Primary artifacts are required; optional extra arguments follow real MCP schemas."""
    entry = effective_entry(entry, parameters)
    endpoints = [entry["primary_input"]]
    tools = entry.get("mcp_tools", [])
    schemas = [registry.get(name) for name in tools]
    for endpoint in entry.get("additional_inputs", []):
        parameter = endpoint["parameter"]
        if parameter.startswith("parameters.") and parameter not in entry.get("required_parameters", []):
            continue
        optional = parameter not in entry.get("required_parameters", []) and bool(schemas) and all(
            schema is not None and parameter in schema.get("params", {})
            and isinstance(schema.get("required"), list) and parameter not in schema["required"]
            for schema in schemas
        )
        if not optional:
            endpoints.append(endpoint)
    return endpoints


class TypePlanner:
    def __init__(self, entries: Iterable[dict[str, Any]]):
        self.entries = list(entries)
        self.nodes = {entry["keyword"]: entry for entry in self.entries}

    @staticmethod
    def _inputs(entry: dict[str, Any], parameters: dict[str, Any] | None = None) -> set[str]:
        from src.tool_registry import get_tool_registry

        registry = get_tool_registry() if entry.get("additional_inputs") or entry.get("dispatch") else {}
        return {endpoint["artifact_type"] for endpoint in _required_input_endpoints(entry, registry, parameters)}

    def available(self, artifacts: Iterable[str], *,
                  parameters_by_tool: dict[str, dict[str, Any]] | None = None) -> set[str]:
        present = set(artifacts)
        registry = {}
        if any(entry.get("additional_inputs") or entry.get("dispatch") for entry in self.entries):
            from src.tool_registry import get_tool_registry

            registry = get_tool_registry()
        available = set()
        for entry in self.entries:
            parameters = (parameters_by_tool or {}).get(entry["keyword"], {})
            try:
                endpoints = _required_input_endpoints(entry, registry, parameters)
            except ValueError:
                continue
            if (entry.get("support_status") == "supported"
                    and all(any(_strict_compatible(actual, expected)
                                for actual in present
                                for expected in [endpoint["artifact_type"], *endpoint.get("alternative_artifact_types", [])])
                            for endpoint in endpoints)
                    and runtime_available(entry, parameters)):
                available.add(entry["keyword"])
        return available

    def reachable(self, artifacts: Iterable[str], *, allow_conditional: bool = False) -> set[str]:
        present = set(artifacts)
        seen: set[str] = set()
        while True:
            available = self.available(present)
            previous = set(present)
            added = available - seen
            seen.update(available)
            for name in available:
                present.update(output_artifacts(self.nodes[name], input_artifacts=previous))
                if allow_conditional:
                    present.update(item["artifact_type"] for item in self.nodes[name].get("conditional_outputs", []))
            if not added and present == previous:
                return seen
