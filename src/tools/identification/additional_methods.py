"""Additional (extra) de-novo / networking algorithms for module 04 (identification).

These are the existing implementations that do not belong to one of the named
platform scripts. Every callable delegates to the producer function that owns the
algorithm; nothing is re-implemented here.

``deepmass``  DeepMASS2 semantic-similarity search (docker image + model dirs)
``csu_ms2``   CSU-MS2 cross-modal retrieval (external repo via ``CSUMS2_HOME``)
``metdna``    MetDNA — **restricted, not implemented** (producer raises)
``e_sgmn``    E-SGMN — **restricted, not implemented** (producer raises)
``neims``     NEIMS — **restricted, not implemented** (producer raises)
``fbmn``      Feature-based molecular networking (pure Python)
``ms2lda``    MS2LDA motif discovery (scikit-learn LDA)
``molnetenhancer``  MolNetEnhancer chemical-class enrichment

The restricted entries keep the producer's ``ToolRestrictedError`` reason verbatim
(``step11._RESTRICTED_TOOLS``); they are non-executable and this module does not
soften them into a fallback, an empty table or a guessed answer.
"""

from __future__ import annotations

from src.tools.identification._de_novo import (
    csu_ms2_annotation_impl as _csu_ms2_impl,
)
from src.tools.identification._de_novo import (
    deepmass_annotation_impl as _deepmass_impl,
)
from src.tools.identification._de_novo import (
    e_sgmn_annotation_impl as _e_sgmn_impl,
)
from src.tools.identification._de_novo import (
    metdna_annotation_impl as _metdna_impl,
)
from src.tools.identification._de_novo import (
    neims_annotation_impl as _neims_impl,
)
from src.tools.identification._molecular_networking import (
    molecular_networking_fbmn_impl as _fbmn_impl,
)
from src.tools.identification._molecular_networking import (
    molecular_networking_molnetenhancer_impl as _molnetenhancer_impl,
)
from src.tools.identification._molecular_networking import (
    molecular_networking_ms2lda_impl as _ms2lda_impl,
)

#: Producer module/function that owns each algorithm, or the restricted reason owner.
implementation = {
    "deepmass": "src.tools.identification._de_novo.deepmass_annotation_impl",
    "csu_ms2": "src.tools.identification._de_novo.csu_ms2_annotation_impl",
    "metdna": "src.tools.identification._de_novo.metdna_annotation_impl",
    "e_sgmn": "src.tools.identification._de_novo.e_sgmn_annotation_impl",
    "neims": "src.tools.identification._de_novo.neims_annotation_impl",
    "fbmn": "src.tools.identification._molecular_networking.molecular_networking_fbmn_impl",
    "ms2lda": "src.tools.identification._molecular_networking.molecular_networking_ms2lda_impl",
    "molnetenhancer": (
        "src.tools.identification._molecular_networking.molecular_networking_molnetenhancer_impl"
    ),
}

#: Fixed descriptions (documentation; not availability probes).
tool_identity = {
    "deepmass": {"kind": "external_software_docker", "executable_here": "unverified"},
    "csu_ms2": {"kind": "external_repo_python", "executable_here": "unverified"},
    "metdna": {"kind": "restricted_not_implemented", "executable_here": "no"},
    "e_sgmn": {"kind": "restricted_not_implemented", "executable_here": "no"},
    "neims": {"kind": "restricted_not_implemented", "executable_here": "no"},
    "fbmn": {"kind": "local_python", "executable_here": "unverified"},
    "ms2lda": {"kind": "local_python_sklearn", "executable_here": "unverified"},
    "molnetenhancer": {"kind": "local_python_rdkit_optional",
                       "executable_here": "unverified"},
}

#: Entries whose producer raises ``ToolRestrictedError`` (non-executable by design).
RESTRICTED = ("metdna", "e_sgmn", "neims")


def deepmass(input_dir: str, output_dir: str, timeout: int = 3600):
    """Delegate to ``step11.deepmass_annotation_impl`` (producer signature)."""
    return _deepmass_impl(input_dir=input_dir, output_dir=output_dir, timeout=timeout)


def csu_ms2(
    input_dir: str,
    output_dir: str,
    repo_home: str | None = None,
    timeout: int = 7200,
) -> None:
    """Delegate to ``step11.csu_ms2_annotation_impl`` (raises when not installed)."""
    return _csu_ms2_impl(
        input_dir=input_dir, output_dir=output_dir, repo_home=repo_home, timeout=timeout,
    )


def metdna(input_dir: str, output_dir: str) -> None:
    """Delegate to ``step11.metdna_annotation_impl`` (always raises restricted)."""
    return _metdna_impl(input_dir, output_dir)


def e_sgmn(input_dir: str, output_dir: str) -> None:
    """Delegate to ``step11.e_sgmn_annotation_impl`` (always raises restricted)."""
    return _e_sgmn_impl(input_dir, output_dir)


def neims(input_dir: str, output_dir: str) -> None:
    """Delegate to ``step11.neims_annotation_impl`` (always raises restricted)."""
    return _neims_impl(input_dir, output_dir)


fbmn = _fbmn_impl
ms2lda = _ms2lda_impl
molnetenhancer = _molnetenhancer_impl
