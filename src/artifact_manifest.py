"""Logical artifact references for MassOmics-to-MOA execution."""

from __future__ import annotations

import os
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from src.result_tables import FULL_STATISTICS_NAMES
from src.tools.shared.artifact_resolve import complete_feature_views, csv_has_mz_rt, feature_ids_for_spectra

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


def _check_spectra(path, feature_ids=None):
    from src.tools.shared.mgf import read_spectra

    for spectrum in read_spectra(path, require_id=feature_ids is not None):
        if feature_ids is not None and spectrum.feature_id not in feature_ids:
            raise ValueError(f"MGF 特征身份与特征表不一致 {spectrum.feature_id!r}")


def is_valid_mgf(path: str) -> bool:
    try:
        _check_spectra(path)
    except (OSError, ValueError):
        return False
    return True


_FILE_NAMES: dict[str, tuple[str, ...]] = {
    "network_edges_csv": ("enhanced_edges.csv", "fbmn_edges.csv", "network_edges.csv", "edges.csv"),
    "network_nodes_csv": ("enhanced_nodes.csv", "fbmn_nodes.csv", "network_nodes.csv", "nodes.csv"),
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
    def compact_views(views):
        summaries = []
        for raw in views:
            view = dict(raw)
            for name in ("feature", "sample"):
                key = name + "_ids"
                if key in view:
                    view[name + "_count"] = len(view.pop(key) or [])
            view.pop("method_audit", None)
            for key in ("feature_ids_path", "measurement_state_path", "processing_audit_path"):
                if view.get(key):
                    view[key] = os.path.relpath((base / view[key]).resolve(), base)
            if view.get("path"):
                source = (base / view["path"]).parent / "_provenance" / "feature_views.json"
                if source.is_file():
                    view["provenance_path"] = os.path.relpath(source.resolve(), base)
            summaries.append(view)
        return summaries

    compact = {**payload, "artifacts": [dict(item) for item in payload.get("artifacts", [])]}
    for item in compact["artifacts"]:
        output_dir = base / str(item.get("output_dir") or "")
        for name in ("method_audit.json", "preprocessing_method_audit.json"):
            audit = output_dir / name
            if audit.is_file():
                item["method_audit_path"] = os.path.relpath(audit.resolve(), base)
                item.pop("method_audit", None)
                break
        if "feature_views" in item:
            item["feature_views"] = compact_views(item["feature_views"])
    if "feature_views" in payload:
        compact["feature_views"] = compact_views(payload["feature_views"])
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


def _feature_tables(files, views, root, *, require_ids=False):
    from src.tools.shared.artifact_resolve import SKIP_PEAK_TABLE_BASENAMES

    from src.measurement_provenance import verified_view_path

    # A published spectrum-paired view takes precedence only for spectrum consumers.
    kinds = {"ms1_full", "statistics_input"}
    if require_ids and any(v.get("kind") == "ms2_paired" for v in views):
        kinds = {"ms2_paired"}
    raw = {str(verified_view_path(v, root)) for v in views if v.get("kind") in kinds}
    paths = complete_feature_views(
        Path(p) for p in files if (not raw or p in raw) and Path(p).suffix.lower() == ".csv"
        and Path(p).name not in SKIP_PEAK_TABLE_BASENAMES
        and Path(p).name not in {"feature_table_linear.csv", "feature_table_model.csv"}
        and csv_has_mz_rt(p))
    for path in paths:
        if require_ids:
            try:
                feature_ids_for_spectra(path)
            except (ValueError, OSError):
                continue
        yield str(path)


def _published_path(value, output_dir):
    root = Path(output_dir).resolve()
    path = (root / value).resolve()
    if (not path.is_relative_to(root) or not path.is_file() or "_invalidated" in path.parts
            or "_invalidated" in Path(value).parts):
        raise ValueError(f"产物不存在或不属于本步骤输出目录: {value}")
    return str(path)


def missing_step_artifacts(context, manifest):
    """Only declared upstream references can establish missing input before execution."""
    if not hasattr(manifest, "identity"):
        return []
    sources = [*(context.get("dependency_sources") or []), context.get("data_probe_path"),
               (context.get("module_input_binding") or {}).get("source")]
    return [source for source in dict.fromkeys(s for s in sources if isinstance(s, str))
            if source.startswith(ARTIFACT_URI_PREFIX) and manifest.identity(source) is None
            and not (hasattr(manifest, "model_choices") and manifest.model_choices(source))]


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

    def unpublish_step_model(self, number, invocation_key, *, aliases):
        models = self._step_models.get(number, [])
        models[:] = [item for item in models if item["invocation_key"] != invocation_key]
        self.invalidate(logical_names=aliases)

    def model_choices(self, source):
        number = self._model_aliases.get(source.removeprefix(ARTIFACT_URI_PREFIX))
        return [{"step_number": number, "groups": row["groups"], "contrast_id": row["contrast_id"],
                 "reference": source, "model": ARTIFACT_URI_PREFIX + row["logical_name"]}
                for row in self._step_models.get(number, []) if row.get("logical_name")]

    def select_step_model(self, number, *, contrast_id, groups):
        matches = [model for model in self._step_models.get(number, [])
                   if model["contrast_id"] == contrast_id and model["groups"] == list(groups)]
        if len(matches) != 1:
            choices = [(m["contrast_id"], m["groups"]) for m in self._step_models.get(number, [])]
            raise ValueError(f"VIP evidence requires exactly one matching supervised model. "
                             f"Use a registered (contrast_id, comparison_groups) from {choices}")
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
        before_publish: Callable[[], None] | None = None,
    ) -> None:
        files = self._extract_files(structured, output_dir)
        feature_views = self._extract_feature_views(structured, output_dir)
        for view in feature_views:
            if view.get("path") and view["path"] not in files:
                raise ValueError(f"产物视图不属于已发布文件: {view['path']}")
        declared_primary = (structured.get("primary_artifact")
                            or (structured.get("metrics") or {}).get("primary_artifact"))
        primary = ""
        from src.tool_catalog import CATALOG_ENTRIES
        from src.type_planner import effective_entry, output_artifacts

        entry = next((item for item in CATALOG_ENTRIES if tool_name in item["mcp_tools"]), None)
        # Publishing and resuming both require a known producer operation.
        artifact_types = output_artifacts(effective_entry(entry, parameters), parameters) if entry else set()
        if "mgf_file" in artifact_types and not any(is_valid_mgf(path) for path in files if path.lower().endswith(".mgf")):
            artifact_types.remove("mgf_file")
        if ("feature_table_directory" in artifact_types
                and any(_feature_tables(files, feature_views, output_dir, require_ids=True))):
            artifact_types.add("feature_table_csv")
        if declared_primary:
            primary = _published_path(declared_primary, output_dir)
            if primary not in files or not os.path.isfile(primary):
                raise ValueError(f"声明的 primary_artifact 未由该工具发布: {declared_primary}")
        # 一次调用的产物全部登记成功后才对外可见，避免指向已隔离的失败文件。
        pending = {}
        for logical_name in logical_names:
            if logical_name in self._records or logical_name in pending:
                raise ValueError(f"逻辑产物重复发布: {logical_name}")
            pending[logical_name] = ArtifactRecord(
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
        if before_publish is not None:
            before_publish()
        self._records.update(pending)

    def verify_feature_pair(self, spectra, table, *, selected=None):
        first, second = (self._records.get(source.removeprefix(ARTIFACT_URI_PREFIX))
                         for source in (spectra, table))
        if not first or not second or (first.producer_stage, first.output_dir, first.tool_name) != (
                second.producer_stage, second.output_dir, second.tool_name):
            raise ValueError("MGF 与特征表必须来自同一生产者")
        selected = selected or {}
        matrix = selected.get("input_feature_table") or self.resolve(table, "input_feature_table")
        path = selected.get("input_mgf") or self.resolve(spectra, "input_mgf")
        if path not in first.files or matrix not in second.files:
            raise ValueError("谱图或特征表不属于所选来源")
        _check_spectra(path, feature_ids_for_spectra(matrix))

    def verify_preprocessed_input(self, directory):
        """Check the actual bound producer at execution, after B has selected its source."""
        from src.measurement_provenance import load_table_views
        root = Path(directory).resolve()
        for record in self._records.values():
            if ("preprocessed_feature_table_directory" not in record.artifact_types
                    or Path(record.output_dir).resolve() != root):
                continue
            declared = load_table_views(root, require_preprocessing=True)
            if not record.feature_views or declared != record.feature_views:
                raise ValueError(f"02 来源记录与本次清单不一致: {record.logical_name}")
            files = {Path(p).resolve() for p in record.files}
            for item in declared:
                for key in ("path", "processing_audit_path", "measurement_state_path"):
                    if not item.get(key):
                        continue
                    path = Path(item[key]).resolve()
                    if path not in files or not path.is_relative_to(root) or not path.is_file():
                        raise ValueError(f"02 来源文件缺失或未登记在本次清单: {path}")
            return

    @staticmethod
    def _registered_primary_candidate_table(record, logical_name: str) -> str:
        primary = record.primary_artifact
        if (not primary or primary not in record.files or not Path(primary).is_file()
                or not Path(primary).resolve().is_relative_to(Path(record.output_dir).resolve())):
            raise ValueError(f"缺少已登记的候选结构主表 {logical_name}")
        return primary

    def candidate_table(self, value: str):
        """Read only the view published for this source, checking its original IDs."""
        from src.annotation_contracts import candidate_tools, normalize_annotations
        from src.table_contracts import read_table, validate_feature_keys
        from src.tool_catalog import candidate_source

        record = self._records.get(value.removeprefix(ARTIFACT_URI_PREFIX))
        if record is None:
            raise ValueError(f"逻辑产物尚未生成: {value}")
        label = candidate_source(record.to_dict())
        if not label:
            raise ValueError(f"{value} 无法核实候选结构来源")
        views = [v for v in record.feature_views if v.get("kind") == "annotation_candidates"]
        if len(views) != 1 or not views[0].get("feature_namespace"):
            raise ValueError(f"{value} 未唯一登记候选结构表，请核对鉴定状态及特征来源")
        view = views[0]
        from src.measurement_provenance import verified_view_path

        path = verified_view_path(view, record.output_dir)
        if path not in {Path(p).resolve() for p in record.files}:
            raise ValueError(f"{value} 候选结构表缺失或不属于本步骤发布的文件")
        frame = validate_feature_keys(normalize_annotations(read_table(path)),
                                      namespace=view["feature_namespace"], unique=False)
        if "tool" not in frame or not candidate_tools(frame).fillna("").eq(label).all():
            raise ValueError(f"{value} 候选表来源与实际鉴定工具不符")
        if set(frame.feature_id) != set(view.get("feature_ids") or []):
            raise ValueError(f"{value} 候选表特征编号与发布记录不一致")
        return path, frame

    def resolve_matrix(self, value: str, scale: str | None) -> str:
        """Match a declared scale to a single registered 02 matrix, never to a filename."""
        from src.measurement_provenance import verified_view_path

        record = self._records.get(value.removeprefix(ARTIFACT_URI_PREFIX))
        if not record or "preprocessed_feature_table_directory" not in record.artifact_types:
            raise ValueError(f"缺少已登记的 02 矩阵来源: {value}")
        self.verify_preprocessed_input(record.output_dir)
        views = [item for item in record.feature_views
                 if item["kind"] in {"preprocessing_linear", "preprocessing_model"}]
        matches = [item for item in views if scale and item.get("intensity_scale") == scale]
        if len(matches) != 1:
            raise ValueError(f"请用 intensity_scale 明确选择唯一矩阵，可用尺度 {[v.get('intensity_scale') for v in views]}")
        return str(verified_view_path(matches[0], record.output_dir))

    def resolve(self, value: str, parameter: str) -> str:
        if not value.startswith(ARTIFACT_URI_PREFIX):
            return value
        logical_name = value[len(ARTIFACT_URI_PREFIX):]
        record = self._records.get(logical_name)
        if record is None:
            raise ValueError(f"逻辑产物尚未生成: {logical_name}")
        kind = {"linear_view_csv": "preprocessing_linear", "model_view_csv": "preprocessing_model",
                "pre_imputation_view_csv": "statistics_input"}.get(parameter)
        if ("preprocessed_feature_table_directory" in record.artifact_types
                and parameter in {"input_feature_table", "feature_table"}):
            raise ValueError(f"02 产物 {logical_name} 必须明确选择已登记的数据表")
        if kind and "preprocessed_feature_table_directory" in record.artifact_types:
            from src.measurement_provenance import verified_view_path
            self.verify_preprocessed_input(record.output_dir)
            matches = [v for v in record.feature_views if v["kind"] == kind]
            if len(matches) != 1:
                raise ValueError(f"无法唯一解析 {logical_name} 的 {parameter}")
            return str(verified_view_path(matches[0], record.output_dir))
        if parameter == "annotation_csv":
            if "annotation_candidates" in record.artifact_types:
                return self._registered_primary_candidate_table(record, logical_name)
            path, _ = self.candidate_table(value)
            return str(path)
        if parameter == "annotation_candidates_dir" and set(record.artifact_types).intersection(
                {"annotated_compound_directory", "compound_annotation_directory"}):
            path, _ = self.candidate_table(value)
            return str(path)
        if parameter == "annotation_candidates_dir" and "annotation_candidates" in record.artifact_types:
            return self._registered_primary_candidate_table(record, logical_name)
        if parameter == "input_dir" or parameter.endswith("_input_dir") or parameter == "annotation_candidates_dir":
            if not os.path.isdir(record.output_dir):
                raise ValueError(f"逻辑产物 {logical_name} 的输出不是目录: {record.output_dir}")
            return record.output_dir

        if parameter == "matrix_csv":
            raise ValueError("必须由执行器按 intensity_scale 选择已登记的矩阵")
        paths = self.file_options(value, parameter)
        if len(paths) == 1:
            return next(iter(paths.values()))
        if parameter == "input_mgf" and not paths:
            raise ValueError(f"逻辑产物 {logical_name} 没有可读取的 MGF 文件")
        raise ValueError(f"逻辑产物 {logical_name} 无法唯一解析为参数 {parameter}，合法候选数: {len(paths)}")

    def file_options(self, source: str, parameter: str) -> dict[str, str]:
        """Only files registered by this producer. References never accept model paths."""
        record = self._records.get(source.removeprefix(ARTIFACT_URI_PREFIX))
        if record is None:
            return {}
        root = Path(record.output_dir).resolve()
        files = [p for p in record.files if Path(p).is_file()
                 and Path(p).resolve().is_relative_to(root) and str(Path(p).resolve()) == p]
        if parameter == "input_mgf":
            files = [p for p in files if p.lower().endswith(".mgf") and is_valid_mgf(p)]
        elif parameter in {"input_feature_table", "feature_table"}:
            if "preprocessed_feature_table_directory" in record.artifact_types:
                return {}
            files = list(_feature_tables(files, record.feature_views, root,
                                         require_ids=parameter == "input_feature_table"))
        elif parameter in {"statistics_csv", "statistics_full"}:
            from src.table_contracts import read_table_header
            from src.measurement_provenance import verified_view_path
            views = [v for v in record.feature_views if v.get("kind") == "statistics_full"]
            if views:
                bound = {verified_view_path(v, root) for v in views}
                files = [p for p in files if Path(p) in bound]
            elif any(v.get("kind") == "statistics_significant" for v in record.feature_views):
                return {}
            else:
                files = [p for p in files if Path(p).name in FULL_STATISTICS_NAMES]
            if parameter == "statistics_csv":
                files = [p for p in files if {"feature_id", "log2fc", "pvalue", "significant"}
                         <= set(read_table_header(p)[1])]
            else:
                from src.result_tables import validate_result_table
                for path in files:
                    validate_result_table(path, "statistics")
        else:
            names = _FILE_NAMES.get(parameter, ())
            files = [p for p in files if Path(p).name in names]
        return {source + "::" + hashlib.sha256(p.encode()).hexdigest()[:20]: p for p in files}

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

    def to_dict(self) -> dict[str, Any]:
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
        return payload

    @staticmethod
    def _extract_files(structured: dict[str, Any], output_dir: str) -> list[str]:
        files: list[str] = []
        created = structured.get("files_created") or []
        if isinstance(created, (str, os.PathLike)):
            created = [created]
        for item in created:
            if isinstance(item, dict):
                path = item.get("path") or item.get("file") or item.get("name")
                if path and item.get("directory") and not Path(path).is_absolute():
                    path = Path(item["directory"]) / path
            else:
                path = item
            if not isinstance(path, (str, os.PathLike)) or not path:
                raise ValueError("产物记录缺少文件路径")
            files.append(_published_path(path, output_dir))
        return list(dict.fromkeys(files))

    @staticmethod
    def _extract_feature_views(structured: dict[str, Any], output_dir: str) -> list[dict[str, Any]]:
        """Read D2 feature views from a tool result (never invent scope for v1 outputs)."""
        raw = structured.get("feature_views") if isinstance(structured, dict) else None
        if isinstance(raw, dict):
            raw = raw.get("views")
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ValueError("产物用途记录格式错误")
        views: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict) or not item.get("kind"):
                raise ValueError("产物用途记录缺少类型")
            view = dict(item)
            for key in ("path", "measurement_state_path", "processing_audit_path", "feature_ids_path", "provenance_path"):
                if view.get(key):
                    view[key] = _published_path(view[key], output_dir)
            views.append(view)
        return views
