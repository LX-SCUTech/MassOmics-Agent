# 2026-09-17 mixOmics/QC 修复设计与执行计划

状态：修复完成；2026-09-18 最终版本已通过两次真实 main.py 全流程验收。验收版本：v2。目标读者：后续主 Agent、实现子 Agent、验收者。

## 最终验收结果

两次均以 `python main.py` 启动、依次输入用户指定的五项内容、各自重新规划和处理全部31个raw；启动源码指纹260个文件完全一致，结束后仍一致。未复用旧计算结果、未关闭QC、未改写失败运行。两次执行日志均无实际异常/错误/警告，C的warnings仅为“已识别MassOmics PlanDocument，已映射为C canonical字段”的格式转换提示。

| 正式运行 | 进程退出码 | B阶段 | 图表 | PDF | C状态 |
|---|---:|---|---:|---:|---|
| `run_20260918_105045` | 0 | 8成功、0失败、0跳过 | 4 | 11页 | ok，0未完成 |
| `run_20260918_105121` | 0 | 8成功、0失败、0跳过 | 3 | 9页 | ok，0未完成 |

产物在 `/data2/luxiang/MOA_resources/MOA_complete_runtime/outputspace/<run_id>/agent_c_output/`，含 `final_report.md`、`final_report.pdf`、`agent_c_manifest.json` 及 figures。验收记录：`temporary_script/fix_mixomics_20260917/final_acceptance.json`；真实日志分别位于 `main_attempt_20260918_104640_858396/main.log` 与 `main_attempt_20260918_104706_767473/main.log`。PNG均解码检查、PDF逐页可读取文本，抽查PDF首页及实际差异图。原故障运行102个文件及关键哈希保持不变。

验证范围：444项聚焦整合回归通过；报告/双绘图入口最后补丁33项通过；Cosine同源名称修复135项通过（集合有重叠，不求和）。实际R6.3.2原始指定数据复核与新旧字段fixture通过，实际C零命中出图/Markdown/PDF通过。Ruff/mypy存在已记录的基线问题，不声明全仓静态检查无错误。

两轮为独立LLM规划，参数和科学结果不保证相同：第一轮PLS-DA为2成分、CAMERA ppm=15，保留1373特征、联合筛选0；第二轮PLS-DA为1成分、CAMERA默认ppm=10，保留1368特征、联合筛选453。没有通过降低VIP/FDR阈值制造成功。两次完整运行证明流程可执行，不证明独立规划的统计结果可重复；固定已保存方案才可比较数值复现。

最终两个方案均未选择mummichog，故两次8阶段验收不声称覆盖该工具真实端到端富集。其原始文件名/空CSV缺陷已有独立复现、修复及回归证据。活性/TPC/TFAA/感官实测数据未提供，最终报告均明确这些相关分析目标尚未完成，不伪造结果。

## 本轮授权与验收升级（覆盖下文原方案的局部恢复限制）

用户要求实施修复，并按指定输入实际运行 `python main.py`，规划→执行→生图→报告完整成功至少两次，直到无实际报错。最终验收必须使用同一最终修复版本的两次独立完整运行；局部验证不计入这两次。保留每次尝试，出现实际错误继续在已授权目标内定位修复，不能屏蔽异常、跳过必需阶段或伪造结果来获得成功。

输入依次为 raw 目录、metadata 目录、用户提供的 31 个 Thermo raw 的完整描述、用户给定都匀毛尖分析目标及 `/data2/luxiang/MOA_test/参考资料/main.md`。metadata 解析提示属于程序输出，不作为额外输入行。真实输入另保存于本任务临时目录。缺少活性/感官实测值必须在方案与报告明确限定，不能编造。

新增 AC16：两次从 main.py 启动、完整规划和全部执行步骤成功、进程退出码为 0、C 状态 ok、无渲染失败/未完成图、Markdown/PDF 和图清单均存在且可读取；核查全部日志和摘要中的真实异常。每次独立生成计划及 run_dir；两次间若修复业务代码，重新开始两次验收计数。原运行只读，新的全过程运行可执行所有原始数据步骤。

实施依据仍为下列 D1–D5/AC01–15；发现阻断完整入口的相邻问题时按证据扩展修复范围并记录。红线操作不在一般授权内。执行器清理重试需改为保留失败尝试后再创建新输出，避免自动删除历史产物。

本轮用户授权为制定详细修复方案及安排子 Agent 任务，不包含执行修复、重跑分析或升级环境。本文件合并局部设计、工作计划和委派合同；复用既有全量统计/筛选子集契约，不另建 PRD 或通用工作流框架。

## 1. 目标、依据和范围

目标：让有效统计结果正确通过 QC；真实输出缺陷仍能阻止成功；筛选结果严格遵守参数；全量统计背景可传递给 mummichog；失败原因在 CLI 和 JSON 中可见。

本次唯一诊断运行：

`/data2/luxiang/MOA_resources/MOA_complete_runtime/outputspace/run_20260917_163704`

代码根：`/data2/luxiang/MOA_complete`。本文件以下代码路径均相对此目录。

### 已确认事实

| 编号 | 事实及证据 | 影响 |
|---|---|---|
| F1 | `adapted_plan.json` 点名 `diff_metabolites.csv`；实际 mixOmics 生成 `differential_feature_table.csv`，1,368 行；`src/quality_engine.py` 不识别该别名 | R4 误判为未产出 |
| F2 | 同一批 21 个文件重建 QC 输入，原文本失败；仅在内存替换为实际文件名后通过 | 已证明本次直接失败点；不代表所有统计产物都正确 |
| F3 | 执行器仅在 QC 通过后 publish；manifest 不含 `__step_6_tool_1` | mummichog 因依赖未登记被跳过，尚无其真实执行结论 |
| F4 | 运行 `sessionInfo.txt` 为 mixOmics 6.3.2；代码读取 `prop_expl_var$X`；同环境小规模 R 探针证明该字段为 NULL | PCA 每分量解释方差为 NA；PLS-DA 解释方差 CSV 只有表头 |
| F5 | 全量表 `significant=True` 有 1,216 行；VIP 最大 1.19143736874623；VIP ≥1.2 为 0 | 不能把 FDR 显著数量当作满足 VIP 条件的标志物数量 |
| F6 | `_write_mixomics_differential_table` 接收但未使用 `vip_threshold`；R 的 `vip_gt_1.csv` 固定取 VIP>1 | 缺少多组设计下按本次阈值筛选的明确子集产物 |
| F7 | 独立根据规范输入复算 ANOVA/BH，1,368 个 pvalue/padj 均一致，最大绝对误差约 6.7e-16 | 保留当前这部分算法，不能借修复名义调整结果 |
| F8 | `_save_summary`/`build_run_summary` 未完整传递 QC issues/metrics；CLI 仅打印 rule_hits | 出现 failed、errors=[]，却没有具体 QC 失败原因 |
| F9 | mummichog 的计划点名 `pathway_enrichment.csv`，代码实际写 `enrichment_analysis_mummichog_result.csv` | 尚未触发的同源 QC 风险；本次一并覆盖 |

依据：本次运行的 `adapted_plan.json`、`run_summary.json`、`artifact_manifest.json`、`mixOmics/结果/`；现行 `src/result_tables.py`、项目 README 的 Artifact Contract，以及 `docs/plans/20260914-fix-csv-tool-contracts.md` 的 D2。旧文档的测试结果不作为本轮通过证据。

### 范围边界

- 必须修复：F1/F3/F4/F6/F8 及同源风险 F9；补齐恰好覆盖这些边界的回归。
- 保留：科学阈值、log2(x+1)、autoscale、ANOVA/BH、VIP 计算方法、QC/blank 排除方式、工具公开调用参数、原运行产物。
- Cosine 全谱检索是项目 README 明确的默认行为，本轮不改成仅匹配差异谱，也不把全谱命中数写成标志物数。
- 活性/TPC/TFAA/感官相关分析没有所需实测数据，属于后续分析范围；本轮不能补造数据或声明研究目标全部完成。
- 不开发通用断点续跑、新调度器、新数据库、新科学方法，不升级共享 R/Python 环境。

## 2. 采用的设计

### D1. 全量统计与筛选子集分别保存、分别验收

保留 `differential_feature_table.csv` 的既有角色和字段：

`feature_id,mz,rt_med,vip,statistic,pvalue,padj,log2fc,significant`

其中 `significant` 延续当前统计显著性语义：使用选定的 p/FDR 阈值；两组时继续应用既有 FC 阈值。不要把该字段全局改成 VIP 联合条件，避免改变其他统计工具和现有消费者的语义。

明确筛选规则：

- 两组：`significant AND finite(vip) AND vip >= vip_threshold`，保留既有 `differential_metabolites.csv` 及其原生列约定。
- 多组：`significant AND finite(vip) AND vip >= vip_threshold`；使用整体 ANOVA，不增加虚构的两组 FC。
- 多组新增 `statistical_analysis_mixomics_differential.csv`，列与全量表相同，只含满足联合条件的行；将此名称加入 `src/result_tables.py` 的 `DIFFERENTIAL_NAMES`。
- 每次有效监督统计运行只生成一种对应设计的筛选子集。两组不额外生成多组文件，避免同级候选歧义。
- 多组不用 `differential_metabolites.csv` 作为新文件名：现有 C 的 `agent_c/b_handoff.py` 把该名列为火山图候选。使用明确的新子集名，可保留“多组不生成两组火山图”的既有行为。
- 子集允许只有表头；必须同时有非空全量统计表和含实际阈值、样本/分组数、统计显著数、联合筛选数的摘要，区分“合法零命中”和“未生成”。
- `vip_gt_1.csv` 保留为字面意义的 VIP>1 诊断文件，摘要明确其固定阈值；正式筛选必须读取按参数生成的子集。不要更改它的内容却保留误导性文件名。
- 缺失 VIP、缺失必要列、无效 p 值不能被解释成合法零命中，应明确报错。多组 `log2fc` 为 NA 是允许的例外。

本次数据预期：全量 1,368 行、统计显著 1,216 行、联合筛选 0 行。该预期只适用于保持输入、环境、算法和参数不变的本次恢复运行，不写入生产硬编码。

### D2. QC 使用受控产物角色，保留显式约束

在既有结果角色定义附近增加仅覆盖 mixOmics/mummichog 的轻量产物说明，供规划提示和 QC 共用；复用既有文件名常量。不要为了两个工具扩展整个 catalog schema 或建立独立注册框架。

处理原则：

1. 点名文件确实存在时优先检查该文件；不可绕开坏的显式文件去选另一个文件。
2. `diff_metabolites.csv` 对 mixOmics 解释为“筛选子集”的已知旧称，解析当前工具实际生成的两组或多组子集；不能映射成全量统计表。
3. 现有 `differential_metabolites.csv -> differential_feature_table.csv` 跨角色兜底需收紧。对多组旧计划可解析为真实多组子集，对只有全量表的旧产物明确说明缺少筛选产物，不能假称已完成筛选。
4. 对原有 `diff_features.csv` 等既有别名逐项保留已确定的角色；不扩大成任意 `diff*.csv` 或任意 CSV 回退。没有足够角色证据的名称保持精确匹配并给出可用产物提示。
5. mummichog 的已知旧称 `pathway_enrichment.csv` 解析为 `enrichment_analysis_mummichog_result.csv`。仅对该生产工具生效。
6. 合法筛选子集默认允许 0 行；全量统计表默认至少 1 行。用户明确要求的数值行数下限始终生效，不能被默认空表策略覆盖。
7. 纠正当前 `empty` 正则会匹配 `non-empty` 的问题：英文 `non-empty`/`not empty` 和中文“非空/不能为空”是非空要求；明确“允许为空”才放宽默认值。冲突要求以更严格的显式下限为准，并保留解释。
8. 不放宽 R2/R3，不接受缺失文件、零字节主表、未知自定义文件名、多个同级候选或从其他阶段借文件。
9. 不把工具 `success=true` 或单个 CSV 行数通过当成所有产物合格。D3 中的必要数值输出由工具自身在返回前验证，失败通过现有错误通道上报。

`plan/planner.py` 目前要求使用“注册契约名”，但主要展示 artifact_type。补充这两个工具的真实结果名及角色、空子集语义，使新计划默认检查全量统计表及工具要求的结果，不要求一定发现标志物。提示改善不是正确性的唯一保障，旧计划仍由上述确定性解析处理。

### D3. 修复实际 R 对象字段兼容，验证导出的数值

在 `src/tools/step8_statistical_analysis.py` 的 R 输出段就地兼容：

- PCA 优先读非空 `prop_expl_var$X`，否则读旧版 `explained_variance` 向量。
- PLS-DA 优先读非空 `prop_expl_var$X`，否则读旧版 `explained_variance$X`。
- 按实际 score 矩阵的分量顺序和数量校验，不能因 `PC1`/`comp 1`/`comp1` 命名不同生成空列；输出统一为既有 CSV 列名。
- 解释方差必须有限、分量数与实际模型一致；对比例范围应用小数值容差，不能补 0/NA 假装成功。优先字段有值但形状/数值错误时直接报错，不用其他字段隐藏异常。
- cumulative 由已验证的分量比例求和；PCA 现有有效 `cum.var` 用作一致性核对。无需要求只输出两个分量时累计比例等于 1。
- 有效监督统计完成前，校验 PCA/PLS-DA 解释方差、score 行数/样本 ID、VIP ID/有限值、全量统计列及筛选子集一致性。对现有“设计不足，只输出 PCA”的分支按实际执行范围检查，不强制要求 PLS-DA 产物。
- 实际 R 版本、mixOmics 版本、加载库路径记录到统计摘要，继续保留 sessionInfo；去掉固定打印“6.30.0 已完成”的不实提示。Python 回退仍显式标记为回退，不伪装成 R 成功。
- 不更改 VIP 算法。若相同输入重跑后 VIP/pvalue 超过容差发生改变，暂停验收并定位变化原因，而不是修改预期使测试通过。

当前已实际核验的是 6.3.2。新式字段分支用确定性 R 对象 fixture 验证；只有已有且可用的真实新版环境才追加验证。模拟字段通过不能宣称已测试真实新版安装。

### D4. 失败原因贯穿执行器、总结和 CLI

保留现有字段及含义，在每个 tool_usage 中追加 `issues`、`qc_issues`、`qc_metrics`；缺失时写空列表/字典。

- `errors` 继续表示工具自身错误，不把 QC 错误混进去制造来源歧义。
- `run_executor._save_summary` 传递完整的必要诊断字段；`src.agent.build_run_summary` 保存这些字段。
- CLI 对 failed 打印具体 issues，对 skipped 打印 skip_reason；结束文案显示 execution_status 和成功/失败/跳过数量。
- 保留 `aborted` 现有含义和失败 exit code=3，不把 `aborted=False` 改成完成成功。
- 缺失逻辑产物时明确“上游未通过/未登记”，不声称磁盘一定没有文件；只有现有上下文确实包含生产步骤时才输出其名称，不增加推测。

### D5. mummichog 的恢复边界

- 继续调用 `resolve_result_table(..., role='statistics')`，输入完整 1,368 行统计背景；零个 VIP 标志物不等于没有可用于 mummichog 的全量 p 值。
- 验证输入 TSV 使用真实 m/z、pvalue、ANOVA statistic，不能用缺失的多组 log2fc 补造方向。
- 在真实执行前只做当前依赖预检：官方 CLI/包是否存在、实际使用的数据库/物种资源、备用 KEGG 映射是否可用。官方与备用路径分别报告，不能用 mock 结果冒充真实富集完成。
- F9 文件名修复是已知必做项；CLI/网络/映射/物种资源问题目前未证明，不预先发明修复。若实际暴露阻塞，保存原始错误并标为 blocked/unverified，给出具体缺失输入。
- 合法“没有达到阈值的通路”与“没有可用数据库/映射”分开。前者可为有效零命中结果，后者不能通过写空表制造成功；只有工具执行证据完整、列结构有效且没有显式正行数要求时允许空富集结果表。
- 若验证零个原始 p 值命中的合成输入，注意 `mummichog_sig_mz.txt` 可能为空；只处理该已知可选清单的契约，不全局放宽零字节文件检查。

## 3. 子 Agent 任务与文件所有权

主 Agent 持有本方案和最终集成验收。首批仅 A/B/C 三个独立实现任务并行；D 在首批产物验收后执行，E 由主 Agent 执行。所有任务使用同一个验收版本 v1，主 Agent 派发前将其下列 AC 编号和检查方法传入。

所有 worker 通知：不是独自在代码库工作；保留其他人的改动；只能改本任务 writablePaths；需要越界时先给主 Agent 具体依赖，不自行修改同伴文件。原运行目录只读。

| task_id / 执行者 | 目标与必要输入 | 文件所有权（允许修改） | 交付物、依赖和必需验收 |
|---|---|---|---|
| A / 产物与 QC Agent | 实施 D2；读取 D1 的文件角色、原 adapted_plan、当前 QC/结果解析器 | `src/result_tables.py`、`src/quality_engine.py`、`plan/planner.py`、`tests/test_result_table_contracts.py`、`tests/test_quality_engine.py`；提示回归新增 `tests/test_statistical_output_prompt.py` | 代码补丁+变更说明+测试建议；AC01/02/03/04；可先用合成正确产物测试，不依赖 B 的实现完成 |
| B / 统计实现 Agent | 实施 D1/D3；读取 6.3.2 sessionInfo、现有统计函数/测试、本次数值基线 | `src/tools/step8_statistical_analysis.py`、`tests/test_step8_statistical_analysis.py` | 代码补丁+字段兼容说明+输出示例；AC05/06/07/08；独占统计大文件，版本与筛选工作不拆给两人 |
| C / 诊断 Agent | 实施 D4；读取 executor StageResult、CLI/summary 流程 | `run_executor.py`、`src/agent.py`、`tests/test_run_executor.py`、`tests/test_summary_extension.py` | 代码补丁+失败/跳过 JSON 和 CLI 示例；AC09；若需改 executor 由主 Agent 承接，不与 D 并发修改 |
| D / 交接集成 Agent | A/B/C 验收后检查 manifest→mummichog、子集解析、C 不误触发火山图 | `tests/test_executor.py`、`tests/test_full_chain_contract.py`、`tests/test_csv_handoff_contracts.py`、`tests/test_enrichment_edge_matrix.py`；必要生产改动限 `src/artifact_manifest.py`、`agent_b/artifact_bridge.py`、`src/tools/step13_enrichment_analysis.py` | AC10/11/12；生产代码只有测试证明现有路径不满足 D5 时才修改；返回实际差异和边界证据 |
| E / 主 Agent | 整合、真实 R 验证、指定运行的局部恢复及最终报告 | 本方案、`docs/README.md`、必要的 `README.md` 产物说明；本次 `temporary_script/fix_mixomics_20260917/`；新建恢复运行目录 | AC13/14/15；验收记录、复现命令、恢复结果位置与限制；不得改写旧运行状态 |

若 D 证明 C 的现有消费者仍把多组子集当成两组图源，主 Agent 根据复现分配单独串行小修，文件限实际消费者和其现有测试，不启动 C 全面重构。共享源码快照的合入由主 Agent串行处理并比对源文件哈希。

### 每次派发统一携带的信息

1. 本文件的目标、对应 D/AC 条款、当前代码基线及指定输入片段；只复制必要文件，不提供 `.env`、密钥、无关日志或整个原始质谱数据集。
2. 准确 writablePaths、预期补丁及交付说明；不在 private snapshot 中修改共享 R 库。
3. worker 说明哪些检查实际执行、哪些需主 Agent 在宿主执行。外部 worker 无通用 shell 时，主 Agent负责运行检查。
4. 每个缺陷给文件位置、输入、实际结果、预期结果；不能只交“已完成”。

后端顺序：每个独立任务默认 DeepSeek Harness → Claude Code → 原生 Codex。当前仅安排任务，未启动任何 worker，也未验证未来会话的后端可用性。

质量拒收后必须新建会话：DeepSeek 第一次拒收再新建 DeepSeek，第二次转 Claude；Claude 同样两次后转原生 Codex。后端不可用/配额/网络/权限阻塞单列，不算质量拒收、不绕过权限。主 Agent独立核查后才记录 pass；缺少检查证据记录 blocked/unverified。Codex 仍失败由主 Agent定位处理，不无限派生。

执行时在本文件追加台账字段：`task_id, acceptance_version, backend, attempt, worker_id/run_id, verdict, defect_evidence, rejection_counts, next_executor`。初始 A/B/C/D/E 均为 planned，attempt=0、worker/run ID=未创建，各后端拒收次数=0。

## 4. 验收矩阵

所有必需项由主 Agent检查实际产物并运行或核对检查证据。worker 自报与 mock 通过都不能替代真实依赖边界的验证。

| AC | 输入/检查方法 | 预期结果与级别 |
|---|---|---|
| AC01 | 合成全量表+五组筛选子集，使用本次原 QC 文本 | `diff_metabolites.csv` 解析到子集；同时全量表通过自身契约；L1 |
| AC02 | 只有全量表、显式坏文件、未知 custom.csv、多候选、缺列、0 字节主表 | 明确失败，不误选别的 CSV，不跨工具/跨阶段取文件；L1 |
| AC03 | 子集表头+有效全量表；分别给默认、允许为空、non-empty、>=1、>=100 | 默认/明确允许空可通过；明确非空或正下限必须失败；non-empty 不匹配成 allow_empty；L1 |
| AC04 | mummichog 真实契约名/旧称；规划提示快照只断言必要事实 | 正确定位结果文件，保持显式阈值；提示包含两个工具的真实名称与角色；L1 |
| AC05 | 实际 6.3.2 的小型非退化样本，真实调用 pca/plsda 后读取导出 | 两个成分输出两行有限解释方差；与直接读取模型字段一致；累计值与分量和一致；L2 |
| AC06 | 新式/旧式对象 fixture；缺字段、错长度、非有限比例；现有 Python 回退 | 两种字段形状均适配；错误对象明确失败；回退身份真实；只声明实际覆盖的环境；L1/L2 |
| AC07 | 两组/多组、p/FDR 开关、VIP 阈值等于边界/略小/略大、缺失 VIP | 子集严格等于选定规则；合法零命中保留表头与摘要；缺失 VIP 为错误；L1 |
| AC08 | 全量表与筛选表并存，带前导零的 ID；多组输出及原有两组输出 | statistics 取全量，differential 取子集；ID 保持；多组不产出火山/上下调结果；既有两组原生列兼容；L1 |
| AC09 | 工具成功但 QC 失败、工具异常、上游失败后跳过、旧版无 qc 字段 | JSON/CLI 明确区分 errors/issues/qc_issues/skip_reason；已有字段兼容、失败退出码保持；L1/L2 |
| AC10 | 小型实际 executor+manifest 链；受控工具返回，统计子集为零 | 统计合格则登记；mummichog 被调用并取得全量表；不是手写 success 模拟整链；L2 |
| AC11 | 同链人为损坏主表或必要解释方差输出 | 统计失败、未 publish、下游 skipped；原因传递完整；L2 |
| AC12 | 本次多组计划、筛选文件角色和 C 代表性 handoff；富集 TSV 观察点 | 无两组 FC 时不误造火山图；TSV 使用全量行和 F statistic；全谱注释不被解释为筛选标志物；L2 |
| AC13 | 本次 MetNormalizer 输出+原 metadata，真实 R 局部重跑 | 15 个生物样本、5 组、1,368 特征；p/padj 与原表在 rtol=1e-10、atol=1e-12 内一致；VIP 同容差核对；当前阈值联合筛选=0；L2 |
| AC14 | 同一新恢复运行中通过正式 executor 调用 mummichog | 不再因 `__step_6_tool_1` 未登记跳过；输入来源可追溯。真实资源齐备则执行完成；资源阻塞准确报告，不能记全链通过；L2 |
| AC15 | 源运行相关输入/输出哈希、变更清单、所有必需测试与文档 | 旧运行未修改；没有阈值/环境/无关代码变更；产物路径和局部恢复范围清楚；L1 |

不将 9/9 success、至少一个标志物或至少一个富集通路作为必须实现的科学结果。实现通过与科学零命中可以同时成立；真实依赖未验证则必须保留未完成项。

## 5. 执行顺序与检查命令

### P0：主 Agent 准备基线

- 实施前检查目标文件是否有用户新改动；冻结对应源文件哈希和本次关键 CSV/计划哈希，不读取其他运行。
- 保存实际 Python/R/mixOmics 版本和库路径，不读取或修改密钥文件；检查已有测试环境能否导入所需模块，不安装/升级共享依赖。
- 建立本任务验证目录及 README 用途说明，再发 A/B/C；按上述角色合同串行合入各自通过验收的补丁。

### P1：聚焦回归

以下命令为实施时的执行模板，当前未运行。先选定通过依赖预检的 Python；`MOA_FIX_PY` 不得指向新升级的共享环境。每次使用全新的 basetemp，防止 pytest 清理已有目录。

```bash
MOA_FIX_PY=/home/luxiang/anaconda/envs/MOA_test/bin/python
MOA_FIX_BASE="temporary_script/fix_mixomics_20260917/pytest_$(date +%Y%m%d_%H%M%S_%N)"
PYTHONDONTWRITEBYTECODE=1 "$MOA_FIX_PY" -m pytest -p no:cacheprovider \
  --basetemp "$MOA_FIX_BASE" -m 'not integration' \
  tests/test_quality_engine.py tests/test_result_table_contracts.py \
  tests/test_step8_statistical_analysis.py tests/test_summary_extension.py \
  tests/test_run_executor.py tests/test_executor.py \
  tests/test_full_chain_contract.py tests/test_csv_handoff_contracts.py \
  tests/test_enrichment_edge_matrix.py tests/test_statistical_output_prompt.py
```

新增/修改的真实 R 用例使用 integration 标记，并单独执行本次 mixOmics 的明确 node ID，不能因普通命令排除了 integration 就宣称 AC05/13 通过。确认用例不读取无关历史数据；现有该测试文件包含其他真实运行的条件用例，不整文件盲跑 integration。

按项目 `pyproject.toml` 对修改文件执行 Ruff/mypy；区分新增问题和已确认基线问题。只修本任务引入或阻断目标的错误。已有旧测试断言“多组不生成 differential_metabolites.csv/volcano”应继续成立，新增多组子集通过新的明确名称验收。

第一批通过后执行 D 的交接回归；只有新增改动或边界失败才追加相应检查。不默认重跑 msconvert/MZmine，也不以全仓测试数量代替这组验收。

### P2：真实数据局部恢复

1. 创建新的恢复运行目录；只读使用本次 MetNormalizer 的校正表及 metadata。
2. 以规范输入视图保存选用列、样本、来源路径与哈希；不重新执行前五步，不改变校正表。
3. 从本次 adapted_plan 提取统计和富集两个 Stage，保持参数；统计输入改为明确的已验证物理目录，发布对应逻辑产物后让富集按正常依赖消费。派生方案写入新目录，原计划不覆盖。
4. 使用正式 executor/summary 路径执行，配置 `max_retries=1`，避免其 clean_output 自动重试清理。每次修正后的再次验证使用新目录；不删除或覆盖上一次输出。
5. 检查 AC13；真实统计产物必须补齐解释方差、参数化筛选子集及摘要。
6. 完成 D5 依赖预检后执行 mummichog；记录实际引擎、物种/数据库资源、网络/映射问题与结果。
7. 输出局部恢复报告：旧运行 ID、来源哈希、新运行 ID、实际执行的两个阶段、未重跑的阶段、真实失败/零命中及剩余目标缺口。新运行只统计实际执行阶段，不把旧运行伪改成 9/9。

临时验证脚本、R probe 和日志放 `temporary_script/fix_mixomics_20260917/` 并记录用途；正式恢复运行放既有 outputspace 的新 run 目录。若清理确有必要，遵循用户规则先获得具体授权并移至 `/data2/luxiang/trash/<timestamp>/`，不执行删除。

## 6. 后续研究目标的独立待办

以下不阻塞代码修复，但阻止宣称最初研究目标全部完成：

- 活性关联：需同一生物样本 ID 的抗氧化/抗炎测量、单位、技术/生物重复关系。
- 化学—感官关联：需 TPC、TFAA、苦涩味/鲜味原始评分、单位及样本对应。若只有五个等级均值，必须先确认统计单位，不能把均值复制到 15 个样本制造重复。
- 标志物解释：本次阈值筛选为零时如实报告；是否改变方法或阈值属于新的分析决定，不能由修复 Agent 为凑结果自行调整。
- 全谱注释：保留 239 条匹配/126 个特征的原始口径；如需与筛选结果关联，按 feature_id 显式连接并报告筛选背景；库匹配不能写成确证鉴定。

## 7. 风险、工作量及交付口径

- 主要风险：两种统计产物被混用；旧 R 字段兼容掩盖损坏对象；空子集被当失败或空主表被当成功；旧摘要消费者假设字段固定；mummichog 外部资源不满足当前研究对象。
- 控制：角色边界测试、真实 R 验证、显式阈值优先、JSON 增量字段、零命中/缺资源分开、原运行只读。
- 预计工作量：实现与聚焦验收约 1–2 人日等量工作；A/B/C 可并行，通常 B 的真实 R 验证与 D/E 交接是关键路径。局部真实运行另计，mummichog CLI 单次配置超时为 900 秒，外部网络/数据库可能阻塞；不承诺固定完成时刻。
- 本轮方案交付：本文件和文档导航。实施轮交付：逐文件变更摘要、A–E 验收台账、通过/失败/未验证检查清单、真实局部恢复目录、剩余研究输入需求。
- 实施不包含自动 commit/push、删除、环境/密钥/CI 修改或发布。没有为本方案设置额外口令；用户后续明确要求实施本方案即可进入已列出的常规代码修复范围，红线操作仍按具体授权执行。


## 2026-09-18 继续执行记录

- 用户要求继续，并明确允许更新后的 DeepSeek Harness 委派。原任务授权与两次 main.py 全流程验收不变。
- 外部委派采用新插件 iteration policy v2：每会话一次修正、每后端最多三个会话；旧拒收记录保留。旧控制器最后一个 Claude 会话取消，属于运行中断，不算第二次质量拒收。
- 旧控制器 run 无法作为当前控制器 retryOf（INVALID_RETRY: finished owned run），因此逻辑任务 A 保持历史，在新控制器登记外部 task 30970e60-8799-43e5-848e-7e092e81cb9e，逻辑 DeepSeek 第三会话。
- 已合入 B/C；278 项整合回归通过。原数据真实 R 验证：1,368 行，p/padj/VIP 数值不变；解释方差已恢复；联合阈值零命中。
- mummichog 合法零通路结果丢失表头的缺陷已修复，5 项专项回归通过；未宣称真实全流程已通过。
- 新式/旧式 R 字段与损坏首选字段拒绝规则的实际 R fixture 已通过。
- 已启动 main_attempt_20260918_095812_044673 诊断尝试，使用用户给定原始输入，尚不计为最终成功。

### 完整入口暴露的差异热图交接缺口

20260918_100206 实际计划要求 `heatmap_differential_matrix.csv`，但当前统计生产端没有生成该文件。编译器 `src/plot_contract.py` 明确声明该源，C 的文件守卫与读取器要求该文件存在且有数据。按照用户完整生图目标补齐真实联合筛选矩阵；零命中使用经过统计输出证据验证的零命中说明面板，不借用 Top VIP 冒充差异。

派发 DeepSeek task 135d9ebf-cacb-4968-a473-4cbed575b031，拥有 step8 生产端、volcano_data 热图读取器、semantic_plot_renderer 和专用回归测试。该新增目标独立于已验收 B 的版本兼容修复；保留已验收数值行为。验收包含有命中/零命中、缺源/坏源拒绝、Top VIP 保持、真实 C 渲染。

### 已完成的验证与当前完整运行

- 最终聚焦回归：444 passed、6 integration deselected；这些排除项不能当成真实依赖通过，另有 mixOmics 实际 R 原数据验证、R 字段 fixture 与真实 C 验证。
- Web/独立差异图一致性与报告数据源回归：33 passed。
- 实际 C 零命中链路：`temporary_script/fix_mixomics_20260917/c_zero_complete/`，status=ok，1图、0未完成，Markdown/PDF生成，无warnings；读取的是实际R产物的零命中矩阵，不是测试伪造结果。
- 首次诊断完整执行 `run_20260918_100206`：8个B阶段均成功，C热图缺源回退被主入口识别，exit=3；不计成功验收。
- 当前最终代码已补上真实差异矩阵、合法零命中面板和准确图旁说明。main_attempt_20260918_101812_772796 启动后曾补报告说明，因此作为附加运行保留；从 main_attempt_20260918_102133_316468 开始冻结源码以完成两次最终验收。
- Ruff13项属于原有规划/绘图文件问题，与对应基线相同。mypy11文件检出90项，均位于与基线匹配的原有代码行；不声称全项目静态检查通过，本轮没有扩大清理。

### 第二轮完整执行暴露的 Cosine 同源缺陷及修复

- run_20260918_102644 已通过一次完整入口：exit0、8/8、3图、10页PDF，无实际异常。
- run_20260918_103118 的统计正常，Cosine 实际生成239条匹配；计划质量检查臆造 matched_library.csv，R4误失败。原运行保留，重试失败副本归档保留。
- 为 library_match_cosine 补充已实测旧称 matched_library.csv → library_match_cosine_result.csv（仅该工具），规划提示补真实 Cosine/FBMN 输出名。回归135项通过，实际239行表重放原QC通过。
- 最终源码变化后重启两次计数：main_attempt_20260918_104640_858396 和 main_attempt_20260918_104706_767473。此前成功运行作为附加证据，不代替最终版本两次验收。
