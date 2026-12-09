---
name: heinrich-2018-isocorrector
description: >
  从 Heinrich 2018 IsoCorrectoR 论文提取的稳定同位素示踪校正与分辨率参数。
  当提到 TarMet、IsoCorrectoR、同位素校正、resolution>60000、13C/15N 示踪时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41598-018-36293-4"
---

# TarMet：IsoCorrectoR 同位素丰度校正（2018）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`tarmet`
> 版本（文中）：Bioconductor R 包 IsoCorrectoR


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Correcting for natural isotope abundance and tracer impurity in MS-, MS/MS- and high-resolution-multiple-tracer-data from stable isotope labeling experiments with IsoCorrectoR |
| 作者 | Heinrich P, Kohler C, Ellmann L, Kuerner P, Spang R, Oefner PJ, Dettmer K |
| 期刊/年 | Sci Rep. 2018;8:17910 |
| DOI | 10.1038/s41598-018-36293-4 |
| PMID / PMC | 30559398 / PMC6297158 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/tarmet/10.1038_s41598-018-36293-4__heinrich-2018-isocorrector.pdf` |
| PDF 类型 | `publisher`（Scientific Reports gold OA） |

Ji 2018 TarMet（Metabolomics GUI 靶向定量）无 OA。本卡用靶向/示踪同位素定量链路上的 OA 工具 IsoCorrectoR（校正 naturally occurring isotopes 与示踪剂杂质）。**不是** TarMet 的 mz/rt 窗口提峰。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | IsoCorrectoR：名义质量与高分辨多示踪同位素校正 |
| 本文实际做了什么 | 与 IsoCor、ICT、PyNAC、手工计算比较；含 99% 示踪纯度例 |
| 适用数据 | 已定量的同位素峰强度（MS、MS/MS、HR 多示踪） |
| 不适用范围 | 不从 mzML 按 ppm/RT 窗口找靶标；无 mz_tol=10、rt_tol=30 |

## 流程总览（本文）

```text
各质量位移通道的测量强度
→ 按名义分辨率或高分辨构造校正矩阵 P
→ 校正天然同位素 + 可选示踪剂杂质
→ 得到示踪同位素掺入后的校正丰度
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 分辨 13C vs 15N | HR 模式 | FWHM @ 400 m/z | 质量分辨 **>60000** 才能分开两种示踪质量缺陷 | 协议起点 | protocol_start |
| Orbitrap 例 | 仪器 | FWHM @ 400 m/z | 最高约 **240000** | 能力说明 | literature_example |
| FT-ICR 例 | 仪器 | FWHM @ 400 m/z | **>750000** | 能力说明 | literature_example |
| Q-TOF 例 | 仪器 | FWHM | 最高约 **60000 @ m/z 1222** | 低于阈值则不能当 HR 多示踪分辨 | literature_example |
| MCP `resolution` | 分辨率 | — | not_reported | 没有写成 50000；50000 低于文中 >60000@400 的分辨要求 | not_reported |
| 名义分辨通道数 | 校正矩阵 | — | **k = n + 1**（n 为示踪元素原子数） | 同位素峰个数 | literature_example |
| HR 通道数 | 校正矩阵 | — | **k = Π (n_i + 1)** | 多示踪 | literature_example |
| 示踪纯度例 | 杂质校正 | % | 比较中用 **99%** 示踪纯度 | 实验/比较设置 | literature_example |
| MCP `mz_tol_ppm` | 提取窗口 | ppm | not_reported | 输入已是通道强度 | not_reported |
| MCP `rt_tol` | 提取窗口 | s | not_reported | 无 30 s | not_reported |
| MCP `max_iso` | 同位素阶 | 个 | not_reported | 未写死 4（M0..M3）；由分子式 n 决定 k | not_reported |
| MCP `charge` | 电荷 | — | not_reported | 未写 charge=1 | not_reported |

## 使用边界

- **不要把 MCP `mz_tol_ppm=10` / `rt_tol=30` / `resolution=50000` / `max_iso=4` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`isotope_identification_tarmet`（keyword `TarMet`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| HR 分辨阈值 >60000@400 | `resolution`（定义不同） |
| k=n+1 同位素通道 | `max_iso` |
| 未写 | `mz_tol_ppm`, `rt_tol`, `charge` |
| 签名未在本文出现 | `mode` |

## 参考

- DOI: 10.1038/s41598-018-36293-4
- 本地：`pdf/tarmet/10.1038_s41598-018-36293-4__heinrich-2018-isocorrector.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：>60000@400与240000/750000能力、名义n+1/HR乘积、99%纯度示例；已通道积分输入非峰提取。
- 来源定位：Principle of correction; Methods; Fig1,5。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/heinrich-2018-isocorrector.xml`；SHA-256 `ce98a18f54099a5a327245b0a622836322e010f4595dd6ac307732fdfd574fe2`（primary_article）。
- 仍缺：非TarMet；分辨率阈值有m/z基准，不能以默认50000或mzppm/rt自动映射。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`isotope_identification_tarmet`（`input_dir`,`output_dir`,`targets`,`targets_csv`,`mz_tol_ppm`,`rt_tol`,`raw_data_dir`,`mode`,`charge`,`resolution`,`max_iso`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
