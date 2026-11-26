"""Shared paper layout for the web preview and Agent C's chat tool."""
import io
import json
import math
import re
from pathlib import Path
from uuid import uuid4

from agent_c.paper_figure import compose_paper_figure, paper_columns
from web_frontend.backend.image_merge_registry import parse_merge_options
from web_frontend.backend.session_storage import merged_figures_dir


def paper_options(message: str, current: dict | None = None) -> dict:
    patch = parse_merge_options(message)
    # Print text uses points. Existing merge label sizes use export pixels.
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:pt\b|磅)", message, re.I)
    if not match:
        match = re.search(r"(?:图内|正文|统一|文字)(?:字体)?字号(?:改为|改成|设为|为)?\s*(\d+(?:\.\d+)?)", message)
    if match:
        if re.search(r"(?:子图编号|面板编号|标签)\s*(?:字号)?\s*[^\d]{0,5}$", message[:match.start()]):
            patch["label_font_size"] = float(match[1]) * 300 / 72
        else:
            patch.pop("label_font_size", None)
            patch["font_pt"] = float(match[1])
    if re.search(r"无衬线|sans|arial|黑体", message, re.I):
        patch["font_family"] = "sans"
    elif re.search(r"衬线|serif|times|宋体", message, re.I):
        patch["font_family"] = "serif"
    return {"layout": "paper", "font_pt": 8, "font_family": "sans", **(current or {}), **patch}


def save_paper_figure(root: Path, sources: list[str], options: dict, svg: bytes, coverage: list[bool], *, png: bytes | None = None):
    if png is not None:
        from PIL import Image
        from xml.etree import ElementTree as ET

        if len(png) > 32 * 1024 * 1024:
            raise ValueError("预览图片过大")
        try:
            view = list(map(float, ET.fromstring(svg).get("viewBox").split()))
            width = math.floor(180 * 300 / 25.4 + .5)
            expected = (width, math.floor(width * view[3] / view[2] + .5))
            with Image.open(io.BytesIO(png)) as image:
                if image.format != "PNG" or image.size != expected:
                    raise ValueError("保存图片尺寸与印刷预览不一致，请重新预览")
                image.verify()
        except (OSError, SyntaxError) as exc:
            raise ValueError("保存图片不是有效的 PNG") from exc
    folder = merged_figures_dir(root)
    if not folder.resolve().is_relative_to(root.resolve()):
        raise ValueError("无效的组图目录")
    target = folder / f"paper_figure_{uuid4().hex[:12]}.svg"
    meta = target.with_suffix(".merge.json")
    recipe = {"version": 1, "type": "merged_figure", "sources": sources,
              "options": {**options, "layout": "paper", "preserve_sources": sources}, "styled_text": coverage}
    # Each revision is a new file. Publish the image after its recipe is ready.
    tmp = target.with_suffix(".tmp")
    raster = target.with_suffix(".png")
    raster_tmp = target.with_suffix(".png.tmp")
    try:
        tmp.write_bytes(svg)
        meta.write_text(json.dumps(recipe, ensure_ascii=False, indent=2), encoding="utf-8")
        if png is not None:
            raster_tmp.write_bytes(png)
        tmp.replace(target)
        if png is not None:
            raster_tmp.replace(raster)
    except OSError:
        tmp.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        raster.unlink(missing_ok=True)
        raster_tmp.unlink(missing_ok=True)
        meta.unlink(missing_ok=True)
        raise
    primary = raster if png is not None else target
    return {**recipe, "file": {"name": primary.relative_to(root).as_posix(), "size": primary.stat().st_size},
            "vector": {"name": target.relative_to(root).as_posix(), "size": len(svg)},
            "meta": {"name": meta.relative_to(root).as_posix()},
            "cols_used": paper_columns(len(sources), options.get("cols"))}


def create_paper_figure(root: Path, sources: list[str], options: dict):
    svg, coverage = compose_paper_figure(root, sources, options)
    return save_paper_figure(root, sources, options, svg, coverage)
