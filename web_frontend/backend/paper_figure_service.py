"""Shared paper layout for the web preview and Agent C's chat tool."""
import hashlib
import json
import re
from pathlib import Path
from uuid import uuid4
from tempfile import TemporaryDirectory, mkdtemp

from agent_c.paper_figure import compose_with_sources, normalize_paper_options, paper_rows
from web_frontend.backend.image_merge_registry import parse_merge_options
from .gallery import UnavailableImages, require_current_images
from web_frontend.backend.session_storage import merged_figures_dir


def paper_options(message: str, current: dict | None = None, *, suggested: dict | None = None, sources=()) -> tuple[dict, list[str]]:
    from .analysis_intent import mask_visual_text
    message = mask_visual_text(message)
    controls = {}
    warnings = []

    def panel_size(match):
        name, points = match[1], float(match[2])
        if "统一" in name or "所有" in name:
            if not 6 <= points <= 12:
                warnings.append("统一三类字号时须在 6–12 磅之间，已忽略本项。")
                return " "
            controls.update(font_pt=points, panel_body_pt=points, panel_title_pt=points, panel_label_pt=points)
        elif re.search(r"标题|title", name, re.I):
            controls["panel_title_pt"] = points
        elif re.search(r"编号|标签|label", name, re.I):
            controls["panel_label_pt"] = points
        else:
            if "图内文字" in name:
                controls["font_pt"] = points
            controls["panel_body_pt"] = points
        return " "

    message = re.sub(r"((?:子图)?(?:标题|正文|图内文字|编号|标签)|(?:panel )?(?:title|body|label)|"
                     r"(?:统一|所有)(?:子图)?)\s*(?:字号|font size)"
                     r"\s*(?:改成|改为|设为|为|to|=|：|:)?\s*(-?\d+(?:\.\d+)?)\s*(?:pt|磅)?",
                     panel_size, message, flags=re.I)
    patch = {**(suggested or {}), **parse_merge_options(message), **controls}
    if re.search(r"(?:末图|最后一张(?:子?图)?|末张)通栏|full[- ]width last panel", message, re.I):
        patch.update(panel_layout="grid2_last_full", cols=2 if len(sources) > 2 else 1)
    elif re.search(r"取消通栏|普通网格|regular grid", message, re.I):
        patch["panel_layout"] = "grid"
    if re.search(r"(?:隐藏|去掉|移除)(?:子图)?标题|hide (?:panel )?titles?", message, re.I):
        patch["hide_panel_titles"] = True
    elif re.search(r"(?:显示|恢复)(?:子图)?标题|show (?:panel )?titles?", message, re.I):
        patch["hide_panel_titles"] = False
    for match in re.finditer(r"(?:第\s*|panel\s*)(\d+)\s*(?:张|幅|个|子图|图)?\s*"
                             r"(?:顶部裁剪|裁剪顶部|top crop)\s*(-?\d+(?:\.\d+)?)\s*[%％]", message, re.I):
        index = int(match[1])
        if not 1 <= index <= len(sources):
            raise ValueError("请指定当前组图中的子图编号")
        patch.setdefault("panel_top_crop", dict((current or {}).get("panel_top_crop", {})))[sources[index - 1]] = float(match[2])
    # Print text uses points. Existing merge label sizes use export pixels.
    for match in re.finditer(r"(-?\d+(?:\.\d+)?)\s*(?:pt(?![a-z])|磅)", message, re.I):
        if re.search(r"间距\s*(?:改为|改成|设为|为)?\s*$", message[:match.start()]):
            patch["gap"] = float(match[1]) * 300 / 72
        elif re.search(r"(?:编号|标签)\s*(?:字号)?\s*[^\d]{0,5}$", message[:match.start()]):
            patch["panel_label_pt"] = float(match[1])
        else:
            patch["font_pt"] = float(match[1])
    match = re.search(r"(?:图内|正文|文字)(?:字体)?字号(?:改为|改成|设为|为)?\s*(-?\d+(?:\.\d+)?)", message)
    if match:
        patch["font_pt"] = float(match[1])
    if "panel_label_pt" in patch:
        patch["label_font_size"] = patch.pop("panel_label_pt") * 300 / 72

    if re.search(r"无衬线|sans|arial|黑体", message, re.I):
        patch["font_family"] = "sans"
    elif re.search(r"衬线|serif|times|宋体", message, re.I):
        patch["font_family"] = "serif"
    # 与论文组图渲染器一致。字号用磅，标签和间距按 300 dpi 从像素换算。
    for key, name, low, high, scale, unit in (
        ("cols", "列数", 1, 99, 1, "列"),
        ("font_pt", "文字字号", 6, 14, 1, "磅"),
        ("panel_body_pt", "子图正文字号", 6, 12, 1, "磅"),
        ("panel_title_pt", "子图标题字号", 6, 36, 1, "磅"),
        ("label_font_size", "标签字号", 6, 36, 72 / 300, "磅"),
        ("gap", "间距", 0, 32, 72 / 300, "磅"),
    ):
        if key not in patch:
            continue
        value = patch[key]
        if type(value) not in (int, float) or not low <= value * scale <= high:
            warnings.append(f"已忽略超出范围的{name}，允许 {low}–{high} {unit}。")
            patch.pop(key)
    if "font_pt" in patch and "panel_body_pt" not in patch:
        if patch["font_pt"] <= 12:
            patch["panel_body_pt"] = patch["font_pt"]
        else:
            warnings.append("子图正文最大 12 磅，已保留原字号。")
    if "cols" in patch and "panel_layout" not in patch and (current or {}).get("panel_layout") == "grid2_last_full":
        patch["panel_layout"] = "grid"
    if "label_font_size" in patch:
        patch["panel_label_pt"] = patch["label_font_size"] * 72 / 300
    policy = (current or {}).get("panel_text_policy", "preserve" if current is not None else "unify")
    if any(key in patch for key in ("panel_label_pt", "panel_body_pt", "panel_title_pt")):
        policy = "unify"
    options = normalize_paper_options({"layout": "paper", "font_pt": 8, "font_family": "sans",
                                       **(current or {}), **patch, "panel_text_policy": policy})
    if "label_mode" in patch and patch["label_mode"] != "custom":
        options.pop("custom_labels", None)
    if "font_pt" in patch and options.get("annotations"):
        options["annotations"] = [dict(item, font_pt=patch["font_pt"]) for item in options["annotations"]]
    return options, warnings


def source_digests(root, sources):
    require_current_images(root, sources)
    from .plot_versioning import file_digest
    hashes = {}
    for rel in sources:
        path = root / rel
        hashes[rel] = file_digest(path)
    return hashes


class SourceChanged(ValueError):
    """重新预览时应保留用户的排版。"""


def _check_sources(root, sources, hashes):
    try:
        current = source_digests(root, sources)
    except UnavailableImages:
        raise
    except (OSError, ValueError) as exc:
        raise SourceChanged("子图已不可用，请重新选择后预览") from exc
    if hashes != current:
        raise SourceChanged("源图已更新，请重新预览后保存")


def _paper_folder(root):
    folder = root / "merged_figures"
    if folder.is_symlink():
        raise ValueError("无效的组图目录")
    folder.mkdir(parents=True, exist_ok=True)
    if not folder.resolve().is_relative_to(root.resolve()):
        raise ValueError("无效的组图目录")
    return folder


def save_paper_figure(root: Path, sources: list[str], options: dict, svg: bytes, coverage: list[bool],
                      *, hashes, vision, instruction="", panel_edits=None):
    from agent_c.evidence_figures import ReviewFailure, review_svg

    options = normalize_paper_options(options)
    _check_sources(root, sources, hashes)
    with TemporaryDirectory(prefix="moa-paper-review-") as temp:
        try:
            quality, png, _ = review_svg(vision, svg, {
                "title": "论文组图", "request": instruction or "按指定顺序、布局和标注组合所选原图",
                "purpose": "核对子图、编号和文字，检查裁剪、遮挡与边界。仅检查组合是否忠于原图，不推断额外科学结论。",
                "inputs": sources, "options": options, "panel_edits": panel_edits,
            }, temp)
        except ReviewFailure as exc:
            if not exc.pdf_only:
                raise
            _check_sources(root, sources, hashes)
            draft = Path(mkdtemp(prefix=".failed-", dir=_paper_folder(root)))
            (draft / "figure.svg").write_bytes(svg)
            (draft / "figure.png").write_bytes((Path(temp) / "figure.png").read_bytes())
            (draft / "error.txt").write_text(str(exc), encoding="utf-8")
            raise
    folder = _paper_folder(root)
    target = folder / f"paper_figure_{uuid4().hex[:12]}.svg"
    meta = target.with_suffix(".merge.json")
    recipe = {"source_sha256":hashes,"image_sha256": {"png": hashlib.sha256(png).hexdigest(), "svg": hashlib.sha256(svg).hexdigest()},
              "version": 1, "type": "merged_figure", "sources": sources, "quality": quality,
              "options": {**options, "layout": "paper", "preserve_sources": sources}, "styled_text": coverage,
              "panel_edits": panel_edits or []}
    # Each revision is a new file. Publish the image after its recipe is ready.
    tmp = target.with_suffix(".tmp")
    raster = target.with_suffix(".png")
    raster_tmp = target.with_suffix(".png.tmp")
    try:
        tmp.write_bytes(svg)
        meta.write_text(json.dumps(recipe, ensure_ascii=False, indent=2), encoding="utf-8")
        raster_tmp.write_bytes(png)
        _check_sources(root, sources, hashes)
        tmp.replace(target)
        raster_tmp.replace(raster)
    except (OSError, SourceChanged, UnavailableImages):
        tmp.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        raster.unlink(missing_ok=True)
        raster_tmp.unlink(missing_ok=True)
        meta.unlink(missing_ok=True)
        raise
    warnings = []
    for i, edit in enumerate(panel_edits or [], 1):
        if (options.get("panel_body_pt") and not edit["body_size"]) or (
                options.get("hide_panel_titles") and not edit["titles"]) or (
                options.get("panel_title_pt") and not options.get("hide_panel_titles") and not edit["title_size"]):
            warnings.append(f"第 {i} 张子图有未识别或不可编辑的文字，相关设置未生效。")
        if edit["source_ppi"] is not None and edit["source_ppi"] < 300:
            warnings.append(f"第 {i} 张子图有效分辨率为 {edit['source_ppi']} PPI，低于 300 PPI。")
    audit = quality.get("panel_typography")
    if audit and audit.get("verified"):
        warnings.append(f"看图估算子图正文最大差异为 {audit['spread_pt']:.2f} pt（{audit['relative_spread']:.1%}）。")
    return {**recipe, "visual_warnings": warnings, "file": {"name": raster.relative_to(root).as_posix(), "size": raster.stat().st_size},
            "vector": {"name": target.relative_to(root).as_posix(), "size": len(svg)},
            "meta": {"name": meta.relative_to(root).as_posix()},
            "cols_used": paper_rows(len(sources), options)[0][2]}


def create_paper_figure(root: Path, sources: list[str], options: dict, *, instruction, expected_hashes=None):
    from agent_c.plotting.web_llm import _vision_model
    from web_frontend.backend.web_llm import WebLLMClient

    require_current_images(root, sources)
    edits = []
    svg, coverage, hashes = compose_with_sources(root, sources, options, panel_edits=edits)
    if expected_hashes is not None and hashes != expected_hashes:
        raise SourceChanged("子图版本发生变化，请重新选择原图")
    return save_paper_figure(root, sources, options, svg, coverage, hashes=hashes,
                             vision=WebLLMClient(model=_vision_model()), instruction=instruction, panel_edits=edits)


def verified_vectors(root: Path, names: set[str]) -> dict[str, str]:
    """Use paired digests, never a matching filename alone, to select a vector."""
    from agent_c.paper_figure import _vector
    from xml.etree.ElementTree import ParseError

    from .gallery import ImageScope, verified_images

    scope = ImageScope(root)
    candidates = {pair["png"]: pair["svg"] for pair, *_ in verified_images(root, names) if len(pair) == 2}
    for name in names:
        if not name.endswith(".png"):
            continue
        vector = Path(name).with_suffix(".svg").as_posix()
        if name.startswith("edited_plots/revision-semantic-"):
            candidates[name] = vector
        elif vector in names:
            scope.status(name)
            scope.status(vector)
            if name in scope.generated and vector in scope.generated:
                candidates[name] = vector
    pairs = {}
    for png, vector in candidates.items():
        if scope.status(png) != "current" or scope.status(vector) != "current":
            continue
        try:
            _vector(root / vector)
        except (OSError, TypeError, ValueError, AttributeError, ParseError):
            continue
        pairs[png] = vector
    return pairs
