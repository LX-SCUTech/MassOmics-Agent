"""Summaries of the observed ORA background. No new tests or cutoffs."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pandas as pd


def comparison_groups(statistics_path, frame, contrast):
    """Use the producer's ordered groups, never parse an arbitrary contrast ID."""
    if not contrast:
        return None
    if {"group1", "group2", "group2_mean_minus_group1_mean"} <= set(frame):
        pairs = frame[["group1", "group2"]].drop_duplicates()
        if len(pairs) != 1 or pairs.isna().any().any():
            return None
        groups = list(pairs.iloc[0])
    elif statistics_path.name == "differential_selection_statistics.csv":
        path = statistics_path.with_name("differential_selection_audit.json")
        if not path.is_file():
            return None
        report = json.loads(path.read_text(encoding="utf-8"))
        groups = report.get("group_order")
        if not isinstance(groups, list) or len(groups) != 2 or report.get("fc_definition") == "not_applicable":
            return None
        declared = (report.get("outputs") or {}).get("statistics")
        if (not declared or Path(declared).resolve() != statistics_path.resolve()
                or report.get("status") != "ok" or report.get("contrast_id") != contrast
                or report.get("effect_direction") != f"{groups[1]} minus {groups[0]}"
                or report.get("n_features_total") != len(frame)
                or report.get("fc_definition") not in {"log2_mean_ratio", "difference_of_transformed_means"}
                or "fc_definition" not in frame or not frame.fc_definition.eq(report["fc_definition"]).fillna(False).all()):
            return None
    else:
        return None
    if any(value is None for value in groups):
        return None
    first, second = (str(value).strip() for value in groups)
    return [first, second] if first and second and first.casefold() != second.casefold() else None


def direction_counts(mapped, id_column, audit):
    """One vote per complete structure. Only selected members enter the numerator."""
    if not audit.get("ordered_groups") or audit.get("selection_source") not in {
            "selected", "significant", "producer_view:joint_selected"}:
        return {}
    field = next((name for name in ("group2_mean_minus_group1_mean", "effect_size", "fc")
                  if name in mapped), None)
    if not field:
        return {}

    def numeric(name):
        values = pd.to_numeric(mapped[name], errors="coerce")
        valid = values.dropna().map(math.isfinite)
        if (mapped[name].notna() & values.isna()).any() or not valid.all():
            raise ValueError(f"{name} 含无效方向数值，无法核对通路 DA")
        return values

    effects = numeric(field)
    if field != "group2_mean_minus_group1_mean" and "fc_definition" in mapped:
        definition = mapped.fc_definition
        for other in ("fc", "log2fc", "log2FC"):
            if other == field or other not in mapped:
                continue
            same = definition.eq("log2_mean_ratio")
            if other == "fc":
                same |= definition.eq("difference_of_transformed_means")
            if not same.any():
                continue
            alternate = numeric(other)
            comparable = same & effects.notna() & alternate.notna()
            if any(not math.isclose(a, b, rel_tol=1e-12) for a, b in
                   zip(effects[comparable], alternate[comparable])):
                raise ValueError(f"{field} 和 {other} 在相同效应定义下数值冲突，无法核对通路 DA")
    result = {}
    for _, rows in mapped.assign(_effect=effects).groupby("InChIKey", sort=False):
        group = rows._effect
        if group.gt(0).any() and group.lt(0).any():
            state = "conflict"
        elif group.isna().any():
            state = "missing"
        elif group[rows.is_hit].gt(0).any():
            state = "up"
        elif group[rows.is_hit].lt(0).any():
            state = "down"
        else:
            state = "unchanged"
        identifier = rows[id_column].iloc[0]
        if identifier in result or rows[id_column].nunique() != 1:
            raise ValueError(f"{id_column} 与完整结构无法一一对应")
        result[identifier] = state
    return result


def reactome_scope(audit, resource):
    """Only matching full inputs, identities, contrast, species and release can be paired."""
    if not resource or audit.get("database_id_column") != "chebi_id":
        return None
    fields = ("statistics_sha256", "annotation_sha256", "contrast_id", "observed_universe",
              "query_compounds")
    if not all(audit.get(k) for k in fields) or not resource.get("species") or not resource.get("release"):
        return None
    values = [str(resource["species"]).strip().casefold(), str(resource["release"])]
    values.extend(audit[k] for k in fields)
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def impact_key(scope, pathway, members):
    # The same stable pathway ID can have different membership in the two resources.
    ids = sorted(str(v).removeprefix("CHEBI:") for v in members)
    return hashlib.sha256(json.dumps([scope, pathway, ids]).encode()).hexdigest()
