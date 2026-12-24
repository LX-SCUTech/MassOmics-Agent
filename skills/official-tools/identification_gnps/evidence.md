# evidence.md — `identification_gnps` 人工查证附录

**B 不读本文件**（`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`）。本文件放完整来源题录、
行号定位、逐条未核实原因，以及本轮对调查报告的独立核对结果。
查证日期：2026-12-18（北京时间）。项目根：`<repo_root>`。
口径：`outputspace/20261218_111029_634698/建设口径卡.md`（§四 必须统一的事实、§五 共享事实主责表）。
调查报告：`reports/22_identification_gnps.md`（439 行，已复核）；复核结论：`复核记录.md` 的「22 · identification_gnps」两节（结论：通过）。
取证件目录：`outputspace/20261218_111029_634698/scripts/identification_gnps/`（3 个探针 + `net/` 22 个文件）。
本轮只写 `skills/official-tools/identification_gnps/{SKILL.md,evidence.md}`；未改任何其他文件、未改工具描述/schema、
未提交 Git、未调用模型 API、**未执行任何真实网络任务或鉴定程序**。

**身份声明**：本入口是 **MOA 自有的操作选择器编排层**，不是 GNPS 平台的功能封装。上游**不存在**名为
「`identification_gnps` 这条流水线」的官方手册；本文不给任何本地默认贴「官方手册」标签。
`library_search`/`classical_network`/`fbmn`/`annotation_propagation` 四条分支**全程按 `[本地]` 编写**，
`[官方]` 只用于 GNPS 文档站的参数表/词表/许可、以及 R/Bioconductor 包这一外部依赖。

---

## 0. 本轮重新核实的代码/目录事实（独立核对，未直接引用报告）

| 断言 | 本轮核对方式 | 结果 |
|---|---|---|
| `operation` 是选择器、恰 4 条路由、未命中唯一路由即 `ValueError: identification_gnps: explicit supported dispatch selection required` | 读 `src/tool_catalog.json` 该条目 `dispatch.selector_parameters=["operation"]` 与 4 条 `routes`；读 `src/tool_catalog.py:175-193` `resolve_dispatch_route` | 一致 |
| 4 条路由的必需顶层输入：`library_search→input_dir`、`classical_network→input_mgf`、`fbmn→input_mgf+input_feature_table`、`annotation_propagation→network_edges_csv+network_nodes_csv`（`annotation_csv` 可选） | 逐条读 `routes[*].required_parameters` / `primary_input` / `additional_inputs` | 一致 |
| 4 条路由 `parameters_required` 均为 `[]` ⇒ 无必填科学参数 | 上列 4 条 route 的 `parameters_required` 字段均为空列表 | 一致 |
| 入口签名 12 参数、`operation`/`output_dir` 必填 | 实读 `frontdoors.py:89-101` | 一致 |
| `library_paths`/`ion_mode`/`offline` **走顶层**、且非 `library_search` 一律 `ValueError` | 实读 `frontdoors.py:117-122`（`options` 过滤 None → `if options and operation != "library_search": raise` → `fixed.update(options)`） | 一致 |
| `library_search` 顶层输入是**目录**，目录内须同时有 `differential_spectra.mgf` 与 `differential_feature_table.csv`，缺任一在建 `output_dir` 之前 `FileNotFoundError` | 实读 `_gnps.py:116-123`（两次 `os.path.isfile(join(...))` 抛 `FileNotFoundError`，`os.makedirs(output_dir)` 在其后） | 一致 |
| **catalog 自相矛盾**：该路由 `primary_input.artifact_type=differential_feature_directory`，同时 `alternative_artifact_types=["mgf_file"]`，而 `contract_note` 与实现都要求目录 | 实读 `src/tool_catalog.json` 该 route 的 `primary_input`（三字段同时存在） | **一致，确认矛盾** |
| `requires_external_runtime=false`，但 `library_search` 需 Rscript + **8 个 R 包** | 实读 `_gnps.py:161-168`：`library(Spectra)`、`library(MetaboAnnotation)`、`library(MsBackendMgf)`、`library(MsBackendMsp)`、`library(dplyr)`、`library(KEGGREST)`（受 `kegg_lookup` 控制）、`library(readr)`、`library(BiocParallel)`；另 `:800-826` 以 `Rscript` 起子进程；`grep -n "library(" _gnps.py` 共 13 处命中（8 个包声明 + 5 处 `search_library` 内部函数定义） | **一致，8 个包数目一致** |
| 5 条隐式库路径是**硬编码本地路径**（非下载） | 实读 `_gnps.py:143-147`：`database_file/GNPS/GNPS-NIH-NATURALPRODUCTSLIBRARY_ROUND2_POSITIVE.msp`、`…_NEGATIVE.msp`、`database_file/MoNA/LC-MS-MS_Positive_Mode.msp`、`…_Negative_Mode.msp`、`database_file/spectraverse-1.0.1.mgf` | 一致 |
| 本检出无 `database_file/` ⇒ 5 条隐式库全缺 ⇒ 默认参数下静默跑 0 个库、写出全 NA 注释表（R 只 WARNING） | `ls -d <repo_root>/database_file` → **不存在**；`_gnps.py:217-223,373-377` 的 R 侧对缺文件只 `cat("WARNING: … skipping")`；`:87` 注释「Explicit resources are authoritative; never fall back to implicit libraries.」 | 一致（**主代理已复核**） |
| `ion_mode` 是**库侧**极性过滤、与显式库互锁 | 实读 `_gnps.py:92-112`（`offline`/`library_paths`/`ion_mode` 全部护栏）与 `:412-433`（库谱极性归一 + 未知极性排除 + 写 `library_polarity_audit.csv`） | 一致 |
| `fbmn` 的 `precursor_ppm` **写死 5** | 实读 `_molecular_networking.py:583` 相似度调用处；`grep` 确认该值不在 `parameters` 键内 | 一致 |
| `fbmn` 的 `min_matched_peaks` 默认 4（官方 6，本入口 `classical_network` 也是 6） | 实读 `_molecular_networking.py:457-461` docstring（「官方默认 6；FBMN 因有定量信息做二次过滤，本实现沿用历史默认 4（见 fbmn_plan.md）」） | 一致 |
| `classical_network` docstring 自陈 MS-Cluster 未实现 | 实读 `_gnps.py:924`「MS-Cluster 谱图预聚类（GNPS 默认开启、合并冗余谱图）当前未实现，属已知限制」 | 一致 |
| 本地 modified cosine 的强度变换 = `sqrt` + 全谱 L2 归一化 | 实读 `src/tools/shared/runtime_helpers.py:184-187`（`np.sqrt(np.maximum(int_array, 0.0))` → `np.linalg.norm` → 归一） | 一致 |
| `quality_engine` 的 QC 别名撞车：`molecular_networking_gnps` 与 `molecular_networking_fbmn` 的 `network.edges.csv`/`network.nodes.csv` 都映射成 `fbmn_edges.csv`/`fbmn_nodes.csv` | 实读 `src/quality_engine.py:896-901`（四行都在 `_QC_TARGET_ALIASES`）；另读 `:909-936` `_qc_producer_tool` 只对 `classical_network`/`fbmn` 映射 legacy 名，映射由 `backend_identity.operation` 驱动 | 一致（**只登记，本轮未改任何文件**；手册已写「不要靠文件名区分两条分支」） |
| `fbmn` 的 capability contract 存在、其余 3 个 operation 为空 | 实读 `src/tool_capabilities.py:272-292`（`capability_contract` 先 `resolve_dispatch_route` 换成 `legacy_tool`，只有 `molecular_networking_fbmn` 有条目） | 一致 |
| 注册描述含 `[Category: library_matching] 04` 前缀与 `Never claims remote GNPS execution` | 实读 `frontdoors.py:161-172` | 一致 |
| 入口不写 `_provenance/`、payload 无参数快照 | `_gnps.py` / `_molecular_networking.py` 无 `write_measurement_provenance` 调用；`_format_tool_result`（`_legacy_result.py:1-176`）只扫产物文件、不写 provenance | 一致 |
| 产物以文件落盘为主，返回 `_format_tool_result` 的文件清单 + `csv_summaries`（列名 + 行数），**不**走 `jsonable` 的 1000 行上限 | 实读 `_legacy_result.py:26-176`（无 DataFrame 行内返回）与 `_result.py:22,53-63`（`INLINE_TABLE_LIMIT=1000` 只作用于 `jsonable`） | 一致 ⇒ 手册写「行内表上限 1000 与本入口无关」 |

---

## 1. 来源题录（四类标签逐条）

### 1.1 `[官方]` GNPS 官方文档站（`ccms-ucsd.github.io/GNPSDocumentation` / 仓库 `CCMS-UCSD/GNPSDocumentation`，页脚日期 2026-04-08）

**本轮建设阶段未重新联网取件**：以下 URL 与逐字摘录全部来自 `reports/22_identification_gnps.md` §2.1 的取证结果
（原件在 `scripts/identification_gnps/net/`，共 22 个文件，2026-12-18 实访），并已由主代理在复核记录中抽核。
访问日期：2026-12-18。

| # | 页面 | URL | 手册引用点（决定性内容） |
|---|---|---|---|
| O1 | GNPS Lexicon | <https://ccms-ucsd.github.io/GNPSDocumentation/lexicon/> | `MS-Cluster : an algorithm used by GNPS to collapse nearly identical MS spectra with the same precursor ion m/z into a single "consensus" or "clustered" spectrum.`；`Spectral cluster: … They are also called "clustered", or "consensus" or "representative" spectrum in the GNPS environment. This is not to be confused with "molecular network cluster"`；`Cosine score : refers to a normalized dot-product … A cosine score of 1 represents identical spectra while a cosine score of 0 denotes no similarity at all.`；`Molecular family: a group of fragmentation spectra that have a high similarity degree.` ⇒ **§1.1 术语辨析的全部依据** |
| O2 | Molecular Networking（经典网络参数表） | <https://ccms-ucsd.github.io/GNPSDocumentation/networking/> | `PIMT` 默认 **2.0**（高分辨推荐 ±0.02）；`FIMT` 默认 **0.5**（高分辨 ±0.02）；`Min Pairs Cos` **0.7**；`Min Matched Peaks` **6**；`Node TopK` **10**（末尾边须「both nodes are within each other's TopK」）；`Minimum Cluster Size` **2**；`Maximum Connected Component Size` **100**；`Score Threshold`（库）**0.7**；`Maximum Analog Search Mass Difference` **100**；`Search Analogs` 默认 Don't Search；`Minimum Fragment Ion Intensity` **0**；`Filter Precursor Ion Window` 默认开启 ±17 Da；**「spectra with fewer than 5 fragment ions will by default not be considered for networking and result in single nodes」**；输入 `mzXML, mzML, and mgf` |
| O3 | Spectral Library Search（库检索参数表） | <https://ccms-ucsd.github.io/GNPSDocumentation/librarysearch/> | `Parent Mass Tolerance` **2.0**；`Ion Tolerance` **0.5**；**`Score Threshold` 0.5**（"Cosine score threshold to make a match"）；`Min Matched Peaks` **6**；`Library Class` Bronze；`Top Hits Per Spectrum` **1**；`Search Analogs` 默认 Don't Search；⚠️ `Proteomics Spectral libraries will not work with GNPS and cause problems` |
| O4 | FBMN Workflow（含 FBMN 参数表） | <https://ccms-ucsd.github.io/GNPSDocumentation/featurebasedmolecularnetworking/> | 输入 = 定量特征表（TXT/CSV）+ `.MGF`（+ 可选 metadata/mzML/Supplementary Pairs）；`PIMT` **0.02**、`FIMT` **0.02**；`Min Pairs Cos` **0.7**；`Min Matched Peaks` **6**；`Maximum shift between precursors` **500**；`Network TopK` **10**（MUTUAL 原文同上）；`Maximum Connected Component Size` **100**（"Use 0 to allow an unlimited number of nodes"）；`Minimum Peak Intensity` **0**；`Filter Precursor Window` ±17 Da 默认开启；**`Score Threshold`（库）0.7**；`Search Analogs` Don't Search；`Maximum Analog Search Mass Difference` **100**；`Top results to report per query` **1**；Supplementary Pairs 表头 `ID1/ID2/EdgeType/Score/Annotation`；**「the LC-MS feature identifier (ID) matches the "SCANS=" number in the MGF file」** |
| O5 | MolNetEnhancer | <https://ccms-ucsd.github.io/GNPSDocumentation/molnetenhancer/> | 两步工作流；输入是 **GNPS job ID**（必需）+ **NAP / DEREPLICATOR / VARQUEST / MS2LDA.org job ID**（可选）⇒ 官方侧是 job 集成、**本入口只能喂本地表**；输出列 `CF_subclass`/`CF_subclass_score`/`CF_superclass`/`CF_class`…；**分数定义原文**：「a hypothetical molecular family consisting of 6 nodes, for which chemical structural information could be retrieved for a total of 4 nodes … classified as 'flavonoids' at the chemical class level … with a score of 0.375, which translates to the majority of the putative structural annotations within this molecular family (**2.25 nodes out of 6**)」⇒ **`CF_*_score` = 家族内占比** |
| O6 | Downloading Reference Spectral Libraries | <https://ccms-ucsd.github.io/GNPSDocumentation/downloadlibraries/> | 库下载格式 = "**MGF version** of the spectral library"；库谱 MGF 头字段实例 `PEPMASS/CHARGE/MSLEVEL=2/IONMODE=Positive/NAME=/SMILES=/INCHI=/LIBRARYQUALITY=3/SPECTRUMID=CCMSLIB…/SCANS=1`；**License 原文**：「All GNPS Reference spectra contributed directly to GNPS by default will have the **CC0** license. Third party libraries imported may not conform to the CC BY license and **should be verified by users**.」 ⇒ 手册 §5 / 许可口径的唯一依据 |
| O7 | Molecular Networking Theory | <https://ccms-ucsd.github.io/GNPSDocumentation/massspecbackground/networkingtheory/> | 谱图对齐与 alignment score；`Alignment Score Filtering`:「Generally, the default of cosine of 0.7 and 6 minimum matches peaks reduces the number of false positive alignments tremendously.」；`Neighbor Top K`: 双向互排；`Connected Component Max Size`: 「iteratively breaks up large hairball networks by removing the lowest scoring alignments (by cosine score) first」；`Limitation`: 多重修饰（需中间分子桥接） |
| O8 | FBMN – Ion Identity Networking | <https://ccms-ucsd.github.io/GNPSDocumentation/fbmn-iin/> | 官方页面实访成功，内容为本入口**未实现**的 IIN（峰形相关分群 + 加合物网络）⇒ 用于界定「本入口没有 IIN」 |
| O9 | Molecular Networking Files | <https://ccms-ucsd.github.io/GNPSDocumentation/networkingfiles/> | **页面主体仍是占位文字**（`ClusterInfo ¶ Lorem Ipsum`、`ClusterSummary ¶ Lorem Ipsum`、`Library Identifications ¶ Lorem Ipsum`）⇒ 官方对网络输出文件的**字段级说明本轮不可得**；**这是页面尚未写完，不是「官方没有说明」** |
| O10 | Libraries List | <https://ccms-ucsd.github.io/GNPSDocumentation/gnpslibraries/> | 库清单与简介；页内**无 MSP 格式说明、无许可说明**（许可在 O6） |
| O11 | GNPS API | <https://ccms-ucsd.github.io/GNPSDocumentation/api/> | 结果 `result_json.jsp?task=<id>&view=<view>`、状态 `status_json.jsp?task=<id>`、参数 `ManageParameters?task=<id>`；库谱 `https://external.gnps2.org/gnpslibrary`；结构服务 `structure.gnps2.org/{smiles,inchi,inchikey,formula,structuremass,adductcalc,classyfire}` ⇒ 「要远程该去哪」的指引，**本入口完全不实现** |
| O12 | GNPS File Upload | <https://ccms-ucsd.github.io/GNPSDocumentation/fileupload/> | 上传走 FTP `massive-ftp.ucsd.edu` 或浏览器（≤20 MB）⇒ 要在 GNPS 上算必须先上传 + 提交 job，本入口**没有**这一步 |

**导航核对页（不引用为证据）**：`gnps_index.html`、`gnps_networkingviews_.html`、`gnps_developers.html`。
**本轮删除的失败/重复件**：`gnps_files_.html`(404)、`gnps_libraries.html`(404)、`gnps_developers_.html`(重复件)、
`pmc_watrous_2012.html` 首次误命中 PMC3382508（已改 E-utilities 定位 PMC3387089）、若干首轮 404/429 的 Crossref 空件。

### 1.2 `[官方]` 本地外部依赖（R / Bioconductor）

| 项 | 核实结果 | 定位 |
|---|---|---|
| `library_search` 的 R 侧 8 个包 | `Spectra`、`MetaboAnnotation`、`MsBackendMgf`、`MsBackendMsp`、`dplyr`、`KEGGREST`（`kegg_lookup=False`/`offline=True` 时不加载）、`readr`、`BiocParallel` | `_gnps.py:161-168`（本轮实读） |
| 打分函数 | `CompareSpectraParam(ppm=prec_ppm, tolerance=frag_tol, requirePrecursor=include_precursor, FUN=MsCoreUtils::ndotproduct)` | `_gnps.py:290-295`（报告取证；`probe_static_facts.json` 的 `ndotproduct` 命中 1、`matchSpectra` 3、`sqrt` 0） |
| 并行 | `MulticoreParam(workers)`，`n_cores=None` ⇒ `max(1, detectCores()-1)` | `_gnps.py:202` |
| 本机可加载性 | 主代理已复核：moa 环境 R 4.4.3，8 个包 `requireNamespace=TRUE`（`<conda_env>/moa/bin/Rscript` 存在；系统 `PATH` 上 `which Rscript` 为空） | `复核记录.md`「22 号补充复核」 |
| **未取得** | 上述包的**官方文档/vignette** 本轮未取（无 `MsCoreUtils::ndotproduct` 官方页），⇒ 见 §3 未核实 6 | — |

### 1.3 `[论文]` 方法论文

| # | 题名 | 作者 | 年份/卷页 | DOI / PMC | 本轮状态 |
|---|---|---|---|---|---|
| P1 | *Sharing and community curation of mass spectrometry data with Global Natural Products Social Molecular Networking* | Wang M, Carver JJ, Phelan VV, Sanchez LM, Garg N, Peng Y, et al. | 2016-08，Nat Biotechnol **34(8):828-837** | **10.1038/nbt.3597**；PMC5321674 | **PMC 全文已取**（`net/pmc_gnps_2016.html`）。原文：`all MS/MS spectra are clustered with MSCluster such that MS/MS spectra found to be identical are merged into a consensus spectrum`；库检索 `normalized dot product` + `maximum bipartite matching`；判据 `same precursor charge state, precursor m/z within a user defined Thompson tolerance, share a minimum number of matched peaks, and exceed a user-defined minimum spectral match score`；注释分级 Gold/Silver/Bronze |
| P2 | *Feature-based molecular networking in the GNPS analysis environment* | Nothias L-F, Petras D, Schmid R, Dührkop K, Rainer J, Sarvepalli A, et al. | 2020-08-24，Nat Methods **17(9):905-908** | **10.1038/s41592-020-0933-6** | 题录已核（Crossref）；**全文未取回** ⇒ 数值细节不进参数栏 |
| P3 | *Mass spectral molecular networking of living microbial colonies* | Watrous J, Roach P, Alexandrov T, Heath BS, Yang JY, Kersten RD, et al. | 2012-05-14，PNAS **109(26)**（PMC 页面 E1743-E1752） | **10.1073/pnas.1203689109**；PMC3387089 | **PMC 全文已取**。原文：`a minimum of six matching fragment ions … with similarity determined by using a modified cosine calculation that takes into account the relative intensities of the fragment ions as well as the precursor m/z difference`；`each spectrum is allowed to connect to its top K scoring matches (we typically allow a maximum of 10 connections per node) … retained only if in the top K for both paired spectra`；`Cosine threshold values are usually set between 0.5 to 0.7 whereby a cosine value of 1.0 indicates identical spectra` |
| P4 | *MolNetEnhancer: Enhanced Molecular Networks by Integrating Metabolome Mining and Annotation Tools* | Ernst M, Kang KB, Caraballo-Rodríguez AM, Nothias L-F, Wandy J, Chen C, et al. | 2019-07-16，Metabolites **9(7):144** | **10.3390/metabo9070144** | 题录已核；**全文未取回**（其 0.375 分数口径由官方页 O5 原文给出，更硬） |

**论文层的使用边界**：(a) 论文只用于「cosine = 归一化点积」「modified cosine 考虑相对强度与前体差」「TopK 双向」「≥6 匹配碎片离子」这类**原理层**表述；
(b) 论文的实验设置（如 P1 的 0.8/0.65 网络统计、P3 的 0.5–0.7 阈值区间）**不是官方建议、不是本入口参数默认**；
(c) `skills/software-params/` 三张论文卡（`gnps/wang-2016-gnps`、`cosine/watrous-2012-modified-cosine`、`molnetenhancer/ernst-2019-molnetenhancer`）
中 `source_check: primary_text_partial` 的项目（如 P3 的「1.0 Da / 0.3 Da 容差」「质量差 <45% 且最多 400 Da」）**一律不进手册**；
(d) 本手册**不**放在 `skills/software-params/`（`tests/test_b_decision_evidence.py::test_paper_cards_are_never_tool_manuals` 要求该目录 `tool_manuals` 为空）。

### 1.4 `[本地]` MOA 实现与契约（本轮实读的行号定位）

| 文件 | 定位 | 内容 |
|---|---|---|
| `src/mcp_server/registrations/frontdoors.py` | `:60-63` | `GNPSOperation = Literal["library_search","classical_network","fbmn","annotation_propagation"]` |
| 同上 | `:89-101` | 入口签名（12 参数）＋ `resolve_run_dir(output_dir)` |
| 同上 | `:102-122` | `_route` 唯一命中 → `missing`/`unexpected` 校验 → `options`（`library_paths`/`ion_mode`/`offline` 过滤 None）→ 非 `library_search` 报错 → `fixed.update(options)` |
| 同上 | `:123-124` | `_dispatch(..., {"operation": operation, "remote_GNPS": False})` |
| 同上 | `:161-172` | `register_identification_frontdoors`，注册描述含 `[Category: library_matching] 04` 与 `Never claims remote GNPS execution` |
| `src/tool_catalog.json` | 该条目 | `requires_external_runtime:false`、`backend`、4 条 `limitations`、`primary_input`（顶层 `spectra_directory`）、4 条 `routes`（`library_search` 那条含 `alternative_artifact_types:["mgf_file"]` 与 `contract_note`） |
| `src/tool_catalog.py` | `:175-193` | `resolve_dispatch_route`：恰好命中一条路由，否则 `ValueError` |
| `src/tools/identification/_gnps.py` | `:87` | 「Explicit resources are authoritative; never fall back to implicit libraries.」 |
| 同上 | `:92-112` | `ion_mode`/`offline`/`library_paths` 全部护栏（9 条）+ `offline` 强制 `kegg_lookup=False` |
| 同上 | `:116-123` | 输入前置校验（两个固定文件名）；`os.makedirs` 在其后 |
| 同上 | `:133-140` | `_find_file_in_run(..., "ramclust_clusters.csv")`；找不到只打 WARNING |
| 同上 | `:143-147` | 5 条隐式库硬编码路径 |
| 同上 | `:161-168` | 8 个 `library(...)` |
| 同上 | `:202`、`:217-223`、`:373-377` | `n_cores` 默认 worker 数；缺库文件只 `cat("WARNING: … skipping")` |
| 同上 | `:229-259`、`:290-295` | 查询谱读取与 ID 顺序；`CompareSpectraParam(..., FUN=MsCoreUtils::ndotproduct)` |
| 同上 | `:412-433`、`:471-478` | 库谱极性过滤 + `library_polarity_audit.csv`；`explicit_libraries` 分支 |
| 同上 | `:537-539`、`:560-565`、`:575-581` | 极性审计写法；`library_matches_all.csv`；主表列名（无 `tool`/`feature_namespace`/InChIKey） |
| 同上 | `:664-779`、`:780-782` | KEGGREST 在线查询与离线禁用注释 |
| 同上 | `:800-830` | `Rscript` 子进程；末尾 `publish_pathway_candidates(..., tool="GNPS")` |
| 同上 | `:836-1237` | `classical_network`（`:924` MS-Cluster 未实现、`:947-1072` 算法链、`:1100-1237` 产物） |
| `src/tools/identification/_molecular_networking.py` | `:457-461` | `fbmn` 的 `min_matched_peaks=4` 自陈「官方默认 6，本实现沿用历史默认 4」 |
| 同上 | `:521-605`、`:771-782` | `fbmn` 输入校验/交集/边补列；`log2FC` 由组均值反算 |
| 同上 | `:82-85` | 执行顺序与官方的差异自陈 |
| 同上 | `:2660-2694`、`:2902-2942`、`:3076-3259` | `annotation_propagation` 输入校验 / 家族类别共识（`score = round(top_n / max(1, len(comp)), 4)`）/ 产物 |
| `src/tools/shared/runtime_helpers.py` | `:184-187` | `sqrt` + 全谱 L2 归一化 |
| `src/quality_engine.py` | `:896-901`、`:909-936` | QC 别名表（撞车）；`_qc_producer_tool` 只对 `classical_network`/`fbmn` 映射 |
| `src/tool_capabilities.py` | `:272-292` | `fbmn` 的 `parameter_semantics`（`filter_precursor_window`/`max_precursor_shift`/`fragment_tol`/`precursor_tol_da` 语义与被禁用误读） |
| `src/mcp_server/registrations/_legacy_result.py` | `:1-176` | 产物扫描器（文件清单 + `csv_summaries`；`summary` 只读前 3000 字符）；不写 provenance |

### 1.5 `annotation_csv` 列名别名族（本轮按代码核实，供 B 拼表）

- `src/annotation_contracts.py:11-15` 的 `_ALIASES` **只有三组**：
  `feature_id` ← `feature_id|Feature|Feature_ID|id|peak_id|row_id|featureid`；
  `compound_name` ← `compound_name|match|name`；`smiles` ← `smiles|ref_smiles|CanonicalSMILES`。
  匹配前先做 `strip().casefold()` 并去掉 `_` 与空格（`_key`），**同一规范列出现互相冲突的别名会 `ValueError`**。
- **`chemical_class` 不在 `_ALIASES` 里**：它由 `_molecular_networking.py:2727-2729`（节点表）与 `:2761-2763`（注释表）
  按 `("chemical_class","chemical_category","classyfire_class")` **另取首个存在列**，作为**外部类别证据**保留
  （`external_class_map`）⇒ 这类列必须叫这三个名字之一，改名即被忽略。
- 「只给分子式不能分类」的原文：`Annotation table has no usable compound name or SMILES; formula alone cannot classify nodes`
  （`_molecular_networking.py:2759-2760`；另有 `Annotation table requires compound_name / match or smiles / ref_smiles / SMILES` 在 `:2756` 在先）。
- `annotation_col` ≠ `compound_name` 时，以它为准并**丢弃 `match`/`name` 别名列**（`:2746-2751`）。
- `annotation_csv` 可**直接吃** `sirius_annotation_result.csv`（`Feature_ID` + `SMILES` 都在别名族内）⇒ 「结构注释 → 家族传播」的手工通路。

---

## 2. 与 `identification_annotation_consensus` 的分工（主责边界，避免两处重复）

| 共享事实 | 主责手册 | 本手册怎么写 |
|---|---|---|
| GNPS「`consensus` = MS-Cluster 共识谱」术语辨析 | **本文（`identification_gnps`）** | §1.1 全文写清（官方词表原文 + 「同名不同义」提示） |
| GNPS 官方容差/阈值两表（`networking` 经典网络 + `featurebasedmolecularnetworking` FBMN，含 `Recommended Values`） | **本文** | §2 表 + §5 出处；**两页库检索 Score Threshold 数值不同，只登记不裁决** |
| GNPS 库许可（CC0，第三方导入库自行核实）与库下载格式（MGF 版本） | **本文** | §5 `downloadlibraries`；**MoNA/Spectraverse 许可未核实** |
| score 不可跨来源比较 | `identification_annotation_consensus` | §3.3 一句要点 + 指向（不复制正文） |
| `feature_namespace + feature_id` 复合键、满 27 位 InChIKey | `identification_annotation_consensus` | 只在 §3.3 提「本入口产物缺 `tool`/`feature_namespace`/InChIKey」并指向 |
| 候选表 `tool` 字面值（`SIRIUS`/`GNPS` 等）≠ MCP 名 | `identification_annotation_consensus` | §3.3 一句要点 + 指向 |

---

## 3. 未核实（逐条写原因；**不得**写成「官方没有说明」）

1. **官方两页库检索 `Score Threshold` 数值不同**（`librarysearch` = **0.5**；`networking`/`featurebasedmolecularnetworking` = **0.7**）：
   `web_search` 工具本轮不可用（`Authentication Fails … api key invalid`），无法用搜索引擎交叉确认这两处是否分属
   不同设置/不同版本 ⇒ **只登记，不裁决**。手册写「两页官方数值不同」即止。
2. **本地 modified cosine 的强度变换**（`sqrt` + 全谱 L2 归一化，`runtime_helpers.py:184-187`）：
   P1/P3 **PMC 全文**、O2/O4/O7 官方页**均无**该公式明文（P3 全文出现 modified cosine 但只说「takes into account the relative intensities…as well as the precursor m/z difference」）
   ⇒ 只能写「本地程序约定」，**不得**写成 GNPS 官方公式。
3. **GNPS `networkingfiles` 页为 Lorem Ipsum 占位**（O9）⇒ 官方对 `ClusterInfo`/`ClusterSummary`/`Library Identifications`/`GraphML`
   的字段级语义**本轮不可得**。**这是页面尚未写完**，不得据此推断「官方未作说明」。
4. **官方 `.msp` 格式页未找到**（`gnpslibraries`、`downloadlibraries` 均无 MSP 字样；O6 只说库下载是 MGF 版本）
   ⇒「MSP 是本地约定、不是 GNPS 官方库格式」只能标未核实，**不要写成「GNPS 不用 MSP」**。
   同理 **MoNA / Spectraverse 的官方许可与格式页未取得**（只取到 GNPS 自家库的 CC0，O6）；本地靠 fallback 修补 MoNA 的 `PrecursorMZ` CamelCase 字段（`_gnps.py:391-409`）这一点也属本地行为。
5. **P2（Nothias 2020）与 P4（Ernst 2019）全文未取回**（只有 Crossref 题录 + 官方页转述）⇒ 论文数值细节未核实；
   3 篇论文卡里 `source_check: primary_text_partial` 的项目（P3 的容差数值等）不得进参数栏。
6. **`MsCoreUtils::ndotproduct` 的具体实现**：Bioconductor 源码与文档本轮未取 ⇒ 「其强度处理是否与 GNPS 官方 cosine 等价」未核实。
   另：R/Bioconductor **包版本与谱库文件 sha256 本入口都不记录**（`_gnps.py`/`_molecular_networking.py` 未 import `src/tools/shared/reference_library.py` 的 sha256 manifest 机制）⇒ 结果版本敏感、复现困难。
7. **本轮未运行任何真实鉴定程序**（纪律禁止）：`library_search`/`classical_network`/`fbmn` 都没跑过，
   结论仅来自源码阅读 + 参数校验失败探针 + 1 次合成最小 CSV 上的 `annotation_propagation` 小跑
   ⇒ 真实数据规模下的耗时/内存/图形形态未实测。另：`precursor_ppm` 是否被任何官方定义覆盖未核实（官方 PIMT 用 Da）。
8. **`web_search` 整体不可用** ⇒ 无法确认是否存在更新版 GNPS 文档页，也无法交叉确认已知 issue。

---

## 4. 真实能力缺口（只登记，本轮未改任何代码/配置）

1. **catalog 自相矛盾 + 规划/执行判定落差**（本轮复核成立，另有主代理复核）：`library_search` 路由
   `primary_input.artifact_type=differential_feature_directory` 但 `alternative_artifact_types=["mgf_file"]`，
   与 `contract_note` 和 `_gnps.py:116-123` 冲突；`TypePlanner.available({mgf_file}, {"identification_gnps":{"operation":"library_search"}})`
   会返回 `{'identification_gnps'}` ⇒ 规划期判可用、执行期 `FileNotFoundError`。
   且方向不对称：`artifact_compatible("mgf_file","differential_feature_directory")=False`，只靠 `alternative_artifact_types` 兜住。
   **手册已写「必须传目录」。**
2. **`requires_external_runtime=false` 不成立**（`library_search` 实需 `Rscript` + 8 个 R 包）⇒ 手册按 operation 分列依赖，
   不用顶层标志概括。`gnps.py:32-51` 的 `tool_identity` 也把 `executable_here` 标为 `unverified`。
3. **`database_file/` 不在仓库 ⇒ 默认参数下 `library_search` 静默 0 库 + 全 NA 注释表**（最重要缺口）。
   **手册已警告「全 NA ≠ 无匹配」并要求显式 `library_paths`。**
4. **QC 别名撞车**：`quality_engine.py:898-901` 把两个网络分支的 `network.edges/nodes.csv` 都映射成 `fbmn_edges/fbmn_nodes.csv`
   ⇒ 读 QC 证据不能凭文件名区分分支，需看 `backend_identity.operation`。**只登记；手册明确不要依赖该别名。**
5. **`fbmn` 的 `precursor_ppm` 写死 5**（不可传）；**`fbmn` 的 `min_matched_peaks` 默认 4 ≠ 官方 6**。
6. **三条网络/传播路由不产出 `annotation_candidates.csv`**（04→05 通路只由 `library_search` 打通）；
   且 `publish_pathway_candidates` 的 `tool` 恒为 `"GNPS"`、缺 `feature_namespace` 时静默不写 feature view。
7. **`library_search` 产物不能直接喂 `identification_annotation_consensus`**（缺 `tool`/`feature_namespace`/满 27 位 InChIKey，见 §2 分工表）。
8. **MS-Cluster 缺、bipartite 最优匹配改 greedy、执行顺序与官方相反、缺官方两条成网门槛**（≥5 碎片离子、`Min Cluster Size` 2）
   ⇒ 本地网络不等于 GNPS 平台网络；**手册不声称复现平台数值**。
9. **`molnetenhancer` 的化学分类不是 ClassyFire**（无 HTTP 调用、无 ClassyFirePy；本地 RDKit/SMARTS → 名称规则 → 兜底 → `Unknown`），
   `chemical_category`/`class_*` 各列须按 `chemical_classification_source` 读。
10. **`artifact_compatible` 单向**：`compound_annotation_directory → annotated_compound_directory` 为 True、反向 False
    ⇒ `library_search` 的产出（`annotated_compound_directory`）不能顶替 sirius/cfmid 的 `compound_annotation_directory` 期望端。

---

## 5. 与调查报告 / 复核记录的一致性核对

**未发现需要更正的实质结论**；报告与复核记录的所有断言本轮抽核均成立（见 §0 表）。以下三条为本轮补充/写法处理：

1. **补充（非更正）**：报告中 `quality_engine.py`「网络别名撞车」的行号写作 `:898-901`；本轮实读该表述位于
   `src/quality_engine.py` 的 `_QC_TARGET_ALIASES`（`molecular_networking_fbmn` 两行在前、`molecular_networking_gnps` 两行紧随），
   与报告一致；`_qc_producer_tool` 在 `:909-936` 且**只对 `classical_network`/`fbmn`** 映射 legacy 名（报告一一对应，无出入）。
2. **补充（非更正）**：报告 §1.2 说「`_dispatch` 的 `_arguments` 禁止 `parameters` 覆盖显式输入」——
   本轮补一条 B 会撞到的细节：`library_paths`/`ion_mode`/`offline` 在 `parameters` 里**也存在**（生产者签名含它们），
   而外层把它们直接放进 `fixed`；两者只禁止**重叠覆盖**，同名实参由 `fixed` 生效 ⇒ 手册写「必须走顶层，不要放进 `parameters`」，
   并保留报告已指出的 `frontdoors.py:120-121` 护栏文案小瑕（「apply only to library_search」措辞不准）。
3. **口径确认**：报告 §4.3 的「官方两页库检索 Score Threshold 不一致」与复核记录的处理一致（**只登记不裁决**）；
   手册 §4 已把它列为 `[未核实]` 第 1 条，**未**写成「官方没有说明」。


### 当前批次校正（2026-12-24）

此前行号和现况反映 2026-12-18 的源码，只作为历史审查记录保留，不证明当前实现。第十二批已修订 FBMN 倍数来源、缺失坐标和零值，GNPS 候选编号与极性保真，KEGG 查询不再以首个结果覆盖身份。当前验收证据见 第十二批逐文件审查.md。
