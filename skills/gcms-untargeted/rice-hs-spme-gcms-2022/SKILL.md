---
name: rice-hs-spme-gcms-2022
description: '流水线：GC-MS 非靶向（HS-SPME 顶空萃取）从原始质谱数据(.lcd/.qgd)开始的全流程—— ABF 转换→MS-DIAL
  峰处理→归一化→OPLS-DA 判别→三方法鉴定→出图。当提到挥发性代谢物、 VOC、HS-SPME/GC-MS、DB-WAX、ABF Converter、MS-DIAL、NIST、RI、MetaboAnalyst、
  OPLS-DA、产地/等级判别、风味标志物、得分图/S-plot/VIP 火山图出图标准流程时触发。 来源文献 ID: rice_hs_spme_gcms_2022。

  '
metadata:
  source_type: application_paper
  method_relation: direct_method
  source_check: partial_si_checked_methods_pending
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: 10.1016/j.foodchem.2022.132701
  review_scope: 正确论文身份、官方PII附件局部逐内容核查；mmc1.docx title/authors; TablesS1–S4; ancillary
    peroxide method；主文Methods/缺失设置仍待核
  source_locator: mmc1.docx title/authors; TablesS1–S4; ancillary peroxide method
---

> 正确研究身份与官方SI限定表格/图注范围已核（mmc1.docx title/authors; TablesS1–S4; ancillary peroxide method）；完整主文Methods及原导入GC-MS算法/数值仍未核，不构成自动执行参数证据。仅明确专家参考，generic_only与benchmark_blind排除。



# 流水线：GC-MS 非靶向（VOC，HS-SPME）—— 从原始质谱数据到出图
## 当前来源覆盖

官方SI已取得，核查定位：mmc1.docx title/authors; TablesS1–S4; ancillary peroxide method。身份核对：附件题名/作者完整与目标一致。S1样本品种、S2挥发标准、S3/S4 raw/cooked化合物表；唯一附加Methods是油脂过氧化值UV测定，不是GC-MS提峰方法。不能用其溶剂/单位给GC参数背书。 仍缺：正确全文Methods及GC-MS采集/处理/统计完整方法仍缺；不重写GC流程。本卡source_check限定上述局部范围，不代表全文方法已核。


> 来源：Zhao Q, et al. *Food Chem* 385(2022)132701. DOI:10.1016/j.foodchem.2022.132701
> 本文以米饭产地区分（生米/熟米）为例；方法部分对任何含挥发性组分样品均可复用，
> **分析起点 = 仪器输出的原始质谱数据文件**。


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 流程总览（从原始质谱数据直达出图）

```
[原始数据 .qgd/.lcd]
→① 软件导出        GC-MS PostRun          → .mzXML
→② 格式转换         ABF Converter          → .abf
→③ 峰处理           MS-DIAL 峰提取/基线过滤/对齐/去卷积/RI计算      → feature表(RT/RI/面积/相似度)
→④ 预处理           log 变换 + Pareto 缩放 → 预处理矩阵
→⑤ 统计建模         OPLS-DA (LOO-CV)      → 得分图/S-plot/VIP
→⑥ 差异筛选         ANOVA + BH-FDR        → 差异特征(标志物)
→⑦ 化合物定性       NIST14 + RI 比对 + 标准品 → 鉴定结果
→⑧ 出图             MetaboAnalyst 4.0 + SI 图件
```

## 全程工具链（步骤 → 工具 → 具体参数）

| # | 工具/软件 | 用途 | 具体参数 |
|---|-----------|------|----------|
| 1 | 岛津 GC-MS PostRun | 厂商私有格式→开放格式 | 输出 `.mzXML` |
| 2 | ABF Converter（Reifycs） | .mzXML→.abf（MS-DIAL 可读） | 默认参数 |
| 3 | MS-DIAL（RIKEN） | 峰提取/基线校准/峰对齐/去卷积/RI/库匹配 | 见 Misra et al.(2020)：峰宽、S/N、对齐带宽按该文献 |
| 4 | MetaboAnalyst 4.0 | 归一化，PCA/OPLS-DA，ANOVA，S-plot，箱线图 | log 变换 + Pareto 缩放；OPLS-DA 留一法交叉验证（LOO-CV） |
| 5 | NIST 14 | EI 谱匹配 + 定性 | 相似度 ≥ 80% 保留 |
| 6 | 手动比对 | RI 文献核对 + 标准品 | 与 Tables SI 标准的 Rt/RI 匹配 |

## 步骤详解

### 步骤 A：仪器采集（原始数据）
| 参数 | 值 |
|------|-----|
| 仪器 | Shimadzu QP2010 Ultra |
| 色谱柱 | DB-WAX 60 m × 320 µm × 0.25 µm |
| 载气/流速 | He 99.999% / 1.8 mL/min |
| 柱箱 | 50°C(2min)→5°C/min→230°C(5min) |
| 温度(进样口/传输/离子源) | 250/240/200 °C |
| 电离 | EI 70 eV，全扫 m/z 33–400 |
| QC | 每 10 个样品 1 空白 + 1 QC（香型茉莉花大米） |
| RI | n-烷烃 C7–C30 同条件测定 |
- 产出：每个样品一份原始数据文件（`.qgd`/`.lcd`）

### 步骤 2：原始→.mzXML（PostRun）
- 工具：Shimadzu GC-MS PostRun
- 作用：把厂商私有原始格式导出为标准 `.mzXML` 供下游

### 步骤 3：.mzXML→.abf
- 工具：[ABF Converter](https://www.reifycs.com/AbfConverter/index.html)
- 产物：`.abf`（MS-DIAL 高速读取格式）

### 步骤 4：MS-DIAL 峰处理
- 输入：.abf
- 功能：峰提取(peak detection)、基线滤波/校准、峰对齐(alignment)、去卷积(deconvolution)、RI 计算（n-烷烃）、NIST 库匹配
- 参数：按 **Misra et al. (2020)** 文献值
- 输出：特征表（RT、RI、峰面积、RI 匹配度、EI 相似度）
- 质量门：RI 相似度或 EI 相似度 **<80%** 剔除；未知物不纳入

### 步骤 5：归一化 + 统计学模型
- 预处理：**log 变换 + Pareto 缩放**
- 判别：OPLS-DA，**两两成对**（南vs北、南vs东北、北vs东北），**LOO-CV**
- 模型有效性：Q²>0.5 为有效；报告 R²Y/Q²Y
- 差异标志：S-plot 结合 ANOVA（P 值、BH-FDR 校正）
- 出图：OPLS-DA 得分图、S-plot、VIP 排名、箱线图（MetaboAnalyst 导出）

### 步骤 6：化合物鉴定（三级确认）
| 级别 | 方法 | 判据 |
|------|------|------|
| 1 确定 | 标准品保留时间+EI 谱 | Rt 一致 |
| 2 二级 | NIST14 库检索 | 相似度>80% |
| 3 推测 | 文献 RI 比对 | 同极性柱，RI 接近 |

### 步骤 7：出图和结果
见下方「出图清单」

## 出图清单（每一步产出哪些图）

| # | 产出图 | 说明 | 工具 | 文献图 |
|---|--------|------|------|--------|
| 1 | OPLS-DA 得分图 | 两两分组显示几何分离、标记 R²Y/Q² | MetaboAnalyst 4.0 | Fig.1 A–C / G–I |
| 2 | S-plot | 高分高相关变量（标志候选） | MetaboAnalyst | Fig.1 D–F / J–L |
| 3 | 标志物箱线图 | 各标志物在 3 地区分布 | MetaboAnalyst（旋转） | Fig.2 / 3 |
| 4 | 代谢网络图 | 判别标志物所属通路（LOX/萜/苯丙素/Trp-吲哚） | 手工整理 | Fig.4 |
| 5 | 判别标志物表 | 化合物/Rt/RI/RIref/P值/FDR | Excel/表格 | Table 1/2 |

## 关键注意事项

- 内标 TMP 用来计算相对峰面积（内标归一化在 MS-DIAL 阶段完成）
- 模型有效需 Q²>0.5，否则重新预处理
- 判定质量门的阈值是 <80% 相似度（RI/EI），低于此不可靠
- NIST14 库版本若更高（如 NIST17/20）替换不影响流程

## 参考

- Zhao Q, et al. Food Chem. 2022;385:132701.
- Misra et al. 2020（MS-DIAL 参数）；Misra DW 等用同一参数完成众多 GC-MS 代谢组学。

## 本轮身份核查（不晋级为方法核查）

本卡已完成DOI/题名/作者/卷期与官方SI限定内容核对（mmc1.docx title/authors; TablesS1–S4; ancillary peroxide method）。完整主文Methods、完整参数与软件版本仍缺，正文中的数值仍按 `pending_source` 处理，不能自动注入工具；GC-MS 专项流程本轮不重写。作者结果、VOC/代谢物数量与分组不作为新任务目标。

- 来源 DOI：`10.1016/j.foodchem.2022.132701`
- 具体Crossref/Europe PMC查询、HTTP状态与sha256：见 `temporary_script/paper_method_knowledge/continuation/application_review.json`。
- source_check=`partial_si_checked_methods_pending`; contract/reference/transfer=`unverified`。


## 第二轮：已取得SI的实际证据范围

2026-10-14合法取得正确PII下官方CDN附件并校验为有效DOCX/XLSX；来源字节hash和定位见 `temporary_script/paper_method_knowledge/round2/application_review.json`。

身份：附件题名/作者完整与目标一致。S1样本品种、S2挥发标准、S3/S4 raw/cooked化合物表；唯一附加Methods是油脂过氧化值UV测定，不是GC-MS提峰方法。不能用其溶剂/单位给GC参数背书。

已核正文片段：附件题名/作者完整与目标一致。S1样本品种、S2挥发标准、S3/S4 raw/cooked化合物表；唯一附加Methods是油脂过氧化值UV测定，不是GC-MS提峰方法。不能用其溶剂/单位给GC参数背书。

仍缺：正确全文Methods及GC-MS采集/处理/统计完整方法仍缺；不重写GC流程。以上为来源局部核查；参数不自动注入，author result不作为新任务目标。完整主文仍未读；SI已核内容与尚缺Methods明确分开，不批准完整论文方法。
