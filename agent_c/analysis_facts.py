"""Scientific observations read once from the bound B outputs, never from A hints."""
import csv
import json
from collections import Counter
from pathlib import Path

from agent_c.report_manuscript import sanitize_user_text


def rows(item):
    with open(item["path"], encoding="utf-8-sig", newline="") as handle:
        yield from csv.DictReader(handle, delimiter="\t" if item["name"].endswith(".tsv") else ",")


def only(items, role):
    if len(items) != 1:
        raise ValueError(f"{role}: expected one published source, got {len(items)}")
    return items[0]


def check(value, message):
    if not value:
        raise ValueError(f"Evidence conflict: {message}")


def selection(files):
    full = only([i for i in files if i["kind"] == "statistics_full"], "statistics_full")
    selected = only([i for i in files if i["kind"] == "statistics_significant"], "selection")
    audit = only([i for i in files if i["name"].endswith("_audit.json")
                  and "n_selected" in json.loads(Path(i["path"]).read_text())], "selection audit")
    evidence = json.loads(Path(audit["path"]).read_text())
    records = list(rows(full))
    chosen = [r["feature_id"] for r in rows(selected)]
    ids = {r["feature_id"] for r in records}
    check(len(records) == len(ids) == evidence["n_features_total"], "total features")
    check(len(chosen) == len(set(chosen)) == evidence["n_selected"] and set(chosen) <= ids,
          "selected feature IDs")
    check(evidence["n_features_tested"] + evidence["n_untestable"] == len(ids), "tested count")
    if "selected" in full["columns"]:
        check({r["feature_id"] for r in records if r["selected"].lower() in ("true", "1")} == set(chosen),
              "selection flags")
    if "significant" in full["columns"]:
        check(sum(r["significant"].lower() in ("true", "1") for r in records) == evidence["n_significant"],
              "significance flags")
    if "fc_definition" in full["columns"]:
        check(all(r["fc_definition"] == evidence["fc_definition"] for r in records), "FC definition")
    keys = ("test_method", "comparison_samples", "comparison_group_sizes", "n_features_total", "n_features_tested",
            "n_significant", "n_selected", "n_untestable", "use_fc_threshold", "fc_definition",
            "use_fdr", "fdr_method", "selection_rule", "transform_method")
    result = {k: evidence[k] for k in keys if k in evidence}
    threshold = "padj" if evidence.get("use_fdr") else "pvalue"
    result["thresholds"] = {threshold: evidence["thresholds"][threshold]}
    if evidence.get("use_fc_threshold"):
        result["thresholds"]["abs_log2fc"] = evidence["thresholds"]["abs_log2fc"]
    return dict(result, sources=[full["id"], selected["id"], audit["id"]])


def build_facts(inventory):
    plan = inventory["plan"]
    intent = [{"source": e["source"], "text": sanitize_user_text(e["text"])}
              for e in plan.get("user_figure_intent", [])]
    initial = "\n".join(e["text"] for e in intent if e["source"] == "initial_prompt")
    facts = {"schema_version": 2, "objective": initial or sanitize_user_text(plan["goal"]),
             "user_figure_intent": intent, "calls": [], "statistics": [], "annotations": [],
             "pathways": [], "models": [], "figures": []}
    catalog = {i["id"]: i for i in inventory["files"]}
    for call in inventory["calls"]:
        files = [catalog[ref] for ref in call["files"]]
        tool = call["tool"]
        owner = call["id"]
        facts["calls"].append({k: call[k] for k in ("id", "step", "tool", "method", "contrast_id", "groups")})
        if tool == "statistics_differential_selection":
            facts["statistics"].append(dict(selection(files), owner=owner))
        if tool.startswith("statistics_univariate"):
            table = only([f for f in files if {"feature_id", "pvalue", "test_method"} <= set(f.get("columns", []))],
                         "univariate test")
            data = list(rows(table))
            if data:
                record = {k: data[0].get(k) for k in ("test_method", "group_n", "fdr_method", "fc_definition")}
                facts["statistics"].append(dict(record, owner=owner, n_features_total=len(data),
                                                sources=[table["id"]]))
        if tool.startswith("statistics_supervised_"):
            score = only([f for f in files if {"sample", "t1", "to1"} <= set(f.get("columns", []))
                          or {"Sample", "Group", "comp1"} <= set(f.get("columns", []))], "model scores")
            data = list(rows(score))
            check(data and len(data) == len({r.get("sample") or r.get("Sample") for r in data}), "score samples")
            model = dict(owner=owner, groups=call["groups"], method=tool, contrast_id=call["contrast_id"],
                         n_samples=len(data), scores=score["id"])
            for f in files:
                if {"Sample", "Group"} <= set(f.get("columns", [])):
                    mapping = {r["Sample"]: r["Group"] for r in rows(f)}
                    if all((r.get("sample") or r.get("Sample")) in mapping for r in data):
                        observed = {mapping[r.get("sample") or r.get("Sample")] for r in data}
                        if observed == set(call["groups"]):
                            model["metadata"] = f["id"]
                            break
            check("metadata" in model or not call["groups"], "model group membership")
            facts["models"].append(model)
        for item in files:
            if item["kind"] != "annotation_candidates":
                continue
            counts = Counter(r["feature_id"] for r in rows(item))
            check(not counts.get(""), "empty feature ID")
            annotation = dict(owner=owner, candidate_rows=sum(counts.values()), matched_features=len(counts),
                              multiple_candidates=sum(n > 1 for n in counts.values()), sources=[item["id"]])
            spectra = [f for f in catalog.values() if f["kind"] == "ms2_paired"
                       and f["namespace"] == item["namespace"]]
            if len(spectra) == 1:
                ids = {r["feature_id"] for r in rows(spectra[0])}
                annotation.update(ms2_features=len(ids), matched_ms2_features=len(ids.intersection(counts)))
                annotation["sources"].append(spectra[0]["id"])
            facts["annotations"].append(annotation)
        if tool.startswith("pathway_enrichment"):
            metrics = call["metrics"]
            evidence = metrics.get("ora_zero_evidence") or {}
            target = [f for f in files if f["path"] == metrics.get("target_csv")]
            if not target:
                target = [f for f in files if {"Description", "p.adjust"} <= set(f.get("columns", []))]
            if target or metrics.get("valid_zero_hits"):
                table = only(target, "enrichment")
                count = sum(1 for _ in rows(table))
                valid_zero = metrics.get("valid_zero_hits") is True
                check((count == 0) == valid_zero, "zero-hit receipt")
                if valid_zero and tool.endswith("_ora"):
                    check(evidence.get("reason") and evidence.get("audit") in {f["path"] for f in files},
                          "ORA zero evidence")
                    if evidence["reason"] == "query_equals_background":
                        check(evidence.get("background_mapped") is not None and
                              evidence["background_mapped"] == evidence.get("query_in_background"), "ORA counts")
                facts["pathways"].append(dict(owner=owner, n_hits=count, valid_zero_hits=valid_zero,
                    sources=[table["id"]], **{k: evidence[k] for k in
                    ("reason", "database", "background_mapped", "query_in_background") if k in evidence}))
    return facts


def write_snapshot(out, facts):
    path = Path(out) / "report_facts.json"
    path.write_text(json.dumps(facts, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return path
