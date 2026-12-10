---
name: hulstaert-2020-thermorawfileparser
description: >
  从 Hulstaert 2020 ThermoRawFileParser 论文提取的 RAW→mzML/MGF 转换与 Thermo API 峰检测。
  当提到 ThermoRawFileParser、Thermo RAW conversion、native peak picking 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
kind: tool_documentation
tools:
  - convert_raw_to_mzml_ThermoRawFileParser
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1021/acs.jproteome.9b00328"
---

# ThermoRawFileParser：跨平台 RAW 转换（2020）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 独立原始格式转换没有当前 MCP 入口。需要真实外部工具/未注册 Python 备份并核对命令、MS1/MS2 保留和版本；新 01 完整流程不自动承担原论文的独立转换方法。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`thermorawfileparser`
> 版本（文中）：ThermoRawFileParser（Mono / .NET）；文中未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | ThermoRawFileParser: Modular, Scalable, and Cross-Platform RAW File Conversion |
| 作者 | Hulstaert N, Shofstahl J, Sachsenberg T, et al. |
| 期刊/年 | J Proteome Res. 2020;19(1):537–542 |
| DOI | 10.1021/acs.jproteome.9b00328 |
| PMID / PMC | 31755270 / PMC7116465 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/thermorawfileparser/10.1021_acs.jproteome.9b00328__hulstaert-2020-thermorawfileparser.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/thermorawfileparser/10.1021_acs.jproteome.9b00328__hulstaert-2020-thermorawfileparser.html` |
| PDF 类型 | `pmc_html_archive` |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | ThermoRawFileParser：用 Thermo API 把 `.raw` 转成开放格式 |
| 本文实际做了什么 | 介绍模块化转换；导出 **MGF / mzML / JSON metadata / Parquet**；与 msconvert 峰数对照 |
| 适用数据 | Thermo Fisher RAW |
| 不适用范围 | MCP 实现只暴露 `input_dir`/`output_dir` 且写死 `-f mzML`；基准里的 OpenMS 搜库 10 ppm 不是转换器参数 |

## 流程总览（本文）

```text
Thermo RAW
→ ThermoRawFileParser（Thermo API native 峰检测）
→ 可选写出 MGF / mzML / JSON / Parquet
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 输出格式 | 写出 | — | **MGF、mzML、JSON metadata、Parquet** | 模块化导出 | literature_example |
| 峰检测 | 谱图 | — | **Thermo API native** | 与 msconvert 的 centroid 策略不同，文中峰数可差约一个数量级 | literature_example |
| 平台 | 运行 | — | Mono / .NET，跨平台 | 相对 Windows-only 厂商工具 | literature_example |
| MCP `input_dir` | I/O | — | not_reported | 本文不规定目录布局 | not_reported |
| MCP `output_dir` | I/O | — | not_reported | 同上 | not_reported |
| 写死 mzML | CLI `-f` | — | 论文列出多种格式；**未规定必须 mzML** | MCP 写死 mzML 是实现选择；作为唯一格式 | not_reported |

## 模块与参数

### 1. MCP 几乎没有旋钮

- Python 备份（未注册 MCP）：`convert_raw_to_mzml_ThermoRawFileParser` 只有输入/输出目录。
- 文献能补的是：**格式菜单**与 **native 峰检测**，比 MCP 签名多，符合「一致或更多」。

### 2. 不要把搜库容差当转换参数

- 文中 msconvert vs TRFP 峰数差、后续 OpenMS 鉴定，是评价观察。

## 使用边界

- 厂商 API 行为随 RAW 类型变化；本文是 2020 年对照。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`convert_raw_to_mzml_ThermoRawFileParser`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| RAW 输入 | `input_dir` |
| 写出目录 | `output_dir` |
| mzML（MCP 写死） | 实现 `-f mzML`（非本文强制） |

## 参考

- DOI: 10.1021/acs.jproteome.9b00328
- 本地：`pdf/thermorawfileparser/10.1021_acs.jproteome.9b00328__hulstaert-2020-thermorawfileparser.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：Thermo native centroid/noise、MGF/mzML/JSON及扩展Parquet；mzML是本地固定出口不是论文唯一格式。
- 来源定位：Main / modular writer design; Fig1; benchmark。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/hulstaert-2020-thermorawfileparser.html`；SHA-256 `b45963d5235cdd950710bb35c06fbbaf591af6fdb909bdda4fa102bc628cb81a`（primary_article）。
- 仍缺：厂商API平台/所装版本与运行回读未验证；目录布局非论文参数。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`convert_raw_to_mzml_ThermoRawFileParser`（`input_dir`,`output_dir`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
