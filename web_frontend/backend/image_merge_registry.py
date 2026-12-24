"""聊天内 Agent 合并图片：意图识别与源图解析。"""
from __future__ import annotations

import json
from agent_c.plotting.image_grid import compute_cols
import re
from pathlib import Path
from typing import Any

from .analysis_intent import mask_visual_text
from .plot_edit_registry import add_gallery_names, plot_type_from_source, select_images
from web_frontend.backend.session_storage import MERGED_FIGURES_SUBDIR

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}

_IMAGE_MERGE_INTENT_RE = re.compile(
    r"(?:"
    r"合并(?:一下)?(?:图片|图|照片|子图|结果图|分析图|figure|figures|images?)|"
    r"合并.{0,120}(?:和|与|、|,|\+|以及|and).{0,120}(?:"
    r"\.(?:png|jpe?g|webp|gif)|图|plot|figure|image|distribution|diagram"
    r")|"
    r"合并\s+[\w./-]+\.(?:png|jpe?g|webp|gif)|"
    r"拼图|拼在一起|拼成(?:一张|1张)?(?:图|figure)?|"
    r"组合(?:成)?(?:一张|1张)?(?:图|figure)?|"
    r"一键合并|合并(?:全部|所有)(?:的)?(?:图片?|结果图)?|全部合并|"
    r"merge\s+(?:the\s+)?(?:images?|figures?|plots?)|"
    r"merge.{0,120}(?:and|&|,).{0,120}(?:\.(?:png|jpe?g|webp)|plot|figure|image|distribution)|"
    r"combine\s+(?:the\s+)?(?:images?|figures?|plots?)|"
    r"make\s+(?:a\s+)?(?:composite|panel)\s+figure"
    r")",
    re.IGNORECASE,
)

_CN_COLS = {
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}

# 与改图区分：含「标题/颜色/色号/改图」等样式词时不走合并
_MERGE_EXCLUDE_STYLE_RE = re.compile(
    r"标题|颜色|色号|配色|#|改成|改为|改图|字号|字体|图例|recolor|font\s+size|change\s+(?:the\s+)?title",
    re.IGNORECASE,
)


DEFAULT_MERGE_OPTIONS: dict[str, Any] = {
    "cols": None,
    "label_mode": "upper",
    "label_font_size": 28,
    "gap": 24,
    "custom_labels": {},
}


def is_paper_request(text: str) -> bool:
    return bool(re.search(
        r"(?<!分)组图(?!谱|像)|(?:组合|拼成|拼为|合成).{0,8}大图|论文.{0,8}(?:拼图|合并|组合)|multi[- ]panel figure|"
        r"(?:拼|合并|组合).*(?:统一.*(?:字体|字号)|论文)|统一.*(?:字体|字号).*(?:拼|合并)",
        mask_visual_text(text), re.I,
    ))


def looks_like_merged_figure_edit_request(message: str) -> bool:
    """调整已拼合 figure 的标签、字号、列数等（非首次合并）。"""
    text = mask_visual_text(message or "").strip()
    if not text:
        return False
    if re.search(r"(?:调整|编辑|修改|更新|重排)(?:这张|已有的?)?(?:论文)?(?:组图|拼图)|merged_figures/", text, re.I):
        return True
    if re.search(r"新建|生成|合并.+(?:和|与|、)|(?:和|与|、|\+).+拼图|拼成|拼在一起",text):
        return False
    return bool(re.search(
        r"改(?:一下)?拼图|(?:拼图|组图|合并后的图).{0,20}(?:改|调|换|增大|缩小)|"
        r"merged_[\w-]+\.png|editing?\s+(?:the\s+)?(?:merged|composite)\s+(?:figure|image)",text,re.I))


def looks_like_image_merge_request(message: str) -> bool:
    text = mask_visual_text(message or "").strip()
    if not text:
        return False
    if looks_like_merged_figure_edit_request(text):
        return True
    # 明确「合并/拼图」意图优先，避免「标签字号」等词误伤
    if is_paper_request(text) or _IMAGE_MERGE_INTENT_RE.search(text):
        return True
    if _MERGE_EXCLUDE_STYLE_RE.search(text):
        return False
    # 合并 A 和 B（含 .png 文件名或 distribution 等 stem）
    if "合并" in text and re.search(r"(?:和|与|、|,|\+|以及|and)", text):
        if re.search(r"\.(?:png|jpe?g|webp|gif)\b", text, re.IGNORECASE):
            return True
        if re.search(
            r"(?:cosine|degree|pca|volcano|distribution|heatmap|network|plot|figure|图)",
            text,
            re.IGNORECASE,
        ):
            return True
    return False


def list_merged_figures(output_root: Path, *, limit: int | None = None) -> list[dict[str, Any]]:
    """扫描 merged_figures/ 中已保存的拼图及 sidecar。"""
    merge_dir = output_root / MERGED_FIGURES_SUBDIR
    if not merge_dir.is_dir():
        return []
    from .gallery import ImageScope
    scope = ImageScope(output_root)
    found: list[dict[str, Any]] = []
    for png in sorted(merge_dir.iterdir()):
        if png.suffix.lower() not in {".png", ".svg"} or not png.is_file():
            continue
        if scope.status(png.relative_to(output_root).as_posix()) != "current":
            continue
        meta_path = png.with_suffix(".merge.json")
        meta: dict[str, Any] | None = None
        if meta_path.is_file() and meta_path.resolve().is_relative_to(output_root.resolve()):
            try:
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                meta = data if isinstance(data, dict) else None
            except json.JSONDecodeError:
                meta = None
        if not meta or not meta.get("sources") or png.is_symlink():
            continue
        if png.suffix.lower() == ".svg" and (png.with_suffix(".png").is_file() or meta.get("options", {}).get("layout") != "paper"):
            continue
        rel = png.relative_to(output_root).as_posix()
        stat = png.stat()
        found.append(
            {
                "rel": rel,
                "name": png.name,
                "meta_rel": meta_path.relative_to(output_root).as_posix() if meta_path.is_file() else None,
                "vector": str(Path(rel).with_suffix(".svg")) if png.with_suffix(".svg").is_file()
                          and meta.get("options", {}).get("layout") == "paper"
                          and scope.status(str(Path(rel).with_suffix(".svg"))) == "current" else None,
                "sources": (meta or {}).get("sources") or [],
                "options": (meta or {}).get("options") or {},
                "modified": stat.st_mtime,
            }
        )
    found.sort(key=lambda item: item["modified"], reverse=True)
    return found[:limit]


def resolve_merged_figure_target(message: str, merged: list[dict[str, Any]]) -> str | None:
    text = mask_visual_text(message).lower()
    if ".svg" in text:
        merged = [dict(item, rel=item["vector"], name=Path(item["vector"]).name)
                  for item in merged if item.get("vector")]
    matches = [item["rel"] for item in merged if any(
        re.search(r"(?<![a-z0-9_./-])"+re.escape(n.lower())+r"(?![a-z0-9_.-])",text)
        for n in (item["rel"],item["name"],Path(item["name"]).stem))]
    if len(matches)==1:
        return matches[0]
    if matches or re.search(r"\.(?:png|svg|jpeg|jpg|webp)|merged_figures/",text):
        return None
    return merged[0]["rel"] if len(merged)==1 or merged and "最新" in text else None


def apply_merge_options(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = {**DEFAULT_MERGE_OPTIONS, **base}
    for key, val in patch.items():
        if val is None:
            continue
        if key == "custom_labels" and isinstance(val, dict):
            labels = dict(merged.get("custom_labels") or {})
            labels.update({str(k): str(v) for k, v in val.items()})
            merged["custom_labels"] = labels
        else:
            merged[key] = val
    if merged.get("label_mode") != "custom":
        merged["custom_labels"] = {}
    return merged


def _checked_revision(root, rel, original):
    from .image_edits import read_edit
    from .plot_edit_service import _load_existing_config, PlotEditError
    from .plot_versioning import file_digest
    from fastapi import HTTPException

    path = root / rel
    if not path.is_file() or path.resolve() != path or path.parent.parent != root / "edited_plots":
        return False
    try:
        if path.parent.name.startswith("revision-semantic-"):
            record = _load_existing_config(path, root)
        else:
            record = read_edit(root, path).get("record")
        return bool(record and record.get("source_rel") == original
                    and record.get("source_sha256") == file_digest(root / original))
    except (HTTPException, PlotEditError, ValueError, OSError):
        return False


def list_mergeable_images(output_root: Path, *, limit=None, include_svg=False, message=""):
    from .plot_versioning import current_files, find_effective_plot_rel
    from .paper_figure_service import verified_vectors

    root = output_root.resolve()
    files = list(current_files(root, "*"))
    names = {str(f.relative_to(root)) for f in files}
    from .plot_versioning import _recorded_source
    requested = set()
    for match in re.finditer(r"edited_plots/revision-(?:semantic|editable|plotly)-[a-f0-9]{32}/[^/，、；\n]+?\.(?:png|svg)", message):
        rel = str(Path(match[0]).with_suffix(".png"))
        if (root / rel).resolve() != root / rel:
            continue
        try:
            original = _recorded_source(root, rel)
        except (ValueError, OSError):
            continue
        if original in names and _checked_revision(root, rel, original):
            requested.add(rel)
    pairs = verified_vectors(root, names) if include_svg else {}
    paired = set(pairs.values())
    found = []
    for path in files:
        rel = str(path.relative_to(root))
        if rel in paired or (path.suffix.lower() not in IMAGE_SUFFIXES and
                            not (include_svg and path.suffix.lower()==".svg" and str(path.with_suffix(".png").relative_to(root)) not in names)):
            continue
        current = rel
        if path.suffix.lower()==".png":
            try:
                current = find_effective_plot_rel(root, rel)["effective_rel"] or rel
            except (OSError, ValueError) as exc:
                import logging
                logging.getLogger(__name__).warning("图件版本无法核实，跳过 %s：%s", rel, exc)
                continue
        if current != rel and not _checked_revision(root, current, rel):
            current = rel
        stat = (root/current).stat()
        found.append(dict(rel=current, original=rel, vector=pairs.get(current), name=path.name, stem=path.stem,
                          plot_type=plot_type_from_source(root,rel), modified=stat.st_mtime, size=stat.st_size,
                          in_edited=current!=rel))
    for rel in sorted(requested - {row["rel"] for row in found}):
        path = root / rel
        found.append(dict(rel=rel, name=path.name, stem=path.stem, modified=path.stat().st_mtime,
                          in_edited=True, explicit_only=True))
    if include_svg:
        edits = {row["rel"] for row in found if row["in_edited"]}
        for name, vector in verified_vectors(root, edits).items():
            pairs[name] = vector
        for row in found:
            row["vector"] = pairs.get(row["rel"])
    add_gallery_names(root, found)
    return sorted(found,key=lambda row:row["modified"],reverse=True)[:limit]


def merge_selection(message, images):
    return select_images(mask_visual_text(message), images)


def resolve_merge_image_rels(message: str, images: list[dict[str, Any]]) -> list[str]:
    rels, missing = merge_selection(message, images)
    return [] if missing else rels


def bind_edited_sources(message, images, selected, revisions, failures):
    """只绑定本条消息内已成功发布且仍有效的版本。"""
    from agent_c.plotting.image_grid import ImageMergeError
    from .plot_edit_registry import image_mentions

    failed = set(failures)
    originals = {row.get("original") for row in images}
    for request in failures:
        if request not in originals:
            for ref in image_mentions(mask_visual_text(request), images):
                failed.update(row.get("original", row["rel"]) for row in ref.matches)
    by_path = {row[key]: row for row in images for key in ("original", "rel", "vector") if row.get(key)}
    # “原图”只修饰对应的那一张，不能让整项拼图退回到修改前。
    prefer_original = set()
    text = mask_visual_text(message)
    if re.search(r"原图|修改前|原版", text):
        for ref in image_mentions(text, images):
            if len(ref.matches) != 1:
                continue
            before, after = text[:ref.start], text[ref.end:]
            if (re.search(r"(?:修改前|原版|原图)的?\s*$", before)
                    or re.match(r"\s*(?:图)?的?(?:原图|原版)", after)):
                row = ref.matches[0]
                prefer_original.add(row.get("original", row["rel"]))
    bound = []
    for rel in selected:
        row = by_path[rel]
        source = row.get("original", rel)
        if source in prefer_original:
            bound.append(source)
            continue
        if source in failed:
            raise ImageMergeError(f"{source} 尚未改好，已暂缓这项拼图。")
        if source in revisions:
            if row["rel"] != revisions[source]:
                raise ImageMergeError("改图版本已变化，请重新选择子图。")
            if rel != row.get("vector"):
                rel = revisions[source]
        bound.append(rel)
    return bound


def _layout_value(token):
    # 非整数和过长输入保留原文，交给对应的普通拼图或论文组图检查。
    return int(token) if token.isdecimal() and len(token) <= 4 else token


def parse_merge_options(message: str) -> dict[str, Any]:
    """从消息解析拼图参数；仅包含用户明确提到的字段。"""
    text = mask_visual_text(message or "").strip()
    lower = text.lower()
    opts: dict[str, Any] = {}

    # 标签大小写：用原文大小写判断；禁止裸匹配 abc（会误伤 ABCD.lower()）
    if re.search(r"不要标签|无标签|no\s+labels?", lower):
        opts["label_mode"] = "none"
    else:
        has_upper_panel = bool(
            re.search(r"ABCD", text)  # 勿用 \\b：中文「标签为ABCD」无 ASCII 词界
            or re.search(r"(?<![A-Za-z])A\s*[,，、/]\s*B(?![A-Za-z])", text)
            or re.search(r"['\"]A['\"]\s*[,，、]\s*['\"]B['\"]", text)
            or re.search(r"大写标签|标签(?:改成|改为|换成|用)?大写|upper(?:\s*case)?\s*labels?", lower)
        )
        has_lower_panel = bool(
            (re.search(r"abcd", text) and not re.search(r"ABCD", text))
            or re.search(r"(?<![A-Za-z])a\s*[,，、/]\s*b(?![A-Za-z])", text)
            or re.search(r"小写标签|标签(?:改成|改为|换成|用)?小写|lower(?:\s*case)?\s*labels?", lower)
        )
        if has_upper_panel:
            opts["label_mode"] = "upper"
        elif has_lower_panel:
            opts["label_mode"] = "lower"
        elif re.search(r"数字标签|numeric\s+labels?", lower):
            opts["label_mode"] = "num"
        elif re.search(r"自定义标签|custom\s+labels?", lower):
            opts["label_mode"] = "custom"

    # 标签字号：支持「标签大小为150」「字号350」「label font size 350」
    # 注意：勿把 figure size / 150×150 mm 当成标签字号
    font_size = None
    m = re.search(
        r"(?:子图)?标签.{0,24}?(?:字号|大小|字体)\s*(?:改为|改成|设为|为|是|=|:|：)?\s*(-?\d+(?:\.\d+)?)",
        text,
    )
    if m:
        font_size = _layout_value(m.group(1))
    if font_size is None:
        m = re.search(
            r"(?:字号|字体大小)\s*(?:改为|改成|设为|为|是|=|:|：)?\s*(-?\d+(?:\.\d+)?)",
            text,
        )
        if m and re.search(r"(?:标签|子图|label|legend)", lower):
            font_size = _layout_value(m.group(1))
    if font_size is None:
        m = re.search(
            r"(?:label|legend|subplot)\s*(?:font\s*)?size\s*(?:of\s*)?(-?\d+(?:\.\d+)?)",
            lower,
        )
        if m:
            font_size = _layout_value(m.group(1))
    if font_size is not None and not re.search(
        r"(?:figure|画布|整图|输出)\s*size|"
        r"\d+\s*[×xX]\s*\d+\s*mm|"
        r"\d+\s*mm\b",
        lower,
    ):
        opts["label_font_size"] = font_size
    elif font_size is not None and re.search(
        r"(?:标签|子图标签|label|legend).{0,40}" + re.escape(str(font_size)),
        text,
        re.IGNORECASE,
    ):
        # 「标签…350」即使同句有 mm，也以标签字号为准
        opts["label_font_size"] = font_size

    m = re.search(r"(-?\d+(?:\.\d+)?)\s*列", text)
    if m:
        opts["cols"] = _layout_value(m.group(1))
    else:
        m = re.search(r"([一二两三四五六七八九十]+)\s*列", text)
        if m:
            token = m.group(1)
            if token in _CN_COLS:
                opts["cols"] = _CN_COLS[token]
        else:
            m = re.search(r"(-?\d+(?:\.\d+)?)\s*[-–]?\s*columns?", lower)
            if m:
                opts["cols"] = _layout_value(m.group(1))
            else:
                m = re.search(r"(?<!\d)(\d{1,2})\s*[×xX]\s*(\d{1,2})(?!\d|\s*(?:mm|cm|px|厘米|毫米|像素))", text)
                if m:
                    # 行数 × 列数
                    opts["cols"] = _layout_value(m.group(2))
                elif re.search(r"一行|一排|single\s+row|one\s+row", lower):
                    opts["cols"] = 99
                elif re.search(r"一列|single\s+column|one\s+column", lower):
                    opts["cols"] = 1
                elif re.search(r"两列|二列", text):
                    opts["cols"] = 2
                elif re.search(r"三列", text):
                    opts["cols"] = 3

    m = re.search(r"间距\s*(?:改为|为|改成|设为)?\s*(-?\d+(?:\.\d+)?)", text)
    if m:
        opts["gap"] = _layout_value(m.group(1))

    custom: dict[str, str] = {}
    for m in re.finditer(
        r"(?:第\s*([一二两三四12345678910]+)\s*(?:张|个|幅)|标签\s*([A-Da-d]))(?:的)?标签?(?:改成|改为|换成|设为|为)\s*[「\"']?([^」\"'\n,，]+)",
        text,
    ):
        idx_raw = m.group(1) or m.group(2)
        label_text = m.group(3).strip()
        if not label_text:
            continue
        if idx_raw in _CN_COLS:
            custom[str(_CN_COLS[idx_raw] - 1)] = label_text
        elif idx_raw.isdigit():
            custom[str(int(idx_raw) - 1 if int(idx_raw) > 0 else int(idx_raw))] = label_text
        elif len(idx_raw) == 1 and idx_raw.upper() in "ABCD":
            custom[str(ord(idx_raw.upper()) - ord("A"))] = label_text
    if custom:
        opts["custom_labels"] = custom
        opts["label_mode"] = "custom"

    return opts


__all__ = [
    "DEFAULT_MERGE_OPTIONS",
    "looks_like_image_merge_request",
    "looks_like_merged_figure_edit_request",
    "list_mergeable_images",
    "list_merged_figures",
    "resolve_merge_image_rels",
    "resolve_merged_figure_target",
    "apply_merge_options",
    "parse_merge_options",
    "compute_cols",
]
