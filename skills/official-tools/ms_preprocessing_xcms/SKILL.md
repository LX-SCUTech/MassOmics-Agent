---
name: ms_preprocessing_xcms
kind: tool_documentation
description: ms_preprocessing_xcms 的 B 参数决策参考，区分 [官方] xcms 4.x 文档/源码默认、[本地] MOA 实现契约与 [论文] 方法论文，并逐条标注本轮未核实项。
tools:
  - ms_preprocessing_xcms
---

# ms_preprocessing_xcms — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 → `src/mcp_server/registrations/frontdoors.py::register_preprocessing_frontdoors`（`ms_preprocessing_xcms_tool`）
  → 唯一实现 `src/tools/ms_preprocessing/xcms.py::data_preprocessing_xcms_impl`。执行器和测试都直接导入此模块 **[本地]**。
- 后端：**上游官方软件 Bioconductor xcms**（R；实测调用链 `readMSData` → `findChromPeaks(CentWaveParam)` →
  可选 `refineChromPeaks` → `adjustRtime(ObiwarpParam)` → `groupChromPeaks(PeakDensityParam)` →
  `fillChromPeaks(ChromPeakAreaParam)`），外层是 MOA 自写的 R 片段与 CSV/MGF 投影 **[本地]**。
- `requires_external_runtime: true` 的真实含义：注册存在**不等于**可运行；需要本机可解析的 `Rscript` 与已装
  `xcms`/`MSnbase` 等包，缺则显式失败（`FileNotFoundError`，或 R 非 0 退出码 + stderr 尾部进异常消息）**[本地]**。
- **可达分支：只有 1 条，无选择器。** MCP schema 只有 `input_dir`/`output_dir`/`parameters` 三个键，`parameters`
  是自由对象（26 键，不接受额外键）；`input_dir`/`output_dir` 不可被 `parameters` 覆盖。**不暴露 method 选择**：
  `MatchedFilter` / `massifquant` / `MSW` / `centWaveWithPredIsoROIs` 在本入口**不可达** **[本地]**；
  这些分支在 xcms 4.x 官方确实存在 **[官方]**。`CentWaveParam` 被硬编码
  `mzCenterFun="wMean"`、`integrate=1` **[本地]**；`mzdiff`、`fitgauss`、`firstBaselineCheck`、
  Obiwarp 的 `response`/`distFun`/`gapInit`/`gapExtend`/`localAlignment`/`subset`、
  `PeakDensityParam` 的 `maxFeatures`/`rtCenterFun`、`ChromPeakAreaParam` 全部 **不开放**（保持官方默认）**[本地]**。

### 1.1 哪些是 MOA 自实现（**不是**上游官方功能）

| 机制 | 归属 |
|---|---|
| `grouping_scope="pooled"`/`"metadata_groups"` 语义、metadata 列白名单与校验、归一化样本身份 | **[本地]** |
| `group_ppm` / `group_bin_size` 三态解析（显式 / 继承 centWave `ppm` 派生 / 遗留 0.25 Da）与 `group_mass_parameters.csv` 审计 | **[本地]** |
| 空白扣除矩阵与 `possible_contaminants` 列 | **[本地]**：本地重实现 BlankFlag 语义（代码注释写 "kept local for XCMSnExp compatibility"）。官方实现是 `filterFeatures(object, BlankFlag(threshold=2, blankIndex=, qcIndex=, na.rm=TRUE))`，dispatch 在 `XcmsResult`/`SummarizedExperiment` **[官方]**——该 dispatch **不适用 `XCMSnExp`** |
| MS2 关联（按前体 m/z + RT 最近邻 + 排序前体索引） | **[本地]**：官方为 `featureSpectra()`/`chromPeakSpectra()`（`expandRt=0, expandMz=0, ppm=0, skipFilled=FALSE`）**[官方]**；本地因其逐 feature 扫盘性能问题另写，**不是等价接口** |
| `feature_table.csv` 结构（`feature_id,mz,rt_med,<样本…>`）、`_provenance/*`、`feature_views.json`、`grouping_audit.json` | **[本地]** |

## 2. 参数

所有 26 个键都在 `parameters` 内，**全部可选**（`input_dir`/`output_dir` 为外层必填）。`_subprocess_run` 是私有
测试注入钩子，**不是科学参数**。

| 参数 | 本地默认 | xcms 官方默认 | 控制什么 / 要点 |
|---|---|---|---|
| `ppm` | **10** | **25** | centWave **相邻扫描建 ROI** 允许的最大 m/z 偏差（ppm）；官方 vignette 强调这不是仪器标称精度，而是同一色谱峰内相邻扫描质心偏差 **[官方]** |
| `peakwidth` | **(5, 20)** | **c(20, 50)** | 期望色谱峰宽度范围 `(min, max)`，**秒** **[官方]** |
| `snthresh` | 10 | 10 | 信噪比阈值 **[官方]**（一致） |
| `prefilter` | (3, 100) | c(3, 100) | `c(k, I)`：ROI 需 ≥ `k` 个强度 ≥ `I` 的质心 **[官方]**（一致） |
| `noise` | 0.0 | 0 | 首步 ROI 检测中的质心最小强度 **[官方]**（一致） |
| `bin_size` | **0.25** | **1** | **Obiwarp** RT 对齐的 mz 方向 bin（Da）**[官方]**；本地 docstring 称 "Bin size for retention time alignment"，**与下面的 `group_bin_size` 无关、从不复用** |
| `center` | **1** | **不填则 `floor(median(1:n))` 自动** **[官方]** | Obiwarp 中心样本 **1-based** 序号，指 `list.files()` 排序后位置（不是文件名、不是 0-based） |
| `bw` | **5** | **30** | PeakDensity 峰密度平滑核带宽，**秒** **[官方]**；官方 vignette 说它高度依赖数据集/LC 方法，需按数据调 |
| `min_fraction` | 0.5 | 0.5 | 峰要成为 feature，在**至少一个样本组内**出现的最小样本比例 **[官方]**（一致） |
| `min_samples` | **2** | **1** | 同上，样本最小数目 **[官方]** |
| `refine_peaks` | **False** | 官方 workflow：「`refineChromPeaks()` **is highly suggested** for centWave-based chromatographic peak detection」**[官方]** | 为真才跑 `refineChromPeaks(MergeNeighboringPeaksParam(...))` |
| `refine_expand_rt` | 2.0 | 2 | `expandRt`（秒）**[官方]**（一致） |
| `refine_expand_mz` | 0.0 | 0 | `expandMz`（Da）**[官方]**（一致） |
| `refine_min_prop` | 0.75 | 0.75 | `minProp`：两候选峰之间谷值需超过较小峰最大强度的比例 **[官方]**（一致） |
| `blank_ratio_threshold` | 2 | 2（`BlankFlag(threshold=2)`）**[官方]**（数值一致） | 本地语义：`sample_means < threshold * blank_means` 即标为可能污染物 **[本地]** 重实现 |
| `file_pattern` | `"*.mzML"` | — | **[本地]** R 侧 `list.files(pattern=)`；`"*.mzml"/".mzml"/"mzml"` 被归一为 `\.mzML$`，其他值**按 R 正则原样使用** |
| `blank_pattern` | `"Blank"` | — | **[本地]** 文件名（忽略大小写）匹配 → 排除出分组；`BlankFlag` 的 `blankIndex` 由它推出 |
| `extract_ms2` | False | — | **[本地]** 为真才写 `spectra.mgf` 与 `ms2_feature_links.csv`；**副作用见 §3** |
| `ms2_ppm` | 20 | — | **[本地]** MS2 前体匹配容差 `mz_error = target_mz * ms2_ppm / 1e6` |
| `ms2_rt_window` | 5 | — | **[本地]** MS2 RT 窗口（秒） |
| `n_cores` | `None` → `max(1, cpu_count()-1)` | — | **[本地]** → `BiocParallel::MulticoreParam(workers=)` |
| `metadata_csv` | None | — | **[本地]** 只在 `grouping_scope="metadata_groups"` 下读取；`pooled` 下被记录为 `metadata_csv_ignored` 而**不生效** |
| `grouping_scope` | `"pooled"` | — | **[本地]** 合法值仅 `("pooled","metadata_groups")`，其他值在**任何 R 子进程前** `ValueError` |
| `group_bin_size` | None | 间接对应 `PeakDensityParam(binSize=0.25)` **[官方]** | **[本地]** `None` → R 侧按「实际检出最小正 m/z × 有效 ppm」派生；显式值必须是**严格正**有限实数（bool/0/负/non-finite 在 R 前 raise） |
| `group_ppm` | None | `PeakDensityParam(ppm=0)` **[官方]** | **[本地]** `None` → **继承本次 centWave `ppm`**；`0` → 关闭 ppm 项（且无 `group_bin_size` 时退回遗留 0.25 Da） |

> 官方 `PeakDensityParam(ppm>0)` 时 m/z bin 宽度随 m/z 增大 **[官方]**；官方文档另说明
> `sampleGroups` 里的 `NA`（本地用它在 `pooled`/`blank` 下排除空白样本）可避免「只在空白样本中出现的信号」
> 定义出 feature **[官方]**。

## 3. 关键约束与易错点

1. **版本下限：xcms ≥ 4.1.6**。本入口必传 `PeakDensityParam(ppm=)`，该槽位是 4.1.6 才加的 **[官方 NEWS 4.1.6 + 官方 3.16.1 手册无此槽位]**；
   更早版本上 `group_ppm` 两个取值都无意义，且调用会不认识 `ppm=`。**属具体版本分析，不是"不可用"**。
   `BlankFlag`/`filterFeatures` 是 4.1.7 才引入的 **[官方 NEWS 4.1.7]**。
2. **走 `XCMSnExp` 路径，不是 4.x 推荐的 `XcmsExperiment`** **[本地 + 官方]**：官方 4.x 手册称 `XcmsExperiment` 是
   4 版起 preferred/default 结果对象；本入口仍用 `readMSData(... msLevel.=1:2, mode="onDisk")`。后果是官方
   `filterFeatures` dispatch（`XcmsResult`/`SummarizedExperiment`）**不适用**本对象——这正是本地重写 BlankFlag 的原因。
3. **`extract_ms2=True` 会把 `feature_table.csv` 收窄为 MS2 命中子集** **[本地]**：全量结果在 `feature_table_ms1.csv`
   （两个文件在 MS2 段**之前**就已写出）。子集版本另存 `feature_table_ms2.csv` 且**只含 MS2 命中特征**，行数 = MGF 条目数。
   下游若读 `feature_table.csv` 而不知道这点，会拿到**明显更小的特征集**。这是本地契约，**不是** XCMS 官方行为。
4. **不校验输入谱型**：本入口不检查 profile/centroid **[本地]**；centWave 官方要求 **centroid + 高分辨
   (TOF/Orbitrap/FTICR)** 数据 **[官方]**。profile 输入不会在入口被拒，只会在 R 侧无峰时由 `hasChromPeaks()` 守卫
   报「check centroided input」。**谱型前提与两个转换入口的 `peak_picking` 默认（省略即 True=centroid，且
   `peak_picking` 不在执行器托管参数集合）见 `convert_raw_to_mzml_msconvert` 手册（共享主责）**。
5. **本机 mzR 与 `MS:1002993` 的兼容性限制** **[本地]**。网页和命令行均通过公开入口调用 XCMS。
   当前流程保留 mzML 的原始仪器标识，不自动将 `MS:1002993` 替换成 `MS:1001911`。
6. `peakwidth` / `prefilter` 无长度校验：`peakwidth[0]`、`[1]` 直接下标取；传 1 元素序列会在 Python 侧 `IndexError`（未捕获）**[本地]**。
7. `grouping_scope="metadata_groups"` 的 metadata 契约 **[本地]**：需样本身份列
   (`Sample`/`SampleID`/`Sample_ID`/`sample_id`/`sample`)、`Group` 列 (`Group`/`BiologicalGroup`/`biological_group`/`group`)、
   可选角色列 (`SampleType`/`Role`/`sample_type`/`role`，值只能是 `sample`/`qc`/`blank`)；归一化身份 = basename 去尾
   `.mzML` 转小写，**必须唯一且覆盖每个 R 发现的文件**，`Group` 不得空。任一不满足都在**启动 R 之前** raise，
   **不会静默回退到 `pooled`**。role=`blank` 被排除出分组，`qc` 保留其声明组。
8. `pooled` 抹平生物组：`sample_groups <- rep(1L, ...)`，所有非空白文件同属一组；`grouping_audit.json` 记
   `group_dictionary.basis = "pooled_single_group"`、`label_informed=false` **[本地]**。
9. **审计三分别混** **[本地]**：`group_mass_parameters.csv` 分 `requested`（API 输入）/ `resolved`（R 前判定）/
   `actual`（R 实测）；`feature_group_mass_audit.csv` 报的是**实际检出成员**的 m/z 与 ppm 跨度（已排除 `is_filled`）。
   Da 下限与 ppm 项组合**不构成成员跨度的硬边界**——**不要把 `requested` 当实测值**。
10. 质量摘要 `data_preprocessing_xcms_quality_summary.txt` 会主动告警：某文件峰数 < 0.3×中位数、或中位峰宽落在
    配置的 `peakwidth` 范围外 **[本地]**——这是读结果时的第一手诊断信号。
11. 当前 XCMS 正式工具只有 `data_preprocessing_xcms_impl`。旧 obiwarp、loess-peakgroups 和 CSV 级 loess
    实现已迁出，不应再被当作公开入口或当前实现的一部分。

## 4. 未核实

1. **[未核实]** Tautenhahn 2008 原文与补充材料（S1–S4）**本轮未取得**（Crossref 只给到题名/作者/期刊/卷/日期）。
   `skills/software-params/xcms/tautenhahn-2008-centwave/` 里的案例数值是历史摘录、自标未重新核实，**不能当官方建议**。
2. **[未核实]** Benton 2010 **未检索**（本轮 `web_search` 因 API 凭证失败不可用）；也**未**在本入口代码/目录中发现
   任何指向它的引用。**不得**据此写成「官方没有引用」。
3. **[未核实]** `extract_ms2=True` 且**无任何 MS2 命中**时的精确输出契约（空 `spectra.mgf`？空表？）未实测、
   项目测试也未覆盖；本文只按代码阅读描述，**该退化契约未核实**。
4. **[未核实]** xcms **4.4.0 自带 help 页**未逐页提取；官方默认值以 release 手册 4.12.0、Bioc 3.19 手册 4.2.3、
   Bioc 3.14 手册 3.16.1 与本机 4.4.0 参数对象打印三方交叉（本入口涉及的默认值三方一致，但未比对全部槽位）。
5. **[未核实]** 官方 vignette 的具体版本号：HTML 取自 `release` 路径，页面内未标对应 xcms 版本（手册头部版本号是明确的）。
6. **[未核实]** 本机**无 `rlib_B`**，`MOA_R_LIBS`/`MOA_RLIB_B`/`R_LIBS_USER` 均未设。当前 XCMS 入口未注入
   自定义 `.libPaths` 前缀，未实测该差异对装包定位的实际影响。
7. **[未核实]** 本入口的 R 脚本与产物未在真实数据/替身上执行（纪律禁止）；所有「R 侧会发生什么」来自代码阅读 +
   只读 `Rscript -e` 元数据打印。

## 5. 主要来源

- [官方] *Package 'xcms'* Reference Manual, Bioconductor release（**xcms 4.12.0**，PDF 头部 2026-12-17，
  https://www.bioconductor.org/packages/release/bioc/manuals/xcms/man/xcms.pdf）：`do_findChromPeaks_centWave`
  （ppm 25 / peakwidth c(20,50) / snthresh 10 / prefilter c(3,100) / noise 0 / `mzdiff` -0.001 / `fitgauss` FALSE /
  `firstBaselineCheck` TRUE）、`ObiwarpParam`（`binSize=1`、`centerSample` 默认 `floor(median(...))`）、
  `do_groupChromPeaks_density`（`bw=30, minFraction=0.5, minSamples=1, binSize=0.25, ppm=0`）、`BlankFlag`
  （`threshold=2`，dispatch 在 `XcmsResult`/`SummarizedExperiment`）、`featureSpectra`、`XcmsExperiment` 页的
  「`refineChromPeaks()` is highly suggested for centWave」。访问日期 2026-12-18。
- [官方] 同手册 **xcms 4.2.3**（Bioc 3.19）与 **xcms 3.16.1**（Bioc 3.14）：后者 `PeakDensityParam()` **无 `ppm` 槽位**。
- [官方] *xcms* main vignette（release）§2.3.2 峰精修、§2.4–2.6 对齐/分组/补空；*xcms* LC-MS/MS vignette。
- [官方] *xcms* NEWS：4.1.6「Add parameter ppm to PeakDensityParam」、4.1.7 `filterFeatures` + `BlankFlag`、
  4.1.13 `ObiwarpParam(rtimeDifferenceThreshold)`。https://bioconductor.org/packages/release/bioc/news/xcms/NEWS
- [官方] xcms 源码仓库 https://github.com/sneumann/xcms 。
- [论文] Tautenhahn R, Böttcher C, Neumann S (2008) *Highly sensitive feature detection for high resolution LC/MS*,
  BMC Bioinformatics 9:504, DOI 10.1186/1471-2105-9-504（centWave；仅 Crossref 元数据核实）。
- [论文] Smith CA 等 (2006) Anal Chem 78:779–787, DOI 10.1021/ac051437y；Prince JT, Marcotte EM (2006)
  Anal Chem 78:6140–6152, DOI 10.1021/ac0605344（obiwarp；均仅 Crossref 元数据核实）。
- 完整题录、页码定位、取证件路径与逐条未核实原因见同目录 `evidence.md`。
