---
name: subramanian-2005-gsea
description: >
  GSEA 2005加权running-sum、表型置换、同号NES及经验FDR方法顾问卡。
  已核对目标PNAS主文和主文Appendix；相对本地预排序fgsea是component_method，不能把表型置换参数当作等价工具默认。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1073/pnas.0506580102"
---

# GSEA 2005：主文与数学Appendix的方法组件

题名：Gene set enrichment analysis: A knowledge-based approach for interpreting genome-wide expression profiles。PNAS2005;102(43):15545–15550；PMID16199517/PMC1239896。软件为GSEA-P与MSigDB1.0，本文未固定软件小版本。用户提供 `/data3/luxiang/Documents/Papers/GSEA.pdf` 是6页出版主文，末页包含**主文数学Appendix**，不是独立Supporting Text；主文缺口已关闭。

## 输入、步骤与适用边界

输入为N genes×k samples表达矩阵D、表型C/排序方式以及独立定义集合S（PDFp1,p6）。先按基因表达与表型相关排序，基因hit按|r|^p增加、miss按1/(N−NH)减少running-sum；ES取正/负最大偏离。表型标签置换后每次**重新排序**并算ES，保留基因间相关；正负ES分开计算名义p，并按各自置换均值归一为NES；经验NES观察/零分布尾部比例得到FDR（p2,p6）。输出ES/NES、名义p、FDR及leading-edge核心集合，后者贡献定义见p3。

主例为样本足够的两表型表达数据；p3允许小样本/其它排序下基因置换，但明确忽略基因相关可虚增显著性并产生假阳性，仅用于假设生成。p5提及可拓展代谢物profile，不等于已经验证本地LC-MS KEGG映射。输入应保留全量排序，不能只挑差异显著特征；作者肿瘤结果数量/方向不是新任务目标。

## 核查参数与来源定位

| 参数/决定 | 作者报告 | 单位 | 身份 | PDF定位与限制 |
|---|---|---|---|---|
| 加权指数p | examples p=1；p=0退化KS | 无量纲 | literature_example | p6 Appendix；不是自动最优值 |
| 置换 | phenotype labels，重排L再算ES | 样本标签 | literature_example | p2 Step2/p6；非固定排序集合随机化 |
| 次数 | 1000 | 次 | literature_example | p6 Estimating Significance/Multiple Hypothesis Testing；无工具nPermSimple等价背书 |
| 归一化 | 正/负各除对应置换ES均值 | 无量纲 | literature_example | p6；同号零分布 |
| 多重检验 | pooled NES尾部经验FDR | 比例 | literature_example | p6明确公式；不是逐p的BH |
| 集合大小 | 本文只用at least15 members | genes | literature_example | p6；占MSigDB78%，非代谢物通用min_gs |
| 报告阈值 | Table2 FDR≤0.25 | 比例 | literature_example | p3–4；假设生成，不保证新任务FDR |
| 每基因探针 | one probe per gene | 条 | literature_example | p6；选择细节指SupportingText/Table8尚缺 |
| MSigDB | 1.0，1325sets：C1 319/C2 522/C3 57/C4 427 | 集合 | literature_example | p3；历史资源规模，不是验收目标 |
| 名义p截断/max_gs/BH | unknown作为通用默认 | — | not_reported | 主文没有当前MCP0.05/500/BH作为方法默认 |

## 与当前MCP的边界

`src/mcp_server/server.py:enrichment_analysis_gsea_tool`实际签名input_dir/output_dir/pvalue_cutoff/padj_method/min_gs/max_gs/n_perm/use_network_kegg。本地owner `src/tools/step13_enrichment_analysis.py:enrichment_analysis_gsea_impl`从log2FC全量统计表构建KEGG集合，调用fgseaMultilevel（gseaParam=1,nPermSimple=n_perm）或Python后备；它没有表达矩阵/表型标签接口，**不能执行原文表型置换**。R路径BH固定，padj_method并不改变R结果；它与原文经验NES尾部FDR有差异。

共享p=1/加权ES概念只支持component_method。1000次不能因数字同值声称方法等价，min15/报告FDR.25不能自动注入代谢物工具。A将选值写入method_requirements和parameter_evidence时须明确当前算法、输入域及source_detail；tool_default和inferred不能冒充literature_example。没有本地不支持字段的声明块，未知不补默认。

## 仍缺与审核状态

SupportingText、Tables3–8、Figures4–7未随6页PDF提供；主文已可核公式和1000/p1/min15，不再将这些标成全文未达。独立SI中探针选择等细节仍未知。主文审核不代表本地算法等价、原文复现或迁移；reference_execution/transfer_evaluation均unverified，整卡及全部SI未批准。

本轮来源：/data3/luxiang/Documents/Papers/GSEA.pdf；DOI 10.1073/pnas.0506580102；6页；主文6页含数学Appendix；不是独立Supporting Text。 SHA-256 6f58aa12befb66e58c23d0ef488447938ba05e1c1eb119bf965d8a4eeb080712。核查定位：p1–3 输入/ES/NES/leading-edge；p6 Appendix加权p=1、标签置换1000、正负分开NES/经验FDR、集合至少15；p3–4 Table2 FDR≤0.25；p3 MSigDB1.0/1325sets。剩余：独立Supporting Text、Tables3–8、Figures4–7及探针选择细节未提供；本地预排序fgsea不支持表型标签置换，R路径BH不等于作者经验FDR。 reference_execution/transfer_evaluation保持unverified；不代表SI全量批准。
