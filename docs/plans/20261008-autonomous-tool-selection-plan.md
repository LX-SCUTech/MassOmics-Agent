# Work Plan: MOA 自主工具选择与知识边界修复

Created Date: 2026-10-08
Type: feature
Review Scope: A 规划、RAG/Skills 来源边界、候选工具比较、诊断字段、选择记录、有限试处理及回归验证

## WorkPlan Review

- **Status**: prepared / implementation not started。
- 用户已确认讨论中的方案方向并要求记录详细计划。本轮只授权文档；其他窗口收到执行指令即可按本计划推进，不因未填模板 `approved` 再确认相同范围。新增红线操作或实质扩张另行按工作区规则处理。

## Governing Documents

- Design Doc: [docs/design/20261008-autonomous-tool-selection-design.md](../design/20261008-autonomous-tool-selection-design.md)
- Related evidence: [docs/design/20261008-blind-lcms-paper-aligned-reproduction-design.md](../design/20261008-blind-lcms-paper-aligned-reproduction-design.md)
- Tool catalog: `src/tool_catalog.json`
- Current blind-run evidence: `outputspace/20261008_115934_077532/`

## Implementation Scope

移除无条件软件默认偏好，建立可追溯的通用知识准入、两阶段数据诊断、基于硬约束和证据的候选比较、必要时的有限试处理，以及按步骤绑定并可程序核验的工具选择记录；保持 MOA 作为通用代谢组学专家，不把论文流程固化为默认路线。论文查验由 Codex 在运行冻结后直接完成，不新增独立评测端。

## Acceptance Vocabulary

- **allowed evidence**：工具文档、通用方法/算法说明、当前输入诊断、当前运行质量事实。
- **blocked evidence**：盲测中的目标论文、补充材料、论文结果、论文专项 Skill、历史复现配置和未核验混合条目。普通分析可使用相关应用论文但需说明适用性；显式复现可读取目标论文。
- **decision pass**：候选满足输入输出和运行硬条件，选择记录完整，最终工具与步骤一致。
- **trial stop**：达到候选数/运行数/时间预算后停止；输出选择及证据，或明确无法区分。
- **replacement declaration**：记录商业软件名称、实际 R/Python 后端、方法对应关系和差异。

## Implementation Phases

### Phase 1: Remove fixed preference and define decision contract

#### Tasks

- [ ] **P1-T1: 清点并移除无条件软件偏好**
  - **Source**: Design §2.1; §3; design verification 1
  - **Scope**: `plan/validate_tools.py` 中 `_DEFAULT_TOOLS`、`_STAT_TOOL_PREFERENCES` 及其调用；`plan/planner.py` 中“LC-MS 用 xcms/普通任务用 mixOmics”的路由措辞；`plan/inspect_data.py:recommend` 中 xcms_cli、OPLS 和自动通路建议。仅检查相关 Skill/模板，不扫描或清理全部历史资源。
  - **Depends on**: none
  - **Verification**: 静态搜索默认偏好只保留为合法参数或候选示例；合成计划可在多个可行工具中保留由 A 选择的工具。
  - **Primary failure**: 偏好表仍在确定性编译阶段偷偷选中 XCMS/mixOmics。
  - **Observable check**: 针对 `_stat_tools_and_parameters`、`choose_tool` 和 Planner prompt 的回归断言。

- [ ] **P1-T2: 增加结构化工具决策模型**
  - **Source**: Design §2.6; design verification 3
  - **Scope**: `plan/schema.py`、`plan/validate_tools.py`；在 `method_trace.tool_decisions` 中按 step_number 保存 candidates/selected/mcp/backend/data_facts/knowledge_refs/rejected_reasons/decision_reason/evidence_sufficiency/trial_evidence，字段名以共享模型统一为准。旧 `selection_basis` 保留为展示摘要，旧计划无新字段保持可读，新计划缺必需记录才受控失败。
  - **Depends on**: P1-T1
  - **Verification**: 合法决策可序列化和回读；最终工具、MCP 身份和步骤 tools 不一致时受控失败。
  - **Primary failure**: 只保留自然语言 `selection_basis`，再次出现理由与实际工具分叉。
  - **Observable check**: 合成 XCMS/MZmine 冲突计划被拒绝；自然语言列出被拒候选不被误报。

- [ ] **P1-T3: 工具替换后刷新决策记录**
  - **Source**: Design §2.6; `plan/type_repair.py`
  - **Scope**: `apply_tool_choice`、参数清洗和确定性后处理；替换工具后标记旧 decision stale 或要求重建，保留 transformation。
  - **Depends on**: P1-T2
  - **Verification**: 工具替换、参数归一化和 staged replan 均不会留下旧工具作为最终依据。

#### Phase Completion

- [ ] 默认偏好不再决定科学工具；结构化选择记录通过序列化、身份和一致性测试。

### Phase 2: Repair generic knowledge boundary across RAG and Skills

#### Tasks

- [ ] **P2-T1: 按条目/段落重分类知识来源**
  - **Source**: Design §2.3; `plan/corpus.py`; design verification 2
  - **Scope**: `classify_source_type`、semantic entry parsing、curated manifest metadata；支持 tool_reference/method_general/application_paper/reproduction_recipe/unknown/mixed，并保留来源路径、身份、指纹和适用范围。
  - **Depends on**: P1-T1
  - **Verification**: 合成同一文件内的通用工具段落与应用论文段落被分别分类；未知/混合段落有 quarantine 原因；通过核验的通用方法 DOI 保留，应用条目删去 DOI 或改名后仍不会获得资格。
  - **Primary failure**: 整个 `.txt` 继续按扩展名标为 tool_reference。

- [ ] **P2-T2: 贯穿 RAG、templates、Skills 和直接检索的准入策略**
  - **Source**: Design §2.2–§2.3; `plan/retrieval.py`; `plan/knowledge.py`
  - **Scope**: `generic_only` 的存储过滤、检索兼容性、SkillLibrary、模板加载和 direct retrieve；legacy 保持兼容但记录警告。
  - **Depends on**: P2-T1
  - **Verification**: 伪装为 tool_reference 的应用内容在 generic_only 下不能进入 prompt；合法 tool_reference/method_general 可以进入；知识策略审计列出实际来源。

- [ ] **P2-T3: 重写 Skills 为决策流程而非固定配方**
  - **Source**: Design §2.2; existing `skills/` and `plan/skill_loader.py`
  - **Scope**: 相关 LC-MS、统计、QC Skill；保留论文 Skill 供显式复现路径，普通 generic_only 不加载。
  - **Depends on**: P2-T2
  - **Verification**: Skill 只要求检查事实、比较候选和记录限制；没有目标论文时不注入论文专用参数。

- [ ] **P2-T4: 建立首批核验知识并发布新索引**
  - **Source**: Design §2.2–§2.3; `plan/build_curated_rag.py`
  - **Scope**: 优先整理 MSConvert、MZmine、XCMS、QC/缺失处理、PCA/PLS-DA、FBMN、谱库匹配的来源；保留单一权威正文，决策 Skills 引用来源。不覆盖旧索引。
  - **Depends on**: P2-T2, P2-T3
  - **Verification**: 每条可用来源有原文出处/版本、内容指纹、核验记录和适用范围；新索引 manifest 能追溯到核验正文。用进程环境变量显式选择新路径；不修改 `.env`。保留旧索引供已授权回退使用，但不能将旧污染索引作为盲测无提示 fallback。
  - **Blocked condition**: 找不到原始来源或缺方法事实时隔离该条并继续其它已核验工具；不要由 LLM 写出未经查证的官方参数。缺必要候选知识需说明其对选择的限制。

#### Phase Completion

- [ ] 来源分类与准入测试通过；一次提示词审计证明 generic_only 仅包含允许来源。

### Phase 3: Add evidence-driven diagnosis and candidate comparison

#### Tasks

- [ ] **P3-T1: 扩充规划前数据诊断字段**
  - **Source**: Design §2.4; `plan/inspect_data.py`; design verification 1
  - **Scope**: 采集模式、MS1/MS2、profile/centroid、离子模式、样本角色、重复数、批次/进样序；未知值明确 unavailable。
  - **Depends on**: P1-T2
  - **Verification**: 合成 RAW/mzML/metadata 输入生成字段并保留来源；文件名不能单独生成样本角色或仪器精度事实。

- [ ] **P3-T2: 扩充执行后质量诊断字段**
  - **Source**: Design §2.4; `plan/diagnostic.py`; existing staged replanning
  - **Scope**: 峰宽/RT 漂移、缺失率、QC RSD、blank 比例、对齐质量、MS2 配对率、谱库可用性；只读取已有产物或明确标记未观测。
  - **Depends on**: P3-T1
  - **Verification**: 诊断事实能进入 replan prompt；缺失事实不会被模型输入伪造为数值。

- [ ] **P3-T3: 改造 A 的候选比较提示和确定性筛选**
  - **Source**: Design §2.5; `plan/type_repair.py`; `plan/planner.py`
  - **Scope**: 先按硬契约筛选，再向 A 提供候选能力/限制/证据；保留 LLM 科学取舍；禁止任意分数和固定路由。
  - **Depends on**: P1-T2, P2-T2, P3-T1
  - **Verification**: 多个可行候选时输出结构化比较；不可行候选不能被 A 选中或发送到 B。

#### Phase Completion

- [ ] A 可以基于当前数据和允许证据比较候选；确定性层只负责能力边界。

### Phase 4: Implement bounded trial processing

#### Tasks

- [ ] **P4-T1: 定义试处理触发条件、候选数和预算**
  - **Source**: Design §2.5; design verification 4
  - **Scope**: PlanDocument/ActAgent 配置；首批仅 LC-MS 特征提取/前处理，按 Design §4.1 起点最多 2 候选×每候选1次、30分钟；启动前根据资源调整须记录。完成后状态 selected/unresolved/blocked/budget_exhausted/cancelled 均不得伪装成功。
  - **Depends on**: P3-T3
  - **Verification**: 预算耗尽产生 trial_stop；不会无限重跑或因论文接近度继续运行。

- [ ] **P4-T2: 复用 comparison 执行并绑定候选产物**
  - **Source**: Design §2.5; `src/executor.py`; `src/massomics_adapter.py`
  - **Scope**: staged 探索阶段中的候选输出隔离、质量摘要，结束后 A 决策并绑定 `selected_output_tool`/manifest。代表性子集与抽样审计遵循 Design §4.1；试处理子集不得流入正式全量统计，不覆盖成功候选产物。
  - **Depends on**: P4-T1
  - **Verification**: 两个候选均执行时输出互不覆盖；选择后下游只读取选定产物；未选或失败候选有状态。

- [ ] **P4-T3: 固定试处理质量证据并写入决策记录**
  - **Source**: Design §2.5–§2.6
  - **Scope**: QC 重复性、blank 污染、缺失率、RT 对齐、MS2 配对等已声明指标；不使用特征数或论文接近度作为唯一目标。
  - **Depends on**: P4-T2
  - **Verification**: decision.trial_evidence 包含指标、候选、比较范围和停止原因。

#### Phase Completion

- [ ] 受限试处理可完成、可停止、可审计；无法区分时明确返回不确定性。

### Phase 5: Validate local replacements and post-run paper comparison

#### Tasks

- [ ] **P5-T1: 记录商业软件替代声明**
  - **Source**: Design §2.7; `src/mcp_server/server.py` statistical_analysis_simca contract
  - **Scope**: SIMCA/ropls 及其他替代后端的计划、运行摘要和方法 trace；写明 commercial_software、backend、对应方法、参数和差异。
  - **Depends on**: P1-T2, P3-T3
  - **Verification**: SIMCA 替代计划不冒充商业 SIMCA；多组 PLS-DA、VIP、置换等实际能力有产物或限制证据。

- [ ] **P5-T2: 由 Codex 直接完成运行后论文查验**
  - **Source**: Design §2.7; user-confirmed decision
  - **Scope**: 后续获授权真实分析完成后，Codex 直接读取论文、计划、必要日志和本次产物，写查验报告；不增加比较器、服务、Agent 或系统入口，也不向已冻结运行回写。
  - **Depends on**: P4-T3, P5-T1
  - **Verification**: 查验报告区分“与论文一致”“合理替代”“缺证据”“不可比”。核查 MOA 传输给模型的 prompt/retrieval/Skill 记录中目标论文未参与；Codex 之前已经读过论文，不声称训练知识或协调者从未见过论文。若当前只实施代码且未获真实运行指令，本项写为待真实运行验证，不强行启动业务流程。

#### Phase Completion

- [ ] 本地替代声明可审计；运行后论文查验不成为 MOA 规划输入。

## Completion Criteria

- [ ] 默认软件偏好不再决定普通任务的工具选择。
- [ ] generic_only 对 RAG、Skills、templates 和直接检索统一 fail closed；应用论文污染条目不能进入盲测 prompt。
- [ ] A 的每个最终工具都有结构化、按步骤绑定的选择理由和可追溯证据。
- [ ] 选择理由与最终工具、MCP 后端、参数和实际产物一致；不一致会阻止执行或标记为 stale。
- [ ] 两阶段诊断字段能支持候选比较和 staged replanning，未知事实保持未知。
- [ ] 有限试处理有固定触发条件、预算、质量指标、独立输出目录和停止状态。
- [ ] SIMCA 等商业软件替代实现记录实际后端和方法差异，不作身份冒充。
- [ ] MOA 保持普通代谢组学专家定位：允许合理替代、承认不确定性、不把论文工具链硬编码为默认流程。
- [ ] 适用测试通过；环境或外部依赖阻塞项单独记录，不声称全流程通过。

## 2026-10-08 本轮实施结果

核心代码、独立核验来源 manifest、新索引、通用决策 Skill 和有限试处理接线已实施。任务勾选不作为全部科学验收声明；逐阶段完成情况、定向测试、基线失败和未验证范围见 [实施报告](../testing/20261008-autonomous-tool-selection-implementation.md)。未启动完整 RAW→A→B→C，也未执行运行后论文查验。

## 2026-10-09 收尾状态

获授权核心代码实施与定向验收已完成：运行能力硬筛选、质量事实观察、真实进程树取消、旧合同迁移及来源错标隔离已补齐；411项合同与65项最终数据/依赖测试通过。P5-T2待后续真实分析授权与冻结结果，不启动完整RAW流程。详见 [收尾验收](../testing/20261009-autonomous-tool-selection-completion.md)。
