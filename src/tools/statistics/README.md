# 03 statistics：按任务选择的统计方法

本目录按方法类别拆分，每个子包提供独立可调用的正式方法函数。统计计算分别归属单变量、差异筛选、无监督、监督与可视化模块，不再通过根目录综合入口分派。

`parameter_options.py` 统一定义差异筛选的 FC 选项和 HCA 的连接方式。工具注册和实际校验共用这些选项，查询工具清单时无需加载计算库。

单变量和无监督入口接收已处理的样本 × 特征矩阵，由 `_matrix.py` 校验。监督和差异入口读取特征表或定量矩阵及样本元数据，按输入视图和变换历史核验尺度。纵向方法接收一行一条观察记录的长表，受试者与因素列按设计声明。

两组检验和 BH 校正复用 `univariate/_two_group_core.py`。监督模型与差异筛选共用 `differential/_stats.py` 的检验、效应量和阈值计算。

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

`validation/_fold_validation.py` 保存折内验证实现。
`supervised/_ropls.py` 提供 PLS-DA 后端和共享辅助函数，`supervised/opls_da.py` 提供 OPLS-DA 后端。
PLS-DA 可通过 `validation_scope="fold_preprocessing"` 使用折内验证；OPLS-DA 不支持该范围。
两因素 ANOVA、
混合效应模型由 `longitudinal/` 提供。配对/重复测量设计需显式声明 subject；不平衡的重复
测量或需要协变量调整时使用混合效应方法。两因素 ANOVA 的重复测量模式只接受两个均为组内因素
且每个 subject×factor 组合恰有一条记录的平衡数据。

## 兼容与限制

- R 后端方法（PLS-DA/OPLS-DA）需要 Rscript 与 ropls；缺失时直接报错，不降级为 Python。
  单元测试使用替身验证身份与拒绝路径，**不能**证明 R 数值结果已经验证。
- 各子包具体的签名、输出文件与未验证项见其自身 `README.md`。
