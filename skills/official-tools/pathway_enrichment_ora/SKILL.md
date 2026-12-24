---
name: pathway_enrichment_ora
kind: tool_documentation
description: pathway_enrichment_ora 的 B 参数决策参考——05 ORA 单方法入口的 5 条显式 backend×database 路由及其统计生产者（1 个纯 Python 超几何 / 4 个 R clusterProfiler::enricher / Reactome 官方在线服务）、逐路线资源要求、05 公共输入契约与 ID 命名空间；来源为上游官方文档与源码、方法论文题录、MOA 本地实现契约。
tools:
  - pathway_enrichment_ora
---

# pathway_enrichment_ora — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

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

[本地] ORA、GSEA、Mummichog 通过 `parameters.annotation_candidates_dir` 传入候选；topology、network 用顶层 `annotation_candidates_dir`。双输入的 `input_dir` 提供 03 全量统计表，04 提供 `annotation_candidates.csv` 或显式候选文件。使用各自来源的 `feature_namespace + feature_id` 和同一比较，保留全部候选，仅采用完整且唯一的 InChIKey27 与无歧义编号。04 的 P 值不能替换 03 统计结果。

- ORA 入选依据依次为 selected、上游 joint_selected 视图、significant、原始 P 阈值。仅在用 P 值筛选时要求每个可检验特征提供 [0,1] 内有限值，明确标为 untestable 的缺失值仅保留背景。离线 ORA 的映射审计与 R 使用同一份去重成员表。双输入的 tested_background 记录真正参与检验的背景和查询，顶层保留原请求口径。clusterProfiler KEGG 的顶层沿用检验交集，原请求另存 requested_background。Reactome 默认映射限人类 v98，自备映射按实际清单核对并记录物种和版本。GSEA 只使用全量排序，不要求筛选标记。Mummichog 以实际 P 值构建显著集。
- 双输入检查 `pathway_input_audit.json`、`pathway_statistics_background.csv`、`pathway_annotation_candidates.csv`、`pathway_statistics_annotation_join.csv`。ORA 另有 `pathway_mapping_audit.csv`。单输入按 `src/result_tables.py` 的 annotation 或 enrichment_query 角色选表，遇歧义给具体文件，不把单输入当成已做 03+04 关联。
- DA、Impact 等辅助证据保留各自定义。只有同物种、版本、比较和成员背景匹配时才可合并展示。富集不能直接证明激活方向或代谢通量。

## 4. 未核实

[未核实] 本次部署的资源、第三方服务和可执行版本需按运行证据核对。合成映射只能验证计算与交接，无法证明真实样本的生物学效应。上游版本与查证限制见 evidence.md。

## 5. 主要来源

- [官方] clusterProfiler 参考手册 4.22.1（`enricher` 页：`pvalueCutoff=0.05`、`pAdjustMethod="BH"`、`qvalueCutoff=0.2`、`minGSSize=10`、`maxGSSize=500`、`universe` 缺省= TERM2GENE 全库；`qvalueCutoff` 三重条件）— <https://bioconductor.org/packages/release/bioc/manuals/clusterProfiler/man/clusterProfiler.pdf>（访问 2026-12-18）
- [官方] clusterProfiler 包页（Bioconductor 3.24 = 4.22.1，DOI 10.18129/B9.bioc.clusterProfiler，Artistic-2.0）— <https://bioconductor.org/packages/release/bioc/html/clusterProfiler.html>
- [官方] yulab-smu 在线书 §5「Enrichment foundations: ORA and GSEA」（超几何上尾公式；`universe must be a character vector`）、§16「Universal enrichment
  analysis」（"The user owns ID consistency, annotation completeness, term naming, universe choice, and provenance"）— <https://yulab-smu.top/biomedical-knowledge-mining-book/enrichment-foundations.html>、<…/universal-enrichment.html>
- [官方] Reactome Analysis Service（提交格式、`AnalysisService/identifiers/` 端点、chEBI 为支持标识符、`pValue`/`fdr` 字段）— <https://reactome.org/dev/analysis>；Reactome 用户指南「hypergeometric distribution… corrected for false discovery rate using the Benjamani-Hochberg method」— <https://reactome.org/userguide/analysis>
- [官方] Reactome License（data 及衍生数据 **CC0**）、Download data（ChEBI2Reactome / ChEBI2Reactome_All_Levels）— <https://reactome.org/license>、<https://reactome.org/download-data>
- [官方] KEGG API（REST）文档（"only for academic use by academic users"、"limit your API calls up to 3 times per second"、"Convention of map number prefix: map - Reference pathway … org - Organism-specific pathway"）— <https://www.kegg.jp/kegg/rest/rest.html>、<https://www.kegg.jp/kegg/kegg3.html>
- [官方] MetaboAnalystR `R/enrich_stats.R::CalculateHyperScore` master（`phyper(hit.num - 1, …, lower.tail = FALSE)`、`p.adjust(…,"holm")`/`("fdr")`、`hit.num > 0` 过滤、`msea_ora_result.csv` 列名）— <https://github.com/xia-lab/MetaboAnalystR/blob/master/R/enrich_stats.R>
- [论文] Wu T, Hu E, Xu S, … Yu G (2021) *The Innovation* 2(3):100141, **10.1016/j.xinn.2021.100141**；Yu G et al. (2012) *OMICS* 16(5):284-287, **10.1089/omi.2011.0118**
- [论文] Xia & Wishart (2010) *NAR* 38(W):W71-W77, **10.1093/nar/gkq329**；Chong & Xia (2018) *Bioinformatics* 34(24):4313, **10.1093/bioinformatics/bty528**；Pang et al. (2024) *NAR* 52(W1):W398, **10.1093/nar/gkae253**；Gillespie et al. (2022) *NAR* 50(D1):D687, **10.1093/nar/gkab1028**
- [本地] `src/tools/pathway_enrichment/{ora.py,_enrichment.py,_database_ora.py,_input_evidence.py}`、`src/mcp_server/registrations/frontdoors.py:137-147,175-177`、
  `src/mcp_server/registrations/pathway_enrichment.py:130,151,172,191,217`（逐入口签名，用于 §3.4 的形状照）、
  `src/quality_engine.py:471-560`、`src/tool_catalog.json`（5 条 routes）；完整题录、逐条定位与本轮探针见同目录 `evidence.md`。
