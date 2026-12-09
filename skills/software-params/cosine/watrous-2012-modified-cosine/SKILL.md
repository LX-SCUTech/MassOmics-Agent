---
name: watrous-2012-modified-cosine
description: >
  从 Watrous 2012 PNAS 论文提取的 modified cosine、≥6 匹配峰、余弦 0.5–0.7 与 1.0/0.3 Da 容差。
  当提到 modified cosine、cosine score、spectral alignment、top-K networking 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1073/pnas.1203689109"
---

# Modified cosine：活菌落分子网络（2012）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 通用 cosine/Jaccard/entropy/模型匹配器继续留在未注册 Python 备份；不能把它们改称 GNPS 的 method 或 library_match operation。当前 GNPS 仅有 library_search、classical_network、fbmn、annotation_propagation，各自输入与真实算法独立核对。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`cosine`
> 版本（文中）：MATLAB 脚本做网络；未发布独立 cosine 库版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Mass spectral molecular networking of living microbial colonies |
| 作者 | Watrous J, Roach P, Alexandrov T, et al. |
| 期刊/年 | Proc Natl Acad Sci USA. 2012;109(26):E1743–E1752 |
| DOI | 10.1073/pnas.1203689109 |
| PMID / PMC | 22586093 / PMC3387089 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/cosine/10.1073_pnas.1203689109__watrous-2012-modified-cosine.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/cosine/10.1073_pnas.1203689109__watrous-2012-modified-cosine.html` |
| PDF 类型 | `pmc_html_archive` |

面上项目把 Cosine / Modified cosine 与谱熵、MS2DeepScore、Spec2Vec 并列。本文是 **modified cosine** 的常用出处（GNPS 网络也引用它）。Agent B keyword 是 **Cosine**（Python 备份（未注册 MCP）：`library_match_cosine`），不是 GNPS/FBMN。GNPS 成网参数见 Wang 2016 卡，不要混写。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | 谱图两两 **modified cosine**（考虑碎片相对强度与母离子质量差）+ 可选分子网络 |
| 本文实际做了什么 | nanoDESI 活菌落 MS/MS；网络边：互为 Top-K 且余弦过阈值 |
| 适用数据 | MS/MS；文中假设适用于肽、脂、多糖、代谢物等 |
| 不适用范围 | MCP 库检索默认 `mz_tol_da=0.01`、`min_match_peaks=3`、`min_score=0.2`、`top_k=3` **不是本文数字** |

## 流程总览（本文）

```text
谱图对
→ 至少 6 个匹配碎片峰
→ modified cosine（碎片强度 + 母离子质量差；二分图最优匹配）
→ 网络（可选）：每谱最多 K 条边（文中 typically 10），双向 Top-K，且 cosine > 用户阈值
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 最少匹配峰（MCP `min_match_peaks`） | 配对 | 峰 | **minimum of six matching fragment ions**；网络边另写 **≥6 matched peaks** | 先决条件 | literature_example |
| 余弦阈值（MCP `min_score`） | 网络/匹配 | — | **usually 0.5 to 0.7**；该数据 **cutoff 0.5** 可解释；网络构建用 **cosine ≥ 0.7** | 用户阈值，不是单一默认 | literature_example |
| Top-K（MCP `top_k`） | 网络 | 条 | **typically allow a maximum of 10 connections per node**；实现写 **as many as 10 highest-cosine alignments** | 网络互为 Top-K | literature_example |
| 母离子容差 | 算法 | Da | **precursor mass tolerance 1.0 Da** | 全文算法假设 | literature_example |
| 碎片容差（MCP `mz_tol_da`） | 算法 | Da | **fragment mass tolerance 0.3 Da** | 不是 MCP 的 0.01 | literature_example |
| 母离子差范围 | 成对 | — | 分子质量差 **<45% 且最多 400 Da** 才考虑对齐 | 网络配对预筛 | literature_example |
| MCP `mz_power` / `intensity_power` | 加权 | — | not_reported | 未写 Stein 幂次 | not_reported |
| MCP `precursor_mz_tol_da` | 库检索 | Da | 算法假设 1.0 Da；**不是** MCP 默认 None | 若对应，标 1.0 为本文假设；1.0 Da | literature_example |

## 模块与参数

### 1. 0.3 Da 碎片窗 ≠ MCP 0.01 Da

- 禁止把 `mz_tol_da=0.01` 填进文献取值列。
- 最少峰 6 ≠ MCP 的 3；余弦 0.5/0.7 ≠ MCP 的 0.2；Top-K 10 ≠ MCP 的 3。

### 2. modified cosine vs 普通 cosine

- 本文核心是 **modified cosine**（允许母离子质量位移后的峰匹配）。MCP 工具名是 Cosine，可能未实现质量位移；规划时不要把 modified 规则当成普通 cosine 已实现。

## 使用边界

- 数字来自 nanoDESI Orbitrap/FT-ICR 活菌落网络，不是通用 NIST 库检索默认。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`library_match_cosine`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 碎片 0.3 Da | `mz_tol_da`（MCP 默认 0.01，与本文不一致） |
| ≥6 匹配峰 | `min_match_peaks` |
| 0.5–0.7 / ≥0.7 | `min_score` |
| typically 10 | `top_k` |
| 母离子 1.0 Da | `precursor_mz_tol_da` |
| 未写幂次 | `mz_power`, `intensity_power` |
| 签名未在本文出现 | `reference_path` |

## 参考

- DOI: 10.1073/pnas.1203689109
- 本地：`pdf/cosine/10.1073_pnas.1203689109__watrous-2012-modified-cosine.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：≥6片段、0.3Da片段/1Da前体、cosine0.7、10网络邻居、45%/400Da配对范围；网络拓扑TopK不等于库返回top_k。
- 来源定位：Methods / MS/MS molecular networking; Results Fig.2。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/watrous-2012-modified-cosine.html`；SHA-256 `b6ea3df568498ee1bf6e58fda9314500ac1897d567aa760ae8d61938e8d9f634`（primary_article）。
- 仍缺：原方法网络边与当前库匹配输出语义不同；top_k=10不应自动注入库报告参数。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`library_match_cosine`（`input_dir`,`output_dir`,`reference_path`,`mz_tol_da`,`min_match_peaks`,`min_score`,`top_k`,`mz_power`,`intensity_power`,`precursor_mz_tol_da`,`precursor_mass_policy`,`precursor_ppm_tolerance`,`precursor_mass_parameter_source`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
