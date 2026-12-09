---
name: dmitrenko-2023-ralps
description: >
  从 Dmitrenko 2023 RALPS 论文提取的多批次非靶代谢组对抗归一化参数。
  当提到 WaveICA、RALPS、多批次校正、对抗学习批次、HDBSCAN 参考样本时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: alternative_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1093/bioinformatics/btad096"
---

# WaveICA：RALPS 多批次对抗归一化（2023）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`waveica`
> 版本（文中）：RALPS（Python / PyTorch）；本文未写死软件小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Regularized adversarial learning for normalization of multi-batch untargeted metabolomics data |
| 作者 | Dmitrenko A, Reid M, Zamboni N |
| 期刊/年 | Bioinformatics. 2023;39(3):btad096 |
| DOI | 10.1093/bioinformatics/btad096 |
| PMID / PMC | 36825815 / PMC9978579 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/waveica/10.1093_bioinformatics_btad096__dmitrenko-2023-ralps.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/waveica/10.1093_bioinformatics_btad096__dmitrenko-2023-ralps.html` |
| PDF 类型 | `pmc_html_archive`（gold OA 的 OUP PDF 本机 403；参数来自 PMC HTML） |

Deng 2019 WaveICA（ACA）与 Deng 2021 WaveICA 2.0（Metabolomics）均 closed。本卡用同为多批次非靶代谢组校正、并在文中与 **WaveICA 比较** 的 gold OA 方法 RALPS。**不是** 小波 + JADE / GAM。`n_components=10`、`batch_pvalue=0.05`、`seed=123` **禁止**写入上表。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | RALPS：自编码器 + 批次分类器 + 相似样本正则 + 变异损失 |
| 本文实际做了什么 | 自建多批次基准；Cherkaoui 癌细胞代谢组；与 ComBat / EigenMS / WaveICA / NormAE 等比较 |
| 适用数据 | 多样本强度矩阵 + 批次标签；需要跨批次参考样本（不必每批都是同一批参考） |
| 不适用范围 | 无小波分解、无 JADE stICA、无 F 检验去成分；Python 回退 FastICA 也不是本文 |

## 流程总览（本文）

```text
强度矩阵 X + 批次信息
→ 自编码器重建（瓶颈神经元数由 PCA 决定）
→ 对抗：批次分类器损失
→ 正则：同类参考样本的 HDBSCAN 聚类惩罚
→ 变异损失
→ 输出非负归一化强度
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 瓶颈宽度 | 自编码器 | 神经元 | **由 PCA 解释方差决定**；正文默认至少90%，SI说明默认随机从**90/95/99%**选 | Main Methods + SI Adaptive network architecture；不是10个ICA成分 | literature_example |
| 参考样本聚类 | 正则 | — | **HDBSCAN** | 同类参考应落在同一簇，完美时该项为 0 | literature_example |
| 批内相关 | 评价 | Pearson | 同批 **>0.9**；批间可低至 **0.4** | 校正前偏差；不是输入阈值 | literature_example |
| 缺失鲁棒 | 评价 | — | 缺失 **30%** 时均值相关 **0.98→0.94** | 随机删代谢物 | literature_example |
| 特征数下限 | 消融 | 个 | 删到约 **10%** 特征；最后一点 **17** 个代谢物时批次 VC 明显变差 | 不是 MCP 输入 | literature_example |
| 三项损失 | 目标 | — | 重建 + 批次对抗 + 相似正则（及变异项）需 **同时 >0** 才全面最优 | 消融 | literature_example |
| 与 WaveICA | 比较 | — | 癌细胞数据上 **RALPS 与 WaveICA 最好**；RALPS 输出严格为正 | 比较对象不是本文算法 | literature_example |
| MCP `n_components` | ICA 成分 | 个 | not_reported | 瓶颈由 PCA 定，没有写成 10 | not_reported |
| MCP `batch_pvalue` | F 检验 | — | not_reported | 无逐尺度 F 检验 0.05 | not_reported |
| MCP `seed` | 随机种子 | — | not_reported | 没有写成 123 | not_reported |

## 模块与参数

### 1. 损失设计

- 相对 NormAE：增加相似样本正则（HDBSCAN）和变异项，避免把生物学差异抹掉或压低低强度峰。

### 2. 实验设计

- 参考样本要跨批次出现，但不要求每批都有完全相同的参考组。
- 文中举例：少量参考组、每组三重复也可。

## 使用边界

- 这是对抗学习归一化，不能当成 WaveICA 1.0/2.0 的文献默认。
- **不要把 MCP `n_components=10` / `batch_pvalue=0.05` / `seed=123` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`batch_effect_correction_waveica`（keyword `WaveICA`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 批次标签 | `batch_column` |
| PCA 瓶颈 | 不是 `n_components=10` 的 ICA |
| 未写 F 检验 | `batch_pvalue` |
| 参考/QC | `qc_column`（本文是参考样本，不必是 QC） |
| 签名未在本文出现 | `group_column`, `injection_column` |

## 参考

- DOI: 10.1093/bioinformatics/btad096
- 本地：`pdf/waveica/10.1093_bioinformatics_btad096__dmitrenko-2023-ralps.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：PCA正文90%与SI90/95/99随机、UMAP+HDBSCAN、MSE/CE/Adam、grid默认1、分层模型选优/early stopping；非WaveICA。
- 来源定位：Methods; SI Loss functions, Adaptive architecture, Grid search, Model selection。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/dmitrenko-2023-ralps.xml`；SHA-256 `ebf39dceeb212f0f9aa07badfafa5111075106cb3724fcdeac038a89a7f02fd3`（primary_article）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/dmitrenko-2023-ralps.si.zip`；SHA-256 `a934e50013cf024742157865ef69ecb4c61593c744f3f5b80d79b6714365cc0a`（supplement）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/dmitrenko-2023-ralps__btad096_supplementary_data.pdf`；SHA-256 `c886b1d2a14f0788b496eb53c14b80ca98bf20d74bdde3a23d4be87f62b17387`（supplement）。
- 仍缺：数值学习率/损失权重范围需官方配置版本；未把RALPS注入ICA组件。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`batch_effect_correction_waveica`（`input_dir`,`output_dir`,`metadata_csv`,`batch_column`,`group_column`,`qc_column`,`injection_column`,`n_components`,`batch_pvalue`,`seed`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
