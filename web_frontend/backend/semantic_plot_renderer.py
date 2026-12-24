"""把共享绘图结果交给网页，并保存同版文件。"""
from __future__ import annotations

import base64
import json
import logging
import tempfile
from functools import partial
from pathlib import Path
from typing import Any

from agent_c.plotting.semantic_plot_renderer import (
    _derive_network_layout, build_vegalite_spec as shared_spec,
    vega_config_path_for_png, svg_path_for_png, render_score_output, render_ranked_output,
    write_semantic_metadata_files, is_vl_convert_available, write_semantic_outputs as shared_outputs,
)
from agent_c.plotting.vip_direction import _vip_bar_spec
from agent_c.plotting.table_plots import TABLE_RENDERERS
from agent_c.plotting.plot_edit_registry import TABLE_PLOT_TYPES
from agent_c.plotting.interpretive_plots import INTERPRETIVE_PLOT_TYPES, render_interpretive_plot
from .plot_versioning import retry_io


def build_vegalite_spec(
    *,
    plot_type: str,
    data_dir: str | Path,
    metadata_csv: str | Path | None,
    plot_config: dict[str, Any],
) -> dict[str, Any]:
    """Build a self-contained Vega-Lite spec from source data and plot config."""
    data_path = Path(data_dir)
    if plot_type in INTERPRETIVE_PLOT_TYPES:
        with tempfile.TemporaryDirectory() as temp:
            png = Path(temp) / "preview.png"
            render_interpretive_plot(plot_type, data_path, png, plot_config, metadata_csv=metadata_csv)
            return {"usermeta": {
                "preview_png": "data:image/png;base64," + base64.b64encode(png.read_bytes()).decode(),
                "preview_svg": png.with_suffix(".svg").read_text(encoding="utf-8"),
            }}
    if plot_type in TABLE_RENDERERS and plot_type not in TABLE_PLOT_TYPES:
        return TABLE_RENDERERS[plot_type](data_path, plot_config)
    if plot_type == "vip_bar":
        return _vip_bar_spec(data_path, plot_config)
    return shared_spec(plot_type=plot_type, data_dir=data_path,
                       metadata_csv=metadata_csv, plot_config=plot_config)


def write_svg_sidecar(vega_spec: dict[str, Any], png_path: str | Path, *, missing_only: bool = False) -> Path | None:
    """仅写出与 PNG 同名的 .svg / .vl.json，不覆盖 PNG。"""
    png = Path(png_path)
    svg_path = svg_path_for_png(png)
    vega_path = vega_config_path_for_png(png)
    if not missing_only:
        vega_path.write_text(json.dumps(vega_spec, ensure_ascii=False, indent=2), encoding="utf-8")
    meta = vega_spec.get("usermeta") or {}
    if "score_render" in meta or "score_region_layers" in meta or "ranked_vip" in meta:
        # The score PNG/SVG pair already comes from the shared score core.
        return None
    try:
        import vl_convert as vlc

        svg_text = vlc.vegalite_to_svg(json.dumps(vega_spec, ensure_ascii=False, allow_nan=False))
        if not svg_text.strip():
            raise ValueError("预览 SVG 为空")
        with svg_path.open("x" if missing_only else "w", encoding="utf-8") as stream:
            stream.write(svg_text)
        return svg_path
    except Exception as exc:
        logging.getLogger(__name__).warning("未生成可选预览 %s：%s", svg_path.name, exc)
        return None


def attach_score_preview(spec: dict, config: dict, *, data_dir=None, metadata_csv=None) -> None:
    """Only the preview response carries the PNG. Saved specifications stay compact."""
    meta = spec.get("usermeta") or {}
    if not {"score_render", "score_region_layers", "ranked_vip"}.intersection(meta):
        return
    with tempfile.TemporaryDirectory() as temp:
        png = Path(temp) / "preview.png"
        if (render_ranked_output(spec, config, png, data_dir, metadata_csv)
                or render_score_output(spec, config, png, data_dir=data_dir)):
            meta["preview_png"] = "data:image/png;base64," + base64.b64encode(png.read_bytes()).decode()


def _export_web_plot(png: Path, plot_config: dict, vega_spec: dict, png_renderer) -> Path | None:
    """Web-only export rules for sidecars and optional SVG."""
    if plot_config.get("plot_type") in TABLE_PLOT_TYPES:
        # Keep web edits byte-compatible with C/report delivery. Both use the
        # same 600-ppi Vega-Lite export instead of web-only scale=2 pixels.
        from agent_c.plotting.journal_export import export_vegalite_figure

        exported = export_vegalite_figure(vega_spec, png)
        return Path(exported["preview_svg"]) if exported.get("preview_svg") else None
    svg_path = svg_path_for_png(png)
    svg_written = None
    if plot_config.get("plot_type") == "vip_bar" and png_renderer:
        png_renderer(png)
        if not svg_path.is_file() or not svg_path.stat().st_size:
            raise OSError("VIP 图缺少本版 SVG")
        return svg_path

    meta = vega_spec.get("usermeta") or {}
    if "preview_png" in meta:
        png.write_bytes(base64.b64decode(meta["preview_png"].split(",", 1)[1], validate=True))
        svg_path.write_text(meta["preview_svg"], encoding="utf-8")
        return svg_path

    import vl_convert as vlc

    spec_json = json.dumps(vega_spec, ensure_ascii=False, allow_nan=False)
    png.write_bytes(vlc.vegalite_to_png(spec_json, scale=2))
    try:
        svg_text = retry_io(lambda: vlc.vegalite_to_svg(spec_json))
        if not svg_text.strip():
            raise ValueError("SVG 为空")
        retry_io(lambda: svg_path.write_text(svg_text, encoding="utf-8"))
        svg_written = svg_path
    except Exception as exc:
        logging.getLogger(__name__).warning("可选 SVG 导出失败：%s", exc)
    return svg_written


write_semantic_outputs = partial(shared_outputs, export_other=_export_web_plot)
