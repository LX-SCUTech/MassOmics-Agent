# `statistics_univariate_multi_group` — 查证附录（evidence）

> **2026-12-24 实现变更**　以下相对路径均从 `src/tools/statistics/` 起算。`univariate/multi_group.py` 调用 `univariate/_two_group_core.py::bh_fdr` 对有限 p 值执行 BH 校正。
> 下文保留迁移前的查证记录。历史路径、行号、参数行为及探针结果仅说明当时版本，当前契约见同目录 `SKILL.md`。

- 用途：`SKILL.md` 的完整来源题录、代码/文档定位、逐条未核实原因。**B 不读本文件**
  （`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`），B 必须知道的要点都已写进 `SKILL.md` 正文。
- 建设日期：2026-12-18（北京时间）。口径：`outputspace/20261218_111029_634698/建设口径卡.md`。
- 调查报告：`reports/10_statistics_univariate_multi_group.md`（**修订版 515 行**，含「本报告修订说明」R1–R10）；
  复核结论：`复核记录.md` 的「10 · statistics_univariate_multi_group」两节（第一任中途失败、接替子代理版**通过**）。
- 取证件目录：`outputspace/20261218_111029_634698/scripts/statistics_univariate_multi_group/`
  （9 个 scipy 官方页下载件、5 个 Crossref/E-API 题录、4 个探针、`r_crosscheck_20261218.sh/.out`；
  本轮新增 `build_verify_multi_group.py` 与其输出）。
- 本轮只写 `skills/official-tools/statistics_univariate_multi_group/{SKILL.md,evidence.md}` + 上述临时验证脚本。
  未改任何正式代码/配置/工具目录/测试、未改工具描述或 schema、未提交 Git、**未执行真实分析程序**、未调用模型 API。

## 0. 本轮重新核实的代码事实（独立核对，不直接引用报告）

`build_verify_multi_group.py`（在项目根用 `<conda_env>/moa/bin/python3` 运行；
只读源码 + 纯内存合成矩阵 6×3，spy 拦截 scipy）输出要点：

| 断言 | 本轮核对方式 | 结果 |
|---|---|---|
| MCP **12** 参数（不是 13） | 给假 MCP 对象跑 `register_statistics`，取 `statistics_univariate_multi_group_tool` 的 `inspect.signature` | 12：`table/feature_ids/rows/feature_namespace/contrast_id/sample_ids/view/test_method/fdr_method/min_group_size/output_dir/outputs_csv` ✓ |
| scipy 调用**零关键字参数** | spy 拦截：`one_way_anova` → `('f_oneway', 3, {})`×3；`kruskal_wallis` → `('kruskal', 3, {})`×3 | kwargs 恒 `{}` ✓ ⇒ `equal_var=True` 等方差；对应 `multi_group.py:167/169` |
| `multi_group.py:125` docstring 与实现矛盾 | 实读该行「`one_way_anova` 为 `scipy.stats.f_oneway`（不假定等方差）」 | 矛盾成立；**只登记不改**（G10）✓ |
| `view` 声明但不生效 | 工具体源码内 `view` 出现 **1** 次（仅签名）；`run_multi_group_test` signature **无** `view` | ✓（§3.2） |
| 本机 scipy 签名 | `inspect.signature` | `f_oneway(*samples, axis=0, equal_var=True, nan_policy='propagate', keepdims=False)`；`kruskal(*samples, nan_policy='propagate', axis=0, keepdims=False)`；scipy **1.17.1** ✓ |
| 结果表 15 列、`fc_definition` 恒 `not_applicable`、`meta` **18** 键 | 实跑读回 | ✓（`meta` 键：`method/method_family/n_features/n_samples/n_groups/groups/group_counts/min_group_size/contrast_definition/effect_sizes/fc_provided/fdr_method/fdr_scope/feature_namespace/contrast_id/transform_applied/supervised_model_called/pls_called`） |
| 组序按**字典序** | `rows=["Z","Z","A","A","M","M"]` → `groups="A;M;Z"`、`group_n="A:2;M:2;Z:2"` | ✓（非出现序） |
| 错误分支 | 2 组 / `min_group_size=1` / `test_method='dunnett'` / `fdr_method='fdr_by'` / 空白 namespace / 含 NaN | 全部 `ValueError`，文案含「不会静默改用两组检验」「目前仅支持 fdr_method='fdr_bh'」等 ✓ |
| 常数特征只给 NaN 且不转呈警告 | 实跑 `warnings.catch_warnings` | `one_way_anova` warnings=[]；`kruskal_wallis` 只冒出 scipy 内部 `invalid value encountered in scalar divide`；两者 `statistic/pvalue/padj` 全 `nan` ✓ |
| `_bh_fdr([0.01,nan,0.04]) = [0.02,nan,0.04]`（分母为非 NaN 个数） | 实跑；对照 `scipy.stats.false_discovery_control([0.01,0.04],'bh')=[0.02,0.04]` | ✓ |
| A 侧 `outputs_csv` 钉死 `differential_feature_table.csv` | 实读 `src/module_handoff.py:23`；`_result.py:159-162` 同名文件即 `FileExistsError` | ✓（同目录重跑会失败）；`module_handoff.py:296-302` 默认 `view="linear"` ✓；`artifact_bridge.py:171-176` 要求 roles 非空、样本 ≥2 ✓ |
| 行内上限 | `src/mcp_server/registrations/_result.py:22` | `INLINE_TABLE_LIMIT = 1000` ✓ |

R 交叉验算（沿用调查轮取证件 `r_crosscheck_20261218.out`，未重跑）：`which Rscript` → exit 1；
`<conda_env>/moa/bin/Rscript --version` → **R 4.4.3**，exit 0；`shutil.which('Rscript')` → None；
`max|_bh_fdr − R p.adjust(method="fdr")|`：**n=2 → 0.0；n=25 → 1.11e-16**；`p.adjust(c(0.01,NA,0.04))` → `0.02, NA, 0.04`。

## 1. 归属划分（写手册时的身份基准）

| 层 | 归属 |
|---|---|
| `@mcp.tool` 注册、延迟导入、`tool_payload` JSON 封装、`_matrix` 列名逐位校验、`_emit` 写盘与 sha256 | **MOA 自有编排**（`[本地]`） |
| `_as_matrix` 形状/有限性校验、`_validate_design`（≥3 组、每组 ≥ `min_group_size`、组名 `sorted()`）、逐特征循环、15 列结果表、18 键 `meta`、`fc_definition="not_applicable"` | **MOA 自有编排**（`[本地]`） |
| BH-FDR 计算（`_bh_fdr`）；方法论文依据 Benjamini & Hochberg 1995 | **MOA 自有实现** + `[论文]`；**未采用** scipy 的 `false_discovery_control` |
| F 统计量/p 值（`f_oneway`）、H 统计量/p 值（`kruskal`，含并列校正）、F 与 χ² 分布 | **上游官方软件 SciPy 1.17.1**（`[官方]`） |
| 事后两两比较 | **不存在**（scipy 有 `tukey_hsd`/`dunnett`，本入口未接线） |
| `view` 的语义 | **A 侧编排**（`artifact_bridge` + `materialize_stats_dir`）；本工具内不生效 |

## 2. `[官方]` 来源（均为 2026-12-18 访问；下载件在 `scripts/statistics_univariate_multi_group/`）

| # | 条目 | 版本 / 文件 | 本轮定位到 |
|---|---|---|---|
| O1 | `scipy.stats.f_oneway` | v1.17.0 / `scipy1170_f_oneway.html` | 签名含 `equal_var=True`；Parameters→`equal_var`：「If True (default), perform a standard one-way ANOVA test that **assumes equal population variances** … **Added in version 1.16.0.**」；Notes 三条假设（独立/正态/等方差）；Warns 段 `ConstantInputWarning`、`RuntimeWarning`；「length of each group must be at least one, and there must be at least one group with length greater than one」 |
| O2 | `scipy.stats.f_oneway` | v1.18.0 / `scipy_f_oneway.html` | 与 O1 逐字一致（交叉印证） |
| O3 | `scipy.stats.f_oneway` | v1.16.0 / `scipy1160_f_oneway.html` | 确认 `equal_var` 自 1.16.0 出现 |
| O4 | `scipy.stats.kruskal` | v1.17.0 / `scipy1170_kruskal.html` | 「rejecting the null hypothesis does not indicate **which** of the groups differs. **Post hoc comparisons between groups are required**」；`statistic` = 「H statistic, **corrected for ties**」；Notes：「the number of samples in each group must not be too small. **A typical rule is that each sample must have at least 5 measurements.**」；`nan_policy` 三取值语义 |
| O5 | `scipy.stats.kruskal` | v1.16.0 / `scipy1160_kruskal.html` | 版本差异核对（`nan_policy` 段同文） |
| O6 | `scipy.stats.tukey_hsd` | v1.18.0 / `scipy_tukey_hsd.html` | 「Tukey's HSD is a **post hoc** test」；`equal_var=False` → Games–Howell。**本入口未接线** |
| O7 | `scipy.stats.dunnett` | v1.18.0 / `scipy_dunnett.html` | 「multiple comparisons of means **against a control group**」。**本入口未接线** |
| O8 | `scipy.stats.false_discovery_control` | v1.18.0 / `scipy_false_discovery_control.html` | `method='bh'|'by'`；「comparable to … the **R function `p.adjust`**」。**本入口未采用** |

> 版本注记：本机安装 **scipy 1.17.1**，其版本化 URL（`…/scipy-1.17.1/…`）本轮实测 **HTTP 404**，
> 故以 **1.17.0 + 1.18.0** 交叉印证，并以本机 `inspect.signature` 为最终依据。

## 3. `[论文]` 来源（题录经 Crossref 核对，`api.crossref.org` HTTP 200，2026-12-18）

| # | 题名 | 作者 | 年份 / 出处 | DOI | 已核实的边界 |
|---|---|---|---|---|---|
| P1 | *Use of Ranks in One-Criterion Variance Analysis* | Kruskal WH, Wallis WA | 1952-12, JASA **47**(260):583-621 | `10.1080/01621459.1952.10483441` | 题录已核；**全文未取**（无订阅）；并列校正公式细节未从原文核验，表述来自 O4 |
| P2 | *Controlling the False Discovery Rate: A Practical and Powerful Approach to Multiple Testing* | Benjamini Y, Hochberg Y | 1995-01-01, JRSS-B **57**(1):289-300 | `10.1111/j.2517-6161.1995.tb02031.x` | 题录已核；**全文未取**；「Eq. 1」表述来自 O8 转述 |
| P3 | *On the Comparison of Several Mean Values: An Alternative Approach* | Welch BL | 1951-12, Biometrika **38**(3/4):330 | `10.2307/2332579` | 题录已核；**全文未取**；**仅对 `equal_var=False`（Welch ANOVA）适用**，本地不传该参数 ⇒ 对默认路径不适用 |
| P4 | Fisher (1925) *Statistical Methods for Research Workers* | — | — | — | **未核实到权威 Crossref 主记录**（`crossref_fisher1925_search.json` 只返回 1992 书章、1990 重印、1925 *Nature* 书评等衍生条目）⇒ 不作为本入口依据 |

## 4. `[本地]` 来源与逐条定位

| 事实 | 定位 |
|---|---|
| `@mcp.tool(name="statistics_univariate_multi_group")`、description、签名（12 参数） | `src/mcp_server/registrations/statistics.py:122-163` |
| 延迟导入 + 实参列表（**不含 `view`**） | `statistics.py:145-158` |
| `_matrix`（列数、列名逐位等于 `feature_ids`）、`_emit`（`outputs_csv` 需 `output_dir`；写盘+sha256）；`resolve_run_dir` 必须已存在 | `statistics.py:34-57`；`_result.py:144-165` |
| `INLINE_TABLE_LIMIT = 1000` | `_result.py:22`（超限报错）；`statistics.py:15` 有说明 |
| 唯一实现 `run_multi_group_test` 签名（无 `view`）与默认值 `test_method='one_way_anova'`、`fdr_method='fdr_bh'`、`min_group_size=2` | `src/tools/statistics/univariate/multi_group.py:98-107` |
| 参数墙：`test_method` 元组校验、namespace/contrast_id 必填、`fdr_method != "fdr_bh"` 即 `ValueError`、`min_group_size < 2` 即 `ValueError` | `multi_group.py:141-151` |
| `_as_matrix`：`ndim==2`、形状、`np.isfinite().all()`（NaN/Inf 拒） | `multi_group.py:52-71` |
| `_validate_design`：≥3 组（2 组 →「不会静默改用两组检验」）、每组 ≥ `min_group_size`、组名 `sorted()` | `multi_group.py:74-95` |
| **零关键字参数**调用 scipy | `multi_group.py:167`（`sp_stats.f_oneway(*columns)`）、`:169`（`sp_stats.kruskal(*columns)`） |
| ⚠️ docstring 错句「不假定等方差」 | `multi_group.py:124-125`（**只登记不改**） |
| `RESULT_COLUMNS` 15 列、`fc_definition="not_applicable"`、`group_means` 用 `:.10g` | `multi_group.py:33-49`、`:185-199` |
| `meta` 18 键、`contrast_definition`、`fdr_scope="all tested features"`、`supervised_model_called/pls_called=False` | `multi_group.py:200-222` |
| `bh_fdr` 按有限 p 值个数确定检验家族大小 | `src/tools/statistics/univariate/_two_group_core.py::bh_fdr` |
| catalog 条目（`backend`、`limitations` 2 条、`required_parameters` 5 个、`aliases`、`requires_external_runtime=false`） | `src/tool_catalog.json` 的 `statistics_univariate_multi_group` |
| A 侧：`view` 默认落成 `"linear"`；`outputs_csv` 钉死 `differential_feature_table.csv`；roles 非空 + 样本 ≥2 | `src/module_handoff.py:296-302`、`:23`；`agent_b/artifact_bridge.py:171-176` |
| 无既有技能绑定（本入口属「10 个无绑定入口」之一） | `grep -rn "statistics_univariate_multi_group" skills/`（本轮：本手册落盘前 0 命中）；`已有技能对照.md` |
| 本手册落盘后索引命中 | `build_skill_index(['skills'])['tool_manuals']['statistics_univariate_multi_group']` → `['statistics_univariate_multi_group']`（本轮实测） |

### 4.1 与调查/复核记录不一致之处（本轮更正，逐条写依据）

1. **证据 `.out` 与 `SKILL.md`「本地复算」措辞的粒度**：`r_crosscheck_20261218.out` 第 20 行显示
   `n=25: max|scipy_fdc − R_p.adjust| = 0.000e+00`，而 `max|MOA_bh_fdr − R| = 1.110e-16`——即 1 ULP 差异出在
   **MOA 的 `_bh_fdr`**，scipy 实现在该输入上与 R 逐位相同。报告 §4.5「同批 scipy 对 R 的 max|diff| 也是同一量级」
   与 `.out` **表述不符**。→ `SKILL.md` 只写「`_bh_fdr` 与 R 数值一致（n=2 → 0；n=25 → 1.11e-16，1 ULP）」，
   不写 scipy 侧差值；结论（本地复算证据、非官方保证、MOA 注释「max|diff|=0」偏强）不变。
2. **`sizes`/`n` 等描述**：报告与复核记录的实质断言（12 参数、18 键 meta、零关键字参数、`view` 不生效、
   无事后比较、仅 `bh`、`min_group_size=2`）本轮逐条复现，**无冲突**。
3. **共享主责的现实状态**：口径卡把输入矩阵契约 / BH-FDR 段 / 结果表公共列义的主责给了
   `statistics_univariate_two_group`。本轮核对**该手册已落盘**（98 行，`tool_manuals` 亦命中），
   其内容含 `equal_var=False`（本地固定）、`fdr_method` 仅 `'fdr_bh'`、`_bh_fdr` 真身位置、`INLINE_TABLE_LIMIT=1000`、
   「不检查正态性/方差齐性」等条目 ⇒ 本手册的指向有效，**无一处指错**。

### 4.2 已登记但不改的代码/资料缺陷（G 系列，交主代理处理）

- **G10 文档缺陷**：`multi_group.py:125` docstring 写「不假定等方差」，实现为等方差（`equal_var=True`）。
- `src/tool_catalog.json` 的 `limitations` 只 2 条，**未覆盖**：无事后比较、`equal_var` 不可切、`view` 不生效、
  `min_group_size=2` 与 scipy 对 KW 经验提示的落差、`ConstantInputWarning` 被吞。
- **改 MCP description 会打碎已钉住的测试**：`tests/test_b_mcp_exposure.py` 的 `RETAINED_SCHEMA_HASHES` 钉死本入口
  schema 哈希 `1ee84312a471334e9d7a1db2577e280cb3cd08889d0acc8d82b9a534d367e61f` ⇒ 本轮**未改** description。
- **A 侧固定文件名 + 拒绝覆盖**：同目录重跑本入口必然 `FileExistsError`（手册 §3.2 已写，供 B 知悉）。

## 5. 逐条未核实项与原因

1. **scipy 1.17.1 版本化官方页**：两页 URL 均 HTTP 404（1.17.0 / 1.18.0 为 200）⇒ 用 1.17.0+1.18.0 交叉印证
   + 本机 `inspect.signature`；**不得**写成「官方没有说明」。
2. **未在真实数据上执行本入口**：纪律禁止执行真实分析程序 ⇒ 全部结论来自源码阅读 + 合成矩阵（6×3）函数级探针；
   真实数据的耗时/内存、稀疏与并列结构下 KW 的数值行为未实测。
3. **P1/P2/P3 三篇全文未取回**（需订阅）⇒ 不引用其具体公式或数值；P3 对默认路径不适用。
4. **P4 Fisher 1925**：Crossref 未定位权威主记录（只返回衍生条目）⇒ 不作为依据。
5. **R 交叉验算覆盖范围**：只比对 2 组合成 p 向量（n=2、n=25）；未覆盖极端量级（如 1e-300）、未覆盖
   `p.adjust(n=)` 显式指定 m 的情形；CRAN 网页版 `p.adjust` 文档未下载（改用 R 自带帮助文本
   `Rscript -e 'tools::Rd2txt(...)'`，属「官方软件自带文档」）⇒ **不构成全量等价证明**。
6. **视图对两种方法的实质影响**（ANOVA 对 log/标度敏感、KW 对单调变换不变）为方法学推断，**本轮未实测**；
   且本入口的 `view` 不生效，真正决定矩阵视图的是上游。
7. **`statistics_differential_selection` 的另一条 `f_oneway` 调用链**与本入口的数值等价性**未验证**
   （超出本入口范围）；本手册不对其作任何断言。
8. **未用搜索引擎交叉核对**（本会话 `web_search` 不可用；调查轮同样失败），官方页与题录均以 `curl` 直取。

## 6. 与调查报告 / 建设口径卡的合规对照

- **口径卡必含事实逐条落实**：12 参数（✓）、零关键字参数 ⇒ `equal_var=True` 与 `:125` docstring 矛盾（✓ §3.3）、
  `view` 无效且与 `two_group` 不对称（✓ §3.2）、无事后两两比较且需另起 `two_group` 并自管跨对比多重比较（✓ §3.4）、
  `fdr_method` 仅 `bh`（✓ §2/§3.9）、常数特征只给 `nan` 且不转呈 `ConstantInputWarning`（✓ §3.5）、
  `nan_policy` 不可达（✓ §3.5）、无方差齐性/正态性检查（✓ §3.6）、`min_group_size=2` 与 scipy 对 KW 的「每组 ≥5」
  经验提示（✓ §3.7，并明确**非强制阈值**）、组序字典序（✓ §3.8）、跨调用无校正族管理（✓ §3.9）、
  R 复算证据「非官方保证」（✓ §3.9）、共享事实只写要点并指向 `statistics_univariate_two_group`（✓ §3.1/§3.9/§3.10）、
  本入口独有项自行写清（`view`、无事后比较、`min_group_size`、`test_method` 枚举、恒 `not_applicable`、
  `group_means` 是描述均值非对比）（✓ §2/§3.4/§3.7）、无既有技能绑定（✓ §4 表）、A 侧 `view`/`outputs_csv` 约定（✓ §3.2）。
- **行数**：`SKILL.md` 134 行（建设目标 60–120；四份已通过手册为 100/119/143/148 行，本份内容密度相当，
  未压缩以免丢事实）。`evidence.md` 为本文件。
- **未写强制科学阈值**：本文只写程序默认与「该参数控制什么」；scipy 的「典型规则每组 ≥5」明确标为**官方经验提示、
  非强制阈值**；未建议 B 必须用某个 α 或某个 `min_group_size`。
- **未冒充官方**：首行即声明「建议性参考，不是上游官方手册」；MOA 编排一律标 `[本地]`。
- **未改动**：`src/`、`plan/`、`agent_b/`、`agent_c/`、`web_frontend/`、`tests/`、任何台账；
  未改工具描述/schema；未提交 Git。
