"""C-layer scientific figure data views: read-only joins, display transforms, real clustering.

Only four plot types are supported (``hca_dendrogram``, ``annotated_heatmap``,
``annotated_network``, ``chemical_class_bar``).  Inputs are never modified; each view is
written under ``output_dir/scientific_data/<figure ordinal>``.  Every failure is reported
per figure in ``errors`` without inventing a fallback algorithm.

The public entry point is :func:`prepare_scientific_views`.

Two data contracts added for T4/T5:

* ``annotated_network`` classification reuses the step12 classifier
  (``_classify_compound``): a specific structure skeleton wins over broad name/Benzenoid
  fallbacks, and each node carries rule/confidence/glycoside/ambiguity/candidate-conflict
  columns.  Layout can be re-computed with ``layout_method`` (``component`` for
  connected-component layout) instead of silently reusing an existing ``network_layout.csv``.
  The node table also carries ``annotation_status`` (annotated/unannotated) and a real ``vip``
  value joined from ``vip_selected_features.csv`` when that file is available; the audit records
  ``annotated_nodes``, ``nodes_with_smiles`` and ``vip_values_attached`` so the renderer can pick
  representative focus nodes from real fields without inventing VIP or identity.
* :func:`load_explained_variance_axes` reads real ``pca_explained_variance.csv`` /
  ``plsda_explained_variance.csv`` values for axis labels.  PLS-DA only uses the X
  explained-variance column and never substitutes R²Y; missing values are not invented.

Heatmap selection contract (P1):

* ``annotated_heatmap`` accepts ``annotation_scope=all_selected|annotated_only`` orthogonal
  to ``selection=vip_only|joint``.  Missing ``annotation_scope`` keeps the historical
  ``annotated_only`` intersection; ``all_selected`` keeps every selected ID, marks
  unannotated rows ``unannotated`` (blank name, never fabricated) and errors if a selected
  ID is absent from the abundance table.
* The view writes ``feature_id_annotation_map.csv`` (``feature_id, compound_name,
  annotation_status, VIP, annotation_source, chemical_class, candidate_count,
  candidate_classes, candidate_class_conflict, mz, rt, rt_unit``) plus the legacy
  ``feature_annotations.csv`` (now with an extra ``annotation_status`` column).  RT uses
  the actual ``rt_med`` column when present; ``rt_unit`` is filled only when a unit is
  explicitly declared (``rt_unit`` column or a unit-bearing column name), never guessed.
  Data ``audit`` records ``annotation_scope``, ``annotation_file_status``,
  ``annotated_selected_ids``, ``unannotated_selected_ids``, ``rt_column`` and ``rt_unit``.

Abundance source contract (P2/C):

* ``annotated_heatmap`` resolves its matrix from the figure's own statistics selection.  The
  exact statistical input matrix (``statistical_input_features.csv``) that the run copies
  next to ``selection_path`` (under ``_canonical_inputs``) is preferred and read by explicit
  path, so ``_SKIP_DIRS`` never has to be relaxed globally.  Only when that source is absent
  does it fall back to imputed/batch-corrected matrices and finally to the raw
  ``feature_table.csv``.  Multiple candidates at the same priority are rejected, an explicit
  ``abundance_file`` always wins, and a non-finite matrix stays an error instead of being
  silently swapped for another table or zero-filled.

HCA sample identity contract (P2/C):

* ``pca_scores.csv`` written by R ``write.csv`` carries sample identities in row names: the
  leading column has an empty header (pandas ``Unnamed: 0``).  That canonical row-name marker
  is accepted as the sample ID; an arbitrary first column is never guessed, and missing or
  duplicate IDs still fail.
"""
from __future__ import annotations

import csv
import fnmatch
import hashlib
import json
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

from agent_c.compat.table_contracts import normalize_feature_table, read_table, sample_name

PLOT_TYPES = {"hca_dendrogram", "annotated_heatmap", "annotated_network", "chemical_class_bar", "feature_abundance"}
_TRANSFORMS = {"none", "log2p1", "log10"}
_ROW_SCALES = {"none", "zscore"}
_CLASSIFICATION_METHODS = {"existing", "heuristic"}
_LIBRARY_GLOB = "library_match_*_result.csv"
_SKIP_DIRS = {"agent_c_output", "_canonical_inputs", "_abc_handoff", "_handoff_input", "_failed_attempts", "scientific_data", "__pycache__", ".git"}
_NONBIO_ROLES = {"qc", "blank", "quality control", "quality_control", "qualitycontrol"}



class ViewError(Exception):
    """Explicit data-contract failure for a single figure."""


class _NotFound(ViewError):
    pass


class _Ambiguous(ViewError):
    pass


# --------------------------------------------------------------------------- helpers
def _casefold_map(frame: pd.DataFrame) -> dict[str, str]:
    return {str(c).strip().casefold(): c for c in frame.columns}


def _find_col(frame: pd.DataFrame, *names: str) -> str | None:
    mapping = _casefold_map(frame)
    for name in names:
        found = mapping.get(name.casefold())
        if found is not None:
            return found
    return None


def _clean(value: object) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _as_id(value: object) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, (int, float, np.integer, np.floating)) and float(value).is_integer():
        return str(int(value))
    return str(value).strip()


def _norm_sample(value: object) -> str:
    return sample_name(_as_id(value))


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def _matching(path: Path, patterns: list[str], exclude: list[Path]) -> bool:
    if not path.is_file():
        return False
    if any(_is_within(path, root) for root in exclude):
        return False
    if any(part in _SKIP_DIRS for part in path.parts):
        return False
    return any(fnmatch.fnmatch(path.name.casefold(), pat.casefold()) for pat in patterns)


def _find_unique(root: Path, patterns: list[str], *, exclude=(), restrict=None, explicit=None) -> Path:
    """Return the one matching file; explicit paths stay inside the run root."""
    from agent_c.compat.active_artifacts import current_artifact_filter
    is_current = current_artifact_filter(root)
    if explicit is not None:
        path = Path(explicit)
        if not path.is_absolute():
            path = Path(root) / path
        if not _is_within(path, Path(root)):
            raise ViewError(f"显式路径不在run根内: {explicit}")
        if not path.is_file():
            raise ViewError(f"显式文件不存在: {explicit}")
        if not is_current(path):
            raise ViewError(f"显式文件不是当前有效产物: {explicit}")
        return path
    exclude = list(exclude)
    bases = [Path(b) for b in restrict] if restrict else [Path(root)]
    found: list[Path] = []
    seen: set[str] = set()
    for base in bases:
        candidates = [base] if base.is_file() else (sorted(base.rglob("*")) if base.exists() else [])
        for candidate in candidates:
            if not is_current(candidate) or not _matching(candidate, patterns, exclude):
                continue
            key = str(candidate.resolve())
            if key not in seen:
                seen.add(key)
                found.append(candidate)
    if not found:
        raise _NotFound(f"未找到输入文件: {patterns}")
    if len(found) > 1:
        raise _Ambiguous("输入文件不唯一，禁止按同名第一个猜测: " + ", ".join(str(p) for p in found))
    return found[0]


def _find_optional(root: Path, patterns: list[str], **kwargs) -> Path | None:
    try:
        return _find_unique(root, patterns, **kwargs)
    except _NotFound:
        return None


def _resolve_dir(value: object, root: Path) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = Path(root) / path
    if not path.exists() or not path.is_dir():
        raise ViewError(f"目录不存在: {value}")
    if not _is_within(path, Path(root)):
        raise ViewError(f"显式目录不在run根内: {value}")
    return path


def _opt(figure: dict, *keys: str):
    for scope in (figure.get("plot_config_hint") or {}, figure, figure.get("inputs") or {}):
        for key in keys:
            if scope.get(key) is not None:
                return scope[key]
    return None


def _figure_config(figure: dict) -> dict:
    config: dict = {}
    for key in ("plot_config", "plot_config_hint", "config"):
        value = figure.get(key)
        if isinstance(value, dict):
            config.update(value)
    for key in ("selection", "transform", "row_scale", "components", "method", "metric",
                "classification_method", "annotation_scope", "row_label", "display_top_n",
                "page_size", "sample_group_bar"):
        if key in figure and key not in config:
            config[key] = figure[key]
    return config


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, Path):
        return str(value)
    return value


def _finite(series: pd.Series, label: str) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    if not np.isfinite(numeric.to_numpy(dtype=float)).all():
        raise ViewError(f"{label} 含非有限值")
    return numeric


def _nonbio_role(value: object) -> bool:
    return str(value).strip().casefold() in _NONBIO_ROLES


def _truthy(value: object) -> bool:
    return str(value).strip().casefold() in {"1", "true", "yes", "y", "t"}


def _meta_nonbio(row: pd.Series, sample_type_col: str | None, is_qc_col: str | None) -> bool:
    if is_qc_col is not None:
        value = row[is_qc_col]
        if not pd.isna(value):
            try:
                if float(value) != 0:
                    return True
            except (TypeError, ValueError):
                if _truthy(value):
                    return True
    if sample_type_col is not None:
        return _nonbio_role(_clean(row[sample_type_col]))
    return False


def _manifest_dirs(root: Path, exclude) -> dict:
    path = root / "artifact_manifest.json"
    if not path.is_file():
        return {}
    records = json.loads(path.read_text()).get("artifacts", [])
    result = {}
    for record in records:
        stage = str(record.get("producer_stage") or "").split(":")
        directory = Path(record.get("output_dir") or root)
        if len(stage) >= 2 and stage[1].isdigit() and _is_within(directory, root):
            result.setdefault(int(stage[1]), set()).add(str(directory))
    return result


def _restrict_for(figure: dict, root: Path, manifest: dict, *, explicit_dir, source_step):
    if explicit_dir is not None:
        return [_resolve_dir(explicit_dir, root)]
    if source_step and int(source_step) in manifest:
        return [Path(p) for p in manifest[int(source_step)]]
    return None


# --------------------------------------------------------------------------- annotations
def _score_col(frame: pd.DataFrame) -> str | None:
    exact = _find_col(frame, "score")
    if exact is not None:
        return exact
    for column in frame.columns:
        if "score" in str(column).casefold():
            return column
    return None


def _pick(primary: pd.DataFrame, first: str | None, second: str | None) -> pd.Series:
    left = primary[first].map(_clean) if first is not None else None
    right = primary[second].map(_clean) if second is not None else None
    if left is None:
        return right if right is not None else pd.Series("", index=primary.index)
    if right is None:
        return left
    return left.where(left.ne(""), right)


def _pick_first_clean(row: pd.Series, columns) -> str:
    for column in columns:
        if column is None:
            continue
        value = _clean(row[column])
        if value:
            return value
    return ""


def _structural_candidate_classes(work: pd.DataFrame, name_cols, smiles_cols) -> pd.Series:
    """候选表无类别列时，逐候选结构分类并合并该 feature 的不同类别（保留冲突）。"""
    from src.tools.step12_molecular_networking import _classify_compound

    per_feature: dict[str, list[str]] = {}
    for _, row in work.iterrows():
        name = _pick_first_clean(row, name_cols)
        smiles = _pick_first_clean(row, smiles_cols)
        if not name and not smiles:
            continue
        rec, _source, _conflict = _classify_compound(name=name, smiles=smiles)
        category = _category(rec)
        if not category:
            continue
        bucket = per_feature.setdefault(str(row["_id"]), [])
        if category not in bucket:
            bucket.append(category)
    return pd.Series(
        {fid: "|".join(categories) for fid, categories in per_feature.items()}, dtype=str)


def _load_annotations(path: Path) -> pd.DataFrame:
    """One primary candidate (max score row) per feature, keeping the full candidate row."""
    from agent_c.compat.annotation_contracts import normalize_annotations
    frame = normalize_annotations(read_table(path))
    id_col = _find_col(frame, "feature_id", "id")
    if id_col is None:
        raise ViewError(f"{path} 缺少 feature_id 列")
    score_col = _score_col(frame)
    if score_col is None:
        raise ViewError(f"{path} 缺少候选 score 列，无法确定主候选")
    name_cols = (_find_col(frame, "match"), _find_col(frame, "compound_name"))
    smiles_cols = (_find_col(frame, "ref_smiles"), _find_col(frame, "smiles"))
    if all(col is None for col in name_cols) and all(col is None for col in smiles_cols):
        raise ViewError(f"{path} 缺少名称/SMILES列")
    source_col = _find_col(frame, "annotation_source", "ref_library", "source")
    class_col = _find_col(frame, "chemical_class", "chemical_category")
    work = frame.copy()
    work["_id"] = work[id_col].map(_as_id)
    if (work["_id"] == "").any():
        raise ViewError(f"{path} 存在空 feature_id")
    work["_score"] = pd.to_numeric(work[score_col], errors="coerce")
    if not np.isfinite(work["_score"].to_numpy(dtype=float)).all():
        raise ViewError(f"{path} 候选 score 含非有限值")
    work["_class"] = work[class_col].map(_clean) if class_col is not None else ""
    if "annotation_source_file" in work:
        # Stable source order, followed by that source's own ranking. Never
        # compare SIRIUS/CFM-ID/library scores on a shared numeric scale.
        work["_rank"] = pd.to_numeric(work.get("candidate_rank"), errors="coerce")
        work = work.sort_values(["annotation_source_file", "_rank", "_score"],
                                ascending=[True, True, False], kind="mergesort", na_position="last")
    else:
        work = work.sort_values("_score", ascending=False, kind="mergesort", na_position="last")
    primary = work.drop_duplicates("_id", keep="first")
    counts = work.groupby("_id").size()
    if class_col is not None:
        candidate_classes = (
            work.loc[work["_class"].ne("")]
            .groupby("_id")["_class"]
            .agg(lambda values: "|".join(dict.fromkeys(values.tolist())))
        )
    else:
        # 无类别列：逐候选结构分类，按 feature 合并不同类别，候选行不当作新 feature。
        candidate_classes = _structural_candidate_classes(work, name_cols, smiles_cols)
    out = pd.DataFrame(index=pd.Index(primary["_id"].to_numpy(), name="feature_id"))
    out["compound_name"] = _pick(primary, *name_cols).to_numpy()
    out["smiles"] = _pick(primary, *smiles_cols).to_numpy()
    out["annotation_source"] = (primary[source_col].map(_clean).to_numpy()
                                if source_col else "library_match")
    out["chemical_class"] = (primary[class_col].map(_clean).to_numpy()
                             if class_col is not None else "")
    out["candidate_count"] = counts.reindex(out.index).to_numpy(dtype=int)
    for provenance in ("ref_id", "ref_library", "ref_accession", "ref_sources"):
        if provenance in primary:
            out[provenance] = primary[provenance].fillna("").to_numpy()
    # 候选类别审计：多候选类别冲突保留，供上层标明歧义（候选行数不是分子数）
    out["candidate_classes"] = candidate_classes.reindex(out.index).fillna("").to_numpy()
    out["candidate_class_conflict"] = [
        len([c for c in str(value).split("|") if c]) > 1
        for value in out["candidate_classes"]
    ]
    if "annotation_source_file" in work:
        # Cross-tool score scales are incomparable. A conflicting feature has
        # no privileged primary structure; retain the candidates for inspection.
        for fid, candidates in work.groupby("_id", sort=False):
            structures = candidates.get("candidate_structure_id", candidates["_id"]).nunique()
            conflict = structures > 1 and candidates.annotation_source_file.nunique() > 1
            out.loc[fid, "candidate_structure_conflict"] = bool(conflict)
            if conflict:
                out.loc[fid, ["compound_name", "smiles", "chemical_class"]] = ""
            out.loc[fid, "annotation_source"] = "|".join(dict.fromkeys(candidates.annotation_source.astype(str)))
    return out


def _find_annotation(root: Path, figure: dict, exclude) -> Path:
    return _find_unique(root, [_LIBRARY_GLOB], exclude=exclude,
                        explicit=_opt(figure, "annotation_file"))


_ABUNDANCE_STAT_INPUT_NAMES = ("statistical_input_features.csv",)
_ABUNDANCE_IMPUTED_GLOBS = (
    "feature_table_filtered_imputed.csv",
    "feature_table_lcms_preprocessed.csv",
    "missing_value_imputation_missforest_result.csv",
    "missing_value_imputation_bpca_result.csv",
)
_ABUNDANCE_PROCESSED_GLOBS = (
    "batch_effect_correction_metnormalizer_result.csv",
    "batch_effect_correction_waveica_result.csv",
    "batch_effect_correction_metabogroups_result.csv",
)
_ABUNDANCE_RAW_GLOBS = ("feature_table.csv",)


def _statistical_input_matrix(root: Path, selection_path) -> Path | None:
    """Resolve the exact statistical input matrix beside the selected statistics.

    The run copies that matrix next to ``selection_path`` under ``_canonical_inputs`` with a
    canonical name.  Those directories are skipped by global discovery on purpose, so the
    canonical path is read explicitly instead of relaxing ``_SKIP_DIRS``.  ``selection_path``
    itself is never inside an output directory, so probing its own directory stays safe.
    When several canonical candidates exist, that is an ambiguity, not a licence to guess.
    """
    if selection_path is None:
        return None
    base = Path(selection_path).parent
    hits: list[Path] = []
    seen: set[str] = set()
    for directory in (base / "_canonical_inputs", base / "_provenance", base):
        for name in _ABUNDANCE_STAT_INPUT_NAMES:
            candidate = directory / name
            if not candidate.is_file() or not _is_within(candidate, root):
                continue
            key = str(candidate.resolve())
            if key not in seen:
                seen.add(key)
                hits.append(candidate)
    if len(hits) > 1:
        # Some producers retain byte-identical canonical and provenance copies.
        # They are one source of evidence, not two competing matrices. Keep the
        # canonical copy when hashes agree; reject only genuinely divergent data.
        hashes = {}
        for candidate in hits:
            hashes.setdefault(hashlib.sha256(candidate.read_bytes()).hexdigest(), []).append(candidate)
        if len(hashes) == 1:
            canonical = [p for p in hits if p.parent.name == "_canonical_inputs"]
            return canonical[0] if canonical else hits[0]
        raise _Ambiguous("统计输入矩阵候选不唯一: " + ", ".join(str(p) for p in hits))
    return hits[0] if hits else None


def _find_from_sources(root: Path, patterns, *, prefer, exclude) -> Path | None:
    """Search the figure's own statistics directory first, then the whole run root."""
    for base in prefer:
        found = _find_optional(root, patterns, exclude=exclude, restrict=[base])
        if found is not None:
            return found
    return _find_optional(root, patterns, exclude=exclude)


def _find_abundance(root: Path, figure: dict, exclude, *, selection_path=None) -> Path:
    """Pick the abundance matrix for this heatmap without silently downgrading the source.

    Priority: explicit ``abundance_file`` > exact statistical input matrix beside the figure's
    selection > batch-corrected matrix > imputed matrix > raw ``feature_table.csv``.  A bad
    chosen matrix must surface later as an error; it is never swapped for another table.
    """
    explicit = _opt(figure, "abundance_file")
    if explicit is not None:
        return _find_unique(root, [], exclude=exclude, explicit=explicit)
    prefer = [Path(selection_path).parent] if selection_path is not None else []
    canonical = _statistical_input_matrix(root, selection_path)
    if canonical is not None:
        return canonical
    for patterns in (_ABUNDANCE_PROCESSED_GLOBS, _ABUNDANCE_IMPUTED_GLOBS):
        found = _find_from_sources(root, patterns, prefer=prefer, exclude=exclude)
        if found is not None:
            return found
    found = _find_from_sources(root, _ABUNDANCE_RAW_GLOBS, prefer=prefer, exclude=exclude)
    if found is not None:
        return found
    raise _NotFound(
        "未找到丰度表(统计输入/插补矩阵/batch_effect_correction_metnormalizer_result.csv "
        "或 feature_table.csv)")


# --------------------------------------------------------------------------- HCA
def _pc_columns(frame: pd.DataFrame) -> list[str]:
    pairs = []
    for column in frame.columns:
        match = re.fullmatch(r"pc(\d+)", str(column).strip().casefold())
        if match:
            pairs.append((int(match.group(1)), column))
    return [column for _, column in sorted(pairs)]


# R write.csv writes row names into an unnamed leading column; pandas names it ``Unnamed: 0``.
# Only these explicit row-name markers are accepted, never an arbitrary first column.
_ROWNAME_HEADERS = {"unnamed: 0", "row.names", "row_names", "rownames", "rowname"}


def _rowname_sample_column(frame: pd.DataFrame) -> str | None:
    """Return the leading column only when it is a canonical R row-name marker."""
    if not len(frame.columns):
        return None
    first = str(frame.columns[0]).strip().strip('"').casefold()
    return frame.columns[0] if first in _ROWNAME_HEADERS else None


# --------------------------------------------------------------------------- explained variance
# 真实解释率 CSV（PCA/PLS-DA）接入轴语义：PLS 只取 X 解释率，不用 R²Y 冒充。
_EXPLAINED_VARIANCE_GLOBS = {
    "pca": ["pca_explained_variance.csv"],
    "plsda": [
        "plsda_explained_variance.csv",
        "pls_explained_variance.csv",
        "plsda_explained_variance_ratio.csv",
    ],
}
_PLS_X_VARIANCE_NAMES = (
    "x_explained_variance_ratio", "x_explained_variance", "explained_variance_x",
    "x_variance_ratio", "x_variance", "r2x", "r2_x", "variance_x",
)
_PLS_Y_VARIANCE_NAMES = (
    "r2y", "r2_y", "r2y_cum", "y_explained_variance", "explained_variance_y", "variance_y",
)
_GENERIC_VARIANCE_NAMES = (
    "explained_variance_ratio", "explained_variance", "variance_ratio",
    "explained_variance_pct", "proportion_of_variance", "pct_variance",
)
_METRIC_NAMES = ("metric", "measure", "statistic", "variance_type", "type", "quantity", "term")
_VALUE_NAMES = ("value", "variance", "explained_variance", "explained_variance_ratio",
                "proportion", "percent", "pct")


def _normalized_columns(frame: pd.DataFrame) -> dict[str, str]:
    """列名归一化：忽略大小写、空格、连字符与下划线，兼容 camelCase。"""
    return {
        re.sub(r"[\s\-_]+", "", str(c).strip().casefold()): c
        for c in frame.columns
    }


def _find_normalized(frame: pd.DataFrame, names: tuple[str, ...]) -> str | None:
    mapping = _normalized_columns(frame)
    for name in names:
        found = mapping.get(re.sub(r"[\s\-_]+", "", name.casefold()))
        if found is not None:
            return found
    return None


def _column_is_percent(column: object) -> bool:
    """按列名显式判断单位，不用数值大小猜测：含 percent/pct 视为百分数。"""
    name = re.sub(r"[\s\-_]+", "", str(column).casefold())
    return "percent" in name or "pct" in name


def _to_percent(values: pd.Series, column: object) -> pd.Series:
    """把解释率列转成百分数：ratio/fraction 列 ×100，percent/pct 列原值。"""
    numeric = pd.to_numeric(values, errors="coerce")
    if _column_is_percent(column):
        return numeric
    return numeric * 100.0


def _variance_series(frame: pd.DataFrame, method: str) -> tuple[str | None, str | None, bool]:
    """返回 (选用列, 被排除的 R²Y 列, 是否假定 X)。PLS 明确不使用 R²Y。"""
    if method == "plsda":
        x_col = _find_normalized(frame, _PLS_X_VARIANCE_NAMES)
        y_col = _find_normalized(frame, _PLS_Y_VARIANCE_NAMES)
        generic = _find_normalized(frame, _GENERIC_VARIANCE_NAMES)
        if x_col is not None:
            return x_col, y_col, False
        if generic is not None and y_col is None:
            return generic, y_col, True
        return None, y_col, False
    return _find_normalized(frame, _GENERIC_VARIANCE_NAMES), None, False


def _long_variance_series(frame: pd.DataFrame, method: str):
    metric_col = _find_col(frame, *_METRIC_NAMES)
    value_col = _find_col(frame, *_VALUE_NAMES)
    if metric_col is None or value_col is None:
        return None
    metrics = frame[metric_col].map(_clean)
    wanted = None
    if method == "plsda":
        for metric in metrics.unique():
            low = str(metric).casefold()
            if metric and ("x" in low or "r2x" in low) and "y" not in low:
                wanted = metric
                break
        if wanted is None:
            return None
    else:
        unique = [m for m in metrics.unique() if m]
        if not unique:
            return None
        wanted = unique[0]
    return frame.loc[metrics == wanted], value_col


def _component_labels(frame: pd.DataFrame, method: str, count: int) -> list[str]:
    comp_col = _find_col(frame, "component", "pc", "principal_component", "comp",
                         "lv", "latent_variable", "dimension", "component_id")
    if comp_col is not None:
        return [_clean(v) for v in frame[comp_col].tolist()]
    prefix = "PC" if method == "pca" else "Component"
    return [f"{prefix}{i + 1}" for i in range(count)]


def _read_explained_variance(path: Path, method: str) -> dict:
    frame = read_table(path)
    numeric_col, r2y_col, assumed = _variance_series(frame, method)
    note = ""
    value_col = ""
    if numeric_col is not None:
        labels = _component_labels(frame, method, len(frame))
        values = _to_percent(frame[numeric_col], numeric_col)
    else:
        long = _long_variance_series(frame, method)
        if long is None:
            return {"source": str(path), "method": method, "labels": [], "values_pct": [],
                    "unavailable": True,
                    "note": "未找到 X 解释率列（PLS 拒绝使用 R²Y）" if r2y_col else "未找到解释率列"}
        long_frame, value_col = long
        labels = _component_labels(long_frame, method, len(long_frame))
        values = _to_percent(long_frame[value_col], value_col)
    pairs = [
        (label, float(value))
        for label, value in zip(labels, values.tolist())
        if label and pd.notna(value)
    ]
    if assumed:
        note = "PLS 文件未区分 X/R²Y，使用未标注 explained_variance 列并假定为 X 解释率"
    unit_col = numeric_col if numeric_col is not None else value_col
    return {
        "source": str(path), "method": method,
        "labels": [label for label, _ in pairs],
        "values_pct": [value for _, value in pairs],
        "r2y_column": str(r2y_col) if r2y_col else "",
        "unit": "percent" if _column_is_percent(unit_col) else "ratio",
        "unit_column": str(unit_col) if unit_col else "",
        "note": note,
    }


def load_explained_variance_axes(
    results_dir, method, *, figure=None, exclude=(), scores_path=None,
) -> dict | None:
    """读取真实解释率 CSV，返回可直接用于轴名的标签（缺值不编造）。

    method="pca" 取各主成分解释率；method="plsda"（别名 pls/pls_da）只取 X 解释率，
    明确拒绝 R²Y。找不到文件返回 None；文件存在但无可信列时返回 unavailable 记录。
    """
    method_norm = "plsda" if str(method).casefold() in {"plsda", "pls", "pls_da"} else "pca"
    root = Path(results_dir)
    exclude = list(exclude)
    explicit = _opt(figure, "explained_variance_file") if isinstance(figure, dict) else None
    path: Path | None = None
    try:
        if explicit is not None:
            path = _find_unique(root, [], exclude=exclude, explicit=explicit)
        elif scores_path is not None:
            for pattern in _EXPLAINED_VARIANCE_GLOBS[method_norm]:
                candidate = Path(scores_path).parent / pattern
                if candidate.is_file():
                    path = candidate
                    break
        if path is None:
            path = _find_optional(
                root, _EXPLAINED_VARIANCE_GLOBS[method_norm], exclude=exclude,
            )
    except (ViewError, OSError):
        path = None
    if path is None:
        return None
    try:
        data = _read_explained_variance(path, method_norm)
    except Exception as exc:  # noqa: BLE001 - optional display metadata
        return {"source": str(path), "method": method_norm, "labels": [], "values_pct": [],
                "unavailable": True, "note": f"{type(exc).__name__}: {exc}"}
    data["method"] = method_norm
    data["x_only"] = method_norm == "plsda"
    axis_labels = []
    for label, value in zip(data.get("labels", []), data.get("values_pct", [])):
        if method_norm == "plsda":
            axis_labels.append(f"{label} (X variance {value:.2f}%)")
        else:
            axis_labels.append(f"{label} ({value:.2f}%)")
    data["axis_labels"] = axis_labels
    if not axis_labels:
        data["unavailable"] = True
        data.setdefault("note", "解释率列为空")
    return data


def _hca_view(figure: dict, root: Path, view_dir: Path, exclude, metadata_csv) -> dict:
    from scipy.cluster.hierarchy import linkage

    config = _figure_config(figure)
    restrict = _restrict_for(figure, root, _manifest_dirs(root, exclude),
                             explicit_dir=_opt(figure, "stats_dir"),
                             source_step=_opt(figure, "source_step"))
    path = _find_unique(root, ["pca_scores.csv"], exclude=exclude, restrict=restrict)
    frame = read_table(path)
    mapping = _casefold_map(frame)
    sample_col = mapping.get("sample")
    if sample_col is None:
        # mixOmics/R write.csv puts the sample identity in the unnamed row-name column.
        sample_col = _rowname_sample_column(frame)
    if sample_col is None:
        raise ViewError("pca_scores.csv 缺少 Sample 列（也无规范R行名列）")
    group_col = mapping.get("originalgroup") or mapping.get("group")
    role_col = mapping.get("role")
    pc_cols = _pc_columns(frame)
    if not pc_cols:
        raise ViewError("pca_scores.csv 未找到 PC* 主成分列")
    if frame[sample_col].isna().any() or frame[sample_col].duplicated().any():
        raise ViewError("PCA样本ID缺失或重复")

    requested = int(config.get("components", 4) or 4)
    if requested < 1:
        raise ViewError("components必须为正整数")
    used = pc_cols[:min(requested, len(pc_cols))]
    df = pd.DataFrame({"Sample": frame[sample_col].map(_as_id)})
    for column in used:
        df[column] = _finite(frame[column], f"主成分列 {column}").to_numpy(dtype=float)
    if not np.isfinite(df[used].to_numpy(dtype=float)).all():
        raise ViewError("主成分含非有限值")
    df["_role"] = frame[role_col].map(_clean) if role_col else ""
    df["_group"] = frame[group_col].map(_clean) if group_col else ""
    df["_nonbio"] = df["_role"].map(_nonbio_role)

    audit = {"input": str(path), "components_requested": requested, "components_used": len(used)}
    if metadata_csv is not None:
        meta = read_table(metadata_csv)
        meta_sample = _find_col(meta, "sample", "sample_name", "sample_id")
        if meta_sample is None:
            raise ViewError("metadata 缺少 Sample 列")
        meta = meta.assign(_s=meta[meta_sample].map(_norm_sample))
        if meta["_s"].duplicated().any():
            raise ViewError("metadata Sample 重复")
        lookup = meta.set_index("_s")
        sample_type = _find_col(meta, "sampletype", "sample_type")
        is_qc = _find_col(meta, "is_qc", "isqc")
        normalized = df["Sample"].map(_norm_sample)
        if sample_type is not None or is_qc is not None:
            missing = [s for s in normalized if s not in lookup.index]
            if missing:
                raise ViewError(f"metadata 未覆盖pca样本: {missing}")
            meta_nb = normalized.map(lambda s: _meta_nonbio(lookup.loc[s], sample_type, is_qc))
            declared = df["_role"].ne("")
            conflict = declared & (df["_nonbio"].to_numpy() != meta_nb.to_numpy())
            if conflict.any():
                raise ViewError("Role与metadata QC角色冲突: " + ", ".join(df.loc[conflict, "Sample"]))
            df["_nonbio"] = meta_nb.to_numpy()
            df.loc[~declared, "_role"] = np.where(meta_nb[~declared], "qc", "sample")
            audit["metadata_role_coverage"] = "checked"
        group_map_col = _find_col(meta, "originalgroup", "group")
        if group_map_col is not None:
            groups = {s: _clean(lookup.loc[s, group_map_col]) for s in lookup.index}
            blank = df["_group"].eq("")
            df.loc[blank, "_group"] = normalized[blank].map(groups).fillna("")

    kept = df[~df["_nonbio"]].reset_index(drop=True)
    if kept.empty:
        raise ViewError("排除QC/blank后没有可聚类样本")
    matrix = kept[used].to_numpy(dtype=float)
    method = str(config.get("method", "ward"))
    metric = str(config.get("metric", "euclidean"))
    tree = linkage(matrix, method=method, metric=metric)
    pd.DataFrame(tree, columns=["left", "right", "distance", "count"]).to_csv(
        view_dir / "hca_linkage.csv", index=False)
    pd.DataFrame({"Sample": kept["Sample"], "Group": kept["_group"]}).to_csv(
        view_dir / "hca_samples.csv", index=False)
    audit.update({"method": method, "metric": metric,
                  "excluded_samples": df.loc[df["_nonbio"], "Sample"].tolist(),
                  "samples": kept["Sample"].tolist()})
    # 真实解释率 CSV（若与 pca_scores.csv 同目录）接入轴语义；缺值不编造
    explained = load_explained_variance_axes(
        root, "pca", figure=figure, exclude=exclude, scores_path=path)
    if explained is not None:
        audit["explained_variance"] = explained
    return {"data_files": {"hca_linkage.csv": str(view_dir / "hca_linkage.csv"),
                           "hca_samples.csv": str(view_dir / "hca_samples.csv")},
            "audit": audit}


# --------------------------------------------------------------------------- samples/transform
def _sample_roles(sample_cols: list[str], metadata_csv, root: Path, exclude, audit: dict):
    nonbio: set[str] = set()
    groups: dict[str, str] = {}
    if metadata_csv is not None:
        meta = read_table(metadata_csv)
        meta_sample = _find_col(meta, "sample", "sample_name", "sample_id")
        if meta_sample is None:
            raise ViewError("metadata 缺少 Sample 列")
        meta = meta.assign(_s=meta[meta_sample].map(_norm_sample))
        if meta["_s"].duplicated().any():
            raise ViewError("metadata Sample 重复")
        lookup = meta.set_index("_s")
        missing = [s for s in sample_cols if s not in lookup.index]
        if missing:
            raise ViewError(f"metadata 未覆盖丰度样本: {missing}")
        sample_type = _find_col(meta, "sampletype", "sample_type")
        is_qc = _find_col(meta, "is_qc", "isqc")
        group_col = _find_col(meta, "originalgroup", "group")
        for sample in sample_cols:
            row = lookup.loc[sample]
            if _meta_nonbio(row, sample_type, is_qc):
                nonbio.add(sample)
            if group_col is not None:
                groups[sample] = _clean(row[group_col])
        audit["role_source"] = "metadata"
    else:
        pca = _find_optional(root, ["pca_scores.csv"], exclude=exclude)
        if pca is not None:
            frame = read_table(pca)
            mapping = _casefold_map(frame)
            sample_col = mapping.get("sample")
            role_col = mapping.get("role")
            group_col = mapping.get("originalgroup") or mapping.get("group")
            if sample_col is not None:
                identities = frame[sample_col].map(_norm_sample)
                if identities.duplicated().any() or not set(sample_cols) <= set(identities):
                    raise ViewError("PCA样本角色重复或未覆盖丰度样本")
                for _, row in frame.iterrows():
                    sample = _norm_sample(row[sample_col])
                    if sample in sample_cols and role_col is not None and _nonbio_role(row[role_col]):
                        nonbio.add(sample)
                    if group_col is not None:
                        groups.setdefault(sample, _clean(row[group_col]))
                audit["role_source"] = "pca_fallback"
                audit["pca_covered"] = len(set(sample_cols) & set(
                    map(_norm_sample, frame[sample_col]))) if sample_col is not None else 0
            else:
                raise ViewError("PCA角色表缺少Sample列")
        else:
            audit["role_source"] = "none"
    audit["samples_excluded"] = sorted(nonbio)
    return [s for s in sample_cols if s not in nonbio], groups


def _apply_display(values: pd.DataFrame, config: dict, audit: dict) -> pd.DataFrame:
    transform = str(config.get("transform", "log2p1"))
    if transform not in _TRANSFORMS:
        raise ViewError(f"不支持的 transform: {transform}")
    row_scale = str(config.get("row_scale", "zscore"))
    if row_scale not in _ROW_SCALES:
        raise ViewError(f"不支持的 row_scale: {row_scale}")
    if not np.isfinite(values.to_numpy(dtype=float)).all():
        raise ViewError("丰度矩阵含非有限值")
    if transform == "log2p1":
        if (values < 0).any().any():
            raise ViewError("存在负丰度，拒绝 log2p1 变换")
        values = np.log2(values + 1.0)
    elif transform == "log10":
        if (values <= 0).any().any():
            raise ViewError("存在非正丰度，拒绝 log10 变换；不隐式添加伪计数")
        values = np.log10(values)
    if not np.isfinite(values.to_numpy(dtype=float)).all():
        raise ViewError("变换后出现非有限值")
    constants: list[str] = []
    if row_scale == "zscore":
        mean = values.mean(axis=1)
        std = values.std(axis=1, ddof=0)
        constants = [str(i) for i in values.index[std.eq(0)]]
        if not np.isfinite(mean).all() or not np.isfinite(std).all():
            raise ViewError("显示行均值/标准差非有限")
        varying = std.ne(0)
        values.loc[varying] = values.loc[varying].sub(mean[varying], axis=0).div(std[varying], axis=0)
        values.loc[~varying] = 0.0
    if not np.isfinite(values.to_numpy(dtype=float)).all():
        raise ViewError("行标准化后出现非有限值")
    audit.update({"transform": transform, "row_scale": row_scale,
                  "constant_features": constants})
    if row_scale == "zscore":
        audit["row_scale_definition"] = "(value-row_mean)/row_std(ddof=0); constant rows=0"
    return values


def _empty_annotations() -> pd.DataFrame:
    """无注释文件或零命中时的空注释表，避免把读取异常当成注释命中。"""
    index = pd.Index([], name="feature_id", dtype=object)
    return pd.DataFrame(
        {
            "compound_name": pd.Series(dtype=object),
            "smiles": pd.Series(dtype=object),
            "annotation_source": pd.Series(dtype=object),
            "chemical_class": pd.Series(dtype=object),
            "candidate_count": pd.Series(dtype=int),
            "candidate_classes": pd.Series(dtype=object),
            "candidate_class_conflict": pd.Series(dtype=bool),
        },
        index=index,
    )


def _retention_time_unit(column: object) -> str:
    """仅当列名明确含时间单位词时返回单位，其余留空而不猜测（如 rt_min 可能是最小值）。"""
    name = re.sub(r"[\s\-_]+", "", str(column).casefold())
    if "minute" in name:
        return "min"
    if "second" in name or name.endswith("sec") or name.endswith("secs"):
        return "s"
    if "hour" in name or name.endswith("hr") or name.endswith("hrs"):
        return "h"
    return ""


def rebuild_ranked_heatmap_display(frame: pd.DataFrame, producer_dir, transform: str) -> pd.DataFrame:
    """Transform raw canonical abundance for the SAME saved ranked population.

    A saved display matrix supplies identities only. Its values are never
    inverted or treated as unscaled input, and VIP thresholds are not reapplied.
    """
    root = Path(producer_dir).resolve()
    source = Path(str(frame.attrs.get("source_path") or ""))
    if (frame.attrs.get("producer_dir") != str(root) or not source.is_file()
            or not _is_within(source, root)
            or hashlib.sha256(source.read_bytes()).hexdigest() != frame.attrs.get("source_sha256")):
        raise ViewError("Ranked heatmap source identity/provenance does not match this producer")
    canonical = _statistical_input_matrix(root, source)
    audit_path = root / "method_audit.json"
    if canonical is None or not audit_path.is_file():
        raise ViewError("No audited raw canonical heatmap input; provided display values cannot establish the requested transform")
    try:
        producer = json.loads(audit_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ViewError(f"Cannot read raw heatmap producer audit: {audit_path}") from exc
    if not isinstance(producer, dict) or producer.get("transform_method") not in _TRANSFORMS:
        raise ViewError("Raw heatmap producer audit does not establish its transform contract")
    with canonical.open(encoding="utf-8-sig", newline="") as handle:
        header = next(csv.reader(handle), [])
    if len(set(header)) != len(header):
        raise ViewError("Raw canonical heatmap input has duplicate column/sample identities")
    raw = pd.read_csv(canonical, dtype={"feature_id": str})
    if ("feature_id" not in raw or raw.feature_id.isna().any() or raw.feature_id.str.strip().eq("").any()
            or raw.feature_id.duplicated().any()):
        raise ViewError("Raw canonical heatmap input requires unique non-empty feature identities")
    features, samples = list(frame.index.astype(str)), list(frame.columns.astype(str))
    if (len(set(features)) != len(features) or len(set(samples)) != len(samples)
            or not set(features) <= set(raw.feature_id) or not set(samples) <= set(raw.columns)):
        raise ViewError("Raw canonical heatmap input does not cover the exact ranked feature/sample identities")
    try:
        values = raw.set_index("feature_id").loc[features, samples].apply(pd.to_numeric, errors="raise")
    except (TypeError, ValueError) as exc:
        raise ViewError("Raw canonical heatmap abundance is not numeric") from exc
    display_audit = {}
    values = _apply_display(values.copy(), {"transform": transform, "row_scale": "none"}, display_audit)
    values.attrs.update(frame.attrs)
    values.attrs.update({
        "display_source": "canonical_raw", "display_transform": transform,
        "value_label": {"none": "Input measurement scale", "log2p1": "log2(x+1)", "log10": "log10(x)"}[transform],
        "display_reconstruction": {
            "selection_file": str(source), "abundance_file": str(canonical),
            "raw_abundance_file": str(canonical), "raw_abundance_sha256": hashlib.sha256(canonical.read_bytes()).hexdigest(),
            "method_audit_file": str(audit_path), "method_audit_sha256": hashlib.sha256(audit_path.read_bytes()).hexdigest(),
            "source_files_sha256": {"selection_file": frame.attrs["source_sha256"],
                                    "abundance_file": hashlib.sha256(canonical.read_bytes()).hexdigest(),
                                    "method_audit": hashlib.sha256(audit_path.read_bytes()).hexdigest()},
            "raw_input_definition": "Canonical statistical input before model transform/scale; upstream processing retained",
            "provided_feature_ids": features, "provided_sample_ids": samples,
            "provided_population_preserved": True, "values_reconstructed_from_display": False,
        },
    })
    return values


def _resolve_heatmap_transform(config: dict, producer_dir: Path, *, legacy_default: str) -> tuple[dict, dict]:
    """Resolve display intent from this selection's producer, without touching values."""
    resolved = dict(config)
    audit_path = producer_dir / "method_audit.json"
    declared = None
    if audit_path.is_file():
        try:
            producer = json.loads(audit_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ViewError(f"Cannot read producer heatmap audit: {audit_path}: {exc}") from exc
        if not isinstance(producer, dict):
            raise ViewError(f"Producer heatmap audit must be an object: {audit_path}")
        declared = producer.get("transform_method")
        if declared is not None and (not isinstance(declared, str) or declared not in _TRANSFORMS):
            raise ViewError(f"Unsupported producer heatmap transform: {declared!r}")
    if "transform" in resolved:
        source = "explicit"
    elif declared is not None:
        resolved["transform"] = declared
        source = "producer_method_audit"
    else:
        resolved["transform"] = legacy_default
        source = "default_none" if legacy_default == "none" else "legacy_default"
    return resolved, {"producer_dir": str(producer_dir.resolve()),
                      "producer_transform": declared,
                      "transform_source": source,
                      "default_origin": "producer" if source == "producer_method_audit" else source}


def prepare_generic_heatmap_view(figure: dict, producer_dir, view_dir, metadata_csv=None) -> dict:
    """Honor explicit generic heatmap science using the existing selection/view contract.

    The caller has already resolved the producer. Discovery is deliberately confined to that
    directory; display choices cannot select a different model or invent annotations.
    Legacy generic plots without scientific hints keep their separate historical path.
    """
    root, view_dir = Path(producer_dir).resolve(), Path(view_dir).resolve()
    config = {"selection": "vip_only", "annotation_scope": "all_selected",
              "row_label": "feature_id", "row_scale": "none",
              **_figure_config(figure)}
    requested = _figure_config(figure)
    source_file = config.get("source_file")
    expected_selection = {"heatmap_differential_matrix.csv": "joint",
                          "heatmap_top_vip_matrix.csv": "vip_only"}.get(source_file)
    if source_file is not None and expected_selection is None:
        raise ViewError(f"Unsupported explicit heatmap source_file: {source_file!r}")
    if expected_selection and "selection" not in requested:
        config["selection"] = expected_selection
    if expected_selection and config["selection"] != expected_selection:
        raise ViewError("heatmap source_file contradicts explicit selection")
    for key in ("group_samples", "cluster_rows", "cluster_columns", "sample_group_bar", "auto_page"):
        if key in config and not isinstance(config[key], bool):
            raise ViewError(f"{key} must be a boolean")
    if config.get("cluster_columns"):
        raise ViewError("cluster_columns=True is not supported by the heatmap renderer")
    for key in ("display_top_n", "page_size"):
        if key in config and (isinstance(config[key], bool)
                              or not isinstance(config[key], int) or config[key] < 1):
            raise ViewError(f"{key} must be a positive integer")
    selection_pattern = ("vip_selected_features.csv" if config["selection"] == "vip_only"
                         else "statistical_analysis_*_differential.csv")
    selection_path = _find_optional(root, [selection_pattern], exclude=[view_dir])
    selection_dir = selection_path.parent if selection_path is not None else root
    config, display_resolution = _resolve_heatmap_transform(
        config, selection_dir, legacy_default="none")
    view_dir.mkdir(parents=True, exist_ok=True)
    local_figure = {**figure, "stats_dir": str(root), "plot_config_hint": config}
    # stats_dir in the figure-level options must also override a stale hint.
    local_figure["plot_config_hint"]["stats_dir"] = str(root)
    display_source = "canonical_raw"
    display_transform = config["transform"]
    # Some historical producers publish only their already transformed display matrix.
    # It is valid for an explicit saved selection only when its declared scale matches;
    # never treat that matrix (or _ropls_inputs) as raw and transform it a second time.
    try:
        _find_abundance(root, local_figure, [view_dir], selection_path=selection_path)
    except ViewError as exc:
        if "未找到丰度表" not in str(exc) or config.get("abundance_file"):
            raise
        display_name = (source_file or ("heatmap_top_vip_matrix.csv"
                       if config["selection"] == "vip_only" else "heatmap_differential_matrix.csv"))
        display_path = selection_dir / display_name
        if not display_path.is_file() or display_resolution["producer_transform"] != display_transform:
            raise ViewError("No raw heatmap source; provided display scale does not establish requested transform") from exc
        local_figure["plot_config_hint"]["abundance_file"] = str(display_path)
        local_figure["plot_config_hint"]["transform"] = "none"
        display_source = "as_provided"
    outcome = _heatmap_view(local_figure, root, view_dir, [view_dir], metadata_csv,
                            display_resolution=display_resolution)
    audit = outcome["audit"]
    audit["display_source"] = display_source
    audit["n_samples"] = audit.get("samples")
    if display_source == "as_provided":
        audit["transform"] = display_transform
        audit["value_transform"] = "none: producer display transform already applied"
        audit["producer_transform"] = display_transform
        audit.setdefault("transformations", []).insert(0, "provided display matrix; no repeated producer transform")
    audit["plot_type"] = "heatmap_vip"
    (view_dir / "data_audit.json").write_text(
        json.dumps(_jsonable(audit), ensure_ascii=False, indent=2), encoding="utf-8")
    return outcome


def _heatmap_view(figure: dict, root: Path, view_dir: Path, exclude, metadata_csv, *,
                  display_resolution: dict | None = None) -> dict:
    config = _figure_config(figure)
    selection = config.get("selection", "vip_only")
    if selection not in {"vip_only", "joint"}:
        raise ViewError("annotated_heatmap 的 selection 必须为 vip_only 或 joint")
    # annotation_scope 与 selection 正交：旧计划缺字段时保持 annotated_only 历史契约，
    # all_selected 才保留完整选集并允许未注释行。
    annotation_scope = str(config.get("annotation_scope") or "annotated_only").strip()
    if annotation_scope not in {"all_selected", "annotated_only"}:
        raise ViewError(
            "annotated_heatmap 的 annotation_scope 必须为 all_selected 或 annotated_only")
    restrict = _restrict_for(figure, root, _manifest_dirs(root, exclude),
                             explicit_dir=_opt(figure, "stats_dir"), source_step=figure.get("source_step"))
    if selection == "vip_only":
        selection_path = _find_unique(root, ["vip_selected_features.csv"], exclude=exclude, restrict=restrict)
    else:
        selection_path = _find_unique(root, ["statistical_analysis_*_differential.csv"], exclude=exclude, restrict=restrict)

    if display_resolution is None:
        config, display_resolution = _resolve_heatmap_transform(
            config, selection_path.parent, legacy_default="log2p1")
    elif display_resolution["producer_dir"] != str(selection_path.parent.resolve()):
        raise ViewError("Heatmap display resolution belongs to a different statistics producer")

    selected_frame = read_table(selection_path)
    id_col = _find_col(selected_frame, "feature_id")
    if id_col is None:
        raise ViewError(f"{selection_path} 缺少 feature_id 列")
    vip_col = _find_col(selected_frame, "vip")
    ids = selected_frame[id_col].map(_as_id)
    if (ids == "").any():
        raise ViewError("选集存在空 feature_id")
    duplicates_dropped = 0
    if ids.duplicated().any():
        marked = selected_frame.assign(_id=ids).astype(str).drop_duplicates()
        if (marked.groupby("_id").size() > 1).any():
            raise ViewError("选集 feature_id 重复且内容冲突")
        keep = ~ids.duplicated()
        duplicates_dropped = int((~keep).sum())
        selected_frame, ids = selected_frame.loc[keep], ids.loc[keep]
    if vip_col is None:
        raise ViewError("选集缺少VIP列")
    vip = _finite(selected_frame[vip_col], "VIP")
    vip_map = dict(zip(ids.tolist(), vip.tolist()))
    mz_col = _find_col(selected_frame, "mz", "mzmin", "precursor_mz")
    # 实际 SIMCA/统计 CSV 常见 rt_med（保留时间中位数）；按具体列优先，范围列兜底。
    rt_col = _find_col(selected_frame, "rt_med", "rt", "rt_median", "rt_mean",
                       "rt_minutes", "retention_time", "rt_min")
    rt_unit_col = _find_col(selected_frame, "rt_unit", "rt_units")
    mz_map = (dict(zip(ids.tolist(), selected_frame[mz_col].map(_clean).tolist()))
              if mz_col is not None else {})
    rt_map = (dict(zip(ids.tolist(), selected_frame[rt_col].map(_clean).tolist()))
              if rt_col is not None else {})
    if rt_unit_col is not None:
        declared_units = [value for value in selected_frame[rt_unit_col].map(_clean) if value]
        rt_unit = declared_units[0] if declared_units else ""
    elif rt_col is not None:
        rt_unit = _retention_time_unit(rt_col)
    else:
        rt_unit = ""

    explicit_annotations = _opt(figure, "annotation_file")
    annotation_merge_audit = None
    if isinstance(explicit_annotations, list):
        from agent_c.compat.annotation_contracts import merge_annotation_sources
        from agent_c.annotation_evidence import input_label_provenance
        paths = [_find_unique(root, [_LIBRARY_GLOB], exclude=exclude, explicit=value)
                 for value in explicit_annotations]
        namespace = input_label_provenance(selection_path.parent, {"selection_file": str(selection_path)}).get("feature_namespace")
        candidates, annotation_merge_audit = merge_annotation_sources(
            paths, feature_ids=ids.tolist(), feature_namespace=namespace)
        annotation_path = view_dir / "annotation_candidates.csv"
        candidates.to_csv(annotation_path, index=False)
        (view_dir / "annotation_candidates_audit.json").write_text(
            json.dumps(annotation_merge_audit, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        annotation_path = _find_optional(root, [_LIBRARY_GLOB], exclude=exclude,
                                         explicit=explicit_annotations)
    if annotation_path is None and annotation_scope == "annotated_only":
        raise _NotFound("未找到注释文件: ['library_match_*_result.csv']")
    if annotation_path is not None:
        annotations = _load_annotations(annotation_path)
        annotation_file_status = "loaded" if len(annotations) else "zero_hits"
    else:
        annotations = _empty_annotations()
        annotation_file_status = "annotation_file_missing"

    abundance_path = _find_abundance(root, figure, exclude, selection_path=selection_path)
    abundance, samples = normalize_feature_table(read_table(abundance_path), require_coordinates=False)
    abundance_ids = set(abundance["feature_id"].map(_as_id))
    annotated_ids = set(annotations.index)
    annotated_selected = [feature for feature in ids if feature in annotated_ids]
    if annotation_scope == "annotated_only":
        selected = list(annotated_selected)
    else:
        selected = list(ids)
    unannotated_selected = [feature for feature in selected if feature not in annotated_ids]
    missing = [feature for feature in selected if feature not in abundance_ids]
    if missing:
        label = "已注释入选特征" if annotation_scope == "annotated_only" else "入选特征"
        raise ViewError(f"{label}在丰度表缺失: " + ", ".join(missing[:10]))

    audit = {"selection": selection, "selection_file": str(selection_path),
             "annotation_file": str(annotation_path) if annotation_path is not None else "",
             "annotation_file_status": annotation_file_status,
             "annotation_scope": annotation_scope,
             "abundance_file": str(abundance_path),
             "selected_ids": len(ids), "annotated_selected_ids": len(annotated_selected),
             "unannotated_selected_ids": len(unannotated_selected),
             "duplicate_candidates_deduped": duplicates_dropped}
    if annotation_merge_audit is not None:
        audit["annotation_sources"] = annotation_merge_audit
    audit.update(display_resolution)
    audit["annotation_evidence_status"] = "observed" if annotation_path is not None else "unavailable"
    if annotation_path is not None:
        audit["annotation_source_sha256"] = hashlib.sha256(annotation_path.read_bytes()).hexdigest()
    audit["source_files_sha256"] = {
        key: hashlib.sha256(Path(audit[key]).read_bytes()).hexdigest()
        for key in ("selection_file", "abundance_file")
    }
    audit["display_source"] = ("canonical_raw" if abundance_path.name in _ABUNDANCE_STAT_INPUT_NAMES
                               else "input_measurements")
    kept, groups = _sample_roles(samples, metadata_csv, root, exclude, audit)
    if not kept:
        raise ViewError("无生物样本可绘制丰度热图")
    audit["samples_used"] = kept

    values = abundance.set_index(abundance["feature_id"].map(_as_id)).loc[selected, kept]
    values = _apply_display(values, config, audit)
    audit["value_transform"] = config["transform"]

    out = values.copy()
    out.insert(0, "feature_id", out.index)
    out.to_csv(view_dir / "annotated_abundance.csv", index=False)

    rows = []
    map_rows = []
    for feature in selected:
        record = annotations.loc[feature] if feature in annotations.index else None
        annotated = record is not None
        rows.append({"feature_id": feature,
                     "compound_name": _clean(record["compound_name"]) if annotated else "",
                     "VIP": vip_map.get(feature, np.nan),
                     "annotation_source": _clean(record["annotation_source"]) if annotated else "",
                     "candidate_count": int(record["candidate_count"]) if annotated else 0,
                     "annotation_status": "annotated" if annotated else "unannotated"})
        map_rows.append({"feature_id": feature,
                         "compound_name": _clean(record["compound_name"]) if annotated else "",
                         "annotation_status": "annotated" if annotated else "unannotated",
                         "VIP": vip_map.get(feature, np.nan),
                         "annotation_source": _clean(record["annotation_source"]) if annotated else "",
                         "chemical_class": _clean(record["chemical_class"]) if annotated else "",
                         "candidate_count": int(record["candidate_count"]) if annotated else 0,
                         "candidate_classes": _clean(record["candidate_classes"]) if annotated else "",
                         "candidate_class_conflict": bool(record["candidate_class_conflict"]) if annotated else False,
                         "candidate_structure_conflict": bool(record.get("candidate_structure_conflict", False)) if annotated else False,
                         "mz": mz_map.get(feature, ""), "rt": rt_map.get(feature, ""),
                         "rt_unit": rt_unit})
    pd.DataFrame(rows, columns=["feature_id", "compound_name", "VIP", "annotation_source",
                                "candidate_count", "annotation_status"]).to_csv(
        view_dir / "feature_annotations.csv", index=False)
    pd.DataFrame(map_rows, columns=["feature_id", "compound_name", "annotation_status", "VIP",
                                    "annotation_source", "chemical_class", "candidate_count",
                                    "candidate_classes", "candidate_class_conflict", "candidate_structure_conflict", "mz", "rt",
                                    "rt_unit"]).to_csv(
        view_dir / "feature_id_annotation_map.csv", index=False)
    pd.DataFrame({"Sample": kept, "Group": [groups.get(s, "") for s in kept]}).to_csv(
        view_dir / "sample_annotations.csv", index=False)
    audit.update({"features": len(selected), "samples": len(kept),
                  "annotation_mapping_file": str(view_dir / "feature_id_annotation_map.csv"),
                  "rt_column": str(rt_col) if rt_col is not None else "",
                  "rt_unit": rt_unit,
                  "display_top_n": config.get("display_top_n"),
                  "page_size": config.get("page_size"),
                  "row_label": config.get("row_label")})
    return {"data_files": {
        "annotated_abundance.csv": str(view_dir / "annotated_abundance.csv"),
        "feature_annotations.csv": str(view_dir / "feature_annotations.csv"),
        "feature_id_annotation_map.csv": str(view_dir / "feature_id_annotation_map.csv"),
        "sample_annotations.csv": str(view_dir / "sample_annotations.csv")}, "audit": audit}


# --------------------------------------------------------------------------- network/class
def _step12_classifiers():
    from src.tools.step12_molecular_networking import _classify_compound
    return _classify_compound


def _step12_layout_positions():
    from src.tools.step12_molecular_networking import _compute_layout_positions
    return _compute_layout_positions


_LAYOUT_METHODS = {"auto", "spring", "kamada_kawai", "component"}


def _category(value):
    value = value.get("category", "") if isinstance(value, dict) else value
    text = _clean(value)
    return "" if text.casefold() in {"unknown", "unclassified", "none"} else text


def _read_network(path):
    frame = read_table(path)
    # node_id is a drawing contract field, not a quantitative table attribute.
    if "node_id" in frame:
        frame["node_id"] = pd.read_csv(path, dtype={"node_id": str})["node_id"]
    return frame


def _network_view(figure: dict, plot_type: str, root: Path, view_dir: Path, exclude) -> dict:
    config = _figure_config(figure)
    restrict = _restrict_for(figure, root, _manifest_dirs(root, exclude),
                             explicit_dir=_opt(figure, "network_dir"),
                             source_step=_opt(figure, "source_step"))
    # An annotated view can name the library step as its primary source.
    # Bind topology to that step only when it actually owns topology data.
    if restrict and _opt(figure, "network_dir") is None:
        from agent_c.compat.active_artifacts import current_artifact_filter

        is_current = current_artifact_filter(root)
        if not any(is_current(hit) for p in restrict for name in ("fbmn_nodes.csv", "network_nodes.csv")
                   for hit in p.rglob(name)):
            restrict = None
    nodes_path = _find_unique(root, ["fbmn_nodes.csv", "network_nodes.csv"],
                              exclude=exclude, restrict=restrict)
    base = nodes_path.parent
    nodes = _read_network(nodes_path)
    id_col = _find_col(nodes, "feature_id", "node_id")
    if id_col is None:
        raise ViewError("节点表缺少 feature_id/node_id 列")
    node_ids = nodes[id_col].map(_as_id)
    if (node_ids == "").any():
        raise ViewError("节点存在空ID")
    if node_ids.duplicated().any():
        raise ViewError("节点ID重复，无法唯一标识")

    audit = {"nodes_file": str(nodes_path), "plot_type": plot_type}
    edges = None
    pairs: list[tuple[str, str]] = []
    degree = {node: 0 for node in node_ids}
    if plot_type == "annotated_network":
        edges_path = _find_unique(base, ["fbmn_edges.csv", "network_edges.csv"], exclude=exclude)
        edges = read_table(edges_path)
        source_col = _find_col(edges, "source")
        target_col = _find_col(edges, "target")
        if source_col is None or target_col is None:
            raise ViewError("边表缺少 source/target 列")
        cosine_col = _find_col(edges, "cosine")
        cosine = _finite(edges[cosine_col], "cosine") if cosine_col is not None else pd.Series(
            np.nan, index=edges.index)
        sources = edges[source_col].map(_as_id)
        targets = edges[target_col].map(_as_id)
        known = set(node_ids)
        unknown = sorted((set(sources) | set(targets)) - known)
        if unknown:
            raise ViewError("边包含未知节点: " + ", ".join(unknown[:10]))
        seen: set[tuple[str, str]] = set()
        for source, target in zip(sources, targets):
            key = tuple(sorted((source, target)))
            if key in seen:
                raise ViewError(f"重复边: {key}")
            seen.add(key)
        pairs = list(zip(sources, targets))
        for source, target in pairs:
            degree[source] += 1
            degree[target] += 1
        audit["edges_file"] = str(edges_path)

        # 布局选择：默认沿用已有 network_layout.csv；显式 layout_method 时按请求
        # 重算（不因找到旧文件就忽略明确重排），只改坐标、不改节点/边集合。
        import networkx as nx

        graph = nx.Graph()
        graph.add_nodes_from(node_ids.tolist())
        graph.add_edges_from(pairs)
        requested_layout = _opt(figure, "layout_method", "network_layout")
        requested_norm = (
            str(requested_layout).strip().casefold() if requested_layout is not None else None
        )
        keep_file = requested_norm in {
            None, "", "existing", "file", "layout", "layout_file", "layout_csv",
        }
        layout_path = _find_optional(base, ["network_layout.csv"], exclude=exclude)
        coords: dict[str, tuple[float, float]] | None = None
        if keep_file and layout_path is not None:
            layout = _read_network(layout_path)
            node_col = _find_col(layout, "node_id", "feature_id")
            x_col, y_col = _find_col(layout, "x"), _find_col(layout, "y")
            if node_col is None or x_col is None or y_col is None:
                raise ViewError("network_layout.csv 缺少 node_id/x/y 列")
            layout = layout.assign(_n=layout[node_col].map(_as_id))
            if layout["_n"].duplicated().any():
                raise ViewError("network_layout.csv node_id 重复")
            coords = {}
            for _, row in layout.iterrows():
                x, y = float(row[x_col]), float(row[y_col])
                if not (math.isfinite(x) and math.isfinite(y)):
                    raise ViewError("network_layout.csv 存在非有限坐标")
                coords[row["_n"]] = (x, y)
            missing = [n for n in node_ids if n not in coords]
            if missing:
                raise ViewError("network_layout.csv 未覆盖节点: " + ", ".join(missing[:10]))
            audit["layout_source"] = str(layout_path)
        if coords is None:
            compute = _step12_layout_positions()
            if requested_norm in _LAYOUT_METHODS:
                layout_method = requested_norm
            elif keep_file:
                layout_method = "auto"
            else:
                # 显式但未知的布局值不得静默退回 auto
                raise ViewError(f"不支持的 layout_method: {requested_layout}")
            positions, layout_meta = compute(graph, layout_method)
            coords = {n: (float(x), float(y)) for n, (x, y) in positions.items()}
            missing = [n for n in node_ids if n not in coords]
            if missing:
                raise ViewError("计算布局未覆盖节点: " + ", ".join(missing[:10]))
            audit["layout_source"] = f"computed:{layout_meta.get('method', layout_method)}"
            audit["layout_method"] = layout_meta.get("method", layout_method)
            audit["layout_seed"] = layout_meta.get("seed")
            audit["layout_n_components"] = layout_meta.get("n_components")
            if layout_path is not None:
                audit["layout_file_overridden"] = str(layout_path)

    annotation_path = _find_optional(root, [_LIBRARY_GLOB], exclude=exclude,
                                     explicit=_opt(figure, "annotation_file"))
    annotations = _load_annotations(annotation_path) if annotation_path is not None else None
    audit["annotation_file"] = str(annotation_path) if annotation_path else ""
    # Optional real VIP values let the renderer rank representative nodes by VIP; absence is
    # recorded and never fabricated.
    vip_map: dict[str, str] = {}
    try:
        vip_path = _find_optional(root, ["vip_selected_features.csv"], exclude=exclude, restrict=restrict)
    except ViewError as exc:
        vip_path = None
        audit["vip_lookup_note"] = f"VIP selection not attached: {exc}"
    if vip_path is not None:
        vip_frame = read_table(vip_path)
        vip_id_col = _find_col(vip_frame, "feature_id")
        vip_value_col = _find_col(vip_frame, "vip")
        if vip_id_col is not None and vip_value_col is not None:
            vip_map = {
                str(_as_id(identifier)): _clean(value)
                for identifier, value in zip(vip_frame[vip_id_col], vip_frame[vip_value_col])
            }
            audit["vip_file"] = str(vip_path)
    node_name_cols = (_find_col(nodes, "compound_name"), _find_col(nodes, "match"))
    node_smiles_cols = (_find_col(nodes, "smiles"), _find_col(nodes, "ref_smiles"))
    node_names = _pick(nodes, *node_name_cols) if any(node_name_cols) else None
    node_smiles = _pick(nodes, *node_smiles_cols) if any(node_smiles_cols) else None
    class_col = _find_col(nodes, "chemical_class", "chemical_category")

    method = str(config.get("classification_method", "existing"))
    if method not in _CLASSIFICATION_METHODS:
        raise ViewError(f"不支持的 classification_method: {method}")
    compound_classifier = _step12_classifiers() if method == "heuristic" else None
    source_labels = {"smiles": "smiles_heuristic", "name": "name_heuristic",
                     "external": "external"}

    level = str(config.get("classification_level") or "category")
    if level not in {"category", "kingdom", "superclass", "class", "subclass", "direct_parent"}:
        raise ViewError(f"Unsupported classification_level: {level}")
    records = []
    for index, node in enumerate(node_ids):
        row = nodes.iloc[index]
        annotation_record = (
            annotations.loc[node]
            if annotations is not None and node in annotations.index else None
        )
        existing_class = _category(row[class_col]) if class_col is not None else ""
        if not existing_class and annotation_record is not None:
            existing_class = _category(annotation_record["chemical_class"])
        source_col = _find_col(nodes, "classification_source", "chemical_classification_source")
        existing_source = _clean(row[source_col]) if source_col is not None else ""
        if (not existing_source and annotation_record is not None
                and not (class_col is not None and _category(row[class_col]))):
            existing_source = _clean(annotation_record.get("annotation_source", ""))
        # 可靠 external 类别保留为最高优先级；其余（含已有 name/smiles 启发式）复核
        is_external = bool(existing_class) and (
            not existing_source or "external" in existing_source.casefold()
            or existing_source.casefold() in {
                "classyfire", "npclassifier", "library_match", "database", "user_provided"}
        )
        chemical_class = existing_class
        if existing_class:
            source = existing_source or "existing"
        else:
            source = "unknown"
        if annotation_record is not None:
            name, smiles = annotation_record["compound_name"], annotation_record["smiles"]
        else:
            name = node_names.iloc[index] if node_names is not None else ""
            smiles = node_smiles.iloc[index] if node_smiles is not None else ""
        hierarchy = {}
        rule = ""
        confidence = "low"
        is_glycoside = False
        ambiguous = False
        evidence = ""
        alternatives = ""
        candidate_count = (
            int(annotation_record.get("candidate_count", 0) or 0)
            if annotation_record is not None else 0
        )
        candidate_conflict = (
            bool(annotation_record.get("candidate_class_conflict", False))
            if annotation_record is not None else False
        )
        candidate_classes = (
            _clean(annotation_record.get("candidate_classes", ""))
            if annotation_record is not None else ""
        )
        if compound_classifier is not None:
            # 统一入口：结构特异骨架 > 名称候选 > 宽泛兜底；external 传入则最高优先
            rec, classified_by, conflict = compound_classifier(
                name=name, smiles=smiles,
                external_class=existing_class if is_external else "")
            hierarchy = {key: rec.get(key, "unknown")
                         for key in ("kingdom", "superclass", "class", "subclass", "direct_parent")}
            category = _category(rec if level == "category" else rec.get(level))
            if category:
                chemical_class = category
                source = ((existing_source or "existing") if classified_by == "external"
                          else source_labels.get(classified_by, classified_by))
                rule = rec.get("rule_id", "")
                confidence = rec.get("confidence", "low")
                is_glycoside = bool(rec.get("is_glycoside", False))
                ambiguous = bool(rec.get("ambiguous", False)) or bool(conflict)
                evidence = rec.get("structure_evidence", "")
                alternatives = rec.get("alternative_categories", "")
                if (existing_class and existing_class != category
                        and existing_class not in alternatives.split("|")):
                    alternatives = "|".join(
                        [part for part in (alternatives, existing_class) if part])
                    ambiguous = True
            elif existing_class:
                chemical_class, source = existing_class, (existing_source or "existing")
        if not chemical_class:
            chemical_class, source = "Unknown", "unknown"
        records.append({
            "feature_id": node, "chemical_class": chemical_class,
            "classification_source": source, "compound_name": name,
            "smiles": smiles, "degree": degree[node],
            "annotation_status": "annotated" if (annotation_record is not None and (name or smiles)) else "unannotated",
            "vip": vip_map.get(str(node), ""),
            "classification_rule": rule, "classification_confidence": confidence,
            "structure_evidence": evidence,
            "is_glycoside": is_glycoside, "classification_ambiguous": ambiguous,
            "classification_alternatives": alternatives,
            "candidate_count": candidate_count,
            "candidate_class_conflict": candidate_conflict,
            "candidate_classes": candidate_classes,
            **{"chemical_" + key: value for key, value in hierarchy.items() if key != "class"},
            "taxonomy_class": hierarchy.get("class", "unknown"),
        })

    node_columns = ["feature_id", "chemical_class", "classification_source", "compound_name",
                    "smiles", "degree", "annotation_status", "vip",
                    "classification_rule", "classification_confidence",
                    "structure_evidence", "is_glycoside", "classification_ambiguous",
                    "classification_alternatives", "candidate_count",
                    "candidate_class_conflict", "candidate_classes"]
    node_columns += ["chemical_kingdom", "chemical_superclass", "chemical_subclass",
                     "chemical_direct_parent", "taxonomy_class"]
    class_frame = pd.DataFrame(records, columns=node_columns)
    counts = (class_frame.groupby(["chemical_class", "classification_source"])
              .size().reset_index(name="count")
              .sort_values(["count", "chemical_class"], ascending=[False, True]))
    data_files = {}
    if plot_type == "annotated_network":
        class_frame[node_columns].to_csv(view_dir / "network_nodes.csv", index=False)
        pd.DataFrame({"source": [s for s, _ in pairs], "target": [t for _, t in pairs],
                      "cosine": cosine.tolist()}).to_csv(view_dir / "network_edges.csv", index=False)
        pd.DataFrame({"node_id": list(coords), "x": [coords[n][0] for n in coords],
                      "y": [coords[n][1] for n in coords]}).to_csv(
            view_dir / "network_layout.csv", index=False)
        data_files = {"network_nodes.csv": str(view_dir / "network_nodes.csv"),
                      "network_edges.csv": str(view_dir / "network_edges.csv"),
                      "network_layout.csv": str(view_dir / "network_layout.csv")}
    else:
        counts[["chemical_class", "count", "classification_source"]].to_csv(
            view_dir / "chemical_class_counts.csv", index=False)
        data_files = {"chemical_class_counts.csv": str(view_dir / "chemical_class_counts.csv")}
    audit.update({"classification_method": method, "classification_level": level,
                  "classification_note": "category is a mutually exclusive display grouping, not a uniform ClassyFire rank",
                  "nodes": len(node_ids),
                  "classes": int(counts.shape[0]),
                  "candidate_conflicts": int(class_frame["candidate_class_conflict"].sum()),
                  "glycosides": int(class_frame["is_glycoside"].sum()),
                  "annotated_nodes": int((class_frame["annotation_status"] == "annotated").sum()),
                  "nodes_with_smiles": int(class_frame["smiles"].astype(str).str.strip().ne("").sum()),
                  "vip_values_attached": int(vip_map.__len__())})
    return {"data_files": data_files, "audit": audit}


# --------------------------------------------------------------------------- entry point
def _figures(plan) -> list[dict]:
    if isinstance(plan, list):
        return plan
    for key in ("required_visualization", "visualizations", "figures"):
        value = plan.get(key)
        if isinstance(value, list):
            return value
    return []


def prepare_scientific_views(plan, results_dir, output_dir, metadata_csv=None) -> dict:
    """Build read-only data views for the requested scientific figures."""
    root = Path(results_dir).resolve()
    out_root = Path(output_dir).resolve()
    exclude = [out_root, root / "agent_c_output", root / "_canonical_inputs"]
    plottable: list[dict] = []
    errors: list[dict] = []
    not_applicable = {}
    for index, figure in enumerate(_figures(plan), start=1):
        figure_id = str(figure.get("figure_id", index))
        plot_type = figure.get("plot_type")
        if plot_type not in PLOT_TYPES:
            continue
        view_dir = out_root / "scientific_data" / str(index)
        view_dir.mkdir(parents=True, exist_ok=True)
        try:
            if plot_type == "feature_abundance":
                from agent_c.feature_abundance import prepare_abundance_view

                statistics_dir = _opt(figure, "statistics_dir")
                manifest_path = root / "artifact_manifest.json"
                artifact = _opt(figure, "source_artifact")
                source_step = figure.get("source_step")
                if manifest_path.is_file() and (artifact or source_step):
                    all_records = json.loads(manifest_path.read_text()).get("artifacts", [])
                    records = all_records
                    if artifact:
                        records = [row for row in records if row.get("logical_name") == artifact]
                    if source_step:
                        records = [row for row in records
                                   if len(parts := str(row.get("producer_stage") or "").split(":")) >= 2
                                   and parts[1] == str(source_step)]
                    directories = {str(Path(row["output_dir"]).resolve()) for row in records if row.get("output_dir")}
                    if len(directories) != 1:
                        raise ViewError("feature_abundance requires one matching source_step/source_artifact producer")
                    producer = Path(next(iter(directories)))
                    owners = {str(row.get("producer_stage") or "") for row in all_records
                              if row.get("output_dir") and Path(row["output_dir"]).resolve() == producer}
                    if len(owners) > 1:
                        raise ViewError("shared legacy directory cannot identify distinct feature_abundance producers")
                    if statistics_dir is not None and _resolve_dir(statistics_dir, root) != producer:
                        raise ViewError("statistics_dir conflicts with the bound feature_abundance producer")
                    table = _find_unique(root, [], explicit=producer / "differential_feature_table.csv")
                elif statistics_dir is not None:
                    producer = _resolve_dir(statistics_dir, root)
                    table = _find_unique(root, [], explicit=producer / "differential_feature_table.csv")
                else:
                    table = _find_unique(root, ["differential_feature_table.csv"], exclude=exclude)
                outcome = prepare_abundance_view(
                    table.parent, view_dir, _opt(figure, "feature_ids"),
                    display_transform=str(_opt(figure, "display_transform") or "none"),
                    results_dir=root,
                )
                if outcome.get("status") == "not_applicable":
                    not_applicable[figure_id] = {"missing_reason": outcome["reason"],
                                                 "semantic_audit": outcome["audit"],
                                                 "data_dir": str(table.parent)}
                    continue
                figure.setdefault("plot_config_hint", {})["feature_ids"] = outcome["audit"]["feature_ids"]
            elif plot_type == "hca_dendrogram":
                outcome = _hca_view(figure, root, view_dir, exclude, metadata_csv)
            elif plot_type == "annotated_heatmap":
                outcome = _heatmap_view(figure, root, view_dir, exclude, metadata_csv)
            else:
                outcome = _network_view(figure, plot_type, root, view_dir, exclude)
            outcome["audit"].update(figure_id=figure_id, plot_type=plot_type)
            (view_dir / "data_audit.json").write_text(
                json.dumps(_jsonable(outcome["audit"]), ensure_ascii=False, indent=2),
                encoding="utf-8")
            plottable.append({"figure_id": figure_id, "plot_type": plot_type,
                              "data_dir": str(view_dir), "stem": plot_type,
                              "data_files": outcome["data_files"]})
        except Exception as exc:  # noqa: BLE001 - one bad figure must not abort the run
            errors.append({"figure_id": figure_id, "reason": f"{type(exc).__name__}: {exc}"})
    return {"plottable": plottable, "errors": errors, "not_applicable": not_applicable}
