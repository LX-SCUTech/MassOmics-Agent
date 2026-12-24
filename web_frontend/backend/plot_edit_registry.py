"""网页改图指令、目标图片和版本选择。图型与数据源由共享注册表提供。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_c.plotting.gallery import REGISTRY as _display_registry
from agent_c.plotting.plot_edit_registry import (
    PLOT_ALIASES, PLOT_STEM_ALIASES,
    WEB_PLOT_SPECS as PLOT_SPECS, WEB_REGISTRY as _registry, PlotSpec,
    _NETWORK_DATA_ALIASES, plot_data_files_ready, plot_spec_data_ready,
    resolve_plot_data_file,
)
from web_frontend.backend.session_storage import EDITED_PLOTS_SUBDIR
from web_frontend.backend.plot_versioning import find_effective_plot_rel
from agent_c.plotting.literature_evidence import looks_like_literature_plot_restyle

get_plot_spec = _registry.get_plot_spec
plot_type_from_stem = _registry.plot_type_from_stem
plot_type_from_source = _display_registry.plot_type_from_source


def _png_stem(name: str) -> str:
    return Path(name).stem


def _resolve_edited_plots_match(output_root: Path, basename: str) -> str | None:
    """在 edited_plots 中按文件名/逻辑底图解析，优先当前生效版本。

    用户常传 ``cosine_distribution_edited.png``：该文件只在 edited_plots，
    若此处缺失会误落到分析原图，连续改图会丢掉上一版标题等配置。
    """

    name = Path(str(basename or "").strip()).name
    if not name or not name.lower().endswith(".png"):
        return None

    # 1) 版本指针 / 最新 intent|edited
    eff = find_effective_plot_rel(output_root, name)
    effective = eff.get("effective_rel")
    if effective and (output_root / effective).is_file():
        return str(effective)

    # 2) edited_plots 精确文件名
    edit_dir = output_root / EDITED_PLOTS_SUBDIR
    exact = edit_dir / name
    if exact.is_file():
        return exact.relative_to(output_root).as_posix()

    return None


def resolve_plot_source_rel(
    output_root: Path,
    source_rel: str | None = None,
    *,
    hint_message: str | None = None,
) -> str:
    """将 Agent/用户给出的路径规范化为 outputspace 内真实 PNG 相对路径。

    LLM 常只传 ``cosine_distribution.png``，实际文件可能在
    ``molecular_network_results/cosine_distribution.png``。
    若存在 edited_plots 中的 intent/edited 版，优先返回当前生效版本。
    """
    rel = str(source_rel or "").strip().lstrip("/")
    if rel:
        candidate = (output_root / rel).resolve()
        if not candidate.is_relative_to(output_root.resolve()):
            raise ValueError("图片不在本次运行目录中")
        if candidate.is_file() and candidate.suffix.lower() == ".png":
            info = find_effective_plot_rel(output_root, rel)
            return str(info.get("effective_rel") or rel)

        if "/" in rel:
            raise ValueError(f"指定图片不存在：{rel}")
        basename = Path(rel).name
        edited_hit = _resolve_edited_plots_match(output_root, basename)
        if edited_hit:
            return edited_hit

    plots = list_editable_plots(output_root)
    if rel and plots:
        stem = _png_stem(basename)
        by_stem = [
            item
            for item in plots
            if item["stem"] == stem or item["stem"].startswith(f"{stem}_")
        ]
        if len(by_stem) > 1:
            raise ValueError("匹配到多张图片，请指定完整相对路径")
        if by_stem:
            info = find_effective_plot_rel(output_root, by_stem[0]["rel"])
            return str(info.get("effective_rel") or by_stem[0]["rel"])

        raise ValueError(f"无法在本次运行中找到图片：{rel}")

    if not plots:
        raise ValueError(
            "未找到可 Agent 改图的图片。请先完成分析生成结果图。"
        )

    hint = " ".join(part for part in (hint_message, source_rel) if part and str(part).strip())
    if hint.strip():
        target = resolve_plot_target(hint, plots)
        if target:
            info = find_effective_plot_rel(output_root, target)
            return str(info.get("effective_rel") or target)

    label = rel or hint_message or "?"
    raise ValueError(f"无法在 output 目录中定位 PNG：{label}")


def list_editable_plots(output_root: Path) -> list[dict[str, Any]]:
    """扫描 outputspace 中可 Agent 改图的 PNG。

    - 语义图（有 PlotSpec + 数据 CSV）：edit_mode=semantic
    - 其余结果 PNG（含分子网络附加图）：edit_mode=generic
    同名图片保留完整相对路径，不能跨比较按时间替换。
    """
    from web_frontend.backend.session_storage import MERGED_FIGURES_SUBDIR

    if not output_root.is_dir():
        return []
    found: list[dict[str, Any]] = []
    from .plot_versioning import current_files
    output_root = output_root.resolve()
    for png in current_files(output_root,"*.png"):
        rel_parts = png.relative_to(output_root).parts
        if rel_parts and rel_parts[0] in {EDITED_PLOTS_SUBDIR, MERGED_FIGURES_SUBDIR}:
            continue
        stem = png.stem
        # 跳过明显中间产物命名
        if stem.endswith("_edited") or stem.startswith("tmp_"):
            continue
        rel = png.relative_to(output_root).as_posix()
        from .gallery import confirmed_binding
        binding = confirmed_binding(output_root, png)
        data = (output_root / binding["data_dir"]) if binding else png.parent
        plot_type = binding["plot_type"] if binding else plot_type_from_stem(stem, data)
        spec = get_plot_spec(plot_type or "") if plot_type else None
        edit_mode = "generic"
        title = stem.replace("_", " ")
        if spec and plot_spec_data_ready(data, spec, source_stem=stem, config=binding):
            edit_mode = "semantic"
            title = spec.default_title
            plot_type = spec.plot_type
        elif plot_type:
            # 已注册但缺数据文件：仍可通用改标题
            edit_mode = "generic"
            title = spec.default_title if spec else title
        found.append(
            {
                "rel": rel,
                "name": png.name,
                "stem": stem,
                "plot_type": plot_type or "generic",
                "title": title,
                "edit_mode": edit_mode,
                "modified": png.stat().st_mtime,
            }
        )
    add_gallery_names(output_root, found)
    return sorted(found, key=lambda item: item["modified"], reverse=True)


_PLOT_EDIT_INTENT_RE = re.compile(
    r"(?:"
    r"改图|修改(?:一下)?图|调整(?:一下)?图|更改?图|美化图|"
    r"标题改|标题改为|标题改成|标题修改为|标题为|改(?:一下)?标题|修改.*标题|更换标题|"
    r"颜色|色号|配色|调色|着色|上色|字体|字号|图例|"
    r"用\s*#|#[0-9a-fA-F]{3,8}\b|"
    r"改成|改为|换成|用.{0,8}色|"
    r"按.{0,12}(?:着色|上色)|聚类|k[\s-]*means|"
    r"直方图|分布图|拓扑图|热图|气泡图|"
    r"重新绘|重绘|重新作图|重新生成图|"
    r"edit\s+(?:the\s+)?plot|change\s+(?:the\s+)?title|recolor|color\s+by|font\s+size|plot\s+style"
    r")",
    re.IGNORECASE,
)

_PLOT_REFERENCE_RE = re.compile(
    r"(?:"
    r"pca|plsda|pls-da|主成分|火山|volcano|vip|热图|heatmap|"
    r"余弦|cosine|相似度|度数|分布图|拓扑|topology|"
    r"pearson|皮尔逊|fbmn|mass2motif|motif|化学类别|注释传播|kegg|气泡|"
    r"s-?plot|opls|roc|auc|venn|韦恩|维恩|离群|outlier|置换|permutation|"
    r"pca_plot|volcano_plot|cosine_distribution|degree_distribution|family_size|"
    r"network_topology|chemical_class|annotation_propagation|precursor_mass|"
    r"[\w.-]+\.png"
    r")",
    re.IGNORECASE,
)
_PLOT_STYLE_RE = re.compile(
    r"(?:标题|字号|字体|颜色|色号|配色|着色|上色|图例|聚类|改成|改为|换成|用\s*#|#[0-9a-fA-F]{3,8}|color\s+by)",
    re.IGNORECASE,
)


def looks_like_plot_edit_request(message: str) -> bool:
    text = (message or "").strip()
    if not text:
        return False

    # 全流程分析请求（如「对 raw 进行分析包括 xcms 和分子网络」）不是改图
    if re.search(r"(?:进行|执行|跑|开始|继续).{0,12}分析", text):
        if not re.search(r"标题|颜色|色号|配色|#|改成|改为|改图|字号|字体|直方图|分布图", text):
            return False

    if looks_like_literature_plot_restyle(text):
        return True
    from agent_c.plotting.volcano_instruction import volcano_action
    if volcano_action(text) == "reference":
        return True
    if _PLOT_REFERENCE_RE.search(text) and re.search(r"改.{0,4}色", text):
        return True
    if _PLOT_EDIT_INTENT_RE.search(text):
        return True
    if _PLOT_REFERENCE_RE.search(text) and _PLOT_STYLE_RE.search(text):
        return True
    return False


def split_plot_edit_lines(message: str) -> list[str]:
    """将一条消息拆成多条改图指令（按换行）。"""
    text = (message or "").strip()
    if not text:
        return []
    from .analysis_intent import mask_visual_text
    breaks = [m.start() for m in re.finditer(r"\n", mask_visual_text(text))]
    parts = [text[start+1:end] for start, end in zip([-1, *breaks], [*breaks, len(text)])]
    lines: list[str] = []
    for part in parts:
        line = re.sub(r"^\s*\d+[.、)\]]\s*", "", part.strip())
        if line:
            lines.append(line)
    if len(lines) <= 1:
        return [text] if looks_like_plot_edit_request(text) else []
    return [line for line in lines if looks_like_plot_edit_request(line)]


def add_gallery_names(root, rows):
    """只对已有候选补充核实后的展示名称，不能据此指定数据或更改编辑方式。"""
    from .gallery import verified_images, _from_record

    names = set()
    by_path = {}
    for row in rows:
        rel = row.get("original") or row["rel"]
        path = Path(rel)
        if path.parts[0] == "custom_figures":
            names.add((path.parent / "source.json").as_posix())
        elif path.parent.name == "figures":
            names.add((path.parent.parent / "agent_c_manifest.json").as_posix())
        else:
            continue
        names.add(rel)
        by_path[rel] = row
    for pair, record, custom, merged in verified_images(root, names):
        row = by_path.get(pair.get("png"))
        if row is None:
            continue
        info = _from_record(record, custom, merged)
        labels = {info["name"]}
        if not custom and isinstance(record.get("figure_id"), str):
            labels.add(record["figure_id"])
        if info["type"]:
            row["display_type"] = info["type"]
            labels.update(info["type_labels"])
        if info["groups"]:
            labels.update(f"{name} · {info['groups']}" for name in list(labels) if name)
        row["display_names"] = sorted(
            name for name in labels if name and not re.search(r"\.(png|svg|jpe?g|gif|webp)$", name, re.I)
        )


@dataclass
class ImageMention:
    start: int
    end: int
    name: str
    matches: list[dict]


def image_mentions(text, images):
    """完整路径、文件名、展示名、图型别名共用同一套消歧规则，按用户顺序返回。"""
    lookup = {}
    for item in images:
        keys = [item["rel"], item.get("vector")]
        if not item.get("explicit_only"):
            spec = _display_registry.get_plot_spec(item.get("plot_type", ""))
            if spec:
                keys.extend([spec.label_zh, spec.label_en, spec.plot_type])
            keys.extend([item["name"], item["stem"], item.get("original"), *item.get("display_names", ())])
            if item.get("vector"):
                keys.append(Path(item["vector"]).name)
        for key in keys:
            if key:
                lookup.setdefault(key.lower(), {})[item["rel"]] = item
    for alias, stem in PLOT_ALIASES.items():
        kind = _display_registry.stems.get(stem)
        matches = [row for row in images if not row.get("explicit_only") and (
            row["stem"] == stem or row["stem"].startswith(stem + "_")
            or (kind and kind in (row.get("plot_type"), row.get("display_type"))))]
        if len(matches) > 1 and not any("original" in row for row in matches):
            matches = [row for row in matches if row.get("in_edited")] or matches
        targets = lookup.setdefault(alias.lower(), {})
        for row in matches:
            targets[row["rel"]] = row
    pattern = "|".join(map(re.escape, sorted(lookup, key=len, reverse=True)))
    for m in re.finditer(r"(?<![a-z0-9_./-])(?:" + pattern + r")(?![a-z0-9_./-])", text.lower()):
        yield ImageMention(m.start(), m.end(), text[m.start():m.end()], list(lookup[m[0]].values()))


def unmatched_images(text, mentions):
    """把已识别名称从原句遮住，保留未识别的文件、图名和并列项。"""
    for ref in reversed(mentions):
        text = text[:ref.start] + "@" + text[ref.end:]
    text = re.sub(r"@[^\S\n]*(?:得分图|分布图|图片|图|plots?|figures?)?", "@", text, flags=re.I)
    text = re.sub(
        r"论文组图|组图|拼图|改图|合并图[片像]?|所有图片?|全部图片?|每张图|每一张图|子图|这张图|原图|结果图|一张图|大图",
        " ", text,
    )
    unknown = re.findall(
        r"[^\s，,、；;和与@]+?\.(?:png|svg|jpe?g|gif|webp)|[\w-]+?图(?!例|注|内|片|像)|[a-z-]+\s+(?:plot|chart)\b",
        text, re.I,
    )
    # 并列项也可以是没有文件后缀的短名称。不要把单独的排版要求当成图名。
    if "@" in text:
        for part in re.split(r"、|以及|和|与|\band\b|\+|&|,(?!\s*\d)", text, flags=re.I):
            if "@" in part:
                continue
            target = re.split(r"[，,。；;\n]|的顺序|的标题|拼在|拼成|做论文", part)[0].strip()
            if target and not re.search(
                r"标题|字号|标签|字体|颜色|配色|行|列|宽度|高度|间距|顺序|图例|大小|布局|改成|改为|"
                r"font|labels?|columns?|gap|spacing|exclude|except|only", target, re.I,
            ):
                unknown.append(target)
    cleaned = [re.sub(r"^(?:合并|排除|以及|和|与|把|将|请|不要|除了|merge\s+)+", "", name, flags=re.I).strip()
               for name in unknown]
    return list(dict.fromkeys(name for name in cleaned if name))


def resolve_plot_target(message: str, plots: list[dict[str, Any]]) -> str | None:
    from .analysis_intent import mask_visual_text

    text = mask_visual_text(message)
    mentions = list(image_mentions(text, plots))
    if unmatched_images(text, mentions) or any(len(m.matches) != 1 for m in mentions):
        return None
    targets = {m.matches[0]["rel"] for m in mentions}
    if len(targets) == 1:
        return targets.pop()
    if not mentions and len(plots) == 1 and re.search(r"这张图|当前图|^\s*(?:请)?(?:改标题|重绘$|标题改)", text):
        return plots[0]["rel"]
    return None


_ALL_IMAGES = re.compile(
    r"(?:所有|全部|每一张|每张)(?:的)?(?:结果图|子图|图片?|照片)|全部(?=合并|拼在一起)|"
    r"(?<=合并)全部(?=$|[，。；,; ])|\ball\s+(?:images?|figures?|plots?)\b", re.I,
)
_EXCLUDE = re.compile(
    r"排除|去掉|不含|不包括|不要|别|不合并|不选|不拼|不改|不修改|除(?:了)?|except\b|excluding\b|without\b|do not|don't", re.I,
)
_INCLUDE = re.compile(r"(?:只|再|请|仅)(?:合并|拼|选|用|修改)|以?外|[，,；;。\n]")


def _excluded(prefix):
    return bool(_EXCLUDE.search(_INCLUDE.split(prefix)[-1]))


def select_images(text, images):
    """按用户顺序解析子图。明确全选才扩展范围，有排除要求时先扣除。"""
    refs = list(image_mentions(text, images))
    missing = unmatched_images(text, refs)
    all_images = any(
        not _excluded(text[:m.start()])
        and not re.match(r"\s*(?:都)?(?:不要|别|不合并|不拼|不选|不改)", text[m.end():])
        for m in _ALL_IMAGES.finditer(text)
    )
    selection, excluded = {}, set()
    for ref in refs:
        if len(ref.matches) != 1:
            missing.append(ref.name)
            continue
        row = ref.matches[0]
        if _excluded(text[:ref.start]):
            excluded.add(row["rel"])
            continue
        word = ref.name.lower()
        rel = row.get("vector") or row["rel"]
        if word.endswith(".png"):
            original = row.get("original") or row["rel"]
            rel = original if word in {original.lower(), row["name"].lower()} else row["rel"]
        selection[row["rel"]] = rel
    if all_images and not re.search(r"(?:只|仅)(?:合并|选|拼|修改)|\bonly\b", text, re.I):
        for row in images:
            if not row.get("explicit_only"):
                selection.setdefault(row["rel"], row.get("vector") or row["rel"])
    return [rel for key, rel in selection.items() if key not in excluded], list(dict.fromkeys(missing))


def is_redraw_only_request(message: str) -> bool:
    """只要求重绘、没有标题/颜色/字号等样式指令。"""
    text = (message or "").strip()
    if not text:
        return False
    if re.search(r"标题|颜色|色号|配色|字号|字体|椭圆|图例|坐标", text):
        return False
    if re.search(r"title|color|palette|font|legend|ellipse", text, flags=re.IGNORECASE):
        return False
    compact = re.sub(r"\s+", "", text)
    return bool(
        re.fullmatch(
            r"(请)?(帮我)?(重新|再次)?(绘制|重绘|画|出图|redraw|rerender)"
            r"(一下|一遍)?(所有|全部|每一张|每张|all)?(的)?(图片|图|figures?|plots?)?[。.!！]*",
            compact,
            flags=re.IGNORECASE,
        )
    )


def extract_plot_edit_tasks(
    message: str,
    plots: list[dict[str, Any]],
) -> list[tuple[str, str]]:
    """解析为 (source_rel, instruction) 列表，支持一条消息改多张图。"""
    if not plots:
        return []
    from .analysis_intent import mask_visual_text, split_title_instruction
    lines = split_plot_edit_lines(message)
    if not lines:
        if not looks_like_plot_edit_request(message):
            return []
        lines = [message]

    tasks: list[tuple[str, str]] = []
    grouped = {}
    unresolved = []
    def collect(rel, text):
        if rel:
            grouped.setdefault(rel, []).append(text)
        else:
            unresolved.append(("", text))

    for line in lines:
        text = mask_visual_text(line)
        if _ALL_IMAGES.search(text) or _EXCLUDE.search(text):
            rels, missing = select_images(text, plots)
            if missing or not rels:
                collect(None, line)
            else:
                for rel in rels:
                    collect(rel, line)
            continue
        refs = list(image_mentions(text, plots))
        if len(refs) < 2:
            collect(resolve_plot_target(line, plots), line)
            continue
        if unmatched_images(text, refs) or any(len(ref.matches) != 1 for ref in refs):
            collect(None, line)
            continue
        # 分句分别指定样式时仅向对应的图发送该段，独立的全局要求共用。
        ends = [m.start() for m in re.finditer(r"[;；，,。]", text)] + [len(line)]
        start = 0
        local, shared = [], []
        for end in ends:
            part = line[start:end].strip()
            targets = {ref.matches[0]["rel"] for ref in refs if start <= ref.start < end}
            if targets:
                local.append((targets, part))
            elif part:
                shared.append(part)
            start = end + 1
        if len(local) == 1:
            for ref in refs:
                collect(ref.matches[0]["rel"], line)
        elif all(len(targets) == 1 for targets, _ in local):
            for targets, part in local:
                collect(next(iter(targets)), "；".join([part, *shared]))
        else:
            collect(None, line)
    for rel, requests in grouped.items():
        titles = {value for request in requests if (value := split_title_instruction(request)[0])}
        if len(titles) > 1:
            unresolved.append(("", f"{rel} 收到多个不同标题，请明确保留哪一个"))
        else:
            tasks.append((rel, "；".join(dict.fromkeys(requests))))
    return tasks + unresolved
