"""Read-only, bounded inspection of tabular inputs for Agent B decisions."""
from __future__ import annotations

import csv
from collections import Counter
from itertools import islice
from pathlib import Path
from typing import Any


def probe_table(path: str | Path, *, sample_rows: int = 5000, head_rows: int = 5) -> dict[str, Any]:
    requested = str(path or "").strip()
    if not requested:
        return {"status": "missing_input", "reason": "inspect_data requires path, input_dir, or metadata_csv"}
    source = Path(requested).expanduser().resolve()
    if source.is_dir():
        def tabular_files(pattern):
            return (item for item in source.glob(pattern)
                    if item.suffix.lower() in {".csv", ".tsv"} and item.is_file()
                    and item.resolve().is_relative_to(source))

        candidates = list(islice(tabular_files("*"), 20))
        if not candidates:
            candidates = list(islice(tabular_files("*/*"), 20))
            candidates.extend(islice(tabular_files("*/*/*"), 20 - len(candidates)))
        if not candidates:
            return {"status": "missing_input", "path": str(source), "reason": "no CSV or TSV within two subdirectory levels"}
        if len(candidates) != 1:
            return {"status": "ambiguous_input", "path": str(source),
                    "candidates": sorted(item.relative_to(source).as_posix() for item in candidates)}
        source = candidates[0]
    if not source.is_file() or source.suffix.lower() not in {".csv", ".tsv"}:
        return {"status": "unsupported_input", "path": str(source)}

    delimiter = "\t" if source.suffix.lower() == ".tsv" else ","
    head: list[dict[str, str]] = []
    category_counts: dict[str, Counter] = {}
    row_count = 0
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        columns = [str(name or "").strip() for name in (reader.fieldnames or [])]
        if not columns:
            return {"status": "invalid_input", "path": str(source), "reason": "missing header"}
        missing = {name: 0 for name in columns}
        for row in reader:
            if row_count >= max(1, sample_rows):
                break
            row_count += 1
            if len(head) < head_rows:
                head.append({key: str(row.get(key) or "") for key in columns})
            for column in columns:
                value = str(row.get(column) or "").strip()
                if not value or value.lower() in {"na", "nan", "null", "none"}:
                    missing[column] += 1
                else:
                    counts = category_counts.setdefault(column, Counter())
                    if value in counts or len(counts) < 100:
                        counts[value] += 1
    categories = {column: dict(counts.most_common(20)) for column, counts in category_counts.items()
                  if 1 < len(counts) <= 20}
    return {"status": "ok", "path": str(source), "columns": columns,
            "observed_rows": row_count, "sample_limit": sample_rows,
            "missing_fraction": {name: round(count / row_count, 6) if row_count else 0.0
                                 for name, count in missing.items()},
            "category_counts": categories, "head": head}
