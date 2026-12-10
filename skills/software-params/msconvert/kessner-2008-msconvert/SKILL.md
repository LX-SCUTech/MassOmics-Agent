---
name: kessner-2008-msconvert
description: >
  从 Kessner 2008 ProteoWizard 论文提取的 msConvert 厂商格式→mzML/mzXML 转换身份。
  当提到 msConvert、msconvert、ProteoWizard conversion、vendor RAW to mzML 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
kind: tool_documentation
tools:
  - convert_raw_to_mzml_msconvert
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1093/bioinformatics/btn323"
---

# msConvert：ProteoWizard 格式转换（2008）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 独立原始格式转换没有当前 MCP 入口。需要真实外部工具/未注册 Python 备份并核对命令、MS1/MS2 保留和版本；新 01 完整流程不自动承担原论文的独立转换方法。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`msconvert`
> 版本（文中）：ProteoWizard 工具包；文中未写死 msconvert 小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | ProteoWizard: open source software for rapid proteomics tools development |
| 作者 | Kessner D, Chambers M, Burke R, Agus D, Mallick P |
| 期刊/年 | Bioinformatics. 2008;24(21):2534–2536 |
| DOI | 10.1093/bioinformatics/btn323 |
| PMID / PMC | 18606607 / PMC2732273 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/msconvert/10.1093_bioinformatics_btn323__kessner-2008-msconvert.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/msconvert/10.1093_bioinformatics_btn323__kessner-2008-msconvert.html` |
| PDF 类型 | `pmc_html_archive`（OUP 为 CC-BY-NC；本机 article-pdf 403，参数来自 PMC） |

**与 Chambers 2012 的分工**：Chambers 2012 卡只覆盖 catalog keyword `ProteoWizard`。本卡覆盖 **`msconvert`**（一 keyword 一卡）。两篇都是 ProteoWizard 系，但 MCP 工具不同。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | ProteoWizard 库 + 配套工具。文中点名 **msConvert：厂商专有格式 → mzML 与 mzXML** |
| 本文实际做了什么 | 介绍数据层（mzML 一对一 C++ 模型）、厂商插件读 Thermo RAW、写出 mzML/mzXML |
| 适用数据 | 当时支持 mzML、mzXML、Thermo RAW（其他厂商“进行中”） |
| 不适用范围 | 峰提取滤镜数字（peakPicking vendor/cwt 等）本文未给；MCP 也只有目录参数 |

## 流程总览（本文）

```text
厂商或开放格式
→ ProteoWizard 数据层插件读取
→ msConvert 写出 mzML 或 mzXML
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 转换工具名 | CLI | — | **msConvert** | 文中列出的配套工具之一 | literature_example |
| 输出格式 | 写出 | — | **mzML 与 mzXML** | 从厂商格式转换 | literature_example |
| 当时可读格式 | I/O | — | **mzML、mzXML、Thermo RAW** | 2008 年快照 | literature_example |
| 许可证 | 发布 | — | **Apache v2** | 可进商业项目 | literature_example |
| MCP `input_dir` / `output_dir` | I/O | — | not_reported | 本文不规定目录布局 | not_reported |
| peakPicking / zlib / 64-bit | 滤镜 | — | not_reported | 分析层峰检测“开发中”，无 CLI 默认 | not_reported |

## 模块与参数

### 1. MCP 几乎没有旋钮

- Python 备份（未注册 MCP）：`convert_raw_to_mzml_msconvert` 只暴露输入/输出目录。
- 文献能补的是：**工具名、mzML/mzXML、当时支持 Thermo RAW**。

### 2. 不要把后来 msconvert `--filter` 手册写进本卡

- 2008 文没有 peakPicking true 1- 这类字符串。

## 使用边界

- 厂商 SDK 与滤镜语法在 Chambers 2012 及之后大变；本卡只定位 2008 工具身份。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`convert_raw_to_mzml_msconvert`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 输入文件 | `input_dir` |
| mzML 输出 | `output_dir` |

## 参考

- DOI: 10.1093/bioinformatics/btn323
- 本地：`pdf/msconvert/10.1093_bioinformatics_btn323__kessner-2008-msconvert.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：msConvert厂商→mzML/mzXML、ThermoRAW和Apache2；2008无现代peakPicking/zlib/64-bit数字。
- 来源定位：Implementation / companion tools; Data formats and license。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/kessner-2008-msconvert.xml`；SHA-256 `935ab660778933127bdd192d5be72c2dc19bae5d54ae90348fd3d5a115535694`（primary_article）。
- 仍缺：本地目录契约/厂商平台限制必须从代码证明，不由2008平台文给默认。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`convert_raw_to_mzml_msconvert`（`input_dir`,`output_dir`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
