"""火山图显示参考线与重新筛选请求的共同解析。"""
from __future__ import annotations

import re

_LINE = re.compile(r"参考线|阈值线|辅助线|reference\s+lines?|cutoff\s+lines?", re.I)
_FILTER = re.compile(
    r"(?:重新|再|更改|调整|修改)(?:进行|做)?(?:差异)?(?:筛选|过滤|判定显著性|划分显著性|计算显著性)|"
    r"(?:修改|调整|更改|改变)(?:差异)?(?:筛选条件|显著性标准|统计阈值)|"
    r"re-?(?:filter|classify|calculate\s+significance)|change\s+(?:the\s+)?significance\s+criteria", re.I)
_VALUE = re.compile(
    r"(?<![a-z0-9_])(?P<metric>fdr|p\.?adj(?:ust)?|adjusted\s+p(?:-?value)?|校正(?:后)?\s*p(?:值)?|"
    r"p(?:[-_ ]?value|\s*值)?|\|?\s*log2[ _]?fc\s*\|?|fc)"
    r"\s*(?:的?\s*(?:阈值线|参考线|辅助线|阈值|reference\s+line|threshold))?\s*"
    r"(?P<op>[<>=≤≥＜＞:：]+|设为|设置为|改为|改成|为|小于|大于|at|to|(?<=\s))\s*"
    r"(?P<value>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)\s*(?P<percent>[%％]?)", re.I)
_NEGATIVE = re.compile(r"(?:不要|禁止|不用|不必|无需|不想|暂不|不再|别|不修改|不更改|不调整|不改变|do not|without|don't|不(?=按|用|改|重新|调整|筛选))", re.I)
_QUESTION = re.compile(r"是否|能否|怎么|如何|为什么|吗|[?？]", re.I)
_VOLCANO = re.compile(r"火山|volcano|显著性|差异代谢|差异特征", re.I)

REVIEW_MESSAGE = "重新筛选需要由 B 执行。请在会话中说明重新筛选条件，核对修订后的计划再确认执行。"
CLARIFY_MESSAGE = "请说明是只调整火山图参考线，还是要重新筛选。参考线不改变数据点的分类。"


def _positive_clauses(text: str) -> str:
    parts = re.split(r"[,，。；;\n]|(?:但|而是|只需|只要|只改|仅改|且|并且|以及)", text)
    return "，".join(part for part in parts if not _NEGATIVE.search(part))


def volcano_action(text: str, *, known_plot: bool = False) -> str:
    if not (known_plot or _VALUE.search(text) or _VOLCANO.search(text) or _FILTER.search(text)):
        return ""
    positive = _positive_clauses(text)
    if _QUESTION.search(text) and (_FILTER.search(text) or _VALUE.search(text)):
        return "clarify"
    if (_FILTER.search(text) or _VALUE.search(text)) and not (_FILTER.search(positive) or _VALUE.search(positive)):
        return "clarify"
    text = positive
    comparison = _VALUE.search(text)
    change = _FILTER.search(text)
    if not change and comparison:
        change = re.search(r"筛选|筛出|重算|重新计算|recompute|\bfilter\b", text, re.I)
    if change:
        return "refilter"
    line = _LINE.search(text)
    if line and comparison:
        return "reference"
    if comparison:
        return "clarify"
    return ""


def reference_lines_from_text(text: str) -> dict[str, float]:
    action = volcano_action(text, known_plot=True)
    if action == "refilter":
        raise ValueError(REVIEW_MESSAGE)
    if action == "clarify":
        raise ValueError(CLARIFY_MESSAGE)
    if action != "reference":
        return {}
    lines = {}
    for match in _VALUE.finditer(_positive_clauses(text)):
        metric = match["metric"].strip().lower()
        if "log2" in metric and not metric.startswith("|") and re.search(r"[<>≤≥＜＞]|大于|小于", match["op"]):
            raise ValueError("单侧条件不能画成对称线。请指定 |log2FC| 的参考线数值，或明确要求重新筛选。")
        if metric == "fc" or match["percent"]:
            raise ValueError("请用小数表示概率，横轴对称参考线请明确指定 |log2FC| 的数值。")
        key = ("log2fc" if "log2" in metric else
               "p" if re.fullmatch(r"p(?:[-_ ]?value|\s*值)?", metric) else "padj")
        value = float(match["value"])
        if key in lines and lines[key] != value or {"p", "padj"} <= set(lines) | {key}:
            raise ValueError("请为当前坐标轴指定唯一的参考线数值。")
        lines[key] = value
    return lines
