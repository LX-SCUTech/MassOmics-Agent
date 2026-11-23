# LC-MS 科学可靠性修复验收记录

状态：最终冻结源码 main53/main58 已分别自然退出0，软件、预先约定的主要趋势/前体化学科学对照、全部分页图表补充审核均通过（2/2）。论文数值复现仍有明显差距，EXP-7开放专家决策仍为partial；不能把这两项宣布解决。333个源码hash两次一致，失败及中断运行全部保留。

用户已授权实施版本 1.1，执行环境为 `MOA_test`。入口使用原始 RAW、原 metadata 和原问题，以“本次按盲测分析”明确程序持有的 `benchmark_blind` 语境，参考字段留空。后续按用户允许的科学可行性澄清为当前样本组成/相似性/候选发现，并要求未知截断参数保留证据边界；另有计算预算优先的输入版本，均保存精确stdin与hash，不提供工具、阈值、成分或论文答案。日常默认 `expert`，可审查用户提供的任务参考资料；本次评价产物不进入盲测规划。

## 实现与验证

实现了原生峰状态及 feature namespace/view、色谱 gap fill 与统计插补来源分离、实测采集时间、理论前体化学门控及候选审计、QC 留出评价、纯训练预处理、真实 R/ropls 折内及嵌套验证、当前有效产物的范围与方法事实报告。新增能力由 A 按研究目的和证据选择，不固定四成分、QC 校正、PCA/HCA 或 MS2-only 统计范围。

主要验证记录保存在 `temporary_script/scientific_reliability_repair_20261012/task_chain.json`：

| 检查 | 实际结果 | 边界 |
|---|---|---|
| 语境、覆盖与自主 trial | 45 项通过 | 合成契约，不等于开放专家能力 |
| 测量、化学、原始 EIC 基础回归 | 370 项通过，2 项可选模型环境跳过 | 后续共享接线另行复测 |
| 真实目录、报告、trial、诊断回归 | 退出 0，240 个通过点，stderr 空 | 双 `-q` 不打印末尾统计行 |
| 真实预处理器与 R 折内联调 | 59 项通过，stderr 空 | 包含真实 step6 和 R 联合调用 |
| 两次旧固定矩阵 H2/H3 数值兼容性 | 退出 0，R²/Q²/VIP/p/q 值均在 1e-8 相对/1e-9 绝对容差内相同 | 原参数、原矩阵；不重复原 200 次置换 |
| 固定输入 QC、模型、化学、EIC 控制 | 已完成并独立读取审计 | 条件于旧提峰字典，不输入新规划 |
| S1–S8 真实专家决策探针 | 两轮各12/12生成、退出0；独立科学审查partial | 决策层、一次采样；不代替完整执行 |
| `python main.py` 第 1 次 | 退出 2，规划前停止 | 新 EIC 工具遗漏类别映射，已修正；无业务 run 产物 |
| `python main.py` 第 2 次 | API请求600秒超时后触发SDK重试，协调方取消，未进入分析 | 不计成功；日志保留 |
| `python main.py` 第 3–5 次 | 两次7200秒超时；一次退出0但热图QA/API错误 | 下文保留实际根因、修复与归档；均不计无报错通过 |

`MOA_test` 原缺项目声明依赖 `statsmodels/patsy`，已用 `pip install --no-deps statsmodels==0.14.4 patsy==1.0.1` 补齐。没有修改 `.env`、凭证或 CI 配置。

## 固定输入控制事实

第二次旧 MZmine 的 41,254 个 MS1 特征中，五个 QC 全有限的特征有 33,103 个，而五个 QC 均原生 `detected` 的有 5,634 个。有限强度不能当作真实检峰。这是测量支持敏感性事实，不说明其余特征全部是噪声，也不支持强制所有任务只保留全 QC detected。

以质量分层方式预先取 200 个全 QC detected 支持特征，时间 SVR 变体的 1,000 次留出评价均有效；中位绝对相对残差从 baseline 0.09650 到候选 0.07025。五个 QC 的中位残差均改善，但端点 QC 1/5 的 400 次评价属于外推。训练仅含其余四个 QC；这是 Python 变体、小样本有限证据，不是官方 R metNor 或外部独立质量保证。

在同一预先声明字典上，真实 step6 与 R/ropls 的 outer3/inner2 验证实际可运行。三个外层训练折从 H1–H4 中均选择 H4，外层 Q²=0.842786；首轮三次预定置换均成功，诊断 p=0.25；随后同一固定输入按完整预算200次置换，requested=valid=200、complete=true、failures=[]，Q²保持0.842786，p=1/201=0.004975。这仍是条件于共享字典和可交换性的内部证据，H4不推广为日常固定容量。外层 VIP 集合 Jaccard 为 0.486–0.569，仍有实质不稳定。特征字典预先按全 QC 支持选择，该上游条件已明确，不宣称原始数据全链或新队列独立验证。

使用当前生产化学解析器复核冻结的 1,774 条旧候选：10 ppm 下 1,221 条理论质量一致、389 条冲突、164 条不可计算。固定 top-k 集合的复核不等于重新检索，质量一致不排除异构体或共隔离。当前报告按 feature 和 ref_id 绑定候选证据，不串用同特征其他候选的质量判断。

从真实 mzML 的预先限定 20 个 feature、3 个文件读得 10,427 个 MS1 EIC 点、60 行诊断，其中 50 行可评价局部峰宽。采样覆盖一个 QC、一个空白和一个生物样本；该有限子集不代表全部样本峰提取质量。

## 失败保留与修复

联调失败包括 QC records 漏回传、DataFrame 排除索引误用、R 测试矩阵把特征标成样本、报告字段导入/别名缺失、嵌套包装器传入预处理不支持的变换/缩放键。已逐项定位，补真实边界回归。失败测试、修正前后退出码和日志均保留；测试红不计作执行子 Agent 质量失败。

固定控制脚本首次遗漏显式插补前 view，生产契约正确拒绝。诊断后仅将该次新 `controls` 产物移动至 `/data3/luxiang/trash/20261012_133533_scientific_controls_failed/controls`，日志保留，映射见 `controls_failed_archive.json`。旧 RAW、metadata 和既有历史结果保持只读。

## 未完成的最终标准

最终必须两次真实 `python main.py` 自然退出 0，A 规划、B 执行、C 生图和 MD/PDF 报告完整，无实际工具异常、失败重试或伪成功；当前有效 manifest、候选/统计身份、方法事实和 QA 可核对。软件通过后，再按冻结协议评价样本相似关系、关键候选及原组丰度方向与论文的一致性，并如实报告偏差。未取得这些证据前，不称论文复现达标。

后续新增采集事实携带与metadata缺顺序补用、七位Thermo时间戳兼容、MetNormalizer正值异常输出审计及报告事实，相关147项/108项定向回归通过。规划前增加ropls分层折样本容量检查，由A修订非法折数而不自动改值，176项回归通过。S1–S8具体问题见任务目录 `expert_decision_acceptance.md`，来源边界正确不等于整体专家能力达标。

## 完整入口新增失败证据与修复

`20261012_142511_048882` 进程退出0、B六项完成，但C热图单页1925行产生25,034个PDF碰撞失败，完整几何明细重复进入报告模型请求，触发两次HTTP400请求体超过16MB。不能将此称为无报错全流程。已仅向模型提供QA判定/计数（原始明细保留），C遇到实际解读错误或QA失败返回partial，泛用大热图改用现有60行分页渲染并保留完整入选集合。真实67/125行分页案例所有2/3页QA全PASS0失败，76项渲染/报告回归通过；真实C失败回执47项通过。

`20261012_140613_992198` XCMS广峰宽30–300秒路线实际计算后因7200秒预算到期未完成；`20261012_143115_453683` 执行到真实折内200次置换，由于每批重新启动R/ropls的开销在7200秒超时。R启动生命周期复用已通过27项真实数值对照，随后完成200次真实置换控制；宽矩阵另有平方级身份检查开销，已按精确数值保持修复。置换、折划分、学习与容量未为通过验收而缩减。

`20261012_154346_001195` MZmine的峰时长参数5–30实际单位为分钟，XML与日志显示resolver后0行；模型把类似秒值传入分钟参数。当前接口已明确MINUTES，规划同时展示不同软件时间单位，未自动猜测换算。失败运行已确认终止清理后归档，详见任务目录`main07_failed_archive.json`与相关归档记录。

已终止的两次业务输出移动至 `/data3/luxiang/trash/20261012_161648_scientific_failed_fullflows/`，nested超时输出移至 `/data3/luxiang/trash/20261012_163304_scientific_nested_timeout/`；原日志与关键审查证据保留，详见任务目录归档JSON。泛用render/R进程等相关实现仍在变化，既有运行不计作最终两次源码验收。

更新：复用R/ropls后的真实one-shot对照27项通过，OOF预测、VIP、选择H及3次置换的统计值均一致；完整200次冻结控制已完成且独立核对原始审计，最终入口仍未达标。重规划自动SampleType与显式同一角色列的等价绑定已用真实step6解析器判断，恢复执行表示而不改科学结果；62项回归通过，真正角色变化仍需科学理由和失效重算。main10出现CAMERA交接报错，原因是完整MS1与重叠MS2子集被当作两个独立输入矩阵拼接，造成样本重复；并非状态列混入样本。共享交接已复用complete_feature_views去除明确的重叠sibling，真实CAMERA读取回归等141项通过。main10已取消且cleanup确认后归档至 `/data3/luxiang/trash/20261012_180003_scientific_camera_handoff_failure/`。该修复使main10/11源码候选失效；已启动main12/13，尚无两次正式完成结论。

## 原始信号与XCMS分组的新实测证据

无化合物目标的全梯度控制：真实QC共有3645个MS1扫描，预定均匀解码500个，覆盖0.147–1260.237秒全部20个RT分箱，取得40个真实种子；按实际角色读取QC、样本、空白，120行EIC诊断中77行半高宽可评价、48行局部10%峰高支持范围可评价。样本与QC半高宽中位数分别6.923、7.071秒；各21个可评价局部支持范围中均17个短于30秒。它不能代表全部峰、不能把FWHM等同resolver完整duration，但足以否定未核查数据就把“典型峰几分钟、最短0.5分钟”当作实测依据。输出见357e77d9控制的`widths/survey_summary.json`，所有源解码成功，非有限/负值未裁剪。

当前main11 XCMS使用metadata_groups后仍未在13908个未空白过滤feature中找到Tyr/Phe/Lys近似质量。进一步读取**同一个真实xcms_object.rds**：centWave已检出50/34/31个相应10ppm内原始峰，覆盖25/30/27个文件；峰的完整rtmax-rtmin中位数4.756/7.149/5.603秒。对应多数peakidx被并入组内质量跨度200–996ppm的feature，汇总mzmed偏移；Trp也有112–689ppm的混合组。因此这次的关键原因是质量分组过宽，不能继续表述为“centWave从未检出”。核查产物为1db3938b控制的`target_peak_group_records.csv`，评价目标不会进入盲测规划。正在用相同检测峰、相同RT及样本分组/存在率验证安装版官方质量分组能力，尚未宣称修复完成。

同一对象的质量分组控制已完成：安装版xcms4.4.0的PeakDensityParam确有ppm参数，但原实现未传，实际binSize=0.25Da/ppm=0。初次控制尝试binSize=0在官方breaks_ppm触发invalid times（构造器未拒绝），已诊断归档；后续使用正的Da底限，其值由最低实测m/z×实际detector ppm推导，约0.001000163Da，与ppm=10共同传入。仍使用345554个相同detected峰、相同RT及分组/存在率。产生22179个分组，全部组内质量跨度中位数1.642914ppm、最大19.077997ppm，无>100ppm组；四种评价氨基酸近似前体全部恢复。这个控制确定了质量分组维度的作用，不把新增特征全部视为真实代谢物，也尚未证明MS2注释、差异方向或最终两次全流程。控制日志为737fc8c6，产物`regroup/summary.json`与`regrouped_mass_spans.csv`均已独立读取。

## 宽矩阵执行开销修复

真实main11折内日志每次R批约7秒，批与批间Python约200秒。代码检查定位到`transform_feature_preprocessor`对每个特征重复构造全部feature_id集合，`load_measurement_state`也重复构造，导致平方级开销。只将集合构造移到循环外。8000特征修复前快照/当前同输入控制：全特征变换36.2045→0.4692秒，部分缺失身份变换16.5616→0.1897秒，状态读取6.2128→0.3451秒；数值、顺序、缺失身份、插补mask、donor和错误文字完全一致。未改变模型、成分、折数或置换预算。首次控制的玩具强度均值错误低于原1000过滤阈值，在比较前被拒；改正玩具强度单位后重测，未改过滤标准或原数据，首次证据已归档保留。

main11/12/13在新实测根因修复成为必要后已取消，SIGTERM与cleanup均确认；部分原生产目录仍保留作为同输入控制来源，均未计最终验收，未根据论文符合度挑选好结果。

新增原始信号可选能力的真实生产调用已在31个当前mzML上完成，500个均匀MS1扫描/40种子/3角色样本，输出实际EIC与角色峰宽，无错误。包含真实MCP包装、种子排除统计矩阵的335项定向回归通过（39.15秒，stderr空）。随后补充质量分组actual参数向A诊断/C事实报告的接线，安排最后定向接线验证，未重复无关测试。

最后的实际分组审计→A诊断→C事实接线108项通过，stderr空。当前冻结候选为main14/15，同原始RAW/metadata/goal与明确盲测语境，尚未取得两次完整入口结论。固定输入控制与临时脚本结果仅作外部评估，不进入规划。

同一detected峰质量分组后的丰度方向控制（d2305a9d）退出0；仅将打印用5组均值矩阵并列到单行data.frame时产生4条row.names警告，实际CSV每个feature一行、样本列身份正常。Tyr/Phe/Lys/Trp各15个等级样本实测支持，DY1/DY2平均丰度均高于DY5。只证明原始detected面积的方向，无空白扣除/gap fill/统计插补，也未声称FDR或身份确证。全部均值与原始CSV已独立读取，完整入口仍须另外证明。

当前main15规划仍把0.5分钟峰时长下限作为“茶样峰通常较宽、安全排噪”的inferred依据，data_facts为unavailable，专门工具审阅也认可了它；未调用已注册的原始信号诊断。这是尚待实际运行确认的自主科学决策缺口，不能因为新增能力已通过测试就称专家能力稳定。main14自主选择detected状态QC过滤/CV容量，main15自主选择MZmine/fixedH2；二者均完整保留，不按计划与论文贴近程度预先筛掉运行。

main15实际MZmine矩阵674MS1/410MS2，Tyr与Lys在完整提峰矩阵中没有10ppm内前体；Phe166.0863/RT107.388秒与Trp205.09716/RT189.174秒有近似质量，但尚不判定同一真实信号或身份。后续自主重规划保持原提峰并过滤至166个特征进入统计，说明该回路没有自行调查短峰遗漏。完整运行继续保留至终态。已在独立snapshot准备科学审阅通道候选（7794badd），尚未采纳、未改变当前冻结源码。其目标是允许审阅者按通用证据请求有限计划修订，并保持原始来源/分组/已完成参数失效检查，不写入论文结果。

main15实际完成200/200折内置换，Q²_outer_global=0.44345148，p=1/201；166统计特征、149单变量显著、67VIP/联合入选。固定H2容量与当前矩阵条件限定已保留，不因高置换显著性掩盖上游遗漏Tyr/Lys。完整运行继续注释/图报告，暂无最终软件验收结论。

main15在phase2后重规划实际HTTP400：planning_prompt_audit.json最后请求体约21.48MB，展开约48,800行诊断，另有1.4MB限制列表。根因为内部_plsda_fold_inputs/_plsda_fold_runs被当作普通科学产物逐项扫描（训练折矩阵被重复当作新输入），_diagnostic_fact_lines仅压缩value大列表却逐项展开记录容器及完整source/limitations。已保留完整请求与所有审计，修复内部验证文件的诊断母集边界和摘要展开范围；不得用缩减200次置换规避。main14/15因此不能计最终版本两次通过，继续收集其终态证据。

实际超限请求只读重建验证（283bc8f1）通过：21,484,343→560,436字节，3538个原清单文件保留，公共科学矩阵记录7份、事实摘要415行；五个原等级各3例、模型与失败状态保留，原清单/总结/计划/请求审计哈希均未变。44项诊断/上下文/分阶段回归通过。

main14当前实测22179组、452836个关联峰，其中143160条填补事件。R测量来源记录逐条扩容DataFrame，具有平方级复制开销；改为预分配列表收集后一次写出，保持遍历、状态赋值与事件次序。真实旧XCMS对象同一250feature子集修复前/后CSV字节完全一致，耗时1.267→0.188秒；完整13908feature×31sample、81685event输出2.797秒。R来源保存没有改动检峰、补峰、统计或质量阈值。

专项科学审阅原只允许复述已编译参数，短system提示未继承科学判断原则。新增通用原则和结构化scientific_concerns通道：最多一次完整修订再审阅，仍有关切即明确未解决。双字段不能忽略关切；初始宿主预算/阶段/分组保护，诊断修订复用同一个已完成步骤变更理由/失效守卫。有效参数真实编译修订、负向护栏、旧单次调用等162项通过。没有固定工具、成分数、峰时长或论文答案。当前最终候选为main16/17，同原stdin已启动；main14旧源码计算取消后cleanup确认，保留原目录；main15按用户失败产物约定移入`/data3/luxiang/trash/20261012_200359_scientific_main15_replan_payload_failure/`，日志、请求审计和映射保留。

main16/17初始计划各8/7次实际模型请求完成，均未触发scientific_concerns修订通道；这不等于机制无效或专家能力已稳定。main16选择MZmine默认峰时长+mixOmics5成分，main17选择XCMSmetadata_groups+roplsCV最大4；均有31/31实际转换并进入提峰。后端选择和科学参数继续按当前实际执行评价，不把合理多样性当成失败。完整两个成功数量仍为0。

当前main16自主选mixOmics，实际R输出已开始生成但无统计/入选feature_views，已有namespaced注释和C联表会阻断namespaced_legacy_mix。未强迫切换ropls，而补mixOmics同一测量identity契约：真实统计feature/生物样本的原始尺度view、VIP/联合选择view继承上游状态及namespace。隔离候选66项通过、4项integration未选择；AST核对只有既有_write_mixomics_differential_table增加登记调用，其他后端模型函数节点未变。已采用，正在补实际Rmix官方路径检查，源码候选16/17不再计最终版本。该修复不改变mixOmics容量、检验或数值算法。

mixOmics生产身份衔接已用官方真实R路径及来源/报告检查52项通过（24.07秒，stderr空），保留实际R模型/统计阈值。当前冻结18/19两次新入口已启动，同原stdin。旧16/17继续保留实测诊断，但不计最终源码两次通过。

18/19均规划阶段exit2，replacement.parameters重复声明未填齐（共享项一致，row.parameters已与step完整相同），19另有SDK网络重试。程序只在fullrow和step一致、duplicate共享项无冲突时补遗漏副本字段，记录表示变换；明确冲突/未知字段保持拒绝。实际Planner单次响应与负向冲突87项通过。当前20/21实际规划均通过进入转换，源码哈希一致。

17已产出完整发现统计：四种评价前体均有MS2、FDR显著（Tyrq0.0345484、Phe8.7789e-6、Lys5.4779e-9、Trp2.6887e-9）；VIP分别0.891/1.105/0.962/0.879，不强迫全部VIP入选。全部实际PCA轴距离DY1/DY2最近。6000级折内R模型预算开销通过真实Rprof定位，apply/var/ropls拟合为主；线程控制只6%收益不采用全局线程方案。16/17因必要源码变更已取消清理确认，原控制产物保留，不计完成。

main20在31/31转换后，XCMS file_pattern为裸`.mzml`与当前`.mzML`文件大小写不符，实际R报No files。已把有限明确扩展名表示（*.mzml/.mzml/mzml及大小写）规范到当前官方扩展正则，保留任意自定义正则；52项通过。确认取消cleanup后归档`main20_failed_archive.json`。main21仍MZmin.5MIN路线运行，源码因契约修复失效不计最终完成。新增生产提峰输入的独立源MS1事实记录准备中，目的让重规划看见被截断前的信号，仍不自动改阈值。

针对重复自主选择30秒下限却缺独立原始证据，MZmine当前input附带有界源MS1事实实现已加入metadata_csv/inspect_source_signals（可关闭资源选项）。它不增加固定MCP步骤，不改请求峰时长，不依赖已提取特征；完整当前mzML梯度500scan/40seed/3role原始EIC先于resolver，与被保留字典分开审计。无native格式/失败支持明确状态，内部seed排除统计矩阵，写审计失败可见。167项二进制信号/producer/import/catalog/执行/诊断回归通过，最后真实31mzML的事实MCP/A接线控制正在运行。

下一次入口仅澄清研究目的为本批组成探索、相似性、候选发现，不建立未来样本预测器；属于用户允许的科学可行性调整，原问题、RAW/metadata/5groups与冻结论文比较标准未改，算法/软件/验证强度仍自主选择。记录于stdin_exploratory_blind.txt与verification_protocol.json。

真实源事实控制发现通用EIC抽样在有时间戳时3个QC占满预算，专用raw survey现优先覆盖实测角色，不改原feature-EIC抽样与预算。新增多QC代表性负向回归116项通过；真实31mzML重测40seeds/500扫描覆盖QC/sample/blank，QC/样本局部FWHM中位数7.071/6.923秒，MZ请求下限0.5MIN保持不变，actualMCP→A事实连通（ee520277）。最终22/23已按澄清探索目的的stdin_exploratory_blind启动，原问题/数据/metadata/比较标准未更改。

main21（20261012_212556_940192）真实自然退出0、A/B三个phase全部completed、Cok，5图/0未完成，无delivery_failures，MD/PDF/科研图册已生成。该运行旧源码MZ30sec下限仍674MS1/177stats且缺Tyr/Lys，不能以软件全流程完成称论文科学达标，独立validate_fullflow另行核查全日志/QA/身份/FDR。最新22/23仍执行中。

main21完整日志/回执/原生图件QA独立核查软件pass=true，无实际错误。首轮科学checker把ropls本地兼容副本differential_feature_table及handoff拷贝误计为独立统计表，已修正仅取当前producer与后端主表，不改科学标准，重测以给出具体信号缺口。软件通过仍不计当前22/23最终源码两次验收。

完成main21的独立科学判据后确认：统计producer `_provenance/feature_views.json` 已正确写statistics/VIP/joint与MZnamespace，但MCP通用formatter未携带这些views，主manifest仍schema1/所有record0views，C无法可靠联表（namespaced_legacy_mix）。这说明此前局部producer/C测试未覆盖真正的MCP→manifest→C串联，旧软件通过不证明身份契约闭合。已只读取明确当前outputdir的生产views加入MCP结果，新增真实formatter/ArtifactManifest/Cload联调以及原已完成运行producer重建控制，不遍历历史也不编造来源。当前22/23因此不能计最终源码版本。

实际MCP→manifest→C view transport修复77项通过；同一实际完成main21producer只读重建控制fb402483通过，manifest schema2/6views，U177、M410、A46，筛选注释联表表已产生、namespace_boundary空。模型/数值/原产物未变。最新24/25冻结源码已启动；22/23仍用于检查已收到source事实的实际重规划，原结果全保留。

旧22前处理重复确认由同一已登记producer的符号链接物理别名与真实路径未统一导致；原step1/2科学参数未变，只改角色列。ActAgent只对当前manifest已存在的真实路径等价别名归回逻辑输入/输出，保持科学params，实际symlink/manifest复用指纹检查与分阶段保护33项通过。旧22/23因必要源码改变取消保留所有部分结果。最新26/27按冻结源码/同探索目标input已启动；24/25已通过规划并继续诊断，但不算最新源码两次验收。

actual24计划同时声明fold_preprocessing/fixed/max_components，这一组合在真实后端明确被拒；现于规划校验提前返回A决定使用fixed或cv，不自动改科学容量。错误查找helper初测24/39已纠正并保留证据，最终63项通过。当前28/29冻结源码，stdin仅进一步明确未知截断/合并参数不按茶样类型猜测（合法默认或有界实测），没有提供数字阈值、软件、成分或答案。原RAW/metadata/问题与科学比较标准保持。26/27因这条必要hardcontract改动取消，24/25已XCMS提峰仍可提供当前实测诊断。

最新冻结28/29仍在规划，源码变更检查一致。到目前，真实软件全流程main21独立pass（exit0/全部phase/C5图QA/MDPDF），但非最新版本且科学不符（Tyr/Lys缺失及当时manifest丢views）；最终“无错误且科学接近”的两次验收数量仍0，不将纯软件通过混入最终要求。所有最终候选与失败/取消记录保留task_chain及runtime_checkpoint，取消不按论文符合度筛选。

28/29初始计划未实际改组，但程序group_design_policy误为explicit_user_defined：原用户文字“合并真实信号”被裸合并关键词当分组授权，尽管同句要求保留原始等级。已修groupintent只接受分组/等级或明确命名A和B合并，保留原始等级优先independent；离子/峰合并不产生group权限。首测捕获显式后续A和B合并回归（1failed88pass），已恢复该真实用户反馈语义，不放弃严格样本分组边界。修复验证后仍需最新两次入口。

当前最新冻结30/31，保留原始等级的group授权判断修复89项通过；旧24/25/28/29在必要源码更改后取消，SIGTERM/cleanup确认，部分原目录保留只读证据，无依据将它们计作成功。源文件hash与冻结manifest一致。最新两次尚未进入全链终态，最终无错误+论文科学比较两次通过仍未完成。

CAMERA通用对齐行过滤现通过共享writer继承测量state/NS，不改冗余算法/阈值/保留丰度。实际producer/MCP/state及原CAMERA套件129項通过，当前32/33冻结源码入口已启动，原任务/科学比较标准未变。30/31在转换阶段因这条必要identity修复取消，所有部分产物保留，不计成功。

最新32/33规划均完成并保留原分组；32为MZmine默认提峰范围、kNN→fixedH2/200置换、33为MZmin.05MIN/minheight10000、CV最大4/折内预处理200置换。两次31/31转换完成、MZ提峰进行中，当前源码/输入hash无变化；没有实际报错，但尚无完整矩阵/终态验收。

32/33过滤完成分别7170/18276统计输入，模型主体拟合开始无错。33选CV+fold_preprocessing，真实批成本预示200嵌套置换可能超过固定入口两小时，但原运行继续保留至终态，不减少置换预算。按用户允许科学可行性，额外同源码34仅明确有限预算优先当前组成/相似/可追溯候选发现，不声明未来预测性能、不择优优化模型，不指定工具或数值阈值；原论文科学比较判据未变，所有实际运行完整记录。

33已产出发现统计18276features，四种MS2前体候选FDR均显著（q<4.3e-8），PCA全部产生轴上DY1/2最近；真实嵌套观测inner/outer正执行，尚未完整200置换。32固定矩阵H2/200仍R计算。预算优先组成发现的34同源码已自主选XCMSmetadata_groups→QC过滤→fixedH2/200，没有规定工具，实际转换开始。所有最新运行原结果保留，尚无最终两次科学/软件同时达标。

**首次最新源码的软件+科学同时通过**：main32真实python main.py自然exit0，A/B三个phase/C4类图及分页/MDPDF完成；独立df0b7d8f验收software/scientific/overall均true、失败列表空。四AA质量相容MS2候选/实际FDR/原组方向和DY1/2最近，以及入选黄酮/氨基酸类交集均成立。原模型H2的R²Y/Q²0.500/0.493和all4VIP<1差距仍披露，未强制VIP或4成分。完整独立证据`main32_final_acceptance.json`。另main34phase1后工具审阅连续3候选缺少Step2–6tool_decisions被程序正确拒绝，不作软件完成；不放宽工具/科学审阅。额外同源码/同预算发现目的35已启动，所有失败记录保留，不更改论文判据。

main33已被固定7200秒测试器SIGTERM（真实嵌套200置换尚未完成），main34自然exit3（phase1后科学工具审阅三候选漏决策，后续未运行，C缺数据），均不计通过；完整日志保留，cleanup确认后原业务产物按用户规则移入`main33_34_failed_archive.json`所示trash。main32在23:24:41冻结源码后完成，332文件hash至今全同，仍计首次通过。main35同预算发现目的执行中；另同源码、同main32原stdin的main36已启动，只把测试watchdog延至8小时，模型预算/参数/数据/科学标准无变化。

main36启动约22秒exit1，根因是主Agent新增长时限临时profile遗漏正式moa-main的可写runtime/项目外产物挂载，Chroma初始化readonly；没有业务运行目录，源码不需修复。执行代理命令/日志报告正确，此次不计成功。当前控制器临时profile不能继承正式profile的项目外输出挂载，保持现有已核验moa-main配置运行35，不改业务输出、不静默放宽权限。

main37使用原已核验moa-main正式profile与同main35预算发现输入已启动；仅纠正main36测试配置缺挂载，不改程序、输入数据、科学判据或输出路径。所有尝试完整保留，不将main33/34/36失败记为通过。

main32同一真实MZ提峰结果的事后范围计数：59294完整MS1、2636配对MS2、1587为MS2且原生RT0–12min，1279再满足五QC面积>1000；7170实际统计集合中符合该范围1016。与论文920接近的是此范围子集，不是完整发现矩阵。未运行MetNormalizer/数值减背景/合并组，不把事后计数当重新分析或全detected精度证明；证据`main32_scope_comparison.json`。

长时限main38已通过同一External Agents插件任务级Controller启动DeepSeek。任务内完整复制已核验固定moa-main命令/env/native writablePaths，仅timeoutMs28800000，不写插件持久配置、不改业务路径/源码/科学方法。启动前332文件hash全一致，原同main32证据探索stdin保持。具体配置`main_long_reviewed_profile.json`，连续状态`main38_controller_status.json`，stdout/stderr仍由插件保存。main35/37继续保留到终态，不以论文符合度提前取舍。

实际main37原生RDS审计9891c39c明确snthresh=10而审核参数1000；M3 validate_stage旧模板把建议上限30当硬约束回退，导致参数自主权丢失。其重规划试图改S/N却未逐项给理由，exit3/Cfailed，日志和原生参数证据保留。M3现对tool_selection_version=1已审核计划仅提示模板建议，MCP schema类型非法仍明确抛错，后端/domain仍验证；未审核legacy保持既有兼容回退。首轮219pass1新增test字典属性typo，已修正并重测；没有放宽科学/重规划保护。main32仍证明此前软件/科学一次通过，但必要源码改动后最新版本最终计数重置0；main35取消cleanup确认/main37自然失败，原产物移至main35_37_parameter_override_archive.json所示trash。旧源码main38仍受任务级Controller监控至终态，不计最新源码。

Reviewed参数契约修复最终220项全通过（ec50386d，18.00秒，stderr空）。包括真实注册表类型、非法类型明确失败、已审阅S/N1000与7置换保留、实际M4→MCP实参不被覆盖，以及原未审核兼容行为。当前39/40源码冻结；两次入口使用同预算发现stdin（原问题/RAW/metadata/5groups/科学判据不变，无方法/数字答案），任务级固定原moa-main配置只延长watchdog。旧38继续留到终态作当前缺陷控制，不计最新版本。

main39自然exit3，A/B三phase完成，C5图/MDPDF已生成但PLS图QA失败（Figure2）。科学上Tyr q=.0534368未达预定.05，其他三AA显著、全5PCA轴DY1/2最近，此偏差不放宽。PDF实际两个标签trace分别217–243与249–275，引导线x246.525只穿空白；旧QA把近邻labels合并整行bbox误判，图面未穿字。修复按实际非空span几何+同文本trace绑定，未改任何碰撞阈值。原生PDF只读重审2dae2271PASS且hash不变；初轮47pass1真正重叠反例捕获匹配问题，修正后48项通过（c4bb2261，35.92秒）。旧38/40/41已停止，SIGTERM/cleanup确认，因必要QA源码修复不计最终版本；全量日志/产物保留，当前最终计数0。

Final trace identity guard后原main39实际PDF只读recheck52440a1e仍PASSfail0warn0、hash不变，48项正反例完整通过。旧38–41终态/cleanup确认后按main38_41_superseded_QA_archive.json完整移入trash，原回执/报告QA失败保持不变，不把修复后重审改写成旧入口成功。当前333源文件冻结42/43；原问题、数据、分组、stdin和科学判据保持，最终两次入口重新开始。

main42exit2前期工具审阅：完整step参数与decision参数逐值一致，replacement.parameters空{}而不是冲突，旧completion条件拒绝全空副本；当前只在两份完整科学声明已一致且replacement确有dict字段时补齐重复表示，显式冲突/未知/缺backend守卫继续生效。89项通过443cd292（9.90秒，stderr空），没有改科学参数；失败plan保存main42_failed_plan.json，未分配业务目录。main43必要sourcefix后SIGTERMcleanup确认、转换部分原产物移入main43_duplicate_archive.json。当前44/45再冻结，两次全入口重新开始，标准不放宽。

main44exit3：第一阶段3项成功（19014提峰→9580detected过滤），诊断review三候选reason_selected_tool与FBMN身份不一致；旧revised_plan是审阅前正确row，最终失败rawresponse未保存，不能认定合法别名或放宽保护。完整日志/request保留，testcleanup确认且实际worker已无进程后原业务目录移入main44_review_failure_archive.json。源码未变，45phase2继续，新增同源码/同stdin独立46，所有失败完整记录。

main45的折内200实际完成：Q2_outer_global=.4886591145，p=.004975；phase3Cosine实际失败，原因theoretical策略缺precursor_ppm_tolerance，FBMN成功。上一进度将注释阶段完成误说成注释成功，已按回执纠正。A漏依赖校验已复用生产validate_ppm_tolerance，缺/0/负/非数值/无穷显式拒绝，合法显式ppm及legacy保持，113项通过fedd3a6a（19.12s，stderr0）。不自动补容差，不改科学质量窗；最新47/48冻结，45/46因必要源码修复取消请求。新输入恢复已记录stdin_evidence_exploratory_blind（与main32相同）；预算澄清输入的全部失败和999运行仍保留，原任务/数据/分组/比较标准不变。

main47最新源码自然exit0、A/B/C完整报告/图册，独立5a4b8511software_pass=true/scientific_pass=false/overall=false，software_failures=[]；Tyr/Lys链不支持，保留main47_final_acceptance.json及原报告作为软件完整且科学失败证据，不移走成功软件产物、不计最终科学通过。当前source无改动，48pooled8406stats四AA FDR显著并在200fold验证，49XCMS15ppm提峰；所有尝试全部保留，专家稳定性仍未解决。

main48exit3，fold200/谱库/网络实际完成、四AA q<.05，但Cheatmap/network出现QA falsepositives（624/13）+类别分布missing_data。根因PDFspan文字与逐字形trace重复计数、计划选择chemical_class_distribution却无相应countsproducer。QA以可见span绑定同一完整/拆分trace一次，保留真正重叠/穿线反例；类别图dependency复用C真实图型解析（含中文），要求真实classificationproducer/供应counts或由A选择chemical_class_bar显式推断。99项通过9b8657b2（58.59秒，stderr0），原两PDF只读08dab519PASSfail0warn0/hashunchanged/阈值不变。当前50/51再冻结；旧47软件通过仍不计新源码，48实际失败不重写，49必要sourcefix取消请求，所有原结果保留后按失败/取消规则归档。

main50exit2：replacement.parameters字段整个遗漏，而完整step/decisionparameters已一致；仍是重复表示缺失。只把缺字段视为空重复声明，已有一致的两份完整参数提供唯一绑定，显式None/错误类型/冲突仍拒绝。101项通过daa380bf（18.85s，stderr0）。51必要源码修复取消请求；52/53重新冻结，原分析问题/data/metadata/groups/evidenceinput/sciencecriteria不变。

main52exit2前期compilecontractrepair三次仍选OpenMSFileConverter直接ThermoRAW，而实际工具输入为openMSspectrometry目录；能力不兼容保护正确拒绝，无业务run分配，不改工具能力放行。当前source未变，53继续，新增同source/stdin独立54；该失败保留专家策略稳定性证据。


## 最终冻结源码第一轮：main53

实际入口 `conda run --no-capture-output -n MOA_test python -u main.py`，2026-10-13 11:46–14:57，业务目录 `20261013_115214_478907`。七个 B 阶段全部成功，无失败/跳过/降级，完整日志未发现实际 API/工具/渲染错误，C 五图与 MD/PDF/发表包完成。独立验证 `9f3f8e04-885d-4f59-8907-7f72da85912a` 退出 0；26 页报告及80页图册均可读。直接科学热图的原生 receipt 仅记录预览 QA，因此另由 `80791dc6-330e-4c28-a6d4-9eb631d53804` 对75个实际分页逐页复核，全部 PASS，2596行无重复完整覆盖，PDF hash 未改变；不把补充检查宣称为原生全页审核。

统计输入7158特征，真实 R/ropls 固定两成分、固定矩阵验证，R²Y=0.498705、Q²=0.492815，999次置换 pR²Y=pQ²=0.001。全五个已产出 PCA 轴的组质心距离 DY-1/DY-2 最小。Tyr/Phe/Lys/Trp 均有理论前体及 MS2 候选、FDR<0.05，DY-1/2整体平均高于DY-5；VIP约0.712/1.003/0.718/0.542，不能称四者均为VIP关键物。注释205个特征；统计入选候选中存在黄酮与氨基酸类别。候选不等于标准品确证、不能声称完整复现23个结构或论文模型性能。

完整证据：`temporary_script/scientific_reliability_repair_20261012/main53_final_acceptance.json`、`main53_pages_acceptance.json`。333个生产/测试源码hash仍与启动冻结版本相同。


### 同源码追加运行 main55 的真实失败

17:16启动同源码同stdin；17:30:52专门工具决策审阅发生API重试，已违反无报错标准。按任务控制器取消，SIGTERM及cleanup confirmed；停在规划阶段、未分配业务run目录，没有业务历史产物可移入trash。完整stdout/stderr和控制器终态保留，不计成功，不归为执行子Agent质量失败。main56按相同输入与源码另行登记，main54继续运行，所有最终运行结果纳入记录。


### main54 容量选择检验未完成

同一最终源码在12:00–20:00运行8小时后，固定test profile watchdog以SIGTERM终止（cleanup confirmed）。实际矩阵18821特征、固定矩阵CV1–9成分、200次每置换重新选容量。候选曲线选H=6，内部Q²=0.887964；截至终止没有完整置换表/统计交付/C/报告，不能使用该候选值宣称完整验证或全流程成功。未发现R异常不等于跑通；此轮不计验收，实际失效属于运行预算与所选方法计算量不匹配，重复phase1转换也占用了预算。完整调度日志保留，诊断后业务目录移至 `/data3/luxiang/trash/20261013_200201_scientific_main54_validation_timeout/20261013_120703_375654`；映射及选择性只读证据为`main54_timeout_archive.json`、`failed_fullflow_evidence/main54/`。不改阈值/成分来补报p值，不归为执行子Agent质量失败。main56继续运行。


### main56 外部测试后端配额中断

20:20:45外部DeepSeek监控会话返回真实`402 ... Insufficient account funds`（`session.jsonl` turn/end，step251），控制器终止其仍在运行的业务进程SIGTERM，cleanup confirmed。此前主模型及折内预处理检验进至161/200，未见MOA实际异常，但全流程/报告未完成，不计通过；属于执行环境阻塞，不是子Agent质量拒收，也不证明科学失效。完整插件日志保留；诊断后业务产物移至 `/data3/luxiang/trash/20261013_202348_scientific_main56_deepseek_quota_interrupt/20261013_174014_250284`，映射`main56_quota_archive.json`。按AGENTS优先级真实回退Claude，同命令/env/stdin/源码/标准，只修改任务级临时控制器允许supported backend，未修改生产源码、凭据或插件持久配置。


### Claude禁用与原生Codex测试回退

任务main57尝试Claude启动被真实 `BACKEND_DISABLED` 拒绝，说明为用户暂时禁用；没有worker、业务run或测试。未修改开关或绕过该禁用。按AGENTS原生Codex级测试回退，由`/root/native_fullflow58`执行任务级`native_main_runner.py main58`，该脚本逐项核对既有reviewed fixed profile的命令/cwd/env/8h预算及333源码hash，输入仍为同stdin。插件backend不支持codex，因而未传不存在backend，原生执行日志/状态单列；业务产物沿用main.py原目录。该回退仅改变测试执行者，MOA本身模型和科学方法未变。


## 最终两次运行结果与论文数值

两次都在`MOA_test`从原始31个RAW和原metadata启动，引用留空、同一盲测探索目标、同一冻结源码；未提供论文答案、工具、特征目标、模型成分或筛选目标。第一次由DeepSeek固定profile执行，第二次因DeepSeek402余额阻塞、Claude用户禁用按AGENTS回退原生Codex，实际MOA命令、模型、数据、环境、输入未改变。`attempt_2`表示第二个阶段执行轮次；当前receipt中没有失败重试，不能由目录名推定有报错。全部历史失败、中断及未接近结果保留，未只收录最好两次。

| 指标 | 第一次 main53 | 第二次 main58 | 论文LC-MS |
|---|---:|---:|---:|
| 处理后进入统计的特征数 | 7158 | 9580 | 920 |
| PCA前两轴累计解释率 | 64.95% | 67.05% | 74.8% |
| PLS-DA分析组数 | 5 | 5 | 4 |
| PLS-DA预测成分数 | 2 | 2 | 4 |
| 置换检验次数 | 999 | 200 | 200 |
| R²X | 0.6495 | 0.6705 | 0.913 |
| R²Y | 0.4987 | 0.4988 | 0.998 |
| Q² | 0.4928 | 0.4941 | 0.992 |
| VIP>1.2特征数（同阈值只读计数） | 1565 | 2134 | 102 |
| VIP>1.2有注释特征数（唯一feature_id） | 43 | 42 | 23 |

论文正文§3.3给出920、74.8%、四组、R²X/R²Y/Q²、200次和VIP>1.2的102/23；图5D实际标注“200 permutations 4 components”，已从`docs/references/_page_8_Figure_2.jpeg`核对，未从用户示例图片复制数值。两次MOA原生使用VIP≥1或>1筛选；表中的VIP>1.2是当前实际VIP按公共阈值只读重计，不重拟合、不替换原生集合。注释按理论质量一致候选的唯一特征计数，不把492候选行等同492代谢物，也不代表与论文23个结构逐项对应。

范围和验证限制：MOA统计为过滤后MS1矩阵、原五等级，PCA仅生物样本；论文为其经过MS2/RT/QC等处理的范围，PCA含QC，PLS-DA合并最高两档为四组。MOA报告Q²是同R/ropls的固定矩阵折外one-hot预测估计，不能与SIMCA论文数字直接等义比较，也不支持独立外部预测。预处理仍在全矩阵执行，不能宣称原始全链无泄漏验证。两个最终模型都固定H=2，容量选择能力已经实现、另有固定输入和实际main54候选曲线证据，但自主规划没有稳定使用充分容量依据；“为画两轴固定两成分”的理由仍不足。这项专家科学决策不足不得被两次流程成功掩盖。

已通过的主要科学对照：两次全五个已产出PCA轴的组质心距离均DY-1/DY-2最小；Tyr/Phe/Lys/Trp均有质量一致MS2候选、FDR<0.05、DY-1/2整体平均高于DY-5，理论误差约0.595/0.391/0.407/0.097ppm；统计入选注释有黄酮和氨基酸类别。四者的VIP并未都>1或>1.2；该证据不等于论文全部23个结构或其关键物集合复现。

| 交付核查 | 第一次 | 第二次 |
|---|---|---|
| 自然退出码 / 实际日志报错 | 0 / 无 | 0 / 无 |
| B工具成功/失败/跳过 | 7/0/0 | 6/0/0 |
| C图件 / 交付失败 | 5 / 0 | 5 / 0 |
| 全部分页PDF补充审核 | 75页PASS，2596行完整无重复 | 102页PASS，3563行完整无重复 |
| 报告 / 图册PDF | 26页 / 80页全部非空 | 26页 / 107页全部非空 |

两次业务目录分别`20261013_115214_478907`、`20261013_203308_946415`。逐项完整验收`main53_final_acceptance.json`、`main58_final_acceptance.json`；逐页QA`main53_pages_acceptance.json`、`main58_pages_acceptance.json`；实际表格提取和源文件`final_comparison_metrics.json`。原生科学热图审核仅预览页，本轮另行执行全部分页QA，不伪称已修复原生全部分页审核机制。成功业务产物保持原样，PDFhash核查未变化。

实现交付与未解决项：状态/身份/范围、XCMS质量分组、化学前体约束、QC留出评价、训练折预处理、真实R验证、参数自主性、重规划/图表合同和报告事实等工程修复已实施并有相称回归。最终两次流程和主要趋势验收通过；严格论文数值接近、开放专家稳定性及完整23物结构确证未达标。EXP-7两轮实际模型探针保留partial，200次嵌套固定输入控制未完整结束，不用小预算联调冒充完整检验。所有失败、基础设施阻塞和回退见任务链，不以两次成功推定以后任意自主计划稳定。
