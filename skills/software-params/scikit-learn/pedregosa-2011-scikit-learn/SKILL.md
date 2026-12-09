---
name: pedregosa-2011-scikit-learn
description: >
  从 Pedregosa 2011 scikit-learn JMLR 论文提取的 Python 机器学习库身份（PCA、CV），而非代谢组 VIP/FDR 阈值。
  当提到 scikit-learn、sklearn、PCA estimator、GridSearchCV 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.5555/1953048.2078195（ACM）；正文无"
---

# scikit-learn：Python 机器学习库（2011）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`scikit-learn`
> 版本（文中）：scikit-learn 作为 JMLR 软件说明；文中未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Scikit-learn: Machine Learning in Python |
| 作者 | Pedregosa F, Varoquaux G, Gramfort A, et al. |
| 期刊/年 | J Mach Learn Res. 2011;12:2825–2830 |
| DOI | 10.5555/1953048.2078195（ACM）；正文无 Crossref 代谢组 DOI |
| PMID / PMC | — / —（JMLR 出版社 OA PDF） |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/scikit-learn/10.5555_1953048.2078195__pedregosa-2011-scikit-learn.pdf` |
| PDF 类型 | `publisher`（https://www.jmlr.org/papers/volume12/pedregosa11a/pedregosa11a.pdf） |

面上项目统计分析工具点名 **scikit-learn**，无独立编号条目。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | scikit-learn：统一 API 的监督/无监督机器学习 Python 包（BSD） |
| 本文实际做了什么 | 介绍 estimators、transformers（含 **PCA**）、**GridSearchCV**、性能对照表 |
| 适用数据 | 通用中等规模表格数据，**不是**代谢组差异分析协议 |
| 不适用范围 | MCP Python 备份（未注册 MCP）：`statistical_analysis_sklearn` 的 PLS-DA、VIP=1、BH、log2FC=0.58、p=0.05 **本文都没有** |

## 流程总览（本文）

```text
（软件说明，不是代谢组 pipeline）
Estimator.fit / predict
部分 estimator（如 PCA）有 transform
超参用 GridSearchCV 做交叉验证
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| PCA | 无监督 | 成分数 | 性能表一行写 **PCA (9 components)** | **基准数据集上的对照**，不是代谢组 ncomp | literature_example |
| 交叉验证 | 模型选择 | — | **GridSearchCV**；提到 stratified CV | 通用 API | literature_example |
| MCP `ncomp_pca` | PCA | — | not_reported | 无默认 5 | not_reported |
| MCP `ncomp_plsda` | PLS-DA | — | not_reported | 本文未讨论 PLS-DA | not_reported |
| MCP `vip_threshold` | VIP | — | not_reported | 无 1.0 | not_reported |
| MCP `pvalue_threshold` / `padj_threshold` | 单变量 | p | not_reported | 无 0.05 / BH | not_reported |
| MCP `log2fc_threshold` | 倍数 | — | not_reported | 无 0.58 | not_reported |
| MCP `test_method` | 检验 | — | not_reported | 无 t / Mann-Whitney | not_reported |
| MCP `seed` | 随机 | — | not_reported | 无 123 | not_reported |

## 模块与参数

### 1. 库论文，没有代谢组阈值

- 与 HMDB/KEGG 卡相同策略：身份写清，MCP 差异分析旋钮全部 `not_reported`。
- 表中 “PCA (9 components)” 是 Olivetti/faces 一类基准计时，**禁止**当作 `ncomp_pca=9` 推荐给代谢组。

## 使用边界

- 2011 年后 sklearn 默认超参已变；以当前文档为准。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`statistical_analysis_sklearn`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| PCA transformer | `ncomp_pca` |
| 未写 PLS-DA/VIP/FDR | `ncomp_plsda`, `vip_threshold`, `pvalue_threshold`, `padj_threshold`, `log2fc_threshold`, `use_fdr`, `test_method` |

## 参考

- JMLR 12:2825–2830；DOI 10.5555/1953048.2078195
- 本地：`pdf/scikit-learn/10.5555_1953048.2078195__pedregosa-2011-scikit-learn.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：PCA9是性能基准、GridSearchCV/stratifiedCV；无PLS-DA/VIP/FC统计完整workflow。
- 来源定位：JMLR pp2826–2828 / API and model selection; Table1。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/pedregosa-2011-scikit-learn.pdf`；SHA-256 `1c338a6b3c6c1dcafda3990a8098b8b50dd6c77616361396fb75f6822c6e0778`（primary_article）。
- 仍缺：本地统计组合只部分源于sklearn；9不能设为代谢组ncomp。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`statistical_analysis_sklearn`（`input_dir`,`output_dir`,`metadata_csv`,`ncomp_pca`,`ncomp_plsda`,`test_method`,`vip_threshold`,`pvalue_threshold`,`padj_threshold`,`log2fc_threshold`,`use_fdr`,`seed`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
