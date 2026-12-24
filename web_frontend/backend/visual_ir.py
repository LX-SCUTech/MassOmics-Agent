"""只保留图片实际记录所需的参考来源。"""
from __future__ import annotations

from typing import Any


def evidence_refs(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from agent_c.plotting.literature_plot_knowledge import evidence_origin

    refs = []
    for card in cards:
        ref = evidence_origin(card)
        for key in ("evidence_id", "skill_id", "doi", "claim_type", "field_hints"):
            if card.get(key):
                ref[key] = card[key]
        if card.get("quote"):
            ref["quote"] = card["quote"][:300]
        if ref:
            refs.append(ref)
    return refs
