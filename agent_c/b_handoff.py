"""Agent B → Agent C 交接：认 ``<工具名称>/结果/`` 布局与标准化文件名。

C 不 import B 的工具代码。B 只要把约定文件写进 results_dir（可嵌套），C 就能出图。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from agent_c.compat.active_artifacts import is_invalidated_artifact

RESULTS_LEAF = "结果"

# 逻辑名 → B 实际文件名（与 contract.STANDARD_RESULT_FILES 对齐，供文档与测试）
B_CANONICAL_FILES: dict[str, tuple[str, ...]] = {
    "pca_scores": ("pca_scores.csv",),
    "plsda_scores": ("plsda_scores.csv",),
    "volcano": ("volcano_results.csv", "differential_metabolites.csv"),
    "vip": ("vip_scores.csv",),
    "heatmap_vip": ("heatmap_top_vip_matrix.csv",),
    "feature_table": (
        "feature_table.csv",
        "feature_table_filtered.csv",
        "feature_table_filtered_imputed.csv",
    ),
    "annotation": (
        "sirius_annotation_result.csv",
        "all_camera_annotated.csv",
        "library_matches.csv",
        "annotated_features.csv",
    ),
}

# B 工具目录名（catalog keyword）→ 该步常产出的图数据
TOOL_TO_PLOTS: dict[str, tuple[str, ...]] = {
    "mixOmics": ("pca", "plsda", "volcano", "vip_bar", "heatmap_vip"),
    "CAMERA": (),
    "kNN": (),
    "SIRIUS": (),
    "XCMS-Centwave": (),
    "GNPS": ("cosine_hist", "degree_hist", "family_size", "network_topology"),
}


def is_tool_result_dir(path: Path) -> bool:
    return path.is_dir() and path.name == RESULTS_LEAF and not is_invalidated_artifact(path)


def list_tool_result_dirs(results_dir: str | Path) -> list[Path]:
    root = Path(results_dir)
    if not root.is_dir():
        return []
    found: list[Path] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or is_invalidated_artifact(child):
            continue
        leaf = child / RESULTS_LEAF
        if leaf.is_dir():
            found.append(leaf)
    return found


def handoff_summary(results_dir: str | Path) -> dict[str, Any]:
    """给编排器/CLI 看 B 目录里有哪些约定文件（不渲染）。"""
    root = Path(results_dir)
    tool_dirs = list_tool_result_dirs(root)
    files: dict[str, str] = {}
    if root.is_dir():
        names = {p.name: str(p) for p in root.rglob("*")
                 if p.is_file() and not is_invalidated_artifact(p)}
        for logical, aliases in B_CANONICAL_FILES.items():
            hit = next((a for a in aliases if a in names), None)
            if hit:
                files[logical] = names[hit]
    return {
        "results_dir": str(root),
        "layout": f"<对话>/<工具名称>/{RESULTS_LEAF}/",
        "tool_result_dirs": [str(p) for p in tool_dirs],
        "canonical_files": files,
        "note": "C 递归扫描 results_dir；优先使用名为「结果」的子目录中的 CSV。",
    }
