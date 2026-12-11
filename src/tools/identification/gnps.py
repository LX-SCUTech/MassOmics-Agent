"""GNPS platform entries for module 04 (identification).

Thin compatibility adapters to the single existing implementations in
:mod:`src.tools.identification._gnps`:

``spectral_annotation``
    GNPS spectral-library annotation (``spectral_annotation_impl``). This runs an
    R script (Spectra / MetaboAnnotation / BiocParallel) through ``Rscript`` and
    writes ``differential_feature_table_library_match.csv`` and
    ``differential_feature_table_library_match_clean&add.csv``.
``molecular_networking_gnps``
    GNPS classical molecular networking (``molecular_networking_gnps_impl``), pure
    Python: modified cosine, MUTUAL TopK, maximum connected component size.

No algorithm is copied here. The R backend requires ``Rscript`` plus the
Spectra/MetaboAnnotation/MsBackendMgf/MsBackendMsp/dplyr/KEGGREST/readr/
BiocParallel packages and the ``database_file`` GNPS/MoNA/spectraverse resources;
none of that is probed or claimed by this module.
"""

from __future__ import annotations

from src.tools.identification._gnps import spectral_annotation_impl as _spectral_annotation_impl
from src.tools.identification._gnps import (
    molecular_networking_gnps_impl as _molecular_networking_gnps_impl,
)

#: Producer module that owns both algorithms.
implementation = "src.tools.identification._gnps"

#: Fixed platform descriptions (documentation; not an availability probe).
tool_identity = {
    "spectral_annotation": {
        "platform": "GNPS",
        "kind": "external_backend_r_script",
        "execution": "Rscript subprocess",
        "requires": (
            "Rscript, Bioconductor Spectra/MetaboAnnotation/MsBackendMgf/"
            "MsBackendMsp/BiocParallel, dplyr/KEGGREST/readr, and "
            "database_file GNPS/MoNA/spectraverse libraries"
        ),
        "executable_here": "unverified",
    },
    "molecular_networking_gnps": {
        "platform": "GNPS",
        "kind": "local_python",
        "execution": "in-process",
        "requires": "networkx, numpy, pandas (already required by the producer)",
        "executable_here": "unverified",
    },
}

#: Files each producer writes into its own ``output_dir``.
output_files = {
    "spectral_annotation": (
        "differential_feature_table_library_match.csv",
        "differential_feature_table_library_match_clean&add.csv",
    ),
    "molecular_networking_gnps": (
        "molecular_network.graphml",
        "network_edges.csv",
        "network_nodes.csv",
        "network_clusters.csv",
        "network_summary.txt",
    ),
}


# library_paths selects only these local MSP resources; ion_mode filters each
# spectrum by metadata. offline forces KEGG lookup off and requires explicit paths.
spectral_annotation = _spectral_annotation_impl
molecular_networking_gnps = _molecular_networking_gnps_impl
