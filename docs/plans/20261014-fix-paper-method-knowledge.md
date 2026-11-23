# Work Plan：MOA Skills/RAG 论文方法知识修复

## 第三批当前结论（用户补充原文）

2026-10-14。**知识整理仍为partial**，可达用户新增主文的当前声明已实质核查，缺失证据保留；科学reference_execution/transfer_evaluation仍unverified，按本阶段排除，不作为完成条件。第二批以下章节保留为历史快照，以本节和当前处置清单为准。

- 在原113处置项中增量更新8项：黄山毛峰、金花白茶、DeepMASS2024、GSEA、GNPS2016、MetDNA、MS-DIAL、MS2LDA；各自绑定当前Skill hash、PDF身份、真实方法页和具体缺口。DeepMASS2026单独登记方法包，不伪造旧处置项。`round3/disposition_merge.json`记录路径。
- 黄山主文证明MRM共用标准为半定量、Fisher protected LSD，不能写独立绝对定量或Duncan。金花主文恢复确实有decontam/阴性对照的事实，同时保留靶向4重复与SI3列、电压/极性、响应定义、ng/mL到茶质量换算冲突；不补数值。
- GSEA正确主文包含数学Appendix：p=1/1000次/至少15基因和特定报告FDR已核，本地预排序fgsea/BH不等价作者表型标签置换/经验FDR，不自动注入。MetDNA同位素four与[M]–[M+4]矛盾保留；MS-DIAL近零归一化与OnlineMethods、MS2LDA历史motif与本地VB差异、GNPS2016网络/库阈值分开补核。
- DeepMASS.pdf是2024-10-15修订预印本；DeepMASS2026是独立正式论文DOI10.1016/j.xplc.2026.101976，不冒预印本v2。分别核主文Methods与当前源码组件差异，10ppm论文默认不替换MCP内50ppm；模型/结构库/部署image和评分公式歧义继续保留。GNPS.pdf是2020FBMN，GNPS2016.pdf才是2016目标；AutoTuner.pdf9页为主文非SI，不重复有效旧核查。
- 新增`data/paper_expert_methods_20261014_v3/`9个有范围的不可变文档和注册，旧12注册/正文保留，共21，默认启用空。每包绑定实际消费正文hash、审核报告hash、locator、版本；应用来源不改身份。通用v3的28正文/56片段/索引未改。
- 仍缺5篇LC应用与另3篇GC应用正确主文、指定软件SI及部分来源真正未报告值/本地能力映射。准确题名/DOI/影响见`docs/maintenance/paper-method-source-downloads.md`；用户表示未出现文件暂无法免费下载，保留gap，不重复索取已得文件，不将pending冒充完成。

来源记录：`temporary_script/paper_method_knowledge/round3/{application_review,software_review,deepmass_review}.json`；处置清单保留113行，科学状态不提升。软件检查结果见本节后续实际报告，旧95项focused tests及24项检索仍是既有证据；本次不重复pytest/检索/24分钟全套，无关既有5失败不扩修。


日期：2026-10-14。类型：fix。版本：1.0。
状态：基础实现已完成，2026-10-14继续执行M2/M3知识整理；本轮用户排除main.py、LC-MS分析、参考数值实验与独立迁移。AC08/AC09不作为本阶段完成条件并保持unverified。
设计与证据：[详细设计](../design/20261014-paper-method-knowledge-repair-design.md)。以设计§6 AC01–AC10验收；本计划不改变现有科学可靠性设计和安全约束。

## 1. 执行原则

先完成有证据的修复，再扩展论文学习；来源不足项独立pending，不卡住可执行工作。每阶段交付实际修改清单、检查结果和未验证边界。不能用代码测试、索引条数或模型自评替代科学复现。

已有MCP优先复用；Skill负责决策，RAG负责证据，PlanDocument负责可执行步骤。通用知识与论文特定设置分别准入；新任务结果来自当前数据。

## 2. M0：建立精确处置清单

来源：设计§3、§5；AC01。依赖：无。

- 全量登记81个Skill和现用15条RAG，不只记录高优先级案例。清单保存到未来`docs/maintenance/paper-method-knowledge-inventory.tsv`；当前不生成虚假已审核清单。
- 字段：asset_id、path、content_hash、kind、paper/resource_identity、method_relation、declared_source、source_access、issue_id、priority、action、source_check、contract_check、reference_execution、transfer_evaluation、evidence_path、owner、next_action。
- 初始状态取当前事实，只有本轮能证明的填confirmed；原文未读填pending_source。记录全工作树基线，保留用户改动；当前仓库大量文件为untracked，不能仅靠git diff判断本轮范围。
- 阅读61个参数卡PDF声明，定向检查真实资产；不把“本项目路径不存在”记成“全文不存在”。原始provenance.json保留为导入记录。

交付：完整清单、现用/未启用/旧库资源图、首批P1–P3参考数据资产清单与可达性。
通过条件：所有96项有处置状态和下一行动，缺来源项明确列出；不要求原文全部找到才进入M1。

## 3. M1：修复统一知识上下文

来源：设计§4.3–4.4；AC02、AC03。依赖：M0资源图。

- 扩展config现有解析责任，解析task context、policy、资源与审核清单、启用方法包，避免CLI/Web/C各自猜路径。
- 更新agent_a.py与web_frontend/backend/agent_a/massomics_planner.py；将同一有效上下文贯穿C报告/作图检索与Web C。
- benchmark_blind强制通用来源与Memory隔离；expert显式论文使用受控任务参考。既有generic_only默认不静默变legacy。
- 将任务清单显式传递到准入边界，防Web并发修改全局环境；缓存绑定资源/审核/策略身份。
- 统一发布索引只读与运行副本；旧计划上下文缺失标记unverified，使用严格通用兜底；缺资源保留错误状态。

测试复用/扩展：`tests/test_rag_resource_config.py`、`test_generic_knowledge_policy.py`、`test_autonomous_knowledge_boundary.py`、`test_expert_analysis_context.py`、`test_agent_c_rag.py`、`test_web_scientific_feedback.py`，并覆盖实际Web loader，不仅mock config常量。
预期：同一配置四入口一致；两任务交错调用不串manifest；blind目标材料在读文件和模型调用前被拒绝；expert指定合法论文可用。

## 4. M2：修正知识身份与内容

来源：设计§4.1–4.2、§5；AC01、AC04、AC06。依赖：M0；发布依赖M1。

- 先修oolong来源错配、wuyi注释等级、MZmine双正文、黄山BOM、autonomous-lcms旧引用；原文访问失败的事实留pending，不能仅改措辞宣称已核实。
- 62参数卡按direct/component/related/alternative分类，优先设计§5.1列出的14组；去除跨方法自动参数背书，保留有用比较知识。
- LC-MS应用Skill拆方法与结果，记录原文位置、实验特定设置、迁移条件和能力差距；不把湿实验、外部平台和私有库列为MOA已实现。
- 顾问Skill保留；首批可执行流程使用规范YAML/JSON映射到真实MCP参数，明确单位与not_reported。绑定关系与实际registry核查，工具名称相同不等价于方法一致。
- 规范Skill摘要和稳定ID/别名；修改Skill后重算审核hash，来源已核验与流程已验证分别标记。

测试：复用`test_skill_library.py`、`test_skill_library`相关参数卡测试、`test_method_trace.py`、`test_lcms_method_handoff.py`、`test_schema_contract.py`；新增只覆盖后置边界丢失、BOM/双头、related_method参数误用等实际回归。
通过条件：来源未完成项不可晋级，相关方法卡不自动给错误工具赋值，已有目录ID兼容；63种固定软件链不被塞入通用默认。

## 5. M3：重组RAG并小批发布

来源：设计§4.2、§4.5、§5.2、§7；AC05、AC07。依赖：M1与首批M2证据。

- 在新版本资源包整理15条现用知识，按设计表拆跨阶段正文，修xcms_alignment等stage；tool_reference与method_general对齐审核类型。
- 补workflow和figure_report真实证据，首批围绕P1–P3；新增实验设计/检验/校正/通路背景证据按实际流程需要纳入。
- 复用corpus/build_curated_rag/retrieval；审核显式元数据优先、启发式仅兼容旧条目，冲突不能被启发式覆盖成approved。
- 技术版本号与资源内容版本同时记录。新发布包建议`data/paper_method_knowledge_20261014/`，其sources/reviews/index/README成套；若实施日期变化，可改为实际日期但所有引用一致。
- generic包仅核验通用内容，expert方法包独立登记。旧大型RAG仅逐条迁入通过审核内容，不复制未隔离旧chunk充数。
- 在临时/运行副本验证新包，再改data/knowledge_config.json；旧包原样保留供回切。每次准入hash需绑定实际分块正文，而非仅绑定预解析整文件。

测试：`test_rag_corpus.py`、`test_curated_rag_build.py`、`test_rag_retrieval.py`、`test_rag_grounding_contract.py`、`test_autonomous_curated_index.py`。当前最后一项固定20261008，扩展为核对配置选中的新发布包，保留旧fixture隔离测试。
通过条件：阶段/平台命中与排除符合AC05；三类集合内容真实且来源可追溯；原发布库hash未变；失败状态不冒充无答案。

## 6. M4：论文方法到可执行计划

来源：设计§4.1、§4.5、§6；AC04、AC06、AC08。依赖：M2、M3。

- 将首批三流程绑定到现有PlanDocument、method_requirements和tool_decisions，不新增工作流引擎。
- A显式记录新数据与方法条件的对应、保留/调整参数及理由；采用真实输入合同，缺依赖/附件则declared gap。
- B登记实际版本、参数和产物；C保留作者事实与本次观察区分，引用原文不能替代本次结果。
- 参考验证：P1真实提峰/对齐，P2真实R/ropls统计，P3已有feature+MGF的库匹配/FBMN。每项先冻结输入hash、参考实现版本/命令、比较对象/容差、输出合同和超时。
- 数值比较按实际算法制定：峰集合使用预定m/z/RT匹配，随机模型固定seed与验证设计，PCA关注可比空间/方差而非轴符号，谱库/网络核对候选和边语义。不能用统一3%或图像像素相似代替。

证据产物随本次运行保存reference_comparison、有效参数、版本、stdout/stderr、执行摘要与差异解释；缺参考数据仅标contract_checked。工具实现暴露缺口时先报告最小适配项，不能悄悄扩大到算法重写。

## 7. M5：检索和迁移验收

来源：设计§6；AC09、AC10。依赖：M1–M4。

- 新建至少24条v2 exact-evidence案例，按设计的8/4/4/8组成，人工核对支持关系与不可回答性。冻结训练/参考与评估split及来源hash。原20条v1保留但不作为主要成功证据。
- 关键场景：中文只描述科学问题而未点工具、XCMS对齐stage、跨平台排除、缺SI参数、工具同名不同算法、来源变更、错误论文、无QC、private-library、C越界、并发上下文。程序可确定的身份/隔离/stage断言全部通过。
- 记录precision@k/recall/MRR、answerable_rejection/no_answer_false_accept和excluded状态；关键错误单列，不能用平均分盖住。
- 首批至少一个方法学习来源之外的独立LC-MS数据集用于迁移；输入、metadata、采集条件、问题和预期可观察结果在运行前明确。未取得这些输入时M5真实迁移标blocked/unverified，其他修复照常交付。
- 固定知识/工具版本后执行适配分析，检查实际参数、身份/范围、质量诊断、来源与新数据结论；不以“像原论文”“更多显著物”择优。

## 8. 检查命令与执行约束

实施检查使用项目专用MOA_test环境；实际退出码、日志和验收限制见本轮记录。执行前核对解释器、依赖、cwd及副作用。

```bash
python -m pytest tests/test_rag_resource_config.py tests/test_generic_knowledge_policy.py tests/test_autonomous_knowledge_boundary.py tests/test_expert_analysis_context.py tests/test_agent_c_rag.py
python -m pytest tests/test_skill_library.py tests/test_method_trace.py tests/test_lcms_method_handoff.py tests/test_schema_contract.py
python -m pytest tests/test_rag_corpus.py tests/test_curated_rag_build.py tests/test_rag_retrieval.py tests/test_rag_grounding_contract.py tests/test_autonomous_curated_index.py
python -m pytest -m "not integration"
```

先执行变更直接影响的测试组，通过后按项目要求执行非集成回归；真实Chroma/参考工具验证另列，不能将skip当科学通过。若实际文件名或接口变化，同步更新命令与依据。静态检查仅对本轮修改的Python文件运行Ruff/mypy，基线失败单列。

依用户工作区规则，测试执行优先使用external-agents固定testProfile/run_test/test_status；先核实命令、解释器、cwd、输入、输出、超时，再登记profile。工具或后端缺失记录具体阻塞再回退。正确执行但测试失败不计子Agent质量失败。失败科学运行先定位原因，再按用户删除授权将本次新产物移入trash，不删除或误移其他运行。

验证脚本置于项目temporary_script/paper_method_knowledge/并写用途README；正式运行由程序分配outputspace时间戳目录，业务产物沿现有路径，不自动重定向到插件目录。本阶段不执行main.py；以后完整运行须先明确实际输入、交互和预算。

## 9. 完成与回退

- M0–M3完成可交付“知识内容与加载修复”，不能宣称迁移有效。
- M4参考验证完成可交付“首批流程经过参考执行”；每流程单独判定，不删除失败记录凑通过率。
- M5完成后才描述已在所选独立数据集验证迁移；结果外推受数据/平台/采集方式与工具覆盖限制。
- 最终文档补每个AC的实际证据、未通过项、测试退出码/日志与科学结果差异；不以agent completed作为验收。
- 切换失败时回指上一知识版本，保留新包和证据，不覆盖旧包。涉及删除/移动、密钥/.env/CI、push等具体操作仍另遵守用户授权。

## 10. 本轮记录

2026-10-14用户明确授权执行。知识内容、加载链与参数证据合同已实施；81项既有Skill和15条现用RAG的处置清单见 `docs/maintenance/paper-method-knowledge-inventory.tsv`，来源待核查项未批量批准。新增4个通用Skill及26条版本化RAG（15条继承证据、11条本地工具合同），默认配置切换到新包，旧包保留。

执行证据在 `temporary_script/paper_method_knowledge/`。验收状态见 [实施验收](../testing/20261014-paper-method-knowledge-acceptance.md)，不得以方案文字代替实际完成状态。

用户确认当前仅有某篇论文原始LC-MS数据，没有独立迁移数据。该数据可用于同论文流程核查，不能作为AC09独立迁移证据。全量原文/SI逐参数核验、未完成的参考流程与独立迁移分别保留待办，不能由合同测试或检索命中代替。


## 11. 续修知识整理（本阶段限定范围）

本轮继续M2/M3来源与正文实质核对，不重做已通过的格式、上下文、隔离和合同工作。来源缺失不阻止其他可完成项；科学参考/迁移不在本阶段范围。核心12卡、应用13卡和其余55参数卡分工审核，所有处置纳入清单。

默认通用资源升级到 `data/paper_method_knowledge_20261014_v3/`：28集中证据正文/56实际分块，新增检测率过滤、MZmine对齐决策，逐片段准入。v2在冻结负例中暴露跨阶段词面误命中，修正证据措辞后v3通过，旧v1/v2保留。

6个真实限定范围专家方法包复用既有机制登记，默认不启用；SI-only包不表示完整协议全文已核，都匀保留应用来源身份。无需新增科学工具/重写近似算法；本轮没有生产算法代码变更。

必要软件检查95用例通过，v3来源/参数/包隔离和24开发检索检查通过；不重跑24分钟全回归，原未解决5项未扩大修复。原文/SI缺口见来源审核与验收，不能因清单完整就声称所有论文已学习完成。


## 12. 第二批资料补核与用户PDF整合

用户继续授权并提供正确两篇protocol PDF，MZmine2024/MetaboAnalyst5主文缺口消解。LC参数72定位/四分支步骤与公开SI核实，新增FBMN正确SI/作业、centWave/MZmine附录及OpenMS2机构稿、应用公开SI局部方法。113清单更新36项实际增量事实，未得到完整应用Methods或相关SI的具体缺口不晋级。

新增6专家文档到data/paper_expert_methods_20261014_v2，旧6冻结保留，共12注册默认空，genericv3不改。software-only窄核全部pass；因声明与索引不变未重跑95pytest/24检索，不修原全回归5项、不科学执行。后续取得用户合法应用主文后可接对应处置项继续，不因缺原文停其他可完成事项。当前知识全量仍partial，实际范围与下载清单见更新验收。
