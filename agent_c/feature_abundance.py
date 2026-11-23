"""Sample-level abundance views from a single audited statistics producer.

No model fitting, hypothesis tests, multiple-testing correction or VIP filtering.
CLI: python -m agent_c.feature_abundance --statistics-dir DIR --feature-ids ID ...
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from agent_c.plotting import plot_language as pl
from agent_c.plotting.plot_fonts import configure_matplotlib_cjk
from agent_c.plotting.plot_theme import semantic_color_map


def _unique_ids(frame: pd.DataFrame, column: str) -> None:
    if column not in frame or frame[column].isna().any():
        raise ValueError(f"Missing {column} identities")
    frame[column] = frame[column].astype(str)
    if frame[column].str.strip().eq("").any() or frame[column].duplicated().any():
        raise ValueError(f"Empty or duplicate {column} identities")


def prepare_abundance_view(statistics_dir, output_dir, feature_ids: list[str], *,
                           display_transform: str = "none") -> dict:
    """Join one producer's exact matrix, role metadata and full statistics by identity."""
    if (not isinstance(feature_ids, list) or not feature_ids
            or any(not isinstance(x, str) or not x.strip() for x in feature_ids)
            or len(set(feature_ids)) != len(feature_ids)):
        raise ValueError("feature_ids must be a non-empty list of unique exact feature IDs")
    if display_transform not in {"none", "log2p1"}:
        raise ValueError("display_transform must be none or log2p1")
    source, out = Path(statistics_dir).resolve(), Path(output_dir).resolve()
    method = json.loads((source / "method_audit.json").read_text())
    bundle = method.get("abundance_view") or {}
    matrix_path = next((source / value for value in (
        "_provenance/statistical_input_features.csv",
        "_canonical_inputs/statistical_input_features.csv",
    ) if (source / value).is_file()), None)
    metadata_path = next((source / value for value in (
        "_ropls_inputs/ropls_metadata.csv",
        "_provenance/statistical_input_metadata.csv",
        "_canonical_inputs/statistical_input_metadata.csv",
    ) if (source / value).is_file()), None)
    if matrix_path is None or metadata_path is None:
        raise ValueError("Producer must publish canonical statistical matrix and role metadata")
    paths = {
        "matrix": matrix_path,
        "metadata": metadata_path,
        "statistics": source / "differential_feature_table.csv",
        "method_audit": source / "method_audit.json",
    }
    matrix = pd.read_csv(paths["matrix"], dtype={"feature_id": str})
    meta = pd.read_csv(paths["metadata"], dtype=str)
    stats = pd.read_csv(paths["statistics"], dtype={"feature_id": str})
    if bundle:
        from agent_c.compat.measurement_provenance import read_abundance_view_audit
        verified = read_abundance_view_audit(source)
        paths["matrix"] = verified["paths"]["matrix"]
        paths["metadata"] = verified["paths"]["role_metadata"]
        paths["statistics"] = verified["paths"]["full_statistics"]
        matrix = verified["matrix"]
        meta = verified["metadata"]
        stats = verified["statistics"]
    evidence = method.get("differential_statistics") or {}
    if evidence.get("use_fdr") is not True or not evidence.get("effective_test_method"):
        raise ValueError("Audited upstream FDR statistics and test method are required")
    test_transform = str(bundle.get("test_transform") or evidence.get("test_transform")
                         or method.get("transform_method") or "unknown")
    for frame, column in [(matrix, "feature_id"), (stats, "feature_id"), (meta, "Sample")]:
        _unique_ids(frame, column)
    if "Role" not in meta:
        meta["Role"] = "sample"
    group_col = "AnalysisGroup" if "AnalysisGroup" in meta else "Group"
    if group_col not in meta:
        raise ValueError("Role metadata needs AnalysisGroup or Group")
    meta["Role"] = meta["Role"].astype(str).str.strip().str.casefold()
    meta["AnalysisGroup"] = meta[group_col].astype(str).str.strip()
    if meta["AnalysisGroup"].eq("").any():
        raise ValueError("Every producer sample needs a non-empty analysis group")
    biological = meta.loc[meta.Role == "sample"].copy()
    if biological.empty:
        raise ValueError("Producer role metadata has no biological samples")
    groups = [str(g) for g in (bundle.get("group_order") or method.get("group_order") or method.get("model_group_order") or []) if str(g).strip()]
    if not groups:
        audited_pair = [evidence.get("group1"), evidence.get("group2")]
        if len(audited_pair) == 2 and all(isinstance(g, str) and g.strip() for g in audited_pair):
            groups = audited_pair
        else:
            groups = list(dict.fromkeys(biological.AnalysisGroup.tolist()))
    if len(groups) < 2 or len(set(groups)) != len(groups):
        raise ValueError("Producer must publish at least two unique analysis groups")
    scope = "omnibus" if len(groups) > 2 else "pairwise"
    if scope == "omnibus" and not method.get("abundance_view"):
        raise ValueError("Multi-group abundance requires a versioned producer abundance_view bundle")
    if not bundle and test_transform != "none":
        raise ValueError("Legacy abundance requires audited transform_method=none")
    if scope == "omnibus" and evidence.get("comparison_scope") not in {"omnibus", "overall", "multi_group"}:
        raise ValueError("Multi-group abundance requires audited omnibus comparison scope")
    audited_groups = [evidence.get("group1"), evidence.get("group2")]
    if scope == "pairwise" and all(isinstance(g, str) and g for g in audited_groups):
        if set(audited_groups) != set(groups):
            raise ValueError("Canonical metadata groups disagree with the audited comparison")
    valid_p = pd.to_numeric(stats["pvalue"], errors="coerce") if "pvalue" in stats else pd.Series(dtype=float)
    family_size = int(np.isfinite(valid_p.to_numpy(dtype=float)).sum())
    audited_family = evidence.get("bh_family_size")
    if set(matrix.feature_id) != set(stats.feature_id) or audited_family != family_size:
        raise ValueError("Statistics, matrix feature identities and BH family size disagree")
    sample_columns = [c for c in matrix if c not in {"feature_id", "mz", "rt_med"}]
    if set(sample_columns) != set(meta.Sample):
        raise ValueError("Canonical matrix and metadata sample identities must match exactly")
    missing = set(feature_ids) - set(matrix.feature_id)
    if missing:
        raise ValueError(f"Requested features are absent: {sorted(missing)}")
    for col in ("pvalue", "padj"):
        if col not in stats:
            raise ValueError(f"Missing upstream statistic {col}")
        values = pd.to_numeric(stats[col], errors="raise")
        finite = np.isfinite(values)
        if np.isinf(values).any() or not values[finite].between(0, 1).all():
            raise ValueError(f"Invalid upstream {col}")
        chosen = stats.set_index("feature_id").loc[feature_ids, col]
        if not np.isfinite(pd.to_numeric(chosen, errors="raise")).all():
            raise ValueError(f"Selected features have unavailable upstream {col}")
    selected = matrix.set_index("feature_id").loc[feature_ids, sample_columns].apply(pd.to_numeric, errors="raise")
    if not np.isfinite(selected.to_numpy()).all():
        raise ValueError("Non-finite selected sample abundance; no imputation or point removal is performed")
    ordered_samples = [s for group in groups for s in sorted(biological.loc[biological.AnalysisGroup == group, "Sample"])]
    if not ordered_samples:
        raise ValueError("Producer group order has no biological samples")
    selected = selected[ordered_samples]
    if display_transform == "log2p1":
        if (selected.to_numpy(dtype=float) < 0).any():
            raise ValueError("log2p1 display transform requires non-negative input abundance")
        selected = np.log2(selected + 1.0)
    long = selected.rename_axis("feature_id").reset_index().melt(
        id_vars="feature_id", var_name="Sample", value_name="abundance")
    long = long.merge(biological[["Sample", "AnalysisGroup"]], on="Sample", validate="many_to_one", sort=False)
    long = long.rename(columns={"AnalysisGroup": "Group"})
    chosen_stats = stats.set_index("feature_id").loc[feature_ids].reset_index()
    summaries = []
    for feature in feature_ids:
        for group in groups:
            vals = long.loc[(long.feature_id == feature) & (long.Group == group), "abundance"]
            summaries.append({"feature_id": feature, "Group": group, "n": len(vals),
                              "mean": float(vals.mean()), "median": float(vals.median()),
                              "q1": float(vals.quantile(.25)), "q3": float(vals.quantile(.75))})
    audit = {
        "selection_file": str(paths["statistics"]), "feature_ids": feature_ids,
        "group_order": groups, "n_samples": len(biological), "n_input_samples": len(meta), "n_points": len(long),
        "group_counts": {g: int((biological.AnalysisGroup == g).sum()) for g in groups},
        "bh_family_size": int(audited_family if audited_family is not None else family_size),
        "test_method": evidence["effective_test_method"], "comparison_scope": scope,
        "test_transform": test_transform, "test_scale": evidence.get("test_scale", "unknown"),
        "statistics_recomputed": False, "vip_filter_applied": False,
        "value_transform": display_transform,
        "value_label": "log2(input abundance + 1)" if display_transform == "log2p1" else "Input abundance (provided scale)",
        "sources": {k: {"path": str(v), "sha256": hashlib.sha256(v.read_bytes()).hexdigest()}
                    for k, v in paths.items()},
        "identification": "Input feature labels; identification not re-established",
        "role_scope": "Role=sample; QC/blank excluded",
        "attribute_columns_excluded": [c for c in ("mz", "rt_med") if c in matrix.columns],
    }
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, frame in [("sample_abundance.csv", long), ("abundance_statistics.csv", chosen_stats),
                        ("abundance_group_summary.csv", pd.DataFrame(summaries))]:
        frame.to_csv(out / name, index=False)
        files[name] = str(out / name)
    (out / "data_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2))
    return {"data_files": files, "audit": audit}


def render_feature_abundance(data_dir: Path, output_path: Path, config: dict) -> dict:
    """Boxes show IQR and 1.5-IQR whiskers; every sample appears exactly once."""
    from agent_c.scientific_plots import _finalize, _panel_alignment_audit, _save_figure

    configure_matplotlib_cjk()
    data_dir = Path(data_dir)
    language = pl.language_of(config)
    default_title = pl.text("feature_abundance_default_title", language)
    title_audit = pl.title_audit(
        "feature_abundance", config.get("title"), language, default=default_title
    )
    title = str(title_audit["rendered"])
    audit = json.loads((data_dir / "data_audit.json").read_text())
    points = pd.read_csv(data_dir / "sample_abundance.csv", dtype={"feature_id": str, "Sample": str, "Group": str})
    stats = pd.read_csv(data_dir / "abundance_statistics.csv", dtype={"feature_id": str}).set_index("feature_id")
    features = config.get("feature_ids", audit["feature_ids"])
    if not features or len(set(features)) != len(features) or not set(features) <= set(audit["feature_ids"]):
        raise ValueError("Rendered features must be a unique non-empty subset of the prepared view")
    groups = audit["group_order"]
    if points.duplicated(["feature_id", "Sample"]).any() or not np.isfinite(points.abundance).all():
        raise ValueError("Invalid sample points in abundance view")
    palette = semantic_color_map(groups, palette=config.get("palette"), semantic_order=groups)
    columns = min(3, len(features))
    rows = math.ceil(len(features) / columns)
    figsize = config.get("figure_size", [3.8 * columns, 4.5 * rows + .7])
    panel_records = []
    with matplotlib.rc_context({"font.size": 10, "axes.titlesize": 11, "axes.labelsize": 10}):
        fig, axes = plt.subplots(rows, columns, figsize=figsize, squeeze=False)
        for index, feature in enumerate(features):
            ax = axes.flat[index]
            ax.set_gid(f"panel_{index + 1}")
            observed = points.loc[points.feature_id == feature]
            for position, group in enumerate(groups):
                frame = observed.loc[observed.Group == group].sort_values("Sample")
                if len(frame) != audit["group_counts"][group]:
                    raise ValueError("Sample count changed after view preparation")
                vals = frame.abundance.to_numpy()
                ax.boxplot([vals], positions=[position], widths=.48, patch_artist=True,
                           showfliers=False, whis=1.5,
                           boxprops={"facecolor": palette[group], "alpha": .24, "edgecolor": palette[group]},
                           medianprops={"color": "#222222", "linewidth": 1.4},
                           whiskerprops={"color": "#666666"}, capprops={"color": "#666666"})
                # Stable per-sample jitter, independent of input row order and panel selection.
                jitter = np.array([int(hashlib.sha256(s.encode()).hexdigest()[:8], 16) / 0xffffffff
                                   for s in frame.Sample]) * .28 - .14
                ax.scatter(position + jitter, vals, s=25, color=palette[group],
                           edgecolors="white", linewidths=.4, alpha=.85, zorder=3)
            q = float(stats.loc[feature, "padj"])
            panel_title = "\n".join(textwrap.wrap(feature, 27, break_long_words=False, break_on_hyphens=True))
            q_label = "Omnibus BH q" if audit.get("comparison_scope") == "omnibus" else "BH q"
            ax.set_title(f"{chr(65 + index)}  {panel_title}\n{q_label} = {q:.3g}", loc="left", pad=12)
            ax.set_xticks(range(len(groups)), [f"{g}\n(n={audit['group_counts'][g]})" for g in groups])
            ax.set_ylabel(pl.axis_text(audit["value_label"], language))
            ax.spines[["top", "right"]].set_visible(False)
            ax.grid(axis="y", color="#eeeeee", zorder=0)
            ax.margins(y=.13)
            panel_records.append({"feature_id": feature, "padj": q, "n_points": len(observed)})
        for ax in list(axes.flat)[len(features):]:
            ax.set_visible(False)
        fig.suptitle(title, fontsize=13, fontweight="bold", y=.98)
        footnote = pl.text(
            "input_abundance_footnote",
            language,
            method=audit["test_method"],
            family=audit["bh_family_size"],
        )
        if audit.get("comparison_scope") == "omnibus":
            footnote += (" Overall group test; not pairwise comparisons."
                         if language == "en" else " 总体组间检验；非两两比较。")
        fig.text(.5, .02, footnote, ha="center", va="bottom", fontsize=8,
                 linespacing=2.4 if language == "zh" else 1.2, color="#555555")
        fig.tight_layout(rect=(0, .13, 1, .90), w_pad=2)
        layout, alignment = _panel_alignment_audit(fig, list(axes.flat)[:len(features)])
        png, svg, pdf = _save_figure(fig, Path(output_path).with_suffix(".png"))
    semantic = {**audit, "feature_ids": features, "n_points": sum(p["n_points"] for p in panel_records),
                "panels": panel_records, "palette": palette, "layout_manifest": layout,
                "panel_alignment": alignment, "box_definition": "median, IQR, 1.5-IQR whiskers",
                "scatter": "all samples, stable identity-based horizontal jitter",
                "language": language, "title": title, "title_audit": title_audit}
    facts = [f"{len(features)} selected features; {audit['n_samples']} samples per feature; all points shown.",
             f"{audit['test_method']}; BH family size={audit['bh_family_size']}; original q-values retained.",
             "Feature selection is explicit; no VIP filter or statistical recomputation."]
    if audit.get("comparison_scope") == "omnibus":
        facts.append("Omnibus BH q: overall group test, not pairwise comparisons.")
    limitations = [audit["identification"], "Association does not establish a microbial source or a causal mechanism."]
    return _finalize("feature_abundance", Path(png), svg, facts, limitations, semantic, pdf)


def main() -> None:
    from agent_c.scientific_plots import render_scientific_plot
    from src.run_directories import create_run_directory

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--statistics-dir", type=Path, required=True)
    parser.add_argument("--feature-ids", nargs="+", required=True)
    parser.add_argument("--output-root", type=Path, default=Path(__file__).resolve().parents[1] / "outputspace")
    args = parser.parse_args()
    out = create_run_directory(args.output_root)
    view = out / "abundance_data"
    prepared = prepare_abundance_view(args.statistics_dir, view, args.feature_ids)
    config = {"feature_ids": args.feature_ids, "title": "Selected metabolite abundance"}
    outputs = [render_scientific_plot("feature_abundance", view, out / "feature_abundance.png", config)]
    for index, feature in enumerate(args.feature_ids, 1):
        outputs.append(render_scientific_plot("feature_abundance", view, out / f"feature_{index:02d}.png",
            {"feature_ids": [feature], "title": "Sample-level abundance"}))
    manifest = {"source_statistics_dir": str(args.statistics_dir.resolve()), "prepared": prepared,
                "config": config, "figures": outputs}
    (out / "abundance_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    stats = pd.read_csv(view / "abundance_statistics.csv")
    caption = ["# Sample-level abundance", "", "Boxplots overlaid with every sample; independent panel scales.",
               f"Existing {prepared['audit']['test_method']} statistics; BH correction across "
               f"{prepared['audit']['bh_family_size']} features. No VIP filter, rescaling or statistical recomputation.", ""]
    for row in stats.itertuples():
        caption.append(f"- {row.feature_id}: BH q={row.padj:.6g}")
    caption.extend(["", "Input labels are inherited; identification and microbial origin are not re-established.",
                    "", f"Source statistics: {args.statistics_dir.resolve()}"])
    (out / "README.md").write_text("\n".join(caption) + "\n")
    print(out)


if __name__ == "__main__":
    main()
