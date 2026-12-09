---
name: shen-2019-metdna
description: >
  从 Shen 2019 MetDNA 论文提取的 MRN 递归注释、DP 阈值、RT/质量容差与 Grade。
  当提到 MetDNA、metabolic reaction network、seed metabolite、dot product、
  QSRR、Grade 1–4 时触发。参数只来自这一篇论文；缺的标 not_reported，
  禁止用网页端或 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41467-019-09550-x"
---

# MetDNA：代谢反应网络递归注释（2019）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`metdna`
> 版本（文中）：MetDNA（Metabolite annotation and Dysregulated Network Analysis）；文中未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Metabolic reaction network-based recursive metabolite annotation for untargeted metabolomics |
| 作者 | Shen X, Wang R, Xiong X, Yin Y, Cai Y, Ma Z, Liu N, Zhu Z-J |
| 期刊/年 | Nat Commun. 2019;10:1516 |
| DOI | 10.1038/s41467-019-09550-x |
| PMID / PMC | 30944337 / PMC6447530 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/metdna/10.1038_s41467-019-09550-x__shen-2019-metdna.pdf` |
| PDF 类型 | `publisher`（Nature Communications OA） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | MetDNA：用少量标准谱作 seed，在 KEGG 反应对网络上用实验 MS2 作 surrogate，递归注释邻接代谢物 |
| 本文实际做了什么 | 果蝇衰老等多样本；Sciex TripleTOF / Agilent QTOF / Thermo Orbitrap；DDA/DIA/targeted MS2 |
| 适用数据 | LC-MS 非靶标：MS1 峰表 + MS2（.msp 可跳过 MS1–MS2 配对） |
| 不适用范围 | 加合物全表在 SI Table 5，本地无 SI 则不抄名单；仓库 MCP 为受限未实现，不要把网页端默认当文献值 |

## 流程总览（本文）

```text
导入 MS1 峰表 + MS2
→ MS1–MS2 配对：m/z ±25 ppm、RT ±10 s；多谱取最强
→ 标准库注释 seed：modified DP，正向或反向 >0.8；再按理论 RT ±30% 过滤
→ 同位素（[M]–[M+4]）与加合物（HILIC/RP × 正/负，表在 SI Table 5）
→ seed 映射 MRN，取邻接反应对；surrogate MS2 + 预测 RT 注释邻居
→ 最大反应步数默认 3；无新 seed 则停
→ Grade 1–4 + 冗余去除
→ 可选：差异峰超几何通路（16 物种 KEGG）
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| MS1–MS2 配对 m/z | 配对 | ppm | **±25 ppm** | 峰与谱按 m/z、RT 配对 | literature_example |
| MS1–MS2 配对 RT | 配对 | s | **±10 s** | 同上 | literature_example |
| 多谱选择 | 配对 | — | 取 **最强** MS2；强度用 **top 10** 碎片离子之和 | 一对多时 | literature_example |
| 标准库 m/z 容差 | seed | ppm | **±25 ppm** | 与 in-house 库匹配 | literature_example |
| DP 加权（Eq. 1） | 谱相似 | — | **n=1, m=0**（强度^1 × (m/z)^0）；碎片强度缩放到最高峰=1 | modified DP | literature_example |
| DP 截断 | seed | — | 正向或反向 DP **> 0.8** 保留 | 通常 50–200 个标准库注释 | literature_example |
| seed 的理论 RT 过滤 | seed | 相对 | **±30%** | 过后再作为 round 0 seed | literature_example |
| 谱相似度量选择 | 方法 | — | 比较 DP / bonanza / HSS / GNPS 后选用 **DP** | 正文选择，不是 MCP | literature_example |
| 同位素峰数 | 同位素 | — | 原文写“four isotope peaks ([M] to [M+4])”；Rdisop；**文字数目与闭区间计数不一致**，不据此决定本地通道数 | 理论 m/z 与相对强度 | literature_example |
| 同位素 m/z / RT / 强度容差 | 同位素 | — | **±25 ppm、±3 s、±500%** | 强度容差故意放宽 | literature_example |
| 同位素权重 Wm/z, WRT, Wint | 同位素 | — | **0.45, 0.45, 0.1** | Scoreiso | literature_example |
| 加合物 m/z / RT | 加合物 | — | **±25 ppm、±3 s** | 加合物表在 SI Table 5 | literature_example |
| 加合物权重 Wm/z, WRT | 加合物 | — | **0.8, 0.2** | Scoreadduct | literature_example |
| 峰组 RT 窗 | Grade | s | **默认 3 s** | 同注释且同 RT 窗的单同位素/同位素/加合物 | literature_example |
| 邻居匹配 m/z / RT / MS2 | 递归 | — | **±25 ppm、±30%、DP 默认容差 0.5** | 理论 m/z + QSRR RT + surrogate MS2 | literature_example |
| 邻居权重 Wm/z, WRT, Wspec | 递归 | — | **0.25, 0.25, 0.5** | Scoreiden | literature_example |
| 最大反应步数 | MRN | 步 | **默认 3** | 一步没有再扩到两步，上限 3 | literature_example |
| Grade | 置信度 | — | **1**：峰组含标准库/seed；**2**：有同位素；**3**：有可靠加合物（如 [M+H]+/[M+Na]+/[M+NH4]+ 或负离子 [M−H]−/[M+Cl]−/[M+CH3COO]−）；**4**：其余 | 冗余去除优先丢掉 Grade 4 | literature_example |
| 输出候选 | 输出 | — | **top 5**、match score **> 0.4** | 与 XCMS-Online / SIRIUS 类工具类似 | literature_example |
| 加合物完整名单 | 加合物 | — | not_reported | “listed in Supplementary Table 5”，本地无 SI | not_reported |
| QSRR 模型超参 | RT 预测 | — | not_reported | 主文 PDF p12 明确 RF/346MD、68%/32% 划分、重复100次/top5/>50次与 ntree/mtry 按 MSE 选优；最终数值未列，见 Round3 | not_reported |
| 果蝇案例 P 截断 | 通路 | — | FDR 校正 **P < 0.01**；网页示例 Cutoff of P value **0.01** | 该实验，不是通用默认 | literature_example |
| 通路检验 | 通路 | — | **hypergeometric**；KEGG，**16** 个物种 | MetDNA 自带通路，不是仓库 mummichog | literature_example |

Python 实现函数 `metdna_annotation_impl` **只有** `input_dir` / `output_dir`（受限未实现）。上表全部是论文方法参数，不是 MCP 签名里的可调项。

## 模块与参数

### 1. Seed 注释

- 标准库 DP 正向或反向 >0.8，再 ±30% 理论 RT。
- 不要把“网页 Collision Energy=30、HILIC、Sciex TripleTOF”当成所有数据的默认；那是果蝇案例的 `data processing parameters`。

### 2. 递归邻居

- 反应步数与谱相似衰减：正文 DP>0.5 的反应对比例随步数下降（1 步 55.3% → 5 步 8.0%），因此默认最多 3 步。
- 邻居 MS2 容差 0.5 与 seed 的 DP>0.8 **不是**同一个阈值。

## 使用边界

- 表中数字属于该文 LC-MS 平台与果蝇等案例。
- 正/负离子、HILIC/RP 加合物表不同，SI 本地没有就不要补名单。
- **不要把仓库未实现工具的占位默认、或 MetDNA 网页表单默认写进上表，除非正文写了。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`metdna_annotation`（`metdna_annotation_impl`，受限未实现）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 全文方法参数 | MCP **无**对应超参（仅目录） |
| 输入 MS1 峰表 + MS2 | `input_dir` |
| 输出注释 | `output_dir` |

## 参考

- DOI: 10.1038/s41467-019-09550-x
- 本地：`pdf/metdna/10.1038_s41467-019-09550-x__shen-2019-metdna.pdf`
- 面上项目文献 [39]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：25ppm/10s配谱、top10强度、DP n1m0>.8、RT30%、iso25ppm/3s/500%与权重、反应3步、top5>.4；MCP仅IO受限。
- 来源定位：Methods / data input, seed/neighbor annotation, isotope/adduct scoring, ranking。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/shen-2019-metdna.xml`；SHA-256 `8dc9933da3f3edbfaeff8d601a6a8b3b0da64b84091768b93d46e38909db7b0a`（primary_article）。
- 仍缺：SI Table5完整加合物名单仍缺；Round3已核主文 p12 QSRR 完整步骤，最终 ntree/mtry 与 KNN k 未报告；当前MCP不能执行上述数值步骤。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`metdna_annotation`（`input_dir`,`output_dir`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。

## Round3 用户原文逐项核查（2026-10-14）

逐项定位与决策：p10输入为MS1.csv（m/z、RT）及MS2.mgf/.msp，ProteoWizard3.0.6150；MS-DIAL导出的msp可跳过配谱。配谱±25ppm/±10s，多谱以top10碎片强度和取最强。标准库DP强度归一最高峰1，n=1/m=0，正向或反向>0.8，再理论RT±30%。p10–11同位素Rdisop：原文four与[M]–[M+4]计数冲突，容差25ppm/3s/500%，权重.45/.45/.1；加合物25ppm/3s权重.8/.2，完整名单只在SI5；不执行in-source fragment注释。p11邻居匹配25ppm/RT30%/谱容差.5，权重.25/.25/.5；比较前先移除高于较小前体m/z的碎片。一步无候选再查两步，上限3，无新seed停止。

p11 Grade1为seed/库，Grade2须不是1且含同位素，Grade3须不是1/2且可靠加合物，其余4；这是MetDNA级别而非MSI等级。3s峰组；一个代谢物多峰组去Grade4，但若全Grade4则保留；一个峰多候选取最佳Grade并迭代直到不变。p10输出top5且score>0.4。p11通路超几何P<.05/16物种与p8果蝇差异FDR<.01分开；通路量化Pareto缩放、峰组取最强、同代谢物多峰取最高Scoreiden，平均代谢物强度形成通路值。输出Pathway.enrichment.analysis、Quantitative.pathway.metabolite.result及Quantitative.pathway.result。

p11–12 QSRR步骤已实质核查：rcdk/SMILES提346描述符；种子每峰取最高DP、同代谢物取最强并可靠加合物；删除>50%缺失描述符、KNN补缺（k未知）、删除常量。randomForest约68%训练/32%测试，重复100次各取top5，保留出现>50次；HILIC8描述符、RP5描述符，ntree/mtry网格按最小MSE选优但网格/最终数未报告。换LC条件须重建模型。p12库标准TripleTOF每标准至少11谱，DP>.7聚类共识，CE10/20/30/40及35±15eV；这是采集/库设置，不是MCP参数。KEGG/RPAIR下载2017-03-07、KEGGREST/igraph属于资源身份，MRN大小不作新任务目标。MCP仅input_dir/output_dir且抛出受限库未实现，不能执行这些参数。

本轮来源：/data3/luxiang/Documents/Papers/MetDNA.pdf；DOI 10.1038/s41467-019-09550-x；14页；出版主文14页含Methods，非SI。 SHA-256 ca31f1dbb925f25687eb08b2631d8d1fbfc03acce2ccde0428d0363d07cdd9cf。核查定位：p10 输入/seed/配谱/同位素Eq1–5；p11 加合物Eq6、邻居Eq7–8、Grade/冗余与通路；p12 QSRR与标准库；p8 果蝇FDR.01。剩余：SI Table5完整加合物列表未提供；最终ntree/mtry、网格范围和KNN k未报告；同位素four与[M]到[M+4]计数不一致；当前MCP受限未实现。 reference_execution/transfer_evaluation保持unverified；不代表SI全量批准。
