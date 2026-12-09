---
name: gillespie-2022-reactome
description: >
  从 Gillespie 2022 Reactome NAR 论文提取的人通路知识库与 ReactomeGSA，而非 ORA 阈值。
  当提到 Reactome、ReactomeGSA、Analysis Service、Homo sapiens pathway 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1093/nar/gkab1028"
---

# Reactome：通路知识库 2022

## 当前执行接口与历史备份

当前入口仅声明路线；输入/输出资产与资源路径需由本次计划绑定，参数表里的未知值不自动注入。

```yaml
pathway_enrichment_ora:
  backend: reactome
  database: reactome
  parameters: {}
```

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前 ORA 入口为 `pathway_enrichment_ora`，显式 backend=reactome、database=reactome；顶层 input_dir/output_dir，reactome_pathway_tsv 与统计选项放在 parameters。需要真实 ChEBI 标识及可用映射。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`reactome`
> 版本（文中）：Reactome Knowledgebase 2022 更新（reactome.org）


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | The reactome pathway knowledgebase 2022 |
| 作者 | Gillespie M, Jassal B, Stephan R, et al. |
| 期刊/年 | Nucleic Acids Res. 2022;50(D1):D687–D692 |
| DOI | 10.1093/nar/gkab1028 |
| PMID / PMC | 34788843 / PMC8689983 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/reactome/10.1093_nar_gkab1028__gillespie-2022-reactome.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/reactome/10.1093_nar_gkab1028__gillespie-2022-reactome.html` |
| PDF 类型 | `pmc_html_archive` |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | Reactome：以 **Homo sapiens** 为中心的手工注释分子过程网络 |
| 本文实际做了什么 | 2022 更新：SARS-CoV 通路、**ReactomeGSA**（定量基因集/通路水平分析）、IDG 门户 |
| 适用数据 | 人通路；GSA 可把多种组学映射到共同通路空间 |
| 不适用范围 | MCP 走的是 Analysis Service **标识符 ORA + BH**；本文几乎不写超几何/FDR/0.05/ChEBI |

## 流程总览（本文）

```text
（知识库论文，不是代谢物 ORA 协议）
手工注释人反应网络
→ 网页 PathwayBrowser；「Analyse gene expression」走 ReactomeGSA
→ ReactomeGSA：考虑定量、可在通路水平做差异；跨物种经内部映射
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 注释物种 | 知识库 | — | 手工注释聚焦 **Homo sapiens**，模型跨生物学域一致 | 对应 MCP `species` 默认 | literature_example |
| ReactomeGSA | 分析 | — | 新服务：定量信息、通路水平差异、scRNA-seq 优化 | **不是** identifiers ORA 公式 | literature_example |
| MCP `pvalue_cutoff` | ORA | p | not_reported | 正文无 0.05 | not_reported |
| MCP `padj_method` | ORA | — | not_reported | 无 BH / FDR 数字 | not_reported |
| MCP `qvalue_cutoff` | ORA | — | not_reported | 无 0.1 | not_reported |
| MCP `min_gs` / `max_gs` | ORA | — | not_reported | 无 3 / 500 | not_reported |
| MCP `top_n` | 输出 | — | not_reported | 无 15 | not_reported |
| ChEBI | 标识符 | — | not_reported | 本文未讨论 ChEBI 作为代谢物输入 | not_reported |
| `use_online` / `timeout` | 客户端 | — | not_reported | 实现细节，非本文 | not_reported |
| `reactome_pathway_tsv` | 离线映射 | — | not_reported | 本文不定义 TSV | not_reported |

## 模块与参数

### 1. ReactomeGSA ≠ MCP 的 identifiers ORA

- MCP 注释引用本文 + Analysis Service 超几何/BH。**超几何与 BH 不在本篇正文**。
- 本卡只收 2022 更新真正写出的内容（人注释、GSA）。

## 使用边界

- 不要把 clusterProfiler 默认填进文献表。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`pathway_analysis_reactome`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| Homo sapiens | `species` |
| 无 ORA 阈值 | `pvalue_cutoff`, `padj_method`, `qvalue_cutoff`, `min_gs`, `max_gs`, `top_n` |
| 未写 ChEBI / TSV | `reactome_pathway_tsv` |
| 未写在线开关 | `use_online`, `timeout` |

## 参考

- DOI: 10.1093/nar/gkab1028
- 本地：`pdf/reactome/10.1093_nar_gkab1028__gillespie-2022-reactome.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：Homo sapiens人工整理、ReactomeGSA定量与scRNAseq是服务能力；非当前identifiers ORA。
- 来源定位：Knowledgebase curation; ReactomeGSA。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/gillespie-2022-reactome.xml`；SHA-256 `7dc578440cb35d39578753e2606e487aac08a834c4c4fc64cf4aabccaf8dd785`（primary_article）。
- 仍缺：ChEBI代谢物输入/离线表版本/p/q阈值不是本文主文证据。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`pathway_analysis_reactome`（`input_dir`,`output_dir`,`pvalue_cutoff`,`padj_method`,`qvalue_cutoff`,`min_gs`,`max_gs`,`top_n`,`reactome_pathway_tsv`,`species`,`use_online`,`timeout`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
