"""02 六步通用配方：不执行漂移校正或批次校正。"""
from __future__ import annotations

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
    background_ratio_filter: bool = True,
    blank_ratio_threshold: float = 2.0,
) -> dict[str, Any]:
    """过滤填补、总面积归一化、变换、标度化并复核异常，不做校正。

    output_dir 必须指向调用方已创建的空目录。目录缺失、非空或目标为文件、符号链接时直接报错，不另选位置。
    """
    params = core._prepare_common_params(
        output_dir=output_dir, input_dir=input_dir, metadata_csv=metadata_csv,
        role_column=role_column, presence_basis=presence_basis,
        missing_value_basis=missing_value_basis,
        missing_value_policy=missing_value_policy, zero_policy=zero_policy,
        scaling=scaling, contrast_id=contrast_id, presence_filter=presence_filter,
        background_ratio_filter=background_ratio_filter, blank_ratio_threshold=blank_ratio_threshold,
        min_presence=min_presence, presence_scope=presence_scope,
        knn_neighbors=knn_neighbors, exclude_constant_features=exclude_constant_features,
        pca_n_components=pca_n_components, recipe=RECIPE,
    )
    return core._run(RECIPE, params)
