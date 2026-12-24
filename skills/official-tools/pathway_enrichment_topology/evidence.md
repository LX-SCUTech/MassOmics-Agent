# `pathway_enrichment_topology` — 证据与逐条未核实原因

配套手册：同目录 `SKILL.md`（B 只读 `SKILL.md`，本文件供追证）。
调查素材：`outputspace/20261218_111029_634698/reports/27_pathway_enrichment_topology.md`（534 行）、同目录 `复核记录.md` 的「27 · pathway_enrichment_topology」一节、`建设口径卡.md` 第四节。
建设阶段复核：本文件与 `SKILL.md` 的事实均在**本轮重新读码**确认（见 §2 的定位）；联网取证沿用调查阶段 `scripts/pathway_enrichment_topology/web/`（访问时间戳 `2026-12-18T05:08:04Z`，`access_date_utc.txt`）。
权限：只写本目录两个文件；未改任何项目代码/配置/catalog/测试，未提交 Git，未调用真实模型 API，未执行真实分析，未下载资源。

---

## 1. 来源清单（四类逐条标注）

### 1.1 [官方] — NetworkX（本入口唯一用到的图算法组件）

| # | 题名 / 页 | 版本 | URL | 定位 |
|---|---|---|---|---|
| O1 | `betweenness_centrality` | **3.7**（文档站 stable） | <https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.centrality.betweenness_centrality.html> | Parameters：`k`(int, default None)、`normalized`(bool, default True)、`weight`(None 或边属性名；**None 则每条边权为 1**)、`endpoints`(bool, default False)、`seed`；Notes：有向图按方向分别计数；归一化分母 `N(N-1)`（有向）/`N(N-1)/2`（无向），`N=n` 含端点、`N=n-1` 不含端点；References [1] = Brandes 2001 |
| O2 | 同函数 **3.6.1** 页（对应本地安装版本） | **3.6.1** | <https://networkx.org/documentation/networkx-3.6.1/reference/algorithms/generated/networkx.algorithms.centrality.betweenness_centrality.html> | 与 O1 同一节文字；两页逐行 diff 唯一实质差异：3.7 显式写出归一化因子 `1/P` 并加一句「`P` 是规范化因子…`normalized=False` 时可为 1」 |
| O3 | Centrality 算法索引页 | 3.7 / 3.6.1 | <https://networkx.org/documentation/stable/reference/algorithms/centrality.html> | 家族成员（`betweenness_centrality_subset`、`edge_betweenness_centrality`、`load_centrality`、`degree_centrality`、`closeness_centrality`…）——**本地只调用其中 1 个** |
| O4 | PyPI `networkx` JSON | latest **3.7**（2026-09-21）；3.6.1（2025-12-08） | <https://pypi.org/pypi/networkx/json> | `info.version` / `releases` |
| O5 | **本地安装版本实测** | **networkx 3.6.1**、pandas 3.1.2（本轮在 `<conda_env>/moa/bin/python` 复测 `networkx.__version__ == 3.6.1`） | — | `inspect.signature` = `(G, k=None, normalized=True, weight=None, endpoints=False, seed=None, *, backend=None, **backend_kwargs)`，docstring 与 O2 一致 |

### 1.2 [官方] — Reactome（固定反应模型与许可）

| # | 资料 | 版本/日期 | URL | 定位 |
|---|---|---|---|---|
| O6 | Download — Reactome Pathway Database | 页面实时（V98 期） | <https://reactome.org/download-data> | 「Systems Biology Formats」段两条 SBML 链接（`human reactions in SBML (level 3, v1)` → `https://download.reactome.org/version/homo_sapiens.3.1.sbml.tgz`；`all_species.3.1.sbml.tgz`） |
| O7 | V98 Released | Created **2026-10-21** | <https://reactome.org/about/news/299-version-98-released> | Annotation Statistics：16,503 human reactions、**2,889 pathways**、2,178 small molecules |
| O8 | License Agreement | 页面实时 | <https://reactome.org/license/> | 1(c) Data：Reactome 数据库数据及其派生数据为 **CC0**（署名鼓励非必需）；1(a) 插图 CC BY 4.0；1(b) 软件 Apache 2.0 |

### 1.3 [官方] — SBML 与 KEGG（格式语义）

| # | 资料 | 版本/作者 | URL | 定位 |
|---|---|---|---|---|
| O9 | SBML **Level 3 Version 1 Core**, Release 3（**2019-03-29**）PDF | Hucka M, Bergmann FT, et al. | <https://sbml.org/specifications/sbml-level-3/version-1/core/sbml-level-3-version-1-core-release-3.pdf> | 「The reversible attribute」：`reversible` 是 Reaction 上**必需**布尔属性，对等式构造无数学影响，「Having a separate attribute for `reversible` allows certain kinds of **structural analysis**」；「The stoichiometry attribute」：`stoichiometry` 是 SpeciesReference 上**可选** double，**缺失表示未知或需外部来源**，`constant="true"` 时固定 |
| O10 | SBML.org · SBML Specifications 索引 | 页面实时 | <https://sbml.org/documents/specifications/> | Level/Version/Release 分层；L3 = Core + Packages；「schemas only capture the basic syntax. Semantics and correct usage are not captured by the schemas」；**最新为 L3 Version 2**（本地解析器只收 L3V1） |
| O11 | KEGG · KGML Document | 当前线上文档 | <https://www.kegg.jp/kegg/xml/docs/> | 「REACTION / reaction element」：`type` ∈ {`reversible`, `irreversible`}，官方原文「Note that the terms "reversible" and "irreversible" do **not** necessarily reflect biochemical properties of each reaction. They rather indicate the direction of the reaction drawn on the pathway map…」；`relation` 与 `reaction` 分列 |
| O12 | KEGG API Manual | 当前线上文档 | <https://www.kegg.jp/kegg/rest/keggapi.html> | REST 端点与学术使用限制 |

> O11/O12 对应茶树 KEGG KGML。两条路线均须明确指定本地模型及清单。

### 1.4 [论文] — 题录（Crossref + NCBI E-API 本轮核对）

| # | 题名 | 作者 | 年 / 期刊 | DOI / PMID | 与本文的关系 |
|---|---|---|---|---|---|
| P1 | A faster algorithm for betweenness centrality | Brandes U | 2001, *J Math Sociol* 25(2):163-177 | **10.1080/0022250X.2001.9990249** | networkx `betweenness_centrality` 的 Notes [1] 即引此文（**算法出处**） |
| P2 | Network biology: understanding the cell's functional organization | Barabási A-L, Oltvai ZN | 2004, *Nat Rev Genet* 5(2):101-113 | **10.1038/nrg1272** | 通用综述 |
| P3 | The implications of human metabolic network topology for disease comorbidity | Lee D-S, Park J, Kay KA, Christakis NA, Oltvai ZN, Barabási A-L | 2008, *PNAS* 105(29):9880-9885 | **10.1073/pnas.0802208105** | 人类代谢网络拓扑研究 |
| P4 | The reactome pathway knowledgebase 2022 | Gillespie M, Jassal B, Stephan R, Milacic M, Rothfels K, et al. | 2022, *NAR* 50(D1):D687-D692 | **10.1093/nar/gkab1028**；PMID **34788843** | Reactome 库论文（既有多技能 `gillespie-2022-reactome` 的 DOI） |
| P5 | KEGG: new perspectives on genomes, pathways, diseases and drugs | Kanehisa M, Furumichi M, Tanabe M, Sato Y, Morishima K | 2017, *NAR* 45(D1):D353-D361 | **10.1093/nar/gkw1092**；PMID **27899662** | KEGG 库论文（既有技能 `kanehisa-2017-kegg` 的 DOI） |
| P6 | A set of measures of centrality based on betweenness | Freeman L C | 1977, *Sociometry* 40(1):35-41 | 仅题录（Freeman 2001 follow-up：*Social Networks* 23:147-150） | 介数中心性的指标学出处；**本轮未取全文** |

**引文边界（照抄进手册）**：P1–P6 均**不是**本地这套 `impact` 公式的方法学出处。P1 是 networkx 实现的算法出处（官方 Notes 引用）；P2/P3 是代谢网络拓扑的通用文献，**未**为「命中唯一 ChEBI 中心性占比」背书；P4/P5 是数据库论文，只支撑「固定资源的物种/版本/发布」这一层。

### 1.5 [本地] — MOA 实现定位（本轮实读）

| 项 | 定位 | 核实内容 |
|---|---|---|
| 注册与描述 | `src/mcp_server/registrations/pathway_enrichment.py:120-142` | `@mcp.tool(name="pathway_enrichment_topology")`；描述明写「精确 ChEBI 反应投影的有向无权 betweenness，impact 为命中唯一化合物中心性占比。零分母明确未定义，不产生富集 pvalue」；包装器只转发 4 个必填 + 可选 `annotation_candidates_dir` |
| 装配门控 | `src/mcp_server/registrations/__init__.py:36-64` | 不在 `src/tool_catalog.json` 的名字静默不注册；`registered == allowed` 否则 `ValueError`。本轮实注册名与 catalog `mcp_tools` 逐名一致 |
| 薄入口 | `src/tools/pathway_enrichment/topology.py` | `METHOD="topology"`、`IMPLEMENTED=True`、`is_available()`、`topology_analysis()`；`_ignored` 非空 → `TypeError("unknown topology parameters: …")`；`pathway_relations` 是 `archive_path` 别名 |
| 资源参数与 pathway_id 正则 | `_reaction_graph.py:57-63` | 4 项任一为空 → `PathwayResourceUnavailable("缺少显式反应资源参数: …")`；`re.fullmatch(r"(?:R-HSA-[1-9]\d*\|csin\d{5})")` 不匹配 → `ValueError("Only explicit human Reactome R-HSA or tea KEGG csin pathway_id is supported")` |
| 别名冲突 | `_reaction_graph.py:66-69` | `archive_path` 与 `pathway_relations` 解析后不同文件 → `ValueError("conflicting archive_path and pathway_relations")` |
| Reactome 资源 | `_reaction_graph.py::validate_resource_identity` | 人类 `Homo sapiens` 与 `R-HSA-` 加正整数，清单若声明通路也要一致 |
| KEGG 物种硬编码 | `_reaction_graph.py:193-194` | `species` 与 `manifest["species"]` 都须 `camellia sinensis`，且 `pathway_id` 须 `csin\d{5}`、`manifest["pathway_id"]` 相等 |
| 清单与反应一致性 | `validate_resource_identity`、`_kegg_resource`、`_load_kegg_model` | 分别校验物种、通路、文件路径、大小、SHA256。KGML 已声明 `entry/@reaction` 时，`reaction/@name` 的每个编号均须匹配 |
| 资源路径 | `_reaction_graph.py` 的 `REPOSITORY` | 项目根目录，仅 Reactome 可据此解析相对路径。两种模型均允许相对清单目录 |
| observed CSV 必需列 | `_reaction_graph.py:371-382` | `required = {"feature_id", "chebi_id", "is_hit"}`；空表或缺列 → `ValueError("Observed CSV requires feature_id, chebi_id, is_hit and at least one row")`；有 `pathway` 列且某行不等于显式 `pathway_id` → `ValueError("CSV pathway column conflicts with explicit pathway_id")` |
| 唯一指标调用 | `_reaction_graph.py:504` | `nx.betweenness_centrality(projection, normalized=True, weight=None, endpoints=False, k=None)`，**仅** `if method == "topology"` 分支（`:477`）；`:494-498` 的 `else` 才是 `network` 的 `_bipartite` |
| impact 与三态 | `_reaction_graph.py:505-513` | `denominator = math.fsum(centrality.values())`；`impact = fsum(centrality[n] for n in hit_mapped)/denominator if denominator > 0 else None`；`status = "undefined_impact" if denominator==0 else "computed" if hit_mapped else "no_hit"`；`centrality_formula` 与 `impact_definition` 字符串见该处 |
| 指标定义常量 | `_reaction_graph.py:37` | `CENTRALITY = "directed_unweighted_shortest_path_betweenness_normalized_endpoints_excluded"`（**无常量之外的任何指标可选参数**） |
| 方向语义常量 | `_reaction_graph.py:38` | `DIRECTION_NOTE = "SBML modelled biological direction and reversible flag; no sample-specific flux inference"`（`network` 共用） |
| 投影说明常量 | `_reaction_graph.py:39-45` | `PROJECTION_NOTE`：每唯一 exact `bqbiol:is` ChEBI 一个节点、compartment 折叠、每个真实反应把每个 exact reactant 投到每个 exact product、**反向对只在 `reversible=true` 时产生**、自环移除、平行反应证据保留但中心性用简单有向邻接；「No currency-metabolite removal; stoichiometry is evidence, not shortest-path distance」 |
| 全体未映射即失败 | `_reaction_graph.py:483-484` | `if not mapped: raise ValueError("No observed ChEBI identity maps exactly to the selected pathway")` |
| 输出预检 | `analyze`、`preflight_pathway_outputs` | 禁止在模型、清单和交叉引用表目录内写出。双输入先检查 7 份主产物和 5 份辅助文件。主表独占创建，最后发布图审计 |
| 产物名与 `centrality.csv` | `_reaction_graph.py:462-467,518-519` | `prefix="pathway_topology"`；`extra_tables={"centrality": …}` 只在 topology 分支；`_centrality` 列 = `chebi_id, centrality, is_hit, n_model_species` |
| audit 关键字段 | `_reaction_graph.py:491-513` | `role="pathway_topology"`、`method`、`execution_kind="real"`、**`backend_identity="Python networkx " + nx.__version__`**、`manifest_readiness`（原样保留）、`consumer_validation="validated_selected_SBML_model"`、`flux_inference=false`、`pvalue_computed=false`、`direction_semantics`、`projection_nodes/edges`、`removed_projection_self_loops` |
| 03+04 分支 | `_input_evidence.py::prepare_graph_input` | 需要 `selected`、`significant` 或 `joint_selected` 视图。Reactome 要求有明确 ChEBI。茶树 KEGG 可按唯一交叉映射补齐。外置 `test_batch16_graph.py` 覆盖两类资源，Reactome 双输入保留 `impact_key` 配对 |
| 单输入 | `src/result_tables.py::resolve_result_table`、`_reaction_graph.py::_observations` | 目录按 `annotation_candidates.csv` 与 `ANNOTATION_NAMES` 选表。`read_table` 保留命名空间文本 |
| catalog 条目 | `src/tool_catalog.json`（`keyword=pathway_enrichment_topology`） | `module=05_pathway_enrichment`、`submodule=topology`、`entry_kind=module_method`、`requires_external_runtime=false`、`backend="Python/networkx; fixed Reactome SBML or tea plant KEGG KGML reaction graph"`、`required_parameters` 6 项、`resource_parameters=[archive_path, manifest_path]`、`primary_input.required_fields=[feature_id, chebi_id, is_hit]` |
| 既有技能 | `skills/software-params/reactome/gillespie-2022-reactome/`、`.../kegg/kanehisa-2017-kegg/` | 均为 `kind: workflow_reference` 论文卡，只含流程级提醒（「网络中心性不能作为富集显著性，反应方向也不能直接说明样本中的代谢通量」），**不含**参数契约 → 不能当官方手册 |

### 1.6 [本地] — 本轮行为实测数据（调查阶段取证，`scripts/pathway_enrichment_topology/probe/`）

- **全归档 `reversible="true"` 计数为 0**：字节流扫描全部 2,889 个 member、**75,233 个 `<reaction>` 元素**，`reversible="true"` 命中 **0**（`probe_real_reversible.json`；扫描前后归档 SHA256 一致，未解压落盘）⇒ 「仅可逆反应加反向边」分支在固定资源上**永不触发**。
- **8 条通路抽样读数**（`probe_real_samples.json`、`probe_real_diagnose.json`）：`R-HSA-70171` Glycolysis 59 species/23 reactions/32 exact ChEBI → 30 节点 54 边、reversible=true 0、介数 0.002 s；`R-HSA-1430728` Metabolism 4330/2380/1876 → 1282 节点 4620 边、2.05 s；`R-HSA-74160` Gene expression 1150 反应 → 仅 50 节点 60 边；`R-HSA-1474244` ECM 330 反应 → 20 节点 16 边、**中心性全 0（`centrality_sum=0`）→ `undefined_impact`**；`R-HSA-1266738`（1013 反应）**解析失败**：30 个 `<species>` 不带 `compartment` 属性。
- **数值对照**（合成小图，`probe/tmp/out_baseline/pathway_topology_centrality.csv`）：四节点链 A→B→C→D 中 B、C 各 1/3；仅 B 命中得 `impact=0.5` —— 与 `src/tools/pathway_enrichment/README.md:101-134` 逐条一致。
- **36 条行为探针 + 5 条 `input_dir` 形态探针**（合成 SBML，`probe/`）：覆盖未知关键字 `TypeError`、4 个资源参数分别置空、非法/不存在 `pathway_id`、`species` 大小写与跨物种、`input_dir` 目录形态的三种结果（`probe_input_dir.json`）。
- **成本**：每次调用都打开 gzip tar 并 `getmembers()` 列举 2,889 成员（≈3.2 s，归档 60.7 MB），另有全归档 SHA256；最大样本介数计算 2.05 s ⇒ 主要成本在资源 IO，不在介数。
- **证书/资源身份**（兄弟检出 `MOA_LX_TST/database_file/pathways/reactome/v98/topology/resource_manifest.json`）：`resource_id=REACTOME_V98_HOMO_SAPIENS_SBML`、`release=98`、`species=Homo sapiens`、`archive.bytes=60708715`、`archive.sha256=c3010c52…e22705`、`readiness="not_ready"`、`readiness_reason` 说「MOA has no parser/consumer…」（消费端已存在，属历史字段）。

---

## 2. 逐条 [未核实]（手册 §4 的完整版，原因栏照实写）

| # | 项 | 本轮状态 | 原因（**不得**改写为「官方没有说明」） |
|---|---|---|---|
| U1 | **`impact` 是否有已发表来源** | `[未核实]` | 未取得与本公式（命中唯一 ChEBI 中心性占比）一致、可按题名核实的文献；检索命中的是无关记录，已弃用。手册保持「本地定义、非已发表指标」 |
| U2 | **Reactome Content Service / Data Model 官方文档页** | `[未核实]` | 本轮取证时间预算用于 SBML 规范 PDF 与归档抽样，**未抓该文档页**；O6 页只提到其存在与链接 |
| U3 | **全归档解析失败率** | `[未核实]` | 只抽样 8 条通路；2,889 个 member 仅做了 `reversible` 字节扫描，未做全量 `_parse_model` |
| U4 | **`all_species.3.1.sbml.tgz` 实际内容** | `[未核实]` | 本地未安装、未下载（>60 MB）；且 Reactome 分支硬编码 `Homo sapiens` |
| U5 | **茶树 KEGG KGML 分支的真实资源行为** | `[未核实]` | 此处 KGML 格式校验及双输入证据来自外置 `test_b_pathway_graph.py`、`test_batch16_graph.py` 的合成 KGML 回归 |
| U6 | **本检出 `database_file/` 缺失的成因** | `[未核实]` | 只确认目录不存在（`ls -d database_file` 失败）；`resource_manifest.json` 亦不在本树；兄弟检出存在。是否属检出/迁移未完成状态未查 |
| U7 | **`readiness: "not_ready"` 是否应更新** | `[未核实]` | 只确认「清单写 `not_ready`」与「消费端已实现并抽样验证」并存；不属本轮可改（禁改资源清单） |
| U8 | **networkx 3.6.1 vs 3.7 源码级差异** | `[未核实]` | 依据为两版官方文档函数页逐行 diff + 本地 `inspect.signature`；未拉 GitHub 源码比对 |
| U9 | **真实样本数据上的规模/耗时/产物大小** | `[未核实]` | 纪律禁止真实分析程序；数据来自归档只读抽样与合成小图（`probe/`） |

**同属「未取得但已登记」的工程事实（非未核实，仅供主代理决策，本轮未改任何文件）**

1. `src/tool_catalog.json` 的 `limitations` 偏薄：缺「一次一个通路」「`species` 只做一致性校验」「`input_dir` 目录形态限制」「全归档无 `reversible=true`」「`output_dir` 不得在资源目录内」。
2. `src/tools/pathway_enrichment/README.md:174` 与 `database_file/pathways/reactome/v98/topology/README.md:8` 引用的 3 个证据目录 `outputspace/20261208_213841_075889`、`outputspace/20261206_135402_495658`、`outputspace/20261206_131331_825058` 在本检出**全部不存在**（本轮逐个 `ls -d` 复核；本检出 `outputspace/` 最早为 `20261213_032638_730356`）→ 证据链接失效，不能作「已验证」依据。
3. 本检出无 `database_file/` + 清单 `archive.path` 为相对路径 ⇒ 用兄弟检出归档会报 `Explicit archive path disagrees with resource manifest`（布局耦合，非用户输入错误）。
4. 无批处理入口、无已解析模型缓存、无跨通路汇总表；同一 `output_dir` 重跑直接 `FileExistsError`。

---

## 3. 与调查报告 / 复核记录的一致性

- 与 `reports/27_pathway_enrichment_topology.md` 及 `复核记录.md`「27」一节**无实质冲突**；主代理已复核的 6 条断言（唯一指标与定位、`species` 只校验且硬编码 `Homo sapiens`/`Camellia sinensis`、observed CSV 三列、本检出无 `database_file/`、3 个证据目录不存在、候选参数顶层）在本手册中逐条沿用。
- `validate_resource_identity` 保留 Reactome 资源的 `manifest_readiness`。`plan/runtime_capabilities.py::inspect_resources` 只预检身份，完整模型验证由 `load_reaction_model` 执行。
- **措辞边界**：`README.md:101-134` 与 catalog 的 `limitations` 是 **MOA 自有文档**，本手册引用时统一标 `[本地]`，不写成上游官方资料。
- 已完成口径卡要求的共享主责分工：Reactome 资源身份 + `manifest_path` schema + 校验顺序写在本文 §3 第 8 条（`network` 指向本文）；05 公共输入契约只写要点并指向 `pathway_enrichment_ora`；「反应网络 vs 谱图分子网络」指向 `pathway_enrichment_network`。
