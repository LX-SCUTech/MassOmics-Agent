---
name: oolong-mulberry-lcms-2026
description: 乌龙茶–白桑叶体外消化方法边界；正确官方SI局部方法/表格已核，完整主文Methods仍缺。仅明确专家参考，不自动注入作者参数。
metadata:
  source_type: application_paper
  method_relation: related_method
  source_check: partial_si_checked_methods_pending
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: 10.1016/j.foodchem.2026.149427
  review_scope: 正确论文身份、官方PII附件局部逐内容核查；mmc1.docx TablesS1–S8; mmc2.docx FigS1–S2；主文Methods/缺失设置仍待核
  source_locator: mmc1.docx TablesS1–S8; mmc2.docx FigS1–S2
  aliases:
  - oolong-mulberry-lcms-targeted-2026
---




# 乌龙茶–白桑叶体外消化方法边界

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前完整 MZmine 流程入口为 `ms_preprocessing_mzmine`：顶层 input_dir/output_dir，workflow/export_ms2/gap_filling 等生产者设置放在 parameters；部分算法与版本兼容能力仍须按真实生产者核查。
- 当前同类完整 XCMS 流程入口为 `ms_preprocessing_xcms`：顶层 input_dir/output_dir，检测与分组设置放在 parameters；AutoTuner、Credentialing 与独立 Obiwarp 参数不因此获得支持。
- 当前同一局部 FBMN 生产者通过 `identification_gnps` 的 operation=fbmn 调用；顶层 input_mgf/input_feature_table/output_dir，构网阈值放在 parameters。需要 CSV 与 MGF 的 feature ID 对应；这是本地 GNPS-derived 方法，无远程提交声明。
- 旧 SIMCA 包装器保留为未注册 Python 备份，不能机械改为当前 PLS-DA/OPLS-DA。当前 03 方法需另行选择与验证 view、metadata、样本/特征身份及后端；开源算法不证明商业 SIMCA 项目复现。

## 当前来源覆盖

官方SI已取得，核查定位：mmc1.docx TablesS1–S8; mmc2.docx FigS1–S2。身份核对：官方PII S0308814626015852的有效附件，S1–S8内容明确OWM与O体外模拟消化；mmc2图注明确CGA/NCGA/CCGA与酶对接，主题与正确摘要一致。没有完整题名页，身份仅限正确PII及内容交叉一致，不声称主文已读。 仍缺：完整消化协议、MRM离子对/采集、BI定义、对接软件/设置未在所得SI报告；S6化合物身份冲突待原文/作者修订解释。本卡source_check限定上述局部范围，不代表全文方法已核。


## 适用与准入

仅供明确启用的expert任务参考；不进入generic_only，benchmark_blind不得读取。当前已完成身份/摘要与下列官方SI范围的实质核查，完整主文Methods仍缺；**没有完成全部论文方法学习**。外部摘要不能支持完整方法或数值配置；第二轮取得的SI可支持下方明确范围，不能外推为全流程完成。

- 前置输入：靶向定量表、各消化阶段metadata、标准曲线和功能测定表须分别提供；本卡不从原始MRM数据声称自动完成定量。
- 排除条件：数据模态/极性/实验设计不匹配、无可追溯注释或需要本地未实现湿实验/商业软件时，先报告能力缺口。论文结果数量与趋势不定义新任务成功。

## 已核作者事实及定位

摘要仅证实组合OWM 1:1 v/v、体外模拟消化、targeted metabolomics与molecular docking的研究设计。BI是bioaccessibility（生物可及性），不能改称人体生物利用度；摘要41.69%/18.83%为作者观察，非新任务目标。

来源：DOI `10.1016/j.foodchem.2026.149427`；Crossref题名/DOI、Europe PMC core摘要及正确官方PII附件；SI定位：mmc1.docx TablesS1–S8; mmc2.docx FigS1–S2。第一轮正文/SI未取得；第二轮已取得局部SI，下方新增审核范围给出实际支持，正文Methods仍缺。具体URL、HTTP状态、hash、定位及历史卡快照见 `temporary_script/paper_method_knowledge/continuation/application_review.json`；旧卡快照只留作审计，不能消费为方法证据。

## 决策步骤与解释边界

1. 核对当前输入阶段、样本角色、重复/批次、单位、采集模式与研究问题；不按作者结果预分组。
2. 已核SI范围：S6表有75行化合物校准方程/R²；S7给O/OWM在I/SO/SG/SI阶段的含量（ng/mL）；S8表为阶段RI/BI(%)。当前任务必须先获得自己的标曲/单位、稀释及回收依据，不能用作者标准曲线作为本次校准。S6首行(-)-Catechin却列MW442.376/C22H18O10/CAS130405-40-2与该名称不相符，身份冲突原样记录，不能据表建标准清单。S7末行BI18.83%/41.69%属于作者结果，不是本次目标；BI计算的完整定义及体积修正仍需Methods。

   仍缺：完整消化协议、MRM离子对/采集、BI定义、对接软件/设置未在所得SI报告；S6化合物身份冲突待原文/作者修订解释。
3. 按当前MCP实际合同选择可执行子步骤，在`method_requirements`保留来源、算法/单位映射与未报告项；不由相似工具名推定等价。选择替代时记录`alternative_method`及本地后端，不覆盖用户已选参数。
4. 未知参数以`not_reported`或`pending_source`保留，不用工具默认冒充作者值。工具默认属于`tool_default`，A依据本任务诊断提出值属于`inferred`，两者需独立写入`parameter_evidence`及实际tool_parameters。
5. 分别输出当前观察、作者文献事实和派生解释，记录不适用/替代/缺口；不要以更像论文的分组、显著数或趋势择优。

## 本地工具能力（软件事实）

现有入口与后端以`src/mcp_server/server.py`对应签名为准，不能承诺原论文软件全链已实现。LC-MS可评估 `ms_preprocessing_mzmine` / `ms_preprocessing_xcms` 的适用完整流程（生产者参数置于 parameters）与 `identification_gnps` 的 operation=fbmn（顶层 input_mgf/input_feature_table/output_dir，网络参数置于 parameters）；旧 SIMCA 组合入口仅作未注册 Python 备份，当前统计方法必须另行选择并核对科学输入与后端。FBMN需可对应的feature ID与MGF；不能从只有靶向浓度表生成不存在的MS2网络。靶向MRM积分、标准曲线/LOD/LOQ、测序、湿实验、对接及私有库能力未由这些入口证明。

## 参数证据与尚缺资料

本卡不含可自动注入的数值块。上述未核参数均为未知，SI已核范围可逐字段整理，其余待正确正文/缺失附件后再整理为`literature_example`或`protocol_start`；仅概念参考为`related_method`，本地替代为`alternative_method`，不会自动注入当前工具。官方SI已取得并按本卡限定范围审核，不能将已取得的附件写成缺失。其余原文Methods/软件版本/代码及表单位缺口见本卡；仅有实质审核的片段可另注册hash绑定方法包，默认不启用。

`source_check=partial_si_checked_methods_pending`；`contract_check`、`reference_execution`、`transfer_evaluation`均为`unverified`。本阶段不运行真实LC-MS、论文复现或迁移。


## 第二轮：已取得SI的实际证据范围

2026-10-14合法取得正确PII下官方CDN附件并校验为有效DOCX/XLSX；来源字节hash和定位见 `temporary_script/paper_method_knowledge/round2/application_review.json`。

身份：官方PII S0308814626015852的有效附件，S1–S8内容明确OWM与O体外模拟消化；mmc2图注明确CGA/NCGA/CCGA与酶对接，主题与正确摘要一致。没有完整题名页，身份仅限正确PII及内容交叉一致，不声称主文已读。

已核正文片段：S6表有75行化合物校准方程/R²；S7给O/OWM在I/SO/SG/SI阶段的含量（ng/mL）；S8表为阶段RI/BI(%)。当前任务必须先获得自己的标曲/单位、稀释及回收依据，不能用作者标准曲线作为本次校准。S6首行(-)-Catechin却列MW442.376/C22H18O10/CAS130405-40-2与该名称不相符，身份冲突原样记录，不能据表建标准清单。S7末行BI18.83%/41.69%属于作者结果，不是本次目标；BI计算的完整定义及体积修正仍需Methods。

仍缺：完整消化协议、MRM离子对/采集、BI定义、对接软件/设置未在所得SI报告；S6化合物身份冲突待原文/作者修订解释。以上为来源局部核查；参数不自动注入，author result不作为新任务目标。完整主文仍未读；SI已核内容与尚缺Methods明确分开，不批准完整论文方法。
