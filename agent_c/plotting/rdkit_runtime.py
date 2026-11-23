"""Load RDKit drawing with its own bundled libraries in mixed conda/wheel installs."""
from __future__ import annotations

import ctypes
from pathlib import Path
import re

_HANDLES = []


def load_rdkit_drawing():
    """Resolve only missing libraries shipped beside RDKit; never alter host files.

    Some conda installations do not resolve indirect auditwheel Cairo dependencies.
    Preloading the exact missing bundled library lets the normal RDKit import work.
    Any other import error or dependency not present in that wheel stays visible.
    """
    import rdkit
    from rdkit import Chem

    bundled = Path(rdkit.__file__).resolve().parent.parent / "rdkit.libs"
    libraries = {p.name: p for p in bundled.glob("*.so*") if p.is_file()}
    loaded = set()

    def missing_library(exc):
        match = re.search(r"([^\s/:]+\.so[^\s/:]*): cannot open shared object file", str(exc))
        return match.group(1) if match else None

    def preload(name, visiting):
        if name not in libraries or name in visiting:
            raise ImportError(f"RDKit drawing dependency unavailable: {name}")
        visiting = visiting | {name}
        for _ in range(len(libraries) + 1):
            try:
                _HANDLES.append(ctypes.CDLL(str(libraries[name]), mode=ctypes.RTLD_GLOBAL))
                loaded.add(name)
                return
            except OSError as exc:
                dependency = missing_library(exc)
                if not dependency or dependency in loaded:
                    raise
                preload(dependency, visiting)
        raise ImportError(f"Cannot resolve RDKit dependency: {name}")

    for _ in range(len(libraries) + 1):
        try:
            from rdkit.Chem import Draw
            return Chem, Draw
        except ImportError as exc:
            name = missing_library(exc)
            if not name or name in loaded:
                raise
            preload(name, set())
    raise ImportError("Cannot resolve RDKit drawing dependencies")
