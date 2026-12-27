"""Comparison-scoped sample and annotation evidence for differential heatmaps."""
from collections import Counter, defaultdict

from src.table_contracts import sample_name


def sample_design(stats, selected, facts, plan):
    samples = stats["comparison_samples"]
    if not samples or len(set(samples)) != len(samples):
        raise ValueError("Expected unique comparison samples")
    sources = [stats, *facts.get("models", [])]
    groups, roles = {}, {}
    contrast = selected.get("contrast_id")
    for sample in samples:
        key = sample_name(sample)
        known_roles = {s["sample_roles"][sample] for s in sources if (s.get("sample_roles") or {}).get(sample)}
        if (plan.get("sample_roles") or {}).get(key):
            known_roles.add(plan["sample_roles"][key])
        if known_roles and known_roles != {"sample"}:
            raise ValueError(f"Conflicting or non-sample role for {sample}")
        if known_roles:
            roles[sample] = "sample"
        known = {s["sample_groups"][sample] for s in sources if (s.get("sample_groups") or {}).get(sample)
                 and (s is stats or (contrast and s.get("contrast_id") == contrast))}
        if not known and (plan.get("sample_groups") or {}).get(key):
            known.add(plan["sample_groups"][key])
        if len(known) > 1:
            raise ValueError(f"Conflicting groups for {sample}")
        if known:
            groups[sample] = known.pop()
    if (roles and len(roles) != len(samples)) or (groups and len(groups) != len(samples)):
        raise ValueError("Incomplete sample roles or groups")
    if stats.get("comparison_group_sizes") and Counter(groups.values()) != stats["comparison_group_sizes"]:
        raise ValueError("Sample groups disagree with comparison group sizes")
    return dict(sample_ids=list(samples), sample_groups=groups, sample_roles=roles)


def annotation_index(facts, selected):
    """Only a counted, matching candidate collection establishes absence of hits."""
    pack = facts.get("biological_evidence") or {}
    candidates = pack.get("annotation_candidates", [])
    expected = {r["owner"]: r["candidate_rows"] for r in facts.get("annotations", [])
                if "candidate_rows" in r}
    totals = Counter(r.get("owner") for r in candidates)
    statuses = defaultdict(set)
    verified = False
    for field in ("annotation_candidates", "annotation_conflicts"):
        for record in pack.get(field, []):
            evidence = record.get("evidence", record)
            spaces = {r["feature_namespace"] for r in (record, evidence) if r.get("feature_namespace")}
            contrasts = {r["contrast_id"] for r in (record, evidence) if r.get("contrast_id")}
            if spaces != {selected["namespace"]} or (contrasts and contrasts != {selected.get("contrast_id")}):
                continue
            fid = evidence["feature_id"]
            if not fid:
                raise ValueError("Missing annotation feature ID")
            if field == "annotation_conflicts" or record.get("conflicts"):
                statuses[fid].add("conflict")
            else:
                status = "confirmed" if evidence.get("identity_status") == "confirmed" else "candidate"
                statuses[fid].add(status)
            owner = record.get("owner")
            if field == "annotation_candidates" and totals[owner] == expected.get(owner):
                verified = True
    index = {fid: next(iter(values)) if len(values) == 1 else "conflict" for fid, values in statuses.items()}
    return index, "none" if verified else "unverified"


def coverage(ids, annotations):
    index, missing = annotations
    counts = Counter(index.get(fid, missing) for fid in ids)
    return {key: counts[key] for key in ("confirmed", "candidate", "conflict", "none", "unverified")}
