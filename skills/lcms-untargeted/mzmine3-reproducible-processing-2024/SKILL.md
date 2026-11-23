---
name: mzmine3-reproducible-processing-2024
description: >
  MZmine2024完整协议与官方SI参数证据；先区分protocol_start、literature_example与本地默认，核单位/采集/算法映射。
metadata:
  source_type: method_general
  method_relation: component_method
  source_check: source_checked_fulltext_LC_protocol_SI_scope
  contract_check: static_partial_MCP_mapping_checked
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41596-024-00996-y"
---

# MZmine2024：LC方法选择与适配流程

来源：用户提供完整PDF `/data3/luxiang/Documents/Papers/MZmine 3.pdf`；题名 *Reproducible mass spectrometry data processing and compound annotation in MZmine 3*，DOI `10.1038/s41596-024-00996-y`、PMID38769143，PDF SHA256 `39d43d76f601cb8f5c777cf1e28bca979bf0d9b4022e3ccb3cee1e3ea9f6d8d9`。定位用**PDF实际页**与Procedure/Step；正文pp1–45（期刊2597–2641）、Extended Data pp46–49、Reporting Summary pp50–55，后者无文字层并非缺失的6页协议正文。p50视觉核MZmine3.5.0。正确全文已实质审核，旧“正文不可达”不再是当前状态。

对应官方Supplementary Data1 ZIP SHA256 `94b37acf8b03a03f8b9006cf7c79274b24412422ffc7a6eccbb8f515d465d4ae`；procedure1 XML SHA256 `b8aaecefa3d646cc4e78c4d5bcc9e4ccb2a58c0f058a3706bea6ca5fe903e201`。5batch根属性3.5.0与全文Table2/p42相符；不读取作者output_files、不执行batch。全文与SI逐参数审核表/出处在 `temporary_script/paper_method_knowledge/round2/mzmine2024_fulltext_review.json`。

## 决策步骤与退出条件（PDF pp5–8/P1Steps1–25）

1. **先确认输入/目标**。本协议核心为DDA CID/HCD的非靶向LC-(IMS-)MS。profile和centroid均能导入，推荐centroid主要为内存，不是profile不允许；Step2按输入选Centroid或高分辨profile Exact mass。其他vendor需先合法转openformat，实际vendor支持是本地运行事实。metadata/样本名/极性/扫描层/软件build需明确；原文示例positive不是所有新任务必须positive。
2. **排除能力不匹配**。p8说明写作时DIA未优化，建议另选MS-DIAL/Skyline；不能把DIA教程套成已实现P1。GC–EI–MS需P2专属谱解卷积；imaging需P3与空间/IMS契约，普通LCMCP不具备。没有MS2时可做MS1检测/量化，不能承诺MS2库匹配/FBMN。本地没有完整IMS/image/CCS链时，只采用可映射LC组件并列gap，不能以名称宣布完整论文方法执行。
3. **选择并诊断最小流程**。MassDetection分别MS1/MS2（IMS还分frames/scans）→ADAP MS1 EIC→只有jagged时平滑→RT localminimum解析；非IMS跳P1Steps7–10，IMS才扩展/解析/CCS。Box3/4要求根据真实噪声、峰宽、扫描数观察代表性好/坏EIC；先在代表性QC/样本优化，不按作者featurecount调阈值。当前MCP必须显式workflow=official才能选ADAP/LocalMinimum子路线；legacy GridMass/RANSAC不是本文P1。
4. **检查对应与缺测**。同位素filter与patternfinder不同（前者删、后者标）；Join sample-to-sample窗与scan/intrasample窗分开。inspect额外候选/Δ/weightedscore，不因score高宣称真实matching。gapfill可选，是对原始信号重新积分；不得当zero检测/插补保证。misalignment可造duplicate，去重应更严而非随机合并。论文没展示blank subtraction（p8），不能将它的数值从此协议填补；当前QC/blank合同独立。
5. **按目标分支**。metaCorrelate/IIN、谱库/CSV/lipid均可选，首先检查输入证据/库/极性/算法。weightedcosine或IMS要求不能由localmodifiedcosine同名字段替代。公开库候选谨慎解释；不自动升级标准品确证。
6. **输出两种视图**。完整aligned MS1量化表支持统计/metadata，FBMN/SIRIUS导出MS2子集保留ID链接；MS2only/IIN filter不能移除统计全视图无MS2feature。导出CSV/MGF不是外部软件执行。原文p42/43明确不同数据集batch需要adaptation；无固定群组/趋势/数量目标。
7. **记录参数依据**。下表原文protocol_start仅作有条件起点；SI案例/原文platformdefault/当前localdefault分别保留。单位换算只在已明确维度做（seconds/60→RTminutes，percent/100→fraction），不跨算法偷换FWHM/peakduration/XCMSpeakwidth。所有未报道仍未知。对当前工具不暴露的field记录gap，不插入unsupported key。

必要输入缺scanmode/实际版本、MS2身份与featurelink不明、请求IMS/image但能力缺失时停止该分支，并继续可成立的LC知识组件；不补造数值或索取原始数据来完成此阶段。

## 正文参数起点：已恢复真实来源，保留适用条件

以下`protocol_start`可用于A选择起点，并非自动参数配方；`tool_default`指原文报告的MZmine平台默认，**不等于当前MOA默认**。必须结合当前信号/采集/算法版本判断。各行p号为PDF页。

| 决定 | 原文值或规则、单位 | 来源与适用限制 | MCP映射/差异 |
|---|---|---|---|
| 质量检测 | centroid用Centroid；高分辨profile用Exact mass；noise绝对数未知(not_reported) | p13 P1Step2；p7Box3根据grass观察，MS1/MS2及IMSframe分别设置 | mass_detector/ms1_noise_level/ms2_noise_level；工具自动选择需核实际输入 |
| ADAP扫描数 | 通常不少于3–5扫描(protocol_start)，不是上限5 | p14Step4，依采集速率/峰宽 | min_consecutive_scans；不能为稀疏峰凭空补扫描 |
| consecutive intensity | 1–3×MS1 noise；IMS用frame noise | p14Step4，intensity单位依采集 | min_intensity_consecutive；不是noise本身 |
| ADAP绝对峰高 | 3–10×MS1/frame noise | p14Step4 | min_absolute_height；不等于resolver或MS2配对高度 |
| scan质量窗 | Orbitrap .003Da/5ppm；TOF .005Da/15ppm | p14Step4；instrument-conditioned start，absolute/ppm同时给，取max | mz_tolerance_scan_to_scan/_ppm，不能只替换一个单位 |
| 可选平滑 | jagged EIC才用SG，约半个峰的数据点数 | pp14–15Step5，过平滑失真；优化保留中间列表 | smoothing_time为GridMass分钟字段，**不能**表示SG点窗口 |
| RT resolver阈值 | 50–90%=fraction .5–.9 | p16Step6，去整段EIC低强度点，不是noise阈值 | chromatographic_threshold |
| RT最小搜索窗 | 典型峰FWHM，**分钟** | pp16–17Step6/Box4，过窄截断、过宽漏分相邻峰 | min_search_range_rt；实测秒/60，非peak_duration或centWave秒宽 |
| resolver高度/形状 | relative0禁用；absolute同ADAP；top/edge2；scans同ADAP；duration min0/max宽松、无固定值 | p17Step6，tailing峰不要过严 | min_relative_height/min_feature_height/min_ratio_peak_top_edge/min_scans_per_peak/peak_duration_*；工具max10不是论文值 |
| RT MS2配对 | DDA；前体窗可沿ADAP；Use feature edges；可选relative25%(paper tool_default) | p15Step6；25%作用于同MS2多个候选feature，不是resolverrelativeheight | ms2_pairing_mz_tol/_ppm、rt_filter_mode；缺relativeheightAPI；edge模式非固定.2min |
| IMS部分 | frame/scan分层；TOF expander.005Da/15ppm；mobility阈值35–70%；search TIMS.005Vs/cm²、TWIMS.5ms、DTIMS1ms | pp13/17–19Steps3/7–10；IMS采集/单位依平台 | fullLCMCP无完整IMS/CCS能力；不可注入RT参数 |
| 同位素 | 严格仪器窗；小分子charge1或2/monotonic；mostintense；MS2保留；finder不删只标 | pp19–20Steps11–12；无通用m/z/RT数值 | isotope_*部分映射；完整MS2 guard/patternfinder控制缺口 |
| Join | sample窗.005Da/15ppm起点；RT依重复性无固定数；权重等值如1 | p20Step13；Box5p21要看extra候选/Δ/score，非真值确证 | group_mz_tol/_ppm/group_rt_tol/weight_mz/weight_rt；无mobility完整接口 |
| gapfill可选 | intensity20%=.2起点；质量/RT同Join范围、scans同ADAP建议 | pp20–22Step14；重新积分真实原始信号，misalignment可造duplicate | MCP只暴露gap_filling开关，未暴露全部tolerance/minscans；不是统计插补 |
| duplicate可选 | NEW AVERAGE；比alignment严格；sameID关闭 | p22Step15；防假duplicate，数值未统一报告 | 去重模式/IMS局部gap，不能称完整协议 |
| metaCorrelate可选 | RT无shape约FWHM/3，有shape约2×FWHM；height/corr阈值0可忽略；overlap60%、5points/2edge/Pearson85%为原文platformdefaults | pp22–24Step16；至少5点2边；平滑时建议排gapfilled | 与本地跨样本丰度相关不是同一relation；无完整modulemapping |
| IIN可选 | 正确polarity/adduct；小分子maxcharge/cluster2起点 | p25Step17 | IIN边≠spectralsimilarity边；localFBMN不能代替 |
| 谱库匹配 | precursor.01Da/20ppm；fragment.01Da/25ppm；remove precursor±4Da；smallmolecule匹配4起点（6更严）；MS2 weightedcosine、cosine.7起点、KEEPALL/MATCHZERO | pp26–27Step19，公共库异质性；阈值依unmatchedpolicy/碎裂丰富度 | 当前ordinary/modifiedcosine为alternative_method；**不能**自动注入.7，localFBMN±17窗非同参数 |
| CSV/脂质可选 | precursor或neutralmass/formula/SMILES；RT/mobility/CCS约束需有对应值；lipidclass/carbon/DBE/rules按目标，不设案例范围为默认 | pp27–30Steps20–21 | 本地替代不能假称原module/rules已实现；候选不是标准品确证 |
| detection过滤可选 | min aligned samples按设计；网络MS2保护仅特定视图 | p30Step22 | 不强迫生物分组改变或滤掉无MS2统计feature |
| export | FBMN CSV+MGF（MS2only或IIN视图）、Area/Height、SIMPLE、merge/submitfalse；SIRIUS MGF；统计全aligned CSV+样本metadata | pp31–33Steps23–25 | exporting≠runningGNPS/SIRIUS/MetaboAnalyst；fullMS1与MS2子集分开 |

## SI procedure-1案例（literature_example，与正文protocol_start分开）

定位统一为 `batch_procedure-1.xml` 的模块与parameter名称；关闭的module/selected=false值不是生效参数。

| 决定/模块 | 已选值、单位 | 本地映射或缺口 |
|---|---|---|
| MassDetection/MS1或MS2 mobility scans | Centroid noise30（强度）；MS1 frames noise200 | 当前ms1/ms2标量不能表达三次分层检测，不能合并成noise30 |
| ADAP | consecutive scans5；intensity300；absolute height1000；m/z0.005与15ppm | min_consecutive_scans/min_intensity_consecutive/min_absolute_height、两种scan容差；先核对取max的算法 |
| RT Smoothing | Savitzky Golay窗口5点 | 不是GridMass smoothing_time分钟；MCP没有这个逐模块SG窗口声明 |
| RT resolver | threshold0.85；search range0.05min；relative height0；absolute1000；top/edge2；duration0–3min；scans5 | 对应official的chromatographic_threshold/min_search_range_rt/min_relative_height/min_feature_height/min_ratio_peak_top_edge/peak_duration_min/max/min_scans_per_peak；百分比显示85%与XML0.85要区分 |
| RT MS2 pairing | selected=true；precursor0.005与15ppm；Use feature edges；minimum relative feature height0.25 | 25%是配对筛选，**不是**resolver min_relative_height=0；feature edges模式中序列化0.2min不自动等于有效固定窗口 |
| Mobility resolver | threshold0.7；search0.01；absolute300；top/edge1.7；Limit by mobility edges与TIMS merge=true | 与RT解析不同维度；MCP不能把它们覆盖到RT参数 |
| Gap finder | intensity tolerance0.5；m/z0.005与15ppm；RT0.1min；scans5 | 只能记录来源，本地暴露字段需逐项检查，不能认为gap_filling=true已实现全部值 |
| Duplicate filter | mode NEW AVERAGE；m/z0.002与2ppm；RT0.03min；mobility0.005 | 本地去重模式/淌度缺口，不能声称完整协议已复现 |
| SpectralLibrarySearch | selected Weighted cosine/MassBank mz²·I^0.5；cosine0.6；matched4；precursor0.01+20ppm；fragment0.01+25ppm；remove precursor=true | 非普通/modified cosine；0.6不得注入普通cosine算法；未选Composite cosine0.7不生效 |
| GNPS export | intensity Area、CSV SIMPLE、filter MS2 OR ION IDENTITY；Submit to GNPS=false；Merge MS/MS=false | 输出feature定量/MGF；false节点下存储的presets/容差不是GNPS作业实测配置 |


## 事实、能力与验证边界

原文p9明确从3.4.0在batch记录MZmine版本/步骤parameter_version；p42Table2明确本协议用3.5.0，新版结果不一致可能由版本变更造成。恢复这一史实不证明当前本地3/4族等价。当前owner签名/生成XML静态核对见审核JSON及owner hash；没有运行XML或科学工具。实际注册MCP参数名以`src/mcp_server/server.py:data_preprocessing_mzmine_tool`为准，implementation内部`gapfill_*`字段并不都能由MCP设置，不能把Python签名能力冒充公开合同。

全文P1与SI差异必须并存：**主文gapfill.2起点、SIprocedure1.5案例；主文weightedcosine.7起点、SI有效.6案例（主文建议MS2 ≥ merged，SI保存MS2 allscans）**。它们不是错误，也不能择优混配。未选Composite.7、selected=false GNPS设置都不成为有效案例。mass_detectorauto、ms1noise1000/ms2noise100、mzscan.002/10、ratio1.7、minscans3、durationmax10、weights5:1等为当前local tool_default，不冒充上述论文。

A在当前数据条件下选择现有MCP支持的组件，写`steps.tool_parameters`，每值连接`method_requirements`/`parameter_evidence`的source_id、PDFpage/Step或XMLsymbol、正文hash、unit、evidence_kind与rationale。`not_reported`没有可注入value；related/alternative_method参数只能提供比较，不配置不同算法。B保留真实launcher版本/生成XML/effective记录；C区分作者事实、本次观察和派生解释。没有通过来源审核的generic入库批准；专家包须显式启用，benchmark_blind禁读，注册不会自动启用。

知识核查已完成本文**LC/LC-IMS步骤/参数决定+SIprocedure1已保留表**范围。GC–EI–MS/imaging只核流程身份和排除边界；未对全部脂质自定义规则/其他batch全部数字或1531条机械提取XML逐科学字段批准。完整IMS/image/CCS/IIN/weightedcosine与局部API缺口明确保留。`reference_execution`与`transfer_evaluation`均unverified；不运行main.py/LC-MS/参考或迁移实验，不以作者样本/feature数量、趋势或速度作为新任务目标。
