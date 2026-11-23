# 论文方法对齐：执行计划

日期：2026-10-15；类型：fix。第0–2阶段实现及定向验证已完成；真实主入口追加验收单列。[交付证据](../../temporary_script/paper_aligned_preprocessing_20261015/ACCEPTANCE.md)。实施授权以用户在执行窗口的请求为准，不把文档状态字段当成额外审批口令。

治理：[设计](../design/20261015-paper-aligned-preprocessing-design.md)、[ADR](../adr/ADR-0007-explicit-matrix-preprocessing.md)。范围与数学语义以设计为准。

## 第0阶段：输入和证据固定

- P0-1：读取项目约束、第一阶段核查报告和与本次改动直接相关代码；确认其他窗口编辑，记录允许文件的起始摘要/指纹。不要把未跟踪现有文件当成可删内容。
- P0-2：在项目 `temporary_script/paper_aligned_preprocessing_20261015/` 放README、SOURCE_DECISIONS、PROGRESS、ACCEPTANCE。后续正式业务运行用现有时间戳run目录分配器，不自建outputspace一级别名。
- P0-3：核查第一篇0值、样本范围、独立峰身份、最小值参考样本和TIC分母。未决项逐条记录；通用实现继续，真实严格复现只在对应前提满足时进行。不得直接将0自动登记为instrument detected/missing。
- 验收：AC08的来源与限制已固定；逐项标明证据、未知及其影响，不用一份人工猜测配方当原文真值。

## 第1阶段：B的可选矩阵预处理能力

- P1-1：实现设计3.1的新入口、数学计算和审计；复用表/metadata/state读写，不复制完整KNN实现。源记录身份不改，最小值计算集合、TIC集合和排除原因可回查。
- P1-2：在MCP注册新入口，更新真实类别/能力/目录与值域；新输出经manifest和artifact bridge可读。函数已写但无调用链不算完成。
- P1-3：对数学样例、失败前提和旧默认编写必要测试。现有单元先复用，再加有价值断言。
- 文件责任：新 `src/tools/feature_matrix_preprocessing.py`；`src/mcp_server/server.py`、`src/tool_capabilities.py`、`src/tool_catalog.json`、`src/prompt.py`类别映射；状态/bridge/manifest仅在新合同确实需要时修改；`tests/`相应测试。旧KNN只在抽取必要公共小函数时改动，行为保持。
- 验收：AC01/03/04/05及AC06的消费前半段通过；没有隐式KNN、强度1000、QC30%、log2p1或自动去重。

## 第2阶段：A→B贯通与首轮交付

- P2-1：复用 `method_requirements`/`parameter_evidence`，使有明确方法对齐要求的计划覆盖已知步骤，缺能力或缺证据显式呈现；保留一般探索任务自主性。
- P2-2：更新 `plan/planner.py`、`plan/param_domains.py`、`plan/validate_tools.py`、类型图实际路径、`agent_b/preflight.py`、`agent_b/artifact_bridge.py`及装配处必要分支。引用适用性和实际参数必须可回读。
- P2-3：用确定性小计划证明过滤→填补→TIC→统计链，真实统计输入是新输出而非原表；log10/Pareto只执行一次。含缺失的正值不变量需依赖上游实际能力验证。
- P2-4：条件允许时仅对RP_POS做一次真实预处理检查，输出逐步审计，不强求1542、298或任何接近度。0值或身份仍未知时输出具体阻塞/条件分析标签，不能宣称严格复现。
- 验收：AC01–AC08逐条pass/fail/unverified；前提缺失不冒充已通过，不以此为理由停掉独立可做的实现/验证。
- 首轮结束：交付代码改动摘要、测试证据、输入限制、下一步；不自动启动第3–4阶段的大范围实验。

## 第3阶段：对应模型与组对（首轮之后）

依赖第2阶段。以外部证据生成模式/cohort/组对清单；实现并验证准确子集与有依据的合组。四组PLS、二组OPLS、PCA及样本层次聚类分开生成；未知聚类distance/linkage不补成作者原值。显式组对而非自动所有两两组合。逐个模式推进，禁止一次OPLS调用假装含PLS。验收AC09，真实R/backend及统计量须独立核对。

## 第4阶段：C的比较与差异归因（首轮之后）

依赖第3阶段与参考资产。复用 `agent_c/report_execution_facts.py`、`report_insights.py`、`report_builder.py`及外部评估入口，增加条件匹配状态和缺项报告。逐阶段比较记录/峰/代谢物及QC/模型，不覆盖原运行或作者结果。跨模式仅在映射和规则明确时聚合，保留冲突。验收AC10；不能人为调整阈值使数量接近。

## 验证命令与执行规则

cwd统一 `/data3/luxiang/MOA_complete`。当前可用Python路径 `/home/luxiang/anaconda/bin/python`，执行窗口先核对依赖；不要为此静默更换环境或安装依赖。

核心现有回归（先核对测试文件仍存在，再按变更选择，不默认全仓）：

```bash
/home/luxiang/anaconda/bin/python -m pytest -q -m 'not integration' tests/test_step6_missing_value_imputation.py tests/test_preprocessing_state_preconditions.py tests/test_lcms_preprocessing_method.py tests/test_matrix_normalization.py tests/test_matrix_normalization_wiring.py tests/test_ropls_matrix_controls.py tests/test_ropls_plsda.py
```

A/B接口回归（完成第2阶段后）：

```bash
/home/luxiang/anaconda/bin/python -m pytest -q -m 'not integration' tests/test_ms_planning_contracts.py tests/test_planner_capability_handoff.py tests/test_plan_validation.py tests/test_statistical_invocation_compilation.py tests/test_statistical_transform_preconditions.py
```

新增测试建议放 `tests/test_feature_matrix_preprocessing.py` 与 `tests/test_feature_matrix_preprocessing_wiring.py`；加入相应命令。最小数学样例应可手算，覆盖any_group、缺失解释、逐feature比例填补、TIC分母、身份与状态保持、0分母/无正值错误，及与旧默认的对照。

至少一个实际工具调用贯通注册→预检→bridge→统计输入；纯schema成功不代表端到端消费正确。真实R集成检查只在解释器、Rscript/ropls库路径和输入已核实后安排；skip、mock不能代替真实后端证据。主入口main及三模式全流程不属于首轮自动运行范围。

测试遵守当前AGENTS的DeepSeek→Claude→Codex执行优先级，先读external-agents orchestrate技能，通过固定testProfile登记明确cwd/命令/允许输出/超时，再派发并监控终态。缺profile先补齐，真实不可用才说明原因回退。测试红不算执行Agent质量失败，主Agent核查日志后决定修复/重测。失败脚本的本轮业务产物在原因明确后按约定移入trash，保留必要调度/日志证据。不得清理历史运行。

检查只按实际改动选ruff/格式/类型范围；通过后不无故重复或扩大。记录基线失败及环境阻塞，不弱化阈值或断言。禁止修改.env/密钥/CI、删除、commit/push或重写历史。

## 最终交付形态

1. 修改文件与行为、有效参数和兼容边界。
2. AC01–AC08的逐项证据、失败/未验证原因。
3. 实际测试命令、解释器、退出码、日志路径及测试摘要；真实科学运行另列。
4. 第一篇来源限制与已找到的第一处分歧；不把数学能力通过等同科学复现通过。
5. 若使用子Agent，记录任务ID、backend、会话/worker/run ID、验收及修正记录，主Agent独立核查产物。

## 第0–2阶段实施记录

实现入口为 `src/tools/feature_matrix_preprocessing.py`，MCP名`preprocess_feature_matrix`，复用现有`missing_value_imputation`阶段（以免新增冗余阶段），产物类型为`preprocessed_feature_table_directory`，可送入现有统计消费者。所有操作显式选择，旧KNN/内标/统计默认不变。实际signature来自MCP注册表。

计划所列 `/home/luxiang/anaconda/bin/python` 在本次机器上缺少fastmcp；改用已有`/home/luxiang/anaconda/envs/MOA_test/bin/python`，未安装依赖或修改环境。DeepSeek失败、Claude被禁用，已登记固定testProfile后按规则原生Codex回退执行。363项针对性回归通过；真实R/ropls两项通过（无skip/mock）。详见ACCEPTANCE及原始日志。

本次用户追加授权覆盖一次真实RP_POS主入口运行；不覆盖三个模式全部模型或第3–4阶段。科学来源限制见SOURCE_DECISIONS。

2026-10-15交付补记：第0–2阶段软件能力及单模式main A→B→C运行（20261015_121536_642613，exit0）已验证。原A method_requirements为空；显式参数证据与外部覆盖回读分别记录，不冒充自动论文证据落地。严格论文复现仍受源0值/峰身份/作者分母限制。完整逐项证据见任务ACCEPTANCE.md。
