---
name: szymanska-2012-plsda
description: >
  从 Szymańska 2012 Metabolomics 论文提取的 PLS-DA 双交叉验证与置换检验参数。
  当提到 PLS-DA、SIMCA、Q2、DQ2、NMC、AUROC、permutation、#LV 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1007/s11306-011-0330-3"
---

# SIMCA：PLS-DA 诊断统计量与置换检验（2012）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 旧 SIMCA 包装器保留为未注册 Python 备份，不能机械改为当前 PLS-DA/OPLS-DA。当前 03 方法需另行选择与验证 view、metadata、样本/特征身份及后端；开源算法不证明商业 SIMCA 项目复现。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`simca`
> 版本（文中）：Matlab 2010a；讨论 SIMCA（Umetrics）中的 Q2，不是 SIMCA 软件说明书


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Double-check: validation of diagnostic statistics for PLS-DA models in metabolomics studies |
| 作者 | Szymańska E, Saccenti E, Smilde AK, Westerhuis JA |
| 期刊/年 | Metabolomics. 2012;8(Suppl 1):S3–S16 |
| DOI | 10.1007/s11306-011-0330-3 |
| PMID / PMC | 22593721 / PMC3337399 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/simca/10.1007_s11306-011-0330-3__szymanska-2012-plsda.pdf` |
| PDF 类型 | `publisher` |

Trygg/Wold OPLS 与 Wiklund S-plot 正刊无本机 OA。MCP Python 备份（未注册 MCP）：`statistical_analysis_simca` 实为 OPLS-DA+VIP+置换；本卡用同任务的 OA 代谢组 PLS-DA 验证文。本文是 **PLS-DA**，不是 OPLS，也没有 VIP=1.0。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | Matlab 实现的 PLS-DA + 双交叉验证 + 置换 |
| 本文实际做了什么 | 比较 NMC、AUROC、Q2、DQ2；UPLC-MS 与 NMR 模拟效应 |
| 适用数据 | 两组判别（control/case）；UPLC-MS 与 1H NMR |
| 不适用范围 | 未写 VIP 阈值、Pareto/autoscale、OPLS 正交成分 |

## 流程总览（本文）

```text
双交叉验证：外环评估、内环（k=7）选 #LV
→ 用 NMC / AUROC / Q2 / DQ2 选复杂度并评估
→ 标签置换得 H0，算置换 P（式 7）
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 内环 CV1 | 双交叉验证 | 折 | **k = 7** | 文中称代谢组双 CV 最常用划分 | literature_example |
| #LV（Q2/DQ2 优化） | 模型复杂度 | 个 | 本文数据上常 **1–3** | Q2/DQ2 偏好更简单模型 | literature_example |
| #LV（NMC/AUROC 优化） | 模型复杂度 | 个 | 常 **4–6** | 与 Q2 路径不同 | literature_example |
| 最大 #LV | 评价设计 | 个 | 本研究最多考察 **6** | 不是通用上限 | literature_example |
| MCP `pred_components` | 预测成分 | 个 | not_reported | 没有写成固定 1；且本文是 PLS 不是 OPLS | not_reported |
| MCP `ortho_components` | 正交成分 | 个 | not_reported | 本文不是 OPLS-DA | not_reported |
| 置换次数下限 | 置换 | 次 | 要 P\<0.01 **至少 100 次**，且通常不够采尾 | 协议起点，不是实验次数 | protocol_start |
| 置换次数（实验） | 置换 | 次 | UPLC-MS **3000**；NMR **2000**；另讨论 **10000** | 该文实际/讨论的采样 | literature_example |
| MCP `n_permutations` | 置换 | 次 | not_reported | **不要**把代码默认 100 填成“本文取值”；100 只是 P\<0.01 的下限讨论 | not_reported |
| MCP `vip_threshold` | VIP | — | not_reported | 全文无 VIP | not_reported |
| MCP `scale_method` | 缩放 | — | not_reported | 无 autoscale/Pareto | not_reported |
| MCP `pvalue_threshold` / `padj` / `log2fc` | 单变量 | — | not_reported | 0.05/0.1 出现在模拟效应幅度，不是分析阈值 | not_reported |
| y 编码 | PLS-DA | — | **−1 / +1** | 两类哑变量 | literature_example |

## 模块与参数

### 1. 诊断量

- 作者更推荐两组判别用 **NMC 与 AUROC**；Q2/DQ2 对异常值更敏感、要更多置换。
- 文中提到商业 SIMCA 包默认用 Q2。

### 2. 置换 P

- NMC：P = [1 + #(NMC_p ≤ NMC)] / N（式 7）。

## 使用边界

- **不要把 MCP `n_permutations=100` / `vip_threshold=1.0` / `pred_components=1` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`statistical_analysis_simca`（keyword `SIMCA`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| #LV | `pred_components`（PLS vs OPLS） |
| 置换次数实验值 | `n_permutations` |
| 未写 | `vip_threshold`, `ortho_components`, `scale_method` |
| 签名未在本文出现 | `padj_threshold`, `log2fc_threshold`, `use_fdr`, `seed` |

## 参考

- DOI: 10.1007/s11306-011-0330-3
- 本地：`pdf/simca/10.1007_s11306-011-0330-3__szymanska-2012-plsda.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：PLS非OPLS、k7CV、最多6LV、3000UPLC/2000NMR、100是p<.01最低分辨需求非实验设定。
- 来源定位：Methods / double CV and permutations; Results / NMC/AUROC vs Q2; Discussion。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/szymanska-2012-plsda.html`；SHA-256 `0cc7afb34b6f9bbe0542272ab647ee4d1556d8b7dc8562d8ffa9519f1823dbcb`（primary_article）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/szymanska-2012-plsda.pdf`；SHA-256 `04f99ef79fdea6ae6239faf392a490c93ddf2bfee150f72cf478d2f3037bde9f`（primary_article）。
- 仍缺：MCP OPLS字段pred/ortho不能直接由PLS研究赋值；无VIP阈值。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`statistical_analysis_simca`（`input_dir`,`output_dir`,`metadata_csv`,`pred_components`,`ortho_components`,`n_permutations`,`vip_threshold`,`pvalue_threshold`,`padj_threshold`,`log2fc_threshold`,`use_fdr`,`scale_method`,`seed`,`model_type`,`group_mapping`,`pca_sample_scope`,`transform_method`,`vip_strict`,`cv_folds`,`ncomp_pca`,`allow_python_fallback`,`component_selection`,`max_components`,`validation_scope`,`inner_folds`,`preprocessing_config`,`preprocessing_input_dir`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
