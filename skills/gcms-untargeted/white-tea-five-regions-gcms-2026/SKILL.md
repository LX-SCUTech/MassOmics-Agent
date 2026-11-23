---
name: white-tea-five-regions-gcms-2026
description: '流水线：白茶五个产区（福鼎/武夷山/政和/福安/景谷）HS-SPME-GC–MS 挥发性代谢组学（64 个VOC） 从原始质谱数据开始到含量计算（内标法）、rOAV
  阈值、差异显著挥发性(SDV)+产地/等级判别、与电子鼻 关联。与 white-tea-five-regions-lcms-2026（非挥发性部分）配套。当提到
  HS-SPME-GC-MS、挥发性 化合物定量、内标法、rOAV、香气化合物、产地判别、电子鼻、NIST 库鉴定时触发。来源文献 ID: S0308814626028463。

  '
metadata:
  source_type: application_paper
  method_relation: direct_method
  source_check: partial_si_checked_methods_pending
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: 10.1016/j.foodchem.2026.150686
  review_scope: 正确论文身份、官方PII附件局部逐内容核查；mmc1.docx SupplementaryMethods2.1; FigS1；主文Methods/缺失设置仍待核
  source_locator: mmc1.docx SupplementaryMethods2.1; FigS1
---

> 正确研究身份与官方SI限定表格/图注范围已核（mmc1.docx SupplementaryMethods2.1; FigS1）；完整主文Methods及原导入GC-MS算法/数值仍未核，不构成自动执行参数证据。仅明确专家参考，generic_only与benchmark_blind排除。



# 流水线：白茶五大产区 HS-SPME-GC–MS 挥发性代谢组学 —— 从原始质谱到含量与 rOAV 出图
## 当前来源覆盖

官方SI已取得，核查定位：mmc1.docx SupplementaryMethods2.1; FigS1。身份核对：SI2.1为FOX4000电子鼻六传感器与前处理，不是HS-SPME-GC-MS采集设置；FigS1只支持挥发差异比较图角色。原卡230/250°C矛盾仍需主文，不能拿电子鼻65°C代替GC-SPME温度。 仍缺：正确全文Methods及GC-MS采集/处理/统计完整方法仍缺；不重写GC流程。本卡source_check限定上述局部范围，不代表全文方法已核。


> 来源：Zhang Y-H, et al. *Food Chem* 525(2026)150686（白茶五大产区）。
> 分析起点=仪器输出的原始质谱数据；本篇专注**挥发性通路**（非挥发性见配套 skill）。


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 流程总览（从原始 GC-MS 数据直达含量与香气图）

```
[原始 GC-MS 数据 .d]
→① 内标加样          1.00 g 茶粉 + 10 µL 癸酸乙酯(IS 8.64 mg/L)
→② HS-SPME 提取       65µm PDMS/DVB 纤维，80°C 顶空 45 min，250°C 解析 5 min
→③ GC-MS 采集         7890B+5977A，HP-5MS，EI 70 eV 全扫
→④ 含量计算          Xi = Vs×Cs/M × Ii/Is
→⑤ 定性              NIST 谱库匹配
→⑥ 香气贡献          rOAV = 相对含量/水香气阈值
→⑦ 统计               PCA + PLS-DA(VIP) → SDV + 产地/等级判别 + 电子鼻关联
```

## 全程工具链（步骤 → 工具 → 具体参数）

| # | 工具/软件 | 用途 | 具体参数 |
|---|-----------|------|----------|
| 1 | Agilent 7890B GC | 色谱分离 | HP-5MS 30m×0.25mm×0.25µm |
| 2 | Agilent 5977A MSD | 质量检测 | EI 70 eV；全扫（对挥发性） |
| 3 | SPME 纤维 | 顶空富集 | PDMS/DVB 65µm（Supelco） |
| 4 | 内标（癸酸乙酯） | 定量校正 | 10 µL，8.64 mg/L |
| 5 | NIST 谱库 | 定性 | 谱库匹配 |
| 6 | 香气阈值表 | rOAV | van Gemert 2015（水中阈值） |
| 7 | SIMCA 14.1 | PCA/PLS-DA | VIP>1；FDR<0.05 |
| 8 | TBtools / Origin | 热图/柱状/维恩/火山图 | 默认 |
| 9 | Cytoscape 3.9.1 | 挥发性-电子鼻相关网络 | Pearson r>0.8 |
| 10 | 电子鼻 FOX 4000 | 香气电子传感 | 6 传感器（P40/1,P30/1,PA/2,T70/2,LY2/G,LYT/gCT） |

## 步骤详解

### 步骤 1-2：制样 + HS-SPME
- 1.00 g 磨细茶粉入顶空瓶，加 10 µL 癸酸乙酯（IS）
- 加 5 mL 沸水后立即密封，80°C 水浴
- 65µm PDMS/DVB 纤维暴露顶空 **45 min**；解析 **230°C / 5 min**

### 步骤 3：GC-MS 采集
- 柱：HP-5MS 30m×0.25mm×0.25µm
- 载气 He>99.999%，1.0 mL/min；进样口 250°C，splitless
- EI 70 eV
- 定性：NIST 谱库匹配

### 步骤 4：含量计算
```
Xi = Vs × Cs / M × Ii / Is
```
Xi 样品中挥发性组分含量（µg/g）；Vs IS 体积（µL）；Cs IS 浓度（mg/L）；M 样品质量（g）；Is、Ii 内标与组分峰面积

### 步骤 5：rOAV
- rOAV = 相对含量 ÷ 组分在水中的气味阈值（van Gemert, 2015）
- rOAV>1 判定为香气关键化合物

### 步骤 6：统计与判别
- PCA（产地/等级分离）；PLS-DA VIP>1 & FDR<0.05 筛 SDV
- 组内共享 SDV（YZ：苯乙醇、citral、苯甲醛、phytantriol、甲基庚二烯酮；MD：苯乙醇、phytantriol、α-松油醇）
- rOAV>1：苯乙醇、citral、苯甲醛在全部样品 rOAV>1
- 电子鼻响应 6 传感器雷达图与挥发性关联

## 出图清单

| # | 产出图 | 说明 | 工具 | 文献 |
|---|--------|------|------|------|
| 1 | 挥发性总量柱状图 | 各产区挥发性总量（FD>WY>ZH>FA>YN） | Origin | Fig.5C |
| 2 | 挥发性类别占比图 | 7 类（酯/杂环/酮/萜烯/醛/醇/其他） | Origin | Fig.5D/E |
| 3 | PCA 散点图 | 挥发性产地分离 | SIMCA | Fig.5A/B |
| 4 | 差异挥发性(SDV)火山图 | 组间差异筛选 | TBtools | Fig.S1A/B |
| 5 | rOAV 条形图 | 关键香气（rOAV>1） | Origin | Fig.5F |
| 6 | 电子鼻雷达图 | 6 传感器响应 | Origin | Fig.1C |
| 7 | 维恩图 | YZ/MD 共享 SDV 与特异性 SDV | TBtools | Fig.5G/Fig.S1C |

## 关键注意事项

- 定量用癸酸乙酯为 IS，但组分无标准品时只用相对量
- rOAV 依赖水中阈值，选用一致阈值表（van Gemert 2015）保证可比
- 挥发性定性与 NIST 谱库：无标品时报告"初步鉴定"
- 检测 64 个 VOC 分组：5 酯/3 杂环/9 酮/16 萜烯/14 醛/4 醇/13 其他

## 参考

- S. Zhang, et al. Food Chem 525 (2026) 150686. DOI:10.1016/j.foodchem.2026.150686
- van Gemert LJ. Compilations of Odour Threshold Values in Air, Water and Other Media (2015).
- 配套 skill：white-tea-five-regions-lcms-2026（非挥发性）。

## 本轮身份核查（不晋级为方法核查）

本卡已完成DOI/题名/作者/卷期与官方SI限定内容核对（mmc1.docx SupplementaryMethods2.1; FigS1）。完整主文Methods、完整参数与软件版本仍缺，正文中的数值仍按 `pending_source` 处理，不能自动注入工具；GC-MS 专项流程本轮不重写。作者结果、VOC/代谢物数量与分组不作为新任务目标。

- 来源 DOI：`10.1016/j.foodchem.2026.150686`
- 具体Crossref/Europe PMC查询、HTTP状态与sha256：见 `temporary_script/paper_method_knowledge/continuation/application_review.json`。
- source_check=`partial_si_checked_methods_pending`; contract/reference/transfer=`unverified`。


## 第二轮：已取得SI的实际证据范围

2026-10-14合法取得正确PII下官方CDN附件并校验为有效DOCX/XLSX；来源字节hash和定位见 `temporary_script/paper_method_knowledge/round2/application_review.json`。

身份：SI2.1为FOX4000电子鼻六传感器与前处理，不是HS-SPME-GC-MS采集设置；FigS1只支持挥发差异比较图角色。原卡230/250°C矛盾仍需主文，不能拿电子鼻65°C代替GC-SPME温度。

已核正文片段：SI2.1为FOX4000电子鼻六传感器与前处理，不是HS-SPME-GC-MS采集设置；FigS1只支持挥发差异比较图角色。原卡230/250°C矛盾仍需主文，不能拿电子鼻65°C代替GC-SPME温度。

仍缺：正确全文Methods及GC-MS采集/处理/统计完整方法仍缺；不重写GC流程。以上为来源局部核查；参数不自动注入，author result不作为新任务目标。完整主文仍未读；SI已核内容与尚缺Methods明确分开，不批准完整论文方法。
