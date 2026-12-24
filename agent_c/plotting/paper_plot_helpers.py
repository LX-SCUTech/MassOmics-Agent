"""Shared score geometry, QC labels, figure export and VIP annotations."""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# ggsci NPG, the shared fixed order for grades/groups in composite figures.
NPG_COLORS = (
    "#E64B35",
    "#4DBBD5",
    "#00A087",
    "#3C5488",
    "#F39B7F",
    "#8491B4",
    "#91D1C2",
    "#DC0000",
)
QC_ROLE_TOKENS = ("qc", "blank", "pool", "pooled qc", "quality control", "qualitycontrol", "混合质控", "质控")

# Ellipse geometry is only reported for a level with a closed-form 2-D radius.
DEFAULT_ELLIPSE_LEVEL = 0.95
_ELLIPSE_EPSILON = 1e-12


def is_qc_label(label: Any, roles: dict[str, str] | None = None) -> bool:
    """Use explicit group roles first, then only recognized labels or numbered controls."""
    role = roles.get(str(label)) if isinstance(roles, dict) else None
    if role:
        return role in {"qc", "blank"}
    text = re.sub(r"[_ -]+", " ", str(label).casefold().strip())
    return re.sub(r" ?\d+$", "", text) in QC_ROLE_TOKENS


def ellipse_enabled(plot_config: dict[str, Any] | None) -> bool:
    """Ellipse switch from ``plot_config["ellipse"]`` / ``marks.ellipse`` (default on)."""
    cfg = plot_config or {}
    if "ellipse" in cfg:
        value = cfg["ellipse"]
        if isinstance(value, dict):
            return bool(value.get("show", True))
        if value is not None:
            return bool(value)
    marks = cfg.get("marks") if isinstance(cfg.get("marks"), dict) else {}
    if "ellipse" in marks:
        return bool(marks["ellipse"])
    return True


def show_grid_enabled(plot_config: dict[str, Any] | None, *, default: bool = False) -> bool:
    """Explicit ``show_grid`` wins; otherwise the style default applies."""
    cfg = plot_config or {}
    value = cfg.get("show_grid")
    if value is None:
        return bool(default)
    return bool(value)


def chi_square_radius(level: float = DEFAULT_ELLIPSE_LEVEL) -> float:
    """Radius of a 2-D chi-square equal-density contour (``sqrt(chi2.ppf(level, 2))``).

    For two degrees of freedom the quantile has the closed form
    ``-2 * ln(1 - level)``, so no scipy dependency is needed.
    """
    level = float(level)
    if not 0.0 < level < 1.0 or not math.isfinite(level):
        raise ValueError(f"ellipse level must be between 0 and 1, got {level!r}")
    return math.sqrt(-2.0 * math.log(1.0 - level))


def confidence_ellipse_params(
    xs: np.ndarray,
    ys: np.ndarray,
    *,
    level: float = DEFAULT_ELLIPSE_LEVEL,
    n_std: float | None = None,
) -> tuple[float, float, float, float, float] | None:
    """Return ``(cx, cy, width, height, angle_deg)`` for a score group.

    Uses the sample covariance and a chi-square equal-density radius, i.e. the
    usual "Covariance / 95% chi-square" definition.  The axes are not widened:
    fewer than three finite points, a non-finite covariance or a rank-deficient
    (collinear) group all return ``None`` so the caller can report that no
    ellipse was drawn.
    """
    x = np.asarray(xs, dtype=float)
    y = np.asarray(ys, dtype=float)
    mask = np.isfinite(x) & np.isfinite(y)
    x, y = x[mask], y[mask]
    if x.size < 3:
        return None
    radius = float(n_std) if n_std is not None else chi_square_radius(level)
    if not math.isfinite(radius) or radius <= 0:
        return None
    cov = np.cov(x, y, ddof=1)
    if cov.shape != (2, 2) or not np.isfinite(cov).all():
        return None
    values, vectors = np.linalg.eigh(cov)
    if np.any(values < 0):
        values = np.maximum(values, 0.0)
    order = values.argsort()[::-1]
    values, vectors = values[order], vectors[:, order]
    major, minor = float(values[0]), float(values[1])
    if major <= 0 or minor <= major * _ELLIPSE_EPSILON:
        return None
    angle = math.degrees(math.atan2(vectors[1, 0], vectors[0, 0]))
    width = 2.0 * radius * math.sqrt(major)
    height = 2.0 * radius * math.sqrt(minor)
    if not (math.isfinite(width) and math.isfinite(height)) or width <= 0 or height <= 0:
        return None
    return float(x.mean()), float(y.mean()), width, height, angle


def ellipse_axis_bounds(
    cx: float,
    cy: float,
    width: float,
    height: float,
    angle_deg: float,
) -> tuple[float, float, float, float]:
    """Bounding range ``(xmin, xmax, ymin, ymax)`` of a rotated ellipse.

    The rotated extent is required: a long axis turned vertical otherwise lets
    the axes clip the ellipse.
    """
    a = float(width) / 2.0
    b = float(height) / 2.0
    radians = math.radians(float(angle_deg))
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    dx = math.sqrt((a * cos_a) ** 2 + (b * sin_a) ** 2)
    dy = math.sqrt((a * sin_a) ** 2 + (b * cos_a) ** 2)
    return cx - dx, cx + dx, cy - dy, cy + dy


def ellipse_polyline_from_params(
    params: tuple[float, float, float, float, float],
    *,
    n_points: int = 72,
) -> list[dict[str, float]]:
    """Sample a closed rotated ellipse as ``{"x", "y", "t"}`` points."""
    cx, cy, width, height, angle = params
    n_points = max(8, int(n_points))
    t = np.linspace(0.0, 2.0 * math.pi, n_points, endpoint=False)
    a, b = width / 2.0, height / 2.0
    radians = math.radians(angle)
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    px, py = a * np.cos(t), b * np.sin(t)
    xr = cx + px * cos_a - py * sin_a
    yr = cy + px * sin_a + py * cos_a
    xr = np.append(xr, xr[0])
    yr = np.append(yr, yr[0])
    return [{"x": float(x), "y": float(y), "t": i} for i, (x, y) in enumerate(zip(xr, yr))]


def ellipse_polyline(
    xs: np.ndarray,
    ys: np.ndarray,
    *,
    level: float = DEFAULT_ELLIPSE_LEVEL,
    n_std: float | None = None,
    n_points: int = 72,
) -> list[dict[str, float]]:
    """Closed polygon of the score-group ellipse, or ``[]`` when degenerate."""
    params = confidence_ellipse_params(xs, ys, level=level, n_std=n_std)
    if params is None:
        return []
    return ellipse_polyline_from_params(params, n_points=n_points)


def save_figure_png_svg(
    fig,
    png_path: str | Path,
    *,
    dpi: int = 300,
    write_svg: bool = True,
    write_pdf: bool = True,
    bbox_inches: str | None = None,
) -> Path | None:
    """Write the PNG and (optionally) the same figure as an editable SVG.

    Returns the SVG path when it was written, otherwise ``None`` so callers do
    not claim a vector output that does not exist. By default PDF is written alongside the
    PNG for collision QA and publication packaging. Required export failures
    propagate to the caller; the sidecar records actual resolution and fonts.
    """
    from agent_c.plotting.journal_export import export_matplotlib_figure

    out = Path(png_path)
    report = export_matplotlib_figure(
        fig, out, dpi=dpi, bbox_inches=bbox_inches,
        write_pdf=write_pdf, write_svg=write_svg, copy_svg=True,
    )
    return Path(report["preview_svg"]) if write_svg else None


def hide_isolates_enabled(plot_config: dict[str, Any] | None) -> bool:
    cfg = plot_config or {}
    if "hide_isolates" in cfg:
        return bool(cfg["hide_isolates"])
    marks = cfg.get("marks") if isinstance(cfg.get("marks"), dict) else {}
    if "hide_isolates" in marks:
        return bool(marks["hide_isolates"])
    return True


def direction_from_log2fc(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "unknown"
    if not math.isfinite(number) or number == 0:
        return "unknown"
    return "up" if number > 0 else "down"


def _same_comparison(left: pd.DataFrame, right: pd.DataFrame) -> bool:
    # Both files must declare the same comparison. Reject conflicting source
    # identifiers, including IDs that differ only by a leading zero.
    matched = False
    for key in ("contrast_id", "comparison_id", "comparison", "contrast",
                "source_id", "source", "source_step", "run_id", "feature_namespace",
                "group_a", "group_b"):
        if key not in left and key not in right:
            continue
        if key not in left or key not in right:
            return False
        a, b = left[key], right[key]
        if (a.isna().any() or b.isna().any() or a.nunique() != 1 or b.nunique() != 1
                or not a.iloc[0].strip() or a.iloc[0] != b.iloc[0]):
            return False
        if key in {"contrast_id", "comparison_id", "comparison", "contrast"}:
            matched = True
    return matched


def join_vip_volcano(data_dir: str | Path) -> pd.DataFrame:
    """A missing or ambiguous annotation never replaces an observed VIP score."""
    import logging
    from agent_c.plotting.plot_edit_registry import resolve_plot_data_file
    from agent_c.plotting.volcano_data import normalize_volcano_columns

    def features(path):
        table = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
        keys = [k for k in ("Feature", "feature_id", "ID", "feature") if k in table]
        if not keys or any(not table[k].equals(table[keys[0]]) for k in keys[1:]):
            raise ValueError(f"{path.name} 缺少唯一的特征编号列")
        ids = table[keys[0]].str.strip()
        if ids.isna().any() or ids.eq("").any():
            raise ValueError(f"{path.name} 缺少有效特征编号")
        table["Feature"] = ids
        return table

    root = Path(data_dir)
    vip_path = resolve_plot_data_file(root, "vip_scores.csv")
    if vip_path is None or vip_path.is_symlink():
        raise ValueError("缺少当前结果目录的 VIP 表")
    raw = features(vip_path)
    frame = normalize_volcano_columns(raw, explicit_y="VIP")
    if "vip" not in frame:
        raise ValueError("VIP 表缺少 VIP 列")
    scores = pd.to_numeric(frame["vip"], errors="raise")
    for key in ("VIP", "Vip"):
        if key in raw:
            other = pd.to_numeric(raw[key], errors="raise")
            if not ((other == scores) | (other.isna() & scores.isna())).all():
                raise ValueError("VIP 表内的分数列冲突")
    frame["VIP"] = scores
    if not scores.notna().any() or not np.isfinite(scores.dropna()).all():
        raise ValueError("VIP 数值无效")
    unique = not frame["Feature"].duplicated().any()
    reason = "VIP 表内的方向" if "log2FC" in frame and unique else "未核实同一比较及唯一特征"
    if not unique:
        frame = frame.drop(columns=["log2FC", "log2fc", "log2FoldChange"], errors="ignore")
    volcano = resolve_plot_data_file(root, "volcano_results.csv")
    if unique and volcano and volcano != vip_path and not volcano.is_symlink():
        try:
            table = features(volcano)
            if _same_comparison(frame, table) and not table["Feature"].duplicated().any():
                table = normalize_volcano_columns(table, explicit_y="log2FC")
                extra = [c for c in ("log2FC", "pvalue", "padj", "Significant", "mz", "rt_med")
                         if c in table and c not in frame]
                if extra:
                    frame = frame.merge(table[["Feature", *extra]], on="Feature",
                                        how="left", validate="one_to_one")
                if "log2FC" in extra:
                    reason = "同一比较下按唯一特征编号连接"
        except (OSError, ValueError) as exc:
            logging.getLogger(__name__).warning("无法核实 VIP 差异旁注，保留原始结果：%s", exc)
    nodes_path = resolve_plot_data_file(root, "network_nodes.csv")
    if nodes_path and not nodes_path.is_symlink() and unique:
        nodes = pd.read_csv(nodes_path, dtype={"feature_id": str, "Feature": str, "node_id": str})
        key = next((k for k in ("feature_id", "Feature", "node_id") if k in nodes), None)
        extra = [c for c in ("precursor_mz", "rt", "chemical_category", "name") if c in nodes and c not in frame]
        if key and extra and not nodes[key].duplicated().any():
            table = nodes[[key, *extra]].rename(columns={key: "Feature"})
            frame = frame.merge(table, on="Feature", how="left", validate="one_to_one")
    frame.attrs["direction_reason"] = reason
    return frame


__all__ = [
    "hide_isolates_enabled",
    "direction_from_log2fc",
    "join_vip_volcano",

    "DEFAULT_ELLIPSE_LEVEL",
    "NPG_COLORS",
    "QC_ROLE_TOKENS",
    "chi_square_radius",
    "confidence_ellipse_params",
    "ellipse_axis_bounds",
    "ellipse_enabled",
    "ellipse_polyline",
    "ellipse_polyline_from_params",
    "is_qc_label",
    "save_figure_png_svg",
    "show_grid_enabled",
]
