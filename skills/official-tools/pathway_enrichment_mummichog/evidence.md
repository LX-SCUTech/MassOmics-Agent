# `pathway_enrichment_mummichog` — 查证附录（evidence）

## 1. 本地契约核对（2026-12-24）

下列调用和输出依据当前源码。上游取证日期与版本沿用原始文献记录，未重新访问远程资料。相关外置回归见 `test_batch15_pathway.py`、`test_batch16_mummichog.py` 和 `test_step13_enrichment_analysis.py`。

### 调用入口

[本地] `src/mcp_server/registrations/pathway_enrichment.py` 调用 `mummichog.py` 导出的 `_enrichment.py::enrichment_analysis_mummichog_impl`。优先探测官方 Python CLI。仅在未安装时使用本地已注释特征检验。CLI 超时、非零退出、主表缺失、重复或格式错误均应交回 B 处理。

### 参数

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

### 边界

- [本地] 全量背景需要正的 m/z 和 [0,1] 内的原始 P 值。两条路线均按原始 P 小于阈值筛选，双输入审计也采用此规则，不能用上游 `selected` 代替。核对 `mummichog_sig_mz.txt` 时注意其中 m/z 四舍五入到四位小数后去重。
- [本地] 官方 `mummichog_input.tsv` 按 `mz, rtime, p-value, statistic, id` 排列，必须提供保留时间及统计量。可识别 `rt`、`rt_med`、`retention_time`，统计量可来自 log2FC 或 statistic、stat、f_statistic。内置实现不要求这两列，只记录提供的观测列。已提供的坏值报错，实测零值保留。官方将阈值 0 解释为自动选阈值，因此本地调用官方时要求 (0,1]。内置阈值 0 表示没有特征入选。
- [官方] v2.7 CLI 参数为 `-f` 输入、`-o` 输出名、`-k` 工作目录、`-m` 模式、`-p` 置换次数、`-c` 阈值、`-d` 建模方式。仅接受本次工作目录下唯一的 `<时间戳>.res/tables/mcg_pathwayanalysis_res.tsv`。其中 `p-value` 是调整 P，`overlap_features (id)` 是化合物编号，不能当作本地特征编号。
- [本地] 内置实现依赖本地 kegg_id 或 kegg 和校验过的 KEGG 映射，使用 Fisher 右尾和等量无放回置换。它不做官方的加合物、RT 共洗脱或 EmpCpd 合并。内置秩法按各通路自己的置换结果计算 `(rank+1)/(n_perm+1)`，Gamma 拟合使用合并的置换结果。两条路线全背景入选时均标记退化。内置另记录零分布退化等原因，不能据退化结果判显著。
- [本地] 核对 `enrichment_analysis_mummichog_result.csv` 和 `enrichment_analysis_mummichog_summary.txt` 的实际方法、资源、行数和退化标记。内置 pvalue 是原始 Fisher P，padj 是置换调整 P。零行不能直接解释为没有生物学差异。

## 2. `[官方]` 来源（全部访问日期 2026-12-18，下载件在 `scripts/pathway_enrichment_mummichog/`）

| # | 条目 | URL / 本地文件 | 本轮定位到 |
|---|---|---|---|
| S1 | mummichog 官方主页（重定向 `shuzhao-li.github.io/mummichog.org/`，页脚 `Copyright © 2016-2020`） | `mummichog_org_home.html`；<https://mummichog.org/> | 「Mummichog is a free **Python** program for analyzing data from high throughput, untargeted metabolomics」；`pip install mummichog1` / `pip install mummichog`；示例 `mummichog -f myData -o myResult` |
| S2 | 官方「Software」页 | `mummichog_org_software.html`；<https://shuzhao-li.github.io/mummichog.org/software.html> | 输入格式逐字「m/z, retention time, p-value, statistic score」；v2 输出结构 `tables/`、`ListOfEmpiricalCompounds.csv`、`mcg_pathwayanalysis_*.csv/.xlsx`、`mcg_modularanalysis_*`、`figures/`；「major change in version 2 is the **enforcement of retention time** in grouping isotopes/adducts」 |
| S3 | 官方「Old manual for version 1.0.9」 | `mummichog_org_old_v1.html`；<https://shuzhao-li.github.io/mummichog.org/old_v1.html> | v1 CLI 全表：`-n/--network`（`human/human_mfn/mouse/fly/yeast`）、`-m/--mode`（`positive/negative/dpj`，**默认 `dpj`**）、`-u/--instrument`（整数即 ppm，**默认 10**）、`-p/--permutation`（**默认 100**）、`-z/--force_primary_ion`（默认 `False`）、`-d/--modeling`（`no/gamma`，**v1 默认 `gamma`**）；v1 是**两文件输入** |
| S4 | 官方仓库（原 `shuzhao-li/mummichog` → 301 `metabolomics-cloud/mummichog`），`default_branch=master`，5 分支、**0 tag** | `github_repo.json`/`github_branches.json`/`github_tags.json` | `mummichog-2.7` = v2.7.0；`master` = v3 开发版；`LICENSE` 文件内 **BSD-3-Clause**（GitHub API 分类为 `NOASSERTION`） |
| S5 | **v2.7 官方源码**（分支 `mummichog-2.7`，`VERSION='2.7.0'`） | `m27_{config,functional_analysis,get_user_data,reporting,models,ions,main,command_line}.py`、`m27_setup_root.py`、`m27_README_root.md` | `config.py`：`SIGNIFICANCE_CUTOFF=0.05`、`RETENTION_TIME_TOLERANCE_FRAC=0.02`、`MASS_RANGE=(50,2000)`、`SEARCH_STEPS=4`、`MODULE_SIZE_LIMIT=100`（**模体**上限，非通路上限）、`wanted_adduct_list`（本轮逐项清点：`pos_default` 8 / `generic_positive` 25 / `negative` 16 / `dpj_positive` 12）、`primary_ions` 6 项、`mz_tolerance` 非整数 tan 默认 `0.000010×mz`；`functional_analysis.py`：`fisher_exact(...,'greater')`、`:232` `P.p_EASE = P.p_FET`（注释「taking out EASE」）、`:207` 注释「**adjusted_p should be model p-value, not fdr**」、`get_adjust_p_by_permutations`（`-d gamma` → `gamma.fit(-log10(record))`，否则秩法 `(index+1)/(len(record)+1)`）；`get_user_data.py`：`cli_options()` 默认 `'cutoff': 0`、`'modeling': None`、`'mode': 'pos_default'`、`'permutation': 100`、`'network'` 默认 human 模型；`reporting.py:387` 官方通路表头逐字 |
| S6 | **v3 开发版源码**（分支 `master`） | `master_main.py`、`master_parameters.py`、`master_pathwayAnalysis.py`、`master_README.md` | `main.py` 改 `argparse`（`-i/--infile`、`-o/--output` 变**输出目录**、`-d/--workdir`、`--ppm`、`-a/--annotation`）；`parameters.py` `PARAMETERS` 默认 `cutoff=0.05`、`ppm=10`、`permutation=100`、`mode='pos_default'`；`algorithms/pathwayAnalysis.py` 仍 `P.p_EASE = P.p_FET`；输出 `mcg_output.json` |
| S7 | PyPI `mummichog` | `pkgs_mummichog_27.json`；<https://pypi.org/pypi/mummichog/json> | `version=2.7.0`，`2.7.0` 上传 `2024-05-30T01:57:54`；`requires_python >=3.4`；`requires_dist=['matplotlib','networkx>=2','numpy','scipy','xlsxwriter']` |
| S8 | PyPI `mummichog1` | `pkgs_mummichog1.json` | `version=1.0.11`（v1 系列仍在 PyPI） |
| S9 | MetaboAnalyst 6.0 模块总览页 | `metaboanalyst_mummichog_page.html`；<https://www.metaboanalyst.ca/MetaboAnalyst/ModuleView.xhtml> | 「Functional Analysis [LC-MS1] … based on the **mummichog or GSEA algorithms**」——**MetaboAnalyst 对自己的描述，不是 mummichog CLI 手册** |
| S10 | 官方「Publications」页 | `mummichog_publications.html` | 「Please cite this paper if you use mummichog: Li et al. (2013) **Predicting network activity from high throughput metabolomics**. PLoS computational biology 9.7: e1003123」 |
| S11 | 官方「Notebooks」页 | `mummichog_notebooks.html` | 教学 notebook 列表（本轮**未**逐个打开） |

**官方资料事实小结（写手册用的五条硬事实）**：①官方是 **Python 程序**，**无官方 R 包**；
②官方 v2.7 默认 `mode=pos_default`、`permutation=100`、`modeling=None`、`cutoff=0`（⇒ 自动挑 p 热点）；
③官方无 **BH/FDR/q 值**概念（源码注释 + 论文全文无 FDR 字样，`li2013_plos.txt` grep 0 命中）；
④官方 **v2.7 起取消 EASE**；⑤官方 v2.7 **无通路大小过滤**（`MODULE_SIZE_LIMIT` 是模体上限）。

## 3. `[论文]` 来源

| # | 题名 | 作者 | 年份 | 期刊/卷/页 | DOI / PMID | 定位与类别 |
|---|---|---|---|---|---|---|
| P1 | Predicting Network Activity from High Throughput Metabolomics | Li S, Park Y, Duraisingham S, Strobel FH, Khan N, Soltow QA, Jones DP, Pulendran B | 2013-07-04 | *PLoS Comput Biol* **9(7):e1003123** | **10.1371/journal.pcbi.1003123**；**PMID 23861661**；PMC3701697 | **mummichog 原始方法论文**。三路全文（PLOS 官方 PDF `li2013_plos.pdf` 2,129,048 B、PMC XML `pmc3701697.xml`、PMC HTML）。**题录更正**：早前线索的 **PMID 23696746 是错的**（实为 Campylobacter jejuni 转录组论文），本轮以 Crossref + NCBI `esummary(23861661)` + Europe PMC 三路核对 |
| P2 | Characterizing gene sets with FuncAssociate | Berriz G, King O, Bryant B, Sander C, Roth F | 2003 | *Bioinformatics* **19(18):2502–2504** | **10.1093/bioinformatics/btg363** | Berriz 秩法（P1 参考文献 [44]、官方源码 `get_adjust_p_by_permutations` 引用来源）。仅题录 |
| P3 | Identifying biological themes within lists of genes with EASE | Hosack D, Dennis G Jr, Sherman B, Lane H, Lempicki R | 2003 | *Genome Biology* **4(10):R70** | **10.1186/gb-2003-4-10-r70** | EASE 修正（P1 参考文献 [45]）；**官方 v2.7 起已取消 EASE**。仅题录 |
| P4 | MetaboAnalyst 6.0: towards a unified platform for metabolomics data processing, analysis and interpretation | Pang Z, Lu Y, Zhou G, Hui F, Xu L, Viau C, Spigelman AF, MacDonald PE, Wishart DS, Li S, Xia J | 2024 | *Nucleic Acids Res* **52(W1):W398–W406** | **10.1093/nar/gkae253**；PMC11223798 | **平台论文，不是 mummichog 手册**。全文核对：MetaboAnalyst 自 4.0 起基于 mummichog/GSEA；5.0 引入 **RT** 计算经验化合物；6.0 引入 **MS2** 过滤经验化合物；其参考文献 58 逐字为 Li 2013 |

**P1 关键定位（本轮以取证件复核，逐条标注类别）**

- 「mummichog requires **two lists** of m/z features, the **significant list** and the **reference list**」（方法论文）。
- 「The basic test for pathway enrichment here is **Fisher's exact test (FET)**」；总体显著性「estimated based on a method by **Berriz et al [44]**, which ranks the p-value from real data among the p-values from permutation data」；「a **more conservative version of FET, EASE**, is adopted … take out one hit from each pathway」（方法论文）。
- 置换步骤：「A list of permutation features (**equal length to Lsig**) is generated by **randomly sampling Lref**」；「**Slightly different from Berriz et al [44], all p-values not just the minimal p-values in each permutation are used**」；「**Both FET p-value and adjusted p-value are reported**」（方法论文）。
- 零分布建模：「Using **maximum likelihood estimation**, these p-values are modeled as a **Gamma distribution** … and a **CDF** is calculated」（方法论文）。
- p 截断**只是研究设置**：「In the moDC data, we chose Lsig by a cutoff value **p~0.05**. When we vary this cutoff from **0.001 to 0.2**…」；尿样案例「**524 features (p<0.01** by student t-test)」（方法论文，**非默认**）。
- **ppm 容差**：论文正文**无** ppm 数值与质量窗设置（grep PLOS 文本与 PMC XML：`ppm` 仅出现在参考文献 [33] 标题）⇒ **文献未报告**，`SKILL.md` 因此只引用官方源码的 10 ppm 默认，不引用论文。

**共享分工（口径卡第五节）**：`pathway_input_audit.json` 字段族、`observed_universe` 语义、03+04 双输入契约、
KEGG 快照身份与各库许可的**主责手册是 `pathway_enrichment_ora`** ⇒ 本手册只写要点一句 + 指向，不整段复制。
本入口的两种结果表、输入列顺序及置换计算规则见第 1、4 节。

## 4. 本地实现及查证限制

- `get_user_data.py:51–92,325–338,395–429`（官方 2.7.0 安装包）按固定列序把前四项转成浮点数，第五项为可选编号。阈值 0 会触发自动选择。输出目录取时间戳及 `-o` 参数。
- `reporting.py:297–304,386–404`（同一安装包）把主表放在本次输出目录的 `tables` 中。MOA 的 `_parse_mummichog_official_output` 保留七列，依次为 `pathway`、`overlap_size`、`pathway_size`、`p-value`、`overlap_EmpiricalCompounds (id)`、`overlap_features (id)`、`overlap_features (name)`。计数须为整数且满足 0 ≤ overlap_size ≤ pathway_size。官方会报告两者均为零的通路，这不能解释为命中。
- `_enrichment.py::enrichment_analysis_mummichog_impl` 优先查找可执行文件，再查找可导入的模块。真实 2.7.0 包隔离复验使用外置 387 特征数据。该输入在本地默认阈值下全部入选，摘要记录退化。此项只能验证程序调用、结果解析和退化标记。
- `_enrichment.py::_mummichog_algorithm_equivalent` 按特征计算，输出 `pathway`、`pathway_size`、`overlap_size`、`overlap_ratio`、`pvalue`、`padj`、`overlap_empirical_compounds`、`overlap_features`。这里的成员分别为 KEGG 编号和特征编号。内置秩法下限为 `1/(n_perm+1)`，官方 2.7 的秩法使用合并记录长度作为分母中的置换数。Gamma 拟合失败时内置实现使用秩法并记录退化。
- `_input_evidence.py::prepare_pathway_input` 以 `selection_mode="mummichog"` 记录原始 P 值筛选。双输入先检查公共证据文件、主表、摘要和两份输入记录是否已存在。官方包在独立工作目录生成文件，不读取旧结果。
- 未核实其他 CLI 大版本的输出布局或真实部署时的包版本。离线测试不证明样本存在生物学差异。
