from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.active_artifacts import is_invalidated_artifact

from .plot_edit_registry import get_plot_spec, resolve_plot_data_file
from .plot_theme import DEFAULT_PALETTE, table_palette
from .semantic_plot_renderer import _base_spec, _dimensions, _legend, _axis, _finite

from .ordered_groups import grade_sort_key


def _flag(value):
    token = str(value).strip().lower()
    if token in {"false", "0", "0.0", "no"}:
        return False
    if token in {"true", "1", "1.0", "yes"}:
        return True
    raise ValueError("标记缺失或无法判断：" + str(value))


def read_plot_frame(data_dir: Path, filename: str) -> pd.DataFrame:
    path = resolve_plot_data_file(data_dir, filename)
    if path is None:
        raise ValueError(f"缺少 {filename}")
    return pd.read_csv(path)


def _value_histogram_spec(
    values_array: list[float],
    plot_config: dict[str, Any],
    *,
    x_title: str,
    y_title: str,
    rules: list[tuple[str, float, str]],
) -> dict[str, Any]:
    values = [{"value": value} for value in values_array if _finite(value) is not None]
    colors = plot_config.get("colors") or {}
    bins = (plot_config.get("histogram") or {}).get("bins", 40)
    layers: list[dict[str, Any]] = [
        {
            "mark": {
                "type": "bar",
                "color": colors.get("histogram_color", "#4c72b0"),
                "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85),
            },
            "encoding": {
                "x": {
                    "field": "value",
                    "bin": {"maxbins": bins},
                    **_axis(plot_config, "x", x_title),
                },
                "y": {
                    "aggregate": "count",
                    **_axis(plot_config, "y", y_title, zero=True),
                },
                "tooltip": [{"aggregate": "count", "type": "quantitative", "title": "Count"}],
            },
        }
    ]
    for label, value, color_key in rules:
        layers.append(
            {
                "data": {"values": [{"rule": value, "label": f"{label} ({value:.2f})"}]},
                "mark": {
                    "type": "rule",
                    "strokeDash": [6, 4],
                    "strokeWidth": 2,
                    "color": colors.get(color_key, "#d62728"),
                },
                "encoding": {
                    "x": {"field": "rule", "type": "quantitative"},
                    "tooltip": [{"field": "label", "type": "nominal"}],
                },
            }
        )
    spec = _base_spec(plot_config, values)
    spec["layer"] = layers
    return spec


def _splot_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    """OPLS-DA S-plot：x = p[1] scaled loading，y = p(corr)[1]。"""
    frame = read_plot_frame(data_dir, "statistical_analysis_simca_result.csv")
    if "loading_p1" not in frame.columns or "pcorr" not in frame.columns:
        raise ValueError("simca_result.csv 缺少 loading_p1 / pcorr 列")
    colors = plot_config.get("colors") or {}
    values: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        x = _finite(row.get("loading_p1"))
        y = _finite(row.get("pcorr"))
        if x is None or y is None:
            continue
        values.append(
            {
                "x": x,
                "y": y,
                "feature": str(row.get("feature_id") or ""),
                "vip": _finite(row.get("vip")),
                "status": "Significant" if _flag(row.get("significant")) else "Not significant",
            }
        )
    if not values:
        raise ValueError("S-plot 无有效数据点")
    spec = _base_spec(plot_config, values)
    spec["layer"] = [
        {
            "mark": {
                "type": "point",
                "filled": True,
                "size": (plot_config.get("marks") or {}).get("size", 30),
                "opacity": (plot_config.get("marks") or {}).get("opacity", 0.75),
            },
            "encoding": {
                "x": {"field": "x", **_axis(plot_config, "x", "p[1] (scaled loading)")},
                "y": {"field": "y", **_axis(plot_config, "y", "p(corr)[1]")},
                "color": {
                    "field": "status",
                    "type": "nominal",
                    "scale": {
                        "domain": ["Significant", "Not significant"],
                        "range": [
                            colors.get("significant", "#d62728"),
                            colors.get("nonsignificant", "#9aa0a6"),
                        ],
                    },
                    "legend": _legend(plot_config, title="Status"),
                },
                "tooltip": [
                    {"field": "feature", "type": "nominal"},
                    {"field": "vip", "type": "quantitative", "format": ".3f"},
                    {"field": "x", "type": "quantitative", "format": ".4g"},
                    {"field": "y", "type": "quantitative", "format": ".4g"},
                ],
            },
        },
        {
            "data": {"values": [{"zero": 0}]},
            "mark": {"type": "rule", "color": "#9aa0a6", "strokeDash": [4, 4]},
            "encoding": {"y": {"field": "zero", "type": "quantitative"}},
        },
        {
            "data": {"values": [{"zero": 0}]},
            "mark": {"type": "rule", "color": "#9aa0a6", "strokeDash": [4, 4]},
            "encoding": {"x": {"field": "zero", "type": "quantitative"}},
        },
    ]
    return spec


def _opls_outlier_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    """官方 SD/OD 离群诊断散点 + 两条阈值线。"""
    frame = read_plot_frame(data_dir, "statistical_analysis_simca_outlier_distances.csv")
    required = {"score_distance", "orthogonal_distance"}
    if not required.issubset(frame.columns):
        raise ValueError("outlier_distances.csv 缺少 score_distance / orthogonal_distance 列")
    colors = plot_config.get("colors") or {}
    values: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        sd = _finite(row.get("score_distance"))
        od = _finite(row.get("orthogonal_distance"))
        if sd is None or od is None:
            continue
        values.append(
            {
                "sd": sd,
                "od": od,
                "sample": str(row.get("sample") or ""),
                "status": "Outlier" if _flag(row.get("is_outlier")) else "Normal",
            }
        )
    if not values:
        raise ValueError("离群诊断无有效数据点")
    sd_thr = _finite(frame["sd_threshold"].iloc[0]) if "sd_threshold" in frame.columns else None
    od_thr = _finite(frame["od_threshold"].iloc[0]) if "od_threshold" in frame.columns else None
    layers: list[dict[str, Any]] = [
        {
            "mark": {
                "type": "point",
                "filled": True,
                "shape": "square",
                "size": (plot_config.get("marks") or {}).get("size", 60),
                "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85),
            },
            "encoding": {
                "x": {"field": "sd", **_axis(plot_config, "x", "Score distance (SD)", zero=True)},
                "y": {"field": "od", **_axis(plot_config, "y", "Orthogonal distance (OD)", zero=True)},
                "color": {
                    "field": "status",
                    "type": "nominal",
                    "scale": {
                        "domain": ["Outlier", "Normal"],
                        "range": [
                            colors.get("outlier", "#d62728"),
                            colors.get("normal", "#7f7f7f"),
                        ],
                    },
                    "legend": _legend(plot_config, title="Sample"),
                },
                "tooltip": [
                    {"field": "sample", "type": "nominal"},
                    {"field": "sd", "type": "quantitative", "format": ".3f"},
                    {"field": "od", "type": "quantitative", "format": ".3f"},
                ],
            },
        }
    ]
    for value, axis in ((sd_thr, "x"), (od_thr, "y")):
        if value is None:
            continue
        layers.append(
            {
                "data": {"values": [{"thr": value}]},
                "mark": {
                    "type": "rule",
                    "strokeDash": [6, 4],
                    "color": colors.get("threshold_color", "#d62728"),
                },
                "encoding": {axis: {"field": "thr", "type": "quantitative"}},
            }
        )
    spec = _base_spec(plot_config, values)
    spec["layer"] = layers
    return spec


def _roc_auc_hist_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    """逐特征 AUROC 分布直方图（metaX peakStat 只算 AUC 数值，无曲线）。"""
    frame = read_plot_frame(data_dir, "statistical_analysis_metax_roc.csv")
    column = "auroc" if "auroc" in frame.columns else ("roc" if "roc" in frame.columns else None)
    if column is None:
        raise ValueError("metax_roc.csv 缺少 auroc 列")
    raw = frame[column]
    present = raw.notna() & raw.astype(str).str.strip().ne("")
    numeric = pd.to_numeric(raw[present], errors="coerce")
    if numeric.isna().any():
        raise ValueError("AUROC 包含非数值")
    values_array = numeric.astype(float).tolist()
    if not np.isfinite(values_array).all() or any(value < 0 or value > 1 for value in values_array):
        raise ValueError("AUROC 必须是 [0, 1] 内的有限数值")
    if not values_array:
        raise ValueError("AUROC 全为空值")
    mean_auc = float(np.mean(values_array))
    return _value_histogram_spec(
        values_array,
        plot_config,
        x_title="Per-feature AUC",
        y_title="Count",
        rules=[("Mean AUC", mean_auc, "threshold_color"), ("Random", 0.5, "median_color")],
    )


def _log2fc_hist_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    """log2(ratio) 分布直方图（metaX quant 表的 ratio 列）。"""
    frame = read_plot_frame(data_dir, "statistical_analysis_metax_quant_table.csv")
    if "ratio" in frame.columns:
        ratio = pd.to_numeric(frame["ratio"], errors="coerce")
        series = np.log2(ratio.where(ratio > 0))
    elif "log2fc" in frame.columns:
        series = pd.to_numeric(frame["log2fc"], errors="coerce")
    else:
        raise ValueError("quant_table.csv 缺少 ratio / log2fc 列")
    values_array = [v for v in series.dropna().astype(float).tolist() if math.isfinite(v)]
    if not values_array:
        raise ValueError("log2(ratio) 全为空值")
    return _value_histogram_spec(
        values_array,
        plot_config,
        x_title="log2(ratio)",
        y_title="Number of Features",
        rules=[("Zero", 0.0, "threshold_color")],
    )


def _significance_venn_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    """显著性集合交集计数条形图（Venn 的可读替代，集合成员来自 B 的 sets 表）。"""
    frame = read_plot_frame(data_dir, "statistical_analysis_metax_significance_sets.csv")
    if "intersection" not in frame.columns:
        flags = [c for c in ("t_test_bh_sig", "wilcox_bh_sig", "vip_sig") if c in frame.columns]
        if not flags:
            raise ValueError("significance_sets.csv 缺少 intersection 或显著性标记列")
        label_map = {"t_test_bh_sig": "t.test", "wilcox_bh_sig": "wilcox.test", "vip_sig": "VIP"}
        frame["intersection"] = [
            "+".join(label_map[c] for c in flags if _flag(row[c])) for _, row in frame[flags].iterrows()
        ]
    counts = (
        frame["intersection"].fillna("").astype(str).replace("", "none").value_counts().to_dict()
    )
    counts.pop("none", None)
    if not counts:
        raise ValueError("无任何显著性集合命中")
    palette = plot_config.get("palette") or {}
    values = [
        {
            "set": key,
            "count": int(value),
            "order": index,
            "color": palette.get(key, DEFAULT_PALETTE[index % len(DEFAULT_PALETTE)]),
        }
        for index, (key, value) in enumerate(sorted(counts.items(), key=lambda kv: -kv[1]))
    ]
    spec = _base_spec(plot_config, values)
    spec["mark"] = {"type": "bar", "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85)}
    spec["encoding"] = {
        "y": {
            "field": "set",
            **_axis(plot_config, "y", "Significance set", axis_type="nominal"),
            "sort": {"field": "order", "order": "ascending"},
        },
        "x": {"field": "count", **_axis(plot_config, "x", "Number of Features", zero=True)},
        "color": {
            "field": "set",
            "type": "nominal",
            "scale": {
                "domain": [item["set"] for item in values],
                "range": [item["color"] for item in values],
            },
            "legend": _legend(plot_config, title="Set"),
        },
        "tooltip": [
            {"field": "set", "type": "nominal"},
            {"field": "count", "type": "quantitative"},
        ],
    }
    return spec


_MATRIX_INDEX_HINTS = {
    "compound",
    "feature",
    "metabolite",
    "name",
    "sample",
    "sample_id",
    "variable",
    "trait",
    "index",
}


def _read_labeled_matrix(path: Path) -> pd.DataFrame:
    frame = _read_text_labeled_table(path)
    if frame.empty or len(frame.columns) < 2:
        raise ValueError(f"{path.name} 缺少矩阵数据")
    first = str(frame.columns[0]).strip().lower()
    ids = frame.iloc[:, 0]
    if first not in _MATRIX_INDEX_HINTS | {"feature_id", "metabolite_id", "sampleid", "id", "unnamed: 0", "compound_id"} and pd.to_numeric(ids, errors="coerce").notna().any():
        raise ValueError(f"{path.name} 缺少可辨认的行名")
    if ids.str.strip().eq("").any() or ids.duplicated().any():
        raise ValueError("矩阵行名缺失或重复")
    return frame.set_index(frame.columns[0])


def _read_text_labeled_table(path: Path) -> pd.DataFrame:
    if path.is_symlink() or not path.is_file() or is_invalidated_artifact(path):
        raise ValueError(f"数据表不可用：{path.name}")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header = next(csv.reader(stream), [])
    if len(set(header)) != len(header) or any(not key.strip() for key in header[1:]):
        raise ValueError(f"{path.name} 列名重复或缺失")
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _measurements(path, field, value, selection):
    frame = _read_text_labeled_table(path)
    if not {"grade", field, value}.issubset(frame):
        raise ValueError(f"{path.name} 缺少 grade / {field} / {value}")
    if selection is not None:
        if not isinstance(selection, list) or not selection or not set(selection).issubset(frame[field]):
            raise ValueError(f"{path.name} 缺少指定的 {field}")
        frame = frame[frame[field].isin(selection)].copy()
        frame = frame.sort_values(field, key=lambda col: col.map(selection.index), kind="stable")
    if frame.empty or any(frame[c].str.strip().eq("").any() for c in ("grade", field)):
        raise ValueError(f"{path.name} 分组或指标缺失")
    if frame.duplicated(["grade", field]).any():
        raise ValueError(f"{path.name} 的 grade / {field} 组合重复")
    for column in [value] + (["sd"] if "sd" in frame else []):
        frame[column] = pd.to_numeric(frame[column], errors="raise")
        if not np.isfinite(frame[column]).all() or (column == "sd" and (frame[column] < 0).any()):
            raise ValueError(f"{path.name} 含缺失或无效 {column}")
    if "unit" in frame and frame.groupby(field)["unit"].nunique().gt(1).any():
        raise ValueError(f"{path.name} 同一指标的单位不一致")
    return frame


def _cluster_axis(spec, axis, matrix, labels, config, groups):
    """树、分组色带和格子共用同一份叶序。坐标以图内像素计算。"""
    from scipy.cluster.hierarchy import dendrogram, linkage
    from scipy.spatial.distance import pdist

    vertical = axis == "y"
    option = "cluster_rows" if vertical else "cluster_columns"
    extent = spec["height" if vertical else "width"]
    step = extent / len(labels)
    offset = 13 if groups else 3
    if len(labels) > 1 and config.get(option, True):
        distances = pdist(matrix, metric="euclidean")
        if distances.max() > 0:
            tree = dendrogram(linkage(distances, method="average"), no_plot=True)
            labels = [labels[i] for i in tree["leaves"]]
            points = []
            for branch, (positions, heights) in enumerate(zip(tree["icoord"], tree["dcoord"])):
                for index, (pos, h) in enumerate(zip(positions, heights)):
                    along, across = pos * step / 10, -offset - 58 * h / distances.max()
                    x, y = (across, along) if vertical else (along, across)
                    points.append(dict(branch=branch, index=index, x=x, y=y))
            spec["layer"].append({
                "data": {"values": points}, "mark": {"type": "line", "color": "#484848"},
                "encoding": {
                    "x": {"field": "x", "type": "quantitative", "scale": None, "axis": None},
                    "y": {"field": "y", "type": "quantitative", "scale": None, "axis": None},
                    "detail": {"field": "branch", "type": "nominal"},
                    "order": {"field": "index", "type": "quantitative"},
                },
            })
            offset += 60
    if groups:
        palette = config.get("palette") or {}
        keys = list(dict.fromkeys(groups.values()))
        palette = table_palette(keys, palette)
        colors = [palette[key] for key in keys]
        spec["layer"].append({
            "data": {"values": [{"label": key, "group": groups[key]} for key in labels]},
            "mark": "rect",
            "encoding": {
                axis: {"field": "label", "type": "nominal", "sort": labels},
                ("x" if vertical else "y"): {"value": -11},
                ("x2" if vertical else "y2"): {"value": -2},
                "fill": {"field": "group", "type": "nominal",
                         "scale": {"domain": keys, "range": colors},
                         "legend": _legend(config, title="Group") if vertical else None},
            },
        })
    channel = spec["layer"][0]["encoding"][axis]
    channel["sort"] = labels
    channel["scale"] = {"padding": 0, "domain": labels}
    if vertical:
        channel["axis"]["offset"] = offset
    return labels


def _matrix_heatmap_spec(
    frame: pd.DataFrame,
    plot_config: dict[str, Any],
    *,
    x_title: str,
    y_title: str,
    color_title: str,
    scheme: str,
    groups=None,
    group_axis="x",
    domain: list[float] | None = None,
) -> dict[str, Any]:
    numeric = frame.apply(pd.to_numeric, errors="raise")
    matrix = numeric.to_numpy(dtype=float)
    if not np.isfinite(matrix).all():
        raise ValueError("热图矩阵含缺失值或无穷值")
    values = [{"row": row, "column": col, "value": float(matrix[i, j])}
              for i, row in enumerate(frame.index) for j, col in enumerate(frame.columns)]
    if not values:
        raise ValueError("热图矩阵无有效数值")
    spec = _base_spec(plot_config, values)
    width, height = _dimensions(plot_config)
    spec["width"] = max(width, min(1400, 24 * max(8, numeric.shape[1])))
    spec["height"] = max(height, min(1200, 18 * max(8, numeric.shape[0])))
    from matplotlib import colormaps
    from matplotlib.colors import to_hex

    cmap = colormaps[plot_config.get("cmap") or scheme]
    color_scale = {"range": [to_hex(cmap(v)) for v in np.linspace(0, 1, 11)], "zero": False}
    if domain is not None:
        color_scale["domain"] = domain
    elif matrix.min() == matrix.max():
        center = float(matrix.min())
        margin = max(.01, abs(center) * .01)
        color_scale["domain"] = [center - margin, center + margin]
    encoding = {
        "x": {
            "field": "column",
            **_axis(plot_config, "x", x_title, axis_type="nominal"),
            "axis": {
                "titleFontSize": (plot_config.get("font_size") or {}).get("axis", 12),
                "labelFontSize": (plot_config.get("font_size") or {}).get("label", 9),
                "labelAngle": -45,
            },
        },
        "y": {
            "field": "row",
            **_axis(plot_config, "y", y_title, axis_type="nominal"),
            "axis": {
                "titleFontSize": (plot_config.get("font_size") or {}).get("axis", 12),
                "labelFontSize": (plot_config.get("font_size") or {}).get("label", 9),
            },
        },
        "color": {
            "field": "value",
            "type": "quantitative",
            "scale": color_scale,
            "legend": _legend(plot_config, title=color_title),
        },
        "tooltip": [
            {"field": "row", "type": "nominal", "title": y_title},
            {"field": "column", "type": "nominal", "title": x_title},
            {"field": "value", "type": "quantitative", "format": ".4g"},
        ],
    }
    spec["title"]["offset"] = 14
    if encoding["color"]["legend"]:
        encoding["color"]["legend"].update(tickCount=5, titleLimit=480)
    spec["layer"] = [{"mark": "rect", "encoding": encoding}]
    rows = _cluster_axis(spec, "y", matrix, list(frame.index), plot_config, groups if group_axis == "y" else None)
    cols = _cluster_axis(spec, "x", matrix.T, list(frame.columns), plot_config, groups if group_axis == "x" else None)
    spec["usermeta"] = {"rows": len(rows), "columns": len(cols), "row_order": rows,
                        "column_order": cols, "row_transform": "none", "groups": groups or {}}
    return spec


def _facet_bar_spec(
    values: list[dict[str, Any]],
    plot_config: dict[str, Any],
    *,
    x_field: str,
    y_field: str,
    facet_field: str,
    y_title: str,
) -> dict[str, Any]:
    palette = plot_config.get("palette") or {}
    x_domain = list(dict.fromkeys(item[x_field] for item in values))
    palette = table_palette(x_domain, palette)
    colors = [palette[key] for key in x_domain]
    spec = _base_spec(plot_config, values)
    spec["facet"] = {
        "column": {
            "field": facet_field,
            "type": "nominal",
            "title": None,
        }
    }
    grade_encoding = {
        "field": x_field,
        **_axis(plot_config, "x", "Grade", axis_type="nominal"),
        "sort": {"field": "order", "order": "ascending"},
    }
    value_encoding = {"field": y_field, **_axis(plot_config, "y", y_title, zero=True)}
    value_encoding["axis"]["tickCount"] = 5
    spec["facet"]["column"]["header"] = {"labelFontSize": (plot_config.get("font_size") or {}).get("label", 11),
                                          "labelPadding": 15}
    spec["title"]["offset"] = 15
    color_encoding = {
        "field": x_field,
        "type": "nominal",
        "scale": {"domain": x_domain, "range": colors},
        "legend": _legend(plot_config, title="Grade"),
    }
    tooltip = [
        {"field": x_field, "type": "nominal"},
        {"field": facet_field, "type": "nominal"},
        {"field": y_field, "type": "quantitative", "format": ".3g"},
    ]
    layers = [{
        "mark": {"type": "bar", "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85)},
        "encoding": {
            "x": grade_encoding, "y": value_encoding,
            "color": color_encoding, "tooltip": tooltip,
        },
    }]
    if any("error_lower" in item for item in values):
        layers.append({
            "transform": [{"filter": "isValid(datum.error_lower) && isValid(datum.error_upper)"}],
            "mark": {"type": "rule", "color": "#262626", "strokeWidth": 1},
            "encoding": {
                "x": grade_encoding,
                "y": {"field": "error_upper", "type": "quantitative"},
                "y2": {"field": "error_lower"},
            },
        })
    if plot_config.get("show_significance_letters", True) and any(item.get("significance_letter") for item in values):
        layers.append({
            "transform": [{"filter": "isValid(datum.significance_letter) && datum.significance_letter !== ''"}],
            "mark": {"type": "text", "dy": -5, "baseline": "bottom", "fontSize": 11, "fontWeight": "bold", "color": "#222222"},
            "encoding": {
                "x": grade_encoding,
                "y": {"field": "label_y", "type": "quantitative"},
                "text": {"field": "significance_letter", "type": "nominal"},
            },
        })
    panels = list(dict.fromkeys(row[facet_field] for row in values))
    spec["facet"]["column"]["sort"] = panels
    spec["spec"] = {"layer": layers, "width": max(150, spec.pop("width") // len(panels)),
                    "height": spec.pop("height")}
    spec["resolve"] = {"scale": {"y": "independent"}}
    spec.pop("mark", None)
    spec.pop("encoding", None)
    return spec


def _bar_rows(data_dir, filename, field, value, selection):
    frame = _measurements(data_dir / filename, field, value, selection)
    values = []
    for row in frame.to_dict("records"):
        number = row[value]
        row["order"] = grade_sort_key(row["grade"])
        if "sd" in row:
            row.update(error_lower=number - row["sd"], error_upper=number + row["sd"])
        if row.get("significance_letter"):
            row["label_y"] = row.get("error_upper", number)
        unit = row.get("unit", "").strip()
        row[field + "_label"] = f"{row[field]} ({unit})" if unit else row[field]
        values.append(row)
    return values


def _constituent_bar_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    values = _bar_rows(data_dir, "tea_constituents.csv", "metric", "mean", plot_config.get("metrics"))
    return _facet_bar_spec(values, plot_config, x_field="grade", y_field="mean",
                           facet_field="metric_label", y_title=plot_config.get("y_unit") or "Content")


def _bioactivity_bar_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    values = _bar_rows(data_dir, "bioactivity_assays.csv", "assay", "value", plot_config.get("assays"))
    return _facet_bar_spec(values, plot_config, x_field="grade", y_field="value",
                           facet_field="assay_label", y_title="Value")


def _sensory_scores_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    values = _bar_rows(data_dir, "sensory_scores.csv", "attribute", "score", plot_config.get("attributes"))
    palette = plot_config.get("palette") or {}
    attributes = list(dict.fromkeys(row["attribute"] for row in values))
    palette = table_palette(attributes, palette)
    spec = _base_spec(plot_config, values)
    spec["mark"] = {
        "type": "bar",
        "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85),
    }
    spec["encoding"] = {
        "x": {
            "field": "grade",
            **_axis(plot_config, "x", "Grade", axis_type="nominal"),
            "sort": {"field": "order", "order": "ascending"},
        },
        "y": {"field": "score", **_axis(plot_config, "y", str(plot_config.get("y_title") or "Score"), zero=True)},
        "xOffset": {"field": "attribute", "type": "nominal"},
        "color": {
            "field": "attribute",
            "type": "nominal",
            "scale": {
                "domain": attributes,
                "range": [palette[key] for key in attributes],
            },
            "legend": _legend(plot_config, title="Attribute"),
        },
        "tooltip": [
            {"field": "grade", "type": "nominal"},
            {"field": "attribute", "type": "nominal"},
            {"field": "score", "type": "quantitative", "format": ".2f"},
        ],
    }
    if "sd" in values[0]:
        bar_layer = {"mark": spec.pop("mark"), "encoding": spec.pop("encoding")}
        spec["layer"] = [
            bar_layer,
            {
                "transform": [{"filter": "isValid(datum.error_lower) && isValid(datum.error_upper)"}],
                "mark": {"type": "rule", "color": "#262626", "strokeWidth": 1},
                "encoding": {"x": {"field": "grade", "type": "nominal", "sort": {"field": "order", "order": "ascending"}}, "xOffset": {"field": "attribute", "type": "nominal"}, "y": {"field": "error_upper", "type": "quantitative"}, "y2": {"field": "error_lower"}},
            },
        ]
    return spec


def abundance_source(data_dir, plot_config):
    candidates = get_plot_spec("relative_abundance_heatmap").data_files
    source_file = str(plot_config.get("source_file") or "").strip()
    source_table = str(plot_config.get("source_table") or "").strip()
    if source_file and source_table and source_file != source_table:
        raise ValueError("source_file 与 source_table 指定了不同的相对丰度表")
    requested = source_file or source_table
    if requested:
        if Path(requested).name != requested or requested not in candidates:
            raise ValueError("相对丰度热图 source_file 不在登记的数据表中")
        path = Path(data_dir) / requested
        if not path.is_file() or is_invalidated_artifact(path):
            raise ValueError(f"找不到指定的相对丰度表：{requested}")
    else:
        available = [data_dir / name for name in candidates
                     if (data_dir / name).is_file() and not is_invalidated_artifact(data_dir / name)]
        if len(available) > 1:
            raise ValueError("检测到两张相对丰度表，请在 plot_config.source_file 中明确指定")
        path = available[0] if available else None
    if path is None:
        raise ValueError("缺少 differential_metabolites_abundance.csv / volatile_differential_abundance.csv")
    if path.is_symlink():
        raise ValueError("相对丰度表不能是软链接")
    return path


def _relative_abundance_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    path = abundance_source(data_dir, plot_config)
    frame = _read_labeled_matrix(path)
    annotations = [c for c in frame if c.lower() in {"vip", "class", "name"}]
    if annotations:
        frame.index = [" | ".join([idx] + [v for v in row if v.strip()])
                       for idx, row in frame[annotations].iterrows()]
        frame = frame.drop(columns=annotations)
        if not frame.index.is_unique or frame.empty:
            raise ValueError("相对丰度行标签重复或没有丰度列")
    numeric = frame.apply(pd.to_numeric, errors="raise")
    if not np.isfinite(numeric.to_numpy(dtype=float)).all():
        raise ValueError("相对丰度热图不能静默隐藏缺失或无穷值")
    if (numeric < 0).any().any():
        raise ValueError("log1p 相对丰度热图要求非负线性丰度")
    frame = np.log1p(numeric)
    scope = str(plot_config.get("abundance_scope") or "published_matrix")
    spec = _matrix_heatmap_spec(
        frame,
        plot_config,
        x_title="Group" if scope == "group_means" else "Sample",
        y_title="Compound",
        color_title="log1p(relative abundance)",
        scheme="YlOrRd",
        groups={c: c for c in frame.columns} if plot_config.get("sample_group_bar", True) else {},
    )
    spec["usermeta"].update(source_file=path.name, row_transform="log1p",
                             abundance_scope=scope,
                             normalization_method=plot_config.get("normalization_method") or "published by B")
    return spec


def _hca_heatmap_spec(data_dir: Path, plot_config: dict[str, Any], *, metadata_csv=None) -> dict[str, Any]:
    path = resolve_plot_data_file(data_dir, "hca_matrix.csv")
    if path is None:
        raise ValueError("缺少 hca_matrix.csv")
    frame = _read_labeled_matrix(path)
    groups = {}
    if metadata_csv and plot_config.get("sample_group_bar", True):
        from .metadata_csv import align_metadata, load_metadata_frame, match_color_by_column

        metadata = load_metadata_frame(metadata_csv)
        column = match_color_by_column("Group", columns=list(metadata), fallback=False)
        if column:
            labels = align_metadata(metadata, list(frame.index))[column]
            if labels.isna().any():
                raise ValueError("样本分组缺失")
            groups = dict(zip(frame.index, labels.tolist()))
    # HCA results received from B already contain the authoritative matrix
    # orientation/order. Re-linkage here would silently change the analysis.
    options = dict(plot_config)
    if options.get("use_published_tree", False):
        options["cluster_rows"] = False
        options["cluster_columns"] = False
    spec = _matrix_heatmap_spec(
        frame,
        options,
        x_title="Feature",
        y_title="Sample",
        color_title="Intensity",
        scheme="viridis", groups=groups, group_axis="y",
    )
    spec["usermeta"].update(tree_source="B published matrix/order" if options.get("use_published_tree", False)
                             else "independent matrix clustering")
    return spec


def _correlation_heatmap_spec(data_dir: Path, plot_config: dict[str, Any], *, include_p=True) -> dict[str, Any]:
    path = resolve_plot_data_file(data_dir, "correlation_matrix.csv")
    if path is None:
        raise ValueError("缺少 correlation_matrix.csv")
    frame = _read_labeled_matrix(path)
    numeric = frame.apply(pd.to_numeric, errors="raise")
    if not np.isfinite(numeric.to_numpy(dtype=float)).all():
        raise ValueError("相关矩阵不能静默隐藏缺失或无穷值")
    if ((numeric < -1) | (numeric > 1)).any().any():
        raise ValueError("相关系数必须在 [-1, 1] 范围内")
    spec = _matrix_heatmap_spec(
        frame,
        plot_config,
        x_title="Variable",
        y_title="Variable",
        color_title="Correlation",
        scheme="RdBu_r",
        domain=[-1, 1],
    )
    p_path = data_dir / "correlation_pvalue.csv"
    if not include_p or (not p_path.is_file() and not p_path.is_symlink()):
        return spec
    p_values = _read_labeled_matrix(p_path)
    if list(p_values.index.astype(str)) != list(frame.index.astype(str)) or list(p_values.columns.astype(str)) != list(frame.columns.astype(str)):
        raise ValueError("相关矩阵与 correlation_pvalue.csv 的行列身份或顺序不一致")
    p_values = p_values.apply(pd.to_numeric, errors="raise")
    p_array = p_values.to_numpy(dtype=float)
    off_diagonal = p_values.index.to_numpy()[:, None] != p_values.columns.to_numpy()
    if not np.isfinite(p_array[off_diagonal]).all() or ((p_array < 0) | (p_array > 1)).any():
        raise ValueError("相关矩阵的 p 值必须在 [0, 1] 范围内")
    cell_values = spec["data"]["values"]
    for cell in cell_values:
        p_value = p_values.loc[cell["row"], cell["column"]]
        cell["significance"] = (
            "***" if pd.notna(p_value) and p_value < .001 else
            "**" if pd.notna(p_value) and p_value < .01 else
            "*" if pd.notna(p_value) and p_value < .05 else ""
        )
    encoding = spec["layer"][0]["encoding"]
    spec["layer"].append({
        "transform": [{"filter": "datum.significance !== '' && datum.row !== datum.column"}],
        "mark": {"type": "text", "fontSize": 11, "color": "#111111"},
        "encoding": {"x": encoding["x"], "y": encoding["y"],
                     "text": {"field": "significance", "type": "nominal"}},
    })
    return spec



TABLE_RENDERERS = {
    "splot": _splot_spec,
    "opls_outlier": _opls_outlier_spec,
    "roc_auc_hist": _roc_auc_hist_spec,
    "log2fc_hist": _log2fc_hist_spec,
    "significance_venn": _significance_venn_spec,
    "constituent_bar": _constituent_bar_spec,
    "relative_abundance_heatmap": _relative_abundance_spec,
    "hca_heatmap": _hca_heatmap_spec,
    "correlation_heatmap": _correlation_heatmap_spec,
    "bioactivity_bar": _bioactivity_bar_spec,
    "sensory_scores": _sensory_scores_spec,
}


def build_table_spec(kind, data_dir, config, *, metadata_csv=None, include_p=True):
    if kind == "hca_heatmap":
        return _hca_heatmap_spec(data_dir, config, metadata_csv=metadata_csv)
    if kind == "correlation_heatmap":
        return _correlation_heatmap_spec(data_dir, config, include_p=include_p)
    return TABLE_RENDERERS[kind](data_dir, config)
