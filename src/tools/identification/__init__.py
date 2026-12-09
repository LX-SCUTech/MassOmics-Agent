"""04 identification: inventory + consensus of the existing method implementations.

Importing this package never imports a method module, so the inventory and the
consensus boundary work when optional backends are absent.

Method callables are **not** re-exported under the entry names (that would collide
with MCP tool names). Use ``resolve_entry(name)``: it returns the producer's own
function object, so identity, signature and docstring are the real implementation.
Each platform family also has its own adapter module (``gnps``, ``sirius``, ``cfmid``,
``library_matching``, ``additional_methods``, ``msdial``, ``msfinder_metfrag``); those
modules delegate to the producers and are imported explicitly, never at package import.
Nothing here executes software. Available/restricted status comes from the producers
(e.g. ``step11._RESTRICTED_TOOLS``); it is not re-declared here.
"""

from importlib import import_module
from typing import TYPE_CHECKING, Any

from src.tools.identification.registry import (
    ENTRY_EXPORTS,
    MODULE,
    MSDIAL_ENTRY_MODULE,
    MS_FINDER_METFRAG,
    PLATFORM_MODULES,
    SUPPORTED_CONSENSUS_TOOLS,
    MethodEntry,
    available_entry_names,
    get_method_entry,
    iter_method_entries,
    platform_entry,
    resolve_entry,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from src.tools.identification.consensus import (
        CONSENSUS_SOURCE,
        build_candidate_consensus_evidence,
    )

__all__ = [
    "CONSENSUS_SOURCE",
    "ENTRY_EXPORTS",
    "MODULE",
    "MSDIAL_ENTRY_MODULE",
    "MS_FINDER_METFRAG",
    "PLATFORM_MODULES",
    "SUPPORTED_CONSENSUS_TOOLS",
    "MethodEntry",
    "available_entry_names",
    "build_candidate_consensus_evidence",
    "get_method_entry",
    "iter_method_entries",
    "platform_entry",
    "resolve_entry",
]

_LAZY_ATTRS = {
    "build_candidate_consensus_evidence": ("src.tools.identification.consensus",
                                           "build_candidate_consensus_evidence"),
    "CONSENSUS_SOURCE": ("src.tools.identification.consensus", "CONSENSUS_SOURCE"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_ATTRS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attribute = target
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
