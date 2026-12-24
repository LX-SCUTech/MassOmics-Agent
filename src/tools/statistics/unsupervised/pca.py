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

方法身份：sklearn ``PCA``（``svd_solver="full"``），由本模块 ``_fit_pca`` 实现，
只在特征×样本矩阵上传入中心化/标度后的样本×特征矩阵。
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd
from sklearn.decomposition import PCA

from src.tools.statistics._matrix import checked_matrix

#: 允许的输入视图声明。
VIEWS: tuple[str, ...] = ("linear", "scaled")

#: 允许的标度化策略；``scaled`` 视图只接受 ``none``。
SCALE_METHODS: tuple[str, ...] = ("uv", "none")


def _check_components(count: int) -> None:
    if isinstance(count, (bool, np.bool_)) or not isinstance(count, (int, np.integer)) or count < 1:
        raise ValueError("n_components 必须是正整数")


def _fit_pca(X, ncomp=5, seed=123):
    """Preserve the historical PCA component truncation contract."""
    _check_components(ncomp)
    matrix = np.asarray(X, dtype=float)
    if matrix.ndim != 2:
        raise ValueError("PCA input must be features × samples")
    transposed = matrix.T
    count = min(int(ncomp), *transposed.shape)
    model = PCA(n_components=count, svd_solver="full", random_state=seed)
    return model, model.fit_transform(transposed)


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
        请求值必须是正整数，实际为 ``min(n_components, n_samples, n_features)``。
    view : {"linear", "scaled"}
        输入视图声明（必填，无默认，防止误缩放）。
    scale : {"uv", "none"}
        ``view="linear"`` 时用于本方法内部标度；``view="scaled"`` 时必须为 ``"none"``。
    feature_namespace : str
        特征身份命名空间（必填）。
    contrast_id : str
        可选的多比较标识；无比较的探索性 PCA 留空。
    random_state : int
        保留并记录该参数。完整 SVD 不使用随机种子。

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
    _check_components(n_components)

    matrix, feature_ids, sample_ids = checked_matrix(values, feature_ids, sample_ids, require_samples=True)

    if matrix.shape[0] < 2:
        raise ValueError("PCA 至少需要 2 个样本")
    processed, scale_audit = _center_and_scale(matrix, scale)
    if not np.isfinite(processed).all():
        raise ValueError("PCA 预处理产生非有限值，无法估计解释方差")
    if np.all(matrix == matrix[0]):
        raise ValueError(
            "输入矩阵所有样本在全部特征上都没有变化，PCA 无法估计解释方差比例；"
            "请提供有变化的特征或改用其他步骤"
        )

    pca, scores = _fit_pca(processed.T, ncomp=n_components, seed=random_state)

    k = scores.shape[1]
    comp_names = [f"PC{i + 1}" for i in range(k)]
    scores_df = pd.DataFrame(scores, index=pd.Index(sample_ids, name="sample_id"),
                             columns=comp_names)
    loadings_df = pd.DataFrame(pca.components_.T, index=pd.Index(feature_ids, name="feature_id"),
                               columns=comp_names)
    ev = pca.explained_variance_
    ratio = pca.explained_variance_ratio_
    if not np.isfinite(ratio).all() or not np.isfinite(ev).all():
        raise ValueError("PCA 无法估计有限的解释方差及比例，请核对输入矩阵及尺度")
    variance_df = pd.DataFrame({
        "component": comp_names,
        "explained_variance": ev,
        "explained_variance_ratio": ratio,
        "cumulative_ratio": np.cumsum(ratio),
    })
    meta = {
        "method": "pca",
        "method_family": "unsupervised",
        "implementation": "sklearn.decomposition.PCA(svd_solver='full') via statistics.unsupervised.pca._fit_pca",
        "svd_solver": pca.svd_solver,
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
