"""Allocate timestamp-only run directories atomically (Beijing time)."""

from __future__ import annotations

import argparse
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))
TIMESTAMP_FORMAT = "%Y%m%d_%H%M%S_%f"
TIMESTAMP_PATTERN = re.compile(r"[0-9]{8}_[0-9]{6}_[0-9]{6}\Z")


def create_run_directory(output_root: str | Path) -> Path:
    """Reserve a new directory; existing files, directories and links are never reused."""
    root = Path(output_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    instant = datetime.now(BEIJING)
    while True:
        candidate = root / instant.strftime(TIMESTAMP_FORMAT)
        try:
            candidate.mkdir()
        except FileExistsError:
            instant += timedelta(microseconds=1)
        else:
            return candidate


def existing_run_directory(output_root: str | Path, run_dir: str | Path) -> Path:
    """Validate a directory already reserved by the A/B orchestrator."""
    path = Path(run_dir).absolute()
    root = Path(output_root).expanduser().resolve()
    if (not TIMESTAMP_PATTERN.fullmatch(path.name) or path.is_symlink()
            or not path.is_dir() or path.resolve().parent != root):
        raise ValueError("run directory must be an existing timestamp directory directly under outputspace")
    return path.resolve()


def main() -> None:
    from src.runtime_paths import resolve_runtime_paths

    parser = argparse.ArgumentParser(description="Create a timestamp-only MOA output directory")
    parser.add_argument("--root", default=None, help="Output root (default: configured outputspace)")
    args = parser.parse_args()
    print(create_run_directory(args.root or resolve_runtime_paths().outputspace))


if __name__ == "__main__":
    main()
