"""图表适配器只提取事实。这一阶段不做现象识别，也不改图。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol


class FigureAdapter(Protocol):
    figure_type: str

    def extract_facts(self, results_dir: Path, figure: dict[str, Any]) -> dict[str, Any]:
        """Read result tables for one figure. Do not invent missing numbers."""
