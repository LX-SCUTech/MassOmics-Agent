"""Pure, read-only projections of biological evidence for Agent C LLM calls.

Never mutates input objects or on-disk audit files (bio_evidence.json / report_facts.json).
Never chooses a "best" structure for conflicting or multi-candidate features.
Preserves all R/C/K/L/E references so citations never dangle.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any

SMALL_CANDIDATE_LIMIT = 20
SMALL_CONFLICT_LIMIT = 20
SMALL_PACK_CHARS = 25_000
_RAW_JSON_TAIL_RE = re.compile(r"原始证据\s*\{.*$", re.S)


class _HandleIndex:
    """Deduplicate repeated long strings (source paths, feature namespaces) into short handles."""

    def __init__(self, prefix: str) -> None:
        self._prefix = prefix
        self._map: dict[str, str] = {}

    def add(self, value: Any) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        handle = self._map.get(raw)
        if handle is None:
            handle = f"{self._prefix}{len(self._map) + 1}"
            self._map[raw] = handle
        return handle

    def export(self) -> dict[str, str]:
        return {handle: raw for raw, handle in self._map.items()}


def _round_num(value: Any, digits: int = 4) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return None
        if value == 0:
            return 0
        if abs(value) < 1e-3 or abs(value) >= 1e6:
            return float(f"{value:.3e}")
        return round(float(value), digits)
    return value


def _compact_source_status(status: Any, src_idx: _HandleIndex) -> dict[str, Any]:
    if not isinstance(status, dict):
        return {}
    out: dict[str, Any] = {}
    for k in ("status", "scale", "reason"):
        if status.get(k):
            out[k] = status[k]
    src = str(status.get("source") or "").strip()
    if src:
        parts = [p.strip() for p in src.split(",") if p.strip()]
        out["src"] = [src_idx.add(p) for p in parts] if len(parts) > 1 else src_idx.add(parts[0])
    return out


def _compact_pathway(p: dict[str, Any], src_idx: _HandleIndex) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k in ("pathway_id", "name", "category", "method", "contrast_id", "ratio", "result_ref",
              "program_significant", "degenerate"):
        if k in p and p[k] not in (None, "", []):
            out[k] = p[k]
    for k in ("pvalue", "padj", "hit_count"):
        if p.get(k) is not None:
            out[k] = _round_num(p[k])
    if p.get("source"):
        out["src"] = src_idx.add(p["source"])
    return out


def _collect_referenced_r_ids(pack: dict[str, Any]) -> set[str]:
    refs: set[str] = set()
    for ent in pack.get("entities") or []:
        if isinstance(ent, dict):
            for r in ent.get("result_refs") or []:
                if isinstance(r, str) and r.startswith("R"):
                    refs.add(r)
    for feat in pack.get("features") or []:
        if isinstance(feat, dict):
            r = feat.get("result_ref")
            if isinstance(r, str) and r.startswith("R"):
                refs.add(r)
    for p in pack.get("pathways") or []:
        if isinstance(p, dict) and isinstance(p.get("result_ref"), str) and p["result_ref"].startswith("R"):
            refs.add(p["result_ref"])
    for g in pack.get("pathway_graphs") or []:
        if isinstance(g, dict) and isinstance(g.get("result_ref"), str) and g["result_ref"].startswith("R"):
            refs.add(g["result_ref"])
    for section in ("cards", "kegg", "literature"):
        for item in pack.get(section) or []:
            if not isinstance(item, dict):
                continue
            for r in item.get("result_refs") or []:
                if isinstance(r, str) and r.startswith("R"):
                    refs.add(r)
    return refs


def _summarize_annotation_evidence(
    candidates: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
    src_idx: _HandleIndex,
    ns_idx: _HandleIndex,
) -> dict[str, Any]:
    """Summarize raw candidates and conflicts per feature without choosing any winner."""
    by_feat: dict[tuple[str, str], dict[str, Any]] = {}
    for cand in candidates:
        if not isinstance(cand, dict):
            continue
        ev = cand.get("evidence") if isinstance(cand.get("evidence"), dict) else {}
        fid = str(ev.get("feature_id") or cand.get("feature_id") or "").strip()
        ns = str(cand.get("feature_namespace") or ev.get("feature_namespace") or "").strip()
        if not fid:
            continue
        slot = by_feat.setdefault((ns, fid), {
            "id": fid,
            "n": 0,
            "k": set(),
            "t": set(),
            "names": [],
            "src": set(),
            "c": 0,
            "st": set(),
        })
        if ns:
            slot["ns"] = ns_idx.add(ns)
        slot["n"] += 1
        tool = str(ev.get("tool") or "").strip()
        if tool:
            slot["t"].add(tool)
        ik = str(ev.get("inchikey") or "").strip()
        if ik:
            slot["k"].add(ik)
        name = str(ev.get("compound_name") or "").strip()
        if name and name not in slot["names"] and len(slot["names"]) < 3:
            slot["names"].append(name)
        src = cand.get("source")
        if src:
            slot["src"].add(src_idx.add(src))
        st = str(ev.get("consensus_status") or ev.get("status") or "").strip()
        if st:
            slot["st"].add(st)

    extra_conflicts: list[dict[str, Any]] = []
    reason_counts: dict[str, int] = {}
    for conf in conflicts:
        if not isinstance(conf, dict):
            continue
        ev = conf.get("evidence") if isinstance(conf.get("evidence"), dict) else {}
        fid = str(conf.get("feature_id") or ev.get("feature_id") or "").strip()
        ns = str(conf.get("feature_namespace") or ev.get("feature_namespace") or "").strip()
        reason = str(conf.get("reason") or ev.get("conflict_reason") or ev.get("reason") or "").strip()
        if reason:
            short_reason = reason[:80]
            reason_counts[short_reason] = reason_counts.get(short_reason, 0) + 1
        if not fid:
            continue
        key = (ns, fid)
        if key in by_feat:
            by_feat[key]["c"] += 1
        else:
            extra_conflicts.append({
                "id": fid,
                **({"ns": ns_idx.add(ns)} if ns else {}),
                "c": 1,
                **({"reason": reason[:80]} if reason else {}),
            })

    rows = []
    for slot in by_feat.values():
        row: dict[str, Any] = {
            "id": slot["id"],
            "n": slot["n"],
            "k": len(slot["k"]),
        }
        if slot.get("ns"):
            row["ns"] = slot["ns"]
        if slot["c"]:
            row["c"] = slot["c"]
        if slot["t"]:
            row["t"] = sorted(slot["t"])
        if slot["st"]:
            row["st"] = sorted(slot["st"])
        if slot["names"]:
            row["names"] = slot["names"]
        if slot["src"]:
            src_list = sorted(slot["src"])
            row["src"] = src_list[0] if len(src_list) == 1 else src_list
        rows.append(row)

    summary: dict[str, Any] = {
        "note": "Non-binding per-feature annotation summary (no winner chosen for conflicting/multi-candidate features). Keys: id=feature_id, n=candidates, k=distinct_inchikeys, c=conflicts, t=tools, st=consensus_status, names=sample_names_nonbinding, ns=namespace_ref, src=source_ref.",
        "total_candidates": len(candidates),
        "total_conflicts": len(conflicts),
        "features_summarized": len(rows),
        "features_with_conflicts": sum(1 for r in rows if r.get("c")),
        "rows": rows,
    }
    if reason_counts:
        summary["conflict_reasons"] = reason_counts
    if extra_conflicts:
        summary["unmatched_conflicts"] = extra_conflicts
    return summary


def _compact_fact_row(row: dict[str, Any], src_idx: _HandleIndex, *, strip_raw_json: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {"id": row["id"]}
    kind = row.get("kind")
    if kind:
        out["kind"] = kind
    text = str(row.get("text") or "")
    if strip_raw_json and kind == "annotation_candidate":
        text = _RAW_JSON_TAIL_RE.sub("", text).strip()
    out["text"] = text
    if row.get("contrast_id"):
        out["contrast_id"] = row["contrast_id"]
    if row.get("source"):
        out["src"] = src_idx.add(row["source"])
    return out


def _compact_feature(feat: dict[str, Any], src_idx: _HandleIndex) -> dict[str, Any]:
    ann = feat.get("annotation") if isinstance(feat.get("annotation"), dict) else {}
    ann_summary: dict[str, Any] = {
        "status": ann.get("status", ""),
    }
    for k in ("name", "kegg_id", "formula", "inchikey"):
        if ann.get(k):
            ann_summary[k] = ann[k]
    if ann.get("score") is not None:
        ann_summary["score"] = _round_num(ann["score"], 3)
    cands = ann.get("candidates") or []
    confs = ann.get("conflicts") or []
    if cands:
        ann_summary["n_candidates"] = len(cands)
    if confs:
        ann_summary["n_conflicts"] = len(confs)
    out: dict[str, Any] = {
        "id": feat.get("feature_id"),
        "ref": feat.get("result_ref"),
        "ann": ann_summary, "selected": feat.get("selected"),
    }
    for k in ("mz", "rt", "vip", "log2fc", "pvalue", "padj"):
        if feat.get(k) is not None:
            out[k] = _round_num(feat[k], 4 if k in {"mz", "rt"} else 3)
    if feat.get("direction"):
        out["direction"] = feat["direction"]
    if feat.get("contrast_id"):
        out["cid"] = feat["contrast_id"]
    if feat.get("group_means"):
        out["gmeans"] = {g: _round_num(v, 3) for g, v in feat["group_means"].items()}
        if feat.get("group_n"):
            out["gn"] = dict(feat["group_n"])
        if feat.get("group_scale"):
            out["gscale"] = feat["group_scale"]
        if feat.get("group_means_source"):
            out["gsrc"] = src_idx.add(feat["group_means_source"])
    if feat.get("kegg_pathways"):
        out["kegg"] = list(feat["kegg_pathways"])[:8]
    if feat.get("source"):
        out["src"] = src_idx.add(feat["source"])
    return out


def _is_small_pack(pack: dict[str, Any]) -> bool:
    cands = pack.get("annotation_candidates") or []
    confs = pack.get("annotation_conflicts") or []
    if len(cands) > SMALL_CANDIDATE_LIMIT or len(confs) > SMALL_CONFLICT_LIMIT:
        return False
    try:
        size = len(json.dumps(pack, ensure_ascii=False))
    except (TypeError, ValueError):
        return False
    return size <= SMALL_PACK_CHARS


def _compact_pathway_graph(g: dict[str, Any], src_idx: _HandleIndex) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k in ("role", "pathway_id", "method", "status", "impact_status", "species", "release",
              "contrast_id", "result_ref", "reason", "direction_semantics", "projection",
              "impact_definition", "centrality_definition", "flux_inference", "pvalue_computed"):
        if k in g and g[k] not in (None, ""):
            out[k] = g[k]
    for k in ("impact", "mapping_coverage"):
        if g.get(k) is not None:
            out[k] = _round_num(g[k], 4)
    if g.get("source"):
        out["src"] = src_idx.add(g["source"])
    if g.get("audit_source"):
        out["audit_src"] = src_idx.add(g["audit_source"])
    return out


def _compact_outcome(o: dict[str, Any], src_idx: _HandleIndex) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k in ("method", "status", "reason", "contrast_id"):
        if o.get(k):
            out[k] = o[k]
    if o.get("source"):
        out["src"] = src_idx.add(o["source"])
    if o.get("summary_source"):
        out["summary_src"] = src_idx.add(o["summary_source"])
    return out


def project_biological_interpretation(interp: dict[str, Any] | None) -> dict[str, Any] | None:
    """Drop duplicated long markdown/path fields while preserving provenance and degradation state."""
    if not isinstance(interp, dict):
        return interp
    keep = ("source", "fallback_reason", "error", "summary", "findings", "validation_warnings")
    return {k: interp[k] for k in keep if k in interp and interp[k] not in (None, "")}


def project_biological_evidence(pack: dict[str, Any] | None, *, mode: str) -> dict[str, Any] | None:
    """Return a pure projected copy of biological_evidence tailored to the caller's role."""
    if mode not in {"figure", "interpretation", "writing"}:
        raise ValueError(f"Unsupported biological evidence projection mode: {mode}")
    if not isinstance(pack, dict):
        return pack

    src_idx = _HandleIndex("S")
    ns_idx = _HandleIndex("N")
    matrices = [m.get("label") if isinstance(m, dict) else m for m in pack.get("matrices") or []]
    cands = pack.get("annotation_candidates") or []
    confs = pack.get("annotation_conflicts") or []
    feats = pack.get("features") or []
    entities = pack.get("entities") or []
    pathways = pack.get("pathways") or []
    result_facts = pack.get("result_facts") or []
    cards = pack.get("cards") or []
    kegg = pack.get("kegg") or []
    literature = pack.get("literature") or []

    if mode == "figure":
        out: dict[str, Any] = {
            "identity_status": pack.get("identity_status"),
            "identity_gap": pack.get("identity_gap"),
            "grouping_conflict": pack.get("grouping_conflict"),
            "comparison": pack.get("comparison"),
            "feature_scope": pack.get("feature_scope", {}), "statistics_status": _compact_source_status(pack.get("statistics_status"), src_idx),
            "grouping_status": _compact_source_status(pack.get("grouping_status"), src_idx),
            "pathway_comparisons": pack.get("pathway_comparisons") or [],
            "enrichment_outcomes": [_compact_outcome(o, src_idx) for o in pack.get("enrichment_outcomes") or [] if isinstance(o, dict)],
            "pathways_total": pack.get("pathways_total", len(pathways)),
            "pathways": [_compact_pathway(p, src_idx) for p in pathways if isinstance(p, dict)],
            "matrices": matrices,
            "counts": {
                "features": len(feats),
                "entities": len(entities),
                "annotation_candidates": len(cands),
                "annotation_conflicts": len(confs),
                "cards": len(cards),
                "literature": len(literature),
                "result_facts": len(result_facts),
            },
            "warnings": list(pack.get("warnings") or []),
        }
        if pack.get("design"):
            out["design"] = [
                {k: row[k] for k in ("text", "contrast_id") if k in row}
                for row in (pack.get("design") or []) if isinstance(row, dict)
            ]
        sources = src_idx.export()
        if sources:
            out["source_index"] = sources
        return out

    small = mode == "interpretation" and _is_small_pack(pack)
    referenced_r = _collect_referenced_r_ids(pack)

    projected_facts: list[dict[str, Any]] = []
    compact_feature_map: dict[str, dict[str, Any]] = {}
    if mode == "writing":
        for f in feats:
            if isinstance(f, dict) and f.get("result_ref"):
                compact_feature_map[str(f["result_ref"])] = _compact_feature(f, src_idx)

    for row in result_facts:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        rid = str(row["id"])
        kind = str(row.get("kind") or "")
        if kind == "annotation_candidate" and not small:
            if rid in referenced_r:
                projected_facts.append(_compact_fact_row(row, src_idx, strip_raw_json=True))
            continue
        if mode == "writing" and kind == "feature" and rid in compact_feature_map:
            cf = compact_feature_map[rid]
            ann = cf.get("ann") or {}
            label = ann.get("name") or ann.get("kegg_id") or ann.get("status") or ""
            projected_facts.append({
                "id": rid,
                "kind": "feature",
                "feature_id": cf.get("id"),
                "label": label,
            })
            continue
        projected_facts.append(_compact_fact_row(row, src_idx, strip_raw_json=not small))

    out = {
        "identity_status": pack.get("identity_status"),
        "identity_gap": pack.get("identity_gap"),
        "grouping_conflict": pack.get("grouping_conflict"),
        "comparison": pack.get("comparison"),
        "figure_facts": pack.get("figure_facts") or [],
        "matrices": matrices,
        "result_facts": projected_facts,
        "pathway_graphs": list(pack.get("pathway_graphs") or []),
        "feature_scope": pack.get("feature_scope", {}), "statistics_status": _compact_source_status(pack.get("statistics_status"), src_idx),
        "grouping_status": _compact_source_status(pack.get("grouping_status"), src_idx),
        "pathway_comparisons": pack.get("pathway_comparisons") or [],
        "enrichment_outcomes": [_compact_outcome(o, src_idx) for o in pack.get("enrichment_outcomes") or [] if isinstance(o, dict)],
        "entities": [
            {"id": e["entity_id"], "kind": e["kind"], "name": e["name"], "status": e.get("status"),
             "result_refs": e.get("result_refs")}
            for e in entities if isinstance(e, dict)
        ],
        "cards": [
            {"id": c["id"], "statement": c["statement"], "matched_entities": c["matched_entities"],
             "role": c["role"], "refs": [f"{r.get('journal')} {r.get('year')}" for r in c.get("refs") or []]}
            for c in cards if isinstance(c, dict)
        ],
        "kegg": [
            {"id": k["id"], "entity": k["entity_id"], "compound": k["compound"],
             "pathways": [p["name"] or p["pathway_id"] for p in k.get("pathways") or []]}
            for k in kegg if isinstance(k, dict)
        ],
        "literature": [
            {"id": lit["id"], "title": lit["title"], "year": lit["year"], "journal": lit["journal"],
             "snippet": lit["snippet"], "matched_entities": lit["matched_entities"], "role": lit["role"],
             "evidence_type": lit.get("evidence_type"), "relation": lit.get("relation")}
            for lit in literature if isinstance(lit, dict)
        ],
    }

    if small:
        out["annotation_candidates"] = list(cands)
        out["annotation_conflicts"] = list(confs)
    else:
        out["annotation_summary"] = _summarize_annotation_evidence(cands, confs, src_idx, ns_idx)
        out["annotation_candidates_total"] = len(cands)
        out["annotation_conflicts_total"] = len(confs)

    if mode == "writing":
        out["features"] = list(compact_feature_map.values()) if len(compact_feature_map) == len(feats) else [
            _compact_feature(f, src_idx) for f in feats if isinstance(f, dict)
        ]
        out["pathways"] = [_compact_pathway(p, src_idx) for p in pathways if isinstance(p, dict)]
        out["pathways_total"] = pack.get("pathways_total", len(pathways))
        if pack.get("warnings"):
            out["warnings"] = list(pack["warnings"])

    sources = src_idx.export()
    if sources:
        out["source_index"] = sources
    namespaces = ns_idx.export()
    if namespaces:
        out["namespace_index"] = namespaces
    return out


__all__ = [
    "project_biological_evidence",
    "project_biological_interpretation",
]

