"""Canonical V4 semantic tool catalog loader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.runtime_identity import assert_runtime_unchanged

CATALOG_PATH = Path(__file__).with_name("tool_catalog.json")
_SUPPORT_STATUSES = {"supported", "unsupported"}


def _require_string(value: Any, context: str) -> None:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{context} must be a non-empty string")


def _validate_endpoint(endpoint: Any, context: str) -> None:
    if not isinstance(endpoint, dict):
        raise ValueError(f"{context} must be an object")
    required = {"parameter", "artifact_type"}
    if not required.issubset(endpoint) or not set(endpoint).issubset(
        required | {"required_fields", "contract_note", "alternative_artifact_types"}
    ):
        raise ValueError(f"{context} must contain parameter and artifact_type with optional table contract")
    _require_string(endpoint["parameter"], f"{context}.parameter")
    _require_string(endpoint["artifact_type"], f"{context}.artifact_type")
    if "alternative_artifact_types" in endpoint:
        alternatives = endpoint["alternative_artifact_types"]
        if not isinstance(alternatives, list) or any(not isinstance(value, str) or not value for value in alternatives):
            raise ValueError(f"{context}.alternative_artifact_types must be non-empty strings")
    if "required_fields" in endpoint:
        fields = endpoint["required_fields"]
        if not isinstance(fields, list) or any(not isinstance(field, str) or not field for field in fields):
            raise ValueError(f"{context}.required_fields must be a list of non-empty strings")
    if "contract_note" in endpoint:
        _require_string(endpoint["contract_note"], f"{context}.contract_note")


def _validate_catalog(catalog: Any) -> None:
    if not isinstance(catalog, dict) or set(catalog) != {"schema_version", "stages", "tools"}:
        raise ValueError("catalog must contain schema_version, stages, and tools")
    if catalog["schema_version"] != 1:
        raise ValueError("unsupported tool catalog schema_version")
    if not isinstance(catalog["stages"], dict) or not catalog["stages"]:
        raise ValueError("catalog stages must be a non-empty object")
    if not isinstance(catalog["tools"], list):
        raise ValueError("catalog tools must be a list")

    for stage, definition in catalog["stages"].items():
        _require_string(stage, "stage key")
        required = {"name_cn", "name_en", "mandatory", "mcp_category"}
        if not isinstance(definition, dict) or set(definition) != required:
            raise ValueError(f"stage {stage!r} must contain {sorted(required)}")
        _require_string(definition["name_cn"], f"stage {stage}.name_cn")
        _require_string(definition["name_en"], f"stage {stage}.name_en")
        _require_string(definition["mcp_category"], f"stage {stage}.mcp_category")
        if not isinstance(definition["mandatory"], bool):
            raise ValueError(f"stage {stage}.mandatory must be boolean")

    required_entry_fields = {
        "keyword",
        "stage",
        "aliases",
        "support_status",
        "mcp_tools",
        "primary_input",
        "primary_output",
    }
    seen_keys: set[tuple[str, str]] = set()
    seen_keywords: set[str] = set()
    seen_names: set[tuple[str, str]] = set()
    for index, entry in enumerate(catalog["tools"]):
        context = f"tools[{index}]"
        allowed_entry_fields = required_entry_fields | {
            "additional_inputs", "additional_outputs", "conditional_outputs", "input_dependent_outputs",
            "backend", "commercial_software", "limitations",
        }
        if (
            not isinstance(entry, dict)
            or not required_entry_fields.issubset(entry)
            or not set(entry).issubset(allowed_entry_fields)
        ):
            raise ValueError(f"{context} must contain {sorted(required_entry_fields)}")
        _require_string(entry["keyword"], f"{context}.keyword")
        _require_string(entry["stage"], f"{context}.stage")
        if entry["stage"] not in catalog["stages"]:
            raise ValueError(f"{context} references unknown stage {entry['stage']!r}")
        key = (entry["stage"], entry["keyword"])
        if key in seen_keys or entry["keyword"] in seen_keywords:
            raise ValueError(f"duplicate catalog keyword {entry['keyword']!r}")
        seen_keys.add(key)
        seen_keywords.add(entry["keyword"])

        aliases = entry["aliases"]
        if not isinstance(aliases, list) or any(not isinstance(alias, str) or not alias for alias in aliases):
            raise ValueError(f"{context}.aliases must be a list of non-empty strings")
        if len(aliases) != len(set(aliases)):
            raise ValueError(f"{context}.aliases contains duplicates")
        for name in [entry["keyword"], *aliases]:
            name_key = (entry["stage"], name)
            if name_key in seen_names:
                raise ValueError(f"duplicate catalog keyword or alias {name!r} in {entry['stage']}")
            seen_names.add(name_key)
        status = entry["support_status"]
        if status not in _SUPPORT_STATUSES:
            raise ValueError(f"{context}.support_status must be supported or unsupported")
        tools = entry["mcp_tools"]
        if not isinstance(tools, list) or any(not isinstance(tool, str) or not tool for tool in tools):
            raise ValueError(f"{context}.mcp_tools must be an ordered list of tool names")
        if len(tools) != len(set(tools)):
            raise ValueError(f"{context}.mcp_tools contains duplicates")
        if (status == "supported") != bool(tools):
            raise ValueError(f"{context} support_status does not match mcp_tools")
        _validate_endpoint(entry["primary_input"], f"{context}.primary_input")
        additional_inputs = entry.get("additional_inputs", [])
        if not isinstance(additional_inputs, list):
            raise ValueError(f"{context}.additional_inputs must be a list")
        for endpoint_index, endpoint in enumerate(additional_inputs):
            _validate_endpoint(
                endpoint,
                f"{context}.additional_inputs[{endpoint_index}]",
            )
        input_parameters = [
            entry["primary_input"]["parameter"],
            *(endpoint["parameter"] for endpoint in additional_inputs),
        ]
        if len(input_parameters) != len(set(input_parameters)):
            raise ValueError(f"{context} input parameters contain duplicates")
        _validate_endpoint(entry["primary_output"], f"{context}.primary_output")
        dependent_outputs = entry.get("input_dependent_outputs", [])
        if not isinstance(dependent_outputs, list):
            raise ValueError(f"{context}.input_dependent_outputs must be a list")
        for dependent in dependent_outputs:
            if not isinstance(dependent, dict) or set(dependent) != {"input_artifact_type", "artifact_type"}:
                raise ValueError(f"{context}.input_dependent_outputs require input_artifact_type and artifact_type")
            _require_string(dependent["input_artifact_type"], f"{context}.input_dependent_outputs.input_artifact_type")
            _require_string(dependent["artifact_type"], f"{context}.input_dependent_outputs.artifact_type")
        conditional_outputs = entry.get("conditional_outputs", [])
        if not isinstance(conditional_outputs, list):
            raise ValueError(f"{context}.conditional_outputs must be a list")
        for condition in conditional_outputs:
            if not isinstance(condition, dict) or set(condition) != {"artifact_type", "when"}:
                raise ValueError(f"{context}.conditional_outputs require artifact_type and when")
            _require_string(condition["artifact_type"], f"{context}.conditional_outputs.artifact_type")
            if not isinstance(condition["when"], dict) or not condition["when"]:
                raise ValueError(f"{context}.conditional_outputs.when must be a non-empty object")
            for parameter, value in condition["when"].items():
                _require_string(parameter, f"{context}.conditional_outputs.when parameter")
                if not isinstance(value, (str, bool, int, float)):
                    raise ValueError(f"{context}.conditional_outputs.when values must be scalar")


def load_tool_catalog(path: str | Path = CATALOG_PATH) -> dict[str, Any]:
    """Load and validate a semantic catalog without consulting the MCP registry."""
    assert_runtime_unchanged()
    with Path(path).open(encoding="utf-8") as catalog_file:
        catalog = json.load(catalog_file)
    _validate_catalog(catalog)
    assert_runtime_unchanged()
    return catalog


TOOL_CATALOG = load_tool_catalog()
STAGE_DEFINITIONS = TOOL_CATALOG["stages"]
CATALOG_ENTRIES = TOOL_CATALOG["tools"]


def get_keywords() -> list[str]:
    """Return canonical V4 keywords in catalog order."""
    return [entry["keyword"] for entry in CATALOG_ENTRIES]


def get_pipeline_stages() -> dict[str, dict[str, Any]]:
    """Return the legacy V4 PIPELINE_STAGES public shape."""
    pipeline_stages: dict[str, dict[str, Any]] = {}
    for stage, definition in STAGE_DEFINITIONS.items():
        pipeline_stages[stage] = {
            "name_cn": definition["name_cn"],
            "name_en": definition["name_en"],
            "keywords": [
                entry["keyword"] for entry in CATALOG_ENTRIES if entry["stage"] == stage
            ],
            "mandatory": definition["mandatory"],
        }
    return pipeline_stages


def get_catalog_entry(stage: str, keyword: str) -> dict[str, Any]:
    """Resolve a canonical keyword, alias, or registered MCP name within a stage."""
    matches = [
        entry
        for entry in CATALOG_ENTRIES
        if entry["stage"] == stage
        and (
            entry["keyword"] == keyword
            or keyword in entry["aliases"]
            or keyword in entry["mcp_tools"]
        )
    ]
    if not matches:
        raise KeyError((stage, keyword))
    if len(matches) != 1:
        raise ValueError(f"ambiguous catalog alias for {(stage, keyword)!r}")
    return matches[0]
