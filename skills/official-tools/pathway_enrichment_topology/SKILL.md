---
name: pathway_enrichment_topology
kind: tool_documentation
description: pathway_enrichment_topology 的 B 参数决策参考——MOA 05 通路拓扑（指定单条人类 Reactome SBML 或茶树 KEGG KGML 通路、ChEBI 有向投影图上的归一化无权节点介数中心性、本地定义的 impact）；上游没有「通路拓扑 impact」官方手册，来源为 MOA 本地实现契约 + networkx / Reactome / SBML / KEGG 官方文档 + 方法论文。
tools:
  - pathway_enrichment_topology
---

# pathway_enrichment_topology — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）
> **本入口是 MOA 自有编排**：网络中心性由 networkx 提供 **[官方]**，反应模型由 Reactome 或 KEGG 提供 **[官方]**，但「按命中化合物算 impact」是**本地定义的流程指标**，上游软件没有对应的官方功能或说明书 **[本地]**。术语边界（反应网络 ≠ 谱图分子网络）见 `pathway_enrichment_network`。
> **本文是「Reactome 资源身份 + `manifest_path` schema + 校验顺序」的主责手册**，`pathway_enrichment_network` 指向本文；05 公共输入契约（`feature_id/chebi_id/is_hit`、`annotation_candidates_dir` 的 03+04 语义、`pathway_input_audit.json`、ID 命名空间与各库许可）由 `pathway_enrichment_ora` 主责，本文只写要点。⚠️ 该契约**参数形状不公共**：`ora`/`gsea`/`mummichog` 的候选目录在 `parameters` 字典内（`parameters.annotation_candidates_dir`），**本入口与 `network` 是顶层 `annotation_candidates_dir`**（见 `pathway_enrichment_ora` §3.4 逐入口对照）。

## 1. 谁在算

- 公开入口 `src/mcp_server/registrations/pathway_enrichment.py` 的 `pathway_enrichment_topology_tool` 经 `topology.py` 的 `topology_analysis` 调用 `_reaction_graph.py` 的 `analyze(method="topology")`。
- 后端：**MOA 自有实现（Python/networkx + pandas + 标准库 xml.etree）**，不调任何上游软件进程、不联网。`requires_external_runtime=false` 的真实含义：不计为外部运行时需求，**但图算法依赖 networkx（本机 3.6.1）**，`audit.backend_identity` 记为 `Python networkx <版本>`。**[本地]**
- 可达分支：`method` 由入口固定为 `"topology"`（无选择器）；真正可切的只有 ① `annotation_candidates_dir` 给/不给（落盘连接 03+04 vs 直接喂观测 CSV）；② `provider` 由 `manifest` 决定（`Reactome` SBML 归档 / `KEGG` tea KGML）。**`pathway_relations` 与 `pathway_id_column` 只在 Python API 可见，MCP 不暴露。** **[本地]**

## 2. 参数

**顶层 7 个形参**，其中 `annotation_candidates_dir` 可选，无 `parameters` 嵌套。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `input_dir` | 必填 | 无对应 | 单输入可直接给含 `feature_id/chebi_id/is_hit` 的 CSV，`feature_namespace` 和 `pathway` 可选。目录按 `resolve_result_table(role="annotation")` 选表。双输入改指 03 全量统计。 |
| `output_dir` | 必填 | 无对应 | MCP 要求已存在且非符号链接的目录。不得放在模型文件、清单或 KEGG 交叉引用表所在目录及其子目录。双输入在写出前检查全部主结果与 5 份辅助文件，既有目标或同名链接均报错。 |
| `species` | 必填 | 无对应 | 与清单匹配，忽略大小写与首尾空白。Reactome 只支持 `Homo sapiens`，茶树 KEGG 只支持 `Camellia sinensis`。 |
| `pathway_id` | 必填 | 无对应 | Reactome 使用人类 `Homo sapiens` 和 `R-HSA-` 加正整数，清单若限定通路也须匹配。茶树 KEGG 使用 `Camellia sinensis` 和 `csin` 加五位数字，须与清单一致。每次指定一条通路。 |
| `archive_path` | 必填 | 无对应 | Reactome 为 gzip tar（`extractfile` 读唯一同名 regular member，**不解压落盘**）；KEGG 为单个 KGML。**本检出无 `database_file/`，故资源走这里的顶层参数** |
| `manifest_path` | 必填 | 无对应 | `schema_version=1` JSON，决定 provider 与 release/license/来源，给出 `archive.{path,format,bytes,sha256}`。**与 `archive_path` 同时必填，不是二选一** |
| `annotation_candidates_dir` | `None` | 无对应 | 提供 04 候选后，先验证资源和模型、预检输出，再由 `prepare_graph_input` 写出 `pathway_graph_input.csv` 以及背景、候选、连接表和输入审计。双输入合计 12 份文件。 |

**指标无参数可调**：`nx.betweenness_centrality(G, normalized=True, weight=None, endpoints=False, k=None)` 四项**写死在代码里**（`_reaction_graph.py:504`），恰好与 networkx 文档的默认值一致 **[官方]**；本入口**没有**任何指标/方向/权重可选参数。

## 3. 关键约束与易错点

1. **指标只有一个，且对象是 ChEBI 有向投影图** **[本地]**：`nodes.csv`/`centrality.csv` 的节点是**唯一 exact ChEBI**，边是 **ChEBI→ChEBI**；**不是**物种–反应二部图（那是 `network` 的 `_bipartite`，两者 `nodes.csv`/`edges.csv` 语义完全不同，**字段禁止互抄**）。算法只调用 `nx.betweenness_centrality` 一次，`centrality_definition` 写死为 `directed_unweighted_shortest_path_betweenness_normalized_endpoints_excluded`。**没有**度中心性、紧密度、特征向量/PageRank、Katz、边介数、`betweenness_centrality_subset`、`load_centrality`——不要写成本入口可用输出。归一化除 `(N-1)(N-2)`、`endpoints=False` 是 networkx 对 `normalized=True, endpoints=False` 的官方定义 **[官方]**（有向图按方向分别计数，N = 投影节点数，不含 modifier）。
2. **`impact` 是本地定义、非已发表指标** **[本地]**：`impact` = 唯一已映射命中 ChEBI 的介数中心性之和 ÷ 该通路投影图全部节点介数中心性之和（`impact_definition` 与 `centrality_formula` 已写进 audit）。本轮**未找到**可按题名核实的已发表来源（见 §4）。⇒ 它**不是**「富集显著性」、**不携带 p 值**（`pvalue_computed=false`）、**不是**样本 flux（`flux_inference=false`），**不可跨通路比大小/排名**。三态：分母>0 且有命中 → `status="computed"`；**无命中 → `no_hit` 且 `impact=0.0`**；**分母为 0 → `undefined_impact` 且 `impact=null`**（成因：投影图太稀疏无中间节点，或极小图 `N<3` 使 `(N-1)(N-2)≤0`）。
3. **`species` 不改变任何计算** **[本地]**：它只进非空校验、资源清单的物种比对和产物字符串。`_projection` 与 `betweenness_centrality` 的调用**没有任何 species 参数**。硬编码只认 2 个物种 ⇒ 小鼠/拟南芥等**没有入口**（不是「默认关闭」）。
4. **`reversible="true"` 在历史抽样的 Reactome 归档里计数为 0** **[本地，本轮实测]**：按字节流扫描全部 2,889 个 member / 75,233 个 `<reaction>` 元素，`reversible="true"` 出现 **0 次** ⇒ 代码里「仅 reversible 才加反向边」的分支在该归档中未触发，其他 SBML 和 KGML 资源仍按各自可逆标记处理；投影边就是**单一的模型化方向**。**不得**据此暗示「已证实无逆向通量」或「本入口能区分可逆方向」——SBML 官方明说 `reversible` 是独立布尔标记、供结构分析用 **[官方]**，KEGG KGML 官方更直接写「reversible/irreversible 不必然反映生化性质，只表示图上画的方向」**[官方]**。
5. **单输入目录选表** **[本地]** `resolve_result_table(role="annotation")` 识别 `annotation_candidates.csv` 和 `ANNOTATION_NAMES`。多表歧义须显式指定 CSV。单输入由 `read_table` 一次读取，命名空间中的 `NA`、`NULL` 和前导零原样保留。
6. **双输入的筛选与身份** **[本地]** 03 全量统计和 04 候选以 `feature_namespace`、`feature_id` 联合匹配。命中必须来自上游 `selected`、`significant` 或 `joint_selected` 视图，缺失即报错，禁止从 P 值推断。Reactome 需候选提供明确的 ChEBI。茶树 KEGG 可用配套的唯一 KEGG→ChEBI 映射补齐缺失编号。多义映射不任取，已有编号与交叉引用冲突时报错。只有匹配同一输入、比较、物种、版本、通路和成员集合的 Reactome 拓扑及离线 ORA 结果才可用 `impact_key` 配对。
7. **缺少什么就显式失败，不等于阴性** **[本地]**：4 个资源参数任一为空 → `PathwayResourceUnavailable`（`NotImplementedError` 子类）；归档/manifest 不存在 → `FileNotFoundError`；manifest 非法/provider 不支持/缺字段、`archive.path` 与 `archive_path` 不一致、SHA256 或字节数不符、tar member 缺失/重复/超 64 MiB、SBML 非 L3V1、`model/@id` 不匹配、未知 compartment、未知 species 引用、非正或非 `constant` 的 stoichiometry → `ValueError`；**所有观测 ChEBI 都不在投影图内 → `ValueError("No observed ChEBI identity maps exactly to the selected pathway")`（明确失败，不是空结果）**。资源或模型验证失败时不写入文件。双输入已成功连接但与模型无交集时可能保留输入证据。非法 `pathway_id` 与「格式合法但归档内无该 member」是两类不同 `ValueError`。
8. **清单与校验顺序** **[本地]** `schema_version=1`，先核对 `provider`、通路、物种及非空的 `resource_id/release/license/source_url`。检查 `archive{path,format,bytes,sha256}`。Reactome 的 `format` 为 `gzip-compressed tar`，相对路径按清单目录或项目根目录解析，仅读取匹配的唯一常规 SBML 成员。KEGG 的 `format` 为 `KGML`，清单还须有 `pathway_id` 及 `crossrefs{path,bytes,sha256}`，相对路径按清单目录解析。所有资源须逐个核对路径、大小和 SHA256。若 KGML 的 `entry` 声明了 `reaction`，对应 `reaction/@name` 必须非空，按空白拆分后的每个编号都要在该声明中。
9. **`readiness` 语义** **[本地]**：Reactome 资源清单的 `readiness: "not_ready"` 是**安装期历史字段**，本地代码**原样**写进 `audit.manifest_readiness` 而不改写（消费端实现已存在，运行结果另记 `consumer_validation="validated_selected_SBML_model"`）。看到 `not_ready` **不代表本次运行不可用或未实现**。茶树模型验证成功记为 `validated_selected_KGML_model`。
10. **资源侧两个已实测陷阱** **[本地，8 条通路抽样]**：① 并非每个通路都能解析——`R-HSA-1266738` 因 30 个 `<species>` 不带 `compartment` 属性而 `ValueError`（**资源侧数据问题，非用户输入问题**）；② 中心性可整列为 0（`R-HSA-1474244`：20 节点 16 边、8 个弱连通分量）→ `undefined_impact`；③ **大通路 ≠ 大 ChEBI 图**（`R-HSA-74160` 1,150 反应只落 50 节点/60 边）。此外：`edges.csv` 保留反应笛卡尔积证据（可远大于 `nodes.csv`）；每次调用都重读整个 60.7 MB 归档并列举 2,889 个成员（**无缓存、无批处理入口**，每条通路一次调用）。
11. **落盘与产物** **[本地]**：`prefix="pathway_topology"` → `_result.csv`、`_nodes.csv`（ChEBI 节点）、`_edges.csv`、`_mapping.csv`、`_centrality.csv`（**仅本方法有**）、`_audit.json`、`_summary.txt`；主表与摘要独占创建，图审计在各表写完后独占发布，**不覆盖重跑**。`audit` 含 `flux_inference=false`、`pvalue_computed=false`、`projection_nodes/edges`、`removed_projection_self_loops`、`direction_semantics`。投影规则：compartment 折叠、自环不入图、modifier 不参与、**不移除 currency metabolites**、**stoichiometry 仅作证据不作距离**。
12. **运行前检查** **[本地]** `plan/runtime_capabilities.py` 核对依赖、文件和资源身份，通过后返回 `unknown`。`is_available` 还会加载并验证所选 SBML 或 KGML 模型。

## 4. 未核实

- **[未核实] `impact` 无已发表来源**：本轮内部检索未取得与本公式（命中唯一 ChEBI 中心性占比）一致、可按题名核实的文献（检索命中无关记录已弃用）——**保持「本地定义」标注，不得改写成「没有这样的指标」**。
- **[未核实] Reactome Content Service 官方文档页本轮未抓取**：只取到 download/license/V98 发布页；**不写「官方没有说明」**。
- **[未核实] 全量解析覆盖率**：只抽样 8 条通路（2,889 个 member 仅做了 `reversible` 字节扫描）⇒ 还有多少 member 会在 SBML 解析阶段失败**未核实**。
- **[未核实] `all_species.3.1.sbml.tgz` 内容未核实**：本地未安装、未下载；且 Reactome 分支硬编码 `Homo sapiens`，装它也不会通过物种校验。
- **[未核实] 茶树 KEGG KGML 真实资源**。本手册的 KGML 回归使用合成模型、交叉引用表与配套清单。
- **[未核实] 本检出 `database_file/` 缺失的成因未核实**（只确认目录不存在；`resource_manifest.json` 亦不在本树，兄弟检出 `MOA_LX_TST/database_file/` 存在）。
- **[未核实] `readiness: "not_ready"` 与「消费端已实现且已验证 Glycolysis」是否应同步**：只确认两者并存，未核实应否更新清单。
- **[未核实] networkx 3.6.1→3.7 的源码级差异**：仅据官方文档两版函数页逐行 diff + 本地 `inspect.signature`（参数与默认值无变化），未比对 GitHub 源码。
- **[未核实] 真实样本数据未执行**（纪律禁止真实分析）：规模、耗时、产物大小为归档只读抽样与小图实测，非真实生物学数据验证。

## 5. 主要来源

- [官方] NetworkX · `betweenness_centrality`（**3.7** 与 **3.6.1** 两版页；`normalized`/`weight`/`endpoints`/`k` 参数段与 Notes 的归一化分母、Brandes 算法引文）<https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.centrality.betweenness_centrality.html>、<https://networkx.org/documentation/networkx-3.6.1/reference/algorithms/generated/networkx.algorithms.centrality.betweenness_centrality.html>；Centrality 索引页；PyPI `networkx`（latest 3.7，本机 3.6.1）—— 访问 2026-12-18
- [官方] Reactome · **Download**（SBML level 3 v1 导出链接）<https://reactome.org/download-data>；**V98 Released**（16,503 human reactions / 2,889 pathways，2026-10-21）<https://reactome.org/about/news/299-version-98-released>；**License Agreement**（数据 CC0，1(c)）<https://reactome.org/license/>—— 访问 2026-12-18
- [官方] SBML · **Level 3 Version 1 Core, Release 3（2019-03-29）** PDF（`reversible` 是独立布尔标记供结构分析；`stoichiometry` 缺失表示未知）<https://sbml.org/specifications/sbml-level-3/version-1/core/sbml-level-3-version-1-core-release-3.pdf>；SBML Specifications 索引（L3V2 已是最新，本地只收 L3V1）<https://sbml.org/documents/specifications/>—— 访问 2026-12-18
- [官方] KEGG · **KGML Document**（`reaction/@type` 不等于生化性质；`relation` 与 `reaction` 分列）<https://www.kegg.jp/kegg/xml/docs/>；KEGG API Manual <https://www.kegg.jp/kegg/rest/keggapi.html>—— 访问 2026-12-18（KGML 极性仅支撑同族分支的语义）
- [论文] 算法/库与方法学题录：Brandes U 2001, *J Math Sociol* 25(2):163-177, **10.1080/0022250X.2001.9990249**（networkx Notes 引用的介数算法出处）；Gillespie M, et al. 2022, *Nucleic Acids Res* 50(D1):D687-D692, **10.1093/nar/gkab1028**（Reactome 库论文，PMID 34788843）；Kanehisa M, et al. 2017, *Nucleic Acids Res* 45(D1):D353-D361, **10.1093/nar/gkw1092**（KEGG 库论文，PMID 27899662）；Barabási & Oltvai 2004, *Nat Rev Genet* 5(2):101-113, **10.1038/nrg1272**；Lee D-S, et al. 2008, *PNAS* 105(29):9880-9885, **10.1073/pnas.0802208105**；Freeman L C 1977 *Sociometry* 40(1):35-41 / 2001 *Social Networks* 23:147-150（**仅题录，未取全文**）。**引文边界**：以上均**不是**本地这套 `impact` 公式的方法学出处，其研究设置与默认值不构成新任务的科学选择。
- [本地] `src/tools/pathway_enrichment/{topology.py, _reaction_graph.py, _input_evidence.py, _pathway_views.py}`、`src/mcp_server/registrations/pathway_enrichment.py`、`src/result_tables.py`、`src/tool_catalog.json`、`plan/runtime_capabilities.py`、外置 `test_batch16_graph.py`。历史抽样记录和文献见同目录 `evidence.md`。
