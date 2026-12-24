---
name: pathway_enrichment_mummichog
kind: tool_documentation
description: pathway_enrichment_mummichog 的 B 参数决策参考——MOA 以已有 kegg_id 注释做 FET+置换通路检验、「内置统计实现」是本地重写而非官方程序调用；来源为上游官方文档/源码、MOA 本地实现契约与方法论文，并逐条标注未核实项。
tools:
  - pathway_enrichment_mummichog
---

# pathway_enrichment_mummichog — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

[本地] `src/mcp_server/registrations/pathway_enrichment.py` 调用 `mummichog.py` 导出的 `_enrichment.py::enrichment_analysis_mummichog_impl`。优先探测官方 Python CLI。仅在未安装时使用本地已注释特征检验。CLI 超时、非零退出、主表缺失、重复或格式错误均应交回 B 处理。

## 2. 参数

[本地] 顶层需要 `input_dir` 和已分配的 `output_dir`。其他键在 `parameters` 内。双输入使用 `parameters.annotation_candidates_dir`，沿用 ORA 的特征与候选连接规则，入选依据见下。

| 参数 | 本地默认 | 用途 |
|---|---|---|
| pvalue_cutoff | 0.05 | 原始 P 小于阈值时入选 |
| n_perm | 100 | 置换次数 |
| modeling | no | no 用秩法，gamma 请求拟合，查看摘要中的实际方法 |
| adducts | pos_default | 官方模式还可选 generic_positive、negative、dpj_positive，未知模式报错。内置不做加合物合并 |
| min_gs / max_gs | 3 / 500 | 仅内置实现筛选通路成员数 |
| padj_method / qvalue_cutoff | BH / 0.1 | 兼容签名，保留默认值，不执行 BH 或 q 值筛选 |

不支持在线质量补全，不要设置 `use_network_kegg=True`。不要把某条路线专用的设置套用到另一条路线。

## 3. 关键约束与易错点

- [本地] 全量背景需要正的 m/z 和 [0,1] 内的原始 P 值。两条路线均按原始 P 小于阈值筛选，双输入审计也采用此规则，不能用上游 `selected` 代替。核对 `mummichog_sig_mz.txt` 时注意其中 m/z 四舍五入到四位小数后去重。
- [本地] 官方 `mummichog_input.tsv` 按 `mz, rtime, p-value, statistic, id` 排列，必须提供保留时间及统计量。可识别 `rt`、`rt_med`、`retention_time`，统计量可来自 log2FC 或 statistic、stat、f_statistic。内置实现不要求这两列，只记录提供的观测列。已提供的坏值报错，实测零值保留。官方将阈值 0 解释为自动选阈值，因此本地调用官方时要求 (0,1]。内置阈值 0 表示没有特征入选。
- [官方] v2.7 CLI 参数为 `-f` 输入、`-o` 输出名、`-k` 工作目录、`-m` 模式、`-p` 置换次数、`-c` 阈值、`-d` 建模方式。仅接受本次工作目录下唯一的 `<时间戳>.res/tables/mcg_pathwayanalysis_res.tsv`。其中 `p-value` 是调整 P，`overlap_features (id)` 是化合物编号，不能当作本地特征编号。
- [本地] 内置实现依赖本地 kegg_id 或 kegg 和校验过的 KEGG 映射，使用 Fisher 右尾和等量无放回置换。它不做官方的加合物、RT 共洗脱或 EmpCpd 合并。内置秩法按各通路自己的置换结果计算 `(rank+1)/(n_perm+1)`，Gamma 拟合使用合并的置换结果。两条路线全背景入选时均标记退化。内置另记录零分布退化等原因，不能据退化结果判显著。
- [本地] 核对 `enrichment_analysis_mummichog_result.csv` 和 `enrichment_analysis_mummichog_summary.txt` 的实际方法、资源、行数和退化标记。内置 pvalue 是原始 Fisher P，padj 是置换调整 P。零行不能直接解释为没有生物学差异。

## 4. 未核实

[未核实] 本次部署的资源、第三方服务和可执行版本需按运行证据核对。合成映射只能验证计算与交接，无法证明真实样本的生物学效应。上游版本与查证限制见 evidence.md。

## 5. 主要来源

- [官方] mummichog 官方站 <https://mummichog.org/>（现重定向 `shuzhao-li.github.io/mummichog.org/`，访问 2026-12-18）：主页原文「free **Python** program」与 `pip install mummichog`/`mummichog1`；Software 页输入格式「m/z, retention time, p-value, statistic score」与 v2 输出结构；v1.0.9 手册页（`-m` 默认 `dpj`、`-d` 默认 `gamma`、`-p` 默认 100）；Publications 页指定引用 Li 2013。
- [官方] 官方仓库 `metabolomics-cloud/mummichog`（原 `shuzhao-li/mummichog`）分支 `mummichog-2.7`（`VERSION='2.7.0'`）源码：`config.py`（`wanted_adduct_list` 四模式、`RETENTION_TIME_TOLERANCE_FRAC=0.02`、`mz_tolerance`、`SIGNIFICANCE_CUTOFF=0.05`）、`functional_analysis.py`（`cpd_enrich_test`、`P.p_EASE = P.p_FET`、`adjusted_p should be model p-value, not fdr`、`get_adjust_p_by_permutations`）、`get_user_data.py`（`cli_options()` 默认 `cutoff=0`/`mode='pos_default'`/`permutation=100`、`text_to_ListOfMassFeatures` 列序）、`reporting.py:386-388` 官方表头；分支 `master`（v3 开发版）`main.py`/`parameters.py`（argparse、`-o` 变输出目录、`ppm=10`、输出 `mcg_output.json`）。
- [官方] PyPI <https://pypi.org/pypi/mummichog/json>（`2.7.0`，2024-05-30 上传，`requires_python >=3.4`）；<https://pypi.org/pypi/mummichog1/json>（v1 系列）。
- [官方] MetaboAnalyst 6.0 模块总览页 <https://www.metaboanalyst.ca/MetaboAnalyst/ModuleView.xhtml>：「Functional Analysis [LC-MS1] … based on the mummichog or GSEA algorithms」——**这是 MetaboAnalyst 对自己的描述，不是 mummichog 的 CLI 手册**。
- [论文] Li S, Park Y, Duraisingham S, et al. 2013, *PLoS Comput Biol* **9(7):e1003123**, DOI **10.1371/journal.pcbi.1003123**, **PMID 23861661**（PMC3701697，全文已取）——**注意**：早前线索的 PMID 23696746 是错的（实为 Campylobacter jejuni 转录组论文）。正文要点：requires **two lists**（significant/reference）；「The basic test … is Fisher's exact test」；置换抽取等量参考特征、**所有通路的置换 p 都用于零分布**（与 Berriz 只取最小 p 不同）；可对 `-log10(p)` 做 **Gamma 拟合**；「Both FET p-value and adjusted p-value are reported」；正文**无 ppm 数值**，`p≈0.05` 与 `0.001–0.2` 扫描、尿样 `p<0.01`（524 特征）均为**研究设置、非默认**。
- [论文] Berriz G, et al. 2003, *Bioinformatics* 19(18):2502–2504, **10.1093/bioinformatics/btg363**（秩法）；Hosack D, et al. 2003, *Genome Biology* 4(10):R70, **10.1186/gb-2003-4-10-r70**（EASE，**v2.7 起官方已取消**）；Pang Z, et al. 2024, *Nucleic Acids Res* 52(W1):W398–W406, **10.1093/nar/gkae253**（PMC11223798；MetaboAnalyst 6.0 平台版，**非 mummichog 手册**）。
- [本地] `src/tools/pathway_enrichment/{_enrichment.py,mummichog.py,gsea.py,_input_evidence.py}`、`src/mcp_server/registrations/pathway_enrichment.py`、`src/tool_catalog.json`、`src/quality_engine.py:74-78`、`src/tools/pathway_enrichment/README.md`；本轮合成数据函数级探针。完整题录、逐行定位、与其他入口的分工与逐条未核实原因见同目录 `evidence.md`；共享事实（`pathway_input_audit.json` 字段族、KEGG 快照身份、03+04 双输入契约）见主责手册 `pathway_enrichment_ora`。
