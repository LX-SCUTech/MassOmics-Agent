# evidence — `statistics_longitudinal_mixed_effects` 手册取证记录

配套 `SKILL.md`（B 只读 `SKILL.md`，本文件只作来源与定位档案）。
建设日期 2026-12-18（北京时间）。本文件**不含**任何建议性科学取值，只记「手册这句话从哪来」。

- 项目根：`<repo_root>`
- 运行目录：`outputspace/20261218_111029_634698`
- 上游调查：`reports/18_statistics_longitudinal_mixed_effects.md`（484 行，主代理复核**通过**，见 `复核记录.md`「18 · statistics_longitudinal_mixed_effects」）
- 本机环境（本轮复测）：`<conda_env>/moa/bin/python` → Python 3.11.18、**statsmodels 0.15.0**、pandas 3.1.2、numpy 2.4.6
- 本轮**未改**任何代码/配置/工具目录/schema/测试；**未提交 Git**；**未调用真实模型 API**；**未执行真实分析程序**；
  只写两个产物 + 一个临时探针 `scripts/statistics_longitudinal_mixed_effects/verify_doc_claims.py`（内存合成数据、只读、不写盘）。

---

## 一、手册断言 → 来源逐条映射

### A. [本地] MOA 实现契约（逐行定位，本轮重读）

| 手册断言 | 定位 | 本轮核对 |
|---|---|---|
| `run_mixed_effects` 签名与默认 | `src/tools/statistics/longitudinal/mixed_effects.py:13-24`（`reml: bool = True`） | 实读一致 |
| `smf.mixedlm(formula, data=frame, groups=frame[subject], re_formula="1")`，**只有随机截距** | `mixed_effects.py:54` | 实读一致 |
| `model.fit(reml=reml, method="bfgs", maxiter=500, disp=False)`，**不重试** | `mixed_effects.py:59`；理由注释 `:57-58` | 实读一致 |
| `converged` 为 False → `RuntimeError`，**无部分结果** | `mixed_effects.py:60-61` | 实读一致 |
| `meta.converged` **硬编码 `True`**（不转发 `fitted.converged`） | `mixed_effects.py:89` | 实读一致 |
| 门禁 `n_subjects < 3` / 每 subject `< 2` 条 | `mixed_effects.py:45-46`、`:47-49` | 实读一致 |
| 固定效应秩门禁，在 `fit` **之前** | `mixed_effects.py:55-56` | 实读一致 |
| 结果表 7 列：`term/estimate/std_error/z_value/pvalue/ci_low/ci_high` | `mixed_effects.py:63-72` | 实读一致 |
| 非有限结果 → `RuntimeError` | `mixed_effects.py:73-74` | 实读一致 |
| `meta` 字段清单（含 `test_distribution="asymptotic normal z test"`、`optimizer="BFGS"`、`estimation`） | `mixed_effects.py:76-93` | 实读一致 |
| `feature_namespace`/`contrast_id` **只 strip+判空+写 meta**，不参与计算 | `mixed_effects.py:33-34`、`:84-85` | 实读一致 |
| `reml` 非 `bool` → `TypeError` | `mixed_effects.py:35-36` | 实读一致 |
| 与 `two_factor_anova` 共用 `_design` | `mixed_effects.py:10`（`from ._design import fixed_formula, prepare_design`） | 实读一致 |
| `_design` 全部拒绝规则（列互异、缺列、空表、缺失整份拒绝、数值化、因素 ≥2 水平、subject 非空） | `_design.py:21-72` | 实读一致 |
| **`_design.py:35` 只查 `isna()`**（未查 `±inf`） | `_design.py:35`（`frame.loc[:, columns].isna().any().any()`）；`outcome` 侧的 `isfinite` 在 `:43-44` | 实读一致 → 手册 §3.9 标未核实 |
| `fixed_formula` = `C(a) * C(b)` + 加性 `Q(cov)` | `_design.py:90-93`；`quoted` `:85-87` | 实读一致 |
| 包装层 11 个参数、`covariates=tuple(covariates or ())` | `src/mcp_server/registrations/statistics.py:490-515` | 实读一致 |
| 执行器自动 `outputs_csv="mixed_effects.csv"` | `src/module_handoff.py:27` | 一致（沿用调查报告，未重跑执行器） |
| 仓内 README 亦写「渐近 z 检验」「BFGS」 | `src/tools/statistics/longitudinal/README.md:41-42`；设计限制句 `:10` | 实读一致 |
| catalog `limitations` **只有 2 条**（缺 z 检验/无随机斜率/无多重校正/bfgs 不重试/边界 warning 不改 `converged`/不支持多特征） | `src/tool_catalog.json` 本入口条目 | 实读确认（**未改**，仅登记，见 §五） |
| 本入口**无既有技能绑定** | 调查报告 §5.1（47 篇全部 `kind: workflow_reference`，无 `tools:` 命中本入口） | 沿用（本轮未重跑 `grep`） |

### B. [官方] statsmodels **0.15.0** 官方页（本入口主责取证；下载件在取证件目录，页面自报 `0.15.0`，本轮复核版本串）

| # | 页面（URL） | 手册用到的原文/要点 |
|---|---|---|
| S1 | <https://www.statsmodels.org/stable/generated/statsmodels.formula.api.mixedlm.html> | 签名 `mixedlm(formula, data, re_formula=None, vc_formula=None, subset=None, use_sparse=False, missing='none', *args, **kwargs)`；`A one-sided formula defining the variance structure of the model. The default gives a random intercept for each group.`；`missing {“none”, “drop”}, optional`；`Formulas describing variance components` |
| S2 | <https://www.statsmodels.org/stable/generated/statsmodels.regression.mixed_linear_model.MixedLM.html> | 类签名 `MixedLM(endog, exog, groups, exog_re=None, exog_vc=None, use_sqrt=True, missing='none', **kwargs)`；`groups` = 群标签（不同群相互独立）；`exog_re` = `If None, defaults to a random intercept for each group.` |
| S3 | <https://www.statsmodels.org/stable/generated/statsmodels.regression.mixed_linear_model.MixedLM.fit.html> | 签名 `MixedLM.fit(start_params=None, reml=True, niter_sa=0, do_cg=True, fe_pen=None, cov_pen=None, free=None, full_output=False, method=None, **fit_kwargs)`；`If true, fit according to the REML likelihood, else fit the standard likelihood using ML.`；`Optimization method. Can be a scipy.optimize method name, or a list of such names to be tried in sequence.`；`Currently this argument is ignored`（`niter_sa`）；`Additional keyword arguments passed to fit.`（**未列合法键**） |
| S4 | <https://www.statsmodels.org/stable/generated/statsmodels.regression.mixed_linear_model.MixedLMResults.html> | 属性表实测文本：`aic`、`bic`、`bse`（`The standard errors of the parameter estimates`）、`bse_fe`（`Return the standard errors of the fixed effect regression coefficients.`）、`bse_re`、`covjac`、`covjhj`、`df_modelwc`、`fittedvalues`、`hessv`、`llf`、`pvalues`（`The two-tailed p values for the t-stats of the params`）、`random_effects`、`random_effects_cov`、`resid`、`score_obsv`、`tvalues`（`Return the t-statistic for a given parameter estimate`）、`use_t`（`Flag indicating to use the Student's distribution in inference`）；另一 Properties 段：`fe_params`=`The fitted fixed-effects coefficients`、`cov_re`=`The fitted random-effects covariance matrix`；方法表含 `conf_int([alpha])`、`t_test(r_matrix[, use_t])`、`t_test_pairwise(term_name[, method, alpha, …])`、`wald_test`、`wald_test_terms`、`profile_re`、`bootstrap` |
| S5 | <https://www.statsmodels.org/stable/mixed_linear.html> | `Random intercepts models, where all responses in a group are additively shifted by a value that is specific to the group.`；**`The statsmodels LME framework currently supports post-estimation inference via Wald tests and confidence intervals on the coefficients, profile likelihood analysis, likelihood ratio testing, and AIC.`**；`The primary reference for the implementation details is: MJ Lindstrom, DM Bates (1988)…` |

**S4 的「官方页未列」核对（本轮逐词检索页内文本）**：
`scale` 只出现在 `params` 段（`The variance parameters are all divided by scale…`）与 `cov_params(… scale …)` 签名里，**不在属性/Properties 表**；
`converged` 在整页**零出现**。⇒ 手册把这些字段标为「实测存在，官方页未列」，正确对象是 `fitted.scale`（`:92`）与 `fitted.converged`（`:60`）。
（`bse`/`pvalues`/`tvalues`/`use_t` 确实**在**属性表 —— 见 §四 更正 1。）

**未在官方页找到、只见于本机 0.15.0 源码的内容**（手册据此只写「statsmodels 行为」，未写成「官方文档规定」）：
`if method is None: method = ["bfgs", "lbfgs", "cg"]`；`_allowed_kwargs = ["gtol","maxiter","eps","maxcor","ftol","tol","disp","maxls"]`；
四条 warning 的字符串与触发条件（`The MLE may be on the boundary of the parameter space.`、`The random effects covariance matrix is singular.`、
`The Hessian matrix at the estimated parameter values is not positive definite.`、`MixedLM optimization failed, trying a different optimizer may help.`）。

### C. [论文] 题录（本轮用下载件 `crossref_*.json` 复核字段）

| 用法 | 题录 | 取证件 |
|---|---|---|
| statsmodels **自陈**的实现依据（S5 唯一引用） | Lindstrom, M. J.; Bates, D. M. (1988) *Newton-Raphson and EM Algorithms for Linear Mixed-Effects Models for Repeated-Measures Data*, **JASA 83(404):1014-1022**，DOI **10.2307/2290128**（Informa 同条目另一 DOI **10.1080/01621459.1988.10478693**）；勘误 ***Correction to Lindstrom and Bates (1988)***, JASA **89(428):1572**（1994），DOI **10.2307/2291042** | `crossref_search_lindstrom_bates.json` |
| 混合模型语境经典（背景，**≠** statsmodels 实现依据） | Laird, N. M.; Ware, J. H. (1982) *Random-Effects Models for Longitudinal Data*, **Biometrics 38(4):963**，DOI **10.2307/2529876**；专著 Pinheiro & Bates 2000 *Mixed-Effects Models in S and S-PLUS*，**10.1007/978-1-4419-0318-1**；Bates et al. 2015 *Fitting Linear Mixed-Effects Models Using lme4*, **JSS 67(1)**，**10.18637/jss.v067.i01**（Crossref 题名含 HTML `<b>lme4</b>`）；Kenward & Roger 1997 *Small Sample Inference for Fixed Effects from Restricted Maximum Likelihood*, **Biometrics 53(3):983**，**10.2307/2533558** | `crossref_lairdware1982.json`、`crossref_search_pinheiro_bates.json`、`crossref_bates2015_lme4.json`、`crossref_search_kenwardroger.json` |

**引用边界**：`lme4`/`nlme` 是本入口**不调用**的软件，故 P3/P4 只作背景且**不进手册的「实现依据」**；Kenward & Roger 1997 在手册里只用来指「本入口**没有**的东西」。
全部五篇**只核题录、未取全文**（付费墙）⇒ 手册不引用任何正文数值/公式。

### D. 本轮内存探针 `verify_doc_claims.py`（合成数据、只读、不写盘）

命令：`<conda_env>/moa/bin/python scripts/statistics_longitudinal_mixed_effects/verify_doc_claims.py`

| 项 | 结果 |
|---|---|
| `MixedLMResults` 实测属性 | `scale`、`converged`、`use_t`、`pvalues`、`tvalues`、`bse`、`fe_params`、`bse_fe`、`bse_re`、`cov_re` **均存在**；**`mle_retvals` 不存在**（与 statsmodels 自发的 `Check mle_retvals` 文案冲突） |
| z 口径 | `reml=True` 与 `reml=False` 下 `use_t` **均 False**；`max|pvalues − 2(1−Φ(|z|))| = 8.3e-17 / 8.5e-17`（逐位一致） |
| 极小设计 | 3 subject×4 条（4 个种子）：**1/4 收敛**；4 subject×4 条：**2/4 收敛**（其余 `converged=False` 并伴随 `Maximum Likelihood optimization failed to converge` / `MixedLM optimization failed, trying a different optimizer may help.` / `Gradient optimization failed, |grad| = …` / 边界 / Hessian 非正定等 warning） |
| 重复行 | 12 subject × 4 单元 × **各 2 条 = 96 行** → `converged=True`、0 条 warning ⇒ 手册 §3.6「不检查重复行」成立 |
| `method` 重试链 | 本机源码 `if method is None: method = ["bfgs", "lbfgs", "cg"]`、`elif isinstance(method, str): method = [method]` ⇒ 本入口传单个 `"bfgs"` 即**关掉重试链** |

---

## 二、未核实条目与**具体原因**（手册 §4 的同源记录）

1. **statsmodels 0.15.0 release notes / changelog**：本轮**未拉取** ⇒ 跨版本（0.13/0.14/0.15）行为变化、以及未来版本是否把边界/奇异 warning 改成异常，**均未核实**。
2. **`fit_kwargs` 官方默认值**：`MixedLM.fit` 官方页只写 `Additional keyword arguments passed to fit.`，**不列合法键与默认值**（合法键只在源码 `_allowed_kwargs`）⇒ `maxiter=500` 是本地设定，**不是**从「官方默认」推导的。
3. **任何官方或文献的定量阈值**（受试者数/重复次数下限）：本轮**未检索到可核实的定量建议** ⇒ 「≥3 subject、每人 ≥2 条」**只能标为 MOA 本地契约**，手册不写"至少多少才可靠"这类规则。
4. **五篇方法论文全文**：只到 Crossref 题录，未取全文（付费墙）。
5. **He 边界原始论文**（Stram & Lee / Self & Liang 等）：本轮**未检索**；手册里的 `0.01` 只是 statsmodels 源码 warning 条件的阈值，**不是论文值**。
6. **Kenward & Roger 2009**（*Comput Stat Data Anal* 53(7):2583-2595，**10.1016/j.csda.2008.12.013**）：题录可见，**未取全文**，手册未引用其内容。
7. **`_design.py:35` 只查 `isna()`、不查 `±inf`**：本轮**未实测** `±inf` 的最终去向（`to_numeric` 接受 `-inf`，之后由谁拒绝取决于 statsmodels/patsy）⇒ 手册**不承诺** `±inf` 一定报错。
8. **真实数据 / 真实运行目录上的端到端行为**：本轮只在内存中用合成小表做只读探针，未写盘、未调模型、未运行仓内测试。

**以上「未核实」一律不等于「官方没有说明」**：只是本轮没取得或没实测。

---

## 三、与 `statistics_longitudinal_two_factor_anova` 手册的共享边界（措辞一致性）

- **共享主责在 `two_factor_anova`**：`_design.prepare_design` 全部门禁与逐字文案、`C(Q('…'))` term 命名、结果表契约、长表输入身份。
  本文 §3.8 只写要点并指向该手册（措辞与其 §3.5/§3.6 一致：不填值 / 不删行 / 不变换 / 因素按类别 / `subject` 也在"列必须互异"内）。
- **本入口主责**：`MixedLM` 官方页 S1–S5、`re_formula="1"`= 随机截距、Wald z 口径、边界/奇异诊断、随机效应结构、`bfgs` 单方法、五篇论文题录。
- 两手册都已写明的交叉事实（避免任一入口被单独读懂时误用）：两入口**都没有**球形性校正、**都没有** Kenward–Roger 自由度、**都只处理单 `outcome`**；
  p 值口径不可互换（F vs z）。`two_factor_anova` 手册 §3.12 把「转 mixed_effects」的四条判据写在其侧，本文 §3.12 写反向判据。

---

## 四、与调查报告 / 复核记录不一致或需补充之处（逐条附依据）

1. **【更正 · 轻】`MixedLMResults` 属性表的「未列」范围**：复核记录第 4 点列的是
   `scale`/`converged`/`pvalues`/`bse`（「仅实测存在」）。**本轮逐词复核 S4 页文本**：`bse`、`pvalues`、`tvalues`、`use_t`、`llf`、`aic`、`bic` **都在**官方属性表中
   （原文见 §一 B 表），**真正不在官方任何表里的只有 `scale` 与 `converged`**。
   手册据此只对 `fitted.scale`、`fitted.converged` 标「实测存在，官方页未列」，避免把已在官方页的 `bse`/`pvalues` 误标为未列。
2. **【补充 · 新事实】`MixedLMResults` 在本机 0.15.0 **没有** `mle_retvals` 属性**（`hasattr` → False，见 §一 D）。
   而 statsmodels 自己发的 warning 文案写着 `Maximum Likelihood optimization failed to converge. Check mle_retvals`。
   ⇒ 手册 §3.3 写成「软失败只有 `converged` 一个信号」，并注明这条属实现细节、升级需重核。
3. **【补充 · 细化】「极小设计」的下界**：复核记录与任务要点写「4 个 subject 的极小设计直接不收敛报错」；
   本轮复测显示**它是数据依赖的、不是确定性**——3 subject 1/4、4 subject 2/4 收敛（§一 D）。
   手册 §3.2 因此写成「恰好满足下限**并不保证**收敛（有时收敛、有时 `RuntimeError`）」，不再写成「一定报错」。**结论方向与调查报告一致**（报告 §4.4 亦只作警示），此为措辞收紧。
4. **【补充】`meta.converged` 是硬编码 `True`**（`mixed_effects.py:89`）——调查报告 §1.2/§4.3 未点出这一点；手册 §3.4 写明，避免 B 把 `meta.converged` 当作 statsmodels 的原始信号。
5. **【更正 · 轻】`statsmodels` 安装路径**：本轮用 `<conda_env>/moa/bin/python`（0.15.0），页面自报版本与安装版本一致，沿用报告结论；探测脚本本轮的 statsmodels 位于该 env 的 `site-packages`（与报告一致，无差异）。
6. **【登记 · 未改代码】`src/tool_catalog.json` 本入口 `limitations` 仍只有 2 条**，缺手册 §3 的 7 条关键限制（z 检验无小样本校正、无随机斜率、无多重比较校正、bfgs 单方法不重试、边界/奇异只发 warning 不改 `converged`、不支持多特征、`feature_namespace`/`contrast_id` 不参与计算）。
   按授权边界**本轮不改** catalog，仅在此登记，供主代理决定是否在后续阶段补录。
7. **【登记 · 未改代码】`_design.py:35` 的 `isna()` 只捕获 NaN 不捕获 `±inf`**（`outcome`/协变量的 `isfinite` 检查在 `:43-44`/`:51-52`，属各自数值化分支）。
   本轮未实测 `±inf` 最终行为，手册标 `[未核实]`。若主代理认为应统一在缺失门禁里拦 `±inf`，属代码改进建议，**不在本轮范围**。

---

## 五、取证件索引

- 官方页 HTML（5 个主用 + `from_formula` 辅助 + 版本探针）：`scripts/statistics_longitudinal_mixed_effects/{smf_mixedlm,sm_mixedlm,mixed_linear,generated_statsmodels.regression.mixed_linear_model.MixedLM.fit,generated_statsmodels.regression.mixed_linear_model.MixedLMResults,generated_statsmodels.regression.mixed_linear_model.MixedLM.from_formula}.html`、`sm_gsearch.json`
- 题录 JSON（Crossref / NCBI）：`crossref_lairdware1982.json`、`crossref_search_lairdware.json`、`crossref_search_lindstrom_bates.json`、`crossref_search_pinheiro_bates.json`、`crossref_bates2015_lme4.json`、`crossref_lme4_zenodo.json`、`crossref_search_kenwardroger.json`、`crossref_search_gurka.json`（**未匹配**）、`pmc_lairdware_search.json`、`crossref_zitzmann.json`（误猜 DOI 的实际条目，防误引）
- 调查阶段探针：`probe_mixed_effects.py` / `.out`（14 例）、`probe_mixed_effects_2.py` / `.out`（8 例）
- **建设阶段新增**：`verify_doc_claims.py`（本轮唯一新增临时脚本；内存合成数据、只读、不写盘）
