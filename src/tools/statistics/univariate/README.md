# statistics / univariate（单因素单变量检验）

本目录提供 03 模块的**单（单变量/单因素）**独立方法。每个文件是一个正式方法文件，
彼此不互相调用，也不经由综合统计入口（`statistical_analysis_*_impl`）装配；
**不触发 PLS/PLS-DA 或任何监督模型**。

| 文件 | 方法 | 设计 | 依赖 |
|---|---|---|---|
| `two_group.py` | Welch t（`welch_t`）、Mann–Whitney U（`mannwhitney_u`） | **恰好 2 组**独立样本 | scipy.stats |
| `multi_group.py` | 单因素 ANOVA（`one_way_anova`）、Kruskal–Wallis（`kruskal_wallis`） | **>=3 组**独立样本 | scipy.stats |

## 调用签名

```python
from src.tools.statistics.univariate.two_group import run_two_group_test
from src.tools.statistics.univariate.multi_group import run_multi_group_test

table, meta = run_two_group_test(
    values,                         # ndarray, (n_samples, n_features)，已处理矩阵
    feature_ids,                    # 与 values 列一一对应
    rows=group_labels,              # 长度 == n_samples 的组标记
    sample_ids=sample_ids,          # 可选，仅形状校验/审计
    test_method="welch_t",          # 或 "mannwhitney_u"
    group1="Control", group2="Treat",   # 对比方向；缺省按字典序
    feature_namespace="mzmine:batch01",  # 必填
    contrast_id="CTRL_vs_TREAT",         # 必填
    fdr_method="fdr_bh",
    linear_view=False,              # 仅当调用方声明输入是线性视图时可证明比值
)  # -> (pd.DataFrame, dict)

table, meta = run_multi_group_test(
    values, feature_ids,
    rows=group_labels,
    test_method="one_way_anova",     # 或 "kruskal_wallis"
    feature_namespace="mzmine:batch01",
    contrast_id="time_0_6_12",
)
```

## 输入域（必须显式遵守）

- `values` 是**已处理矩阵**：上游 PC 步骤已完成所需 log / 标度化 / 填补。
  本模块**不做**任何 log、标度、中心化或填补；只校验形状与有限性。
- 两组文件只接收正好 2 组；多组文件只接收 >=3 组。组数不符会 `ValueError`，
  **不会**静默改成别的检验（例如把两组设计塞进 ANOVA，或把多组拆成独立 t 检验）。

## 对比方向与效应量

- 方向：`group1` 视为对照、`group2` 为处理；`group1_mean_minus_group2_mean = mean(group2) - mean(group1)`。
  未指定时按字典序确定，保证可复现。
- 比值 FC（`log2(mean2/mean1)`）只在调用方以 `linear_view=True` **显式声明**输入来自线性视图时
  才标为可证明（`fc_status="declared_provable"`）；否则 `fc_status="not_proven"`。
  本目录不输出 FC 数值列，FC 规则由 `differential/` 模块负责。
- 多组方法为总体检验（omnibus），`fc_definition` 恒为 `not_applicable`，只给各组均值与样本量。

## FDR

- 全背景：`fdr_scope="all tested features"`，`padj` 对**传入矩阵的全部特征**做 BH 校正。
- 复用 step8 `_bh_fdr` 的**唯一** BH-FDR 实现（与 R `p.adjust(method="fdr")` 一致），
  本模块不复制 BH 算法；scipy 只用于检验统计量本身。

## 返回元数据

`meta` 含：`method`、`method_family`、`n_samples`、`n_features`、`n1/n2` 或
`n_groups/group_counts`、`group1/group2`、`contrast_definition`、`effect_sizes`、
`fdr_method`、`fdr_scope`、`feature_namespace`、`contrast_id`、
`transform_applied="none (input is already-processed matrix)"`、`supervised_model_called=False`、
`pls_called=False`。

## 测试

`tests/test_b_statistics_basic.py`（scipy 原生数值参考、组数负向用例、无重复变换、BH 对照）。
