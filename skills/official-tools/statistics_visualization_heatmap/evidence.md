# statistics_visualization_heatmap — 证据附录（人工查证）

> **2026-12-24 实现变更**　以下相对路径均从 `src/tools/statistics/` 起算。`visualization/plots.py` 同时提供 `render_heatmap` 与 `_plot_volcano`。
> 下文保留迁移前的查证记录。历史路径、行号、参数行为及探针结果仅说明当时版本，当前契约见同目录 `SKILL.md`。

> 本文件 **B 不读**（`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`）。
> 面向主代理与复核者：完整题录、逐行定位、本轮复核记录、逐条未核实原因。
> 调查底稿：`outputspace/20261218_111029_634698/reports/20_statistics_visualization_heatmap.md`（435 行，已复核）。
> 复核结论：`…/复核记录.md`「20 · statistics_visualization_heatmap」两节（含主代理**撤回一条驳回**的更正）。
> 取证在运行目录 `…/scripts/statistics_visualization_heatmap/`（探针 + 26 个下载件 + `evidence_index.md`）。
> 环境：`<conda_env>/moa/bin/python`，Python 3.11.18、**matplotlib 3.11.2**、numpy 2.4.6、pandas 3.1.2；
> 官方文档访问日期 **2026-12-18**（北京时间）。建设期未改任何代码/测试/配置，未提交 Git，**未绘图、未生成任何真实图片**。

## 1. 归属与本地定位（逐条可回查）

| 层 | 归属 | 定位（本轮逐行实读） |
|---|---|---|
| 注册 `register_statistics(mcp)` + `@mcp.tool(name="statistics_visualization_heatmap")` + `statistics_visualization_heatmap_tool` | **MOA 自有编排** | `src/mcp_server/registrations/statistics.py:71`（注册函数）、`:545-571`（工具与包装体） |
| 唯一实现 `render_heatmap` | **MOA 自有编排** | `src/tools/statistics/visualization/plots.py:134-211`；全仓 `grep render_heatmap` 仅本文件定义 + `statistics.py:563` 一处调用 |
| 模块 docstring 设计约束（只做原值检查、显式身份、复用既有渲染） | **MOA 自有** | `plots.py:1-17`（**「发现需要变换的情况直接报错」在 `:6-9`**） |
| `_identity_list`（str/bytes 拒绝、逐项 strip、去重） | **MOA 自有** | `plots.py:34-42` |
| 常量 `VOLCANO_DEFAULT_NAME`/`HEATMAP_DEFAULT_NAME`/`HEATMAP_AUDIT_NAME` | **MOA 自有（残留）** | `plots.py:29-31`；`__all__` 在 `:214-215` |
| 参数/身份校验、`read_csv(index_col=0, dtype={0:str})`、`loc[rows, columns]`、`isfinite` 门禁 | **MOA 自有** | `plots.py:155-175` |
| `Figure(figsize=(10, max(3.0, 0.3*len(rows)+1.5)))`、6pt/5pt、`rotation=90`、`dpi=200`、`print_png` | **MOA 自有** | `plots.py:184-200` |
| 返回 JSON 字段与 `renderer`/`values_transformed_by_renderer`/`transform_history` | **MOA 自有 schema** | `plots.py:201-211` |
| `_plot_path` PNG 出口守卫 | **MOA 自有（heatmap 与 volcano 共用）** | `statistics.py:60-69`；`resolve_run_dir` 在 `_result.py:144-151` |
| `tool_payload` 统一包裹与 `INLINE_TABLE_LIMIT=1000` 行内上限 | **MOA 自有** | `_result.py:22,48-114`（`jsonable` 对 ndarray 判 `value.size > 1000`，`:79-81`） |
| `Axes.imshow` 的 `aspect`/`cmap`/`norm`/`vmin`/`vmax`/`interpolation`/`origin` 语义与默认、`Figure.colorbar` 的 `label`/`extend`/`spacing`、`Figure.set_dpi`/`tight_layout` 状态、「Rendering of images now more accurate」 | **底层官方组件（matplotlib）** | `plots.py:187-195`；官方页见 §3 |
| `np.isfinite`/`to_numpy(dtype=float)`/`min`/`max`、`pd.read_csv`/`DataFrame.loc` | **底层组件** | `plots.py:163,173-175,207` |
| 执行器默认文件名路径 | **MOA 自有（A 侧）** | `src/module_handoff.py:20-28` 的 `_OUTPUT_PARAMETERS` 7 项**不含本入口** ⇒ 执行器不补 `output_png` |
| 既有技能绑定 | **无** | 本轮 `grep -rl "statistics_visualization_heatmap" skills/` **零命中**（本手册是本入口第一篇；复核记录 §20 发现 6 同） |
| 与 C 侧的关系 | 两条独立路径 | `agent_c/scientific_plots.py::render_annotated_heatmap`（另一产物线）；`visualization/README.md:37-40` 明写出版级图归 C |

**不做的事**（本地事实，读码确认）：不调 log/中心化/z-score/autoscale/`norm`/`vmin`/`vmax`；不聚类、不排序
（全文无 `scipy`/`linkage`/`dendrogram`/`sort`/`argsort`）；不填补缺失（`isfinite` 直接失败）；不写审计 JSON
（`HEATMAP_AUDIT_NAME` 无调用点）；不画组注释条、不做两组比较；不产出 SVG/PDF；不设 CJK 字体。

## 2. 本轮重新核实的事实（与调查报告逐条对齐）

| 报告断言 | 本轮独立核实 | 结果 |
|---|---|---|
| 绘图只传 `aspect="auto"` 与 `cmap=colormap`，**不传 `vmin`/`vmax`/`norm`** | 实读 `plots.py:187` | 一致 |
| 默认 `colormap="RdBu_r"`，**≠** 官方默认 `viridis` | `plots.py:143`；官方 `Axes.imshow` 页 `cmap` 段：`default: rcParams["image.cmap"] (default: 'viridis')` | 一致 |
| 字号 `ytick=6`/`xtick=5`、`rotation=90`、`figsize=(10, max(3.0, 0.3n+1.5))`、`fig.set_dpi(200)` | 实读 `plots.py:184,190,192,195`；探针 `probe_heatmap_effective.json` 记录 `figure_dpi=200`、`figure_size_inches=[10.0,3.0]`（2 行）、`ytick_fontsize=[6.0]`、`xtick_fontsize=[5.0]`、`xtick_rotation=[90.0]`、`aspect="auto"`、`interpolation="auto"`、`cmap_name="RdBu_r"`、`vmin=1.0`/`vmax=6.0`（数据自身范围） | 一致 |
| 火山图 dpi 是 300 | 归属 `src.tools.statistics.visualization.plots._plot_volcano`（本入口不涉）；本手册只作对比注记 | 一致（引用） |
| 非有限值 `ValueError`、**无隐式填补** | `plots.py:174-175`；15 组探针 `nan_value` 得 `heatmap matrix contains non-finite values; no implicit imputation` | 一致 |
| 三处真实不一致 ①模块 docstring 承诺报错检测、实现无 ②`title` 抹掉身份 ③`HEATMAP_AUDIT_NAME`/`HEATMAP_DEFAULT_NAME` 未用 | ① `plots.py:6-9` vs `:155-175`；② `:193` vs `:17-18`；③ `:30-31` + `__all__` `:214-215`，全仓无其他引用 | **一致（见 §4 更正记录：主代理已撤回对 ①的驳回）** |
| `tests/test_heatmap_readability.py` 测 C，不触碰本入口 | 实读该文件第 23 行 `from agent_c.scientific_plots import …` | 一致 |
| `_plot_path` 守卫与 `resolve_run_dir` 只查 `is_dir()` | 实读 `statistics.py:60-69`、`_result.py:144-151` | 一致 |
| 本入口无 CJK 字体治理 | `plots.py` 全文无 `rcParams`/`font`/`configure_matplotlib_cjk` 调用；C 侧有 `configure_matplotlib_cjk()` | 一致 |
| `hca_linkage.csv` 列 `left/right` 与 HCA `linkage.csv` 列 `child1/child2` 不可直连 | 实读 `agent_c/scientific_plot_data.py:753-754`（`["left","right","distance","count"]`） | 一致（**主责在 HCA 手册，本手册只写一句 + 指向**） |
| 本入口无既有技能绑定 | `grep -rl "statistics_visualization_heatmap" skills/` 零命中 | 一致 |
| `tests/test_b_mcp_exposure.py:54` 钉住 schema 哈希 | 实读 `:54`：`'statistics_visualization_heatmap': '9f1be2741bfcc8c1197d39471c578469a464c14de5b22210baf7ebe5fe0abf35'` | 一致（**未重算哈希**，见 §5-7） |
| catalog 条目：`backend="Python/matplotlib imshow renderer"`、`requires_external_runtime=false`、`limitations` 仅 2 条、`required_parameters` 8 项 | 本轮 `json.load(src/tool_catalog.json)` 读回，逐字段核对 | 一致 |

**本轮新增的一条事实（报告未列，已在 SKILL.md §1 写入）**：`_result.py:22` 的 `INLINE_TABLE_LIMIT=1000`
带 `:79-81` 的 `value.size > 1000` 上限，但**本入口不返回 ndarray/DataFrame**（只返回标量、字符串与定长列表），
故该行内上限**不构成本入口的规模限制**（对比 `statistics_unsupervised_hca` 的 N≤45 硬卡）；本入口唯一的规模
限制是**性能与可读性**（`figsize` 高度线性增长、无分页/无碰撞检测）。报告未声称相反事实，属补充。

## 3. 一手来源清单（完整题录）

### 3.1 matplotlib 官方文档 —— **版本 3.11.2**（与本机 `matplotlib.__version__=="3.11.2"` 一致；访问 2026-12-18）

| # | 题名 / 页标 | URL | 本手册用到的段落 |
|---|---|---|---|
| 1 | `matplotlib.axes.Axes.imshow — Matplotlib 3.11.2 documentation` | https://matplotlib.org/stable/api/_as_gen/matplotlib.axes.Axes.imshow.html | 签名全表；`aspect`（`'auto'` = 「the aspect is adjusted so that the data fit in the Axes. In general, this will result in non-square pixels」）；`cmap`（`default: rcParams["image.cmap"] (default: 'viridis')`）；`norm`（「By default, a linear scaling is used, mapping the lowest value to 0 and the highest to 1」）；`vmin`/`vmax`（「By default, the colormap covers the complete value range of the supplied data」）；`interpolation`（`'auto'`：放大 >3 倍用 `nearest`，否则 `hanning`）；`origin`（`default: 'upper'`，「typically used for matrices and images」）；图像像素由 Axes 尺寸与 dpi 决定（重采样伪影） |
| 2 | `matplotlib.figure.Figure.colorbar — Matplotlib 3.11.2 documentation` | https://matplotlib.org/stable/api/_as_gen/matplotlib.figure.Figure.colorbar.html | `mappable`（`Figure.colorbar` 必填）、`label`（色条长轴标签）、`extend {'neither','both','min','max'}`（默认 `'neither'`）、`fraction` 0.15 / `shrink` 1.0 / `aspect` 20 / `pad`、`spacing {'uniform','proportional'}` |
| 3 | `Choosing Colormaps in Matplotlib`（页标 `Colormaps`） | https://matplotlib.org/stable/users/explain/colors/colormaps.html | 「For many applications, a perceptually uniform colormap is the best choice」；Sequential/Diverging/Cyclic/Qualitative 分类；Diverging「should be used when the information being plotted has a critical middle value… or when the data deviates around zero」、`BrBG`/`RdBu` 为 good options、家族名单含 `RdBu_r` 类目、`berlin/managua/vanimo` 取自 Crameri version 8.0.1；灰度可读性段（`Accent/hsv/jet/turbo` 灰度来回变）；CVD 段「avoiding colormaps with both red and green will avoid many problems」 |
| 4 | `matplotlib.figure` API（`figure_api.html`） | https://matplotlib.org/stable/api/figure_api.html | `Figure.subplots`、`Figure.set_dpi`（「Set the resolution of the figure in dots-per-inch」）、`Figure.tight_layout` 列于「Discouraged or deprecated」（官方建议 `Figure.set_layout_engine`） |
| 5 | `Quick start guide` | https://matplotlib.org/stable/users/explain/quick_start.html | 仅用于核对 Figure/axes 基本词汇；本入口不使用高层 pyplot 工作流 |
| 6 | `API Changes for 3.6.0` | https://matplotlib.org/stable/api/prev_api_changes/api_changes_3.6.0.html | 「Pending deprecation top-level cmap registration and access functions in mpl.cm」：3.5 引入 `matplotlib.colormaps`（`ColormapRegistry` 实例），3.6 把 `matplotlib.cm.get_cmap/register_cmap/unregister_cmap` 标 pending deprecation，改指向 `matplotlib.colormaps[name]` |
| 7 | `API Changes for 3.9.0` | https://matplotlib.org/stable/api/prev_api_changes/api_changes_3.9.0.html | **Removals**「Top-level cmap registration and access functions in mpl.cm」：`matplotlib.cm.get_cmap`/`register_cmap`/`unregister_cmap`/`pyplot.register_cmap` 已移除；`matplotlib.pyplot.get_cmap` 「will stay available for backward compatibility」 |
| 8 | `API Changes for 3.11.0` | https://matplotlib.org/stable/api/prev_api_changes/api_changes_3.11.0.html | 「**Rendering of images now more accurate**… **Nearly all image output has changed**, but often only at a subtle level that is not obvious qualitatively」⇒ **跨版本像素不保证**；另 `Axes.hist2d` 对齐 `imshow` 的自动缩放语义（本入口不涉及） |
| 9 | `matplotlib API index` | https://matplotlib.org/stable/api/index.html | 用于**核对路径**：`https://matplotlib.org/stable/api/matplotlib.colormaps.html` 返回 **404**，索引中 `Colormap` 条目只指向 `matplotlib.colors.*` ⇒ 无独立 registry 专页（见 §5-1） |

**本机版本核对（只读、未出图）**：`matplotlib.__version__ == "3.11.2"`；`matplotlib.colormaps['definitely_not_a_colormap_xyz']`
抛 `KeyError`；`len(list(matplotlib.colormaps)) == 182`（含 `RdBu_r`/`RdBu`/`viridis`）。
非法 `colormap` 经本入口时由 `imshow` 抛 `ValueError: '…' is not a valid value for cmap.…`（探针 `unknown_colormap`），
**文案属 matplotlib、非本入口自造**。

### 3.2 论文（**方法论文，非官方要求**）

| # | 题名 | 作者 | 年 | DOI / 定位 | 核实情况 |
|---|---|---|---|---|---|
| 1 | The misuse of colour in science communication | Crameri F, Shephard GE, Heron PJ | 2020 | DOI **10.1038/s41467-020-19160-7**；*Nature Communications* **11**, 5444；PMC 全文 **PMC7595127** | Crossref + PMC 正文均已取（`sources/crossref_crameri2020*.json`、`sources/pmc7595127.txt`）。相关原文：感知均匀色图「weights the same data variation equally all across the dataspace」、彩虹类可造成「more than seven percent」的视觉误读；**热图瓦片**「Common heatmaps with directly connected colour tiles, as opposed to tiles with gaps in between, can alter individual colours significantly」——本入口 `imshow` 正是连续瓦片，属**论文陈述，不是本入口默认、不是官方要求** |
| 2 | Optimizing colormaps with consideration for color vision deficiency to enable accurate interpretation of scientific data | Nuñez JR, Anderton CR, Renslow RS | 2018-08-01 | DOI **10.1371/journal.pone.0199239**；*PLOS ONE* | Crossref 已核实（`sources/crossref_nuñez2018.json`）。仅作 CVD 色图设计的方法论文（Cividis） |
| 3 | scientific-colour-maps（Crameri 色图归档） | F. Crameri | — | DOI **10.5281/zenodo.1243862** | **部分核实**：`doi.org/api/handles` 存在 handle 并指向 `zenodo.org/doi/…`；Zenodo 直连被拒（`curl: (7) Connection refused`）⇒ **元数据未取得**，不编造作者/标题/版本 |
| 4 | Good colour maps: How to design them | P. Kovesi | 2015 | 官方页 `References` 写作 `https://arxiv.org/abs/1509.03700` | **未核实**：Crossref bibliographic 查询未返回该记录、本轮未抓 arXiv ⇒ 只引官方转引形式 |

## 4. 更正 / 与调查报告及复核记录的关系

1. **主代理已撤回一条驳回（重要）**：`复核记录.md` 首轮判定「模块文档承诺『发现需要变换就报错』」为**驳回**（「仓库内未定位到该表述」），
   随后在「20 号复核更正（主代理自我纠正，2026-12-18）」中**撤回**，确认 `src/tools/statistics/visualization/plots.py:6-9`
   确有该承诺而实现只有 `isfinite` + 索引/列名核对（`:174-175`）。**本手册按「成立」登记为三处真实不一致之一（SKILL.md §3-10①）。**
2. **维持驳回**：关于《已有技能对照.md》§二「共 10 个」与名单矛盾的指控不成立（名单与注文同为 10）。本手册不使用该指控。
3. **归属纠错**：`linkage.csv` 列名（`child1/child2`）vs `hca_linkage.csv`（`left/right`）的**主责在 `statistics_unsupervised_hca`**；
   本手册只写一句并指向该主责手册，未越界展开。
4. **本轮未发现与调查报告不一致的事实**。唯一补充见 §2 末段（`INLINE_TABLE_LIMIT` 与本入口无关）。
   报告 §5.3 涉及的宽表和长表差异来自已退役的旧版模板及渲染程序，与当前工具输入无关。
5. **表述修正（不得改写事实口径）**：报告 §3.1 写「`intensity_scale` 声明 log2 但矩阵含负数也不报」——本手册写作
   「只校验非空，不与值域交叉核对」，**不承诺任何具体报错/不报错文案**。
6. **本手册主写的三条共享事实**（口径卡第五节）：「只渲染不重变换 + `values_transformed_by_renderer=false`/
   `transform_history` 语义」、「matplotlib 3.11.2 版本注记（含 3.11.0 重采样改动、`cm.get_cmap` 3.9 移除）」、
   「`_plot_path` 公用守卫」；另含「`tests/test_heatmap_readability.py` 测 C」与「CJK 字体风险」两条易被误引点。

## 5. 逐条未核实（**每项都写了原因；没有任何一项写成「官方没有说明」**）

1. **`matplotlib.colormaps` 注册表的独立官方页面**（`api/matplotlib.colormaps.html`、`api/colormaps.html`、`api/matplotlib.html`）：
   本机访问 stable 站均 **404**，`api/index.html` 查无此页 ⇒ 改用 `api_changes_3.6.0`/`3.9.0` 原文。属**本机未取得**。
2. **`imshow` 专用 tutorial 页**（`tutorials/images/imshow.html`）、**`whats_new_3.11.0` 页**：同样 404 ⇒ 改用
   `Axes.imshow` 参数页与 `api_changes_3.11.0` 的「Rendering of images now more accurate」段。
3. **Kovesi arXiv:1509.03700 原文**：Crossref 未返回该记录、未抓 arXiv ⇒ 只作官方页的转引。
4. **Crameri `scientific-colour-maps` 元数据**：Zenodo 直连被拒 ⇒ 只写「DOI handle 存在 + 官方页引用该 DOI」。
5. **期刊最小字号 / dpi 要求**：本轮未取任何作者须知页；本会话 `web_search` 工具报 `Authentication Fails … api key invalid`、
   **不可用** ⇒ 本手册**不写任何期刊 dpi/字号要求**，只写本入口实产出 `dpi=200`。
6. **中文字形缺失是否真渲染成方块**：受「**不得生成真实图片或执行绘图**」纪律限制**未渲染实测**，SKILL.md §3-6 为推断。
7. **`tests/test_b_mcp_exposure.py:54` 的 schema 哈希是否仍与实注册一致**：本轮**未重算、未跑 pytest**，只引用该行原文
   作为「不得改 description/schema」的证据。
8. **跨 matplotlib 版本的像素差异**：只按 3.11.0 发布说明推断，未跨版本实跑；未在真实数据上验证。
9. **`figsize` 高度公式的像素/内存估算**（如 500 行 → 约 151.5 in、200 dpi 下数万像素高）：由公式推演，**未实测**。
10. **旧版绘图模板与渲染程序宽长表不匹配**：属 C 线、未实跑，本手册不引用不判定。

## 6. 建设期只读自检

- **本轮写入（仅 2 个，均在授权目录内）**：`skills/official-tools/statistics_visualization_heatmap/SKILL.md`
  与同目录 `evidence.md`。
- **本轮未修改**：`src/`、`plan/`、`agent_b/`、`agent_c/`、`web_frontend/`、`tests/`、`src/tool_catalog.json`、
  任何既有技能与台账；解释器只读导入可能更新了 `__pycache__/*.pyc`（非源码改动）。
- **本轮未执行**：Git 提交/推送；真实模型 API；**任何绘图、任何真实图片生成**；pytest；网络抓取（引用调查阶段取证件，
  存于 `…/scripts/statistics_visualization_heatmap/sources/`，索引 `evidence_index.md`）。
- **行为取证沿用**：`probe_heatmap_validate.json`（15 组非法输入 → 异常类型与文案）、
  `probe_heatmap_effective.json`（内存记录器读回数组/cmap/clim/aspect/interpolation/标题/字号/旋转/dpi/尺寸，
  `png_exists_after_probe=false`）。
