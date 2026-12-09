"""CFM-ID platform entry for module 04 (identification).

Thin compatibility adapter to the single existing implementation
``src.tools.identification._de_novo.cfm_id_annotation_impl``. Candidate
loading, MGF parsing, the ``cfm-id`` invocation (Docker image
``wishartlab/cfmid`` or a native Conda ``cfm-id`` package), Dice scoring and
``cfm_id_annotation_result.csv`` all stay in the producer; this module only gives
CFM-ID its own import path and description.

Runtime selection belongs to ``src.tools.identification._cfmid_runtime`` and is
shared with the planner: ``MOA_CFMID_BACKEND=auto|docker|native`` (default
``auto`` prefers a usable Docker image, then a native installation), with exact
``MOA_CFMID_BIN`` / ``MOA_CFMID_MODEL_DIR`` overrides. A forced backend is
never silently replaced; an unresolvable runtime raises the producer's own
``FileNotFoundError`` carrying every observed reason; no fake result is produced.
"""

from __future__ import annotations

from src.tools.identification._de_novo import (
    cfm_id_annotation_impl as _cfm_id_annotation_impl,
)

#: Producer module/function that owns the only algorithm implementation.
implementation = (
    "src.tools.identification._de_novo.cfm_id_annotation_impl"
)

#: Fixed platform description (documentation; not an availability probe).
tool_identity = {
    "platform": "CFM-ID",
    "kind": "external_software_docker_or_native",
    "execution": "Docker subprocess (image) or native subprocess (argv + cwd, no shell)",
    "backends": {
        "docker": "image 'wishartlab/cfmid:latest'; models /trained_models_cfmid4.0/<ionization>/",
        "native": "Conda package 'cfm-id' (<prefix>/bin/cfm-id; models "
                  "<prefix>/share/cfm-id-*/cfmid4/<ionization>/{param_output.log,param_config.txt})",
        "env": "MOA_CFMID_BACKEND=auto|docker|native; MOA_CFMID_BIN; MOA_CFMID_MODEL_DIR",
    },
    "requires": (
        "one usable CFM-ID runtime (Docker image or native package); candidate structures "
        "(candidate_csv / cfmid_candidates.csv / SMILES column in feature table)",
    ),
    "executable_here": "unverified",
}

#: Files the producer writes into its own ``output_dir``.
output_files = ("cfm_id_annotation_result.csv",)


cfm_id_annotation = _cfm_id_annotation_impl
