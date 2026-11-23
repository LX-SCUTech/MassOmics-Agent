---
name: rice-wine-age-gcms-2020
description: '流水线：黄酒（中国 绍兴）GC/MS 非靶向代谢组学用于年龄判别（0-15 年共 7 个年份）， 使用 HS-SPME-GC/MS 与
  SPE-GC/MS 双提取，XCMS-Online 在线平台（Un提取+匹配、Rt校正、 对齐）+ PLSR（年龄回归）判别 + METLIN/NIST 鉴定。当提到
  VOCs 代谢组、年龄判别、 GC/MS 非靶向、XCMS-Online、PLSR、SPME/SPE 双通道、黄酒/米酒陈化、香气标志物时触发。 来源文献 ID:
  rice_wine_age。

  '
metadata:
  source_type: application_paper
  method_relation: direct_method
  source_check: partial_si_checked_methods_pending
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: 10.1016/j.foodchem.2020.126900
  review_scope: 正确论文身份、官方PII附件局部逐内容核查；mmc1.xlsx SPME-GC-MS/SPE-GC-MS; mmc2.docx FigS1–S4；主文Methods/缺失设置仍待核
  source_locator: mmc1.xlsx SPME-GC-MS/SPE-GC-MS; mmc2.docx FigS1–S4
  aliases:
  - rice-wine-age-gcms-untargeted-2020
---

> 正确研究身份与官方SI限定表格/图注范围已核（mmc1.xlsx SPME-GC-MS/SPE-GC-MS; mmc2.docx FigS1–S4）；完整主文Methods及原导入GC-MS算法/数值仍未核，不构成自动执行参数证据。仅明确专家参考，generic_only与benchmark_blind排除。



# 流水线：黄酒 GC/MS 非靶向 + PLSR 年龄判别 —— 从原始 GC/MS 到年龄模型与标志物
## 当前来源覆盖

官方SI已取得，核查定位：mmc1.xlsx SPME-GC-MS/SPE-GC-MS; mmc2.docx FigS1–S4。身份核对：正确PII对应XLSX明确黄酒0–15Y七年龄、两个提取平台及feature/mzmed/rtmed/pvalue/mean/SD；RT表头无单位。mmc2图注为XCMS-Online年龄趋势。它们是结果表结构，不支持旧matchedFilter/obiwarp/PLSR参数及阈值。 仍缺：正确全文Methods及GC-MS采集/处理/统计完整方法仍缺；不重写GC流程。本卡source_check限定上述局部范围，不代表全文方法已核。


> 来源：Wang N, Chen S, Zhou Z. *Food Chem* 325(2020)126900. DOI:10.1016/j.foodchem.2020.126900
> 分析起点=仪器输出的原始质谱数据（Agilent .d），经 ChemStation 转 .netCDF 后进 XCMS-Online。


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 流程总览（从原始 GC-MS 数据到年龄判别）

```
[黄酒样品 34 个，7 个年份(0Y-15Y)]
→① 提取            (A) HS-SPME：2mL酒+8mL水+3g NaCl+IS 2-O;
                   (B) SPE(LiChrolut EN)：20mL酒→DCM洗脱浓缩0.2mL
→② 采集            SPME/SPE 分别 GC/MS（DB-FFAP，EI 70eV，SIM）
→③ 转换            ChemStation→.netCDF
→④ 预处理          XCMS-Online 多组任务（matchedFilter 峰检测、obiwarp Rt校正、对齐）
→⑤ 候选特征       统计学显著 p≤0.05 特征（SPME 392 / SPE 637）
→⑥ 建模            PLSR（年龄=Y）UNSCRAMBLER 9.7，全交叉验证 → VIP 95%CI 优化 → 157/164 候选
→⑦ 鉴定            METLIN/NIST05/98 谱库 + Chen et al. 以前鉴定
→⑧ 出图            得分图/载荷图/箱线图
```

## 全程工具链（步骤 → 工具 → 具体参数）

| # | 工具/软件 | 用途 | 具体参数 |
|---|-----------|------|----------|
| 1 | SH-自动顶空采样 | HS-SPME 提取 | 20mL 顶空；酒样 2mL + 8mL 水 + 3g NaCl + 10µL IS(2-OCTANOL 68.344 ppm) |
| 2 | LiChrolut EN（Merck 200mg/3mL） | SPE 富集 | 用 DCM 6mL+甲醇 6mL+水 6mL 活化，水洗 10mL，DCM 5mL 洗脱浓缩至 0.2mL |
| 3 | Agilent 6890GC+5973/5975MSD | 分离与检测 | DB-FFAP 柱；50℃(2min)→5℃/min→230℃(15min)；SIM 模式 EIV 70eV |
| 4 | ChemStation E.02.02.1431 | 数据导出 | 转 .netCDF |
| 5 | XCMS-Online v2.2.5 | 峰检测/校准/对齐/统计 | matchedFilter：step 0.1, fwhm 30, steps 2, mzDiff 0.5, snthresh 10, max 1000；Rt. correction: obi warp profStep 1；alignment: mzwid 0.25, minrac 0.5, bw 10；多组；Kruskal-Wallis |
| 6 | UNSCRAMBLER 9.7 | PLSR, 特征优化 | 全交叉验证；R²、RMSEP、Q²；不确定检验(VIP 95%CI) |
| 7 | METLIN | 鉴定 | 唯一 m/z–Rt 匹配 |
| 8 | NIST 05/98 | 结构确认 | 匹配度 % |
| 9 | XCMS-Online | 箱线图 | 图 S1-S4 |

## 步骤详解

### 步骤 A：样品与化学品
- 34 个样品，7 个年份（0Y,1Y,2Y,3Y,5Y,10Y,15Y），每年份 3-6 批
- 酒精度 14-20%（v/v），总糖 15-40 g/L

### 步骤 B：HS-SPME-GC/MS
- 2mL 酒样 + 8mL 水+3g NaCl + 10µL 2-辛基（IS 68.344 ppm），20mL 顶空瓶
- Agilent 6890GC + 5975MSD

### 步骤 C：SPE-GC/MS
- 20mL 酒样 + 20mL 饱和盐水 +50µL IS；LiChrolut-EN cartridge（200mg/3mL）
- 条件化：DCM 6mL、MeOH 6mL、水 6mL；上样后 10mL 水洗、空气干燥；DCM 5mL 洗脱；无水硫酸钠脱水；氮气浓缩至 0.2mL，-20°C 保存

### 步骤 D：GC-MS
- DB-FFAP column；oven 50°C(2min)→5°C/min→230°C(15min)
- SIM 模式，EI 70 eV

### 步骤 E：预处理（XCMS-Online 2.2.5）
- 原始 .netCDF 导入，GC/Single Quad（matchedFilter）参数如上
- **多组分析**（7 个年份），Rt 校正 obiwarp，对齐
- 验证：IS（2辛醇）原始特征与处理后特征比对确认可行

### 步骤 F：PLSR 优化 + 年龄判别
- X-变量：XCMS 输出 p≤0.04（总值 392=SPME、637=SPE）
- Y-变量：年龄
- UNSCRAMBLER 9.7：全交叉验证；评估 R²、RMSEP、Q²
- 筛选优化候选：VIP 95%CI 入选（157=SPME、164=SPE）
- 结果：7 个年龄被 PO 分 6 时间组（0、1-2、3、5、10、15Y）；Q² 0.979/0.984

### 步骤 G：鉴定 + 载荷图
- 用对齐矩阵 xlsx 建鉴定表；METLIN 库匹配；再用 NIST05/98 与已发表数据核对
- 检测 94 个 VOCs 作为年代标志物；4 个香草精关键标记（SPME表1、SPE表2）

## 出图清单

| # | 产出图 | 说明 | 工具 | 文献 |
|---|--------|------|------|------|
| 1 | 总离子流校准前后覆盖图 | Rt 校正质量验证 | XCMS-Online | Fig1a,b,c |
| 2 | PLSR 得分图（优化前后） | 年龄分组 | UNSCRAMBLER | 图2、3 |
| 3 | PLSR 载荷图（优化后） | 关键特征 + Q² 值 | UNSCRAMBLER | 图2b/3b |
| 4 | 箱线图 | 各 VOCs 在 7 年龄趋势（多轮） | XCMS-Online | S1-S4 |
| 5 | 鉴定表（94 个标记物） | 化合物名称/CAS/Rt/定量离子/p 值 | Excel/Word | 表1、2、3 |

## 关键注意事项

- 关键在 XCMS-Online 的 GC/Single Quad（matchedFilter）专属参数，不能套用 LC 默认值
- Rt 校正用 obiwarp；对齐带宽按论文 wzwid 0.25、bw ≥ 设置
- PLSR 候选先用 p≤0.05 再用 VIP 95% 置信区间优化（特征量减少 33–75%）
- 0–3Y vs 5–15Y 两组趋势差异显著（成熟香 vs 陈香）

## 参考

- 王 N, 陈 S, 周 Z. Food Chem. 2020;325:126900. DOI:10.1016/j.foodchem.2020.126900
- XCMS-Online：https://xcmsonline.scripps

## 本轮身份核查（不晋级为方法核查）

本卡已完成DOI/题名/作者/卷期与官方SI限定内容核对（mmc1.xlsx SPME-GC-MS/SPE-GC-MS; mmc2.docx FigS1–S4）。完整主文Methods、完整参数与软件版本仍缺，正文中的数值仍按 `pending_source` 处理，不能自动注入工具；GC-MS 专项流程本轮不重写。作者结果、VOC/代谢物数量与分组不作为新任务目标。

- 来源 DOI：`10.1016/j.foodchem.2020.126900`
- 具体Crossref/Europe PMC查询、HTTP状态与sha256：见 `temporary_script/paper_method_knowledge/continuation/application_review.json`。
- source_check=`partial_si_checked_methods_pending`; contract/reference/transfer=`unverified`。


## 第二轮：已取得SI的实际证据范围

2026-10-14合法取得正确PII下官方CDN附件并校验为有效DOCX/XLSX；来源字节hash和定位见 `temporary_script/paper_method_knowledge/round2/application_review.json`。

身份：正确PII对应XLSX明确黄酒0–15Y七年龄、两个提取平台及feature/mzmed/rtmed/pvalue/mean/SD；RT表头无单位。mmc2图注为XCMS-Online年龄趋势。它们是结果表结构，不支持旧matchedFilter/obiwarp/PLSR参数及阈值。

已核正文片段：正确PII对应XLSX明确黄酒0–15Y七年龄、两个提取平台及feature/mzmed/rtmed/pvalue/mean/SD；RT表头无单位。mmc2图注为XCMS-Online年龄趋势。它们是结果表结构，不支持旧matchedFilter/obiwarp/PLSR参数及阈值。

仍缺：正确全文Methods及GC-MS采集/处理/统计完整方法仍缺；不重写GC流程。以上为来源局部核查；参数不自动注入，author result不作为新任务目标。完整主文仍未读；SI已核内容与尚缺Methods明确分开，不批准完整论文方法。
