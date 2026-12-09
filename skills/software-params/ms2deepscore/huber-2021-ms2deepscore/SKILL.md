---
name: huber-2021-ms2deepscore
description: >
  从 Huber 2021 MS2DeepScore 论文提取的谱分箱、Siamese 网络与 dropout 参数。
  当提到 MS2DeepScore、Siamese、spectral embedding、Monte-Carlo dropout、Tanimoto 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1186/s13321-021-00558-4"
---

# MS2DeepScore：深度学习谱相似度（2021）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 通用 cosine/Jaccard/entropy/模型匹配器继续留在未注册 Python 备份；不能把它们改称 GNPS 的 method 或 library_match operation。当前 GNPS 仅有 library_search、classical_network、fbmn、annotation_propagation，各自输入与真实算法独立核对。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`ms2deepscore`
> 版本（文中）：MS2DeepScore Python 库；在 GNPS 注释谱上训练


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | MS2DeepScore: a novel deep learning similarity measure to compare tandem mass spectra |
| 作者 | Huber F, van der Burg S, van der Hooft JJJ, Ridder L |
| 期刊/年 | J Cheminform. 2021;13:84 |
| DOI | 10.1186/s13321-021-00558-4 |
| PMID / PMC | 34715914 / PMC8556919 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/ms2deepscore/10.1186_s13321-021-00558-4__huber-2021-ms2deepscore.pdf` |
| PDF 类型 | `publisher`（J Cheminform OA） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | Siamese 网络：分箱谱 → 200 维 embedding → 余弦，预测 Tanimoto |
| 本文实际做了什么 | 在约 1.5 万 InChIKey 的 GNPS 谱上训练，并与 modified cosine / Spec2Vec 比较 |
| 适用数据 | LC-MS/MS；bin 10–1000 Da |
| 不适用范围 | Additional file 1 超参搜索本地无文件则不填 |

## 流程总览（本文）

```text
去低峰（<0.1% 最高峰）并最多留 1000 峰
→ 强度平方根变换
→ m/z 10–1000 分成最多 10000 等宽箱（同箱取最高强度）
→ 去掉训练中全空的箱（本文剩 9948）
→ 基网络：Dense 500 → 500 → 200 embedding
→ Siamese 头：两 embedding 余弦，回归 Tanimoto
→ 可选 Monte-Carlo dropout（推理时 dropout=0.2，N=10）
```

## 关键参数

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 低峰过滤 | 预处理 | 相对强度 | **<0.1%** 最高峰删除 | 加速分箱 | literature_example |
| 每谱最多峰 | 预处理 | 峰 | **1000** | 保留最高强度峰 | literature_example |
| 强度变换 | 预处理 | — | **square root** | 减轻最高峰主导 | literature_example |
| 分箱范围 | 输入 | Da | **10.0–1000.0** | 等宽最多 10000 箱 | literature_example |
| embedding 维 | 网络 | — | **200** | 最后一层 | literature_example |
| 隐层 | 网络 | 节点 | **500, 500, 200** | 两层 500 再 200 | literature_example |
| dropout | 正则 | — | **0.2**（第一层后的层） | 训练与 MC dropout | literature_example |
| L1 / L2 | 第一 Dense | — | **10⁻⁶ / 10⁻⁶** | 权重正则 | literature_example |
| batch size | 训练 | — | **32** | Adam | literature_example |
| learning rate | 训练 | — | **0.001** | Adam，MSE | literature_example |
| early stopping | 训练 | epoch | 验证损失 **5** 轮不降则停 | — | literature_example |
| MC dropout N | 不确定度 | 次 | **N = 10** embeddings | 取中位数与 IQR | literature_example |
| Tanimoto 标签 | 监督 | — | RDKit Daylight **2048 bit** 指纹 | 14 字符 InChIKey | literature_example |
| 评价用结构阈值 | 评测 | Tanimoto | 文中一处 **0.6** | “above which we … similar” | literature_example |
| `min_score` | 库匹配 | — | not_reported | 本文预测的是 Tanimoto，不是 0.5 截断 | not_reported |
| `top_k` | — | — | not_reported | 本文未写 | not_reported |
| `mz_tol_da` | — | — | not_reported | 模型吃分箱向量，不是峰匹配容差 | not_reported |
| `ion_mode` | — | — | not_reported 为训练分正负两模型的正文数字 | 数据来自 GNPS 注释谱，未在正文写 MCP 的 dual-mode 文件名 | not_reported |

## 模块与参数

### 1. 分箱

- 10–1000 Da、最多 1 万箱；同箱冲突取最高强度。
- 空箱从训练向量中删除，部署模型的箱数以训练为准。

### 2. 不要把 MCP `min_score=0.5` 写进文献表

- 0.5 出现在文中 Tanimoto **分箱区间**（0.5–0.7）和 IQR 讨论，不是库匹配分数阈值。

## 使用边界

- 超参来自该 GNPS 划分；换库须重训或换官方权重。
- Additional file 1 的网格搜索未下载，不填。

## 与本仓库 MCP 的对应（非本文数字）

Agent B：Python 备份（未注册 MCP）：`library_match_ms2deepscore`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 预训练权重 | `ms2deepscore_model_path` |
| 正/负离子（正文未写死） | `ion_mode` |
| 未写库匹配截断 | `min_score`, `top_k`, `mz_tol_da`, `precursor_mz_tol_da` |
| 签名未在本文出现 | `reference_path` |

## 参考

- DOI: 10.1186/s13321-021-00558-4
- 本地：`pdf/ms2deepscore/10.1186_s13321-021-00558-4__huber-2021-ms2deepscore.pdf`
- 面上项目文献 [34]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：0.1%去噪/1000峰/sqrt、10–1000Da分箱、500-500-200、dropout.2、L1L2=1e-6、Adam.001/batch32/early5、MC10。
- 来源定位：Methods / Spectrum data preparation; Network architecture; Training details; MC dropout。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/huber-2021-ms2deepscore.xml`；SHA-256 `b80cdc3b5b8e26f62568b910cffaa6b56a7ca266a63a62f50bf147531f86cfcb`（primary_article）。
- 仍缺：固定预训练权重版本和训练域未由当前输入证明；分箱宽不等于mz_tol_da。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`library_match_ms2deepscore`（`input_dir`,`output_dir`,`reference_path`,`ms2deepscore_model_path`,`mz_tol_da`,`ion_mode`,`min_score`,`top_k`,`precursor_mz_tol_da`,`precursor_mass_policy`,`precursor_ppm_tolerance`,`precursor_mass_parameter_source`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
