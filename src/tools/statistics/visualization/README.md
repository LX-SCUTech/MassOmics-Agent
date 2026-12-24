# statistics/visualization（03 可视化）

`plots.py` 提供 03 阶段两个渲染 API：火山图与热图。二者都**只渲染**，不做
变换、标度化、z-score、聚类或显著性重算。

| API | 渲染方式 | 输入 |
|---|---|---|
| `plots.render_volcano` | `visualization/plots.py` 内执行 matplotlib 渲染 | 统计表须含 `feature_id, pvalue, significant` 和下述两组效应 |
| `plots.render_heatmap` | 既有 OPLS/PLS-DA 热图的同一 `imshow` 逻辑与参数（`RdBu_r`, `aspect="auto"`） | 已变换的 feature×sample 矩阵 CSV（第一列为特征索引） |

火山图优先读取 `log2fc`。缺少该列时，允许读取 `effect_size`，要求每行
`fc_definition=difference_of_transformed_means`，且全表 `effect_size_scale` 相同、
非空并且有实际定义。此时横轴显示所声明的尺度，`log2fc_threshold` 按该尺度绘制参考线。

## 硬性约束

1. **不重复变换**。调用方提供已处理的统计表或强度矩阵。两种图都返回
   `transform_history`，由渲染器说明本次绘图未追加数据预处理，无需调用方传入此字段。
   热图要求显式传入 `intensity_scale` 并原样返回。火山图不接收也不返回该字段。
2. **显式身份**。热图要求提供 `feature_ids` 和 `sample_ids`。若编号重复、为空、
   在矩阵中找不到或所选数值含 NaN/Inf，渲染会失败。
   火山图可额外给出 `expected_feature_ids` 用于逐项核对。若来源表含 `contrast_id`，或有明确绑定当前文件的来源登记，`contrast` 必须与登记一致。
3. **显式比较与方法身份**：`contrast`（如 `"Treatment vs Control"`）与
   `method_identity`（如 `"R/ropls PLS-DA (ropls 1.38.0)"` 或明确标为 Python 近似）
   必须给出并写入返回结果。热图默认标题含方法身份与比较，火山图当前默认标题只含比较文字。绘图不会把近似方法标成 R/ropls。
4. **显著性不改判**：火山图直接使用表中 `significant` 标签着色，阈值只绘制参考线。
   如需按其他规则着色，应先用 differential 入口重新生成带有对应标签的表。
5. 输出目录由 `src.run_directories.create_run_directory` 分配；本 API 只在给定
   路径写 PNG，不新建运行目录。

## 返回值

火山图返回 `plot_type, png, contrast, method_identity, statistics_csv, effect_column,
effect_label, thresholds, n_features,
n_input_features, n_untestable, untestable_feature_ids, n_significant, feature_ids,
renderer, values_transformed_by_renderer=False, transform_history`。

热图返回 `plot_type, png, contrast, method_identity, matrix_csv, feature_ids,
sample_ids, intensity_scale, colormap, matrix_shape, value_range, renderer,
values_transformed_by_renderer=False, transform_history`。

## 与出版图（C 阶段）的关系

本目录只提供分析阶段的可复核渲染；报告装配与出版级图仍由 C 阶段负责，
二者共享同一份数值与身份字段。

## 验证状态

- 单元测试以 matplotlib Agg 输出 PNG 并检查文件签名、窗口尺寸与像素内容
  （精确已知数值矩阵）；火山图测试注入替身 pyplot 记录既有渲染器实际收到的
  坐标/颜色/参考线数值，证明渲染器没有改动数据。
