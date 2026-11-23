"""Re-render a completed LC-MS run as a traceable publication figure bundle.

Usage: python -m agent_c.publication_bundle --results-dir RUN --metadata-csv CSV
Reads existing analysis only; allocates a fresh timestamp directory for delivery.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import ListedColormap
from scipy.cluster.hierarchy import dendrogram, leaves_list, linkage

from agent_c.plotting.plot_renderer import load_scores_and_groups
from agent_c.plotting.publication_scores import draw_score_panel
from agent_c.runner import run_agent_c
from src.run_directories import create_run_directory


def _read(path):
    return pd.read_csv(path, dtype={"feature_id": str, "Sample": str})


def _one(root, pattern):
    paths = [p for p in root.glob(pattern) if p.is_file()]
    if len(paths) != 1:
        raise ValueError(f"Expected one {pattern}, found {len(paths)}")
    return paths[0]


def _save(fig, path, *, language="en"):
    from fontTools.ttLib import TTFont
    from matplotlib import font_manager
    from matplotlib.text import Text
    from agent_c.plotting import plot_language as pl

    untranslated = sorted({node.get_text() for node in fig.findobj(Text)
                           if node.get_visible() and pl.has_cjk(node.get_text())})
    if language == "en" and untranslated:
        plt.close(fig)
        raise ValueError(f"English composite contains untranslated text: {untranslated}")

    font_path = font_manager.findfont(font_manager.FontProperties())
    with TTFont(font_path, fontNumber=0, lazy=True) as font:
        pdf_type = 3 if "CFF " in font or "CFF2" in font else 42
    for suffix in (".png", ".svg", ".pdf"):
        with mpl.rc_context({"pdf.fonttype": pdf_type}):
            fig.savefig(path.with_suffix(suffix), dpi=450, facecolor="white")
    plt.close(fig)


def _permutation_panel(ax, perm, metrics, *, language="en"):
    zh = language == "zh"
    observed = metrics.iloc[-1]
    colors = {"R2Y": "#24938A", "Q2": "#5365AA"}
    for key in colors:
        values = perm[f"{key}_last_component"].to_numpy(float)
        ax.hist(values, bins=18, color=colors[key], alpha=0.55, label=f"置换 {key}" if zh else f"Permuted {key}", edgecolor="white", lw=0.2)
        ax.axvline(float(observed[key]), color=colors[key], ls="--", lw=1.2)
    n = len(perm)
    p = (1 + (perm.Q2_last_component >= float(observed.Q2)).sum()) / (n + 1)
    ax.set(title="D  置换验证" if zh else "D  Permutation validation",
           xlabel="模型统计量" if zh else "Model statistic", ylabel="频数" if zh else "Frequency")
    ax.set_title(ax.get_title(), loc="left", fontweight="bold", fontsize=10)
    ax.set_title("", loc="center")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    ax.text(
        0.04,
        0.62,
        f"R²Y = {observed.R2Y:.3f}\nQ² = {observed.Q2:.3f}\np(Q²) = {p:.3g}\n"
        + (f"{n} 次置换" if zh else f"{n} permutations"),
        transform=ax.transAxes,
        fontsize=8,
        va="top",
        bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.9},
    )
    ax.spines[["top", "right"]].set_visible(False)
    return float(p)


def _heat_panel(fig, grid, matrix, annotations, groups, palette, title, top_n=30, vip_threshold=None, language="en"):
    vip = annotations.set_index("feature_id").VIP.astype(float)
    ranked = sorted(matrix.index, key=lambda x: (-vip[x], x))[:top_n]
    subset = matrix.loc[ranked]
    tree = linkage(subset.to_numpy(), method="average", metric="euclidean") if len(subset) > 1 else None
    order = leaves_list(tree) if tree is not None else [0]
    ids = [subset.index[i] for i in order]
    sub = grid.subgridspec(
        2, 5, height_ratios=[1.3, max(1, len(ids))], width_ratios=[1.7, 15, 1.65, 1.6, 0.4], hspace=0.015, wspace=0.10
    )
    dendro = fig.add_subplot(sub[1, 0])
    bar = fig.add_subplot(sub[0, 1])
    heat = fig.add_subplot(sub[1, 1])
    labels = fig.add_subplot(sub[1, 2], sharey=heat)
    vip_ax = fig.add_subplot(sub[1, 3], sharey=heat)
    cbar = fig.add_subplot(sub[1, 4])
    if tree is not None:
        dendrogram(
            tree, orientation="left", no_labels=True, ax=dendro, color_threshold=0, above_threshold_color="#58636A"
        )
        dendro.set_ylim(len(ids) * 10, 0)
        for line in dendro.collections:
            line.set_linewidth(0.7)
    dendro.set_axis_off()
    colors = [palette[groups[s]] for s in matrix.columns]
    bar.imshow(np.arange(len(colors))[None, :], cmap=ListedColormap(colors), aspect="auto")
    for group in dict.fromkeys(groups[s] for s in matrix.columns):
        members = [i for i, sample in enumerate(matrix.columns) if groups[sample] == group]
        if members:
            bar.text(
                float(np.mean(members)),
                -0.95,
                group,
                ha="center",
                va="bottom",
                fontsize=8,
                color="#222222",
                clip_on=False,
            )
    bar.set_axis_off()
    dendro.text(
        0,
        1.13,
        title,
        transform=dendro.transAxes,
        ha="left",
        va="bottom",
        fontweight="bold",
        fontsize=10,
        clip_on=False,
    )
    limit = float(np.abs(matrix.to_numpy()).max())
    image = heat.pcolormesh(
        matrix.loc[ids].to_numpy(), cmap="RdBu_r", vmin=-limit, vmax=limit, edgecolors="none", rasterized=False
    )
    heat.set_ylim(len(ids), 0)
    heat.set_xticks(np.arange(len(matrix.columns)) + 0.5)
    heat.set_xticklabels(matrix.columns, rotation=90, fontsize=8)
    heat.set_yticks([])
    for i in range(1, len(matrix.columns)):
        if groups[matrix.columns[i]] != groups[matrix.columns[i - 1]]:
            heat.axvline(i, color="white", lw=1.4)
    for spine in heat.spines.values():
        spine.set_linewidth(0.5)
    labels.set_xlim(0, 1)
    labels.set_axis_off()
    for i, fid in enumerate(ids):
        labels.text(0.03, i + 0.5, fid, fontsize=8, va="center")
    labels.set_title("ID", fontsize=8, loc="left", pad=8)
    vip_values = vip.loc[ids].to_numpy()
    vip_ax.barh(np.arange(len(ids)) + 0.5, vip_values, height=0.67, color="#748C9B")
    if vip_threshold is not None:
        vip_ax.axvline(vip_threshold, color="#B64F4B", ls=":", lw=0.7)
    vip_ax.set_title("VIP", fontsize=8)
    vip_ax.set_yticks([])
    vip_ax.tick_params(axis="x", labelsize=8, length=2)
    vip_ax.spines[["top", "right", "left"]].set_visible(False)
    fig.colorbar(image, cax=cbar).set_label("逐特征标准分数" if language == "zh" else "Row Z-score", fontsize=8)
    cbar.tick_params(labelsize=8)
    return ids


def _annotation_diagnostics(results, stats, tables, selection_name="vip_selected_features.csv"):
    import bisect

    from src.tools.step10_library_matching import _load_spectra_auto, _parse_mgf

    selected = _read(stats / selection_name)
    allstats = _read(stats / "statistical_analysis_simca_result.csv")
    matches = _read(_one(results, "Cosine/结果/library_match_*_result.csv"))
    query_path = _one(results, "MZMine-Pipeline/结果/*.mgf")
    query = {s.feature_id: s for s in _parse_mgf(str(query_path))}
    plan = json.loads((results / "adapted_plan.json").read_text())
    lib_stage = next(x for x in plan if x.get("tool") == "library_match_cosine")
    pars = lib_stage["parameters"]
    reference = Path(pars["reference_path"])
    if reference.suffix.lower() == ".json":
        from src.tools.reference_library import load_manifest_library
        library = load_manifest_library(str(reference), str(tables / "reference_library")).spectra
    else:
        library = _load_spectra_auto(str(reference))
    masses = sorted(s.precursor_mz for s in library if s.precursor_mz is not None)
    tolerance = float(pars.get("precursor_mz_tol_da", 0.02))
    rows = []
    for fid in selected.feature_id:
        spectrum = query.get(fid)
        hit = matches[matches.feature_id == fid]
        mz = spectrum.precursor_mz if spectrum else None
        n = bisect.bisect_right(masses, mz + tolerance) - bisect.bisect_left(masses, mz - tolerance) if mz else 0
        reason = (
            "library_hit"
            if len(hit)
            else "missing_ms2"
            if spectrum is None
            else "no_library_precursor_within_tolerance"
            if n == 0
            else "no_match_passed_configured_filters"
        )
        rows.append(
            {
                "feature_id": fid,
                "query_precursor_mz": mz,
                "query_fragment_count": len(spectrum.peaks) if spectrum else 0,
                "library_precursor_candidates": n,
                "reported_candidate_rows": len(hit),
                "status": reason,
            }
        )
    diagnostics = pd.DataFrame(rows)
    diagnostics.to_csv(tables / "annotation_diagnostics.csv", index=False)
    matches[matches.feature_id.isin(selected.feature_id)].to_csv(tables / "annotation_candidates.csv", index=False)
    mapping = selected.merge(
        allstats.drop(columns=[c for c in selected.columns if c != "feature_id"], errors="ignore"),
        on="feature_id",
        how="left",
        validate="one_to_one",
    )
    best = matches.sort_values("score", ascending=False).drop_duplicates("feature_id")
    mapping = mapping.merge(best, on="feature_id", how="left", validate="one_to_one")
    mapping["annotation_status"] = np.where(mapping["score"].notna(), "library_candidate", "unannotated")
    mapping.to_csv(tables / "feature_id_annotation_map.csv", index=False)
    audit = {
        "query_mgf": str(query_path),
        "reference_library": str(reference),
        "reference_sha256": hashlib.sha256(reference.read_bytes()).hexdigest(),
        "n_reference_spectra": len(library),
        "matching_parameters": pars,
        "candidate_count": len(selected),
        "reason_counts": diagnostics.status.value_counts().to_dict(),
        "limitation": "Configured source candidates only; no identification count target or structure confirmation.",
        "diagnostic_scope": "Precursor coverage is a necessary-filter diagnostic, not a recomputed spectral match.",
    }
    (tables / "annotation_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2))
    return audit


def _package_delivery(out):
    import html
    import zipfile

    import pymupdf as fitz

    out = Path(out).resolve()
    figure_root = out / "agent_c_output/figures"
    manifest = json.loads((out / "agent_c_output/agent_c_manifest.json").read_text())
    primary = [out / "figures/Figure_1_publication_overview.pdf", out / "figures/Figure_2_candidate_heatmap.pdf"]
    primary.extend(sorted((out / "figures").glob("Figure_3*.pdf")))
    primary.extend(Path(f["png"]).with_suffix(".pdf") for f in manifest["figures"] if f.get("png"))
    primary.extend(sorted(figure_root.glob("*_page*.pdf")))
    document = fitz.open()
    toc = []
    for path in primary:
        if not path.is_file():
            raise FileNotFoundError(f"Missing final vector panel: {path}")
        toc.append([1, path.stem, len(document) + 1])
        with fitz.open(path) as panel:
            document.insert_pdf(panel)
    document.set_toc(toc)
    document.save(out / "Scientific_figures.pdf")
    document.close()
    cards = []
    for path in primary:
        relative = path.relative_to(out)
        png = relative.with_suffix(".png")
        title = path.stem.replace("__", " · ").replace("_", " ")
        cards.append(
            f"<section><h2>{html.escape(title)}</h2>"
            f'<p><a href="{relative.as_posix()}">PDF</a> · '
            f'<a href="{relative.with_suffix(".svg").as_posix()}">SVG</a></p>'
            f'<img loading="lazy" src="{png.as_posix()}" alt="{html.escape(title)}"></section>'
        )
    (out / "index.html").write_text(
        '<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" '
        'content="width=device-width,initial-scale=1"><title>LC-MS 科研图册</title>'
        "<style>body{max-width:1100px;margin:32px auto;padding:0 20px;font:16px/1.6 sans-serif;"
        "color:#26333b;background:#f6f7f8}section{background:white;padding:24px;margin:24px 0;"
        "border:1px solid #ddd;border-radius:8px}h2{font-size:18px}img{display:block;width:100%;"
        "height:auto}a{color:#176985}</style><h1>LC-MS 科研图册</h1>"
        '<p><a href="Scientific_figures.pdf">完整 PDF 图册</a> · '
        '<a href="publication_figures.zip">下载全部格式与对照表</a> · '
        '<a href="figure_captions.md">图注与统计口径</a></p>' + "".join(cards) + "</html>",
        encoding="utf-8",
    )
    readme = out / "README.md"
    text = readme.read_text()
    if "全部图件浏览：" not in text:
        readme.write_text(
            text + "\n全部图件浏览：[Scientific_figures.pdf](Scientific_figures.pdf)。"
            "打包下载：`publication_figures.zip`（含可编辑 SVG、PNG、PDF、ID 对照表与来源记录）。\n"
        )
    with zipfile.ZipFile(out / "publication_figures.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
        paths = list((out / "figures").glob("*")) + list((out / "tables").glob("*"))
        paths += [p for p in figure_root.glob("*") if ".collision_audit" not in p.name]
        paths += [
            out / "README.md",
            out / "Scientific_figures.pdf",
            out / "publication_manifest.json",
            out / "publication_plan.json",
            out / "visual_acceptance.json",
            out / "figure_captions.md",
            out / "index.html",
        ]
        for path in paths:
            if path.is_file():
                archive.write(path, path.relative_to(out))


def render_statistical_figures(
    figures,
    pca,
    pls,
    matrix,
    annotations,
    groups,
    palette,
    perm,
    metrics,
    hca_samples,
    tree,
    *,
    vip_threshold=None,
    hca_label="Ward distance (PC1–PC4)",
    language="en",
    selection="vip_only",
):
    """Render the linked statistical panels from already validated data views."""
    from agent_c.plotting.plot_fonts import configure_matplotlib_cjk

    if selection not in {"vip_only", "joint"}:
        raise ValueError("selection must be vip_only or joint")
    label = "VIP-selected" if selection == "vip_only" else "joint-selected"
    zh_label = "VIP 入选" if selection == "vip_only" else "联合入选"
    zh = language == "zh"
    family = configure_matplotlib_cjk() if zh else "DejaVu Sans"
    with mpl.rc_context(
        {
            "font.family": family,
            "font.size": 9,
            "axes.labelsize": 9,
            "svg.fonttype": "none",
            "pdf.fonttype": 42,
            "axes.linewidth": 0.65,
        }
    ):
        fig = plt.figure(figsize=(7.2, 9.6))
        grid = fig.add_gridspec(
            3, 2, left=0.09, right=0.93, bottom=0.10, top=0.955, height_ratios=[1, 1, 2.3], hspace=0.43, wspace=0.30
        )
        for cell, values, title in [(grid[0, 0], pca, "A  PCA"), (grid[1, 0], pls, "C  PLS-DA")]:
            ax = fig.add_subplot(cell)
            cfg = {
                "language": language,
                "components": [1, 2],
                "palette": palette,
                "title": title,
                "score_region": {"global": "none", "groups": "ellipse_t", "level": 0.95},
                "score_aspect": 1.5,
                "show_sample_labels": False,
                "show_group_summary": True,
                "show_zero_axes": False,
                "legend": {"show": False},
                "font_size": {"title": 10, "axis": 8, "label": 7},
                "marks": {"size": 18},
            }
            draw_score_panel(ax, *values, cfg)
        ax = fig.add_subplot(grid[0, 1])
        ax.set_box_aspect(1 / 1.5)
        dendrogram(
            tree,
            labels=hca_samples.Sample.tolist(),
            ax=ax,
            leaf_rotation=90,
            leaf_font_size=8,
            color_threshold=0,
            above_threshold_color="#667783",
        )
        ax.set_title("B  层次聚类" if zh else "B  Hierarchical clustering", loc="left", fontsize=10, fontweight="bold")
        ax.set_ylabel(hca_label, fontsize=8)
        for tick in ax.get_xticklabels():
            tick.set_color(palette.get(groups.get(tick.get_text(), ""), "#333333"))
        ax.spines[["top", "right"]].set_visible(False)
        perm_ax = fig.add_subplot(grid[1, 1])
        perm_ax.set_box_aspect(1 / 1.5)
        pvalue = _permutation_panel(perm_ax, perm, metrics, language=language)
        ids = _heat_panel(
            fig,
            grid[2, :],
            matrix,
            annotations,
            groups,
            palette,
            (f"E  {zh_label}特征 {len(matrix)} 个中展示前 {min(24, len(matrix))} 个" if zh
             else f"E  Top {min(24, len(matrix))} of {len(matrix)} {label} features"),
            top_n=24,
            vip_threshold=vip_threshold,
            language=language,
        )
        fig.text(
            0.10,
            0.01,
            ("椭圆为描述性组轮廓；阴影为组范围及 4 pt 视觉留白。\n"
             "E：展示子集聚类；log2(x+1) 后逐特征标准化；完整选集见补充图。" if zh else
             "Ellipses are descriptive group contours. Shading: group ranges with a 4 pt visual margin.\n"
             "E: subset clustering; row Z-score of log2(x+1). The full selection is in the supplement."),
            fontsize=7.5,
            color="#4E5A63",
        )
        _save(fig, figures / "Figure_1_publication_overview", language=language)
        fig = plt.figure(figsize=(7.2, 6.3))
        grid = fig.add_gridspec(1, 1, left=0.035, right=0.94, top=0.87, bottom=0.14)
        _heat_panel(
            fig,
            grid[0, 0],
            matrix,
            annotations,
            groups,
            palette,
            (f"{zh_label}特征 {len(matrix)} 个中展示前 {min(30, len(matrix))} 个" if zh
             else f"Top {min(30, len(matrix))} of {len(matrix)} {label} features"),
            vip_threshold=vip_threshold,
            language=language,
        )
        _save(fig, figures / "Figure_2_candidate_heatmap", language=language)
    return ids, pvalue


def build_bundle(results, metadata, output_root):
    results, metadata = Path(results).resolve(), Path(metadata).resolve()
    out = create_run_directory(output_root)
    print(f"PUBLICATION_OUTPUT={out}", flush=True)
    tables, figures = out / "tables", out / "figures"
    tables.mkdir()
    figures.mkdir()
    stats = _one(results, "SIMCA/结果/pca_scores.csv").parent
    plan = json.loads((results / "agent_c_output/parsed_plan.json").read_text())
    meta = _read(metadata)
    group_col = "OriginalGroup" if "OriginalGroup" in meta else "Group"
    original_groups = list(dict.fromkeys(meta[group_col].astype(str)))
    color_pool = ["#149A77", "#4275B5", "#C84949", "#DEA62C", "#42AFC2", "#946BA7"]
    palette = {
        g: ("#808A90" if g.casefold() in {"qc", "blank"} else color_pool[i % len(color_pool)])
        for i, g in enumerate(original_groups)
    }
    pls = load_scores_and_groups(stats / "plsda_scores.csv", metadata, plot_config={"color_by": "Group"})
    for i, group in enumerate(dict.fromkeys(pls[1])):
        palette[group] = color_pool[(i + 1) % len(color_pool)]
    req = plan["required_visualization"]
    for item in req:
        kind = item["plot_type"]
        cfg = item.setdefault("plot_config_hint", {})
        cfg["palette"] = palette
        if kind in {"pca", "plsda"}:
            cfg.update(
                publication_style=True,
                score_region={"global": "none", "groups": "ellipse_t", "level": 0.95},
                show_sample_labels=True,
                score_aspect=1.5,
                figure_size=[7.1, 4.0],
                font_size={"title": 11, "axis": 9, "legend": 8, "label": 8},
                marks={"size": 34, "opacity": 0.95},
                legend_title="Grade" if kind == "pca" else "Analysis group",
            )
            item["title"] = "PCA" if kind == "pca" else "PLS-DA"
            cfg["title"] = item["title"]
        if kind == "annotated_heatmap":
            cfg.update(
                row_label="feature_id",
                display_top_n=30,
                page_size=35,
                sample_group_bar=True,
            )
            item["title"] = "Joint-selected features" if cfg.get("selection") == "joint" else "VIP-selected features"
            cfg["title"] = item["title"]
        if kind in {"annotated_network", "chemical_class_bar"}:
            cfg["classification_level"] = "category"
            cfg["publication_style"] = True
        if kind == "annotated_network":
            cfg.update(
                focus_metric="auto",
                focus_top_n=8,
                max_structures=4,
                show_class_distribution=False,
                figure_size=[7.2, 5.5],
            )
    heat_requests = [item for item in req if item.get("plot_type") == "annotated_heatmap"]
    if len(heat_requests) != 1:
        raise ValueError("Bundle requires exactly one declared heatmap; use runtime publication for multiple views")
    heat_config = heat_requests[0].get("plot_config_hint", {})
    if heat_config.get("annotation_scope", "annotated_only") != "all_selected":
        raise ValueError("Standalone overview requires an explicitly complete selection; original request was preserved")
    if (heat_config.get("transform", "log2p1"), heat_config.get("row_scale", "zscore")) != ("log2p1", "zscore"):
        raise ValueError("Standalone overview requires declared log2p1/zscore; use runtime publication for other display transforms")
    selection = heat_config.get("selection", "vip_only")
    selection_name = {"vip_only": "vip_selected_features.csv", "joint": "statistical_analysis_simca_differential.csv"}[selection]
    annotated = {
        "figure_id": "Annotated_subset",
        "plot_type": "annotated_heatmap",
        "title": f"Library-annotated {selection} candidates",
        "source_files": [selection_name],
        "plot_config_hint": {
            "selection": selection,
            "annotation_scope": "annotated_only",
            "row_label": "feature_id",
            "sample_group_bar": True,
            "transform": heat_config.get("transform", "log2p1"),
            "row_scale": heat_config.get("row_scale", "zscore"),
            "palette": palette,
        },
    }
    req.append(annotated)
    plan["objective"] = "Publication figures from fixed analysis results; no re-fitting or threshold changes."
    (out / "publication_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2))
    manifest = run_agent_c(
        plan=plan,
        results_dir=results,
        output_dir=out / "agent_c_output",
        metadata_csv=metadata,
        language="en",
        use_llm=False,
        use_literature=False,
        export_publication=False,
    )
    if manifest.get("status") != "ok":
        raise RuntimeError(f"Agent C did not complete: {manifest.get('status')}; inspect agent_c_manifest.json")
    views = list((out / "agent_c_output/scientific_data").glob("*/data_audit.json"))
    heat_view = next(p.parent for p in views if json.loads(p.read_text()).get("annotation_scope") == "all_selected")
    matrix = _read(heat_view / "annotated_abundance.csv").set_index("feature_id")
    annotations = _read(heat_view / "feature_annotations.csv")
    samples = _read(heat_view / "sample_annotations.csv")
    groups = dict(zip(samples.Sample, samples.Group))
    audit = _annotation_diagnostics(results, stats, tables, selection_name)
    pca = load_scores_and_groups(stats / "pca_scores.csv", metadata, plot_config={"color_by": "OriginalGroup"})
    perm = _read(stats / "plsda_permutation.csv")
    metrics = _read(stats / "plsda_metrics.csv")
    hca_view = next(p.parent for p in views if json.loads(p.read_text()).get("plot_type") == "hca_dendrogram")
    hca_samples = _read(hca_view / "hca_samples.csv")
    tree = _read(hca_view / "hca_linkage.csv").to_numpy(float)
    ids, pvalue = render_statistical_figures(
        figures, pca, pls, matrix, annotations, groups, palette, perm, metrics, hca_samples, tree,
        selection=selection, vip_threshold=heat_config.get("vip_threshold")
    )
    counts = {
        "statistical_features": len(_read(stats / "vip_scores.csv")),
        "display_selection": len(matrix),
        "vip_selected": len(_read(stats / "vip_selected_features.csv")),
        "joint_selected": len(_read(stats / "statistical_analysis_simca_differential.csv")),
        "annotated_vip": int(audit["reason_counts"].get("library_hit", 0)),
    }
    pd.DataFrame([{"stage": k, "n_features": v} for k, v in counts.items()]).to_csv(
        tables / "selection_counts.csv", index=False
    )
    source_files = [
        stats / name
        for name in [
            "pca_scores.csv",
            "plsda_scores.csv",
            "vip_selected_features.csv",
            "plsda_permutation.csv",
            "plsda_metrics.csv",
        ]
    ]
    provenance = {
        "source_run": str(results),
        "metadata": str(metadata),
        "counts": counts,
        "overview_display_ids": ids,
        "empirical_pQ2": pvalue,
        "analysis_refitted": False,
        "overview_heatmap_clustering": "Average/Euclidean clustering of displayed Top24 subset; supplement uses the full declared selection",
        "sources": [{"path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in source_files],
        "annotation_audit": audit,
        "agent_c_manifest": manifest,
    }
    (out / "publication_manifest.json").write_text(json.dumps(provenance, ensure_ascii=False, indent=2, default=str))
    (out / "figure_captions.md").write_text(
        f"# Figure captions\n\nSelection: {selection}; {len(matrix)} features in the stored heatmap view. "
        "Top24/Top30 are display subsets ranked by VIP, not new statistical selections. "
        "Clustering uses average linkage and Euclidean distance on the displayed subset. "
        "See each Agent C figure's data audit for transformation, row scaling, sample scope and annotation source. "
        "Candidate matches do not establish confirmed structures. No analysis was re-fitted.\n",
        encoding="utf-8",
    )
    from web_frontend.backend.agent_c.lx_preserved_features import append_preserved_captions

    append_preserved_captions(out)
    (out / "README.md").write_text(
        "# 科研图交付\n\n组合图与独立图见 figures/ 和 agent_c_output/figures/。\n\n"
        f"本次集合={selection}；显示视图特征={len(matrix)}；统计特征={counts['statistical_features']}；"
        f"VIP-only={counts['vip_selected']}；联合集合={counts['joint_selected']}。\n\n"
        "Top24/Top30 仅限制展示，未修改筛选或模型。注释为候选证据，完整来源与限制见 publication_manifest.json。\n",
        encoding="utf-8",
    )
    _package_delivery(out)
    print(f"PUBLICATION_COMPLETE={out}", flush=True)
    return out


def attach_comparison(out, comparison):
    """Attach an explicitly separate public-library comparison to a completed bundle."""
    import shutil

    from agent_c.scientific_plots import render_scientific_plot

    out, comparison = Path(out), Path(comparison)
    manifest = json.loads((out / "publication_manifest.json").read_text())
    audit = json.loads((comparison / "comparison_audit.json").read_text())
    if Path(manifest["source_run"]).resolve() != Path(audit["source_run"]).resolve():
        raise ValueError("Public-library comparison must use the same source analysis")
    for key, value in audit["fixed_parameters"].items():
        if value != manifest["annotation_audit"]["matching_parameters"][key]:
            raise ValueError(f"Comparison changed matching parameter {key}")
    plan = json.loads((out / "publication_plan.json").read_text())
    palette = next(f["plot_config_hint"]["palette"] for f in plan["required_visualization"] if f["plot_type"] == "pca")
    views = list((comparison / "views/scientific_data").glob("*/annotated_abundance.csv"))
    if len(views) != 1:
        raise ValueError("Expected one verified expanded annotation view")
    selected = set(_read(out / "tables/feature_id_annotation_map.csv").feature_id)
    if not set(_read(views[0]).feature_id) <= selected:
        raise ValueError("Expanded annotations contain unselected features")
    n = audit["counts"]["expanded_annotated_selected"]
    figure = out / "figures/Figure_3_public_library_annotations.png"
    result = render_scientific_plot(
        "annotated_heatmap",
        views[0].parent,
        figure,
        {
            "row_label": "feature_id",
            "sample_group_bar": True,
            "palette": palette,
            "title": f"Public-library annotated candidates ({n} of {len(selected)})",
        },
    )
    shutil.copy2(comparison / "comparison_audit.json", out / "tables/public_library_comparison.json")
    shutil.copy2(comparison / "selected_annotation_candidates.csv", out / "tables/public_library_candidates.csv")
    shutil.copy2(views[0].parent / "feature_id_annotation_map.csv", out / "tables/public_library_id_map.csv")
    manifest["public_library_comparison"] = {
        "source": str(comparison),
        "audit": audit,
        "figure": str(figure),
        "render_audit": result,
    }
    (out / "publication_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    readme = out / "README.md"
    readme.write_text(
        readme.read_text() + f"\n公开谱库补充：固定原候选与阈值，合并 MASSBANK/MASSBANKEU 正离子匹配后，"
        f"有候选注释的特征由3个增至{n}个；见 [补充热图](figures/Figure_3_public_library_annotations.pdf)。"
        "候选明细和 ID 对照见 tables/public_library_*.csv；此结果不替换原单库基线。\n"
    )
    _package_delivery(out)
    return figure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", required=True)
    parser.add_argument("--metadata-csv", required=True)
    parser.add_argument("--output-root", default=None)
    parser.add_argument("--comparison-dir", default=None, help="Optional existing controlled public-library comparison")
    args = parser.parse_args()
    output_root = args.output_root or Path(args.results_dir).resolve().parent
    out = build_bundle(args.results_dir, args.metadata_csv, output_root)
    if args.comparison_dir:
        attach_comparison(out, args.comparison_dir)


if __name__ == "__main__":
    main()
