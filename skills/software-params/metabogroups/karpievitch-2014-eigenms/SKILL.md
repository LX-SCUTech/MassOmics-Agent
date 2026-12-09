---
name: karpievitch-2014-eigenms
description: >
  从 Karpievitch 2014 PLoS ONE EigenMS 论文提取的 SVD 批次/系统偏差校正参数。
  当提到 EigenMS、MetaboGroupS、bias trends、ANOVA+SVD 归一化时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1371/journal.pone.0116221"
---

# MetaboGroupS：EigenMS 代谢组归一化（2014）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`metabogroups`
> 版本（文中）：RStudio 0.98.953 / R 3.0.1；SourceForge EigenMS 两函数


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Metabolomics Data Normalization with EigenMS |
| 作者 | Karpievitch YV, Nikolic SB, Wilson R, Sharman JE, Edwards LM |
| 期刊/年 | PLoS One. 2014;9(12):e116221 |
| DOI | 10.1371/journal.pone.0116221 |
| PMID / PMC | 25549083 / PMC4280143 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/metabogroups/10.1371_journal.pone.0116221__karpievitch-2014-eigenms.pdf` |
| PDF 类型 | `publisher`（PLoS gold OA） |

Wang 2018 MetaboGroupS 原文当前已在 `docs/references/MetaboGroupS.md` / `.pdf`，DOI 10.1021/acs.analchem.8b03065；本卡仍以 EigenMS 2014 为来源身份，不代替或冒充 2018 原文。MCP 工具显式实现 EigenMS 等七种方法。本卡用七种之一的 gold OA 方法文，**不是** 2018 组熵选优平台论文。组熵、NA>50%、KNN=5、log2、n_pcs=2 未在本文出现。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | EigenMS（R）：ANOVA 保留处理效应 + 残差 SVD 去偏差趋势 |
| 本文实际做了什么 | 2 型糖尿病 40 人 + 无糖尿病对照 39 人（共 79）的血清 LC-MS 上校正未知复杂度偏差；QC 仅监控仪器，作者明确未用 QC 进行归一化 |
| 适用数据 | 有缺失的 LC-MS 峰强度；正离子模式信号衰减更明显 |
| 不适用范围 | 不是组熵自动选 7 种方法；不要把同文 XCMS 数字当成 EigenMS 数字 |

## 流程总览（本文）

```text
峰强度
→ ANOVA / lm() 估计并保留处理效应
→ 残差矩阵 SVD
→ 置换检验决定偏差趋势条数（代谢组启发：约样本数的 20%）
→ 去掉偏差趋势
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 偏差趋势条数 | SVD | 条 | 代谢组启发：**约样本数的 20%** | 比自动估计更适合代谢组；蛋白质组自动估计更好 | protocol_start |
| 趋势条数估计 | SVD | — | **置换检验** | 与 SVA/Leek-Storey 相关 | literature_example |
| 处理效应 | ANOVA | — | `lm()` + `residuals()` | 可多固定效应 | literature_example |
| MCP `n_pcs` | 主成分 | 个 | not_reported | 没有写成 2 | not_reported |
| MCP `knn_neighbors` | 填补 | 个 | not_reported | 处理缺失但未写 KNN=5 | not_reported |
| MCP `transform` | 变换 | — | not_reported | 未规定必须 log2 | not_reported |
| MCP `bins` / 组熵 | 选优 | — | not_reported | 本文不是 MetaboGroupS 组熵 | not_reported |
| MCP `feature_cv_threshold` | 过滤 | — | not_reported | 未写 CV 过滤阈值 | not_reported |
| 下游差异 | 评价 | — | 校正后 **p\<0.05** 峰更多（1840→更多） | 结果不是归一化输入参数 | literature_example |

### 同文 XCMS（不是 EigenMS 参数）

`centWave` ppm=3, peakwidth=5–30, snthresh=6, mzdiff=0.01；RT `obiwarp` profStep=0.1。**不要**写入 MetaboGroupS/EigenMS MCP。

## 使用边界

- 20% 样本数是该文代谢组启发式，不是七种方法的组熵规则。
- **不要把 MCP `knn_neighbors=5` / `n_pcs=2` / `transform=log2` 写进上表。**

## 本地实现差异（代码事实，不是论文事实）

`src/tools/step7_batch_effect_correction.py:_mg_norm_eigenms` 当前先中心化后做SVD，仅检查最多5个因子，以组关联ANOVA p≥0.05且方差份额≥0.01删除因子，并强制要求QC。原文则先用ANOVA保留治疗效应，再对残差做SVD，置换估计/约20%启发决定趋势数；作者明确QC只监控采集，**不用于归一化**。这些算法与QC前提差异尚未桥接，本卡不能把本地EigenMS分支声明为原方法忠实执行，也不能自动注入20%趋势数。`n_pcs`是组熵评价PCA维数。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`batch_effect_correction_metabogroups`（keyword `MetaboGroupS`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| EigenMS 本身 | `method`中EigenMS **近似分支**；算法与QC前提差异见上，不视为忠实实现 |
| ~20% 样本趋势数 | 不是 `n_pcs=2`；此处偏差趋势数和组熵评价 PCA 维数语义不同 |
| 未写 | `knn_neighbors`, `bins`, `transform`, `feature_cv_threshold` |
| 签名未在本文出现 | `batch_column`, `group_column`, `qc_column`, `injection_column`, `seed` |

## 参考

- DOI: 10.1371/journal.pone.0116221
- 本地：`pdf/metabogroups/10.1371_journal.pone.0116221__karpievitch-2014-eigenms.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：40糖尿病+39对照、ANOVA保护治疗效应→残差SVD→置换/20%启发；QC仅监控；本地算法/QC前提差异明确。
- 来源定位：Normalization Methods; Study design; Abstract; step7:_mg_norm_eigenms。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/karpievitch-2014-eigenms.xml`；SHA-256 `2c90052c25e1d6fd0d9da47d603f8a08a4e3fce131ccfe5a8f17230d73dfdf0d`（primary_article）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/karpievitch-2014-eigenms.pdf`；SHA-256 `0e29ad46bf77466ef81d4bd81855ae59ca505e68953034adf4cc51c8389aeef2`（primary_article）。
- 仍缺：本地要求QC且最多5中心化SVD因子按ANOVA删除，未实现原文残差/趋势估计；不得称忠实EigenMS。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`batch_effect_correction_metabogroups`（`input_dir`,`output_dir`,`metadata_csv`,`batch_column`,`group_column`,`qc_column`,`injection_column`,`method`,`transform`,`feature_cv_threshold`,`knn_neighbors`,`n_pcs`,`bins`,`seed`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
