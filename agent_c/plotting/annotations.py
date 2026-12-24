"""Render saved browser layers in canvas coordinates on their clean raster."""
from io import BytesIO
from math import atan2, degrees
from xml.etree.ElementTree import Element, SubElement, tostring
import math
import re

from PIL import Image, ImageFont
from vl_convert import svg_to_png

from .plot_fonts import _resolve_cjk_font_files


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} 必须是有限数值")
    return float(value)


def _load_cjk_font(size: int, *, prefer_bold: bool = False):
    regular, bold = _resolve_cjk_font_files()
    candidates = ([bold, regular] if prefer_bold else [regular, bold]) + ["DejaVuSans.ttf"]
    for candidate in candidates:
        if not candidate:
            continue
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _cjk_font_family(size: int) -> str | None:
    regular, bold = _resolve_cjk_font_files()
    for candidate in (regular, bold):
        if not candidate:
            continue
        try:
            name = ImageFont.truetype(candidate, max(1, int(size))).getname()[0]
            if name:
                return str(name)
        except OSError:
            continue
    return None


def title_layer(width, text, size, color, position, previous=None):
    previous = previous or {}
    _number(width, "width")
    if width <= 0 or not isinstance(text, str) or not text:
        raise ValueError("标题宽度和文字无效")
    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        raise ValueError("标题字号必须是正整数")
    _paint(color)
    font = _load_cjk_font(size, prefer_bold=True)
    w = min(width, int(max(font.getlength(line) for line in text.splitlines() or [""])) + 12)
    align = position.split("-")[-1]
    x = {"left": 12, "center": (width-w)/2, "right": width-w-12}[align]
    return dict(previous, type="title", text=text, fontSize=size, fill=color, width=w,
                x=max(0, x), y=10, align=align, titlePosition=position)


def _paint(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:#[a-fA-F0-9]{3}|#[a-fA-F0-9]{4}|#[a-fA-F0-9]{6}|#[a-fA-F0-9]{8}|[a-zA-Z]+|none)", value, re.IGNORECASE):
        raise ValueError("标注颜色无法识别")
    return value


def validate_layers(objects):
    if not isinstance(objects, list):
        raise ValueError("图层必须是列表")
    for obj in objects:
        if not isinstance(obj, dict) or obj.get("type") not in {"rect", "arrow", "text", "title"}:
            raise ValueError("无法恢复该图层")
        for key in ("x", "y"):
            if key not in obj:
                raise ValueError(f"图层缺少坐标 {key}")
        for key in ("x", "y", "rotation", "scaleX", "scaleY"):
            if key in obj:
                _number(obj[key], key)
        if "strokeWidth" in obj and _number(obj["strokeWidth"], "strokeWidth") < 0:
            raise ValueError("线宽不能为负数")
        _paint(obj.get("fill") or "#111827")
        _paint(obj.get("stroke") or "none")
        if obj["type"] == "arrow":
            points = obj.get("points")
            if not isinstance(points, (list, tuple)) or len(points) < 4 or len(points) % 2:
                raise ValueError("箭头点列必须含至少两个坐标点")
            for point in points:
                _number(point, "arrow point")
        if obj["type"] == "rect":
            if _number(obj.get("width"), "width") < 0 or _number(obj.get("height"), "height") < 0:
                raise ValueError("矩形宽高不能为负数")
        if obj["type"] in {"text", "title"}:
            if not isinstance(obj.get("text"), str):
                raise ValueError("文字图层缺少文本")
            if obj.get("align", "left") not in {"left", "center", "right"}:
                raise ValueError("文字对齐方式无效")
            if _number(obj.get("fontSize", 28), "fontSize") <= 0:
                raise ValueError("文字字号必须为正数")
            if _number(obj.get("width", 0), "width") < 0:
                raise ValueError("文字宽度不能为负数")


def compose_layers(raw, objects):
    validate_layers(objects)
    image = Image.open(BytesIO(raw)).convert("RGBA")
    svg = Element("svg", xmlns="http://www.w3.org/2000/svg", width=str(image.width), height=str(image.height))
    for obj in objects:
        x, y = _number(obj["x"], "x"), _number(obj["y"], "y")
        angle = _number(obj.get("rotation", 0), "rotation")
        sx, sy = _number(obj.get("scaleX", 1), "scaleX"), _number(obj.get("scaleY", 1), "scaleY")
        group = SubElement(svg, "g", transform=f"translate({x} {y}) rotate({angle}) scale({sx} {sy})")
        fill = _paint(obj.get("fill") or "#111827")
        stroke = _paint(obj.get("stroke") or "none")
        style = {"stroke": stroke, "stroke-width": str(obj.get("strokeWidth", 1))}
        kind = obj["type"]
        if kind == "rect":
            width, height = _number(obj["width"], "width"), _number(obj["height"], "height")
            SubElement(group, "rect", width=str(width), height=str(height), fill=fill, **style)
        elif kind == "arrow":
            pts = [_number(point, "arrow point") for point in obj["points"]]
            SubElement(group, "polyline", points=" ".join(map(str, pts)), fill="none", **style)
            a,b,c,d = pts[-4:]
            rotation = degrees(atan2(d-b, c-a))
            SubElement(group, "polygon", points="0,0 -14,-7 -14,7", fill=fill,
                       transform=f"translate({c} {d}) rotate({rotation})", **style)
        elif kind in {"text", "title"}:
            size = obj.get("fontSize", 28)
            align = obj.get("align","left")
            w = obj.get("width",0)
            anchor, dx = {"left": ("start",4), "center": ("middle",w/2), "right": ("end",w-4)}[align]
            family = _cjk_font_family(size)
            font_family = f"Arial, DejaVu Sans, '{family}', sans-serif" if family else "Arial, DejaVu Sans, sans-serif"
            for i, line in enumerate(obj["text"].splitlines()):
                attributes = {"font-size":str(size), "font-family":font_family,
                              "text-anchor":anchor, "font-weight":"bold" if "bold" in obj.get("fontStyle","") else "normal",
                              "font-style":"italic" if "italic" in obj.get("fontStyle","") else "normal"}
                SubElement(group, "text", x=str(dx), y=str(4+size*(i+0.85)), fill=fill, **attributes).text=line
        else:
            raise ValueError("无法恢复该图层")
    overlay = Image.open(BytesIO(svg_to_png(tostring(svg, encoding="unicode")))).convert("RGBA")
    buffer = BytesIO()
    Image.alpha_composite(image, overlay).save(buffer, "PNG")
    return buffer.getvalue()
