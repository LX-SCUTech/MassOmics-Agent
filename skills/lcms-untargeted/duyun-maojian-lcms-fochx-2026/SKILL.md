---
name: duyun-maojian-lcms-fochx-2026
description: '都匀毛尖 LC-MS 方法参考（Xia et al., Food Chemistry X, 2026），用于明确指定 DOI 10.1016/j.fochx.2026.103843
  或该论文的方法复现及比较；不作为普通茶叶或 FBMN 项目的默认管线。

  '
metadata:
  doi: 10.1016/j.fochx.2026.103843
  platform: lcms-untargeted
  priority: paper_reproduction
  activation_terms:
  - 10.1016/j.fochx.2026.103843
  - 都匀毛尖
  - Duyun Maojian
  - duyun-maojian-lcms-fochx-2026
  keywords:
  - 10.1016/j.fochx.2026.103843
  - 都匀毛尖
  - Duyun Maojian
  source_type: application_paper
  method_relation: direct_method
  source_check: source_checked
  contract_check: unverified
  review_scope: 正文2.4/2.7/3.3、图5、正确附件mmc1.docx Section2–4；不证明参考执行或迁移
  source_locator: PMC13091367.1; mmc1.docx Section2–4; Figure5
  reference_execution: unverified
  transfer_evaluation: unverified
---


# 都匀毛尖 LC-MS 方法参考

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前完整 MZmine 流程入口为 `ms_preprocessing_mzmine`：顶层 input_dir/output_dir，workflow/export_ms2/gap_filling 等生产者设置放在 parameters；部分算法与版本兼容能力仍须按真实生产者核查。
- 当前同一局部 FBMN 生产者通过 `identification_gnps` 的 operation=fbmn 调用；顶层 input_mgf/input_feature_table/output_dir，构网阈值放在 parameters。需要 CSV 与 MGF 的 feature ID 对应；这是本地 GNPS-derived 方法，无远程提交声明。
- 通用 cosine/Jaccard/entropy/模型匹配器继续留在未注册 Python 备份；不能把它们改称 GNPS 的 method 或 library_match operation。当前 GNPS 仅有 library_search、classical_network、fbmn、annotation_propagation，各自输入与真实算法独立核对。
- 旧 SIMCA 包装器保留为未注册 Python 备份，不能机械改为当前 PLS-DA/OPLS-DA。当前 03 方法需另行选择与验证 view、metadata、样本/特征身份及后端；开源算法不证明商业 SIMCA 项目复现。
- 独立原始格式转换没有当前 MCP 入口。需要真实外部工具/未注册 Python 备份并核对命令、MS1/MS2 保留和版本；新 01 完整流程不自动承担原论文的独立转换方法。



## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 适用与自主判断

明确复现或引用这篇论文时，以已知方法条件作为对照；仅提到都匀毛尖时可检索参考，
仍需按用户研究问题判断适用部分。文件名前缀、QC、茶叶、MZmine 或 FBMN 不能单独锁定论文流程。
用户明确选择优先。智能体可根据数据、算法能力和证据选择工具、替代实现和后续分析，
记录理由、方法偏差及预期信息收益。不要因工具类型名称机械加入 CAMERA、过滤或 kNN。

机器块的 `required` 表示忠实方法比较需要落实的已知条件，不表示强行覆盖用户或有理由的替代选择。
普通标量为推荐配置。未注册条件必须保留为方法能力缺口，不能静默删除或硬塞给工具。
软件有效参数、输入角色和实际执行产物才是落实证据；计划里写了不等于执行完成。

## 方法证据与可比性

- 正文 2.4/2.7/3.3：Thermo .raw → MSConvert peak picking（MS1+MS2；vendor算法是本地选择）→ MZmine 4.3.0
  → SI R 前处理/MetNormalizer → GNPS FBMN 与多库/自建谱库 → SIMCA 14.1 统计。
- SI 列出 15 生物样本、5 QC、11 Blank，角色合计 31；这是作者附件设计，当前任务输入须另核对；SI 文字“32”与角色合计冲突，不伪造样本。
- 本地 FBMN 与公共谱库候选是替代分析，不等于作者 GNPS 作业和 MSI level 2 注释集合。
- 历史 Python 备份 statistical_analysis_simca(model_type=plsda) 描述过开源 ropls 多响应 PLS-DA、4 成分及 200 次置换，
  名称不代表商业SIMCA。该包装器已不属于公开 MCP；若另行授权使用 Python 备份或 mixOmics 替代，
  选择理由及后端差异须报告。仅显式同论文比较才使用作者四组；新任务不得按该结果重分组。作者四组不能走二分类OPLS-DA或两成分Python近似。
  作者谱库、原始中间表、完整变换/缩放及CV设置未知；开源算法可用不等于作者项目文件已公开。

## 峰提取：SI Section 3

原始转换正文报告MS levels 1–2与peak picking，未报告vendor/cwt算法。下列vendor和1-是本地适配选择（1-可能保留高阶扫描），不是作者原样命令；数据含MS3时须明确范围。原始转换需保留MS1和MS2：`ms_level` 是保留扫描级别过滤，并非“含MS2”的布尔标记。
只设 `2`/`"2"` 会删除后续峰提取需要的MS1。若选择可配置的ProteoWizard，使用：

历史 Python 备份参数（未注册 MCP；只读参考，禁止直接 MCP 调用；是否具有完整后端须另核）：

```text
data_transformation_proteowizard:
  peak_picking:
    value: true
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
    source: 作者公开方法示例；正文2.4
  peak_picking_algorithm:
    value: vendor
    requirement: required
    source: MSConvert vendor peak picking
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
  peak_picking_ms_level:
    value: 1-
    requirement: required
    source: MS1 and MS2 centroiding
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
  ms_level:
    value: 1-
    requirement: required
    source: preserve MS1 quantification and MS2 spectra
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
```

`centroid` 是峰表状态/检测器名称，不是ProteoWizard峰拾取算法值；可用算法是vendor/cwt。
独立 msconvert 仅能作为外部工具或未注册 Python 备份另行执行；须核对真实命令中的 vendor 峰拾取与 MS1/MS2 保留，不能提交为当前 MCP 步骤。

当前入口声明只保留实际调用层级；下方只读证据逐参数保留原 source/evidence_kind/requirement。外层 method_relation 仅保留迁移限制，不充当单字段的 source/evidence_kind；parameters 对象不提供每个字段的独立证据，A 必须逐项审阅并写入计划的 ParameterEvidence；未知或不适用字段不得执行。输入资产与输出运行目录由实际计划绑定。

```yaml
ms_preprocessing_mzmine:
  parameters:
    value:
      workflow: official
      mass_detector: centroid
      ms1_noise_level: 10000
      ms2_noise_level: 0
      min_consecutive_scans: 5
      min_intensity_consecutive: 30000
      min_absolute_height: 70000
      min_feature_height: 70000
      min_scans_per_peak: 5
      peak_duration_min: 0
      peak_duration_max: 1
      mz_tolerance_scan_to_scan: 0.02
      chromatographic_threshold: 0.9
      min_ratio_peak_top_edge: 1.7
      rt_start: 0
      rt_end: 12
      isotope_mz_tol: 0.02
      isotope_rt_tol: 0.1
      isotope_max_charge: 1
      isotope_monotonic_shape: true
      mz_tol_align: 0.02
      group_mz_tol: 0.02
      group_rt_tol: 0.1
      weight_mz: 3
      weight_rt: 1
      require_same_charge: true
      ms2_pairing_mz_tol: 0.02
      ms2_pairing_mz_ppm_tol: 0
      ms2_pairing_rt_tol: 0.1
      ms2_pairing_rt_filter_mode: Use tolerance
      export_ms2: true
      gap_filling: false
    method_relation: direct_method
```

参数依据（只读证据，不作为工具调用或自动参数声明解析）：

```text
producer_parameter_evidence:
  workflow:
    value: official
    requirement: required
    source: SI Section 3
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
  mass_detector:
    value: centroid
    requirement: required
    source: SI Section 3
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
  ms1_noise_level:
    value: 10000
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: instrument intensity
  ms2_noise_level:
    value: 0
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: instrument intensity
  min_consecutive_scans:
    value: 5
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
  min_intensity_consecutive:
    value: 30000
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: instrument intensity
  min_absolute_height:
    value: 70000
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: instrument intensity
  min_feature_height:
    value: 70000
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: instrument intensity
  min_scans_per_peak:
    value: 5
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
  peak_duration_min:
    value: 0
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: min
  peak_duration_max:
    value: 1
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: min
  mz_tolerance_scan_to_scan:
    value: 0.02
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: Da
  chromatographic_threshold:
    value: 0.9
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
  min_ratio_peak_top_edge:
    value: 1.7
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
  min_search_range_rt:
    evidence_kind: not_reported
    source: SI Section3未报告搜索窗口；旧卡0.05无来源，不自动注入
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    unit: min
  rt_start:
    value: 0
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: min
  rt_end:
    value: 12
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: min
  isotope_mz_tol:
    value: 0.02
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: Da
  isotope_rt_tol:
    value: 0.1
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: min
  isotope_max_charge:
    value: 1
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
  isotope_monotonic_shape:
    value: true
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
  mz_tol_align:
    value: 0.02
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: Da
  group_mz_tol:
    value: 0.02
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: Da
  group_rt_tol:
    value: 0.1
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: min
  weight_mz:
    value: 3
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
  weight_rt:
    value: 1
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
  require_same_charge:
    value: true
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
  ms2_pairing_mz_tol:
    value: 0.02
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: Da
  ms2_pairing_mz_ppm_tol:
    value: 0
    requirement: recommended
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 本地适配选择，非作者原值；依据论文与MCP差异；Section 3
    unit: ppm
  ms2_pairing_rt_tol:
    value: 0.1
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 作者公开方法示例；Section 3
    unit: min
  ms2_pairing_rt_filter_mode:
    value: Use tolerance
    requirement: required
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 本地适配选择，非作者原值；依据论文与MCP差异；Section 3
  export_ms2:
    value: true
    requirement: recommended
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
    source: 本地适配选择，非作者原值；依据论文与MCP差异；Section 3
  gap_filling:
    value: false
    requirement: recommended
    source: 公开 SI Section 3 工作流未列出 gap filling；作者完整参数设置未知，列表缺失不等于作者明示禁用
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 3
    validation_status: unverified
```

RT 单位为 min，范围应用到 MS1 检测、色谱构建及最终行过滤。MZmine 配对会先检查
MS2 mass list，可保留 MS2 全 RT 检测作为明确记录的版本兼容措施。构建器峰高与
解卷积峰高是两个独立参数，不能只设置前者。导出已经限定 `ONLY WITH MS2`。
同位素 RT 通过 isotope_rt_tol=0.1 传递。同位素代表为最强峰，保留带 MS2 的 feature；不启用同位素图案/谱图相似度对齐。
额外 ppm=0 用于落实纯 Da 容差，属实现映射，不声称是作者另报的参数。

Python 备份（未注册 MCP）：`data_preprocessing_mzmine` 的 `gap_filling` 是工具提供的显式开关（默认 true 保持既有补峰行为，导出 `*gapfilled`）。
这里给复现基线推荐 `false`：公开 SI 的步骤列表没有 gap filling，关闭后导出 JoinAligner
的 `*_grouped` 对齐表，可比性更接近已报告流程。这是“未报告项按不额外补峰处理”的复现选择，
不是作者明确禁止补峰；智能体若依据缺失峰比例、QC 重复性等证据选择开启，应作为方法偏差
记录并同样核对导出选表，不能把该开关说成论文原参数。补峰会引入 ESTIMATED 强度，关闭
补峰不等于下游缺失值策略改变（UNKNOWN→0 适配、QC 过滤等由前处理工具决定）。

保留实际 batch XML、软件版本、有效参数和完整日志；退出码 0 不能替代整批完成与 CSV/MGF 检查。
软件参数序列化需按实际版本核对，不只检查生成字符串。MGF FEATURE_ID 与定量表 ID 一一对应。

## 前处理：SI Section 4

按 metadata 列名选择 15 个 sample 与 5 个 QC，排除 blank，不复制脆弱的列位置假设：

1. 每个信号减去 1000，负值置零（这是明示背景处理，不是把缺失值填零）。
2. 删除所有所选样本/QC均为零的特征。
3. 保留 QC 零值比例严格 `< 0.1` 的特征；5 个 QC 下不能有零值。
4. `MetNormalizer::metNor(minfrac.qc=0, minfrac.sample=0, optimization=TRUE, multiple=5, threads=4)`。

历史 Python 备份参数（未注册 MCP；只读参考，禁止直接 MCP 调用；是否具有完整后端须另核）：

```text
feature_filtering_and_missing_value_imputation_knn:
  preprocessing_mode:
    value: fixed_background_qc
    requirement: required
    source: SI Section 4
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
  background_subtract:
    value: 1000
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 作者公开方法示例；Section 4
    unit: export intensity
  missing_value_policy:
    value: mzmine_not_detected_zero
    requirement: recommended
    source: MZmine FeatureStatus.UNKNOWN (Peak was not found); explicit export adaptation,
      not author-reported SI
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
  negative_to_zero:
    value: true
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 作者公开方法示例；Section 4
  drop_all_zero_features:
    value: true
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 作者公开方法示例；Section 4
  qc_zero_ratio_max:
    value: 0.1
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 作者公开方法示例；Section 4
  presence_filter:
    value: false
    requirement: recommended
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 本地适配选择，非作者原值；依据论文与MCP差异；Section 4
  intensity_filter:
    value: false
    requirement: recommended
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 本地适配选择，非作者原值；依据论文与MCP差异；Section 4
  background_ratio_filter:
    value: false
    requirement: recommended
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 本地适配选择，非作者原值；依据论文与MCP差异；Section 4
  impute_missing:
    value: false
    requirement: recommended
    evidence_kind: inferred
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 本地适配选择，非作者原值；依据论文与MCP差异；Section 4
batch_effect_correction_metnormalizer:
  minfrac_qc:
    value: 0
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 作者公开方法示例；Section 4
  minfrac_sample:
    value: 0
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 作者公开方法示例；Section 4
  optimization:
    value: true
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 作者公开方法示例；Section 4
  multiple:
    value: 5
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 作者公开方法示例；Section 4
  threads:
    value: 4
    requirement: required
    evidence_kind: literature_example
    method_relation: direct_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: Section 4
    validation_status: unverified
    source: 作者公开方法示例；Section 4
```

MZmine comprehensive CSV 可能把未找到的峰输出为空，同时 feature_state=UNKNOWN。
只有该状态明确支持时，才可选择 mzmine_not_detected_zero，把未检出编码为零并记录每个单元格；
这属于导出格式适配，作者原始中间表未提供，不能声称与作者零值定义精确等价。
其它 NA/Inf 仍拒绝；没有状态证据时由智能体选择明确替代或报告阻塞。

已有工具名称保留兼容；fixed_background_qc 分支不执行 KNN，输出为未填补的有限矩阵。
SI 未要求 CAMERA 去冗余、样本/空白比值过滤、80% 检出率过滤或 kNN。需要这些分析时由智能体
提出理由并作为方法偏差记录。逐特征保存保留/排除原因。NA/Inf 不是实测零，遇到时先诊断。

SI 写出 `data1.csv` 后读取 `data.csv` 存在文件名冲突；可用同一真实矩阵显式修补交接路径，
记录为运行修补，不称其为作者原始代码。`multiple=5` 的相关峰预测不能仅因缺少实测进样顺序被否决；
不得伪造进样顺序，实际软件如要求占位字段须披露其用途和不参与模型的证据。

## 统计：图 5 直接证据

PCA 包含 QC。HCA 标 `t[1 2 3 4]` 和 Ward；监督模型四组为：
Group1=DY-4，Group2=DY-3，Group3=DY-5，Group4=DY-1+DY-2。
保留原始五等级列，另建分析分组；图 5D 明示 `200 permutations 4 components`。

历史 Python 备份参数（未注册 MCP；只读参考，禁止直接 MCP 调用；是否具有完整后端须另核）：

```text
statistical_analysis_simca:
  model_type:
    value: plsda
    requirement: required
    source: Figure 5C-D (PLS-DA
    not OPLS-DA): null
    evidence_kind: literature_example
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文3.3 / Figure5
    validation_status: unverified
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  pca_sample_scope:
    value: sample_qc
    requirement: required
    source: Figure 5A
    evidence_kind: inferred
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文3.3 / Figure5
    validation_status: unverified
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  group_mapping:
    value:
      DY-4: Group1
      DY-3: Group2
      DY-5: Group3
      DY-1: Group4
      DY-2: Group4
    requirement: required
    source: Figure 5B-C
    evidence_kind: inferred
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文3.3 / Figure5
    validation_status: unverified
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  vip_strict:
    value: true
    requirement: required
    evidence_kind: inferred
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文3.3 / Figure5
    validation_status: unverified
    source: 本地适配选择，非作者原值；依据论文与MCP差异；正文3.3 / Figure5
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  pred_components:
    value: 4
    requirement: required
    source: Figure 5D
    evidence_kind: literature_example
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文3.3 / Figure5
    validation_status: unverified
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  n_permutations:
    value: 200
    requirement: required
    source: Figure 5D
    evidence_kind: literature_example
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文3.3 / Figure5
    validation_status: unverified
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  vip_threshold:
    value: 1.2
    requirement: required
    source: main text and Figure 5E
    evidence_kind: literature_example
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文3.3 / Figure5
    validation_status: unverified
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
```

`scale_method`（autoscale/pareto/center/none）、`transform_method`（log2p1/none）与`cv_folds`
由智能体明确选择并说明依据，作者完整设置未知。不得以“SIMCA默认”代替论文证据；不能按VIP数选赢家。
上述历史 Python 备份曾保留二分类 OPLS-DA；论文多类设计不能直接套用。缺少 ropls 时如需另行选择
mixOmics替代或报告依赖阻塞，不自动以Python近似冒充ropls。

筛选是严格 `VIP > 1.2`。保留最后累积成分 VIP、全量统计、VIP-only 集合和 FDR+VIP 联合集合，
两种口径分别命名；零命中合法，不能改用第一成分制造命中。记录变换、缩放、中心化和实际成分数；
这些未公开条件只能作为替代配置或预先说明的敏感性分析，不能冒充论文已知值。
R²Y、折外 Q² 和置换需记录指标定义、一热 Y、seed、折划分，依赖分布的预处理在训练折拟合。
上游全样本 QC 校正与验证边界也须披露，不把分类错误率当 Q²。

## 网络与注释

当前入口声明只保留实际调用层级；下方只读证据逐参数保留原 source/evidence_kind/requirement。外层 method_relation 仅保留迁移限制，不充当单字段的 source/evidence_kind；parameters 对象不提供每个字段的独立证据，A 必须逐项审阅并写入计划的 ParameterEvidence；未知或不适用字段不得执行。输入资产与输出运行目录由实际计划绑定。

```yaml
identification_gnps:
  operation:
    value: fbmn
    method_relation: alternative_method
  parameters:
    value:
      precursor_tol_da: 0.02
      fragment_tol: 0.02
      min_cosine: 0.7
      top_k: 10
      min_matched_peaks: 6
      max_precursor_shift: 500
      allow_shifted_fragment_matching: true
      filter_precursor_window: true
    method_relation: alternative_method
```

参数依据（只读证据，不作为工具调用或自动参数声明解析）：

```text
producer_parameter_evidence:
  precursor_tol_da:
    value: 0.02
    requirement: required
    evidence_kind: literature_example
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
    source: 作者公开方法示例；正文2.4
    unit: Da
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  fragment_tol:
    value: 0.02
    requirement: required
    evidence_kind: literature_example
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
    source: 作者公开方法示例；正文2.4
    unit: Da
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  min_cosine:
    value: 0.7
    requirement: required
    evidence_kind: literature_example
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
    source: 作者公开方法示例；正文2.4
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  top_k:
    value: 10
    requirement: required
    evidence_kind: literature_example
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
    source: 作者公开方法示例；正文2.4
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  min_matched_peaks:
    value: 6
    requirement: required
    evidence_kind: literature_example
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
    source: 作者公开方法示例；正文2.4
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  max_precursor_shift:
    value: 500
    requirement: required
    source: main text Section 2.4
    evidence_kind: literature_example
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
    unit: Da
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  allow_shifted_fragment_matching:
    value: true
    requirement: recommended
    evidence_kind: inferred
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
    source: 本地适配选择，非作者原值；依据论文与MCP差异；正文2.4
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  filter_precursor_window:
    value: true
    requirement: recommended
    evidence_kind: inferred
    method_relation: alternative_method
    source_id: 10.1016/j.fochx.2026.103843
    source_locator: 正文2.4
    validation_status: unverified
    source: 本地适配选择，非作者原值；依据论文与MCP差异；正文2.4
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
```

公共谱库选择：正文2.4采用GNPS多库与自建库检索。需要广泛注释覆盖且输入为ESI正离子时，
优先考虑规划器资源清单中可用的公共多库JSON（`database_file/public_lcms_positive.json`），
包括NIH天然产物、GNPS-LIBRARY、MassBank、MassBankEU及ReSpect。设置`reference_path`为其实际路径。
这是公开库替代，不包含作者私有库；用户指定单库或方法理由不适用时保留选择并记录偏差。
不把资源路径作为机器参数默认注入，工具层不强制五库。负离子须选对应模式的清单或单库。

未注册 Python 备份的 cosine 参数参考（不能作为 GNPS operation 或当前 MCP 参数注入）：

历史 Python 备份参数（未注册 MCP；只读参考，禁止直接 MCP 调用；是否具有完整后端须另核）：

```text
library_match_cosine:
  mz_tol_da:
    value: 0.02
    requirement: recommended
    evidence_kind: tool_default
    method_relation: alternative_method
    source_id: src/mcp_server/server.py
    source_locator: src/mcp_server/server.py:library_match_cosine_tool
    validation_status: unverified
    source: 作者公开方法示例；src/mcp_server/server.py:library_match_cosine_tool
    unit: Da
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  min_score:
    value: 0.7
    requirement: recommended
    evidence_kind: inferred
    method_relation: alternative_method
    source_id: src/mcp_server/server.py
    source_locator: src/mcp_server/server.py:library_match_cosine_tool
    validation_status: unverified
    source: 本地适配选择，非作者原值；依据论文与MCP差异；src/mcp_server/server.py:library_match_cosine_tool
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  min_match_peaks:
    value: 3
    requirement: recommended
    evidence_kind: tool_default
    method_relation: alternative_method
    source_id: src/mcp_server/server.py
    source_locator: src/mcp_server/server.py:library_match_cosine_tool
    validation_status: unverified
    source: 作者公开方法示例；src/mcp_server/server.py:library_match_cosine_tool
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
  top_k:
    value: 3
    requirement: recommended
    evidence_kind: tool_default
    method_relation: alternative_method
    source_id: src/mcp_server/server.py
    source_locator: src/mcp_server/server.py:library_match_cosine_tool
    validation_status: unverified
    source: 作者公开方法示例；src/mcp_server/server.py:library_match_cosine_tool
    mapping: 本地实现替代作者SIMCA/GNPS/自建谱库；不自动导入参数，A需明确采用及说明差异
```

不得以内置8条演示谱库支持整个茶叶鉴定问题；已有真实公共库可用时优先显式选定并记录，
私有库缺失仍限制与论文330个注释的可比性。
联合库跨源相同谱会去重并保留全部来源；top_k为全库范围，异构/不同碰撞能谱仍可作为不同候选。
审查`reference_library_audit.json`和候选表`ref_library/ref_accession/ref_sources`，
按唯一feature计算覆盖，不按匹配行或库数声称独立化合物数。没有target-decoy验证不得宣称注释FDR受控。

上述库匹配min_score=0.7为本地推断选择，当前默认为0.2；min_match_peaks=3、top_k=3为本地默认，不是论文库检索参数。

前体匹配容差不是网络两节点最大前体质量差。正文2.4明确报告最大前体偏移500 Da；这是已知论文条件，不能列为未知。作者GNPS作业文件/任务ID及私有谱库仍未提供。
本地 modified cosine 必须联合直接/位移候选、每个峰最多使用一次；开启整体平移开关不等于实现。
正常谱库检索仍可严格按前体质量匹配；谱库匹配与 FBMN 各有职责，不互称等价替代。
记录去噪、库版本、匹配峰数、候选数、不同特征数与结构数，不能混作确证化合物数。

## 科学反馈与停止条件

分别说明执行成功、方法落实和结果可比性。资源缺失、未执行参数、替代统计后端和科学问题未回答
都应进入报告。LLM 可用时允许提出有证据的解释、假设和后续分析；不可用时也应输出真实事实与限制。
不因结果数量不达标自动重试，不降低阈值，不把图表完成率当复现率。

论文报告值仅用于描述性对照：920 特征、330 注释组分、PCA 前两轴 74.8%、VIP>1.2 为 102、
已注释差异成分 23，PLS-DA R²X=.913、R²Y=.998、Q²=.992。
这些不是内置通过阈值；不设“±10%”“鉴定>250”“PCA>70%”之类无来源容差。

## 来源

- Xia et al. (2026), DOI: 10.1016/j.fochx.2026.103843，正文 2.4/2.7/3.3 和图 5。
- 作者 Supplementary Information，Section 3（MZmine）和 Section 4（R 前处理）。
- 本地正文 `/data3/luxiang/MOA_complete/docs/references/main.md`；图 `/data3/luxiang/MOA_complete/docs/references/_page_8_Figure_2.jpeg`。
- GNPS 官方参数定义：https://ccms-ucsd.github.io/GNPSDocumentation/featurebasedmolecularnetworking/


## 本轮原文与附件审核

2026-10-14核对PMC13091367.1正文、原出版图5与有效mmc1.docx（附件题名/作者一致，XML附件MD5与下载字节一致）。快照与hash见 `temporary_script/paper_method_knowledge/continuation/application_review.json`。

- SI Section2记录 stepped NCE 30/40/60%，正文2.4写30/40/60 eV，单位冲突保留；不得视为绝对碰撞能等价。
- LC方法总时长21min（正文及SI2），MZmine处理RT0–12min（SI3）是不同范围，不把21改成12或反向。
- `min_search_range_rt` 在SI3未报告，旧卡0.05已撤销论文背书，保持not_reported。
- MetNormalizer只有GitHub安装命令，无固定提交/软件版本；私有库、作者GNPS作业及中间表缺失。
- 图5四组合并是作者观察结果，只限明确同论文比较；新任务保持自己的metadata设计，不能以该分组或作者数量择优。
