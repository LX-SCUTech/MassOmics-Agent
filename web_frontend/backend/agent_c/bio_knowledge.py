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
        return list(json.loads(path.read_text(encoding="utf-8")).get("matrices") or [])
    except (OSError, ValueError):
        return []


def detect_matrices(text: str) -> list[dict[str, Any]]:
    """Deterministic matrix detection from plan objective / goal text."""
    hay = str(text or "")
    low = hay.casefold()
    found = []
    for m in load_matrix_terms():
        for trig in m.get("triggers") or []:
            if re.search(r"[\u4e00-\u9fff]", trig):
                hit = trig in hay
            else:
                hit = re.search(rf"(?<![a-z]){re.escape(trig.casefold())}(?![a-z])", low) is not None
            if hit:
                found.append({k: m.get(k) for k in ("id", "label", "query", "card_matrix")} | {"trigger": trig})
                break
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
    "match_cards",
    "name_matches",
    "normalize_name",
]
