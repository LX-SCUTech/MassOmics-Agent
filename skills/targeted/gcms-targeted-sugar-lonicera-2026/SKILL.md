---
name: gcms-targeted-sugar-lonicera-2026
description: 蓝靛果氮肥与糖代谢靶向研究参考：正确论文身份及摘要已核；GC-MS/SIM/衍生化平台未证实。仅明确引用该研究的expert任务可查看；原导入GC-MS流程仅作未审核记录，不构成平台或方法证据。
metadata:
  source_type: application_paper
  method_relation: direct_method
  source_check: partial_si_checked_platform_and_methods_pending
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: 10.1016/j.foodchem.2025.147759
  review_scope: 正确论文身份、官方PII附件局部逐内容核查；mmc1.docx FigS1; mmc2.xlsx TableS1; mmc3.xlsx；主文Methods/缺失设置仍待核
  source_locator: mmc1.docx FigS1; mmc2.xlsx TableS1; mmc3.xlsx
---

> 正确蓝靛果靶向研究身份、官方SI的qRT-PCR/WGCNA范围已核；这些附件仍未证明GC-MS/SIM/衍生化。下方原导入GC-MS流程只作未审核记录，不构成平台/方法/参数证据。仅明确专家参考，generic_only与benchmark_blind排除。



# 流水线：GC-MS 靶向代谢组学（衍生化 + SIM 定量）—— 从原始质谱数据到定量表与图
## 当前来源覆盖

官方SI已取得，核查定位：mmc1.docx FigS1; mmc2.xlsx TableS1; mmc3.xlsx。身份核对：附件正文FigS1 qRT-PCR验证PEPCK/FBA3，mmc2为WGCNA糖相关基因表，不证明GC-MS/SIM。仅正确PII+糖研究内容交叉匹配，无完整题名页。平台仍unverified，不能由靶向这个词推断GC。 仍缺：正确全文Methods及GC-MS采集/处理/统计完整方法仍缺；不重写GC流程。本卡source_check限定上述局部范围，不代表全文方法已核。


> 来源：Guo L, et al. *Food Chem* 502(2026)147759. DOI:10.1016/j.foodchem.2025.147759
> 以蓝靛果糖代谢为例；分析起点 = 仪器输出的原始质谱数据（Agilent 8890-5977B .d 文件）。


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 流程总览（从原始质谱数据直达定量与出图）

```
[样品提取液]
→① 衍生化          甲氧胺(oxime) + BSTFA(TMS)  → 可挥发衍生物
→② 仪器采集        Agilent 8890-5977B SIM 模式 → 原始 .d
→③ 峰积分          MassHunter / 开源工具        → 峰面积表
→④ 定量            外标标曲 + 内标校正           → 浓度/相对含量表
→⑤ 统计分析        ANOVA / PCA / 热图           → 显著性 + 图件
```

## 全程工具链（步骤 → 工具 → 具体参数）

| # | 工具/软件 | 用途 | 具体参数 |
|---|-----------|------|----------|
| 1 | Mixer Mill（玛瑙珠） | 冻干样品研磨 | 30 Hz / 1.5 min |
| 2 | 手动/离心机 | 溶剂提取 | MeOH:IPA:H₂O=3:3:2；涡旋3min/超声30min/离心12k rpm 3min 4°C |
| 3 | 水浴/烘箱 | 衍生化 | ①甲氧胺盐酸盐(15 mg/mL 溶于吡啶) 37°C 2h；②BSTFA 涡旋 37°C 30min |
| 4 | Agilent 8890 GC + 5977B MSD | SIM 靶向采集 | DB-5MS 30m×0.25mm×0.25µm；He 1 mL/min；分流比5:1；SIM 模式 |
| 5 | MassHunter（或开源） | 峰积分 | 每 target 一个SIM特征离子 |
| 6 | 标曲（CNW/IsoReag/TCI 标准品） | 定量 | 外标多浓度 + 内标校正（D-[2H6]核糖/阿多醇） |

## 步骤详解

### 步骤 1-2：冻干研磨与提取
- 冻干 30Hz/1.5min；取 20 mg + 500 µL MeOH:IPA:H₂O(3:3:2)
- 涡旋3min→超声30min→离心12000 rpm/3min/4°C
- 上清 50 µL + 内标 20 µL（D-[2H6]核糖+阿多醇，10 mg/mL 母液稀释至 1 mg/mL 使用）

### 步骤 3：衍生化（由原始极性代谢物→挥发性衍生物）
| 步骤 | 试剂 | 条件 |
|------|------|------|
| 一(Oximation) | 甲氧胺盐酸盐 15 mg/mL（溶于吡啶） | 37°C / 2 h |
| 二(Silylation) | BSTFA | 涡旋，37°C / 30 min |

### 步骤 4：GC-MS 采集（原始数据输出）
| 参数 | 值 |
|------|-----|
| 仪器 | Agilent 8890 GC + 5977B MSD |
| 柱 | DB-5 30 m×0.25 mm×0.25 µm |
| 载气/流速 | He 1 mL/min 恒流 |
| 进样 | 1 µL，分流比 5:1 |
| 柱温程序 | 160°C(1min)→6°C/min→200°C→10°C/min→270°C→5°C/min→300°C→20°C/min→320°C(hold 5.5min) |
| 采集模式 | **SIM**（每个目标一个特征离子） |
- 产出：原始 .d 文件

### 步骤 5-7：积分、定量、统计
- 峰积分：MassHunter 自动/手动；SIM 离子峰面积
- 定量：外标标准曲线 + 内标校正（D-核糖/阿多醇）→ 浓度表
- 统计（若做多组）/多因素 ANOVA；PCA / 热图（含多阶段图）

## 出图清单

| # | 产出图 | 说明 | 工具 |
|---|--------|------|------|
| 1 | 定量结果表 | 各糖含量（µg/g 或相对） | Excel/Table |
| 2 | PCA 得分图 | 处理间分离 | R（stats）|
| 3 | 热图 | 各糖在 处理×阶段 的聚类 | R heatmap |
| 4 | 箱线/柱状 | 关键糖含量差异显著性 | R ggplot/SPSS |
| 5 | 通路/网络（可选） | 糖代谢整合 | Cytoscape/KEGG 画布 |

## 关键注意事项

- 衍生化须无水：水分会水解 TMS；室温放久重衍生
- SIM 目标离子须避开内标（D 标记使偏移），保证特异性
- 内标与目标物化学类似物/极性类似时校正效果最好
- 同一机制（GC-MS 靶向 vs LC-MS/MS MRM）不同平台参数不同，定量可互换、前处理不同

## 参考

- Guo L, et al. Food Chem. 2026;502:147759.
- GC-MS 糖/衍生化谱库：GOLM、NIST TMS 谱集。

## 本轮身份核查（不晋级为方法核查）

本卡已完成DOI/题名/作者/卷期与官方SI限定内容核对（mmc1.docx FigS1; mmc2.xlsx TableS1; mmc3.xlsx）。完整主文Methods、完整参数与软件版本仍缺，正文中的数值仍按 `pending_source` 处理，不能自动注入工具；GC-MS 专项流程本轮不重写。作者结果、VOC/代谢物数量与分组不作为新任务目标。

- 来源 DOI：`10.1016/j.foodchem.2025.147759`
- 具体Crossref/Europe PMC查询、HTTP状态与sha256：见 `temporary_script/paper_method_knowledge/continuation/application_review.json`。
- source_check=`partial_si_checked_platform_and_methods_pending`; contract/reference/transfer=`unverified`。

身份纠正：旧DOI年份2026在Crossref/DOI resolver返回404；正确DOI年份2025，正式Food Chemistry502(2026)147759，题名Responses of sugar metabolism to nitrogen fertilization in Lonicera caerulea: insights from integrated targeted metabolomics, transcriptomics, and molecular docking。正确论文仅身份/摘要可达；不得从2025/2026年份推断附件或参数。

平台缺口：正确目标摘要仅写targeted metabolomics，未明确GC-MS/SIM/衍生化。GC-MS平台仍未核实，不能将原卡平台声明当作已核事实；需正确Methods或SI证明。


## 第二轮：已取得SI的实际证据范围

2026-10-14合法取得正确PII下官方CDN附件并校验为有效DOCX/XLSX；来源字节hash和定位见 `temporary_script/paper_method_knowledge/round2/application_review.json`。

身份：附件正文FigS1 qRT-PCR验证PEPCK/FBA3，mmc2为WGCNA糖相关基因表，不证明GC-MS/SIM。仅正确PII+糖研究内容交叉匹配，无完整题名页。平台仍unverified，不能由靶向这个词推断GC。

已核正文片段：附件正文FigS1 qRT-PCR验证PEPCK/FBA3，mmc2为WGCNA糖相关基因表，不证明GC-MS/SIM。仅正确PII+糖研究内容交叉匹配，无完整题名页。平台仍unverified，不能由靶向这个词推断GC。

仍缺：正确全文Methods及GC-MS采集/处理/统计完整方法仍缺；不重写GC流程。以上为来源局部核查；参数不自动注入，author result不作为新任务目标。完整主文仍未读；SI已核内容与尚缺Methods明确分开，不批准完整论文方法。
