"""区分外观修改和统计阈值修改。Agent C 不重算 VIP 或 P 值。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

STYLE_KEYS = {
    "colors",
    "palette",
    "font_size",
    "legend",
    "title",
    "title_align",
    "figure_size",
    "marks",
    "cmap",
}
ANALYSIS_KEYS = {"thresholds", "vip_threshold", "log2fc_threshold", "padj_threshold", "pvalue_threshold"}
_FILTER_COLUMNS = {
    "volcano": ("log2fc", "log2foldchange", "pvalue", "p_value", "padj", "adj_p_value", "significant"),
    "vip_bar": ("vip",),
    "roc_auc_hist": ("auc", "roc_auc"),
}


def classify_plot_patch(patch: dict[str, Any] | None) -> dict[str, Any]:
    """Style edits do not recompute. Threshold edits are marked, but still do not recompute statistics."""
    style: dict[str, Any] = {}
    analysis: dict[str, Any] = {}
    for key, value in (patch or {}).items():
        if key in STYLE_KEYS or str(key).endswith("_color"):
            style[key] = value
        elif key in ANALYSIS_KEYS:
            analysis[key] = value
    if analysis:
        kind = "analysis"
    elif style:
        kind = "style"
    else:
        kind = "other"
    return {"kind": kind, "recompute": False, "style": style, "analysis": analysis}


def columns_allow_threshold(data_dir: str | Path, plot_type: str) -> tuple[bool, str]:
    """Allow a threshold line change only when the existing table already has a filter column."""
    from web_frontend.backend.plot_edit_registry import get_plot_spec, resolve_plot_data_file

    spec = get_plot_spec(plot_type)
    allowed = _FILTER_COLUMNS.get(plot_type)
    if spec is None or not allowed:
        return False, "这种图没有可筛选列。改颜色可以继续，改统计阈值不会重算 VIP 或 P 值。"
    path = resolve_plot_data_file(Path(data_dir), spec.data_files[0])
    if path is None or not path.is_file():
        return False, f"未找到 {spec.data_files[0]}，不能改统计阈值。"
    try:
        header = path.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
    except (OSError, IndexError):
        return False, f"无法读取 {path.name} 的列名，不能改统计阈值。"
    names = {part.strip().strip('"').lower() for part in header.split(",")}
    if not any(name in names for name in allowed):
        return False, "结果表没有可筛选列，Agent C 不重算 VIP 或 P 值。"
    return True, "只根据已有列更新图上的阈值线，不重算 VIP 或 P 值。"


def stale_threshold_mentions(
    markdown: str,
    old_thresholds: dict[str, Any] | None,
    new_thresholds: dict[str, Any] | None,
) -> list[str]:
    """Sentences that still quote the previous threshold after a threshold edit."""
    hits: list[str] = []
    old = old_thresholds or {}
    new = new_thresholds or {}
    context = ("阈值", "padj", "p<", "p <", "log2", "vip", "fdr", "显著")
    for key, new_value in new.items():
        old_value = old.get(key)
        if old_value is None or str(old_value) == str(new_value):
            continue
        token = str(old_value)
        for line in markdown.splitlines():
            if token in line and any(word in line.lower() for word in context):
                text = line.strip()
                if text and text not in hits:
                    hits.append(text)
    return hits
