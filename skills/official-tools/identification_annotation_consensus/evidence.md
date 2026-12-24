# identification_annotation_consensus — 证据附录（人工查证）

> 本文件 **B 不读**（`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`）。
> 面向主代理与复核者：完整题录、逐行定位、本轮实测记录、逐条未核实原因、与调查报告的差异更正。
> 运行环境：`<conda_env>/moa/bin/python`（Python 3.11.18 / pandas 3.1.2）；访问日期 2026-12-18。
> 调查底稿：`outputspace/20261218_111029_634698/reports/21_identification_annotation_consensus.md`（419 行，已复核）；
> 复核结论：同目录 `复核记录.md` 的「21 · identification_annotation_consensus」一节。
> 建设期只读探针：`outputspace/20261218_111029_634698/scripts/identification_annotation_consensus/build_probe_consensus_doc.py`
> （纯内存小表，**不写盘、不调外部程序、不调模型 API**）；调查阶段 5 个探针与 `net/` 23 个一手来源存件见同目录。

## 1. 归属与本地定位（逐条可回查）

| 层 | 归属 | 定位 |
|---|---|---|
| 注册 `register_identification(mcp)` + `@mcp.tool(name=…)` + 包装函数 `identification_annotation_consensus_tool` | **MOA 自有编排** | `src/mcp_server/registrations/identification.py:25,28-46,80`（04 注册包**只**注册这一个名字） |
| `dataframe_from_table`（行内表 → DataFrame、拒重复列名） | **MOA 自有** | `src/mcp_server/registrations/_result.py:117-141` |
| `build_candidate_consensus_evidence`（委托 + 追加证据） | **MOA 自有** | `src/tools/identification/consensus.py:237-289` |
| **唯一算法** `build_annotation_consensus` | **MOA 自有** | `src/annotation_contracts.py:172-202`（`tool_catalog.json` 的 `backend` 即指它） |
| 共识判定 `annotation_consensus`（四态、groupby、身份） | **MOA 自有** | `src/annotation_contracts.py:110-169`（`groupby(["feature_namespace","feature_id"], sort=False, dropna=False)` 在 `:152`） |
| 别名归一 `normalize_annotations` / `normalize_annotation_candidates` | **MOA 自有** | `:22-46` / `:49-59`（`require_identity=False` ⇒ **不要求** InChIKey/SMILES/ref_id） |
| `normalize_inchikey`（只收满 27 位） | **MOA 自有** | `src/table_contracts.py:188-193`（正则 `[A-Z]{14}-[A-Z]{10}-[A-Z]`） |
| `feature_namespace` 强制 | **MOA 自有** | `src/table_contracts.py:223`（`feature_namespace is required for feature identity`） |
| `msi_level` 带出、`tool_agreement`、`_skeleton_diagnostics`、`_skeleton_conflicts` | **MOA 自有 schema** | `consensus.py:214-234` / `:271-283` / `:214-234` / `:182-211` |
| 落盘 / 拒覆盖 / 行内上限 | **MOA 自有契约** | `_result.py:22`（`INLINE_TABLE_LIMIT=1000`）、`:103-114`（`tool_payload`）、`:144-151`（`resolve_run_dir` 只查 `is_dir()`）、`:154-165`（`write_frame`） |
| 执行器默认输出文件名 `result_candidates_long.csv` | **MOA 自有**（A 侧） | `src/module_handoff.py:21-22`（`_OUTPUT_PARAMETERS`）、`:415-421`（`prepare_module_outputs`）；`candidates` 从 CSV 绑成行内表在 `:288-292` |
| `SUPPORTED_CONSENSUS_TOOLS`（19 个方法名，**不参与校验**） | **MOA 自有** | `src/tools/identification/registry.py:334` |
| 各来源 score 的**上游**语义（cosine / CSI:FingerID / CFM-ID / SIRIUS 库匹配） | **上游官方 + 方法论文** | 见 §3、§4 |
| 「把多个工具的候选合并取共识」这件事本身 | **MOA 自有**（上游只有单工具内的共识谱） | 见 §3.1 |

**不做的事**（静态核查，`probe_static_output.json`）：consensus 路径内无 `requests`/`urllib`/`subprocess`；无任何对 score 列的算术
（`arithmetic_tokens_in_consensus_path` 的命中全是函数名/文档字符串）；`groupby` 键集合只有
`['feature_namespace','feature_id']`（`annotation_contracts.py:152`）、`['feature_namespace','feature_id','skeleton']`（`consensus.py:194`）、
`['feature_id','skeleton']`（`consensus.py:222`）、`'feature_id'`（`:76`/`:275`，`best_annotations`/`merge_annotation_sources`，**本入口不可达**）。
consensus 路径全文**无** DOI/PMID/官方链接引用 ⇒ 本地未引用任何上游共识规则。

## 2. 参数与本轮实测

- 快照：`scripts/tool_snapshot.json` 中本入口 **4 个参数**、required = `["candidates","tools"]`（`candidates: Any`、`tools: list[str]`、
  `output_dir: str | None = None`、`candidates_csv: str | None = None`），与 `inspect.signature` 一致。
- 本入口**无可映射到上游软件的参数**，因此**不存在「本地默认 ≠ 上游默认」**；上游相关默认只体现在各来源自己的门槛（§3.2 表）。
- 建设期探针 `build_probe_consensus_doc.py` 复跑结果（全部与调查报告一致）：

| 情形 | 本轮实测结果 |
|---|---|
| `build_annotation_consensus` 返回键 | `agreements, candidates_long, conflicts, evidence`；其中 **`evidence` 只 4 列** `[feature_namespace, feature_id, tool, structure_identity_key]`（`annotation_contracts.py:199-200`） |
| `build_candidate_consensus_evidence` 返回键 | 上述 + `identity_diagnostics, msi_level, skeleton_conflicts, tool_agreement`（8 个）；**MCP 只带出 7 个，`evidence` 不出现在 `result`**（`identification.py:66-77`） |
| 表内来源 ⊄ `tools` | `ValueError: candidate tool column contains a tool outside the requested tools` |
| `tools` 列了但表里无行 | `ValueError: requested tools have no candidate rows: ['sirius']` |
| 无 `tool`/`source`/`platform` 列（含 `library_match_*_result.csv` 形状：只有 `mode`+`ref_inchikey`） | `ValueError: annotation candidates require a named tool column` |
| `cfm_id_annotation_result.csv` 形状（`Feature_ID/Candidate_Rank/Score/Candidate_ID/SMILES/CFM_ID_raw`） | 同上 `ValueError: annotation candidates require a named tool column` |
| `sirius_annotation_candidates.csv` 形状（已带 `tool="SIRIUS"`+`feature_namespace`） | 通过；`tool==["SIRIUS"]`，身份 = 完整 key |
| 表 `tool="SIRIUS"` / `tools=["sirius"]` | `ValueError: … tool outside the requested tools`（**大小写敏感**，无归一） |
| 同名不同表：`platform` 与 `source` 并存 | 反序取列仍按 `tool`→`source`→`platform` 的列扫描；本轮 `platform="gnps"`+`source="sirius"` 只取到 `gnps` ⇒ 报 `requested tools have no candidate rows: ['sirius']`（**来源列也按列顺序取先出现者**） |
| `feature_id` 与其别名并存且值冲突 | `ValueError: Conflicting annotation aliases for feature_id: ['feature_id', 'Feature']` |
| 只有 `id` 列（无 `feature_id`） | 通过，归一成 `feature_id`（两个来源同名 → `agreement`） |
| `Feature_ID`+`Platform`+`ref_inchi_key` 别名 | 通过；原列名保留，另加归一 `tool` 列与 `structure_identity_key` |
| `InChIKey` 与 `ref_inchikey` 并存（值不同） | 按**列顺序**取先出现的：`InChIKey`→`RYYVLZVU…`；`ref_inchikey` 先→`QXZWIOPB…`（**列顺序改变结论**，后者被静默忽略） |
| `feature_id=""` | `ValueError: Annotation feature_id contains empty identifiers` |
| 两个 namespace 同名 `feature_id`、但两个 InChIKey 前缀骨架不同（`nsA/f1`、`nsB/f1`） | `identity_diagnostics` 输出**两行**且都只写 `feature_id="f1"`（**读表时无法区分 namespace**）；`skeleton_conflicts=[]`、`agreements=0`、`conflicts=0` |
| `INLINE_TABLE_LIMIT` 边界（`jsonable` 判定，不落盘） | 1000 行通过；1001 行 `ValueError: identification_annotation_consensus.result[candidates_long] contains 1001 rows (> 1000); export it to the run directory and return the path instead` |
| 同一 feature 行 `Score=0.91`(gnps) 与 `78.4`(sirius) | 两列并列保留、互不污染；行顺序 = 输入顺序 |

**未复跑**（沿用调查阶段探针记录，`scripts/identification_annotation_consensus/probe_*_output.json`）：缺 `feature_namespace` 报错、
`skeleton_conflicts` 去重不报、重复行保留 2 行、`msi_level` 带出 `['2','2']` 且 `msi_changed_by_agreement=false`、
`single_source`/`unresolved` 三张表均空、跨 namespace 不合并、`tools=[""]`/`[]` 报错。

## 3. 官方来源题录与定位（访问 2026-12-18；存件在 `scripts/identification_annotation_consensus/net/`）

### 3.1 「上游没有跨工具候选共识官方手册」—— 决定性依据

- **[官方] GNPS Documentation · Lexicon** <https://ccms-ucsd.github.io/GNPSDocumentation/lexicon/>（存件 `gnps_lexicon.html`）
  —— 原文：`MS-Cluster : an algorithm used by GNPS to collapse nearly identical MS spectra with the same precursor ion m/z into a single "consensus" or "clustered" spectrum.`；
  `Spectral cluster: refers to a fragmentation spectra resulting from the clustering of identical fragmentation spectra. They are also called "clustered", or "consensus" or "representative" spectrum in the GNPS environment.`；
  `Cosine score : refers to a normalized dot-product … A cosine score of 1 represents identical spectra while a cosine score of 0 denotes no similarity at all.`
  ⇒ GNPS 官方语境的 "consensus" = **共识谱**，不是跨工具候选共识；cosine = 归一化点积（0–1）。
- **[官方] GNPS Documentation · Molecular Networking** <https://ccms-ucsd.github.io/GNPSDocumentation/networking/>（`gnps_networking.html`）
  —— `Min Pairs Cos` 默认 **0.7**（"Minimum cosine score for a pair of consensus MS/MS spectra in order for an edge to be formed"）；
  `Min Matched Fragment Ion` 默认 **6**；`Score Threshold` 默认 **0.7**；`Max Connected Component Size` 默认 100。
  ⇒ 这些阈值只约束**共识谱之间的边**，**不约束跨工具候选**，本手册不将其列为本入口取值。
- **[官方] GNPS Documentation · Spectral Library Search** <https://ccms-ucsd.github.io/GNPSDocumentation/librarysearch/>（`gnps_librarysearch.html`）
  —— `Parent Mass Tolerance` 2.0、`Ion Tolerance` 0.5、`Score Threshold` 0.5（"Cosine score threshold to make a match"）、
  `Min Matched Peaks` 6、`Top Hits Per Spectrum` 1、`Library Class` Bronze。库检索**只用 cosine**。
- **[官方] GNPS Documentation · FBMN** <https://ccms-ucsd.github.io/GNPSDocumentation/featurebasedmolecularnetworking/>（`gnps_docs_fbmn.html`）
  —— 同族参数（MS-Cluster fragment tolerance 0.02 Da 高分辨 / 0.5 Da 低分辨；`Score Threshold` 0.7；`Min Pairs Cos` 0.7；`Min Matched Peaks` 6）。
- **[官方] GNPS Documentation · Sirius 说明页** <https://ccms-ucsd.github.io/GNPSDocumentation/sirius/>（`gnps_sirius.html`）
  —— 只有流程性文字，`consensus`/`scores`/`confidence` 命中数均为 0（调查阶段逐词统计）。
- **[官方] GNPS Documentation 首页** <https://ccms-ucsd.github.io/GNPSDocumentation/>（`gnps_docs_index.html`）—— 全页无 `consensus`/`score`。

### 3.2 各来源 score 的官方定义与适用边界

- **[官方] SIRIUS v6 文档 · Methods background** <https://v6.docs.sirius-ms.io/methods-background/>（`siriusdocs_methods-background.html`）
  —— ①`While the CSI:FingerID score is designed to rank different structure candidates for a single feature, it is not well suited to rank the top hits across several features based on their likelihood of being correct.`（**共享事实①的硬依据**，本轮逐字复核确认）；
  ②`The COSMIC confidence score, introduced by Hoffmann et al. …` / `The resulting score is a Platt-probability estimate and thus, ranging from 0 to 1.0. However, it's important to note that this score should not be interpreted as a direct probability of correctness. During evaluation, we found that a score of 0.64 approximately corresponded to a 10% FDR. However, this might vary significantly depending on the specific characteristics of your dataset.`；
  ③分子式打分 = `a combination of the isotope pattern score and the fragmentation tree score`；
  ④`Spectral library matching is performed using the cosine score with squared peak intensities, ignoring the precursor peak.`（**SIRIUS 自己的 cosine 与 GNPS 的 cosine 定义不同**）；
  ⑤`the molecular fingerprint predicted by CSI:FingerID is not inherently connected to a specific structure in an existing molecular structure database`；
  ⑥结构数据库组成 `may vary depending on the version of SIRIUS in use` ⇒ 版本会改变候选集。
- **[官方] SIRIUS 官方 README**（boecker-lab/sirius，branch `stable`）<https://raw.githubusercontent.com/boecker-lab/sirius/stable/README.md>（`sirius_readme.md`）
  —— 版本徽标 **SIRIUS 6.5.4（2026-08-25）**；官方文档指向 `v6.docs.sirius-ms.io`；`SIRIUS integrates a collection of our tools, including CSI:FingerID (with COSMIC), ZODIAC, CANOPUS`。**无** consensus 定义。
- **[官方] SIRIUS 文档首页 / CLI / GUI** <https://v6.docs.sirius-ms.io/>、`/cli/`、`/gui/`（`siriusdocs_a85621.html`、`siriusdocs_cli.html`、`siriusdocs_gui.html`）
  —— CSI:FingerID 结果面板章节；`consensus` 命中 0。
- **[官方] CSI:FingerID / SIRIUS 软件页**（Böcker 组）<https://bio.informatik.uni-jena.de/software/csifingerid/>、`/software/sirius/`（`csifingerid_jena.html`、`sirius_jena.html`）
  —— `CSI:FingerID should be accessed via the SIRIUS application, not via the web page`；无 score 定义。

## 4. 方法论文题录（Crossref 本轮核对；全文 3 篇已取回）

- **[论文·全文已取回] Wang M, Carver JJ, Phelan VV, Sanchez LM, et al. 2016**, *Sharing and community curation of mass spectrometry data with Global Natural Products Social Molecular Networking*, Nat Biotechnol **34(8):828-837**, **10.1038/nbt.3597**（PMC5321674，`pmc_gnps_2016.html`）
  —— `First, all MS/MS spectra are clustered with MSCluster … such that MS/MS spectra found to be identical are merged into a consensus spectrum.` ⇒ **论文里的 "consensus" 同样是共识谱**（全文仅 2 处）；另 `The reliability of annotations defined as Gold, Silver, and Bronze`（注释可信度分级，与本入口的 key 一致性无关）。
- **[论文·全文已取回] Dührkop K, Shen H, Meusel M, Rousu J, Böcker S 2015**, *Searching molecular structure databases with tandem mass spectra using CSI:FingerID*, PNAS **112(41):12580-12585**, **10.1073/pnas.1509788112**（PMC4611636，`pmc_csifingerid_2015.html`）
  —— `For each candidate molecular structure, its fingerprint is scored against the predicted fingerprint; candidate structures are sorted with respect to this score and reported back to the user.` ⇒ score 是「预测指纹 vs 候选指纹」相似度、只用于**同一 query 内排序**；另 `if a tool was unable to process an instance, then all candidates received identical score`（**论文评测约定，不是官方 API 行为**）。
- **[论文·全文已取回] Wang F, Liigand J, Tian S, Arndt D, Greiner R, Wishart DS 2021**, *CFM-ID 4.0: More Accurate ESI-MS/MS Spectral Prediction and Compound Identification*, Anal Chem **93(34):11692-11700**, **10.1021/acs.analchem.1c01465**（PMC9064193，`pmc_cfmid4_2021.html`）
  —— `we used Dice coefficient (This measurement was incorrectly called the "Jaccard Index" in the original CFM-ID papers)`；`our full list of metrics also includes Precision, Recall and a re-weighted version of Stein's Dot Product` ⇒ CFM-ID score 是**谱相似度**指标，与指纹相似度不同量纲；全文 `consensus` 命中 0。
- **[论文·仅题录] Watrous J, Roach P, Alexandrov T, et al. 2012**, *Mass spectral molecular networking of living microbial colonies*, PNAS **109(26):E1743-E1752**, **10.1073/pnas.1203689109** —— **全文未取回** ⇒ 不引用其数值。
- **[论文·仅题录] Ernst M, Kang KB, Caraballo-Rodríguez AM, Nothias L-F, et al. 2019**, *MolNetEnhancer: Enhanced Molecular Networks by Integrating Metabolome Mining and Annotation Tools*, Metabolites **9(7):144**, **10.3390/metabo9070144** —— **全文未取回**。

**与既有 `workflow_reference` 技能卡的关系**：`skills/software-params/{gnps/wang-2016-gnps, sirius/duehrkop-2015-csifingerid, cfm-id/wang-2021-cfmid4, cosine/watrous-2012-modified-cosine, molnetenhancer/ernst-2019-molnetenhancer}` 是**文献层原材料，不是本入口的绑定手册**（47 篇全部 `workflow_reference`、0 篇 `tool_documentation`；`skills/` 下无本入口任何绑定）。本手册**不复制**其中任何数值进参数栏；标 `source_check: primary_text_partial` 的项目一律不引用。

## 5. 未核实（逐条原因）

1. **CFM-ID 官方文档/官网本轮复查仍不可达**：`https://cfmid.wishartlab.com/` 000（建设期本轮再查，`curl --max-time 15` 仍 000）、`/docs/` 000、`github.com/WishartLab/cfmid` 404 ⇒ 「CFM-ID 官方对 `Score` 字段是否有正式定义」**未核实**，只能引方法论文；**不代表官方没写**。
2. **Fiehn/BinBase、METLIN 官方页**：`fiehnlab.ucdavis.edu` 403、`metlin.scripps.edu` 只取到壳页 ⇒ 其鉴定报告规范/分数口径**未核实**。
3. **`sirius-labs.org` / `bright-giant.github.io/sirius` 不可达**（可达的是 `v6.docs.sirius-ms.io` 与 `bio.informatik.uni-jena.de`）⇒ 是否有另一份官方 score 说明未确认。
4. **Watrous 2012（modified cosine）与 Ernst 2019（MolNetEnhancer）全文未取回** ⇒ 不引用其任何数值/定义细节。
5. **`web_search` 本轮不可用**（`Authentication Fails … api key invalid`）⇒ 未做搜索引擎交叉确认（是否有更新官方页/已知 issue）。
6. **GNPS 官方两处 `Score Threshold` 默认值不同**（库检索页 0.5 vs 网络页/FBMN 页 0.7）：很可能分属两个设置，本轮**无法交叉确认** ⇒ 仅登记，不据此给取值。
7. **真实数据未执行**（纪律：不得执行真实鉴定程序）⇒ 1000/1001 行上限、`tools` 完备性、拼表后跑通均为**纯内存小表 + 代码路径**，未在真实多工具候选表上验证规模与形态。
8. **`publish_pathway_candidates`（`consensus.py:31-112`）未执行**：其 CFM-ID 诊断行过滤（`NO_CANDIDATES`/`NO_RANKED_OUTPUT`/`TIMEOUT`/`ERROR` 前缀）、`annotation_candidates.csv` 写入、`annotation_candidates_audit.json`、RDKit 补 InChIKey 均只做代码阅读；且它**不是**本入口的可达路径。
9. **`best_annotations`（`annotation_contracts.py:62-99`）未执行**：只被 `_molecular_networking.py:2754` 调用，本入口不可达；本手册只把它当「本地拒绝跨来源比较分数」的立场旁证。

## 6. 与 `reports/21_identification_annotation_consensus.md` 的差异更正

| 项 | 报告写法 | 本轮建设期复核 | 处置 |
|---|---|---|---|
| SIRIUS 来源能否直接接入 | §3.5.2 / §6.2.2：「生产者原生产物不能直接接入……仓库里没有公开转换入口」（只点名 `library_match_*_result.csv` 与 `cfm_id_annotation_result.csv`） | **部分不成立**：`_de_novo.py:1314-1316` 已在 SIRIUS 收尾调用 `publish_pathway_candidates(…, tool="SIRIUS")`，写出带 `tool`+`feature_namespace` 的 `annotation_candidates.csv`；`_gnps.py:828-830` 对 GNPS 同样调用（`tool="GNPS"`）；`_library_matching.py` 内 `publish_pathway_candidates` 命中 **0** ⇒ 缺口成立范围收窄为 **library_match_\* 与 CFM-ID 的原生产物表**（CFM-ID 的 `publish` 调用只额外写 05 用的 `annotation_candidates.csv`，`cfm_id_annotation_result.csv` 本身仍无 `tool` 列，且无 InChIKey） | **更正写入 `SKILL.md` §3 第 5 条**；报告 §6.2.2 的「三个真实接不上」应改为「library_match_\* 与 CFM-ID 两张原生产物表 + 全仓无公开转换入口」；「SIRIUS 例外」一处与本文一致 |
| `annotation_consensus(...)` 可达性 | §1.3：`annotation_consensus(normalized)`（`:110-169`） | 一致；且 `build_annotation_consensus:189` 以单参数调用它 ⇒ 其内部的 `tools` 分支（`:114-115,120-137`）**本入口不可达**（只被测试使用，本轮 grep 无其它调用点） | 未写入手册（属内部细节），登记于此 |
| 缺 `feature_namespace` 与缺来源列的报错先后 | 报告分别列了两条错，未比较顺序 | **⚠ 建设期结论有误，本轮整改更正**：建设期写成「`validate_feature_keys`（`:127`）在 tool 列/白名单校验（`:178-188`）之前 ⇒ 两者同时缺时报 `feature_namespace` 那条」——**方向相反**。公开入口的真实链是 `build_annotation_consensus` 先做 `tools` 空值（`:176`）、归一化（`:177`）、来源列（`:178-188`），**最后**才在 `:189` 调 `annotation_consensus`→`:127`。两列同时缺时**首条错是 `annotation candidates require a named tool column`**（`:181`）。已实测，见本文件 §8 | **整改项 7：改写 `SKILL.md` §3 第 9 条**（2026-12-18 修补轮） |
| `result` 与底层返回的键集 | §1.4：7 个键（MCP 层） | 一致；另补：底层 `build_annotation_consensus` 还返回 **`evidence`（4 列）**，`build_candidate_consensus_evidence` 返回 8 键，但 **MCP 包装层不带出 `evidence`** | 写入本证据附录 §2（B 不可见项不进 SKILL.md 正文） |
| `tool_catalog.json` / MCP 描述的缺口 | §7.3：描述与 `contract_note` 未写 `feature_namespace` | 复核成立：描述写「必须含 feature_id、具名来源列（tool/source/platform）与结构标识列」，**无 `feature_namespace`**（`identification.py:33-36`）；`tool_catalog.json:1150` 的 `contract_note` 同缺 | 一致，已写入 `SKILL.md` §2.1；**本轮未改描述/目录**（schema 被 `tests/test_b_mcp_exposure.py:37` 哈希钉住） |
| `annotation_candidate_table` 悬空 | §7.3：无任何 producer 产出 | 复核成立：`grep -n annotation_candidate_table src/tool_catalog.json` **只有 `:1149` 一处** ⇒ 消费侧唯一引用、无 producer | 一致，已写入 `SKILL.md` §3 第 5 条补充 |
| `tools` 大小写 | §3.3 表（表 `gnps` / `tools=["GNPS"]` 报错） | 一致；本轮补测反向用例（表 `SIRIUS` / `tools=["sirius"]` 亦报错），并确认 `publish_pathway_candidates` 写入的 `tool` 值是**大写** `SIRIUS` ⇒ 手册须提醒 `tools` 写 `SIRIUS` | **新增**写入 `SKILL.md` §3 第 5 条 |
| 来源列多列并存 | 报告未覆盖 | 本轮实测：`platform="gnps"` 与 `source="sirius"` 并存时只取到 `gnps`（列顺序先出现者），于是 `tools=["gnps","sirius"]` 报 `requested tools have no candidate rows: ['sirius']` | 写入 `SKILL.md` §2.1 行内要点 |
| 一致无更正的部分 | — | 逐条复读后与报告一致：`feature_namespace` 强制（`table_contracts.py:223`）、`tools` 三重语义与无降级（`annotation_contracts.py:174-188`）、来源列必需（`:178-181`）、27 位身份（`table_contracts.py:188-193`）、`candidates_csv` 是执行器输出名（`module_handoff.py:21-22`）、`SUPPORTED_CONSENSUS_TOOLS` 19 个且不校验（`registry.py:334`）、schema 哈希钉住（`tests/test_b_mcp_exposure.py:37`）、`>1000` 行落盘（`_result.py:22`） | 无更正 |

## 7. 纪律与授权边界执行记录

- 本轮只写 `skills/official-tools/identification_annotation_consensus/SKILL.md` 与 `evidence.md` 两个文件；临时探针写到运行目录
  `outputspace/20261218_111029_634698/scripts/identification_annotation_consensus/build_probe_consensus_doc.py`
  （纯内存小表，**未写任何项目数据文件**、未落盘 CSV）。未改任何 `src/`、`plan/`、`tests/`、`skills/software-params/`、台账与工具描述/schema。
- 未提交 Git；未调用任何模型 API；**未执行任何真实鉴定程序**（GNPS/SIRIUS/CFM-ID 一个都没跑）。
- 联网仅作只读复查：`https://cfmid.wishartlab.com/`（000，未取到）与 `https://v6.docs.sirius-ms.io/methods-background/`（200），访问日期 2026-12-18；
  三个「共享事实」段落（`[官方]` score 不可比、复合键+InChIKey27、GNPS consensus=共识谱）均逐字回读存件原文后写入。
- 本手册不写强制科学阈值；`[官方]` 的 GNPS 门槛（0.5/0.6/0.7）与 SIRIUS 的「0.64≈10% FDR」均明确标注为**生产者侧/官方评测值**，不构成本入口取值。

## 8. 整改项 7 附录：`feature_namespace` 与来源列的**真实**检查顺序（2026-12-18 修补轮实测）

> 验收指出 `SKILL.md` §3 第 9 条把 `feature_namespace` 与 `tool`/来源列的实际检查顺序写错了（原写
> `validate_feature_keys`「在之前运行」）。本节给出实读调用链、每个 `raise` 的原文与行号，以及只读合成表探针结果。
> 探针：`outputspace/20261218_174950_962143/scripts/probe_consensus_check_order.py`
> （输出同上目录 `probe_consensus_check_order.out`；纯内存合成表，`tempfile` 未使用——探针**不写盘**，未写任何项目文件、
> 未调外部程序、未调模型 API）。

### 8.1 真实调用链（行号均为本轮实读）

```
MCP 入口 identification_annotation_consensus_tool
  registrations/identification.py:28-46        → dataframe_from_table(candidates)  (:48)
  tools/identification/consensus.py:237-289    → build_candidate_consensus_evidence
      :259-265  重复列名检查  raise ValueError("candidate table has duplicate columns, …")
      :268      → _build_annotation_consensus(candidates, tools=tools)   # 即 build_annotation_consensus
src/annotation_contracts.py:172 build_annotation_consensus
      :174-176  tools 去重/去空    raise ValueError("at least one tool name is required")      ← 第 1 关
      :177      normalize_annotation_candidates(candidates)  → normalize_annotations
                    :39-41 无 feature_id  raise ValueError("Annotation table requires feature_id / …")  ← 第 2 关
                    :43-44 空 feature_id  raise ValueError("Annotation feature_id contains empty identifiers")
      :178-181  来源列查找        raise ValueError("annotation candidates require a named tool column")  ← 第 3 关
      :184-185  白名单子集        raise ValueError("candidate tool column contains a tool outside the requested tools")
      :186-188  完备性            raise ValueError(f"requested tools have no candidate rows: {sorted(missing)}")
      :189      → annotation_consensus(normalized, *, tools=None)
src/annotation_contracts.py:110 annotation_consensus
      :126      normalize_annotation_candidates(frame)
      :127      validate_feature_keys(current, unique=False)          ← 第 4 关（最后一关）
                    table_contracts.py:205-206 无 feature_id  raise ValueError("feature table requires feature_id")
                    table_contracts.py:209-210 空 feature_id  raise ValueError("feature_id must contain non-empty identifiers")
                    table_contracts.py:215-216 空 namespace  raise ValueError("feature_namespace must contain non-empty identifiers")
                    table_contracts.py:223     **缺 namespace**  raise ValueError("feature_namespace is required for feature identity")
      :145-150  取 structure_identity_key（:147-150，**位于 :127 之后**）
```

⇒ **结论（与建设期写法相反）**：`validate_feature_keys`（`table_contracts.py:223`，由 `annotation_contracts.py:127` 调用）
是**最后一关**，**不是**在 tool 列/白名单校验（`:178-188`）之前运行。两者同时缺时**首条错属来源列**。
「`:189` 调用 `:127`」这句本身对，但由它推出的先后结论错了——`:189` 位于 `:178-188` **之后**。

### 8.2 探针结果（`probe_consensus_check_order.py` 实跑，逐条为**第一条**抛出的错误）

| # | 合成表 | 入口 | 首条错误（原文） | raise 站点 |
|---|---|---|---|---|
| ① | 无 `feature_namespace` + 无来源列 | `build_annotation_consensus` | `ValueError: annotation candidates require a named tool column` | `annotation_contracts.py:181` |
| ① | 同上（**= MCP 真实路径**） | `build_candidate_consensus_evidence` | 同上 | `annotation_contracts.py:181`（经 `consensus.py:268`） |
| ② | 只缺 `feature_namespace`（有 `tool`） | `build_annotation_consensus` | `ValueError: feature_namespace is required for feature identity` | `table_contracts.py:223` |
| ③ | 只缺来源列（有 `feature_namespace`） | `build_annotation_consensus` | `ValueError: annotation candidates require a named tool column` | `annotation_contracts.py:181` |
| ④ | 缺来源列 + 有 `structure_identity_key` 列 | `build_annotation_consensus` | 同 ③（身份列**不被读**） | `annotation_contracts.py:181` |
| ⑤ | 缺来源列 + 完全无身份列 | `build_annotation_consensus` | 同 ③（**不报**身份列缺失） | `annotation_contracts.py:181` |
| ⑥ | 同时缺两者，直调 `annotation_consensus` | `annotation_consensus(both_missing)` | `ValueError: feature_namespace is required for feature identity` | `annotation_contracts.py:127` → `table_contracts.py:223` |
| ⑦ | 只缺 `feature_namespace`，直调 | `annotation_consensus` | 同上 | `annotation_contracts.py:127` → `table_contracts.py:223` |
| ⑧ | 基线两列齐全（gnps+sirius 同一 InChIKey） | `build_candidate_consensus_evidence` | **通过**；返回 8 键、`agreements` 1 行 | — |
| ⑨ | 缺来源列 + `tools=[""]` | `build_annotation_consensus` | `ValueError: at least one tool name is required` | `annotation_contracts.py:176` |
| ⑩ | 缺 `feature_namespace` + 缺 `feature_id` | `build_annotation_consensus` | `ValueError: Annotation table requires feature_id / Feature / Feature_ID` | `annotation_contracts.py:41`（经 `:177`） |
| ⑪ | `feature_namespace` 列存在但为 `""` | `build_annotation_consensus` | `ValueError: feature_namespace must contain non-empty identifiers` | `table_contracts.py:216` |
| ⑫ | `normalize_annotation_candidates` 是否碰 `feature_namespace` | 直调 | **不校验**：返回列 `['InChIKey','Score','feature_id']`（无 namespace 相关检查） | — |

**要点**：
- ⑥ 与 ① 是同一张表、两个入口，结论**相反** —— 差别只在有没有先过 `build_annotation_consensus` 的来源列关。
  B 走的是 MCP 入口 ⇒ 对 B 生效的是 **①**：先报来源列。
- ④/⑤ 说明来源列缺失时身份列**不会被读**：有没有 `structure_identity_key`、有没有任何身份列，报错都相同（`:181`）；
  `structure_identity_key` 在 `:145-150` 才取，位于 `:189` 之后 ⇒ 缺身份列**不报错、也不参与共识**。
- ⑨/⑩ 补出链上更靠前的两关（`tools` 空、`feature_id` 缺），供 B 定位「到底缺哪一列」。

### 8.3 `SKILL.md` 改前 / 改后

**改前**（§3 第 9 条，旧第 85 行，共 1 行）：

> 9. **[本地] 检查顺序有讲究**：`annotation_consensus` 的 `validate_feature_keys`（`:127`）在 `build_annotation_consensus` 的 tool 列/白名单校验（`:178-188`）**之前**运行（前者由后者 `:189` 调用）⇒ 缺 `feature_namespace` 与缺来源列同时存在时，先报 `feature_namespace` 那条。缺来源列时身份列**不会被读**（`structure_identity_key` 缺失不报错，但也不会算）。

**问题**：① 顺序写反（应为「来源列在前、`feature_namespace` 在后」）；② 由错误顺序推出的「先报 `feature_namespace` 那条」**与实测相反**。

**复核结论**。公开入口在来源检查后校验命名空间。结构身份缺失与上述输入错误分开判断。用仅有 `structure_identity_key` 的候选记录做对照，结果键为空。输入同时含同值有效 `InChIKey` 时，身份得以保留（`src/annotation_contracts.py:145-150`）。对照表仅用于测试，不授权 B 补列或重写产物。

### 8.4 本轮改动清单与边界

- 只改 `skills/official-tools/identification_annotation_consensus/{SKILL.md, evidence.md}`（本节 + §6 第 136 行一处更正）。
- 探针只写运行目录 `outputspace/20261218_174950_962143/scripts/probe_consensus_check_order.{py,out}`；**未**写项目数据文件。
- 未改任何 `src/`、`plan/`、`tests/`、schema、工具注册、提示词、`tool_catalog.json`；未改同目录 `identification_sirius`/`identification_cfmid` 手册；
  未写台账；未提交 Git；未回滚；未调用真实模型；未执行任何真实鉴定程序。
- 遗留：`annotation_consensus` 的 `tools` 分支（`:114-137`）仍是本入口不可达路径，本轮未再验证；`annotation_contracts.py` 与 `consensus.py`
  的行号未经其他轮次改动，如后续 `src/` 有变更需重测本节。
