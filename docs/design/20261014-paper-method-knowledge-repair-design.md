# MOA 论文方法知识修复设计

日期：2026-10-14（北京时间）。版本：1.0。
状态：基础软件与知识包已实施，2026-10-14获用户授权继续逐项来源与方法正文整理。当前范围不包含科学执行/复现/迁移。
执行入口：[工作计划](../plans/20261014-fix-paper-method-knowledge.md)。

## 1. 目标与边界

目标：已有 MCP 工具能够覆盖论文 A 的计算步骤时，将论文转化为有来源、适用条件、工具映射和验证状态的方法知识；MOA 面对新实验时能判断适用性、调整后执行，而非照搬作者结果。

沿用 A 科学规划、B 工具执行与事实登记、C 解释和报告；复用现有 RAG、Skill、PlanDocument、method_trace、分阶段诊断和重规划。以 LC-MS 为首批执行范围。

本设计以用户本次请求及本轮核查为需求载体，与以下现有决定共同约束实施：

- `docs/design/20261008-autonomous-tool-selection-design.md` §2：通用证据单一正文、Skill 组织决策、程序检查契约、方法由 A 选择。
- `docs/design/20261012-scientific-lcms-reliability-design.md` §1：expert 与 benchmark_blind 分开；用户目标优先，实际数据支持科学结论。
- ADR-0002（统一 Agent 边界）、ADR-0003（产物与报告责任）、ADR-0004（外部论文评测）、ADR-0005（测量来源与范围）、ADR-0006（发现与验证边界）。本方案不改它们的算法与科学统计责任。

不做：模型微调、逐论文创建 Agent、替换 MCP 框架、自动执行论文任意代码、全量重建并启用旧知识库、重跑所有科学可靠性修复、修改用户数据或采集实验。工具已有实现时优先核对语义与参数，不以“吸收论文”为由新增同名工具。

预期效果分层：来源可追溯、检索可用、流程可执行、参考数据一致、新数据迁移有效。各层分别取证；前一层通过不代表后一层通过，更不保证复现任意论文。

## 2. Paper2Agent 提供的依据

原文：`/data3/luxiang/Documents/Papers/Paper2Agent/Paper2Agent.md`。

| 原文章节 | 对本设计的约束 |
|---|---|
| Overview，约35–51行 | resources 保存论文/补充材料/代码等证据；prompts 组织步骤；tools 执行方法。可用 MOA 的资源正文、Skill 和已有 MCP 对应，不要求照搬部署形式 |
| Details on implementing，约482–502行 | 教程实际执行后再提取、参数化与验证；失败工具不作为已验证能力发布 |
| Discussion，约403–417行 | 执行忠实度不等于分析有效性，开放科学结论需要独立判断 |

论文的浮点 3% 与图像感知哈希规则不直接用于 LC-MS；按工具、数值定义、随机性、峰匹配语义制定参考比较协议。

## 3. 当前证据与问题

本轮通过文本读取、清点和 SQLite `mode=ro` 核查；未打开可写 Chroma 客户端、未调用模型、未运行测试。未读取 `.env`、历史运行日志和分析产物。下列“默认”指无环境覆盖时的仓库配置，不代表某个已运行进程的有效配置。

| ID | 已确认事实及位置 | 修复决定 |
|---|---|---|
| F01 | `skills/` 81个 Skill：software-params 62、lcms-untargeted 11、lcms-targeted 2、gcms-untargeted 4、targeted 1、method-general 1 | 81项登记处置；首批深入修复 LC-MS 与62张参数卡的身份/来源，不将 GC-MS 擅自改成 LC-MS 流程 |
| F02 | `data/knowledge_config.json` 选择20261010/chroma_v2；实际15文档，method_param=15、workflow=0、figure_report=0；15正文哈希均匹配来源审核记录 | 保留哈希准入；补真实流程与绘图证据，不能只为填满集合搬运重复正文 |
| F03 | 当前审核清单中，只有 autonomous-lcms 的真实路径和正文哈希匹配；其余80个不是默认已准入知识 | 区分“存在、可检索、可选择、可执行、已验证”；不通过放松 generic_only 把全部应用论文放进盲测 |
| F04 | CLI `agent_a.py` 使用 knowledge_paths/prepare_knowledge_index；Web `backend/agent_a/massomics_planner.py:_load_knowledge_base` 直接用 CURATED_CHROMA_PATH；C `agent_c/plotting/literature_rag.py` 同样直读，RetrievalRequest 默认 legacy | 统一配置与任务上下文，检查CLI/Web/C实际资源与请求策略；不能只改独立 C |
| F05 | `plan/schema.py:resolve_analysis_context` 已有 expert/benchmark_blind；Planner 已支持 expert 显式参考资料 | 扩展现有机制，不再建设第三套任务模式；原有直接读论文不等于持久学习 |
| F06 | xcms_alignment 实际标 feature_detection；mzmine_blank_gap 和 preprocessing_validation 都标 missing_value_imputation；`_compatible` 对明确阶段不匹配直接过滤 | 纠正/拆分多阶段条目，用 catalog 阶段词；对齐条目必须能在 peak_alignment 检索 |
| F07 | qc_diagnostics/mzmine_adapter 的 source_type=method_general，reviewed_source_type=tool_reference；所有15项 quality_score=70 | 统一来源分类，数值分仅作排序辅助；不能当来源可信度或执行验证等级 |
| F08 | `SkillLibrary._essence` 初始上下文默认900字符；Planner 选中 Skill 后已有完整 load_skill_text 路径 | 只修摘要/候选选择和完整内容落点，不误称完全不能读取全文；后置边界不得被摘要截掉 |
| F09 | 参数解析器只识别 YAML/JSON 工具块；81个文件只有都匀毛尖含此类块 | 选定流程补规范工具映射；顾问型 Skill 无参数块仍合法，不把81项全部强制变成固定配方 |
| F10 | MZmine2024流程文件含两套frontmatter；黄山毛峰文件首部BOM；多个frontmatter name与目录名不一致，加载按目录名 | 单一frontmatter、稳定目录ID和明确别名；BOM影响当前正则提取，须修内容并增加针对性回归 |
| F11 | 62参数卡中61张声称pdf/...路径，项目内声明路径均不可达，另1张not_reported；维护说明明确未迁PDF | 记录为“项目内声明路径缺失”，不推断全工作区没有原文或内容错误；定向查已有资源再补链接 |
| F12 | 若干卡片是相关/替代方法而非目标工具；原文已部分披露 | 把方法关系变成显式准入/适用性信息，不能仅靠埋在正文的免责声明 |
| F13 | 应用Skills混用原论文结果、固定分组、湿实验和分析方法；oolong卡自报PDF错配；wuyi卡将Level2称确定注释 | 先纠证据与语义，结果与方法分栏；缺证据时停止晋级，不补造参数 |
| F14 | evaluation/golden_retrieval.json 的20案例全部为 annotation_version=1；已有 evaluator 支持 exact-evidence v2 | 复用v2评估器，新增经过实际证据复核的小型基准；保留旧案例作为历史兼容 |

上一轮旧库抽查：`MassOmics-Agent/data/chroma_v2_2` manifest 共10278片段、6872未隔离；应用研究出现在XCMS/SIMCA工具参考，GSEA流程含转录组，多面板figure_catalog分类过粗。此次不逐条重审旧库，不把上一轮抽查推广为所有条目错误。

## 4. 设计决定

### 4.1 单一方法知识，三种消费方式

原文、SI、版本化代码/官方教程是证据资产；RAG 保存带定位的方法证据；Skill 保存适用性与决策流程；可执行流程使用现有 PlanDocument 与工具合同，不另建并行工作流引擎。

论文学习流程：指定论文及可用附件 → 提取候选方法 → 核对原文和MCP语义 → 区分可推广方法/实验特定设置/研究结果 → 生成证据与Skill → 检查参考执行 → 发布版本。

首批人工辅助提取并审核即可。不为首批建设上传UI、自动爬取平台或任意代码执行器。未授权或不可访问原文时记录缺口，不用摘要或相关论文填补未知细节。

### 4.2 知识身份、准入与验证分开

新增字段只放实际消费者需要的信息；优先扩展现有CorpusChunk、source_reviews、EvidenceRef和method_trace。

| 信息 | 内容/规则 |
|---|---|
| 稳定身份 | skill目录ID、paper DOI/PMID或官方资源ID、具体版本/提交、资产路径与hash |
| 来源定位 | 原文页/章节/表/SI/代码符号；摘录与派生解释分开；FILE身份可用于本地工具事实，不伪造DOI |
| 方法关系 | direct_method / component_method / related_method / alternative_method；后两类只能提供比较证据，不能自动导入工具参数 |
| 适用条件 | 科学问题、输入阶段、采集方式、离子模式、仪器/色谱限制、样本设计/QC要求、前置与不适用条件 |
| 参数证据 | literature_example / protocol_start / tool_default / inferred / not_reported，含单位和映射；not_reported不发送给工具 |
| 验证记录 | source_checked、contract_checked、reference_executed、transfer_evaluated分别记录状态与证据；缺失为unverified，不产生总体科学成功分 |
| 依赖版本 | Skill引用证据ID/hash、流程绑定MCP/实现版本；来源变更后原验证记录stale |

Chroma保留支持的标量元数据；精细参数/适用性放规范正文或伴随JSON，不直接把任意嵌套对象塞入metadata。首批优先按阶段拆条目并采用现有单阶段字段，暂不引入多值阶段协议。

### 4.3 专家学习与盲测隔离

这是本方案中的持久知识边界选择，记录在此供后续实施与审查；当前不是已实施或已批准的配置变化。

- 保留 expert / benchmark_blind 和 generic_only / legacy，暂不新增模式枚举；保留当前默认策略，避免静默放开应用知识。
- expert可使用用户本次指定的论文；已整理的应用论文方法进入“经审核、明确启用的方法包”，保留应用来源身份。generic_only通用索引不接收其作者专用参数和结果。
- 方法包可作为expert任务的受控参考，复用现有references/Skill/PlanDocument路径；持久检索接口只接入明确启用且通过来源检查的包。启用包是使用既有知识，不等于重新执行论文代码。
- benchmark_blind强制仅通用已核验资源并隔离Memory，即使环境是legacy也不能降级；目标论文、附件、专用Skill/配方和C解释检索均不可访问。
- 程序持有任务语境、策略、索引版本、审核清单和启用包ID；模型无法自报expert或把文献内容伪装成用户指令。
- generic_only下可推广的派生规则，需独立提取并核实适用性、保留派生来源、重新审核hash；不能删掉样本名就当通用方法。

选用受控方法包而非全量legacy库，是为了支持论文学习且保留当前可信准入；不改变通用源审核函数接受应用论文的规则。后续若需要自动大规模学习平台，另立范围，不夹带进本次修复。

### 4.4 统一入口与策略传递

在config现有资源解析责任内形成单一结果：analysis_context、knowledge_policy、curated路径、review manifest、启用包、index_version。CLI A、Web A、独立C和Web C使用同一结果。

Web并发请求不能靠setdefault或修改全局环境切换审核清单；将有效上下文显式传给KnowledgeBase/检索边界。环境仍作为入口配置来源。C优先读取本次运行knowledge_policy.json及计划持有语境；缺失旧记录时使用严格通用配置并标legacy_context_unverified，不静默回旧大库。显式expert旧版调用保留有警告的兼容路径。

已发布索引保持只读；所有会写存储的Chroma初始化复用prepare_knowledge_index的运行副本规则。缓存键包含索引版本/指纹、策略、审核指纹与启用包，避免同进程串任务。配置缺失/冲突报告unavailable或明确失败，不伪装“检索无答案”。

### 4.5 Skill、RAG与规划的连接

Skill第一屏包含摘要、适用/排除条件、前置输入、证据ID和验证状态。候选依据任务和数据选取，选中后加载有关完整章节；不任意扩大所有Skill上下文。

RAG一条证据集中支持一个方法决定；跨阶段内容拆条目。`workflow`存可适配步骤和分支，`method_param`存方法/参数证据，`figure_report`存图的输入、统计含义与解释边界；三个集合各自有真实证据，不复制同段填数。

A复用method_trace.tool_decisions/method_requirements/parameter_evidence：逐步记录采用哪条证据、与当前输入为何适用、保留或调整什么、实际MCP/后端及替代差异。契约验证只证明工具身份、单位、参数支持和引用有效；“相关性高”不升级成“科学论证已验证”。C区分原论文事实、本次观测和推断。

检索先修标签、术语别名、中文/英文查询覆盖。当前512维ngram-hash与词面重叠门限不能证明语义相关；首批不更换embedding，先以已核验案例衡量漏检，只有改好内容/别名仍不能达到覆盖时才提出模型替换及成本。

## 5. 内容逐项处置范围

### 5.1 Skills

| 文件/组 | 行动 |
|---|---|
| method-general/autonomous-lcms | 更新证据版本引用，校准候选预算与当前可配置实现，增加明确适用/退出条件；重算审核hash |
| lcms-untargeted/mzmine3-reproducible-processing-2024 + software-params/mzmine/heuckeroth-2024-reproducible-processing | 消除同文件双正文；流程Skill组织决策、参数卡保存原文事实；共同引用同一资产与证据ID；核对3.5示例与本机实际版本差异 |
| lcms-untargeted/gnps-fbmn-2020 + software-params/fbmn/nothias-2020-fbmn | 保留案例/官方起点分层；区分构网与库匹配参数、GNPS服务与本地FBMN的语义、feature/MGF身份 |
| lcms-untargeted/xcms-autotuner-2020 + software-params/xcms/mclean-2020-autotuner | 保留数据驱动参数思想；核对AutoTuner是否有实际可执行入口，缺能力时为顾问参考，不能宣称已执行优化 |
| lcms-untargeted/xcms-credentialing-protocol-2019 + software-params/xcms/naser-2019-credentialing | 分开通用XCMS流程与需要同位素混合设计的Credentialing；旧API与实际XCMS版本映射 |
| lcms-untargeted/metaboanalyst5-protocol-2022 | 区分平台功能与MOA已实现功能；按任务拆可执行分支，不能用统计工具名宣称原始谱自动优化已实现 |
| lcms-untargeted/duyun-maojian-lcms-fochx-2026 | 保留论文特定复现身份；固定分组、阈值、作者结果不进入通用Skill；仅有独立来源支持的规则可提取为通用知识 |
| lcms-untargeted/huangshan-maofeng-lcms-2021 | 去BOM、稳定ID别名；区分6原始等级与论文聚类结果；不让图形或原文结果驱动重分组 |
| lcms-untargeted/keemun-lcms-untargeted-2023 | 核实Optimus/SIMCA/GNPS/SIRIUS与本地替代；SI未取得的设置保持未知；私有谱库差异明示 |
| lcms-untargeted/jinhua-white-tea-storage-2025 | 将118差异物等归结果参考；非靶向、靶向、菌群/感官分开输入与能力合同；“默认”替换为有来源或未知 |
| lcms-untargeted/wuyi-rock-tea-lcms-2026 | 优先复核MSI层级表述、相关参数和自建库限制；去掉“新任务应得到45/53物”等隐含目标 |
| lcms-untargeted/sea-urchin-lcms-2026 | 核查超声时间/离心参数内部冲突、极性表达、默认处理和统计比较；原论文生物趋势单独标注 |
| lcms-targeted/oolong-mulberry-lcms-2026 | 正确原文缺失前pending，不作为参数来源；重新核实定量、标曲与BI计算，区分湿实验依赖 |
| lcms-targeted/white-tea-five-regions-lcms-2026 | 核实MRM/标曲/内标与相关性阈值；阈值为案例，不能强制迁移；定量能力缺失列gap |
| software-params全部62卡 | 逐卡登记真实原文/附件可达性、身份关系、版本/参数单位与MCP映射、验证状态；未核实项不批量approved |
| gcms-untargeted全部4项 + targeted/gcms-targeted-sugar-lonicera-2026 | 清点平台与来源身份、防跨平台误召回；本阶段不重写GC-MS科学流程 |

62卡优先身份复核组：waveica/RALPS、peakonly/NeatMS、msbert/DreaMS、csu-ms2/JESTR、e-sgmn/IIMN、isoxpress/CliqueMS、tarmet/IsoCorrectoR、kpic/Ckmeans、pitracer/EIC质量、tracmass/apLCMS、ramclust/RAMSearch、mzannotation/xMSannotator、deeplearning/RandomForest、simca/PLS-DA验证。关系不全是错误：component_method可合法作为子算法依据，但不能替代完整工具论文。

原有software-params/provenance.json为导入历史指纹，不覆盖为“当前科学验证清单”；为当前内容追加独立审核记录。已有两张卡与导入hash不同只能证明曾修改，不直接认定损坏。

### 5.2 当前15个RAG条目

路径前缀：`data/autonomous_knowledge_20261010/sources/`；所有修改在新版本资源包进行，不原地改发布库。

| 条目 | 处置/需要的证据 |
|---|---|
| msconvert.txt | centroid/profile选择、MS级别保留、vendor-reader限制、实际转换参数检查 |
| xcms.txt | 峰检测参数依据、噪声/峰宽诊断、输出合同；不只介绍能做什么 |
| xcms_alignment.txt | 峰宽知识与alignment拆开；alignment标peak_alignment，明确参考文件索引、位移与残差区别 |
| mzmine_processing.txt | ADAP/resolver/对齐/导出拆决策条目，记录输入状态和有效XML参数 |
| mzmine_blank_gap.txt | 拆空白过滤/扣除与gapfill；保留missing≠0、gapfill≠统计插补语义 |
| knn.txt | 适用缺失机制、方向、donor与检测范围、何时不填；实际参数与训练拟合范围 |
| preprocessing_validation.txt | 分开检测率规则与训练折预处理，分别标正确stage并关联validation协议 |
| qc_diagnostics.txt | tool_reference；按当前代码固定ddof/分母/缺测语义，科学建议另引方法证据 |
| pca.txt | 输入变换/缩放、QC展示范围、解释边界，配figure_report证据 |
| ropls.txt | backend/模型类型/版本、商业SIMCA差异，component与VIP合同 |
| ropls_validation.txt | 将选择偏差、外层验证、置换重选模型分成可执行验证规则 |
| fbmn.txt | feature-table/MGF合同、预处理/构网/库匹配区别、网络诊断、local-vs-service验证范围 |
| library_matching.txt | precursor/adduct/模式、碎片相似度、阈值条件、库版本与候选歧义 |
| annotation_evidence.txt | 注释等级、异构体歧义、unique-feature分母、选集回连；统计与解释阶段可用 |
| mzmine_adapter.txt | tool_reference；运行器/许可/导出合同事实与代码版本绑定，不充当算法有效性来源 |

补充主题按首批流程缺口建设：实验设计/重复与配对、差异检验与多重校正、校正方法适用条件、通路背景与物种/ID、图表统计含义。靶向标曲/LOD/LOQ先登记能力差距，完整靶向能力不作为LC-MS非靶向首批通过的前提。

旧库只迁入已逐条核实的证据；聚合文件按paper/figure panel稳定身份拆分，修复类型/平台/支持关系后才发布。未抽到或无原文条目保留legacy状态，不执行删除或批量否决。

## 6. 验收标准

| ID | 最小可观察证明 |
|---|---|
| AC01 | 81项Skill与15条现用RAG全部在处置清单有ID、来源、问题、行动、状态；未复核原文项明确pending |
| AC02 | 同一配置的CLI A/Web A/CLI C/Web C解析出相同索引版本、审核指纹和策略；两任务并发不串清单；缺索引为unavailable |
| AC03 | blind下目标论文/应用Skill/配方/Memory/解释RAG均不可进入；expert指定已核验论文可读取方法包，未指定其他包不自动加载 |
| AC04 | 正确工具/单位被接受，related_method数值不会自动写入另一个工具；not_reported不变默认；不支持字段保留gap |
| AC05 | XCMS alignment在peak_alignment检索命中；统计训练折规则在statistical_analysis可达；平台不兼容明确排除 |
| AC06 | Skill后置的边界和验证规则实际出现在选中后的规划输入；摘要不泄漏结果为当前目标；单一frontmatter/BOM/ID兼容通过 |
| AC07 | 新发布索引有真实workflow/method_param/figure_report证据与hash准入，原发布库hash未变；失效引用被拒绝或标stale |
| AC08 | 三个首批流程按参考实现/数据完成对应验证，结果定义、版本、参数、容差及失败证据齐全；无可用数据的流程仅contract_checked |
| AC09 | 以独立数据验证方法迁移：运行使用适配参数、保留原metadata、计划引用正确、诊断可追溯，报告不把作者结果当本次观察；不要求论文结果数一致 |
| AC10 | 至少24个exact-evidence案例经过证据复核并固定split；至少8个不可回答/不适用案例；关键身份、隔离与阶段案例全部通过，整体指标单独报告不掩盖关键失败 |

AC10建议组成：8方法/参数、4workflow、4figure/解释、8负例；中英文对照覆盖至少4个主题，按来源论文与任务家族分组，不能把同一来源拆成“独立测试”。检索评估不等于科学性能证明。

AC08首批流程：P1 MZmine或XCMS预处理（至少一个真实后端参考验证）；P2经验证的矩阵统计/ropls；P3 feature table+MGF到库匹配/FBMN。具体输入与预期必须先从合法参考资产确定并冻结；缺失则报告该流程unverified，不能用合成合同测试冒充真实结果复现。

## 7. 影响范围、兼容与发布

预计修改：config.py、agent_a.py、Web agent_a/massomics_planner.py、agent_c/plotting/literature_rag.py及其report_insights/plot调用方；plan/knowledge.py、skill_loader.py、planner.py、planner_extension.py、corpus.py、build_curated_rag.py、retrieval.py、source_review.py；按实际消费者需要扩展schema可选字段。知识范围为§5及新版本资源/审核清单、evaluation和相关tests。

B算法、MCP名称/签名与执行框架保持现有合同；只在验证发现具体映射缺口时另列最小适配修复，不能在知识任务里悄悄替换算法。引用扩展兼容旧PlanDocument，旧计划未知状态不补成已验证。

新知识正文、审核manifest、索引与Skill hash必须成套发布；先用显式配置验收，达标后才改data/knowledge_config.json。旧目录保留可回切；禁止原位覆盖旧索引或复用旧版本号。不更新导入历史checksum伪装原始文件一致。

所有回切只改获授权的配置指向，保留失败证据。文件移除/重命名、.env/密钥/CI、push等仍需具体范围授权；本方案不授权执行这些操作。

## 8. 未解决条件与成本

- 61个失效项目内PDF路径的真正资产位置、原文/SI访问权、各论文具体参数，需要实施期逐项证据核查。先查项目docs/references和卡中指向的资源，不遍历无关历史项目；必要外部检索只用原作者/官方来源。
- 正确oolong原文、MZmine协议附件、AutoTuner/Credentialing实际可执行能力、P1–P3参考输入未在本轮证明；缺失影响对应内容晋级与真实验收，不阻止修配置/标签/身份。
- 首批建议5–8个工作日：入口与标签1–2天，内容/来源/映射2–3天，定向验证与三流程1–2天，独立迁移检查1天。属于排期估算，不是已运行时间或承诺；原文访问/大数据/模型费用另记。
- 全量旧库科学审核不包含在上述估算；先按高价值方法小批迁入。
- 若现有ngram检索在规范化后仍失败，提交具体漏检案例及新embedding成本再决定；不预先替换依赖。

## 9. 本轮交付状态

仅完成调研与设计/工作计划记录。未修复任何上述生产缺陷，未下载原文、重建索引、运行pytest或真实LC-MS流程。验收表是未来执行标准，不是已通过结果。
