# `statistics_univariate_two_group` — 查证附录（evidence）

> **2026-12-24 实现变更**　以下相对路径均从 `src/tools/statistics/` 起算。两组检验与 BH 校正由 `univariate/_two_group_core.py` 提供，`bh_fdr` 仅纳入有限 p 值。
> 下文保留迁移前的查证记录。历史路径、行号、参数行为及探针结果仅说明当时版本，当前契约见同目录 `SKILL.md`。

- 用途：`SKILL.md` 的完整来源题录、代码/文档定位、逐条未核实原因。**B 不读本文件**
  （`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`），B 必须知道的要点都已在 `SKILL.md` 正文。
- 建设日期：2026-12-18（北京时间）。
- 口径：`outputspace/20261218_111029_634698/建设口径卡.md`；调查报告：`reports/09_statistics_univariate_two_group.md`（已复核）；
  复核结论：`复核记录.md`「09 · statistics_univariate_two_group」一节（结论：通过）。
- 取证件目录：`outputspace/20261218_111029_634698/scripts/statistics_univariate_two_group/`（20 件：5 条 scipy 官方页、
  版本化页、3 条 Crossref DOI 记录、PubMed 查询记录）。
- 本轮新增探针（只读内存、不写运行目录、不调模型、不执行真实分析程序）：
  `scripts/probe09/probe_two_group.py`、`scripts/probe09/probe_two_group_n2.py`（运行环境 scipy **1.17.1**）。
- 本轮只写 `skills/official-tools/statistics_univariate_two_group/{SKILL.md,evidence.md}`；未改任何正式代码、配置、
  工具目录定义、现有测试、台账；未改工具描述/schema（`tests/test_b_mcp_exposure.py` 的 29 个名字与 19 个 schema 哈希不变）；未提交 Git。

## 0. 本轮重新核实的代码事实（独立核对，未直接引用报告）

| 断言 | 本轮核对方式 | 结果 |
|---|---|---|
| 唯一实现 `two_group.py::run_two_group_test`（`two_group.py:133-146` 签名），包装层直接调它 | 实读 `two_group.py` 全文（270 行）与 `registrations/statistics.py:84-120` | 一致 |
| MCP **14 参数**、**5 必填**=`table`/`feature_ids`/`rows`/`feature_namespace`/`contrast_id` | 读 `scripts/tool_snapshot.json` 该条目：14 个参数名逐一列出，与 `statistics.py:85-98` 形参逐一对应 | 一致 |
| `_welch` → `ttest_ind(values1, values2, equal_var=False)`；**未传** `alternative`、**未传** `nan_policy` | 实读 `two_group.py:123-130`；签名里只有 `equal_var=False` | 一致（⇒ 双侧由 scipy 默认 `'two-sided'` 决定） |
| `_mannwhitney` → `mannwhitneyu(values1, values2, alternative="two-sided")`；**未传** `method`、**未传** `use_continuity` | 实读 `two_group.py:117-120` | 一致（⇒ `method='auto'`、`use_continuity=True` 由 scipy 默认决定） |
| **Welch 与 MWU 组序相反**：`test_groups = (block2, block1) if welch_t else (block1, block2)` | 实读 `two_group.py:210`；并运行探针 A/B 验证 statistic 符号 | 一致（探针见 §4.1） |
| 列名实际是 `group2_mean_minus_group1_mean`，取值 `mean2 - mean1` | 实读 `RESULT_COLUMNS` `two_group.py:30-48` 与 `:235` | **一致，但与调查报告/复核记录的写法不同**（见 §6 第 1 条） |
| 列序契约：`list(frame.columns) != list(feature_ids)` 即 `ValueError`（不重排） | 实读 `statistics.py:44-47` | 一致 |
| 全有限值要求：`if not np.isfinite(matrix).all(): raise ValueError` | 实读 `two_group.py:76-79`；探针 F 验证 NaN 与 inf 均被拒 | 一致（⇒ scipy `nan_policy` 不可达） |
| 恰好 2 组：`len(observed) < 2` / `> 2` 都 `ValueError`，`>2` 提示改用 multi_group | 实读 `two_group.py:92-100`；探针 F 验证 1 组/3 组 | 一致 |
| `group1`/`group2` 必须同时给或同时缺省；都缺省 `sorted(observed)`（字典序） | 实读 `two_group.py:101-111`；探针 C 验证 | 一致 |
| Welch 每组 ≥2、MWU 每组 ≥1（本地守卫） | 实读 `two_group.py:197-202`；探针 F 验证 welch n=1 报错 | 一致 |
| `fdr_method` 只接受 `'fdr_bh'` | 实读 `two_group.py:187-189`；探针 F 验证 `'benjamini_hochberg'` 报错 | 一致 |
| 两组与多组共用 BH 校正，有限 p 值计入 m | `univariate/_two_group_core.py::bh_fdr`，历史探针 G 记录 `[0.01, nan, 0.04] → [0.02, nan, 0.04]`（m=2） | 迁移后按同一口径计算 |
| `meta.fdr_scope = "all tested features"` 与上述 m 缩小在边界上不一致 | 实读 `two_group.py:263` 与探针 G | 一致，属**口径不一致**，只登记不改 |
| `linear_view` 双默认：包装层传 `linear_view or view == "linear"`，`view` 默认 `'linear'`；核心函数默认 `linear_view=False` | 实读 `statistics.py:91`、`:114` 与 `two_group.py:145`；探针 E 走真实包装函数验证三档组合 | 一致 |
| `meta` 不记录 `view` 原值 | 探针 E：`'"view"' in payload` → `False`；实读 `meta` 19 个键（`:246-269`）无 `view` | 一致 |
| `fc_provided=False`、无 FC 数值列 | 实读 `two_group.py:260` 与 `RESULT_COLUMNS` | 一致 |
| 全常数特征不预筛 | 实读 `two_group.py:204-214`（无方差过滤/无 skip）；探针 E/E2/E3 | 一致（行为见 §4.3） |
| `outputs_csv` 无 `output_dir` → `ValueError` | 实读 `statistics.py:51-57`；探针 E 验证 | 一致 |
| `INLINE_TABLE_LIMIT=1000` | `src/mcp_server/registrations/_result.py`（常量与 `tool_payload` 判定） | 一致 |
| NaN → JSON `null` | 探针 H：`tool_payload(...)` 输出中 `null` 出现 5 次（3 个特征 × statistic/pvalue/padj 的 NaN 位） | 一致 |

## 1. 归属划分（写手册时的身份基准）

| 层 | 归属 |
|---|---|
| `ttest_ind` / `mannwhitneyu` 的统计量、df、p 值、`auto` 方法选择、连续性校正规则 | **上游官方软件 scipy.stats 1.17.1**（`[官方]`）；本入口不重写任何算法 |
| LAPACK/SVD 无关：只有 numpy 数组运算、pandas 均值与结果表 | numpy 2.4.6 / pandas 3.1.2 |
| 矩阵行内契约、列序==`feature_ids`、全有限值拒绝、组数/组名/样本量守卫、方向约定、`fc_definition` 标记、BH-FDR（复用 `bh_fdr`）、审计 meta、写出与覆盖保护 | **MOA 自有编排**（`[本地]`），不是 scipy 功能 |
| 上游质谱软件（XCMS/MZmine/OpenMS 等） | **无**——本入口不调用任何上游质谱软件 |

## 2. `[官方]` 来源（全部访问 2026-12-18；下载件在 `scripts/statistics_univariate_two_group/`）

| # | 条目 | URL / 本地文件 | 定位到的段落 |
|---|---|---|---|
| S1 | `scipy.stats.ttest_ind` 当前页（header **SciPy v1.18.0**） | `docs.scipy.org_doc_scipy_reference_generated_scipy.stats.ttest_ind.html`；<https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ttest_ind.html> | 签名 `ttest_ind(a, b, *, axis=0, equal_var=True, nan_policy='propagate', ..., alternative='two-sided', trim=0, method=None, keepdims=False)`；`equal_var=True` 为默认（假定等方差），`False`=Welch（Added in 0.11.0）；`nan_policy`：`propagate`/`omit`/`raise`；`alternative` 默认 `'two-sided'`，另有 `'less'`/`'greater'`；`trim` 默认 0（Yuen 截尾 t）；`method` 仅重采样用 |
| S2 | `scipy.stats.mannwhitneyu` 当前页（header **SciPy v1.18.0**） | `docs.scipy.org_doc_scipy_reference_generated_scipy.stats.mannwhitneyu.html`；<https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.mannwhitneyu.html> | 签名 `mannwhitneyu(x, y, use_continuity=True, alternative='two-sided', axis=0, method='auto', *, nan_policy='propagate', keepdims=False)`；`use_continuity` 默认 True（**仅 `method='asymptotic'` 生效**）；`method ∈ {'auto','asymptotic','exact'}`；`'auto'`：`任一样本量 ≤ 8 且无并列 → 'exact'`，否则 `'asymptotic'`；statistic 说明 `U2 = x.shape*y.shape − U1`（statistic 对应第一个样本）；Notes「method 'exact' is recommended when there are no ties and when either sample size is less than 8」；References [1] = Mann & Whitney 1947 |
| S3 | `scipy.stats.ttest_ind` **版本化页 1.16.0** | `scipy-1.16.0-ttest_ind.html`；<https://docs.scipy.org/doc/scipy-1.16.0/reference/generated/scipy.stats.ttest_ind.html> | 同一 `equal_var`/`nan_policy`/`alternative` 段落；该版签名含已弃用位置参数 `permutations`/`random_state`，并注明自 **SciPy 1.17.0** 起上述参数改为 keyword-only |
| S4 | `scipy.stats.mannwhitneyu` **版本化页 1.16.0** | `scipy-1.16.0-mannwhitneyu.html`；<https://docs.scipy.org/doc/scipy-1.16.0/reference/generated/scipy.stats.mannwhitneyu.html> | 同 S2 的 `use_continuity`/`method='auto'` 规则 |
| S5 | 本地运行环境 scipy **1.17.1** 源码/docstring | `<conda_env>/moa/lib/python3.11/site-packages/scipy`（只读 `inspect`） | 实际签名与 S1/S2 一致；内部 `_mwu_choose_method(n1,n2,ties)`：`n1>8 and n2>8 → asymptotic`；有 ties → asymptotic；否则 exact ⇒ 与 S2/S4 的官方表述语义等价 |
| S6 | 版本化 URL 探测 | HEAD 探测 `scipy-1.17.1`/`scipy-1.17` 均 **404**；`1.16.0`/`1.15.0`/`1.14.0` 200 | 1.17.x 版本化文档不可访问（见 §5 未核实 1） |
| S7 | `scipy-1.11.0-*`、`scipy-1.12.0-*`（辅助探测） | 同名本地文件 | 1.12.0 `ttest_ind` 抓取被截断（curl exit 28），**未采用** |

> 本入口所有 scipy 调用都是关键字参数（`equal_var=False`、`alternative="two-sided"`），不受 1.17 起 keyword-only 变化影响。

## 3. `[论文]` 来源（Crossref REST 逐 DOI 核对，2026-12-18；本地 JSON 已重读）

| # | 题名 | 作者 | 年 | 期刊/卷/页 | DOI | 备注 |
|---|---|---|---|---|---|---|
| P1 | *The Generalization of `Student's' Problem when Several Different Population Variances are Involved* | B. L. Welch | 1947-01 | Biometrika 34(1/2): **28**（Crossref 起始页） | **10.2307/2332510** | 题录已核；**页码范围两源不一致**：Crossref 只给 28，PubMed PMID 20287819 记 34:28-35。scipy 文档未直接引该 DOI |
| P2 | *On a Test of Whether one of Two Random Variables is Stochastically Larger than the Other* | H. B. Mann, D. R. Whitney | 1947-03 | The Annals of Mathematical Statistics 18(1): 50-60 | **10.1214/aoms/1177730491** | 题录已核；**scipy 文档 S2/S4 References [1] 直接引用此文** |
| P3 | *Controlling the False Discovery Rate: A Practical and Powerful Approach to Multiple Testing* | Yoav Benjamini, Yosef Hochberg | 1995-01-01 | J. R. Stat. Soc. Series B 57(1): 289-300 | **10.1111/j.2517-6161.1995.tb02031.x** | 题录已核；PubMed 未收录该 DOI（esearch 0 条），按 Crossref 采信 |

**三篇论文全文均未下载**（未获得 HTTP 200 的全文来源；Crossref 只给元数据）⇒ `SKILL.md` 中未引用任何论文正文数值或公式表述。
附带的 bibliographic 搜索确认 P1/P2/P3 为各自主题首条命中；未把 Welch 1938（Biometrika 29:350，10.2307/2332010）当本入口依据。

## 4. `[本地]` 逐条定位 + 本轮探针记录

### 4.1 定位表

| 事实 | 定位 |
|---|---|
| 注册与 description | `src/mcp_server/registrations/statistics.py:74-83` |
| MCP 包装签名（14 参数） | `statistics.py:84-99` |
| `_matrix()` 列数/列序/行数校验；`sample_ids` 缺省 `row0..rowN-1` | `statistics.py:34-48` |
| `_emit()`：`outputs_csv is None → {"table": frame}`；缺 `output_dir` 报错；`write_frame` 拒绝覆盖 | `statistics.py:51-57` |
| 包装层 `linear_view=linear_view or view == "linear"` | `statistics.py:114` |
| `_matrix` 之后 `frame.to_numpy(dtype=float)` 传入 | `statistics.py:103-104` |
| catalog 条目（`module=03_statistics`、`submodule=univariate`、`backend`、`requires_external_runtime=false`、`limitations`） | `src/tool_catalog.json` 的 `statistics_univariate_two_group` 条目 |
| `TWO_GROUP_TEST_METHODS`、`RESULT_COLUMNS`（17 列）、`CONTRAST_DEFINITION`、两条 `FC_DEFINITION_*` | `two_group.py:27`、`:30-48`、`:51-54`、`:57-58` |
| 有限性检查、组数/组名解析、样本量守卫、组序、BH 调用、均值与差、结果表与 meta | `two_group.py:61-80`、`:83-114`、`:195-202`、`:210`、`:217-219`、`:221-245`、`:246-269` |
| `_welch` / `_mannwhitney` | `two_group.py:123-130` / `:117-120` |
| `bh_fdr` 计算 padj、排除非有限值、单调化、截到 1 | `src/tools/statistics/univariate/_two_group_core.py::bh_fdr` |
| 矩阵契约与「不读文件/不做 log」的模块级声明 | `two_group.py:1-16` |
| 上游 02 的「已处理矩阵」约定 | `src/tools/statistics/README.md:16-19` |

### 4.2 三个易错点的实证（探针输出）

- **方向**：数据 `group1='A'`、`group2='B'`，特征 f1 的 `mean_group1=2.0`、`mean_group2=10.0` ⇒
  `group2_mean_minus_group1_mean=+8.0`，Welch `statistic=+9.797959`（= mean2−mean1 方向）；f2 反之 ⇒ `-18.0` / `-3.102219`。
  显式反向给 `group1='B', group2='A'` ⇒ 列值为 `[-8.0, +18.0]`（**该列随 `group1/group2` 方向翻转，务必与你的对照约定对齐**）。
  缺省时 `sorted(['A','B'])` → `group1='A', group2='B'`（字典序）。
- **Welch 与 MWU 组序相反**：同数据 MWU `statistic` 为 `0.0`（f1，与 group1 对应）与 `9.0`（f2）；
  MWU 的 `statistic` 是**无符号** U，group1 在前。
- **`linear_view` 双默认**（走真实包装函数，三档实测）：
  `view` 缺省 → `declared_provable`；`view='scaled'` → `not_proven`；`view='scaled' + linear_view=True` → `declared_provable`。
  `meta` 无 `view` 键。核心函数直接调用默认 `linear_view=False` → `not_proven`。

### 4.3 全常数与退化输入（探针 E/E2/E3）

| 输入 | Welch 结果 | MWU 结果 |
|---|---|---|
| 两组同常数（各 n=2/3/4） | `statistic=nan, pvalue=nan` | 3v3：`U=4.5, p=1.0`；1v2：`U=1.0, p=1.0` |
| 两组各为不同常数（各 n=2/3/4） | `statistic=inf, pvalue=0.0` | `U=0.0, p=0.046854`（本例混排后） |

本地实现**无零方差预筛、无特征 skip**；`padj` 对 NaN p 排除（§4.1 的 BH 行）。
上游 02 视图层 `median` 会保留零方差列（`src/tools/pre_statistics/_pipeline.py:1239` 的 `retained_in_linear_view`）⇒
本入口**确实可能**收到常数特征，不能假定上游已删。

### 4.4 MWU `auto` 的实测（无并列，等距数据）

| 每组 n | 本入口 p（不传 method） | scipy `method='exact'` | scipy `method='asymptotic'` |
|---|---|---|---|
| 3 | 0.100000 | 0.100000 | 0.080856 |
| 8 | 0.000155 | 0.000155 | 0.000939 |
| 9 | 0.000412 | 0.000041 | 0.000412 |

⇒ 任一组 ≤8 且无并列时本入口走 `exact`；n=9/9 起走 `asymptotic`。与 S2/S4/S5 的官方/源码表述一致。

### 4.5 探测到的代码/文档缺陷（只登记，未改）

1. **视图声明被静默忽略且不留痕**：`view` 仅在 `linear_view or view == "linear"` 一处生效，`meta` 不记录 `view` 原值 ⇒
   下游无法事后判断 `declared_provable` 是来自调用方默认还是显式声明。
2. **`fc_definition` 与检验方向脱钩**：`linear_view=True` + `mannwhitney_u` 时仍写 `log2(mean2/mean1) on ...` 文字，而 U 无方向。
3. **`fdr_scope` 与 NaN 排除不一致**：`meta.fdr_scope="all tested features"`，但 `bh_fdr` 的 m 是非 NaN p 的个数（探针 G）。
4. **`fdr_method` 取值跨入口不统一**：本入口只收 `'fdr_bh'`，`statistics_differential_selection` 收 `'benjamini_hochberg'`/`'none'`
   （`feature_selection.py:45,79-85`）⇒ 容易被互相照抄。
5. **描述文本沿用旧列名**：工具 description 只写「Welch t 为 group2 减 group1 方向」而未给列名，公式与本检出列名 `group2_mean_minus_group1_mean` 不冲突；
   但调查报告/复核记录把它写作 `group1_mean_minus_group2_mean`（见 §6）。
6. **`sample_ids` 不落表**：只用于形状校验与审计 ⇒ 从结果表无法回溯样本身份，须靠 `outputs_csv` 之外的上下文。
7. **`test_method` 无别名**：`"t"`/`"mannwhitney"` 等一律 `ValueError`；与本入口名 `welch_t`/`mannwhitney_u` 绑定。

## 5. 逐条未核实项与原因

1. **scipy 1.17.1 版本化官方文档**：`doc/scipy-1.17.1/...`、`doc/scipy-1.17/...` 均 HTTP 404（S6）；只能引 1.16.0 版本化页
   + 1.18.0 当前页 + 本地 1.17.1 docstring/源码交叉核对。**必须写「未核实」，不能写「官方没有说明」。**
2. **三篇方法论文全文与正文数值**（Welch 的 Satterthwaite 自由度表述、BH 的 q 定义段落）：只取到 Crossref 元数据，
   未获得 200 的全文来源 ⇒ 本轮未引用任何正文数值。
3. **Welch 1947 页码范围**：Crossref 起始页 28 vs PubMed 34:28-35 ⇒ 采信 Crossref，未做第三方核实。
4. **`bh_fdr` 与 R `p.adjust(method="fdr")` 的数值等同**：只核代码与仓内手算断言，未在本轮运行 R。
5. **scipy 1.12.0 版本化页**：curl 超时（exit 28，截断 32 768/44 868 字节），未采用。
6. **真实运行目录上的端到端**：本轮全部为内存探针 + 静态读码；未执行真实分析程序、未在真实 `outputspace/` 运行目录验证分组的
   QC/blank 过滤（`module_handoff.py:377-401` 的 `roles == "sample"` 过滤未实测）。
7. **`view='scaled'` 的下游消费**：未查 `statistics_differential_selection` 等下游是否会把本入口的 `fc_definition` 当 FC 使用。
8. **搜索引擎交叉核对未做**：调查轮 `web_search` 报 `Authentication Fails … api key invalid`，全部取证改为 curl 直取
   官方站点 / Crossref / NCBI E-API ⇒ 未用搜索引擎核对是否有更新官方页或已知 issue。
9. **`statsmodels` 可用性对照**：本入口不含 statsmodels 调用（仅为「不使用」事实）；环境装有 0.15.0，未用于对照。
10. **仓内既有测试未运行**：本轮按授权边界只做只读探针，未运行 `tests/`（故 `tests/test_b_statistics_basic.py:105,133-134`
    会因列名改名报错一事属**静态读码推断**，未用 pytest 验证）。

## 6. 与调查报告 / 复核记录的差异（本轮以代码为准）

1. **`group1_mean_minus_group2_mean` 这个列名在检出里不存在（且该改名尚未同步测试——本轮新发现）。**
   调查报告 §1.2 第 55 行、§3 的 `group2` 行、§3 输出列清单与复核记录第 240 行都写作 `group1_mean_minus_group2_mean`；
   实读 `two_group.py:30-48`（`RESULT_COLUMNS`）与 `:235` 是 **`group2_mean_minus_group1_mean`**，取值 `mean2 − mean1`。
   **含义结论一致（都是 mean(group2) − mean(group1)），但列名不同，方向完全取决于你看到的实际表头。**
   - `git diff src/tools/statistics/univariate/two_group.py`（**本轮只读查看，未改文件**）显示该改名在工作树里尚未提交：
     `- "group1_mean_minus_group2_mean"` → `+ "group2_mean_minus_group1_mean"`，同处还删掉了 `CONTRAST_DEFINITION` 里的
     `"group1=control, group2=treatment; "` 前缀（⇒ 现行 `meta.contrast_definition` **只写算式、不再写 control/treatment 语义**），
     以及 `meta.effect_sizes` 键名同步改名。
   - **该改名未同步既有测试**：`tests/test_b_statistics_basic.py:105`、`:133-134` 仍按 `rec["group1_mean_minus_group2_mean"]` 断言
     ⇒ 当前工作树上这两个断言会 `KeyError`。**本轮未运行测试**（按授权边界，只记录并汇报）。`src/tools/statistics/univariate/README.md:49`
     已用新列名。`SKILL.md` 已写为「读结果前核对 CSV 实际表头 / 用 `mean_group1`/`mean_group2` 反算」，避免按旧名猜方向。
2. **报告 §4.3 的「Welch 两组各为不同常数 → `statistic=-inf`」**：本轮 n=2/3/4 实测均为 **`+inf`**（`pvalue=0.0`）。
   符号受输入顺序与零方差先验影响，`SKILL.md` 只写「`statistic=inf`（"显著"只反映两组各零方差）」不写符号。
3. **报告 §4.3 的「MWU 常数 → `U=4.5, p=1.0`；`n1=1 → U=0.0, p=0.5`」**：本轮 3v3 同为 `4.5, p=1.0`（一致）；
   但 `n1=1` 的 1v2 同常数实测为 `U=1.0, p=1.0`（`n1=1` 时 U 恒为 0 只在本轮 f1 那种 `0.0` 组合上出现，p 不是 0.5）。
   `SKILL.md` 只写 3v3 的那个数值，其余按实测。
4. **报告的 `CONTRAST_DEFINITION` 引文已过期**：报告 §3 引用 metadata `contrast_definition: "group1=control, group2=treatment"`；
   工作树现行值见上条（仅算式，无 control/treatment 词）。`SKILL.md` 因此**不写**「group1=control/group2=treatment」的官方措辞，
   只写「语义=对照/参照组，由 B 的对照约定决定」。
5. **报告 §4.4 称本仓有 `tests/test_b_statistics_basic.py:138-150` 的 BH 手算断言**：未重跑该测试（本轮只静态读码 + 探针），
   故 `SKILL.md` §4 写「未运行 R/未重跑测试」。
6. 其余断言（14 参数/5 必填、`equal_var=False`、`alternative="two-sided"`、组序相反、`linear_view` 双默认、`fdr_method` 跨入口不统一、
   `bh_fdr` 排除非有限值、全常数不预筛、`meta` 无 `view`）逐条与本轮核对**一致**。
7. **既有技能未被引用为来源**：本入口无任何 `workflow_reference` 绑定（`已有技能对照.md` 已记）；
   `skills/method-general/lcms-statistics-validation/SKILL.md` 无 `tools` 绑定，**不构成本入口手册**，本轮未引用。

## 7. 本轮发现但按授权边界未改的项（交主代理决策）

| # | 位置 | 问题 | 影响 |
|---|---|---|---|
| 1 | `tests/test_b_statistics_basic.py:105,133-134` | 仍断言旧列名 `group1_mean_minus_group2_mean`；`two_group.py` 工作树已改成 `group2_mean_minus_group1_mean` | 当前工作树上该两处断言预期 `KeyError`；**本轮未运行测试** |
| 2 | `two_group.py` 工作树 diff | `CONTRAST_DEFINITION` 删去 `"group1=control, group2=treatment; "` | 报告/复核记录的该引文已过期；下游若依赖 control/treatment 语义会失去显式标注 |
| 3 | `two_group.py:210` | Welch 与 MWU 组序相反（Welch `(block2, block1)`） | 两检验 `statistic` 方向不可等同解读（`SKILL.md` §3 已写） |
| 4 | `registrations/statistics.py:114` + `two_group.py:145` | `linear_view` 双默认不一致 | MCP 调用默认 `declared_provable`，核心函数默认 `not_proven`（`SKILL.md` §3 已写） |
| 5 | `two_group.py:263` vs `_two_group_core.py::bh_fdr` | `meta.fdr_scope="all tested features"` 但 BH 的 m 排除 NaN p | 审计口径与实际 m 在边界上不一致（`SKILL.md` §3 已写） |
| 6 | `two_group.py:246-269` | `meta` 不记录 `view` 原值 | 事后无法区分默认与显式声明 |
| 7 | `two_group.py` | `linear_view=True` + `mannwhitney_u` 仍写 `log2(mean2/mean1)` 文字 | U 无方向，FC 标记与检验方向脱钩 |

---

## 8. 验收整改轮（2026-12-18，整改项 8；只改本目录 `SKILL.md`/`evidence.md`）

授权边界：只写 `skills/official-tools/statistics_univariate_two_group/{SKILL.md,evidence.md}`；
未改任何正式代码、配置、工具注册/schema、提示词、测试、`plan`/`agent_b`/`agent_c`/`web_frontend`、台账；未提交 Git。
验收指出上一轮遗留两项：**§2 `group1`/`group2` 语义写成「对照/参照组 · 处理组」**、**§3 称「既有测试仍写作旧名、改动未同步」**。
本轮以**当前工作树实读 + 只读实跑**为准，两项均已改正（改前/改后见下表 §8.3）。

### 8.1 本轮代码实读（`src/tools/statistics/univariate/two_group.py`，工作树未提交改动）

| 事实 | 行号 | 本轮核对结果 |
|---|---|---|
| `RESULT_COLUMNS` 17 列，第 10 列是 **`group2_mean_minus_group1_mean`** | `two_group.py:40` | 与 `mean(group2) − mean(group1)` 同向（列名与算式**不再相反**）；旧名 `group1_mean_minus_group2_mean` 已不在树内任何 `.py`/`.md` |
| 结果表取值 `"group2_mean_minus_group1_mean": mean2 - mean1` | `two_group.py:235` | 一致（`mean1 = block1.mean(axis=0)`、`mean2 = block2.mean(axis=0)`，`:221-222`） |
| `CONTRAST_DEFINITION` **已删去** `"group1=control, group2=treatment; "` 前缀，现只剩算式文字 | `two_group.py:51-54` | 确认：`grep -n "control\|treatment"` 在 `two_group.py`、`univariate/README.md`、`registrations/statistics.py`、`tool_catalog.json` 均 **0 命中** |
| `meta.effect_sizes` 键名同步为 `group2_mean_minus_group1_mean`；`meta.contrast_definition` 走 `CONTRAST_DEFINITION` | `two_group.py:255-258` | 一致 |
| `group1`/`group2` 只是**次序**：两者都缺省时 `g1, g2 = sorted(observed)`（字典序）；只给一个/相同/不在观测组 → `ValueError` | `_resolve_two_groups` `two_group.py:101-111`（docstring `:86`「显式给出 group1/group2 时按该方向；未给出时按字典序排序，保证可复现」） | 代码里**无任何 control/treatment 身份定义** ⇒ 两者只作次序/方向 |
| 方向符号：`test_groups = (block2, block1) if welch_t else (block1, block2)` | `two_group.py:210`（注释 `:212-213`「A t statistic is signed, so orient it as group2 minus group1；Mann–Whitney's U is an unsigned rank statistic; retain group1 first」） | Welch `statistic` 带符号＝ group2−group1；MWU `U` 无符号且 group1 在前 —— 与 `SKILL.md` §3 第 1 条一致 |
| 包装层 `linear_view = linear_view or view == "linear"` | `src/mcp_server/registrations/statistics.py:114` | 未变；`view` 原值不进 meta |
| 工具 description 的方向句 | `registrations/statistics.py:80-82`「Welch t 为 group2 减 group1 方向，Mann–Whitney U 保持 group1 在前（无方向）」 | 只讲方向，**不含 control/treatment 措辞**——与本轮改正后的手册一致 |

> 结论（代码侧）：列名 = `group2_mean_minus_group1_mean`，值 = `mean(group2) − mean(group1)`；
> `group1`/`group2` 在代码中**只承担比较次序**（缺省字典序），「对照/处理」是**上一版手册自己加的**，不是代码契约。

### 8.2 本轮测试只读实跑（未改测试）

命令（项目 Python，项目根 `<repo_root>`）：

```
<conda_env>/moa/bin/python -m pytest tests/test_b_statistics_basic.py -q -p no:cacheprovider
```

结果：**27 passed in 45.62s**（0 failed / 0 error；`-rA` 逐条列出同名 27 项，其中 `test_welch_matches_scipy_reference`、
`test_mann_whitney_matches_scipy_reference`、`test_two_group_explicit_direction_flips_sign`、`test_two_group_fdr_is_bh_over_full_background`、
`test_two_group_fc_is_not_proven_without_linear_view` 等全 `PASSED`）。
⇒ **测试已同步新列名**，上一轮 §5 第 10 条 / §6 第 1 条 / §7 第 1 条所述「测试未同步、会 `KeyError`」**在现行工作树上不再成立**（那是上一轮 `git diff` 快照时的状态）。

测试定位（只读）：

| 位置 | 内容 | 状态 |
|---|---|---|
| `tests/test_b_statistics_basic.py:105` | `assert rec["group2_mean_minus_group1_mean"] == pytest.approx(expected, rel=1e-12)`（`expected = mean(B) − mean(A)`） | 新列名，已同步 |
| `tests/test_b_statistics_basic.py:133-134` | 显式反向 `group1="B", group2="A"` 时 `forward == -reverse` 断言，同为新列名 | 新列名，已同步 |
| `tests/test_b_statistics_basic.py:103`（注释） | 仍写「方向：group1=A(control)，group2=B」 | **只是测试数据注释**，不影响断言，也不是本入口的语义定义；本轮不改测试，已在 `SKILL.md` §3 顺带提示 |
| `git diff tests/test_b_statistics_basic.py` | 3 处旧名 → 新名（`:105`、`:133`、`:134`） | 工作树未提交，与 `two_group.py` 改动同批 |
| 仓内检索 | `grep group1_mean_minus_group2_mean` 在 `src/`、`tests/` **0 命中**；`group2_mean_minus_group1_mean` 命中 `two_group.py:40,52,235,257`、`univariate/README.md:49`、`test_b_statistics_basic.py:105,133,134` | 旧名只存于历史调查/复核记录 |

### 8.3 `SKILL.md` 改前 / 改后（整改项 8 两项）

| 项 | 改前（上一轮版本） | 改后（本轮） |
|---|---|---|
| 1 · `group1`/`group2` 语义 | §2 `:38` 「`group1` … 语义=**对照/参照组**；`group1`/`group2` 必须同时给或同时缺省；缺省按字典序取」、`:39` 「`group2` … 处理组（同上）」 | §2 `:38` 「**只表示比较次序（方向的一端），不是对照组**；必须同时给或同时缺省；缺省按字典序取（`sorted(observed)`）」、`:39` 「**只表示比较次序（另一端），不是处理组**；均值差/符号方向由它定（`group2 − group1`）」 |
| 1 · §3 方向说明 | §3 第 1 条首点只写列名与算式，未交代 group 身份 | §3 `:52-60` 重写：新增「**`group1`/`group2` 只表示比较次序**」——缺省 `sorted(observed)`（`_resolve_two_groups`:101-102）、**无内置对照/处理身份**（工作树已删 `CONTRAST_DEFINITION` 的 `group1=control, group2=treatment` 前缀）、「不要把 `group1` 读成对照组」、显式反向会给整体翻符号；并保留「核对 CSV 实际表头、用 `mean_group1`/`mean_group2` 反算」与 Welch/MWU 组序差异（`:61-63`） |
| 2 · 测试状态 | §3 `:53` 「调查报告与复核记录、**及仓内既有测试**仍写作旧名 `group1_mean_minus_group2_mean`（同一量，名字与算式相反）；**改动未同步测试**」 | §3 `:58-59` 「**测试已同步**：`tests/test_b_statistics_basic.py:105`、`:133-134` 断言的就是新列名，本轮实跑 **27 passed**；旧列名只出现在历史调查报告与复核记录里」——**不再把历史遗留写成当前缺陷** |
| 2 · §4 未核实 | `:86` 「…未运行仓内测试…」 | §4 该条改为「未执行真实分析程序、未在真实运行目录验证分组过滤」，并注明测试已在整改轮只读实跑通过 |
| 其余 | — | §2 参数表其余行、§3 第 2–12 条、§5 来源清单**未改**；全文再检索「对照/处理组/control/treatment」只剩 §2/§3 的**否定式表述**（「不是对照组」「无内置对照/处理身份」）与测试注释提示 |

### 8.4 本轮统一口径

- 代码契约：`group2_mean_minus_group1_mean = mean(group2) − mean(group1)`；`group1`/`group2` = **比较次序**（缺省字典序），非「对照/处理」。
- 测试：`tests/test_b_statistics_basic.py` **已同步新列名并 27 passed**（本轮只读实跑，未改测试）。
- 历史记录（调查报告 §1.2/§3、复核记录第 240 行、agent_c 联查提醒所引用的旧文本）属**上一轮快照**，其所述两处问题本轮已在 `SKILL.md` 改正；台账未改。
- 遗留：测试注释 `:103` 的 `A(control)` 措辞仍在（本轮不改测试）；`two_group.py`/测试的改动仍为**工作树未提交**状态。

### 8.5 本轮验证脚本

本轮不需要新探针：结论全部来自**实读代码 + 实跑 `pytest`**（命令见 §8.2，输出 `27 passed in 45.62s`）。
临时目录（本轮授权）：`outputspace/20261218_174950_962143/scripts/`（本节无新增文件）。
