---
name: statistics_visualization_volcano
kind: tool_documentation
description: statistics_visualization_volcano 的 B 参数决策参考——MOA 自有 03 火山图复核渲染（复用 visualization.plots._plot_volcano，matplotlib 通用原语自拼）：列名契约、Y 轴只用 pvalue、阈值只画线不改色、二色不分上下调的本地契约；来源为 matplotlib 3.11.2 官方文档、方法论文题录与 MOA 本地实现契约。
tools:
  - statistics_visualization_volcano
---

# statistics_visualization_volcano — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 `statistics_visualization_volcano` → 包装 `src/mcp_server/registrations/statistics.py:523-543`
  → `src/tools/statistics/visualization/plots.py::render_volcano`，由同文件 `_plot_volcano` 渲染。
  审计返回 `renderer="src.tools.statistics.visualization.plots._plot_volcano"`。**[本地]**
- 后端：matplotlib **3.11.2**（本机实测，与本机同版本；Python 3.11.18 / pandas 3.1.2 / numpy 2.4.6）做绘制，
  numpy/pandas 做数值化与掩码；**MOA 不重写任何绘图原语**。`requires_external_runtime=false`
  （本地绘制，无需调用 R 或联网）。在无显示器环境可设置 `MPLBACKEND=Agg`。**[本地]**
- **本渲染器是 MOA 自有组合**：matplotlib 官方 `plot_types/index` 页检索 `volcano` 命中 **0**，
  本图由 `scatter` + 3 条参考线自行拼出。**[官方]**
- 功能边界：**只渲染、不重算**。不重算 p/FDR/log2fc，不做多重校正，不画标签/图例/颜色条，不区分上调下调；
  **不是出版级图**（出版图归 C 阶段，见 `src/tools/statistics/visualization/README.md:37-40`）。**[本地]**
- 无选择器分支（无 view/scale 类互斥参数）；当前入口不接收 `figure_axes`。需要测试底层渲染器时，应在项目外通过替身或独立隔离调用验证，不向正式 API 添加测试专用参数。**[本地]**

## 2. 参数

MCP 共 **9 参数**，**7 必填**（与 catalog `required_parameters` 逐项一致）。**[本地]**

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `statistics_csv` | 必填 | — | 既有统计结果表须含 `feature_id`、`pvalue`、`significant` 和两组效应。优先读取 `log2fc`，也接受有明确定义和尺度的 `effect_size`（见 §3）。 |
| `output_dir` | 必填 | — | 只经 `_plot_path` 做一次**存在性**检查，不参与后续路径计算；**本入口不替你创建运行目录** |
| `output_png` | 必填 | — | **纯文件名 + `.png`**（大小写不敏感）；**无默认名**（`VOLCANO_DEFAULT_NAME` 定义但本入口不用） |
| `contrast` | 必填 | — | 比较身份；空/纯空白 `ValueError`。若输入表含 `contrast_id`，或有明确绑定当前文件的来源登记，必须与登记值一致，不能靠标题猜测 |
| `method_identity` | 必填 | — | 方法身份声明；写入返回 JSON。当前默认火山图标题仍由 `Volcano: {contrast}` 组成，方法身份不会自动写进标题 |
| `pvalue_threshold` | 必填 | — | 区间 **`0 < p <= 1`**（`0`/负/>1 拒绝，**`1` 接受** → 线落 y≈0）。**只画 `axhline` 于 `-log10(p)`，不改着色** |
| `log2fc_threshold` | 必填 | — | 非负有限数，按实际横轴单位绘制两条对称参考线。仅当横轴为 `log2fc` 时，1.0 对应线性 2 倍。 |
| `expected_feature_ids` | `None` | — | 给定时做**集合相等**核对（见 §3）；`None` = 完全不核对 |
| `title` | `None` | — | 非空原样进 `set_title`；`""` 与 `None` 同效走兜底 `"Volcano: {contrast}"`。**不写进返回体** |

**固定不开放的底层参数**（matplotlib 参数语义为 **[官方]**，取值选择为 **[本地]**）：
`figsize=(6,5)`（官方默认 `[6.4,4.8]`）、`dpi=300`（官方默认 `'figure'`，即跟随 `figure.dpi=100`）、
`s=15`（官方默认 `lines.markersize**2 = 36`，单位点²）、`alpha=0.6`（官方默认 `None`）、
`c` 为**逐点颜色序列**（官方列举的合法形式之一）、`linestyle="--"`/`color="gray"`/`linewidth=0.8`、
**不传 `bbox_inches`**（= 官方默认 `None`/`standard`，**不是 `tight`**，`pad_inches` 因此不生效）、
不传 `plotnonfinite`（= 官方默认 `False` → NaN 点不绘制）、`tight_layout()` 无参、后端 Agg。**[官方]**

## 3. 关键约束与易错点

- **两组效应**。存在 `log2fc` 列时直接用作横轴。独立差异筛选仅在线性源两组均值均为有限正值且选择 `log2_mean_ratio` 时发布该列。**[本地]**
- 缺少 `log2fc` 时必须有 `effect_size`，每行 `fc_definition` 必须为 `difference_of_transformed_means`，全表 `effect_size_scale` 须为同一非空值且不能为 `not_applicable`。此时横轴显示该尺度。多组无方向效应不能用于此图。**[本地]**
- 返回 `effect_column`、`effect_label` 标明实际横轴。参考线阈值记录在 `thresholds.abs_log2fc` 或 `thresholds.abs_effect_size`。**[本地]**
- **`log2fc` 必须是已取过 log2 的值**：本入口不做任何变换（`values_transformed_by_renderer=False`
  是承诺）。误填线性 fold-change（如 `2.0`/`0.5`）**照画不报错**，点会被错误定位。**[本地]**
- **Y 轴只用 `pvalue`，完全忽略 `padj`**（像素级探针：`pvalue=[0.001,0.5]` 而 `padj=[0.9,0.01]` 时
  `scatter` 的 y 仍是 `-log10(pvalue)`）。轴标签逐字 `-log10(pvalue)`（**纯文本，无 `$…$` 数学排版**）。
  ⚠ 若上游 `significant` 是按 FDR 判的，则**点的高度与颜色不是同一把尺**——不要把 y 高度读作 FDR 显著性。**[本地]**
- **阈值只画参考线、绝不改变着色**（探针：`significant` 全 `False` 而阈值照旧 → 颜色全 `#7f7f7f`，
  参考线仍画出）。`significant` 全来自表里的标签；两个阈值彼此**无一致性校验**（`1.0` + `0.0` 同时接受）。**[本地]**
- **二色、不区分上调/下调**：真 → `#d62728`（= `tab:red`），假 → `#7f7f7f`（= `tab:gray`），
  `log2fc>0` 与 `log2fc<0` 的显著点**同色**；**无标签、无图例、无颜色条、无上下调分色**。**[本地]**
- **`significant` 只接受明确的 `true`/`1`/`yes` 或 `false`/`0`/`no`**。任何其他写法（包括 `Y`、`T`、`1.0`、`NA`、空串）都会明确报错，避免把未知状态静默画成不显著。若存在 `selection_status`，只允许 `significant`、`not_significant`、`untestable`，并检查它与显著标记一致。`untestable` 行必须缺少 p 值，只从图中排除并在返回值中单独计数。**[本地]**
- **`expected_feature_ids` 是集合相等**：子集/超集/重复/空列表**全部报错**（实测），**顺序无关**（`["002","001"]` 通过）。
  `feature_id` 按 `str` 读（**保留前导零**，`table_contracts.py:309`）→ 传整数 `[1,2]` 与 `"001"…` 不等，
  **报错**。该参数只核对 ID 集合，**不核对行数/顺序/数值**。**[本地]**
- **`feature_id` 必须唯一**，剔除首尾空白后为空或重复都会报错。**[本地]**
- **`pvalue` 必须是有限的 `(0, 1]` 数值**。只有明确标记为 `untestable` 的行可以缺少 p 值，并会从图中排除。普通行的 NaN、无穷、非正值或大于 1 都明确失败，不静默丢点。**[本地]**
- **路径守卫 `_plot_path` 三查**（`statistics.py:60-68`）：① 目录须**已存在**；② `output_png` 须是纯 `.png` 文件名；
  ③ 目标已存在/是符号链接 → `FileExistsError` **拒绝覆盖**。实测接受 `.PNG` 与 `.volcano.png`；
  拒绝 `sub/`、绝对路径、`..`、`volcano.jpg`、无扩展名。⚠ **`resolve_run_dir` 只查 `is_dir()`**
  → **任意已存在目录都通过**，README 的「已分配运行目录」是**文案不是强校验**。
  **完整说明见 `statistics_visualization_heatmap`（同一代码路径）**。**[本地]**
- ⚠ **直调 `render_volcano` 与 MCP 入口行为不一致**：`plots.py:106-107` 有
  `os.makedirs(dirname, exist_ok=True)`（缺目录会**自动创建**）且**不拒绝覆盖**。路径安全只在 MCP 入口层成立。**[本地]**
- 火山图默认标题为 `Volcano: {contrast}`。要在图上标注方法身份，请在 `title` 中同时写明比较和方法。**[本地]**
- **本入口无 CJK 字体治理**：`plots.py` 无任何 `rcParams`/`font.sans-serif` 配置，
  本机 `font.sans-serif` 首项 `DejaVu Sans`（无 CJK）；对比 C 侧 `agent_c/plotting/plot_fonts.py:114-132`
  有 `configure_matplotlib_cjk()`。→ 中文 `title`/`contrast` **渲染成缺字方块且不报错**。建议 `title`/`contrast` 用 ASCII。**[本地]**
- **执行器衔接**：`src/module_handoff.py` 的 `_OUTPUT_PARAMETERS`（7 个入口）**无本入口**
  → 规划期**不会**自动补 `output_png`，必须显式给；`inspect_tool(..., detailed=True)` 返回
  `backend/status="unknown"`、`reasons=("No runtime capability probe registered",)`（本轮实测）。**[本地]**
- **坏数据不会静默兜底**：普通行的非数值/非有限 `log2fc` 或 `pvalue`、非法显著标记、状态矛盾、未登记的比较冲突都会失败。只有显式 `untestable` 且 p 值缺失的行可以跳过。若所有行都无法检验，入口失败，不生成空图。`expected_feature_ids=None` 仍表示不做额外的 ID 集合核对。**[本地]**
- 返回值区分 `n_input_features`、实际绘制的 `n_features`、`n_untestable` 及 `untestable_feature_ids`。`n_significant` 只统计实际绘制行的显著标记。返回体**无 `title` 键**、无逐点坐标。**[本地]**
- **不读任何审计文件**：无法自证「画的阈值线」与「表里 `significant` 的判定规则」同源（对比 C 侧会读
  `method_audit.json` 决定用 `pvalue` 还是 `padj`）。**[本地]**

## 4. 未核实

1. **「火山图原始出处」无解**：本轮复核的公开检索（Crossref 4 次、PubMed `"volcano plot"[Title]` 13 条中
   12 条是**同名的化学催化剂 volcano plot**、另 1 条与撤稿相关）**未定位到**任何宣称首次提出的方法学论文。
   → 只能写「**通用惯例，无单一官方规范**」，**不得编造出处**。**未核实**：[未核实]。
2. **matplotlib 官方文档无 volcano 条目**（`plot_types/index` grep 命中 0）→ 本渲染器是 MOA 自有组合；
   只核了官方文档站，未核 Discourse/GitHub/blog。[未核实]
3. P1（Li 2012）**付费期刊版正文**未取回，本手册依据 **arXiv:1103.3434 预印本**；
   预印本与付费版逐字差异未核实。[未核实]
4. P2（Chen 2007）**正文与图**在订阅墙内，仅摘要与题录可核。[未核实]
5. 「PNG 约 1800×1500 px」「`tight_layout` 后实际边界」「负号是连字符」类版面结论属**算术推论/模型推断**，
   本轮**未生成任何图片、未做像素比对**（任务禁用绘图）。[未核实]
6. matplotlib 跨版本（3.8/3.9/3.10）行为差异与 pandas 非 3.1.2 时 `to_numeric`/`astype(str)` 的行为**未核实**
   （只在本机 3.11.2 / 3.1.2 上验过）。[未核实]
7. 是否有权威组织（MSI、Metabolomics Society 等）发布火山图/阈值规范**本轮未检索** → 不得写成「没有这类规范」。[未核实]

## 5. 主要来源

- [官方] `Axes.scatter` — matplotlib 3.11.2，<https://matplotlib.org/stable/api/_as_gen/matplotlib.axes.Axes.scatter.html>（访问 2026-12-18）：`s` 为 points²、`c` 可为长度 n 颜色序列、`alpha` 0..1、`plotnonfinite` 默认 `False`。
- [官方] `Axes.axvline` / `Axes.axhline` — matplotlib 3.11.2 同站页（访问 2026-12-18）：`x`/`y` 在**数据坐标**，`**kwargs` 为 Line2D 属性；`ymin/ymax`、`xmin/xmax` 默认满幅。
- [官方] `pyplot.savefig` / `Figure.savefig` — 3.11.2（访问 2026-12-18）：`dpi` 默认 `'figure'`；`bbox_inches` 默认 `None`（模板写 `standard`，同一语义），`pad_inches` 默认 0.1 仅在 `'tight'` 时生效。
- [官方] `matplotlib.figure.Figure` — 3.11.2（访问 2026-12-18）：`figsize` 默认 `[6.4, 4.8]`（英寸）、`dpi` 默认 `100.0`。`pyplot.close`、`plot_types/index`（`volcano` 命中 0）、rcParams 默认页同批核对。
- [论文] Li W. *Volcano Plots in Analyzing Differential Expressions with mRNA Microarrays*. J Bioinform Comput Biol 2012;10(6):1231003. **DOI 10.1142/S0219720012310038**（arXiv 预印本全文已取）：Y 轴可用 t 或 `-log10(p)` 等价替代；「双过滤」即 `|logFC| > 阈值` 且 `p < 阈值`——与本入口「两条竖线 + 一条横线」几何一致。
- [论文] Chen J J, Wang S-J, Tsai C-A, Lin C-J. *Selection of differentially expressed genes in microarray data analysis*. Pharmacogenomics J 2007;7(3):212-220. **DOI 10.1038/sj.tpj.6500412**（仅摘要可核）：明文写「P 值与 fold-change 可在 volcano plot 中同时展示」。
- [论文] Kumar N, Hoque M A, Sugimoto M. *Robust volcano plot: identification of differential metabolites in the presence of outliers*. BMC Bioinformatics 2018;19:128. **DOI 10.1186/s12859-018-2117-2**（开放获取，全文已取）：明确 X=log2(FC)、Y=−log10(p)；并指出经典火山图受离群值影响。**该文的 p<0.05 与 |log2FC|>1 是其自身实验设置，不是官方规范、也不是 MOA 默认或新任务的科学选择。**
- 四条来源类别的完整题录、逐条定位与未核实原因见同目录 `evidence.md`。
