"""Index only files jointly identified by a successful receipt and its manifest."""
import csv
from pathlib import Path

from agent_c.b_handoff import bind_artifacts, read_document


def find_metadata_csv(results_dir, extra=None):
    # Kept for callers displaying a metadata location. No directory search.
    return Path(extra) if extra and Path(extra).is_file() else None


def inventory_results(results_dir, *, metadata_csv=None):
    root = Path(results_dir).resolve()
    plan = read_document(root, "plan_final.json")
    manifest = read_document(root, "artifact_manifest.json")
    views = {(root / v["path"]).resolve(): v for v in manifest["feature_views"]}
    files, calls = [], []
    for number, key, call, paths in bind_artifacts(root, plan, manifest):
        refs = []
        for path in paths:
            view = views.get(path, {})
            ref = f"T{len(files) + 1}"
            refs.append(ref)
            item = {"id": ref, "name": path.name, "path": str(path), "owner": key,
                    "kind": view.get("kind"), "namespace": view.get("feature_namespace"),
                    "feature_count": view.get("feature_count"), "size": path.stat().st_size}
            if path.suffix.lower() in (".csv", ".tsv"):
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    item["columns"] = next(csv.reader(stream, delimiter="," if path.suffix == ".csv" else "\t"), [])
            files.append(item)
        calls.append({"step": number, "id": key, "tool": call["tool_name"],
                      "method": call.get("method_identity") or call["tool_name"],
                      "contrast_id": call.get("contrast_id"), "groups": call.get("groups", []),
                      "metrics": call.get("metrics") or {}, "files": refs})
    return {"results_dir": str(root), "files": files, "calls": calls, "plan": plan,
            "plottable": [dict(item, plot_type="table", data_dir=str(Path(item["path"]).parent))
                          for item in files if item.get("columns")], "warnings": []}
