---
name: wishart-2022-hmdb5
description: >
  从 Wishart 2022 HMDB 5.0 论文提取的库规模、PathBank 通路与谱图资源。
  当提到 HMDB 5.0、MetaboCard、PathBank、PathWhiz、217920 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP ORA 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1093/nar/gkab1062"
---

# HMDB 5.0：人类代谢组数据库（2022）

## 当前执行接口与历史备份

当前入口仅声明路线；输入/输出资产与资源路径需由本次计划绑定，参数表里的未知值不自动注入。

```yaml
pathway_enrichment_ora:
  backend: clusterprofiler
  database: hmdb
  parameters: {}
```

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前 ORA 入口为 `pathway_enrichment_ora`，显式 backend=clusterprofiler、database=hmdb；顶层 input_dir/output_dir，hmdb_pathway_tsv 与统计选项放在 parameters。核对 HMDB/可映射标识，缺少映射不生成假阴性结果。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`hmdb`
> 版本（文中）：**HMDB 5.0**（https://hmdb.ca）


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | HMDB 5.0: the Human Metabolome Database for 2022 |
| 作者 | Wishart DS, Guo A, Oler E, et al. |
| 期刊/年 | Nucleic Acids Res. 2022;50(D1):D622–D631 |
| DOI | 10.1093/nar/gkab1062 |
| PMID / PMC | 34986597 / PMC8728138 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/hmdb/10.1093_nar_gkab1062__wishart-2022-hmdb5.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/hmdb/10.1093_nar_gkab1062__wishart-2022-hmdb5.html` |
| PDF 类型 | `pmc_html_archive`（OUP PDF 本机 403；参数来自 PMC / EuropePMC 全文） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | HMDB：人代谢物百科（结构、浓度、通路、谱图），**不是**在线富集服务器 |
| 本文实际做了什么 | 数据库更新：条目、描述、可视化、预测谱、检索 |
| 适用数据 | 人（及其他哺乳）代谢物鉴定与注释查询 |
| 不适用范围 | 仓库 `pathway_analysis_hmdb_impl` 是用 PathBank 映射做的离线 ORA；本文没有 ORA 阈值 |

## 流程总览（本文）

```text
（本文是数据库论文，没有分析 pipeline）
MetaboCard：结构 / 名称 / 描述 / ChemFOnt / 反应 / 通路 / MS·GC–MS·NMR
通路图：PathWhiz → PathBank；缩略图链到可交互全图（PNG/SVG/SBML/BioPax/PWML）
检索：文本、结构、质量、谱图匹配
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 注释代谢物条目 | 库规模 | 条 | **217 920**（4.0 为 114 100） | 另有 **1 581 537** 未注释 GC–MS 衍生化条目 | literature_example |
| 历史版本规模 | 库规模 | 条 | 1.0 (2007)；2.0 **6408**；3.0 **40 153**；4.0 **114 100** | 沿革，不是分析参数 | literature_example |
| 通路图 | PathBank | — | **132 335** metabolite pathways，覆盖 **136 878** metabolites | PathWhiz 绘制；可黑白 / KEGG-like 布局 | literature_example |
| 预测“可观测量” | 谱图 | 条 | **9 445 375** 套：含预测 1H/13C NMR **312 980**、额外预测 GC–MS **1 752 677**、预测 LC–MS/MS **1 440 324**、预测 RI **5 067 714**、预测 CCS **871 680** | 预测资源，不是相似度截断 | literature_example |
| 功能本体 | 注释 | — | 新增 **ChemFOnt** | 来源/物种/体液等 | literature_example |
| MCP `pvalue_cutoff` | ORA | p | not_reported | 本文无富集检验 | not_reported |
| MCP `padj_method` | ORA | — | not_reported | 无 BH | not_reported |
| MCP `qvalue_cutoff` | ORA | — | not_reported | 无 0.1 | not_reported |
| MCP `min_gs` / `max_gs` | ORA | — | not_reported | 无 3 / 500 | not_reported |
| MCP `top_n` | 输出 | — | not_reported | 无 top 15 通路 | not_reported |
| `hmdb_pathway_tsv` | 映射文件 | — | not_reported | 本文不定义 TSV 路径；MCP 用官方 PathBank 下载构建 | not_reported |

## 模块与参数

### 1. 通路来自 PathBank，不是 HMDB 自建富集

- MCP 注释已写明：HMDB 没有官方在线富集；通路字段走 PathBank。
- 本文只更新通路图与条目数，没有超几何、置换或 q 值。

### 2. 不要把 ORA 默认写进上表

- `pvalue_cutoff=0.05`、`padj_method=BH`、`qvalue_cutoff=0.1`、`min_gs=3`、`max_gs=500`、`top_n=15` 全部是仓库实现，与 5.0 论文无关。

## 使用边界

- 数字是 2022 年库快照，之后网站条目会变。
- 谱图匹配界面存在，但本文不给 MS/MS cosine 或 ppm 检索默认。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`pathway_analysis_hmdb`（离线 ORA + `database_file/hmdb_pathway.tsv`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| PathBank 通路图 / 代谢物覆盖 | `hmdb_pathway_tsv`（文件是仓库构建的，不是本文路径） |
| 无富集阈值 | `pvalue_cutoff`, `padj_method`, `qvalue_cutoff`, `min_gs`, `max_gs`, `top_n` |

## 参考

- DOI: 10.1093/nar/gkab1062
- 本地：`pdf/hmdb/10.1093_nar_gkab1062__wishart-2022-hmdb5.pdf` + `.html`
- 面上项目文献 [32]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：217920、132335/136878通路/代谢物、9445375预测观测资源是2022snapshot；非ORA阈值。
- 来源定位：HMDB5.0 improvements / metabolite and observable counts; PathBank。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/wishart-2022-hmdb5.xml`；SHA-256 `d23187ab702a74a396668d4e247cc5dcb6d7801b28a55402f3f16f90d664bd5b`（primary_article）。
- 仍缺：MCP离线PathBank表版本与原文快照需独立记录；不能由数据库规模推导富集阈值。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`pathway_analysis_hmdb`（`input_dir`,`output_dir`,`pvalue_cutoff`,`padj_method`,`qvalue_cutoff`,`min_gs`,`max_gs`,`top_n`,`hmdb_pathway_tsv`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
