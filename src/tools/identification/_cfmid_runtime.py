"""Resolve one CFM-ID runtime (Docker image or native Conda package) for producer and planner.

Both ``src.tools.identification._de_novo.cfm_id_annotation_impl`` and
``plan.runtime_capabilities.inspect_resources("CFM-ID")`` call :func:`resolve_runtime`
so the observed prerequisites and the executed command come from the same rule.
This module observes files only; it never launches CFM-ID, loads models or scores
spectra, and it never fabricates model paths.

Backend contract
----------------
``MOA_CFMID_BACKEND`` (default ``auto``) selects ``auto`` / ``docker`` / ``native``:

* ``docker`` — only the official image ``wishartlab/cfmid:latest`` (Docker layout
  ``/trained_models_cfmid4.0/<ionization>/...`` inside the container).
* ``native`` — only a locally installed ``cfm-id`` executable; models come from
  ``<prefix>/share/cfm-id-*/cfmid4/<ionization>/`` (Conda package layout), never
  from ``trained_models_cfmid4.0``.
* ``auto`` — a usable Docker image first, then a usable native installation.

Any value outside that set fails with :class:`CFMIDResolveError`; a forced backend
is never silently replaced by another one.

``MOA_CFMID_BIN`` and ``MOA_CFMID_MODEL_DIR`` are exact overrides: an invalid
explicit value fails instead of falling back to automatic discovery.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "CFMID_BACKENDS",
    "CFMID_IMAGE",
    "CFMID_MODEL_FILES",
    "CFMID_MODEL_SUBDIR",
    "CFMIDResolveError",
    "CFMIDRuntime",
    "CFMIDRuntimeUnconfirmed",
    "resolve_runtime",
]

#: Official Docker image (Docker layout; unchanged for compatibility).
CFMID_IMAGE = "wishartlab/cfmid:latest"
#: Docker container-side model root (inside the image, not on the host).
DOCKER_MODEL_ROOT = "/trained_models_cfmid4.0"
#: Accepted backend modes (``auto`` prefers a usable Docker image, then native).
CFMID_BACKENDS = ("auto", "docker", "native")
#: Conda package model subdirectory below ``<prefix>/share/cfm-id-*/``.
CFMID_MODEL_SUBDIR = "cfmid4"
#: Model files CFM-ID 4 requires; both must be present and non-empty.
CFMID_MODEL_FILES = ("param_output.log", "param_config.txt")
_IONIZATIONS = ("[M+H]+", "[M-H]-")
_SHARE_GLOB = "cfm-id-*"


class CFMIDResolveError(RuntimeError):
    """CFM-ID runtime cannot be resolved; the message lists every reason observed."""


class CFMIDRuntimeUnconfirmed(CFMIDResolveError):
    """Resolution could not confirm a prerequisite (e.g. Docker inspect timed out).

    The planner reports ``unknown`` for this case; the producer still refuses to
    run, because an unconfirmed runtime is not an execution guarantee.
    """


@dataclass(frozen=True)
class CFMIDRuntime:
    """One resolved CFM-ID runtime.

    ``param_output`` / ``param_config`` are the *invocation* paths: container paths
    for Docker, real host file paths for native. Native-only facts (``model_dir``,
    ``version``, ``prefix`` for discovered models) are ``None`` for Docker.
    """

    backend: str
    executable: str
    ionization: str
    param_output: str
    param_config: str
    model_dir: str | None = None
    image: str | None = None
    version: str | None = None
    prefix: str | None = None

    @property
    def label(self) -> str:
        """Human-readable backend description for logs (never an availability claim)."""
        if self.backend == "native":
            version = f" {self.version}" if self.version else ""
            return f"native cfm-id{version} ({self.executable})"
        return f"Docker image {self.image}"


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def _backend() -> str:
    value = (_env("MOA_CFMID_BACKEND") or "auto").lower()
    if value not in CFMID_BACKENDS:
        raise CFMIDResolveError(
            f"MOA_CFMID_BACKEND={value!r} 无效；允许值: {'|'.join(CFMID_BACKENDS)}"
        )
    return value


def _executable(path: str) -> bool:
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def _package_version(share_name: str) -> str | None:
    """Version parsed from a Conda package directory name (``cfm-id-4.4.10``)."""
    for marker in ("cfm-id-", "cfm_id-"):
        if marker in share_name:
            return share_name.split(marker, 1)[1] or None
    return None


def _model_files(model_dir: str, ionization: str) -> tuple[str, str] | None:
    """Non-empty ``(param_output.log, param_config.txt)`` for the requested ion, else None."""
    ion_dir = Path(model_dir, ionization)
    if ion_dir.name.strip("[]").casefold().startswith("npsms"):
        return None  # npsms re-scoring model family is not a CFM-ID ion model
    if not ion_dir.is_dir():
        return None
    paths = [ion_dir / name for name in CFMID_MODEL_FILES]
    if any(not p.is_file() or p.stat().st_size == 0 for p in paths):
        return None
    return str(paths[0]), str(paths[1])


def _model_note(model_dir: str, ionization: str) -> str:
    ion_dir = Path(model_dir, ionization)
    if ion_dir.name.strip("[]").casefold().startswith("npsms"):
        return f"npsms re-scoring model is not a CFM-ID ion model: {ion_dir}"
    if not ion_dir.is_dir():
        return f"model directory for {ionization} missing: {ion_dir}"
    files = [str(ion_dir / name) for name in CFMID_MODEL_FILES
             if not (ion_dir / name).is_file() or (ion_dir / name).stat().st_size == 0]
    if files:
        return "model file missing or empty: " + ", ".join(files)
    return f"acceptable model not observed: {ion_dir}"


def _native_share_dir(prefix: str) -> str | None:
    """``<prefix>/share/cfm-id-*/cfmid4`` preferring a package that has an ion model."""
    shares = sorted(p for p in Path(prefix, "share").glob(_SHARE_GLOB) if p.is_dir())
    if not shares:
        return None
    ordered = sorted(shares, key=lambda p: not all((p / CFMID_MODEL_SUBDIR / ion).is_dir() for ion in _IONIZATIONS))
    return str(ordered[0] / CFMID_MODEL_SUBDIR)


def _native(ionization: str, notes: list[str], *, which=None) -> CFMIDRuntime | None:
    which = which or shutil.which
    explicit_bin = _env("MOA_CFMID_BIN")
    if explicit_bin:
        binary = str(Path(explicit_bin).expanduser().absolute())
        if not _executable(binary):
            notes.append(f"MOA_CFMID_BIN is not an executable file: {binary}")
            return None
    else:
        candidates = [str(Path(sys.prefix, "bin", "cfm-id")), which("cfm-id")]
        binary = next((str(c) for c in candidates if _executable(str(c))), None)
        if binary is None:
            notes.append(
                f"native cfm-id executable not found in {Path(sys.prefix, 'bin', 'cfm-id')} or PATH"
            )
            return None

    prefix = str(Path(binary).resolve().parent.parent)
    explicit_models = _env("MOA_CFMID_MODEL_DIR")
    if explicit_models:
        model_dir = str(Path(explicit_models).expanduser().absolute())
        if not os.path.isdir(model_dir):
            notes.append(f"MOA_CFMID_MODEL_DIR is not a directory: {model_dir}")
            return None
        version = None  # an explicit override is not tied to the package version
    else:
        model_dir = _native_share_dir(prefix)
        if model_dir is None:
            notes.append(f"native models not observed: {Path(prefix, 'share', _SHARE_GLOB, CFMID_MODEL_SUBDIR)}")
            return None
        version = _package_version(Path(model_dir).parent.name)
    files = _model_files(model_dir, ionization)
    if files is None:
        notes.append(_model_note(model_dir, ionization))
        return None
    return CFMIDRuntime(
        backend="native", executable=binary, ionization=ionization,
        param_output=files[0], param_config=files[1],
        model_dir=str(Path(model_dir, ionization)), version=version, prefix=prefix,
    )


def _docker(ionization: str, notes: list[str], *, run=None, which=None) -> CFMIDRuntime | None:
    which = which or shutil.which
    run = run or subprocess.run
    executable = which("docker")
    if not executable:
        notes.append("docker not found on PATH")
        return None
    try:
        result = run(
            [executable, "image", "inspect", CFMID_IMAGE],
            capture_output=True, encoding="utf-8", timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        notes.append(f"Docker image inspection not completed: {type(exc).__name__}")
        raise CFMIDRuntimeUnconfirmed(_failure("docker", notes).args[0]) from exc
    if result.returncode != 0:
        notes.append(
            f"Required local image {CFMID_IMAGE} not accessible (inspect exit={result.returncode}); "
            f"请运行 `docker pull {CFMID_IMAGE}` 后重试"
        )
        return None
    root = f"{DOCKER_MODEL_ROOT}/{ionization}"
    return CFMIDRuntime(
        backend="docker", executable=executable, ionization=ionization,
        param_output=f"{root}/param_output.log", param_config=f"{root}/param_config.txt",
        image=CFMID_IMAGE,
    )


def _explicit_model_dir(ionization: str, notes: list[str]) -> str | None:
    """Validated absolute ``MOA_CFMID_MODEL_DIR`` override (Docker and native share it)."""
    value = _env("MOA_CFMID_MODEL_DIR")
    if not value:
        return None
    model_dir = str(Path(value).expanduser().absolute())
    if not os.path.isdir(model_dir):
        notes.append(f"MOA_CFMID_MODEL_DIR is not a directory: {model_dir}")
    elif not _model_files(model_dir, ionization):
        notes.append("MOA_CFMID_MODEL_DIR: " + _model_note(model_dir, ionization))
    else:
        return model_dir
    return ""


def resolve_runtime(ionization: str = "[M+H]+", *, run=None, which=None) -> CFMIDRuntime:
    """Resolve the CFM-ID runtime for ``ionization`` (``[M+H]+`` / ``[M-H]-``).

    ``run`` / ``which`` default to this module's ``subprocess.run`` and
    ``shutil.which``; the planner passes its own bounded probe so its existing
    observation seams stay authoritative (one rule, one observation path).

    Raises :class:`CFMIDResolveError` for an unsupported ionization, an invalid
    backend mode, an invalid explicit ``MOA_CFMID_BIN`` / ``MOA_CFMID_MODEL_DIR``,
    or when the selected backend — never another one — has no usable runtime.
    """
    if ionization not in _IONIZATIONS:
        raise CFMIDResolveError(
            f"不支持的 ionization {ionization!r}，CFM-ID 仅支持 [M+H]+ / [M-H]-。"
        )
    mode = _backend()
    notes: list[str] = []
    if mode == "native":
        runtime = _native(ionization, notes, which=which)  # exact MOA_CFMID_BIN / MODEL_DIR
        if runtime is None:
            raise _failure(mode, notes)
        return runtime

    explicit_models = _explicit_model_dir(ionization, notes)
    if explicit_models == "":
        raise _failure(mode, notes)
    if mode == "docker" and _env("MOA_CFMID_BIN"):
        notes.append("MOA_CFMID_BIN is a native executable; it does not apply to MOA_CFMID_BACKEND=docker")
        raise _failure(mode, notes)

    explicit_bin = _env("MOA_CFMID_BIN")
    if explicit_bin:
        runtime = _native(ionization, notes, which=which)
        if runtime is None:
            raise _failure(mode, notes)
        return runtime
    try:
        runtime = _docker(ionization, notes, run=run, which=which)
    except CFMIDRuntimeUnconfirmed:
        if mode != "auto":
            raise
        runtime = _native(ionization, notes, which=which)
        if runtime is None:
            raise CFMIDRuntimeUnconfirmed(str(_failure(mode, notes)))
    if runtime is None and mode == "auto":
        runtime = _native(ionization, notes, which=which)
    if runtime is None:
        raise _failure(mode, notes)
    if explicit_models and runtime.backend == "docker":
        mount = f"{explicit_models}/{ionization}"
        runtime = CFMIDRuntime(
            backend="docker", executable=runtime.executable, ionization=ionization,
            param_output=f"{mount}/param_output.log", param_config=f"{mount}/param_config.txt",
            model_dir=mount, image=runtime.image,
        )
    return runtime


def _failure(mode: str, notes: list[str]) -> CFMIDResolveError:
    detail = "\n".join(f"  - {note}" for note in notes) or "  - no prerequisite observed"
    return CFMIDResolveError(
        f"CFM-ID runtime unavailable (MOA_CFMID_BACKEND={mode}; forced backends do not fall back):\n{detail}"
    )
