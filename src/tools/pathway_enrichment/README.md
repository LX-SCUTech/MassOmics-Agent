# 05 通路富集、拓扑与网络

公开入口为 ORA、GSEA、Mummichog、topology 和 network。方法文件直接导出包内实现。根目录旧 step13 和 step14 入口已退役。历史 kegg_compound_enrich.csv 与 enrichment_results.csv 仅供查看。

## ORA

[本地] 公开入口由 `src/mcp_server/registrations/frontdoors.py` 调用 `ora.py`。顶层需要 `input_dir`、已分配的 `output_dir`、`backend` 和 `database`，其余参数放在 `parameters` 内。五条路线如下。

| backend | database | 计算与资源 |
|---|---|---|
| metaboanalyst_style | kegg | Python 超几何上尾检验，使用本地 KEGG 映射，计算 Holm 和 BH-FDR |
| clusterprofiler | kegg | R enricher，使用 compound_pathway_tsv 或带来源清单的默认 KEGG 快照 |
| clusterprofiler | hmdb | R enricher，使用 hmdb_pathway_tsv 或本地 hmdb_pathway.tsv |
| clusterprofiler | biocyc | R enricher，使用 biocyc_pathway_tsv 或本地 biocyc_pathway.tsv |
| reactome | reactome | 单输入可用在线 Analysis Service，离线使用 R enricher 和 reactome_pathway_tsv 或默认映射 |

## 2. 参数

[本地] `pvalue_cutoff` 默认 0.05，单输入 Python ORA 用它选择原始 P 小于阈值的化合物。数据库单输入以提交的编号为查询。四库离线共用 `_database_ora.py` 中的 `_run_ora_enricher`，默认 `padj_method=BH`、`qvalue_cutoff=0.1`，`top_n=15` 控制摘要。通路规模默认 `min_gs=3`、`max_gs=500`。这些是本地接口默认值。上游 enricher 默认最小集合为 10，q 值阈值为 0.2。根据真实背景和目标选择参数，记录所选路线。

- KEGG 需要真实编号，`mass_ppm` 无法启用质量推断。双输入可成对提供 `local_compound_key_tsv` 和 `local_kegg_cross_tsv` 核对完整结构键。
- HMDB 单输入按行核对直接编号、精确 SMILES 与 KEGG 对应关系，歧义不得任取一项。BioCyc 使用明确的数据库编号，按映射成员核对。
- Reactome 默认 `species=Homo sapiens`、`use_online=True`、`timeout=15` 秒。双输入、指定观测背景或明确离线时使用本地映射。在线模式固定使用官方服务的 BH 校正，非默认 `padj_method`、`qvalue_cutoff`、`min_gs`、`max_gs` 或显式本地映射参数会报错，应切换 `use_online=False`。自备映射需要同名追加 `.manifest.json`，核对 species、release、sha256。联网错误、无效 JSON、坏的 pathways 记录都会失败，不能改换统计背景继续。在线服务使用自身统计方法，不能把 found/total 写成查询命中比例。

## 3. 关键约束与易错点

### 3.1 资源

[本地] 默认 KEGG 位置是项目的 `database_file/compound_pathway.tsv`，需核对 `download_provenance.json`。通用 map 不代表物种专属。显式自备映射记录实际文件及摘要。缺少映射、身份或必要 R 包时按失败处理。注册成功不能证明资源已安装。

### 3.2 输出

[本地] 四库 `pathway_analysis_<database>_result.csv` 固定为 `ID,Description,GeneRatio,BgRatio,pvalue,p.adjust,qvalue,geneID,Count`。Reactome 在线的 `entities.found` 只用于 Count，`entities.total` 不是输入查询总量，故 GeneRatio 与 BgRatio 留空。Python 的 `enrichment_analysis_metaboanalyst_result.csv` 固定为 `pathway,total,expected,hits,raw_p,holm_p,fdr`，hits 是数量。零行也保留相同表头，核对同前缀的 `_summary.txt` 和本次真实产物。零行原因以摘要为准。

### 3.3 背景

[本地] 单输入未传 `observed_universe` 时，Python 用规模筛选后的库成员并集，四库离线用有效映射全库。显式背景与有效映射取交集，查询同步限制在实际背景。双输入背景来自实测映射，显式列表只可缩小范围。摘要记录背景模式、请求数、映射数、查询数和排除数。Python 用实际背景计算期望数与超几何分母，只输出命中数大于零的通路。

### 3.4 05 公共输入契约

[本地] ORA、GSEA、Mummichog 通过 `parameters.annotation_candidates_dir` 传入候选，topology、network 用顶层 `annotation_candidates_dir`。双输入的 `input_dir` 提供 03 全量统计表，04 提供 `annotation_candidates.csv` 或显式候选文件。使用各自来源的 `feature_namespace + feature_id` 和同一比较，保留全部候选，仅采用完整且唯一的 InChIKey27 与无歧义编号。04 的 P 值不能替换 03 统计结果。

- ORA 入选依据依次为 selected、上游 joint_selected 视图、significant、原始 P 阈值。仅在用 P 值筛选时要求每个可检验特征提供 [0,1] 内有限值，明确标为 untestable 的缺失值仅保留背景。离线 ORA 的映射审计与 R 使用同一份去重成员表。双输入的 tested_background 记录真正参与检验的背景和查询，顶层保留原请求口径。clusterProfiler KEGG 的顶层沿用检验交集，原请求另存 requested_background。Reactome 默认映射限人类 v98，自备映射按实际清单核对并记录物种和版本。GSEA 只使用全量排序，不要求筛选标记。Mummichog 以实际 P 值构建显著集。
- 双输入检查 `pathway_input_audit.json`、`pathway_statistics_background.csv`、`pathway_annotation_candidates.csv`、`pathway_statistics_annotation_join.csv`。ORA 另有 `pathway_mapping_audit.csv`。单输入按 `src/result_tables.py` 的 annotation 或 enrichment_query 角色选表，遇歧义给具体文件，不把单输入当成已做 03+04 关联。
- DA、Impact 等辅助证据保留各自定义。只有同物种、版本、比较和成员背景匹配时才可合并展示。富集不能直接证明激活方向或代谢通量。

## GSEA



- [本地] 全部特征提供唯一文本编号和有限 log2FC。重复编号一律报错，保留前导零。分数并列时应说明次序的影响。双输入无需 selected 或 pvalue。审计中选择来源标为 not_applicable:rank_based_gsea，入选数、查询数和查询列表为 null。线性倍数不能直接充当 log2FC。
- [本地] 由真实 kegg_id 或 kegg 及校验过的 `database_file/compound_pathway.tsv` 构建特征集合。缺资源或无可用身份显式失败。集合经规模筛选为空可合法完成。
- [本地] `gsea_ranks.tsv` 保存完整排序，`gsea_pathways.tsv` 保存实际集合。R 另写 `gsea_backend_version.txt`。两条路径的 `enrichment_analysis_gsea_result.csv` 均为 `pathway,size,ES,NES,pvalue,padj`，上游 pval 对应 pvalue。检查 `enrichment_analysis_gsea_summary.txt` 的实际实现、行数和 status。Python 成功的 no_hit 仍是零命中。
- [官方] 预排序检验使用集合置换。基因集大小、并列分数和置换方案会影响 NES 与 P 值，不能将 BH 调整值直接解释成表型置换 FDR。上游对估计不足可能报告 NA，不能当作显著或零概率。

仅缺 Rscript 或 fgsea 时改用 Python，实际 R 错误或缺产物明确失败。

## Mummichog

官方 CLI 可用时优先调用，运行或解析失败直接报错，仅未安装时使用内置检验。


- [本地] 提供全量特征、有效 m/z 和 [0,1] 范围内的 P 值。官方输入还需保留时间和统计量。不能用零填补缺列。核对 `mummichog_input.tsv` 和 `mummichog_sig_mz.txt`。
- [官方] v2.7 CLI 参数为 `-f` 输入、`-o` 输出名、`-k` 工作目录、`-m` 模式、`-p` 置换次数、`-c` 阈值、`-d` 建模方式。阈值须大于零。仅接受本次唯一的 `*.res/tables/mcg_pathwayanalysis_res.tsv`。其中 `p-value` 是调整 P，`overlap_features (id)` 是化合物编号，不能当作本地特征编号。
- [本地] 内置实现依赖本地 kegg_id 或 kegg 和校验过的 KEGG 映射，使用 Fisher 右尾和等量无放回置换。它不做官方的加合物、RT 共洗脱或 EmpCpd 合并。置换 P 汇入同一零分布，保留原秩公式 `(rank+1)/(len(record)+1)`。全部背景入选或零分布无区分度时记录退化及原因，数值仅供核查，禁止据此判显著。
- [本地] 核对 `enrichment_analysis_mummichog_result.csv` 和 `enrichment_analysis_mummichog_summary.txt` 的实际方法、资源、行数和退化标记。内置 pvalue 是原始 Fisher P，padj 是置换调整 P。零行不能直接解释为没有生物学差异。

## ChemRICH

非公开独立入口 chemrich.py 调用本地簇级单样本 KS 检验和 BH。优先使用输入类别，仅缺少有效类别时使用 KEGG 通路集合。存在明确化合物标识时按去重化合物计数，仅有特征编号和类别时按特征计数，核对摘要的来源与单位。

## 供 C 作图的通路记录

- 03 完整统计表与 04 鉴定候选经 ORA 既有映射核对后，有明确两组方向和上游入选标记时生成
  `pathway_da_scores.csv`。DA 为入选上调数减入选下调数，再除以通路中方向可判定的全部实测去重结构数。
  未入选者也计入分母。方向冲突或缺失的结构不参与计算，排除记录见 `pathway_input_audit.json`。
  DA 不能证明通路激活、抑制或通量改变。
- Reactome 离线 ORA 映射表与拓扑表各自保存可核实的 `impact_key`。只有同物种、版本、输入、
  比较、实测背景、入选集合、通路编号和实测成员一致时，C 才可将原始 P 与 Impact 一起展示。
  两项工具可单独使用。拓扑分析不另算 P，ORA 主表保留原字段。

## 拓扑与网络输入、定义与产物

双输入须沿用上游 selected、joint_selected 视图或 significant，按此顺序读取。缺失时直接报错，禁止自行套用 P 阈值。图输入表只使用身份明确的 ChEBI。候选编号冲突时不得用交叉引用覆盖冲突。双输入写文件前统一检查主表、摘要和辅助表，冲突时保留已有文件。

Reactome 路线使用 `species="Homo sapiens"`、`pathway_id="R-HSA-70171"`、`archive_path`、
`manifest_path`，`pathway_relations` 仅作为 archive 的兼容别名，同时传入时必须为同一文件。
`is_available()` 无参数返回 False，提供完整参数后执行实际内容校验。未知关键词明确失败。
`topology_analysis` 的 `pathway_id_column="pathway"` 若存在于输入中，每行必须匹配所选 pathway。

单输入 CSV 必须包含 `feature_id,chebi_id,is_hit`，可选 `feature_namespace`，代表调用者提供的
完整观测集合。`is_hit` 仅接受 true/false/1/0，ChEBI 仅接受明确单个标识符，不按名称猜测。
同 namespace/feature 的完全相同候选可以合并，身份或命中冲突失败。多个离子指向同一 ChEBI
只计一次，跨 feature 的显式 is_hit 按 any 合并并写入 audit。合法但不在模型的身份标为
`outside_pathway`，全部未映射则失败。观测集合完整性由调用者保证。

拓扑使用唯一精确 ChEBI 节点合并 compartment。每个真实反应按 reactant×product 产生有向边，
仅 reversible=true 增加反向边，移除自环，CSV 保留平行反应证据，中心度使用简单有向图。
modifier 不参与该投影，不移除 currency metabolites，不将 stoichiometry 作为距离。
中心度调用 `networkx.betweenness_centrality(G, normalized=True, weight=None, endpoints=False, k=None)`：
对固定节点 v 求所有其他有序 s,t 的最短路径经过 v 的比例之和，再除以 `(N-1)(N-2)`，
不可达节点对贡献零。impact 为唯一已映射命中 ChEBI 中心度之和除以全部模型投影节点中心度之和。
分母零时返回 `undefined_impact` 与 null，分母非零且没有映射命中时为 `no_hit` 与 0。
四节点链 A→B→C→D 中 B、C 各为 1/3，仅 B 命中得到 impact=1/2。

网络节点表的 model_id 保存 SBML 或 KGML 原始模型编号。网络保留 species→reaction→species 二部图、compartment、stoichiometry 与 reversible，
反向边具有 reverse 角色，modifier 保留独立 role。网络方法不计算中心度或 impact。
两个方法均不计算 pvalue/FDR，不作富集显著性或样本 flux 推断，也不声明与其他软件等价。

输出以 `pathway_topology_` / `pathway_network_` 开头，均有 `result.csv`、`nodes.csv`、
`edges.csv`、`mapping.csv`、`audit.json`、`summary.txt`，拓扑另有 `centrality.csv`。
结果角色分别是 `pathway_topology` / `pathway_network`。audit 和摘要保存实际方法、中心度、
impact/status、映射覆盖率、物种、release、archive/member SHA256 与方向限制。
固定资源位置为 `database_file/pathways/reactome/v98/topology/`，只通过 `extractfile` 读取指定
唯一 regular SBML member，不解压文件、不改动资源。原 manifest 的安装时 readiness 原样保留，
运行 audit 单独记录 `consumer_validation`。`validate_resource_identity` 提供无产物的来源预检，
只验证显式身份、manifest 和 archive 字节摘要，不打开 tar 或解析模型，正式运行复用该检查。

官方语义参考：[SBML Level 3 Version 1 Core](https://sbml.org/specifications/sbml-level-3/version-1/core/sbml-level-3-version-1-core-release-3.pdf)、
[JSBML qualifier 定义](https://sbml.org/jsbml/files/doc/api/1.5/org/sbml/jsbml/CVTerm.Qualifier.html)、
[Reactome 资源](https://reactome.org/download-data)、
[NetworkX betweenness](https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.centrality.betweenness_centrality.html)。

## 茶树 KEGG KGML 图资源

`topology_analysis` 和 `network_analysis` 现支持 `species="Camellia sinensis"` 与显式
`pathway_id="csin00941"`。`archive_path` 指向完整 KGML，`manifest_path` 指向
schema_version=1、provider=KEGG 的 JSON，必须包含 species、pathway_id、resource_id、
release、license、source_url，以及 archive 和 crossrefs 文件记录。两项记录均要求
path、bytes、sha256，archive.format 必须为 KGML。crossrefs 是 KEGG REST 原始无表头
`cpd:CXXXXX<TAB>chebi:数字` 文件。相对路径以 manifest 所在目录为基准。

图只使用明确 substrate/product 反应，不把 relation 当作代谢反应，只有 reversible
才添加反方向。KGML 未提供化学计量、区室和样本通量，这些字段保持未知。多重 ChEBI
映射保留为歧义，不任取第一项。图使用唯一 ChEBI 投影，审计记录被忽略的 relations、
歧义和资源摘要。通过 annotation_candidates_dir 接入 03+04 时，仅对完整且无歧义
InChIKey 对应的 KEGG ID 补充唯一 ChEBI 映射。候选内部冲突时排除对应编号，已有唯一编号与交叉表矛盾时直接报错。保留全部统计背景。
输出目录必须在资源和 manifest 目录之外。

## 外置回归

在项目根目录激活 moa，设置 MOA_REPO_ROOT 为当前项目路径。外置测试位于同级 tests 目录。

```bash
MOA_REPO_ROOT="$PWD" PYTHONPATH="$PWD:$PWD/../tests" python -B -m pytest --import-mode=importlib -p no:cacheprovider ../tests/test_batch16_*.py ../tests/test_batch15_pathway.py ../tests/test_b_pathway_migration.py ../tests/test_step13_enrichment_analysis.py ../tests/test_step14_pathway_analysis.py ../tests/test_pathway_input_connection.py
```
