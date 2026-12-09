---
name: caspi-2016-biocyc
description: >
  从 Caspi 2016 MetaCyc/BioCyc NAR 论文提取的 PGDB 通路库身份，而非 ORA 阈值。
  当提到 BioCyc、MetaCyc、PGDB、Pathway Tools、ChEBI 代谢物映射 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1093/nar/gkv1164"
---

# BioCyc / MetaCyc：通路与基因组数据库（2016）

## 当前执行接口与历史备份

当前入口仅声明路线；输入/输出资产与资源路径需由本次计划绑定，参数表里的未知值不自动注入。

```yaml
pathway_enrichment_ora:
  backend: clusterprofiler
  database: biocyc
  parameters: {}
```

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前 ORA 入口为 `pathway_enrichment_ora`，显式 backend=clusterprofiler、database=biocyc；顶层 input_dir/output_dir，biocyc_pathway_tsv 与统计选项放在 parameters。需要真实 BioCyc/MetaCyc 标识，不把其他数据库标识改名。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`biocyc`
> 版本（文中）：MetaCyc 19.1 / BioCyc 19.0 快照（2015 年 9 月：>5700 PGDB）


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | The MetaCyc database of metabolic pathways and enzymes and the BioCyc collection of pathway/genome databases |
| 作者 | Caspi R, Billington R, Ferrer L, et al. |
| 期刊/年 | Nucleic Acids Res. 2016;44(D1):D471–D480 |
| DOI | 10.1093/nar/gkv1164 |
| PMID / PMC | 26527732 / PMC4702838 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/biocyc/10.1093_nar_gkv1164__caspi-2016-biocyc.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/biocyc/10.1093_nar_gkv1164__caspi-2016-biocyc.html` |
| PDF 类型 | `pmc_html_archive` |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | **MetaCyc**：实验验证的小分子通路参考库；**BioCyc**：物种特异 PGDB 集合（基因组+预测代谢网） |
| 本文实际做了什么 | 2016 年库更新：Gibbs 能、SmartTable、omics overlay、代谢物 ID 翻译（含 ChEBI） |
| 适用数据 | 基因/代谢物映射到 MetaCyc 或某物种 PGDB |
| 不适用范围 | **不是**超几何 ORA 方法文；仓库 Python 备份（未注册 MCP）：`pathway_analysis_biocyc` 的 0.05/BH/min_gs 本文都没有 |

## 流程总览（本文）

```text
（知识库论文）
基因组 → Pathway Tools 生成 PGDB → BioCyc 发布
参考通路在 MetaCyc（实验验证）
网站：Omics Viewer、跨库比较、ChEBI 等外源 ID
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| MetaCyc 通路规模 | 库 | — | 版本 19.1 **2363** 条 base pathways（相对 17.5 的 2097） | 2016 快照，会变 | literature_example |
| BioCyc PGDB 数 | 库 | — | 版本 19.0 **>5700**（2015-09） | 快照 | literature_example |
| 代谢物 ID | 映射 | — | omics 上传可用多种名称/ID，含 **ChEBI** | 标识符翻译服务 | literature_example |
| MCP `pvalue_cutoff` | ORA | p | not_reported | 无 0.05 | not_reported |
| MCP `padj_method` | ORA | — | not_reported | 无 BH | not_reported |
| MCP `qvalue_cutoff` | ORA | — | not_reported | 无 0.1 | not_reported |
| MCP `min_gs` / `max_gs` | ORA | — | not_reported | 无 3 / 500 | not_reported |
| MCP `top_n` | 输出 | — | not_reported | 无 15 | not_reported |
| `biocyc_pathway_tsv` | 离线映射 | — | not_reported | 本文是在线 PGDB，不是 TSV 路径 | not_reported |

## 模块与参数

### 1. 与 KEGG/Reactome/HMDB 卡同类

- 写清库身份与 ID；ORA 阈值一律 `not_reported`。
- 不要把 clusterProfiler 默认填进文献表。

## 使用边界

- 2016 年条目数不是分析超参。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`pathway_analysis_biocyc`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| MetaCyc/BioCyc 通路 | `biocyc_pathway_tsv`（仓库本地表） |
| 无 ORA 阈值 | `pvalue_cutoff`, `padj_method`, `qvalue_cutoff`, `min_gs`, `max_gs`, `top_n` |

## 参考

- DOI: 10.1093/nar/gkv1164
- 本地：`pdf/biocyc/10.1093_nar_gkv1164__caspi-2016-biocyc.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：MetaCyc19.1=2363、BioCyc19.0>5700是历史资源规模；ChEBI标识翻译；MCP ORA阈值非论文值。
- 来源定位：MetaCyc; BioCyc; SmartTables。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/caspi-2016-biocyc.xml`；SHA-256 `862d8674500f162af9d75ef08f6ae4a9a5a5e7f0f12c935e168880a34bc2b005`（primary_article）。
- 仍缺：论文未提供本地ORA的p/q/大小截断依据。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`pathway_analysis_biocyc`（`input_dir`,`output_dir`,`pvalue_cutoff`,`padj_method`,`qvalue_cutoff`,`min_gs`,`max_gs`,`top_n`,`biocyc_pathway_tsv`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
