"""Compose session plots at their final print size, preserving each panel's geometry."""
from __future__ import annotations

import base64
import io
import math
import re
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image, ImageOps

SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
FAMILIES = {
    "sans": "Arial, 'Noto Sans CJK SC', sans-serif",
    "serif": "'Times New Roman', 'Noto Serif CJK SC', serif",
    "helvetica": "Helvetica, Arial, 'Noto Sans CJK SC', sans-serif",
    "noto_sans": "'Noto Sans CJK SC', 'Noto Sans', sans-serif",
    "noto_serif": "'Noto Serif CJK SC', 'Noto Serif', serif",
    "mono": "'Courier New', 'Noto Sans Mono CJK SC', monospace",
}
RASTER = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
WIDTH_PT = 180 * 72 / 25.4
MAX_BYTES = 32 * 1024 * 1024
ET.register_namespace("", SVG)
ET.register_namespace("xlink", XLINK)


def _data_uri(mime, data):
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def _vector(path):
    if path.stat().st_size > MAX_BYTES // 2:
        raise ValueError("SVG 过大")
    raw = path.read_text(encoding="utf-8-sig")
    if "<!ENTITY" in raw.upper():
        raise ValueError("不支持带实体声明的 SVG")
    root = ET.fromstring(raw)
    if root.tag != f"{{{SVG}}}svg":
        raise ValueError("无效 SVG")
    # Figures are embedded as isolated images. Reject linked resources so the
    # downloaded composition stays self-contained when opened offline.
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in {"script", "foreignObject", "animate", "animateTransform", "set"}:
            raise ValueError("SVG 包含动态内容")
        for key, value in node.attrib.items():
            if key.rsplit("}", 1)[-1] == "href" and not value.startswith(("#", "data:image/png;base64,", "data:image/jpeg;base64,")):
                raise ValueError("SVG 使用外部资源")
            if key.lower().startswith("on"):
                raise ValueError("SVG 包含动态内容")
        styles = " ".join(node.attrib.values()) if tag != "image" else node.get("style", "")
        if tag == "style":
            styles += node.text or ""
        if "@import" in styles.lower() or re.search(r"url\(\s*['\"]?(?![#'\"\s])", styles, re.I):
            raise ValueError("SVG 使用外部样式资源")
    view = root.get("viewBox", "").replace(",", " ").split()
    if len(view) == 4:
        _, _, w, h = map(float, view)
    else:
        w, h = (float(root.get(key, "").removesuffix("px")) for key in ("width", "height"))
        root.set("viewBox", f"0 0 {w} {h}")
    if not all(math.isfinite(v) and v > 0 for v in (w, h)):
        raise ValueError("无效 SVG 尺寸")
    return root, w, h


def _fit(w, h, cell):
    # Reserve the same width per panel and cap tall panels without cropping them.
    return min(cell / w, 1.3 * cell / h)


def _source_size(node):
    match = re.search(r"(?:font-size\s*:|font\s*:[^;]*?)\s*([\d.]+)px", node.get("style", ""))
    return float(match[1]) if match else None


def _space_matplotlib_text(root, target_size, w, h):
    """Move axis captions outward and resize framed legends with their labels."""
    ns = {"s": SVG}
    for group in root.iter(f"{{{SVG}}}g"):
        gid = group.get("id", "")
        if gid.startswith("matplotlib.axis_"):
            vertical = any(n.get("id", "").startswith("ytick_") for n in group)
            for caption in group.findall("s:g", ns):
                node = caption.find("s:text", ns)
                if node is None or not caption.get("id", "").startswith("text_"):
                    continue
                extra = max(0, target_size - (_source_size(node) or target_size))
                x, y = float(node.get("x", 0)), float(node.get("y", 0))
                dx = (1 if x > w / 2 else -1) * extra * 1.5 if vertical else 0
                dy = 0 if vertical else (1 if y > h / 2 else -1) * extra
                if dx or dy:
                    caption.set("transform", f"translate({dx:.4f} {dy:.4f}) " + caption.get("transform", ""))
        if gid.startswith("legend_"):
            frame = group.find("s:g/s:path", ns)
            text = group.find(".//s:text", ns)
            if frame is None or text is None or not _source_size(text):
                continue
            path = frame.get("d", "")
            if re.search(r"[A-Za-z]", re.sub("[MLQz]", "", path)):
                continue
            coords = [float(v) for v in re.findall(r"-?[\d.]+", path)]
            if len(coords) < 4 or len(coords) % 2:
                continue
            xs, ys = coords[::2], coords[1::2]
            x = max(xs) if min(xs) + max(xs) > w else min(xs)
            y = max(ys) if min(ys) + max(ys) > h else min(ys)
            factor = target_size / _source_size(text)
            group.set("transform", f"translate({x} {y}) scale({factor}) translate({-x} {-y})")


def _style_vector(root, scale, family, size):
    """Compensate for the SVG viewBox and scaled groups in scientific plots."""
    changed = 0
    stack = [(root, scale)]
    while stack:
        node, local_scale = stack.pop()
        for name, args in re.findall(r"([a-zA-Z]+)\s*\(([^)]*)\)", node.get("transform", "")):
            values = [float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[Ee][-+]?\d+)?", args)]
            if name == "scale" and values:
                local_scale *= math.sqrt(abs(values[0] * values[-1]))
            elif name == "matrix" and len(values) == 6:
                a, b, c, d = values[:4]
                local_scale *= math.sqrt(abs(a * d - b * c))
        if node.tag in (f"{{{SVG}}}text", f"{{{SVG}}}tspan") and local_scale > 0:
            style = node.get("style", "").rstrip("; ")
            node.set("style", f"{style};font-family:{family} !important;font-size:{size/local_scale:.5f}px !important")
            changed += 1
        stack.extend((child, local_scale) for child in node)
    return changed


def _panel(root, rel, cell, family, size, preserve=False):
    path = (root / rel).resolve()
    if (Path(rel).is_absolute() or ".." in Path(rel).parts or
            not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in RASTER | {".svg"}):
        raise ValueError(f"无效的会话图像：{rel}")
    svg = path.with_suffix(".svg").resolve() if path.suffix.lower() != ".svg" else path
    if (not preserve and svg.is_relative_to(root) and svg.is_file() and
            (path == svg or (not path.with_suffix(".editable.json").exists()
                             and svg.stat().st_mtime_ns >= path.stat().st_mtime_ns))):
        try:
            doc, w, h = _vector(svg)
            # Add print-space breathing room for labels that grow on assembly.
            pad_pt = min(1.8 * size, cell * 0.15)
            ox, oy = map(float, doc.get("viewBox").replace(",", " ").split()[:2])
            scale = min((cell - 2 * pad_pt) / w, (1.3 * cell - 2 * pad_pt) / h)
            pad = pad_pt / scale
            _space_matplotlib_text(doc, size / scale, w, h)
            doc.set("viewBox", f"{ox-pad} {oy-pad} {w+2*pad} {h+2*pad}")
            doc.set("width", str(w + 2 * pad))
            doc.set("height", str(h + 2 * pad))
            w, h = w + 2 * pad, h + 2 * pad
            changed = _style_vector(doc, scale, family, size)
            # Each nested SVG is an image document. Its clip paths, CSS and IDs
            # stay local even when several Matplotlib exports use identical IDs.
            data = _data_uri("image/svg+xml", ET.tostring(doc, encoding="utf-8"))
            return w * scale, h * scale, data, bool(changed)
        except (ET.ParseError, ValueError, OverflowError) as exc:
            if path == svg:
                raise ValueError(f"无法读取 SVG：{rel}") from exc
    if preserve and path.suffix.lower() == ".svg":
        doc, w, h = _vector(path)
        scale = _fit(w, h, cell)
        return w * scale, h * scale, _data_uri("image/svg+xml", ET.tostring(doc, encoding="utf-8")), False
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"源图过大：{rel}")
    with Image.open(path) as source:
        if source.width * source.height > 40_000_000:
            raise ValueError(f"源图像素过多：{rel}")
        img = ImageOps.exif_transpose(source).convert("RGBA")
    scale = _fit(*img.size, cell)
    w, h = img.width * scale, img.height * scale
    img.thumbnail((max(1, math.ceil(w * 300 / 72)), max(1, math.ceil(h * 300 / 72))), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return w, h, _data_uri("image/png", out.getvalue()), False


def paper_columns(count, cols):
    # Four or five panels remain readable at double-column print width.
    return min(count, int(cols or (2 if count <= 5 else math.ceil(math.sqrt(count)))))


def compose_paper_figure(output_root: Path, sources: list[str], options: dict) -> tuple[bytes, list[bool]]:
    """Return a self-contained 180 mm SVG and editable-text coverage in panel order."""
    if not 2 <= len(sources) <= 12 or len(sources) != len(set(sources)):
        raise ValueError("请选择 2 至 12 张不同的子图")
    family = FAMILIES.get(options.get("font_family", "sans"))
    size = float(options.get("font_pt", 8))
    cols = paper_columns(len(sources), options.get("cols"))
    if not family or not 6 <= size <= 14 or not 1 <= cols <= 99:
        raise ValueError("组图参数无效，请检查列数、字体和字号（6–14 pt）")
    gap = min(32, max(0, float(options.get("gap", 24)) * 72 / 300))
    margin = 9
    cell = (WIDTH_PT - 2 * margin - (cols - 1) * gap) / cols
    if cell < 18:
        raise ValueError("列数或间距过大，子图空间不足")
    mode = options.get("label_mode", "upper")
    label_size = max(6, min(36, float(options.get("label_font_size", (size + 1) * 300 / 72)) * 72 / 300))
    band = 0 if mode == "none" else label_size + 4
    figure = ET.Element("svg", {"xmlns": SVG, "width": "180mm"})
    ET.SubElement(figure, "rect", {"width": "100%", "height": "100%", "fill": "white"})
    y = margin
    coverage = []
    preserve = set(options.get("preserve_sources") or [])
    total = 0
    for start in range(0, len(sources), cols):
        row = sources[start:start + cols]
        left = margin + (cols - len(row)) * (cell + gap) / 2
        height = 0
        for j, rel in enumerate(row):
            w, h, uri, changed = _panel(output_root.resolve(), rel, cell, family, size, rel in preserve)
            total += len(uri)
            if total > MAX_BYTES:
                raise ValueError("组图过大，请减少子图数量或降低源图分辨率")
            coverage.append(changed)
            x = left + j * (cell + gap)
            i = start + j
            if mode != "none":
                letter = str(i + 1) if mode == "num" else chr((97 if mode == "lower" else 65) + i)
                custom = options.get("custom_labels") or {}
                label = ET.SubElement(figure, "text", {
                    "x": f"{x:.4f}", "y": f"{y + label_size:.4f}", "font-family": family,
                    "font-size": str(label_size), "font-weight": "bold",
                })
                label.text = str(custom.get(str(i), custom.get(rel, letter)))
            ET.SubElement(figure, "image", {
                "x": f"{x + (cell-w)/2:.4f}", "y": f"{y+band:.4f}",
                "width": f"{w:.4f}", "height": f"{h:.4f}", f"{{{XLINK}}}href": uri,
            })
            height = max(height, h)
        y += band + height + gap
    height = y - gap + margin
    annotations = options.get("annotations") or []
    if not isinstance(annotations, list) or len(annotations) > 30:
        raise ValueError("最多添加 30 个文本框")
    for item in annotations:
        if not isinstance(item, dict):
            raise ValueError("文本框格式无效")
        text = item.get("text", "")
        x, y = float(item.get("x", 0)), float(item.get("y", 0))
        pt = float(item.get("font_pt", 10))
        color = item.get("color", "#222222")
        annotation_family = FAMILIES.get(item.get("font_family", "sans"))
        if (not isinstance(text, str) or len(text) > 1000 or not annotation_family
                or not 0 <= x <= 1 or not 0 <= y <= 1 or not 6 <= pt <= 36
                or not re.fullmatch(r"#[0-9a-fA-F]{6}", color)):
            raise ValueError("文本框内容、位置或样式无效")
        node = ET.SubElement(figure, "text", {
            "x": f"{x * WIDTH_PT:.5f}", "y": f"{y * height:.5f}",
            "font-family": annotation_family, "font-size": str(pt),
            "fill": color, "dominant-baseline": "text-before-edge",
            "{http://www.w3.org/XML/1998/namespace}space": "preserve",
            "data-paper-annotation": "true",
        })
        for line_index, line in enumerate(text.split("\n")):
            span = ET.SubElement(node, "tspan", {
                "x": f"{x * WIDTH_PT:.5f}", "dy": "0" if line_index == 0 else "1.2em",
            })
            span.text = line or " "
    figure.set("viewBox", f"0 0 {WIDTH_PT:.5f} {height:.5f}")
    figure.set("height", f"{height * 25.4/72:.5f}mm")
    return ET.tostring(figure, encoding="utf-8", xml_declaration=True), coverage
