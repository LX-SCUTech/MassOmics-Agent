"""网页会话路径的本地桩：MassOmics 侧没有 inputspace 会话，只保留目录名常量。"""
from __future__ import annotations

from pathlib import Path

EDITED_PLOTS_SUBDIR = "edited_plots"
MERGED_FIGURES_SUBDIR = "merged_figures"


def edited_plots_dir(session_output_root: str | Path) -> Path:
    path = Path(session_output_root) / EDITED_PLOTS_SUBDIR
    return path
