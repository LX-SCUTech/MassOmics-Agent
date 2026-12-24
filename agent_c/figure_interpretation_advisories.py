"""Non-blocking reminders for cautious interpretation of generated figures.

These checks provide context to Agent C and the manuscript review loop. They do
not delete text, reject a draft, or decide whether a scientific conclusion is
correct.
"""
from __future__ import annotations

import re
from typing import Any

_RULES: dict[str, list[dict[str, str]]] = {
    "pca": [{"phrases": "组间显著|显著差异|显著性差异|存在显著分离", "message": "PCA 的样本分布不能单独证明组间差异显著。请结合实际统计证据判断。"}],
    "plsda": [{"phrases": "预测能力可靠|模型已经验证|具有泛化|泛化能力", "message": "PLS-DA 得分分离不能单独证明预测或泛化能力可靠。请核对记录的验证结果。"}],
    "vip_bar": [{"phrases": "差异显著|即显著|说明显著|等于显著|显著特征", "message": "VIP 表示对监督模型的贡献，不能单独等同于统计显著。"}],
    "heatmap_vip": [{"phrases": "显著上调|显著高表达|红色表示显著|颜色说明显著|显著升高", "message": "热图颜色表示相对水平，不能单独证明显著上调或下调。"}],
    "volcano": [{"phrases": "效应量大所以显著|log2FC 大即显著|倍数变化已经显著", "message": "火山图中的 log2FC 大小不能单独证明统计显著。"}],
    "kegg_bubble": [{"phrases": "通路激活|通路受到调控|通路被激活", "message": "KEGG 富集结果不能单独证明通路被激活或受到调控。"}],
    "roc_auc_hist": [{"phrases": "泛化能力|可以推广|外部验证已经通过", "message": "已有 AUC 数值不能单独证明模型具有泛化能力或通过外部验证。"}],
    "network_topology": [{"phrases": "因果关系|导致了|证明调控", "message": "网络中的边不能单独证明因果关系或调控关系。"}],
}

_ABOUT = {
    "pca": re.compile(r"PCA|主成分", re.I),
    "plsda": re.compile(r"PLS-?DA", re.I),
    "vip_bar": re.compile(r"VIP", re.I),
    "heatmap_vip": re.compile(r"热图|heatmap", re.I),
    "volcano": re.compile(r"火山图|volcano", re.I),
    "kegg_bubble": re.compile(r"KEGG|通路富集", re.I),
    "kegg_dotplot": re.compile(r"KEGG|通路富集", re.I),
    "kegg_barplot": re.compile(r"KEGG|通路富集", re.I),
    "roc_auc_hist": re.compile(r"ROC|AUC", re.I),
    "network_topology": re.compile(r"网络|network", re.I),
}


def _figure_type(figure: dict[str, Any]) -> str:
    figure_type = str(figure.get("figure_type") or figure.get("plot_type") or "")
    if figure_type in {"kegg_dotplot", "kegg_barplot"}:
        return "kegg_bubble"
    if figure_type in {"heatmap_vip_complete", "heatmap_differential"}:
        return "heatmap_vip"
    return figure_type


_FIGURE = re.compile(r"(?:(?<![A-Za-z])Fig(?:ure)?\.?|图)\s*(\d+)(?!\d)", re.I)
_PC = re.compile(r"(?:PC\s*|主成分\s*|第\s*(?=\d+\s*主成分))(\d+)(?:\s*主成分)?", re.I)
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*[%％]")


def _scoped_sentences(markdown, figures):
    """Bind explicit citations locally. Never assign an uncited claim to the first panel."""
    for sentence in re.split(r"[。！？!?；;\n]|(?<![Ff]ig)\.(?!\d)", markdown):
        refs = list(_FIGURE.finditer(sentence))
        if not refs:
            yield sentence.strip(), figures
            continue
        for i, ref in enumerate(refs):
            start = ref.start() if i else 0
            end = refs[i + 1].start() if i + 1 < len(refs) else len(sentence)
            scoped = []
            for figure in figures:
                fid = str(figure.get("figure_id") or figure.get("id") or "")
                number = _FIGURE.search(fid)
                if (number[1] if number else fid) == ref[1]:
                    scoped.append(figure)
            yield sentence[start:end].strip(), scoped


def collect_figure_interpretation_advisories(
    figure_facts: list[dict[str, Any]], markdown: str,
) -> list[str]:
    """Return review reminders without changing or blocking the manuscript."""
    reminders = []
    seen = set()
    for sentence, scoped in _scoped_sentences(markdown, figure_facts):
        for kind in dict.fromkeys(map(_figure_type, scoped)):
            if kind not in _ABOUT or not _ABOUT[kind].search(sentence):
                continue
            matches = [f for f in scoped if _figure_type(f) == kind]
            figure = matches[0] if len(matches) == 1 else {}
            fid = figure.get("figure_id") or figure.get("id") or kind
            for rule in _RULES.get(kind, []):
                key = (fid, kind, sentence)
                if key not in seen and re.search(rule["phrases"], sentence, re.I):
                    seen.add(key)
                    reminders.append(f"{fid}：{rule['message']} 原文：{sentence}")
    return reminders


def _variance_by_axis(figure):
    transform = figure.get("transform")
    transform = transform if isinstance(transform, dict) else {}
    axes = transform.get("axes") or []
    fractions = transform.get("variance_fractions") or []
    if isinstance(fractions, list) and isinstance(axes, list) and len(axes) == len(fractions):
        fractions = dict(zip(axes, fractions))
    sources = [fractions]
    for item in figure.get("facts") or []:
        if isinstance(item, dict) and item.get("fact_type") in {
                "variance_explained", "component_coordinate_variance"}:
            sources.append(item.get("value"))
    result = {}
    for source in sources:
        if not isinstance(source, dict):
            continue
        for key, value in source.items():
            try:
                ratio = float(value)
            except (TypeError, ValueError):
                continue
            if 0 <= ratio <= 1:
                result.setdefault(str(key).upper().replace(" ", ""), round(ratio * 100, 1))
    return result


def check_figure_percentages(markdown: str, figure_facts: list[dict[str, Any]]) -> list[str]:
    """Check individual component shares, leaving combined and unsupported claims alone."""
    reminders = []
    for sentence, scoped in _scoped_sentences(markdown, figure_facts):
        values = list(_PERCENT.finditer(sentence))
        if not values or not scoped:
            continue
        axes = list(_PC.finditer(sentence))
        if axes and len(axes) != len(values):
            if len(axes) != 1 or axes[0].start() > values[0].start():
                continue
            values = values[:1]
        records = [_variance_by_axis(f) for f in scoped]
        for i, match in enumerate(values):
            axis = "PC" + axes[i][1] if axes else ""
            if not axis and not re.search(r"方差|解释比例|variance", sentence, re.I):
                continue
            allowed = {v for record in records for k, v in record.items() if not axis or k == axis}
            stated = round(float(match[1]), 1)
            if allowed and min(abs(v - stated) for v in allowed) > 0.200001:
                figure = scoped[0] if len(scoped) == 1 else {}
                fid = figure.get("figure_id") or figure.get("id") or ""
                reminders.append(f"{fid} {axis} 正文中的解释比例 {match[1]}% 未在对应图表事实中找到，请让 C 核对来源。".strip())
    return reminders
