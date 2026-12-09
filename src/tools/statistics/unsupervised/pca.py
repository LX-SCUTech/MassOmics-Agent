"""03 statistics / unsupervised: PCA（主成分分析）。

独立可调用：本模块**只**做 PCA，不调用 ``statistical_analysis_sklearn_impl``、
mixOmics、ropls 或任何 PLS/PLS-DA 监督模型；也不做聚类或 HCA。

输入域 / 视图（显式）：

- ``values``：**已处理矩阵**（samples × features），行序与 ``sample_ids`` 一致，
  列序与 ``feature_ids`` 一致；必须全为有限值。
- ``view``：输入的数值视图声明，只能是 ``"linear"``（线性强度，如 total-area 归一化后）
  或 ``"scaled"``（已标度化，例如已 log2 且已 UV/Auto 标度）。
  - ``view="linear"`` 时按 ``scale``（``"uv"`` 或 ``"none"``）与本方法内部对特征做
    中心化/UV 标度；这是唯一会改变数值的路径，且会写入元数据。
  - ``view="scaled"`` 时**不再标度**：``scale`` 必须为 ``"none"``，否则 ``ValueError``。
    这正是“scaled 视图不再缩放”的硬约束。
- 本模块不做 log 变换，不做缺失值填补。

方法身份：sklearn ``PCA``（``svd_solver="full"``，确定性），与 step8 ``_fit_pca`` 同一实现，
只在特征×样本矩阵上传入中心化/标度后的样本×特征矩阵。
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

#: 允许的输入视图声明。
VIEWS: tuple[str, ...] = ("linear", "scaled")

#: 允许的标度化策略；``scaled`` 视图只接受 ``none``。
SCALE_METHODS: tuple[str, ...] = ("uv", "none")


def _as_matrix(values, feature_ids: Sequence[str], sample_ids: Sequence[str]) -> np.ndarray:
    matrix = np.asarray(values, dtype=float)
    if matrix.ndim != 2:
        raise ValueError("values 必须是二维矩阵（samples × features）")
    if list(sample_ids) and matrix.shape[0] != len(sample_ids):
        raise ValueError(
            f"values 行数 {matrix.shape[0]} 与 sample_ids 长度 {len(sample_ids)} 不一致"
        )
    if list(feature_ids) and matrix.shape[1] != len(feature_ids):
        raise ValueError(
            f"values 列数 {matrix.shape[1]} 与 feature_ids 长度 {len(feature_ids)} 不一致"
        )
    if matrix.shape[0] < 2:
        raise ValueError("PCA 至少需要 2 个样本")
    if matrix.shape[1] == 0:
        raise ValueError("values 至少需要一个特征列")
    if not np.isfinite(matrix).all():
        raise ValueError(
            "输入矩阵含缺失或非有限值；PCA 不填补、不绕过，需先显式处理"
        )
    return matrix


def _center_and_scale(matrix: np.ndarray, scale: str) -> tuple[np.ndarray, dict]:
    """返回 (处理后的矩阵, 审计)。``uv`` 遇零方差特征直接报错，不伪造标准差。"""
    sd = matrix.std(axis=0, ddof=1)
    if scale == "uv":
        zero = int((sd <= 0).sum())
        if zero:
            raise ValueError(
                f"UV 标度遇到 {zero} 个零方差特征；不把标准差替换为 1 制造伪 z-score，"
                "请先从模型视图排除常数特征或改用 scale='none'"
            )
        means = matrix.mean(axis=0)
        audit = {
            "scaling": "uv",
            "center": True,
            "feature_means": [float(v) for v in means],
            "feature_sds": [float(v) for v in sd],
            "constant_features_excluded": 0,
        }
        return (matrix - means) / sd, audit
    audit = {
        "scaling": "none",
        "center": True,
        "feature_means": [float(v) for v in matrix.mean(axis=0)],
        "feature_sds": [float(v) for v in sd],
        "constant_features_excluded": 0,
    }
    return matrix - matrix.mean(axis=0), audit


def run_pca(
    values,
    feature_ids: Sequence[str],
    *,
    sample_ids: Sequence[str] | None = None,
    n_components: int = 5,
    view: str,
    scale: str = "none",
    feature_namespace: str,
    contrast_id: str = "",
    random_state: int = 123,
) -> dict:
    """在已处理矩阵上执行 PCA，返回得分、载荷、解释方差与审计元数据。

    Parameters
    ----------
    values : array-like, shape (n_samples, n_features)
        已处理矩阵；本函数不做 log。
    feature_ids, sample_ids : sequence of str
        身份列，必须与矩阵形状一致。
    n_components : int
        请求的分量数；实际为 ``max(1, min(n_components, n_samples, n_features))``。
    view : {"linear", "scaled"}
        输入视图声明（必填，无默认，防止误缩放）。
    scale : {"uv", "none"}
        ``view="linear"`` 时用于本方法内部标度；``view="scaled"`` 时必须为 ``"none"``。
    feature_namespace : str
        特征身份命名空间（必填）。
    contrast_id : str
        可选的多比较标识；无比较的探索性 PCA 留空。
    random_state : int
        传给 sklearn PCA 的确定性种子（``svd_solver="full"`` 下无随机性，仍记录）。

    Returns
    -------
    dict
        ``scores``（DataFrame，index=sample_id，列 PC1..PCk）、``loadings``
        （DataFrame，index=feature_id）、``explained_variance`` / ``explained_variance_ratio``
        （DataFrame）、``meta``（方法身份、视图、标度审计、未调用监督模型标记）。
    """
    if view not in VIEWS:
        raise ValueError(f"view 必须是 {VIEWS} 之一，收到 {view!r}")
    if scale not in SCALE_METHODS:
        raise ValueError(f"scale 必须是 {SCALE_METHODS} 之一，收到 {scale!r}")
    if view == "scaled" and scale != "none":
        raise ValueError(
            "view='scaled' 表示输入已经是标度化视图，不得再次标度；请传 scale='none'"
        )
    if not str(feature_namespace).strip():
        raise ValueError("feature_namespace 必填")
    if int(n_components) < 1:
        raise ValueError("n_components 必须 >= 1")

    feature_ids = [str(f) for f in feature_ids]
    sample_ids = [str(s) for s in (sample_ids if sample_ids is not None else range(len(values)))]
    matrix = _as_matrix(values, feature_ids, sample_ids)

    processed, scale_audit = _center_and_scale(matrix, scale)

    # 单一 PCA 实现：复用 step8._fit_pca（sklearn PCA, svd_solver 默认 full）。
    from src.tools.step8_statistical_analysis import _fit_pca

    pca, scores = _fit_pca(processed.T, ncomp=n_components, seed=random_state)

    k = scores.shape[1]
    comp_names = [f"PC{i + 1}" for i in range(k)]
    scores_df = pd.DataFrame(scores, index=pd.Index(sample_ids, name="sample_id"),
                             columns=comp_names)
    loadings_df = pd.DataFrame(pca.components_.T, index=pd.Index(feature_ids, name="feature_id"),
                               columns=comp_names)
    ev = pca.explained_variance_
    ratio = pca.explained_variance_ratio_
    variance_df = pd.DataFrame({
        "component": comp_names,
        "explained_variance": ev,
        "explained_variance_ratio": ratio,
        "cumulative_ratio": np.cumsum(ratio),
    })
    meta = {
        "method": "pca",
        "method_family": "unsupervised",
        "implementation": "sklearn.decomposition.PCA(svd_solver='full') via step8._fit_pca",
        "n_samples": int(matrix.shape[0]),
        "n_features": int(matrix.shape[1]),
        "n_components": int(k),
        "view": view,
        "scale": scale,
        "random_state": int(random_state),
        "feature_namespace": str(feature_namespace),
        "contrast_id": str(contrast_id),
        "feature_ids": feature_ids,
        "sample_ids": sample_ids,
        "scaling_audit": scale_audit,
        "log_transform_applied": False,
        "supervised_model_called": False,
        "pls_called": False,
    }
    return {
        "scores": scores_df,
        "loadings": loadings_df,
        "explained_variance": variance_df,
        "meta": meta,
    }
