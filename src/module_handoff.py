"""Executor boundary for file-backed module inputs and Python-callable results.

This module changes representation only. Scientific values, view choices and
producer failure states retain their declared meaning.
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

from src.artifact_manifest import ARTIFACT_URI_PREFIX
from src.table_contracts import column_key, normalize_feature_table, read_table, record_sample_selection, table_sha256

COLLECTION_INPUTS = {"table", "data", "candidates"}
MATRIX_DERIVED_PARAMETERS = {"feature_ids", "sample_ids", "rows", "feature_namespace"}


def _contract(tool_name):
    from src.tool_catalog import CATALOG_ENTRIES

    return next((entry for entry in CATALOG_ENTRIES if tool_name in entry["mcp_tools"]), {})


def file_input_parameters(entry: dict, tool_info: dict, parameters: dict | None = None) -> set[str]:
    """Catalog file endpoints plus required path fields; scientific values remain caller-owned."""
    from src.tool_catalog import resolve_dispatch_route
    from src.type_planner import effective_entry

    if entry.get("dispatch") and resolve_dispatch_route(entry, parameters, strict=False) is None:
        return set().union(*(file_input_parameters(route, tool_info) for route in entry["dispatch"]["routes"]))
    entry = effective_entry(entry, parameters)
    names = {item["parameter"] for item in entry.get("additional_inputs", [])
             if any(marker in item.get("artifact_type", "")
                    for marker in ("csv", "directory", "file", "mgf"))}
    resources = set(entry.get("resource_parameters") or [])
    names.update(name for name in set(tool_info.get("required", [])) | set(entry.get("required_parameters", []))
                 if name not in resources and name.endswith(("_dir", "_file", "_csv", "_mgf", "_path")))
    return names


def executor_owned_parameters(entry: dict, tool_info: dict, parameters: dict | None = None) -> set[str]:
    """Use one binding policy in semantic compilation, validation and execution adaptation."""
    from src.tool_catalog import resolve_dispatch_route
    from src.type_planner import effective_entry

    if entry.get("dispatch") and resolve_dispatch_route(entry, parameters, strict=False) is None:
        return set().union(*(executor_owned_parameters(route, tool_info) for route in entry["dispatch"]["routes"]))
    entry = effective_entry(entry, parameters)
    primary = entry["primary_input"]["parameter"]
    owned = {"output_dir", "metadata_csv", primary} | file_input_parameters(entry, tool_info, parameters)
    if "single_batch_declaration" in tool_info.get("params", {}):
        owned.add("single_batch_declaration")
    owned.update(entry.get("output_filenames", {}))
    if entry.get("submodule") == "supervised":
        owned.update({"group_mapping", "comparison_groups", "contrast_id", "supervised_scope"})
    if entry.get("submodule") in {"supervised", "validation"}:
        owned.add("preprocessing_input_dir")
    return owned


def bound_input_paths(tool_name: str, parameters: dict, *, include_resources=False) -> dict[str, str]:
    """Collect only bound file inputs for the selected route, including nested metadata."""
    from src.tool_catalog import CATALOG_ENTRIES, producer_parameter_contracts, resolve_dispatch_route

    entry = next((e for e in CATALOG_ENTRIES if tool_name in e["mcp_tools"]), None)
    route = entry
    if entry and entry.get("dispatch"):
        route = resolve_dispatch_route(entry, parameters, strict=False)
    # Metadata may be injected separately from the primary data port.
    keys = {"metadata_csv", "parameters.metadata_csv"}
    if route:
        keys.update(file_input_parameters(route, {}))
        for port in [route["primary_input"], *route.get("additional_inputs", [])]:
            name = port["parameter"]
            if name in COLLECTION_INPUTS or any(
                    parameters.get(k) != v for k, v in port.get("when", {}).items()):
                keys.discard(name)
            else:
                keys.add(name)
        keys.discard(route["primary_output"]["parameter"])
        keys.discard("output_dir")
        if entry.get("submodule") in {"supervised", "validation"}:
            keys.update(("preprocessing_input_dir", "parameters.preprocessing_input_dir"))
        if include_resources:
            # Only inspect explicit data files for the chosen producer. Executable
            # names and paths to external programs are not data inputs.
            keys.update(set(route.get("resource_parameters", ())) & set(route.get("required_parameters", ())))
            nested = parameters.get("parameters")
            if isinstance(nested, dict):
                supplied = {k for k in nested if k.endswith(("_csv", "_tsv", "_dir", "_mgf", "_file"))
                            and k != "output_dir"}
                if supplied:
                    for contract in producer_parameter_contracts(entry):
                        if contract["when"] == route.get("when", {}):
                            keys.update(f"parameters.{k}" for k in supplied & contract["parameters"].keys())
    paths = {}
    for key in sorted(keys):
        parent, dot, child = key.partition(".")
        value = parameters.get(parent)
        if dot:
            value = value.get(child) if isinstance(value, dict) else None
        if value is None or (isinstance(value, str) and not value):
            continue
        if not isinstance(value, (str, Path)):
            raise ValueError(f"输入 {key} 必须是路径")
        paths[key] = str(value)
    return paths


def _table_evidence(files):
    """Read only registered table headers, without inferring completeness from filenames."""
    evidence = []
    for file in files:
        path = Path(file["path"])
        if file.get("missing") or path.suffix.lower() not in {".csv", ".tsv", ".tab", ".txt"} or not path.is_file():
            continue
        try:
            with path.open(encoding="utf-8-sig", errors="replace") as stream:
                header = stream.readline(16384)
            columns = next(csv.reader([header], delimiter="\t" if "\t" in header else ","))
        except (OSError, csv.Error, StopIteration):
            continue
        evidence.append({"table": path.name, "columns": columns[:24], "bytes": file.get("size")})
        if len(evidence) == 4:
            break
    return evidence


def session_files(root, metadata_path, metadata_sources=()):
    """Only direct table and spectrum inputs supplied for this session."""
    if not root:
        return []
    root = Path(root)
    metadata = {Path(p).resolve() for p in (*metadata_sources, metadata_path) if p}
    if not root.is_dir():
        return []
    return sorted(path for path in root.iterdir()
                  if path.suffix.lower() in {".csv", ".tsv", ".tab", ".txt", ".mgf"}
                  and not path.name.startswith(".") and not path.is_symlink()
                  and path.is_file() and path.resolve() not in metadata)


def optional_session_files(routes, root, metadata_path, metadata_sources, files):
    """Offer mapping tables from the supplied inputs, independently of upstream artifacts."""
    from src.annotation_contracts import is_id_mapping_header
    from src.table_contracts import read_table_header

    if not any(port["artifact_type"] == "id_mapping_csv"
               for route in routes for port in route.get("additional_inputs", [])):
        return {}
    paths = session_files(root, metadata_path, metadata_sources)
    references = {Path(path): ref for ref, path in files.items()}
    candidates = {}
    for i, path in enumerate(paths, 1):
        if path.suffix.lower() == ".mgf":
            continue
        try:
            _, header = read_table_header(path)
        except (OSError, ValueError, csv.Error, StopIteration):
            # Unreadable unrelated tables are not mapping candidates.
            continue
        if is_id_mapping_header(header):
            ref = references.get(path, f"input://{len(files) + i}")
            candidates[ref] = str(path)
    return candidates


def external_ports(entry, files):
    """Offer file references by input role. Directory inputs stay directories."""
    ports = {}
    for endpoint in [entry["primary_input"], *entry.get("additional_inputs", [])]:
        name = endpoint["parameter"]
        kind = endpoint["artifact_type"]
        if name == "metadata_csv" or name.startswith("parameters.") or kind == "id_mapping_csv":
            continue
        spectra = kind == "mgf_file" or "mgf_file" in endpoint.get("alternative_artifact_types", [])
        if not (spectra or name in COLLECTION_INPUTS or kind.endswith("_csv")
                or kind in {"feature_table_directory", "statistical_result_directory", "ranked_feature_directory"}):
            continue
        matches = [ref for ref, path in files.items() if (Path(path).suffix.lower() == ".mgf") == spectra]
        if matches and (len(matches) > 1 or not kind.endswith("_directory") or spectra
                        or "quantitative_matrix" in endpoint.get("alternative_artifact_types", [])):
            ports[name] = matches
    return ports


def _file_role(endpoint, types):
    name = endpoint["parameter"]
    kind = endpoint["artifact_type"]
    if kind in {"mgf_file", "spectra_directory", "differential_feature_directory"}:
        return "input_mgf"
    if kind == "feature_table_csv":
        return "input_feature_table"
    if kind == "feature_table_directory" and "feature_table_directory" in types:
        return "feature_table"
    if kind in {"statistical_result_directory", "ranked_feature_directory"} and set(types).intersection(
            {"statistical_result_csv", "statistical_result_directory", "univariate_result_csv"}):
        return "statistics_full"
    if name in {"statistics_csv", "network_nodes_csv", "network_edges_csv"}:
        return name
    return None


def defer_file_selection(stage, manifest):
    """Preserve the logical source for signatures, delaying ambiguous files until B."""
    params = dict(stage.extra.setdefault("_logical_parameters", stage.parameters))
    entry = _contract(stage.tool)
    if not entry or stage.extra.get("pending_dispatch"):
        return params
    from src.type_planner import effective_entry

    entry = effective_entry(entry, params)
    for endpoint in [entry["primary_input"], *entry.get("additional_inputs", [])]:
        name = endpoint["parameter"]
        ref = params.get(name)
        if not isinstance(ref, str) or not ref.startswith(ARTIFACT_URI_PREFIX):
            continue
        role = _file_role(endpoint, (manifest.identity(ref) or {}).get("artifact_types", []))
        if not role:
            continue
        options = manifest.file_options(ref, role)
        if len(options) > 1 or (role == "input_mgf" and name == "input_dir" and
                                len(manifest.file_options(ref, "input_feature_table")) > 1):
            stage.extra.setdefault("ambiguous_inputs", {})[name] = [{"reference": ref}]
            params.pop(name)
        elif name == "input_dir":
            if not options:
                raise ValueError(f"{ref} 未发布可用的 {role} 文件")
            params[name] = next(iter(options.values()))
    return params


def _file_rows(manifest, endpoint, row):
    """Expose stable references, never physical paths, for a multi-file producer."""
    role = _file_role(endpoint, row["artifact_types"])
    ref = row["reference"]
    if not role:
        return [row]
    options = manifest.file_options(ref, role)
    if not options:
        return []
    if role == "input_mgf" and endpoint["parameter"] == "input_dir":
        tables = manifest.file_options(ref, "input_feature_table")
        if len(tables) > 1:
            return [{**row, "reference": token + "::" + table_ref.rsplit("::", 1)[1],
                     "producer_reference": ref, "file_role": role, "spectrum_ref": token,
                     "table_ref": table_ref, "file": Path(path).name, "table": Path(table).name,
                     "table_evidence": _table_evidence([{"path": table}])}
                    for token, path in options.items() for table_ref, table in tables.items()]
    if len(options) == 1:
        if endpoint["parameter"] == "input_dir":
            return [{**row, "file_role": role, "file": Path(next(iter(options.values()))).name}]
        return [row]
    return [{**row, "reference": token, "producer_reference": ref, "file_role": role,
             "file": Path(path).name, "table_evidence": _table_evidence([{"path": path}])}
            for token, path in options.items()]


def selected_input_files(choices, selection, manifest):
    """Recover the registered producer and verify the exact file again at binding."""
    sources, files = dict(selection), {}
    for port, ref in selection.items():
        row = next(item for item in choices[port] if item["reference"] == ref)
        if "file_role" in row and "producer_reference" not in row:
            files[port] = manifest.resolve(ref, row["file_role"])
        elif "producer_reference" in row:
            sources[port] = row["producer_reference"]
            path = manifest.file_options(sources[port], row["file_role"]).get(row.get("spectrum_ref", ref))
            if "table_ref" in row:
                table = manifest.file_options(sources[port], "input_feature_table").get(row["table_ref"])
                if not table:
                    raise ValueError("配套特征表已失效，请重新选择")
                files["paired_table"] = table
            if not path:
                raise ValueError(f"已选文件失效，请重新选择 input_sources.{port}")
            files[port] = path
    return sources, files


def input_candidates(entry, params, extra, manifest):
    """Offer session file IDs or live upstream aliases, never model-supplied paths."""
    from src.massomics_adapter import select_artifact_source
    from src.tool_catalog import dispatch_selection_error
    from src.type_planner import effective_entry

    pending = extra.get("pending_dispatch")
    planned = extra.get("ambiguous_inputs", {})
    files = extra.get("external_files", {})
    optional = extra.get("optional_files", {})
    if any(Path(path).is_symlink() for path in (*files.values(), *optional.values())):
        raise ValueError("已确认的输入文件不能换成符号链接")
    if not pending and not planned and not files and not optional:
        return {}
    unresolved = pending and dispatch_selection_error(entry, params)
    route = entry if unresolved else effective_entry(entry, params)

    def session_choice(ref, path, *, optional=False):
        row = {"reference": ref, "source": "session_input", "file": Path(path).name,
               "table_evidence": _table_evidence([{"path": path}])}
        if optional:
            row["optional"] = True
        return row

    choices = {port["parameter"]: [session_choice(ref, path, optional=True)
                                   for ref, path in optional.items()]
               for port in route.get("additional_inputs", [])
               if optional and port["artifact_type"] == "id_mapping_csv"}
    if unresolved:
        return choices
    if files:
        for name, refs in external_ports(route, files).items():
            optional_table = name.endswith("_csv") and name not in route["required_parameters"] and (
                name != route["primary_input"]["parameter"])
            if len(refs) > 1 or optional_table:
                choices[name] = [session_choice(ref, files[ref], optional=optional_table) for ref in refs]
        return choices
    if not pending and not planned:
        return choices
    provenance = extra.get("source_provenance", {})
    records = {}
    types = {}
    for ref in extra.get("dependency_sources", []):
        if not ref.startswith(ARTIFACT_URI_PREFIX) or manifest is None:
            continue
        record = manifest.identity(ref)
        if not record:
            continue
        files = [Path(f["path"]).name for f in record.get("files", []) if not f.get("missing")]
        types[ref.removeprefix(ARTIFACT_URI_PREFIX)] = set(record.get("artifact_types", []))
        records[ref] = {**provenance.get(ref, {}), "reference": ref,
                        "tool_name": record.get("tool_name"), "producer_stage": record.get("producer_stage"),
                        "artifact_types": sorted(types[ref.removeprefix(ARTIFACT_URI_PREFIX)]),
                        "files": files[:20], "file_count": len(files),
                        "table_evidence": _table_evidence(record.get("files", []))}
    for endpoint in [route["primary_input"], *route.get("additional_inputs", [])]:
        name = endpoint["parameter"]
        if name == "metadata_csv" or endpoint["artifact_type"] == "id_mapping_csv" or not (pending or name in planned):
            continue
        if any(params.get(k) != v for k, v in endpoint.get("when", {}).items()):
            continue
        refs = list(records) if pending else [item["reference"] for item in planned[name]]
        matches = {}
        one = select_artifact_source(endpoint, refs, types, required=False, ambiguous=matches)
        refs = matches.get(name, [one] if one else [])
        optional_port = (endpoint is not route["primary_input"] and not endpoint.get("when")
                         and name not in route["required_parameters"])
        rows = [item for ref in refs if ref in records and records[ref]["file_count"]
                for item in _file_rows(manifest, endpoint, records[ref])]
        if optional_port and rows:
            choices[name] = [dict(row, optional=True) for row in rows]
        elif not optional_port and (name in matches or name in planned or len(rows) > 1):
            choices[name] = rows
    port = "parameters.annotation_candidates_dir"
    if (entry.get("keyword") == "pathway_enrichment_ora" and params.get("backend") in {"clusterprofiler", "reactome"}
            and any(e["parameter"] == port for e in route.get("additional_inputs", ()))
            and hasattr(manifest, "file_options")):
        from src.tools.pathway_enrichment._database_ora import needs_annotation
        from src.tools.pathway_enrichment._input_evidence import _with_namespace
        from src.annotation_contracts import normalize_annotations

        primary = select_artifact_source(route["primary_input"], list(records), types, required=False, ambiguous={})
        paths = manifest.file_options(primary, "statistics_full") if primary else {}
        if len(paths) == 1 and needs_annotation(next(iter(paths.values())), params["database"]):
            def scope(path):
                table = _with_namespace(normalize_annotations(read_table(path)), Path(path))
                contrasts = {str(x).strip() for x in table.get("contrast_id", ()) if str(x).strip()}
                return set(table.feature_namespace), set(table.feature_id), contrasts

            namespaces, ids, contrasts = scope(next(iter(paths.values())))
            compatible = []
            for item in choices.get(port, []):
                try:
                    candidate = manifest.resolve(item["reference"], "annotation_candidates_dir")
                    ns, features, tasks = scope(candidate)
                except (ValueError, OSError):
                    continue
                if ns == namespaces and features & ids and (not tasks or tasks == contrasts):
                    compatible.append(dict(item, optional=False))
            if len(compatible) == 1:
                compatible[0]["auto_bind"] = True
            choices[port] = compatible
    return choices


def check_input_sources(choices, selection):
    allowed = {k: [item["reference"] for item in rows] for k, rows in choices.items()}
    required = {k for k, rows in choices.items() if not rows or not all(row.get("optional") for row in rows)}
    if not isinstance(selection, dict):
        raise ValueError("input_sources 必须是字典对象")
    for name, rows in choices.items():
        if not rows and name == "parameters.annotation_candidates_dir":
            raise ValueError(f"{name}: 主表缺少本方法可用的化合物标识，需同一 feature_namespace、比较和特征来源的候选注释表")
        if len(rows) == 1 and rows[0].get("auto_bind"):
            selection.setdefault(name, rows[0]["reference"])
    if not allowed:
        if selection:
            raise ValueError(
                "当前步骤没有可由 input_sources 手动选择的输入端口，请留空 input_sources={}；"
                "若缺少上游产物请检查上游步骤或请求重规划"
            )
        return
    if (not required <= selection.keys() <= allowed.keys()
            or any(ref not in allowed[k] for k, ref in selection.items())):
        unexpected = sorted(set(selection) - set(allowed))
        if unexpected:
            raise ValueError(f"input_sources 含不可手动选择的端口 {unexpected}，请移除。合法候选 {allowed}")
        raise ValueError(f"input_sources 必选项 {sorted(required)}，只能选择已登记的引用，可选项可省略。合法候选 {allowed}")


def bind_dispatch_inputs(entry, params, sources, manifest, metadata_path, schema, *,
                         order_only=(), warnings=None, input_sources=None, external_files=None, optional_files=None,
                         selected_files=None):
    from src.massomics_adapter import select_artifact_source
    from src.type_planner import effective_entry

    selected = effective_entry(entry, params)
    primary = selected["primary_input"]
    endpoints = [primary, *selected.get("additional_inputs", [])]
    output_types = {}
    for source in sources:
        record = manifest.identity(source) if manifest and source.startswith(ARTIFACT_URI_PREFIX) else None
        if record is not None:
            output_types[source.removeprefix(ARTIFACT_URI_PREFIX)] = set(record.get("artifact_types", []))
        elif source.startswith(ARTIFACT_URI_PREFIX):
            raise ValueError(f"逻辑产物尚未生成: {source}")
    bound = dict(params)
    remaining = set(sources)
    alternatives = {}
    selection = dict(input_sources or {})
    selected_files = selected_files or {}
    files = external_files or {}
    ports = external_ports(selected, files)
    for endpoint in endpoints:
        name = endpoint["parameter"]
        if name == "metadata_csv":
            continue
        required = endpoint is primary or name in selected["required_parameters"]
        if endpoint["artifact_type"] == "id_mapping_csv":
            if name not in selection:
                continue
            alternatives[name] = list(optional_files or {})
            ref = selection[name]
            if ref not in alternatives[name]:
                raise ValueError(f"input_sources.{name} 需选择 {alternatives[name]}")
            source = optional_files[ref]
        elif name in ports:
            refs = ports[name]
            optional_table = name.endswith("_csv") and not required
            if optional_table and name not in selection:
                continue
            if len(refs) > 1 or optional_table:
                alternatives[name] = refs
            ref = selection.get(name) if name in alternatives else refs[0]
            if ref not in refs:
                raise ValueError(f"input_sources.{name} 需选择 {refs}")
            source = files[ref]
            remaining.difference_update(sources)
        elif endpoint is primary and len(sources) == 1 and not sources[0].startswith(ARTIFACT_URI_PREFIX):
            source = sources[0]
        else:
            candidates = remaining if name.startswith("parameters.") else sources
            source = select_artifact_source(endpoint, candidates, output_types, required=required,
                                            ambiguous=alternatives)
            if not required and (source or name in alternatives):
                alternatives.setdefault(name, [source])
                if name not in selection:
                    continue
            if name in alternatives:
                source = selection.get(name)
                if source not in alternatives[name]:
                    raise ValueError(f"input_sources.{name} 需选择 {alternatives[name]}")
        if not source:
            continue
        remaining.discard(source)
        if name.startswith("parameters."):
            key = name.split(".", 1)[1]
            nested = dict(bound.get("parameters") or {})
            if key in nested and nested[key] != source:
                raise ValueError(f"Cannot override bound input {name}")
            bound["parameters"] = {**nested, key: source}
        else:
            bound[name] = source
    if set(selection) - alternatives.keys() - selected_files.keys():
        raise ValueError("input_sources cannot override unambiguous inputs")
    unused = remaining.intersection(set(order_only).union(*alternatives.values()))
    if unused and warnings is not None:
        warnings.append(f"当前路由未消费顺序依赖 {sorted(unused)}")
    if remaining - unused:
        raise ValueError(f"Unbound dispatch inputs: {sorted(remaining - unused)}")
    if str(bound.get("input_mgf", "")).startswith(ARTIFACT_URI_PREFIX) and bound.get("input_feature_table") and manifest is not None:
        from src.artifact_manifest import ArtifactManifest
        if isinstance(manifest, ArtifactManifest):
            manifest.verify_feature_pair(bound["input_mgf"], bound["input_feature_table"], selected=selected_files)
    if primary["parameter"] == "input_dir" and str(bound.get("input_dir", "")).startswith(ARTIFACT_URI_PREFIX):
        ref = bound["input_dir"]
        role = _file_role(primary, output_types[ref.removeprefix(ARTIFACT_URI_PREFIX)])
        if role and "input_dir" not in selected_files:
            bound["input_dir"] = manifest.resolve(ref, role)
    nodes, edges = bound.get("network_nodes_csv"), bound.get("network_edges_csv")
    if all(str(ref).startswith(ARTIFACT_URI_PREFIX) for ref in (nodes, edges)):
        origins = [manifest.identity(ref) for ref in (nodes, edges)]
        if any(origins[0].get(k) != origins[1].get(k) for k in ("producer_stage", "output_dir", "tool_name")):
            raise ValueError("网络节点和边必须来自同一生产者")
    for name, path in selected_files.items():
        endpoint = next((item for item in endpoints if item["parameter"] == name), None)
        ref = bound.get(name)
        if not endpoint or ref not in sources or not ref.startswith(ARTIFACT_URI_PREFIX):
            raise ValueError(f"文件没有绑定到当前来源 {name}")
        role = _file_role(endpoint, output_types[ref.removeprefix(ARTIFACT_URI_PREFIX)])
        if not role or path not in manifest.file_options(ref, role).values():
            raise ValueError(f"所选文件不属于登记的输入 {name}")
        bound[name] = path
    if metadata_path and "metadata_csv" in schema:
        bound["metadata_csv"] = metadata_path
    if metadata_path and "metadata_csv" in selected.get("resource_parameters", []):
        bound["parameters"] = {**(bound.get("parameters") or {}), "metadata_csv": metadata_path}
    return bound


def _same_or_set(params: dict, key: str, actual: Any) -> None:
    if key in params and params[key] != actual:
        if key == "sample_ids" and len(params[key] or []) == len(actual) and set(params[key] or []) == set(actual):
            params[key] = actual
            return
        if key == "sample_ids":
            declared, bound = set(params[key] or []), set(actual or [])
            raise ValueError(
                "声明的 sample_ids 与绑定输入样本集合不一致；"
                f"声明独有={sorted(declared - bound)}，CSV 独有={sorted(bound - declared)}；"
                "样本顺序差异会按矩阵顺序规范化，集合差异不能规范化。"
            )
        raise ValueError(f"声明的 {key} 与绑定输入不一致")
    params[key] = actual


def _metadata(path: str):
    from src.metadata_roles import read_sample_sheet, sample_name_column, statistical_roles
    from src.table_contracts import sample_name

    frame, _ = read_sample_sheet(path)
    sample = sample_name_column(frame)
    samples = frame[sample].map(sample_name).tolist()
    group_columns = [c for c in frame if column_key(c) in {"group", "condition"}]
    if not group_columns:
        # A standalone Class may name groups. With Group present it is a role.
        group_columns = [c for c in frame if column_key(c) == "class"]
        if len(group_columns) == 1:
            frame = frame.rename(columns={group_columns[0]: "Group"})
            group_columns = ["Group"]
    if len(group_columns) != 1:
        raise ValueError("metadata 必须含唯一的 Group 字段")
    labels = frame[group_columns[0]].str.strip().tolist()
    if not all(labels):
        raise ValueError("metadata 分组缺失")
    eligibility = statistical_roles(frame, sample, group_columns[0])
    return samples, labels, dict(zip(samples, eligibility))


def _bound_source(source: str, manifest) -> tuple[Path, list[dict]]:
    if source.startswith(ARTIFACT_URI_PREFIX):
        if manifest is None:
            raise ValueError("集合输入引用逻辑产物时必须提供 manifest")
        logical = source[len(ARTIFACT_URI_PREFIX):]
        records = [record for record in manifest.to_dict()["artifacts"] if record["logical_name"] == logical]
        if len(records) != 1:
            raise ValueError(f"逻辑产物尚未生成: {logical}")
        record = records[0]
        views = record.get("feature_views") or []
        files = {Path(path).resolve() for path in record["files"]}
        if any(Path(view.get("path") or ".").resolve() not in files for view in views):
            raise ValueError("生产者视图未绑定到该逻辑产物的已发布文件")
        # A logical CSV name is an explicit file selection; generic aliases retain the directory.
        exact = [Path(path) for path in record["files"] if Path(path).name == Path(logical).name]
        if len(exact) == 1:
            return exact[0], views
        return Path(record["output_dir"]), views
    path = Path(source)
    from src.measurement_provenance import load_table_views
    return path, load_table_views(path)


class GroupSelectionError(ValueError):
    """A model-selected comparison does not match the observed groups."""


class ViewSelectionError(ValueError):
    """The selected scientific view can be corrected without changing input identity."""


def _candidate_table(binding, manifest, selected_tools, source_paths):
    """Combine declared candidate views only. Keep method, namespace and scores."""
    import pandas as pd
    from src.annotation_contracts import candidate_tools, normalize_annotations
    from src.table_contracts import validate_feature_keys
    from src.tool_catalog import candidate_source

    frames = []
    spellings = {}
    selected = set(selected_tools or [])
    observed = set()
    seen = set()
    for ref in binding.get("sources") or [binding["source"]]:
        if ref.startswith(ARTIFACT_URI_PREFIX):
            record = manifest.identity(ref) if manifest else None
            if not record:
                raise ValueError(f"逻辑产物尚未生成: {ref}")
            expected = candidate_source(record)
            if not expected:
                if selected:
                    continue
                raise ValueError(f"{ref} 没有登记原始候选结构来源")
            if selected and expected not in selected:
                continue
            path, frame = manifest.candidate_table(ref)
            observed.add(expected)
        else:
            path = Path(ref).resolve()
            if not path.is_file():
                raise ValueError(f"候选结构表不存在或未明确选择文件 {ref}")
            frame = validate_feature_keys(normalize_annotations(read_table(path)), unique=False)
            frame["tool"] = candidate_tools(frame, tools=selected)
            if frame["tool"].isna().any():
                raise ValueError("候选结构表缺少来源列或工具名称")
            observed.update(frame["tool"])
        if path in seen:
            continue
        seen.add(path)
        if source_paths is not None:
            source_paths.append(str(path))
        if frame.empty:
            raise ValueError(f"{ref} 已发布空候选表，无候选结构可供核对")
        # Different producers can use different capitalization for the same
        # header. Retain the first spelling and each row's own raw value.
        frame = frame.drop(columns=[c for c in frame if column_key(c) == "tool" and c != "tool"])
        frames.append(frame.rename(columns=lambda c: spellings.setdefault(column_key(c), c)))
    if not frames:
        raise ValueError(f"所选来源没有可用候选结构表，请核对 tools {sorted(selected)}")
    if selected - observed:
        raise ValueError(f"缺少所选来源的原始候选结构表 {sorted(selected - observed)}")
    return pd.concat(frames, ignore_index=True, sort=False)


def materialize_module_input(binding: dict, parameters: dict, *, manifest=None, metadata_path="",
                             matrix_input=None, source_paths=None) -> dict:
    """Bind real tables/labels before schema validation; never impute or transform."""
    params = dict(parameters)
    name = binding["parameter"]
    if name == "matrix_csv":
        if manifest is None:
            raise ViewSelectionError("矩阵输入缺少本次运行的产物清单")
        try:
            params[name] = manifest.resolve_matrix(binding["source"], params.get("intensity_scale"))
        except (ValueError, OSError) as exc:
            raise ViewSelectionError(str(exc)) from exc
        return params
    if name == "candidates":
        try:
            frame = _candidate_table(binding, manifest, params.get("tools"), source_paths)
        except (ValueError, OSError) as exc:
            raise ViewSelectionError(str(exc)) from exc
        params[name] = {"columns": frame.columns.tolist(),
                        "rows": frame.astype(object).where(frame.notna(), None).values.tolist()}
        return params
    source, views = _bound_source(binding["source"], manifest)
    if name == "data":
        if params.get("outcome") is not None and source.is_file() and not params.get("metadata_csv"):
            if source_paths is not None:
                source_paths.append(str(source))
            frame = read_table(source)
            params[name] = {"columns": frame.columns.tolist(), "rows": frame.values.tolist()}
            return params
        from src.measurement_provenance import select_table_view
        from src.quantitative_matrix import require_unmapped_table
        from src.tools.shared.artifact_resolve import resolve_feature_table_csv

        requested_view = params.get("view")
        kinds = {"linear": "preprocessing_linear", "scaled": "preprocessing_model"}
        if requested_view is not None and requested_view not in kinds:
            raise ViewSelectionError("view 必须是 linear 或 scaled")
        if source.is_dir():
            selected = Path(resolve_feature_table_csv(source, view=requested_view))
            if not selected.resolve().is_relative_to(source.resolve()):
                raise ViewSelectionError("生产者视图越过绑定输入目录")
            source = selected
        if not source.is_file():
            raise ValueError(f"{name} 输入文件不存在: {source}")
        require_unmapped_table(source)
        view = select_table_view(source, views, kind=kinds.get(requested_view))
        if view:
            if requested_view is None:
                inferred = next((k for k, v in kinds.items() if v == view.get("kind")), None)
                if inferred is not None:
                    params["view"] = inferred
            if view.get("feature_namespace") and not params.get("feature_namespace"):
                params["feature_namespace"] = view["feature_namespace"]
        if not params.get("metadata_csv"):
            if not metadata_path:
                raise ValueError("宽表批量模式必须提供 metadata_csv")
            params["metadata_csv"] = str(Path(metadata_path).resolve())
        if source_paths is not None:
            source_paths.append(str(source.resolve()))
            source_paths.append(str(Path(params["metadata_csv"]).resolve()))
        params[name] = str(source.resolve())
        return params
    if name != "table":
        raise ValueError(f"未知集合输入: {name}")
    requested_view = params.get("view")
    kinds = {"linear": "preprocessing_linear", "scaled": "preprocessing_model"}
    if requested_view is not None and requested_view not in kinds:
        raise ViewSelectionError("view 必须是 linear 或 scaled")
    kind = kinds.get(requested_view)
    if source.is_dir():
        candidates = [v for v in views if v.get("kind") in kinds.values() and (not kind or v["kind"] == kind)]
        if len(candidates) != 1:
            raise ViewSelectionError("矩阵目录需要唯一的显式 view；请绑定明确的输入 CSV")
        selected = Path(candidates[0]["path"])
        if not selected.resolve().is_relative_to(source.resolve()):
            raise ValueError("生产者视图越过绑定输入目录")
        source = selected
    if not source.is_file():
        raise ValueError(f"绑定的矩阵文件不存在: {source}")
    from src.measurement_provenance import select_table_view
    from src.quantitative_matrix import require_unmapped_table
    require_unmapped_table(source)
    view = select_table_view(source, views, kind=kind)
    if requested_view is None:
        inferred = next((key for key, value in kinds.items() if value == view.get("kind")), None)
        if inferred is None:
            raise ViewSelectionError("missing scientific parameter view: choose linear or scaled")
        params["view"] = inferred
    if kind and view and view.get("kind") != kind:
        raise ViewSelectionError("声明的 view 与生产者输入视图不一致")
    if source_paths is not None:
        source_paths.append(str(source))
        if metadata_path:
            source_paths.append(str(metadata_path))
    metadata_binding = _metadata(metadata_path) if metadata_path else None
    metadata_samples, labels, roles = metadata_binding or (None, None, {})
    if matrix_input is not None:
        before = source.stat()
    frame, samples = normalize_feature_table(
        read_table(source), require_coordinates=False, metadata_ids=metadata_samples,
        view_ids=view.get("sample_ids", []) if view else None, roles=roles,
        allow_missing_blanks=True, audit=matrix_input,
    )
    features = frame["feature_id"].astype(str).tolist()
    if "feature_namespace" in frame:
        namespaces = frame["feature_namespace"].dropna().astype(str).unique().tolist()
        if len(namespaces) != 1:
            raise ValueError("矩阵 CSV feature_namespace 不唯一")
        _same_or_set(params, "feature_namespace", namespaces[0])
    if view:
        if view.get("feature_ids") != features:
            raise ValueError("生产者视图 feature_ids 与实际 CSV 不一致")
        if view.get("feature_namespace"):
            _same_or_set(params, "feature_namespace", view["feature_namespace"])
        if view.get("contrast_id"):
            if view.get("kind") in {"preprocessing_linear", "preprocessing_model"}:
                # Preprocessing lineage does not own the downstream comparison.
                params.setdefault("contrast_id", view["contrast_id"])
            else:
                _same_or_set(params, "contrast_id", view["contrast_id"])
    if not params.get("feature_namespace"):
        raise ValueError("矩阵输入缺少显式 feature_namespace 或可信生产者声明")
    _same_or_set(params, "feature_ids", features)
    _same_or_set(params, "sample_ids", samples)
    if metadata_binding:
        by_sample = dict(zip(metadata_samples, labels))
        if binding.get("requires_rows"):
            group_parameters = _contract(binding.get("tool_name")).get("group_parameters")
            unknown = [s for s in samples if roles.get(s) is None]
            if unknown:
                raise ValueError(f"分组统计无法确定样本角色: {unknown}")
            selected = [sample for sample in samples if roles.get(sample) == "sample"]
            if not selected:
                raise ValueError("分组统计在排除 QC/blank 后没有生物样本")
            if group_parameters:
                observed = sorted({by_sample[sample] for sample in selected})
                group1, group2 = (params.get(key) for key in group_parameters)
                if (group1 is None) != (group2 is None):
                    raise GroupSelectionError(f"group1 与 group2 必须同时给出或同时缺省，可选组 {observed}")
                if group1 is not None:
                    groups = (str(group1), str(group2))
                    if groups[0] == groups[1]:
                        raise GroupSelectionError(f"group1 与 group2 不能相同，可选组 {observed}")
                    missing = [group for group in groups if group not in observed]
                    if missing:
                        raise GroupSelectionError(f"请求的组 {missing} 不在生物样本分组中，可选组 {observed}")
                    selected = [sample for sample in selected if by_sample[sample] in groups]
            record_sample_selection(matrix_input, selected, roles)
            samples = selected
            params["sample_ids"] = list(samples)
        labels = [by_sample[sample] for sample in samples]
        if binding.get("requires_rows") or "rows" in params:
            _same_or_set(params, "rows", labels)
    if binding.get("requires_rows") and "rows" not in params:
        raise ValueError("分组检验需要显式 rows 或绑定 metadata")
    if matrix_input is not None:
        digest = table_sha256(source)
        after = source.stat()
        if before.st_ino != after.st_ino or before.st_mtime_ns != after.st_mtime_ns or before.st_size != after.st_size:
            raise ValueError("读取期间矩阵文件发生变化")
        matrix_input.update(path=str(source.resolve()), sha256=digest,
                            kind=view.get("kind"), view_id=view.get("view_id"))
    params[name] = {"columns": features, "rows": frame[samples].to_numpy().T.tolist()}
    return params


def prepare_module_outputs(tool_name: str, params: dict, schema: dict) -> dict:
    """Choose only deterministic output filenames, leaving scientific parameters intact."""
    out = dict(params)
    for name, filename in _contract(tool_name).get("output_filenames", {}).items():
        if name in schema:
            if out.get(name) not in (None, filename):
                raise ValueError(f"不能覆盖执行器托管的输出文件名 {name}")
            out[name] = filename
    return out


def snapshot_output_files(output_dir: str) -> dict[str, str]:
    root = Path(output_dir).resolve()
    files = {}
    for path in root.rglob("*"):
        if path.is_symlink() and not path.resolve().is_relative_to(root):
            raise ValueError(f"输出链接越过执行器目录: {path}")
        if path.is_file():
            files[str(path.resolve())] = table_sha256(path)
    return files


def producer_errors(value: Any) -> list[str]:
    errors = []
    if isinstance(value, dict):
        if "status" in value and str(value["status"]).lower() in {
            "blocked", "failed", "failure", "error", "unknown", "not_applicable", "unavailable",
        }:
            errors.append(f"生产者状态 {value['status']}: {value.get('reason') or value.get('failure') or ''}")
        if value.get("success") is False:
            errors.append("生产者 success=false")
        if value.get("errors"):
            errors.append(f"生产者错误: {value['errors']}")
        if value.get("type") == "table" and "status" in value.get("columns", []):
            pos = value["columns"].index("status")
            for row in value.get("rows", []):
                errors.extend(producer_errors({"status": row[pos]}))
    return errors


def normalize_callable_result(payload: dict, *, output_dir: str, before: dict[str, str]) -> dict:
    """Publish actual Python results to the existing file/QC protocol without masking failure."""
    if payload.get("execution_kind") != "python_callable":
        return payload
    result = payload.get("result")
    if result is None or (isinstance(result, (dict, list, str)) and not result):
        raise ValueError("python_callable 缺少真实 result")
    root = Path(output_dir).resolve()
    if not root.is_dir():
        raise ValueError("python_callable 缺少执行器分配的输出目录")
    errors = producer_errors(payload) + producer_errors(result)
    contract = _contract(payload.get("tool"))
    primary_result = contract.get("primary_result")
    primary_key = "result_" + (primary_result or "").replace(".", "_")
    primary_candidate = None
    summaries = {}
    def new_path(filename):
        path = root / filename
        if path.exists() or path.is_symlink():
            raise ValueError(f"拒绝覆盖已有输出: {path}")
        return path
    def visit(value, key="result"):
        nonlocal primary_candidate
        is_primary = primary_result and key in {primary_key, primary_key + "_table"}
        if isinstance(value, dict):
            if value.get("type") == "table":
                errors.extend(producer_errors(value))
                columns, rows = value.get("columns"), value.get("rows")
                if not isinstance(columns, list) or not isinstance(rows, list):
                    raise ValueError("生产者表格缺少 columns/rows")
                if len(set(columns)) != len(columns) or any(len(row) != len(columns) for row in rows):
                    raise ValueError("生产者表格形状或列身份非法")
                index = value.get("index")
                index_name = value.get("index_name")
                # A named index carries identity. Unnamed default RangeIndex is redundant.
                meaningful_index = index is not None and (index_name is not None or index != [str(i) for i in range(len(rows))])
                if meaningful_index:
                    index_name = index_name or "index"
                    if len(index) != len(rows) or index_name in columns:
                        raise ValueError("生产者表格 index 身份冲突")
                    columns = [index_name, *columns]
                    rows = [[label, *row] for label, row in zip(index, rows)]
                path = new_path(re.sub(r"[^A-Za-z0-9_.-]", "_", key) + ".csv")
                with path.open("x", encoding="utf-8", newline="") as handle:
                    writer = csv.writer(handle)
                    writer.writerow(columns)
                    writer.writerows(rows)
                if is_primary:
                    primary_candidate = path
                return
            if value.get("csv_path"):
                path = Path(value["csv_path"])
                candidates = {path.resolve()} if path.is_absolute() else {path.resolve(), (root / path).resolve()}
                matches = [candidate for candidate in candidates
                           if candidate.is_relative_to(root) and candidate.is_file()]
                if len(matches) != 1:
                    raise ValueError(f"生产者 csv_path 不存在、歧义或越过输出目录: {path}")
                resolved = matches[0]
                if is_primary:
                    primary_candidate = resolved
                if value.get("sha256") and table_sha256(resolved) != value["sha256"]:
                    raise ValueError(f"生产者输出哈希不一致: {path}")
                if value.get("size_bytes") is not None and value["size_bytes"] != resolved.stat().st_size:
                    raise ValueError(f"生产者输出大小不一致: {path}")
                if str(resolved) in before:
                    raise ValueError(f"生产者引用已有输出: {path}")
                frame = read_table(resolved)
                if value.get("rows") is not None and len(frame) != value["rows"]:
                    raise ValueError(f"生产者输出行数不一致: {path}")
                status_columns = [column for column in frame if column_key(column) == "status"]
                for column in status_columns:
                    for status in frame[column]:
                        errors.extend(producer_errors({"status": status}))
            for name, item in value.items():
                if isinstance(item, (dict, list)):
                    visit(item, f"{key}_{name}")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, (dict, list)):
                    visit(item, f"{key}_{index}")
    visit(result)
    declared_views = contract.get("result_views")
    if declared_views:
        audit = result.get("audit") if isinstance(result, dict) else None
        if not isinstance(audit, dict) or not isinstance(audit.get("outputs"), dict):
            raise ValueError("缺少真实主产物审计")
        field = primary_result.split(".")[-1]
        primary_candidate = Path(audit["outputs"].get(field) or "").resolve()
        if (not primary_candidate.is_file() or primary_candidate.parent != root
                or Path(audit.get("output_dir") or "").resolve() != root):
            raise ValueError(f"{field} 主产物缺失或越过输出目录")
        views = result.get("feature_views") or []
        if not isinstance(views, list) or not all(isinstance(v, dict) for v in views) or len(views) != len(declared_views):
            raise ValueError("缺少完整的统计表用途记录")
        published_tables = set()
        for label, kind in declared_views.items():
            matches = [v for v in views if v.get("kind") == kind]
            if len(matches) != 1:
                raise ValueError(f"缺少唯一用途记录 {kind}")
            view = matches[0]
            table = Path(view.get("path") or "").resolve()
            if (not table.is_file() or table.parent != root or str(table) in before
                    or table != Path(audit["outputs"].get(label) or "").resolve()
                    or view.get("sample_ids") != audit.get("comparison_samples")
                    or view.get("contrast_id") != audit.get("contrast_id")
                    or (view.get("feature_namespace") or "") != (audit.get("feature_namespace") or "")):
                raise ValueError(f"{kind} 产物与本次比较或来源不一致")
            if table in published_tables:
                raise ValueError("全量表与入选表必须分别发布")
            published_tables.add(table)
            frame = read_table(table)
            summaries[table.name] = {"row_count": len(frame), "columns": frame.columns.tolist()}
            if ("feature_id" not in frame or frame.feature_id.duplicated().any()
                    or frame.feature_id.tolist() != view.get("feature_ids")
                    or ("feature_namespace" in frame and
                        not frame.feature_namespace.eq(view.get("feature_namespace")).all())):
                raise ValueError(f"{kind} 特征与发布记录不一致")
    if primary_result and primary_candidate is None:
        raise ValueError(f"缺少真实主产物 {primary_result}")
    # The full payload is the audit, including actual arrays/scalars and original path/hash claims.
    raw_path = new_path("python_callable_result.json")
    with raw_path.open("x", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, allow_nan=False, indent=2)
    after = snapshot_output_files(str(root))
    for path, digest in before.items():
        if after.get(path) != digest:
            raise ValueError(f"生产者修改已有输出: {path}")
    if primary_candidate is not None and str(primary_candidate) not in set(after) - set(before):
        raise ValueError("主产物未由本次执行真实发布")
    files, summary_contents = [], {}
    for filename in sorted(set(after) - set(before)):
        path = Path(filename)
        if not path.is_relative_to(root):
            raise ValueError(f"输出链接越过执行器目录: {path}")
        size = path.stat().st_size
        files.append({"path": str(path), "directory": str(root), "relative_path": str(path.relative_to(root)),
                      "size_bytes": size, "sha256": after[filename]})
        if path.suffix.lower() == ".csv" and str(path.relative_to(root)) not in summaries:
            frame = read_table(path)
            summaries[str(path.relative_to(root))] = {
                "row_count": len(frame), "columns": frame.columns.tolist(),
            }
    if isinstance(result, dict):
        summary_contents = {key: value for key, value in (result.get("summaries") or {}).items()
                            if key.endswith(".txt") and isinstance(value, str)}
    structured = {**payload, "success": not errors, "files_created": files,
                  "total_files": len(files), "total_size_bytes": sum(f["size_bytes"] for f in files),
                  "csv_summaries": summaries, "summary_contents": summary_contents, "metrics": {},
                  "warnings": payload.get("warnings", []), "errors": errors}
    if primary_candidate is not None:
        structured["primary_artifact"] = str(primary_candidate)
    if isinstance(result, dict):
        if primary_candidate and result.get("primary_artifact") and (
                root / result["primary_artifact"]).resolve() != primary_candidate:
            raise ValueError("主产物声明与实际结果不一致")
        for name in ("feature_views", "primary_artifact", "preprocessing_leakage", "contrast_id"):
            if name in result:
                structured[name] = result[name]
    return structured
