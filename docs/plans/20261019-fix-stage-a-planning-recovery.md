# A 阶段规划失败修复工作计划

日期：2026-10-19；类型：fix；状态：后续已授权实施与验证，实施及真实验收完成。

WorkPlan Review：用户已明确授权按本方案实施和验证，无需重复确认。
最终验收为本轮两版用户原始输入各通过两次（共四次） `python main.py` 的 A/B/C 全流程，
不能以退出码 0 代替科学分析成功；当前证据见
[任务记录](../../temporary_script/stage_a_planning_recovery_20261019/TASK_STATE.md)。

设计依据：[A 阶段规划失败修复设计 v1.1](../design/20261019-stage-a-planning-recovery-design.md)。治理依据：ADR-0002、ADR-0003、ADR-0007 与既有质谱契约设计 §4.4。按用户澄清：排除 BK/QC 等控制角色后，G>2 默认先一次全组 PLS-DA，再依次全部两两 OPLS-DA；G=2 默认一次 OPLS-DA。只有用户明确取消时才豁免相应项。MOA 自主选择适用工具和科学参数，不能自主省略这些默认要求；不改科学阈值或外部环境。

## 阶段一：让 A 看到真实要求及分支能力

- [x] P1-T1：将用户确认的默认统计策略提取为纯事实解析，生成、修订和校验共用；修正“提及模型即整体豁免”的过宽判断，按用户明确取消的模型/范围逐项豁免；移除“通常1~8步”对必需模型调用的限制倾向。
  - 范围：`plan/validate_tools.py`、`plan/planner.py`。
  - 依据：设计 §4.1，AC01–02；无前置依赖。
  - 检查：扩展 `tests/test_default_statistical_workflow.py`、`tests/test_planner_capability_handoff.py`。五组、二组、控制角色、嵌套 comparison_groups、重复/缺失组对及 staged 延后统计必须正确。补充“请做PLS-DA”仍保留全部两两OPLS、“不要OPLS”仅取消OPLS、“不要PLS”仍保留两两OPLS、“不做监督分析”同时取消、仅论文或草稿提及模型不能取消默认分析等回归。明确只限定某组对的指令按其实际排除范围处理，不能把追加某组对误判为取消其他组对。
- [x] P1-T2：共享 MZmine 分支事实及 inactive 参数检查，规划器展示当前分支问题；原工具私有检查保留委托兼容。
  - 范围：`src/tool_capabilities.py`、`src/tools/MZmine.py`、`plan/planner.py`、`plan/validate_tools.py`。
  - 依据：设计 §4.2，AC03；无前置依赖，可顺序完成。
  - 检查：扩展能力 handoff 与 MZmine 测试，证明三个入口一致、legacy 默认兼容、非默认仍拒绝，且不启动外部进程。XML 参数名及单位按 builder 证明，不做非等价数值映射。

阶段完成：结构化事实能在初始生成与所有修订入口看到，当前错误可在模型改计划前被明确解释；旧合法调用的执行数值未改变。

## 阶段二：完成有限修订和最终审阅

- [x] P2-T1：增加明确的修订路由。统计覆盖或计划级/图来源变化走完整 revise；局部步骤参数/输入问题走窄修订；硬错误消失后进入专项审阅。
  - 范围：`plan/validate_tools.py:plan_with_tool_check`、`plan/planner.py`。
  - 依赖：P1-T1、P1-T2；依据设计 §4.3，AC04–05。
  - 检查：完整覆盖混合错误、仅决策错误、窄修订返回硬错误、最后一轮修订的流程。每轮只有一个硬错误修订入口，不扩大原候选和外层预算。
- [x] P2-T2：特殊重试带回最近候选 steps 和错误；增加有限、任务内的候选/编译/审阅记录，确保编号变更后仍对最终快照审阅。
  - 范围：`plan/planner.py:_format_plan_feedback/_chat_json/repair_compiled_contracts`，按需使用现有 `plan/tool_decisions.py`。
  - 依赖：P2-T1；依据设计 §4.3，AC04–05。
  - 检查：注入 completion 的确定性响应序列穿过真实编译与校验，不只 mock 返回“通过”；第二次请求含最新修订内容，显式冲突和 stale 仍失败；重复编译稳定。传输失败不进入候选修订循环。

阶段完成：恢复机制有可重复的行为证据，不依赖真实模型某次恰好输出合法计划，也不以增加重试预算修补问题。

## 阶段三：失败记录可查且不触发分析

- [x] P3-T1：在 CLI 的生成、复审、最终处理可控失败路径保存诊断；终端用简要错误和路径替代完整候选转储。
  - 范围：`agent_a.py`；仅必要时新增小型 `plan/planning_diagnostics.py`。
  - 依赖：P2-T2；依据设计 §4.4，AC06。
  - 检查：`tests/test_main_planning_failure.py` 改为允许诊断文件但仍禁止成功 memory、save_plan、B/C；覆盖无候选、写盘失败、完整 JSON 读取、时间戳目录及 executed=false。
- [x] P3-T2：验证 Web 消费共享规划器的错误和审计兼容，更新用户文档说明 planning_failed 目录及查看方法。
  - 范围：代表性 Web adapter 与测试；`README.md`、`docs/testing/README.md`。
  - 依赖：P3-T1；依据设计 §4.4–5，AC07。
  - 检查：Web 不丢原 phase/violations，真实用户来源隔离、阶段锚点、工具签名及成功调用路径无回归；不改 UI、HTTP schema 或数据库。

阶段完成：即使终端滚动记录丢失也能找到失败候选和准确错误；诊断存在不意味着分析成功。

## 阶段四：按边界验收

执行前核实 `MOA_test` 的解释器和测试依赖；不要根据历史命令推断当时补充 PYTHONPATH 现在仍然有效。以下为原拟定基础命令；本轮实际执行已扩展恢复与真实执行契约测试，完整结果见验收记录：

```bash
/home/luxiang/anaconda/envs/MOA_test/bin/python -m pytest -q -m 'not integration' tests/test_default_statistical_workflow.py tests/test_planner_capability_handoff.py tests/test_ms_planning_contracts.py tests/test_phase_contract_compilation.py tests/test_autonomous_tool_decisions.py tests/test_main_planning_failure.py tests/test_main_repair_contracts.py tests/test_mzmine.py tests/test_lcms_mzmine_method.py
```

- [x] P4-T1：通过已核实或任务级登记的固定 testProfile 委派上述定向回归，必要的新测试模块加入同一命令；记录实际命令、解释器、退出码、日志、通过/失败/跳过及对应 AC。只对实际修改文件运行适用静态检查，不默认全仓测试。
  - 依赖：P1–P3；依据设计 §6，AC01–07。
- [ ] P4-T2：创建项目 `temporary_script/stage_a_planning_recovery_20261019/`（实际实施日期变化可调整名称），写 README 记录临时 A-only 驱动用途；以用户原五项输入调用共享 Planner 和真实模型一次，保留完整 prompt/候选审计。独立复核所有组对、MZmine/XCMS 有效参数、MGF/矩阵绑定、最终决策及图件 source；不执行 B。
  - 依赖：P4-T1；依据设计 §6，AC08 前半。
  - 本计划不要求现在创建脚本或目录。驱动不得设置假 completion、替换数据、跳过校验或强制选工具；输出遵守项目时间戳分配器。
- [ ] P4-T3：A-only 通过后用 `moa-main`、`MOA_test` 及原五项输入运行一次 main，监控终态并核对预定产物。
  - 依赖：P4-T2；依据设计 §6，AC08 后半。
  - 预算按已核实固定 profile，原 profile 上限2小时；不以缩短流程、换输入、改阈值或跳过组对来满足时间。若有环境阻塞或下游新失败，按 A、B、C 分开报告，不伪报全流程通过。
- [ ] P4-T4：记录修改摘要、每项 AC 证据及限制，更新本设计/计划状态和 `docs/testing` 证据链接。
  - 依赖：P4-T1–T3；失败测试不会自动判执行 Agent 不合格，也不自动重跑。

固定测试通道和必要后端按用户 AGENTS 及 `external-agents:orchestrate` 执行。派发时写清文件允许范围、原始输入、输出目录、超时与验收。主 Agent 独立核查实际日志/差异/产物；测试执行和应用结果分别记账。缺 profile 先按已授权范围登记，真实不可用才给具体原因并回退。

失败脚本本次新增业务产物先核实归属和原因，再依据适用的明确清理授权移至 `/data3/luxiang/trash/<北京时间戳>/`，不物理删除，不清理旧记录或共享缓存。保留必要调度、错误和验收证据。不得修改 .env/凭据/CI，不自动 commit/push。

## 完成条件

1. AC01–07 有实际检查证据；AC08 明确分开 A 成功与 B/C 全流程结果。
2. 用户确认的统计默认要求未被“自主选择”或过宽豁免绕过；明确取消仅作用于对应项。科学参数、样本角色、分组和工具默认数值没有为了通过校验被暗改。
3. 有限预算和停止条件经过真实控制流测试；失败诊断完整、可查、不会被误作成功计划。
4. 实际未运行、失败、环境阻塞和未证明的科学结论如实列出，不用方案中的预期代替验证结果。

## 原始复现输入

以下五行依次为数据路径、metadata 路径、数据描述、分析目标、参考资料；保持每项一行。程序计划复审遇到 stdin EOF 的既有行为是采纳计划，本方案不修改这一行为。派发 main 时仍须明确授权执行该输入对应的分析；A-only 不进入执行阶段。

```text
/data3/luxiang/MOA_complete/inputspace/raw
/data3/luxiang/MOA_complete/inputspace/metadata
原始数据包含31个Thermo .raw 文件：5个都匀毛尖茶等级组（DY-1至DY-5，分别对应尊品、珍品、特级、一级、二级），每个等级3个重复，共15个实验样品；5个混合质控样品（DY-QC-1至DY-QC-5），用于评价分析稳定性和辅助信号校正；11个空白样品（BK-1至BK-11），用于背景评估。采用Ultimate 3000 UPLC–Q-Exactive Focus（Orbitrap）平台，ESI正离子模式，Full MS/dd-MS²采集，样品经70%甲醇提取后进样分析。样本角色和等级信息见metadata CSV。
通过LC-MS代谢组学分析，揭示五个等级都匀毛尖茶的非挥发性代谢组成及等级间差异，重点考察黄酮类、酚酸类和氨基酸类成分，筛选候选等级判别标志物，并探索相关代谢物之间的结构联系。在具备相应实测数据时，进一步分析代谢物与抗氧化、抗炎活性的关联，以及总多酚（TPC）、总游离氨基酸（TFAA）与苦涩味、鲜味等感官属性的关系；缺少相关数据时，明确能够支持的结论与尚未完成的分析。
/data3/luxiang/MOA_complete/docs/references/main.md
```

当前已按后续明确授权实施；P1–P3与定向回归完成，输入①已真实完成A/B/C，输入②在修复执行依赖后重新验证。最终证据以docs/testing/20261019-stage-a-planning-recovery-acceptance.md为准。


2026-10-20最终状态：原始两版各至少两次真实A/B/C完成，最新pair8双版本复验通过；数值、报告修复及限制详见[最终验收](../../temporary_script/stage_a_planning_recovery_20261019/FINAL_ACCEPTANCE.md)。

验收条目说明：P4-T2的A-only曾发现并修复真实问题，后续由原入口main多次真实A成功及独立计划核验提供更直接证据；未额外重跑已被full main覆盖的A-only。P4-T3按后续用户要求扩大为两版各至少两次真实全流程，实际①3次、②2次。
