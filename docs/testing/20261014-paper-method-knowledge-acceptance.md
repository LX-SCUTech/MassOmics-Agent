# Paper method knowledge 实施验收

## 第三批当前结论（用户补充原文）

2026-10-14。**知识整理仍为partial**，可达用户新增主文的当前声明已实质核查，缺失证据保留；科学reference_execution/transfer_evaluation仍unverified，按本阶段排除，不作为完成条件。第二批以下章节保留为历史快照，以本节和当前处置清单为准。

- 在原113处置项中增量更新8项：黄山毛峰、金花白茶、DeepMASS2024、GSEA、GNPS2016、MetDNA、MS-DIAL、MS2LDA；各自绑定当前Skill hash、PDF身份、真实方法页和具体缺口。DeepMASS2026单独登记方法包，不伪造旧处置项。`round3/disposition_merge.json`记录路径。
- 黄山主文证明MRM共用标准为半定量、Fisher protected LSD，不能写独立绝对定量或Duncan。金花主文恢复确实有decontam/阴性对照的事实，同时保留靶向4重复与SI3列、电压/极性、响应定义、ng/mL到茶质量换算冲突；不补数值。
- GSEA正确主文包含数学Appendix：p=1/1000次/至少15基因和特定报告FDR已核，本地预排序fgsea/BH不等价作者表型标签置换/经验FDR，不自动注入。MetDNA同位素four与[M]–[M+4]矛盾保留；MS-DIAL近零归一化与OnlineMethods、MS2LDA历史motif与本地VB差异、GNPS2016网络/库阈值分开补核。
- DeepMASS.pdf是2024-10-15修订预印本；DeepMASS2026是独立正式论文DOI10.1016/j.xplc.2026.101976，不冒预印本v2。分别核主文Methods与当前源码组件差异，10ppm论文默认不替换MCP内50ppm；模型/结构库/部署image和评分公式歧义继续保留。GNPS.pdf是2020FBMN，GNPS2016.pdf才是2016目标；AutoTuner.pdf9页为主文非SI，不重复有效旧核查。
- 新增`data/paper_expert_methods_20261014_v3/`9个有范围的不可变文档和注册，旧12注册/正文保留，共21，默认启用空。每包绑定实际消费正文hash、审核报告hash、locator、版本；应用来源不改身份。通用v3的28正文/56片段/索引未改。
- 仍缺5篇LC应用与另3篇GC应用正确主文、指定软件SI及部分来源真正未报告值/本地能力映射。准确题名/DOI/影响见`docs/maintenance/paper-method-source-downloads.md`；用户表示未出现文件暂无法免费下载，保留gap，不重复索取已得文件，不将pending冒充完成。

来源记录：`temporary_script/paper_method_knowledge/round3/{application_review,software_review,deepmass_review}.json`；处置清单保留113行，科学状态不提升。软件检查结果见本节后续实际报告，旧95项focused tests及24项检索仍是既有证据；本次不重复pytest/检索/24分钟全套，无关既有5失败不扩修。


日期：2026-10-14。依据 [设计](../design/20261014-paper-method-knowledge-repair-design.md) 与 [工作计划](../plans/20261014-fix-paper-method-knowledge.md)。本文记录软件、知识准入和科学验证的不同边界，最终执行结果持续补充。

### 第三批必要软件检查实际结果

已执行 `/home/luxiang/anaconda/envs/MOA_test/bin/python temporary_script/paper_method_knowledge/round3/verify_round3.py --new-registrations data/paper_expert_methods_20261014_v3/registrations.json`，cwd本项目、timeout120；**退出0，pass，failures为空**。真实报告及日志见 `temporary_script/paper_method_knowledge/round3/software_checks/round3_report.json`、`round3.log`。

85份Skill格式/稳定name、5份机器声明79条解析与拒绝错误注入通过；21包实际消费正文验证，新9绑定审核报告及当前正文/Skill hash，旧12正文hash保留；显式只读所选文件、默认不读、盲测零读取和generic拒绝全部通过。通用v3正文hash与既有检索版本一致。未重复pytest/索引检索/全回归，不证明算法科学等价性。

## 第二批当前结论（同日继续）

用户再次授权继续，并提供正确MZmine2024/MetaboAnalyst5协议PDF。本批已补核此前可达资料遗漏与两篇完整协议的当前卡声明，**整体知识整理仍partial**：7LC应用正确完整Methods、部分软件SI/论文版本、本地算法映射仍有具体缺口。科学执行/复现/迁移仍unverified，依本阶段排除，不作为欠交验收项。

### 本批实际产物

- 原113处置项保持，更新36项增量来源状态/locator/scope/gap与当前hash。与上一批不同，12应用卡（10篇不同论文）都取得官方PII的有效SI并按内容核查；部分仅结果表，不批准完整方法。正确SI+题名/PII身份边界记录，不以200/文件存在自动批准。
- MZmine2024正确用户PDF55页：1–45正式正文、46–49 ExtendedData、50–55 Reporting Summary图像页；核LC/LC-IMS P1步骤1–25与72条当前决定/参数记录，恢复有条件protocol_start及正文/SI不同数值；GC/imaging仅流程/排除，完整IMS/脂质规则/所有XML字段不声称全部批准。
- MetaboAnalyst5正确PDF29页：正式文章1–27、Reporting Summary28–29；四分支/Boxes1–4/Steps1–65/Tables1–3和单独官方SI核对当前卡声明。持续污染峰只在优化排除、不删raw；平均谱信号5%筛除、4.3ppm例、top10%历史平台default及本地算法合同分开。
- 用户最先提供的MetaboAnalyst.pdf/MZmine.pdf分别为2024MetaboAnalyst6/2023MZmine3平台文章，身份单独绑定；不以平台短文替代协议。所有用户原PDF未改，hash记录在user_supplied_source_identity.json。
- FBMN2020正确出版社SI与原文job参数补核。AGP/NIST的3个实际FBMN响应数值确认，classical/upstream OPENMS响应不冒FBMN；EDTA/IMS若论文链接与当前响应workflow/description冲突则保留冲突，不批准。SI过滤min2 occurrences/isotopes的低丰度/分级样本损失明确，不设置作者结果数量目标。
- centWave4个AdditionalPDF/MZmine2唯一XLS/MZmine3 SupplementaryCode12XML完成指定范围核查；旧案例另一套SNR/prefilter并存，结果表非默认；selected=false/未选module不当实际值。
- 55参数卡保留上一批有效范围，7实际修改：OpenMS2机构作者终稿与SI已取得；AssayR图2、DreaMS SI粗体最优、MetNormalizer补充图/进样表、DiGuida附件身份差异、DeepMASS官方文档/论文区分、MetaboAnalyst6用户PDF。RT等未明确单位保持unknown，官方软件文档不能填预印本缺失事实。
- 12应用卡首屏/决策/metadata/JSON与SI已得事实同步，避免末节补证据但第一屏仍说未知。祁门SI有Optimus/R4.0.4/pareto/200置换/cor.test；五产区AA/多酚两采集梯度；金花校准与跨模态重复；乌龙标准表名称/MW/formula/CAS冲突；其他SI主要结果表不升级全Methods，蓝靛果GC-MS/SIM平台仍未证明。

### 新版本消费与审核

新增 `data/paper_expert_methods_20261014_v2/` 6个不可变专家文档：AutoTuner-v2、FBMN-v2、MZmine2024-v2、MetaboAnalyst5-v2、祁门SI-v1、五产区白茶SI-v1。与原6共12注册，默认启用仍空；只读明确选中的ID，盲测在读文件前排除。祁门/五产区保留application_paper且完整主文缺口，源类型不改成通用。

旧6实际消费正文/注册保留；当前Skill是可变维护资料，旧skill_content_hash是历史审查指纹，不要求后来Skill等于旧正文。新6绑定本次实际消费bytes/currentSkill/review报告hash和范围；旧任务版本不静默升级。泛型v3的28正文/56片段和审核manifest/索引未修改。

### 必要软件检查真实结果

原生Codex按明确命令执行 `/home/luxiang/anaconda/envs/MOA_test/bin/python temporary_script/paper_method_knowledge/round2/verify_round2.py`，cwd项目、120秒timeout，**退出0**：

- 85 Skill单头/YAML/稳定name/无BOM；5机器声明Skill79项分类与不可执行值不注入。FBMN/AutoTuner整正文hash因补件变化，但机器声明blockhash与旧冻结正文一致，不重复参数测试。
- 12实际方法包默认不读、expert只读取被选正文、blind读取前拒绝、实际模型参考文本消费/来源hash通过；旧6冻结hash与此前快照匹配，新6与当前Skill及review报告hash匹配，全部不进入generic_only；科学状态保持unverified。
- 113清单当前正文hash/scope/locator或general审核链接、77处review正文hash、208处source/owner/PDF hash通过。首次inventory补核5general gap空，主补准确分层说明后窄核退出0；首次log/JSON保留_1，不把它称科学验证阻塞，无非证据产物需移动。
- 不重复95项聚焦pytest或24开发检索：实际消费代码、通用正文/索引及机器声明未变，复用仍有效证据；没有全回归/科学工具/教程/原始数据执行。

软件/来源结果及实际退出码/命令/日志在 `round2/software_checks/execution_record.json`、`round2_report.json`、`inventory_source_report.json`，主Agent独立读取确认，不用worker完成状态代替验收。

### 仍需具体来源

- 7LC应用主文（乌龙白桑叶、五产区白茶、黄山、金花、祁门、海胆、武夷）仍需完整Methods；10应用论文主文整体缺失，5GC流程只局部附件范围，蓝靛果平台未知。已取得附件不重复向用户索要；准确题名/DOI/需要字段见下载清单。
- AutoTuner TableS2/S4、DeepMASS v1/v2目标Methods/SI、GSEA2005正文/SupportingText仍不可达；CAMERA、GNPS2016、MS-DIAL、MS2LDA、MetDNA、bi-Gaussian的指定附件/表仍缺或仅部分；实际attempt和准确文件名在round2/parameter_review.md/.json。
- 都匀私有库/作者中间表/完整参数锁版、本地组件/替代与源算法等价仍有缺口；不补造数据/单位/默认值，不在本轮重写科学算法。

[可由用户补齐的下载清单](../maintenance/paper-method-source-downloads.md)只要求合法论文PDF/附件，不需要账号密码或原始LC-MS数据。对已经取得完整协议的原“主文不可达”状态明确由本段替代；下方上一批结论为历史范围，不作为当前缺口重复索要。

## 当前续修结论（2026-10-14）

本轮已完成所有处置项的准确登记、可得证据的实质核对及必要纠正，**全量论文方法知识整理仍为部分完成**。判断依据是正确Methods/SI/版本与映射的具体缺口，而不是原文下载数、pending标记或软件测试绿灯。

| 本轮范围 | 实际结果 | 证据 |
|---|---|---|
| 全部处置 | 113项：85 Skill、28 RAG正文；原96项保留身份与旧path/baseline，补4通用Skill及13新RAG来源；scope/hash/下一行动完整 | `docs/maintenance/paper-method-knowledge-inventory.tsv`、`continuation/inventory_summary.json` |
| 80原有论文Skill | 核心12卡、应用13卡、其余55参数卡全部实际处置；65项有实质主文/SI限定范围，15项只身份/摘要/平台 | `core_review.json`、`application_review.json`、`parameter_review.json` |
| 其余55参数卡 | 52取得正文/合法作者稿并核查主文方法和关键参数；3未取得正确目标全文；5份SI另按具体范围核查 | `parameter_review.json`的55 entries、原始快照与访问记录；不批准全卡/全部SI |
| 应用卡 | 都匀正确全文+SI核对；7LC卡撤销缺正确Methods支持的固定配方；5GC仅身份/平台，其中蓝靛果GC-MS/SIM未证实 | 正确SI附件MD5匹配PMC XML；`application_review.json` |
| 通用RAG | 28份集中决定正文/56消费片段；workflow8、method_param40、figure_report8；来源/owner与消费hash分别绑定 | 当前 `data/paper_method_knowledge_20261014_v3/`；原v1/v2保持 |
| 专家方法包 | 6个真实范围审核包注册，默认不启用；都匀保留application_paper，SI-only包不称整篇协议完成 | `data/knowledge_config.json`；正文固定v2/expert_methods；hash及范围随任务快照 |
| 科学执行/复现/迁移 | 本轮全部unverified，依用户本阶段排除，不作为完成条件 | 未运行main.py/LC-MS/参考数值/独立迁移，不索要或使用原始LC-MS数据 |

### 实际整理与纠正

- 修正海胆/蓝靛果DOI、黄山正式刊年、11处参数卡PMID与2处PMCID错配；错源不支持参数，正确原文不可达时撤销数字背书和强方法触发。
- AutoTuner估计器0.005Da、centWave ppm、标准品RT5s、两表重叠20s分开；Credentialing同位素混合输入及旧API/现代组件边界明确。
- FBMN核对一个GNPS原作业XML，把构网与谱库参数、观测余弦/定量R²分开；MZmine2024只批准官方批处理附件范围，RT/IMS resolver、selected/disabled、不同高度与加权cosine严格分开。
- MetaboAnalyst5 SI TableS1核对历史软件默认/仪器起点/秒单位；fwhm仅Matched Filter，不能进入centWave；主协议未获全文的操作数字撤销。
- 都匀全部卡内参数与正确SI Section2–4核对；min_search_range_rt0.05撤销，CE/NCE、31/32、data/data1冲突保留，商业SIMCA/GNPS与本地替代明确。
- BPCA单变量与PCA/PLS-DA策略、NeatMS已报告120点/margin1/5扫描、JESTR损失权重/训练超参、EigenMS论文与本地近似、bi-Gaussian分母等实质修正；相关/替代关系不注入本地算法。
- RAG补检测率与对齐独立证据，核对空白比值方向、gapfill测量状态、KNN供体与训练折、PCA/统计/谱库/富集输入背景；官方事实、本地合同与派生解释区分。

### 本轮必要软件检查（真实结果）

专用解释器 `/home/luxiang/anaconda/envs/MOA_test/bin/python`。用户本轮禁用DeepSeek；已加载external-agents Skill说明Claude暂禁，使用原生Codex分工。三项审核交付与测试执行均由主Agent独立读取关键正文、代码及机器证据后验收，执行记录见 `continuation/delegation_review.json`。

- 5个聚焦测试文件（parameter合同、method packages、knowledge context、真实默认索引、generic policy）：**95通过，0失败/错误/跳过，退出0，12.500秒**。JUnit/log为 `continuation/software_checks/focused.xml` 与 `focused.log`。
- 新包来源准入：28来源/56消费片段逐hash匹配；改正文拒绝；6专家包默认空、明确expert才读、blind读取前拒绝；应用不准入generic。真实规范参数声明5卡、71+2+2+2+2要求分类核对，相关/替代/未知不注入。MCP名/签名来自实际注册装饰器AST，未调用后端；不将此静态参数名检查当科学单位转换。
- 临时检查脚本首次错把Python函数名当注册名，KeyError，已修正decorator名称提取；无非证据产物，无需移动。首次日志保留，不称生产代码失败，不重跑95测试。
- v2真实检索失败：negative7因转换正文含centWave词而跨阶段误命中，退出1；不改冻结用例/阈值，v3收紧转换证据范围后只重测必要release/retrieval。仅失败index_copy移入trash，日志与report保留，映射 `software_checks/trash_map.json`。
- v3检查退出0：**24冻结开发用例，16正例全部首位命中、8负例全部无命中**；recall=1、MRR=1、no_answer_false_accept=0。完整指标同时保留：precision@3=0.333333、returned_precision=0.46875、returned_coverage=0.8125、metadata_completeness=0.666667；旧协议traceability_rate=0不作可追溯性结论。不是独立held-out评估，重复/非gold片段仍影响精确率，不把命中率写成普遍检索有效性。
- 最后内容检查退出0：85卡格式/稳定name/无BOM双头，113行当前hash/scope/定位或通用证据路径，55卡69来源快照及55owner hash、13应用hash一致，5参数Skill79条要求hash与v3检查快照相同。检查脚本首轮将4通用Skill误要求逐行locator，已按真实general路径及可达审核链接修正，首记录保留；无非证据产物需移动。具体结果见 `continuation/software_checks_v3/final_content_check.json`；索引/5参数声明hash未变化，不重复pytest/检索。
- 原全回归未解决5项保持原记录，不重复24分钟全套测试，不扩展修复无关算法、阈值、路径或夹具。此处95通过不等于全仓全绿。

### 未完成的具体证据

1. 7LC应用：乌龙桑葚、五产区白茶LC、黄山毛峰、金花白茶、祁门红茶、海胆、武夷岩茶仍缺正确Methods/SI（机构/出版社/官方索引实际尝试及响应逐项存档），因此没有批准它们完整方法包。5GC卡本阶段只身份/平台边界，GC流程参数未审核；蓝靛果GC-MS/SIM仍未证实。
2. DeepMASS预印本两个版本、GSEA2005、OpenMS2正文未取得；只身份/摘要卡，未用其他文章补参数。missForest作者稿/期刊版差异、各论文未审核SI与版本/本地映射逐条存于parameter_review.json，不批量approved。
3. MZmine2024与MetaboAnalyst5主协议全文订阅限制，只核对正确官方SI范围；AutoTuner SI TableS2/S4、FBMN其他job/SI、MZmine2/centWave部分additionalfiles及其他参数卡命名附件未完整核查。
4. 都匀私有谱库/原中间表/GNPS作业未公开，MetNormalizer版本commit、统计完整变换/缩放/CV未知，原文/SI冲突未擅自消解；来源卡可整理，但精确方法等价仍有缺口。

可得内容已经进行了实质方法/参数审核；上述来源缺口和未核范围可直接追溯到实际记录。全量知识整理不能判全部完成；科学验证未完成独立列出，依本阶段要求不阻塞此次知识处置交付。

## 已实施范围（上一窗口记录）

- 既有81项Skill和15条RAG逐项登记处置、修改前/当前hash及来源/参考执行/迁移状态。修正重复frontmatter、BOM、错误来源身份和注释层级；相关/替代方法显式标识，未经原文核验不晋级。
- 新增输入工作流、统计验证、谱图证据、参数迁移四项通用Skill；与自主决策Skill共五项通过当前通用来源审核。
- 新包 `data/paper_method_knowledge_20261014/` 包含26条知识：workflow 4、method_param 18、figure_report 4。继承15条已绑定来源的一般知识，新增11条当前MOA代码合同。后者不是论文方法的独立科学验证。
- `data/knowledge_config.json` 选中新包；CLI/Web A、重规划与C复用任务知识快照，避免进程环境串任务；旧发布包保留。来源/版本变更显式失败，缺旧任务记录严格回落通用且标未核查。
- 参数声明区分论文示例、协议起点、工具默认、推断及未报告；相关/替代方法和未报告值不自动注入。MCP注册合同检查与科学合理性分开；MZmine `workflow=official` 需明确选择。
- 新增最小持久专家方法包注册/启用能力，复用既有参考输入与PlanDocument。未启用不读文件，明确启用需来源审核和hash匹配，任务快照固定版本，盲测读取前排除。默认没有批准或启用应用论文包；这不等于所有既有论文已完成学习。

## 验收矩阵（上一窗口范围）

| 条目 | 当前结论 | 证据/限制 |
|---|---|---|
| AC01 清单 | 已完成 | 96行 [处置清单](../maintenance/paper-method-knowledge-inventory.tsv)，原文缺失项明确pending |
| AC02 入口/并发上下文 | 合同检查通过 | `test_knowledge_context.py`、Web/C相关回归；不代表真实main全流程 |
| AC03 专家包/盲测隔离 | 合同与实际提示消费检查通过 | 13项方法包测试，初始模型消息/重规划均观察到正确消费；默认没有批准应用包 |
| AC04 参数证据 | 合同检查通过 | `test_paper_method_contract.py`、`test_lcms_method_handoff.py`；保留单位说明不等于自动科学单位转换 |
| AC05 阶段/平台 | 开发检索检查通过 | 24项固定用例含alignment命中和跨平台/阶段排除 |
| AC06 Skill完整上下文/格式 | 合同检查通过 | Skill加载、摘要优先边界、BOM/选中全文回归 |
| AC07 发布知识/引用 | 已构建并切换 | 新包manifest/hash审核；旧包未作为写入目标，运行检索用副本 |
| AC08 三个参考流程 | 未全部完成 | P2完整入口因官方sacurine缺m/z、RT而阻塞；较小矩阵后端对照另列，不能代替完整入口。P1/P3未完成冻结参考执行 |
| AC09 独立迁移 | blocked/unverified | 用户确认没有学习来源之外的独立LC-MS输入；已有论文原始数据不满足此项 |
| AC10 检索评估 | 开发烟测完成，独立评估未完成 | 8方法/参数、4workflow、4figure、8负例；未人工独立复核/未按来源形成held-out分组 |

## 实际检查证据

专用解释器：`/home/luxiang/anaconda/envs/MOA_test/bin/python`。DeepSeek外部后端在运行前启动失败，按已加载插件规则回退原生代理；该基础设施阻塞不计质量拒收。详情见 `temporary_script/paper_method_knowledge/delegation_record.json`。

- 聚焦回归第4轮：285通过、0失败/错误/跳过，退出码0，24.559秒；`focused_4.log`、`focused_4.xml`。此前失败已定位并保留日志/XML；本次临时产物移入trash映射见执行记录。
- 24项开发检索：退出码0，16个可回答均命中指定证据、8个负例均无命中。recall=1、MRR=1、no_answer_false_accept=0；precision@3=0.3333、returned_precision=0.71875、metadata_completeness=0.6667。`traceability_rate` 为旧协议指标，此v2报告的0不作科学可追溯性结论。指标按当前实现原样报告，不能只报告命中率。见 `retrieval_v2/report.json`。
- 全非集成回归：退出码1，3997项、3978通过、13失败、5跳过、1预期失败，1481.150秒。`all_1.log/xml`。本轮相关7项夹具适配后追加验证另列；XCMS路径误命中另以中性临时路径复查通过。不重跑完整24.7分钟测试，未称全套通过。
- 方法包独立检查：13/13通过、0错误/跳过，退出码0，9.099秒，`packages_1.log/xml`。作者预估14，实际以JUnit13为准。追加方法包/知识语境/Web/盲测/参数/C相关9文件：118/118通过，退出码0，17.070秒，`package_final.log/xml`。
- RF/C专家记录及CLI失败副作用适配检查：16/16通过，退出码0，15.943秒，`final_related.log/xml`；包含缺任务记录时即使环境legacy仍不读应用画风的反例。全套原13失败中的7项因此消解，加上XCMS中性路径复查1项，剩余5项未通过。
- 真实矩阵后端参考对照：使用官方sacurine全部183样本/109特征，R 4.4.3、ropls 1.38.0；原始资产hash和参数/seed/容差运行前冻结。生产矩阵后端与直接R拟合/预测比较通过，退出码0：预测183×2最大差异 `2.949e-17`、VIP109差异0、模型审计1×10差异0。见 `reference_ropls_fold_sacurine/run_manifest.json` 与 `reference_ropls_fold_sacurine_execution_2.log`。同矩阵拟合/预测只用于实现等价比较，不证明预测泛化；不算完整P2、P1/P3或迁移通过。首次完整入口缺坐标及下层脚本字符串断言失败均保留日志，失败新输出移trash，未改数据/容差。
- 静态检查：受影响生产文件最终Ruff报告144项（初次150）；尚未证明均为历史问题，不作全绿主张。mypy初次因模块重复路径中断，明确包基址检查8文件报告14项（Chroma接口类型、Optional/集合推断、PyYAML stubs等）。新方法包实现与测试Ruff通过；新实现mypy通过。22个生产Python文件AST检查通过。不为本轮任务批量整理无关代码。
- 发布一致性：5项通用Skill的当前正文hash、27处本地代码owner绑定均匹配；见 `package_consistency.json`。正文改动需重新审核；owner后续改动需维护者重审，此检查不表示自动验证科学效果。

## 尚未证明与后续条件

全回归未解决5项（不把“本轮未改”当作已证明基线通过）：

- `test_lcms_mzmine_method::test_official_impl_passes_rt_and_pairing_without_silent_loss`：假执行返回空CSV列表，已有完整MS1出口校验拒绝；本轮未修改MZmine生产实现。
- `test_method_trace::test_run_summary_includes_method_trace`：假执行结果缺 `trials`，已有run_executor读取该字段；本轮未修改run_executor。
- `test_plan_review` 与 `test_plan_revision` 的两项阈值失败：旧测试认为p=0.9必非法，现有工具专属算法值域允许0–1。本轮未改该值域，不以推荐阈值代替合法合同；旧测试修订需另按其目标核查。
- `test_version_check::test_relocated_diagnostic_help_from_other_directory`：未解析兼容软链接的data2路径与resolve后的data3路径不一致，本轮未改诊断脚本。

另 `test_xcms_mass_grouping` 的目标词禁止断言命中了测试临时路径中的 `paper_method_knowledge`，改用 `/tmp/moa_20261014_xcms_contract` 后原断言1/1通过；未修改生产R脚本或断言。CLI Memory替身和C专家记录夹具已按真实知识边界适配，修复后证据另列。

全量论文/SI的数值逐项核验仍未完成。已核对FBMN/AutoTuner原文身份、MSI鉴定等级；MZmine2024协议全文不可达，错误PMC候选被排除，正确oolong原文仍缺。见 `temporary_script/paper_method_knowledge/SOURCE_REVIEW.md`。

Paper2Agent的参考输出验证不能由“加入Skill和RAG”替代。本轮不运行 `main.py`，不宣称RAW全流程、原论文结果复现或新实验迁移通过。待取得独立数据和metadata、采集条件、明确科学问题后，才能按AC09验证迁移；原论文数据可另外用于参考复现。

### 第三批追加来源关联一致性检查

不重复已通过加载检查；另运行`round3/verify_consistency.py`作纯字节关联核查，退出0/pass/errors为空（证据`round3/software_checks/consistency_report.json`与`consistency.log`）：113条清单当前正文hash、14条审核正文/本地代码hash、17条审核来源hash、2条审核摘录hash、11份用户PDF及11份摘录hash均匹配。重复引用分别计检查记录，不冒充独立来源数；这是关联一致性，不是身份/科学重新批准。
