# `statistics_visualization_volcano` — 查证附录（evidence）

> **2026-12-24 实现变更**　以下相对路径均从 `src/tools/statistics/` 起算。`visualization/plots.py::render_volcano` 使用同文件 `_plot_volcano`。`renderer` 为 `src.tools.statistics.visualization.plots._plot_volcano`。
> 下文保留迁移前的查证记录。历史路径、行号、参数行为及探针结果仅说明当时版本，当前契约见同目录 `SKILL.md`。

- 用途：`SKILL.md` 的完整来源题录、代码/文档定位、逐条未核实原因。**B 不读本文件**
  （`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`），B 必须知道的要点都已在 `SKILL.md` 正文。
- 建设日期：2026-12-18（北京时间）。
- 口径：`outputspace/20261218_111029_634698/建设口径卡.md`；调查报告：`reports/19_statistics_visualization_volcano.md`（723 行，已复核）；
  复核结论：`复核记录.md`「19 · statistics_visualization_volcano」一节（结论：通过）。
- 取证件目录：`outputspace/20261218_111029_634698/scripts/statistics_visualization_volcano/`
  （matplotlib 官方页 HTML 14 件、方法学题录/全文 12 件、检索过程 6 件、`probe_render_volcano.py`/`.json`）。
- 本轮新增独立探针（**不出图**，仅替换 `pyplot` 记录调用参数、`savefig` 只写 12 字节 stub）：
  `scripts/verify_volcano_probe.py`（运行环境 Python 3.11.18 / **matplotlib 3.11.2** / pandas 3.1.2 / numpy 2.4.6）。
- 本轮只写 `skills/official-tools/statistics_visualization_volcano/{SKILL.md,evidence.md}`；未改任何正式代码、配置、
  工具目录定义、现有测试、台账；未改工具描述/schema；未提交 Git；**未调用真实模型 API、未生成任何真实图片、未执行绘图**。

## 0. 本轮重新核实的代码事实（独立核对，未直接引用报告）

| 断言 | 本轮核对方式 | 结果 |
|---|---|---|
| 调用链 `registrations/statistics.py:523-543` → `plots.py::render_volcano(:45-131)` → `_plot_volcano` | 实读三处源码 | 一致 |
| 图像绘制和渲染器身份 | 第八批迁入 `visualization/plots.py::_plot_volcano`，返回路径见页首 | 迁移前探针返回的是当时的别名 |
| 列名契约逐字小写 4 列 | 实读 `plots.py:82-84`；探针：`log2FC` 表 → `ValueError: volcano input lacks required columns: ['log2fc']` | 一致 |
| `log2fc` 只在上游 `fc_definition=="log2_mean_ratio"` 时产出 | 实读 `src/tools/statistics/differential/feature_selection.py:368-371`（含源码注释 "Publish the proven log2 ratio under the visualization contract's name"） | 一致 |
| **Y 轴只用 `pvalue`、完全忽略 `padj`** | 探针：`pvalue=[0.001,0.4]`、`padj=[0.9,0.01]` → `scatter y=[3.0, 0.39794…]` = `-log10(pvalue)` | 一致 |
| `significant` 只认 `true`/`1`/`yes`，其余静默当不显著 | 实读 `plots.py:100-102`；探针 10 值：`true`/`1`/`yes`/` True ` → `#d62728`；`Y`/`T`/`1.0`/`NA`/`""`/`False` → `#7f7f7f`，无报错 | 一致 |
| 阈值只画参考线、不改变着色 | 实读 `plots.py:112-114` + `原综合统计模块行 1785-1787`；探针：`significant` 全 `False` 而 `±0.58`/`-log10(0.05)` → 颜色全灰，`axhline y=1.3010299956639813` 仍画出 | 一致 |
| 二色 `#d62728`/`#7f7f7f`，不区分上调/下调 | 实读 `原综合统计模块行 1784`（`c=np.where(sig, "#d62728", "#7f7f7f")`）；探针：`log2fc=[3.0,-3.0]` 同为 `#7f7f7f` | 一致 |
| `figsize=(6,5)` / `dpi=300` / `s=15` / `alpha=0.6` / 不传 `bbox_inches` | 实读同上；探针 `subplots kwargs={"figsize":[6,5]}`、`scatter kwargs={"c":…,"s":15,"alpha":0.6}`、`savefig kwargs={"dpi":300}`（**kwargs 只有 `dpi`**） | 一致 |
| 官方默认对照：`savefig.dpi='figure'`、`savefig.bbox=None`、`figure.figsize=[6.4,4.8]`、`figure.dpi=100.0`、`lines.markersize=6.0`、`lines.linewidth=1.5`、`scatter.marker='o'`、`axes.unicode_minus=True` | 本机 `rcParams` 实测 + mpl 官方页（§1） | 一致 |
| `_plot_path` 三查（已存在目录 / 纯 `.png` 文件名 / 拒绝覆盖含符号链接） | 实读 `statistics.py:60-68`；探针 10 例：接受 `volcano.png`、`Volcano.PNG`、`.volcano.png`；`ValueError` 于 `sub/`、`/tmp/`、`../`、`volcano.jpg`、无扩展名；`FileNotFoundError` 于不存在目录；`FileExistsError` 于已存在文件 | 一致 |
| `resolve_run_dir` 只查 `is_dir()` → **任意已存在目录都通过** | 实读 `_result.py:144-151`；探针用 `tempfile.mkdtemp()`（非 `run_directories` 分配）被接受 | 一致（README「已分配运行目录」是文案不是强校验） |
| `expected_feature_ids` 集合相等（子集/超集/重复/空都报错，顺序无关） | 实读 `plots.py:89-92` + `_identity_list(:34-42)`；探针 6 例：`["001"]`/`["001","002","999"]`/重复/`[]` 报错，`["002","001"]` 通过，整数 `[1,2]` 报错（前导零） | 一致 |
| `pvalue=0` 报错 vs `pvalue=NaN` 静默 | 实读 `plots.py:93-95`；探针：`pvalue=[0.0]` → `ValueError: pvalue contains non-positive values; -log10 is undefined`；`pvalue=[NaN,0.01]` → 出图、`y=[NaN,2.0]`、无报错 | 一致 |
| 0 行表仍出图 | 探针空表 → `n_features=0`、`n_significant=0`、`feature_ids=[]`、`scatter x=[] y=[]`，无报错 | 一致（本轮实测，报告标为模型推断） |
| `method_identity` 不进图标题（`title or f"Volcano: {contrast}"`） | 实读 `plots.py:113-114`；探针未传 `title` → `set_title("Volcano: B vs A")`，`title="Custom"` → `set_title("Custom")`；`title=""` → 兜底 | 一致；与 `visualization/README.md:20-21` 不符 |
| `_OUTPUT_PARAMETERS` 无本入口 | 实读 `src/module_handoff.py:20-28`（7 个入口，无 volcano/heatmap） | 一致 |
| 能力探测 `unknown` | 本轮实测 `inspect_tool("statistics_visualization_volcano", detailed=True)` → `backend='unknown', status='unknown', reasons=('No runtime capability probe registered',)` | 一致 |
| 本入口无 CJK 字体治理 | 实读 `plots.py` 源码（无 `rcParams`）+ 本机 `rcParams["font.sans-serif"]` 首项 `DejaVu Sans`；`grep configure_matplotlib_cjk agent_c/plotting/plot_fonts.py` → 命中 `:114` | 一致 |
| 历史探针的绘图后端 | 当时 `matplotlib.get_backend()` 返回 `agg` | 当前由运行环境选择 |
| `z=不在返回体的键`：返回 dict 无 `title` | 实读 `plots.py:119-131`；探针 `result` 13 键确认无 `title` | 一致 |

## 1. [官方] matplotlib 3.11.2（与本机安装版本逐字一致；访问日期 2026-12-18）

| # | 页 | URL | 本入口用到的段落 |
|---|---|---|---|
| M1 | `Axes.scatter` | <https://matplotlib.org/stable/api/_as_gen/matplotlib.axes.Axes.scatter.html> | `s` = `points**2`、默认 `rcParams['lines.markersize']**2`；`c` 可为「A sequence of colors of length n」；`alpha` 0..1；`plotnonfinite` 默认 `False`；返回 `PathCollection` |
| M2 | `Axes.axvline` | <https://matplotlib.org/stable/api/_as_gen/matplotlib.axes.Axes.axvline.html> | `x` 在**数据坐标**；`ymin/ymax` 是**轴坐标**默认 0/1（满幅）；`**kwargs` 为 Line2D 属性 |
| M3 | `Axes.axhline` | <https://matplotlib.org/stable/api/_as_gen/matplotlib.axes.Axes.axhline.html> | 对称：`y` 在数据坐标、`xmin/xmax` 轴坐标 |
| M4 | `pyplot.savefig` | <https://matplotlib.org/stable/api/_as_gen/matplotlib.pyplot.savefig.html> | `dpi` 默认 `'figure'`（跟随 `figure.dpi`）；`fname` 逐字使用、不自动补扩展名；`format`/`metadata` |
| M5 | `Figure.savefig` | <https://matplotlib.org/stable/api/_as_gen/matplotlib.figure.Figure.savefig.html> | `bbox_inches` 默认 `None`（`'tight'` 才裁剪）；`pad_inches` 默认 0.1 |
| M6 | `pyplot.subplots` | <https://matplotlib.org/stable/api/_as_gen/matplotlib.pyplot.subplots.html> | 签名；⚠ 该页正文 grep `figsize` 命中 0 → `figsize` 语义见 M7 |
| M7 | `Figure` | <https://matplotlib.org/stable/api/_as_gen/matplotlib.figure.Figure.html> | `figsize` 默认 `[6.4, 4.8]`（英寸）；`dpi` 默认 `100.0` |
| M8 | `pyplot.close` | <https://matplotlib.org/stable/api/_as_gen/matplotlib.pyplot.close.html> | 不 `show()` 而只 `savefig()` 时**必须**显式 `close`；否则累积触发 `figure.max_open_warning`(20) |
| M9 | rcParams 模板 | <https://matplotlib.org/stable/users/explain/customizing.html> | `#savefig.dpi: figure`、`#savefig.bbox: standard`、`#savefig.pad_inches: 0.1` |
| M10 | `matplotlib_configuration_api` | <https://matplotlib.org/stable/api/matplotlib_configuration_api.html> | `use()` 非交互后端清单含 `agg`（大小写不敏感） |
| M11 | `plot_types/index` | <https://matplotlib.org/stable/plot_types/index.html> | 本轮 grep `volcano` 命中 **0** → 官方文档**无 volcano 条目**；本渲染器是 MOA 自有组合 |
| M12 | mathtext 说明 | <https://matplotlib.org/stable/users/explain/text/mathtext.html> | 无 `$…$` 定界符时按普通字符串渲染 → `-log10(pvalue)` 的 `-` 是连字符、`pvalue` 不下标 |

**官方资料的边界（必须记录）**：matplotlib 官方文档未对火山图、显著性阈值、`-log10(p)` 轴或显著/不显著着色
给出任何参数建议。`#d62728`/`#7f7f7f` 只是本机 `tab10` 色板的 `tab:red`/`tab:gray` 取值，**不是官方规范**。

## 2. [论文] 方法学来源（三条均已本轮核过题录；**都不是「火山图原始出处」**）

| # | 题名 | 作者/年份 | DOI / 出处 | 核实情况与定位 |
|---|---|---|---|---|
| P1 | *Volcano Plots in Analyzing Differential Expressions with mRNA Microarrays* | Li, Wentian（2012） | **10.1142/S0219720012310038**；*J Bioinform Comput Biol* 10(6):1231003 | Crossref 题录逐字核对成功；**全文取自 arXiv:1103.3434 预印本**（`arxiv_li2012.pdf`/`.txt`）。定位：Y 轴 t 统计量与 `−log10(p)` **等价替代**；「双过滤」= `\|logFC\| > 阈值` 且 `p < 阈值`（= 本入口两条竖线 + 一条横线的几何）；并讨论双过滤两个单过滤区的统计陷阱。**⚠ 付费期刊版正文未取回**，引文以预印本为准。 |
| P2 | *Selection of differentially expressed genes in microarray data analysis* | Chen J J, Wang S-J, Tsai C-A, Lin C-J（2007） | **10.1038/sj.tpj.6500412**；*Pharmacogenomics J* 7(3):212-220；PMID 16940966 | Crossref + PubMed + 出版商页 `citation_*` 三处核对成功；**全文在订阅墙内**（`This is a preview of subscription content`）。可核的原句：`The P-value and the fold-change can be pictorially shown simultaneously in a volcano plot.` **不得**据此称「火山图由 Chen 等提出」。 |
| P3 | *Robust volcano plot: identification of differential metabolites in the presence of outliers* | Kumar N, Hoque M A, Sugimoto M（2018） | **10.1186/s12859-018-2117-2**；*BMC Bioinformatics* 19:128；PMID 29642836（CC-BY 4.0） | Crossref + PubMed + BMC 全文页核对成功，正文已取。定位：`plots log2(fold-change) on the X-axis against −log10(p-value) … on the Y-axis`；`p-value < 0.05 and \|log2(fold-change)\| > 1` 是**该论文自身实验设置**，不是规范；并指出经典火山图受离群值影响；其参考文献回引 P1。 |

### 「火山图原始出处」——公开检索未定位到（**不得编造**）

- Crossref 4 次检索（`crossref_volcano*.json`：`volcano plot transcriptomics`、含 "origin of the volcano plot" 的
  bibliographic 检索、2008–2016 `query.title` 限定）→ **全部**命中期刊图组件（`…/fig-N`）或**化学催化剂火山图**（同名异学科概念），
  **无**生物信息学方法学原始出处条目。
- PubMed `"volcano plot"[Title]`（`pubmed_volcano_origin.json`, `count=13`）→ 逐条 `esummary`：**13 条中 12 条是化学/电化学
  volcano plot**，1 条与撤稿通知相关，**只有 PMID 29642836（= P3）**是生物信息学方法学。
- PubMed 限定词检索（`… AND (first OR origin OR introduc*) AND … AND 2000:2012[dp]`, `count=2`）→ 一条仅**使用**
  「Volcano plot analysis」，一条为 P2。
- → 准确表述：**公开一手来源检索未定位到可核实为「首次提出」的单一原始论文；火山图是通用惯例，无单一官方规范**，
  P1/P2/P3 一致描述其为**既有惯例**、坐标约定一致（X=log2FC、Y=−log10(p)）。

## 3. [本地] MOA 实现契约定位

- 注册与包装：`src/mcp_server/registrations/statistics.py:517-523`（`@mcp.tool(name="statistics_visualization_volcano", description=…)`）、
  `:523-543`（包装函数）、`:584`（清单）；`:60-68`（`_plot_path`）；`tool_payload` → `_result.py:103-114`。
- 实现：`src/tools/statistics/visualization/plots.py::render_volcano`（`:45-131`）：参数前置校验 `:67-78`、`isfile` `:79-80`、
  `read_table` `:81`、必需列 `:82-84`、`feature_id` 转 str 与查重 `:86-88`、`expected_feature_ids` `:89-92`、
  `pvalue` 数值化与正性 `:93-95`、`plot_frame` `:99-104`、`makedirs` `:106-107`、`figure_axes` 注入 `:108-116`、
  产物非空检查 `:117-118`、返回 dict `:119-131`。
- 绘图由 `src/tools/statistics/visualization/plots.py::_plot_volcano` 负责，包括散点、参考线、坐标轴和 PNG 输出。
- 上游生产者：`src/tools/statistics/differential/feature_selection.py:368-371`（`log2fc` 条件性产出）、`:372`（`significant` 为 numpy bool）；
  `differential/_stats.py::_significance`（`use_fdr=True` 时 `p = padj`）。
- 路径与目录：`src/mcp_server/registrations/_result.py:144-151`（`resolve_run_dir`）；`src/module_handoff.py:20-28`（`_OUTPUT_PARAMETERS` 无本入口）。
- 文档表述冲突：`src/tools/statistics/visualization/README.md:20-21`（声称 `method_identity` 写入图标题 → **对火山图不成立**）、
  `:24-25`（声称「不新建运行目录」→ 直调 `render_volcano` 会 `makedirs`）。
- C 侧对照（**未越界审计**）：`agent_c/plotting/plot_fonts.py:114` `configure_matplotlib_cjk()` 存在；
  C 侧 `volcano_renderer` 支持三色/标签/主题/CJK 且读 `method_audit.json` 决定用 `pvalue` 还是 `padj` ——
  **与本入口（B 侧）是两套独立实现，语义不同，不得混用**。
- 既有技能：`grep -rn "volcano" skills/` → 0 命中；本入口**无既有技能绑定**（需新建本文档）。

## 4. [未核实] 逐条与原因

| # | 未核实 | 原因 |
|---|---|---|
| U1 | 火山图「原始方法学论文」 | 公开检索（Crossref 4 次 + PubMed 2 次，见 §2）**未定位到**宣称首次提出的生物信息学方法学文献；PubMed 同名命中 12/13 为化学 volcano plot。**不是「不存在早期文献」，是「未定位到可核实的一手来源」** |
| U2 | P1 付费期刊版正文 | World Scientific 付费墙；已用 **arXiv:1103.3434** 预印本替代，**预印本与付费版逐字差异未比对** |
| U3 | P2 正文/图 | Nature 订阅预览页；只取到摘要 + `citation_*` 元数据 |
| U4 | P1 引用的三篇先例（Cui & Churchill 2003；Jin 等 2001；Alvord 等 2007） | 只从 P1 的参考文献表读到题名，**未各自回查 Crossref/PubMed** → 不进本手册引文 |
| U5 | 是否有权威组织（MSI、Metabolomics Society 等）发布火山图/阈值规范 | **本轮未检索**（范围与所限）→ 不得写成「没有这类规范」 |
| U6 | matplotlib 跨版本（3.8/3.9/3.10）API 变化 | 只取 stable=**3.11.2**（与本机同版本），未做版本化文档 diff |
| U7 | pandas ≠ 3.1.2 时 `to_numeric(errors="coerce")`/`astype(str)` | 只在本机 pandas 3.1.2 验过；`significant` 分词与 `1.0`→`"1.0"` 结论**依赖 pandas 版本** |
| U8 | 像素级版面（PNG 约 1800×1500 px、`tight_layout` 后边界、负号渲染） | **纪律要求不得生成真实图片/不得执行绘图** → 属算术推论/模型推断，未经像素比对 |
| U9 | matplotlib 官方博客/Discourse/GitHub 是否谈火山图 | 只核了官方文档站 → 「官方文档无 volcano 条目」**仅限官方文档站** |
| U10 | 本轮 `web_search` 工具 | 上游调查报告记载该工具 `Authentication Fails … api key invalid`，全部来源以只读 `curl` 直取结构化 API（Crossref/PubMed/arXiv），**不是通用搜索引擎** |

## 5. 与上游调查/复核的口径对照（本轮未发现矛盾）

- 规格要求的各条「必须写清的事实」经 §0 逐条独立复核，**全部成立**；`复核记录.md`「19」的 8 条发现
  （列名契约、Y 轴用 `pvalue`、`significant` 三值、只画线不改色、`resolve_run_dir` 弱校验、无 CJK 治理、
  能力探测 `unknown`、原始出处无解）与 ``SKILL.md`` §3/§4 逐条对应。
- 一处**表述性更正**（在 `SKILL.md` 中按本轮实测口径写，未改任何代码/文档）：
  `visualization/README.md:20-21` 称 `method_identity` 写入「返回结果与图标题」，**对火山图不成立**
  （`plots.py:113-114` 的兜底只含 `contrast`；只有热图 `plots.py:193` 含 `method_identity`）。
  这是调查 §7.3 D4 与本轮共同确认的**文档/实现不一致**，已登记，未修改 README。
- 一处**报告标为「模型推断」而本轮实测落实**：0 行表（只有表头）仍出图 —— 本轮探针实测
  `n_features=0`、`n_significant=0`、`feature_ids=[]`、`scatter x=[] y=[]`、无报错，已在 §0 记为实测。
