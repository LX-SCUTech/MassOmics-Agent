# 质谱数据合同与统计执行一致性修复计划

日期：2026-10-15。类型：fix。版本：1.8。状态：用户已授权实施，实施与验收进行中。

## 1. 授权与治理

- 用户2026-10-14后续明确要求“执行”，已授权本计划代码实施与MOA_test验证。最终验收为三篇医学论文各一次无报错main.py全流程，再运行指定都匀毛尖raw/metadata至少一次；参考资料均空行跳过。先前只制定方案的限制已被本次授权取代。
- 后续用户明确要求实施时沿已确认范围执行，不因缺特定口令或批准字段重复询问。
- 设计依据：[20261014-ms-data-contract-repair-design.md](../design/20261014-ms-data-contract-repair-design.md)。AC01–AC10 及其范围是本计划验收依据。
- 沿用 A/B/C 所有权、测量/范围记录、PLS发现/验证与外部论文评估边界；本期不改变配置、凭据、CI、运行根或 Git 历史。
- 用户已指定原生子 Agent；后续实施/测试委派使用宿主原生能力，不调用 DeepSeek，也不传不存在的 backend=codex。各任务写明文件所有权；共享文件有依赖，不能并行覆盖。
- 本期目标是通用输入/条件能力/计划一致性以及真实 ropls 的明确扩展，不按论文、疾病、食品、样本名设置生产分支。

## 2. 实施前准备（仅在获实施授权后）

P0：核对目标代码与现有约束未漂移，记录任务写集、源码指纹、工具能力和输入指纹。

- 保留三次失败证据；只读本任务相关资料，不遍历历史运行。
- 明确当前实际签名、OPLS/PLS分支条件和所有受影响消费者；设计列出的文件是责任候选，不等于全部必须改。
- 在专用 `temporary_script/ms_data_contract_repair_20261014/` 记录用途、匿名回归数据、兼容基线和任务链；现在不创建运行脚本或测试骨架。
- 精确核实旧 OPLS 默认原生CV、变换/缩放、显式但旧分支未生效的字段、结果文件/列；捕获其固定输入对照。环境缺依赖记录为阻塞，不以 skip 当真实 R 通过。
- 冻结三篇适用统计范围：卵巢癌要求真实 OPLS；狼疮区分作者PLS与新增OPLS，8个分析特征和内标；心衰D3按29 HF/15 CTRL，不混合不同组织/平台。无坐标/谱图部分不作鉴定成功目标。

## 3. 阶段与任务

### 阶段一：共享输入与能力在执行前达成一致

#### P1-T1：有类型的量化矩阵与映射

- 来源：设计4.2、5；AC03/AC07/AC10。
- 范围：`src/table_contracts.py`、`plan/inspect_data.py` 及实际输入配置/manifest读写；保持峰表路径。
- 交付：MatrixSchema v1；两个方向的规范视图；measurement/internal_standard/metadata角色；显式样本与feature ID对应、坐标/单位/处理状态可用性；按设计4.2复用feature view扩展位置传递feature_entity及来源、unknown默认和冲突状态。
- 检查：真实LN和HF输入、匿名矩阵、ID/名称碰撞和metadata负例；LN保留内标但生物分析变量恰8、样本116；HF正模式62×44；所有源值及缺失保持、无新增坐标。
- 主要假绿风险：把临床数值列当代谢物，或填NaN/假数值使输入看起来像峰表。检查原映射与准入类型，而不仅检查矩阵尺寸。

#### P1-T2：共用条件能力及 preflight 状态

- 来源：设计4.3、4.5；AC02/AC04/AC07。
- 依赖：P1-T1。
- 范围：`src/tool_capabilities.py`（拟新增）、实际registry/catalog、`plan/param_domains.py`、`agent_b/preflight.py`与统计入口。
- 交付：输入类型、算法组合、组数/秩、样本角色、谱图依赖和明确不支持范围的共同检查；ready/not_materialized/invalid_input/mapping_required/unsupported_capability/dependency_unavailable原因一致。
- 检查：同一组合 A/B/后端判定一致；已存在非法CSV早拒绝；缺生成产物仅在绑定真实上游时延后；OPLS不支持的CV/验证组合在A明确报错；未贯通的统计工具保持原能力。
- 主要假绿风险：只改提示词或catalog，实际执行仍用另一套限制。参数矩阵同时调用规划、preflight、后端共同能力检查验证。

阶段出口：合法类型可正确识别，不合法/不支持可以在昂贵模型与分析调用前说明原因；现有峰表/谱图保护仍成立。此时不声称三篇已跑通。

### 阶段二：稳定编译与真实审阅

#### P2-T1：单一权威参数、指纹与最终审阅

- 来源：设计4.4；AC01/AC02/AC10。
- 依赖：P1-T2。
- 范围：`plan/planner.py`、`validate_tools.py`、`tool_decisions.py`及现有PlanDocument/诊断消费。
- 交付：参数/依赖规范化完成后审阅；模型提供理由与结论，程序登记当前契约并派生重复参数字段；契约变化重新审阅；最后一轮同样经过最终边界；有限预算及失败差异记录。
- 检查：同计划编译幂等；本次卵巢癌/心衰失败候选回归；显式不一致/stale仍拒绝；模型字面hash不成为合法审阅；等价别名不改变科学方法，生产者/参数/范围变化确实失效。
- 兼容：旧响应/计划继续读取，未验证标legacy/unverified；不把覆盖错误返回值当修复。
- 主要假绿风险：程序把决策参数强行覆成执行参数而忽略原科学反对/矛盾。测试必须包含显式矛盾仍失败的情况。

#### P2-T2：统计差异与谱图提取分支

- 来源：设计4.6；AC05/AC07。
- 依赖：P1-T2/P2-T1。
- 范围：catalog、`plan/validate_tools.py` 的差异工具/产物绑定及相应 A 选择提示。
- 交付：统计任务消费实际显著子集；谱图提取保留CSV+MGF合同，只有证据具备时可选；无谱图图件按真实证据评定适用性。
- 检查：HF和匿名无MS/MS矩阵可编译纯统计链；有真实MGF/差异CSV时原提取/网络边可编译；缺任一输入或namespace不匹配仍失败；不凭论文名决定分支。

阶段出口：计划与审阅可稳定一致、只选择可满足的证据依赖；不以扩大重试或减少必要校验获得通过。

### 阶段三：ropls 两类输入贯通至科学输出

#### P3-T1：量化矩阵桥接、统计输入及 provenance

- 来源：设计4.2/4.5/5；AC03/AC06/AC07。
- 依赖：P1、P2。
- 范围：`agent_b/artifact_bridge.py`、`src/tools/_artifact_resolve.py`、`step8_statistical_analysis.py`、`ropls_plsda.py`、`src/measurement_provenance.py`、`src/artifact_manifest.py`、`ropls_plsda.py:_write_method_audit`及MCP统计签名。
- 交付：feature_table默认路径保持；quantitative_matrix显式物化、加载、角色处理、结果写出及provenance全链支持；feature_entity随namespace/子集传递；新MCP参数先仅开放贯通的 ropls 路径。
- 检查：读取阶段不改强度、缺失或零值；统计后源映射、样本/feature集合和内标处理正确；末尾审计不再次严格读取无坐标视图；不把新统计文件误登记成可供峰处理的峰表。
- 主要假绿风险：前端读表成功，后端R写出或provenance又要求坐标。验证到真实R结果和最终审计，而不止调用loader。

#### P3-T2：真实 OPLS、变换/缩放与检验能力

- 来源：设计4.5；AC02/AC06/AC07。
- 依赖：P3-T1；与P3-T1共享step8等文件，按顺序执行或明确拆出互不冲突的写集。
- 交付：有实际支持证据的 log10/none/log2p1、缩放、PCA/监督模型范围分离、真实OPLS；完整实现设计4.5的test_method/use_fc_threshold/effect_size_method合同（签名、能力、透传、具体计算、请求/解析值与尺度审计）；既有PLS验证口径保留。
- 检查：真实R脚本/拟合对象/运行审计对应请求；模型类型不混淆；OPLS预测/正交成分含义正确；省略新增参数的新旧默认对照；两组Welch/含ties秩和、三组ANOVA、FC开关/线性效应及错误组数/未知尺度负例；不支持的 OPLS nested/fold-preprocessing 继续准确拒绝。
- 范围限制：不新增全部归一化算法。精确 ccmn 的实现与参考差异单独登记；替代只能在已允许且有依据时采用，不能冒名。
- 2026-10-15 主入口发现的必要补齐：增加独立 `normalize_quantitative_matrix` 单内标比值工具及 A/MCP/B/runtime 接线，不把 SIMCA 作为归一化器；线性源、明确内标、正有限分母及完整有限非负测量为准入，输出 signal_ratio/无量纲/真实公式/输出 sidecar。执行器注入 normalizer 和 SIMCA 的 metadata；中央 provenance 保留兼容强度单位并拒绝冲突。真实作者 928 个比值逐值核对、源文件 hash、真实 R 及执行器参数组装分别验证；不宣称复现 ccmn。
- 主要假绿风险：接受参数但未执行，或把PLS改标题为OPLS。验证实际 R 对象和变换/缩放实现路径，图标题不是算法证据。

#### P3-T3：C 统计消费与证据范围

- 来源：设计4.6/5；AC06/AC08。
- 依赖：P3-T2。
- 范围：C 实际统计读取、图件数据、report insights和manifest，不全面重写绘图。
- 交付：无坐标视图能产出适用 PCA/模型/VIP/火山/热图和MD/PDF；实际参数、学习范围、坐标/谱图不可用及候选身份来源准确；失败说明保持。
- 检查：C不重新拟合/筛选；样本和feature范围一致；原有峰表/注释图保持；蛋白与unknown两种矩阵实际贯通至报告且无无依据化学解释；按审计标注效应尺度，不可用的效应图明确不适用；0显著结果是有效状态；无数据仍是missing_data/失败，已有名称不被当作新质谱鉴定。
- 真实116样本C探针的严格QA发现全ID标注重叠；修复通用密集图默认标注与布局，保持全部点/坐标/分组/样本ID审计和显式设置，不放宽碰撞或统计阈值。复用字节相同的成功R结果验证C是技术增量，不代替新鲜main全流程；失败探针产物已hash核对移trash。

阶段出口：至少一个真实 R 路径贯通到统计与 C；能力事实更新为已实际支持的组合。不能因输出PDF就判全流程成功。

### 阶段四：兼容回归与三篇入口验收

#### P4-T1：跨输入、工具与入口兼容验证

- 来源：设计5/7；AC07/AC08/AC10。
- 依赖：P1–P3。
- 范围：与改变边界直接对应的现有tests；必要时增加一个匿名量化矩阵集成用例文件，避免镜像实现测试。
- 检查：原始质谱转换/峰提取/对齐、坐标峰表过滤、谱图提取/匹配/网络的代表性边；旧默认统计结果；CLI、直接B/C、Web共同契约；不同组数/正负模式/有无QC/测量状态unknown/ID与单位歧义/组名替换。
- 跨组学：匿名蛋白或其他feature ID矩阵只证明泛用矩阵/统计合同，不证明其专用鉴定、聚合或通路实现。
- 所有新能力没有固定科室、论文、样本名称分支；保护性拒绝按输入/证据条件而非组学标签触发。

#### P4-T2：固定范围的三篇 `main.py` 实测与外部比较

- 来源：设计6/7；AC09。
- 依赖：P4-T1。
- 命令：`/home/luxiang/anaconda/bin/conda run --no-capture-output -n MOA_test python -u main.py`，cwd为项目根；固定五行stdin、实际数据、metadata、描述、目标与引用。
- 现有输入载体：`temporary_script/medical_three_fullflow_20261014/ovarian_input.json`、`lupus_input.json`、`heart_failure_input.json`。P0冻结允许范围时记录新验收输入版本并与原版逐项说明方法变化；不覆盖原失败证据。
- 验收：A有效计划/B实际模型与统计/C适用图及报告/参数和范围审计齐全；统计模型与声明相符；完整差异集合和真实适用m/z集合可独立计算或明确不可评估；不能以论文分离效果或代谢物数量作为软件执行阈值。
- 纸面方法或输入证据仍不足时，记录阻塞及剩余差异。两组无坐标矩阵的m/z鉴定比较不纳入成功目标。若某个硬性统计方法未实现，保持未通过，不删要求、换数据或重命名方法。
- 新运行由程序分配北京时间时间戳目录；不改输出根、不借用旧结果。失败业务产物查明后按用户规则移入trash，保留日志/原因和映射。

阶段出口：发布实际通过/失败/阻塞的组合清单、三篇入口结果、其他类别兼容证据和科学比较限制；未验证类别保持未验证。

## 4. 拟用检查命令与证据

这些命令目前不执行，实施时先核实测试名称与环境仍有效。三篇实测由原生子Agent执行并监控，主Agent核对实际产物；程序失败与代理执行汇报验收分开。

```bash
conda run -n MOA_test python -m pytest \
  tests/test_autonomous_tool_decisions.py tests/test_main_repair_contracts.py \
  tests/test_plan_validation.py tests/test_param_domains.py \
  tests/test_table_contracts.py tests/test_artifact_resolve.py \
  tests/test_agent_b_preflight.py tests/test_inspect_data.py

conda run -n MOA_test python -m pytest \
  tests/test_ropls_plsda.py tests/test_result_table_contracts.py \
  tests/test_scientific_figure_data.py tests/test_web_scientific_feedback.py

conda run -n MOA_test python -m pytest -m integration tests/test_ropls_real_contract.py
```

新增量化矩阵和联合能力用例放最直接的现有测试文件；确有跨桥接/R/C边界无法由局部证明时才新增集成用例。临时脚本与基线在项目temporary_script分类并记录用途。真实R必要检查不能以缺依赖skip当通过；API超时/配额如实列外部阻塞，不算模型效果失败或代理质量拒收。

相关测试通过后只因新改动、新失败或共享边界未证明才扩大/重跑。全仓质量基线不因本期修复被自动宣称通过。

## 5. 完成标准

- [ ] AC01–AC10都有实际证据与责任owner，阻塞/未知单独记录。
- [ ] 编译/审阅科学合同一致，显式矛盾与stale保护仍有效。
- [ ] typed矩阵路径对临床/内标/方向/IDs/来源安全，原峰表/谱图保护不减弱。
- [ ] 真实ropls能力与A/B声明一致，旧默认结果保留或必要行为变化有明确说明。
- [ ] C依据实际结果与证据出图，失败说明不当成功，未知/不适用不是假百分比。
- [ ] 三篇实测和其他代表性流程完成独立核查，支持范围据实发布。
- [ ] 原始数据、旧运行、凭据、CI、分组策略和知识来源边界保持。
- [ ] 文档与真实实施状态同步，未经执行的验证不标通过。

## 6. 当前状态

已进入P0–P4实施。新增最终验收：三篇医学全部通过后，使用用户指定raw和metadata、数据描述与目标，参考资料留空，完成都匀毛尖main.py。任务证据存于temporary_script/ms_data_contract_repair_20261014/；结果待实际运行核查。没有部署、提交、push或凭据修改授权。

2026-10-15 v7增量：设计4.7的独立调用/精确来源/候选提案已以221项回归及真实失败回放验证，另有30项scope提示回归、50项源/内标/接线回归；C producer/报告95+4+1项、热图7+27项通过。复用原R的联合C为6/6图、零QA FAIL，统计字节未变；验证harness曾断言错误，原非零日志保留，补验退出0，不算main。失败main与probe已按文件和软链接身份核对移trash。v7的三篇医学新入口正在执行，尚未判通过；不以以上技术证据代替四次实际入口验收。

v8当前状态取代上段运行快照：v7三篇均未达到最终验收，heart_failure_04虽然exit0仍含诊断假错误与报告/变换矛盾。已修真实数值域/原文约束、typed诊断及依赖守卫、报告图注与Vision事实；原作者源和固定stdin未变。各模块专项通过后10文件组合175项通过（无skip），源码main_source_freeze_v8.json冻结；lupus_07、heart_failure_05、ovarian_05正在实际main执行，茶未启动、未创建医学gate。三个旧业务run已查因、文件和链接身份核对移trash。

v9最新状态取代上段运行快照：v8两篇exit0仍因generic热图实际参数不符未接受，狼疮旧schema冲突停止。已修materialized producer/consumer schema交接（显式错误仍拒）、generic热图科学视图与实际renderer/叙述（不改统计集）。真实HF12×44 rowzscore、ovarian744×51/Top30/Group排序/producer log2p1一次均数值和严格QA通过；13文件组合211项通过。源码v9冻结，lupus_08、heart_failure_06、ovarian_06正在实际main；最终状态以temporary_script/ms_data_contract_repair_20261014/ACCEPTANCE.md及真实receipts为准，茶仍后置。

v12当前状态取代上段运行快照：v11组合308项通过后，ovarian_08仍在非正值条件下重规划log10，HF08误将归一化作为无操作检查，LN10的显式VIP-only被模板猜测joint覆盖且发现单分量PLS重复轴。三次均未接受，失败业务输出查因后已校验移trash（HF08无业务目录）。已按设计4.8补齐源适用性、真实热图选集/显示身份与有源证明的单轴不适用披露；聚焦50/91/130项及最后12项增量通过，130项命令明确排除1项真实R集成。源码main_source_freeze_v12.json冻结，28文件合并pytest执行中；通过后以固定原输入重新跑三医学main。只有三篇独立接受后才建立gate并跑指定茶main，不以技术probe追认失败或提前放行。

v13当前状态取代上段运行快照：v12组合411项通过/exit0/源未变，三医学B均成功，但LF11因CLI仍误判合法单轴不适用而exit3；HF09/OV09虽exit0，分别因默认显示log/注释证据、QC范围/VIP20实际30未接受。三个业务run已查因、完成必要只读回放后按文件/链接身份核对移trash。v13主入口7边界GREEN；共享热图54+85项、注释201+15项、范围/VIP139+36项聚焦通过（批次不是唯一用例总数）。真实HF528值与HF/LF图QA0/0、原OV config实际20条和真实QC74显示边界均有证据，但不追认原main。167源码main_source_freeze_v13.json冻结，35文件合并pytest执行中；全部通过后重新三医学，三篇接受后才执行茶。原输入、分组、统计阈值与参考空行保持。
