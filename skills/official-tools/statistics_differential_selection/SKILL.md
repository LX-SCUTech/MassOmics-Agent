---
name: statistics_differential_selection
kind: tool_documentation
description: statistics_differential_selection 的 B 参数决策参考——MOA 自有差异特征筛选编排（共享 scipy 检验 + 本地 BH-FDR + 本地阈值规则）；来源为上游官方 scipy/R 文档、方法论文题录与 MOA 本地实现契约。
tools:
  - statistics_differential_selection
---

# statistics_differential_selection — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 `statistics_differential_selection` → 包装 `src/mcp_server/registrations/statistics.py::statistics_differential_selection_tool`（`:291-355`）
  → 唯一实现 `src/tools/statistics/differential/feature_selection.py::select_differential_features`（`:217`）。**[本地]**
- `differential/_stats.py` 负责 `_ropls_differential_stats` 和 `_significance`。两组检验与 BH 校正复用 `univariate/_two_group_core.py`。**[本地]**
- 后端：**上游官方 scipy.stats**（`ttest_ind` / `mannwhitneyu` / `f_oneway`）+ numpy / pandas；矩阵读入、组解析、方向约定、BH、阈值判定、审计全是 **MOA 自有编排**。**[官方]+[本地]**
- **不调用 R / ropls，不调用 statsmodels**（`feature_selection.py` 无 subprocess / 无 Rscript，`_stats.py` 无 statsmodels 导入）；`requires_external_runtime=false` 属实。**[本地]**
- 可达分支：`test_method ∈ {welch_t, mannwhitney_u, one_way_anova}` × `selection_rule ∈ {statistics, statistics_and_vip}`；
  无 `legacy` 检验（本入口拒收该值）、无单侧、无配对、无重采样、无 BY/q-value。**[本地]**

## 2. 参数（22 个全部被实际引用，无死参数）

10 个固定必填参数为 `input_dir`、`output_dir`、`metadata_csv`、`contrast_id`、`contrast`、`fc_definition`、`fdr_method`、`use_fdr`、`use_fc_threshold` 和 `test_method`。启用的统计、效应和 VIP 规则另需显式给出对应阈值。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `input_dir` | 必填 | — | 特征表目录；`input_type="feature_table"` 时也接受直接给 CSV 路径 |
| `output_dir` | 必填 | — | 见 §3 易错点③：**程序会自建目录，不校验是否为已分配运行目录** |
| `metadata_csv` | 必填 | — | 需含 `Sample`/`Group` 列（大小写不敏感）；角色别名 `sampletype/sample_type/role/type/class`，`is_qc` 亦可 |
| `contrast_id` | 必填 | — | 比较身份标签（如 `Treatment_vs_Control`），写入表与审计 |
| `contrast` | 必填 | — | **纯声明文本**：每个组名必须是它的字面子串，否则报错（P17）。**不决定方向**（易错点②） |
| `fc_definition` | 必填 | — | enum `log2_mean_ratio`/`difference_of_transformed_means`/`not_applicable` |
| `fdr_method` | 必填 | — | **只收** `benjamini_hochberg` 或 `none`（=不校正，非另一种校正）**[官方]**（R `p.adjust`/statsmodels 选项更多）|
| `use_fdr` | 必填 | — | 与 `fdr_method` 必须一致；不一致即 `ValueError`（P6） |
| `use_fc_threshold` | 必填 | — | 是否把 FC 阈值并入显著性 |
| `pvalue_threshold` / `padj_threshold` | `None` | — | `use_fdr=false` 必填前者，`true` 必填后者。生效的阈值须在 (0,1] 内 |
| `log2fc_threshold` | `None` | — | `use_fc_threshold=true` 时必填非负有限值，按 `np.abs(fc) >= 阈值` 判定 |
| `test_method` | 必填 | — | 2 组：`welch_t`/`mannwhitney_u`；≥3 组：**只能** `one_way_anova` |
| `selection_rule` | `"statistics"` | — | 追加 VIP 规则见 §3④ |
| `comparison_groups` | `None` | — | 显式限定比较组（≥2 个，须在 `Role=="sample"` 内）；缺省用全部 `sample` 组 |
| `vip_threshold` | `None` | — | 联合筛选时必填有限数值，取值应符合本次研究设计 |
| `vip_strict` | `None` | — | 联合筛选时必填布尔值。`True` 用 `>`，`False` 用 `>=` |
| `transform_method` | `"log2p1"` | — | 唯一一次变换；实接受 `log2p1`/`log10`/`none`；上游 view 声明不一致即报错（convert once, never re-transform） |
| `intensity_scale` | `"unknown"` | — | 与输入视图及矩阵证据共同核验，已变换输入须选 `transform_method="none"` |
| `input_type` / `matrix_schema` | `"feature_table"` / `None` | — | `quantitative_matrix` 需 `matrix_schema` 或 metadata 证据，经 `resolve_quantitative_matrix` |
| `vip_input_dir` | `None` | — | `selection_rule="statistics_and_vip"` 时必填，纯统计筛选时不传 |

## 3. 关键约束与易错点

1. **① Mann–Whitney U** 采用 `method="auto"`。任一组最多 8 个样本且没有并列值时使用精确法，其余使用渐近法。`calculation_method` 按特征记录选择。**[本地]**
2. **② 方向由 `comparison_groups` 决定**。省略时才按组名字典序排列。第二组相对第一组的效应为正时入选项进入 `up.csv`，为负时进入 `down.csv`。请核对审计中的 `group_order` 与 `effect_direction`。**[本地]**
3. **③ `output_dir` 不强制是已分配运行目录**：工具 description 要求「`output_dir` 必须是 `src.run_directories` 分配的运行目录」，
   但实现只有 `os.makedirs(output_dir, exist_ok=True)`，**全文件无 `resolve_run_dir`**，包装层也未调（P2 确认自建目录成功）；
   同模块 PCA/HCA/PLS-DA 等的包装确实调 `resolve_run_dir`（`statistics.py:62,207,273,371,396,426`）→ **仅本入口不一致**。按契约给已分配目录，但程序不会校验。
4. **④ 联合筛选** 要求 `vip_input_dir` 指向模型输出目录。需要完整的 `statistical_analysis_simca_result.csv`、唯一的 `statistics_input` 视图及 `statistics_supervised_adapter.json` 与 `method_audit.json`。模型须执行成功，比较编号、命名空间、组和样本集合须与当前比较一致。
   VIP 表的特征必须与模型实际使用的特征完全一致，均须属于差异矩阵。未进模型的特征保留在统计背景中，没有 VIP，无法通过联合筛选。`selected = significant AND isfinite(vip) AND vip_ok`。已筛选的 `vip_selected` 子集不能替代完整 VIP 表。
   **VIP 度量（VIP/VIP4,p/VIP4,o 的定义与差异）归 `statistics_supervised_opls_da`**，本入口只消费、不计算、不区分度量。
5. **参数耦合（写死）**：`use_fdr=True` ⟺ `fdr_method="benjamini_hochberg"`，`use_fdr=False` ⟺ `fdr_method="none"`；
   `use_fdr` 决定比较 `pvalue` 或 `padj`。`use_fc_threshold=false` 时跳过效应阈值。
   多组 `one_way_anova` **必须** `use_fc_threshold=false` + `fc_definition="not_applicable"`（P10），此时 `fc`/`effect_size` 全 NaN、无方向、up/down 只有表头；
   `fc_definition="log2_mean_ratio"` 需要线性强度证据和有限正组均值，不加伪计数。
   `difference_of_transformed_means` 还要求 `contrast` 字面声明变换尺度（P16）。**换 `fc_definition` = 换筛选标准，必须重算重判。**
6. **多重校正家族 = 本次比较中 `pvalue` 有限的特征**（`multiplicity_family_size`），**不含 `untestable`**（P14：3 特征含 1 个常数 → 家族 2）；
   换 `comparison_groups`/`test_method`/`transform_method` 都会改变 padj。`fdr_method="none"` 时 `padj` **整列为 NaN**（P19）。
   阈值边界：p 用**严格 `<`**（p 等于阈值不显著），`|fc|` 用 **`>=`**（P18）。padj 只在本次比较内可比。
7. **火山图交接**。`fc_definition="log2_mean_ratio"` 时，`fc` 与 `log2fc` 同值，火山图直接读取 `log2fc`。
   `difference_of_transformed_means` 提供 `effect_size` 与 `fc`，不生成 `log2fc`。
   此时 `statistics_visualization_volcano` 会核验 `fc_definition` 和 `effect_size_scale`，
   使用 `effect_size` 作横轴。两种输入都要保留 `feature_id`、`pvalue` 和 `significant`。
8. **`untestable` 三态**（本地概念）：`~isfinite(pvalue)` → `untestable`；`significant`/`not_significant` 另两态。
   `untestable` 不进 BH 家族、永不入选、但保留在全量背景表（审计 `all_features_retained_in_background: true`）。
   常数特征行为随检验而变：Welch → p=NaN → `untestable`；**Mann-Whitney 给 p=1.0 → `not_significant`**（P15）。
   Welch 与 ANOVA 需要每组至少 2 个样本，Mann–Whitney U 需要每组至少 1 个样本。
9. **输入硬门禁**：含 NaN/Inf 的矩阵**整体拒绝**（先按比较样本取子矩阵再判 `isfinite`）→ scipy 的 `nan_policy` 在本入口不可达；
   零值不填补、不加伪计数（`zero_value_policy` 写入审计）；特征 ID 须唯一、metadata 样本不可重复、feature namespace 冲突即报错；
   `log10` 需输入有限且严格正。<2 个生物组、比较列找不到、`contrast` 未指名组名 → 均 `ValueError`。
10. **输出契约**：`differential_selection_statistics.csv`（**全量背景**）+ `_selected.csv`（入选子集，合法零命中只写表头，P9）
    + `_up.csv`/`_down.csv` + `differential_selection_audit.json`；namespace 存在时另写 `statistics_full`/`statistics_significant` view。
    MCP 回传审计，表格按审计路径读取。谱图整理与鉴定由后续工具负责。
11. **`fdr_method` 命名跨入口不统一**：本入口是 `benjamini_hochberg`/`none`；`statistics_univariate_two_group`/`_multi_group` 是 `fdr_bh`。**各入口各自传各自的值，不要互抄。**

## 4. 未核实

- **[未核实] 「VIP > 1 才算重要」的官方出处**：ropls 手册（1.46.0）只给 `vipVn`/`orthoVipVn` 的**定义**（VIP / VIP4,p / VIP4,o），
  **未给阈值规则**。Wold 2001 和 Galindo-Prieto 2014 本次仅取得 Crossref 题录。联合筛选须显式指定 `vip_threshold`。
- **[未核实] ropls 1.38.0 手册**：本轮只取到 Bioconductor release 页的 1.46.0 手册；本机注释提到的 1.38.0 未取得（本入口不调用 ropls，仅影响 VIP 度量表述的版本引用）。
- **[未核实] `intensity_scale` 的真实性**。`_matrix.input_scale` 核对声明和已有来源证据。若来源标注本身错误且无其他证据，仍需追溯原始数据。
- **[未核实] 真实数据上的端到端行为**：本轮探针只用合成数组（`outputspace/…_634698/scripts/probe13/`），未执行真实分析程序、未跑仓内测试。
- **[未核实] `wold` 经典 VIP 与 ropls VIP4,p 的数值等价性**：仅读到本地注释指出「度量不同」，未做数值对比。

## 5. 主要来源

- [官方] scipy v1.18.0 手册页（访问 2026-12-18）：`ttest_ind`（`equal_var=False`=Welch）、
  `mannwhitneyu`（`method` 默认 `'auto'`：任一组 ≤8 且无并列 → `'exact'`）、`f_oneway`（三项假设；常数输入返回 NaN 或 (inf,0)）、
  `false_discovery_control`（BH 与 R `p.adjust`/statsmodels 可比）— <https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.mannwhitneyu.html>
- [官方] R `stats::p.adjust` — <https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html>（`"BH"` 即 Benjamini–Hochberg 1995）
- [官方] ropls 参考手册 1.46.0 — <https://bioconductor.org/packages/release/bioc/manuals/ropls/man/ropls.pdf>（仅用于 `vipVn`/`orthoVipVn` 语义；**本入口不调用 ropls**）
- [论文] Benjamini & Hochberg 1995, *J. R. Stat. Soc. B* 57(1):289-300, **10.1111/j.2517-6161.1995.tb02031.x**
- [论文] Storey 2003, *Ann. Statist.* 31(6):2013-2035, **10.1214/aos/1074290335**（q-value/π₀，**本入口未实现**）
- [论文] Wold, Sjöström & Eriksson 2001, *Chemom. Intell. Lab. Syst.* 58:109-130, **10.1016/s0169-7439(01)00155-1**
  （※ 注意 `10.1002/cem.709` 是 Harshman & Hong 2002，不是 Wold 2001）
- [论文] Galindo-Prieto, Eriksson & Trygg 2014, *J. Chemometrics* 28(8):623-632, **10.1002/cem.2627**
- [论文] Thévenot et al. 2015, *J. Proteome Res.* 14(8):3322-3335, **10.1021/acs.jproteome.5b00354**
- [本地] `src/tools/statistics/differential/feature_selection.py`、`src/mcp_server/registrations/statistics.py:291-355`、
  `src/tools/statistics/differential/_stats.py`、`src/tools/statistics/univariate/_two_group_core.py`、`src/tools/statistics/_matrix.py`、`src/tool_catalog.json`，
  完整题录、逐行定位与本轮探针见同目录 `evidence.md`。
