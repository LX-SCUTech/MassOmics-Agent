# change.md

## 2026-10-19

### FBMN 不再因为缺 input_feature_table 在执行前中断

- 计划里特征表写在工具参数里，谱图写在 input_filename。交接时把特征表当成托管参数删掉，又把已经写明的 spectra.mgf 换成上一步目录，执行器只剩一路输入。
- 已经写明的输入路径不再被上一步产物覆盖。特征表路径改接到 input_filename 的下一项，执行器按这个顺序绑定。没有改 FBMN 的计算。执行是子进程，不用重启网站，重新确认计划即可。

## 2026-10-19

### 重新分析时不再因缺少 docker_daemon_accessible 中断

- 网页规划会导入 `docker_daemon_accessible`，并按 `preferred_raw_converter()["tool"]` 选 .raw 转换器。`src/platform_utils.py` 里还没有这个函数，而且首选转换器只返回字符串，所以一点「重新分析」就在导入阶段报错。
- 已补上 daemon 检测，首选转换器改为返回工具名和原因。Linux 上能找到 ThermoRawFileParser 时优先用它。没有改执行器里的计算步骤。当前 8010 进程是改文件之前启动的，需要重新启动后这次修改才会生效。

## 2026-10-14

### 报告收进已经画出的图，不再只保留方案点名的几张

- 都匀毛尖这次报告只有 PCA、KEGG 气泡图和 VIP，是因为出图清单按方案过滤，方案没点名的 PLS-DA、火山图、VIP 热图、KEGG 柱图和点图虽然已经生成，也没有写进报告。
- 方案里点了名但结果里没有数据的图仍放在「未完成图表」。B 已经写出、且和方案图不重复的 PNG，现在会跟在方案图后面进入报告。投稿主图（PLS-DA、火山图、热图等）仍由 C 按 CSV 补画。

## 2026-10-13

### ggplot 得分图：椭圆留在框内；有数值列时加大小图例

- 分组椭圆按旋转后的真实外接范围留白。以前用未旋转的宽高估范围，长轴竖直时椭圆会被切到图框外。用户把坐标缩得更紧时，也会再放宽到能包住椭圆。
- 示例图右侧的 CD52 是点的大小，不是分组。metadata 里有且只有一列数值测量，或指定了 `size_by` 时，ggplot 的 PCA / PLS-DA 会按该列改变点的大小，并在右侧画出同样的大小图例。没有这一列时不编造数值。都匀毛尖会话目前只有 Sample 和 Group，所以现有图不会出现 CD52。
- 单测：`web_frontend/backend/test_ggplot_score_layout.py`。并用都匀毛尖 PLS-DA 得分在临时文件里确认椭圆完整落在框内。

## 2026-10-12

### PCA / PLS-DA 换风格不再要求先删掉旧图

- 已保存的 `score_style` 会挡住下一次选择。这次请求里点了 SIMCA 或 ggplot 时，直接覆盖同一张 `*_intent.png` 和它的配置。只改标题、不点风格时，仍沿用上次风格。
- 工作区图片改为 `Cache-Control: no-store`。聊天、图库、报告里的图地址带上修改时间或当前时间，换风格后不用删文件也能看到新图。
- AI 改图里，只有点过风格预览才提交 `score_style`，避免一打开编辑器就把已有 ggplot 图改回 SIMCA。
- 同一条消息里既改图又拼图时，风格选择也会传给改图。
- 单测：`web_frontend/backend/test_score_style_switch.py`。并用都匀毛尖会话的 PCA 得分在临时目录里先画 SIMCA、再覆盖成 ggplot、再改回 SIMCA，没有删除中间文件，也没有改会话原目录。
- 2026-10-13 已同步到 `/data3/chenyihang/MOA_complete/web_frontend/`（含同目录尚未同步的 Agent A/B 计划校验）。未覆盖 `config.py`、`request_models.py`、`session_repository.py`，也未改账号库和会话数据。

## 2026-09-23

### PCA / PLS-DA 得分图改成文献样式；热图行名改用 ID

- PCA / PLS-DA 增加第二种 ggplot 分组填色椭圆风格（`backend/ggplot_score_plot.py`）。第一次出图仍是 SIMCA。改图、AI 改图、重新绘制前点预览图选择风格。选出的 `score_style` 在规范化配置之后再次写回，避免被丢掉；只说「重新绘制」时不再把这句话改成图标题。PCA/PLS-DA 的「编辑」打开风格选择和 PNG，不再打开 Vega 编辑器。
- 之前 AI 改图的 PNG 实际由 Vega-Lite（`vl_convert`）导出，matplotlib 只是兜底，所以前几次样式修改没有生效。现在 `write_semantic_outputs` 遇到 pca/plsda 先用 matplotlib 出 PNG+SVG，Vega 只写 `.vl.json`，并且 Vega 得分图也改成同一版式，用于网页交互预览。论文拼图（Fig 2 / Fig 5）的 PCA/PLS-DA 面板用同一套画法，图例和脚注收进框内。
- 同一句里点名 PCA 和 PLS-DA 时两张都会重绘。
- 文献向量检索默认最多等 20 秒，超时后本进程不再重试。启动前关掉 TensorFlow / oneDNN 的提示日志。
- 相对丰度热图和 VIP 热图的行名只用化合物 ID，不再把全名、分子式和 VIP 拼在轴上。行数默认最多 24，格子按列数加宽。

## 2026-09-22

### 投稿主图改走 matplotlib 600 dpi；方案漏写的火山图仍会补画

- 茶叶拼图、聚类树+色条、置换检验、显著性字母、网络拓扑原先只有 matplotlib 预览或 300 dpi。这些图型已在 `PLOT_SPECS` 里，终稿改为 `export_matplotlib_figure`（600 dpi PNG、PDF、`*.journal.svg`）。Vega 仍只写可编辑预览，不作为投稿文件。
- 图注与 VIP 柱的虚线使用同一阈值（默认 VIP>1.2），不再把计数写成 VIP>1。
- `figure_mode=plan` 时，B 已写出 CSV 的投稿主图（PCA、PLS-DA、火山、VIP、热图、网络、置换）即使方案没点名也会补进队列。
- `_b_contract` 只链已登记的逻辑文件名，不再把图注、SVG、测试输出整棵复制进去。
- 单测：`test_publication_gap.py`，并收紧 `test_nature_distill.py` / `test_journal_export_e2e.py` / `test_paper_reproduction.py`。

## 2026-09-20

### B 产物 ↔ 论文文件名硬契约；Skill 参数写入 tool_parameters

- 问题：recipe 要 `volatile_pca_scores.csv` / `tea_constituents.csv` / `plsda_permutation.csv`，默认会话只有 `mixOmics/结果/pca_scores.csv`；C 会标缺或把 LC-MS PCA 画成挥发物图。Skill 里的 VIP 1.2 / MZmine 只进了规划 prompt，没有进 B 的 MCP 参数。
- 做法（不改师兄 `executor.py`）：
  - `b_paper_contract.py`：逻辑名 → `mixOmics/结果/` 等路径；`volatile_*`、湿实验表禁止用 mixOmics 得分/VIP 表替代。
  - C `inventory_results` 写出 `b_file_map.json` 和 `_b_contract/<逻辑名>`；`match_figures` 按 source_files 走契约，缺挥发物表不再回落到 PCA。
  - Fig 2 复合图不再把 `pca_scores.csv` 当挥发物得分；茶叶拼图缺 `volatile_pca_scores.csv` 时 panel 标缺。
  - `skill_parameters.json` + `skill_param_inject.py`：在 B 规范化计划后写入 `steps[].tool_parameters`（VIP、UV→autoscale）；论文指定 MZmine 时改预处理工具，catalog 没有则记录 `software_substitution` 并继续 XCMS。`n_permutations` 只给 SIMCA，避免 mixOmics 因未知参数失败。
- 单测：`test_b_paper_contract.py`。
- 当前状态（2026-12-20）：上述旧 `skill_param_inject.py` 和旧计划规范化逻辑已迁出，论文文件契约仍保留。

## 2026-09-19

### 投稿导出接到真实会话并补端到端验收

- 根因：会话 `60aca071` 的 `analysis_plan.json` **没有点名 volcano / heatmap**，所以旧 `agent_c_output` 只有 PCA/VIP；B 侧其实已有 `volcano_results.csv` 和 `heatmap_top_vip_matrix.csv`。
- 用四类图方案跑 C：四张都 rendered，各有 600 dpi PNG、PDF、`*.journal.svg`、字号 sidecar（font_ok）。产出在 `outputspace/…_60aca071/agent_c_output_journal_e2e/`（不覆盖原 `agent_c_output`）。
- 报告不再用 B 侧默认 PNG 换掉已有投稿终稿；manifest / captions 带上 `journal_export`。
- 单测：`test_journal_export_e2e.py`（合成数据 + 本机真实会话）。

### 嵌套仓合入 origin/complete（保留本地网页与 Agent C）

- `MassOmics-Agent/MassOmics-Agent` 已在 `cyh` 上 merge `origin/complete`（`20890f7`），提交 `184010c`。未 push。
- **保留 cyh**：`web_frontend/`、`agent_c/`（含网页 C）。complete 独有的那几份前端/C 文件已去掉。
- **采用 complete**：`plan/`、`src/`、`agent_b/`、`agent_a.py`、`main.py`、`config.py` 等其余路径。
- `.gitattributes`：complete 的 `*.json` LFS 规则对 `web_frontend/**/*.json` 与 `agent_c/**/*.json` 关闭，避免本地 JSON 变成指针。
- 合并前工作区里未提交的 complete 残留已丢掉（内容来自即将合入的分支）。忽略目录 `softwares_database/` 已挪到 `MassOmics-Agent/softwares_database.pre-merge-local`，嵌套仓内改为 complete 跟踪版本。
- 根目录 `web_frontend/` 测试副本仍未拷入嵌套仓。

### 回归根目录 web_frontend，按 complete ABC 整理区块（尚未拷入 MassOmics-Agent）

- 确认：`MassOmics-Agent/MassOmics-Agent` 的 Git HEAD 仍是 `cyh`（`7b4c529`），工作区有未提交的 complete 文件，**不是**已提交的 complete 合并。干净的师兄 complete 在 `MassOmics-Agent-B`（`20890f7 MOA_completeV0.1`）。
- 编排器默认把 A 与 B 指到同一棵 complete 树（优先 `MassOmics-Agent-B`），网页 C 仍用本目录 `backend/agent_c/`。
- 新增 `LAYOUT.md` / `backend/README.md` 按编排 / A / B / C / 本地回退分区；**未搬文件**，避免打断 import。
- `.cursorrules`、本目录 README：根 `web_frontend/` 作为测试工作目录，测通后再拷到嵌套仓。
- 单测：`test_complete_unifies_a_and_b`。
- 探测到 complete 的 `tool_catalog.json` 仍是 LFS 指针（worktree skip-smudge）时，`GET /api/agent-backends` 会警告；`load_tool_catalog` 给出可执行的 pull 提示。未替用户拉 LFS。

## 2026-09-16

### 卡在「分析执行中」且没有终止按钮

- 原因：输入框「终止」只在 SSE 流式时显示；刷新或流断开后 `isStreaming=false`，按钮隐藏，但数据库仍为 EXECUTING。输入「终止」被路由成闲聊，返回等待提示，无法解锁。
- 规划/执行/出图阶段始终显示阶段条「终止当前任务」和输入框「终止」；`POST /api/sessions/{id}/cancel` 会杀任务并把状态解到「待确认计划」（已有锁定计划）或 FAILED。
- 执行中发送「终止」走 cancel；发送「重新制定计划 / 不要 DeepMASS」走 interrupt_plan（先中断再规划）。
- 中断 SSE 时不再把会话留在 EXECUTING。静态资源缓存改为 `?v=20260916-stop`。

根目录 `web_frontend/` Agent C（nature-skills 蒸馏续作；不改 A/B 契约）

### 第一步（只动 C 的文字）

- 图注契约 + 统计清单写入确定性图注，并注入报告 LLM system/user prompt。
- VIP / 火山图注写出阈值与 CSV 文件来源（`vip_scores.csv`、`volcano_results.csv`）。
- 缺 KEGG 时报告「结果」节写 **标缺**；LLM 输出若出现「显著富集」会被替换。确定性正文不写该四字。

### 第二步（画法，仍确定性）

- PCA / 火山 / VIP / 热图 matplotlib 终稿增加投稿导出：600 dpi PNG、PDF 矢量、`*.journal.svg`、字号检查 sidecar。
- 对齐/碰撞审计明确跳过（Vega 预览不做 PDF 几何门）。
- PLS-DA / 网络等仍 300 dpi 预览导出。
