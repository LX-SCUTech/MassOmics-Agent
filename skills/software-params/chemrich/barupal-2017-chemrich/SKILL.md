---
name: barupal-2017-chemrich
description: >
  从 Barupal 2017 ChemRICH 论文提取的 MeSH/Tanimoto 非重叠集合、单样本 KS 与 FDR。
  当提到 ChemRICH、Kolmogorov–Smirnov、punif、Tanimoto 0.90/0.75、dynamicTreeCut 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41598-017-15231-w"
---

# ChemRICH：化学相似性富集（2017）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`chemrich`
> 版本（文中）：R 包 + web-app（chemrich.fiehnlab.ucdavis.edu）；文中未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Chemical Similarity Enrichment Analysis (ChemRICH) as alternative to biochemical pathway mapping for metabolomic datasets |
| 作者 | Barupal DK, Fiehn O |
| 期刊/年 | Sci Rep. 2017;7:14567 |
| DOI | 10.1038/s41598-017-15231-w |
| PMID / PMC | 29109515 / PMC5673929 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/chemrich/10.1038_s41598-017-15231-w__barupal-2017-chemrich.pdf` |
| PDF 类型 | `publisher`（Scientific Reports OA） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | ChemRICH：用 MeSH + Tanimoto 把鉴定代谢物分成**非重叠**化学集合，再做自包含 KS 富集 |
| 本文实际做了什么 | NOD 小鼠血清 385 个鉴定物；GC-TOF / CSH-QTOF / oxylipin QTRAP |
| 适用数据 | 已鉴定化合物列表 + 每化合物 p 值（及效应方向） |
| 不适用范围 | 明确反对用 Fisher/超几何（依赖背景库大小）；不要把 MCP 的 m/z 窗写进文献表 |

## 流程总览（本文）

```text
鉴定物 → MeSH 最特异本体类，直到每类至少 3 个化合物
→ 未映射物用 PubChem 881-bit 指纹 Tanimoto：先 >0.90，再放宽 >0.75
→ 可选：881-bit 成对相似矩阵 → hclust average linkage → dynamicTreeCut
→ 单样本 KS：集合内 p 值 vs R punif 均匀分布
→ 集合级 p 用 p.adjust 算 FDR
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 集合定义 | 聚类 | — | **非重叠** ChemRICH sets；优先最特异 MeSH，直到每类 **至少 3 个化合物** | 对应 MCP `min_cluster_size` | literature_example |
| Tanimoto 严阈值 | MeSH 补全 | — | **> 0.90**（文中亦写 >0.9） | 未映射物并入最相似本体类 | literature_example |
| Tanimoto 放宽 | MeSH 补全 | — | **> 0.75** | 0.90 没命中再用 | literature_example |
| 指纹 | 相似 | bit | **PubChem 881** | rCDK | literature_example |
| 树聚类 | 可选 | — | R `hclust` **average linkage** + **dynamicTreeCut** | 圆形树图 | literature_example |
| 富集检验 | 统计 | — | **one-sample KS** vs `"punif"`；**不要求**硬 p 截断 | 相对超几何/二项更自包含 | literature_example |
| 集合 FDR（MCP `padj_method`） | 多重检验 | — | R **`p.adjust`** 作用于集合 p；**未点名 BH** | 不要把 MCP `padj_method=BH` 填进文献取值列；用 p.adjust | literature_example |
| MCP `pvalue_cutoff` | KS | p | not_reported | 正文强调 KS **不需要**硬截断。NOD 展示用 Student t **raw p<0.05** 与树边界 p<0.05，那是作图/描述，不是 KS 公式；作为 KS 阈值 | not_reported |
| `mz_window_da` / `mz_window_ppm` | — | — | not_reported | 本文无 m/z 近邻聚类 | not_reported |
| `use_network_kegg` | — | — | not_reported | 集合是化学类，不是 KEGG 通路 | not_reported |
| `category_col` | 输入 | — | not_reported | 本文用 MeSH/Tanimoto 自动建类 | not_reported |

## 模块与参数

### 1. 不要把超几何 / 0.05 当成 ChemRICH 核心

- 论文用 KS 就是为了避免背景库大小和硬 p 截断。
- MCP 脚本里 “集合内无人 p<0.05 则簇 p=1” 来自后续官方 R 脚本，**不是本篇 Methods 的 KS 公式**。

### 2. min 3 个化合物

- “until a minimum of three compounds per class was reached” 是 MeSH 切分规则，与 MCP `min_cluster_size=3` 对齐，可标 literature_example。

## 使用边界

- 表中数字属于 NOD 小鼠血浆鉴定物 + MeSH 2017 快照。
- p.adjust 的具体方法名正文只写函数名。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`enrichment_analysis_chemrich`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 每类至少 3 个化合物 | `min_cluster_size` |
| p.adjust | `padj_method` |
| KS 无硬截断 | `pvalue_cutoff`（MCP 默认 0.05，与本文 KS 叙述不一致） |
| 化学类别 | `category_col` |
| 未写 m/z 窗 | `mz_window_da`, `mz_window_ppm`（MCP 已废弃） |
| 非 KEGG | `use_network_kegg` |

## 参考

- DOI: 10.1038/s41598-017-15231-w
- 本地：`pdf/chemrich/10.1038_s41598-017-15231-w__barupal-2017-chemrich.pdf`
- Agent B catalog ChemRICH（面上 1.4 无独立编号）

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：PubChem881bit、Tanimoto>0.90后>0.75、最少3、average+dynamicTreeCut、KS对punif与p.adjust；非m/z近邻。
- 来源定位：Methods / Chemical similarity calculation; enrichment analysis; Fig.3。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/barupal-2017-chemrich.xml`；SHA-256 `4fbc23f9cea761e3ec6a4a2e7c239e7b1d8fbe2435fc4ab2739e6549c43b23f7`（primary_article）。
- 仍缺：本地分类/指纹来源是否完整与原ChemRICH一致未执行验证；p.adjust未点名BH。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`enrichment_analysis_chemrich`（`input_dir`,`output_dir`,`pvalue_cutoff`,`padj_method`,`min_cluster_size`,`mz_window_da`,`mz_window_ppm`,`category_col`,`use_network_kegg`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
