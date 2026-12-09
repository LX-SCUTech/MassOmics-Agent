---
name: metaboanalyst5-protocol-2022
description: >
  MetaboAnalyst 5.0协议：已核2022全文及SI，按原始LC–HRMS、全峰功能分析、跨组学/跨研究整合、
  复杂metadata四条分支选择方法；明确OptiLCMS/平台算法与本地MCP能力缺口，不固定作者样例结果。
metadata:
  source_type: method_general
  method_relation: component_method
  source_check: source_checked
  review_scope: "2022协议全文pp1735–1761/Steps1–65、Boxes1–4、Tables1–3及正确SI FigS1–S2/TableS1；仅本卡声明，不证明执行或迁移"
  source_locator: "DOI10.1038/s41596-022-00710-w; 用户PDF第1–27页及SI第3–5页"
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41596-022-00710-w"
---

# MetaboAnalyst 5.0：四分支协议方法决策

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前公开方法名为 `pathway_enrichment_mummichog`，按其真实顶层 schema 和全量统计/质量信息合同另行选择；旧接口字段不能机械迁移。论文算法版本、物种库、单位与当前生产者差异仍须披露。


正确来源：Pang Z et al., *Using MetaboAnalyst 5.0 for LC–HRMS spectra processing, multi-omics integration and covariate adjustment of global metabolomics data*, Nature Protocols17(2022)1735–1761，DOI `10.1038/s41596-022-00710-w`。用户提供 `/data3/luxiang/Documents/Papers/MetaboAnalyst 5.0.pdf`，sha256 `a8fefb111153f1729f335770caff6eea4a6bafa9591690831a908e06a37b643f`。正确SI `41596_2022_710_MOESM1_ESM.pdf` sha256 `56ff8532b2f21a859bf6057f53539fc4e79e4eef73055bc4cfae04ce17d711c7`。逐声明/页码/参数分类与本地合同对照见 `temporary_script/paper_method_knowledge/round2/metaboanalyst5_fulltext_review.json`。2021平台论文不能替代本2022协议。

## 输入、适用与排除

- 原始谱分支只适用centroid LC–HRMS的mzXML/mzData/mzML/netCDF；先保留采集离子模式、样本/QC/blank与metadata对应。平台2022版不接vendor私有谱、GC-MS或MS/MS处理；可推荐MS2作后续注释证据不等于该平台处理MS2（正文PDF2/7）。
- 已有feature表可直接进入下游分支，不重做原始谱提峰。矩阵样本/feature ID唯一，metadata首列与矩阵一致、第二列主变量，其他列协变量；metadata缺失需明确解决，不能以数值填充伪造年龄/批次（PDF7）。
- 功能分析需全部检测特征作为置换背景，而非仅显著列表；m/z必需，mummichog2需RT，GSEA需t.score，混极性需mode。物种/库/检测覆盖必须匹配。低分辨率与环境/工业样本的推定路径覆盖受限（PDF2/5/7，Box2）。
- 跨研究feature的m/z–RT不能直接假定相同；pooling仅同一或非常相近仪器，典型同一LC–HRMS双极性；跨研究优先路径级整合。复杂metadata线性模型界面不支持复杂交互，原文假设主变量效应跨协变量值一致（PDF2/17）。
- 本卡是协议决策，不是全平台可执行配方；未独立进入generic_only准入。显式专家包需另审核正文hash并启用，盲测不读取该包。未知版本/参数保持未知。

## 分支1：原始LC–HRMS（Steps1–18；PDF8–11，Box1/PDF4）

确认centroid与文件/metadata → 选择峰算法/仪器 → 手工指定polarity/adduct → 判断是否需OptiLCMS优化 → 检查峰表、注释与谱图 → 导出参数记录及表。

- OptiLCMS先在优化过程排除跨越半段色谱的持续峰，**不删除raw数据**；ROI在m/z/RT滑窗选富集区域。KDE估计noise、两个prefilter量及ppm；central-composite DoE递归优化peak width、mzdiff、snthresh、bandwidth，三水平−1/0/1构44组合，按稳定/良好峰群评价至不再改善。不是所有算法通用优化，也不是以得到更多显著物为目标（Box1）。
- Step5自动优化只为XCMS centWave；低分辨可选MatchedFilter，低强度峰可考虑Massifquant（Table1/Step5）。LOESS与Obiwarp为不同对齐选择，后者原文推荐有高质量QC时考虑，不能二者默认必跑。
- Step7指出低于所有上传谱平均信号强度的5%的谱文件将被排除以避免对齐错误。此5%是**谱文件平均强度筛除规则**，不是污染峰占比、QC-CV或5%样本缺失率；Box1持续污染峰为另一判定。
- 输出包括`metaboanalyst_input.csv`峰强度表、`annotated_peaklist.csv`推定注释表、BPI/TIC/EIC及参数文本。Step13 CAMERA同位素/adduct、HMDB候选不是标准品确证；所提compound数不能当确证数量。

## 分支2：全峰功能解释（Steps19–31；PDF11–14，Box2/PDF12）

全feature表/峰列表 → 单位/极性与质量误差核对 → 数据完整性/变换 → 去QC并重做归一化 → 选mummichog/GSEA与物种库/背景 → 解释路径/候选而非确证compound。

- Step20 malaria示例positive、4.3ppm（由示例优化结果所得）、RT=seconds；不是所有Orbitrap或当前MCP默认。
- Step21全零或仅一个非零的feature被平台自动排除；Step22示例不再滤feature，Step23示例log transformation；Step24移除QC后重新归一化，不将QC作疾病对照。
- Step25平台默认mummichog2.0与top10% peaks；GSEA无显著性cutoff。top10%是按p值取前分位，不等于p<0.1或0.05，不自动写入本地`pvalue_cutoff`。路径小集合限制与物种选择要按本任务解释，论文未给统一最小大小数字。
- Box2解释置换背景必须是当前可检测全集，传统ORA用全库背景可能偏倚；mummichog/GSEA置换检验不是常规单变量BH。Step28两算法p值Fisher合并；这不证明本地两工具结果直接可合并，也不解决相关证据的独立性。

## 分支3：联合与跨研究整合（Steps32–45；PDF14–19，Box3/PDF15）

1. 同研究gene/protein+靶向compound：确认物种、ID映射及未匹配项，再选择combine queries或路径p值整合。查询拼接可能被更多gene主导；unweighted、overall、pathway-level权重各有定义，Box3路径级用weighted z-tests。Step36例选overall，非通用最佳。
2. gene+非靶向peak：需全峰/RT/统计量支持；Step41 Fisher或Stouffer，显著峰cutoff0.001为该例设置，不是统一默认。
3. 多个非靶向研究：每表分别可视化/归一化/统计，再路径级合并；feature pooling需相近仪器（Step43）。Step44图示p cutoff0.35仅探索可视化，不作为普遍显著阈值。输出联合路径表/拓扑与network，仅供探索，不独立证明机制。

## 分支4：复杂metadata（Steps46–65；PDF19–22，Box4/PDF21）

feature表+metadata → 查缺失/变量类型与类别顺序 → 当前数据归一化 → metadata关系/PCA → 指定主变量/协变量的线性模型 → 系数/显著性解释 → 分类另做独立验证。

- Step49 TCE例保留大量缺失feature并默认Replace by LoDs；这是例设计/平台选项，不据此把NA视为实测零。具体LoD数值未报告，不补工具默认。
- Steps50–54确认continuous/categorical和天然顺序，Step53例用median+log+autoscaling；不固定给所有任务或已处理矩阵再变换。
- Steps56–58主变量TCE concentration，排除由其派生category避免共线；例协变量Sex/Age/Batch，排除相关Alcohol/Smoking/BMI是该例选择，不能机械套用于新研究。原文n=30建议仅考虑Batch也是假设示例，不是阈值规则。
- Box4区分ComBat预先batch removal与limma模型内adjustment；推荐categorical协变量fixed effects，blocking factor为可选random effects。模型系数、参考组、设计秩/共线与未测混杂须说明，adjustment不证明因果。
- Step63将Moderate+High合为Exposed是例研究定义，不能按新模型表现改变标签。Step64明确RF图是训练结果，需额外数据验证；99%/88%不能当迁移验收。

## 逐参数证据分类与单位

|决定/值|证据类别|具体出处/映射边界|
|---|---|---|
|12个plasma+3QC|literature_example|Materials/PDF7，malaria_raw.zip设计，非3QC通用最低值|
|centroid/open formats、全峰背景|protocol_start|PDF2/7、Step4/20；不捏造当前数据格式|
|持续峰>半段色谱，仅优化排除|protocol_start|Box1/PDF4；不是删除raw|
|谱文件平均信号<总体平均5%|protocol_start|Step7/PDF9；文件筛除，非污染占比|
|44组合、四DoE参数|protocol_start|Box1；实现未由本地XCMS保证|
|ppm Orbitrap2–5/TOF15–30|protocol_start|SI TableS1/PDF5，依仪器而非固定值|
|Peak Width min/max|not_reported数值|SI S1单位秒；本例未在协议给优化宽度数值|
|snthresh10、noise1000|tool_default|SI S1当时平台默认，不是MOA默认（本地noise0）|
|prefilter两个量|not_reported数值|SI S1扫描数/丰度；不能以本地(3,100)冒充作者值|
|fwhm30|tool_default|SI S1仅MatchedFilter；单位SI未明示，不能写入centWave peakwidth|
|Bandwidth Q-E2–5/TOF5–15|protocol_start|SI S1 Gaussian分组宽；SI未写单位，现代XCMS bw秒为本地算法映射，不能无版本核对自动转换|
|MinFraction>0.5|protocol_start|SI S1比例，非固定默认0.5|
|minSamples1/maxFeatures100|tool_default|SI S1；本地min_samples默认2，不静默套1，maxFeatures未暴露|
|4.3ppm、positive、RT秒、log|literature_example|Steps20/23；质量误差来源示例优化|
|mummichog2.0/top10%|tool_default（例保留）|Step25；不映射为pvalue_cutoff=.1|
|combined overall、sig peak .001|literature_example|Steps36/41；两不同整合分支|
|LoDs、median/log/autoscale、Sex/Age/Batch|literature_example|Steps49/53/57；LoD具体值not_reported|
|CAMERA annotation的Perc_fwhm/Mz_abs_iso/Max_charge/Max_iso/Corr_eic_th/Mz_abs_add|not_reported数值|SI S1只定义字段，不补默认|

## 本地MCP合同与方法缺口（本地软件事实）

来源：`src/mcp_server/server.py:data_preprocessing_xcms_tool`、`statistical_analysis_metaboanalyst_tool`、`enrichment_analysis_mummichog_tool`、`enrichment_analysis_gsea_tool`；实现`src/tools/XCMS.py`、`step8_statistical_analysis.py:statistical_analysis_metaboanalyst_impl`、`step13_enrichment_analysis.py`。源hash在审核JSON。

- XCMS入口可配置ppm/peakwidth秒/snthresh/prefilter/noise、bw与min_fraction/min_samples等centWave组件；没有OptiLCMS DoE、持续污染峰排除、<5%谱平均强度筛除、MatchedFilter/Massifquant/maxFeatures或完整CAMERA注释参数入口。字段存在不证明与2022平台实现/版本一致。
- 历史 Python 备份 statistical_analysis_metaboanalyst 是 MetaboAnalystR 单变量路径或受限 Python 回退；旧签名不提供covariates/blocking factor、joint-pathway/meta-analysis、OptiLCMS控制。工具名不能证明完整平台四分支已实现。
- enrichment_analysis_mummichog首选官方Python v2.7 CLI或本地替代，GSEA首选fgsea或替代；均不等于2022平台mummichog2.0及其p值合并/交互热图。mummichog当前签名未暴露质量容差ppm/RT单位/物种library或top10%分位选择，不能将4.3ppm等硬塞未支持字段。
- A选择当前可执行组件并在`method_requirements`保留source_id/source_locator/evidence_kind、单位和算法差异；明确采用替代时写alternative_method。`parameter_evidence`使用当前schema的source_kind，不将protocol_start写进去。未知无value、相关/替代数值不自动注入；B记录实际版本/产物，C区分作者事实、本次观察和派生解释。

## 版本、验证与停止边界

来源绑定MetaboAnalyst5.0的2022协议，不能自动套当前网站。Code availability/PDF24列MetaboAnalystR与OptiLCMS仓库及GPL2+，未锁定commit、依赖版本或所有优化参数结果；不能自称已经安装/运行论文代码。网页200 samples/job为2022服务限制，不是MOA资源限制。原文时间/性能/结果数量均不作为新任务目标：Table2的5113 vs4344峰、81.3%方差、333协变量调整特征等只描述样例。科学执行/独立迁移均unverified；未运行教程、真实LC-MS或测试。本卡来源核查只证明当前列出的声明/边界。
