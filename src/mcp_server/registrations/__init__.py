"""Assemble the public Agent B tools on one FastMCP service."""
from __future__ import annotations

from collections.abc import Callable

from src.tool_catalog import CATALOG_ENTRIES
from src.mcp_server.registrations.data_conversion import register_data_conversion
from src.mcp_server.registrations.identification import register_identification
from src.mcp_server.registrations.pathway_enrichment import register_pathway_enrichment
from src.mcp_server.registrations.pre_statistics import register_pre_statistics
from src.mcp_server.registrations.statistics import register_statistics
from src.mcp_server.registrations.frontdoors import (
    register_preprocessing_frontdoors, register_identification_frontdoors,
    register_ora_frontdoor,
)


def _identification(mcp):
    register_identification_frontdoors(mcp)
    register_identification(mcp)


def _pathway(mcp):
    register_ora_frontdoor(mcp)
    register_pathway_enrichment(mcp)


REGISTRATION_MODULES: tuple[tuple[str, Callable[[object], None]], ...] = (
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
        self.group: list[str] = []

    def tool(self, *args, **kwargs):
        name = kwargs.get("name")
        if name not in self.allowed:
            return lambda function: function
        if name in self.registered:
            raise ValueError(f"duplicate MCP tool name {name!r}")
        def register(function):
            decorated = self.mcp.tool(*args, **kwargs)(function)
            self.registered.add(name)
            self.group.append(name)
            return decorated

        return register


def register_all(mcp) -> dict[str, list[str]]:
    """Public registry and canonical catalog must agree before serving stdio."""
    if getattr(mcp, "_moa_catalog_registration_complete", False):
        raise ValueError("duplicate MCP tool name: this service was already assembled")
    allowed = {name for entry in CATALOG_ENTRIES for name in entry["mcp_tools"]}
    registration = _CatalogRegistration(mcp, allowed)
    groups = {}
    for label, register in REGISTRATION_MODULES:
        registration.group = []
        register(registration)
        groups[label] = registration.group
    if not registration.registered:
        raise ValueError("没有可用的 MCP 工具")
    if registration.registered != allowed:
        import warnings
        warnings.warn(f"未注册的工具不可用 {sorted(allowed - registration.registered)}", RuntimeWarning)
    mcp._moa_catalog_registration_complete = True
    return groups


__all__ = [
    "REGISTRATION_MODULES", "register_all", "register_data_conversion",
    "register_identification", "register_pathway_enrichment", "register_pre_statistics",
    "register_statistics",
]
