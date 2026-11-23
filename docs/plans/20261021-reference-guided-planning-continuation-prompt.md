## 最新接管点：A18（2026-10-21 18:38 北京时间，现场记录优先）

用户最新范围：**仅推进 QC 失败修复，C 事实表述修复先搁置**。C 相关两生产文件仍与 A16 hash 完全一致，未恢复 C 修复；`A17_C_DEFERRED.patch` 保留待办。

当前 **DEEPSEEK_A18** 已冻结229文件，snapshot SHA256 `529398dc227817e637b2b8434f984781d38fb259fc5e7a4cd06dc74121df3a38`。实际在盘回归842项：841通过/1既有skip/0fail/0error，证据 `qc_role_final_regression.xml`，run `5fb07b6e-a3e9-4e93-a0c5-cb17755489f6`；实际四组旧计划重放只拒绝DS无空白却宣称空白过滤的矛盾，其余保持参数不变，见 `QC_ROLE_APPLIED_ACTUAL_REPLAYS.json`。新增校验复用已有 `scientific_operation_contract`，进入既定科学修订通道，不创造新错误协议或自动绑定参数。

**当前活动仅第一批 DD＋SS 全新完整 A-only**（不执行B/C），两路18:33:27启动、各1800秒，约19:03:27原上限。先接管，禁止重启或热改：
- DD supervisor1802773，main/PGID 1802776；`T/A_DEEPSEEK_A18_DD_NATIVE_ATTEMPT1_EXECUTION.json`及同前缀stdout/stderr。
- SS supervisor1802774，main/PGID 1802775；`T/A_DEEPSEEK_A18_SS_NATIVE_ATTEMPT1_EXECUTION.json`及同前缀stdout/stderr。
- 启动证据 `A18_A_ONLY_BATCH1_START.json` / `CURRENT_RUNS.json`；原生supervisor不依赖窗口存活。命令、原五行stdin、环境、1800秒均与注册A-only固定profile一致。此前A17外部监控会话报错取消活动DD/SD，故同已记录的生命周期能力回退；不是权限拒绝。

下一步：等待本批两路终态并核查；再启动第二批DS＋SD，同一冻结A18、每组1800秒，四组总名义进程预算7200秒。可用 `run_a_only_native.py CASE --version DEEPSEEK_A18 --attempt 1 --reason validator_repair`，以MOA_test Python启动分离supervisor/DEVNULL stdin/xb专属launcher日志，先检查执行记录不存在；不要覆盖已有记录。第二批并未启动，完整main也尚未启动。

四组完成且通过后，按原授权同版两轮DD＋SS真实main验证QC修复；必须原 `run_main_native.py CASE ROUND --version DEEPSEEK_A18`、原五行输入、同一固定moa-main命令和7200秒，每轮成对。启动前核对冻结hash与固定profile及记录不存在。不能把A-only/离线重放抵main。C科学问题继续记录为挂起，区分当前QC范围与原AC13完整科学验收，不伪称原最终四次已通过。累计真实main仍15次，A18新main0次，原最终科学通过0/4。

A17历史全部终态：DD/SD原生attempt2、SS原生attempt2均exit0完整A；DS外部exit0完整A，但人工核查发现其第4步排除blank后第5步仍声称用11空白做比值过滤，被A18新增共享契约准确拒绝。A17首次DD/SD为外部backend error导致SIGTERM，首次SS为1800s规划请求超时，均非科学拒收/worker质量拒收；成功A结果保留正常目录。A17所有A尝试累计实际6322.588秒，在7200秒内；不将历史A17冒充新A18四组证据。其余QC根因、正反例、C搁置与A16产物处理见下文历史接管点及TASK_STATE。

T=/data3/luxiang/MOA_complete/temporary_script/reference_guided_planning_20261020/。此文件只给主Agent，禁止进入MOA上下文或知识库。

---

## 当前续接状态（2026-10-21 18:03 北京时间，以现场记录为准）

用户最新要求：**C 的事实表述修复先搁置，只推进 QC 失败**。相关未验证 C 改动已保存到 `T/A17_C_DEFERRED.patch`，生产文件逐一核对恢复为 A16；不声称 C 科学验收通过。此处 T 仍为原任务证据目录。

当前版本 **DEEPSEEK_A17**，冻结222文件，snapshot SHA256 `6441f851a527e2cb1f345a58e916ea2580219091d48530e46903a39590098ebe`。生产改动仅 `plan/diagnostic.py`、`src/tool_capabilities.py`、`src/tools/step7_batch_effect_correction.py`：暴露当前矩阵QC无有限强度/常量响应事实；严格官方后端在原生拟合前拒绝常量响应；能力说明要求A依据QC测量来源显式选择处理。没有自动改阈值、抖动、透传、切换算法或增加重规划预算。

**当前只保留一条活动 A-only：SS 独立传输恢复尝试2**。
- supervisor PID1737309，main PGID/PID 1737310；执行记录 `T/A_DEEPSEEK_A17_SS_NATIVE_ATTEMPT2_EXECUTION.json`，日志同前缀 `_stdout.log`/`_stderr.log`。
- 17:57:45启动，固定1800秒；原五行SS输入，原A-only驱动（完整生成/审阅/reground/编译后在ActAgent.run前停止）。18:27:45为原超时附近，不延长。
- 先接管原进程，禁止另起同一SS替代它。源码保持冻结。

其余 A17 A-only：DD原生尝试2自然exit0，目录 `20261021_175706_621083`；SD原生尝试2自然exit0，目录 `20261021_175152_680717`；DS外部exit0，目录 `20261021_173702_500662`。三组完整A回执均a_complete，DD/SD明确4组/4成分/200置换/严格VIP；实际DeepSeekFlash/50000字符预算/原参考OCR/隔离记忆。DS有待独立处置的非QC输入角色问题：fixed_background_qc先排除空白，后续standard KNN仍声称用11空白做比值过滤；.67在n=3实际3/3，其2/3措辞不准确。不得把三组进程exit0直接当全部科学通过。

外部首次DD/SD被Harness backendReason=error取消（17:23:13 SIGTERM，cleanupconfirmed），不是科学失败/权限拒绝；首次SS因反复模型请求超时达到1800秒，cleanupconfirmed，无最终计划或已分配业务leaf。原生DD/SD已结束后，依据新的正常服务响应单独恢复SS，仍1800秒。已记录前6次实际A运行合计5169.089秒，加SS本次全1800仍不超过7200秒。没有无限重试。

回归：830项828通过/1既有skip/1新测试夹具样本名映射错误；仅修正夹具/重放驱动，生产hash复核不变，4项定向全过，真实SS9647行输入的常量13851被精确拒绝，非恒定输入接受；真实A16 DD10850行成功输入亦接受。复用合计829通过/1skip，不伪称另跑全绿830项。证据 `A17_ACTUAL_QC_REPLAY.json`、`A17_REAL_DD_QC_POSITIVE_CONTROL.json`、`A17_REAL_PREIMPUTATION_QC_DIAGNOSTIC.json`、两份JUnit。

A16两路原main已全部终态：DD exit0（完整B/8图/128交付PDF可解析/ZIP CRC），有C事实问题已按用户要求挂起，成功产物保持正常目录；SS exit3，官方R MetNormalizer因KNN将全部QC原缺失特征13851填成11615常量，原生e1071零方差响应复现同错，未完成统计。SS失败leaf已移至 `/data3/luxiang/trash/20261021_153016_436557/20261021_144716_733032`，清单、错误、输入及映射保留。见A16_NATIVE_QC_CONSTANT_REPRO.json。

下一步：监控当前SS A-only终态并独立核查；不热改、不重复启动。当前尚未启动A17真实main，累计真实main仍15次，原要求的最终四次完整科学验收仍0/4（C问题已挂起，须区分当前QC范围验证和原AC13）。完成A边界核查后，继续原始DD/SS成对完整main的QC修复验证，沿既定原生命令/固定profile/7200s；任何C科学缺陷只记录为待办，不擅自恢复C修复。`CURRENT_RUNS.json`与具体EXECUTION记录优先于下文旧快照。

---

# MOA 实施与最终验收续接提示词

交接快照：2026-10-21 14:49 左右，北京时间。**此文是主 Agent 交接资料，禁止发送给 MOA 规划/审阅模型，禁止加入知识库。**

交付前末次复核：DD、SS 两路均已进入 B phase_1 RAW→mzML 转换，进程仍在运行；220个冻结文件无hash漂移。以下阶段时间点保留各次观察，接管时以现场记录为准。

把下面这段交给新窗口即可：

```text
请接管 /data3/luxiang/MOA_complete 的 reference-guided-planning-20261020 实施与验收，继续执行，不是重新制定方案。

一、先读约束和当前状态
读取适用 AGENTS；全局 /home/luxiang/.codex/AGENTS.md、工作区 /data3/luxiang/AGENTS.md、项目 AGENTS.md。首次创建文件前读工作区 README。使用中文，结论先行；保留无关用户改动，不修改凭据/.env/CI，不安装依赖，不 commit/push，不永久删除文件。
读取原始完整授权与验收：
1. docs/plans/20261020-reference-guided-planning-execution-prompt.md
2. docs/design/20261020-reference-guided-planning-design.md
3. docs/plans/20261020-fix-reference-guided-planning.md
4. docs/plans/20261020-duyun-validation-matrix.md
5. docs/plans/20261020-duyun-moa-input.md
它们要求必要修复/回归/真实OCR、DD/DS/SD/SS四组完整A-only，以及最终同代码配置下两轮DD+SS成对真实main验收。用户已持续授权实施、必要修复和重测，不需要再次询问是否继续。

二、最重要：已有两路真实main正在运行，先接管，绝对不要重复启动
任务证据目录 T=/data3/luxiang/MOA_complete/temporary_script/reference_guided_planning_20261020/。
先读 T/CURRENT_RUNS.json 和对应 *_EXECUTION.json，核对进程实际状态、stdout/stderr；交接时的快照可能过时，以现场为准。

当前冻结版本 DEEPSEEK_A16，Round1，两路启动于2026-10-21 14:28:59北京时间，间隔小于1毫秒：
- DD supervisor PID1485940，main/独立PGID1485947，execution_id native-ad81358d-2a64-4c2a-8ec0-1d5876448282。
  T/MAIN_DEEPSEEK_A16_R1_DD_EXECUTION.json
  T/MAIN_DEEPSEEK_A16_R1_DD_stdout.log
  T/MAIN_DEEPSEEK_A16_R1_DD_stderr.log
  业务目录 /data3/luxiang/MOA_resources/MOA_complete_runtime/outputspace/20261021_144509_268071。
- SS supervisor PID1485941，main/独立PGID1485948，execution_id native-85f0d9e0-e274-4e61-8459-a02cbf3f3db0。
  T/MAIN_DEEPSEEK_A16_R1_SS_EXECUTION.json
  T/MAIN_DEEPSEEK_A16_R1_SS_stdout.log
  T/MAIN_DEEPSEEK_A16_R1_SS_stderr.log
  业务目录 /data3/luxiang/MOA_resources/MOA_complete_runtime/outputspace/20261021_144716_733032。

14:49左右现场：两路main均存活，无终态退出码。DD已完成A、载入execution_plan_full_v3的8步计划，进入B phase_1 RAW转换，逐文件成功；SS已生成/保存计划，仍需核查进入B的后续进展。不要把HTTP200、计划保存、进程存活当成全流程通过。
T/MAIN_A16_ROUND1_LAUNCHER.json、MAIN_A16_ROUND1_START.json、A16_HANDOFF_RUNTIME_SNAPSHOT.json 保存启动/交接证据。

两路执行期间冻结源码及执行配置，不热修改。先等两路终态并独立核查。伴随取消只在原任务约定条件下，对确属本任务的进程实施；不能因接管窗口而结束它们，不能停止其他用户进程。分离的supervisor不依赖当前窗口保持运行；它们会按既定7200秒超时处理自己的main。

三、模型、命令、输入和调度约束
用户后来明确拒绝MAX，因价格承受不起。当前只用Flash：
- A规划/审阅：deepseek-flash，实际请求/响应已验证，当前端点opencode.ai/zen/go/v1。
- B/C默认LLM_MODEL_ID=qwen3.7-flash，无单独MASSAGENT_VISION_MODEL覆盖。
不得切MAX。之前千问3.8Flash的尝试已遇到thinking超时/非thinking科学问题，不要无条件重复或宣称模型能力已被因果证明。网络500/503和会话失效是基础设施问题，不是科学不合格的证据。

真实入口必须保持：
cwd=/data3/luxiang/MOA_complete
/home/luxiang/anaconda/bin/conda run --no-capture-output -n MOA_test python -u main.py
stdin用 docs/plans/20261020-duyun-moa-stdin-dd.txt 或 ss.txt 原样五行；不补写简洁版条件，不换输入、不追论文数字。
正式参考仅 docs/references/main.md 和 main_supplement_methods_extracted.txt；不要将验收矩阵、人工核读答案main_with_supplement_methods.md、此交接提示词或任务证据提供给MOA。

测试优先按AGENTS加载 external-agents:orchestrate，通过DeepSeek固定testProfile的run_test/test_status执行；缺profile先准备注册，不能直接说不可用。当前外部短回归可用，结束worker及时review/close。项目程序测试红不等于worker执行质量不合格。
长main已有明确执行器回退证据：A13 DD因external controller_disconnected在11:44:55被SIGTERM；外部会话生命周期不能保留跨宿主中断的长测试。Claude被本地orchestrate明确禁用。原生监控agent main_a15_r1_pair又报 gpt-6.1-sol is not supported when using Codex with a ChatGPT account。不是权限拒绝，不得伪造执行器调用或无限派生同样不支持的agent。
因此主Agent已按AGENTS接手，用既有run_main_native.py分离supervisor执行完全相同的moa-main固定profile，并独立监控。T/MAIN_A12_FIXED_PROFILE.json已再次核对与外部configs/config.local.json的testProfiles['moa-main']完全相等；读取配置时只比较必要字段，不打印凭据。
当前两路就是这种已启动的真实main，不要另起新测试替代它们。

四、A16冻结与已经完成的有效验证
T/VERSION_DEEPSEEK_A16.json 和 T/FINAL_VERSION.json 冻结220文件。
snapshot SHA256=85271b11b42ef1eea6dd08719b495054e133b0b30b8929de58136fef481c7032。
外部settings文件hash=d974f37ee8e12f5ecafae55dcc6bf10be412452aac17a45565a0c18e7090db2d；只核对hash/非敏感模型字段，不改凭据。
相对A15只修改两个生产文件：agent_c/report_execution_facts.py、agent_c/report_insights.py，另加任务测试/驱动。
修复原因：A15 DD报告把DY-3/DY-4称高等级，把DY-1/DY-2称低等级，与用户提供等级标签不符。旧函数看到输入任意位置有组号+等级词就全局放行。A16改为每个具体组与明确高/低含义的来源绑定；保留原组号和尊品/珍品/特级等原文，不自造二元高低序。
同时保留正确的“Direct=0不代表谱库匹配数为零”“已注释节点布局”“不替代标准品确证”，避免旧校验误删真实限制；仍拒绝无证据的阳性确证断言。

定向RED：a16_report_red.xml，9total/7fail；GREEN：a16_report_green.xml，9pass。
受影响回归：a16_affected_regression.xml，809total，808pass，1既有skip，0fail/0error。
Suite run=f6184fd8-59d6-430a-95a0-ecf52006ffae，pytest绿但驱动最初失败：只调用总述formatter却查找逐图段落。
这次驱动修复仅使用生产已有的format_figure_interpretation_block，源码未再变；不重复809项，--replay-only复用仍有效JUnit。
修正后固定profile真实报告重放run=c1779e5a-62c3-4ce0-b160-e89cdaf4a7c5，exit0；T/A16_ACTUAL_REPORT_REPLAYS.json：DD两处grade修正，三处正确原始限制保留；SS重放完成。两名worker的执行任务都review pass且已closed，非main验收。
矩阵/diagnostic实际消费者重放：A16_REAL_PREPROCESS_SS_REPLAY.json、A16_REAL_SURVEY_REPLAY.json。
生产C的旧结构化claim校验还存在保守降级口径：没有target-decoy来源时，含BH-FDR的统计claim也可能被标_fdr_not_computed并降为hypothesis。A15 SS能观察到，统计BH实际已执行；它不证明未做统计BH。当前不热修复，不把此标记等同真实方法失败；最终报告需核查读者可见表述与实际审计。如确实造成实质错误，按证据修复、回归，并重取同最终版本四次成功，不掩盖。

四组完整A-only已经在A10通过，不是未做：T/A_DEEPSEEK_A10_ACCEPTANCE.json。
包含generation/review_loop/reground/最终语义编译与MCP校验，在ActAgent.run前停止，四组隔离历史。同输入参考/100000字符预算/DeepSeekFlash。后续A13-A16仅B/C修复和不改变请求的LLM响应审计，A规划/上下文/编译/模型/输入/预算未变，因此沿用同A边界证据。不能写成A16新跑四组A-only；每次新main仍真实经过A。
真实Tesseract5.5.2 psm11 OCR和同原文同预算整理前后验证已完成。图5原始OCR包含“200 permeitions 4 components”；保留来源图hash。上下文68750→72470字符，不把字符当token，不宣称压缩导致科学效果。原始资料只读，原RAW/metadata未改。

五、历史最近结果，防止误报已完成
截至A16本轮启动，真实main累计15次调用（旧13+当前2）。最终同版本独立科学/交付验收仍0/4。Round2从未启动过。
A12已有两版完整B成功记录，之后main exit3在C失败；不能回答“从来没有B成功”。
A15两版均真实自然exit0：
- DD业务20261021_124118_090176，13:14:01结束；B8/8，C8图/0缺失，PDF/ZIP等已查，但报告等级解释错误，科学拒收。
- SS业务20261021_124549_605070，13:50:26结束；中间B MetNormalizer官方R失败，约13:03北京时间stderr记录 svm.default(...): NA/NaN/Inf in foreign function call(arg4)。实际输入17483行/20样本，无非有限数，118条QC恒定特征；这支持原生相关/缩放退化的怀疑，但未证明具体出错行/唯一因果。
  流程自主重规划，有数据理由不执行可选QC校正，后续完成7个当前步骤，C如实说明未校正与限制，不能说R校正成功。保持原失败回执和最终恢复记录，不静默抹掉历史。
T/EXECUTION_RECORDS_DEEPSEEK_A15_MAIN_R1_FINAL.json、MAIN_DEEPSEEK_A15_R1_SS_QC_FAILURE_INPUT.json、两版_NUMERIC_LINEAGE.json可作直接历史定位，不把它们计入A16最终成功。
两路A15 exit0产物保留；不是脚本报错中断，不因科学拒收自动移trash。更早失败脚本业务产物已按trash_mapping.json移动，禁止再扫描/处理无关历史。

六、接下来必须完成的工作，按顺序执行
1. 接管A16 Round1现有DD/SS，监控直到两路终态，持续给用户简短进展，不用最终回复结束主任务。读EXECUTION记录、日志、实际业务计划/回执/审计。每路原超时7200秒，不能无限延长或盲目重跑。
2. 逐运行验收A/B/C：实际模型请求与响应、参考整理/OCR确实入上下文，源定位/预算/来源无答案泄漏；实际重规划合法。
3. DD实际执行必须合并DY-1/DY-2为AnalysisGroup，其余三组独立，4预测成分、200置换、严格VIP>1.2；QC/blank排除监督模型，PCA原标签保留，无OPLS。必须看底层R参数/审计/折分和保存矩阵，不只读计划。
4. SS不强迫与DD完全相同；按文献适用性与实际数据审计理由判断。不能仅因失败删必需方法、换算法并称原方法成功。允许证据充分的可选校正不采用，但必须清楚披露残余技术变异与原R失败。
5. B逐项看实际软件版本、MZmine XML/gapfill/RT/mz容差/模式、预处理过滤/插补/测量状态、MetNormalizer实际后端/线程/失败/不采用理由；统计输入与上游逐值一致、无原表旁路/重复log、生物样本/模型分组/组件/200置换/完整fold证据，VIP-only与联合集分开；本地谱库适配模式、实际范围/候选行/唯一特征/理论质量误差；图网络节点边和同一producer namespace可追溯。不要拿跨run本地featureID直接算Jaccard当同一代谢物。
6. C实际MD/PDF/每张图、manifest、图册/ZIP/index等文件存在且非空、PDF可解析、ZIP CRC；逐图数据源与报告结论匹配。不能只看manifest=ok或exit0。确认无编造身份/类别、因果、活性、感官；内部CV不是外部整流水线验证；拟合QC改善不是独立校正验证；特征数不是唯一化合物数；Direct类别数不是谱库命中数；网络相似边不是机制。RT0–12而采集到21min时披露覆盖限制，不无依据强制21或说没有晚出峰。
7. 如果Round1两路科学/交付都通过，保持同A16代码/配置，再同时启动Round2 DD/SS；仍完整main调用、逐路核查。禁止先把Round2启动了再查Round1。
8. Round2可沿用已核实的run_main_native.py：用/home/luxiang/anaconda/envs/MOA_test/bin/python启动脚本，参数DD 2 --version DEEPSEEK_A16和SS 2 --version DEEPSEEK_A16。主Agent先复核固定profile、冻结hash及R2执行记录不存在；用Python subprocess.Popen两路连续启动，每路start_new_session=True/DEVNULL stdin/专属launcher日志xb，脚本内部会原样读取五行stdin、执行固定conda命令/7200s/独立main PGID。保存launcher和CURRENT_RUNS.json。不要覆盖已有EXECUTION/日志；已存在就监控。
9. 任何影响A/B/C行为的实质修复：先等当前两路终态/按约定处理自身伴随进程，再改代码、定向回归、复核两版；冻结新版本，旧成功清零，重新同版本两轮四次成功。不得用离线报告重放/B或C单独重跑抵完整main。
10. 本次脚本报错中断：先诊断归属和原因、保留stdout/stderr/清单hash/错误证据，再把确属本次失败leaf移动到/data3/luxiang/trash/北京时间时间戳目录，保存映射。不永久删除，不碰RAW/metadata/共享缓存/归属不明/无关用户产物。伴随取消先保留。网络/权限/配额/输入缺失是真阻塞，不能改凭据/沙箱绕过。
11. 四次通过后做DD/SS各两次比较：特征提取/过滤/QC后数量、参数/分组/容量/验证、VIP集合、注释范围、合理决策或随机性差异；不追论文920/102/23或固定R²/Q²。重大无法解释漂移不算成功。
12. 对比T/RAW_BEFORE_ABC.json的31个RAW最终hash/size/mtime、metadata/参考/stdin hash、最终source/config无漂移。补齐AC01–AC13证据、全部失败与trash映射、四次最终main表、实际工具模型参数/报告图件/差异/限制，更新工作计划、TASK_STATE.md、ACCEPTANCE.md、DELIVERY.md。

可复用现有只读检查工具（不会运行MOA，不等于科学验收）：
- T/collect_main_artifacts.py <正常业务leaf> --label R1_DD/R1_SS/R2_DD/R2_SS --version DEEPSEEK_A16
  产物清单、部分hash/审计、delivery PDF解析、ZIP CRC、对FINAL_VERSION的源码漂移。一定传version，避免覆盖旧版证据。当前运行未终态不应把临时清单当最终交付。
- T/inspect_numeric_lineage.py <run_dir> MAIN_DEEPSEEK_A16_R1_DD（标签按运行调整）。核对当前统计生产者/上游/数值变换/样本角色/namespace；CSV元数据列可能使文件hash不同，但数值可逐值相同。
所有新临时脚本分类放T并记录用途，不在根目录散落。正式业务目录沿用程序分配，不重定向到插件目录。

七、完成标准与沟通
未做完的是：A16第一轮两路终态及独立科学/交付验收；同版本第二轮两路完整运行及验收；四次横向比较、最终输入/源码完整性核查和AC01–AC13证据收尾。
不要把插入问题的简短回答作为结束主任务的理由；答完继续执行。不要反复问是否继续。只有同最终代码配置下DD两次、SS两次全部完整并科学/交付通过才宣布完成。若真实阻塞，明确未满足项、当前执行状态与证据，不能说exit0就通过。
```
