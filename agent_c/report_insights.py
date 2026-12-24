"""Source checks retained for the web biological interpretation module."""
from __future__ import annotations

import math
import re
from typing import Any


def _to_number(value: Any) -> float | None:
    """Parse a numeric value strictly: full-string float, reject NaN/Inf and embedded digits.

    ``"1e-3"`` → 0.001; ``"NaN"`` / ``"inf"`` → None; ``"data2"`` → None (no regex digit extraction).
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _interpretation_boundary_conflicts(text: str) -> list[str]:
    """Identify unsupported assertions, preserving explicit hypotheses/caveats."""
    patterns = {
        "novelty_not_established": r"首次(?:系统|全面|揭示|发现|解析|证实|描绘|报道)",
        "group_association_not_causation": (
            r"(?:加工|采摘|等级|分级)[^。！？；\n]{0,50}(?:导致|驱动|引起|决定)"
            r"[^。！？；\n]{0,60}(?:代谢|成分|生化|通路|重塑)"),
        "heatmap_not_biological_validation": (
            r"热图[^。！？；\n]{0,50}(?:验证|证实|证明)"
            r"[^。！？；\n]{0,60}(?:生物学|机制|通路)"),
    }
    conflicts = []
    for reason, pattern in patterns.items():
        for match in re.finditer(pattern, text):
            clause_start = max(text.rfind(mark, 0, match.start()) for mark in "，,；;。\n") + 1
            qualifier = text[clause_start:match.end()]
            if not re.search(r"不能|无法|不足以|尚未|未(?:核验|验证|证明)|不(?:宣称|代表|等同|构成|验证|证实|证明)|"
                             r"并非|没有|假设|可能|或许|推测|有待|尚待|需要[^。；]*验证", qualifier):
                conflicts.append(reason)
                break
    return conflicts


def apply_claim_source_validation(
    parsed: dict[str, Any],
    source_facts: dict[str, Any] | None,
    *,
    zh: bool = True,
) -> list[dict[str, Any]]:
    """A structured claim typed as fact must cite an available source fact.

    Unverified hypotheses are preserved; unsourced "facts", invented FDR and
    over-stated confirmation are corrected and recorded.
    """
    claims = parsed.get("claims")
    if not isinstance(claims, list):
        claims = []
    sources = source_facts or {}
    class_figure = any(key.endswith(".plot_type") and value == "chemical_class_bar"
                       for key, value in sources.items())
    matched_features = _to_number(sources.get("candidate.features_with_candidate"))

    def conflicts_for(text: str) -> list[str]:
        conflicts = _interpretation_boundary_conflicts(text)
        zero_match = re.search(r"(?:直接|谱库)匹配(?:数量|数|命中数)?\s*(?:为|是|=)\s*(?:零|0)", text)
        if (class_figure and matched_features is not None and matched_features > 0
                and re.search(r"分类|类别|启发式|heuristic|classif", text, re.I)
                and zero_match
                and not re.search(r"不能|不应|不等于|不代表|不意味着|并非|并不|不得|not\s+equivalent",
                                  text[max(0, zero_match.start() - 45):zero_match.start()], re.I)):
            conflicts.append("category_evidence_not_library_hits")
        return conflicts

    verified_candidates = sources.get("candidate.verified")
    fdr_available = any(str(key).endswith("target_decoy_fdr") or key == "method.target_decoy_fdr"
                        for key in sources)
    corrections: list[dict[str, Any]] = []
    for index, claim in enumerate(claims):
        if not isinstance(claim, dict):
            continue
        text = str(claim.get("statement") or claim.get("text") or "")
        claim_type = str(claim.get("type") or "").strip().casefold()
        source_fact = str(claim.get("source_fact") or "").strip()
        conflicts = conflicts_for(text)
        if conflicts and claim_type != "hypothesis":
            claim["type"] = "hypothesis"
            claim["_downgraded"] = "unsupported_interpretation"
            claim_type = "hypothesis"
            corrections.append({"index": index, "reason": "unsupported_interpretation",
                                "conflicts": conflicts, "original": text})
        if claim_type == "fact":
            if not source_fact or source_fact not in sources:
                claim["type"] = "inference"
                claim["_downgraded"] = "unsourced_fact"
                corrections.append({"index": index, "reason": "unsourced_fact",
                                    "original_type": "fact", "original": text})
        low = text.casefold()
        if re.search(r"fdr|错误发现率|q-?value", low) and not fdr_available:
            claim["_fdr_not_computed"] = True
            if claim_type in {"fact", "inference"} and claim.get("type") != "hypothesis":
                claim["type"] = "hypothesis"
            corrections.append({"index": index, "reason": "fdr_not_computed", "original": text})
        if re.search(r"确证|confirmed|conclusively identified|identity proven", low):
            if not verified_candidates:
                claim["_identity_unconfirmed"] = True
                if claim.get("type") != "hypothesis":
                    claim["type"] = "hypothesis"
                corrections.append({"index": index, "reason": "identity_not_confirmed",
                                    "original": text})
    boundaries = {
        "novelty_not_established": ("本次分析仅描述当前样本及已执行方法覆盖的结果，未核验首次性。" if zh
                                    else "This analysis describes the current samples; novelty has not been established."),
        "group_association_not_causation": ("分组差异是关联观察，当前结果不足以证明加工或采摘引起代谢重塑。" if zh
                                            else "Group differences are associations, not evidence of processing or picking causing metabolic remodelling."),
        "heatmap_not_biological_validation": ("热图展示所选特征的相对丰度模式，不构成生物学合理性或筛选正确性的独立验证。" if zh
                                               else "A heatmap displays selected abundance patterns; it is not independent biological validation."),
        "category_evidence_not_library_hits": (
            (f"谱库检索为 {int(matched_features)} 个特征提供候选注释；"
             "Direct 和 Heuristic 表示化学类别的证据来源。" if zh else
             f"Library searches provided candidate annotations for {int(matched_features)} features; "
             "Direct and Heuristic label the evidence sources for chemical categories.")
            if matched_features is not None else
            ("Direct 和 Heuristic 表示化学类别的证据来源。" if zh else
             "Direct and Heuristic label the evidence sources for chemical categories.")),
    }

    def visit(value: Any, path: str) -> Any:
        if isinstance(value, str):
            parts = re.split(r"(?<=[。！？；!?;])", value)
            for index, sentence in enumerate(parts):
                conflicts = conflicts_for(sentence)
                if conflicts:
                    replacement = " ".join(boundaries[reason] for reason in conflicts)
                    corrections.append({"path": path, "reason": "unsupported_interpretation",
                                        "conflicts": conflicts, "original": sentence,
                                        "replacement": replacement})
                    parts[index] = replacement
            return "".join(parts)
        if isinstance(value, list):
            return [visit(item, f"{path}[{index}]") for index, item in enumerate(value)]
        if isinstance(value, dict):
            return {key: visit(item, f"{path}.{key}") for key, item in value.items()}
        return value

    for key in list(parsed):
        if key not in {"claims", "next_steps", "limitations"} and not key.endswith("_corrections"):
            parsed[key] = visit(parsed[key], key)
    if corrections:
        parsed["claim_source_corrections"] = corrections
    return corrections
