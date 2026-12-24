---
name: statistics_unsupervised_hca
kind: tool_documentation
description: statistics_unsupervised_hca 的 B 参数决策参考——MOA 03 无监督 HCA（scipy linkage + fcluster，method 默认 ward、n_clusters 与 height 互斥、大距离表自动导出）的本地契约与上游默认差异；来源为 SciPy 官方文档/源码、方法论文题录与 MOA 本地实现契约。
tools:
  - statistics_unsupervised_hca
---

# statistics_unsupervised_hca — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 `statistics_unsupervised_hca` → 包装 `src/mcp_server/registrations/statistics.py:225-289`
  （`statistics_unsupervised_hca_tool`）→ 唯一实现 `src/tools/statistics/unsupervised/hca.py::run_hca`（`:82-220`）；
  无第二份算法、无外部程序。**[本地]**
- 后端：**上游官方软件 SciPy 1.17.1** 的 `pdist`/`squareform`/`linkage`/`fcluster`/`leaves_list`
  （本机实测版本 1.17.1，numpy 2.4.6 / pandas 3.1.2）**[官方]** + **MOA 自有编排**：矩阵与列序校验、`view`/`scale`
  门控、UV 零方差报错、`observations` 转置、且「`n_clusters` ⊕ `height` 恰好一个」的切树规则、`labels` 的
  ID 列与 `linkage_order`、`meta` 审计字段、落盘与拒覆盖、行内上限判定 **[本地]**。
  `requires_external_runtime=false` 的真实含义：不调 R/ropls、不读文件、无外部数据资源。**[本地]**
- 只在 `scipy.cluster.hierarchy` 的 `linkage`+`fcluster`+`leaves_list` 内：**不调** `cophenet`/`inconsistent`
  等聚类质量指标，不画图，不做 PCA 捆绑、不做监督模型（`meta.supervised_model_called=false`、`pls_called=false`）。**[本地]**
- 可达分支：`view`(linear/scaled) × `scale`(uv/none) × `method`(7 值) × `metric`(pdist 名，20 个) ×
  `observations`(samples/features) × 切树二选一（`n_clusters` 或 `height`）。**[本地]**
- 归属边界：`pdist`/`linkage`/`fcluster`/`leaves_list` 及方法语义、复杂度、`criterion`/`t` 量纲属 **[官方]**；
  「`n_clusters` ⊕ `height` 恰好一个」「`view`/`scale` 门控」「UV 遇零方差报错而非伪造 z-score」「`scale=none` 不动数据」
  「三种切树准则固定映射」「`meta.cutoff`/`n_clusters_formed` 字段」是 **[本地]** 编排，**不是** SciPy 官方行为。**[本地]**

## 2. 参数

MCP 共 **15 参数**，**4 必填** = `table`/`feature_ids`/`view`/`feature_namespace`（schema 快照逐项核对；与
`src/tool_catalog.json` 的 `required_parameters` 一致）。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `table` | 必填 | — | 已处理矩阵（行=样本、列=特征），`list[dict]` 或 `{"columns","rows"}`；**列名必须逐位等于 `feature_ids`**，否则 `ValueError`（不重排、不读文件） |
| `feature_ids` | 必填 | — | 长度=列数，**列名逐位等于它**；`observations="features"` 时即被聚类 ID（`labels.feature_id`）；列名须唯一 |
| `view` | 必填 | — | `linear` 或 `scaled`。执行器核对来源，能唯一确认时沿用，否则由 B 明确选择。 |
| `feature_namespace` | 必填 | — | 空白串 → `ValueError`；**只写 `meta`，不参与计算** |
| `sample_ids` | 必填 | — | 由执行器绑定真实样本名，顺序与矩阵一致，非空且唯一。 |
| `scale` | **`"none"`** | — | 枚举 `uv`/`none`。`uv`=`(x−mean)/sd` **按列（特征）**、`ddof=1`，零方差列 → `ValueError`（不把 sd 换成 1）；**`none` 完全不动数据、不中心化** |
| `contrast_id` | `""` | — | **只写 `meta`**，不改变计算 |
| `method` | **`ward`** | **`single`** | 7 值（`single/complete/average/weighted/centroid/median/ward`）。⚠ 本地默认 `ward` **≠ 官方默认 `single`**（程序默认，不是推荐）。`ward` + 非 `euclidean` → 本地 `ValueError`（`hca.py:141-142`） |
| `metric` | `euclidean` | `euclidean` | **字符串 pdist 度量名，无 enum、无 kwargs**（`minkowski` 的 `p` 只 2；`V`/`VI`/`w` 不可传）；非法名由 pdist 报 `ValueError("Unknown Distance Metric: …")` |
| `observations` | `samples` | — | `samples`（行=样本）或 `features`（先 `processed.T`，行=特征）；最少观测数随之变（≥2 行 vs ≥2 列） |
| `n_clusters` | `None` | — | → `fcluster(z, t=int(n), criterion="maxclust")`。`maxclust` 是**上限**（官方原文「no more than `t` flat clusters」）⇒ 实际簇数可能 < 请求值，须核对 `meta.n_clusters_formed`。`<1` 或 `> 观测数` → `ValueError` |
| `height` | `None` | — | → `fcluster(z, t=float(h), criterion="distance")` = **共表型距离阈值**，单位随 `metric`/`linkage` 变（换 `metric` 旧 `height` 不可沿用）；**无任何取值校验**（负/0 也接受）；**≠ 显著性、非 p 值** |
| `output_dir` | `None` | — | 导出结果或距离超过 1,000 个时必需。由执行器分配。 |
| `linkage_csv` | `None` | — | 写 `linkage` 表（列 `child1,child2,distance,count`），拒覆盖，回 `written.linkage{csv_path,sha256}`；行内对应字段置 `null` |
| `labels_csv` | `None` | — | 写 `labels` 表（`sample_id`(或 `feature_id`)/`cluster`/`linkage_order`），其余同上 |

**不开放**：`fcluster.criterion`（MOA 恒显式 `maxclust`/`distance`，**官方默认 `inconsistent` 被完全绕过**）、
`fcluster.depth/R/monocrit`、`linkage.optimal_ordering`（不传=官方默认 `False`）、`metric` 的任何 kwargs、
显著性/p 值/簇质量参数、自动选簇数或选高度。**[本地]**

## 3. 关键约束与易错点

1. **[本地] `n_clusters` 与 `height` 严格互斥、必须给一个**：都不给或都给 → `ValueError("n_clusters 与 height 必须且只能给出一个…")`；无优先级、不静默选簇数。`height` **无任何取值校验**（本轮实测 `-1.0`/`0.0` 都接受，得每个观测一簇；`1e9` 合法合一簇）。**[本地]**
2. **[本地] 距离交接**。最多 1,000 个距离直接返回。更多时写入 `distances.csv`，每行有 `id_a`、`id_b`、`distance`。`written.condensed_distances` 提供路径、行数、字节数和 SHA256。
3. **[官方] `ward`/`centroid`/`median` 只在 `euclidean` 下数学有定义**（官方 Notes）；本地只拦 `ward`+非欧氏，`centroid`/`median`+非欧氏由 SciPy 抛英文 `ValueError("…`method=centroid` requires the distance metric to be Euclidean")`（scipy 1.17.1 `hierarchy.py:1027-1029`）⇒ 本地未统一拦截，报错文案两种来源。**[本地]+[官方]**
4. **[本地] `scale="none"` 完全不中心化**（`hca.py:74-78` 返回原矩阵）⇒ 距离直接被量级主导、常数特征照常进入距离（贡献 0，不报错）；**而 `statistics_unsupervised_pca` 在同名 `scale="none"` 下仍中心化**（`pca.py:78-85`）→ **跨入口同名参数语义不同**，勿按「都叫 none」互替（共享 `view`/`scale` 门控与 UV 契约见 `statistics_unsupervised_pca`）。
5. **[本地] `observations="features"` 时 `scale="uv"` 作用对象错位**：标度在**转置前**按列（特征）做，而聚类对象是「每个特征」（坐标是样本）→ `uv` 归一的是「特征跨样本」分布，**没有路径按样本维度再标准化**；此时 `n_clusters` 上界变特征数、`labels` 主键是 `feature_id`。**[本地]**
6. **[本地] `height` 单位随 `metric` 变**（`euclidean`→L2、`cityblock`→L1、`sqeuclidean`→平方距离、`correlation`/`cosine`→无量纲）；`scale` 在聚类**之前**生效，也改写 `distance` 列与 `height` 量纲。**`height` 不是显著性阈值**（无 p 值、无检验、无质量指标）；`centroid`/`median` 的树不保证单调（本轮实测到高度反转）⇒ `distance` 切树不能按「高度单调剪枝」解释（官方未讨论，见 §4）。**[本地]+[官方]**
7. **[本地] 距离被算两次**：`pdist(rows, metric=metric)`（`hca.py:164`，只存 `condensed_distances`）与 `linkage(rows, …)` 内部再算一次 `pdist`（scipy `:1041`），数值逐位相同但耗时/内存翻倍；`squareform(condensed).shape` 只为取形状却**物化整个 N×N 稠密方阵**（`hca.py:218`）。**[本地]+[官方]**
8. **[本地] 身份**。公开入口要求样本编号非空且唯一，矩阵列名唯一且与特征编号依次相符。
9. **[本地] 产物易误读**：`linkage` 的 `child1/child2` 是**观测行号**（0..N−1 原始观测，≥N 为合并节点），**不是 sample_id**；`labels.linkage_order` 只是叶序（`leaves_list`），**不是重要性排名也不是簇序**；`meta.scaling_audit.feature_means/sds` 在 `scale="none"` 时**仅记录、未被使用**。**[本地]**
10. **[本地] 与图件侧 `hca_linkage.csv` 列名不同、不能直连**：`agent_c/scientific_plot_data.py:754` 另算 `hca_linkage.csv`（列 `left/right/distance/count`），本入口 `linkage.csv` 是 `child1/child2/distance/count`（`hca.py:177-178`）→ 生产者、文件名、列名都不同，**不可互换**。**[本地]**
11. **[本地] 输入前提与失败即报错**：只收**已处理矩阵**（缺失/NaN/Inf → `ValueError`，不填补、不绕过）；不做 log（`log_transform_applied=false`）；不做 PCA、不画图；列数 0、行数<2（samples）或列数<2（features）→ `ValueError`；非法 `view`/`scale`/`method`/`observations`/`feature_namespace` 空白 → `ValueError`。**[本地]**
12. **[本地] 落盘规则**：`output_dir` 必须已存在、`write_frame` 拒覆盖（`FileExistsError`）、名字含路径分隔符 → `ValueError`；任一 csv 给且 `output_dir` 为空 → `ValueError`。**执行器路径**（`module_handoff.prepare_module_outputs`）会自动填 `linkage_csv="linkage.csv"`、`labels_csv="labels.csv"` 落盘；MCP 直调时这两项默认 null，由 B 决定是否落盘。**[本地]**

## 4. 未核实

- **[未核实] scipy 1.17.1 的版本化官方页**：`docs.scipy.org/doc/scipy-1.17.1/…` 404（1.17.0 为 200）⇒ 改用 **1.17.0 版本化页 + 1.18.0 正文 diff（逐字符相同）+ 本机 1.17.1 源码/签名/行为实测** 三轨；本机签名读回与 1.17.0 一致。**不代表官方未说明**。
- **[未核实] SciPy 官方 tutorial 的层次聚类章节**（`tutorial/stats/hierarchy.html`、`reference/stats.cluster.html` 404）→ 官方示例/鉴别建议未取得。
- **[未核实] Ward 1963、Johnson 1967、Murtagh & Contreras 2012、Bar-Joseph 2001 全文**：只核到 Crossref 题录（DOI/卷期页码逐字），正文未取（付费墙）⇒ 不引用其任何公式/数值/阈值。
- **[未核实] Sokal & Michener 1958**（常被当 UPGMA 出处）：Crossref 无 DOI、PubMed 不收录；猜测 DOI 经核实为**别的论文**（`10.2307/2786035` = Turk & Turk 1962）→ **本文不引用其条录**。
- **[未核实] `centroid`/`median` 在非单调树下的切树行为**：官方未讨论反转；本轮只在合成小矩阵上看到反转与 `distance` 切树计数，**未在真实数据验证**（故 §3.6 的「不能按高度单调剪枝解释」是行为推断）。
- **[未核实] 真实大矩阵性能**。距离规模随对象数平方增长，导出文件不消除内存限制。
- **[未核实] 本机 `web_search` 不可用**（API key 失效）→ 未做搜索引擎交叉核对（含是否有更新 scipy 页/已知 issue）。
- **[未核实] `SCIPY_ARRAY_API=1` 与 CuPy/PyTorch/JAX 后端**：官方页列了支持，本地传 numpy 未实测。

## 5. 主要来源

- [官方] SciPy 1.17.0 手册 `scipy.cluster.hierarchy.linkage`（`method` 默认 `single`、7 方法距离定义、`optimal_ordering` 默认 `False`、复杂度分组、`Methods 'centroid','median','ward' … only if Euclidean`）、`scipy.cluster.hierarchy.fcluster`（`criterion` 默认 `inconsistent`、`maxclust`=「no more than t」、`distance`=共表型阈值）、`scipy.spatial.distance.pdist`（metric 全表与 kwargs）、`dendrogram`、1.17.0 发布说明 —— 访问 2026-12-18
- [官方] SciPy 1.18.0 开发版 `linkage`/`fcluster` 页（与 1.17.0 正文逐字符相同，用于版本差异比对）；本机 scipy **1.17.1** 源码 `scipy/cluster/hierarchy.py` 与签名/行为实测
- [论文] Ward JH 1963, *J Am Stat Assoc* 58(301):236-244, 10.1080/01621459.1963.10500845；Johnson SC 1967, *Psychometrika* 32(3):241-254, 10.1007/BF02289588；Murtagh F & Contreras P 2012, *WIREs DMKD* 2(1):86-97, 10.1002/widm.53；Bar-Joseph Z et al. 2001, *Bioinformatics* 17(suppl_1):S22-S29, 10.1093/bioinformatics/17.suppl_1.S22；Michener CD & Sokal RR 1957, *Evolution* 11(2):130-162, 10.2307/2406046 —— **仅题录**；Müllner D 2011, arXiv:1109.2378v1（**全文已取回**，作 NN-chain 与节点编号约定依据，系 scipy `linkage` 页 References[1]）
- [本地] `src/tools/statistics/unsupervised/hca.py`、`src/mcp_server/registrations/statistics.py:225-289`、`src/mcp_server/registrations/_result.py:22,48-114,144-165`、`src/module_handoff.py:25,300-319,415-421`、`agent_c/scientific_plot_data.py:754`、`src/tool_catalog.json`（本入口条目）、`tests/test_b_mcp_exposure.py:51`（schema 哈希 ⇒ 不得改 description/schema）。完整题录、逐行定位与未核实原因见同目录 `evidence.md`。
