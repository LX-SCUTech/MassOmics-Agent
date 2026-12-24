# pathway_enrichment_gsea — 来源题录与查证附录

## 1. 本地契约核对（2026-12-24）

下列调用和输出依据当前源码。上游取证日期与版本沿用原始文献记录，未重新访问远程资料。相关外置回归见 tests/test_batch15_pathway.py 和第十五批独立台账。

### 调用入口

[本地] `src/mcp_server/registrations/pathway_enrichment.py` 调用 `gsea.py` 导出的 `_enrichment.py::enrichment_analysis_gsea_impl`。执行预排序 GSEA。优先使用 R 的 `fgseaMultilevel`，只有 Rscript 或 fgsea 缺失时才切换到本地 Python 加权 ES、同号零分布 NES、经验置换和 BH。两种实现的估计精度可能不同。R 脚本报错、成功退出却缺表或缺版本记录均视为失败。

### 参数

[本地] 顶层需要 `input_dir` 和已分配的 `output_dir`。可选 `parameters` 使用以下口径。

| 参数 | 本地默认 | 用途 |
|---|---|---|
| min_gs / max_gs | 3 / 500 | 按通路中的特征数筛选 |
| n_perm | 1000 | R 使用 nPermSimple 做初步估计，Python 使用等大小集合置换 |
| annotation_candidates_dir | None | 按 ORA 手册 §3.4 连接 04 候选 |
| pvalue_cutoff / padj_method | 0.05 / BH | 兼容参数，保留默认值，排序不按 P 截取，校正固定 BH |

公开入口拒绝 `use_network_kegg`。无 `observed_universe`，不改用 ORA。上游 `fgseaMultilevel` 的 minSize、maxSize、eps 和 sampleSize 默认值以实际版本为准。MOA 使用加权指数 1，未开放表型置换、collapsePathways 或 leadingEdge 输出。

### 边界

- [本地] 全部特征提供唯一文本编号和有限 log2FC。重复编号一律报错，保留前导零。分数并列时应说明次序的影响。双输入无需 selected 或 pvalue。审计中选择来源标为 not_applicable:rank_based_gsea，入选数、查询数和查询列表为 null。线性倍数不能直接充当 log2FC。
- [本地] 由真实 kegg_id 或 kegg 及校验过的 `database_file/compound_pathway.tsv` 构建特征集合。缺资源或无可用身份显式失败。集合经规模筛选为空可合法完成。
- [本地] `gsea_ranks.tsv` 保存完整排序，`gsea_pathways.tsv` 保存实际集合。R 另写 `gsea_backend_version.txt`。两条路径的 `enrichment_analysis_gsea_result.csv` 均为 `pathway,size,ES,NES,pvalue,padj`，上游 pval 对应 pvalue。检查 `enrichment_analysis_gsea_summary.txt` 的实际实现、行数和 status。Python 成功的 no_hit 仍是零命中。
- [官方] 预排序检验使用集合置换。基因集大小、并列分数和置换方案会影响 NES 与 P 值，不能将 BH 调整值直接解释成表型置换 FDR。上游对估计不足可能报告 NA，不能当作显著或零概率。

## 2. 官方来源（访问日期 2026-12-18，全部取证成功）

| # | 条目 | 版本自报 | URL | 本地取证件（调查阶段） |
|---|---|---|---|---|
| O1 | Bioconductor fgsea 包页（Bioc 3.20 = 本地 R 4.4.3 对应版本） | **1.32.4** | <https://bioconductor.org/packages/3.20/bioc/html/fgsea.html> | `fgsea_bioc_3.20.html/.txt` |
| O2 | Bioconductor fgsea 包页（release，Bioc 3.24） | **1.40.0** | <https://bioconductor.org/packages/release/bioc/html/fgsea.html> | `fgsea_bioc_release.html/.txt` |
| O3 | fgsea Reference Manual（3.20，dated March 24, 2025） | 1.32.4 | <https://bioconductor.org/packages/3.20/bioc/manuals/fgsea/man/fgsea.pdf> | `fgsea_refman_3.20.pdf/.txt`、`fgsea_refman.txt`（1.40 对照） |
| O4 | fgsea vignette「Using fgsea package」（release） | 1.40.0 | <https://bioconductor.org/packages/release/bioc/vignettes/fgsea/inst/doc/fgsea-tutorial.html> | `fgsea_tutorial_3.24_1.40.0.html/.txt` |
| O5 | fgsea vignette 的 R 源（3.20 对应版本） | 1.32.4 | <https://bioconductor.org/packages/3.20/bioc/vignettes/fgsea/inst/doc/fgsea-tutorial.R> | `fgsea_tutorial_3.20.R` |
| O6 | fgsea NEWS（release 渠道） | 1.37.1 / 1.35.x / 1.33.x / 1.31.x | <https://bioconductor.org/packages/release/bioc/news/fgsea/NEWS> | `NEWS` |
| O7 | 本机 `fgsea` 函数体（本地实测，只读 `print()`） | **1.32.2** | 本地 `Rscript -e 'print(fgsea::fgseaMultilevel)'` | `r_defaults.R/.txt`、`r_fgsea_args.txt`、`r_pkg_versions.txt`、`r_env.txt` |
| O8 | GSEA 官方站首页 | 无版本标注 | <https://www.gsea-msigdb.org/gsea/index.jsp> | `bb0f05_index.jsp` |
| O9 | **GSEA User Guide**（官方在线文档） | **无版本/日期可见** | <https://docs.gsea-msigdb.org/GSEA/GSEA_User_Guide/> | `gsea_user_guide.html/.txt` |

### 2.1 O3（1.32.4 手册）逐字定位

- `fgseaMultilevel` usage 逐字：`fgseaMultilevel(pathways, stats, sampleSize = 101, minSize = 1,
  maxSize = length(stats) - 1, eps = 1e-50, scoreType = c("std","pos","neg"), nproc = 0,
  gseaParam = 1, BPPARAM = NULL, nPermSimple = 1000, absEps = NULL)`。
- `Value` 列：`pathway, pval, padj, log2err, ES, NES, size, leadingEdge`。
- `nPermSimple` = 「Number of permutations in the simple fgsea implementation for **preliminary estimation of P-values**」。
- `minSize`/`maxSize`：「All pathways below/above the threshold are excluded」。
- `eps`：「this parameter sets the **boundary for calculating the p value**」。
- `fgseaSimple` 页：`nperm` = 「Minimal possible nominal p-value is about 1/nperm」；`maxSize` 「~500 is **strongly recommended**」。
- `collapsePathways` 页：`pval.threshold = 0.05`、`nperm = 10/pval.threshold`。
- `calcGseaStat`：`gseaParam` 「**0 is unweighted, suggested value is 1**」。
- `padj`：「a BH-adjusted p-value」。

### 2.2 O4/O5（vignette）逐字定位与版本归属

- O4 正文：「fgsea is an R-package for fast **preranked** gene set enrichment analysis (GSEA)」；
  「P-value estimation is based on an **adaptive multi-level split Monte-Carlo** scheme」；
  「fgsea has a default **lower bound eps=1e-10** for estimating P-values. If you need to estimate P-value more
  accurately, you can set the eps argument to zero」；「To select only independent pathways one can use
  **collapsePathways**」；另有 `fora()`（ORA，与 GSEA 不同函数）。
- O5 只有代码（`eps = 0.0`、`collapsePathways(...)`、`fwrite`），**没有**「eps=1e-10」那句正文。
  ⇒ **1e-10 的说法属 1.40 vignette 正文；1.32.x 的 `eps` 口径是手册 usage 的 1e-50**。本轮两条都留在 `SKILL.md` §3⑦。

### 2.3 O7（本机 1.32.2 函数体）逐条

① `fgsea()` 对 `nperm` 只发 **warning** 再转 `fgseaSimple`；② `fgseaMultilevel` 的 `sampleSize` `<3` 则设 3、偶数则 +1；
`minSize <- max(minSize, 1)`；`eps <- max(0, min(1, eps))`；③ `modeFraction < 10` 的基因集 `pval/padj/NES = NA` 并发 warning；
④ `pval < eps → pval = eps`、`log2err = NA`；⑤ `padj = p.adjust(pval, method="BH")`；
⑥ `setcolorder(result, c("pathway","pval","padj","log2err","ES","NES","size","leadingEdge"))`；
⑦ 本机 1.32.2 与手册 1.32.4 的签名**逐字一致**（`r_fgsea_args.txt` vs O3）。

### 2.4 O9（User Guide）逐字定位（`gsea_user_guide.txt` 检索所得）

- ES / NES / Nominal P / FDR 的定义节（Enrichment Score、Normalized Enrichment Score、Nominal P Value、False Discovery Rate）；
  「NES is based on the gene set enrichment scores for all dataset permutations; therefore, changing the permutation
  method, the number of permutations, or the size of the expression dataset **affects the NES**」；
  「an FDR cutoff of 25% is appropriate」；用 **gene_set** 置换时是「a **less stringent** assessment of significance」。
- `Permutation type`：「**Phenotype.** … recommended method when there are at least **seven (7)** samples in each phenotype」；
  「The GSEA team recommends using phenotype permutation whenever possible」。
- 置换与 p 下限：「a p value of zero (0.0) indicates an actual p value of less than 1/number-of-permutations… Typically,
  you will want to perform **1000** permutations」。
- 基因集大小：「by default, **GSEA ignores gene sets that contain fewer than 15 genes or more than 500 genes**; defaults
  that are appropriate for datasets with **10,000 to 20,000 features**」；「for gene sets with **fewer than 10 genes, just
  2 or 3 genes can generate significant results**」。
- 排名指标默认 **Signal2Noise**；`log2_Ratio_of_Classes` 为「the **recommended** statistic for calculating fold change
  for natural scale data」；Enrichment statistic：「classic: **p=0**」「**weighted (default): p=1**」。
- **GSEAPreranked Page → Best Practices**（本入口最关键的一组引文）：「GSEAPreranked **always sorts** your data …
  in **descending** numerical order」；「**In GSEAPreranked, permutations are always done by gene set**」；
  「It is **strongly recommended** to make sure that the data do not include **duplicate ranking values** because GSEA
  does not resolve ties」；「make sure that this **weighted scoring scheme applies to your choice of ranking statistic —
  i.e. the magnitude of the ranking metric is biologically meaningful**. When in doubt, we recommend … `classic`」；
  「Selecting "Collapse" is **not recommended** for GSEAPreranked」。

---

## 3. 方法论文题录（经 Crossref / NCBI E-API / PMC 核对）

| # | 题名 | 作者 | 年份 / 卷页 | DOI / PMID / PMCID | 本轮定位到 |
|---|---|---|---|---|---|
| P1 | *Gene set enrichment analysis: A knowledge-based approach for interpreting genome-wide expression profiles* | Subramanian A, Tamayo P, Mootha VK, Mukherjee S, Ebert BL, Gillette MA, Paulovich A, Pomeroy SL, Golub TR, Lander ES, Mesirov JP | PNAS **102(43):15545-15550**（在线 2005-09-30，印刷 2005-10-25） | **10.1073/pnas.0506580102**；PMID **16199517**；PMCID **PMC1239896** | Crossref 题录 + PubMed esummary + **PMC 正文**（`pnas_subramanian2005_pmc.txt`，含 Appendix 数学描述）。定位：Step 1 加权运行和 ES；Step 2 「permute the phenotype labels … preserves gene-gene correlations」；Step 3 多重校正；Appendix 「**We set p = 1**」「we used only gene sets with **at least 15 members**」「When p = 0 … standard Kolmogorov–Smirnov statistic」「Repeat step 1 for **1,000 permutations**」 |
| P2 | *Fast gene set enrichment analysis* | Korotkevich G, Sukhov V, Budin N, Shpak B, Artyomov MN, Sergushichev A | bioRxiv 060012（**posted 2016-06-20，version 1**） | **10.1101/060012** | Crossref（type=posted-content）+ bioRxiv API（version 1，cc_by）+ **PDF 正文**（`biorxiv_060012.pdf/.txt`）。定位：「Ability to get accurate nominal p-values … leads to using well-developed general methods for multiple testing correction such as Bonferroni or Benjamini-Hochberg」 |
| P3 | 预印本 v3 / 同行评审版 | — | — | — | **未取到**（Cloudflare 403）→ §5 U1 |
| P4 | *The Molecular Signatures Database Hallmark Gene Set Collection* | Liberzon A, Birger C, Thorvaldsdóttir H, Ghandi M, Mesirov JP, Tamayo P | Cell Systems **1(6):417-425**（2015-12） | **10.1016/j.cels.2015.12.004** | Crossref 题录（`cr_liberzon2015.json`）。**边界**：本地通路库**不是** MSigDB，该文只作基因集库设计层的文献依据 |
| P5 | *KEGG: new perspectives on genomes, pathways, diseases and drugs* | Kanehisa M, Furumichi M, Tanabe M, Sato Y, Morishima K | Nucleic Acids Res **45(D1):D353-D361**（2017-01-04） | **10.1093/nar/gkw1092**；PMID **27899662**；PMCID **PMC5210567** | Crossref + PubMed esummary + PMC 署名区。**用于编号体系**（`C…` / `map…`）；不提供 `compound_pathway.tsv` 快照、物种、质量映射或显著性参数 |

（P6 *MetaboAnalyst 6.0*，**10.1093/nar/gkae253**，PMID 38587201，本轮核对：只作背景；MOA 的 GSEA 不用 MetaboAnalyst 后端。
同一 `evidence.md` 体系里已由 `skills/software-params/metaboanalyst/pang-2024-metaboanalyst6/` 承载，本手册不引作 GSEA 依据。）

---


## 4. 查证限制

| 事实 | 定位 | 本轮核实方式 |
|---|---|---|
| `gsea.py` 是薄导出，`gsea is enrichment_analysis_gsea_impl` | `src/tools/pathway_enrichment/gsea.py:24-26`；实现 `_enrichment.py:1373-1503` | `verify_doc_facts.py`：`thin_export_identity=True` |
| 签名 7 个 `parameters` 键 + 本地默认 `min_gs=3 / max_gs=500 / n_perm=1000` | `inspect.signature(gsea)` | 同上（签名逐字输出） |
| R 调用只传 6 个参数，**不传 `nperm`** | `_enrichment.py:1469-1474`：`fgseaMultilevel(pathways = pathways, stats = rvec, minSize = {min_gs}, maxSize = {max_gs}, gseaParam = 1, nPermSimple = {n_perm})` | `verify_doc_facts.py`：`fgsea_multilevel_call=True`、`no_nperm_call=True` |
| **不发布 `leadingEdge`**、不做 collapse | `:1476` `fgsea_res$leadingEdge <- NULL`；全函数无 `collapsePathways` | `leading_edge_dropped=True`、`no_collapse_call=True` |
| **只有 Rscript 缺失或 exit 20 才回退；非 20 错误 `RuntimeError` 不回退** | `_run_r_script`（`:516-539`）：`except FileNotFoundError → return False`；`returncode == _R_MISSING_EXIT(20) → return False`；否则 `raise RuntimeError("[R] R 脚本执行失败 (code=…)")` | `verify_doc_facts2.py` 原样打印该函数体 |
| Rscript 解析顺序（`R_B_SCRIPT` → 环境前缀 → `~/<dist>/envs/<项目名>` → PATH） | `src/platform_utils.py::_find_rscript:99-138`，`runtime_helpers._get_rscript` 缓存 | 本轮读文件 |
| **R 成功列名 = fgsea 原名**；回退/零行 = 6 列 `pathway,size,ES,NES,pvalue,padj` | `:1480-1496`（`write.csv(fgsea_res, …)`）；`_GSEA_RESULT_COLUMNS`（`:741`）、`_write_gsea_result`（`:789-796`） | `gsea_result_columns=True` |
| 非零行时列名差异**无校验拦住** | `src/quality_engine.py::_gsea_zero_evidence` 的 `info.get("columns") != columns or info.get("row_count") != 0` → 只在 0 行分支比对 | `qe_columns_only_when_zero_rows=True` |
| `log2FC` 4 个别名，`_resolve_col` 只去空格/连字符/斜杠 | `_LOG2FC_ALIASES`（`:375`）、`_resolve_col`（`:379-389`） | `verify_doc_facts3.py`：`log2FC`/`log2fc`/`logFC` 可解析，`log2FC_value`/`logFC_value`/`log2_fold_change` 返回 `None` |
| `kegg_id`/`kegg` 两列名可认；`KEGG Id` 认不到 | `_feature_kegg_ids:584-591` + `_resolve_col` | `verify_doc_facts3.py`：`kegg_id`/`kegg`/`KEGG_ID` → 命中；`KEGG Id` → 不命中 |
| 非 `C`+数字 的标识被**静默丢弃** | `tok.startswith('C') and tok[1:].isdigit()`（`:588`） | `verify_doc_facts2.py`：`cpd:C101`、`K00844` 均 → `[]` |
| `use_network_kegg=True` 遇未映射特征即 `ValueError`（无映射实现） | `:593-594` | `verify_doc_facts2.py` 实测抛错文本 |
| 资源位置硬编码、无参数/环境变量覆盖 | `_load_compound_pathway:427-439`（`compound_pathway_path=None` → 固定相对路径；GSEA 调用点 `:1428` 不传参） | `verify_doc_facts.py`：`FileNotFoundError`；本检出 `database_file/` 不存在；兄弟检出 `<user_home>/MOA_LX_TST/database_file/compound_pathway.tsv` 存在 |
| 缺资源**在写出任何产物之前**失败 | `:1419-1428` 顺序（先校验 log2FC、排序、映射，再 `_load_compound_pathway`） | `verify_doc_facts2.py`：`e2e_missing_resource=FileNotFoundError`、`e2e_files_written==[]`；缺 `log2FC` 时 `ValueError`、产物同样为空 |
| `_read_summary` 的 6 个文件名**漏** GSEA 摘要 | `registrations/pathway_enrichment.py:71-75`；`module_handoff.py:563` 有该条目 | `verify_doc_facts.py`：`read_summary_names` 恰为那 6 个；`module_handoff_has_gsea_summary=True` |
| `input_connection` **只有 ORA 有** | `registrations/frontdoors.py:42-46` | `input_connection_only_ora=True`（该文件仅 1 处 `input_connection`） |
| 摘要写入与文件名 `{tool}_summary.txt` | `_write_summary:499-512`（本轮 `inspect.getsource` 打印）：`tool:` / `implementation:` / `result_rows:` / `note:` / 条件 `resource:` | `write_summary_name=True` |
| 回退随机性 `default_rng(42)`（R 侧不可控） | `_gsea_python_fallback:874` | `fallback_rng_seed_42=True` |
| 工具目录条目：`required_parameters=["input_dir","output_dir"]`、`requires_external_runtime=true`、`limitations` 2 条、`primary_input.required_fields=["log2fc"]` | `src/tool_catalog.json` | `verify_doc_facts.py` 打印 |

---
