---
name: statistics_supervised_opls_da
kind: tool_documentation
description: statistics_supervised_opls_da 的 B 参数决策参考，说明 R/ropls 的 OPLS-DA 拟合、模型视图、差异筛选、诊断和固定矩阵验证。
tools:
- statistics_supervised_opls_da
---

# statistics_supervised_opls_da — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]**上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]**方法论文 · **[未核实]**未取得/未实测（附原因）

## 1. 谁在算

入口 `statistics_supervised_opls_da` 经 MCP 注册包装调用 `src/tools/statistics/supervised/opls_da.py::run_opls_da`，由 `supervised/opls_da.py::run_ropls_oplsda` 执行固定矩阵 OPLS-DA。`parameters` 中不要重复 `input_dir`、`output_dir` 或 `metadata_csv`。**[本地]**

省略 `metadata_csv` 时，输入目录只能有一份候选元数据。若发现多份，请在外层指定实际文件。生物样本内恒定的特征会被排除。遇到小量级特征时，R 可统一换算全矩阵单位以避免 ropls 删除有效列。换算倍数记录在 `method_audit.json` 的 `ropls_input_multiplier`，不改变特征间相对权重、附带 PCA 或差异统计的单位。**[本地]**

- R/ropls 以二分类因子拟合 OPLS-DA，`predI=1`，`orthoI` 默认 1。标度由本地计算，传给 ropls 的 `scaleC="none"`。运行需要 Rscript 和 ropls。后端证据包括 `ropls_plsda.log` 的 `exit_code=0` 和 `ropls_runtime_info.txt` 的 `ropls_version`。**[本地]**
- 可达分支：无 model/selector 选择器；`comparison_groups`（省略＝用全部生物组，须恰好 2 个）、`input_type`（`feature_table`/`quantitative_matrix`）、`transform_method`、`scale_method`、`test_method`、`effect_size_method`；`use_fc_threshold` 是**唯一必填**嵌套键。不开放（本地写死）：`algoC`、`log10L`、`subset`、`plotSubC`、`scaleC`（恒 `"none"`）、`fig.pdfC`/`info.txtC`（恒 `"none"`，故 ropls 自己的诊断图不生成）。**[本地]**
- 共享分工：**ropls 公共语义以 `statistics_supervised_pls_da` 为主责**（本文只写 OPLS 专属段 §3.5 与 VIP 度量 §3.6）；**验证范围口径以 `statistics_validation_plsda_fold` 为主责**；**多重校正/阈值语义以 `statistics_differential_selection` 为主责**（其 VIP 分支指向本文）。**[本地]**

## 2. 参数

两张 02 表同时存在时，B 在外层 `view` 选择 `linear` 或 `scaled`。禁止把 `view` 写入 `parameters`。

**外层 MCP schema 共 5 个**：`input_dir`（必填）、`output_dir`（必填）、`metadata_csv`、`view`、`parameters`；`output_dir` 须是**已分配的运行目录**（`resolve_run_dir` 校验，不创建）。**B 真正的决策面是 `parameters` 内的
27 个嵌套键**（`src/tool_catalog.producer_parameter_contracts`，**不在 MCP schema 里**；`accepts_extra_parameters=false`，
未知键 → `ValueError("unknown OPLS-DA parameters: …")`，不静默忽略）。保留名（不得放进 `parameters`）：`input_dir`、`output_dir`、`metadata_csv`。**[本地]**

| 嵌套键 | 本地默认 | 对应 ropls（官方默认）| 要点 |
|---|---|---|---|
| `use_fc_threshold` | **必填 bool** | 无 | 显式声明是否启用 FC 规则（`opls_da.py:100-102`）；非 bool 即拒 |
| `pred_components` | 1 | `predI=NA` | 只允许 1 个预测成分 |
| `ortho_components` | `None` → 1 | `orthoI=0`（=PLS）| **恒 OPLS**；`0`/负数被能力检查拒（`tool_capabilities.py:909-911`）|
| `n_permutations` | 100 | `permI=20` | 真传 `permI`；`pR2Y`/`pQ2` 取 `summaryDF`，全量分布取 `permMN` |
| `cv_folds` | 3 | `crossvalI=7` | 本地始终显式传递 `crossvalI`，须是至少 2 且不超过拟合样本数的整数 |
| `scale_method` | `autoscale` | `scaleC="standard"` | **不传 ropls**：`scaleC` 写死 `"none"`，缩放由本地外部实现 |
| `transform_method` | `log2p1` | `log10L=FALSE` | **不传 ropls**；域 `log2p1`/`log10`/`none`；`log10` 拒非正值、**无伪计数** |
| `seed` | 123 | 无此形参 | R 侧 `set.seed(seed)` 后进 `opls()`，影响 `permMN` 置换可重复性 |
| `vip_threshold` / `vip_strict` | 1.0 / `False` | 无 | 只控 VIP 入选表与 `significant`（`False`=`>=`，`True`=`>`）；**不改拟合** |
| `pvalue_threshold`/`padj_threshold`/`log2fc_threshold` | 0.05 / 0.05 / 0.58 | 无 | 单变量层阈值（`use_fdr` 选 p/padj）；语义见 `statistics_differential_selection` |
| `use_fdr` | `True` | 无 | 用 BH-FDR 的 `padj` 还是原始 `pvalue` 判显著 |
| `test_method` | `legacy` | 无 | 两组默认在模型标度矩阵上做双侧 Welch 检验，延续 R `t.test` 的口径。也可显式选择 `welch_t` 或 `mannwhitney_u` |
| `effect_size_method` | `legacy` | 无 | `legacy` 按变换后、模型标度前的组均值差记录 `effect_size`。仅 `log2_mean_ratio` 在证实线性来源、两组均值均为有限正数后发布 `log2fc` |
| `comparison_groups` | `None` | 无 | **选两组的唯一途径**（原始生物组标签）；不合并/不改名，自动排除其他组与 BK/QC |
| `input_type` | `feature_table` | 无 | 另一值 `quantitative_matrix`（须 `matrix_schema`；仍只支持 `fixed_matrix`）|
| `matrix_schema` | `None` | 无 | 只映射轴/列角色并排 `internal_standard` 特征，**不做 internal_standard 归一化** |
| `pca_sample_scope` / `ncomp_pca` | `sample` / 5 | 无 | 只影响**同目录 PCA 视图**（base R `prcomp`），不进 `opls()` |
| `contrast_id` | `""` | 无 | **只写审计，不传后端**（`supervised/README.md`；`opls_da.py:79`）|
| `validation_scope` | `fixed_matrix` | 无 | 唯一合法值；非该值报错并指向 `run_pls_da`（`:85-89`）|
| `component_selection` | `fixed` | 无 | 唯一合法值；非该值报错指向 PLS-DA（`:90-93`）|
| `preprocessing_config` / `preprocessing_input_dir` | `None` | 无 | **必须为 None**，非空即拒（`:94-96`）|
| `allow_python_fallback` | `False` | 无 | **必须 False**，为真即拒（`:97-99`）|

## 3. 关键约束与易错点

1. **交叉验证**。`cv_folds` 缺省传 3，检查 `method_audit.json` 和 `ropls_runtime_info.txt` 中的实际折数。**[本地]**
2. **拟合参数**。`pred_components`、`ortho_components`、`n_permutations`、`cv_folds` 分别对应 `predI`、`orthoI`、`permI`、`crossvalI`。**[本地]**
3. **模型身份**。`orthoI=0` 对应 PLS。需要该方法时使用 `statistics_supervised_pls_da`。**[官方]+[本地]**
4. **维度约束**。`predI + orthoI` 不能超过拟合矩阵的较小维度。附带 PCA 对所选样本和标度视图按相对容差计算有效秩，`ncomp_pca` 超过有效秩时明确失败。**[本地]**
5. **二分类**。拟合要求两个生物组，每组至少两个样本。多组分析应选择 PLS-DA，或显式指定当前组对。**[本地]**
6. **[本地] 组名按文本读取**，保留前导零。显式 `comparison_groups` 定义组序，第二组相对第一组计算效应。分析时核对模型记录与 `ropls_group_levels.csv`，不要按图标题推断方向。
7. **模型输入**。只纳入所选组内 `Role="sample"` 的样本，排除 QC 与空白。恒定特征记录到 `ropls_constant_features.csv`。`statistics_input` 视图仅包含实际入模特征。**[本地]**
8. **验证范围**。`R2X/R2Y/Q2/pR2Y/pQ2` 为固定矩阵内部估计。折内预处理验证由 PLS-DA 提供。**[本地]**
9. **执行失败**。缺少 Rscript、ropls 或拟合失败时终止。若离群诊断的距离或阈值退化，查看 `statistical_analysis_simca_outlier_distances.note.txt` 与审计的 `outlier_diagnostic`，不能把未执行诊断解释为没有离群样本。**[本地]**
10. **差异计算**。`differential/_stats.py` 与 `univariate/_two_group_core.py` 负责检验、BH 校正、效应量和阈值。联合筛选需要完整 VIP 表及同一比较的全部样本。**[本地]**
11. **[官方]+[本地] 过拟合前提**：变量数超过样本数时「完美 PLS-DA 可轻易达成」，Q2Y 低/负是警示，**须用标签随机置换检验 Q2Y 显著性**（官方 vignette）。本地 `n_permutations=100` 真做置换（`permMN` 全量表 + 置换图），但 `orthoI` 固定 1 时置换沿同一 `orthoI` 做、**不校正容量选择偏倚**；本地**不做**类别平衡重采样（官方明说两类不平衡会在判别规则中引入偏倚）。**[官方]+[本地]**
12. **[官方] 不写强制科学阈值**：「VIP=1 与 p=0.05」在官方 vignette 里是**图示阈值惯例**，**官方手册未给 VIP 阈值规则**；取多少由 B 依据本次数据判断。**[官方]**

### 3.5 OPLS 专属段（本节主责；公共 ropls 语义见 `statistics_supervised_pls_da`）

- **正交分量数**：官方 `orthoI` = 0→PLS / `NA`→CV 自动选（**最多 9**）/ 正整数→指定个数；本地**只用正整数**，`None` 解析为 1、**不用 `NA`**（本地注释理由：小样本下 CV 自动选会得空模型 `scoreMN 0x0`，属**项目实测经验、非官方默认**）。**`predI`**：官方 OPLS 时自动固定 1（`if (is.na(predI) || predI > 1) predI <- 1` + warning）；本地是**显式硬约束**（`pred_components != 1` 直接拒绝）。**[官方]+[本地]**
- **正交分量数与解释**：官方 vignette 明说单响应 OPLS 的 `VIP` 值**不随正交分量数改变**（`w` 与正交分量数无关）⇒ 选 `orthoI` 主要影响得分图与正交解释拆分、不改 VIP 排序。**单响应**：OPLS 只对单个 `y` 可用（官方 stop 原文）。**[官方]**
- **置换**：`permMN[1,]` = 真模型 summary，其后 `permI` 行为置换模型；`pR2Y = (1 + #{置换 R2Y(cum) ≥ 真 R2Y(cum)}) / (nrow(permMN)-1)`（`pQ2` 同）；置换模型复用真模型的 `pre`/`ort`/`crossvalI`/`subsetL`。官方默认 `permI=20` 时可达的最小 p 是 0.05，vignette 说明可增大（举例 1,000）——次数是**本次科学选择**。**[官方]**

### 3.6 VIP 度量段（本节主责；`statistics_differential_selection` 的 VIP 分支指向本文）

- **官方定义**：OPLS(-DA) 的 `vipVn` = **VIP4,p**（Variable Importance for Prediction），`orthoVipVn` = **VIP4,o**（… for Orthogonal Modeling），出自 Galindo-Prieto 等 2014；`getVipVn(model)` 与 `getVipVn(model, orthoL=TRUE)` 分别取两者。本地结果表 `vip` 列取自 `model@vipVn`（VIP4,p）；官方 `orthoVipVn` 本地**未导出**。**[官方]+[本地]**
- **经典 VIP 不适用于 OPLS**：官方 vignette §5.2 明写经典 VIP 对单响应 OPLS「not useful」（VIP 值不随正交分量数变、且是单变量口径）；本地注释同此（故与 Python 回退的经典 Wold VIP **不是同一个东西**，而本入口无 Python 回退）。**[官方]+[本地]**
- **归一性质（官方）**：`VIP_pred²`（与 `VIP_ortho²`）各自的**均值 = 1**；单响应 OPLS 下 `VIP_j = sqrt(m) × |w_j|`（m = 特征数）。**阈值规则：官方手册未给**；「VIP=1」只是官方 vignette 画作参考线的惯例，本地 `vip_threshold=1.0` 只是程序默认，B 可改。**[官方]+[本地]**
- **口径差**：本地 `scaleC="none"` 而缩放发生在外部 ⇒ ropls 侧 `xMeanVn`/`xSdVn` 被置 0/1（官方 `scaleC=="none"` 分支），解释「变量均值/标准差」要从本地输出取。**[官方]+[本地]**

## 4. 未核实

- **[未核实] ropls 1.39–1.46 的 NEWS/变更清单**：本机只有 1.38.0 包内 `NEWS.txt`（最新条目 1.37.6），1.46.0 的 NEWS 未取得；可确证的只是 `opls()` 形参默认值在 1.38.0（本机 `formals()`）与 1.46.0（Reference Manual）**逐字一致**，**1.38→1.46 的内部行为差异未核实**（原因：未取得该 NEWS，未在新版本运行回归）。
- **[未核实] `@summaryDF`/`@suppLs[["permMN"]]`/`@vipVn` 列名在 1.46.0 上的兼容性**：本地脚本逐字按 `"R2X(cum)"/"R2Y(cum)"/"Q2(cum)"/"pR2Y"/"pQ2"` 取列、按 `permMN` 8 列写 CSV；只在 1.38.0 上实测过（原因：未在 1.46.0 实跑复核）。
- **[未核实] `10.18129/B9.bioc.ropls` 的 Crossref 题录**：Crossref 返回 404（Bioconductor 包 DOI 不在其注册表），该 DOI 与版本号取自 Bioconductor 包页文本（期刊 DOI `10.1021/acs.jproteome.5b00354` 已 Crossref 核对）。
- **[未核实] 官方 vignette 的 PDF 版**：该路径 404，改取 HTML 版（1.46.0）；包内 `ropls-vignette.Rmd` 是 1.38.0 版本，两版正文未逐字对照（原因：只取得 HTML 一版）。
- **[未核实] 论文 Trygg & Wold 2002 与 Bylesjö 2006 全文**：只取到 Crossref 题录；本手册全部算法语义均引 ropls 官方文档与官方实现、不引论文正文（原因：未下载全文）。
- **[未核实] 真实数据规模下 `permI=100` 的耗时与 `n_permutations` 统计效力**：只读到官方对 `permI` 的文字说明与本地默认值，未实测（原因：未做真实规模性能测试）。
- **[未核实] 本地注释引用的「ropls 事实清单」文档**：项目内检索未见该文档，不得当独立来源（本文一律回溯到官方包页/手册/vignette 与本机 Rd）。

## 5. 主要来源

- [官方] Bioconductor **ropls**包页（release `1.46.0`；本机 `1.38.0` / 3.20），访问 2026-12-18 —— <https://bioconductor.org/packages/release/bioc/html/ropls.html> · <https://bioconductor.org/packages/3.20/bioc/html/ropls.html>
- [官方] ropls **Reference Manual**（`1.46.0`，Date/Publication 2026-12-16）：`opls` 的 Usage/Arguments（`predI=NA`、`orthoI=0`「when set to 0 [default], PLS will be performed」、`crossvalI=7`、`log10L=FALSE`、`permI=20`、`scaleC=["none","center","pareto","standard"][4]`）与 Value（`vipVn`=VIP4,p、`orthoVipVn`=VIP4,o、`summaryDF`、`xZeroVarVi`）—— <https://bioconductor.org/packages/release/bioc/manuals/ropls/man/ropls.pdf>
- [官方] ropls **官方 vignette**（§5.1 过拟合须做标签置换；§5.2「VIP from OPLS models」经典 VIP 不适用于单响应 OPLS、`VIP_j=sqrt(m)|w_j|`、均值平方=1；§5.3.1 两类不平衡偏倚；§5.3.2 多类 "indicative only"）—— <https://bioconductor.org/packages/release/bioc/vignettes/ropls/inst/doc/ropls-vignette.html>
- [官方] 本机 ropls **1.38.0**包内 Rd（`opls`/`getVipVn`/`plot.opls`）与 `formals(ropls::opls)` 只读查询（R 4.4.3）：`orthoI=0`、`predI=NA`、`permI=20`、`crossvalI=7`、`scaleC="standard"`、`log10L=FALSE`；官方 matrix 方法体中的 `(predI+orthoI) > min(dim(x))` → `stop("The sum of 'predI' … exceeds the minimum dimension …")`、`crossvalI > nrow(x)` → `stop("'crossvalI' must be less than the row number of 'x'")`（Rd Arguments 对应句为「The number of samples (rows of 'x') must be at least >= crossvalI」）、零方差删列、`permMN`/`pR2Y`/`pQ2` 置换公式。上述两条判据的边界语义（n = crossvalI 合法、n = 7 可跑）已用极小合成矩阵的**报错/不报错**探针复核，未对任何真实数据拟合。
- [论文] Thévenot 2015 *J Proteome Res* **14(8):3322-3335** `10.1021/acs.jproteome.5b00354`（ropls 官方引用）· Trygg & Wold 2002 *J Chemometrics* **16(3):119-128** `10.1002/cem.695`（OPLS 原始文献）· Bylesjö 2006 **20(8-10):341-351** `10.1002/cem.1006`（OPLS-DA 原始文献）· Galindo-Prieto 2014 **28(8):623-632** `10.1002/cem.2627`（VIP4,p/VIP4,o 出处）· Szymańska 2012 *Metabolomics* **8(S1):3-16** `10.1007/s11306-011-0330-3` · Brereton & Lloyd 2014 **28(4):213-225** `10.1002/cem.2609`（后两条为背景）。
- [本地] `src/tools/statistics/supervised/opls_da.py`、`supervised/_ropls.py`、`supervised/_adapter.py`、`differential/_stats.py`、`univariate/_two_group_core.py`、`src/tool_capabilities.py`、`src/tool_catalog.json` 和 `src/mcp_server/registrations/statistics.py`。历史探针及题录见 `evidence.md`。
