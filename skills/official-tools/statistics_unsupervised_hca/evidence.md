# statistics_unsupervised_hca — 证据附录（人工查证）

> 本文件 **B 不读**（`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`）。
> 面向主代理与复核者：完整题录、逐行定位、本轮实测记录、逐条未核实原因。
> 调查环境与版本：`<conda_env>/moa/bin/python`，Python 3.11.18、SciPy **1.17.1**、
> numpy 2.4.6、pandas 3.1.2、scikit-learn 1.9.1；访问日期 2026-12-18。
> 调查底稿：`outputspace/20261218_111029_634698/reports/12_statistics_unsupervised_hca.md`（441 行）。
> 建设期只读探针：`outputspace/20261218_111029_634698/scripts/statistics_unsupervised_hca_probe_build.py`、
> `…/statistics_unsupervised_hca_probe_flags.py`（纯内存小矩阵，不写盘、不调外部程序）。

## 1. 归属与本地定位（逐条可回查）

| 层 | 归属 | 定位 |
|---|---|---|
| `register_statistics(mcp)` + `@mcp.tool(name="statistics_unsupervised_hca")` + 包装函数 `statistics_unsupervised_hca_tool` | **MOA 自有编排** | `src/mcp_server/registrations/statistics.py:225-289`；注册清单含本入口 `:577`（清单 `:572-585`） |
| 唯一实现 `run_hca` | **MOA 自有编排** | `src/tools/statistics/unsupervised/hca.py:82-220` |
| 常量 `VIEWS=("linear","scaled")`、`SCALE_METHODS=("uv","none")`、`OBSERVATIONS=("samples","features")` | **MOA 自有** | `hca.py:30-36` |
| `LINKAGE_METHODS`（7 值） | **MOA 自有**（与 scipy `_LINKAGE_METHODS` 键集合逐字相同） | `src/tools/statistics/parameter_options.py:6-8`；scipy 1.17.1 `scipy/cluster/hierarchy.py:143-144` |
| 矩阵/列序/形状校验、`_matrix` | **MOA 自有** | `statistics.py:34-48`；`hca.py::_as_matrix:39-57` |
| `view`/`scale` 门控、UV 零方差报错、`scale="none"` 原样返回 | **MOA 自有** | `hca.py:127-134, 60-79` |
| `n_clusters` ⊕ `height` 恰好一个 | **MOA 自有** | `hca.py:143-146`（`(n_clusters is None) == (height is None)` 即报错） |
| `observations="features"` 转置 | **MOA 自有** | `hca.py:153-162` |
| `pdist` / `linkage` / `fcluster` / `leaves_list` 与其方法语义、复杂度、`criterion`/`t` 量纲 | **底层官方组件（SciPy）** | `hca.py:164,165,169,172,175`；scipy 官方页见 §3 |
| `linkage`/`labels` 表结构、`linkage_order`、`meta` 审计字段 | **MOA 自有 schema** | `hca.py:176-213` |
| 落盘/拒覆盖/行内上限 | **MOA 自有契约** | `_result.py:22,48-114,144-165`；`statistics.py:269-289` |
| 执行器默认文件名 `linkage.csv`/`labels.csv` | **MOA 自有**（A 侧） | `src/module_handoff.py:25`（`_OUTPUT_PARAMETERS`）、`:415-421`（`prepare_module_outputs`） |

**不做的事**（本地事实）：不调 `cophenet`/`inconsistent` 等质量指标（3 处调用只有 `pdist`/`linkage`/`fcluster`/`leaves_list`/`squareform`），
不画图，不做 PCA 捆绑、不做监督模型（`meta.supervised_model_called=false`、`pls_called=false`、`log_transform_applied=false`）。

## 2. 参数与实测（本轮复跑）

- 快照：`outputspace/20261218_111029_634698/scripts/tool_snapshot.json` 的 `tools[]` 中本入口 **15 个参数**、
  required = `["table","feature_ids","view","feature_namespace"]`（与 `src/tool_catalog.json` 的 `required_parameters` 一致）。
- 本地 `method` 默认 `"ward"`（`hca.py:91`，schema 默认 `'ward'`）；scipy 官方默认 `'single'`（本机 `inspect.signature(linkage)` 读回
  `(y, method='single', metric='euclidean', optimal_ordering=False)`）。
- `fcluster` 恒显式 `criterion="maxclust"`（`n_clusters`，`hca.py:169`）或 `"distance"`（`height`，`:172`）；官方默认
  `criterion='inconsistent'`（本机签名读回 `(Z, t, criterion='inconsistent', depth=2, R=None, monocrit=None)`）**被完全绕过**。
- 探针（`statistics_unsupervised_hca_probe_build.py`）实测记录（4×2 / 3×2 小矩阵，含 `sample_ids` 重复例）：

| 情形 | 实测结果 |
|---|---|
| `n_clusters=1` | OK，`n_clusters_formed=1` |
| `height=-1.0` | **不报错**，`n_clusters_formed=4`（每个观测一簇） |
| `height=0.0` | **不报错**，`n_clusters_formed=4` |
| `height=1e9` | OK（合法），`n_clusters_formed=1` |
| 两者都给 / 都不给 | `ValueError: n_clusters 与 height 必须且只能给出一个，用于显式切树` |
| `method="ward", metric="cityblock"` | `ValueError: ward 连接只支持 euclidean 距离；如需其他度量请改 method`（`hca.py:141-142`） |
| `method="centroid", metric="cityblock"` | **MOA 不拦**，scipy 报 `ValueError: `method=centroid` requires the distance metric to be Euclidean` |
| `method="average", metric="cityblock"` | OK（`formed=2`） |
| `metric="minkowski"` | OK（无 kwargs ⇒ `p=2`，等价 euclidean） |
| `view="scaled", scale="uv"` | `ValueError: view='scaled' 表示输入已经是标度化视图…请传 scale='none'` |
| `scale="uv"` + 零方差列 | `ValueError: UV 标度遇到 N 个零方差特征；不把标准差替换为 1…`（探针中以全等两行构造，报错文案见 `hca.py:63-68`） |
| `observations="features", n_clusters=3`（仅 2 个特征） | `ValueError: n_clusters=3 超过观测数 2`（上界按特征数，`:167-168`） |
| `sample_ids=["A","A","B"]`（3 样本） | **不报错**，`labels` 行数 = **5**（重复 id 经 `merge(on="id")` 膨胀），`linkage` 仍 2 行 |
| `INLINE_TABLE_LIMIT` | `_result.py:22` 常量 1000；`jsonable` 对 ndarray 判 `value.size > 1000`（`:79-81`） |

**行内上限逐位算**：`condensed_distances.size = N(N−1)/2` ⇒ N=45 → 990（≤1000，可返回）；N=46 → 1035（>1000，
`ValueError("… is an array with 1035 values (> 1000) …")`）。`linkage` 行 N−1、`labels` 行 N 的 DataFrame 行数上限 1000
（`:59-63`）。`condensed_distances` 没有落盘参数 ⇒ N≥46 时给 `linkage_csv`/`labels_csv` 也救不了 `tool_payload`。
⇒ **SKILL.md §3.2 的 N≤45 是代码路径推断 + 常量，不是真实大矩阵执行结果（见 §5）**。

**PCA 对照**（跨入口差异，实读）`src/tools/statistics/unsupervised/pca.py:78-85`：`scale="none"` 仍做
`matrix - matrix.mean(axis=0)`；`hca.py:74-78` 的 `scale="none"` **原样返回**（`{"scaling":"none","center":False}`）。
⇒ 同名 `view="linear", scale="none"` 在两个入口数值语义不同；`scale="uv"` 的 `ddof=1` 与「零方差报错不伪造 z-score」
两端一致（`pca.py:59-85`、`hca.py:60-79`）。共享 `view`/`scale` 门控与上游视图绑定（`module_handoff.py:300-319`）见
`statistics_unsupervised_pca` 手册（主责）。

**图件侧列名差异**（实读）：`agent_c/scientific_plot_data.py:752-754` 自己 `linkage(...)` 后写
`hca_linkage.csv`，列为 `left/right/distance/count`；本入口 `hca.py:177-178` 写 `linkage.csv`，列为
`child1/child2/distance/count` → 文件名、列名、生产者三者都不同，**不能互换直连**。

**仓库内既有断言（只读登记，未改）**：`tests/test_b_mcp_exposure.py:51` 钉了本入口 schema 哈希
`d751fa7f818efa32c95d0cb843127516f2681a8a9a3877eeac71962ebe2bab13` ⇒ 本手册不得改工具 description/schema。
`plan/runtime_capabilities.py:530-536` 的 Python 探测分支只列 PCA（`detailed and name == "statistics_unsupervised_pca"`），
本入口落到末尾 `Capability(name,"unknown",…,"No runtime capability probe registered")` ⇒ **能力探测恒 `unknown`**（仅登记）。

## 3. 官方来源题录与定位（SciPy；访问 2026-12-18）

- **[官方] `scipy.cluster.hierarchy.linkage`**（v1.17.0 版本化页）
  <https://docs.scipy.org/doc/scipy-1.17.0/reference/generated/scipy.cluster.hierarchy.linkage.html>
  —— 签名 `linkage(y, method='single', metric='euclidean', optimal_ordering=False)`；7 种 method 的距离定义；
  `optimal_ordering`「defaults to False, because this algorithm can be slow…Added in version 1.0.0」；
  Notes「For methods 'complete','average','weighted' and 'ward' … nearest-neighbors chain … O(n²)」、
  「For other methods … naive … O(n³)」、「All algorithms use O(n²) memory」；
  「Methods 'centroid','median', and 'ward' are correctly defined only if Euclidean pairwise metric is used」。
  本地存件：`…/scripts/statistics_unsupervised_hca/scipy_linkage_1.17.0.html/.txt`（正文 7626 字符）。
- **[官方] `scipy.cluster.hierarchy.fcluster`**（v1.17.0）
  <https://docs.scipy.org/doc/scipy-1.17.0/reference/generated/scipy.cluster.hierarchy.fcluster.html>
  —— 签名 `fcluster(Z, t, criterion='inconsistent', depth=2, R=None, monocrit=None)`；`t` 的量纲随 `criterion` 变；
  `distance`=「no greater a cophenetic distance than t」；`maxclust`=「no more than t flat clusters are formed」。
  存件：`…/scipy_fcluster_1.17.0.html/.txt`（5958 字符）。
- **[官方] `scipy.spatial.distance.pdist`**（v1.17.0）
  <https://docs.scipy.org/doc/scipy-1.17.0/reference/generated/scipy.spatial.distance.pdist.html>
  —— 20 个内置 metric 名全表；`**kwargs`：`p`/`w`/`V`/`VI`（本地不转传 ⇒ 不可用）。
  存件：`…/scipy_pdist_1.17.0.html/.txt`。
- **[官方] `scipy.cluster.hierarchy` 模块页 / `dendrogram` 页**（v1.17.0）—— 本入口只用 `linkage`+`fcluster`+`leaves_list`；
  存件 `…/scipy_dendrogram_1.17.0.html`、`…/probe_cluster.html`。
- **[官方] SciPy 1.17.0 发布说明** <https://docs.scipy.org/doc/scipy-1.17.0/release/1.17.0-notes.html>
  —— `scipy.cluster` 条目仅 `hierarchy.is_isomorphic` 性能与 array API 改进 ⇒ 1.17 未改 `linkage`/`fcluster` 签名/语义。
  存件 `…/scipy_1.17.0_release_notes.html/.txt`。
- **[官方] SciPy 1.18.0 开发版 `linkage`/`fcluster` 页** <https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.linkage.html>
  —— 与 1.17.0 正文逐字符相同（本轮文本 diff）⇒ 近期无官方语义变更。存件 `…/scipy_linkage_dev.html`、`…/scipy_fcluster_dev.html`。
- **本机 1.17.1 源码定位**（`<conda_env>/moa/lib/python3.11/site-packages/scipy/cluster/hierarchy.py`）：
  `_EUCLIDEAN_METHODS = ('centroid','median','ward')`（`:145`）、`if method in _EUCLIDEAN_METHODS and metric != 'euclidean' and y.ndim == 2: raise`（`:1027-1029`）、
  `elif y.ndim == 2: … y = distance.pdist(y, metric)`（`:1033-1041`，第二次距离计算）、`fcluster` 定义（`:2517`）。
- **404 记录（未取到，不代表官方没写）**：`docs.scipy.org/doc/scipy-1.17.1/...`（`linkage`、`fcluster` 两页）、
  `docs.scipy.org/doc/scipy-1.17.0/tutorial/stats/hierarchy.html`、`.../reference/stats.cluster.html`。

## 4. 方法论文题录（本轮经 Crossref/arXiv 核对；全文一般未取回）

- **[论文·仅题录]** Ward JH, *Hierarchical Grouping to Optimize an Objective Function*, J Am Stat Assoc **1963**,
  58(301):236-244, **10.1080/01621459.1963.10500845**（Crossref 题录逐字核对成功；全文未取，付费墙）。
- **[论文·仅题录]** Johnson SC, *Hierarchical Clustering Schemes*, Psychometrika **1967**, 32(3):241-254,
  **10.1007/BF02289588**（题录核对成功；全文未取）。
- **[论文·仅题录]** Murtagh F, Contreras P, *Algorithms for hierarchical clustering: an overview*,
  WIREs Data Mining and Knowledge Discovery **2012**, 2(1):86-97, **10.1002/widm.53**（题录核对成功；全文未取）。
- **[论文·仅题录]** Bar-Joseph Z, Gifford DK, Jaakkola TS, *Fast optimal leaf ordering for hierarchical clustering*,
  Bioinformatics **2001**, 17(suppl_1):S22-S29, **10.1093/bioinformatics/17.suppl_1.S22**（题录核对成功；全文未取；
  是 scipy `linkage` 页 References[2]，即 `optimal_ordering` 慢的所指）。
- **[论文·仅题录]** Michener CD, Sokal RR, *A Quantitative Approach to a Problem in Classification*,
  Evolution **1957**, 11(2):130-162, **10.2307/2406046**（题录核对成功；全文未取）。
- **[论文·全文已取回]** Müllner D, *Modern hierarchical, agglomerative clustering algorithms*,
  **arXiv:1109.2378v1**（2011-09-12；scipy `linkage` 页 References[1]）。存件
  `…/statistics_unsupervised_hca/arxiv_1109_2378.html`、`arxiv_1109_2378v1.pdf`、`arxiv_1109_2378v1.txt`
  —— 定位到 NN-chain 适用于 `single`/`complete`/`average`/`weighted`/`Ward`、SciPy 节点编号约定、
  以及「Murtagh 关于任意可约性距离公式都成立的声明为 false」；**只作实现/编号约定依据，不引用任何数值进参数栏**。
- **[未核实]** Sokal & Michener 1958, *A Statistical Method for Evaluating Systematic Relationships*
  （Univ. Kansas Sci. Bull. 38:1409-1438）：Crossref 无 DOI、PubMed `Count=0`（本轮 E-API 查证留证）；
  猜测 DOI `10.2307/2786035` 经核实是 **Turk & Turk 1962**（*Sociometry* 25(1):48）⇒ **不写进手册条目**。
- Crossref/NCBI/arXiv 存件路径：`…/scripts/statistics_unsupervised_hca/`（`crossref_10_*.json`、
  `crossref_search_*.json`、`pubmed_search_*.xml`、`arxiv_1109_2378*`）。

## 5. 未核实（逐条原因）

1. **scipy 1.17.1 无版本化官方文档页**（`/doc/scipy-1.17.1/` 两页 404，`/doc/scipy-1.17.0/` 200）⇒ 上游默认与引文以
   1.17.0 页 + 本机 1.17.1 源码/`inspect.signature`/行为实测三轨交叉；**不是**「官方没有说明」。
2. **官方 tutorial 的层次聚类章节**（404）未取得 ⇒ 「官方对 HCA 的示例/鉴别建议」不写。
3. **Ward 1963 / Johnson 1967 / Murtagh & Contreras 2012 / Bar-Joseph 2001 全文未取**（付费墙）⇒ 不引用其中任何
   公式/实验/阈值；只引用它们被 SciPy 官方页引用的身份。
4. **Sokal & Michener 1958 未核实**（无 Crossref DOI、PubMed 不收录、猜测 DOI 指向别的论文）⇒ 不引用。
5. **`centroid`/`median` 非单调树下的 `distance` 切树语义**：官方页只给共表型阈值定义，未讨论反转；本轮在合成
   14×3 数据上观察到合并高度反转（`0.824→0.813`）及 `fcluster(criterion='distance')` 的计数结果，**未在真实数据或专门文献上核实**。
6. **真实数据未执行**（纪律禁止真实分析程序）⇒ N≤45 的 MCP 上限、`labels` 重复 id 膨胀 5 行、`squareform` 内存峰值、
   `pdist`/`linkage` 双算耗时，全部是**代码路径 + 常量 + 合成小矩阵**推断，非真实任务结果。
7. **`web_search` 本轮不可用**（返回 `Authentication Fails … api key invalid`）⇒ 未做搜索引擎交叉核对（是否有更新 scipy 页/已知 issue）。
8. **`SCIPY_ARRAY_API=1` 与 CuPy/PyTorch/JAX 后端**：官方页列了支持矩阵，本地传 numpy 走默认路径，**未实测**。
9. **`linkage` 的 `ClusterWarning`（观测矩阵恰为对称非负对角为 0 的方阵时）**：源码路径已定位（`hierarchy.py:1034-1040`），本轮未触发。

## 6. 与 `reports/12_statistics_unsupervised_hca.md` 的差异更正

| 项 | 报告写法 | 本轮核实 | 处置 |
|---|---|---|---|
| `skills/` 篇数 | 「48 篇 `workflow_reference`」（报告 §5.1） | 主代理复核：`find skills -name SKILL.md` = **47**；48 含模板 `TEMPLATE.md` 的示例 `kind:` 行 | **更正：47**（本手册不写该计数，仅在 `evidence.md` 登记） |
| 其余事实 | — | 逐条复读代码后与报告一致（`hca.py:74-78,141-144,164-178`；`_result.py:22,79-81`；`runtime_capabilities.py:530-536`；`scientific_plot_data.py:752-754`；`test_b_mcp_exposure.py:51`） | 无更正 |
| 5×2 探针口径 | 报告 §1.4 / 复核记录只称「6×2 小矩阵」 | 本轮复跑 `…_probe_build.py` 用 4×2（重复 id 用 3×2）小矩阵，逐项结果与报告一致 | 无事实更正；`centroid`/`median` 单调性复跑用 14×3 合成矩阵（`rng(1)` 首例即见高度反转 `0.824→0.813`），与报告 §4.5「可能出现反转」一致 |
| 与 `tool_catalog.json` 一致性 | 报告 §7.3 只说 `limitations` 只有 2 条 | 本轮复核一致：未记录 N≤45、`height` 不校验、`scale="none"` 不中心化、无质量指标 ⇒ **仅登记，未改目录定义** | — |

## 7. 纪律与授权边界执行记录

- 本轮只写 `skills/official-tools/statistics_unsupervised_hca/SKILL.md` 与 `evidence.md` 两个文件；
  临时探针写到运行目录 `outputspace/20261218_111029_634698/scripts/statistics_unsupervised_hca_probe_build.py`、
  `…_probe_flags.py`，未改任何 `src/`、`plan/`、`agent_c/`、`web_frontend/`、`tests/`、`skills/software-params/` 文件，未改工具描述/schema。
- 未提交 Git；未调用任何模型 API；未执行真实分析程序（只做纯内存小矩阵函数级探针与版本/签名读回）。
- 联网仅作本轮只读取证（SciPy 官方页、Crossref、NCBI、arXiv），访问日期 2026-12-18。
