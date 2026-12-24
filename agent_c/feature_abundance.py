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
from src.table_contracts import normalize_feature_table, read_table, table_sha256


def _unique_ids(frame: pd.DataFrame, column: str) -> None:
    if column not in frame or frame[column].isna().any():
        raise ValueError(f"Missing {column} identities")
    frame[column] = frame[column].astype(str)
    if frame[column].str.strip().eq("").any() or frame[column].duplicated().any():
        raise ValueError(f"Empty or duplicate {column} identities")


def significant_feature_ids(stats: pd.DataFrame, *, threshold: float = .05) -> list[str]:
    _unique_ids(stats, "feature_id")
    if not {"pvalue", "padj"} <= set(stats):
        raise ValueError("Feature selection requires upstream pvalue and padj")
    probabilities = stats[["pvalue", "padj"]].apply(pd.to_numeric, errors="raise")
    for values in probabilities.values.T:
        if np.isinf(values).any() or not ((values[np.isfinite(values)] >= 0)
                                        & (values[np.isfinite(values)] <= 1)).all():
            raise ValueError("Invalid upstream significance probabilities")
    passing = probabilities.notna().all(axis=1) & (probabilities.padj <= threshold)
    if "significant" in stats:
        flags = stats.significant.astype(str).str.casefold()
        if not flags.isin({"true", "false", "1", "0"}).all():
            raise ValueError("Invalid producer significance flag")
        passing = probabilities.notna().all(axis=1) & flags.isin({"true", "1"})
    ranked = probabilities.loc[passing].assign(feature_id=stats.loc[passing, "feature_id"])
    return ranked.sort_values(["padj", "pvalue", "feature_id"]).feature_id.head(3).tolist()


def receipt_abundance_inputs(root: Path, source: Path, stats: pd.DataFrame) -> tuple:
    from agent_c.b_handoff import bind_artifacts, read_document

    root = Path(root).resolve()
    receipt = read_document(root, "plan_final.json")
    manifest = read_document(root, "artifact_manifest.json")
    calls = bind_artifacts(root, receipt, manifest)
    statistics = source / "differential_feature_table.csv"
    audit = source / "python_callable_result.json"
    matches = [call for _, _, call, files in calls if statistics in files and audit in files]
    if len(matches) != 1:
        raise ValueError("Abundance requires one published statistics table and its producer audit")
    call = matches[0]
    execution = call["effective_parameters"]
    binding = call.get("matrix_input") or {}
    matrix_path = (root / binding.get("path", "")).resolve()
    namespace = execution.get("feature_namespace")
    views = [view for view in manifest["feature_views"] if (root / view["path"]).resolve() == matrix_path]
    if (not any(matrix_path in files for _, _, _, files in calls)
            or len(views) != 1 or not namespace or views[0].get("feature_namespace") != namespace
            or not binding.get("kind") or any(views[0].get(k) != binding.get(k) for k in ("kind", "view_id"))
            or table_sha256(matrix_path) != binding.get("sha256")):
        raise ValueError("Missing, ambiguous or changed published input matrix")
    producer = read_document(source, audit.name)
    evidence = producer.get("meta") or {}
    if (producer.get("tool") != call["tool_name"]
            or producer["result"].get("sha256") != table_sha256(statistics)
            or evidence.get("method") != execution.get("test_method")
            or evidence.get("feature_namespace") != namespace
            or evidence.get("contrast_id") != execution.get("contrast_id")
            or evidence.get("fdr_method") != "fdr_bh"
            or execution.get("fdr_method") != evidence["fdr_method"]
            or evidence.get("transform_applied") not in {"none", "none (input is already-processed matrix)"}):
        raise ValueError("Statistics audit disagrees with the published test or lacks transform evidence")
    samples, labels = execution.get("sample_ids") or [], execution.get("rows") or []
    if (not samples or len(set(samples)) != len(samples) or len(samples) != len(labels)
            or evidence.get("n_samples") != len(samples)
            or any(receipt.get("sample_groups", {}).get(s) != label for s, label in zip(samples, labels))):
        raise ValueError("Statistics receipt disagrees with sample grouping")
    if (not execution.get("test_method") or not execution.get("fdr_method")
            or not execution.get("contrast_id") or any(
                key not in stats or set(stats[key]) != {execution[key]}
                for key in ("test_method", "fdr_method", "contrast_id", "feature_namespace"))):
        raise ValueError("Statistics table disagrees with its execution receipt")
    if "n" not in stats or not stats["n"].eq(len(samples)).all():
        raise ValueError("Statistics table sample count disagrees with the execution receipt")
    matrix, observed = normalize_feature_table(read_table(matrix_path), require_coordinates=False, sample_names=samples)
    if observed != samples:
        raise ValueError("Published matrix sample identities disagree with the receipt")
    matrix = matrix[["feature_id", *samples]]
    meta = pd.DataFrame({"Sample": samples, "AnalysisGroup": labels, "Role": "sample"})
    groups = evidence.get("groups") or [evidence.get("group1"), evidence.get("group2")]
    if set(groups) != set(labels):
        raise ValueError("Statistics audit disagrees with observed groups")
    method = {"group_order": groups, "abundance_view": {"test_transform": "none"},
              "differential_statistics": {"use_fdr": True, "effective_test_method": execution["test_method"],
                                          "bh_family_size": int(np.isfinite(stats.pvalue).sum()),
                                          "comparison_scope": "omnibus" if len(groups) > 2 else "pairwise"}}
    return matrix, meta, method, {"matrix": matrix_path, "execution_receipt": root / "plan_final.json",
                                 "producer_audit": audit, "manifest": root / "artifact_manifest.json"}


def read_abundance_view_audit(output_dir: str | Path) -> dict:
    """Verify a versioned producer bundle without searching for substitute files."""
    root = Path(output_dir).resolve()
    audit_path = root / "method_audit.json"
    method = json.loads(audit_path.read_text(encoding="utf-8"))
    view = method.get("abundance_view")
    if not isinstance(view, dict) or view.get("schema_version") != 1:
        raise ValueError("Versioned abundance_view evidence is unavailable")
    if view.get("producer_id") != str(root):
        raise ValueError("Abundance producer identity mismatch")
    paths = {}
    for key in ("matrix", "role_metadata", "full_statistics"):
        record = view.get(key) or {}
        path = (root / str(record.get("path") or "")).resolve()
        path.relative_to(root)
        if not path.is_file() or table_sha256(path) != record.get("sha256"):
            raise ValueError(f"Abundance source digest mismatch: {key}")
        paths[key] = path
    matrix = pd.read_csv(paths["matrix"], dtype={"feature_id": str})
    stats = pd.read_csv(paths["full_statistics"], dtype={"feature_id": str})
    metadata = pd.read_csv(paths["role_metadata"], dtype=str)
    for frame, column in ((matrix, "feature_id"), (stats, "feature_id"), (metadata, "Sample")):
        if (column not in frame or frame[column].isna().any()
                or frame[column].astype(str).str.strip().eq("").any()
                or frame[column].duplicated().any()):
            raise ValueError(f"Invalid abundance identity: {column}")
    family = stats.feature_id.tolist()
    if set(family) != set(matrix.feature_id) or family != view.get("feature_ids"):
        raise ValueError("Abundance matrix/statistics/audit feature family mismatch")
    if not {"Role", "OriginalGroup", "AnalysisGroup"} <= set(metadata):
        raise ValueError("Abundance role metadata lacks explicit producer roles/groups")
    if not set(metadata.Role) <= {"sample", "qc", "blank"}:
        raise ValueError("Invalid abundance sample role")
    samples = metadata.Sample.tolist()
    if set(matrix.columns) != {"feature_id", *samples, *[c for c in ("mz", "rt_med") if c in matrix]}:
        raise ValueError("Abundance matrix sample scope differs from producer role metadata")
    biological = metadata.loc[metadata.Role == "sample"]
    if biological.Sample.tolist() != view.get("sample_ids"):
        raise ValueError("Abundance biological sample identities differ from audit")
    groups = view.get("group_order") or []
    if (len(groups) < 2 or len(set(groups)) != len(groups)
            or set(groups) != set(biological.AnalysisGroup)):
        raise ValueError("Abundance analysis groups differ from producer audit")
    mapping = view.get("group_mapping") or {}
    expected = metadata.OriginalGroup.map(lambda group: str(mapping.get(group, group)))
    if not expected.equals(metadata.AnalysisGroup):
        raise ValueError("Abundance analysis group mapping differs from producer audit")
    evidence = method.get("differential_statistics") or {}
    if (view.get("test_method") != evidence.get("effective_test_method")
            or view.get("test_scale") != evidence.get("test_scale", "unknown")
            or view.get("test_transform") != (evidence.get("test_transform") or (
                "none" if evidence.get("univariate_backend") == "r_stats"
                else method.get("transform_method", "unknown")))
            or view.get("transform_method") != method.get("transform_method")
            or view.get("matrix_scale") != "untransformed source values"
            or evidence.get("use_fdr") is not True):
        raise ValueError("Abundance method/scale/FDR evidence mismatch")
    if len(groups) > 2 and (evidence.get("effective_test_method") != "one_way_anova"
                           or evidence.get("comparison_scope") != "omnibus"):
        raise ValueError("Audited omnibus test is required for multiple groups")
    for name in ("pvalue", "padj"):
        values = pd.to_numeric(stats[name], errors="raise").to_numpy(dtype=float)
        if np.isinf(values).any() or ((np.isfinite(values)) & ((values < 0) | (values > 1))).any():
            raise ValueError(f"Invalid full-family {name}")
    valid_p = np.isfinite(stats.pvalue.to_numpy(dtype=float))
    if (not np.array_equal(valid_p, np.isfinite(stats.padj.to_numpy(dtype=float)))
            or evidence.get("bh_family_size") != int(valid_p.sum())):
        raise ValueError("Abundance finite BH family disagrees with method audit")
    return {"method": method, "view": view, "paths": paths,
            "matrix": matrix, "metadata": metadata, "statistics": stats}


def prepare_abundance_view(statistics_dir, output_dir, feature_ids: list[str] | None, *,
                           display_transform: str = "none", results_dir: Path | None = None) -> dict:
    """Join one producer's exact matrix, role metadata and full statistics by identity."""
    if feature_ids is not None and (not isinstance(feature_ids, list) or not feature_ids
            or any(not isinstance(x, str) or not x.strip() for x in feature_ids)
            or len(set(feature_ids)) != len(feature_ids)):
        raise ValueError("feature_ids must be a non-empty list of unique exact feature IDs")
    if display_transform not in {"none", "log2p1"}:
        raise ValueError("display_transform must be none or log2p1")
    source, out = Path(statistics_dir).resolve(), Path(output_dir).resolve()
    statistics = source / "differential_feature_table.csv"
    stats = pd.read_csv(statistics, dtype={"feature_id": str, "contrast_id": str, "feature_namespace": str})
    method_path = source / "method_audit.json"
    if method_path.is_file() or results_dir is None:
        method = json.loads(method_path.read_text())
    else:
        matrix, meta, method, paths = receipt_abundance_inputs(results_dir, source, stats)
        paths["statistics"] = statistics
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
    if method_path.is_file() or results_dir is None:
        if matrix_path is None or metadata_path is None:
            raise ValueError("Producer must publish canonical statistical matrix and role metadata")
        paths = {"matrix": matrix_path, "metadata": metadata_path, "statistics": statistics,
                 "method_audit": method_path}
        matrix = pd.read_csv(matrix_path, dtype={"feature_id": str})
        meta = pd.read_csv(metadata_path, dtype=str)
    if bundle and method_path.is_file():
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
    selection = None
    if feature_ids is None:
        threshold = float(evidence.get("padj_threshold", .05))
        feature_ids = significant_feature_ids(stats, threshold=threshold)
        selection = {"selection_file": str(paths["statistics"]), "padj_threshold": threshold,
                     "statistics_sha256": table_sha256(paths["statistics"])}
        if not feature_ids:
            return {"status": "not_applicable", "audit": selection,
                    "reason": "No significant features in the bound upstream statistics table."}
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
        "sources": {k: {"path": str(v), "sha256": table_sha256(v)}
                    for k, v in paths.items()},
        "identification": "Input feature labels; identification not re-established",
        "role_scope": "Role=sample; QC/blank excluded",
        "attribute_columns_excluded": [c for c in ("mz", "rt_med") if c in matrix.columns],
    }
    if selection:
        audit["automatic_selection"] = selection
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
                 linespacing=2.4, color="#555555")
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
