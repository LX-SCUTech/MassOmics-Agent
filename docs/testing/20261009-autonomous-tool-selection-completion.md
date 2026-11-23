# 自主工具选择与知识边界代码收尾

日期：2026-10-09。已完成本轮获授权的代码实施及定向验收。完整 RAW→A→B→C 与运行后论文查验未获新增运行授权，本轮未执行。

## 阶段状态

| 阶段 | 完成与证据 |
|---|---|
| P1 去默认路由及结构化决策 | 语义编译器没有阶段默认工具或 mixOmics 首项回退；多候选交 A；新计划执行前核查决策、参数、MCP 与 backend；冲突/stale 不被刷新掩盖；旧计划读取兼容。相关编译、adapter、planner 回归通过 |
| P2 知识边界 | RAG/Skill/template/direct retrieval 统一核验 source_path+正文 SHA256，未知/混合/应用 fail closed；DOI 不单独决定应用性；自声明标签/错标核验不能让明确应用内容入场；首批9条新索引及通用决策 Skill 保留。真实索引准入审计通过 |
| P3 两阶段事实与候选 | 规划前 CV/metadata 事实；缺 Role 不默认当样本；空文件名/厂商目录扩展名不产生平台事实。运行能力观测：二进制、Rscript/包说明、Python依赖、MZmine用户路径；缺依赖候选在新计划 adapter 进入 B 前拒绝。未知运行条件明确 unknown，不伪称已运行 |
| P4 有限试处理 | 最多2候选各1次、默认总1800秒、预算改变必须事前记录；代表性metadata子集、重复Sample/路径越界拒绝；trial输出独立、不会发布正式统计输入。11类质量事实观察模块已接执行记录，缺列/角色/样本不足 unavailable。独立工具进程组在预算超时/取消后 TERM/KILL 候选及后代，含忽略TERM后代的真实受控回归通过；A事后选择记selected_output_tool但仍不绑定子集为正式输入 |
| P5 商业替代 | 本地 SIMCA 方法对应/参数/验证/差异与 commercial_software=false；实际 R/ropls 或 Python近似 backend 记录，不冒充商业SIMCA。旧论文式默认值断言已迁移合法通用契约，明确指定4/200/1.2等参数能力测试仍保留。P5-T2 按计划作为将来真实运行完成后的论文查验，不启动新比较器 |

既有文件及10月8日修改作用见 [此前逐文件报告](20261008-autonomous-tool-selection-implementation.md)。以下是本轮补齐的实际文件：

| 文件 | 本轮作用 |
|---|---|
| `plan/runtime_capabilities.py`、`tests/test_autonomous_runtime_capabilities.py` | 不带科学分数的运行能力观察，缺依赖不可执行、Docker二进制不证明厂商reader，MZmine用户路径和显式launcher；新计划adapter硬拒绝测试 |
| `plan/trial_quality.py`、`tests/test_autonomous_trial_quality.py` | 当前候选产物的11类observed/unavailable事实：显式峰形/峰宽/RT/噪声列、矩阵缺失和强度、>=3QC重复性、blank比值、成功MS2链接、真实库加载audit。库匹配标签不能证明资源可用，不产生工具排序 |
| `src/trial_process.py`、`tests/test_trial_process_cancellation.py` | 使用公开MCP注册表同名工具及签名校验，但在隔离进程组执行；实际候选取消会终止后代，stdout只保留工具结果JSON |
| `src/executor.py` | 接入质量事实、剩余预算、可选取消钩子、默认trial隔离调用和缺依赖阻断；用子集metadata计算质量 |
| `src/agent.py` | 注入session的另一入口同样把trial送入隔离工具进程，防止其绕开默认execute_plan取消边界 |
| `src/massomics_adapter.py` | 新计划一致性验证后，已观测unavailable依赖进入B之前拒绝；unknown不被当科学劣势或假成功 |
| `plan/trial.py`、`tests/test_autonomous_trial.py` | 子集重复身份/安全路径/越界预检、quality wrapper、A事后选择状态记录；selected仍formal_input_binding=false |
| `plan/planner.py` | 给A实际运行能力事实；无kb的目录上下文健壮性；replan记录事后trial选择，严格MCP计划核验 |
| `plan/planner_postprocess.py`、`plan/type_repair.py` | 硬依赖筛选并保留不确定性；唯一硬路线才修复；工具变化明确stale，不按Skill顺序路由 |
| `plan/source_review.py`、`tests/test_autonomous_knowledge_boundary.py` | 明确应用/混合正文或标签不因错标approved而通过 |
| `plan/retrieval.py` | 分类时DOI只是身份；准入继续必须可信来源核验 |
| `plan/inspect_data.py`、`plan/diagnostic.py`、`tests/test_autonomous_diagnostics.py` | 关闭残留的文件名平台推测及缺Role默认；缺事实unavailable |
| `tests/test_semantic_intent_compiler.py`、`tests/test_generic_knowledge_policy.py`、`tests/test_ropls_plsda.py` | 迁移过时默认路由/标签准入/论文式默认值测试，改为显式软件或trusted manifest；未加skip/xfail |
| `tests/test_planning_type_repair.py`、`tests/test_scientific_staged_execution.py` | Skill多可行路线必须unresolved；模拟A提供新计划必需的真实决策记录，保留缺失处理修复回归 |
| `temporary_script/autonomous_selection_20261009/README.md`及交付patch、`temporary_script/README.md` | 本轮子任务patch验收用途与目录说明 |
| 本报告、证据JSON、原实施报告、设计/计划/README导航 | 当前实施和验收状态，原历史证据保留 |

## 检查与日志

解释器统一 `/home/luxiang/anaconda/envs/MOA_test/bin/python3.10`；cwd `/data3/luxiang/MOA_complete`。
固定testProfile设置 `PYTHONDONTWRITEBYTECODE=1`、`MPLBACKEND=Agg`、`TMPDIR={artifactDir}`，根conftest阻止`.env`访问。命令及日志均有实际机器记录，见 [完整argv/退出码/stdout/stderr/产物JSON](20261009-autonomous-tool-selection-evidence.json)。

测试共用后缀：`-q -o addopts= --import-mode=importlib --tb=short -p no:cacheprovider`；受影响合同大集额外 `-m 'not integration'`。以下计数有重叠，不能相加声称独立总数。

| 固定命令范围 | 结果 | 退出码 |
|---|---|---|
| `-m pytest tests/test_autonomous_trial_quality.py tests/test_autonomous_runtime_capabilities.py tests/test_trial_process_cancellation.py tests/test_autonomous_trial.py tests/test_executor.py tests/test_massomics_adapter.py` | 72通过 | 0 |
| 迁移三组旧测试 + 新质量/能力/取消/决策/知识/真实索引/staged合同 | 157通过，2 integration未选中 | 0 |
| 上述 + existing planning_type_repair/planner_validation/catalog/json/adapter/executor/diagnostic/MCP stdio/corpus/retrieval/build/inspect_data | 初次405通过4失败；根因修复后409通过；边界最后增强后411通过，2 integration未选中 | 最终0 |
| `-m pytest tests/test_autonomous_diagnostics.py tests/test_inspect_data.py tests/test_scientific_diagnostic.py tests/test_autonomous_runtime_capabilities.py tests/test_autonomous_trial.py tests/test_autonomous_trial_quality.py tests/test_scientific_staged_execution.py tests/test_mcp_stdio_isolation.py` | 最后新增adapter缺依赖测试后65通过 | 0 |

- [411项最终合同 stdout](/data3/luxiang/Codex_subAgent_Tool/codex-external-agents/temporary_script/runs/workers/2026-10-09/20261009_095452_UTC8_deepseek_65fedcef-3818-4570-ad99-1e7a2af9b29f/runs/2fb72687-2044-49c9-988b-270e4814e44e/test-artifacts/stdout.log)
- [最后65项数据/依赖 stdout](/data3/luxiang/Codex_subAgent_Tool/codex-external-agents/temporary_script/runs/workers/2026-10-09/20261009_100217_UTC8_deepseek_687c52e3-dd87-4769-96cd-847e1b4db475/runs/2f7fe1fc-5e8f-440d-9cb6-6591624233c9/test-artifacts/stdout.log)
- [最后stderr](/data3/luxiang/Codex_subAgent_Tool/codex-external-agents/temporary_script/runs/workers/2026-10-09/20261009_100217_UTC8_deepseek_687c52e3-dd87-4769-96cd-847e1b4db475/runs/2f7fe1fc-5e8f-440d-9cb6-6591624233c9/test-artifacts/stderr.log)

68个告警来自已有Chroma旧embedding接口弃用，不是新科学约束失败。静态compileall退出码0。

## 已解决与保留限制

- 10月8日ropls基线失败已通过迁移默认合同解决：公开实现默认1/100/1.0，明确传入论文式4/200/1.2仍可被验证；未把论文配方变成日常默认。
- 新增质量观察、硬依赖能力和真实取消边界已完成。任何尚未观测到的峰形/平台/依赖loadability或库访问条件仍unknown/unavailable；此为正确边界，不是用假值补“完成”。
- 本轮定向集无未解决失败/环境阻塞；不声称全仓所有测试或每个第三方后端已经实际运行通过。
- MZmine外部文档先前404、ropls在线页面403已隔离；本地adapter能力与官方包说明继续按原manifest范围使用。没有虚构来源审核。
- 未执行真实模型稳定性评测、商业SIMCA、真实LC-MS候选运行或完整RAW业务；科学结果、论文复现及所有真实后端运行质量仍未验证。运行后论文查验按用户原限制延后，不向MOA普通任务注入论文链。
- 没有剩余必须实施的核心代码项；缺测指标返回未知及运行后真实科学验收属于计划明确允许的边界。本轮没有删除文件、修改`.env`/密钥/CI、commit、push或公开发布。

## 子任务记录

遵循用户本轮要求先试DeepSeek。质量模块任务 `c4431c64-4075-4a05-af65-147081d48c28` 的第一次会话交付仅2个授权文件；主Agent核对sourceChanged/policyViolation、复制快照、审阅并运行固定测试后验收pass。主Agent后续修正了谱库资源口径和MS2成功状态过滤。
测试迁移任务 `867755f8-20bb-4d2c-9520-20c8a459fa67` 以max-tokens结束且changedFiles为空，记资源阻塞不记质量拒收；原生 `/root/migrate_tests_20261009` 接手3个测试文件。代理误运行系统pytest已报告，该证据无效，未用于最终验收；最终由主Agent指定的DeepSeek固定profile验证通过。
测试执行和被测程序结果分开：初次4个测试失败的执行汇报仍正确，不增加代理拒收计数；主Agent查明原因后才修复重测。所有会话日志保留，完成后关闭外部worker。
