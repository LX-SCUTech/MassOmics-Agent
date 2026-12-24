---
name: statistics_univariate_multi_group
kind: tool_documentation
description: statistics_univariate_multi_group 的 B 参数决策参考——MOA 单变量多组总体检验（>=3 组）的本地契约、参数默认与不可达分支；来源为 scipy 官方文档、BH/KW 方法论文与 MOA 本地实现契约。
tools:
  - statistics_univariate_multi_group
---

# statistics_univariate_multi_group — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 → 包装 `src/mcp_server/registrations/statistics.py::statistics_univariate_multi_group_tool` → 唯一实现
  `src/tools/statistics/univariate/multi_group.py::run_multi_group_test`（`:98`）。**[本地]**
- 后端：**上游官方软件 SciPy 1.17.1**（`scipy.stats.f_oneway` / `scipy.stats.kruskal`，逐特征调用）**[官方]** +
  MOA 负责矩阵与设计校验、组序、结果表及审计。BH-FDR 复用 `univariate/_two_group_core.py::bh_fdr`。**[本地]**
  `requires_external_runtime=false` 的真实含义：**不调用 R/ropls、不读外部文件、无外部数据资源**，只需本机
  scipy/numpy/pandas 可导入。**[本地]**
- 可达分支：**2 条**，由 `test_method` 选择。catalog 的 `aliases=["one-way ANOVA","Kruskal-Wallis"]` 是
  **自然语言别名，不能作为 `test_method` 传入**（硬校验元组，无别名容忍）。**[本地]**
- 归属：F/H 统计量与 p 值属上游 **[官方]**；「≥3 组门槛、组名字典序、`fc_definition` 恒 `not_applicable`、
  全量 BH-FDR」属 **[本地]**——**不要**把这条编排说成 scipy 官方功能。

## 2. 参数

MCP 暴露 **12** 个参数（5 必填 / 7 可选）。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `table` | 必填 | — | 已处理矩阵（行=样本、列=特征）；契约要点见 §3.1 |
| `feature_ids` | 必填 | — | 长度=列数，且**列名必须逐位等于它**（不自动重排） |
| `rows` | 必填 | — | 每样本组标记；**观察到的不同组数 ≥3**，每组 ≥ `min_group_size`；组序**字典序**（非出现序） |
| `feature_namespace` | 必填 | — | 身份串（纯空白 → `ValueError`）；**仅审计，不参与计算** |
| `contrast_id` | 必填 | — | 同上；**不改变计算** |
| `sample_ids` | 必填 | — | 由执行器绑定真实样本名，顺序与矩阵一致，非空且唯一。 |
| `view` | 必填 | — | `linear` 或 `scaled`。执行器核对来源，能唯一确认时沿用，否则由 B 明确选择。 |
| `test_method` | `"one_way_anova"` | scipy 默认签名见 §3.3 | 唯一改 scipy 函数的分支；其他值 `ValueError` |
| `fdr_method` | `"fdr_bh"` | scipy 侧无对应 | **仅 `"fdr_bh"` 合法** ⇒ **不支持 `by`（Benjamini-Yekutieli）** |
| `min_group_size` | **`2`** | scipy 对 KW 的经验提示是「每组 ≥5」**[官方]** | `< 2` → `ValueError`；单位是**每组样本个数** |

**本入口不开放**：`equal_var`（无法切 Welch ANOVA）、`nan_policy`（NaN 一律拒绝）、事后比较参数、显著性阈值参数、
平衡性/功效参数、跨调用校正族管理。输出侧两个参数：`output_dir`（仅当 `outputs_csv` 非 `None` 时校验，必须
**已存在**）、`outputs_csv`（相对 `output_dir` 的纯文件名，**拒绝覆盖**）。**[本地]**

## 3. 关键约束与易错点

**3.1 输入矩阵契约**（与 `statistics_univariate_two_group` 共享，主责见其手册）：只接收已处理矩阵，不做
log/标度/中心化/填补；本入口更严的一条是**任一 NaN/Inf 即整体 `ValueError`**（`np.isfinite().all()`）。**[本地]**

**3.2 输入尺度**  执行器按 `view` 选择并核对矩阵。入口记录 `meta.view`，计算不再变换数据。
执行器把本入口的
`outputs_csv` **钉死为 `differential_feature_table.csv`**，而该文件拒绝覆盖 ⇒ **同一运行目录重跑会
`FileExistsError`**；`artifact_bridge.py:171-176` 另要求 roles 非空且生物样本 ≥2（MCP 直调时不检查）。**[本地]**

**3.3 scipy 调用零关键字参数 ⇒ 等方差假设**：`multi_group.py:167/169` 为 `sp_stats.f_oneway(*columns)` /
`sp_stats.kruskal(*columns)`，**无任何关键字参数**（本轮 spy 确认 kwargs 恒为 `{}`）⇒ `f_oneway` 取官方默认
`equal_var=True`（该参数 **1.16.0 起才有**）⇒ **标准等方差单因素 ANOVA，不是 Welch ANOVA**。本机 scipy 1.17.1
签名读回 `f_oneway(*samples, axis=0, equal_var=True, nan_policy='propagate', keepdims=False)`。
**⚠️ `multi_group.py:125` 的 docstring 写「`one_way_anova` 为 scipy.stats.f_oneway（不假定等方差）」——与实现
相反，属文档缺陷，禁止照抄。** **[本地]+[官方]**

**3.4 无事后两两比较**：本入口只给总体检验（omnibus）。结果表 15 列**无组对列、无方向、无 FC**（`fc_definition`
恒 `"not_applicable"`）；`group_means` 是**各组算术均值**（`:.10g`），属描述性数字、**不是对比统计量**，不能据其
大小判断哪组不同；`meta.contrast_definition` 自陈 omnibus、无 pairwise direction。官方明文：「rejecting the null
hypothesis does not indicate **which** of the groups differs. **Post hoc comparisons between groups are
required**」**[官方]**。本机 scipy 有 `tukey_hsd`/`dunnett` 但**未接线**；`scikit_posthocs`（Dunn 类 KW 事后检验）
与 `pingouin` **未安装**。显著后要定位差异组须由 B 另起 `statistics_univariate_two_group`（显式 `group1`/`group2`）
逐对重跑，并自行管控跨对比的多重比较。**[本地]+[官方]**

**3.5 `nan_policy` 不可达；常数特征只给 NaN 且不转呈警告**：NaN/Inf 在 `_as_matrix` 就被拒 ⇒ scipy 的
`omit`/`raise` 永不可选；缺失值责任在上游（`pre_statistics_*_pipeline` 的填补/过滤）或由 A 显式排除样本。
某列全同 → 不报错、不警告，`statistic/pvalue/padj` 均为 `nan`（实测：`one_way_anova` warnings=[]；
`kruskal_wallis` 只冒出 scipy 内部 `invalid value encountered in scalar divide`，MOA 不捕获、不在结果里转呈）；
scipy 官方文档记载会发 `ConstantInputWarning`/`RuntimeWarning` **[官方]** ⇒ 调用方无法区分「输入常数」与其他原因。**[本地]+[官方]**

**3.6 无方差齐性 / 正态性检查，也无逃生口**：全文无 `levene`/`bartlett`/`fligner`、无 Shapiro/Anderson，
`meta` 无相关字段，`test_method` 枚举亦无 Welch / Alexander–Govern 取值；scipy 官方文档列出的 ANOVA 三条假设
（独立、正态、等方差）全由调用方自负。**[本地]+[官方]**

**3.7 `min_group_size` 默认 2 是程序默认，不是官方建议**：scipy 对 KW 明写「样本数不能太小，**典型规则是每组
至少 5 个测量**」**[官方，系经验提示而非强制阈值]**；本地默认 2 低于该提示，实测每组 n=2 时 `kruskal_wallis`
正常返回数值、无警告。本入口也不检查/不要求组间样本量平衡。**[本地]**

**3.8 组序字典序**：`rows=["Z","Z","A","A","M","M"]` → `groups="A;M;Z"`；结果表 `groups`/`group_n`/`group_means`
三列段序均按此字典序（非出现序）。**[本地]**

**3.9 BH-FDR 与跨调用**（方法本体见 `statistics_univariate_two_group`）：`bh_fdr` 与 R `p.adjust(method="fdr")`
**本地复算数值一致**（n=2 max|diff|=0；n=25 = 1.11e-16，1 ULP；R 4.4.3 在
`<conda_env>/moa/bin/Rscript`，**不在 PATH**）——**本地复算证据、非官方保证**；MOA 注释
「已实测 max|diff|=0」在多并列输入时措辞偏强。校正分母是**非 NaN 的 p 值个数**（常数特征不入分母），
`meta.fdr_scope="all tested features"` 须按此实测解读。**无跨调用校正族管理**：同一批特征多次跑（不同
`test_method`/`contrast_id`）时各次 `padj` **不可比**。**[本地]+[论文]**

**3.10 输出契约**：`outputs_csv=None` → 行内 JSON 表（`INLINE_TABLE_LIMIT=1000`，超限必须落盘）；非 `None` →
必须先给已存在的 `output_dir`，写出并返回 `csv_path`+`sha256`+`rows`；文件名含路径分隔符 → `ValueError`。
结果表 15 列（`n`/`n_groups`/`min_group_n`/`group_n`/`group_means`/`fc_definition` 等）与 `meta` 18 键
（含 `supervised_model_called=false`、`pls_called=false`）为 MOA 自有 schema；公共列义见 `statistics_univariate_two_group`。**[本地]**

## 4. 未核实

- **[未核实] scipy 1.17.1 的版本化官方页**：`docs.scipy.org/doc/scipy-1.17.1/...` 两页均 **HTTP 404**
  （1.17.0 / 1.18.0 为 200）⇒ 上游默认与引文改以 1.17.0 + 1.18.0 交叉印证，并以本机 `inspect.signature`
  读回为最终依据——**不代表官方未说明**。
- **[未核实] 未在真实数据上执行本入口**（纪律禁止执行真实分析程序）：§3 全部来自源码阅读 + 合成矩阵（6×3）
  函数级探针；真实数据上的耗时、内存、稀疏/并列结构下的行为未实测。
- **[未核实] Kruskal & Wallis 1952、Benjamini & Hochberg 1995、Welch 1951 三篇全文未取回**（Crossref 题录已核，
  DOI 见 `evidence.md`）⇒ 本文不引用其中具体公式表述或数值；Welch 1951 仅对 `equal_var=False` 适用。
- **[未核实] R 交叉验算的覆盖范围**：只比对 2 组合成 p 向量（n=2、n=25），未覆盖极端量级（如 1e-300）与
  `p.adjust(n=)` 显式指定 m 的情形，也未下载 CRAN 网页版 `p.adjust` 文档（用 R 自带帮助文本替代）⇒ **不构成
  全量等价证明**。**Fisher 1925 一手题录**亦未定位（Crossref 只返回衍生条目）；ANOVA 依据以 scipy 文档为准。
- **[未核实] 视图对两方法的实质影响**（ANOVA 对 log/标度敏感、KW 对单调变换不变）属方法学推断，**未实测**。

## 5. 主要来源

- [官方] SciPy 手册 `scipy.stats.f_oneway`（v1.17.0 / v1.18.0 / v1.16.0；`equal_var` 自 1.16.0 起、
  `ConstantInputWarning`、ANOVA 三条假设）与 `scipy.stats.kruskal`（v1.17.0：H「corrected for ties」、
  「Post hoc comparisons … are required」、「A typical rule is that each sample must have at least 5
  measurements」），访问 2026-12-18 ——
  <https://docs.scipy.org/doc/scipy-1.17.0/reference/generated/scipy.stats.f_oneway.html>
- [官方] SciPy 手册 `false_discovery_control`（`method='bh'|'by'`，本入口未采用）、`tukey_hsd`、`dunnett`
  （本入口未接线），v1.18.0，访问 2026-12-18
- [论文] Kruskal WH & Wallis WA, *Use of Ranks in One-Criterion Variance Analysis*, JASA 1952;**47**(260):583-621,
  **10.1080/01621459.1952.10483441**；Benjamini Y & Hochberg Y, *Controlling the False Discovery Rate*,
  JRSS-B 1995;**57**(1):289-300, **10.1111/j.2517-6161.1995.tb02031.x**；Welch BL, *On the Comparison of Several
  Mean Values*, Biometrika 1951;**38**(3/4):330, **10.2307/2332579**（仅 `equal_var=False` 路径）
- [本地] `src/tools/statistics/univariate/multi_group.py`、`src/mcp_server/registrations/statistics.py` 与
  `_result.py`、`src/tools/statistics/univariate/_two_group_core.py::bh_fdr`、`src/tool_catalog.json`、
  `src/module_handoff.py:23,296-302`、`agent_b/artifact_bridge.py:171-176`；题录、逐行定位与未核实原因见 `evidence.md`。
