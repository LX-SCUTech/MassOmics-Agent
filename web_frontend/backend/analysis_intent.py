"""解析聊天改图需求，不参与分析规划和工具参数选择。"""
from __future__ import annotations

import re
from typing import Any

from web_frontend.backend.session_metadata import match_color_by_column

_CLUSTER_RE = re.compile(
    r"(?:"
    r"聚(?:成|为|成了)?\s*(\d+)\s*类|"
    r"(?:k[\s-]*means|聚类)\s*(?:成|为|分成)?\s*(\d+)|"
    r"(?:分成|分为|划分成)\s*(\d+)\s*类|"
    r"cluster(?:\s*(?:into|to))?\s*(\d+)|"
    r"(\d+)\s*(?:个)?(?:类|簇|clusters?)"
    r")",
    re.IGNORECASE,
)

_COLOR_BY_RE = re.compile(
    r"(?:"
    r"按\s*([A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)\s*(?:着色|上色|染色|配色|颜色|作色)|"
    r"(?:着色|上色|染色|作色)\s*(?:字段|列|维度)?\s*(?:改?为|改成|换成|用)?\s*([A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)|"
    r"color\s*(?:by|with)\s+([A-Za-z_][\w]*)|"
    r"(?:用|换成|改为)\s*([A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)\s*(?:着色|上色|作色)"
    r")",
    re.IGNORECASE,
)

_TIME_HINT_RE = re.compile(r"时间|时序|time\s*series|timepoint|time\s*point", re.IGNORECASE)
_BATCH_HINT_RE = re.compile(r"batch|批次", re.IGNORECASE)
_GROUP_HINT_RE = re.compile(r"分组|组别|(?<![a-z])group(?![a-z])|类别|class", re.IGNORECASE)
_CLUSTER_HINT_RE = re.compile(r"聚类|k[\s-]*means|cluster", re.IGNORECASE)
_COLORING_HINT_RE = re.compile(
    r"着色|上色|染色|作色|配色|color\s*by|按.{0,12}(?:色|cluster|聚类|batch|时间|组别|分组|化学|家族|度数|degree)",
    re.IGNORECASE,
)

_TOP_N_RE = re.compile(
    r"(?:top\s*|前\s*|展示\s*|显示\s*)(\d+)\s*(?:个|条|项)?",
    re.IGNORECASE,
)

# scores 默认 stems
DEFAULT_COLORING_STEMS = ("pca_plot", "plsda_plot")

# 支持改图映射的图类型
INTENT_PLOT_TYPES = frozenset(
    {
        "pca",
        "plsda",
        "volcano",
        "vip_bar",
        "heatmap_vip",
        "network_topology",
        "family_size",
        "chemical_class_distribution",
        "family_chemical_consensus",
        "fbmn_group_intensity",
        "kegg_bubble",
        "kegg_dotplot",
        "kegg_barplot",
        "mass2motif_overview", "mass2motif_association", "motif_spectrum_heatmap", "rf_importance",
        "degree_hist",
        "cosine_hist",
        "pearson_hist",
        "precursor_mass_diff",
    }
)

# 拓扑图 color_by 别名 → 规范列名
_TOPOLOGY_COLOR_ALIASES: dict[str, str] = {
    "family": "family",
    "molecular_family": "family",
    "分子家族": "family",
    "家族": "family",
    "degree": "degree",
    "度数": "degree",
    "化学类": "chemical_category",
    "化学类别": "chemical_category",
    "chemical": "chemical_category",
    "chemical_category": "chemical_category",
    "chemical_class": "chemical_category",
    "log2fc": "log2FC",
    "log2FC": "log2FC",
    "fc": "log2FC",
    "倍变": "log2FC",
}

_CHANNEL_ALIASES: dict[str, str] = {
    "count": "count",
    "Count": "count",
    "数量": "count",
    "neglog10": "neglog10",
    "fdr": "neglog10",
    "-log10": "neglog10",
    "pvalue": "neglog10",
    "显著性": "neglog10",
    "n_spectra": "n_spectra",
    "谱图数": "n_spectra",
    "load": "load",
    "载荷": "load",
    "log2fc": "log2FC",
    "log2FC": "log2FC",
    "neglog10p": "neglog10p",
}

def _extract_cluster_n(text: str) -> int | None:
    match = _CLUSTER_RE.search(text)
    if not match:
        return None
    for g in match.groups():
        if g and str(g).isdigit():
            n = int(g)
            return n
    return None


def _hint_to_color_by(text: str) -> str | None:
    """无明确列名时，用常见语义提示推断 color_by 别名。"""
    if re.search(r"化学类|chemical\s*class|chemical_category", text, re.IGNORECASE):
        return "chemical_category"
    if re.search(r"分子家族|molecular_family|(?<![a-z])family(?![a-z])", text, re.IGNORECASE):
        if _COLORING_HINT_RE.search(text) or "拓扑" in text or "topology" in text.lower():
            return "family"
    if re.search(r"度数|degree", text, re.IGNORECASE) and _COLORING_HINT_RE.search(text):
        return "degree"
    if re.search(r"log2?\s*f[co]|倍变", text, re.IGNORECASE) and _COLORING_HINT_RE.search(text):
        return "log2FC"
    if _TIME_HINT_RE.search(text):
        return "time"
    if _BATCH_HINT_RE.search(text):
        return "batch"
    if _GROUP_HINT_RE.search(text) and _COLORING_HINT_RE.search(text):
        return "group"
    return None


def _infer_target_stems(text: str) -> list[str]:
    lower = text.lower()
    stems: list[str] = []

    def add(*items: str) -> None:
        for item in items:
            if item not in stems:
                stems.append(item)

    if re.search(r"拓扑|topology", text, re.IGNORECASE):
        add("network_topology")
    if re.search(r"火山|volcano", text, re.IGNORECASE):
        add("volcano_plot")
    if re.search(r"(?<![a-z])vip(?![a-z])|vip\s*得?分|变量重要", text, re.IGNORECASE):
        add("vip_scores")
    if re.search(r"热图|heatmap", text, re.IGNORECASE) and re.search(
        r"vip|重要", text, re.IGNORECASE
    ):
        add("heatmap_top_vip")
    if re.search(r"家族大小|family\s*size", text, re.IGNORECASE):
        add("family_size_distribution")
    if re.search(r"化学类|chemical\s*class", text, re.IGNORECASE):
        add("chemical_class_distribution")
        if "拓扑" in text or "topology" in lower:
            add("network_topology")
    if re.search(r"kegg|气泡|富集", text, re.IGNORECASE):
        add("kegg_compound_bubble")
    if re.search(r"mass2motif|motif|谱图关联热图", text, re.IGNORECASE):
        if re.search(r"载荷|代表谱图数|load|n_spectra", text, re.I):
            add("mass2motif_overview")
        elif re.search(r"单表|谱图关联热图|motif_spectrum_heatmap|motif\s+heatmap", text, re.I):
            add("motif_spectrum_heatmap")
        elif not re.search(r"网络|碎片图|network|fragments", text, re.I):
            add("mass2motif_association")
    if re.search(r"随机森林|rf[_ ]importance|random forest", text, re.I):
        add("rf_importance")
    if re.search(r"组强度|group\s*intensity|fbmn", text, re.IGNORECASE):
        add("fbmn_group_intensity")
    if re.search(r"\bpca\b|主成分", text, re.IGNORECASE):
        add("pca_plot")
    if re.search(r"pls-?da|plsda", text, re.IGNORECASE):
        add("plsda_plot")
    if re.search(r"pearson|皮尔逊", text, re.IGNORECASE):
        add("pearson_distribution")
    if re.search(r"余弦|cosine", text, re.IGNORECASE):
        add("cosine_distribution")

    # 仅着色意图、未点名图类型时：得分图默认
    if not stems and _COLORING_HINT_RE.search(text):
        if _hint_to_color_by(text) in {"chemical_category", "family", "degree", "log2FC"}:
            add("network_topology")
        else:
            add(*DEFAULT_COLORING_STEMS)
    return stems

_FACET_RE = re.compile(
    r"(?:按|用)\s*([A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)\s*(?:分面|分面展示)|"
    r"facet\s*(?:by|with)\s+([A-Za-z_][\w]*)",
    re.IGNORECASE,
)
_SIZE_BY_RE = re.compile(
    r"(?:点大小|大小|size)\s*(?:按|用|by)\s*([A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)|"
    r"size\s*(?:by|with)\s+([A-Za-z_][\w]*)",
    re.IGNORECASE,
)

def _parse_facet(text: str) -> str | None:
    m = _FACET_RE.search(text)
    if not m:
        return None
    for g in m.groups():
        if g:
            return g.strip()
    return None


def _parse_size_by(text: str) -> str | None:
    m = _SIZE_BY_RE.search(text)
    if not m:
        return None
    for g in m.groups():
        if g:
            return g.strip()
    return None


def _validate_metadata_color_by(
    color_by: str | None,
    *,
    metadata_columns: list[str],
    metadata_csv: str | None,
) -> tuple[str | None, list[str], list[str]]:
    """返回 (resolved_color_by, errors, warnings)。

    非拓扑内置字段一律按 metadata 列校验；缺列时给出可用列与引导。
    """
    errors: list[str] = []
    warnings: list[str] = []
    builtin = {"Cluster", "family", "degree", "chemical_category", "log2FC", "count", "neglog10"}
    if not color_by or color_by in builtin:
        return color_by, errors, warnings
    if not metadata_columns and not metadata_csv:
        warnings.append(
            f"请求按「{color_by}」着色，但当前会话未找到 metadata.csv，"
            "请上传含该列的 metadata 后再试。"
        )
        return color_by, errors, warnings
    matched = match_color_by_column(color_by, metadata_csv, columns=metadata_columns or None, fallback=False)
    if matched:
        return matched, errors, warnings
    available = ", ".join(metadata_columns) if metadata_columns else "(无可用列)"
    hint = ""
    low = color_by.lower()
    if low in {"time", "timepoint"} or "时间" in color_by:
        hint = " 若要用时间着色，请在 metadata 中增加 Time/timepoint 等列。"
    elif low == "batch" or "批次" in color_by:
        hint = " 若要用批次着色，请在 metadata 中增加 Batch 列。"
    elif low in {"group", "class"} or "分组" in color_by:
        hint = " 请确认 metadata 中分组列名（常见：Group/class）。"
    errors.append(
        f"metadata 中不存在「{color_by}」列或匹配到多列，无法按该字段着色。"
        f"可用列：{available}。{hint}".strip()
    )
    # 由调用方保留原分组并说明原因。
    return color_by, errors, warnings

def intent_to_plot_patch(intent: dict[str, Any]) -> dict[str, Any]:
    """从统一意图对象取出可并入 plot_config 的字段。"""
    if not intent:
        return {}
    patch: dict[str, Any] = {}
    for key in (
        "color_by",
        "color_type",
        "cluster",
        "reference_lines",
        "color_channel",
        "facet",
        "size_by",
    ):
        if intent.get(key) is not None:
            patch[key] = intent[key]
    if isinstance(intent.get("marks"), dict) and intent["marks"]:
        patch["marks"] = dict(intent["marks"])
    targets = intent.get("targets") or intent.get("target_stems")
    if targets:
        patch["target_stems"] = list(targets)
        patch["targets"] = list(targets)
    return patch


def _parse_color_channel(text: str) -> str | None:
    # 「按 Count 着色」「颜色用 FDR」
    m = re.search(
        r"(?:按|用|换成|改为)\s*([A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)\s*(?:着色|上色|作色|配色|颜色)",
        text,
        re.IGNORECASE,
    )
    token = m.group(1).strip() if m else None
    if not token:
        if re.search(r"(?:颜色|着色).{0,12}(?:count|数量)", text, re.IGNORECASE):
            return "count"
        if re.search(r"(?:颜色|着色).{0,12}(?:fdr|neglog|-log10|显著性)", text, re.IGNORECASE):
            return "neglog10"
        if re.search(r"(?:颜色|着色).{0,12}(?:load|载荷)", text, re.IGNORECASE):
            return "load"
        if re.search(r"(?:颜色|着色).{0,12}(?:谱图|n_spectra)", text, re.IGNORECASE):
            return "n_spectra"
        return None
    for alias, canon in _CHANNEL_ALIASES.items():
        if token.lower() == alias.lower() or alias in token:
            return canon
    return None


def _parse_top_n(text: str) -> int | None:
    m = _TOP_N_RE.search(text)
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def _normalize_topology_color_by(token: str) -> str:
    key = token.strip()
    if key in _TOPOLOGY_COLOR_ALIASES:
        return _TOPOLOGY_COLOR_ALIASES[key]
    lower = key.lower()
    for alias, canon in _TOPOLOGY_COLOR_ALIASES.items():
        if alias.lower() == lower:
            return canon
    return key


def _parse_mapping_intent(
    text: str,
    *,
    plot_type: str | None = None,
    metadata_columns: list[str] | None = None,
) -> dict[str, Any]:
    """仅处理当前图件的映射字段。"""
    if plot_type and plot_type not in INTENT_PLOT_TYPES:
        return {}

    patch: dict[str, Any] = {}
    columns = [str(c) for c in (metadata_columns or [])]
    stems = _infer_target_stems(text)

    if plot_type == "volcano" or (not plot_type and "volcano_plot" in stems):
        from agent_c.plotting.volcano_instruction import reference_lines_from_text
        try:
            lines = reference_lines_from_text(text)
        except ValueError as exc:
            return {"errors": [str(exc)]}
        if lines:
            patch["reference_lines"] = lines

    top_n = _parse_top_n(text)
    if top_n == 0 and plot_type != "volcano":
        patch["errors"] = ["请指定要显示的正整数数量。"]
    if top_n is not None:
        patch.setdefault("marks", {})
        if isinstance(patch["marks"], dict):
            patch["marks"]["top_motifs" if plot_type in {"mass2motif_association", "motif_spectrum_heatmap"} else "top_n"] = top_n

    channel = _parse_color_channel(text)
    if channel:
        patch["color_channel"] = channel
        if channel in {"count", "neglog10"} and "kegg_compound_bubble" not in stems:
            if plot_type in {None, "kegg_bubble", "kegg_dotplot"} or re.search(
                r"kegg|气泡|富集", text, re.IGNORECASE
            ):
                stems = list(dict.fromkeys([*stems, "kegg_compound_bubble"]))
        if channel in {"n_spectra", "load"} and "mass2motif_overview" not in stems:
            if plot_type in {None, "mass2motif_overview"} or "motif" in text.lower():
                stems = list(dict.fromkeys([*stems, "mass2motif_overview"]))
        if channel in {"log2FC", "neglog10p"} and plot_type in {None, "volcano"}:
            patch["color_type"] = "quantitative"

    cluster_n = _extract_cluster_n(text)
    wants_cluster = cluster_n is not None or (
        _CLUSTER_HINT_RE.search(text)
        and ("着色" in text or "color" in text.lower() or "上色" in text or "作色" in text)
    )
    scores_context = plot_type in {None, "pca", "plsda"} and (
        not stems
        or any(s in {"pca_plot", "plsda_plot"} for s in stems)
        or not any(
            s.startswith("network_") or s.startswith("kegg_") or "motif" in s or "volcano" in s
            for s in stems
        )
    )
    if wants_cluster and scores_context and plot_type in {None, "pca", "plsda"}:
        if cluster_n is None or cluster_n < 2:
            patch["errors"] = ["请指定至少两个聚类，并确保聚类数不超过不同样本得分的数量。"]
            return patch
        patch["cluster"] = {"method": "kmeans", "n": cluster_n}
        patch["color_by"] = "Cluster"
        patch["color_type"] = "nominal"
        patch["target_stems"] = [s for s in stems if s in DEFAULT_COLORING_STEMS] or list(
            DEFAULT_COLORING_STEMS
        )
        return patch

    color_token: str | None = None
    match = _COLOR_BY_RE.search(text)
    if match:
        for g in match.groups():
            if g:
                color_token = g.strip()
                break
    if not color_token and _COLORING_HINT_RE.search(text):
        color_token = _hint_to_color_by(text)

    if color_token:
        if color_token.lower() in {"pca", "pls", "plsda", "图", "颜色", "color", "样本", "sample"}:
            color_token = None
        elif plot_type == "volcano":
            color_token = None
        elif re.search(r"文献|论文|风格|规范|样式|配色|颜色|调整", color_token):
            color_token = None

    if color_token:
        has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in color_token)
        if plot_type not in {"pca", "plsda"} and color_token not in columns and (has_cjk or " " in color_token):
            if _TIME_HINT_RE.search(color_token):
                color_token = "time"
            elif _BATCH_HINT_RE.search(color_token):
                color_token = "batch"
            elif re.search(r"化学", color_token):
                color_token = "chemical_category"
            elif re.search(r"家族", color_token):
                color_token = "family"
            elif re.search(r"度数", color_token):
                color_token = "degree"

        topology_like = plot_type == "network_topology" or (
            plot_type is None
            and (
                "network_topology" in stems
                or color_token.lower() in {k.lower() for k in _TOPOLOGY_COLOR_ALIASES}
                or color_token in {"chemical_category", "family", "degree", "log2FC"}
            )
        )
        if topology_like and color_token.lower() not in {"time", "batch", "group"}:
            resolved = _normalize_topology_color_by(color_token)
            patch["color_by"] = resolved
            patch["cluster"] = None
            if resolved in {"degree", "log2FC"}:
                patch["color_type"] = "quantitative"
            else:
                patch["color_type"] = "nominal"
            if "network_topology" not in stems:
                stems = list(dict.fromkeys([*stems, "network_topology"]))
        else:
            patch["color_by"] = color_token
            patch["cluster"] = None
            if color_token.lower() in {"time", "timepoint"} or _TIME_HINT_RE.search(color_token):
                patch["color_type"] = "quantitative"
            if not stems:
                stems = list(DEFAULT_COLORING_STEMS)

    if stems:
        patch["target_stems"] = stems

    return patch


_LABEL_VALUE = r"""\s*(?P<title>“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"|'[^']*'|[^，,；;。\n]+)"""
_TITLE_TEXT = re.compile(
    r"(?<!轴)(?<!坐标)(?<!轴的)(?<!坐标的)(?:标题\s*(?:改成|改为|修改为|设为|换成|设置为|为|[:：])|(?:change|set)\s+(?:the\s+)?title\s+to)"
    + _LABEL_VALUE, re.I,
)
_AXIS_TEXT = re.compile(
    r"(?:轴|坐标)的?标题\s*(?:改成|改为|修改为|设为|换成|设置为|为|[:：])" + _LABEL_VALUE, re.I,
)
_CAPTION_TEXT = re.compile(
    r"(?:图注|caption)\s*(?:改成|改为|修改为|设为|换成|设置为|为|to\b|[:：])" + _LABEL_VALUE, re.I,
)


def mask_visual_text(text: str) -> str:
    """只遮住标题和图注正文，保留动作及字符位置，供分流和拆句共用。"""
    for pattern in (_TITLE_TEXT, _CAPTION_TEXT, _AXIS_TEXT):
        text = pattern.sub(lambda m: m[0][:-len(m["title"])] + "\ufffc" * len(m["title"]), text)
    return text


def split_title_instruction(instruction: str) -> tuple[str | None, str]:
    text = instruction or ""
    match = _TITLE_TEXT.search(text)
    if not match:
        return None, text
    title = match["title"].strip().rstrip("。．.！!")
    if title[:1] in ("“", "「", "『", '"', "'") and title[-1:] in ("”", "」", "』", '"', "'"):
        title = title[1:-1]
    return title or None, (text[:match.start()] + " " + text[match.end():]).strip()


def parse_analysis_intent(
    instruction: str, *, plot_type: str | None = None,
    metadata_columns: list[str] | None = None, metadata_csv: str | None = None,
) -> dict[str, Any]:
    """只从图件操作中提取映射要求，标题文本不参与分组及数量解析。"""
    _, text = split_title_instruction(instruction)
    if not text:
        return {}
    text = mask_visual_text(text)
    patch = _parse_mapping_intent(text, plot_type=plot_type, metadata_columns=metadata_columns)
    for key, value in (("facet", _parse_facet(text)), ("size_by", _parse_size_by(text))):
        if value:
            patch[key] = value
    if patch.get("color_by") and not patch.get("cluster"):
        resolved, errors, warnings = _validate_metadata_color_by(
            patch["color_by"], metadata_columns=metadata_columns or [], metadata_csv=metadata_csv,
        )
        if plot_type in ("pca", "plsda") and (errors or warnings or (not metadata_csv and resolved not in (metadata_columns or []))):
            patch["missing_group"] = patch["color_by"]
            for field in ("color_by", "cluster", "color_type"):
                patch.pop(field, None)
            patch["warnings"] = (errors or warnings or [f"找不到分组列 {resolved}。"]) + ["已保留原分组。"]
            return patch
        if resolved:
            patch["color_by"] = resolved
        if errors:
            patch.setdefault("errors", []).extend(errors)
        if warnings:
            patch["warnings"] = warnings
    return patch


def merge_intent_into_patch(patch: dict[str, Any], intent: dict[str, Any]) -> dict[str, Any]:
    """意图字段优先于 LLM patch。"""
    merged = dict(patch or {})
    if not intent:
        return merged
    plot_patch = intent_to_plot_patch(intent)
    for key in ("color_by", "color_type", "cluster", "reference_lines", "color_channel", "facet", "size_by"):
        if key in plot_patch:
            merged[key] = plot_patch[key]
    if isinstance(plot_patch.get("marks"), dict):
        merged.setdefault("marks", {})
        if isinstance(merged["marks"], dict):
            merged["marks"].update(plot_patch["marks"])
    return merged
