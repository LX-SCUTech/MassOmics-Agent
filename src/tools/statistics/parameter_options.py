"""统计注册和工具校验共用的可选值，读取时无需导入计算库。"""

FC_DEFINITIONS = ("log2_mean_ratio", "difference_of_transformed_means", "not_applicable")

# scipy.cluster.hierarchy.linkage 支持的 method。
LINKAGE_METHODS: tuple[str, ...] = (
    "single", "complete", "average", "weighted", "centroid", "median", "ward",
)
