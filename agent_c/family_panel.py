"""Color only individual spectral-family members supported by recorded annotations."""

import json
import re
from collections import Counter

import numpy as np
import pandas as pd

from .candidate_panels import spectral_id
from .identification_evidence import choose_table, read_frame
from .library_review import guidance, library_rows, panel_annotations, review
from .motif_panels import motif_tables, peaks

UNKNOWN = "Unassigned"
OTHER = "Other labels"
COLORS = ["#187c80", "#d27b40", "#5867af", "#b34c71", "#729541", "#9762a2"]


# Exact PubChem synonyms (CIDs 5280863, 9064, 65064, 442154, 2519).
# Display only. Preserve stereochemistry and the original library record in the CSV.
COMMON_NAMES = {
    "3,5,7-trihydroxy-2-(4-hydroxyphenyl)chromen-4-one": "Kaempferol",
    "(2R,3S)-2-(3,4-dihydroxyphenyl)-3,4-dihydro-2H-chromene-3,5,7-triol": "Catechin",
    "[(2R,3R)-5,7-dihydroxy-2-(3,4,5-trihydroxyphenyl)-3,4-dihydro-2H-chromen-3-yl] 3,4,5-trihydroxybenzoate": "EGCG",
    "(2R,3S)-2-(4-hydroxyphenyl)-3,4-dihydro-2H-chromene-3,5,7-triol": "Afzelechin",
    "1,3,7-trimethylpurine-2,6-dione": "Caffeine",
}


def clean(value):
    if pd.isna(value) or str(value).strip().casefold() in {
        "",
        "unknown",
        "none",
        "nan",
        "unannotated",
        "unclassified",
        "n/a",
        "no match",
        "unassigned",
        "-",
    }:
        return ""
    return str(value).strip()


OUTSIDE = "Outside query set"
MISS = "No reported hit"
UNRESOLVED = "Unresolved"


SUMMARY_TABLES = ("differential_feature_table_library_match_clean&add.csv",
                  "differential_feature_table_library_match.csv")
PROPAGATED = "Propagated class"


def _query_ids(path):
    ids = set()
    headers = None
    with path.open(encoding="utf-8-sig") as stream:
        for raw in stream:
            line = raw.strip()
            if line == "BEGIN IONS":
                if headers is not None:
                    raise ValueError("存在未结束的谱图")
                headers = {}
            elif line == "END IONS":
                fid = spectral_id(headers or {})
                if not fid or fid in ids:
                    raise ValueError("谱图编号缺失或重复")
                ids.add(fid)
                headers = None
            elif headers is not None and "=" in line:
                key, value = line.split("=", 1)
                key, value = key.strip().upper(), value.strip()
                if key in {"FEATURE_ID", "TITLE", "SCANS"}:
                    if key in headers and headers[key] != value:
                        raise ValueError("谱图编号冲突")
                    headers[key] = value
    if headers is not None or not ids:
        raise ValueError("谱图为空或不完整")
    return ids


def query_status(paths, members, sources, notes):
    """Use only the selected search's query file and full summary."""
    try:
        query = choose_table(paths, ("differential_spectra.mgf",))
        source = choose_table(paths, SUMMARY_TABLES)
        if not query or not source:
            return {}
        table = library_rows(read_frame(source))
        if not {"compound_name", "mz", "library_source", "cosine_score"} <= set(table):
            return {}
        ids = _query_ids(query)
        if not ids.intersection(members.index) or not ids.intersection(table.feature_id):
            return {}
        status = {}
        for fid, rows in table[table.feature_id.isin(members.index)].groupby("feature_id"):
            if len(rows) != 1:
                continue
            row = rows.iloc[0]
            mz = members.loc[fid].get("precursor_mz")
            if pd.isna(mz) or pd.isna(row.mz) or not np.isclose(float(row.mz), float(mz), rtol=1e-5, atol=0.0005):
                continue
            if any(clean(row.get(k)) for k in ("compound_name", "library_source", "cosine_score",
                                               "library_precursor_mz")):
                continue
            status[fid] = MISS if fid in ids else OUTSIDE
        if status:
            sources.extend(p for p in (query, source) if p not in sources)
            notes.append("仅对检索范围和特征身份可核对的成员区分未参与及没有报告命中。")
        return status
    except (ValueError, TypeError, OSError) as exc:
        notes.append(f"未核实检索范围，保留未确定状态。{exc}")
        return {}


def shared_patterns(view, members, paths, sources, notes):
    view["shared_motif"] = ""
    view["motif_support"] = 0
    view["fragment_mz"] = np.nan
    if not (view.assigned_count == 0).any() or not any(p.name == "spectra_motif_scores.csv" for p in paths):
        return
    try:
        a, motifs, pair = motif_tables(paths)
        if a.index.name != "feature_id":
            raise ValueError("无法对齐特征编号")
        found = {}
        for i in view.index[view.assigned_count == 0]:
            ids = members.index[members.molecular_family.astype(str) == view.at[i, "family"]]
            support = a.loc[a.index.intersection(ids)].ge(0.3).sum()
            for mid, n in support[support >= 2].sort_values(ascending=False, kind="stable").items():
                fr = peaks(motifs.at[mid, "top_fragments"])
                if fr:
                    found[i] = (mid, int(n), fr[0][0])
                    break
        for i, values in found.items():
            view.loc[i, ["shared_motif", "motif_support", "fragment_mz"]] = values
        if found:
            sources.extend(pair)
            notes.append(
                "Unlabelled families only: most supported motif with fragment evidence, ≥2 features with weight ≥0.30. Leading model fragment m/z is not a confirmed shared peak or structure."
            )
    except (KeyError, OSError, ValueError, TypeError):
        notes.append("MS2LDA tables could not be aligned. Shared patterns omitted.")


def annotate(view, nodes, paths, sources, notes, config=None):
    members = nodes[nodes.molecular_family.astype(str).isin(view.family)].copy()
    members.index = members.feature_id.astype(str)
    assigned, flagged, propagated = {}, {}, {}
    chosen_source = None
    field = None
    aliases_table = None
    names = ("enhanced_nodes.csv", "chemical_class_annotations.csv", "feature_annotations.csv",
             *SUMMARY_TABLES, "library_matches_all.csv", "library_match_cosine_result.csv")
    # Prefer a single, traceable classification level. Never combine unrelated searches.
    for name in (None, *names):
        if assigned and field != "compound_name" and name in SUMMARY_TABLES:
            break
        try:
            source = choose_table(paths, (name,)) if name else None
            if name and not source:
                continue
            table = library_rows(read_frame(source) if source else nodes)
        except (OSError, ValueError) as exc:
            notes.append(f"注释来源无法核实，未用于配色。{exc}")
            if name in SUMMARY_TABLES:
                break
            continue
        subset = table[table.feature_id.isin(members.index)]
        origin = next((k for k in ("classification_source", "chemical_classification_source") if k in table), None)
        level = next((k for k in ("chemical_class", "classyfire_class", "chemical_category")
                      if origin and k in subset and subset[k].map(clean).ne("").any()), None)
        if not level and {"compound_name", "library_source"} <= set(subset):
            level, origin = "compound_name", "library_source"
            subset = panel_annotations(subset, notes).reset_index()
        if not level:
            continue
        labels, pending, inferred = {}, {}, {}
        for fid, rows in subset.groupby("feature_id"):
            tags = set()
            member = members.loc[fid]
            expected = member.get("precursor_mz")
            for row in rows.to_dict("records"):
                tag, src = clean(row[level]), clean(row[origin]).casefold()
                if not tag or not src or src == "builtin_sample":
                    continue
                if any(str(row.get(k, "")).lower() in {"true", "yes", "1", "1.0"}
                       for k in ("classification_ambiguous", "classification_external_conflict")):
                    pending[fid] = "conflicting classifications"
                    break
                mz = row.get("mz", row.get("precursor_mz"))
                if pd.notna(expected) and pd.notna(mz):
                    try:
                        matches = np.isclose(float(mz), float(expected), rtol=1e-5, atol=0.0005)
                    except (TypeError, ValueError):
                        matches = False
                    if not matches:
                        pending[fid] = "feature mass mismatch"
                        break
                if level == "compound_name":
                    mode = next((member[k] for k in ("polarity", "ion_mode", "ionmode", "query_ionmode")
                                 if k in member and clean(member[k])), None)
                    _, reason = review(row, expected if pd.notna(expected) else mz, observed_mode=mode)
                    if reason in {"polarity mismatch", "invalid cosine"}:
                        pending[fid] = reason
                        break
                    if reason == "unverified mass":
                        notes.append(f"{fid} 缺少可核对的质量，候选名称仅供参考。")
                tags.add((tag, src == "propagated" and level != "compound_name"))
            if len(tags) > 1:
                pending[fid] = "conflicting assignments"
            if fid not in pending and tags:
                tag, is_inferred = tags.pop()
                (inferred if is_inferred else labels)[fid] = tag
        # Keep a single source, prefer direct classes, then a confirmed search summary.
        # An empty/conflicted table alone must not hide a usable alternative.
        if not (labels or inferred or pending):
            continue
        if assigned and (level != field or len(labels) <= len(assigned)):
            continue
        if not labels and propagated:
            continue
        assigned, flagged, propagated, field = labels, pending, inferred, level
        chosen_source = source
        aliases_table = subset
        if len(assigned) == len(members) or (name in SUMMARY_TABLES and (labels or pending)):
            break
    if chosen_source is not None:
        sources.append(chosen_source)
    order = (config or {}).get("family_order", "size")
    view = view.copy()
    view["family_order"] = order
    totals = members.loc[members.index.isin(assigned), "molecular_family"].astype(str).value_counts()
    view["coverage"] = view.family.map(totals).fillna(0) / view["size"]
    if order == "coverage":
        view = view[view.coverage > 0].sort_values(["coverage", "size", "family"], ascending=[False, False, True])
        if view.empty:
            raise ValueError("没有可核验的注释，请按规模查看谱家族")
    view = view.head(12).copy()
    members = members[members.molecular_family.astype(str).isin(view.family)]
    assigned = {i: k for i, k in assigned.items() if i in members.index}
    status = {}
    if field is None or (field == "compound_name" and chosen_source and chosen_source.name in SUMMARY_TABLES):
        status = query_status(paths, members, sources, notes)
    if field == "compound_name":
        notes.append(guidance(config))
    flagged = {fid: reason for fid, reason in flagged.items() if fid in members.index}
    if flagged:
        notes.append(f"{len(flagged)} 个成员有冲突或无效记录，未用于覆盖率。")
        status.update(dict.fromkeys(flagged, "Needs review"))
    if propagated:
        notes.append("传播推断的类别单独标出，不计入直接分类覆盖率。")
        status.update(dict.fromkeys(propagated, PROPAGATED))
    view["propagated_assignments"] = [
        json.dumps({i: propagated[i] for i in members.index[members.molecular_family.astype(str) == fam]
                    if i in propagated}, ensure_ascii=False) for fam in view.family
    ]
    counts = Counter(assigned.values())
    top = sorted(counts, key=lambda x: (-counts[x], x))[:6]
    identities = {}
    for i, key in enumerate(top):
        match = re.match(r"(NCGC\d+(?:-\d+)?)(?:!|$)", key)
        label = key[match.end() :].strip() if match else key
        if field == "compound_name" and re.match(r"NCGC\d+[^_]*_[A-Z][a-zA-Z0-9]+_", label):
            label = label.split("_", 2)[2]
        if field == "compound_name":
            label = COMMON_NAMES.get(label, label)
            for col in ("common_name", "preferred_name", "trivial_name"):
                if col in aliases_table:
                    mask = aliases_table.compound_name.map(clean) == key
                    aliases = set(aliases_table.loc[mask, col].map(clean)) - {""}
                    if len(aliases) == 1:
                        label = aliases.pop()
                        break
        label = label or key
        if len(label) > 32:
            label = label[:15] + "…" + label[-14:]
        while label in {"Needs review", PROPAGATED, *identities.values(), UNKNOWN, OTHER, MISS, OUTSIDE, UNRESOLVED}:
            label += "*"
        identities[key] = label
    records = []
    for family in view.family:
        ids = members.index[members.molecular_family.astype(str) == family]
        details = {i: assigned[i] for i in ids if i in assigned}
        bins = Counter(identities.get(k, OTHER) for k in details.values())
        bins.update(status.get(i, UNRESOLVED if status else UNKNOWN) for i in ids if i not in details)
        records.append((json.dumps(bins, ensure_ascii=False), json.dumps(details, ensure_ascii=False), len(details)))
    view = view.copy()
    view["member_counts"], view["assignments"], view["assigned_count"] = zip(*records)
    title = "Library candidates" if field == "compound_name" else "Direct classes"
    view["library_review"] = [
        json.dumps({i: flagged[i] for i in members.index[members.molecular_family.astype(str) == fam] if i in flagged})
        for fam in view.family
    ]
    view["color_field"] = field or "none"
    view["legend_map"] = json.dumps({v: k for k, v in identities.items()}, ensure_ascii=False)
    if assigned:
        notes.append(
            f"{title}: {len(assigned)}/{len(members)} features with usable records. "
            "Colors apply to members only. Assignments do not confirm structures."
        )
        if len(counts) > 6:
            notes.append("Only the six most frequent labels are shown separately.")
    else:
        notes.append("No direct assignments. Bars show recorded member status.")
    shared_patterns(view, members, paths, sources, notes)
    return view


def draw(fig, kind, frame, config):
    import matplotlib as mpl
    from matplotlib.backends.backend_agg import RendererAgg
    from matplotlib.patches import Patch
    from matplotlib.ticker import MaxNLocator

    rows = len(frame)
    fs = float(config.get("font_size", 9)) * (1.06 if rows <= 5 else 1 if rows <= 9 else 0.97)
    ink = "#20374a"
    bins = [json.loads(x) for x in frame.member_counts]
    labels = list(json.loads(frame.legend_map.iloc[0]))
    colors = dict(zip(labels, COLORS))
    if any(row.get(OTHER) for row in bins):
        colors[OTHER] = "#8498a6"
    for key, c in [(PROPAGATED, "#9d8dbb"), ("Needs review", "#e2b54c"), (MISS, "#a7bcca"), (OUTSIDE, "#e2e8ef"), (UNRESOLVED, "#777487")]:
        if any(row.get(key) for row in bins):
            colors[key] = c
    if not colors or any(row.get(UNKNOWN) for row in bins):
        colors[UNKNOWN] = "#c4d1db" if labels else config.get("color", "#407c92")
    heading = "Library candidates" if frame.color_field.iloc[0] == "compound_name" else "Direct classes"
    labels = labels or len(colors) > 1 or UNKNOWN not in colors
    n, total = int(frame.assigned_count.sum()), int(frame["size"].sum())
    if frame.color_field.iloc[0] == "none":
        heading = "Candidate coverage"
    heading += f" · {n}/{total} ({n / total:.1%})"
    if frame.family_order.iloc[0] == "coverage":
        heading += " · ranked by coverage"
    patterns = bool(frame.shared_motif.fillna("").ne("").any())
    extra = 2.1 * fs / 9 if patterns else 0
    ls = float(config.get("legend_size", fs - 1))
    ncol = min(len(colors), 2 if any(len(k) > 24 for k in colors) else (4 if rows <= 5 and max(map(len, colors)) <= 14 else 3))
    legend_h = (0.31 + np.ceil(len(colors) / ncol) * 0.22 * ls / 8) if labels else 0
    ts = float(config.get("title_size", 12))
    unit = fs / 9
    w = 7.05 * unit + extra
    top = 0.69 * max(ts / 12, unit)
    bottom = 0.34 * unit
    row_height = 0.36 if rows <= 5 else 0.29 if rows <= 9 else 0.25
    h = max(0.55, rows * row_height) * unit + top + bottom + legend_h
    fig.set_size_inches(w, h)
    fonts = ["DejaVu Sans"]
    if any(re.search(r"[\u3400-\u9fff]", str(t)) for t in [*colors, *frame.family, config.get("title")]):
        from agent_c.plotting.plot_fonts import configure_matplotlib_cjk

        fonts.append(configure_matplotlib_cjk())
    with mpl.rc_context({"font.family": fonts}):
        ax = fig.subplots()
        fig.subplots_adjust(
            left=0.79 * fs / 9 / w,
            right=1 - (3.45 * unit + extra) / w,
            bottom=(bottom + legend_h) / h,
            top=1 - top / h,
        )
        y = np.arange(len(frame))
        left = np.zeros(len(frame))
        for key, c in colors.items():
            widths = np.array([r.get(key, 0) for r in bins])
            ax.barh(y, widths, left=left, color=c, height=0.56)
            left += widths
        ax.set_ylim(len(y) - 0.45, -0.55)
        ax.set_xlim(0, max(left) * 1.04)
        ax.set_yticks(y, frame.family)
        ax.tick_params(axis="both", length=0, labelsize=fs - 1, colors=ink, pad=4)
        ax.spines[:].set_visible(False)
        ax.set_axisbelow(True)
        ax.xaxis.set_major_locator(MaxNLocator(nbins=4, integer=True))
        ax.grid(axis="x", color="#e5eaee", linewidth=0.6)
        scale = unit / (w - extra - 4.24 * unit)
        count_x, hit_x, pct_x, xpos = (1 + offset * scale for offset in (0.30, 1.02, 1.90, 2.86))
        count_label = "Candidates" if frame.color_field.iloc[0] == "compound_name" else "Direct"
        if frame.color_field.iloc[0] == "none":
            count_label = "Labelled"
        headers = [
            (0, "Family size", "left"),
            (count_x, "Total", "center"),
            (hit_x, count_label, "center"),
            (pct_x, "Coverage", "center"),
            (xpos, "Mean cosine", "center"),
        ]
        if patterns:
            mx = 1 + 4.48 * scale
            headers.append((mx, "Motif · n · model m/z", "center"))
            for j, row in enumerate(frame.itertuples()):
                if row.shared_motif:
                    ax.text(
                        mx,
                        j,
                        f"{row.shared_motif.removeprefix('Motif_')} · {row.motif_support} · {row.fragment_mz:.3f}",
                        transform=ax.get_yaxis_transform(),
                        ha="center",
                        va="center",
                        fontsize=fs - 1,
                        color=ink,
                    )
        for x, title, align in headers:
            ax.text(
                x,
                1 + 0.06 / (h - top - bottom - legend_h),
                title,
                transform=ax.transAxes,
                ha=align,
                va="bottom",
                fontsize=fs - 1,
                color=ink,
                weight="bold",
            )
        # Fixed power scale increases contrast near one without changing scores across redraws.
        from matplotlib.patches import Rectangle
        transform = ax.get_yaxis_transform()
        for i, row in enumerate(frame.itertuples()):
            shade = mpl.colormaps["Blues"](0.05 + 0.93 * row.mean_cosine ** 4)
            ax.add_patch(Rectangle((xpos - 0.44 * scale, i - 0.45), 0.88 * scale, 0.90,
                                   transform=transform, color=shade, linewidth=0, clip_on=False))
            for x, value in [(count_x, str(int(row.size))), (hit_x, str(int(row.assigned_count))),
                             (pct_x, f"{row.coverage:.1%}"), (xpos, f"{row.mean_cosine:.3f}")]:
                color = "white" if x == xpos and shade[1] < 0.50 else ink
                ax.text(x, i, value, ha="center", va="center", transform=transform,
                        fontsize=fs - 1, color=color)
        if labels:
            handles = [Patch(color=c, label=k) for k, c in colors.items()]
            legend = fig.legend(
                handles=handles,
                loc="lower center",
                bbox_to_anchor=(0.5, 0.01),
                frameon=False,
                ncol=ncol,
                fontsize=ls,
                handlelength=1,
                handletextpad=0.4,
                columnspacing=1.1,
                title=heading,
                title_fontsize=ls,
            )

            renderer = RendererAgg(int(fig.bbox.width), int(fig.bbox.height), fig.dpi)
            need = legend.get_window_extent(renderer).width / fig.dpi + 0.24
            if need > w:
                fig.set_figwidth(need)
        title_artist = fig.suptitle(
            config.get("title") or "Spectral family size and similarity",
            fontsize=config.get("title_size", 12),
            y=1 - 0.08 / h,
            weight="bold",
            color=ink,
        )

        renderer = RendererAgg(int(fig.bbox.width), int(fig.bbox.height), fig.dpi)
        title_width = title_artist.get_window_extent(renderer).width / fig.dpi + 0.15
        fig.set_figwidth(max(fig.get_figwidth(), title_width))
        left_need = max(t.get_window_extent(renderer).width for t in ax.get_yticklabels()) / fig.dpi + 0.11
        left_now = fig.get_figwidth() * ax.get_position().x0
        if left_need > left_now:
            fig.set_figwidth(fig.get_figwidth() + left_need - left_now)
            fig.subplots_adjust(left=left_need / fig.get_figwidth())
