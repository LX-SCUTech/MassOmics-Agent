"""Read-only table views shared by tool consumers; measurements keep their meaning."""
from __future__ import annotations

import csv
import hashlib
import json
import re
from collections.abc import Iterable
from pathlib import Path

import numpy as np
import pandas as pd


def matrix_numeric_facts(input_path, *, input_type="feature_table", matrix_schema=None,
                         metadata_path=None, comparison_groups=None, pca_sample_scope="sample") -> dict:
    """Read verified measurement domains, without imputing or guessing matrix roles.

    These facts describe the runtime transform scope (all matrix samples), not
    the later supervised sample subset. Files are hashed before and after read.
    """
    unavailable = {"status": "unavailable", "input_type": input_type,
                   "input_path": str(Path(input_path).resolve()) if input_path is not None else None,
                   "metadata_path": str(Path(metadata_path).resolve()) if metadata_path else None}
    try:
        source = Path(input_path).resolve()
        if source.is_dir():
            if input_type == "quantitative_matrix":
                source = next((source / name for name in ("feature_table.csv", "feature_table_filtered_imputed.csv")
                               if (source / name).is_file()), source)
            else:
                from src.tools._artifact_resolve import resolve_feature_table_csv
                source = Path(resolve_feature_table_csv(str(source))).resolve()
        if not source.is_file() or source.suffix.lower() not in {".csv", ".tsv", ".txt"}:
            return {**unavailable, "reason": "not a materialized supported table"}
        metadata = Path(metadata_path).resolve() if metadata_path else None
        def digest(path):
            return hashlib.sha256(path.read_bytes()).hexdigest() if path else None
        source_hash, metadata_hash = digest(source), digest(metadata)
        schema_files = [source.parent / "quantitative_matrix.schema.json"] if input_type == "quantitative_matrix" else []
        if isinstance(matrix_schema, (str, Path)):
            candidate = str(matrix_schema)
            if not candidate.lstrip().startswith("{") and Path(candidate).is_file():
                schema_files.append(Path(candidate))
        schema_hashes = {str(path.resolve()): digest(path) for path in schema_files if path.is_file()}
        schema = None
        if input_type == "quantitative_matrix":
            from src.quantitative_matrix import resolve_quantitative_matrix
            frame, samples, details = resolve_quantitative_matrix(
                source, matrix_schema=matrix_schema, metadata_path=metadata)
            schema = details["matrix_schema"]
        elif input_type == "feature_table":
            if metadata is None:
                return {**unavailable, "reason": "standard matrix numeric facts require explicit metadata sample binding"}
            frame, samples = normalize_feature_table(read_table(source))
        else:
            return {**unavailable, "reason": "unsupported input_type"}
        if metadata:
            meta = read_table(metadata)
            sample_column = next((c for c in meta if column_key(c) in {"sample", "sample_id"}), None)
            if sample_column is None:
                raise ValueError("metadata must contain an explicit Sample column")
            sample_ids = meta[sample_column].map(sample_name)
            if sample_ids.duplicated().any() or not set(samples).issubset(set(sample_ids)):
                raise ValueError("metadata sample coverage is missing or duplicated")
        if source_hash != digest(source) or metadata_hash != digest(metadata):
            raise ValueError("source or metadata changed during numeric inspection")
        if any(digest(Path(path)) != value for path, value in schema_hashes.items()):
            raise ValueError("schema changed during numeric inspection")
        if comparison_groups is not None:
            from src.tools.step8_statistical_analysis import _load_metadata_roles
            from src.tool_capabilities import select_comparison_groups
            roles, _ = _load_metadata_roles(str(metadata))
            select_comparison_groups(roles.loc[roles.Role == "sample", "Group"], comparison_groups)
            selected = set(roles.loc[(roles.Role == "sample") & roles.Group.isin(comparison_groups), "Sample"])
            if pca_sample_scope == "sample_qc":
                selected.update(roles.loc[roles.Role == "qc", "Sample"])
            samples = [sample for sample in samples if sample_name(sample) in selected]
        values = frame[samples].to_numpy(dtype=float)
        def summarize(array):
            finite = np.isfinite(array)
            return {"shape": list(array.shape), "n_values": int(array.size),
                    "n_nonfinite": int((~finite).sum()), "n_zero": int((array == 0).sum()),
                    "n_nonpositive": int((array <= 0).sum()),
                    "n_le_minus_one": int((array <= -1).sum()),
                    "minimum_finite": float(array[finite].min()) if finite.any() else None}
        # PLS rejects nonfinite raw values before dropping global constants.
        with np.errstate(invalid="ignore", over="ignore"):
            variance = np.var(values, axis=1)
        variable = np.isfinite(variance) & (variance > 0)
        return {"status": "verified", "input_type": input_type,
                "source_path": str(source), "input_path": str(Path(input_path).resolve()),
                "source_sha256": source_hash, "metadata_path": str(metadata) if metadata else None,
                "metadata_sha256": metadata_hash, "matrix_schema": schema,
                "schema_sha256": hashlib.sha256(json.dumps(schema, sort_keys=True,
                    ensure_ascii=False, separators=(",", ":")).encode()).hexdigest(),
                "sample_ids": list(samples), "feature_ids": frame.feature_id.astype(str).tolist(),
                "sample_ids_sha256": hashlib.sha256(json.dumps(list(samples), ensure_ascii=False).encode()).hexdigest(),
                "feature_ids_sha256": hashlib.sha256(json.dumps(frame.feature_id.astype(str).tolist(), ensure_ascii=False).encode()).hexdigest(),
                "transform_scope": "comparison_groups_matrix_samples" if comparison_groups else "all_matrix_samples_before_role_selection",
                "all_measurements": summarize(values),
                "globally_variable_measurements": summarize(values[variable]),
                "dropped_global_constant_features": int((~variable).sum())}
    except (OSError, ValueError, KeyError, TypeError, ImportError) as exc:
        if "无限值" in str(exc) or "非数值" in str(exc):
            return {**unavailable, "status": "invalid_numeric_input", "reason": str(exc)}
        if input_type == "quantitative_matrix" and matrix_schema is not None:
            from src.quantitative_matrix import MatrixContractError
            if isinstance(exc, MatrixContractError):
                return {**unavailable, "status": "invalid_matrix_contract",
                        "parameter": "matrix_schema", "reason": str(exc)}
        return {**unavailable, "reason": str(exc)}


def statistical_primary_input(step, *, metadata_path=None):
    """Resolve one primary table, excluding only the explicitly bound metadata.

    Do not select a table merely because it exists: a producer may still be
    unmaterialized while its metadata already exists.
    """
    names = step.get("input_filename")
    names = names if isinstance(names, list) else [names]
    metadata = str(Path(metadata_path).resolve()) if metadata_path else None
    primary = [name for name in names if isinstance(name, str) and name.strip()
               and (metadata is None or str(Path(name).resolve()) != metadata)]
    return primary[0] if len(primary) == 1 else None


def bound_statistical_numeric_facts(step, parameters, profile=None, *, prior_outputs=()) -> dict:
    """Bind step facts to its own input; a producer always wins over source facts."""
    profile = profile or {}
    original = profile.get("matrix_numeric_facts") or {}
    metadata = parameters.get("metadata_csv") or parameters.get("metadata_path") or original.get("metadata_path")
    name = statistical_primary_input(step, metadata_path=metadata)
    if not isinstance(name, str) or not name.strip():
        return {"status": "unavailable", "reason": "no explicit step input"}
    producer = name in prior_outputs
    binding = (profile.get("materialized_inputs") or {}).get(str(Path(name).resolve()))
    if binding and binding.get("status") == "binding_conflict":
        return {"status": "binding_conflict", "reason": binding.get("reason"),
                "sources": binding.get("sources")}
    actual = binding.get("source_path") if binding else name
    if producer and not Path(actual).exists():
        return {"status": "unavailable", "reason": "producer input not materialized"}
    if not binding and not producer and str(Path(name).resolve()) not in {
            original.get("input_path"), original.get("source_path")}:
        return {"status": "unavailable", "reason": "step input not bound to inspected source"}
    facts = matrix_numeric_facts(actual, input_type=parameters.get("input_type", "feature_table"),
                                matrix_schema=parameters.get("matrix_schema"), metadata_path=metadata)
    if binding:
        facts["logical_input"] = name
        facts["materialized_input"] = actual
        facts["current_matrix_schema"] = binding.get("matrix_schema")
        if parameters.get("input_type") == "quantitative_matrix" and facts.get("status") != "verified":
            return {**facts, "status": "binding_conflict",
                    "reason": "materialized quantitative input contract rejected: " + str(facts.get("reason"))}
    if not binding and not producer and original.get("status") == "verified" and facts.get("status") == "verified":
        keys = ("source_sha256", "schema_sha256", "metadata_sha256", "sample_ids", "input_type")
        changed = [key for key in keys if facts.get(key) != original.get(key)]
        if changed:
            return {"status": "binding_conflict", "reason": "inspected source binding changed: " + ", ".join(changed)}
    if parameters.get("comparison_groups") is not None and facts.get("status") == "verified":
        scoped = matrix_numeric_facts(actual, input_type=parameters.get("input_type", "feature_table"),
            matrix_schema=parameters.get("matrix_schema"), metadata_path=metadata,
            comparison_groups=parameters["comparison_groups"], pca_sample_scope=parameters.get("pca_sample_scope", "sample"))
        for key in ("logical_input", "materialized_input", "current_matrix_schema"):
            if key in facts:
                scoped[key] = facts[key]
        return scoped
    return facts

FEATURE_ALIASES = {
    "feature_id": {"feature_id", "featureid", "feature", "id", "peak_id", "row_id", "compound"},
    "mz": {"mz", "m/z", "mass", "mzmed", "mz_med", "mz_mean", "precursor_mz", "precursormz", "row_m/z"},
    "rt_med": {"rt_med", "rt", "rtmed", "rt_mean", "retention_time", "rt_seconds", "rt_minutes",
               "row_retention_time"},
}


def normalize_inchikey(value: object) -> str | None:
    """Return a syntactically complete InChIKey; partial connectivity keys are not exact IDs."""
    if pd.isna(value) or not str(value).strip():
        return None
    token = str(value).strip().upper()
    return token if re.fullmatch(r"[A-Z]{14}-[A-Z]{10}-[A-Z]", token) else None


def validate_feature_keys(frame: pd.DataFrame, *, namespace: str | None = None,
                          unique: bool = True) -> pd.DataFrame:
    """Return a copy with explicit feature_namespace and string feature_id keys.

    Numeric-looking IDs remain strings (including leading zeroes). A namespace is
    required because feature identifiers are only unique within their producer.
    """
    if not isinstance(frame, pd.DataFrame):
        raise TypeError("feature table must be a pandas DataFrame")
    if "feature_id" not in frame.columns:
        raise ValueError("feature table requires feature_id")
    result = frame.copy()
    values = result["feature_id"].astype("string").str.strip()
    if values.isna().any() or values.eq("").any():
        raise ValueError("feature_id must contain non-empty identifiers")
    result["feature_id"] = values.astype(str)

    if "feature_namespace" in result.columns:
        existing = result["feature_namespace"].astype("string").str.strip()
        if existing.isna().any() or existing.eq("").any():
            raise ValueError("feature_namespace must contain non-empty identifiers")
        if namespace is not None and not existing.eq(str(namespace).strip()).all():
            raise ValueError("feature namespace conflicts with the requested namespace")
        result["feature_namespace"] = existing.astype(str)
    elif namespace is not None and str(namespace).strip():
        result.insert(0, "feature_namespace", str(namespace).strip())
    else:
        raise ValueError("feature_namespace is required for feature identity")

    if unique and result.duplicated(["feature_namespace", "feature_id"]).any():
        raise ValueError("duplicate feature key (feature_namespace, feature_id)")
    return result
_ID_COLUMNS = FEATURE_ALIASES["feature_id"] | {
    "compound_id", "candidate_id", "ref_id", "source", "target", "sample", "sample_id",
    "chebi", "chebi_id", "hmdb", "hmdb_id", "kegg", "kegg_id", "biocyc_id", "metacyc_id",
}
_FILE_EXTENSION = re.compile(r"\.(?:mzml|mzxml|raw|cdf|csv|tsv|d)$", re.IGNORECASE)
_DATAFILE = re.compile(r"datafile:(.+):(?:peak_)?(area|height|into)$", re.IGNORECASE)
_LEGACY_QUANT = re.compile(r"(.+?)\s+Peak\s+(area|height)$", re.IGNORECASE)

# These are attributes produced by this repository, not biological replicates.
_ATTRIBUTES = {
    "feature_id", "mz", "rt_med", "rt", "rt_corrected", "rt_original", "rt_raw", "rt_unit",
    "rt_start", "rt_end", "rtmin", "rtmax", "rt_min", "rt_max", "mzmin", "mzmax", "mz_min", "mz_max",
    "mz_range:min", "mz_range:max", "rt_range:min", "rt_range:max", "mobility", "ccs", "charge",
    "intensity", "int", "max_intensity", "area", "height", "into", "maxo", "peak_area", "peak_height", "peak_width",
    "sn", "snr", "signal_to_noise", "npeaks", "n_peaks", "sample", "sample_name", "sample_id", "file",
    "filename", "ms_level", "num_peaks", "n_peaks_detected", "quality", "quality_score", "status",
    "annotation", "compound_name", "name", "match", "smiles", "ref_smiles", "canonicalsmiles",
    "inchikey", "ref_inchikey", "formula", "molecularformula", "ref_formula", "adduct", "best_adduct",
    "isotopes", "isotope", "isotope_group", "isotope_cluster", "isotope_number", "isotopologue",
    "isotopologue_offset", "isotope_label", "pcgroup", "is_redundant", "is_ips", "is_quasi",
    "cluster", "compound_id", "n_features", "filter_reason", "best_score", "score", "rank",
    "statistic", "pvalue", "p_value", "pval", "padj", "p.adjust", "fdr", "log2fc", "logfc", "vip",
    "significant", "neglog10p", "importance", "loading_p1", "pcorr", "category", "chemical_class",
    "kegg_id", "hmdb_id", "chebi_id", "biocyc_id", "metacyc_id", "ref_id", "ref_precursor_mz",
    "query_precursor_mz", "n_matched_peaks", "mode", "comparison", "contrast", "group",
    "xcmsord", "fmz", "frt", "featclus", "mass", "neutral_mass", "n_annotations",
    "num_annotations", "is_main_peak", "isotopologue_count", "delta_rt", "run_id", "auc",
    # MZmine CSV 导出的元数据列（不是样本）：实测 official 流程导出的表会被误判为 11 个样本
    "fragment_scans", "fragment_scans_count", "fragment_scan_count",
}

# 带命名空间的属性列按前缀识别（MZmine 的对齐评分 / 强度范围指标）。
_ATTRIBUTE_PREFIXES = (
    "datafile:", "annotation_", "isotope_", "chemical_",
    "alignment_scores:", "intensity_range:",
)

# 原生测量状态列（如 datafile:S1.mzML:feature_state / S1:measurement_state）是属性，
# 不是样本列；它们的取值是枚举文本，绝不能参与数值矩阵解析。
_STATE_COLUMN_SUFFIXES = ("feature_state", "measurement_state", "measurementstate")


def column_key(value: object) -> str:
    return str(value).strip().lstrip("\ufeff").casefold().replace(" ", "_")


def sample_name(value: object) -> str:
    """Strip only known file suffixes; dots can be part of the sample identity."""
    return _FILE_EXTENSION.sub("", str(value).strip())


def read_table(path: str | Path, *, nrows: int | None = None) -> pd.DataFrame:
    """Read CSV/TSV (including mislabeled extensions) without losing numeric IDs."""
    with open(path, encoding="utf-8-sig", newline="") as handle:
        first_line = handle.readline()
    if not first_line.strip():
        raise ValueError(f"表格缺少表头: {path}")
    # Only inspect the header: quoted SMILES or free text in data cannot choose the delimiter.
    candidates = [(len(next(csv.reader([first_line], delimiter=sep))), sep) for sep in (",", "\t", ";")]
    _, delimiter = max(candidates, key=lambda item: item[0])
    header = next(csv.reader([first_line], delimiter=delimiter))
    keys = [column_key(c) for c in header]
    if len(keys) != len(set(keys)):
        raise ValueError(f"表头有重复列，无法确定字段身份: {path}")
    dtypes = {c: str for c in header if column_key(c) in _ID_COLUMNS}
    frame = pd.read_csv(path, sep=delimiter, encoding="utf-8-sig", dtype=dtypes, nrows=nrows)
    frame.columns = [str(c).strip().lstrip("\ufeff") for c in frame.columns]
    return frame


def is_state_column(column: object) -> bool:
    """原生测量状态列判断（feature_state / S1:feature_state 等）。"""
    key = str(column).strip().casefold().replace(" ", "_")
    return any(
        key == suffix or key.endswith(":" + suffix) or key.endswith("_" + suffix)
        for suffix in _STATE_COLUMN_SUFFIXES
    )


def _is_attribute(column: str) -> bool:
    key = column_key(column)
    return (key in _ATTRIBUTES or key.startswith(_ATTRIBUTE_PREFIXES)
            or is_state_column(column)
            or bool(_LEGACY_QUANT.fullmatch(column)) or key.startswith("unnamed:"))


def _identity(value: object) -> object:
    if pd.isna(value):
        return value
    if isinstance(value, (int, float, np.integer, np.floating)) and float(value).is_integer():
        return str(int(value))
    return str(value).strip()


def _numeric(series: pd.Series, label: str) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    missing = series.isna() | series.astype(str).str.strip().isin(["", "NA", "NaN", "nan", "N/A"])
    if (numeric.isna() & ~missing).any() or np.isinf(numeric.to_numpy(dtype=float)).any():
        raise ValueError(f"列 {label!r} 含非数值或无限值，不能作为数值测量")
    return numeric


def normalize_feature_table(
    frame: pd.DataFrame,
    *,
    require_samples: bool = True,
    require_coordinates: bool = True,
    sample_names: Iterable[str] | None = None,
    source_format: str | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """Return a copy with canonical ID/mz/RT and an explicit intensity-column list.

    Unqualified RT retains the historical seconds convention. MZmine signatures
    or an explicit source format establish minutes; canonical rt_med is seconds.
    Long per-sample peaks are accepted only for consumers that request no matrix.
    """
    df = frame.copy()
    df.columns = [str(c).strip().lstrip("\ufeff") for c in df.columns]
    if len({column_key(c) for c in df.columns}) != len(df.columns):
        raise ValueError("表头有重复列，无法确定字段身份")
    quant: dict[str, dict[str, str]] = {}
    for col in df.columns:
        match = _DATAFILE.fullmatch(col) or _LEGACY_QUANT.fullmatch(col)
        if match:
            name, metric = sample_name(match[1]), match[2].lower()
            metric = "area" if metric == "into" else metric
            if metric in quant.setdefault(name, {}):
                raise ValueError(f"样本 {name!r} 的 {metric} 指标重复")
            quant[name][metric] = col
    mzmine = bool(quant) or bool(source_format and source_format.lower().startswith("mzmine"))
    unit_col = next((c for c in df if column_key(c) == "rt_unit"), None)
    rt_units = None
    if unit_col is not None:
        rt_units = df[unit_col].astype(str).str.strip().str.casefold()
        if not rt_units.isin({"s", "sec", "second", "seconds", "min", "minute", "minutes"}).all():
            raise ValueError("rt_unit 必须明确为 seconds 或 minutes")
    for canonical, aliases in FEATURE_ALIASES.items():
        columns = [c for c in df.columns if column_key(c) in aliases]
        if not columns:
            if canonical in {"mz", "rt_med"} and not require_coordinates:
                continue
            raise ValueError(f"Missing required column: {canonical}；实际列: {list(df.columns)}")
        columns.sort(key=lambda c: c != canonical)
        values = []
        for col in columns:
            if canonical == "feature_id":
                value = df[col].map(_identity)
            else:
                value = _numeric(df[col], col)
                if canonical == "rt_med":
                    if rt_units is not None:
                        value = value * np.where(rt_units.isin({"min", "minute", "minutes"}), 60., 1.)
                    elif (column_key(col) in {"rt_minutes", "row_retention_time"}
                          or (mzmine and column_key(col) not in {"rt_med", "rt_seconds"})):
                        value = value * 60.0
            values.append(value)
        reference = values[0]
        for col, value in zip(columns[1:], values[1:]):
            equal = (reference.eq(value) | (reference.isna() & value.isna()))
            if not equal.all():
                raise ValueError(f"字段别名冲突: {columns[0]} 与 {col}")
        df = df.drop(columns=columns)
        df[canonical] = reference
    if df.feature_id.isna().any() or df.feature_id.eq("").any():
        raise ValueError("feature_id 不能为空")
    coordinates = [c for c in ("mz", "rt_med") if c in df]
    if df[coordinates].isna().any().any():
        raise ValueError("mz/rt_med 缺失，不能伪造质量或保留时间")
    if unit_col is not None:
        df[unit_col] = "seconds"

    # Quantification is one common measurement across all samples, never area vs height.
    if quant:
        metric = "area" if any("area" in v for v in quant.values()) else "height"
        for name, choices in quant.items():
            if metric not in choices:
                raise ValueError(f"样本 {name!r} 缺少共同定量指标 {metric}，不能混合面积与峰高")
            values = _numeric(df[choices[metric]], choices[metric])
            if name in df.columns and not (df[name].eq(values) | (df[name].isna() & values.isna())).all():
                raise ValueError(f"样本列冲突: {name}")
            df[name] = values
        # The source CSV retains all metrics. A processed view has one authoritative
        # measurement per sample, so a later imputer/corrector cannot resurrect raw areas.
        df = df.drop(columns=[c for c in df if _DATAFILE.fullmatch(c) or _LEGACY_QUANT.fullmatch(c)])

    sample_fields = [c for c in df if column_key(c) in {"sample", "sample_name", "sample_id"}]
    peak_values = {"intensity", "area", "height", "into", "maxo", "peak_area", "peak_height"}
    long_table = bool(sample_fields) and any(column_key(c) in peak_values for c in df)
    candidates = [c for c in df.columns if not _is_attribute(c)]
    if not long_table:
        # A real sample can be named SAMPLE; unlike a long table it has no separate
        # peak measurement column and this column itself contains intensities.
        candidates += [c for c in sample_fields if column_key(c) == "sample"
                       and (pd.to_numeric(df[c], errors="coerce").notna() | df[c].isna()).all()]
    if long_table and not quant:
        candidates = []
    renamed = {c: sample_name(c) for c in candidates}
    if len(set(renamed.values())) != len(renamed):
        raise ValueError("去除文件后缀后样本名重复，无法确定样本身份")
    for original, normalized in renamed.items():
        if normalized != original and normalized in df.columns:
            raise ValueError(f"样本列与既有字段冲突: {original} -> {normalized}")
    df = df.rename(columns=renamed)
    samples = list(renamed.values())
    if sample_names is not None:
        requested = {sample_name(s) for s in sample_names}
        samples = [c for c in samples if c in requested]
    if require_samples and not samples:
        raise ValueError("缺少已对齐的特征×样本矩阵；逐样本峰表需要先对齐，峰面积/峰高不是独立样本")
    if samples and df.feature_id.duplicated().any():
        raise ValueError("feature_id 重复；需要对齐或选定单个比较，不能按行号合并特征")
    for col in samples:
        df[col] = _numeric(df[col], col)
    first = [c for c in ("feature_id", "mz", "rt_med") if c in df]
    df = df[first + [c for c in df.columns if c not in first]]
    return df, samples
