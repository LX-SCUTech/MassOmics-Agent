"""Evidence-ID preserving manuscript display units; never recalculate source plots."""
from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

_WIDTHS = {"compact": 128.0, "standard": 150.0, "full": 178.0}
_REFERENCE = re.compile(
    r"(?:Figures?\s*|图\s*)(\d+(?:(?:\s*[-–—~至]\s*|\s*[,，、和及]\s*|\s+and\s+)\d+)*)",
    re.I,
)


def image_metadata(path: str | Path | None) -> dict:
    """Only geometry is inferred; raster font readability remains unverified."""
    if not path:
        return {}
    try:
        with Image.open(path) as im:
            return {"width_px": im.width, "height_px": im.height,
                    "readability": "requires_visual_review"}
    except (OSError, ValueError):
        return {}


def _dense(finding: dict) -> bool:
    kind = str(finding.get("plot_type") or "").lower()
    return any(token in kind for token in ("heat", "network", "vip", "forest")) or bool(
        finding.get("has_internal_panels")) or kind == "custom_figure"


def _numbers(expression: str) -> list[int]:
    result = []
    for part in re.split(r"\s*[,，、和及]\s*|\s+and\s+", expression):
        ends = re.split(r"\s*[-–—~至]\s*", part)
        first, last = int(ends[0]), int(ends[-1])
        if last < first or last - first > 100:
            return []
        result.extend(range(first, last + 1))
    return result


def rewrite_references(text: str, mapping: dict, *, zh: bool) -> str:
    def replace(match):
        ids = [f"Figure {n}" for n in _numbers(match[1])]
        if not ids or any(fid not in mapping for fid in ids):
            return match[0]
        labels = list(dict.fromkeys(mapping[fid]["label"] for fid in ids))
        return ("图 " if zh else "Figure " if len(labels) == 1 else "Figures ") + ", ".join(labels)
    return _REFERENCE.sub(replace, text)


def _panel_boxes(ids: list[str], layout: str, sizes: dict) -> tuple[list[dict], float]:
    gap, label_h, width = 6.0, 7.0, 178.0
    rows = [ids[i:i + 2] for i in range(0, len(ids), 2)]
    if layout == "grid2_last_full":
        rows = [ids[i:i + 2] for i in range(0, len(ids) - 1, 2)] + [[ids[-1]]]
    boxes, y = [], 0.0
    for row in rows:
        full = layout == "grid2_last_full" and row == rows[-1]
        cell_w = width if full else (width - gap) / 2
        heights = [cell_w * sizes[fid][1] / sizes[fid][0] for fid in row]
        row_h = max(heights)
        for col, (fid, h) in enumerate(zip(row, heights)):
            boxes.append({"figure_id": fid, "panel": chr(65 + len(boxes)),
                          "box_mm": [col * (cell_w + gap), y + label_h, cell_w, h]})
        y += label_h + row_h + gap
    return boxes, y - gap


def _composite(unit: dict, paths: dict, out: Path) -> None:
    # Preserve source detail up to 300 dpi, without upscaling the least-resolved panel.
    scale = min(300 / 25.4, *(image_metadata(paths[p["figure_id"]])["width_px"] / p["box_mm"][2]
                             for p in unit["panels"]))
    canvas = Image.new("RGB", (math.ceil(178 * scale), math.ceil(unit["height_mm"] * scale)), "white")
    draw = ImageDraw.Draw(canvas)
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    font = ImageFont.truetype(str(font_path), max(12, round(4 * scale))) if font_path.is_file() else None
    for panel in unit["panels"]:
        x, y, w, h = panel["box_mm"]
        with Image.open(paths[panel["figure_id"]]) as source:
            source = source.convert("RGBA")
            source = source.resize((round(w * scale), round(h * scale)), Image.Resampling.LANCZOS)
            canvas.paste(source, (round(x * scale), round(y * scale)), source)
        draw.text((round(x * scale), round((y - 6.5) * scale)), panel["panel"], fill="black", font=font)
    digest = hashlib.sha256(canvas.tobytes()).hexdigest()[:16]
    rel = f"figures/report_layout/group_{digest}.png"
    target = out / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        canvas.save(target, dpi=(scale * 25.4, scale * 25.4))
    unit["image"] = rel


def prepare_report_layout(model: dict, *, output_dir: str | Path, resource_dir: str | Path | None = None) -> None:
    """Materialize optional layouts; invalid suggestions only degrade their own group."""
    from agent_c.report_manuscript import reader_caption

    out = Path(output_dir).resolve()
    root = Path(resource_dir or out).resolve()
    zh = model.get("language") == "zh"
    findings = {f["figure_id"]: f for f in model.get("findings") or []}
    blocks = ((model.get("manuscript_sections") or {}).get("results") or {}).get("blocks") or []
    ordered = list(dict.fromkeys(fid for b in blocks for fid in b.get("figure_ids") or []
                                if fid in findings and findings[fid].get("image")))
    paths, sizes = {}, {}
    for fid in ordered:
        path = (root / findings[fid]["image"]).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Missing report image for {fid}: {path}")
        # Historical models may legitimately refer outside their own output directory.
        with Image.open(path) as im:
            im.load()
            sizes[fid] = (im.width, im.height)
        paths[fid] = path

    issues, units, used = [], [], set()
    # Unknown/ranged source references cannot safely be renumbered into panel citations.
    unsafe = any(not _numbers(m[1]) or any(f"Figure {n}" not in ordered for n in _numbers(m[1]))
                 for b in blocks for m in _REFERENCE.finditer(str(b.get("text") or "")))
    if unsafe:
        issues.append("unresolved figure reference: grouping disabled; source numbering preserved")

    def single(fid, block_index, size=None):
        if fid in used:
            return
        width = 178.0 if _dense(findings[fid]) else (_WIDTHS.get(size, 150.0) if isinstance(size, str) else 150.0)
        h = width * sizes[fid][1] / sizes[fid][0]
        if h > 205:
            width *= 205 / h
            h = 205.0
            issues.append(f"{fid}: tall source fitted to page; visual review required")
        units.append({"figure_ids": [fid], "layout": "single", "block_index": block_index,
                      "image": findings[fid]["image"], "width_mm": width, "height_mm": h,
                      "caption": reader_caption(findings[fid], zh=zh), "panels": []})
        used.add(fid)

    for index, block in enumerate(blocks):
        block_ids = [fid for fid in block.get("figure_ids") or [] if fid in paths]
        suggestion = block.get("figure_layout")
        groups = suggestion.get("groups", []) if isinstance(suggestion, dict) else []
        if not isinstance(groups, list):
            issues.append(f"block {index}: groups must be a list")
            groups = []
        valid = {}
        claimed = set()
        for group in groups:
            if not isinstance(group, dict):
                issues.append(f"block {index}: group must be an object")
                continue
            ids, kind = group.get("figure_ids"), group.get("layout")
            if (not isinstance(ids, list) or not ids or any(not isinstance(fid, str) for fid in ids)
                    or len(ids) != len(set(ids)) or any(fid not in block_ids or fid in claimed or fid in used for fid in ids)
                    or not isinstance(kind, str) or kind not in {"single", "pair", "grid2", "grid2_last_full"}):
                issues.append(f"block {index}: invalid, foreign or repeated group")
                continue
            if ((kind == "single" and len(ids) != 1) or (kind == "pair" and len(ids) != 2)
                    or (kind == "grid2" and len(ids) not in {3, 4})
                    or (kind == "grid2_last_full" and len(ids) not in {3, 5})):
                issues.append(f"block {index}: invalid panel count for {kind}")
                continue
            # Keep body figure order stable, including any ungrouped panels between proposed members.
            positions = [block_ids.index(fid) for fid in ids]
            if positions != list(range(positions[0], positions[0] + len(ids))):
                issues.append(f"block {index}: group changes figure order")
                continue
            valid[ids[0]] = group
            claimed.update(ids)
        for fid in block_ids:
            if fid in used:
                continue
            group = valid.get(fid)
            if group is None or unsafe:
                single(fid, index)
                continue
            ids, kind = group["figure_ids"], group["layout"]
            if kind == "single":
                single(fid, index, group.get("size"))
                continue
            panels, height = _panel_boxes(ids, kind, sizes)
            caption = " ".join(f"{p['panel']}: {reader_caption(findings[p['figure_id']], zh=zh)}" for p in panels)
            # Reserve a conservative caption budget before the actual PDF font measurement.
            caption_h = math.ceil(sum(2 if ord(c) > 255 else 1 for c in caption) / 90) * 5.2
            if any(_dense(findings[f]) for f in ids) or height + caption_h + 12 > 240:
                issues.append(f"block {index}: dense panels or excessive height/caption; split {ids}")
                for member in ids:
                    single(member, index)
                continue
            unit = {"figure_ids": ids, "layout": kind, "block_index": index, "panels": panels,
                    "width_mm": 178.0, "height_mm": height, "caption": caption}
            _composite(unit, paths, out)
            units.append(unit)
            used.update(ids)

    mapping = {}
    for number, unit in enumerate(units, 1):
        if unsafe:
            original_number = re.search(r"\d+$", unit["figure_ids"][0])
            number = int(original_number[0]) if original_number else number
        unit["number"] = number
        for i, fid in enumerate(unit["figure_ids"]):
            panel = chr(65 + i) if len(unit["figure_ids"]) > 1 else ""
            mapping[fid] = {"number": number, "panel": panel, "label": f"{number}{panel}"}
    model["figure_layout"] = {"version": 1, "units": units, "mapping": mapping, "issues": issues,
                              "readability": "requires_visual_review"}
    model["main_text_figures"] = [{"figure_id": fid, **mapping[fid]} for fid in ordered]


def render_layout_results(model: dict, *, zh: bool) -> list[str]:
    layout = model["figure_layout"]
    mapping = layout["mapping"]
    blocks = model["manuscript_sections"]["results"]["blocks"]
    lines = []
    for index, block in enumerate(blocks):
        text = rewrite_references(str(block.get("text") or ""), mapping, zh=zh)
        if not _REFERENCE.search(text):
            labels = list(dict.fromkeys(mapping[fid]["label"] for fid in block.get("figure_ids") or [] if fid in mapping))
            if labels:
                text += ("（图 " if zh else " (Figures ") + ", ".join(labels) + ("）。" if zh else ").")
        lines += [f"### {block['title']}", "", text, ""]
        for unit in layout["units"]:
            if unit["block_index"] == index:
                label = ("图 " if zh else "Figure ") + str(unit["number"])
                lines += [f"![{label}]({unit['image']})", "", f"**{label}** {unit['caption']}", ""]
    return lines
