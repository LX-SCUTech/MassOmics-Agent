"""Agent C evidence panels, scoped to explicit inventory IDs and verified comparison rows."""
from pathlib import Path

import numpy as np
import pandas as pd

from agent_c import candidate_panels as candidates
from agent_c import identification_evidence as identification
from agent_c import motif_panels, publication_evidence as publication
from agent_c.identification_evidence import read_frame, selected_ids
from agent_c.results_inventory import has_kind
from agent_c.scientific_plot_data import _find_col as column
from src.table_contracts import normalize_feature_table, sample_name, table_sha256


MATRIX_KINDS = {"correlation", "feature_missingness", "missingness", "drift", "qc_rsd"}
KINDS = (MATRIX_KINDS | set(publication.SOURCE_FILES) | set(identification.SOURCES)
         | set(motif_panels.KINDS) | {"hca_dendrogram", "candidate_abundance", "annotation_evidence", "eic", "msms"})


CONFLICT_KINDS = {
    "sample_ids": MATRIX_KINDS | {"candidate_abundance", "motif_groups"},
    "sample_count": MATRIX_KINDS | {"candidate_abundance", "motif_groups"},
    "pre_imputation": {"missingness", "feature_missingness", "qc_rsd", "drift", "candidate_abundance"},
    "intensity_scale": {"correlation", "qc_rsd", "drift", "candidate_abundance", "motif_groups"},
    "transform_history": MATRIX_KINDS | {"candidate_abundance"},
    "rt_unit": {"mz_rt", "chromatogram", "chromatogram_pos", "chromatogram_neg", "rt_alignment"},
    "contrast_id": KINDS,
}

OPTIONS = ("feature_ids", "top_n", "correlation_scale", "classification_method", "classification_level",
           "abundance_style", "ref_id", "vip_top_n", "motif_threshold", "motif_min_features", "motif_min_coverage")


def check_options(kind, config):
    if kind == "correlation" and config.get("correlation_scale") not in ("raw", "log1p"):
        raise ValueError("请明确选择 correlation_scale 为 raw 或 log1p")
    if kind in motif_panels.KINDS:
        if (type(config.get("motif_min_features")) is not int
                or any(type(config.get(key)) not in (int, float)
                       for key in ("motif_threshold", "motif_min_coverage"))):
            raise ValueError("请明确指定 motif_threshold、motif_min_features 和 motif_min_coverage")
    if config.get("feature_ids") is not None:
        selected_ids(config, config["feature_ids"] if isinstance(config["feature_ids"], list) else [], 20)


def available(inventory):
    """Advertise possible primary sources only. Validate whole tables at render time."""
    result = {}
    plan = inventory.get("plan", {})
    groups, roles = plan.get("sample_groups") or {}, plan.get("sample_roles") or {}
    identified = groups and all(roles.get(s) in {"sample", "qc", "blank"} for s in groups)
    for item in inventory["files"]:
        name = item["name"]
        fields = {str(column).strip().casefold() for column in item.get("columns", [])}
        kinds = {k for k, v in publication.SOURCE_FILES.items() if name == v}
        kinds.update(k for k, names in identification.SOURCES.items() if name in names)
        if name == "eic_points.csv":
            kinds.add("eic")
        if name.lower().endswith(".mgf"):
            kinds.add("msms")
        if name == "spectra_motif_scores.csv":
            kinds.update(motif_panels.KINDS)
        if fields & {"feature_id", "feature"} and fields & {
                "msi_level", "identification_level", "confidence_level", "evidence_level",
                "compound_name", "annotation"}:
            kinds.add("annotation_evidence")
        if has_kind(item, "hca_labels"):
            kinds.add("hca_dendrogram")
        if has_kind(item, "statistics_significant"):
            kinds.update(("candidate_abundance", "set_overlap"))
        if is_matrix(item):
            kinds.add("correlation")
            if item.get("pre_imputation") is True:
                kinds.update(("missingness", "feature_missingness"))
                if item.get("intensity_scale") == "linear":
                    kinds.update(("qc_rsd", "drift"))
        if not identified:
            kinds.difference_update(MATRIX_KINDS | {"motif_groups", "candidate_abundance"})
        if "rt_seconds" not in fields and not ("rt_med" in fields and item.get("rt_unit") == "seconds"):
            kinds.discard("mz_rt")
        for field in item.get("view_conflicts", ()):
            kinds.difference_update(CONFLICT_KINDS.get(field, ()))
        for kind in sorted(kinds):
            result.setdefault(kind, []).append(item["id"])
    return result


def is_matrix(item):
    return any(has_kind(item, k) for k in ("statistics_input", "preprocessing_linear", "preprocessing_model"))


def is_linear(item):
    return has_kind(item, "preprocessing_linear") and item.get("intensity_scale") in (None, "linear")


def _check_sources(kind, inputs, inventory):
    if not inputs or inputs[0]["id"] not in available(inventory).get(kind, []):
        raise ValueError("主表与本次登记的证据图型不匹配")
    calls = {c["id"]: c for c in inventory.get("calls", [])}
    contrasts = set()
    for item in inputs:
        for field in item.get("view_conflicts", ()):
            if kind in CONFLICT_KINDS.get(field, ()):
                raise ValueError(f"{item['id']} 的生产者记录对 {field} 存在冲突")
        path = Path(item["path"])
        if item.get("sha256") and table_sha256(path) != item["sha256"]:
            raise ValueError(f"{item['id']} 在交接后已变化")
        contrast = item.get("contrast_id") or calls.get(item["owner"], {}).get("contrast_id")
        if (kind == "candidate_abundance" and contrast == "all_biological_groups"
                and is_matrix(item) and item is not inputs[0]):
            continue  # _candidate restricts this shared matrix to the recorded comparison.
        if contrast:
            contrasts.add(contrast)
    if len(inputs) == 1:
        return
    if kind == "drift":
        if (len(inputs) != 2 or inputs[1]["name"] != "metadata.csv"
                or inputs[1]["owner"] not in {inputs[0]["owner"], "external_upload"}):
            raise ValueError("进样顺序需同次执行或本次明确上传的 metadata.csv")
    elif kind not in {*identification.SOURCES, *motif_panels.KINDS, "candidate_abundance", "set_overlap"}:
        raise ValueError("此图只接受一份登记结果")
    if len(contrasts) > 1 and kind != "set_overlap":
        raise ValueError("不能混用不同比较的证据")
    if kind == "drift":
        return
    namespaces = {i.get("namespace") for i in inputs}
    if len({i["owner"] for i in inputs}) > 1 or kind in {"candidate_abundance", "set_overlap"}:
        if not all(namespaces) or len(namespaces) != 1:
            raise ValueError("跨步骤的特征来源无法唯一核对")
    if kind in identification.SOURCES:
        for item in inputs[1:]:
            if item["name"].endswith(("_edges.csv", "_layout.csv")) and item["owner"] != inputs[0]["owner"]:
                raise ValueError("网络节点、连边和布局需来自同一次执行")


def _metadata(plan):
    groups, roles = plan.get("sample_groups") or {}, plan.get("sample_roles") or {}
    if not groups or any(roles.get(s) not in {"sample", "qc", "blank"} for s in groups):
        raise ValueError("缺少原始样本分组或明确的样本角色")
    return pd.DataFrame([{"_sample": s, "_group": g, "_role": roles[s]} for s, g in groups.items()])


def _matrix_view(kind, inputs, meta, config):
    item = inputs[0]
    path = Path(item["path"])
    if not is_matrix(item) or (kind != "correlation" and item.get("pre_imputation") is not True):
        raise ValueError("需要已登记的强度矩阵，缺失率和质控只用插补前数据")
    if kind in {"drift", "qc_rsd"} and item.get("intensity_scale") != "linear":
        raise ValueError("需要明确的线性强度")
    declared, count = item.get("sample_ids"), item.get("sample_count")
    roles = dict(zip(meta._sample, meta._role))
    raw, columns = normalize_feature_table(
        read_frame(path), require_coordinates=False, view_ids=declared, roles=roles,
        metadata_ids=meta._sample if declared is None and count is None else None,
        allow_missing_blanks=declared is None)
    if raw.empty or not set(columns) <= roles.keys():
        raise ValueError("矩阵为空或有未登记身份的样本")
    if count is not None and (type(count) is not int or count != len(columns)):
        raise ValueError("矩阵样本数与生产者登记的 sample_count 不一致")
    samples = [(r, r["_sample"]) for _, r in meta.iterrows() if r["_sample"] in columns]
    values = raw[columns]
    if kind == "correlation":
        from agent_c.correlation_plot import make_correlation_view
        frame, notes = make_correlation_view(values, samples, path, config)
    elif kind == "feature_missingness":
        frame = pd.DataFrame({"feature_id": raw.feature_id, "missing_fraction": values.isna().mean(axis=1)})
        notes = ["按插补前矩阵统计各特征缺失率，保留零值。"]
    elif kind == "missingness":
        frame = pd.DataFrame([dict(sample=col, group=row["_group"], role=row["_role"],
                                   rate=values[col].isna().mean()) for row, col in samples])
        notes = ["按插补前矩阵统计各样本缺失率，保留零值。"]
    elif kind == "qc_rsd":
        qc = values[[c for row, c in samples if row["_role"] == "qc"]]
        if qc.shape[1] < 2 or (qc < 0).any().any():
            raise ValueError("需要至少两个 QC 的非负线性强度")
        mean = qc.mean(axis=1)
        rsd = 100 * qc.std(axis=1, ddof=1) / mean.where(mean > 0)
        frame = pd.DataFrame({"feature_id": raw.feature_id, "qc_rsd_percent": rsd}).dropna()
        notes = [f"QC 样本标准差除以均值，按百分比展示。{len(raw)-len(frame)} 个特征无法计算。"]
    else:
        if len(inputs) != 2:
            raise ValueError("需要实际进样顺序表")
        from src.metadata_roles import read_metadata
        sheet, roles, sid, _ = read_metadata(Path(inputs[1]["path"]))
        sheet = sheet.set_index(sheet[sid].map(sample_name), verify_integrity=True)
        for row, _ in samples:
            name = row["_sample"]
            if (name not in sheet.index or (roles and roles.get(name) != row["_role"])
                    or ("group" in sheet and sheet.at[name, "group"].strip() != row["_group"])):
                raise ValueError("进样表与计划中的样本、角色或分组不符")
        from src.tools.shared.acquisition import resolve_order
        samples = [(row, c) for row, c in samples if row["_role"] != "blank"]
        _, orders, basis = resolve_order(sheet, [sample_name(row["_sample"]) for row, _ in samples],
                                         source=inputs[0]["path"])
        if not orders:
            raise ValueError("未记录进样顺序")
        frame = pd.DataFrame([dict(sample=c, order=orders[sample_name(r["_sample"])], role=r["_role"],
                                   intensity=values[c].sum(min_count=1)) for r, c in samples])
        publication.numeric(frame, ("order", "intensity"))
        if len(frame) < 2 or frame.order.duplicated().any():
            raise ValueError("进样顺序重复或不足")
        frame = frame.sort_values("order")
        notes = [f"按进样顺序（{basis}）展示特征强度之和，不能当作原始 TIC。"]
    if kind in {"drift", "qc_rsd"}:
        notes.append("校正后参与拟合的 QC 仅反映拟合表现。评价效果需对照校正前数据和留出误差。")
    frame.attrs["samples"] = [c for row, c in samples if kind != "qc_rsd" or row["_role"] == "qc"]
    if kind == "correlation":
        frame.attrs["samples"] = list(frame.sample_a.unique())
    return frame, notes


def _selection(item, facts):
    records = [s for s in facts["statistics"] if s["owner"] == item["owner"] and item["id"] in s.get("sources", [])]
    if len(records) != 1 or not has_kind(item, "statistics_significant"):
        raise ValueError("需要共享事实中已核实的入选特征表")
    ids = read_frame(Path(item["path"])).feature_id.astype(str).tolist()
    if len(ids) != records[0]["n_selected"] or len(set(ids)) != len(ids) or not all(ids):
        raise ValueError("入选特征与事实不符")
    return records[0], ids


def _sets(inputs, facts):
    if not 2 <= len(inputs) <= 20:
        raise ValueError("请指定 2 至 20 份入选集合")
    names, rows = [], []
    for item in inputs:
        stats, ids = _selection(item, facts)
        name = item.get("contrast_id") or " vs ".join(stats.get("group_order", []))
        if not name or name in names:
            raise ValueError("比较名称缺失或重复")
        names.append(name)
        rows.extend((name, fid) for fid in ids)
    frame = pd.DataFrame(rows, columns=["comparison", "feature_id"])
    frame.attrs["comparisons"] = names
    return frame, ["使用各比较真实入选集合，保留零命中比较。"]


def _candidate(inputs, paths, meta, config, facts):
    if len(inputs) < 2 or not is_linear(inputs[1]):
        raise ValueError("候选丰度需要本次比较的入选表及线性矩阵")
    for item in inputs[2:]:
        if item["name"] in {"feature_table_filtered_preimputation.csv", "feature_table.csv"} and (
                item.get("pre_imputation") is not True or item.get("intensity_scale") != "linear"):
            raise ValueError("候选质控只接受已确认插补前的线性强度")
    stats, ids = _selection(inputs[0], facts)
    names = stats["comparison_samples"]
    bio = meta[meta._role == "sample"]
    raw, key, bound, _ = candidates.bind_matrix(paths[1], meta)
    matrix = inputs[1]
    declared, count = matrix.get("sample_ids"), matrix.get("sample_count")
    if declared is not None or count is not None:
        # Check every producer column before reducing a shared matrix to one contrast.
        aliases = {col: col.removeprefix("feature_table_") for _, col in bound}
        _, columns = normalize_feature_table(raw.rename(columns=aliases), require_coordinates=False,
                                             view_ids=declared)
        if count is not None and (type(count) is not int or len(columns) != count):
            raise ValueError("候选丰度矩阵与生产者登记的 sample_count 不一致")
    scoped = meta[(meta._role != "sample") | meta._sample.isin(names)]
    samples = [(r, c) for r, c in bound if r["_role"] != "sample" or r["_sample"] in names]
    matched = [r["_sample"] for r, _ in samples if r["_role"] == "sample"]
    if not names or set(matched) != set(names) or not set(names) <= set(bio._sample):
        raise ValueError("丰度矩阵与实际比较样本不一致")
    # Display exactly the selected IDs. Do not impose additional scientific cutoffs.
    config["preserve_top"] = True
    return candidates.candidate_view(paths, scoped, config, raw, key, samples, ids, paths[0],
                                     [paths[1]], [], config["top_n"])


def make_view(kind, inputs, inventory, facts, config):
    check_options(kind, config)
    _check_sources(kind, inputs, inventory)
    paths = [Path(t["path"]) for t in inputs]
    path = paths[0]
    if kind in MATRIX_KINDS:
        return _matrix_view(kind, inputs, _metadata(inventory["plan"]), config)
    if kind == "set_overlap" and has_kind(inputs[0], "statistics_significant"):
        return _sets(inputs, facts)
    if kind in publication.SOURCE_FILES:
        if len(paths) != 1:
            raise ValueError("专用表不能与其他输入混用")
        frame, sources, notes = publication.make_view(kind, paths, config)
    elif kind in identification.SOURCES:
        if path.name not in identification.SOURCES[kind]:
            raise ValueError("请将对应主表放在首位")
        frame, sources, notes = identification.make_view(kind, paths, config, related_paths=paths[1:])
    elif kind in motif_panels.KINDS:
        if len(inputs) < 2 or inputs[0]["owner"] != inputs[1]["owner"]:
            raise ValueError("碎片模式双表需要同一来源")
        if kind == "motif_groups" and (len(inputs) != 3 or not is_linear(inputs[2])):
            raise ValueError("碎片模式分组需要对应的线性矩阵")
        meta = _metadata(inventory["plan"]) if kind == "motif_groups" else None
        frame, sources, notes = motif_panels.make_view(kind, paths, None, config, metadata=meta)
    elif kind == "candidate_abundance":
        frame, sources, notes = _candidate(inputs, paths, _metadata(inventory["plan"]), config, facts)
    elif kind == "eic":
        path, frame = publication.table(paths, "eic_points.csv",
                                        ("feature_id", "sample_id", "rt_seconds", "summed_intensity"))
        publication.numeric(frame, ("rt_seconds", "summed_intensity"), nonnegative=True)
        publication.unique(frame, ("feature_id", "sample_id", "rt_seconds"))
        ids = selected_ids(config, frame.feature_id, config["top_n"])
        frame = frame[frame.feature_id.isin(ids)].copy()
        frame = frame.sort_values("feature_id", key=lambda s: s.map({v:i for i,v in enumerate(ids)}))
        return frame, ["只展示实测 EIC，不据此确认结构。"]
    elif kind == "msms":
        if path.suffix.lower() != ".mgf" or path.stat().st_size > 128 * 1024**2:
            raise ValueError("需要已登记且不超过 128 MiB 的实验谱")
        peaks = candidates.spectra(path, None, requested=config.get("feature_ids"), limit=config["top_n"])
        ids = selected_ids(config, peaks, config["top_n"])
        if any(not peaks[fid] for fid in ids):
            raise ValueError("所选实验谱重复、损坏或没有可用峰，不能合并")
        frame = pd.DataFrame([(fid, mz, y) for fid in ids for mz, y in peaks[fid]],
                             columns=["feature_id", "mz", "intensity"])
        return frame, ["仅展示已登记的实测碎片谱，不据此确认结构。"]
    elif kind == "annotation_evidence":
        frame = read_frame(path).replace(r"^\s*$", np.nan, regex=True)
        key = column(frame, "feature_id", "feature")
        if not key or frame[key].isna().any():
            raise ValueError("缺少特征编号")
        evidence = column(frame, "identification_level", "confidence_level", "msi_level", "evidence_level")
        name = column(frame, "compound_name", "annotation")
        if key is None or (evidence is None and name is None):
            raise ValueError("注释表未记录可按特征计数的注释证据")
        library = column(frame, "library_source")
        recorded = frame[library].notna() if library is not None else pd.Series(False, index=frame.index)
        labels = (
            np.where(
                frame[name].isna(),
                "Unannotated",
                np.where(recorded, "Library candidate", "Annotation method unrecorded"),
            )
            if name
            else None
        )
        frame = frame.assign(
            feature_id=frame[key].astype(str),
            evidence=frame[evidence].fillna("Unrecorded").astype(str) if evidence else labels,
        )
        conflicts = frame.groupby("feature_id").evidence.nunique()
        frame.loc[frame.feature_id.isin(conflicts[conflicts > 1].index), "evidence"] = "Conflicting records"
        frame = frame[["feature_id", "evidence"]].drop_duplicates("feature_id")
        return frame, ["按唯一特征统计表中记录的等级。谱库候选不等同于结构确证。"]
    else:
        raise ValueError("未登记的证据图型")
    if set(sources) != set(paths):
        raise ValueError("图件实际使用的证据与所选输入不一致，请核对配套表")
    return frame, notes


def _draw_panels(fig, kind, frame, config):
    ids = list(dict.fromkeys(frame.feature_id.astype(str))) if kind in {"candidate_abundance", "eic", "msms"} else []
    if ids:
        config["feature_ids"] = ids
    count = len(ids) or 1
    fig.set_size_inches(7.2, max(3.4, 2.6 * int(np.ceil(count / 2))))
    if kind == "candidate_abundance":
        cols = 3 if count >= 5 else min(count, 2)
        fig.set_size_inches(max(5, 4.1 * cols), 2.95 * int(np.ceil(count / cols)) + .36)
        axes = fig.subplots(int(np.ceil(count / cols)), cols, squeeze=False).ravel()
        if not config["palette"]:
            colors = ["#32788A", "#CC7554", "#519A76", "#7468A2", "#B08B3A", "#4474AB"]
            config["palette"] = {g: colors[i % len(colors)] for i, g in enumerate(frame.group.unique())}
        for i, ax in enumerate(axes):
            if i >= count:
                ax.set_visible(False)
            else:
                ax.tick_params(labelsize=config["font_size"])
                candidates.draw_panel(ax, frame[frame.feature_id == ids[i]], config, i)
        fig.supylabel("Feature intensity (a.u.)", fontsize=10)
        fig.tight_layout(rect=(.014, .02, 1, .98), h_pad=2, w_pad=1.5)
        return
    axes = fig.subplots(int(np.ceil(count / 2)), min(2, count), squeeze=False).ravel()
    for i, ax in enumerate(axes):
        if i >= count:
            ax.set_visible(False)
            continue
        ax.tick_params(labelsize=config["font_size"])
        if kind == "qc_rsd":
            ordered = np.sort(frame.qc_rsd_percent)
            ax.step(ordered, np.arange(1, len(ordered) + 1) / len(ordered), where="post", color=config["color"])
            ax.set(xlabel="QC RSD (%)", ylabel="Cumulative fraction of evaluable features", ylim=(0, 1.02))
        elif kind == "missingness":
            ax.bar(frame["sample"], frame.rate, color=config["color"])
            ax.tick_params(axis="x", rotation=60)
            ax.set(xlabel="Sample", ylabel="Missing fraction", ylim=(0, 1))
        elif kind == "drift":
            for role, rows in frame.groupby("role", sort=True):
                ax.plot(rows.order, rows.intensity, marker="o", label=role)
            ax.set(xlabel="Recorded injection order", ylabel="Summed feature intensity")
            ax.legend()
        elif kind == "annotation_evidence":
            counts = frame.evidence.value_counts().sort_values()
            # Keep zero baseline; a documented symlog scale reveals small categories without hiding counts.
            colors = ["#AFBBC5" if label in {"Unannotated", "Unrecorded"} else config["color"] for label in counts.index]
            bars = ax.barh(counts.index, counts.values, color=colors, height=.52, alpha=.90)
            ax.bar_label(bars, labels=[f"{value:,} ({value / counts.sum():.1%})" for value in counts.values],
                         padding=4, fontsize=9)
            if len(counts) > 1 and counts.max() > 10 * max(1, counts.min()):
                ax.set_xscale("symlog", linthresh=10)
                ax.set_xlabel("Unique features (symlog: linear 0–10, logarithmic above 10)")
            else:
                ax.set_xlabel("Unique feature count")
            ax.margins(x=.38)
            ax.spines[["top", "right"]].set_visible(False)
        else:
            identity = ids[i]
            rows = frame[frame.feature_id.astype(str) == identity]
            ax.set_title(identity, fontsize=config["title_size"])
            if "display_name" in rows and rows.display_name.notna().any():
                title = str(rows.display_name.dropna().iloc[0])
                ax.set_title(f"{title}\n{identity}", fontsize=config["title_size"])
            if kind == "eic":
                for sample, trace in rows.groupby("sample_id", sort=True):
                    trace = trace.sort_values("rt_seconds")
                    ax.plot(trace.rt_seconds, trace.summed_intensity, label=str(sample))
                ax.set(xlabel="Retention time (s)", ylabel="Extracted ion intensity")
                ax.legend(fontsize=7)
            else:
                ax.vlines(rows.mz, 0, rows.intensity, color=config["color"], linewidth=1)
                ax.set(xlabel="Fragment m/z", ylabel="Measured intensity")


def render(job, inputs, inventory, facts, path, attempt):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from agent_c.plotting.journal_export import export_matplotlib_figure

    kind = job["kind"]
    if kind == "hca_dendrogram":
        from agent_c.sample_relationships import render as render_hca
        return render_hca(inputs, inventory, facts, path, job)
    config = dict(font_size=9, title_size=12, palette={}, color="#4275B5", top_n=6,
                  title=job["title"], candidate_goal=job.get("request") or job.get("purpose", ""))
    for key in OPTIONS:
        if key in job:
            config[key] = job[key]
    if type(config["top_n"]) is not int or not 1 <= config["top_n"] <= 50:
        raise ValueError("top_n 需要 1 至 50 的展示数量")
    for key in ("intensity_scale", "rt_unit"):
        config[key] = inputs[0].get(key)
    inputs = [item if item.get("sha256") else dict(item, sha256=table_sha256(Path(item["path"]))) for item in inputs]
    frame, notes = make_view(kind, inputs, inventory, facts, config)
    if frame.empty and not frame.attrs.get("comparisons"):
        from agent_c.evidence_figures import NoFigureData
        raise NoFigureData("已登记的结果没有可展示的记录")
    fig = Figure(figsize=(8, 5))
    FigureCanvasAgg(fig)
    if kind in identification.SOURCES:
        identification.draw(fig, kind, frame, config)
    elif kind in motif_panels.KINDS:
        motif_panels.draw(fig, kind, frame, config)
    elif kind in publication.SOURCE_FILES or kind in {"feature_missingness", "correlation"}:
        publication.draw(fig, kind, frame, config)
    else:
        _draw_panels(fig, kind, frame, config)
    if kind not in {"correlation", "candidate_abundance", "family_similarity"}:
        fig.suptitle(config["title"], fontsize=config["title_size"])
    if kind not in {"correlation", "family_similarity"}:
        fig.set_size_inches(fig.get_size_inches() * (1 + .1 * (attempt - 1)))
        if kind not in motif_panels.KINDS and kind != "candidate_abundance":
            fig.tight_layout(rect=(0, 0, 1, .95))
    export_matplotlib_figure(fig, path, copy_svg=True)
    frame.to_csv(path.with_suffix(".csv"), index=False)
    transform = dict(rows=len(frame), notes=notes, sources=[{
        key: item[key] for key in ("id", "owner", "sha256", "namespace", "pre_imputation",
                                   "intensity_scale", "transform_history", "contrast_id") if key in item
    } for item in inputs])
    for key in ("comparisons", "samples", "correlation_summary"):
        if key in frame.attrs:
            transform[key] = frame.attrs[key]
    if kind in {"eic", "msms", "candidate_abundance"}:
        transform["feature_ids"] = config["feature_ids"]
    return kind, transform
