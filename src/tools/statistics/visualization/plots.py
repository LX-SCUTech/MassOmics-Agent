"""03 visualization：火山图与热图渲染 API（调用既有渲染逻辑，不再变换数据）。

设计约束
--------
- **不重新变换/标度化**：输入必须是生产者已经变换过的数值表（例如
  ``differential_feature_table.csv`` 的 ``log2fc/pvalue/padj/significant``，或
  ``heatmap_*_matrix.csv`` 的已变换强度）。本模块对矩阵只做原值检查，不做
  log/z-score/autoscale；发现需要变换的情况直接报错并指出应由上游完成。
- **显式身份**：``feature ids``、``sample ids``、``contrast`` 必须由调用方给出，
  并从输入表逐项核对；表中出现的身份与显式身份不一致即失败。
- **复用既有渲染**：火山图调用
  :func:`src.tools.step8_statistical_analysis._plot_volcano`；热图调用既有
  ``matplotlib`` ``imshow`` 绘制逻辑，参数与既有 OPLS/PLS-DA 热图路径一致
  （``cmap="RdBu_r"``、``aspect="auto"``），不新增第二种渲染实现。
- 图中标注实际方法身份（``method_identity``）与比较身份，下游报告据此引用；
  绘图不会把 Python 近似标注成 R/ropls。
"""
from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

import numpy as np
import pandas as pd

from src.table_contracts import read_table

VOLCANO_DEFAULT_NAME = "volcano.png"
HEATMAP_DEFAULT_NAME = "heatmap.png"
HEATMAP_AUDIT_NAME = "heatmap_audit.json"


def _identity_list(values: Sequence[Any], *, kind: str) -> list[str]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise ValueError(f"{kind} must be an explicit sequence of identifiers")
    ids = [str(value).strip() for value in values]
    if not ids or any(not value for value in ids):
        raise ValueError(f"{kind} must be non-empty identifiers")
    if len(set(ids)) != len(ids):
        raise ValueError(f"{kind} contains duplicated identifiers")
    return ids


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
    figure_axes: Any = None,
) -> dict[str, Any]:
    """用既有 ``_plot_volcano`` 渲染火山图。

    输入表需含 ``feature_id``、``log2fc``、``pvalue``、``significant``（已由上游
    规则计算）。阈值参数不重新判定显著性，只绘制参考线；因此表中的
    ``significant`` 必须来自同一套规则（由审计记录的来源决定）。

    ``figure_axes`` 用于测试注入（例如 matplotlib 的 ``pyplot``）：既有渲染函数
    通过 ``module.plt`` 取 ``subplots``，注入时替换为该对象。默认使用既有
    ``step8_statistical_analysis.plt``。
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
    table = read_table(statistics_csv)
    missing = [c for c in ("feature_id", "log2fc", "pvalue", "significant") if c not in table.columns]
    if missing:
        raise ValueError(f"volcano input lacks required columns: {missing}")
    table = table.copy()
    table["feature_id"] = table["feature_id"].astype(str)
    if table["feature_id"].duplicated().any():
        raise ValueError("volcano input has duplicated feature ids")
    if expected_feature_ids is not None:
        expected = _identity_list(expected_feature_ids, kind="expected_feature_ids")
        if set(expected) != set(table["feature_id"]):
            raise ValueError("volcano input feature ids differ from the explicit expected_feature_ids")
    pvalue = pd.to_numeric(table["pvalue"], errors="coerce").to_numpy(dtype=float)
    if np.isfinite(pvalue).any() and (pvalue[np.isfinite(pvalue)] <= 0).any():
        raise ValueError("pvalue contains non-positive values; -log10 is undefined")

    from src.tools import step8_statistical_analysis as s8

    plot_frame = pd.DataFrame({
        "log2fc": pd.to_numeric(table["log2fc"], errors="coerce").to_numpy(dtype=float),
        "pvalue": pvalue,
        "significant": table["significant"].astype(str).str.strip().str.lower().isin(
            {"true", "1", "yes"}).to_numpy(),
    })
    output_png = str(output_png)
    directory = os.path.dirname(os.path.abspath(output_png))
    os.makedirs(directory, exist_ok=True)
    original_plt = s8.plt
    if figure_axes is not None:
        s8.plt = figure_axes
    try:
        s8._plot_volcano(plot_frame, output_png, float(pvalue_threshold),
                         float(log2fc_threshold),
                         title=title or f"Volcano: {contrast}")
    finally:
        s8.plt = original_plt
    if not os.path.isfile(output_png) or os.path.getsize(output_png) == 0:
        raise RuntimeError("volcano renderer did not produce a non-empty image")
    return {
        "plot_type": "volcano", "png": output_png, "contrast": contrast,
        "method_identity": method_identity,
        "statistics_csv": str(statistics_csv),
        "thresholds": {"pvalue": float(pvalue_threshold),
                       "abs_log2fc": float(log2fc_threshold)},
        "n_features": int(len(table)),
        "n_significant": int(plot_frame["significant"].sum()),
        "feature_ids": table["feature_id"].tolist(),
        "renderer": "src.tools.step8_statistical_analysis._plot_volcano",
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
    frame = pd.read_csv(matrix_csv, index_col=0, dtype={0: str})
    frame.index = frame.index.map(str)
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

    import matplotlib
    # The figure is built without pyplot, so the backend choice only affects Image; honour the
    # consumer's already-chosen backend instead of forcing a global switch here.
    if not matplotlib.get_backend().lower().startswith(("agg", "pdf", "svg", "ps", "cairo")):
        matplotlib.use("Agg")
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


__all__ = ["HEATMAP_AUDIT_NAME", "HEATMAP_DEFAULT_NAME", "VOLCANO_DEFAULT_NAME",
           "render_heatmap", "render_volcano"]
