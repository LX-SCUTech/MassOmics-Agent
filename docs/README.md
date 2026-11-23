# 文档导航

## 日常入口

所有命令从项目根目录执行，依赖和外部资源需自行准备。目录整理与业务分析验收分开记录。

| 任务 | 入口 | 说明 |
|---|---|---|
| A → B → C 交互分析 | `python main.py` | [项目说明](../README.md) |
| Web 服务 | `python run_web.py --port 8888` | 可指定 `--host`；[入口与静态资源](../web_frontend/README.md) |
| 直接执行 B | `python run_executor.py --plan PLAN --data INPUT_DIR --metadata METADATA.csv` | 输入必须是有效计划和对应数据 |
| 直接执行 C | `python -m agent_c --plan PLAN --results-dir RUN_DIR --metadata-csv METADATA.csv` | 使用已明确指定的计划和结果目录 |
| 科研图交付包 | `python -m agent_c.publication_bundle --results-dir RUN_DIR --metadata-csv METADATA.csv` | 读取完整 LC-MS/SIMCA 运行，分配新时间戳输出；不重拟合分析，输出组合图、完整候选分页和注释诊断 |
| 正式测试收集 | `python -m pytest --collect-only` | 覆盖 `tests/`、`agent_c/tests/`、`web_frontend/backend/` |
| 离线回归测试 | `python -m pytest -m "not integration"` | [分类、外部依赖和验证限制](testing/README.md) |
| Web 隔离验收 | `python temporary_script/organization/verify_web_http.py` | 需完整 Web 依赖，使用临时 SQLite，不迁移真实会话 |

兼容入口保留：`run_agent.py`；两个旧 Web 入口委托 `run_web.py`，保留默认端口和 simple 预检行为。
`run_version_check.py` 是已有工具版本检查入口；根目录 `paper_method_extractor_V4.py` 是测试依赖的兼容常量模块，不是爬取任务入口。

## 使用和测试说明

- [都匀毛尖详细/简洁四组验证矩阵](plans/20261020-duyun-validation-matrix.md)：2026-10-20补齐两版描述/目标及DD/DS/SD/SS五行输入；四组A-only为前置，最终DD/SS各两次真实main全流程、两轮成对并行，详见[完整执行—测试验收提示词](plans/20261020-reference-guided-planning-execution-prompt.md)。正式对照使用原始正文与附件提取文本；输入已用于真实A-only验证；当前修复及验收进展见任务证据目录，最终四次全流程尚未完成。

- [参考方法复用、本地谱库与分析分组修复设计](design/20261020-reference-guided-planning-design.md)、[工作计划](plans/20261020-fix-reference-guided-planning.md)、[跨窗口执行提示词](plans/20261020-reference-guided-planning-execution-prompt.md)：2026-10-20已实施修复，定向回归317项通过，真实OCR已验证；四组A-only科学验收进行中、最终四次全流程尚未完成。范围包括覆盖提示词与分组判定一致性、默认成分来源、参考入口文献清理及目标相关提取、可配置参考预算及本地图内文字读取。[本次MOA输入](plans/20261020-duyun-moa-input.md)与[补充方法置前的合并参考](references/main_with_supplement_methods.md)已准备；原论文正文不变，附件来源见相邻 `main_supplement_source.json`。

- [A 阶段规划失败修复设计](design/20261019-stage-a-planning-recovery-design.md)、[工作计划](plans/20261019-fix-stage-a-planning-recovery.md)：2026-10-19 按用户原输入复现 exit2，定位统计组对覆盖、MZmine 参数分支、修订反馈与失败诊断问题；当前仅完成调研和方案，业务修复及修复后验收未执行。

- [论文方法对齐与差异归因修复设计](design/20261015-paper-aligned-preprocessing-design.md)、[执行计划](plans/20261015-fix-paper-aligned-preprocessing.md)、[跨窗口首轮执行prompt](plans/20261015-paper-aligned-preprocessing-prompt.md)：2026-10-15第0–2阶段已实施，针对性回归与真实ropls边界验证通过；[验收记录](../temporary_script/paper_aligned_preprocessing_20261015/ACCEPTANCE.md)区分能力、流程与科学复现，后续阶段未自动启动。新增入口决策见[ADR-0007](adr/ADR-0007-explicit-matrix-preprocessing.md)，不改变其他分析默认方法。

- [质谱分析输入、能力与计划一致性修复设计](design/20261014-ms-data-contract-repair-design.md)与[实施计划](plans/20261014-fix-ms-data-contracts-and-statistics.md)：通用契约/条件能力、量化矩阵入口、稳定编译审阅、明确的 ropls 扩展及跨类别兼容验证。用户已授权实施，针对性验证及最终四次main验收进行中；[实施证据](../temporary_script/ms_data_contract_repair_20261014/README.md)。论文仅作外部回归，不写入通用分支。

- [论文方法与工具参数配置](guides/paper-method-parameter-configuration.md)：Skill 参数声明、方法关系与未知值处理、A 的计划和证据、MCP 校验、B 参数回读与 C 解释边界；说明当前显式 references 与持久方法包限制。

- [Paper2Agent 启发的 Skills/RAG 论文方法知识修复设计](design/20261014-paper-method-knowledge-repair-design.md)：81个Skill、15条现用RAG的处置、加载一致性与参数来源合同；[工作计划](plans/20261014-fix-paper-method-knowledge.md)、[实施验收与限制](testing/20261014-paper-method-knowledge-acceptance.md)。已授权实施；检索/合同验证与科学参考/迁移验收分开记录。

- [LC-MS科学可靠性详细修复方案](design/20261012-scientific-lcms-reliability-design.md)：2026-10-12版本1.1已按专家自主性复核修订，覆盖测量/范围、QC与模型验证、化学门控、事实报告和专家决策；方法按任务选择，日常资料与盲测分开；[工作计划与验收](plans/20261012-fix-scientific-lcms-reliability.md)、[范围要求](prd/scientific-lcms-reliability-prd.md)。当前为方案，生产实施与修复后测试未执行。

- [盲测 LC-MS 自主分析修复方案](design/20261008-blind-lcms-paper-aligned-reproduction-design.md)：当前输入诊断驱动参数、MS1/MS2 分流、空白与插补修复、公共多库证据；实施与验证状态见文档末尾。

- [MOA 自主工具选择与知识边界设计](design/20261008-autonomous-tool-selection-design.md)：去除软件默认偏好、核验 RAG/Skills 来源、按证据比较候选、按需有限试处理、选择理由一致性和运行后论文查验边界。

- [MOA 自主工具选择修复计划](plans/20261008-autonomous-tool-selection-plan.md)：跨窗口实施顺序、文件范围、依赖、验收标准和未实施状态。

- [计划校验恢复与全流程修复](plans/20260924-fix-planner-validation-recovery.md)：已完成MOA_test指定输入的两次main全流程验收，分别8/8与7/7工具成功、Cok、3/5图完成、MD/PDF报告齐全；[验收证据与限制](../temporary_script/planner_recovery_20260924/ACCEPTANCE.md)。

- [main.py科研图默认接入](design/20260923-main-publication-integration.md)：已接入C默认样式及同次运行HTML/PDF/ZIP，85项集成回归及最终24项导出回归通过；真实主入口报告边界自动生成12页图册。RAW→A→B未重跑，验证范围明确记录。
- [LC-MS论文式科研图第二轮修复设计](design/20260923-publication-figure-refinement.md)：已交付 `20260923_144244_293042`；标签引线、紧凑组合页、ID热图组标题/树、网络结构和焦点子图；14份PDF全部通过检查，并完成实际图件目视审阅。
- [科研作图与差异特征呈现改进计划](plans/20260923-plan-scientific-figure-improvement.md)：已交付论文式图件包 `20260923_105530_077681`；95候选完整ID热图，公开库补充后14个候选注释；14份科研PDF检查PASS，144项回归通过。额外远程A→B→C规划超时，未宣称全流程通过。

- [LC-MS趋势复现根因与执行方案v2](plans/20260922-fix-lcms-trend-reproduction.md)：分组来源、MZmine参数/可选补峰、分类与绘图修复；v2.1已实施，两次原文输入的真实A→B→C完成，含逐项验收、控制变量、论文对比与未通过的全项目检查限制。

- `references/`：2026-09-21 从 `MOA_test/参考资料/` 迁入的参考文献、正文和图片；原路径保留兼容软链接，资源不纳入 Git。
- [资源迁移说明](../temporary_script/resource_relocation_20260921/README.md)：R 包库、GNPS 谱库和参考资料的新旧位置与定向验证范围。

- [通用科研作图修复](plans/20260920-fix-scientific-figures.md)：参考作图意图、通用HCA/注释热图/网络分类能力与两次main验收；实施中。

- [SIMCA/ropls多组PLS-DA与论文复现修复](plans/20260920-fix-ropls-lcms-reproduction.md)：本轮方案、固定后端对照与两次新的main完整链验收。

- [LC-MS Skill 与执行链修复交接](plans/20260918-fix-lcms-skill-execution-handoff.md)：论文方法差距证据、保留智能体自主性的修复方案、验收安排和跨窗口接手入口；尚未实施。
- [mixOmics/QC 修复与双次全流程验收](plans/20260917-fix-mixomics-qc-and-statistics.md)：修复设计、子 Agent 记录与最终两次真实 main.py 验收；均8阶段成功，图表与Markdown/PDF完整。
- [main.py 全流程修复与验收](plans/20260916-fix-main-full-chain.md)：本次元数据、校正、鉴定、绘图与报告的修复方案和真实运行证据。
- [CSV 约束图逐边清单](testing/csv-graph-edge-audit.md)：当前所有允许端口边的证据与未完成的外部验证条件。
- [CSV 上下游兼容修复计划](plans/20260914-fix-csv-tool-contracts.md)：表头、样本矩阵、统计/注释产物和约束图修复设计及验收。
- [正式测试分类与运行](testing/README.md)：发现范围、离线与集成测试、环境限制。
- [第一批：C 契约与验证环境](plans/20260910-fix-c-contracts-and-environment.md)：实现进展、当前验证与剩余事项。
- [六项方案收尾](plans/20260911-complete-organization.md)：实现、验收、实际移动及业务验收边界。
- [运行配置与显式迁移](maintenance/runtime-migration.md)：共享路径、已完成的同盘移动和兼容链接；复制工具另行保留。
- [独立验证环境](maintenance/verified-environment.md)：无共享包污染的 Python 3.10 环境、版本约束和复现命令。
- [参数卡恢复来源](maintenance/software-params-import.md)：62 张既有卡片的来源、校验和科学使用限制。
- [存量文件清单](maintenance/legacy-files.md)：备份、旧静态资源、兼容入口的保留与归档判断。
- [运行边界整理与绘图共享评估](maintenance/runtime-organization.md)：步骤 1—5 的处理范围与验收结果。
- [Web 论文方法场景说明](guides/WEB_USAGE_GUIDE.md)：场景参考，不是已经验证的功能清单。
- [都匀毛尖专项全流程实验](testing/TEST_README.md)：指定数据和外部方法参考，不是通用回归测试。
- [维护脚本](../scripts/README.md)：Web 依赖安装命令。
- [临时脚本用途索引](../temporary_script/README.md)：专项实验、诊断、迁移与知识构建。

## 设计资料

- [科学反馈规划改造方案与跨窗口执行提示词](design/20260924-scientific-feedback-planning-design.md)：方案已编写、尚未实施；知识隔离、固定输入分组、B 结构化诊断、A 自主重规划和一次确认后的分阶段执行。
- [需求](prd/)：项目目标与边界。
- [架构决策](adr/)：职责划分等决策。
- [设计](design/)：实现与契约设计。
- [实施计划](plans/)：计划文档；注意区别于根目录的 `plan/` Python 源码。

## 维护和集成参考

- [目录整理报告](maintenance/organization-report.md)：本轮实际迁移、零散文件盘点和未处理风险。
- [零散文件清单](maintenance/loose-files.tsv)：按路径、类别和字节数记录，仅按文件名/元数据盘点，不读取结果或日志正文。
- [版本矩阵](../doc/02/version_matrix.md)：保留旧路径，因为 `run_version_check.py` 直接引用；本轮未读取或验证矩阵内容。
- [集成参考](maintenance/integration/INTEGRATION_GUIDE.md)、[配置适配参考](maintenance/integration/CONFIG_ADAPTATION_GUIDE.md)：一次性迁移资料，不是当前项目的部署手册。涉及覆盖源码、写配置、删除目录的命令，不得照抄执行。

- [20261008 自主工具选择实施与验证](testing/20261008-autonomous-tool-selection-implementation.md)：逐文件范围、可信来源准入、新索引、trial 控制、测试与未验证边界。

2026-10-09 自主选择代码收尾：[完整验收报告](testing/20261009-autonomous-tool-selection-completion.md)。受影响合同411通过，最后数据/依赖65通过，退出码0；完整RAW与论文查验未执行。

- [20261010自主LC-MS修复设计](design/20261010-autonomous-lcms-repair-design.md)与[实施计划](plans/20261010-fix-autonomous-lcms-results.md)：谱图身份、数据反馈、通用方法知识和最终双次main验收；实施中，最终证据另行补齐。

- [论文方法知识处置清单](maintenance/paper-method-knowledge-inventory.tsv)与[知识续修验收](testing/20261014-paper-method-knowledge-acceptance.md)：原文/SI、参数分类、v2通用RAG和显式专家方法包；科学执行不在本阶段范围。

- [论文资料下载清单](maintenance/paper-method-source-downloads.md)：用户已提供的正确协议及仍需图书馆补充的主文/附件，按准确题名和DOI定位。
