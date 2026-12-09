---
name: harwood-2023-blink
description: >
  从 Harwood 2023 BLINK 论文提取的 MS/MS cosine 快速打分参数。
  当提到 BLINK、bin width、kernel tolerance、MatchMS cosine、matching ions 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41598-023-40496-9"
---

# BLINK：无对齐的 MS/MS cosine 打分（2023）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 通用 cosine/Jaccard/entropy/模型匹配器继续留在未注册 Python 备份；不能把它们改称 GNPS 的 method 或 library_match operation。当前 GNPS 仅有 library_search、classical_network、fbmn、annotation_propagation，各自输入与真实算法独立核对。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`blink`
> 版本（文中）：Python3，GitHub `biorack/blink`；未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | BLINK enables ultrafast tandem mass spectrometry cosine similarity scoring |
| 作者 | Harwood TV, Treen DGC, Wang M, de Jong W, Northen TR, Bowen BP |
| 期刊/年 | Sci Rep. 2023;13:13462 |
| DOI | 10.1038/s41598-023-40496-9 |
| PMID / PMC | 37596301 / PMC10439109 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/blink/10.1038_s41598-023-40496-9__harwood-2023-blink.pdf` |
| PDF 类型 | `publisher`（Scientific Reports CC-BY） |

面上项目库匹配工具点名 BLINK。MCP 注释里曾误连到无关 DOI `10.1038/s42256-020-00234-6`；本文才是 BLINK 方法文。本文是 **cosine 向量化实现**，不是后续 REM-BLINK 随机森林权重。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | BLINK：把谱图离散到 m/z 箱，用均匀核扩展容差，稀疏矩阵乘法同时算 cosine 与匹配峰数 |
| 本文实际做了什么 | 与 MatchMS / Flash entropy 比速度与一致性；给出默认 bin width 与 kernel 容差 |
| 适用数据 | GNPS All-GNPS（截至 2022-01-17）与 Berkeley Lab GNPS 库； tandem MS/MS |
| 不适用范围 | 低分辨、需很宽容差时作者建议改用传统逐峰对齐；本文不做结构注释 |

## 流程总览（本文）

```text
解析 query / reference 的 m/z 与强度
→ 按 bin width 把 m/z 编成整数箱（默认 0.001 Da）
→ 可选：按前体 m/z（或用户给定质量差）平移做 analog
→ 强度单位向量归一化
→ 对较小的一方做 kernel 模糊（默认容差 0.01 Da）
→ 稀疏矩阵乘法得到 cosine 与匹配离子数
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| bin width | 离散化 | Da | **0.001**（文中 default；benchmark 也用此值） | 把 m/z 编成整数箱；作者建议按仪器可靠精度选；图 3 虚线为推荐 0.001 | literature_example |
| kernel / tolerance | 峰匹配 | Da | **0.01**（default）；与 MatchMS 比时 BLINK 用 0.01、MatchMS 用 0.009 | 真实容差 ≈ tolerance − bin width | literature_example |
| 相似判定 cutoff | 评价 | — | cosine **≥ 0.7** 且匹配离子 **≥ 6** | 作者写 these values were chosen because they are commonly used in the field | literature_example |
| 噪声过滤 | 预处理 | — | 去掉 **< 1%** 基峰、m/z **大于前体** 的离子、强度为 0 的离子 | 加速与改善打分 | literature_example |
| 强度变换 | 预处理 | — | **平方根** | 与 MatchMS 对照时使用 | literature_example |
| MCP `min_predicted_score` | REM 分数 | — | not_reported | 本文只算 cosine，没有 RF predicted score / 0.005 | not_reported |
| MCP `top_k` | 报告条数 | — | not_reported | 本文做全对全打分，无 top_k=3 | not_reported |
| MCP `mz_tol_da` | 容差 | Da | 对应本文 **0.01** kernel（不要把 MCP 默认再抄一遍当“另一来源”） | 见上 | literature_example |
| MCP `precursor_mz_tol_da` | 前体窗 | Da | not_reported | analog 只写“可按前体差平移”，无数字 | not_reported |
| MCP `ion_mode` | 极性 | — | not_reported | 评价未按正负离子拆模型 | not_reported |

## 模块与参数

### 1. 离散化与核

- 默认 bin width 0.001 Da；大于 0.001 速度收益递减，小于 0.0001 更贴 MatchMS 但更慢。
- bin width 不能超过 tolerance。

### 2. 与 MatchMS 的一致性

- 24,708 张被 MatchMS 判为 similar 的谱，BLINK 同样判为 similar。
- 真阳性分数平均差 0.0004，匹配峰数平均差 0.06。
- 容差变宽时 BLINK 会把容差内所有离子计入，分数会偏高。

## 使用边界

- 表中数字属于 GNPS 库谱的速度/一致性实验。
- 不要把 0.7 / 6 峰当成 BLINK 算法内部阈值；那是评价时的“similar”定义。
- **不要把 MCP `min_predicted_score=0.005` / `top_k=3` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`library_match_blink`（优先 REM-BLINK 权重，失败回退 cosine）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| kernel 0.01 Da | `mz_tol_da` |
| 未写 | `min_predicted_score`, `top_k`, `precursor_mz_tol_da`, `ion_mode`, 权重路径 |
| cosine≥0.7 / ≥6 峰 | **不要**当作 REM 分数阈值 |
| 签名未在本文出现 | `reference_path` |

## 参考

- DOI: 10.1038/s41598-023-40496-9
- 本地：`pdf/blink/10.1038_s41598-023-40496-9__harwood-2023-blink.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：bin0.001Da、kernel0.01Da、真实容差kernel-bin、1%去噪/sqrt、0.7与6峰仅评测；本地REM预测分数不是BLINK原方法。
- 来源定位：Methods / Implementation; Speed benchmarking and similarity agreement; Results Fig.3。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/harwood-2023-blink.xml`；SHA-256 `7f097e6451b0117a06b997fdae5deb254d0bfbd0c4eeb97a11c075ec220cd2a7`（primary_article）。
- 仍缺：REM训练模型与论文cosine算法为组件关系；低分辨宽容差下分数与精确匹配可分歧。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`library_match_blink`（`input_dir`,`output_dir`,`reference_path`,`blink_pos_model`,`blink_neg_model`,`ion_mode`,`min_predicted_score`,`top_k`,`mz_tol_da`,`precursor_mz_tol_da`,`precursor_mass_policy`,`precursor_ppm_tolerance`,`precursor_mass_parameter_source`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
