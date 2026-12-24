from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .semantic_plot_renderer import _base_spec, _legend, _axis
from . import plot_language as pl
from .rank_axis import apply_rank_axis, rank_spec

from .paper_plot_helpers import save_figure_png_svg
from .plot_fonts import cjk_fontproperties
import matplotlib.pyplot as plt

def _cjk(size: float | int | None = None, *, bold: bool = False):
    return cjk_fontproperties(size=size, bold=bold)


def _vip_identity_frame(data_dir: Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    """把 VIP 特征 ID 连到 m/z、RT。log2FC 全缺失时不生成方向。"""
    from agent_c.plotting.paper_plot_helpers import join_vip_volcano

    frame = join_vip_volcano(data_dir)
    audit: dict[str, Any] = {
        "n_vip": int(frame["Feature"].nunique()),
        "duplicate_feature_ids": int(frame["Feature"].duplicated().sum()),
        "vip_min": float(frame["VIP"].min()),
        "vip_max": float(frame["VIP"].max()),
        "log2fc_matched": 0,
        "log2fc_finite": 0,
        "unmatched_to_differential": None,
        "color_by_log2fc": False,
    }
    audit["direction_reason"] = frame.attrs["direction_reason"]
    if "log2FC" in frame:
        effects = pd.to_numeric(frame["log2FC"], errors="coerce")
        finite = np.isfinite(effects)
        audit["unmatched_to_differential"] = int(effects.isna().sum())
        audit["log2fc_matched"] = int(effects.notna().sum())
        audit["log2fc_finite"] = int(finite.sum())
        audit["color_by_log2fc"] = bool((finite & effects.ne(0)).any())
    matrix_path = data_dir / "vip_scores_matrix.csv"
    if matrix_path.is_file():
        matrix = pd.read_csv(matrix_path, dtype={"Feature": str})
        value_cols = [c for c in matrix.columns if c != "Feature"]
        if value_cols and "Feature" in matrix.columns:
            from agent_c.model_components import parse_component_indices
            component_indices = parse_component_indices(value_cols)
            component_cols = list(zip(component_indices, value_cols))
            last = max(component_cols)[1]
            matrix = matrix.copy()
            matrix["Feature"] = matrix["Feature"].str.strip()
            matrix[last] = pd.to_numeric(matrix[last], errors="coerce")
            check = frame.merge(matrix[["Feature", last]], on="Feature", how="left")
            delta = (check["VIP"] - check[last]).abs()
            audit["vip_matrix_column"] = last
            audit["vip_matches_last_component"] = int(delta.fillna(1).le(1e-8).sum())
            audit["vip_matrix_mismatch"] = int((~delta.fillna(1).le(1e-8)).sum())
    return frame, audit


def _vip_model_note(data_dir: Path, threshold: float | None, audit: dict[str, Any]) -> str:
    """图注只引用结果目录里已经写出的模型信息。"""
    groups = ""
    summary = data_dir / "statistical_analysis_mixomics_summary.txt"
    if summary.is_file():
        for line in summary.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("groups:"):
                groups = line.split(":", 1)[1].strip().replace(" | ", ", ")
            elif line.startswith("transform_method:"):
                audit["transform"] = line.split(":", 1)[1].strip()
            elif line.startswith("vip_operator:"):
                audit["vip_operator"] = line.split(":", 1)[1].strip()
    cv_path = data_dir / "plsda_cv_results.txt"
    cv_bits = []
    if cv_path.is_file():
        for line in cv_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("folds="):
                cv_bits.append(line.strip())
                audit["cv"] = line.strip()
            elif line.startswith("R2Y"):
                cv_bits.append(line.strip())
                audit["model_fit"] = line.strip()
    lines = [f"Groups: {groups}."] if groups else []
    if threshold is not None:
        lines.append(f"Dashed reference line at VIP = {threshold:g}.")
    if not audit.get("color_by_log2fc"):
        lines.append("Bars are shown in one color. No direction is assigned.")
    if cv_bits:
        lines.append("Validation: " + "; ".join(cv_bits) + ".")
    return "\n".join(lines)


def render_vip_bar_png(
    data_dir: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    """VIP 条形图。纵轴用特征 ID + m/z + RT。log2FC 不可用时不按方向着色。"""
    from agent_c.plotting.paper_plot_helpers import (
        direction_from_log2fc,
        show_grid_enabled,
    )
    from agent_c.plotting.plot_theme import vip_threshold_from_config, vip_display_top_n

    root = Path(data_dir)
    frame, audit = _vip_identity_frame(root)
    top_n = vip_display_top_n(plot_config)
    ranked = frame.dropna(subset=["VIP"]).sort_values("VIP", ascending=False, kind="stable")
    audit["n_unique_vip_values"] = int(frame["VIP"].nunique(dropna=True))
    audit["top_checked"] = [
        {"feature": str(row.Feature), "vip": float(row.VIP)}
        for row in ranked.head(top_n).itertuples(index=False)
    ]
    top = ranked.head(top_n).iloc[::-1]
    colors = plot_config.get("colors") or {}
    up_color = colors.get("upregulated", "#E64B35")
    down_color = colors.get("downregulated", "#4DBBD5")
    bar_color = colors.get("bar_color", "#3C5488")
    threshold = vip_threshold_from_config(plot_config)
    use_direction = any(direction_from_log2fc(value) != "unknown" for value in top.get("log2FC", []))
    audit["color_by_log2fc"] = use_direction
    bar_colors = []
    labels = []
    for _, row in top.iterrows():
        if use_direction:
            direction = direction_from_log2fc(row.get("log2FC"))
            bar_colors.append({"up": up_color, "down": down_color}.get(direction, bar_color))
        else:
            bar_colors.append(bar_color)
        parts = [str(row["Feature"])]
        mz = row.get("mz", row.get("precursor_mz"))
        rt = row.get("rt_med", row.get("rt"))
        try:
            if pd.notna(mz):
                parts.append(f"m/z {float(mz):.3f}")
        except (TypeError, ValueError):
            pass
        try:
            if pd.notna(rt):
                parts.append(f"RT {float(rt):.2f}")
        except (TypeError, ValueError):
            pass
        labels.append("  ".join(parts))
    fs = plot_config.get("font_size") or {}
    values = top["VIP"].to_numpy(dtype=float)
    fig_w, fig_h = plot_config.get("figure_size") or [9.2, max(6.2, 0.30 * len(top) + 2.2)]
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")
    ax.barh(range(len(top)), values, color=bar_colors, edgecolor="white", height=0.72)
    if threshold is not None:
        ax.axvline(threshold, color=colors.get("threshold_color", "#666666"), linestyle="--", linewidth=1.1)
        ax.text(
            threshold,
            1.01,
            f"VIP = {threshold:g}",
            transform=ax.get_xaxis_transform(),
            ha="center",
            va="bottom",
            fontproperties=_cjk(8),
            color="#444444",
        )
    for i, val in enumerate(values):
        ax.annotate(f"{val:.3f}", (val, i), xytext=(3, 0), textcoords="offset points",
                    va="center", ha="left", fontproperties=_cjk(7), color="#333333")
    ax.set_xlim(0, max(float(values.max()) if len(values) else 1, threshold or 0) * 1.12 or 1)
    ax.set_yticks(range(len(top)))
    ax.set_yticklabels(labels, fontproperties=_cjk(fs.get("label", 8)))
    language = pl.language_of(plot_config)
    ax.set_xlabel("VIP 得分" if language == "zh" else "VIP score", fontproperties=_cjk(fs.get("axis", 11)))
    audit["rank_axis_zoomed"] = apply_rank_axis(ax, values, plot_config)
    audit["x_limits"] = list(ax.get_xlim())
    ax.set_ylabel(pl.text("feature", language), fontproperties=_cjk(fs.get("axis", 10)))
    ax.set_title(pl.title_for("vip_bar", plot_config.get("title"), language), loc="left", pad=14, fontproperties=_cjk(fs.get("title", 14), bold=True))
    if use_direction:
        note = _vip_model_note(root, threshold, audit) + " Color indicates the sign of log2FC where available."
    else:
        shown = audit["top_checked"]
        lo = shown[-1]["vip"] if shown else float("nan")
        hi = shown[0]["vip"] if shown else float("nan")
        note = (
            _vip_model_note(root, threshold, audit)
            + f"\nTop {len(shown)} span {lo:.3f}–{hi:.3f}. "
            + f"{audit['n_unique_vip_values']} unique VIP values in the source table."
        )
    if language == "zh":
        note = f"展示 {len(top)} 个特征。"
        if threshold is not None:
            note += f"虚线为 VIP = {threshold:g} 的显示参考线。"
        note += "有可用方向的特征按 log2FC 正负着色。" if use_direction else "使用统一颜色。"
    fig.tight_layout(rect=(0, 0.16, 1, 1))
    fig.text(0.01, 0.01, note, ha="left", va="bottom", fontproperties=_cjk(7.5), color="#555555", wrap=True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    if show_grid_enabled(plot_config):
        ax.grid(True, axis="x", color="#ebebeb", linewidth=0.6)
        ax.set_axisbelow(True)
    else:
        ax.grid(False)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        save_figure_png_svg(fig, out, dpi=300, bbox_inches="tight")
    finally:
        plt.close(fig)
    ranked.head(top_n).to_csv(out.with_name("vip_top_checked.csv"), index=False)
    audit["displayed_top_n"] = int(len(top))
    audit["vip_threshold"] = threshold
    audit["threshold_basis"] = "plot_config display reference only" if threshold is not None else None
    (out.with_suffix(".audit.json")).write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out


def _vip_bar_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    from agent_c.plotting.paper_plot_helpers import (
        direction_from_log2fc,
        join_vip_volcano,
    )
    from agent_c.plotting.plot_theme import vip_threshold_from_config, vip_display_top_n

    frame = join_vip_volcano(data_dir)
    if "Feature" not in frame.columns or "VIP" not in frame.columns:
        raise ValueError("vip_scores.csv 缺少 Feature / VIP 列")
    top_n = vip_display_top_n(plot_config)
    top = frame.dropna(subset=["VIP"]).sort_values("VIP", ascending=False, kind="stable").head(top_n)
    colors = plot_config.get("colors") or {}
    up_color = colors.get("upregulated", "#E64B35")
    down_color = colors.get("downregulated", "#4DBBD5")
    unk_color = colors.get("bar_color", "#3C5488")
    threshold = vip_threshold_from_config(plot_config)
    values = []
    for index, (_, row) in enumerate(top.iterrows()):
        direction = direction_from_log2fc(row.get("log2FC"))
        label = str(row["Feature"])
        mz = row.get("precursor_mz")
        if pd.notna(mz):
            try:
                label = f"{label} ({float(mz):.4f})"
            except (TypeError, ValueError):
                pass
        values.append(
            {
                "feature": label,
                "vip": float(row["VIP"]),
                "order": index,
                "direction": {"up": "log2FC > 0", "down": "log2FC < 0"}.get(direction, "no FC"),
            }
        )
    spec = _base_spec(plot_config, values)
    bar_layer = {
        "mark": {
            "type": "bar",
            "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85),
        },
        "encoding": {
            "y": {
                "field": "feature",
                **_axis(plot_config, "y", "Feature", axis_type="nominal"),
                "sort": {"field": "order", "order": "ascending"},
            },
            "x": {"field": "vip", **_axis(plot_config, "x", "VIP", zero=True)},
            "color": {
                "field": "direction",
                "type": "nominal",
                "scale": {
                    "domain": ["log2FC > 0", "log2FC < 0", "no FC"],
                    "range": [up_color, down_color, unk_color],
                },
                "legend": _legend(plot_config, title="Direction"),
            },
            "tooltip": [
                {"field": "feature", "type": "nominal"},
                {"field": "vip", "type": "quantitative", "format": ".3f"},
                {"field": "direction", "type": "nominal"},
            ],
        },
    }
    if all(row["direction"] == "no FC" for row in values):
        bar_layer["encoding"]["color"] = {"value": unk_color}
        bar_layer["encoding"]["tooltip"].pop()
    spec["layer"] = [bar_layer]
    if threshold is not None:
        from agent_c.plotting.semantic_plot_renderer import vip_reference_layer
        spec["layer"].append(vip_reference_layer(threshold, colors))
    return rank_spec(spec, plot_config)
