---
name: tsugawa-2015-msdial
description: >
  从 Tsugawa 2015 MS-DIAL 论文提取的峰检测 / peak spotting / MS2Dec 参数。
  当提到 MS-DIAL、msdial、MSDIAL、mass slice、0.1 m/z、ideal slope、
  MS2Dec、SWATH、反卷积 时触发。参数只来自这一篇论文。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/nmeth.3393"
---

# MS-DIAL：DIA 反卷积与峰检测（2015）

> 类型：`software_params`（单篇文献参数）
> 软件：`ms-dial`
> 版本（文中）：MS-DIAL（Windows，主文说明.NET Framework 4.0）；未固定MS-DIAL小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | MS-DIAL: data-independent MS/MS deconvolution for comprehensive metabolome analysis |
| 作者 | Tsugawa H, Cajka T, Kind T, et al. |
| 期刊/年 | Nat Methods. 2015;12:523–526 |
| DOI | 10.1038/nmeth.3393 |
| PMID / PMC | 25938372 / PMC4449330 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/ms-dial/10.1038_nmeth.3393__tsugawa-2015-msdial.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/ms-dial/10.1038_nmeth.3393__tsugawa-2015-msdial.html` |
| PDF 类型 | `pmc_html_archive` |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | MS-DIAL |
| 本文实际做了什么 | DIA/SWATH 的 peak spotting + MS²Dec 反卷积 + MSP 谱库匹配 |
| 适用数据 | LC-MS/MS DIA（SWATH、All-ions 等）；文中展示 HILIC 血浆与脂质组 |
| 不适用范围 | 本文数据处理参数表在 **Supplementary Table 4**；本地无 SI，不填该表数字 |

## 流程总览（本文）

```text
vendor / mzML → ABF
→ 按 RT 与准确质量做加权平滑
→ peak spotting（质量切片上的二维峰检测）
→ 对每个 spot 做 MS²Dec（centroid → 抽 MS2 色谱 → 平滑/基线 → 模型峰 → 最小二乘）
→ MSP 谱库：RT + 准确质量 + 同位素比 + MS/MS 加权相似
```

## 关键参数

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 平滑方法 | 峰检测前 | — | **linearly weighted smoothing average**（默认描述）；亦支持 moving average、Savitzky-Golay、binomial filter | RT 或准确质量维平滑 | literature_example |
| mass slice 宽度 | peak spotting | m/z | **0.1** | 每片做 base peak chromatogram | literature_example |
| slice step | peak spotting | m/z | **0.05**（文中写 default） | 相邻切片步长，使每个点属于两片 | literature_example |
| 噪声阈值 AF/FF/SF | 峰检测 | — | **自动**：幅度差、一阶/二阶导数最大值的 5% 以下取中位数；中位数接近0时用**0.0001** | 不定死噪声水平 | literature_example |
| 导数近似 | 峰检测 | 点数 | **五点**近似 | 一阶/二阶导 | literature_example |
| 左缘回溯窗 | 峰检测 | 点 | 相邻 **5** 点局部最小 | 更准的峰边界 | literature_example |
| ideal slope | MS²Dec 模型峰 | — | **> 0.95** 才视为模型峰 | 模型峰质量门槛 | literature_example |
| 鉴定信息源 | 鉴定 | — | 准确质量、同位素比、RT 预测、MS/MS | 四源综合 | literature_example |
| Q1 window（采集，非软件） | SWATH | Da | HILIC 血浆示例 **25**；引言称 DIA 隔离窗常 **10–25 Da 或更宽** | 仪器方法，不是 MS-DIAL 菜单默认 | literature_example |
| SWATH 质量范围（采集） | SWATH | m/z | HILIC 示例 **50–500** | 仪器方法 | literature_example |
| MS1/MS2 accumulation（采集） | SWATH | ms | HILIC：**50** / **30**；cycle **640** ms | 仪器方法 | literature_example |
| 脂质 RT 预测 SD（结果） | 鉴定 | min | 验证集 SD **0.14** min | 该文 PLS-R 结果，不是用户参数 | literature_example |
| Supplementary Table 4 | 数据处理全套 | — | 本轮尚未取得目标 SI | 文中写「本研究所用 MS-DIAL 参数见 SI Table 4」 | not_reported |

## 模块与参数

### 1. Peak spotting

- 0.1 m/z 切片、0.05 步进后，在 base-peak chromatogram 上检峰，相邻 bin 同 RT、近 m/z 的 spot 按峰高合并。

### 2. MS²Dec

- 模型峰 ideal slope > 0.95；再用 sharpness 与二阶高斯导滤波选模型峰，最小二乘拟合共流出。

### 3. 不要与采集参数混淆

- 25 Da Q1 窗、碰撞能 45 V 等是 TripleTOF SWATH **采集**设置，不能当成 MS-DIAL 峰高/对齐默认值。

## 使用边界

- 缺 SI Table 4 时，不要用手册里的 min peak height=1000 等数字冒充本文。
- 当前仓库无 MS-DIAL MCP 执行器。
- 反卷积精度依赖扫描速度、隔离窗与参数，文中已说明。

## 与本仓库 MCP 的对应（非本文数字）

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 全部 | **无 MCP** |

## 参考

- DOI: 10.1038/nmeth.3393
- 本地：`pdf/ms-dial/10.1038_nmeth.3393__tsugawa-2015-msdial.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：.1slice/.05step、5point导数、自动AF/FF/SF、ideal slope>.95；采集25Da/50–500/50-30-640ms与工具配置分开。
- 来源定位：Online Methods / peak spotting, MS2Dec and identification; HILIC example。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/tsugawa-2015-msdial.html`；SHA-256 `a6722a526cfaca266acab7cf1ba0f2c204e40717ee925ac96b9bef152c9772ef`（primary_article）。
- 仍缺：Supplementary Table4本研究全参数未取得；本仓库没有注册MS-DIAL MCP，不能声明可注入。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 当前MCP合同：本卡未找到目标软件的直接注册入口；相关知识不能创建不存在的工具调用。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。

## Round3 用户原文逐项核查（2026-10-14）

逐项定位与决策：p5线性加权平滑，另支持moving average/Savitzky-Golay/binomial；AF/FF/SF分别由幅度差/一二阶导低于最大值5%的集合中位数自动估计，接近0置.0001；五点导数、相邻两点左缘判定、回溯五点窗。mass slice .1m/z/step .05是原文默认描述。profile→centroid利用检测/积分；MS2Dec提取峰顶±1.5峰宽的碎片色谱；基线用户segment/bandwidth数值未知，模型ideal slope>.95，sharpness/二阶Gaussian挑选，C=aM1+bM2+cM3+dn+e最小二乘。缺模型时降维或用MS1峰、ideal slope1/中位sharpness作备选，不是单纯cosine去卷积。

p6 MSP匹配质量/RT使用Gaussian距离与用户δ，RT缺失跳过、分子式未知跳过同位素；同位素M0–M5且M0归一1，碎片最高1；dot/reverse dot/matched-fragment ratio按1:1:1汇总，非MetDNA的n1/m0。p7总鉴定分(MS2+MS1+RT+.5isotope)/3.5×100；缺项公式指SI未知，用户截断未知。对齐参考用户选择，按RT或质量越容差合并表，Gaussian评分用户因子未知。移除全缺失/低于填充比例（默认0%）及可选全部QC未填的峰；缺失用RT/mz窗口raw signal局部极大补，不是KNN。

p7资源MassBank revision173、ReSpect2012-09-25、LipidBlast v3、NIST12。p8 RT训练464描述符/254lipids/七折/六latent variables；验证1808lipids的SD.14min是结果，不是RT容差。p9 HILIC血浆Q1=25Da、50–500m/z、MS1/MS2=50/30ms、cycle640ms、CE45V/spread15V是仪器案例；另一个脂质案例的21/65Da和731/640ms不可混成共同软件默认。主文软件运行环境.NET Framework4.0并非MS-DIAL版本4.0。本地没有MS-DIAL MCP，不用MZmine/OpenMS替代注入。

本轮来源：/data3/luxiang/Documents/Papers/MS-DIAL.pdf；DOI 10.1038/nmeth.3393；9页；9页主文含OnlineMethods p5–9，非SI。 SHA-256 3406876beb0e11c5167660cecb1430ac7b451bab8757b13ae10800611ba758d7。核查定位：p5 OnlineMethods平滑/peak spotting/MS2Dec；p6 鉴定归一化与相似度；p7 总分/对齐/填缺；p8 RT模型；p9 HILIC采集；p2/4 RT验证结果.14min。剩余：Supplementary Table4全套软件参数、缺项评分公式仍缺；无MS-DIAL MCP执行器；主文不固定MS-DIAL小版本。 reference_execution/transfer_evaluation保持unverified；不代表SI全量批准。
