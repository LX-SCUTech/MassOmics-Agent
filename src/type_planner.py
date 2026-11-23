"""Deterministic artifact-type graph derived from the semantic tool catalog."""
from __future__ import annotations

import os
import shutil
from collections.abc import Iterable
from typing import Any


def artifact_compatible(actual: str, expected: str) -> bool:
    """Check artifact roles; conditional table fields are checked at the read boundary."""
    if actual == expected:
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
        "statistical_result_directory", "annotated_feature_directory",
    }:
        return True
    if expected == "statistical_result_directory" and actual == "annotated_feature_directory":
        return True
    if expected == "annotated_compound_directory" and actual in {
        "compound_annotation_directory", "library_match_directory", "annotated_feature_directory",
    }:
        return True
    return False


# Kept for callers that previously imported the graph's private checker.
_strict_compatible = artifact_compatible


def output_artifacts(
    entry: dict[str, Any],
    parameters: dict[str, Any] | None = None,
    *,
    input_artifacts: Iterable[str] | None = None,
) -> set[str]:
    result = {entry["primary_output"]["artifact_type"]}
    parameters = parameters or {}
    input_artifacts = set(input_artifacts or [])
    for dependent in entry.get("input_dependent_outputs", []):
        if any(artifact_compatible(actual, dependent["input_artifact_type"]) for actual in input_artifacts):
            result.add(dependent["artifact_type"])
    for condition in entry.get("conditional_outputs", []):
        if all(type(parameters.get(key)) is type(value) and parameters.get(key) == value
               for key, value in condition["when"].items()):
            result.add(condition["artifact_type"])
    return result


def runtime_available(entry: dict[str, Any]) -> bool:
    """Check only external binaries whose absence would make the MCP call fail immediately."""
    if entry.get("support_status") != "supported":
        return False
    names = set(entry.get("mcp_tools", []))
    if "convert_raw_to_mzml_ThermoRawFileParser" in names:
        return bool(
            os.environ.get("MOA_THERMO_RAW_FILE_PARSER_PATH")
            or shutil.which("ThermoRawFileParser")
        )
    if "convert_raw_to_mzml_msconvert" in names:
        return bool(
            os.environ.get("MOA_MSCONVERT_PATH")
            or shutil.which("msconvert")
            or shutil.which("docker")
        )
    return True


class TypePlanner:
    def __init__(self, entries: Iterable[dict[str, Any]]):
        self.entries = list(entries)
        self.nodes = {entry["keyword"]: entry for entry in self.entries}

    @staticmethod
    def _inputs(entry: dict[str, Any]) -> set[str]:
        return {entry["primary_input"]["artifact_type"]} | {
            item["artifact_type"] for item in entry.get("additional_inputs", [])
        }

    def available(self, artifacts: Iterable[str]) -> set[str]:
        present = set(artifacts)
        return {
            entry["keyword"] for entry in self.entries
            if all(any(_strict_compatible(actual, expected) for actual in present
                       for expected in [endpoint["artifact_type"], *endpoint.get("alternative_artifact_types", [])])
                   for endpoint in [entry["primary_input"], *entry.get("additional_inputs", [])])
            and runtime_available(entry)
            and entry.get("support_status") == "supported"
        }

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
