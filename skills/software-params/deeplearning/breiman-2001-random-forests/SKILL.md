---
name: breiman-2001-random-forests
description: >
  从 Breiman 2001 Random Forests 论文提取的树模型分类参数（对应 MCP 所谓 DeepLearning-based 的 RF 路径）。
  当提到 Random Forest、Forest-RI、F=int(log2 M+1)、100 trees、OOB 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1023/A:1010933404324"
---

# Random Forests：组合随机树（2001）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`deeplearning`
> 版本（文中）：方法论文；不是神经网络，也不是代谢组软件


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Random Forests |
| 作者 | Breiman L |
| 期刊/年 | Machine Learning. 2001;45:5–32 |
| DOI | 10.1023/A:1010933404324 |
| PMID / PMC | — / — |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/deeplearning/10.1023_A_1010933404324__breiman-2001-random-forests.pdf` |
| PDF 类型 | `publisher`（Springer 全文 PDF） |

Agent B keyword `DeepLearning-based` 的 MCP 实现是 **sklearn RandomForest / GradientBoosting**，不是 PeakOnly 或深度谱图网络。SIRIUS 4 / 代谢组 DL 峰检出无 OA。本卡用 RF 原始文献（真实、可下载），并写清与“深度学习”名称的差距。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | Random forests：bootstrap 样本上长不剪枝树，节点只在随机 F 个特征里分裂 |
| 本文实际做了什么 | 与 AdaBoost 比误差；报告 100 棵树、F=1 与 F=int(log2 M+1) |
| 适用数据 | 文中 UCI/字符/zip-code 等分类表，**不是**代谢组差异分析 |
| 不适用范围 | 无 VIP、无 BH、无 log2FC；无 GB `n_estimators=500`、无分层 CV=5 |

## 流程总览（本文）

```text
对 b=1…B：
  自助抽样训练集
  长一棵不剪枝分类树；每个节点在随机 F 个输入里选分裂
聚合投票；用袋外样本估误差、强度与相关
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 树数 | Forest-RI | 棵 | 多数实验 **100**；zip-code **200** | 为得到稳定误差估计选 100；不是代谢组默认 | literature_example |
| F（每节点特征数） | Forest-RI | 个数 | 对照 **F=1** 与 **F=int(log2 M+1)** | M=输入维；作者后来说更大 F 可增强单树 | literature_example |
| 剪枝 | 树 | — | **unpruned** | 与 AdaBoost 对照设定 | literature_example |
| AdaBoost 树数（对照） | 对照 | 棵 | **50** | 不是 RF 参数 | literature_example |
| MCP `n_estimators` | 树数 | — | 本文常见 100，**不是** 500 | 禁止把 MCP 500 填进文献表；100 与 MCP 不同 | literature_example |
| MCP `max_depth` | 深度 | — | not_reported（不剪枝 ≠ 给出 max_depth） | 无深度上限数字 | not_reported |
| MCP `cv_folds` / `cv_repeats` | 交叉验证 | — | not_reported | 用 OOB，不是 5 折×3 | not_reported |
| MCP `top_n_features` | 报告 | — | not_reported | 无 top 50 | not_reported |
| MCP `importance_threshold` | 筛选 | — | not_reported | 讨论变量重要性，无 代谢组阈值 | not_reported |
| MCP `model_type` | rf/gb | — | 本文只有 RF，无 Gradient Boosting 实现细节 | GB 是 Friedman 另文 | not_reported |
| MCP `seed` | 随机 | — | not_reported | 无 123 | not_reported |

## 模块与参数

### 1. 树数与 F

- 几乎所有数据集组合 100 棵树；zip-code 用 200。
- 主表同时报 F=1 与 F=int(log2 M+1)。后来例子用 F=10、20、25 等，都是特定数据集，不是通用默认。

### 2. 和 MCP 名称

- keyword 叫 DeepLearning-based，代码是 RF/GB。本卡只约束 RF 文献数字。
- **不要**把 n_estimators=500、cv_folds=5 写进上表。

## 使用边界

- 2001 年分类基准 ≠ 代谢组 PLS/VIP 流程。
- sklearn `RandomForestClassifier` 默认 F=√p，与本文 F=int(log2 M+1) 不同。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`statistical_analysis_dl`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 100 trees | `n_estimators`（MCP 默认 500，不一致） |
| F | 近似 `max_features`；MCP 未暴露 |
| 未写 | `cv_folds`, `cv_repeats`, `max_depth`, `top_n_features`, `importance_threshold`, `seed` |
| GradientBoosting | `model_type=gb`（本文无） |

## 参考

- DOI: 10.1023/A:1010933404324
- 本地：`pdf/deeplearning/10.1023_A_1010933404324__breiman-2001-random-forests.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：RF非深度学习；100树(zip200)、F=1或int(log2M+1)、unpruned和OOB；GB不在此文。
- 来源定位：Author manuscript Jan2001 / Forest-RI experiments; Table1–3。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/breiman-2001-random-forests.pdf`；SHA-256 `aaa9bc464d1d63eacc807ac8251331aa93b2aeb1c9411033e58cb7e8423fb920`（primary_article）。
- 仍缺：作者公开稿是Jan2001稿，已绑定PDFhash；未经最终出版逐页对照不称最终版全量一致。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`statistical_analysis_dl`（`input_dir`,`output_dir`,`metadata_csv`,`model_type`,`n_estimators`,`max_depth`,`cv_folds`,`cv_repeats`,`importance_threshold`,`top_n_features`,`seed`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
