---
name: identification_gnps
kind: tool_documentation
description: identification_gnps 的 B 参数决策参考：MOA 自有「operation 操作选择器」编排 4 个本地生产者（不做远程 GNPS 计算），以 [本地] 契约为主，GNPS 官方文档页给 [官方] 容差/阈值与许可、方法论文给 [论文] 原理，未取得者标 [未核实]。
tools:
  - identification_gnps
---

# identification_gnps — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

**主责手册**：本文负责「GNPS `consensus` = MS-Cluster **共识谱**」术语辨析、**GNPS 官方容差/阈值两表**、**库许可与格式**。
「score 不可跨来源比较」「`feature_namespace + feature_id` 复合键 / 满 27 位 InChIKey」「候选表 `tool` 字面值（`SIRIUS` 等）≠ MCP 名」由 `identification_annotation_consensus` 主责；本文只写要点并指向它。

## 1. 谁在算

- 公开入口 → `src/mcp_server/registrations/frontdoors.py:89-124` 的 `identification_gnps_tool`（12 个参数，`operation`/`output_dir` 必填）。 **[本地]**
- **`operation` 是选择器，4 条路由互斥**；`resolve_dispatch_route` 要求恰好命中一条，否则 `ValueError: identification_gnps: explicit supported dispatch selection required`（旧名 `library_match` 即此错）。 **[本地]**
- **本入口不做远程 GNPS 计算**：catalog `backend` = `no remote GNPS claim`、`limitations` 写 `no remote platform submission`、MCP 描述写 `Never claims remote GNPS execution`、payload `backend_identity.remote_GNPS=false`。 **要远程，须自行到 GNPS 平台上传并提交 job**（上传 `massive-ftp.ucsd.edu` / 浏览器，结果经 `result_json.jsp` 取）**[官方]**。 **[本地]**

| `operation` | 额外必需输入 | 生产者 / legacy 名 | 实际后端 |
|---|---|---|---|
| `library_search` | `input_dir`（**目录**，见 §3.1） | `_gnps.py:38-830` / `spectral_annotation` | **R 子进程**（`Rscript` + 8 个 R 包，见下） |
| `classical_network` | `input_mgf` | `_gnps.py:836-1237` / `molecular_networking_gnps` | 纯 Python（networkx/numpy/pandas）+ 本地 modified cosine |
| `fbmn` | `input_mgf` + `input_feature_table` | `_molecular_networking.py:399-953` / `molecular_networking_fbmn` | 纯 Python（同上 + 样本间 Pearson r） |
| `annotation_propagation` | `network_edges_csv` + `network_nodes_csv`（`annotation_csv` 和 `id_mapping_csv` 可选） | `_molecular_networking.py:2568-3308` / `molecular_networking_molnetenhancer` | 纯 Python + **可选** RDKit（缺失则回落字符串规则） |

- `parameters` 内可用键**按分支各自一套、互不通用**（多给即生产者签名绑定失败）：`library_search` 11 键、`classical_network` 11 键、`fbmn` 14 键、`annotation_propagation` 7 键。4 条路由的 `parameters_required` 都是 `[]` ⇒ **本入口没有必填科学参数**，全部有默认值。 **[本地]**
- **`requires_external_runtime=false` 不成立**（按 operation 分列）：`library_search` **需要 Rscript 与 8 个 R 包**（`BiocParallel`/`KEGGREST`/`MetaboAnnotation`/`MsBackendMgf`/`MsBackendMsp`/`Spectra`/`dplyr`/`readr`，本机 moa 环境齐备）；另 3 条路由只需 Python（`annotation_propagation` 的 RDKit 为可选增强）。 **不要用该顶层标志判断能否运行**。 **[本地]**
- **本地算 / 需事先从 GNPS 平台导出**（官方远程计算 = 提交 job + 取结果，本入口完全不实现）： **[官方]**

| 能力 | 本地有没有 |
|---|---|
| 库匹配（本地 MSP/MGF 库）、KEGG 号补充、经典网络、FBMN、家族类别共识与传播 | **有，全部本地算** |
| 谱库文件本身、MGF、定量特征表、网络边/节点表 | **需你自备**（谱库可先按 §5 官方页下载） |
| MS-Cluster 共识谱预聚类、Analog search（最大类似物质量差 100 Da）、Ion Identity Networking、ClassyFire 类别服务、NAP/DEREPLICATOR/VARQUEST/MS2LDA job 集成、上传/提交/取结果 | **无**（本地未实现；类别为本地规则推断，motif 只能喂本地表） |

### 1.1 `consensus` 术语辨析（主责本文）

**[官方]** GNPS 官方词表的 `consensus` 指 **MS-Cluster 共识谱**：「an algorithm used by GNPS to collapse nearly identical MS spectra with the same precursor ion m/z into a single "consensus" or "clustered" spectrum」；`Molecular family` 指相似谱连通的节点组（「a group of fragmentation spectra that have a high similarity degree」），官方并注明共识谱「**is not to be confused with** "molecular network cluster"」。官方 `Cosine score` = 归一化点积，「1 represents identical spectra while a cosine score of 0 denotes no similarity at all」。**[论文]** Wang 2016 同义：identical MS/MS spectra 先合并为 consensus spectrum，再做容忍修饰的谱图匹配。

⇒ **本入口的「候选共识」不是这个含义**：跨工具候选一致性由 `identification_annotation_consensus` 入口负责，**同名不同义，两处不得互引**。本入口也不做 MS-Cluster 预聚类（见上表）。

## 2. 参数

顶层 13 个：`operation`、`output_dir`、`input_dir`、`input_mgf`、`input_feature_table`、`network_edges_csv`、`network_nodes_csv`、`annotation_csv`、`parameters`、`library_paths`、`ion_mode`、`offline`、`id_mapping_csv`。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `output_dir` | 必填 | — | 目录**必须已存在**（`resolve_run_dir`），否则 `FileNotFoundError`；产物一律写盘，返回只是文件清单 + CSV 列名/行数（行内表上限 1000 与本入口无关）**[本地]** |
| `input_dir` | 必填（仅 `library_search`） | — | **执行器托管目录**。底层要求目录内同时存在 `differential_spectra.mgf` 与 `differential_feature_table.csv`（缺任一在建 `output_dir` 之前 `FileNotFoundError`）；在 MOA 中由执行器通过 `input_preparation=spectra_with_features`（`materialize_identification_dir`）自动从上游 `spectra.mgf` 与配套特征表（全量或差异均可）生成，无需因上游文件名不含 `differential_` 前缀而拒跑 **[本地]** |
| `input_mgf` | 必填（`classical_network`/`fbmn`） | mzML/mzXML/MGF **[官方]** | 读 `TITLE/FEATURE_ID/SCANS/PEPMASS/RTINSECONDS/CHARGE`；峰值需 `mz>0 且 intensity>0` **[本地]** |
| `input_feature_table` | 必填（仅 `fbmn`） | 定量特征表 **[官方]** | `feature_id` 必须非空；`mz`/`rt` 可省（MGF 提供）；与 MGF 的 `feature_id` **必须有交集**，空集 `ValueError` **[本地]** |
| `network_edges_csv`/`network_nodes_csv` | 必填（`annotation_propagation`） | — | 边表要 `source`/`target`；节点表要 `feature_id`；**可直接吃本入口 `classical_network`/`fbmn` 的边/节点表** **[本地]** |
| `id_mapping_csv` | 可选（`annotation_propagation`） | — | 需要转换编号时，B 仅在 `input_sources.id_mapping_csv` 选择已列出的 `input://` 编号。执行器填入路径。表内需要 `feature_id` 和 `compound_id` 或 `cluster` 两者之一。直接注释优先，映射只补缺，同一特征对应多个化合物时报错。省略时只按原编号匹配。 |
| `annotation_csv` | 可选（`annotation_propagation`） | — | 需要 `feature_id` + 名称或 SMILES 列；**只给 formula 而没有名称/SMILES 会被拒**（`Annotation table has no usable compound name or SMILES`）；列名别名族见 `evidence.md` **[本地]** |
| `library_paths`/`ion_mode`/`offline` | `None`/`None`/`False` | 无对应概念 | **只能配 `library_search`**，且**必须走顶层**（放进 `parameters` 会被顶层覆盖）；三者**互相锁死**，见 §3.2 **[本地]** |
| `parameters` | 各分支自有默认 | — | 不得覆盖显式输入（`parameters cannot override explicit inputs`）；未识别的键由生产者签名绑定失败，**不静默忽略** **[本地]** |

**分支内关键默认（本地 vs 上游）** **[本地]**+**[官方]**（官方数值与出处见 §5）

| 键 | 分支 | 本地默认 | 上游（官方页）默认 | 要点 |
|---|---|---|---|---|
| `min_cosine` | `library_search` / 两个网络 | 0.5 / 0.7 | 库检索 Score Threshold 0.5（`librarysearch`）vs 0.7（`networking`、`featurebasedmolecularnetworking`）——**两页官方数值不同**；`Min Pairs Cos` 网络侧 0.7 | 本地库检索 0.5 与「库检索页」一致、与「网络两页」不一致 |
| `min_matched_peaks` | 两个网络 | `classical_network` 6、**`fbmn` 4** | **6**（三页一致） | **`fbmn` 本地默认 ≠ 官方默认**，代码自陈沿用历史默认 |
| `fragment_tol` | 全部相关分支 | 0.05（库）/ 0.02（网络） | `FIMT` 默认 0.5（经典网络页）/ 0.02（FBMN 页），高分辨推荐 ±0.02 | 单位 **Da**，是碎片峰匹配容差 |
| `precursor_ppm` | 仅库检索 | 5 | 官方 `PIMT` 用 **Da**（2.0 或 0.02），不用 ppm | 网络接口不再接收此前冗余的 `precursor_tol_da`/`precursor_ppm` 参数；边表的质量差字段用于结果描述，不作为成边过滤 |
| `top_k` | 两个网络 | 10 | `Node TopK`/`Network TopK` 10（**mutual**：边须同时落入两端 TopK） | `top_k<=0` 视为关闭 |
| `max_precursor_shift` | 两个网络 | 500.0 | `Maximum shift between precursors` 500 Da | 谱对候选上限；`<=0` 不限。官方另有「最大类似物质量差 100 Da」，本地**没有**该参数 |
| `max_connected_size` | 两个网络 | 100 | 100（`0` = 不限） | 超限分量迭代移除最低余弦边 |
| `filter_precursor_window` | 两个网络 | `True`（±17 Da 固定） | 默认开启 ±17 Da | **执行顺序与官方相反**：本地先 sqrt+L2 → 剔前体峰 → 重新 L2 |
| `min_fragment_intensity` | 两个网络 | 0.0 | 0 | **raw 强度**，不是相对强度 |
| `min_correlation`/`top_k_mode`/`layout_method`/`metadata_csv` | `fbmn` | 0.0 / `"mutual"` / `"auto"` / `None` | 官方 FBMN 参数表**无**这些项 | `metadata_csv` 是 **`parameters` 内的资源参数**，须含 `Sample`/`Group`，QC/pool/blank 行被剔除；`layout_method` **只影响坐标**，不改节点/边集合 |
| `precursor_tol_da` | 无 operation | — | 无对应 | 旧参数已从网络调用接口移除 |
| `n_cores`/`include_precursor`/`use_mona`/`use_spectraverse`/`kegg_lookup` | `library_search` | `None`/`True`/`True`/`True`/`True` | 无对应 | `n_cores=None` ⇒ `max(1, detectCores()-1)`；`offline=True` **强制** `kegg_lookup=False` |
| `annotation_col`/`ms2lda_dir`/`spectra_motif_scores_csv`/`mass2motifs_csv`/`top_motifs_per_node`/`motif_overlap_threshold` | `annotation_propagation` | `compound_name`/`None`/…/5/0.3 | 官方侧是 **job ID**（NAP/DEREPLICATOR/VARQUEST/MS2LDA）**[官方]** | 映射表由执行器单独绑定，禁止在 `parameters` 填写路径 |

**本入口不开放**：MS-Cluster 聚类参数、`min_cluster_size`、analog search、IIN、ClassyFire 服务、通用匹配器（`cosine`/`jaccard`/`spectral_entropy`/`method` 等 7 个内部匹配器**任何公开 operation 都不可达**）、`fbmn` 的 `precursor_ppm`。 **[本地]**

## 3. 关键约束与易错点

### 3.1 `library_search` 的入口形态（catalog 自相矛盾，必须按目录传）
- catalog 该路由同时声明 `input_preparation=spectra_with_features` 与 `alternative_artifact_types=["mgf_file"]`：底层实现需要目录内同时有 `differential_spectra.mgf` 与 `differential_feature_table.csv`，由执行器 `materialize_identification_dir` 自动从上游 MGF 与配套特征表（或仅从 MGF 谱头生成 `feature_id`/`mz` 简表）准备完成。
- 实测 `TypePlanner.available({mgf_file}, {"identification_gnps":{"operation":"library_search"}})` 返回本入口 ⇒ **规划期判「可用」、执行期 `FileNotFoundError`**（**规划层与实现层判定落差**）。**只给单个 MGF 一定失败**。 **[本地]**
- 输入谱应为**差异谱**（不是全量 `spectra.mgf`，否则全对全比较量爆炸且网络难解释）；谱图数 > 500 时代码建议收紧输入范围或提高 `min_cosine`（**工程建议，非官方阈值**）。 **[本地]**

### 3.2 `library_paths` / `ion_mode` / `offline` 三方互锁 + **全 NA 陷阱**
- 护栏：`offline=True` 无 `library_paths` → `ValueError`；有 `library_paths` 但 `offline` 未 `True` → `ValueError`；有 `library_paths` 但 `ion_mode=None` → `ValueError`；`library_paths=[]`、含 `://`、非 `.msp`（含 `.mgf`）→ `ValueError`；文件不存在 → `FileNotFoundError`；`ion_mode` 非 `positive/negative`、`offline` 非 bool → `ValueError`。 **[本地]**
- **`ion_mode` 是「库侧极性过滤器」，不是「本数据集电离模式声明」**：只对库谱读 `polarity/ionmode/ion_mode` 并保留同极性者，**极性未知者一律排除**并写 `library_polarity_audit.csv`；**不参与查询谱极性判定**。声明错模式会把正确库谱全滤掉。 **[本地]**
- **`offline=False`（默认）会联网**：唯一联网点是 `KEGGREST` 的 KEGG ID 补充；`offline=True` 关掉它并跳过全部隐式库。**`offline=True` 不代表可以不带库，正相反它强制带库**。 **[本地]**
- **★ 全 NA ≠ 无匹配**：`library_paths=None` 时用 **R 脚本硬编码的 5 条本地隐式库路径**（GNPS POS/NEG MSP、MoNA POS/NEG MSP、`spectraverse-1.0.1.mgf`），**本检出 `database_file/` 不存在 ⇒ 5 条全缺；R 侧对缺文件只 WARNING（进程仍成功）⇒ 静默跑 0 个库并写出全 NA 注释表**，`producer_result` 不报错。代码明写「显式资源为准、绝不回退隐式库」。**要真做库检索必须显式给 `library_paths`（配 `offline=True` + `ion_mode`）**，并把「全 NA」读成「没搜到库」而不是「没有匹配」。 **[本地]**
- **ID 桥接**：查询谱 ID 来自 MGF（`FT00073` 族）、特征表常用 RAMClust 的 `C0044` 族，靠 `ramclust_clusters.csv` 桥接；**找不到只打 WARNING**，匹配不上就静默丢弃该条注释。 **[本地]**

### 3.3 产物语义与下游
- 输出（全部写 `output_dir`）：`library_search` ⇒ `differential_feature_table_library_match.csv`（每 query 只留最高分一条）、`differential_feature_table_library_match_clean&add.csv`（**带 KEGG 化合物编号，catalog 指明下游通路富集消费的是这个文件**）、`library_matches_all.csv`（阈值以上全部候选）、`library_polarity_audit.csv`（仅用了 `ion_mode` 时）；网络 ⇒ `molecular_network.graphml`/`fbmn_network.graphml` + `network_edges.csv`/`fbmn_edges.csv` + `network_nodes.csv`/`fbmn_nodes.csv` + `network_clusters.csv`/`fbmn_clusters.csv` + `network_summary.txt`/`fbmn_summary.txt`（+ `network_layout.csv`）与图表；传播 ⇒ `enhanced_nodes.csv`/`enhanced_network.graphml`/`enhanced_edges.csv`/`chemical_class_distribution.csv`/`family_classification.csv`（+ `annotation_propagation_log.csv` 仅在有节点被传播时、`motif_node_annotations.csv` 仅在 motif 命中时）。 **[本地]**
- `library_search` 末尾自己发布 `annotation_candidates.csv`（`tool` 字面值恒为 `"GNPS"`，**不是** MCP 名 `identification_gnps`）—— 这是 04→05 的发布路径，**不是** `identification_annotation_consensus` 入口；**三条网络/传播路由都不产出它**。 **[本地]**
- **score 不可跨来源比较**：库匹配表的 `cosine_score` 与网络边的 `cosine` 是两套本地打分（R 侧 `MsCoreUtils::ndotproduct`，网络侧 sqrt+全谱 L2 的 greedy 配对）⇒ 同名指标定义不同；该口径与候选表 `tool` 字面值规则均由 `identification_annotation_consensus` 主责，本文只给要点。 **[本地]**
- `fbmn` 只沿用输入中明确命名的 `log2FC` 倍数列，并记录原列名；不会从组均值推算倍数，也不会把尺度未说明的 `logFC` 当作 `log2FC`。缺少倍数列时节点不输出该值。 **[本地]**
- **QC 别名撞车**：`quality_engine.py:898-901` 把 `molecular_networking_gnps` 与 `molecular_networking_fbmn` 的 `network.edges.csv`/`network.nodes.csv` **都**映射成 `fbmn_edges.csv`/`fbmn_nodes.csv` ⇒ **不要靠文件名区分两条网络分支**，看 `backend_identity.operation`。 **[本地]**
- 网络边 = 谱图相似，**不是结构关系**：相邻 ≠ 同一化合物 ≠ 结构确证 ≠ 活性；本地也不声称复现 GNPS 平台数值（MS-Cluster 缺、bipartite 最优匹配改 greedy、执行顺序不同、缺官方两条成网门槛）。 **[本地]**+**[官方]**
- `annotation_propagation` 的化学类别是**本地规则/RDKit 推断**（官方 MolNetEnhancer 用 **ClassyFire** 且需 GNPS job ID）；`family_classification.csv` 的 `consensus_score` = 家族内该类别占比（官方 `CF_*_score` 语义同式，示例 2.25/6 = 0.375）⇒ **是家族内一致性比例，不是置信度、不是 FDR、不可与 cosine 比较**。 **[本地]**+**[官方]**
- `fbmn` 中 MGF 里找不到 `feature_id` 的谱图**被排除**；`metadata_csv` 剔除 QC/pool/blank 后无生物样本即 `ValueError`。 **[本地]**

## 4. 未核实

1. **[未核实]** GNPS 官方两页的库检索 `Score Threshold` 数值不同（`librarysearch` **0.5** vs `networking`/`featurebasedmolecularnetworking` **0.7**）：本轮无搜索引擎交叉确认，**只登记不裁决**，不据此推断「官方未说明」。
2. **[未核实]** 本地 modified cosine 的**强度变换**（`sqrt` + 全谱 L2 归一化）**在两篇方法论文全文与 GNPS 官方页均无明文**（论文只给「modified cosine 计入相对强度与前体 m/z 差」）⇒ 只能写「本地程序约定」，**不得写成 GNPS 官方公式**。
3. **[未核实]** GNPS `networkingfiles`（网络结果文件）页**主体仍是 Lorem Ipsum 占位** ⇒ 输出文件的字段级官方说明**本轮不可得**（**不得据此推断官方未作说明**）。
4. **[未核实]** 官方 `.msp` 格式说明页未取得（官方库下载页只描述库的 **MGF** 版本）⇒ 「MSP 是本地约定」只能标未核实；MoNA / Spectraverse 的许可与官方格式页亦未取得（官方页只覆盖 GNPS 自家库的 CC0）。
5. **[未核实]** P2 Nothias 2020（FBMN）与 P4 Ernst 2019（MolNetEnhancer）**全文未取回**，只有题录 + 官方页转述 ⇒ 其论文数值不进参数栏。
6. **[未核实]** `MsCoreUtils::ndotproduct` 的**具体实现**（强度处理是否与 GNPS 官方 cosine 等价）未取 Bioconductor 源码与文档；R 包版本与谱库 sha256 **本入口都不记录** ⇒ 结果版本敏感、复现已困难。
7. **[未核实]** 本轮**未运行** `library_search`/`classical_network`/`fbmn`（纪律禁止执行真实鉴定程序）⇒ 真实数据规模下的耗时/内存/图形未实测；`ppm` 是否被任何官方定义覆盖亦未核实（官方用 Da）。

## 5. 主要来源

- [本地] `src/mcp_server/registrations/frontdoors.py:89-124`、`src/tool_catalog.json`（该条目 4 条 routes）、`src/tools/identification/_gnps.py`、`src/tools/identification/_molecular_networking.py`、`src/tools/shared/runtime_helpers.py:170-190`、`src/quality_engine.py:891-936`、`src/tool_capabilities.py:272-292`。访问 2026-12-18。
- [官方] GNPS 文档站（`ccms-ucsd.github.io/GNPSDocumentation`，页脚 2026-04-08），访问 2026-12-18：
  `lexicon`（`consensus`=MS-Cluster 共识谱、`Cosine score`=归一化点积 1=相同、`Molecular family`）、
  `networking`（`PIMT` 2.0 / `FIMT` 0.5、`Min Pairs Cos` 0.7、`Min Matched Peaks` 6、`Node TopK` 10 mutual、`Min Cluster Size` 2、`Max Connected Component Size` 100、`Score Threshold` 0.7、`Minimum Fragment Ion Intensity` 0、`Filter Precursor Ion Window` ±17 Da 默认开启、**少于 5 个碎片离子的谱默认不成网**、输入 mzXML/mzML/mgf）、
  `featurebasedmolecularnetworking`（`PIMT`/`FIMT` 默认 0.02、`Maximum shift between precursors` 500、`Maximum Connected Component Size` 0 不限、`MGF` 的 `SCANS=` 即特征 ID）、
  `librarysearch`（`Parent Mass Tolerance` 2.0、`Ion Tolerance` 0.5、`Score Threshold` 0.5、`Min Matched Peaks` 6、`Top Hits Per Spectrum` 1）、
  `massspecbackground/networkingtheory`（对齐/`Neighbor Top K`/大分量迭代破团/多重修饰局限）、`molnetenhancer`（两步工作流、job ID 输入、`CF_*` 与 2.25/6=0.375）、`downloadlibraries`（库下载为 **MGF** 版本、谱头字段实例、**GNPS 自家库默认 CC0**、第三方导入库许可需用户自行核实）、`gnpslibraries`、`api`（`result_json.jsp`/`status_json.jsp`/`ManageParameters`、`external.gnps2.org/gnpslibrary`、`structure.gnps2.org/classyfire`）、`fileupload`（FTP / ≤20 MB 浏览器）、`networkingfiles`（**占位未写完**）、`fbmn-iin`（IIN，本入口未实现）。
- [论文] Wang M, et al. **Nat Biotechnol** 2016;34(8):828-837，DOI 10.1038/nbt.3597，PMC5321674（全文已取：MSCluster 合并为 consensus spectrum、库检索 normalized dot product + maximum bipartite matching、Gold/Silver/Bronze）；Watrous J, et al. **PNAS** 2012;109(26):E1743-E1752，DOI 10.1073/pnas.1203689109，PMC3387089（全文已取：modified cosine 按相对强度 + 前体差、≥6 匹配碎片离子、TopK 双向、cosine 阈值常用 0.5–0.7）；Nothias L-F, et al. 2020 **Nat Methods** 17(9):905-908，DOI 10.1038/s41592-020-0933-6（题录）；Ernst M, et al. 2019 **Metabolites** 9(7):144，DOI 10.3390/metabo9070144（题录）。
- 完整题录、行号定位、逐条未核实原因、取证件清单与对本轮调查报告的核对见同目录 `evidence.md`。


## 当前实现修订（2026-12-24）

- 谱库极性按每条库谱的实际元数据识别，保留原始库谱序号；无极性字段时记录为 UNKNOWN。
- KEGG REST 查询只保存候选、查询方式及状态，保留既有数据库编号，不将首个命中强行写成化合物身份。
- 网络 helper 统一位于 src.tools.shared.runtime_helpers。FBMN 节点保留明确命名的 log2FC 来源、零值和缺失值。
- 注释传播要求网络边端点都存在于节点表，并明确记录并列共识；类别相同才传播。
- MS2LDA 维持暂缓，没有新增公开入口或删除实现。
