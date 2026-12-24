---
name: identification_annotation_consensus
kind: tool_documentation
description: identification_annotation_consensus 的 B 参数决策参考——MOA 04 跨工具候选汇总的本地契约（feature_namespace+feature_id 复合键、完整 InChIKey27 身份、四态判定、不合并/不计分、>1000 行必须落盘）；上游没有「跨工具候选共识」官方手册，来源为 MOA 本地实现契约 + 各来源 score 的上游官方文档/方法论文。
tools:
  - identification_annotation_consensus
---

# identification_annotation_consensus — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）
> **本入口是 MOA 自有编排，上游没有任何软件提供「跨工具候选共识」的官方手册。** GNPS 官方文档与论文里的 "consensus" 指 **MS-Cluster 共识谱**（把相同前体 m/z 的近同谱塌成一条代表谱），不是跨工具候选共识 **[官方]**；SIRIUS 官方只讲单工具内排序 **[官方]**。因此本文按 `[本地]` 为主写，另给各来源 score 的 `[官方]` 依据与其**适用边界**。术语辨析与 `identification_gnps` 手动沿用同一段文字。

## 1. 谁在算

- 公开入口 `identification_annotation_consensus` → 注册 `src/mcp_server/registrations/identification.py:25,28-46`（包装 `identification_annotation_consensus_tool`，`return` 在 `:80`）→ `dataframe_from_table`（`_result.py:117-141`）→ `src/tools/identification/consensus.py::build_candidate_consensus_evidence`（`:237-289`）→ **唯一算法** `src/annotation_contracts.py::build_annotation_consensus`（`:172-202`）→ `annotation_consensus`（`:110-169`）。**[本地]** 单一算法有测试钉住（`tests/test_b_identification.py:163-171`：`build_candidate_consensus_evidence` 不得重算 `consensus_status`）。
- 后端：**MOA 自有实现（Python/pandas）**，纯集合与 groupby，**无数值算法**。`requires_external_runtime=false` 的真实含义：不调外部软件、不调 R、不联网、不读文件。**[本地]**
- 给定 `candidates_csv` 时导出主表。超过 1,000 行的主表、附表按表单独导出。
- **本文是两份共享事实的主责手册**：①「上游 score 不可跨来源比较」（§3 第 1 条）；②「`feature_namespace + feature_id` 复合键 + 完整 InChIKey27 身份」（§2.2）。`identification_gnps`/`identification_sirius`/`identification_cfmid` 与本入口共用①②；`pathway_enrichment_*` 的候选目录（`ora`/`gsea`/`mummichog` 写 `parameters.annotation_candidates_dir`，`topology`/`network` 写顶层 `annotation_candidates_dir`）共用②。

## 2. 参数与输入契约

MCP 共 **4 个参数、2 个必填**（`candidates`/`tools`）。**[本地]** 本入口**没有**任何可映射到上游软件的数值参数，**不存在「本地默认 ≠ 上游默认」**（上游相关默认只出现在各来源自己的门槛，如 GNPS 库检索 `Score Threshold 0.5`、网络 `Min Pairs Cos 0.7`/`Min Matched Peaks 6` **[官方]** ——那些是**生产者侧**门槛，不是本入口参数，本手册不列为取值）。

| 参数 | 本地默认 | 要点 |
|---|---|---|
| `candidates` | 必填 | **行内**候选长表：`list[dict]`、`{"columns","rows"}`、或 DataFrame。**不接受文件路径字符串**（报 `candidates must be a list of records or an object with columns/rows`）；空 list/重复列名报错 |
| `tools` | 必填 | **三重语义**：来源声明 + 白名单 + 完备性（§2.3）。重复名去重，空/空白名整体 → `at least one tool name is required` |
| `output_dir` | `None` | 指定 `candidates_csv` 或任一表超过 1,000 行时必须提供已分配的步骤结果目录。 |
| `candidates_csv` | `None` | 输出 CSV 的**纯文件名**（在 `output_dir` 内）。⚠ **在执行器里是输出文件名**（`src/module_handoff.py:21-22` 把它填成 `result_candidates_long.csv`），**不是输入路径**——输入是 `candidates`，两者极易混淆。拒覆盖（`FileExistsError`）、拒绝路径分隔符；返回 `{"csv_path","sha256","rows"}` |

### 2.1 候选表的运行必需列和结构比对列

| 列 | 必需性 | 别名（`_key`：去空白、casefold、去 `_`/空格） | 说明 |
|---|---|---|---|
| `feature_id` | **必需** | `feature_id`/`Feature`/`Feature_ID`/`id`/`peak_id`/`row_id`/`featureid` | 归一成 `feature_id`；空值 → `Annotation feature_id contains empty identifiers`；多个别名并存且值冲突 → `Conflicting annotation aliases for feature_id` |
| `feature_namespace` | 必填 | 无别名 | 与 `feature_id` 一起区分来源。 |
| 来源列 `tool`/`source`/`platform` | **必需** | 三选一；名字按 `_key` 归一（`source`/`Source` 均可） | 都没有 → `annotation candidates require a named tool column`（`annotation_contracts.py:178-181`）。**原列名保留不删**，并另加归一后的 `tool` 列（供 groupby 计来源数） |
| 身份列 `InChIKey`/`ref_inchikey` | 结构比对需要，运行可缺 | 按 `_key` 归一（`ref_inchi_key` 亦可） | 只取**列顺序上先出现**的那一个，另一个被**静默忽略**（**本轮实测**：两种列顺序得到两个不同身份）；只接受**满 27 位** `[A-Z]{14}-[A-Z]{10}-[A-Z]`（`table_contracts.py:188-193`） |
| `msi_level`/`msi`/`msi_status` | 可选 | 归一 | 有则逐行带出，无则 `msi_level=None` |
| `candidate_id`/`ref_id`/`ref_accession`/`candidate_rank` 等 | 可选 | 归一 | **只**用于 `skeleton_conflicts` 的去重判断 |

⚠ **重复列名直接报错**：`candidate table has duplicate columns, so scores cannot be attributed to a tool: ['Score']`——两个工具的 `Score` 拼接后同名即失败（刻意的：宁可失败也不把分数错记到错工具头上）。**[本地]**

### 2.2 对齐键与身份键（共享事实②）

- **对齐键 = `feature_namespace` + `feature_id`**（`annotation_contracts.py:152` 的 `groupby`，`sort=False, dropna=False`）。**m/z 与 RT 完全不参与**——consensus 路径从不引用 m/z/RT（本轮实测：同一 feature 两行 `mz`/`rt` 相同但 `feature_id` 不同 → `agreements` 为 0）。不同 namespace 下同名 `feature_id` 是**不同特征**，各自成组。
- **身份键 = `structure_identity_key`**，即 `normalize_inchikey()` 的结果：**只接受满 27 位完整 InChIKey**。前 14 位连通块（骨架）被**整体拒绝**为身份（本轮实测：`InChIKey="BSYNRYMUTXBXSQ"` 两行 → `conflicts` 0，身份为 NaN 而非「一致」）。**骨架从不参与合并或投票**，只做诊断。
- 本入口依赖上游已对齐的特征标识，不按质量或保留时间重新匹配。
- 与 05 的关系：`pathway_enrichment_*` 的 `annotation_candidates_dir` 按同一复合键 + 完整 InChIKey27 关联（catalog `:1522/1566/1708/1743/1775`）——**同一份身份口径**。

### 2.3 `tools` 的三重语义（**没有降级分支**）

| 输入 | 结果 |
|---|---|
| `tools` 恰等于表中来源全集 | 正常 |
| 表里出现 `tools` **未列**的来源 | `candidate tool column contains a tool outside the requested tools`（`:184-185`） |
| `tools` 列了但表里**无一行** | `requested tools have no candidate rows: [...]`（`:186-188`） |
| `tools` 与来源列**大小写不一致**（表 `gnps` / `tools=["GNPS"]`） | 报错，**无大小写归一** |

`tools` 应与候选表的实际来源名称逐一对应，包括大小写。它不能筛选候选行。只有已交付的合规候选表可供选择，不能为匹配工具名改写来源列。

### 2.4 共识算法（可核查版，全部 `[本地]`）

| 每个 `(feature_namespace, feature_id)` 分组内 | `consensus_status` |
|---|---|
| distinct 身份 > 1 | `conflict` |
| distinct 身份 == 1 **且组内每一行**身份非空 | `agreement`（组内具名 tool 数 > 1）／`single_source`（否则） |
| 其他（无身份、部分行身份为空、身份格式非法） | `unresolved` |

**不计分**：不并集/交集打分、不算共识分、不归一化、不平均、不排序、不挑最佳候选（consensus 路径无任何对 score 列的算术；本轮实测 `Score=0.91` 与 `78.4` 并列保留、互不污染）。**不合并**：所有候选行**逐行保留**（同 tool 完全相同的两行也保留为 2 行）。**冲突只记录不裁决**。**MSI 永不提升**：输入 `msi_level`/`msi`/`msi_status` 逐行原样带出，`msi_changed_by_agreement` 恒 `false`。

## 3. 关键约束与易错点

1. **[官方] 上游 score 不可跨来源比较（共享事实①）**：SIRIUS 官方原文「While the CSI:FingerID score is designed to rank different structure candidates for **a single feature**, it is **not well suited to rank the top hits across several features** based on their likelihood of being correct.」；[论文] CSI:FingerID score 是「预测指纹 vs 候选指纹」相似度（Dührkop 2015）；CFM-ID 4.0 的 score 是谱相似度（Dice / 加权 Stein 点积族，Wang 2021）；GNPS 官方词表把 cosine 定义为「normalized dot-product，1=identical、0=no similarity」[官方]，而 **SIRIUS 自己的库匹配也用 cosine 但定义是「squared peak intensities」**[官方]——连同名指标都不同定义。本地不比较、不平均、不归一化，并在不可达路径 `best_annotations`（`annotation_contracts.py:62-99`）主动拒绝跨来源比较分数。⇒ **`candidates_long` 里各工具的分数列量纲不同，行顺序无排名含义**；本入口**不提供**「几个来源一致就更可信」的量化结论（那也不是本文的规则）。
2. **[本地] `agreement` ≠ 结构正确**：它只表示「多个来源对同一 feature 给出同一个完整 InChIKey」。本入口不算 FDR/q 值。官方对同类分数的警告：「this score should not be interpreted as a direct probability of correctness … a score of 0.64 approximately corresponded to a 10% FDR」[官方]。
3. **[本地] `single_source` 与 `unresolved` 不出现在任何返回表**（本轮实测：只跑一个 tool / 无 InChIKey 列 / 部分行身份缺失三种情形，`agreements`、`conflicts`、`tool_agreement` **三张表均为空**）⇒ **`agreements`/`conflicts` 为空不等于没有候选**。要看这些状态只能看 `candidates_long` 的 `structure_identity_key`。返回里**没有**「每 feature 状态全表」。
4. **[本地] 结构比对**。程序从第一个可识别的 InChIKey 列重算 `structure_identity_key`，会覆盖同名旧值。只有 SMILES 或已有身份键时，调用可能成功，但无法据此确认结构一致。若某特征所有候选均缺有效身份，其内部状态为 `unresolved`。
5. **[本地] 上游交接**。优先核对正式发布的 `annotation_candidates.csv`。原始 `library_match_*_result.csv` 和 `cfm_id_annotation_result.csv` 缺具名来源列。缺运行必需字段时报告输入缺口，缺结构依据时说明比对限制。B 不自行拼表、补造身份或改写上游产物。
6. **[本地] 大表交接**。大表写入 CSV，返回路径、行数、字节数和 SHA256。
7. **[本地] 证据**。`evidence` 保留每行的特征身份、工具和结构身份。
8. **[本地] 骨架诊断**。`identity_diagnostics` 按 `feature_namespace`、`feature_id` 与骨架分组。
9. **[本地] 缺列排查**。公开入口先检查特征编号，再检查来源列及其与 `tools` 的对应关系，随后检查 `feature_namespace`。来源列和命名空间同时缺失时，先报来源列错误。

## 4. 未核实

- **[未核实] CFM-ID 官方文档/官网不可达**：`https://cfmid.wishartlab.com/`、`/docs/`、`github.com/WishartLab/cfmid` 本轮复查仍 000/404 ⇒ 「CFM-ID 官方对 `Score` 字段是否有正式定义」**未核实**，只能引方法论文（Wang 2021, CFM-ID 4.0）；**不代表官方没写**。
- **[未核实] Fiehn/BinBase、METLIN 官方页**：`fiehnlab.ucdavis.edu` 403、`metlin.scripps.edu` 只取到壳页 ⇒ 其鉴定报告规范/分数口径**未核实**，本文不引用。
- **[未核实] `sirius-labs.org` 域不可达**（可达的是 `v6.docs.sirius-ms.io` 与 `bio.informatik.uni-jena.de`）⇒ 是否有另一份官方 score 说明未确认。
- **[未核实] Watrous 2012（modified cosine）、Ernst 2019（MolNetEnhancer）全文未取回**：只核到 Crossref 题录（DOI/卷期）⇒ 不引用其任何数值或阈值进本文。
- **[未核实]** 行数限制和来源校验已用内存样例检查，真实多工具候选表的交接仍待验证。
- **[未核实] `publish_pathway_candidates`（`consensus.py:31-112`）未执行**：其 CFM-ID 诊断行过滤、`annotation_candidates.csv` 写入、`annotation_candidates_audit.json` 只做代码阅读，且它**不是**本入口的可达路径。
- **[未核实] GNPS 官方两处 `Score Threshold` 默认值不同**（库检索页 0.5 vs 网络页/FBMN 页 0.7）：很可能是两个不同设置，但本轮无搜索引擎可交叉确认（`web_search` 不可用）⇒ 仅登记，不据此给取值。
- **[未核实] 本机 `web_search` 不可用**（API key 失效）⇒ 未做搜索引擎交叉核对（是否有更新官方页/已知 issue）。

## 5. 主要来源

- [官方] GNPS Documentation · **Lexicon**（`MS-Cluster` 与 `Cosine score` 词条原文）<https://ccms-ucsd.github.io/GNPSDocumentation/lexicon/>；**Molecular Networking**（`Min Pairs Cos` 0.7、`Min Matched Fragment Ion` 6）<https://ccms-ucsd.github.io/GNPSDocumentation/networking/>；**Spectral Library Search**（`Parent Mass Tolerance` 2.0、`Ion Tolerance` 0.5、`Score Threshold` 0.5、`Min Matched Peaks` 6）<https://ccms-ucsd.github.io/GNPSDocumentation/librarysearch/>；**FBMN** <https://ccms-ucsd.github.io/GNPSDocumentation/featurebasedmolecularnetworking/> —— 访问 2026-12-18
- [官方] SIRIUS v6 官方文档 · **Methods background**（CSI:FingerID score 只适合同 feature 内排序、COSMIC confidence 与「0.64≈10% FDR」、分子式打分=isotope pattern+fragmentation tree、「cosine score with squared peak intensities」）<https://v6.docs.sirius-ms.io/methods-background/>；官方 README **SIRIUS 6.5.4（2026-08-25）** <https://raw.githubusercontent.com/boecker-lab/sirius/stable/README.md> —— 访问 2026-12-18
- [论文] Wang M, et al. 2016, *Nat Biotechnol* 34(8):828-837, **10.1038/nbt.3597**（GNPS；全文已取，其 `consensus` 亦为 MSCluster 共识谱）；Dührkop K, et al. 2015, *PNAS* 112(41):12580-12585, **10.1073/pnas.1509788112**（CSI:FingerID；全文已取）；Wang F, et al. 2021, *Anal Chem* 93(34):11692-11700, **10.1021/acs.analchem.1c01465**（CFM-ID 4.0；全文已取，`consensus` 命中 0）；Watrous J, et al. 2012, *PNAS* 109(26):E1743-E1752, **10.1073/pnas.1203689109**、Ernst M, et al. 2019, *Metabolites* 9(7):144, **10.3390/metabo9070144**（**仅题录**）
- [本地] `src/annotation_contracts.py`（`:49-59, 110-202`）、`src/tools/identification/consensus.py`（`:214-289`）、`src/mcp_server/registrations/{identification.py:25-80, _result.py:22,103-165}`、`src/table_contracts.py:188-193,223`、`src/tools/identification/{registry.py:334, _library_matching.py:1279-1307, _de_novo.py:1315-1316,1689, _gnps.py:829}`、`src/module_handoff.py:21-22,288-292`、`src/tool_catalog.json:1144-1161`、`tests/test_b_mcp_exposure.py:37`、`tests/test_b_identification.py:163-171`。完整题录、逐行定位、本轮探针记录与逐条未核实原因见同目录 `evidence.md`。
