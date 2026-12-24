# `ms_preprocessing_xcms` — 查证附录（evidence）

> 状态更新（2026-12-23）：下方 `src/tools/XCMS.py` 的别名说明记录的是迁移前源码。
> 该顶层转接文件现已迁出正式源码目录；当前 XCMS 实现仍位于 `src/tools/ms_preprocessing/xcms.py`，
> 新版 MCP 入口继续调用该实现。迁移前文件副本保存在第三批备份的 `retired/` 目录。

- 对应手册：`skills/official-tools/ms_preprocessing_xcms/SKILL.md`（**B 只读 SKILL.md**；本文件是人工查证附录）
- 建设日期：2026-12-18（UTC）
- 依据：调查报告 `outputspace/20261218_111029_634698/reports/03_ms_preprocessing_xcms.md`（361 行，已复核）、
  `复核记录.md`「03 · ms_preprocessing_xcms」一节、取证件 `outputspace/20261218_111029_634698/scripts/srcdump/`，
  并在本轮**重新核实**了代码与官方文档原文。
- 标注约定：`[官方]` 上游官方文档/源码/发布说明 · `[本地]` MOA 实现契约 · `[论文]` 方法论文 ·
  `[未核实]` 本轮未取得或未实测（附原因）。

---

## 1. 完整来源题录与定位

访问日期统一 **2026-12-18（UTC）**。官方资料副本均在
`outputspace/20261218_111029_634698/scripts/srcdump/`（含 md5，可复核）。

| # | 题名 | 类型 / 版本 | URL | 本轮实测定位 |
|---|---|---|---|---|
| O1 | *Package 'xcms'* — Reference Manual | 官方参考手册 / **xcms 4.12.0**（Bioc release，PDF 头部 `December 17, 2026`） | https://www.bioconductor.org/packages/release/bioc/manuals/xcms/man/xcms.pdf | `xcms_man.txt`：`do_findChromPeaks_centWave` 3370–3420（`ppm=25`/`peakwidth=c(20,50)`/`snthresh=10`/`prefilter=c(3,100)`/`noise=0`/`mzdiff=-0.001`/`fitgauss=FALSE`/`firstBaselineCheck=TRUE`，Details 7068 行「most suitable for high resolution LC/{TOF,OrbiTrap,FTICR}-MS data in centroid mode」，Note 3510「designed to work on centroided mode」）· `ObiwarpParam` 386–401（`binSize=1`）+ 476–478（`centerSample` 默认 `floor(median(1:length(fileNames(object))))`）· `do_groupChromPeaks_density` 4156–4166（`bw=30, minFraction=0.5, minSamples=1, binSize=0.25, maxFeatures=50, ppm=0, rtCenterFun`）+ 4150–4152（`ppm>0` 时 m/z bin 随 m/z 增大）· `BlankFlag` 1149–1210（`threshold=2`，dispatch `XcmsResult`/`SummarizedExperiment`）· `featureSpectra` 5108–5145（`expandRt=0, expandMz=0, ppm=0, skipFilled=FALSE`）· `XcmsExperiment` 页 5730–5745（「preferred and default result object since version 4」+「optionally refine identified chromatographic peaks using `refineChromPeaks()` (**this is highly suggested for centWave-based chromatographic peak detection**)」） |
| O2 | 同上，**xcms 4.2.3**（Bioc 3.19） | 官方参考手册 / 4.2.3（`October 17, 2024`） | https://bioconductor.org/packages/3.19/bioc/manuals/xcms/man/xcms.pdf | `xcms_man_3_19.txt`：与 O1 核对相邻版本参数一致 |
| O3 | 同上，**xcms 3.16.1**（Bioc 3.14） | 官方参考手册 / 3.16.1（`April 12, 2022`） | https://bioconductor.org/packages/3.14/bioc/manuals/xcms/man/xcms.pdf | `xcms_man_3_14.txt`：`PeakDensityParam()` **无 `ppm` 槽位**（版本下限证据） |
| O4 | *xcms* main vignette（"The xcms package"） | 官方 vignette / release 文档站 | https://bioconductor.org/packages/release/bioc/vignettes/xcms/inst/doc/xcms.html | `xcms_install_vignette.html(.txt)`：§2.3.2 峰精修（510–528，`refineChromPeaks()` + `MergeNeighboringPeaksParam(expandRt=4)` 的例子，明确 `expandRt=4` 是**论文/vignette 示例设置**，官方默认是 `2`见 O1）；§2.4–2.6 对齐/分组/补空；`ppm` 与 `peakwidth` 的实测式选择建议 |
| O5 | *xcms* LC-MS/MS vignette | 官方 vignette / release | https://bioconductor.org/packages/release/bioc/vignettes/xcms/inst/doc/xcms-lcms-ms.html | `xcms_lcmsms_vig.html(.txt)`：MS2 与 `featureSpectra`/`chromPeakSpectra` 用法（核对用） |
| O6 | *xcms* NEWS / changelog | 官方发布说明 / 4.11→3.17 全部条目 | https://bioconductor.org/packages/release/bioc/news/xcms/NEWS | `xcms_NEWS.txt`：**4.1.6（249 行）「Add parameter ppm to PeakDensityParam to enable peak-density-based correspondence through m/z-dependent bins along the m/z」** · **4.1.7（230–233 行）`filterFeatures` + `RsdFilter`/`DratioFilter`/`PercentMissingFilter`/`BlankFlag`，作用对象为 `XcmsResult` 与 `SummarizedExperiment`** · 4.1.13 `ObiwarpParam(rtimeDifferenceThreshold)` |
| O7 | *xcms* GitHub 仓库 | 官方源码仓库 / 访问时 master(`devel`) | https://github.com/sneumann/xcms | 与 O1 手册头部 `URL` 字段一致；仓库 README 明写「While it is suggested that users switch to the newer data and result objects, all functionality from version 3 and before remain fully supported」——**支撑「`XCMSnExp` 路径是旧对象但未被废弃」的判断** |

### 方法论文（仅作背景，不构成参数推荐）

| # | 题名 | 作者 / 年份 | 期刊 | DOI | 本轮核实限度 |
|---|---|---|---|---|---|
| P1 | *Highly sensitive feature detection for high resolution LC/MS*（centWave） | Tautenhahn R, Böttcher C, Neumann S，2008-11-28 | BMC Bioinformatics 9:504 | 10.1186/1471-2105-9-504 | 仅 Crossref 元数据；O1 的 `References` 明确引用此文 |
| P2 | *XCMS: Processing Mass Spectrometry Data for Metabolite Profiling Using Nonlinear Peak Alignment, Matching, and Identification* | Smith CA, Want EJ, O'Maille G, Abagyan R, Siuzdak G，2006-01-07 | Anal Chem 78:779–787 | 10.1021/ac051437y | 仅 Crossref 元数据；O1 中 `PeakGroupsParam`/peak-density 的官方引用来源 |
| P3 | *Chromatographic Alignment of ESI-LC-MS Proteomics Data Sets by Ordered Bijective Interpolated Warping*（obiwarp） | Prince JT, Marcotte EM，2006-07-28 | Anal Chem 78:6140–6152 | 10.1021/ac0605344 | 仅 Crossref 元数据；O1 `ObiwarpParam` 的官方引用来源 |
| P4 | *Guidelines and considerations for the use of system suitability and quality control samples in mass spectrometry assays…* | Broadhurst D 等，2018 | Metabolomics 14(6):72 | 10.1007/s11306-018-1367-3 | 只核实到「被 O1 的 `filterFeatures` 页引用」，未取原文 |

**本手册不写强制科学阈值**：`ppm`、`peakwidth`、`bw`、`snthresh` 等只写「该参数控制什么」与两套默认值（本地 / 官方），
取值由 B 依据本次真实数据决定。

---

## 2. 本轮重新核实的代码事实（逐条给出定位）

| 事实 | 定位 |
|---|---|
| 注册：`register_preprocessing_frontdoors` 在循环中构造 `ms_preprocessing_xcms` | `src/mcp_server/registrations/frontdoors.py` 第 150–158 行 |
| 实现：`data_preprocessing_xcms_impl` | `src/tools/ms_preprocessing/xcms.py` 第 914 行起 |
| `src/tools/XCMS.py` 不是实现：把 `sys.modules["src.tools.XCMS"]` 换成 `src.tools.ms_preprocessing.xcms` 模块对象 | `src/tools/XCMS.py` 第 6、21–24 行 |
| 单一路由、无选择器、无 `method` 键：catalog 中 `dispatch.selector_parameters = []`、单 route `when {}`、`parameters_required: []`、`resource_parameters: ["metadata_csv"]`、`accepts_extra_parameters: false` | `src/tool_catalog.json` 该条目；本轮用 `producer_parameter_contracts(entry)` 实枚举 |
| `parameters` 内 **26 个键**（含私有 `_subprocess_run`）；`reserved_parameters: ["input_dir","output_dir"]` | 同上（本轮实枚举，逐项核对默认值） |
| 本地默认值：`ppm=10`、`peakwidth=(5,20)`、`snthresh=10`、`prefilter=(3,100)`、`noise=0.0`、`bin_size=0.25`、`center=1`、`bw=5`、`min_fraction=0.5`、`min_samples=2`、`refine_peaks=False`、`refine_expand_rt=2.0`、`refine_expand_mz=0.0`、`refine_min_prop=0.75`、`blank_ratio_threshold=2`、`ms2_ppm=20`、`ms2_rt_window=5`、`extract_ms2=False`、`file_pattern="*.mzML"`、`blank_pattern="Blank"`、`grouping_scope="pooled"`、`group_bin_size=None`、`group_ppm=None`、`metadata_csv=None`、`n_cores=None` | `src/tools/ms_preprocessing/xcms.py` 第 914–941 行签名；与 `复核记录.md` 核对表一致 |
| `CentWaveParam` 硬编码 `mzCenterFun="wMean"`、`integrate=1`；`ppm/peakwidth/snthresh/prefilter/noise` 由参数注入 | `xcms.py` 第 1118–1128 行附近（R 脚本 `cwp <- CentWaveParam(...)`） |
| 固定顺序：`readMSData(msLevel.=1:2, mode="onDisk")` → `findChromPeaks(..., msLevel=1L)` → `hasChromPeaks()` 守卫 → 可选 `refineChromPeaks(MergeNeighboringPeaksParam)` → `ObiwarpParam(binSize, centerSample)` → `PeakDensityParam(sampleGroups, bw, minFraction, minSamples, binSize=groupBinSize, ppm=groupPpm)` → `fillChromPeaks(ChromPeakAreaParam())` → 空白判定 → 可选 MS2 | `xcms.py` 第 1107–1240 行（R 脚本文本） |
| `extract_ms2=True` 时 `feature_table.csv` 被**收窄为 MS2 命中子集**；`feature_table_ms1.csv` 保持全量 | `xcms.py` 第 1338–1345 行（MS2 段**之前**同时写 `output_csv` 与 `output_ms1_csv`）与第 1660–1715 行（MS2 段内写 `feature_table_ms2.csv`、`cat("CSV written:", output_csv)`）；`feature_table_ms2.csv` 用 `success_ids` 子集，注释「CSV 表格 只保留有 MS2 图谱的特征, 保证 CSV 行数 = MGF 条目数」 |
| `if (FALSE) { ... }` 保留的**旧全局 MS2 匹配块永不执行**（`match_ms2`/`ms2_data`/`%dopar%`） | `xcms.py` 第 1360 行起至 1491「End of legacy global MS2 matching block」 |
| 空白判定与 `possible_contaminants` 是**本地重实现**（注释：「The calculation is kept local for XCMSnExp compatibility (newer xcms filterFeatures dispatches BlankFlag on XcmsResult/XcmsExperiment)」）；`blank_means[!is.finite] <- 0`；`intensity_corrected = sweep(..., blank_means, "-")` 且负值截 0 | `xcms.py` 第 1258–1300 行 |
| MS2 关联为**本地实现**：排序前体索引 + `findInterval` + RT 窗口取最近邻；`resolve_ms2_spectra`/`assert_ms2_identity` 做稳定身份绑定；注释说明 `featureSpectra(..., features=)` 在 xcms 4.4 每个 feature 扫一次完整 on-disk 数据 | `xcms.py` 第 1494–1620 行 + `_MS2_IDENTITY_R_HELPERS`（第 642 行起） |
| `group_ppm`/`group_bin_size` 三态：`None`→继承 centWave ppm 并在 R 侧按最小实际检出正 m/z 派生 bin；显式 `0`（仅 `group_ppm` 允许）→ 关闭 ppm 项、无 bin 时退回 `_LEGACY_GROUP_BIN_SIZE = 0.25`；bool/NaN/inf/负值在 R 前 raise | `xcms.py` 第 216–290、251–288、798–830 行 |
| `grouping_scope` 非法值、metadata 缺列/身份重复/缺行/Group 空/角色非法 → 在**任何 R 子进程前** raise，不回退 pooled | `xcms.py` 第 296–330（`_resolve_xcms_grouping`）、122–228（`_build_metadata_grouping`）、51–90（列白名单与归一化身份） |
| metadata 列白名单：`Sample`/`SampleID`/`Sample_ID`/`sample_id`/`sample`；`Group`/`BiologicalGroup`/`biological_group`/`group`；`SampleType`/`Role`/`sample_type`/`role`；角色值 `sample`/`qc`/`blank` | `xcms.py` 第 51–55 行常量 |
| `grouping_audit.json` 的 `group_dictionary.basis`：`pooled_single_group` / `metadata_declared_Group_by_normalized_sample_id`；`metadata_csv_ignored` 字段 | `xcms.py` 第 346–400 行 |
| 结果包装：`_legacy_result._format_tool_result` 对 `data_preprocessing_xcms` 额外汇总 `group_mass_parameters.csv` + `feature_group_mass_audit.csv` 成 `metrics.mass_grouping`，并写明「Parameters combine a Da floor and ppm term; neither is a hard member-span bound」 | `src/mcp_server/registrations/_legacy_result.py` 第 77–100 行 |
| R 运行时解析与失败形态：`_get_rscript()` 找不到 → `FileNotFoundError`；R 非 0 退出码 → `RuntimeError("Rscript (XCMS CentWave) 执行失败，退出码 …")` 且 stderr 尾部 3000 字符入消息 | `xcms.py` 第 1735–1760 行；`src/tools/shared/runtime_helpers.py` |
| 当前 XCMS 入口生成的 R 脚本不注入自定义 `.libPaths` 前缀 | `xcms.py` 导入与全脚本检查 |
| 网页 B 与命令行共用公开 XCMS 入口，保留原始仪器标识。原网页改写脚本已迁出 | `web_frontend/backend/agent_b/massomics_executor.py`、`src/mcp_server/registrations/frontdoors.py`、`src/tools/ms_preprocessing/xcms.py` |
| 不校验 profile/centroid：`grep centroided` 只命中 `hasChromPeaks()` 的 `stop()` 文案 | `xcms.py` 第 1134 行附近 |

**本轮另核实到的一条官方事实，用于把「本地重实现 BlankFlag」说得更准**：O1 `BlankFlag` 页明确
「Features below (<) the user-input threshold will be flagged … an extra column will be created in
`featureDefinitions` or `rowData` called `possible_contaminants`」，且 `threshold=2` 的语义正是「样本中平均丰度须至少为
空白中平均丰度的 2 倍才不被标为可能污染物」——所以本地列名与 `threshold=2` 的**语义**与官方同源，但**代码路径**
（本地手写 vs 官方 `filterFeatures` dispatch）与**适用对象**（`XCMSnExp` vs `XcmsResult`/`SummarizedExperiment`）
不同。手册据此把该项归为 `[本地]` 重实现 + `[官方]` 语义依据。

---

## 3. 与调查报告 / 复核记录的一致性

本轮未发现需要更正调查报告的实质冲突。以下三处为**本地默认 vs 官方默认的分列**（调查阶段已指出，复核记录采信，
本手册据此把每一行都写成两列）：

`ppm 10 vs 25`、`peakwidth (5,20) vs (20,50)`、`bin_size 0.25 vs 1`、`center 1 vs 自动 floor(median())`、
`bw 5 vs 30`、`min_samples 2 vs 1`、`refine_peaks False vs 官方「highly suggested」`。
一致项另行标注：`snthresh 10`、`prefilter (3,100)`、`noise 0`、`min_fraction 0.5`、`refine_expand_rt 2.0`、
`refine_expand_mz 0.0`、`refine_min_prop 0.75`、`blank_ratio_threshold 2`。

**未复用复核记录中已驳回的那条误判**（「`skills/software-params/README.md` 写 23 份技能 vs 实际 47 篇」——
主代理已驳回，该 README 写的是本目录口径，正确）。本手册与 `evidence.md` **不提及**该条。

**两处措辞层面我确实做了处理**（非事实冲突，仅记录）：

1. 官方默认的取数点：手册把官方默认归到 O1/O2/O3 手册的**参数对象/函数 usage 块**（`do_findChromPeaks_centWave`、
   `ObiwarpParam`、`do_groupChromPeaks_density`），`refineChromPeaks()` 的「highly suggested」归到 O1 的
   `XcmsExperiment` 页（5742 行）。O4 vignette **没有** 「highly suggested」字样；vignette 里 `expandRt=4` 是示例值，
   官方默认仍是 `2`——手册把这一点写清，避免把 vignette 示例当默认。
2. `[未核实]` 关于「本机无 `rlib_B`」这条：调查报告把它列在「本地环境实际版本」节，本手册按主代理要求
   列入 `[未核实]`（原因：本轮只确认了 helper 未被注入这一**代码事实**，未实测其对装包定位的**运行影响**）。

---

## 4. `[未核实]` 逐条与原因（SKILL.md §4 的展开）

1. **Tautenhahn 2008 原文与补充材料（S1–S4）**：本轮**未取得**（只确认了 Crossref 题录与 O1 的 References 引用）。
   原因：只读建设流程未登录出版商全文、未尝试付费墙。`skills/software-params/xcms/tautenhahn-2008-centwave/evidence.md`
   里的 MM14 案例表（`peakwidth 5–10 s, ppm 30, snthresh 5, prefilter (2,400)`；附件 S4 `snthresh 4, prefilter (2,200)`）
   自标「原文与附件本轮未重新核实」，**因此本手册不引用其数值**。
2. **Benton 2010**：**未检索**。原因：本轮 `web_search` 因 API 凭证失败不可用（`Authentication Fails ... api key is invalid`），
   且在本入口代码/目录中也未发现任何指向该文的引用。**不得**据此写成「官方没有引用/官方没有说明」。
3. **`extract_ms2=True` 且无任何 MS2 命中时的精确输出**：**未实测**。原因：纪律禁止执行真实 R/预处理；
   项目测试也未覆盖该退化路径。手册只按代码阅读描述（不提前 `stop`；`success_ids` 为空 → 空 MGF + 只有 header 的
   `feature_table_ms2.csv`，而 `feature_table.csv` **已在 MS2 段之前写为全量**，注意此处与调查报告「`feature_table.csv`
   可能为空表」的措辞不同：本轮的代码定位显示 `feature_table.csv` 的全量写入发生在 MS2 段之前，因此无 MS2 命中时
   `feature_table.csv` **不会被清空**；`feature_table_ms2.csv` 才可能为空表。**该结论仍属代码阅读，未经运行验证**）。
4. **xcms 4.4.0 自带 help 页**：未逐页提取。原因：以 release 手册 4.12.0（O1）、Bioc 3.19 手册 4.2.3（O2）、
   Bioc 3.14 手册 3.16.1（O3）与本机 4.4.0 参数对象默认值三方交叉；本入口涉及的默认值三方一致，但未比对全部槽位。
5. **官方 vignette 的具体版本号**：HTML 取自 `release` 路径，页面内未标对应 xcms 版本，按 4.12.0 release 文档站理解，
   **这一映射未逐字核实**（手册 PDF 头部版本号是明确的）。
6. **本机 `rlib_B` / R 库路径**：项目根与本检出均无 `rlib_B`，`MOA_R_LIBS`/`MOA_RLIB_B`/`R_LIBS_USER` 未设；
   且当前入口生成的 R 脚本不注入自定义 `.libPaths` 前缀。
   **代码事实已核实，运行影响未实测**。
7. **本入口未执行**：按纪律未跑真实 `Rscript`、未跑任何预处理、未调用模型 API、未提交 Git。所有「R 侧会发生什么」
   来自代码阅读 + 只读 `Rscript -e` 元数据打印（版本/默认值/类与方法列表，不读数据）。

---

## 5. 台账与目录层面的易误读点（只登记，不改）

- `src/tools/ms_preprocessing/README.md` 当前只列 `data_preprocessing_xcms_impl`。旧对齐实现已经迁出，不能再作为公开路线理解。
- `agent_b/preflight.py` 仍保留旧名集合 `{"XCMS-Centwave","data_preprocessing_xcms"}` 与
  `_XCMS_ALIGNMENT_TOOLS`；这些名字**当前不注册**。
- `README.md:359` 引用的验证证据目录 `outputspace/20261204_170652_852829/` 在 rev3_fix 检出内**不存在**
  （在兄弟工作区 `../MOA_LX_TST/`）。此前记录的环境为 `mzR 2.40.0`，当时存在的网页清洗器现已迁出。
  那次真实验证无法从本仓库复核。

---

## 6. 本手册与既有 `workflow_reference` 的身份边界

`skills/software-params/xcms/tautenhahn-2008-centwave/`、`skills/lcms-untargeted/xcms-autotuner-2020/`、
`xcms-credentialing-protocol-2019/`、`lcms-preprocessing-comparison-2016/` 均为 `kind: workflow_reference`（论文/方法卡），
**不是**本手册；它们的数值是论文实验设置（且部分自标未重新核实），既不是程序默认也不是推荐。
本手册 `kind: tool_documentation`，`name`/目录名为工具精确名 `ms_preprocessing_xcms`，两者**不得互换**。
