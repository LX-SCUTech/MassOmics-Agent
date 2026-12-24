"""普通栅格拼图。只读取用户选定的图片，返回画布。"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from .plot_fonts import _resolve_cjk_font_files

MERGE_CANVAS_BG = (255, 255, 255)


def compute_cols(count: int, cols: int | None) -> int:
    if count <= 0:
        return 1
    if cols is None:
        return max(1, math.ceil(math.sqrt(count)))
    if cols >= count:
        return count
    return max(1, cols)


class ImageMergeError(Exception):
    pass


def _panel_label(index: int, mode: str) -> str:
    if mode == "none":
        return ""
    if mode == "num":
        return str(index + 1)
    value = index + 1
    chars = []
    base = ord("a") if mode == "lower" else ord("A")
    while value:
        value, rem = divmod(value - 1, 26)
        chars.append(chr(base + rem))
    return "".join(reversed(chars))


@dataclass(frozen=True)
class GridLayout:
    cols: int
    labels: tuple[str, ...]


def grid_layout(sources, cols, label_mode, custom_labels=None) -> GridLayout:
    custom = custom_labels or {}
    labels = tuple(
        custom.get(str(i), custom.get(rel, "")) if label_mode == "custom" else _panel_label(i, label_mode)
        for i, rel in enumerate(sources)
    )
    return GridLayout(compute_cols(len(sources), cols), labels)


def _load_label_font(size: int, *, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    regular, bold_path = _resolve_cjk_font_files()
    path = bold_path if bold and bold_path else regular
    if path:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            pass
    return ImageFont.load_default()


def _open_rgba(path: Path) -> Image.Image:
    img = Image.open(path)
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    return img


def merge_images_grid(
    image_paths: list[Path],
    *,
    source_rels: list[str] | None = None,
    cols: int | None = None,
    gap: int = 24,
    label_mode: str = "upper",
    label_font_size: int = 28,
    custom_labels: dict[str, str] | None = None,
    layout: GridLayout | None = None,
    bg_color: tuple[int, int, int] = MERGE_CANVAS_BG,
) -> Image.Image:
    if len(image_paths) < 2:
        raise ImageMergeError("至少需要 2 张图片才能合并")

    images: list[tuple[Path, Image.Image, int, int]] = []
    for path in image_paths:
        img = _open_rgba(path)
        w, h = img.size
        if w <= 0 or h <= 0:
            raise ImageMergeError(f"无效图片尺寸：{path.name}")
        images.append((path, img, w, h))

    n = len(images)
    if layout is None:
        names = [source_rels[i] if source_rels and i < len(source_rels) else path.name
                 for i, path in enumerate(image_paths)]
        layout = grid_layout(names, cols, label_mode, custom_labels)
    if len(layout.labels) != n or not 1 <= layout.cols <= n:
        raise ImageMergeError("排版与子图数量不符")
    col_count = layout.cols
    label_pad = 0 if label_mode == "none" else label_font_size + 10
    cell_w = max(w for _, _, w, _ in images)
    cell_h = max(h for _, _, _, h in images)

    placements: list[tuple[int, int, int, int]] = []
    for index, (_, _, w, h) in enumerate(images):
        col = index % col_count
        row = index // col_count
        x = gap + col * (cell_w + gap) + (cell_w - w) // 2
        y = gap + label_pad + row * (cell_h + label_pad + gap)
        placements.append((x, y, w, h))

    right_edge = max(x + w for x, _, w, _ in placements) + gap
    bottom_edge = max(y + h for _, y, _, h in placements) + gap
    canvas_w = max(right_edge, 200)
    canvas_h = max(bottom_edge, 150)

    canvas = Image.new("RGBA", (canvas_w, canvas_h), (*bg_color, 255))
    draw = ImageDraw.Draw(canvas)
    font = _load_label_font(label_font_size, bold=True)

    for index, ((path, img, w, h), (x, y, _, _)) in enumerate(zip(images, placements)):
        canvas.paste(img, (x, y), img)
        label = layout.labels[index]
        if label:
            draw.text((x + 6, y - label_font_size - 6), label, fill="#111827", font=font)

    return canvas.convert("RGB")
