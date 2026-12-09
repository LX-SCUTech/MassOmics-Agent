---
name: wei-2018-imputation
description: >
  从 Wei 2018 缺失值论文提取的 kNN / missForest(RF) / SVD 与 modified 80% rule。
  当提到 kNN、KNNImputer、missForest、BPCA、QRILC、80% rule、MCAR、MNAR 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41598-017-19120-0"
---

# 缺失值填补：质谱代谢组比较研究（2018）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`knn`（兼 missForest / SVD；文中未把 BPCA 作为主推荐方法）
> 版本（文中）：R 3.4.2；`impute`（kNN）、`missForest`（RF）、`pcaMethods`（SVD）、`imputeLCMD`（QRILC）


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Missing Value Imputation Approach for Mass Spectrometry-based Metabolomics Data |
| 作者 | Wei R, Wang J, Su M, Jia E, Chen S, Chen T, Ni Y |
| 期刊/年 | Sci Rep. 2018;8:663 |
| DOI | 10.1038/s41598-017-19120-0 |
| PMID / PMC | 29330539 / PMC5766532 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/knn/10.1038_s41598-017-19120-0__wei-2018-imputation.pdf` |
| PDF 类型 | `publisher`（Sci Rep OA） |

面上项目 [23] 写成 `10.1038/s41598-018-19131-5`，PubMed/PMC 正式 DOI 为 **10.1038/s41598-017-19120-0**（2018 年卷期 8:663）。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | 方法比较 + MetImp 网页；不是单独一个 MCP 二进制 |
| 本文实际做了什么 | 在真实代谢组矩阵上比较 MCAR/MAR 与 MNAR 的填补，给出过滤+方法选择策略 |
| 适用数据 | 评价集主要是已鉴定代谢物矩阵（GC/MS profiling 与 targeted LC/MS），不是 XCMS 全峰表 |
| 不适用范围 | 文中 k 近邻个数、missForest ntree 未给出；不要用 sklearn 默认 n_neighbors=5 填表 |

## 流程总览（本文）

```text
检查原始峰是否能手工补回
→ modified 80% rule 过滤高缺失变量（0%–100% 可调）
→ 判断缺失机制：
   非靶标/profiling 常见 MCAR/MAR → 推荐 RF（missForest）
   靶标、低于检测限的左删失 MNAR → 推荐 QRILC（其次 HM）
→ 再做下游统计
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| modified 80% rule | 过滤 | 检出比例 | **80%** 为策略示例；网页默认过滤 **0%–100% 可调** | 先去掉高缺失变量再填补 | protocol_start |
| kNN 矩阵方向 | kNN | — | 在 **n×p**（样本为行、代谢物为列）上找 **k nearest samples** | 与基因芯片 p×n 找近邻基因相反；作者称这样对代谢组更好 | literature_example |
| kNN 的 k | kNN | 邻居数 | not_reported | 只描述方法，未给出 k | not_reported |
| kNN 距离 | kNN | — | 原文 microarray kNN 用 Euclidean；本文未另给代谢组度量名 | 未写 nan_euclidean | not_reported |
| RF / missForest | MCAR/MAR | — | 推荐为 MCAR/MAR 默认填补 | MetImp 网页默认 RF | protocol_start |
| missForest `ntree` / `maxiter` / `mtry` | missForest | — | not_reported | 只写用 missForest 包 | not_reported |
| SVD 主成分 | SVD | 成分数 | 本评价用 **5** 个 PC，优于包默认 2 | 先 scale+center，再 pcaMethods | literature_example |
| SVD 缩放 | SVD | — | 填补前 scale+center，并用可逆 scale-recover 还原 | 原版 R `scale` 不可逆 | literature_example |
| QRILC | MNAR | — | 左删失 MNAR 推荐；先 **log-transform** 再填 | 提高精度并保证还原后为正 | protocol_start |
| HM / Zero | MNAR | — | HM 次于 QRILC；Zero 与 kNN/RF/SVD 在 MNAR 上表现差 | 不要把 Zero 当默认 | literature_example |
| BPCA | — | — | not_reported 为本文主实验方法 | 引言提到其他软件有 BPCA，本文比较清单是 kNN/RF/SVD/Mean/Median/QRILC/HM/Zero | not_reported |
| `min_intensity` | 强度过滤 | — | not_reported | 本文不做峰面积下限过滤 | not_reported |
| `weights` / `metric` / `scale`（KNNImputer） | sklearn | — | not_reported | 本文用 R `impute`，不是 sklearn | not_reported |
| MCAR 模拟缺失比例 | 评价 | % | 2.5%–50%，步长 2.5% | 仅评价设计，不是分析参数 | literature_example |
| MNAR 模拟 | 评价 | — | 先抽 4%–80% 变量，再在变量内 30%–60% 分位截断 | 仅评价设计 | literature_example |

## 模块与参数

### 1. 过滤

- 缺失比例升高则所有填补都会变差，所以先用 modified 80% rule。
- 80% 是策略语言；网页允许 0–100% 调节，没有跨数据集的唯一数字。

### 2. kNN

- **按样本找邻居**，不是按代谢物找邻居。
- k 未写；Agent B MCP 默认 `n_neighbors=5` 来自 sklearn，**不得写入上表**。

### 3. RF vs QRILC

- 非靶标预处理造成的缺失偏 MCAR/MAR → RF。
- 靶标低于 LOD 的缺失偏 MNAR → QRILC。
- 把 kNN 用在高缺失或 MNAR 上，文中 NRMSE 甚至差于均值/中位数。

## 使用边界

- 评价矩阵是已鉴定代谢物，不是数千 XCMS 特征。
- 不要把 SVD 的 5 个 PC 套到 BPCA MCP。
- sklearn `KNNImputer` 的 `weights`/`metric`/`keep_empty_features` 本文没有。

## 与本仓库 MCP 的对应（非本文数字）

Agent B 工具：

- Python 备份（未注册 MCP）：`feature_filtering_and_missing_value_imputation_knn`
- Python 备份（未注册 MCP）：`missing_value_imputation_missforest`
- Python 备份（未注册 MCP）：`missing_value_imputation_bpca`（本文几乎未测 BPCA）

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| modified 80% rule | `min_presence`（kNN 工具） |
| k（未写） | `n_neighbors` |
| 未写峰面积下限 | `min_intensity` |
| RF / missForest | Python 备份（未注册 MCP）：`missing_value_imputation_missforest` 的 `maxiter`, `ntree`, `mtry`（文中均无数字） |
| SVD 5 PC | **不是** Python 备份（未注册 MCP）：`missing_value_imputation_bpca`；不要把 5 填进 BPCA |
| 未写 | `weights`, `metric`, `scale`, `keep_empty_features`, `seed`, `verbose`, `variablewise` |

## 参考

- DOI: 10.1038/s41598-017-19120-0
- 本地：`pdf/knn/10.1038_s41598-017-19120-0__wei-2018-imputation.pdf`
- 面上项目文献 [23]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：样本为邻居n×p与传统特征邻居不同；SVD5PC不是KNN/BPCA；QRILC左删失先log；RF MCAR/MAR。
- 来源定位：Methods / kNN, SVD, QRILC; Results / MCAR-MAR vs MNAR。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/wei-2018-imputation.xml`；SHA-256 `990a5fe844f54c4f0c8328dc54d0ff32863b28de7b439e16f9993b16e975921b`（primary_article）。
- 仍缺：kNN k未报告；R impute到sklearn metric/weights/scale映射未验证。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`feature_filtering_and_missing_value_imputation_knn`（`input_dir`,`output_dir`,`min_presence`,`min_intensity`,`n_neighbors`,`metadata_csv`,`blank_ratio_threshold`,`presence_filter`,`intensity_filter`,`background_ratio_filter`,`impute_missing`,`all_na_policy`,`sample_column`,`role_column`,`preprocessing_mode`,`auto_neighbors`,`neighbor_scope`,`presence_scope`,`qc_rsd_max`,`qc_detection_min`,`background_subtract`,`negative_to_zero`,`drop_all_zero_features`,`qc_zero_ratio_max`,`missing_value_policy`,`presence_basis`,`qc_measurement_basis`）；见 `src/mcp_server/server.py`。本地k由当前任务选择，论文未报告k，80%rule也不能证明所有任务必须采用0.8。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
