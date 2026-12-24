"""Shared linear zoom for positive ranked scores, never counts or signed effects."""

import math

from agent_c.plotting import plot_language as pl


def rank_bounds(values):
    scores = [float(v) for v in values]
    if len(scores) < 2 or not all(map(math.isfinite, scores)):
        return None
    low, high = min(scores), max(scores)
    span = high - low
    if low <= 0 or span <= high * 1e-12 or span > high * 0.20:
        return None
    # Avoid magnifying rounding noise. Keep all displayed points inside the axis.
    pad = max(span * 0.15, high * 0.0001)
    return low - pad, high + pad


def apply_rank_axis(ax, values, config=None, *, compact=False):
    from matplotlib.ticker import MaxNLocator, ScalarFormatter
    from agent_c.plotting.plot_theme import vip_threshold_from_config

    axes = (config or {}).get("axes") or {}
    if any(axes.get(k) is not None for k in ("x_min", "x_max")):
        ax.set_xlim(left=axes.get("x_min"), right=axes.get("x_max"))
        return False
    if vip_threshold_from_config(config) is not None:
        return False
    bounds = rank_bounds(values)
    if not bounds:
        return False
    ax.set_xlim(*bounds)
    ax.xaxis.set_major_formatter(ScalarFormatter(useOffset=False))
    if compact:
        ax.set_xticks(bounds)
        ax.tick_params(axis="x", labelrotation=45)
    else:
        ax.xaxis.set_major_locator(MaxNLocator(nbins=4))
    for x in (0, 0.016):
        ax.plot(
            [x - 0.006, x + 0.006],
            [-0.012, 0.012],
            transform=ax.transAxes,
            color="#31485A",
            lw=1,
            clip_on=False,
            zorder=6,
        )
    if not compact:
        ax.set_xlabel(ax.get_xlabel() + pl.text("rank_zoom_suffix", pl.language_of(config)))
    return True


def rank_spec(spec, config=None):
    """Scale a single ranking layer. Leave shared axes with reference lines intact."""
    layers = spec.get("layer", [spec])
    if len(layers) != 1:
        return spec
    layer = layers[0]
    encoding = layer["encoding"]
    x = encoding["x"]
    scale = x["scale"]
    if any(key in scale for key in ("domainMin", "domainMax", "domain")):
        return spec
    data = layer.get("data") or spec["data"]
    bounds = rank_bounds(row[x["field"]] for row in data["values"])
    if bounds:
        scale.update(zero=False, nice=False, domain=list(bounds))
        encoding["x2"] = {"datum": bounds[0]}
        x["title"] += pl.text("rank_zoom_start_suffix", pl.language_of(config), start=bounds[0])
        x["axis"].update(tickCount=5, format=".6~g")
    return spec
