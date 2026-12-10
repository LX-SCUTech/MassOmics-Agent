---
name: sturm-2008-openms
description: >
  从 Sturm 2008 OpenMS 论文提取的平台与 PeakPickerCWT 用法。当提到 OpenMS、
  openms、TOPP、PeakPickerCWT、FeatureFinder 时触发。参数只来自这一篇论文。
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
  doi: "10.1186/1471-2105-9-163"
---

# OpenMS：框架与 TOPP（2008）

## 当前执行接口与历史备份

当前完整 OpenMS 路线为 `ms_preprocessing_openms`：顶层 input_dir/output_dir，生产者设置放在 parameters；单独 FeatureFinder/PeakPicker 算法备份与完整流程不自动等价。

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数）
> 软件：`openms`
> 版本（文中）：OpenMS（2008 框架论文）；未对应今日 OpenMS 3 命令行默认值


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | OpenMS – An open-source software framework for mass spectrometry |
| 作者 | Sturm M, Bertsch A, Gröpl C, et al. |
| 期刊/年 | BMC Bioinformatics. 2008;9:163 |
| DOI | 10.1186/1471-2105-9-163 |
| PMID / PMC | 18366760 / PMC2311306 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/openms/10.1186_1471-2105-9-163__sturm-2008-openms.pdf` |
| PDF 类型 | `publisher` |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | OpenMS + TOPP |
| 本文实际做了什么 | 介绍数据结构、可视化、PeakPickerCWT / FeatureFinder 等可组合算法与 XML 参数 |
| 适用数据 | 质谱（文中以蛋白质组为主） |
| 不适用范围 | 不是代谢组 FeatureFinderMetabo 参数论文；示例代码**显式使用工具默认参数** |

## 流程总览（本文）

```text
实验数据对象
→ 平滑等信号预处理
→ PeakPickerCWT（示例未改参数 → 用默认）
→ FeatureFinder 等
→ 对齐 / consensus map
参数可由 XML 读写
```

## 关键参数

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| PeakPickerCWT 参数 | 拾峰 | — | 示例「no parameters are explicitly set, so the default parameters are used」 | 该文不列出默认数值 | not_reported |
| FeatureFinder 同位素峰宽 | 特征检测 | — | 文中提及同位素峰宽是重要参数，无数字 | | not_reported |
| 算法参数文件 | 通用 | XML | 参数可从 XML 读取 | 可重复记录方式 | literature_example |
| 平滑滤波器 | 预处理 | — | 常用两类平滑（未在摘录中给窗宽数字） | | not_reported |

## 模块与参数

### 1. 本卡的价值

- 确认 OpenMS 用 XML 固化工具参数，规划时应要求写出所用 TOPP 工具名与参数文件。
- PeakPickerCWT 示例不能当成 PeakPickerHiRes 的 SNR=0 等 MCP 默认。

### 2. 代谢组特征检测

- 转到 Kenar 2014（FeatureFinderMetabo）。

## 使用边界

- 2008 默认值即使存在也不应套到当前 `PeakPickerHiRes` / `FeatureFinderMetabo`。
- 禁止用 MCP `mass_error_ppm=10` 填本表。

## 与本仓库 MCP 的对应（非本文数字）

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| PeakPicker / FeatureFinder | Python 备份（未注册 MCP）：`peak_picking_openms`、Python 备份（未注册 MCP）：`feature_detection_openms`（工具族对应，参数集已变） |
| 签名未在本文出现 | `input_format`, `output_format`, `mgf_compact`, `signal_to_noise`, `spacing_difference_gap`, `spacing_difference`, `missing`, `ms_levels` |

## 参考

- DOI: 10.1186/1471-2105-9-163
- 本地：`pdf/openms/10.1186_1471-2105-9-163__sturm-2008-openms.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：XML参数记录、TopHatFilter+PeakPickerCWT例未显式设参；不能以当前HiRes默认填历史CWT。
- 来源定位：Methods / data processing framework; signal-processing example Fig4。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/sturm-2008-openms.xml`；SHA-256 `3b68852ecba132c19856694de2539823f5560eb00f483ffe93926cf9700afe25`（primary_article）。
- 仍缺：当前PeakPickerHiRes与原例CWT不同；平台论文不支持每算法数值。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`peak_picking_openms`（`input_dir`,`output_dir`,`file_pattern`,`signal_to_noise`,`spacing_difference_gap`,`spacing_difference`,`missing`,`ms_levels`,`threads`,`openms_path`）; Python 备份（未注册 MCP）：`data_preprocessing_openms`（`input_dir`,`output_dir`,`threads`,`mass_error_ppm`,`openms_path`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
