"""Scientific observations read once from the bound B outputs, never from A hints."""
import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from agent_c.b_handoff import bound_statistics
from agent_c.report_manuscript import sanitize_user_text
from agent_c.results_inventory import has_kind, result_role, table_delimiter


def rows(item):
    with open(item["path"], encoding="utf-8-sig", newline="") as handle:
        yield from csv.DictReader(handle, delimiter=table_delimiter(item["name"]))


def only(items, role):
    if len(items) != 1:
        raise ValueError(f"{role}: expected one published source, got {len(items)}")
    return items[0]


def check(value, message):
    if not value:
        raise ValueError(f"Evidence conflict: {message}")


def selection(files):
    full = only([i for i in files if has_kind(i, "statistics_full")], "statistics_full")
    selected = only([i for i in files if has_kind(i, "statistics_significant")], "selection")
    audits = [i for i in files if i.get("evidence_role") == "selection_audit"]
    if not audits:
        for item in files:
            if not item.get("evidence_role") and Path(item["path"]).suffix.lower() == ".json":
                data = json.loads(Path(item["path"]).read_text(encoding="utf-8-sig"))
                if isinstance(data, dict) and {"n_selected", "n_features_total", "n_features_tested"} <= data.keys():
                    audits.append(item)
    audit = only(audits, "selection audit")
    evidence = json.loads(Path(audit["path"]).read_text())
    records = list(rows(full))
    subset = list(rows(selected))
    # B checks the complete subset before publishing. C binds the reported counts
    # and the values actually used for directional summaries to the same source.
    chosen = [r["feature_id"] for r in subset]
    ids = {r["feature_id"] for r in records}
    check(all(key and key.strip() for key in ids), "blank feature ID")
    namespaces = {n for n in (full.get("namespace"), selected.get("namespace"),
                               evidence.get("feature_namespace")) if n}
    check(len(namespaces) <= 1, "selection namespace")
    check(len(records) == len(ids) == evidence["n_features_total"], "total features")
    check(len(chosen) == len(set(chosen)) == evidence["n_selected"] and set(chosen) <= ids,
          "selected feature IDs")
    check(evidence["n_features_tested"] + evidence["n_untestable"] == len(ids), "tested count")
    keys = ("test_method", "group_order", "group_mapping", "sample_groups", "effect_direction", "comparison_samples", "comparison_group_sizes", "n_features_total", "n_features_tested",
            "n_significant", "n_selected", "n_untestable", "use_fc_threshold", "fc_definition",
            "use_fdr", "fdr_method", "selection_rule", "transform_method",
            "vip_threshold", "vip_operator")
    result = {k: evidence[k] for k in keys if k in evidence}
    if evidence.get("contrast_id"):
        check(selected.get("contrast_id") in (None, evidence["contrast_id"]), "selection comparison")
        result["contrast_id"] = evidence["contrast_id"]
    if evidence.get("fc_definition") in {"log2_mean_ratio", "difference_of_transformed_means"}:
        field = next((k for k in ("effect_size", "fc", "log2fc") if k in full["columns"]), None)
        if field:
            effects = {r["feature_id"]: _number(r[field]) for r in records}
            if field in selected["columns"]:
                check(all(_number(row[field]) == effects[row["feature_id"]] for row in subset),
                      "selected feature effect differs from full table")
            result["direction_scopes"] = {}
            for source, keys_in_scope in ((full, ids), (selected, chosen)):
                signs = Counter("nonfinite" if x is None else "positive" if x > 0 else
                                "negative" if x < 0 else "zero" for x in (effects[k] for k in keys_in_scope))
                result["direction_scopes"][source["id"]] = {
                    label: signs[label] for label in ("negative", "positive", "zero", "nonfinite")}
    result["thresholds"] = _active_thresholds(evidence)
    return dict(result, sources=[full["id"], selected["id"], audit["id"]])


def _active_thresholds(stats):
    for key in ("use_fdr", "use_fc_threshold"):
        check(key not in stats or type(stats[key]) is bool, f"invalid {key}")
    values = stats.get("thresholds", {})
    check(isinstance(values, dict), "invalid statistical thresholds")
    active = {}
    keys = []
    if "use_fdr" in stats:
        keys.append("padj" if stats["use_fdr"] else "pvalue")
    if stats.get("use_fc_threshold"):
        keys.append("abs_log2fc")
    for key in keys:
        field = "log2fc_threshold" if key == "abs_log2fc" else key + "_threshold"
        value = values.get(key, stats.get(field))
        if value is not None:
            check(type(value) in (float, int) and math.isfinite(value)
                  and (value >= 0 if key == "abs_log2fc" else 0 < value <= 1)
                  and stats.get(field, value) == value, f"invalid or conflicting {key} threshold")
            active[key] = value
    return active


def _volcano_basis(call, files, selection_sources=()):
    bound = bound_statistics(call, files, selection_sources)
    if not bound:
        return None
    table, audit, stats, summary = bound
    columns = table.get("columns", [])
    flag = next((name for name in ("significant", "Significant") if name in columns), None)
    field = next((name for name in ("log2fc", "log2FC", "effect_size", "fc",
                                    "group2_mean_minus_group1_mean") if name in columns), None)
    if not field or stats.get("fc_definition") == "not_applicable":
        return None
    if summary.get("n_groups") not in (None, 2) or len(call.get("groups") or []) > 2:
        return None
    raw_method = stats.get("effect_size_method")
    fallback_definition = (
        raw_method
        if raw_method in {"log2_mean_ratio", "difference_of_transformed_means", "not_applicable"}
        else None
    )
    definition = stats.get("fc_definition") or fallback_definition
    contrast = call.get("contrast_id") or stats.get("contrast_id")
    n = hits = 0
    for n, row in enumerate(rows(table), 1):
        for key, expected in (("contrast_id", contrast), ("fc_definition", definition)):
            if key in row:
                check(row[key] and (not expected or row[key] == expected), f"{table['id']} {key}")
        contrast = contrast or row.get("contrast_id")
        definition = definition or row.get("fc_definition")
        if flag:
            value = str(row[flag]).strip().casefold()
            check(value in {"true", "false", "1", "0", "yes", "no", "y", "n"}, "invalid significance flag")
            hits += value in {"true", "1", "yes", "y"}
    for key in ("n_features", "n_features_total"):
        check(key not in summary or n == summary[key], f"{table['id']} {key}")
    if flag:
        check(summary.get("n_significant", hits) == hits, f"{table['id']} n_significant")
    if definition == "not_applicable":
        return None
    thresholds = _active_thresholds(stats)
    return dict(table=table["id"], owner=call["id"], contrast_id=contrast,
                sources=[table["id"]] + ([audit["id"]] if audit else []),
                flag=flag, n_features=n, n_significant=hits if flag else summary.get("n_significant"),
                n_selected=summary.get("n_selected"), selection_field=stats.get("selection_field"),
                vip_threshold=stats.get("vip_threshold"), vip_operator=stats.get("vip_operator"),
                effect_field=field, fc_definition=definition, effect_label=stats.get("effect_label"),
                use_fdr=stats.get("use_fdr"), use_fc_threshold=stats.get("use_fc_threshold"),
                probability=("padj" if stats["use_fdr"] else "pvalue") if "use_fdr" in stats else None,
                thresholds=thresholds)


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _validation(files):
    """Read B's final component. Never derive a p-value or count the plot's observed row."""
    names = ("method_audit", "component_metrics", "permutation_trials", "fold_validation")
    sources = {}
    for name in names:
        items = [f for f in files if f.get("evidence_role") == name]
        if items:
            sources[name] = only(items, name)

    def audit(name):
        if name not in sources:
            return {}
        return json.loads(Path(sources[name]["path"]).read_text(encoding="utf-8"))

    method = audit(names[0])
    n = method.get("permutations", {}).get("n")
    component = method.get("predictive_components_used")
    metrics = [row for row in rows(sources[names[1]]) if row["component"] == f"comp{component}"] if names[1] in sources else []
    final = only(metrics, "final PLS-DA component") if metrics else {}
    q, p = _number(final.get("Q2")), _number(final.get("pQ2"))
    permutations = list(rows(sources[names[2]])) if names[2] in sources else []
    folds = method.get("folds", {}).get("n_folds")
    status = "missing"
    if q is not None and folds and type(n) is int and len(permutations) == n:
        if n == 0 and p is None:
            status = "not_performed"
        elif (n > 0 and p is not None and 0 <= p <= 1
              and {r["permutation"] for r in permutations} == {str(i + 1) for i in range(n)}
              and all(_number(r["Q2_last_component"]) is not None for r in permutations)):
            status = "performed"
    result = {"fixed_matrix": {
        "status": status, "R2Y": _number(final.get("R2Y")), "Q2": q,
        "pQ2": p if status == "performed" else None, "component": component, "requested_permutations": n, "permutation_rows": len(permutations),
        "validation": "internal fixed-fold cross-validation", "folds": folds,
        "sources": {name: sources[name]["id"] for name in names[:3] if name in sources}}}
    if method.get("validation_scope") == "fold_preprocessing" or names[3] in sources:
        fold = audit(names[3])
        perm = fold.get("permutation", {})
        requested, valid = perm.get("requested"), perm.get("valid")
        q, p = _number(perm.get("observed_q2")), _number(perm.get("pQ2"))
        status = "missing"
        if q is not None and type(requested) is int and requested == valid:
            if requested == 0 and p is None:
                status = "not_performed"
            elif requested > 0 and perm.get("complete") is True and p is not None and 0 <= p <= 1:
                status = "performed"
        result["fold_preprocessing"] = {
            "folds": fold.get("cv_folds"), "component_selection": fold.get("component_selection"),
            "chosen_components": (fold.get("observed") or {}).get("chosen_h_by_fold"),
            "transform": (fold.get("preprocessing") or {}).get("transform_method"),
            "status": status, "Q2": q, "pQ2": p if status == "performed" else None,
            "requested_permutations": requested, "valid_permutations": valid,
            "protocol": perm.get("protocol"), "source": sources.get(names[3], {}).get("id")}
    return result


def score_model(facts, table):
    """A built-in score view must come from one recorded model invocation."""
    model = only([m for m in facts["models"] if m["scores"] == table["id"]], "model for score table")
    check(model.get("owner") == table.get("owner"), "Mismatched model invocations")
    return model


def _pca(files, membership, roles=None):
    from src.table_contracts import sample_name

    def tables(*columns):
        return [f for f in files if set(columns).issubset(f.get("columns", []))]

    score = only(tables("sample_id", "PC1"), "PCA scores")
    names = [row["sample_id"] for row in rows(score)]
    ids = [sample_name(name) for name in names]
    check(ids and all(ids) and len(set(ids)) == len(ids), "PCA sample IDs")
    mapping = {}
    if membership is not None:
        mapping = {name: membership.get(key) for name, key in zip(names, ids)}
        check(all(mapping.values()), "PCA sample groups missing or empty")
    model = dict(scores=score["id"], n_samples=len(ids), sample_groups=mapping,
                 groups=sorted(set(mapping.values())))
    if roles is not None:
        model["sample_roles"] = {name: roles.get(key) for name, key in zip(names, ids)}
    if sources := tables("feature_id", "PC1"):
        loadings = only(sources, "PCA loadings")
        features = [row["feature_id"] for row in rows(loadings)]
        check(features and all(features) and len(set(features)) == len(features), "PCA feature IDs")
        model.update(n_features_total=len(features), loadings=loadings["id"])
    if sources := tables("component", "explained_variance_ratio"):
        variance = only(sources, "PCA variance")
        ratios = {}
        for row in rows(variance):
            pc, value = row["component"], _number(row["explained_variance_ratio"])
            check(pc in score["columns"] and pc not in ratios and value is not None and 0 <= value <= 1,
                  "PCA explained variance")
            ratios[pc] = value
        check(ratios and sum(ratios.values()) <= 1 + 1e-8, "PCA cumulative variance")
        model.update(explained_variance_ratio=ratios, variance=variance["id"])
    return model


def _annotation_counts(item, files):
    """Count published candidate rows. A header alone cannot establish zero hits."""
    if item.get("columns", []).count("feature_id") != 1:
        raise ValueError("missing or ambiguous feature_id column")
    counts = Counter()
    for row in rows(item):
        key = (row.get("feature_id") or "").strip()
        if not key or None in row or None in row.values():
            raise ValueError("invalid candidate row or empty feature_id")
        namespace = (row.get("feature_namespace") or item.get("namespace") or "").strip()
        if item.get("namespace") and namespace != item["namespace"]:
            raise ValueError("candidate namespace differs from the published view")
        counts[namespace, key] += 1
    sources = [item["id"]]
    audits = [f for f in files if f.get("evidence_role") == "candidate_audit"
              and Path(f["path"]).parent == Path(item["path"]).parent]
    if audits:
        audit = only(audits, "candidate audit")
        evidence = json.loads(Path(audit["path"]).read_text(encoding="utf-8-sig"))
        total = evidence.get("n_candidate_rows") if isinstance(evidence, dict) else None
        if type(total) is not int or total != sum(counts.values()):
            raise ValueError("candidate row count disagrees with audit")
        sources.append(audit["id"])
    elif not counts:
        raise ValueError("empty candidate table without a published audit")
    return counts, sources


def _univariate(files, call):
    table = only([f for f in files if {"feature_id", "pvalue", "test_method"} <= set(f.get("columns", []))],
                 "univariate test")
    columns = set(table["columns"])
    paired = {"group1", "group2", "n1", "n2"}
    fields = columns & {"test_method", "fdr_method", "fc_definition", "group_n", "groups",
                        "contrast_id", "n", *paired}
    shared = {}
    count = 0
    for count, row in enumerate(rows(table), 1):
        for key in fields:
            value = row[key]
            check(value and value.strip() and shared.setdefault(key, value) == value,
                  f"inconsistent univariate {key}")
    check(count, "empty univariate table")
    record = dict(owner=call["id"], n_features_total=count, sources=[table["id"]])
    for key in ("test_method", "fdr_method", "fc_definition"):
        if key in shared:
            record[key] = shared[key]
    if paired & columns:
        check(paired <= columns and "group_n" not in columns, "two-group fields")
        pairs = [(shared["group1"], shared["n1"]), (shared["group2"], shared["n2"])]
        if "group2_mean_minus_group1_mean" in columns:
            record["effect_direction"] = f"{shared['group2']} - {shared['group1']}"
    else:
        check("group_n" in shared, "missing group counts")
        pairs = [part.rsplit(":", 1) for part in shared["group_n"].split(";")]
        check(all(len(pair) == 2 for pair in pairs), "invalid group counts")
        record["group_n"] = shared["group_n"]
    sizes = {group: int(size) for group, size in pairs}
    check(len(sizes) == len(pairs) and all(g.strip() and n > 0 for g, n in sizes.items()),
          "invalid or duplicate groups")
    if "groups" in shared:
        check(shared["groups"].split(";") == list(sizes), "group order")
    if "n" in shared:
        check(int(shared["n"]) == sum(sizes.values()), "sample count")
    if shared.get("contrast_id") and call.get("contrast_id"):
        check(shared["contrast_id"] == call["contrast_id"], "univariate contrast")
    if shared.get("contrast_id"):
        record["contrast_id"] = shared["contrast_id"]
    if call.get("contrast_definition"):
        record["contrast_definition"] = call["contrast_definition"]
    return dict(record, group_order=list(sizes), comparison_group_sizes=sizes)


def _supervised(files, call, membership):
    from src.table_contracts import sample_name

    score = only([f for f in files if {"sample", "t1", "to1"} <= set(f.get("columns", []))
                  or {"Sample", "Group", "comp1"} <= set(f.get("columns", []))], "model scores")
    data = list(rows(score))
    names = [r.get("sample") or r.get("Sample") for r in data]
    ids = [sample_name(n) for n in names]
    check(ids and all(ids) and len(ids) == len(set(ids)), "score samples")
    model = dict(owner=call["id"], method=call["tool"], contrast_id=call["contrast_id"],
                 n_samples=len(data), scores=score["id"])
    embedded = "Group" in score["columns"]
    if embedded:
        source = data
    else:
        # Only a declared membership table can supply missing groups. Never use another score plot.
        metadata = only([f for f in files if {"Sample", "Group"} <= set(f.get("columns", []))
                         and not {"PC1", "comp1", "t1"}.intersection(f["columns"])], "model metadata")
        source = list(rows(metadata))
        model["metadata"] = metadata["id"]
    mapping = call.get("group_mapping") or {}
    by_sample = {}
    for row in source:
        key = sample_name(row["Sample"])
        check(key and key not in by_sample, "duplicate or blank sample")
        by_sample[key] = row
    groups = {}
    for name, key in zip(names, ids):
        check(key in by_sample, "missing model sample")
        row = by_sample[key]
        group = row["Group"]
        check(group and group.strip(), "empty model group")
        original = row.get("OriginalGroup")
        if membership is not None:
            check(membership.get(key) and (original is None or membership[key] == original),
                  "original sample group")
            original = membership[key]
        if original is not None:
            check(mapping.get(original, original) == group, "model sample group")
        groups[name] = group
    declared = call["groups"]
    check(not declared or set(groups.values()) == set(declared), "model group membership")
    model.update(groups=declared or list(dict.fromkeys(groups.values())), sample_groups=groups)
    if mapping:
        model["group_mapping"] = mapping
        if call.get("original_contrast_id"):
            model.update(exploratory=True, original_contrast_id=call["original_contrast_id"],
                         limitation="Post hoc pooled model. Internal validation does not establish equivalence or external validity.")
    if "comp1" in score["columns"]:
        model["validation"] = _validation(files)
    return model


def _vip_heatmaps(files, call, model, facts):
    """Expose complete producer selections only when the corresponding input is unambiguous."""
    from src.table_contracts import table_sha256

    for kind, selection_name in (("vip_selected", "vip_only"), ("joint_selected", "joint")):
        choices = [item for item in files if has_kind(item, kind)]
        if not choices:
            continue
        try:
            selected = only(choices, kind)
            matrices = [f for f in files if has_kind(f, "statistics_input")]
            parents = selected.get("parent_view_ids")
            if parents:
                check(isinstance(parents, list), "invalid VIP parent references")
                matrices = [f for f in matrices if f.get("view_id") in parents]
            matrix = only(matrices, "VIP statistics_input")
            check(selected["id"] != matrix["id"] and
                  matrix["name"] != "heatmap_top_vip_matrix.csv", "VIP matrix scope")
            check(matrix.get("namespace") and matrix["namespace"] == selected.get("namespace"),
                  "VIP feature namespace")
            contrast = call.get("contrast_id")
            samples = list(model["sample_groups"])
            hashes = {}
            for item in (selected, matrix):
                check(item["owner"] == call["id"] and not item.get("view_conflicts"),
                      "VIP execution or conflicting views")
                check(not item.get("contrast_id") or item["contrast_id"] == contrast, "VIP contrast")
                check(not item.get("sample_ids") or set(samples) <= set(item["sample_ids"]), "VIP samples")
                cols = item.get("columns", [])
                check("feature_id" in cols and len(cols) == len(set(cols)), "VIP table header")
                digest = table_sha256(Path(item["path"]))
                check(not item.get("sha256") or item["sha256"] == digest, "VIP source changed")
                hashes[item["id"]] = digest
            check(set(samples) <= set(matrix["columns"]), "VIP input lacks comparison samples")
            vip = only([c for c in selected["columns"] if c.casefold() == "vip"], "VIP column")
            entries = list(rows(selected))
            check(all(not row.get("contrast_id") or row["contrast_id"] == contrast for row in entries),
                  "VIP selection contrast")
            ids = [row["feature_id"] for row in entries]
            check(all(i and i.strip() for i in ids) and len(ids) == len(set(ids)) and
                  all(_number(row[vip]) is not None for row in entries), "VIP selection IDs or values")
            check(selected.get("feature_count") in (None, len(ids)), "VIP selection count")
            if selected.get("sample_ids") and matrix.get("sample_ids"):
                check(set(selected["sample_ids"]) == set(matrix["sample_ids"]), "VIP sample scopes")
            check(not selected.get("sample_count") or not matrix.get("sample_count") or
                  selected["sample_count"] == matrix["sample_count"], "VIP sample counts")
            facts.setdefault("vip_heatmaps", []).append(dict(
                owner=call["id"], contrast_id=contrast, selection=selection_name,
                inputs=[selected["id"], matrix["id"]], namespace=matrix["namespace"],
                sample_ids=samples, sample_groups=model["sample_groups"], scores=model["scores"],
                n_selected=len(ids), source_sha256=hashes, intensity_scale=matrix.get("intensity_scale"),
                transform_history=matrix.get("transform_history"), annotation_scope="all_selected"))
        except ValueError as exc:
            facts.setdefault("figure_warnings", []).append(f"{call['id']} {selection_name} 热图不可用，{exc}")


def _pathways(files, call):
    metrics = call["metrics"]
    directory = call.get("output_dir")

    def published(raw):
        check(raw and (directory or Path(raw).is_absolute()), "missing enrichment target or zero-hit receipt")
        path = (Path(directory or ".") / raw).resolve()
        return only([f for f in files if Path(f["path"]) == path], "enrichment source")

    table = published(metrics.get("target_csv"))
    check(table.get("columns"), "enrichment result table")
    count = sum(1 for _ in rows(table))
    if "target_csv_rows" in metrics:
        check(count == metrics["target_csv_rows"], "enrichment row count")
    valid_zero = metrics.get("valid_zero_hits") is True
    check((count == 0) == valid_zero, "zero-hit receipt")
    record = dict(owner=call["id"], result_rows=count, valid_zero_hits=valid_zero, sources=[table["id"]])
    for name, field in (("pathway_da_scores.csv", "da_table"), ("pathway_mapping_audit.csv", "mapping_table")):
        companion = [item for item in files if item["name"] == name]
        if companion:
            item = only(companion, name)
            record[field] = item["id"]
            record["sources"].append(item["id"])
    inputs = [item for item in files if item["name"] == "pathway_input_audit.json"]
    if inputs:
        source = only(inputs, "pathway input audit")
        audit = json.loads(Path(source["path"]).read_text(encoding="utf-8"))
        scope = audit.get("tested_background") or {}
        record["coverage"] = {key: scope[key] for key in (
            "n_mapped_compounds", "n_query_compounds", "n_mapped_features", "n_unmapped_features")
            if key in scope}
        if "observed_universe" in scope and "query_compounds" in scope:
            background, query = set(scope["observed_universe"]), set(scope["query_compounds"])
            check(query <= background and len(background) == scope.get("n_mapped_compounds")
                  and len(query) == scope.get("n_query_compounds"), "mapped background and query counts")
            record["coverage_scope"] = "Query compounds are a subset of the mapped background compounds."
        record["sources"].append(source["id"])
    if count and "fdr" in table["columns"]:
        adjusted = [float(row["fdr"]) for row in rows(table) if row.get("fdr") not in ("", "NA", None)]
        if adjusted:
            check(all(0 <= value <= 1 for value in adjusted), "invalid pathway FDR")
            record.update(minimum_fdr=min(adjusted), tested_fdr_rows=len(adjusted))
    if record.get("mapping_table"):
        mapping = next(f for f in files if f["id"] == record["mapping_table"])
        coverage = [{k: v for k, v in r.items() if k in {"pathway_id", "hits_unique_identities",
                     "background_unique_identities", "hit_compounds", "query_hits", "background_compounds",
                     "minimum_raw_p"}} for r in rows(mapping)]
        record["descriptive_mapping"] = {"pathways": len(coverage), "preview": coverage[:20],
                                         "scope": "size-filtered coverage, not significant enrichment"}
    if valid_zero:
        evidence = only([value for key, value in metrics.items()
                         if key.endswith("_zero_evidence") and isinstance(value, dict)], "zero-hit evidence")
        source = published(evidence.get("audit") or evidence.get("pathways") or evidence.get("diagnostic"))
        check(source["id"] != table["id"] and (evidence.get("reason") or evidence.get("status") == "no_hit"),
              "invalid zero-hit evidence")
        if source["id"] not in record["sources"]:
            record["sources"].append(source["id"])
        record.update({k: evidence[k] for k in ("reason", "status", "database", "background_mapped",
                                               "query_in_background") if k in evidence})
    return record


def _pair_impacts(facts, catalog, topology):
    """Pair B-published tables by their shared input and pathway fingerprints."""
    contrasts = {call["id"]: call.get("contrast_id") for call in facts["calls"]}

    indexed = defaultdict(list)
    for item in topology:
        if item.get("sha256") and "impact_key" in item.get("columns", []):
            for row in rows(item):
                key = row.get("impact_key") or ""
                if (row.get("status") == row.get("impact_status") == "computed"
                        and row.get("role") == "pathway_topology"
                        and row.get("centrality_definition") and row.get("species") and row.get("release")
                        and len(key) == 64 and all(c in "0123456789abcdef" for c in key)):
                    indexed[key].append((item, row))
    if not indexed:
        return
    for record in facts["pathways"]:
        table = catalog[record["sources"][0]]
        mapping = catalog.get(record.get("mapping_table"))
        if (table["name"] != "pathway_analysis_reactome_result.csv" or record["valid_zero_hits"]
                or not mapping or "impact_key" not in mapping.get("columns", [])
                or not table.get("sha256") or not mapping.get("sha256")):
            continue
        keys = {}
        for row in rows(mapping):
            check(row["pathway_id"] not in keys, "duplicate Reactome mapping")
            keys[row["pathway_id"]] = row["impact_key"]
        paired = []
        for result in rows(table):
            matches = indexed.get(keys.get(result["ID"]), [])
            if len(matches) != 1:
                if matches:
                    facts.setdefault("validation_warnings", []).append(
                        f"{result['ID']} 有多份匹配的拓扑结果，未自动选取")
                continue
            item, top = matches[0]
            if contrasts.get(record["owner"]) and contrasts.get(item["owner"]):
                if contrasts[record["owner"]] != contrasts[item["owner"]]:
                    continue
            check(top["pathway_id"] == result["ID"], "Reactome pathway ID")
            impact, raw_p = _number(top["impact"]), _number(result["pvalue"])
            check(impact is not None and 0 <= impact <= 1 and raw_p is not None and 0 <= raw_p <= 1,
                  "Reactome impact / raw P")
            paired.append(dict(pathway_id=result["ID"], pathway_name=result.get("Description") or result["ID"],
                               impact=impact, pvalue=raw_p, centrality_definition=top["centrality_definition"],
                               species=top["species"], release=top["release"], topology_table=item["id"]))
        if paired:
            record["impact_rows"] = paired


def _preprocessing_facts(files, plan):
    """Use the published recipe audit and its own verified acquisition sidecar."""
    from src.tools.shared.acquisition import observed_order

    audits = []
    for item in files:
        if item["name"] == "method_audit.json":
            audit = json.loads(Path(item["path"]).read_text(encoding="utf-8"))
            if audit.get("tool") == "pre_statistics":
                audits.append((item, audit))
    if not audits:
        return {}
    source, audit = only(audits, "preprocessing audit")
    record = {"source": source["id"], **{key: audit[key] for key in (
        "recipe", "order_source", "batch_source", "qc_validation", "qc_correction",
        "qc_warning", "preprocessing_leakage") if audit.get(key) is not None}}
    directory = Path(source["path"]).parent
    detail = next((f for f in files if Path(f["path"]) ==
                   directory / "_provenance" / "processing_audit.json"), None)
    if detail:
        data = json.loads(Path(detail["path"]).read_text(encoding="utf-8"))
        check(data.get("recipe") == audit.get("recipe") and data.get("status") == "success",
              "published preprocessing recipe")
        params = data["effective_parameters"]
        first = data["steps"][0]["audit"]
        record.update(processing_source=detail["id"], methods=[s["method"] for s in data["steps"]],
                      settings={k: params[k] for k in ("presence_basis", "presence_scope", "min_presence",
                          "presence_filter", "background_ratio_filter", "blank_ratio_threshold",
                          "knn_neighbors", "scaling", "missing_value_policy") if k in params},
                      excluded_blank_count=len(first.get("excluded_blank_samples", [])),
                      filtering={k: first[k] for k in ("n_features_input", "n_features_output",
                          "imputed_cells", "background_filter_reason", "blank_only_count") if k in first})
    roles = plan.get("sample_roles") or {}
    groups = plan.get("sample_groups") or {}
    scope = [s for s in roles if roles[s] in ("sample", "qc")]
    sidecar = next((item for item in files if Path(item["path"]) ==
                    directory / "_provenance" / "acquisition_samples.csv"), None)
    if sidecar and scope:
        try:
            order = observed_order(directory, scope)
        except ValueError as exc:
            record["order_warning"] = str(exc)
            return record
        if order:
            ranges = {}
            for sample, pos in order.items():
                if roles[sample] == "sample" and groups.get(sample):
                    ranges.setdefault(groups[sample], []).append(pos)
            spans = sorted((min(v), max(v), key) for key, v in ranges.items())
            record["relative_acquisition"] = {
                "source": sidecar["id"], "qc_positions": sorted(order[s] for s in scope if roles[s] == "qc"),
                "biological_group_ranges": {key: [lo, hi] for lo, hi, key in spans},
                "group_order_confounding_risk": len(spans) > 1 and all(
                    left[1] < right[0] for left, right in zip(spans, spans[1:]))}
    return record


def _network_facts(files, output_type):
    """Count only bound network nodes. Reuse the same identity and conflict rules as figures."""
    from agent_c.identification_evidence import make_view

    enhanced = output_type == "enhanced_molecular_network_directory"
    names = {"enhanced_nodes.csv"} if enhanced else {"fbmn_nodes.csv", "network_nodes.csv"}
    if not any(f["name"] in names for f in files):
        return {}
    paths = {Path(f["path"]): f["id"] for f in files}
    if enhanced:
        frame, sources, _ = make_view("chemical_composition", list(paths), {"classification_level": "category"})
        result = dict(nodes=len(frame), categories=frame.chemical_class.value_counts().to_dict(),
                      classification_sources=frame.classification_source.value_counts().to_dict(),
                      scope="Network features only. Heuristics and propagation are tentative, not confirmed structures.")
    else:
        frame, sources, _ = make_view("identification_network", list(paths), {})
        nodes = frame.loc[frame.record_type == "node"]
        result = dict(nodes=len(nodes), edges=len(frame)-len(nodes))
        if "molecular_family" in nodes and nodes.molecular_family.notna().all():
            sizes = nodes.molecular_family.value_counts()
            result.update(families=len(sizes), singleton_families=int((sizes == 1).sum()))
    return dict(result, sources=[paths[path] for path in sources])


def build_facts(inventory, *, goal_text="", original_goal="", user_description="", prior_intent=()):
    plan = inventory["plan"]
    intent = [{"source": e["source"], "text": sanitize_user_text(e["text"])}
              for e in plan.get("user_figure_intent", [])]
    # Older plans also tagged the following data description as initial_prompt.
    # Keep the full history for figure requests, but only the first task is the objective.
    initial = next((e["text"] for e in intent if e["source"] == "initial_prompt" and e["text"].strip()), "")
    goal = sanitize_user_text(plan.get("goal") or "")
    original = initial.strip() or goal.strip() or sanitize_user_text(original_goal or "").strip()
    # A rewrite reuses the same plan. Replay only the entries added after that plan.
    if list(prior_intent[:len(intent)]) == intent:
        prior_intent = prior_intent[len(intent):]
    additions = [(row["source"], row["text"]) for row in prior_intent
                 if row["source"] in {"user_description", "supplement"}]
    additions.extend((("user_description", user_description), ("supplement", goal_text)))
    for source, raw in additions:
        text = sanitize_user_text(raw or "").strip()
        # A repeated instruction may reverse an intervening change.
        if text:
            intent.append({"source": source, "text": text})
    if not original:
        original = next((e["text"] for e in intent if e["source"] == "supplement"), "")
    facts = {"schema_version": 2, "objective": original, "plan_goal": goal,
             "incomplete_calls": [dict(row, reason=sanitize_user_text(str(row["reason"])))
                                  for row in inventory.get("incomplete", [])],
             "user_figure_intent": intent, "calls": [], "statistics": [], "annotations": [],
             "pathways": [], "models": [], "figures": []}
    catalog = {i["id"]: i for i in inventory["files"]}
    topology = []
    for call in inventory["calls"]:
        files = [catalog[ref] for ref in call["files"]]
        tool = call["tool"]
        owner = call["id"]
        facts["calls"].append({k: call[k] for k in (
            "id", "step", "tool", "method", "contrast_id", "groups",
            "selection", "backend_tool", "output_type") if k in call})
        if tool.startswith("pre_statistics_"):
            evidence = _preprocessing_facts(files, plan)
            if evidence:
                facts["calls"][-1]["preprocessing"] = evidence
        if call.get("output_type") in {"molecular_network_directory", "enhanced_molecular_network_directory"}:
            try:
                network = _network_facts(files, call["output_type"])
                if network:
                    facts["calls"][-1]["network"] = network
            except (ValueError, OSError) as exc:
                facts.setdefault("validation_warnings", []).append(f"{owner} 网络摘要不可用，{exc}")
        role = call.get("role") or result_role(tool)
        if role == "differential":
            facts["statistics"].append(dict(selection(files), owner=owner))
        elif role == "univariate":
            facts["statistics"].append(_univariate(files, call))
        elif role == "sample_scores":
            model = _pca(files, plan.get("sample_groups"), plan.get("sample_roles"))
            facts["calls"][-1]["groups"] = model["groups"]
            facts["models"].append(dict(model, owner=owner, method=tool, contrast_id=call["contrast_id"]))
        elif role == "supervised":
            model = _supervised(files, call, plan.get("sample_groups"))
            for scope, evidence in model.get("validation", {}).items():
                if evidence["status"] == "missing":
                    facts.setdefault("validation_warnings", []).append(
                        f"{owner} 的 {scope} 验证记录缺失或不一致，不能据此判断显著性")
            facts["models"].append(model)
            _vip_heatmaps(files, call, model, facts)
        elif any(item.get("evidence_role") == "fold_validation" for item in files):
            # Standalone fold validation has its own settings and may have no model contrast ID.
            evidence = _validation(files)["fold_preprocessing"]
            facts["calls"][-1]["fold_preprocessing"] = evidence
            if evidence["status"] == "missing":
                facts.setdefault("validation_warnings", []).append(
                    f"{owner} 的折内验证证据不完整，不能据此判断显著性")
        elif role == "enrichment_result_directory":
            facts["pathways"].append(_pathways(files, call))
        elif role == "pathway_topology_directory":
            topology.extend(item for item in files if item["name"] == "pathway_topology_result.csv")
        if role in {"differential", "supervised", "univariate"}:
            sources = facts["statistics"][-1]["sources"] if role == "differential" else ()
            basis = _volcano_basis(call, files, sources)
            if basis:
                facts.setdefault("volcano_evidence", {})[basis["table"]] = basis
        for item in files:
            if not has_kind(item, "annotation_candidates"):
                continue
            try:
                counts, sources = _annotation_counts(item, files)
            except (ValueError, csv.Error, OSError) as exc:
                facts.setdefault("validation_warnings", []).append(
                    f"{owner} 的候选注释数量无法核实，不可按零命中解读 ({item['id']}, {exc})")
                facts["annotations"].append(dict(owner=owner, status="unknown", sources=[item["id"]]))
                continue
            annotation = dict(owner=owner, candidate_rows=sum(counts.values()), matched_features=len(counts),
                              multiple_candidates=sum(n > 1 for n in counts.values()), sources=sources)
            spectra = [f for f in catalog.values() if has_kind(f, "ms2_paired")
                       and item["namespace"] and f["namespace"] == item["namespace"]]
            if len(spectra) == 1:
                ids = {r["feature_id"].strip() for r in rows(spectra[0])}
                annotation.update(ms2_features=len(ids), matched_ms2_features=len(ids.intersection(key for _, key in counts)))
                annotation["sources"].append(spectra[0]["id"])
            facts["annotations"].append(annotation)
    from agent_c.sample_relationships import relationships
    relationships(inventory, facts, catalog)
    _feature_coverage(facts, catalog)
    _pair_impacts(facts, catalog, topology)
    return facts


def _feature_coverage(facts, catalog):
    """Join verified inventories only within the same feature and comparison scope."""
    from src.annotation_contracts import structure_identities, structure_resolution
    from src.table_contracts import read_table

    for annotation in facts["annotations"]:
        item = catalog[annotation["sources"][0]]
        ns = item.get("namespace")
        if not ns or "candidate_rows" not in annotation:
            continue
        candidates = read_table(item["path"])
        identities = structure_identities(candidates)
        resolved = {fid for fid, keys in identities.groupby(candidates.feature_id)
                    if structure_resolution(keys)[0]}
        annotation["unique_structure_features"] = len(resolved)
        annotated = set(candidates.feature_id)
        related = [i for i in catalog.values() if i.get("namespace") == ns]
        for stats in facts["statistics"]:
            sources = [catalog[key] for key in stats.get("sources", []) if key in catalog]
            full = [i for i in sources if has_kind(i, "statistics_full") and i.get("namespace") == ns]
            chosen = [i for i in sources if has_kind(i, "statistics_significant") and i.get("namespace") == ns]
            if len(full) != 1 or len(chosen) != 1:
                continue
            contrast = chosen[0].get("contrast_id")
            if item.get("contrast_id") and item["contrast_id"] != contrast:
                continue
            if "contrast_id" in candidates and set(candidates.contrast_id.dropna()) - {contrast}:
                continue
            selected = {r["feature_id"] for r in rows(chosen[0])}
            analyzed = {r["feature_id"] for r in rows(full[0])}
            block = dict(contrast_id=contrast, statistics_owner=stats["owner"],
                         sources=[full[0]["id"], chosen[0]["id"], item["id"]],
                         analyzed=len(analyzed), selected=len(selected), annotated_selected=len(selected & annotated),
                         unique_structure_selected=len(selected & resolved))
            if selected:
                block["annotated_selected_fraction"] = block["annotated_selected"] / len(selected)
            for kind, field in (("ms1_full", "detected"), ("ms2_paired", "ms2")):
                matches = [i for i in related if has_kind(i, kind) and "feature_id" in i.get("columns", [])]
                if len(matches) == 1:
                    ids = {r["feature_id"] for r in rows(matches[0])}
                    block[field] = len(ids)
                    block[field + "_in_statistics"] = len(ids & analyzed)
                    block["sources"].append(matches[0]["id"])
            annotation.setdefault("comparisons", []).append(block)


def write_snapshot(out, facts):
    path = Path(out) / "report_facts.json"
    from agent_b.plan_facts import _atomic_json
    json.dumps(facts, allow_nan=False)
    _atomic_json(path, facts)
    return path
