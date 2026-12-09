---
name: huber-2020-matchms
description: >
  从 Huber 2020 matchms JOSS 论文提取的谱图处理与指纹 Jaccard（以及谱 cosine/modified cosine 接口）。
  当提到 matchms、Jaccard fingerprint、Dice、CosineGreedy、molecular fingerprints 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.21105/joss.02411"
---

# matchms：谱图处理与相似度（2020）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 通用 cosine/Jaccard/entropy/模型匹配器继续留在未注册 Python 备份；不能把它们改称 GNPS 的 method 或 library_match operation。当前 GNPS 仅有 library_search、classical_network、fbmn、annotation_propagation，各自输入与真实算法独立核对。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`jaccard`
> 版本（文中）：matchms Python 包；JOSS 软件论文，未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | matchms - processing and similarity evaluation of mass spectrometry data |
| 作者 | Huber F, Verhoeven S, Meijer C, et al. |
| 期刊/年 | J Open Source Softw. 2020;5(52):2411 |
| DOI | 10.21105/joss.02411 |
| PMID / PMC | — / —（JOSS CC-BY 出版社 PDF） |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/jaccard/10.21105_joss.02411__huber-2020-matchms.pdf` |
| PDF 类型 | `publisher` |

面上项目库匹配列出 Cosine / Modified cosine，未单列 Jaccard。本卡覆盖 Agent B keyword **Jaccard**（Python 备份（未注册 MCP）：`library_match_jaccard`）。**注意：本文 Jaccard 明确用于分子指纹（rdkit/morgan），不是谱峰集合 Jaccard。** 谱图相似度本文写的是 cosine / modified cosine（引用 Watrous 2012）。MCP 谱峰 Jaccard 的 0.01 Da / min 3 峰 / min_score=0.2 **不要填进文献表**。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | matchms：导入、清洗、比较 MS/MS；可叠 filter；相似度可扩展 |
| 本文实际做了什么 | JOSS 短文 + 代码示例（最少峰数、相对强度过滤、匹配峰打印） |
| 适用数据 | msp / mzML / mzXML / MGF / GNPS JSON / USI |
| 不适用范围 | 不要把示例 `n_required=10` 或注释里的 20 匹配峰当成 MCP Jaccard 阈值 |

## 流程总览（本文）

```text
导入谱图
→ 可叠的 metadata / peak filters
→ 谱相似度：cosine 或 modified cosine（Watrous 2012）
→ 另：指纹 Dice / Jaccard / Cosine（rdkit morgan1/2/3）
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| Jaccard 对象 | 指纹 | — | **Dice、Jaccard、Cosine** 用于 **molecular fingerprints**（rdkit, morgan1/2/3） | 不是碎片峰集合交并比 | literature_example |
| 谱相似度 | 谱 | — | **cosine score or modified cosine score**（Watrous et al., 2012） | 谱图；细节见 Watrous 卡 | literature_example |
| 最少峰数示例 | filter | 峰 | 示例 `require_minimum_number_of_peaks(..., n_required=10)` | 代码示例，非 Jaccard 分数阈值 | literature_example |
| 匹配峰注释 | 示例 | 峰 | 代码注释 “pairs which have less than **20** peaks in common” | 示例过滤，不是 MCP `min_match_peaks` | literature_example |
| MCP `mz_tol_da` | 谱峰匹配 | Da | not_reported | 无 0.01 | not_reported |
| MCP `min_match_peaks` | 谱峰 Jaccard | — | not_reported | 无 3；示例 10/20 不是该参数 | not_reported |
| MCP `min_score` | 分数 | — | not_reported | 无 0.2 | not_reported |
| MCP `top_k` | 输出 | — | not_reported | 无 3 | not_reported |
| MCP `intensity_power` | 加权 | — | not_reported | 无 1.0 | not_reported |

## 模块与参数

### 1. 指纹 Jaccard ≠ MCP 谱 Jaccard

- Python 备份（未注册 MCP）：`library_match_jaccard` 按峰是否出现算集合 Jaccard。本文 Jaccard 在指纹段落。
- 若规划要谱图 cosine，应走 Cosine 卡（Watrous）或 Spec2Vec 等，不要把本卡指纹 Jaccard 当谱匹配阈值。

## 使用边界

- JOSS 短文几乎没有库检索 cutoff；数字只来自代码示例。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`library_match_jaccard`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 指纹 Jaccard（概念） | Python 备份（未注册 MCP）：`library_match_jaccard`（实现是谱峰集合，不完全同构） |
| 未写谱峰容差/分数 | `mz_tol_da`, `min_match_peaks`, `min_score`, `top_k`, `intensity_power` |
| 签名未在本文出现 | `reference_path`, `precursor_mz_tol_da` |

## 参考

- DOI: 10.21105/joss.02411
- 本地：`pdf/jaccard/10.21105_joss.02411__huber-2020-matchms.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：指纹Jaccard与谱cosine分开；示例n_required10和20匹配峰非谱峰Jaccard阈值。
- 来源定位：JOSS PDF pp2–4 / similarity measures and code examples。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/huber-2020-matchms.pdf`；SHA-256 `1fc12fe2ee2cb768c1b9b7261c15846500aa0d047048b14628c1ff7928f1b668`（primary_article）。
- 仍缺：本地谱峰集合Jaccard仅related，无论文mz_tol/min_score依据。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`library_match_jaccard`（`input_dir`,`output_dir`,`reference_path`,`mz_tol_da`,`min_match_peaks`,`min_score`,`top_k`,`intensity_power`,`precursor_mz_tol_da`,`precursor_mass_policy`,`precursor_ppm_tolerance`,`precursor_mass_parameter_source`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
