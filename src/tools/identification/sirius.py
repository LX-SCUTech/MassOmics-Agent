"""SIRIUS platform entry for module 04 (identification).

This is the SIRIUS platform script used by the 04 inventory. It contains **no**
algorithm: every callable here is a thin compatibility adapter that delegates to
the single existing implementation in :mod:`src.tools.identification._de_novo`
(``sirius_annotation_impl`` / ``sirius_unknowns_annotation_impl``). The producer keeps
the executable discovery, the version-specific command construction (SIRIUS 6.6: formulas →
fingerprints/classes/structures → write-summaries), the summary parsing and
``sirius_annotation_result.csv``. Exposed names:

``sirius_annotation``
    Compatibility adapter with the producer's exact signature; returns whatever the
    producer returns (``None`` on success, exceptions unchanged).
``sirius_unknowns_annotation``
    Same producer function, second independent import path for the legacy name.
``tool_identity`` / ``output_files`` / ``implementation``
    Documentation data only; they are not re-verified here.

Nothing in this module probes the environment or claims SIRIUS is installed.
CSI:FingerID structure search requires a SIRIUS Web account; formula annotation is
local; SIRIUS 6.6.4 also requires login for that stage. No SIRIUS run is executed
by the offline identification tests.
"""

from __future__ import annotations

from src.tools.identification._de_novo import (
    sirius_annotation_impl as _sirius_annotation_impl,
)
from src.tools.identification._de_novo import (
    sirius_unknowns_annotation_impl as _sirius_unknowns_annotation_impl,
)

#: Producer module/function that owns the only algorithm implementation.
implementation = (
    "src.tools.identification._de_novo.sirius_annotation_impl"
)

#: Fixed platform description (documentation; not an availability probe).
tool_identity = {
    "platform": "SIRIUS",
    "kind": "external_software_java",
    "execution": "subprocess",
    "requires": (
        "SIRIUS executable (sirius_bin / SIRIUS_BIN / SIRIUS_EXE / PATH); "
        "SIRIUS 6.6 requires login; CSI:FingerID structure search needs online services",
    ),
    "executable_here": "unverified",
}

#: Files the producer writes into its own ``output_dir``.
output_files = ("sirius_annotation_result.csv",)


sirius_annotation = _sirius_annotation_impl
sirius_unknowns_annotation = _sirius_unknowns_annotation_impl
