"""Draw explicitly bound producer tables. Model fitting and interval estimation stay upstream."""
from agent_c.identification_evidence import choose_table, read_frame
from agent_c.plotting.rank_axis import apply_rank_axis

import numpy as np
import pandas as pd

SOURCE_FILES = {
    "chromatogram": "chromatogram_points.csv",
    "chromatogram_pos": "chromatogram_points.csv",
    "chromatogram_neg": "chromatogram_points.csv",
    "rt_alignment": "rt_alignment_points.csv",
    "mz_rt": "feature_table.csv",
    "normalization": "normalization_values.csv",
    "batch_pca": "batch_pca_scores.csv",
    "set_overlap": "differential_sets.csv",
    "vip_abundance": "vip_group_abundance.csv",
    "roc": "roc_curve.csv",
    "trend": "trend_cluster_values.csv",
    "sample_review": "sample_review.csv",
    "clinical_importance": "clinical_feature_importance.csv",
}


def table(paths, name, fields):
    path = choose_table(paths, (name,))
    if path is None:
        raise ValueError(f"需要本次登记的 {name}")
    limit = 2000000 if name in {"normalization_values.csv", "chromatogram_points.csv",
                                "rt_alignment_points.csv"} else 200000
    frame = read_frame(path, max_rows=limit, text_columns=("series", "cluster", "group", "batch",
                       "model", "comparison", "landmark_id", "cohort", "positive_group"))
    if not set(fields) <= set(frame):
        raise ValueError(f"{name} 缺少字段 {sorted(set(fields) - set(frame))}")
    if frame.empty or any(frame[k].isna().any() or frame[k].astype(str).str.strip().eq("").any()
                          for k in fields):
        raise ValueError(f"{name} 为空或必需字段缺失")
    return path, frame


def numeric(frame, fields, *, nonnegative=False):
    for field in fields:
        frame[field] = pd.to_numeric(frame[field], errors="coerce")
        if not np.isfinite(frame[field]).all() or (nonnegative and (frame[field] < 0).any()):
            raise ValueError(f"{field} 含非法数值")


def unique(frame, fields):
    if frame.duplicated(list(fields)).any():
        raise ValueError("记录键重复：" + ", ".join(fields))


def paired_stages(frame, keys):
    if set(frame.stage) != {"before", "after"}:
        raise ValueError("stage 必须同时包含 before、after")
    a, b = (frame[frame.stage == stage] for stage in ("before", "after"))
    if set(map(tuple, a[list(keys)].to_numpy())) != set(map(tuple, b[list(keys)].to_numpy())):
        raise ValueError("校正前后记录不配对，不能比较不同样本或特征集合")


def make_view(kind, paths, config):
    notes = []
    if kind in {"chromatogram_pos", "chromatogram_neg"}:
        frame, sources, notes = make_view("chromatogram", paths, config)
        frame = frame[frame.polarity == kind.rsplit("_", 1)[1].upper()].copy()
        if frame.empty:
            raise ValueError("当前色谱记录中没有请求的离子模式，未复制另一模式的信号")
        return frame, sources, notes
    if kind == "chromatogram":
        path, frame = table(
            paths, "chromatogram_points.csv", ("sample_id", "polarity", "trace_type", "rt_seconds", "intensity")
        )
        numeric(frame, ("rt_seconds", "intensity"), nonnegative=True)
        if not set(frame.polarity) <= {"POS", "NEG"} or not set(frame.trace_type) <= {"TIC", "BPC"}:
            raise ValueError("色谱必须明确 POS/NEG 和 TIC/BPC，不能由特征总强度替代")
        unique(frame, ("sample_id", "polarity", "trace_type", "rt_seconds"))
        notes.append("按明确记录的离子模式和色谱类型分面，不混合正负模式；来自实际色谱记录，不保证稳定性达标。")
    elif kind == "rt_alignment":
        path, frame = table(
            paths, "rt_alignment_points.csv", ("sample_id", "landmark_id", "rt_seconds", "deviation_seconds", "stage")
        )
        numeric(frame, ("rt_seconds", "deviation_seconds"))
        unique(frame, ("sample_id", "landmark_id", "stage"))
        paired_stages(frame, ("sample_id", "landmark_id"))
        notes.append("偏差为上游对齐工具保存的相对参考保留时间差，展示实际 before/after，不从最终峰表逆推校正。")
    elif kind == "mz_rt":
        path, frame = table(paths, "feature_table.csv", ("feature_id", "mz"))
        if "rt_seconds" not in frame:
            if "rt_med" not in frame or config.get("rt_unit") != "seconds":
                raise ValueError("需要 rt_seconds 或已确认单位为秒的 rt_med")
            frame = frame.rename(columns={"rt_med": "rt_seconds"})
        numeric(frame, ("mz", "rt_seconds"), nonnegative=True)
        unique(frame, ("feature_id",))
        notes.append("每点为原始特征表中的一个检出特征；无明确 polarity 时不推断离子模式。RT 按 XCMS 秒单位契约。")
    elif kind == "normalization":
        path, frame = table(paths, "normalization_values.csv", ("feature_id", "sample_id", "stage", "intensity"))
        numeric(frame, ("intensity",))
        unique(frame, ("feature_id", "sample_id", "stage"))
        paired_stages(frame, ("feature_id", "sample_id"))
        notes.append(
            "同一样本、同一特征集合的实际校正前后值；纵轴 sign(x) log10(1+|x|)，允许后端有符号值。"
            "分布变化本身不证明批次效应消除。"
        )
    elif kind == "batch_pca":
        path, frame = table(paths, "batch_pca_scores.csv", ("sample_id", "stage", "batch", "PC1", "PC2"))
        numeric(frame, ("PC1", "PC2"))
        unique(frame, ("sample_id", "stage"))
        paired_stages(frame, ("sample_id", "batch"))
        if frame.batch.nunique() < 2:
            raise ValueError("批次 PCA 对照仅适用于有实际多批次记录的实验")
        notes.append("按真实批次着色，上游分别拟合的校正前后 PCA；不从分组或样本编号猜测批次。")
    elif kind == "set_overlap":
        path, frame = table(paths, "differential_sets.csv", ("comparison", "feature_id"))
        unique(frame, ("comparison", "feature_id"))
        if not 2 <= frame.comparison.nunique() <= 20:
            raise ValueError("差异集合比较数量须为 2–20")
        notes.append("仅统计上游已筛选集合，≤4 集合使用非面积比例 Venn，>4 自动使用 UpSet；不把无记录比较当成空集合。")
        if frame.comparison.nunique() > 4:
            notes.append("UpSet 最多展示 40 个非空交集，完整集合成员保留在随图数据中。")
    elif kind == "vip_abundance":
        path, frame = table(paths, "vip_group_abundance.csv", ("feature_id", "vip", "group", "mean_intensity"))
        numeric(frame, ("vip", "mean_intensity"))
        if (frame.vip < 0).any():
            raise ValueError("VIP 不能为负数")
        unique(frame, ("feature_id", "group"))
        if (frame.groupby("feature_id").vip.nunique() != 1).any():
            raise ValueError("同一模型特征 VIP 不一致，不能混合多个模型")
        if any(set(rows.group) != set(frame.group) for _, rows in frame.groupby("feature_id")):
            raise ValueError("各特征的实验组记录不完整")
        top = int(config.get("vip_top_n", 20))
        if top < 1:
            raise ValueError("VIP 展示数量须为正整数")
        ids = frame.groupby("feature_id").vip.first().sort_values(ascending=False, kind="stable").head(top).index
        frame = frame[frame.feature_id.isin(ids)].copy()
        notes.append("VIP 来自单一已保存模型；迷你热图为各组均值在每个特征内的 Z-score，常量行显示 0。")
    elif kind == "roc":
        path, frame = table(paths, "roc_curve.csv", ("model", "validation", "cohort",
                            "positive_group", "fpr", "tpr", "auc"))
        if not set(frame.validation) <= {"external", "holdout", "out_of_fold"} or any(
                frame[k].nunique() != 1 for k in ("validation", "cohort", "positive_group")):
            raise ValueError("ROC 必须来自相同验证方式、独立样本范围和阳性组")
        metrics = ["auc"]
        if {"ci_low", "ci_high", "ci_level"}.intersection(frame):
            metrics += ["ci_low", "ci_high", "ci_level"]
        if not set(metrics) <= set(frame):
            raise ValueError("ROC 区间记录不完整")
        numeric(frame, ["fpr", "tpr", *metrics], nonnegative=True)
        if (frame[["fpr", "tpr", *metrics]] > 1).any().any():
            raise ValueError("ROC 比例和区间必须在 0 到 1 之间")
        for _, rows in frame.groupby("model"):
            if any(rows[k].nunique() != 1 for k in metrics) or any(
                    not rows[k].is_monotonic_increasing or rows[k].iloc[0] != 0 or rows[k].iloc[-1] != 1
                    for k in ("fpr", "tpr")):
                raise ValueError("同一模型的 ROC 曲线顺序、端点或指标不一致")
        if "ci_low" in frame and ((frame.ci_low > frame.ci_high).any() or not frame.ci_level.between(0, 1, inclusive="neither").all()):
            raise ValueError("ROC 区间上下限或置信水平无效")
        notes.append("仅展示已登记的 ROC 曲线、AUC 及已有区间。验证方式为 " + frame.validation.iloc[0])
    elif kind == "trend":
        path, frame = table(
            paths, "trend_cluster_values.csv", ("feature_id", "cluster", "axis_value", "axis_type", "value")
        )
        numeric(frame, ("axis_value", "value"))
        if "series" in frame and frame.series.str.strip().eq("").any():
            raise ValueError("趋势序列编号不能为空")
        identity = ["series", "feature_id"] if "series" in frame else ["feature_id"]
        unique(frame, (*identity, "axis_value"))
        if frame.axis_type.nunique() != 1 or not set(frame.axis_type) <= {"time", "dose"}:
            raise ValueError("趋势图仅接受明确的 time/dose 有序轴")
        if (frame.groupby(identity).cluster.nunique() != 1).any() or frame.axis_value.nunique() < 3:
            raise ValueError("需要固定聚类及至少三个有序时间/剂量水平")
        for _, series in frame.groupby("series") if "series" in frame else [("All", frame)]:
            if series.axis_value.nunique() < 3:
                raise ValueError("每个序列至少需要三个实际时间/剂量水平")
            if (series.groupby("feature_id").axis_value.nunique() != series.axis_value.nunique()).any():
                raise ValueError("各特征的纵向测量水平不完整")
        notes.append(
            "展示上游已拟合 Mfuzz/K-means 等簇，不在 C 中拟合或将无序组当成时间序列。细线为特征，粗线为簇均值。"
        )
    elif kind == "sample_review":
        path, frame = table(paths, "sample_review.csv", ("sample_id", "decision", "reason"))
        unique(frame, ("sample_id",))
        if (
            not set(frame.decision) <= {"retain", "exclude", "review"}
            or frame.reason.astype(str).str.strip().eq("").any()
        ):
            raise ValueError("样本审核需明确 retain/exclude/review 及逐样本理由")
        notes.append("仅展示已保存的样本审核决定及理由，不因图上离群自动删除样本。")
    elif kind == "clinical_importance":
        path, frame = table(paths, "clinical_feature_importance.csv", ("feature_id", "importance", "method", "fit_scope"))
        numeric(frame, ("importance",), nonnegative=True)
        unique(frame, ("feature_id",))
        if frame.method.nunique() != 1 or set(frame.fit_scope) != {"full_cohort_descriptive_not_validation"}:
            raise ValueError("特征重要性必须声明同一模型的方法及描述性拟合范围")
        notes.append("来自单独的全队列描述性拟合；不是折外验证指标、p 值或 SHAP，不将该拟合分数用于 ROC。")
    else:
        raise ValueError("未知投稿证据图类型")
    return frame, [path], notes


def draw(fig, kind, frame, config):
    """Draw into a caller-owned Agg figure; no global pyplot state."""
    if kind in {"chromatogram_pos", "chromatogram_neg"}:
        kind = "chromatogram"
    if kind in {"chromatogram", "rt_alignment", "normalization", "batch_pca", "trend"}:
        if kind == "chromatogram":
            groups = list(frame.groupby(["polarity", "trace_type"], sort=True))
        elif kind in {"rt_alignment", "normalization", "batch_pca"}:
            groups = [(stage, frame[frame.stage == stage]) for stage in ("before", "after")]
        else:
            keys = ["series", "cluster"] if "series" in frame else "cluster"
            groups = list(frame.groupby(keys, sort=True))
        cols = 2 if len(groups) == 4 else min(3, len(groups))
        fig.set_size_inches(max(7.2, 3.5 * cols), max(3.8, 3.0 * int(np.ceil(len(groups) / cols))))
        axes = fig.subplots(int(np.ceil(len(groups) / cols)), cols, squeeze=False).ravel()
        for ax, (name, rows) in zip(axes, groups):
            ax.set_title(" / ".join(name) if isinstance(name, tuple) else str(name))
            if kind in {"chromatogram", "rt_alignment"}:
                for sample, trace in rows.groupby("sample_id", sort=True):
                    trace = trace.sort_values("rt_seconds")
                    ax.plot(
                        trace.rt_seconds,
                        trace.intensity if kind == "chromatogram" else trace.deviation_seconds,
                        label=sample,
                        lw=0.9,
                    )
                ax.set(
                    xlabel="Retention time (s)", ylabel="Intensity" if kind == "chromatogram" else "RT deviation (s)"
                )
                if kind == "rt_alignment":
                    ax.axhline(0, color="gray", ls="--", lw=0.7)
                ax.legend(fontsize=6, ncol=2, loc="upper center", bbox_to_anchor=(.5, -.22))
                fig.set_size_inches(fig.get_figwidth(), max(fig.get_figheight(), 7.5))
            elif kind == "normalization":
                samples = sorted(rows.sample_id.unique())
                ax.boxplot(
                    [
                        np.sign(rows[rows.sample_id == sample].intensity)
                        * np.log10(1 + abs(rows[rows.sample_id == sample].intensity))
                        for sample in samples
                    ],
                    tick_labels=samples,
                    showfliers=False,
                )
                ax.tick_params(axis="x", labelrotation=70, labelsize=6)
                ax.set(ylabel="sign(x) log10(1 + |x|)")
            elif kind == "batch_pca":
                for batch, points in rows.groupby("batch", sort=True):
                    ax.scatter(points.PC1, points.PC2, label=str(batch), s=22)
                ax.set(xlabel="PC1 score", ylabel="PC2 score")
                ax.legend(title="Batch", fontsize=7)
            else:
                for _, line in rows.groupby("feature_id", sort=True):
                    line = line.sort_values("axis_value")
                    ax.plot(line.axis_value, line.value, alpha=0.2, lw=0.7, color="#4275B5")
                mean = rows.groupby("axis_value").value.mean()
                ax.plot(mean.index, mean.values, color="#222222", marker="o")
                ax.set(xlabel=rows.axis_type.iloc[0], ylabel="Saved cluster value")
        for ax in axes[len(groups) :]:
            ax.set_visible(False)
        return
    if kind == "correlation":
        from agent_c.correlation_plot import draw_correlation
        return draw_correlation(fig, frame, config)
    if kind == "vip_abundance":
        axes = fig.subplots(1, 2, gridspec_kw={"width_ratios": [2, 1]})
        order = frame.groupby("feature_id").vip.first().sort_values(ascending=True, kind="stable")
        axes[0].hlines(range(len(order)), 0, order.values, color="#4275B5")
        axes[0].scatter(order.values, range(len(order)), color="#4275B5", s=20, alpha=.7, edgecolors="white", linewidths=.4)
        axes[0].set_yticks(range(len(order)), order.index, fontsize=7)
        axes[0].set_xlabel("VIP")
        apply_rank_axis(axes[0], order.values)
        pivot = frame.pivot(index="feature_id", columns="group", values="mean_intensity").loc[order.index]
        std = pivot.std(axis=1, ddof=0).replace(0, 1)
        z = pivot.sub(pivot.mean(axis=1), axis=0).div(std, axis=0)
        image = axes[1].imshow(z, aspect="auto", origin="lower", cmap="RdBu_r", vmin=-2, vmax=2)
        axes[1].set_xticks(range(len(pivot.columns)), pivot.columns, rotation=45, ha="right")
        axes[1].set_yticks([])
        fig.colorbar(image, ax=axes[1], label="Row Z-score", shrink=0.6)
        fig.set_size_inches(8, max(4, len(order) * 0.23))
        return
    ax = fig.subplots()
    if kind == "clinical_importance":
        ordered = frame.sort_values("importance", kind="stable")
        ax.barh(ordered.feature_id, ordered.importance, color="#4275B5")
        ax.set(xlabel=str(frame.method.iloc[0]), ylabel="Prespecified candidate feature")
        apply_rank_axis(ax, ordered.importance)
    elif kind == "sample_review":
        import textwrap

        fig.set_size_inches(10, max(3.5, len(frame) * 0.45 + 1.5))
        ax.axis("off")
        rows = [[str(r.sample_id), str(r.decision), textwrap.fill(str(r.reason), 70)] for r in frame.itertuples()]
        view = ax.table(
            cellText=rows,
            colLabels=["Sample", "Decision", "Recorded reason"],
            loc="center",
            colWidths=[0.16, 0.14, 0.7],
            cellLoc="left",
        )
        view.auto_set_font_size(False)
        view.set_fontsize(8)
        view.scale(1, 1.8)
    elif kind == "mz_rt":
        if "polarity" in frame and set(frame.polarity) <= {"POS", "NEG"}:
            for mode, rows in frame.groupby("polarity"):
                ax.scatter(rows.rt_seconds, rows.mz, label=mode, s=7, alpha=0.5)
            ax.legend()
        else:
            ax.scatter(frame.rt_seconds, frame.mz, s=7, alpha=0.5)
        ax.set(xlabel="Retention time (s)", ylabel="m/z")
    elif kind == "feature_missingness":
        ax.hist(frame.missing_fraction, bins=np.linspace(0, 1, 21), color="#4275B5")
        ax.set(xlabel="Missing fraction per feature", ylabel="Feature count", xlim=(0, 1))
    elif kind == "roc":
        for model, rows in frame.groupby("model", sort=True):
            r = rows.iloc[0]
            label = f"{model}: AUC={r.auc:.3f}"
            if "ci_low" in rows:
                label += f" ({r.ci_level:.1%} CI {r.ci_low:.3f}–{r.ci_high:.3f})"
            ax.plot(rows.fpr, rows.tpr, label=label)
        ax.plot([0, 1], [0, 1], "--", color="gray")
        ax.set(xlabel="1 - Specificity", ylabel="Sensitivity", xlim=(0, 1), ylim=(0, 1.02))
        ax.legend(fontsize=7, loc="lower right")
    elif kind == "set_overlap":
        draw_sets(fig, ax, frame)


def draw_sets(fig, ax, frame):
    """Exact exclusive counts. Four-ellipse layout has all 15 regions."""
    from matplotlib.patches import Ellipse

    names = sorted(frame.attrs.get("comparisons") or frame.comparison.unique())
    sets = [set(frame[frame.comparison == name].feature_id) for name in names]
    members = {}
    for feature in set.union(*sets):
        key = tuple(int(feature in values) for values in sets)
        members[key] = members.get(key, 0) + 1
    if len(names) > 4:
        fig.clear()
        top, bottom = fig.subplots(2, 1, gridspec_kw={"height_ratios": [2, 1]}, sharex=True)
        ranked = sorted(members, key=lambda key: (-members[key], key))[:40]
        top.bar(range(len(ranked)), [members[k] for k in ranked], color="#4275B5")
        top.set_ylabel("Exclusive intersection count")
        if len(members) > 40:
            top.set_title(f"Top 40 of {len(members)} non-empty intersections")
        for x, key in enumerate(ranked):
            ys = np.flatnonzero(key)
            bottom.scatter([x] * len(names), range(len(names)), color="#dddddd", s=15)
            bottom.scatter([x] * len(ys), ys, color="#222222", s=20)
            bottom.plot([x, x], [min(ys), max(ys)], color="#222222")
        bottom.set_yticks(range(len(names)), names, fontsize=7)
        bottom.set_xticks([])
        fig.set_size_inches(max(7.2, len(ranked) * 0.22), max(4, len(names) * 0.22 + 3))
        return
    layouts = {
        2: [(-0.5, 0, 2, 2, 0), (0.5, 0, 2, 2, 0)],
        3: [(-0.5, 0.3, 2, 2, 0), (0.5, 0.3, 2, 2, 0), (0, -0.5, 2, 2, 0)],
        4: [
            (-0.2853, 0.2702, 3.5834, 1.4133, 77.7581),
            (-0.2970, 0.5734, 2.9191, 1.7456, 36.2858),
            (0.5472, 0.4511, 3.2574, 1.5546, 115.5597),
            (0.3072, -0.3126, 3.6585, 1.7469, 142.4725),
        ],
    }
    grid = np.linspace(-2.3, 2.3, 320)
    xx, yy = np.meshgrid(grid, grid)
    mask = np.zeros(xx.shape, dtype=int)
    margins = []
    for i, (x, y, width, height, angle) in enumerate(layouts[len(names)]):
        rad = np.deg2rad(angle)
        dx, dy = xx - x, yy - y
        dist = ((dx * np.cos(rad) + dy * np.sin(rad)) / (width / 2)) ** 2 + (
            (-dx * np.sin(rad) + dy * np.cos(rad)) / (height / 2)
        ) ** 2
        mask += (dist < 1).astype(int) * 2**i
        margins.append(abs(dist - 1))
        color = ["#4275B5", "#D98046", "#4B9D80", "#A47BB6"][i]
        ax.add_patch(
            Ellipse((x, y), width, height, angle=angle, facecolor=color, edgecolor=color, alpha=0.22, label=names[i])
        )
    for bits in range(1, 2 ** len(names)):
        area = mask == bits
        key = tuple(int(bool(bits & 2**i)) for i in range(len(names)))
        if not area.any():
            if members.get(key, 0):
                raise ValueError("Venn 布局无法表示当前交集")
            continue
        score = np.where(area, np.min(margins, axis=0), -1)
        iy, ix = np.unravel_index(np.argmax(score), score.shape)
        ax.text(xx[iy, ix], yy[iy, ix], str(members.get(key, 0)), ha="center", va="center", fontsize=9)
    ax.set(xlim=(-2.4, 2.4), ylim=(-2.1, 2.1), aspect="equal")
    ax.axis("off")
    ax.legend(fontsize=7, loc="upper left", title="Non-area-proportional sets")
