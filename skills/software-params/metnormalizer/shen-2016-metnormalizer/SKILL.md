---
name: shen-2016-metnormalizer
description: >
  从 Shen 2016 MetNormalizer 论文提取的 QC-SVR 批次校正参数。
  当提到 MetNormalizer、SVR、RBF C=1、epsilon=0.1、top five correlated peaks 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1007/s11306-016-1026-5"
---

# MetNormalizer：用 SVR 做大规模代谢组归一化（2016）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`metnormalizer`
> 版本（文中）：R 包 MetNormalizer（metabolomics-shanghai.org）；未写死小版本


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Normalization and integration of large-scale metabolomics data using support vector regression |
| 作者 | Shen X, Gong X, Cai Y, Guo Y, Tu J, Li H, Zhang T, Wang J, Xue F, Zhu Z-J |
| 期刊/年 | Metabolomics. 2016;12:89 |
| DOI | 10.1007/s11306-016-1026-5 |
| PMID / PMC | — / —（Springer 订阅刊；全文来自作者实验室公开 PDF） |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/metnormalizer/10.1007_s11306-016-1026-5__shen-2016-metnormalizer.pdf` |
| PDF 类型 | `author_pdf`（https://www.jaspershenlab.com/publication/...support%20vector%20regression.pdf） |

面上 [19] 即此文。MCP 注释里另写过 `10.1007/s11306-016-0996-5`，OpenAlex 无此 DOI，以 **1026-5** 为准。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | MetNormalizer：对每个峰用 QC 样本训练 RBF-SVR，预测并扣除进样漂移 |
| 本文实际做了什么 | 单批次血清 + 四批次 768 人血清，与 linear / LOESS / sum / batch-ratio 比较 RSD 与 PCA |
| 适用数据 | 非靶标 LC–MS，**必须有穿插 QC**；正/负离子分别采集 |
| 不适用范围 | 无 QC 时本文方法不成立；MCP 的“无 QC 则批次中位数对齐”是后加降级，不是本文 |

## 流程总览（本文）

```text
QC 与 subject 峰表
→ 对每个峰 M：用与 M 最相关的 top-5 QC 峰（Pearson）作自变量
→ QC 上训练 SVR（RBF，C=1，ε=0.1）
→ 预测 subject（及 QC）强度并做归一化
→ 用 RSD、PCA 距离评价
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 核 | SVR | — | **Gaussian RBF** | 图注 | literature_example |
| C | SVR | — | **1** | 图注 C = 1 | literature_example |
| ε（epsilon） | SVR | — | **0.1** | 图注 e = 0.1 | literature_example |
| 自变量个数 `multiple` | 特征 | 峰数 | **top five** 最相关 QC 峰 | Pearson；SI Fig.1 比较后选用 5 | literature_example |
| MCP `svr_gamma` | RBF γ | — | not_reported | 正文未写 1/n_predictors | not_reported |
| MCP `dimension1` | 强度回乘 | — | not_reported | 未写“乘回 QC 中位数” | not_reported |
| MCP `seed` | 随机 | — | not_reported | 无 123 | not_reported |
| 单批次 QC 间隔 | 采集 | — | 每 **8** 个 subject 插一个 QC | 288 subject + 37 QC 的示范批次 | literature_example |
| 四批次规模 | 采集 | — | 每批 192 subject、25 QC、10 conditioning、31 blank；768 血清 | 跨批整合示范 | literature_example |
| 成功判据（示例峰） | 评价 | RSD | 例峰 QC RSD 48.5%→SVR 后更低；文中总体 **RSD<30% 的峰 >90%** | 不是 MCP 阈值 | literature_example |
| XCMS 峰检出 | 上游 | — | 全文未在正文给出 centWave 数字 | 不要填 MCP XCMS 默认 | not_reported |

## 模块与参数

### 1. SVR

- 每个峰一个模型；自变量是该峰在 QC 上 Pearson 最相关的 5 个峰（也可用进样序，但本文选用五峰）。
- RBF、C=1、ε=0.1 写在图注，是该文实际设置。

### 2. 与 MCP 默认的关系

- MCP `svr_c=1.0`、`epsilon=0.1`、`multiple=5` 与本文一致，但表中数字来自论文图注/方法，不是从代码回填。
- `dimension1`、`svr_gamma`、`seed` 本文没有。

## 使用边界

- 没有 QC 不要套用本文 SVR。
- 四批次人血清数字不要当成通用默认进样表。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`batch_effect_correction_metnormalizer`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| C=1 | `svr_c` |
| ε=0.1 | `epsilon` |
| top five | `multiple` |
| RBF | （MCP Python 路径 sklearn SVR） |
| 未写 | `svr_gamma`, `dimension1`, `seed` |
| 签名未在本文出现 | `batch_column`, `group_column`, `qc_column`, `injection_column` |

## 参考

- DOI: 10.1007/s11306-016-1026-5
- 本地：`pdf/metnormalizer/10.1007_s11306-016-1026-5__shen-2016-metnormalizer.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：RBF C1、epsilon.1、top5相关QC峰；8间隔QC是作者示例，gamma/dimension1/seed未知。
- 来源定位：docs/references/Shen2016_MetNormalizer.md Fig1 caption; §2.3; Results study1/2。
- 来源快照：`docs/references/Shen2016_MetNormalizer.md`；SHA-256 `0cf5545f9040314c47a1dfd845625b61bf86876e986b05f0c1ed880dea29ae3b`（primary_article_local）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/shen-2016-metnormalizer_si.html`；SHA-256 `53e4f028b22f1ecdb79e86867a01075d1a32363d03aa4c51bb2434dea0423bf2`（publisher_page_attachment_locator：上一轮仅定位；Round2已取得并核查SI.docx Fig1/Table1/Table3，实际附件hash见下方）。
- 仍缺：Round2已读SI.docx Fig1/Table1/Table3；Fig1不证明5唯一最优，本地优化可能改变实际超参。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`batch_effect_correction_metnormalizer`（`input_dir`,`output_dir`,`metadata_csv`,`batch_column`,`group_column`,`qc_column`,`injection_column`,`svr_c`,`svr_gamma`,`seed`,`multiple`,`epsilon`,`dimension1`,`minfrac_qc`,`minfrac_sample`,`optimization`,`threads`,`qc_validation`,`allow_backend_fallback`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。

## Round2增量审核：2026-10-14

已取得出版社附件 `11306_2016_1026_MOESM1_ESM.docx`（保存为metnormalizer_si.snapshot，真实格式DOCX），读取Supplementary Fig1及Table1/Table3，并视觉查看Fig1嵌入图。

Fig1比较Injection order及top correlated peaks数量2/3/4/5/6/7/8/9/10/15；曲线显示从注射顺序改为相关峰后RSD降低，2以后多点缓慢改善/近平台。**图中不支持“5是唯一数值最小者”**，主文选择top5可保留为作者实践，不改写成SI证明全局最佳5。不能从柱图估算精确RSD再入参数表。

Table1明确QC1在15、8×subjects在16–23、blank在24、QC2在25；此模式含空白，即“每8生物样本插QC”并不等于每8针一次QC。Table3同样含条件化/空白和QC设计；作者样本数不是新任务目标。附件未给svr_gamma/seed/当前dimension1的固定数字，这些继续未知。本地 optimization=True可能改变实际SVR超参，工具默认不等于该图C1/epsilon.1实际执行。

### Round2审核绑定的实际来源字节

- `temporary_script/paper_method_knowledge/round2/sources_parameters/metnormalizer_si.snapshot`；SHA-256 `917749a8d4d731c311302bb37d2068d31f565c1041fd767fbe320f812e78f40d`；范围 `official_SI_DOCX`。
- `temporary_script/paper_method_knowledge/round2/sources_parameters/metnormalizer_image1.tiff`；SHA-256 `7982028c5d2abc8c9aeb7d62575fb68f89cf91e01a0e2e79264382a7c11d5cc7`；范围 `visually_reviewed_SuppFig1`。

以上仅支持Round2明确范围；旧来源不足的参数不因取得附件自动晋级，全卡批准/参考执行/科学迁移仍未证明。
