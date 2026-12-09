# 03 statistics：按任务选择的统计方法

本目录按方法类别拆分，每个子包提供独立可调用的正式方法函数。子包之间不互相调用，
旧综合方法的权威实现保存在 `legacy_workflows.py`，旧根目录导入保持为同一模块对象的兼容别名。

输入约定：调用方传入**已处理矩阵**（samples × features）并显式声明
`feature_namespace`、`contrast_id` 与数据视图；本目录不做隐式 log/标度/填补，
通常在 02 六步输出（`pre_statistics` 的 linear / model / pre_imputation 视图）之后使用。
例外是 `longitudinal/`：它接收一行一条观察记录的长表，subject 与因素列都需显式提供；
具体边界见该子包说明。

## 子包（当前实际存在）

| 子包 | 方法 | 文件 |
|---|---|---|
| `univariate/` | 两组：Welch t、Mann–Whitney U；多组：单因素 ANOVA、Kruskal–Wallis | `two_group.py`、`multi_group.py` |
| `unsupervised/` | PCA（sklearn）、HCA（scipy） | `pca.py`、`hca.py` |
| `supervised/` | PLS-DA、OPLS-DA（R/ropls 后端，薄身份适配，无 Python 回退） | `pls_da.py`、`opls_da.py`、`_adapter.py` |
| `validation/` | 折内预处理、交叉验证、置换与 subject 交换条件 | `plsda_fold.py`、`permutation_design.py`、`_fold_validation.py` |
| `differential/` | FDR + FC 规则筛选、统计＋VIP 组合规则 | `feature_selection.py` |
| `visualization/` | 火山图、热图渲染（只渲染，不改数值） | `plots.py` |
| `longitudinal/` | 两因素 ANOVA、受试者随机截距混合效应模型 | `two_factor_anova.py`、`mixed_effects.py` |

`validation/_fold_validation.py` 保存原 `plsda_validation.py` 的唯一实现；
`supervised/_ropls.py` 保存原 `ropls_plsda.py` 的 R/ropls 实现。旧路径继续可读。
PLS-DA 可通过 `validation_scope="fold_preprocessing"` 使用折内验证；OPLS-DA 不支持该范围。
两因素 ANOVA、
混合效应模型由 `longitudinal/` 提供。配对/重复测量设计需显式声明 subject；不平衡的重复
测量或需要协变量调整时使用混合效应方法。两因素 ANOVA 的重复测量模式只接受两个均为组内因素
且每个 subject×factor 组合恰有一条记录的平衡数据。

## 兼容与限制

- 既有 RF/GBDT、metaX、MetaboAnalyst 等综合能力保存在 `legacy_workflows.py`，
  原根目录路径作为兼容别名；不因此新增或冒称其他算法。
- R 后端方法（PLS-DA/OPLS-DA）需要 Rscript 与 ropls；缺失时直接报错，不降级为 Python。
  单元测试使用替身验证身份与拒绝路径，**不能**证明 R 数值结果已经验证。
- 各子包具体的签名、输出文件与未验证项见其自身 `README.md`。
