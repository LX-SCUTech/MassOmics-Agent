---
name: statistics_univariate_two_group
kind: tool_documentation
description: statistics_univariate_two_group 的 B 参数决策参考——MOA 自有两组检验编排（scipy Welch t / Mann–Whitney U + 本地 BH-FDR）的矩阵契约、本地默认与 scipy 默认的差异；来源为上游官方 scipy 文档、方法论文题录与 MOA 本地实现契约。
tools:
  - statistics_univariate_two_group
---

# statistics_univariate_two_group — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 `statistics_univariate_two_group` → 包装 `src/mcp_server/registrations/statistics.py::statistics_univariate_two_group_tool`（`:84-120`）
  → 唯一实现 `src/tools/statistics/univariate/two_group.py::run_two_group_test`（`:133`）。**只有一份算法实现**，无第二条路径。**[本地]**
- 后端：**上游官方软件 scipy.stats 1.17.1**（`ttest_ind` / `mannwhitneyu`）；numpy 2.4.6 / pandas 3.1.2。
  矩阵校验、组名解析、方向约定、BH-FDR、审计 meta 全是 **MOA 自有编排**。**[官方]+[本地]**
- **不调用任何上游质谱软件**；`requires_external_runtime=false`。也不经过旧综合统计入口，**不触发 PLS/PLS-DA/OPLS-DA**。**[本地]**
- 可达分支：1 条（无 selector）。唯一的方法开关是 `test_method ∈ {welch_t, mannwhitney_u}`；两者**互斥**且都固定双侧。
  不提供单侧、配对、等方差 Student t（`equal_var=True` 不可达）、Yuen 截尾、重采样。**[本地]**

## 2. 参数

MCP 共 **14 个参数**，**5 个必填**（`table`/`feature_ids`/`rows`/`feature_namespace`/`contrast_id`）。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `table` | 必填 | — | 行=样本、列=特征的**已处理矩阵**（`list[dict]` 或 `{"columns","rows"}`）。**本入口不做 log/标度/中心化/填补** |
| `feature_ids` | 必填 | — | 与 `table` **列序完全相同**（不重排，顺序不同即 `ValueError`） |
| `rows` | 必填 | — | 每样本组标记；长度须等于行数；**恰好 2 个不同组** |
| `feature_namespace` | 必填 | — | 写入结果表与 meta；空白即 `ValueError` |
| `contrast_id` | 必填 | — | 比较标识；空白即 `ValueError` |
| `sample_ids` | 必填 | — | 由执行器绑定真实样本名，顺序与矩阵一致，非空且唯一。 |
| `view` | 必填 | — | `linear` 或 `scaled`。执行器核对来源，能唯一确认时沿用，否则由 B 明确选择。 |
| `test_method` | `'welch_t'` | scipy 无「检验名」参数 | enum `welch_t`/`mannwhitney_u`；无别名（`"t"` 等报错） |
| `group1` | `None` | — | **只表示比较次序（方向的一端），不是对照组**；`group1`/`group2` 必须**同时给或同时缺省**；缺省按**字典序**取（`sorted(observed)`） |
| `group2` | `None` | — | **只表示比较次序（另一端），不是处理组**；均值差/符号方向由它定（`group2 − group1`） |
| `fdr_method` | `'fdr_bh'` | — | **只接受 `'fdr_bh'`**，其他值（含 `'benjamini_hochberg'`/`'none'`）`ValueError` |
| `output_dir` | `None` | — | 给 `outputs_csv` 时必填，且须是**已存在**的运行目录 |
| `outputs_csv` | `None` | — | 给定时写 CSV 并回传 `sha256`，**拒绝覆盖已有文件**；缺省时行内返回 JSON 表 |

**输出表固定 17 列**：`feature_id, statistic, pvalue, padj, n, n1, n2, mean_group1, mean_group2,
group2_mean_minus_group1_mean, fc_definition, test_method, fdr_method, feature_namespace, contrast_id, group1, group2`。
**没有** `log2fc`/`significant`/`vip`/`mz`/`rt` 列。NaN 经 JSON 序列化为 `null`。**[本地]**

## 3. 关键约束与易错点

1. **[本地] 三个最易踩的方向/默认陷阱**
   - **均值差列的方向**：本检出实际列名是 `group2_mean_minus_group1_mean`（`two_group.py:40`、`:235`），
     取值 = `mean(group2) − mean(group1)`；`meta.effect_sizes` 同名键、`meta.contrast_definition` 同算式（`:52`、`:257`）。
     **`group1`/`group2` 只表示比较次序**：两者缺省时按字典序取（`sorted(observed)`，`_resolve_two_groups`:101-102），
     无内置「对照/处理」身份（工作树已删除 `CONTRAST_DEFINITION` 里的 `group1=control, group2=treatment` 前缀）。
     不要把 `group1` 读成对照组、`group2` 读成处理组——谁是主体由 B 自己的对照约定决定；显式反向给值会整体翻转该列符号。
     读结果前核对 CSV 实际表头，用 `mean_group1`/`mean_group2` 反算，不要凭列名猜方向。
     **测试已同步**：`tests/test_b_statistics_basic.py:105`、`:133-134` 断言的就是新列名，本轮实跑 **27 passed**（见同目录 `evidence.md`）；
     旧列名 `group1_mean_minus_group2_mean` 只出现在历史调查报告与复核记录里。
     顺带提示：该测试 `:103` 的注释仍写「`group1=A(control)`」——只是测试数据的注释，不是本入口的语义定义。
   - **Welch 与 MWU 的传参组序相反**：数组 `test_groups = (block2, block1) if welch_t else (block1, block2)` **[本地]**（`two_group.py:210`）。
     ⇒ Welch 的 `statistic` 是**带符号**的 group2−group1 方向（正 = group2 更高）；
     MWU 的 `statistic` 是**无符号** U 且 group1 在前（U1 = 与 group1 对应者，U2 = n1·n2 − U1）。两者**不可当同一方向解读**。
   - 公开入口只接受 `view`。仅 `linear` 可作线性声明，返回的 `meta.view` 记录选择。
2. **本入口不计算 FC**：`fc_provided=False`，meta 里 `fc_definition` 只是**声明性标记**（`log2(mean2/mean1) on linear view (caller-declared)` 或 `not_proven (...)`)。
   FC 比值计算归 `statistics_differential_selection`（其 `fc_definition ∈ {log2_mean_ratio, difference_of_transformed_means, not_applicable}`）；
   即使 `view="linear"` 与 `mannwhitney_u` 同时给，标记文字仍写 `log2(...)`，但 U 检验本身无方向。**[本地]**
3. **`fdr_method` 取值跨入口不统一**：本入口只收 `'fdr_bh'`；`statistics_differential_selection` 收 `'benjamini_hochberg'`/`'none'`。**各入口各自传各自的值，不要互抄**。**[本地]**
4. **输入要求全有限值**：`np.isfinite(matrix).all()` 为假即 `ValueError`（NaN 与 ±inf 都拒）→ **scipy 的 `nan_policy`（默认 `'propagate'`）在本入口不可达**。
   缺失值须在上游 02 预处理显式填补或显式排除样本；本入口不补、不忽略、不报告缺失计数。**[本地]**
5. **恰好 2 组，不降级**：观察到 <2 或 >2 组都 `ValueError`（>2 提示改用 `statistics_univariate_multi_group`），**不会静默改成别的检验**；
   `group1`/`group2` 只给一个、两者相同、或不在 `rows` 的观测组里，都 `ValueError`。**[本地]**
6. **样本量下限是本地运行守卫**：Welch **每组 ≥2**、MWU **每组 ≥1**（不是 scipy 的规定，也不是论文的建议）。**[本地]**
7. **固定参数不是 scipy 默认**：`equal_var=False`（scipy 默认是 `True` 等方差）、`alternative` 固定双侧
   （`ttest_ind` 未传该参数 → scipy 默认 `'two-sided'`；`mannwhitneyu` 显式传 `alternative="two-sided"`）、
   `mannwhitneyu` **不传 `method`**（→ 默认 `'auto'`）、**不传 `use_continuity`**（默认 `True`，但**仅 asymptotic 路径生效**）。**[官方]**
8. **MWU 的 `method='auto'` 规则**：任一组 ≤8 **且无并列** → `'exact'`（不做并列修正）；否则 `'asymptotic'`（标准化统计量/正态近似，含并列修正，连续性校正默认开启）。**[官方]**
9. **BH-FDR** 由 `src/tools/statistics/univariate/_two_group_core.py::bh_fdr` 计算。
   对**全部传入特征**做一次 BH，`meta.fdr_scope="all tested features"`；**NaN p 被排除在 m 之外**，故常数特征会**缩小**实际 m。**[本地]**
10. **全常数特征不预筛**（本地实现无零方差过滤）：Welch 两组同常数 → `statistic=nan, pvalue=nan`；
    两组各为不同常数 → `statistic=inf, pvalue=0.0`（"显著"只反映两组各零方差）；MWU 两组同常数（3v3）→ `U=4.5, p=1.0`。**[本地]**
11. **行内上限**：`outputs_csv` 缺省时返回 JSON 表，受 `_result.INLINE_TABLE_LIMIT=1000` 限制；超限请给 `outputs_csv`+`output_dir`。**[本地]**
12. **不检查正态性/方差齐性**；两检验都假设**独立样本**（配对/重复测量不适用本入口）。误用后果由 B 判断，程序不拦。**[本地]**

## 4. 未核实

- **[未核实] scipy 1.17.1 的版本化官方文档**：`doc/scipy-1.17.1/`、`doc/scipy-1.17/` 均 HTTP 404；只能引 1.16.0 版本化页 + 1.18.0 当前页 + 本地 1.17.1 docstring/源码交叉核对。**本文「上游默认」按此证据。**
- **[未核实] 三篇方法论文全文**：Welch 1947 / Mann & Whitney 1947 / Benjamini & Hochberg 1995 只核到 **Crossref 题录**（题名/作者/年/卷页/DOI），**未下载全文** → 任何正文数值、自由度公式表述均未引用。
- **[未核实] Welch 1947 页码范围**：Crossref 只给起始页 28；PubMed（PMID 20287819）记 34:28-35，两源不一致，本文按 Crossref。
- **[未核实] `bh_fdr` 与 R `p.adjust(method="fdr")` 的数值等同**：仅核对代码 docstring 与仓内手算断言，本轮未运行 R。
- **[未核实] 真实数据上的端到端行为**：本轮只在内存做探针（见同目录 `evidence.md`），未执行真实分析程序，也未在真实运行目录验证分组过滤。
  （与测试不同：`tests/test_b_statistics_basic.py` 已在整改轮只读实跑通过，见 §3 第 1 条。）
- **[未核实] `view='scaled'` 时下游是否会把 `fc_definition` 当 FC 使用**：未查下游；本入口只保证不产出 FC 数值列。

## 5. 主要来源

- [官方] `scipy.stats.ttest_ind` — <https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ttest_ind.html>（页面 header SciPy v1.18.0，访问 2026-12-18）；版本化页 <https://docs.scipy.org/doc/scipy-1.16.0/reference/generated/scipy.stats.ttest_ind.html>
- [官方] `scipy.stats.mannwhitneyu` — <https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.mannwhitneyu.html>（同上，访问 2026-12-18）；版本化页 `scipy-1.16.0`
- [官方] 本地运行环境 scipy **1.17.1** 源码与 docstring（`inspect` 只读核对，含 `_mwu_choose_method`）
- [论文] Welch B. L. 1947, *Biometrika* 34(1/2):28, **10.2307/2332510**（仅题录）
- [论文] Mann H. B., Whitney D. R. 1947, *Ann. Math. Stat.* 18(1):50-60, **10.1214/aoms/1177730491**（仅题录）
- [论文] Benjamini Y., Hochberg Y. 1995, *J. R. Stat. Soc. B* 57(1):289-300, **10.1111/j.2517-6161.1995.tb02031.x**（仅题录）
- [本地] `src/tools/statistics/univariate/two_group.py`、`src/mcp_server/registrations/statistics.py:71-120`、
  `src/tools/statistics/univariate/_two_group_core.py::bh_fdr`、`src/tool_catalog.json`（本入口条目）；完整题录与逐行定位见同目录 `evidence.md`。
