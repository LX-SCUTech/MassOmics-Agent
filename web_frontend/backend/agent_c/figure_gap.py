"""把论文图分成可画、缺文件、不画三类。不补造湿实验数值。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

EXTERNAL_TABLE_FILES = (
    "tea_constituents.csv",
    "bioactivity_assays.csv",
    "sensory_scores.csv",
    "correlation_matrix.csv",
)

FIGURE_CLASS_BY_PLOT = {
    "constituent_bar": "external_table",
    "bioactivity_bar": "external_table",
    "sensory_scores": "external_table",
    "correlation_heatmap": "external_table",
    "feature_group_plot": "interpretive",
    "ordered_group_trend": "interpretive",
    "class_subset_bar": "interpretive",
    "relative_abundance_heatmap": "interpretive",
    "hca_heatmap": "interpretive",
    "paper_fig2_composite": "interpretive",
    "paper_fig5_composite": "interpretive",
    "panel_composite": "interpretive",
}

STATUS_DRAWABLE = "drawable"
STATUS_MISSING = "missing_file"
STATUS_SCHEMATIC = "schematic"


def figure_class_of(fig: dict[str, Any]) -> str:
    explicit = str(fig.get("figure_class") or "").strip()
    if explicit in {"workflow", "interpretive", "external_table", "schematic"}:
        return explicit
    return FIGURE_CLASS_BY_PLOT.get(str(fig.get("plot_type") or ""), "workflow")


def classify_figure(fig: dict[str, Any], present_names: set[str]) -> dict[str, Any]:
    """对照已有文件名给出一张图的状态。"""
    kind = figure_class_of(fig)
    sources = [str(name) for name in (fig.get("source_files") or [])]
    missing = [name for name in sources if name not in present_names]
    if str(fig.get("source_mode") or "all") == "any" and sources and len(missing) < len(sources):
        missing = []
    if kind == "schematic":
        status = STATUS_SCHEMATIC
        note = "非代谢组数据图，不渲染"
    elif not missing:
        status = STATUS_DRAWABLE
        note = "对应数据表已在结果目录或上传目录"
    else:
        status = STATUS_MISSING
        if kind == "external_table":
            note = "需要与样本或组别对齐的外部实测表，不从论文抄数，也不由分析流程生成"
        elif str(fig.get("plot_type") or "") == "plsda_permutation":
            note = "没有置换结果就不画置换图"
        else:
            note = "结果目录和上传目录都没有这张图需要的表"
    return {
        "figure_id": fig.get("figure_id"),
        "title": fig.get("title"),
        "plot_type": fig.get("plot_type"),
        "figure_class": kind,
        "status": status,
        "source_files": sources,
        "missing_files": missing,
        "note": note,
    }


def classify_recipe_figures(
    recipe: dict[str, Any],
    present_names: set[str],
) -> list[dict[str, Any]]:
    return [classify_figure(fig, present_names) for fig in (recipe.get("figures") or []) if isinstance(fig, dict)]


def format_figure_gap_markdown(rows: list[dict[str, Any]]) -> str:
    lines = ["## 论文图缺口", ""]
    labels = {
        STATUS_DRAWABLE: "可画",
        STATUS_MISSING: "缺文件",
        STATUS_SCHEMATIC: "非代谢组图",
    }
    for status in (STATUS_DRAWABLE, STATUS_MISSING, STATUS_SCHEMATIC):
        group = [row for row in rows if row.get("status") == status]
        lines.append(f"### {labels[status]}（{len(group)}）")
        if not group:
            lines.append("- 无")
        for row in group:
            missing = ", ".join(row.get("missing_files") or []) or "—"
            lines.append(
                f"- **{row.get('figure_id') or '图'}** `{row.get('plot_type')}` "
                f"[{row.get('figure_class')}] {row.get('note')}"
                + (f"；缺 `{missing}`" if row.get("missing_files") else "")
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def table_aligns_with_metadata(path: Path, metadata_csv: str | Path | None) -> tuple[bool, str]:
    """外部表的组别或样本必须能对上 metadata。相关矩阵按变量名使用。"""
    if path.name == "correlation_matrix.csv":
        return True, "相关矩阵按变量名使用，不要求样本行"
    if not metadata_csv or not Path(metadata_csv).is_file():
        return False, "没有 metadata.csv，无法核对样本或组别"
    import pandas as pd

    table = pd.read_csv(path)
    meta = pd.read_csv(metadata_csv)
    groups = {str(v) for v in meta["Group"].tolist()} if "Group" in meta.columns else set()
    samples = {str(v) for v in meta["Sample"].tolist()} if "Sample" in meta.columns else set()
    keys = groups | samples
    for column in ("grade", "Sample", "sample", "Group"):
        if column not in table.columns:
            continue
        values = {str(v) for v in table[column].tolist()}
        if values & keys:
            return True, ""
        return False, f"{path.name} 的 {column} 与 metadata 的 Sample/Group 对不上"
    return False, f"{path.name} 没有 grade、Sample 或 Group 列，不能和样本对齐"


def index_external_tables(
    inventory: dict[str, Any],
    extra_dirs: list[str | Path | None],
    *,
    metadata_csv: str | Path | None = None,
) -> list[str]:
    """把上传目录里、且能对上 metadata 的外部表并进清点。不复制文件。"""
    from web_frontend.backend.plot_edit_registry import PLOT_SPECS, plot_spec_data_ready, resolve_plot_data_file

    names = {str(item.get("name") or "") for item in (inventory.get("files") or [])}
    added: list[str] = []
    warnings = inventory.setdefault("warnings", [])
    for raw in extra_dirs:
        if not raw:
            continue
        directory = Path(raw)
        if not directory.is_dir():
            continue
        for filename in EXTERNAL_TABLE_FILES:
            if filename in names:
                continue
            path = directory / filename
            if not path.is_file():
                continue
            ok, reason = table_aligns_with_metadata(path, metadata_csv)
            if not ok:
                warnings.append(reason)
                continue
            inventory.setdefault("files", []).append(
                {
                    "rel": filename,
                    "name": filename,
                    "suffix": ".csv",
                    "size": path.stat().st_size,
                    "origin": "upload",
                }
            )
            names.add(filename)
            added.append(filename)
            for spec in PLOT_SPECS:
                if filename not in spec.data_files:
                    continue
                if not plot_spec_data_ready(directory, spec):
                    continue
                inventory.setdefault("plottable", []).append(
                    {
                        "plot_type": spec.plot_type,
                        "stem": spec.stem_prefix,
                        "title": spec.default_title,
                        "data_dir": str(directory),
                        "data_files": {
                            name: str(resolve_plot_data_file(directory, name) or "")
                            for name in spec.data_files
                        },
                        "existing_png": None,
                        "origin": "upload",
                    }
                )
    return added
