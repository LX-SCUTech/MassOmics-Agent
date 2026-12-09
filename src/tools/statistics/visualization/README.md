# statistics/visualization（03 可视化）

`plots.py` 提供 03 阶段两个渲染 API：火山图与热图。二者都**只渲染**，不做
变换、标度化、z-score、聚类或显著性重算。

| API | 渲染方式 | 输入 |
|---|---|---|
| `plots.render_volcano` | 调用既有 `src.tools.step8_statistical_analysis._plot_volcano` | 统计表（`feature_id, log2fc, pvalue, significant, …`） |
| `plots.render_heatmap` | 既有 OPLS/PLS-DA 热图的同一 `imshow` 逻辑与参数（`RdBu_r`, `aspect="auto"`） | 已变换的 feature×sample 矩阵 CSV（第一列为特征索引） |

## 硬性约束

1. **不重复变换**：去掉后缀后矩阵原值直接交给渲染器；没有 log、中心化、缩放。
   输入中的数值必须已经是生产者完成一次变换后的值。上游 `transform_history`
   与 `intensity_scale` 必须由调用方显式声明并原样写进返回结果。
2. **显式身份**：`feature_ids`、`sample_ids` 必须由调用方给出；与表不符、重复、
   为空、缺列/缺行、含 NaN/Inf 都直接失败，不填补、不猜测。
   火山图可额外给出 `expected_feature_ids` 用于逐项核对。
3. **显式比较与方法身份**：`contrast`（如 `"Treatment vs Control"`）与
   `method_identity`（如 `"R/ropls PLS-DA (ropls 1.38.0)"` 或明确标为 Python 近似）
   必须给出，写入返回结果与图标题；绘图不会把近似方法标成 R/ropls。
4. **显著性不改判**：火山图直接使用表中 `significant` 标签着色，阈值只绘制参考线。
   如需按其他规则着色，应先用 differential 入口重新生成带有对应标签的表。
5. 输出目录由 `src.run_directories.create_run_directory` 分配；本 API 只在给定
   路径写 PNG，不新建运行目录。

## 返回值

火山图返回 `plot_type, png, contrast, method_identity, thresholds, n_features,
n_significant, feature_ids, renderer, values_transformed_by_renderer=False,
transform_history`。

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
