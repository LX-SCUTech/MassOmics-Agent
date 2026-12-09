"""03 statistics / unsupervised: HCA（层次聚类分析）。

独立可调用：本模块**只**做层次聚类，不调用 ``statistical_analysis_sklearn_impl``、
mixOmics、ropls 或任何 PLS/PLS-DA 监督模型；也不做 PCA 或其它降维。

输入域 / 视图（显式）：

- ``values``：**已处理矩阵**（samples × features），行序与 ``sample_ids`` 一致，
  列序与 ``feature_ids`` 一致；必须全为有限值。
- ``view``：``"linear"`` 或 ``"scaled"``。
  - ``view="linear"``：按 ``scale``（``"uv"`` / ``"none"``）在内部对特征做中心化/UV 标度。
  - ``view="scaled"``：**不再标度**，``scale`` 必须为 ``"none"``，否则 ``ValueError``。
- 本模块不做 log 变换，不做缺失值填补。

方法身份：``scipy.cluster.hierarchy``（``linkage`` + ``fcluster``），切树高度显式给出。
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd
from scipy.cluster import hierarchy as sch
from scipy.spatial.distance import pdist, squareform

#: 允许的输入视图声明。
VIEWS: tuple[str, ...] = ("linear", "scaled")

#: 允许的标度化策略；``scaled`` 视图只接受 ``none``。
SCALE_METHODS: tuple[str, ...] = ("uv", "none")

#: 允许的连接方式（``scipy.cluster.hierarchy.linkage`` 支持的 method）。
LINKAGE_METHODS: tuple[str, ...] = (
    "single", "complete", "average", "weighted", "centroid", "median", "ward",
)

#: 支持的观测主体；默认聚类样本。
OBSERVATIONS: tuple[str, ...] = ("samples", "features")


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
    if matrix.shape[1] == 0:
        raise ValueError("values 至少需要一个特征列")
    if not np.isfinite(matrix).all():
        raise ValueError(
            "输入矩阵含缺失或非有限值；HCA 不填补、不绕过，需先显式处理"
        )
    return matrix


def _center_and_scale(matrix: np.ndarray, scale: str) -> tuple[np.ndarray, dict]:
    sd = matrix.std(axis=0, ddof=1) if matrix.shape[0] > 1 else np.zeros(matrix.shape[1])
    if scale == "uv":
        zero = int((sd <= 0).sum())
        if zero:
            raise ValueError(
                f"UV 标度遇到 {zero} 个零方差特征；不把标准差替换为 1，"
                "请先从模型视图排除常数特征或改用 scale='none'"
            )
        means = matrix.mean(axis=0)
        return (matrix - means) / sd, {
            "scaling": "uv", "center": True,
            "feature_means": [float(v) for v in means],
            "feature_sds": [float(v) for v in sd],
        }
    return matrix, {
        "scaling": "none", "center": False,
        "feature_means": [float(v) for v in matrix.mean(axis=0)],
        "feature_sds": [float(v) for v in sd],
    }


def run_hca(
    values,
    feature_ids: Sequence[str],
    *,
    sample_ids: Sequence[str] | None = None,
    view: str,
    scale: str = "none",
    feature_namespace: str,
    contrast_id: str = "",
    method: str = "ward",
    metric: str = "euclidean",
    observations: str = "samples",
    n_clusters: int | None = None,
    height: float | None = None,
) -> dict:
    """在已处理矩阵上执行层次聚类，返回连接矩阵、树与切分标签。

    Parameters
    ----------
    values : array-like, shape (n_samples, n_features)
        已处理矩阵；本函数不做 log。
    feature_ids, sample_ids : sequence of str
        身份列，与矩阵形状一致。
    view : {"linear", "scaled"}
        输入视图声明（必填）。``scaled`` 时 ``scale`` 必须为 ``"none"``。
    scale : {"uv", "none"}
        ``linear`` 视图下的内部标度；``scaled`` 视图禁止再次标度。
    feature_namespace : str
        特征身份命名空间（必填）。
    contrast_id : str
        可选的多比较标识。
    method : linkage method，默认 ``"ward"``（要求 euclidean 距离）。
    metric : str，默认 ``"euclidean"``。
    observations : {"samples", "features"}
        聚类主体，默认样本。
    n_clusters, height : int | float | None
        二者只能给一个，且至少给一个用于切树；都不给时报错而不是静默选簇数。

    Returns
    -------
    dict
        ``linkage``（DataFrame：child1/child2/distance/count）、``labels``
        （DataFrame：id/cluster/linkage_order）、``condensed_distances``、
        ``meta``（方法身份、视图与标度审计、参数、未调用监督模型标记）。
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
    if method not in LINKAGE_METHODS:
        raise ValueError(f"method 必须是 {LINKAGE_METHODS} 之一，收到 {method!r}")
    if observations not in OBSERVATIONS:
        raise ValueError(f"observations 必须是 {OBSERVATIONS} 之一，收到 {observations!r}")
    if method == "ward" and metric != "euclidean":
        raise ValueError("ward 连接只支持 euclidean 距离；如需其他度量请改 method")
    if (n_clusters is None) == (height is None):
        raise ValueError("n_clusters 与 height 必须且只能给出一个，用于显式切树")
    if n_clusters is not None and int(n_clusters) < 1:
        raise ValueError("n_clusters 必须 >= 1")

    feature_ids = [str(f) for f in feature_ids]
    sample_ids = [str(s) for s in (sample_ids if sample_ids is not None else range(len(values)))]
    matrix = _as_matrix(values, feature_ids, sample_ids)
    processed, scale_audit = _center_and_scale(matrix, scale)

    if observations == "samples":
        if processed.shape[0] < 2:
            raise ValueError("聚类样本至少需要 2 个样本")
        rows = processed
        ids = sample_ids
    else:
        if processed.shape[1] < 2:
            raise ValueError("聚类特征至少需要 2 个特征")
        rows = processed.T
        ids = feature_ids

    condensed = pdist(rows, metric=metric)
    z = sch.linkage(rows, method=method, metric=metric)
    if n_clusters is not None:
        if int(n_clusters) > len(ids):
            raise ValueError(f"n_clusters={n_clusters} 超过观测数 {len(ids)}")
        labels = sch.fcluster(z, t=int(n_clusters), criterion="maxclust")
        cutoff = {"criterion": "maxclust", "n_clusters": int(n_clusters)}
    else:
        labels = sch.fcluster(z, t=float(height), criterion="distance")
        cutoff = {"criterion": "distance", "height": float(height)}

    order = sch.leaves_list(z)
    linkage_df = pd.DataFrame({
        "child1": z[:, 0].astype(int),
        "child2": z[:, 1].astype(int),
        "distance": z[:, 2],
        "count": z[:, 3].astype(int),
    })
    leaves_df = pd.DataFrame({
        "id": [ids[i] for i in order],
        "linkage_order": np.arange(len(order), dtype=int),
    })
    labels_df = pd.DataFrame({"id": ids, "cluster": labels.astype(int)}).merge(
        leaves_df, on="id", how="left"
    ).rename(columns={"id": "sample_id" if observations == "samples" else "feature_id"})
    if observations == "samples":
        labels_df = labels_df[["sample_id", "cluster", "linkage_order"]]
    else:
        labels_df = labels_df[["feature_id", "cluster", "linkage_order"]]

    meta = {
        "method": "hca",
        "method_family": "unsupervised",
        "implementation": "scipy.cluster.hierarchy.linkage + fcluster",
        "observations": observations,
        "linkage_method": method,
        "metric": metric,
        "cutoff": cutoff,
        "n_clusters_formed": int(len(np.unique(labels))),
        "n_samples": int(matrix.shape[0]),
        "n_features": int(matrix.shape[1]),
        "view": view,
        "scale": scale,
        "feature_namespace": str(feature_namespace),
        "contrast_id": str(contrast_id),
        "scaling_audit": scale_audit,
        "log_transform_applied": False,
        "supervised_model_called": False,
        "pls_called": False,
    }
    return {
        "linkage": linkage_df,
        "labels": labels_df,
        "condensed_distances": np.asarray(condensed, dtype=float),
        "distance_matrix_shape": list(squareform(condensed).shape),
        "meta": meta,
    }
