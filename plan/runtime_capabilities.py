"""Observed executable capability facts for candidate filtering.

This module reports availability; it never scores scientific quality or chooses
the first candidate. Missing binaries/dependencies remain ``unknown``.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import sys
from functools import lru_cache
from pathlib import Path
from subprocess import run as _run_metnormalizer_load_probe, TimeoutExpired
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Capability:
    tool: str
    backend: str
    executable: str | None
    status: str  # available / unavailable / unknown
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"tool": self.tool, "backend": self.backend,
                "executable": self.executable, "status": self.status,
                "reasons": list(self.reasons)}


def _binary(name: str, tool: str, backend: str) -> Capability:
    path = shutil.which(name)
    return Capability(tool, backend, path, "available" if path else "unavailable",
                      () if path else (f"{name} not found on PATH",))


def _r_package(tool: str, package: str) -> Capability:
    binary = shutil.which("Rscript")
    if not binary:
        current = Path(sys.executable).resolve().parent / "Rscript"
        if current.is_file() and os.access(current, os.X_OK):
            binary = str(current)
    explicit = os.environ.get("R_B_SCRIPT", "")
    if explicit and Path(explicit).is_file() and os.access(explicit, os.X_OK):
        binary = explicit
    roots = [Path(__file__).resolve().parents[1] / "rlib_B"]
    for key in ("MOA_R_LIBS", "MOA_RLIB_B", "R_LIBS_USER"):
        roots.extend(Path(p).expanduser() for p in os.environ.get(key, "").split(os.pathsep) if p)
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


def inspect_tool(tool: str, *, mzmine_user: str | None = None) -> Capability:
    name = str(tool or "")
    from src.tool_catalog import CATALOG_ENTRIES
    entry = next((entry for entry in CATALOG_ENTRIES if name in entry.get("mcp_tools", [])
                  or name in entry.get("aliases", [])), None)
    if entry:
        name = entry["keyword"]
    if name == "ThermoRawFileParser":
        return _binary("ThermoRawFileParser", name, "ThermoRawFileParser launcher")
    if name in {"msconvert", "ProteoWizard"}:
        local = _binary("msconvert", name, "local msconvert")
        docker = _binary("docker", name, "docker msconvert")
        if local.status == "available":
            return local
        if docker.status == "available":
            return Capability(name, "docker msconvert", docker.executable, "unknown",
                              ("Docker image existence and vendor-license image are not probed here",))
        return Capability(name, "msconvert", None, "unavailable", local.reasons + docker.reasons)
    if "mzmine" in name.casefold():
        explicit_launcher = os.environ.get("MZMINE_PATH", "")
        launcher = (explicit_launcher if explicit_launcher and os.path.isfile(explicit_launcher)
                    and os.access(explicit_launcher, os.X_OK) else None)
        launcher = launcher or shutil.which("mzmine") or shutil.which("MZmine")
        if not launcher:
            return Capability(name, "MZmine launcher", None, "unavailable", ("MZmine launcher not found",))
        user_path = mzmine_user or os.environ.get("MZMINE_USER_FILE")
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
    if name == "MetNormalizer":
        from src.tools._shared import _find_rscript, _r_libpaths_prefix
        try:
            binary = _find_rscript()
        except (FileNotFoundError, RuntimeError):
            return Capability(name, "R/MetNormalizer", None, "unknown",
                              ("Rscript not resolved; Python fallback not probed",))
        status, reasons = _metnormalizer_loadability(binary, _r_libpaths_prefix())
        return Capability(name, "R/MetNormalizer", binary, status, reasons)
    if name in {"scikit-learn", "kNN", "PCA", "Cosine", "FBMN"}:
        modules = ("numpy", "pandas", "scipy") if name in {"Cosine", "FBMN"} else ("numpy", "pandas", "sklearn")
        missing = [module for module in modules if importlib.util.find_spec(module) is None]
        return Capability(name, "Python/MCP", None, "unavailable" if missing else "available",
                          ("Tool-specific runtime/asset contract is checked at execution",))
    return Capability(name, "unknown", None, "unknown", ("No runtime capability probe registered",))


def inspect_candidates(candidates: list[str], **kwargs: Any) -> list[dict[str, Any]]:
    return [inspect_tool(candidate, **kwargs).to_dict() for candidate in candidates]
