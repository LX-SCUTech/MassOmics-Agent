"""03 supervised：PLS-DA 身份适配器（真实 R/ropls 多响应 PLS2）。

方法身份
--------
``ropls::opls(orthoI = 0)`` 的预测分量模型，Y = 多分类 one-hot 指示矩阵
（PLS2）。由既有 :func:`src.tools.statistics.supervised._ropls.run_ropls_plsda` 实现；本模块
**不包含**任何 PLS 数值算法、VIP 或单变量检验。

与 OPLS-DA 的关系
-----------------
OPLS-DA（有正交分量）在 :mod:`.opls_da` 中单独提供入口，二者不互相冒充。
需要真实折内验证（``validation_scope="fold_preprocessing"``）时只能用本入口，
由 ``run_ropls_plsda`` 调用 :mod:`src.tools.statistics.validation._fold_validation`（validation 独立
验证作者拥有该实现）；本 adapter 不复制或改写 fold 逻辑。

后端未验证声明
--------------
真实运行需要 Rscript 与 ropls。adapter 用输出目录中的 ``ropls_plsda.log``
（``exit_code=0``）和 ``ropls_runtime_info.txt``（ropls 版本）确认后端真实执行；
缺证据时 ``status="unverified"`` 并抛错，不返回成功。
"""
from __future__ import annotations

import os
from typing import Any

from ._adapter import forward, reject, write_adapter_audit

METHOD = "plsda"
METHOD_IDENTITY = "PLS-DA (ropls multi-response PLS2 on one-hot Y)"
BACKEND_IDENTITY = "R/ropls"
EXISTING_IMPLEMENTATION = "src.tools.statistics.supervised._ropls.run_ropls_plsda"
FORWARDED_PARAMETERS = (
    "input_dir", "output_dir", "metadata_csv", "pred_components", "n_permutations",
    "vip_threshold", "pvalue_threshold", "padj_threshold", "log2fc_threshold",
    "use_fdr", "scale_method", "seed", "transform_method", "pca_sample_scope",
    "group_mapping", "vip_strict", "cv_folds", "ncomp_pca", "component_selection",
    "max_components", "validation_scope", "inner_folds", "preprocessing_config",
    "preprocessing_input_dir", "input_type", "matrix_schema", "test_method",
    "use_fc_threshold", "effect_size_method",
    "subject_column", "subject_permutation_exchangeable",
)
LIMITATIONS = (
    "R/ropls is required; a missing dependency raises instead of falling back silently.",
    "Q2/pR2Y/pQ2 are internal fixed-fold estimates; they are not independent/external validation.",
    "component_selection='cv' Q2 is SELECTION-BIASED.",
    "Features constant across Role=='sample' are excluded from PLS-DA/VIP and audited upstream.",
)


def parameter_conditions():
    """Expose the constraints of this fixed method to the decision model."""
    return {"model_identity": METHOD, "adapter_limitations": list(LIMITATIONS),
            "resource_fields": "input_dir/output_dir/metadata_csv are outer arguments only",
            "model_scope": 'all_groups', "requirements": ['All confirmed biological groups, no orthogonal components.', 'Fixed or CV component selection.']}


def run_pls_da(input_dir: str, output_dir: str, metadata_csv: str | None = None,
               *, contrast_id: str = "",
               **parameters: Any) -> dict[str, Any]:
    """以 PLS-DA 身份调用 ``run_ropls_plsda``；所有参数原样转发。

    未提供 ``metadata_csv`` 时仅接受输入目录中唯一的候选文件。
    适配器还负责写出方法计划。
    未知参数在这里就失败，避免静默忽略。

    ``validation_scope="fold_preprocessing"`` 保持既有真实实现，不做任何替代。
    """
    os.makedirs(output_dir, exist_ok=True)
    from .._matrix import _resolve_metadata_csv

    unknown = sorted(set(parameters) - set(FORWARDED_PARAMETERS))
    audit: dict[str, Any] = {
        "method": METHOD, "method_identity": METHOD_IDENTITY,
        "backend_identity": BACKEND_IDENTITY,
        "existing_implementation": EXISTING_IMPLEMENTATION,
        "commercial_software": False, "sklearn_used": False,
        "adapter_computes_statistics": False,
        "input_dir": str(input_dir), "output_dir": str(output_dir),
        "contrast_id": contrast_id,
        "validation_scope": parameters.get("validation_scope", "fixed_matrix"),
        "limitations": list(LIMITATIONS),
    }
    if unknown:
        reject(output_dir, audit, f"unknown PLS-DA parameters: {unknown}")
    try:
        metadata_path = _resolve_metadata_csv(input_dir, metadata_csv)
    except (FileNotFoundError, ValueError) as exc:
        reject(output_dir, audit, str(exc))
    audit["metadata_csv"] = metadata_path
    audit["parameter_names"] = sorted(parameters)
    write_adapter_audit(output_dir, {**audit, "status": "planned"})

    from src.tools.statistics.supervised._ropls import run_ropls_plsda

    def call():
        return run_ropls_plsda(input_dir=input_dir, output_dir=output_dir,
                               metadata_csv=metadata_path, **parameters)

    return forward(output_dir, audit, call)


__all__ = ["BACKEND_IDENTITY", "FORWARDED_PARAMETERS", "LIMITATIONS", "METHOD",
           "METHOD_IDENTITY", "run_pls_da"]
