"""按图类型列出不能写的结论。审查返回具体句子和事实编号，不打总分。"""
from __future__ import annotations

import re
from typing import Any

_RULES: dict[str, list[dict[str, str]]] = {
    "pca": [
        {
            "code": "pca_group_significance",
            "fact_type": "variance_explained",
            "phrases": "组间显著|显著差异|显著性差异|存在显著分离",
            "message": "PCA 只记录了解释方差和样本分布，不能写成组间差异显著。",
        },
    ],
    "plsda": [
        {
            "code": "plsda_prediction_proven",
            "fact_type": "n_permutations",
            "phrases": "预测能力可靠|模型已经验证|具有泛化|泛化能力",
            "message": "PLS-DA 的得分分离和 R2Y、Q2 不能写成预测能力已经可靠。",
        },
    ],
    "vip_bar": [
        {
            "code": "vip_as_significance",
            "fact_type": "vip_gt_1_count",
            "phrases": "差异显著|即显著|说明显著|等于显著|显著特征",
            "message": "VIP 只表示对监督模型的贡献，不能写成差异显著。",
        },
    ],
    "heatmap_vip": [
        {
            "code": "heatmap_color_as_significance",
            "fact_type": "matrix_shape",
            "phrases": "显著上调|显著高表达|红色表示显著|颜色说明显著|显著升高",
            "message": "热图颜色是相对水平，不能写成显著上调。",
        },
    ],
    "volcano": [
        {
            "code": "volcano_fc_as_significance",
            "fact_type": "log2fc_direction_counts",
            "phrases": "效应量大所以显著|log2FC 大即显著|倍数变化已经显著",
            "message": "火山图里 log2FC 的大小不能单独写成统计显著。",
        },
    ],
    "kegg_bubble": [
        {
            "code": "kegg_as_activation",
            "fact_type": "pathway_count",
            "phrases": "通路激活|通路受到调控|通路被激活",
            "message": "KEGG 表的行和 p 值不能写成通路激活。",
        },
    ],
    "roc_auc_hist": [
        {
            "code": "roc_as_generalization",
            "fact_type": "auc_summary",
            "phrases": "泛化能力|可以推广|外部验证已经通过",
            "message": "已有的 AUC 数值不能写成模型具有泛化能力。",
        },
    ],
    "network_topology": [
        {
            "code": "network_as_causation",
            "fact_type": "edge_count",
            "phrases": "因果关系|导致了|证明调控",
            "message": "网络的边不能写成因果关系。",
        },
    ],
}

_ABOUT = {
    "pca": re.compile(r"PCA|主成分"),
    "plsda": re.compile(r"PLS-?DA"),
    "vip_bar": re.compile(r"VIP"),
    "heatmap_vip": re.compile(r"热图"),
    "volcano": re.compile(r"火山图"),
    "kegg_bubble": re.compile(r"KEGG|通路富集"),
    "kegg_dotplot": re.compile(r"KEGG|通路富集"),
    "kegg_barplot": re.compile(r"KEGG|通路富集"),
    "roc_auc_hist": re.compile(r"ROC|AUC"),
    "network_topology": re.compile(r"网络"),
}
_NEGATED = re.compile(r"不能|不是|不等于|不把|不可|并未|没有")
_FORMAL = ("## 结果解读与科研意义", "## 生物学解释（检索增强）")


def _fact_id(figure: dict[str, Any], fact_type: str) -> str:
    for item in figure.get("facts") or []:
        if item.get("fact_type") == fact_type:
            return str(item.get("fact_id") or "")
    facts = figure.get("facts") or []
    return str(facts[0].get("fact_id") or "") if facts else ""


def _formal_spans(markdown: str) -> list[tuple[int, int]]:
    spans = []
    for heading in _FORMAL:
        start = markdown.find(heading)
        if start < 0:
            continue
        nxt = markdown.find("\n## ", start + len(heading))
        spans.append((start, len(markdown) if nxt < 0 else nxt))
    return spans


def check_figure_percentages(markdown: str, figure_facts: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Flag percentages near variance wording that are not in FigureFacts."""
    allowed: set[float] = set()
    sources: dict[float, str] = {}
    for figure in figure_facts:
        for item in figure.get("facts") or []:
            if item.get("fact_type") not in {"variance_explained", "component_coordinate_variance"}:
                continue
            value = item.get("value") or {}
            if not isinstance(value, dict):
                continue
            for share in value.values():
                try:
                    percent = round(float(share) * 100, 1)
                except (TypeError, ValueError):
                    continue
                allowed.add(percent)
                sources[percent] = str(item.get("fact_id") or "")
    if not allowed:
        return []
    issues = []
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*%", markdown):
        window = markdown[max(0, match.start() - 16): match.end() + 8]
        if not re.search(r"PC|主成分|方差|解释比例", window):
            continue
        stated = round(float(match.group(1)), 1)
        if stated in allowed:
            continue
        nearest = min(allowed, key=lambda item: abs(item - stated))
        if abs(nearest - stated) <= 0.2:
            continue
        issues.append({
            "code": "figure_percentage_mismatch",
            "fact_id": sources.get(nearest, ""),
            "sentence": window.strip(),
            "message": f"正文写了 {match.group(1)}%，图表事实中对应的解释比例是 {nearest}%。",
        })
    return issues


def review_figure_interpretations(
    figure_facts: list[dict[str, Any]],
    markdown: str,
) -> list[dict[str, str]]:
    """Return one record per blocked sentence. There is no summary score."""
    issues: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for start, end in _formal_spans(markdown):
        for part in re.split(r"(?<=[。！？])", markdown[start:end]):
            sentence = part.strip()
            if not sentence or _NEGATED.search(sentence):
                continue
            for figure in figure_facts:
                figure_type = str(figure.get("figure_type") or "")
                rule_type = "kegg_bubble" if figure_type in {"kegg_dotplot", "kegg_barplot"} else figure_type
                about = _ABOUT.get(figure_type)
                if about is None or not about.search(sentence):
                    continue
                for rule in _RULES.get(rule_type, []):
                    if not re.search(rule["phrases"], sentence):
                        continue
                    key = (figure_type, sentence)
                    if key in seen:
                        continue
                    seen.add(key)
                    issues.append({
                        "figure_id": str(figure.get("figure_id") or ""),
                        "figure_type": figure_type,
                        "fact_id": _fact_id(figure, rule["fact_type"]),
                        "code": rule["code"],
                        "sentence": sentence,
                        "message": rule["message"],
                    })
    return issues


def remove_blocked_figure_claims(
    markdown: str,
    issues: list[dict[str, str]],
) -> str:
    text = markdown
    for issue in issues:
        sentence = issue.get("sentence") or ""
        if sentence:
            text = text.replace(sentence, "")
    return text
