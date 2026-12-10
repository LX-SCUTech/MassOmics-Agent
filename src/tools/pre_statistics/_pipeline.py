"""02 pre_statistics 六步配方的私有编排（两个 pipeline 共用；不对外暴露为公共入口）。

固定顺序（契约 §3.2）：过滤与填补 → 样本归一化(total_area) → 批次/漂移 → log2 →
标度化 → PCA 异常复核。每个入口每一步只声明一个方法，禁止并行跑两个方法再择一。

复用原则（不复制算法）：

- 步骤 1：``step6.fit_feature_preprocessor`` + ``transform_feature_preprocessor``，显式
  ``intensity_filter=False``；调用前自行判定“原始特征表存在全 NA 特征” → ``failed``
  （step6 会把全 NA 特征静默排除，不能让它冒充成功）。
- 步骤 2：``feature_matrix_preprocessing.preprocess_feature_matrix_impl``
  （``imputation_method="none"``、``min_presence=None``、``normalization_method="total_area"``、
  ``intensity_scale="linear"``）；重复 total_area 由该实现既有规则拒绝（契约 §2.3、§9.1-7）。
- 步骤 3：只做编排；数学来自 ``src.tools.shared.preprocessing``（独立作者交付）：
  ``fit_qc_rlsc_on_log``（QC-RLSC 工程变体：log 域拟合，本步显式 ln/exp 往返）与
  ``batch_ratio_correct``（批内正峰比例校正）。本模块**不**实现 LOWESS，也不另行计算
  中位数/乘数；只对共享函数审计字段按契约 §3.1 做公式一致性校验。
- 步骤 4：唯一一次 log2；``zero_policy="error"`` 时存在 ≤0 或非有限值即 ``failed``。
- 步骤 5：``model_view == (log2(linear_view) - mean) / std``，ddof 显式记录（0，与 statsmodels
  ``WLS/Sm.var`` 一致）；``scaling="auto"`` 在消费者视图里与 ``uv`` 同义并显式记录该映射。
- 步骤 6：PCA 距离诊断（log2 域模型特征；零中心 SVD，等价于 correlation-matrix PCA；
  n_components 选择原则注释引用 step6 ``_select_knn_neighbors`` 的遮蔽重建误差思路，不新增
  第二套 KNN 实现）；默认不删除样本。

状态语义（契约 §6）：任一步非 ``success`` → 后续步骤 ``not_applicable`` 且带
``caused_by_step``；整体 ``status`` 取首个非成功步的状态优先级
（``failed`` > ``blocked`` > ``not_applicable``）；只有六步全部 ``success`` 才发布消费者视图。
"""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.measurement_provenance import (
    build_feature_view,
    copy_acquisition_provenance,
    load_feature_views,
    load_measurement_state,
    write_feature_views,
)
from src.metadata_roles import (
    resolve_metadata_roles as _resolve_metadata_roles,
    roles_for_columns as _roles_for_columns,
)
from src.table_contracts import normalize_feature_table, read_table, sample_name
from src.tools._artifact_resolve import resolve_feature_table_csv

#: 真实运行时缺失的兄弟模块（本 checkout 未包含）；不得在导入期冻结成错误绑定，
#: 否则 monkeypatch 无法替换，缺模块时也只能在步骤 1/2 才暴露。运行时按契约取用。
FEATURE_MATRIX_MODULE = "src.tools.feature_matrix_preprocessing"
STEP6_MODULE = "src.tools.step6_missing_value_imputation"


def _dependency_problem(exc: BaseException) -> str:
    """把缺模块/缺符号的导入错误识别为依赖问题（而不是数据 failed）。"""
    if not isinstance(exc, ImportError):
        return ""
    text = str(exc)
    if isinstance(exc, ModuleNotFoundError) or "cannot import name" in text or "No module named" in text:
        return text
    return ""


def _load_step6():
    import importlib

    return importlib.import_module(STEP6_MODULE)


def _load_feature_matrix():
    import importlib

    return importlib.import_module(FEATURE_MATRIX_MODULE)


PRE_STATISTICS_DIR = "pre_statistics"
STAGES_DIR = "stages"
AUDIT_FILE = "processing_audit.json"
SUMMARY_FILE = "summary.json"
LOG_FILE = "pre_statistics.log"
DESIGN_FILE = "design_note.txt"

STAGE_ORDER: dict[int, str] = {
    1: "filter_impute",
    2: "normalize",
    3: "correct",
    4: "transform",
    5: "scale",
    6: "diagnose",
}
STEP_NAMES: dict[int, str] = {
    1: "filter_and_impute",
    2: "sample_normalization",
    3: "batch_drift_correction",
    4: "data_transformation",
    5: "scaling",
    6: "outlier_review",
}
STEP_METHODS: dict[str, dict[int, str]] = {
    "qc_rlsc_v1": {
        1: "knn_imputation",
        2: "total_area",
        3: "qc_rlsc_lowess_v1",
        4: "log2",
        5: "uv",
        6: "pca_distance_outlier_review",
    },
    "batch_ratio_v1": {
        1: "knn_imputation",
        2: "total_area",
        3: "batch_ratio_median",
        4: "log2",
        5: "uv",
        6: "pca_distance_outlier_review",
    },
    "general_v1": {
        1: "knn_imputation",
        2: "total_area",
        3: "none_declared",
        4: "log2",
        5: "uv",
        6: "pca_distance_outlier_review",
    },
}
INPUT_SCALE = "linear"
SCALING_CHOICES = ("uv", "auto")
ZERO_POLICIES = ("error",)
PRESENCE_BASES = ("legacy_finite", "detected", "detected_or_gapfilled")
#: UV/auto 的 model view 标准化自由度（显式记录，避免“ddof 未声明”）。
SCALING_DDOF = 0
PCA_N_COMPONENTS = 2
PCA_MAD_FACTOR = 3.0
PCA_MAD_SCALE = 1.4826

SHARED_MODULE = "src.tools.shared.preprocessing"


class SharedPreprocessingUnavailable(ImportError):
    """共享数学模块缺失或不符合契约：依赖问题，不是数据 ``failed``。"""


class PreStatisticsDependencyUnavailable(ImportError):
    """运行环境缺少必需兄弟模块（step6 / total_area / run_directories）：依赖问题。"""


# ============================================================ 基础工具
def _choice(value, name, choices):
    if value not in choices:
        raise ValueError(f"{name} must be one of {choices}; got {value!r}")


def _sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _allocate_run_dir(target) -> Path:
    """使用 ``create_run_directory`` 分配的运行目录；绝不用 ``exist_ok=True`` 复用旧运行。

    - ``target`` 存在且为空（分配器刚创建）→ 直接使用，不建多余层级；
    - ``target`` 存在但非空 → 拒绝；
    - ``target`` 不存在 → 交给官方分配器在父目录下按北京时间时间戳分配。
    """
    target = Path(target)
    if target.exists():
        if not target.is_dir():
            raise ValueError(f"output_dir 不是目录: {target}")
        if any(target.iterdir()):
            raise ValueError(
                f"output_dir 非空，不能复用一次运行: {target}；"
                "请用 python -m src.run_directories（或 create_run_directory）分配新目录"
            )
        return target
    try:
        from src.run_directories import create_run_directory
    except ImportError as exc:
        raise PreStatisticsDependencyUnavailable(
            f"无法导入 src.run_directories.create_run_directory：{exc}"
        ) from exc

    allocated = Path(create_run_directory(target.parent))
    return allocated


def _prepare_dirs(run_dir: Path) -> dict[str, Path]:
    paths = {
        "root": run_dir,
        "stages": run_dir / STAGES_DIR,
        "module": run_dir / PRE_STATISTICS_DIR,
        "prov": run_dir / PRE_STATISTICS_DIR / "_provenance",
    }
    for key in ("stages", "module"):
        if paths[key].exists():
            raise ValueError(f"output_dir 已包含 02 产物 {paths[key]}；每次运行必须使用新目录")
        paths[key].mkdir(parents=True, exist_ok=False)
    return paths


def _stage_dir(paths: Mapping[str, Path], name: str) -> Path:
    directory = paths["stages"] / name
    directory.mkdir(parents=True, exist_ok=False)
    return directory


def _check_clear_input(source: str, input_dir: str | None = None) -> None:
    """输入不得是另一次 02 运行的输出（02 目录或 02 视图已存在）。"""
    requested_root = Path(input_dir) if input_dir is not None else Path(source).parent
    if requested_root.is_dir() and (requested_root / PRE_STATISTICS_DIR).is_dir():
        raise ValueError(
            f"输入目录已含 02 产物 {requested_root / PRE_STATISTICS_DIR}；"
            "六步只消费上游特征表，不得对自身输出再做 02（含重复 total_area）。"
        )
    parent = Path(source).parent
    if (parent / PRE_STATISTICS_DIR).is_dir():
        raise ValueError(
            f"输入目录已含 02 产物 {parent / PRE_STATISTICS_DIR}；"
            "六步只消费上游特征表，不得对自身输出再做 02（含重复 total_area）。"
        )
    for view in load_feature_views(str(parent)):
        kind = str(view.get("kind") or "")
        if kind.startswith("preprocessing_"):
            raise ValueError(
                f"输入目录已声明 02 视图 {kind}（{view.get('path')}）；不得重复六步预处理。"
            )


def _load_matrix(source: str):
    frame, samples = normalize_feature_table(read_table(source))
    frame = frame.copy()
    frame["feature_id"] = frame.feature_id.astype(str)
    if frame.empty or not samples:
        raise ValueError("输入特征表为空或没有样本列")
    values = frame[list(samples)].to_numpy(dtype=float)
    if np.isinf(values).any() or (values < 0).any():
        raise ValueError("线性测量不得包含负值或 Inf")
    return frame, list(samples)


def _resolve_source(input_dir: str) -> str:
    return str(Path(resolve_feature_table_csv(input_dir)).resolve())


def _metadata_roles(metadata_csv: str, samples: Sequence[str], role_column=None):
    path = Path(metadata_csv)
    if not path.is_file():
        raise FileNotFoundError(f"metadata_csv 不存在: {metadata_csv}")
    metadata = read_table(path)
    roles, sample_col, role_col = _resolve_metadata_roles(
        metadata, list(samples), role_column=role_column
    )
    if roles is None:
        raise ValueError("metadata 缺少明确的 SampleType/Role 列，无法确定 sample/qc/blank")
    role_by_col, unresolved = _roles_for_columns(list(samples), roles)
    metadata = metadata.assign(**{sample_col: metadata[sample_col].map(sample_name)})
    if metadata[sample_col].duplicated().any():
        raise ValueError("metadata 样本身份重复，无法确定角色")
    metadata = metadata.set_index(sample_col)
    return metadata, role_by_col, unresolved, role_col


def _resolve_column(metadata: pd.DataFrame, name: str | None):
    if name is None:
        return None
    if name in metadata.columns:
        return name
    folded = {str(c).strip().casefold(): c for c in metadata.columns}
    return folded.get(str(name).strip().casefold())


def _column_values(metadata: pd.DataFrame, column: str | None, samples: Sequence[str]):
    """返回 ({sample: value}, missing)；空串/NaN 都算缺失，不做默认值填充。"""
    if column is None:
        return {}, list(samples)
    values: dict[str, Any] = {}
    missing: list[str] = []
    for sample in samples:
        raw = metadata.at[sample, column] if sample in metadata.index else None
        if raw is None or (isinstance(raw, float) and np.isnan(raw)) or str(raw).strip() == "":
            missing.append(sample)
            continue
        values[sample] = raw
    return values, missing


def _finite_number(raw):
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _zero_cells(frame: pd.DataFrame, samples: Sequence[str]) -> int:
    return int(np.sum(frame[list(samples)].to_numpy(dtype=float) == 0))


def _all_na_features(frame: pd.DataFrame, samples: Sequence[str]) -> list[str]:
    return frame.loc[frame[list(samples)].isna().all(axis=1), "feature_id"].astype(str).tolist()


def _write_matrix(frame: pd.DataFrame, path: Path) -> str:
    ordered = frame.copy()
    first = [c for c in ("feature_id", "mz", "rt_med") if c in ordered.columns]
    ordered = ordered[first + [c for c in ordered.columns if c not in first]]
    ordered.to_csv(path, index=False, float_format="%.17g")
    return str(path)


def _shared(name: str):
    """按契约取共享函数；缺失时抛 ``SharedPreprocessingUnavailable``（依赖问题）。"""
    import importlib

    try:
        module = importlib.import_module(SHARED_MODULE)
    except ImportError as exc:
        raise SharedPreprocessingUnavailable(
            f"{SHARED_MODULE} 不可用，无法执行 02 步骤 3：{exc}"
        ) from exc
    function = getattr(module, name, None)
    if not callable(function):
        raise SharedPreprocessingUnavailable(
            f"{SHARED_MODULE} 缺少契约函数 {name}；02 不复制第二份算法实现"
        )
    return function


def _new_steps(recipe: str) -> list[dict[str, Any]]:
    methods = STEP_METHODS[recipe]
    scales = {1: "linear", 2: "linear", 3: "linear", 4: "log2", 5: "scaled", 6: "scaled"}
    return [
        {
            "step": number,
            "name": STEP_NAMES[number],
            "method": methods[number],
            "status": "pending",
            "input_scale": INPUT_SCALE,
            "output_scale": scales[number],
            "parameters": {},
            "artifact_paths": {},
            "reason": "",
            "audit": {},
        }
        for number in range(1, 7)
    ]


def _mark(step: dict[str, Any], status: str, reason: str = "") -> None:
    step["status"] = status
    step["reason"] = reason


def _skip_after(steps: Sequence[dict[str, Any]], failed_index: int) -> None:
    """把首个非成功步之后的步骤标记为 not_applicable 并写明上游原因。"""
    source = steps[failed_index]
    for step in steps[failed_index + 1:]:
        _mark(
            step,
            "not_applicable",
            f"未执行：步骤 {source['step']} 状态 {source['status']}。上游原因：{source['reason']}",
        )
        step["caused_by_step"] = int(source["step"])


def _overall(steps: Sequence[Mapping[str, Any]]) -> str:
    statuses = [str(step["status"]) for step in steps]
    for candidate in ("failed", "blocked", "not_applicable"):
        if candidate in statuses:
            return candidate
    if all(status == "success" for status in statuses):
        return "success"
    raise RuntimeError(f"六步状态不完整: {statuses}")


def _json_safe(value):
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.ndarray):
        return _json_safe(value.tolist())
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.floating):
        value = float(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, Path):
        return str(value)
    return value


# ============================================================ 步骤 1
def _step1_filter_impute(frame, samples, metadata, params, out_dir, step, log, source):
    """步骤 1：存在率/空白过滤 + KNN 填补（只调用 step6 fit/transform）。"""
    basis = params["presence_basis"]
    parties = list(params["fit_samples"])
    step["parameters"].update(
        {
            "imputation_method": "knn",
            "n_neighbors": int(params["knn_neighbors"]),
            "weights": "uniform",
            "metric": "nan_euclidean",
            "scale": False,
            "intensity_filter": False,
            "intensity_filter_reason": "六步步骤 1 只做存在率/空白过滤与 KNN，不做绝对强度过滤",
            "presence_filter": bool(params["presence_filter"]),
            "min_presence": params["min_presence"],
            "presence_scope": params["presence_scope"],
            "presence_basis": basis,
            "background_ratio_filter": True,
            "all_na_policy": "error",
            "missing_value_policy": params["missing_value_policy"],
            "missing_value_basis": params["missing_value_basis"],
            "helper": "step6.fit_feature_preprocessor/transform_feature_preprocessor",
        }
    )
    values = frame[samples].to_numpy(dtype=float)
    finite = np.isfinite(values)
    zero_as_missing = params["missing_value_policy"] == "zero_as_missing"
    step["audit"].update(
        {
            "zero_cells": int(np.sum(finite & (values == 0))),
            "zero_as_missing": zero_as_missing,
            "zero_as_missing_cells": int(np.sum(finite & (values == 0))) if zero_as_missing else 0,
            "zero_as_missing_basis": params["missing_value_basis"] if zero_as_missing else None,
            "all_na_features_checked_before_filtering": True,
        }
    )
    config = {
        "min_presence": params["min_presence"],
        "presence_filter": bool(params["presence_filter"]),
        "intensity_filter": False,
        "presence_scope": params["presence_scope"],
        "presence_basis": basis,
        "background_ratio_filter": True,
        "n_neighbors": int(params["knn_neighbors"]),
        "weights": "uniform",
        "metric": "nan_euclidean",
        "scale": False,
        "keep_empty_features": True,
        "all_na_policy": "error",
    }
    extra_cols = [c for c in frame.columns if c not in samples and c != "feature_id"]
    working = frame[["feature_id", *extra_cols]].copy()
    working[parties] = frame[parties].astype(float)
    for column in samples:
        if column not in parties:
            working[column] = np.nan
    if zero_as_missing:
        working[parties] = working[parties].mask(working[parties].eq(0))
    states = None
    if basis != "legacy_finite":
        states, state_meta = load_measurement_state(
            str(Path(source).parent), frame.feature_id.tolist(), samples
        )
        step["audit"]["measurement_state_status"] = state_meta.get("status")
        if state_meta.get("status") != "observed":
            _mark(
                step,
                "blocked",
                f"presence_basis={basis!r} 需要可核验测量状态，但输入无状态 sidecar"
                f"（{state_meta.get('reason')}）；有限值不能冒充 detected",
            )
            return None
    before = _sha256(source)
    try:
        step6 = _load_step6()
    except ImportError as exc:
        raise PreStatisticsDependencyUnavailable(
            f"步骤 1 需要 {STEP6_MODULE}（fit/transform），当前 checkout 不可用：{exc}"
        ) from exc
    try:
        fitted = step6.fit_feature_preprocessor(
            working, parties, metadata=metadata.reset_index(), config=config, states=states
        )
        transformed, transform_audit = step6.transform_feature_preprocessor(fitted, working, parties)
    except ValueError as exc:
        _mark(step, "failed", f"step6 fit/transform 拒绝该输入（不放宽阈值）：{exc}")
        return None
    except ImportError as exc:
        # step6 的 _check_state_preconditions 依赖 src.tool_capabilities 等兄弟模块。
        if _dependency_problem(exc):
            raise PreStatisticsDependencyUnavailable(
                f"步骤 1 的 step6 依赖不可用（{exc}）；这是运行环境/依赖问题，不是数据 failed"
            ) from exc
        raise
    if _sha256(source) != before:
        raise RuntimeError("步骤 1 执行期间输入特征表被改写；不能继续")

    result = transformed.copy()
    result[samples] = np.nan
    result[parties] = transformed[parties].astype(float)
    kept = result.feature_id.astype(str).tolist()
    kept_set = set(kept)
    removed = [f for f in frame.feature_id.astype(str) if f not in kept_set]
    reasons = {str(k): list(v) for k, v in (fitted.get("excluded_reasons") or {}).items()}
    missing_values = int(result[parties].isna().to_numpy().sum())
    step["audit"].update(
        {
            "fit_sample_ids": list(fitted["train_samples"]),
            "donor_sample_ids": list(fitted["donor_samples"]),
            "excluded_blank_samples": [c for c in samples if c not in set(parties)],
            "n_neighbors_used": int(transform_audit["n_neighbors"]),
            "imputed_cells": int(transform_audit["imputed_cells"]),
            "test_samples_used_as_donors": list(transform_audit["test_samples_used_as_donors"]),
            "removed_features": removed,
            "removed_feature_reasons": reasons,
            "missing_values_in_step1_scope_after_knn": missing_values,
            "n_features_input": int(frame.shape[0]),
            "n_features_output": int(result.shape[0]),
            "qc_after_imputation_is_not_raw_qc_precision": True,
            "note": "KNN 只填补步骤 1 范围内（非 blank）样本；blank 保留为缺失，不参与六步",
        }
    )
    if not kept:
        _mark(step, "failed", "过滤后没有剩余特征；不放宽阈值")
        return None
    if missing_values:
        _mark(step, "failed", f"KNN 填补后步骤 1 范围内仍残留 {missing_values} 个缺失单元")
        return None
    step_party_values = result[parties].to_numpy(dtype=float)
    minimum_allowed = 0.0 if params["missing_value_policy"] == "preserve_zero" else np.nextafter(0.0, 1.0)
    if not np.isfinite(step_party_values).all() or (step_party_values < minimum_allowed).any():
        _mark(step, "failed", "步骤 1 输出含非有限或无效的已填补值；不裁剪、不加常数")
        return None
    step["artifact_paths"]["feature_table_post_impute"] = _write_matrix(
        result, out_dir / "feature_table_post_impute.csv"
    )
    imputed_mask = transform_audit["imputed_mask"]
    if int(transform_audit["imputed_cells"]):
        # 复用 step6 的 provenance 写端（同一份 sidecar 契约），不新写一种记录格式。
        columns = ["feature_id", *extra_cols, *parties]
        paths, note = step6._write_state_provenance(
            frame.loc[frame.feature_id.isin(kept), columns],
            result[columns],
            parties,
            str(out_dir),
            states=states.reindex(kept)[parties] if states is not None else None,
            imputed_mask=imputed_mask,
            operations={
                "method": "knn_imputation",
                "step_id": "02-step1",
                "presence_basis": basis,
                "n_neighbors": int(transform_audit["n_neighbors"]),
            },
            source_path=source,
            presence_basis=basis,
            qc_measurement_basis=basis,
            namespace=params["feature_namespace"],
            parent_dir=str(Path(source).parent),
        )
        step["artifact_paths"].update(paths)
        if note:
            step["audit"]["provenance_note"] = note
    _mark(step, "success")
    log.append(
        f"[step1] success features={result.shape[0]}/{frame.shape[0]} "
        f"imputed_cells={transform_audit['imputed_cells']} samples={len(parties)}"
    )
    return result


# ============================================================ 步骤 2
def _step2_total_area(frame, parties, metadata_csv, out_dir, step, log, source, params):
    """步骤 2：只调用既有 ``preprocess_feature_matrix_impl`` 做 total_area。"""
    step["parameters"].update(
        {
            "normalization_method": "total_area",
            "intensity_scale": "linear",
            "imputation_method": "none",
            "min_presence": None,
            "presence_basis": "declared",
            "missing_value_policy": "preserve_zero",
            "no_second_filter": "步骤 1 已过滤；步骤 2 不重做 presence/intensity/QC 过滤",
            "helper": "feature_matrix_preprocessing.preprocess_feature_matrix_impl",
        }
    )
    try:
        feature_matrix = _load_feature_matrix()
    except ImportError as exc:
        raise PreStatisticsDependencyUnavailable(
            f"步骤 2 需要 {FEATURE_MATRIX_MODULE}（total_area），当前 checkout 不可用：{exc}"
        ) from exc
    # Normalize the actual step-1 result, carrying its state/events and the
    # original normalization history. Reopening source would undo KNN/filtering.
    handoff = out_dir.parent / "_handoff_input"
    handoff.mkdir()
    excluded = [c for c in params["all_samples"] if c not in parties and c in frame.columns]
    _write_matrix(frame.drop(columns=excluded), handoff / "feature_table.csv")
    original = Path(source).parent
    stage1 = out_dir.parent / "filter_impute"
    operations = []
    for parent in (original, stage1):
        provenance = parent / "_provenance"
        if provenance.is_dir():
            shutil.copytree(provenance, handoff / "_provenance", dirs_exist_ok=True)
        processing = provenance / "processing_audit.json"
        if processing.is_file():
            operations.extend(json.loads(processing.read_text(encoding="utf-8")).get("operations") or [])
    processing = handoff / "_provenance" / "processing_audit.json"
    if processing.is_file():
        audit = json.loads(processing.read_text(encoding="utf-8"))
        audit["operations"] = operations
        processing.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    if (original / "method_audit.json").is_file():
        shutil.copy2(original / "method_audit.json", handoff / "method_audit.json")
    step["artifact_paths"]["normalization_input"] = str(handoff / "feature_table.csv")
    try:
        result = feature_matrix.preprocess_feature_matrix_impl(
            str(handoff),
            str(out_dir),
            metadata_csv=str(metadata_csv),
            intensity_scale="linear",
            missing_value_policy="preserve_zero",
            presence_basis="declared",
            min_presence=None,
            imputation_method="none",
            normalization_method="total_area",
        )
    except ValueError as exc:
        message = str(exc)
        status = "blocked" if "Repeated total_area" in message else "failed"
        _mark(step, status, message)
        return None
    audit = json.loads((out_dir / "method_audit.json").read_text(encoding="utf-8"))
    normalized = read_table(result["feature_table"])
    normalized["feature_id"] = normalized.feature_id.astype(str)
    kept = set(normalized.feature_id)
    dropped = [f for f in frame.feature_id.astype(str) if f not in kept]
    denominators = read_table(out_dir / "normalization_denominators.csv")
    step["artifact_paths"].update(
        {
            "feature_table_total_area": result["feature_table"],
            "normalization_denominators": str(out_dir / "normalization_denominators.csv"),
            "method_audit": str(out_dir / "method_audit.json"),
            "feature_decisions": str(out_dir / "feature_decisions.csv"),
        }
    )
    step["audit"].update(
        {
            "denominators": {
                str(s): float(d) for s, d in zip(denominators.sample_id, denominators.denominator)
            },
            "normalization_history": list(audit.get("normalization_history") or []),
            "dropped_features": dropped,
            "n_features_output": int(normalized.shape[0]),
            "imputation_in_step2": "none",
            "filtering_in_step2": "min_presence=None（避免重复过滤）",
        }
    )
    if dropped:
        _mark(step, "failed", f"total_area 后特征集合意外变化: {dropped[:10]}")
        return None
    absent = [c for c in parties if c not in normalized.columns]
    if absent:
        _mark(step, "failed", f"total_area 输出缺少步骤 1 的样本列: {absent}")
        return None
    values = normalized[list(parties)].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values < 0).any():
        _mark(step, "failed", "total_area 输出含非有限或负值；分母审计不合法")
        return None
    if not np.allclose(values.sum(axis=0), 1.0, rtol=1e-9, atol=1e-12):
        _mark(step, "failed", "total_area 输出列和不为 1；分母未被正确应用")
        return None
    full_samples = list(params["all_samples"])
    extra = [c for c in normalized.columns if c not in set(full_samples) and c != "feature_id"]
    ordered = normalized[["feature_id", *extra]].copy()
    ordered[list(parties)] = normalized[list(parties)].astype(float)
    # 保留全部输入样本列：blank 在步骤 1 未填补（=缺失），不进入六步数值路径，
    # 但列必须存在，供步骤 3–6 统一按全样本列访问（它们只处理非 blank 样本）。
    for column in full_samples:
        if column not in ordered.columns:
            ordered[column] = np.nan
    ordered = ordered[["feature_id", *extra, *full_samples]]
    step["audit"]["samples_total_area"] = list(parties)
    step["audit"]["samples_excluded_from_numeric_path"] = [
        c for c in full_samples if c not in set(parties)
    ]
    _mark(step, "success")
    log.append(f"[step2] total_area success features={ordered.shape[0]} samples={len(parties)}")
    return ordered


# ============================================================ 步骤 3（QC-RLSC）
def _step3_qc_rlsc(frame, samples, params, out_dir, step, log):
    """步骤 3（qc）：ln → fit_qc_rlsc_on_log → log 域减法 → exp（线性正值输出）。"""
    qc = list(params["qc_samples"])
    injection = params["injection_positions"]
    step["parameters"].update(
        {
            "correction": "qc_rlsc",
            "variant": "qc_rlsc_lowess_v1",
            "log_base": "e",
            "back_transform": "exp",
            "equivalence_claim": "variant_not_equivalent",
            "frac": float(params["qc_rlsc_frac"]),
            "frac_basis": "engineering_default",
            "it": int(params["qc_rlsc_it"]),
            "qc_sample_ids": qc,
            "injection_order": {s: injection[s] for s in samples},
            "fit_scope": "QC 样本行拟合 LOWESS；趋势 interp 到全部保留样本",
            "inference_scope": "全部保留（非 blank）样本",
            "helper": "shared.preprocessing.fit_qc_rlsc_on_log",
            "implementation_note": "共享函数只在 log 域拟合；ln/exp 由本步显式配对",
        }
    )
    if len(qc) < 3:
        _mark(
            step,
            "blocked",
            f"QC-RLSC 需要至少 3 个 QC 样本（当前 {len(qc)}）；3 项仅为工程可计算下限，"
            "不构成统计充分性",
        )
        return None
    missing_injection = [s for s in samples if s not in injection]
    if missing_injection:
        _mark(step, "blocked", f"缺少有效进样序（有限唯一值）的样本: {missing_injection}")
        return None
    order = np.array([injection[s] for s in samples], dtype=float)
    if not np.isfinite(order).all() or len(np.unique(order)) != len(order):
        _mark(step, "blocked", "进样序必须是原始有限唯一值；重复/非有限时不能排名或续排")
        return None
    qc_set = set(qc)
    qc_mask = np.array([s in qc_set for s in samples], dtype=bool)
    first, last = float(order.min()), float(order.max())
    if not (qc_mask.any() and float(order[qc_mask].min()) == first and float(order[qc_mask].max()) == last):
        _mark(
            step,
            "blocked",
            "QC 未覆盖全部保留样本进样序的首尾；不端点外延、不跨批拟合",
        )
        return None
    # The shared QC-RLSC helper takes samples × features, while the feature
    # table stored by this pipeline is features × samples.
    values = frame[samples].to_numpy(dtype=float).T
    bad = int(np.sum(np.isfinite(values) & (values <= 0)) + np.sum(~np.isfinite(values)))
    if bad:
        _mark(step, "failed", f"步骤 2 输出有 {bad} 个非正/非有限单元；ln 无定义，禁止加常数或裁剪")
        return None
    log_values = np.log(values)
    try:
        fitted = _shared("fit_qc_rlsc_on_log")(
            log_values,
            qc_mask,
            order,
            frac=float(params["qc_rlsc_frac"]),
            it=int(params["qc_rlsc_it"]),
        )
    except ValueError as exc:
        _mark(step, "failed", f"fit_qc_rlsc_on_log 拒绝输入: {exc}")
        return None
    if not isinstance(fitted, Mapping) or "trend" not in fitted or "ref" not in fitted:
        raise SharedPreprocessingUnavailable(
            "fit_qc_rlsc_on_log 必须返回含 trend/ref 的 dict（契约 §3.1）"
        )
    trend = np.asarray(fitted["trend"], dtype=float)
    ref = np.asarray(fitted["ref"], dtype=float)
    if trend.shape != log_values.shape or ref.shape != (log_values.shape[1],):
        _mark(step, "failed", f"共享函数输出形状不符：trend={trend.shape}, ref={ref.shape}")
        return None
    if not np.isfinite(trend).all() or not np.isfinite(ref).all():
        _mark(step, "failed", "共享 LOWESS 趋势/参考值含非有限值")
        return None
    if not np.allclose(ref, np.median(trend[qc_mask], axis=0), rtol=1e-9, atol=1e-12):
        _mark(step, "failed", "共享函数 ref != median(trend@QC)；与契约 §3.1 不符，拒绝发布")
        return None
    corrected = np.exp(log_values - (trend - ref)).T
    if not np.isfinite(corrected).all() or not (corrected > 0).all():
        _mark(step, "failed", "exp 还原后出现非有限或非正值；不裁剪、不加常数")
        return None
    out = frame[["feature_id", *[c for c in frame.columns if c not in samples and c != "feature_id"]]].copy()
    out[samples] = corrected
    drift = trend[qc_mask] - ref
    step["audit"].update(
        {
            "n_qc_samples": len(qc),
            "qc_sample_ids": qc,
            "injection_min": first,
            "injection_max": last,
            "covers_full_injection_range": True,
            "trend_ref_consistent": True,
            "qc_log_drift_max_abs": float(np.max(np.abs(drift))),
            "qc_log_drift_median_abs": float(np.median(np.abs(drift))),
            "output_all_positive_finite": True,
            "statistical_sufficiency_claim": "none: 3 QCs is a computational floor only",
            "log2_applications_here": 0,
        }
    )
    if "audit" in fitted:
        step["audit"]["shared_function_audit"] = _json_safe(fitted["audit"])
    step["artifact_paths"]["feature_table_linear"] = _write_matrix(
        out, out_dir / "feature_table_linear.csv"
    )
    _mark(step, "success")
    log.append(f"[step3] qc_rlsc success qc={len(qc)} samples={len(samples)}")
    return out


def _step3_no_correction(frame, samples, params, out_dir, step, log):
    out = frame.copy()
    path = _write_matrix(out, out_dir / "feature_table_linear.csv")
    step["artifact_paths"]["feature_table_linear"] = path
    step["audit"].update({
        "correction_applied": False,
        "drift_correction": "not_performed",
        "batch_correction": "not_performed",
        "sample_ids": list(samples),
        "method_identity": "general_v1",
    })
    _mark(step, "success")
    log.append(f"[step3] no correction declared; samples={len(samples)}")
    return out


# ============================================================ 步骤 3（批内比例）
def _batch_design_precondition(samples, params):
    """Read the existing batch design prerequisites without a matrix or input mutation."""
    step = {"parameters": {}, "audit": {}, "reason": ""}
    batches = params["batch_values"]
    groups = params["group_values"]
    step["parameters"].update(
        {
            "correction": "batch_ratio",
            "variant": "batch_ratio_v1",
            "batch_column": params["batch_column"],
            "group_column": params["group_column"],
            "batch_effect_assumption": params["batch_effect_assumption"],
            "batch_effect_evidence": params["batch_effect_evidence"],
            "batch_ids": sorted({str(v) for v in batches.values()}),
            "reference_median_basis": "池化所有批次的正测值后取中位数（不是批中位数再取中位数）",
            "zero_handling": "只在正测单元上取中位数；ref/meas 非法 → failed；不加常数、不裁剪",
            "helper": "shared.preprocessing.batch_ratio_correct",
            "log2_applications_here": 0,
        }
    )
    if not batches:
        _mark(step, "blocked", "缺少批次标签（batch_column 无有效值）")
        return step
    batch_ids = [str(batches[s]) for s in samples]
    if len(set(batch_ids)) < 2:
        _mark(
            step,
            "blocked",
            f"只有单一批次 {sorted(set(batch_ids))}：批间乘性校正在本数据上不可估计",
        )
        return step
    if params["group_column"] is None:
        _mark(
            step,
            "blocked",
            "未提供 group_column：无法核验“批次与生物分组不完全混杂”，不按批次中位数降级",
        )
        return step
    if not groups:
        _mark(step, "blocked", "group_column 没有有效分组值；无法核验设计可比性")
        return step
    biological = [sample for sample in samples if params.get("role_by_col", {}).get(sample) == "sample"]
    if not biological:
        _mark(step, "blocked", "缺少明确生物样本角色，无法核验批次与生物分组混杂")
        return step
    contingency: dict[str, dict[str, int]] = {str(batch): {} for batch in batch_ids}
    for sample in biological:
        group = str(groups[sample])
        contingency[str(batches[sample])][group] = contingency[str(batches[sample])].get(group, 0) + 1
    group_totals: dict[str, int] = {}
    for row in contingency.values():
        for group, count in row.items():
            group_totals[group] = group_totals.get(group, 0) + count
    valid_groups = {g for g, total in group_totals.items() if total >= 2}
    confounded_groups = sorted(set(group_totals) - valid_groups)
    confounded_batches = sorted(
        b for b, row in contingency.items() if len([g for g in row if g in valid_groups]) < 2
    )
    complete_batches = sorted(
        b for b, row in contingency.items() if set(row) == set(group_totals)
    )
    design = pd.get_dummies(
        pd.DataFrame({"group": [str(groups[s]) for s in biological],
                      "batch": [str(batches[s]) for s in biological]}),
        drop_first=True, dtype=float,
    ).to_numpy()
    design = np.column_stack([np.ones(len(biological)), design])
    design_rank = int(np.linalg.matrix_rank(design))
    step["audit"].update(
        {
            "design_sample_ids": biological,
            "design_rank": design_rank,
            "design_columns": int(design.shape[1]),
            "design_contingency": contingency,
            "group_totals": group_totals,
            "valid_groups": sorted(valid_groups),
            "batches_with_all_groups": complete_batches,
            "batch_effect_assumption": params["batch_effect_assumption"],
            "batch_effect_evidence": params["batch_effect_evidence"],
        }
    )
    if confounded_groups:
        _mark(
            step,
            "blocked",
            f"分组 {confounded_groups} 的样本集中在单一批次（完全混杂）：乘性校正会同时"
            "抹去生物信号，拒绝执行",
        )
        return step
    if confounded_batches:
        _mark(
            step,
            "blocked",
            f"批次与分组混杂：批次 {confounded_batches} 只含一个有效生物分组，"
            "批间校正无法与分组效应分离",
        )
        return step
    if design_rank < design.shape[1]:
        _mark(step, "blocked", "生物分组与批次设计矩阵不满秩（完全混杂），拒绝抹去生物信号")
        return step
    return step


def _step3_batch_ratio(frame, samples, params, out_dir, step, log):
    """步骤 3（batch）：声明乘性批次效应后调用共享 ``batch_ratio_correct``。"""
    design = _batch_design_precondition(samples, params)
    step["parameters"].update(design["parameters"])
    step["audit"].update(design["audit"])
    if design.get("status") == "blocked":
        _mark(step, "blocked", design["reason"])
        return None
    batch_ids = [str(params["batch_values"][s]) for s in samples]
    # batch_ratio_correct also takes sample-major values; transpose back only
    # when restoring the persisted feature-major table below.
    values = frame[samples].to_numpy(dtype=float).T
    if not np.isfinite(values).all() or (values < 0).any():
        _mark(step, "failed", "步骤 2 输出有负值或非有限单元；乘性校正只允许非负有限强度")
        return None
    function = _shared("batch_ratio_correct")
    try:
        outcome = function(
            values,
            np.array(batch_ids, dtype=object),
        )
    except TypeError as exc:
        raise SharedPreprocessingUnavailable(
            "shared.preprocessing.batch_ratio_correct 的签名与契约调用不符"
            f"（需接受 (values, batch_ids)）：{exc}"
        ) from exc
    except ValueError as exc:
        _mark(step, "failed", f"batch_ratio_correct 拒绝输入: {exc}")
        return None
    corrected, shared_audit = _split_batch_ratio_result(outcome)
    corrected = np.asarray(corrected, dtype=float)
    if corrected.shape != values.shape:
        _mark(step, "failed", f"batch_ratio_correct 输出形状 {corrected.shape} != {values.shape}")
        return None
    if not np.isfinite(corrected).all() or (corrected < 0).any():
        _mark(step, "failed", "批内比例校正输出出现非有限或负值；不裁剪、不加常数")
        return None
    feature_ids = frame.feature_id.astype(str).tolist()
    checks = _verify_batch_ratio_audit(shared_audit, values, corrected, batch_ids, feature_ids)
    step["audit"].update(checks)
    if checks["status"] != "consistent":
        _mark(step, "failed", "; ".join(checks["problems"]))
        return None
    out = frame[["feature_id", *[c for c in frame.columns if c not in samples and c != "feature_id"]]].copy()
    out[samples] = corrected.T
    step["audit"]["shared_function_audit"] = _json_safe(shared_audit)
    pd.DataFrame(
        [
            {
                "feature_id": fid,
                "batch_id": batch,
                "reference_median": checks["reference_median"].get(fid),
                "batch_median": checks["batch_median"].get((fid, batch)),
                "multiplier": checks["multiplier"].get((fid, batch)),
            }
            for fid in feature_ids
            for batch in sorted(set(batch_ids))
        ]
    ).to_csv(out_dir / "batch_ratio_audit.csv", index=False)
    step["artifact_paths"].update(
        {
            "feature_table_linear": _write_matrix(out, out_dir / "feature_table_linear.csv"),
            "batch_ratio_audit": str(out_dir / "batch_ratio_audit.csv"),
        }
    )
    _mark(step, "success")
    log.append(f"[step3] batch_ratio success batches={len(set(batch_ids))} features={len(feature_ids)}")
    return out


def _split_batch_ratio_result(outcome):
    """接受 ``(corrected, audit)`` 或 ``{"corrected": ..., "audit": ...}`` 两种契约形状。"""
    if isinstance(outcome, tuple) and len(outcome) == 2:
        return outcome[0], outcome[1]
    if isinstance(outcome, Mapping):
        for key in ("corrected", "values", "matrix"):
            if key in outcome:
                return outcome[key], outcome.get("audit", outcome)
    raise SharedPreprocessingUnavailable(
        "batch_ratio_correct 必须返回 (corrected, audit) 或含 "
        "'corrected'/'audit' 的 dict（契约 §3.1）"
    )


def _verify_batch_ratio_audit(shared_audit, values, corrected, batch_ids, feature_ids):
    """按契约 §3.1 的公式复核共享函数审计；只校验，不另算一套算法。

    共享审计缺字段/无法解析 → ``status="unverifiable"``（依赖待核对，不冒充一致）；
    任一公式不符 → ``status="inconsistent"`` 并使步骤失败。
    """
    empty = {"reference_median": {}, "batch_median": {}, "multiplier": {}}
    if not isinstance(shared_audit, Mapping):
        return {**empty, "status": "unverifiable",
                "problems": ["batch_ratio_correct 未返回审计 dict（return_audit 不支持或为空）"]}
    reference = _parse_audit_map(shared_audit.get("reference_median"), "feature")
    batch_median = _parse_audit_map(shared_audit.get("batch_median"), "feature_batch")
    multiplier = _parse_audit_map(shared_audit.get("multiplier"), "feature_batch")
    # The actual shared producer returns feature vectors and batch-major arrays.
    # Bind their declared axes without changing any numeric audit values.
    if isinstance(shared_audit.get("reference_median"), np.ndarray):
        labels = list(map(str, shared_audit.get("batch_ids", [])))
        ref = np.asarray(shared_audit["reference_median"])
        med = np.asarray(shared_audit.get("batch_median"))
        mult = np.asarray(shared_audit.get("multiplier"))
        if (len(labels) == len(set(labels)) and set(labels) == set(batch_ids)
                and ref.shape == (len(feature_ids),)
                and med.shape == mult.shape == (len(labels), len(feature_ids))):
            reference = dict(zip(feature_ids, ref))
            batch_median = {(fid, label): med[b, f] for b, label in enumerate(labels)
                            for f, fid in enumerate(feature_ids)}
            multiplier = {(fid, label): mult[b, f] for b, label in enumerate(labels)
                          for f, fid in enumerate(feature_ids)}
    if reference is None or batch_median is None or multiplier is None:
        return {**empty, "status": "unverifiable",
                "problems": ["共享审计缺少/无法解析 reference_median、batch_median 或 multiplier"
                             "（键需含 feature_id 与 batch 标签）"]}
    problems: list[str] = []
    for field in ("fit_sample_ids", "batch_ids"):
        if field not in shared_audit:
            problems.append(f"共享审计缺少 {field} 字段（契约 §3.1）")
    reported_batches = set(map(str, shared_audit.get("batch_ids") or []))
    if reported_batches and not reported_batches <= set(batch_ids):
        problems.append(f"审计 batch_ids {sorted(reported_batches)} 含目标样本之外的批次")
    expected_ref: dict[str, float | None] = {}
    for index, fid in enumerate(feature_ids):
        positive = values[:, index][values[:, index] > 0]
        expected_ref[fid] = float(np.median(positive)) if positive.size else None
        if expected_ref[fid] is None:
            problems.append(f"特征 {fid} 无正测值，参考中位数不可估计")
        elif not _close(reference.get(fid), expected_ref[fid]):
            problems.append(
                f"特征 {fid} reference_median={reference.get(fid)} != 批次池化正测中位数 {expected_ref[fid]}"
            )
    unique_batches = sorted(set(batch_ids))
    for index, fid in enumerate(feature_ids):
        for batch in unique_batches:
            mask = np.array([b == batch for b in batch_ids])
            positive = values[mask, index][values[mask, index] > 0]
            meas = float(np.median(positive)) if positive.size else None
            if meas is None or meas <= 0:
                problems.append(f"特征 {fid} 在批次 {batch} 无正测值；乘数非法")
                continue
            if not _close(batch_median.get((fid, batch)), meas):
                problems.append(
                    f"特征 {fid} 批次 {batch} batch_median={batch_median.get((fid, batch))} != {meas}"
                )
            mult = multiplier.get((fid, batch))
            want = expected_ref[fid] / meas if expected_ref[fid] else None
            if want is None or not _close(mult, want):
                problems.append(f"特征 {fid} 批次 {batch} multiplier={mult} != ref/meas={want}")
                continue
            target = values[mask, index] * float(mult)
            if not np.allclose(corrected[mask, index], target, rtol=1e-9, atol=1e-12):
                problems.append(f"特征 {fid} 批次 {batch} 校正值 != P*multiplier")
    median_of_medians: dict[str, float | None] = {}
    for index, fid in enumerate(feature_ids):
        per_batch = []
        for batch in unique_batches:
            mask = np.array([b == batch for b in batch_ids])
            positive = values[mask, index][values[mask, index] > 0]
            if positive.size:
                per_batch.append(float(np.median(positive)))
        median_of_medians[fid] = float(np.median(per_batch)) if per_batch else None
    differs = [
        fid for fid in feature_ids
        if median_of_medians[fid] is not None and not _close(reference.get(fid), median_of_medians[fid])
    ]
    return {
        "status": "inconsistent" if problems else "consistent",
        "problems": problems,
        "reference_median": reference,
        "batch_median": batch_median,
        "multiplier": multiplier,
        "median_of_batch_medians": median_of_medians,
        "median_of_batch_medians_used": False,
        "reference_differs_from_median_of_medians": differs,
        "formula_verified": "ref=median(pooled positive); multiplier=ref/median(batch positive)",
    }


def _close(left, right) -> bool:
    if left is None or right is None:
        return False
    try:
        return math.isclose(float(left), float(right), rel_tol=1e-9, abs_tol=1e-12)
    except (TypeError, ValueError):
        return False


def _parse_audit_map(value, kind):
    """解析 {feature: v} / {(feature, batch): v}；也接受带 feature_id 的行列表。"""
    if value is None:
        return None
    result: dict[Any, Any] = {}
    if isinstance(value, Mapping):
        for key, item in value.items():
            if kind == "feature":
                if isinstance(key, (tuple, list)):
                    return None
                result[str(key)] = item
            else:
                if not isinstance(key, (tuple, list)) or len(key) != 2:
                    return None
                result[(str(key[0]), str(key[1]))] = item
        return result
    if isinstance(value, (list, tuple)) and value and isinstance(value[0], Mapping):
        for row in value:
            fid = row.get("feature_id")
            if fid is None:
                return None
            batch = row.get("batch_id", row.get("batch"))
            if kind == "feature":
                if batch is not None:
                    return None
                result[str(fid)] = row.get("reference_median", row.get("value"))
            else:
                if batch is None:
                    return None
                result[(str(fid), str(batch))] = row.get("value", row.get("multiplier", row.get("batch_median")))
        return result
    return None


# ============================================================ 步骤 4
def _step4_log2(frame, samples, params, out_dir, step, log):
    """步骤 4：对步骤 3 的线性正值做**唯一一次** log2；zero_policy='error'。"""
    step["parameters"].update(
        {
            "transform": "log2",
            "log_base": "2",
            "zero_policy": params["zero_policy"],
            "add_constant": None,
            "clipping": None,
            "note": "步骤 3 的 ln/exp 是校正内部的域往返，不计为本次 log2",
        }
    )
    values = frame[samples].to_numpy(dtype=float)
    finite = np.isfinite(values)
    nonpositive = finite & (values <= 0)
    step["audit"].update(
        {
            "nonpositive_cells": int(nonpositive.sum()),
            "nonfinite_cells": int((~finite).sum()),
            "zero_cells": int((finite & (values == 0)).sum()),
            "input_all_positive_finite": bool(finite.all() and (values > 0).all()),
        }
    )
    if not finite.all() or not (values > 0).all():
        _mark(
            step,
            "failed",
            f"步骤 3 输出含 {int(nonpositive.sum())} 个 ≤0 与 {int((~finite).sum())} 个非有限单元；"
            "zero_policy='error' 拒绝 log2（禁止加常数往返，禁止步骤 4 后再 impute）",
        )
        return None
    out = frame[["feature_id", *[c for c in frame.columns if c not in samples and c != "feature_id"]]].copy()
    out[samples] = np.log2(values)
    step["audit"]["log2_applications"] = 1
    step["artifact_paths"]["feature_table_log2"] = _write_matrix(
        out, out_dir / "feature_table_log2.csv"
    )
    _mark(step, "success")
    log.append(f"[step4] log2 success features={len(out)} samples={len(samples)}")
    return out


# ============================================================ 步骤 5
def _step5_scale(frame, samples, params, out_dir, step, log):
    """步骤 5：UV/Auto → (log2(linear) - mean) / std（ddof 显式）。"""
    scaling = params["scaling"]
    step["parameters"].update(
        {
            "scaling": scaling,
            "consumer_scaling": "uv",
            "scaling_resolution": (
                "auto 在消费者视图中解析为 uv（无常数特征时自动规则没有额外分支）"
                if scaling == "auto"
                else "显式 uv"
            ),
            "formula": "(log2(linear_view) - mean) / std",
            "mean_definition": "在 log2 域、对保留样本取算术均值",
            "std_definition": "在 log2 域、对保留样本取标准差",
            "ddof": SCALING_DDOF,
            "exclude_constant_features": bool(params["exclude_constant_features"]),
            "nonlinear_pseudo_zscore": False,
        }
    )
    log2_values = frame[samples].to_numpy(dtype=float)
    mean = log2_values.mean(axis=1)
    std = log2_values.std(axis=1, ddof=SCALING_DDOF)
    roundoff = np.finfo(float).eps * np.maximum(1.0, np.max(np.abs(log2_values), axis=1)) * 8
    constant_mask = ~np.isfinite(std) | (std <= roundoff)
    constant_ids = frame.feature_id.astype(str)[constant_mask].tolist()
    step["audit"].update(
        {
            "constant_features": constant_ids,
            "constant_feature_count": len(constant_ids),
            "features_with_nonfinite_std": frame.feature_id.astype(str)[~np.isfinite(std)].tolist(),
        }
    )
    if constant_ids and not params["exclude_constant_features"]:
        _mark(
            step,
            "failed",
            f"UV/Auto 遇到 {len(constant_ids)} 个零方差特征 {constant_ids[:10]}；默认失败，"
            "不把标准差替换成 1 制造伪 z-score",
        )
        return None
    keep = ~constant_mask
    step["audit"]["excluded_from_model_view"] = constant_ids if constant_ids else []
    step["audit"]["retained_in_linear_view"] = constant_ids if constant_ids else []
    if not keep.any():
        _mark(step, "failed", "排除常数特征后模型视图没有剩余特征")
        return None
    model_frame = frame.loc[keep].copy()
    scaled = (log2_values[keep] - mean[keep, None]) / std[keep, None]
    if not np.isfinite(scaled).all():
        _mark(step, "failed", "UV 标度化输出含非有限值")
        return None
    model_frame[samples] = scaled
    pd.DataFrame(
        {
            "feature_id": model_frame.feature_id.astype(str),
            "mean": mean[keep],
            "std": std[keep],
            "n_samples": len(samples),
            "ddof": SCALING_DDOF,
        }
    ).to_csv(out_dir / "scaling_parameters.csv", index=False)
    step["artifact_paths"].update(
        {
            "feature_table_model": _write_matrix(model_frame, out_dir / "feature_table_model.csv"),
            "scaling_parameters": str(out_dir / "scaling_parameters.csv"),
        }
    )
    _mark(step, "success")
    log.append(
        f"[step5] {scaling} success model_features={len(model_frame)} "
        f"excluded_constant={len(constant_ids)}"
    )
    return model_frame


# ============================================================ 步骤 6
def _step6_outlier_review(model, samples, params, out_dir, step, log):
    """步骤 6：PCA 距离诊断（默认不删除样本）。"""
    n_components = int(params["pca_n_components"])
    step["parameters"].update(
        {
            "diagnosis": "pca_distance",
            "n_pcs": n_components,
            "n_components_selection": (
                "固定 2；选择原则沿用 step6._select_knn_neighbors 的遮蔽重建误差思路，"
                "本步只诊断、不参与建模样本选择"
            ),
            "pca_fit": "零中心 SVD（等价于 correlation-matrix PCA）",
            "distance": "PC 空间内按 PC 标准差(ddof=0)归一化后的欧氏距离",
            "outlier_rule": (
                f"任一 PC 距离 > median + {PCA_MAD_FACTOR} * {PCA_MAD_SCALE} * MAD 时标记"
            ),
            "sample_removal": "none（默认永不自动删样本）",
            "domain": "log2 模型特征（UV 之前）",
        }
    )
    X = model[samples].to_numpy(dtype=float).T  # samples × features
    n_samples, n_features = X.shape
    available = max(0, min(n_samples - 1, n_features))
    step["audit"].update(
        {"n_samples": n_samples, "n_model_features": n_features, "n_pcs_available": available}
    )
    if available < n_components:
        _mark(
            step,
            "blocked",
            f"样本/特征不足：请求 n_pcs={n_components}，当前最多可用 {available} 个主成分；"
            "不放宽主成分数冒充成功",
        )
        return None
    step["audit"]["masked_cell_neighbor_choice"] = {
        "helper": "step6._select_knn_neighbors",
        "used_for": "diagnostic 参考（本步不拟合模型）",
    }
    centered = X - X.mean(axis=0)
    _, singular, vt = np.linalg.svd(centered, full_matrices=False)
    scores = centered @ vt[:n_components].T
    pc_std = scores.std(axis=0, ddof=0)
    distances = np.sqrt(((scores / pc_std) ** 2).sum(axis=1))
    median = float(np.median(distances))
    mad = float(np.median(np.abs(distances - median)))
    threshold = median + PCA_MAD_FACTOR * PCA_MAD_SCALE * mad
    flagged = [s for s, d in zip(samples, distances) if d > threshold]
    explained = (singular[:n_components] ** 2) / np.sum(singular ** 2)
    pd.DataFrame(
        {
            "sample_id": list(samples),
            **{f"PC{i + 1}": scores[:, i] for i in range(n_components)},
            "distance": distances,
            "flagged": [s in set(flagged) for s in samples],
        }
    ).to_csv(out_dir / "sample_pca_distances.csv", index=False)
    step["audit"].update(
        {
            "explained_variance_ratio": [float(v) for v in explained],
            "distance_median": median,
            "distance_mad": mad,
            "flagged_samples": flagged,
            "samples_removed": [],
            "n_removed": 0,
        }
    )
    step["artifact_paths"]["sample_pca_distances"] = str(out_dir / "sample_pca_distances.csv")
    _mark(step, "success")
    log.append(f"[step6] pca success n={n_samples} pcs={n_components} flagged={flagged}")
    return True


# ============================================================ 发布
def _artifact_uri(logical: str, name: str) -> str:
    return f"artifact://{logical}:{name}"


def _consumer_views(params, module_dir, *, samples):
    """构造交给 ArtifactManifest.publish 的 feature_views（namespace/contrast/变换/泄漏）。"""
    linear_path = str(module_dir / "feature_table_linear.csv")
    model_path = str(module_dir / "feature_table_model.csv")
    pre_path = str(module_dir / "feature_table_pre_imputation.csv")
    audit_path = str(module_dir / AUDIT_FILE)
    contrast = params["contrast_id"]
    if params["recipe"] == "qc_rlsc_v1":
        linear_quantity = "qc_rlsc_corrected_intensity"
        transform_history = ["total_area", "qc_rlsc", "log2", "uv"]
    elif params["recipe"] == "batch_ratio_v1":
        linear_quantity = "batch_ratio_corrected_relative_area"
        transform_history = ["total_area", "batch_ratio", "log2", "uv"]
    else:
        linear_quantity = "total_area_normalized_intensity"
        transform_history = ["total_area", "log2", params["scaling"]]
    linear_ids = read_table(linear_path)["feature_id"].astype(str).tolist()
    model_ids = read_table(model_path)["feature_id"].astype(str).tolist()
    pre_ids = read_table(pre_path)["feature_id"].astype(str).tolist()
    linear_view = build_feature_view(
        view_id=f"{params['feature_namespace']}:preprocessing_linear:{module_dir}",
        path=linear_path,
        kind="preprocessing_linear",
        feature_ids=linear_ids,
        sample_ids=samples,
        namespace=params["feature_namespace"],
        processing_audit_path=audit_path,
        quantity=linear_quantity,
        intensity_scale="linear",
        extra={
            "contrast_id": contrast,
            "transform_history": transform_history[:2] if params["recipe"] != "general_v1" else ["total_area"],
            "step": 3,
            "producer": params["recipe"],
        },
    )
    model_view = build_feature_view(
        view_id=f"{params['feature_namespace']}:preprocessing_model:{module_dir}",
        path=model_path,
        kind="preprocessing_model",
        feature_ids=model_ids,
        sample_ids=samples,
        namespace=params["feature_namespace"],
        processing_audit_path=audit_path,
        parent_view_ids=[linear_view["view_id"]],
        quantity="uv_scaled_log2_intensity",
        intensity_scale="log2",
        extra={
            "contrast_id": contrast,
            "transform_history": transform_history,
            "preprocessing_leakage": params["leakage"],
            "step": 5,
            "producer": params["recipe"],
        },
    )
    pre_view = build_feature_view(
        view_id=f"{params['feature_namespace']}:statistics_input:{module_dir}",
        path=pre_path,
        kind="statistics_input",
        feature_ids=pre_ids,
        sample_ids=samples,
        namespace=params["feature_namespace"],
        processing_audit_path=audit_path,
        quantity="knn_completed_pre_batch_intensity",
        intensity_scale="linear",
        extra={
            "contrast_id": contrast,
            "transform_history": ["filter_and_knn_scope"],
            "step": 1,
            "producer": params["recipe"],
            "pre_imputation": True,
            "post_knn_matrix": True,
            "committed_to_six_step": False,
        },
    )
    return [linear_view, model_view, pre_view]


def _publish_success(params, paths, steps, samples, log):
    """六步全部成功后才发布消费者视图；返回结果字段字典。"""
    module_dir = paths["module"]
    linear_path = steps[2]["artifact_paths"]["feature_table_linear"]
    model_path = steps[4]["artifact_paths"]["feature_table_model"]
    pre_internal = steps[0]["artifact_paths"]["feature_table_post_impute"]
    linear = read_table(linear_path)
    model = read_table(model_path)
    linear_ids = linear.feature_id.astype(str).tolist()
    model_ids = model.feature_id.astype(str).tolist()
    linear_values = linear[list(samples)].to_numpy(dtype=float)
    if not np.isfinite(linear_values).all() or not (linear_values > 0).all():
        raise RuntimeError("linear view 必须全为有限正值；拒绝发布")
    if not np.isfinite(model[list(samples)].to_numpy(dtype=float)).all():
        raise RuntimeError("model view 必须全有限；拒绝发布")
    if not set(model_ids) <= set(linear_ids):
        raise RuntimeError("model view 特征必须是 linear view 的子集")
    # Blank injections remain in internal stage evidence, but are never
    # published as untransformed numeric columns in consumer matrices.
    blank_columns = [sample for sample in params["all_samples"]
                     if params["role_by_col"].get(sample) == "blank"]
    consumer_linear = _write_matrix(linear.drop(columns=blank_columns, errors="ignore"),
                                    module_dir / "feature_table_linear.csv")
    consumer_model = _write_matrix(model.drop(columns=blank_columns, errors="ignore"),
                                   module_dir / "feature_table_model.csv")
    consumer_pre = _write_matrix(read_table(pre_internal).drop(columns=blank_columns, errors="ignore"),
                                 module_dir / "feature_table_pre_imputation.csv")
    views = _consumer_views(params, module_dir, samples=samples)
    write_feature_views(str(module_dir), views)
    copy_acquisition_provenance(str(Path(params["source"]).parent), str(module_dir))
    _collect_provenance(
        module_dir / "_provenance",
        [Path(linear_path).parent / "_provenance", Path(model_path).parent / "_provenance"],
    )
    method_audit = paths["stages"] / "normalize" / "method_audit.json"
    if method_audit.is_file():
        (module_dir / "method_audit.json").write_bytes(method_audit.read_bytes())
    log.append(f"[publish] views={[v['kind'] for v in views]}")
    return {
        "linear_view": _artifact_uri(params["logical_name"], "linear"),
        "model_view": _artifact_uri(params["logical_name"], "model"),
        "pre_imputation_view": _artifact_uri(params["logical_name"], "pre_imputation"),
        "downstream_preprocessing_input_dir": consumer_pre,
        "feature_views": views,
        "published_paths": {
            "linear": consumer_linear,
            "model": consumer_model,
            "pre_imputation": consumer_pre,
        },
    }


def _collect_provenance(target: Path, sources: Sequence[Path]) -> None:
    """把各步 ``_provenance`` sidecar 汇总到消费者视图目录（同名内容冲突即报错）。"""
    target.mkdir(parents=True, exist_ok=True)
    for directory in sources:
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if not path.is_file():
                continue
            destination = target / path.name
            if destination.exists():
                if destination.read_bytes() != path.read_bytes():
                    raise RuntimeError(f"_provenance 冲突: {path} 与 {destination} 内容不同")
                continue
            destination.write_bytes(path.read_bytes())


def _write_outputs(paths, result, params, log):
    module_dir = paths["module"]
    (module_dir / "_provenance").mkdir(parents=True, exist_ok=True)
    audit = {
        "schema_version": 1,
        "tool": "pre_statistics",
        "recipe": result["recipe"],
        "status": result["status"],
        "contrast_id": params["contrast_id"],
        "feature_namespace": params["feature_namespace"],
        "preprocessing_leakage": result["preprocessing_leakage"],
        "effective_parameters": _json_safe(params["effective_parameters"]),
        "steps": _json_safe(result["steps"]),
        "failure": _json_safe(result["failure"]),
        "linear_view": result["linear_view"],
        "model_view": result["model_view"],
        "pre_imputation_view": result["pre_imputation_view"],
        "downstream_preprocessing_input_dir": result["downstream_preprocessing_input_dir"],
        "feature_views": _json_safe(result["feature_views"]),
        "leakage_declaration": (
            "02 对全体样本（含 QC）的六步结果只用于描述分析与最终拟合，不构成无泄漏交叉验证证据。"
            "QC-RLSC/批内比例校正是上游条件校正：除非 03 从本审计指向的 statistics_input 视图"
            "（pre_imputation）在折内重新拟合步骤 3，否则必须标注 preprocessing_leakage=qc_rlsc_upstream。"
        ),
        "unknowns": [
            "KNN 填补后的 QC 精度不等于原始观测 QC 精度。",
            "有限值或 0 数值本身不代表 extraction detected。",
            "qc_rlsc_lowess_v1 是工程变体，不复现 qcrlscR 数值。",
        ],
    }
    audit_path = module_dir / "_provenance" / AUDIT_FILE
    audit_path.write_text(
        json.dumps(_json_safe(audit), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8"
    )
    result["audit_path"] = str(audit_path)
    summary = {
        "status": result["status"],
        "recipe": result["recipe"],
        "contrast_id": result["contrast_id"],
        "steps": [
            {"step": s["step"], "name": s["name"], "method": s["method"], "status": s["status"],
             "reason": s["reason"]}
            for s in result["steps"]
        ],
        "linear_view": result["linear_view"],
        "model_view": result["model_view"],
        "pre_imputation_view": result["pre_imputation_view"],
        "preprocessing_leakage": result["preprocessing_leakage"],
        "failure": _json_safe(result["failure"]),
        "audit_path": result["audit_path"],
    }
    summary_path = module_dir / SUMMARY_FILE
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8"
    )
    result["summary_path"] = str(summary_path)
    log.append(f"[done] status={result['status']} failure={result['failure']}")
    (module_dir / LOG_FILE).write_text("\n".join(log) + "\n", encoding="utf-8")
    return result


# ============================================================ 驱动
def _run(recipe: str, params: dict[str, Any], prepare) -> dict[str, Any]:
    """两个入口共用的驱动：准备 → 六步 → 审计/摘要。返回契约 §3.5 字段。

    ``prepare(params, frame, samples, metadata, role_by_col)`` 由各配方模块提供，
    返回 ``{"blocked": {"step", "status", "reason", "audit"}}`` 时在步骤 3 处阻塞。
    """
    run_dir = _allocate_run_dir(params["output_dir"])
    source = _resolve_source(params["input_dir"])
    _check_clear_input(source, params.get("input_dir"))
    paths = _prepare_dirs(run_dir)
    log = [f"recipe={recipe} contrast_id={params['contrast_id']} source={source}"]
    params["source"] = source
    params["logical_name"] = run_dir.name
    params["recipe"] = recipe
    frame, samples = _load_matrix(source)
    metadata, role_by_col, unresolved, role_col = _metadata_roles(
        params["metadata_csv"], samples, params.get("role_column")
    )
    if unresolved:
        raise ValueError(f"metadata 缺少明确 sample/qc/blank 角色的样本: {unresolved}")
    params["samples"] = samples
    params["all_samples"] = list(samples)
    params["numeric_samples"] = [s for s in samples if role_by_col.get(s) != "blank"]
    params["role_by_col"] = role_by_col
    params["feature_namespace"] = _feature_namespace(source)

    steps = _new_steps(recipe)
    setup = prepare(params, frame, samples, metadata, role_by_col)
    preflight_block = setup.get("blocked")
    if preflight_block and int(preflight_block["step"]) != 3:
        raise RuntimeError(f"步骤 3 配方预判返回了非法步骤号: {preflight_block['step']}")
    _execute_steps(
        recipe, params, paths, frame, samples, metadata, steps, log,
        preflight_block=preflight_block,
    )

    status = _overall(steps)
    result: dict[str, Any] = {
        "status": status,
        "recipe": recipe,
        "steps": steps,
        "linear_view": "",
        "model_view": "",
        "pre_imputation_view": "",
        "audit_path": "",
        "feature_views": [],
        "preprocessing_leakage": "not_applicable",
        "failure": None,
        "downstream_preprocessing_input_dir": "",
        "output_dir": str(run_dir),
        "source_path": source,
        "contrast_id": params["contrast_id"],
        "started_at_utc": params.get("started_at_utc", ""),
        "finished_at_utc": _utc_timestamp(),
        "elapsed_seconds": round(_utc_seconds() - float(params.get("started_at_seconds", 0.0)), 3),
    }
    first_failure = next((s for s in steps if s["status"] != "success"), None)
    if first_failure is not None:
        result["failure"] = {
            "step": int(first_failure["step"]),
            "status": first_failure["status"],
            "reason": first_failure["reason"],
        }
    if status == "success":
        params["leakage"] = {
            "qc_rlsc_v1": "qc_rlsc_upstream",
            "batch_ratio_v1": "batch_ratio_upstream",
            "general_v1": "no_drift_or_batch_correction",
        }[recipe]
        result.update(_publish_success(params, paths, steps, params["numeric_samples"], log))
        result["preprocessing_leakage"] = params["leakage"]
        for step in (steps[2], steps[4]):
            step["audit"]["preprocessing_leakage"] = params["leakage"]
        steps[4]["audit"]["model_view_definition"] = (
            "(log2(feature_table_linear) - mean) / std；mean/std 见 scaling_parameters.csv，"
            f"ddof={SCALING_DDOF}"
        )
        steps[4]["audit"]["reimputation_after_step4"] = False
    else:
        for step in steps:
            step.setdefault("audit", {})
        result["failure"]["no_consumer_view"] = (
            "六步未全部 success：不发布 linear/model/pre_imputation 消费者视图"
        )
    return _write_outputs(paths, result, params, log)


def _execute_steps(recipe, params, paths, frame, samples, metadata, steps, log, *, preflight_block=None):
    """按固定顺序执行六步；任一步非 success → 其余 not_applicable。"""
    stage_dirs = {number: _stage_dir(paths, name) for number, name in STAGE_ORDER.items()}
    all_na = _all_na_features(frame, samples)
    if all_na:
        _mark(
            steps[0],
            "failed",
            f"原始特征表存在 {len(all_na)} 个所有样本均缺失的特征 {all_na[:10]}；"
            "必须在步骤 1 过滤之前 failed，不能靠过滤/填补隐藏",
        )
        steps[0]["audit"].update({"all_na_features": all_na, "checked_before_filtering": True})
        _skip_after(steps, 0)
        log.append(f"[step1] failed: all-NA features {all_na[:10]}")
        return

    step1 = _step1_filter_impute(
        frame, samples, metadata, params, stage_dirs[1], steps[0], log, params["source"]
    )
    if step1 is None:
        _skip_after(steps, 0)
        return
    step2 = _step2_total_area(
        step1, params["fit_samples"], params["metadata_csv"], stage_dirs[2], steps[1], log,
        params["source"], params,
    )
    if step2 is None:
        _skip_after(steps, 1)
        return
    if preflight_block:
        index = 2
        _mark(steps[index], preflight_block["status"], preflight_block["reason"])
        steps[index]["audit"].update(preflight_block.get("audit") or {})
        _skip_after(steps, index)
        log.append(f"[step3] {steps[index]['status']}: {steps[index]['reason']}")
        return
    numeric = params["numeric_samples"]
    if recipe == "qc_rlsc_v1":
        step3 = _step3_qc_rlsc(step2, numeric, params, stage_dirs[3], steps[2], log)
    elif recipe == "batch_ratio_v1":
        step3 = _step3_batch_ratio(step2, numeric, params, stage_dirs[3], steps[2], log)
    else:
        step3 = _step3_no_correction(step2, numeric, params, stage_dirs[3], steps[2], log)
    if step3 is None:
        _skip_after(steps, 2)
        return
    step4 = _step4_log2(step3, numeric, params, stage_dirs[4], steps[3], log)
    if step4 is None:
        _skip_after(steps, 3)
        return
    step5 = _step5_scale(step4, numeric, params, stage_dirs[5], steps[4], log)
    if step5 is None:
        _skip_after(steps, 4)
        return
    _step6_outlier_review(step5, numeric, params, stage_dirs[6], steps[5], log)


def _feature_namespace(source: str) -> str:
    views = load_feature_views(str(Path(source).parent))
    namespaces = {str(v.get("feature_namespace")) for v in views if v.get("feature_namespace")}
    if len(namespaces) == 1:
        return next(iter(namespaces))
    return "feature-space:" + str(Path(source).resolve().parent)


def _utc_seconds() -> float:
    return time.time()


def _utc_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _step_method_name(recipe: str, number: int) -> str:
    return STEP_METHODS[recipe][number]


def _base_effective_parameters(params: Mapping[str, Any], recipe: str) -> dict[str, Any]:
    """审计里的真实生效参数（与入口签名一一对应，不虚构）。"""
    keys = (
        "presence_basis", "missing_value_basis", "intensity_filter", "presence_filter",
        "min_presence", "presence_scope", "knn_neighbors", "zero_policy", "scaling",
        "exclude_constant_features", "contrast_id", "recipe",
    )
    effective = {key: params.get(key) for key in keys if key in params}
    effective["recipe"] = recipe
    effective["role_column"] = params.get("role_column")
    for key in ("qc_rlsc_frac", "qc_rlsc_it", "batch_column", "group_column",
                "batch_effect_assumption", "batch_effect_evidence", "injection_order_column"):
        if key in params:
            effective[key] = params[key]
    effective["steps"] = [
        {"step": number, "name": STEP_NAMES[number], "method": STEP_METHODS[recipe][number]}
        for number in range(1, 7)
    ]
    return effective


def _step2_scope(params: Mapping[str, Any], role_by_col: Mapping[str, str]) -> list[str]:
    """步骤 2 的样本范围（与步骤 1 一致；与既有 preprocess_feature_matrix 的 blank 排除一致）。"""
    return [s for s in params["samples"] if role_by_col.get(s) != "blank"]


def _knn_config(params: Mapping[str, Any]) -> list[str]:
    """步骤 1 的拟合样本范围（blank 不参与 KNN donor/填补）。"""
    return [s for s in params["samples"] if params["role_by_col"].get(s) != "blank"]
