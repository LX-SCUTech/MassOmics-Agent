---
name: pathway_enrichment_gsea
kind: tool_documentation
description: pathway_enrichment_gsea 的 B 参数决策参考——预排序 GSEA（首选 R/Bioconductor fgsea::fgseaMultilevel，仅 Rscript 缺失或 exit 20 才切 Python 回退）；来源为 fgsea 官方手册/vignette 与 Broad GSEA User Guide、方法论文题录、以及 MOA 本地实现契约。
tools:
  - pathway_enrichment_gsea
---

# pathway_enrichment_gsea — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

[本地] `src/mcp_server/registrations/pathway_enrichment.py` 调用 `gsea.py` 导出的 `_enrichment.py::enrichment_analysis_gsea_impl`。执行预排序 GSEA。优先使用 R 的 `fgseaMultilevel`，只有 Rscript 或 fgsea 缺失时才切换到本地 Python 加权 ES、同号零分布 NES、经验置换和 BH。两种实现的估计精度可能不同。R 脚本报错、成功退出却缺表或缺版本记录均视为失败。

## 2. 参数

[本地] 顶层需要 `input_dir` 和已分配的 `output_dir`。可选 `parameters` 使用以下口径。

| 参数 | 本地默认 | 用途 |
|---|---|---|
| min_gs / max_gs | 3 / 500 | 按通路中的特征数筛选 |
| n_perm | 1000 | R 使用 nPermSimple 做初步估计，Python 使用等大小集合置换 |
| annotation_candidates_dir | None | 按 ORA 手册 §3.4 连接 04 候选 |
| pvalue_cutoff / padj_method | 0.05 / BH | 兼容参数，保留默认值，排序不按 P 截取，校正固定 BH |

公开入口拒绝 `use_network_kegg`。无 `observed_universe`，不改用 ORA。上游 `fgseaMultilevel` 的 minSize、maxSize、eps 和 sampleSize 默认值以实际版本为准。MOA 使用加权指数 1，未开放表型置换、collapsePathways 或 leadingEdge 输出。

## 3. 关键约束与易错点

- [本地] 全部特征提供唯一文本编号和有限 log2FC。重复编号一律报错，保留前导零。分数并列时应说明次序的影响。双输入无需 selected 或 pvalue。审计中选择来源标为 not_applicable:rank_based_gsea，入选数、查询数和查询列表为 null。线性倍数不能直接充当 log2FC。
- [本地] 由真实 kegg_id 或 kegg 及校验过的 `database_file/compound_pathway.tsv` 构建特征集合。缺资源或无可用身份显式失败。集合经规模筛选为空可合法完成。
- [本地] `gsea_ranks.tsv` 保存完整排序，`gsea_pathways.tsv` 保存实际集合。R 另写 `gsea_backend_version.txt`。两条路径的 `enrichment_analysis_gsea_result.csv` 均为 `pathway,size,ES,NES,pvalue,padj`，上游 pval 对应 pvalue。检查 `enrichment_analysis_gsea_summary.txt` 的实际实现、行数和 status。Python 成功的 no_hit 仍是零命中。
- [官方] 预排序检验使用集合置换。基因集大小、并列分数和置换方案会影响 NES 与 P 值，不能将 BH 调整值直接解释成表型置换 FDR。上游对估计不足可能报告 NA，不能当作显著或零概率。

## 4. 未核实

[未核实] 本次部署的资源、第三方服务和可执行版本需按运行证据核对。合成映射只能验证计算与交接，无法证明真实样本的生物学效应。上游版本与查证限制见 evidence.md。

## 5. 主要来源

- [官方] fgsea 包页（Bioc 3.20 → 1.32.4；release → 1.40.0）— <https://bioconductor.org/packages/3.20/bioc/html/fgsea.html>
- [官方] fgsea Reference Manual 1.32.4（`fgseaMultilevel` usage、`Value` 列、`fgseaSimple` 的 `nperm` 说明、`collapsePathways`、`calcGseaStat`）—
  <https://bioconductor.org/packages/3.20/bioc/manuals/fgsea/man/fgsea.pdf>
- [官方] fgsea vignette「Using fgsea package」（preranked 定位、自适应多层分裂蒙特卡洛、`eps=1e-10` 正文说法）—
  <https://bioconductor.org/packages/release/bioc/vignettes/fgsea/inst/doc/fgsea-tutorial.html>
- [官方] fgsea NEWS（1.37.1 整数权重、跨平台可复现但「exact results differ from previous versions」）—
  <https://bioconductor.org/packages/release/bioc/news/fgsea/NEWS>
- [官方] GSEA User Guide（ES/NES/名义 p/FDR 定义、`Permutation type`、基因集大小默认 15/500、Enrichment statistic p=1、
  GSEAPreranked 最佳实践：总是降序排序、置换总是按 gene set、并列不解决、不推荐 Collapse）—
  <https://docs.gsea-msigdb.org/GSEA/GSEA_User_Guide/>（本次核实抓取无版本标注）
- [论文] Subramanian et al. 2005, *PNAS* 102(43):15545-15550, **10.1073/pnas.0506580102**（PMID 16199517，PMC1239896，含 Appendix）
- [论文] Korotkevich et al., *Fast gene set enrichment analysis*, bioRxiv 060012 **v1**（2016-06-20）, **10.1101/060012**
- [论文] Liberzon et al. 2015, *Cell Systems* 1(6):417-425, **10.1016/j.cels.2015.12.004**（Hallmark 库；**本地通路库不是 MSigDB**）
- [论文] Kanehisa et al. 2017, *Nucleic Acids Res.* 45(D1):D353-D361, **10.1093/nar/gkw1092**（`C…`/`map…` 编号体系）
- [本地] `_enrichment.py`（`:1373-1503` 实现、`:427-453` 资源加载、`:744-786` 排序校验、`:822-913` 回退、`:505-539` 摘要与 `_run_r_script`）、
  `gsea.py`、`registrations/pathway_enrichment.py:33-89`、`src/tool_catalog.json`、`src/module_handoff.py:563`、`src/quality_engine.py`；
  完整题录、逐行定位、本次核实探针与更正见同目录 `evidence.md`。
