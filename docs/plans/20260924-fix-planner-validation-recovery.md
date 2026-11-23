# 计划生成校验失败的恢复与受控退出：修复方案

- 日期：2026-09-24
- 状态：已实施并完成 MOA_test 环境两次真实 main.py 全流程成功验收，详见末尾交付记录。
- 用户目标：调查 `main.py` 在生成 `PlanDocument` 时出现的两项校验错误，提出可实施、可验证的修复方案。
- 本文件合并根因证据、局部设计、实施顺序与验收要求。此次遵循既有 A/B/C 职责和计划契约，不引入新架构、依赖或计划格式，无需另立 PRD/ADR。
- 范围授权：用户后续明确授权代码修复与真实全流程测试。以下设计保留；第 9 节的原局部验证边界被下列新增要求覆盖。

### 2026-09-24 执行授权与新增必需验收

用户要求使用 MOA_test 环境，按其给定 RAW 路径、metadata 目录、原文数据描述和科学问题
运行 `python main.py`，直到规划、执行、生图、报告全流程无实际错误完成，至少两次。
参考资料留空，审阅使用 `ok`。完整交互输入和任务链保存在
`temporary_script/planner_recovery_20260924/`。

最终版本须取得两次独立新运行的退出码、各阶段与 C 状态、图件/报告实物和日志核查证据。
中途失败不能计入成功次数；出现新修复后须在最终代码版本取得两次合格运行。
不通过删步骤、改输入、降阈值或吞错误达成验收。遇到真实外部阻塞时如实记录，不能虚报跑通。

## 1. 结论与修复目标

直接错误是候选计划的工具参数键拼错，以及给当前 mixOmics 工具配置了不支持的 `pareto`。共同的程序缺陷是：首次严格构造 `PlanDocument` 在自动修订循环之前发生，异常没有转换为可反馈给规划器的错误，因此程序直接退出。

采用局部修复：在共享模型响应处理路径中，将 JSON 解析与计划结构/值域校验纳入同一个有限次数的响应修订循环。合法计划继续进入现有工具与数据契约检查；次数耗尽后返回结构化错误，CLI 受控退出，Web 适配器沿用既有失败包装。

必须保留严格校验。不得通过删除错误参数、删除必需分析步骤、把 `pareto` 静默替换成 `autoscale` 或默认改用另一种统计工具来制造成功。Web 后续切换到其他规划后端不能被当作本次共享规划器已成功恢复的证据。

修复保证“错误可修订或受控停止”，不保证模型总能生成可执行计划，也不等于原始 LC-MS 数据处理成功或论文结果复现成功。

## 2. 已核实证据与限制

下列行号为调查时的位置，实施后可能变化；函数名是持续定位依据。

| 编号 | 事实与源码位置 | 判断 |
|---|---|---|
| E1 | 用户 traceback：`steps.0.tools` 是 `convert_raw_to_mzml_msconvert`，参数键却是 `convert_raw_to_mzconvert`；`src/mcp_server/server.py:321` 注册前者 | 参数所属工具与所选工具不一致，校验拒绝正确 |
| E2 | `plan/param_domains.py:139` 与 `src/tools/step8_statistical_analysis.py:164` 都将 mixOmics 缩放限定为 `autoscale/none` | `pareto` 不是这个 MOA 工具的合法输入；放宽 schema 后仍会在工具实现处失败 |
| E3 | `src/tools/ropls_plsda.py:108` 支持 `pareto`；`plan/param_domains.py:143` 单独声明 SIMCA/ropls 的值域 | 缩放能力属于具体工具，不能跨工具套用；本问题不等于所有统计软件都不支持 Pareto |
| E4 | `plan/planner.py:185` 的 `_sanitize_plan_dict` 仅整理参数字典形状；`:990` 随后直接构造 `PlanDocument` | 当前基础清洗不能恢复这两类不合法内容 |
| E5 | `plan/schema.py:150` 的 `PlanStep.tool_parameters_in_domain` 在模型构造时检查参数归属和值域 | 首次构造已抛出异常，外层工具后处理尚未执行 |
| E6 | `plan/validate_tools.py:1831` 的 `plan_with_tool_check` 在 `generate()` 返回后才进入 `max_rounds=3` 循环 | 本次没有耗尽三轮纠错，而是尚未进入纠错循环 |
| E7 | `plan/planner.py:511` 的 `_chat_json` 仅重试 JSON 解析失败；模型接口使用 `json_object` | JSON 格式正确不代表工具契约合法；现有响应机制不能接住本次 schema 失败 |
| E8 | `plan/planner.py:634` 已提示参数键须属于本步工具，`:650` 按工具提供 `scale_method` 值域 | 仅增加提示词不能消除程序恢复缺口 |
| E9 | `plan/planner.py:1010/1052/1093/1143` 在方法审阅、证据修订、用户/程序修订及 Skill 注入后再次构造模型 | 只改首次 `generate()` 会留下同类问题 |
| E10 | `plan/validate_tools.py:1795` 的 `_apply_skill_postprocess` 对异常回退原计划 | 后处理造成的候选无效可能被隐藏；需要区分模型错误与确定性处理错误 |
| E11 | `agent_a.py:139` 捕获 `PlanConstraintError/CatalogRuntimeError/RuntimeError`，未捕获本次 `ValidationError`；复审处只有通用 `RuntimeError` 文案 | 初稿与复审都需要正确呈现错误类别 |
| E12 | `web_frontend/backend/agent_a/massomics_planner.py:217` 包装异常；`web_frontend/backend/agent_runner.py:661` 对规划异常回退本地 RAG 规划 | Web 共享修复后，耗尽错误仍可能进入另一套规划；该回退不是共享规划器恢复成功的证据，本次不更改原有后端策略 |
| E13 | `tests/test_planning_type_repair.py:636` 覆盖非法值/参数归属应被拒绝；`tests/test_planner_json.py` 覆盖 JSON 解析重试；`tests/test_planner_catalog_constraints.py` 多数使用已经构造的 `PlanDocument` | 已有测试分别证明拒绝和后续修订，但没有直接证明本次“真实 generate 收到非法候选后恢复”的路径 |
| E14 | CLI 在 `agent_a.py:191` 才分配正式运行目录、保存计划，随后启动 B | 本 traceback 发生在业务执行与正式计划保存之前；无需为了修复规划器重跑 RAW 分析 |

调查没有读取本次完整模型响应、实际检索上下文或运行日志，因此不能判定错误值最初来自模型、RAG 还是 Skill。源码显示 Skill 注入发生在首次构造之前，所以不能把所有构造失败直接归因于模型。此次未加载论文专用 Skill 内容来寻找答案。

`plan/param_domains.py:83` 还保留未被其他位置引用的 `_SCALE_METHOD_DOMAIN`，其中有 `pareto → autoscale` 的旧映射。当前实际生效的是工具独立定义。该旧定义不是本次运行根因，本修复不启用它，也不顺带清理无关死代码。

## 3. 边界与不变量

本方案遵循 `docs/adr/ADR-0002-unified-repository-agent-boundaries.md` 的共享规划与薄入口边界，以及 `docs/adr/ADR-0004-external-paper-reproduction-benchmarks.md` 的通用核心约束。

1. 成功返回值仍为 `PlanDocument`；CLI/Web 不新增必填输入，科学问题不需要写工具名和参数。
2. `PlanStep` 的参数归属和值域拒绝行为保留，直接构造非法 `PlanDocument` 的既有测试继续成立。
3. 正式执行仍需通过 `_prepare_candidate`、MCP 与数据产物契约检查；schema 通过不等于可以执行。
4. 每次模型修订都保留原始用户目标、原始数据描述、真实输入约束和当前阶段证据。程序诊断不能记录成用户意见。
5. 不增加论文路径、预期差异物、目标数量、目标分组或目标统计值；盲测知识隔离属于另一个任务，此修复不自动开启或声称完成隔离。
6. 不重构统计算法、不新增 mixOmics Pareto 能力、不升级 Pydantic/模型 SDK、不改密钥或 `.env`。

## 4. 方案选择

| 候选做法 | 是否采用 | 原因 |
|---|---|---|
| 在 CLI 捕获异常后只打印友好文案 | 仅作为终态呈现的一部分 | 能避免 traceback，但不能修订候选 |
| 重启整个 `generate()`，直到成功 | 不采用 | 重复检索、匹配与上下文构建；缺少针对错误的反馈，调用成本不清楚 |
| 删除 schema 校验或绕过 Pydantic 构造 | 不采用 | 将非法配置推迟到执行期，破坏已有拒绝契约 |
| 将拼写错误加入永久别名，或把 Pareto 替换为 autoscale | 不采用 | 前者只能处理一个拼写，后者改变科学方法 |
| 新建宽松 Draft 模型并重构整个编译器 | 不采用 | 当前无需第二套计划类型；共享响应边界足以完成修复 |
| 扩展现有 JSON 响应循环，校验失败反馈给模型 | 采用 | 复用模型传输、现有 schema 和后续工具检查，改动集中且能覆盖 CLI/Web |

## 5. 详细设计

### 5.1 统一处理一个模型响应请求

在 `plan/planner.py` 保留 `_chat_json` 原有调用和返回字典的兼容性，增加仅供计划生成使用的可选候选校验回调及阶段标识；提供内部 `_chat_plan` 包装，使计划调用方拿到经过校验的 `PlanDocument`。回调只处理本轮候选，不递归调用模型。

实施接口可以沿用以下形状，名字可按现有风格调整，职责不可合并错位：

```text
_chat_json(prompt, system_prompt=None,
           validate_candidate=None, phase="json") -> dict

_chat_plan(prompt, phase, prepare_candidate) -> PlanDocument
```

`_chat_json` 每次取到模型文本后：

1. 解析 JSON；失败属于 `json_parse`。
2. 有计划回调时，检查基础容器形状，再运行现有 `_sanitize_plan_dict`、程序持有字段恢复和严格模型校验；失败属于 `plan_schema`。
3. 本轮合法则返回；非法则收集错误，在下一次请求中附上失败候选和精确诊断。
4. 耗尽预算则抛出受控异常，保留最后一个可解析的候选及最后错误；不生成空计划或默认计划。

浅层形状检查只保护清洗器马上要访问的结构，例如 `steps` 必须为列表且元素为对象；避免结构错误先变成 `AttributeError` 而逃出恢复路径。不要用捕获所有 `Exception` 的方式吞掉程序缺陷。旧清洗器的其他策略不做顺手重写。

`_completion` 注入传输和 SDK 传输应共享同一段响应解析/校验逻辑，不各自复制一套。图形需求提取等普通 `_chat_json` 调用不启用计划校验，不能拿 `PlanDocument` 校验非计划 JSON。

### 5.2 重试次数与成本

- 一个逻辑模型请求最多接收并检查 **3 个候选响应：首次 + 最多 2 次修订**。JSON 解析与 schema 错误共享这 3 次，不嵌套成 3 × 3。
- 首次即合法时，不增加模型调用。
- 原有外层 `max_rounds=3` 保留，处理已经形成合法文档后的工具、stage、数据类型与产物契约失败。响应校验次数耗尽的异常直接向上传播，外层不能再重新启动整套生成。
- 所以不能宣称完整规划最多只调用 3 次：只计算“初稿 + 最多 3 次外层契约修订”的响应接收，上限是 12 个候选；方法缺口审阅和证据修订是现有的独立请求，分别受自身 3 次预算约束。
- `response_format` 不兼容后的兼容请求与 SDK 的传输重试不是候选修订；实际 HTTP 请求数可能更多。保留既有传输策略，不把网络/认证/超时错误加入 schema 修订循环。
- 文案区分“尝试 3 次”和“重试 2 次”，消除当前将首次也称为重试的歧义。

### 5.3 给模型的错误反馈

反馈保留原始 prompt，增加：失败阶段、上次完整候选 JSON、所有可定位的校验错误、相关工具的注册能力与参数值域。要求输出修订后的完整 JSON，并保留未涉及的科学目标、必需分析范围和来源边界。

基础错误位置来自 Pydantic 的结构化 `errors()`，例如 `loc=["steps", 3]`；通过候选的实际 `step_number` 展示步骤号。不能解析中文报错字符串来猜字段路径，也不能固定把数组索引当步骤号。模型级校验只能定位到步骤时就如实保留步骤级位置，不编造更精细定位。

本次两项反馈应至少表达：

```text
步骤 1：参数键 convert_raw_to_mzconvert 不属于该步 tools。
该步已选择 convert_raw_to_mzml_msconvert；请核对并修订参数归属。

步骤 4：statistical_analysis_mixomics 的 scale_method=pareto 不受支持。
该工具允许 autoscale/none；其他工具的取值不能套用到它。
请依据用户约束与科学目标重新选择合法工具/参数组合，并说明方法变更依据。
```

不自动迁移未知参数键，不进行编辑距离猜测。若模型改名，仍须重新通过 schema 和后续注册工具检查。合法别名如 `POS` 的现有接纳与显式归一化继续由原路径负责。

如果用户明确要求某项方法，自动修订不得将它改写为用户同意替代。未能在真实能力下满足要求时保留明确限制并停止相关执行，不能通过删掉请求绕过约束。

### 5.4 区分模型候选错误与确定性处理错误

同一候选应在两个边界接受检查：

1. 清洗并恢复程序约束后、Skill/工具后处理前：失败是模型候选不合法，进入响应修订。
2. 应用本阶段既有 Skill 注入、工具修正或流程补全后：重新检查最终候选；若前一边界合法而此处失败，标记 `origin=postprocess`。

第二种情况不向模型重复发送同样请求，因为确定性注入可能反复覆盖它的修订。返回包含处理阶段、相关 Skill 标识（若有）和失败候选的受控错误。原始合法候选与输入计划须保持不变，以便诊断；不能偷偷返回旧计划并声称后处理成功。

据此调整 `_apply_skill_postprocess` 对最终模型校验失败的吞错，以及 `generate()`/`revise()` 中注入后构造的位置。可选模块不存在时原有降级策略不在此次重写范围；实际处理过程中出现的程序错误也不能伪装成 LLM 校验失败。实现时先用合成注入证明边界，不读取或改造论文 Skill。

### 5.5 覆盖入口与状态更新顺序

| 入口 | 模型响应阶段 | 程序负责保留的内容 |
|---|---|---|
| `generate()` 初稿 | `initial` | 原始 goal、数据事实、独立提取的 figure requirements、程序选中的 Skill |
| 方法缺口审阅 | `method_review` | 当前方法要求及来源、已有候选、已选 Skill 与未满足条件 |
| 文献证据修订 | `evidence_revision` | 当前候选、检索证据、图形需求和工具能力 |
| `revise(origin="user")` | `user_revision` | 原始目标、真实本次用户意见、既有来源与执行变更 |
| `revise(origin="validation")` | `contract_revision` | 程序校验反馈；不登记为用户意见 |

所有上述响应通过共享路径；Skill 后处理后的构造单独走 5.4 的第二道检查，不再发起独立模型重试。

候选在被接受之前使用独立副本。重试不能重复追加用户意见、selection basis 或改变 `_figure_requirements`。程序持有的 `applied_skill`、`input_provenance` 和已有执行变更只能由程序恢复，不能采信模型自报。不要将规划期修订写成已经发生的业务执行变更。

### 5.6 受控异常与 CLI/Web 呈现

复用 `plan.validate_tools.PlanConstraintError` 的 `violations/candidate` 形状，增加有默认值的阶段、来源和尝试次数元数据；保留现有构造调用和异常类型兼容。Planner 仅在抛错处局部导入，避免在模块初始化时引入循环依赖。不另建一套异常框架。

错误记录沿用 `step/status/tool/note`，附可序列化的 `path/type` 等诊断信息。不能直接序列化包含 `ValueError` 对象的 Pydantic `ctx`；终端摘要也不打印整个输入数据、凭证或请求头。

CLI 要求：

- 初稿、交互复审和最终编译边界都捕获对应受控错误。
- 区分“JSON 无法解析”“计划字段/参数不合法”“程序后处理产生无效计划”“工具或数据契约不满足”；不再统称 JSON 解析失败。
- 响应耗尽时退出码为 2；输出阶段、实际次数、步骤与原因。失败候选明确标记“仅诊断，未执行”。
- 不调用 `ActAgent`，不保存为正式执行计划，不将失败反馈写入成功会话记忆。
- 进入最终编译后的确定性错误也应被呈现；不能当作模型错误再消耗新一轮 LLM 调用。

Web 要求：

- `run_massomics_planning()` 使用共享恢复路径；成功时才映射可执行 tasks。
- 耗尽或后处理失败沿用现有 `MassOmicsPlannerError` 包装。共享异常消息应提供阶段、次数和具体原因；现有 `raise ... from exc` 保留底层异常，不为这次修复新增 Web 错误协议。
- 适配器测试证明失败时没有返回 tasks 或成功计划；它不证明流式 runner 一定停止，因为 runner 当前会明确提示并回退本地规划。
- 保留 `agent_runner.py` 的现有回退和取消策略。禁用该回退是独立的产品行为选择，不是解决本次 CLI 故障的前提。本轮不修改该文件，也不声称整个 Web 分析在共享规划失败后一定不执行。

失败诊断优先复用异常候选和现有终端/Web 事件。此次不增加自动保存每次 prompt/response 的持久日志系统，也不为了诊断提前创建正式运行目录。修复测试的 stdout/stderr 和断言是执行证据。

## 6. 改动清单

| 文件 | 计划改动 | 不应扩展的范围 |
|---|---|---|
| `plan/planner.py` | 共享解析/候选校验循环；接入全部模型计划响应；保持来源与状态；区分注入后失败 | 不重写检索、Skill 匹配或科学流程选择 |
| `plan/validate_tools.py` | 扩展现有异常诊断；后处理非法候选不吞错；保证响应耗尽不会进入新的外层重试 | 不放宽工具与数据产物契约 |
| `agent_a.py` | 初稿、复审和最终计划边界的分类错误呈现与退出 | 不改变正常 A→B→C 路由与输出目录规则 |
| `web_frontend/backend/agent_a/massomics_planner.py` | 作为共享调用方进行回归验证，原则上无需修改 | 不更换 Web 模型传输或错误包装协议 |
| `tests/test_planner_json.py`、`tests/test_planner_catalog_constraints.py` | 单响应预算、真实生成路径、错误反馈与拒绝回归 | 不将真实 Planner.generate 替换成预制合法 PlanDocument 来证明恢复 |
| `tests/test_rag_grounding_contract.py` | 合成证据修订、Web 共享路径和来源保持 | 不依赖真实论文、索引或网络 |
| `tests/test_planner_validation_recovery.py`（新增） | CLI 边界、后处理失败、停止执行等专门回归 | 不启动真实 B/C 或真实 R/Docker |
| `docs/README.md`、本文件 | 登记方案与后续真实验证状态 | 不修改其他历史交付结论 |

预计主体为 3 个业务文件与对应测试；若现有 fixture 可复用，优先扩展，避免为了矩阵行数创建大量镜像测试。`plan/schema.py`、参数值域表、统计工具实现与 Web 后端回退策略原则上不需要修改。

## 7. 验收矩阵

所有用例使用合成计划、合成元数据、临时工作目录和固定模型响应序列。保留真实 JSON 解析、清洗、schema 和调用链；只替换模型传输、外部检索/数据探测及不属于证明边界的执行副作用。

| ID | 刺激与最小证明边界 | 必须观察到的结果 |
|---|---|---|
| AC1 | 真实 `Planner.generate` 首次返回本次两种错误，第二次返回合法完整候选 | 第二次 prompt 同时含两项原因与原目标；返回有效文档；错误未进入执行 |
| AC2 | 初次 JSON 语法错、第二次 schema 错、第三次合法；另测三次均失败及 steps 容器形状非法 | 合计仅 3 个候选；失败场景有次数/阶段/最后候选，第四次传输不发生；容器错误不逃逸为 AttributeError |
| AC3 | 首次候选已合法 | 仅请求一次；业务字段、参数与来源不被额外更改 |
| AC4 | 方法缺口审阅、证据修订、用户修改、程序修订分别先错后对，采用参数化入口测试 | 各阶段都恢复；原目标/图形需求/来源保留；程序反馈不变成用户要求 |
| AC5 | mixOmics+pareto 持续返回，或工具参数键持续不一致 | 不静默换缩放、不丢弃参数；有限次数后受控失败 |
| AC6 | 合法 SIMCA/ropls+pareto 与现有 POS 合法别名 | 前者保留 pareto，后者按已有后续归一化生效；不误报或变成 autoscale |
| AC7 | 前置候选合法，合成 Skill/后处理注入使其非法 | 标记 postprocess；不反复请求模型；不吞掉失败；原输入计划未被修改 |
| AC8 | schema 合法但工具名未知/数据类型或 MGF 依赖错误 | 仍进入现有契约修订或受控失败，不能只凭 schema 成功发给 B |
| AC9 | CLI 初稿、用户复审、最终处理失败；成功恢复另测 | 失败退出 2、分类文案正确、B/C/正式计划保存/成功记忆均未发生；恢复时才能进入后续审查 |
| AC10 | 真实 Web 适配器收到错误再正确的模型响应，另测持续错误直至耗尽 | 共享路径恢复；失败时以 MassOmicsPlannerError 保留明确原因，tasks 映射不发生；不以外层本地回退证明恢复 |
| AC11 | 模型传输认证/网络错误或准备回调的程序异常 | 不误记为 JSON/schema 失败，不启动候选修订循环掩盖原因 |
| AC12 | 非计划用途调用 `_chat_json`，以及 SDK 不支持 response_format | 非计划字典正常返回，原兼容分支保留；候选次数与 HTTP 尝试不混为一谈 |

AC1/AC2 是原故障的直接回归；AC4/AC7/AC9/AC10 是本轮发现的同根因边界。已有严格拒绝测试、缩放语义测试必须保留，不能改断言让非法值变成合法。

## 8. 实施顺序与验证命令

### P1：证明并修复响应边界（AC1、AC2、AC3、AC5、AC6、AC11、AC12）

1. 添加能穿过真实生成路径的回归测试，先证明当前代码在首个非法候选处失败。
2. 扩展 `_chat_json` 并增加计划包装，完成单次请求的统一预算、结构化错误反馈和受控异常。
3. 运行针对性测试，确认成功候选仍保持工具参数语义。

### P2：覆盖修订阶段及确定性处理（AC4、AC7、AC8）

1. 接入方法审阅、证据修订、两种 revise 来源；候选状态在接受后再提交。
2. 区分模型与后处理错误；补齐不吞错和原候选不被修改的断言。
3. 跑已有类型修复、参数值域、来源与证据相关回归。

### P3：完成 CLI 退出与 Web 共享调用验证（AC9、AC10）

1. 补齐 CLI 复审与最终处理异常边界。
2. 验证 Web 通过现有适配器获得共享修复结果，耗尽错误保留诊断。
3. 通过 CLI 入口行为测试证明失败未触发后续执行，通过 Web 适配器测试证明失败没有返回可执行 tasks。无需启动真实服务或全量 LC-MS 计算。

运行目录统一为 `/data3/luxiang/MOA_complete`。下列是实施阶段拟运行命令，不是本轮已执行的证据：

```bash
/home/luxiang/anaconda/envs/MOA_test/bin/python temporary_script/validation/run_offline.py \
  tests/test_planner_validation_recovery.py \
  tests/test_planner_json.py \
  tests/test_planner_catalog_constraints.py \
  tests/test_planning_type_repair.py \
  tests/test_param_domains.py \
  tests/test_rag_grounding_contract.py \
  -m 'not integration' --tb=short
```

该解释器是 traceback 所用环境；已确认文件存在，但本轮没有导入包验证依赖可用。`run_offline.py` 是已检查的项目现有入口，会追加已有补充依赖、阻断网络/真实运行目录及外部进程，并为每次测试创建全新临时目录。它不代表干净环境安装通过。新增测试必须以临时知识库和注册表依赖边界适配它，不能放宽隔离以读取真实数据。

定向检查后执行项目约定的非 integration 回归，并分别报告改动相关失败与无关基线失败：

```bash
/home/luxiang/anaconda/envs/MOA_test/bin/python temporary_script/validation/run_offline.py \
  -m 'not integration' --tb=short
```

若整轮暴露既有隔离/环境限制，记录具体阻塞，不以放宽权限、改变阈值或无限重试换取通过。对本轮修改的 Python 文件按 `pyproject.toml` 运行 Ruff/mypy；缺少相应依赖则先报告，不擅自升级共享环境。历史测试报告不能当作当前结果。

按工作区规则，实际测试执行优先由 external-agents 的 DeepSeek 固定 testProfile 执行并监控。实施时登记已核实的 cwd、上述解释器与命令、允许输出 `temporary_script/validation/`、定向超时 300 秒/整轮 900 秒、stdout/stderr 与退出码收集要求。登记与委派属于后续实施准备，本轮未调用外部后端、未创建测试 profile。

测试失败不等于执行子 Agent 质量失败。主 Agent 核查首个有意义的错误；运行中断产生的本轮产物按工作区规则，在定位后仅将明确属于该次运行的产物移入 `/data2/luxiang/trash/<时间戳>/`，不物理删除、不触及输入或历史结果。迁移前保留必要诊断并遵守具体范围确认要求。

## 9. 验证边界与完成条件

- 必需证明范围为 L1 响应/schema 回归，加 L2 真实 Planner→CLI/Web 调用衔接；mock 模型传输是为了稳定重现本次错误，不应 mock 被测生成函数本身。
- 真实模型调用只能补充“该模型本轮能生成计划”，不能替代固定错误响应回归。RAW→A→B→C 全流程不是此局部修复的必需证明，本方案不自动安排它。
- Web 验证止于共享规划适配边界，不声称覆盖整个流式 runner；已有后端回退行为继续存在。
- 必需验收项全部通过，且非法候选不能到达 B，才能声称本问题修复；环境阻塞项必须明确标为未验证。
- 最终交付应包含实际变更摘要、执行命令/环境、测试结果与日志位置、未验证边界；更新本文件状态，不自动 commit/push。

## 10. 当前交付状态

已实施共享响应恢复、CLI受控退出和后处理状态保护。原定向225项通过，Web边界2项通过；
整轮暴露的9项旧测试桩兼容问题已调整到模型传输层，原断言保留，相关模块47项通过。
整轮复测为3182passed/13failed/5errors；剩余项分类记录在本任务temporary_script目录，
未宣称全仓检查通过。

首次真实main运行在kNN失败：`presence_filter=0.5`不符合布尔签名。已补充注册表驱动的
布尔类型检查、规划器布尔提示，并禁止此类错误在清洗中默认替值；274项定向回归通过。
失败业务目录已按要求移入trash，保留失败摘要与完整插件日志。随后启动两次相同输入的
独立main进程，尚未取得最终全流程成功证据。详见
`temporary_script/planner_recovery_20260924/README.md`。

### 全流程追加修复与证据

- 合法零谱库匹配被默认非空行数误判：新增真实CSV表头与模式文件证据检查，显式非空及工具错误仍拒绝。
- 未点名矩阵质检误选审计CSV：复用正式特征表角色解析，真实矩阵NA仍失败；170项相关回归通过。
- 规划默认追加缺映射依据的通路富集：展示既有工具输入字段/说明，按当前科学问题选择可选分析，不改用户输入。
- C热图误选raw矩阵、HCA不识别mixOmics R行名：明确统计输入矩阵来源，保留校正/插补优先级与严格ID检查。
  137项回归通过；真实失败数据的两图/MD/PDF/科研图册复验Cok，主Agent目视核对。
- 分组映射被写成列名/数组及PCA scope=all：补语义提示、精确修订反馈与真实范围枚举，214项回归通过。
- XCMS默认glob大小写变体未转为Rregex：统一已支持默认模式的大小写写法，自定义regex保持；26项回归通过。
- 新契约使两组旧测试的通用result.csv夹具不再代表真实矩阵，改为正式文件名/字段，原断言保留，144项回归通过。

上述修复均由实际全流程错误或当前失败候选支持；测试执行与业务成功分别记录。
当前G已完整成功：8/8工具成功、Cok、3图完成、报告/科研图册齐全，退出0；I已进入XCMS。
尚未宣称双次全流程验收完成。主Agent已直接核对G产物和日志，字体状态图标缺失的warning
属于非致命告警，不宣称零warning。G零谱库命中和零网络边已在报告披露，不等于论文复现成功。

### 最终交付（2026-09-24）

I因置换图缺生产数据未通过；新增A/C共享置换需求识别与生产参数检查后，J完整成功：
7/7工具成功、Cok、5图完成（含200次真实置换）、报告19页、图册6页、退出0。
G报告14页/图册4页，G/J独立产物核验均pass。用户要求的两次完整main成功已完成。
最终结果、变更、回归与盲测/科学结果边界见
`temporary_script/planner_recovery_20260924/ACCEPTANCE.md`，逐文件hash/PDF页数见
`temporary_script/planner_recovery_20260924/verification/two_runs.json`。
