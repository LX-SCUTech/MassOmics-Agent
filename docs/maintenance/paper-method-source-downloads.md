# 当前论文资料缺口

维护日期：2026-10-14。此表记录当前可得资料与仍缺证据；旧round1/round2报告中的“全文未取得”是当时事实，以本表及round3审核记录更新为准，不改写历史记录。

用户已说明其余未出现文件暂无法免费下载。下面未取得项保留为资料缺口，**不是要求再次付费或重复下载**；以后如能合法取得，可提供现成PDF及原格式SI（PDF/DOCX/XLSX/ZIP）。不需要原始LC-MS数据、账号或凭证。未报告值、矛盾与本地算法差异不能靠再下载同一文件自动解决。

## 已取得主文，无需重复下载

|文件（Documents/Papers/）|正确身份与当前范围|仍需保留的边界|
|---|---|---|
|MZmine 3.pdf|2024协议，10.1038/s41596-024-00996-y，正文已核；不是2023平台短文|未报告/软件版本映射与科学执行分开|
|MetaboAnalyst 5.0.pdf|2022协议，10.1038/s41596-022-00710-w；完整正文及正确SI已实质审核|四平台分支不等于本地全实现；未报告优化结果/代码commit保持未知|
|Huangshan Maofeng green tea.pdf|10.1016/j.foodchem.2021.131796；在线2021、Food Chemistry374(2022)；主文与SI已实核|MS-DIAL数值设置、CV/缩放/VIP截断未报告；完整MRM条件引用Guo2018，不能补造|
|Jinhua_white_tea.pdf|10.1016/j.foodchem.2025.146811；主文与已得SI已实核|正文靶向4重复与S8三列、响应/单位转换、负离子与±电压冲突待解释；非主文缺失|
|DeepMASS.pdf|10.1101/2024.05.30.596727；17页，2024-10-15修订预印本，Methods已核|SI、模型/数据库/部署image锁版与评分公式歧义仍缺；不是2019同名文|
|DeepMASS_V2.pdf|用户别名DeepMASS2026；10.1016/j.xplc.2026.101976，独立2026正式来源，Methods已核|不能作为2024预印本v2混用；SI与实际代码/模型版本仍缺|
|GSEA.pdf|Subramanian2005，10.1073/pnas.0506580102；正确主文已取得|Supporting Text仍缺；软件默认、论文例与本地fgsea参数不可混写|
|GNPS2016.pdf|Sharing and community curation of mass spectrometry data with Global Natural Products Social Molecular Networking；10.1038/nbt.3597，正确2016主文|出版PDF未含OnlineMethods；已用同篇PMC作者稿核Methods。SI Table8/11、Note3仍缺，主文不再missing|
|GNPS.pdf|实际Feature-Based Molecular Networking in the GNPS Analysis Environment，10.1038/s41592-020-0933-6，2020 FBMN|不是2016 GNPS目标，不能补2016 SI事实|
|MetDNA.pdf|10.1038/s41467-019-09550-x，2019正确主文已取得|SI Table5完整HILIC/RP×正负加合物列表仍缺；主文QSRR已核，最终ntree/mtry、网格、KNN k未报告；本地能力仍受限|
|MS-DIAL.pdf|10.1038/nmeth.3393，2015正确主文已取得|Supplementary Table4/正确SI仍缺；不同算法/版本设置需区分|
|MS2LDA.pdf|10.1073/pnas.1608041113，2016正确主文已取得|SI S1参数/过滤/迭代仍缺，不用本地默认冒充|
|AutoTuner.pdf|10.1021/acs.analchem.9b04804；9页正确主文，**不是SI**，已有主文核查可复用|仍缺ac9b04804_si_001.pdf的TableS2/S4，不能因文件名AutoTuner就填SI已得|

`MetaboAnalyst.pdf`是MetaboAnalyst6.0（2024，10.1093/nar/gkae253）；`MZmine.pdf`是2023平台短文（10.1038/s41587-023-01690-2），只对应各自身份。OpenMS2作者终稿与SI、AssayR Figure2、DreaMS SI、MetNormalizer SI已取得，也无需重复下载。

## 尚缺主文的应用研究：5篇LC、另3篇GC

这些研究已有正确官方PII的公开附件及局部核查。完整Methods仍未取得；已得mmc1/mmc2/mmc3不重复索取。没有论文原文时不能用摘要或另一篇论文填补方法参数。用户暂无法免费取得，继续保留缺口及影响。

|范围/简称|准确题名|正确DOI|当前缺口与影响|
|---|---|---|---|
|LC 乌龙茶—白桑叶|Synergistic hypoglycemic effects of oolong-white mulberry leaves tea extract through in vitro simulated digestion and targeted metabolomics|10.1016/j.foodchem.2026.149427|主文消化协议、MRM、BI定义/体积修正仍缺；SI标曲已得但名称与MW/formula/CAS冲突，不建错误标准清单|
|LC/GC 五产区白茶|Integration of targeted metabolomics and volatilomics with electronic sensory technologies to reveal key components of Chinese white tea from five major production regions|10.1016/j.foodchem.2026.150686|主文MRM/校准/验证、GC采集及统计CV仍缺；SI两套LC梯度和电子感官方法已核，不能当GC-MS条件|
|LC 祁门红茶|Improving flavor of summer Keemun black tea by solid-state fermentation using Cordyceps militaris revealed by LC/MS-based metabolomics and GC/MS analysis|10.1016/j.foodchem.2022.135172|主文采集/Optimus版本和RT参数单位、GNPS/SIRIUS/TMDB缺；SI Optimus及R代码已实核，不再记SI全部missing|
|LC 海胆|LC-MS-based non-targeted metabolomics analysis of sea urchin during frozen storage under different packaging methods|10.1016/j.foodchem.2026.148132|主文采集、提峰、过滤、统计/注释标准及RT单位缺；SI结果矩阵不能证明算法参数|
|LC/GC 武夷岩茶|Elucidating the metabolic dynamics and aroma formation mechanisms of sun-exposed versus rain-soaked fresh tea leaves during Wuyi rock tea processing via GC–MS and LC-MS-based untargeted metabolomics|10.1016/j.foodchem.2026.150150|主文LC/GC采集、处理、私有库/验证缺；SI主要角色、结果和RI表，mmc2.xlsx仅A1=id，不是完整feature表|
|GC 稻米|A comparative HS-SPME/GC-MS-based metabolomics approach for discriminating selected japonica rice varieties from different regions of China in raw and cooked form|10.1016/j.foodchem.2022.132701|主文GC采集/处理/模型参数缺；SI附加过氧化值方法不能代替GC-MS Methods|
|GC 黄酒|Age-dependent characterization of volatile organic compounds and age discrimination in Chinese rice wine using an untargeted GC/MS-based metabolomic approach|10.1016/j.foodchem.2020.126900|主文XCMS-Online/PLSR设置及阈值缺；SI两平台结果矩阵和趋势图已核，不证明原配方|
|GC目录蓝靛果|Responses of sugar metabolism to nitrogen fertilization in Lonicera caerulea: insights from integrated targeted metabolomics, transcriptomics, and molecular docking|10.1016/j.foodchem.2025.147759|主文缺；摘要与SI qPCR/WGCNA不证明GC-MS/SIM平台，目录标签不是来源证据|

乌龙是白桑叶而非桑葚汁。海胆148147是daylily漂烫研究，正确148132；蓝靛果DOI年份2025、正式刊年2026。五产区与武夷各一主文分别支持LC/GC两卡，不重复计下载要求。

## 软件与协议：具体SI缺口

|来源|仍缺附件/事实|影响与当前限制|
|---|---|---|
|AutoTuner2020|ac9b04804_si_001.pdf，尤其TableS2/S4|9页用户文件是主文；SI特定搜索/比较设置未核|
|DeepMASS2024及2026|各自正确SI及与来源对应的固定代码/模型/数据库/image版本|独立来源分别取证；不能互代SI或自动批准当前Docker实现|
|CAMERA2012|NIHMS467073-supplement-Supplement_1.pdf|同位素强度比规则及参数论文依据缺；现有PMC challenge/非OA拒绝记录不再反复重试|
|GNPS2016|NIHMS846480-supplement-SI_Document.docx，Table8/11、Note3|同篇作者稿OnlineMethods已复用；质量容差与K具体数值仍未知，主文不能补SI|
|GSEA2005|独立Supporting Text、Tables3–8、Figures4–7及探针选择|主文Appendix已核p=1/标签置换1000等，不再撤销其已证实依据；本地fgsea无标签置换、BH不等于作者经验FDR|
|MetDNA2019|正确SI SupplementaryTable5完整HILIC/RP×正负加合物名单|主文QSRR训练方法已核；最终ntree/mtry、网格范围及KNN k是真not_reported，不承诺SI能补|
|MS-DIAL2015|NIHMS680470-supplement-1.pdf，SupplementaryTable4全套软件参数与缺项鉴定评分公式|不是680997候选；主文小版本未固定，缺SI数值不据本地默认填补|
|MS2LDA2016|pnas.1608041113.sapp.pdf，SI Appendix S1强度整数化/分箱/过滤/迭代|.005/.01/1000/42/3–100等本地工程默认不是作者值；主文300/500motifs为不同案例|
|BiGaussian2010|AdditionalFile1|BMC PDF为主文，Qj/窗宽具体设置仍缺附件|
|DiGuida2016|支持推荐工作流的正确附件与具体配置|已下载附件11内部自称SI9 PCA结果，不解决PLS-DA PQN/SUM差异；nPcs/scale/seed未报告值仍unknown|

此处“缺SI”表示指定附件未实读；“未报告”表示在当前已读来源范围找不到该值，两者均不补数字，但不能混为“全文缺失”。已明确未报告的种子、单位、版本或未暴露MCP字段，应保留not_reported/能力缺口，不反复要求用户下载同一正文。

## 证据与验证范围

当前资料hash/身份见 `temporary_script/paper_method_knowledge/round3/supplied_source_inventory.json`；黄山/金花见`round3/application_review.json`，DeepMASS见`round3/deepmass_review.json`，软件主文逐项审核已交付，见`round3/software_review.json`/`.md`。旧round2来源尝试继续保留，只代表当时状态。

不以文件存在、HTTP200或来源审核证明数值实验成功。参考执行、真实LC-MS与独立迁移仍unverified；用户本阶段不要求科学运行，不作为知识整理完成条件。知识整理仍有上述明确来源缺口，不能声称所有论文/参数全部完成。
