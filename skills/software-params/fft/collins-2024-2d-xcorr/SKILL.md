---
name: collins-2024-2d-xcorr
description: >
  从 Collins 2024 JASMS 论文提取的 LC-MS 二维互相关 / FFT 参数。
  当提到 FFT 互相关、xcorr2、2D cross-correlation、RT 分箱 0.1 min 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1021/jasms.4c00101"
---

# FFT：LC-MS 二维互相关（2024）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`fft`
> 版本（文中）：MATLAB R2023a `xcorr` / `xcorr2`（内部用 FFT）


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Identification of Microbial Strains via 2D Cross-Correlation of LC-MS Data |
| 作者 | Collins TJ, Muste C, Owens KG |
| 期刊/年 | J Am Soc Mass Spectrom. 2024 |
| DOI | 10.1021/jasms.4c00101 |
| PMID / PMC | 38742647 / PMC11197091 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/fft/10.1021_jasms.4c00101__collins-2024-2d-xcorr.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/fft/10.1021_jasms.4c00101__collins-2024-2d-xcorr.html` |
| PDF 类型 | `pmc_html_archive` |

Wong 2005 FFT-CC 色谱对齐（DOI 10.1021/ac050619p）在 Unpaywall 为 green（Unimore IRIS），本机 Cloudflare 403。本卡改用 PMC OA 的 LC-MS **二维**互相关（正文写明用 FFT 算互相关），任务是菌株鉴定不是峰表 RT 平移。不要把本文数字当成 Wong 分段 FFT 对齐。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | MATLAB 二维互相关（`xcorr2`）打分酵母分离株 LC-MS |
| 本文实际做了什么 | 峰表分箱成均匀阵列 → FFT 互相关 → 与菌株参考比较 |
| 适用数据 | 酵母肽段 LC-MS；RT 约 4–54 min，m/z 400–1450 |
| 不适用范围 | 不是 numpy 一维 TIC/峰密度 FFT 平移；未写 max_shift=200 |

## 流程总览（本文）

```text
肽段峰表
→ 均匀分箱阵列（0.1 min × 1 Da）
→ 可选强度归一化到基峰 100
→ 按菌株平均得到参考阵列
→ FFT / xcorr2 二维互相关打分
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| RT 分箱 | 阵列 | min | **0.1** | 增量 0.1 min；阵列 0.0–60.0 min → 601 行 | literature_example |
| m/z 分箱 | 阵列 | Da | **1** | 400–1500 → 1101 列 | literature_example |
| 阵列尺寸 | 阵列 | — | **601 × 1101** | 对应上述范围 | literature_example |
| MCP `rt_bin_width` | 一维 RT 直方图 | s | not_reported | 本文是 0.1 **分钟** 的 2D 分箱，不是 MCP 的 2 秒 | not_reported |
| MCP `max_shift` | 最大平移 | s | not_reported | 未限制一维最大位移 200 | not_reported |
| 参考 | 菌株参考 | — | 每菌株 6 张阵列 **逐元素平均**（归一化与非归一化各一份） | 10 个参考（5 株 × 2） | literature_example |
| 实现 | 互相关 | — | MATLAB **xcorr / xcorr2**；正文写常用 **FFT** 加速 DFT | 不是手写 numpy 一维 rfft | literature_example |
| 强度 | 归一化 | — | 可选归一到 **基峰 100** | 与未归一化参考分开建 | literature_example |

## 模块与参数

### 1. 分箱

- 30 张 3D 色谱分箱后峰数平均减少 4.3±1.1%。
- 示例 S-33：8981→8570 非零峰。

### 2. 与 MCP FFT 对齐的差别

- MCP 是一维 RT 直方图 FFT 互相关估计整体平移。本文是 2D（RT×m/z）相关用于分类。

## 使用边界

- **不要把 MCP `rt_bin_width=2` / `max_shift=200` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`peak_alignment_fft`（keyword `FFT-based`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| RT 0.1 min 分箱 | `rt_bin_width`（单位/维度不同） |
| 未写一维最大位移 | `max_shift` |
| 菌株平均参考 | `reference_file` |

## 参考

- DOI: 10.1021/jasms.4c00101
- 本地：`pdf/fft/10.1021_jasms.4c00101__collins-2024-2d-xcorr.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：RT.1min×1Da、601×1101、MATLAB R2023a二维菌株参考；本地一维RT平移related。
- 来源定位：Data Analysis / binning and cross-correlation; Methods; Fig.1。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/collins-2024-2d-xcorr.xml`；SHA-256 `51650740156053f52a70d103905c5c30b14c841a6758b37970b6be3c45e52d16`（primary_article）。
- 仍缺：单位0.1min=6s只是转换，不使2D鉴别成为1D对齐方法；max_shift未知。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`peak_alignment_fft`（`input_dir`,`output_dir`,`rt_bin_width`,`max_shift`,`reference_file`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
