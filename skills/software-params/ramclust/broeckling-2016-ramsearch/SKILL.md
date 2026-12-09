---
name: broeckling-2016-ramsearch
description: >
  从 Broeckling 2016 RAMSearch / 1-SToP 论文提取的 RAMClustR 后续注释参数。
  当提到 RAMSearch、1-SToP、RAMClustR、in-source spectrum、RT similarity sigma 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1021/acs.analchem.6b02479"
---

# RAMClustR / RAMSearch：源内谱与保留时间预测注释（2016）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`ramclust`
> 版本（文中）：RAMClustR + RAMSearch GUI；未写死包小版本


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Enabling Efficient and Confident Annotation of LC–MS Metabolomics Data through MS1 Spectrum and Time Prediction |
| 作者 | Broeckling CD, Ganna A, Layer M, Brown K, Sutton B, Ingelsson E, Peers G, Prenni JE |
| 期刊/年 | Anal Chem. 2016;88(18):9226–9234 |
| DOI | 10.1021/acs.analchem.6b02479 |
| PMID / PMC | 27560453 / — |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/ramclust/10.1021_acs.analchem.6b02479__broeckling-2016-ramsearch.pdf` |
| PDF 类型 | `osti_aam`（DOE OSTI `1438015` 作者稿；ACS AuthorChoice。出版社 PDF 本机 403） |

面上 [12] 是 2014 聚类原文 `10.1021/ac501530d`（仍无合法 OA）。本卡用 2016 后续文：同一组的 RAMClustR 工作流 + RAMSearch。**不要把 2014 的 st/sr/maxt 写进本表。** MCP 工具注释同时引用了 2014 与本 DOI。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | RAMClustR 做无监督特征聚类；RAMSearch 用源内 MS1 谱 + 可选 RT 相似对理论库检索 |
| 本文实际做了什么 | 用标样库训练 RF 预测 RT 与加合物/中性丢失强度，构建 ~40k HMDB 1-SToP 理论库并检索 |
| 适用数据 | Waters Xevo G2 TOF，水–甲醇梯度 LC–MS；HMDB / HML 标样 |
| 不适用范围 | 2014 聚类公式里的 σt、sr、maxt 本文未重写数字 |

## 流程总览（本文）

```text
XCMS 峰表 → RAMClustR 聚成化合物谱（方法见 2014，本文不给 st/sr）
→ RAMSearch 提交源内谱（及可选 MS/MS）
→ 与 1-SToP 理论库比 cosine
→ 与 sigmoid 衰减的 RT 相似分合并排序
→ 可选：把 sigma 放到极大以关闭 RT 项
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 观测 RT 漂移 | LC | min | **< 0.15**（约 1.5 年采集） | 该仪器序列上的经验漂移 | literature_example |
| 实测 vs 预测源内谱 cosine | 评价 | — | 大部分 **> 0.8** | 验证集上 actual–predicted 分布 | literature_example |
| 关闭 RT 相似 | RAMSearch | — | 把 retention time tuning value 设为 **100000 s**（effectively RT similarity = 1） | 消融：关掉 RT 后 rank 变差 | literature_example |
| RF 数据划分 | 建模 | — | 训练 / 验证 / 最终测试约 **64% / 20% / 16%** | caret CV 选模后拟合 | literature_example |
| [M+H−2H2O]+ 预测 | RF | r² | 验证集 **0.63** | 该丢失的预测力 | literature_example |
| MCP `st` | RT 衰减 σt | s 或 min | not_reported | 2014 参数，本文未给 5 | not_reported |
| MCP `sr` | 相关权重 | — | not_reported | 未给 0.5 | not_reported |
| MCP `maxt` | 最大 ΔRT | min | not_reported | 未给 2 | not_reported |
| MCP `deep_split` / `min_module_size` | 动态切树 | — | not_reported | 本文未写 | not_reported |
| MCP `cv_threshold` | QC-CV | — | not_reported | 未写 0.3 | not_reported |
| 空白比 | 过滤 | — | not_reported | MCP 注释里的 sample/blank<3 来自 2014 叙述，本文未重复 | not_reported |
| `cor_method` / `linkage_method` / `normalize_method` | 聚类 | — | not_reported | 本文未写 pearson/average/none | not_reported |
| `collapse_method` / `blocksize` | 实现 | — | not_reported | 工程参数 | not_reported |

## 模块与参数

### 1. RAMClustR

- 文中明确：RAMClustR 不依赖预定加合物规则，无监督聚类 MS（可选 idMS/MS）特征。
- 聚类超参指向 2014 文；本地无 2014 PDF 则全部 `not_reported`。

### 2. RAMSearch

- 工作流：XCMS → RAMClustR → RAMSearch 对理论库。
- cosine 与 sigmoid RT 相似分合并；retention time tuning value=1e5 s 用于关掉 RT 项的对照。

## 使用边界

- 不要用本卡数字冒充 2014 `ramclustR(st=, sr=, maxt=)`。
- Waters TOF + 该梯度上的 0.15 min 不要套到别的色谱。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`redundant_feature_filtering_ramclust`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 2014 聚类超参（本文无） | `st`, `sr`, `maxt`, `deep_split`, `min_module_size` |
| 未写 | `cor_method`, `linkage_method`, `normalize_method`, `cv_threshold`, `blocksize`, `collapse_method`, `engine` |
| RAMSearch cosine / sigma | **不是** MCP 聚类参数 |
| 签名未在本文出现 | `qc_tag`, `blank_tag`, `feature_filter_blanks`, `feature_filter_cv`, `max_features` |

## 参考

- DOI: 10.1021/acs.analchem.6b02479
- OSTI: https://www.osti.gov/pages/servlets/purl/1438015
- 本地：`pdf/ramclust/10.1021_acs.analchem.6b02479__broeckling-2016-ramsearch.pdf`
- 2014 聚类原文（无 OA，未建卡）：10.1021/ac501530d

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：RT<.15min、retention-time tuning100000**s**关RT、RF64/20/16、r².63；非RAMClust2014 st/sr/maxt。
- 来源定位：OSTI1438015 author/publisher PDF / Library processing; Building1-SToP; performance。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/broeckling-2016-ramsearch.pdf`；SHA-256 `7c9dafb01891f157f02cf3038e566d5fa1fa4b629c5ad10e001449d6fc108932`（primary_article）。
- 仍缺：2014聚类原文尚未核查；本地聚类参数不能由2016注释文补数。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`redundant_feature_filtering_ramclust`（`input_dir`,`output_dir`,`file_pattern`,`st`,`sr`,`maxt`,`deep_split`,`min_module_size`,`cor_method`,`linkage_method`,`normalize_method`,`qc_tag`,`blank_tag`,`cv_threshold`,`feature_filter_blanks`,`feature_filter_cv`,`collapse_method`,`max_features`,`blocksize`,`engine`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
