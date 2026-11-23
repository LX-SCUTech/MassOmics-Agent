"""Acquisition scope: one explicit input, or a directory's immediate samples.

Ordinary nested directories are independent datasets, not implicit additions.
Vendor directories are atomic samples; their internal files are never samples.
"""
from pathlib import Path


ACQUISITION_SUFFIXES = frozenset({".raw", ".mzml", ".mzxml", ".cdf", ".nc", ".d", ".wiff"})
VENDOR_DIRECTORY_SUFFIXES = frozenset({".d", ".raw", ".wiff"})


def is_acquisition_container(path: str | Path) -> bool:
    source = Path(path)
    return source.is_dir() and source.suffix.casefold() in VENDOR_DIRECTORY_SUFFIXES


def acquisition_inputs(input_path: str | Path) -> list[Path]:
    """List the declared nonrecursive acquisition scope without reading payloads."""
    source = Path(input_path)
    if source.is_file():
        return [source] if source.suffix.casefold() in ACQUISITION_SUFFIXES else []
    if not source.is_dir():
        return []
    if is_acquisition_container(source):
        return [source]
    return sorted(path for path in source.iterdir()
                  if (path.is_file() and path.suffix.casefold() in ACQUISITION_SUFFIXES)
                  or is_acquisition_container(path))
