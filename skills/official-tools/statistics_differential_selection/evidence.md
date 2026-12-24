# `statistics_differential_selection` — 查证附录（evidence）

> **2026-12-24 实现变更**　以下相对路径均从 `src/tools/statistics/` 起算。差异筛选由 `differential/feature_selection.py` 调用 `differential/_stats.py`，两组检验及 BH 共用 `univariate/_two_group_core.py`。Mann–Whitney 采用 auto，组序以 `comparison_groups` 优先。联合筛选需要完整 VIP 表及完全一致的样本集合。
> 下文保留迁移前的查证记录。历史路径、行号、参数行为及探针结果仅说明当时版本，当前契约见同目录 `SKILL.md`。

- 用途：`SKILL.md` 的完整来源题录、代码/文档定位、逐条未核实原因。**B 不读本文件**
  （`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`），B 必须知道的要点都已在 `SKILL.md` 正文。
- 建设日期：2026-12-18（北京时间）。
- 口径：`outputspace/20261218_111029_634698/建设口径卡.md`；调查报告：`reports/13_statistics_differential_selection.md`（506 行，已复核）；
  复核结论：`复核记录.md`「13 · statistics_differential_selection」一节（结论：通过）。
- 取证件目录：`outputspace/20261218_111029_634698/scripts/statistics_differential_selection/`（21 件：scipy/ statsmodels / R 官方页、
  `ropls` 1.46.0 手册、Crossref 题录含 `crossref_wold2001b.json` 那次 DOI 纠正）。
- 本轮新增探针（只读 + 临时目录、不写运行目录外的位置、不调模型、不执行真实分析程序）：
  `scripts/probe13/probe_diff_selection.py`、`scripts/probe13/probe_result.json`（20 项 P1–P20，运行环境 scipy **1.17.1**）。
- 本轮只写 `skills/official-tools/statistics_differential_selection/{SKILL.md,evidence.md}`；未改任何正式代码、配置、
  工具目录定义、现有测试、台账；未改工具描述/schema（`tests/test_b_mcp_exposure.py` 的 29 个名字与 19 个 schema 哈希不变）；未提交 Git。

## 0. 本轮重新核实的代码事实（独立核对，未直接引用报告）

| 断言 | 本轮核对方式 | 结果 |
|---|---|---|
| 包装函数 `statistics_differential_selection_tool` 直接调 `select_differential_features`，只回传 `{"audit": ...}` | 实读 `registrations/statistics.py:291-355` | 一致 |
| 统计与阈值计算 | 迁移前记录见 `20261224_batch8/original` 中的原手册和源码 | 现行实现见页首 |
| MCP **22 参数 / 13 必填**，与 catalog `required_parameters` 13 项逐项一致 | 读 `scripts/tool_snapshot.json` 该条目 22 键；对比 `src/tool_catalog.json` 对应条目 | 一致 |
| 22 个参数全部被引用（无死参数） | 读 `feature_selection.py` 全文与包装签名逐项比对 | 一致 |
| **`mannwhitneyu(..., method="asymptotic", use_continuity=True)` 硬编码** | 实读 `原综合统计模块行 1646-1648`；scipy 官方页 `method` 默认 `'auto'`（`scripts/…/scipy1.17_mannwhitneyu.html`）；探针 P1 | 一致（n=3v3：`auto` 0.1 vs 本地 0.080856） |
| `ttest_ind(..., equal_var=False)` = Welch；ANOVA 走 `f_oneway` 且未传 `equal_var` | 实读 `原综合统计模块行 1643-1649`；官方页 S2/S4 | 一致 |
| **up/down 方向由组名字母序**：`levels=sorted(unique)`，`effect=mean(levels[1])−mean(levels[0])` | 实读 `feature_selection.py:114-116`、`原综合统计模块行 1650-1652`；探针 P5（`contrast="A vs B"` → `effect_direction="B minus A"`）、P20（B 更低 → 落 `down.csv`） | 一致 |
| **`output_dir` 只有 `os.makedirs(exist_ok=True)`、全文件无 `resolve_run_dir`**；包装层也未调；同模块 PCA/HCA 等 6 处包装确调 `resolve_run_dir` | 实读 `feature_selection.py:264`；`grep -c resolve_run_dir` = 0；`statistics.py:62,207,273,371,396,426` 有该调用；探针 P2 确认自建目录成功、写出 5 个文件 | 一致（**与工具 description 不符，仅本入口**） |
| **`log2fc` 列只在 `fc_definition=="log2_mean_ratio"` 时产出** | 实读 `feature_selection.py:368-371`；探针 P3（有 `log2fc`）/P4（只有 `fc`） | 一致 |
| 火山图入口需 `feature_id`/`log2fc`/`pvalue`/`significant` 四列（小写） | 实读 `src/tools/statistics/visualization/plots.py:59-61,82-84`（缺列即 `ValueError`） | 一致（跨入口契约衔接点，SKILL.md §3.7 已写） |
| `use_fdr` 与 `fdr_method` 不一致 → `ValueError` | 实读 `feature_selection.py:82-85`；探针 P6 | 一致 |
| `use_fc_threshold=false` 时 `log2fc_threshold` 是死值 | 实读 `feature_selection.py:355-357`（传全 NaN effect）+ `原综合统计模块行 1801`（`np.isnan(...).all()` 判定）；探针 P8：阈值 0.5 与 100.0 均得 `n_selected=6` | 一致 |
| 多组须 `fc_definition="not_applicable"` + `use_fc_threshold=false` | 实读 `validate_fc_contract`（`:59-66`）；探针 P10 报错文本一致 | 一致 |
| `log2_mean_ratio` 需要线性强度源（词法匹配），`intensity_scale="unknown"` 被拒 | 实读 `feature_selection.py:330-341`；探针 P13 | 一致 |
| `difference_of_transformed_means` 还要求 `contrast` 声明变换尺度 | 实读 `feature_selection.py:298-301`；探针 P16 报错文本一致 | 一致（**调查报告未列此门禁**，见 §6） |
| 阈值边界：p 用严格 `<`、`|fc|` 用 `>=` | 实读 `原综合统计模块行 1798-1802`；探针 P18（p==阈值 → False；|fc|==阈值 → True；0.999 → False） | 一致 |
| `fdr_method="none"` 时 `padj` 整列 NaN、用原始 p 判定 | 实读 `feature_selection.py:350-351`；探针 P19 | 一致 |
| BH 家族不含 `untestable` | 实读 `原综合统计模块行 1576-1580`（`ok=~np.isnan`，`m=len(p)`）；探针 P14：3 特征含 1 个常数 → `multiplicity_family_size=2`、`n_untestable=1` | 一致 |
| 常数特征 Welch → p=NaN→`untestable`；**MWU → p=1.0→`not_significant`** | 探针 P15：`statistic=4.5, pvalue=1.0, selection_status=not_significant, n_untestable=0` | 一致 |
| VIP 缺失即 `ValueError`、不降级；`vip_input_dir` 只在 `statistics_and_vip` 下被接受 | 实读 `_vip_evidence`（`:165-214`）、`:258`；探针 P11/P12 报错文本一致 | 一致 |
| `contrast` 必须字面包含每个组名 | 实读 `feature_selection.py:289-296`；探针 P17 | 一致 |
| **不调 R / ropls / statsmodels** | 实读 `feature_selection.py` 全文（无 subprocess / 无 Rscript）、`原综合统计模块` 无 statsmodels 导入；catalog `requires_external_runtime=false` | 一致 |
| `fdr_method` 命名跨入口不统一（本入口 `benjamini_hochberg`/`none`；two_group/multi_group 为 `fdr_bh`） | 读 `复核记录.md:242` 与该节、`two_group.py` 侧已核实结论 | 一致 |

### 0.1 与调查报告的差异（本轮新发现，只登记不改任何文件）

1. **调查报告未列出 `difference_of_transformed_means` 的 `contrast` 声明门禁**（`feature_selection.py:298-301`：`"transform" in contrast or transform_method in contrast`）。
   已补进 `SKILL.md` §2/§3.5；探针 P16 复现。
2. **`validate_fc_contract` 的直接调用签名缺省 `group_count=0`**（`feature_selection.py:59-66`）：因此
   `validate_fc_contract("welch_t", "log2_mean_ratio", True)` 这类**不传组数**的直接调用会因 `elif fc_definition == "not_applicable"` 匹配不到
   而放行，形成「文档明令禁止、函数却不拦」的缝隙；`select_differential_features` 的两处调用（`:96` 不传组数、`:117` 传真实组数）里只有后者生效，
   **入口路径行为正确**（探针 P10 复现拒绝）。仅登记，供主代理评估是否需要收紧。
3. **`contrast` 子串检查的宽松性**：探针 P20 里 `contrast="A vs B"` 而 `effect_direction="B minus A"` 同时成立——文本与方向无关，已在
   `SKILL.md` 易错点②写死。
4. 调查报告 §3.1 说 `transform_method` 合法值「实为 `{log2p1, log10, none}`」；本轮确认该校验发生在 `load_feature_views` 之后
   （`feature_selection.py:317-318`），即**上游 view 一致性校验先于 transform 枚举校验**，与报告结论不冲突，仅补顺序。

## 1. 归属划分（写手册时的身份基准）

| 层 | 归属 |
|---|---|
| 统计量 / p 值 / `'auto'` 方法选择 / 连续性校正 / ANOVA 常数输入行为 | **上游官方 scipy.stats**（`[官方]`）；本入口不重写检验算法 |
| BH-FDR 实现 `_bh_fdr` | **MOA 自有实现**，语义对齐 R `p.adjust(method="fdr")`；本轮只读代码与报告已做的 statsmodels 对拍，**未重跑** |
| 阈值判定 `_significance`（`<` p、`>=` |fc|）、`untestable` 三态、方向约定、VIP 组合规则（交集）、审计 meta | **MOA 自有编排**（`[本地]`），不是任何上游官方功能 |
| 数组 / 表读写 | numpy 2.4.6 / pandas 3.1.2 |
| R / ropls / statsmodels | **本入口不调用**；`vip_input_dir` 路径只读**别的入口**产出的 `statistical_analysis_simca_result.csv` |
| 上游质谱软件（XCMS/MZmine/OpenMS） | **无**——本入口不调用任何上游质谱软件 |
| MCP 注册与包装 | `src/mcp_server/registrations/statistics.py:291-355` |

## 2. `[官方]` 来源（访问 2026-12-18；下载件在 `scripts/statistics_differential_selection/`）

| # | 条目 | 文件 / URL | 定位到的段落 |
|---|---|---|---|
| S1 | `scipy.stats.false_discovery_control` | `scipy1.17_false_discovery_control.html`；<https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.false_discovery_control.html> | 签名 `false_discovery_control(ps, *, axis=0, method='bh')`；`method∈{'bh','by'}`；Notes：adjusted p 与 R `p.adjust`、statsmodels `multipletests` 可比；参考 [1]=BH 1995 |
| S2 | `scipy.stats.ttest_ind` | `scipy1.17_ttest_ind.html`；<https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ttest_ind.html> | `equal_var` 默认 `True`；「`False` perform Welch's t-test, which does not assume equal population variance」（Added in 0.11.0）；`nan_policy` 默认 `'propagate'` |
| S3 | `scipy.stats.mannwhitneyu` | `scipy1.17_mannwhitneyu.html`；<https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.mannwhitneyu.html> | `method∈{'auto','asymptotic','exact'}`，默认 `'auto'`；`'auto': chooses 'exact' when the size of one of the samples is less than or equal to 8 and there are no ties; chooses 'asymptotic' otherwise`；`use_continuity` 默认 True，**仅在 `method='asymptotic'` 生效**；`method != 'asymptotic'` 时无 `zstatistic` |
| S4 | `scipy.stats.f_oneway` | `scipy1.17_f_oneway.html`；<https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.f_oneway.html> | 签名含 `equal_var=True`（本入口不传 → 经典等方差 ANOVA）；Notes 三项假设；每组内全同 → `(inf, 0)`、全部相同 → `(nan, nan)`；每组至少 1 个观测且至少一组长度 >1 |
| S5 | `statsmodels.stats.multitest.multipletests`（0.15.0，**本入口不使用**） | `statsmodels_multipletests.html` | method 列表含 `fdr_bh`/`fdr_by`/`fdr_tsbh`/`fdr_tsbky`/`fdr_gbs` 等 → 对照本入口只实现 BH |
| S6 | R `stats::p.adjust` | `r_p_adjust.html`；<https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html> | `"BH"`（别名 `"fdr"`）为 Benjamini & Hochberg (1995)；`"BH"`/`"BY"` 控 FDR；`n` 必须 ≥ `length(p)` |
| S7 | `ropls` 参考手册（首页自报 **1.46.0**） | `ropls_refman.pdf`/`.txt`；<https://bioconductor.org/packages/release/bioc/manuals/ropls/man/ropls.pdf> | Value 节：`vipVn`「PLS(-DA): Variable Importance in Projection; OPLS(-DA): Variable Importance for Prediction（**VIP4,p** from Galindo-Prieto et al, 2014）」、`orthoVipVn`=VIP4,o。**仅作 VIP 语义参考；本入口不调用 ropls**；手册**未给 VIP 阈值规则** |
| S8 | 本地运行环境 scipy **1.17.1** 源码/docstring | `<conda_env>/moa/lib/python3.11/site-packages/scipy`（只读 `inspect`） | 实际签名与 S2/S3/S4 一致；`_mwu_choose_method(n1,n2,ties)`：`n1>8 and n2>8 → asymptotic`；有 ties → asymptotic；否则 exact ⇒ 与 S3 表述语义等价 |

## 3. `[论文]` 来源（Crossref 题录，2026-12-18）

| # | 题名 | 作者 | 年 | 期刊/卷/页 | DOI | 备注 |
|---|---|---|---|---|---|---|
| P1 | *Controlling the False Discovery Rate: A Practical and Powerful Approach to Multiple Testing* | Benjamini Y., Hochberg Y. | 1995 | J. R. Stat. Soc. Ser. B 57(1):289–300 | **10.1111/j.2517-6161.1995.tb02031.x** | `fdr_method="benjamini_hochberg"` 的方法底层；S1 参考[1]、S6 明引 |
| P2 | *The positive false discovery rate: a Bayesian interpretation and the q-value* | Storey J. D. | 2003 | Ann. Statist. 31(6):2013–2035 | **10.1214/aos/1074290335** | q-value/π₀，**本入口未实现**（`fdr_method` 只有两个枚举） |
| P3 | *PLS-regression: a basic tool of chemometrics* | Wold S., Sjöström M., Eriksson L. | 2001 | Chemom. Intell. Lab. Syst. 58:109–130 | **10.1016/s0169-7439(01)00155-1** | VIP/PLS 概念的经典来源。**DOI 纠正记录**：`10.1002/cem.709` 实为 Harshman & Hong 2002，**不是** Wold 2001（见 `crossref_wold2001b.json`） |
| P4 | *Variable influence on projection (VIP) for orthogonal projections to latent structures (OPLS)* | Galindo-Prieto B., Eriksson L., Trygg J. | 2014 | J. Chemometrics 28(8):623–632 | **10.1002/cem.2627** | ropls `vipVn`(VIP4,p)/`orthoVipVn`(VIP4,o) 出处（S7 明引） |
| P5 | *Analysis of the Human Adult Urinary Metabolome Variations with Age, Body Mass Index, and Gender…* | Thévenot E. A. 等 | 2015 | J. Proteome Res. 14(8):3322–3335 | **10.1021/acs.jproteome.5b00354** | `ropls` 的论文出处 |

> P3/P4/P5 是解释「VIP 是什么」的文献，**不是本入口算法的实现来源**（本入口不算 VIP，只消费上游 VIP）。

## 4. 本轮探针（`scripts/probe13/probe_diff_selection.py` → `probe_result.json`）

全部用**合成数组 + 临时目录**，不写运行目录外文件，不执行真实分析程序。20 项，关键结果：

| 项 | 结果 |
|---|---|
| P1 `mannwhitneyu` asymptotic vs auto（n=3v3） | `auto` p=**0.1**（exact）vs 本入口 p=**0.080856**（asymptotic+连续性校正） |
| P2 `output_dir` 自建 | 目录不存在时**创建成功**；产出 5 个文件（statistics/selected/up/down/audit） |
| P3/P4 列名 | `log2_mean_ratio`：含 `log2fc` 与 `fc`；`difference_of_transformed_means`：**无 `log2fc`**，只有 `fc`；两者都有小写 `significant`/`selection_status`/`selected` |
| P5/P20 方向 | `contrast="A vs B"` → `effect_direction="B minus A"`；B 更低 → 落 `down.csv` |
| P6/P7/P10/P11/P12/P13/P16/P17 | 全部按显式契约 `ValueError`（`use_fdr` 不一致、`not_applicable`+阈值、多组契约、缺 VIP、`vip_input_dir` 无规则、`intensity_scale="unknown"`、未声明变换尺度、`contrast` 未指名组名） |
| P8 | `log2fc_threshold` 0.5 与 100.0 在 `use_fc_threshold=false` 下得到**同样** `n_selected=6`（死值） |
| P9 | 合法零命中：`selected.csv` 只有表头 |
| P14 | 3 特征含 1 个常数 → `n_features_total=3, n_features_tested=2, multiplicity_family_size=2, n_untestable=1, untestable_feature_ids=["F000"]` |
| P15 | 常数特征 MWU：`statistic=4.5, pvalue=1.0, selection_status=not_significant, n_untestable=0` |
| P18 | p==阈值 → **False**；|fc|==阈值 → **True**；|fc|=0.999 → False |
| P19 | `fdr_method="none"` → `padj` 整列 NaN，仍写出 `fdr_method="none"` |

## 5. `[未核实]`（逐条写原因）

1. **「VIP > 1 才算重要」的官方出处**：S7 只给 `vipVn`/`orthoVipVn` 的**定义**，未给阈值规则；P3/P4 全文未取得（只有 Crossref 题录）
   → 只能写「`vip_threshold=1.0` 是本入口默认值，不是官方阈值规则」。
2. **ropls 1.38.0 手册**：本轮只取到 release 页的 1.46.0 手册；本机注释提到的 1.38.0（rlib_B / Bioconductor 3.20）未取得。
   本入口不调用 ropls，仅影响 VIP 度量表述的版本引用。
3. **`intensity_scale` 的真实性**：代码是字符串匹配（`linear`/`raw intensity`/`peak area`），不验证数值真是线性尺度；上游已 log 却声明 `linear` 时程序不发现。
4. **scipy 引入 `mannwhitneyu` 的 `method` 参数的具体版本号**：只核到 S3 的取值规则与 S8 的本地源码，未核 release notes 的引入版本。
   不影响结论（本入口硬编码 `asymptotic`，不随 scipy 版本变）。
5. **真实数据上的端到端行为**：本轮只用合成数组；未执行真实分析程序，未跑仓内测试，未在真实运行目录验证 `metadata_csv` 角色列别名与 `quantitative_matrix` 路径。
6. **`wold` 经典 VIP 与 ropls VIP4,p 的数值等价性**：只读到本地注释指出「度量不同」（`原综合统计模块行 3959-3961`），未做数值对比。
7. **`vip_input_dir` 分支的 7 项硬断言**：本轮只读代码 + 用「缺 VIP」路径验证了失败行为（P11/P12），
   **未构造一个完整满足断言的监督模型目录**去做正路径验证（那需要真实模型产物）。

## 6. 能力缺口（工程事实，只登记）

1. 无 BY（Benjamini–Yekutieli）、无两阶段 FDR、无 FWER 类校正（S1/S5/S6 都提供，本入口 `fdr_method` 只有两个值）。
2. 无 q-value / π₀（P2 的方法不存在）。
3. 单次运行只做一个比较；`comparison_groups` 改变会改变 BH 家族，**padj 跨比较不可比**。
4. `vip_selected` 来源可能已被上游阈值截断（`vip_input_dir` 分支正是为避开这点）。
5. `output_dir` 未强制「必须是已分配运行目录」（与同模块其他入口不一致）。
6. `log2fc` 列只在 `log2_mean_ratio` 时生成 → 与 `statistics_visualization_volcano` 的衔接要求。
7. 常数特征的 p 值在两检验下不一致（Welch→NaN/untestable，MWU→1.0/not_significant）。
8. `validate_fc_contract` 直接调用缺省 `group_count=0` 的缝隙（§0.1-2）。
