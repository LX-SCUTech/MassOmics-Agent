# A 阶段规划失败修复设计

日期：2026-10-19。状态：已获后续实施与验证授权，实施及真实验收完成。关联工作计划：[执行顺序与验收](../plans/20261019-fix-stage-a-planning-recovery.md)。

## 1. 目标与范围

针对用户指定的都匀毛尖 RAW 输入，修复 A 的统计覆盖规划、工具条件能力传递、修订上下文和失败诊断。目标是让合法候选经过真实科学审阅后进入 B；确实无法满足条件时，有限次修订后清晰停止并留下可查证记录。

方案形成时用户授权的是调研、制定并记录方案，当时没有修改业务代码或再次运行 main。
后续用户已明确授权本方案实施及相称验证，并将最终验收提高为两版原始输入各通过两次（共四次）
`MOA_test` 的 main.py 全流程。当前实现及实际验证证据见
[任务记录](../../temporary_script/stage_a_planning_recovery_20261019/TASK_STATE.md)；未完成项不视为通过。

统计策略按用户 2026-10-19 本轮澄清执行。这是 MOA 明确的产品默认要求，不能以“保护智能性”为由取消。令 G 为排除 BK、QC 及 metadata 明确标记 blank/qc 后的有效生物组数：

| 条件 | 默认必需分析（用户未明确取消时） |
|---|---|
| G > 2 | 先执行一次覆盖全部生物组的 PLS-DA，再依次执行全部 G×(G−1)/2 个组对的独立 OPLS-DA |
| G = 2 | 执行一次两组 OPLS-DA，不默认追加 PLS-DA |
| G < 2 或组别无法确定 | 不生成无法成立的组间判别模型，说明缺失条件/阻塞 |

因此五组默认是一次全组 PLS-DA 加十次独立 OPLS-DA；默认流程中有 PLS-DA 就应有后续全部两两 OPLS-DA。用户明确取消某项分析时只取消相应范围；例如“不要 OPLS-DA”可以保留 PLS-DA，“不要 PLS-DA”不自动取消两两 OPLS-DA，“不做监督分析”才同时取消两类模型。单纯提及某个模型、论文只用 PLS-DA 或 A 自行偏好某个方法，都不是取消另一项的依据。

MOA 的智能性体现在：在这些已明确要求内，依据实验输入、数据条件和证据选择可用工具、适用参数、预处理、阶段与修订策略，不能自主遗漏必需分析。真实数据不足、模型无法拟合或工具不支持时应说明阻塞/失败，不伪造模型或静默跳过。

不改变科学阈值、原始分组、谱库身份、现有工具默认算法或 A/B/C 职责；不固定选择 MZmine 或 XCMS；不扩大到 RAW 转换、Java/R 安装或下游数值结果修复。下一阶段真实运行发现的依赖问题应独立取证，不能预称已解决。

设计沿用 ADR-0002 的共享规划器、ADR-0003 的产物职责、ADR-0007 的显式预处理边界，以及 `20261014-ms-data-contract-repair-design.md` §4.4 的“稳定编译后审阅”和有限预算原则。没有替换技术栈、工具协议或持久化模型，不另建 ADR/PRD。设计与工作计划分开保存供后续实施使用。

## 2. 已确认事实及证据边界

### 2.1 本次真实复现

- 固定 profile：`moa-main`；命令为 `/home/luxiang/anaconda/bin/conda run --no-capture-output -n MOA_test python -u main.py`，cwd 为项目根目录。
- 原样使用用户提供的五项输入，包括 `inputspace/raw`、metadata 目录、完整描述、目标及 `docs/references/main.md`。
- 北京时间 2026-10-19 15:59:29.635 至 16:11:31.925，约 12 分 2 秒；exitCode=2，signal=null。
- 31 个 RAW、15 个生物样本、5 个 QC、11 个 blank 正确识别；metadata 目录解析到 `DY_project_metadata.csv`。
- 模型请求记录均为 HTTP 200；未进入 B/C。没有由此证明 RAW 转换、特征提取或统计软件实际可运行。
- 最终错误为 `compiled_contract_repair; model; attempts=3`：十个缺失独立 OPLS-DA 组对，以及 MZmine official 的四个不生效参数。
- 子任务 `6d1a5be4-edd3-4a5d-81c4-2cf27f0d60b9`，DeepSeek 第一次会话；worker `063bfd9d-b1e3-414a-a6f9-3505261eec02`，run `3e087104-4bb3-4067-88e1-861cbdc7d3ef`。主 Agent 独立核查日志和源码，执行汇报验收 pass，应用测试 failed；没有重跑或质量拒收。worker 报告关于“参考留空”的文字不准确，以派发 stdin 和 stdout 内实际参考正文为准。

证据日志目录：

```text
/data3/luxiang/Codex_subAgent_Tool/codex-external-agents/temporary_script/runs/workers/2026-10-19/20261019_155924_UTC8_deepseek_063bfd9d-b1e3-414a-a6f9-3505261eec02/runs/3e087104-4bb3-4067-88e1-861cbdc7d3ef/test-artifacts/
```

其中 `stdout.log:51–62` 是实际错误，`:64` 是完整失败候选；`stderr.log` 是模型请求及 conda 包装层非零退出信息。未截断。`outputspace` 没有本次新增分析运行目录；知识索引运行缓存被访问/修改，不将共享缓存或调度证据当作失败业务产物自动清理。

### 2.2 用户原始失败片段与复现的区别

用户片段中的峰提取工具为 XCMS，本次末轮候选为 MZmine；模型输出并不稳定，不能将复现末轮的每项错误都归到用户原来的那次。

用户片段可直接证明：`comparison_groups` 被填成十个组对的嵌套列表；决策理由为空；存在 `unresolved`、`stale` 和新旧编号记录并存。由于原终端错误清单丢失，不能恢复该次准确失败阶段、全部校验项或每轮修改过程。本次日志也仅保留最终失败候选，不能断言前两次修订分别返回什么。

## 3. 根因与应修改的责任边界

| 问题 | 当前源码证据 | 修复责任 |
|---|---|---|
| 有默认规则，但 A 没有可靠落实覆盖 | `plan/planner.py:SYSTEM_PROMPT` 已声明全组及全部组对；`plan/validate_tools.py:_default_statistical_workflow_errors` 强制检查；`src/tool_capabilities.py:select_comparison_groups` 只接收两个不同字符串 | 将同一策略解析为当前任务结构化事实，生成、修订和校验共用；显式展开模型步骤仍由 A 完成 |
| 模型可能被相互竞争的提示牵制 | 系统提示另有“通常 1~8 步”，五组监督模型已经需要 11 次调用 | 删除此数量倾向或明确它不能约束真实必需调用；不扩充 schema 上限、不合并模型 |
| MZmine 参数并集缺少分支能力展示 | `_tool_capability_facts` 对 MZmine 直接返回普通事实；`capability_contract` 没有 `data_preprocessing_mzmine`；校验器和实际工具却调用 `_inactive_legacy_parameters` | 增加共享、轻量的 MZmine 分支事实和检查，A/校验器/执行入口使用同一事实 |
| 修订路由把科学工作流缺口交给步骤窄修订 | `plan_with_tool_check` 把大多数非 figure、非 decision 错误统一送到 `repair_compiled_contracts` | 默认统计覆盖缺口优先进入可编辑完整计划的 `revise(origin="validation")`，同步处理图件来源与决定 |
| 步骤窄修订后保留旧决策是有意保护，却没有及时完成复审 | `repair_compiled_contracts` 替换 steps 并标 stale；硬错误三次未解决即抛出，外层无法到达 `review_tool_decisions` | 先解决硬错误再专项复审；不要为消除 stale 直接复制参数或编造理由 |
| 特殊重试不携带最新候选 | `_format_plan_feedback` 的 `compiled_contract_repair` 分支只返回错误；`_chat_json` 每轮从原始 user_prompt 构造请求 | 反馈中加入最近候选的 steps 和结构化错误，保持窄回复协议；不能把 compiled 整计划误当作模型已审阅 |
| 失败只打印，没有持久诊断 | `agent_a.py` 捕获后 return 2，分配目录和保存 `prompt_audit` 在成功校验之后；巨型 JSON 会挤掉终端错误 | 失败时单独保存诊断文件，终端打印简要错误与路径；不写成可执行成功计划 |

## 4. 采用方案

### 4.1 统计覆盖事实由同一策略提供

在 `plan/validate_tools.py` 现有默认规则附近提取一个纯函数，返回当前任务策略事实；校验器和 `Planner` 均调用它。若双向导入不便，按当前延迟导入模式使用，不新增调度框架。

事实包含：`policy_applies`、按模型分别记录的用户明确取消范围和原文依据、排除控制角色后的生物组、全组模型要求、全部无序组对、独立调用数及 `comparison_groups` 的二维错误提示。示例五组任务的组对必须来自 metadata 实际标签，不写 DY 白名单。沿用真实用户来源边界，但必须修正过宽的豁免判断：当前 `_default_statistical_workflow_errors` 可能因为原始用户文本出现 PLS/OPLS 方法名等情况就整体 return []，这不等于用户明确取消默认分析。参考文献、模型草稿及 method_requirements 均不能制造取消授权。仅指令中的“只/仅”构成明确排除相应分析时才按其实际语义处理，不能只靠出现模型名判定。

这些是执行要求和比较范围，不是模型计算结果。A 仍选择预处理矩阵、科学参数、输出名称、阶段与方法理由。程序不从全组 PLS 复制十份 OPLS 参数；特别不能复制多预测成分、检验方法或模型能力不适用的配置。

在初始生成、完整修订、契约修订和工具审阅请求中展示该任务事实。明确每个组对单独一步、`comparison_groups` 为两个原始字符串、同一上游矩阵、独立 output、正确 source_step。二组按默认 OPLS-DA 分支处理；明确“只做PCA”等指令按实际取消语义处理。无可判定生物组应说明缺失条件；staged 尚未物化统计输入时可推迟统计阶段，但不得据此将最终必需分析永久省略。用户新增某个指定组对不自动取消其他默认组对；只有明确“仅比较这些组对”等限定才按该范围排除其余组对。

### 4.2 MZmine 条件能力共享

将 `_LEGACY_ONLY_PARAMETER_DEFAULTS` 及无副作用的分支检查移到 `src/tool_capabilities.py`，或在该模块建立同等轻量共享函数；原 `MZmine.py:_inactive_legacy_parameters` 保留委托入口，避免现有内部调用和测试突然失效。不得出现 planner 导入整个 MZmine 实现才可读取能力的依赖。

`capability_contract("data_preprocessing_mzmine")` 展示：official/legacy 的算法含义、official 不消费的 legacy 参数、MGF 的 `workflow=official && export_ms2=true` 条件，以及实际 official 参数名、语义和单位。`_tool_capability_facts` 追加当前显式值、有效分支、inactive 参数和对应 issues；这样 catalog、完整修订、窄修订和专项审阅均能看到相同信息。

参数名、默认值和基础类型仍以注册表为准，新增内容只表示条件语义；实现前逐项对照真实签名、docstring 和 XML builder，避免维护另一套数值默认。

不提供 `min_height → min_absolute_height`、`mz_tolerance → group_mz_tol`、`min_peak_width → peak_duration_min` 的静默数值迁移。它们不是天然等价，尤其峰宽还涉及秒/分钟。A 必须显式选择有依据的有效参数并更新 parameter_evidence；有固定用户方法约束且无法落实时明确阻塞。仅为满足 MGF 不能自动退回不导出 MGF 的 legacy。

保留当前“legacy 默认值在 official 下不作为错误”的兼容行为，保留真正 nondefault 设置的拒绝；如果改为默认值必须有明确理由，不能以清掉参数来假称原设置生效。XML 内容、运行回读和来源状态规则保持。

### 4.3 有限修订路由和最新候选反馈

采用现有 `generate → compile → validate → revise/repair → compile → review → validate`，不另建规划器。

1. 分类当前完整错误列表：涉及 `default_statistical_workflow`、figure/source 身份或需要改计划级字段的错误，走完整 `revise`。其余能通过 steps 修复的输入、参数分支错误，走窄 `repair_compiled_contracts`。只有决策错误时走专项审阅。混合错误应保留完整列表用于下一阶段，不静默丢项。
2. 修订任何步骤后重新编译。编译/步骤修改产生的旧决策保持 stale，不能由刷新函数自动认定通过。
3. 硬错误消失后，对最终编译快照专项审阅；实际身份、参数由被审阅快照绑定，选择理由和接受/反对意见由 A 提供。专项结果应覆盖所有最终工具，清楚替换旧记录，不按旧 step_number 直接迁移科学理由。
4. 最后一次允许的修改也获得一次对稳定快照的最终审阅；若仍有硬错误则直接带诊断停止，不为了让专项审阅发生而绕过硬门槛。
5. `compiled_contract_repair` 反馈附“最近失败候选 steps + 本轮错误”。JSON/schema 错误时保留最近可解析候选；反馈明确只能返回 steps。完整计划修订仍携带原始目标和可信来源。传输/认证/超时错误不作为候选校验重试。
6. 外层 `max_rounds=3` 和单逻辑请求最多三次候选的现有上限不提高。每次完整修订或窄修订占用该轮已有的修订入口，禁止同一硬错误窄修订耗尽后又无计数地再跑完整修订；专项审阅已有的一次科学关切修订也必须记录。日志区分逻辑请求、候选尝试与外层轮次，不能把嵌套调用总数伪报为三次。

实施时用确定性响应序列测试预算及路由，不能仅通过增加 prompt 或重试次数宣称修复。已有 `test_last_contract_revision_receives_scientific_review` 只覆盖简化外层流程，需增加真实窄修订、混合错误、编号变化和最后一轮场景。

### 4.4 失败诊断与终端展示

成功路径继续复用现有成功运行目录。CLI 在可控规划失败时，用 `create_run_directory(cfg.MOA_OUTPUTSPACE)` 分配仅含诊断的时间戳目录，不调用 `save_plan`，不写成功 memory，不启动 B/C。目录或状态明确为 planning_failed，不能让后续扫描误认成分析完成。

最少文件：

| 文件 | 内容 |
|---|---|
| `planning_failure.json` | schema_version、status=planning_failed、北京时间/运行标识、phase/origin、各级尝试数、结构化 violations、candidate 文件名、executed=false、关联审计路径 |
| `failed_candidate.json` | 仅诊断的最后失败候选；没有候选时省略并在摘要明确 null |
| `planning_prompt_audit.json` | 现有 messages 审计、请求阶段与尝试序号；只保存已送给模型的任务文本，不采集环境变量、请求头、API key 或完整配置 |

有限次修订的 raw/compiled 候选及本轮错误可追加到同目录 `planning_attempts.jsonl`，从共享规划器保存的任务内有限记录导出，记录阶段/轮次/候选版本及变更原因。记录候选快照而非重复内嵌整篇参考正文；正文已在 prompt audit 时用引用避免每轮重复。没有捕获到的记录必须标未捕获，不能重建成看似真实的历史。

终端最后只显示错误摘要、退出码和完整诊断路径，不默认转储包含论文全文的巨大 JSON。stdout 不能用于判断是否成功，失败摘要以 executed=false 明确区分。写诊断遇到 OSError 时仍显示原错误及“诊断保存失败”，不覆盖原异常、不把 exit2 变成成功。

共享 Planner 的有限记录由 CLI 和 Web 适配器消费。Web 沿用现有 session/task 目录及错误包装，不新增数据库或改变 HTTP 协议；本期至少验证共享异常信息和阶段不丢失，CLI 文件持久化是本问题的主要交付。初始输入校验失败不强制创建运行目录；计划生成、复审和最终处理的可控错误均纳入保存。

现有 `tests/test_main_planning_failure.py` 要求失败时所有副作用为空，需要精确调整为“允许诊断目录与诊断文件，仍禁止 memory、成功计划、B/C”。这属于有意行为变更，应在 README 说明；不能删除该保护测试。

## 5. 变更文件范围

| 文件/责任 | 预期变更 |
|---|---|
| `plan/validate_tools.py` | 提取共享统计策略事实；分类修订路由；使用共享 MZmine 条件检查；保留严格校验 |
| `plan/planner.py` | 任务策略事实和 MZmine 能力上下文；移除 1~8 步误导；最新候选反馈；有限尝试审计 |
| `src/tool_capabilities.py` | MZmine 轻量条件事实和共享检查 |
| `src/tools/MZmine.py` | 私有兼容函数委托共享检查，默认行为及 XML/数值实现不改 |
| `agent_a.py` | 可控失败诊断落盘、简洁终端摘要；成功路径照旧 |
| `plan/` 现有诊断责任或小型 `plan/planning_diagnostics.py` | 仅在无可复用位置时新增序列化 helper，不引入服务、配置开关或数据库 |
| `web_frontend/backend/agent_a/massomics_planner.py` | 仅在共享异常/审计接入确有需要时适配，不扩大到 UI |
| 现有相关 tests、`README.md`、`docs/testing/README.md` | 行为回归、诊断入口和实际验收证据 |

不修改 .env、密钥、CI/CD、inputspace 原数据、文献内容和历史结果。不自动 commit/push。

## 6. 验收标准与证据

| ID | 必需可观测结果 | 最低证明边界 |
|---|---|---|
| AC01 | G>2 默认一次全组 PLS-DA 后跟全部独立两两 OPLS-DA；G=2 默认一次 OPLS-DA；五组列出10个唯一组对；QC/blank排除；仅用户明确取消才按相应范围豁免，提及模型不整体豁免；prompt与校验共用策略 | 纯函数及 Planner handoff 回归 |
| AC02 | 独立 OPLS 步骤参数为两个字符串、顺序与输出独立、同源矩阵；嵌套列表、遗漏/重复组对仍被拒绝 | 现有默认统计与真实编译/校验测试 |
| AC03 | A 可见 MZmine 分支问题；A、校验器和工具对非默认 legacy 参数给一致结论；不启动 Java、不建输出即可拒绝 | 共享能力→规划→工具边界测试及现有 XML 测试 |
| AC04 | 统计覆盖/图来源错误进完整修订，局部参数错误进窄修订；下一轮得到最新候选与错误；所有循环有限 | 真实 Planner + 注入 completion 的确定性序列测试，不只 mock `_prepare_candidate` |
| AC05 | 编译变更的旧决策不会自动通过；最终每个工具有有效专项审阅；重复编译不产生新 stale；显式冲突仍拒绝 | 决策、阶段编译、最终修订测试 |
| AC06 | 计划生成/复审/最终处理失败均 exit2，诊断可 JSON 解析，完整错误与候选可读，终端末尾有路径；无成功 memory/计划或 B/C | CLI 集成测试（替代 LLM，不启动真实外部分析）；写盘失败保留原错误 |
| AC07 | CLI/Web 共同规划逻辑一致；已有任务来源、角色、阶段锚点和工具签名不被破坏 | 代表性 Web 适配、阶段及原始约束回归 |
| AC08 | 原样五项输入的真实 A 能形成通过所有校验且经审阅的计划；真正 full main 验收记录实际 B/C 状态及退出码 | MOA_test 实际运行和文件证据；模型无错误不等于业务成功 |

AC08 分两步：先用任务级 A-only 驱动调用共享 `plan_with_tool_check`、真实 LLM 与原输入，保存计划并独立校验，禁止伪造 completion，也不执行 B；再运行一次原入口 main 作最终流程验证。A-only 驱动属于未来实施阶段临时脚本，放项目 `temporary_script/` 分类目录并写 README，不修改生产 CLI 加后门。main 若进入 B 后遇到真实依赖或分析失败，应准确记为 A 已通过、全流程未通过；另行定位后决定授权范围，不能靠改数据或阈值使其退出0。

真实测试按照用户 AGENTS 通过固定 testProfile 委派并监控，先核实解释器、输入、默认输出与超时。新增脚本的 profile 缺失时登记任务级配置，不以缺 profile 为由绕开执行约束。失败后核对本次新增业务产物，在适用的明确清理授权下移入 `/data3/luxiang/trash/<北京时间戳>/`；不删除，保留调度/失败证据，不清理旧结果或无法证明归属本次的共享缓存。

## 7. 方案取舍与限制

- 仅改 prompt 不足：当前 prompt 已写统计规则，仍真实失败。需要结构化策略、能力传递、路由和可重放验证共同闭环。
- 自动克隆十次 OPLS、静默删参数、刷新 stale 为通过、关闭校验都会掩盖科学方法变化，不采用。
- 无限重试、换模型/服务商、固定论文配方或修改参考文献不属于本次必要修复。
- 模型是非确定性的，离线回归可证明恢复机制，不能保证任意模型输出必定合法。正确结果也包含“有真实理由且可追查的失败”。
- 该方案解决 A 阶段已证实问题，不证明 31 个 RAW 的 downstream 分析和科学结论已完成。

## 8. 状态

2026-10-19 v1.0：源码和已有测试静态核对完成；方案及工作计划已记录。

2026-10-19 v1.1：按用户澄清固定 PLS-DA/OPLS-DA 默认覆盖与逐项明确取消语义，纠正对“智能性”的过度解释，补充现有整体豁免判断过宽的修复与验收。业务实施、方案中新增测试、A-only 和修复后 main 验收均未执行。


2026-10-20最终状态：原始两版各至少两次真实A/B/C完成，最新pair8双版本复验通过；数值、报告修复及限制详见[最终验收](../../temporary_script/stage_a_planning_recovery_20261019/FINAL_ACCEPTANCE.md)。
