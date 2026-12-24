# evidence — `statistics_supervised_pls_da`（人工查证附录，B 不读本文件）

> 历史取证说明　原记录为 2026-12-18 只读核查。原行号和参数描述不代表当前源码。当前契约见同目录 SKILL.md 与第九批逐文件审查台账。

> 本文件保留上游来源题录。编写日期：2026-12-18（北京时间）。本文件其余内容只作历史背景参考。
> 取证目录：`outputspace/20261218_111029_634698/scripts/statistics_supervised_pls_da/`（26 件）。

## 1. 四类来源逐条标注

### [官方] 上游官方文档 / 源码

| # | 来源 | 版本自报 | URL / 本机定位 | 本轮核到的原文要点 |
|---|---|---|---|---|
| S1 | Bioconductor **ropls** 包页（release） | `1.46.0` | <https://bioconductor.org/packages/release/bioc/html/ropls.html> | Citation 形如「Etienne A. Thevenot. ropls: … doi（旧行号）.18129/B9.bioc.ropls, R package version 1.46.0」；`URL: https://doi.org/10.1021/acs.jproteome.5b00354` |
| S2 | Bioconductor **ropls** 包页（3.20 归档 = 本机安装版） | `1.38.0` | <https://bioconductor.org/packages/3.20/bioc/html/ropls.html> | 把「本机安装版 = 3.20 装箱版」钉住 |
| S3 | ropls **官方 vignette**（3.20，本机版） | 1.38.0 对应 | <https://bioconductor.org/packages/3.20/bioc/vignettes/ropls/inst/doc/ropls-vignette.html>；本地文本 `vignette_3.20.txt` | §4.3 置换 p 值定义与「default number of permutations is 20 … can be increased with the `permI` parameter, e.g. to 1,000, to assess if the model is significant at the 0.05 level」；§5.1 过拟合仿真（20×200 随机 X、Q2Y 低/负、随机置换模型 Q2Y 更高）；§5.2 「VIP=1 与 p=0.05 是阈值惯例」；§5.3.1 类不平衡偏倚；**§5.3.2 多分类原文「The multiclass PLS-DA results from ropls are therefore indicative only, and we recommend to set an external procedure where each column of the matrix is modeled separately … and the resulting probabilities are aggregated」** |
| S4 | ropls **1.38.0 Reference Manual** | `Version 1.38.0` | <https://bioconductor.org/packages/3.20/bioc/manuals/ropls/man/ropls.pdf>；本地 `refman_3.20.txt` | `opls` Arguments：`predI=NA`（autofit，最多 10 成分，N4/R1 规则）、`orthoI=0`（「when set to 0 [default], PLS will be performed」）、`crossvalI=7`（「The number of samples (rows of 'x') must be at least >= crossvalI」）、`log10L=FALSE`（「Zeros are set to 1 prior to transformation」）、`permI=20`（「default is 20 for single response models (without train/test partition), and 0 otherwise」）、`scaleC=c("none","center","pareto","standard")[4]`、`algoC` 默认、`subset=NULL`、`fig.pdfC`/`info.txtC` 默认 `interactive` |
| S5 | ropls **NEWS**（3.20 文本） | 最高条目 1.37.6 | <https://bioconductor.org/packages/3.20/bioc/news/ropls/NEWS> | 历史变更：`predict` 多响应列命名、`vipVn`/`orthoVipVn` 改用 VIP4,p/VIP4,o（Galindo-Prieto 2014）、参数改名 `crossvalN → crossvalI`、`scaC → scaleC`、「predict: now takes either a (numeric) data frame or matrix as 'newdata'」 |
| S6 | **本机 ropls 1.38.0 包内 Rd / help 抽取** | `DESCRIPTION`: `Version: 1.38.0`, `Date: 2024-09-13`, `git_branch: RELEASE_3_20`, `Repository: Bioconductor 3.20`, `Built: R 4.4.2; 2024-12-22 09（旧行号）（旧行号） UTC` | `<conda_env>/moa/lib/R/library/ropls/`（`help/`、`doc/`）；导出件 `ropls_1.38.0_help_extracts.txt`（629 行） | `opls` 各 slot（`typeC/descriptionMC/modelDF/summaryDF/vipVn/orthoVipVn/xMeanVn/xSdVn/scoreMN/loadingMN/…`）、`predict,opls-method`（`newdata`「same number of columns (variables) as the 'x' used for model training」；Value「vector, factor, or matrix depending on the y response」）、`getVipVn`（「a number of columns equal to the number of components」） |
| S7 | ropls **1.46.0** Reference Manual（对照） | `1.46.0` | <https://bioconductor.org/packages/release/bioc/manuals/ropls/man/ropls.pdf> | `opls` Usage/Arguments 文本与 1.38.0 **逐字一致**（`predI=NA`、`orthoI=0`、`crossvalI=7`、`log10L=FALSE`、`permI=20`、`scaleC` 四档）；**`@slots` 结构未逐条比** |
| R1 | R 官方 `stats::prcomp` | R-devel 手册页 | <https://stat.ethz.ch/R-manual/R-devel/library/stats/html/prcomp.html> | `prcomp(x, retx=TRUE, center=TRUE, scale.=FALSE, tol=NULL, rank.=NULL, ...)`；`scale.`「logical … scaled to have unit variance」 |
| R2 | R 官方 `base::scale` | R-devel 手册页 | <https://stat.ethz.ch/R-manual/R-devel/library/base/html/scale.html> | `scale` 为 TRUE 时按列标准差缩放（`center=TRUE` 时）/否则按 RMS |

**官方文档与本入口实现的逐条对应（写成手册 §2/§3/§4 的依据）**

1. `orthoI=0` 官方默认 = PLS → 本地**写死 0**，本入口是 PLS 而非 OPLS。**[官方]+[本地]**
2. `predI=NA` 官方默认 = autofit（N4/R1 规则，最多 10 成分）→ 本地**固定整数**（默认 1），**不 autofit**。**[官方]+[本地]**
3. `crossvalI=7` 官方默认 + 官方前提「行数 ≥ crossvalI」→ 本地 `max(2, min(7, nrow(Xtr2)))`。**[官方]+[本地]**
4. `log10L`（0 置 1）→ 本地**从不传**，改用 Python 侧 `transform_method`（默认 `log2p1`，`log10` 需严格正）。**[官方]+[本地]**
5. `permI=20`（单响应）/`0`（否则）→ 本地**显式传 0**，置换由本地脚本自建（`n_permutations` 默认 100）。**[官方]+[本地]**
6. `scaleC="standard"` → 本地 `scale_method="autoscale"` 经 `_SCALE_TO_ROPLS` 映射到 `standard`（`_ropls.py（旧行号）`）。**[官方]+[本地]**
7. `getVipVn` 返回「长度 = 变量数、列数 = 成分数」→ 本地多列直接 `stop`，不聚合。**[官方]+[本地]**
8. `predict` 返回类型取决于 `y`（向量/因子/矩阵）→ 本地 `predict_response` 兼容 list/matrix 并有 `@scoreMN` 探针。**[官方]+[本地]**
9. 多分类 PLS2「indicative only」+ 建议逐列建模汇总 → 本地走的正是这条路径且**未实现**官方建议的替代程序。**[官方]**

### [本地] MOA 实现契约

- 注册包装：`src/mcp_server/registrations/statistics.py（旧行号）`（`@mcp.tool(name="statistics_supervised_pls_da")`，
  签名 4 个外层参数，`resolve_run_dir(output_dir)` 先行，重复路径名 → `ValueError`）。
- 适配器：`src/tools/statistics/supervised/pls_da.py`（`METHOD="plsda"`、`BACKEND_IDENTITY="R/ropls"`、
  `EXISTING_IMPLEMENTATION="src.tools.statistics.supervised._ropls.run_ropls_plsda"`、`METHOD_IDENTITY="PLS-DA (ropls multi-response
  PLS2 on one-hot Y)"`；`FORWARDED_PARAMETERS` 31 名；`LIMITATIONS` 4 条含「Q2/pR2Y/pQ2 are internal fixed-fold
  estimates; they are not independent/external validation」「component_selection='cv' Q2 is SELECTION-BIASED」）。
- 嵌套参数面：`src/tool_catalog.py（旧行号）`（`_producer_parameters`），实测 `producer_parameter_contracts(entry)`
  返回 **29** 键（`scripts/.../producer_parameter_contracts.json`，含 `cross_check` 三方比对：
  `real_signature_params` 31 名、`contract_only=['contrast_id']`、`forwarded_not_in_contract=['input_dir','metadata_csv','output_dir']`、
  `contract_not_forwarded=['contrast_id']`、`outer_reserved_in_signature` 三个）；**无 `required=True` 嵌套键**。
- 实现体：`src/tools/statistics/supervised/_ropls.py::run_ropls_plsda`（`（旧行号）`）。关键行：
  - `（旧行号）` 输入契约（`feature_id,mz,rt_med` + 样本列）；`（旧行号）` metadata 严格覆盖；
  - `（旧行号）` 非有限值直接拒绝；`（旧行号）` 全局零方差 + 监督范围内常数特征两级剔除并审计；
  - `（旧行号）` ≥2 组、每组 ≥2 样本；`（旧行号）` `pred_components ≤ min(n_bio-1, n_features)`、`cv_folds ≤ min(class_counts)`；
  - `（旧行号）` `component_selection="cv"` 的 `cv_rank_limit`；
  - `（旧行号）` R 助手（`fit_ropls`：`crossvalI <- max(2L, min(7L, nrow(Xtr2)))`；`opls(…, orthoI=0, permI=0,
    crossvalI=crossvalI, scaleC=scaleC, info.txtC="none", fig.pdfC="none")`；`pre != h` → `stop("…silent downgrade refused")`）；
  - `（旧行号）` `Xbio <- t(Xsup)`、`Yind <- model.matrix(~ Ygroup - 1)`、`rank_limit` → `stop("pred_components=%d exceeds ropls PLS rank limit %d")`；
  - `（旧行号）` 本地重算 `R2Y/Q2/PRESS/pR2Y/pQ2`（`native Q2(cum)` 只作旁证）；`（旧行号）` `cv` 下每次置换重跑整套选择；
  - `（旧行号）` PCA 视图 `prcomp` 四支路；`（旧行号）` `_run_ropls_script` 三条失败支路（`Rscript` 缺失 /
    退出码 20 / 其他非 0）全部 `RuntimeError`，无 Python 回退；
  - `（旧行号）` `method_audit.json` 自述「PCA uses base R prcomp with the same scaleC mapping; it is not a ropls PCA object」；
  - （旧行号已失效） `_validate_outputs` 必需产物清单；（旧行号已失效） 签名默认值；（旧行号已失效） `fold_preprocessing` 调用点。
- 适配器审计：`src/tools/statistics/supervised/_adapter.py（旧行号）`（`forward()` 要 `exit_code=0` + `ropls_version`
  才算 executed；冲突 → `status="unverified"` + `RuntimeError`）。
- 运行时：`_get_rscript()` → 本机 `<conda_env>/moa/bin/Rscript`；`_r_libpaths_prefix()` → `''`；
  `find.package("ropls")` → `<conda_env>/moa/lib/R/library/ropls`。**仓库无 `rlib_B` 目录**，
  运行时请检查实际的 R 库路径和 `ropls_runtime_info.txt`。
- catalog：`src/tool_catalog.json` 本入口条目（`keyword=statistics_supervised_pls_da`、`module=03_statistics`、
  `submodule=supervised`、`requires_external_runtime=true`、`backend="R/ropls multi-response PLS2 adapter"`、
  `module_methods.statistics_supervised_pls_da={callable: run_pls_da, file: …/pls_da.py}`；
  `limitations` **3 条**：科学选项在 `parameters` 内 / 需真实 `Rscript`+ropls 运行证据且无 Python 降级 /
  `fold_preprocessing` 才做折内验证 —— **未记录** rank 上限、`cv_folds` 受最小组样本数限制、每组 ≥2、
  `exit_code=0` 证据、多分类 PLS2 只作指示、类不平衡 bias（只登记，未改）。

### [论文] 方法论文题录（Crossref 逐条核对，访问 2026-12-18）

| # | 题名 | 作者 | 年 | DOI | 与本包的关系 |
|---|---|---|---|---|---|
| P1 | Analysis of the Human Adult Urinary Metabolome Variations with Age, Body Mass Index, and Gender … | Thévenot EA, Roux A, Xu Y, Ezan E, Junot C | 2015（online 07-02） | **10.1021/acs.jproteome.5b00354** | **ropls 包自身官方引用**（Bioconductor 包页 `URL:` 字段即此 DOI） |
| P2 | Orthogonal projections to latent structures (O-PLS) | Trygg J, Wold S | 2002（online 01-18） | **10.1002/cem.695** | OPLS 算法原始文献（vignette 引为 `Trygg2002`） |
| P3 | PLS-regression: a basic tool of chemometrics | Wold S, Sjöström M, Eriksson L | 2001-10 | **10.1016/S0169-7439(01)00155-1** | PLS 基础与 VIP 的文献来源（vignette 引为 `Wold2001`）；**`10.1002/cem.709` 是别的论文，勿混** |
| P4 | Double-check: validation of diagnostic statistics for PLS-DA models in metabolomics studies | Szymańska E, Saccenti E, Smilde AK, Westerhuis JA | 2012（online 2011-07-08） | **10.1007/s11306-011-0330-3** | PLS-DA 诊断统计量验证/双交叉验证/置换诊断 |
| P5 | Partial least squares discriminant analysis: taking the magic away | Brereton RG, Lloyd GR | 2014（online 03-18） | **10.1002/cem.2609** | vignette §5.3.1/§5.3.2 **明确引用它**说明类不平衡偏倚与 PLS2 缺陷 |
| P6 | Variable influence on projection (VIP) for orthogonal projections to latent structures (OPLS) | Galindo-Prieto B, Eriksson L, Trygg J | 2014（online 05-15） | **10.1002/cem.2627** | `getVipVn` 文档 References 点名（VIP4,p/VIP4,o） |
| P7 | Some common misunderstandings in chemometrics | Kjeldahl K, Bro R | 2010-07 | **10.1002/cem.1346** | **对照条目，仅登记**：本地代码/文档未引用它，不入手册引用清单 |

**论文实验设置 ≠ 默认**：Szymańska 2012 的「外层 CV2=8 折、内层 CV1=7 折；UPLC-MS 3000 次、NMR 2000 次置换」
与 Thévenot 2015 的「sacurine 183 样本 × 109 代谢物、`log10`」是**论文实验设置**；本地是 `cv_folds=3`、
`inner_folds=2`、`n_permutations=100`、`transform_method=log2p1`；ropls 官方默认是 `crossvalI=7`、`permI=20`。
三套互不代替，也**不能**自动变成新任务的科学选择。

## 2. 当前契约与历史取证边界

后续的迁移前实现路径、行号、参数差异及未核实事项属于 2026-12-18 只读取证，不描述当前源码。旧顶层兼容别名已在第九批迁出。当前入口、实际后端、安全边界和已验证行为见同目录 SKILL.md 与台账《第九批逐文件审查》。

2026-12-24 在 moa 环境实跑 Rscript/ropls 1.38.0。真实运行和外置回归清单、日志、归档校验见 <archive_root>/MOA_LX_TST_rev3_fix/src/tools/20261224_batch9/。不以本文件保存的历史行号作为当前证据。
