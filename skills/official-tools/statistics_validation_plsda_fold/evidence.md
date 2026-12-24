# `statistics_validation_plsda_fold` — 查证附录（evidence）

- 用途：`SKILL.md` 的完整来源题录、代码定位、逐条未核实原因。**B 不读本文件**
  （`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`）；B 必须知道的要点都已在 `SKILL.md` 正文。
- 建设日期：2026-12-18（北京时间）。
- 口径：`outputspace/20261218_111029_634698/建设口径卡.md`；调查报告：`reports/16_statistics_validation_plsda_fold.md`（526 行，已复核）；
  复核结论：`复核记录.md`「16 · statistics_validation_plsda_fold」（结论：通过）。
- 取证件目录：`outputspace/20261218_111029_634698/scripts/statistics_validation_plsda_fold/`
  （`probe_plsda_fold.*`、`probe_subject_permutation.*`、`probe_eligibility_boundary.*`、`registration_snapshot.json`、
  `online/` 21 个成功响应：robls 官方页/RefMan PDF+txt/vignette/NEWS、R 官方 `sample`/`split`/`Random`、Crossref 题录、
  `szymanska2012_pmc.*`、`varma2006_pmc.*`）。
- 本轮只写 `skills/official-tools/statistics_validation_plsda_fold/{SKILL.md,evidence.md}`；未改任何正式代码、配置、
  工具目录定义、现有测试、台账；未改工具描述/schema；未提交 Git；未调用真实模型 API；**未执行真实 R/ropls 折批**
  （只读 Python 源码 + 只读 `Rscript -e` 版本/形参查询）。
- 本轮复核脚本（只读、纯内存、写在运行目录）：
  `scripts/statistics_validation_plsda_fold/verify_doc_probe.py`、`verify_doc_probe2.py`
  （环境 Python 3.11.18 / numpy 2.4.6 / pandas 3.1.2，`<conda_env>/moa/bin/python`）。

## 0. 本轮重新核实的代码事实

| 断言 | 本轮核对方式 | 结果 |
|---|---|---|
| 注册 `registrations/statistics.py:408-448`；`resolve_run_dir(output_dir)` 在 `:426`；8 个显式字段的反重复校验在 `:428-434` | 实读该段源码 | 一致 |
| 显式字段集合 = `output_dir, metadata_csv, input_dir, preprocessing_input_dir, subject_column, time_column, group_column, subject_permutation_exchangeable`，任一出现在 `parameters` 即 `ValueError("parameters must not repeat explicit design/input fields: …")` | 实读 `:429-434`；实调用契约计算 | 一致 |
| `producer_parameter_contracts` 实算 = **5 个键** `preprocessing_input_dir / subject_column / time_column / group_column / subject_permutation_exchangeable`，`reserved_parameters=["input_dir","metadata_csv","output_dir"]`，`accepts_extra_parameters=true`；**5 键全部属 8 个显式字段**（`contract_keys_that_are_explicit` 长度 5，`contract_keys_not_explicit` 空） | 实调 `src.tool_catalog.producer_parameter_contracts(entry)`（`verify_doc_probe.py`） | 一致（报告核心结论成立） |
| 适配器 `run_plsda_fold_validation` 形参含 `**parameters: Any`（`VAR_KEYWORD`）→ `tool_catalog.py:206-222` 排除 `VAR_KEYWORD`，故 19 个 kwargs **不在**合约里 | 实读 `plsda_fold.py:12-22` 签名 + `tool_catalog.py:206-222` | 一致 |
| 生产者形参默认：`cv_folds=3, inner_folds=2, seed=123, n_permutations=0, component_selection='fixed', pred_components=1, max_components=None, vip_threshold=1.0, vip_strict=False, transform_method='log2p1', scale_method='autoscale', preprocessing_config=None, preprocessor_applies_transform=False, preprocessor_applies_scale=False, group_mapping=None` + 4 个注入点 `None` | `inspect.signature` 实读（`verify_doc_probe.py`） | 一致 |
| 门禁：`component_selection not in {fixed,cv}` / `cv_folds<2` / `inner_folds<2` / `n_permutations<0` / `fixed` 且给 `max_components` 均 `ValueError`；`len(levels_y)<2`、`min(class_counts)<2`、`cv_folds > min(class_counts)`、`pred_components > len(bio_samples)-1` 均 `ValueError` | 实读 `_fold_validation.py:1575-1584, 1638-1649` | 一致 |
| 资格判定 `_subject_permutation_eligibility` 五种返回 | 实读 `:232-256`；复测 `parallel→applicable/subject_block`、`crossover→applicable/within_subject`、每 subject 单标签且重复数相同→`applicable/subject_block`、重复数不全相同→`not_applicable`、`declared=False→blocked` | 一致 |
| **「同组每人 2 次重复」被判 `applicable/subject_block` 并真的改标签** | 复测 `verify_doc_probe2.py`：8 样本 4 受试者（`s1,s2→u1` …）、y 各为 A/B，400 个 seed 中 **333 个改动标签**（`within_subject_all_same_group_after_permutation=true`：改动均发生在受试者之间、单个受试者的两个样本仍同组） | 报告记 218/400（其构造不同）→ **同结论**；本轮记 333/400 |
| `subject_permutation_exchangeable=False`（默认）→ 所有置换行 `status="blocked"`、`Q2_global=NaN`、`pQ2=None`、`n_permutations_valid=0`，调用仍返回成功 | 实读 `:1703-1710`、`:1716-1718`、`:1740-1745`；报告以探针实测 | 一致 |
| 置换不完整（有效次数 < 请求次数）时不给 p 值；`pQ2=(1+#(perm>=obs))/(n_done+1)`，最小可达 `1/(n+1)` | 实读 `:1744-1749` | 一致 |
| `_stratified_folds` 对 `n_folds > 类样本数` 不报错；`_subject_folds` 按「含该类的独立 subject 数」硬拒（本轮复测：3 折、每类 1 个 subject → `ValueError: 每组至少需要 3 个独立 subject…`） | 复测 `verify_doc_probe.py`（`stratified_folds_k9` 返回折叠号列表不报错；`subject_folds_two_subjects_k3` 报错） | 一致 |
| `component_selection="fixed"` 无嵌套（审计行 `nesting=none (fixed capacity)`），只有 `"cv"` 才嵌套 | 实读 `:1858-1861` 审计行生成 | 一致 |
| 审计行原文：`Q2_outer_global=1 - PRESS/SST(globally centred one-hot over all biological samples)`、`Q2_outer_trainmean=1 - sum(PRESS_f)/sum(PRESS_baseline_f)`、`native_ropls_Q2(cum)=…never used as the outer Q2`、`final_model=…outer VIPs are NOT averaged into the final VIP`、`conditional_raw_dictionary=…not a claim of raw full-chain or new-cohort independence`、`qc_correction=not refit inside the folds` | 实读 `:1850-1885` | 一致（`SKILL.md` §3.4/§3.5 引用其要点） |
| 置换折类别空间随折变化（`present <- sort(unique(g))` → `model.matrix(~ factor(g, levels=present) - 1)`） | 实读 `:428-433` | 一致 |
| 失败阶段 7 个 `stage` 取值 | 实读 `:1430-1450` 及 `failures[]` 构造 | 一致 |
| `plsda_fold.py` 门禁：`metadata_csv` 不存在→`FileNotFoundError`；`group_column != "Group"`→`ValueError`；`time_column` 无 `subject_column`→`ValueError`；`output_dir` 非目录→`FileNotFoundError`；`plsda_validation_module_audit.json` 已存在→`FileExistsError`；写审计 JSON 用 `"x"` 模式 | 实读 `plsda_fold.py:30-68, 106-116` | 一致 |
| `time_column` 不传入生产者（生产者签名无该形参）——只是设计审计记录与完整性校验 | `inspect.signature` 实读（无 `time_column`）；实读 `plsda_fold.py:70-79` 调用只传 `subject_column`/`subject_permutation_exchangeable` | 一致 |
| 折分配 = `numpy.random.default_rng(seed)` 确定性轮转；每折一个 rng；置换种子 `seed*100003+index` | 实读 `_ropls.py:262-331`、`_fold_validation.py:1713-1718` | 一致 |

## 1. 归属划分（写手册时的身份基准）

| 层 | 归属 |
|---|---|
| `ropls::opls(x, y, orthoI=0, …)` 的 PLS/PLS2 算法、`predict()` 预测 API 语义、`getVipVn()` 的 VIP 定义、`crossvalI`/`permI`/`scaleC`/`predI` 的官方语义、`summaryDF` 的 `R2X/R2Y/Q2(cum)` | **上游官方软件 R/ropls**（`[官方]`）；官方语义共享段由 `statistics_supervised_pls_da` 主责 |
| 3×2 嵌套折协议、`fixed`/`cv` 语义、内层按最大 out-of-fold Q2 选 H、`Q2_outer_global`/`Q2_outer_trainmean` 两个分母、`pQ2` 计数公式、置换重跑全协议、VIP 稳定性、折数三道门禁、`subject` 折与 `subject_permutation_exchangeable` 资格门禁、`declared_design`/`split_unit`、设计审计 JSON、持久 R worker（每批 fresh env） | **MOA 自有协议**（`[本地]`）；**不得**标为 ropls 官方功能 |
| `scikit-learn KNNImputer` + 本地过滤/角色逻辑（step6 所有者）、`numpy`（RNG/平方和）、`pandas` | 底层组件 |
| `Q2`/`DQ²`/`NMC`/`AUROC` 的定义与置换零假设 | **方法论文**（Szymańska 2012 / Westerhuis 2008） |
| 「嵌套 CV ⇒ 几乎无偏」的方法学论证 | **方法论文** Varma & Simon 2006（本入口为首个引用该文的 MOA 手册） |

## 2. `[官方]` 来源（访问日期 2026-12-18；明细见 `online/`）

| # | 条目 | URL / 版本 | 定位到的内容 |
|---|---|---|---|
| S1 | Bioconductor **ropls** 包页（release） | <https://bioconductor.org/packages/release/bioc/html/ropls.html>（`Version 1.46.0`；License CeCILL；`Author/Maintainer Etienne A. Thevenot`；安装需 `R version 4.6`） | 包元数据、许可、文档入口 |
| S2 | Bioconductor **ropls** 3.20 归档页 | <https://bioconductor.org/packages/3.20/bioc/html/ropls.html> | 钉住「本机安装 1.38.0 = 官方 3.20 装箱版」 |
| S3 | **ropls Reference Manual**（1.46.0） | <https://bioconductor.org/packages/release/bioc/manuals/ropls/man/ropls.pdf>（本地 `online/bioc_ropls_refman_release.pdf`/`.txt`） | `opls` 全部 Arguments：`predI=NA`、`orthoI=0`（「when set to 0 [default], PLS will be performed」）、`algoC=c("default","nipals","svd")[1]`、**`crossvalI=7`**（「The number of samples (rows of 'x') must be at least >= crossvalI」）、`log10L=FALSE`、`permI=20`、`scaleC=c("none","center","pareto","standard")[4]`、`subset=NULL`、`plotSubC=NA`、`fig.pdfC`、`info.txtC`；`predict,opls-method` 的 Value（vec/factor/matrix） |
| S4 | **ropls vignette**（1.46.0） | <https://bioconductor.org/packages/release/bioc/vignettes/ropls/inst/doc/ropls-vignette.html> | §4.3 的 `predI=NA` 自动定阶与 `Q2Y_perm`/`permI`（默认 20，「可增到 1000 做 0.05 水平判断」）；§4.4 的 **`subset="odd"` 单次 50/50 划分 + `predict()`**（⇒ 官方无 K 折/分层/嵌套）；§5.3.2「**The multiclass PLS-DA results from ropls are therefore indicative only, and we recommend to set an external procedure where each column of the matrix is modeled separately … and the resulting probabilities are aggregated**」；§5.3.1 二类 factor 路径会 center + unit-variance scale，并警示不平衡类别偏倚（建议 resampling） |
| S5 | **ropls NEWS** | <https://bioconductor.org/packages/release/bioc/news/ropls/NEWS> | 最高条目 `1.37.6`；`predict` 多响应列名变更（1.13.2）、`newdata` 接受 data frame/matrix（1.7.2）；参数改名史 `crossvalN→crossvalI` 等 |
| S6 | 本机 ropls **1.38.0** 的 `opls` 形参（只读查询） | `Rscript -e 'args(ropls::opls)'`（`<conda_env>/moa/bin/Rscript`，R 4.4.3） | 形参默认与 S3 **逐字一致**；`names(formals(ropls::opls))` 无任何折划分参数（只有 `subset`） |
| S7 | R 官方 `sample` / `split` / `Random` | <https://stat.ethz.ch/R-manual/R-devel/library/base/html/sample.html> 等 | 仅核对：本地划分**不使用** R 抽样（全部在 Python），故这两页不作为本地实现依据；记录 `sample(k)`→`1:k` 陷阱与 `sample.kind` 自 R 3.6.0 起的默认变化 |

## 3. `[论文]` 来源

| # | 题名 | 作者/年 | DOI / 出处 | 定位与用法 |
|---|---|---|---|---|
| P1 | *Double-check: validation of diagnostic statistics for PLS-DA models in metabolomics studies* | Szymańska E, Saccenti E, Smilde AK, Westerhuis JA；2011 在线 / 2012 卷期 | 10.1007/s11306-011-0330-3；*Metabolomics* 8(S1):3-16；<https://pmc.ncbi.nlm.nih.gov/articles/PMC3337399/> | 双交叉验证 CV2=8/CV1=7、M=30/20 次重复、2000–3000 次置换、MATLAB 2010a 自编程序——**论文实验设置，不是本入口默认**（本地默认 3/2/123、`n_permutations=0`） |
| P2 | *Analysis of the Human Adult Urinary Metabolome Variations …* | Thévenot EA, et al. 2015 | 10.1021/acs.jproteome.5b00354；*J Proteome Res* 14(8):3322-3335 | ropls 官方引用文献（Bioconductor 页的 `URL:` 字段即此 DOI） |
| P3 | *Assessment of PLSDA cross validation* | Westerhuis JA, et al. 2008 | 10.1007/s11306-007-0099-6；*Metabolomics* 4(1):81-89 | PLS-DA 交叉验证的评估；置换零假设「no difference among groups that are randomly formed」 |
| P4 | *Discriminant Q² (DQ²) for improved discrimination in PLSDA models* | Westerhuis JA, et al. 2008 | 10.1007/s11306-008-0126-2；*Metabolomics* 4(4):293-296 | DQ² 定义（本入口**未实现** DQ²） |
| P5 | *Bias in error estimation when using cross-validation for model selection* | Varma S, Simon R. 2006 | 10.1186/1471-2105-7-91；*BMC Bioinformatics* 7:91；<https://pmc.ncbi.nlm.nih.gov/articles/PMC1397873/> | 原文定位（本轮实读）：`using CV to compute an error estimate for a classifier that has itself been tuned using CV gives a significantly biased estimate of the true error. Proper use of CV … requires that all steps of the algorithm, including classifier parameter tuning, be repeated in each CV loop. A nested CV procedure provides an almost unbiased estimate of the true error.`；「nested CV where an inner CV loop is used to perform the tuning of the parameters while an outer CV is used to compute an estimate of the error」——**既有技能与 14 号报告都没有本条目**，本入口为其主责 |

**既有技能 `skills/software-params/plsda/szymanska-2012-plsda/` 的旧摘录三条**（最多 6 个 LV、按 NMC/AUROC 常选 4–6 个、
10000 次置换）：本轮**未在 PMC 全文定位到**对应句子 → `SKILL.md` 不加为事实、不当默认，只在 §4 标 `[未核实]`。

## 4. `[本地]` 逐条定位 + 本轮探针记录

| 事实 | 定位 |
|---|---|
| 注册与 9 参数包装、反重复校验、`resolve_run_dir` | `src/mcp_server/registrations/statistics.py:408-448`（`408` 装饰器、`415` 函数、`426` resolve、`428-434` 校验、`435` 导入、`437` 调用、`448` payload）；注册清单 `:581` |
| 适配器门禁与设计审计 | `src/tools/statistics/validation/plsda_fold.py:30-68, 81-116` |
| 唯一实现 | `src/tools/statistics/validation/_fold_validation.py`（1950 行）：`run_fold_preprocessing_validation:1537`、`_fold_validation.py:232-256` 资格判定、`:259+` `_permute_subject_labels`、`:1643-1649` 折数/成分门禁、`:1700-1749` 置换与 pQ2、`:1850-1885` 审计行 |
| 折划分子函数 | `src/tools/statistics/supervised/_ropls.py:262-331` |
| 合约与 `**parameters` 排除 | `src/tool_catalog.py:206-222`（`VAR_KEYWORD` 排除）、`:225-284`（`producer_parameter_contracts`） |
| 目录条目 | `src/tool_catalog.json`（本入口：`limitations` 仅 2 条、`required_parameters=["output_dir","metadata_csv"]`、`backend="R/ropls; reuses src.tools.statistics.validation._fold_validation fold implementation"`） |
| 「无独立 MCP 端点」 | `src/mcp_server/registrations/README.md:19-20`；`validation/README.md`（`assess_subject_permutation_eligibility`/`require_permutation_eligibility` 未注册为 MCP 工具） |

**本轮探针输出（可复算，`verify_doc_probe.py` / `verify_doc_probe2.py`）**
- 合约 5 键 ∩ 8 显式字段 = 全部 5 键；`accepts_extra_parameters=true`。
- 资格：`parallel`（4 受试者 A/A/B/B）→ `applicable/subject_block`；`crossover`（A/B/B/A）→ `applicable/within_subject`；
  `longitudinal_same_group`（4 受试者各 2 样本、同组）→ `applicable/subject_block`；`longitudinal_mixed` → `applicable/subject_block`；
  `declared=False` → `blocked/none`。
- **每组 2 次重复、同组**：400 个 seed 中 **333 个改动标签**；改动是「整受试者的组标签在受试者之间互换」，
  单受试者内部两个样本仍同组（`within_subject_all_same_group_after_permutation=true`）。
- `_stratified_folds(labels=AAA BBB, n_folds=9)` 不报错（返回折叠号列表）；`_subject_folds` 3 折/每类 1 个 subject → `ValueError`。

## 5. 逐条未核实项与原因

1. **真实 R/ropls 折批运行**（`_R_FOLD_TEMPLATE` one-shot 与 `_PersistentRRunner` 两条路径的失败呈现、耗时、实际产物）：
   授权边界禁止执行真实统计程序，本轮只读源码 + 官方 API 对照。**不得**写成「已验证在本机 1.38.0 下跑通」。
2. **`quit(status=20)` 之后 MCP 层给 B 的实际报错文案**：同上（未观测）。
3. **`preprocessing_config` 各键默认与 02 模块是否逐键一致**：本入口只透传，未逐键比 02 手册；
   其中 `imputation.py` 的 `intensity_filter` 默认 `True` 与 02 侧某入口写死 `False` 可能不一致（已登记待确认，非本轮改动）。
4. **既有技能旧摘录三条**（6 个 LV / 4–6 个 LV / 10000 次置换）：PMC 全文未定位到，**不得当默认**。
5. **ropls 1.38.0 ↔ 1.46.0 的实现层差异**：只比对了文档/usage/arguments 与 `predict` 语义（NEWS 最高 1.37.6），未比源码。
6. **真实数据上折数越限的空折发生率**：只有函数级边界实测，未跑真实分析。
7. **台账文件本身未读**：本轮按任务声明未直接读 `<ledger_root>/`；论文侧（P1 的 8/7 折背景）已由 PMC 全文复核。

## 6. 与调查报告 / 复核记录的一致性

- 报告与复核记录的**核心结论全部复现**：9 个外层参数、5 个合约键与显式字段全重名故不可经 `parameters` 传、
  19 个 kwargs 不在合约里、`subject_permutation_exchangeable=False` 静默不置换、`fixed` 无嵌套、三道折数门禁、
  `scale_method` 拒绝 `uv`、`preprocessing_input_dir` 必须插补前、多分类 indicative only、ropls 无折划分、
  既有技能三条旧摘录未核实。
- **数值差异一处（同一结论）**：本轮「每组 2 次重复、同组」在 400 个 seed 中 **333 个改标签**，
  报告记 **218 个**——来自不同构造（本轮为 4 受试者 × 2 样本、y=A/B，报告为其探针构造）；
  `SKILL.md` 只写结论「相同重复数会被判 `applicable` 且确实改标签，跨受试者置换被无告警放行」，不写死单一数字。
- **报告首起结论的一条修正性说明**：`verify_doc_probe.py` 用**系统 Python 3.9.16** 调
  `producer_parameter_contracts` 会 `TypeError: signature() got an unexpected keyword argument 'eval_str'`；
  该参数自 Python 3.10 才有 → 该调用须用项目环境 Python **3.11.18**（报告用的是 3.11，结论成立）。此属环境事实，非本入口缺陷。
- 目录侧已登记但未改的不一致（沿用复核记录）：`tool_catalog.json` 本入口 `limitations` 仅 2 条（缺 `group_column` 只认 `"Group"`、
  插补前矩阵要求、折数门禁、`scale_method` 无 `uv`、`fixed` 无嵌套、多分类官方限制、置换门禁语义等）；
  `backend` 文案现指向唯一实现 `src.tools.statistics.validation._fold_validation`；旧顶层导入路径已退役。
