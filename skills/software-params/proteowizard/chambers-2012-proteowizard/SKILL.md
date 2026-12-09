---
name: chambers-2012-proteowizard
description: >
  从 Chambers 2012 ProteoWizard 论文提取的跨平台转换工具包身份（msConvert、mzML），而非 MCP 默认滤镜。
  当提到 ProteoWizard、msConvert、vendor RAW、mzML toolkit 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/nbt.2377"
---

# ProteoWizard：质谱跨平台工具包（2012）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 独立原始格式转换没有当前 MCP 入口。需要真实外部工具/未注册 Python 备份并核对命令、MS1/MS2 保留和版本；新 01 完整流程不自动承担原论文的独立转换方法。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`proteowizard`
> 版本（文中）：ProteoWizard toolkit；文中未写死 msconvert 小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | A cross-platform toolkit for mass spectrometry and proteomics |
| 作者 | Chambers MC, Maclean B, Burke R, et al. |
| 期刊/年 | Nat Biotechnol. 2012;30(10):918–920 |
| DOI | 10.1038/nbt.2377 |
| PMID / PMC | 23051804 / PMC3471674 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/proteowizard/10.1038_nbt.2377__chambers-2012-proteowizard.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/proteowizard/10.1038_nbt.2377__chambers-2012-proteowizard.html` |
| PDF 类型 | `pmc_html_archive`（Nature PDF 本机为 interstitial；参数来自 PMC HTML） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | ProteoWizard：读写厂商 RAW + 开放格式；命令行 **msConvert** / **msConvertGUI** |
| 本文实际做了什么 | 介绍 toolkit 模块（数据层、分析层）、厂商库、开放格式 mzML/mzXML/MGF 等 |
| 适用数据 | 厂商 RAW 与开放质谱格式互转 |
| 不适用范围 | **本卡只覆盖 catalog keyword `ProteoWizard`**，不为 `msconvert` 再建第二张卡（一 keyword 一卡）。峰检测/滤镜数字在 SI Table 3–4，本地无 SI → `not_reported` |

## 流程总览（本文）

```text
厂商或开放格式输入
→ ProteoWizard 数据层（厂商 SDK / 开放解析）
→ msConvert 写出 mzML / mzXML / MGF 等
→ 可选分析模块（峰检测等，细节见 SI，本文主文未给数字）
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 转换前端 | CLI/GUI | — | **msConvert** / **msConvertGUI** | 读写厂商与开放格式 | literature_example |
| 开放输出 | 格式 | — | **mzML**、**mzXML**、**MGF** 等 | 开放互操作 | literature_example |
| 厂商读写 | I/O | — | 通过厂商 SDK 读 RAW | 跨平台 toolkit 卖点 | literature_example |
| MCP `peak_picking` | 滤镜 | bool | not_reported | 主文未写 True/vendor/cwt 默认 | not_reported |
| MCP `precision_64` | 编码 | — | not_reported | 无 64-bit 声明 | not_reported |
| MCP `zlib` | 压缩 | — | not_reported | 无 zlib 声明 | not_reported |
| MCP `scan_summing_*` | 合并 | — | not_reported | 无 0.01 Da / 5 ppm / 5 s | not_reported |
| MCP `lockmass_mz` 等 | 校正 | — | not_reported | Waters 锁质量非本文数字 | not_reported |
| MCP `ms_levels` | 过滤 | — | not_reported | 无 1- 字符串 | not_reported |
| MCP `timeout` | 运行 | s | not_reported | 实现细节 | not_reported |

## 模块与参数

### 1. 不要把 MCP 默认滤镜写进文献表

- Python 备份（未注册 MCP）：`data_transformation_proteowizard` 有 `peak_picking=True`、`vendor`、`scan_summing_precursor_tol=0.01` 等，全部是实现默认，**不是** Chambers 2012 主文数字。
- SI 峰检测对照表本机未归档，不凭记忆补。

### 2. 与 msconvert keyword 的关系

- catalog 另有 keyword `msconvert`。本卡不重复占用该 keyword。

## 使用边界

- 2012 年后 msconvert 滤镜语法已变；以当前文档为准，不要把本卡当 CLI 手册。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`data_transformation_proteowizard`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| msConvert 输出 mzML | `output_format` |
| 厂商 RAW | `vendor`, `input_dir` |
| 未写滤镜 | `peak_picking`, `peak_picking_algorithm`, `ms_levels`, `scan_summing_*`, `lockmass_*`, `zlib`, `precision_64` |
| 签名未在本文出现 | `input_format`, `peak_picking_ms_level`, `ms_level`, `mz_range`, `compression`, `zlib_compression`, `combine_spectra`, `scan_summing`, `sim_as_spectra`, `srfilter` |

## 参考

- DOI: 10.1038/nbt.2377
- 本地：`pdf/proteowizard/10.1038_nbt.2377__chambers-2012-proteowizard.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：ProteoWizard3.0、msConvert/GUI和mzML/mzXML/MGF、vendor读写许可平台；非peakPicking/zlib/64-bit数字。
- 来源定位：Main article / modular data access and formats; Fig1–2。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/chambers-2012-proteowizard.html`；SHA-256 `e80b2d74e0675951ddb4a10a08cdf029c517f42b96ac2cf742acf7c13747f459`（primary_article）。
- 仍缺：主文无scan_summing/lockmass/filter窗口配置；操作系统支持依具体reader。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`data_transformation_proteowizard`（`input_dir`,`output_dir`,`input_format`,`output_format`,`peak_picking`,`peak_picking_algorithm`,`peak_picking_ms_level`,`ms_level`,`mz_range`,`compression`,`zlib_compression`,`precision_64`,`combine_spectra`,`scan_summing`,`sim_as_spectra`,`srfilter`,`file_pattern`,`parallel`,`n_cores`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
