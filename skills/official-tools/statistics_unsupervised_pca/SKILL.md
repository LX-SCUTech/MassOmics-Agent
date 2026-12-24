---
name: statistics_unsupervised_pca
kind: tool_documentation
description: statistics_unsupervised_pca 的 B 参数决策参考——MOA 自有 03 无监督 PCA 编排（本地中心化/UV + scikit-learn PCA + 本地落盘契约）的 view/scale 契约、n_components 静默截断与 固定完整 SVD；来源为 scikit-learn 官方文档/源码、方法论文题录与 MOA 本地实现契约。
tools:
  - statistics_unsupervised_pca
---

# statistics_unsupervised_pca — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 `statistics_unsupervised_pca` → 包装 `src/mcp_server/registrations/statistics.py`
  → 唯一实现 `src/tools/statistics/unsupervised/pca.py::run_pca`，其内部调
  同文件 `_fit_pca` → `sklearn.decomposition.PCA(n_components=count, svd_solver="full", random_state=seed).fit_transform(X.T)`。**[本地]**
- 后端：**上游组件 scikit-learn 1.9.1**（本机实测，numpy 2.4.6 / pandas 3.1.2 / SciPy 1.17.1）做 SVD；
  矩阵门、中心化/UV、截断、结果表与 meta、落盘与拒覆盖全是 **MOA 自有编排**。`requires_external_runtime=false`。**[本地]**
- **只做 PCA**：不调监督模型/PLS-DA/mixOmics/ropls（`meta.supervised_model_called=false`、`pls_called=false`），
  也不做 HCA/聚类；不做 log、不做归一化、不做 KNN 填补、不做特征筛选。**[本地]**
- 可达分支：`view`（`linear`/`scaled`）× `scale`（`uv`/`none`），其中 `scaled` 只允许 `none`；无其它选择器。
  `svd_solver` 固定为 `full`。其余求解参数沿用 sklearn 默认值。**[本地]**

## 2. 参数

MCP 共 **12 参数**，**5 必填** = `table` / `feature_ids` / `sample_ids` / `view` / `feature_namespace`（与 catalog `required_parameters` 一致）。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `table` | 必填 | — | **已处理矩阵**（行=样本、列=特征），`list[dict]` 或 `{"columns","rows"}`。**列名必须与 `feature_ids` 同序同名**，否则 `ValueError`（不重排、不读文件） |
| `feature_ids` | 必填 | — | 长度=列数；作 `loadings` 的 index（`feature_id`）与 `meta.feature_ids` |
| `view` | 必填 | — | `linear` 或 `scaled`。执行器核对来源，能唯一确认时沿用，否则由 B 明确选择。 |
| `feature_namespace` | 必填 | — | 空白即 `ValueError`；**只写 meta，不参与计算** |
| `sample_ids` | 必填 | — | 由执行器绑定真实样本名，顺序与矩阵一致，非空且唯一。 |
| `n_components` | **5** | `None`（全保留） | 本地 `max(1, min(k, n_samples, n_features))` **静默截断**；`meta.n_components` 记的是**截断后**的 k |
| `scale` | `'none'` | — | 枚举 `uv`/`none`；**只在 `view="linear"` 时生效**。`view="scaled"` 时必须 `'none'`（否则 `ValueError`） |
| `contrast_id` | `''` | — | **只写 meta，不参与计算** |
| `random_state` | **123** | `None` | 保留参数并写入审计，完整 SVD 不依赖随机种子 |
| `output_dir` | `None` | — | 给 `scores_csv`/`loadings_csv` 时必填，且须是**已存在**的运行目录（`FileNotFoundError`） |
| `scores_csv` | `None` | — | 写 `scores.reset_index()`（表头 `sample_id,PC1,…,PCk`），**拒覆盖**，回 `csv_path`+`sha256`；给定时 JSON 中 `scores=null` |
| `loadings_csv` | `None` | — | 同 `scores_csv`；表头 `feature_id,PC1,…,PCk`。**特征数 >1000 时几乎必需**（见 §3.4） |

## 3. 关键约束与易错点

1. **[本地] 固定完整 SVD**。独立入口使用 `svd_solver="full"`。矩阵形状不会触发求解器切换。`meta.svd_solver` 和 `meta.implementation` 记录这项选择。
2. **[本地] 复现条件**。相同输入和运行环境下，切换 `random_state` 不改变得分和载荷。完整分解在大矩阵上可能需要更多时间和内存。
3. **[本地] UV 标度检查计算出的样本标准差**。逐列计算 `sd = matrix.std(axis=0, ddof=1)`。若任一列 `sd <= 0`，`scale="uv"` 报错，不会把标准差替换成 1。
   极小的列内差异可能因浮点下溢使整列标准差算成零。`scale="none"` 只做中心化，仍会记录计算值。仅凭 `feature_sds=0` 无法区分真正常数列与下溢，需核对原始数值。
4. **[本地] 行内上限硬门**：`scores_csv`/`loadings_csv` 缺省时用 `jsonable` 行内返回，任一 DataFrame
   **行数 > `_result.INLINE_TABLE_LIMIT=1000`** 即 `ValueError("…contains N rows (> 1000); export it to the run
   directory and return the path instead")`。⇒ **特征数 >1000 就必须给 `loadings_csv`+`output_dir`**，
   样本数 >1000 同理；catalog 未提这条限制。`scores_csv`/`loadings_csv` 任一给定时 `output_dir` 必填。**[本地]**
5. **[本地] `explained_variance_ratio` 的分母是「全量主成分」总方差**（`_fit_full` 的
   `ratio = explained_variance_/total_var`，`total_var` 含**全部**成分）⇒ **k 截断时 `cumulative_ratio` < 1 是正常，不是错误**
   （本轮实测 n=4,p=3：k=1/2/3 的 `cumulative_ratio` 末值=0.7561 / 0.9998 / 1.0）。`explained_variance_` 用
   **`n_samples-1` 自由度**（官方原文），小样本下该值本身噪声大；全零/秩亏输入会出现 0 甚至 `nan`（见 §4）。**[本地]+[官方]**
6. **[本地] 失败即报错，不降级**：非有限值 `ValueError`（不填补、不绕过——缺失值先在 02 处理）；样本 <2
   `ValueError`；列数 0 `ValueError`；列表长度与形状不符 `ValueError`；`view`/`scale`/`n_components<1` 校验先于计算。
7. **[本地] 落盘与作图依赖**：`resolve_run_dir` 要求 `output_dir` **已存在**（不创建、不复用运行目录）；
   `write_frame` 撞名 `FileExistsError`。正式执行器按工具目录登记 `scores.csv`。C 从本次交接中选用有唯一模型记录的得分表。只有 PC1 时可画一维得分图，明确要求二维时还需 PC2。
8. **[本地] `ddof` 跨模块不统一（易踩坑）**：本入口 `linear+uv` 用 `ddof=1`；02 的 `model_view`
   （`(log2(linear)-mean)/std`）用 `ddof=0`（`_pipeline.py:139`）⇒ **「02 的 model 表 + `view="scaled"`」与
   「linear 表 + `view="linear", scale="uv"`」数值不等价**（列尺度差 √(n/(n-1))），勿按「都叫 UV」互相替代。
   02 侧预处理契约见 `pre_statistics_general_pipeline`（共享主责）。
9. **[本地] 本入口不直接吃 `statistics_input` 视图**：`module_handoff` 只把 `linear→preprocessing_linear`、
   `scaled→preprocessing_model` 两个 kind 映射到本入口，`feature_table_pre_imputation.csv` 无对应 kind。
10. **[本地] 输出结构**：`scores`（index=`sample_id`，列 `PC1..PCk`）、`loadings`（index=`feature_id`，行=特征、列=PC）、
    `explained_variance` 四列（`component/explained_variance/explained_variance_ratio/cumulative_ratio`）、
    `meta`（含 `method/method_family/implementation/svd_solver/n_samples/n_features/n_components/view/scale/random_state/
    feature_namespace/contrast_id/feature_ids/sample_ids/scaling_audit/log_transform_applied/
    supervised_model_called=false/pls_called=false`）。**没有** VIP/分组/p 值列。**[本地]**

## 4. 未核实

- **[未核实]** 未测量生产规模矩阵上完整 SVD 的耗时和峰值内存。
- **[未核实] 全零/完全退化矩阵上 `explained_variance_ratio` 是否返回 `nan`**：本轮只在秩亏例看到 0 比例，未构造全零输入。
- **[未核实] 真实数据上 `ddof=1` vs `ddof=0` 的数值影响幅度**：只在小规模上确认两条路径不等价，未量化真实差异。
- **[未核实] scikit-learn 1.5 引入 `covariance_eigh` 的发布说明原文**：证据为 1.4.2 与 1.9.1 两个官方页的差异 + 源码分派，
  未取回 changelog 条目。
- **[未核实] 官方页 References 中转引的原始文献**（Halko et al. 2011、Martinsson/Rokhlin/Tygert 2011、
  Tipping & Bishop 1999）：本轮未取回原文，故不引用正文细节。
- **[未核实] 仓内既有测试是否全部通过**：按授权边界本轮未运行 `tests/`，只读代码（PCA 段断言与本地契约一致）。
- **[未核实] 大样本下 `n_components=5` 之外的设定对科学结论的影响**：本文只给程序默认，不作推荐。

## 5. 主要来源

- [官方] `sklearn.decomposition.PCA`（scikit-learn **1.9.1**，访问 2026-12-18）：`svd_solver='auto'` 分派原文、
  `random_state`「Used when the 'arpack' or 'randomized' solvers are used」、`explained_variance_`「uses
  **n_samples - 1** degrees of freedom」、`explained_variance_ratio_`「If n_components is not set then all
  components are stored and the sum of the ratios is equal to 1.0」、开头段「centered but not scaled」、
  「Changed in version 1.5: Added the 'covariance_eigh' solver」 —— <https://scikit-learn.org/1.9/modules/generated/sklearn.decomposition.PCA.html>
- [官方] scikit-learn 用户指南 §2.5（Decomposing signals in components）—— <https://scikit-learn.org/1.9/modules/decomposition.html>
- [官方] `sklearn.preprocessing.StandardScaler` 与 §8.3 预处理页（`_handle_zeros_in_scale` 把零方差列 `scale_` 置 1）
  —— <https://scikit-learn.org/1.9/modules/generated/sklearn.preprocessing.StandardScaler.html> · <https://scikit-learn.org/1.9/modules/preprocessing.html>
- [官方] `sklearn.decomposition.PCA` **1.4.2 旧版页**（`'auto'` 只有 2 条规则、无 `covariance_eigh`，用于版本差异对照）
  —— <https://scikit-learn.org/1.4/modules/generated/sklearn.decomposition.PCA.html>
- [官方] 本机 scikit-learn **1.9.1** 发行源码（`sklearn/decomposition/_pca.py::_fit` 的 `auto` 分派、`_fit_full`、
  `_fit_truncated`；`utils/extmath.py::svd_flip`）与 `sklearn.__version__` 实测。
- [论文] Pedregosa F, et al. 2011, *JMLR* **12**:2825–2830（scikit-learn 软件论文）—— 表 1 Madelon 数据（4400 instances /
  500 attributes）中 `PCA (9 components)` 一行与 0.18 s 计时；**该数值是基准测试设置，不是本入口默认**；
   §5 提到基于随机投影的截断 PCA —— <https://www.jmlr.org/papers/volume12/pedregosa11a/pedregosa11a.pdf>
- [论文] Jolliffe IT, Cadima J. 2016, *Phil. Trans. R. Soc. A* 374(2065):20150202, **DOI 10.1098/rsta.2015.0202** ——
  PC loadings vs PC scores 术语、符号任意性（「the signs of all loadings (and scores) are arbitrary」）、
  correlation matrix PCA、n<p、离群点可「disproportionate effect」、「PCA 的用法是 descriptive, rather than
  inferential」 —— <https://pmc.ncbi.nlm.nih.gov/articles/PMC4792409/>
- [本地] `src/tools/statistics/unsupervised/pca.py`、`src/mcp_server/registrations/statistics.py:166-222`、
  `src/tools/statistics/unsupervised/pca.py::_fit_pca`、`src/mcp_server/registrations/_result.py:22,59-62,144-165`、
  `src/module_handoff.py:295-365`、`src/executor.py:532-536`、`agent_c/evidence_figures.py::render_score`、`src/tool_catalog.json`（本入口条目）。
  完整题录、逐行定位与探针记录见同目录 `evidence.md`。
