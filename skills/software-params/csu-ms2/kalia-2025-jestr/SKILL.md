---
name: kalia-2025-jestr
description: >
  从 Kalia 2025 JESTR 论文提取的谱–分子联合嵌入排序参数。
  当提到 CSU-MS2、JESTR、联合嵌入、候选分子 rank@1、谱分子余弦时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1093/bioinformatics/btaf354"
---

# CSU-MS2：JESTR 联合嵌入空间候选排序（2025）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`csu-ms2`
> 版本（文中）：JESTR；代码 https://github.com/HassounLab/JESTR1/ ；本轮已核查 SI S1/S2/Table S1，快照见本卡来源审核段


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | JESTR: Joint Embedding Space Technique for Ranking candidate molecules for the annotation of untargeted metabolomics data |
| 作者 | Kalia A, Chen YZ, Krishnan D, Hassoun S |
| 期刊/年 | Bioinformatics. 2025;41(7):btaf354 |
| DOI | 10.1093/bioinformatics/btaf354 |
| PMID / PMC | 40574677 / PMC12233093 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/csu-ms2/10.1093_bioinformatics_btaf354__kalia-2025-jestr.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/csu-ms2/10.1093_bioinformatics_btaf354__kalia-2025-jestr.html` |
| PDF 类型 | `pmc_html_archive`（gold OA 的 OUP PDF 本机 403；参数来自 PMC HTML） |

Xie 2025 CSU-MS2（Anal Chem）closed。MCP Python 备份（未注册 MCP）：`csu_ms2_annotation` 几乎无数值超参（`timeout=7200`），依赖 `CSUMS2_HOME`。本卡用同为「未知谱 → 候选结构排序 / 联合嵌入」的 gold OA 文 JESTR。**不是** 中南大学 CSU-MS2 原文。不要把 MCP 超时写进文献表。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | JESTR：分子 GCN 编码器 + 谱编码器 → 联合空间，用余弦排候选 |
| 本文实际做了什么 | NPLIB1 / NIST2020 / MoNA / MassSpecGym；对比 ESP、MIST、CMSSP |
| 适用数据 | 有候选集的 MS/MS（PubChem 分子式匹配或 MassSpecGym 质量/分子式候选） |
| 不适用范围 | 超参已按 SI S1/S2/Table S1补学习率/温度等；该表未报告的层宽保持未知 |

## 流程总览（本文）

```text
谱 → 谱编码器嵌入
分子图 → GCN → pooling → 两层全连接 → 分子嵌入
→ CMC 对比学习（余弦 + 温度）把匹配对拉近
→ 可选：用训练集候选做正则
→ 查询时对候选算嵌入余弦，按 rank@k 排序
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 排序分数 | 推断 | — | **余弦相似度**（温度调制）；也对比过点积 | 联合空间即可，不必再学排序头 | literature_example |
| 分子编码器 | 架构 | — | **GCN** + pooling + **两层**全连接 | 节点聚合后得到分子嵌入 | literature_example |
| 正则 | 训练 | — | 用训练分子的候选集微调；rank@1 相对无正则提升 **0.51%–37.05%** | 每 batch 取最相似候选、按 epoch 顺序 | literature_example |
| 候选集大小 | 数据 | 个 | PubChem 分子式匹配：目标平均 **1322–2494**；正则用 **1390–2322** | 除 MassSpecGym 外 | literature_example |
| MassSpecGym rank@1 | 结果 | — | 按质量候选 **15.62%**；按分子式 **11.85%** | 相对 ESP/MIST 的改进见正文 | literature_example |
| NIST2020 | 结果 | — | rank@1 相对 MIST **+83.8%**（文中百分比改进） | 不是超参 | literature_example |
| 损失权重日程 | 训练 | — | 前 **97%** epoch：α=1、β=0；后 **3%**：α=0.9、β=0.1 | Methods §2.3；这是正则损失权重变化，**不是学习率变化** | literature_example |
| 温度 / batch / 学习率 | 损失/训练 | — | **τ=0.05**，batch=k_aug=**32**，Adam学习率 **5e-4**，early-stopping **80 epochs** | SI S1、S2 Table S1；隐层宽未在该表报告 | literature_example |
| MCP `timeout` | 运行 | s | not_reported | 没有写成 7200 | not_reported |

同文对照实验（**不是 JESTR 超参**）：MIST 训练 500 epoch、学习率 0.00057、batch 32。不要写入 CSU-MS2 MCP。

## 模块与参数

### 1. 对比学习

- CMC / InfoNCE：匹配谱–分子对余弦高，非匹配低。
- 温度控制非匹配对的推开强度。

### 2. 与 CSU-MS2 MCP 的差别

- MCP 只调外部仓库与超时；本文数字属于 JESTR 训练/评测。
- 不要把 GitHub `tingxiecsu/CSU-MS2` 的代码默认当成本文。

## 使用边界

- rank@k 是该文数据集上的结果，不是鉴定分数阈值。
- **不要把 MCP `timeout=7200` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`csu_ms2_annotation`（keyword `CSU-MS2`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 联合嵌入排序 | 外部 CSU-MS2/JESTR 类模型的任务形态 |
| 未写超时 | `timeout` |
| 仓库路径 | `repo_home` / `CSUMS2_HOME` |

## 参考

- DOI: 10.1093/bioinformatics/btaf354
- 本地：`pdf/csu-ms2/10.1093_bioinformatics_btaf354__kalia-2025-jestr.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：GCN+谱MLP联合余弦排序；97/3%是loss权重；SIτ.05,batch32,k_aug32,LR5e-4,early-stop80；非CSU-MS2。
- 来源定位：Methods §2.1–2.3; SI S1; S2 Table S1。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/kalia-2025-jestr.xml`；SHA-256 `c1baa61950d77983d0d08098d88b690bd30693c6c7417fdcec8c9a763101b111`（primary_article）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/kalia-2025-jestr.si.zip`；SHA-256 `8544994f2d16e3647d43dd28329b9d0c9ec9b1b1c9a13b8a8f037368c89aa9f0`（supplement）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/kalia-2025-jestr__btaf354_supplementary_data.pdf`；SHA-256 `247d7e6ea487e9894a3cf16c5d403ab718d68785162dc3bac3c558c4d3e91e34`（supplement）。
- 仍缺：SI S1写1000停止、runtime Table S2例800 epochs，不能把1000视为每运行实际值；隐层宽此SI未列。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`csu_ms2_annotation`（`input_dir`,`output_dir`,`repo_home`,`timeout`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
