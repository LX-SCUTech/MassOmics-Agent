---
name: statistics_supervised_pls_da
kind: tool_documentation
description: statistics_supervised_pls_da 的 B 参数决策参考——03 PLS-DA 的 R/ropls（opls(orthoI=0) 多响应 PLS2）官方语义与 MOA 本地契约（5 外层 + 29 嵌套选项、自适应 crossvalI、permI=0 由本地接管、多分类只作指示）；来源为 ropls 官方文档/本机 Rd、R 官方 prcomp、方法论文题录与 MOA 实现契约。
tools:
  - statistics_supervised_pls_da
---

# statistics_supervised_pls_da — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 入口 `statistics_supervised_pls_da` → 注册包装 `src/mcp_server/registrations/statistics.py::statistics_supervised_pls_da_tool`
  → 适配器 `src/tools/statistics/supervised/pls_da.py::run_pls_da`（**白名单转发器，无任何数值算法**）
  → 后端 `src/tools/statistics/supervised/_ropls.py::run_ropls_plsda`。**[本地]**
- 后端：**上游官方软件 R 包 `ropls`（本机 1.38.0 / Bioconductor 3.20；官方当前 release 1.46.0）** 的
  `opls(orthoI=0, …)` = **官方文档的 PLS 路径**（"when set to 0 [default], PLS will be performed"），
  Y = 多分类 **one-hot 数值矩阵** ⇒ 官方文档的「multiple response PLS」= **PLS2**。
  R 侧另用 `predict()`、`getVipVn()`，PCA 视图用 **base R `stats::prcomp`**（**不是 ropls PCA**）。**[官方]+[本地]**
- **无 Python 降级**：`opls` 缺失 → R 脚本 `quit(status=20)`；`run_ropls_plsda` 抛 `RuntimeError`/`ValueError`，
  不拟合 sklearn（`sklearn_used=false`）。只有 `ropls_plsda.log` 有 `exit_code=0` **且**
  `ropls_runtime_info.txt` 有 `ropls_version=` 才算成功，否则 `forward()` 写 `status="unverified"` 抛错。**[本地]**
- 可达分支：`component_selection`（`fixed`/`cv`）× `validation_scope`（`fixed_matrix`/`fold_preprocessing`）
  × `subject_column`（None/给定，给定需 `subject_permutation_exchangeable=True`）× `input_type`
  （`feature_table`/`quantitative_matrix`，后者只允许 `fixed_matrix`）。无 selector/`operation` 参数。**[本地]**
- 不开放（本地写死，B 改不了）：`algoC`、`log10L`、`orthoI`（恒 0）、`permI`（恒 0）、`subset`、
  `plotSubC`、`fig.pdfC`/`info.txtC`（恒 `"none"`，故 ropls 自己的诊断图不生成）。**[本地]**
- 共享分工：**ropls 官方语义（本节及 §4）以本手册为主责**；OPLS 专属段与 VIP 度量见 `statistics_supervised_opls_da`；
  嵌套 CV 方法学与折协议见 `statistics_validation_plsda_fold`（本入口的 `fold_preprocessing` 调其实现）。

## 2. 参数

两张 02 表同时存在时，B 在外层 `view` 选择 `linear` 或 `scaled`。禁止把 `view` 写入 `parameters`。

**外层 MCP schema 共 5 个**：`input_dir`（必填）、`output_dir`（必填）、`metadata_csv`、`view`、`parameters`。
`output_dir` 必须**是已分配的空运行目录**（不存在或已有文件时失败）；`parameters` 里重复这三个路径名 → `ValueError`。
**B 真正决定参数的入口面是 `parameters` 内的 29 个嵌套键**（来自 `src/tool_catalog.producer_parameter_contracts`，
**不在 MCP schema 里**；它们只在 `run_executor` 的 `tool_contract` 中出现）。本入口 `accepts_extra_parameters=False`，
**无必填嵌套键**；未知键一律 `ValueError`（白名单 = `FORWARDED_PARAMETERS`，31 名含 3 个外层路径），**不静默忽略**。
`contrast_id` 由正式适配器接收并写入审计。它不传入数值后端。**[本地]**

| 嵌套键（29） | 本地默认 | 对应 ropls 参数（官方默认） | 要点 |
|---|---|---|---|
| `pred_components` | 1 | `predI=NA` | 固定模式=最终成分数；上限 `≤ min(n-1, p_supervised)`，超限**拒绝不暗降** |
| `n_permutations` | 100 | `permI=20` | 本地自建标签置换；ropls 原生置换被写死关闭；`p=(1+#{perm≥obs})/(nPerm+1)` |
| `vip_threshold` | 1.0 | 无 | 只影响 VIP 入选表，**不改拟合** |
| `pvalue_threshold` / `padj_threshold` | 0.05 / 0.05 | 无 | 附加单变量层阈值（`use_fdr` 选 p/padj） |
| `log2fc_threshold` | 0.58 | 无 | 单变量层 \|log2fc\| 阈值（两组默认启用） |
| `use_fdr` | True | 无 | 用 padj（BH）还是 p |
| `scale_method` | `autoscale` | `scaleC="standard"` | 映射 `autoscale→standard`/`pareto`/`center`/`none`；**数值等价官方默认**；同时决定 PCA 视图支路 |
| `seed` | 123 | 无（ropls 无 seed） | 折分配（Python `default_rng`）+ R 置换抽样 `set.seed` |
| `transform_method` | `log2p1` | `log10L=FALSE` | **不同接口**：Python 侧变换 `{log2p1, none, log10}`；`log10` 需严格正值、不加伪计数；**从不传 `log10L`** |
| `pca_sample_scope` | `sample` | 无 | PCA 视图样本范围 `sample`/`sample_qc`；**监督拟合恒只用 `Role=='sample'`** |
| `group_mapping` | None | 无 | 只改 `AnalysisGroup` 名，不改 `OriginalGroup` |
| `vip_strict` | False | 无 | VIP 边界 `>` vs `>=`，只影响入选表 |
| `cv_folds` | 3 | `crossvalI=7` | **外层固定分层折数**（本地 PRE**SS** 用）；`2 ≤ cv_folds ≤ min(组样本数)`；**不是** ropls 的 7 段 |
| `ncomp_pca` | 5 | 无 | PCA 视图成分数，不得超过实际标度矩阵的 SVD 有效秩，超限报错 |
| `component_selection` | `fixed` | 无（ropls 是规则式 autofit） | `cv` 时 1..`max_components` 逐个拟合、`which.max(Q2)`，写 `plsda_component_selection.csv`；**该 Q2 是选择偏倚估计** |
| `max_components` | None | 无 | 仅 `cv` 用；默认解析为 `min(n-1,p,min_train-1,min_fold_features)`，超限 `ValueError` |
| `validation_scope` | `fixed_matrix` | 无 | `fold_preprocessing` 额外调 `_fold_validation`（留全样本模型，另跑折内预处理） |
| `inner_folds` | 2 | 无 | 折内模式的内层折数（`≥2`），**不是**论文的 7 折 |
| `preprocessing_config` / `preprocessing_input_dir` | None | 无 | 折内模式用；`fixed_matrix` 下无效果 |
| `input_type` / `matrix_schema` | `feature_table` / None | 无 | `quantitative_matrix` 需 `matrix_schema` 且只能 `fixed_matrix` |
| `test_method` | `legacy` | 无 | 附加单变量层（`legacy`=Welch t/one-way ANOVA，另可 `welch_t`/`mannwhitney_u`/`one_way_anova`） |
| `use_fc_threshold` | None | 无 | **None ≠ False**：按组数取默认（两组 True、多组 False） |
| `effect_size_method` | `legacy` | 无 | `legacy` 的 `log2fc` 是组均值差（非比值）；`log2_mean_ratio` 需线性尺度源 |
| `subject_column` | None | 无 | 给定→按受试者切分折（`_subject_folds`），置换前需可交换性声明 |
| `subject_permutation_exchangeable` | False | 无 | 未声明而 `n_permutations>0` → `ValueError`；R 侧也会 `stop` |

本入口**不开放**但 ropls 存在的参数：`algoC`（默认 `default`，PLS/OPLS 走 nipals）、`log10L`、`orthoI`、`permI`、
`subset`、`plotSubC`、`crossvalI` 的原值 7、`fig.pdfC`/`info.txtC` 的非 `none` 取值。**[本地]**

## 3. 关键约束与易错点

1. **rank 与折数硬上限**：`pred_components ≤ min(n_bio-1, n_features_supervised)`（Python + R 双重，R 侧
   `rank_limit` 超限 `stop`）；`cv_folds ≤ min(组样本数)` 且 `≥2`；**每个分析组 ≥2 个生物样本**；≥2 个分析组。
   catalog 的 `limitations` 里**没有**这几条（只登记，未改）。**[本地]**
2. **`crossvalI` 自适应 `max(2, min(7, n_train))`**：本地按训练折行数缩，**不等于官方默认 7**；官方要求
   「行数 ≥ crossvalI」。小折下官方默认会违反该前提，本地自适应（本地判断）。**[官方]+[本地]**
3. **`permI=0` 写死、置换统计量本地重算**：`R2Y/Q2/PRESS/pR2Y/pQ2` 由本地脚本按自定公式重算；ropls 的
   `Q2(cum)` 与 `R2X(cum)` 只写进 `ropls_model_audit` 旁证，**从不当作外层 `Q2`**。折外 `Q2` 是
   「固定折 PRESS 重算」，**不是**独立/外部验证；`component_selection='cv'` 的 Q2 还是偏倚的（adapter `LIMITATIONS`
   已声明）。n=100 时 p 分辨率约 1/101≈0.01。**[本地]**
4. **`log10L` 与 `transform_method` 语义不同**：ropls 的 `log10L` 是「0 置 1 再 log10」；本地 `log10` 要求严格正值、
   不加伪计数，且 `transform_method` 默认 `log2p1`。**不要写成等价的官方参数**。**[官方]+[本地]**
5. **多分类 PLS2 只作指示**：官方 vignette §5.3.2 明写 ropls 多分类结果 "indicative only"，建议改用
   「每列单独建模再汇总概率」的外部程序；类不平衡会带来决策规则偏倚（Brereton & Lloyd 2014）。
   本入口走的正是这条被官方限制的 PLS2 路径，**且未实现官方建议的逐列建模+概率汇总**。**[官方]**
6. **输入契约**：特征表包含 `feature_id,mz,rt_med` 和样本列。元数据与特征表的样本集合必须精确匹配。监督用生物样本，附带 PCA 可另纳入 QC。只检查与变换参与样本的强度。缺失或非有限强度明确拒绝。传给 R 的特征编号、样本、组和受试者按文本读取，保留前导零与字面 `NA`。**[本地]**
7. **`predict()` 探针与「拒绝暗降」**：若 `predict()` 返回的数值与 `@scoreMN` 在 1e-8 内相等 → `stop`（拒绝
   把分数当响应）；`getVipVn` 返回多列 → `stop`（不擅自聚合多响应 VIP）；`@summaryDF[["pre"]] != h` → `stop`。**[本地]**
8. **版本**：本机 `ropls 1.38.0`（Bioconductor 3.20）；官方当前 release `1.46.0`。`opls` 的 Usage/Arguments 两版
   **逐字一致**（`predI=NA, orthoI=0, permI=20, crossvalI=7, scaleC="standard", log10L=FALSE`）→ 升级不改本入口
   传出参数的含义；但 1.46.0 的 slot 结构与 `predict`/`getVipVn` 返回形状未在本机实跑。**[官方]**
9. **运行时**：`Rscript` 由 `src.tools.shared.runtime_helpers._get_rscript()` 解析（本机 `<conda_env>/moa/bin/Rscript`，
   解析后以 `ropls_runtime_info.txt` 记录的运行环境为准。**[本地]**
10. **算子/输出**：PCA 视图是 `prcomp` 四支路（`standard`→`center=TRUE, scale.=TRUE`；`pareto`→手工 sweep
    `/sqrt(sd)` 后 `scale.=FALSE`；`center`→`scale.=FALSE`；`none`），`scale_method` 一改同时改拟合与 PCA 图；
    `sessionInfo.txt`/`ropls_runtime_info.txt`/`method_audit.json`/`statistics_supervised_adapter.json` 是**本地格式**；
    必需产物缺失（含无 `exit_code=0`）即 `ValueError`。**[本地]**
11. **论文设置不是默认**：Szymańska 2012 的 8 折/7 折/3000 次置换、Thévenot 2015 的 183×109 与 `log10`
    是**论文实验设置**；本地 `cv_folds=3`/`inner_folds=2`/`n_permutations=100`；ropls 默认 `crossvalI=7`/`permI=20`。
    三套互不代替，也不自动成为新任务的科学选择。**[论文]**

12. **微量特征与重复评分**。真正恒定的监督特征被剔除并审计。需要保护小量级特征时，统一换算模型输入的单位。每个训练折独立确定倍数，持出样本预测沿用该折倍数。RDS 的 `moa_input_multiplier` 和审计的 `ropls_input_multiplier` 记录全量模型换算。附带 PCA 和差异统计保持原单位。**[本地]**
13. **超时**。`MOA_ROPLS_TIMEOUT_SECONDS` 控制本入口的主 R 脚本，默认 3600 秒。超时时终止进程组，保留 `ropls_plsda.log` 并报告失败。**[本地]**

## 4. 未核实

- [未核实] 本地 one-hot 数值矩阵路径（`model.matrix(~Ygroup-1)` + 列中心化 one-hot `SST`）与官方
  §5.3.1「factor → 向量 → 中心化+单位方差标度」路径的等价性：官方文档**未覆盖**该混用，仅做文档比对，未实算。
- [未核实] `crossvalI=2`（自适应下界）时 ropls 内部 `Q2(cum)` 的数值意义：官方只说「行数 ≥ crossvalI」；
  以及 `component_selection='cv'` 选择偏倚的幅度（本地已声明 SELECTION-BIASED，未量化）。
- [未核实] ropls 1.46.0 相对 1.38.0 的完整 diff：只逐字比对了 `opls` Usage/Arguments（一致），
  未比 `@slots` 表、`predict` 列命名与 `getVipVn` 返回形状；未安装 1.46.0。
- 并行补记（本轮取证条件）：`web_search` 不可用（api key invalid）→ 取证改为只读 `curl` 直取官方站，覆盖不全；
  `_fold_validation.py` 仅核到调用点/签名/`rank_limit`；Thévenot 2015、Brereton & Lloyd 2014 原文只取 Crossref 题录。

## 5. 主要来源

- [官方] Bioconductor **ropls** 包页（本机 1.38.0 / 3.20 归档 · 当前 release 1.46.0），访问 2026-12-18：
  <https://bioconductor.org/packages/3.20/bioc/html/ropls.html> ·
  <https://bioconductor.org/packages/release/bioc/html/ropls.html>
- [官方] ropls **1.38.0 官方 vignette**（§4.3 Q2Y 与置换、§4.4 OPLS、§5.1 过拟合仿真、§5.2 VIP、
  §5.3.1/§5.3.2 两类与**多分类 PLS2 "indicative only"**）与**本机 `help()` Rd 抽取**
  （`opls` / `predict,opls-method` / `getVipVn`）：<https://bioconductor.org/packages/3.20/bioc/vignettes/ropls/inst/doc/ropls-vignette.html>
- [官方] ropls **1.38.0 官方 Reference Manual**（`opls` Arguments：`predI=NA`、`orthoI=0`、`crossvalI=7`、
  `log10L=FALSE`、`permI=20`、`scaleC=standard`；`orthoI=0` 语义原文；`crossvalI`「行数 ≥ crossvalI」）：
  <https://bioconductor.org/packages/3.20/bioc/manuals/ropls/man/ropls.pdf>
- [官方] R 官方 `stats::prcomp` / `base::scale`（`center`/`scale.` 语义）：
  <https://stat.ethz.ch/R-manual/R-devel/library/stats/html/prcomp.html> ·
  <https://stat.ethz.ch/R-manual/R-devel/library/base/html/scale.html>
- [论文] Thévenot EA, et al. 2015, *J Proteome Res* 14(8):3322-3335, **DOI 10.1021/acs.jproteome.5b00354**
  （ropls 包官方引用）
- [论文] Trygg J, Wold S. 2002, *J Chemometrics* 16(3):119-128, **DOI 10.1002/cem.695**（O-PLS）
- [论文] Wold S, Sjöström M, Eriksson L. 2001, *Chemom Intell Lab Syst* 58(2):109-130,
  **DOI 10.1016/S0169-7439(01)00155-1**（PLS 基础；**注意** `10.1002/cem.709` 是别的论文）
- [论文] Szymańska E, et al. 2012, *Metabolomics* 8(S1):3-16, **DOI 10.1007/s11306-011-0330-3**（双交叉验证/置换诊断）
- [论文] Brereton RG, Lloyd GR. 2014, *J Chemometrics* 28(4):213-225, **DOI 10.1002/cem.2609**（类不平衡与 PLS2 缺陷）
- [本地] `src/tools/statistics/supervised/pls_da.py`、`.../_ropls.py`、`src/mcp_server/registrations/statistics.py::statistics_supervised_pls_da_tool`、
  `src.tool_catalog.producer_parameter_contracts` 与 `src/tool_catalog.json` 本入口条目。`evidence.md` 保留迁移前的来源材料，不作为当前实现或验收证据。
