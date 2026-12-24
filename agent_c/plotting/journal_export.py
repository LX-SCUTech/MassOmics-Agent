"""公共投稿导出：Matplotlib 和 Vega-Lite 的 PNG、PDF、SVG 与实际字号记录。

本模块不执行碰撞或布局检查，导出记录保留这些检查的未执行状态。
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

JOURNAL_DPI = 600
MIN_FONT_PT = 6.0


def collect_font_sizes(fig) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    def _add(role: str, artist: Any) -> None:
        if artist is None:
            return
        try:
            text = str(artist.get_text() or "")
            size = float(artist.get_fontsize())
        except Exception:
            return
        if not text.strip() or not artist.get_visible() or artist.get_alpha() == 0 or not math.isfinite(size):
            return
        items.append({"role": role, "text": text[:48], "pt": size})

    for ax in fig.get_axes():
        if not ax.get_visible():
            continue
        if ax.axison:
            _add("title", ax.title)
            for axis, role in ((ax.xaxis, "xlabel"), (ax.yaxis, "ylabel")):
                if axis.get_visible():
                    _add(role, axis.label)
                    for tick in axis.get_ticklabels():
                        _add("tick", tick)
        for text in ax.texts:
            _add("text", text)
        legend = ax.get_legend()
        if legend is not None and legend.get_visible():
            for text in legend.get_texts():
                _add("legend", text)
            title = legend.get_title()
            if title is not None and str(title.get_text() or "").strip():
                _add("legend_title", title)
    for text in fig.texts:
        _add("figtext", text)
    return items


def audit_font_sizes(fig, *, min_pt: float = MIN_FONT_PT) -> dict[str, Any]:
    """字号下限检查。不拦截出图，只落盘警告。"""
    items = collect_font_sizes(fig)
    below = [row for row in items if row["pt"] + 1e-9 < min_pt]
    return {
        "min_pt": min_pt,
        "n_checked": len(items),
        "n_below": len(below),
        "below": below[:24],
        "ok": not below if items else None,
        "status": ("warning" if below else "pass") if items else "unverified",
    }


def sidecar_path_for(png: str | Path) -> Path:
    path = Path(png)
    return path.with_name(path.stem + ".journal_export.json")


def load_journal_export(png: str | Path) -> dict[str, Any] | None:
    sidecar = sidecar_path_for(png)
    if not sidecar.is_file():
        return None
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _publish(folder: Path, png: Path, report: dict[str, Any]) -> None:
    """Check all requested outputs from this render before replacing any previous image."""
    images = [folder / Path(report[key]).name for key in ("png", "pdf", "svg") if report[key]]
    if report.get("preview_svg"):
        images.append(folder / Path(report["preview_svg"]).name)
    for image in images:
        if not image.is_file() or not image.stat().st_size:
            raise OSError(f"本次导出文件为空：{image.name}")
    record = folder / sidecar_path_for(png).name
    record.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for item in [*images, record]:
        dest = png.parent / item.name
        if dest.is_dir():
            raise IsADirectoryError(str(dest))
    for item in [*images, record]:
        item.replace(png.parent / item.name)


def export_matplotlib_figure(
    fig, png_path: str | Path, *, dpi: int = JOURNAL_DPI,
    bbox_inches: str | None = "tight", write_pdf: bool = True, write_svg: bool = True,
    copy_svg: bool = False,
) -> dict[str, Any]:
    """PNG@600dpi + PDF 矢量；matplotlib SVG 另存为 *.journal.svg，避免盖掉 Vega 预览 SVG。"""
    png = Path(png_path)
    png.parent.mkdir(parents=True, exist_ok=True)
    import matplotlib as mpl

    pdf = png.with_suffix(".pdf")
    mpl_svg = png.with_name(png.stem + ".journal.svg")
    report = {
        "dpi": dpi,
        "renderer": "matplotlib",
        "png": str(png),
        "pdf": str(pdf) if write_pdf else None,
        "svg": str(mpl_svg) if write_svg else None,
        "svg_error": None,
        "preview_svg": str(png.with_suffix(".svg")) if write_svg and copy_svg else None,
        "collision_audit": "skipped_until_matplotlib_geometry_gate",
        "alignment_audit": "skipped_vega_preview_not_applicable",
    }
    export = {"bbox_inches": bbox_inches, "facecolor": "white"}
    with TemporaryDirectory(dir=png.parent, prefix=".export-") as temp:
        folder = Path(temp)
        fig.savefig(folder / png.name, dpi=dpi, **export)
        if write_pdf:
            fig.savefig(folder / pdf.name, format="pdf", **export)
        if write_svg:
            tagged = []
            titles = [title for ax in fig.get_axes()
                      for title in (ax.title, ax._left_title, ax._right_title)]
            for artist in [*titles, getattr(fig, "_suptitle", None)]:
                if artist is None or not str(artist.get_text() or "").strip():
                    continue
                tagged.append((artist, artist.get_gid()))
                artist.set_gid(f"paper-panel-title-axis-{len(tagged) - 1}")
            try:
                with mpl.rc_context({"svg.fonttype": "none"}):
                    fig.savefig(folder / mpl_svg.name, format="svg", **export)
            finally:
                for artist, gid in tagged:
                    artist.set_gid(gid)
            if copy_svg:
                (folder / png.with_suffix(".svg").name).write_bytes((folder / mpl_svg.name).read_bytes())
        report["font_audit"] = audit_font_sizes(fig)
        _publish(folder, png, report)
    return report


def export_vegalite_figure(spec: dict[str, Any], png_path: str | Path) -> dict[str, Any]:
    """Export the same native specification to 600-ppi PNG and vector PDF/SVG."""
    import vl_convert as vlc

    png = Path(png_path)
    png.parent.mkdir(parents=True, exist_ok=True)
    source = json.dumps(spec, ensure_ascii=False, allow_nan=False)
    svg_text = vlc.vegalite_to_svg(source)
    if not svg_text.strip():
        raise OSError("本次导出 SVG 为空")
    png_bytes = vlc.vegalite_to_png(source, ppi=JOURNAL_DPI)
    pdf_bytes = vlc.vegalite_to_pdf(source)
    pdf = png.with_suffix(".pdf")
    svg = png.with_suffix(".svg")
    journal_svg = png.with_name(png.stem + ".journal.svg")
    # Measure text from the exported PDF rather than assuming Vega font units.
    try:
        import fitz

        sizes = []
        with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
            for page in document:
                for block in page.get_text("dict")["blocks"]:
                    for line in block.get("lines", []):
                        for span in line["spans"]:
                            if span["text"].strip():
                                sizes.append({"text": span["text"][:48], "pt": span["size"]})
        below = [item for item in sizes if item["pt"] + 1e-9 < MIN_FONT_PT]
        audit = {"min_pt": MIN_FONT_PT, "n_checked": len(sizes),
                 "n_below": len(below), "below": below[:24],
                 "ok": not below if sizes else None, "source": "exported_pdf",
                 "status": ("warning" if below else "pass") if sizes else "unverified"}
    except (ImportError, RuntimeError, ValueError) as exc:
        audit = {"status": "unverified", "ok": None, "reason": str(exc)}
    report = {
        "dpi": JOURNAL_DPI, "renderer": "vega_lite", "png": str(png), "preview_svg": str(svg),
        "pdf": str(pdf), "svg": str(journal_svg), "font_audit": audit,
        "collision_audit": "skipped_until_matplotlib_geometry_gate",
        "alignment_audit": "skipped_vega_preview_not_applicable",
    }
    with TemporaryDirectory(dir=png.parent, prefix=".export-") as temp:
        folder = Path(temp)
        (folder / png.name).write_bytes(png_bytes)
        (folder / pdf.name).write_bytes(pdf_bytes)
        (folder / svg.name).write_text(svg_text, encoding="utf-8")
        (folder / journal_svg.name).write_text(svg_text, encoding="utf-8")
        _publish(folder, png, report)
    return report


__all__ = [
    "JOURNAL_DPI",
    "MIN_FONT_PT",
    "audit_font_sizes",
    "collect_font_sizes",
    "export_matplotlib_figure",
    "export_vegalite_figure",
    "load_journal_export",
    "sidecar_path_for",
]
