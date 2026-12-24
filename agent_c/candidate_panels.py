"""Evidence-aware selection within a single producer's candidate set."""

import re

import numpy as np
import pandas as pd

from src.table_contracts import sample_name
from .identification_evidence import choose_table, read_frame, selected_ids
from .library_review import guidance, library_rows, panel_annotations, review
from .scientific_plot_data import _find_col as column


def indexed(path):
    df = read_frame(path)
    key = column(df, "feature_id", "feature", "featureID", "id", "name")
    if not key or df[key].isna().any() or df[key].astype(str).str.strip().eq("").any():
        raise ValueError("候选表缺少特征编号")
    df.index = df[key].astype(str)
    if df.index.has_duplicates:
        raise ValueError("统计表中候选特征编号重复，无法唯一绑定")
    return df


def field(df, *keys, numeric=False):
    key = column(df, *keys)
    s = df[key] if key else pd.Series(index=df.index, dtype=object)
    if numeric:
        return pd.to_numeric(s, errors="coerce").replace([np.inf, -np.inf], np.nan)
    return s.fillna("").astype(str).str.strip()


def _quality_matrix(paths, meta):
    path = choose_table(paths, ("feature_table_filtered_preimputation.csv", "feature_table.csv"))
    if path is None:
        raise ValueError("缺少填补前峰表")
    return bind_matrix(path, meta)


def bind_matrix(path, meta):
    """Match one producer's feature matrix to the supplied sample sheet."""
    frame = read_frame(path)
    key = column(frame, "feature_id", "Feature", "featureID", "compound", "id")
    if not key or frame[key].isna().any() or frame[key].astype(str).str.strip().eq("").any():
        raise ValueError("丰度表缺少特征编号")
    samples = {}
    names = {sample_name(n).casefold() for n in meta["_sample"]}
    if len(names) != len(meta):
        raise ValueError("丰度表的样本名无法唯一匹配")
    for c in frame:
        name = sample_name(c.removeprefix("feature_table_")).casefold()
        if name not in names:
            continue
        if name in samples:
            raise ValueError("丰度表样本列重复")
        samples[name] = c
    bound = []
    for _, row in meta.iterrows():
        name = sample_name(row["_sample"]).casefold()
        if name in samples:
            bound.append((row, samples[name]))
    return frame, key, bound, path


def quality(paths, meta, table, mat, biological, sources, notes):
    for key in ["qc_rsd", "blank_ratio", "missing_fraction"]:
        table[key] = np.nan
    try:
        frame, key, samples, raw = _quality_matrix(paths, meta)
    except (OSError, ValueError) as exc:
        notes.append(f"未核实 QC、空白与缺失比例。{exc}")
        return
    frame.index = frame[key].astype(str)
    if frame.index.has_duplicates:
        notes.append("质控表特征编号重复，未关联。")
        return
    rawdata = frame.reindex(table.index)
    for key in ["mz", "rt_med"]:
        if key in mat and key in rawdata:
            a = field(mat, key, numeric=True)
            b = field(rawdata, key, numeric=True)
            if (a.notna() & b.notna() & ~np.isclose(a, b)).any():
                notes.append("质控表与模型的峰身份不符，未借用。")
                return
    names = {r["_sample"] for r, _ in biological}

    def block(role):
        cols = [col for r, col in samples if r["_role"] == role and (role != "sample" or r["_sample"] in names)]
        values = rawdata[cols].apply(pd.to_numeric, errors="raise")
        if np.isinf(values.to_numpy(dtype=float)).any() or (values < 0).any().any():
            raise ValueError("候选质控表含无穷值或负强度")
        return values

    bio, qc, blank = block("sample"), block("qc"), block("blank")
    if bio.shape[1] != len(names):
        notes.append("质控表与本次比较的样本不一致，未关联。")
        return
    sources.append(raw)
    present = table.index.isin(frame.index)
    table.loc[present, "missing_fraction"] = bio.isna().mean(axis=1)
    if qc.shape[1] >= 2:
        avg = qc.mean(axis=1)
        table["qc_rsd"] = (100 * qc.std(axis=1) / avg.where(avg > 0)).where(qc.count(axis=1) >= 2)
    # A filtered matrix often has no blank columns. Compare intensities only
    # within its own recorded preprocessing input, never across transforms.
    if not blank.shape[1] and raw.name == "feature_table_filtered_preimputation.csv":
        original = raw.parent / "preprocessing_input" / "feature_table.csv"
        if original in paths and (meta["_role"] == "blank").any():
            try:
                source, fid, samples, _ = _quality_matrix([original], meta)
            except (OSError, ValueError):
                notes.append("原始空白表无法唯一匹配，不计算背景。")
                return
            source.index = source[fid].astype(str)
            if source.index.has_duplicates or not {"mz", "rt_med"}.issubset(source.columns):
                notes.append("原始空白表缺少唯一的峰身份，未计算背景。")
                return
            rawdata = source.reindex(table.index)
            aligned = np.ones(len(table), dtype=bool)
            for name in ("mz", "rt_med"):
                aligned &= np.isclose(table[name], field(rawdata, name, numeric=True))
            bio, blank = block("sample"), block("blank")
            if bio.shape[1] != len(names) or not blank.shape[1]:
                notes.append("原始空白表的样本不完整，未计算背景。")
                return
            sources.append(original)
            blank.loc[~aligned, :] = np.nan
            notes.append("空白比值取自同一预处理输入表，以特征编号、m/z 和保留时间核对。未检出不补零。")
    if blank.shape[1]:
        table["blank_detected"] = blank.notna().sum(axis=1)
        table["blank_total"] = blank.shape[1]
        avg = bio.mean(axis=1)
        table["blank_ratio"] = blank.mean(axis=1) / avg.where(avg > 0)


def select(paths, meta, config, frame, key, biological, ids, selected_path, sources, notes, limit):
    pinned = bool(config.get("feature_ids"))
    if pinned:
        ids = selected_ids(config, ids, limit)
    elif config.get("preserve_top"):
        ids = ids[:limit]
        pinned = True
    keys = frame[key].astype("string")
    if keys.isna().any() or keys.str.strip().eq("").any() or keys.duplicated().any():
        raise ValueError("丰度表缺少唯一特征编号")
    if not len(ids) or len(set(ids)) != len(ids) or not set(ids).issubset(keys):
        raise ValueError("候选特征缺失或重复，无法绑定丰度")
    mat = frame.set_index(keys).loc[ids]
    x = mat[[c for _, c in biological]].apply(pd.to_numeric, errors="raise")
    if np.isinf(x.to_numpy(dtype=float, na_value=np.nan)).any() or x.isna().all(axis=1).any():
        raise ValueError("候选丰度含无穷值或整行缺失")
    groups = [r["_group"] for r, _ in biological]
    med = x.T.groupby(groups, sort=False).median().T
    stats = indexed(selected_path)
    if not set(ids).issubset(stats.index):
        raise ValueError("候选特征不在当前统计表中")
    stats = stats.reindex(ids)
    table = pd.DataFrame(index=ids)
    table["vip"] = field(stats, "vip", numeric=True)
    if not field(stats, "padj", "pvalue", "fdr", numeric=True).notna().any():
        fallback = selected_path.parent / "differential_feature_table.csv"
        if fallback in paths and fallback != selected_path:
            stats = indexed(fallback).reindex(ids)
            sources.append(fallback)
    for name, keys in {"padj": ["padj", "fdr", "qvalue"], "pvalue": ["pvalue"], "log2fc": ["log2fc"]}.items():
        table[name] = field(stats, *keys, numeric=True)
    for name in ("padj", "pvalue"):
        table[name] = table[name].where(table[name].between(0, 1))
    for name in ("mz", "rt_med"):
        table[name] = field(mat, name, numeric=True).fillna(field(stats, name, numeric=True))
    table["evidence"] = "Unannotated feature"
    table["display_name"] = ""
    table["compound_id"] = ""
    table["library"] = ""
    table["candidate_count"] = pd.NA
    table["cosine"] = np.nan
    table["library_ppm"] = np.nan
    table["library_review"] = "not assessed"
    try:
        annpath = choose_table(paths, (
            "differential_feature_table_library_match_clean&add.csv",
            "differential_feature_table_library_match.csv",
            "library_matches_all.csv", "feature_annotations.csv",
        ))
        if annpath is not None:
            rows = library_rows(read_frame(annpath))
            rows = rows.loc[rows.feature_id.isin(ids)]
            ann = panel_annotations(rows, notes).reindex(ids)
            # GNPS summary tables include unmatched features and only one top hit.
            if annpath.name == "library_matches_all.csv":
                table["candidate_count"] = rows.feature_id.value_counts().reindex(ids, fill_value=0)
        else:
            notes.append("没有可用的候选注释表，仅展示特征。")
    except (OSError, ValueError) as exc:
        annpath = None
        notes.append(f"注释来源无法核实，仅展示特征。{exc}")
    if annpath is not None:
        sources.append(annpath)
        names = field(ann, "compound_name", "annotation", "metabolite_name")
        valid = ~names.str.fullmatch(r"(?i)(?:|na|none|unknown.*|unannotated.*|unidentified.*|-)")
        for name in ("mz", "rt_med"):
            v = field(ann, name, numeric=True)
            valid &= v.isna() | table[name].isna() | np.isclose(table[name], v)
        level = field(ann, "identification_level", "confidence_level", "msi_level", "evidence_level")
        valid &= ~level.str.fullmatch(r"(?i)(?:unknown|unannotated|unidentified|(?:MSI )?(?:level )?4)")
        library = valid & field(ann, "library_source").ne("")
        if library.any():
            notes.append(guidance(config))
        mode_keys = ("polarity", "ion_mode", "ionmode", "query_ionmode")
        observed = field(mat, *mode_keys)
        observed = observed.where(observed.ne(""), field(stats, *mode_keys))
        for fid in valid.index[library]:
            ppm, reason = review(ann.loc[fid], table.at[fid, "mz"], observed_mode=observed.at[fid])
            table.at[fid, "library_ppm"] = ppm
            table.at[fid, "library_review"] = reason
            if reason in {"polarity mismatch", "invalid cosine"}:
                valid.at[fid] = False
        flagged = table.loc[~table.library_review.isin(["not assessed", "recorded"])]
        if not flagged.empty:
            notes.append(
                f"{len(flagged)} 条候选待复核。离子模式冲突或分数无效时仅展示特征，质量未核实时名称仅供参考。"
                + "；".join(f"{i} {r.library_review}" for i, r in flagged.head(10).iterrows())
            )
        table.loc[valid, "display_name"] = names
        if column(ann, "identification_level", "confidence_level", "msi_level", "evidence_level") == "msi_level":
            level = level.replace(r"^([1-4])(?:\.0)?$", r"MSI \1", regex=True)
        table.loc[valid, "evidence"] = level.replace("", "Annotation candidate")
        table.loc[valid, "compound_id"] = field(ann, "kegg_id")
        table.loc[valid, "library"] = field(ann, "library_source")
        table.loc[valid, "cosine"] = field(ann, "cosine_score", numeric=True)
    quality(paths, meta, table, mat, biological, sources, notes)
    table["qualified_annotation"] = (
        table.display_name.ne("")
        & table.library_review.ne("unverified mass")
        & (
            table.evidence.str.fullmatch(r"(?i)(?:MSI[ -]?)?(?:level[ -]?)?[12](?:\.0)?")
            | (table.library.ne("") & table.cosine.between(0, 1))
        )
    )
    table["quality_flag"] = (table.qc_rsd > 30) | (table.blank_ratio >= 0.2) | (table.missing_fraction > 0.2)
    table["peak_group"] = med.idxmax(axis=1)
    table["trough_group"] = med.idxmin(axis=1)
    table["median_ratio"] = med.max(axis=1) / med.min(axis=1).where(med.min(axis=1) > 0)
    table["min_n"] = x.T.groupby(groups).count().min(axis=0)
    table["complete_groups"] = med.notna().all(axis=1)
    if not pinned:
        ok = table.complete_groups & ~table.quality_flag & x.std(axis=1).gt(0)
        if table.vip.notna().any():
            ok &= table.vip > float(config.get("candidate_vip_min", 1))
        if table.padj.notna().any():
            ok &= table.padj < float(config.get("candidate_padj_max", 0.05))
        if "significant" in stats:
            ok &= field(stats, "significant").str.lower().isin(["true", "1", "yes"])
        table = table.loc[ok].copy()
        if table.empty:
            raise ValueError("没有通过候选展示条件的特征，请复核已保存的统计、质控及样本分组。")
    else:
        notes.append("沿用指定或已保存的特征顺序，未重新筛选。")
    return table, x.loc[table.index], med.loc[table.index]


def rank(table, x, med, config, limit, notes):
    goal = str(config.get("candidate_goal", ""))
    preferred = table.display_name.map(lambda s: len(s) >= 3 and s.casefold() in goal.casefold())
    preferred |= table.compound_id.map(lambda s: bool(s) and s in goal)
    for g in med:
        if re.search(r"(?<![a-zA-Z0-9_-])" + re.escape(str(g)) + r"(?![a-zA-Z0-9_-])", goal, re.I):
            preferred |= table.peak_group.eq(g) | table.trough_group.eq(g)
    for pid in re.findall(r"(?:map|ko|[a-z]{3})[0-9]{5}", goal):
        preferred |= table.pathways.str.contains(pid, regex=False)
    if re.search("通路|pathway|kegg", goal, re.I) and not re.search(r"[a-z]{2,3}[0-9]{5}", goal):
        preferred |= table.pathways.ne("")
    if re.search(r"MS/MS|二级谱|碎片", goal, re.I):
        preferred |= table.spectrum_review.eq("linked")
    direction = config.get("ordered_groups")
    if direction:
        if (
            not isinstance(direction, list)
            or len(direction) != len(med.columns)
            or set(map(str, direction)) != set(med.columns)
        ):
            raise ValueError("趋势展示需提供与当前样本组一致且无重复的明确顺序")
        delta = med[list(map(str, direction))].diff(axis=1).iloc[:, 1:]
        preferred |= delta.gt(0).all(axis=1) | delta.lt(0).all(axis=1)
        notes.append("按指定组序参考中位数单调变化，不代表趋势检验显著。")
    table["goal_match"] = preferred
    if config.get("feature_ids") or config.get("preserve_top"):
        return table
    # Relative priorities within this comparison, not probabilities or tests.
    score = (
        30 * table.qualified_annotation.astype(float)
        + 12 * table.spectrum_review.eq("linked").astype(float)
        + 8 * table.qc_checked.astype(float)
        + 15 * table.vip.rank(pct=True).fillna(0)
        + 15 * table.padj.rank(pct=True, ascending=False).fillna(0)
        + 15 * table.median_ratio.rank(pct=True).fillna(0)
        + 5 * table.pathways.ne("").astype(float)
    )
    table["selection_score"] = score
    table["diversity_bonus"] = 0
    keep = []
    remaining = sorted(table.index)
    seen = set()
    groups_seen = set()
    while remaining and len(keep) < limit:
        pool = table.loc[remaining]
        pairs = list(zip(pool.peak_group, pool.trough_group))
        bonus = pd.Series(
            [12 * int(pair not in seen) + 6 * len(set(pair) - groups_seen) if seen else 0 for pair in pairs],
            index=remaining,
        )
        best = (pool.goal_match.astype(int) * 150 + pool.selection_score + bonus).idxmax()
        table.at[best, "diversity_bonus"] = bonus[best]
        groups_seen.update([table.peak_group[best], table.trough_group[best]])
        keep.append(best)
        seen.add((table.peak_group[best], table.trough_group[best]))
        remaining.remove(best)
        if not remaining:
            break
        drop = set()
        if x.shape[1] >= 6:
            other = x.loc[remaining]
            r = other.corrwith(x.loc[best], axis=1)
            enough = (other.notna() & x.loc[best].notna()).sum(axis=1) >= 6
            drop.update(r.index[(r >= 0.95) & enough])
        for col in ["display_name", "compound_id"]:
            value = table.at[best, col]
            if value:
                drop.update(table.index[table[col] == value])
        remaining = [i for i in remaining if i not in drop]
    notes.append(
        f"从 {len(table)} 个符合条件的候选中展示 {len(keep)} 个。优先目标匹配、注释证据及不同丰度模式，"
        "展示分最高100分，注释30、谱图12、QC记录8、VIP和校正概率及组间中位数比分位各15、通路5。新方向加12，每个新极值组加6。不是鉴定概率。"
        "同名或同 KEGG 编号仅取代表，共同观测至少 6 个时减少 Pearson r≥0.95 的同向重复展示，不据此认定同一化合物。"
    )
    return table.loc[keep]


def candidate_view(paths, meta, config, frame, key, samples, ids, selected_path, sources, notes, limit):
    biological = [(r, c) for r, c in samples if r["_role"] == "sample"]
    if not biological:
        raise ValueError("缺少生物样本")
    sources.append(selected_path)
    table, x, med = select(paths, meta, config, frame, key, biological, ids, selected_path, sources, notes, limit)
    if med.shape[1] < 2:
        raise ValueError("只有一个实验组，无法比较候选特征的组间丰度。")
    scope = config.get("candidate_scope")
    if scope and not config.get("feature_ids") and not config.get("preserve_top"):
        named = table.display_name.ne("")
        if scope == "unknown":
            table = table.loc[~named & (table.vip.ge(1) | table.padj.lt(0.05))].copy()
        elif scope == "auto" and named.any():
            verified = named & table.library_review.ne("unverified mass")
            if verified.any():
                table = table.loc[verified].copy()
            else:
                table = table.loc[table.vip.ge(1) | table.padj.lt(0.05)].copy()
        elif scope == "auto":
            table = table.loc[table.vip.ge(1) | table.padj.lt(0.05)].copy()
        if table.empty:
            raise ValueError("没有符合当前证据要求的候选物。请检查名称、VIP 或校正概率。")
        x, med = x.loc[table.index], med.loc[table.index]
    links(table, paths, sources, notes)
    table["named"] = table.display_name.ne("")
    table["qc_checked"] = table.qc_rsd.notna()
    table = rank(table, x, med, config, limit, notes)
    if not config.get("feature_ids") and not config.get("preserve_top"):
        notes.append(
            f"有对应记录时要求 VIP > {config.get('candidate_vip_min', 1)}、"
            f"校正概率 < {config.get('candidate_padj_max', 0.05)}，"
            "排除 QC RSD >30%、空白均值/样本均值≥20% 或缺失率>20% 的项。"
        )
    notes.append(
        f"展示项中 {int(table.named.sum())} 项有名称记录，{int(table.pathways.ne('').sum())} 项可关联通路，"
        f"{int(table.fragments.gt(0).sum())} 项有关联实测谱。谱图单列复核，丰度图不展示微型谱。"
        "谱库候选、通路成员和实测谱均不能单独确证结构或通路活性。"
    )
    for fid, status in table.spectrum_review.items():
        if status not in {"no linked spectrum", "linked"}:
            notes.append(f"{fid} 谱图待核查（{status}），不作结构鉴定依据。")
    missing = [
        label
        for col, label in [
            ("qc_rsd", "QC"),
            ("blank_ratio", "空白"),
            ("missing_fraction", "缺失率"),
            ("padj", "校正概率"),
        ]
        if table[col].isna().any()
    ]
    if missing:
        notes.append("部分或全部候选缺少" + "、".join(missing) + "记录，未视为已验证。")
    main = bool(
        (
            table.qualified_annotation
            & table.padj.lt(0.05)
            & ~table.quality_flag
            & table.complete_groups
            & table.min_n.ge(3)
            & table.qc_rsd.notna()
            & table.missing_fraction.notna()
            & table.blank_ratio.notna()
        ).all()
    )
    repeated = False
    for k in meta:
        if str(k).casefold() in {
            "subject",
            "subjectid",
            "subject_id",
            "pairid",
            "pair_id",
            "patient_id",
            "individual_id",
        }:
            repeated |= bool(meta.loc[meta["_role"] == "sample", k].dropna().duplicated().any())
    if repeated or re.search(
        r"(?<!非)(?<!不)配对|重复测量|纵向|\bpaired\b|longitudinal|repeated.measures",
        str(config.get("candidate_goal", "")),
        re.I,
    ):
        main = False
        table["padj"] = np.nan
        table["pvalue"] = np.nan
        notes.append("存在配对或重复测量线索。此处只展示分布，不展示未核实设计的组间检验，请优先查看配对或纵向分析。")
    if not main:
        notes.append("建议作探索性补充图。正文使用前请核实注释、QC 与空白、校正概率及独立重复。")
    n = int(table.min_n.min())
    style = config.get("abundance_style") or ("points" if n < 5 else "box" if n < 10 else "violin")
    notes.append(
        {
            "points": "各观测点及中位数短线。",
            "box": "箱线图叠加观测点。",
            "violin": "小提琴叠加观测点与中位数，常量或不足两个观测时仅显示点和中位数。",
        }.get(style, "")
    )
    notes.append("引用原表统计量，未新增检验。多组概率不代表两两差异。倍数为最大与最小组中位数之比。")
    if style not in {"points", "box", "violin"}:
        raise ValueError("候选展示支持 points、box 或 violin")
    table["test_scope"] = "overall" if med.shape[1] > 2 else "two groups"
    table["ratio_scope"] = "descriptive group medians"
    table["plot_style"] = style
    table["selection_reason"] = [
        ("匹配目标；" if r.goal_match else "")
        + ("有注释支持" if r.qualified_annotation else "有名称记录" if r.named else "统计候选")
        + (f"；展示分 {r.selection_score:.1f}，多样性加分 {r.diversity_bonus}" if hasattr(r, "selection_score") else "")
        + f"；中位数最高 {r.peak_group}、最低 {r.trough_group}"
        for r in table.itertuples()
    ]
    table["paper_role"] = "main" if main else "supplement"
    if table.quality_flag.any():
        notes.append("指定集合中有未达到质量条件的特征，已保留以供复核。")
    if table.qualified_annotation.any():
        notes.append("已登记等级 1/2 或有谱库来源及有效匹配分数的候选优先展示，不提升鉴定等级。")
    notes.append("；".join(f"{fid} {r.display_name or '未注释'}（{r.evidence}）" for fid, r in table.iterrows()))
    view = x.loc[table.index].rename_axis("feature_id").stack().dropna().rename("intensity").reset_index()
    view.columns = ["feature_id", "sample", "intensity"]
    view["group"] = view["sample"].map({c: r["_group"] for r, c in biological})
    view = view.join(table, on="feature_id")
    view["saved_probability"] = view.padj.fillna(view.pvalue)
    view["probability_kind"] = np.where(view.padj.notna(), "padj", "pvalue")
    if med.shape[1] == 2 and view.saved_probability.notna().any():
        notes.append("双组星号依据所列原表概率，* <0.05、** <0.01、*** <0.001。")
    return view, list(dict.fromkeys(sources)), notes


def spectral_id(headers):
    return headers.get("FEATURE_ID") or headers.get("TITLE") or headers.get("SCANS")


def spectra(path, table, *, requested=None, limit=None):
    # Only a unique spectrum with an exact feature key is eligible.
    found = {}
    active = False

    def wanted(fid):
        if table is not None:
            return fid in table.index
        if not fid:
            raise ValueError("实验谱未记录特征编号")
        if requested is not None:
            return fid in requested
        return fid in found or len(found) < limit

    def malformed():
        fid = spectral_id(headers)
        if wanted(fid):
            found[fid] = []
            if table is None:
                raise ValueError(f"实验谱 {fid} 数据不完整")
            table.at[fid, "spectrum_review"] = "malformed spectrum"

    with path.open(encoding="utf-8-sig") as stream:
        for raw in stream:
            line = raw.strip()
            if line == "BEGIN IONS":
                if active:
                    malformed()
                headers, peaks, active, broken = {}, [], True, False
            elif active and line == "END IONS":
                active = False
                if broken:
                    malformed()
                    continue
                fid = spectral_id(headers)
                if not wanted(fid):
                    continue
                duplicate = fid in found
                if table is None:
                    found[fid] = [] if duplicate else peaks
                    continue
                table.at[fid, "spectrum_review"] = "duplicate spectrum" if duplicate else "no usable peaks"
                found[fid] = []
                if duplicate or not peaks:
                    continue
                precursor = headers.get("PEPMASS", "").split()
                mass = pd.to_numeric(precursor[0] if precursor else None, errors="coerce")
                expected = table.at[fid, "mz"]
                if (
                    not np.isfinite(expected)
                    or not np.isfinite(mass)
                    or mass <= 0
                    or abs(expected - mass) > max(0.001, expected * 1e-5)
                ):
                    table.at[fid, "spectrum_review"] = "precursor missing or mismatch"
                    continue
                # Advisory flags only. Charge, isolation width and co-isolation are not inferred.
                tol = max(0.005, mass * 1e-5)
                clean = [(m, v) for m, v in peaks if abs(m - mass) > tol]
                table.at[fid, "precursor_residuals"] = len(peaks) - len(clean)
                if not clean:
                    table.at[fid, "spectrum_review"] = "precursor only"
                    continue
                flags = []
                if len(clean) != len(peaks):
                    flags.append("precursor residual")
                if abs(max(clean, key=lambda p: p[1])[0] - mass) < 0.5:
                    flags.append("dominant peak near precursor")
                if len(clean) < 3:
                    flags.append("sparse spectrum")
                if any(m > mass + tol for m, v in clean) and headers.get("CHARGE", "") in {"1+", "1-", "+1", "-1"}:
                    flags.append("check peak above precursor")
                table.at[fid, "spectrum_review"] = " / ".join(flags) or "linked"
                found[fid] = clean
            elif active and "=" in line:
                key, value = line.split("=", 1)
                key = key.strip().upper()
                if key in {"FEATURE_ID", "TITLE", "SCANS", "PEPMASS"} and key in headers and headers[key] != value.strip():
                    broken = True
                else:
                    headers[key] = value.strip()
            elif active and line and not line.startswith(("#", ";", "!")):
                try:
                    mz, intensity = map(float, line.split()[:2])
                except ValueError:
                    broken = True
                    continue
                if not np.isfinite([mz, intensity]).all() or mz <= 0 or intensity < 0:
                    broken = True
                elif intensity > 0:
                    peaks.append((mz, intensity))
    if active:
        malformed()
    return found


def links(table, paths, sources, notes):
    table["pathways"] = ""
    table["fragments"] = 0
    table["base_peak_mz"] = np.nan
    table["spectrum_peaks"] = ""
    table["spectrum_review"] = "no linked spectrum"
    table["precursor_residuals"] = 0
    from .pathway_evidence import KEGG_TABLES

    for names in (KEGG_TABLES, ("differential_spectra.mgf",)):
        name = names[0]
        try:
            path = choose_table(paths, names)
            if not path:
                notes.append(f"未提供 {name}，未关联该项。")
                continue
            name = path.name
            if path.stat().st_size > 128 * 1024**2:
                notes.append(f"{name} 超过 128 MiB，未关联该项。")
                continue
            if name.endswith(".mgf"):
                data = spectra(path, table)
                for fid, peaks in data.items():
                    if not peaks:
                        continue
                    top = sorted(peaks, key=lambda p: -p[1])[:20]
                    table.at[fid, "fragments"] = len(peaks)
                    table.at[fid, "base_peak_mz"] = top[0][0]
                    table.at[fid, "spectrum_peaks"] = "|".join(f"{m:.6f}:{v / top[0][1]:.5g}" for m, v in top)
            else:
                pathways = read_frame(path)
                if not {"ID", "geneID"}.issubset(pathways):
                    notes.append("通路表缺少 ID 或 geneID，未关联通路。")
                    continue
                lookup = {}
                for pid, genes in zip(pathways.ID, pathways.geneID):
                    if not re.fullmatch(r"[A-Za-z]{2,5}\d{5}", str(pid)):
                        continue
                    for cid in re.findall(r"\bC\d{5}\b", str(genes)):
                        lookup.setdefault(cid, set()).add(pid)
                table["pathways"] = table.compound_id.map(lambda cid: " / ".join(sorted(lookup.get(cid, []))))
            sources.append(path)
        except (ValueError, OSError):
            notes.append("无法唯一核实 " + name + "，不关联该项。")


def draw_panel(ax, rows, config, i):
    row = rows.iloc[0]
    fs = config["font_size"]
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.grid(False)
    ax.set_axisbelow(True)
    ax.tick_params(length=0, pad=4)
    ax.ticklabel_format(axis="y", style="sci", scilimits=(-2, 4), useOffset=False)
    ax.yaxis.get_offset_text().set_fontsize(7)
    order = list(dict.fromkeys(rows.group))
    if config.get("ordered_groups") and set(map(str, config["ordered_groups"])) == set(order):
        order = list(map(str, config["ordered_groups"]))
    for j, g in enumerate(order):
        vals = rows.loc[rows.group == g, "intensity"].sort_values().to_numpy()
        color = config["palette"].get(g, config["color"])
        if row.plot_style == "violin" and len(vals) > 1 and np.ptp(vals) > 0:
            for body in ax.violinplot(vals, positions=[j], widths=0.72, showextrema=False)["bodies"]:
                body.set_facecolor(color)
                body.set_alpha(0.22)
        elif row.plot_style == "box":
            ax.boxplot(
                [vals],
                positions=[j],
                widths=0.55,
                patch_artist=True,
                showfliers=False,
                boxprops=dict(facecolor=color, edgecolor=color, alpha=0.23),
                medianprops=dict(color="#334455"),
                whiskerprops=dict(color="#8698A3"),
                capprops=dict(color="#8698A3"),
            )
        offsets = np.linspace(-0.17, 0.17, len(vals)) if len(vals) > 1 else np.zeros(1)
        ax.scatter(
            j + np.random.default_rng(j).permutation(offsets),
            vals,
            s=32 if len(vals) < 5 else 17,
            edgecolors="white",
            linewidths=0.6,
            alpha=0.86,
            color=color,
            zorder=3,
        )
        ax.hlines(np.median(vals), j - 0.27, j + 0.27, color="#2C4150", lw=1.1, zorder=2)
    ax.set_xlim(-0.55, len(order) - 0.45)
    ax.set_xticks(range(len(order)), order, rotation=35 if max(map(len, order)) > 6 or len(order) > 5 else 0)
    lower, upper = rows.intensity.min(), rows.intensity.max()
    span = max(upper - lower, abs(upper) * 0.1, 1e-9)
    ax.set_ylim(lower - 0.12 * span, upper + 0.86 * span)
    identity = row.feature_id
    name = row.display_name
    if name:
        label = name if len(name) <= 31 else (row.compound_id or name[:28] + "…")
        label = f"{label} · {identity}"
    else:
        label = identity + (f" · m/z {row.mz:.4f}" if pd.notna(row.mz) else "")
    ax.set_title(
        chr(65 + i) + "   " + label,
        loc="left",
        fontsize=min(config["title_size"], 10),
        weight="bold",
        color="#1A384B",
        pad=14,
    )
    details = []
    if row.get("library_review") == "unverified mass":
        details.append("Mass unchecked")
    elif name:
        details.append("Candidate" if row.evidence == "Annotation candidate" else str(row.evidence)[:16])
    elif pd.notna(row.rt_med) and config.get("rt_unit") in ("s", "min"):
        rt = row.rt_med / 60 if config["rt_unit"] == "s" else row.rt_med
        details.append(f"RT {rt:.2f} min")
    if pd.notna(row.vip):
        details.append(f"VIP {row.vip:.3f}")
    if row.pathways:
        details.append(row.pathways.split(" / ")[0])
    second = []
    if "saved_probability" in rows:
        p = row.saved_probability
        if pd.notna(p):
            stars = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else "ns"
            if row.test_scope == "two groups":
                second.append(f"Two groups {stars} ({row.probability_kind}={p:.3g})")
            else:
                second.append(f"Overall {row.probability_kind}={p:.2g} (no pairwise test shown)")
    ratio = []
    if pd.notna(row.get("median_ratio")):
        if row.median_ratio > 1:
            ratio.append(f"Median ratio: {row.peak_group} / {row.trough_group} = {row.median_ratio:.3g}×")
        else:
            ratio.append("Equal medians")
    ax.text(
        0.5,
        0.975,
        "\n".join("  ·  ".join(parts) for parts in (details, second, ratio) if parts),
        ha="center",
        va="top",
        transform=ax.transAxes,
        fontsize=min(fs, 7),
        color="#3A5364",
        bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.5},
    )


def refresh_spec(spec, previous, reselect, paths, meta, objective, *, build_evidence_spec):
    """The calling evidence renderer supplies its builder and bound source list."""
    options = dict(spec.get("config") or {})
    old = (previous or {}).get("scientific_audit") or {}
    if reselect:
        for key in ("feature_ids", "preserve_top"):
            options.pop(key, None)
        options["candidate_goal"] = objective or options.get("candidate_goal", "")
        options.pop("abundance_style", None)
        options.setdefault("candidate_scope", "auto")
    elif not options.get("feature_ids"):
        saved = old.get("feature_ids") or (previous or {}).get("selected_ids") or spec.get("selected_ids")
        if not saved:
            raise ValueError("缺少上次展示的特征编号，不能在改图时自动重选")
        options["feature_ids"] = saved
    updated = build_evidence_spec("candidate_abundance", paths, meta, options)
    return {**spec, **updated, "title": updated["title"] if reselect else spec["title"]}
