---
name: duehrkop-2015-csifingerid
description: >
  从 Dührkop 2015 CSI:FingerID 论文提取的碎片树 + 指纹检索参数（SIRIUS 结构检索核心）。
  当提到 CSI:FingerID、SIRIUS、PubChem 指纹检索、10 ppm / 0.002 Da 碎片树时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1073/pnas.1509788112"
---

# CSI:FingerID：用 MS/MS 检索结构库（2015）

## 当前执行接口与历史备份

当前入口仅声明路线；输入/输出资产与资源路径需由本次计划绑定，参数表里的未知值不自动注入。

```yaml
identification_sirius:
  parameters: {}
```

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前同一 SIRIUS CLI 路线入口为 `identification_sirius`：顶层 input_dir/output_dir，profile/database/timeout/sirius_bin 放在 parameters。仍需真实可执行程序、账户与相应服务，注册不证明资源可用。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`sirius`
> 版本（文中）：CSI:FingerID（www.csi-fingerid.org）；碎片树来自 SIRIUS 体系（refs 22, 33）。**不是** SIRIUS 4（2019，无 OA）


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Searching molecular structure databases with tandem mass spectra using CSI:FingerID |
| 作者 | Dührkop K, Shen H, Meusel M, Rousu J, Böcker S |
| 期刊/年 | Proc Natl Acad Sci USA. 2015;112(41):12580–12585 |
| DOI | 10.1073/pnas.1509788112 |
| PMID / PMC | 26392543 / PMC4611636 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/sirius/10.1073_pnas.1509788112__duehrkop-2015-csifingerid.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/sirius/10.1073_pnas.1509788112__duehrkop-2015-csifingerid.html` |
| PDF 类型 | `pmc_html_archive`（PNAS OA；出版社 PDF/SI 本机 403，参数来自 PMC 全文含 SI Methods） |

面上 [42] SIRIUS 4 `10.1038/s41592-019-0344-8` 无合法 OA。本卡用结构检索核心方法 CSI:FingerID。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | CSI:FingerID：算碎片树 → 多核 SVM 预测分子指纹 → 在 PubChem 等结构库打分排序 |
| 本文实际做了什么 | 在 Agilent + GNPS（N=5923）和 MassBank 独立集上对比 FingerID / CFM-ID / MetFrag / MAGMa / MIDAS |
| 适用数据 | 正离子 CID；GNPS 为 Agilent Q-TOF ESI；质量 <1010 Da；PubChem 检索 |
| 不适用范围 | MCP `profile=orbitrap` 本文未写；评价谱是 Q-TOF 不是 Orbitrap 仪器档 |

## 流程总览（本文）

```text
MS/MS → 碎片树（ILP + MAP 打分；10 ppm / 0.002 Da）
→ 对训练集算多种谱/树核，多核学习
→ SVM 预测 1415 维指纹（从 PubChem CACTVS 881 + Klekota–Roth 等筛选）
→ 与结构库候选指纹打分（含 Platt / 最大似然 refinement）
→ 按分数排序（评价也报告 top-5）
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 检索库 | 打分阶段 | — | **PubChem**（主评价）；另有 biocompound biodatabase | 文中反复 searching PubChem | literature_example |
| 碎片树质量偏差 | 树计算 | ppm / Da | **10 ppm**（相对）且 **0.002 Da**（绝对） | maximal allowed mass deviation | literature_example |
| 前体质量精度过滤 | 训练集 | ppm | 母离子 **10 ppm or better** | GNPS 过滤 | literature_example |
| 质量上限 | 训练集 | Da | **< 1010** | GNPS | literature_example |
| 最少峰 | 谱过滤 | 峰 | **≥ 5** 个相对强度 **> 2%** | 否则丢弃 | literature_example |
| 极性 | 数据 | — | **positive mode** | 训练与 MassBank 独立集 | literature_example |
| 树强度覆盖 | 树先验 | — | 至少解释 **90%** 可分解峰强度；先验从 e^(−0.5) 起倍增 | 动态 tree size | literature_example |
| 可学习指纹维 | 预测 | bit | **1415**（从更多候选筛出） | CACTVS 881 + Klekota–Roth 等 | literature_example |
| 训练规模 | 学习 | 化合物 | 合并集 **6258**；10-fold CV 时 90%≈原设置 | Fig. 5 | literature_example |
| PPKr 去噪 | 核 | ppm | 对母分子式 **20 ppm** 内无解释的峰当噪声去掉 | SI | literature_example |
| MCP `profile` | SIRIUS 仪器档 | — | not_reported | 无 orbitrap；谱是 Q-TOF | not_reported |
| MCP `timeout` | 运行 | s | not_reported | 无 7200 | not_reported |
| MCP `database` | 结构库 | — | 对应本文 **PubChem** | 见上 | literature_example |
| SIRIUS 6 登录 | 工程 | — | not_reported | 2015 年无此设置 | not_reported |

## 模块与参数

### 1. 碎片树

- ILP + Böcker 等 MAP 打分；10 ppm 与 0.002 Da 同时作为最大偏差。
- 动态加大 tree-size 先验直到解释 ≥90% 强度。

### 2. 指纹检索

- 主结果：合并集搜 PubChem 正确率 34.4%（runner-up FingerID 13.8%）；top-5 为 63.5%。
- 独立 MassBank：搜 PubChem 39.5%。

## 使用边界

- 不要把 Q-TOF + 10 ppm 树偏差当成 Orbitrap `profile`。
- SI 细节若只在 PMC HTML 里出现，以本地 HTML 为准。
- **不要把 MCP `timeout=7200` / `profile=orbitrap` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`sirius_annotation`（现代 SIRIUS CLI，分子式+结构）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| PubChem 检索 | `database=pubchem` |
| 仪器档 | `profile`（本文未写 orbitrap） |
| 未写 | `timeout`, `sirius_bin` |

## 参考

- DOI: 10.1073/pnas.1509788112
- 本地：`pdf/sirius/10.1073_pnas.1509788112__duehrkop-2015-csifingerid.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：10ppm/.002Da、≥5且>2%峰、positive/<1010Da、90%强度、1415指纹/6258训练、PPKr20ppm；PubChem。
- 来源定位：Methods / fragmentation trees, data filtering, fingerprints; PPKr。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/duehrkop-2015-csifingerid.html`；SHA-256 `81a8b5fa207ac69692c8ce7dc73955d6c3165a02db6135bcf2834e9119eaf35e`（primary_article）。
- 仍缺：现代SIRIUS6 profile/login不在2015论文；10ppm/.002未暴露于当前MCP。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`sirius_annotation`（`input_dir`,`output_dir`,`profile`,`database`,`timeout`,`sirius_bin`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
