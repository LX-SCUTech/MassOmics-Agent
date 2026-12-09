---
name: diguida-2016-processing
description: >
  从 Di Guida 2016 代谢组预处理比较文提取的 pcaMethods BPCA 用法（非 Stacklies 2007 原文）。
  当提到 Bayesian PCA、BPCA、pcaMethods 填补、UHPLC-MS missing value imputation 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1007/s11306-016-1030-9"
---

# Bayesian PCA：UHPLC-MS 预处理比较中的 pcaMethods（2016）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`bpca`
> 版本（文中）：R 3.0.2；`pcaMethods`（Stacklies 2007）做 BPCA 填补


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Non-targeted UHPLC-MS metabolomic data processing methods: a comparative investigation of normalisation, missing value imputation, transformation and scaling |
| 作者 | Di Guida R, Engel J, Allwood JW, Weber RJM, Jones MR, Sommer U, Viant MR, Dunn WB |
| 期刊/年 | Metabolomics. 2016;12:93 |
| DOI | 10.1007/s11306-016-1030-9 |
| PMID / PMC | 27123000 / PMC4831991 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/bpca/10.1007_s11306-016-1030-9__diguida-2016-processing.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/bpca/10.1007_s11306-016-1030-9__diguida-2016-processing.html` |
| PDF 类型 | `pmc_html_archive`（Springer Open；参数来自 PMC HTML） |

OUP 上 Stacklies 2007 pcaMethods 应用短文（`10.1093/bioinformatics/btm069`）本机被 Cloudflare 挡住，未建那张卡。本卡是代谢组里**实际调用 pcaMethods BPCA** 的比较研究。Oba 2003 方法原文同样无 OA。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | 比较 SV/MN/MD/KNN/BPCA/RF 填补 + 多种归一化/变换/缩放；BPCA 用 Bioconductor `pcaMethods` |
| 本文实际做了什么 | 在过滤后的完全矩阵上随机挖洞算 NRMSE；再在改过强度的血清数据上看 univariate / PCA / PLS-DA 假阳性 |
| 适用数据 | 哺乳动物 UHPLC-MS（血清等）；LTQ-FT、m/z 100–1000 |
| 不适用范围 | 作者仅对**单变量分析**推荐 PQN + no MVI + no transformation/scaling；PCA 推荐 RF 填补 + glog + no scaling，PLS-DA 摘要推荐 KNN + glog + no scaling；BPCA 是比较方法，不是全部分析的统一默认 |

## 流程总览（本文）

```text
XCMS 峰表
→ 质控过滤
→ 评价 1：去掉含缺失的特征，再随机引入缺失，比较 6 种 MVI 的 NRMSE
→ 评价 2：280 种 归一化×填补×变换×缩放 排列，看 t/Mann–Whitney、PCA、PLS-DA
→ 按下游目标选择：单变量 PQN + 不填补/不变换/不缩放；PCA PQN + RF + glog + 不缩放；PLS-DA 按摘要为 PQN + KNN + glog + 不缩放
→ 正文 Discussion 的 PLS-DA 最终推荐段另写 SUM + KNN + glog + 不缩放，和摘要 PQN 存在差异；保留原文差异，不伪造唯一配方
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| BPCA 实现 | 填补 | — | R **pcaMethods**（Stacklies 2007） | 与 missForest、impute::KNN 并列 | literature_example |
| MCP `n_components` / nPcs | BPCA | 成分 | not_reported | 未写 nPcs=5 或包默认 2 | not_reported |
| MCP `scale` | BPCA | — | not_reported | 未写 scale=none | not_reported |
| MCP `seed` | 随机 | — | not_reported | 无 123 | not_reported |
| KNN 的 k（对照方法） | KNN | 邻居 | **k = 10**，欧氏距离，按**特征**找近邻 | 不是 BPCA 参数 | literature_example |
| 推荐工作流 | 协议 | — | **单变量：PQN + 不填补/不变换/不缩放**；PCA/PLS-DA 另择 | Abstract Results / Discussion；填补风险讨论限单变量，不能扩展成全部下游禁止填补 | protocol_start |
| PLS-DA 成分 | 下游 | — | **十折交叉验证** 选最优成分 | mixOmics / pcaMethods 做 PCA/PLS-DA，不是填补 nPcs | literature_example |
| 显著性 | 单变量 | q | **q < 0.05** | 280 排列评价 | literature_example |
| 人为 fold 窗 | 评价构造 | — | 未改强度峰 fold **0.8–1.2** 视为不应显著 | 仅评价设计 | literature_example |
| 血清示范 | 数据 | — | 64 针（46 biological + 18 QC），3837 特征，正离子 | LTQ-FT Ultra | literature_example |

## 模块与参数

### 1. BPCA 填补

- 正文定义：用贝叶斯 PCA 回归填缺失，填入值不在样本间或特征间简单重复。
- **没有**给出 nPcs、是否 scale/center。

### 2. 作者结论 vs MCP

- 过滤后缺失与 m/z、RT、强度无相关是本文数据观察；推荐不填补仅限单变量。PCA/PLS-DA 的推荐不同，且 PLS-DA 摘要与 Discussion 对 PQN/SUM 的表述不一致。
- Python 备份保留 Python 备份（未注册 MCP）：`missing_value_imputation_bpca`；若要用 BPCA，nPcs 需另找文献或自己交叉验证，**不能**用本文或 MCP 默认 5 冒充文献。

## 使用边界

- 不要把“本文测过 BPCA”理解成“本文推荐 BPCA”。
- 不要把 KNN k=10 写进 BPCA 工具。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`missing_value_imputation_bpca`（`pcaMethods::pca(method="bpca")`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| pcaMethods BPCA | 工具身份 |
| nPcs / scale | `n_components`, `scale`（本文均未写） |
| 未写 | `seed` |

## 参考

- DOI: 10.1007/s11306-016-1030-9
- 本地：`pdf/bpca/10.1007_s11306-016-1030-9__diguida-2016-processing.pdf` + `.html`
- Stacklies 2007（未收录全文）：10.1093/bioinformatics/btm069

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：pcaMethods BPCA身份；nPcs/scale/seed未知；KNNk10为特征邻居；10-fold只选PLS-DA；noMVI仅单变量。
- 来源定位：Abstract Results; §2.1.2 MVI; §2.2.2; Discussion。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/diguida-2016-processing.xml`；SHA-256 `2bf53577ff1218765e99238060140bc9be8dc7b4ba666c205a07d9b58db83c01`（primary_article）。
- 仍缺：PLS-DA摘要PQN与Discussion最终推荐SUM不一致；Round2取得出版社附件11却内部自称SI9 PCA结果表，推荐协议身份仍未解决，不能唯一配方化。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`missing_value_imputation_bpca`（`input_dir`,`output_dir`,`n_components`,`scale`,`seed`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。

### Round2附件身份差异

实际取得出版社“Supplementary material11”URL（11306_2016_1030_MOESM11_ESM.xlsx），xlsx内唯一工作表 `rank_rmv_smpls_NEW_with_FC_coun`，A1自称 **SI9. Multivariate results applying PCA for all280 permutations**，283行×28列。这是PCA各预处理排列的作者结果表，不是可据文件号猜测的推荐协议。

因此不以该附件消解PLS-DA摘要PQN/Discussion SUM差异，亦不把排名、方差或p值变成新任务验收数量。该表有BPCA/其它MVI排列，但没有nPcs、scale或seed数值；参数未知保持未知。后续需真正说明推荐工作流的SI文档内容/作者更正，不能仅提供名为SI11的文件。

### Round2审核绑定的实际来源字节

- `temporary_script/paper_method_knowledge/round2/sources_parameters/bpca_si11.zip`；SHA-256 `fe68b92c9de24ea38690f566e5df7d75014bb7d0e09175b8d41e2abfd0be7c34`；范围 `publisher_attachment_with_internal_identity_mismatch`。
- `temporary_script/paper_method_knowledge/round2/sources_parameters/bpca_source_page.snapshot`；SHA-256 `8602bcb2d22e86c989114fd3147bd6a68500716b26a03c25c4cb035cf57ce8e4`；范围 `publisher_attachment_listing`。

以上仅支持Round2明确范围；旧来源不足的参数不因取得附件自动晋级，全卡批准/参考执行/科学迁移仍未证明。
