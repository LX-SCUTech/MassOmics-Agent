---
name: bushuiev-2025-dreams
description: >
  从 Bushuiev 2025 DreaMS 论文提取的 MS/MS 自监督嵌入与余弦检索参数。
  当提到 MS-BERT、MSBERT、DreaMS、谱嵌入余弦、transformer 质谱预训练时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41587-025-02663-3"
---

# MS-BERT：DreaMS 大规模 MS/MS 自监督表征（2025）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 通用 cosine/Jaccard/entropy/模型匹配器继续留在未注册 Python 备份；不能把它们改称 GNPS 的 method 或 library_match operation。当前 GNPS 仅有 library_search、classical_network、fbmn、annotation_propagation，各自输入与真实算法独立核对。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`msbert`
> 版本（文中）：DreaMS transformer；最终模型表征维 **1024**、**7** 层 encoder


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Self-supervised learning of molecular representations from millions of tandem mass spectra using DreaMS |
| 作者 | Bushuiev R 等 |
| 期刊/年 | Nat Biotechnol. **2025-05-26 online**；最终卷期 **2026;44(4):630–640**（XML pub-date/volume/issue；不是2025卷44） |
| DOI | 10.1038/s41587-025-02663-3 |
| PMID / PMC | 40410407 / PMC13090125 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/msbert/10.1038_s41587-025-02663-3__bushuiev-2025-dreams.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/msbert/10.1038_s41587-025-02663-3__bushuiev-2025-dreams.html` |
| PDF 类型 | `pmc_html_archive`（hybrid OA；出版社 PDF 本机不可下，参数来自 PMC HTML） |

Lai/Zhang 2024 MSBERT（Anal Chem）closed。历史 Python 备份标签 `MS-BERT`；Python 备份（未注册 MCP）：`library_match_msbert` 实现注释指向该 ACS 文，权重在 HuggingFace。本卡用可获取的大规模 MS/MS **transformer 自监督嵌入 + 余弦** 方法 DreaMS。**不是** ACS MSBERT 原文。`mz_tol_da=0.01`、`min_score=0.5`、`top_k=3` **禁止**写入上表。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | DreaMS：在 GeMS（GNPS/MassIVE 挖掘的 MS/MS）上预训练的 transformer |
| 本文实际做了什么 | 掩码峰 + 色谱保留顺序预训练；零样本余弦相似度；DreaMS Atlas（2.01 亿谱网络） |
| 适用数据 | 实验 MS/MS；GeMS 未处理版 **7.14 亿** 谱；最终预训练用高质量 **GeMS-A10的2400万** 谱，不能把收集总量当预训练高质量子集 |
| 不适用范围 | 不是 Lai 2024 MSBERT tokenizer；MCP 无权重时回退谱熵，那不是本文 |

## 流程总览（本文）

```text
MS/MS 峰 → 连续 2D token（m/z, 强度）+ 前体聚合 token
→ Fourier 特征（正弦/余弦；低/高频）
→ 7 层 transformer encoder（表征 1024 维）
→ 注意力显式加入中性丢失等峰差
→ 嵌入余弦：谱–谱相似 / 10 ppm 结构检索 / Atlas 组网
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 表征维 `d` | 模型 | — | **1024**（final model） | transformer 输出维度 | literature_example |
| 层数 | encoder | 层 | **7**（文中写 BERT 式 encoder 层） | 最终模型 | literature_example |
| Fourier 频率数 | 峰编码 | 频率 | 按 GeMS-A 构造 **1000** 低频 + **5000** 高频，**B=6000** | Methods / PeakEncoder；每频率对应sin和cos，特征维**2B=12000**，不是6000维 | literature_example |
| 零样本相似 | 谱匹配 | — | **余弦**；文中写优于 MS2DeepScore | 无监督嵌入 | literature_example |
| 结构检索窗 | 候选 | ppm | **10 ppm**（同一 2D InChI key，分子池） | 检索任务设定 | literature_example |
| Atlas 规模 | 网络 | 谱 | **2.01 亿** MS/MS | 按 DreaMS 嵌入相似组网 | literature_example |
| GeMS 未处理 | 数据 | 谱 | **7.14 亿** | MassIVE 收集后 | literature_example |
| 注释率背景 | 领域 | — | 现有 ML 工具通常 **<10%** MS/MS 能注释 | 动机，不是阈值 | literature_example |
| MCP `mz_tol_da` | 峰匹配 | Da | not_reported | 没有写成 0.01 Da | not_reported |
| MCP `min_score` | 报告阈 | — | not_reported | 没有写成 0.5 | not_reported |
| MCP `top_k` | 命中数 | 个 | not_reported | 没有写成 3 | not_reported |

## 模块与参数

### 1. 预训练

- 掩码谱峰 + 同实验谱对的保留顺序。
- 注意力直接看中性丢失，不额外加 token。

### 2. 下游

- 可微调到多种注释任务；零样本余弦已能做谱相似。
- 样本级：对一张样品的谱嵌入取平均，可做代谢轮廓。

## 使用边界

- 10 ppm 是该文结构检索池的设定，不是 MCP 峰对齐 0.01 Da。
- **不要把 MCP `mz_tol_da=0.01` / `min_score=0.5` / `top_k=3` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`library_match_msbert`（keyword `MS-BERT` / `MSBERT`）。历史包装函数 `server.py:library_match_msbert_tool`（4629行）调用 Python 实现函数 `library_match_msbert_impl`；当前公开目录已移除该入口。这些历史符号未注册为当前 MCP，也不证明已具备 DreaMS 完整后端。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 嵌入余弦 | 匹配分数 |
| 10 ppm 检索窗 | 不是 `mz_tol_da=0.01` |
| 未写 top-k | `top_k` |
| 本地 checkpoint | `msbert_model_dir`（本文是 DreaMS 权重，不是 MSBERT HF） |
| 签名未在本文出现 | `reference_path`, `precursor_mz_tol_da` |

## 参考

- DOI: 10.1038/s41587-025-02663-3
- 本地：`pdf/msbert/10.1038_s41587-025-02663-3__bushuiev-2025-dreams.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：online2025/issue2026、GeMS714M但预训练A10=24M、1024/7encoder、1000+5000频率B6000而特征2B12000；非MSBERT。
- 来源定位：Methods / GeMS mining, PeakEncoder, TransformerEncoder; ExtendedDataFig3; pub-date。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/bushuiev-2025-dreams.xml`；SHA-256 `4bbe2ecff0ad75944b3aec5131369c1b2f75ff6f4b5dc257487a274fdd7b0fef`（primary_article）。
- 仍缺：Round2已取得并核查SI Tables1–4；不能把DreaMS权重或域直接当MSBERT已支持。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`library_match_msbert`（`input_dir`,`output_dir`,`reference_path`,`msbert_model_dir`,`mz_tol_da`,`min_score`,`top_k`,`precursor_mz_tol_da`,`precursor_mass_policy`,`precursor_ppm_tolerance`,`precursor_mass_parameter_source`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。

## Round2增量审核：2026-10-14

已取得官方SI `dreams_si.pdf`，DOI/title一致；**实际视觉读取** Table S3/S4粗体最优值，避免文本提取丢失粗体后把搜索网格误当最终值。

- S3（论文SI第4页）：learning rate1e-4、warmup5000steps、batch4096、encoder7、heads8、hidden1024、Fourier输出dm980、peak dp24、FFNF depth5/hidden512、FFNP depth2、Graphormer、dropout0.1、weight decay0、masked fraction0.3、按强度抽样且deterministic=True、retention-order loss weight0.2、focal gamma5、GeMS-A10、float32。均 `literature_example`，属于DreaMS预训练，**related_method不注入MSBERT**。
- S4（第5页）：谱相似微调LR5e-6/batch32/Linear/triplet margin0.1；指纹微调LR3e-5/batch32/DeepSets；属性微调LR3e-5/batch512/Linear；氟检测LR5e-5/batch128/Linear/focal alpha0.8/gamma0.5。不同任务不同值，不能拼为同一模型配置。
- S1数据计数起点711,449,200与主文未处理GeMS714million不同；SI表是应用过滤的基准，不改写主文收集总量，也不把二者当同一精确分母。
- S2 HDF5保存128最高峰并zero-pad；主文最终transformer训练60峰，是不同数据保存/训练阶段。

已关闭“SI未取得”的缺口；本地权重身份和MSBERT/DreaMS算法差异仍存在，参考执行/迁移unverified。

### Round2审核绑定的实际来源字节

- `temporary_script/paper_method_knowledge/round2/sources_parameters/dreams_si.pdf`；SHA-256 `e93f8ec0b7c1fa71385fffc3dd49fe81f61de18d1250b4744866a6d58553785f`；范围 `official_SI_Tables1_4_visually_reviewed_bold`。

以上仅支持Round2明确范围；旧来源不足的参数不因取得附件自动晋级，全卡批准/参考执行/科学迁移仍未证明。
