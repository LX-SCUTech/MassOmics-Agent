"""Observed executable capability facts for candidate filtering.

This module reports availability; it never scores scientific quality or chooses
the first candidate. Observed missing executables are ``unavailable``; untested
asset, service and input-specific prerequisites remain ``unknown``.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from functools import wraps
from contextvars import ContextVar
from contextlib import contextmanager
from uuid import uuid4
from pathlib import Path
from subprocess import run as _run_metnormalizer_load_probe, TimeoutExpired
from dataclasses import dataclass, field
from typing import Any


_R_PACKAGE_LOAD_TIMEOUT_SECONDS = 10
_XCMS_LOAD_TIMEOUT_SECONDS = 30
_R_LIBRARY_PATHS_BEGIN = "__MOA_R_LIBRARY_PATHS_BEGIN__"
_R_LIBRARY_PATHS_END = "__MOA_R_LIBRARY_PATHS_END__"


@dataclass(frozen=True)
class Capability:
    tool: str
    backend: str
    executable: str | None
    status: str  # available / unavailable / unknown
    reasons: tuple[str, ...] = ()
    observed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    execution_routes: tuple[dict[str, Any], ...] = ()
    runtime_snapshot_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"tool": self.tool, "backend": self.backend,
                "executable": self.executable, "status": self.status,
                "reasons": list(self.reasons),
                "execution_routes": [dict(route) for route in self.execution_routes],
                "runtime_snapshot_id": self.runtime_snapshot_id,
                "observed_at": self.observed_at,
                "check_scope": "launcher/help/dependency observation; input-specific execution not performed"}


def _binary(name: str, tool: str, backend: str) -> Capability:
    path = shutil.which(name)
    return Capability(tool, backend, path, "available" if path else "unavailable",
                      () if path else (f"{name} not found on PATH",))


def _probe(command: list[str], *, timeout: float = 5.0):
    """Run a bounded, read-only version/help or resource-inspection command."""
    try:
        return _run_metnormalizer_load_probe(
            command, capture_output=True, text=True, timeout=timeout,
        ), None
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
    configured = os.environ.get("MOA_MSCONVERT_PATH", "").strip()
    local = configured if configured and os.path.isfile(configured) and os.access(configured, os.X_OK) else None
    local = (local or shutil.which("msconvert")) if execution_mode != "docker" else None
    routes: list[dict[str, Any]] = []
    local_unknown = None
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
    statuses = {route["status"] for route in routes}
    status = "available" if "available" in statuses else "unknown" if "unknown" in statuses else "unavailable"
    return Capability(tool, "msconvert execution routes", None, status,
                      tuple(reason for route in routes for reason in route["reasons"]),
                      execution_routes=tuple(routes))


OPENMS_DEPENDENCIES = {
    "OpenMS FileConverter": ("FileConverter",),
    "OpenMS-PeakPicking": ("PeakPickerHiRes", "FileConverter"),
    "OpenMS-FeatureFinderMetabo": ("FeatureFinderMetabo", "TextExporter"),
    "OpenMS-IsotopeTools": ("MetaboliteAdductDecharger", "TextExporter"),
    "OpenMS-PeakGroup": ("MapAlignerPoseClustering", "FeatureLinkerUnlabeled", "TextExporter"),
    "data_preprocessing_openms": ("PeakPickerHiRes", "FileConverter", "FeatureFinderMetabo",
                                  "MapAlignerPoseClustering", "FeatureLinkerUnlabeled", "TextExporter"),
}


def _openms_capability(tool: str, parameters: dict | None = None) -> Capability:
    from src.tools.OpenMS import _resolve_openms_binary
    directory = (parameters or {}).get("openms_path", "")
    binaries = {}
    statuses = []
    reasons = []
    for binary in OPENMS_DEPENDENCIES[tool]:
        executable = _resolve_openms_binary(binary, directory)
        executable = shutil.which(executable) if not os.path.isabs(executable) else executable
        if not executable or not os.path.isfile(executable):
            statuses.append("unavailable")
            reasons.append(f"{binary} executable not observed in the configured execution path")
            continue
        binaries[binary] = os.path.abspath(executable)
        result, error = _probe([executable, "--help"], timeout=8)
        statuses.append("available" if result is not None and result.returncode == 0 else "unknown")
        if error:
            reasons.append(f"{binary}: {error}")
    status = "unavailable" if "unavailable" in statuses else "unknown" if "unknown" in statuses else "available"
    return Capability(tool, "OpenMS native", next(iter(binaries.values()), None), status,
        tuple(reasons) + ("Startup observation only; no input conversion performed",),
        execution_routes=({"mode": "native", "status": status, "binaries": binaries},))


def _r_package(tool: str, package: str) -> Capability:
    from src.tools._shared import _find_rscript, _r_libpaths_prefix, _resolve_r_libs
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


def _inspect_tool(tool: str, *, mzmine_user: str | None = None,
                  parameters: dict[str, Any] | None = None) -> Capability:
    name = str(tool or "")
    from src.tool_catalog import CATALOG_ENTRIES
    entry = next((entry for entry in CATALOG_ENTRIES if name in entry.get("mcp_tools", [])
                  or name in entry.get("aliases", [])), None)
    if entry:
        name = entry["keyword"]
    if name.startswith("R/"):
        return _r_package(name, name[2:])
    if name == "ThermoRawFileParser":
        from agent_c.compat.platform_utils import is_thermo_rawfile_parser_runnable, resolve_thermo_rawfile_parser
        executable = resolve_thermo_rawfile_parser()
        runnable = is_thermo_rawfile_parser_runnable(executable)
        status = "available" if runnable else "unavailable" if not executable else "unknown"
        return Capability(name, "ThermoRawFileParser launcher", executable, status,
                          () if runnable else ("resolved launcher is not confirmed executable by the conversion path",))
    if name == "Rscript":
        from src.tools._shared import _find_rscript, _resolve_r_libs
        try:
            executable = _find_rscript()
        except FileNotFoundError as exc:
            return Capability(name, "Rscript", None, "unavailable", (str(exc),))
        return Capability(name, "Rscript", executable, "available",
                          ("Resolved through the shared production helper",),
                          execution_routes=({"mode": "r", "status": "available", "executable": executable,
                                            "library_paths": _resolve_r_libs()},))
    if name in {"msconvert", "ProteoWizard"}:
        return _msconvert_capability(name, (parameters or {}).get("execution_mode"))
    if name == "data_transformation_proteowizard_batch":
        return _msconvert_capability(name, (parameters or {}).get("execution_mode"))
    if name in OPENMS_DEPENDENCIES:
        return _openms_capability(name, parameters)
    if name in {"CAMERA", "RAMClustR", "mzAnnotation", "WaveICA", "WaveICA2.0"}:
        return _r_package(name, name)
    if "mzmine" in name.casefold():
        from src.tools.MZmine import _resolve_mzmine_binary
        try:
            launcher = _resolve_mzmine_binary((parameters or {}).get("mzmine_path", "mzmine"))
        except ValueError as exc:
            return Capability(name, "MZmine launcher", None, "unavailable", (str(exc),))
        launcher = (shutil.which(launcher) if launcher and not os.path.isabs(launcher) else launcher)
        launcher = launcher if launcher and os.path.isfile(launcher) and os.access(launcher, os.X_OK) else None
        if not launcher:
            return Capability(name, "MZmine launcher", None, "unavailable", ("MZmine launcher not found",))
        user_path = mzmine_user or (parameters or {}).get("mzmine_user") or os.environ.get("MZMINE_USER_FILE")
        if user_path and not os.path.isfile(user_path):
            return Capability(name, "MZmine launcher", launcher, "unavailable", ("configured mzuser file missing",))
        return Capability(name, "MZmine launcher", launcher, "unknown",
                          ("Version probe and headless batch/license acceptance require a bounded probe",))
    if name.startswith("XCMS") or name in {"XCMS", "data_preprocessing_xcms"}:
        return _r_package(name, "xcms")
    if name == "SIMCA":
        return _r_package(name, "ropls")
    if name == "mixOmics":
        return _r_package(name, "mixOmics")
    if name == "PCAtest":
        return _r_package(name, "PCAtest")
    if name == "MetNormalizer":
        from src.tools._shared import _find_rscript, _r_libpaths_prefix
        try:
            binary = _find_rscript()
        except (FileNotFoundError, RuntimeError):
            return Capability(name, "R/MetNormalizer", None, "unknown",
                              ("Rscript not resolved; Python fallback not probed",))
        status, reasons = _metnormalizer_loadability(binary, _r_libpaths_prefix())
        return Capability(name, "R/MetNormalizer", binary, status, reasons)
    if name == "SIRIUS":
        binary = os.environ.get("SIRIUS_BIN") or os.environ.get("SIRIUS_EXE") or shutil.which("sirius")
        if not binary:
            sibling = Path(sys.executable).resolve().parent / "sirius"
            binary = str(sibling) if sibling.is_file() else None
        return Capability(name, "SIRIUS local formula / CSI:FingerID service", binary, "unknown",
                          (("Launcher observed; startup not validated" if binary else "Launcher not observed; alternative installation may exist"),
                           "Local formula and online structure are separate; network/account/license not probed"))
    if name in {"CFM-ID", "DeepMASS"}:
        image = ("wishartlab/cfmid:latest" if name == "CFM-ID" else
                 os.environ.get("DEEPMASS_IMAGE", "deepmass2:test"))
        observation = _docker_image_capability(name, image, backend=f"Docker/{name}")
        requirements = ("Requires feature-aligned candidate CSV, observed ionization/adduct, top_k and timeout; no candidate generation implied"
                        if name == "CFM-ID" else
                        "Requires actual model/database directories; model loading and mode support not yet validated")
        if name == "DeepMASS":
            try:
                from src.tools.step11_de_novo_identification import _resolve_deepmass_dir
                model_dir = _resolve_deepmass_dir("DEEPMASS_MODEL_DIR", "DeepMASS/model", "models/deepmass/model")
                data_dir = _resolve_deepmass_dir("DEEPMASS_DATA_DIR", "DeepMASS/data", "models/deepmass/data")
            except FileNotFoundError as exc:
                return Capability(name, observation.backend, observation.executable, "unavailable",
                                  observation.reasons + (str(exc), requirements),
                                  execution_routes=({"mode": "docker", "status": observation.status,
                                                    "executable": observation.executable, "image": image},))
            requirements += f"; model_dir={model_dir}; data_dir={data_dir}"
        return Capability(name, observation.backend, observation.executable,
                          "unavailable" if observation.status == "unavailable" else "unknown",
                          observation.reasons + (requirements, "Structure route not executed",),
                          execution_routes=({"mode": "docker", "status": observation.status,
                                            "executable": observation.executable, "image": image},))
    if name in {"Spec2Vec", "MS2DeepScore", "BLINK", "MS-BERT"}:
        module = {"Spec2Vec": "spec2vec", "MS2DeepScore": "ms2deepscore", "BLINK": "blink", "MS-BERT": "torch"}[name]
        installed = importlib.util.find_spec(module) is not None
        return Capability(name, f"Python/{name}", sys.executable, "unknown",
                          (f"{module} module {'observed' if installed else 'not observed'}; pretrained assets and loadability not validated",
                           "Classic fallback is not evidence that this model ran; inspect result mode and audit"))
    if name in {"scikit-learn", "kNN", "PCA", "Cosine", "Jaccard", "Spectral entropy", "FBMN"}:
        modules = ("numpy", "pandas", "scipy") if name in {"Cosine", "Jaccard", "Spectral entropy", "FBMN"} else ("numpy", "pandas", "sklearn")
        missing = [module for module in modules if importlib.util.find_spec(module) is None]
        return Capability(name, "Python/MCP", None, "unavailable" if missing else "available",
                          ((f"Missing Python modules: {', '.join(missing)}" if missing else
                            "Local implementation dependencies observed; input/asset contract checked at execution"),))
    return Capability(name, "unverified execution dependencies", sys.executable, "unknown",
                      ("No complete runtime probe registered for this MCP identity; Python launcher alone does not prove its R/binary/model/service prerequisites",))


def dependency_manifest() -> dict[str, dict[str, Any]]:
    """Enumerate every registered MCP, explicitly separating gaps from proof."""
    from src.tool_registry import get_tool_registry
    from src.tool_catalog import CATALOG_ENTRIES
    by_mcp = {mcp: entry for entry in CATALOG_ENTRIES for mcp in entry.get("mcp_tools", [])}
    rows = {}
    for mcp, registered in get_tool_registry().items():
        entry = by_mcp.get(mcp) or {}
        name = entry.get("keyword", mcp)
        if name in {"ProteoWizard", "msconvert", "data_transformation_proteowizard_batch"}:
            dependency = {"category": "local_binary/docker", "requirements": ["msconvert or Docker daemon and local ProteoWizard image"]}
        elif name in OPENMS_DEPENDENCIES:
            dependency = {"category": "local_binary", "requirements": list(OPENMS_DEPENDENCIES[name])}
        elif "mzmine" in name.casefold():
            dependency = {"category": "local_binary/license", "requirements": ["MZmine distribution launcher", "headless license/user configuration"]}
        elif name in {"XCMS-Centwave", "SIMCA", "mixOmics", "PCAtest", "MetNormalizer"}:
            dependency = {"category": "R", "requirements": ["resolved Rscript and actual package load using shared R library paths"]}
        elif name == "ThermoRawFileParser":
            dependency = {"category": "local_binary", "requirements": ["ThermoRawFileParser executable"]}
        elif name in {"CFM-ID", "DeepMASS"}:
            dependency = {"category": "docker/assets", "requirements": ["Docker daemon and local image", "tool-specific models/database/input resources"]}
        elif name in {"SIRIUS", "CSU-MS2"}:
            dependency = {"category": "binary/service", "requirements": ["launcher and tool-specific endpoint/license/account; not fully probed"]}
        elif name in {"Spec2Vec", "MS2DeepScore", "BLINK", "MS-BERT", "PeakOnly"}:
            dependency = {"category": "Python/assets", "requirements": ["actual execution Python modules and required model assets"]}
        else:
            dependency = {"category": "mixed/unverified", "requirements": ["MCP Python implementation; complete per-tool dependencies not yet probed"],
                          "gap": "No complete probe: must remain unknown"}
        rows[mcp] = {"canonical": name, "mcp_tool": mcp,
                     "registered_category": registered.get("category", "unknown"), **dependency}
    return rows


def inspect_candidates(candidates: list[str], **kwargs: Any) -> list[dict[str, Any]]:
    with runtime_scope():
        return [inspect_tool(candidate, **kwargs).to_dict() for candidate in candidates]


_snapshot: ContextVar[dict[str, Any] | None] = ContextVar("runtime_snapshot", default=None)


@contextmanager
def runtime_scope():
    """Share observations within one request; never cache across requests."""
    current = _snapshot.get()
    if current is not None:
        yield current
        return
    snapshot = {"id": uuid4().hex, "facts": {}}
    token = _snapshot.set(snapshot)
    try:
        yield snapshot
    finally:
        _snapshot.reset(token)


def scoped_runtime(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with runtime_scope():
            return function(*args, **kwargs)
    return wrapped


def inspect_tool(tool: str, *, mzmine_user: str | None = None,
                 parameters: dict[str, Any] | None = None) -> Capability:
    from src.tool_catalog import CATALOG_ENTRIES
    name = str(tool or "")
    entry = next((entry for entry in CATALOG_ENTRIES
                  if name in [entry["keyword"], *entry.get("mcp_tools", []), *entry.get("aliases", [])]), None)
    canonical = entry["keyword"] if entry else name
    import json
    environment_keys = {
        "PATH", "CONDA_PREFIX", "R_B_SCRIPT", "R_LIBS_USER", "MOA_R_LIBS", "MOA_RLIB_B",
        "MOA_MSCONVERT_PATH", "MOA_THERMO_RAW_FILE_PARSER_PATH", "OPENMS_PATH",
        "MZMINE_PATH", "MZMINE_USER_FILE", "SIRIUS_BIN", "SIRIUS_EXE",
        "DEEPMASS_IMAGE", "DEEPMASS_MODEL_DIR", "DEEPMASS_DATA_DIR",
        "MOA_BLINK_POS_MODEL", "MOA_BLINK_NEG_MODEL",
    }
    environment = tuple((key, os.environ.get(key, "")) for key in sorted(environment_keys))
    runtime_parameters = {key: value for key, value in (parameters or {}).items()
                          if key in {"execution_mode", "openms_path", "mzmine_path", "mzmine_user",
                                     "model_path", "model_dir", "database_dir", "python_path", "engine"}}
    key = (canonical, sys.executable, environment, mzmine_user,
           json.dumps(runtime_parameters, sort_keys=True, default=str))
    snapshot = _snapshot.get()
    if snapshot is not None and key in snapshot["facts"]:
        return snapshot["facts"][key]
    observed = _inspect_tool(canonical, mzmine_user=mzmine_user, parameters=parameters)
    if snapshot is not None:
        from dataclasses import replace
        observed = replace(observed, runtime_snapshot_id=snapshot["id"])
        snapshot["facts"][key] = observed
    return observed


def execution_snapshot_differences(expected: dict[str, Any], actual: dict[str, Any], *,
                                   parameters: dict[str, Any] | None = None) -> list[str]:
    """Compare the review observation with the invocation environment facts."""
    differences = []
    expected_status, actual_status = expected.get("status", "unknown"), actual.get("status", "unknown")
    if expected_status != actual_status:
        differences.append(f"status {expected_status} -> {actual_status}")
    expected_executable, actual_executable = expected.get("executable"), actual.get("executable")
    if expected_executable and expected_executable != actual_executable:
        differences.append(f"executable {expected_executable} -> {actual_executable}")
    mode = (parameters or {}).get("execution_mode")
    expected_routes = expected.get("execution_routes") or []
    actual_routes = actual.get("execution_routes") or []
    if mode:
        expected_routes = [route for route in expected_routes if route.get("mode") == mode]
        actual_routes = [route for route in actual_routes if route.get("mode") == mode]
    for expected_route in expected_routes:
        mode_name = expected_route.get("mode")
        actual_route = next((route for route in actual_routes if route.get("mode") == mode_name), None)
        if actual_route is None:
            differences.append(f"route {mode_name} disappeared")
            continue
        for field in ("status", "executable", "image", "library_paths", "binaries", "route_fingerprint"):
            if expected_route.get(field) is not None and expected_route.get(field) != actual_route.get(field):
                differences.append(f"route {mode_name} {field} changed")
    return differences
