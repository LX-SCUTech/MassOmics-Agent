"""Shared MS2LDA panel selection and descriptive group summaries."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.metadata_roles import statistical_metadata
from src.network_plot_data import motif_peaks as peaks
from .candidate_panels import bind_matrix
from .identification_evidence import choose_table, read_frame

KINDS = {
    "motif_evidence": (
        "Shared MS/MS patterns",
        "MS2LDA · 共享碎片与代表特征",
        "哪些特征共享碎片模式，主要碎片及中性丢失是什么？",
    ),
    "motif_groups": (
        "Motif-associated relative abundance",
        "MS2LDA · 分组关联丰度",
        "同一碎片模式关联的特征在各组如何变化？",
    ),
}


def scores(path):
    import csv

    with path.open(encoding="utf-8-sig", newline="") as stream:
        header = next(csv.reader(stream), [])
    if len(header) < 2 or header[0] not in {"feature_id", "spectrum_id"} or len(set(header)) != len(header):
        raise ValueError("需要唯一谱图或特征编号及不重复的 Motif 列")
    a = pd.read_csv(path, dtype=str, keep_default_na=False).set_index(header[0])
    a.index = a.index.str.strip()
    if a.empty or a.index.duplicated().any() or "" in a.index:
        raise ValueError("谱图或特征编号为空或重复")
    a = a.apply(pd.to_numeric, errors="raise")
    if not np.isfinite(a.to_numpy()).all() or (a < 0).any().any():
        raise ValueError("关联权重应非负且有限")
    return a


def motif_tables(paths):
    pair = []
    for name in ("spectra_motif_scores.csv", "mass2motifs.csv"):
        matches = [p for p in paths if p.name == name]
        if len(matches) != 1:
            raise ValueError(f"需要唯一的 {name}，请核对 MS2LDA 来源")
        pair.append(matches[0])
    s, t = pair
    if s.parent != t.parent:
        raise ValueError("关联表与模式表必须来自同一步骤")
    a = scores(s)
    table = read_frame(t)
    if "motif_id" not in table or table.motif_id.isna().any():
        raise ValueError("缺少模式编号")
    table = table.set_index("motif_id")
    if table.index.has_duplicates or set(a.columns) != set(table.index):
        raise ValueError("两张表的模式编号不一致或重复")
    if (a > 1).any().any() or not np.allclose(a.sum(axis=1), 1, atol=0.001):
        raise ValueError("该表的权重未按谱图归一，不能使用概率阈值")
    return a, table, pair


def select(a, table, limit, cut, eligible=None, minimum=5, coverage=0.5):
    if not 1 <= limit <= 10 or not 0 < cut <= 1:
        raise ValueError("模式数量应为 1–10，关联阈值应在 (0,1] 内")
    ranked = []
    for mid in a:
        weights = a[mid][a[mid] >= cut].sort_values(ascending=False, kind="stable")
        total = len(weights)
        if eligible is not None:
            weights = weights[weights.index.isin(eligible)]
        if len(weights) < minimum or len(weights) < total * coverage:
            continue
        row = table.loc[mid]
        fr = peaks(row.get("top_fragments"))
        nl = peaks(row.get("top_losses"))
        if not fr or len(fr) + len(nl) < 2:
            continue
        signature = {}
        for tag, lst in enumerate((fr, nl)):
            for m, p in lst:
                key = tag, round(m, 2)
                signature[key] = signature.get(key, 0.0) + p
        norm = np.linalg.norm(list(signature.values()))
        signature = {k: v / norm for k, v in signature.items()}
        ranked.append((mid, weights, fr, nl, signature))
    ranked.sort(key=lambda r: (max(r[4].values()) > 0.95, -len(r[1]), -r[1].sum(), r[0]))
    chosen = []
    for item in ranked:
        sig = item[4]
        if any(sum(v * prev[4].get(k, 0) for k, v in sig.items()) >= 0.95 for prev in chosen):
            continue
        chosen.append(item)
        if len(chosen) == limit:
            break
    if not chosen:
        raise ValueError(f"没有满足条件的模式。需至少 {minimum} 个有效成员、覆盖率 ≥ {coverage:.0%} 并有碎片概率记录。")
    return chosen


MATRICES = ("feature_table_linear.csv", "feature_table_filtered_imputed.csv", "feature_table_redundancy_filtered.csv",
            "feature_table_filtered.csv", "statistical_input_features.csv", "feature_table.csv")


def _group_data(a, paths, meta_path, metadata):
    if a.index.name != "feature_id" or (metadata is None and not meta_path):
        raise ValueError("需要能对齐 feature_id 的丰度表和分组信息")
    path = choose_table(paths, MATRICES)
    if path is None:
        raise ValueError("缺少当前比较的丰度矩阵")
    meta = metadata
    if meta is None:
        sheet, _ = statistical_metadata(meta_path)
        meta = sheet.rename(columns={"Sample": "_sample", "Group": "_group", "Role": "_role"})
    frame, key, samples, _ = bind_matrix(path, meta)
    if frame[key].duplicated().any():
        raise ValueError("丰度矩阵特征编号重复")
    bio = [(r, c) for r, c in samples if r["_role"] == "sample"]
    groups = pd.Series({c: r["_group"] for r, c in bio}, dtype=str)
    if len(groups) != sum(meta._role == "sample") or groups.nunique() < 2 or groups.value_counts().min() < 2:
        raise ValueError("需要完整匹配的至少两组生物样本，每组至少两个观测")
    x = frame.set_index(key)[groups.index].apply(pd.to_numeric, errors="raise")
    x = x.loc[np.isfinite(x).all(axis=1) & (x >= 0).all(axis=1)]
    x = x.loc[x.median(axis=1) > 0]
    x = x.div(x.median(axis=1), axis=0)
    return x, groups, [path] if metadata is not None else [path, Path(meta_path)]


def make_view(kind, paths, meta_path, config, *, metadata=None):
    """paths must already be scoped by the caller to this analysis and comparison."""
    if kind not in KINDS:
        raise ValueError("未知的碎片模式图型")
    a, table, sources = motif_tables(paths)
    cut = float(config.get("motif_threshold", 0.3))
    minimum = int(config.get("motif_min_features", 5))
    coverage = float(config.get("motif_min_coverage", 0.5))
    if minimum < 2 or not 0 < coverage <= 1:
        raise ValueError("模式成员下限至少为2，覆盖率须在 (0,1] 内")
    limit = int(config.get("top_n", 6))
    x = None
    optional_note = ""
    if kind == "motif_groups" or (meta_path and a.index.name == "feature_id" and any(p.name in MATRICES for p in paths)):
        try:
            matrix, groups, inputs = _group_data(a, paths, meta_path, metadata)
            candidates = select(a, table, limit, cut, matrix.index, minimum, coverage)
            aligned = []
            for entry in candidates:
                w = entry[1]
                score = matrix.loc[w.index].T.dot(w / w.sum())
                if np.isfinite(score).all() and score.groupby(groups).median().min() > 0 and score.median() > 0:
                    aligned.append(entry)
            if not aligned:
                raise ValueError("模式组中位数非正，无法联合展示")
        except (OSError, ValueError) as exc:
            if kind == "motif_groups":
                raise
            optional_note = f"仅展示谱图，未采用分组数据。{exc}"
        else:
            x, chosen = matrix, aligned
            sources.extend(inputs)
    if x is None:
        chosen = select(a, table, limit, cut, None, minimum, coverage)

    notes = [
        f"按关联权重 ≥ {cut:g} 的谱数排序，单峰主导的模式后排。"
        "碎片及丢失按 0.01 分箱，保留概率向量余弦低于 0.95 的不同模式。模型关联不确证结构。"
    ]
    notes.append(
        f"有效成员至少 {minimum} 个，覆盖率 ≥ {coverage:.0%}。"
        + ("代表特征和分组丰度使用同一有效集合。" if x is not None else "仅谱图证据，未关联丰度矩阵。")
    )
    if optional_note:
        notes.append(optional_note)
    rows = []
    if kind == "motif_evidence":
        for mid, w, fr, nl, _ in chosen:
            for fid, v in w.items():
                rows.append(
                    dict(
                        motif=mid,
                        associated_id=fid,
                        weight=v,
                        support=len(w),
                        linked=int(a[mid].ge(cut).sum()),
                        aligned=x is not None,
                        fragments=json.dumps(fr),
                        losses=json.dumps(nl),
                        id_type=a.index.name,
                    )
                )
        notes.append("各行按权重列出最多两条代表谱。棒高为各行碎片或丢失列内的相对模型概率，最高棒归一到 1。")
    else:
        for mid, w, *_ in chosen:
            used = w
            score = x.loc[used.index].T.dot(used / used.sum())
            med = score.groupby(groups, sort=False).median()
            if med.min() <= 0 or score.median() <= 0 or not np.isfinite(score).all():
                continue
            for sample, value in score.items():
                group = groups[sample]
                rows.append(
                    dict(
                        motif=mid,
                        group=group,
                        sample=sample,
                        score=value,
                        group_median=med[group],
                        log2_ratio=np.log2(med[group] / score.median()),
                        used=len(used),
                        support=int(a[mid].ge(cut).sum()),
                        member_weights=json.dumps(used.to_dict()),
                    )
                )
        if not rows:
            raise ValueError("没有可对齐至少两个完整、非负、中位数为正的特征的模式")
        sparse = list(dict.fromkeys(r["motif"] for r in rows if 2 * r["used"] < r["support"]))
        if sparse:
            notes.append("标有 † 的模式可用特征不足关联数的一半，仅作探索参考（" + "、".join(sparse) + "）。")
        notes.append(
            "只用生物样本。各特征除以自身样本中位数后按模式权重加权平均，"
            "颜色为组中位数与全体样本中位数之比的 log2。仅描述相对变化，未检验显著性。"
        )
    return pd.DataFrame(rows), sources, notes


def draw(fig, kind, frame, config):
    import matplotlib as mpl

    fs = config.get("font_size", 9)
    blue = config.get("color", "#407c92")
    ink = "#19384b"
    ids = frame.motif.unique()
    n = len(ids)

    def short(s):
        return s.replace("Motif_", "M")

    if kind == "motif_evidence":
        data = frame.drop_duplicates("motif")
        fig.set_size_inches(10.2, 1.65 + n * 0.72)
        axes = fig.subplots(1, 4, gridspec_kw={"width_ratios": [1.25, 1.85, 1.85, 1.45]})
        fig.subplots_adjust(
            left=0.095, right=0.98, top=1 - 0.98 / fig.get_figheight(), bottom=0.52 / fig.get_figheight(), wspace=0.16
        )
        for ax, title in zip(
            axes,
            [
                "Used / linked" if data.aligned.iloc[0] else "Linked spectra",
                "Fragments  ·  m/z",
                "Neutral losses  ·  Da",
                "Top features" if data.id_type.iloc[0] == "feature_id" else "Top spectra",
            ],
        ):
            ax.set_title(title, loc="left", fontsize=fs + 1, color=ink, weight="bold")
            ax.set_ylim(n - 0.5, -0.5)
            ax.spines[:].set_visible(False)
            ax.set_yticks([])
            ax.tick_params(length=0, labelsize=fs - 1, colors=ink)
            for j in range(n):
                ax.axhline(j + 0.49, lw=0.5, color="#d9e3e8")
        ax = axes[0]
        ax.barh(range(n), data.support, height=0.29, color=blue)
        ax.set_yticks(range(n), [short(m) for m in ids], fontsize=fs)
        ax.set_xlim(0, data.support.max() * 1.6)
        ax.set_xticks([])
        axes[3].set_xticks([])
        for i, row in enumerate(data.itertuples()):
            ax.text(
                row.support + 0.035 * data.support.max(),
                i,
                f"{row.support}/{row.linked}" if row.aligned else str(row.support),
                va="center",
                fontsize=fs,
                color=ink,
            )
            for j, r in enumerate(frame[frame.motif == row.motif].head(2).itertuples()):
                axes[3].text(0, i - 0.14 + j * 0.28, r.associated_id, va="center", fontsize=fs - 1, color=ink)
                axes[3].text(
                    1, i - 0.14 + j * 0.28, f"{r.weight:.2f}", ha="right", va="center", fontsize=fs - 1, color=blue
                )
        for ax, col, color in zip(axes[1:3], ["fragments", "losses"], [blue, "#c4713c"]):
            sets = data[col].map(json.loads)
            high = max((m for peaks in sets for m, p in peaks), default=1)
            ax.set_xlim(0, high * 1.1)
            ax.xaxis.set_major_locator(mpl.ticker.MaxNLocator(4))
            for i, lst in enumerate(sets):
                if not lst:
                    ax.text(0.5, i, "—", fontsize=fs, color=ink)
                    continue
                m, p = zip(*lst)
                ax.vlines(m, i + 0.32, i + 0.32 - 0.41 * np.array(p) / max(p), color=color, lw=1.4)
                ax.text(
                    m[0],
                    i - 0.33,
                    f"{m[0]:.3f}",
                    ha="right" if m[0] > high * 0.7 else "left",
                    va="top",
                    color=ink,
                    fontsize=fs - 1,
                    bbox=dict(facecolor="white", edgecolor="none", pad=0.1, alpha=0.82),
                )
        fig.text(
            0.095,
            1 - 0.43 / fig.get_figheight(),
            f"Weight ≥ {float(config.get('motif_threshold', 0.3)):g}    ·    Each stick panel scaled to its maximum"
            "    ·    Right column shows association weights",
            fontsize=fs,
            color="#496578",
        )
    else:
        groups = list(frame.group.unique())
        z = (
            frame.drop_duplicates(["motif", "group"])
            .pivot(index="motif", columns="group", values="log2_ratio")
            .loc[ids, groups]
        )
        limit = max(0.1, float(np.abs(z.values).max()))
        sparse = (2 * frame.used < frame.support).any()
        bottom = max(1.05, 0.22 + max(map(len, groups)) * fs * 0.009) + 0.24 * int(sparse)
        fig.set_size_inches(max(6.4, 3.1 + 0.78 * len(groups)), 1.4 + bottom + 0.54 * n)
        h = fig.get_figheight()
        ax = fig.add_subplot()
        fig.subplots_adjust(
            left=1.55 / fig.get_figwidth(), right=1 - 1.15 / fig.get_figwidth(), top=1 - 0.9 / h, bottom=bottom / h
        )
        im = ax.imshow(z, aspect="auto", cmap="RdBu_r", vmin=-limit, vmax=limit)
        ax.set_xticks(range(len(groups)), groups, rotation=38, ha="right", fontsize=fs)
        ax.set_yticks(
            range(n),
            [
                f"{short(r.motif)}   {r.used}/{r.support}" + (" †" if 2 * r.used < r.support else "")
                for r in frame.drop_duplicates("motif").itertuples()
            ],
            fontsize=fs,
        )
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0, pad=6)
        for (i, j), v in np.ndenumerate(z.values):
            ax.text(
                j,
                i,
                f"{v:+.2f}",
                ha="center",
                va="center",
                fontsize=fs,
                color="white" if abs(v) > 0.62 * limit else ink,
            )
        bar = fig.colorbar(
            im,
            cax=fig.add_axes(
                [
                    ax.get_position().x1 + 0.18 / fig.get_figwidth(),
                    bottom / h,
                    0.13 / fig.get_figwidth(),
                    ax.get_position().height,
                ]
            ),
        )
        if sparse:
            fig.text(0.04, 0.1 / h, "†  Fewer than half of linked features available", color="#98521c", fontsize=fs - 1)
        bar.outline.set_visible(False)
        bar.ax.tick_params(labelsize=fs - 1)
        fig.text(
            0.04,
            1 - 0.54 / h,
            "Used / linked features     ·     log2(group median / overall median)",
            fontsize=fs,
            color=ink,
        )
