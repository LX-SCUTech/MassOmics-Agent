# statistics / unsupervised（无监督降维与聚类）

本目录提供 03 模块的**无监督**独立方法。每个文件是一个正式方法文件，
彼此不互相调用，不经过综合统计入口（`statistical_analysis_*_impl`），
**不触发 PLS/PLS-DA 或任何监督模型**，也**不做 HCA↔PCA 的捆绑执行**。

| 文件 | 方法 | 实现 |
|---|---|---|
| `pca.py` | 主成分分析（PCA） | sklearn `PCA`（`svd_solver="full"`），复用 step8 `_fit_pca` |
| `hca.py` | 层次聚类（HCA） | `scipy.cluster.hierarchy.linkage + fcluster` |

## 调用签名

```python
from src.tools.statistics.unsupervised.pca import run_pca
from src.tools.statistics.unsupervised.hca import run_hca

pca_out = run_pca(
    values,                      # ndarray, (n_samples, n_features)，已处理矩阵
    feature_ids,
    sample_ids=sample_ids,
    n_components=5,
    view="scaled",               # 必填： "linear" 或 "scaled"
    scale="none",                # scaled 视图必须 none（不得重复标度）
    feature_namespace="mzmine:batch01",
    contrast_id="",              # 探索性 PCA 可留空
)
# -> {"scores": df, "loadings": df, "explained_variance": df, "meta": dict}

hca_out = run_hca(
    values, feature_ids, sample_ids=sample_ids,
    view="scaled", scale="none",
    feature_namespace="mzmine:batch01",
    method="ward", metric="euclidean",
    observations="samples",      # 或 "features"
    n_clusters=3,                # 与 height 二选一，必须显式给出
)
# -> {"linkage": df, "labels": df, "condensed_distances": ndarray,
#     "distance_matrix_shape": [...], "meta": dict}
```

## 视图与标度（显式数据域）

- `view` 是**必填**参数，没有默认值：调用方必须声明传入矩阵是 `"linear"` 还是 `"scaled"`。
- `view="linear"`：内部按 `scale`（`"uv"` / `"none"`）对特征做中心化/UV 标度；
  UV 遇零方差特征直接 `ValueError`，不把标准差替换成 1 制造伪 z-score。
- `view="scaled"`：输入已经是 log2/UV 之后的模型视图，**不再缩放**；
  `scale` 必须为 `"none"`，传 `"uv"` 会 `ValueError`。
- 不做 log 变换，不做缺失值填补；输入必须全有限。

## 输出与元数据

- PCA：`scores`（index=sample_id）、`loadings`（index=feature_id）、
  `explained_variance`（含累计比）；`meta.supervised_model_called=False`、`pls_called=False`。
- HCA：`linkage`（child1/child2/distance/count）、`labels`（id/cluster/linkage_order）、
  压缩距离向量；切树必须显式给 `n_clusters` 或 `height`（都不给时报错，不静默选簇数）。
- `meta` 记录方法身份、实现、视图、标度审计（特征均值/标准差）、参数和
  `feature_namespace` / `contrast_id`。

## 测试

`tests/test_b_statistics_basic.py`：PCA 数值与 numpy SVD 参考比对、单 PCA 不调用监督模型
（负向断言）、scaled 视图不重复标度、常数特征/无效设计与有限值负向用例。
