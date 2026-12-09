---
name: pang-2024-metaboanalyst6
description: >
  从 Pang 2024 MetaboAnalyst 6.0 论文提取的平台模块、物种覆盖与功能分析更新。
  当提到 MetaboAnalyst 6.0、asari、MS2 Peak Annotation、Mendelian randomization、
  BMD、~130 species 时触发。参数只来自这一篇论文；缺的标 not_reported，
  禁止用 MCP/MSEA 2010 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1093/nar/gkae253"
---

# MetaboAnalyst 6.0：统一代谢组处理与解释平台（2024）

## 当前执行接口与历史备份

当前入口仅声明路线；输入/输出资产与资源路径需由本次计划绑定，参数表里的未知值不自动注入。

```yaml
pathway_enrichment_ora:
  backend: metaboanalyst_style
  database: kegg
  parameters: {}
```

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前对应 ORA 入口为 `pathway_enrichment_ora`，显式 backend=metaboanalyst_style、database=kegg；顶层 input_dir/output_dir，pvalue_cutoff/min_gs/max_gs 放在 parameters。这里是本地 MetaboAnalyst-style 统计生产者，不代表完整 MetaboAnalyst 平台。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`metaboanalyst`
> 版本（文中）：**MetaboAnalyst 6.0**（https://www.metaboanalyst.ca）


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | MetaboAnalyst 6.0: towards a unified platform for metabolomics data processing, analysis and interpretation |
| 作者 | Pang Z, Lu Y, Zhou G, Hui F, Xu L, Viau C, Spigelman AF, MacDonald PE, Wishart DS, Li S, Xia J |
| 期刊/年 | Nucleic Acids Res. 2024;52(W1):W398–W406 |
| DOI | 10.1093/nar/gkae253 |
| PMID / PMC | 38587201 / PMC11223798 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/metaboanalyst/10.1093_nar_gkae253__pang-2024-metaboanalyst6.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/metaboanalyst/10.1093_nar_gkae253__pang-2024-metaboanalyst6.html` |
| PDF 类型 | `pmc_html_archive`（OUP PDF 本机 403；参数来自 PMC / EuropePMC 全文） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | MetaboAnalyst 6.0 Web 平台：靶标/非靶标 LC–MS 处理、统计、功能分析 |
| 本文实际做了什么 | 版本论文：新模块介绍与数据库更新，**几乎不给可复现的分析超参** |
| 适用数据 | 靶标浓度表；非靶标需额外 spectra processing + peak annotation |
| 不适用范围 | 仓库 MCP 对齐的是 Xia 2010 **MSEA ORA 超几何**，不是本文新算法；不要把 Holm/BH、0.05、min_gs=3 写进文献表 |

## 流程总览（本文）

```text
多种输入（原始谱 / 峰表 / 化合物表）
→ 非靶标：Spectra Processing（含 asari；支持 DDA / SWATH-DIA MS2）
→ MS2 Peak Annotation（12 个参考库 + 碎片级注释）
→ 统计：复杂 metadata / ANOVA·MANOVA·混合效应 / 因果 2SMR / 剂量–反应 BMD
→ 功能分析：化合物富集；非靶标 MS peak 功能分析（自 4.0 起基于 mummichog 与 GSEA；
   5.0 加入 RT；6.0 可用 MS2 化合物列表过滤不合理 empirical compounds）
→ 通路：KEGG 更新至 2023-12-20，约 130 个物种
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 软件版本 | 平台 | — | **6.0** | 本文发布版本 | literature_example |
| LC–MS 处理算法 | Spectra Processing | — | 加入 **asari**；5.0 已有 auto-optimized pipeline | 强调少调参，本文不给 asari 数值 | literature_example |
| asari / XCMS 峰参数 | 处理 | — | not_reported | 明确批评手工调参，但未列出 ppm/peakwidth | not_reported |
| MS2 参考库数量 | 注释 | — | **12** 个公共库（含 HMDB 实验/预测、GNPS 等） | 平台资源，不是相似度阈值 | literature_example |
| 化合物库相对 5.0 | 数据库 | — | 约 **+4000** 净增（删 ~10 000 deprecated HMDB，加 ~14 000） | 同步 HMDB 5.0 | literature_example |
| 通路物种数 | Pathway | — | **~130**（5.0 为 28） | KEGG API，日期 **12/20/2023** | literature_example |
| 暴露相关 metabolite sets | 富集库 | — | **62** 套膳食/化学暴露 | 另纳入 RaMP-DB **~3700** 通路 | literature_example |
| 非靶标功能分析 | Functional | — | 自 4.0：**mummichog + GSEA**；6.0 用 MS2 化合物列表过滤 empirical compounds | 本文不重写 mummichog/GSEA 公式 | literature_example |
| Enrichment analysis（化合物） | 功能 | — | 功能对比表列为平台能力 | **未写** 超几何 / Holm / BH / p=0.05 | not_reported |
| MCP `pvalue_cutoff` | ORA | p | not_reported | 正文无 0.05 | not_reported |
| MCP `min_gs` / `max_gs` | 通路大小 | — | not_reported | 正文无 3 / 500 | not_reported |
| Holm / BH 校正 | ORA | — | not_reported | 6.0 正文未写 CalculateHyperScore 细节 | not_reported |

## 模块与参数

### 1. 这是平台论文，不是 MSEA 方法论文

- 化合物 ORA 的超几何公式来自 Xia & Wishart 2010 MSEA（NAR gkq329），**不是本篇**。
- 仓库 `enrichment_analysis_metaboanalyst_impl` 按 MetaboAnalystR `CalculateHyperScore` 实现；那些数字不能回溯填进 6.0 文献表。

### 2. 6.0 真正写出的新增

- asari、MS2 注释、复杂 metadata 统计、两样本 MR、BMD、~130 物种通路。
- 统计/因果/剂量模块的实现细节正文很少（recipe 也标 low confidence）。

## 使用边界

- 不要把 5.0 协议或 MCP Python 默认当成 6.0 论文参数。
- mummichog / GSEA 细节应分别用 Li 2013、Subramanian 2005 卡，而不是本卡。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`enrichment_analysis_metaboanalyst`（ORA 超几何等价实现）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 化合物富集模块（无数值） | `pvalue_cutoff`, `min_gs`, `max_gs` 全部 **not_reported** |
| 输入化合物/峰表 | `input_dir` |
| 输出富集表 | `output_dir` |

## 参考

- DOI: 10.1093/nar/gkae253
- 本地：`pdf/metaboanalyst/10.1093_nar_gkae253__pang-2024-metaboanalyst6.pdf` + `.html`
- 面上项目文献 [47]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：6.0/asari、MS2参考库、~130物种/62sets/RaMP~3700是平台资源，不提供本地ORA数值。
- 来源定位：Spectra Processing; MS2 annotation; Functional analysis; databases。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/pang-2024-metaboanalyst6.xml`；SHA-256 `faa3efa0e5b1c2b4f36f30a83674408978978dd6075794d87a5992b75c5bf203`（primary_article）。
- 仍缺：本地enrichment组件不等于全MetaboAnalyst6流程；Holm/BH超几何细节不由此主文支持。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`enrichment_analysis_metaboanalyst`（`input_dir`,`output_dir`,`pvalue_cutoff`,`min_gs`,`max_gs`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。

### Round2用户提供的出版社PDF绑定

实际读取 `/data3/luxiang/Documents/Papers/MetaboAnalyst.pdf`（9页，SHA-25695b46e5126db2bf7de7f5d8a8de866622bda6c73162402fc673859fafc005fec），首页题名MetaboAnalyst6.0、DOI10.1093/nar/gkae253、NAR2024卷52 W398–W406，AdvanceAccess2024-04-08。与已有本卡XML主文身份一致，可作为最终出版版原文快照；**不是**2022 MetaboAnalyst5.0 protocol DOI10.1038/s41596-022-00710-w。本轮不因此补出未报告ORA阈值或批准整平台所有算法。

### Round2审核绑定的实际来源字节

- `/data3/luxiang/Documents/Papers/MetaboAnalyst.pdf`；SHA-256 `95b46e5126db2bf7de7f5d8a8de866622bda6c73162402fc673859fafc005fec`；范围 `user_supplied_publisher_PDF_9_pages`。

以上仅支持Round2明确范围；旧来源不足的参数不因取得附件自动晋级，全卡批准/参考执行/科学迁移仍未证明。
