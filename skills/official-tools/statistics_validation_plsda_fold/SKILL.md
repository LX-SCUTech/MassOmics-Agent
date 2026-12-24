---
name: statistics_validation_plsda_fold
kind: tool_documentation
description: statistics_validation_plsda_fold 的 B 参数决策参考——MOA 自有 PLS-DA 折内验证编排（本地设计审计 + 折数门禁 + 本地嵌套折协议），数值核心只调上游 R/ropls 的 opls(orthoI=0)/predict/getVipVn；来源为 ropls 官方文档、方法论文与 MOA 本地实现契约。
tools:
  - statistics_validation_plsda_fold
---

# statistics_validation_plsda_fold — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 `statistics_validation_plsda_fold` → `src/mcp_server/registrations/statistics.py:408-448` →
  适配器 `src/tools/statistics/validation/plsda_fold.py::run_plsda_fold_validation`（119 行，**只做设计审计与门禁**）
  → 唯一实现 `src/tools/statistics/validation/_fold_validation.py::run_fold_preprocessing_validation`。**[本地]**
- 后端：**上游官方软件 R/ropls**（本机 R 4.4.3 + ropls **1.38.0**）只承担
  `ropls::opls(x, y, orthoI=0, permI=0)` + `predict()` + `getVipVn()`；`requires_external_runtime=true`
  的真实含义是「缺 R/ropls 即失败、**不回退** Python 模型」（审计行 `sklearn_used=FALSE`）。**[本地]+[官方]**
- 折内验证在 MCP 异步入口中交由工作线程执行。折数、种子、成分数和置换数必须是范围内的整数，布尔开关必须是布尔值，VIP 阈值必须是有限且非负的数值。**[本地]**
- **不做**：全数据发现模型（`statistics_supervised_pls_da`）、差异筛选（`statistics_differential_selection`）、
  外部/新队列验证、时间效应建模（`statistics_longitudinal_*`）。**[本地]**
- 可达分支：`component_selection`（`fixed` 默认 / `cv`）× `subject_column` 声明与否（`split_unit`）
  × `subject_permutation_exchangeable`（默认 `False`）。ropls 的 `subset` 本地**不传**、`crossvalI` 本地**改**（§3.4）。**[本地]**

## 2. 参数

**MCP 9 个外层参数**（schema 无 enum；`required` 只有 `output_dir`/`metadata_csv`）。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `output_dir` | **必填** | — | 目录**须已存在**；先 `resolve_run_dir`；写 `plsda_validation_module_audit.json`，**已存在 → `FileExistsError`**（同一 run 目录不能重跑本入口） |
| `metadata_csv` | **必填** | — | 须含 `Sample` 列、明确的角色列（`Role` 或 `SampleType` 等）与 `group_column` 列；`Role=="sample"` 是生物样本；`Sample` 必须覆盖插补前矩阵**全部**样本列 |
| `input_dir` | `None` | — | B 绑定 02 本次正式输出，核查处理记录、原始表和测量状态 |
| `preprocessing_input_dir` | `None` | — | B 托管。独立调用可指定过滤和填补前的原始 CSV 或 02 交接目录，不能用填补后表替代 |
| `subject_column` | `None` | — | 声明 → `split_unit="subject"`、折改走「整 subject 入一折」、置换走 subject 模式；`Role=="sample"` 行必须非空 |
| `time_column` | `None` | — | **只记录 + 完整性校验**（须同给 `subject_column`，否则 `ValueError`）；**不参与**折/建模/置换 |
| `group_column` | `"Group"` | — | **只能等于 `"Group"`**，其它值 `ValueError`（实质是只读门禁，不能换列） |
| `subject_permutation_exchangeable` | `False` | — | 受试者交换性声明；只接受布尔值；`False` 时置换**静默不执行**（§3.2） |
| `parameters` | `None` | — | 生产者 kwargs 通道；**不得**重复上面 8 个显式字段，否则 `ValueError`（§3.1） |

**`parameters` 内真实可传的键 = `run_fold_preprocessing_validation` 的 kwargs**（**不在** `producer_parameter_contracts` 里）：**[本地]**

| 键 | 默认 | 作用 |
|---|---|---|
| `cv_folds` / `inner_folds` / `seed` | **3** / **2** / **123** | 外层折 / 内层折 / 折分配与置换种子（§3.3） |
| `component_selection` | **`"fixed"`** | `fixed`=固定成分无内层；**只有 `"cv"` 才有内层选 H ⇒ 才算嵌套**；其它值 `ValueError` |
| `pred_components` / `max_components` | **1** / `None` | `fixed` 下的 H（须 `<= len(bio_samples)-1`）；`max_components` 只在 `"cv"` 可用，`fixed` 给出即 `ValueError` |
| `transform_method` / `scale_method` | `"log2p1"` / `"autoscale"` | 仅在 `preprocessor_applies_transform/scale=False`（默认）时由本入口施加或映射 ropls `scaleC`；`scale_method` 只收 `{autoscale,center,none,pareto}`，**不接受 `uv`** |
| `vip_threshold` / `vip_strict` | `1.0` / `False` | 只影响 VIP 稳定性表阈值（`>=` 或 `>`），**不改拟合** |
| `n_permutations` | **0** | 置换次数；0 = 不置换；置换不完整则**不给 p 值** |
| `group_mapping` | `None` | 原始 Group → 分析组映射 |
| `preprocessing_config` | `None` | 透传 `fit_feature_preprocessor`（step6 所有者契约；**未知键 `ValueError`**，含义查 02 `pre_statistics_general_pipeline`） |
| `preprocessor_applies_transform` / `preprocessor_applies_scale` | `False` / `False` | 置 `True` 表示上游已做过该步，本入口不重复 |
| `fit_preprocessor` / `transform_preprocessor` / `state_loader` / `backend` | `None` | 测试注入点；缺组件直接 `RuntimeError`，不降级 |

## 3. 关键约束与易错点

### 3.1 合约与包装层冲突（最容易错）
- `producer_parameter_contracts` 给本入口的 **5 个嵌套键**（`group_column`/`preprocessing_input_dir`/
  `subject_column`/`subject_permutation_exchangeable`/`time_column`）**全部与外层显式字段重名**；
  包装层 `registrations/statistics.py:428-434` 明写 `parameters must not repeat explicit design/input fields` ⇒
  **合约列的键一个都不能放进 `parameters`**（放进去必 `ValueError`）。**[本地]**
- 合约又不列 `**parameters`（`tool_catalog.py:206-222` 排除 `VAR_KEYWORD`）⇒ **真正可传的 19 个 kwargs 不在合约里**；
  合约 `accepts_extra_parameters=true` 只说明「多给的行，但不列名」。**[本地]**
- ⇒ 结论：**折数/成分选择/置换次数等科学参数一律放 `parameters`；5 个设计键一律走顶层字段**。

### 3.2 置换门禁是「几何判定」，不是科学判断（必须慎用）
- `_subject_permutation_eligibility` 按「每 subject 的标签多重集 + 重复样本数」返回
  `blocked` / `not_applicable` / `applicable`（模式 `subject_block` 或 `within_subject`），**无参数可指定模式**。**[本地]**
- **`subject_permutation_exchangeable=False`（默认）不是「拒跑」，而是「静默不做置换」**：
  每条置换行写 `status="blocked"`、`Q2_global=NaN`、`pQ2=None`、`n_permutations_valid=0`，**调用仍返回成功**。**[本地]**
- **相同重复数 ≠ 可交换**：本轮复测（`scripts/statistics_validation_plsda_fold/verify_doc_probe*.py`）——
  「每受试者 2 个重复、同组」被判 `applicable/subject_block`，`_permute_subject_labels` 在 400 个 seed 中 **333 个改动了标签**
  （报告记为 218/400，同结论不同构造）；同层内确实发生了跨受试者的组标签互换。
  ⇒ **配对/交叉/纵向设计上开 `subject_permutation_exchangeable=True` 会被无告警放行，而该置换在方法学上不成立**。**[本地]**
- `subject_column` 不声明时置换走样本级 `rng.permutation`，**没有任何交换性门禁**（同受试者的样本可互换）。**[本地]**
- 门禁只查形状，不查「研究设计是否允许交换」——这条科学判断**只能由 B 自己做**。

### 3.3 折数与样本量
- 三道门禁来自**不同**代码：`cv_folds` 按**生物样本数**（`min(class_counts)`，`_fold_validation.py:1643-1647`）；
  声明 `subject_column` 后另有按**独立 subject 数**（`_subject_folds`，`_ropls.py:291-296`，**更严**）；
  `inner_folds` **只有 `>=2` 的下界、无上界检查**（调大不报错，只会让整次 `available=False` 或让某些外层折选不出 H）。**[本地]**
- 算术示例：二组、每组 10 个生物样本、每人 2 次重复（每人一个组）→ 样本级上限 10、**subject 级上限 5**。
- 另有 `每组 >= 2` 个生物样本、`类数 >= 2`、`pred_components <= len(bio_samples)-1`、训练折秩上限
  `min(n_train-1, n_features_train)`。**[本地]**
- 折分配是可复现的**确定性轮转**（`numpy.default_rng(seed)`，同 seed 同结果），不是每次重抽。**[本地]**

### 3.4 ropls 官方语义与本地偏差（官方语义要点见 `statistics_supervised_pls_da`）
- 本地调 `ropls::opls(..., orthoI=0, predI=h, permI=0, crossvalI=max(2,min(7,nrow(Xtrain))), scaleC=…,
  info.txtC="none", fig.pdfC="none")`，**从不传 `subset`**。**[本地]+[官方]**
- **折划分、成分选择、Q2 定义、置换检验、VIP 稳定性全是本地实现**：ropls 官方 `opls()` 只有 `subset`
  （本机 `names(formals(ropls::opls))` 实查），**不做 K 折、不分层、不嵌套**。**[官方]**
- `crossvalI` 本地**自适应**而官方默认 7（官方要求 `nrow(x) >= crossvalI`）⇒ 折模型审计里的 ropls
  `Q2(cum)` **不是官方默认参数下的数字**，且本地**只作对照、从不当作外层 Q2**。**[本地]+[官方]**
- `predI` 本地显式给整数（官方默认 `NA` 自动定阶）；ropls 实际 `pre != h` 即 `stop`（拒绝静默降级）。**[本地]+[官方]**
- 本地 `Q2_outer_global`（全局中心化 one-hot 分母）与 `Q2_outer_trainmean`（每折训练折类均值基线分母）
  **都不是**论文 `Q2 = 1 − PRESS/TSS` 的全样本口径，**两者也不能互相比较或与 ropls `Q2(cum)` 混读**。**[论文]+[本地]**
- 多分类：ropls 官方 vignette §5.3.2 明写多分类 PLS2 结果 **indicative only**，并建议改「逐列建模 + 汇总概率」的外部程序；
  本入口**没有**实现那个外部程序 ⇒ 多分类结果只能作指示。**[官方]**
- `predict()` 返回值本地有探针：返回潜变量分数（与 `fit@scoreMN` 同形）即 `stop`。**[本地]+[官方]**

### 3.5 输入与失败
- `metadata_csv` 的 `Sample` 未覆盖矩阵全部样本列 → `ValueError`；`Role=="sample"` 之外的列被排除；
  `Group` 为 `BK`/`QC` 时被强制当 blank/qc。**[本地]**
- 缺 R/ropls、缺 `step6`/`measurement_provenance` helper → 显式错误；任意外层折失败 → `available=False`
  且 `failures[]` 逐条带 `stage`（`outer_preprocess`/`inner_preprocess`/`inner_rank`/`inner_selection`/
  `r_backend_inner`/`r_backend_outer`/`outer_rank`/`outer_prediction`）⇒ **失败是显式信号，不是 0 或 NaN 的结果**。**[本地]**
- `component_selection="fixed"`（默认）**没有嵌套**（审计自述 `nesting=none (fixed capacity)`）；只有 `"cv"` 是嵌套。**[本地]**
- 置换折的 one-hot 类别空间随该训练折实际出现的类变化（本地特意允许并审计的路径）。**[本地]**
- VIP 稳定性来自**外层训练模型**；缺失于某训练空间的特征**不当 0**；全数据发现模型 VIP 由
  `statistics_supervised_pls_da` 另行产出，**不要互相替代**。**[本地]**

## 4. 未核实

- **[未核实] 真实 R/ropls 折批在本机 1.38.0 下的运行**：授权边界禁止执行真实统计程序，本轮只读代码 + 官方 API 对照；
  「`quit(status=20)` 之后 `tool_payload` 给 B 的实际报错文案」未观测。
- **[未核实] `preprocessing_config` 各键默认与 02 模块是否逐键一致**：本入口只透传，未逐键比对 02 手册
  （其中 `intensity_filter` 默认 `True` 与 02 侧某入口写死 `False` 可能不一致，已登记待确认）。
- **[未核实] 既有技能「旧摘录」三条**（最多 6 个潜变量、按 NMC/AUROC 常选 4–6 个、10000 次置换）：
  在 Szymańska 2012 PMC 全文中**未定位到**对应句子，**不得当默认**。
- **[未核实] ropls 1.38.0 ↔ 1.46.0 的实现层差异**：只比对了官方文档/usage/arguments 与 `predict` 语义，
  未比源码；NEWS 最高条目 1.37.6。
- **[未核实] 真实数据上 `cv_folds`/`inner_folds` 越限时的空折发生率**：只有函数级边界实测，未跑真实分析。
- **[未核实] 台账侧记录**（`<ledger_root>/` 关于本入口的条目）：本轮未读该文件；论文侧结论已由 PMC 全文复核。

## 5. 主要来源

- [官方] Bioconductor **ropls** 包页与 Reference Manual / vignette（release 1.46.0，访问 2026-12-18）
  <https://bioconductor.org/packages/release/bioc/html/ropls.html> · <https://bioconductor.org/packages/release/bioc/vignettes/ropls/inst/doc/ropls-vignette.html>
  （`predI=NA`、`orthoI=0`、`crossvalI=7`、`permI=20`、`scaleC` 四值、`subset` 说明、`predict` Value、多分类 indicative only）；
  3.20 归档页 <https://bioconductor.org/packages/3.20/bioc/html/ropls.html> 对应本机 1.38.0。
- [论文] Szymańska E, et al. 2012, *Metabolomics* 8(S1):3-16, DOI 10.1007/s11306-011-0330-3（双交叉验证 CV2=8/CV1=7、
  3000/2000 次置换；**论文实验设置，不是默认**）<https://pmc.ncbi.nlm.nih.gov/articles/PMC3337399/>。
- [论文] Varma S, Simon R. 2006, *BMC Bioinformatics* 7:91, DOI 10.1186/1471-2105-7-91（嵌套 CV 的偏倚论证：
  「all steps of the algorithm … be repeated in each CV loop」；**嵌套 CV 方法学由本入口承载**）<https://pmc.ncbi.nlm.nih.gov/articles/PMC1397873/>。
- [论文] Westerhuis JA, et al. 2008, *Metabolomics* 4(1):81-89, DOI 10.1007/s11306-007-0099-6（PLS-DA CV 评估）；
  Westerhuis JA, et al. 2008, *Metabolomics* 4(4):293-296, DOI 10.1007/s11306-008-0126-2（DQ²）。
- [本地] `src/tools/statistics/validation/_fold_validation.py`、`plsda_fold.py`、`permutation_design.py`、
  `src/mcp_server/registrations/statistics.py:408-448`、`src/tool_catalog.py:206-222,225-284`、
  `src/tool_catalog.json`（本入口条目）。逐条定位与探针见同目录 `evidence.md`。
