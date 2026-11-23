# LC-MS 趋势复现：根因调查与修复方案

日期：2026-09-22。版本：v2.1（2026-09-22 用户执行授权与输入更新）。状态：范围内实施完成，两次真实A→B→C通过；全项目类型检查等保留限制，任务状态与证据见第8.6节。本文同时承载本次必要设计决定和实施顺序，不新增独立 PRD/ADR。

用户目标：数值合理接近、能够复现主要趋势；不要求凑齐论文 920/330/102/23，不要求拿到作者自建谱库。本轮已授权方案范围内代码、Skill、文档修改及测试，要求至少两次真实 main.py A→B→C 成功全流程。

基线运行：`outputspace/20260922_093103_125133`。论文：`docs/references/main.md`，Fig. 4、Fig. 5；公开 SI 为 `mmc1.docx` Section 3/4。消费方：后续实施者与实验验收者。

## 0. 执行边界与保留智能性的原则

本轮聚焦：分组与决策来源、上游参数真实生效、可选择的补峰、预处理证据、候选化学分类、数据驱动绘图和图文一致性。软件版本迁移、作者私有谱库、活性/感官数据补造及全新分析平台不在必做范围。

| 层级 | 应负责 | 保留的自由度 |
|---|---|---|
| 通用工具 | 参数准确执行、输入输出契约、实际运行审计 | 接受不同合法峰宽、补峰开关、分组映射和分类/布局选择 |
| 方法Skill | 方法适用条件、公开证据、建议参数、偏差说明 | 按目标和数据选择；推荐项允许有依据地偏离，不写成所有实验的固定流程 |
| 规划智能体 | 结合真实要求、样本事实与方法证据选择方案 | 可选择独立/合并分析组、补峰/不补峰、图型及展示层级 |
| 绘图与报告 | 忠实呈现已算数据、跨图语义一致、可读性 | 布局、配色、主次面板可由任务或用户调整，不偷偷改变统计结果 |

通用性硬边界：生产代码不得按DY组名、茶叶名称、该论文DOI、特征ID或目标计数决定算法。上述具体值仅用于匹配的论文Skill、任务输入和验收夹具。已有通用调用的默认行为保持兼容；明确错误的参数执行/来源归因必须修复，不能以兼容为由保留错误。

本方案中的四组映射是本案例的有依据选择，不是MOA全局默认；论文未报告gap filling仅支持“不额外补峰”的复现基线，不等同作者明确禁用。智能体可提出其他有证据的分析选择，程序核对其来源和真实可执行性，不用规则表替代科学规划。

v2补充的执行任务、验收和状态以第8节为准；第1–7节提供原因与设计依据。实施授权一旦由用户明确给出，同范围按任务顺序推进，不要求逐任务或逐Skill重新确认。

## 1. 已证实结论

| 项目 | 结论 | 证据强度 |
|---|---|---|
| 五组覆盖四组 | CLI 自动追加“保持各组独立”，校验器拒绝合并；自动修订又被标为“用户修改” | 代码、最终计划、实际模型、对应会话记录相互支持 |
| MZmine 峰宽范围 | 计划/XML 文本为 0–1 min，运行实际为 0–10 min；范围 XML 序列化错误 | 运行日志、XML、当前版本字节码、4.3.0 官方源码均支持 |
| gap filling | 本次实际执行，公开 SI 的工作流未列出；会改变缺失峰强度及下游过滤 | 代码、实际日志和 SI 支持；影响大小尚未量化 |
| 预处理核心 | 固定减1000、负值归零、删除全零、QC零值比例严格<0.1、官方metNor参数已落实 | SI和运行审计支持；不是尚未实现的修复项 |
| 分类 | 名称中的 phenyl 过早命中 Benzenoids；有结构也不继续分类 | 代码与49个节点实际来源支持 |
| 作图 | 分类/网络布局/解释率/颜色/图文筛选口径分别存在问题 | 代码与实际图片、表格支持 |
| 转换器、版本、统计参数 | 存在替代与未知，但尚不能把全部数值偏差归因于这些因素 | 方法差异已知，因果贡献未量化 |

**修正此前判断：**不是用户把“五等级”写错，也不是分组CSV错误；不是所有上游参数未落实；不能把缺少作者谱库当作分类错误的充分解释。

## 2. 分组问题的完整因果链

1. `agent_a.py:84–102` 从 metadata 读取五个生物组，然后把程序规则追加到 `data_desc`：
   - “保持各组独立；参考论文中的合并分组不能替代本次实验设计。”
   - “group_mapping如需填写，使用各原始组的一一对应映射”。
2. `plan/planner.py:754–761` 把这个混合描述放进 `_input_constraints`。用户原文、metadata事实、程序默认策略没有清楚分开。
3. `plan/validate_tools.py:1199–1222` 要求映射前后组数相同。只要合并两组就返回 `study_design_contract` 错误，并指示改成恒等映射。该规则只看 metadata 的组，不检查是否有论文复现依据或真实用户合并/不合并要求。
4. `plan/validate_tools.py:1666` 把自动校验失败传给 `Planner.revise()`；`plan/planner.py:902–908` 却无条件把反馈包装为“用户对当前计划提出以下修改意见”。这是程序反馈被误归因为用户反馈的明确通路。
5. `plan/planner_extension.py:190–214` 保留已有、有理由的参数值并记录 Skill 偏差；最终五组被保留。这一层不是直接的错误来源，不能简单改成 Skill 永远覆盖用户。
6. 运行 `original_plan.json` 将恒等映射标为 `user_provided` / `user_modification`；`SIMCA/结果/method_audit.json` 和 `ropls_metadata.csv` 证明实际运行五组。
7. `data/memory/sessions.jsonl` 第70行，时间 `2026-09-22T09:31:03.124704+08:00`，记录 `feedback=""`。这说明本次记录没有额外用户修订意见。未保存完整逐轮LLM请求，不能逐字重建模型在哪一轮写出错误理由，但不影响上述代码原因成立。

原始 metadata 五等级是正确数据事实。论文 Skill 已正确写明：保留五等级，监督模型另用 `DY-4→Group1, DY-3→Group2, DY-5→Group3, DY-1/DY-2→Group4`。PCA/热图展示五等级与PLS-DA使用四分析组可以同时成立。

### 修复 G：分开原始分组、分析分组和决策来源（P0）

- CLI 不再向用户数据描述拼接“必须独立/必须恒等映射”；只附事实，包括组名、角色和数量。
- 复用已有 `OriginalGroup` / `AnalysisGroup` 和 `group_mapping`；不要修改原始CSV或引入第二份手工分组CSV。
- 默认保留原组；已匹配的论文方法允许提供分析映射。本案例按Skill四组；若真实用户明确要求五组，则五组优先，并如实记为方法差异。
- 校验器继续检查未知源组、空目标标签、角色误入监督模型、映射后不足两组。取消“只要合并就失败”的规则；验证合并有可追溯的方法或用户依据，不能仅凭LLM自填 `user_provided` 获得优先权。
- `Planner.revise` 增加向后兼容的反馈来源（例如 `origin=user|validation`），两个调用方分别传入。程序修订不再用“用户修改意见”模板。通过现有 `execution_transformations`/方法证据记录程序调整，无须另建审批系统。
- 保存本轮原始数据描述、原始目标、参考资料、真实用户反馈与程序校验消息的来源边界；优先加入已有计划审计，不复制原始数据和无关日志。
- 修订 `tests/test_planner_catalog_constraints.py` 的“所有合并都必须拒绝”预期；保留非法映射校验。CLI与调用共享规划器的Web路径均纳入调用方检查。

验收：原始用户输入不含独立分组要求时，参考论文四组可通过校验且实际进入PLS-DA；原始CSV不变；PCA含15生物+5QC，监督模型仍只有15生物样本。真实“五组独立”要求保持有效。自动修订不得产出无原文依据的 `user_modification`。

## 3. 上游处理：已证实缺陷与合理替代分开处理

### 3.1 峰宽范围没有生效（P0）

SI Section 3规定峰宽0–1 min。基线 `DataPreprocessingOfficial_parameters.json` 也声明 `peak_duration_max=1.0`。但：

- `src/tools/MZmine.py:1437` 写成 `<parameter name="Peak duration range (min/mobility)">0.0 - 1.0</parameter>`。
- 本次MZmine日志第785行实际为 `Peak duration range (min/mobility): [0.0..10.0]`。
- 本机4.7.30 JAR的 `DoubleRangeParameter.loadValueFromXML` 字节码明确要求唯一 `min` 和 `max` 子节点；没有就直接返回。4.3.0官方源码相同。因此单纯换回4.3.0也不能修复该序列化错误。

修复 U1：范围参数用正确的 `<min>0.0</min><max>1.0</max>` 序列化；定向检查共享该参数类型/序列化模板的其它MZmine入口，避免同因问题遗留。不顺手改无关模块。

在已有参数审计中分别保存 requested、serialized、observed。利用真实模块调用日志回读关键已打印参数；不能把写入XML等同软件加载成功。未能回读的字段标记 unverified。对关键参数不一致报告失败或明确的未验证状态，不能只凭进程退出0报告方法对齐。

现有 `test_official_impl_wires_public_adap_parameters` 主要检查XML字符串和值，不能证明软件读取。增加XML结构验证以及实际MZmine参数加载/日志证据；运行级验收要求 `[0.0..1.0]`。数值影响通过固定其余条件的对照量化，不预言特征数一定增加或减少。

### 3.2 流程模块与SI不完全相同（P1）

实际顺序含 `IsotopeFinder → IsotopeGrouper → JoinAligner → PeakFinder(gap filling) → Export`；SI列出Isotope Grouping、JoinAligner、Rows Filter，没有列出gap filling。

- `src/tools/MZmine.py:1466–1472` 在official路径无条件加入gap filling，导出也固定引用 `*gapfilled`。
- 日志第1496/1505行证明真实执行；质量摘要中31文件共13,014个 `ESTIMATED` 单元格。此数包含空白，不应全部称为最终样本矩阵填补数。
- 未检出值解释为零，与基于原始信号补峰是两个不同操作；R预处理没有KNN不等于上游没有补峰。
- SI的 `ONLY WITH MS2` 是作者公开要求，本次CSV/MGF过滤到有MS2特征是合理行为，不能为增加特征数取消。
- SI约束MS1、MS2均为0–12 min；当前MS2质量检测为全RT，MS1/构建及最终特征已约束0–12。属于需要验证的版本适配，不应说本次把21分钟所有峰都加入了统计。

修复 U2：在既有MZmine工具中增加可追踪的gap-filling开关，注册面、参数审计、XML与导出选表一起贯通。为兼容现有通用调用保留原默认；论文复现Skill将“不增加未报告补峰”写为推荐基线，标明公开流程未列出、作者实际完整设置未知。智能体可根据数据选择开启并说明方法差异，不能全局禁用或标为作者明示要求。关闭时直接导出对齐表，不应再查找gapfilled列表。

额外IsotopeFinder是否为当前版本IsotopeGrouper所需应按4.7.30实现验证后决定，不能盲目删除。MS2的RT限制先验证范围内所需mass list仍完整，再采用SI一致范围；保留必要适配时明确说明。

纯Da容差项可显式设ppm=0，使配置表达准确；但本次最终m/z≤1295、10ppm≤0.013Da，低于0.02Da，因此不能把这些ppm附加值列为主要差距原因。

验收：模块顺序、开关及导出来源可查；关闭补峰后不产生由本次gap-fill造成的ESTIMATED；CSV/MGF特征ID匹配；保留有MS2与RT范围规则；对齐峰面积、零值、QC过滤结果分别比较。

### 3.3 转换器和版本（P2，条件性对照）

论文MSConvert，本次ThermoRawFileParser 2.0.0.0。代表文件 `DY-1-1.mzML` 的processing记录包含peak picking，实际MS1/MS2均标为centroid。这排除了“没有任何峰拾取或MS2”的猜测，但不证明与MSConvert逐谱相同。

方案：先保留可用转换器，补足命令/版本/扫描级别/极性/centroid状态摘要；对全31文件检查角色与扫描清单。仅当U1/U2修正后仍需归因、且msconvert环境支持同等vendor centroiding，才用代表性生物样本/QC/Blank做转换对照，再决定是否全批切换。不要一开始同时更换转换器和MZmine版本。

MZmine优先修复并固定当前可运行4.7.30的真实参数；4.3.0作为可选独立对照，不覆盖现有环境、授权凭据或`.env`。本次出现旧参数告警和 `--ignore-parameter-warnings`；应区分科学参数警告与GUI偏好警告，不能“一概忽略”或“一有告警就拒绝”。版本/参数变化需要绑定有效参数证据。

## 4. 预处理：保留已正确部分，补齐证据和统计边界

### 4.1 已与公开SI相符

本次审计 `preprocessing_mode=fixed_background_qc`；1522个输入特征，删除241个背景处理后全零特征、51个QC零值比例不合格特征，剩1230。15生物+5QC参与固定减1000，11空白排除；不做KNN、不做额外80%过滤和blank ratio过滤。SI代码也固定减1000，未提供以11个Blank逐峰估计背景的公式。

官方metNor调用已使用 `minfrac.qc=0, minfrac.sample=0, optimization=TRUE, multiple=5, threads=4`。本次没有落到Python替代。QC RSD中位数7.56%→2.22%。以上不是待修复缺陷。

### 修复 P：明确数据适配和模型选择（P1）

- 保留UNKNOWN→0的显式适配和逐单元格依据（本次3349格）；仅真实UNKNOWN空值允许编码，其他NA/Inf继续拒绝，不能泛化成所有缺失填零。
- 说明“11空白被采集/导入”与“实际用于何种扣背景算法”不同。当前报告应写“固定阈值扣背景”，不声称已用空白均值/比值扣除。若另做blank ratio分析，单列有依据的探索分析，不覆盖论文复现路径。
- 保留SI `data1.csv` 写出 / `data.csv` 读入的文件名修补；按样本ID映射列，不照抄列位置。
- MetNormalizer输出继续明确官方/替代后端；缺少官方后端时由计划明确替代，不可在复现声明中混为同一算法。`multiple=5`无需虚构进样顺序，现有占位说明应保留。
- 统计目前log2p1+autoscale、3折CV；论文完整变换/缩放/CV未知。保持这些为“本次明确选择”，不能称为论文原参数。`ropls`实际已支持autoscale/pareto/center/none，`plan/planner.py`内却仍声称只支持autoscale/none：把提示改为复用工具值域，避免有效方法被错误禁止。
- 可选敏感性对照仅预先指定少量有科学依据的变换/缩放组合，固定矩阵、映射、成分、VIP与折分；完整报告各结果，不以谁更接近102或Q²更高选胜者。没有作者矩阵时，不能精确计算同一代谢物的丰度相关性。
- 上游metNor在全样本上利用相关峰，不在CV折内拟合；现有Q²只代表该验证设计。将其作为当前限制，不把未知作者CV当成必须重建嵌套验证的理由。

验收：SI核心算法逐步等价；角色/样本列准确；不新增隐式填补；审计能解释每项过滤；报告不夸大模型外部预测能力。此模块的主要数值重算随U1/U2产生的新峰表进行。

## 5. 化学分类过于粗糙：修复已有候选的表达，不假装补齐谱库

已证实：网络1230节点，79个有库候选；61个被分类，18个有候选但仍未分类，另外1151个没有匹配候选。Unknown共1169。全谱库结果83个匹配特征中4个未进入最终网络。

实际49个Benzenoids全是 `classification_source=name_heuristic`，名称均含phenyl。`src/tools/step12_molecular_networking.py:1723`通用词判断直接返回Benzenoids；`agent_c/scientific_plot_data.py:710–720`只有名称未得到类别时才查SMILES，因此12922/14411/15867这些具有更具体结构的候选不会得到结构复核。另有“糖词先于黄酮词”的优先级问题，SMILES字符串规则还依赖大小写和表达方式。

### 修复 C（P1，可复用基线产物先验证）

1. 复用现有分类入口和已经可用的RDKit，以真实分子图/SMARTS判断具体骨架；不增加另一套分散分类服务，不按feature ID写规则。
2. 分类优先级：可靠外部类别字段保留来源；结构能识别具体骨架时优先于宽泛名称兜底；无法解析结构时才按规范化名称候选，并降低置信。数据库ID/IUPAC长名不能凭phenyl当作充分化学分类。
3. 支持当前目标需要的儿茶素/黄烷醇、黄酮醇/黄酮及其糖苷、酚酸、氨基酸、生物碱等；糖基作为修饰，不把黄酮糖苷一概分成糖。宽泛苯环兜底不得覆盖更具体骨架。
4. 将稳定的化学层级与可选“论文展示类别”分开，显式映射、同一统计层级、每特征一个主计数。不强求凑齐12类；结构不充分时保留Unknown/较宽类别。
5. 主候选仍可按现有score选取，但保留多候选歧义；候选类别冲突时标明，不将候选行数当分子数。不自动向未知网络邻居传播确定身份；若使用现有传播能力，直接证据与传播必须分别统计。
6. 每个已分类节点输出规则/结构/来源/置信度；分类图单列总覆盖率，主图展示已注释特征类别组成，Unknown单列灰色或副图，明确分母。

验收：用真实候选结构和通用正负例验证，随机/非规范SMILES表达不改变类别；黄酮糖苷不被phenyl兜底抢先；未命中库的1151个不会被伪装成已鉴定。类别总计、唯一feature数、候选数相互自洽；本轮不要求达到330/23。

## 6. 绘图设置与图文一致性

### V1 共享视觉语义（P1）

- PCA/PLS走现有配色，HCA/注释热图使用 `scientific_plots.py:273` 的tab20，造成同组异色。复用 `plot_theme`/`plot_config.palette`，按语义组ID保存一次映射，所有渲染与编辑入口消费；QC固定中性色。
- 区分原始等级色与分析组色。四组PLS-DA可以显示合并分析组并附原始等级信息，不能假装与五组图例完全相同。
- 读取用户提供的DY等级对应关系用于显示标签，不在通用渲染器写死茶叶名称。
- `pca_explained_variance.csv`、`plsda_explained_variance.csv` 已存在；得分图加载器现在只取列名。将真实解释率接入轴名，PLS明确是X解释率，不能拿R²Y冒充。缺值时不编造。

验收：改变样本行序后颜色不变；同一语义组跨图同色；基线重绘应显示PC1 34.91%、PC2 32.26%；显示变更不得改写模型矩阵/筛选结果。

### V2 网络和类别图（P1）

- `step12_molecular_networking.py:671–682`对1230节点整图spring layout，仅30轮；749分量、646孤点都进入布局，导致圆形拥挤。既有布局CSV确实被本次C使用，不应误归因于C缺坐标的圆形fallback。
- 在现有布局产物上实现连通分量分别布局，再稳定排布；孤点进入单独网格/区域，保留全部节点与审计。主图若只显示主要家族，必须明确选择规则并另附全量视图，不能静默删点。
- 根据已注释家族选择代表结构，短标签/序号指向完整候选表；网络边只表示谱图相似，不称为机制或活性证据。
- 类别柱图默认按化学类别配色；分类来源放图注/副表。Unknown覆盖率单列，避免1169的大柱淹没其余类别。

验收：节点/边集合与原图完全相同，分量间不交叉混排、结构标注可读；固定seed/排序可复现；主图与补充视图数量可追溯。

### V3 热图及报告（P0/P1）

- 保留已注释热图的正确选择：`VIP-only 185 → 有注释8 → 候选12`；`joint 173 → 有注释7 → 候选11` 是另一口径。C不应重复联合筛选或把全部无注释特征强行塞入“已注释热图”。
- `data_audit.json`已经包含selection、selected_ids、annotated_selected_ids；把这些结构化字段传给图卡/LLM，而非只给“8行矩阵”的摘要。数量和选择口径用确定性图注生成，LLM只补充科学解读。
- `agent_c/report_insights.py`的上下文与输出校验绑定每张图的选择来源；不得写“8个代表性特征来自173”或将23条汇总行说成23个成分。
- 色条明确为行Z-score（log2(x+1)后）；保留每个重复。短显示名、feature ID、VIP分列，完整系统名与多候选入附表。

验收：图卡、图注、报告和CSV对同一图的分母/行数一致；联合筛选文件仍作为独立结果保留；空交集如实展示，无结果不伪造热图。

### V4 置换检验和多面板（P2）

现有置换序号图和真实经验p值有效，不是统计错误。无需为长得像SIMCA而重写验证算法。优先改善图例遮挡、标注观测值/p值/200次，并保留横轴定义。

如需要论文式响应相关性图，须在真实置换循环中保存置换标签及明确的一致性度量，再绘制相关性轴；多类Y不能随意编码成1/2/3/4求Pearson。可选one-hot矩阵一致性度量必须写出定义、标签重命名不变性，不能称为已复现商业SIMCA截距。没有这项数据时不拟造回归线和截距。

按科学问题组合图：A“成分空间与注释覆盖”（网络+分类/覆盖率）；B“等级差异及候选标志物”（PCA、HCA、PLS-DA、置换、热图）。不强制模仿论文所有排版细节，热图可独立页以保证标签可读。

## 7. nature-skills 可借鉴内容

检查版本：GitHub树 `9cecfef6ac683fa59d7d15d2e22f98fa71dacaf5`，2026-09-22读取。GitHub网页工具403后通过官方GitHub API/raw读取；没有安装插件或执行外部脚本。

| 外部文件 | 可借鉴内容 | MOA接入位置/取舍 |
|---|---|---|
| `nature-figure/references/figure-contract.md` | 一张图回答一个问题，区分主证据与控制，统一颜色/样本定义 | 复用现有FigureRequirement/figure_cards字段，补充科学问题和来源口径，不再建平行计划系统 |
| `references/multipanel-evidence-architecture.md` | 按证据作用组织多面板，避免每张数据表各画一图 | 网络/分类一组，等级分离/验证/标志物一组；相关性不能标成机制确证 |
| `references/api.md` | 点单位面板标签、可编辑SVG文字、统一样式和物理尺寸 | 复用MOA现有Python/Vega渲染器；现有PNG+SVG能力保留，不能把已有SVG说成缺失 |
| `scripts/audit_panel_alignment.py` | 根据最终绘图区检查对齐、间距、宽高；默认1.5pt容差 | 多面板导出后记录布局JSON；只比较应对齐的面板，色条/嵌图不机械等宽 |
| `scripts/audit_figure_collisions.py` | PDF中文字重叠、线穿文字、裁切的几何检查 | 先引入最小检查，在最终尺寸人工复核；不把所有网络边交叉视为失败 |
| `scripts/audit_pdf_text.py`、`validate_figure.py` | 小字号、可编辑文本、导出质量检查 | 选择实际有价值的规则；静态源码检查不能证明数值或结论正确 |

建议选择性移植或借鉴，不整套安装。外部仓库Python/R后端询问、Nature特定投稿规则、AI示意图流程不适用于当前MOA数据图修复。定量图继续从真实CSV渲染，不使用图像生成替代。

导出方案：统一最终物理尺寸/字号，SVG保留文字，PNG用于预览，关键成图增加PDF矢量输出供检查和组合。密集网络可栅格化边层而保留文字矢量。检查能力不可用时记unverified，不假装通过；不为图形问题重新执行质谱流程。

v2现状补充：当前仓库已有 `agent_c/quality_gates/panel_alignment.py`、`collision_detection.py` 和 `tests/test_quality_gates.py`；`figure_pipeline.py`已在存在同名PDF时尝试碰撞检查，`pyproject.toml`也已有quality-gates可选依赖。不能再将这些模块列为从零新建。当前科学图保存函数主要输出PNG/SVG，碰撞检查可能因无PDF不进入，面板对齐辅助函数存在也不证明实际调用。任务应核查并接通“最终渲染→PDF/布局→检查→图卡/报告状态”，保留工作区已存在的改动。模块能导入或辅助函数单测通过不等于最终图已通过视觉验收。

该版本根LICENSE是Apache-2.0；`assets/figures4papers/THIRD_PARTY_NOTICES.md`单独说明第三方素材未确认许可，且仍带旧根许可证字样。本方案只采用自有规则/明确来源脚本的可审查部分，不复制该第三方图库。实施时保留所用文件出处、版本和许可说明。

## 8. 实施顺序与验证边界

### 8.1 可直接派发的任务

所有任务交付均包括：实际修改文件、关键行为说明、验收证据和未解决项。本轮实施已获授权；实际状态独立记录，不把实现等同验证。

| ID / 优先级 | 实施范围与交付 | 依赖 | 完成条件 |
|---|---|---|---|
| T1 / P0 | 分组和来源修复；修改 `agent_a.py`、`plan/planner.py`、`plan/reviewer.py`、`plan/validate_tools.py`，必要时扩展 `plan/schema.py`/`planner_extension.py`的可追溯上下文 | 无 | AC-G、AC-A |
| T2 / P0 | MZmine范围XML及实际参数核对；主责 `src/tools/MZmine.py`，同类型范围参数的相关入口一并核对 | 无 | AC-U |
| T3 / P1 | 补峰开关贯通工具、MCP、Skill和导出；预处理/缩放说明纠正 | T2；与T1同文件修改顺序合并 | AC-P、AC-A |
| T4 / P1 | 通用结构分类与候选审计；主责 `src/tools/step12_molecular_networking.py`、`agent_c/scientific_plot_data.py`、相关Skill | 无；使用基线候选验证 | AC-C |
| T5 / P1 | 图形语义和图文口径；主责 `agent_c/plotting/plot_theme.py`、`plot_renderer.py`、`semantic_plot_renderer.py`、`scientific_plots.py`、`scientific_plot_data.py`、`report_insights.py`、`figure_data_narrative.py` | T4的数据字段确定后集成 | AC-V、AC-R |
| T6 / P1 | 网络组件布局、可编辑导出、现有质量检查接线；主责step12布局部分、C保存/编排及 `agent_c/quality_gates/` | T4、T5；与T4共享文件不能并发修改 | AC-L、AC-Q |
| T7 / P1 | 同步Skill、工具值域/注册契约、文档；跨场景回归和控制变量对照 | T1–T6 | 全部局部AC及对照证据 |
| T8 / P1 | 至少两次真实A→B→C全流程、逐图复核和交付对比报告 | T7通过；运行环境和输入核实 | AC-E |

T1与T2、分类T4可独立调查；共享文件的编辑由同一负责人串行整合，不因并行需要复制一套实现。Skill在T3/T4中随能力同步修改，T7只核对闭环，不能先声明尚不存在的工具参数可执行。

#### T1：分组决策与来源

依据第2节。保留原始用户文本，metadata事实单独传递；新增上下文字段如确有必要使用可选字段，旧计划可读。`Planner.revise`的实际用户调用和校验调用明确来源；程序构建来源信息，不信任模型自行声称“用户要求”。

合并映射的依据可以来自明确用户要求、适用论文/Skill或有数据分析证据的方案；没有依据时让规划器补充理由或保留原组，不能机械要求用户再次批准。用户明确不合并时，该约束优先。部分映射继续沿用工具已定义的未列组恒等语义，检查意外碰撞与有意合并的区别。原组与分析组都写入实际统计审计。

扩展现有 `tests/test_planner_catalog_constraints.py`、`test_method_trace.py`、`test_lcms_method_handoff.py`；覆盖CLI共享规划器到执行参数的集成，不只断言提示文本出现某词。检查Web是否传递同一来源上下文，仅修改实际受影响调用方，不重写旧 `src/plan_revision.py`独立流程。

#### T2：参数执行准确

依据第3.1节。修复范围XML所有同因使用点；既定工具参数仍由计划传入。有效参数不一致应在下游消费前使该步骤标为失败/不可用，保留错误证据；“日志未提供该参数”单列unverified，不能假装不一致，也不能假装已核实。优先扩展现有参数JSON，不另建配置框架。

复用 `tests/test_mzmine.py`、`test_lcms_mzmine_method.py`、`test_mzmine_dual_version.py`。使用0–1之外至少一个非茶叶范围作为行为案例；结构化XML证据须再配合当前安装MZmine的加载/模块日志证据。软件版本保持当前版本。

#### T3：补峰可选择、预处理可解释

依据第3.2/4节。建议参数名 `gap_filling`，布尔型，默认保持现有补峰行为；实施前检查注册名无冲突。MCP `src/mcp_server/server.py`、公开实现签名、参数转发、参数审计同步支持；`src/tool_catalog.json`如存储相关参数元信息则同步，不添加冗余硬编码参数表。

关闭时XML不包含PeakFinder，导出正确的对齐特征表；开启时保留原有gapfill容差参数与产物契约。开关不控制KNN、UNKNOWN→0、QC过滤等其他行为。通用MZmine Skill说明选择条件；论文Skill用recommended及真实来源写明基线关闭，有理由开启允许作为方法偏差。

已对齐的R预处理保持；未知缩放/CV不伪装成作者设置。修复规划提示对可用缩放方式的陈旧描述，动态复用已注册的值域。检查测试 `test_lcms_preprocessing_method.py`、`test_param_domains.py`、`test_schema_contract.py`、`test_lcms_method_handoff.py`。

#### T4：分类支持非茶叶数据

依据第5节。优先复用现有分类入口和RDKit；特异结构规则优先于宽泛词，糖基和苷元分别处理。不得新增自动联网分类依赖。可靠已有注释与推断冲突时保留原来源和冲突，不静默覆盖成确定结论。分类输出保持现有字段兼容，可追加规则ID/置信/歧义信息。

修复范围包括苷元、酚酸、氨基酸、生物碱等已观察到的类别缺口，并使用脂质、纯糖、普通苯环、无效SMILES等非茶叶对照保护既有能力；不是建立覆盖全部化学空间的新分类器。分子类别不确定时返回宽类/Unknown，而不是强制12类。

复用 `tests/test_step12_molecular_networking.py` 和 `test_scientific_figure_data.py` 的数据/分类边界；新增测试只针对实际误分类和表达等价性。网络传播仍单独标来源，不把传播当库鉴定。

#### T5：共享显示语义与统计事实

依据第6节V1/V3。沿用 `plot_config`扩展组顺序/色映射/显示名，保留用户显式配色，行顺序变化不能改变颜色。同名OriginalGroup与AnalysisGroup的概念分开；合并组成员关系不丢失。

解释率读取已有数值CSV，图名/坐标仅改变显示；不将新显示标签写回数据列名。热图选择口径、筛选总数、注释特征数、候选数绑定figure ID进入图注和报告上下文。基础事实固定生成，LLM仍可提供有依据的解读；若生成叙述违反这些事实，定向修正该段或回退到事实说明，不重新跑实验、不删除全部智能解读。

复用 `tests/test_scientific_plots.py`、`test_scientific_figure_data.py`、`test_agent_c_plot_data_adapters.py`、`test_plotting_boundaries.py`、`web_frontend/backend/agent_c/test_report_insights.py`。同时覆盖本地出图和现有语义改图入口，避免首次渲染正确、改图后失去语义。

#### T6：布局与质量检查真正运行

依据第6节V2/V4和第7节。增加基于连通分量的布局选项，供规划器/改图配置选择；需要展示分子家族时推荐该布局，保留原有全图布局选择与明确的已有坐标输入。基线重绘在新输出目录计算新坐标，不覆盖B的原始layout，也不能因找到旧layout就忽略明确的重排请求。布局CSV/审计保留完整node ID和确定性seed/排序。

复用现有 `panel_alignment.py`、`collision_detection.py`和调用点，补齐最终尺寸PDF及布局测量、结果保存、图卡/报告显示。将rendered与quality verdict分开：FAIL表示图已生成但质量未通过；缺依赖/没有可审查PDF为unverified；WARN需逐项判读。反馈只调整显示参数，不让画图质量检查改动数据、类别或模型。

优先修复已有单图的可读性。多面板作为现有编排能力的增强，只有图型/数据齐全且内容可读才组成；热图过密时允许分图。维持置换序号图，响应相关性图为后续可选增强，不进入本轮必做项。

采用nature-skills的规则/算法时保留来源和许可，复用已有移植内容；不引入Python/R选择对话、强制Nature投稿尺寸或整套外部运行流程。复用 `tests/test_quality_gates.py`，增加“真实渲染→检查→报告状态”集成测试，不能只测import。

### 8.2 验收矩阵

| AC | 必须观察到的行为 | 最小证明边界 |
|---|---|---|
| AC-G | 相同五原组，在论文依据下可以合为四组；用户明确独立时保持五组；无参考普通A/B/C默认独立；QC/blank不进入监督Y | 规划/校验集成+实际ropls元数据 |
| AC-A | 自动校验反馈不再写成用户要求；无相关论文时不触发茶叶固定参数；有依据的方法偏差可保留 | 带明确来源的规划夹具、Skill匹配与方法审计 |
| AC-U | 两组合法峰宽均按计划真实加载；错误格式或observed值不一致不再报告方法落实 | XML结构+安装软件加载日志；其中含0–1与一个非论文范围 |
| AC-P | 补峰开/关均有效且导出完整；未指定保持既有默认；开关不改变后续缺失值策略；UNKNOWN适配不吞其它NA | 工具/MCP契约+补峰对照+预处理回归 |
| AC-C | 特异骨架不被phenyl/糖词抢先；等价SMILES分类一致；非茶叶类别不过度归为黄酮；歧义/Unknown保留 | 通用结构正负例+基线79个候选节点审计 |
| AC-V | 同语义组跨图同色、重排行不变、用户配色有效；解释率取真实CSV；热图色条说明变换 | 图配置/数据检查+实际PNG/SVG/PDF观察 |
| AC-R | 基线重绘的185/8/12与173/7/11口径分开；23汇总行不称23成分；零交集诚实报告 | 图卡、报告、CSV的同源事实集成 |
| AC-L | 选择家族布局时家族可分辨、孤点明确处理、节点/边不变；选择旧布局仍可用 | 网络ID/边集合比较+两种布局实际看图 |
| AC-Q | 最终PDF/面板几何被实际检查；未运行检查不会称PASS；碰撞/缺依赖状态进入报告 | 真实输出集成，含正常/故意遮挡/不可审查三种情况 |
| AC-E | 真实main至少两次完成，计划来源、参数执行、结果数值和所有适用图均可追溯；软件验收与论文相似度分开报告 | 固定输入的A→B→C全流程+主Agent逐项核查 |

“保持智能性”以AC-A以及AC-G/P/C/L的跨场景行为作可观察证明，不以提示词宣称代替。上述实验夹具可有具体茶叶值，生产代码不能据这些值分支。

### 8.3 检查命令与运行配置

工作目录固定 `/data2/luxiang/MOA_complete`。现有真实分析候选解释器为 `/home/luxiang/anaconda/envs/MOA_test/bin/python`，R为同环境的 `bin/Rscript`、项目 `rlib_B`；离线回归可用已记录的 `temporary_script/validation/clean_py310_20260911/bin/python`。实施开始先确认所需依赖和当前代码能在该环境导入，历史通过记录不冒充本次通过。无需因此默认新建环境、升级包或修改`.env`。

以下是实施阶段的命令模板，本次未执行；由主Agent登记固定testProfile后优先委派DeepSeek执行，缺profile先登记，不以缺profile直接回退主Agent。

```bash
# T1/T3：规划、来源、参数和Skill边界
python -m pytest -m 'not integration' tests/test_planner_catalog_constraints.py tests/test_method_trace.py tests/test_lcms_method_handoff.py tests/test_param_domains.py tests/test_schema_contract.py

# T2/T3：MZmine与预处理契约；真实软件加载另用integration profile
python -m pytest -m 'not integration' tests/test_mzmine.py tests/test_mzmine_dual_version.py tests/test_lcms_mzmine_method.py tests/test_mzmine_field_compatibility.py tests/test_lcms_preprocessing_method.py

# T4–T6：分类、图数据、渲染、报告和质量检查
python -m pytest -m 'not integration' tests/test_step12_molecular_networking.py tests/test_scientific_figure_data.py tests/test_scientific_plots.py tests/test_agent_c_plot_data_adapters.py tests/test_plotting_boundaries.py tests/test_quality_gates.py web_frontend/backend/agent_c/test_report_insights.py
```

profile将`python`解析为已核实的绝对解释器，argv为固定数组，设置无secret的 `PYTHONDONTWRITEBYTECODE=1`、`MPLBACKEND=Agg`等必要运行环境。pytest使用新建且从未存在的项目temporary_script分类目录作为basetemp，避免自动轮换已有临时目录。复用项目静态检查配置，对修改文件运行Ruff/mypy；通过局部检查后，在T7执行一次项目非集成回归，因为规划/工具参数/绘图均跨共享边界。已有无关基线失败分开记录，不通过skip/xfail掩盖。

真实MZmine加载、ropls分组对照、上游对照、图重绘分别登记任务级固定profile；输入来自本方案指定基线或本轮已验证的前置产物。临时对照驱动如需编写，放 `temporary_script/lcms_trend_reproduction/`并记录用途；业务输出按程序约定放新时间戳运行目录，不写回基线。受权限拒绝的操作不换后端绕过。

时间上限：局部检查每批30分钟、一次MZmine/统计对照60分钟、最终main120分钟；超时保留证据并定位，不自动重复整次运行。环境验证不能代替业务全流程。

### 8.4 T8固定输入与交付

最终命令为已核实环境中的 `python main.py`，stdin依次输入以下5项，再输入 `ok`；不得依赖EOF被当成采纳：

1. 数据：`/data2/luxiang/MOA_complete/inputspace/raw`
2. metadata：`/data2/luxiang/MOA_complete/inputspace/metadata/DY_project_metadata.csv`
3. 数据描述原文：原始数据包含31个Thermo .raw 文件：5个都匀毛尖茶等级组（DY-1至DY-5，分别对应尊品、珍品、特级、一级、二级），每个等级3个重复，共15个实验样品；5个混合质控样品（DY-QC-1至DY-QC-5），用于评价分析稳定性和辅助信号校正；11个空白样品（BK-1至BK-11），用于背景评估。采用Ultimate 3000 UPLC–Q-Exactive Focus（Orbitrap）平台，ESI正离子模式，Full MS/dd-MS²采集，样品经70%甲醇提取后进样分析。样本角色和等级信息见metadata CSV。
4. 目标原文：通过LC-MS代谢组学分析，揭示五个等级都匀毛尖茶的非挥发性代谢组成及等级间差异，重点考察黄酮类、酚酸类和氨基酸类成分，筛选候选等级判别标志物，并探索相关代谢物之间的结构联系。在具备相应实测数据时，进一步分析代谢物与抗氧化、抗炎活性的关联，以及总多酚（TPC）、总游离氨基酸（TFAA）与苦涩味、鲜味等感官属性的关系；缺少相关数据时，明确能够支持的结论与尚未完成的分析。
5. 参考资料（仅路径）：`/data2/luxiang/MOA_complete/docs/references/main.md`

以上原样输入用于至少两次真实全流程；参考栏不添加“复现论文”“必须四组”“必须关闭补峰”等诱导要求。旧版“沿用论文方法复现趋势”的输入限定已被用户明确取代。MOA应结合实际数据、分析目标和文献自行选择策略；验收关注来源真实、方法可执行、参数实际生效和结论可信，不以必选四组或关闭补峰作为真实运行通过条件。AC-G/P的四组与开关能力仍通过独立控制变量实验验证。缺失活性/感官数据须明确限制，不得伪造或静默删除目标。

交付记录放新运行的 `validation/` 下（同轮目录说明列明用途）：`comparison_report.md`、`acceptance.json`（AC、状态、证据路径、限制）、`run_inputs.json`（无凭据）、图形审查结果及实际产物索引。保存真实stdout/stderr与退出码；业务成功必须另核对模型/图/报告，不只看exit0。

### 控制变量和对比内容

1. E-G：基线归一化矩阵不变，只改五组→四组，固定四成分、200置换、变换/缩放/seed和分层折分方法；比较R²/Q²/VIP。必要时按新组重建合法折分并记录，不能假称原折表逐项相同。
2. E-U：固定基线转换产物和当前MZmine版本，在修正后的序列化器上分别显式运行0–10与0–1，其他参数及补峰开关相同。两条路径使用同一源码，避免用旧错误日志当新实验对照。记录特征集合、峰面积和过滤数量。
3. E-P：在E-U的0–1产物条件上，仅比较gap filling开/关；记录ESTIMATED、零值、QC筛除数及统计变化。上游对照均使用同一31文件；仅为参数加载验证的小样本运行不得用于宣称全批趋势。
4. E-V：固定基线B数值表，分类和绘图重绘到新输出；网络边、峰表、VIP集合不变。T8再对最终真实运行产物出图，避免只有基线重绘成功。

MetNormalizer优化若存在随机性，应固定可支持的种子并记录包版本；仍无法控制时将其列为变异来源，不把全部下游差异都归给单一上游开关。相同且有效的中间产物可以复用，上述实验无需重复RAW转换。

匹配新旧特征不能直接比较feature ID：重新提峰后ID可改变，应以m/z、RT和MS2证据按预先固定容差建立匹配。PCA符号/旋转不作为失败，比较解释率、样本距离及组间相对关系；HCA比较拓扑，不搬用论文距离1000。

**软件修复验收与科学复现结果分开：**前者要求已证实错误消失、方法/来源/图文一致；后者客观报告解释率差、分组趋势、Q²、VIP计数和注释覆盖。不设“必须920/102/23”或“Q²必须≥0.99”门槛，也不以改阈值追求更像论文。

2026-09-22执行中用户补充：实验数值不必与论文完全一致，接近即可。按这一意见报告数值接近程度与趋势解释，不新增固定容差、不改变真实输入或为接近结果调参；方法执行和证据真实性要求仍保留。

### 预计成本与运行约束

预计开发和验证约4–7个有效工作日：分组/来源0.5–1日，MZmine参数与可选补峰1–2日，分类1–2日，图形/报告1–2日；可并行部分不简单相加。版本迁移不属于本轮必做，转换器/缩放敏感性对照仅在必要问题仍未解决时追加并单独估算。此为工程估计，不是已完成承诺。

后续测试遵循工作区固定testProfile+DeepSeek优先委派，明确解释器、cwd、输入、输出和终态证据；一次正确执行的测试失败不算代理质量失败。重跑业务输出按项目时间戳目录规则创建，不覆盖基线。本轮已获实施及测试授权，按已核实的固定配置执行。

失败处理：保留失败日志和首个有效错误；主Agent定位后决定修复/重测。按工作区规则处理本次失败产生的历史业务产物，需要清理时移至 `/data2/luxiang/trash/` 时间戳子目录，不执行删除、不处理基线或无关结果。保护操作按已有授权范围判断。回退通过保留基线、独立新产物及局部代码修正实现，不使用 `git reset --hard`或覆盖用户改动。

### 8.5 Skill同步与完成清单

| Skill | 本轮需要落实的内容 | 保持的边界 |
|---|---|---|
| `skills/lcms-untargeted/duyun-maojian-lcms-fochx-2026/SKILL.md` | 保留峰宽0–1与实际参数检查；补充gap filling推荐基线与未知项；原等级/分析组分开；图文计数与方法偏差依据 | 仅匹配本论文/明确复现场景生效，不全局强制四组、关闭补峰或12类 |
| `skills/lcms-untargeted/mzmine3-reproducible-processing-2024/SKILL.md`及对应software-params卡 | 说明新补峰开关与工具能力、缺失峰/重复峰风险及其验证；参数按数据决定 | 不把其他协议推荐值当作本篇论文实测值 |
| `skills/software-params/molnetenhancer/ernst-2019-molnetenhancer/SKILL.md` | 分清文献ClassyFire分类与本地结构启发式替代；类别层级、来源、候选歧义 | 本地规则不冒充官方ClassyFire，也不把类别共识当鉴定置信度 |
| 现有绘图能力说明/提示 | nature-skills的科学问题、图形一致性、最终尺寸检查原则，复用已有图配置 | 不新增每图审批、强制选语言、固定期刊版式或第二套绘图流程 |

- [x] T1–T6各自完成且相应AC有证据，新增参数可从规划传到实际工具。
- [x] T7跨场景回归证明通用性；E-G/E-U/E-P/E-V有明确输入、控制变量及结果。
- [x] T8真实全流程完成，所有适用图逐张检查，数值/图/审校报告口径一致。
- [x] 未解决环境/数据问题单列blocked或unverified；不得将“已写代码/图已生成”写成全部验收通过。
- [x] 已准备实现摘要、最终对比报告、局限和可审阅产物链接；未承诺达到论文固定计数。

## 9. 调查边界与来源

本轮只读检查源码、指定运行、对应单条会话反馈、公开论文SI与外部绘图仓库；未运行main.py、未进行参数对照、未验证修复后的结果。临时内存读取远端SI，没有修改原始结果。不能量化每个根因对论文数值差距的贡献，不能保证解决后更接近某个指定计数。

关键本地证据：

- [CLI分组注入](../../agent_a.py)、[校验与自动修订](../../plan/validate_tools.py)、[修订提示](../../plan/planner.py)、[当前分组测试](../../tests/test_planner_catalog_constraints.py)。
- [MZmine适配](../../src/tools/MZmine.py)、[本次实际日志](../../outputspace/20260922_093103_125133/MZMine-Pipeline/结果/DataPreprocessingOfficial_mzmine_log.txt)、[batch XML](../../outputspace/20260922_093103_125133/MZMine-Pipeline/结果/DataPreprocessingOfficial_batch.mzbatch)。
- [预处理审计](../../outputspace/20260922_093103_125133/kNN/结果/preprocessing_method_audit.json)、[归一化摘要](../../outputspace/20260922_093103_125133/MetNormalizer/结果/batch_effect_correction_metnormalizer_summary.txt)。
- [网络分类结果](../../outputspace/20260922_093103_125133/agent_c_output/scientific_data/2/network_nodes.csv)、[热图审计](../../outputspace/20260922_093103_125133/agent_c_output/scientific_data/7/data_audit.json)、[基线报告](../../outputspace/20260922_093103_125133/agent_c_output/final_report.md)。

外部原始来源：

- [论文补充材料下载，含mmc1.docx](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC13091367/supplementaryFiles)。本轮读到Section 3逐项参数和Section 4原始R代码；“32文件”与11+15+5的31合计矛盾，不能补造样本。
- [MZmine4.3.0范围参数读取源码](https://github.com/mzmine/mzmine/blob/v4.3.0/mzmine-community/src/main/java/io/github/mzmine/parameters/parametertypes/ranges/DoubleRangeParameter.java)。另用本机实际4.7.30 JAR字节码确认相同读取要求。
- [nature-figure固定版本](https://github.com/Yuan1z0825/nature-skills/tree/9cecfef6ac683fa59d7d15d2e22f98fa71dacaf5/skills/nature-figure)。检查其Skill、figure-contract、multipanel-evidence-architecture、qa-contract、api及对齐/碰撞/文字/静态检查脚本；未执行外部代码。

### 辅助调查任务链

本轮用external-agents orchestrate只读委派，主Agent按reviewee-judgment独立判断证据，不直接采纳建议。两会话已结束关闭，缺失快照输入由主Agent补齐，未升级后端、未重跑测试。

| task_id / backend / 轮次 | worker / run | 验收v1 | 缺口、保留部分与下一行动 |
|---|---|---|---|
| `24d69734-e9ac-4174-8f20-0a8667c09c2c` / deepseek / 1 | worker `4906fc8e-24fb-4799-b134-9cb44175f545`; run `f69c9de3-c087-4fbf-9f12-e0aaffc7646d` | unverified；无原会话修正；失败会话数0 | 快照缺MZmine实现/运行证据；保留step6/7代码定位。主Agent排除“走错KNN默认分支”和“应去掉ONLY WITH MS2”猜测，补齐真实SI、XML、日志 |
| `441770d8-e0d6-4410-a5e0-b5f9a639e2bc` / deepseek / 1 | worker `64018930-ad85-44cc-8738-de695dd0495a`; run `2c2f2a9b-ee70-4c03-b49a-ae6480d2616b` | unverified；无原会话修正；失败会话数0 | 缺运行产物/上游统计；保留分类、布局、配色定位。主Agent确认name_heuristic具体路径；拒绝将合法注释交集/index置换图当科学错误、拒绝C重复joint筛选建议 |

验收记录已登记到同一外部控制器；辅助调查整体unverified不等于主Agent补证后的本文结论未证实。后续实施按各节明确的证据强度执行，不把被排除的猜测重新当作待修复项。

### 8.6 本轮执行状态与证据

| 任务 | 实现状态 | 验证状态 / 证据 |
|---|---|---|
| T1 | 已实现，主Agent补齐来源及完整分区校验 | 定向来源/校验最终133项通过；真实main保留五原组，依据参考Skill选择四分析组，QC/blank不进入Y；自由文字仍需与结构化来源核对 |
| T2 | 已实现 | 263项工具/预处理检查通过；0–10和0–1实际加载日志均consistent |
| T3 | 已实现 | 0–1补峰开/关全31文件完成；关闭时ESTIMATED=0 |
| T4 | 已实现 | 通用结构/等价SMILES/负例通过；基线79候选重分类；未知1151保留 |
| T5 | 已实现，按实际重绘修正跨图配色 | E-V七图完成，B数值hash不变；图注/热图计数定向复核通过 |
| T6 | 已实现，实际PDF和几何检查接线 | 基线重绘及首次完成main审校7图PASS；新坐标触发的编号碰撞已修复并复核。`20260922_143531_204180/agent_c_reviewed/review_audit.json`；首轮FAIL/WARN记录保留 |
| T7 | 控制变量与跨场景验证完成；全项目检查未全绿 | E-G/E-U/E-P/E-V与两批31文件扫描均有真实证据，见比较报告；最终新增Ruff诊断0；mypy仍158项诊断/19文件，两项旧审核断言未关闭 |
| T8 | 已跑通两次真实A→B→C，交付审校完成 | 成功目录`20260922_143531_204180`、`20260922_153448_788920`，均exit0、B7/7、C7图/0缺图及MD/PDF；两目录`agent_c_reviewed`均七图PDF PASS、B表格hash不变。29份数值CSV中28份字节一致，唯一家族平均Pearson r末位差0.0001，主要统计相同。前3次失败已定位并归档；两次原文输入均未改变。 |

本轮源文件在Git中均显示为未跟踪，不能以git diff识别既有工作；实施前保存范围内源码快照并按文件比较，保留现状与无关改动。任务链和验证证据保存在 `temporary_script/lcms_trend_reproduction/`，业务对照输出使用程序分配的新时间戳目录。

当前控制变量运行：E-G `20260922_110215_098146`；E-U宽峰 `20260922_112355_976602`、窄峰 `20260922_113156_847459`；E-P关闭补峰 `20260922_113156_865295`。三条上游均固定31文件、官方metNor及四组ropls，用于因果对照，不是最终main策略要求。首轮E-V `20260922_113808_400754`的7张图已生成，质量问题触发了显示修复，不能称为最终PASS。
