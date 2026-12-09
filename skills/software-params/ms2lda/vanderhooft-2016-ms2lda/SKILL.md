---
name: vanderhooft-2016-ms2lda
description: >
  从 van der Hooft 2016 MS2LDA 论文提取的 Mass2Motif 数目、碎片+中性丢失与验证阈值。
  当提到 MS2LDA、Mass2Motif、LDA、Gibbs、variational Bayes、degree≥10 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1073/pnas.1608041113"
---

# MS2LDA：无监督提取碎片与中性丢失主题（2016）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`ms2lda`
> 版本（文中）：Python 实现，含 collapsed Gibbs 与 variational Bayes；MS2LDAvis 浏览


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Topic modeling for untargeted substructure exploration in metabolomics |
| 作者 | van der Hooft JJJ, Wandy J, Barrett MP, Burgess KEV, Rogers S |
| 期刊/年 | Proc Natl Acad Sci USA. 2016;113(48):13738–13743 |
| DOI | 10.1073/pnas.1608041113 |
| PMID / PMC | 27856765 / PMC5137707 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/ms2lda/10.1073_pnas.1608041113__vanderhooft-2016-ms2lda.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/ms2lda/10.1073_pnas.1608041113__vanderhooft-2016-ms2lda.html` |
| PDF 类型 | `pmc_html_archive`（历史核查载体；Round3已新增正确主文PDF） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | MS2LDA：把 MS2 谱当成文档，用 LDA 抽出共现的碎片/中性丢失块（Mass2Motifs） |
| 本文实际做了什么 | 四份啤酒提取物（正/负离子）各抽 300 个 Motif；再在 MassBank/GNPS 上各抽 500 个做验证 |
| 适用数据 | DDA LC-MS2；啤酒为 Orbitrap；MassBank/GNPS 验证集非 Orbitrap |
| 不适用范围 | 预处理、分箱容差、迭代次数在 SI Appendix S1，本地无 SI 则 `not_reported` |

## 流程总览（本文）

```text
mzXML（全扫描）+ mzML（碎裂）
→ XCMS / MzMatch 峰检测，RMassBank 配 MS1–MS2 对
→ 跨谱对齐碎片与中性丢失，强度改成整数 counts（细节 SI S1）
→ LDA（Gibbs 或 variational Bayes）抽出 Mass2Motifs
→ MS2LDAvis：人工看 degree≥10 的 Motif 并做亚结构注释
→ 可选：把 Motif 固定后迁移到 MassBank / GNPS / 尿液
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| Motif 数（MCP `n_motifs`） | LDA | 个 | 啤酒每个数据文件 **300** | “Three hundred Mass2Motifs were extracted for each data file” | literature_example |
| Motif 数（库验证） | LDA | 个 | MassBank / GNPS 各 **500** | 与啤酒 300 不是同一设置 | literature_example |
| 碎片 + 中性丢失（MCP `use_neutral_losses`） | 特征 | — | **同时使用** mass fragments and losses | 阿魏酸例子明确含完整中性丢失 | literature_example |
| 人工注释门槛 | 浏览 | 谱数 | **degree ≥ 10**（出现在 ≥10 张谱） | 不是 MCP 的 `min_spectra_hard_limit` | literature_example |
| 验证概率阈值 | 迁移注释 | 概率 | **0.1** | MassBank 81.5%、GNPS 63.3%、尿 74.3% 通过人工核对 | literature_example |
| 库匹配对照阈值 | 对照方法 | 归一化分数 | MassBank/NIST **90%** | 用来对比覆盖率，不是 LDA 参数 | literature_example |
| 推断算法 | LDA | — | **collapsed Gibbs sampling** 或 **variational Bayes** | 一台笔记本上 Gibbs ~1 h、VB ~30 min / 一份啤酒 | literature_example |
| `fragment_tol` | 分箱 | Da | not_reported | 指向 SI S1 | not_reported |
| `min_fragment_intensity` | 预处理 | 相对强度 | not_reported | SI S1 | not_reported |
| `n_iterations` | 训练 | — | not_reported | 正文未写 1000 | not_reported |
| `random_seed` | — | — | not_reported | 本文未写 | not_reported |
| `min_peaks_per_spectrum` | 预处理 | 峰 | not_reported | SI S1 | not_reported |
| `max_peaks_per_spectrum` | 预处理 | 峰 | not_reported | SI S1；不要填 MCP 的 100 | not_reported |
| `neutral_loss_tol` | 丢失分箱 | Da | not_reported | SI | not_reported |
| `min_spectra_hard_limit` / `warn_min_spectra` | — | — | not_reported | MCP 工程阈值，本文无 | not_reported |
| `annotation_tol` / `max_annotations_per_motif` | 自动注释 | — | not_reported | 本文是MS2LDAvis人工结构解释/参考谱核对，非当前本地字典自动注释，无0.005/3 | not_reported |

## 模块与参数

### 1. Motif 数目

- 啤酒：每文件 300。正离子里约 30–40 个能给出亚结构注释，可覆盖约 70% 碎裂谱。
- MassBank（1953 谱）与 GNPS（5670 谱）：各 500，并把啤酒已注释 Motif 固定住再学其余。
- **不要**把 MCP 默认 300 套到任意大小的 MGF 上而不看谱数。

### 2. 预处理数字在 SI

- 碎片容差 0.005、相对强度 0.01、迭代 1000、每谱 3–100 峰都是仓库 MCP 默认，**本文正文没有**，保持 `not_reported`。

## 使用边界

- 300 是四份啤酒（每份约 1000 个 MS 峰）的实验设置。
- Orbitrap 啤酒 Motif 迁到非 Orbitrap 库时，正文用概率 0.1 做验证，不是通用截断分。
- 本文未写的 MCP 参数保持 `not_reported`。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`molecular_networking_ms2lda`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 啤酒 300 / 库 500 Motif | `n_motifs` |
| 碎片+中性丢失 | `use_neutral_losses` |
| 验证概率 0.1 | 无直接对应（MCP 无该阈值） |
| 未写分箱/过滤/迭代 | `fragment_tol`, `min_fragment_intensity`, `n_iterations`, `min_peaks_per_spectrum`, `max_peaks_per_spectrum`, `neutral_loss_tol` |
| 未写（注册MCP） | `random_seed`, `min_spectra_hard_limit`, `warn_min_spectra`, `auto_annotate` |
| 未写（仅内部owner，未注册MCP） | `annotation_tol`, `max_annotations_per_motif` |

## 参考

- DOI: 10.1073/pnas.1608041113
- 本地：`pdf/ms2lda/10.1073_pnas.1608041113__vanderhooft-2016-ms2lda.pdf` + `.html`
- 面上项目文献 [37]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：啤酒300/库500Motifs、fragment+loss、人工degree10、迁移probability.1、Gibbs/VB均支持。
- 来源定位：Methods / MS2LDA inference; Results / beer and library validation。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/vanderhooft-2016-ms2lda.html`；SHA-256 `3f43d0180e94e8b22f6f9ad7c4d4132d131b2e6a0e0707f60b726043f48ec0b6`（primary_article）。
- 仍缺：SI S1分箱容差/迭代次数/过滤细节未取得；工程min_spectra不源于原文。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`molecular_networking_ms2lda`（`input_mgf`,`output_dir`,`n_motifs`,`fragment_tol`,`min_fragment_intensity`,`n_iterations`,`random_seed`,`use_neutral_losses`,`min_peaks_per_spectrum`,`max_peaks_per_spectrum`,`neutral_loss_tol`,`min_spectra_hard_limit`,`warn_min_spectra`,`auto_annotate`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。

## Round3 用户原文逐项核查（2026-10-14）

逐项定位与决策：p2全扫描mzXML/碎裂mzML经XCMS/mzMatch及RMassBank配谱，fragment/loss行×spectra列矩阵，强度量化整数counts但量化细节SI S1未知；Python collapsed Gibbs或variational Bayes，输出motifs及各MS1谱主题分配，可解释元素式；MS2LDAvis人工查看degree≥10。p2每啤酒文件300与p3库各500是不同literature_example；90%库匹配对照阈值不是LDA超参；p3啤酒人工注释motifs固定，其它主题继续学习，probability.1为迁移验证口径，覆盖率结果不作目标。p5 DDA已展示，DIA仅在正确把碎片归属MS1时提出可用；PLAGE差异分析是另一步骤。

未注册 Python 备份 molecular_networking_ms2lda只输入MGF、输出目录及工程超参；owner step12_molecular_networking.py用sklearn LatentDirichletAllocation批量VB近似，并用本地丢失字典自动注释，无Gibbs选择与固定motifs迁移机制。因此该内部实现仅能作为 component_method 参考；主题数与fragment/loss概念可映射，不能宣称作者推断全等价。.005Da/.01/1000/42/3–100峰/10硬限/20警告只属tool_default，作者值not_reported。annotation_tol和max_annotations_per_motif仅owner参数未注册MCP；原表对应仅为内部实现可能映射，不能通过MCP声明。

本轮来源：/data3/luxiang/Documents/Papers/MS2LDA.pdf；DOI 10.1073/pnas.1608041113；6页；PNAS主文6页，不含独立SI。 SHA-256 8392d72033420d5b3fe9bf7bd4ce52023d2d415e0f8d7063b18f31b7d54df1ca。核查定位：p2 mzXML/mzML/XCMS/mzMatch/RMassBank、fragment+loss计数、Gibbs/VB、300motifs、degree≥10与90%库对照；p3 500motifs、固定啤酒motifs、probability.1；p5 DIA仅提出正确配谱前提。剩余：SI Appendix S1强度整数化/分箱/过滤/迭代细节缺；.005/.01/1000/42/3–100及10/20是本地工程默认；本地sklearn批量VB和字典注释不等于作者全部实现，无fixed motifs/Gibbs选择器。 reference_execution/transfer_evaluation保持unverified；不代表SI全量批准。
