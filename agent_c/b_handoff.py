"""Read only the selected B run's final receipts and published artifact manifest."""
import json
from pathlib import Path

from agent_b.plan_facts import current_calls


def read_document(root, name):
    path = Path(root) / name
    if not path.is_file():
        raise ValueError(f"Missing B contract: {name}")
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError(f"Invalid B contract: {name}")
    return document


def can_start_report(outcome: dict) -> bool:
    """Require the same verified B publications for completed and partial runs."""
    if outcome.get("status") not in {"completed", "partial"}:
        return False
    if outcome["status"] == "completed" and outcome.get("exit_code") != 0:
        return False
    try:
        if not outcome.get("run_dir"):
            raise ValueError("缺少本次 B 运行目录")
        root = Path(outcome["run_dir"]).resolve()
        plan = read_document(root, "plan_final.json")
        manifest = read_document(root, "artifact_manifest.json")
        incomplete = []
        if bind_artifacts(root, plan, manifest, incomplete=incomplete):
            return True
        reasons = list(dict.fromkeys(row["reason"] for row in incomplete if row["reason"]))
        outcome["report_error"] = "本次分析没有可核验的成功产物，未启动报告生成。" + "；".join(reasons)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        outcome["report_error"] = f"B 交接核验失败，未启动报告生成。{exc}"
    print(f"[C] {outcome['report_error']}")
    return False


def successful_calls(plan, incomplete=None):
    for number, key, call in current_calls(plan):
        status = call.get("status")
        if status == "success":
            yield number, key, call
        elif incomplete is not None:
            if not status:
                raise ValueError(f"Missing B status: {key}")
            incomplete.append({"step": number, "id": key, "tool": call.get("tool_name", ""),
                               "status": "scientific_infeasible" if call.get("scientific_infeasible") else status,
                               "reason": call.get("error") or call.get("skip_reason") or ""})


def verify_result_files(root, call, paths):
    """Existing receipts without content hashes remain readable, never backfill them."""
    from src.table_contracts import table_sha256

    if "result_sha256" not in call:
        return
    hashes = call["result_sha256"]
    if not isinstance(hashes, dict):
        raise ValueError("Invalid B result hashes")
    hash_root = Path(call["reused_from_run_dir"]).resolve() if call.get("reused_from_run_dir") else root
    expected = {(hash_root / key).resolve(): value for key, value in hashes.items()}
    for path in paths:
        if path.suffix.lower() in {".csv", ".tsv", ".json"}:
            if expected.get(path) != table_sha256(path):
                raise ValueError(f"B 交接后文件已变化或缺少内容指纹，无法使用 {path.name}")


def bind_artifacts(root, plan, manifest, *, incomplete=None):
    if not isinstance(manifest.get("artifacts"), list) or not isinstance(manifest.get("feature_views"), list):
        raise ValueError("B manifest requires artifacts and feature_views")

    from src.active_artifacts import allowed_run_roots

    allowed_roots = allowed_run_roots(root, plan)

    def resolve(path):
        resolved = (root / path).resolve()
        owner = next((base for base in allowed_roots if resolved.is_relative_to(base)), None)
        if owner is None or "_invalidated" in resolved.relative_to(owner).parts:
            raise ValueError(f"Artifact outside current run or archived: {resolved.name}")
        return resolved

    bindings = []
    owners = {}
    for number, key, call in successful_calls(plan, incomplete):
        outputs = {resolve(p) for p in call.get("output_paths", [])}
        tool = call["tool_name"]
        directories = set()
        bound_dirs = set()
        contrasts = set()
        paths = set()
        for artifact in manifest["artifacts"]:
            if artifact.get("tool_name") != tool:
                continue
            directory = resolve(artifact["output_dir"])
            if call.get("output_dir") and directory != resolve(call["output_dir"]):
                continue
            if call.get("contrast_id") and artifact.get("contrast_id") not in (None, "", call["contrast_id"]):
                continue
            directories.add(directory)
            for raw in artifact.get("files", []):
                path = resolve(raw)
                if path not in outputs and directory not in outputs:
                    continue
                if not path.is_relative_to(directory) or not path.is_file():
                    raise ValueError(f"Missing or misplaced published artifact: {key}/{path.name}")
                if owners.setdefault(path, key) != key:
                    raise ValueError(f"Ambiguous artifact ownership: {path.name}")
                paths.add(path)
                bound_dirs.add(directory)
                if artifact.get("contrast_id"):
                    contrasts.add(artifact["contrast_id"])
        if not paths:
            raise ValueError(f"No published outputs match successful call {key}")
        missing = outputs - directories - paths
        if missing:
            raise ValueError(f"Unpublished outputs for {key}: {sorted(p.name for p in missing)}")
        if len(contrasts) > 1:
            raise ValueError(f"Multiple comparisons for one B invocation: {key}")
        if contrasts and not call.get("contrast_id"):
            call = dict(call, contrast_id=next(iter(contrasts)))
        if len(bound_dirs) == 1:
            call = dict(call, output_dir=str(next(iter(bound_dirs))))
        verify_result_files(root, call, paths)
        bindings.append((number, key, call, sorted(paths)))
    return bindings


def handoff_summary(results_dir, *, inventory=None):
    root = Path(results_dir).resolve()
    if inventory is None:
        plan = read_document(root, "plan_final.json")
        manifest = read_document(root, "artifact_manifest.json")
        calls = bind_artifacts(root, plan, manifest)
        paths = (path for *_, files in calls for path in files)
        keys = [key for _, key, _, _ in calls]
    else:
        if inventory["results_dir"] != str(root):
            raise ValueError("Inventory belongs to a different run")
        paths = (Path(item["path"]) for item in inventory["files"])
        keys = [call["id"] for call in inventory["calls"]]
    return {"tool_result_dirs": sorted({str(path.parent) for path in paths}), "invocations": keys}


def bound_statistics(call, files, selection_sources=()):
    """Use only published table IDs and audits from this invocation."""
    from src.result_tables import MIXOMICS_FULL_STATISTICS_NAME

    if any(f["owner"] != call["id"] or f["id"] not in call["files"] for f in files):
        raise ValueError("Statistics belong to a different invocation")
    if selection_sources:
        table, _, audit_id = selection_sources
        candidates = [f for f in files if f["id"] == table]
        audits = [f for f in files if f["id"] == audit_id]
    else:
        candidates = [f for f in files if "statistics_full" in f.get("kinds", ())
                      or f.get("kind") == "statistics_full"]
        if not candidates:
            # Older supervised calls publish a canonical full table and several
            # exports (some encode joint selection). Only use the registered full table.
            candidates = [f for f in files if f["name"] == MIXOMICS_FULL_STATISTICS_NAME]
        audits = [f for f in files if f.get("evidence_role") == "method_audit"]
    if not candidates:
        return None
    if len(candidates) != 1 or len(audits) > 1:
        raise ValueError(f"Ambiguous statistical evidence for {call['id']}")
    table = candidates[0]
    if not audits:
        return table, None, {}, {}
    audit = audits[0]
    data = json.loads(Path(audit["path"]).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid statistical audit {audit['id']}")
    counts = data if selection_sources else data.get("counts", {})
    stats = data if selection_sources else data.get("differential_statistics") or {}
    if not isinstance(counts, dict) or not isinstance(stats, dict):
        raise ValueError(f"Invalid statistical summary {audit['id']}")
    nested = counts.get("differential_statistics") or {}
    if not isinstance(nested, dict) or any(key in stats and stats[key] != v for key, v in nested.items()):
        raise ValueError("Statistical summary conflicts with method audit")
    stats = {**nested, **stats}
    ids = {str(row["contrast_id"]) for row in (call, data, stats, counts) if row.get("contrast_id")}
    if len(ids) > 1:
        raise ValueError("Statistical audit and invocation have different comparisons")
    group_order = counts.get("group_order")
    if (stats.get("group1") and stats.get("group2") and group_order
            and [stats["group1"], stats["group2"]] != group_order):
        raise ValueError("Statistical audit and summary have different group order")
    if call.get("groups") and group_order and set(call["groups"]) != set(group_order):
        raise ValueError("Statistical summary and invocation have different groups")
    return table, audit, stats, counts
