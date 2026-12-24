"""不变更数据的统计矩阵校验。"""

import os

import numpy as np


def _ids(values, size, name):
    if values is None:
        raise ValueError(f"{name} 数量或内容与矩阵不一致，期望 {size} 个非空编号")
    if len(values) != size:
        axis = "列数" if name == "feature_ids" else "行数"
        raise ValueError(f"矩阵{axis}与{name}数量不一致，期望 {size} 个编号，实际 {len(values)} 个")
    if any(v is None or not str(v).strip() for v in values):
        raise ValueError(f"{name} 数量或内容与矩阵不一致，必须是非空编号")
    labels = [str(v) for v in values]
    if len(set(labels)) != len(labels):
        raise ValueError(f"{name} must be unique")
    return labels


def checked_matrix(values, feature_ids, sample_ids, *, require_samples=False):
    matrix = np.asarray(values, dtype=float)
    if matrix.ndim != 2 or 0 in matrix.shape:
        raise ValueError("values 必须是非空二维矩阵（samples × features）")
    features = _ids(feature_ids, matrix.shape[1], "feature_ids")
    samples = (_ids(sample_ids, matrix.shape[0], "sample_ids")
               if require_samples or sample_ids is not None else None)
    if not np.isfinite(matrix).all():
        raise ValueError("输入矩阵含缺失或非有限值，请先显式处理")
    return matrix, features, samples


def input_scale(view, details, transform_method, intensity_scale="unknown"):
    """Resolve evidence for the selected matrix only, before any transformation."""
    import re
    transform_history = view.get("transform_history") or []
    history = transform_history if isinstance(transform_history, list) else [transform_history]
    prior = str(view.get("transform_method") or "none").strip().casefold()
    scales = {str(scale).strip().casefold() for scale in (
        intensity_scale, view.get("intensity_scale"), details.get("intensity_scale"))
        if scale and str(scale).strip().casefold() != "unknown"}
    linear_names = {"linear", "raw intensity", "peak area", "linear peak area", "linear intensity"}
    transformed_input = (
        view.get("kind") == "preprocessing_model" or prior not in {"none", "unknown"}
        or any(re.search(r"(?<![a-z])log(?:2|10|1p)?", str(t).casefold()) for t in [*history, *scales])
    )
    if transformed_input and transform_method != "none":
        raise ValueError("所选矩阵已经变换，禁止二次变换，请选择原始尺度表或 transform_method='none'")
    if scales & linear_names and (transformed_input or scales - linear_names):
        raise ValueError("linear intensity scale conflicts with the selected matrix")
    return bool(scales) and scales <= linear_names and not transformed_input


def _resolve_metadata_csv(input_dir: str, metadata_csv: str | None) -> str:
    """Resolve metadata from an explicit path or the established directory names."""
    if metadata_csv is not None:
        if not os.path.isfile(metadata_csv):
            raise FileNotFoundError(f"metadata_csv 不存在: {metadata_csv}")
        return metadata_csv
    names = ("metadata.csv", "sample_metadata.csv", "group_metadata.csv", "samples.csv")
    candidates = [name for name in names if os.path.isfile(os.path.join(input_dir, name))]
    if not candidates:
        raise FileNotFoundError("metadata_csv 未提供，且 input_dir 下未找到 metadata.csv 等元数据文件")
    if len(candidates) > 1:
        raise ValueError(f"发现多份元数据文件（{', '.join(candidates)}），请显式指定 metadata_csv")
    return os.path.join(input_dir, candidates[0])


def _load_feature_table(input_dir, input_type="feature_table", matrix_schema=None, metadata_csv=None):
    """Load the selected feature table through the current shared contracts."""
    from src.table_contracts import normalize_feature_table, read_table
    if input_type == "quantitative_matrix":
        from src.quantitative_matrix import resolve_quantitative_matrix
        frame, sample_cols, details = resolve_quantitative_matrix(
            input_dir, matrix_schema=matrix_schema, metadata_path=metadata_csv)
        frame.attrs["sample_columns"] = sample_cols
        frame.attrs["matrix_details"] = details
        return frame
    if input_type != "feature_table":
        raise ValueError("input_type must be feature_table or quantitative_matrix")
    from src.tools.shared.artifact_resolve import resolve_feature_table_csv
    path = input_dir if os.path.isfile(input_dir) else resolve_feature_table_csv(input_dir)
    raw = read_table(path)
    if raw.shape[1] < 4:
        raise ValueError("特征表列数过少: 至少需要 feature_id, mz, rt_med 和 1 个样本列")
    frame, sample_cols = normalize_feature_table(raw)
    frame.attrs["source_path"] = str(path)
    frame.attrs["sample_columns"] = sample_cols
    return frame


def _ropls_transform(values, method):
    values = np.asarray(values, dtype=float)
    if method == "log10":
        if not np.isfinite(values).all() or (values <= 0).any():
            raise ValueError("log10 requires finite strictly positive input; no implicit pseudocount")
        return np.log10(values)
    if method == "log2p1":
        if np.any(values <= -1):
            raise ValueError("log2p1 requires input greater than -1")
        result = np.log2(values + 1.0)
    elif method == "none":
        result = values.copy()
    else:
        raise ValueError("transform_method must be log2p1, log10 or none")
    if not np.isfinite(result).all():
        raise ValueError("transform produced non-finite values")
    return result
