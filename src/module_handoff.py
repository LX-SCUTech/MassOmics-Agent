"""Executor boundary for file-backed module inputs and Python-callable results.

This module changes representation only. Scientific values, view choices and
producer failure states retain their declared meaning.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from src.artifact_manifest import ARTIFACT_URI_PREFIX
from src.table_contracts import column_key, normalize_feature_table, read_table, sample_name

COLLECTION_INPUTS = {"table", "data", "labels", "candidates"}
MATRIX_DERIVED_PARAMETERS = {"feature_ids", "sample_ids", "rows", "feature_namespace"}
_OUTPUT_PARAMETERS = {
    "identification_annotation_consensus": {"candidates_csv": "result_candidates_long.csv"},
    "statistics_univariate_two_group": {"outputs_csv": "differential_feature_table.csv"},
    "statistics_univariate_multi_group": {"outputs_csv": "differential_feature_table.csv"},
    "statistics_unsupervised_pca": {"scores_csv": "scores.csv", "loadings_csv": "loadings.csv"},
    "statistics_unsupervised_hca": {"linkage_csv": "linkage.csv", "labels_csv": "labels.csv"},
    "statistics_validation_subject_permutation": {"result_csv": "permutation_design.csv"},
    "statistics_longitudinal_two_factor_anova": {"outputs_csv": "anova.csv"},
    "statistics_longitudinal_mixed_effects": {"outputs_csv": "mixed_effects.csv"},
}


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
    return {"output_dir", "metadata_csv", primary} | file_input_parameters(entry, tool_info, parameters)


def _table_evidence(files):
    """Read only registered table headers, without inferring completeness from filenames."""
    evidence = []
    for file in files:
        path = Path(file["path"])
        if file.get("missing") or path.suffix.lower() not in {".csv", ".tsv"} or not path.is_file():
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


def input_candidates(entry, params, extra, manifest):
    """Only offer declared upstream aliases backed by a live manifest record."""
    from src.massomics_adapter import select_artifact_source
    from src.tool_catalog import dispatch_selection_error
    from src.type_planner import effective_entry

    pending = extra.get("pending_dispatch")
    planned = extra.get("ambiguous_inputs", {})
    if not pending and not planned:
        return {}
    if pending and dispatch_selection_error(entry, params):
        return {}
    route = effective_entry(entry, params)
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
    choices = {}
    for endpoint in [route["primary_input"], *route.get("additional_inputs", [])]:
        name = endpoint["parameter"]
        if name == "metadata_csv" or not (pending or name in planned):
            continue
        if any(params.get(k) != v for k, v in endpoint.get("when", {}).items()):
            continue
        refs = list(records) if pending else [item["reference"] for item in planned[name]]
        matches = {}
        one = select_artifact_source(endpoint, refs, types, required=False, ambiguous=matches)
        if name in matches or name in planned:
            choices[name] = [records[r] for r in matches.get(name, [one] if one else [])
                             if records[r]["file_count"]]
    return choices


def check_input_sources(choices, selection):
    allowed = {k: [item["reference"] for item in rows] for k, rows in choices.items()}
    if (not isinstance(selection, dict) or selection.keys() != allowed.keys()
            or any(selection[k] not in refs for k, refs in allowed.items())):
        raise ValueError(f"必须在 input_sources 中逐端口选择已登记的 artifact:// 引用，合法候选 {allowed}")


def bind_dispatch_inputs(entry, params, sources, manifest, metadata_path, schema, *,
                         order_only=(), warnings=None, input_sources=None):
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
    selection = input_sources or {}
    for endpoint in endpoints:
        name = endpoint["parameter"]
        if name == "metadata_csv":
            continue
        required = endpoint is primary or name in selected["required_parameters"]
        if endpoint is primary and len(sources) == 1 and not sources[0].startswith(ARTIFACT_URI_PREFIX):
            source = sources[0]
        else:
            candidates = remaining if name.startswith("parameters.") else sources
            source = select_artifact_source(endpoint, candidates, output_types, required=required,
                                            ambiguous=alternatives)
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
    if set(selection) - alternatives.keys():
        raise ValueError("input_sources cannot override unambiguous inputs")
    unused = remaining.intersection(set(order_only).union(*alternatives.values()))
    if unused and warnings is not None:
        warnings.append(f"当前路由未消费顺序依赖 {sorted(unused)}")
    if remaining - unused:
        raise ValueError(f"Unbound dispatch inputs: {sorted(remaining - unused)}")
    if bound.get("input_mgf") and bound.get("input_feature_table") and manifest is not None:
        from src.artifact_manifest import ArtifactManifest
        if isinstance(manifest, ArtifactManifest):
            manifest.verify_feature_pair(bound["input_mgf"], bound["input_feature_table"])
    if metadata_path and "metadata_csv" in schema:
        bound["metadata_csv"] = metadata_path
    if metadata_path and "metadata_csv" in selected.get("resource_parameters", []):
        bound["parameters"] = {**(bound.get("parameters") or {}), "metadata_csv": metadata_path}
    return bound


def _same_or_set(params: dict, key: str, actual: Any) -> None:
    if key in params and params[key] != actual:
        if key == "sample_ids" and set(params[key] or []) == set(actual or []):
            params[key] = actual
            return
        if key == "sample_ids":
            declared, bound = set(params[key] or []), set(actual or [])
            raise ValueError(
                "声明的 sample_ids 与绑定输入样本集合不一致；"
                f"声明独有={sorted(declared - bound)}，CSV 独有={sorted(bound - declared)}；"
                "样本顺序差异会按 metadata 顺序规范化，集合差异不能规范化。"
            )
        raise ValueError(f"声明的 {key} 与绑定输入不一致")
    params[key] = actual


def _metadata(path: str) -> tuple[list[str], list[str]]:
    # read_table validates duplicate headers; strings preserve group labels such as 01.
    frame = read_table(path)
    with open(path, encoding="utf-8-sig", newline="") as stream:
        header = stream.readline()
    delimiter = max((",", "\t", ";"), key=lambda sep: len(next(csv.reader([header], delimiter=sep))))
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter=delimiter)
        reader.fieldnames = [str(name).strip().lstrip("\ufeff") for name in (reader.fieldnames or [])]
        records = list(reader)
    sample_columns = [c for c in frame if column_key(c) in {"sample", "sample_id", "sample_name"}]
    group_columns = [c for c in frame if column_key(c) in {"group", "class", "condition"}]
    if len(sample_columns) != 1 or len(group_columns) != 1:
        raise ValueError("metadata 必须含唯一的 Sample 和 Group 字段")
    samples = [sample_name(row[sample_columns[0]]) for row in records]
    labels = [str(row[group_columns[0]] or "").strip() for row in records]
    if not samples or any(not item for item in samples + labels) or len(set(samples)) != len(samples):
        raise ValueError("metadata 样本或分组缺失，或样本身份重复")
    return samples, labels


def _metadata_roles(path: str) -> dict[str, str | None]:
    from src.metadata_roles import resolve_metadata_roles

    metadata = read_table(path)
    roles, sample_column, _ = resolve_metadata_roles(metadata, [])
    if roles is None:
        raise ValueError("分组统计需要 metadata 明确声明 sample/qc/blank 角色")
    return roles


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
    from src.measurement_provenance import load_feature_views
    return path, load_feature_views(str(path if path.is_dir() else path.parent))


class GroupSelectionError(ValueError):
    """A model-selected comparison does not match the observed groups."""


class ViewSelectionError(ValueError):
    """The selected scientific view can be corrected without changing input identity."""


def materialize_module_input(binding: dict, parameters: dict, *, manifest=None, metadata_path="") -> dict:
    """Bind real tables/labels before schema validation; never impute or transform."""
    params = dict(parameters)
    name = binding["parameter"]
    source, views = _bound_source(binding["source"], manifest)
    if name == "labels":
        if not source.is_file():
            raise ValueError("labels 输入必须明确绑定样本分组 CSV")
        samples, labels = _metadata(str(source))
        _same_or_set(params, "samples", samples)
        _same_or_set(params, "labels", labels)
        return params
    if name in {"data", "candidates"}:
        if not source.is_file():
            raise ValueError(f"{name} 输入必须明确绑定长表 CSV")
        frame = read_table(source)
        params[name] = {"columns": frame.columns.tolist(), "rows": frame.values.tolist()}
        return params
    if name != "table":
        raise ValueError(f"未知集合输入: {name}")
    requested_view = params.get("view")
    if requested_view is None and params.get("linear_view") is True:
        requested_view = "linear"
    if requested_view is None and binding.get("tool_name") in {
        "statistics_univariate_two_group", "statistics_univariate_multi_group",
    }:
        requested_view = "linear"
    kind = {"linear": "preprocessing_linear", "scaled": "preprocessing_model"}.get(requested_view)
    if source.is_dir():
        candidates = [v for v in views if kind and v.get("kind") == kind]
        if len(candidates) != 1:
            raise ViewSelectionError("矩阵目录需要唯一的显式 view；请绑定明确的输入 CSV")
        selected = Path(candidates[0]["path"])
        if not selected.resolve().is_relative_to(source.resolve()):
            raise ValueError("生产者视图越过绑定输入目录")
        source = selected
    if not source.is_file():
        raise ValueError(f"绑定的矩阵文件不存在: {source}")
    matching = [v for v in views if Path(v.get("path") or ".").resolve() == source.resolve()]
    if len(matching) > 1:
        raise ValueError("输入文件对应多个生产者视图，无法确定身份")
    view = matching[0] if matching else {}
    if kind and view and view.get("kind") != kind:
        raise ViewSelectionError("声明的 view 与生产者输入视图不一致")
    metadata_binding = None
    if metadata_path:
        metadata_binding = _metadata(metadata_path)
    explicit_samples = metadata_binding[0] if metadata_binding else view.get("sample_ids")
    frame, samples = normalize_feature_table(
        read_table(source), require_coordinates=False, sample_names=explicit_samples,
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
        view_samples = list(view.get("sample_ids") or [])
        if view_samples != samples:
            roles = {}
            if metadata_path:
                from src.metadata_roles import resolve_metadata_roles
                roles, _sample_column, _role_column = resolve_metadata_roles(read_table(metadata_path), [])
                roles = roles or {}
            comparable_view = [sample for sample in view_samples if roles.get(sample) != "blank"]
            comparable_csv = [sample for sample in samples if roles.get(sample) != "blank"]
            if set(comparable_view) != set(comparable_csv):
                view_set, csv_set = set(comparable_view), set(comparable_csv)
                raise ValueError(
                    "生产者视图 sample_ids 与实际 CSV 样本集合不一致；"
                    f"视图独有={sorted(view_set - csv_set)}，CSV 独有={sorted(csv_set - view_set)}；"
                    f"顺序差异={view_samples != samples}，metadata blank 已排除后比较。"
                )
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
        metadata_samples, labels = metadata_binding
        from src.metadata_roles import resolve_metadata_roles

        roles, _sample_column, _role_column = resolve_metadata_roles(read_table(metadata_path), [])
        roles = roles or {}
        nonblank_metadata = {sample for sample in metadata_samples if roles.get(sample) != "blank"}
        nonblank_samples = {sample for sample in samples if roles.get(sample) != "blank"}
        if nonblank_metadata != nonblank_samples or not set(samples).issubset(set(metadata_samples)):
            raise ValueError("metadata 与矩阵的样本集合不一致")
        by_sample = dict(zip(metadata_samples, labels))
        if binding.get("tool_name") in {"statistics_univariate_two_group", "statistics_univariate_multi_group"}:
            if not roles:
                roles = _metadata_roles(metadata_path)
            selected = [sample for sample in samples if roles.get(sample) == "sample"]
            if not selected:
                raise ValueError("分组统计在排除 QC/blank 后没有生物样本")
            if binding.get("tool_name") == "statistics_univariate_two_group":
                observed = sorted({by_sample[sample] for sample in selected})
                group1, group2 = params.get("group1"), params.get("group2")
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
            frame = frame[[*([c for c in frame.columns if c not in samples]), *selected]]
            samples = selected
            params["sample_ids"] = list(samples)
        labels = [by_sample[sample] for sample in samples]
        if binding.get("requires_rows") or "rows" in params:
            _same_or_set(params, "rows", labels)
    if binding.get("requires_rows") and "rows" not in params:
        raise ValueError("分组检验需要显式 rows 或绑定 metadata")
    params[name] = {"columns": features, "rows": frame[samples].to_numpy().T.tolist()}
    return params


def prepare_module_outputs(tool_name: str, params: dict, schema: dict) -> dict:
    """Choose only deterministic output filenames, leaving scientific parameters intact."""
    out = dict(params)
    for name, filename in _OUTPUT_PARAMETERS.get(tool_name, {}).items():
        if name in schema and out.get(name) is None:
            out[name] = filename
    return out


def snapshot_output_files(output_dir: str) -> dict[str, str]:
    root = Path(output_dir).resolve()
    files = {}
    for path in root.rglob("*"):
        if path.is_symlink() and not path.resolve().is_relative_to(root):
            raise ValueError(f"输出链接越过执行器目录: {path}")
        if path.is_file():
            files[str(path.resolve())] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def _producer_errors(value: Any) -> list[str]:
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
                errors.extend(_producer_errors({"status": row[pos]}))
        for item in value.values():
            if isinstance(item, (dict, list)):
                errors.extend(_producer_errors(item))
    elif isinstance(value, list):
        for item in value:
            errors.extend(_producer_errors(item))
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
    errors = _producer_errors(payload)
    consensus = payload.get("tool") == "identification_annotation_consensus"
    primary_candidate = None
    def new_path(filename):
        path = root / filename
        if path.exists() or path.is_symlink():
            raise ValueError(f"拒绝覆盖已有输出: {path}")
        return path
    def visit(value, key="result"):
        nonlocal primary_candidate
        primary_key = consensus and key in {"result_candidates_long", "result_candidates_long_table"}
        if isinstance(value, dict):
            if value.get("type") == "table":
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
                if primary_key:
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
                if primary_key:
                    primary_candidate = resolved
                if value.get("sha256") and hashlib.sha256(resolved.read_bytes()).hexdigest() != value["sha256"]:
                    raise ValueError(f"生产者输出哈希不一致: {path}")
                frame = read_table(resolved)
                status_columns = [column for column in frame if column_key(column) == "status"]
                for column in status_columns:
                    for status in frame[column]:
                        errors.extend(_producer_errors({"status": status}))
            for name, item in value.items():
                if isinstance(item, (dict, list)):
                    visit(item, f"{key}_{name}")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, (dict, list)):
                    visit(item, f"{key}_{index}")
    visit(result)
    if consensus and primary_candidate is None:
        raise ValueError("consensus 缺少真实 candidates_long 主产物")
    differential = payload.get("tool") == "statistics_differential_selection"
    if differential:
        audit = result.get("audit") if isinstance(result, dict) else None
        if not isinstance(audit, dict) or not isinstance(audit.get("outputs"), dict):
            raise ValueError("差异筛选缺少真实主产物审计")
        primary_candidate = (root / "differential_selection_selected.csv").resolve()
        declared = audit["outputs"].get("selected")
        if (not declared or Path(declared).resolve() != primary_candidate
                or primary_candidate.parent != root or not primary_candidate.is_file()
                or Path(audit.get("output_dir") or "").resolve() != root):
            raise ValueError("差异筛选 selected 主产物缺失或越过输出目录")
    # The full payload is the audit, including actual arrays/scalars and original path/hash claims.
    raw_path = new_path("python_callable_result.json")
    with raw_path.open("x", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, allow_nan=False, indent=2)
    after = snapshot_output_files(str(root))
    for path, digest in before.items():
        if after.get(path) != digest:
            raise ValueError(f"生产者修改已有输出: {path}")
    if differential and str(primary_candidate) not in set(after) - set(before):
        raise ValueError("差异筛选 selected 主产物未由本次执行真实发布")
    files, summaries, summary_contents = [], {}, {}
    for filename in sorted(set(after) - set(before)):
        path = Path(filename)
        if not path.is_relative_to(root):
            raise ValueError(f"输出链接越过执行器目录: {path}")
        size = path.stat().st_size
        files.append({"path": str(path), "directory": str(root), "relative_path": str(path.relative_to(root)),
                      "size_bytes": size, "sha256": after[filename]})
        if (path.parent == root and size > 0 and (payload.get("tool"), path.name) in {
                ("pathway_enrichment_mummichog", "enrichment_analysis_mummichog_summary.txt"),
                ("pathway_enrichment_gsea", "enrichment_analysis_gsea_summary.txt")}):
            with path.open(encoding="utf-8", errors="replace") as handle:
                summary_contents[path.name] = handle.read(3000)
        if path.suffix.lower() == ".csv":
            frame = read_table(path)
            summaries[str(path.relative_to(root))] = {
                "row_count": len(frame), "columns": frame.columns.tolist(),
            }
    structured = {**payload, "success": not errors, "files_created": files,
                  "total_files": len(files), "total_size_bytes": sum(f["size_bytes"] for f in files),
                  "csv_summaries": summaries, "summary_contents": summary_contents, "metrics": {},
                  "warnings": [], "errors": errors}
    if primary_candidate is not None:
        structured["primary_artifact"] = str(primary_candidate)
    if isinstance(result, dict):
        for name in ("feature_views", "primary_artifact", "preprocessing_leakage", "contrast_id"):
            if name in result:
                structured[name] = result[name]
    return structured
