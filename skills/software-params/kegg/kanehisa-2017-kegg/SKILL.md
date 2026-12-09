---
name: kanehisa-2017-kegg
description: >
  从 Kanehisa 2017 KEGG NAR 论文提取的 KO/COMPOUND 通路映射与 Mapper，而非 ORA 阈值。
  当提到 KEGG、KO、C number、KEGG Mapper、BlastKOALA、pathway mapping 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1093/nar/gkw1092"
---

# KEGG：基因组与通路知识库（2017）

## 当前执行接口与历史备份

当前入口仅声明路线；输入/输出资产与资源路径需由本次计划绑定，参数表里的未知值不自动注入。

```yaml
pathway_enrichment_ora:
  backend: clusterprofiler
  database: kegg
  parameters: {}
```

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前 ORA 入口为 `pathway_enrichment_ora`，显式 backend=clusterprofiler、database=kegg；顶层 input_dir/output_dir，compound_pathway_tsv 与统计选项放在 parameters。核对真实 KEGG 命名空间及该路线映射，不替换为其他数据库。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`kegg`
> 版本（文中）：KEGG 数据库更新（www.kegg.jp）；文中未写死 REST API 版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | KEGG: new perspectives on genomes, pathways, diseases and drugs |
| 作者 | Kanehisa M, Furumichi M, Tanabe M, Sato Y, Morishima K |
| 期刊/年 | Nucleic Acids Res. 2017;45(D1):D353–D361 |
| DOI | 10.1093/nar/gkw1092 |
| PMID / PMC | 27899662 / PMC5210567 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/kegg/10.1093_nar_gkw1092__kanehisa-2017-kegg.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/kegg/10.1093_nar_gkw1092__kanehisa-2017-kegg.html` |
| PDF 类型 | `pmc_html_archive`（OUP PDF 本机不可下；参数来自 PMC / EuropePMC） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | KEGG：PATHWAY / BRITE / MODULE + KO + LIGAND（COMPOUND 等） |
| 本文实际做了什么 | 2017 年库更新：强调 KO、疾病/药物、BlastKOALA/GhostKOALA、KEGG Mapper |
| 适用数据 | 基因/蛋白/代谢物（C number）映射到通路图 |
| 不适用范围 | **不是**超几何 ORA 方法论文；仓库 Python 备份（未注册 MCP）：`pathway_analysis_kegg` 的 p/BH/min_gs 本文都没有 |

## 流程总览（本文）

```text
分子对象（基因、KO、代谢物 C number、糖链等）
→ KEGG Mapper 映射到 PATHWAY / MODULE / BRITE
→ 基因组注释可用 BlastKOALA / GhostKOALA 先赋 KO 再 Mapper
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 化合物 ID | LIGAND | — | **C number**（COMPOUND） | Mapper 输入可含 C numbers | literature_example |
| 通路图 ID | PATHWAY | — | **map number** | 手工绘制参考图 | literature_example |
| 功能节点 | KO | — | **K number**；通路映射现走 KO 而非仅 ENZYME | 2017 重点 | literature_example |
| 映射工具 | Mapper | — | KEGG Mapper 把基因/蛋白/代谢物/糖链链到通路 | 可用于代谢组 C number | literature_example |
| MCP `pvalue_cutoff` | ORA | p | not_reported | 无 0.05 | not_reported |
| MCP `padj_method` | ORA | — | not_reported | 无 BH | not_reported |
| MCP `qvalue_cutoff` | ORA | — | not_reported | 无 0.1 | not_reported |
| MCP `min_gs` / `max_gs` | ORA | — | not_reported | 无 3 / 500 | not_reported |
| MCP `top_n` | 输出 | — | not_reported | 无 top 15 | not_reported |
| MCP `mass_ppm` | m/z→C | ppm | not_reported | 本文不讨论用质量窗查 COMPOUND | not_reported |
| `compound_pathway_tsv` | 本地映射 | — | not_reported | 本文是在线库，不是 TSV 路径 | not_reported |

## 模块与参数

### 1. 数据库论文，没有 ORA 公式

- 与 HMDB 5.0 卡同类：写清库身份与 ID 体系，阈值一律 `not_reported`。
- BlastKOALA 是**氨基酸序列→KO**，不要当成代谢物 ORA 参数。

### 2. 与 tools/pathway 的关系

- 规划目录 `tools/pathway` 写的是“通路富集(超几何，KEGG 真实库)”。超几何来自仓库实现，不是本篇。

## 使用边界

- 2017 年库内容会变；不要把当时条目数当分析超参。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`pathway_analysis_kegg`（clusterProfiler ORA + 本地 `compound_pathway.tsv`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| C number → PATHWAY | `compound_pathway_tsv`（文件是仓库构建的） |
| 无 ORA 阈值 | `pvalue_cutoff`, `padj_method`, `qvalue_cutoff`, `min_gs`, `max_gs`, `top_n`, `mass_ppm` |

## 参考

- DOI: 10.1093/nar/gkw1092
- 本地：`pdf/kegg/10.1093_nar_gkw1092__kanehisa-2017-kegg.pdf` + `.html`
- 对应规划入口 `tools/pathway`；面上 1.4 正文点名 KEGG 但无独立编号条目

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：C/K/map ID与Mapper资源身份；无本地ORA p/q/BH/minmax/ppm配置依据。
- 来源定位：Table1–2; KEGG Mapper and KO organization。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/kanehisa-2017-kegg.xml`；SHA-256 `4aa6eff2596b10c47c7991f933298c17d4922435d6b52b16b4fb2918c3a7c07b`（primary_article）。
- 仍缺：本地映射表日期未由2017资源论文证明。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`pathway_analysis_kegg`（`input_dir`,`output_dir`,`pvalue_cutoff`,`padj_method`,`qvalue_cutoff`,`min_gs`,`max_gs`,`top_n`,`compound_pathway_tsv`,`mass_ppm`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
