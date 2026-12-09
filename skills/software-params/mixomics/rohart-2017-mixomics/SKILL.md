---
name: rohart-2017-mixomics
description: >
  从 Rohart 2017 mixOmics 论文提取的 PCA/PLS-DA/sPLS-DA 组件数与交叉验证参数。
  当提到 mixOmics、plsda、splsda、ncomp、keepX、BER、tune、perf 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1371/journal.pcbi.1005752"
---

# mixOmics：组学特征选择与多元整合（2017）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`mixomics`
> 版本（文中）：R 包 mixOmics（CRAN）；本文未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | mixOmics: An R package for ‘omics feature selection and multiple data integration |
| 作者 | Rohart F, Gautier B, Singh A, Lê Cao K-A |
| 期刊/年 | PLoS Comput Biol. 2017;13(11):e1005752 |
| DOI | 10.1371/journal.pcbi.1005752 |
| PMID / PMC | 29099853 / PMC5687754 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/mixomics/10.1371_journal.pcbi.1005752__rohart-2017-mixomics.pdf` |
| PDF 类型 | `publisher`（PLOS OA） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | mixOmics：PCA、PLS-DA、sPLS-DA、DIABLO（N-integration）、MINT（P-integration） |
| 本文实际做了什么 | 介绍包的监督框架、`tune`/`perf` 交叉验证选 ncomp 与 keepX，并用包内缩小数据集演示 |
| 适用数据 | 文中示例主要是微阵列（SRBCT 等），不是 LC-MS 峰表；方法可迁移到质谱组学，数字不能当代谢组默认 |
| 不适用范围 | Supporting Information S1 Text / S1 Appendix 本地无文件的细节标 `not_reported`；文中明确演示结果 “do not necessarily provide insightful biological results” |

## 流程总览（本文）

```text
输入 X（样本 × 特征）+ 类别 Y
→ 可选 PCA 看无监督变异（文中 SRBCT 用前两主成分可视化）
→ PLS-DA / sPLS-DA
→ tune：重复分层交叉验证，按 overall error / BER 选 ncomp 与 keepX
→ perf：评估分类表现
→ 可视化：plotIndiv / plotLoadings 等
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| `ncomp`（监督方法） | PLS-DA / sPLS-DA | 成分数 | 实践上 **K−1**（K=类别数）常足够；可用 K 到 K+2 再评估 | 由 `tune` 按 error/BER 的单侧 t 检验决定是否加成分 | protocol_start |
| sPLS-DA `ncomp`（SRBCT） | sPLS-DA | 成分数 | **3** | 4 类肿瘤微阵列，tuning 得到 3 成分 | literature_example |
| Table 2 `ncomp` | tune/perf 计时示例 | 成分数 | sPLS-DA tune **6** / perf **3**；DIABLO **2**；MINT **2** | 计算时间表，不是代谢组推荐 | literature_example |
| 交叉验证 | `tune` / `perf` | fold × repeats | 单组学示例 **5-fold 重复 10 次**（Table 2：5(10)）；DIABLO tune 10(1)、perf 10(10)；MINT 为 LOGOCV | 重复分层 CV；P-integration 用 Leave-One-Group-Out | literature_example |
| 性能指标 | `tune` | — | overall misclassification error 与 **BER** | 类别不平衡时 BER 更合适 | protocol_start |
| `keepX` | sPLS-DA | 每成分保留特征数 | 由用户网格 + `tune` 选最优；并列时取**最小 keepX** | 用特征数代替 ℓ1 惩罚，便于使用 | protocol_start |
| `scale_method` / autoscale | 预处理 | — | not_reported | 本文未给出代谢组 autoscale 数字 | not_reported |
| `vip_threshold` | VIP | — | not_reported | 本文未讨论 VIP>1 作为差异代谢物阈值 | not_reported |
| `pvalue_threshold` / `padj_threshold` | 单变量 | — | not_reported | 本文是多元分类包，不是火山图阈值论文 | not_reported |
| `log2fc_threshold` | 差异倍数 | — | not_reported | 本文未给出 | not_reported |
| `use_fdr` | FDR | — | not_reported | 本文未给出 | not_reported |
| `top_n_heatmap` | 热图 | 特征数 | not_reported | 本文未给出 | not_reported |
| `seed` | 随机种子 | — | not_reported | 本文未给出 | not_reported |
| `ncomp_pca` | PCA | 成分数 | not_reported（SRBCT 图用前两主成分可视化，未写 MCP 式 ncomp_pca=5） | 无监督探索 | not_reported |

## 模块与参数

### 1. 选成分数

- `tune` 按加入成分是否显著降低误差决定 H。
- 作者经验：K−1 成分常常够用，但应用 K 到 K+2 检查。

### 2. 稀疏惩罚

- 不用直接设 ℓ1，而设每成分 `keepX` 网格。
- 网格要在分辨率和计算时间之间折中；N-integration 要对各 omics 组合 keepX，粗网格更难。

### 3. 与代谢组 PLS-DA 的距离

- 本文示例是基因表达，不是峰强度表。
- Agent B 的 VIP / log2FC / FDR 差异代谢物规则**不是**这篇论文的内容。

## 使用边界

- 表中 ncomp 属于 SRBCT/Table 2 示例，不是 LC-MS 默认。
- 两类比较时 K−1=1，与仓库默认 `ncomp_plsda=2` 不是同一件事；不要用 MCP 默认回填上表。
- SI 未下载，不凭记忆填 CV 细节。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`statistical_analysis_mixomics`（`statistical_analysis_mixomics_impl`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 监督 ncomp / K−1 / SRBCT 的 3 | `ncomp_plsda` |
| PCA 可视化（文中无固定 ncomp） | `ncomp_pca` |
| 5-fold × 10 repeats（Table 2） | 仓库 `perf()`/`tune` 的 CV 设定（MCP 未单独暴露 fold） |
| `keepX` | MCP 当前未暴露（非稀疏 PLS-DA） |
| 未写 | `scale_method`, `vip_threshold`, `pvalue_threshold`, `padj_threshold`, `log2fc_threshold`, `use_fdr`, `top_n_heatmap`, `seed` |

## 参考

- DOI: 10.1371/journal.pcbi.1005752
- 本地：`pdf/mixomics/10.1371_journal.pcbi.1005752__rohart-2017-mixomics.pdf`
- 面上项目文献 [25]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：mixOmics≥6.0.0、K-1是经验起点、网格keepX并列最小、BER、5fold×10与DIABLO/MINT不同。
- 来源定位：Design / Data input; Number of components; tuning keepX; Table2。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/rohart-2017-mixomics.xml`；SHA-256 `0940410391213c7f643eaf28a886aee85fb3c752819404b923ee894f6484a65b`（primary_article）。
- 仍缺：示例微阵列调参不强制LCMSncomp；sPLS/DIABLO/MINT并非当前工具自动支持。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`statistical_analysis_mixomics`（`input_dir`,`metadata_csv`,`output_dir`,`ncomp_pca`,`ncomp_plsda`,`scale_method`,`top_n_heatmap`,`seed`,`vip_threshold`,`pvalue_threshold`,`padj_threshold`,`log2fc_threshold`,`use_fdr`,`transform_method`,`center`,`pca_sample_scope`,`group_mapping`,`vip_strict`,`n_permutations`,`cv_folds`,`cv_repeats`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
