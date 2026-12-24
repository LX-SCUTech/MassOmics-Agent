---
name: statistics_visualization_heatmap
kind: tool_documentation
description: statistics_visualization_heatmap 的 B 参数决策参考——MOA 03 只读热图渲染器（matplotlib Axes.imshow 单张 PNG，只渲染不重变换、不聚类不排序不标度、缺值直接失败）的本地契约与 matplotlib 官方默认差异；来源为 matplotlib 3.11.2 官方文档、colormap 方法论文题录与 MOA 本地实现契约。
tools:
  - statistics_visualization_heatmap
---

# statistics_visualization_heatmap — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 `statistics_visualization_heatmap` → 包装 `src/mcp_server/registrations/statistics.py:545-571`（`statistics_visualization_heatmap_tool`）→ 唯一实现 `src/tools/statistics/visualization/plots.py::render_heatmap`（`:134-211`），**原样调用，无第二份渲染算法**。**[本地]**
- 后端：**上游官方组件 matplotlib 3.11.2** 的 `Axes.imshow` + `Figure.colorbar`（本机实测 matplotlib **3.11.2**、numpy 2.4.6、pandas 3.1.2，与官方文档同版本）**[官方]** + **MOA 自有编排**：参数与身份校验、`index_col=0` 读表、按显式顺序取子矩阵、`isfinite` 门禁、`figsize` 公式、6pt/5pt 字号、`dpi=200`、返回 JSON 字段 **[本地]**。`requires_external_runtime=false` 的真实含义：不调 R/ropls、不调 mixOmics、**不调任何外部程序**，它只是读上游已写好的 `heatmap_*_matrix.csv`。**[本地]**
- **只渲染、不重算/不重变换（本文主责，火山图手册指向本文）**：对矩阵只做原值检查，**不做** log/中心化/z-score/autoscale/缺失填补/显著性判定；输入必须是生产者已经变换过的数值表。返回键 `values_transformed_by_renderer=false` / `transform_history`（值 `none added; matrix values are rendered exactly as stored upstream`）是该契约的机读声明。**本文是「只渲染不重变换」「matplotlib 版本注记」「`_plot_path` 公用守卫」三条共享事实的主责手册**（`statistics_visualization_volcano` 等引用本文）。**[本地]**
- 可达分支：**无分支、无选择器**（一次调用一次 `imshow`；只有 `colormap` 与 `title` 两个可选参数改变外观）。**[本地]**
- 归属边界：`imshow` 的 `aspect`/`cmap`/`vmin`/`vmax`/`norm`/`interpolation`/`origin` 语义与默认、`Figure.colorbar` 的 `label`/`extend`/`spacing`、`set_dpi`/`tight_layout` 状态、`matplotlib.colormaps` 与色图分类属 **[官方]**；MOA **不重写**任何渲染逻辑。

## 2. 参数

MCP 共 **10 参数**、**8 必填**（与 `src/tool_catalog.json` 的 `required_parameters` 逐名一致）。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `matrix_csv` | 必填 | — | 已变换的 **feature×sample** 矩阵；**第 0 列=索引（特征）**、余列=样本列名。**行=特征、列=样本、不转置**（方向由 CSV 布局决定，参数无法改变）；**索引列名不校验**（不要求叫 `feature_id`） |
| `output_dir` | 必填 | — | **只经 MCP 包装层**（`render_heatmap` 不接收它）：须是**已存在**目录否则 `FileNotFoundError`；不建目录、不复用新运行 |
| `output_png` | 必填 | — | 须是**纯文件名**（无路径分隔符）且 `.png` 结尾；已存在或符号链接 → `FileExistsError`（**拒绝覆盖**）。这两条是 **MCP 层契约，不是渲染器的属性** |
| `feature_ids` | 必填 | — | **行**标识，**顺序=图中从上到下**；须是矩阵索引的**子集**；不排序、不聚类 |
| `sample_ids` | 必填 | — | **列**标识，**顺序=图中从左到右**；须是矩阵列名的**子集** |
| `contrast` | 必填（非空） | — | **纯文本**比较身份：只进默认标题与返回 JSON。**不筛样本、不分组、不画组注释条、不做两组比较** |
| `method_identity` | 必填（非空） | — | **纯文本**方法身份：只在**未给 `title`** 时进标题（`f"{method_identity}: {contrast}"`）；不校验是否与真实后端一致、不留审计 |
| `intensity_scale` | 必填（非空） | — | **只是 `colorbar(label=...)` 的标签文字**：**不是** `norm`/`vmin`/`vmax`，**不改变颜色标度**；只校验非空，不与值域交叉核对 |
| `colormap` | **`RdBu_r`** | **`viridis`**（`rcParams["image.cmap"]`） | ⚠ 本地默认 **≠** 官方默认：本地是**发散**色图，官方默认是顺序/感知均匀的 `viridis`。取值=注册表全部名字（本机 182 个），无白名单；非法名由 matplotlib 抛 `ValueError`（`… is not a valid value for cmap`），不降级 |
| `title` | `None` | — | 给了就**完全替代**默认标题 ⇒ **`method_identity`/`contrast` 不再出现在图上**（§3-②）。要保留方法身份就**不要传 `title`** |

**本入口不开放**：`vmin`/`vmax`、`norm`、`interpolation`、`origin`、`extent`、`alpha`、`dpi`、`figsize`、`aspect`、`colorbar.extend/shrink`、`cluster*`/排序开关/`display_top_n`/`page_size`、显著性阈值、缺失值填补策略、任何尺度变换开关（`intensity_scale` 不是开关）。**[本地]**

## 3. 关键约束与易错点

1. **[本地] 取子集是静默的**：只取 `feature_ids`/`sample_ids` 列出的行列，矩阵里**多余的行/列被静默丢弃**（不报错、不提示，只能从返回的 `matrix_shape` 反推）。反之——**缺行/缺列 → `ValueError`**（`heatmap matrix lacks explicit feature/sample ids: […]`，只列前 5 个）；索引重复 → `ValueError`（`… duplicated feature ids in its index`）；id 为空/重复/传单个字符串 → `ValueError`（`_identity_list`，str/bytes 被显式拒绝）。
2. **[本地] 非有限值直接失败、不填补**：`np.isfinite(values).all()` 否则 `ValueError("heatmap matrix contains non-finite values; no implicit imputation")`（`plots.py:174-175`），**发生在 `imshow` 之前、不出图**。好处：不会把缺失值画成最低强度色；代价：**任何含一个 NaN 的子矩阵都整张失败**，须先在上游用显式填补策略消掉缺失再画。**只校验子矩阵**（`to_numpy` 只作用于 `frame.loc[rows, columns]`）⇒ 未被选中的行列即使有 NaN 也不拦，别以为整表已干净。非数值字符串由 numpy 裸抛 `ValueError("could not convert string to float: …")`（**不是**本入口的契约文案，勿承诺具体消息）。
3. **[官方] 色标默认不对称、不绕零、不截断**：`ax.imshow(values, aspect="auto", cmap=colormap)` —— **只传这三个 kwargs，不传 `vmin`/`vmax`/`norm`**（`plots.py:187`）⇒ 官方语义「vmin and vmax define the data range that the colormap covers. **By default, the colormap covers the complete value range of the supplied data**」「**By default, a linear scaling is used**, mapping the lowest value to 0 and the highest to 1」。⇒ 用发散色图时**中间的白色 = 数据中点，不是零、不是「无变化」**；不按分位数截断、不压缩离群；**颜色不是阈值判定**（无显著性格、无参考线）⇒ 不可把「红」读成「上调显著」。**[官方]+[本地]**
4. **[本地] 与 C 侧 `annotated_heatmap` 语义相反，别混读**：C 侧跨零自动 `RdBu_r` + **对称色限**、不跨零改 `viridis`，并**默认行聚类 + 按组排样本**、默认 60 行/页分页、出 PNG/SVG/PDF 与审计；本入口**无 `vmin/vmax`、无聚类、无排序、无分页、无审计**，只出一张 PNG。⇒ 同一份数据在两处画出来**颜色含义与行列顺序都不同**。**本入口的行/列位置不代表任何相似性、排序或分组。**
5. **[本地] 可读性无任何保护**：`figsize=(10, max(3.0, 0.3*len(rows)+1.5))`、`fig.set_dpi(200)`（火山图是 300）、行标签 `fontsize=6`、列标签 `rotation=90` 且 `fontsize=5`（硬编码）⇒ **宽恒 10 in、高只随行数增长**；无行数上限、无分页、无标签换行、**无碰撞检测**。⚠ **`tests/test_heatmap_readability.py` 测的是 C 侧**（该文件第 23 行 `from agent_c.scientific_plots import …`），**与 B 本入口无关**，勿据它推断本入口行为。本入口是「已选好、行数少」的最后一公里渲染，大批量候选图走 C 侧出版图路径（`src/tools/statistics/visualization/README.md:37-40`）。
6. **[本地] CJK 字体无治理**：本入口**不设** `rcParams['font.family']`/`font.sans-serif`、无字体回退（C 侧有 `configure_matplotlib_cjk()`）。**推断**：含中文的 `feature_ids`/`sample_ids`/`title`/`intensity_scale` 在默认 DejaVu Sans 下可能缺字（受纪律限制**未实测**）；建议用拉丁 ID。
7. **[官方] 写死但必须知道的三项官方默认**（本入口未覆盖）：`origin='upper'`（**数组第 0 行画在图上部**，与「从下往上」的直觉相反）；`aspect="auto"`（**非方形像素**）；`interpolation='auto'`（官方：放大 >3 倍用 `nearest`，否则 `hanning` 抗锯齿 ⇒ 图被压小时像素被平滑**混色**，单格极值可能被邻格洗淡）。另 `fig.tight_layout()` 在官方 `figure_api` 现列于「Discouraged or deprecated」（官方建议 `set_layout_engine`）。
8. **[官方] 版本注记（本文主责）**：按 **matplotlib 3.11.2** 行为编写。**3.11.0「Rendering of images now more accurate… Nearly all image output has changed」**⇒ 同一矩阵同参数在**跨版本**上产出的 PNG 像素**不保证逐位复现**。`matplotlib.cm.get_cmap` 在 **3.6 起 pending deprecation、3.9 起被移除**，官方改用 `matplotlib.colormaps[name]`；本入口只把字符串交给 `imshow(cmap=…)`，**不受该移除影响**，但示例代码勿用旧 API。
9. **[本地] `_plot_path` 公用守卫（本文主责，火山图共用同一函数）**：`statistics.py:60-69` → `resolve_run_dir(output_dir)` **只查 `is_dir()`**（`_result.py:144-151`）⇒ **任何已存在目录都通过**，「必须是 `src.run_directories` 分配的运行目录」是**文案不是强校验**；再查 `Path(filename).name == filename` 且 `.png` 结尾（拒绝对路径/子目录/`..`/无扩展名/非 `.png`）→ 否则 `ValueError("output_png must be a plain .png filename inside output_dir")`；目标已存在或 symlink → `FileExistsError("refusing to overwrite an existing output: …")`。**直接调 `render_heatmap`（不经 MCP）时这两层保护都没有**：它只 `makedirs(exist_ok=True)` 后覆盖式写盘。
10. **[本地] 三处真实不一致（只登记、未改代码）**：① **模块 docstring `plots.py:6-9` 承诺「发现需要变换的情况直接报错并指出应由上游完成」，实现没有这项检测**——`:155-175` 只有非空/存在性/索引列名/`isfinite` 校验，**不检查值是否 log 尺度、不检查是否需 z-score、不与 `intensity_scale` 交叉核对值域**（声明 `log2` 但含负数也不报）⇒ 尺度真实性只能靠调用方保证。② **传 `title` 即抹掉 `method_identity`/`contrast` 的图面显示**（`:193` `ax.set_title(title or f"{method_identity}: {contrast}")`），与 docstring `:17-18`「图中标注实际方法身份…下游报告据此引用」及 `visualization/README.md` 硬性约束 3 直接冲突（火山图 `:114` 同病）。③ `HEATMAP_AUDIT_NAME`/`HEATMAP_DEFAULT_NAME` 定义却**从未使用**（`:30-31` 仅出现在 `__all__`）⇒ **本入口不写任何审计 JSON**，落盘的唯一产物是 `output_png`；**B 不得承诺审计产物。**
11. **[本地] 输出文件名**：`src/tool_catalog.json` 将 `output_png` 列为必填项，本工具未在 `output_filenames` 声明固定文件名。C 的内置差异热图由 `agent_c/evidence_figures.py::render_heatmap` 单独处理。
12. **[本地] 与 HCA 叶序不能直连**：本入口**只读 `matrix_csv` 一个数值输入**、不读任何 linkage 表；要按 HCA 叶序排行，须由调用方把 `labels.linkage_order` 排好的 `feature_ids` 传进来。⚠ 列名也不同：`agent_c/scientific_plot_data.py:754` 另算的 `hca_linkage.csv` 列名为 `left/right/distance/count`，而 HCA 入口 `linkage.csv` 是 `child1/child2/distance/count` ⇒ **不可互换**（该点主责在 `statistics_unsupervised_hca`）。
13. **[本地] `colormap` 选型无官方「正确性」**：官方只说感知均匀色图「is the best choice **for many applications**」、Diverging「should be used when… the data deviates around zero」、CVD 角度「avoiding colormaps with both red and green will avoid many problems」；**论文** Crameri 2020 主张感知均匀的重要性并指出「热图瓦片相连可改变单格颜色」，Nuñez 2018 给出 Cividis 的 CVD 设计。**这些都是官方建议/论文主张，不是本入口的程序默认，也不自动成为新任务的科学选择**；本地默认 `RdBu_r` 属官方点名的 Diverging good option，但用于纯正强度矩阵并不在官方「绕零」建议语境里。本入口**不提供灰度兼容性检查**、**只出 PNG**（无 PDF/SVG）。
14. **[本地] 可用测试证据**：`tests/test_b_statistics_other.py:648-731` 断言 `axes.images[0].get_array()` 逐元素等于 `matrix.loc[rows, columns]`、刻度顺序、`cmap.name == "RdBu_r"` —— 可复核 §1/§3-1/§3-3（**引测试须给文件与行号，不得写成「官方行为」**）。

## 4. 未核实

- **[未核实] `matplotlib.colormaps` 注册表的独立官方页面**（`api/matplotlib.colormaps.html` 等）：本机访问 stable 站返回 **404**、`api/index.html` 查无此页 ⇒ 改用 `api_changes_3.6.0`/`3.9.0` 原文替代。**不是官方没有说明。**
- **[未核实] `imshow` 专用 tutorial 页、`whats_new_3.11.0` 页**：本机 stable 站 404 ⇒ 用 `Axes.imshow` 参数页与 `api_changes_3.11.0` 替代。
- **[未核实] Kovesi《Good colour maps》(arXiv:1509.03700) 原文**：Crossref 查询未返回该记录、本轮未抓 arXiv ⇒ 只引官方页 `References` 的转引形式，不引内容。
- **[未核实] Crameri `scientific-colour-maps`（DOI 10.5281/zenodo.1243862）元数据**：handle 存在但 Zenodo 直连被拒 ⇒ 作者/标题/版本未核实，不编造。
- **[未核实] 期刊对图最小字号/分辨率的要求**：本轮未取作者须知页、`web_search` 不可用 ⇒ **本文不写任何期刊 dpi/字号要求**。
- **[未核实] 含中文标签是否真渲染成方块**：受「不得生成真实图片或执行绘图」纪律限制未渲染，§3-6 为推断。
- **[未核实] 跨 matplotlib 版本的实测像素差异**：只按 3.11.0 发布说明推断，未跨版本实跑。
- **[未核实] 真实数据表现与行数经验值**：未在任何真实矩阵上运行（纪律禁止），`figsize` 的像素/内存估算为推演。

## 5. 主要来源

- [官方] `matplotlib.axes.Axes.imshow — Matplotlib 3.11.2 documentation`（`aspect`/`cmap`/`norm`/`vmin`/`vmax`/`interpolation`/`origin` 段）https://matplotlib.org/stable/api/_as_gen/matplotlib.axes.Axes.imshow.html —— 访问 2026-12-18
- [官方] `matplotlib.figure.Figure.colorbar`（`mappable`/`label`/`extend`/`spacing`）、`figure_api`（`set_dpi`、`tight_layout` 归「Discouraged or deprecated」）—— 同站 3.11.2 —— 访问 2026-12-18
- [官方] `Choosing Colormaps in Matplotlib`（`users/explain/colors/colormaps.html`：感知均匀建议、色图分类、Diverging 适用场景、灰度与 CVD 段）—— 访问 2026-12-18
- [官方] `API Changes for 3.6.0` / `3.9.0`（`cm.get_cmap` pending deprecation → removed，改用 `matplotlib.colormaps[name]`）、`API Changes for 3.11.0`（「Rendering of images now more accurate… Nearly all image output has changed」）—— 访问 2026-12-18
- [论文] Crameri F, Shephard GE, Heron PJ 2020, *Nature Communications* 11:5444, DOI 10.1038/s41467-020-19160-7（PMC7595127）；Nuñez JR, Anderton CR, Renslow RS 2018, *PLOS ONE*, DOI 10.1371/journal.pone.0199239 —— **方法论文，非官方要求**
- [本地] `src/tools/statistics/visualization/plots.py`（模块 docstring `:1-17`、`_identity_list:34-42`、常量 `:29-31`、`render_heatmap:134-211`）、`src/tools/statistics/visualization/README.md`（硬性约束 1-5、返回值、与 C 的关系）、`src/mcp_server/registrations/statistics.py:60-69,545-571`、`src/mcp_server/registrations/_result.py:22,103-114,144-151`、`src/module_handoff.py:20-28`、`src/tool_catalog.json`（本入口条目）、`tests/test_b_mcp_exposure.py:54`（schema 哈希 `9f1be274…0abf35` ⇒ **不得改 description/schema**）、`tests/test_heatmap_readability.py:23`（测 C，非本入口）、`tests/test_b_statistics_other.py:648-731`。完整题录、逐行定位与未核实原因见同目录 `evidence.md`。
