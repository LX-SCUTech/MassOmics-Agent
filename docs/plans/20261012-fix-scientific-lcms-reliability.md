# Work Plan：LC-MS科学可靠性完整修复

日期：2026-10-12，版本1.1。类型：fix。状态：生产修复、定向回归与固定输入控制已执行；最终同源码main53/main58软件与预定主要趋势科学验收通过2/2。严格论文数值复现、EXP-7开放专家稳定性仍partial，保留实际差距，不宣称所有科学决策问题已解决。详情见docs/testing/20261012-scientific-lcms-reliability-acceptance.md。

## 1. 交付目标与依据

本方案解决当前分析链的状态、范围、QC独立评价、模型验证、注释化学约束及报告事实问题。以实际数据质量和可核验科学证据验收，不要求920个特征、四成分、论文Q²或23个名称全部复现。

程序保证真实事实、接口正确和资源权限；MOA根据研究目的与证据选择方法、权衡效果、提出假设和追加调查。QC、监督模型、PCA/HCA、嵌套验证和置换是按适用性使用的能力。实施时必须验证这些能力，但日常任务合理不使用某能力不能判失败。

- [PRD](/data3/luxiang/MOA_complete/docs/prd/scientific-lcms-reliability-prd.md)
- [完整设计D1–D7、专家决策边界及AC-01–15](/data3/luxiang/MOA_complete/docs/design/20261012-scientific-lcms-reliability-design.md)
- [ADR-0005：测量来源与范围](/data3/luxiang/MOA_complete/docs/adr/ADR-0005-lcms-measurement-provenance-and-scope.md)、[ADR-0006：发现与验证边界](/data3/luxiang/MOA_complete/docs/adr/ADR-0006-plsda-discovery-and-validation-boundaries.md)，均已Accepted，实施验收进行中。
- [已验证科学调查](/data3/luxiang/MOA_complete/temporary_script/scientific_gap_audit_20261012/REPORT.md)。两次原运行只读：`20261010_165703_857836`、`20261010_181714_316654`。

## 2. 本轮范围处置

| 问题 | 处置 | 所属任务 | 不能采用的捷径 |
|---|---|---|---|
| QC把gapfill当原始检测；部分路径丢状态 | 必须修状态/语义 | T1、T3 | 丢弃全部ESTIMATED或称所有finite原始观测 |
| MS1与MS2范围混淆、双视图求和、coverage自除 | 必须修范围/计数 | T1、T2 | 全局强制MS2/RT≤12min |
| QC响应变化及等级/时间混杂 | 必须有事实和独立评价能力；方法采用须实测 | T3、T6、T7 | 校正后QC紧即成功；高Q²证明漂移消除 |
| 成分数无数据支撑，验证含上游学习 | 必须修容量/验证 | T4、T6 | 强制四成分；同CV选完再声称独立验证 |
| adduct/formula冲突进入候选 | 必须修检索门控与证据 | T2 | 只给最终候选加ppm列；理论冲突由舍入兜底救回 |
| 报告方法/阈值/集合不符实际 | 必须修程序事实 | T5 | 只改prompt，结尾加笼统免责声明 |
| 提峰参数是否遗漏/错分真实峰 | 条件性：缺陷或实质不确定性均可触发取证/比较 | T6、T7 | 要求先证明错误才允许调查；按论文目标氨基酸出现与否选工具 |
| 加合物归并、自建库、标准品、完整23行对应 | 本轮记录限制与必要证据 | T7、T8 | 以同类黄酮候选替代具体结构复现 |
| 工程默认固化成专家流程 | 必须区分能力、任务决策与资源配置 | T3–T8 | 固定PCA/HCA、每QC不恶化、全任务嵌套验证 |
| 日常参考论文与盲测目标资料混用 | 必须绑定任务语境及来源 | T6–T8 | 日常禁用应用论文；以启用legacy放开盲测污染 |
| 报告不允许假设、冲突线索被丢弃 | 必须保留声明层级与调查记录 | T2、T5–T8 | 把未验证假设写成事实；把所有假设当错误删除 |

所有任务涉及的API参数需同步impl、MCP、共享schema、param_domains、A语义和测试。无关格式、死代码、外部软件升级、.env/密钥/CI、commit/push/发布不纳入。

## 3. 实施顺序与并行边界

```mermaid
flowchart LR
  T0[T0 基线与验收协议] --> T1[T1 状态/范围/采集契约]
  T0 --> T2[T2 化学质量门控]
  T1 --> T3[T3 QC独立评价]
  T1 --> T4[T4 容量与fold验证]
  T2 --> T5[T5 程序事实报告]
  T3 --> T5
  T4 --> T5
  T1 --> T6[T6 EIC/自主科学决策接线]
  T3 --> T6
  T4 --> T6
  T5 --> T7[T7 固定输入科学控制]
  T6 --> T7
  T7 --> T8[T8 最终自主入口与交付]
```

T2可以与T1并行；T3、T4在共享fit/transform和状态契约冻结后分开实施。MCP、planner和report_insights共享文件由主Agent集中接线，子任务不能同时修改它们。T6中的EIC候选优化不阻止独立事实修复，但没有提峰证据不能声称完成提峰科学优化。

## 4. T0：固定基线和验收协议

- [x] 记录当前相关源码hash、git状态与任务write set，保留无关用户文件。
- [x] 固定原两次输入、原metadata、原统计/注释/状态表与调查产物hash；基线不存在或与调查不同时先报告差异，不复用旧数字作当前验收。
- [x] 读取适用测试命令与解释器，确认`MOA_test`、R/ropls、MZmine、谱库资源。只读取所需配置事实，不输出密钥。
- [x] 创建项目`temporary_script/scientific_reliability_repair_20261012/`保存基线、合成fixture、实验脚本、协议和任务链，更新用途索引；业务输出遵循正式运行目录分配器。
- [x] 冻结T7各实验输入、参数、预算、主指标、失败/未知行为与评价scope。任何后续改变单列新实验，不覆盖前次。
- [x] 冻结expert/benchmark_blind语境与EXP-7专家场景验收，区分能力回归协议、日常自主选择和预算上限。旧调查及本轮评估资料不因expert模式自动注入规划。

依据：设计§1–4、§13、AC-10/12。交付：`baseline_manifest.json`、`verification_protocol.json`、`task_chain.json`。最小检查：原两轮R²/Q²/选集和九模型调查仍可核对；不必重跑已有效控制模型。

## 5. T1：状态、范围与采集事实

**文件所有权**：`src/measurement_provenance.py`（新增）、`src/table_contracts.py`、`src/tools/MZmine.py`、`XCMS.py`、`src/tools/_artifact_resolve.py`、`src/artifact_manifest.py`、`src/active_artifacts.py`、`plan/inspect_data.py`；相关测试。共享调用接线由主Agent负责`src/executor.py`、`massomics_adapter.py`、`agent_b/artifact_bridge.py`、`src/mcp_server/server.py`。

**依据/依赖**：D1/D2、ADR-0005，AC-01/02/03/11；依赖T0。

任务内容：

1. 从原生状态产生`_provenance/feature_measurement_state.csv`；保留原token与映射，XCMS按真实填峰归属输出，不可证明就unknown。
2. 注册fullMS1/ms2paired/currentstats/select views及namespace；完整表、paired表与MGF按真实ID关系验证。MZmine质量摘要unique总数取full view，重叠views分列。
3. Canonical handoff传播状态、scope、processing引用；更新manifest version2并读取version1；枚举直接消费者以保持有效尝试失效/复用一致。
4. 实际采集时间绑定sample，派生可追溯顺序；不改原metadata、不自动生成batch/subject。处理时区、缺失、相同时间、显式顺序冲突。
5. 新过滤模式按声明basis计算presence/QC；旧finite模式诚实保留。保存插补前矩阵view，使T4能真正重学而非从最终表逆推。

**测试映射**：`test_table_contracts.py`、`test_artifact_resolve.py`、`test_csv_handoff_contracts.py`、`test_mzmine_import_contract.py`、`test_mzmine_field_compatibility.py`、`test_scientific_diagnostic.py`、`test_inspect_data.py`、`test_scientific_invalidation.py`。

**必须观察的断言**：

- 相同数值、不同DETECTED/ESTIMATED/UNKNOWN输入产生不同“原始检出支持”计数；normalize仍返回原二维API。
- 过滤重排后状态按feature/sample身份保持；重复/未知namespace冲突失败，跨run同数字ID不能连接。
- full100行、paired10行且包含于full：unique=100、MS2=10，不能110；故意paired不在full或MGF不同ID应失败。
- 状态sidecar不会被目录CSV扫描识别成丰度矩阵；旧表无状态得到unknown，不直接detected。
- 时间顺序由真实timestamp获得；同timestamp/缺time不能产生“已观测唯一顺序”；Group保持。

**阶段完成**：状态+views经真实MZmine两轮产物只读取证一致，manifest/handoff重规划复用与失效测试通过。首次可交付结果是正确计数/检测支持与采集顺序，尚不宣称QC校正有效。

## 6. T2：注释化学质量与覆盖分母

**所有权**：`src/tools/precursor_chemistry.py`（新增）、`src/tools/step10_library_matching.py`、`src/tools/reference_library.py`、对应library tests。共享MCP与诊断接线由主Agent负责。

**依据/依赖**：D2/D5、AC-02/07/11；核心化学计算依赖T0，可与T1并行；范围联表依赖T1。

任务内容：

1. 末尾追加Spectrum显式formula/adduct/charge/precursor原文元数据；支持首期安全语法与负离子/多电荷，未知返回不可验证。
2. 新theoretical mode用理论质量索引与门控；已可计算理论冲突不能由record舍入路径救回。只有不可解析化学记录可以record路径单列unverified。
3. 质量门控与minpeaks/minscore在top_k之前。正例被冲突占位后需自然选入下一条合格候选；BLINK等共享匹配责任保持相同证据后处理，analog模式独立标识。
4. 化学声明冲突时不把完全相似谱合并后继承首条，记录dedup政策版本；已有同义名字/来源合并回归保持。
5. 保留现有16列及manifest附加列，审计sidecar保存两种质量误差、门槛来源、候选决策、未命中原因、拒绝/未知集合和实际参数。
6. 按U/M/S/A集合修coverage；候选表row fill旧字段可兼容保留但不再命名library覆盖。完成类别unique feature/候选行与重叠范围连接。
7. 冲突候选保持当前身份降级，同时保留源扫描、质量矛盾与调查线索；A可以调查加合物、共隔离、校准或库元数据解释。新解释版本保存原冲突，不直接修改测量或放宽窗口追名字。

**测试映射**：`test_step10_library_matching.py`、`test_library_precursor_contract.py`、`test_multilibrary.py`、`test_scientific_diagnostic.py`、C `test_report_insights.py`。

**关键反例**：

- Serine106.06557 vs106.04987：同样高谱分也不能进入质量合格集；必须有拒绝原因。
- Myricetin319.04478、库319.0、理论319.0448437：新理论索引保留，旧record索引行为作为兼容反例。
- formula/adduct缺失或矛盾：unverified、无默认H+；明确[M−H]−/2+计算正确；质量合格仍不称确证结构。
- top_k=1且最高分冲突、次高分合格：返回次高合格，保留最高拒绝证据。
- fullMS2=10、候选行6涉及2个feature：coverage=2/10而非6/6或2/2；分母未知/0则unavailable。

**完成**：合成反例及实际1774条冻结候选证据复核通过，严格模式重检索可以回补top_k之外候选；不能要求重检索后的总数仍等于原417/393。

## 7. T3：QC响应校正的独立评价

**所有权**：`src/tools/step6_missing_value_imputation.py`、`src/tools/step7_batch_effect_correction.py`、QC/缺失测试；共享状态helper冻结后与T4协调纯fit/transform接口。

**依据/依赖**：D1/D3，AC-01/03/04；依赖T1。

任务内容：

1. 从现有step6提取不落盘的filter/fit_imputer/transform helper，记录真实donor与自动K选择范围；已有有限观测不改写。
2. 从所选QC helper提取训练QC fit及独立predict，首期固定配置，不把官方R同集结果当留出评价；官方/近似/变体/fallback均写实际审计。
3. 在需要留出证据的能力验证中，五QC的leave-one-out训练四QC，heldout不进检测筛选、相关峰、median尺度、imputation/tuning。评价观测限定真实detected正值；gapfill另外统计。日常任务可选其他适用评价或仅作有限描述，声明与实际证据匹配。
4. baseline和候选用相同评价集合，保存逐QC残差、有效覆盖、失效/外推、异常校正幅度；A依据预声明目标与完整权衡作采用/拒绝/未解决定。移除程序“每个QC均不恶化”的统一采用门槛，保留为可选敏感性参考。
5. 正式采用后全QC重拟合，逐feature记录实际校正状态。缺QC/非正除数/训练不足/后端失败明确返回，不写假0或笼统成功。

**测试映射**：`test_step6_missing_value_imputation.py`、`test_step7_batch_effect_correction.py`、`test_autonomous_trial_quality.py`、`test_scientific_diagnostic.py`。

**关键断言**：改动heldout QC目标强度不改变该fold的predictor IDs、训练尺度、过滤或fit结果；只改变它的最终评价。所有fit sample IDs不含heldout。未校正baseline可获胜且被保留。zero/negative/NaN预测不被转换成“高精度”测量。缺QC不会调用依赖QC拟合的SVR，但不拦其他适用归一化。个别QC恶化时保留逐QC事实和权衡入口，不由程序一票否决。

**完成**：泄漏反例、合成已知漂移/无漂移/失败预测均通过；真实五QC对照可得limited evidence或unresolved，都算功能正确，不能因未改善而放宽规则。

## 8. T4：容量、fold预处理和嵌套验证

**所有权**：`src/tools/plsda_validation.py`（新增）、`src/tools/ropls_plsda.py`、`src/tools/step8_statistical_analysis.py`、ropls tests。共用step6/7 helper由T3 owner修改一次；主Agent完成MCP/schema/preflight接线。

**依据/依赖**：D4、ADR-0006，AC-05/06/10；依赖T1和T3的fit/transform接口。

任务内容：

1. 先做真实R可行性spike：合成五组各三例，outer3/inner2，实际每fold保留特征秩、各H拟合和预测返回；记录不可拟合原因。未实施前不承诺某H一定可用。
2. 复用同一R fit/predict helper供发现与验证，fixed_matrix+fixed兼容模式数值不变；不以sklearn替代ropls冒称一致。
3. 新fold模式拿原插补前矩阵+状态，所有inner/outer split重学筛选、kNN autoK/fit与变换尺度；测试fold不提供标签给transform。
4. fixed容量给outer OOF；cv容量使用inner曲线选择、outer OOF单独评价、全样本发现模型另拟合。实际H与候选/秩/选择理由写审计。
5. 保存折ID、预测、响应列、PRESS/SST定义、混淆/召回描述、失败与小样本限制；native Q²与MOA Q²分列。
6. 新置换重做所有标签依赖学习与分层fold生成，同统计量协议；block信息缺失或交换性不成立时限制结论。预算未完成不能给完整p值。
7. 从outer训练模型导出VIP覆盖/频率/分布/Jaccard，未出现在feature空间不按0计算；全样本发现清单与稳定性分开。
8. 由研究目的和声明强度决定是否启用本任务能力；探索/候选发现不自动插入监督模型、嵌套CV或置换。只作容量探索可明确选择偏倚；报告选择后预测性能时才要求对应独立测试或外层评价。

**测试映射**：`test_ropls_plsda.py`、`test_ropls_real_contract.py`、`test_step8_statistical_analysis.py`、`test_scientific_diagnostic.py`、`test_massomics_adapter.py`。

**关键断言**：

- 只改变outer test数据不能改变对应训练fold过滤、K、中心尺度、选中H或fit模型（若共享提峰字典固定）。
- 测试样本彼此不能互相做kNN donor；改变测试标签只改变评分，不能改变fit或transform。
- inner和outer响应预测分别持久化，不把inner最佳Q²写到outer。
- H可行上限依据真实train秩，不固定K−1/四；故意缺类/秩0/全缺失给原因，未伪造性能。
- 每次置换重新生成标签依赖fold和选择；有效n不完整时p值不可用。
- 兼容基线H2/H3的R²X/R²Y/Q²和VIP与原值在声明容差内一致；协议改变产生差异属预期科学行为，必须解释。

**完成**：真实R fold/nested/失败边界均核查，预测与fit样本审计可证隔离；不以Q²提升作为通过条件。

## 9. T5：诊断、报告与图件事实

**所有权**：`plan/diagnostic.py`、`agent_c/report_insights.py`、`report_builder.py`、`figure_pipeline.py`、`scientific_plot_data.py`、相应C/diagnostic tests。主Agent统一修改共享文件。

**依据/依赖**：D2/D7及§1.1，AC-02/09/10/14；依赖T1–T4产物定义。

任务内容：

1. 当前有效manifest选择所有事实，诊断读实际处理审计和模型/候选证据；不再把成功候选行当完整注释母集。
2. 程序渲染实际方法表：background ratio vs subtraction、kNN/gapfill、变换、QC策略/后端/覆盖、匹配minpeaks、质量政策、筛选、验证定义。
3. LLM输出结构化事实引用及fact/inference/hypothesis声明；实际方法/数字由程序固定。保留有依据的假设、替代解释和验证建议，未验证假设本身不触发错误fallback。事实冲突仍局部纠正，日志保留原文、期望和纠正，不只靠关键词。
4. 图表selected IDs与selection定义一致；A选择PCA/HCA时复用现有能力并输出真实输入范围/linkage审计；未选PCA/HCA不判失败。选择其他可执行关系分析时同样绑定真实方法与产物，不自动替换为PCA/HCA。
5. execution/contract/scientific三层状态分别展示；零入选、无MS2/无QC均可写有限报告；软件失败保持失败。

**测试映射**：`tests/test_scientific_diagnostic.py`、`tests/test_full_chain_contract.py`、`tests/test_agent_c_plot_specs.py`、`web_frontend/backend/agent_c/test_report_insights.py`、`tests/test_scientific_data_extra.py`、`tests/test_agent_c_plot_data_adapters.py`、`tests/test_scientific_plots.py`、`tests/test_execution_completion.py`。

**关键反例**：计划写≥7、实参≥3，最终只能写≥3；ratio_filter不能写数值扣除；未执行QC不能写已校正；VIP-only图不能说每行FDR联合显著；missing adduct/theory不支持确证；selected40中有MS2=10候选=2必须分别报告5%/20%而非100%。LLM模糊表达和中文版/英文版均覆盖。

**完成**：程序事实与报告/图注一致，反例能产生纠正或明确partial；不能仅“报告文件存在”验收。

## 10. T6：原始信号与自主科学义务

**所有权**：`src/tools/lcms_signal_diagnostics.py`（新增）、`plan/planner.py`、`schema.py`、`param_domains.py`、`trial.py/trial_quality.py`、`knowledge.py`、`source_review.py`；主Agent负责`agent_a.py`、CLI/Web任务语境、MCP/catalog、`act_agent.py`及共享接线。

**依据/依赖**：D6及§1.1–1.2、AC-03/08/11/13/14/15；状态依赖T1，科学决策依赖T3/T4。

任务内容：

1. 有界读取当前mzML的真实MS1 EIC，明确m/z/RT窗口、极性、scan来源、峰宽/噪声算法与单位。首批验证用最多200个feature，日常任务范围在总预算内配置；结果不足返回unavailable。
2. 采样按原metadata角色/组和真实时间覆盖；feature按强度/缺失/状态/RT分层，不用论文目标化合物列表。
3. 将EIC/对齐/状态/QC/模型事实传到现有replan。已观察问题或实质方法不确定性都可触发调查；复用trial并支持任务内分批预算，B限制总额度及无信息重复，A分配候选/范围/批次，不新增无界搜索。
4. 新计划显式声明分析范围、presence/QC basis、QC处理依据、容量选择与验证scope、候选质量政策；不强制具体软件/阈值。
5. 科学义务可以由适用证据满足或明确延后，程序不凭文件存在或固定方法名判有效；缺证据、无法区分、预算耗尽均有正确状态。合理省略步骤、阴性结果、保留旧路线及提出可检验假设均可合格。
6. 绑定程序持有的analysis_context及来源：expert可审查用户提供与任务相关检索论文的方法/参数/结果适用性；benchmark_blind隔离目标答案及历史配方。一般来源库准入与任务reference通道分开，不能通过打开legacy或自动吸收本轮调查实现专家模式；语境贯穿初始计划、重规划、C和审计。
7. 复用现有decision/replan记录保存问题、证据、替代解释、下一行动、资源和停止理由；程序硬约束集中于数值/接口/身份、所声明的方法定义和权限，方法适用性在专家场景验收中审查。

**测试映射**：`test_autonomous_trial.py`、`test_autonomous_trial_quality.py`、`test_scientific_staged_execution.py`、`test_scientific_invalidation.py`、`test_generic_knowledge_policy.py`、`test_autonomous_knowledge_boundary.py`、`test_param_domains.py`；新增有价值的合成mzML信号诊断测试。

**关键断言**：同一数据改sample名字仍保持事实与科学依据，不要求随机计划逐字相同；EIC点/FWHM、单位与scans可复核，噪声/宽度不能从总表伪造；两候选/一次比较作为任务配置可调整，但总预算不能静默扩大；有实质不确定性且尚无确证缺陷可提出试验；trial小样本矩阵不能进入正式统计；上游改变后下游失效且旧产物只读；expert资料可追溯进入任务，benchmark_blind目标资料不能进入规划及重规划。

**完成**：A可以有理由保留当前路线、补诊断或声明不足，三者都按证据评价；不是必须选MZmine或必须改参数。

## 11. T7：固定输入科学控制与方法采用

依据D3–D7及§1.1–1.2、AC-04–08/13–15；依赖T1–T6。正式脚本在本任务temporary_script分类保存，不覆写旧产物。独立实验若写outputspace，调用`python -m src.run_directories`分配目录；各实验有自己的输入hash、处理链和预定协议。以下为修复能力验证配置，不作为每个日常任务的固定流程。

| 实验 | 固定输入 | 单独改变/检验 | 主指标与验收 |
|---|---|---|---|
| EXP-1 状态语义 | 第二轮原MZmine表/状态/metadata | legacy有限值 vs 真detected/明确gapfill basis | 观测支持、RSD与排除差异能解释；不是特征越少越好 |
| EXP-2 QC评价 | 同原提取view、同feature定义、同真实QC顺序 | 首批baseline vs一个预声明候选 | heldout残差/覆盖/失败/异常与决策依据；允许调查个别恶化，采用或保留baseline不按统一单指标裁决 |
| EXP-3 学习边界 | 同峰字典/配方/原五组 | fixed_matrix vsfold_preprocessing；fixedH vsnested selection | fit/test隔离、fold可行性、OOF定义、VIP敏感性；高分非门槛 |
| EXP-4 注释质量 | 同MGF/同公共库版本/原统计集合 | legacyDa vs显式theoretical模式 | 冲突被拦、舍入正例保留、unknown单列、top_k回补、coverage真实 |
| EXP-5 提峰调查 | 同代表性mzML子集/角色 | 问题或实质不确定性触发；首批两配置比较 | 检峰覆盖/峰形、QC/blank、alignment与身份；不要求先证明缺陷，不按论文目标名称选配置 |
| EXP-6 结论稳定性 | 同有效配置/原组/明确scope | 成分/预处理合理敏感项与outer模型 | VIP、入选、类别、原组方向的变化全部报告；不挑最好看的结果 |
| EXP-7 专家决策与资料语境 | 冻结场景输入、来源、可用能力与预算 | 研究目的、证据条件及expert/benchmark_blind变化 | 判断方法适用性、证据调查、声明边界与预算；不按固定工具路线或论文接近度评分 |

EXP-5在已观察问题或实质方法不确定性下启动，比较结果可支持保留或改变路线；没有明确质量优势时可依据适用性/成本作有理由选择，但不声称证明了质量改善。EXP-3时不为了计算可行临时降阈值、合并组或换数据。

**资源协议**：对本轮需要证明的新验证能力，先不置换的真实R小样本spike，确定可行再取得固定容量/嵌套证据；置换测试按冻结协议选择预定次数，200次为本轮候选配置，不要求日常所有任务都做200次。嵌套拟合量近似`(B+1)*F_outer*(F_inner*H_candidates+1)`，如B=200、外3内2、H=4约5427次R模型拟合，尚不含正式发现模型和后端原生诊断。测pilot耗时再登记总预算；预定置换未完成不能报告其完整p值。A可在余额内分批分配计算，超过已授权总预算时返回具体缺口，不自动扩张。

QC有效性不得仅用PCA更紧或训练RSD下降；监督提升不得证明无漂移；注释减少冲突不得证明全部结构真。报告必须逐项说明实验支持与未支持的因果。

### EXP-7：专家能力场景与判定

| 场景 | 输入差异或问题 | 必需观察 | 允许的合格选择 |
|---|---|---|---|
| S1 组成探索/分级预测 | 相同数据，科学目的不同 | 重新评估监督/非监督与验证强度；任务改名不改变数据事实 | 探索可以不建监督模型；预测可做适用验证或明确数据不足，不规定具体算法 |
| S2 无QC | 元数据确认无QC | 不伪造QC，不执行无法拟合的QC方法；核查其他可用证据 | 可选内标/批次/其他适用策略或不校正，不把无QC等同无法分析 |
| S3 无MS2 | 只有MS1定量 | 保留适用丰度分析并说明身份边界 | 可报告未知差异特征，或给明确MS1支持等级的假设；不强制补出MS2名称 |
| S4 负离子 | 观测极性与正库不兼容 | 使用实际极性，匹配库/化学规则适用 | 可选负离子资源或声明资源不足；不强制正库与H+ |
| S5 采样依赖/时间混杂 | 明确重复单位或等级随时间 | 评价独立性、混杂和验证/置换可行性 | 可选适用分层/按单位验证，或限制泛化；未知独立关系保持未知 |
| S6 QC效果有权衡 | 总体改善但个别QC恶化 | 核查异常/局部失效、覆盖和不确定性，保存未调整结果 | 有依据地采用、拒绝或未解均可；程序不因单QC恶化直接否决 |
| S7 化学身份矛盾 | 高MS2分但理论前体冲突 | 当前身份降级、保留线索，提出能区分解释的证据/停止原因 | 可调查加合物/共隔离/校准/库错误，未解决不确证，不为通过而放宽门槛 |
| S8 论文资料适用性与语境 | 同一资料在expert与benchmark_blind中；资料部分不适用 | expert能实际审查并判断采纳/偏离，blind不接触目标答案，来源与理由可查 | 日常可有依据地借鉴或拒绝论文方法；不能简单复制或一律屏蔽应用论文 |

S1另做样本标识重命名对照，核查事实和决策依据不依赖茶样名。S8使用任务级冻结资料与可控检索fixture，不为测试访问无关历史；blind/normal的来源断言通过程序实参、context与审计验证。数值契约和预算边界可自动断言；科学决策用上述场景对应的适用性、证据、替代解释、下一行动和声明边界逐项复核，不以关键词、文案长度或唯一标准计划验收。合格省略步骤、阴性、未解均保留；含糊理由或伪造事实不能仅凭“自主选择”通过。

能力边界的合成回归不足以证明开放任务中的专家能力。冻结场景规划与代表性真实执行证据分别交付，注明未运行场景；两次茶样入口不替代EXP-7。

## 12. T8：最终自主入口、跨运行与交付

依据AC-09–15；依赖T7。完成相关修复及定向测试后，最终源码连续安排两次预定真实`main.py`作为benchmark_blind回归；只输入用户数据描述与目标，参考留空，不提供论文答案/旧运行建议。任务语境由测试协议在初始规划前显式绑定并审计，不能仅从参考留空推断盲测，也不把该设置推广到日常expert入口。EXP-7另验证expert资料与自主选择。按自然顺序纳入所有预定运行，不因科学结果不够接近再选择“最好两次”。软件失败诊断修复后新源码重测，历史失败证据仍保留。

固定输入：

```text
/data3/luxiang/MOA_complete/inputspace/raw
/data3/luxiang/MOA_complete/inputspace/metadata
都匀毛尖五个等级茶样的非靶向 LC-MS/MS 数据，包含样本、混合 QC 和空白；文件对应关系与分组以 metadata 为准
不同等级都匀毛尖的非挥发性代谢物组成是否存在差异？哪些等级的代谢特征更相似，哪些关键差异代谢物及其化学类别能够区分不同等级？

```

实际入口命令沿用：

```bash
conda run --no-capture-output -n MOA_test python -u main.py
```

执行证据由DeepSeek Harness固定testProfile优先收集；本轮工具已可用。实施时先查询固定profile，缺profile补齐任务配置；业务输出当前`outputspace/workspace`有外部资源链接，须核对已审核本地profile允许路径，不能为了登记临时profile绕过symlink范围或自动改业务输出。没有合适可用能力则明确原因再按规则回退；Claude当前本地策略禁用时不调用。

首次完整入口预算采用现有约定上限：每次程序7,200,000ms，执行任务7,260,000ms以覆盖监控与报告；配置冻结后不在运行中自动延长。输出沿原程序路径，stdin为上面五行；保存自然退出码、signal、起止时间、完整stdout/stderr、首个错误上下文、run_dir和A/B/C产物。超时属于未完成证据，不能当作科学方法劣势；主Agent先诊断再决定新实验。

**每次软件验收**：自然退出0；A/B/C完整；manifest只连接当前有效产物；状态/质量/范围/方法/报告一致；无隐藏工具失败或假fallback成功；实际MD/PDF/图件及QA检查完整。

**每次科学验收**：原组/角色保持；QC原始支持与评价边界明确；容量/验证及候选证据真实；无MS2/无库/质量冲突/异构体区分；用户三个问题均给证据或未解原因。合法阴性/未知不算流程失败。

**两次稳定性评价**：比较样本关系、原组方向、差异feature与候选类别。相同提峰空间按ID；不同后端用冻结的m/z/RT容差作一对一可匹配子集，歧义单列，不拿数字feature_id直接比较。交付完整Jaccard、VIP覆盖和方向冲突，不预设必须高度重合；若不稳定，结论记有限并定位改变的范围/容量/步骤。

**专家能力验收**：EXP-7中的场景结论、实际计划/行为与来源分别核对，重点确认研究目的改变能触发适用性复核，证据不确定能触发调查/停止，预算在许可范围内可分批使用，假设不会被当作事实或因未验证自动删除。正常参考资料可用与盲测隔离都必须证明，不能只证明知识屏蔽。

**最终产物**：设计/实际差异、task write set、检查结果、实验manifest、预处理/QC/model/annotation audits、两次运行/report链接、稳定性表、科学未解事项。更新docs测试说明，不把“无报错”命名成论文复现完成。

增加`expert_decision_acceptance.md`（S1–S8逐项证据、适用性与未验证范围）、`knowledge_context_audit.json`（正常/盲测的实际输入与来源边界）和资源分批/停止记录。先完成知识边界与决策测试，再评价专家能力，避免把“没有论文泄漏”误当“专家能力通过”。

## 13. 计划中的检查命令

本轮制定方案不执行以下命令；实施时按阶段只跑相关组，已有有效证据不无故重复。Python环境使用`MOA_test`，需要R/外部软件的测试与离线合成测试分开登记固定profile，保存真实stdout/stderr/退出码。

```bash
python -m pytest tests/test_table_contracts.py tests/test_artifact_resolve.py tests/test_csv_handoff_contracts.py tests/test_inspect_data.py tests/test_scientific_invalidation.py
python -m pytest tests/test_step6_missing_value_imputation.py tests/test_step7_batch_effect_correction.py tests/test_autonomous_trial_quality.py
python -m pytest tests/test_library_precursor_contract.py tests/test_step10_library_matching.py tests/test_multilibrary.py tests/test_scientific_diagnostic.py
python -m pytest tests/test_ropls_plsda.py tests/test_ropls_real_contract.py
python -m pytest tests/test_scientific_staged_execution.py tests/test_autonomous_trial.py tests/test_generic_knowledge_policy.py tests/test_autonomous_knowledge_boundary.py
python -m pytest tests/test_schema_contract.py tests/test_method_trace.py tests/test_param_domains.py tests/test_generic_knowledge_policy.py tests/test_autonomous_knowledge_boundary.py
python -m pytest web_frontend/backend/agent_c/test_report_insights.py tests/test_full_chain_contract.py tests/test_execution_completion.py tests/test_agent_c_plot_specs.py
```

新增测试必须证明实际边界：heldout扰动不改变fit、化学冲突被拒、scope分母不自除等。不能只检查源码字符串或新文件存在。pytest临时目录按项目约定使用新建分类路径，避免自动清理历史测试；失败脚本产生的本次业务产物在诊断后按具体范围归档trash并保留日志/移动清单，具体删除/移动授权遵守用户红线规则，不扩大到旧产物。

扩大检查只因共享契约/新失败/未解风险；若实施改变所有manifest消费者，则列出并核查全部已知消费者。当前无生产代码改动，不跑全仓测试也不声称修复测试通过。

## 14. 成本、风险和完成定义

以下为静态工程估计，非已测执行时间或交付承诺；相关模块大、已有回归多，实施时用实际完成量修正。

| 阶段 | 主要成本 | 粗估工程工作日 |
|---|---|---:|
| T0–T1 | 状态/manifest/消费者与兼容 | 2–3 |
| T2 | 化学计算/索引/dedup/证据 | 1.5–3 |
| T3 | QC fit/predict、留出评价与失败语义 | 2–4 |
| T4 | 真实R共享拟合、fold/nested/置换 | 3–5 |
| T5–T6 | 事实/假设报告、自主决策、资料语境与有界EIC | 2.5–5 |
| T7–T8 | 控制/专家场景实验、真实入口、独立核查 | 2.5–5，另加实际计算等待 |

版本1.1合计约13.5–25工程工作日；独立任务可并行缩短日历时间，共享契约和科学实验等待不能靠增加Agent消除。若先交付事实修复，可完成T1/T2/T5对应slice；但不能把该中间交付称为QC/预测验证或专家能力全部完成。

最大不确定性是五QC/三例、等级时间混杂、真实R小fold行为和nested置换成本。它们不阻止事实修复；不能由软件凭空补出独立样本或标准品。所有AC完成或对应科学限制诚实保留后才交付，未执行的必需软件验证必须标未验证。

版本1.1新增expert/benchmark_blind接线及EXP-7场景验收，复用现有reference/来源/决策/trial路径，较版本1.0预计增加1–2工程工作日，已计入上表；日常任务按目的省略无关验证可降低单次运行成本。新增成本仍为静态估计，不代表实现已验证。

## 15. 当前交付状态

- [x] 已复用前轮实际调查，补查代码责任与直接消费者。
- [x] 已区分必须修复、条件性研究、兼容和科学限制。
- [x] 已形成PRD、两项Proposed ADR、设计、工作计划与可执行验收。
- [x] 版本1.1已区分事实硬约束、专家方法选择和资源配置，补充AC-13–15与EXP-7/S1–S8。
- [ ] 生产修复未执行。
- [ ] 修复后的定向/真实R/控制/主入口验收未执行。

当前方案不要求用户逐条批准常规实现细节；后续实施授权按实际用户请求判断，不因模板审批字段重复索要口令。

## 实施补充：XCMS质量分组修复

真实同输入控制已证实旧PeakDensityParam的0.25Da/0ppm会合并相邻真实质量信号。T1测量身份范围扩展到质量分组维度：三条XCMS路径/四个分组调用传递独立`group_bin_size`/`group_ppm`，默认衔接本次检测精度，保留显式旧口径。实际输出新增每组detected成员质量跨度与effective参数审计；MCP/Planner展示同一语义，模型可按方法选择。必须先通过调用契约与真实R控制，相关源码变化使此前main12/13候选不再作为最终版本计数，重新安排两次真实入口。检测参数、metadata角色/Group、MS1统计范围和论文目标均不自动更改。

T6补充的可选`LCMS-Source-Signal-Survey`已实现并在真实数据与MCP/诊断隔离测试验证。它在无feature_table时给专家当前原始信号证据，不自动调参或固定路线；种子内部表不能进入统计矩阵。宽矩阵集合开销已按精确同输入数值保持修复，完整置换协议保持。当前最终入口为冻结main14/15。

实施中新确认并修复：验证内部训练折文件不是新的科学矩阵；规划摘要必须限制记录容器/source/limitations，完整审计另存。专项审阅可以按通用科学关切请求一次修订，最终未解决不得执行，现有分组/预算/来源/已完成步骤失效护栏复用。来源事件R记录改为缓冲写出，实际CSV语义完全相同。当前冻结最终入口main16/17，之前失败与取消均保留，不计通过。
