---
name: wen-2017-metax
description: >
  从 Wen 2017 metaX 论文提取的峰过滤、归一化、VIP 与差异特征阈值。
  当提到 metaX、metaXpipe、peakStat、QC-RSC、glog、VIP、fold change 1.5 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1186/s12859-017-1579-y"
---

# metaX：代谢组数据处理软件（2017）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`metax`
> 版本（文中）：R 包 metaX + 网页 http://metax.genomics.cn/；本文未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | metaX: a flexible and comprehensive software for processing metabolomics data |
| 作者 | Wen B, Mei Z, Zeng C, Liu S |
| 期刊/年 | BMC Bioinformatics. 2017;18:183 |
| DOI | 10.1186/s12859-017-1579-y |
| PMID / PMC | 28327092 / PMC5361702 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/metax/10.1186_s12859-017-1579-y__wen-2017-metax.pdf` |
| PDF 类型 | `publisher`（BMC OA） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | metaX：可从 mzXML（XCMS+CAMERA）或峰表进入，做过滤、填补、归一化、单/多变量统计 |
| 本文实际做了什么 | 描述完整工作流，并用冠心病（CHD）血浆数据集比较归一化、给出差异特征准则 |
| 适用数据 | LC/MS 或 GC/MS 非靶标；CHD 示例含 QC |
| 不适用范围 | Additional file 1 的全表数字本地未另存则不抄；网页服务是否仍可用与参数抽取无关 |

## 流程总览（本文）

```text
mzXML → XCMS 检峰 → CAMERA 注释
  或直接读峰表
→ 过滤：QC 检出率 <50% 或实验样本检出率 <20% 删除
→ 缺失值填补：KNN / BPCA / svdImpute / missForest
→ 变换（log / glog / 立方根）+ 缩放（Pareto / vast / range / autoscaling / level）
→ 可选：Hotelling T2 椭圆去离群（默认三轮）
→ 归一化：sum / PQN / VSN / quantile / QC-RSC / SVR / ComBat
→ QC CV 过滤（文中推荐 CV ≤ 30%）
→ 统计前去掉 QC
→ t 检验或 Mann-Whitney + BH-FDR；PCA / PLS-DA / OPLS-DA + VIP
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| QC 最低检出率 | 峰过滤 | 比例 | **50%**（检出 <50% 的 QC 则删） | 预处理第一步 | protocol_start |
| 实验样本最低检出率 | 峰过滤 | 比例 | **20%**（检出 <20% 则删） | 与 QC 规则同时使用 | protocol_start |
| 缺失填补方法 | 填补 | — | KNN、BPCA、svdImpute、missForest 四选一 | 过滤后保留的缺失再填 | protocol_start |
| 去离群轮数 | PCA T2 | 轮 | 默认 **3** 轮 | 前两主成分椭圆外样本删除后重算 | protocol_start |
| QC CV 阈值 | 归一化后过滤 | CV | **≤ 30%** 一般推荐；用户可改 | “generally, CV values ≤ 30% are recommended” | protocol_start |
| CHD 示例归一化 | 归一化 | — | 比较后选 **SVR** 为该数据下游默认 | Table 2：SVR 后 QC 中 CV≤30% 的峰最多 | literature_example |
| 变换 / 缩放（CHD 多变量） | PCA/PLS-DA | — | **glog** + **Pareto** + centering | 统计段描述 | literature_example |
| `ncomp` PCA（CHD） | PCA | 成分数 | **2** | “two components are selected” | literature_example |
| `ncomp` PLS-DA（CHD） | PLS-DA | 成分数 | **2** | 该示例选两成分 | literature_example |
| OPLS-DA 成分（CHD） | OPLS-DA | — | 1 个正交 + 1 个预测 | 该示例 | literature_example |
| `VIP` | 差异特征 | — | **≥ 1** | Table 2 注 b 与结果段 | literature_example |
| 校正 p / q | 差异特征 | — | **≤ 0.05** | q-value 或 BH 校正 p（t 或 Mann-Whitney） | literature_example |
| fold change | 差异特征 | 倍数 | **≥ 1.5 或 ≤ 0.667** | 与 VIP、q 同时使用 | literature_example |
| `test_method` | 单变量 | — | Students t-test 与 Mann-Whitney U test 都提供 | CHD 结果分别报告两种 | protocol_start |
| BH-FDR | 多重检验 | — | 使用 Benjamini-Hochberg | 单变量 | protocol_start |
| `ratio_pairs` | 多组比较 | — | not_reported | 本文 CHD 为疾病 vs 健康两组，未写 ratioPairs 语法 | not_reported |
| `seed` | 随机种子 | — | not_reported | 本文未写 | not_reported |
| PLS 置换次数 nperm | 模型显著性 | 次 | not_reported | 提到 permutation testing，无次数 | not_reported |

MCP 的 `log2fc_threshold=0.58` 对应 log2(1.5)≈0.585。本文写的是**线性 fold change 1.5 / 0.667**，不是 log2 空间阈值；对应时需换算，不要把 0.58 写进上表冒充原文。

## 模块与参数

### 1. 过滤与填补

- 先按 QC 50% 与实验样本 20% 删峰，再填补。
- 填补实现了 KNN/BPCA/svdImpute/missForest，本文未指定该 CHD 示例用哪一种。

### 2. 归一化

- QC-RSC 的平滑比例由 LOOCV 自动选。
- Table 2 在该 CHD 数据上 SVR 保留的低 CV 峰最多，因而被选为该数据下游默认，不是跨研究默认。

### 3. 差异特征

- 同时满足：校正 p≤0.05、FC≥1.5 或 ≤0.667、VIP≥1。
- 统计前从矩阵中去掉 QC。

## 使用边界

- CHD 的 ncomp=2、SVR、glog+Pareto 只属于该数据集。
- 20% 实验样本规则比仓库 kNN 工具的 80% presence 更松；不要混用两篇的过滤规则而不加说明。
- 本文未写的 MCP 参数保持 `not_reported`。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`statistical_analysis_metax`（`statistical_analysis_metax_impl`）。仓库实现是 Python 近似 `peakStat`，不是安装官方 R 包。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| PCA 两成分（CHD） | `ncomp_pca` |
| PLS-DA 两成分（CHD） | `ncomp_plsda` |
| t / Mann-Whitney | `test_method`（`t` 或非参） |
| VIP ≥ 1 | `vip_threshold` |
| 校正 p ≤ 0.05 | `pvalue_threshold` / `padj_threshold` |
| FC ≥ 1.5 或 ≤ 0.667 | `log2fc_threshold`（需换算；原文不是 0.58） |
| BH-FDR | `use_fdr` |
| 未写 | `seed`, `ratio_pairs` |
| QC 50% / 实验 20% / CV≤30% | MCP 统计工具未暴露；更接近前置过滤/归一化步骤 |

## 参考

- DOI: 10.1186/s12859-017-1579-y
- 本地：`pdf/metax/10.1186_s12859-017-1579-y__wen-2017-metax.pdf`
- 面上项目文献 [24]（DOI 以 BMC 18:183 为准，不是 s12859-017-1578-z）

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：QC50%/样本20%、CV30%、PCA/PLS2、VIP≥1、q≤.05、FC1.5/.667；log2换算~.585非原文0.58。
- 来源定位：Pre-processing; Removal of outliers; Normalization; Statistical analysis; Table2。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/wen-2017-metax.xml`；SHA-256 `c844a0d80af0efa2dbdafb1a97b3dd921cbd40f64342d762fb7313717983e1a2`（primary_article）。
- 仍缺：本地Python统计组件并非官方R metaX全平台；预处理/缩放未由statistical_analysis_metax全部实现。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`statistical_analysis_metax`（`input_dir`,`output_dir`,`metadata_csv`,`ncomp_pca`,`ncomp_plsda`,`test_method`,`vip_threshold`,`pvalue_threshold`,`padj_threshold`,`log2fc_threshold`,`use_fdr`,`seed`,`ratio_pairs`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
