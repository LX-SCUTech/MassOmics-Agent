# Stage A planning recovery：实施与验收证据

状态（2026-10-20 11:27）：真实全流程验收完成，①累计3次、②累计2次。最新pair8两版均完成A/B/C，修复后的报告方法事实无错误参数冲突。详见[最终验收与论文对比](../../temporary_script/stage_a_planning_recovery_20261019/FINAL_ACCEPTANCE.md)。下文保留历史逐轮证据。

用户要求与范围以 [设计](../design/20261019-stage-a-planning-recovery-design.md)、
[计划](../plans/20261019-fix-stage-a-planning-recovery.md) 和本轮两版原始输入为准。
排除控制角色后五组默认 1 次全组 PLS-DA + 10 次独立 OPLS-DA；模型提及不取消默认分析。
程序只共享真实能力、执行要求和错误反馈，未固定提峰工具或科学参数。

后续真实配对暴露的边界及相称修复：

- 预处理能力明确 `min_presence` 是存在率筛选、`min_fraction` 是缺失值正值参考乘数；
  无正值参考默认报错，`total_area` 要求归一化前测量值有限。A 决定操作和顺序，程序不补值或重排。
- 未落在当前步骤检索证据中的 `knowledge_refs` 继续拒绝，但反馈同时提供缺失 ID 和当前可用 ID。
- 图件反馈明确 `visualizations` 与 `figure_requirements` 各自实际的 `plot_config_hint` 均需一致；
  prose/reason 不改变默认分类方式，也不由程序自动选择方法。
- 阶段间重规划失败在原 run 保存异常、真实候选、prompt audit 和尝试记录，下游不继续执行。

相应原生定向证据为任务目录 `native_reg11_green` 至 `native_reg16`：
分别 152、29、45、44、63、24 项通过，均 exit0、stderr 空。
配对第 1–4 轮的失败诊断与退出状态见 `native_pair_1` 至 `native_pair_4`；
归属明确的业务产物已移入 trash，映射在 `cleanup.jsonl`，未将配对中断计为成功。

首个成功运行的只读再核对见 `comparison_v1_success1_recheck.json`：A 1+10、B 16/16、
C 7 图且无交付失败。论文图 `docs/references/_page_8_Figure_2.jpeg` 面板 D 直接核实
“200 permutations 4 components”；其 4 组模型与当前 5 个生物组模型须保留差异说明。

## 改动与定向证据

- 统计事实和校验共用 `default_statistical_workflow_facts`，取消按真实用户来源解析；
  覆盖顺序、组对、同源矩阵和独立输出保持严格。
- MZmine official/legacy 共享轻量条件事实；原工具检查保留委托，未改 XML/数值/默认算法。
- 统计/图件计划级错误进入完整修订，局部错误进入窄修订；每轮只有一个硬错误修订入口，
  末次修改仍获得最终审阅；最近候选 steps、结构化错误和有限尝试被记录。
- CLI 可控失败 exit2 保存诊断，`status=planning_failed, executed=false`；不保存成功计划、
  不写成功 memory、不启动 B/C。Web 异常原因链保留原阶段和结构化错误。

`MOA_test` 定向固定 profile：`task-1952c9a1-f31d-4fac-a30a-a276746ff4a6`。
run `1bef57d0-9b15-4223-8e2e-04fbef13180c`：**314 passed, 1 deselected in 14.70s**，
exitCode=0，stderr 为空。未选中项为标记 integration 的真实 MCP stdio 签名检查，未把它称作通过。
实际范围为计划列出的 9 模块，加新增恢复/能力测试及响应恢复、类型修订、Web、科学审阅、
运行契约一致性边界，共 17 个测试文件。首轮失败及修复事实见
[任务状态](../../temporary_script/stage_a_planning_recovery_20261019/TASK_STATE.md)。

完整 stdout：
`/data3/luxiang/Codex_subAgent_Tool/codex-external-agents/temporary_script/runs/workers/2026-10-19/20261019_172730_UTC8_deepseek_2e34851a-e73b-4ea1-8d42-3cb8eb1537dd/runs/1bef57d0-9b15-4223-8e2e-04fbef13180c/test-artifacts/stdout.log`。

检查中发现并修正两个旧合成夹具：main_repair 声明 RAW 目录却未创建采集文件；
MZmine 方法传递测试 mock 返回空输出却启用 MS2 导出。仅补合成输入/有效完整 MS1+配对 CSV/MGF，
未放宽生产预检或产物校验。失败轮次新产物已按归属移 trash，原日志保留，映射见
`temporary_script/stage_a_planning_recovery_20261019/cleanup.jsonl`。

语法导入由定向回归覆盖；`MOA_test` 与当前基础 Python 均无 Ruff/mypy，本轮未安装或升级环境，
未声称通过这两项静态工具。

## 真实流程

原样五项输入保存在本轮目录 `input_v1.txt`、`input_v2.txt`，均包含实际参考文件路径。
A-only 复用 CLI 输入准备和真实共享规划器，之后独立校验并停止；不是 mock LLM。
执行中的原始记录为该目录 `a_only_started.json`、`a_only_state.json`。

| 运行 | A | B | C/图表/报告 | 当前结论 |
|---|---|---|---|---|
| 真实 A-only，输入① | exit2：末次才暴露两图件契约错误 | 未启动 | 未启动 | 已诊断并修复早期反馈时机 |
| main.py 输入①，第2轮 | 通过，1PLS+10OPLS显式调用 | phase1通过；phase2十个OPLS失败 | 已生成7图/报告，但status=failed | exit3；定位并修复运行缺陷 |
| main.py 输入② | 未运行 | 未运行 | 未运行 | 尚未验收 |

软件退出码、全部必需模型是否完成，以及科学结论受现有数据支持的程度须分别核对。
没有活性、TPC/TFAA 或感官实测数据时，不得把参考文献中的相关性当作本任务的实测结果。

真实A-only终态：run `52aa2708-36e8-4a94-b702-a3c7d093aa23`，13条实际尝试、8次逻辑请求。
最终候选已覆盖1PLS+10OPLS，但语义失败提前返回使图件依赖延迟到末次决策审阅后。
修复为每轮在enriched候选独立执行原有图件依赖检查，与统计错误同时反馈；
原MCP终检、修订上限、最终复审保持。没有自动选择分类方法或篡改适用性。
补充回归：run `0bdb2d9d-cd0c-44f6-9795-1cc5261f1021`，
**315 passed, 1 deselected in 15.35s**，exit0、stderr空。
A-only失败诊断按约定移至 `/data3/luxiang/trash/20261019_181920_106561/20261019_181438_324670`，
原完整stdout/stderr在任务目录a_only_controller_state内保留。

## 真实B依赖缺陷与修复（19:49）

输入①第2轮run `079e9eff-5890-4dec-a7db-0ae16453b6d4`：A通过；
31/31RAW转换、MZmine4.7.30 official、59294MS1/2636配对MS2，填补后7140特征；
全组PLS成功，10个显式独立OPLS因R code21失败，FBMN与谱库匹配成功。
C生成7张图及Markdown/PDF/图册/ZIP，但清单正确标记upstream failed及status=failed；整次exit3。
错误原文被旧stderr优先逻辑遮蔽。原参数R复现证实两个依次暴露的执行缺陷：
1. R sd对完全相同小数给浮点残差，使常量在log/Pareto后整列NA；
2. 公开cv_folds默认3没有传到OPLS，实际原生crossvalI7超过每组对6样本。

修复只处理数学常量识别及真实参数传递：原始/变换后max>min检测、记录常量ID、
finite守卫；cv_folds原值传到crossvalI、记录native/effective，不自动降低；
同时保留stdout/stderr错误。工具/变换/缩放/置换数及科学阈值未改。
单组对真实R200置换与完整适配器均通过，审计effectiveCV3；
该组对置换pR2Y=.335,pQ2=.095，不证明模型显著，SciPy精度warning未抑制。
定向回归 `ada59772-4bc2-4046-a07c-81553fb6c07d`：381passed、16deselected in126.56s；
真实小数常量integration `56f76632-97ed-49e6-a44e-1cbccfa3e6e1`：1passed in8.47s。
真实完整OPLS适配器 `572463ce-9f99-4175-b9df-68ee4956e802` exit0，实际差异表/模型图/审计均生成。

失败main与两次失败根因复现产物已移至 `/data3/luxiang/trash/20261019_194428_730697/`，
完整stdout/stderr在插件原路径保留，映射见任务cleanup.jsonl。
修复后的两版main正在分别独立运行：
v1 `98fdc3cd-a2fa-4b13-8ab1-00c528fff221`；v2 `ba0b3493-b61b-4ab6-a3de-b02d92724912`。
最终完整成功次数仍为0，未把单组对或定向回归当作全流程成功。

## 第一次完整成功与输入②目录衔接修复

输入①run `98fdc3cd-a2fa-4b13-8ab1-00c528fff221`，产物
`outputspace/20261019_195720_717153`：A通过；B三个阶段completed、全组PLS+10独立OPLS均success，
FBMN与Cosine均成功。C清单status=ok、upstream_execution=completed，7图、0incomplete、
missing_required_formats/delivery_failures/upstream_failures均空。Markdown95KB/PDF1.35MB、
图册与ZIP真实存在，进程exit0，stderr无Traceback/R失败/工具错误/ERROR。
这是**第一次**完整成功，不以软件成功宣称模型显著。C仍如实列出部分缺视图的注释覆盖指标unavailable。

输入②run `ba0b3493-b61b-4ab6-a3de-b02d92724912`：A通过、转换/MZmine成功，
显式preprocess_feature_matrix把执行器预复制的唯一采集来源目录误当旧产物，phase1失败。
主Agent诊断后取消已进入超时的重规划等待，SIGTERM、exitnull、cleanupconfirmed；
未把它说成正常终态或worker质量失败。产物已移trash/20261019_202335_664260/20261019_195820_602166。
修复仅允许与声明上游字节一致的唯一acquisition_samples.csv，其余旧输出/provenance/冲突来源仍拒绝。
真实executor预复制→工具衔接、防覆盖、来源测试
`b1701ff1-3b55-4ca2-a8c9-92131fa3a730`：95passed、1deselected in6.20s，stderr空。
该工具未被成功输入①选择，①成功证据仍有效。
输入②原样重跑 `58a17a24-38cf-4790-b23b-5175418bc58d` 正在真实A，尚未验收；
最终成功数目前1，前文各阶段旧状态为当时证据。

## 输入②后续恢复验证（21:33，仍未最终验收）

- 第2轮 `58a17a24-38cf-4790-b23b-5175418bc58d` 在 A evidence_revision 遭遇 SDK APITimeoutError，
  原600秒请求及SDK重试耗尽，exit1，B/C未启动且没有新业务目录。
  修复 CLI 对 APIError 的诊断捕获，并在 _chat_json 记录 request_failed 后原样抛出；
  不把传输异常当成候选重试，不改超时或模型。4模块40passed in7.45s。
- 第3轮 `45e5e739-ccae-4946-a4c5-cdc18aa12744` exit2：三次完整修订仍使用组对示例，
  缺9个独立OPLS。原候选接受只查schema，覆盖错误留给外层才反馈。
  修复为validation修订在既有候选预算中调用同一严格统计校验，携最新完整候选反馈；
  不自动生成步骤、改变参数或增加预算。失败诊断已移trash，原日志保留。
- 扩展回归 `7fbb9716-bc4a-4da1-aac6-6ec8a1b1d45a`：382passed、1failed、16deselected；
  唯一失败为新增测试误断言内部类型名，实际中文反馈包含所有具体组对。
  测试改为检查真实组对反馈后，恢复4模块 `2c1cbbc1-f308-49a8-89ec-ed964528b0ac`
  **41passed in7.76s**。生产实现没有因此放宽校验。
- 第4轮 `3601c32f-2819-4f23-9f36-71c522dbd84d` 正在固定moa-main / MOA_test中
  使用原样input_v2执行；尚未完成，不能称为第二次全流程成功。

上述应用失败的worker执行/监控/证据交付均已独立验收pass；没有质量拒收或换后端绕过失败。

## 显式预处理R6测量域修复（22:01）

输入②第4轮A通过，16步完整覆盖；B转换31/31、MZmine official成功，
59,294 MS1/2,636配对MS2。显式预处理工具产出22,741特征×20样本，
父Agent逐行核查非有限强度0；R6却检查了537列中的可空电荷、峰宽、同位素描述。
修复仅使preprocess_feature_matrix主产物复用既有kNN的样本强度finite检查；
空值/Inf继续拒绝，不设置allow_missing，不改预处理/模型参数或阈值。
第4轮诊断后父Agent取消（SIGTERM/exitnull），不冒充正常终态；本轮产物和两次自动重试归档均移trash，日志保留。

六模块回归e57c5067-8cfe-43bd-860f-7a90561393b7实际exit0、全部通过，
stdout203个通过点（项目-q与命令-q叠加未打印最终计数行）、stderr空；
仅只读pytest可选缓存warning。此前09挂basetemp本身导致FileExistsError，
改挂父任务临时目录后成功；未修改验收阈值。
输入②第5轮13942025-03d7-4adc-a939-4c4520fcdf25正按原始五项输入从main.py重新验证。


## 2026-10-20最终补充

本会话接续完成pair7、pair8四个原始main运行；①连同既有首次累计3次，②累计2次。最新pair8两版A均1PLS+10OPLS，B均16/16且三个phase completed，C分别9/10图、0incomplete、无缺格式/上游/交付失败，MD/PDF/图册/ZIP/index及PNG/SVG均非空。不是只按exit0判定。

pair7报告发现跨工具计划参数误比和评分0.7截断，修复agent_c/plan_adapter.py与report_insights.py；新增四项回归，相关三个文件83项通过、stderr空，真实pair8报告conflicts均空。旧报告如实保留该缺陷，不在旧产物中手改结果。源数据、metadata、工具科学参数及模型默认覆盖要求未被程序更改。

失败定向夹具已诊断后移trash，映射在cleanup.jsonl；日志保留。完整逐轮ID、运行数值、论文可比性限制见最终验收文件。
