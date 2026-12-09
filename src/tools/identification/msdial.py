"""MS-DIAL platform entry for module 04 (identification).

MS-DIAL does not have a separate 04 annotation algorithm in this repository: the
only implemented MS-DIAL capability is the 01 software adapter in
:mod:`src.tools.ms_preprocessing.msdial`. This module does **not** duplicate it. It
re-exports the two existing functions as the 04 MS-DIAL entry points and documents
the 04 responsibility:

``run_msdial_console``
    Run the user-installed official MS-DIAL console (``MsdialConsoleApp``), which
    performs peak detection, alignment, deconvolution and MS/MS library
    (identity) annotation; the raw MS-DIAL project files are kept as produced.
``import_msdial_annotation``
    Import an MS-DIAL export the user created, with an explicit column map, into
    ``feature_table.csv`` + ``feature_table.import.json``. The manifest records
    ``execution_claim = imported_existing_vendor_export; vendor software was not
    run by this adapter`` so an import can never be reported as an MS-DIAL run.

No result is synthesized: without an installed console (``MSDIAL_CONSOLE`` /
``console_app``) the producer raises ``FileNotFoundError``; an export whose columns
cannot be mapped is rejected rather than guessed.

Not implemented here (explicitly non-executable, no adapters): a dedicated
MS-DIAL-to-04 annotation table adapter. The project has no verified MS-DIAL 04
annotation output format (the MS-DIAL "MSP/msp-like" identity output of the console
has not been validated with a real run), so no parser for it exists and none is
claimed.
"""

from __future__ import annotations

from src.tools.ms_preprocessing.msdial import (
    import_msdial_results_impl as _import_msdial_results_impl,
)
from src.tools.ms_preprocessing.msdial import (
    run_msdial_console_impl as _run_msdial_console_impl,
)

#: Producer module that owns the only MS-DIAL implementation (shared with 01).
implementation = "src.tools.ms_preprocessing.msdial"

#: Fixed platform description (documentation; not an availability probe).
tool_identity = {
    "platform": "MS-DIAL",
    "kind": "external_software_console",
    "execution": "subprocess (console) / strict table import",
    "requires": (
        "official MS-DIAL console (MSDIAL_CONSOLE or console_app) and a parameter "
        "file for execution; an explicitly mapped CSV/TSV export for import",
    ),
    "executable_here": "unverified",
    "annotation_result_adapter": "not_implemented",
}

#: What the exported producers write.
output_files = {
    "run_msdial_console": ("MS-DIAL project files as produced by the console",),
    "import_msdial_annotation": ("feature_table.csv", "feature_table.import.json"),
}


def run_msdial_console(
    input_dir: str,
    output_dir: str,
    parameter_file: str,
    analysis_type: str = "lcmsdda",
    console_app: str | None = None,
    timeout_seconds: int = 7200,
    keep_project: bool = False,
) -> dict:
    """Delegate to ``msdial.run_msdial_console_impl`` (same arguments/result)."""
    return _run_msdial_console_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        parameter_file=parameter_file,
        analysis_type=analysis_type,
        console_app=console_app,
        timeout_seconds=timeout_seconds,
        keep_project=keep_project,
    )


def import_msdial_annotation(
    input_file: str,
    output_dir: str,
    feature_id_column: str,
    mz_column: str,
    rt_column: str,
    sample_columns: dict[str, str],
    rt_unit: str,
) -> dict:
    """Delegate to ``msdial.import_msdial_results_impl`` (explicit mapping only)."""
    return _import_msdial_results_impl(
        input_file=input_file,
        output_dir=output_dir,
        feature_id_column=feature_id_column,
        mz_column=mz_column,
        rt_column=rt_column,
        sample_columns=sample_columns,
        rt_unit=rt_unit,
    )
