"""Compose session plots at their final print size, preserving each panel's geometry."""
from __future__ import annotations

import base64
import hashlib
import io
import logging
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image, ImageOps

from agent_c.paper_panel_style import style_panel_text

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


def _read_panel(path):
    limit = MAX_BYTES // 2 if path.suffix.lower() == ".svg" else MAX_BYTES
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("源图过大")
    return data


def _vector(path):
    return _parse_vector(_read_panel(path))


def _parse_vector(data):
    raw = data.decode("utf-8-sig")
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


def _panel(root, rel, cell, crop, body_pt, title_pt, hide_titles):
    path = (root / rel).resolve()
    if (Path(rel).is_absolute() or ".." in Path(rel).parts or
            not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in RASTER | {".svg"}):
        raise ValueError(f"无效的会话图像：{rel}")
    data = _read_panel(path)
    digest = hashlib.sha256(data).hexdigest()
    edit = dict(size=False, body_size=False, title_size=False, titles=0, crop=crop,
                vector=path.suffix.lower() == ".svg", source_ppi=None,
                body_text_count=0, title_text_count=0,
                body_consistency="unavailable" if body_pt is not None else "not_requested",
                overall_body_consistency="unverified",
                body_size_spread_pt=None)
    if edit["vector"]:
        try:
            doc, w, h = _parse_vector(data)
        except (ET.ParseError, ValueError, OverflowError) as exc:
            raise ValueError(f"无法读取 SVG：{rel}") from exc
        if crop:
            x, y = map(float, doc.get("viewBox").replace(",", " ").split()[:2])
            top = h * crop / 100
            h -= top
            doc.set("viewBox", f"{x} {y + top} {w} {h}")
            doc.set("width", str(w))
            doc.set("height", str(h))
        scale = _fit(w, h, cell)
        edit.update(style_panel_text(doc, scale, body_pt, title_pt, hide_titles))
        return w * scale, h * scale, _data_uri("image/svg+xml", ET.tostring(doc, encoding="utf-8")), digest, edit
    with Image.open(io.BytesIO(data)) as source:
        if source.width * source.height > 40_000_000:
            raise ValueError(f"源图像素过多：{rel}")
        img = ImageOps.exif_transpose(source).convert("RGBA")
    if crop:
        img = img.crop((0, round(img.height * crop / 100), img.width, img.height))
    scale = _fit(*img.size, cell)
    edit["source_ppi"] = math.floor(72 / scale + 1e-8)
    w, h = img.width * scale, img.height * scale
    img.thumbnail((max(1, math.ceil(w * 300 / 72)), max(1, math.ceil(h * 300 / 72))), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return w, h, _data_uri("image/png", out.getvalue()), digest, edit


def paper_columns(count, cols):
    # Four or five panels remain readable at double-column print width.
    return min(count, int(cols or (2 if count <= 5 else math.ceil(math.sqrt(count)))))


def paper_rows(count, options):
    """Return (first index, count in row, column capacity) for layout and review."""
    layout = options.get("panel_layout", "grid")
    if layout == "grid2_last_full":
        if count == 2:
            return [(0, 1, 1), (1, 1, 1)]
        return [(i, min(2, count - 1 - i), 2) for i in range(0, count - 1, 2)] + [(count - 1, 1, 1)]
    if layout != "grid":
        raise ValueError("未知论文组图布局")
    cols = paper_columns(count, options.get("cols"))
    if cols < 1:
        raise ValueError("组图列数无效")
    return [(i, min(cols, count - i), cols) for i in range(0, count, cols)]


def normalize_paper_options(options):
    """Fill the shared print defaults without discarding legacy option names."""
    normalized = dict(options or {})
    policy = normalized.get("panel_text_policy", "preserve")
    if policy not in {"unify", "preserve"}:
        raise ValueError("子图文字策略无效")
    normalized["panel_text_policy"] = policy
    legacy = normalized.get("panel_font_pt")
    if legacy is not None:
        normalized.setdefault("panel_body_pt", legacy)
        normalized.setdefault("panel_title_pt", legacy)
    if policy == "unify":
        for key, default in (("panel_body_pt", 8), ("panel_title_pt", 11), ("panel_label_pt", 8)):
            if normalized.get(key) is None:
                if key == "panel_label_pt" and normalized.get("label_font_size") is not None:
                    default = float(normalized["label_font_size"]) * 72 / 300
                normalized[key] = default
    normalized["panel_body_tolerance_pt"] = 0.5
    normalized["panel_body_tolerance_ratio"] = 0.05
    return normalized


def compose_approved_panels(out, by_id, ids, layout):
    """Resolve only the approved artifacts recorded for this delivery."""
    layout = normalize_paper_options({"panel_text_policy": "preserve", **layout})
    sources = []
    crops = layout.get("panel_top_crop", {})
    if not isinstance(crops, dict) or not set(crops).issubset(ids):
        raise ValueError("裁剪须指定本次组图中的图号")
    for key in ids:
        row = by_id[key]
        rel = row["rel"]
        if row.get("svg") and any(layout.get(k) for k in (
                "panel_body_pt", "panel_title_pt", "hide_panel_titles")):
            vector = Path(row["svg"])
            if vector.resolve() != (out / rel).with_suffix(".svg").resolve() or vector.is_symlink():
                raise ValueError("组图矢量文件与已审核图件不匹配")
            rel = vector.resolve().relative_to(out.resolve()).as_posix()
        sources.append(rel)
    options = dict(layout, panel_top_crop={rel: crops[k] for k, rel in zip(ids, sources) if k in crops})
    edits = []
    svg, _, hashes = compose_with_sources(out, sources, options, panel_edits=edits)
    for key, rel, edit in zip(ids, sources, edits):
        edit.update(figure_id=key, source=rel, sha256=hashes[rel])
    return svg, edits


def compose_paper_figure(output_root: Path, sources: list[str], options: dict, *,
                         panel_edits=None) -> tuple[bytes, list[bool]]:
    """Return a self-contained 180 mm SVG and actual per-panel restyling flags."""
    svg, coverage, _ = compose_with_sources(output_root, sources, options, panel_edits=panel_edits)
    return svg, coverage


def compose_with_sources(output_root: Path, sources: list[str], options: dict, *, panel_edits=None):
    """每张子图仅从同一份字节生成画面和来源指纹。"""
    hashes = {}
    if not 2 <= len(sources) <= 12 or len(sources) != len(set(sources)):
        raise ValueError("请选择 2 至 12 张不同的子图")
    options = normalize_paper_options(options)
    family = FAMILIES.get(options.get("font_family", "sans"))
    size = float(options.get("font_pt", 8))
    rows = paper_rows(len(sources), options)
    cols = rows[0][2]
    body_pt = options.get("panel_body_pt")
    title_pt = options.get("panel_title_pt")
    hide_titles = options.get("hide_panel_titles", False)
    if type(hide_titles) is not bool:
        raise ValueError("隐藏子图标题须为布尔值")
    for value, maximum in ((body_pt, 12), (title_pt, 36)):
        if value is not None and (type(value) not in (int, float) or not 6 <= value <= maximum):
            raise ValueError(f"子图字号须为 6 至 {maximum} pt")
    crops = options.get("panel_top_crop", {})
    if not isinstance(crops, dict) or any(
            key not in sources or type(v) not in (int, float) or not 0 <= v <= 30 for key, v in crops.items()):
        raise ValueError("顶部裁剪须指定已选子图，范围为 0 至 30%")
    reports = []
    if not family or not 6 <= size <= 14 or not 1 <= cols <= 99:
        raise ValueError("组图参数无效，请检查列数、字体和字号（6–14 pt）")
    gap = min(32, max(0, float(options.get("gap", 24)) * 72 / 300))
    margin = 9
    mode = options.get("label_mode", "upper")
    # The viewBox is in print points. Only legacy label_font_size uses 300 dpi pixels.
    label_size = options.get("panel_label_pt")
    if label_size is None:
        pixels = options.get("label_font_size")
        label_size = size + 1 if pixels is None else max(6, min(36, float(pixels) * 72 / 300))
    if type(label_size) not in (int, float) or not 6 <= label_size <= 36:
        raise ValueError("子图编号字号须为 6 至 36 pt")
    band = 0 if mode == "none" else label_size + 4
    figure = ET.Element("svg", {"xmlns": SVG, "width": "180mm"})
    ET.SubElement(figure, "rect", {"width": "100%", "height": "100%", "fill": "white"})
    y = margin
    total = 0
    for start, length, capacity in rows:
        row = sources[start:start + length]
        cell = (WIDTH_PT - 2 * margin - (capacity - 1) * gap) / capacity
        if cell < 18:
            raise ValueError("列数或间距过大，子图空间不足")
        left = margin + (capacity - length) * (cell + gap) / 2
        height = 0
        for j, rel in enumerate(row):
            w, h, uri, hashes[rel], edit = _panel(
                output_root.resolve(), rel, cell, crops.get(rel, 0), body_pt, title_pt, hide_titles)
            reports.append(edit)
            total += len(uri)
            if total > MAX_BYTES:
                raise ValueError("组图过大，请减少子图数量或降低源图分辨率")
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
    line_spacing = 1.5  # Leave room for full-height CJK font boxes in both PDF backends.
    boxes = []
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
        # Account for the complete multiline block, including wide CJK glyphs.
        import pymupdf

        lines = text.split("\n")
        font = {"mono": "cour", "serif": "tiro", "noto_serif": "tiro"}.get(item.get("font_family"), "helv")
        width = max(sum(pymupdf.get_text_length(c, fontname=font, fontsize=pt)
                        if c.isascii() else pt for c in line) for line in lines)
        left, top = x * WIDTH_PT, y * height
        right, bottom = left + width, top + (1.2 + (len(lines) - 1) * line_spacing) * pt
        if right > WIDTH_PT or bottom > height:
            raise ValueError(f"第 {len(boxes)+1} 个文本框超出画布，请移动位置或缩小字号")
        for index, (l, t, r, b) in enumerate(boxes, 1):
            if left < r and right > l and top < b and bottom > t:
                raise ValueError(f"第 {index} 和第 {len(boxes)+1} 个文本框重叠，请移动位置")
        boxes.append((left, top, right, bottom))
        node = ET.SubElement(figure, "text", {
            "x": f"{x * WIDTH_PT:.5f}", "y": f"{y * height:.5f}",
            "font-family": annotation_family, "font-size": str(pt),
            "fill": color, "dominant-baseline": "text-before-edge",
            "{http://www.w3.org/XML/1998/namespace}space": "preserve",
            "data-paper-annotation": "true",
        })
        for line_index, line in enumerate(lines):
            span = ET.SubElement(node, "tspan", {
                "x": f"{x * WIDTH_PT:.5f}", "dy": "0" if line_index == 0 else f"{line_spacing}em",
            })
            span.text = line or " "
    figure.set("viewBox", f"0 0 {WIDTH_PT:.5f} {height:.5f}")
    figure.set("height", f"{height * 25.4/72:.5f}mm")
    if panel_edits is not None:
        panel_edits.extend(reports)
    return ET.tostring(figure, encoding="utf-8", xml_declaration=True), [e["size"] for e in reports], hashes


def audit_paper_layout(svg: bytes, options: dict):
    """Measure the exported SVG in points, independently of the source image sizes."""
    from agent_c.quality_gates.panel_alignment import audit_layout_manifest

    page = ET.fromstring(svg)
    width, height = map(float, page.get("viewBox").split()[2:])
    images = page.findall(f"{{{SVG}}}image")
    labels = [node for node in page.findall(f"{{{SVG}}}text")
              if node.get("data-paper-annotation") != "true"]
    numbered = options.get("label_mode", "upper") != "none"
    if len(images) < 2 or len(labels) != (len(images) if numbered else 0):
        raise ValueError("论文组图缺少子图或编号数量与设置不符")
    slots = [(r, 2 * j + capacity - length, capacity)
             for r, (_, length, capacity) in enumerate(paper_rows(len(images), options))
             for j in range(length)]
    panels = []
    for i, image in enumerate(images):
        x, y, w, h = (float(image.get(k)) for k in ("x", "y", "width", "height"))
        row, slot, capacity = slots[i]
        # A full row may contain a tall, centred image with different outer edges.
        full = capacity == 1 and options.get("panel_layout") == "grid2_last_full"
        if full and abs(x + w / 2 - width / 2) > 0.1:
            raise ValueError("通栏子图未居中")
        grid = "full" if full else "paper"
        panel = dict(id=str(i + 1), bbox_pt=[x, height-y-h, x+w, height-y],
                     grid_id=grid, row_start=row, row_stop=row+1, col_start=slot, col_stop=slot+2)
        if numbered:
            label = labels[i]
            panel["label"] = label.text
            panel["panel_label_anchor_pt"] = [float(label.get("x")), height - float(label.get("y"))]
        panels.append(panel)
    return audit_layout_manifest({
        "schema_version": 1, "backend": "svg",
        "figure": {"width_pt": width, "height_pt": height}, "panels": panels,
    }, preserve_aspect=True, require_panel_labels=numbered)


class PaperPDFError(RuntimeError):
    """The rendered raster is available for independent PDF recovery."""


def _converters():
    # Honor the caller's PATH and keep at most one distinct fallback.
    paths = (shutil.which("rsvg-convert"),
             shutil.which("rsvg-convert", path=str(Path(sys.prefix) / "bin")),
             shutil.which("rsvg-convert", path=os.defpath))
    return list(dict.fromkeys(os.path.realpath(p) for p in paths if p))[:2]


def _convert(svg, fmt, dimensions, converters):
    failures = []
    for index, binary in enumerate(converters):
        command = [binary, "-f", fmt, "-w", str(dimensions[0]), "-h", str(dimensions[1]), "-b", "white"]
        if fmt == "pdf":
            # Use points for the PDF page; newer librsvg defaults to 96 pixels per inch.
            command.extend(["-d", "72", "-p", "72"])
        for timeout in ((35, 50) if index == 0 else (50,)):
            timed_out = False
            try:
                result = subprocess.run(command, input=svg, capture_output=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                reason = f"{timeout} 秒超时"
            except OSError as exc:
                reason = str(exc)
            else:
                if not result.returncode and result.stdout:
                    return result.stdout
                reason = result.stderr.decode(errors="replace")[:200] or "转换器未生成有效输出"
            logging.getLogger(__name__).warning("组图 %s 转换失败，%s，%s", fmt, binary, reason)
            failures.append(reason)
            if not timed_out:
                break
    error = PaperPDFError if fmt == "pdf" else RuntimeError
    raise error(f"组图 {fmt.upper()} 转换失败，" + ("、".join(failures) or "未找到 rsvg-convert"))


def render_paper_figure(svg: bytes, image: Path):
    """Use librsvg for embedded SVG text and a 300 dpi raster at print width."""
    width, height = map(float, ET.fromstring(svg).get("viewBox").split()[2:])
    pixels = round(width * 300 / 72)
    size = (pixels, round(pixels * height / width))
    if size[0] * size[1] > 80_000_000:
        raise ValueError("组图过高，请增加列数或减少子图数量")

    converters = _converters()
    with Image.open(io.BytesIO(_convert(svg, "png", size, converters))) as raster:
        if raster.size != size:
            raise ValueError("组图尺寸与印刷预览不一致")
        raster.save(image, dpi=(300, 300))
    pdf = _convert(svg, "pdf", (round(width), round(height)), converters)
    image.with_suffix(".pdf").write_bytes(pdf)
