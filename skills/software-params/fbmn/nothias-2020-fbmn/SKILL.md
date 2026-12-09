---
name: nothias-2020-fbmn
description: >
  FBMN：代表谱图与特征定量身份一致的网络决策（2020）；用于来源核对、适用条件和参数决策。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: source_checked_maintext_si_jobs_scope
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41592-020-0933-6"
---

# FBMN：代表谱图与特征定量身份一致的网络决策（2020）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前同一局部 FBMN 生产者通过 `identification_gnps` 的 operation=fbmn 调用；顶层 input_mgf/input_feature_table/output_dir，构网阈值放在 parameters。需要 CSV 与 MGF 的 feature ID 对应；这是本地 GNPS-derived 方法，无远程提交声明。


来源：Nothias LF et al., *Feature-based molecular networking in the GNPS analysis environment*, DOI `10.1038/s41592-020-0933-6`，PMID `32839597`，PMCID `PMC7885687`。审核开放作者稿 `temporary_script/paper_method_knowledge/source_checks/fbmn_paper.html`，正文、Online Methods各导出分支、EDTA案例。此前PMC/EuropePMC SI响应无效；第二批从出版社取得正确SI并核对新增GNPS作业，具体见本卡相应章节。

## 决策顺序与边界

1. 输入已检测/对齐的LC-MS/MS特征表与每feature代表MS2谱图（MGF或对应导出格式），检查feature ID与MS2摘要关联。没有MS2的feature不会因已有定量自动有谱图证据。
2. 选择代表谱方案：Online Methods允许 most intense 或 merged spectra；一条代表谱不等于禁止在feature内合并MS2，也不使用classical MN的MS-Cluster节点计数代替特征丰度。
3. 根据采集精度/碎裂丰富度选择过滤和网络参数；将构网与谱库搜索分成两个决定。网络相似边不是化合物确证；丰度来自峰面积/峰高，不把spectral counts等同定量。
4. 记录算法、谱图处理、库版本/访问日期、身份映射和未匹配feature范围，再解释家族/异构体差异。IMS/CCS能力只属于源平台，不能默认本地支持。

## 原文已核实证据

| 定位 | 原文事实 | 证据类别与限制 |
|---|---|---|
| EDTA例 | top-K rank通常10；谱对中位余弦0.93/0.94 | TopK为`protocol_start`，余弦为`literature_example`观察，不是阈值 |
| NIST1950稀释例 | 定量R²多高于0.7 | `literature_example`结果，不是min_cosine |
| Online Methods/MZmine | GNPS提交≥2.37；merge MS2≥2.40；老项目<2.38另配MS2 | 版本/导出能力事实，不能推出当前MCP语义等价 |
| Online Methods/OpenMS | EDTA等示例OpenMS2.4.0；IDMapper→FeatureLinker→GNPSExport/TextExport | 作者路径与版本，不是本地必装依赖 |
| Online Methods/XCMS | formatSpectraForGNPS；XCMS3_FeatureBasedMN | 组件导出方法，不是参数估计器 |
| 正文未展开；本次已核SI与明确列出的job | cosine、matched peaks、precursor/fragment容差、最大component等每作业值 | 作者作业值只在本卡已核job表列为literature_example；其他未列值未知，不填MCP默认 |

已核的Euphorbia/AGP/NIST参数见下表及第二批job审核；“官方默认”表仍未按历史版本核实，不恢复其背书。保留原任务URL `https://gnps.ucsd.edu/ProteoSAFe/status.jsp?task=672d0a5372384cff8c47297c2048d789` 为候选来源而非已验证事实。

## 本地MCP与参数声明

Python 备份（未注册 MCP）：`molecular_networking_fbmn` 是本地构网（`src/mcp_server/server.py:molecular_networking_fbmn_tool`），不调用GNPS网页或自动做GNPS谱库搜索，输出本地网络/节点资产而非永久GNPS task。`allow_shifted_fragment_matching` 默认false；只有明确选择并核对算法后才比较源平台modified cosine。库匹配是独立已注册工具，须另查合同；网络`min_cosine`不是library阈值。

当前入口声明只保留实际调用层级；下方只读证据逐参数保留原 source/evidence_kind/requirement。外层 method_relation 仅保留迁移限制，不充当单字段的 source/evidence_kind；parameters 对象不提供每个字段的独立证据，A 必须逐项审阅并写入计划的 ParameterEvidence；未知或不适用字段不得执行。输入资产与输出运行目录由实际计划绑定。

```yaml
identification_gnps:
  operation:
    value: fbmn
    method_relation: component_method
  parameters:
    value:
      top_k: 10
    method_relation: component_method
```

参数依据（只读证据，不作为工具调用或自动参数声明解析）：

```text
producer_parameter_evidence:
  top_k:
    value: 10
    evidence_kind: protocol_start
    method_relation: component_method
    source_id: "10.1038/s41592-020-0933-6"
    source_locator: "Online Methods; EDTA in-source fragment case, top-K rank typically 10"
    source: "论文习惯起点；互惠/单向策略需另据本地合同选择，不宣称GNPS完全等价"
    unit: neighbors
  min_cosine:
    evidence_kind: not_reported
    source: "目标作业参数未取得；本文定量R²0.7不是余弦阈值"
```

声明不自动批准来源或启用专家包，当前没有要求任何新任务得到作者家族数/异构体数。

## 使用与证据边界

作者分组、特征数量、趋势与性能结果不作为新任务目标。来源审核仅限下面列出的正文/附件；本地 MCP 合同检查不证明算法等价，参考执行和独立迁移均为 `unverified`。
参数值只在数据、算法、单位和版本条件成立时由 A 选择，关联 `method_trace.method_requirements` 与步骤 `parameter_evidence`；B 记录实际版本/生效参数，C 区分作者事实、本次观察与解释。未知值没有 `value`，不补成工具默认。此卡未独立通过通用准入；注册的专家方法包也须明确启用，盲测不可读取。

## 已补核的Euphorbia原作业参数（后续实际取得）

官方ManageParameters返回有效XML，task字段等于 `672d0a5372384cff8c47297c2048d789`，workflow为FEATURE-BASED-MOLECULAR-NETWORKING，workflow_version1.2.3。资产 `temporary_script/paper_method_knowledge/continuation/fbmn_job.html` 实际为XML，SHA256 `273409d38b61a9c926bdb30ccbef3f6439c928de7671ed348444d17f7af798bd`；定位 `/parameters/parameter[@name=...]`（按真实根元素查询）。这只核对存储作业参数，不是本轮运行或各案例统一参数。

| XML参数名 | 值 | 单位/证据 |
|---|---|---|
| tolerance.PM_tolerance / tolerance.Ion_tolerance | 0.02 / 0.02 | Da；literature_example |
| PAIRS_MIN_COSINE / MIN_MATCHED_PEAKS | 0.70 / 4 | 无量纲/峰数；literature_example，构网 |
| SCORE_THRESHOLD / MIN_MATCHED_PEAKS_SEARCH | 0.7 / 6 | 无量纲/峰数；literature_example，库检索 |
| TOPK / MAXIMUM_COMPONENT_SIZE / MAX_SHIFT | 10 / 100 / 500 | 邻居/节点/Da；literature_example |
| ANALOG_SEARCH / TOP_K_RESULTS | 0 / 1 | 关闭/每query结果数；literature_example |
| FILTER_PRECURSOR_WINDOW / WINDOW_FILTER / MIN_PEAK_INT | 1 / 1 / 0 | 开关/开关/强度；窗口具体算法不由布尔值证明 |
| QUANT_FILE_NORM / GROUP_COUNT_AGGREGATE_METHOD | RowSum / Mean | 作业策略；literature_example，不是本地必选 |

AGP/NIST其他已核作业及SI见第二批章节，存在链接与响应冲突的任务仍不作FBMN证据；本地FBMN与GNPS服务过滤/shift/library算法未验证等价。本次新任务参数未知声明仍有效，不能因历史job数值填为当前默认。


## 第二批正确SI与作业审核（2026-10-14）

上文“SI未取得、其他job参数未知”为此前范围。本次已取得出版社正确SI，封面题名/DOI匹配，`temporary_script/paper_method_knowledge/round2/fbmn_nature_si.pdf` SHA256 `965fa4d38ef59991cfc9bb8bc736a1f8abee4e53cfc65d96822af5238c4f0f05`。SI不是当前软件默认。

- SI Supplementary Note1（PDF12–13页）：Euphorbia分级提取物中min2 occurrences/min2 isotopes会减少节点/家族并丢弃仅单次出现或低丰度缺13C的信号。它们是`literature_example`过滤条件，不是通用前置要求。SI讨论“更高注释率”与“更多unique annotations”不等价，不能选择参数以达到作者数量。
- SI Note3（PDF16–17页）：FBMN定量来自色谱峰面积/峰高；MS-Cluster scan count或precursor sum不能等同相对定量。比较中的OpenMS缺gap filling是其低浓度检出差异的一项作者解释，不表示所有OpenMS都没有gapfill。R²0.92/0.71等是作者比较结果，不是cosine/验收阈值。
- SI Note4（PDF22页）：大队列历史例需要较高噪声/强度阈值与occurrence/isotope过滤以限计算量，伴随低丰度损失；不因8小时/内存/注释率数字为新任务设置目标，也不把2019/2020限制当成当前所有软件能力。
- SI Figure2（PDF3页视觉核对）显示precursor/fragment0.02Da；Figure6只显示HIGHRES preset而未展开全部算法数值，不能由截图推导所有默认值。Figure4说明MS1/MS2配对自MZmine2.27可用，与2.37提交/2.40合并导出版本不是同一功能。

### 已核对的其他原文链接作业参数

资产/原始hash及参数见 `round2/fbmn_jobs_review.json`，均核对响应task字段；下列仅实际workflow为FEATURE-BASED-MOLECULAR-NETWORKING才列为FBMN。全部为`literature_example`，与本地后端等价仍未证明。

| 作者案例/原作业 | workflow版本 | precursor/fragment Da | network cosine/peaks | library score/peaks | 定位 |
|---|---|---|---|---|---|
| AGP/MZmine2 | 1.2.3 | 0.02/0.02 | 0.6/3 | 0.6/3 | task0a8432b5891a48d7ad8459ba4a89969f |
| NIST1950/MZmine | 1.2.3 | 0.01/0.01 | 0.7/6 | 0.65/3 | taskf443cad083be4979aedd2af0f97b9fe9 |
| NIST1950/OpenMS导出 | release_17 | 0.02/0.02 | 0.7/6 | 0.7/6 | task53bcfa39fa674c749b4da0b613df1b8d |

上表TopK10/component100由各XML确认；仅存储值，不证明运行软件回读或当次任务成功。workflow release_17不是上游OpenMS2.4.0，版本轴须分开。

### 原文链接与返回身份冲突

原文EDTA叙述的task8f40420c11694cf9ab06fdf7a5a4c53b当前返回METABOLOMICS-SNETS-V2且描述Euphorbia；原文IMS FBMN链接0d89db67b0974939a91cb7d5bfe87072也返回METABOLOMICS-SNETS-V2。不能因论文称FBMN就把它们响应数值作为正确FBMN配方。保留链接/响应冲突与时间快照，待作者勘误或正确历史任务证明。NIST的taskdaf3...是classical MN，d6a...是OPENMS上游任务，均不混进上表。科学执行仍unverified。
