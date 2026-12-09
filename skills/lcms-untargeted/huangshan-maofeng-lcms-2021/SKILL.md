---
name: huangshan-maofeng-lcms-2021
description: 黄山毛峰：非靶向发现与靶向半定量边界；用户提供正确主文与已得SI已实质核查，保留未报告/冲突参数，仅显式专家使用。
metadata:
  source_type: application_paper
  method_relation: related_method
  source_check: source_checked
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: 10.1016/j.foodchem.2021.131796
  review_scope: 用户正确全文Methods与已取得SI逐项对照，限本卡声明；未报告/冲突保留
  source_locator: 主文Methods2.1–2.11/PDF2–3及SI FigS1–S2
  aliases:
  - huangshan-maofeng-lcms-untargeted-2021
---

# 黄山毛峰：非靶向发现与靶向半定量边界

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 旧 SIMCA 包装器保留为未注册 Python 备份，不能机械改为当前 PLS-DA/OPLS-DA。当前 03 方法需另行选择与验证 view、metadata、样本/特征身份及后端；开源算法不证明商业 SIMCA 项目复现。


## 当前来源与准入

正确DOI `10.1016/j.foodchem.2021.131796`。用户主文 `/data3/luxiang/Documents/Papers/Huangshan Maofeng green tea.pdf`，SHA256 `e3b2703218df62dac6f852d75fa88dd1bfe02ae7c6d48edb1bffba2e91a976d6`；题名、作者、卷期与正确DOI一致。沿用已核官方PII SI，详见 `temporary_script/paper_method_knowledge/round3/application_review.json`。仅明确expert参考；不进入generic_only，benchmark_blind排除。

前置：当前feature/注释表与各独立模态原始记录、metadata及QC/blank/重复角色；不索取或使用原始LC-MS数据完成本阶段整理。

## 方法与决策

1. 先保留六等级T1/T2/T3/1/2/3与真实重复/批次；原文2.1为2018春茶各3重复，2.8写每样分析6次并设QC，不能把6次进样当6生物重复（PDF2）。原文两簇T1/T2 vs其余是PCA/HCA观察结果，不能预设为新任务标签。
2. 输入分支分开：LC-QTOF原始谱/feature发现；独立MRM半定量；HPLC/DAD茶多酚及茶氨酸；感官排名。仅有feature矩阵不伪造MRM、感官或含量。2.3提取0.1g+3mL甲醇、室温超声10min两次、4293×g10min、合并定容10mL/0.22μm为literature_example湿实验，不是本地工具参数。2.4为9人对六等级盲法随机排名1–6，不是连续浓度、也不是本任务固定评分。
3. 非靶向采集2.8/PDF2：Agilent1290+TOF、ShieldRP18 50×2.1mm1.7μm、0.3mL/min30°C、进样2μL；A0.1%甲酸水/B乙腈；m/z100–2000、1spectrum/s。柱温/流速等仅文献示例，不把采集时间35min当峰宽或对齐窗口。HPLC2.6检测278nm不是旧卡280nm；与2.7茶氨酸210nm单列。
4. 2.9/PDF3明示MassHunterB.07.00→MS-DIAL2.90→文中拼写SMICA-P14.1（Umetrics）；PCA/HCA探索和95%CI异常判断，等级为Y作PLS-DA/OPLS-DA，再综合VIP/loading/S-plot。论文未报告MS-DIAL峰提取容差、噪声/峰宽、缩放、CV/置换、数值VIP cutoff；保持not_reported，不声称软件默认即作者值。CI外点不能自动删除真实生物差异，当前排除需metadata/QC理由。
5. 2.10/PDF3明确MRM离子对577→407、593→407、729→407、755→285、771→301（m/z，无单位质量浓度）；分别用procyanidinB2、rutin、glucogallin标准曲线估算三类物。异结构共用标准得到半定量，不能声称每个代谢物有独立绝对校准；完整色谱/质谱条件引用Guo2018，当前未读该引用，不补碰撞能/标曲斜率/LOD。SI FigS2只补四单宁MS2图，不补软件设置。
6. 2.11/PDF3为mean±SD、n3 separate experiments、one-way ANOVA α=.05与Fisher protected LSD，SPSS24线性相关；不是Duncan/BH控制。等级有序编码与感官排名如何编码未完整说明，相关需披露，不把0.82–.95/.73–.83作者系数当新任务目标或因果。

## 本地能力与剩余缺口

MS-DIAL2.90/SIMCA商业项目不是现有MZmine/XCMS/ropls同名等价能力。可选择当前MCP的提峰、统计子步骤作为alternative_method并明确记录算法、单位与版本；Python 备份（未注册 MCP）：`statistical_analysis_simca`不是商业SIMCA。MRM标曲/仪器/感官不因有统计工具而自动完成。输入feature ID、m/z、RT单位、metadata与重复角色先核对；B记录本次有效值及产物，C区分原文事实/当前观察/解释。

原文及现有SI可达范围已实质审核。仍缺MS-DIAL处理参数、质谱极性完整声明、CV/置换/缩放、数值VIP阈值、Guo2018引用的完整MRM协议及每目标校准/验证；not_reported不补默认。没有自动注入机器参数块，相关/替代方法数值不注入。

## 验证边界

来源核查`source_checked`仅限本卡真实声明，不是完整论文复现能力批准。contract/reference_execution/transfer_evaluation均unverified。本轮未运行main.py、LC-MS、参考数值或独立迁移实验。待主Agent版本化、hash审核及显式启用才消费新方法包；旧包保持。
