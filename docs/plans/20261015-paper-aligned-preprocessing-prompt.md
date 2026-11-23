# 其他窗口执行Prompt：首轮第0–2阶段

复制以下内容到新窗口。它请求实施首轮，后续第3–4阶段暂不自动展开。

```text
请实施MOA论文方法对齐修复的第0–2阶段，不要只重复方案。本条请求授权该范围内的代码、文档修改和必要测试；按当前AGENTS执行，常规可逆选择无需逐项确认。

项目：/data3/luxiang/MOA_complete
先读：
1. 当前工作区/项目AGENTS.md。
2. docs/adr/ADR-0007-explicit-matrix-preprocessing.md
3. docs/design/20261015-paper-aligned-preprocessing-design.md
4. docs/plans/20261015-fix-paper-aligned-preprocessing.md
5. /data3/luxiang/Documents/MOA_Analysis/20261015_ovarian_stage1_preprocessing_audit.md
仅沿这些文件指向的必要证据继续核查，不遍历无关历史日志。

目标：A能把有证据的方法步骤明确编成计划；B新增显式选择的矩阵预处理能力，支持正确的检出比例语义、最小正值比例填补和总峰面积归一化，实际产物能进入后续统计。按设计实施preprocess_feature_matrix，复用现有数据/测量状态/manifest合同。保持原KNN、内标、统计默认和普通分析任务行为，论文参数不能改成全局默认；论文身份、1542/298目标数及特定样本名不进入通用生产判断。

已经核实：第一篇原运行20261015_081206_216545只调用统计工具，没有真正执行论文80%过滤/1/5最小值填补/TIC；PCA原值log2p1，3167源记录去129全零为3038；OPLS去150生物样本全零为3017。默认finite存在率把0算存在；KNN不等于最小值比例填补。保存结果取消额外effect门槛仍为726，不能把该门槛当数量差的直接原因。

未知项：原MAF的0值含义、独立峰身份/同坐标异丰度、最小值参考样本和TIC分母、作者人工去重记录。2024配套协议不是2023原文的所有实际参数；人工鉴定审核不等于人工去重。先形成SOURCE_DECISIONS，记录证据或明确假设。未知项限制相关真实复现，不妨碍通用实现和合成数据验证；禁止虚构确认或调整阈值追逐论文数量。

按计划顺序完成第0–2阶段。新工具的注册schema、能力、类型图、参数值域、A校验、B预检/装配、artifact bridge和实际回读共同贯通，不接受只有工具函数、提示词或mock的完成声明。每步记录特征ID/数量、排除原因、插补事件、TIC分母、source hash、实际参数；观测状态不能因填补被改成detected。log10/Pareto只在统计端应用一次。

测试按当前AGENTS优先委派DeepSeek固定testProfile；先读external-agents orchestrate技能，核实cwd/解释器/依赖/输出和超时。缺profile先登记；后端真实不可用才记录原因回退。测试失败不等于Agent失败。主Agent核查实际产物与日志，不能把skip或mock当真实R验证。首轮不自动跑完整main或三个模式全部模型，不实施第3–4阶段。

项目当前存在大量未跟踪文件，保留所有无关内容；不要把未跟踪当作本轮可清理文件。不得修改.env/密钥/CI，不删除、不git commit/push。正式业务运行按src.run_directories分配新时间戳目录，不覆盖原运行；临时资料放计划规定temporary_script目录并说明用途。失败脚本产物按AGENTS在定位原因后移入trash，保留证据。

工作完成后更新PROGRESS/ACCEPTANCE，逐条报告AC01–AC08及证据、真实运行与测试的区别、兼容性、未解决的输入科学问题。先交付可验证的第0–2阶段结果；后续模型与C比较列出下一步，不因缺“批准”字段重新要求我确认已授权范围，也不要宣称论文复现已经通过。
```
