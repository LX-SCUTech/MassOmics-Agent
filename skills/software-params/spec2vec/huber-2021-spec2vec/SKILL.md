---
name: huber-2021-spec2vec
description: >
  从 Huber 2021 Spec2Vec 论文提取的 Word2Vec 谱相似度与库检索参数。
  当提到 Spec2Vec、spec2vec、Word2Vec、peak@、loss@、intensity_weighting、
  missing fraction 时触发。参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1371/journal.pcbi.1008724"
---

# Spec2Vec：从结构关系学习谱相似度（2021）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 通用 cosine/Jaccard/entropy/模型匹配器继续留在未注册 Python 备份；不能把它们改称 GNPS 的 method 或 library_match operation。当前 GNPS 仅有 library_search、classical_network、fbmn、annotation_propagation，各自输入与真实算法独立核对。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`spec2vec`
> 版本（文中）：Python 包 spec2vec + matchms（>=0.6.0 用于余弦对照）；GNPS 库 2020-05-11


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Spec2Vec: Improved mass spectral similarity scoring through learning of structural relationships |
| 作者 | Huber F, Ridder L, Verhoeven S, Spaaks JH, Diblen F, Rogers S, van der Hooft JJJ |
| 期刊/年 | PLoS Comput Biol. 2021;17(2):e1008724 |
| DOI | 10.1371/journal.pcbi.1008724 |
| PMID / PMC | 33591968 / PMC7909622 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/spec2vec/10.1371_journal.pcbi.1008724__huber-2021-spec2vec.pdf` |
| PDF 类型 | `publisher`（PLOS OA） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | Spec2Vec：把 MS/MS 转成 document，用 Word2Vec 学峰/丢失共现，再对谱向量做余弦 |
| 本文实际做了什么 | 在 GNPS AllPositive / UniqueInchiKeys 上训练并与 cosine / modified cosine 比较 |
| 适用数据 | LC-MS 正离子 GNPS 谱；文中未系统评测 GC-MS |
| 不适用范围 | Word2Vec 其余超参见 S1 Text，本地无 SI 则标 `not_reported` |

## 流程总览（本文）

```text
GNPS 谱 → 清洗 InChIKey
→ 去掉 m/z 不在 [0,1000] 的峰；谱峰数 <10 则丢弃
→ 每谱最多保留 0.5×parentmass 个峰（按强度）
→ 峰写成 peak@xxx.xx（两位小数）；中性丢失 5–200 Da 写成 loss@xxx.xx
→ gensim Word2Vec（CBOW，window=500，negative=5）
→ 谱向量 vS = Σ sqrt(wi)·vi ；两谱 Spec2Vec = cosine(vS1, vS2)
→ 可选：未知词的 missing fraction 超阈值则不返回分数
```

## 关键参数

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| m/z 范围 | 预处理 | Da | **[0, 1000]** | 范围外的峰删除 | literature_example |
| 最少峰数 | 预处理 | 峰 | **10** | 少于此数的谱丢弃 | literature_example |
| 每谱最多峰数 | 预处理 | 峰 | **0.5 × parent mass** | 随母离子质量线性放大 | literature_example |
| 词的小数位 | document | 位 | **2**（peak@200.45） | 所有展示结果 | literature_example |
| 中性丢失窗 | document | Da | **5.0–200.0** | precursor−peak | literature_example |
| Word2Vec window | 训练 | — | **500**（整张谱都算上下文） | 峰无语序 | literature_example |
| Word2Vec 类型 | 训练 | — | **CBOW** 优于 skip-gram | 本文观察 | literature_example |
| negative sampling | 训练 | — | **negative = 5**；15（AllPositive）至 50（UniqueInchikey）epoch | 过长训练会变差 | literature_example |
| 强度加权 | 谱向量 | — | **wi 为相对强度（max=1），再乘 sqrt(wi)** | 对应 MCP `intensity_weighting_power=0.5` 的文献来源 | literature_example |
| missing fraction 阈值 | 未知峰 | 比例 | 文中示例 **<0.05** | 未知高峰太多则不打分 | protocol_start |
| 库检索前体容差 | 评测 | ppm | **1 ppm** | 先按前体筛候选 | literature_example |
| 对照 cosine | 评测 | Da, 峰数 | tolerance **0.005**，min_match **6**（cosine）/ **10**（modified cosine） | 不是 Spec2Vec 自身阈值 | literature_example |
| cosine 去噪 | 对照方法 | 相对强度 | **<0.01** 的峰忽略 | 只用于 cosine，不是 Spec2Vec 过滤 | literature_example |
| `min_score` | 库匹配截断 | — | not_reported | 本文未给 0.2 | not_reported |
| `top_k` | 返回条数 | — | not_reported | 本文未写 | not_reported |
| `mz_tol_da`（Spec2Vec 自身） | — | — | not_reported | Spec2Vec 不按 Da 匹配峰，词已二位小数离散 | not_reported |
| Word2Vec vector_size / alpha / decay | 训练 | — | **300 / 0.025 / 每epoch衰减0.00025** | 本轮核查 S1 Text “Spec2Vec model parameters”；未在该段报告min_count/sample/workers，不补软件默认 | literature_example |

## 模块与参数

### 1. Document

- 峰与 5–200 Da 丢失都进词表。
- 两位小数离散，不是 MCP 的 0.01 Da 滑动窗。

### 2. 加权求和

- 谱向量用 sqrt(强度) 加权词向量后余弦。不要把 MCP 默认 0.5 另写成“论文没写的数字”——论文公式就是平方根。

### 3. missing fraction

- 示例阈值 5%，不是仓库默认 10%。禁止把 10 填进上表。

## 使用边界

- AllPositive / UniqueInchikey 的 epoch 不能当任意小库的训练处方。
- 正离子预训练模型不能直接当负离子默认。

## 与本仓库 MCP 的对应（非本文数字）

Agent B：Python 备份（未注册 MCP）：`library_match_spec2vec`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| sqrt 强度加权 | `intensity_weighting_power` |
| missing fraction 示例 0.05 | `allowed_missing_percentage`（单位是百分数；文中是比例） |
| 预训练模型 | `spec2vec_model_path` |
| 未写截断分 | `min_score`, `top_k` |
| 词离散而非 Da 窗 | `mz_tol_da`（仅回退 cosine 时使用） |
| 库检索 1 ppm 前体 | `precursor_mz_tol_da`（MCP 默认 None；文中是 ppm 不是 Da） |
| 签名未在本文出现 | `reference_path` |

## 参考

- DOI: 10.1371/journal.pcbi.1008724
- 本地：`pdf/spec2vec/10.1371_journal.pcbi.1008724__huber-2021-spec2vec.pdf`
- 面上项目文献 [35]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：peak二位/loss5–200、sqrt强度、missing<.05例、window500/CBOW；SI维300/LR.025每epoch-.00025。
- 来源定位：Methods / documents and model training; S1 Text Spec2Vec model parameters。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/huber-2021-spec2vec.xml`；SHA-256 `101edc62f020627a3d8a78ac0b145613d5b0ed0fb434a28f0297725adc21b705`（primary_article）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/huber-2021-spec2vec_S1.pdf`；SHA-256 `d2514f110906172f51abfaf053381d44d00bf068d85f321b86ee44a801b4a6ae`（supplement）。
- 仍缺：不同预训练模型域及词表版本必须另绑定；min_score/top_k无论文通用阈值。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`library_match_spec2vec`（`input_dir`,`output_dir`,`reference_path`,`spec2vec_model_path`,`mz_tol_da`,`min_score`,`top_k`,`intensity_weighting_power`,`allowed_missing_percentage`,`precursor_mz_tol_da`,`precursor_mass_policy`,`precursor_ppm_tolerance`,`precursor_mass_parameter_source`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
