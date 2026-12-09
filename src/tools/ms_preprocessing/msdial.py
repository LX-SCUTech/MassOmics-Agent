"""Run the official MS-DIAL console when explicitly installed and configured."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from src.tools.ms_preprocessing._vendor_result_import import import_vendor_feature_table


_ANALYSIS_TYPES = {"gcms", "lcmsdda", "lcmsdia", "lcimmsdda", "lcimmsdia", "dims", "imms"}


def run_msdial_console_impl(
    input_dir: str,
    output_dir: str,
    parameter_file: str,
    analysis_type: str = "lcmsdda",
    console_app: str | None = None,
    timeout_seconds: int = 7200,
    keep_project: bool = False,
) -> dict:
    """Invoke the installed MS-DIAL console with explicit project parameters.

    This runs MS-DIAL itself and reports the files it produced. It does not claim
    a normalized MOA feature table unless one is separately imported and validated.
    """
    source = Path(input_dir).expanduser().resolve()
    destination = Path(output_dir).expanduser().resolve()
    parameters = Path(parameter_file).expanduser().resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"MS-DIAL input directory does not exist: {source}")
    if not parameters.is_file():
        raise FileNotFoundError(f"MS-DIAL parameter file does not exist: {parameters}")
    if analysis_type not in _ANALYSIS_TYPES:
        raise ValueError(f"Unsupported MS-DIAL analysis type: {analysis_type}")
    if not isinstance(timeout_seconds, int) or timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be a positive integer")
    executable = console_app or os.environ.get("MSDIAL_CONSOLE") or shutil.which("MsdialConsoleApp")
    if not executable:
        raise FileNotFoundError(
            "MS-DIAL console was not found; install the official release and pass console_app "
            "or set MSDIAL_CONSOLE. This adapter does not download or install MS-DIAL."
        )
    executable_path = Path(executable).expanduser()
    if not executable_path.is_file() and shutil.which(str(executable_path)) is None:
        raise FileNotFoundError(f"MS-DIAL console executable does not exist: {executable}")
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise FileExistsError(f"MS-DIAL output directory must be empty to avoid mixing runs: {destination}")

    command = [
        str(executable), analysis_type, "-i", str(source), "-o", str(destination),
        "-m", str(parameters),
    ]
    if keep_project:
        command.append("-p")
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout_seconds, check=False)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"MS-DIAL console exceeded {timeout_seconds} seconds") from exc
    if completed.returncode:
        detail = (completed.stderr or completed.stdout or "no diagnostic output").strip()
        raise RuntimeError(f"MS-DIAL console exited with status {completed.returncode}: {detail[-2000:]}")
    result_files = sorted(path for path in destination.rglob("*") if path.is_file())
    if not result_files:
        raise RuntimeError("MS-DIAL returned success but produced no output files")
    return {
        "status": "executed",
        "tool": "MS-DIAL",
        "analysis_type": analysis_type,
        "output_dir": str(destination),
        "result_files": [str(path) for path in result_files],
        "normalized_feature_table": None,
    }


def import_msdial_results_impl(
    input_file: str,
    output_dir: str,
    feature_id_column: str,
    mz_column: str,
    rt_column: str,
    sample_columns: dict[str, str],
    rt_unit: str,
) -> dict:
    """Import an explicitly mapped MS-DIAL CSV/TSV export into MOA matrix format."""
    return import_vendor_feature_table(
        source_tool="MS-DIAL",
        input_file=input_file,
        output_dir=output_dir,
        feature_id_column=feature_id_column,
        mz_column=mz_column,
        rt_column=rt_column,
        sample_columns=sample_columns,
        rt_unit=rt_unit,
    )
