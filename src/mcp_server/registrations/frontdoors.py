"""New five-module script frontdoors; legacy endpoint names are never registered.

Dispatch calls the existing producer exactly once. No algorithms, software emulation,
resource downloads, or scientific backend substitution are implemented here.
"""
from __future__ import annotations

import importlib
import inspect
import json
from typing import Any, Literal

from src.mcp_server.registrations._legacy_result import _format_tool_result
from src.mcp_server.registrations._result import jsonable, resolve_run_dir
from src.tool_catalog import CATALOG_ENTRIES, resolve_dispatch_route


def _invoke(module: str, function: str, arguments: dict[str, Any]):
    producer = getattr(importlib.import_module(module), function)
    inspect.signature(producer).bind(**arguments)
    return producer(**arguments)


def _arguments(fixed: dict[str, Any], parameters: dict[str, Any] | None) -> dict[str, Any]:
    supplied = dict(parameters or {})
    overlap = supplied.keys() & fixed.keys()
    if overlap:
        raise ValueError(f"parameters cannot override explicit inputs: {sorted(overlap)}")
    return {**fixed, **supplied}


def _result(name: str, output_dir: str, module: str,
            function: str, result: Any, **identity: Any) -> str:
    from src.module_handoff import producer_errors

    collector = getattr(importlib.import_module(module), "collect_output_metrics", None)
    metrics = collector(output_dir) if collector else {}
    payload = json.loads(_format_tool_result(name, [output_dir], metrics))
    errors = producer_errors(result)
    if errors:
        payload["success"] = False
        payload["errors"].extend(errors)
    payload.update(tool=name, implementation=f"{module}.{function}",
                   backend_identity=identity,
                   producer_result=jsonable(result))
    return json.dumps(payload, ensure_ascii=False, allow_nan=False)


def _route(name: str, parameters: dict[str, Any] | None = None) -> dict[str, Any]:
    entry = next(entry for entry in CATALOG_ENTRIES if name in entry["mcp_tools"])
    return resolve_dispatch_route(entry, parameters)


def _dispatch(name: str, fixed: dict[str, Any], parameters: dict[str, Any] | None,
              selectors: dict[str, Any] | None = None) -> str:
    resolve_run_dir(fixed["output_dir"])
    route = _route(name, selectors)
    module = route["implementation"]["module"]
    function = route["implementation"]["callable"]
    result = _invoke(module, function, _arguments(fixed, parameters))
    return _result(name, fixed["output_dir"], module, function,
                   result, backend_tool=route["backend_tool"], **(selectors or {}))


def _preprocessing(name: str, input_dir: str, output_dir: str,
                   parameters: dict[str, Any] | None) -> str:
    return _dispatch(name, {"input_dir": input_dir, "output_dir": output_dir}, parameters)


async def ms_preprocessing_xcms_tool(input_dir: str, output_dir: str,
                                     parameters: dict[str, Any] | None = None) -> str:
    return _preprocessing("ms_preprocessing_xcms", input_dir, output_dir, parameters)


async def ms_preprocessing_mzmine_tool(input_dir: str, output_dir: str,
                                       parameters: dict[str, Any] | None = None) -> str:
    return _preprocessing("ms_preprocessing_mzmine", input_dir, output_dir, parameters)


async def ms_preprocessing_openms_tool(input_dir: str, output_dir: str,
                                       parameters: dict[str, Any] | None = None) -> str:
    return _preprocessing("ms_preprocessing_openms", input_dir, output_dir, parameters)


GNPSOperation = Literal["library_search", "classical_network", "fbmn", "annotation_propagation"]

async def identification_gnps_tool(
    operation: GNPSOperation,
    output_dir: str,
    input_dir: str | None = None,
    input_mgf: str | None = None,
    input_feature_table: str | None = None,
    network_edges_csv: str | None = None,
    network_nodes_csv: str | None = None,
    annotation_csv: str | None = None,
    parameters: dict[str, Any] | None = None,
    library_paths: list[str] | None = None,
    ion_mode: Literal["positive", "negative"] | None = None,
    offline: bool | None = None,
    id_mapping_csv: str | None = None,
) -> str:
    """GNPS-owned script; operations report their actual local R/Python backend."""
    resolve_run_dir(output_dir)
    provided = {"input_dir": input_dir, "input_mgf": input_mgf,
                "input_feature_table": input_feature_table,
                "network_edges_csv": network_edges_csv,
                "network_nodes_csv": network_nodes_csv, "annotation_csv": annotation_csv,
                "id_mapping_csv": id_mapping_csv}
    route = _route("identification_gnps", {"operation": operation})
    endpoints = [route["primary_input"], *route["additional_inputs"]]
    accepted = [endpoint["parameter"] for endpoint in endpoints]
    missing = [key for key in accepted
               if key in route["required_parameters"] and not provided[key]]
    unexpected = [key for key, value in provided.items()
                  if value is not None and key not in accepted]
    if missing or unexpected:
        raise ValueError(f"operation {operation}: missing inputs={missing}; inapplicable inputs={unexpected}")
    fixed = {key: provided[key] for key in accepted}
    fixed["output_dir"] = output_dir
    options = {"library_paths": library_paths, "ion_mode": ion_mode, "offline": offline}
    misplaced = options.keys() & (parameters or {}).keys()
    if misplaced:
        raise ValueError(f"GNPS options must be top-level: {sorted(misplaced)}")
    options = {key: value for key, value in options.items() if value is not None}
    if options and operation != "library_search":
        raise ValueError("library_paths, ion_mode and offline apply only to library_search")
    fixed.update(options)
    return _dispatch("identification_gnps", fixed, parameters,
                     {"operation": operation, "remote_GNPS": False})


async def identification_sirius_tool(input_dir: str, output_dir: str,
                                      parameters: dict[str, Any] | None = None) -> str:
    return _dispatch("identification_sirius", {"input_dir": input_dir, "output_dir": output_dir}, parameters)


async def identification_cfmid_tool(input_dir: str, output_dir: str,
                                     parameters: dict[str, Any] | None = None) -> str:
    return _dispatch("identification_cfmid", {"input_dir": input_dir, "output_dir": output_dir}, parameters)


async def pathway_enrichment_ora_tool(
    input_dir: str,
    output_dir: str,
    backend: Literal["metaboanalyst_style", "clusterprofiler", "reactome"],
    database: Literal["kegg", "hmdb", "reactome", "biocyc"],
    parameters: dict[str, Any] | None = None,
) -> str:
    """ORA with explicit backend/database; parameters.annotation_candidates_dir binds full 03 to 04."""
    from src.mcp_server.registrations.pathway_enrichment import read_audit

    directory = resolve_run_dir(output_dir)
    audit = directory / "pathway_input_audit.json"
    if audit.exists() or audit.is_symlink():
        raise FileExistsError(audit)
    raw = _dispatch("pathway_enrichment_ora",
                     {"input_dir": input_dir, "output_dir": output_dir}, parameters,
                     {"backend": backend, "database": database})
    payload = json.loads(raw)
    if audit.exists() or (parameters or {}).get("annotation_candidates_dir"):
        payload["input_connection"] = read_audit(audit)
    return json.dumps(payload, ensure_ascii=False, allow_nan=False)


def register_preprocessing_frontdoors(mcp) -> None:
    for software, function in (("xcms", ms_preprocessing_xcms_tool),
                               ("mzmine", ms_preprocessing_mzmine_tool),
                               ("openms", ms_preprocessing_openms_tool)):
        name = f"ms_preprocessing_{software}"
        mcp.tool(name=name, description=f"[Category: data_preprocessing] 01 {software} existing full-software pipeline. parameters follow its real producer signature. B explicitly chooses or accepts reference values. Requires its actual R/CLI runtime. Registration does not prove readiness.")(function)


def register_identification_frontdoors(mcp) -> None:
    entries = (
        ("identification_gnps", identification_gnps_tool,
         "GNPS-owned operations: library_search (local R with at least one usable local spectral library), classical_network/FBMN (local Python GNPS-derived), annotation_propagation (local chemical-class propagation). library_paths, ion_mode and offline are top-level library_search options only. Never claims remote GNPS execution; actual external dependencies and input resources remain required."),
        ("identification_sirius", identification_sirius_tool,
         "Existing SIRIUS CLI formulas/fingerprints/classes/structures/summary pipeline. Actual SIRIUS executable and CSI:FingerID account/service required; no generic replacement."),
        ("identification_cfmid", identification_cfmid_tool,
         "Existing CFM-ID prediction/scoring producer using Docker or native executable; explicit candidate structures and real runtime/model files required."),
    )
    for name, function, description in entries:
        mcp.tool(name=name, description="[Category: library_matching] 04 " + description)(function)


def register_ora_frontdoor(mcp) -> None:
    mcp.tool(name="pathway_enrichment_ora", description="[Category: enrichment_analysis] 05 ORA single method script. Explicit backend/database pair: metaboanalyst_style/kegg, clusterprofiler/{kegg,hmdb,biocyc}, reactome/reactome. Retains each real producer's statistics, ID namespace, mapping, observed_universe and resource semantics. With full 03 statistics and 04 candidates, explicit pairwise directions and upstream selection support DA scores. For Impact vs raw P, use matching offline Reactome ORA and topology inputs and release. No backend substitution; missing resources do not prove a negative biological result.")(pathway_enrichment_ora_tool)
