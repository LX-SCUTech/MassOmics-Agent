"""PLS-DA permutation distributions and separately identified observed metrics."""
from pathlib import Path

import numpy as np
import pandas as pd


def _values(frame, *names):
    for name in names:
        if name in frame:
            values = pd.to_numeric(frame[name], errors="raise").to_numpy(dtype=float)
            if not np.isfinite(values).all():
                raise ValueError(f"Invalid values in {name}")
            return values
    raise ValueError(f"Missing permutation column {names[0]}")


def read_permutation(path, *, validation=None, metrics_path=None):
    """For C use only the two bound tables. Web callers may supply an identified legacy table."""
    path = Path(path)
    frame = pd.read_csv(path)
    if frame.empty:
        raise ValueError("No PLS-DA permutations")
    current = validation is not None or (path.name == "plsda_permutation.csv"
                                         and any(c.endswith("_last_component") for c in frame))
    observed = None
    if current:
        x = _values(frame, "permutation")
        r = _values(frame, "R2Y_last_component")
        q = _values(frame, "Q2_last_component")
        if validation is None:
            import json

            method = json.loads(path.with_name("method_audit.json").read_text(encoding="utf-8"))
            component = method["predictive_components_used"]
            count = method["permutations"]["n"]
            metrics_path = path.with_name("plsda_metrics.csv")
        else:
            if validation["status"] != "performed" or metrics_path is None:
                raise ValueError("PLS-DA permutation validation is unavailable")
            component = validation["component"]
            count = validation["requested_permutations"]
        if len(x) != count or not np.array_equal(np.sort(x), np.arange(1, len(x) + 1)):
            raise ValueError("Permutation IDs disagree with the completed run")
        metrics = pd.read_csv(metrics_path, float_precision="round_trip")
        final = metrics.loc[metrics["component"] == f"comp{component}"]
        if len(final) != 1:
            raise ValueError("Missing or ambiguous final PLS-DA component")
        observed = tuple(float(_values(final, k)[0]) for k in ("R2Y", "Q2"))
        if validation is not None and observed != (validation["R2Y"], validation["Q2"]):
            raise ValueError("Observed PLS-DA values disagree with the evidence")
        axis = "Permutation index"
    else:
        r = _values(frame, "R2Y_last_component", "R2Y", "R2", "R2Y(cum)", "r2y", "r2")
        q = _values(frame, "Q2_last_component", "Q2", "Q2(cum)", "q2")
        similarity = "similarity" in frame or "sim" in frame
        axis = "Response similarity" if similarity else "Permutation index"
        x = _values(frame, "similarity", "sim") if similarity else _values(frame, "permutation", "perm_i", "i")
        id_column = next((name for name in ("permutation", "perm_i", "i") if name in frame), None)
        if id_column:
            ids = _values(frame, id_column)
            if (ids < 0).any() or not np.all(np.equal(ids, np.floor(ids))):
                raise ValueError("Permutation IDs must be non-negative integers")
            if len(set(ids)) != len(ids):
                raise ValueError("Duplicate permutation IDs")
            mask = ids == 0
            if mask.any():
                if int(mask.sum()) != 1:
                    raise ValueError("Duplicate observed permutation ID")
                observed = (float(r[mask][0]), float(q[mask][0]))
                x, r, q = x[~mask], r[~mask], q[~mask]
        if not len(x):
            raise ValueError("No randomized models")
    return dict(x=x, R2Y=r, Q2=q, axis=axis, observed=observed)


def draw_permutation(ax, data, colors=None, *, compact=False, metric=None, language="en"):
    from agent_c.plotting import plot_language as pl

    colors = colors or {}
    for i, (key, default) in enumerate((("R2Y", "#246797"), ("Q2", "#B24632"))):
        if metric and metric != key:
            continue
        color = colors.get(("r2_color", "q2_color")[i], default)
        ax.scatter(data["x"], data[key], color=color, s=12 if compact else 22,
                   edgecolors="none", alpha=0.75, label=key)
        if data["observed"] is not None:
            value = data["observed"][i]
            ax.axhline(value, color=color, ls="--", lw=1.2,
                       label=pl.text("observed_value", language, metric=key, value=value))
    ax.set_xlabel(pl.axis_text(data["axis"], language))
    ax.set_ylabel(metric or ("模型指标" if language == "zh" else "Model metric"))
    ax.spines[["top", "right"]].set_visible(False)
    if not compact:
        ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1), frameon=False)
