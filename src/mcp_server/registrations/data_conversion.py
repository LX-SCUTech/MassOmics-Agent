"""00 RAW-to-mzML conversion entries for the public MCP registry."""

from src.mcp_server.registrations._legacy_result import _format_tool_result
from src.mcp_server.registrations._result import resolve_run_dir


def _format_conversion_result(name, output_dir, producer_result):
    from pathlib import Path

    from src.tools.shared.conversion._mzml_validation import collect_output_metrics

    records = producer_result.get("converted_files", []) if isinstance(producer_result, dict) else []
    metrics = collect_output_metrics(output_dir, records)
    root = Path(output_dir)
    included = set()
    for record in records:
        path = Path(record["path"])
        included.add(path.relative_to(root).as_posix())
        index = Path(str(path) + ".idx")
        if index.is_file():
            included.add(index.relative_to(root).as_posix())
    provenance = root / "_provenance" / "acquisition_samples.csv"
    if provenance.is_file() and records:
        included.add(provenance.relative_to(root).as_posix())
    return _format_tool_result(name, [output_dir], metrics, include_files=included)


async def convert_raw_to_mzml_ThermoRawFileParser_tool(
    input_dir: str, output_dir: str, peak_picking: bool,
):
    resolve_run_dir(output_dir)
    from src.tools.shared.conversion.thermo_rawfile_parser import (
        convert_raw_to_mzml_ThermoRawFileParser_impl,
    )

    result = convert_raw_to_mzml_ThermoRawFileParser_impl(input_dir, output_dir, peak_picking=peak_picking)
    return _format_conversion_result("convert_raw_to_mzml_ThermoRawFileParser", output_dir, result)


async def convert_raw_to_mzml_msconvert_tool(
    input_dir: str, output_dir: str, peak_picking: bool,
):
    resolve_run_dir(output_dir)
    from src.tools.shared.conversion.proteowizard import convert_raw_to_mzml_msconvert_impl

    result = convert_raw_to_mzml_msconvert_impl(input_dir, output_dir, peak_picking=peak_picking)
    return _format_conversion_result("convert_raw_to_mzml_msconvert", output_dir, result)


def register_data_conversion(mcp) -> None:
    """Register the two RAW converters without loading either converter."""
    entries = (
        ("convert_raw_to_mzml_msconvert", convert_raw_to_mzml_msconvert_tool,
         "msconvert native converter with existing Docker fallback"),
        ("convert_raw_to_mzml_ThermoRawFileParser", convert_raw_to_mzml_ThermoRawFileParser_tool,
         "ThermoRawFileParser native converter for Thermo RAW only"),
    )
    for name, function, backend in entries:
        mcp.tool(name=name, description=(
            "[Category: data_conversion] 00 RAW-to-mzML before 01 preprocessing: " + backend +
            ". Skip for existing mzML. peak_picking=true uses centroid spectra "
            "(required by XCMS centWave and recommended for MZmine); set false to preserve "
            "profile mzML only when the downstream route uses OpenMS PeakPickerHiRes. Missing, partial "
            "or failed conversions raise an error. Requires the actual converter runtime."
        ))(function)
