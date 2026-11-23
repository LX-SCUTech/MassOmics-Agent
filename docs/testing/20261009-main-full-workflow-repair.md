# main.py 全流程修复与验收（2026-10-09）

## 验收口径

使用 MOA_test 与用户指定五行输入，真实 RAW→规划→执行→生图→报告至少成功两次。固定命令 `/home/luxiang/anaconda/bin/conda run --no-capture-output -n MOA_test python -u main.py`，cwd `/data3/luxiang/MOA_complete`。generic_only，参考资料为空。退出0之外，独立核查全部阶段无失败/跳过、C ok、图件完整、报告与图册非空。失败产物移入 trash，日志保留；未修改 .env、密钥、CI，未 commit/push。

## 实际修复文件与作用

| 文件 | 作用 |
|---|---|
| config.py、agent_a.py、data/knowledge_config.json、runtime/README.md | 显式加载核验索引/manifest；运行副本避免污染发布索引；保留 legacy |
| plan/type_repair.py | 唯一别名大小写解析、注册数值类型归一；条件产物不能偷偷切换科学 workflow |
| plan/tool_decisions.py | 真实 A 审阅后才恢复 stale；身份/参数/理由仍严格校验 |
| plan/planner.py | 去隐含软件路线；窄范围合同修订、逐工具决策审阅、重规划角色字段与 MZmine MS2 合同提示 |
| plan/validate_tools.py | 编译绑定等价变换审计；比较选定输出合同；真实 metadata 角色值校验 |
| src/tool_catalog.json、src/tools/MZmine.py | MGF 只在显式 official+export_ms2 下可用；legacy 不再虚报 MS2 能力，入口明确拒绝 |
| act_agent.py | preflight 参数变换保留前版本并交 A 审阅；manifest证明物理/逻辑路径等价才刷新指纹 |
| src/quality_engine.py | kNN 产物有限性检查针对样本强度矩阵；诊断元数据 unavailable 保留，强度 NaN/inf 仍失败 |
| src/tools/ropls_plsda.py | Python/R监督变量筛选与实际 ropls double.eps 近零方差规则一致，修复 R2X 维度失败 |
| agent_c/quality_gates/collision_detection.py | 保守空间索引减少大热图全扫描；精确碰撞条件保留，结果与全扫描等价 |
| tests/test_autonomous_tool_decisions.py、tests/test_rag_resource_config.py、tests/test_scientific_staged_execution.py、tests/test_mzmine.py、tests/test_tool_catalog.py、tests/test_quality_engine.py、tests/test_ropls_plsda.py、tests/test_quality_gates.py | 上述各失败边界回归 |
| temporary_script/autonomous_selection_20261009/verify_ropls_real_input.py、README.md | 实际失败矩阵的真实 R 工程复现验证；零置换不计全流程/科学验收 |
| docs/testing/20261009-full-workflow-repair-runs.json、本报告 | 精确命令/退出码/日志/产物验收证据 |

## 根因与先前改动关系

- 新的一致性检查暴露了旧编译/preflight/path恢复流程的衔接缺陷：托管路径转换、blank_pattern 注入和等价别名恢复后决策未刷新。与本轮增强直接相关，已修复，不关闭严格校验。
- MZmine legacy MS2 声明与真实实现不符、kNN 全表空值 QC、ropls 近零方差维度和 C 全扫描耗时是被真实全流程暴露的执行能力/基础实现问题。仅修复阻碍当前目标的边界。
- 模型仍可能输出不合法合同；程序应拒绝并给 A 定向反馈，而不是生成默认软件路线。

## 测试证据

精确 argv、解释器、退出码、时间、stdout/stderr 路径见 `20261009-full-workflow-repair-runs.json`，Python统一 MOA_test 的 python3.10。

定向回归已通过：130项 MZmine/目录/决策/编译合同；39项角色/adapter；32项 staged/决策；114项质量/staged；10项碰撞等价；28项ropls（2 integration未选）。计数有交叠，不相加。新增fixture首次缺description、preflight原地变换、inf异常未转QC失败均保留失败日志后修复，未降低约束。

实际第16次失败矩阵经修复后在 R/ropls 1.38.0 上成功，退出0，R2X/R2Y/Q2及统计表实际生成。该工程测试零置换，不计全流程。

## 当前完整运行

第17次：`20261009_170403_844899`，full receipt completed/exit0；三个phase均completed/exit0；阶段成功2+3+1，失败0跳过0；C ok，5图，未完成0，无缺格式；MD/PDF/科研图册/zip非空。PCA图有1项标签与线碰撞QA提示，不能声明图形QA全部通过。此项是当前C记录的图形质量提示，不是执行报错。

第18次：`20261009_171844_746756`，full receipt completed/exit0；三个phase均completed/exit0；阶段成功2+3+1，失败0跳过0；C ok，5图、未完成0、无缺格式；MD/PDF/图册/zip非空。PLS-DA图有1项碰撞QA提示。最终完整运行验收2/2，两个独立RAW输入运行目录，无应用错误或Python traceback。图形QA并非全部通过；图像模型还提示第18次PLS-DA轴标题重复，未作为科学证据接受。

第14次：B全部成功，旧版C大热图质检达到固定2小时预算自动超时，SIGTERM/exitnull，不计成功；产物移入 `/data3/luxiang/trash/20261009_174227_187768/20261009_154916_529265`。其余失败历史证据见JSON，失败产物均已按当时适用规则隔离。

不声称论文复现成功、关键化合物标准品确证或科学结论充分。运行后论文查验未执行。原自主选择计划P1–P5核心代码及定向验收状态沿用已确认收尾报告；本文件补充真实执行发现的必要修复，不重新定义科学验收。

## 最终边界

两次main业务运行已完成，未再扩展代码范围。仍未完成：所有图形QA问题的修订、报告科学陈述/视觉模型输出逐项审校、标准品确证与论文运行后查验。这些不能以exit0替代。未声称完整论文复现成功。
