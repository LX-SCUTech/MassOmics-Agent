"""03 supervised：OPLS-DA 身份适配器（真实 R/ropls 正交投影，两个类别）。

方法身份
--------
``ropls::opls(predI = 1, orthoI >= 1)`` 监督拟合：一个预测分量加正交分量，
只支持**两个分析组**（两类）。由既有
:func:`src.tools.step8_statistical_analysis.statistical_analysis_simca_impl`
以 ``model_type="oplsda"`` 实现；本模块**不包含**任何 OPLS 数值算法、S 形图
或单变量检验。

明确限制：OPLS 没有折内 validation 支持
--------------------------------------
既有 OPLS-DA 路径只支持 ``validation_scope="fixed_matrix"`` 与
``component_selection="fixed"``，不接受 ``preprocessing_config`` /
``preprocessing_input_dir`` / ``max_components`` / ``group_mapping``（后者报
“requires model_type='plsda'”）。因此本 adapter:

- 拒绝 ``validation_scope != "fixed_matrix"``，并给出改用 PLS-DA 的明确错误；
- 不把任何固定矩阵 R2Y/Q2/置换结果称为“折内验证”，也不为 OPLS 虚构一个
  fold 循环；
- 没有 Python 回退：``allow_python_fallback`` 固定为 ``False``，回退模型身份
  （``Python/OPLS approximation``）不会被本 adapter 接受为成功。

后端未验证声明
--------------
真实运行需要 Rscript 与 ropls。成功条件与 :mod:`.pls_da` 相同：输出目录必须
有 ``ropls_plsda.log``（``exit_code=0``）与 ``ropls_runtime_info.txt``。R 后端
真实执行由 P13 测试代理实测。
"""
from __future__ import annotations

import os
from typing import Any

from ._adapter import forward, reject, write_adapter_audit

METHOD = "oplsda"
METHOD_IDENTITY = "OPLS-DA (ropls::opls predI=1, orthoI>=1; two classes)"
BACKEND_IDENTITY = "R/ropls"
EXISTING_IMPLEMENTATION = "src.tools.step8_statistical_analysis.statistical_analysis_simca_impl"
FORWARDED_PARAMETERS = (
    "input_dir", "output_dir", "metadata_csv", "pred_components", "ortho_components",
    "n_permutations", "vip_threshold", "pvalue_threshold", "padj_threshold",
    "log2fc_threshold", "use_fdr", "scale_method", "seed", "pca_sample_scope",
    "transform_method", "vip_strict", "cv_folds", "ncomp_pca", "input_type",
    "matrix_schema", "test_method", "use_fc_threshold", "effect_size_method", "comparison_groups",
)
SUPPORTED_VALIDATION_SCOPES = ("fixed_matrix",)
LIMITATIONS = (
    "OPLS-DA has no fold-internal validation support; only fixed-matrix fits are available.",
    "OPLS-DA fits exactly two analysis groups; multi-class designs must use PLS-DA.",
    "nativeQ2/R2Y come from ropls summaryDF and are not an independent estimate.",
    "R/ropls is required; there is no Python fallback through this entry point.",
)


def run_opls_da(input_dir: str, output_dir: str, metadata_csv: str | None = None,
                *, use_fc_threshold: bool, contrast_id: str = "", validation_scope: str = "fixed_matrix",
                component_selection: str = "fixed",
                preprocessing_config: dict | None = None,
                preprocessing_input_dir: str | None = None,
                allow_python_fallback: bool = False,
                **parameters: Any) -> dict[str, Any]:
    """以 OPLS-DA 身份调用既有 ropls 实现；不提供折内验证或 Python 回退。"""
    os.makedirs(output_dir, exist_ok=True)
    from src.tools.step8_statistical_analysis import _resolve_metadata_csv

    audit: dict[str, Any] = {
        "method": METHOD, "method_identity": METHOD_IDENTITY,
        "backend_identity": BACKEND_IDENTITY,
        "existing_implementation": EXISTING_IMPLEMENTATION,
        "commercial_software": False, "sklearn_used": False,
        "adapter_computes_statistics": False,
        "allow_python_fallback": False,
        "validation_scope": validation_scope,
        "component_selection": component_selection,
        "comparison_groups": parameters.get("comparison_groups"),
        "input_dir": str(input_dir), "output_dir": str(output_dir),
        "contrast_id": contrast_id,
        "limitations": list(LIMITATIONS),
    }
    unknown = sorted(set(parameters) - set(FORWARDED_PARAMETERS))
    if unknown:
        reject(output_dir, audit, f"unknown OPLS-DA parameters: {unknown}")
    if validation_scope not in SUPPORTED_VALIDATION_SCOPES:
        reject(output_dir, audit,
               "OPLS-DA does not implement fold-internal validation "
               f"(validation_scope={validation_scope!r}); use run_pls_da for "
               "validation_scope='fold_preprocessing'")
    if component_selection != "fixed":
        reject(output_dir, audit,
               f"OPLS-DA uses a fixed single predictive component; component_selection={component_selection!r} "
               "requires PLS-DA")
    if preprocessing_config is not None or preprocessing_input_dir is not None:
        reject(output_dir, audit,
               "fold-local preprocessing requires PLS-DA fold validation; OPLS-DA refuses it")
    if allow_python_fallback:
        reject(output_dir, audit,
               "OPLS-DA adapter never accepts the Python approximation as this method identity")
    if not isinstance(use_fc_threshold, bool):
        reject(output_dir, audit,
               "OPLS-DA adapter requires an explicit boolean use_fc_threshold so the FC rule is declared")
    parameters["use_fc_threshold"] = use_fc_threshold
    try:
        metadata_path = _resolve_metadata_csv(input_dir, metadata_csv)
    except FileNotFoundError as exc:
        reject(output_dir, audit, str(exc))
    audit["metadata_csv"] = metadata_path
    audit["parameter_names"] = sorted(parameters)
    write_adapter_audit(output_dir, {**audit, "status": "planned"})

    from src.tools.step8_statistical_analysis import statistical_analysis_simca_impl

    def call():
        return statistical_analysis_simca_impl(
            input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_path,
            model_type="oplsda", validation_scope="fixed_matrix",
            component_selection="fixed", allow_python_fallback=False, **parameters)

    return forward(output_dir, audit, call)


__all__ = ["BACKEND_IDENTITY", "FORWARDED_PARAMETERS", "LIMITATIONS", "METHOD",
           "METHOD_IDENTITY", "SUPPORTED_VALIDATION_SCOPES", "run_opls_da"]
