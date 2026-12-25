"""按输入用途解析已指定来源中的表格和谱图，并准备工具所需的输入副本。"""
from __future__ import annotations

import csv
import os
import shutil
import tempfile
from collections.abc import Iterable
from pathlib import Path

from src.table_contracts import FEATURE_ALIASES, column_key, normalize_feature_table, read_table

# 既有峰表名称，用于检查表头及识别缺少来源记录的矩阵。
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
    # Historical read-only result name. The old XCMS loess tool is retired and
    # this candidate must never be used to launch or re-run that tool.
    "peak_alignment_xcms_loess_result.csv",
    "all_peak_table.csv",
    "all_peaks.csv",
    "all_camera_annotated.csv",
    "all_mzannotation_annotated.csv",
)

# 鉴定输入目录中的标准文件名
DIFFERENTIAL_MGF = "differential_spectra.mgf"
DIFFERENTIAL_TABLE = "differential_feature_table.csv"

# 伴随说明和映射文件不参与特征表选择。
SKIP_PEAK_TABLE_BASENAMES: frozenset[str] = frozenset(
    {
        "feature_values_into.csv",
        "feature_values.csv",
        "feature_definitions.csv",
        "chrompeaks.csv",
        "sample_metadata.csv",
        "sample.info.csv",
        "data_svr_normalization.csv",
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


def csv_has_mz_rt(path: str | os.PathLike[str]) -> bool:
    try:
        keys = {column_key(c) for c in read_table(path, nrows=0).columns}
    except (OSError, ValueError):
        return False
    return bool(keys & FEATURE_ALIASES["mz"]) and bool(keys & FEATURE_ALIASES["rt_med"])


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
    view: str | None = None,
) -> str:
    """Resolve an explicit producer's table without borrowing another stage's data."""
    from src.measurement_provenance import load_table_views, verified_view_path
    from src.module_handoff import ViewSelectionError

    root = Path(input_dir)
    if not root.is_file() and not root.is_dir():
        raise FileNotFoundError(f"特征表输入目录不存在: {root}")
    handoff_aliases = (root / "feature_table.csv", root / "feature_table_filtered_imputed.csv")
    if root.is_dir() and (root / "handoff_note.txt").is_file() and all(
        path.is_file() for path in handoff_aliases
    ):
        from src.table_contracts import table_sha256

        if table_sha256(handoff_aliases[0]) != table_sha256(handoff_aliases[1]):
            raise ValueError("特征表候选存在歧义：统计交接的两个矩阵文件内容不一致，请指定具体文件")
    kinds = {"linear": "preprocessing_linear", "scaled": "preprocessing_model",
             "model": "preprocessing_model"}
    if view is not None and view not in kinds:
        raise ViewSelectionError("view 必须是 linear 或 scaled")
    try:
        available = load_table_views(root)
        matrices = [item for item in available if item["kind"] in kinds.values()]
        if matrices:
            views = [item for item in matrices if view is None or item["kind"] == kinds[view]]
            if root.is_file():
                views = [item for item in views if Path(item["path"]).resolve() == root.resolve()]
            if len(views) != 1:
                raise ViewSelectionError("无法唯一确定 02 预处理视图，请在外层参数 view 中按实际输入选择 linear 或 scaled")
            return str(verified_view_path(views[0], root.parent if root.is_file() else root))
    except ValueError as exc:
        raise ViewSelectionError(str(exc)) from exc
    if root.is_dir():
        raw = [item for item in available if item.get("kind") in {"statistics_input", "ms1_full"}
               and item.get("path")]
        paths = {verified_view_path(item, root) for item in raw}
        if len(paths) > 1:
            raise ViewSelectionError("来源记录指向不同的特征表，请绑定具体文件")
        if paths:
            return str(paths.pop())
    if root.is_file():
        if root.name in {"feature_table_linear.csv", "feature_table_model.csv"} and view:
            raise ViewSelectionError(f"02 来源记录缺失，不能核实指定视图: {root}")
        if not csv_has_mz_rt(root):
            raise ValueError(f"指定特征表缺少 mz/rt 或表头格式不合法: {root}")
        return str(root.resolve())
    candidates = list_csv(root)
    for path in candidates:
        if path.name in {"feature_table_linear.csv", "feature_table_model.csv"}:
            raise ViewSelectionError(f"02 来源记录缺失，不能按文件名选表: {path}")
        if path.name in FEATURE_TABLE_CANDIDATES and not csv_has_mz_rt(path):
            raise ValueError(f"指定产物缺少 mz/rt 或表头格式不合法: {path}")
    matches = complete_feature_views(p.resolve() for p in candidates
                                     if p.name not in SKIP_PEAK_TABLE_BASENAMES and csv_has_mz_rt(p))
    # materialize_stats_dir writes these two aliases from the same normalized frame.
    if (set(matches) == {path.resolve() for path in handoff_aliases}
            and (root / "handoff_note.txt").is_file()):
        return str(handoff_aliases[0].resolve())
    if len(matches) > 1:
        raise ValueError(f"特征表候选存在歧义，请指定具体文件: {[str(p) for p in matches]}")
    if matches:
        return str(matches[0])
    raise FileNotFoundError(f"特征表不存在或未找到含 m/z 与 RT 的特征表: {root}")


def resolve_spectra_mgf(
    input_dir: str | os.PathLike[str],
) -> str:
    """Only use the selected source. Ambiguous sets require an explicit file."""
    root = Path(input_dir)
    if root.is_file() and root.suffix.lower() == ".mgf" and root.stat().st_size:
        return str(root.resolve())
    matches = {path.resolve() for path in root.glob("*") if path.suffix.lower() == ".mgf"
               and path.is_file() and path.stat().st_size > 0}
    if len(matches) > 1:
        raise ValueError("多个 MGF 不能确定生产者，请指定文件")
    if not matches:
        raise FileNotFoundError(f"所选来源未找到 MGF: {root}")
    return str(matches.pop())


def resolve_named_file(input_path: str | os.PathLike[str], names: Iterable[str]) -> str:
    """只接受指定文件或指定目录内唯一的非空候选。"""
    path = Path(input_path)
    if path.is_file():
        if not path.stat().st_size:
            raise ValueError(f"指定文件为空: {path}")
        return str(path.resolve())
    if not path.is_dir():
        raise FileNotFoundError(f"指定来源不存在: {path}")
    allowed = set(names)
    matches = {p.resolve() for p in path.iterdir()
               if p.name in allowed and p.is_file() and p.stat().st_size}
    if not matches:
        raise FileNotFoundError(f"指定目录中未找到非空文件 {sorted(allowed)}: {path}")
    if len(matches) > 1:
        raise ValueError(f"文件候选存在歧义，请指定具体文件: {sorted(map(str, matches))}")
    return str(matches.pop())


def feature_ids_for_spectra(path) -> set[str]:
    """按唯一身份列读取特征编号，保留前导零。"""
    from src.table_contracts import read_table_header

    try:
        delimiter, header = read_table_header(path)
        columns = [c for c in header if column_key(c) in FEATURE_ALIASES["feature_id"]]
        if len(columns) != 1:
            raise ValueError(f"特征表缺少唯一特征 ID 列: {path}")
        with open(path, encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, delimiter=delimiter, strict=True)
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise ValueError("特征表缺少唯一表头")
            ids = set()
            for row in reader:
                key = (row.get(columns[0]) or "").strip()
                if not key or key in ids or None in row or None in row.values():
                    raise ValueError("特征表身份重复、缺失或行宽不一致")
                ids.add(key)
        if not ids:
            raise ValueError("特征表为空")
        return ids
    except csv.Error as exc:
        raise ValueError(f"特征表 CSV 格式错误: {path}: {exc}") from exc


def resolve_feature_table_for_id(
    input_dir: str | os.PathLike[str],
) -> str:
    root = Path(input_dir)
    diff = root / DIFFERENTIAL_TABLE
    if diff.is_file():
        keys = {column_key(c) for c in read_table(diff, nrows=0).columns}
        if not keys & FEATURE_ALIASES["feature_id"]:
            raise ValueError(f"鉴定输入表缺少特征 ID: {diff}")
        if any(p != diff and p.name not in SKIP_PEAK_TABLE_BASENAMES and csv_has_mz_rt(p)
               for p in list_csv(root)):
            raise ValueError("鉴定特征表候选存在歧义，请明确输入")
        return str(diff.resolve())
    return resolve_feature_table_csv(root)


def publish_table_copy(producer, src, dest, *, samples=None, features=None):
    """Bind only the selected upstream view to the actual exported rows and columns."""
    from src.measurement_provenance import write_feature_views
    from src.table_contracts import table_sha256

    target = dest / "feature_table.csv"
    copied = {**producer, "path": str(target.resolve()),
              "source_path": producer.get("source_path") or str(src.resolve()),
              "sha256": table_sha256(target)}
    for field, selected in (("sample_ids", samples), ("feature_ids", features)):
        if selected is not None:
            if not set(selected) <= set(producer[field]):
                raise ValueError(f"交接表 {field} 含上游没有登记的身份")
            copied[field] = list(selected)
    for field in ("measurement_state_path", "processing_audit_path", "feature_ids_path"):
        if producer.get(field):
            local = dest / "_provenance" / Path(producer[field]).name
            if local.is_file():
                copied[field] = str(local.resolve())
    write_feature_views(dest, [copied])


def _propagate_provenance(source_dir: Path, dest: Path) -> None:
    """上游来源记录由下游改写，必须独立复制。"""
    source = source_dir / "_provenance"
    if not source.is_dir():
        return
    target = Path(dest) / "_provenance"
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


def _handoff_directory(dest_dir) -> Path:
    """交接目录已有内容时，整套输入改用独立目录，避免混入上次的文件。"""
    dest = Path(dest_dir)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_symlink() or (dest.exists() and (not dest.is_dir() or any(dest.iterdir()))):
        return Path(tempfile.mkdtemp(prefix=f"{dest.name}_", dir=dest.parent))
    dest.mkdir(exist_ok=True)
    return dest


def _ramclust_coordinates(directory: Path, needed: list[str]):
    """优先读取代表峰。没有谱表时按原始特征与簇的映射取中位数。"""
    spectra = directory / "ramclust_compound_spectra.csv"
    if spectra.is_file():
        source = read_table(spectra)
        columns = {
            "mz": "main_peak_mz" if "main_peak_mz" in source else "mz_med",
            "rt_med": "main_peak_rt" if "main_peak_rt" in source else "rt_med",
        }
        names = {"compound": "feature_id", **{columns[c]: c for c in needed}}
        if not set(names).issubset(source):
            raise ValueError("RAMClust 谱表缺少 compound 或所需的 mz/rt 坐标")
        return source[list(names)].rename(columns=names)

    clusters = directory / "ramclust_clusters.csv"
    feature_table = directory / "feature_table.csv"
    if not clusters.is_file() or not feature_table.is_file():
        raise ValueError("RAMClust 缺少 mz/rt，需要同目录 compound_spectra 或 clusters + feature_table 映射")
    mapping = read_table(clusters)
    features, _ = normalize_feature_table(read_table(feature_table), require_samples=False)
    if not {"feature_id", "cluster"}.issubset(mapping):
        raise ValueError("RAMClust 簇表缺少 feature_id 或 cluster")
    joined = features[["feature_id", *needed]].merge(
        mapping[["feature_id", "cluster"]], on="feature_id", how="inner",
    )
    joined["feature_id"] = joined["cluster"].map(lambda c: f"C{int(c):04d}")
    return joined.groupby("feature_id", as_index=False)[needed].median()


def _load_ramclust_feature_table(matrix: Path):
    """只规范已选中的强度表，保留已有坐标。"""
    frame = read_table(matrix)
    if "compound" in frame:
        frame = frame.rename(columns={"compound": "feature_id"})
        frame = frame.rename(columns=lambda c: c.removeprefix("feature_table_"))
        if "rt" in frame and "rt_med" not in frame:
            frame = frame.rename(columns={"rt": "rt_med"})
        needed = [c for c in ("mz", "rt_med") if c not in frame]
        if needed:
            coordinates = _ramclust_coordinates(matrix.parent, needed)
            frame = frame.merge(coordinates, on="feature_id", how="left", validate="one_to_one")
    return normalize_feature_table(frame)[0]


def _stats_source(root: Path, dest: Path, view) -> Path:
    """保留已有的 RAMClust 矩阵读取能力，仅处理明确选中的来源。"""
    name = "ramclust_compound_intensities.csv"
    if root.is_file():
        matrices = [root] if root.name == name else []
    else:
        matrices = [p for p in (root / name, root / "ramclust" / name) if p.is_file()]
        if matrices:
            from src.measurement_provenance import load_table_views
            if load_table_views(root):
                return Path(resolve_feature_table_csv(root, view=view))
            if len(matrices) > 1 or any(
                p.name not in SKIP_PEAK_TABLE_BASENAMES and p.name != name and csv_has_mz_rt(p)
                for p in list_csv(root)
            ):
                raise ValueError("特征表和化合物矩阵候选存在歧义，请指定具体文件")
    if not matrices:
        return Path(resolve_feature_table_csv(root, view=view))

    matrix = matrices[0]
    frame = _load_ramclust_feature_table(matrix)
    target = dest / "_compound_input" / "feature_table.csv"
    target.parent.mkdir()
    frame.to_csv(target, index=False)
    for filename in (name, "ramclust_compound_spectra.csv", "ramclust_clusters.csv"):
        source = matrix.parent / filename
        if source.is_file():
            _link_or_copy(source, target.parent / "companions" / filename)
    return target


def materialize_stats_dir(
    input_dir: str | os.PathLike[str],
    dest_dir: str | os.PathLike[str],
    *,
    input_type: str = "feature_table",
    matrix_schema: object = None,
    metadata_path: str | os.PathLike[str] | None = None,
    view: str | None = None,
    sample_names: Iterable[str] | None = None,
    role_column=None, exclude_blanks=False, allow_missing_blanks: bool | None = None,
    matrix_input=None,
) -> str:
    """Write the same verified matrix under the statistical tools' legacy filenames."""
    from src.measurement_provenance import load_table_views, select_table_view
    from src.table_contracts import record_sample_selection, sample_name

    dest = _handoff_directory(dest_dir)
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
        for name in ("feature_table.csv", "feature_table_filtered_imputed.csv"):
            frame.to_csv(dest / name, index=False)
        if matrix_input is not None:
            matrix_input.update(matrix_samples=samples, selected_samples=samples, excluded_samples={})
        canonical_schema = canonical_matrix_schema(frame, samples)
        canonical_schema["provenance"] = {key: details[key] for key in ("quantity", "intensity_scale", "feature_entity")}
        (dest / SCHEMA_FILE).write_text(json.dumps(canonical_schema, ensure_ascii=False, indent=2), encoding="utf-8")
        source_schema = details["matrix_schema"]
        provenance = source_schema.get("provenance") or {}
        write_measurement_provenance(
            frame, samples, dest, source_path=str(dest / "feature_table.csv"),
            parent_dir=details["bound_path"],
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
    from src.quantitative_matrix import require_unmapped_table
    require_unmapped_table(root)
    if input_type != "feature_table":
        raise ValueError(f"unsupported_capability: statistical input_type={input_type}")
    src = _stats_source(root, dest, view)
    producer = select_table_view(src, load_table_views(src))
    roles = {}
    expected = [sample_name(s) for s in sample_names] if sample_names is not None else None
    if metadata_path:
        from src.metadata_roles import matrix_metadata

        _, ids, roles = matrix_metadata(metadata_path, role_column=role_column)
        if expected is not None and sorted(expected) != sorted(ids):
            raise ValueError("显式样本名与 metadata 不一致")
        expected = ids
    frame, samples = normalize_feature_table(
        read_table(src), metadata_ids=expected, roles=roles,
        allow_missing_blanks=(exclude_blanks if allow_missing_blanks is None else allow_missing_blanks),
        view_ids=producer.get("sample_ids", []) if producer else None, audit=matrix_input)
    if producer and producer.get("feature_ids") != frame.feature_id.astype(str).tolist():
        raise ValueError("生产者视图 feature_ids 与实际 CSV 不一致")
    if exclude_blanks:
        samples = [s for s in samples if roles.get(s) != "blank"]
        if not samples:
            raise ValueError("排除空白后没有可用样本")
        record_sample_selection(matrix_input, samples, roles)
    frame = frame[[*([column for column in ("feature_namespace", "feature_id", "mz", "rt_med") if column in frame]), *samples]]
    for name in ("feature_table_filtered_imputed.csv", "feature_table.csv"):
        frame.to_csv(dest / name, index=False)
    if (src.parent / "spectra.mgf").is_file():
        _link_or_copy(src.parent / "spectra.mgf", dest / "spectra.mgf")
    _propagate_provenance(src.parent, dest)
    if producer:
        publish_table_copy(producer, src, dest, samples=samples)
    (dest / "handoff_note.txt").write_text(f"stats_feature_table={src}\n", encoding="utf-8")
    return str(dest.resolve())


def materialize_identification_dir(
    input_dir: str | os.PathLike[str],
    dest_dir: str | os.PathLike[str],
    *,
    input_mgf: str | None = None,
    registered_tables: list[str] | None = None,
) -> str:
    """为鉴定工具准备固定名称的输入副本。已登记的谱图只使用同来源的配套表。"""
    if input_mgf is not None:
        explicit = Path(input_mgf)
        if not explicit.is_file() or explicit.stat().st_size == 0:
            raise FileNotFoundError(f"指定 MGF 不存在或为空: {input_mgf}")
        mgf = str(explicit.resolve())
    else:
        mgf = resolve_spectra_mgf(input_dir)
    if registered_tables is None:
        try:
            table = resolve_feature_table_for_id(input_dir)
        except FileNotFoundError:
            table = None
    elif len(registered_tables) > 1:
        raise ValueError("鉴定输入需要明确选择配套特征表")
    else:
        table = next(iter(registered_tables), None)
    from .mgf import read_spectra

    paired_ids = feature_ids_for_spectra(table) if table is not None else None
    n_spectra = 0
    features = {}
    for spectrum in read_spectra(mgf):
        n_spectra += 1
        if paired_ids is not None and spectrum.feature_id not in paired_ids:
            raise ValueError(f"MGF 特征身份与特征表不一致 {spectrum.feature_id!r}")
        if table is None:
            previous = features.setdefault(spectrum.feature_id, spectrum.precursor_mz)
            if previous != spectrum.precursor_mz:
                raise ValueError(f"同一特征对应多个前体质量，请提供配套表: {spectrum.feature_id}")
    dest = _handoff_directory(dest_dir)
    _link_or_copy(mgf, dest / DIFFERENTIAL_MGF)
    if table is not None:
        _link_or_copy(table, dest / DIFFERENTIAL_TABLE)
    else:
        import pandas as pd

        # 仅记录实际谱图身份与前体，不推测丰度。
        pd.DataFrame(list(features.items()), columns=["feature_id", "mz"]).to_csv(
            dest / DIFFERENTIAL_TABLE, index=False)
    _propagate_provenance(Path(mgf).parent, dest)
    (dest / "handoff_note.txt").write_text(
        f"mgf={mgf}\ntable={table}\n"
        f"n_spectra={n_spectra}\n",
        encoding="utf-8",
    )
    return str(dest.resolve())


def _link_or_copy(src: str | os.PathLike[str], dest: str | os.PathLike[str]) -> None:
    """只读输入优先链接。目标已存在时只复用同一文件或内容相同的文件。"""
    from src.table_contracts import table_sha256

    source = Path(src).resolve(strict=True)
    if not source.is_file() or not source.stat().st_size:
        raise ValueError(f"交接源不是有效的非空文件: {source}")
    target = Path(dest)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or target.is_symlink():
        if target.is_file() and (target.samefile(source) or table_sha256(source) == table_sha256(target)):
            return
        raise FileExistsError(f"交接目标已有不同内容: {target}")
    try:
        os.symlink(source, target)
        return
    except FileExistsError:
        raise
    except OSError:
        # 无法创建软链接时先写完整的临时副本。发布时绝不替换已有目标。
        with tempfile.NamedTemporaryFile(dir=target.parent) as temporary:
            shutil.copyfile(source, temporary.name)
            try:
                os.link(temporary.name, target)
            except FileExistsError:
                raise
            except OSError:
                # 不支持任何链接的文件系统仍可独占创建。失败目录不会交给下游。
                with target.open("xb") as output:
                    shutil.copyfileobj(temporary, output)
