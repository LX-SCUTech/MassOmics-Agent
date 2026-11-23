# main.py 规划—执行—生图—报告修复方案与验收

日期：2026-09-16。状态：已完成，真实全流程验收通过。授权：用户明确要求调研、制定方案并执行，使用指定的五项输入反复验收到全流程无报错。无需再次审批实施。无 Git 提交、配置密钥修改或历史产物删除。

## 目标与验收

从项目目录真实运行 `python main.py`，依次输入用户给定的 raw 路径、metadata 目录、31 样本描述、都匀毛尖分析目标及参考文献路径。保留现有 EOF 采纳计划机制。必须满足：进程退出 0；A 生成合法可执行计划；B 无 failed/skipped 阶段且关键产物有效；C manifest 为 ok，计划图实际生成、Markdown/PDF 报告均存在；日志无未解决异常/算法失败。不能通过吞异常、硬编码成功、伪造观测或跳过失败步骤达到验收。

缺少逐样本活性、TPC/TFAA、感官观测，不能计算所述关联；必须在报告明确“未执行/尚未验证”，不得借用论文结论作为本次测量。算法运行成功与科学阈值达标分开记录。

## 已验证根因与设计

1. MetNormalizer：计划 qc_column=QC，但元数据只有 Sample/Group、15 行；实际 _load_metadata 第113行 KeyError。补全用户已经明确的 QC/blank 记录，增加 SampleType 与 is_qc；不虚构批次或进样次序。原始 metadata 先备份。A 获得真实列/样本角色摘要，B 预检绑定实际 QC 列、验证 QC 数量和显式列存在。未知列不能继续走到昂贵处理后才报错。
2. 顺序与缺失值：当前校正在 kNN 前，校正内部 NaN→0 会破坏缺失语义。将已有 kNN 移至 MetNormalizer 上游；无插补步骤时插入一处，改写消费者连接并保持图来源同步。MetNormalizer 公共入口拒绝不完整输入和少于3个 QC；multiple=1 必须有真实顺序，multiple>=2 使用相关峰且清楚说明无真实进样序。
3. 样本角色：QC/blank 用于相应质量过程，不能当成第六、第七个生物学组。统计共享 metadata 入口过滤明确控制角色，保留无角色旧格式兼容；C 图注仅描述实际绘图样本。
4. 谱库：默认取消前50谱截断，显式用户限额继续可用且报告实际覆盖；Cosine 实现与 MCP wrapper 统一0.02 Da母离子/碎片默认值和0.5强度指数，None显式关闭母离子过滤。库匹配 top_k 约束独立于网络参数，保留计划top_k=3。
5. 汇总：区分 failed/skipped，保存每条QC布尔结果，保留旧字段兼容。不把默认未启用的检查解释为科学质量通过。
6. C衔接：插入/移动步骤时同步 visualizations 与 plot_specs 来源。五组整体统计不生成不存在的两组 log2FC 图。main 打印 C 状态、图数和报告位置；失败必须非零退出且原因可见。
7. 后续实际遇到的失败：沿本次调用路径定位最小责任边界，增加必要回归后修复；不得扩展到无关历史维护。

保留现有 A/B/C 架构、工具和本地 R 依赖。该任务为一个端到端修复，设计与执行计划合并记录，避免重复文档。外部检索工具本轮返回403，算法接口以本机官方包/源码、用户给定文献及实际产物验证为准；不将无法读取的网络内容作为证据。

## 实施顺序与责任

1. 主代理：备份、metadata、规划上下文、B预检/顺序/图来源、统计样本过滤，核对blank处理与真实校正数据。
2. matching：默认鉴定覆盖/母离子约束/top_k及回归；统计总结修复。
3. batch_contract：MetNormalizer输入契约、官方R校正可执行性及回归。
4. report_chain：C报告范围、实际样本叙述、CLI报告诊断和回归。
5. 主代理整合：聚焦回归→真实main.py→检查B/C产物；若失败，修复并重新执行必要边界，最终必须从main.py给出完整新运行证据。

## 验证与留痕

- 单元/集成：metadata/QC、填补前置、角色过滤、谱库默认值和top_k、summary状态、C失败可见性、图来源及必需PDF等行为测试。先复现对应失败再实现。
- 实际数据：31个文件完整转换与检测；校正记录5个QC；监督统计只含15个实验样本；谱库查询数与实际MGF对应，匹配质量差满足设置；网络/绘图/报告确实落盘。
- 检查图像/PDF可打开、无“无法嵌入”占位；报告区分结果、方法与缺失观测。
- 运行日志与输入：temporary_script/main_e2e_20260916/；最终运行目录、退出码、通过检查数在本文件回填。

## 实施与验收记录

- 已完成上述元数据、预检、顺序、样本角色、Cosine、summary与C诊断修复；保留用户原始metadata于任务backup目录。
- 明确补充背景处理：KNN按生物样本/blank观测均值比值≥2（与既有XCMS默认一致）过滤，不是直接强度相减；检出率/强度筛选只用生物样本，保留QC、排除blank。实际CAMERA2241→背景1380→检出率1368，输出20样本、填补49缺失。
- 小规模真实官方R MetNormalizer通过；填补+校正模块56通过、1项既有夹具缺失跳过。主链定向68通过；跨预检/适配器与多输入重连36通过。
- 首轮main_01退出2：LLM将单一mixOmics步骤标为comparison，多次模型修订仍失败。已在语义编译责任边界将单工具比较规范为sequential；不改变五组统计方法，51项规划回归通过。该失败发生于A，未产生新的RAW处理产物。
- /data2仅余约3GB，后续产物通过进程环境MOA_OUTPUTSPACE指定任务runtime软链接（根卷临时目录，约159GB可用）；未改.env或移动/删除既有产物。使用现有完整Python环境temporary_script/validation/clean_py310_20260911/bin/python，非共享base环境。
- 第二轮main_02运行中，最终目录与验收结果待回填。

### 独立审查处置与补充验证

- 接受：metadata_csv 属于执行适配器托管参数，预检不得重复写入 tool_parameters。已复用适配器既有CLI注入，增加跨边界回归。
- 接受：kNN前移后，FBMN多输入列表须逐项重连到校正结果；已修复并通过回归。图source_artifact由既有编译器重建，不增另一套替换逻辑。
- 真实下游探针发现：FBMN从全量MGF建立947个无定量节点。现只保留MGF∩定量ID，无交集失败；Pearson与组均值仅使用生物样本。修复后真实1368节点/410边，95项网络测试通过。
- 全量非集成回归：2377通过、7跳过、20未选、1既有xfail；两个失败是与FBMN子任务同时执行时收集到的RED用例，之后该责任边界95项GREEN覆盖并解决，不以跳过测试处置。
- 静态检查：preflight、artifact_bridge及新增主链测试通过；部分大文件存在原有长行/旧导入规则问题，未扩大为无关格式清理。

### 最终代码验证（全流程仍待完成）

- 补充修复：ArtifactManifest复用FEATURE_TABLE_CANDIDATES，MetNormalizer多份辅助文件不再阻断FBMN；真实上一轮manifest已成功解析到校正正本。交接与C回归42通过。
- 补充修复：C传入完整metadata文件路径而非父目录；真实C探针3张图全为rendered、0回退错误，9页PDF/3图；CLI和验收拒绝隐藏渲染失败。C相关53通过。
- 源码冻结后全量非集成回归：2383通过、0失败、7跳过、20未选、1既有xfail；64项第三方/旧代码警告，267.89秒。日志regression_full_final.log。
- 第三轮main_03使用冻结版本，从31 RAW重新开始；run_20260916_154138正在执行，不把先前探针算作最终验收。

## 最终验收结果

- 命令：`PATH=/data2/luxiang/MOA_complete/temporary_script/validation/clean_py310_20260911/bin:$PATH MOA_OUTPUTSPACE=/data2/luxiang/MOA_complete/temporary_script/main_e2e_20260916/runtime PYTHONUNBUFFERED=1 python main.py < temporary_script/main_e2e_20260916/stdin.txt > temporary_script/main_e2e_20260916/main_03.log 2>&1`。使用指定五项输入，EOF按已有审查入口采纳计划。
- 最终进程退出码：0。A真实调用模型生成计划；B 8成功/0失败/0跳过；C status=ok，3张图全部rendered，无复制旧图掩盖错误，0未完成。
- 运行：`temporary_script/main_e2e_20260916/runtime/run_20260916_154138`（真实路径 `/tmp/moa-main-e2e-20260916-2y7cri5x/run_20260916_154138`）。
- 输入31/31转换成功；校正1368特征、15生物+5QC，11blank从分析矩阵排除；PCA/PLS-DA均15生物样本；网络1368节点/391边、0无定量节点。
- Cosine全量2315张谱，239条候选/126特征，每特征≤3命中，最大母离子差0.01134 Da（设置0.02）。候选不等于确证鉴定。
- 125项产物/日志验收全部通过；独立分析交接断言全部通过。PDF可打开，9页、3个内嵌图，首个含图页面已人工查看，图文无嵌图失败占位。最终18个源码/metadata SHA256与冻结指纹一致。
- 最终交付副本：`temporary_script/main_e2e_20260916/deliverables/run_20260916_154138/agent_c_output/final_report.md` 与 `final_report.pdf`，保留figures相对路径。大型中间产物保留在根卷临时目录，项目源码、metadata及小型交付不依赖清理这些中间文件。
- 日志：`main_03.log`；证据：`evidence_final.json`、`evidence_analysis_final.json`；完整非集成测试：2383通过、0失败（跳过/xfail见前述）。
- 科学边界：未提供逐样本活性、TPC/TFAA、感官测量，未计算或声称验证对应Pearson关联，报告正文明确列为未完成目标。无真实进样顺序，使用官方相关峰QC校正并记录软件行索引，不将索引当测得顺序。
- 未修改.env/密钥/CI/CD，未提交或推送Git，未移动或删除既有数据/历史产物。原metadata备份位于任务backup目录。
