---
name: kenar-2014-featurefindermetabo
description: >
  从 Kenar 2014 论文提取的 OpenMS FeatureFinderMetabo 特征检测参数。当提到
  OpenMS、openms、FeatureFinderMetabo、mass error、mass trace、intensity
  threshold、metabolite quantification 时触发。参数只来自这一篇论文。
kind: tool_documentation
tools:
  - ms_preprocessing_openms
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1074/mcp.M113.031278"
---

# OpenMS：FeatureFinderMetabo（2014）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数）
> 软件：`openms`
> 版本（文中）：实现于 OpenMS 框架；工具名在后续发行中为 FeatureFinderMetabo


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Automated Label-free Quantification of Metabolites from Liquid Chromatography–Mass Spectrometry Data |
| 作者 | Kenar E, Franken H, Forcisi S, et al. |
| 期刊/年 | Mol Cell Proteomics. 2014;13:348–359 |
| DOI | 10.1074/mcp.M113.031278 |
| PMID / PMC | 24176773 / PMC3879626 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/openms/10.1074_mcp.M113.031278__kenar-2014-featurefindermetabo.pdf` |
| PDF 类型 | `publisher` |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | OpenMS 中的代谢物特征检测（后称 FeatureFinderMetabo） |
| 本文实际做了什么 | mass trace 检测 + 同位素/加合物特征组装，并与 XCMS+CAMERA 比较 |
| 适用数据 | **已质心化**的 LC-MS 小分子数据；文中称也可试 CE-MS |
| 不适用范围 | 精确检测参数写在 **supplemental material**；本地无 SI，不编造 OpenMS 键值 |

## 流程总览（本文）

```text
centroid LC-MS 峰 (t, m/z, intensity)
→ 按强度降序，丢掉低于用户强度阈值的点
→ 在仪器质量误差范围内沿 RT 延伸 mass trace
→ 按色谱峰形分割共流出
→ 按 m/z 间距、RT、强度比组装同位素特征
```

## 关键参数

文中称算法「主要由三个直观参数」配置，反映典型 LC-MS 特性；正文未把三个参数写成带默认值的表。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| intensity threshold | mass trace 预处理 | 强度 | **用户定义**；无通用数 | 低于此强度的谱峰不参与；正文有该参数但无通用数字 | literature_example |
| mass error | mass trace 延伸 | 与仪器精度相关 | 「机器依赖的质量误差边际」；多数情况下只是粗略值 | 相邻扫描连 trace 的质量窗；无单一推荐 ppm | not_reported |
| 平滑窗 s | 色谱分割 | 扫描点数 | 应大致覆盖典型峰的 FWHM（Δt0.5）内的 trace 点数 | 局部多项式平滑窗；无固定整数 | not_reported |
| 输入数据 | 前置 | — | **必须已 centroid** | 仪器软件或其他 peak-picking | literature_example |
| 模拟 σ_m/z | 基准测试 | ppm | **10** 与 **40** | 模拟数据的质量误差强度，不是检测器默认 | literature_example |
| 检测参数全表 | FeatureFinder | — | 「The detection parameters are described in the supplemental material」 | SI 未下载 | not_reported |

文中还讨论：质量误差与色谱峰宽设错时性能下降；可从数据特征估计参数（见 supplement）。

## 模块与参数

### 1. 三个直观参数

- 对应数据特性：强度门槛、质量误差、色谱峰尺度（平滑窗 / 峰宽相关）。
- 不要把仓库 MCP `mass_error=10`、`intensity_threshold=1000` 写成「Kenar 默认」——10 ppm 在本文是**模拟噪声**档位。

### 2. 特征强度

- 可报告色谱峰面积（文中给出积分形式）。

## 使用边界

- 缺 SI 就不填 `algorithm:mtd:mass_error_ppm` 等 TOPP 键的论文值。
- 未质心数据先做 peak picking，本文假设这一步已完成。

## 与本仓库 MCP 的对应（非本文数字）

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| mass error | Python 备份（未注册 MCP）：`feature_detection_openms` / `mass_error`（`algorithm:mtd:mass_error_ppm`） |
| intensity threshold | `intensity_threshold`（`algorithm:common:noise_threshold_int`） |
| 峰宽 / FWHM | `min_peak_width` / `max_peak_width` → `chrom_fwhm` |
| 签名未在本文出现 | `snr_threshold` |

## 参考

- DOI: 10.1074/mcp.M113.031278
- 本地：`pdf/openms/10.1074_mcp.M113.031278__kenar-2014-featurefindermetabo.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：已centroid输入、强度阈值、质量误差、平滑窗覆盖FWHM；模拟10/40ppm不是检测默认。
- 来源定位：Methods / mass trace detection, chromatographic peak splitting; simulations。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/kenar-2014-featurefindermetabo.xml`；SHA-256 `03f4791afea56a5ef420337db9b8a403b0c957e33ff4247b1435b4a81e669ef4`（primary_article）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/kenar-2014-featurefindermetabo_si.html`；SHA-256 `871291f8d1120e1a2525110972d98df88130a60cc77670f4dcf2584c0baa801b`（downloaded_candidate_not_admitted：browser页面，不是SI）。
- 仍缺：supplemental参数全表未取得；本地OpenMS版本/真实运行参数仍unverified。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`feature_detection_openms`（`input_dir`,`output_dir`,`file_pattern`,`mass_error`,`intensity_threshold`,`min_peak_width`,`max_peak_width`,`snr_threshold`,`threads`,`openms_path`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
