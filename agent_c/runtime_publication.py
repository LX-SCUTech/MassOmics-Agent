"""Deterministic publication exporter for the *current* Agent C run.

``export_publication(figures, output_dir, metadata_csv)`` consumes the actual
render dictionaries produced by ``agent_c.figure_pipeline.render_jobs`` and
packages only what was rendered in this call under ``<output_dir>/publication``:

* ``index.html``             - escaped figure cards with captions/facts/pages
* ``Scientific_figures.pdf`` - merged vector panels (when a PDF backend exists)
* ``publication_figures.zip``- exactly the files copied/generated in this call
* ``publication_manifest.json`` - provenance, counts, limitations

Rendered artifacts are copied, never moved; source data directories are never
modified and unrelated files are never pulled in.

Stable returned/manifest keys::

    status, reason, output_dir, index, index_html, pdf, zip, manifest,
    figures, data_files, pages, composite, counts, limitations,
    missing_formats, zip_entries
"""

from __future__ import annotations

import hashlib
import html
import json
import math
import re
import shutil
import zipfile
from pathlib import Path

RENDERED_STATUSES = {"rendered", "copied_existing"}
SCIENTIFIC_TYPES = {"hca_dendrogram", "annotated_heatmap", "annotated_network", "chemical_class_bar"}
DATA_SUFFIXES = {".csv", ".tsv", ".json"}
COMPOSITE_BASES = ("Figure_1_publication_overview", "Figure_2_candidate_heatmap")
COMPOSITE_CAPTION = (
    "Composite statistical overview rendered from this run's validated data views. "
    "Descriptive score contours and displayed-subset clustering only; no refitting."
)
FALLBACK_PALETTE = ["#149A77", "#4275B5", "#C84949", "#DEA62C", "#42AFC2", "#946BA7", "#7A5CA8", "#5A8A5A"]

# Explicit allow-list of scientific-view tables; avoids copying unrelated files.
BASE_VIEW_FILES = {"data_audit.json"}
TYPE_VIEW_FILES = {
    "annotated_heatmap": {
        "annotated_abundance.csv",
        "feature_annotations.csv",
        "sample_annotations.csv",
        "feature_id_annotation_map.csv",
    },
    "hca_dendrogram": {"hca_linkage.csv", "hca_samples.csv"},
    "annotated_network": {"network_nodes.csv", "network_edges.csv", "network_layout.csv", "node_annotations.csv"},
    "chemical_class_bar": {"chemical_class_counts.csv", "chemical_classes.csv"},
}
DECLARED_DATA_KEYS = ("selection_file", "input", "sources", "source_files", "data_files", "files", "outputs")


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _abs(path) -> str:
    return str(Path(path).resolve())


def _sha256(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _slugify(value, fallback: str = "figure") -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip()).strip("._-")
    return (text or fallback)[:80]


def _unique_name(used: set, candidate: str) -> str:
    stem, dot, ext = candidate.rpartition(".")
    if dot:
        base, suffix = stem, "." + ext
    else:
        base, suffix = candidate, ""
    name = candidate
    counter = 2
    while name in used:
        name = f"{base}_{counter}{suffix}"
        counter += 1
    used.add(name)
    return name


def _iso(path) -> str:
    return Path(path).as_posix()


# ---------------------------------------------------------------------------
# figure / audit introspection
# ---------------------------------------------------------------------------
def _is_packaged(fig: dict) -> bool:
    if str(fig.get("status") or "") not in RENDERED_STATUSES:
        return False
    png = fig.get("png")
    return bool(png) and Path(png).is_file()


def _data_dir(fig: dict):
    value = fig.get("data_dir")
    if not value:
        return None
    path = Path(value)
    return path if path.is_dir() else None


def _semantic_audit(fig: dict) -> dict:
    value = fig.get("semantic_audit")
    return value if isinstance(value, dict) else {}


def _outputs(fig: dict) -> dict:
    value = _semantic_audit(fig).get("outputs")
    return value if isinstance(value, dict) else {}


def _data_audit(fig: dict) -> dict:
    value = _semantic_audit(fig).get("data_audit")
    if isinstance(value, dict) and value:
        return value
    directory = _data_dir(fig)
    if directory and (directory / "data_audit.json").is_file():
        try:
            loaded = json.loads((directory / "data_audit.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return loaded if isinstance(loaded, dict) else {}
    return {}


def _hint(fig: dict) -> dict:
    value = fig.get("plot_config_hint")
    return value if isinstance(value, dict) else {}


def _plot_config(fig: dict) -> dict:
    """Read the plot config actually stored beside the rendered PNG."""
    png = fig.get("png")
    if not png:
        return {}
    path = Path(png).with_suffix(".plot_config.json")
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _setting_values(fig: dict, key: str) -> list:
    values = []
    for source in (_data_audit(fig), _hint(fig), _plot_config(fig), _semantic_audit(fig)):
        if isinstance(source, dict) and source.get(key) is not None:
            values.append(source.get(key))
    return values


def _setting(fig: dict, key: str, default=None):
    values = _setting_values(fig, key)
    return values[0] if values else default


def _provenance(fig: dict):
    for key in ("results_dir", "source_run", "analysis_dir", "analysis_provenance", "stats_dir"):
        value = _setting(fig, key)
        if value:
            return str(value)
    return None


def _figure_pdf(fig: dict):
    png = Path(fig["png"]) if fig.get("png") else None
    quality = fig.get("quality") if isinstance(fig.get("quality"), dict) else {}
    candidates = [quality.get("pdf")]
    if png is not None:
        candidates.append(png.with_suffix(".pdf"))
    candidates.append(_outputs(fig).get("pdf"))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def _declared_pages(fig: dict) -> list:
    """Parse the real scientific finalize audit page records.

    Primary shape: ``semantic_audit.outputs.pages = [{page, n_rows,
    feature_ids, outputs:{png, svg, pdf}}, ...]``.

    Fallback shape: ``semantic_audit.semantic_audit.pagination.pages``.
    Returns structured records; no filesystem globbing is used.
    """
    audit = _semantic_audit(fig)
    raw = None
    outputs = audit.get("outputs")
    if isinstance(outputs, dict):
        raw = outputs.get("pages")
    if not raw:
        nested = audit.get("semantic_audit")
        if isinstance(nested, dict):
            pagination = nested.get("pagination")
            if isinstance(pagination, dict):
                raw = pagination.get("pages")
    if not isinstance(raw, (list, tuple)):
        return []

    records = []
    for index, item in enumerate(raw, start=1):
        if isinstance(item, dict):
            formats = {}
            raw_outputs = item.get("outputs")
            if isinstance(raw_outputs, dict):
                for ext in ("png", "svg", "pdf"):
                    value = raw_outputs.get(ext)
                    formats[ext] = str(value) if value else None
            records.append(
                {
                    "page": item.get("page", index),
                    "n_rows": item.get("n_rows"),
                    "feature_ids": [str(x) for x in (item.get("feature_ids") or [])],
                    "formats": formats,
                    "structured": True,
                }
            )
        elif item:
            # Legacy plain path: only a PDF can be assumed.
            records.append(
                {
                    "page": index,
                    "n_rows": None,
                    "feature_ids": [],
                    "formats": {"pdf": str(item), "png": None, "svg": None},
                    "structured": False,
                }
            )
    return records


def _declared_path(fig: dict, value):
    """Resolve a declared artifact path, tolerating a path relative to data_dir."""
    if not value:
        return None
    path = Path(str(value))
    if path.is_file():
        return path
    directory = _data_dir(fig)
    if directory is not None and not path.is_absolute():
        candidate = directory / path
        if candidate.is_file():
            return candidate
    return None


def _declared_data_names(fig: dict) -> set:
    names = set(TYPE_VIEW_FILES.get(str(fig.get("plot_type")), set())) | set(BASE_VIEW_FILES)
    for key in DECLARED_DATA_KEYS:
        for value in _setting_values(fig, key):
            if isinstance(value, str):
                items = [value]
            elif isinstance(value, dict):
                items = list(value.values())
            elif isinstance(value, (list, tuple)):
                items = list(value)
            else:
                items = []
            for item in items:
                if isinstance(item, str) and Path(item).suffix.lower() in DATA_SUFFIXES:
                    names.add(Path(item).name)
    return names


def _samples_csv(path) -> set:
    import pandas as pd

    frame = pd.read_csv(path, dtype=str)
    for column in ("Sample", "sample", "File Name", "filename"):
        if column in frame.columns:
            return {str(v) for v in frame[column].dropna()}
    return {str(v) for v in frame.iloc[:, 0].dropna()}


def _is_all_selected_vip(fig: dict) -> bool:
    """Compatibility name: eligible declared VIP-only or joint complete view."""
    if str(fig.get("plot_type")) != "annotated_heatmap":
        return False
    scopes = [str(v).strip().lower() for v in _setting_values(fig, "annotation_scope")]
    selections = [str(v).strip().lower() for v in _setting_values(fig, "selection")]
    if not scopes or any(scope != "all_selected" for scope in scopes):
        return False
    if not selections or any(selection not in {"vip_only", "joint"} for selection in selections) or len(set(selections)) != 1:
        return False
    return True


# ---------------------------------------------------------------------------
# composite prerequisites
# ---------------------------------------------------------------------------
def _same_source(pca_fig: dict, pls_fig: dict, pca_dir, pls_dir) -> bool:
    if pca_dir.resolve() == pls_dir.resolve():
        return True
    pca_prov, pls_prov = _provenance(pca_fig), _provenance(pls_fig)
    return bool(pca_prov and pca_prov == pls_prov)


def _selection_file_ok(heat_fig: dict, pls_dir) -> bool:
    values = _setting_values(heat_fig, "selection_file")
    if not values:
        return False
    selection = str(_setting(heat_fig, "selection") or "")
    filename = {"vip_only": "vip_selected_features.csv", "joint": "statistical_analysis_simca_differential.csv"}.get(selection)
    if filename is None:
        return False
    expected = (pls_dir / filename).resolve()
    for value in values:
        declared = Path(str(value))
        if declared.is_absolute():
            if declared.resolve() != expected:
                return False
        else:
            if (pls_dir / declared).resolve() != expected:
                return False
    return expected.is_file()


def _selection_path(heat_fig: dict, pls_dir) -> Path:
    value = Path(str(_setting(heat_fig, "selection_file")))
    return value if value.is_absolute() else pls_dir / value


def _hca_input_ok(hca_fig: dict, pca_dir) -> bool:
    values = _setting_values(hca_fig, "input")
    if not values:
        return False
    declared = Path(str(values[0]))
    resolved = declared.resolve() if declared.is_absolute() else (pca_dir / declared)
    if not resolved.is_file():
        return False
    return resolved.resolve() == (pca_dir / "pca_scores.csv").resolve()


def _threshold_ok(heat_fig: dict):
    values = _setting_values(heat_fig, "vip_threshold")
    if not values:
        return True, None
    thresholds = []
    for value in values:
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return False, f"heatmap vip_threshold {value!r} is not numeric"
        if not math.isfinite(numeric) or numeric <= 0:
            return False, "vip_threshold must be a finite positive value"
        thresholds.append(numeric)
    if any(abs(value - thresholds[0]) > 1e-9 for value in thresholds):
        return False, "conflicting vip_threshold declarations"
    return True, None


def _select_composite_sources(rendered: list) -> dict:
    pca = [f for f in rendered if str(f.get("plot_type")) == "pca"]
    pls = [f for f in rendered if str(f.get("plot_type")) == "plsda"]
    hca = [f for f in rendered if str(f.get("plot_type")) == "hca_dendrogram"]
    heat = [f for f in rendered if _is_all_selected_vip(f)]

    problems = []
    if len(pca) != 1:
        problems.append(f"need exactly one PCA figure, found {len(pca)}")
    if len(pls) != 1:
        problems.append(f"need exactly one PLS-DA figure, found {len(pls)}")
    if len(hca) != 1:
        problems.append(f"need exactly one HCA dendrogram, found {len(hca)}")
    if len(heat) != 1:
        problems.append(f"need exactly one annotated_heatmap with selection=vip_only or joint, found {len(heat)}")
    if problems:
        return {"status": "not_applicable", "reason": "; ".join(problems)}

    for figure in (pca[0], pls[0]):
        config = _plot_config(figure)
        if config.get("publication_style") is False:
            return {"status": "not_applicable", "reason": "publication_style was explicitly disabled"}
        if config.get("components", [1, 2]) != [1, 2]:
            return {"status": "not_applicable", "reason": "score components differ from the overview's PC1/PC2"}

    dirs = {"pca": _data_dir(pca[0]), "pls": _data_dir(pls[0]), "hca": _data_dir(hca[0]), "heat": _data_dir(heat[0])}
    for label, directory in (
        ("PCA", dirs["pca"]),
        ("PLS-DA", dirs["pls"]),
        ("HCA", dirs["hca"]),
        ("VIP heatmap", dirs["heat"]),
    ):
        if directory is None:
            problems.append(f"{label} figure has no readable data_dir")
    if problems:
        return {"status": "not_applicable", "reason": "; ".join(problems)}

    required = {
        "pca": ["pca_scores.csv"],
        "pls": ["plsda_scores.csv", "plsda_permutation.csv", "plsda_metrics.csv"],
        "hca": ["hca_linkage.csv", "hca_samples.csv"],
        "heat": ["annotated_abundance.csv", "feature_annotations.csv", "sample_annotations.csv"],
    }
    for key, names in required.items():
        missing = [n for n in names if not (dirs[key] / n).is_file()]
        if missing:
            problems.append(f"{key} data_dir {dirs[key]} missing {', '.join(missing)}")
    if problems:
        return {"status": "not_applicable", "reason": "; ".join(problems)}

    if not _same_source(pca[0], pls[0], dirs["pca"], dirs["pls"]):
        problems.append(
            "PCA and PLS-DA figures do not share the same analysis source (data_dir or recorded analysis provenance)"
        )
    if not _selection_file_ok(heat[0], dirs["pls"]):
        problems.append(
            "heatmap data_audit.selection_file does not resolve to the declared VIP-only/joint table in the chosen PLS data_dir"
        )
    if not _hca_input_ok(hca[0], dirs["pca"]):
        problems.append("HCA data_audit.input does not resolve inside the chosen PCA data_dir")
    hca_components = str(_setting(hca[0], "components_used") or "").strip().lower()
    hca_method = str(_setting(hca[0], "method") or "").strip().lower()
    hca_metric = str(_setting(hca[0], "metric") or "").strip().lower()
    if not hca_components.isdigit() or int(hca_components) < 1 or not hca_method or not hca_metric:
        problems.append("HCA must declare positive components_used, method and metric for its caption")
    heat_transform = str(_setting(heat[0], "transform") or "").strip().lower()
    heat_row_scale = str(_setting(heat[0], "row_scale") or "").strip().lower()
    if (heat_transform, heat_row_scale) != ("log2p1", "zscore"):
        problems.append(
            "heatmap must declare transform=log2p1 and row_scale=zscore to match the reused renderer's caption"
        )
    threshold_ok, threshold_reason = _threshold_ok(heat[0])
    if not threshold_ok:
        problems.append(threshold_reason)
    if problems:
        return {"status": "not_applicable", "reason": "; ".join(problems)}

    try:
        heat_samples = _samples_csv(dirs["heat"] / "sample_annotations.csv")
        pls_samples = _samples_csv(dirs["pls"] / "plsda_scores.csv")
        hca_samples = _samples_csv(dirs["hca"] / "hca_samples.csv")
        pca_samples = _samples_csv(dirs["pca"] / "pca_scores.csv")
    except Exception as exc:  # pragma: no cover - defensive
        return {"status": "not_applicable", "reason": f"could not read score/sample tables: {exc}"}
    if not heat_samples or not pls_samples or not hca_samples or not pca_samples:
        return {"status": "not_applicable", "reason": "empty sample scope in composite sources"}
    if heat_samples != pls_samples:
        return {
            "status": "not_applicable",
            "reason": "VIP heatmap biological sample scope differs from the PLS-DA scope",
        }
    if heat_samples != hca_samples:
        return {"status": "not_applicable", "reason": "HCA sample scope differs from the VIP heatmap scope"}
    if not heat_samples.issubset(pca_samples):
        return {"status": "not_applicable", "reason": "VIP heatmap samples are not a subset of the PCA sample scope"}

    return {
        "status": "ok",
        "figures": {"pca": pca[0], "pls": pls[0], "hca": hca[0], "heat": heat[0]},
        "dirs": dirs,
        "samples": sorted(heat_samples),
    }


def _composite_palette(figures: list, groups: dict) -> dict:
    needed = {str(g) for g in groups.values()}
    palette: dict = {}
    for fig in figures:
        stored = _plot_config(fig).get("palette")
        if isinstance(stored, dict):
            palette.update({str(k): str(v) for k, v in stored.items()})
    if needed <= set(palette):
        return palette
    try:
        from agent_c.plotting.plot_theme import DEFAULT_PALETTE

        pool = list(DEFAULT_PALETTE)
    except Exception:
        pool = list(FALLBACK_PALETTE)
    if not pool:
        pool = list(FALLBACK_PALETTE)
    for i, group in enumerate(sorted(needed - set(palette))):
        palette[group] = pool[i % len(pool)]
    return palette


def _scores_loader():
    """Lazy import point for the shared score reader (patchable in tests)."""
    from agent_c.plotting.plot_renderer import load_scores_and_groups

    return load_scores_and_groups


def _composite_renderer():
    """Lazy import point for the five-panel renderer (patchable in tests)."""
    from agent_c.publication_bundle import render_statistical_figures

    return render_statistical_figures


def _export_composite(rendered: list, figures_dir: Path, metadata_csv, *, language="en") -> dict:
    selected = _select_composite_sources(rendered)
    if selected.get("status") != "ok":
        return {
            "status": selected.get("status", "not_applicable"),
            "reason": selected.get("reason"),
            "outputs": [],
            "sources": {},
        }

    import pandas as pd

    dirs = selected["dirs"]
    try:
        matrix = pd.read_csv(dirs["heat"] / "annotated_abundance.csv", dtype={"feature_id": str}).set_index(
            "feature_id"
        )
    except Exception as exc:
        return {
            "status": "not_applicable",
            "reason": f"cannot read annotated abundance matrix: {exc}",
            "outputs": [],
            "sources": {},
        }
    if len(matrix) == 0:
        return {
            "status": "skipped",
            "reason": "all_selected heatmap contains zero selected features",
            "outputs": [],
            "sources": {},
        }
    try:
        table = pd.read_csv(_selection_path(selected["figures"]["heat"], dirs["pls"]), dtype={"feature_id": str})
        expected_ids = table["feature_id"].astype(str)
        if expected_ids.duplicated().any() or matrix.index.duplicated().any() or set(matrix.index) != set(expected_ids):
            raise ValueError("heatmap feature IDs differ from the declared complete selection")
    except (OSError, ValueError, KeyError) as exc:
        return {"status": "not_applicable", "reason": str(exc), "outputs": [], "sources": {}}

    try:
        annotations = pd.read_csv(dirs["heat"] / "feature_annotations.csv", dtype={"feature_id": str})
        samples = pd.read_csv(dirs["heat"] / "sample_annotations.csv", dtype=str)
        perm = pd.read_csv(dirs["pls"] / "plsda_permutation.csv")
        metrics = pd.read_csv(dirs["pls"] / "plsda_metrics.csv")
        hca_samples = pd.read_csv(dirs["hca"] / "hca_samples.csv")
        tree = pd.read_csv(dirs["hca"] / "hca_linkage.csv").to_numpy(float)
    except Exception as exc:
        return {
            "status": "not_applicable",
            "reason": f"cannot read composite source tables: {exc}",
            "outputs": [],
            "sources": {},
        }

    group_column = "Group" if "Group" in samples.columns else samples.columns[-1]
    groups = {str(s): str(g) for s, g in zip(samples["Sample"], samples[group_column])}
    palette = _composite_palette(
        [selected["figures"]["pca"], selected["figures"]["pls"], selected["figures"]["heat"]], groups
    )
    metadata = (
        metadata_csv if metadata_csv and Path(metadata_csv).is_file() else dirs["heat"] / "sample_annotations.csv"
    )
    try:
        loader = _scores_loader()
        pca_values = loader(dirs["pca"] / "pca_scores.csv", metadata, plot_config={"color_by": "OriginalGroup"})
        pls_values = loader(dirs["pls"] / "plsda_scores.csv", metadata, plot_config={"color_by": "Group"})
    except Exception as exc:
        return {"status": "not_applicable", "reason": f"cannot load score views: {exc}", "outputs": [], "sources": {}}

    sources = {
        "pca_scores": _abs(dirs["pca"] / "pca_scores.csv"),
        "plsda_scores": _abs(dirs["pls"] / "plsda_scores.csv"),
        "plsda_permutation": _abs(dirs["pls"] / "plsda_permutation.csv"),
        "plsda_metrics": _abs(dirs["pls"] / "plsda_metrics.csv"),
        ("vip_selected_features" if _setting(selected["figures"]["heat"], "selection") == "vip_only" else "joint_selected_features"): _abs(_selection_path(selected["figures"]["heat"], dirs["pls"])),
        "hca_linkage": _abs(dirs["hca"] / "hca_linkage.csv"),
        "hca_samples": _abs(dirs["hca"] / "hca_samples.csv"),
        "annotated_abundance": _abs(dirs["heat"] / "annotated_abundance.csv"),
        "feature_annotations": _abs(dirs["heat"] / "feature_annotations.csv"),
        "sample_annotations": _abs(dirs["heat"] / "sample_annotations.csv"),
    }
    try:
        renderer = _composite_renderer()
        threshold = _setting(selected["figures"]["heat"], "vip_threshold")
        threshold = float(threshold) if threshold is not None else None
        hca_audit = _data_audit(selected["figures"]["hca"])
        hca_label = f"{str(hca_audit['method']).title()} / {hca_audit['metric']} (PC1–PC{hca_audit['components_used']})"
        ordinal = 1
        while True:
            render_dir = figures_dir / f"composite_{ordinal:03d}"
            try:
                render_dir.mkdir()
                break
            except FileExistsError:
                ordinal += 1
        renderer(
            render_dir,
            pca_values,
            pls_values,
            matrix,
            annotations,
            groups,
            palette,
            perm,
            metrics,
            hca_samples,
            tree,
            vip_threshold=threshold,
            selection=_setting(selected["figures"]["heat"], "selection"),
            hca_label=hca_label,
            language=language,
        )
    except Exception as exc:
        return {"status": "failed", "reason": f"composite render failed: {exc}", "outputs": [], "sources": sources}

    expected = [render_dir / f"{base}.{ext}" for base in COMPOSITE_BASES for ext in ("png", "svg", "pdf")]
    missing = [path.name for path in expected if not path.is_file()]
    outputs = [f"figures/{render_dir.name}/{path.name}" for path in expected if path.is_file()]
    if missing:
        return {
            "status": "failed",
            "reason": "renderer did not produce all six outputs: " + ", ".join(missing),
            "outputs": outputs,
            "sources": sources,
        }
    return {
        "status": "rendered",
        "reason": None,
        "outputs": outputs,
        "sources": sources,
        "n_features": int(len(matrix)),
        "n_samples": len(groups),
        "sample_scope": selected["samples"],
    }


# ---------------------------------------------------------------------------
# PDF merge
# ---------------------------------------------------------------------------
def _pdf_module():
    try:
        import pymupdf  # type: ignore

        return pymupdf
    except ImportError:
        try:
            import fitz  # type: ignore

            return fitz
        except ImportError:
            return None


def _merge_pdfs(items: list, target: Path) -> dict:
    if not items:
        return {"status": "missing", "reason": "no PDF panels available", "pages": 0, "problems": []}
    fitz = _pdf_module()
    if fitz is None:
        return {"status": "unavailable", "reason": "PyMuPDF not installed", "pages": 0, "problems": []}
    document = fitz.open()
    toc = []
    problems = []
    for label, path in items:
        try:
            with fitz.open(path) as panel:
                toc.append([1, _slugify(label, fallback="panel"), len(document) + 1])
                document.insert_pdf(panel)
        except Exception as exc:  # pragma: no cover - defensive
            problems.append(f"{path}: {exc}")
    if not toc:
        document.close()
        return {
            "status": "error",
            "reason": "; ".join(problems) or "no readable PDF panels",
            "pages": 0,
            "problems": problems,
        }
    try:
        document.set_toc(toc)
        document.save(target)
    except Exception as exc:  # pragma: no cover - defensive
        document.close()
        return {"status": "error", "reason": str(exc), "pages": 0, "problems": problems}
    page_count = len(document)
    document.close()
    status = "written" if not problems else "partial"
    return {"status": status, "reason": "; ".join(problems) or None, "pages": page_count, "problems": problems}


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------
def _write_index(publication: Path, entries: list, limitations: list, pdf_rel, zip_name: str, *, language="en") -> Path:
    zh = language == "zh"
    cards = []
    for entry in entries:
        title = html.escape(str(entry.get("figure_id") or entry.get("plot_type") or "figure"))
        if zh and title.startswith("Figure "):
            title = "图" + title[7:]
        links = " · ".join(
            f'<a href="{html.escape(entry["dest"][fmt], quote=True)}">{fmt.upper()}</a>'
            for fmt in ("png", "svg", "pdf")
            if fmt in entry.get("dest", {})
        )
        meta_lines = []
        if entry.get("plot_type"):
            meta_lines.append(("图型" if zh else "Plot type", html.escape(str(entry["plot_type"]))))
        if entry.get("caption"):
            meta_lines.append(("图注" if zh else "Caption", html.escape(str(entry["caption"]))))
        if entry.get("facts"):
            meta_lines.append(("数据事实" if zh else "Facts", html.escape("; ".join(str(f) for f in entry["facts"]))))
        meta = "".join(f'<p class="meta"><b>{label}</b>: {value}</p>' for label, value in meta_lines)

        page_html = ""
        for page in entry.get("pages") or []:
            page_links = " · ".join(
                f'<a href="{html.escape(dest, quote=True)}">{fmt.upper()}</a>'
                for fmt, dest in page.get("dest", {}).items()
            )
            ids = [str(x) for x in (page.get("feature_ids") or [])]
            shown = ", ".join(ids[:8]) + (" …" if len(ids) > 8 else "")
            detail = html.escape(f"第 {page.get('page')} 页（{page.get('n_rows')} 行）" if zh
                                 else f"Page {page.get('page')} ({page.get('n_rows')} rows)")
            id_text = f" — IDs: {html.escape(shown)}" if shown else ""
            page_html += f'<p class="meta">{detail}: {page_links}{id_text}</p>'

        image = ""
        if "png" in entry.get("dest", {}):
            image = f'<img loading="lazy" src="{html.escape(entry["dest"]["png"], quote=True)}" alt="{title}">'
        cards.append(f"<section><h2>{title}</h2><p>{links}</p>{meta}{page_html}{image}</section>")

    limits = "".join(f"<li>{html.escape(str(item))}</li>" for item in limitations)
    limits_block = f"<h2>Limitations</h2><ul>{limits}</ul>" if limits else ""
    pdf_link = (
        f'<a href="{html.escape(str(pdf_rel), quote=True)}">Complete PDF</a>' if pdf_rel else "Complete PDF unavailable"
    )
    document = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>Scientific figure publication</title>"
        "<style>body{max-width:1100px;margin:32px auto;padding:0 20px;font:16px/1.6 sans-serif;"
        "color:#26333b;background:#f6f7f8}section{background:#fff;padding:24px;margin:24px 0;"
        "border:1px solid #ddd;border-radius:8px}h2{font-size:18px}img{display:block;width:100%;"
        "height:auto}.meta{color:#4e5a63;font-size:14px;margin:6px 0}a{color:#176985}</style>"
        "<h1>Scientific figure publication</h1>"
        f'<p>{pdf_link} · <a href="{html.escape(zip_name, quote=True)}">ZIP bundle</a> · '
        '<a href="publication_manifest.json">Manifest</a></p>'
        f"{limits_block}{''.join(cards)}</html>"
    )
    if zh:
        document = document.replace('lang="en"', 'lang="zh"')
        for original, translated in (
            ("Scientific figure publication", "科研图册"), ("Complete PDF unavailable", "完整 PDF 尚未生成"),
            ("Complete PDF", "完整 PDF"), ("ZIP bundle", "图件压缩包"), ("Manifest", "产物清单"),
            ("<h2>Limitations</h2>", "<h2>限制</h2>"),
        ):
            document = document.replace(original, translated)
    path = publication / "index.html"
    path.write_text(document, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------
def export_publication(figures, output_dir, metadata_csv=None, *, language="en", figure_language="en") -> dict:
    """Package the current run's rendered figures.  See module docstring."""
    figure_list = [f for f in (figures or []) if isinstance(f, dict)]
    rendered = [f for f in figure_list if _is_packaged(f)]
    output_root = Path(output_dir)
    publication = output_root / "publication"

    zeros = {
        "packaged_figures": 0,
        "independent_figures": 0,
        "composite_figures": 0,
        "data_files": 0,
        "page_pdfs": 0,
        "pdf_pages": 0,
        "zip_entries": 0,
    }
    if not rendered:
        return {
            "status": "skipped",
            "reason": "no rendered figures in this run",
            "output_dir": _abs(publication),
            "index": None,
            "index_html": None,
            "pdf": None,
            "zip": None,
            "manifest": None,
            "figures": [],
            "data_files": [],
            "pages": [],
            "composite": {"status": "not_applicable", "reason": "no rendered figures", "outputs": [], "sources": {}},
            "counts": dict(zeros),
            "limitations": [],
            "missing_formats": [],
            "zip_entries": [],
        }

    figures_dir = publication / "figures"
    data_dir = publication / "data"
    figures_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    used: set = set()
    entries: list = []
    data_files: list = []
    page_entries: list = []
    limitations: list = []
    missing_formats: list = []
    pdf_items: list = []
    copied_sources: dict = {}
    archive: list = []

    def _archive(arcname: str, path: Path, kind: str, source, figure_id=None) -> None:
        archive.append(
            {"arcname": _iso(arcname), "path": Path(path), "kind": kind, "source": source, "figure_id": figure_id}
        )

    rendered_ids = {id(fig) for fig in rendered}
    from agent_c.figure_checklist import is_observed_score_inapplicable

    not_applicable = []
    for fig in figure_list:
        if id(fig) in rendered_ids:
            continue
        if is_observed_score_inapplicable(fig):
            not_applicable.append({"figure_id": fig.get("figure_id"),
                                   "reason": fig.get("missing_reason"),
                                   "evidence": fig.get("semantic_audit")})
            continue
        label = fig.get("figure_id") or fig.get("plot_type") or "figure"
        limitations.append(f"{label}: not packaged (status={fig.get('status')})")

    ordinal = 0
    for fig in rendered:
        ordinal += 1
        figure_id = str(fig.get("figure_id") or fig.get("plot_type") or f"figure_{ordinal}")
        slug = _slugify(figure_id, fallback=f"figure_{ordinal}")
        dest: dict = {}
        source: dict = {}
        formats: list = []
        missing: list = []

        for fmt in ("png", "svg"):
            src = fig.get(fmt)
            if src and Path(src).is_file():
                name = _unique_name(used, f"{ordinal:03d}_{slug}.{fmt}")
                shutil.copy2(src, figures_dir / name)
                dest[fmt] = f"figures/{name}"
                source[fmt] = _abs(src)
                formats.append(fmt)
                _archive(f"figures/{name}", figures_dir / name, "figure", _abs(src), figure_id)
            else:
                missing.append(fmt)

        pdf = _figure_pdf(fig)
        if pdf is not None:
            name = _unique_name(used, f"{ordinal:03d}_{slug}.pdf")
            shutil.copy2(pdf, figures_dir / name)
            dest["pdf"] = f"figures/{name}"
            source["pdf"] = _abs(pdf)
            formats.append("pdf")
            pdf_items.append((figure_id, figures_dir / name))
            _archive(f"figures/{name}", figures_dir / name, "figure", _abs(pdf), figure_id)
        else:
            missing.append("pdf")
            limitations.append(f"{figure_id}: final PDF missing; vector review unavailable")

        page_records = []
        for page in _declared_pages(fig):
            page_dest: dict = {}
            page_missing = []
            for ext in ("png", "svg", "pdf"):
                declared = page["formats"].get(ext)
                resolved = _declared_path(fig, declared)
                if resolved is not None:
                    pname = _unique_name(used, f"{ordinal:03d}_{slug}_page_{_slugify(page['page'], 'p')}.{ext}")
                    shutil.copy2(resolved, figures_dir / pname)
                    page_dest[ext] = f"figures/{pname}"
                    _archive(f"figures/{pname}", figures_dir / pname, "page", _abs(resolved), figure_id)
                    if ext == "pdf":
                        pdf_items.append((f"{figure_id} page {page['page']}", figures_dir / pname))
                else:
                    page_missing.append(ext)
            record = {
                "page": page["page"],
                "n_rows": page["n_rows"],
                "feature_ids": page["feature_ids"],
                "dest": page_dest,
                "missing_formats": page_missing,
            }
            page_records.append(record)
            page_entries.append(
                {
                    "figure_id": figure_id,
                    "page": page["page"],
                    "n_rows": page["n_rows"],
                    "feature_ids": page["feature_ids"],
                    "dest": page_dest,
                }
            )
            if page["structured"] and page_missing:
                limitations.append(
                    f"{figure_id} page {page['page']}: declared {', '.join(page_missing)} file(s) missing"
                )

        if missing:
            missing_formats.append(f"{figure_id}: {', '.join(missing)}")
        entries.append(
            {
                "figure_id": figure_id,
                "plot_type": fig.get("plot_type"),
                "origin": "rendered",
                "status": fig.get("status"),
                "data_dir": _abs(fig["data_dir"]) if _data_dir(fig) else None,
                "source": source,
                "dest": dest,
                "formats": formats,
                "missing_formats": missing,
                "pages": page_records,
                "caption": str(fig.get("caption") or ""),
                "facts": [str(f) for f in (fig.get("facts") or [])],
            }
        )

    # Include per-figure configuration/audits and explicitly declared focus tables.
    # They live beside PNGs, not in the scientific data view directory.
    for fig in rendered:
        png = Path(fig["png"])
        declared = [png.with_suffix(".plot_config.json"), png.with_suffix(".render_audit.json"),
                    png.with_suffix(".language_audit.json")]
        for key in ("focus_nodes_csv", "focus_edges_csv"):
            value = _outputs(fig).get(key)
            if value:
                declared.append(Path(value))
        for src in declared:
            if not src.is_file() or _abs(src) in copied_sources:
                continue
            name = _unique_name(used, f"{ordinal + len(data_files) + 1:03d}_{_slugify(src.name)}")
            shutil.copy2(src, data_dir / name)
            arc, source = f"data/{name}", _abs(src)
            copied_sources[source] = arc
            data_files.append({"source": source, "dest": arc, "sha256": _sha256(src)})
            _archive(arc, data_dir / name, "data", source, fig.get("figure_id"))

    # Copy only allow-listed scientific-view tables; never broad-scan the directory.
    for fig in rendered:
        directory = _data_dir(fig)
        if directory is None:
            continue
        if str(fig.get("plot_type")) not in SCIENTIFIC_TYPES and not (directory / "data_audit.json").is_file():
            continue
        for name in sorted(_declared_data_names(fig)):
            src = directory / name
            if not src.is_file() or src.suffix.lower() not in DATA_SUFFIXES:
                continue
            key = _abs(src)
            if key in copied_sources:
                continue
            dest_name = _unique_name(used, f"{ordinal + len(data_files) + 1:03d}_{_slugify(name, 'table')}")
            shutil.copy2(src, data_dir / dest_name)
            arc = f"data/{dest_name}"
            copied_sources[key] = arc
            data_files.append({"source": key, "dest": arc, "sha256": _sha256(src)})
            _archive(arc, data_dir / dest_name, "data", key, fig.get("figure_id"))

    composite = _export_composite(rendered, figures_dir, metadata_csv, language=figure_language)
    if composite.get("status") == "rendered":
        for rel in composite.get("outputs", []):
            path = publication / rel
            if path.suffix.lower() == ".pdf" and path.is_file():
                pdf_items.append(("Composite statistical overview", path))
    elif composite.get("status") == "failed":
        limitations.append(f"composite five-panel figure failed: {composite.get('reason')}")

    pdf_target = publication / "Scientific_figures.pdf"
    pdf_result = _merge_pdfs(pdf_items, pdf_target)
    pdf_written = pdf_result["status"] in {"written", "partial"} and pdf_target.is_file()
    if not pdf_written:
        limitations.append(f"Scientific_figures.pdf not produced: {pdf_result.get('reason') or pdf_result['status']}")
        pdf_rel = None
        pdf_abs = None
    else:
        pdf_rel = "Scientific_figures.pdf"
        pdf_abs = _abs(pdf_target)
        for problem in pdf_result.get("problems") or []:
            limitations.append(f"PDF panel skipped: {problem}")

    if composite.get("status") == "rendered":
        composite_entries: list = []
        for rel in composite.get("outputs", []):
            path = publication / rel
            base = path.stem
            ext = path.suffix.lstrip(".").lower()
            entry = next((e for e in composite_entries if e["figure_id"] == base), None)
            if entry is None:
                entry = {
                    "figure_id": base,
                    "plot_type": "statistical_overview",
                    "origin": "composite",
                    "status": "rendered",
                    "data_dir": None,
                    "source": {},
                    "dest": {},
                    "formats": [],
                    "missing_formats": [],
                    "pages": [],
                    "caption": ("本次已验证数据视图生成的统计总览。得分轮廓与展示子集聚类均为描述性；未重新拟合模型。"
                                if language == "zh" else COMPOSITE_CAPTION),
                    "facts": [],
                }
                composite_entries.append(entry)
            entry["dest"][ext] = rel
            entry["formats"].append(ext)
            _archive(rel, path, "composite", None, base)
        entries.extend(composite_entries)

    index_path = _write_index(publication, entries, limitations, pdf_rel, "publication_figures.zip", language=language)
    manifest_path = publication / "publication_manifest.json"

    # Bundle files are only the ones produced by this call; stale files are ignored.
    _archive("index.html", index_path, "bundle", _abs(index_path))
    if pdf_written:
        _archive("Scientific_figures.pdf", pdf_target, "bundle", _abs(pdf_target))
    _archive("publication_manifest.json", manifest_path, "bundle", _abs(manifest_path))

    counts = {
        "packaged_figures": len(entries),
        "independent_figures": len([e for e in entries if e["origin"] == "rendered"]),
        "composite_figures": len([e for e in entries if e["origin"] == "composite"]),
        "data_files": len(data_files),
        "page_pdfs": len([p for p in page_entries if "pdf" in p["dest"]]),
        "pdf_pages": pdf_result.get("pages", 0),
        "zip_entries": len(archive),
    }
    zip_entries = [
        {"kind": item["kind"], "dest": item["arcname"], "source": item["source"], "figure_id": item["figure_id"]}
        for item in archive
    ]

    manifest = {
        "status": "partial" if (limitations or missing_formats) else "ok",
        "reason": "; ".join(limitations) if limitations else None,
        "generated_from": "current_run_only",
        "output_dir": _abs(publication),
        "index": _abs(index_path),
        "index_html": _abs(index_path),
        "pdf": pdf_abs,
        "zip": _abs(publication / "publication_figures.zip"),
        "manifest": _abs(manifest_path),
        "counts": counts,
        "figures": entries,
        "not_applicable_figures": not_applicable,
        "data_files": data_files,
        "pages": page_entries,
        "composite": composite,
        "composite_prerequisites": (
            "one PCA + one PLS-DA from the same analysis source, one HCA with declared method/metric/components "
            "whose declared input is in the chosen PCA dir, and one annotated_heatmap with "
            "selection=vip_only or joint, log2p1/zscore and a selection_file resolving to "
            "its declared selection table in the chosen PLS dir; heat, PLS and HCA sample scopes must match"
        ),
        "limitations": limitations,
        "missing_formats": missing_formats,
        "zip_entries": zip_entries,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    with zipfile.ZipFile(publication / "publication_figures.zip", "w", compression=zipfile.ZIP_DEFLATED) as writer:
        for item in archive:
            if item["path"].is_file():
                writer.write(item["path"], item["arcname"])

    return manifest
