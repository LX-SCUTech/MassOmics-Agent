---
name: schmid-2021-iimn
description: >
  从 Schmid 2021 IIMN 论文提取的离子身份分子网络参数。
  当提到 E-SGMN、IIMN、离子身份网络、峰形 Pearson、GNPS 加合物折叠时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41467-021-23953-9"
---

# E-SGMN：GNPS 离子身份分子网络 IIMN（2021）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`e-sgmn`
> 版本（文中）：IIMN 工作流（MZmine 特征分组 + GNPS）；未写死 GNPS 小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Ion identity molecular networking for mass spectrometry-based metabolomics in the GNPS environment |
| 作者 | Schmid R, Petras D, Nothias L-F 等 |
| 期刊/年 | Nat Commun. 2021;12:3832 |
| DOI | 10.1038/s41467-021-23953-9 |
| PMID / PMC | 34158495 / PMC8219731 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/e-sgmn/10.1038_s41467-021-23953-9__schmid-2021-iimn.pdf` |
| PDF 类型 | `publisher`（Nature Communications gold OA） |

Wang/Chen 等 2025 E-SGMN（Anal Chem，大连化物所）closed，MCP 写明无公开代码。本卡用真实的 **结构/离子身份引导分子网络** gold OA 文 IIMN。FBMN/GNPS/MolNetEnhancer 已有独立卡，**不要**与那些 DOI 复用。本文不是 2025 E-SGMN。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | IIMN：MS1 峰形相关 + 离子身份库，叠到 FBMN 的 MS2 网络上 |
| 本文实际做了什么 | 柱后盐输液验证；24 个公开数据集；可折叠 IIN 降冗余；导出 IIMN 谱库 |
| 适用数据 | LC-MS2 DDA + 特征表（MZmine 等）上传 GNPS |
| 不适用范围 | 24 套数据的完整处理参数在 SI/Table；本地无 SI 的标 not_reported |

## 流程总览（本文）

```text
特征检测与对齐
→ RT 窗 + 峰形/峰高相关分组
→ 离子身份库（加合物 × 源内修饰 × 多聚体上限）匹配 m/z
→ 上传 GNPS：MS2 谱网络 + IIN 边
→ 可选把同一化合物的离子身份折叠成一个节点
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 峰形相关 | 特征分组 | Pearson | **≥0.85**，至少 **5** 个点、峰两侧各 **2** 点 | 文中写偏爱 Pearson，也可用余弦 | literature_example |
| 峰高相关 | 跨样本 | Pearson | **≥0.6**，至少 **3** 个点 | 可选；电离条件变则应关掉 | literature_example |
| RT 容差 | 分组 | min | **0.1** | 一对特征分组 | literature_example |
| 强度重叠 | 分组 | % | 至少 **50%** 重叠，且至少 **2** 个样本（不含填缝） | 与 RT 窗一起 | literature_example |
| 离子身份 m/z 容差 | IIN | Da 或 ppm | **0.001 m/z 或 10 ppm** | 特征对与离子身份对匹配 | literature_example |
| 多聚体上限 | 身份库 | — | 初始 **2 M**；迭代加更多加合物时仍为 2 M | 用户参数 | literature_example |
| 初始加合物列表 | 身份库 | — | [M+H]+, [M+Na]+, [M+NH4]+, [M−H+2Na]+, [M+2H]2+, [M+H+Na]2+ | 验证/主流程示例 | literature_example |
| 源内修饰 | 身份库 | — | [M−H2O], [M−2H2O] | 与加合物组合填库 | literature_example |
| 库检索余弦 | 谱库 | — | 高置信 **>0.9**；另文库构建示例 **0.6**（与 min matched peaks=3 一起出现） | 不同小节任务不同 | literature_example |
| MCP 数值超参 | E-SGMN | — | not_reported | MCP 仅 `input_dir` / `output_dir` | not_reported |

## 模块与参数

### 1. 分组过滤

- 扫描点 <5 时建议改采集或关闭峰形相关。
- 峰高相关要求同一研究电离条件稳定；柱后加盐验证时关掉峰高相关。

### 2. 与已有 GNPS/FBMN 卡的分工

- 本卡只抽 **离子身份层**（IIN）数字。
- MS2 网络 cosine/TopK 的通用 GNPS 规则见 `gnps` / `fbmn` 卡，不要把那些 DOI 写成本文。

## 使用边界

- 0.85 / 0.1 min / 10 ppm 属于该文 Methods 的示例流程，不是 2025 E-SGMN。
- MCP 工具显式报「无公开实现」，本卡只供规划对照，不能当成可执行默认。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`e_sgmn_annotation`（keyword `E-SGMN`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| IIMN 工作流 | 任务同类（离子/结构引导网络注释） |
| 无 | MCP 无数值签名 |

## 参考

- DOI: 10.1038/s41467-021-23953-9
- 本地：`pdf/e-sgmn/10.1038_s41467-021-23953-9__schmid-2021-iimn.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：目标PMC8219731非旧肺癌PMC8211846；shape≥.85,5points,edge2；height≥.6,3points；RT.1min/10ppm有各自场景；非E-SGMN。
- 来源定位：Methods / Feature correlation and ion identity networks; Fig.6; library generation。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/schmid-2021-iimn.xml`；SHA-256 `93b27272d335653384b7b325a8a51af0379c7c13555bdeafa5e7dbf249308800`（primary_article）。
- 仍缺：IIMN不能证明E-SGMN可执行；目标E-SGMN官方实现/权重仍缺。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`e_sgmn_annotation`（`input_dir`,`output_dir`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
