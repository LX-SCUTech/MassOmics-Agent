"""公共投稿导出：Matplotlib 和 Vega-Lite 的 PNG、PDF、SVG 与实际字号记录。

本模块不执行碰撞或布局检查，导出记录保留这些检查的未执行状态。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# 代谢组学主图和茶叶论文图的已知类型；两种渲染方式使用公共导出函数。
JOURNAL_PLOT_TYPES = frozenset(
    {
        "pca",
        "plsda",
        "volcano",
        "vip_bar",
        "heatmap_vip",
        "network_topology",
        "constituent_bar",
        "relative_abundance_heatmap",
        "hca_heatmap",
        "correlation_heatmap",
        "bioactivity_bar",
        "sensory_scores",
        "plsda_permutation",
        "paper_fig2_composite",
        "paper_fig5_composite",
    }
)
JOURNAL_DPI = 600
MIN_FONT_PT = 6.0


def is_journal_plot(plot_type: str) -> bool:
    return str(plot_type or "").strip() in JOURNAL_PLOT_TYPES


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
        items.append({"role": role, "text": text[:48], "pt": size})

    for ax in fig.get_axes():
        _add("title", ax.title)
        _add("xlabel", ax.xaxis.label)
        _add("ylabel", ax.yaxis.label)
        for tick in list(ax.get_xticklabels()) + list(ax.get_yticklabels()):
            _add("tick", tick)
        for text in ax.texts:
            _add("text", text)
        legend = ax.get_legend()
        if legend is not None:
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
        "ok": not below,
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


def export_matplotlib_figure(
    fig, png_path: str | Path, *, dpi: int = JOURNAL_DPI,
    bbox_inches: str | None = "tight", write_pdf: bool = True, write_svg: bool = True,
) -> dict[str, Any]:
    """PNG@600dpi + PDF 矢量；matplotlib SVG 另存为 *.journal.svg，避免盖掉 Vega 预览 SVG。"""
    png = Path(png_path)
    png.parent.mkdir(parents=True, exist_ok=True)
    import matplotlib as mpl

    audit = audit_font_sizes(fig)
    export = {"bbox_inches": bbox_inches, "facecolor": "white"}
    fig.savefig(png, dpi=dpi, **export)
    pdf = png.with_suffix(".pdf")
    if write_pdf:
        fig.savefig(pdf, format="pdf", **export)
    mpl_svg = png.with_name(png.stem + ".journal.svg")
    svg_ok = False
    svg_error = None
    if write_svg:
        try:
            with mpl.rc_context({"svg.fonttype": "none"}):
                fig.savefig(mpl_svg, format="svg", **export)
            svg_ok = mpl_svg.is_file()
        except Exception as exc:
            svg_error = str(exc)
    report = {
        "dpi": dpi,
        "renderer": "matplotlib",
        "png": str(png),
        "pdf": str(pdf) if write_pdf and pdf.is_file() else None,
        "svg": str(mpl_svg) if svg_ok else None,
        "svg_error": svg_error,
        "font_audit": audit,
        "collision_audit": "skipped_until_matplotlib_geometry_gate",
        "alignment_audit": "skipped_vega_preview_not_applicable",
    }
    sidecar = sidecar_path_for(png)
    sidecar.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def export_vegalite_figure(spec: dict[str, Any], png_path: str | Path) -> dict[str, Any]:
    """Export the same native specification to 600-ppi PNG and vector PDF/SVG."""
    import vl_convert as vlc

    png = Path(png_path)
    png.parent.mkdir(parents=True, exist_ok=True)
    source = json.dumps(spec, ensure_ascii=False, allow_nan=False)
    svg_text = vlc.vegalite_to_svg(source)
    png_bytes = vlc.vegalite_to_png(source, ppi=JOURNAL_DPI)
    pdf_bytes = vlc.vegalite_to_pdf(source)
    png.write_bytes(png_bytes)
    pdf = png.with_suffix(".pdf")
    pdf.write_bytes(pdf_bytes)
    svg = png.with_suffix(".svg")
    svg.write_text(svg_text, encoding="utf-8")
    journal_svg = png.with_name(png.stem + ".journal.svg")
    journal_svg.write_text(svg_text, encoding="utf-8")
    # Measure text from the exported PDF rather than assuming Vega font units.
    try:
        import fitz

        sizes = []
        with fitz.open(pdf) as document:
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
        "dpi": JOURNAL_DPI, "renderer": "vega_lite", "png": str(png),
        "pdf": str(pdf), "svg": str(journal_svg), "font_audit": audit,
        "collision_audit": "skipped_until_matplotlib_geometry_gate",
        "alignment_audit": "skipped_vega_preview_not_applicable",
    }
    sidecar_path_for(png).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


__all__ = [
    "JOURNAL_DPI",
    "JOURNAL_PLOT_TYPES",
    "MIN_FONT_PT",
    "audit_font_sizes",
    "collect_font_sizes",
    "export_matplotlib_figure",
    "export_vegalite_figure",
    "is_journal_plot",
    "load_journal_export",
    "sidecar_path_for",
]
