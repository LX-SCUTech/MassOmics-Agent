# statistics/differential（03 差异筛选）

## 职责边界

| 能力 | 位置 | 是否筛选 |
|---|---|---|
| FDR + FC 规则、统计＋VIP 组合规则 | 本目录 `feature_selection.select_differential_features` | **是** |
| 差异谱图提取（CSV → MGF 子集） | 鉴定输入交接模块 `src/tools/shared/artifact_resolve.py` | 否，只做 ID→谱图映射 |

本目录只负责统计筛选。`src.tools.shared.artifact_resolve.materialize_identification_dir` 按特征身份准备 `differential_spectra.mgf` 和 `differential_feature_table.csv`，供鉴定模块读取。

## 入口

```python
from src.tools.statistics.differential.feature_selection import select_differential_features

audit = select_differential_features(
    input_dir, output_dir,                 # output_dir 来自 src.run_directories.create_run_directory
    metadata_csv=metadata_path,
    contrast_id="B_vs_A",                  # 必需的比较身份
    comparison_groups=["A", "B"],          # 第二组相对第一组
    contrast="B vs A",                     # 必须指名比较的分组等级
    fc_definition="log2_mean_ratio",       # 或 "difference_of_transformed_means"
    fdr_method="benjamini_hochberg",       # 或 "none"（use_fdr=False）
    test_method="welch_t",                 # 两组: welch_t / mannwhitney_u；多组: one_way_anova
    use_fdr=True,
    use_fc_threshold=True,
    padj_threshold=0.05, log2fc_threshold=0.58,
    intensity_scale="linear peak area",    # log2_mean_ratio 需要线性强度源
    transform_method="log2p1",             # 本次唯一一次变换（显式）
)
```

两组方向以 `comparison_groups` 的顺序为准，省略时才按组名排序。均值差取第二组减第一组，比值取第二组除以第一组。`contrast` 只描述比较，实际方向见审计的 `effect_direction`。

### 显式规则，无隐式默认

- `contrast_id`、`contrast`、`fc_definition`、`fdr_method` 必须显式给出；`use_fdr`
  与 `fdr_method` 必须一致（`benjamini_hochberg` 或 `none`）。
- 多组总体检验须设 `fc_definition="not_applicable"`、`use_fc_threshold=false`。此时 `fc` 与
  `effect_size` 留空，不生成 `log2fc`；上下调表仅保留表头。两组启用 FC 阈值时不得选择该定义。
- `fc_definition="log2_mean_ratio"`：算术组均值比的 log2，要求线性强度源，
  由 `intensity_scale` 或上游 view 声明；否则报错，不把 log 空间均值差冒充比。
- `fc_definition="difference_of_transformed_means"`：变换后均值差，`contrast` 必须
  声明变换尺度（如 `log2p1`）。
- 两组用 Welch / Mann–Whitney；≥3 组只能用 one-way ANOVA（效应量无方向）。
- 启用 FDR 时提供 `padj_threshold`，关闭时提供 `pvalue_threshold`。只有两组比较可启用 FC 阈值，此时须提供 `log2fc_threshold`。
- `use_fc_threshold=true` 时，每个入选特征的效应量必须有限，且绝对值达到阈值。若所有效应量均无效，则保留全量背景表，筛选结果为零行。只有显式关闭 FC 时才跳过该条件。
- `selection_rule="statistics_and_vip"` 须显式指定 `vip_threshold` 和布尔值 `vip_strict`，还需要上游监督模型的完整 VIP 表、模型审计和
  `statistics_input` view。只有已筛选的 `vip_selected` 子集不能作为完整证据；缺失时报错，
  不伪造 VIP、也不静默降级为纯统计规则。

### 上游一致性

`_matrix.py::input_scale` 核对所选表的尺度证据与变换历史。对已知非线性来源不得再次取对数，冲突声明不能作为线性证明。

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

`_stats.py::_ropls_differential_stats` 与 `_significance` 统一计算统计量、效应量和显著性。两组检验和 BH 校正复用 `univariate/_two_group_core.py`。Mann–Whitney U 使用 SciPy 的 `auto`，逐特征记录实际分支。BH 只纳入有有限 p 值的特征。

## 验证状态

- 单元测试（`tests/test_b_statistics_other.py`）以 scipy 稳定实现对拍检验与 BH，
  覆盖两组方向、FDR 开关、阈值、零命中与背景保留。
- 真实产物为纯 Python 计算，已由单元测试实测；不需要 R。

## 独立模型的 VIP 输入

`selection_rule="statistics_and_vip"` 必须显式提供 `vip_input_dir`。`statistical_analysis_simca_result.csv` 的 VIP 须完整覆盖 `statistics_input` 视图中的模型特征，且全部属于当前差异矩阵。未进入模型的特征仍保留在全量统计背景中，无法通过 VIP 联合筛选。

`statistics_supervised_adapter.json` 的状态须为 `ok`，比较编号须匹配。`method_audit.json` 的分组、视图命名空间和样本集合须与本次比较一致。
MCP规划可使用 `vip_input_dir="artifact://模型输出逻辑名"`，由执行器解析实际目录。
单因素分析和监督建模可以分别执行；联合筛选使用它们对应同次比较的结果。

全量统计与筛选子集同时保留输入自身的`feature_namespace`；有真实来源时发布`statistics_full`与`statistics_significant`视图，供05检查背景完整性。来源冲突时失败，缺少来源时不从04推断或伪造。
