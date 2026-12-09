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
        missing = _missing_python_modules(("networkx", "pandas"))
        if missing:
            return Capability(name, "Python/SBML reaction graph", None, "unavailable",
                              ("Missing Python dependencies: " + ", ".join(missing),))
        for key in ("archive_path", "manifest_path"):
            if parameters.get(key) and not Path(parameters[key]).is_file():
                return Capability(name, "Python/SBML reaction graph", None, "unavailable",
                                  (f"Explicit {key} does not exist: {parameters[key]}",))
        required = ("species", "pathway_id", "archive_path", "manifest_path")
        missing = [key for key in required if not parameters.get(key)]
        if missing:
            return Capability(name, "Python/SBML reaction graph", None, "unknown",
                              ("Explicit scientific/resource parameters required before execution: " +
                               ", ".join(missing) + "; no species or pathway inferred",))
        from src.tools.pathway_enrichment._reaction_graph import validate_resource_identity

        try:
            identity = validate_resource_identity(**{key: parameters[key] for key in required})
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return Capability(name, "Python/SBML reaction graph", None, "unavailable", (str(exc),))
        return Capability(name, "Python/SBML reaction graph", None, "unknown",
                          (f"Fixed resource identity verified: {identity['resource_id']} "
                           f"release={identity['release']}; selected model and analysis not executed",))
    model_dependencies = {
        "Spec2Vec": ("pandas", "gensim", "spec2vec", "matchms"),
        "MS2DeepScore": ("pandas", "ms2deepscore", "torch", "matchms"),
        "MS-BERT": ("pandas", "transformers", "torch"),
        "BLINK": ("pandas", "blink", "sklearn"),
    }
    if name in model_dependencies:
        missing = _missing_python_modules(model_dependencies[name])
        if missing:
            return Capability(name, "Python/model", None, "unavailable",
                              ("Missing Python dependencies: " + ", ".join(missing),))
        from src.tools.identification import _library_matching as producer

        root = Path(producer._repo_root())
        if name == "Spec2Vec":
            candidates = [parameters.get("spec2vec_model_path"),
                          root / "models/spec2vec/spec2vec_AllPositive_ratio05_filtered_201101_iter_15.model",
                          root / "models/spec2vec/spec2vec_UniqueInchikeys_ratio05_filtered_iter_50.model"]
        elif name == "MS2DeepScore":
            candidates = [parameters.get("ms2deepscore_model_path"),
                          root / "models/ms2deepscore/ms2deepscore_model.pt"]
        elif name == "MS-BERT":
            candidates = [parameters.get("msbert_model_dir"), root / "models/msbert"]
            observed = []
            for path in candidates:
                if path and os.path.isdir(path):
                    complete, reason = producer._msbert_checkpoint_complete(str(path))
                    if complete:
                        return Capability(name, "Python/model", None, "unknown",
                                          (f"Local checkpoint observed: {path}; loading and inference not tested",))
                    observed.append(f"{path}: {reason}")
            return Capability(name, "Python/model", None, "unavailable",
                              ("Missing complete local MS-BERT checkpoint: " + "; ".join(observed or
                               [str(path) for path in candidates if path]),))
        else:
            mode = parameters.get("ion_mode", "positive")
            mode = mode if mode in {"positive", "negative"} else "positive"
            polarity = "pos" if mode == "positive" else "neg"
            model = producer._resolve_blink_model(parameters.get(f"blink_{polarity}_model"),
                       f"MOA_BLINK_{polarity.upper()}_MODEL", f"{mode}_random_forest.pickle")
            candidates = ([model] if model else [root / directory / f"{mode}_random_forest.pickle"
                                                 for directory in producer._BLINK_MODEL_CANDIDATES])
        model = next((path for path in candidates if path and os.path.isfile(path)), None)
        if model is None:
            return Capability(name, "Python/model", None, "unavailable",
                              ("Missing model weights; searched: " + ", ".join(
                                  str(path) for path in candidates if path) +
                               (f" (ion_mode={mode})" if name == "BLINK" else ""),))
        return Capability(name, "Python/model", None, "unknown",
                          (f"Model file observed: {model}; loading and inference not tested",))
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


def inspect_tool(tool: str, *, mzmine_user: str | None = None,
                 parameters: dict[str, Any] | None = None) -> Capability:
    name = _canonical_tool(tool, parameters)
    resource = inspect_resources(tool, parameters=parameters)
    parameters = dict(parameters or {})
    nested = parameters.pop("parameters", None)
    if isinstance(nested, dict):
        parameters = {**nested, **parameters}
    if resource is not None:
        return resource
    if name == "ThermoRawFileParser":
        from src.platform_utils import resolve_thermo_rawfile_parser
        path = resolve_thermo_rawfile_parser()
        return Capability(name, "ThermoRawFileParser launcher", path,
                          "available" if path else "unavailable",
                          () if path else ("ThermoRawFileParser launcher not found",))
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
        explicit_launcher = parameters.get("mzmine_path") or os.environ.get("MZMINE_PATH", "")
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
    if name == "OpenMS-FeatureFinder":
        binaries = ("PeakPickerHiRes", "FileConverter", "FeatureFinderMetabo",
                    "MapAlignerPoseClustering", "FeatureLinkerUnlabeledQT", "TextExporter")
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
