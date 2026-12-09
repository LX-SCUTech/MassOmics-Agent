"""Assemble only canonical new five-module B frontdoors on one FastMCP.

Legacy registration functions remain importable Python backups. C scientific
plotting uses its own registry and is outside this assembly.
"""
from __future__ import annotations

from collections.abc import Callable

from src.tool_catalog import CATALOG_ENTRIES
from src.mcp_server.registrations.compatibility import (
    register_compatibility, convert_raw_to_mzml_msconvert_tool,
    convert_raw_to_mzml_ThermoRawFileParser_tool,
)
from src.mcp_server.registrations.ms_preprocessing import register_ms_preprocessing
from src.mcp_server.registrations.identification import register_identification
from src.mcp_server.registrations.pathway_enrichment import register_pathway_enrichment
from src.mcp_server.registrations.pre_statistics import register_pre_statistics
from src.mcp_server.registrations.statistics import register_statistics
from src.mcp_server.registrations.frontdoors import (
    register_preprocessing_frontdoors, register_identification_frontdoors,
    register_ora_frontdoor,
)



def register_data_conversion(mcp) -> list[str]:
    """Restore only the two explicitly requested conversion pre-step tools."""
    entries = (
        ("convert_raw_to_mzml_msconvert", convert_raw_to_mzml_msconvert_tool,
         "msconvert native converter with existing Docker fallback"),
        ("convert_raw_to_mzml_ThermoRawFileParser", convert_raw_to_mzml_ThermoRawFileParser_tool,
         "ThermoRawFileParser native converter for Thermo RAW only"),
    )
    for name, function, backend in entries:
        mcp.tool(name=name, description=(
            "[Category: data_conversion] 00 RAW-to-mzML before 01 preprocessing: " + backend +
            ". Skip for existing mzML. peak_picking=true uses centroid spectra; set false "
            "for the current OpenMS pipeline, which requires profile mzML. Missing, partial "
            "or failed conversions raise an error. Requires the actual converter runtime."
        ))(function)
    return [entry[0] for entry in entries]


def _identification(mcp):
    return register_identification_frontdoors(mcp) + register_identification(mcp)


def _pathway(mcp):
    return register_ora_frontdoor(mcp) + register_pathway_enrichment(mcp)


REGISTRATION_MODULES: tuple[tuple[str, Callable[[object], list[str]]], ...] = (
    ("data_conversion", register_data_conversion),
    ("ms_preprocessing", register_preprocessing_frontdoors),
    ("pre_statistics", register_pre_statistics),
    ("statistics", register_statistics),
    ("identification", _identification),
    ("pathway_enrichment", _pathway),
)


class _CatalogRegistration:
    """Gate decorators before registration using the single canonical catalog."""

    def __init__(self, mcp, allowed: set[str]):
        self.mcp = mcp
        self.allowed = allowed
        self.registered: set[str] = set()

    def tool(self, *args, **kwargs):
        name = kwargs.get("name")
        if name not in self.allowed:
            return lambda function: function
        if name in self.registered:
            raise ValueError(f"duplicate MCP tool name {name!r}")
        self.registered.add(name)
        return self.mcp.tool(*args, **kwargs)


def register_all(mcp) -> dict[str, list[str]]:
    """Public registry and canonical catalog must agree before serving stdio."""
    if getattr(mcp, "_moa_catalog_registration_complete", False):
        raise ValueError("duplicate MCP tool name: this service was already assembled")
    allowed = {name for entry in CATALOG_ENTRIES for name in entry["mcp_tools"]}
    registration = _CatalogRegistration(mcp, allowed)
    groups = {}
    for label, register in REGISTRATION_MODULES:
        groups[label] = [name for name in register(registration) if name in allowed]
    if registration.registered != allowed:
        raise ValueError(f"canonical MCP frontdoors missing registration: {sorted(allowed - registration.registered)}")
    mcp._moa_catalog_registration_complete = True
    return groups


__all__ = ["REGISTRATION_MODULES", "register_all", "register_ms_preprocessing",
           "register_compatibility", "register_identification", "register_pathway_enrichment",
           "register_pre_statistics", "register_statistics"]
