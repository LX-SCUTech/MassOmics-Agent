# 05 pathway_enrichment：多种通路分析方法

按方法拆分的独立入口。ORA、GSEA、mummichog、ChemRICH 公开方法文件提供薄导出，包内保存权威算法：
函数对象直接取自生产者模块，`is` 同一对象，签名、默认值与 docstring 以生产者为准，
没有第二份算法。旧根目录文件 `step13_enrichment_analysis.py`、`step14_pathway_analysis.py`
继续是兼容入口，指向的正是同一实现。

## 方法文件（当前实际存在）

| 文件 | 方法 | 真实实现（生产者） | 声明 |
|---|---|---|---|
| `ora.py` | ORA（超几何上尾） | `_database_ora.pathway_analysis_{kegg,hmdb,reactome,biocyc}_impl`（R `clusterProfiler::enricher`）；`_enrichment.enrichment_analysis_metaboanalyst_impl`（Python 超几何） | 已实现 |
| `gsea.py` | GSEA | `_enrichment.enrichment_analysis_gsea_impl`（R fgsea `fgseaMultilevel`；R 不可用时 Python 等价实现） | 已实现（R 路径需 fgsea） |
| `mummichog.py` | mummichog | `_enrichment.enrichment_analysis_mummichog_impl`（官方 Python 包 CLI 优先，否则官方算法等价实现） | 已实现（等价实现无加合物/RT 合并层） |
| `chemrich.py` | ChemRICH | `_enrichment.enrichment_analysis_chemrich_impl`（Python 实现官方脚本口径） | 已实现（类别来自输入表列） |
| `topology.py` | 通路拓扑 | `_reaction_graph.py` | 固定 SBML 精确 ChEBI 有向投影、介数及 impact |
| `network.py` | 反应网络 | `_reaction_graph.py` | 固定 SBML species/reaction 有向二部图 |

```python
from src.tools.pathway_enrichment import ora, gsea, mummichog, chemrich
import src.tools.pathway_enrichment._database_ora as step14
import src.tools.pathway_enrichment._enrichment as step13

assert ora.kegg_ora is step14.pathway_analysis_kegg_impl
assert gsea.gsea is step13.enrichment_analysis_gsea_impl
assert mummichog.mummichog is step13.enrichment_analysis_mummichog_impl
assert chemrich.chemrich is step13.enrichment_analysis_chemrich_impl
```

## 方法边界

- **ORA 背景**：`metaboanalyst_ora` 与 KEGG、HMDB、Reactome 离线和 BioCyc ORA 都接受
  `observed_universe` 化合物 ID 列表。实际背景是该列表与本地映射化合物的交集，查询也会
  限制在交集中；MetaboAnalyst 通路成员先按背景取交集，再按 `min_gs`/`max_gs` 筛选，
  期望数和超几何检验的分母使用实际背景。未传该参数时，MetaboAnalyst 继续使用所选通路库
  （按 `min_gs`/`max_gs` 过滤）的化合物全集，其他入口使用映射表中的已注释化合物全集。
  自定义背景扩展的是本地 MetaboAnalyst-style 计算口径，不代表其统计计数与官方远程服务完全
  相同；实际背景模式、数量和被排除的查询数会写入摘要。
  Reactome 在线服务无法使用自定义背景；传入 `observed_universe` 时自动跳过在线服务并使用离线
  ORA，离线映射缺失则明确报错或记录缺失，不会声称在线结果使用了该背景。
- **GSEA 排序**：使用全部特征行的有限 log2FC 数值降序排序（不按 p 值截取、不以显著子集
  替代），完整排序落 `gsea_ranks.tsv`。GSEA 与 ORA 是两个独立入口，互不自动替代。
- **mummichog**：需要 `mz` 与 `pvalue` 两列；参考列表为有 KEGG 映射的特征。
- **ChemRICH**：一个化合物一个集合；簇级单样本 KS 检验 + BH。
- **拓扑 / 网络**：显式选择固定 Reactome Homo sapiens SBML 模型，使用物种自身 `bqbiol:is`
  的唯一 ChEBI 身份；`hasPart` 保留为证据。模型方向与 reversible 标记不代表样本实际 flux。
  完整输入、数学定义和输出见下节。
- 本包**不是** MS² 分子网络（那属于 04，`step12_molecular_networking` / GNPS）。

## 显式失败（缺资源不静默）

| 情况 | 现有行为（生产者语义） |
|---|---|
| `database_file/compound_pathway.tsv` / `<db>_pathway.tsv` 缺失 | `FileNotFoundError`（`step13` 的共享 helper）或空结果表 + 摘要写明原因（`step14` 的 db 入口） |
| 输入表缺少所需 ID / 分数 / p 值列 | `ValueError`（含候选列名与修复提示） |
| 映射后无任何化合物 / 无类别 | `ValueError` |
| R/`Rscript` 或必需 R 包缺失 | fgsea 回退到 Python 等价实现并写明；`enricher` 路径抛 `FileNotFoundError`/`RuntimeError` |
| 拓扑 / 网络缺少显式资源参数 | `PathwayResourceUnavailable`（兼容 `NotImplementedError`），不写任何产物 |
| 拓扑 / 网络物种、SHA256、SBML 或观测身份不合法 | `ValueError` / `FileNotFoundError`，校验完成前不创建输出 |

## 与其他模块的关系

- 正式双输入连接：`input_dir` 指向03全量统计目录，`annotation_candidates_dir` 指向04候选目录
  或具体候选CSV。ORA/GSEA/mummichog通过`parameters.annotation_candidates_dir`传入，
  topology/network使用同名顶层参数。执行器支持`artifact://统计输出`与嵌套
  `artifact://鉴定输出`引用。旧单输入调用继续兼容，不能据此声称完成03+04关联。
- `_input_evidence.py`复用`src.result_tables.join_statistics_annotations`，按各自来源的
  `feature_namespace + feature_id`精确连接。保留全部统计背景及全部候选；03的`selected`
  优先于生产者自身的`joint_selected`视图，再到`significant`，均不存在时才使用原始p值阈值。已有联合筛选不会被单因素p值覆盖。
  全量视图存在时核对完整特征集合；缺少视图时审计明确记录完整性由调用者声明。
- 只有所有候选的完整InChIKey一致且映射唯一时才进入化合物背景。冲突或缺少完整身份的
  候选保留作证据，不自动按排名选取。一个数据库编号不得合并不同完整结构，一个完整结构
  也不得被不同数据库编号重复计数。04可提供目标库真实编号；缺少KEGG/HMDB字段时，使用已安装且SHA256验证的PathBank完整结构键对应表补充唯一编号，审计保存来源与数量。缺少映射继续明确失败，不按名称或质量猜测编号。
- 输出额外包含`pathway_statistics_background.csv`、`pathway_annotation_candidates.csv`、
  `pathway_statistics_annotation_join.csv`与`pathway_input_audit.json`。ORA另写
  `pathway_mapping_audit.csv`，逐通路区分命中特征数、候选行数与唯一结构数；重复命中只计一次。
  自定义ORA背景只能缩小实际检测映射集合。GSEA保留完整排序；没有有效log2FC时明确拒绝。
- 兼容性提示（需协调者核对）：生产者的注释入口（`step13._read_differential_table`、
  `step14._find_input_table`）对输入表调用
  `normalize_annotations(..., require_id=False)`；按本快照的 `src/annotation_contracts.py`
  签名，`require_id=False` 时不强制 `feature_id`。若 P02 后续把该参数的默认/语义收紧为
  “始终要求 `feature_id`”，只含 ID/p 值列（无 `feature_id`）的 ORA/GSEA 输入会改为报错，
  这属于消费者差异，需在 P02/P07 之间确认，本迁移不改动该共享契约。
- 输出：写入调用方给定的 `output_dir`（应为 `src.run_directories` 分配的运行目录）；
  结果文件名由生产者固定（如 `pathway_analysis_kegg_result.csv`、
  `enrichment_analysis_gsea_result.csv`）。本包不注册 MCP 工具、不改 `tool_catalog`。

## 未验证项

- `database_file/compound_pathway.tsv` 保存了 2026-12-06 的官方 REST 响应快照，包含 19,831 条
  映射、6,782 个化合物和 465 个通用通路；派生文件 SHA256 为
  `76aef52ea0d3457df298758ef7a624dbb0222b3257934670f232a6c5b248b303`。
  来源、原始文件及使用限制见 [`database_file/README.md`](../../../database_file/README.md)。
- 已用临时合成映射调用真实 R `fgseaMultilevel` 与 `clusterProfiler::enricher` 路径；这不证明
  真实生物学数据链路可用。正式 KEGG 快照已安装并由 MOA helper 加载验证；它包含通用
  `mapNNNNN` 通路，不是人类专用映射，且上游没有固定版本号。
- KEGG REST 仅供学术用户使用；再分发许可尚未核实。正式数据链路与真实样本分析仍未验证，
  应使用本地保存的映射，不在分析运行时下载或自动更新。
- `topology` / `network` 已通过正式 Glycolysis 模型消费检查及独立数值小图；尚未使用真实样本验证生物学效果。

## 拓扑与网络输入、定义与产物

两个入口均要求 `species="Homo sapiens"`、`pathway_id="R-HSA-70171"`、`archive_path`、
`manifest_path`；`pathway_relations` 仅作为 archive 的兼容别名，同时传入时必须为同一文件。
`is_available()` 无参数返回 False，提供完整参数后执行实际内容校验。未知关键词明确失败。
`topology_analysis` 的 `pathway_id_column="pathway"` 若存在于输入中，每行必须匹配所选 pathway。

输入 CSV 必须包含 `feature_id,chebi_id,is_hit`，可选 `feature_namespace`，代表调用者提供的
完整观测集合。`is_hit` 仅接受 true/false/1/0；ChEBI 仅接受明确单个标识符，不按名称猜测。
同 namespace/feature 的完全相同候选可以合并，身份或命中冲突失败。多个离子指向同一 ChEBI
只计一次，跨 feature 的显式 is_hit 按 any 合并并写入 audit。合法但不在模型的身份标为
`outside_pathway`；全部未映射则失败。观测集合完整性由调用者保证。

拓扑使用唯一精确 ChEBI 节点合并 compartment。每个真实反应按 reactant×product 产生有向边，
仅 reversible=true 增加反向边，移除自环；CSV 保留平行反应证据，中心度使用简单有向图。
modifier 不参与该投影；不移除 currency metabolites，不将 stoichiometry 作为距离。
中心度调用 `networkx.betweenness_centrality(G, normalized=True, weight=None, endpoints=False, k=None)`：
对固定节点 v 求所有其他有序 s,t 的最短路径经过 v 的比例之和，再除以 `(N-1)(N-2)`；
不可达节点对贡献零。impact 为唯一已映射命中 ChEBI 中心度之和除以全部模型投影节点中心度之和。
分母零时返回 `undefined_impact` 与 null；分母非零且没有映射命中时为 `no_hit` 与 0。
四节点链 A→B→C→D 中 B、C 各为 1/3，仅 B 命中得到 impact=1/2。

网络保留 species→reaction→species 二部图、compartment、stoichiometry 与 reversible；
反向边具有 reverse 角色，modifier 保留独立 role。网络方法不计算中心度或 impact。
两个方法均不计算 pvalue/FDR，不作富集显著性或样本 flux 推断，也不声明与其他软件等价。

输出以 `pathway_topology_` / `pathway_network_` 开头，均有 `result.csv`、`nodes.csv`、
`edges.csv`、`mapping.csv`、`audit.json`、`summary.txt`；拓扑另有 `centrality.csv`。
结果角色分别是 `pathway_topology` / `pathway_network`。audit 和摘要保存实际方法、中心度、
impact/status、映射覆盖率、物种、release、archive/member SHA256 与方向限制。
固定资源位置为 `database_file/pathways/reactome/v98/topology/`，只通过 `extractfile` 读取指定
唯一 regular SBML member，不解压文件、不改动资源。原 manifest 的安装时 readiness 原样保留，
运行 audit 单独记录 `consumer_validation`。`validate_resource_identity` 提供无产物的来源预检，
只验证显式身份、manifest 和 archive 字节摘要，不打开 tar 或解析模型；正式运行复用该检查。

官方语义参考：[SBML Level 3 Version 1 Core](https://sbml.org/specifications/sbml-level-3/version-1/core/sbml-level-3-version-1-core-release-3.pdf)、
[JSBML qualifier 定义](https://sbml.org/jsbml/files/doc/api/1.5/org/sbml/jsbml/CVTerm.Qualifier.html)、
[Reactome 资源](https://reactome.org/download-data)、
[NetworkX betweenness](https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.centrality.betweenness_centrality.html)。

## 测试与协调者检查

```bash
<python> -B -m pytest -p no:cacheprovider tests/test_b_pathway_migration.py tests/test_b_pathway_graph.py
```

迁移测试保留 ORA/GSEA/ChemRICH 实际边界；图测试包含独立中心度/impact 数值、反应方向、
重复身份、资源身份失败、hasPart 排除、零分母，以及正式 Glycolysis 模型消费。
合成链式图只证明数学计算；正式资源样例只证明固定资源解析和映射消费，均不证明真实样本生物学效果。

## 权威实现与资源

`_enrichment.py` 保存原 step13 算法，`_database_ora.py` 保存四库 ORA 与唯一 R ORA 引擎；根目录 step13/14 通过 `sys.modules` 绑定同一模块对象。方法脚本从本包内部导入。

HMDB/BioCyc/Reactome 缺少正式映射时抛出资源错误，不发布成功空表。Reactome 离线计算验证请求物种、release 和 SHA256；自备映射需 `<mapping.tsv>.manifest.json`，包含 `species`、`release`、`sha256`。KEGG 使用既有2026-12-06固定本地 generic-map 快照，验证来源清单摘要，并在摘要记录资源身份；它不能声明物种专属。GSEA/ChemRICH 默认禁止分析时在线质量映射；缺少真实 KEGG ID 时不猜测离子模式、加合物或科学身份。`shared/pathway_resources/` 统一负责这些检查。


## 茶树 KEGG KGML 图资源

`topology_analysis` 和 `network_analysis` 现支持 `species="Camellia sinensis"` 与显式
`pathway_id="csin00941"`。`archive_path` 指向完整 KGML；`manifest_path` 指向
schema_version=1、provider=KEGG 的 JSON，必须包含 species、pathway_id、resource_id、
release、license、source_url，以及 archive 和 crossrefs 文件记录。两项记录均要求
path、bytes、sha256；archive.format 必须为 KGML。crossrefs 是 KEGG REST 原始无表头
`cpd:CXXXXX<TAB>chebi:数字` 文件。相对路径以 manifest 所在目录为基准。

图只使用明确 substrate/product 反应，不把 relation 当作代谢反应；只有 reversible
才添加反方向。KGML 未提供化学计量、区室和样本通量，这些字段保持未知。多重 ChEBI
映射保留为歧义，不任取第一项。图使用唯一 ChEBI 投影，审计记录被忽略的 relations、
歧义和资源摘要。通过 annotation_candidates_dir 接入 03+04 时，仅对完整且无歧义
InChIKey 对应的 KEGG ID 补充唯一 ChEBI 映射；冲突拒绝运行，保留全部统计背景。
输出目录必须在资源和 manifest 目录之外。

真实验证证据：outputspace/20261208_213841_075889/{topology-final,network-final}/。
这组运行使用 15,388 个统计特征和 61 行候选，16 个特征映射为 2 个化合物，其中 1 个
落在 csin00941。它证明程序可运行；不能据此断言可靠的茶树通路改变或样本反应通量。
