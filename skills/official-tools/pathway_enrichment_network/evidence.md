# `pathway_enrichment_network` — 证据、定位与逐条未核实原因

配套手册：同目录 `SKILL.md`（**B 不读本文件**：`plan/knowledge_service.py::load_skill_for_tool` 只按精确工具名读 `SKILL.md`）。
调查素材：`outputspace/20261218_111029_634698/reports/28_pathway_enrichment_network.md`（653 行，已复核）、
同目录 `复核记录.md` 的「28 · pathway_enrichment_network」一节、`建设口径卡.md` §四/§五。
建设阶段复核：本文与 `SKILL.md` 的事实**本轮重新读码**确认（§0 逐条）；联网沿用调查阶段取证件
`scripts/pathway_enrichment_network/`（访问日期 2026-12-18，12 条一手来源 + 3 条题录），**本轮新增 1 次只读联网复核**（§4 的 networkx 3.6.1 版本化页，HTTP 200，与调查报告的 404 结论不同）。
权限：本轮只写本目录两个文件；未改任何项目代码/配置/catalog/测试，未提交 Git，未调用真实模型 API，**未执行真实分析、未下载任何资源包**。
本轮落盘脚本：`scripts/pathway_enrichment_network_doc/probe_doc_facts.py` + `probe_doc_facts.json`（合成 fixture）。

---

## 0. 本轮重新核实的代码/目录事实（独立核对，不直接引用报告）

| 断言 | 本轮核对方式 | 结果 |
|---|---|---|
| 实现 `network.py::network_analysis` → `_reaction_graph.py::analyze` | `method="network"`，双输入准备和模型加载收拢在 `analyze` | 一致 |
| 注册 `registrations/pathway_enrichment.py:145-166`，7 个顶层形参、无 `parameters` 嵌套 | 实读该段；`tests/test_b_graph_registration.py` 断言 `required == {input_dir, output_dir, species, pathway_id, archive_path, manifest_path}` | 一致 |
| 不计算中心性、impact 或 P 值 | `_reaction_graph.py::analyze` 网络分支设 `pvalue_computed=false`、`centrality_definition=null`、`impact=null`、`impact_status="not_computed_by_network_method"` | 一致 |
| **`betweenness_centrality` 只在 topology 分支** | 实读 `_reaction_graph.py:503-504`（位于 `if method == "topology":` 内）；`network` 走 `else` 分支出 `_bipartite` | 一致 |
| **本入口不写任何图文件** | 全 `src/tools/pathway_enrichment/` grep `graphml`/`write_gml`/`nx.write`/`node_link`/`json_graph`/`edgelist` → **零命中**；本轮实测产物清单**无任何图/图片文件** | 一致（**主代理已复核**） |
| 写 GraphML 的是 `molecular_networking_*` | `_gnps.py:1100-1101`（`nx.write_graphml(G, "molecular_network.graphml")`，本轮计数 1）、`_molecular_networking.py:797,806`（`fbmn_network.graphml`）与 `:3094-3095`（`enhanced_network.graphml`），本轮计数 2 | 一致 |
| 两种固定资源 | `src/tool_catalog.json` 和 `plan/runtime_capabilities.py::inspect_resources` 均列出人类 Reactome SBML 与茶树 KEGG KGML。`validate_resource_identity` 分别检查人类 R-HSA 编号与茶树 csin 编号 | 已同步 |
| KGML 分支 `species` 须 `camellia sinensis` | 实读 `_reaction_graph.py:193-196`（`species` 与 `manifest.species` 都须 casefold 等于 `camellia sinensis`，且 `pathway_id` 匹配 `csin\d{5}` 并等于 manifest） | 一致 |
| KGML 反应来源 | `_load_kegg_model` 校验已声明的 `entry/@reaction` 与 `reaction/@name`。只用 substrate / product 连边，排除 relation，不推断计量系数 | 一致 |
| 模型路径 | `validate_resource_identity` 与 `_kegg_resource` 核对清单的 `archive.path` 和显式资源路径。相对路径按清单目录解析，Reactome 也可按项目根目录解析 | 一致 |
| 写出保护 | `analyze` 校验资源目录，双输入在连接前检查所有主表和辅助文件。主结果独占创建，最后发布图审计 | 外置 `test_batch16_graph.py` |
| 单输入 CSV | `_observations` 通过 `read_table` 一次读取 `feature_id/chebi_id/is_hit` 和可选 `feature_namespace`。保留文本 `NA`、`NULL` 及前导零 | 外置 `test_batch16_graph.py` |
| 双输入 | `prepare_graph_input` 要求 03、04 按 `feature_namespace` 与 `feature_id` 连接。筛选来自 `selected`、`significant` 或 `joint_selected` 视图，缺失即报错 | 一致 |
| 双输入额外文件 | 在 `_input_evidence.py` 生成背景、候选、连接表、输入审计和 `pathway_graph_input.csv` | 6 份主产物加 5 份辅助产物 |
| 文本摘要 | `_reaction_graph.py::analyze` 的 `summary_fields` 有 13 项。审计字段随资源变化 | 一致 |
| 本检出无 `database_file/` | `ls -d <repo_root>/database_file` → **No such file or directory**；兄弟检出 `<user_home>/MOA_LX_TST/database_file/` 存在（含 `pathways/reactome/v98/topology/homo_sapiens.3.1.sbml.range-assembled.tgz` 与 `resource_manifest.json`） | 一致 |
| 本机 networkx 版本 | `<moa env python>`（`<conda_env>/moa/bin/python`）实测 **networkx 3.6.1**、pandas 3.1.2、numpy 2.4.6；audit `backend_identity` 实测 `Python networkx 3.6.1` | 一致 |
| 相关入口 | `pathway_enrichment_topology` 的手册列资源身份与清单要求，`pathway_enrichment_ora` 的手册列 05 公共输入契约 | 一致 |

### 0.1 产物清单（行数来自历史合成 SBML 探针，列按当前代码列出）

| 文件名 | 历史行数 | 当前列与审计字段 |
|---|---|---|
| `pathway_network_result.csv` | 1 | `role, method, status, species, pathway_id, release, centrality_definition, impact, impact_status, input_unique_features, input_unique_compounds, mapped_unique_compounds, mapping_coverage, hit_unique_compounds, hit_mapped_compounds, archive_sha256, member_sha256` |
| `pathway_network_nodes.csv` | 3 | `node_id, node_type, model_id, name, compartment, chebi_id, mapping_status, exact_identity_uris, has_part_chebi, reversible, resource_id, release, pathway_id, archive_sha256, member_sha256` |
| `pathway_network_edges.csv` | 4 | `source, target, role, reaction_id, species_id, reference_id, stoichiometry, sbo_term, reversible, resource_id, release, pathway_id, archive_sha256, member_sha256` |
| `pathway_network_mapping.csv` | 2 | `feature_id, feature_namespace, chebi_id, is_hit, mapping_status, model_species_ids, resource_id, release, pathway_id, archive_sha256, member_sha256` |
| `pathway_network_audit.json` | — | **47 键**（实测）；`flux_inference=false`、`pvalue_computed=false`、`centrality_definition=null`、`impact=null`、`impact_status="not_computed_by_network_method"`、`role="pathway_network"`、`method="Reactome SBML directed reaction network"`、`execution_kind="real"` |
| `pathway_network_summary.txt` | 13 | `summary_fields` 每项一行，共 13 项 |

实测 `edge_roles` = `{product, reactant, reverse_product, reverse_reactant}`（1 可逆反应产生 2 条反向边）；`node_type` = `{species, reaction}`；节点 `mapping_status` = `{exact_bqbiol_is, reaction_not_compound}`；**`any_graph_file = []`**。

---

## 1. 来源清单（四类逐条标注）

### 1.1 [官方] — NetworkX

| # | 页 | 版本 | URL | 定位 |
|---|---|---|---|---|
| O1 | `betweenness_centrality` | **3.7**（文档站 stable） | <https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.centrality.betweenness_centrality.html> | 参数 `k`/`normalized`/`weight`/`endpoints`/`seed`；Notes：有向图按方向分别计数，归一化分母 `N(N-1)`（有向）`N(N-1)/2`（无向），`N=n` 含端点、`n-1` 不含端点；References[1] = Brandes 2001。**本入口不调用**，只作文档一致性/同族参照 |
| O2 | `DiGraph` 类页 | 3.7 | <https://networkx.org/documentation/stable/reference/classes/digraph.html> | "Add one edge" 段：节点自动加入、重复边更新不报错 → 对应 `_projection` 的 `add_edge` |
| O3 | `DiGraph.add_nodes_from` / `add_edge` | 3.7 | <https://networkx.org/documentation/stable/reference/classes/generated/networkx.DiGraph.add_nodes_from.html> / <…/add_edge.html> | `nodes_for_adding` 可迭代；`attr` 关键字；迭代期改图 `RuntimeError`；"nodes u and v will be automatically added" |
| O4 | Reading and writing graphs 索引 | 3.7 | <https://networkx.org/documentation/stable/reference/readwrite/index.html> | 索引列出全部可用写图格式（Adjacency List / DOT / Edge List / GEXF / GML / **GraphML** / JSON / LEDA / Pajek / SparseGraph6 / Matrix Market / Network Text）→ 用来证明「本入口**未使用**其中任何一种」 |
| O5 | `write_graphml` / `write_gml` | 3.7 | <https://networkx.org/documentation/stable/reference/readwrite/generated/networkx.readwrite.graphml.write_graphml.html>（及 gml） | **对照页**：`molecular_networking_gnps` 用 `write_graphml`，本入口不用 |
| O6 | networkx 3.6 release notes | 3.6 | <https://networkx.org/documentation/stable/release/release_3.6.html> | 页内导航显示 3.6.1 为 3.6 补丁版；"API Changes" 段未见上述 API 变更 |
| O7 | **版本化 3.6.1 页（本轮新增）** | **3.6.1** | <https://networkx.org/documentation/networkx-3.6.1/reference/algorithms/generated/networkx.algorithms.centrality.betweenness_centrality.html> 等 4 页 | **本轮直取 HTTP 200**；标题 `betweenness_centrality — NetworkX 3.6.1 documentation`；签名 `betweenness_centrality(G, k=None, normalized=True, weight=None, endpoints=False, seed=None)`；Notes 与 3.7 页同段（归一化分母同）。另 `readwrite/index.html`、`classes/digraph.html`、`write_graphml` 同法 200。⇒ **与调查报告的「3.6.1/3.6 版本化路径 404」不同，见 §3 更正 1**；URL 布局为 `/documentation/networkx-<ver>/…`（调查报告试的是 `/documentation/3.6.1/…`） |

### 1.2 [官方] — SBML / JSBML（文件格式与注释语义）

| # | 资料 | 版本/日期 | URL | 定位 |
|---|---|---|---|---|
| O8 | *SBML Level 3 Version 1 Core*, **Release 3**（2019-03-29）PDF | Hucka M 等 | <https://sbml.org/specifications/sbml-level-3/version-1/core/sbml-level-3-version-1-core-release-3.pdf> | §4.11.2 `reversible` 必填布尔、双向含义；§4.11.3 `stoichiometry` **optional**、缺失=unknown/外部来源、`constant` 必填；§6.3 MIRIAM 注释结构（`rdf:RDF`→`rdf:Description rdf:about="#metaid"`→qualifier→`rdf:Bag`→`rdf:li rdf:resource`，并要求元对象带 `metaid`）；§6.4 `rdf:resource` 须 MIRIAM URI；§6.5 + **Table 8**（`bqbiol:is`/`bqbiol:hasPart` 语义） |
| O9 | JSBML `CVTerm.Qualifier` API 页 | 1.5 | <https://sbml.org/jsbml/files/doc/api/1.5/org/sbml/jsbml/CVTerm.Qualifier.html> | `BQB_IS`：「the biological entity … has identity with the subject」；`BQB_HAS_PART`：「**includes** the subject … either physically or logically」→ 逐字支撑本地「`is` = 精确身份 / `hasPart` ≠ 精确身份」 |

### 1.3 [官方] — Reactome（固定资源来源与许可）

| # | 资料 | 版本 | URL | 定位 |
|---|---|---|---|---|
| O10 | Reactome **Download** 页 | 页面实时 | <https://reactome.org/download-data> | SBML 段两个链接：`Human reactions` → `https://download.reactome.org/version/homo_sapiens.3.1.sbml.tgz`、`All Species reactions` → `…/all_species.3.1.sbml.tgz`（均标 SBML）；正文写「has continuously supported the major open-data standards, including BioPAX, PSI-MITAB, **SBML** and SBGN」 |
| O11 | Reactome **License Agreement** 页 | 页面实时 | <https://reactome.org/license/> | §1(c)：数据库数据**及由其派生的文件**为 **CC0**；§1(a) 插图 CC BY 4.0；§1(b) 软件 Apache 2.0 |

> 兄弟检出（只读）清单自述（**不是**官方核实）：`MOA_LX_TST/database_file/pathways/reactome/v98/topology/resource_manifest.json` 含 `schema_version:1`、`provider:"Reactome"`、`release:"98"`、`species:"Homo sapiens"`、`source_url:"https://download.reactome.org/98/homo_sapiens.3.1.sbml.tgz"`、`license:"CC0 1.0 …"`、`archive{path,bytes,sha256,format:"gzip-compressed tar"}`、`readiness:"not_ready"`。

### 1.4 [论文] — 题录（Crossref 核对，调查阶段落盘 `crossref_*.json`）

| # | 题名 | 作者 | 年 / 期刊 | DOI | 与本文的关系 |
|---|---|---|---|---|---|
| P1 | The Reactome Pathway Knowledgebase 2022 | Gillespie M, et al. | 2022, *Nucleic Acids Res* **50**(D1):D687-D692 | **10.1093/nar/gkab1028** | Reactome 库论文（资源出处） |
| P2 | KEGG: new perspectives on genomes, pathways, diseases and drugs | Kanehisa M, et al. | 2017, *Nucleic Acids Res* **45**(D1):D353-D361 | **10.1093/nar/gkw1092** | KEGG 库论文（KGML 分支资源出处） |
| P3 | A Faster Algorithm for Betweenness Centrality | Brandes U | 2001, *J Math Sociol* **25**(2):163-177 | **10.1080/0022250X.2001.9990249** | networkx Notes 引用的算法出处；**本入口不直接调用** |
| P4 | Social Network Analysis（题录级） | Freeman L C | 2001, *Social Networks* **23**:147-150 | 未取全文 | **只据题录**，不作为本入口方法学依据 |

> **身份声明**：以上 P1–P4 都是期刊论文，**不是**官方软件手册。本入口**没有任何上游可执行程序**（`external_runtime: not_required`、`requires_external_runtime=false`，`grep` 无 subprocess/R），因此「官方手册」这个概念**不适用**；它的官方依据是官方**文档/规范**（O1–O11），不是软件说明书。既有技能 `skills/software-params/reactome/gillespie-2022-reactome/` 与 `skills/software-params/kegg/kanehisa-2017-kegg/` 是 `workflow_reference` 论文卡（`tools` 里含本入口），**不是** `tool_documentation` 手册，也**不含**本入口参数契约。

---

## 2. 当前代码定位与验证范围

`src/tools/pathway_enrichment/_reaction_graph.py` 的 `_bipartite` 统一用 `model_id` 保存 SBML 原始编号或 KGML 条目编号。`node_type` 区分物种与反应。`model_species_ids` 仍为映射表中对应的物种编号列表。外置 `test_batch16_graph.py` 分别检查两种模型的节点编号、命名空间、资源冲突和双输入产物。

`network.py::network_analysis` 处理归档别名，拒绝未知参数，转发给 `analyze`。
`src/mcp_server/registrations/pathway_enrichment.py` 的 `_run`、`_pathway_result` 校验本次新增的主表与图审计，双输入也要校验输入审计。文本摘要可选，最多读取 3000 字符。
`_input_evidence.py` 的 `normalize_chebi` 共用于单输入与双输入。`prepare_graph_input` 仅允许上游显式筛选。茶树 KEGG 可补充已核实的唯一交叉映射。
`src/table_contracts.py:196-223`：`validate_feature_keys` 与 `feature_namespace is required for feature identity`。
`plan/runtime_capabilities.py:126-147`：本族 capability 分支（`networkx`/`pandas` 可导入 → `archive_path`/`manifest_path` 存在 → 四参数齐全 → `validate_resource_identity`；返回 `unavailable`/`unknown`，**永不 `available`**）。
`tests/test_b_graph_registration.py`（7 个必填参数、`primary_output.artifact_type`）、`tests/test_b_mcp_exposure.py:167`（`annotation_candidates_dir` 为可选 `string|null` 且不在 `required`，其余字段哈希固定）。

---

## 3. 与调查报告/复核记录的差异（只登记，不改报告）

1. **networkx 3.6.1 版本化页**：调查报告 §2.1/§6.1 #1 记「`.../documentation/3.6.1/...` 与 `.../documentation/3.6/...` 均 HTTP 404」，并据此把「3.6.1 逐字官方页」列为未核实。**本轮直取 `https://networkx.org/documentation/networkx-3.6.1/...` 四页均 HTTP 200**（标题含 `NetworkX 3.6.1 documentation`、签名与 Notes 与 3.7 页同型）。**依据**：本轮 `curl -s -o /dev/null -w "%{http_code}"` 与页面标题/签名实读。判断：调查阶段试的 URL 布局（`/documentation/3.6.1/`）不是官方实际布局（`/documentation/networkx-3.6.1/`），**不是「没有该版本页」**。`SKILL.md` §4 已按「只登记差异」写明；未改调查报告、未改复核记录。
2. **`networkx 3.6.1` 与本机一致**：`<conda_env>/moa/bin/python` 实测 `networkx 3.6.1`（pandas 3.1.2、numpy 2.4.6），与调查报告一致；审计 `backend_identity` 实测为 `Python networkx 3.6.1`。
3. **兄弟检出资源在本检出不可用（报告未单列）**：用 `MOA_LX_TST/database_file/pathways/reactome/v98/topology/homo_sapiens.3.1.sbml.range-assembled.tgz` + 同目录 `resource_manifest.json` 调 `validate_resource_identity` → `ValueError: Explicit archive path disagrees with resource manifest`；`is_available(…)` → `False`。**依据**：`_reaction_graph.py:308-311` 对相对 `archive.path` 只试「manifest 所在目录」与「本检出 `REPOSITORY`」两个候选；本轮实测。⇒ 属**布局耦合**（`pathway_enrichment_topology` 手册已就本族登记同类事实），不是用户输入错误。是否把资源拷入本检出后仍失败**未实测**。
4. **图计算没有 P 值阈值**。`selected`、`significant` 和 `joint_selected` 视图均缺失时，双输入直接报错。
5. **双输入文件数量**。外置 `test_batch16_graph.py` 分别核对两种资源的 11 份网络结果与 12 份拓扑结果。
6. **本轮补充的 `is_available` 语义**：`resource_available`（`:355-360`）会**真正** `load_reaction_model`（含 tar/KGML 解析），与 `plan/runtime_capabilities.py:126-147` 的**不打开**预检是两回事；调查报告已写「`is_available` 用本地 v98 路径返回 False」，本轮复测 `is_available()` → `False`（本检出无资源）。
7. **验证范围**。本次新增回归采用本地合成 SBML 和 KGML，历史探针的联网与资源抽样记录只说明当时的环境。

---

## 4. 未核实（逐条原因，**不得**读成「官方没有说明」）

| # | 未核实项 | 原因 / 已尝试 |
|---|---|---|
| 1 | **Reactome v98 ↔ `homo_sapiens.3.1.sbml.tgz` 的官方对应**；以及 `3.1` 这个导出格式版本号的定义 | 调查阶段 `https://download.reactome.org/98/` → **HTTP 403**、`https://reactome.org/release-calendar` → **404**；Download 页 HTML 里的链接是占位符 `/version/…`，未给出当前 release 号 → 只有兄弟检出清单与本地 README/测试的自述。本轮**未重新联网**。`3.1` 不是 SBML 的 level/version（规范是 L3V1）。 |
| 2 | **真实 Reactome/KEGG 资源包在本机是否存在** | 本检出 `database_file/` **不存在**（`ls -d` → No such file or directory）；本轮**未下载**（纪律）；真实 Glycolysis 计数（59 species/23 reactions/32 精确 ChEBI/30 投影节点）只来自 `tests/test_b_pathway_graph.py:236-241` 断言，**无法复跑**。 |
| 3 | **所有真实数据规模行为**（耗时/内存/产物大小） | 纪律禁止执行真实分析；本轮只用合成 fixture（1 反应/2 物种/1 可逆 → 3 节点/4 边/6 文件）。调查报告的 4 物种/3 反应/1 可逆实测（7 节点/9 边）与本轮一致方向。 |
| 4 | **SBML 规范段落是否仍逐字有效** | 本轮**未重新取件**（调查阶段已下载 `sbml_l3v1r3.pdf` 1.99 MB、`jsbml_cvterm.html`）；`SKILL.md` 引用的 §4.11.2/§4.11.3/§6.3–6.5 与 Table 8 段落沿用调查报告 S9/S10。 |
| 5 | **本入口没有自定义背景选项** | `network_analysis` 与 `prepare_graph_input` 都不接 `observed_universe`（那是 ORA 侧参数）；`background_scope` 固定为「all caller-supplied observed rows; completeness is a caller obligation」（**已读码确认**，列此以防误加）。 |
| 6 | **`pathway_input_audit.json` 的 33 键逐字段语义** | 只取自调查报告 `probe_network_candidates.json` 与本轮局部读码（`:309-317` 的 10 个键已核实：`database_id_column`/`background_scope`/`observed_universe`/`query_compounds`/`n_mapped_compounds`/`n_query_compounds`/`n_mapped_features`/`n_unmapped_features` 等），其余键**未逐字段追溯**。 |
| 7 | **相关手册** | `pathway_enrichment_ora` 与 `pathway_enrichment_topology` 均已提供对应说明。 |
| 8 | **`stage="network_analysis"` 的 preflight 检查是否真检查本入口产物** | `agent_b/preflight.py` 仅做 stage 级「network result files exist and are non-empty」，不认 `pathway_network_*` 前缀 → 是否会把别的网络（如 `molecular_network_directory`）当成满足条件**未核实**。 |
| 9 | **`pathway_enrichment_network` 在 `TypePlanner` 里的可用性判定与现实差异** | 调查报告未覆盖；`tests/test_type_planner.py:265` 只断言名字在可用集合里 → 规划期「可用」与执行期「缺资源即失败」的落差**未逐条核实**（本入口资源是顶层参数，不同于 `identification_gnps` 的 artifact_type 矛盾）。 |

---

## 5. 取证件与复核素材

- 调查报告：`outputspace/20261218_111029_634698/reports/28_pathway_enrichment_network.md`（653 行）。
- 调查取证件：`outputspace/20261218_111029_634698/scripts/pathway_enrichment_network/` —— `nx_*.html`（8 页）、`sbml_l3v1r3.pdf`/`.txt`、`jsbml_cvterm.html`、`reactome_download.html`、`reactome_license.html`、`crossref_*.json`（5 个）、`probe_network*.py/json`（3 组）、`work*/`。
- 本轮取证件：`outputspace/20261218_111029_634698/scripts/pathway_enrichment_network_doc/probe_doc_facts.py`、`probe_doc_facts.json`、`work_doc_probe/`（合成 SBML fixture、resource/manifest、runs/run1 产物）。
- 复核结论：`复核记录.md` 的「28 · pathway_enrichment_network」（结论：通过；`pvalue_cutoff` 归属不采信）；口径：`建设口径卡.md` §四（05 资源事实逐条沿用）、§五（主责表）。
