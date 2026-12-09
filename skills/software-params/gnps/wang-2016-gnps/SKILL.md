---
name: wang-2016-gnps
description: >
  从 Wang 2016 GNPS 论文提取的经典分子网络与谱库检索参数。
  当提到 GNPS、molecular networking、modified cosine、Top K、matched peaks、
  variable dereplication 时触发。参数只来自这一篇论文；缺的标 not_reported，
  禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/nbt.3597"
---

# GNPS：全球天然产物社交分子网络（2016）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前本地经典构网通过 `identification_gnps` 的 operation=classical_network 调用；顶层 input_mgf/output_dir，构网阈值放在 parameters。它不执行远程 GNPS 作业。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`gnps`
> 版本（文中）：GNPS 网页平台（gnps.ucsd.edu）；文中未写死软件小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Sharing and community curation of mass spectrometry data with Global Natural Products Social Molecular Networking |
| 作者 | Wang M, Carver JJ, Phelan VV, et al. |
| 期刊/年 | Nat Biotechnol. 2016;34(8):828–837 |
| DOI | 10.1038/nbt.3597 |
| PMID / PMC | 27504778 / PMC5321674 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/gnps/10.1038_nbt.3597__wang-2016-gnps.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/gnps/10.1038_nbt.3597__wang-2016-gnps.html` |
| PDF 类型 | `pmc_html_archive`（历史核查载体；Round3已新增正确主文PDF） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | GNPS：公共 MS/MS 数据共享、谱库检索（dereplication）与分子网络 |
| 本文实际做了什么 | 平台介绍 + 272 个公共数据集的网络/库检索快照；stenothricin 等案例 |
| 适用数据 | LC-MS/MS（文中以天然产物、微生物提取物为主）；节点是谱图，不是色谱特征 |
| 不适用范围 | 特征表+MGF 的 FBMN 是 Nothias 2020，不要把本文当 FBMN 卡；SI Table 8/11 本地无文件则不填具体 job 数字 |

## 流程总览（本文）

```text
MS/MS 谱图（query）
→ 谱库检索：同电荷、前体 m/z 在用户给定 Thompson 容差内、
   共享最少匹配峰、超过用户给定最小 match score；精确匹配用 normalized dot product
→ 可选 variable dereplication：按前体质量差 δ 做 modification-tolerant 匹配
→ 分子网络：谱–谱 modified cosine；超过用户给定最小 match score 的边保留
→  Mutual Top-K：边 (A,B) 仅当 B∈top-K(A) 且 A∈top-K(B)
→ 在线可视化或导出 Cytoscape
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 谱相似度量 | 库检索 / 网络 | — | **normalized dot product**；网络边用 **modified cosine**（0–1） | 精确库匹配用 normalized DP；网络对齐用 modified cosine | literature_example |
| 库检索 `min_cosine`（272 数据集快照） | 库检索 | — | **cosine greater than 0.7** 记为 Identified molecules | 这是该快照的鉴定口径，不是文中写死的软件默认 | literature_example |
| 网络相关谱 `min_cosine` | 分子网络 | — | **0.8**：未鉴定节点与相关分子谱显著匹配；更探索性网络 **0.65**（见 SI Table 8） | 272 个公共数据集的统计口径 | literature_example |
| 成边最小 match score | 网络 / 库检索 | — | **user-defined**，正文无默认数字 | Online Methods 写用户自定义 | not_reported |
| `min_matched_peaks` | 库检索 / 网络 | 峰数 | 建议 **minimum of 6** MS/MS fragment ions（外加母离子）；FDR 细节在 SI | 小分子碎片少，放松会增加错误匹配 | protocol_start |
| 前体容差（MCP `precursor_tol_da` / Thompson） | 库检索 | Th | **user defined Thompson tolerance**，无数字 | 不要填 MCP 的 2.0 Da | not_reported |
| 碎片容差（MCP `fragment_tol`） | 峰匹配 | Da | **user defined fragment mass tolerance**，无数字 | 不要填 MCP 的 0.02 Da | not_reported |
| `precursor_ppm` | — | ppm | not_reported | 正文无 5 ppm。一处实验 putative ID 用 **ppm error <50**，属于该实验不是通用默认 | not_reported |
| `top_k` | 网络拓扑 | 邻居数 | **mutual Top-K**（K 的具体数字正文未写） | 两端互为对方 Top-K 才保留边；正文未写 K=10 | literature_example |
| `max_connected_size` | 连通分量 | 节点数 | not_reported | 本文未写 Maximum Connected Component Size=100 | not_reported |
| `filter_precursor_window` | 前体窗口 | Da | not_reported | 本文未写 ±17 Da | not_reported |
| `min_fragment_intensity` | 碎片强度 | — | not_reported | 本文未写 | not_reported |
| stenothricin job 全参数 | 案例 | — | not_reported | “Full parameters can be found in Supplementary Table 11”，本地无 SI | not_reported |

### 不要误读的数字

- **0.7**：272 数据集快照里库检索“已鉴定分子”的 cosine 口径；**不是** MCP 注释里“GNPS 官方默认 0.7”的替代证明。
- **0.8 / 0.65**：同一快照里网络边/探索性网络的 cosine 口径，与库检索 0.7 不是同一个旋钮。
- **<50 ppm**：NIH 标样 putative identification 的实验阈值，不要写入通用 `precursor_ppm`。
- **FBMN TopK typically 10** 来自 Nothias 2020，本文只写 Top-K 规则、没写 10。

## 模块与参数

### 1. Spectral library searching

- 条件：同前体电荷、前体 m/z 在用户 Thompson 容差内、最少匹配峰、超过用户最小 score。
- 峰对齐做成最大二分图匹配；边连接相差在碎片容差内的峰。

### 2. Molecular network construction

- 节点 = MS/MS 谱；边 = 超过用户阈值的谱–谱匹配。
- Mutual Top-K 过滤后其余边删除。
- 具体 job 参数在 SI Table 11，本地没有则不要填。

## 使用边界

- 表中数字只属于这一篇平台/快照论文。
- 经典 MN 用谱图做节点；Agent B 的 FBMN 卡是另一篇。
- 本文未写的 MCP 参数保持 `not_reported`。
- **不要把 MCP 默认值（min_cosine=0.7、min_matched_peaks=6、fragment_tol=0.02、top_k=10、precursor_tol_da=2.0、max_connected_size=100、±17 Da）整表填进文献取值。** 其中 6 峰是正文建议，可以标 protocol_start；其余无正文数字。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`molecular_networking_gnps`（`molecular_networking_gnps_impl`）。本地实现，不调用 GNPS 网页。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 库检索/网络 cosine 口径 0.7 / 0.8 / 0.65 | `min_cosine`（三者不要混成一个默认） |
| 建议至少 6 个匹配碎片 | `min_matched_peaks` |
| mutual Top-K | `top_k`（K 数字未写） |
| 用户自定义碎片容差 | `fragment_tol` |
| 用户自定义 Thompson 前体容差 | `precursor_tol_da` |
| 未写 | `precursor_ppm`, `max_connected_size`, `filter_precursor_window`, `min_fragment_intensity` |

## 参考

- DOI: 10.1038/nbt.3597
- 本地：`pdf/gnps/10.1038_nbt.3597__wang-2016-gnps.pdf` + `.html`
- 面上项目文献 [30]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：库snapshot>.7、网络.8/.65、建议6片段、mutualTopK规则；质量窗口用户定义；不补2Da/.02Da。
- 来源定位：Online Methods / spectral library matching and molecular networks; Fig.4。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/wang-2016-gnps.html`；SHA-256 `cb29e077598a9cbfe0635c8ef6695b2c24c38f72e7337285bc5e1e7fcd537c99`（primary_article）。
- 仍缺：SI Table8/11未逐表读；平台与本地网络等价性未执行。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`molecular_networking_gnps`（`input_mgf`,`output_dir`,`min_cosine`,`min_matched_peaks`,`fragment_tol`,`top_k`,`precursor_ppm`,`precursor_tol_da`,`max_connected_size`,`filter_precursor_window`,`min_fragment_intensity`,`allow_shifted_fragment_matching`,`max_precursor_shift`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。

## Round3 用户原文逐项核查（2026-10-14）

逐项定位与决策：PDFp4的.8/.65是公共数据集统计的网络口径；p5 Fig4库鉴定>.7，不是统一软件默认。新PDF没有OnlineMethods，既有同篇PMC作者稿HTML S9/P21报告同电荷、用户Thompson前体容差、用户fragment容差、最少匹配峰及最低score；最大二分图匹配归一DP、每谱报告最高库匹配；S10/P22按前体差δ增加修饰容忍匹配；S11/P23先MSCluster合并共识谱、修饰容忍谱间匹配，再mutualTopK，K数字未报告。FAQ的建议至少6个MS2碎片（额外母离子）为protocol_start而非软件默认，FDR细节仍在缺失SI。作者稿另有NIH样品<50ppm实验口径，非通用precursor_ppm。

本地src/tools/GNPS.py/molecular_networking_gnps_impl消费MGF，在本地筛峰/匹配/构网和导出；不调用GNPS网页、无平台共享/作者全部库检索体系，原文MSCluster共识谱也不能仅由当前卡宣称一致。对当前工具按component_method使用，2Da/.02Da/TopK10/连通100/±17Da/.7默认均须tool_default身份。原文数值不自动设置工具参数；科学等价性保持unverified。

本轮来源：/data3/luxiang/Documents/Papers/GNPS2016.pdf；DOI 10.1038/nbt.3597；10页；出版主文10页；GNPS.pdf另为2020FBMN DOI10.1038/s41592-020-0933-6，不能替代2016SI。 SHA-256 4bae86633412db6257ab80a78ea34df86dc3e40bb7c7f0226a421306c238c617。核查定位：PDFp4 网络.8/.65；p5 Fig4库鉴定>.7；p6 stenothricin指SI11；同篇作者稿HTML S9/P21库检索、S10/P22 variable dereplication、S11/P23 MSCluster共识谱与mutualTopK；HTML FAQ建议6个MS2碎片。剩余：新PDF无OnlineMethods且未含SI Table8/11、Note3；质量容差和K数字未知；本地MGF网络不含论文平台数据共享/网页库体系，算法等价性未执行。 reference_execution/transfer_evaluation保持unverified；不代表SI全量批准。

本地字段补充：owner中的precursor_tol_da是兼容字段、不作为网络前体质量差上限，precursor_ppm只写delta_ppm属性；因此与原文库检索Thompson窗口无可执行等价映射。当前默认allow_shifted_fragment_matching=False，不能声明默认执行原文修饰容忍匹配；本地greedy匹配与原文最大二分图匹配亦不同。
