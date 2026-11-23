"""写完报告后的程序化复核。不调用模型，只对照 report_facts.json。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_COUNT_RE = re.compile(r"(\d{2,})\s*个")
_COUNT_CONTEXT = re.compile(r"特征|VIP|显著|差异|入选")
_WRONG_COMPARISON = ("BK vs DY", "DY vs BK", "BK 与 DY", "DY 与 BK", "对照（BK）", "都匀毛尖与对照")
_FIGURE_HEADING = re.compile(r"^### (Figure \d+)\s*$", re.MULTILINE)
_FIGURE_MENTION = re.compile(r"Figure\s+(\d+)")
_METABOLITE_CLAIMS = ("差异代谢物", "代谢物鉴定")
_PATHWAY_CLAIMS = ("通路机制", "通路受到调控", "显著富集通路")
_VALIDATED_CLAIMS = ("模型已经充分验证", "模型已充分验证", "模型已验证")


def _drop_section(markdown: str, heading: str) -> str:
    start = markdown.find(heading)
    if start < 0:
        return markdown
    nxt = markdown.find("\n## ", start + len(heading))
    if nxt < 0:
        return markdown[:start]
    return markdown[:start] + markdown[nxt:]


def _review_body(markdown: str) -> str:
    body = markdown
    appendix = body.find("## 附录")
    if appendix >= 0:
        body = body[:appendix]
    for heading in ("## 执行状态", "## 术语对照", "## 代谢物注释", "## 通路分析", "## 模型验证"):
        body = _drop_section(body, heading)
    return body


def _positive_claim(text: str, phrase: str) -> bool:
    start = 0
    while True:
        index = text.find(phrase, start)
        if index < 0:
            return False
        prefix = text[max(0, index - 8):index]
        if "不能" not in prefix and "未" not in prefix and "不要" not in prefix:
            return True
        start = index + len(phrase)


def _outside_design_section(markdown: str) -> str:
    start = markdown.find("## 实验设计与比较关系")
    if start < 0:
        return markdown
    nxt = markdown.find("\n## ", start + 4)
    if nxt < 0:
        return markdown[:start]
    return markdown[:start] + markdown[nxt:]


def _known_counts(facts: dict[str, Any]) -> set[str]:
    values = set()
    for item in facts.get("statistics") or []:
        text = str(item.get("value") or "").strip()
        if text.isdigit():
            values.add(text)
    experiment = facts.get("experiment") or {}
    for item in experiment.get("metadata_groups") or []:
        n = item.get("n")
        if isinstance(n, int):
            values.add(str(n))
    for block in (facts.get("validation") or {}, facts.get("quality") or {}):
        for value in block.values():
            text = str(value or "").strip()
            if text.isdigit():
                values.add(text)
    for item in (facts.get("roles") or {}).get("by_role") or []:
        n = item.get("n")
        if isinstance(n, int) or (isinstance(n, str) and n.isdigit()):
            values.add(str(n))
    return values


def _method_status(facts: dict[str, Any], name: str) -> str:
    for item in facts.get("recorded_methods") or []:
        if item.get("name") == name:
            return str(item.get("status") or "")
    return ""


def _unsupported_claim_issues(markdown: str, facts: dict[str, Any]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    validation = facts.get("validation") or {}
    permutations = str(validation.get("n_permutations") or "")
    if not validation.get("permutation_performed") and permutations in {"", "0"}:
        if "置换检验显著" in markdown or "置换显著" in markdown:
            issues.append({
                "severity": "major",
                "code": "permutation_not_run",
                "message": "成稿写了置换检验显著，但验证记录的置换次数不是正数。",
            })
    quality = facts.get("quality") or {}
    if not quality.get("qc_clustering_supported") and "QC 聚集" in markdown:
        issues.append({
            "severity": "major",
            "code": "qc_clustering_unsupported",
            "message": "成稿写了 QC 聚集，但结果文件没有支持这一判断的 PCA 范围。",
        })
    body = _review_body(markdown)
    annotation = ((facts.get("boundaries") or {}).get("annotation") or {})
    pathway = ((facts.get("boundaries") or {}).get("pathway") or {})
    if annotation.get("status") != "present":
        for phrase in _METABOLITE_CLAIMS:
            if phrase in body:
                issues.append({
                    "severity": "major",
                    "code": "identity_overclaim",
                    "message": f"成稿写了「{phrase}」，但没有化合物注释结果。",
                })
                break
    if pathway.get("status") != "present":
        for phrase in _PATHWAY_CLAIMS:
            if phrase in body:
                issues.append({
                    "severity": "major",
                    "code": "pathway_overclaim",
                    "message": f"成稿写了「{phrase}」，但没有通路富集结果。",
                })
                break
    if not (facts.get("validation") or {}).get("model_fully_validated"):
        for phrase in _VALIDATED_CLAIMS:
            if _positive_claim(body, phrase):
                issues.append({
                    "severity": "major",
                    "code": "model_not_validated",
                    "message": f"成稿写了「{phrase}」，但置换检验未执行，不能写成模型已经充分验证。",
                })
                break
    official = {str(fig.get("figure_id") or "") for fig in facts.get("figures") or []}
    mentioned = {f"Figure {number}" for number in _FIGURE_MENTION.findall(body)}
    if official or mentioned:
        for figure_id in sorted(mentioned):
            if figure_id not in official:
                issues.append({
                    "severity": "major",
                    "code": "plan_figure_number",
                    "message": f"正文使用了 {figure_id}，它不在已生成图表的正式图号里。",
                })
                break
    if _method_status(facts, "log2fc_direction") != "verified":
        for phrase in ("相对于 BK", "相对于 DY", "BK 相对于", "DY 相对于", "BK 相对 DY", "DY 相对 BK"):
            if phrase in markdown:
                issues.append({
                    "severity": "major",
                    "code": "log2fc_direction_unrecorded",
                    "message": f"成稿写了「{phrase}」，但结果文件没有记录 log2FC 的比较方向。",
                })
                break
    return issues


_CAUSAL = ("导致", "驱动了", "证明了", "证明该", "证实了")
_UNSTATED_FACTORS = ("不同批次", "批次差异", "加工阶段", "环境条件", "环境因素")
_LOOSE_EXPRESSION = ("显著高表达", "高表达模式", "显著的代谢", "代谢谱异质性", "候选目标库")
_FORMAL_SECTIONS = ("## 结果解读与科研意义", "## 生物学解释（检索增强）")


def _annotation_present(facts: dict[str, Any]) -> bool:
    return ((facts.get("boundaries") or {}).get("annotation") or {}).get("status") == "present"


def _pathway_present(facts: dict[str, Any]) -> bool:
    return ((facts.get("boundaries") or {}).get("pathway") or {}).get("status") == "present"


def _critical_reason(sentence: str, facts: dict[str, Any]) -> str:
    if (facts.get("experiment") or {}).get("grouping_conflict"):
        for phrase in _WRONG_COMPARISON:
            if _positive_claim(sentence, phrase):
                return "wrong_comparison"
    if not _annotation_present(facts) and any(phrase in sentence for phrase in ("代谢物鉴定", "已鉴定代谢物", "鉴定为代谢物")):
        return "feature_as_metabolite"
    if not _pathway_present(facts):
        for phrase in _PATHWAY_CLAIMS:
            if _positive_claim(sentence, phrase):
                return "unsupported_pathway"
    for phrase in _CAUSAL:
        if _positive_claim(sentence, phrase):
            return "causation"
    for phrase in _UNSTATED_FACTORS:
        if _positive_claim(sentence, phrase):
            return "unstated_factor"
    for phrase in _LOOSE_EXPRESSION:
        if phrase in sentence:
            return "loose_expression"
    if not _annotation_present(facts) and "靶向代谢组" in sentence:
        return "feature_as_target"
    if "PLS-DA" in sentence and "方差" in sentence:
        return "plsda_variance_conflated"
    if _method_status(facts, "log2fc_direction") != "verified":
        for phrase in ("变化方向一致", "与文献一致", "与已有研究一致", "与既往研究一致"):
            if phrase in sentence:
                return "direction_agreement"
    return ""


def _filter_sentences(text: str, facts: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    removed: list[dict[str, str]] = []
    kept: list[str] = []
    for part in re.split(r"(?<=[。！？])", text):
        reason = _critical_reason(part, facts)
        if reason:
            removed.append({"code": reason, "text": part.strip()})
            continue
        if part:
            kept.append(part)
    return "".join(kept).strip(), removed


def _unify_terms(text: str, facts: dict[str, Any]) -> str:
    if _annotation_present(facts) or "不称" in text or "不等于" in text:
        return text
    return text.replace("差异代谢物", "差异特征")


def redact_formal_claims(markdown: str, facts: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    """Drop blocked conclusions from the formal interpretation sections."""
    removed: list[dict[str, str]] = []
    text = markdown
    for heading in _FORMAL_SECTIONS:
        start = text.find(heading)
        if start < 0:
            continue
        nxt = text.find("\n## ", start + len(heading))
        if nxt < 0:
            nxt = len(text)
        body = text[start:nxt]
        lines: list[str] = []
        for line in body.splitlines():
            stripped = line.strip()
            if stripped.startswith(("- ", "* ")) and not stripped.startswith("|"):
                content, gone = _filter_sentences(_unify_terms(stripped[2:], facts), facts)
                removed.extend(gone)
                if content:
                    lines.append(stripped[:2] + content)
                elif gone:
                    lines.append("- 该句与事实库冲突，未进入正式报告。")
                else:
                    lines.append(line)
                continue
            if stripped and not stripped.startswith(("#", "|", ">", "-")):
                content, gone = _filter_sentences(_unify_terms(stripped, facts), facts)
                removed.extend(gone)
                if content:
                    lines.append(content)
                continue
            lines.append(_unify_terms(line, facts) if not stripped.startswith("|") else line)
        text = text[:start] + "\n".join(lines) + text[nxt:]
    return text, removed


def _pct(value: str) -> str:
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return value


def matched_statistical_reading(facts: dict[str, Any]) -> str:
    """Deterministic wording that stays inside the recorded facts."""
    experiment = facts.get("experiment") or {}
    validation = facts.get("validation") or {}
    stats = {item.get("name"): item for item in facts.get("statistics") or []}
    comparison = experiment.get("comparison") or "摘要中的监督分组"
    bits = [f"当前监督模型的比较组是 {comparison}。"]
    variance = facts.get("score_variance") or {}
    pca_bits = []
    for row in variance.get("pca") or []:
        if row.get("component") and row.get("explained_variance"):
            pca_bits.append(f"{row['component']} {_pct(row['explained_variance'])}")
    if pca_bits:
        bits.append("PCA 解释方差来自 `pca_explained_variance.csv`：" + "，".join(pca_bits) + "。")
    if validation.get("r2y") or validation.get("q2"):
        bits.append(
            "PLS-DA 的 R2Y 为 "
            f"{validation.get('r2y') or '未记录'}，Q2 为 {validation.get('q2') or '未记录'}。"
            "这是模型拟合和交叉验证指标，不是 PCA 主成分的方差解释率。"
        )
    if str(validation.get("n_permutations") or "") in {"", "0"}:
        bits.append("置换检验没有执行，得分图上的分离不能写成已经证实的生物学差异。")
    vip = (stats.get("vip_only") or {}).get("value")
    selected = (stats.get("final_selected_features") or {}).get("value")
    if vip or selected:
        bits.append(
            f"VIP 筛选 {vip or '未记录'} 个，入选特征 {selected or '未记录'} 个。"
            "这些是特征编号。没有化合物注释时，它们只是后续质谱采集和结构注释的优先特征，还不是已确认的化合物检测目标。"
        )
    bits.append("热图颜色只表示绘图矩阵里的相对水平。聚类方法没有写入结果文件时，不能把颜色当成检验结果，也不能写成结果文件没有记录的分组来源。")
    return "".join(bits)


def append_matched_reading(markdown: str, facts: dict[str, Any]) -> str:
    heading = "## 结果解读与科研意义"
    start = markdown.find(heading)
    if start < 0 or "与当前证据匹配的统计解释" in markdown:
        return markdown
    nxt = markdown.find("\n## ", start + len(heading))
    if nxt < 0:
        nxt = len(markdown)
    block = "\n### 与当前证据匹配的统计解释\n\n" + matched_statistical_reading(facts) + "\n"
    return markdown[:nxt] + block + markdown[nxt:]


def review_report(markdown: str, facts: dict[str, Any]) -> dict[str, Any]:
    issues = list((facts.get("audit") or {}).get("issues") or [])
    experiment = facts.get("experiment") or {}
    if experiment.get("grouping_conflict"):
        checked = _outside_design_section(markdown)
        for phrase in _WRONG_COMPARISON:
            if phrase in checked:
                issues.append({
                    "severity": "critical",
                    "code": "wrong_comparison",
                    "message": f"成稿出现「{phrase}」，但监督模型并不是这套比较。",
                })
                break
    known = _known_counts(facts)
    if known:
        for match in _COUNT_RE.finditer(markdown):
            number = match.group(1)
            window = markdown[max(0, match.start() - 12): match.end() + 12]
            if "前" in markdown[max(0, match.start() - 3):match.start()]:
                continue
            if number not in known and _COUNT_CONTEXT.search(window):
                issues.append({
                    "severity": "major",
                    "code": "untraceable_count",
                    "message": f"成稿写了「{number} 个」，事实库的统计数字里没有这个值。",
                })
    issues.extend(_unsupported_claim_issues(markdown, facts))
    official = {str(fig.get("figure_id") or "") for fig in facts.get("figures") or []}
    if official:
        for heading in _FIGURE_HEADING.findall(markdown):
            if heading not in official:
                issues.append({
                    "severity": "major",
                    "code": "unknown_figure",
                    "message": f"成稿使用了正式图号 {heading}，但它不在已生成图表清单里。",
                })
    blocking = any(item.get("severity") == "critical" for item in issues)
    return {"issues": issues, "blocking": blocking}


def format_review_markdown(review: dict[str, Any], *, zh: bool = True) -> str:
    if not zh:
        return ""
    issues = review.get("issues") or []
    lines = ["## 报告核查", ""]
    if not issues:
        lines.append("未发现分组冲突、无法追溯的特征数量或正式图号错位。")
        lines.append("")
        return "\n".join(lines)
    lines.append("| 级别 | 代码 | 说明 |")
    lines.append("|---|---|---|")
    for item in issues:
        lines.append(
            f"| {item.get('severity') or ''} | {item.get('code') or ''} | {item.get('message') or ''} |"
        )
    lines.append("")
    if review.get("redactions"):
        lines.append(f"已从正式报告移除 {len(review['redactions'])} 句与事实库冲突的结论。")
        lines.append("")
    if review.get("blocking"):
        lines.append("存在必须先核实的问题。本报告不是完整分析报告。")
        lines.append("")
    return "\n".join(lines)


def apply_review_to_markdown(markdown: str, review: dict[str, Any], *, zh: bool = True) -> str:
    section = format_review_markdown(review, zh=zh)
    text = markdown.rstrip() + "\n\n" + section
    if review.get("blocking") and zh and text.startswith("# "):
        first, _, rest = text.partition("\n")
        if "待审查" not in first:
            text = first + "（待审查）\n" + rest
    return text


def write_report_review(review: dict[str, Any], output_dir: str | Path) -> Path:
    path = Path(output_dir) / "report_review.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
