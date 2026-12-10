"""02 六步通用配方：不执行漂移校正或批次校正。"""
from __future__ import annotations

import time
from typing import Any

from src.tools.pre_statistics import _pipeline as core

RECIPE = "general_v1"


def run_general_pipeline(
    input_dir: str,
    output_dir: str,
    *,
    metadata_csv: str,
    contrast_id: str,
    presence_basis: str = "legacy_finite",
    missing_value_basis: str | None = None,
    zero_policy: str = "error",
    scaling: str = "uv",
    presence_filter: bool = True,
    min_presence: float = 0.8,
    presence_scope: str = "all_samples",
    knn_neighbors: int = 5,
    missing_value_policy: str = "preserve_zero",
    exclude_constant_features: bool = False,
    role_column: str | None = None,
    pca_n_components: int = core.PCA_N_COMPONENTS,
) -> dict[str, Any]:
    """过滤填补、总面积归一化、变换、标度化并复核异常，不做校正。"""
    core._choice(presence_basis, "presence_basis", core.PRESENCE_BASES)
    core._choice(zero_policy, "zero_policy", core.ZERO_POLICIES)
    core._choice(scaling, "scaling", core.SCALING_CHOICES)
    core._choice(missing_value_policy, "missing_value_policy", ("preserve_zero", "zero_as_missing"))
    core._choice(presence_scope, "presence_scope", ("all_samples", "any_group"))
    if missing_value_policy == "zero_as_missing" and not (
        isinstance(missing_value_basis, str) and missing_value_basis.strip()
    ):
        raise ValueError("zero_as_missing requires missing_value_basis evidence or explicit assumption")
    if not isinstance(contrast_id, str) or not contrast_id.strip():
        raise ValueError("contrast_id is required and must be a non-empty string")
    started = time.time()
    params: dict[str, Any] = {
        "output_dir": output_dir,
        "input_dir": input_dir,
        "metadata_csv": metadata_csv,
        "role_column": role_column,
        "presence_basis": presence_basis,
        "missing_value_basis": missing_value_basis,
        "missing_value_policy": missing_value_policy,
        "zero_policy": zero_policy,
        "scaling": scaling,
        "contrast_id": contrast_id,
        "presence_filter": bool(presence_filter),
        "min_presence": float(min_presence),
        "presence_scope": presence_scope,
        "knn_neighbors": int(knn_neighbors),
        "intensity_filter": False,
        "exclude_constant_features": bool(exclude_constant_features),
        "pca_n_components": int(pca_n_components),
        "started_at_utc": core._utc_timestamp(),
        "started_at_seconds": started,
    }
    params["effective_parameters"] = core._base_effective_parameters(params, RECIPE)
    return core._run(RECIPE, params, prepare_general_recipe)


def prepare_general_recipe(params, frame, samples, metadata, role_by_col):
    params["fit_samples"] = core._knn_config(params)
    params["effective_parameters"]["step2_sample_ids"] = core._step2_scope(params, role_by_col)
    return {}


