---
name: giorgino-2009-dtw
description: >
  从 Giorgino 2009 JSS dtw 包论文提取的动态时间规整参数。
  当提到 DTW、dtw package、Sakoe-Chiba、window.size、symmetric2、带状 DTW 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.18637/jss.v031.i07"
---

# DTW：R 包 dtw 的动态时间规整（2009）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`dtw`
> 版本（文中）：R 包 `dtw`；正文与 Table 1 明确 **1.13-1**


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Computing and Visualizing Dynamic Time Warping Alignments in R: The dtw Package |
| 作者 | Giorgino T |
| 期刊/年 | J Stat Softw. 2009;31(7):1–24 |
| DOI | 10.18637/jss.v031.i07 |
| PMID / PMC | — / —（Journal of Statistical Software diamond OA） |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/dtw/10.18637_jss.v031.i07__giorgino-2009-dtw.pdf` |
| PDF 类型 | `publisher`（JSS） |

Agent B keyword `DTW-based` 对应 numpy 带状 DTW。Wong/Tengstrand 等 LC-MS 方法文无合法全文；本卡用同一算法族的 OA 方法学论文（R `dtw`），不是 LC-MS 峰表专用协议。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | R 包 `dtw`：计算并可视化 DTW 对齐 |
| 本文实际做了什么 | 统一步模式、窗口约束、端点约束与局部距离；ECG 示例 |
| 适用数据 | 一般一维时间序列（语音/ECG 等） |
| 不适用范围 | 未给出 LC-MS 保留时间分箱宽度；示例 `window.size=2` 只用于画 Sakoe-Chiba 示意图 |

## 流程总览（本文）

```text
查询序列 vs 参考序列
→ 局部距离（默认欧氏）
→ 步模式（默认 symmetric2）
→ 可选全局窗口（Sakoe-Chiba / 斜带 / 自定义）
→ 可选开放端点（open.begin / open.end）
→ 动态规划得最优规整路径与累计距离
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 默认对齐 | `dtw()` | — | **全局对齐、无窗口、symmetric 局部连续性、欧氏局部距离** | 第 2 节默认调用 | literature_example |
| 步模式 | 局部斜率 | — | 默认 **symmetric2**（Sakoe-Chiba 1978 symmetric P=0） | 也提供 symmetric1、asymmetric、Rabiner-Juang | literature_example |
| `window.type` | 全局约束 | — | 默认无窗口；可选 `"sakoechiba"` 等 | `|φx(k)−φy(k)| ≤ T0` | literature_example |
| `window.size`（T0） | Sakoe-Chiba 带宽 | 采样点 | 示意图用 **2**（query=13, reference=17 的退化例） | 最大允许绝对时间偏差；过窄则 (N,M) 落在带外无解 | literature_example |
| MCP `dtw_max_shift` | 带状约束 | RT 单位 | not_reported | 正文没有 200；T0 单位是序列下标不是秒 | not_reported |
| MCP `rt_bin_width` | 分箱 | s 或 min | not_reported | 输入已是一维序列，无 LC-MS 分箱 | not_reported |
| `open.begin` / `open.end` | 端点 | — | 子序列匹配时两者 **TRUE**（OBE-DTW） | 放松端点约束 | literature_example |
| 局部距离 | 代价 | — | 默认 **Euclidean** | 可改 | literature_example |

## 模块与参数

### 1. 窗口

- Sakoe-Chiba 带在 N≈M 时合适；\|N−M\|>T0 时全局对齐无解。
- `slantedBandWindow` 沿 (1,1)→(N,M) 斜对角，宽度 T0。

### 2. 与 LC-MS 工具的差别

- 本文不是峰表对齐协议。把 T0=2 的示意图数字套到代谢组保留时间会错。

## 使用边界

- 表中数字属于 JSS 方法说明与 ECG 示例。
- **不要把 MCP `rt_bin_width=2` / `dtw_max_shift=200` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`peak_alignment_dtw`（keyword `DTW-based`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| Sakoe-Chiba T0 | `dtw_max_shift`（单位不同） |
| 未写分箱 | `rt_bin_width` |
| 参考序列 | `reference_file` |

## 参考

- DOI: 10.18637/jss.v031.i07
- 本地：`pdf/dtw/10.18637_jss.v031.i07__giorgino-2009-dtw.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：dtw1.13-1、默认symmetric2/global/no-window/Euclidean；图window2下标13×17；与本地numpy带状DTW是组件。
- 来源定位：§2; §3 / step patterns and windowing; Table1。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/giorgino-2009-dtw.pdf`；SHA-256 `61000a2af4ff5801996de4ee619d1602b98e7c17f254a8f7ad0812fb43c0e647`（primary_article）。
- 仍缺：窗口size单位采样下标，当前dtw_max_shift是RT；未桥接代价/归一化/步模式不能直接照抄。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`peak_alignment_dtw`（`input_dir`,`output_dir`,`rt_bin_width`,`dtw_max_shift`,`reference_file`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
