"""本地生物学知识层：研究基质识别、知识卡片匹配、KEGG 化合物-通路归属。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from web_frontend.backend.agent_c.bio_targets import (
    KNOWLEDGE_DIR,
    kegg_compound_names,
    kegg_compound_pathways,
    kegg_pathway_names,
    pathway_category,
)

_STEREO_PREFIX = re.compile(r"^(?:\([+\-±]\)-|\(\s*[rs]\s*\)-|dl-|d-|l-|[+\-]-)+", re.I)


def normalize_name(name: str) -> str:
    """Casefold, drop stereo prefixes and punctuation so library and card names compare."""
    s = str(name or "").strip().casefold()
    s = s.replace("γ", "gamma-").replace("α", "alpha-").replace("β", "beta-")
    s = _STEREO_PREFIX.sub("", s)
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _contains_term(haystack: str, term: str) -> bool:
    if not term:
        return False
    if re.search(r"[\u4e00-\u9fff]", term):
        return term in haystack
    return re.search(rf"(?<![\w]){re.escape(term)}(?![\w])", haystack) is not None


def name_matches(name: str, terms: list[str]) -> bool:
    norm = normalize_name(name)
    for term in terms:
        t = normalize_name(term)
        if len(t) >= 3 and (_contains_term(norm, t) or _contains_term(t, norm) and len(norm) >= 5):
            return True
    return False


def load_matrix_terms() -> list[dict[str, Any]]:
    path = KNOWLEDGE_DIR / "matrix_terms.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        matrices = data.get("matrices")
        if not isinstance(matrices, list):
            raise ValueError("matrices must be a list")
        return list(matrices)
    except (OSError, ValueError, TypeError):
        return []


def knowledge_warnings() -> list[str]:
    """Report unavailable local knowledge without stopping the main report."""
    warnings: list[str] = []
    matrix_path = KNOWLEDGE_DIR / "matrix_terms.json"
    if not matrix_path.is_file():
        warnings.append("矩阵词表缺失，未进行材料类型识别")
    cards_dir = KNOWLEDGE_DIR / "cards"
    if not cards_dir.is_dir():
        warnings.append("知识卡片目录缺失，未提供知识卡片")
    elif not list(cards_dir.glob("*.json")):
        warnings.append("知识卡片目录为空，未提供知识卡片")
    if not (KNOWLEDGE_DIR / "compound_pathway.tsv").is_file():
        warnings.append("KEGG 本地表缺失：compound_pathway.tsv")
    if not (KNOWLEDGE_DIR / "kegg_pathway_class.tsv").is_file():
        warnings.append("KEGG 官方通路分类表缺失：当前类别仅为编号范围回退，不能视为官方分类")
    try:
        if not kegg_compound_names():
            warnings.append("KEGG 化合物名称表为空或不可用")
        if not kegg_pathway_names():
            warnings.append("KEGG 通路名称表为空或不可用")
    except (OSError, ValueError, TypeError):
        warnings.append("KEGG 名称表无法读取")
    return warnings


def detect_matrices(text: str) -> list[dict[str, Any]]:
    """Deterministic matrix detection from plan objective / goal text."""
    hay = str(text or "")
    low = hay.casefold()
    matches: list[tuple[int, int, dict[str, Any], str]] = []
    for matrix in load_matrix_terms():
        for trigger in matrix.get("triggers") or []:
            trigger_low = trigger.casefold()
            if re.search(r"[\u4e00-\u9fff]", trigger):
                positions = [m.start() for m in re.finditer(re.escape(trigger), hay)]
            else:
                positions = [m.start() for m in re.finditer(
                    rf"(?<![\w]){re.escape(trigger_low)}(?![\w])", low
                )]
            if positions:
                matches.append((len(trigger), positions[0], matrix, trigger))

    # Resolve overlapping phrases before grouping by matrix. Short generic terms
    # such as 葡萄 must not classify compounds such as 葡萄糖 as a study matrix.
    matches.sort(key=lambda item: (-item[0], item[1]))
    accepted: list[tuple[int, int, dict[str, Any], str]] = []
    for candidate in matches:
        _, start, matrix, trigger = candidate
        end = start + len(trigger)
        if any(start < kept[1] + len(kept[3]) and kept[1] < end for kept in accepted):
            continue
        exclusions = matrix.get("exclude_triggers") or []
        excluded = False
        candidate_end = start + len(trigger)
        for term in exclusions:
            if re.search(r"[\u4e00-\u9fff]", term):
                excluded = any(
                    start < hit.start() + len(term) and hit.start() < candidate_end
                    for hit in re.finditer(re.escape(term), hay)
                )
            else:
                excluded = any(
                    start < hit.end() and hit.start() < candidate_end
                    for hit in re.finditer(rf"(?<![\w]){re.escape(term.casefold())}(?![\w])", low)
                )
            if excluded:
                break
        if excluded:
            continue
        accepted.append(candidate)

    found = []
    seen = set()
    for _, _, matrix, trigger in sorted(accepted, key=lambda item: item[1]):
        if matrix["id"] in seen:
            continue
        seen.add(matrix["id"])
        found.append({k: matrix.get(k) for k in ("id", "label", "query", "card_matrix")} | {"trigger": trigger})
    return found


def load_cards() -> list[dict[str, Any]]:
    cards = []
    for path in sorted((KNOWLEDGE_DIR / "cards").glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for card in data.get("cards") or []:
            if not card.get("refs"):
                continue
            cards.append({
                **card,
                "card_set": data.get("card_set") or path.stem,
                "matrix": data.get("matrix") or "*",
                "reviewed": bool(data.get("reviewed")),
                "file": f"knowledge/cards/{path.name}",
            })
    return cards


def match_cards(
    entities: list[dict[str, Any]],
    matrices: list[dict[str, Any]],
    *,
    has_pathways: bool,
    context_only: bool = False,
) -> list[dict[str, Any]]:
    """Return cards relevant to observed entities (or matrix context when no identity exists)."""
    study = {m.get("card_matrix") for m in matrices}
    hits = []
    for card in load_cards():
        if card["matrix"] != "*" and card["matrix"] not in study:
            continue
        applies = set(card.get("applies_to") or [])
        matched: list[str] = []
        if applies:
            # Method cards are not tied to one compound name. They attach to the result type they constrain.
            if "pathway" in applies and has_pathways:
                matched.extend([e["entity_id"] for e in entities if e.get("kind") == "pathway"] or ["pathway_results"])
            if "annotated_compound" in applies:
                matched.extend(e["entity_id"] for e in entities if e.get("kind") == "compound" and e["entity_id"] not in matched)
        else:
            card_kegg = set(card.get("kegg_ids") or [])
            for ent in entities:
                if ent.get("kind") != "compound":
                    continue
                names = [ent["name"], *(ent.get("synonyms") or [])]
                if (ent.get("kegg_id") and ent["kegg_id"] in card_kegg) or any(
                    name_matches(n, card.get("entities") or []) for n in names
                ):
                    matched.append(ent["entity_id"])
        if matched:
            hits.append({**card, "matched_entities": matched, "role": "entity"})
        elif context_only and card["matrix"] != "*":
            hits.append({**card, "matched_entities": [], "role": "matrix_context"})
    return hits


def kegg_membership(entities: list[dict[str, Any]], *, limit_per_entity: int = 6) -> list[dict[str, Any]]:
    """KEGG reference-map membership for annotated compounds (database knowledge, not enrichment)."""
    cpd_paths = kegg_compound_pathways()
    names = kegg_pathway_names()
    out = []
    for ent in entities:
        if ent.get("kind") != "compound" or not ent.get("kegg_id"):
            continue
        maps = [p for p in cpd_paths.get(ent["kegg_id"], []) if pathway_category(p) == "metabolism"]
        if not maps:
            continue
        out.append({
            "entity_id": ent["entity_id"],
            "kegg_id": ent["kegg_id"],
            "compound": ent["name"],
            "pathways": [{"pathway_id": p, "name": names.get(p, "")} for p in maps[:limit_per_entity]],
            "n_metabolic_maps": len(maps),
            "source": "knowledge/compound_pathway.tsv + kegg_pathway_names.tsv",
        })
    return out


def compound_vocabulary() -> dict[str, str]:
    """Normalized KEGG compound names → KEGG ID, for detecting names the model was not given."""
    vocab: dict[str, str] = {}
    for cid, names in kegg_compound_names().items():
        for n in names:
            norm = normalize_name(n)
            if len(norm) >= 5 and re.search(r"[a-z]", norm) and norm not in _GENERIC_WORDS:
                vocab.setdefault(norm, cid)
    for card in load_cards():
        if card.get("applies_to"):
            continue
        for term in card.get("entities") or []:
            norm = normalize_name(term)
            if len(norm) >= 2 and norm not in _GENERIC_WORDS:
                vocab.setdefault(norm, "card")
    return vocab


_GENERIC_WORDS = {
    "water", "oxygen", "light", "protein", "proteins", "sugar", "sugars", "starch", "lipid", "lipids",
    "peptide", "peptides", "nucleotide", "glycan", "carbon", "nitrogen", "phosphate", "amino acid",
    "amino acids", "fatty acid", "fatty acids", "metabolite", "metabolites", "polyphenols", "polyphenol",
    "free amino acids", "iron", "zinc", "copper", "lead", "sulfur", "hydrogen", "electron", "photon",
    "acid", "base", "salt", "ester", "alcohol", "ketone", "amine", "glycoside", "flavonoid", "flavonoids",
    "alkaloid", "alkaloids", "terpenoid", "terpenoids", "steroid", "steroids", "dna", "rna", "atp", "nad",
    "pathway", "enzyme", "glucan", "cellulose", "lignin", "chlorophyll", "biomass",
}


__all__ = [
    "compound_vocabulary",
    "detect_matrices",
    "kegg_membership",
    "load_cards",
    "knowledge_warnings",
    "match_cards",
    "name_matches",
    "normalize_name",
]
