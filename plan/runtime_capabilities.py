"""Observed executable capability facts for candidate filtering.

This module reports availability; it never scores scientific quality or chooses
the first candidate. Confirmed missing prerequisites are ``unavailable``;
unobserved model loading or input-dependent conditions remain ``unknown``.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from uuid import uuid4
from functools import lru_cache
from pathlib import Path
from subprocess import run as _run_metnormalizer_load_probe, run as _run_resource_probe, TimeoutExpired
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Capability:
    tool: str
    backend: str
    executable: str | None
    status: str  # available / unavailable / unknown
    reasons: tuple[str, ...] = ()
    execution_routes: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"tool": self.tool, "backend": self.backend,
                "executable": self.executable, "status": self.status,
                "reasons": list(self.reasons)}


def _binary(name: str, tool: str, backend: str) -> Capability:
    path = shutil.which(name)
    return Capability(tool, backend, path, "available" if path else "unavailable",
                      () if path else (f"{name} not found on PATH",))


def _r_package(tool: str, package: str) -> Capability:
    from src.platform_utils import resolve_rscript
    binary = resolve_rscript()
    roots = [Path(__file__).resolve().parents[1] / "rlib_B"]
    for key in ("MOA_R_LIBS", "MOA_RLIB_B", "R_LIBS_USER"):
        roots.extend(Path(p).expanduser() for p in os.environ.get(key, "").split(os.pathsep) if p)
    if binary:
        conda_lib = Path(binary).resolve().parents[1] / "lib" / "R" / "library"
        if conda_lib not in roots:
            roots.append(conda_lib)
    description = next((root / package / "DESCRIPTION" for root in roots
                        if (root / package / "DESCRIPTION").is_file()), None)
    if not binary:
        return Capability(tool, f"R/{package}", None, "unavailable", ("Rscript not observed",))
    return Capability(tool, f"R/{package}", binary, "unknown",
                      (f"package DESCRIPTION: {description}; loadability not tested",) if description
                      else (f"{package} package installation not observed",))


@lru_cache(maxsize=8)
def _metnormalizer_loadability(binary: str, library_prefix: str) -> tuple[str, tuple[str, ...]]:
    """Observe package loading once per actual R/library configuration, not a fit."""
    expression = (library_prefix + '\nif (!requireNamespace("MetNormalizer",quietly=TRUE)) '
                  'quit(status=2); cat(as.character(packageVersion("MetNormalizer")))')
    try:
        result = _run_metnormalizer_load_probe(
            [binary, '-e', expression], capture_output=True, text=True, timeout=10)
    except (OSError, TimeoutExpired):
        return 'unknown', ('R package load probe failed or timed out; correction not executed',)
    if result.returncode != 0:
        return 'unknown', (f'R package load probe exit={result.returncode}; Python fallback not probed; correction not executed',)
    versions = re.findall(r'\d+(?:\.\d+)+', result.stdout or '')
    version = versions[-1] if versions else 'unreported'
    return 'available', (f'MetNormalizer package load observed; version={version}; correction not executed',)


def _canonical_tool(tool: str, parameters: dict[str, Any] | None = None) -> str:
    from src.tool_catalog import CATALOG_ENTRIES

    name = str(tool or "")
    entry = next((entry for entry in CATALOG_ENTRIES if name == entry["keyword"]
                  or name in entry.get("mcp_tools", []) or name in entry.get("aliases", [])), None)
    if entry and entry.get("dispatch"):
        from src.tool_catalog import resolve_dispatch_route

        route = resolve_dispatch_route(entry, parameters, strict=False)
        return route["backend_tool"] if route else entry["keyword"]
    return entry["keyword"] if entry else name


def _missing_python_modules(modules: tuple[str, ...]) -> list[str]:
    missing = []
    for module in modules:
        try:
            found = importlib.util.find_spec(module)
        except (ImportError, ValueError):
            found = None
        if found is None:
            missing.append(module)
    return missing


def inspect_resources(tool: str, *, parameters: dict[str, Any] | None = None) -> Capability | None:
    """Observe concrete model/resource prerequisites without loading weights or running analysis.

    None means this tool has no additional resource probe here. Existing unrelated
    candidate rules remain unchanged. An observed file/package is not proof that a
    model can load or infer; such remaining conditions are reported as unknown.
    """
    from src.tool_catalog import CATALOG_ENTRIES, resolve_dispatch_route

    public_entry = next((entry for entry in CATALOG_ENTRIES
                         if tool == entry["keyword"] or tool in entry["mcp_tools"]), None)
    if public_entry and public_entry.get("dispatch"):
        route = resolve_dispatch_route(public_entry, parameters, strict=False)
        if route is None:
            explicit = any(key in (parameters or {})
                           for key in public_entry["dispatch"]["selector_parameters"])
            return Capability(tool, "explicit operation required", None,
                              "unavailable" if explicit else "unknown",
                              ("A supported explicit dispatch selection is required; no producer probed",))
    name = _canonical_tool(tool, parameters)
    parameters = dict(parameters or {})
    nested = parameters.pop("parameters", None)
    if isinstance(nested, dict):
        parameters = {**nested, **parameters}
    if name in {"pathway_enrichment_topology", "pathway_enrichment_network"}:
        backend = "Python/networkx reaction graph (Reactome SBML or tea KEGG KGML)"
        missing = _missing_python_modules(("networkx", "pandas"))
        if missing:
            return Capability(name, backend, None, "unavailable",
                              ("Missing Python dependencies: " + ", ".join(missing),))
        for key in ("archive_path", "manifest_path"):
            if parameters.get(key) and not Path(parameters[key]).is_file():
                return Capability(name, backend, None, "unavailable",
                                  (f"Explicit {key} does not exist: {parameters[key]}",))
        required = ("species", "pathway_id", "archive_path", "manifest_path")
        missing = [key for key in required if not parameters.get(key)]
        if missing:
            return Capability(name, backend, None, "unknown",
                              ("Explicit scientific/resource parameters required before execution: " +
                               ", ".join(missing) + "; no species or pathway inferred",))
        from src.tools.pathway_enrichment._reaction_graph import validate_resource_identity

        try:
            identity = validate_resource_identity(**{key: parameters[key] for key in required})
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return Capability(name, backend, None, "unavailable", (str(exc),))
        return Capability(name, backend, None, "unknown",
                          (f"Fixed resource identity verified: {identity['resource_id']} "
                           f"release={identity['release']}; selected model and analysis not executed",))
    if name in {
        "Cosine", "Jaccard", "Spectral entropy", "Spec2Vec", "MS2DeepScore", "MS-BERT", "BLINK",
        "library_match_cosine", "library_match_jaccard", "library_match_spectral_entropy",
        "library_match_spec2vec", "library_match_ms2deepscore", "library_match_msbert", "library_match_blink",
    }:
        return Capability(name, "retired", None, "unavailable",
                          ("Library matching implementation retired (已迁出)",))
    if name == "SIRIUS":
        from src.tools.identification._de_novo import _find_sirius

        executable = _find_sirius(parameters.get("sirius_bin"))
        return Capability(name, "SIRIUS CLI", executable, "unknown" if executable else "unavailable",
                          ("Launcher version observed; login, service and annotation not tested",) if executable
                          else ("No startable SIRIUS launcher found by the producer resolver",))
    if name == "CFM-ID":
        from src.tools.identification._cfmid_runtime import (
            CFMIDResolveError,
            CFMIDRuntimeUnconfirmed,
            resolve_runtime,
        )

        candidate_csv = parameters.get("candidate_csv")
        if candidate_csv and not os.path.isfile(candidate_csv):
            return Capability(name, "Docker/native CFM-ID", None, "unavailable",
                              (f"CFM-ID candidate_csv does not exist: {candidate_csv}",))
        ionization = parameters.get("ionization", "[M+H]+")
        # Same resolver as the producer, fed this module's bounded probe and PATH
        # lookup; an observed backend/model is a prerequisite, not proof that
        # cfm-id loaded the model or produced any ranking.
        def _probe(command, **kwargs):
            return _run_resource_probe(command, **{**kwargs, "text": True, "timeout": 5})

        try:
            runtime = resolve_runtime(ionization, run=_probe, which=shutil.which)
        except CFMIDRuntimeUnconfirmed as exc:
            return Capability(name, "Docker/native CFM-ID", None, "unknown",
                              (f"CFM-ID runtime not confirmed: {exc}; annotation not executed",))
        except CFMIDResolveError as exc:
            reasons = tuple(f"CFM-ID runtime unavailable: {line.strip()}"
                            for line in str(exc).splitlines()[1:] if line.strip())
            return Capability(name, "Docker/native CFM-ID", None, "unavailable",
                              reasons or (str(exc),))
        reason = (f"{runtime.backend} prerequisite observed ({runtime.label}); "
                  f"ionization={ionization}, model={runtime.model_dir or runtime.param_output}; "
                  "candidate structures and annotation not tested")
        return Capability(name, "Docker/native CFM-ID", runtime.executable, "unknown", (reason,))
    if name in {"KEGG", "Reactome", "MetaboAnalyst"}:
        from src.tools.pathway_enrichment import _database_ora as producer

        key = "reactome_pathway_tsv" if name == "Reactome" else "compound_pathway_tsv"
        explicit = parameters.get(key)
        if explicit and not Path(explicit).is_file():
            return Capability(name, "fixed pathway mapping", None, "unavailable",
                              (f"Explicit mapping does not exist: {key}={explicit}",))
        try:
            if name == "Reactome":
                if not explicit and parameters.get("use_online", True):
                    return Capability(name, "Reactome official service", None, "unknown",
                                      ("Online resource availability and analysis not probed",))
                mapping = producer._resolve_db_mapping_tsv("reactome", explicit)
                if mapping is not None:
                    from src.tools.shared.pathway_resources import validate_reactome_mapping
                    validate_reactome_mapping(mapping, parameters.get("species", "Homo sapiens"), producer._DB_FILE_DIR)
            else:
                mapping = producer._resolve_compound_pathway_tsv(explicit)
        except (OSError, ValueError) as exc:
            return Capability(name, "fixed pathway mapping", None, "unavailable", (str(exc),))
        if mapping is None:
            return Capability(name, "fixed pathway mapping", None, "unavailable",
                              (f"Required fixed pathway mapping not found: {key}",))
        if name == "MetaboAnalyst":
            missing = _missing_python_modules(("numpy", "pandas", "scipy"))
            return Capability(name, "Python ORA", None, "unavailable" if missing else "unknown",
                              ("Missing Python dependencies: " + ", ".join(missing),) if missing
                              else (f"Mapping observed: {mapping}; input namespace, background and analysis not tested",))
        return _r_package(name, "clusterProfiler")
    if name in {"HMDB", "BioCyc"}:
        from src.tools.pathway_enrichment._database_ora import _resolve_db_mapping_tsv, _DB_FILE_DIR

        database = name.lower()
        explicit = parameters.get(f"{database}_pathway_tsv")
        try:
            mapping = _resolve_db_mapping_tsv(database, explicit)
        except FileNotFoundError as exc:
            return Capability(name, "local pathway mapping", None, "unavailable", (str(exc),))
        if mapping is None:
            return Capability(name, "local pathway mapping", None, "unavailable",
                              (f"Missing {database}_pathway_tsv: {Path(_DB_FILE_DIR) / (database + '_pathway.tsv')}",))
        from src.tools.pathway_enrichment import _database_ora as producer

        try:
            executable = producer._get_rscript()
        except FileNotFoundError as exc:
            return Capability(name, "R/clusterProfiler", None, "unavailable", (str(exc),))
        expression = (producer._r_libpaths_prefix() +
                      '\nif (!requireNamespace("clusterProfiler", quietly=TRUE)) quit(status=2)')
        try:
            result = _run_resource_probe([executable, "-e", expression],
                                         capture_output=True, text=True, timeout=5)
        except (OSError, TimeoutExpired) as exc:
            return Capability(name, "R/clusterProfiler", executable, "unknown",
                              (f"Mapping observed: {mapping}; package probe incomplete: {type(exc).__name__}; ORA not tested",))
        if result.returncode:
            return Capability(name, "R/clusterProfiler", executable, "unavailable",
                              (f"clusterProfiler package load failed (exit={result.returncode}); mapping={mapping}",))
        return Capability(name, "R/clusterProfiler", executable, "unknown",
                          (f"Mapping and R/clusterProfiler load observed: {mapping}; input identifiers and ORA not tested",))
    if name in {"mummichog", "pathway_enrichment_mummichog"}:
        missing = _missing_python_modules(("numpy", "pandas", "scipy"))
        if missing:
            return Capability(name, "Python/mummichog", None, "unavailable",
                              ("Missing Python dependencies: " + ", ".join(missing),))
        cli = shutil.which("mummichog")
        if cli or not _missing_python_modules(("mummichog",)):
            return Capability(name, "official mummichog", cli, "unknown",
                              ("Official entry observed; CLI execution and its pathway resources not tested",))
        # The producer's documented internal algorithm needs this fixed local map.
        # Input-specific KEGG IDs are deliberately checked later at the read boundary.
        mapping = Path(__file__).resolve().parents[1] / "database_file/compound_pathway.tsv"
        if not mapping.is_file():
            return Capability(name, "Python/mummichog equivalent", None, "unavailable",
                              (f"Official mummichog entry absent and fixed pathway mapping missing: {mapping}",))
        return Capability(name, "Python/mummichog equivalent", None, "unknown",
                          (f"Fixed mapping observed: {mapping}; input KEGG mapping and analysis not tested",))
    return None


_OPENMS_BINARIES = ("PeakPickerHiRes", "FileConverter", "FeatureFinderMetabo",
                    "MapAlignerPoseClustering", "FeatureLinkerUnlabeledQT", "TextExporter")
_R_PACKAGE_LOAD_TIMEOUT_SECONDS = 45
_XCMS_LOAD_TIMEOUT_SECONDS = 90
_R_LIBRARY_PATHS_BEGIN = "__MOA_R_LIBRARY_PATHS_BEGIN__"
_R_LIBRARY_PATHS_END = "__MOA_R_LIBRARY_PATHS_END__"


def _probe(command: list[str], *, timeout: float = 5.0, env: dict[str, str] | None = None):
    """Run a bounded, read-only version/help or resource-inspection command."""
    kwargs = {"capture_output": True, "text": True, "timeout": timeout}
    if env is not None:
        kwargs["env"] = env
    try:
        return _run_resource_probe(command, **kwargs), None
    except (OSError, TimeoutExpired) as exc:
        return None, f"probe could not complete: {type(exc).__name__}"


def _docker_image_capability(tool: str, image: str, *, backend: str) -> Capability:
    docker = shutil.which("docker")
    if not docker:
        return Capability(tool, backend, None, "unavailable", ("docker executable not found on PATH",))
    info, error = _probe([docker, "info", "--format", "{{.ServerVersion}}"])
    if error or info is None or info.returncode != 0:
        detail = error or (info.stderr or "docker daemon did not respond").strip()
        return Capability(tool, backend, docker, "unknown", (f"Docker daemon not verified: {detail[:240]}",))
    inspected, error = _probe([docker, "image", "inspect", image])
    if error:
        return Capability(tool, backend, docker, "unknown", (f"Docker image probe inconclusive: {error}",))
    if inspected is None or inspected.returncode != 0:
        return Capability(tool, backend, docker, "unavailable",
                          (f"Docker daemon available; image not present: {image}; no pull attempted",))
    return Capability(tool, backend, docker, "available",
                      (f"Docker daemon and image observed: {image}; input-specific compatibility not tested",))


def _msconvert_capability(tool: str, execution_mode: str | None = None) -> Capability:
    from src.platform_utils import resolve_msconvert

    local = resolve_msconvert() if execution_mode != "docker" else None
    routes: list[dict[str, Any]] = []
    if local:
        result, error = _probe([local, "--help"], timeout=8.0)
        if not error and result is not None and result.returncode == 0:
            routes.append({"mode": "local", "status": "available", "executable": os.path.realpath(local),
                           "reasons": ["help probe succeeded; RAW reader compatibility not tested"]})
        else:
            reason = error or ((result.stderr or result.stdout or "help probe returned nonzero").strip()[:240]
                               if result is not None else "help probe did not return")
            local_unknown = f"binary found but executable probe is inconclusive: {reason}"
            routes.append({"mode": "local", "status": "unknown", "executable": os.path.realpath(local),
                           "reasons": [local_unknown]})
    else:
        routes.append({"mode": "local", "status": "unavailable", "executable": None,
                       "reasons": ["msconvert executable not observed"]})

    docker = (_docker_image_capability(
        tool, "chambm/pwiz-skyline-i-agree-to-the-vendor-licenses:latest",
        backend="Docker msconvert",
    ) if execution_mode != "local" else Capability(tool, "Docker msconvert", None, "unavailable",
        ("Route not selected for this call",)))
    routes.append({"mode": "docker", "status": docker.status, "executable": docker.executable,
                   "image": "chambm/pwiz-skyline-i-agree-to-the-vendor-licenses:latest",
                   "reasons": list(docker.reasons)})
    import hashlib
    import json
    for route in routes:
        route["route_fingerprint"] = hashlib.sha256(json.dumps(
            {key: route.get(key) for key in ("mode", "executable", "image")},
            sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    # The converter runs the local binary whenever present. A Docker image
    # cannot prove that the local binary passed its launch check.
    status = routes[0]["status"] if local or execution_mode == "local" else docker.status
    return Capability(tool, "msconvert execution routes", None, status,
                      tuple(reason for route in routes for reason in route["reasons"]),
                      execution_routes=tuple(routes))


def _openms_capability(tool: str, parameters: dict | None = None) -> Capability:
    from src.tools.ms_preprocessing.openms import _resolve_openms_binary
    directory = (parameters or {}).get("openms_path", "")
    binaries = {}
    statuses = []
    reasons = []
    openms_env = dict(os.environ)
    openms_env.setdefault("OPENMS_DISABLE_UPDATE_CHECK", "ON")
    for binary in _OPENMS_BINARIES:
        executable = _resolve_openms_binary(binary, directory)
        executable = shutil.which(executable) if not os.path.isabs(executable) else executable
        if not executable or not os.path.isfile(executable):
            statuses.append("unavailable")
            reasons.append(f"{binary} executable not observed in the configured execution path")
            continue
        binaries[binary] = os.path.abspath(executable)
        result, error = _probe([executable, "--help"], timeout=25, env=openms_env)
        statuses.append("available" if result is not None and result.returncode == 0 else "unknown")
        if error:
            reasons.append(f"{binary}: {error}")
    status = "unavailable" if "unavailable" in statuses else "unknown" if "unknown" in statuses else "available"
    return Capability(tool, "OpenMS native", next(iter(binaries.values()), None), status,
        tuple(reasons) + ("Startup observation only; no input conversion performed",),
        execution_routes=({"mode": "native", "status": status, "binaries": binaries},))


def _probe_r_package(tool: str, package: str) -> Capability:
    from src.tools.shared.runtime_helpers import _find_rscript, _r_libpaths_prefix, _resolve_r_libs
    try:
        binary = _find_rscript()
    except FileNotFoundError as exc:
        return Capability(tool, f"R/{package}", None, "unavailable", (str(exc),))
    import json
    expression = (
        _r_libpaths_prefix()
        + '\ncat("' + _R_LIBRARY_PATHS_BEGIN + '\\n", paste(.libPaths(), collapse="\\n"), '
        + '"\\n' + _R_LIBRARY_PATHS_END + '\\n", sep="")'
        + '\nif (!requireNamespace(' + json.dumps(package) + ',quietly=TRUE)) quit(status=42)'
    )
    timeout = _XCMS_LOAD_TIMEOUT_SECONDS if package.casefold() == "xcms" else _R_PACKAGE_LOAD_TIMEOUT_SECONDS
    result, error = _probe([binary, "-e", expression], timeout=timeout)
    status = ("unknown" if error or result is None else "available" if result.returncode == 0
              else "unavailable" if result.returncode == 42 else "unknown")
    reasons = ((error or "R package load result not available",) if result is None else
               (f"{package} namespace load exit={result.returncode}; no analysis executed",))
    library_paths = _resolve_r_libs()
    if result is not None and result.stdout and _R_LIBRARY_PATHS_BEGIN in result.stdout:
        observed_paths = result.stdout.split(_R_LIBRARY_PATHS_BEGIN, 1)[1].split(
            _R_LIBRARY_PATHS_END, 1)[0]
        library_paths = [path.strip() for path in observed_paths.splitlines() if path.strip()]
    return Capability(tool, f"R/{package}", binary, status, reasons,
        execution_routes=({"mode": "r", "executable": binary, "status": status,
                           "library_paths": library_paths},))


_ROPLS_SUPERVISED_TOOLS = {
    "statistics_supervised_pls_da",
    "statistics_supervised_opls_da",
    "statistics_validation_plsda_fold",
}


def inspect_tool(tool: str, *, mzmine_user: str | None = None, detailed: bool = False,
                 parameters: dict[str, Any] | None = None) -> Capability:
    name = _canonical_tool(tool, parameters)
    # Extra dependency checks are opt-in for Web diagnostics. Keep planning lightweight.
    resource_tool = {"identification_sirius": "SIRIUS", "identification_cfmid": "CFM-ID"}.get(name, tool) if detailed else tool
    resource = inspect_resources(resource_tool, parameters=parameters)
    parameters = dict(parameters or {})
    nested = parameters.pop("parameters", None)
    if isinstance(nested, dict):
        parameters = {**nested, **parameters}
    if resource is not None:
        return resource
    if detailed:
        if name.startswith("R/"):
            return _probe_r_package(name, name[2:])
        if name in {"ms_preprocessing_xcms", "XCMS", "XCMS-Centwave", "data_preprocessing_xcms"}:
            return _probe_r_package(name, "xcms")
        if name in _ROPLS_SUPERVISED_TOOLS:
            return _probe_r_package(name, "ropls")
        if name in {"ms_preprocessing_openms", "OpenMS-FeatureFinder"}:
            return _openms_capability(name, parameters)
        if name in {"msconvert", "ProteoWizard"}:
            return _msconvert_capability(name, parameters.get("execution_mode"))
    if name == "ThermoRawFileParser":
        from src.platform_utils import resolve_thermo_rawfile_parser

        path = resolve_thermo_rawfile_parser()
        failure = ("MOA_THERMO_RAW_FILE_PARSER_PATH 指定的启动程序不存在或不可直接执行"
                   if os.environ.get("MOA_THERMO_RAW_FILE_PARSER_PATH", "").strip()
                   else "ThermoRawFileParser launcher not found or not executable")
        return Capability(name, "ThermoRawFileParser launcher", path,
                          "available" if path else "unavailable", () if path else (failure,))
    if name in {"msconvert", "ProteoWizard"}:
        from src.platform_utils import resolve_msconvert
        path = resolve_msconvert()
        local = Capability(name, "local msconvert", path,
                           "available" if path else "unavailable",
                           () if path else ("native msconvert not found",))
        docker = _binary("docker", name, "docker msconvert")
        if local.status == "available":
            return local
        if docker.status == "available":
            return Capability(name, "docker msconvert", docker.executable, "unknown",
                              ("Docker image existence and vendor-license image are not probed here",))
        return Capability(name, "msconvert", None, "unavailable", local.reasons + docker.reasons)
    if "mzmine" in name.casefold():
        from src.tools.ms_preprocessing.mzmine import _resolve_mzmine_binary

        try:
            launcher = shutil.which(_resolve_mzmine_binary(parameters.get("mzmine_path") or "mzmine"))
        except ValueError as exc:
            return Capability(name, "MZmine launcher", None, "unavailable", (str(exc),))
        if not launcher:
            return Capability(name, "MZmine launcher", None, "unavailable", ("MZmine launcher not found",))
        user_path = mzmine_user or parameters.get("mzmine_user") or os.environ.get("MZMINE_USER_FILE")
        if user_path and not os.path.isfile(user_path):
            return Capability(name, "MZmine launcher", launcher, "unavailable", ("configured mzuser file missing",))
        return Capability(name, "MZmine launcher", launcher, "unknown",
                          ("Version probe and headless batch/license acceptance require a bounded probe",))
    if name in {"ms_preprocessing_xcms", "XCMS", "XCMS-Centwave", "data_preprocessing_xcms"}:
        return _r_package(name, "xcms")
    if name in _ROPLS_SUPERVISED_TOOLS:
        return _r_package(name, "ropls")
    if name in {"ms_preprocessing_openms", "OpenMS-FeatureFinder"}:
        binaries = _OPENMS_BINARIES
        directory = parameters.get("openms_path") or ""
        missing = [binary for binary in binaries
                   if not ((directory and os.access(Path(directory) / binary, os.X_OK))
                           or (not directory and shutil.which(binary)))]
        return Capability(name, "OpenMS complete pipeline", None,
                          "unavailable" if missing else "unknown",
                          ("Missing OpenMS executables: " + ", ".join(missing),) if missing
                          else ("Complete OpenMS binary chain observed; pipeline not executed",))
    if name == "SIMCA":
        return _r_package(name, "ropls")
    if name == "mixOmics":
        return _r_package(name, "mixOmics")
    if name == "MetNormalizer":
        from src.tools.shared.runtime_helpers import _find_rscript, _r_libpaths_prefix
        try:
            binary = _find_rscript()
        except (FileNotFoundError, RuntimeError):
            return Capability(name, "R/MetNormalizer", None, "unknown",
                              ("Rscript not resolved; Python fallback not probed",))
        status, reasons = _metnormalizer_loadability(binary, _r_libpaths_prefix())
        return Capability(name, "R/MetNormalizer", binary, status, reasons)
    if (name in {"scikit-learn", "kNN", "PCA", "FBMN"}
            or (detailed and name == "statistics_unsupervised_pca")):
        modules = ("numpy", "pandas", "scipy") if name == "FBMN" else ("numpy", "pandas", "sklearn")
        missing = [module for module in modules if importlib.util.find_spec(module) is None]
        return Capability(name, "Python/MCP", None, "unavailable" if missing else "available",
                          ("Tool-specific runtime/asset contract is checked at execution",))
    return Capability(name, "unknown", None, "unknown", ("No runtime capability probe registered",))


def inspect_runtime_candidates(candidates: list[str], **kwargs: Any) -> list[dict[str, Any]]:
    """Detailed observations for one diagnostic request, separate from plan validation."""
    snapshot = uuid4().hex
    rows = []
    for candidate in candidates:
        result = inspect_tool(candidate, detailed=True, **kwargs)
        rows.append({
            **result.to_dict(),
            "execution_routes": [dict(route) for route in result.execution_routes],
            "runtime_snapshot_id": snapshot,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "check_scope": "launcher/help/dependency observation; input-specific execution not performed",
        })
    return rows
