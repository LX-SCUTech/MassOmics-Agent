# Design：LC-MS 科学可靠性修复

日期：2026-10-12，版本1.1。状态：用户已授权实施及两次真实入口验收，修复与验证进行中。本文为批准的设计；实际实现、偏差和验证范围见 `docs/testing/20261012-scientific-lcms-reliability-acceptance.md`。先前九个控制模型属于调查证据，不替代修复后验收。

## 1. 目标、边界与决定

依据[科学可靠性PRD](/data3/luxiang/MOA_complete/docs/prd/scientific-lcms-reliability-prd.md)，修复“数值矩阵能执行，但测量、QC、模型验证、候选身份与报告结论的语义不一致”。保留A选择方法、B执行与事实登记、C解释和交付的职责。

沿用ADR-0002/0003/0004；新增两项Accepted决定：[测量来源与范围契约](/data3/luxiang/MOA_complete/docs/adr/ADR-0005-lcms-measurement-provenance-and-scope.md)、[发现与验证边界](/data3/luxiang/MOA_complete/docs/adr/ADR-0006-plsda-discovery-and-validation-boundaries.md)。不建立通用工作流学习平台，不整体替换MZmine/XCMS、R/ropls或报告系统。

本轮必须修复的是事实和验证契约。QC校正、具体提峰参数、加合物归并由A判断适用性；若宣称它们改善了当前数据，须有相应独立评价或受控比较支持。任务不需要或证据不足时可不采用，不预设所有任务都要采用某一种算法。

### 1.1 专家决策与程序约束

MOA的定位是非靶向代谢组学专家。本轮只实施LC-MS责任内的修复；LC-MS特定参数、工具接口和诊断方法不扩展为所有组学任务的固定流程。A能够提出问题、选择信息源、决定分析与验证方法、获取补充证据、权衡结果、修订方案及停止；B保证执行与观测真实，C清楚表达事实、推断与假设。

| 边界 | 程序职责 | MOA科学决策空间 |
|---|---|---|
| 事实与身份 | ID、单位、实际参数、状态来源、矩阵范围、分母和学习集合可核验 | 自主选择适用的特征范围、预处理和分析方法 |
| 结论与证据 | 声明的验证确实执行；不能把候选或未知称为确证事实 | 判断证据充分程度、解释矛盾、提出替代假设与下一步实验 |
| 方法适用性 | 拒绝数值非法、接口不支持、身份歧义和无法满足的显式验证协议 | 选择QC校正/不校正、PCA/HCA或其他关系分析、监督/非监督、验证强度 |
| 资源 | 遵守当前授权总预算，保存所有尝试、失败和停止原因 | 在预算内提出候选、分批试验、调整后续资源分配；总预算不足时返回可审阅缺口 |

程序对无法执行的操作或虚假事实声明阻断；对可执行但有科学不确定性的选择提供事实、限制和审查入口，不以某个默认QC规则或未选指定算法直接否决。每项硬约束需可追到身份/数值正确性、所声明的方法定义或实际资源权限。

### 1.2 日常资料与盲测隔离

增加由程序持有的任务语境`analysis_context=expert/benchmark_blind`，通过既有任务输入与`method_trace.input_provenance`传递。日常分析使用expert；显式盲测由测试协议或真实用户指令设置benchmark_blind，LLM不能自报或切换以绕过来源边界。

- expert：允许读取用户提供及当前任务相关检索得到的论文，审查方法、参数与结果适用性。记录来源、用途、可迁移理由和偏差；论文结论不变成当前数据的已知答案，也不自动注入全局记忆。
- benchmark_blind：保留当前目标论文/补充材料、历史成功配方、结果数字与评估反馈隔离。目标资料只能冻结后由外部评估读取；通用方法知识和公共谱库继续可用。
- 两种语境均不允许伪造来源或把旧实验当本次观测。专家资料通道与通用检索库准入策略分别审计，不能用放开整个`legacy`知识/记忆来实现expert模式。

实施落点为`agent_a.py`、CLI/Web共享任务输入、`plan/planner.py::_reference_context`及输入来源记录、`plan/knowledge.py`/`source_review.py`与重规划上下文。当前存在generic_only和显式reference通道，需核查实际传递并修正混用，不新建第二套检索系统。旧盲测入口显式绑定benchmark_blind；旧缺context输入按真实调用来源作兼容映射并记录，不能仅凭模型文字认定盲测或专家授权。

## 2. 已有证据与设计影响

| 编号 | 核查证据 | 设计影响 |
|---|---|---|
| E1 | 论文要求MS2、RT≤12min；MOA最终完整矩阵16256/6524，交到该范围剩1152/1001 | 区分分析母集，不全局收缩到论文范围 |
| E2 | 第二轮1317个入模特征在五QC中均无DETECTED；QC-RSD只看finite | 状态必须传给过滤和评价；gapfill与原始检峰分开 |
| E3 | 茶样按等级连续进样；同一批真正检出的QC特征首末总响应约+9% | 还原真实时间、检查混杂，独立评价校正，不能仅用校正后同集RSD |
| E4 | 固定矩阵H2/H3→H4，Q² .488/.726→.869/.909；固定H4再限母集得到.970 | 容量与范围需显式；高分不能证明流程正确 |
| E5 | kNN在全15样本fit；ropls scaleC已在训练fold重拟合 | 拆分预处理fit/transform；保留正确的R缩放实现 |
| E6 | 可计算候选中226/839、166/779在10ppm审计下理论质量冲突；库319.0舍入也会制造表面误差 | 引入adduct/formula双质量证据；10ppm不是普适默认 |
| E7 | 科学诊断把候选行自除标成100% coverage；报告门槛≥7/5而实际≥3 | 修正母集分母和实际参数事实，程序约束报告 |
| E8 | 已有CV选择、sample_qc PCA、HCA绘图、QC校正和有限trial | 补边界和接线，避免重复新建同类能力 |

调查全部来源见[REPORT](/data3/luxiang/MOA_complete/temporary_script/scientific_gap_audit_20261012/REPORT.md)。关键当前实现：`src/table_contracts.py:106`、`src/tools/step6_missing_value_imputation.py:625/681/722/872`、`src/tools/step7_batch_effect_correction.py:261/1160`、`src/tools/ropls_plsda.py:644/736/833`、`src/tools/step10_library_matching.py:175/1293/1333`、`plan/diagnostic.py:602`、`agent_c/report_insights.py:364/701/830`。

**事实校正：** `normalize_feature_table`只删除已选定的原生area/height/into定量列，不删除所有`datafile:*`属性列。原生feature_state可以仍留在部分处理表；真正问题是缺少稳定的跨生产者状态契约、部分显式列子集会丢失、下游计算没有使用该语义。修复不应建立在“normalize必然丢状态”的错误归因上。

## 3. 验收标准

| AC | 对应FR | 可观察的通过条件 |
|---|---|---|
| AC-01 | 01、11 | 同一feature/sample的detected/gapfill/missing/unknown可追溯；插补不改已观测值且不把来源改成detected；旧输入未知诚实降级 |
| AC-02 | 02 | 所有view共享可核验namespace与选集；双视图不相加；coverage分母来自实际MS2/统计/入选集合，零分母返回不可用 |
| AC-03 | 03 | 真实时间/顺序绑定样本；缺失、冲突和重复时间显式记录；元数据和原分组不被改写；blank/QC使用范围可查 |
| AC-04 | 04 | 声称留出评价时留出QC不参与学习；效果、覆盖、异常、外推与不确定性完整；A记录采用/不采用/未解的依据，不因单个QC恶化自动否决；非法预测不冒充有效校正 |
| AC-05 | 05 | 成分候选、可行秩、实际选择、曲线和理由可查；展示轴与模型容量独立，不强制四成分或K−1上限 |
| AC-06 | 06 | fixed_matrix与fold_preprocessing结果分别标注；测试fold不参与学习；选容量与评价分离；不可行返回原因而非隐式降级 |
| AC-07 | 07 | 显式adduct/formula可验证冲突在top_k前排除；库舍入正例保留；未知候选单列；拒绝与无命中原因可查 |
| AC-08 | 08 | A对当前证据缺口有有界、可核查的决策；不因文件存在就认定科学有效；无证据不编造质量量或追逐论文结果 |
| AC-09 | 09 | 方法、筛选、计数、验证、图件解释来自有效回执；错误LLM事实声明被纠正且留下审计；未执行校正不得宣称已校正 |
| AC-10 | 10 | process、contract、scientific evidence分别记录；合法阴性/未知不冒充软件失败，软件成功不冒充科学复现 |
| AC-11 | 11 | 无QC、无MS2、负离子、不同组数、样本改名与旧产物均通过对应契约验证，不依赖茶样名称 |
| AC-12 | 01–11 | 固定输入对照后完成最终源码两次预定自主main运行，所有有效产物可追溯、无隐藏失败、报告与机器事实一致；稳定性和剩余限制完整交付 |
| AC-13 | 12 | 研究目的从组成探索变为预测时，A重新评估方法与验证强度；不强制PCA/HCA、PLS-DA、QC校正或嵌套CV，省略步骤有依据 |
| AC-14 | 13、15 | 实质方法不确定性可触发有界调查；矛盾证据能产生替代解释、诊断或降级/停止；程序不要求先证实缺陷才允许取证，报告区分事实/推断/假设 |
| AC-15 | 11、14 | 多场景适应与正常/盲测语境均有验收；expert能审查任务论文，benchmark_blind不接触目标答案；改样本名称不改变事实，合法不同方法可通过 |

## 4. 最小实现策略

只改prompt、默认开启QC校正、默认四成分，均不能修复状态/泄漏/候选质量/报告事实的共同根因。采用“共享测量与范围契约先完成，独立修复注释与验证，再接A/C”的混合切片。

预计最多新增四个有明确责任的生产模块：`src/measurement_provenance.py`（状态/范围读取与验证）、`src/tools/precursor_chemistry.py`（显式formula/adduct计算）、`src/tools/plsda_validation.py`（矩阵级训练验证）、`src/tools/lcms_signal_diagnostics.py`（有界原始色谱取证）。其余扩展现有owner；不建立插件式fit/predict框架、通用科学评分器或新的Agent。

```mermaid
flowchart TD
  R[raw / mzML + 原metadata] --> X[提峰/对齐 + 提取状态 + 采集事实]
  X --> Q[检出/空白/QC诊断；必要时有界EIC]
  Q --> A[A选择流程、范围、校正和验证协议]
  A --> D[全样本发现矩阵与统计]
  A --> V[按任务需要启用验证并声明边界]
  X --> M[MS2 + 显式化学质量门控]
  D --> I[同namespace特征交集与类别证据]
  M --> I
  V --> C[C按实际事实解释/报告]
  I --> C
  Q --> C
```

## 5. D1：测量来源、数值和处理历史

**保留数值矩阵接口。** `normalize_feature_table(...) -> (frame, samples)`签名不改。生产者在任何显式列裁剪前提取状态，放在工具结果下`_provenance/`，防止CSV发现误把伴随文件当丰度矩阵。

拟议伴随产物：

- `_provenance/feature_measurement_state.csv`：宽表，首列`feature_id`，其余列为明确sample_id；值为`detected/gap_filled/missing/unknown`。MZmine DETECTED→detected、ESTIMATED→gap_filled、UNKNOWN→missing；未知token原文写审计、映射unknown。数值0本身不决定状态。
- `_provenance/imputation_events.csv`：稀疏行`feature_namespace,feature_id,sample_id,method,step_id,previous_value_origin,fit_sample_ids_ref`，只记本阶段实际填补单元。原提取状态保持，事件说明当前数值已改变来源。
- `_provenance/processing_audit.json`：版本、输入/输出view、实际过滤/扣除/插补/变换/校正、参数、实现、单位、样本范围、排除原因和状态文件位置。

XCMS使用真实峰检测/填峰归属构建状态：检测峰存在→detected，后补峰→gap_filled；仅有数值而无法证明归属→unknown。不能凭`featureValues`有限就宣称detected。其他既有提峰工具首期允许unknown，不为扩覆盖擅自猜测。

状态读取验证feature/sample身份、唯一性、枚举、namespace和输出选集；真正不匹配应失败。处理后可取原状态对应子集；只按ID连接，不按行序。Canonical handoff、kNN、校正及C均携带当前view引用与上游状态来源，不能靠递归扫旧尝试找状态。

过滤参数增加明确`presence_basis`及`qc_measurement_basis`：`detected`或`detected_or_gapfilled`。新自主计划须声明；QC原始检测精度使用detected。采用gapfilled的评价名称必须写“重新积分后QC精度”。旧直接调用未声明时保留既有finite行为并写`legacy_finite`，不能升级为原始检测精度。

kNN对任何已有有限值不改写，插补后事件计数必须与输入输出差一致。原提取完全无生物样本detected但gapfill有值的特征可保留为待核查，按明确策略进入探索或被排除，不以unknown/estimated标签无条件删除；报告展示其支持程度。

当前`fixed_background_qc`、UNKNOWN→0、所有缺失列处理分支均接入同一状态规则。若显式UNKNOWN→0，记录这是编码或模型约定，不是新检测；避免新模式与旧分支各自解释“零”。

## 6. D2：范围、身份与采集顺序

扩展现有`ArtifactRecord`，新运行manifest版本2增加`feature_views`，每项至少：`view_id,path,kind,feature_namespace,feature_ids_path,sample_ids,quantity,intensity_scale,rt_unit,measurement_state_path,processing_audit_path,parent_view_ids`。旧version1读取为缺少这些信息的兼容view，仍只读；C/diagnostic不得补造scope。

`feature_namespace`由当前run、producer step/attempt和backend feature-list identity构成。相同数字feature_id跨namespace不能连接。`feature_ids_path`是去重字符串ID清单；子集可指向选集产物，避免重复保存大矩阵。

固定kind：`ms1_full,ms2_paired,statistics_input,vip_selected,joint_selected`。候选表、模型指标和审计表使用已有非矩阵类型；新增状态CSV不进入矩阵候选扫描。MZmine用完整表/paired表与MGF的真实ID集合验证角色，不能仅依赖`quant_full`文件名。唯一MS1计数取full view；无法确定唯一full view时不可相加。

定义集合：U=统计输入，M=有导出MS2的唯一feature，S=指定筛选集合，A=至少一个通过当前证据政策的候选的feature。报告分别计算：

- MS2覆盖：`|U∩M|/|U|`；注释检索覆盖：`|A∩M|/|M|`。
- 已入选feature有候选：`|S∩A|/|S|`；已入选且有MS2的候选覆盖：`|S∩M∩A|/|S∩M|`。
- 歧义：有多个独立候选身份的feature/有候选的feature。候选身份优先完整InChIKey/明确结构标识，缺失时退到带来源标识，不能仅凭名称同义词去重。
- 某feature多个候选/类别可以重叠计数；同时给出重叠说明和unique feature总数。任何分母为0或母集未知返回`unavailable`，不能给100%或0%假值。

保留原行级“表非空率”若有消费者，只更名为`annotation_row_fill_fraction`；新`library_coverage`必须使用以上明确集合，兼容读取旧诊断时标`legacy_row_fraction`。

采集事实复用`plan/inspect_data.py::_scan_facts`已读的`run.startTimeStamp`；增加样本绑定、ISO时区规范化和顺序解析，产物为`_provenance/acquisition_samples.csv`。优先显式metadata/log顺序；时间可推导顺序但不能推导批次、独立受试对象或重复类型。时间重复/缺失/冲突保留原因与原值，禁止用文件名排序伪装观测顺序。

空白范围由A选择当前序列内/明确批次/全部可用，并记录依据、样本IDs和每feature可用数；比例过滤与数值扣除分别审计。数据表缺blank时不得重新从无关历史目录寻找。当前数据仅改近时blank带来小幅集合变化，优先作为敏感项，不扩大为自动时间加权背景模型。

## 7. D3：QC响应校正与独立评价

### 7.1 校正能力与任务适用性

是否开展QC校正及何种评价由A结合任务目的、漂移证据、QC数量/覆盖、异常样本与成本决定。需要宣称“独立评价支持改善”时必须遵守相应留出协议；描述性探索可以仅给原始QC诊断和同集变化，但结论限于该范围。没有完成留出验证不封锁其他适用分析。

现有step7支持官方R MetNormalizer及Python近似实现，但均为整表训练/同集RSD评价，且官方R失败会回退Python。先将拟合后端、重试、fallback、每feature成功/失败/未处理范围写入机器审计；严格评价模式下不把另一实现当同一算法成功。

将本轮所需Python校正helper拆为限定的`fit(train_qc, predictor_fit_scope, config)`与`transform(model, values, acquisition)`，不重写官方包。官方路径若无法对留出QC给出真正out-of-sample预测，就只报告`in_sample_only`；其训练RSD不参加独立优胜比较。

首批工程验证使用不校正baseline和一个有适用依据的校正候选，以控制实现与计算成本。生产决策中候选数、方法和评价强度由A在当前资源预算内声明；这个首批配置不成为终身一候选上限。当前五QC可计算leave-one-QC-out，每次四QC训练，但估计方差大，不能作为普适“五个足够”的规则。

### 7.2 留出QC协议

1. 冻结原提取view、feature状态、QC IDs、评价特征集定义、候选配置和预算；不看等级分离、VIP数或论文计数选配置。
2. 每个留出QC从所有学习阶段移出：检出/精度筛选、相关峰选择、插补donor、模型拟合、参数选择、QC中位数参考尺度。评价只使用该QC真实detected且有限正的目标值；缺失或补峰评价另列，不借生物样本插补成“真值”。
3. 相关峰方法每fold只从训练QC选择predictor，排除目标峰本身；不以全部生物样本或留出QC相关性选predictor。与官方全样本相关规则不同则声明`implementation_variant=training_qc_predictors`，不冒称官方等价。
4. 参数在这四个训练QC上继续调优会极不稳定；本数据首批用预定保守配置。A可作有依据的参数探索并披露选择偏倚；若要报告调参后的独立评价，需另有未参与选择的数据或嵌套验证。样本/秩不足时对应评价不可用，不把有限探索本身判非法。
5. 预测响应必须有限且>0；无效除数不能变为0并宣称成功。记录feature级失败并保持原值、输出未校正标记，或按事先声明的排除策略处理。严谨新路径不静默继承旧“非法值→0”行为。
6. 对每feature汇总留出预测残差`log(observed/predicted_response)`；baseline用仅训练QC中位数。给出配对绝对残差/平方残差、首末漂移、有效覆盖、失败和外推位置。跨feature并非独立重复，不由大量相关峰制造极小显著性p值。
7. A在比较前声明评价目标和权衡依据，至少记录总体残差变化、逐QC/逐feature分布、有效覆盖、异常QC、外推位置、校正幅度及下游结论敏感性。原“每个QC均不恶化”的Pareto规则只作为可选敏感性参考，不是程序采用门槛。个别QC恶化时可调查是否异常、是否局部失效以及整体收益/风险；除外或降低权重须保存独立理由并同时报告未调整结果。程序保证同口径、来源真实和非法值可见，A作采用/不采用/未解决定。仅浮点比较可使用`atol=1e-12`，不能把它当科学效应阈值；改变评价规则须登记新版本及选择偏倚，不能回写原实验使其通过。
8. 只有采用后才在全部可用QC重拟合正式发现矩阵；该正式模型的同集RSD单独展示，不替代上面的留出证据。探索择优后的LOO分数仍为方法选择证据，非外部独立质量保证。

零QC不能执行依赖QC拟合的方法，仍可按实际证据评估内标、明确批次或其他适用策略。1–2QC可给描述诊断；所选方法不满足训练/验证条件时该能力不可用，不升级为“所有归一化方法不可用”。QC技术最少点数与科学充分性分别记录。进样起止QC留出导致外推时单列性能，不拿内插结果替代。

### 7.3 顺序与缺失处理

默认新自主路径先记录提取状态、计算真正检测支持和原始QC质量，再决定背景/检出过滤和QC校正；log/缩放不先于需要原始正强度的除法校正。并不要求所有工具统一“先插补再校正”或反过来：若算法要求有限输入，只在训练范围内处理缺失并保留原状态，无法获得足够真实QC支持的feature不进入校正有效性统计。

增加`qc_correction_feature_audit.csv`记录输入状态支持数、真实拟合QC、校正状态、预测失效数、输出范围与原因。报告不能笼统说“全体特征已校正”。

## 8. D4：PLS-DA容量与矩阵级验证

### 8.1 三种信息不能混用

本节是A选用PLS-DA后的实现与结论约束，不要求所有非靶向任务建立监督模型。组成探索可采用适用的无监督/距离分析；候选发现可选有科学依据的统计或多变量方法；预测任务再评估容量、过拟合、采样依赖与泛化证据。是否计算容量曲线、嵌套验证和置换，按目的、声明强度和数据可行性决定，不能以未运行它们拒绝一个只作描述的合法任务。

沿用`component_selection=fixed/cv`，新增`validation_scope=fixed_matrix/fold_preprocessing`。旧直接API默认fixed_matrix保持兼容，并明确上游全数据学习限制；新自主计划须声明科学目的和验证范围。若用户要预测可靠性而只提供最终填补表，仍可分析，但不得声称已完成fold_preprocessing。

全样本发现模型输出最终VIP、ANOVA/FDR和用于图表的矩阵。容量CV曲线用于选择。性能评价引用固定容量的OOF或选择后外层OOF，分别命名。`native_ropls_Q2`继续与MOA外层Q²分列，均不叫accuracy；增加argmax one-hot预测的混淆矩阵/各类召回与balanced accuracy作为另一种描述，不用它替换Q²。

候选H上限取每个训练矩阵可行秩与样本数，而非展示轴或`K−1`。五个平衡类别的四个Y对比方向解释原分数上限，不说明PLS只能有四个X潜变量。候选选择首批沿用最大inner Q²、并列取最小H，完整曲线保留；一标准误差规则需要额外重复证据，不在样本不足时虚构误差条。

### 8.2 fit/transform与学习输入

`src/tools/plsda_validation.py`作为B内验证owner，复用step6的纯计算fit/transform helper与ropls真实预测接口。将R模板中`fit_ropls/predict_response`提取为可供既有发现路径和验证路径共用的最小helper；保持现有结果文件和固定模式数值。一次验证可批量交给R，避免每个H重复启动整套报告/原生7fold诊断。

fold模式必须有插补前数值view、测量状态、原metadata、预处理配置和处理历史。不能从最终kNN表反推出原值。以下fit只接触训练生物样本或明确独立QC校准集：

| 操作 | fit范围 | transform测试fold |
|---|---|---|
| blank比值/强度/presence特征筛选 | 训练样本；group-aware presence仅用训练标签 | 使用已冻结feature集合，不读测试标签 |
| kNN邻居数遮蔽选择、尺度及donor | 训练样本；K≤可用训练donor，自动K也在内层 | 仅训练donor填测试缺失；禁止测试样本互相做donor |
| QC校正相关峰和模型 | 独立校准QC；若规则借生物样本则仅训练样本 | 应用冻结模型；不借测试分布重新选择predictor |
| 变换/中心化/Pareto或autoscale | 无参数变换照定义；可学习尺度在train | 固定训练参数 |
| 常量/全缺失特征处理 | train决定并审计 | 相同列变换，不根据测试是否恒定改变集合 |
| 标签依赖筛选/组映射/成分选择 | 仅train；映射必须来自允许的科学设计 | 测试标签仅最终评分 |

共同raw提峰/对齐特征字典、基于全体样本制作的混合QC仍属于条件性输入；即便矩阵级学习严格隔离，也不称raw全链独立或新队列泛化。固定QC规则可作校准条件，若用整个数据集选中某校正流程，其选择影响另行披露。

### 8.3 嵌套与小样本可行性

以下针对需要报告选择后性能、且采用内部嵌套验证的任务。fixed容量：每outer fold重拟合上述学习步骤并预测。cv容量：outer train内建立inner folds，**每个inner split也重新fit预处理**，按inner OOF选择H，再用整个outer train重拟合预处理和该H，仅预测outer test。最终发现模型在全部样本上依同一选择规则另拟合，不能平均outer VIP当作最终VIP。只进行容量探索时可输出内部选择曲线并明确偏倚；有独立测试集时可采用相应训练/测试协议，不强制再套嵌套CV。

五组各三例：outer3训练各2、inner2训练各1；数学上可能拟合，证据极弱。实施前必须用真实R后端的合成5×3和当前矩阵做可行性spike，检查每fold有全部训练类、有效样本数、秩、正强度/缺失支持、ropls实际容量与预测维度。不得凭“每类1”直接宣判不可能，也不得承诺稳定无偏估计。

若无可行inner划分/H，则该嵌套评价`unavailable`并记录具体fold与原因；保留已经能算的发现/固定矩阵证据。不得悄悄改组、将选择Q²冒充outer Q²、减少类别或调整数据使验证通过。

OOF输出明确响应列、训练/测试IDs与每fold选择。Q²分母使用预先声明公式（兼容模式保留当前全局centered Y SST；新嵌套同时给以各训练fold均值为baseline的PRESS比），定义写进审计，不混同native Q²。不同定义的结果不在同列直接排序。

### 8.4 置换和VIP稳定性

新严谨模式在每次置换重复相同统计量定义、容量选择和所有标签依赖步骤。若fold是标签无关且满足训练覆盖可固定；若按标签分层，置换后按相同seed和规则重建分层fold，或采用事先声明的fold内限制置换。选择一种与交换性假设一致的协议并锁定，不能固定原分层fold却忽略null平衡差异。重复受试对象/批次存在时按真实独立单位或允许block置换；分组与进样顺序混杂且交换性无法支持时不宣称p值控制了技术混杂。

完成预定n次且每次统计量有效才给`(1+#null≥observed)/(n+1)`。失败置换保持，报告未完成；不丢失败后按幸存者改分母。原兼容模式的固定fold置换可以保留，但报告legacy协议。

VIP稳定性首批复用已存在outer训练模型，不额外数百次bootstrap：记录每feature被纳入训练特征空间的次数、可计算VIP次数、超过阈值频率、VIP分布、成对选集Jaccard及实际组均值方向。样本未被选中/特征被train过滤≠VIP=0；分母必须明确。没有预先设定稳定性阈值时输出描述，不制造stable标签。

## 9. D5：候选化学质量、索引、去重和身份

### 9.1 输入与质量计算

在`_Spectrum`末尾追加带默认值的`adduct,charge,precursor_mz_text`等元数据，避免破坏现有位置参数构造。MSP读取PRECURSORTYPE/ADDUCT及formula/原precursor文本；MGF读取IONMODE/CHARGE但不把CHARGE当作完整adduct。无adduct不默认H+。

`precursor_chemistry.py`首期支持明确中性分子式和安全adduct子集：M±H、Na、NH4、K、多电荷、明确失水/2M等；按元素单同位素质量和电子质量处理电荷。带电formula与adduct解释矛盾、括号/同位素语法未支持、未知元素返回unverified，不写猜测性解析器。负离子和多电荷有独立正例。

质量政策输入是`precursor_mass_policy=legacy_da/theoretical`与`precursor_ppm_tolerance`，附参数来源。旧API未声明保留legacy_da且降级相似谱候选；新自主计划对小分子身份推断选择theoretical并提供基于仪器质量准确度/校准或可靠通用方法的依据。仪器分辨率不能直接等同质量准确度。无充分依据仍可输出候选与误差，但证据状态为未验证，不按一个猜测ppm门槛声称可靠。

拟议参数迁移采用新增标量字段，不把既有`precursor_mz_tol_da: float|None`改成dict。旧值和旧工具直调用保持原数值分支。实现单体参数可缺来源，但A执行新theoretical计划必须有`ParameterEvidence`对应来源；运行审计区别“配置门槛已执行”与“该门槛具有质量准确度依据”。

同时记录`library_delta_da/ppm`和`theoretical_delta_da/ppm`，库原始精度、声明adduct、公式、charge、政策、门槛和来源。库舍入界只解释库记录，不扩大理论质量允许误差。理论质量合格只说明质量可行；不排除异构体、共隔离或谱库元数据错误。

### 9.2 候选生成必须修到索引层

当前`PrecursorWindowIndex`在库记录上先做绝对Da筛选；单在最终表添加理论误差会漏掉Myricetin319.0舍入正例。新theoretical模式对可解析库使用理论m/z索引；未知化学元数据使用现有库值索引并写unverified，不能与已验证候选混成同证据等级。维持确定性reference顺序与同分排序规则。

理论误差统一定义为`(query_mz-theoretical_mz)/theoretical_mz*1e6`。若p为ppm门槛/1e6，索引的理论质量区间取`[query/(1+p),query/(1-p)]`并保留浮点安全边界，随后按同一误差定义精确复核；避免索引按query换算Da、最终按reference作分母而在边界丢候选。门槛须有限且`0<p<1`，实际科学来源另审计。

统一顺序：模式/极性与身份→相应质量索引→理论/库质量门控→真实相似度和匹配峰→阈值→排序→top_k。所有可归入同类检索责任的批量分支也执行相同后处理，analog/neutral-loss结果保留独立证据类型，不能套exact身份规则后叫唯一化合物。

theoretical模式中可验证冲突排除，未知候选在单独unverified表/视图保留。top_k在各明确证据集合内定义并报告；不能让高分冲突或未知候选先占满top_k，再过滤后假称无合格候选。拒绝表记录进入窄质量窗口/评分阶段的候选和具体原因；不写全谱库笛卡尔拒绝，避免巨大日志。

`reference_library._dedup_key`目前包含结构身份/库存precursor/peaks/polarity，不含adduct/formula。增加化学兼容校验：同谱但化学声明冲突的记录不合并为首条，保留各自来源或显式冲突；支持同义名称的现有去重继续通过。记录解析/去重政策版本；只影响新运行，库文件与历史candidate不重写。实际不存在持久谱缓存时不新建缓存系统；进程缓存仅按所依赖字段核对。

### 9.3 结果兼容和可审查缺失

保留既有16列结果表及manifest附加列，不要求无关消费者全部改列序。扩展`*_candidate_audit.csv`，新增`*_candidate_rejections.csv`与`annotation_query_audit.csv`，由feature namespace/ref_id连接。审计字段包括质量状态、公式/adduct、两个误差、有效阈值、得分/峰数、检索范围、拒绝原因与来源。

每个实际query都给命中/无库窗口/分数不足/质量冲突/仅未验证/多身份状态。完整MS1中无MS2的feature由范围交集审计标记，而不是只遍历成功候选。MS2源身份已正确的回归继续保留；不因注释质量问题反向修改真实源谱。

类别按候选证据与来源展示，未知、跨类、结构不唯一单列。支持“儿茶素骨架”等层级结论，不按同质量候选默认分清catechin/epicatechin。target-decoy未执行时明确`not_computed`，不得给注释FDR。

质量冲突约束的是当前feature的身份声明，不删除调查线索。A可提出加合物/电荷解释、共隔离、校准偏差或库元数据错误等假设，指定能区分解释的源扫描、同位素、其他加合物或独立校准证据，申请有界诊断。未经新证据支持，冲突候选仍保持拒绝或未验证；有新证据时另建版本化解释/检索条件，保存原冲突，不能为命中名称直接放宽门槛。只有实际支持的能力可执行，不把可选调查列表变成本轮新增所有鉴定算法的要求。

## 10. D6：原始信号证据与A科学决策

已有trial调度与`plan/trial_quality.py`支持事实但峰宽/形状缺失时unavailable。复用该机制，在需要改变提峰路线而现有表不足以裁决时，增加有界EIC诊断helper：从当前mzML按明确极性、MS1、m/z窗口、RT窗口读取原强度，保存scan IDs、RT单位、点数、FWHM、局部基线方法、峰边界、blank/QC/样本对照。FWHM不冒充resolver完整peak duration；采样点不足标不可用。

诊断采样先声明规则：可用QC早/中/晚、序列内blank、每原组代表样本；feature按强度分位/缺失率/状态/RT分层选取。首批验证参考配置为最多200个feature，实际任务可在资源总预算内调整并记录；缺某角色不伪造样本。benchmark_blind不使用目标化合物答案选配置；expert可针对用户提出或当前数据产生的具体身份问题取证，但不能用它替代全局质量评价或声称取得盲测结果。

已观察漏峰/重复分峰/对齐问题、不同可行方法可能实质改变结果、或现有证据不足以选择参数，均可触发A提出调查问题和候选比较。无需先证明现方法错误。对提峰质量的比较使用QC、blank、真实峰形、对齐和身份等适用证据；其他问题可使用其对应指标，例如预测任务使用正确隔离的预测评价，不把提峰指标限制推广到所有专家决策。论文接近度和期望候选数量不能充当一般质量目标。

复用现有trial调度，首批测试可采用两候选、一次比较、30分钟的配置。生产资源协议由真实任务输入/运行配置持有总预算，A在额度内声明每批问题、候选数、样本/feature范围、预估成本和停止条件；B核对剩余额度并执行。结果解决原问题或暴露实质新问题时，可在剩余预算内安排下一批并版本化评价协议；无新信息的重复、自动突破总预算或以论文答案为停止条件被阻止。已有schema或控制器把“两候选/一次比较”写成固定能力上限时，改为任务配置上限并与总预算共同验证，保留旧计划兼容。

质量无法区分可以返回unresolved；A也可基于适用性、计算成本和来源可靠性作有理由选择，声明质量优劣未被证实。增加候选或调整协议并不产生额外权限，资源不足时输出已得证据与具体缺口，不静默扩大预算。

新增程序校验的是“科学义务满足或明确延后”，不是强制路线：

- 任务有QC且要宣称精度/校正：必须提供对应scope与QC评价。
- 多组监督要完整解释差异：容量fixed有来源，或cv有曲线及验证边界；两显示轴不算依据。
- 要回答样本相似性：A根据测量尺度、噪声、采样设计和研究问题选择合适的距离、降维或聚类方法，也可直接报告适用的关系统计；PCA/HCA是已有可复用选项。选PCA作QC检查时声明QC是否纳入；选现有HCA时从明确输入/成分集合导出linkage与审计，C负责描绘。未选PCA/HCA本身不构成失败。
- 要回答关键身份：必须声明MS2/谱库可用范围、质量状态与多候选限制。

这些义务在当前phase之后形成程序事实，A可以选择补实验、修改后续步骤或声明不足；复用当前replan预算与失效规则。无新证据不重复重规划，预算耗尽后不能恢复未知为通过。

计划/决策记录复用`method_trace.tool_decisions`、`ReplanRecord`和trial字段，补充本任务的科学问题、适用性、已用证据、替代解释、下一行动、成本与停止理由。程序可以校验范围、来源绑定与预算，不能凭理由里出现“PCA”“嵌套CV”等固定词认定专家决策合格；科学适用性在冻结的多场景评价中核查。

## 11. D7：实际方法与报告事实

将现有`method_audit.json`、kNN处理审计、谱库审计及manifest范围连接成C可读取的当前运行方法事实。不增加另一套独立报告真相源。每项事实带source/单位/分母/scope、observed/unavailable/failed状态；实际回执优先于计划，计划只表述意图。

程序固定渲染方法表、统计范围/阈值、候选证据、验证边界和限制。LLM可以解释已验证关系，但不能自由重写“实际匹配≥N峰”“已做blank subtraction/QC校正”“本图联合显著”“外部预测可靠”等受约束声明。扩展现有`_figure_fact_conflicts/apply_deterministic_figure_fallback`至方法与证据字段；先使用结构化claim/source引用校验，再对自然语言做辅助检测，不能只靠几个关键词保证事实。

报告另允许来源清楚的推断和可检验假设，采用`fact/inference/hypothesis`区分；复用现有interpretations结构增加声明类型、依据、替代解释与验证建议。未验证机制不写成事实，但不能仅因标注hypothesis且尚无验证就触发事实fallback。假设引用的观测若造假或身份冲突被描述成确证，仍须纠正。不得强制每条事实都机械罗列假设；仅保留对当前研究问题有价值的解释。

检测到冲突时纠正对应段、保存原文与冲突证据；未能纠正则报告`partial`，不悄悄保留矛盾后加一条笼统免责声明。图件selection直接来自PlotSpec及真实行集合，VIP-only与joint不能互换。类别图的候选行/unique-feature模式与Unknown/重叠规则标在图注和审计。

运行评价新增已有summary中的三个并列结果：`execution_status`沿用，`contract_validation`记录身份/参数/范围，`scientific_assessment`按问题记录supported/inconclusive/unsupported及证据。三者不互相替代；工具失败仍保持既有失败退出语义，合法零入选或科学阴性可完成报告。

旧报告可在单独新时间戳运行中做只读再解释，但不覆盖20261010原文件。未获授权的历史批量“纠错”不执行。

## 12. 修改范围与消费者

| owner / 文件 | 修改责任 | 必须核查的直接消费者 |
|---|---|---|
| `src/table_contracts.py`, 新measurement模块 | 状态/身份/单位和兼容读取 | step6/7/8、diagnostic、trial_quality、canonical handoff、C数据 |
| `src/tools/MZmine.py`, `XCMS.py` | 状态产生、view角色、唯一计数、源扫描映射 | MCP格式化、quality summary、artifact resolve |
| `src/artifact_manifest.py`, `_artifact_resolve.py`, `src/active_artifacts.py` | feature views、伴随引用、当前有效尝试 | executor、massomics_adapter、plot_spec、C inventory/plot_data |
| `plan/inspect_data.py`, `agent_b/artifact_bridge.py` | 采集顺序/角色与诊断接线 | A输入、B preflight、trial抽样、step7 |
| step6/7与新validation模块、ropls/step8 | fit/transform、QC独立评价、nested/置换/VIP审计 | MCP、tool_schema、preflight、A语义、C模型指标 |
| step10、reference_library、新chemistry模块 | 化学门控、索引、去重、候选证据 | 所有共用匹配分支、MCP、diagnostic、C联表/网络 |
| `plan/schema.py`, `param_domains.py`, `planner.py`, `diagnostic.py`, `trial.py/trial_quality.py` | 参数范围、专家问题/决策与科学事实、任务可配置trial预算 | CLI和Web共享planner、ActAgent重规划 |
| `agent_a.py`, `plan/knowledge.py`, `source_review.py`及共享任务输入 | expert/benchmark_blind资料边界与来源，保留既有检索 | 显式reference通道、CLI/Web、重规划、C与知识审计；不通过放开legacy解决 |
| `src/tools/lcms_signal_diagnostics.py`, MCP/catalog | 有界EIC与来源 | trial事实、A决策、C诊断图；不自动改变提峰 |
| `agent_c/report_insights.py`, `report_builder.py`, `figure_pipeline.py`, `scientific_plot_data.py` | 当前事实、图集选择、HCA派生、冲突处理 | 独立C、CLI、Web的共享转发模块 |

MCP新增/变更参数必须同步impl签名、共享schema/catalog/param_domains和planning语义；不用只改自然语言描述的“伪支持”。Web若只是转发共享实现不复制修复；只有实际重复实现的适用路径才纳入。

## 13. 验证策略与现实限制

先合成契约回归，再真实R/解析集成，最后固定当前数据控制和自主入口。每项具体断言、命令和依赖见[工作计划](/data3/luxiang/MOA_complete/docs/plans/20261012-fix-scientific-lcms-reliability.md)。无新代码时不为了出方案跑整仓或主流程。

增加AC-13–15的专家能力评价，具体S1–S8场景和观察项在工作计划EXP-7。覆盖组成探索/预测目的变化、无QC、无MS2、负离子、采样依赖/时间混杂、QC收益权衡、化学身份矛盾以及正常参考资料/盲测隔离。合成回归证明事实/接口/预算边界，冻结场景规划和代表性执行评价科学决策；允许多种方法和合理省略，不用固定计划文本、同一工具路线或论文接近度判分。报告结果必须区分已执行场景、仅计划审查和未验证能力。

科学实验预先冻结输入、配置/预算和验收；固定矩阵参数一次只改一个责任。整条新流程可以变，但不能把新旧全流程差异直接归因给单个步骤。高Q²、更多候选、接近论文计数均不是采用某步骤的判据。

关键风险：五QC与每组三例证据弱；序列时间与等级混杂，任何校正和置换都不能凭算法消除采样设计不可识别性；nested置换成本高；旧数值表无法恢复原状态；库公式/adduct本身可能错；原始EIC诊断并非标准品证据。风险对应处理是有限评价、保留未知、明确条件性和补充数据需求，不是放宽阈值或屏蔽失败。

另需防止资源配置、论文隔离和报告事实校验反过来固化专家流程：用任务预算代替永久候选数量，用expert/benchmark_blind语境代替一律屏蔽应用论文，用声明层级校验代替禁用未验证假设。这些边界由AC-13–15直接验收；两次茶样全流程成功不能单独证明MOA专家能力保持。

## 14. 方法依据

原始研究与官方文档的本轮读取用于方法边界；应用论文答案不作为当前数据的实测结果，盲测目标资料与日常任务资料按§1.2分开：

- [QC指南，Broadhurst et al., 2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC5960010/)：QC校正需独立评价，复杂模型可能把随机误差拟合成虚假精度；并非“QC越紧越好”。
- [Varma & Simon, 2006](https://pmc.ncbi.nlm.nih.gov/articles/PMC1397873/)：以同CV选择模型再报告性能产生选择偏倚，应在验证内重复学习/选择。
- [官方ropls vignette](https://bioconductor.org/packages/release/bioc/vignettes/ropls/inst/doc/ropls-vignette.html)：原生模型/指标定义；实际安装版本必须由R运行审计，不用网页版本替代。
- [MetNormalizer官方metNor](https://github.com/jaspershen/MetNormalizer/blob/master/R/metNor.R)、[SXTsvrNor](https://github.com/jaspershen/MetNormalizer/blob/master/R/SXTsvrNor.R)：multiple模式与正式输出；与训练QC变体/留出评估区分。

联网搜索入口本轮返回403，以上已通过出版社/Europe PMC及官方GitHub源直接读取；不将未能获取的资料当作已验证。

## 15. 修订记录

| 日期 | 版本 | 变更与授权 |
|---|---|---|
| 2026-10-12 | 1.0 | 基于科学链调查制定修复方案；未实施 |
| 2026-10-12 | 1.1 | 用户要求按自主性复核修改：移除固定PCA/HCA、每QC不恶化门槛和先证明错误才可调查；资源改任务配置，验证按目的启用，区分日常论文/盲测并保留可检验假设；增加专家能力验收 |
