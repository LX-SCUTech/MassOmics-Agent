---
name: statistics_longitudinal_mixed_effects
kind: tool_documentation
description: statistics_longitudinal_mixed_effects 的 B 参数决策参考——MOA 纵向混合效应编排（statsmodels MixedLM，受试者随机截距、硬编码 re_formula="1"、单次 BFGS 拟合、渐近 Wald z 推断；失败由 Agent B 在外层有限次重试或调整路线）的参数、本地门禁与失败语义；来源为 statsmodels 0.15.0 官方文档页、方法论文题录与 MOA 本地实现契约。
tools:
  - statistics_longitudinal_mixed_effects
---

# statistics_longitudinal_mixed_effects — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 `statistics_longitudinal_mixed_effects` → 包装 `src/mcp_server/registrations/statistics.py::statistics_longitudinal_mixed_effects_tool`（`:490-515`）→ 唯一实现 `src/tools/statistics/longitudinal/mixed_effects.py::run_mixed_effects`（`:13-94`）。
  一次调用只拟合**一个 `outcome`**、一张固定效应表；**不做多重比较校正**（无 `padj`/`adj_pvalue` 列）。**[本地]**
- 后端：**上游官方 statsmodels 0.15.0**（本机同版本）+ pandas 3.1.2 / numpy 2.4.6；`backend_identity="statsmodels.MixedLM"`，`requires_external_runtime=false`（**不调 R/nlme/lme4/SAS**）。估计/推断全靠 statsmodels，校验与编排全是 MOA 自有。**[官方]+[本地]**
- 模型：`smf.mixedlm(formula, data=frame, groups=frame[subject], re_formula="1")`（`:54`）
  → **`y_ij = X_ij·β + b_i + ε_ij`，`b_i ~ N(0,τ²)`，`ε ~ N(0,σ²)`，`k_re=1`**。**只有随机截距，没有随机斜率**；无参数可改 `re_formula`、无 `vc_formula`。**[本地]**
- 拟合：`model.fit(reml=reml, method="bfgs", maxiter=500, disp=False)`（`:59`）→ **单次 BFGS 尝试**，`converged` 为 False 即 `RuntimeError`（`:60-61`）。单次工具调用不在内部切换优化器。失败会直接交给 Agent B，由 B 决定是否在有限次机会内调整参数、数据选择或路线后重新调用。
  **[官方]** `MixedLM.fit` 的 `method` 页原文 `Can be a scipy.optimize method name, or a list of such names to be tried in sequence.`，本机 0.15.0 源码 `if method is None: method = ["bfgs", "lbfgs", "cg"]` ⇒ 本地入口固定使用 BFGS，没有在工具内部实现优化器列表重试。官方允许传入方法列表，但是否重试属于 Agent B 的外层恢复策略，不由工具偷偷替换科学参数。
- **共享主责**：`longitudinal/_design.py` 门禁、`C(Q('…'))` term 命名、结果表契约、长表输入身份由 `statistics_longitudinal_two_factor_anova` 手册主责（本入口经 `:10` 的 `from ._design import …` 共用同一 `prepare_design`/`fixed_formula`），本文只写要点 + 本入口独有段；**`MixedLM` 官方页由本文主责取证**（0.15.0）。

## 2. 参数

MCP 共 **11 个参数**，**7 个必填**（`data`/`outcome`/`factor_a`/`factor_b`/`subject`/`feature_namespace`/`contrast_id`）。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `data` | 必填 | — | 长表**一行一条观测**；接受 `DataFrame` / `{"columns","rows"}` / `list[dict]`；重复列名 → `ValueError` **[本地]** |
| `outcome` | 必填 | — | 因变量，**必须数值化且全有限**；**不变换**（无 log/中心化/标度）；**单个**，传 list 报 `TypeError` **[本地]** |
| `factor_a` / `factor_b` | 必填 | — | 一律 `astype(str)` → `category` → `C(...)`：**数字标签（0/1、1/2）按类别处理**，不当斜率；水平 <2 → 报错 **[本地]** |
| `subject` | 必填 | `groups` 必填 | 受试者/分组列，`astype(str)` 后 `groups=frame[subject]`；**本入口没有"独立观测"模式** **[本地]** |
| `covariates` | `None` | — | 显式数值协变量，**加性**入固定效应（`+ Q(name)`），**无交互、不进随机效应**；`None` 与 `[]` 等价 **[本地]** |
| `reml` | `True` | `True` | `True`=REML / `False`=ML；非 `bool` → `TypeError`。**与 statsmodels 官方默认一致**（`MixedLM.fit` 页 `reml` 段）**[官方]+[本地]** |
| `feature_namespace` / `contrast_id` | 必填 | — | **纯审计/血缘字段，不参与任何计算**（只 `strip()` 判空并写入 `meta`）；空白即 `ValueError` **[本地]** |
| `output_dir` / `outputs_csv` | `None` | — | 给 `outputs_csv` 才写 CSV 并回传 `sha256`；`output_dir` 须**已存在**、**拒绝覆盖**；执行器路径**自动落盘 `mixed_effects.csv`**（`module_handoff.py:27`）**[本地]** |

**不开放的参数**：`re_formula`（硬编码 `"1"`）、`vc_formula`/`exog_vc`、`use_sqrt`、`missing`（恒为 `"none"`）、
`method`（硬编码 `"bfgs"`）、`maxiter`/`disp`（硬编码 500 / `False`）、`alpha`（`conf_int` 取默认）、无 `impute`/`dropna`。

## 3. 关键约束与易错点

1. **p 值是渐近 Wald z，不是 F/t，无任何小样本自由度校正**（本入口最容易误用的点）：
   `meta.test_distribution="asymptotic normal z test"`（`:88`），`pvalue` 取 `fitted.pvalues.loc[fe_params.index]`（`:69`）。
   本轮实测 `fitted.use_t is False`，且 `pvalues` 与 `2*(1-Φ(|z|))` 逐位一致（REML 与 ML **都是**）。
   **[官方]** 用户指南原文 `The statsmodels LME framework currently supports post-estimation inference via Wald tests and confidence
   intervals on the coefficients, profile likelihood analysis, likelihood ratio testing, and AIC.` ⇒ **官方列出的推断方式里没有 t/df、
   没有 Kenward–Roger / Satterthwaite**，本地也未补（仓内 `longitudinal/README.md:42` 同样写「渐近 z 检验」）。`ci_low/ci_high` 同是 Wald 区间。
   ⇒ 与 `statistics_longitudinal_two_factor_anova` 的 **F 检验口径不同**，**两边的 p 值不可互换**。[论文] Kenward & Roger 1997 即该类校正的出处（**本入口不实现**）。
2. **「≥3 subject、且至少一位 subject 有两条观测」是 MOA 本地契约，不是官方或文献建议**：`:45-46`（`n_subjects < 3`）、`:47-49`（`counts.ge(2).any()`）两条硬门禁；只有一条观测的 subject 会保留，缺失/非有限**整份拒绝**。
   **本轮未找到任何官方或文献的定量阈值**（§4）⇒ 这两个数字不是"可靠性门槛"，不要替它补数字。**实测恰好满足下限并不保证收敛**：3 subject×4 条、4 subject×4 条在不同数据上**有时收敛、有时 `RuntimeError`**（本轮复测 3 subject 1/4、4 subject 2/4 收敛）⇒ 门槛与拟合成败是两件事。
3. **软失败只有 `converged` 一个信号**：本轮实测 0.15.0 `MixedLMResults` **没有** `mle_retvals` 属性（statsmodels 自发的 `Check mle_retvals` 文案在本机指不到对象）；边界（`min|diag(cov_re)| < 0.01`）、奇异随机效应协方差、非正定 Hessian 只发 Python `warnings`，**经 MCP 调用拿不到、`meta` 里也没有标志**。⇒ `converged=true` **不等于模型可信**（升级/换实现时这条要重核）。
4. **`meta.converged` 是硬编码 `True`**（`:89`），不是转发 `fitted.converged`；真实信号只来自 `:60` 的 `if not converged: raise`。**不存在"部分结果"路径**：不收敛就是 `RuntimeError`，不给近似结果、不给重试链。**[本地]**
5. **`MixedLMResults` 官方页列出的属性**：`aic`/`bic`/`bse`/`bse_fe`/`bse_re`/`bsejac`/`bsejhj`/`covjac`/`covjhj`/`df_modelwc`/`fittedvalues`/`hessv`/`llf`/`pvalues`/`random_effects`/`random_effects_cov`/`resid`/`score_obsv`/`tvalues`/`use_t`，另有 `fe_params`、`cov_re`、`params` 段（**含 `bse_fe`/`bse`/`pvalues`/`tvalues`**）。
   **`scale`、`converged` 不在官方页任何一张表里**（`scale` 只在 `params` 段以字段参数形式出现）→ 本入口读的 `fitted.scale`（残差方差，`:92`）与 `fitted.converged`（`:60`）须标「**实测存在，官方页未列**」。`cov_re` 是 1×1 DataFrame，`cov_re.iloc[0,0]` 即随机截距方差（`:91`）。**[官方]+[本地]**
6. **不平衡/缺格可以，但不可识别就报错**：本入口不做平衡性检查（与 `two_factor_anova` RM 模式的主要分工）；**同一 `subject×factor` 单元内的重复行也不检查**（实测 12 subject×4 单元各复制 2 份 = 96 行仍 `converged=True` 正常返回；RM 模式则要求每格恰 1 条）。⚠ 重复测量被当独立残差会改变残差方差的含义——这是**模型层面提醒，不是本地检查**。固定效应秩门禁 `np.linalg.matrix_rank(model.exog) < exog.shape[1]`（`:55-56`）在 `fit` 之前：某因素水平只在另一因素部分水平出现、或协变量与因素/受试者完全共线 → `ValueError`（实测复现）。**缺格可，不可识别不可**。
7. **一张调用只拟合一个 `outcome`**：无特征维度、无批处理（传 list → `TypeError: unhashable type: 'list'`）⇒ "每个代谢物一个混合模型"需外层循环，每次重新拟合、每次换 `outputs_csv`（`write_frame` 拒绝覆盖），并自行考虑跨特征的多重校正（本入口不做）。**[本地]**
8. **`_design` 层门禁（与 `two_factor_anova` 共用，措辞须一致；细则与逐字文案见该手册）**：不填值、不删行、不变换；列必须互异（`subject` 也在内）；因素数值列会被字符串化当类别（**不是回归斜率**）；数值 `subject` 可用，但 `meta.n_subjects_by_observation` 的键是**字符串**（`1` 与 `"1"` 视为同一 subject）。**[本地]**
9. **`_design.py:35` 只查 `isna()`，不查 `±inf`**：`-inf` 会被 `to_numeric` 接受并存活到数值域，能否到拟合取决于 statsmodels/patsy；**本手册不承诺 `±inf` 一定报错**（实测只覆盖 NaN 路径）。**[未核实]**
10. **失败清单**：`ValueError`（秩不足、subject 数/重复观测条件、列重复、缺列、空表、缺失、非数值 outcome/协变量、因素 <2 水平、空标签、空白血缘字段）、
    `RuntimeError`（未收敛 `:60-61`、固定效应结果非有限 `:73-74`）、`TypeError`（`reml` 非 bool、`data` 非 DataFrame）。**异常直接上抛，不返回错误 JSON**；B 不得把空结果当成功。**[本地]**
11. **`meta` 诊断字段**：`method`、`backend_identity`、`formula`、`random_effects={"group":…,"structure":"random_intercept"}`、`subject_column`、`factor_a/b`、`feature_namespace`、`contrast_id`、`estimation`（`REML`/`ML`）、`optimizer="BFGS"`、`test_distribution`、`converged`、`n_observations`、`n_subjects`、`n_subjects_by_observation`、`random_intercept_variance`、`residual_variance`，加 `_design` 的 `factor_levels`、`covariates`、`missing_policy`、`transform_applied`。
    **没有** `boundary`/`singular`/`n_iter`/`llf`/`aic`/`bic`；**方差成分只有点估计、无 SE/CI/检验**（`bse_re` 存在但本入口不导出）。**[本地]**
12. **何种情况转 `two_factor_anova`**：完全平衡、每格恰 1 条、无协变量 → 该入口 RM 模式给 F/df；无 subject 的独立观测 → 该入口 OLS 模式；组间×组内混合设计、不平衡、需协变量 → 用本入口（但**两边都没有球形性校正、都没有 Kenward–Roger 自由度**）。两个入口**都只处理单 `outcome`**。**[本地]+[论文]**
13. **行内上限**：`outputs_csv` 缺省时返回 JSON 表，受 `_result.INLINE_TABLE_LIMIT=1000` 限制；本入口结果表行数 = **固定效应项数**（通常 4–10 行），**不会触限**。**[本地]**

## 4. 未核实

- **[未核实] statsmodels 0.15.0 release notes / changelog**：本轮**未拉取** ⇒ 0.13/0.14/0.15 之间 `MixedLM` 行为变化、以及未来版本是否把边界/奇异 warning 改成异常，**未核实**；本文只以 **0.15.0** 为准。
- **[未核实] `fit_kwargs` 的官方默认值**（`maxiter`/`disp`/`gtol`/`tol` 等）：`MixedLM.fit` 官方页只写 `Additional keyword arguments passed to fit.`，**未列合法键与默认值**；合法键清单只见于本机源码 `_allowed_kwargs=["gtol","maxiter","eps","maxcor","ftol","tol","disp","maxls"]` ⇒ **`maxiter=500` 的官方默认未从文档核实**。
- **[未核实] 任何官方或文献的定量阈值**（"至少多少受试者/多少次重复才可靠"）：本轮**未检索到可核实的定量建议** ⇒ §3.2 的两个下限**只能标为本地契约**。
- **[未核实] 五篇方法论文全文**：只核到 Crossref 题录（`scripts/statistics_longitudinal_mixed_effects/crossref_*.json`），付费墙未取全文 ⇒ **不从文献推任何参数默认值**；官方用户指南自陈的实现依据**只有 Lindstrom & Bates 1988**，其余四篇仅作背景，**不得写成 statsmodels 的实现依据**。
- **[未核实] He 边界的原始论文**（该阈值 `0.01` 只来自 statsmodels 源码的 warning 条件，**不是论文值**）；**Kenward & Roger 2009** 只核题录、未取全文。
- **[未核实] 真实数据 / 真实运行目录上的端到端行为**：本轮只在内存中用合成小表做只读探针（不写盘、不调模型、未运行仓内测试）。

## 5. 主要来源

- [官方] statsmodels **0.15.0** 官方页（页面自报 0.15.0），访问日期 **2026-12-18**：
  <https://www.statsmodels.org/stable/generated/statsmodels.formula.api.mixedlm.html>（`re_formula` 原文 `A one-sided formula defining the variance structure of the model.
  The default gives a random intercept for each group.`）、
  <https://www.statsmodels.org/stable/generated/statsmodels.regression.mixed_linear_model.MixedLM.html>（`groups` = 群标签、`exog_re=None` 默认随机截距）、
  <https://www.statsmodels.org/stable/generated/statsmodels.regression.mixed_linear_model.MixedLM.fit.html>（`reml=True` 默认、`method` 可为方法名列表）、
  <https://www.statsmodels.org/stable/generated/statsmodels.regression.mixed_linear_model.MixedLMResults.html>（属性/方法表）、
  <https://www.statsmodels.org/stable/mixed_linear.html>（Wald 推断段与 Lindstrom & Bates 实现依据原文）
- [官方] 本地运行环境 statsmodels **0.15.0** 源码只读核对（`MixedLM.fit` 的 `method=None → ["bfgs","lbfgs","cg"]`、`_allowed_kwargs`）
- [论文] Lindstrom & Bates 1988 *JASA* 83(404):1014 **10.2307/2290128**（statsmodels 自陈实现依据，仅题录，勘误 **10.2307/2291042**）
- [论文] Laird & Ware 1982 *Biometrics* 38(4):963 **10.2307/2529876**；Pinheiro & Bates 2000 **10.1007/978-1-4419-0318-1**；Bates et al. 2015 *JSS* 67(1) **10.18637/jss.v067.i01**；Kenward & Roger 1997 *Biometrics* 53(3):983 **10.2307/2533558**（**均仅题录**）
- [本地] `src/tools/statistics/longitudinal/mixed_effects.py:10-94`、`…/_design.py:11-93`、`src/mcp_server/registrations/statistics.py:490-515`、`src/module_handoff.py:27`、`src/tools/statistics/longitudinal/README.md:10,41-43`、`src/tool_catalog.json`（本入口条目）；完整逐条题录、原文句与未核实原因见同目录 `evidence.md`（**B 不读该文件**）。

## 宽表批量模式（`batch.py`）

- 当上游为 `02` 预处理目录或宽表特征矩阵（行=特征、列=样本）时，可省略 `outcome`，改为传入宽表路径（或目录）与 `metadata_csv`（可选 `view`: `linear` 或 `scaled`）。
- 仅保留 `Role == "sample"` 的生物样本（允许矩阵已排除 `blank` 列），先预检一次设计合法性，再逐特征调用本工具原有单结局统计实现。
- 结果表首列增加 `feature_id`，按模型项（ANOVA 按 `effect`，MixedLM 按 `term`）执行共享 BH-FDR 校正并输出 `padj`。
- 单特征失败（如常量特征、单特征不收敛）会记入审计 `failed_features`（传入 `output_dir` 时写入 `longitudinal_audit.json`），不会静默丢弃；全部特征失败时直接报错。
