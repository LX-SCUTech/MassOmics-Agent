# evidence — `statistics_supervised_opls_da`（人工查证附录，B 不读本文件）

> **2026-12-24 实现变更**　以下相对路径均从 `src/tools/statistics/` 起算。正式调用为 `supervised/opls_da.py::run_opls_da` → `supervised/opls_da.py::run_ropls_oplsda`。R 负责拟合和诊断，`differential/_stats.py` 计算差异结果。默认 legacy 延续模型标度矩阵上的 Welch 检验。
> 下文保留迁移前的查证记录。历史路径、行号、参数行为及探针结果仅说明当时版本，当前契约见同目录 `SKILL.md`。

> 本文件是 `SKILL.md` 的来源题录、逐行定位与未核实原因附录。**B 不读它**（`load_skill_for_tool` 只读
> `SKILL.md`）。编写日期：2026-12-18（北京时间）。本轮只读核查：未修改任何代码/配置/测试/schema，未提交 Git，
> 未调用真实模型 API，未执行真实分析程序（仅只读 `Rscript -e` 元数据查询）。报告底稿：
> `…/outputspace/20261218_111029_634698/reports/15_statistics_supervised_opls_da.md`（523 行，主代理已复核）；
> 取证目录：`…/scripts/statistics_supervised_opls_da/`（含 `ONLINE_LOG.md`、`producer_parameter_contracts.json`、
> `catalog_entry.json`、`registration_snapshot.json`、`online/`、`ropls_local/`）。

## 1. 四类来源逐条标注

### [官方] 上游官方文档 / 官方源码

| # | 来源 | 版本自报 | URL / 本机定位 | 核到的原文要点 |
|---|---|---|---|---|
| O1 | Bioconductor **ropls** 包页（release） | `1.46.0`（Release 3.24） | <https://bioconductor.org/packages/release/bioc/html/ropls.html>；本地 `online/bioc_release_ropls.html` | 包名/版本/依赖/`URL: https://doi.org/10.1021/acs.jproteome.5b00354`；Citation 形如 "ropls … R package version 1.46.0"；License CeCILL |
| O2 | ropls **Reference Manual**（PDF，官方手册） | `1.46.0`，Date/Publication **2026-12-16**（PDF 首页日期 December 17, 2026；`git_branch RELEASE_3_24`，`git_last_commit 8050e65` 2026-11-23） | <https://bioconductor.org/packages/release/bioc/manuals/ropls/man/ropls.pdf>；转出文本 `online/ropls_manual.txt`（2445 行） | **`opls` Usage**：`predI = NA, orthoI = 0, algoC = c("default","nipals","svd")[1], crossvalI = 7, log10L = FALSE, permI = 20, scaleC = c("none","center","pareto","standard")[4], subset = NULL, plotSubC = NA, fig.pdfC = c("none","interactive","myfile.pdf")[2], info.txtC = c("none","interactive","myfile.txt")[2]`；**Arguments**：`orthoI`「when set to 0 [default], **PLS** will be performed; otherwise **OPLS** will be performed」、`NA` = CV 自动选（「a maximum of 9 orthogonal components」）；`predI`「for OPLS, predI is (automatically) set to 1」；`crossvalI`「default is 7」+「**The number of samples (rows of 'x') must be at least >= crossvalI**」；`log10L`「Zeros are set to 1 prior to transformation」；`permI`「default is 20 for single response models (without train/test partition), and 0 otherwise」；`scaleC` 四档与 `[4]` = `standard`；**Value**：`vipVn`「OPLS(-DA): Numerical vector of Variable Importance for **Prediction** (VIP4,p from Galindo-Prieto et al, 2014)」、`orthoVipVn`「OPLS(-DA): … Variable Importance for **Orthogonal** Modeling (VIP4,o from Galindo-Prieto et al, 2014)」、`summaryDF`、`xMeanVn`/`xSdVn`、`xZeroVarVi`「variance < 2.22e-16 … excluded from 'x'」；`getVipVn(object, orthoL = FALSE)`「Logical: Should the orthogonal VIP be returned (default is FALSE and the predictive VIP is returned)」、References 点名 Galindo-Prieto 2014 |
| O3 | ropls **官方 vignette**（HTML） | release 3.24 对应 1.46.0 | <https://bioconductor.org/packages/release/bioc/vignettes/ropls/inst/doc/ropls-vignette.html>（8.56 MB）；本地 `online/ropls-vignette.html` | **§5.1 Overfitting**：「… when the number of features exceeds the number of observations. It is therefore **essential to check that the Q2Y value of the model is significant by random permutation of the labels**」；**§5.2 VIP from OPLS models**：「The classical VIP metric **is not useful** for OPLS modeling of a single response」+ 两条理由（VIP 值不随正交分量数变；VIP 是单变量口径）+ 数学关系 `VIP_j = sqrt(m) × |w_j|`、`w` 与正交分量数无关、单响应下 `w` 正比于 `X'y`；「still have the mean of `VIP_pred²` (and of `VIP_ortho²`) which, each, equals 1」；图 6 图注把**竖线/横线分别标为单变量与多变量阈值 `p=0.05` 与 `VIP=1`**（图示惯例）；**§5.3.1 Two classes**：两类编码 `∈{0,1}` 后中心化 + 单位方差缩放；「when the sizes of the 2 classes are **unbalanced**, a bias is introduced in the computation of the decision rule, which penalizes the class with the highest size」（引 Brereton & Lloyd 2014），需**外部**重采样程序；**§5.3.2 Multiclass**：「The multiclass PLS-DA results from ropls are therefore **indicative only**」+ 建议逐列建模再聚合（引 Bylesjö 2006） |
| O4 | 本机 ropls **1.38.0** 包内官方帮助/Rd + `formals` | `1.38.0`（Bioconductor 3.20，`Date/Publication 2024-10-29`，`git_branch RELEASE_3_20`）；R 4.4.3 (2025-02-28) | `<conda_env>/moa/lib/R/library/ropls`；导出件 `ropls_local/opls_help.txt`（411 行）、`opls_formals.txt`、`ropls_DESCRIPTION.txt`、`ropls_NEWS.txt`、`ropls_CITATION.txt`、`runtime_info.txt`；本轮只读 `Rscript -e 'formals(ropls::opls)'` = `orthoI=0, predI=NA, permI=20, crossvalI=7, scaleC=c(…)[4], log10L=FALSE`（ropls 1.38.0） | 与 O2 的 Usage/Value **逐字一致**（`vipVn`=VIP4,p、`orthoVipVn`=VIP4,o、`xZeroVarVi`、`summaryDF`） |
| O5 | 本机安装包**方法体**（`deparse`，只读） | 1.38.0 | `ropls_local/opls_matrix_method_body.R`（324 行）、`ropls_local/coreF_body.R`（956 行） | `opls` matrix 方法体：`if ((is.na(orthoI) \|\| orthoI > 0) && is.null(yMCN)) stop("'y' response cannot be NULL for OPLS(-DA) modeling")`；`ncol(yMCN) > 1` → `stop("OPLS regression only available for a single 'y' response")`；`mode=="character" && length(unique)>2` → `stop("OPLS-DA only available for binary classification (use PLS-DA for multiple classes)")`；`if (is.na(predI) \|\| predI > 1) { predI <- 1; warning("OPLS: number of predictive components ('predI' argument) set to 1") }`；`(predI + orthoI) > min(dim(xMN))` → `stop("The sum of 'predI' (…) and 'orthoI' (…) exceeds the minimum dimension of the 'x' data matrix (…)")`；`crossvalI > nrow(x)` → `stop("'crossvalI' must be less than the row number of 'x'")`；`crossvalI > length(subsetVi)` → `stop("'crossvalI' must be less than the number of samples in the subset")`；零方差列（`var < epsN`）被删并 warning；`permMN[1,] <- summaryDF`，其后 `permI` 行，`pR2Y = (1 + #{permMN[-1,"R2Y(cum)"] >= permMN[1,"R2Y(cum)"]}) / (nrow(permMN)-1)`（`pQ2` 同式），置换模型复用 `summaryDF[,"ort"]`/`[,"pre"]`、`crossvalI`、`subsetVi`；`.coreF` 的 `orthoI=NA` 自动选 `min(10, dim) - 1`；`scaleC=="none"` 分支 `xMeanVn <- 0`、`xSdVn <- 1` |
| O7 | **约束判据的边界语义复核**（整改项 2 新增；只读 `selectMethod` + 极小合成矩阵报错级探针） | 1.38.0 / R 4.4.3 | 探针：`…/outputspace/20261218_174950_962143/scripts/probe_opls_crossvali_boundary.R` + 同名 `.out`；方法体定位同 O5 | **完整证据链见 §6**。结论：`crossvalI` 判据为 **`crossvalI > nrow(x)`（`>`，非 `>=`）**，故 **n = crossvalI 合法**；`formals()$crossvalI = 7` ⇒ **不传 `crossvalI` 时 n ≥ 7 才通过（n=7 可跑，n ≤ 6 报错）**；`(predI+orthoI) > min(dim)` ⇒ 本地 `predI=1`+缺省 `orthoI=1` 时 **`min(nrow,ncol) < 2` 才失败**；ropls **无** `crossvalI` 自动下调/取整分支 |
| O6 | **历史 NAMESPACE/帮助中未核部分** —— 见 §3「未核实」 | — | — | `plot.opls` 的 `typeVc` 枚举（本地脚本注释称官方枚举中无 `s-plot`/`hotelling`，官方离群诊断为 score/orthogonal distances）本轮**只从本地注释读到、未回 O2/O3 逐字核对** |

### [本地] MOA 实现契约（本轮实读）

- 注册包装 `src/mcp_server/registrations/statistics.py:383-406`：`@mcp.tool(name="statistics_supervised_opls_da",
  description="… 03 OPLS-DA：调用真实 R/ropls OPLS-DA 适配器；只接受两组、固定矩阵和固定预测分量。不提供折内验证，
  也不接受 Python 近似模型。…")`；函数签名 `(input_dir, output_dir, metadata_csv=None, parameters=None)`；
  `resolve_run_dir(output_dir)`（`:396`）；重复 `input_dir`/`output_dir`/`metadata_csv` → `ValueError`（`:397-399`）；
  转发 `run_opls_da(…, **options)`（`:400-406`），包装层**不做参数白名单**。
- 适配器 `src/tools/statistics/supervised/opls_da.py`（124 行）：`METHOD="oplsda"`、`METHOD_IDENTITY="OPLS-DA
  (ropls::opls predI=1, orthoI>=1; two classes)"`、`BACKEND_IDENTITY="R/ropls"`、
  `EXISTING_IMPLEMENTATION` 的现行取值见 `supervised/opls_da.py`。
  `FORWARDED_PARAMETERS` 24 个字符串字面量（`:41-47`，含 3 个外层路径名）；`SUPPORTED_VALIDATION_SCOPES=("fixed_matrix",)`
  （`:48`）；`LIMITATIONS` 4 条（`:49-54`，含「nativeQ2/R2Y come from ropls summaryDF and are not an independent
  estimate」）；签名 `run_opls_da(input_dir, output_dir, metadata_csv=None, *, use_fc_threshold, contrast_id="",
  validation_scope="fixed_matrix", component_selection="fixed", preprocessing_config=None,
  preprocessing_input_dir=None, allow_python_fallback=False, **parameters)`（`:57-63`）；`os.makedirs(output_dir,
  exist_ok=True)`（`:65`）；七条拒绝分支（`:82-107`，每条先 `reject()` 写 `status="rejected"` 审计再 `ValueError`）；
  `write_adapter_audit(…, status="planned")`（`:110`）后交给 `forward(output_dir, audit, call)` 执行固定矩阵拟合。
- 适配器框架 `src/tools/statistics/supervised/_adapter.py`：`ANSWER_FILE="statistics_supervised_adapter.json"`
  （`:10`）；`forward()`（`:72-105`）捕获异常 → `status="backend_error"` 后**原样重抛**；核对 `backend` 声明、
  `ropls_plsda.log`/`ropls_runtime_info.txt` 证据、`commercial_software` 不得为真，冲突 → `status="unverified"` +
  `RuntimeError("supervised adapter cannot confirm the requested method identity: …")`。
- 参数契约 `src/tool_catalog.producer_parameter_contracts`（`src/tool_catalog.py:225-284`，`supervised` 走特判：
  取适配器 `FORWARDED_PARAMETERS` 与生产者真实签名的交集再并入适配器形参）→ 本轮实测 `scripts/
  statistics_supervised_opls_da/producer_parameter_contracts.json`：**27 个嵌套键**、`reserved_parameters` 3 个
  （`input_dir`/`metadata_csv`/`output_dir`）、`accepts_extra_parameters=false`、`conditions.model_identity="oplsda"`；
  **唯一 `required: true` 的嵌套键是 `use_fc_threshold`**；`cv_folds` 的契约 `default = 3`。
- **第八批补修后的实现定位**。正式入口为 `supervised/opls_da.py::run_opls_da`。后端 `run_ropls_oplsda` 校验组别、分量、元数据、样本集合和有效秩，生成 `ropls_oplsda.R`。R 返回错误时由 `supervised/_ropls.py::_run_ropls_script` 报告失败。无备用估计器。
- `_matrix.py::_resolve_metadata_csv` 仅自动接受唯一候选。R 读取模型、元数据和附带 PCA 时按文本保留编号。
- `ropls 1.38.0` 的 matrix 方法对低于机器精度的列方差执行删列。为保留有效小量级特征，必要时后台统一换算全矩阵单位，倍数见 `method_audit.json` 的 `ropls_input_multiplier` 和 RDS 的 `moa_input_multiplier` 属性。
- `supervised/_ropls.py::_write_full_and_subset` 调用 `differential/_stats.py` 计算差异和显著性。启用 FC 时必须同时满足效应有限及幅度阈值。附带 PCA 采用 R `prcomp`。
- 能力检查 `src/tool_capabilities.py`：`_SIMCA`（`:55-84`）含 `opls_cross_validation: "cv_folds is passed unchanged
  to ropls crossvalI; integer >=2 and less than the pair's biological sample count"`（`:61`）、
  `auto_resolution: "ortho_components=0 resolves to plsda; …"`（`:70`）、`oplsda` 子块（`biological_groups: 2`,
  `pred_components: 1`, `component_selection: fixed`, `max_components: None`, `validation_scope: fixed_matrix`,
  `group_mapping: None`）；`statistical_capability_issues` 的 oplsda 分支（`:899-913`）：逐键比对默认值、
  `ortho_components` 必须正整数或 None、禁 `one_way_anova`；`select_comparison_groups`（`:219-231`：恰两个相异原始
  生物组标签，过滤 `bk`/`qc`）；`resolve_statistical_model`（`:234-243`：非 `auto` 直接返回 `model_type`。
- 目录：`src/tool_catalog.json` 本入口条目（`keyword=statistics_supervised_opls_da`、`module=03_statistics`、
  `submodule=supervised`、`entry_kind=module_method`、`implementation_status=requires_external_runtime`、
  `requires_external_runtime=true`、`aliases=["OPLS-DA"]`、`mcp_tools=["statistics_supervised_opls_da"]`、
  `module_methods.*=\{callable: run_opls_da, file: src/tools/statistics/supervised/opls_da.py\}`、
  `backend="R/ropls OPLS-DA adapter"`、`required_parameters=["input_dir","output_dir"]`、`limitations` **3 条**——
  **缺「nativeQ2/R2Y 不是独立估计」这条**（适配器 `LIMITATIONS` 有 4 条））。
- 其他：`src/module_handoff.py:58-59`（`submodule == "supervised"` 时 executor 额外拥有
  `group_mapping`/`comparison_groups`/`contrast_id`/`supervised_scope`）；`src/executor.py:92,936-941`
  （本入口在多组时走 `_execute_supervised_invocations`：按 `agent_b/invocations.py::planned_invocations` 的**组对**
  逐对调用，子目录名 = `contrast_id`，`inner["contrast_id"]` 与 `inner["comparison_groups"]` 自动注入 →
  **B 不需要自己算 `contrast_id`/组对**；`plan/schema.py:143-149` `SupervisedScope.opls_da_mode` 默认
  `"all_pairs"`）；`src/plot_contract.py` 的 `_CURRENT_SUPERVISED_MODELS` 与 `supervised_permutation_schema` 用于区分监督模型及置换结果；`src/tools/statistics/differential/feature_selection.py:175-205`
  （下游 `vip_input_dir` 要求 `statistics_supervised_adapter.json` `status=="ok"` + `method_audit.json` +
  `statistics_input` view，并读 `statistical_analysis_simca_result.csv` 的**全量** VIP 表）；
  `src/tools/statistics/supervised/README.md`（「适配器做什么、不做什么」与四条方法限制原话）；
  `tests/test_b_mcp_exposure.py:47`（本入口 schema 哈希被钉住 → **不得改 description/schema**）。

### [论文] 方法论文题录（Crossref 本轮逐条核对，访问 2026-12-18）

| # | 题名 | 作者 | 年 | DOI | 与本入口的关系 |
|---|---|---|---|---|---|
| P1 | Analysis of the Human Adult Urinary Metabolome Variations with Age, Body Mass Index, and Gender by Implementing a Comprehensive Workflow for Univariate and OPLS Statistical Analyses | Thévenot EA, Roux A, Xu Y, Ezan E, Junot C | 2015 | **10.1021/acs.jproteome.5b00354** | **ropls 包自身官方引用**（O1 `URL:` 即此 DOI）；OPLS 工作流与 VIP 关系 |
| P2 | Orthogonal projections to latent structures (O-PLS) | Trygg J, Wold S | 2002 | **10.1002/cem.695** | OPLS 原始方法论文（官方 vignette 引） |
| P3 | OPLS discriminant analysis: combining the strengths of PLS-DA and SIMCA classification | Bylesjö M, Rantalainen M, Cloarec O, Nicholson JK, Holmes E, Trygg J | 2006 | **10.1002/cem.1006** | OPLS-DA 原始方法论文；vignette §5.3.2 多类建议逐列建模再聚合时引它 |
| P4 | Variable influence on projection (VIP) for orthogonal projections to latent structures (OPLS) | Galindo-Prieto B, Eriksson L, Trygg J | 2014 | **10.1002/cem.2627** | **`vipVn`=VIP4,p、`orthoVipVn`=VIP4,o 的官方出处**（O2 `getVipVn` References 点名） |
| P5 | Double-check: validation of diagnostic statistics for PLS-DA models in metabolomics studies | Szymańska E, Saccenti E, Smilde AK, Westerhuis JA | 2012（online 2011-07-08） | **10.1007/s11306-011-0330-3** | 背景：置换检验/诊断统计量（本入口不实现其双 CV 方法） |
| P6 | Partial least squares discriminant analysis: taking the magic away | Brereton RG, Lloyd GR | 2014 | **10.1002/cem.2609** | 背景：vignette §5.3.1/§5.3.2 引它说明两类不平衡偏倚 |

**论文实验设置 ≠ 官方建议 ≠ 本入口默认**：P1 的尿样数据用 `log10` 变换；本地 `transform_method` 默认 `log2p1`。
官方面包手册的默认是 `crossvalI=7`、`permI=20`、`scaleC="standard"`、`orthoI=0`；本地是 `cv_folds`（默认不生效）、
`n_permutations=100`、`scaleC="none"` + 外部 autoscale、`orthoI=1`。三套互不代替，也**不构成对新任务的推荐**。

## 2. 定位索引（本轮逐条读回）

本地代码按 §1 标明的函数定位。旧运行记录的行号仅适用于当时的版本。
联网取证件清单与失败请求（`ropls-vignette.pdf` 404、Crossref 包 DOI 404、本会话 `web_search` 鉴权失败未使用）见
`scripts/statistics_supervised_opls_da/ONLINE_LOG.md`。

## 3. 未核实（逐条原因，与 `SKILL.md` §4 一一对应）

U1. **ropls 1.39–1.46 的 NEWS/变更清单**：本机只有 1.38.0 包内 `NEWS.txt`（最新条目 1.37.6/1.37.4/1.37.2/1.35.4，
942 行）；1.46.0 的 NEWS 本轮**未抓取**。能确证的只是 `opls()` 形参默认值在 1.38.0（本机 `formals()`）与 1.46.0
（O2）**逐字一致**；1.38→1.46 之间是否有内部行为变化**未核实**（原因：未取得该 NEWS；且纪律禁止跑真实拟合）。
U2. **`@summaryDF`/`@suppLs[["permMN"]]`/`@vipVn` 列名在 1.46.0 上的兼容性**：本地脚本逐字按
`"R2X(cum)"/"R2Y(cum)"/"Q2(cum)"/"pR2Y"/"pQ2"` 取列、按 `permMN` 8 列（`perm_i` + 7 列）写 CSV；这些列名只在
**本机 1.38.0** 实测过。未在 1.46.0 实跑复核（原因：纪律禁止对
真实数据执行 `opls()` 拟合）。
U3. **`10.18129/B9.bioc.ropls` 的 Crossref 题录**：Crossref 返回 404（Bioconductor 包 DOI 不在 Crossref 注册）。
该 DOI 与「R package version 1.46.0」取自 O1 包页文本，**未用 Crossref 独立核对**；`citation("ropls")` 返回的期刊
DOI（P1）已 Crossref 核对 ✅。
U4. **官方 vignette 的 PDF 版**：`…/inst/doc/ropls-vignette.pdf` 返回 404，改取 HTML 版（1.46.0）。包内
`ropls-vignette.Rmd` 是 **1.38.0** 版本；两版正文未逐字对照（原因：只取得 HTML 一版）。
U5. **base R `prcomp`/`t.test`/`p.adjust` 的 R 官方手册页**：本入口确实调用这三者（同目录 PCA 视图、
单变量统计、BH 校正），但本轮**未**单独联网取 R 官方页面为证（原因：未取该三页）。
U6. **论文 P2（Trygg & Wold 2002）/P3（Bylesjö 2006）全文**：只取到 Crossref 题录，未下载全文；因此本手册对
「OPLS 数学设定」「OPLS-DA 判别规则细节」**不做论文级断言**，所有算法语义均引 O2/O3/O5（原因：未取全文）。
U7. **真实数据规模下 `permI=100` 的耗时与 `n_permutations` 的统计效力**：只读到官方对 `permI` 的文字说明
（O2/O3）与本地默认值，未实测（原因：纪律禁止执行真实拟合）。
U8. **本地注释引用的「ropls 事实清单」文档**（`step8_official_output_inventory.md`、`ropls 事实清单 §3.1/§4.1/§5.4`
等）：本轮项目内检索**未见**这些文档；不得把它们当独立来源（本手册一律回溯到 O1–O5）。
U9. **`plot.opls` 的 `typeVc` 官方枚举**：本地脚本注释称官方枚举中无 `s-plot`/`hotelling`、官方离群诊断为
score/orthogonal distances；本轮**只从本地注释读到，未回 O2/O3 逐字核对**
（原因：O2 的 `plot,opls-method` 段（`online/ropls_manual.txt:1529-1580`）未逐条比对）。
U10. **`R_B_SCRIPT`/`MOA_RLIB_B` 在本部署的实际取值**：本轮只读查询到本机 Rscript 与 conda 库解析结果，
未打印 `_resolve_r_libs` 的完整解析（原因：避免触发项目模块副作用）。
U11. **仓内 `tests/` 是否全部通过**：按授权边界本轮未运行 `tests/`（只读 `tests/test_b_mcp_exposure.py:47`
确认本入口 schema 哈希被钉住）。

## 4. 与调查报告（`reports/15_…md`）的一致性

**无不一致**。逐条复核结论：

- MCP 4 个外层参数、`parameters` 内 27 个嵌套键 → 本轮复读 `producer_parameter_contracts.json` 与注册签名
  一致 ✅（27 键里唯一 `required: true` 是 `use_fc_threshold`）。
- 关键默认值（`orthoI=0` 官方=PLS、`predI=NA`、`permI=20`、`crossvalI=7`、`scaleC="standard"`、`log10L=FALSE`）→
  本轮**再次只读实查** `Rscript -e 'formals(ropls::opls)'`：ropls **1.38.0** / R **4.4.3**，值与报告与主代理复核
  记录逐项一致 ✅。
- `scaleC` 写死 `"none"`、`log10L` 恒 FALSE、`permI=n_permutations`（默认 100）、**默认不传 `crossvalI`**
  → 仅为当时的查证记录。当前入口显式传入 `cv_folds`，默认 3。
- 无折内验证、无 Python 回退、多组拒绝（`opls_da.py:85-103` 四处 reject）→ 复读一致 ✅。
- `nativeQ2/R2Y` 来自 `summaryDF` 不是独立估计；catalog `limitations` 缺这条 → 复读 `opls_da.py:49-54` 与
  `src/tool_catalog.json` 一致 ✅。
- 本入口**无既有技能绑定**（`skills/` 无 `tools: [statistics_supervised_opls_da]`）；本文为新建手册 ✅。
- 三处**措辞细化**（非事实更正，均已写入手册）：
  1. 报告 §1.2 说「`FORWARDED_PARAMETERS` 为 23 个键的白名单（逐项列举即 24 个字符串字面量）」——本轮实数为
     **24 个字符串字面量**（含 3 个外层路径名），手册按「27 嵌套键 + 3 保留名」表述。
  2. 报告 §1.2 把 `_run_r_proc` 的误导文案写成「切到 Python 近似回退」；实测字符串为「切换到 Python 近似回退」，
     手册只描述**其具有误导性**并指出实际 `RuntimeError`。
  3. 报告 §5.1 引用的两条既有 skill（`lcms-statistics-validation`、`plsda/szymanska-2012-plsda`）都是
     `workflow_reference` 且不绑定本入口；手册**不把它们当官方来源**，仅按共享分工指向三份 `tool_documentation`
     手册（`statistics_supervised_pls_da`、`statistics_validation_plsda_fold`、`statistics_differential_selection`）。

## 5. 共享边界（写明指向，不复制）

| 共享事实 | 主责手册 |
|---|---|
| ropls 公共语义（`opls` 参数默认、`predict`、`getVipVn`、多分类 PLS2 indicative only） | `statistics_supervised_pls_da`（本文只引） |
| OPLS 专属段（`orthoI` 取值与影响、`predI` 自动=1、置换沿同容量、单响应）与 VIP 度量（VIP4,p/VIP4,o、经典 VIP 不适用） | **本文（`statistics_supervised_opls_da`）** |
| 嵌套 CV 方法学与折协议、验证范围口径 | `statistics_validation_plsda_fold` |
| 多重校正与阈值语义、`log2fc` 列产生条件、VIP 分支 | `statistics_differential_selection`（VIP 分支指向本文） |
| 02 侧输入矩阵/`feature_table` 来源契约 | `pre_statistics_general_pipeline` 等 02 手册 |

（本轮只写 `skills/official-tools/statistics_supervised_opls_da/SKILL.md` 与本文件，未改任何其他文件。）

## 6. 整改项 2：`crossvalI` / `nrow(x)` 边界语义复核（2026-12-18，本轮新增）

### 6.1 验收指出的问题

原 `SKILL.md`（改前第 59 行，§3 第 4 条）写：

> `crossvalI ≤ nrow(x)`（"The number of samples (rows of 'x') must be at least >= crossvalI"）。本地 `predI=1`、
> 缺省 `orthoI=1` ⇒ **样本数或特征数 < 2 直接失败；样本数 ≤ 7（不传 `crossvalI`）直接失败**。

其中「**样本数 ≤ 7 直接失败**」是**错的**（把边界值当成失败值）。本轮证实 **n = 7 通过**，失败区间是
**n ≤ 6**。同一错误表述也出现在改前行 35（`cv_folds` 行未写下限，但暗示 7 档生效）、行 56（§3 第 1 条）与
行 98（来源条目把 `crossvalI ≤ nrow(x)` 记成判据，易被读成「`≥` 才算合法」）。正文已四处一并改正。

### 6.2 源码定位（只读）

`ropls::opls` 是 S4 泛型，`deparse(body(ropls::opls))` 只有 1 行（`standardGeneric("opls")`），
**必须用 `selectMethod("opls", "matrix")` 取体**（本轮踩过这个坑：

```r
suppressMessages(library(ropls))
m <- selectMethod("opls", "matrix")
b <- deparse(body(m))          # 319 行
b[119]; b[120]                 # 两条约束
b[186]; b[187]                 # subset 分支的第三条
```

方法体中与本次整改直接相关的**原文行**（行号为 `deparse(body(m))` 的索引）：

| 行 | 原文（`deparse` 逐字，折行已并） |
|---|---|
| 104-107 | `if (!is.na(predI) && !is.na(orthoI) && ((predI + orthoI) > min(dim(xMN)))) stop("The sum of 'predI' (", predI, ") and 'orthoI' (", orthoI, ") exceeds the minimum dimension of the 'x' data matrix (", min(dim(xMN)), ")", call. = FALSE)` |
| **119-121** | **`if (crossvalI > nrow(xMN)) stop("'crossvalI' must be less than the row number of 'x'", call. = FALSE)`** |
| 186-188 | `if (crossvalI > length(subsetVi)) stop("'crossvalI' must be less than the number of samples in the subset", call. = FALSE)` |
| 99-103 | `if (is.na(orthoI) \|\| orthoI > 0) if (is.na(predI) \|\| predI > 1) { predI <- 1; warning("OPLS: number of predictive components ('predI' argument) set to 1", call. = FALSE) }` |

辅助函数 `.coreF`（`get(".coreF", envir=asNamespace("ropls"))`，`deparse` 954 行）**第 233 行**：

```r
cvfOutLs <- split(1:nrow(xMN), rep(1:crossvalI, length = nrow(xMN)))
```

**关键判读**：这是**唯一的**折叠构建式 —— 没有任何
`if (crossvalI > nrow(x)) crossvalI <- nrow(x)`、`min(crossvalI, n)`、`round()` 之类的**自动下调或取整**
分支（本轮对 matrix 方法体 319 行与 `.coreF` 954 行的 `crossvalI` 全部出现位置逐一检查：仅
方法体 119/120/186/187/214/255 与 `.coreF` 232/233/234/320/654/680 共十余处，全是**使用**而非**修正**）。
即：ropls 对 `crossvalI > nrow(x)` **只 stop、不自愈**；想让 n < 7 能跑必须由**调用方**显式传更小的 `crossvalI`。

**为什么判据用 `>`（而不是 `>=`）**：`split(1:n, rep(1:k, length=n))` 在 n ≥ k 时才恰好产生 k 个非空折；
判据的数学意义是「每折至少 1 个样本」。等价的官方文字表述见 O4/O7 的 Rd `opls.Rd` 第 170-172 行：

```
 crossvalI: Integer: number of cross-validation segments (default is 7);
            The number of samples (rows of 'x') must be at least >=
            crossvalI
```

Rd 与 Reference Manual（O2）同句：「The number of samples (rows of 'x') **must be at least >= crossvalI**」
—— **文字是 `>=`，与源码判据方向一致**（n = crossvalI 合法）；改前手册把它读成「`≤ 7` 必失败」是**误读**。

### 6.3 探针结论（报错级，未落盘任何项目文件）

探针脚本（只读、内存合成高斯矩阵、`n*p ≤ 200`、`info.txtC="none"`/`fig.pdfC="none"`/`permI=0`）：
`…/outputspace/20261218_174950_962143/scripts/probe_opls_crossvali_boundary.R`（输出同名 `.out`）。
`formals(ropls::opls)$crossvalI` = **7**（复核，ropls 1.38.0）。

| 组 | 情形 | 结果（原文照录） |
|---|---|---|
| A | n=1, p=20，不传 `crossvalI` | `ERROR: The sum of 'predI' (1) and 'orthoI' (1) exceeds the minimum dimension of the 'x' data matrix (1)` |
| A | n=2…6，p=20，不传 `crossvalI` | `ERROR: 'crossvalI' must be less than the row number of 'x'` |
| **A** | **n=7, p=20，不传 `crossvalI`** | **`OK (未报错)`** ← 纠正「n=7 必失败」 |
| A | n=8, n=9，p=20，不传 `crossvalI` | `OK (未报错)` |
| B | n=7，`crossvalI=6` / `=7` / `=8` | OK / **OK（n = crossvalI 合法）** / `ERROR: 'crossvalI' must be less than the row number of 'x'` |
| C | **n=6，显式 `crossvalI=6` 或 `=2`** | **`OK (未报错)`** ← 显式下调是**唯一**的 n<7 可行路径 |
| D | n=7，p=1 | `ERROR: The sum of 'predI' (1) and 'orthoI' (1) exceeds the minimum dimension … (1)` |
| D | n=7，p=2 / p=3 | `OK (未报错)` ← `min(dim) ≥ 2` 即过 |
| E | n=2, p=20 | 撞 `crossvalI` 那条（`min(dim)=2` 已过 ①，说明判据顺序为 ① 在前、② 在后） |

**边界结论（可用于手册）**：

1. **`crossvalI` 约束**：判据 `crossvalI > nrow(x)`；**n ≥ crossvalI 通过**（n = crossvalI 合法）。
   不传 `cv_folds`（ropls 默认 7）⇒ **样本数 ≥ 7 才通过；n ≤ 6 报 `'crossvalI' must be less than the row number of 'x'`**。
   显式 `cv_folds=k`（本地要求整数 ≥ 2）⇒ 下限 ***n ≥ k***。
2. **维度约束**：判据 `(predI + orthoI) > min(dim(x))`；本地 `predI=1` + 缺省 `orthoI=1` ⇒
   **`min(nrow, ncol) ≥ 2` 通过**，`min(nrow, ncol) = 1` 才报错（原「样本数或特征数 < 2 直接失败」**这一半是对的**，
   错只在后半句 n ≤ 7）。
3. **两条约束互相独立**（前者看 `min(dim)`，后者看 `nrow`）；本地只固定 `predI`/`orthoI`，**不固定 `crossvalI`**
   （`cv_folds` 默认 `None` ⇒ 不传），故实际入口的样本数下限 = **7**（与特征数无关，特征数只受 ① 约束 ≥ 2）。
4. **过闸 ≠ 有意义**：n=7 通过①②只意味着进入拟合，不保证 `orthoI=1` 真能解出正交分量
   （否则本地 §3 第 10 条 `requested OPLS model produced no orthogonal component` 报错）；
   **不构成对样本量的推荐**（样本量是 B 的科学判断）。

### 6.4 改前 / 改后要点（误区对照）

| 位置 | 改前 | 改后 |
|---|---|---|
| §3 第 4 条（原 59 行） | `crossvalI ≤ nrow(x)` + **「样本数 ≤ 7 直接失败」**（把边界当失败） | 判据写死为 **`crossvalI > nrow(x)` 才 stop**；**n = crossvalI 通过**；不传 `cv_folds` ⇒ **n ≥ 7 通过、n ≤ 6 报错**；显式 `cv_folds=k` ⇒ n ≥ k；①维度约束 `min(dim) < 2` 才失败；补「**无自动下调/取整**」与 `subset` 第三条防线 |
| §3 第 1 条（原 56 行） | 只说「不传 `cv_folds` ⇒ 用 ropls 原生默认 7」 | 增「**可观察后果**：不传 `cv_folds` 的样本下限是 **n ≥ 7**（n=7 通过、n ≤ 6 报错）；显式 `cv_folds=k` 时是 n ≥ k」 |
| 参数表 `cv_folds` 行（原 35 行） | 只写 `crossvalI=7` 与「只在显式给出时才传」 | 标注 `crossvalI=7` 是 **ropls 官方默认（非本地默认）**；补「样本数下限 = `crossvalI`（缺省时 n ≥ 7）」并指向 §3 第 4 条 |
| §5 来源条目（原 98 行） | 把 `crossvalI ≤ nrow(x)` 记为方法体判据（易读成「≥ 才合法」） | 改写为 `crossvalI > nrow(x)` 判据 + 完整 `stop` 原文；引 Rd「must be at least >= crossvalI」；注明已用报错级探针复核 |
| 术语 | 「直接失败」不区分来源层次 | 明确「**ropls 官方硬约束**（判据与 stop 原文）」与「**本地默认取值**（`cv_folds` 默认不传 ⇒ 落到官方 7）」两层的区别 |

**本轮未改动**：任何正式代码 / 配置 / 工具注册 / schema / 提示词 / 测试；未改 `plan`、`agent_b`、`agent_c`、
`web_frontend`；未改台账；未提交 Git；未对任何真实数据运行 `opls()` 拟合（探针仅极小合成矩阵报错级）。

### 6.5 遗留 / 未核实（本次整改引入）

- **V1（未在 1.46.0 上复核）**：本节全部判据来自本机 **1.38.0** 的 `selectMethod("opls","matrix")` 与 `.coreF`。
  官方 release 1.46.0 是否仍是 `crossvalI > nrow(x)` **未直接核对**（原因：本机无 1.46.0 包；
  O2 Reference Manual 的 Arguments 文字与 O4 Rd 同句「at least >= crossvalI」，与 1.38.0 判据方向一致，但不等于源码逐字比对）。
- **V2（`n < crossvalI` 时的内部行为未实测）**：`split(1:n, rep(1:k, length=n))` 在 n < k 时会产出空折
  （n=6/k=7 ⇒ 6 非空 + 1 空，已在探针 base-R 段证实），但方法体在 `cvfOutLs` 之前已 `stop`，故该路径本地不可达、
  也未触发内部错误。属「被 stop 提前拦住的死路」，不必写进手册。
- **V3（`algoC` 与 `permI=0` 的探针设置）**：探针固定 `permI=0` 以隔离置换耗时，**未交叉验证**
  `permI > 0` 时是否另有 `crossvalI`/`nrow` 相关约束（按 O5 的 `permMN` 公式推断不新增约束，
  但未逐条实测；原因：避免不必要的 CPU）。
- **实现层观察（只记录，不修、不在手册展开）**：`src/tool_capabilities.py:61` 的文案
  「`cv_folds` … integer >=2 and **less than** the pair's biological sample count」与 ropls 判据方向**不一致**
  （ropls 允许 `=`）：本地能力检查的「less than」只影响文档文案、不改变 ropls 判据；
  按授权边界本轮**不修改**该文件，仅记录。此外 `cv_folds` 契约默认 `3` 与「默认不传 ⇒ 实际 7」的落差已在
  §3 第 1 条写明（属既有已知项，非本轮新增缺陷）。
