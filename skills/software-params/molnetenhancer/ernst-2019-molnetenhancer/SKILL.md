---
name: ernst-2019-molnetenhancer
description: >
  从 Ernst 2019 MolNetEnhancer 论文提取的 ClassyFire 五层分类、家族共识分与 MS2LDA overlap。
  当提到 MolNetEnhancer、ClassyFire、chemical classification score、Mass2Motif overlap 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.3390/metabo9070144"
---

# MolNetEnhancer：整合挖掘与注释的增强分子网络（2019）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前本地化学类别传播通过 `identification_gnps` 的 operation=annotation_propagation 调用；顶层 network_edges_csv/network_nodes_csv/annotation_csv/output_dir，生产者选项放在 parameters；不据此声称完整远程 MolNetEnhancer 平台。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`molnetenhancer`
> 版本（文中）：Python / R 包；可 enrich classical MN（MS-Cluster）或 FBMN（MZmine2）


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | MolNetEnhancer: Enhanced Molecular Networks by Integrating Metabolome Mining and Annotation Tools |
| 作者 | Ernst M, Kang KB, Caraballo-Rodríguez AM, Nothias L-F, Wandy J, Chen C, Wang M, Rogers S, Medema MH, Dorrestein PC, van der Hooft JJJ |
| 期刊/年 | Metabolites. 2019;9(7):144 |
| DOI | 10.3390/metabo9070144 |
| PMID / PMC | 31315242 / PMC6680503 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/molnetenhancer/10.3390_metabo9070144__ernst-2019-molnetenhancer.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/molnetenhancer/10.3390_metabo9070144__ernst-2019-molnetenhancer.html` |
| PDF 类型 | `pmc_html_archive`（MDPI PDF 本机 403；参数来自 PMC HTML） |

面上项目正文把 MolNetEnhancer 标成 [38]，但参考文献 [38] 实际是 Neto & Raftery 2021 Anal Chem，**不是**本文。软件原文是 Ernst 2019。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | MolNetEnhancer：把 GNPS 网络、MS2LDA Motif、NAP/DEREPLICATOR 等 in silico 注释与 ClassyFire 化学分类叠到同一张网络上 |
| 本文实际做了什么 | Euphorbia、Rhamnaceae、Salinispora/Streptomyces 等案例；输出 graphml 供 Cytoscape |
| 适用数据 | 已有 MN（classical 或 FBMN）+ 可选 MS2LDA / 库检索 / in silico 结构 |
| 不适用范围 | 余弦成边阈值属于上游 GNPS，不是本工具旋钮；案例 cosine>0.6 不要写成 MolNetEnhancer 默认 |

## 流程总览（本文）

```text
GNPS 分子网络（classical MS-Cluster 或 FBMN/MZmine2）
→ 叠加 MS2LDA Mass2Motif（节点饼图 = overlap score；共享 Motif 为边）
→ 把 GNPS 库匹配 + in silico 候选结构送入 ClassyFire
→ 五层化学分类（kingdom / superclass / class / subclass / direct parent）
→ 每个分子家族、每一层算最丰富类别占比（chemical classification score）
→ 导出增强 graphml
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| ClassyFire 层级 | 分类 | — | **kingdom, superclass, class, subclass, direct parent** 五层 | 每层单独打最丰富类别分 | literature_example |
| 家族分类分 | 共识 | 比例 | 该层属于某类的节点占比；例：6 节点中 2.25 为黄酮，class 分 **0.375** | 高分 ≠ 高鉴定置信度，只表示类别一致性 | literature_example |
| Motif overlap（MCP `motif_overlap_threshold`） | MS2LDA | — | 海洋细菌案例：**probability 0.1** 与 **overlap 0.3** | 该案例的 feature–Motif 连接阈值 | literature_example |
| 每家族展示 Motif 数（MCP `top_motifs_per_node`） | 可视化 | 个 | **x most shared motifs，x 由用户定义**；正文无 5 | 不要填 MCP 的 5 | not_reported |
| 输入网络类型 | 上游 | — | classical（MS-Cluster consensus）或 FBMN（MZmine2）均可 enrich | 本文不重新成边 | literature_example |
| 案例网络余弦 | 上游 GNPS | — | 图中虚线边为 **cosine over 0.6** | Euphorbia 可视化，不是本工具参数 | literature_example |
| `annotation_col` | 列名 | — | not_reported | 本文未规定 compound_name | not_reported |
| `id_mapping_csv` | ID 桥 | — | not_reported | 本文未写 RAMClust 映射 | not_reported |

## 模块与参数

### 1. ClassyFire 家族共识

- 单节点因为只有一条结构，分数会虚高。
- kingdom 分接近 0 表示该家族几乎没有库命中。

### 2. MS2LDA overlap 0.3

- 0.1 / 0.3 写在 Salinispora 氨基酸糖 Motif 案例里，是 literature_example，不是软件全局默认声明。
- MCP `motif_overlap_threshold=0.3` 与该案例数字相同，但文献表只能标该案例。

## 本地结构分类与文献 ClassyFire 的边界（非本文数字）

本文的化学分类来自 ClassyFire Web 服务；本仓库实现是**离线结构规则近似**，两者不可混称。

- 分类优先级：可靠外部类别字段（如已算好的 ClassyFire class）> RDKit 分子图特异骨架 >
  名称候选（低置信）> 宽泛苯环/含碳兜底 > Unknown。宽泛苯环兜底不得覆盖更具体骨架。
- 结构规则覆盖并区分黄烷醇（flavan-3-ol）、黄酮醇/黄酮/异黄酮/黄烷酮及其糖苷、酚酸
  （羟基肉桂酸/羟基苯甲酸）、氨基酸/肽、生物碱。糖基只作修饰：黄酮糖苷仍归 Flavonoids，
  不因为含糖词或糖环被改判为 Carbohydrates。
- 证据强度分层：黄烷醇需保留 2-位 B 芳环（无 B 环的 chroman-3-醇不判黄酮）；糖环需
  多个羟基/氧取代证据（仅一个含氧环的四氢吡喃不判糖）；只凭一个含氮环判生物碱时记
  low 置信，不冒充高置信鉴定。
- 无效/无法解析的 SMILES 保留 Unknown，不臆造类别；等价 SMILES（原子顺序或环编号不同）
  必须得到相同类别。
- 每个节点输出 `classification_rule`、`structure_evidence`、`classification_confidence`、
  `is_glycoside`、`classification_ambiguous`、`classification_alternatives`、
  `classification_external_conflict`、`candidate_count`、`candidate_class_conflict`。
- 类别共现分数（家族 consensus）只是类别一致性，**不是**结构鉴定置信度；候选行数也不是
  分子数，多候选类别冲突必须标明。

本卡不提供以上规则的具体 SMARTS/阈值；它们属于本仓库实现选择，不是 Ernst 2019 的实测参数。

## 使用边界

- 不要把 GNPS `min_cosine`、MS2LDA Motif 数写进本卡。
- 本文未写的 MCP 参数保持 `not_reported`。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`molecular_networking_molnetenhancer`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 边表 / 节点表 | `network_edges_csv`, `network_nodes_csv` |
| 库/in silico 注释 | `annotation_csv`, `annotation_col` |
| overlap 0.3（案例） | `motif_overlap_threshold` |
| 用户自定 Motif 数 | `top_motifs_per_node` |
| MS2LDA 输出 | `ms2lda_dir`, `spectra_motif_scores_csv`, `mass2motifs_csv` |
| 未写 | `id_mapping_csv` |

## 参考

- DOI: 10.3390/metabo9070144
- 本地：`pdf/molnetenhancer/10.3390_metabo9070144__ernst-2019-molnetenhancer.pdf` + `.html`
- 面上项目正文 MolNetEnhancer（文献表 [38] 题录与软件原文不一致）

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：ClassyFire五层、2.25/6=.375不是鉴定置信；motif probability.1/overlap.3案例，cosine.6上游网络。
- 来源定位：Methods / chemical class consensus; marine bacterium example; Fig2–3。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/ernst-2019-molnetenhancer.xml`；SHA-256 `5a69896dd89a26f27fd7e5d4f98b0f7b532c62a5dee790be5eaa1f18a57b699d`（primary_article）。
- 仍缺：论文组件集成不代表本地所有输入注释链均可用；用户定义x无固定top5。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`molecular_networking_molnetenhancer`（`network_edges_csv`,`network_nodes_csv`,`annotation_csv`,`output_dir`,`annotation_col`,`id_mapping_csv`,`ms2lda_dir`,`spectra_motif_scores_csv`,`mass2motifs_csv`,`top_motifs_per_node`,`motif_overlap_threshold`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
