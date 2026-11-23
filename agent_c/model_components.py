"""Strict PLS component identifiers shared by Agent C metric consumers.

The ropls producer writes ``component=comp1``, ``comp2``, ... (and reflects
numeric input as integers). Metrics must come from the numerically final fitted
component: lexicographic ordering would put ``comp10`` before ``comp2``, and
``pd.to_numeric(..., errors="coerce")`` silently drops the real labels. This
module validates every label, requires uniqueness, and selects by numeric value.
"""
from __future__ import annotations

import math
import numbers
import re

INTEGER_COMPONENT = re.compile(r"^(?:comp(?:onent)?)?([1-9]\d*)$", re.IGNORECASE)


def parse_component_index(value: object) -> int:
    """Return one positive integer component index or raise ``ValueError``."""
    if isinstance(value, bool) or type(value).__name__ in {"bool", "bool_"}:
        raise ValueError(f"component identifier must be an integer, got {value!r}")
    if isinstance(value, numbers.Integral):
        index = int(value)
    elif isinstance(value, numbers.Real):
        number = float(value)
        if not math.isfinite(number) or not number.is_integer():
            raise ValueError(f"component identifier must be an integer, got {value!r}")
        index = int(number)
    elif isinstance(value, str):
        match = INTEGER_COMPONENT.fullmatch(value.strip())
        if not match:
            raise ValueError(f"component identifier must be 'compN' or N, got {value!r}")
        index = int(match.group(1))
    else:
        raise ValueError(f"component identifier must be 'compN' or N, got {value!r}")
    if index < 1:
        raise ValueError(f"component identifier must be positive, got {value!r}")
    return index


def parse_component_indices(values) -> list[int]:
    """Validate all labels and reject duplicates instead of silently reusing rows."""
    indices = [parse_component_index(value) for value in values]
    duplicates = sorted({index for index in indices if indices.count(index) > 1})
    if duplicates:
        raise ValueError(f"duplicate component identifiers: {duplicates}")
    return indices


def select_final_component_row(frame, column: str = "component") -> tuple[dict, int]:
    """Return the unique row at the numerically largest component index."""
    if frame is None or len(frame) == 0 or column not in frame.columns:
        raise ValueError("PLS-DA metrics table is empty or lacks a component column")
    indices = parse_component_indices(frame[column].tolist())
    final_index = max(indices)
    selected = frame.loc[[index == final_index for index in indices]]
    if len(selected) != 1:
        raise ValueError("PLS metrics require exactly one final fitted component row")
    return selected.iloc[0].to_dict(), final_index
