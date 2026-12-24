"""Shared, descriptive score geometry; never refits or moves the observed scores.

Supported modes
---------------
- ``global="covariance"``: sample-covariance chi2(df=2) probability radius. It
  describes a fitted Gaussian score distribution, NOT a confidence interval for
  the mean, a finite-sample Hotelling test, or a validated outlier classifier.
- ``groups="hull"``: the observed within-group range (legacy behaviour).
- ``groups="ellipse_t"``: the per-group bivariate-t ellipse produced by R
  ``ggplot2::stat_ellipse(type = "t", level = <level>)``. Internally that is
  ``MASS::cov.trob`` robust covariance plus the
  ``sqrt(2 * stats::qf(level, 2, n - 1))`` radius. The geometry is delegated to
  real R; no statistical approximation is reimplemented here.

For t ellipses, groups with fewer than four observations or collinear
observations are skipped with an explicit audit record and never fall back to a hull.
"""

from __future__ import annotations

import csv
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from scipy.spatial import ConvexHull, QhullError

from agent_c.plotting.paper_plot_helpers import (
    DEFAULT_ELLIPSE_LEVEL, chi_square_radius, ellipse_polyline,
)

ELLIPSE_METHOD = "ellipse_t"
ELLIPSE_SOURCE = "R ggplot2::stat_ellipse(type='t')"
ELLIPSE_MINIMUM_OBSERVATIONS = 4
ELLIPSE_SEGMENTS = 180
ELLIPSE_TIMEOUT_SECONDS = 300.0

_ELLIPSE_R_TEMPLATE = """
options(warn = 1)
if (!requireNamespace("ggplot2", quietly = TRUE)) {
  stop("ggplot2 is required for stat_ellipse(type='t')")
}
suppressPackageStartupMessages(library(ggplot2))
arguments <- commandArgs(trailingOnly = TRUE)
frame <- read.csv(arguments[1], colClasses = c("character", "numeric", "numeric"),
                  na.strings = character(), stringsAsFactors = FALSE)
collected <- NULL
for (label in unique(frame$group)) {
  subset <- frame[frame$group == label, , drop = FALSE]
  panel <- ggplot(subset, aes(x = x, y = y)) +
    stat_ellipse(type = "t", level = __LEVEL__, segments = __SEGMENTS__)
  built <- ggplot_build(panel)$data[[1]]
  collected <- rbind(collected, data.frame(
    group = label, x = built$x, y = built$y, stringsAsFactors = FALSE
  ))
}
if (is.null(collected)) {
  collected <- data.frame(group = character(0), x = numeric(0), y = numeric(0), stringsAsFactors = FALSE)
}
write.csv(collected, arguments[2], row.names = FALSE)
""".strip()


def _ellipse_r_script(level: float) -> str:
    return (
        _ELLIPSE_R_TEMPLATE.replace("__LEVEL__", repr(float(level)))
        .replace("__SEGMENTS__", str(ELLIPSE_SEGMENTS))
    )


def _write_ellipse_input(path: Path, points: np.ndarray, labels: np.ndarray, eligible: dict[str, str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["group", "x", "y"])
        for token, group in eligible.items():
            for x, y in points[labels == group]:
                writer.writerow([token, repr(float(x)), repr(float(y))])


def _read_ellipse_vertices(path: Path) -> dict[str, list[list[float]]]:
    vertices: dict[str, list[list[float]]] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != ["group", "x", "y"]:
            raise ValueError("Unexpected ellipse output columns")
        for row in reader:
            if None in row or not row["group"]:
                raise ValueError(f"Invalid ellipse output row {reader.line_num}")
            vertices.setdefault(row["group"], []).append([float(row["x"]), float(row["y"])])
    return vertices


def _stat_ellipse_vertices(
    points: np.ndarray, labels: np.ndarray, eligible: list[str], level: float, *, audit: dict
) -> dict[str, list[list[float]]]:
    """Delegate each group's bivariate-t ellipse to R ``ggplot2::stat_ellipse``.

    R errors, missing packages and timeouts are surfaced as ``RuntimeError`` so
    that a broken R environment never silently degrades into a different region.
    """
    from src.tools.shared.runtime_helpers import _get_rscript, _r_libpaths_prefix

    try:
        rscript = _get_rscript()
    except FileNotFoundError as exc:
        raise RuntimeError(
            f"Rscript is required to compute stat_ellipse(type='t'): {exc}"
        ) from exc
    prefix = _r_libpaths_prefix()
    script = _ellipse_r_script(level)
    expression = f"{prefix}\n{script}" if prefix else script
    with tempfile.TemporaryDirectory(prefix="score_ellipse_") as workspace:
        root = Path(workspace)
        input_path = root / "scores.csv"
        output_path = root / "vertices.csv"
        script_path = root / "stat_ellipse.R"
        tokens = {f"g{i}": group for i, group in enumerate(eligible)}
        _write_ellipse_input(input_path, points, labels, tokens)
        script_path.write_text(expression, encoding="utf-8")
        command = [
            rscript,
            "--vanilla",
            str(script_path),
            str(input_path),
            str(output_path),
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=ELLIPSE_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"R ggplot2::stat_ellipse exceeded {ELLIPSE_TIMEOUT_SECONDS:g}s"
            ) from exc
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip() or "no diagnostics"
            raise RuntimeError(
                f"R ggplot2::stat_ellipse failed with exit code {result.returncode}: {detail}"
            )
        diagnostics = (result.stderr or "").strip()
        if diagnostics:
            audit["r_diagnostics"] = diagnostics
        try:
            output = _read_ellipse_vertices(output_path)
            if output.keys() != tokens.keys():
                missing = [name for key, name in tokens.items() if key not in output]
                unknown = sorted(output.keys() - tokens.keys())
                raise ValueError(f"missing groups {missing}, unexpected IDs {unknown}")
            return {name: output[key] for key, name in tokens.items()}
        except (OSError, csv.Error, TypeError, ValueError) as exc:
            raise RuntimeError(f"Invalid R stat_ellipse output: {exc} {diagnostics}".strip()) from exc


def _validate_ellipse(vertices, group, diagnostics):
    points = np.asarray(vertices, dtype=float)
    if (points.shape != (ELLIPSE_SEGMENTS + 1, 2)
            or not np.isfinite(points).all()
            or not np.allclose(points[0], points[-1], rtol=1e-12, atol=1e-12)
            or np.unique(points[:-1], axis=0).shape[0] != ELLIPSE_SEGMENTS
            or np.linalg.matrix_rank(points - points.mean(axis=0)) < 2):
        raise RuntimeError(f"Invalid R stat_ellipse contour for group {group!r} {diagnostics}".strip())


def score_regions(xy, groups, config=None):
    points = np.asarray(xy, dtype=float)
    if points.ndim != 2 or points.shape[1] != 2 or len(points) != len(groups):
        raise ValueError("Score regions require matching n-by-2 scores and group labels")
    if not np.isfinite(points).all():
        raise ValueError("Score regions require finite observed coordinates")
    cfg = config or {}
    global_mode, group_mode = cfg.get("global", "none"), cfg.get("groups", "none")
    if global_mode not in {"none", "covariance"} or group_mode not in {"none", "hull", ELLIPSE_METHOD}:
        raise ValueError("Supported score regions: global=none|covariance; groups=none|hull|ellipse_t")
    level = None
    if global_mode == "covariance" or group_mode == ELLIPSE_METHOD:
        try:
            level = float(cfg.get("level", DEFAULT_ELLIPSE_LEVEL))
        except (TypeError, ValueError) as exc:
            raise ValueError("Score region level must be numeric") from exc
        if not 0 < level < 1:
            raise ValueError("Score region level must be between zero and one")
    regions = []
    audit = {
        "n_samples": len(points),
        "level": level,
        "global": {"method": global_mode},
        "groups": {},
    }
    if global_mode == "covariance":
        rec = audit["global"]
        rec.update(level=level, interpretation="descriptive Gaussian score contour; not a mean confidence interval")
        outline = ellipse_polyline(points[:, 0], points[:, 1], level=level, n_points=ELLIPSE_SEGMENTS)
        if not outline:
            rec["skipped"] = "too few points or no stable two-dimensional spread"
        else:
            vertices = [[p["x"], p["y"]] for p in outline]
            if not np.isfinite(vertices).all():
                raise ValueError("Non-finite global score contour")
            regions.append({"group": None, "method": "covariance", "vertices": vertices})
            rec.update(center=points.mean(axis=0).tolist(), covariance=np.cov(points.T, ddof=1).tolist(),
                       squared_radius=chi_square_radius(level) ** 2, ddof=1)
    if group_mode == "hull":
        labels = np.asarray(groups, dtype=str)
        for group in dict.fromkeys(labels):
            subset = points[labels == group]
            unique = np.unique(subset, axis=0)
            method = "hull"
            if len(unique) >= 3 and np.linalg.matrix_rank(unique - unique.mean(axis=0)) == 2:
                try:
                    vertices = unique[ConvexHull(unique).vertices]
                    vertices = np.vstack([vertices, vertices[0]])
                except QhullError:
                    # Near-collinear replicates can pass matrix_rank but fail
                    # Qhull's stricter tolerance. Keep actual endpoints; never
                    # joggle measured scores to manufacture a nonzero area.
                    _, _, basis = np.linalg.svd(unique - unique.mean(axis=0), full_matrices=False)
                    projection = unique @ basis[0]
                    vertices = unique[[projection.argmin(), projection.argmax()]]
                    method = "degenerate_range"
            else:
                # Degenerate range: a point or the segment joining extreme observations.
                vertices = unique if len(unique) <= 1 else unique[[0, -1]]
                method = "degenerate_range"
            regions.append({"group": str(group), "method": method, "vertices": vertices.tolist()})
            audit["groups"][str(group)] = {
                "n": len(subset),
                "method": method,
                "interpretation": "observed sample range; no confidence claim",
            }
    if group_mode == ELLIPSE_METHOD:
        labels = np.asarray(groups, dtype=str)
        eligible: list[str] = []
        for group in dict.fromkeys(labels):
            subset = points[labels == group]
            record = {
                "n": int(len(subset)),
                "method": ELLIPSE_METHOD,
                "level": level,
                "segments": ELLIPSE_SEGMENTS,
                "source": ELLIPSE_SOURCE,
                "interpretation": "descriptive bivariate-t group ellipse; not a significance test",
            }
            if len(subset) < ELLIPSE_MINIMUM_OBSERVATIONS:
                record["method"] = "none"
                record["skipped"] = (
                    f"fewer than {ELLIPSE_MINIMUM_OBSERVATIONS} observations for stat_ellipse"
                )
            elif np.linalg.matrix_rank(subset - subset.mean(axis=0)) < 2:
                record["method"] = "none"
                record["skipped"] = "collinear observations have no bivariate ellipse"
            else:
                eligible.append(str(group))
            audit["groups"][str(group)] = record
        if eligible:
            computed = _stat_ellipse_vertices(points, labels, eligible, level, audit=audit)
            for group in eligible:
                vertices = computed[group]
                _validate_ellipse(vertices, group, audit.get("r_diagnostics", ""))
                regions.append({"group": group, "method": ELLIPSE_METHOD, "vertices": vertices})
    return regions, audit
