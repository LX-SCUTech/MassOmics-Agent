"""Link every figure to the published inputs and shared facts of this run."""
from pathlib import Path

from src.active_artifacts import allowed_run_roots, encode_run_source_path, resolve_run_source_path
from src.table_contracts import table_sha256


def _fact_inputs(record):
    refs = set(record.get("sources", []))
    refs.update(record[k] for k in ("scores", "loadings", "variance", "metadata") if record.get(k))
    for evidence in record.get("validation", {}).values():
        refs.update(evidence.get("sources", {}).values())
        if evidence.get("source"):
            refs.add(evidence["source"])
    return refs


def bind_report_figures(figures, inventory, facts):
    """Use only the B handoff. Figure-specific transforms stay on each original panel."""
    root = Path(inventory["results_dir"])
    allowed_roots = allowed_run_roots(root, inventory.get("plan"))
    catalog = {item["id"]: item for item in inventory["files"]}
    owners = {call["id"]: set(call["files"]) for call in inventory["calls"]}
    external_refs = set(inventory.get("external_files", ()))
    if external_refs:
        owners.setdefault("external_upload", set()).update(external_refs)
    by_id = {row["figure_id"]: row for row in figures}
    if len(by_id) != len(figures):
        raise ValueError("Duplicate report figure ID")
    # Facts occur once at the top level. References use the same section and row order.
    links = {}
    for section in ("statistics", "models", "annotations", "pathways", "vip_heatmaps", "clusterings"):
        for index, record in enumerate(facts.get(section, [])):
            sources = _fact_inputs(record)
            if section in {"vip_heatmaps", "clusterings"}:
                sources.update(record["inputs"])
            for ref in sources:
                if ref not in catalog:
                    raise ValueError(f"Unknown evidence source {ref}")
                if record["owner"] == catalog[ref]["owner"]:
                    links.setdefault(ref, []).append(f"{section}[{index}]")
    for row in figures:
        fid = row["figure_id"]
        refs = row.get("inputs")
        if not isinstance(refs, list) or not refs or len(set(refs)) != len(refs):
            raise ValueError(f"Invalid inputs for {fid}")
        inputs = []
        bindings = {}
        for ref in refs:
            item = catalog.get(ref)
            if not item or ref not in owners.get(item["owner"], set()):
                raise ValueError(f"Unpublished input {ref} for {fid}")
            inputs.append(dict({k: item[k] for k in ("id", "name", "owner", "kind", "kinds")},
                               **encode_run_source_path(root, item["path"], allowed_roots=allowed_roots)))
            if item.get("sha256"):
                inputs[-1]["sha256"] = item["sha256"]
            bindings[ref] = links.get(ref, [])
        if row.get("renderer") == "vip_heatmap":
            view = row["transform"]
            matched = [s for s in facts.get("vip_heatmaps", []) if s["inputs"] == refs
                       and all(s[k] == view.get(k) for k in ("owner", "contrast_id", "selection",
                                                              "namespace", "source_sha256", "sample_groups"))]
            if len(matched) != 1 or view["total_selected"] != matched[0]["n_selected"]:
                raise ValueError(f"VIP heatmap source binding disagrees for {fid}")
            for item in inputs:
                actual_hash = table_sha256(resolve_run_source_path(root, item, allowed_roots=allowed_roots))
                if actual_hash != view["source_sha256"][item["id"]]:
                    raise ValueError(f"VIP heatmap input changed for {fid}")
                item["sha256"] = actual_hash
        if row.get("renderer") == "evidence":
            sources = row.get("transform", {}).get("sources", [])
            if [source.get("id") for source in sources] != refs:
                raise ValueError(f"Evidence source binding disagrees for {fid}")
            for item, source in zip(inputs, sources):
                actual_hash = table_sha256(resolve_run_source_path(root, item, allowed_roots=allowed_roots))
                if (source.get("owner") != item["owner"] or source.get("sha256") != actual_hash
                        or item.get("sha256", actual_hash) != actual_hash):
                    raise ValueError(f"Evidence source changed or was rebound for {fid}: {item['id']}")
                item["sha256"] = actual_hash
        actual = sorted({item["owner"] for item in inputs})
        if "owners" in row and sorted(row["owners"]) != actual:
            raise ValueError(f"Conflicting input owners for {fid}")
        execution = {"fact_refs_by_input": bindings}
        if row.get("plot_type") == "paper_figure":
            panels = row.get("panels") or []
            if not panels or len(set(panels)) != len(panels) or any(
                    p not in by_id or by_id[p].get("plot_type") == "paper_figure" for p in panels):
                raise ValueError(f"Invalid panel references for {fid}")
            panel_inputs = {p: by_id[p]["inputs"] for p in panels}
            if set(refs) != {ref for group in panel_inputs.values() for ref in group}:
                raise ValueError(f"Panel inputs disagree with {fid}")
            execution["panel_inputs"] = panel_inputs
        row.update(owners=actual, input_sources=inputs, execution_facts=execution)
