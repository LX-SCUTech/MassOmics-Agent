"""Shared geometry helpers for paper-grade PCA / PLS-DA score plots.

The SIMCA- and ggplot-style score renderers on the Web and the standalone
Agent C path both use these functions, so a score figure has one definition of
the ellipse geometry, QC handling and explained-variance formatting.

Scientific contract
-------------------
* Ellipses are derived from the observed scores only.  A degenerate
  (rank-deficient) covariance is reported as "no ellipse" instead of being
  widened into a plausible-looking confidence region.
* ``size_by`` is honoured only when the caller names a metadata column; a
  numeric metadata column is never picked automatically.
* No module here imports ``web_frontend``: the shared core has no web session
  dependency.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

GRADE_ORDER = ["Supreme", "Premium", "Special", "Grade I", "Grade II"]
FIVE_GRADE = frozenset(GRADE_ORDER)
BK_DY_QC = frozenset({"BK", "DY", "QC"})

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
GRADE_COLORS = {grade: NPG_COLORS[i] for i, grade in enumerate(GRADE_ORDER)}

# QC / Blank / Pool roles never carry a biological group colour.  ``plot_theme``
# uses this same predicate for palette assignment, so a sample classified as QC
# for colouring is also treated as QC by the score styles.
QC_ROLE_TOKENS = ("qc", "quality control", "quality_control", "blank", "pool", "混合质控")

# Ellipse geometry is only reported for a level with a closed-form 2-D radius.
DEFAULT_ELLIPSE_LEVEL = 0.95
_ELLIPSE_EPSILON = 1e-12


def is_qc_label(label: Any) -> bool:
    """True when the score group label denotes QC/Blank/Pool rather than a group."""
    text = str("" if label is None else label).strip().casefold()
    return bool(text) and any(token in text for token in QC_ROLE_TOKENS)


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


def show_grid_enabled(plot_config: dict[str, Any] | None, *, default: bool) -> bool:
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


def variance_fraction(value: Any) -> float | None:
    """Explained variance as a fraction; accepts a percent value > 1.5 as percent."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number / 100.0 if number > 1.5 else number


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
    PNG for collision QA and publication packaging; failures leave an explicit
    ``.pdf_error.txt`` sidecar.
    """
    import matplotlib as mpl

    out = Path(png_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    export = {"facecolor": "white", "bbox_inches": bbox_inches}
    fig.savefig(out, dpi=dpi, **export)
    if write_pdf:
        pdf = out.with_suffix(".pdf")
        try:
            fig.savefig(pdf, format="pdf", **export)
        except Exception as exc:
            pdf_error = out.with_suffix(".pdf_error.txt")
            pdf_error.write_text(str(exc), encoding="utf-8")
    if not write_svg:
        return None
    svg = out.with_suffix(".svg")
    try:
        with mpl.rc_context({"svg.fonttype": "none"}):
            fig.savefig(svg, format="svg", **export)
    except Exception:
        return None
    return svg if svg.is_file() else None


__all__ = [
    "BK_DY_QC",
    "DEFAULT_ELLIPSE_LEVEL",
    "FIVE_GRADE",
    "GRADE_COLORS",
    "GRADE_ORDER",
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
    "variance_fraction",
]
