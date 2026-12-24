---
name: pathway_enrichment_network
kind: tool_documentation
description: pathway_enrichment_network 的 B 参数决策参考——MOA 05 通路反应网络（固定 Reactome SBML / 茶树 KEGG KGML 的 species↔reaction 有向二部图 + 精确 ChEBI 映射，不算中心性/impact/p 值、不写图文件）；上游没有「通路网络」官方手册，来源为 MOA 本地实现契约 + networkx / SBML / JSBML / Reactome / KEGG 官方文档 + 方法论文。
tools:
  - pathway_enrichment_network
---

# pathway_enrichment_network — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）
> **本入口是 MOA 自有编排**：二部图与投影由本包构造，networkx 只提供图容器（`DiGraph`/`add_edge`/`add_nodes_from`）**[官方]**；反应模型由 Reactome / KEGG 提供 **[官方]**；本入口**没有任何上游可执行程序**（`external_runtime: not_required`、`requires_external_runtime=false`）。
> **本文主责**：「反应网络 vs 谱图分子网络」边界表（§3）。Reactome 资源身份 / `manifest_path` schema / 校验顺序由 `pathway_enrichment_topology` 主责；05 公共输入契约（`feature_id/chebi_id/is_hit`、`annotation_candidates_dir` 的 03+04 语义、`pathway_input_audit.json`、ID 命名空间与各库许可）由 `pathway_enrichment_ora` 主责——本文只写要点并指向。⚠️ 该契约**参数形状不公共**：`ora`/`gsea`/`mummichog` 的候选目录在 `parameters` 字典内（`parameters.annotation_candidates_dir`），**本入口与 `topology` 是顶层 `annotation_candidates_dir`**（与 `archive_path`/`manifest_path`/`pathway_id`/`species` 同级；见 `pathway_enrichment_ora` §3.4 逐入口对照）。

## 1. 谁在算

- 公开入口 `src/mcp_server/registrations/pathway_enrichment.py` 的 `pathway_enrichment_network_tool` 经 `network.py` 的 `network_analysis` 调用 `_reaction_graph.py` 的 `analyze(method="network")`。**[本地]**
- 后端：**MOA 自有实现（Python/networkx + pandas + 标准库 tarfile/xml.etree）**；不调上游进程、不联网。`audit.backend_identity` = `Python networkx <版本>`（本机 **3.6.1**）。 **[本地]**
- `manifest` 指定人类 Reactome SBML 或茶树 KEGG KGML，`annotation_candidates_dir` 决定是否连接 03 与 04。Python 入口另接受 `pathway_relations` 作为 `archive_path` 的别名。`pathway_id_column` 仅拓扑 Python 入口支持。**[本地]**
- **与 `pathway_enrichment_topology` 的分工（勿混）**：本入口**不计算中心性、不计算 impact、不计算富集 p 值** —— audit 写 `pvalue_computed: false`、`centrality_definition: null`、`impact: null`、`impact_status="not_computed_by_network_method"`、`flux_inference: false`；`nx.betweenness_centrality` **只存在于 topology 分支**。`topology` 出 `nodes/edges/centrality`（唯一 exact ChEBI 投影图），本入口出 `nodes/edges`（species↔reaction 二部图）—— **两张表的列语义完全不同，字段禁止互抄**。要指标请用 `pathway_enrichment_topology`；要显著性请用 `pathway_enrichment_ora`/`gsea`。 **[本地]**

## 2. 参数

**顶层 7 个形参**，其中 `annotation_candidates_dir` 可选，无 `parameters` 嵌套。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `input_dir` | 必填 | 无对应 | **单输入**：一条 `.csv` 路径（须含 `feature_id`/`chebi_id`/`is_hit`，`feature_namespace`/`pathway` 可选），或**目录**时按 `resolve_result_table(role="annotation")` 只认约定名（自造 CSV 放目录里 `FileNotFoundError`）。**双输入**（给了 `annotation_candidates_dir`）：改指 03 全量统计目录，须命中 `FULL_STATISTICS_NAMES`。**非 CSV 输入 `ValueError("Graph methods require an explicit observed CSV table")`** |
| `output_dir` | 必填 | 无对应 | MCP 要求已存在且非符号链接的目录。不得放在模型文件、清单或 KEGG 交叉引用表所在目录及其子目录。双输入在写出前检查全部主结果与 5 份辅助文件，既有目标或同名链接均报错。 |
| `species` | 必填 | 无对应 | **不是标签：是严格开关**（只做资源物种校验，**不参与任何图计算**）。Reactome 分支要求 `species` 与 `manifest.species` 双向相等**且**都等于 `Homo sapiens`（`_reaction_graph.py:300-301`）；KGML 分支两者都必须等于 `camellia sinensis`（`:193-194`）。大小写/首尾空白不敏感，其它物种一律 `ValueError` |
| `pathway_id` | 必填 | 无对应 | Reactome 使用人类 `Homo sapiens` 和 `R-HSA-` 加正整数，清单若限定通路也须匹配。茶树 KEGG 使用 `Camellia sinensis` 和 `csin` 加五位数字，须与清单一致。一次只能指定一条通路。观测表若有 `pathway`，各行均须与所选通路一致。 |
| `archive_path` | 必填 | 无对应 | Reactome 为 gzip tar，仅读取唯一匹配的常规 SBML 成员（≤64 MiB）。KEGG 为单个 KGML 文件。清单中相对路径按清单目录解析，Reactome 另允许相对项目根目录。 |
| `manifest_path` | 必填 | 无对应 | `schema_version=1`，`provider`、`species`、`resource_id`、`release`、`license`、`source_url` 与 `archive{path,format,bytes,sha256}` 均须明确。KEGG 另需 `pathway_id` 和 `crossrefs{path,bytes,sha256}`。检查实际文件大小与摘要。 |
| `annotation_candidates_dir` | `None` | 无对应 | 双输入时先验证资源和模型、预检输出，再由 `prepare_graph_input` 生成 `pathway_graph_input.csv`。一并保存 `pathway_statistics_background.csv`、`pathway_annotation_candidates.csv`、`pathway_statistics_annotation_join.csv` 和 `pathway_input_audit.json`，合计 11 份。 |

**伪参数**：`pathway_relations` 是 `archive_path` 的 Python API 别名（MCP 不可达，冲突报 `ValueError("conflicting archive_path and pathway_relations")`）；任何未知关键字 → `TypeError("unknown network parameters: …")`，**不静默忽略**。 **[本地]**

**本入口不开放**：任何阈值/权重/方向/中心性/impact 参数（代码里**没有**，不是默认隐藏）；`method` 选择器；`pvalue_cutoff`、`local_compound_key_tsv`、`local_kegg_cross_tsv`（`prepare_graph_input` 未转发这三项）。 **[本地]**

## 3. 关键约束与易错点

1. **网络结果** **[本地]** 包括 `pathway_network_result.csv`、`pathway_network_nodes.csv`、`pathway_network_edges.csv`、`pathway_network_mapping.csv`、`pathway_network_audit.json`、`pathway_network_summary.txt` 六份。节点和边为 CSV 表，不生成 GraphML 或图片。
2. **「反应网络 vs 谱图分子网络」边界表（本文主责，`identification_gnps` 引用）** **[本地]**：

| 维度 | 本入口 `pathway_enrichment_network`（05，`stage=enrichment_analysis`） | `identification_gnps` 的 `classical_network`/`fbmn` 路由（04，`stage=library_matching`，legacy 名 `molecular_networking_gnps`/`_fbmn`） |
|---|---|---|
| 图的语义来源 | 固定 Reactome SBML / 茶树 KGML 的**反应关系** | MS² 谱图**相似度**（余弦、匹配峰数） |
| 输入物 | 观测 CSV（`feature_id`/`chebi_id`/`is_hit`） 或 03 全量统计与 04 注释候选 | **MGF**（`input_mgf`，`fbmn` 另加定量特征表） |
| 节点 | `species:` 和 `reaction:` 两类。`model_id` 保存 SBML 原始物种或反应编号，KGML 保存对应条目编号 | 特征/母离子（`feature_id`/`precursor_mz`/`rt`） |
| 边 | 无权重；`role` ∈ `{reactant,product,modifier,reverse_product,reverse_reactant}` + `stoichiometry` 证据 | `cosine`、`matched_peaks`、`delta_ppm` |
| **GraphML** | **无**（只有 CSV 平表） | **有** —— `molecular_network.graphml`（`_gnps.py:1100-1101` `nx.write_graphml`）/`fbmn_network.graphml`（`_molecular_networking.py:797,806`）/`enhanced_network.graphml` |
| 产物前缀 | `pathway_network_*` | `network_edges.csv`/`network_nodes.csv`/`network_clusters.csv`（`fbmn_*` 变体） |

⇒ 两模块产物**不可互换、列名禁止互抄**（不要把 `cosine`/`matched_peaks` 写进本入口手册，反之亦然）。谱图侧细节见 `identification_gnps`。
3. **两种资源的反应投影规则** **[本地]**
   - **Reactome SBML**：唯一 `bqbiol:is` ChEBI 一节点；**compartment 折叠**；每个反应对 `reactant × product` 全对；**仅 `reversible=true`** 加反向对；自环移除；平行反应证据保留在 CSV、中心度（仅 topology）用简单有向图；**modifier / complex / 只 `hasPart` 的身份不产生投影代谢物边**；**不移除 currency metabolites**；**stoichiometry 是证据不是最短路距离**（audit `projection` 逐字）。`hasPart` **永不**当精确身份；`mapping_status` 三选一 `exact_bqbiol_is`/`hasPart_only`/`no_exact_chebi`；只识别 `identifiers.org/chebi:…` 与 `ebi.ac.uk/chebi/…` 两域，其余 URI `ValueError`。 [官方] SBML §6.3–6.5 Table 8 + JSBML `BQB_IS`/`BQB_HAS_PART` 定义支撑该身份区分。
   - **茶树 KEGG KGML**（`species="Camellia sinensis"` + `pathway_id="csinNNNNN"`）：只取 `entry[@type=="compound"]`（`name` 须单个 `cpd:C\d{5}`），ChEBI 经 `crossrefs`（无表头 `cpd:CXXXXX<TAB>chebi:数字`）解析，**多义保留为歧义**（`ambiguous_kegg_chebi_crossref`，不任取第一项）；**只用 `reaction` 的 `substrate`/`product`，`relation` 不算代谢反应**（`ignored_relation_count`）；**仅 `reversible` 加反向边**；**无区室**、`stoichiometry=None`（audit `stoichiometry_basis="not encoded by KGML; not inferred"`）。若 KGML 的 `entry` 声明了 `reaction`，对应 `reaction/@name` 必须非空，按空白拆分后的每个编号都要在该声明中。
   - 允许剥离**唯一**官方 DTD 声明（`https://www.kegg.jp/kegg/xml/KGML_v0.7.2_.dtd`）；其它 `DOCTYPE`/`ENTITY` → `ValueError`（SBML 侧**一律拒绝** `DOCTYPE`/`ENTITY`，XML/tar/member 各 ≤64 MiB）。
4. **输入契约（要点，主责 `pathway_enrichment_ora`）** **[本地]**：观测 CSV 必须含 `feature_id`/`chebi_id`/`is_hit` 且至少一行；`chebi_id` 只接受 `CHEBI:n`/`n`（**不按名称/SMILES/质量猜测**）；`is_hit` 只接受 `true/false/1/0`（`yes` → `ValueError`）；同 `(namespace, feature_id)` 身份或命中冲突 → `ValueError`；多个离子指向同一 ChEBI **只计一次**；合法但不在模型的 → `mapping_status="outside_pathway"`；**全部未映射 → `ValueError`（不是空结果）**。`background_scope="all caller-supplied observed rows; completeness is a caller obligation"` ⇒ **输入集合完整性是调用方义务**。单输入由 `read_table` 一次读取，命名空间中的 `NA`、`NULL` 和前导零原样保留。
5. **双输入的筛选与身份** **[本地]** 03 全量统计和 04 候选以 `feature_namespace`、`feature_id` 联合匹配。命中必须来自上游 `selected`、`significant` 或 `joint_selected` 视图，缺失即报错，禁止从 P 值推断。Reactome 需候选提供明确的 ChEBI。茶树 KEGG 可用配套的唯一 KEGG→ChEBI 映射补齐缺失编号。多义映射不任取，已有编号与交叉引用冲突时报错。只有明确映射的观测项进入图计算。完整背景与候选保留在辅助表中。
6. **缺资源显式失败，不等于阴性结果** **[本地]**：4 个资源参数任一为空 → `PathwayResourceUnavailable`（`NotImplementedError` 子类，消息 `缺少显式反应资源参数: <名>`）；归档/manifest 不存在 → `FileNotFoundError`；provider/字段/format/`archive.path` 不一致/SHA256/bytes/member 缺失重复/SBML 非 L3V1 或 `model/@id` 不匹配/stoichiometry 非正或非 `constant` → `ValueError`；非法 `pathway_id` 与「格式合法但归档内无该 member」（`Requested pathway member missing or duplicated in SBML archive`）是**两类不同** `ValueError`。**以上全部在写任何产物之前失败**。
7. **本地比 SBML 规范更严的一条** **[本地 vs 官方]**：`speciesReference` 的 `stoichiometry` **必须**是有限正数且 `constant ∈ {true,1}`（`_reaction_graph.py:156-163`）；SBML L3V1 Core §4.11.3 里 `stoichiometry` 是 **optional**（缺失表示 unknown）且 `constant="false"` 合法 ⇒ 部分规范合法模型会被拒。**`reversible` 必填**与规范一致（§4.11.2）。
8. **二部图语义** **[本地，本轮实测]**：`nodes` 两类 `species:`（`node_type="species"`，可能 `chebi_id=""`/`hasPart_only`）与 `reaction:`（`mapping_status="reaction_not_compound"`，`chebi_id=""`）；边方向 `reactant` 为 `species→reaction`、`product` 为 `reaction→species`、`modifier` 为 `species→reaction`（**不产生反向边**）；`reversible=true` 时非 modifier 边再补一条反向边（`role` 变 `reverse_product`/`reverse_reactant`）。**没有** `flux`/`pvalue`/`degree`/`centrality` 列。
9. **运行前检查** **[本地]** `plan/runtime_capabilities.py` 只核对依赖、资源身份及文件，未执行模型解析。身份验证通过仍为 `unknown`。`is_available` 会加载并验证所选模型。
10. **MCP 交接** **[本地]** `files_written` 仅包含本次新增文件。主结果和图审计必需，双输入还要求输入审计。`summaries` 含已校验的审计对象和可选文本摘要（最多 3000 字符），`primary_artifact` 指向主结果表。

## 4. 未核实

- **[未核实] networkx 3.6.1 版本化页：调查报告的 404 结论本轮不复现。** 建设阶段直接访问 `https://networkx.org/documentation/networkx-3.6.1/reference/algorithms/generated/networkx.algorithms.centrality.betweenness_centrality.html` 返回 **HTTP 200**（标题 `betweenness_centrality — NetworkX 3.6.1 documentation`；签名 `(G, k=None, normalized=True, weight=None, endpoints=False, seed=None)` 与 stable 3.7 页同型；`readwrite/index.html`、`classes/digraph.html`、`write_graphml` 三页同法 200）。⇒ **只登记差异，不改写调查报告**；本文引用的 networkx 语义仍以 **3.7 stable 页**为主、与本机 3.6.1 交叉核对。
- **[未核实] Reactome v98 ↔ `homo_sapiens.3.1.sbml.tgz` 的官方对应**：`download.reactome.org/98/` 与 `reactome.org/release-calendar` 在调查阶段分别 **403/404**；本轮**未重新联网**，只有兄弟检出清单的自述（`release: "98"`、`source_url: https://download.reactome.org/98/homo_sapiens.3.1.sbml.tgz`）。「3.1」这个导出格式版本号的官方定义同样**未核实**（`3.1` 不是 SBML 的 level/version）。
- **[未核实] 本机无资源包**：本检出 `database_file/` **不存在**；本轮**未下载、未执行真实分析**；真实 Glycolysis 模型计数（59 species/23 reactions/32 精确 ChEBI/30 投影节点）只来自测试断言（`tests/test_b_pathway_graph.py:236-241`），**无法复跑**。亦可参照 `pathway_enrichment_topology` 手册「资源侧抽样陷阱」（非每个通路都能解析、`R-HSA-1266738` 缺 compartment、`reversible="true"` 在该归档中 0 次）——本入口**未**独立复核这些抽样。
- **[未核实] 兄弟检出资源在本检出不可用**：用 `MOA_LX_TST/database_file/…` 的绝对路径调 `validate_resource_identity` → `ValueError: Explicit archive path disagrees with resource manifest`（manifest 里 `archive.path` 相对路径按**本检出** `REPOSITORY` 解析，`outputspace/...` 之外的落盘位置对不上）；`is_available` 随之 `False`。**这是布局耦合，不是用户输入错误**，但把资源拷进本检出后是否同样失败**本轮未实测**（纪律禁止下载/安装资源）。
- **[未核实] `pathway_input_audit.json` 33 个键的逐字段语义**只取自调查报告与 `_input_evidence.py` 局部读码，未逐字段追溯；双输入整条链路**未在真实 03+04 产物上运行**。

## 5. 主要来源

- [官方] NetworkX：算法/类/读写页（stable **3.7**，访问 2026-12-18）`betweenness_centrality` <https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.centrality.betweenness_centrality.html>（`normalized`/`weight`/`endpoints`/`k` 参数段与 Notes 归一化分母 `N(N-1)`（有向）`N(N-1)/2`（无向）、`N=n-1` 当端点排除、Brandes 2001 引文）、`DiGraph` 类页、`add_nodes_from`、`add_edge`（节点自动加入、重复边更新）、Reading and writing graphs 索引（本轮据此确认本入口**未使用**其中任何写图格式）、`write_graphml`/`write_gml`（对照 `molecular_networking_*`）；**版本化 3.6.1 页**（本轮 200，见 §4）。
- [官方] SBML · **Level 3 Version 1 Core, Release 3（2019-03-29）** PDF <https://sbml.org/specifications/sbml-level-3/version-1/core/sbml-level-3-version-1-core-release-3.pdf>（§4.11.2 `reversible` 必填；§4.11.3 `stoichiometry` **optional**、`constant` 必填；§6.3–6.5 与 **Table 8** MIRIAM 注释与 `bqbiol:is`/`bqbiol:hasPart` 语义）；JSBML `CVTerm.Qualifier` <https://sbml.org/jsbml/files/doc/api/1.5/org/sbml/jsbml/CVTerm.Qualifier.html>（`BQB_IS` = 身份、`BQB_HAS_PART` = 包含，逐字支撑「`is` 精确 / `hasPart` 非精确」）——**本轮未重新取件**，段落沿用调查报告 S9/S10 取证（`scripts/pathway_enrichment_network/sbml_l3v1r3.pdf`、`jsbml_cvterm.html`）。
- [官方] Reactome **Download** <https://reactome.org/download-data>（SBML 导出为 **human reactions in SBML (level 3, v1)** 与 all-species 两个 tarball 链接）、**License Agreement** <https://reactome.org/license/>（1(c) 数据与派生数据 **CC0**）—— 访问 2026-12-18（沿用调查报告 S11/S12 取证）。
- [论文] Gillespie M, et al. 2022, *Nucleic Acids Res* **50**(D1):D687-D692, **10.1093/nar/gkab1028**（Reactome 库论文）；Kanehisa M, et al. 2017, *Nucleic Acids Res* **45**(D1):D353-D361, **10.1093/nar/gkw1092**（KEGG 库论文）；Brandes U 2001, *J Math Sociol* **25**(2):163-177, **10.1080/0022250X.2001.9990249**（介数算法出处；**本入口不直接调用**，networkx Notes 引它）；**题录均经 Crossref 核对**，`Freeman L C 2001, Social Networks 23:147-150` **只据题录、未取全文**。
- [本地] `src/tools/pathway_enrichment/{network.py, _reaction_graph.py, _input_evidence.py}`、`src/mcp_server/registrations/pathway_enrichment.py`、`src/table_contracts.py`、`src/tool_catalog.json`、`plan/runtime_capabilities.py`、外置 `test_batch16_graph.py`。历史探针：`outputspace/20261218_111029_634698/scripts/pathway_enrichment_network_doc/probe_doc_facts.py`（合成 fixture 1 反应 2 物种 1 可逆；产物 6 文件、无图文件、audit 47 键、重跑 `FileExistsError`）与调查报告 `scripts/pathway_enrichment_network/`（12 条一手来源 + 3 条题录）。
- 完整题录、行号定位、逐条未核实原因与对调查报告的核对差异见同目录 `evidence.md`。
