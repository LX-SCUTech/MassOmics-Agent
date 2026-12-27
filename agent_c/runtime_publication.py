"""Deterministic publication exporter for the *current* Agent C run.

``export_publication`` receives reviewed figures and a separate list of
omitted requests from ``agent_c.scientific_manuscript.deliver`` and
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
import re
import shutil
import zipfile
from pathlib import Path

RENDERED_STATUSES = {"rendered"}
SCIENTIFIC_TYPES = {"hca_dendrogram", "annotated_heatmap", "annotated_network", "chemical_class_bar"}
DATA_SUFFIXES = {".csv", ".tsv", ".json"}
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


def checked_evidence_data(fig, root):
    """Only the recorded companion of this reviewed figure can be copied."""
    if fig.get("renderer") != "evidence":
        return None
    main = Path(fig["rel"])
    data = main.with_suffix(".csv")
    root = Path(root).resolve()
    view = fig["transform"]
    path = root / data
    if (main.parent != Path("figures") or main.suffix != ".png"
            or Path(fig["png"]).resolve() != root / main
            or view.get("data_file") != data.as_posix()
            or path.is_symlink() or path.parent.is_symlink() or not path.is_file()
            or _sha256(path) != view.get("data_sha256")):
        raise ValueError("随图数据缺失、已更改或与原图不匹配，请重新作图")
    return path


def _page_review_valid(quality, *, number, total_pages, first_visual_ok, last_visual_ok, visual_passed):
    geometry = quality.get("geometry", {})
    if geometry.get("auditable") is not True or geometry.get("fail") != 0:
        return False
    visual = quality.get("visual")
    if visual_passed(visual):
        return True
    return (
        1 < number < total_pages
        and first_visual_ok
        and last_visual_ok
        and quality.get("review_mode") == "geometry_only_importance_filtered"
        and isinstance(visual, dict)
        and visual.get("skipped") is True
        and isinstance(visual.get("reason"), str)
        and bool(visual["reason"].strip())
        and geometry.get("warnings", 0) == 0
        and geometry.get("repaired") is not True
    )


def checked_pages(fig, root):
    """Validate the new C page set against its reviewed originals, including the main page."""
    if fig.get("plot_type") not in ("heatmap_differential", "heatmap_vip_complete"):
        return []
    view = fig["transform"]
    pages = fig.get("pages", [])
    if not pages and "page_count" not in view:
        if fig["plot_type"] == "heatmap_vip_complete" and (
                view.get("features") != view.get("total_selected") or fig.get("display_top_n") != "all"):
            raise ValueError("完整 VIP 热图缺少分页")
        return []
    if (not isinstance(pages, list) or len(pages) < 2 or len(pages) != view.get("page_count")
            or len(fig.get("page_reviews", [])) != len(pages) - 1):
        raise ValueError("热图分页记录或审核记录不完整")
    from agent_c.evidence_figures import visual_passed

    directory = Path(root).resolve() / "figures"
    seen = set()
    records = []
    main = Path(fig["rel"])
    if (main.parent != Path("figures") or main.suffix != ".png" or directory.is_symlink()
            or Path(fig["png"]).resolve() != directory / main.name):
        raise ValueError("分页主图不属于当前交付目录")
    policy = view.get("visual_review_policy", {})
    required = set(policy.get("mandatory_pages", [])) | set(policy.get("model_selected_pages", []))
    required.update(policy.get("preflight_pages", []))
    if fig.get("visual_review_scope") == "all" or policy.get("scope") == "all":
        required.update(range(1, len(pages) + 1))
    if view.get("render_signature") and not policy:
        raise ValueError("缺少热图分页审核范围")
    first_visual_ok = visual_passed(fig["quality"].get("visual"))
    last_visual_ok = visual_passed(fig["page_reviews"][-1].get("visual"))
    for number, item in enumerate(pages, 1):
        ids = item["feature_ids"]
        quality = fig["quality"] if number == 1 else fig["page_reviews"][number - 2]
        if (item["page"] != number or not isinstance(ids, list) or not ids or len(ids) != item["n_rows"]
                or (number in required and not visual_passed(quality.get("visual")))
                or not _page_review_valid(
                    quality,
                    number=number,
                    total_pages=len(pages),
                    first_visual_ok=first_visual_ok,
                    last_visual_ok=last_visual_ok,
                    visual_passed=visual_passed,
                )):
            raise ValueError(f"热图第 {number} 页数据或审核记录无效")
        seen.update(ids)
        rel = main if number == 1 else main.with_name(f"{main.stem}_page_{number:03d}.png")
        if item["rel"] != rel.as_posix():
            raise ValueError(f"热图第 {number} 页路径与图号不符")
        formats = {}
        for ext in ("png", "svg", "pdf"):
            path = (directory / rel.name).with_suffix("." + ext)
            if path.is_symlink() or not path.is_file() or _sha256(path) != item["sha256"].get(ext):
                raise ValueError(f"热图第 {number} 页 {ext} 缺失或已变更，请重新作图")
            formats[ext] = str(path)
        records.append(dict(item, formats=formats, structured=True))
    if fig["plot_type"] == "heatmap_vip_complete" and (
            fig.get("display_top_n") != "all" or view.get("annotation_scope") != "all_selected"
            or view.get("row_order") != [fid for p in pages for fid in p["feature_ids"]]):
        raise ValueError("VIP 热图分页与完整选集行序不符")
    total = view["total_selected"]
    limit = fig["display_top_n"]
    expected = total if limit == "all" else min(limit, total)
    if (len(seen) != expected or sum(p["n_rows"] for p in pages) != expected
            or view.get("collection_features") != expected or view["features"] != pages[0]["n_rows"]
            or pages[0]["sha256"] != fig["sha256"]):
        raise ValueError("热图分页存在重复、遗漏或与主图不一致")
    return records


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
    toc, problems = [], []
    expected = 0
    try:
        with fitz.open() as document:
            for label, path, *extra in items:
                try:
                    with fitz.open(path) as panel, fitz.open() as staged:
                        if not panel.is_pdf or not len(panel):
                            raise ValueError("not a readable PDF")
                        count = len(panel)
                        caption = extra[0] if extra else ""
                        if caption:
                            # Keep the original vector page intact and add a caption below it.
                            for number, page in enumerate(panel):
                                w, h = page.rect.width, page.rect.height
                                width = max(w, 480)
                                sheet = staged.new_page(width=width, height=h + 96)
                                sheet.show_pdf_page(fitz.Rect(0, 0, width, h), panel, number)
                                room, _ = sheet.insert_htmlbox(
                                    fitz.Rect(16, h + 6, width - 16, h + 90), html.escape(caption))
                                if room < 0:
                                    raise ValueError("caption did not fit")
                        else:
                            staged.insert_pdf(panel)
                        document.insert_pdf(staged)
                except Exception as exc:
                    if len(document) != expected:
                        raise ValueError("incomplete PDF insertion") from exc
                    problems.append(f"{path}: {exc}")
                    continue
                if len(document) != expected + count:
                    raise ValueError("unexpected PDF page count")
                toc.append([1, str(label), expected + 1])
                expected += count
            if not toc:
                raise ValueError("no readable PDF panels")
            document.set_toc(toc)
            document.save(target)
        with fitz.open(target) as saved:
            if len(saved) != expected or saved.get_toc() != toc:
                raise ValueError("PDF page or bookmark mismatch")
    except Exception as exc:
        return {"status": "error", "reason": str(exc), "pages": 0, "problems": problems}
    return {"status": "partial" if problems else "written", "reason": "; ".join(problems) or None,
            "pages": expected, "problems": problems}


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
        if entry.get("title"):
            title += " · " + html.escape(str(entry["title"]))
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
    zip_link = f'<a href="{html.escape(zip_name, quote=True)}">ZIP bundle</a> · ' if zip_name else ""
    document = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>Scientific figure publication</title>"
        "<style>body{max-width:1100px;margin:32px auto;padding:0 20px;font:16px/1.6 sans-serif;"
        "color:#26333b;background:#f6f7f8}section{background:#fff;padding:24px;margin:24px 0;"
        "border:1px solid #ddd;border-radius:8px}h2{font-size:18px}img{display:block;width:100%;"
        "height:auto}.meta{color:#4e5a63;font-size:14px;margin:6px 0}a{color:#176985}</style>"
        "<h1>Scientific figure publication</h1>"
        f'<p>{pdf_link} · {zip_link}'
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
def export_publication(figures, output_dir, *, language="en", omitted=(), facts=None) -> dict:
    """Package the current run's rendered figures.  See module docstring."""
    figure_list = [f for f in (figures or []) if isinstance(f, dict)]
    rendered = [f for f in figure_list if _is_packaged(f)]
    not_applicable = list(omitted)
    output_root = Path(output_dir)
    publication = output_root / "publication"

    facts = facts or {}
    composite = dict(facts.get("composition") or {"status": "not_requested"})
    composite.update(outputs=[], sources={})
    if any(f.get("plot_type") == "paper_figure" and not _is_packaged(f) for f in figure_list):
        composite.update(status="missing", reason="Reviewed composite image missing")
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
            "status": "partial" if figure_list else "skipped",
            "reason": "no rendered figures in this run",
            "output_dir": _abs(publication),
            "index": None,
            "index_html": None,
            "pdf": None,
            "zip": None,
            "manifest": None,
            "figures": [],
            "not_applicable_figures": not_applicable,
            "data_files": [],
            "pages": [],
            "composite": composite,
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
        verified = checked_pages(fig, output_root)
        dest: dict = {}
        source: dict = {}
        formats: list = []
        missing: list = []

        for fmt in ("png", "svg"):
            src = verified[0]["formats"][fmt] if verified else fig.get(fmt)
            if src and Path(src).is_file():
                name = _unique_name(used, f"{ordinal:03d}_{slug}.{fmt}")
                shutil.copy2(src, figures_dir / name)
                dest[fmt] = f"figures/{name}"
                source[fmt] = _abs(src)
                formats.append(fmt)
                _archive(f"figures/{name}", figures_dir / name, "figure", _abs(src), figure_id)
            else:
                missing.append(fmt)

        pdf = Path(verified[0]["formats"]["pdf"]) if verified else _figure_pdf(fig)
        if pdf is not None:
            name = _unique_name(used, f"{ordinal:03d}_{slug}.pdf")
            shutil.copy2(pdf, figures_dir / name)
            dest["pdf"] = f"figures/{name}"
            source["pdf"] = _abs(pdf)
            formats.append("pdf")
            label = f"{figure_id} · 1/{len(verified)}" if verified else figure_id
            pdf_items.append((label, figures_dir / name, fig.get("caption")))
            _archive(f"figures/{name}", figures_dir / name, "figure", _abs(pdf), figure_id)
        else:
            missing.append("pdf")
            limitations.append(f"{figure_id}: final PDF missing; vector review unavailable")

        page_records = []
        for page in verified or _declared_pages(fig):
            page_dest: dict = {}
            page_missing = []
            for ext in ("png", "svg", "pdf"):
                if verified and page["page"] == 1:
                    page_dest[ext] = dest[ext]
                    continue
                declared = page["formats"].get(ext)
                resolved = _declared_path(fig, declared)
                if resolved is not None:
                    pname = _unique_name(used, f"{ordinal:03d}_{slug}_page_{_slugify(page['page'], 'p')}.{ext}")
                    shutil.copy2(resolved, figures_dir / pname)
                    page_dest[ext] = f"figures/{pname}"
                    _archive(f"figures/{pname}", figures_dir / pname, "page", _abs(resolved), figure_id)
                    if ext == "pdf":
                        if verified:
                            marker = f"{figure_id} · {page['page']}/{len(verified)}"
                            rows = page["n_rows"]
                            total = fig["transform"]["total_selected"]
                            caption = (f"图{figure_id.removeprefix('Figure ')} · 第 {page['page']}/{len(verified)} 页"
                                       f" · 本页展示 {rows} 个特征，共入选 {total} 个" if language == "zh" else
                                       f"{marker} · {rows} features on this page, {total} selected")
                            pdf_items.append((marker, figures_dir / pname, caption))
                        else:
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
            if verified:
                record["sha256"] = page["sha256"]
                record["quality"] = fig["quality"] if page["page"] == 1 else fig["page_reviews"][page["page"] - 2]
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
                **{k: fig[k] for k in ("title", "request", "inputs", "owners", "transform", "quality",
                                       "input_sources", "attempts", "purpose", "sha256", "reused_from") if k in fig},
                "plot_type": fig.get("plot_type"),
                "origin": "composite" if fig.get("plot_type") == "paper_figure" else "rendered",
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

        if fig.get("plot_type") == "paper_figure":
            entries[-1].update(panels=fig["panels"], layout=fig["layout"])

    # Include per-figure configuration/audits and explicitly declared focus tables.
    # They live beside PNGs, not in the scientific data view directory.
    for fig in rendered:
        png = Path(fig["png"])
        declared = [png.with_suffix(".plot_config.json"), png.with_suffix(".render_audit.json"),
                    png.with_suffix(".language_audit.json")]
        evidence_data = checked_evidence_data(fig, output_root)
        if evidence_data:
            declared.append(evidence_data)
        for key in ("focus_nodes_csv", "focus_edges_csv"):
            value = _outputs(fig).get(key)
            if value:
                declared.append(Path(value))
        for src in declared:
            if not src.is_file() or _abs(src) in copied_sources:
                continue
            name = _unique_name(used, f"{ordinal + len(data_files) + 1:03d}_{_slugify(src.name)}")
            shutil.copy2(src, data_dir / name)
            if src == evidence_data and _sha256(data_dir / name) != fig["transform"]["data_sha256"]:
                raise ValueError("随图数据在打包时发生变化")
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

    # C's reviewed groups already have their own files, PDF pages and archive entries.
    groups = [e for e in entries if e["origin"] == "composite"]
    if groups and composite["status"] != "missing":
        composite.update(status="rendered", outputs=[p for g in groups for p in g["dest"].values()],
                         sources={g["figure_id"]: g["panels"] for g in groups},
                         layouts={g["figure_id"]: g["layout"] for g in groups})
    elif composite["status"] == "rendered":
        composite.update(status="missing", reason="No reviewed composite file")
    if composite["status"] in {"missing", "failed"}:
        limitations.append(f"Composition: {composite.get('reason') or composite['status']}")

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
        "snapshot_id": facts.get("snapshot_id"),
        "user_figure_intent": facts.get("user_figure_intent", []),
        "failed": facts.get("failed", []),
        "review_required": facts.get("review_required", []),
        "models": facts.get("models", []),
        "limitations": limitations,
        "missing_formats": missing_formats,
        "zip_entries": zip_entries,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    temporary = publication / "publication_figures.zip.tmp"
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as writer:
            for item in archive:
                writer.write(item["path"], item["arcname"])
        with zipfile.ZipFile(temporary) as reader:
            names = reader.namelist()
            if (names != [e["dest"] for e in zip_entries] or len(names) != len(set(names))
                    or reader.testzip() or reader.read("publication_manifest.json") != manifest_path.read_bytes()):
                raise ValueError("ZIP contents differ from publication manifest")
        temporary.replace(manifest["zip"])
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        limitations.append(f"ZIP unavailable: {exc}")
        manifest.update(status="partial", reason="; ".join(limitations), zip=None, zip_entries=[])
        counts["zip_entries"] = 0
        _write_index(publication, entries, limitations, pdf_rel, "", language=language)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
