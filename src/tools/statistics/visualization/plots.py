"""03 火山图与热图。使用生产者给出的值及显著性，按登记的比较编号核对来源。
标题仅用于显示，无登记信息时不从标题猜测比较编号或数据尺度。
"""
from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from src.measurement_provenance import load_feature_views, select_table_view
from src.table_contracts import read_table, read_table_header


def _check_contrast(path, contrast, table=None):
    """独立文件可以没有来源登记。只使用明确绑定当前表的记录。"""
    ids = set()
    if table is not None and "contrast_id" in table:
        ids.update(table["contrast_id"].astype(str).str.strip())
    source = Path(path).resolve()
    records = [v for v in load_feature_views(path) if v.get("path") and Path(v["path"]).resolve() == source]
    if records:
        select_table_view(path, records)
        ids.update(str(v["contrast_id"]).strip() for v in records if v.get("contrast_id"))
    if ids and ids != {contrast.strip()}:
        raise ValueError(f"contrast={contrast!r} 与输入来源的 contrast_id 不符: {sorted(ids)}")


def _identity_list(values: Sequence[Any], *, kind: str) -> list[str]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise ValueError(f"{kind} must be an explicit sequence of identifiers")
    ids = [str(value).strip() for value in values]
    if not ids or any(not value for value in ids):
        raise ValueError(f"{kind} must be non-empty identifiers")
    if len(set(ids)) != len(ids):
        raise ValueError(f"{kind} contains duplicated identifiers")
    return ids


def _plot_volcano(frame, output_path, pvalue_threshold, log2fc_threshold, title):
    """Render values already calculated and labeled by the producing method."""
    significant = np.nan_to_num(frame["significant"].to_numpy(dtype=float)) > 0
    figure, axis = plt.subplots(figsize=(6, 5))
    axis.scatter(frame[frame.attrs["effect_column"]], -np.log10(frame["pvalue"]),
                 c=np.where(significant, "#d62728", "#7f7f7f"), s=15, alpha=0.6)
    axis.axvline(-log2fc_threshold, linestyle="--", color="gray", linewidth=0.8)
    axis.axvline(log2fc_threshold, linestyle="--", color="gray", linewidth=0.8)
    axis.axhline(-np.log10(pvalue_threshold), linestyle="--", color="gray", linewidth=0.8)
    axis.set_xlabel(frame.attrs["effect_label"])
    axis.set_ylabel("-log10(pvalue)")
    axis.set_title(title)
    figure.tight_layout()
    figure.savefig(output_path, dpi=300)
    plt.close(figure)


def render_volcano(
    statistics_csv: str,
    output_png: str,
    *,
    contrast: str,
    method_identity: Any,
    pvalue_threshold: float,
    log2fc_threshold: float,
    expected_feature_ids: Sequence[Any] | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """用既有 ``_plot_volcano`` 渲染火山图。

    输入表需含 ``feature_id``、``log2fc`` 或有定义和尺度的 ``effect_size``、``pvalue``、``significant``（已由上游
    规则计算）。阈值参数不重新判定显著性，只绘制参考线；因此表中的
    ``significant`` 必须来自同一套规则（由审计记录的来源决定）。

    仅跳过上游明确标记为 untestable 的行，并单独报告其编号和数量。
    """
    if not isinstance(contrast, str) or not contrast.strip():
        raise ValueError("contrast must be an explicit non-empty comparison identity")
    if not isinstance(method_identity, str) or not method_identity.strip():
        raise ValueError("method_identity must explicitly name the producing method/backend")
    for name, value in (("pvalue_threshold", pvalue_threshold),
                        ("log2fc_threshold", log2fc_threshold)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value):
            raise ValueError(f"{name} must be an explicit finite numeric threshold")
    if not 0 < pvalue_threshold <= 1:
        raise ValueError("pvalue_threshold must be in (0, 1]")
    if log2fc_threshold < 0:
        raise ValueError("log2fc_threshold must be non-negative")
    if not os.path.isfile(statistics_csv):
        raise FileNotFoundError(f"statistics table not found: {statistics_csv}")
    table = read_table(statistics_csv, text_columns=("contrast_id", "significant"))
    _check_contrast(statistics_csv, contrast, table)
    missing = [c for c in ("feature_id", "pvalue", "significant") if c not in table.columns]
    if missing:
        raise ValueError(f"volcano input lacks required columns: {missing}")
    effect = "log2fc"
    label = "log2FC"
    if "log2fc" not in table:
        if not {"effect_size", "fc_definition", "effect_size_scale"}.issubset(table):
            raise ValueError("volcano requires log2fc or effect_size with definition and scale")
        scales = table["effect_size_scale"].fillna("").astype(str).str.strip().unique()
        if (not table["fc_definition"].fillna("").eq("difference_of_transformed_means").all()
                or len(scales) != 1 or not scales[0] or scales[0] == "not_applicable"):
            raise ValueError("volcano requires a single defined two-group effect and scale")
        effect, label = "effect_size", scales[0]
    table = table.copy()
    table["feature_id"] = table["feature_id"].astype(str).str.strip()
    if table["feature_id"].eq("").any():
        raise ValueError("volcano input contains an empty feature_id")
    if table["feature_id"].duplicated().any():
        raise ValueError("volcano input has duplicated feature ids")
    if expected_feature_ids is not None:
        expected = _identity_list(expected_feature_ids, kind="expected_feature_ids")
        if set(expected) != set(table["feature_id"]):
            raise ValueError("volcano input feature ids differ from the explicit expected_feature_ids")
    labels = table["significant"].astype(str).str.strip().str.casefold()
    flags = labels.map({"true": True, "1": True, "yes": True, "false": False, "0": False, "no": False})
    if flags.isna().any():
        raise ValueError(f"significant 含非法标记: {labels[flags.isna()].unique().tolist()[:5]}")
    untestable = pd.Series(False, index=table.index)
    if "selection_status" in table:
        status = table["selection_status"]
        if not status.isin(["untestable", "significant", "not_significant"]).all():
            raise ValueError("selection_status 含无效状态")
        if flags.ne(status.eq("significant")).any():
            raise ValueError("significant 与 selection_status 矛盾")
        untestable = status.eq("untestable")
    for column in (effect, "pvalue"):
        values = pd.to_numeric(table[column], errors="coerce")
        invalid = ~np.isfinite(values) & ~(untestable & table[column].isna())
        if invalid.any():
            raise ValueError(f"{column} 存在无效数值，特征 {table.loc[invalid, 'feature_id'].tolist()[:5]}")
        table[column] = values
    if table.loc[untestable, "pvalue"].notna().any():
        raise ValueError("标记为 untestable 的特征存在有效 pvalue，请核对上游检验状态")
    plot_frame = table.loc[~untestable, [effect, "pvalue"]].copy()
    plot_frame.attrs.update(effect_label=label, effect_column=effect)
    if plot_frame.empty:
        raise ValueError(f"没有可绘制的检验结果，无法检验的特征数为 {int(untestable.sum())}")
    if (plot_frame["pvalue"] <= 0).any():
        raise ValueError("pvalue contains non-positive values; -log10 is undefined")
    if (plot_frame["pvalue"] > 1).any():
        raise ValueError("pvalue must not exceed 1")
    plot_frame["significant"] = flags[~untestable].astype(bool)

    output_png = str(output_png)
    directory = os.path.dirname(os.path.abspath(output_png))
    os.makedirs(directory, exist_ok=True)
    _plot_volcano(plot_frame, output_png, float(pvalue_threshold),
                  float(log2fc_threshold), title=title or f"Volcano: {contrast}")
    if not os.path.isfile(output_png) or os.path.getsize(output_png) == 0:
        raise RuntimeError("volcano renderer did not produce a non-empty image")
    return {
        "plot_type": "volcano", "png": output_png, "contrast": contrast,
        "method_identity": method_identity,
        "statistics_csv": str(statistics_csv),
        "thresholds": {"pvalue": float(pvalue_threshold),
                       f"abs_{effect}": float(log2fc_threshold)},
        "effect_column": effect, "effect_label": label,
        "n_features": len(plot_frame),
        "n_input_features": len(table),
        "n_untestable": int(untestable.sum()),
        "untestable_feature_ids": table.loc[untestable, "feature_id"].tolist(),
        "n_significant": int(plot_frame["significant"].sum()),
        "feature_ids": table.loc[~untestable, "feature_id"].tolist(),
        "renderer": "src.tools.statistics.visualization.plots._plot_volcano",
        "values_transformed_by_renderer": False,
        "transform_history": "none added; values are used exactly as stored upstream",
    }


def render_heatmap(
    matrix_csv: str,
    output_png: str,
    *,
    feature_ids: Sequence[Any],
    sample_ids: Sequence[Any],
    contrast: str,
    method_identity: str,
    intensity_scale: Any,
    colormap: str = "RdBu_r",
    title: str | None = None,
) -> dict[str, Any]:
    """渲染热图：行=显式 ``feature_ids``，列=显式 ``sample_ids``，**不再变换**。

    ``matrix_csv`` 是既有渲染路径使用的 CSV 形态（第一列为 feature 索引，其余为
    样本列，值已由上游变换）。只取显式列出的样本并按显式特征顺序排列；缺列、缺行
    或值非有限都直接失败，不做填补。

    ``intensity_scale`` 必须显式声明矩阵尺度的来源（如
    ``"log2(x+1) transformed intensity"``）；绘图本身不改变尺度。
    """
    for name, value in (("contrast", contrast), ("method_identity", method_identity),
                        ("intensity_scale", intensity_scale)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be an explicit non-empty string")
    if not os.path.isfile(matrix_csv):
        raise FileNotFoundError(f"heatmap matrix not found: {matrix_csv}")
    rows = _identity_list(feature_ids, kind="feature_ids")
    columns = _identity_list(sample_ids, kind="sample_ids")
    _check_contrast(matrix_csv, contrast)
    delimiter, header = read_table_header(matrix_csv)
    if header[0].strip():
        frame = read_table(matrix_csv, text_columns=(header[0].strip(),))
    else:
        # R write.csv exports the row names under a blank first heading.
        if len(set(header)) != len(header):
            raise ValueError("heatmap matrix contains duplicate or empty sample ids")
        frame = pd.read_csv(matrix_csv, sep=delimiter, dtype={0: str}, keep_default_na=False,
                            na_values={name: ["", "NA", "NaN", "nan"] for name in header[1:]})
    frame = frame.set_index(frame.columns[0])
    frame.index = frame.index.astype(str).str.strip()
    if frame.index.isin([""]).any():
        raise ValueError("heatmap matrix has empty feature ids")
    if frame.index.duplicated().any():
        raise ValueError("heatmap matrix has duplicated feature ids in its index")
    missing_rows = [value for value in rows if value not in frame.index]
    if missing_rows:
        raise ValueError(f"heatmap matrix lacks explicit feature ids: {missing_rows[:5]}")
    missing_columns = [value for value in columns if value not in frame.columns]
    if missing_columns:
        raise ValueError(f"heatmap matrix lacks explicit sample ids: {missing_columns[:5]}")
    values = frame.loc[rows, columns].to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("heatmap matrix contains non-finite values; no implicit imputation")

    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    fig = Figure(figsize=(10, max(3.0, 0.3 * len(rows) + 1.5)))
    ax = fig.subplots()
    canvas = FigureCanvasAgg(fig)
    image = ax.imshow(values, aspect="auto", cmap=colormap)
    fig.colorbar(image, ax=ax, label=str(intensity_scale))
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels(rows, fontsize=6)
    ax.set_xticks(range(len(columns)))
    ax.set_xticklabels(columns, rotation=90, fontsize=5)
    ax.set_title(title or f"{method_identity}: {contrast}")
    fig.tight_layout()
    fig.set_dpi(200)
    output_png = str(output_png)
    os.makedirs(os.path.dirname(os.path.abspath(output_png)), exist_ok=True)
    canvas.print_png(output_png)
    if not os.path.isfile(output_png) or os.path.getsize(output_png) == 0:
        raise RuntimeError("heatmap renderer did not produce a non-empty image")
    return {
        "plot_type": "heatmap", "png": output_png, "contrast": contrast,
        "method_identity": method_identity, "matrix_csv": str(matrix_csv),
        "feature_ids": rows, "sample_ids": columns,
        "intensity_scale": intensity_scale, "colormap": colormap,
        "matrix_shape": [len(rows), len(columns)],
        "value_range": [float(values.min()), float(values.max())],
        "renderer": "matplotlib imshow (same logic/parameters as existing ropls heatmaps)",
        "values_transformed_by_renderer": False,
        "transform_history": "none added; matrix values are rendered exactly as stored upstream",
    }


__all__ = ["render_heatmap", "render_volcano"]
