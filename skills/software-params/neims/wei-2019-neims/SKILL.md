---
name: wei-2019-neims
description: >
  从 Wei 2019 NEIMS 论文提取的 ECFP、双向 MLP 与 NIST 2017 EI 谱预测设置。
  当提到 NEIMS、ECFP、electron ionization、NIST 2017、bidirectional MLP 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 占位默认填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1021/acscentsci.9b00085"
---

# NEIMS：神经网络预测电子电离质谱（2019）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`neims`
> 版本（文中）：NEIMS；代码 https://github.com/brain-research/deep-molecular-massspec；文中未写包版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Rapid Prediction of Electron–Ionization Mass Spectrometry Using Neural Networks |
| 作者 | Wei JN, Belanger D, Adams RP, Sculley D |
| 期刊/年 | ACS Cent Sci. 2019;5(4):700–708 |
| DOI | 10.1021/acscentsci.9b00085 |
| PMID / PMC | 31041390 / PMC6487538 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/neims/10.1021_acscentsci.9b00085__wei-2019-neims.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/neims/10.1021_acscentsci.9b00085__wei-2019-neims.html` |
| PDF 类型 | `pmc_html_archive`（ACS PDF 本机 403；参数来自 PMC / EuropePMC 全文） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | NEIMS：由分子结构预测 **EI-MS** 强度向量，用来扩充谱库 |
| 本文实际做了什么 | 在 NIST 2017 上训练/评测；与 CFM-EI、线性回归比较库检索 recall |
| 适用数据 | **GC/EI-MS** 小分子；输出为整数 m/z bin 上的强度 |
| 不适用范围 | 与仓库 LC–MS/MS ESI 场景不符；MCP 为受限未实现。不要把加权余弦库检索当成 LC-MS/MS 工具参数 |

## 流程总览（本文）

```text
分子结构
→ RDKit 加性 ECFP（长度 4096，半径 2）
→ MLP（最优：7 层 × 2000 节点，残差，ReLU，dropout 0.25）
→ 双向预测：从低 m/z 正向 + 从分子质量反向，sigmoid gating
→ 整数 m/z bin 强度向量
→ 可选：把预测谱并入 NIST 2017 主库，对 replicates 查询做加权余弦库匹配
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 指纹 | 表示 | — | 加性 **ECFP**，长度 **4096**，半径 **2** | RDKit；记录子结构频次而非仅 0/1 | literature_example |
| 谱离散化 | 输出 | Da | **整数 m/z bin**（NIST 提供的粒度） | 回归每个 bin 的强度 | literature_example |
| MLP 结构 | 网络 | — | 超参搜索后：**7 layers × 2000 nodes**，层间残差，**ReLU**，**dropout 0.25** | Vizier 调参 | literature_example |
| 优化 | 训练 | — | **Adam**；**100 000** steps，**batch size 100** | SGD + Tensorflow | literature_example |
| 双向头 | 网络 | — | forward + reverse（从分子质量往回预测中性丢失区） | 改善高 m/z | literature_example |
| 训练损失 | 训练 | — | 按库检索加权余弦同形式加权的 **modified MSE** | 大碎片权重大 | literature_example |
| 训练数据 | 数据 | 谱数 | NIST 2017 Main Library **240 942** 张谱（与 replicates 分子不重叠） | 评测用 NIST 2017 replicates | literature_example |
| 库检索度量 | 评价 | — | 质谱软件常用的 **weighted cosine**（文中 Eq. 1，按 m/z 加权） | 评价任务，不是 LC-MS MCP | literature_example |
| 库检索 recall@1 / @10 | 评价 | % | NEIMS **54.3 / 92.7**；NIST 14 参考库 77 / 99；CFM-EI 42.6 / 89 | Table 1，NIST 17 任务 | literature_example |
| 单谱预测耗时 | 评价 | ms | NEIMS **0.47 ms**；CFM-EI ~300 000 ms | 同表 | literature_example |
| 质量过滤 | 库检索 | Da | 可选：只保留与 query **差几个 Dalton** 的候选 | 正文未给具体 Dalton 数 | not_reported |
| 未注册 Python 备份超参 | — | — | 无 | `neims_annotation_impl` 仅 `input_dir`/`output_dir` | not_reported |

## 模块与参数

### 1. 这是 EI 谱预测，不是 ESI-MS/MS 注释

- MCP 已写明场景不匹配且官方预训练权重未随系统发布。
- 加权余弦、NIST 2017 都是 **EI 库检索评测**，不能当成 `library_match_*` 的 LC-MS 阈值。

### 2. 结构数字以正文为准

- 4096 / radius 2 / 7×2000 / dropout 0.25 / 100k steps / batch 100 都写在 Methods/Results。

## 使用边界

- 表中数字属于 NIST 2017 EI 评测。
- 不要把 recall@1=54.3% 当成注释置信度截断。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`neims_annotation`（`neims_annotation_impl`，受限未实现）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 结构→EI 谱 | MCP **无**超参（仅目录） |
| 输入 / 输出目录 | `input_dir`, `output_dir` |

## 参考

- DOI: 10.1021/acscentsci.9b00085
- 本地：`pdf/neims/10.1021_acscentsci.9b00085__wei-2019-neims.pdf` + `.html`
- 面上项目文献 [46]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：EI/ECFP4096 radius2、7×2000/ReLU/dropout.25、Adam100000/batch100、240942NIST2017与结果标例。
- 来源定位：Methods / network and fingerprints; Library Matching; Table1。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/wei-2019-neims.xml`；SHA-256 `da9d530dcbed1a01828963416f3a621afff7d05d1c1f0680da7560960f015ce5`（primary_article）。
- 仍缺：LCMS ESI场景不适用，当前MCP显式受限；训练参数不可注入IO-only工具。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`neims_annotation`（`input_dir`,`output_dir`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
