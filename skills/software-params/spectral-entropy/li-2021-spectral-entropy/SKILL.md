---
name: li-2021-spectral-entropy
description: >
  从 Li 2021 谱熵论文提取的去噪、离子匹配容差、加权公式与库检索 FDR 阈值。
  当提到 spectral entropy、entropy similarity、Shannon、S<3、加权熵、0.75 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41592-021-01331-z"
---

# 谱熵：优于点积的小分子 MS/MS 相似度（2021）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 通用 cosine/Jaccard/entropy/模型匹配器继续留在未注册 Python 备份；不能把它们改称 GNPS 的 method 或 library_match operation。当前 GNPS 仅有 library_search、classical_network、fbmn、annotation_propagation，各自输入与真实算法独立核对。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`spectral-entropy`
> 版本（文中）：Python 3.7.9 实现，代码 https://github.com/YuanyueLi/SpectralEntropy；NIST20 / MassBank.us / GNPS 评测


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Spectral entropy outperforms MS/MS dot product similarity for small-molecule compound identification |
| 作者 | Li Y, Kind T, Folz J, Vaniya A, Mehta SS, Fiehn O |
| 期刊/年 | Nat Methods. 2021;18:1524–1531 |
| DOI | 10.1038/s41592-021-01331-z |
| PMID / PMC | 34857935 / PMC11492813 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/spectral-entropy/10.1038_s41592-021-01331-z__li-2021-spectral-entropy.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/spectral-entropy/10.1038_s41592-021-01331-z__li-2021-spectral-entropy.html` |
| PDF 类型 | `pmc_html_archive`（出版社 PDF 本机不可下；参数来自 PMC HTML） |

仓库 MCP 注释里的 DOI `10.1038/s41592-021-01231-y` 是错号；正式论文为 **10.1038/s41592-021-01331-z**。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | 把 MS/MS 当概率分布，用混合谱熵差做相似度；低熵谱再对强度做幂次加权 |
| 本文实际做了什么 | 在 NIST20 上对 43 种相似度算法做 ROC；再用天然产物库与肠道代谢组看 FDR |
| 适用数据 | 高分辨小分子 MS/MS（QTOF 与轨道阱都评过） |
| 不适用范围 | 补充材料算法清单本地无文件则不抄；不要把 MCP `mz_tol_da=0.02` 写进文献表 |

## 流程总览（本文）

```text
谱先质心化，强度归一化 ΣI=1
→ 去噪：去掉 <1% base peak 的离子
→ 算谱熵 S = −Σ Ip ln Ip
→ 若 S<3：I ← I^w，w = 0.25 + 0.25×S，再归一化；S≥3 则 w=1
→ 两谱 1:1 混合并在 MS/MS 容差内合并离子，算熵相似度
→ 库检索时先用前体质量窗筛候选（本文 benchmark 用 10 ppm）
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 去噪（MCP `noise_threshold`） | 预处理 | 相对强度 | **<1% base peak**（即 0.01） | Methods：low-abundance ions at <1% base peak intensity were removed | literature_example |
| 离子匹配容差（MCP `mz_tol_da`） | 相似度 | Da | **0.05 Da** | Methods：ions were matched at 0.05 Da tolerance | literature_example |
| 前体质量窗 | 库检索 | ppm | **10 ppm** | NIST20 / 天然产物评测都用 10 ppm precursor window | literature_example |
| 加权开关与公式（MCP `weighted`） | 加权熵 | — | **S<3** 时加权；**w = 0.25 + 0.25×S**（S≥3 时 w=1） | 方程 (3)；试过 cutoff **0.5–5**，取 **3** | literature_example |
| 建议相似度截断（MCP `min_score`） | FDR | — | 实验数据 **>0.75** 时 FDR 可到 <10%（VF-NPL vs NIST20） | 文中写 similarity scores>0.75 should be employed；不是 MCP 的 0.3 | protocol_start |
| `top_k` | 返回条数 | — | 实验 FDR 统计用 **top hit**，未写返回 3 条 | 同时建议按分数差排序多个候选，不要只信第一名 | literature_example |
| `min_mz` / `max_mz` | 裁剪 | Da | not_reported | 本文未给 MCP 的 −1 禁用窗 | not_reported |
| `max_peak_num` | 峰数上限 | — | not_reported | 本文未写 | not_reported |
| 加合物限制 | 评测 | — | 只用 **[M+H]+ / [M−H]−** | 避免多加合物人为抬高真阳性 | literature_example |

### 不要写入文献表的 MCP 数字

- `mz_tol_da=0.02`：官方 ms_entropy 包默认，**不是**本文 Methods 的 0.05 Da。
- `min_score=0.3`：本文 FDR 讨论的是 0.7 / 0.8 / **0.75**，没有 0.3。

## 模块与参数

### 1. 加权

- 低熵谱（碎片少）需要抬低丰度离子权重；高熵谱再做 w<1 的幂次会变差，所以 cutoff 取 S=3。
- 公式在正文 Methods，不是只在图里。

### 2. FDR

- NIST20 自检索即使用 0.9 仍可能有约 15% 假发现（S>1 的谱）。
- 37,299 张天然产物实验谱对 NIST20：熵相似度在 0.75 时 FDR<10%，点积在 0.95 仍约 15%。
- 0.75 是该实验设置下的建议起点，不是跨库黄金截断。

## 使用边界

- 10 ppm 与 0.05 Da 属于 NIST20/MassBank 高分辨评测。
- 不同仪器、噪声水平会改变达到同一 FDR 所需的分数。
- 本文未写的 MCP 参数保持 `not_reported`。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`library_match_spectral_entropy`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| <1% base peak | `noise_threshold` |
| 离子匹配 0.05 Da | `mz_tol_da`（MCP 默认 0.02，与本文不一致） |
| 前体 10 ppm | `precursor_mz_tol_da`（MCP 是 Da 且默认 None） |
| S<3 加权公式 | `weighted` |
| 建议 >0.75 | `min_score`（MCP 默认 0.3，与本文不一致） |
| 实验用 top hit | `top_k` |
| 未写 | `min_mz`, `max_mz`, `max_peak_num` |
| 签名未在本文出现 | `reference_path` |

## 参考

- DOI: 10.1038/s41592-021-01331-z
- 本地：`pdf/spectral-entropy/10.1038_s41592-021-01331-z__li-2021-spectral-entropy.pdf` + `.html`
- 面上项目文献 [33]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：1%过滤、.05Da片段、10ppm前体、S<3 w=.25+.25S、>.75FDR示例；不是工具.02/.3。
- 来源定位：Methods / Similarity and preprocessing; Eq3; FDR discussion。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/li-2021-spectral-entropy.html`；SHA-256 `b0efbd4ef6f41c4166f0a5e4a7681a9da6c535ce7e8561a8b5d5a2464f37c385`（primary_article）。
- 仍缺：>.75是本文任务建议不保证新库同FDR；现代包版本未由论文定义。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`library_match_spectral_entropy`（`input_dir`,`output_dir`,`reference_path`,`mz_tol_da`,`min_score`,`top_k`,`precursor_mz_tol_da`,`precursor_mass_policy`,`precursor_ppm_tolerance`,`precursor_mass_parameter_source`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
