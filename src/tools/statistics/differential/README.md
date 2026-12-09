# statistics/differential（03 差异筛选）

## 职责边界

| 能力 | 位置 | 是否筛选 |
|---|---|---|
| FDR + FC 规则、统计＋VIP 组合规则 | 本目录 `feature_selection.select_differential_features` | **是** |
| 差异谱图提取（CSV → MGF 子集） | 既有 `src/tools/step9_differential_feature_extraction.extract_differential_features_impl` | 否，只做 ID→谱图映射 |

step9 只引用已给出的 `significant`/筛选表，不计算统计量，因此**不能当筛选器**。
本目录不复制谱图提取，也不读 MGF。

## 入口

```python
from src.tools.statistics.differential.feature_selection import select_differential_features

audit = select_differential_features(
    input_dir, output_dir,                 # output_dir 来自 src.run_directories.create_run_directory
    metadata_csv=metadata_path,
    contrast_id="Treatment_vs_Control",    # 必需的比较身份
    contrast="A vs B",                     # 必须指名比较的分组等级
    fc_definition="log2_mean_ratio",       # 或 "difference_of_transformed_means"
    fdr_method="benjamini_hochberg",       # 或 "none"（use_fdr=False）
    test_method="welch_t",                 # 两组: welch_t / mannwhitney_u；多组: one_way_anova
    use_fdr=True,
    use_fc_threshold=True,
    pvalue_threshold=0.05, padj_threshold=0.05, log2fc_threshold=0.58,
    intensity_scale="linear peak area",    # log2_mean_ratio 需要线性强度源
    transform_method="log2p1",             # 本次唯一一次变换（显式）
)
```

`transform_method` 是唯一一次变换：本模块在其上执行检验，效应量方向按
`_ropls_differential_stats` 的定义（两组按字母序 ``group2 - group1``）。

### 显式规则，无隐式默认

- `contrast_id`、`contrast`、`fc_definition`、`fdr_method` 必须显式给出；`use_fdr`
  与 `fdr_method` 必须一致（FH 或 none）。
- `fc_definition="log2_mean_ratio"`：组均值比的 log2（几何均值比），要求线性强度源，
  由 `intensity_scale` 或上游 view 声明；否则报错，不把 log 空间均值差冒充比。
- `fc_definition="difference_of_transformed_means"`：变换后均值差，`contrast` 必须
  声明变换尺度（如 `log2p1`）。
- 两组用 Welch / Mann–Whitney；≥3 组只能用 one-way ANOVA（效应量无方向）。
- FC 阈值只对两组比较有效。
- `selection_rule="statistics_and_vip"` 需要上游真实的 `vip_selected` feature view；
  缺失时报错，不伪造 VIP、也不静默降级为纯统计规则。

### 上游一致性

若 `input_dir/_provenance/feature_views.json` 声明了 `transform_method` 或
`transform_history`，请求的 `transform_method` 必须一致；本模块只做一次变换并
记录历史，不二次变换。

## 输出（每次运行一个比较）

| 文件 | 内容 |
|---|---|
| `differential_selection_statistics.csv` | **全量**特征：statistic / pvalue / padj / fc / fc_definition / contrast_id / fdr_method / selection_status / selected |
| `differential_selection_selected.csv` | 入选子集（合法零命中时只有表头） |
| `differential_selection_up.csv` / `_down.csv` | 按 `fc` 符号拆分的入选子集 |
| `differential_selection_audit.json` | 比较组、样本、方向、方法、阈值、计数、未检验特征 ID |

`selection_status` 区分 `significant` / `not_significant` / `untestable`：未检验
（上游单变量后端没有可用统计）**从不**计入入选，但保留在背景中，ID 列在审计的
`untestable_feature_ids`。状态由公开 helper `selection_status` 生成，
`summarize_selection` 给出计数。

零值按测量值保留，不加伪计数、不填补；`log2_mean_ratio` 仍由既有实现的
“有限正组均值”检查保护（无正值的特征不会被赋予伪计数）。含 NaN/Inf 的输入
直接拒绝，需上游显式预处理。

## 实现来源

统计量、原始 p、BH-FDR 与筛选标签全部来自 step8 既有
`_ropls_differential_stats` / `_bh_fdr` / `_significance`（与 R `p.adjust(method="fdr")`
一致）；本模块不实现检验或 FDR 算法。

## 验证状态

- 单元测试（`tests/test_b_statistics_other.py`）以 scipy 稳定实现对拍检验与 BH，
  覆盖两组方向、FDR 开关、阈值、零命中与背景保留。
- 真实产物为纯 Python 计算，已由单元测试实测；不需要 R。

## Legacy differential extraction

`_legacy_extraction.py` holds the original differential-feature and spectra extraction
implementation; `src.tools.step9_differential_feature_extraction` remains a module alias.

## 独立模型的 VIP 输入

`selection_rule="statistics_and_vip"` 可显式提供 `vip_input_dir`，读取监督模型
`statistical_analysis_simca_result.csv` 的完整VIP分数，避免上游已筛子集限制当前阈值。
输入必须含完成的 `statistics_supervised_adapter.json`、`method_audit.json` 和
`statistics_input` view；namespace、比较编号、分组与样本范围均须对应。
MCP规划可使用 `vip_input_dir="artifact://模型输出逻辑名"`，由执行器解析实际目录。
单因素分析和监督建模可以分别执行；联合筛选使用它们对应同次比较的结果。

全量统计与筛选子集同时保留输入自身的`feature_namespace`；有真实来源时发布`statistics_full`与`statistics_significant`视图，供05检查背景完整性。来源冲突时失败，缺少来源时不从04推断或伪造。
