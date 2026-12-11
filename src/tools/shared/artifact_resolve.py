"""工具交接：在目录里选出下一工具真正要的表 / 谱，而不是 glob 到的第一份 CSV。

XCMS 会同时写出：
  - feature_table.csv              含 feature_id / mz / rt + 样本强度（下游正本）
  - feature_definitions.csv        峰定义（mzmed/rtmed，无样本强度）
  - feature_values_into.csv        纯强度矩阵（无 m/z）
  - spectra.mgf                    全量 MS2
差异提取才会写出 differential_spectra.mgf。
把「强度矩阵」或「定义表」当成峰表、把 XCMS 目录当成 SIRIUS 输入，都会在这里被拦住。
"""
from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterable
from pathlib import Path

from src.table_contracts import FEATURE_ALIASES, column_key, normalize_feature_table, read_table

# 统计分析 / 填补 / CAMERA 读取峰表时的优先级（先到先用）
FEATURE_TABLE_CANDIDATES: tuple[str, ...] = (
    "feature_table_linear.csv",
    "feature_table_model.csv",
    "feature_table_openms.csv",
    "batch_effect_correction_waveica_result.csv",
    "batch_effect_correction_metnormalizer_result.csv",
    "batch_effect_correction_metabogroups_result.csv",
    "feature_table_filtered_imputed.csv",
    "feature_table_lcms_preprocessed.csv",
    "missing_value_imputation_missforest_result.csv",
    "missing_value_imputation_bpca_result.csv",
    "feature_table_redundancy_filtered.csv",
    "feature_table_filtered.csv",
    "feature_table.csv",
    "peak_alignment_fft_result.csv",
    "peak_alignment_dtw_result.csv",
    "peak_alignment_xcms_loess_result.csv",
    "all_peak_table.csv",
    "all_peaks.csv",
    "all_camera_annotated.csv",
    "all_mzannotation_annotated.csv",
)

# 鉴定 / 库匹配硬编码的文件名；没有时回退全量谱
DIFFERENTIAL_MGF = "differential_spectra.mgf"
DIFFERENTIAL_TABLE = "differential_feature_table.csv"
SPECTRA_MGF_FALLBACKS: tuple[str, ...] = (
    DIFFERENTIAL_MGF,
    "spectra.mgf",
    "all_spectra.mgf",
)

# 这些文件不是「带 m/z 的对齐峰表」，CAMERA glob *.csv 时必须跳过
SKIP_PEAK_TABLE_BASENAMES: frozenset[str] = frozenset(
    {
        "feature_values_into.csv",
        "feature_values.csv",
        "feature_definitions.csv",
        "chrompeaks.csv",
        "sample_metadata.csv",
        "metadata.csv",
        "ramclust_clusters.csv",
        "ramclust_filtered_features.csv",
        "ramclust_compound_spectra.csv",
        # D1/D2 provenance sidecars: state/events are not abundance matrices even
        # though they share the feature×sample layout.
        "feature_measurement_state.csv",
        "imputation_events.csv",
        "acquisition_samples.csv",
    }
)

_MZ_ALIASES = frozenset(
    {"mz", "mass", "precursor_mz", "precursormz", "mzmed", "mz_mean", "mz_med"}
)
_RT_ALIASES = frozenset(
    {"rt", "retention_time", "rtmed", "rt_mean", "rt_seconds", "rt_med"}
)
_ID_ALIASES = frozenset({"feature_id", "featureid", "id", "feature", "peak_id"})


def _norm_col(name: str) -> str:
    return name.strip().lower().replace("/", "").replace(" ", "_")


def csv_has_mz_rt(path: str | os.PathLike[str]) -> bool:
    try:
        keys = {column_key(c) for c in read_table(path, nrows=0).columns}
    except (OSError, ValueError):
        return False
    return bool(keys & FEATURE_ALIASES["mz"]) and bool(keys & FEATURE_ALIASES["rt_med"])


def _walk_named(root: Path, name: str, max_depth: int = 4) -> list[Path]:
    hits: list[Path] = []
    root = Path(root)
    if not root.is_dir():
        return hits
    skip = {"_handoff_input", "_abc_handoff", "_canonical_inputs", "_compound_input",
            "agent_c_output", "__pycache__", ".git", "edited_plots", "_provenance"}
    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        depth = 0 if str(rel) == "." else len(rel.parts)
        if depth >= max_depth:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames if d not in skip]
        if name in filenames:
            hits.append(Path(dirpath) / name)
    return hits


def list_csv(input_dir: str | os.PathLike[str]) -> list[Path]:
    root = Path(input_dir)
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob("*.csv") if p.is_file())


def complete_feature_views(paths: Iterable[Path]) -> list[Path]:
    """Remove only an MS2 paired view whose exact complete sibling is present."""
    paths = list(paths)
    names = {str(path) for path in paths}
    return [path for path in paths if not (
        path.name.casefold().endswith("_quant_full.csv")
        and str(path.with_name(path.name[:-len("_quant_full.csv")] + ".csv")) in names
    )]


def resolve_feature_table_csv(
    input_dir: str | os.PathLike[str],
    *,
    extra_roots: Iterable[str | os.PathLike[str]] = (),
    view: str | None = "linear",
) -> str:
    """Resolve an explicit producer's table without borrowing another stage's data."""
    root = Path(input_dir)
    if root.is_file():
        if not csv_has_mz_rt(root):
            raise ValueError(f"指定特征表缺少 mz/rt 或表头格式不合法: {root}")
        return str(root.resolve())
    if not root.is_dir():
        raise FileNotFoundError(f"特征表输入目录不存在: {root}")
    from src.measurement_provenance import load_feature_views

    if view is not None:
        from src.module_handoff import ViewSelectionError

        kinds = {"linear": "preprocessing_linear", "scaled": "preprocessing_model",
                 "model": "preprocessing_model"}
        if view not in kinds:
            raise ViewSelectionError("view 必须是 linear 或 scaled")
        available_views = load_feature_views(root)
        if not available_views and (root / "pre_statistics").is_dir():
            available_views = load_feature_views(root / "pre_statistics")
        views = [item for item in available_views if item.get("kind") == kinds[view]]
        if len(views) > 1:
            raise ViewSelectionError(f"输入目录含多个 {view} 预处理视图，无法唯一选择")
        if views:
            path = Path(views[0].get("path") or "")
            if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"正式 {view} 预处理视图缺失或越过输入目录: {path}")
            return str(path.resolve())
    # extra_roots is retained for callers, but never overrides an explicitly selected producer.
    for name in FEATURE_TABLE_CANDIDATES:
        direct = root / name
        matches = [direct] if direct.is_file() else _walk_named(root, name)
        matches = list(dict.fromkeys(p.resolve() for p in matches))
        if len(matches) > 1:
            raise ValueError(f"特征表候选存在歧义: {[str(p) for p in matches]}")
        if matches:
            if not csv_has_mz_rt(matches[0]):
                raise ValueError(f"指定产物缺少 mz/rt 或表头格式不合法: {matches[0]}")
            return str(matches[0])
    matches = [p.resolve() for p in list_csv(root)
               if p.name not in SKIP_PEAK_TABLE_BASENAMES and csv_has_mz_rt(p)]
    matches = complete_feature_views(matches)
    if len(matches) > 1:
        raise ValueError(f"特征表候选存在歧义，请指定具体文件: {[str(p) for p in matches]}")
    if matches:
        return str(matches[0])
    raise FileNotFoundError(f"特征表不存在或未找到含 m/z 与 RT 的特征表: {root}")


def resolve_spectra_mgf(
    input_dir: str | os.PathLike[str],
    *,
    extra_roots: Iterable[str | os.PathLike[str]] = (),
    prefer_differential: bool = True,
) -> str:
    """鉴定用 MGF：优先差异谱，否则 XCMS 的 spectra.mgf。"""
    names = (
        SPECTRA_MGF_FALLBACKS
        if prefer_differential
        else ("spectra.mgf", "all_spectra.mgf", DIFFERENTIAL_MGF)
    )
    roots = [Path(input_dir), *(Path(r) for r in extra_roots)]
    tried: list[str] = []
    for root in roots:
        if not root.is_dir():
            continue
        for name in names:
            matches = []
            for path in [root / name, *_walk_named(root, name)]:
                tried.append(str(path))
                if path.is_file() and path.stat().st_size > 0:
                    resolved = path.resolve()
                    if resolved not in matches:
                        matches.append(resolved)
            if len(matches) > 1:
                raise ValueError(f"MGF 候选存在歧义: {[str(path) for path in matches]}")
            if matches:
                return str(matches[0])
        # Native MZmine exports use feature-list filenames instead of spectra.mgf.
        native = sorted(p.resolve() for p in root.glob("*.mgf") if p.is_file() and p.stat().st_size > 0)
        if len(native) > 1:
            raise ValueError(f"多个 MGF 不能确定生产者，请指定文件: {[str(p) for p in native]}")
        if native:
            return str(native[0])
    raise FileNotFoundError(
        f"未找到 MGF（需要 {DIFFERENTIAL_MGF} 或 spectra.mgf）。候选: {tried[:12]}"
    )


def resolve_named_file(
    input_path: str | os.PathLike[str],
    names: Iterable[str],
    *,
    extra_roots: Iterable[str | os.PathLike[str]] = (),
) -> str:
    """按参数语义从一个目录及运行搜索根解析唯一的命名文件。"""
    path = Path(input_path)
    if path.is_file() and path.stat().st_size > 0:
        return str(path.resolve())
    roots = [path if path.is_dir() else path.parent, *(Path(r) for r in extra_roots)]
    tried: list[str] = []
    for root in roots:
        if not root.is_dir():
            continue
        for name in names:
            matches: list[Path] = []
            direct = root / name
            candidates = [direct] if direct.is_file() else _walk_named(root, name)
            for candidate in candidates:
                tried.append(str(candidate))
                if candidate.is_file() and candidate.stat().st_size > 0:
                    resolved = candidate.resolve()
                    if resolved not in matches:
                        matches.append(resolved)
            if len(matches) > 1:
                raise ValueError(f"文件候选存在歧义（{name}）: {[str(p) for p in matches]}")
            if matches:
                return str(matches[0])
    raise FileNotFoundError(f"未找到所需文件 {tuple(names)}。候选: {tried[:12]}")


def run_search_roots(input_dir: str | os.PathLike[str]) -> list[Path]:
    """input_dir 及其上两级（通常是 category 与 outputspace）。"""
    path = Path(input_dir).resolve()
    roots = [path]
    parent = path.parent
    if parent.is_dir():
        roots.append(parent)
    grand = parent.parent
    if grand.is_dir() and grand != parent:
        roots.append(grand)
    return roots


def resolve_feature_table_for_id(
    input_dir: str | os.PathLike[str],
    *,
    extra_roots: Iterable[str | os.PathLike[str]] = (),
) -> str:
    for root in [Path(input_dir), *(Path(r) for r in extra_roots)]:
        diff = root / DIFFERENTIAL_TABLE
        if diff.is_file():
            keys = {column_key(c) for c in read_table(diff, nrows=0).columns}
            if keys & FEATURE_ALIASES["feature_id"]:
                return str(diff.resolve())
            raise ValueError(f"鉴定输入表缺少特征 ID: {diff}")
        try:
            return resolve_feature_table_csv(root)
        except FileNotFoundError:
            continue
    raise FileNotFoundError(f"指定生产者中没有鉴定需要的特征表: {input_dir}")


def _write_feature_view(src: Path, target: Path, *, require_samples: bool) -> None:
    frame, _samples = normalize_feature_table(read_table(src), require_samples=require_samples)
    if target.is_symlink() or target.resolve() == src.resolve():
        raise ValueError(f"规范视图不能覆盖原始特征表/已有链接，请使用独立运行目录: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(target, index=False)


def _propagate_provenance(source_dirs: Iterable[str | os.PathLike[str]],
                          dest: str | os.PathLike[str]) -> list[str]:
    """把已选生产者的 D1/D2 伴随产物（``_provenance/``）随 canonical 视图一起传播。

    只在唯一来源目录带 ``_provenance`` 时复制；多个不同来源时保持不复制，避免把
    不确定的 namespace 拼在一起。
    """
    candidates: list[Path] = []
    for directory in dict.fromkeys(str(Path(p)) for p in source_dirs if p):
        candidate = Path(directory) / "_provenance"
        if candidate.is_dir():
            candidates.append(candidate)
    if not candidates or len({str(p.resolve()) for p in candidates}) != 1:
        return []
    source = candidates[0]
    target = Path(dest) / "_provenance"
    copied: list[str] = []
    for path in sorted(source.rglob("*")):
        if path.is_file():
            destination = target / path.relative_to(source)
            # These sidecars are rewritten by consumers. A link would let a
            # downstream write corrupt the producer's authoritative metadata.
            destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
                temporary = Path(handle.name)
            try:
                shutil.copy2(path, temporary)
                os.replace(temporary, destination)
            finally:
                if temporary.exists():
                    temporary.unlink()
            copied.append(str(destination))
    return copied


def materialize_peak_table_dir(
    input_dir: str | os.PathLike[str],
    dest_dir: str | os.PathLike[str],
    *,
    extra_roots: Iterable[str | os.PathLike[str]] = (),
    require_samples: bool = False,
    allow_multiple: bool = False,
    per_run: bool = False,
) -> str:
    """Write a canonical view and carry the selected producer's companion mappings."""
    root = Path(input_dir)
    dest = Path(dest_dir)
    matrices = [root / "ramclust_compound_intensities.csv", root / "ramclust/ramclust_compound_intensities.csv"]
    matrix = next((p for p in matrices if p.is_file()), None)
    processed_names = [name for name in FEATURE_TABLE_CANDIDATES
                       if name not in {"feature_table.csv", "all_peak_table.csv", "all_peaks.csv"}]
    canonical = any((root / name).is_file() for name in processed_names)
    if matrix is not None and not canonical:
        from src.tools.step6_missing_value_imputation import _load_feature_table

        # Reuse the existing compound-to-feature metadata recovery, without running imputation.
        frame, _, _ = _load_feature_table(str(matrix.parent))
        dest.mkdir(parents=True, exist_ok=True)
        for name in ("ramclust_compound_intensities.csv", "ramclust_compound_spectra.csv",
                     "ramclust_clusters.csv"):
            source = matrix.parent / name
            if source.is_file():
                _link_or_copy(source, dest / "companions" / name)
        target = dest / "feature_table.csv"
        if target.is_symlink():
            raise ValueError(f"规范视图不能覆盖已有链接: {target}")
        frame.to_csv(target, index=False)
        return str(dest.resolve())
    if allow_multiple and root.is_dir() and not any((root / n).is_file() for n in FEATURE_TABLE_CANDIDATES):
        candidates_root = root
        if not list_csv(root):
            children = [p for p in root.iterdir() if p.is_dir() and p.name not in {"_canonical_inputs", "_abc_handoff"}]
            if len(children) == 1:
                candidates_root = children[0]
        sources = [p for p in list_csv(candidates_root)
                   if p.name not in SKIP_PEAK_TABLE_BASENAMES and csv_has_mz_rt(p)]
        # A paired MS2 quantification export overlaps the same aligned MS1
        # matrix. It is not a second run and must not duplicate sample tables.
        sources = complete_feature_views(sources)
    else:
        sources = []
    if not sources:
        sources = [Path(resolve_feature_table_csv(input_dir, extra_roots=extra_roots))]
    for source in sources:
        target = dest / ("feature_table.csv" if len(sources) == 1 else source.name)
        raw = read_table(source)
        run_column = next((c for c in raw if column_key(c) in {"sample", "sample_name", "sample_id", "run_id"}), None)
        if (per_run or allow_multiple) and run_column is not None:
            dest.mkdir(parents=True, exist_ok=True)
            for index, (run_name, frame) in enumerate(raw.groupby(run_column, sort=False)):
                frame = frame.drop(columns=run_column)
                from src.table_contracts import sample_name

                name = sample_name(str(run_name))
                if not name or Path(name).name != name:
                    raise ValueError(f"运行样本名不合法: {run_name}")
                metrics = (("area", "into", "intensity", "height") if per_run
                           else ("intensity", "into", "area", "height"))
                intensity = next((c for c in metrics if c in frame), None)
                if intensity:
                    frame[name] = frame[intensity]
                else:
                    # Combined corrected tables carry a union of sample columns;
                    # remove only all-missing measurements belonging to other runs.
                    frame = frame.dropna(axis=1, how="all")
                if "rt_corrected" in frame:
                    frame["rt_med"] = frame["rt_corrected"]
                    if "rt" in frame:
                        frame = frame.drop(columns="rt")
                frame, _ = normalize_feature_table(frame, require_samples=True)
                frame.to_csv(dest / f"run_{index:04d}_{name}.csv", index=False)
        elif per_run:
            frame, sample_columns = normalize_feature_table(raw, require_samples=False)
            if not sample_columns:
                from src.table_contracts import sample_name

                name = sample_name(source.stem)
                intensity = next((c for c in ("area", "into", "intensity", "height") if c in frame), None)
                if intensity is None:
                    raise ValueError(f"运行峰表缺少强度: {source}")
                frame[name] = frame[intensity]
                frame, _ = normalize_feature_table(frame)
            dest.mkdir(parents=True, exist_ok=True)
            frame.to_csv(target, index=False)
        else:
            _write_feature_view(source, target, require_samples=require_samples)
    src_dir = sources[0].parent
    for name in ("spectra.mgf", "ramclust_clusters.csv", "ramclust_compound_spectra.csv"):
        source = src_dir / name
        if source.is_file():
            # CSV consumers glob the root: mapping sidecars must not become peak tables.
            target = dest / name if source.suffix == ".mgf" else dest / "companions" / name
            _link_or_copy(source, target)
    propagated = _propagate_provenance([source.parent for source in sources], dest)
    (dest / "handoff_note.txt").write_text(
        "canonical_peak_tables=" + ",".join(str(p) for p in sources) + "\n"
        + "measurement_provenance=" + ",".join(propagated) + "\n", encoding="utf-8",
    )
    return str(dest.resolve())


def materialize_stats_dir(
    input_dir: str | os.PathLike[str],
    dest_dir: str | os.PathLike[str],
    *,
    extra_roots: Iterable[str | os.PathLike[str]] = (),
    input_type: str = "feature_table",
    matrix_schema: object = None,
    metadata_path: str | os.PathLike[str] | None = None,
    view: str | None = "linear",
    sample_names: Iterable[str] | None = None,
) -> str:
    """Write the same verified matrix under the statistical tools' legacy filenames."""
    from src.measurement_provenance import load_feature_views

    dest = Path(dest_dir)
    root = Path(input_dir)
    if input_type == "quantitative_matrix":
        import json
        from src.quantitative_matrix import (
            SCHEMA_FILE, canonical_matrix_schema, resolve_quantitative_matrix,
        )
        from src.measurement_provenance import write_measurement_provenance

        frame, samples, details = resolve_quantitative_matrix(
            root, matrix_schema=matrix_schema, metadata_path=metadata_path,
        )
        dest.mkdir(parents=True, exist_ok=True)
        for name in ("feature_table.csv", "feature_table_filtered_imputed.csv"):
            frame.to_csv(dest / name, index=False)
        canonical_schema = canonical_matrix_schema(frame, samples)
        canonical_schema["provenance"] = {key: details[key] for key in ("quantity", "intensity_scale", "feature_entity")}
        (dest / SCHEMA_FILE).write_text(json.dumps(canonical_schema, ensure_ascii=False, indent=2), encoding="utf-8")
        source_schema = details["matrix_schema"]
        provenance = source_schema.get("provenance") or {}
        write_measurement_provenance(
            frame, samples, dest, source_path=str(dest / "feature_table.csv"),
            parent_dir=str(root if root.is_dir() else root.parent),
            namespace=details["feature_namespace"],
            operations={"method": "explicit_matrix_mapping", "source_path": details["source_path"],
                        "matrix_schema": source_schema, "quantity": details["quantity"],
                        "intensity_scale": details["intensity_scale"], **provenance},
            extra={"input_type": "quantitative_matrix", "matrix_schema": canonical_schema,
                   "coordinate_availability": details["coordinate_availability"],
                   "feature_entity": details["feature_entity"]},
        )
        if not details["sample_metadata"].empty:
            details["sample_metadata"].to_csv(dest / "_provenance" / "source_sample_metadata.csv", index=False)
        (dest / "handoff_note.txt").write_text(f"quantitative_matrix_source={details['source_path']}\ninternal_standards_excluded={details['internal_standard_ids']}\n", encoding="utf-8")
        return str(dest.resolve())
    if input_type != "feature_table":
        raise ValueError(f"unsupported_capability: statistical input_type={input_type}")
    if any((root / name).is_file() for name in
           ("ramclust_compound_intensities.csv", "ramclust/ramclust_compound_intensities.csv")):
        materialize_peak_table_dir(input_dir, dest / "_compound_input", require_samples=True)
        src = dest / "_compound_input" / "feature_table.csv"
    else:
        src = Path(resolve_feature_table_csv(input_dir, extra_roots=extra_roots, view=view))
    frame, samples = normalize_feature_table(read_table(src), require_samples=True, sample_names=sample_names)
    if sample_names is not None:
        requested = {str(name) for name in sample_names}
        if set(samples) != requested:
            raise ValueError(f"显式样本名与特征表列不一致: missing={sorted(requested - set(samples))}")
    frame = frame[[*([column for column in ("feature_id", "mz", "rt_med") if column in frame]), *samples]]
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("feature_table_filtered_imputed.csv", "feature_table.csv"):
        frame.to_csv(dest / name, index=False)
    if (src.parent / "spectra.mgf").is_file():
        _link_or_copy(src.parent / "spectra.mgf", dest / "spectra.mgf")
    propagated = _propagate_provenance([src.parent], dest)
    views = [item for item in load_feature_views(src.parent)
             if item.get("path") and Path(item["path"]).resolve() == src.resolve()]
    if views:
        from src.measurement_provenance import write_feature_views

        copied = []
        for item in views:
            copied.append({**item, "path": str((dest / "feature_table.csv").resolve()),
                           "sample_ids": list(samples), "feature_ids": frame.feature_id.astype(str).tolist()})
        write_feature_views(dest, copied)
    (dest / "handoff_note.txt").write_text(f"stats_feature_table={src}\n", encoding="utf-8")
    return str(dest.resolve())


def max_identification_spectra() -> int:
    """默认鉴定全部谱；仅显式 ABC_MAX_ID_SPECTRA>0 时限制谱数。"""
    raw = str(os.environ.get("ABC_MAX_ID_SPECTRA", "0")).strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


def count_mgf_spectra(path: str | os.PathLike[str]) -> int:
    count = 0
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if line.strip().upper() == "BEGIN IONS":
                    count += 1
    except OSError:
        return 0
    return count


def write_truncated_mgf(
    src: str | os.PathLike[str],
    dest: str | os.PathLike[str],
    max_spectra: int,
) -> tuple[int, int]:
    """写入最多 max_spectra 张谱；返回 (写出数, 原文件谱数)。"""
    dest_p = Path(dest)
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    if dest_p.exists() or dest_p.is_symlink():
        dest_p.unlink()
    written = 0
    total = 0
    in_spec = False
    keep = False
    with open(src, encoding="utf-8", errors="replace") as inf, dest_p.open(
        "w", encoding="utf-8"
    ) as out:
        for line in inf:
            upper = line.strip().upper()
            if upper == "BEGIN IONS":
                total += 1
                in_spec = True
                keep = written < max_spectra
                if keep:
                    out.write(line)
                continue
            if in_spec:
                if keep:
                    out.write(line)
                if upper == "END IONS":
                    if keep:
                        written += 1
                    in_spec = False
                    keep = False
    return written, total


def copy_spectra_into(
    dest_dir: str | os.PathLike[str],
    input_dir: str | os.PathLike[str],
    *,
    extra_roots: Iterable[str | os.PathLike[str]] = (),
) -> str:
    """把 spectra.mgf 拷到 dest_dir，便于下游目录交接。"""
    dest = Path(dest_dir) / "spectra.mgf"
    if dest.is_file() and dest.stat().st_size > 0:
        return str(dest.resolve())
    extras = list(extra_roots) or [str(p) for p in run_search_roots(input_dir)]
    try:
        src = resolve_spectra_mgf(input_dir, extra_roots=extras)
    except FileNotFoundError:
        return ""
    _link_or_copy(src, dest)
    return str(dest.resolve())


def materialize_identification_dir(
    input_dir: str | os.PathLike[str],
    dest_dir: str | os.PathLike[str],
    *,
    extra_roots: Iterable[str | os.PathLike[str]] = (),
    input_mgf: str | None = None,
) -> str:
    """SIRIUS / DeepMASS / 库匹配硬编码 differential_* 文件名。"""
    if input_mgf is not None:
        explicit = Path(input_mgf)
        if not explicit.is_file() or explicit.stat().st_size == 0:
            raise FileNotFoundError(f"指定 MGF 不存在或为空: {input_mgf}")
        mgf = str(explicit.resolve())
    else:
        mgf = resolve_spectra_mgf(input_dir, extra_roots=extra_roots)
    try:
        table = resolve_feature_table_for_id(input_dir, extra_roots=extra_roots)
    except FileNotFoundError:
        table = None
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    dest_mgf = dest / DIFFERENTIAL_MGF
    fallback = Path(mgf).name != DIFFERENTIAL_MGF
    limit = max_identification_spectra()
    n_spectra = count_mgf_spectra(mgf)
    truncated = False
    kept = n_spectra
    if limit > 0 and n_spectra > limit:
        kept, n_spectra = write_truncated_mgf(mgf, dest_mgf, limit)
        truncated = True
        print(
            f"  [handoff] 鉴定谱 {n_spectra} 张超过上限 {limit}，截断为 {kept} 张",
            flush=True,
        )
    else:
        _link_or_copy(mgf, dest_mgf)
    if table is not None:
        _link_or_copy(table, dest / DIFFERENTIAL_TABLE)
    else:
        import pandas as pd

        from src.tools.step10_library_matching import _parse_mgf

        # The graph permits spectra without a quantification table. Preserve the
        # matching parser's IDs and measured precursor values; do not invent intensities.
        spectra = _parse_mgf(str(dest_mgf))
        if not spectra:
            raise ValueError("MGF 中没有可解析的谱图，不能建立鉴定输入")
        pd.DataFrame({"feature_id": [s.feature_id for s in spectra],
                      "mz": [s.precursor_mz for s in spectra]}).to_csv(dest / DIFFERENTIAL_TABLE, index=False)
    _propagate_provenance([Path(mgf).parent], dest)
    (dest / "handoff_note.txt").write_text(
        f"mgf={mgf}\ntable={table}\nused_full_spectra_fallback={fallback}\n"
        f"n_spectra={n_spectra}\ntruncated={truncated}\nkept={kept}\nlimit={limit}\n",
        encoding="utf-8",
    )
    if fallback:
        print(
            f"  [handoff] 未找到 {DIFFERENTIAL_MGF}，从 {mgf} 使用 {kept}/{n_spectra} 张谱",
            flush=True,
        )
    return str(dest.resolve())


def prepare_identification_input(input_dir: str, output_dir: str) -> str:
    """在 output_dir/_handoff_input 落下 differential_* 文件名。"""
    dest = str(Path(output_dir) / "_handoff_input")
    return materialize_identification_dir(input_dir, dest)


def _link_or_copy(src: str | os.PathLike[str], dest: str | os.PathLike[str]) -> None:
    src_p = Path(src).resolve()
    dest_p = Path(dest)
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    if dest_p.exists() or dest_p.is_symlink():
        dest_p.unlink()
    try:
        os.symlink(src_p, dest_p)
    except OSError:
        shutil.copy2(src_p, dest_p)


def supervised_design_ok(
    feature_table_csv: str | os.PathLike[str],
    metadata_csv: str | os.PathLike[str],
    *,
    min_per_group: int = 2,
) -> tuple[bool, dict[str, object]]:
    """分组 n<2 时 PLS-DA/OPLS 无法估计组内方差。"""
    import pandas as pd

    table = pd.read_csv(feature_table_csv, nrows=0)
    sample_cols = []
    for col in table.columns:
        folded = _norm_col(str(col))
        if folded in _MZ_ALIASES | _RT_ALIASES | _ID_ALIASES:
            continue
        sample_cols.append(_strip_ext(str(col)))
    sample_set = {c.lower(): c for c in sample_cols}

    meta = pd.read_csv(metadata_csv)
    colmap = {str(c).strip().lower(): c for c in meta.columns}
    if "sample" not in colmap or "group" not in colmap:
        return False, {
            "ok": False,
            "reason": f"metadata 需要 Sample/Group 列，实际: {list(meta.columns)}",
            "group_counts": {},
            "unmatched_feature_samples": sample_cols,
        }
    samples = meta[colmap["sample"]].map(lambda x: _strip_ext(str(x)))
    groups = meta[colmap["group"]].astype(str)
    matched: dict[str, int] = {}
    unmatched_meta: list[str] = []
    for sample, group in zip(samples, groups):
        if sample.lower() in sample_set:
            matched[group] = matched.get(group, 0) + 1
        else:
            unmatched_meta.append(sample)
    unmatched_feature = [
        col for col in sample_cols if col.lower() not in {s.lower() for s in samples}
    ]
    min_n = min(matched.values()) if matched else 0
    ok = bool(matched) and min_n >= min_per_group
    reason = (
        "ok"
        if ok
        else (
            f"监督模型需要每组至少 {min_per_group} 个生物学重复；"
            f"当前组内样本数={matched or '{}'}。"
            + (
                f" 特征表有但 metadata 未收录: {unmatched_feature}。"
                if unmatched_feature
                else ""
            )
        )
    )
    return ok, {
        "ok": ok,
        "reason": reason,
        "group_counts": matched,
        "unmatched_metadata_samples": unmatched_meta,
        "unmatched_feature_samples": unmatched_feature,
        "min_per_group": min_n,
    }


def write_design_note(output_dir: str | os.PathLike[str], payload: dict[str, object]) -> str:
    dest = Path(output_dir)
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / "experimental_design_note.txt"
    lines = [f"{key}={value}" for key, value in payload.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def _strip_ext(name: str) -> str:
    if "." in name:
        return name.rsplit(".", 1)[0]
    return name
