"""Index only files jointly identified by a successful receipt and its manifest."""
import csv
import hashlib
import shutil
from pathlib import Path

from agent_c.b_handoff import bind_artifacts, read_document


def find_metadata_csv(results_dir, extra=None):
    # Kept for callers displaying a metadata location. No directory search.
    return Path(extra) if extra and Path(extra).is_file() else None


def has_kind(item, kind):
    return kind == item.get("kind") or kind in item.get("kinds", [])


def table_delimiter(path):
    return "\t" if Path(path).suffix.lower() == ".tsv" else ","


def result_role(tool):
    """Use the published catalog's output family, independent of tool aliases."""
    from src.tool_catalog import CATALOG_ENTRIES

    entry = next((e for e in CATALOG_ENTRIES if tool in e.get("mcp_tools", ())), {})
    kind = entry.get("primary_output", {}).get("artifact_type")
    if entry.get("primary_output", {}).get("parameter") == "scores_csv":
        return "sample_scores"
    if kind in {"statistical_result_csv", "statistical_result_directory", "univariate_result_csv"}:
        return entry["submodule"]
    return kind


def _method_output(call):
    """Keep the report family separate from the operation actually executed."""
    from src.tool_catalog import CATALOG_ENTRIES, resolve_dispatch_route
    entry = next((e for e in CATALOG_ENTRIES if call["tool_name"] in e["mcp_tools"]), None)
    if not entry or not entry.get("dispatch"):
        return {}
    route = resolve_dispatch_route(entry, call.get("effective_parameters"), strict=False)
    if route is None:
        return {}
    return {"selection": dict(route["when"]), "backend_tool": route["backend_tool"],
            "output_type": route["primary_output"]["artifact_type"]}


VIEW_FIELDS = ("view_id", "parent_view_ids", "sample_ids", "sample_count", "pre_imputation", "intensity_scale", "transform_history", "rt_unit", "contrast_id")


def _declared_view_value(value):
    """Return values that carry an actual producer declaration."""
    if value is None or value == "":
        return None
    if isinstance(value, str) and value.strip().casefold() in {"unknown", "unset", "null", "none"}:
        return None
    return value


def inventory_results(results_dir, *, manifest=None, plan=None):
    from src.result_tables import EVIDENCE_ROLES

    root = Path(results_dir).resolve()
    if plan is None:
        plan = read_document(root, "plan_final.json")
    if manifest is None:
        manifest = read_document(root, "artifact_manifest.json")
    incomplete = []
    bindings = bind_artifacts(root, plan, manifest, incomplete=incomplete)
    views = {}
    for view in manifest["feature_views"]:
        path = (root / view["path"]).resolve()
        info = views.setdefault(path, {"kinds": []})
        for field in ("feature_namespace", "feature_count"):
            value = view.get(field)
            if value is not None and info.setdefault(field, value) != value:
                raise ValueError(f"Conflicting {field} for {path.name}")
        conflicts = info.setdefault("view_conflicts", [])
        for field in VIEW_FIELDS:
            value = _declared_view_value(view.get(field))
            if value is None or field in conflicts:
                continue
            if info.setdefault(field, value) != value:
                conflicts.append(field)
                info.pop(field, None)
        kind = view.get("kind")
        if kind and kind not in info["kinds"]:
            info["kinds"].append(kind)
    artifact_context = {}
    for artifact in manifest["artifacts"]:
        primary = artifact.get("primary_artifact")
        if primary and "annotation_candidates" in (artifact.get("artifact_types") or []):
            path = (root / primary).resolve()
            if path not in {(root / name).resolve() for name in artifact.get("files", [])}:
                raise ValueError("候选结构主表未由对应步骤发布")
            info = views.setdefault(path, {"kinds": []})
            if "annotation_candidates" not in info["kinds"]:
                info["kinds"].append("annotation_candidates")
        art_namespaces = {
            str(view.get("feature_namespace")).strip()
            for view in artifact.get("feature_views", [])
            if isinstance(view, dict) and view.get("feature_namespace") and str(view.get("feature_namespace")).strip()
        }
        art_contrast = _declared_view_value(artifact.get("contrast_id"))
        art_attempt = _declared_view_value(artifact.get("attempt_id"))
        for raw_file in artifact.get("files", []):
            fpath = (root / raw_file).resolve()
            ctx = artifact_context.setdefault(fpath, {"namespaces": set(), "contrast_ids": set(), "attempt_ids": set()})
            ctx["namespaces"].update(art_namespaces)
            if art_contrast:
                ctx["contrast_ids"].add(str(art_contrast))
            if art_attempt:
                ctx["attempt_ids"].add(str(art_attempt))
    files, calls = [], []
    for number, key, call, paths in bindings:
        hashes = {(root / k).resolve(): v for k, v in call.get("result_sha256", {}).items()}
        roles = call.get("evidence_roles")
        if roles is None:
            # Older B receipts: classify only the files matched by both handoff documents.
            roles = {p: EVIDENCE_ROLES[p.name] for p in paths if p.name in EVIDENCE_ROLES}
        else:
            roles = {(root / k).resolve(): v for k, v in roles.items()}
            if not roles.keys() <= set(paths):
                raise ValueError(f"Unpublished evidence for {key}")
        refs = []
        for path in paths:
            view = views.get(path, {})
            kinds = view.get("kinds", [])
            if call["tool_name"] == "statistics_unsupervised_hca" and path.name in {"labels.csv", "linkage.csv"}:
                kinds = ["hca_" + path.stem]
            ref = f"T{len(files) + 1}"
            refs.append(ref)
            ctx = artifact_context.get(path, {})
            namespace = view.get("feature_namespace")
            view_conflicts = list(view.get("view_conflicts") or [])
            if not namespace:
                ns_values = ctx.get("namespaces") or set()
                if len(ns_values) == 1:
                    namespace = next(iter(ns_values))
                elif len(ns_values) > 1 and "feature_namespace" not in view_conflicts:
                    view_conflicts.append("feature_namespace")
            item = {"id": ref, "name": path.name, "path": str(path), "owner": key,
                    "kind": kinds[0] if len(kinds) == 1 else None, "kinds": kinds,
                    "namespace": namespace,
                    "feature_count": view.get("feature_count"), "size": path.stat().st_size}
            item.update({k: view[k] for k in VIEW_FIELDS if k in view})
            if not item.get("contrast_id"):
                c_values = ctx.get("contrast_ids") or set()
                if len(c_values) == 1:
                    item["contrast_id"] = next(iter(c_values))
                elif call.get("contrast_id"):
                    item["contrast_id"] = call["contrast_id"]
            if not item.get("attempt_id"):
                a_values = ctx.get("attempt_ids") or set()
                if len(a_values) == 1:
                    item["attempt_id"] = next(iter(a_values))
            if view_conflicts:
                item["view_conflicts"] = view_conflicts
            if path in roles:
                item["evidence_role"] = roles[path]
            if path in hashes:
                item["sha256"] = hashes[path]
            if path.suffix.lower() in (".csv", ".tsv"):
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    reader = csv.reader(stream, delimiter=table_delimiter(path))
                    columns = next(reader, [])
                    item["columns"] = columns
                    if (not item.get("namespace") and "annotation_candidates" in kinds
                            and "feature_namespace" in columns):
                        ns_idx = columns.index("feature_namespace")
                        row_ns = {row[ns_idx].strip() for row in reader if len(row) > ns_idx and row[ns_idx].strip()}
                        if len(row_ns) == 1:
                            item["namespace"] = next(iter(row_ns))
                        elif len(row_ns) > 1:
                            item["namespaces"] = sorted(row_ns)
            files.append(item)
        calls.append({"step": number, "id": key, "tool": call["tool_name"],
                      "method": call.get("method_identity") or call["tool_name"],
                      "contrast_id": call.get("contrast_id"), "groups": call.get("groups", []),
                      "output_dir": str((root / call["output_dir"]).resolve()) if call.get("output_dir") else None,
                      "role": result_role(call["tool_name"]), **_method_output(call),
                      "matrix_view": (call.get("matrix_input") or {}).get("view_id"),
                      "matrix_samples": (call.get("matrix_input") or {}).get("selected_samples"),
                      "group_mapping": call.get("group_mapping") or {},
                      "original_contrast_id": call.get("original_contrast_id"),
                      "contrast_definition": call.get("contrast_definition"),
                      "metrics": call.get("metrics") or {}, "files": refs})
    warnings = [f"步骤 {row['step']} {row['tool'] or row['id']} 已记录状态 {row['status']}"
                for row in incomplete]
    warnings.extend(f"{item['name']} 的绘图登记不一致，相关字段不可用：{', '.join(item['view_conflicts'])}"
                    for item in files if item.get("view_conflicts"))
    return {"results_dir": str(root), "files": files, "calls": calls, "plan": plan,
            "tables": [item for item in files if item.get("columns")],
            "incomplete": incomplete, "warnings": warnings}


_EXTERNAL_TABLES = (
    "tea_constituents.csv",
    "bioactivity_assays.csv",
    "sensory_scores.csv",
    "correlation_matrix.csv",
    "correlation_pvalue.csv",
    "metadata.csv",
)
_EXTERNAL_MAIN_TABLES = set(_EXTERNAL_TABLES[:4])
_EXTERNAL_REQUIRED_COLUMNS = {
    "tea_constituents.csv": ({"grade"}, {"metric", "value", "mean"}),
    "bioactivity_assays.csv": ({"grade"}, {"assay", "value", "mean"}),
    "sensory_scores.csv": ({"grade"}, {"attribute", "score", "mean"}),
    "metadata.csv": ({"Sample", "Group"}, set()),
}


def add_external_tables(inventory, source_dirs, run_root, *, staging_id=None):
    """Copy explicitly supplied experiment tables into this C run and register them.

    B results remain the authority for files already published with the same name.
    User tables receive a separate C-only owner so C can use them without weakening
    the B handoff contract or reading arbitrary nearby files.
    """
    dirs = [Path(raw).expanduser().resolve() for raw in (source_dirs or []) if raw]
    dirs = [path for path in dirs if path.is_dir() and not path.is_symlink()]
    if not dirs:
        return inventory
    root = Path(run_root).resolve()
    target = root / "agent_c_inputs" / (staging_id or "current")
    target.mkdir(parents=True, exist_ok=True)
    existing_names = {str(item.get("name") or "") for item in inventory.get("files", [])}
    copied = []
    warnings = inventory.setdefault("warnings", [])
    for name in _EXTERNAL_TABLES:
        source = next((directory / name for directory in dirs if (directory / name).is_file()
                       and not (directory / name).is_symlink()), None)
        if source is None:
            continue
        if name in existing_names:
            warnings.append(f"外部表 {name} 未采用：B 已交接同名结果表")
            continue
        destination = target / name
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        if destination.exists() and hashlib.sha256(destination.read_bytes()).hexdigest() != digest:
            raise ValueError(f"外部表 {name} 在本次 C 运行中来源不一致，请重新开始本次报告")
        if not destination.exists():
            shutil.copyfile(source, destination)
        with destination.open(encoding="utf-8-sig", newline="") as stream:
            try:
                columns = next(csv.reader(stream, delimiter=table_delimiter(destination)))
            except StopIteration as exc:
                raise ValueError(f"外部表 {name} 为空") from exc
        if not columns or len(columns) != len(set(columns)):
            raise ValueError(f"外部表 {name} 的列名缺失或重复")
        required, alternatives = _EXTERNAL_REQUIRED_COLUMNS.get(name, (set(), set()))
        if required and not required.issubset(columns):
            raise ValueError(f"外部表 {name} 缺少必要列：{', '.join(sorted(required - set(columns)))}")
        if alternatives and not (alternatives & set(columns)):
            raise ValueError(f"外部表 {name} 缺少数值列：需要 {', '.join(sorted(alternatives))} 之一")
        copied.append((name, destination, columns, digest))
        existing_names.add(name)
    if not copied:
        return inventory
    owner = "external_upload"
    refs = []
    next_id = len(inventory.get("files", [])) + 1
    for offset, (name, path, columns, digest) in enumerate(copied):
        ref = f"T{next_id + offset}"
        refs.append(ref)
        inventory["files"].append({
            "id": ref, "name": name, "path": str(path), "owner": owner,
            "kind": "external_table", "kinds": ["external_table"],
            "size": path.stat().st_size, "columns": columns, "sha256": digest,
            "origin": "user_upload",
        })
    # These files belong to C's explicitly supplied inputs. They are not B
    # results and must not be presented as a successful tool call.
    inventory.setdefault("external_files", []).extend(refs)
    inventory["tables"] = [item for item in inventory["files"] if item.get("columns")]
    return inventory
