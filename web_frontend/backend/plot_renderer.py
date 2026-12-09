"""基于 matplotlib 的轻量作图重绘（避免 Plotly 后端开销）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from agent_c.plotting.paper_plot_helpers import save_figure_png_svg
from agent_c.plotting.volcano_data import prepare_volcano_frame

from web_frontend.backend.plot_fonts import cjk_fontproperties, configure_matplotlib_cjk
from web_frontend.backend.plot_theme import (
    DEFAULT_PALETTE,
    echarts_config_path_for_png,
    plot_config_path_for_png,
    resolve_volcano_thresholds,
)

configure_matplotlib_cjk()


def _cjk(size: float | int | None = None, *, bold: bool = False):
    return cjk_fontproperties(size=size, bold=bold)


def _group_color(palette: dict[str, str], group: str, index: int) -> str:
    return palette.get(str(group), DEFAULT_PALETTE[index % len(DEFAULT_PALETTE)])


def build_echarts_option(
    *,
    scores: np.ndarray,
    groups: list[str],
    sample_names: list[str],
    axis_names: list[str],
    plot_config: dict[str, Any],
) -> dict[str, Any]:
    """生成 ECharts option，供前端轻量预览（不依赖 Plotly）。"""
    x_idx = max(0, int(plot_config["components"][0]) - 1)
    y_idx = max(0, int(plot_config["components"][1]) - 1)
    ncol = scores.shape[1]
    x_idx = min(x_idx, ncol - 1)
    y_idx = min(y_idx, ncol - 1)
    if x_idx == y_idx and ncol >= 2:
        y_idx = 1

    palette = plot_config.get("palette") or {}
    legend_title, color_type = score_color_meta(plot_config)
    ordered_groups: list[str] = []
    seen: set[str] = set()
    for group in groups:
        g = str(group)
        if g not in seen:
            seen.add(g)
            ordered_groups.append(g)

    series = []
    if color_type == "quantitative":
        points = []
        for j, group in enumerate(groups):
            try:
                val = float(group)
            except (TypeError, ValueError):
                val = None
            points.append(
                {
                    "name": sample_names[j].replace(".mzML", "").replace(".mzml", ""),
                    "value": [float(scores[j, x_idx]), float(scores[j, y_idx]), val],
                }
            )
        series.append(
            {
                "name": legend_title,
                "type": "scatter",
                "symbolSize": 11,
                "data": points,
            }
        )
    else:
        for i, group in enumerate(ordered_groups):
            mask = np.array([str(g) == group for g in groups], dtype=bool)
            points = [
                {
                    "name": sample_names[j].replace(".mzML", "").replace(".mzml", ""),
                    "value": [float(scores[j, x_idx]), float(scores[j, y_idx])],
                }
                for j, m in enumerate(mask)
                if m
            ]
            series.append(
                {
                    "name": group,
                    "type": "scatter",
                    "symbolSize": 11,
                    "itemStyle": {"color": _group_color(palette, group, i)},
                    "label": {
                        "show": bool(plot_config.get("show_sample_labels", True)),
                        "position": "top",
                        "fontSize": plot_config.get("font_size", {}).get("label", 10),
                    },
                    "data": points,
                }
            )

    fs = plot_config.get("font_size") or {}
    return {
        "title": {
            "text": plot_config.get("title", ""),
            "textStyle": {"fontSize": fs.get("title", 16)},
        },
        "tooltip": {"trigger": "item"},
        "legend": {
            "top": 10,
            "textStyle": {"fontSize": fs.get("legend", 11)},
        },
        "grid": {"left": 60, "right": 30, "top": 70, "bottom": 60},
        "xAxis": {
            "name": axis_names[x_idx],
            "nameTextStyle": {"fontSize": fs.get("axis", 12)},
            "axisLabel": {"fontSize": fs.get("axis", 12)},
            "splitLine": {"lineStyle": {"color": "#ebebeb"}},
        },
        "yAxis": {
            "name": axis_names[y_idx],
            "nameTextStyle": {"fontSize": fs.get("axis", 12)},
            "axisLabel": {"fontSize": fs.get("axis", 12)},
            "splitLine": {"lineStyle": {"color": "#ebebeb"}},
        },
        "series": series,
    }


def _networkx_from_tables(data_dir: str | Path):
    """用已有节点/边表组装图，交给师兄的网络作图函数，不重新计算网络。"""
    import networkx as nx

    from web_frontend.backend.plot_edit_registry import resolve_plot_data_file

    root = Path(data_dir)
    nodes_path = resolve_plot_data_file(root, "network_nodes.csv")
    if nodes_path is None:
        raise FileNotFoundError("缺少 network_nodes.csv / fbmn_nodes.csv")
    nodes = pd.read_csv(nodes_path)
    id_col = "feature_id" if "feature_id" in nodes.columns else "node_id"
    graph = nx.Graph()
    for record in nodes.to_dict("records"):
        node_id = str(record.get(id_col) or "").strip()
        if not node_id:
            continue
        attrs = {key: value for key, value in record.items() if key != id_col}
        graph.add_node(node_id, **attrs)
    edges_path = resolve_plot_data_file(root, "network_edges.csv")
    if edges_path is not None:
        edges = pd.read_csv(edges_path)
        if {"source", "target"}.issubset(edges.columns):
            for record in edges.to_dict("records"):
                source = str(record.get("source") or "").strip()
                target = str(record.get("target") or "").strip()
                if source and target:
                    graph.add_edge(source, target, **record)
    return graph


def _axis_names_with_explained_variance(data_dir: Path, axis_names: list[str]) -> list[str]:
    """把已写出的解释率接到轴名上。对不上分量名时不编造百分数。"""
    from agent_c.plotting.plot_renderer import (
        annotate_axis_names_with_explained_variance,
        load_explained_variance,
    )

    kind = "pca" if str(axis_names[0]).upper().startswith("PC") else "plsda"
    variance = load_explained_variance(data_dir / f"{kind}_scores.csv")
    values = dict(variance.get("values") or {})
    folded = {key.replace(" ", "").lower(): value for key, value in values.items()}
    aligned = {}
    for name in axis_names:
        key = str(name)
        if key in values:
            aligned[key] = values[key]
            continue
        hit = folded.get(key.replace(" ", "").lower())
        if hit is not None:
            aligned[key] = hit
    variance = dict(variance)
    variance["values"] = aligned
    variance["plot_type"] = kind
    return annotate_axis_names_with_explained_variance(list(axis_names), variance)


_NPG_GROUP_COLORS = (
    "#E64B35",
    "#4DBBD5",
    "#00A087",
    "#3C5488",
    "#F39B7F",
    "#8491B4",
    "#91D1C2",
    "#DC0000",
)


def _assign_group_colors(groups: list[str], explicit: dict[str, Any] | None) -> dict[str, str]:
    """组别颜色：配置里写明的优先；缺的按组名排序使用 NPG 色，保证 PCA、PLS-DA 和热图同色。"""
    filled = {
        str(key): str(value)
        for key, value in (explicit or {}).items()
        if isinstance(value, str) and value.startswith("#")
    }
    missing = [name for name in sorted({str(group) for group in groups}) if name not in filled]
    for index, name in enumerate(missing):
        filled[name] = _NPG_GROUP_COLORS[index % len(_NPG_GROUP_COLORS)]
    return filled


def render_score_plot_png(
    *,
    scores: np.ndarray,
    groups: list[str],
    sample_names: list[str],
    axis_names: list[str],
    plot_config: dict[str, Any],
    output_path: str | Path,
    data_dir: str | Path | None = None,
    plot_type: str = "",
    metadata_csv: str | Path | None = None,
) -> Path:
    """PCA / PLS-DA 得分图；默认 SIMCA，显式 score_style=ggplot 时用 ggplot 风格。

    OPLS-DA 不套用这两种风格，继续使用原有 Web 版式。
    """
    from agent_c.plotting.plot_renderer import render_score_plot_png as shared_render_score_plot_png

    resolved_type = str(plot_type or (plot_config or {}).get("plot_type") or "").strip().casefold()
    if resolved_type not in {"pca", "plsda", "oplsda"}:
        resolved_type = "pca" if str(axis_names[0]).upper().startswith("PC") else "plsda"
    if resolved_type in {"pca", "plsda"}:
        return shared_render_score_plot_png(
            scores=scores,
            groups=[str(group) for group in groups],
            sample_names=[str(name) for name in sample_names],
            axis_names=[str(name) for name in axis_names],
            plot_config=plot_config,
            output_path=output_path,
            data_dir=data_dir,
            plot_type=resolved_type,
            metadata_csv=metadata_csv,
        )
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    x_idx = max(0, int(plot_config["components"][0]) - 1)
    y_idx = max(0, int(plot_config["components"][1]) - 1)
    ncol = scores.shape[1]
    x_idx = min(x_idx, ncol - 1)
    y_idx = min(y_idx, ncol - 1)
    if x_idx == y_idx and ncol >= 2:
        y_idx = 1

    palette = plot_config.get("palette") or {}
    fs = plot_config.get("font_size") or {}
    fig_w, fig_h = plot_config.get("figure_size") or [10.0, 8.0]

    legend_title, color_type = score_color_meta(plot_config)
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")

    from web_frontend.backend.paper_plot_helpers import (
        axis_title_with_variance,
        confidence_ellipse_params,
        ellipse_enabled,
        is_qc_label,
        read_explained_variance,
        show_grid_enabled,
    )
    from matplotlib.patches import Ellipse

    x_idx = max(0, int(plot_config["components"][0]) - 1)
    y_idx = max(0, int(plot_config["components"][1]) - 1)
    ncol = scores.shape[1]
    x_idx = min(x_idx, ncol - 1)
    y_idx = min(y_idx, ncol - 1)
    if x_idx == y_idx and ncol >= 2:
        y_idx = 1

    palette = plot_config.get("palette") or {}
    fs = plot_config.get("font_size") or {}
    fig_w, fig_h = plot_config.get("figure_size") or [10.0, 8.0]

    legend_title, color_type = score_color_meta(plot_config)
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")

    from web_frontend.backend.paper_plot_helpers import (
        axis_title_with_variance,
        confidence_ellipse_params,
        ellipse_enabled,
        is_qc_label,
        read_explained_variance,
        show_grid_enabled,
    )
    from matplotlib.patches import Ellipse

    ratios: list[float] = []
    try:
        ptype = "pca" if str(axis_names[0]).upper().startswith("PC") else "plsda"
        ratios = read_explained_variance(Path(data_dir) if data_dir else Path(output_path).parent, ptype)
    except Exception:
        ratios = []
    x_label = axis_title_with_variance(
        axis_names[x_idx],
        ratios[x_idx] if x_idx < len(ratios) else None,
    )
    y_label = axis_title_with_variance(
        axis_names[y_idx],
        ratios[y_idx] if y_idx < len(ratios) else None,
    )

    if color_type == "quantitative":
        try:
            nums = np.array([float(g) if g == g else np.nan for g in groups], dtype=float)
        except (TypeError, ValueError):
            nums = np.full(len(groups), np.nan)
        sc = ax.scatter(
            scores[:, x_idx],
            scores[:, y_idx],
            c=nums,
            s=70,
            cmap="viridis",
            alpha=0.9,
            edgecolors="white",
            linewidths=0.8,
        )
        cbar = fig.colorbar(sc, ax=ax)
        cbar.set_label(legend_title, fontproperties=_cjk(fs.get("legend", 11)))
        if plot_config.get("show_sample_labels", True):
            for j in range(len(groups)):
                label = sample_names[j].replace(".mzML", "").replace(".mzml", "")
                ax.annotate(
                    label,
                    (scores[j, x_idx], scores[j, y_idx]),
                    textcoords="offset points",
                    xytext=(0, 6),
                    ha="center",
                    fontproperties=_cjk(fs.get("label", 10)),
                    color="#111827",
                )
    else:
        ordered_groups: list[str] = []
        seen: set[str] = set()
        for group in groups:
            g = str(group)
            if g not in seen:
                seen.add(g)
                ordered_groups.append(g)

        for i, group in enumerate(ordered_groups):
            mask = np.array([str(g) == group for g in groups], dtype=bool)
            xs = scores[mask, x_idx]
            ys = scores[mask, y_idx]
            color = _group_color(palette, group, i)
            marker = "D" if is_qc_label(group) else "o"
            ax.scatter(
                xs,
                ys,
                s=70,
                c=color,
                marker=marker,
                alpha=0.9,
                edgecolors="white",
                linewidths=0.8,
                label=group,
            )
            if ellipse_enabled(plot_config) and (not is_qc_label(group)) and len(xs) >= 3:
                params = confidence_ellipse_params(xs, ys)
                if params:
                    cx, cy, w, h, ang = params
                    ax.add_patch(
                        Ellipse(
                            (cx, cy),
                            w,
                            h,
                            angle=ang,
                            facecolor=color,
                            edgecolor=color,
                            alpha=0.12,
                            lw=1.1,
                            zorder=1,
                        )
                    )
            if plot_config.get("show_sample_labels", True):
                for j, m in enumerate(mask):
                    if not m:
                        continue
                    label = sample_names[j].replace(".mzML", "").replace(".mzml", "")
                    ax.annotate(
                        label,
                        (scores[j, x_idx], scores[j, y_idx]),
                        textcoords="offset points",
                        xytext=(0, 6),
                        ha="center",
                        fontproperties=_cjk(fs.get("label", 10)),
                        color="#111827",
                    )
        legend = ax.legend(title=legend_title, prop=_cjk(fs.get("legend", 11)), framealpha=0.9)
        if legend and legend.get_title():
            legend.get_title().set_fontproperties(_cjk(fs.get("legend", 11), bold=True))

    ax.set_title(
        plot_config.get("title", ""),
        fontproperties=_cjk(fs.get("title", 16), bold=True),
    )
    ax.set_xlabel(x_label, fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_ylabel(y_label, fontproperties=_cjk(fs.get("axis", 12)))
    ax.tick_params(labelsize=fs.get("axis", 12))
    if show_grid_enabled(plot_config):
        ax.grid(True, color="#ebebeb", linewidth=0.8)
        ax.set_axisbelow(True)
    else:
        ax.grid(False)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    fig.tight_layout()
    save_figure_png_svg(fig, out, bbox_inches="tight", write_pdf=False)
    plt.close(fig)
    return out

def save_plot_sidecars(
    *,
    png_path: str | Path,
    plot_config: dict[str, Any],
    echarts_option: dict[str, Any],
    instruction: str | None = None,
    source_rel: str | None = None,
) -> tuple[Path, Path]:
    png = Path(png_path)
    config_path = Path(plot_config_path_for_png(png))
    echarts_path = Path(echarts_config_path_for_png(png))

    payload = dict(plot_config)
    if instruction:
        payload["last_instruction"] = instruction
    if source_rel:
        payload["source_rel"] = source_rel

    config_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    echarts_path.write_text(json.dumps(echarts_option, ensure_ascii=False), encoding="utf-8")
    return config_path, echarts_path


def load_scores_and_groups(
    scores_csv: str | Path,
    metadata_csv: str | Path,
    *,
    plot_config: dict[str, Any] | None = None,
) -> tuple[np.ndarray, list[Any], list[str], list[str]]:
    """加载得分矩阵与着色标签。

    着色字段来自 plot_config.color_by（默认 Group）；
    plot_config.cluster = {method: kmeans, n: 3} 时在得分上聚类着色。
    """
    from web_frontend.backend.session_metadata import resolve_color_labels

    df = pd.read_csv(scores_csv, index_col=0)
    if df.empty:
        raise ValueError("scores CSV 为空")

    samples = df.index.astype(str).tolist()
    axis_names = df.columns.astype(str).tolist()
    scores = df.to_numpy(dtype=float)
    cfg = plot_config if isinstance(plot_config, dict) else {}
    cluster = cfg.get("cluster") if isinstance(cfg.get("cluster"), dict) else None

    if cluster and str(cluster.get("method") or "").lower() in {"kmeans", "k-means", "cluster"}:
        n_clusters = int(cluster.get("n") or cluster.get("k") or 3)
        n_clusters = max(2, min(12, n_clusters))
        n_features = min(scores.shape[1], max(2, n_clusters))
        try:
            from sklearn.cluster import KMeans

            model = KMeans(n_clusters=n_clusters, n_init=10, random_state=42)
            labels = model.fit_predict(scores[:, :n_features])
            groups = [f"Cluster_{int(i) + 1}" for i in labels]
            if isinstance(plot_config, dict):
                plot_config["color_by"] = "Cluster"
                plot_config["color_type"] = "nominal"
                plot_config["cluster"] = {"method": "kmeans", "n": n_clusters}
            return scores, groups, samples, axis_names
        except Exception:
            # sklearn 不可用时退回 metadata 列
            pass

    color_by = str(cfg.get("color_by") or "Group")
    groups, resolved_col, ctype = resolve_color_labels(samples, metadata_csv, color_by=color_by)
    if isinstance(plot_config, dict):
        plot_config["color_by"] = resolved_col
        plot_config["color_type"] = ctype
        plot_config["cluster"] = None
    return scores, groups, samples, axis_names


def score_color_meta(plot_config: dict[str, Any] | None) -> tuple[str, str]:
    """返回 (legend_title, color_type)。"""
    cfg = plot_config if isinstance(plot_config, dict) else {}
    cluster = cfg.get("cluster") if isinstance(cfg.get("cluster"), dict) else None
    if cluster and str(cluster.get("method") or "").lower() in {"kmeans", "k-means", "cluster"}:
        return "Cluster", "nominal"
    color_by = str(cfg.get("color_by") or "Group")
    color_type = str(cfg.get("color_type") or "nominal")
    if color_type not in {"nominal", "quantitative"}:
        color_type = "nominal"
    return color_by, color_type

def _color_from_config(plot_config: dict[str, Any], key: str, fallback: str) -> str:
    colors = plot_config.get("colors") or {}
    if key in colors:
        return colors[key]
    palette = plot_config.get("palette") or {}
    if key in palette:
        return palette[key]
    return fallback


def render_volcano_plot_png(
    volcano_csv: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    from agent_c.plotting.plot_renderer import render_volcano_plot_png as shared_volcano_png

    return shared_volcano_png(volcano_csv, plot_config, output_path)


def build_echarts_volcano(volcano_csv: str | Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    df = pd.read_csv(volcano_csv)
    df, y_title, p_cut, fc_cut = prepare_volcano_frame(df, plot_config)
    df["neglog10p"] = df["_y"]
    df["log2FC"] = df["_x"]
    sig_mask = df["_status"] != "Not significant"

    up_color = _color_from_config(
        plot_config,
        "upregulated",
        _color_from_config(plot_config, "significant", "#E64B35"),
    )
    down_color = _color_from_config(plot_config, "downregulated", "#4DBBD5")
    nonsig_color = _color_from_config(plot_config, "nonsignificant", "#B0B0B0")
    threshold_color = _color_from_config(plot_config, "threshold_color", "#d62728")
    fs = plot_config.get("font_size") or {}
    series = []
    for label, mask, color in (
        ("Not significant", ~sig_mask, nonsig_color),
        ("Upregulated", sig_mask & df["log2FC"].gt(0), up_color),
        ("Downregulated", sig_mask & df["log2FC"].lt(0), down_color),
    ):
        if mask.any():
            points = [
                [float(r.log2FC), float(r.neglog10p)]
                for r in df.loc[mask].itertuples()
            ]
            series.append(
                {
                    "name": label,
                    "type": "scatter",
                    "symbolSize": 8,
                    "itemStyle": {"color": color},
                    "data": points,
                }
            )
    mark_lines = []
    if fc_cut is not None:
        mark_lines.extend([{"xAxis": -fc_cut}, {"xAxis": fc_cut}])
    if p_cut is not None:
        mark_lines.append({"yAxis": float(-np.log10(max(p_cut, 1e-300)))})
    if mark_lines and series:
        series[0]["markLine"] = {
            "silent": True,
            "symbol": ["none", "none"],
            "lineStyle": {"color": threshold_color, "type": "dashed", "width": 1.5},
            "label": {"show": False},
            "data": mark_lines,
        }
    return {
        "title": {"text": plot_config.get("title", ""), "textStyle": {"fontSize": fs.get("title", 16)}},
        "tooltip": {"trigger": "item"},
        "legend": {"top": 10},
        "grid": {"left": 60, "right": 30, "top": 70, "bottom": 60},
        "xAxis": {"name": "log2FC", "nameTextStyle": {"fontSize": fs.get("axis", 12)}},
        "yAxis": {"name": y_title, "nameTextStyle": {"fontSize": fs.get("axis", 12)}},
        "series": series,
    }


def _family_size_payload(nodes_csv: str | Path) -> tuple[list[str], list[int], list[str]]:
    df = pd.read_csv(nodes_csv)
    col = "molecular_family" if "molecular_family" in df.columns else None
    if not col:
        raise ValueError("network_nodes.csv 缺少 molecular_family 列")
    counts: dict[str, int] = {}
    for fam in df[col].astype(str):
        counts[fam] = counts.get(fam, 0) + 1
    n_singletons = counts.pop("singleton", 0)
    sorted_fams = sorted(counts.items(), key=lambda x: x[1], reverse=True)
    labels, sizes, colors = [], [], []
    for i, (fam, size) in enumerate(sorted_fams):
        labels.append(fam)
        sizes.append(size)
        colors.append(DEFAULT_PALETTE[i % len(DEFAULT_PALETTE)])
    if n_singletons > 0:
        labels.append("singleton")
        sizes.append(n_singletons)
        colors.append("#cccccc")
    max_display = 30
    if len(sizes) > max_display:
        others = sum(sizes[max_display:])
        labels = labels[:max_display] + [f"others ({len(sizes) - max_display} families)"]
        sizes = sizes[:max_display] + [others]
        colors = colors[:max_display] + ["#999999"]
    return labels, sizes, colors


def render_family_size_png(
    nodes_csv: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    """家族大小分布使用师兄的柱状图。"""
    from src.tools._shared import _plot_family_size_distribution

    graph = _networkx_from_tables(Path(nodes_csv).parent)
    title = str(plot_config.get("title") or "Molecular Family Size Distribution")
    _plot_family_size_distribution(graph, output_path, title=title)
    return Path(output_path)


def _render_family_size_png_web(
    nodes_csv: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    labels, sizes, colors = _family_size_payload(nodes_csv)
    palette = plot_config.get("palette") or {}
    for i, label in enumerate(labels):
        if label in palette:
            colors[i] = palette[label]
    fs = plot_config.get("font_size") or {}
    fig_w, fig_h = plot_config.get("figure_size") or [10.0, 5.0]
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")
    bars = ax.bar(range(len(labels)), sizes, color=colors, edgecolor="white", linewidth=0.5)
    for bar, val in zip(bars, sizes):
        if val > 0:
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                bar.get_height() + max(sizes) * 0.01,
                str(val),
                ha="center",
                va="bottom",
                fontproperties=_cjk(fs.get("label", 9)),
            )
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=45, ha="right", fontproperties=_cjk(fs.get("label", 8)))
    ax.set_ylabel("Number of Nodes", fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_xlabel("Molecular Family", fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_title(plot_config.get("title", ""), fontproperties=_cjk(fs.get("title", 16), bold=True))
    fig.tight_layout()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    save_figure_png_svg(fig, out, bbox_inches="tight", write_pdf=False)
    plt.close(fig)
    return out


def build_echarts_bar(labels: list[str], sizes: list[int], colors: list[str], plot_config: dict[str, Any]) -> dict[str, Any]:
    fs = plot_config.get("font_size") or {}
    return {
        "title": {"text": plot_config.get("title", ""), "textStyle": {"fontSize": fs.get("title", 16)}},
        "tooltip": {"trigger": "axis"},
        "grid": {"left": 60, "right": 20, "top": 70, "bottom": 100},
        "xAxis": {
            "type": "category",
            "data": labels,
            "axisLabel": {"rotate": 45, "fontSize": fs.get("label", 9)},
        },
        "yAxis": {"type": "value", "name": "Count", "nameTextStyle": {"fontSize": fs.get("axis", 12)}},
        "series": [
            {
                "type": "bar",
                "data": [{"value": s, "itemStyle": {"color": c}} for s, c in zip(sizes, colors)],
                "label": {"show": True, "position": "top", "fontSize": fs.get("label", 9)},
            }
        ],
    }


def render_degree_hist_png(
    nodes_csv: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    df = pd.read_csv(nodes_csv)
    if "degree" in df.columns:
        degrees = df["degree"].dropna().astype(int).tolist()
    else:
        degrees = [1] * len(df)
    hist_color = _color_from_config(plot_config, "histogram_color", "#2ca02c")
    threshold_color = _color_from_config(plot_config, "threshold_color", "#d62728")
    fs = plot_config.get("font_size") or {}
    fig_w, fig_h = plot_config.get("figure_size") or [8.0, 5.0]
    avg_deg = float(np.mean(degrees)) if degrees else 0.0
    max_deg = max(degrees) if degrees else 0

    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")
    bins = range(0, max_deg + 2) if max_deg <= 20 else min(30, max_deg)
    ax.hist(degrees, bins=bins, color=hist_color, edgecolor="white", alpha=0.8, linewidth=0.5)
    ax.axvline(x=avg_deg, color=threshold_color, linestyle="--", linewidth=1.5, label=f"Mean ({avg_deg:.1f})")
    ax.set_xlabel("Degree", fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_ylabel("Number of Nodes", fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_title(plot_config.get("title", ""), fontproperties=_cjk(fs.get("title", 16), bold=True))
    ax.legend(prop=_cjk(fs.get("legend", 10)))
    fig.tight_layout()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    save_figure_png_svg(fig, out, bbox_inches="tight", write_pdf=False)
    plt.close(fig)
    return out


def build_echarts_histogram(
    values: list[float],
    plot_config: dict[str, Any],
    *,
    x_name: str,
    vlines: list[tuple[float, str, str]] | None = None,
) -> dict[str, Any]:
    fs = plot_config.get("font_size") or {}
    hist_color = _color_from_config(plot_config, "histogram_color", "#4c72b0")
    series: list[dict[str, Any]] = [
        {
            "name": "Distribution",
            "type": "bar",
            "data": list(np.histogram(values, bins=40)[0].astype(int)),
            "itemStyle": {"color": hist_color},
        }
    ]
    # 简化：用 bar 近似直方图 counts
    counts, edges = np.histogram(values, bins=40)
    centers = [(edges[i] + edges[i + 1]) / 2 for i in range(len(counts))]
    mark_lines = []
    if vlines:
        for x, name, color in vlines:
            mark_lines.append({"xAxis": x, "name": name, "lineStyle": {"color": color, "type": "dashed"}})
    return {
        "title": {"text": plot_config.get("title", ""), "textStyle": {"fontSize": fs.get("title", 16)}},
        "tooltip": {"trigger": "axis"},
        "grid": {"left": 60, "right": 30, "top": 70, "bottom": 60},
        "xAxis": {"type": "category", "data": [f"{c:.2f}" for c in centers[:20]], "name": x_name},
        "yAxis": {"type": "value"},
        "series": [
            {
                "type": "bar",
                "data": counts.tolist(),
                "itemStyle": {"color": hist_color},
                "markLine": {"data": mark_lines} if mark_lines else None,
            }
        ],
    }


def render_cosine_hist_png(
    edges_csv: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    df = pd.read_csv(edges_csv)
    if "cosine" not in df.columns:
        raise ValueError("network_edges.csv 缺少 cosine 列")
    cosines = df["cosine"].dropna().to_numpy(dtype=float)
    hist_color = _color_from_config(plot_config, "histogram_color", "#4c72b0")
    threshold_color = _color_from_config(plot_config, "threshold_color", "#d62728")
    median_color = _color_from_config(plot_config, "median_color", "#ff7f0e")
    fs = plot_config.get("font_size") or {}
    fig_w, fig_h = plot_config.get("figure_size") or [8.0, 5.0]
    median = float(np.median(cosines)) if len(cosines) else 0.0

    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")
    ax.hist(cosines, bins=40, color=hist_color, edgecolor="white", alpha=0.8, linewidth=0.5)
    ax.axvline(x=0.7, color=threshold_color, linestyle="--", linewidth=1.5, label="Threshold 0.7")
    ax.axvline(x=median, color=median_color, linestyle=":", linewidth=1.5, label=f"Median ({median:.3f})")
    ax.set_xlabel("Cosine Similarity", fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_ylabel("Frequency", fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_title(plot_config.get("title", ""), fontproperties=_cjk(fs.get("title", 16), bold=True))
    ax.legend(prop=_cjk(fs.get("legend", 10)))
    fig.tight_layout()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    save_figure_png_svg(fig, out, bbox_inches="tight", write_pdf=False)
    plt.close(fig)
    return out


def _vip_identity_frame(data_dir: Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    """把 VIP 特征 ID 连到 m/z、RT。log2FC 全缺失时不生成方向。"""
    from agent_c.plotting.plot_renderer import format_feature_token

    vip_path = data_dir / "vip_scores.csv"
    frame = pd.read_csv(vip_path)
    if not {"Feature", "VIP"} <= set(frame.columns):
        raise ValueError("vip_scores.csv 缺少 Feature / VIP 列")
    frame = frame.copy()
    frame["Feature"] = frame["Feature"].map(format_feature_token)
    frame["VIP"] = pd.to_numeric(frame["VIP"], errors="coerce")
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
    diff_path = data_dir / "differential_feature_table.csv"
    if diff_path.is_file():
        diff = pd.read_csv(diff_path)
        if "feature_id" in diff.columns:
            diff = diff.copy()
            diff["Feature"] = diff["feature_id"].map(format_feature_token)
            keep = [c for c in ("Feature", "mz", "rt_med", "log2fc", "pvalue", "padj") if c in diff.columns]
            merged = frame.merge(diff[keep].drop_duplicates("Feature"), on="Feature", how="left", indicator=True)
            audit["unmatched_to_differential"] = int((merged["_merge"] != "both").sum())
            audit["log2fc_matched"] = int(merged["log2fc"].notna().sum()) if "log2fc" in merged.columns else 0
            finite = pd.to_numeric(merged.get("log2fc"), errors="coerce")
            audit["log2fc_finite"] = int(finite.notna().sum()) if finite is not None else 0
            audit["color_by_log2fc"] = audit["log2fc_finite"] > 0 and audit["unmatched_to_differential"] == 0
            frame = merged.drop(columns=["_merge"])
    matrix_path = data_dir / "vip_scores_matrix.csv"
    if matrix_path.is_file():
        matrix = pd.read_csv(matrix_path)
        value_cols = [c for c in matrix.columns if c != "Feature"]
        if value_cols and "Feature" in matrix.columns:
            last = value_cols[-1]
            matrix = matrix.copy()
            matrix["Feature"] = matrix["Feature"].map(format_feature_token)
            matrix[last] = pd.to_numeric(matrix[last], errors="coerce")
            check = frame.merge(matrix[["Feature", last]], on="Feature", how="left")
            delta = (check["VIP"] - check[last]).abs()
            audit["vip_matrix_column"] = last
            audit["vip_matches_last_component"] = int(delta.fillna(1).le(1e-8).sum())
            audit["vip_matrix_mismatch"] = int((~delta.fillna(1).le(1e-8)).sum())
    return frame, audit


def _vip_model_note(data_dir: Path, threshold: float, audit: dict[str, Any]) -> str:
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
    lines = ["Multi-group PLS-DA" + (f", groups {groups}" if groups else "") + "."]
    lines.append(
        f"Dashed line: VIP = {threshold:g}, the screen used in this run, not a significance test."
    )
    if audit.get("log2fc_finite", 0) == 0:
        lines.append("No pairwise log2FC, so bars stay one color and there is no direction legend.")
    if cv_bits:
        lines.append("Validation: " + "; ".join(cv_bits) + ".")
    return "\n".join(lines)


def render_vip_bar_png(
    data_dir: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    """VIP 条形图。纵轴用特征 ID + m/z + RT。log2FC 不可用时不按方向着色。"""
    from web_frontend.backend.paper_plot_helpers import (
        direction_from_log2fc,
        show_grid_enabled,
        vip_threshold_from_config,
    )

    root = Path(data_dir)
    frame, audit = _vip_identity_frame(root)
    top_n = int(plot_config.get("display_top_n") or (plot_config.get("marks") or {}).get("top_n") or 30)
    ranked = frame.dropna(subset=["VIP"]).sort_values(["VIP", "Feature"], ascending=[False, True])
    audit["n_unique_vip_values"] = int(frame["VIP"].nunique(dropna=True))
    audit["top_checked"] = [
        {"feature": str(row.Feature), "vip": float(row.VIP)}
        for row in ranked.head(top_n).itertuples(index=False)
    ]
    top = ranked.head(max(5, top_n)).sort_values("VIP", ascending=True)
    colors = plot_config.get("colors") or {}
    up_color = colors.get("upregulated", "#E64B35")
    down_color = colors.get("downregulated", "#4DBBD5")
    bar_color = colors.get("bar_color", "#3C5488")
    threshold = vip_threshold_from_config(plot_config)
    use_direction = bool(audit["color_by_log2fc"])
    bar_colors = []
    labels = []
    for _, row in top.iterrows():
        if use_direction:
            direction = direction_from_log2fc(row.get("log2fc", row.get("log2FC")))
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
        ax.text(val + 0.012, i, f"{val:.3f}", va="center", ha="left", fontproperties=_cjk(7), color="#333333")
    ax.set_xlim(0, float(values.max()) * 1.12 if len(values) else 1)
    ax.set_yticks(range(len(top)))
    ax.set_yticklabels(labels, fontproperties=_cjk(fs.get("label", 8)))
    ax.set_xlabel("VIP score", fontproperties=_cjk(fs.get("axis", 11)))
    ax.set_ylabel("Feature", fontproperties=_cjk(fs.get("axis", 10)))
    ax.set_title(plot_config.get("title") or "VIP Scores", loc="left", pad=14, fontproperties=_cjk(fs.get("title", 14), bold=True))
    if use_direction:
        note = _vip_model_note(root, threshold, audit) + " Color uses matched pairwise log2FC."
    else:
        shown = audit["top_checked"]
        lo = shown[-1]["vip"] if shown else float("nan")
        hi = shown[0]["vip"] if shown else float("nan")
        note = (
            _vip_model_note(root, threshold, audit)
            + f"\nTop {len(shown)} span {lo:.3f}–{hi:.3f}. "
            + f"{audit['n_unique_vip_values']} unique VIP values; none were copied across features."
        )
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
    fig.savefig(out, dpi=300, bbox_inches="tight", facecolor="white")
    fig.savefig(out.with_suffix(".pdf"), bbox_inches="tight", facecolor="white")
    with matplotlib.rc_context({"svg.fonttype": "none"}):
        fig.savefig(out.with_suffix(".svg"), bbox_inches="tight", facecolor="white")
    plt.close(fig)
    ranked.head(top_n).to_csv(out.with_name("vip_top_checked.csv"), index=False)
    audit["displayed_top_n"] = int(len(top))
    audit["vip_threshold"] = float(threshold)
    audit["threshold_basis"] = "plot_config or default 1.0; run summary uses VIP >= 1.0 as a model-contribution screen"
    (out.with_suffix(".audit.json")).write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out


def render_heatmap_vip_png(
    data_dir: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
    *,
    metadata_csv: str | Path | None = None,
) -> Path:
    """VIP 热图：行按 VIP 排名，不聚类。样本列可聚类。色标紧贴矩阵，分组图例在列树上方。"""
    from web_frontend.backend.agent_c.tea_paper_plots import _draw_clustered_heatmap
    from web_frontend.backend.paper_plot_helpers import group_color, infer_group_from_sample
    from web_frontend.backend.plot_edit_registry import resolve_plot_data_file

    matrix_path = resolve_plot_data_file(Path(data_dir), "heatmap_top_vip_matrix.csv")
    if matrix_path is None:
        raise ValueError("缺少 heatmap_top_vip_matrix.csv")
    frame = pd.read_csv(matrix_path, index_col=0)
    if frame.empty:
        raise ValueError("heatmap_top_vip_matrix.csv 为空")
    frame.index = frame.index.map(str)
    top_n = int(plot_config.get("display_top_n") or (plot_config.get("marks") or {}).get("top_n") or 30)
    vip_path = Path(data_dir) / "vip_scores.csv"
    missing_from_matrix: list[str] = []
    if vip_path.is_file():
        vip = pd.read_csv(vip_path)
        vip["VIP"] = pd.to_numeric(vip["VIP"], errors="coerce")
        ranked_ids = [str(x) for x in vip.dropna(subset=["VIP"]).sort_values("VIP", ascending=False)["Feature"]]
        chosen = ranked_ids[:top_n]
        missing_from_matrix = [fid for fid in chosen if fid not in frame.index]
        present = [fid for fid in chosen if fid in frame.index]
        if present:
            frame = frame.loc[present]
    elif len(frame) > top_n:
        frame = frame.iloc[:top_n]
    mat = frame.apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    samples = [str(c) for c in frame.columns]
    features = [str(i) for i in frame.index]
    group_map: dict[str, str] = {}
    if metadata_csv and Path(metadata_csv).is_file():
        try:
            meta = pd.read_csv(metadata_csv)
            sample_col = "Sample" if "Sample" in meta.columns else meta.columns[0]
            group_col = "Group" if "Group" in meta.columns else None
            if group_col:
                for _, row in meta.iterrows():
                    group_map[str(row[sample_col]).replace(".mzML", "").replace(".mzml", "")] = str(row[group_col])
        except Exception:
            group_map = {}
    groups = []
    for sample in samples:
        key = str(sample).replace(".mzML", "").replace(".mzml", "")
        groups.append(group_map.get(key) or infer_group_from_sample(key))
    from matplotlib.patches import Patch

    uniq = list(dict.fromkeys(groups))
    palette = _assign_group_colors(uniq, plot_config.get("palette"))
    col_colors = [palette.get(g, "#B0B0B0") for g in groups]
    row_mean = np.nanmean(mat, axis=1)
    row_std = np.nanstd(mat, axis=1, ddof=1)
    already_scaled = bool(np.nanmax(np.abs(row_mean)) < 1e-6 and np.nanmedian(row_std) > 0.9)
    finite = mat[np.isfinite(mat)]
    lim = float(np.nanpercentile(np.abs(finite), 98)) if finite.size else 1.0
    lim = lim or 1.0
    cmap = str(plot_config.get("cmap") or "RdBu_r")
    cell = 0.28
    n_col = max(1, len(samples))
    n_row = max(1, len(features))
    col_dendro_h = 0.78
    cbar_w, cbar_gap = 0.22, 0.14
    x_heat, y_heat = 1.15, 1.35
    heat_w, heat_h = n_col * cell, n_row * cell
    y_col = y_heat + heat_h + 0.32
    cbar_x = x_heat + heat_w + cbar_gap
    legend_h, title_gap = 0.38, 0.28
    fig_w = cbar_x + cbar_w + 0.72
    fig_h = y_col + col_dendro_h + legend_h + title_gap + 0.12
    fig = plt.figure(figsize=(fig_w, fig_h), facecolor="white")

    def _box(x: float, y: float, w: float, h: float):
        return fig.add_axes([x / fig_w, y / fig_h, w / fig_w, h / fig_h])

    ax = _box(x_heat, y_heat, heat_w, heat_h)
    ax_col = _box(x_heat, y_col, heat_w, col_dendro_h)
    cax = _box(cbar_x, y_heat, cbar_w, heat_h)
    fig.suptitle(
        plot_config.get("title") or f"Top {len(features)} VIP features",
        fontproperties=_cjk(12, bold=True),
        y=0.985,
    )
    im = _draw_clustered_heatmap(
        ax,
        mat,
        features,
        samples,
        cmap=cmap,
        vmin=-lim,
        vmax=lim,
        row_dendro_ax=None,
        col_dendro_ax=ax_col,
        col_colors=col_colors,
        fontsize=8,
        cluster_rows=False,
    )
    ax.tick_params(axis="y", pad=2)
    cbar = fig.colorbar(im, cax=cax)
    cbar.ax.tick_params(labelsize=7)
    cbar.set_label(
        "Row Z-score" if already_scaled else "Stored value",
        fontproperties=_cjk(8),
    )
    handles = [Patch(facecolor=palette[g], edgecolor="none", label=g) for g in uniq]
    legend_ax = _box(x_heat, y_col + col_dendro_h + 0.02, heat_w + cbar_gap + cbar_w, legend_h)
    legend_ax.axis("off")
    legend_ax.legend(
        handles=handles,
        title="Group",
        frameon=False,
        loc="center",
        ncol=len(uniq),
        prop=_cjk(8),
    )
    scale_note = (
        "Stored row Z-score (mean 0, sd 1 within each feature); not recalculated."
        if already_scaled
        else "Stored matrix values; this renderer did not z-score them."
    )
    fig.text(
        x_heat / fig_w,
        0.012,
        "Rows follow VIP rank and are not clustered. Columns: Euclidean distance, average linkage, display only.\n"
        + scale_note
        + " Red/blue is relative level, not a significance test.",
        fontproperties=_cjk(7.5),
        color="#555555",
        va="bottom",
    )
    fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02, label="Z-score")
    ax.set_title(plot_config.get("title") or "Top VIP heatmap", fontproperties=_cjk(12, bold=True), pad=16)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=300, bbox_inches="tight", facecolor="white")
    fig.savefig(out.with_suffix(".pdf"), bbox_inches="tight", facecolor="white")
    with matplotlib.rc_context({"svg.fonttype": "none"}):
        fig.savefig(out.with_suffix(".svg"), bbox_inches="tight", facecolor="white")
    plt.close(fig)
    (out.with_name("heatmap_top_vip_feature_ids.txt")).write_text(
        "\n".join(features) + "\n", encoding="utf-8"
    )
    (out.with_suffix(".audit.json")).write_text(
        json.dumps(
            {
                "n_features": len(features),
                "n_samples": len(samples),
                "feature_ids": features,
                "selection": "top VIP features from vip_scores.csv that are present in heatmap_top_vip_matrix.csv",
                "missing_from_matrix": missing_from_matrix,
                "already_feature_autoscaled": already_scaled,
                "scale": "row-wise across samples; values already stored, not recomputed",
                "row_order": "VIP rank, descending; rows are not clustered",
                "display_distance": "euclidean",
                "display_linkage": "average",
                "cluster_rows": False,
                "cluster_columns": True,
                "rezscored": False,
                "groups": uniq,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return out


def render_network_topology_png(
    data_dir: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    """分子网络拓扑使用师兄的 NetworkX 作图，不重算边。"""
    from src.tools._shared import _plot_network_topology

    graph = _networkx_from_tables(data_dir)
    title = str(plot_config.get("title") or "Molecular Network Topology")
    from agent_c.plotting.journal_export import export_matplotlib_figure

    _plot_network_topology(graph, output_path, title=title, save_figure=export_matplotlib_figure)
    return Path(output_path)


def _render_network_topology_png_web(
    data_dir: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    """分子网络：隐藏孤立点，边宽按 cosine，节点按类别/家族着色。"""
    from web_frontend.backend.paper_plot_helpers import group_color, hide_isolates_enabled
    from web_frontend.backend.plot_edit_registry import resolve_plot_data_file
    from web_frontend.backend.semantic_plot_renderer import (
        _join_topology_node_attrs,
        _network_layout_frame,
    )

    root = Path(data_dir)
    layout = _join_topology_node_attrs(root, _network_layout_frame(root, plot_config))
    n_total = n_iso = 0
    nodes_path = resolve_plot_data_file(root, "network_nodes.csv")
    if nodes_path is not None:
        raw = pd.read_csv(nodes_path)
        n_total = len(raw)
        if "degree" in raw.columns:
            n_iso = int((pd.to_numeric(raw["degree"], errors="coerce").fillna(0) <= 0).sum())
    if hide_isolates_enabled(plot_config) and "degree" in layout.columns:
        connected = layout[pd.to_numeric(layout["degree"], errors="coerce").fillna(0) > 0]
        if len(connected) >= 3:
            layout = connected
    pos = {str(row["node_id"]): (float(row["x"]), float(row["y"])) for _, row in layout.iterrows()}
    color_by = str(plot_config.get("color_by") or "family").strip()
    if color_by in {"molecular_family", "Family"}:
        color_by = "family"
    if color_by == "family" and "family" not in layout.columns and "molecular_family" in layout.columns:
        layout = layout.rename(columns={"molecular_family": "family"})
        color_by = "family"
    if color_by not in layout.columns:
        color_by = next((c for c in ("chemical_category", "family", "molecular_family") if c in layout.columns), None)
    palette = plot_config.get("palette") or {}
    groups = []
    if color_by:
        groups = list(dict.fromkeys("unannotated" if pd.isna(v) else str(v) for v in layout[color_by].tolist()))
    fs = plot_config.get("font_size") or {}
    fig_w, fig_h = plot_config.get("figure_size") or [8.5, 7.5]
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")
    edges_path = resolve_plot_data_file(root, "network_edges.csv")
    if edges_path is not None:
        edges = pd.read_csv(edges_path)
        if {"source", "target"}.issubset(edges.columns):
            for _, row in edges.iterrows():
                p1 = pos.get(str(row["source"]))
                p2 = pos.get(str(row["target"]))
                if not p1 or not p2:
                    continue
                cosine = row["cosine"] if "cosine" in edges.columns else 0.7
                try:
                    width = max(0.3, min(2.4, float(cosine) * 2.2))
                except (TypeError, ValueError):
                    width = 0.6
                ax.plot([p1[0], p2[0]], [p1[1], p2[1]], color="#c8c8c8", lw=width, zorder=1)
    xs = layout["x"].to_numpy(dtype=float)
    ys = layout["y"].to_numpy(dtype=float)
    sizes = np.full(len(layout), 28.0)
    if "degree" in layout.columns:
        deg = pd.to_numeric(layout["degree"], errors="coerce").fillna(1.0).to_numpy(dtype=float)
        sizes = np.clip(deg * 18 + 16, 16, 160)
    node_colors = []
    for i, (_, row) in enumerate(layout.iterrows()):
        if color_by:
            raw_val = row.get(color_by)
            key = "unannotated" if pd.isna(raw_val) else str(raw_val)
            node_colors.append(group_color(key, palette, groups.index(key) if key in groups else i))
        else:
            node_colors.append("#3C5488")
    ax.scatter(xs, ys, s=sizes, c=node_colors, edgecolors="white", linewidths=0.35, zorder=2)
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)
    title = str(plot_config.get("title") or "Molecular network")
    if n_total:
        title = f"{title}\nIsolates hidden: {n_iso}/{n_total}"
    ax.set_title(title, fontproperties=_cjk(fs.get("title", 14), bold=True))
    ax.set_aspect("equal", adjustable="datalim")
    fig.tight_layout()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    save_figure_png_svg(fig, out, bbox_inches="tight", write_pdf=False)
    plt.close(fig)
    return out

