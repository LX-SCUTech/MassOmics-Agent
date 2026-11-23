"""网页改图版本指针的本地桩。MassOmics C 只做首次出图，不维护 intent 版本链。"""
from __future__ import annotations

from pathlib import Path
from typing import Any


def find_effective_plot_rel(output_root: str | Path, name: str) -> dict[str, Any]:
    _ = output_root, name
    return {"effective_rel": None, "base": None, "original_rel": None}
