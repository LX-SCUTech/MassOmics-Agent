"""从本次运行已登记的文献段落中选择绘图参考，供首次出图、改图和拼图共用。"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any

import yaml

from plan.corpus_records import dois_in_text, extract_doi
from agent_c.plotting.plot_edit_registry import PLOT_ALIASES, PLOT_SPECS, WEB_PLOT_SPECS
from plan.knowledge_service import (
    CONTEXT_FILE, INDEX_FILE, LEDGER_FILE, _skill_metadata, read_skill_index, verified_passages,
)

_log = logging.getLogger(__name__)

_ALL_SPECS = tuple(dict.fromkeys(PLOT_SPECS + WEB_PLOT_SPECS))

# plot_type → 在出图清单/正文中检索用的关键词（由 registry 扩展 + 手工补充）
_PLOT_TYPE_TERMS_EXTRA: dict[str, tuple[str, ...]] = {
    "pca": ("3d pca", "pca score", "pca scores", "pca score plot", "pca scores plot",
            "principal component analysis", "主成分", "主成分分析", "pca 得分图"),
    "cosine_hist": ("cosine", "余弦相似度"),
    "degree_hist": ("node degree", "节点度数"),
    "plsda": ("pls-da", "偏最小二乘"),
    "volcano": ("火山图",),
    "vip_bar": ("vip 排名", "variable importance"),
    "heatmap_vip": ("heat map", "top vip", "vip heatmap"),
    "kegg_bubble": ("bubble", "气泡", "富集气泡"),
    "kegg_dotplot": ("dotplot", "点图"),
    "kegg_barplot": ("barplot", "条形", "kegg bar"),
    "fbmn_group_intensity": ("fbmn", "group intensity", "组强度"),
    "annotation_propagation": ("annotation propagation", "注释传播"),
    "mass2motif_network": ("mass2motif network", "motif network"),
    "pearson_hist": ("pearson", "皮尔逊", "correlation distribution"),
    "plsda_permutation": ("permutation", "置换检验"),
    "constituent_bar": ("tpc", "tfc", "constituent"),
    "relative_abundance_heatmap": ("relative abundance", "相对丰度"),
    "hca_heatmap": ("hca", "层次聚类"),
    "correlation_heatmap": ("correlation heatmap", "相关热图"),
    "bioactivity_bar": ("bioactivity", "生物活性"),
    "sensory_scores": ("sensory", "感官"),
    "splot": ("s-plot", "s plot", "opls-da", "loading", "p(corr)"),
    "opls_outlier": ("outlier", "离群", "score distance", "orthogonal distance", "hotelling"),
    "roc_auc_hist": ("roc", "auc", "auroc", "受试者工作特征"),
    "significance_venn": ("venn", "韦恩", "维恩", "intersection", "交集"),
    "log2fc_hist": ("log2fc histogram", "log2fc distribution", "histogram of log2fc",
                    "distribution of log2fc", "fold change distribution", "fold change histogram",
                    "log2fc分布", "log2fc直方图", "倍数变化直方图"),
}


def _build_plot_type_terms() -> dict[str, tuple[str, ...]]:
    out: dict[str, tuple[str, ...]] = {}
    for spec in _ALL_SPECS:
        parts = {
            spec.plot_type,
            spec.plot_type.replace("_", " "),
            spec.stem_prefix,
            spec.stem_prefix.replace("_", " "),
            spec.default_title.lower(), spec.label_zh, spec.label_en,
        }
        extra = _PLOT_TYPE_TERMS_EXTRA.get(spec.plot_type, ())
        out[spec.plot_type] = tuple(sorted({p.lower() for p in parts if p} | {e.lower() for e in extra}))
    return out


PLOT_TYPE_TERMS: dict[str, tuple[str, ...]] = _build_plot_type_terms()

# 只把完整的图型名称或别名转换为目录键，自由检索主题原样保留。
_STEM_TYPES = {spec.stem_prefix: spec.plot_type for spec in _ALL_SPECS}
_TOPIC_TYPES = {alias.casefold(): _STEM_TYPES[stem] for alias, stem in PLOT_ALIASES.items()
                if stem in _STEM_TYPES and alias not in {"heatmap", "热图", "vip", "network", "kegg"}}
for _spec in _ALL_SPECS:
    for _label in (_spec.plot_type, _spec.default_title, _spec.label_zh, _spec.label_en):
        if _label:
            _TOPIC_TYPES[_label.casefold()] = _spec.plot_type
for _kind in ("pca", "log2fc_hist"):
    _TOPIC_TYPES.update(dict.fromkeys(_PLOT_TYPE_TERMS_EXTRA[_kind], _kind))


def _plot_key(topic: str) -> str:
    key = topic.strip().casefold()
    return _TOPIC_TYPES.get(key, key)


_TRACE_FIELDS = ("chunk_id", "source_span", "content_hash", "source_content_hash", "document_id", "evidence_kind")


def evidence_origin(row: dict) -> dict:
    return {key: row[key] for key in _TRACE_FIELDS if row.get(key)}


def env_enabled() -> bool:
    v = (os.environ.get("WEB_LITERATURE_PLOT") or "1").strip().lower()
    return v not in {"0", "false", "off", "no"}


def plot_rag_enabled() -> bool:
    """改图时是否允许按本次运行的配置补充检索。"""
    v = (os.environ.get("WEB_LITERATURE_PLOT_RAG") or "1").strip().lower()
    return env_enabled() and v not in {"0", "false", "off", "no"}


def build_plot_literature_query(
    *,
    plot_type: str,
    goal_text: str = "",
    instruction: str = "",
) -> str:
    terms = ", ".join(PLOT_TYPE_TERMS.get(plot_type, (plot_type.replace("_", " "),))[:8])
    task_bits = [
        f"Published metabolomics figure captions and styling for plot type `{plot_type}`",
        "Search reviewed figure captions and visual conventions.",
    ]
    if terms:
        task_bits.append(f"Related terms: {terms}")
    if instruction.strip():
        task_bits.append(f"User edit request: {instruction.strip()[:200]}")
    task_bits.append(
        "Focus on chart purpose, title wording, axis labels, color semantics, legend layout, "
        "and panel arrangement. Ignore ppm/peakwidth/centWave unless the user asked about them."
    )
    goal = " ".join(goal_text.split())[:300]
    if goal:
        task_bits.insert(0, f"Study goal: {goal}")
    return " ".join(task_bits)


def supplement_plot_literature_rag(
    *, plot_type: str, goal_text: str = "", instruction: str = "",
    top_k: int = 3, max_chars: int = 2200,
    knowledge_context: dict[str, Any] | None = None, results_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Use the same purpose/policy/resource boundary as standalone C."""
    if not plot_rag_enabled() or not plot_type:
        return {"text": "", "mode": "disabled", "sources": [], "error": None}
    from agent_c.plotting.literature_rag import retrieve_literature

    payload = retrieve_literature(
        build_plot_literature_query(plot_type=plot_type, goal_text=goal_text, instruction=instruction),
        purpose="figure", top_k=top_k, knowledge_context=knowledge_context, results_dir=results_dir,
    )
    return {**payload, "text": str(payload.get("text") or "")[:max(0, max_chars)]}


def _document_doi(fields: dict, lines: list[str]) -> str:
    """只检查登记原文的元数据或开头的来源字段，避免误用正文和文末引用。"""
    metadata = fields.get("metadata", {})
    values = [value for obj in (metadata, fields) for key, value in obj.items() if str(key).lower() == "doi"]
    if not values:
        for line in lines:
            line = line.lstrip("\ufeff").strip()
            if not line or line.startswith("# "):
                continue
            if not re.match(r"^(?:doi|source_paper)\s*[:：]", line, re.I):
                break
            values.append(line)
    parsed = [extract_doi(value) for value in values]
    return parsed[0] if parsed and len({x.casefold() for x in parsed}) == 1 else ""


def _parse_yaml_figure_blocks(body: str, plot_type: str) -> list[dict[str, Any]]:
    """解析资料内可选 ```yaml figures: ... ``` 结构化出图规格。"""
    blocks: list[dict[str, Any]] = []
    for m in re.finditer(r"```ya?ml\s*\n(.*?)```", body, re.S | re.I):
        raw = m.group(1)
        if "figures:" not in raw and "plot_type:" not in raw:
            continue
        entries: list[dict[str, Any]] = []
        try:
            parsed = yaml.safe_load(raw)
            if isinstance(parsed, dict) and isinstance(parsed.get("figures"), list):
                entries = [e for e in parsed["figures"] if isinstance(e, dict)]
        except (yaml.YAMLError, RecursionError):
            _log.warning("绘图规格 YAML 无效，已忽略该段")
            continue
        for entry in entries:
            pt = str(entry.get("plot_type") or "").strip()
            if _plot_key(pt) != plot_type:
                continue
            if all(isinstance(k, str) and isinstance(v, (str, int, float, bool, type(None)))
                   for k, v in entry.items()):
                blocks.append(entry)
    return blocks


_CAPTION_START = re.compile(
    r"^(?:\*\*)?(?:fig(?:ure)?\.?\s*S?\d|图\s*S?\d|figure_caption\s*:|visual_description\s*:)", re.I)
_FIELD_START = re.compile(r"^(?:(?!(?:legend|colors?|symbols?)\s*:)[a-z_]\w*\s*:|[|#]|={3,})", re.I)
_VISUAL_MARKER = re.compile(
    r"\b(?:fig\.?\s*\d|figure\b|panel\b|plots?\b|heatmap\b|histogram\b|legend\b|palette\b)"
    r"|图\s*\d|图例|作图|绘图|热图|得分图|火山图|直方图", re.I)


_KNOWN_CHART = re.compile(
    r"(?<![a-z0-9])(?:" + "|".join(re.escape(term) for terms in PLOT_TYPE_TERMS.values() for term in terms)
    + r")(?![a-z0-9])", re.I)


def _visual_excerpt(text: str, plot_type: str, *, in_figures: bool = False, direct: bool = False) -> str:
    """保留同一条图注的续行。普通段落、表格和其它字段仍逐行匹配。"""
    terms = _plot_terms_for_type(plot_type)
    if not terms:
        return ""
    pattern = re.compile(r"(?<![a-z0-9])(?:" + "|".join(map(re.escape, terms)) + r")(?![a-z0-9])", re.I)
    lines = re.sub(r"```.*?```", "\n", text, flags=re.S).splitlines()
    selected = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if _REFERENCES.fullmatch(line):
            break
        if line.startswith("#"):
            in_figures = bool(_FIGURE_HEADING.search(line))
            continue
        if _CAPTION_START.match(line):
            start = i - 1
            while i < len(lines):
                following = lines[i].strip()
                if (not following or _CAPTION_START.match(following) or _FIELD_START.match(following)
                        or _REFERENCES.fullmatch(following)):
                    break
                i += 1
            line = "\n".join(lines[start:i]).strip()
        elif not (in_figures or _VISUAL_MARKER.search(line)):
            continue
        # 本次直接命中的通用图注无需重复写出图名，仍隔开明确属于其他图的图注。
        if pattern.search(line) or (direct and _CAPTION_START.match(line) and not _KNOWN_CHART.search(line)):
            selected.append(line)
    return "\n".join(selected)[:1200]


_FIGURE_HEADING = re.compile(r"出图|作图|绘图|图注|可视化|figures?\b|visualization", re.I)
_REFERENCES = re.compile(r"^(?:#+\s*)?(?:references|bibliography|参考文献|引用文献)\s*[:：]?\s*$", re.I)


def _plot_document(doc: str) -> tuple:
    """每份原文只解析一次。段落继承所在章节，正文和文末引用不混用。"""
    fields = _skill_metadata(doc)
    if re.match(r"^\ufeff?---[^\S\n]*\n", doc) and not fields:
        raise ValueError("Missing document metadata")
    name = fields.get("name", "")
    if not isinstance(name, str) or not isinstance(fields.get("metadata", {}), dict):
        raise ValueError("Invalid document metadata")
    if (str(fields.get("kind") or fields.get("category") or "").strip().lower()
            in {"tool_documentation", "workflow_reference"}
            or fields.get("metadata", {}).get("source_type") == "tool_reference"):
        raise ValueError("Unexpected skill source")
    headers = set()
    in_figures = False
    lines = doc.splitlines()
    start = next(i + 1 for i, line in enumerate(lines) if i and line.rstrip() == "---") if fields else 0
    end = len(lines)
    for position in range(start, end):
        line = lines[position].strip()
        if _REFERENCES.fullmatch(line):
            end = position
            break
        if line.startswith("#"):
            in_figures = bool(_FIGURE_HEADING.search(line))
        if in_figures:
            headers.add(position)
    return name.strip(), _document_doi(fields, lines[start:end]), start, end, headers


def _plot_sources(root: Path, plot_type: str, warnings: list[str], hits: set[str]) -> list[dict]:
    if any((root / name).is_symlink() for name in (INDEX_FILE, LEDGER_FILE, CONTEXT_FILE)):
        raise ValueError("Unexpected knowledge link")
    index = read_skill_index(root)
    if not (root / LEDGER_FILE).is_file():
        raise ValueError("Missing ledger")
    skill_hashes = {item["sha256"] for item in index["skills"]}
    indexed = {}
    for item in index["user_reference_sources"]:
        path, digest = Path(item["path"]), item["sha256"]
        if (not path.is_absolute() or path.suffix.lower() not in {".txt", ".md", ".markdown", ".pdf"}
                or path.name.lower() == "skill.md" or digest in skill_hashes):
            continue
        if indexed.setdefault(str(path), digest) != digest:
            indexed[str(path)] = ""
    sources = []
    documents = {}
    for row in verified_passages(root, warnings, {}, indexed=indexed, for_plot=True):
        try:
            text = row["excerpt"]
            in_figures = False
            if row["document"]:
                key = row["document_id"]
                if key not in documents:
                    documents[key] = _plot_document(row["document"])
                name, doi, start, end, headers = documents[key]
                first = row["first_line"] - 1
                if first >= end:
                    continue
                text = "\n".join(text.splitlines()[max(0, start - first):end - first])
                in_figures = first in headers
            else:
                name = ""
                doi = extract_doi(row["title"])
                text = re.split(r"(?im)^#+\s*(?:references|bibliography|参考文献|引用文献)\b", text, 1)[0]
            direct = row["origin"] == "reviewed_figure" and row["chunk_id"] in hits
            visual = _visual_excerpt(text, plot_type, in_figures=in_figures, direct=direct)
            specs = _parse_yaml_figure_blocks(text, plot_type)
            if not visual and not specs:
                continue
            sid = name or str(row["title"]).strip()
            sources.append({**evidence_origin(row), "source": row["origin"], "skill_id": sid,
                            "doi": doi, "visual_block": visual, "specs": specs})
        except (TypeError, ValueError, AttributeError, yaml.YAMLError, RecursionError) as exc:
            warnings.append(f"部分绘图资料格式异常，已跳过（{type(exc).__name__}）")
    return sources


def _plot_terms_for_type(plot_type: str) -> tuple[str, ...]:
    if not plot_type:
        return ()
    key = plot_type.lower()
    return PLOT_TYPE_TERMS.get(key, (key.replace("_", " "), key))


def plot_literature_sources(
    *,
    plot_type: str,
    instruction: str = "",
    hits: list[dict] | None = None,
    max_skills: int = 3,
    results_dir: str | Path | None = None,
    warnings: list[str] | None = None,
) -> list[dict[str, Any]]:
    """只使用已核验的段落。点名资料优先，其次本次命中，再按账本顺序补足。"""
    hit_ids = [hit["chunk_id"] for hit in hits or () if hit.get("chunk_id")]
    plot_type = _plot_key(plot_type)
    messages = []
    pool = []
    if results_dir and plot_type:
        try:
            pool = _plot_sources(Path(results_dir), plot_type, messages, set(hit_ids))
        except (OSError, ValueError, KeyError, AttributeError, TypeError, RuntimeError, ImportError) as exc:
            messages.append(f"无法核验本次绘图资料（{type(exc).__name__}）")
    if not pool:
        messages.append("本次运行缺少可核验的相关图注或绘图资料，继续使用现有绘图设置")
    for message in dict.fromkeys(messages):
        _log.warning("%s", message)
        if warnings is not None:
            warnings.append(message)
    by_id = {row["chunk_id"]: row for row in pool}
    ordered = {key: by_id[key] for key in hit_ids if key in by_id}
    ordered.update(by_id)

    # 每份明确点名的资料先取一段，避免同一文献的多段旧图注占满名额。
    # 中文指令里的 DOI 前后常没有空格。
    doi_text = re.sub(r"[\u3400-\u9fff：，。；（）《》]+", " ", instruction)
    dois = {doi.casefold() for doi in dois_in_text(doi_text)}
    named = {}
    for row in ordered.values():
        name = row["skill_id"]
        pattern = r"(?<![\w.-])" + re.escape(name) + r"(?![\w.-])"
        if row["doi"].casefold() in dois or (name and re.search(pattern, instruction, re.I | re.ASCII)):
            named.setdefault(row["document_id"], row["chunk_id"])
    keys = dict.fromkeys([*named.values(), *ordered])
    return [by_id[key] for key in list(keys)[:max(0, max_skills)]]


def search_figure_literature(root: Path, plot_type: str, query: str, warnings: list[str]) -> str:
    """C 自主检索，无需网页会话或预设图型。仅交给模型复核通过的资料。"""
    from agent_c.plotting.literature_rag import retrieve_literature
    from agent_c.plotting.literature_evidence import cards_from_sources, evidence_cards_to_markdown

    response = {}
    if plot_rag_enabled():
        response = retrieve_literature(f"{plot_type} {query}".strip(), results_dir=root)
    if response.get("error") or response.get("status") in ("disabled", "unavailable"):
        warnings.append("绘图文献库不可用，继续核对本次已登记的资料。")
    sources = plot_literature_sources(
        results_dir=root, plot_type=plot_type, instruction=query, hits=response.get("sources"),
        warnings=warnings, max_skills=4,
    )
    return evidence_cards_to_markdown(cards_from_sources(sources, plot_type))


def match_plot_literature(
    *,
    goal_text: str = "",
    plot_type: str = "",
    instruction: str = "",
    max_skills: int = 2,
    max_chars: int = 4000,
    refresh: bool = False,
    results_dir: str | Path | None = None,
) -> dict[str, Any]:
    """为改图模型提供可核验的参考，保留来源记录和告警。"""
    if not env_enabled():
        return {"text": "", "cards": [], "warnings": []}

    warnings = []
    rag = {}
    if refresh and results_dir and plot_type and plot_rag_enabled():
        rag = supplement_plot_literature_rag(
            results_dir=results_dir, plot_type=plot_type, goal_text=goal_text, instruction=instruction)
        if rag.get("error") or rag.get("status") in ("disabled", "unavailable"):
            warnings.append("绘图文献库不可用，继续核对本次已登记的资料。")
    selected = plot_literature_sources(
        results_dir=results_dir,
        warnings=warnings,
        plot_type=plot_type,
        hits=rag.get("sources"),
        instruction=instruction or goal_text,
        max_skills=max_skills,
    )

    from agent_c.plotting.literature_evidence import cards_from_sources, evidence_cards_to_markdown

    cards = cards_from_sources(selected, plot_type)
    return {"text": evidence_cards_to_markdown(cards, max_chars), "cards": cards, "warnings": warnings}


__all__ = [
    "build_plot_literature_query",
    "env_enabled",
    "match_plot_literature",
    "plot_rag_enabled",
    "search_figure_literature",
    "plot_literature_sources",
    "supplement_plot_literature_rag",
    "PLOT_TYPE_TERMS",
]
