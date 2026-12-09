---
name: uppal-2017-xmsannotator
description: >
  从 Uppal 2017 xMSannotator 论文提取的网络/通路注释、相关 0.7、ppm 5/10 与 RT 窗。
  当提到 xMSannotator、mzAnnotation、pathway-level correlation、adduct isotope scoring 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1021/acs.analchem.6b01214"
---

# xMSannotator：高分辨代谢组网络注释（2017）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`mzannotation`
> 版本（文中）：R 包 **xMSannotator**；文中未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | xMSannotator: An R Package for Network-Based Annotation of High-Resolution Metabolomics Data |
| 作者 | Uppal K, Walker DI, Jones DP |
| 期刊/年 | Anal Chem. 2017;89(2):1063–1067 |
| DOI | 10.1021/acs.analchem.6b01214 |
| PMID / PMC | 27977166 / PMC5447360 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/mzannotation/10.1021_acs.analchem.6b01214__uppal-2017-xmsannotator.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/mzannotation/10.1021_acs.analchem.6b01214__uppal-2017-xmsannotator.html` |
| PDF 类型 | `pmc_html_archive` |

面上项目把 CAMERA / RAMClust / **mzAnnotation** 标成 [11]/[12]/**[13]**，[13] 即本文（xMSannotator）。Agent B MCP Python 备份（未注册 MCP）：`redundant_feature_filtering_mzannotation` 注释写的是 **aberHRML/jasenfinch `mzAnnotation` R 包**（无独立期刊论文），与本文不是同一软件。本卡按面上 keyword 与 [13] 抽取 xMSannotator；MCP 独有旋钮（`mzabs`、`min_oidscore`、58 条 adduct 表）本文没有则 `not_reported`。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | xMSannotator：用强度相关网络 + 质量亏损/加合物同位素 + 通路关联，给 HRMS 峰表打注释置信度 |
| 本文实际做了什么 | 104 标样混合物、人血浆 15148 特征、狨猴血浆氯胺酮筛查 |
| 适用数据 | 多样本峰强度表（m/z、RT、跨样本强度）；HMDB/KEGG/T3DB/LipidMaps |
| 不适用范围 | 不要求 MS/MS；不要把 jasenfinch 包的 oidscore/mzabs 写进文献表 |

## 流程总览（本文）

```text
峰强度表
→ 跨样本 Pearson/Spearman 相关 → 邻接矩阵 → 网络模块
→ 质量亏损分子模块（同位素 +1/+2、加合物、in-source）
→ 按用户加合物规则与 ppm 容差匹配 HMDB/KEGG/T3DB/LipidMaps
→ 同模块 + 相关≥0.7 + RT 全距阈值 → Eq.1 打分
→ 单特征用通路级相关抬分
→ 置信度 0–3；同分异构/多命中按更高分消冗余
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 质量搜索容差（MCP `ppm`） | 库匹配 | ppm | 灵敏度分析用 **5 ppm 与 10 ppm** | 用户自定义；评价集上扫过这两档 | literature_example |
| 相关阈值 | 打分条件 | — | **Default threshold: 0.7** | 同代谢物加合物/同位素须正相关 | literature_example |
| RT 全距阈值 | 打分条件 | s | 评价把阈值从 **3–10 s** 扫过；**未指定单一默认** | F1 变化约 ±0.2（5 ppm） | literature_example |
| 相关类型 | 网络 | — | **Pearson 或 Spearman**（用户可选） | 跨样本强度 | literature_example |
| 加合物权重 | Eq.1 | — | 默认所有规则权重 **1**；例：更可能的 **M+H 可设 10** | 降低假匹配 | literature_example |
| 同位素权重 | Eq.1 | — | 化学式预期 **13C / Cl / Br / S 则 100**，否则 1 | 公式项 | literature_example |
| σ（RT 惩罚） | Eq.1 | — | RT 全距 < 阈值则为 **1**，否则 **10** | | literature_example |
| 数据库 | 匹配 | — | HMDB、KEGG、T3DB、LipidMaps | | literature_example |
| MCP `mzabs` | 绝对质量 | Da | not_reported | 本文只用 ppm | not_reported |
| MCP `min_oidscore` | 加合物似然 | — | not_reported | 属 jasenfinch 包，不是本文分数 | not_reported |
| MCP `charge_min/max` | 电荷 | — | not_reported | 未写死 1–3 | not_reported |
| MCP `max_annotations_per_feature` | 输出 | — | not_reported | 无 top 5 | not_reported |
| MCP `max_features` | 输入截断 | — | not_reported | 血浆例有 15148 特征，不是截断上限 | not_reported |

## 模块与参数

### 1. 5 ppm 对齐 MCP 默认，但文献是评价档

- MCP `ppm=5.0` 与本文 5 ppm 评价档相同，文献表标 evaluation，不要写成“软件强制默认”。
- 10 ppm 是另一档评价，同样是 literature_example。

### 2. 不要把 oidscore=0.3 写进来

- 本文分数是 Eq.1 + 置信度 0–3，不是 `min_oidscore`。

## 使用边界

- 表中数字属于标样/血浆评价与灵敏度分析。
- SI 本地无文件则细节 `not_reported`。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`redundant_feature_filtering_mzannotation`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 5 / 10 ppm | `ppm` |
| 加合物规则 | `polarity`、`include_isotopes`、`include_transformations` |
| 未写绝对容差 | `mzabs` |
| 未写 oidscore | `min_oidscore` |
| 冗余消解 | `filter_redundant_adducts` |
| 签名未在本文出现 | `mass_range_min`, `mass_range_max`, `charge_max` |

## 参考

- DOI: 10.1021/acs.analchem.6b01214
- 本地：`pdf/mzannotation/10.1021_acs.analchem.6b01214__uppal-2017-xmsannotator.pdf` + `.html`
- 面上项目参考文献 [13]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：ppm5/10、正相关.7、RT扫描3–10s、weights1/M+H10/iso100、网络共流出；非jasenfinch mzAnnotation。
- 来源定位：Methods / scoring Eq1; Experiments1–2; Sensitivity analysis。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/uppal-2017-xmsannotator.html`；SHA-256 `5df694c70a16d54136f44d7c701ca0ec9866c28ace1265c2e1a6d807c7f068e5`（primary_article）。
- 仍缺：本地mzAnnotation后端不是xMSannotator，评分/oidscore无直接映射。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`redundant_feature_filtering_mzannotation`（`input_dir`,`output_dir`,`file_pattern`,`polarity`,`ppm`,`mzabs`,`max_annotations_per_feature`,`include_isotopes`,`include_transformations`,`filter_redundant_adducts`,`mass_range_min`,`mass_range_max`,`charge_min`,`charge_max`,`min_oidscore`,`max_features`,`engine`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
