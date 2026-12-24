"""证据约束的生物学解释：LLM 只能引用证据包编号（R/C/K/L），输出经引用、实体与措辞校验后渲染为报告章节。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from web_frontend.backend.agent_c.bio_knowledge import compound_vocabulary, load_cards, normalize_name
from web_frontend.backend.agent_c.bio_literature import EVIDENCE_DIRNAME
from agent_c.plotting.json_parse import extract_first_json_object

SECTION_TITLE_ZH = "## 生物学解释（检索增强）"
SECTION_TITLE_EN = "## Biological interpretation (retrieval-augmented)"

BIO_SYSTEM = """你是代谢组学结果的生物学解释助手。只依据用户给出的【证据包】撰写，输出 JSON（不要 markdown 代码块）。按用户提示中指定的语言输出，不要自行改换语言。

研究目标只说明用户关心的问题，不能作为实验设计、实测结果或引用依据。分组、比较和样本数只能依据对应的结果记录。
证据编号：R=本次分析的结果事实；C=人工整理的知识卡片（附文献）；K=KEGG 数据库中的化合物-通路归属；L=检索到的文献摘要片段；E=结果中的化合物/通路实体。

硬性规则：
1. 每条 finding 必须在 result_refs 中引用至少一个 R（本次数据的观察），并在 evidence_refs 中引用支持其生物学含义的 C/K/L。只能使用证据包中存在的编号；result_refs、evidence_refs、entities 三个列表都只填编号（如 R3、C1、E2），不填名称。
2. type 取值：fact = 只复述 R 中可核对的观察，不附加生物学含义，evidence_refs 留空；inference = R 的观察结合 C/K/L 的已知知识给出的有依据解释；hypothesis = 需要实验验证的推测。观察与解释请拆成两条 finding。
3. 化合物与通路只能使用 entities 中的名称；不得引入证据包中没有的化合物、通路、数值或文献。
4. 注释状态为“谱库候选，未核验”或“仅 KEGG 质量/分子式推定”的化合物，必须写成“注释为 X 的特征”或“候选 X”，不得写成已确证鉴定。
5. 文献或卡片若来自其他基质、其他茶类、体外或动物模型，statement 中要注明适用范围；不得把文献结论写成本次样本已证实的结论。relation 为 background 或 evidence_type 为 abstract_snippet 的文献只是背景，不能写成与本次结果的变化方向一致，也不能代替结果事实。
6. 分组差异只是关联，不得写“导致/驱动/证明”某机制；不得宣称首次发现。
7. KEGG 参考通路图跨物种：植物样本命中“人类疾病通路”或“细胞/机体系统（动物生理通路）”时，只能说明这是参考图映射的结果，不代表样本中存在该生理过程；富集结论受注释可靠性和背景集影响。
8. identity_status 为 no_identity 时：findings 只能描述特征或分组模式（引用 R），不得出现任何化合物名称或化合物功能论断；把分组模式联系到工艺、季节、品质等背景知识的论述只能是 hypothesis；可以在 validation_suggestions 中结合 C/L 建议需要靶向验证的代谢物类别，并把引用编号写进 evidence_refs。
9. 证据不足以解释的结果写入 unresolved，不要勉强解释。没有化合物注释时，不要写具体代谢物功能或通路机制；知识卡片和文献只作为领域背景。
10. 若 R 写明监督分组与 metadata 全部分组不一致，或证据包 grouping_conflict 为 true，不得把结果说成另一套比较；按 contrast_id 区分各次比较，不得跨比较合并。比较编号仅用于区分范围，不能作为证据编号。不得把组均值计数解释成加工阶段、环境条件、等级或代谢活性，除非某条 R 明确记录了这些字段。
11. 样本数须来自相应分析的设计记录。图表百分比和 VIP 数值只能复述 figure_facts 中的 value，不能改成图上估计的数字。

输出结构：
{
  "summary": "2-3 句总体概述，不含新数字；同样遵守规则 4-6（候选写成“注释为…”，不写因果）",
  "findings": [
    {"statement": "一句到两句", "type": "fact|inference|hypothesis",
     "result_refs": ["R3"], "evidence_refs": ["C1", "L2"], "entities": ["E1"]}
  ],
  "unresolved": ["……"],
  "validation_suggestions": [{"text": "……", "evidence_refs": ["C2"]}]
}
"""

_TYPE_LABEL_ZH = {"fact": "事实", "inference": "推断", "hypothesis": "假设"}
_REF_RE = re.compile(r"^[RCKLE]\d+$")
_INLINE_REF_RE = re.compile(r"(?<![A-Za-z0-9])([RCKLE]\d+)(?![A-Za-z0-9])")


# ---------------------------------------------------------------- prompt
def compact_pack(pack: dict[str, Any]) -> dict[str, Any]:
    return {
        "identity_status": pack.get("identity_status"),
        "identity_gap": pack.get("identity_gap"),
        "grouping_conflict": pack.get("grouping_conflict"),
        "comparison": pack.get("comparison"),
        "figure_facts": pack.get("figure_facts") or [],
        "matrices": [m.get("label") for m in pack.get("matrices") or []],
        "result_facts": [{k: row[k] for k in ("id", "text", "contrast_id") if k in row}
                         for row in pack.get("result_facts") or []],
        "pathway_graphs": pack.get("pathway_graphs") or [],
        "annotation_candidates": pack.get("annotation_candidates") or [],
        "annotation_conflicts": pack.get("annotation_conflicts") or [],
        "statistics_status": pack.get("statistics_status") or {},
        "grouping_status": pack.get("grouping_status") or {},
        "pathway_comparisons": pack.get("pathway_comparisons") or [],
        "enrichment_outcomes": pack.get("enrichment_outcomes") or [],
        "entities": [
            {"id": e["entity_id"], "kind": e["kind"], "name": e["name"], "status": e.get("status"),
             "result_refs": e.get("result_refs")}
            for e in pack.get("entities") or []
        ],
        "cards": [
            {"id": c["id"], "statement": c["statement"], "matched_entities": c["matched_entities"],
             "role": c["role"], "refs": [f"{r.get('journal')} {r.get('year')}" for r in c["refs"]]}
            for c in pack.get("cards") or []
        ],
        "kegg": [
            {"id": k["id"], "entity": k["entity_id"], "compound": k["compound"],
             "pathways": [p["name"] or p["pathway_id"] for p in k["pathways"]]}
            for k in pack.get("kegg") or []
        ],
        "literature": [
            {"id": lit["id"], "title": lit["title"], "year": lit["year"], "journal": lit["journal"],
             "snippet": lit["snippet"], "matched_entities": lit["matched_entities"], "role": lit["role"],
             "evidence_type": lit.get("evidence_type"), "relation": lit.get("relation")}
            for lit in pack.get("literature") or []
        ],
    }


def build_user_prompt(pack: dict[str, Any], *, zh: bool = True) -> str:
    objective = json.dumps(pack.get("objective") or "", ensure_ascii=False)
    language = "请用中文撰写。" if zh else "Please write in English."
    heading = "【研究目标，仅作背景】" if zh else "[Research objective, background only]"
    pack_heading = "【证据包】" if zh else "[Evidence pack]"
    return (f"{language}\n\n{heading}\n{objective}\n\n{pack_heading}\n"
            + json.dumps(compact_pack(pack), ensure_ascii=False, indent=1))


# ---------------------------------------------------------------- validation
def _refs(value: Any) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[,，;；\s]+", value)
    out = []
    for item in value or []:
        ref = str(item).strip().strip("[]").upper()
        if ref and ref not in out:
            out.append(ref)
    return out


def _with_inline_refs(refs: list[str], text: str, all_ids: set[str], prefixes: str) -> list[str]:
    """Models often cite "(C3, L2)" in the sentence but leave the ref list short."""
    out = list(refs)
    for ref in _INLINE_REF_RE.findall(text):
        if ref in all_ids and ref[0] in prefixes and ref not in out:
            out.append(ref)
    return out


def _entity_refs(values: list[str], pack: dict[str, Any], known_e: set[str]) -> tuple[list[str], list[str]]:
    """Models sometimes list entity names instead of E ids; map names back, report the rest."""
    by_name: dict[str, str] = {}
    for ent in pack.get("entities") or []:
        for n in [ent["name"], *(ent.get("synonyms") or [])]:
            by_name.setdefault(normalize_name(n), ent["entity_id"])
    ids, unmapped = [], []
    for value in values:
        eid = value if value in known_e else by_name.get(normalize_name(value))
        if eid and eid not in ids:
            ids.append(eid)
        elif not eid:
            unmapped.append(value)
    return ids, unmapped


def _known_ids(pack: dict[str, Any]) -> dict[str, set[str]]:
    return {
        "R": {r["id"] for r in pack.get("result_facts") or []},
        "C": {c["id"] for c in pack.get("cards") or []},
        "K": {k["id"] for k in pack.get("kegg") or []},
        "L": {lit["id"] for lit in pack.get("literature") or []},
        "E": {e["entity_id"] for e in pack.get("entities") or []},
    }


def _allowed_names(pack: dict[str, Any], cited: list[str], *, include_result_text: bool = True) -> set[str]:
    """Names a statement may mention: observed entities plus names inside the evidence it cites."""
    allowed: set[str] = set()
    for ent in pack.get("entities") or []:
        for n in [ent["name"], *(ent.get("synonyms") or [])]:
            allowed.add(normalize_name(n))
    card_terms = {c["card_id"]: c.get("entities") or [] for c in load_cards()}
    texts: list[str] = []
    for card in pack.get("cards") or []:
        if card["id"] in cited:
            allowed.update(normalize_name(t) for t in card_terms.get(card["card_id"], []))
            texts.append(card["statement"])
    for k in pack.get("kegg") or []:
        if k["id"] in cited:
            texts += [p.get("name") or "" for p in k["pathways"]]
    for lit in pack.get("literature") or []:
        if lit["id"] in cited:
            texts += [lit["title"], lit["snippet"]]
    for p in pack.get("pathways") or []:
        texts.append(p.get("name") or "")
    if include_result_text:
        for r in pack.get("result_facts") or []:
            texts.append(r["text"])
    allowed.add("__evidence_text__ " + normalize_name(" ".join(texts)))
    return allowed


def unsupported_names(statement: str, allowed: set[str], vocab: dict[str, str]) -> list[str]:
    norm = " " + normalize_name(statement) + " "
    evidence_blob = next((a for a in allowed if a.startswith("__evidence_text__ ")), "")
    evidence_blob = " " + evidence_blob[len("__evidence_text__ "):] + " "
    hits = []
    for term in vocab:
        if f" {term} " not in norm and not (re.search(r"[\u4e00-\u9fff]", term) and term in norm):
            continue
        if term in allowed or f" {term} " in evidence_blob or any(
            f" {term} " in f" {a} " for a in allowed if not a.startswith("__")
        ):
            continue
        hits.append(term)
    # A longer matched name subsumes the shorter fragments it contains.
    return [h for h in hits if not any(h != o and h in o for o in hits)]


def validate_interpretation(parsed: dict[str, Any], pack: dict[str, Any], *, zh: bool = True) -> dict[str, Any]:
    known = _known_ids(pack)
    all_ids = set().union(*known.values())
    vocab = compound_vocabulary()
    no_identity = pack.get("identity_status") == "no_identity"
    corrections: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    for index, raw in enumerate(parsed.get("findings") or []):
        if not isinstance(raw, dict):
            continue
        statement = str(raw.get("statement") or "").strip()
        if not statement:
            continue
        ftype = str(raw.get("type") or "inference").strip().casefold()
        if ftype not in _TYPE_LABEL_ZH:
            ftype = "inference"
        rrefs = _refs(raw.get("result_refs"))
        erefs = _refs(raw.get("evidence_refs"))
        raw_ents = [str(e).strip() for e in (raw.get("entities") or []) if str(e).strip()]
        ents, unmapped = _entity_refs(raw_ents, pack, known["E"])
        if unmapped and not no_identity:
            corrections.append({"index": index, "reason": "entity_unmapped", "entities": unmapped,
                                "original": statement})
        bad = [r for r in rrefs + erefs if not _REF_RE.match(r) or r not in all_ids]
        misplaced = [r for r in rrefs if not r.startswith("R")] + [r for r in erefs if r[:1] not in "CKL"]
        if bad or misplaced:
            corrections.append({"index": index, "reason": "unknown_ref", "refs": bad + misplaced,
                                "original": statement})
            continue
        rrefs = _with_inline_refs(rrefs, statement, all_ids, "R")
        erefs = _with_inline_refs(erefs, statement, all_ids, "CKL")
        if no_identity:
            # Without annotations no compound may appear in a finding, even if a cited card names it.
            names = unsupported_names(statement, _allowed_names(pack, [], include_result_text=False), vocab)
            if names or raw_ents:
                corrections.append({"index": index, "reason": "compound_claim_without_identity",
                                    "names": names, "original": statement})
                continue
        names = unsupported_names(statement, _allowed_names(pack, erefs), vocab)
        if names:
            corrections.append({"index": index, "reason": "unsupported_compound", "names": names,
                                "original": statement})
            continue
        finding = {"statement": statement, "type": ftype, "result_refs": rrefs,
                   "evidence_refs": erefs, "entities": ents}
        if ftype == "fact" and not rrefs:
            finding["type"] = "inference"
            finding["_downgraded"] = "fact_without_result_ref"
            corrections.append({"index": index, "reason": "fact_without_result_ref", "original": statement})
        elif ftype == "fact" and erefs:
            finding["type"] = "inference"
            finding["_downgraded"] = "fact_with_external_evidence"
            corrections.append({"index": index, "reason": "fact_with_external_evidence", "original": statement})
        if no_identity and erefs and finding["type"] != "hypothesis":
            # Context cards describe the matrix, not these features; any link to them is unverified.
            finding["type"] = "hypothesis"
            finding["_downgraded"] = "context_only_evidence"
            corrections.append({"index": index, "reason": "context_only_evidence", "original": statement})
        if not finding["result_refs"]:
            finding["basis"] = "背景" if zh else "background"
            if re.search(r"(本次|本研究).{0,16}(检出|测到|发现)", statement):
                corrections.append({"index": index, "reason": "background_stated_as_result", "original": statement})
                continue
        else:
            if zh:
                finding["basis"] = "本次结果" if finding["type"] == "fact" else "本次结果的解释"
            else:
                finding["basis"] = "observed result" if finding["type"] == "fact" else "interpretation of result"
        if finding["type"] in {"inference", "hypothesis"} and not erefs:
            if finding["type"] != "hypothesis":
                finding["type"] = "hypothesis"
                finding["_downgraded"] = "inference_without_evidence"
                corrections.append({"index": index, "reason": "inference_without_evidence",
                                    "original": statement})
        findings.append(finding)

    summary = str(parsed.get("summary") or "").strip()
    summary_refs = [] if no_identity else [r for f in findings for r in f["evidence_refs"]]
    if summary and unsupported_names(summary, _allowed_names(pack, summary_refs,
                                                              include_result_text=not no_identity), vocab):
        corrections.append({"reason": "summary_unsupported_compound", "original": summary})
        summary = ""
    claims = [{"statement": f["statement"], "type": f["type"],
               "source_fact": (f["result_refs"] or [""])[0]} for f in findings]
    sources = {r["id"]: r["text"] for r in pack.get("result_facts") or []}
    verified = sum(1 for f in pack.get("features") or []
                   if (f.get("annotation") or {}).get("status") == "verified")
    if verified:
        sources["candidate.verified"] = verified
    holder: dict[str, Any] = {"claims": claims, "summary": summary}
    validation_warnings: list[str] = []
    try:
        from agent_c.report_insights import apply_claim_source_validation

        for item in apply_claim_source_validation(holder, sources, zh=zh):
            corrections.append({**item, "reason": f"boundary:{item.get('reason')}"})
    except Exception as exc:  # noqa: BLE001 - shared validator is optional
        validation_warnings.append(f"来源校验器不可用：{type(exc).__name__}")
        corrections.append({"reason": "boundary_validator_unavailable", "error": str(exc)[:200]})
    for finding, claim in zip(findings, holder.get("claims") or []):
        if claim.get("type") != finding["type"]:
            finding["type"] = claim["type"]
            finding["_downgraded"] = claim.get("_downgraded") or "boundary"
    summary = str(holder.get("summary") or "")

    suggestions = []
    for raw in parsed.get("validation_suggestions") or []:
        text = str(raw.get("text") if isinstance(raw, dict) else raw or "").strip()
        refs = _refs(raw.get("evidence_refs")) if isinstance(raw, dict) else []
        if not text:
            continue
        if any(r not in all_ids for r in refs):
            corrections.append({"reason": "suggestion_unknown_ref", "original": text})
            continue
        refs = _with_inline_refs(refs, text, all_ids, "CKL")
        names = unsupported_names(text, _allowed_names(pack, refs), vocab)
        if names:
            corrections.append({"reason": "suggestion_unsupported_compound", "names": names, "original": text})
            continue
        suggestions.append({"text": text, "evidence_refs": refs})

    every_ref = sorted(known["C"] | known["K"] | known["L"])
    unresolved = []
    for item in parsed.get("unresolved") or []:
        text = str(item).strip()
        if not text:
            continue
        if unsupported_names(text, _allowed_names(pack, every_ref), vocab):
            corrections.append({"reason": "unresolved_unsupported_compound", "original": text})
            continue
        unresolved.append(text)
    return {"summary": summary, "findings": findings, "unresolved": unresolved,
            "validation_suggestions": suggestions, "corrections": corrections,
            "validation_warnings": validation_warnings}


# ---------------------------------------------------------------- deterministic fallback
def fallback_interpretation(pack: dict[str, Any], *, zh: bool = True) -> dict[str, Any]:
    """Without a model: restate R facts and attach matched cards verbatim."""
    facts = {r["id"]: r for r in pack.get("result_facts") or []}
    findings = []
    for r in pack.get("result_facts") or []:
        if r["kind"] in {"design", "pattern"}:
            findings.append({"statement": r["text"], "type": "fact", "result_refs": [r["id"]],
                             "evidence_refs": [], "entities": []})
    ents = {e["entity_id"]: e for e in pack.get("entities") or []}
    for card in pack.get("cards") or []:
        if card["role"] != "entity":
            continue
        for eid in card["matched_entities"]:
            ent = ents.get(eid)
            if not ent or not ent.get("result_refs"):
                continue
            rid = ent["result_refs"][0]
            label = ("通路" if zh else "pathway") if ent["kind"] == "pathway" else (
                "注释为该化合物的特征（谱库候选）" if zh
                else "feature annotated as this compound (library candidate)")
            statement = (f"{ent['name']}：{label}见 {rid}；相关已知知识见 {card['id']}（{card['statement']}）"
                         if zh else
                         f"{ent['name']}: {label} is recorded in {rid}; related knowledge is in "
                         f"{card['id']} ({card['statement']})")
            findings.append({
                "statement": statement,
                "type": "inference",
                "result_refs": [rid] if rid in facts else [],
                "evidence_refs": [card["id"]],
                "entities": [eid],
            })
    suggestions = []
    for card in pack.get("cards") or []:
        if card["role"] == "matrix_context":
            suggestions.append({"text": (f"可结合靶向定量核对：{card['statement']}" if zh
                                         else f"Use targeted quantification to verify: {card['statement']}"),
                                "evidence_refs": [card["id"]]})
    return {"summary": "", "findings": findings, "unresolved": [], "validation_suggestions": suggestions[:4],
            "corrections": []}


# ---------------------------------------------------------------- render
def _cell(text: str) -> str:
    return str(text or "").replace("|", "\\|").replace("\n", " ").strip()


def _ref_link(ref: dict[str, Any]) -> str:
    parts = []
    if ref.get("pmid"):
        parts.append(f"[PMID:{ref['pmid']}](https://pubmed.ncbi.nlm.nih.gov/{ref['pmid']}/)")
    if ref.get("doi"):
        parts.append(f"[doi:{ref['doi']}](https://doi.org/{ref['doi']})")
    return " ".join(parts)


def _coverage_line(pack: dict[str, Any]) -> str:
    feats = pack.get("features") or []
    n_comp = sum(1 for e in pack.get("entities") or [] if e["kind"] == "compound")
    n_verified = sum(1 for f in feats if (f.get("annotation") or {}).get("status") == "verified")
    n_path = len(pack.get("pathways") or [])
    n_meta = sum(1 for p in pack.get("pathways") or [] if p.get("category") == "metabolism")
    sources = sorted({q.get("source") for q in pack.get("queries") or [] if q.get("source")})
    matrices = "、".join(m.get("label") or "" for m in pack.get("matrices") or []) or "未识别"
    return (
        f"**证据覆盖**：注释特征 {len(feats)} 个（核验 {n_verified} 个，其余为谱库候选），"
        f"用于检索的化合物 {n_comp} 个；显著富集通路 {n_path} 条（代谢通路 {n_meta} 条）；"
        f"知识卡片 {len(pack.get('cards') or [])} 条，KEGG 归属 {len(pack.get('kegg') or [])} 条，"
        f"文献 {len(pack.get('literature') or [])} 篇。检索模式 {pack.get('mode')}"
        + (f"（{'/'.join(sources)}）" if sources else "")
        + f"；研究基质：{matrices}。"
    )


def build_evidence_matrix(pack: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per background card or compound-linked paper. Unknown features stay unmatched."""
    rows: list[dict[str, Any]] = []
    no_identity = pack.get("identity_status") == "no_identity"
    if no_identity:
        for card in pack.get("cards") or []:
            if card.get("role") != "matrix_context":
                continue
            ref = (card.get("refs") or [{}])[0]
            rows.append({
                "claim_id": card.get("id") or "",
                "claim": card.get("statement") or "",
                "related_feature": "",
                "compound_id": "",
                "evidence_type": "background",
                "relevance": "low",
                "source": {
                    "title": ref.get("title") or "",
                    "doi": ref.get("doi") or "",
                    "pmid": ref.get("pmid") or "",
                },
                "evidence_text": card.get("statement") or "",
                "limitations": "没有化合物注释，不能对应到本次特征，也不能作为本次测到该化合物的证据。",
            })
        return rows[:12]
    entities = {e.get("entity_id"): e for e in pack.get("entities") or []}
    for lit in pack.get("literature") or []:
        matched = [entities[i] for i in lit.get("matched_entities") or [] if i in entities]
        if not matched and lit.get("relation") != "compound_linked":
            continue
        names = "、".join(e.get("name") or "" for e in matched) or ""
        result_refs = []
        for ent in matched:
            for ref in ent.get("result_refs") or []:
                if ref not in result_refs:
                    result_refs.append(ref)
        rows.append({
            "claim_id": lit.get("id") or "",
            "claim": lit.get("snippet") or lit.get("title") or "",
            "related_feature": "、".join(result_refs),
            "compound_id": names,
            "evidence_type": "indirect" if lit.get("relation") == "compound_linked" else "background",
            "relevance": "medium" if lit.get("relation") == "compound_linked" else "low",
            "source": {
                "title": lit.get("title") or "",
                "doi": lit.get("doi") or "",
                "pmid": lit.get("pmid") or "",
            },
            "evidence_text": lit.get("snippet") or "",
            "limitations": "证据来自摘要片段。没有记录 log2FC 方向时，不能写成与本次结果的升降一致。",
        })
    return rows[:12]


def _matrix_markdown(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return []
    lines = [
        "### 文献证据矩阵",
        "",
        "| 编号 | 关联对象 | 证据关系 | 可支持的范围 |",
        "|---|---|---|---|",
    ]
    for row in rows:
        target = row.get("compound_id") or row.get("related_feature") or "未对应到本次特征"
        lines.append(
            f"| {row.get('claim_id') or ''} | {_cell(target)} | {row.get('evidence_type') or ''} / {row.get('relevance') or ''} | {_cell(row.get('limitations') or '')} |"
        )
    lines.append("")
    return lines


def _format_bio_markdown_en(pack: dict[str, Any], interp: dict[str, Any]) -> str:
    """Render the same validated evidence in English without mixed-language labels."""
    lines = [SECTION_TITLE_EN, "",
             "> This section uses numbered evidence only. R is an observed result, C is a knowledge card, "
             "K is a KEGG reference, and L is literature evidence. Library candidates are not confirmed compounds.", ""]
    no_identity = pack.get("identity_status") == "no_identity"
    if no_identity:
        lines += ["### Interpretation of this analysis", "",
                  "No reliable compound identity was available. These features cannot be assigned to specific "
                  "metabolites or pathways, so this section does not make compound-level mechanism claims.", ""]
    if interp.get("summary") and not no_identity:
        lines += [str(interp["summary"]), ""]
    findings = interp.get("findings") or []
    rows = [f for f in findings if (f.get("basis") or "result") not in {"背景", "background"}]
    background = [f for f in findings if f.get("basis") in {"背景", "background"}]
    if rows:
        lines += ["### Findings", "", "| # | Statement | Type | Basis | Result refs | Evidence refs |",
                  "|---|---|---|---|---|---|"]
        for i, finding in enumerate(rows, 1):
            lines.append("| {i} | {statement} | {kind} | {basis} | {results} | {evidence} |".format(
                i=i, statement=_cell(finding.get("statement", "")),
                kind=finding.get("type", "inference"), basis=finding.get("basis", "result"),
                results=", ".join(finding.get("result_refs") or []) or "—",
                evidence=", ".join(finding.get("evidence_refs") or []) or "—"))
        lines.append("")
    if background:
        lines += ["### Background evidence", "", "| # | Statement | Type | Evidence refs |",
                  "|---|---|---|---|"]
        for i, finding in enumerate(background, 1):
            lines.append(f"| {i} | {_cell(finding.get('statement', ''))} | "
                         f"{finding.get('type', 'inference')} | "
                         f"{', '.join(finding.get('evidence_refs') or []) or '—'} |")
        lines.append("")
    unresolved = interp.get("unresolved") or []
    if pack.get("identity_gap") or unresolved:
        lines += ["### Unresolved", ""]
        if pack.get("identity_gap"):
            lines.append(f"- {pack['identity_gap'].get('reason', 'Compound identity is incomplete.')}")
        lines.extend(f"- {item}" for item in unresolved)
        lines.append("")
    suggestions = interp.get("validation_suggestions") or []
    if suggestions:
        lines += ["### Validation suggestions", ""]
        lines.extend(f"- {item.get('text', '')}"
                     + (f" ({', '.join(item.get('evidence_refs') or [])})" if item.get("evidence_refs") else "")
                     for item in suggestions)
        lines.append("")
    if interp.get("corrections"):
        lines += ["", f"> {len(interp['corrections'])} model statements were removed or downgraded during validation."]
    return "\n".join(lines).rstrip() + "\n"


def format_bio_markdown(pack: dict[str, Any], interp: dict[str, Any], *, zh: bool = True) -> str:
    if not zh:
        return _format_bio_markdown_en(pack, interp)
    lines = [
        SECTION_TITLE_ZH if zh else SECTION_TITLE_EN,
        "",
        "> 本节只基于编号证据生成：R 为本次结果事实，C 为知识卡片，K 为 KEGG 数据库归属，L 为文献摘要。"
        "化合物注释为谱库候选、未经标准品核验；文献结论不等于本次样本的结论。正式发表前请核对原文。",
        "",
        _coverage_line(pack),
        "",
    ]
    no_identity = pack.get("identity_status") == "no_identity"
    if zh and no_identity:
        lines += [
            "### 本次研究的结果解释",
            "",
            "本次分析只报告进入监督模型的特征变量。由于没有 MS/MS 谱图和可靠的化合物结构注释，"
            "不能把这些特征映射成具体代谢物或代谢通路，也不能形成代谢机制推断。",
            "",
        ]
    if interp.get("summary") and not no_identity:
        lines += [interp["summary"], ""]
    findings = interp.get("findings") or []
    cited: list[str] = []

    def _finding_rows(items: list[dict[str, Any]], start: int) -> int:
        number = start
        for finding in items:
            number += 1
            label = _TYPE_LABEL_ZH.get(finding["type"], finding["type"])
            if finding.get("_downgraded"):
                label += "（已降级）"
            basis = finding.get("basis") or ("本次结果" if finding.get("result_refs") else "背景")
            lines.append(
                f"| {number} | {_cell(finding['statement'])} | {label} | {basis} | "
                f"{', '.join(finding['result_refs']) or '—'} | {', '.join(finding['evidence_refs']) or '—'} |"
            )
            cited.extend(finding["result_refs"])
            cited.extend(finding["evidence_refs"])
        return number

    result_findings = [f for f in findings if (f.get("basis") or "本次结果") != "背景"]
    background_findings = [f for f in findings if f.get("basis") == "背景"]
    if result_findings:
        lines += [
            "「本次结果」只复述带 R 编号的观察。",
            "",
            "| # | 发现 | 类型 | 归属 | 结果依据 | 知识/文献依据 |",
            "|---|---|---|---|---|---|",
        ]
        _finding_rows(result_findings, 0)
        lines.append("")
    if zh and (no_identity or background_findings):
        lines += [
            "### 领域背景",
            "",
            "下列内容来自知识卡片或文献，只提供研究背景。它们不是本次实验检测到相应化合物的证据，"
            "也不能对应到尚未注释的特征编号。",
            "",
        ]
        if background_findings:
            lines += [
                "| # | 发现 | 类型 | 归属 | 结果依据 | 知识/文献依据 |",
                "|---|---|---|---|---|---|",
            ]
            _finding_rows(background_findings, len(result_findings))
            lines.append("")
    if zh:
        lines += _matrix_markdown(build_evidence_matrix(pack))
    facts = {r["id"]: r for r in pack.get("result_facts") or []}
    cited_r = [r for r in dict.fromkeys(cited) if r in facts]
    if cited_r:
        lines += ["### 引用的结果事实", ""]
        lines += [f"- **{r}**：{facts[r]['text']}（`{facts[r].get('source') or '—'}`）" for r in cited_r]
        lines.append("")

    gap = pack.get("identity_gap")
    unresolved = interp.get("unresolved") or []
    if gap or unresolved:
        lines += ["### 未能解释的部分", ""]
        if gap:
            lines.append(f"- {gap['reason']}，因此本节不对任何化合物的生物学功能下结论。")
            if gap.get("missing_analyses"):
                lines.append("- 需要补做：" + "；".join(gap["missing_analyses"]) + "。")
            if gap.get("b_stages"):
                lines.append("- B 执行记录：" + "；".join(f"`{s['stage']}` = {s['status']}" for s in gap["b_stages"]))
        lines += [f"- {u}" for u in unresolved]
        lines.append("")

    suggestions = interp.get("validation_suggestions") or []
    if suggestions:
        lines += ["### 后续验证建议", ""]
        for s in suggestions:
            refs = s.get("evidence_refs") or []
            lines.append(f"- {s['text']}" + (f"（{', '.join(refs)}）" if refs else ""))
            cited += refs
        lines.append("")

    cited_set = set(cited)
    ref_lines = []
    for card in pack.get("cards") or []:
        if card["id"] in cited_set:
            refs = "；".join(f"{r.get('title')}. {r.get('journal')} {r.get('year')}. {_ref_link(r)}"
                            for r in card["refs"])
            ref_lines.append(f"- **[{card['id']}]** 知识卡片 `{card['card_id']}`：{refs}")
    for k in pack.get("kegg") or []:
        if k["id"] in cited_set:
            paths = "、".join(f"{p['pathway_id']} {p['name']}" for p in k["pathways"])
            ref_lines.append(f"- **[{k['id']}]** KEGG {k['kegg_id']}（{k['compound']}）参考通路：{paths}")
    for lit in pack.get("literature") or []:
        if lit["id"] in cited_set:
            relation = "背景" if lit.get("relation") == "background" or lit.get("role") == "matrix_context" else "化合物关联"
            evidence = "摘要片段" if lit.get("evidence_type") in {None, "", "abstract_snippet"} else str(lit.get("evidence_type"))
            ref_lines.append(
                f"- **[{lit['id']}]** {lit.get('authors') or ''} ({lit.get('year')}). "
                f"{lit.get('title')}. *{lit.get('journal')}*. {_ref_link(lit)} "
                f"（{relation}，{evidence}，不是全文对照，也不能单独证明本次变化方向）"
            )
    if ref_lines:
        lines += ["### 参考文献", ""] + ref_lines
        n_lit = len(pack.get("literature") or [])
        n_cited = sum(1 for lit in pack.get("literature") or [] if lit["id"] in cited_set)
        lines += ["", f"共检索到文献 {n_lit} 篇，本节引用 {n_cited} 篇；完整证据见 "
                      f"`agent_c_output/{EVIDENCE_DIRNAME}/bio_evidence.json`。"]
    corrections = interp.get("corrections") or []
    if corrections:
        lines += ["", f"> 校验共剔除或降级 {len(corrections)} 条模型输出，明细见 `bio_interpretation.json`。"]
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------- entry
def generate_bio_interpretation(
    pack: dict[str, Any],
    out_dir: str | Path,
    *,
    use_llm: bool = True,
    llm_client: Any | None = None,
    language: str | None = None,
    temperature: float = 0.1,
) -> dict[str, Any]:
    """Return {summary, findings, ..., markdown, source}; writes ``bio_evidence/bio_interpretation.json``."""
    zh = (language or "zh").lower().startswith("zh")
    path = Path(out_dir) / EVIDENCE_DIRNAME / "bio_interpretation.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    fingerprint = pack.get("fingerprint")
    if pack.get("mode") == "offline" and path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if cached.get("evidence_fingerprint") == fingerprint and cached.get("markdown"):
                cached["source"] = "cached"
                return cached
        except (OSError, ValueError):
            pass

    payload: dict[str, Any] = {"evidence_fingerprint": fingerprint, "mode": pack.get("mode")}
    parsed: dict[str, Any] | None = None
    if use_llm:
        try:
            if llm_client is None:
                from agent_c.plotting.web_llm import WebLLMClient

                llm_client = WebLLMClient()
            raw = llm_client.think_complete(
                [{"role": "system", "content": BIO_SYSTEM},
                 {"role": "user", "content": build_user_prompt(pack, zh=zh)}],
                temperature=temperature,
                max_tokens=8192,
            )
            parsed = extract_first_json_object(str(raw or ""))
            if not parsed.get("findings") and not parsed.get("summary"):
                payload["error"] = "LLM JSON 缺少 findings/summary"
                parsed = None
        except Exception as exc:  # noqa: BLE001 - fall back to deterministic text
            payload["error"] = str(exc)[:300]
            parsed = None
    if parsed is not None:
        interp = validate_interpretation(parsed, pack, zh=zh)
        payload["source"] = "llm"
        if not interp["findings"]:
            fb = validate_interpretation(fallback_interpretation(pack, zh=zh), pack, zh=zh)
            interp["findings"] = fb["findings"]
            interp["validation_warnings"] = list(dict.fromkeys(
                interp.get("validation_warnings", []) + fb.get("validation_warnings", [])))
            payload["source"] = "llm+fallback"
    else:
        interp = validate_interpretation(fallback_interpretation(pack, zh=zh), pack, zh=zh)
        payload["source"] = "fallback"
    payload.update(interp)
    payload.setdefault("validation_warnings", [])
    payload["markdown"] = format_bio_markdown(pack, interp, zh=zh)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    payload["path"] = str(path)
    return payload


def merge_bio_section(base_markdown: str, section_md: str, *, zh: bool = True) -> str:
    """Insert before 科学解读 (same anchor as the insights section), else before 结论, else append."""
    if not section_md.strip():
        return base_markdown
    for anchor in (("## 科学解读", "## 结论") if zh else ("## Scientific Interpretation", "## Conclusion")):
        if anchor in base_markdown:
            return base_markdown.replace(anchor, section_md.rstrip() + "\n\n" + anchor, 1)
    return base_markdown.rstrip() + "\n\n" + section_md


__all__ = [
    "BIO_SYSTEM",
    "fallback_interpretation",
    "format_bio_markdown",
    "generate_bio_interpretation",
    "merge_bio_section",
    "unsupported_names",
    "validate_interpretation",
]
