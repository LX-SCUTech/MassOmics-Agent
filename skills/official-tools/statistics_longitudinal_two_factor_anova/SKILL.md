---
name: statistics_longitudinal_two_factor_anova
kind: tool_documentation
description: statistics_longitudinal_two_factor_anova 的 B 参数决策参考——MOA 自有两因素 ANOVA 编排（statsmodels OLS Type-II 或平衡组内 AnovaRM）的分支开关、硬编码 typ=2、平衡门禁与两套结果表契约；来源为 statsmodels 官方文档、方法论文题录与 MOA 本地实现契约。
tools:
  - statistics_longitudinal_two_factor_anova
---

# statistics_longitudinal_two_factor_anova — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 `statistics_longitudinal_two_factor_anova` → 包装 `src/mcp_server/registrations/statistics.py::statistics_longitudinal_two_factor_anova_tool`
  （`:450-481`）→ 唯一实现 `src/tools/statistics/longitudinal/two_factor_anova.py::run_two_factor_anova`（`:12-102`）。
  只有一个 `outcome`、一对因子、一个模型、一张表；**不做多重比较校正**（无 `padj`/`adj_pvalue` 列）。**[本地]**
- 后端：**上游官方 statsmodels 0.15.0**（本机同版本）+ pandas 3.1.2 / numpy 2.4.6。校验、门禁、公式编排、结果表整理、审计全是
  **MOA 自有编排**；`requires_external_runtime=false`，不调用任何外部程序。**[官方]+[本地]**
- **分支开关是 `subject`（不是"是否重复测量"这个属性）**：`subject=None` → `smf.ols` + `sm.stats.anova_lm(model, typ=2)`；
  `subject` 非 `None` → `statsmodels.stats.anova.AnovaRM(within=[factor_a, factor_b])`。互斥、无中间路径。**[本地]**
- **共享主责**：本手册是 `longitudinal/_design.py` 门禁、`C(Q('…'))` term 命名、结果表契约、长表输入身份的**主责**；
  `statistics_longitudinal_mixed_effects` 与本入口**共用 `_design.py`**（门禁文案、公式命名、缺失策略**须逐字一致**），
  `MixedLM` 官方页由该手册负责，本文只在 §3 第 12 条给转用要点。

## 2. 参数

MCP 共 **10 个参数**，**6 个必填**（`data`/`outcome`/`factor_a`/`factor_b`/`feature_namespace`/`contrast_id`）。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `data` | 必填 | — | 长表：**一行一条观测**。执行器路径下**只能来自长表 CSV**（`module_handoff.py:288-292` 读成 `{"columns","rows"}`）**[本地]**；不经 CSV 的直传只在 MCP 直调 |
| `outcome` | 必填 | — | 因变量，**必须是数值列**（`pd.to_numeric` + `isfinite`）；**不变换**（`transform_applied="none"`）**[本地]** |
| `factor_a` / `factor_b` | 必填 | `within` 列表项 | 一律 `astype(str)` → `category` → `C(...)`：**数字标签（0/1、1/2）也按类别处理**，不当连续变量；水平 <2 → 报错 **[本地]** |
| `feature_namespace` / `contrast_id` | 必填 | — | **纯审计/血缘字段，不进模型**；空白即 `ValueError` **[本地]** |
| `subject` | `None` | `AnovaRM(subject=)` 必填 | **分支开关**，不是随机效应：`None` → 行=独立观测；非 `None` → 两因素都被锁为**组内**因子。本入口**不建随机截距** **[本地]** |
| `covariates` | `None` | `AnovaRM` **无此参数** | **只在 OLS 分支进模型**，以 `+ Q('cov')` **加性**入模（无交互、无中心化）；**AnovaRM 分支直接报错** **[本地]** |
| `output_dir` | `None` | — | 给 `outputs_csv` 时必填，且须是**已存在**的运行目录 **[本地]** |
| `outputs_csv` | `None` | — | 给定则写 CSV 并回传 `sha256`，**拒绝覆盖**；执行器路径下**自动落盘 `anova.csv`**（`module_handoff.py:26`）**[本地]** |

**不开放的参数**：`typ`（硬编码 2）、`test`/`scale`/`robust`（未传）、`between`（不暴露）、`aggregate_func`（不暴露，见 §3.9）、
无 `impute`/`dropna`/`cc`。

## 3. 关键约束与易错点

1. **`typ=2` 是本地硬编码、不可选，且与上游默认不同**：`sm.stats.anova_lm(model, typ=2)`（`two_factor_anova.py:83`），
   `typ` 不进 schema。**[官方]** `anova_lm` 页面原文 `typ{1, 2, 3, "I", "II", "III"}, optional` / `The type of Anova test to
   perform. Default is I, more see notes.`（0.15.0）⇒ **上游默认 Type-I，本地改成 Type-II**；**本入口没有 Type-III**。
   **[官方]** Type-II 定义原文：`Type II: Each term is tested after all other terms except higher-order terms that contain it.
   Thus, main effects are not adjusted for interactions involving them. … generally most appropriate when interactions are absent or
   are not of primary interest.` ⇒ 模型里**始终含 `C(A)*C(B)` 交互**（`fixed_formula` 硬编码 `*`），交互显著时主效应不是"控制交互后的主效应"。**[本地]**
2. **两分支结果表列结构不一致（下游极易读错）**：OLS 分支列 `effect, sum_sq, df_num, statistic, pvalue, df_den`；
   AnovaRM 分支列 `effect, statistic, df_num, df_den, pvalue`（**无 `sum_sq`、列序不同**）⇒ 必须按 `effect` 对齐，不能按列位置。
   - `df_den` **语义不同**：OLS 是**残差自由度** `df_resid`（**每个项填同一个值**，含 `Residual` 行）；AnovaRM 是**受试者×因素层**分母自由度
     （主效应 `n−1`、交互 `(n−1)(k−1)`）。上游单模型表**没有 `df_den` 列**，是 MOA 新增。**[官方]+[本地]**
   - OLS 分支 `effect` 名**带 `Q('…')` 包装**：`C(Q('visit'))`、`C(Q('visit')):C(Q('cond'))`、`Q('age')`、`Residual`
     （由 `Q('…')` 字面列名产生，**不等于列名**）；AnovaRM 分支是 `visit`、`visit:cond`。匹配串时勿假设两者同形。**[本地]**
   - OLS 分支 `Residual` 行的 `statistic`/`pvalue` 为 NaN。**[本地]**
3. **OLS 分支不设置受试者数**（`subject=None` 时 `_design.py` 将 `n_subjects` 记为 `None`），`n_observations` 记录实际行数。独立设计里不能把观测行数读成受试者个数。**[本地]**
4. **`AnovaRM` 官方自报限制（本入口继承）**：**[官方]** 原文 `Currently, only fully balanced within-subject designs are supported.
   Calculation of between-subject effects and corrections for violation of sphericity are not yet implemented.`
   ⇒ ① 只支持**完全平衡组内**设计；② **`between` 未实现**（0.16.0 devel 页改成 `raises NotImplementedError if it is not None`）；
   ③ **球形性校正（Huynh–Feldt / Geisser–Greenhouse）未实现**，本地也未补 → 本入口重复测量 p 值**不做球形性校正**，也没有 ε 或校正 p 可选。
   **本地不暴露 `between`** ⇒ 「组别（组间）× 时间（组内）」这类**混合设计本入口根本走不了**（`subject` 模式下跨受试者因子必撞门禁 3，
   且报出来的是第 8 条那种"完整性/重复单元"文案）→ **必须转 `statistics_longitudinal_mixed_effects`**。
5. **AnovaRM 分支平衡门禁、组内因素门禁与 `covariates` 门禁（全部 MOA 自有，逐字文案见下）**：`covariates` 非空 → 报错；`n_subjects < 2` → 报错；两个因素若在每位 subject 内都不变化 → 报错；
   `frame.duplicated([subject, factor_a, factor_b]).any()` → 报错；`observed_cells != n_A × n_B` → 报错；
   `groupby(subject).size().eq(expected_cells).all()` 不成立 → 报错。**本地不聚合**（官方 `AnovaRM` 靠 `aggregate_func` 聚合）。
   门禁顺序：`covariates` → `n_subjects` → 组内因素变化 → 重复单元 → 空组合 → 每 subject 完整性。
6. **缺失与不平衡零自动降级**：不填补、不删行、不聚合、不换后端、不换检验；两套报错语义。逐字文案：
   - 设计层（与 `_design.py` 共用）：`纵向模型不自动删除或填补缺失记录: {…}`、`outcome='…' 必须是数值列`、`outcome 含 NaN 或无穷值`、
     `协变量 '…' 必须是数值列`、`因素 '…' 含空标签`、`因素 '…' 至少需要两个水平`、`subject 列 '…' 含空标识`、
     `outcome、因素、subject 和 covariates 必须是不同列`、`设计数据缺少列: […]`、`设计数据为空`、`data 必须是 pandas.DataFrame，每行代表一个样本/时间点`（`TypeError`）
   - 本入口自有：`feature_namespace 和 contrast_id 必须显式提供`、`AnovaRM 不支持 covariates；有协变量时请使用 run_mixed_effects`、
     `重复测量 ANOVA 至少需要两个 subject`、`重复测量 ANOVA 每个 subject×factor_a×factor_b 组合必须恰有一条记录`、`重复测量 ANOVA 必须包含所有 factor_a×factor_b 组合`、
     `重复测量 ANOVA 要求每个 subject 都有完整且相同的因素组合`、`两因素 ANOVA 设计矩阵秩不足；因素或协变量存在完全共线`
7. **OLS 分支的秩门禁（MOA 自建，先于 `anova_lm`）**：`model.model.exog.shape[1] != model.model.rank` → `ValueError`（文案见上一条第 2 类末条）。
   实测**空单元**（某 `A×B` 组合无观测：2×2 与 2×3 缺一格）、**嵌套设计**、**协变量与因子完全共线**都落到这句；
   但**不平衡（不平衡但无空单元）不报错**（Type-II 本就为此设计）。**[未核实] `anova_lm` 在 0.15.0 对秩不足的官方行为**：
   本机 0.15.0 源码只发 `SingularMatrixWarning`；官方**直到 0.16.0（devel 页）**才在 `anova_lm` 加
   `ValueError If a single model with a rank-deficient design matrix is passed, … Remove redundant columns, empty cells and unused
   factor levels before fitting the model.` 与对应 Notes。**手册只写本地这句文案，不承诺两种报错都兼容**（本地门禁先跑，官方文案不保证出现）。
   另外 `model.model.rank` 是 0.15.0 的 API 属性，升级到 0.16.0 后该门禁的可用性**未核实**。⚠ 若删行使某因素只剩 <2 水平，
   先由 `因素 '…' 至少需要两个水平` 拦下（不是秩门禁）。
8. **两处易踩的文案语义**：混合设计（group×time）与"缺一个单元"共用 `重复测量 ANOVA 要求每个 subject 都有完整且相同的因素组合`
   现在会明确提示某因素在每位 subject 内都不变化，说明本入口只支持两个组内因素；`AnovaRM 不支持 covariates` 只在 `covariates` 列名与角色列不重名时才出现。
9. **`aggregate_func` 的报错文案不同**：官方 `AnovaRM` 同 cell 多观测且未给 `aggregate_func` → 抛 `ValueError`（原文见下）；
   本地**到不了那一步**（门禁 3 先抛），报的是本地文案。**行为一致（都拒绝），文案不同**。**[官方]+[本地]**
10. **易错点：`subject=None` 跑重复测量数据**：本地按"行=独立观测"拟合，`df_den` 按总行数算 → 伪重复的 Type-II 结果，
   **不报错、不警告**。⇒ 真有受试者结构就必须显式给 `subject`。仓内 `tests/test_b_longitudinal_methods.py:37-56` 是**接口测试、非科学示范**。
11. **`subject` 与 `covariates` 互斥**；`subject` 模式下想控协变量本入口做不到（转 `mixed_effects`）。**一张调用只拟合一个 `outcome`**，
    无特征维度/无批处理 ⇒ "每个代谢物一个 ANOVA" 需外层循环 + 自行做多重校正。**[本地]**
12. **何时转 `statistics_longitudinal_mixed_effects`（本入口最容易选错入口的一条）**：① 自变量是组间因子（group）× 组内因子（time）；
    ② 不平衡 / 缺时间点 / 每人观测数不同；③ 需要在受试者内设计中放协变量；④ 需要随机截距以外的随机效应结构（该入口也**只有随机截距**）。
    该入口至少 3 subject，且至少一位 subject 有两条观测，只有一条观测的 subject 会保留；只报固定效应估计（**无 ANOVA 表**）。两个入口**都没有**球形性校正与 Kenward–Roger 自由度。**[本地]+[论文]**
13. **行内上限**：`outputs_csv` 缺省时返回 JSON 表，受 `_result.INLINE_TABLE_LIMIT=1000` 限制；本入口结果表 = 模型项数（通常 4–10 行），**不会触发**。
    多出的非角色列（如 `note`、`batch`）被 `data.loc[:, 角色列]` **静默丢弃**，不报错、不留痕。**[本地]**
14. **`meta` 审计字段**：`n_observations`、`n_subjects`（见第 3 条）、`factor_levels`、`covariates`、`missing_policy="reject; no row
    dropping or imputation"`、`transform_applied="none; input values are used as supplied"`、`method="two_factor_anova"`、
    `backend_identity`、`formula`、`design`、`subject_column`、`feature_namespace`、`contrast_id`。
    **AnovaRM 分支的 `formula` 留空**，因为调用通过 `depvar`、`subject`、`within` 参数直接指定设计，不伪造一个 Patsy 公式；OLS 分支才记录实际公式。**[本地]+[官方]**

## 4. 未核实

- **[未核实] patsy 公式语法官方参考页（`~`/`*`/`+`/`C()`/`Q()`、`C(...)` 默认对比编码）**：`statsmodels` 站点
  `user_guide/formula/introduction.html`（0.15.0 与 stable）、`user_guide/formula/index.html`、`docs/formula/introduction.html`
  **4 个路径全部 404**（留证在取证件目录的 `statsmodels_formula_intro_0.15.0.html`）。⇒ 本地 `C(Q('…'))` 的语法只能引
  `statsmodels.formula.api.ols` 页的 `formula : str` 说明 + patsy 行为，**不得**声称已引「官方语法页」。
- **[未核实] statsmodels 官方 ANOVA 用户指南正文**（若有 Type-II/III 选择建议）：`user_guide/anova.html` 404；侧边栏只有 `anova_lm` 与
  `AnovaRM` 两页。⇒ **不能说"官方指南推荐 Type-II"**；本入口的 `typ=2` 是**本地选择**。
- **[未核实] 官方是否在 `anova_lm` 页引用任何方法论文**：0.15.0 `anova_lm` 页 References 段为空；`AnovaRM` 页 References 只有
  Rutherford 2011。⇒ 本文不替 statsmodels 编造"官方推荐文献"。
- **[未核实] 8 篇方法论文全文与正文数值**：Scheffé 1953/1969、Huynh–Feldt 1970、Geisser–Greenhouse 1958、Winer 1962、Goodnight 1980、
  Laird–Ware 1982、Kenward–Roger 1997 只核到 **Crossref/PubMed 题录**，**未下载全文** ⇒ 未引用任何正文数值或公式表述。
- **[未核实] Scheffé 1953/1969 完整页码**：Crossref 只给起始页（40(1/2):87、56(1):229），JSTOR/OUP 付费墙。**Scheffé 1959 专著本身题录未检出 DOI**
  （Crossref 只返回书评）；**Fisher 1925 首版题录未核实**（Crossref 仅 1990 再版章节与书评）；**Winer 1962 后重版题录未核实**；**Rutherford 2011 的 DOI 未查**。
- **[未核实] statsmodels ≥0.16.0 上升级后的行为**：本机 **0.15.0**，未安装 0.16.0；0.16.0 仅据其 devel 文档页描述（见 §3.7），
  且本地秩门禁所用 `model.model.rank` 在 0.16.0 的可用性未实测。
- **[未核实] 真实数据 / 真实运行目录上的端到端行为**：本轮只在内存中做只读探针（合成小表、不写盘、不调模型），未执行真实分析程序、未运行仓内测试。

## 5. 主要来源

- [官方] `anova_lm` / `AnovaRM` / `AnovaRM.fit` / `formula.api.ols` 页（statsmodels **0.15.0**，访问 2026-12-18）：
  <https://www.statsmodels.org/v0.15.0/generated/statsmodels.stats.anova.anova_lm.html>、`…anova.AnovaRM.html`、`…anova.AnovaRM.fit.html`、
  <https://www.statsmodels.org/v0.15.0/generated/statsmodels.formula.api.ols.html> — 「`Default is I`」、Type-II/III Notes 原文、
  Returns 列 `sum_sq`/`df`/`F`/`PR(>F)`（**无 `df_den`**）、`Currently, only fully balanced within-subject designs are supported. …
  corrections for violation of sphericity are not yet implemented.`、`between : … this is not yet implemented`（完整原句见 `evidence.md`）
- [官方] `anova_lm` **0.16.0 devel** 页 — <https://www.statsmodels.org/devel/generated/statsmodels.stats.anova.anova_lm.html>（秩不足 Raises + Notes，未来版本）
- [官方] 本地运行环境 statsmodels **0.15.0** 源码只读核对（`statsmodels/stats/anova.py` 的 `anova2_lm_single`、`AnovaRM.fit`）
- [论文] Scheffé 1953 *Biometrika* 40(1/2):87 **10.2307/2333100**；1969 56(1):229 **10.2307/2334713**（仅题录）
- [论文] Huynh & Feldt 1970 *JASA* 65(332):1582-1589 **10.1080/01621459.1970.10481187**（仅题录）
- [论文] Geisser & Greenhouse 1958 *Ann. Math. Statist.* 29(3):885-891 **10.1214/aoms/1177706545**（仅题录）
- [论文] Winer 1962 *Statistical principles in experimental design* **10.1037/11774-000**；Goodnight 1980 *Comm. Statist. Theory Methods*
  9(2):167-180 **10.1080/03610928008827869**（仅题录）
- [论文] Laird & Ware 1982 *Biometrics* 38(4):963 **10.2307/2529876**；Kenward & Roger 1997 *Biometrics* 53(3):983 **10.2307/2533558**（仅题录）
- [本地] `src/tools/statistics/longitudinal/two_factor_anova.py:12-102`、`…/_design.py:11-93`、`src/mcp_server/registrations/statistics.py:450-481`、
  `src/module_handoff.py:26,288-292`、`src/tool_catalog.json`（本入口条目）；完整题录与逐行定位见同目录 `evidence.md`。

## 宽表批量模式（`batch.py`）

- 当上游为 `02` 预处理目录或宽表特征矩阵（行=特征、列=样本）时，可省略 `outcome`，改为传入宽表路径（或目录）与 `metadata_csv`（可选 `view`: `linear` 或 `scaled`）。
- 仅保留 `Role == "sample"` 的生物样本（允许矩阵已排除 `blank` 列），先预检一次设计合法性，再逐特征调用本工具原有单结局统计实现。
- 结果表首列增加 `feature_id`，按模型项（ANOVA 按 `effect`，MixedLM 按 `term`）执行共享 BH-FDR 校正并输出 `padj`。
- 单特征失败（如常量特征、单特征不收敛）会记入审计 `failed_features`（传入 `output_dir` 时写入 `longitudinal_audit.json`），不会静默丢弃；全部特征失败时直接报错。
