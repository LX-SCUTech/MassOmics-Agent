"""M02 sample correlations. The source matrix is never modified."""
from __future__ import annotations

import numpy as np
import pandas as pd


def _pair_stats(matrix):
    values = matrix.to_numpy()[np.triu_indices(len(matrix), k=1)]
    good = values[np.isfinite(values)]
    stats = {"valid_pairs": len(good), "total_pairs": len(values)}
    if good.size:
        stats.update(min=float(good.min()), median=float(np.median(good)), max=float(good.max()))
    return stats


def make_correlation_view(values, samples, path, config):
    # Preserve metadata order within each biological group, and place QC last.
    matched = [(row, col) for row, col in samples if row["_role"] in ("sample", "qc")]
    if len(matched) < 2:
        raise ValueError("排除实验空白后，相关性图至少需要两个已匹配的生物样本或 QC")
    order = {}
    for row, _ in matched:
        order.setdefault(row["_group"], len(order))
    matched.sort(key=lambda pair: (pair[0]["_role"] == "qc", order[pair[0]["_group"]]))
    names = [col for _, col in matched]
    roles = [row["_role"] for row, _ in matched]
    labels = [row["_group"] for row, _ in matched]
    qc = [col for row, col in matched if row["_role"] == "qc"]
    values = values[names]
    mode = config.get("correlation_scale")
    if mode not in ("raw", "log1p"):
        raise ValueError("请明确选择按表内数值 raw 或线性强度 log1p 计算相关性")
    logged = mode == "log1p"
    if logged and (config.get("intensity_scale") != "linear" or (values < 0).any().any()):
        raise ValueError("log1p 需要明确记录的非负线性强度")
    counts = values.notna().to_numpy(dtype=np.int64)
    counts = counts.T @ counts
    raw = values.corr(method="pearson", min_periods=3).clip(-1, 1)
    display = np.log1p(values).corr(method="pearson", min_periods=3).clip(-1, 1) if logged else raw
    stats = _pair_stats(display)
    if not stats["valid_pairs"]:
        raise ValueError("不同样本间共同有效特征不足或样本为常量，相关性不可计算")
    triangle = np.triu_indices(len(names), k=1)
    valid_counts = counts[triangle][np.isfinite(display.to_numpy()[triangle])]
    summary = dict(sample_count=len(names), biological_count=len(names) - len(qc), qc_count=len(qc),
                   correlation_scale="log1p" if logged else "raw", source_matrix=path.name,
                   features_min=int(valid_counts.min()), features_max=int(valid_counts.max()),
                   all_pairs=stats, qc_pairs=_pair_stats(display.loc[qc, qc]),
                   qc_input_pairs=_pair_stats(raw.loc[qc, qc]))
    n = len(names)
    frame = pd.DataFrame({
        "sample_a": np.repeat(names, n), "sample_b": np.tile(names, n),
        "role_a": np.repeat(roles, n), "role_b": np.tile(roles, n),
        "group_a": np.repeat(labels, n), "group_b": np.tile(labels, n),
        "r": raw.to_numpy().ravel(), "r_display": display.to_numpy().ravel(),
        "correlation_scale": summary["correlation_scale"], "n_features": counts.ravel(),
    })
    frame.attrs["correlation_summary"] = summary
    method = "ln(1+x) 变换后" if logged else "按表内数值直接"
    notes = [f"所选矩阵，{method}计算 Pearson r。匹配 {n-len(qc)} 个生物样本和 {len(qc)} 个 QC，排除实验空白。"
             "每对取共同有限特征（至少 3 个），灰色对角线表示自身，非对角灰格表示不可计算。"]
    pairs = summary["qc_pairs"]
    if pairs["valid_pairs"]:
        detail = (f"QC 有效配对 {pairs['valid_pairs']}/{pairs['total_pairs']}，不含自身及重复配对。"
                  f"图示 r 中位数 {pairs['median']:.4f}，范围 {pairs['min']:.4f}–{pairs['max']:.4f}。")
        if logged and summary["qc_input_pairs"]["valid_pairs"]:
            detail += f"变换前 QC 中位数 {summary['qc_input_pairs']['median']:.4f}。"
        notes.append(detail)
    else:
        notes.append("缺少可计算的独立 QC 配对，无法据此评价 QC 一致性。")
    notes.append("相关性描述丰度模式，不能单独证明无漂移或据此剔除样本。")
    return frame, notes


def draw_correlation(fig, frame, config):
    """Draw both panels from one matrix and one colour scale."""
    from matplotlib.colors import LinearSegmentedColormap, Normalize
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle
    from matplotlib.ticker import FormatStrFormatter
    from matplotlib import colormaps

    # Display settings. Group colours come from the workspace palette.
    ink, muted, rule = "#183347", "#496477", "#CCD7DD"
    size = float(config.get("font_size", 9))
    palette = config.get("palette") or {}
    summary = frame.attrs["correlation_summary"]
    samples = frame.drop_duplicates("sample_a")
    names = samples.sample_a.tolist()
    qc = samples.loc[samples.role_a == "qc", "sample_a"].tolist()
    n, q = len(names), len(qc)
    show_qc = q >= 2
    matrix = frame.pivot(index="sample_a", columns="sample_b", values="r_display").loc[names, names]
    minimum = summary["all_pairs"]["min"]
    if minimum < 0:
        cmap, low = colormaps["RdBu_r"].copy(), -1.0
    else:
        cmap = LinearSegmentedColormap.from_list(
            "pearson", ["#EDF6F4", "#B6E0D7", "#60B6B5", "#317DA0", "#214568", "#112841"])
        low = min(.95, max(0., np.floor(minimum * 20) / 20))
    cmap.set_bad("#EBEEF0")
    norm = Normalize(low, 1.)
    summary["color_limits"] = [float(low), 1.]
    # Margins in inches allow the label area to grow independently of the matrix.
    font = min(size, 10.)
    left = max(1., min(4.8, .22 + .009 * font * max(map(len, names))))
    side = max(4.55, min(11., .195 * n), min(10., .38 * q + 1.2) if show_qc else 0)
    small = side - 1.1
    gap = max(1.28, left + .25)
    top = 1.39 if show_qc else 1.66
    bottom = max(1.35, left + .45)
    width = left + side + (gap + small if show_qc else 0) + .32
    height = top + side + bottom
    fig.set_size_inches(width, height)

    def box(x, y, w, h):
        return fig.add_axes([x / width, 1 - (y + h) / height, w / width, h / height])

    def label(x, y, text, fontsize=size, color=ink, weight="normal", **kwargs):
        fig.text(x / width, 1 - y / height, text, fontsize=fontsize, color=color,
                 weight=weight, va="center", **kwargs)

    title = config.get("title") or "Sample correlations and QC repeatability"
    label(.23, .24, title, min(config.get("title_size", 12) + 3, width * 115 / max(len(title), 1)), weight="bold")
    logged = summary["correlation_scale"] == "log1p"
    scale = "ln(1 + intensity)" if logged else "input values"
    lo, hi = summary["features_min"], summary["features_max"]
    features = f"{hi:,}" if lo == hi else f"{lo:,}–{hi:,}"
    subtitle = f"Pearson r on {scale}   ·   {features} features per valid pair"
    label(.24, .545, subtitle, min(size + .5, (width - .45) * 122 / len(subtitle)), muted)
    label(left, .89, f"{'A    ' if show_qc else ''}All samples   (n = {n})", size + 2, weight="bold")

    def panel(ids, x, length, detail):
        count = len(ids)
        ax = box(x, top, length, length)
        z = matrix.loc[ids, ids].to_numpy(copy=True)
        np.fill_diagonal(z, np.nan)
        image = ax.imshow(z, cmap=cmap, norm=norm, interpolation="nearest")
        ticks = np.arange(count)
        tick_size = min(font, max(6., length * 53 / count))
        stride = max(1, int(np.ceil(count * 8 / (length * 60))))
        shown = ticks[::stride]
        labels = [ids[i] for i in shown]
        upright = not detail or count > 6 or max(map(len, labels)) > 14
        ax.set_xticks(shown, labels, rotation=90 if upright else 45,
                      ha="center" if upright else "right", fontsize=tick_size)
        ax.set_yticks(shown, labels, fontsize=tick_size)
        ax.tick_params(length=0, pad=5, colors=ink)
        for spine in ax.spines.values():
            spine.set_visible(False)
        if count <= 45:
            ax.set_xticks(ticks[:-1] + .5, minor=True)
            ax.set_yticks(ticks[:-1] + .5, minor=True)
            ax.grid(which="minor", color="white", linewidth=.85 if detail else .32)
            ax.tick_params(which="minor", length=0)
        if detail:
            digits = min(size + 1.8, length * 72 / (count * 3.9))
            if digits >= 6:
                for i, j in np.ndindex(z.shape):
                    val = z[i, j]
                    if i == j:
                        continue
                    text = f"{val:.3f}" if np.isfinite(val) else "NA"
                    rgb = cmap(norm(val))[:3]
                    light = np.dot(rgb, [.2126, .7152, .0722]) > .55
                    ax.text(j, i, text, color=ink if light else "white", fontsize=digits,
                            ha="center", va="center", weight="medium")
        else:
            for i, j in np.argwhere(~np.isfinite(z)):
                if i != j and count <= 35:
                    ax.text(j, i, "×", color=muted, fontsize=tick_size, va="center", ha="center")
        return ax, image

    ax, image = panel(names, left, side, False)
    # Group boundaries align with both axes. The group strip runs along the top.
    pos = 0
    for k, ((role, group), rows) in enumerate(samples.groupby(["role_a", "group_a"], sort=False)):
        span = len(rows)
        color = palette.get(group) or ("#768995" if role == "qc" else colormaps["tab10"](k % 10))
        ax.add_patch(Rectangle((pos - .5, -.5 - .105 * n / side), span, .075 * n / side,
                               clip_on=False, facecolor=color, linewidth=0))
        if pos:
            ax.axvline(pos - .5, lw=1.45, color="white")
            ax.axhline(pos - .5, lw=1.45, color="white")
        if len(group) * size * .62 < side * span / n * 72:
            label(left + side * (pos + span / 2) / n, top - .216, group, size - .5, ha="center", weight="bold")
        pos += span

    # Shared legend and QC summary. Pair statistics exclude self and symmetric duplicates.
    cax = box(left, height - .52, side, .115)
    ticks = np.linspace(low, 1., 5 if low < 0 else 6)
    bar = fig.colorbar(image, cax=cax, orientation="horizontal", ticks=ticks)
    bar.outline.set_visible(False)
    bar.ax.xaxis.set_major_formatter(FormatStrFormatter("%.2f"))
    bar.ax.tick_params(labelsize=size - .5, length=2, colors=muted)
    label(left - .10, height - .46, "Pearson r", size, ha="right", weight="bold")
    if show_qc:
        right = left + side + gap
        label(right, .89, f"B    QC samples   (n = {q})", size + 2, weight="bold")
        pair = summary["qc_pairs"]
        label(right, 1.18, f"{pair['valid_pairs']} of {pair['total_pairs']} unique pairs available", size, muted)
        panel(qc, right, small, True)
        y = height - 1.14
        for offset in (-.17, .13):
            fig.add_artist(Line2D([right / width, (right + small) / width], [1 - (y + offset) / height] * 2,
                                  transform=fig.transFigure, color=rule, linewidth=.8))
        for x, heading in [(0, "Scale"), (.53, "Median r"), (1., "Range")]:
            label(right + small * x, y, heading, size, muted, "bold", ha="right" if x else "left")
        columns = [("ln(1 + x)" if logged else "Input", pair)]
        if logged:
            columns.append(("Input", summary["qc_input_pairs"]))
        for i, (name, values) in enumerate(columns, 1):
            median = f"{values['median']:.3f}" if values["valid_pairs"] else "NA"
            spread = f"{values['min']:.3f}–{values['max']:.3f}" if values["valid_pairs"] else "NA"
            label(right, y + .265 * i, name)
            label(right + small * .53, y + .265 * i, median, ha="right")
            label(right + small, y + .265 * i, spread, ha="right")
        label(right, height - .23, "Self-correlations omitted", size - .5, muted)
    else:
        label(left, 1.15, f"QC comparison unavailable (n = {q})", size, muted)
