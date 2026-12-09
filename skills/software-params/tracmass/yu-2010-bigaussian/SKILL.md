---
name: yu-2010-bigaussian
description: >
  从 Yu & Peng 2010 BMC 论文提取的非对称离子迹线双高斯拟合与 BIC 解叠参数。
  当提到 TracMass、ion trace、bi-Gaussian、apLCMS 峰定量、非对称色谱峰时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1186/1471-2105-11-559"
---

# TracMass：非对称 LC-MS 离子迹线的双高斯解叠（2010）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`tracmass`
> 版本（文中）：写入 R 包 **apLCMS**；本文未写 apLCMS 小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Quantification and deconvolution of asymmetric LC-MS peaks using the bi-Gaussian mixture model and statistical model selection |
| 作者 | Yu T, Peng H |
| 期刊/年 | BMC Bioinformatics. 2010;11:559 |
| DOI | 10.1186/1471-2105-11-559 |
| PMID / PMC | 21073736 / PMC2993707 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/tracmass/10.1186_1471-2105-11-559__yu-2010-bigaussian.pdf` |
| PDF 类型 | `publisher`（BMC gold OA） |

当前已有 `docs/references/TracMass.md` / `.pdf`，是 Tengstrand 2014 TracMass 2 的全文（DOI 10.1021/ac403905h）。本卡仍以 Yu 2010 apLCMS 为相关方法来源；不得用已找到的 TracMass 2 数值补写 Yu 2010 的未知值。MCP 是贪婪最近邻 PIC + 双零面积滤波，正文写明 **未实现** 论文 sqrt(m/z) 容差。本卡用同为「离子迹线」定量的 gold OA 方法文，**不是** Kalman / 零面积滤波原文。`mz_tol_ppm=10`、`min_trace_length=8`、窄/宽滤波 1.0/1.5 s **禁止**写入上表。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | apLCMS 中的双高斯混合 + BIC 选择组分个数 |
| 本文实际做了什么 | 拟合嘈杂离子迹线；部分重叠峰解叠；与对称高斯混合比较 |
| 适用数据 | 高分辨 LC-FTMS；文中写 m/z 分离可达 **≤10 ppm** 量级；示例 8 张谱 |
| 不适用范围 | 不是 TracMass 2 模块化套件；不要把 MCP 零面积滤波宽度当成本文 σ |

## 流程总览（本文）

```text
高分辨离子迹线（同一 m/z 的强度–时间）
→ 核平滑估计峰顶
→ 双高斯（左右不同 σ）EM 式迭代
→ BIC 选择混合物组分数；过小组分按阈值丢掉
→ 面积定量 / 解叠重叠峰
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 仪器质量分辨 | 数据前提 | ppm | **≤10**（文中：FTMS 可在 10 ppm 水平分开 m/z） | 说明为何能按 m/z 切离子迹线；不是 PIC 跟踪容差默认值 | literature_example |
| 模型选择 | 解叠 | — | **BIC**（较小更好） | 组分数不确定时的统计选择 | literature_example |
| 真实数据 BIC | 评价 | — | 组分数不同的 **21.0%** 迹线子集中，双高斯在 **66.2%** 的案例 BIC 更好；**全部迹线为59.4%** | Results / Analysis of high-resolution LC-MS data；分母不同，不是66.2%全部迹线 | literature_example |
| 示例谱图数 | 数据 | 张 | **8** 张高分辨 LC-MS（apLCMS 网站示例） | 方法验证 | literature_example |
| 核平滑窗 | 初值 | — | 模拟用 **五个** window-size；真实数据扫合理范围后取 BIC | 文中未把五个数字写成秒 | literature_example |
| 模拟噪声 | 仿真 | — | ξ=**0.6** 时 50% 强度点改变 **1.5** 倍 | 鲁棒性实验 | literature_example |
| 示例迹线 m/z | 图 | Da | **446.8913**、**301.1409** | 图注拟合例子 | literature_example |
| MCP `mz_tol_ppm` | PIC 跟踪 | ppm | not_reported | 10 ppm 是仪器分辨叙述，不是跟踪容差设定 | not_reported |
| MCP `min_trace_length` | 迹线长度 | 扫描 | not_reported | 没有写成 8 | not_reported |
| MCP `narrow_filter_width` | 零面积滤波 | s | not_reported | 本文是双高斯 σ，不是 1.0 s 滤波 | not_reported |
| MCP `wide_filter_width` | 零面积滤波 | s | not_reported | 没有 1.5 s | not_reported |
| MCP `min_intensity` / `sn_threshold` | 阈值 | — | not_reported | 去掉小组分用 Qj 阈值，未写 1000 / 3 | not_reported |

## 模块与参数

### 1. 双高斯

- 左右半峰用不同 σ，适合拖尾/前伸。
- 重叠峰用混合物 + BIC；Qj 过小则去掉该组分。

### 2. 与 TracMass MCP 的差别

- MCP 跟踪 PIC 后做双零面积滤波检峰；本文是对已有离子迹线做形状拟合。
- 不要把「FTMS ≤10 ppm」写成 `mz_tol_ppm=10` 的文献取值。

## 使用边界

- 表中数字属于 apLCMS 双高斯解叠实验。
- **不要把 MCP `mz_tol_ppm=10` / `min_trace_length=8` / `narrow_filter_width=1.0` / `wide_filter_width=1.5` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`data_preprocessing_tracmass`（keyword `TracMass`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 离子迹线 | PIC 抽出之后的色谱 |
| ≤10 ppm 仪器叙述 | 不是 `mz_tol_ppm` |
| 未写 | `min_trace_length`, `narrow_filter_width`, `wide_filter_width`, `sn_threshold` |
| 签名未在本文出现 | `min_peak_width`, `max_peak_width` |

## 参考

- DOI: 10.1186/1471-2105-11-559
- 本地：`pdf/tracmass/10.1186_1471-2105-11-559__yu-2010-bigaussian.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：正确PMC2993707、四参数左右sigma、EM-like非MLE、BIC窗候选；66.2%限定21%子集而总59.4%。
- 来源定位：Methods / moment estimation and EM-like mixture; BIC selection; real LCMS results。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/yu-2010-bigaussian.xml`；SHA-256 `9b33bd2d7b0beedc21c202ee65dc630c8c6ea9ef810535251114d3eb01b5f5e5`（primary_article）。
- 仍缺：apLCMS不是TracMass，FTMS10ppm分辨叙述不是跟踪容差；Qj/窗具体值未核查SI。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`data_preprocessing_tracmass`（`input_dir`,`output_dir`,`file_pattern`,`mz_tol_ppm`,`min_trace_length`,`narrow_filter_width`,`wide_filter_width`,`min_intensity`,`sn_threshold`,`min_peak_width`,`max_peak_width`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
