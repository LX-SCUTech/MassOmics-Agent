---
name: wuyi-rock-tea-gcms-2026
description: '流水线：武夷岩茶（水仙）晴天 vs 雨后闷工 7 个加工阶段的 GC-MS 非靶向挥发性代谢组学 （HS-SPME + 7890-5977B
  + DB-Wax，ChromaTOF 去卷积），含 ROAV 香气活性值计算与 OPLS-DA/VIP 差异筛选、热图。配合 lcms 分平台 skill。当提到武夷岩茶/乌龙茶加工、雨天鲜叶相比、
  GC-MS 挥发性非靶向、HS-SPME、ROAV、NIST 库、保留指数（RI）、OPLS-DA、香气前体代谢通路时触发。 来源文献 ID: wuyi_rock_tea。

  '
metadata:
  source_type: application_paper
  method_relation: direct_method
  source_check: partial_si_checked_methods_pending
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: 10.1016/j.foodchem.2026.150150
  review_scope: 正确论文身份、官方PII附件局部逐内容核查；mmc1.docx TablesS1–S4; Vocs_mapping_with_RI_value;
    OPLS metrics；主文Methods/缺失设置仍待核
  source_locator: mmc1.docx TablesS1–S4; Vocs_mapping_with_RI_value; OPLS metrics
  aliases:
  - wuyi-rock-tea-gcms-untargeted-2026
---

> 正确研究身份与官方SI限定表格/图注范围已核（mmc1.docx TablesS1–S4; Vocs_mapping_with_RI_value; OPLS metrics）；完整主文Methods及原导入GC-MS算法/数值仍未核，不构成自动执行参数证据。仅明确专家参考，generic_only与benchmark_blind排除。



# 流水线：武夷岩茶 GC-MS 挥发性非靶向（晴vs雨）—— 从原始 GC-MS 到 ROAV 与差异出图
## 当前来源覆盖

官方SI已取得，核查定位：mmc1.docx TablesS1–S4; Vocs_mapping_with_RI_value; OPLS metrics。身份核对：S2终茶795差异VOC为作者该表结果，不是预设目标。S4ROAV表30行含表头，即29条；RI校准表C9–C23且RT明确min，适用于GC表不能移给LC对齐。SI只有结果/校准位置，未给ChromaTOF去卷积/匹配算法或ROAV完整定义。 仍缺：正确全文Methods及GC-MS采集/处理/统计完整方法仍缺；不重写GC流程。本卡source_check限定上述局部范围，不代表全文方法已核。


> 来源：Huang J-F, et al. *Food Chem* 523(2026)150150. DOI:10.1016/j.foodchem.2026.150150
> 分析起点=仪器输出的原始质谱数据（Agilent 7890B+5977B .d）。


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 流程总览（从原始 GC-MS 到香气关键物）

```
[晴雨两组鲜叶 → 按工艺7个阶段取样（鲜/萎/摇一/摇二/杀青/揉捻/干燥）]
→① HS-SPME        500mg + 10µL 2-辛醇(IS 10 mg/mL)；预加热60°C 15min,孵育30min,解析250°C 4min
→② 采集            7890B+5977B, DB-Wax 30m; He 1mL/min; EI70eV
→③ 预处理          ChromaTOF 去卷积/校准/对齐/NIST 匹配
→④ 定性确认        RI（C9-C23 正构烷烃）
→⑤ 相对定量       峰面积归一化 + IQR 异常 + 缺失填补
→⑥ 统计            t检验(BH)+ (OPLS-DA) VIP>1, Q<0.05 → 差异VOC(795)
→⑦ ROAV           关键香气 RSVA≥1（29 个关键味活性物）
→⑧ 通路过          脂质氧化(己醛)等
```

## 全程工具链（步骤 → 工具 → 具体参数）

| # | 工具/软件 | 用途 | 具体参数 |
|---|-----------|------|----------|
| 1 | SPME 手柄/自动 PAL rail | 顶空提取 | 预加热60°C 15min、孵育60°C 30min、解析250°C 4min |
| 2 | Agilent 7890B GC+5977B | 分离 | DB-Wax 30m×0.25mm×0.25µm；He 1mL/min；splitless |
| 3 | 质量检测 | FN：3000| 温度（进样/传输/离子源/四级杆）250/250/230/150 °C；m/z 20-400；scan delay 2.37min；EI 70eV |
| 4 | ChromaTOF v4.3x (雷克) | 峰检测/去卷积/积分/对齐/NIST 匹配 | 匹配度 200-1000 |
| 5 | n-烷烃 C9-C23 | RI 计算 | 用于 RI 比对识别确认 |
| 6 | R 包 + OPLS-DA | 统计 | VIP>1；BH-FDR Q<0.05；置换检验 200次 |
| 7 | TBtools/GraphPad Prism 8 | 热图 / 柱状图 | 默认 |
| 8 | SIMCA 14.0 | PCA | 自动单位方差 |
| 9 | BFU 香味数据库 | 阈值 | ROAV 计算阈值来源 |

## 步骤详解

### 步骤 1：样品采集
- 单一批水仙鲜叶，分成晴叶与雨叶两批，同一天采收（雨叶人工降雨 3h 后）
- 工艺阶段：鲜叶→萎凋（雨 2.5h vs 晴 1.5h）→作青（第3摇）→氧化结束→杀青→揉捻→干燥（7 阶段）
- 每阶段 3 次空间重采样（技术重复，各取200g）；立即液氮速冻后 -80°C 保存

### 步骤 2：GC-MS 采集
- 500 mg 样品入 20mL 顶空瓶，加 10 µL 2-辛醇（IS）
- HS-SPME：预加热 60°C 15min，孵育 60°C 30min，解析 250°C 4min
- DB-Wax 30m；初始 40°C(4min)→5°C/min→245°C(5min)；进样口 250°C
- EI 70eV，全扫 m/z 20–400

### 步骤 3：峰处理（去爆破）
- ChromaTOF 谱库（LECO）：提取、基线校正、去卷积、积分、对齐
- 筛选（ARTS识别符合 200–1000 谱拟合（NIST）+ RI 差值小）

### 步骤 4：定量（相对丰度）
- 数据预清理：IQR 异常、缺失过滤、缺失值插补、面积归一化

### 步骤 5：统计差异（晴天 vs 阴雨 finished tea）
- 单变量 t 检验 + BH 校正；OPLS-DA（置换 test 200 次验证）
- 差异 VOC：**VIP>1 & Q<0.05** → 干茶对比共 795 差异（其中 241 个共有）
- 阴雨天(yhg)显著增加的化合物：tropinone、m-cresyl acetate、乙基吡嗪、(E,E)-2,4-庚二烯醛（脂质过氧化标志）

### 步骤 6：ROAV 计算（关键香气）
```
ROAV_A = (C%A/C%stan) × (Tstan/TA) × ROAV_stan
```
- 定义最显著组分 ROI=100；纤维阈值用 BFU 数据库
- **ROAV≥1** 为关键味活性物（提取 29个：松烯/萜、醇、醛等）
- ROAV 0.1–1 为协同调味物

### 步骤 7：出图
见「出图清单」

## 出图清单

| # | 产出图 | 说明 | 工具 | 文献 |
|---|--------|------|------|------|
| 1 | PCA 散点图 | 360区分 | SIMCA | Fig4A |
| 2 | PLS-DA/OPLS-DA 得分 | 两个处理分离 | SIMCA | Fig4B/C |
| 3 | OPLS-DA 置换检验 | 模型稳定性（200 次） | 自定义 | Fig4C |
| 4 | 火山图 | 差异 VOC | OPLS/R | Fig4D |
| 5 | Z-score + 层次聚类 | 差异唁（表层图）分离 | TBtools | Fig5A/B |
| 6 | 柱状图 | 风味剖面/阶段变化 | GraphPad | Fig3B |
| 7 | ROAV 数据表 | 29 个关键活性物 | 表格 | TableS4 |

## 关键注意事项

- ChromaTOC 峰匹配：至少 RI（烷基校准）+ NIST 相似度两个标准都过
- 数据需做相对格局（2-辛醇内标）再比较；ROAV 需用统一阈值源
- 置换 200 次检验用于确认 OPLS-DA 无过拟合
- 明/雨阶段同器：雨叶萎凋时间延长至 2.5h 才能到相同含水量

## 参考

- Huang J-F, et al. Food Chem 2026;523:150150. DOI:10.1016/j.foodchem.2026.150150
- 配套 skill：wuyang-rock-tea-lcms-2026（非挥发性）。

## 本轮身份核查（不晋级为方法核查）

本卡已完成DOI/题名/作者/卷期与官方SI限定内容核对（mmc1.docx TablesS1–S4; Vocs_mapping_with_RI_value; OPLS metrics）。完整主文Methods、完整参数与软件版本仍缺，正文中的数值仍按 `pending_source` 处理，不能自动注入工具；GC-MS 专项流程本轮不重写。作者结果、VOC/代谢物数量与分组不作为新任务目标。

- 来源 DOI：`10.1016/j.foodchem.2026.150150`
- 具体Crossref/Europe PMC查询、HTTP状态与sha256：见 `temporary_script/paper_method_knowledge/continuation/application_review.json`。
- source_check=`partial_si_checked_methods_pending`; contract/reference/transfer=`unverified`。


## 第二轮：已取得SI的实际证据范围

2026-10-14合法取得正确PII下官方CDN附件并校验为有效DOCX/XLSX；来源字节hash和定位见 `temporary_script/paper_method_knowledge/round2/application_review.json`。

身份：S2终茶795差异VOC为作者该表结果，不是预设目标。S4ROAV表30行含表头，即29条；RI校准表C9–C23且RT明确min，适用于GC表不能移给LC对齐。SI只有结果/校准位置，未给ChromaTOF去卷积/匹配算法或ROAV完整定义。

已核正文片段：S2终茶795差异VOC为作者该表结果，不是预设目标。S4ROAV表30行含表头，即29条；RI校准表C9–C23且RT明确min，适用于GC表不能移给LC对齐。SI只有结果/校准位置，未给ChromaTOF去卷积/匹配算法或ROAV完整定义。

仍缺：正确全文Methods及GC-MS采集/处理/统计完整方法仍缺；不重写GC流程。以上为来源局部核查；参数不自动注入，author result不作为新任务目标。完整主文仍未读；SI已核内容与尚缺Methods明确分开，不批准完整论文方法。
