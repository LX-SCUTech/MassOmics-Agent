# main.py 科研作图默认接入

用户授权：补齐新版样式默认配置、主入口图册/组合页生成和集成验证；无需再次手动运行 publication_bundle。

状态：2026-09-23 实施与验收完成。

## 现状与修复边界

`main.py → agent_a.main → _finish_reporting → run_agent_c → render_jobs` 已是正式路径，但新样式仅靠A提示和显式配置启用。现有 publication_bundle 是独立二次出图入口，不能简单从main再调用，否则重复C、硬编码SIMCA/茶数据、依赖上次parsed_plan。

1. C解析后以确定性默认值补齐所请求图型：PCA/PLS新版样式及描述轮廓；热图all_selected/ID/分页；网络与类别publication_style及统一category。只补缺省，显式False、joint、annotated_only、用户palette/尺寸/参数优先。原plan不变，resolved parsed_plan保留实际默认值。
2. 对 `figure_mode=available` 的自动图任务也补同一默认值，避免这条路径遗漏；已有规范化/主题入口复用。旧非目标图型（RF、火山等）不改统计契约。
3. 正式C在报告后直接打包已渲染图，调用 `runtime_publication.export_publication(figures, output_dir, metadata_csv)`；输出当前 `agent_c_output/publication/`，不新开B/C、不再读固定旧run、不重新拟合、不把历史公开库命中用于新运行。
4. 当前图件的PNG/PDF/SVG和完整分页/ID数据表纳入HTML/图册/ZIP；缺格式和未完成项写publication manifest；已声明需要导出但实际失败使C/CLI状态partial/report_failed，不隐去异常。
5. 仅当本次图有唯一且相互匹配的PCA、PLS、HCA、完整VIP热图及真实置换/指标时，复用现有组合绘图函数；零行、部分数据或多比较歧义时明确skip复合图，独立图册仍可交付。不得伪造模板数据、误标joint为VIPonly或跨比较混拼。
6. `agent_a._finish_reporting` 打印浏览页/图册/下载路径及组合图状态；C结果保持原报告/figures字段并新增publication。独立publication_bundle入口保留，显式关闭runner重复导出后沿用原流程。

## 验证

- 默认值、显式覆盖、幂等、非目标图型不变；CLI输出路径和失败传递。
- 无固定旧目录、无重复C/分析；副本路径唯一和HTML转义；完整分页/映射表不遗漏；组合数据匹配与缺项状态。
- 用主入口真实 `_finish_reporting` 调用同一C：新timestamp run只读复制已有B统计/网络/注释/校正产物和无新版参数的plan，真正运行数据视图/渲染/组合/打包。仅隔离远程文字解读和文献检索，明确验证B→C报告边界，不冒称重新运行RAW→A→B全链。
- 再运行入口main流程测试，以明确的A/B替身提供固定已有结果，实际C运行；证明调度不是只靠静态代码匹配。
- 测试固定profile委派DeepSeek，主Agent核对退出码/实际产物/输入哈希，程序失败与代理执行质量分开。原结果保持只读；失败批次定位后移trash。

## 分工

主Agent负责publication_defaults、runner/figure_pipeline/agent_a接线及集成测试。外部DeepSeek逻辑任务18b4c59a-4475-4301-9f45-5db15e4b2052负责runtime_publication与对应测试两个文件；首次worker a9c4a7d4-85ef-4d99-9c31-6f23a73a0924。实际验收完成后续记。

## 实际交付与验收

- 正式调用链已接入：`main.py → agent_a.main → _finish_reporting → run_agent_c → publication_plan/render_jobs → export_publication`。无需用户手动补出版样式参数或再次执行图册命令。
- 每个目标图型缺省启用新样式。显式False、joint/annotated_only、palette、尺寸及嵌套配置优先；连续数值着色保留其原有渲染器，不被类别图强行替换。
- 导出只枚举本次图件及其声明页，配置/渲染审计、focus CSV和科学视图ID表一并归档。ZIP不遍历旧输出残留；每次组合输出独立子目录，前次残图不能伪装本次生成成功。
- 组合页要求唯一、匹配的PCA/PLS/HCA/VIP-only热图来源；生物样本范围一致、HCA来源明确、热图log2p1/zscore。默认展示前两分量；显式关闭publication_style或选择其他分量时不强行替换为固定组合版。阈值取真实声明，未知时不画参考线；HCA标注来自实际方法/距离/分量数。没有固定1.2阈值或四分量前置条件。
- 原有独立 `publication_bundle` 可继续使用，但关闭内部run_agent_c重复打包。新增自动导出不依赖旧parsed_plan、旧输出目录或论文自建库；本次未改外部服务凭证和分析工具参数。

验证证据：

1. RED 3项暴露缺省配置/CLI路径未接入；实施后默认值4项通过。
2. 集成回归run `7cb0a8a8-72e0-4060-8669-9837f7e1c541`：85项通过，包含 **main.main真实调度（A/B为固定替身、真实C绘图/导出）**、旧C接口、显式覆盖、缺数据/错来源拒绝、完整分页、HTML转义、旧输出不混入ZIP及失败状态传播。
3. 最后仅涉及配置/焦点CSV归档的小改动由24项导出专项回归通过，run `f1f8c1ad-5466-46c2-b6c9-51a5cd5e0ea0`；同run重验真实图册，12份PDF全PASS、ZIP CRC无损坏、95个唯一ID的35/35/25分页完整。
4. 真实B→主入口报告边界run `9066ae54-722f-4721-9cb9-6a9021fbd302` 退出0。业务目录 `outputspace/20260923_173424_013687`：计划未包含新版样式参数，`_finish_reporting` 真正生成7张独立图、2张组合/精选图、3页完整热图，自动打印HTML/PDF/ZIP路径。源文件SHA256未变。
5. 最终图册入口 `outputspace/20260923_173424_013687/agent_c_output/publication/index.html`；导出manifest状态ok、组合状态rendered，9个图项/12个PDF页、28个配置/数据/审计文件、67个ZIP条目。
6. 真实验证隔离远程文字解读/文献查询，RAW→A→B没有重跑，**不宣称新一轮原始数据全链已验收**。已证明的是主入口调度的C接线，以及真实B结果到C绘图/组合/打包的实际行为。此前远程A规划的环境限制仍有效。
7. 新模块/新测试/修改的组合模块Ruff完整检查通过；改动的legacy入口/runner/figure_pipeline/semantic renderer F821/F822/F823检查通过。未装缺失mypy或宣称通过。
8. 首轮集成82通过1失败仅为来源错误文案预期不一致，已统一后通过；失败测试产物移入 `/data2/luxiang/trash/20260923_174351_057433/`，RED产物移入 `20260923_171956_194042/`；日志保留。程序失败不计测试执行者质量拒收。

新增自动图册随本次实际计划与可用输入变化，不承诺每次都得到论文固定图数、95候选或14个注释；公开库新结果必须由本次B产物提供。未commit/push，未改密钥/CI，未覆盖原分析和既有交付。
