# `statistics_longitudinal_two_factor_anova` — 查证附录（evidence）

- 用途：`SKILL.md` 的完整来源题录、代码/文档定位、逐条未核实原因。**B 不读本文件**
  （`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`），B 必须知道的要点都已在 `SKILL.md` 正文。
- 建设日期：2026-12-18（北京时间）。
- 口径：`outputspace/20261218_111029_634698/建设口径卡.md`；调查报告：`reports/17_statistics_longitudinal_two_factor_anova.md`（460 行，已复核）；
  复核结论：`复核记录.md`「17 · statistics_longitudinal_two_factor_anova」一节（结论：通过）。
- 取证件目录：`outputspace/20261218_111029_634698/scripts/statistics_longitudinal_two_factor_anova/`（68 件：15 页 statsmodels 官方文档
  HTML+文本（含 8 件 404 留证）、4 份正文抽取 diff 文件、15+ 个 Crossref JSON、5 个 NCBI E-API XML、2 个函数级只读探针）。
- 本轮新增探针（只读内存、不写盘、不调模型、不执行真实分析程序）：
  `outputspace/20261218_111029_634698/scripts/probe17/probe_two_factor_anova_build.py`（运行环境 statsmodels **0.15.0**、pandas 3.1.2、numpy 2.4.6）。
- 本轮只写 `skills/official-tools/statistics_longitudinal_two_factor_anova/{SKILL.md,evidence.md}`；未改任何正式代码、配置、
  工具目录定义、现有测试、台账；未改工具描述/schema（`tests/test_b_mcp_exposure.py` 的 29 个名字与 19 个 schema 哈希不变）；未提交 Git。
- **共享主责**：本入口是 `longitudinal/_design.py` 门禁、`C(Q('…'))` term 命名、结果表契约、长表输入身份的主责；
  `statistics_longitudinal_mixed_effects` 共用同一 `_design.py` ⇒ 该入口手册引用本文 §0/§4 的事实须**逐字一致**；
  `MixedLM` 官方页由 `statistics_longitudinal_mixed_effects` 主责，本文**未取**任何 `MixedLM` 页。

## 0. 本轮重新核实的代码事实（独立核对，未直接引用报告）

| 断言 | 本轮核对方式 | 结果 |
|---|---|---|
| **分支开关是 `subject`**：`None` → `smf.ols` + `sm.stats.anova_lm(model, typ=2)`；非 `None` → `AnovaRM(within=[A,B])` | 实读 `two_factor_anova.py:12-18`（docstring）与 `:45-72`（分支） | **一致** |
| `typ=2` **硬编码**在 `two_factor_anova.py:83`，schema 无 `typ` | 实读 `:83`；读 `scripts/tool_snapshot.json` 本入口 10 个参数名，无 `typ` | **一致** |
| `AnovaRM` 分支 4 类平衡门禁 + `covariates` 报错 | 实读 `:46-59`（`AnovaRM 不支持 covariates`、`n_subjects<2`、`duplicated(cell_keys)`、`len(observed_cells)!=expected_cells`、`subject_cells.eq(expected_cells)`） | **一致**（报告称「4 道」，此外 `covariates` 一条，合计 5 个前置检查） |
| OLS 分支秩门禁先于 `anova_lm` | 实读 `:79-82`；探针确认报错文案 | **一致** |
| 两分支结果表列结构不一致 | 实读 `:84-86`（OLS）与 `:69-73`（AnovaRM）；探针实测两套列名 | **一致** |
| OLS 分支 `df_den = float(model.df_resid)`，**每个项同一值** | 实读 `:86`；探针：`ind/plain` 四项 + Residual 全为 18 | **一致** |
| OLS 分支 `effect` 带 `Q('…')` 包装 | 探针：`C(Q('visit'))`、`C(Q('visit')):C(Q('cond'))`、`Q('age')`、`Residual` | **一致** |
| **OLS 分支 `n_subjects` 是行数** | 实读 `_design.py:71-72`（`subject_count = int(len(frame))`）；探针：24 行 / 2×3 设计 → `n_subjects=24` | **一致** |
| `prepare_design` 校验顺序与逐字文案 | 实读 `_design.py:21-72`（类型→角色列互异→缺列→空表→取子集→缺失值→outcome 数值化→isfinite→协变量→因素→subject） | **一致** |
| 非角色列被静默丢弃 | 实读 `_design.py:34`（`data.loc[:, columns].copy()`）；探针 `ind/extra-columns-dropped` 与 `note` 列均出表无报错 | **一致** |
| 数字标签因素当类别 | 实读 `_design.py:56-60`（`astype(str)` → `category`）；探针 `ind/numeric-labels` → `C(Q('visit_code'))`，`df_num` 仍为 `[1,2,2,18]` | **一致** |
| `fixed_formula` = `Q(outcome) ~ C(Q(A)) * C(Q(B))` + `+ Q(cov)` | 实读 `_design.py:86-93`；探针 `ind/cov` 的 `formula` 串逐字一致 | **一致** |
| 执行器 `data` 只能来自长表 CSV；自动落盘 `anova.csv` | 实读 `module_handoff.py:288-292`（`if name in {"data","candidates"}` → `data 输入必须明确绑定长表 CSV`）与 `:26` | **一致** |
| catalog 条目（`backend`/`limitations` 2 条/`required_parameters` 6 项/`primary_input`/`primary_output`） | 实读 `src/tool_catalog.json` 本入口条目（本轮重新 dump） | **一致** |
| `requires_external_runtime=false`、唯一实现 `run_two_factor_anova` | 读 catalog 与本轮 `run_two_factor_anova` 直接调用（纯内存合成表） | **一致** |
| 本机版本 statsmodels **0.15.0**、pandas **3.1.2**、numpy **2.4.6**、Python **3.11.18** | 本轮 `python -c` 直接打印 | **一致** |

## 1. 归属划分（写手册时的身份基准）

| 层 | 归属 |
|---|---|
| `anova_lm` 的 F/p/`sum_sq`/`df` 计算、Type-I/II/III 定义；`AnovaRM` 的嵌套比较与 `AnovaResults` 表；patsy 公式求值 | **上游官方 statsmodels 0.15.0**（`[官方]`）；本入口不重写任何算法 |
| 设计校验与门禁、`typ=2` 的选择、`fixed_formula` 的 `*`/`+` 编排、结果表改名与 `df_den` 新增、审计 meta、落盘与覆盖保护 | **MOA 自有编排**（`[本地]`），不是 statsmodels 功能 |
| 外部程序/上游质谱软件 | **无**——`requires_external_runtime=false`，不调用 msconvert / XCMS / MZmine / OpenMS / R |

## 2. `[官方]` 来源（statsmodels 站点，访问 2026-12-18；下载件在取证件目录）

| # | 条目 | URL / 本地文件 | 定位到的段落（逐字要点） |
|---|---|---|---|
| O1 | `statsmodels.stats.anova.anova_lm`（**0.15.0**） | `statsmodels_anova_lm_0.15.0.{html,txt}`；<https://www.statsmodels.org/v0.15.0/generated/statsmodels.stats.anova.anova_lm.html> | 签名 `anova_lm(*args, **kwargs)`；`typ{1, 2, 3, "I", "II", "III"}, optional` / `The type of Anova test to perform. Default is I, more see notes.`（**上游默认 Type-I**）；`scale` 默认 `None`；`test` 默认 `"F"`；`robust{None,"hc0","hc1","hc2","hc3"}` 默认 `None`；Returns 单模型 DataFrame 列 `sum_sq`/`df`/`F`/`PR(>F)`（**无 `df_den`**）；Notes `Type II: Each term is tested after all other terms except higher-order terms that contain it. Thus, main effects are not adjusted for interactions involving them. Type II tests respect the principle of marginality and are generally most appropriate when interactions are absent or are not of primary interest.`；**References 段为空** |
| O2 | `statsmodels.stats.anova.AnovaRM`（**0.15.0**） | `statsmodels_AnovaRM_0.15.0.{html,txt}`；<https://www.statsmodels.org/v0.15.0/generated/statsmodels.stats.anova.AnovaRM.html> | 签名 `AnovaRM(data, depvar, subject, within=None, between=None, aggregate_func=None)`；**核心限制原文** `Currently, only fully balanced within-subject designs are supported. Calculation of between-subject effects and corrections for violation of sphericity are not yet implemented.`；`between` = `The between-subject factors, this is not yet implemented`；`aggregate_func` = `None (the default) will not perform any aggregation; 'mean' is a shortcut to numpy.mean. An exception will be raised if aggregation is required, but no aggregation function was specified.`；Raises `ValueError If the data need to be aggregated, but aggregate_func was not specified.`；References 只有 Rutherford（*Anova and ANCOVA: a GLM approach*, Wiley） |
| O3 | `statsmodels.stats.anova.AnovaRM.fit`（**0.15.0**） | `statsmodels_AnovaRM_fit_0.15.0.{html,txt}`；`…/AnovaRM.fit.html` | 签名 `AnovaRM.fit()`（**无参数**）→ 无自由度/球形性/校正选项 |
| O4 | `statsmodels.formula.api.ols`（**0.15.0**） | `statsmodels_ols_0.15.0.{html,txt}`；`…/formula.api.ols.html` | `ols(formula, data, subset=None, drop_cols=None, *args, **kwargs)`；`Notes`：`data must define __getitem__ with the keys in the formula terms`（`pandas.DataFrame` 满足）；本地 `.fit()` 不传参数 |
| O5 | `anova_lm` **0.16.0（devel）** | `statsmodels_anova_lm_devel.{html,txt}`；<https://www.statsmodels.org/devel/generated/statsmodels.stats.anova.anova_lm.html> | **未来版本才有的改动**（本机 0.15.0 不生效）：`typ` 段未改（仍 `Default is I`）；**新增 Raises** `ValueError If a single model with a rank-deficient design matrix is passed, for any type of Anova table. Remove redundant columns, empty cells and unused factor levels before fitting the model.`；**新增 Notes** `The tables of a single model assume that the design matrix has full column rank. This fails if a term duplicates or is a linear combination of other terms, if a factor level or a cell of an interaction has no observations, or if there are more columns than observations. …` |
| O6 | `AnovaRM` **0.16.0（devel）** | `statsmodels_AnovaRM_devel.{html,txt}` | `between` 改成 `… raises NotImplementedError if it is not None`；`aggregate_func` 字符串含义改变；**核心限制未改**（仍只支持完全平衡） |
| O7 | `anova_lm` / `AnovaRM` **0.14.4** | `statsmodels_anova_lm_0.14.4.*`、`statsmodels_AnovaRM_0.14.4.*`、`anova_lm_0144_body.txt`、`anovaRM_0144_body.txt` | 0.14.4 的 `typ` 段**未写默认值**；0.15.0 才补上 `Default is I`（PR #9309），Type-I/II/III 的 Notes 也是 0.15.0 才进 docstring |
| O8 | 0.15.0 发布说明 | `statsmodels_whatsnew_0.15.{html,txt}`、`statsmodels_release_index_0.15.0.*` | `anova_lm silently returned NaN p-values when models were passed in reverse order. PR #9852`（**仅多模型调用**，本入口单模型不受影响）；`Clarify the anova_lm Type I/II/III sums-of-squares documentation. PR #9309`；**未见**改 `AnovaRM` 算法或签名 |
| O9 | 0.15.0 模块/导航页 | `statsmodels_index.html`、`statsmodels_stats_api_0.15.0.*`、`statsmodels_release_index_0.15.0.*` | 侧边栏 ANOVA 只有 `anova_lm` 与 `AnovaRM` 两页 ⇒ 官方入口就这两个；`stats.html` 正文检索 `anova_lm`/`AnovaRM` 无命中（页面链接表未渲染），已如实登记 |
| O10 | **本地 statsmodels 0.15.0 源码**（只读核对） | `…/.conda/envs/moa/lib/python3.11/site-packages/statsmodels/stats/anova.py` | `anova2_lm_single`：对每个 term 取正交补 `L12` 用 `model.f_test` 得 F/p，`sum_sq` 反推，`df` = `L1` 行数 − `L2` 行数，残差行填 `model.ssr, model.df_resid`（⇒ 本地 `df_den=df_resid` 即残差自由度）；`AnovaRM.fit`：内部 patsy 公式为 `C(within_i, Sum)` × `C(subject, Sum)`，丢弃最高阶项作误差层，`model.rank < x.shape[1]` → `ValueError("Independent variables are collinear.")` ⇒ **与本地审计串 `formula` 不是同一对象** |

**取证过程事实（避免误读）**：`stable` 与 `v0.15.0` 返回同一 0.15.0 页面（`statsmodels_anova_lm_stable.html` 与 0.15.0 同字节）；
`v0.15.0/release/version0.15.html`、`v0.15.0/generated/statsmodels.stats.anova.html`（模块列举页）、`user_guide/anova.html`、
`user_guide/formula/introduction.html`、`AnovaResults.html` **均 404**（留证件见 §7）。

## 3. `[论文]` 来源（Crossref / NCBI E-API 核对，2026-12-18；仅题录）

| # | 题名 | 作者 | 年 | 期刊/卷/页 | DOI / 出处 | 备注 |
|---|---|---|---|---|---|---|
| P1 | *A Method for Judging all Contrasts in the Analysis of Variance* | Scheffé, Henry | 1953-06 | Biometrika 40(1/2): **87**（Crossref 起始页） | **10.2307/2333100** | 题录已核；**末页未核**（Crossref 只给首页，JSTOR/OUP 付费墙） |
| P2 | *Corrections: A Method for Judging All Contrasts in the Analysis of Variance* | Scheffé, Henry | 1969-03 | Biometrika 56(1): **229** | **10.2307/2334713** | P1 的更正；题录已核 |
| P3 | *Conditions under Which Mean Square Ratios in Repeated Measurements Designs Have Exact F-Distributions* | Huynh, Huynh; Feldt, Leonard S. | 1970-12 | JASA 65(332): **1582-1589** | **10.1080/01621459.1970.10481187** | 球形性/ε 校正的对标；PubMed `Huynh H[au] AND Feldt LS[au] AND 1970[dp]` Count=0（JASA 不被 PubMed 收录，**不是文献不存在**） |
| P4 | *An Extension of Box's Results on the Use of the F Distribution in Multivariate Analysis* | Geisser, Seymour; Greenhouse, Samuel W. | 1958-09 | Ann. Math. Statist. 29(3): **885-891** | **10.1214/aoms/1177706545** | GG 下界校正原始出处；题录已核 |
| P5 | *Statistical principles in experimental design.* | Winer, B. J. | 1962 | McGraw-Hill（`type=book`） | **10.1037/11774-000** | 题录已核（Crossref 仅 1962 首版）；PubMed 无记录（非期刊论文）；**后重版题录未核** |
| P6 | *Tests of hypotheses in fixed effects linear models* | Goodnight, J. H. | 1980-01 | Comm. Statist. — Theory and Methods 9(2): **167-180** | **10.1080/03610928008827869** | Type-I/II/III SS 的经典讨论；**本地不使用 Type-III**，仅作 §2/O5 的背景 |
| P7 | *Random-Effects Models for Longitudinal Data* | Laird, Nan M.; Ware, James H. | 1982-12 | Biometrics 38(4): **963** | **10.2307/2529876**；PubMed **7168798**（`MedlinePgn 963-74`） | Crossref+PubMed 双源已核；与 `mixed_effects` 的边界出处，本入口**不实现** |
| P8 | *Small Sample Inference for Fixed Effects from Restricted Maximum Likelihood* | Kenward, Michael G.; Roger, James H. | 1997-09 | Biometrics 53(3): **983** | **10.2307/2533558**；PubMed **9333350**（`MedlinePgn 983-97`） | Crossref+PubMed 双源已核；KR 自由度**两入口都未实现** |
| P9 | *Anova and ANCOVA: a GLM approach* | Rutherford, Andrew | 2011 | John Wiley & Sons | **DOI 未查** | 题录来自 O2 官方自引（权威二手），本轮未做该书的 Crossref 检索 |

**8 篇论文（P1–P8）全文均未下载** ⇒ `SKILL.md` 未引用任何正文数值或公式表述。
**未核实的经典文献（不得当作已核实）**：Scheffé 1959 专著《The Analysis of Variance》本身题录（Crossref 检索只返回 5 条书评，专著本身未检出 DOI）；
Fisher 1925《Statistical Methods for Research Workers》首版题录（Crossref 只返回 1990 再版章节 `10.1093/oso/9780198522294.002.0003` 与 4 条书评）；
Winer 1962 后重版（Winer–Brown–Michels）题录（只返回 1992 年 JMR 书评 `10.2307/3172747`）。

## 4. `[本地]` 逐条定位 + 本轮探针记录

### 4.1 定位表

| 事实 | 定位 |
|---|---|
| 注册、description、MCP 包装签名（10 参数）、即时导入 `run_two_factor_anova` | `src/mcp_server/registrations/statistics.py:450-481` |
| `_emit`（`outputs_csv is None → {"table": frame}`；缺 `output_dir` 报错；`write_frame` 拒绝覆盖） | `statistics.py:51-57` |
| 分支开关、门禁 1–5、`AnovaRM(within=[A,B]).fit()` | `src/tools/statistics/longitudinal/two_factor_anova.py:45-74` |
| `smf.ols(formula, data=frame).fit()`（无参数） | `two_factor_anova.py:78` |
| 秩门禁 `exog.shape[1] != model.rank` | `two_factor_anova.py:79-82` |
| `sm.stats.anova_lm(model, typ=2)` **硬编码** | `two_factor_anova.py:83` |
| OLS 结果表改名 + `effect` 插入 + `df_den = float(model.df_resid)` | `two_factor_anova.py:84-87` |
| AnovaRM 结果表改名（`F Value`→`statistic`、`Num DF`→`df_num`、`Den DF`→`df_den`、`Pr > F`→`pvalue`、`index`→`effect`） | `two_factor_anova.py:69-73` |
| AnovaRM 审计串 `formula`（**非实际拟合公式**） | `two_factor_anova.py:75` |
| `feature_namespace/contrast_id` 非空校验 | `two_factor_anova.py:34-35` |
| `prepare_design` 全部校验与文字（类型→角色列互异→缺列→空表→取子集→缺失→outcome→协变量→因素→subject） | `src/tools/statistics/longitudinal/_design.py:11-72` |
| `n_subjects = len(frame)`（`subject=None`） | `_design.py:71-72` |
| `quoted`（`Q('…')`）、`fixed_formula`（`*` 与 `+ Q(cov)`） | `_design.py:86-93` |
| 审计字段 `missing_policy`/`transform_applied` | `_design.py:74-81` |
| 执行器输出默认名 `{"outputs_csv": "anova.csv"}` | `src/module_handoff.py:26` |
| 执行器 `data` 绑定长表 CSV（`COLLECTION_INPUTS`） | `module_handoff.py:9, 288-292` |
| 行内上限 `INLINE_TABLE_LIMIT=1000` | `src/mcp_server/registrations/_result.py` |
| catalog 条目（`backend`、2 条 `limitations`、6 项 `required_parameters`、`primary_input`/`primary_output`） | `src/tool_catalog.json` 本入口条目 |
| schema 哈希冻结（不得改 description/签名） | `tests/test_b_mcp_exposure.py:46` |

### 4.2 本轮探针实测（合成小表，只读内存；脚本 `scripts/probe17/probe_two_factor_anova_build.py`）

| 输入 | 结果（原文摘录） |
|---|---|
| 独立 2×3、24 行、无协变量 | 列 `effect,sum_sq,df_num,statistic,pvalue,df_den`；effects `C(Q('visit'))`,`C(Q('cond'))`,`C(Q('visit')):C(Q('cond'))`,`Residual`；`df_num=[1,2,2,18]`、**`df_den` 全 18**；`n_subjects=24` |
| 独立 2×3 + `covariates=('age',)` | 多一项 `Q('age')`，`df_num=[1,2,2,1,17]`、`df_den` 全 17；`formula="Q('y') ~ C(Q('visit')) * C(Q('cond')) + Q('age')"` |
| `subject='subject'`，6 受试者×2×2 | 列 **`effect,statistic,df_num,df_den,pvalue`**（无 `sum_sq`）；effects `visit`,`time`,`visit:time`；`df_num=[1,1,1]`、`df_den=[5,5,5]` |
| `subject` + `covariates=('subject',)` | `outcome、因素、subject 和 covariates 必须是不同列`（**先撞角色列互异**，`AnovaRM 不支持 covariates` 需用不同列名才看得到） |
| **group×time 混合设计**（`factor_a=group` 跨受试者固定、`factor_b=time` 组内、6 受试者） | `重复测量 ANOVA 要求每个 subject 都有完整且相同的因素组合`（**报"完整性/重复单元"类文案，不是"支持不了组间因子"**） |
| 删 1 行使某单元缺失 | `重复测量 ANOVA 要求每个 subject 都有完整且相同的因素组合` |
| 复制 1 行造成重复单元 | `重复测量 ANOVA 每个 subject×factor_a×factor_b 组合必须恰有一条记录` |
| 数字标签因素（`visit_code`∈{1,2}、`cond_code`∈{0,1,2}） | 正常出表；effects 为 `C(Q('visit_code'))` 等；`df_num=[1,2,2,18]` ⇒ **数字标签按类别** |
| **2×2 缺一格（4 行/单元删到 3 个单元）** | **`两因素 ANOVA 设计矩阵秩不足；因素或协变量存在完全共线`** + stderr `SingularMatrixWarning` |
| **2×2 且某行不可用（`age` 与因子完全共线）** | 同上秩门禁报错 |
| 协变量两列精确复现因素对比（`d1`/`d2` 指示 `a2`/`a3`） | 秩门禁报错（`rank` 不足） |
| outcome 含 1 个 NaN | `纵向模型不自动删除或填补缺失记录: {'y': 1}` |
| outcome 含 `inf` | `outcome 含 NaN 或无穷值` |
| 某因素只剩 1 个水平 | `因素 'visit' 至少需要两个水平` |
| `feature_namespace="  "` | `feature_namespace 和 contrast_id 必须显式提供` |
| 仅 1 个 subject | `重复测量 ANOVA 至少需要两个 subject` |
| `subject` 与 `factor_a` 同名列 | `outcome、因素、subject 和 covariates 必须是不同列` |
| 额外 `note`/`junk` 列 | 正常出表，**非角色列被静默丢弃** |

### 4.3 探针发现的两处与调查报告不一致（本轮以代码为准）

1. **`ind/empty-cell` 只在「删到某因素只剩 1 个水平」时才由 `_design.py:62-63` 拦下，报的是水平数文案，不是秩门禁。**
   报告 §1.4 第 10 例写「独立模式、删掉一个 `factor_a×factor_b` 组合 → 同样报秩不足」，该结论**在「两个水平都仍存在、只缺一个交叉单元」的形态下成立**
   （本轮 2×2 缺一格、2×3 缺一格均实测为秩门禁文案）；但若删行同时把某因素削成 1 个水平，则先由 `因素 '…' 至少需要两个水平` 拦下。
   `SKILL.md` §3.7 写成「空单元（某 `A×B` 组合无观测）」并注明两分支实测，不再泛指"删组合"。
2. **`n_subjects` 的取值范围未写在报告的报错速查表**：报告 §4.4/§3.3 已写「`subject=None` 时 `n_subjects = len(frame)`」，
   但 §1.4 未给"独立分支 `n_subjects` = 行数"的实测对照行（本轮给出 24 行 → 24）；结论一致，仅补一条实测。

> 除上述两处外，本轮逐条核对的代码事实与调查报告、复核记录**完全一致**（§0 表）。

### 4.4 本轮发现但按授权边界未改的项（只登记，交主代理决策）

| # | 位置 | 问题 | 影响 |
|---|---|---|---|
| 1 | `two_factor_anova.py:75` | AnovaRM 分支的 `meta.formula` 用 `Q('y') ~ C(Q(A)) * C(Q(B)); subject=Q(s)` 审计串，与 `AnovaRM.fit` 内部实际公式（`C(i, Sum)`×`C(subject, Sum)`，O10）**不是同一对象** | 审计串若被下游当"实际拟合公式"解读会失真；`SKILL.md` §3.14 已提示 |
| 2 | `two_factor_anova.py:46-49` | 混合设计（group×time）与"缺单元"共用同一句 `重复测量 ANOVA 要求每个 subject 都有完整且相同的因素组合` | 报错语义不指向「本入口不支持组间因子」，B 易误判为数据问题 |
| 3 | `two_factor_anova.py:56-59` | 门禁 3/4/5 的序：`duplicated` → 空组合 → 每 subject 完整性；对称情形下"每 person 少一条"报完整性，与"某单元整体缺"不可区分 | 排错指引有限；`SKILL.md` §3.5 已列门禁顺序 |
| 4 | `_design.py:34` | 非角色列被静默取子集丢弃，无审计字段记录被丢弃的列名 | 上游若把分组/批次信息放在其它列，可能被无声丢弃 |
| 5 | `_design.py:71-72` | `subject=None` 时 `n_subjects = len(frame)`（行数） | `meta.n_subjects` 在独立设计里易被读成受试者数（`SKILL.md` §3.3 已写） |
| 6 | `two_factor_anova.py:79-82` | 秩门禁依赖 `model.model.rank`（0.15.0 API）；官方 0.16.0 起 `anova_lm` 自身也会抛秩不足 `ValueError`（O5） | 升级版本后本门禁是否仍生效未实测；两套文案不保证兼容 |
| 7 | `two_factor_anova.py:57-59` | `A×B` 组合数 `expected_cells` 由 `factor_levels` 长度算，而 `factor_levels` 取自 `cat.categories` | 若某组合只在**某一受试者**身上缺失，报"完整性"；若整类别缺失则报"必须包含所有组合"——两种文案对 B 的处置不同 |
| 8 | `tool_catalog.json` 本入口 `limitations` 仅 2 条 | 未覆盖：无 Type-III、无球形性校正、无多重校正、不暴露 `between`、协变量与重复测量互斥、两分支表列不一致、OLS 分支 `n_subjects`=行数、`Q('…')` term 命名 | 只登记；本轮**未改** `tool_catalog.json`（`SKILL.md` 已补齐这些要点） |
| 9 | `tests/test_b_longitudinal_methods.py:37-56` | 用重复测量数据但**省略 `subject`**（走 OLS 分支） | 属接口测试、**非科学示范**；`SKILL.md` §3.10 已提示，不得当例子 |

## 5. 逐条未核实项与原因

1. **patsy 公式语法官方参考页**（`~`/`*`/`+`/`C()`/`Q()`、`C(...)` 默认对比编码）：`www.statsmodels.org/v0.15.0/user_guide/formula/introduction.html`、
   `.../stable/user_guide/formula/introduction.html`、`.../user_guide/formula/index.html`、`.../docs/formula/introduction.html` **全部 404**
   （留证 `statsmodels_formula_intro_0.15.0.html`、`statsmodels_formula_ols_doc_0.15.0.html`）⇒ 本地 `C(Q('…'))` 的语法只能引 O4 的
   `formula : str` 说明 + patsy 行为，**不得**写成「官方语法页」。
2. **statsmodels 官方 ANOVA 用户指南正文**（若有 Type-II/III 选择建议）：`.../user_guide/anova.html` 404（留证 `statsmodels_anova_user_0.15.0.html`）；
   侧边栏只有 `anova_lm` 与 `AnovaRM` 两页（O9）⇒ **不能**说"官方指南推荐 Type-II"。
3. **`anova_lm` 在 0.15.0 对秩不足的官方行为**：0.15.0 页 Raises/Notes **未声明**秩不足判定；0.16.0 devel 页才加（O5）。
   本机 0.15.0 源码只发 `SingularMatrixWarning`（实测 stderr 出现）⇒ 本地秩门禁是 **MOA 自建前置门禁**；**不承诺两种报错都兼容**。
4. **8 篇方法论文全文与正文数值**：只核到 Crossref / PubMed 题录，未下载全文（付费墙 / 未取）。
5. **Scheffé 1953/1969 完整页码**：Crossref 只给起始页；**Scheffé 1959 专著、Fisher 1925、Winer 后重版题录未核实**；**Rutherford 2011 DOI 未查**。
6. **statsmodels ≥0.16.0 升级后的实际行为**：本机 0.15.0，未安装 0.16.0；0.16.0 仅据 devel 文档页；`model.model.rank` 在 0.16.0 的可用性未实测。
7. **`MixedLM` / `statsmodels.regression` 官方页**：本入口范围之外（由 `statistics_longitudinal_mixed_effects` 负责），本轮**有意未取**；
   §3.12 涉及混合模型的"官方"表述只用了 O2 与 P7/P8，未引任何 `MixedLM` 文档。
8. **statsmodels 是否对不平衡/多观测 `AnovaRM` 给过官方"推荐流程"**：官方只写"需先聚合 / 否则抛错"（O2）；
   本地"不支持时转 `run_mixed_effects`"是 **MOA 编排建议**，不是官方建议。
9. **真实运行目录端到端**：本轮全部为内存探针 + 静态读码；未执行真实分析程序、未运行仓内测试、未在真实 `outputspace/` 运行目录验证
   `module_handoff.py` 的 CSV 绑定与 `anova.csv` 落盘。
10. **搜索引擎交叉核对未做**：本轮未用 `web_search`（调查轮该工具报 `Authentication Fails … api key invalid`），全部改为 curl 直取
    官方站点 / Crossref / NCBI E-API ⇒ 未核对是否存在更新官方页或已知 issue。

## 6. 与调查报告 / 复核记录的差异（本轮以代码为准）

1. **§4.3 第 1 条**：报告 §1.4 第 10 例的「删掉一个 `factor_a×factor_b` 组合 → 秩不足」只在**缺交叉单元但两因素水平都仍在**的形态下成立；
   若删行把某因素削成 1 个水平，先由 `因素 '…' 至少需要两个水平`（`_design.py:62-63`）拦下（见 §4.3）。
2. **§4.3 第 2 条**：补一条实测对照（独立分支 24 行 → `n_subjects=24`）；结论与报告一致，非冲突。
3. **门禁计数**：报告/复核记录称 `AnovaRM` 分支「4 道平衡门禁」，实读 `two_factor_anova.py:46-59` 共 **5 个**前置检查
   （`covariates` 报错 + `n_subjects<2` + 重复单元 + 空组合 + 每 subject 完整性）；`SKILL.md` §3.5 按代码写 5 条并把 `covariates` 单列。
4. **`AnovaRM 不支持 covariates` 的可达性**：只有 `covariates` 列名与 `subject/factor_a/factor_b/outcome` **都不重名**时才会出现；
   若重名（如直接传 `covariates=('subject',)`），先由 `_design.py:23-27` 的「必须是不同列」拦下（本轮实测）。两处文案都会出现，`SKILL.md` 都列了。
5. **其余断言**（分支开关、`typ=2` 硬编码、两分支列结构、`df_den` 语义、`Q('…')` term 名、OLS 分支 `n_subjects`=行数、零降级、
   执行器长表 CSV 与 `anova.csv`、4 个未核实项、8 篇论文题录）逐条与本轮核对**一致**。
6. **既有技能未被引用为来源**：本入口无任何 `workflow_reference` 绑定（`已有技能对照.md` 已列在"无既有技能关联的入口"）；
   `skills/` 全树 grep `two_factor|two-factor|AnovaRM|anova_lm` 无命中 ⇒ 本轮未引用任何既有技能。

## 7. 取证件清单与 404 留证

- **404 留证（8 件，属"未取得"、不能当作"官方没有"）**：`statsmodels_anova_module_0.15.0.{html,txt}`（模块列举页）、
  `statsmodels_anova_index_0.15.0.html`（`generated/statsmodels.stats.anova.html`）、`statsmodels_anova_user_0.15.0.html`（`user_guide/anova.html`）、
  `statsmodels_formula_intro_0.15.0.html`（`user_guide/formula/introduction.html`）、`statsmodels_formula_ols_doc_0.15.0.html`（同路径二次探测）、
  `statsmodels_release_0.15.0.html`（`release/version0.15.html`）、`statsmodels_whatsnew_index.html`、
  `statsmodels_anova_contrasts_0.15.0.html`（`AnovaResults.html`）。
- **statsmodels 官方文档（HTML+文本）**：`statsmodels_anova_lm_0.15.0.*`、`statsmodels_AnovaRM_0.15.0.*`、`statsmodels_ols_0.15.0.*`、
  `statsmodels_AnovaRM_fit_0.15.0.*`、`statsmodels_index.html`、`statsmodels_anova_lm_stable.*`（同 0.15.0）、`statsmodels_anova_lm_0.14.4.*`、
  `statsmodels_AnovaRM_0.14.4.*`、`statsmodels_anova_lm_devel.*`、`statsmodels_AnovaRM_devel.*`、`statsmodels_whatsnew_0_15.*`、
  `statsmodels_stats_api_0.15.0.*`、`statsmodels_release_index_0.15.0.*`，以及正文抽取 `anova_lm_0144_body.txt`/`anova_lm_0150_body.txt`/
  `anovaRM_0144_body.txt`/`anovaRM_0150_body.txt`。
- **Crossref JSON**：`crossref_10.2307_2333100.json`、`crossref_10.2307_2334713.json`、`crossref_10.1080_01621459.1970.10481187.json`、
  `crossref_10.1214_aoms_1177706545.json`、`crossref_10.1037_11774-000.json`、`crossref_10.1080_03610928008827869.json`、
  `crossref_10.2307_2529876.json`、`crossref_10.2307_2533558.json`，检索记录 `crossref_search_fisher.json`、`crossref_search_scheffe.json`、
  `crossref_search_winer.json`、`crossref_search_huynhfeldt.json`、`crossref_search_geisser.json`、`crossref_search_goodnight.json`、
  `crossref_search_lairdware.json`、`crossref_search_kenwardroger.json`（`crossref_10.1080_01621459.1963.10500845.json` 是**误取，未用**：Ward 1963，属 12 号报告）。
- **NCBI E-API XML**：`pubmed_7168798_lairdware.xml`、`pubmed_9333350_kenwardroger.xml`、`pubmed_search_lairdware1982.xml`、
  `pubmed_search_kenwardroger1997.xml`、`pubmed_search_huynhfeldt1970.xml`（Count=0 留证）。
- **只读取证脚本**：`probe_two_factor_anova.py`（16 例）、`probe_two_factor_anova_extra.py`（10 例）、
  `../probe17/probe_two_factor_anova_build.py`（本轮，18 例）。

## 8. 索引与引用约束（供主代理核对）

- `SKILL.md` frontmatter：`name`/`kind: tool_documentation`/`description`/`tools: [statistics_longitudinal_two_factor_anova]` —— 与目录名一致。
- 本目录**不在** `skills/software-params/` 下 ⇒ 不触碰 `tests/test_b_decision_evidence.py::test_paper_cards_are_never_tool_manuals`。
- 未改动工具名/描述/schema ⇒ `tests/test_b_mcp_exposure.py` 的 29 个名字与 19 个 schema 哈希不受影响。
- 共享段（`_design.py` 门禁、`C(Q('…'))` term 命名、结果表契约、长表输入身份）本文为**主责**；
  `statistics_longitudinal_mixed_effects` 手册须与本文件 §0/§4 的对应表述逐字一致。
