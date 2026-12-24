---
name: ms_preprocessing_mzmine
kind: tool_documentation
description: ms_preprocessing_mzmine 的 B 参数决策参考——MOA 手写 MZmine 批处理 XML 调上游官方 CLI 的包装、参数三段审计与产物校验；来源为上游官方文档/源码、MOA 本地实现契约与方法论文，并逐条标注未核实项。
tools:
  - ms_preprocessing_mzmine
---

# ms_preprocessing_mzmine — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 `ms_preprocessing_mzmine` → 包装 `src/mcp_server/registrations/frontdoors.py::ms_preprocessing_mzmine_tool`
  → `_dispatch` → 唯一实现 `src/tools/ms_preprocessing/mzmine.py::data_preprocessing_mzmine_impl`。测试与正式流程直接使用此模块。**[本地]**
- **后端：上游官方软件 MZmine 的 headless 批处理 CLI**。本地**手写** MZmine 批处理 XML 落盘为
  `<output_dir>/DataPreprocessing[Official]_batch.mzbatch`，再调 `mzmine -batch <file>.mzbatch`（`mzmine.py:493/624`），
  **不自研任何峰检测/对齐/补峰算法**。**[本地]+[官方]**
- **MOA 自有部分只有**：①批处理 XML 构造；②`requested/serialized/observed` 三段参数审计；③产物校验（CSV 结构、
  `feature_table_{suffix}_*.csv` 存在性、MS2 双视图 ID 空间、导出后 RT 复核）；④附随原始 MS1 来源事实。
  **[本地]** ——**不要把这条链说成官方流程。**
- `requires_external_runtime=true` 的真实含义：注册存在**不等于**可运行。本机实测 `shutil.which("mzmine")` 为空、
  `MZMINE_PATH` 未设、launcher glob 无命中 → **当前默认配置下 MZmine 二进制不可解析**，调用会走 `OSError`（先验证运行时，见 §3.1）。**[本地]**
- **`workflow` 是唯一选择器**（`src/tool_capabilities.mzmine_normalize_workflow`，别名 `legacy`/`moa_legacy`/`official`，
  其它值 `ValueError`）；`dispatch.selector_parameters=[]` 指**无路由选择器**，不是无分支。**默认 `workflow="legacy"`**。**[本地]**

| 分支 | 官方模块（`method` 全限定类名） | 产物 |
|---|---|---|
| `legacy`（**默认**） | `AllSpectralDataImportModule` → MS1/MS2 两步 `MassDetectionModule` → `featdet_gridmass.GridMassModule` →（多文件时）`align_ransac.RansacAlignerModule` → `align_join.JoinAlignerModule` →（`gap_filling=True`）`gapfill_peakfinder.PeakFinderModule` → `CSVExportModularModule` | `feature_table_{suffix}_{}.csv` |
| `official` | 同导入与两步 `MassDetectionModule` → `featdet_adapchromatogrambuilder.ModularADAPChromatogramBuilderModule` → `featdet_chromatogramdeconvolution.minimumsearch.MinimumSearchFeatureResolverModule`（可带 MS/MS scan pairing 子模块）→ `filter_isotopefinder.IsotopeFinderModule` → `filter_isotopegrouper.IsotopeGrouperModule` → `JoinAlignerModule` →（`gap_filling=True`）`PeakFinderModule` → 导出；`export_ms2=True` 另加 `io.export_features_gnps.fbmn.GnpsFbmnExportAndSubmitModule` | 同上 + `*_quant_full.csv` + `.mgf` |

## 2. 参数

MCP 只暴露 3 个顶层参数：`input_dir`（必填）、`output_dir`（必填）、`parameters`（dict|null）。**全部 65 个科学/工程参数
必须放进 `parameters`**，键名须为 producer 签名里的名字（否则 `inspect.signature().bind` 抛 `TypeError`）；
`parameters` 不能覆盖显式 `input_dir`/`output_dir`。下表只列与分支决策、易错点相关的项，其余同签名默认。**[本地]**

| 参数（`parameters` 内） | 本地默认 | 上游默认/官方建议 | 要点 |
|---|---|---|---|
| `workflow` | **`"legacy"`** | — | 唯一选择器。`legacy`=GridMass+RANSAC；`official`=ADAP+MinimumSearch+同位素+Join |
| `mass_detector` | `"auto"` | 官方 Auto：profile→Exact mass、centroid→Centroid **[官方]** | 本地自实现 Auto（读 mzML 首个 spectrum 的 CV `MS:1000128`/`MS:1000127`）；`legacy` 分支 `auto` 落为 `centroid` |
| `ms1_noise_level` / `ms2_noise_level` | `1000.0` / `100.0` | **无官方数字默认**；官方只给仪器量级（TOF ~1e2–1e3；Orbitrap 通常 1e4–1e5）与两种判定法 **[官方]** | 工程默认，**不随本机噪声自适应**，必须按真实数据核对 |
| `min_consecutive_scans` | `5` | `5` **[官方源码]**；文档称通常不少于 4–5 **[官方]** | 一致 |
| `min_absolute_height` | `1000.0` | 源码**无内嵌默认**；文档建议起点 = 噪声 7–10 倍 **[官方]** | **本地固定值，不是官方默认** |
| `mz_tolerance_scan_to_scan` / `_ppm` | `0.002` / `10.0` | 源码 `ToleranceType.SCAN_TO_SCAN, 0.002, 10` **[官方源码]** | 一致；绝对与相对取较宽者 |
| `chromatographic_threshold` | `0.85` | `0.85`（0–1）**[官方源码]**；文档建议可设更高如 90–95% **[官方]** | 一致 |
| `min_scans_per_peak` / `peak_duration_min` / `_max` | `3` / `0.0` / `10.0` | 源码 `3`、`Range.closed(0.0, 10.0)` **[官方源码]**；文档称扫描数通常不少于 4–5 **[官方]** | 扫描数等于源码默认但低于文档表述；时长单位分钟 |
| `rt_start` / `rt_end` | `None` | Scan filter：RT 分钟、闭区间、下端非负且小于上端 **[官方]** | 仅 `official`；两者须同时给；**只作用于 MS1 检测与 ADAP**，MS2 保持全 RT；导出后复核越界即失败 |
| `isotope_mz_tol` / `isotope_mz_ppm_tol` | `0.0005` / `10.0` | 现行自动算法默认 **15 ppm 或 5 mDa**（4.10.6 后算法重写）**[官方文档]** | **不等于现行官方默认**；见 §3.2 版本漂移 |
| `isotope_max_charge` | `1` | 文档默认 **3** **[官方]** | **不一致**（本地 1） |
| `group_mz_tol` / `group_mz_ppm_tol`、`weight_mz` / `weight_rt` | `0.01`/`5.0`、`5.0`/`1.0` | 四项**均无内嵌默认**（Join `MZTolerance` 为 sample-to-sample、Grouper 为 intra-sample）；文档仅称「一般 m/z 权重高于 RT」**[官方源码]** | 均为本地工程默认 |
| `gapfill_intensity_tol` / `group_rt_tol` / `gapfill_rt_tol` | `0.2` / `0.2` / `0.2` | `gapfill_intensity_tol` 文档默认 20%（0.2）**[官方]**；两个 RT 容差**无内嵌默认** **[官方源码]** | RT 单位为分钟 |
| `gap_filling` | `True` | — | `True` 跑 PeakFinder 导 `*gapfilled`；`False` 不写 PeakFinder 导 `*{suffix}_grouped` 对齐表 |
| `export_ms2` / `export_ms2_format` | `False` / `"mgf"` | FBMN 导出：Filter rows 默认 `MS2_OR_ION_IDENTITY`、CSV 默认 `SIMPLE` **[官方源码]** | **本地写死 `ONLY WITH MS2` 与 `COMPREHENSIVE`**（行集更严格）；只支持 `"mgf"` |
| `export_ms1_full` | `True` | — | 仅 `official` 且 `export_ms2=True` 时生效；`False` = 只导配对视图 |
| `ms2_pairing_*` | `0.01`/`10.0`/`0.2`/`"feature_edges"` | 文档默认 ±0.01 Da 或 ±10 ppm；RT 过滤推荐 `Use feature edges`、tolerance 模式默认 ±0.2 min **[官方]** | 一致；`feature_edges` 模式下的 RT 数值被 MZmine 忽略 |
| `mzmine_memory` / `threads` / `mzmine_user` | `"none"` / `None` / `None` | 官方 CLI：内存设置一般为 `none` **[官方]** | `threads` 4.x 多文件且未显式传参**强制 1**（本地 JVM SIGSEGV 对策，非官方建议）；`mzmine_user`（或环境变量 `MZMINE_USER_FILE`）仅 4.x 生效；本地**未暴露** `--max-runtime`、`-cli-token`、`-p` |
| `mzmine_path` / `mzmine_version` | `"mzmine"` / `"auto"` | — | 解析顺序：显式非默认值 → `which("mzmine")` → `MZMINE_PATH` → launcher glob；**拒绝直接执行 `.jar`**（有同级 launcher 则换，否则 `ValueError`）。`auto` 探测失败回退 `"4"` |
| GridMass 组 | `min_height=1000.0`、`mz_tolerance=0.1`、`min_peak_width=0.05`、`max_peak_width=2.0`、`smoothing_time/mz=0.0/0.0`、`false_positive_ratio=0.5` | **未核实**（见 §4.3） | `legacy` 专用；`official` 收到非默认值会在执行前 `ValueError` |
| RANSAC 组 | `rt_tolerance=0.2`、`mz_tol_align=0.01` | 官方迭代/最少点/阈值写死在 XML 里（2000 / 0.2 / 0.15 / linear=false） | 与 MZmine 2 论文表 1 实验值（5000 / 20% / 4 s）**不同**，勿当论文配置 |

**本入口不开放**（不写进 `parameters`）：`Suffix`（ADAP 固定 `{suffix}_eic`）、`Original feature list`、`Dimension`
（固定 `Retention time`，**无淌度维度**）、`Chemical elements`（固定 `"H,C,N,O,S"`）、`Representative isotope`
（`Most intense`）、PeakFinder `Minimum scans`（沿用 MZmine 默认）、`RT correction`、`Field separator`、
`Spectral library files`、`Submit to GNPS`（固定关闭，不联网）、`Compare spectra similarity`、`Same ID required`、
`Process in place`。**[本地]**

## 3. 关键约束与易错点

1. **先验证运行时**：`requires_external_runtime` 不等于可运行。本机无 `mzmine`、`MZMINE_PATH` 未设（实测 2026-12-18），
   默认配置必定 `OSError`；且 4.11+ 起 CLI 需用户/许可（`-user` 离线许可，legacy `.mzuser` 被拒；`-login`/`-cli-token`）
   **[官方]**——本地只透传 `mzmine_user`/`MZMINE_USER_FILE`，仅 4.x 生效，3.x 传了告警并忽略。**[本地]**
2. **版本漂移（最重要风险，未运行验证）**：4.11.15 上 `IsotopeFinderParameters` 为 `parameter_version 2`，用户只暴露
   `mode=Automatic` + 3 个参数，`m/z tolerance` 与 `Maximum charge` 已**降级为 legacy 名称映射**（经
   `getNameParameterMap()` 识别）**[官方源码]**；而本地仍写 `parameter_version="1"` 并把这两项作顶层参数 **[本地]**
   ⇒ **是否生效、结果分布是否变化 `[未核实]`**；也**不得**把 4.10.6 之后的同位素结果与旧版等同 **[官方]**。
   唯一的核对手段是每次运行的 `{label}_parameters.json` 的 **observed 段**，请 B 一定看它。**[本地]**
3. **`official` 不消费 legacy 专属参数**：`min_height`/`mz_tolerance`/`min_peak_width`/`max_peak_width`/`smoothing_time`/
   `smoothing_mz`/`false_positive_ratio`/`ignore_times`/`rt_tolerance`/`mz_tol_align`/`wavelet_scale_level`/`wavelet_window_pct`
   被改成**非默认值**时执行前即 `ValueError`；保持默认则可传但**不等于生效**。反向**不对称**：`legacy` 收到
   `official` 专属参数非默认值时**只打印警告并忽略**。**两分支参数不得互迁**（无静默数值映射）。**[本地]**
4. **实际产物与 catalog 登记不符**：实现产出 `*_quant_full.csv`（MS1 全量 + 配对 MS2 双视图，**共享 row ID 空间**，
   配对 ID 必须是完整视图子集，`_validate_ms2_exports` 强校验），而 `tool_catalog.json` 的 `conditional_outputs` 只登记
   `mgf_file`（条件：`workflow=official` 且 `export_ms2=true`）→ **以实际产物为准**。**[本地]**
5. **不校验输入谱型**（与 XCMS/OpenMS 同类）：mzML 是唯一支持输入形态（默认 `file_pattern="*.mzML"`；无匹配即
   `FileNotFoundError`）。谱型前提与 `peak_picking` 默认（省略即 True = centroid，且该参数**不在**执行器托管参数集合）
   见主责手册 `convert_raw_to_mzml_msconvert`。本地判 profile 后会做数据适配（`exact_mass` 遇 centroid 输入改回
   Centroid 并告警；profile 却显式要 `centroid` 直接 `ValueError`），以避免 MZmine 无头模式下参数被拒。**[本地]**
6. **失败也留证据、且不假装成功**：启动失败仍写 `{label}_mzmine_log.txt` 与 `{label}_parameters.json`（version 记 `unknown`）；
   退出码 0 但日志含 `SEVERE`/`Error while running batch`/`MissingMassListException`/`CancellationException`
   或认证关键词 → 写 `error.txt` 后 `RuntimeError`/`_MZmineAuthError`；退出码 0 但未生成 `feature_table_{suffix}_*.csv`
   → `RuntimeError`；关键范围参数在日志回读中与请求不一致 → 显式失败。**没有失败后换后端的路径。** **[本地]**
7. **容差语义两分支不同**：`official` 的 sample-to-sample / intra-sample / scan-to-scan 都写「绝对 + ppm」双项，
   真按官方「取较宽者」语义 **[官方]**；`legacy` 的 `mz_tol_align`/`group_mz_tol`/`gapfill_mz_tol` 配
   `<ppmtolerance>9999999</ppmtolerance>`，即**退化为纯绝对 Da 容差**（本地有意）**[本地]**。RT 参数一律**分钟**
   （官方亦为分钟 **[官方]**）；`MZ_source_signal_audit.json` 里本地 EIC 局部半高宽是**秒**，两者**不得互换**
   （显式 `unchanged: true`，且该事实 `not_a_statistics_input`，不是 QC 结论）。**[本地]**
8. **补峰会引入 `ESTIMATED` 行**：官方明写补峰读的是**处理后 mass list，不是原始强度**，故 mass detection 必须先于补峰 **[官方]**；
   本地固定两步 mass detection，属正确用法。若下游对「实测 vs 估计」敏感，用 `gap_filling=False` 的 `*{suffix}_grouped` 契约。**[本地]**
9. **边界**：仅 LC-MS 非靶向。**不适用** GC-MS/EI、成像（MALDI imaging）、离子淌度分峰、MRM 定量、DIA 伪谱；
   本入口只导特征表与（可选）配对 MGF，**不构网、不做谱库检索**。
10. **同行文件**：`inspect_source_signals=True`（默认）会在解析/启动 MZmine **之前**做有界调查（默认 40 seeds /
    3 samples / 500 scans）写 `MZ_source_signal_audit.json`；`metadata_csv` 只用于角色归属，角色缺失记 `unavailable`、
    **不猜 QC**、不新增特征表前置条件。**[本地]**

## 4. 未核实

1. **[未核实] 4.11.15 上本地手写 XML 的 IsotopeFinder 实际加载结果**：官方 legacy 名称映射逻辑在源码中确实存在
   **[官方源码]**，但本轮**禁止执行真实 MZmine**，无法确证 `m/z tolerance`/`Maximum charge` 是否被采纳、`Algorithm`
   是否缺省为 Automatic。**必须由 `*_parameters.json` 的 observed 段核对。**
2. **[未核实] GridMass / RANSAC 的官方默认数值**：`Min-max width time (min)`、`Smoothing time (min)`、`Smoothing m/z`、
   `False+: Intensity similarity ratio`、`RANSAC iterations` 等**未从官方源码取得**；MOA docstring 里「官方默认
   0.05 / 0.5」「官方默认 0.1」的表述**未核实** → 本文不写成官方默认。
3. **[未核实] MZmine 2 / `v2.53` 源码路径**：raw.githubusercontent 两个猜测路径均 404，随后匿名 API 触发速率限制 →
   MZmine 2 的参数命名空间与批处理格式**未代码核实**（`net.sf.mzmine.*` 属推断）。
4. **[未核实] 4.7.x 版本存在性与 `--ignore-parameter-warnings` 行为**：官方 tags 窗口未见 4.7.x（最新 4.11.15，
   2026-11-17），该选项官方标注「Available since 4.6.14」**[官方]**；本地注释引用的精确版本号（4.7.30 等）无法复核。
5. **[未核实] 任何真实运行结果**：本入口未执行过真实 MZmine；耗时、内存、噪声适配、4.x 许可拦截的实际表现全是
   代码路径 + 官方文档的静态推断。
6. **[未核实] 官方文档只给「起点/区间」不给数字默认**：数值默认取自官方源码；源码亦为 `null` 的项（ADAP
   `Minimum absolute height`、Join 权重、`RTTolerance` 数值）**无可引用的官方数字默认**，本文按此标注、未编造。
7. **[未核实] 方法论文正文数值**：P1–P3 只核实到书目层（题名/期刊/卷页/DOI/PMID/PMC），正文与补充材料数值未复核；
   既有论文卡自标「历史摘录、未重新核实」，**其数值不得当程序默认或推荐值**。

## 5. 主要来源

- [官方] mzmine documentation（latest，访问 2026-12-18）：CLI 无头批处理
  <https://mzmine.github.io/mzmine_documentation/latest/commandline_tool.html>，及同站点 `workflows/`、`module_docs/`
  下的 Batch mode processing、Untargeted LC-MS Workflow、Mass detection、ADAP Chromatogram builder、
  Local Minimum Resolver、13C isotope filter（formerly isotope grouper）、Isotope pattern finder、Join aligner、
  Peak finder、MS2 Scan Pairing、Scan selection filters、Export feature data。
- [官方] 官方源码 tag `v4.11.15`（raw.githubusercontent）各 `*Parameters.java`：MinimumSearch、
  ADAPChromatogramBuilder、JoinAligner、PeakFinder、IsotopeGrouper、IsotopeFinder、GnpsFbmnExportAndSubmit。
- [官方] 官方仓库 tags/releases（`api.github.com/repos/mzmine/mzmine`）：最新 tag `v4.11.15`（2026-11-17，发布说明含
  「New isotope finder algorithm」与新 CLI 登录/许可系统）。
- [论文] Pluskal T 等 2010, *BMC Bioinformatics* 11:395, **10.1186/1471-2105-11-395**（PMID 20650010）；Schmid R 等
  2023, *Nat Biotechnol* 41:447-449, **10.1038/s41587-023-01690-2**（**PMID 36859716**，PMC10496610）；Heuckeroth S 等
  2024, *Nat Protoc* 19:2597-2641, **10.1038/s41596-024-00996-y**（PMID 38769143）。
- [本地] `src/tools/ms_preprocessing/mzmine.py`、`src/mcp_server/registrations/frontdoors.py`、
  `src/tool_capabilities.py`、`src/tool_catalog.json`。完整题录、逐条定位、取证件缺失说明与未核实原因见同目录 `evidence.md`。
