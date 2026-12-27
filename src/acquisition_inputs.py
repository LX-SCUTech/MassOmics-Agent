"""Acquisition scope: one explicit input, or a directory's immediate samples.

Ordinary nested directories are independent datasets, not implicit additions.
Vendor directories are atomic samples; their internal files are never samples.
"""
from pathlib import Path


ACQUISITION_SUFFIXES = frozenset({".raw", ".mzml", ".mzxml", ".cdf", ".nc", ".mzml.gz", ".mzxml.gz", ".d", ".wiff"})
VENDOR_DIRECTORY_SUFFIXES = frozenset({".d", ".raw", ".wiff"})


def is_acquisition_container(path: str | Path) -> bool:
    source = Path(path)
    return source.is_dir() and source.suffix.casefold() in VENDOR_DIRECTORY_SUFFIXES


def is_acquisition_file(path: Path) -> bool:
    return path.name.casefold().endswith(tuple(ACQUISITION_SUFFIXES)) and path.is_file()


def acquisition_root(input_path: str | Path) -> Path:
    """Use raw/ only when it holds the whole acquisition set."""
    root = Path(input_path)
    if not root.is_dir() or is_acquisition_container(root):
        return root
    nested = root / "raw"
    if nested.is_symlink():
        raise ValueError("RAW 输入目录不能是符号链接")
    if nested.is_dir() and acquisition_inputs(nested):
        if acquisition_inputs(root):
            raise ValueError("采集文件分散在输入根目录和 raw 子目录，请明确选择一个输入目录")
        return nested
    return root


def acquisition_inputs(input_path: str | Path) -> list[Path]:
    """List the declared nonrecursive acquisition scope without reading payloads."""
    source = Path(input_path)
    if source.is_file():
        return [source] if is_acquisition_file(source) else []
    if not source.is_dir():
        return []
    if is_acquisition_container(source):
        return [source]
    return sorted(path for path in source.iterdir() if not path.name.startswith(".")
                  and (is_acquisition_file(path) or is_acquisition_container(path)))


def is_internal_input(path: Path) -> bool:
    """Web session bookkeeping shared by planning and execution."""
    return path.name in {"metadata.user_locked", "metadata_alignment_note.txt"}
