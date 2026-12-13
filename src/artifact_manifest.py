"""Logical artifact references for MassOmics-to-MOA execution."""

from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.result_tables import ANNOTATION_NAMES, DIFFERENTIAL_NAMES, FULL_STATISTICS_NAMES
from src.tools._artifact_resolve import FEATURE_TABLE_CANDIDATES, complete_feature_views, csv_has_mz_rt

ARTIFACT_URI_PREFIX = "artifact://"


def _file_identity(path: str) -> dict[str, Any]:
    """Cheap input identity for reuse checks: stat only, never file content.

    Hashing a large RAW file on every replan would be prohibitively expensive;
    the same staged run only needs a stable identity to prove it is reusing the
    same input. Files use size+mtime_ns, directories use their resolved path.
    """
    try:
        stat = os.stat(path)
    except OSError:
        return {"path": os.path.abspath(str(path)), "missing": True}
    if os.path.isdir(path):
        return {"path": os.path.abspath(str(path)), "directory": True}
    return {
        "path": os.path.abspath(str(path)),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def is_valid_mgf(path: str) -> bool:
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return False
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            content = handle.read(262144)
    except OSError:
        return False
    return bool(
        "BEGIN IONS" in content
        and "PEPMASS=" in content
        and re.search(r"(?m)^\s*\d+(?:\.\d+)?\s+[\d.eE+-]+\s*$", content)
    )

_PARAMETER_FILE_PREFERENCES: dict[str, tuple[str, ...]] = {
    "statistics_csv": FULL_STATISTICS_NAMES,
    "candidate_csv": ("annotation_candidates.csv",),
    "differential_csv": (*DIFFERENTIAL_NAMES, *FULL_STATISTICS_NAMES, "statistical_analysis_dl_result.csv"),
    "input_mgf": ("differential_spectra.mgf", "spectra.mgf", "all_spectra.mgf"),
    "input_feature_table": FEATURE_TABLE_CANDIDATES,
    "feature_table": FEATURE_TABLE_CANDIDATES,
    "network_edges_csv": ("enhanced_edges.csv", "fbmn_edges.csv", "network_edges.csv", "edges.csv"),
    "network_nodes_csv": ("enhanced_nodes.csv", "fbmn_nodes.csv", "network_nodes.csv", "nodes.csv"),
    "annotation_csv": (*ANNOTATION_NAMES, "differential_feature_table.csv"),
    # Five-module roles (§5.4): the declared producer names, not a second registry.
    "annotation_candidates_csv": ("annotation_candidates.csv",),
    "pathway_result_csv": ("pathway_enrichment_result.csv",),
    "linear_view_csv": ("feature_table_linear.csv",),
    "model_view_csv": ("feature_table_model.csv",),
}

#: Optional five-module annotations appended to ``ArtifactRecord`` (§5.1).
#: Empty string means "not declared" — old v1/v2 artifacts simply lack them.
ARTIFACT_ANNOTATION_FIELDS: tuple[str, ...] = (
    "module",
    "submodule",
    "contrast_id",
    "attempt_id",
    "preprocessing_leakage",
)


def compact_manifest_payload(payload: dict[str, Any], root: str | os.PathLike[str]) -> dict[str, Any]:
    """Remove repeated identity arrays from the persisted run-level summary."""
    base = Path(root).resolve()
    compact = {**payload, "artifacts": [dict(item) for item in payload.get("artifacts", [])]}
    for item in compact["artifacts"]:
        output_dir = Path(str(item.get("output_dir") or ""))
        audit = next((output_dir / name for name in
                      ("method_audit.json", "preprocessing_method_audit.json")
                      if (output_dir / name).is_file()), None)
        if audit:
            item["method_audit_path"] = os.path.relpath(audit.resolve(), base)
            item.pop("method_audit", None)
        if isinstance(item.get("feature_views"), list):
            summaries = []
            for raw_view in item["feature_views"]:
                view = dict(raw_view)
                view["feature_count"] = len(view.pop("feature_ids", []) or [])
                view["sample_count"] = len(view.pop("sample_ids", []) or [])
                view.pop("method_audit", None)
                for key in ("feature_ids_path", "measurement_state_path", "processing_audit_path"):
                    raw_path = view.get(key)
                    if raw_path:
                        source_path = Path(str(raw_path))
                        view[key] = os.path.relpath(source_path.resolve(), base)
                source = Path(str(view.get("path") or "")).parent / "_provenance" / "feature_views.json"
                if source.is_file():
                    view["provenance_path"] = os.path.relpath(source.resolve(), base)
                summaries.append(view)
            item["feature_views"] = summaries
    views = []
    for raw in payload.get("feature_views") or []:
        view = dict(raw)
        ids, samples = view.pop("feature_ids", []), view.pop("sample_ids", [])
        view["feature_count"] = len(ids or [])
        view["sample_count"] = len(samples or [])
        for key in ("feature_ids_path", "measurement_state_path", "processing_audit_path"):
            raw_path = view.get(key)
            if raw_path:
                view[key] = os.path.relpath(Path(str(raw_path)).resolve(), base)
        output_dir = Path(str(view.get("path") or "")).parent
        provenance = output_dir / "_provenance" / "feature_views.json"
        if provenance.is_file():
            view["provenance_path"] = os.path.relpath(provenance.resolve(), base)
        views.append(view)
    if "feature_views" in payload:
        compact["feature_views"] = views
    return compact


@dataclass
class ArtifactRecord:
    logical_name: str
    producer_stage: str
    tool_name: str
    output_dir: str
    files: list[str] = field(default_factory=list)
    primary_artifact: str = ""
    #: D2 feature views (view_id/kind/feature_namespace/sample_ids/...) for this output.
    feature_views: list[dict[str, Any]] = field(default_factory=list)
    #: Five-module annotations (contract §5.1). ``""`` = unannotated (legacy).
    module: str = ""                       # 01..05; "" = not declared
    submodule: str = ""                    # e.g. "statistics/validation"
    contrast_id: str = ""                  # distinguishes multiple comparisons
    attempt_id: str = ""                   # execution attempt; reruns do not overwrite
    preprocessing_leakage: str = ""        # passed through from 02/03
    artifact_types: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "logical_name": self.logical_name,
            "producer_stage": self.producer_stage,
            "tool_name": self.tool_name,
            "output_dir": self.output_dir,
            "files": list(self.files),
        }
        if self.feature_views:
            payload["feature_views"] = [dict(view) for view in self.feature_views]
        if self.artifact_types:
            payload["artifact_types"] = list(self.artifact_types)
        if self.primary_artifact:
            payload["primary_artifact"] = self.primary_artifact
        # Readers use the fields when present and ignore them when absent.
        for name in ARTIFACT_ANNOTATION_FIELDS:
            if getattr(self, name):
                payload[name] = getattr(self, name)
        return payload


def _feature_ids(path):
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("特征表缺少唯一表头")
        ids = set()
        for row in reader:
            key = (row.get("feature_id") or "").strip()
            if not key or key in ids or None in row or None in row.values():
                raise ValueError("特征表身份重复、缺失或行宽不一致")
            ids.add(key)
    if not ids:
        raise ValueError("特征表为空")
    return ids


def _feature_file(files):
    tables = [path for path in files if Path(path).name in FEATURE_TABLE_CANDIDATES
              and Path(path).is_file() and csv_has_mz_rt(path)]
    if len(tables) != 1:
        raise ValueError(f"需要唯一的真实特征表，找到 {len(tables)} 个")
    return tables[0]


class ArtifactManifest:
    """Map planner-facing logical names to executor-owned physical outputs."""

    def __init__(self) -> None:
        self._records: dict[str, ArtifactRecord] = {}
        self._step_models: dict[int, list[dict[str, Any]]] = {}
        self._model_aliases: dict[str, int] = {}

    def register_step_model(self, number, model, *, aliases=()):
        models = self._step_models.setdefault(number, [])
        models[:] = [item for item in models if item["invocation_key"] != model["invocation_key"]]
        models.append(dict(model))
        for alias in aliases:
            self._model_aliases[alias] = number

    def model_choices(self, source):
        number = self._model_aliases.get(source.removeprefix(ARTIFACT_URI_PREFIX))
        return [{"step_number": number, "groups": row["groups"], "contrast_id": row["contrast_id"],
                 "reference": source, "model": ARTIFACT_URI_PREFIX + row["logical_name"]}
                for row in self._step_models.get(number, []) if row.get("logical_name")]

    def select_step_model(self, number, *, contrast_id, groups):
        matches = [model for model in self._step_models.get(number, [])
                   if model["contrast_id"] == contrast_id and model["groups"] == list(groups)]
        if len(matches) != 1:
            raise ValueError("VIP evidence requires exactly one matching supervised model")
        return matches[0]["output_dir"]

    def publish(
        self,
        logical_names: list[str],
        *,
        producer_stage: str,
        tool_name: str,
        output_dir: str,
        structured: dict[str, Any],
        module: str = "",
        submodule: str = "",
        contrast_id: str = "",
        attempt_id: str = "",
        preprocessing_leakage: str = "",
        parameters: dict[str, Any] | None = None,
    ) -> None:
        files = self._extract_files(structured, output_dir)
        feature_views = self._extract_feature_views(structured, output_dir)
        declared_primary = (structured.get("primary_artifact")
                            or (structured.get("metrics") or {}).get("primary_artifact"))
        primary = ""
        from src.tool_catalog import CATALOG_ENTRIES
        from src.type_planner import output_artifacts

        entry = next((item for item in CATALOG_ENTRIES if tool_name in item["mcp_tools"]), None)
        artifact_types = output_artifacts(entry, parameters) if entry else set()
        if "mgf_file" in artifact_types and not any(is_valid_mgf(path) for path in files if path.lower().endswith(".mgf")):
            artifact_types.remove("mgf_file")
        if "feature_table_directory" in artifact_types:
            try:
                _feature_ids(_feature_file(files))
            except (ValueError, OSError, csv.Error):
                pass  # This optional role requires an independently usable table.
            else:
                artifact_types.add("feature_table_csv")
        if declared_primary:
            primary = os.path.abspath(os.path.join(output_dir, str(declared_primary)))
            if primary not in files or not os.path.isfile(primary):
                raise ValueError(f"声明的 primary_artifact 未由该工具发布: {declared_primary}")
        for logical_name in logical_names:
            if logical_name in self._records:
                raise ValueError(f"逻辑产物重复发布: {logical_name}")
            self._records[logical_name] = ArtifactRecord(
                logical_name=logical_name,
                producer_stage=producer_stage,
                tool_name=tool_name,
                output_dir=output_dir,
                files=files,
                primary_artifact=primary,
                feature_views=[dict(view) for view in feature_views],
                module=str(module or ""),
                submodule=str(submodule or ""),
                contrast_id=str(contrast_id or ""),
                attempt_id=str(attempt_id or ""),
                preprocessing_leakage=str(preprocessing_leakage or ""),
                artifact_types=sorted(artifact_types),
            )

    def verify_feature_pair(self, spectra, table):
        first, second = (self._records.get(source.removeprefix(ARTIFACT_URI_PREFIX))
                         for source in (spectra, table))
        if not first or not second or (first.producer_stage, first.output_dir, first.tool_name) != (
                second.producer_stage, second.output_dir, second.tool_name):
            raise ValueError("MGF 与特征表必须来自同一生产者")
        ids = _feature_ids(self.resolve(table, "input_feature_table"))
        path = self.resolve(spectra, "input_mgf")
        with open(path, encoding="utf-8-sig") as stream:
            count = 0
            active = False
            title = None
            for line in stream:
                line = line.strip()
                if line == "BEGIN IONS":
                    if active:
                        raise ValueError("MGF 谱图块未结束")
                    active, title = True, None
                elif active and line.startswith("TITLE="):
                    if title is not None:
                        raise ValueError("MGF 谱图身份重复")
                    title = line.partition("=")[2].strip()
                elif line == "END IONS":
                    if not active or title not in ids:
                        raise ValueError(f"MGF 特征身份与特征表不一致 {title!r}")
                    count += 1
                    active = False
            if active or not count:
                raise ValueError("MGF 未包含完整谱图")

    def resolve(self, value: str, parameter: str) -> str:
        if not value.startswith(ARTIFACT_URI_PREFIX):
            return value
        logical_name = value[len(ARTIFACT_URI_PREFIX):]
        record = self._records.get(logical_name)
        if record is None:
            raise ValueError(f"逻辑产物尚未生成: {logical_name}")
        if parameter == "input_dir" or parameter.endswith("_input_dir") or parameter == "annotation_candidates_dir":
            if not os.path.isdir(record.output_dir):
                raise ValueError(f"逻辑产物 {logical_name} 的输出不是目录: {record.output_dir}")
            return record.output_dir

        if parameter == "input_feature_table" and "feature_table_csv" in record.artifact_types:
            return _feature_file(record.files)
        if record.primary_artifact and parameter in {"input_feature_table", "feature_table"}:
            if not os.path.isfile(record.primary_artifact):
                raise ValueError(f"声明的 primary_artifact 已不可读: {record.primary_artifact}")
            return record.primary_artifact

        preferred_names = _PARAMETER_FILE_PREFERENCES.get(parameter, ())
        for preferred_name in preferred_names:
            matches = [
                path for path in record.files
                if os.path.basename(path) == preferred_name
                and os.path.isfile(path)
                and (parameter != "input_mgf" or is_valid_mgf(path))
            ]
            if len(matches) > 1:
                raise ValueError(
                    f"逻辑产物 {logical_name} 无法唯一解析为参数 {parameter}，"
                    f"候选数: {len(matches)}"
                )
            if matches:
                return matches[0]

        basename = os.path.basename(logical_name)
        exact = [
            path for path in record.files
            if os.path.basename(path) == basename
            and os.path.isfile(path)
            and (parameter != "input_mgf" or is_valid_mgf(path))
        ]
        if len(exact) == 1:
            return exact[0]
        suffix = os.path.splitext(basename)[1].lower()
        same_suffix = [
            path for path in record.files
            if os.path.splitext(path)[1].lower() == suffix
            and os.path.isfile(path)
            and (parameter != "input_mgf" or is_valid_mgf(path))
        ]
        if suffix and len(same_suffix) == 1:
            return same_suffix[0]
        if parameter in {"input_feature_table", "feature_table"}:
            # Native MZmine names depend on its feature list and gap-filling
            # mode. Resolve only published quantitative tables, excluding the
            # paired-MS2 view when its exact complete sibling is present.
            tables = complete_feature_views(
                Path(path) for path in record.files
                if (path.lower().endswith(".csv") and os.path.isfile(path)
                    and Path(path).parent.resolve() == Path(record.output_dir).resolve()
                    and csv_has_mz_rt(path))
            )
            if len(tables) > 1:
                raise ValueError(
                    f"逻辑产物 {logical_name} 无法唯一解析为参数 {parameter}，"
                    f"候选数: {len(tables)}"
                )
            if tables:
                return str(tables[0])
        if parameter in {"input_feature_table", "differential_csv", "annotation_csv"}:
            csv_files = [
                path for path in record.files
                if os.path.splitext(path)[1].lower() == ".csv" and os.path.isfile(path)
            ]
            if len(csv_files) == 1:
                return csv_files[0]
        valid_files = [
            path for path in record.files
            if os.path.isfile(path) and (parameter != "input_mgf" or is_valid_mgf(path))
        ]
        if len(valid_files) == 1:
            return valid_files[0]
        if parameter == "input_mgf":
            raise ValueError(f"逻辑产物 {logical_name} 没有可读取的 MGF 文件")
        raise ValueError(
            f"逻辑产物 {logical_name} 无法唯一解析为参数 {parameter} 的文件，"
            f"候选数: {len(record.files)}"
        )

    def resolve_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        def resolve_value(value, parameter):
            if isinstance(value, str) and value.startswith(ARTIFACT_URI_PREFIX):
                logical = value[len(ARTIFACT_URI_PREFIX):]
                if parameter == "vip_input_dir" and logical in self._model_aliases:
                    inner = parameters.get("parameters") or parameters
                    return self.select_step_model(self._model_aliases[logical],
                        contrast_id=parameters.get("contrast_id", inner.get("contrast_id", "")),
                        groups=inner.get("comparison_groups", []))
                return self.resolve(value, parameter)
            if isinstance(value, dict):
                return {key: resolve_value(item, key) for key, item in value.items()}
            if isinstance(value, list):
                return [resolve_value(item, parameter) for item in value]
            return value

        return {key: resolve_value(value, key) for key, value in parameters.items()}

    def logical_names(self) -> list[str]:
        """Logical artifact names currently considered valid (publication order)."""
        return list(self._records)

    def invalidate(self, *, logical_names=None) -> list[dict[str, Any]]:
        """Drop references to outputs produced by invalidated upstream work.

        Only the live references are removed; the physical files stay on disk so
        the invalidated attempt's receipts/artifacts remain auditable. Returns
        the removed records for the replan trace.
        """
        names = {str(name) for name in (logical_names or [])}
        removed: list[dict[str, Any]] = []
        for name in list(self._records):
            if name not in names:
                continue
            removed.append(self._records[name].to_dict())
            del self._records[name]
        return removed

    def identity(self, value: str) -> dict[str, Any] | None:
        """Stable manifest identity for a logical name or a recorded file path.

        Returns ``None`` when the value is not a published artifact, so callers
        can fall back to a filesystem stat. This is the manifest half of the
        same-run reuse fingerprint and never reads artifact contents.
        """
        if not isinstance(value, str) or not value.strip():
            return None
        logical = value[len(ARTIFACT_URI_PREFIX):] if value.startswith(ARTIFACT_URI_PREFIX) else ""
        record = self._records.get(logical) if logical else None
        if record is None:
            for candidate in self._records.values():
                if value in {candidate.logical_name, candidate.output_dir} or value in candidate.files:
                    record = candidate
                    break
        if record is None:
            return None
        return {
            "logical_name": record.logical_name,
            "producer_stage": record.producer_stage,
            "tool_name": record.tool_name,
            "output_dir": record.output_dir,
            "artifact_types": list(record.artifact_types),
            "files": [_file_identity(path) for path in record.files],
        }

    def feature_views(self) -> list[dict[str, Any]]:
        """All current feature views, tagged with their producing artifact."""
        views: list[dict[str, Any]] = []
        seen: set[tuple[str, str, str]] = set()
        for record in self._records.values():
            for view in record.feature_views:
                key = (str(view.get("feature_namespace") or ""), str(view.get("view_id") or ""),
                       str(view.get("path") or ""))
                if key in seen:
                    continue
                seen.add(key)
                item = dict(view)
                item.setdefault("logical_name", record.logical_name)
                item.setdefault("producer_stage", record.producer_stage)
                item.setdefault("tool_name", record.tool_name)
                views.append(item)
        return views

    def feature_view_counts(self) -> dict[str, Any]:
        """Unique ms1/ms2 counts from current feature views (never summed)."""
        from src.measurement_provenance import feature_view_counts

        return feature_view_counts(self.feature_views())

    def to_dict(self, *, compact: bool = False, root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
        has_views = any(record.feature_views for record in self._records.values())
        has_annotations = any(
            getattr(record, name) for record in self._records.values()
            for name in ARTIFACT_ANNOTATION_FIELDS
        )
        # v2 carries feature_views; v3 adds the five-module annotations (§5.1).
        # v1/v2 readers keep working: they simply lack scope/annotations.
        schema_version = 3 if has_annotations else (2 if has_views else 1)
        artifacts = [record.to_dict() for record in self._records.values()]
        views = self.feature_views() if has_views else []
        payload = {
            "schema_version": schema_version,
            "artifacts": artifacts,
        }
        if has_views:
            payload["feature_views"] = views
        if self._step_models:
            payload["step_models"] = {str(number): models for number, models in self._step_models.items()}
        return compact_manifest_payload(payload, root) if compact and root else payload

    @staticmethod
    def _extract_files(structured: dict[str, Any], output_dir: str) -> list[str]:
        files: list[str] = []
        for item in structured.get("files_created") or []:
            if isinstance(item, str):
                path = item
            elif isinstance(item, dict):
                path = item.get("path") or item.get("file") or item.get("name") or ""
                directory = item.get("directory") or output_dir
                if path and not os.path.isabs(path):
                    path = os.path.join(directory, path)
            else:
                continue
            if path:
                files.append(os.path.abspath(path))
        return list(dict.fromkeys(files))

    @staticmethod
    def _extract_feature_views(structured: dict[str, Any], output_dir: str) -> list[dict[str, Any]]:
        """Read D2 feature views from a tool result (never invent scope for v1 outputs)."""
        raw = structured.get("feature_views") if isinstance(structured, dict) else None
        if isinstance(raw, dict):
            raw = raw.get("views")
        if not isinstance(raw, list):
            return []
        views: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            view = dict(item)
            path = view.get("path")
            if isinstance(path, str) and path and not os.path.isabs(path):
                view["path"] = os.path.abspath(os.path.join(output_dir, path))
            for key in ("measurement_state_path", "processing_audit_path", "feature_ids_path"):
                candidate = view.get(key)
                if isinstance(candidate, str) and candidate and not os.path.isabs(candidate):
                    view[key] = os.path.abspath(os.path.join(output_dir, candidate))
            views.append(view)
        return views
