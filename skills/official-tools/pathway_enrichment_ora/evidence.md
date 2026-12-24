# `pathway_enrichment_ora` — 查证附录（evidence）

## 1. 本地契约核对（2026-12-24）

下列调用和输出依据当前源码。上游取证日期与版本沿用原始文献记录，未重新访问远程资料。相关外置回归见 tests/test_batch15_pathway.py 和第十五批独立台账。

### 调用入口

[本地] 公开入口由 `src/mcp_server/registrations/frontdoors.py` 调用 `ora.py`。顶层需要 `input_dir`、已分配的 `output_dir`、`backend` 和 `database`，其余参数放在 `parameters` 内。五条路线如下。

| backend | database | 计算与资源 |
|---|---|---|
| metaboanalyst_style | kegg | Python 超几何上尾检验，使用本地 KEGG 映射，计算 Holm 和 BH-FDR |
| clusterprofiler | kegg | R enricher，使用 compound_pathway_tsv 或带来源清单的默认 KEGG 快照 |
| clusterprofiler | hmdb | R enricher，使用 hmdb_pathway_tsv 或本地 hmdb_pathway.tsv |
| clusterprofiler | biocyc | R enricher，使用 biocyc_pathway_tsv 或本地 biocyc_pathway.tsv |
| reactome | reactome | 单输入可用在线 Analysis Service，离线使用 R enricher 和 reactome_pathway_tsv 或默认映射 |

### 参数

[本地] `pvalue_cutoff` 默认 0.05，单输入 Python ORA 用它选择原始 P 小于阈值的化合物。数据库单输入以提交的编号为查询。四库离线共用 `_database_ora.py` 中的 `_run_ora_enricher`，默认 `padj_method=BH`、`qvalue_cutoff=0.1`，`top_n=15` 控制摘要。通路规模默认 `min_gs=3`、`max_gs=500`。这些是本地接口默认值。上游 enricher 默认最小集合为 10，q 值阈值为 0.2。根据真实背景和目标选择参数，记录所选路线。

- KEGG 需要真实编号，`mass_ppm` 无法启用质量推断。双输入可成对提供 `local_compound_key_tsv` 和 `local_kegg_cross_tsv` 核对完整结构键。
- HMDB 单输入按行核对直接编号、精确 SMILES 与 KEGG 对应关系，歧义不得任取一项。BioCyc 使用明确的数据库编号，按映射成员核对。
- Reactome 默认 `species=Homo sapiens`、`use_online=True`、`timeout=15` 秒。双输入、指定观测背景或明确离线时使用本地映射。在线模式固定使用官方服务的 BH 校正，非默认 `padj_method`、`qvalue_cutoff`、`min_gs`、`max_gs` 或显式本地映射参数会报错，应切换 `use_online=False`。自备映射需要同名追加 `.manifest.json`，核对 species、release、sha256。联网错误、无效 JSON、坏的 pathways 记录都会失败，不能改换统计背景继续。在线服务使用自身统计方法，不能把 found/total 写成查询命中比例。

### 边界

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

## 2. `[官方]` 来源（全部 2026-12-18 访问；落盘在 `scripts/pathway_enrichment_ora/`）

| # | 条目 | URL / 版本 | 实际用到的内容 |
|---|---|---|---|
| S1 | Bioconductor clusterProfiler 官方参考手册 | <https://bioconductor.org/packages/release/bioc/manuals/clusterProfiler/man/clusterProfiler.pdf>（**4.22.1**） | `enricher` 页（第 18-19 页）签名与默认值；`universe`「If missing, the all genes listed in the database (eg TERM2GENE table) will be used as background」；`pvalueCutoff`「adjusted pvalue cutoff on enrichment tests to report」；`qvalueCutoff` 三重条件原文；`pAdjustMethod` 8 个取值 |
| S2 | Bioconductor clusterProfiler 包页 | <https://bioconductor.org/packages/release/bioc/html/clusterProfiler.html>（BioC 3.24 / 4.22.1，DOI 10.18129/B9.bioc.clusterProfiler，Artistic-2.0）+ 归档页 3.18（4.10.1） | 包概述（ORA+GSEA 均支持）、版本与许可 |
| S3 | yulab-smu 在线书 §5 Enrichment foundations | <https://yulab-smu.top/biomedical-knowledge-mining-book/enrichment-foundations.html> | 超几何上尾公式；`universe must be a character vector`（否则静默回退默认背景、逐条 p 值漂移；4.21.2 起给 warning）；§5.2.3 ORA vs GSEA 选择（"ORA has almost no power on a short list"、"ORA has literally nothing to test"） |
| S4 | 同上 §16 Universal enrichment analysis | <…/universal-enrichment.html> | "The user owns ID consistency, annotation completeness, term naming, universe choice, and provenance"；"universe should be the proteins detected in your experiment, not the entire proteome. … Passing the whole proteome instead inflates the significance of everything."；unmapped proteins "silently dropped" |
| S5 | Reactome Analysis Service（Developer's Zone） | <https://reactome.org/dev/analysis> | 提交格式（首行 `#`、一列即可做 ORA）、端点 `AnalysisService/identifiers/`、支持 chEBI 标识符、`pValue`/`fdr`/`entities` 字段、token 7 天 |
| S6 | Reactome Analysis Tools 用户指南 | <https://reactome.org/userguide/analysis> | "Over-representation analysis is a statistical (hypergeometric distribution) test…"；"corrected for false discovery rate using the Benjamani-Hochberg method"；"ChEBI IDs for small molecules"；`Entities found/… /FDR` 列定义 |
| S7 | Reactome License | <https://reactome.org/license> | Data 及衍生数据 **CC0**，"Attribution is encouraged but not required"；软件 Apache 2.0 |
| S8 | Reactome Download data | <https://reactome.org/download-data> | ChEBI→pathways 文件 `ChEBI2Reactome.txt` / `ChEBI2Reactome_All_Levels.txt`（本地 v98 映射的来源） |
| S9 | Reactome AnalysisService 活体探测（2026-12-18） | `POST` → 脚本内 <https://reactome.org/AnalysisService/identifiers/?species=Homo%20sapiens&resource=TOTAL&includeDisease=true>；`GET` 同 URL → `405` | **200** 响应结构（`summary`/`pathways`/`resourceSummary`/`identifiersNotFound`）；⇒ 源码注释「2026-08-26 实测 404」**属过期时点差异**。仅证端点可达，不等于标识符被接受 |
| S10 | KEGG API (REST) 文档 | <https://www.kegg.jp/kegg/rest/rest.html>（Last updated June 17, 2026） | "made available only for academic use by academic users… limit your API calls up to 3 times per second" |
| S11 | KEGG Objects / KEGG Identifier | <https://www.kegg.jp/kegg/kegg3.html> | "Convention of map number prefix: map - Reference pathway … org - Organism-specific pathway map"（本地库是 generic `mapNNNNN`） |
| S12 | MetaboAnalystR 官方仓库源码 | <https://github.com/xia-lab/MetaboAnalystR/blob/master/R/enrich_stats.R>（master，无版本标签） | `CalculateHyperScore`：`phyper(hit.num - 1, …, lower.tail = FALSE)`、`p.adjust(…,"holm")`/`("fdr")`、`res.mat[hit.num > 0, ]`、`msea_ora_result.csv` 与列名 `total/expected/hits/Raw p/Holm p/FDR`；`method` 另有 `fisher`/`mummi_like`/`gsea_like`（**本地未实现**） |
| S13 | MetaboAnalyst 官方教程（官方站链接的 PDF） | `5_Enrichment_Analysis.pdf`（**MetaboAnalyst 5.0**，文档自标 2022-07-12） | §5.4 结果界面（Enrichment Ratio、dot plot、summary table）——**教程只讲操作、无公式/背景/FDR 小节** |
| S14 | MetaboAnalyst 站点首页 | <https://metaboanalyst.ca/>（页面自报 **6.0**） | 可取的 `/docs/*.xhtml` 只有 About/Databases/Format/Tutorials（**无 ORA 统计页**，见 §4） |
| S15 | HMDB 官方站（403）/ BioCyc 官方站（超时） | <https://hmdb.ca/>、`/docs`、`/downloads`；<https://biocyc.org/> | **未取得**（403 / curl 000）→ 见 §4 |

## 3. `[论文]` 题录（经 Crossref / PubMed 核对）

| 论文 | 年刊卷页 | DOI / PMID | 用途 |
|---|---|---|---|
| Yu G, Wang L-G, Han Y, He Q-Y | OMICS 2012;16(5):284-287 | **10.1089/omi.2011.0118** | clusterProfiler 首篇（方法论文） |
| Wu T, Hu E, Xu S, … Yu G（14 位） | *The Innovation* 2021;2(3):100141 | **10.1016/j.xinn.2021.100141** | clusterProfiler 4.0 版本论文 |
| Xia J, Wishart DS | NAR 2010;38(W):W71-W77 | **10.1093/nar/gkq329** | MSEA（官方标注的 ORA/超几何出处） |
| Chong J, Xia J | Bioinformatics 2018;34(24):4313-4314 | **10.1093/bioinformatics/bty528** | MetaboAnalystR |
| Pang Z, … Xia J | NAR 2024;52(W1):W398-W406 | **10.1093/nar/gkae253**；PMID 38587201 | MetaboAnalyst 6.0（**正文无 ORA p 公式/背景定义**：`hypergeometric` 全文检索 0 命中） |
| Gillespie M, … | NAR 2022;50(D1):D687-D692 | **10.1093/nar/gkab1028**；PMID 34788843 | Reactome 资源（资源口径，不含 ORA 推导） |
| Kanehisa M, … | NAR 2017;45(D1):D353-D361 | **10.1093/nar/gkw1092**；PMID 27899662 | KEGG 资源 |
| Wishart DS, … | NAR 2022;50(D1):D622-D631 | **10.1093/nar/gkab1062**；PMID 34986597 | HMDB 5.0 |
| Caspi R, … | NAR 2016;44(D1):D471-D480 | **10.1093/nar/gkv1164**；PMID 26527732 | MetaCyc/BioCyc |
| Karp P, … | Metabolites 2015;5(2):291-310 | **10.3390/metabo5020291** | 生产者 docstring 引用的 BioCyc 计算操作 |
| Subramanian A, … | PNAS 2005;102(43):15545 | **10.1073/pnas.0506580102** | GSEA（仅作 ORA 对照） |

> 线索中三条候选 DOI **不采用**：`10.1002/imt2.161`（Crossref：「Soil enzyme profile analysis…」与 clusterProfiler 无关）、`10.1186/1471-2105-11-212`（"Concept-based query expansion…"）、`10.1186/1471-2105-11-255`（"Chem2Bio2RDF"）。**「Yu 2023 clusterProfiler」不存在。**


## 4. 查证限制

| 项 | 为什么未核实 |
|---|---|
| **HMDB 官方站文字与许可** | `hmdb.ca`、`/docs`、`/downloads` 本轮**全部 HTTP 403**（加 User-Agent 仍 403）→ 官方文档、许可条款、是否提供官方在线富集服务均未取得 |
| **BioCyc 官方站文字与许可** | `biocyc.org` 连接超时（curl 退出码 000）→ 官方文档与许可未取得 |
| **MetaboAnalyst 6.0 的 ORA 统计文档页** | 官方站可取的 `/docs/{About,Databases,Format,Tutorials}.xhtml` 里**没有 ORA 统计小节**；可取教程是 **5.0（2022-07-12）** 且只讲操作；猜测路径 404 → 官网「背景/阈值建议」未取到 |
| **「Yu 2023 clusterProfiler」** | Crossref 未命中 2023 年 clusterProfiler 论文；`10.1002/imt2.161` 是无关论文。**不采用** |
| **clusterProfiler 4.14.0 官方参考手册** | 只取到 4.22.1（release）与 3.18（4.10.1）页；本机 4.14.0 的默认值改以 `formals(enricher)` 实读为据，未与官方 PDF 逐字比对 |
| **Reactome 在线 ORA 的背景/分母/物种默认** | 官方 Analysis Service 页只给字段，未说明其 ORA 背景定义 → 在线结果背景由官方决定、本地无法校验 species；端点 200 是**时点事实** |
| **`qvalue` 列的精确算法** | `qvalue` 包算法与 `qvalueCutoff` 比较方向未逐字核对（官方手册只描述语义） |
| **`padj_method` 非法值的报错文本** | 代码路径明确（透传进 R），本轮未实测非法值 |
| **KEGG `/link/pathway/cpd` 的逐字说明** | 官方 REST 文档有 `/link/pathway/hsa` 例子，未找到 `cpd` 这一参数的原文；「映射语义」有类比、无逐字定位 |
| **PathBank 官方页面** | 未直连 `pathbank.org`；仅读到本地 manifest 自述（"page shown 2019 generated dates"）；`hmdb_pathway.tsv` 的来源仍是快照自述 |
| **真实数据端到端行为** | 本轮只跑合成小输入探针（失败点/报错文本/列结构/摘要行），**未执行真实富集分析** |
| **Karp 2021「Pathway size matters」全文** | 仅 Crossref 题录命中，未逐段核对 → 只能作「提示」，不作依据 |
