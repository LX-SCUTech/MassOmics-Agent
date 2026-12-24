# ms_preprocessing_mzmine — 证据、定位与未核实项（人工查证附录）

配套手册：`SKILL.md`（B 只读它）。本文件是来源题录、逐条定位与未核实原因，**B 不读**。

> 状态更新（2026-12-23）：下方“`src/tools/MZmine.py` 只做别名”的证据记录的是迁移前源码。
> 该顶层转接文件现已从正式源码目录迁出；当前实现仍在 `src/tools/ms_preprocessing/mzmine.py`，
> 新版 MCP 入口继续调用该实现。迁移前文件副本保存在第三批备份的 `retired/` 目录。

- 建设日期：2026-12-18（北京时间）
- 依据：`outputspace/20261218_111029_634698/reports/04_ms_preprocessing_mzmine.md`（已复核）、
  同目录 `复核记录.md` 的「04 · ms_preprocessing_mzmine」一节、`建设口径卡.md`。
- 本轮为**只读复核 + 写这两份手册**：未改其他项目文件、未改工具描述/schema、未提交 Git、
  **未执行真实 MZmine**、未调用模型 API。
- 联网：调查阶段 `web_search` 不可用（API 凭证失败），全部资料经**只读 HTTP 一手取源**（raw.githubusercontent、
  api.github.com、eutils.ncbi）；本轮未重新联网，题录与数值沿用已复核记录。

## 0. 本轮重新核实到的代码事实（逐行定位）

| 事实 | 定位（本轮实读） |
|---|---|
| 公开入口的 3 个 MCP 参数（`input_dir`/`output_dir`/`parameters`） | `scripts/tool_snapshot.json` 中该条目；`frontdoors.py::ms_preprocessing_mzmine_tool`（`frontdoors.py:75-77`） |
| 参数绑定 = `inspect.signature(producer).bind(**arguments)`；`parameters` 不能覆盖显式输入 | `frontdoors.py:_invoke`、`_arguments` |
| 实现 = `src.tools.ms_preprocessing.mzmine::data_preprocessing_mzmine_impl` | `src/tool_catalog.json` 该条目 `dispatch.routes[0].implementation` |
| `src/tools/MZmine.py` 只做 `sys.modules` 别名，无实现 | 实读 `src/tools/MZmine.py` 全文（27 行；只 `sys.modules[__name__] = _mzmine_impl`） |
| producer 签名 = 65 参数（本轮为静态读取；`import` 因本机缺 `matplotlib` 未成功，故按源码逐参数核对） | `mzmine.py:2083-2161` |
| `workflow` 为唯一选择器，默认 `"legacy"` | `mzmine.py` 签名默认值；`src/tool_capabilities.py:357-363`（`mzmine_normalize_workflow`，别名 `legacy`/`moa_legacy`/`official`） |
| 本地**手写**批处理 XML 再调官方 CLI | `mzmine.py:493-499`（`_write_batch_xml` 写 `{label}_batch.mzbatch`）、`mzmine.py:624`（`cmd = [binary, "-batch", batch_file]`） |
| 无自研算法；重活全在上游 MZmine | `mzmine.py:1807-1861`（official 分支的官方模块 `method` 名）、`mzmine.py:1504-1595`（legacy 分支） |
| MOA 自有 = XML 构造 + 参数三段审计 + 产物校验 | `mzmine.py:884-975`（`_run_mzmine_batch`：requested/serialized/observed、`critical_mismatches`、CSV 校验） |
| `official` 不消费 legacy 专属参数 → 非默认即 `ValueError` | `mzmine.py:2317-2334` + `src/tool_capabilities.py:92-105, 373-385`（`MZMINE_LEGACY_ONLY_PARAMETER_DEFAULTS`、`inactive_legacy_parameters`） |
| 反向不对称：`legacy` 只告警忽略 official 专属参数 | `mzmine.py:2519-2539`（`official_only` 字典 + `[警告] ... 已忽略`） |
| 实际产出 `*_quant_full.csv`（MS1 全量 + 配对 MS2 双视图、共享 ID 空间） | `mzmine.py:674`（计数契约注释）、`mzmine.py:698-699`、`mzmine.py:843-844`、`mzmine.py:1018-1037`（`_validate_ms2_exports`）、`mzmine.py:1661-1663` |
| catalog `conditional_outputs` 只登记 `mgf_file` | `src/tool_catalog.json` 该条目（条件 `parameters.workflow=official` + `parameters.export_ms2=true`）；`*_quant_full.csv` **未登记**（目录缺项，非实现错） |
| `requires_external_runtime: true` | `src/tool_catalog.json` 该条目 |
| 本机**无可执行 MZmine** | 本轮实测：`shutil.which("mzmine")` 返回 `None`（`which mzmine` rc=1）、`MZMINE_PATH` 未设置；`_MZMINE_LAUNCHER_GLOBS`（`mzmine.py:35-48`）无命中 |
| 二进制解析顺序与「拒绝直接执行 `.jar`」 | `mzmine.py:56-98`（`_resolve_mzmine_binary`、`_launcher_for_mzmine_jar`） |
| `mzmine_version="auto"` 探测失败回退 `"4"` | `mzmine.py:130-158`（`_detect_mzmine_version`，`_DEFAULT_MZMINE_VERSION="4"`） |
| 认证拦截转 `_MZmineAuthError`；`_AUTH_KEYWORDS` | `mzmine.py:104-118`、`mzmine.py:945-965` |
| 启动失败也保留日志与参数审计 | `mzmine.py:916-928`（`except OSError`：写日志 + `_write_run_parameters(..., "unknown", ...)` 后 re-raise） |
| 退出码 0 但日志含致命标记 / 未产出 CSV / 关键参数不一致 → 均显式失败 | `mzmine.py:951-975` |
| 4.x 多文件且未显式传 `threads` → 强制 1 | `mzmine.py:642-655`（`_effective_threads`，注释记录 JVM SIGSEGV 实测） |
| IsotopeFinder/IsotopeGrouper 的 XML 仍按 `parameter_version="1"` 写顶层 `m/z tolerance`、`Maximum charge` | `mzmine.py:1834-1849` |
| `m/z tolerance` 名称随分支/版本：sample-to-sample（`mzmine.py:1483, 1747-1751`）、intra-sample（`mzmine.py:1843`）、legacy 分支 `ppmtolerance=9999999` 退化（`mzmine.py:1511, 1529, 1577`） |
| FBMN 导出写死 `Filter rows=ONLY WITH MS2`、`CSV export=COMPREHENSIVE` | `mzmine.py:2660-2672` |
| `export_ms2` 必须 `workflow="official"`；`export_ms2_format` 只支持 `"mgf"` | `mzmine.py:2312-2316`、`mzmine.py:1778-1781` |
| 谱型判定读 mzML CV（profile/centroid）；本地做数据适配 | `mzmine.py:1165`（`_resolve_adap_mass_detector`，official 分支）、`mzmine.py:1196`（`_coerce_mass_detector_to_data`，legacy 分支）、调用点 `mzmine.py:2366` 与 `mzmine.py:1468-1470` |
| 伴随事实 `MZ_source_signal_audit.json`；`requested_mzmine_time_parameters.unchanged: true`；单位 分钟 vs 采样秒 | `mzmine.py:1925-1975`；`_legacy_result.py:100-113` 把它并入 `metrics.source_signal_observation` |
| `metadata_csv` 只用于角色归属，缺失记 `unavailable`，不猜 QC | `mzmine.py:2094-2100`（签名注释）+ 审计段 `source_parameters.metadata_csv` |
| 全部科学参数的量化/单位契约 | `src/tool_capabilities.py:122-182`（`_MZMINE_OFFICIAL_PARAMETERS`、`_MZMINE`）；`388-424`（`mzmine_capability_issues`）；`427-461`（`mzmine_capability_facts`） |

## 1. `[官方]` 来源（O1–O22，访问日期统一 2026-12-18）

| # | 题名 | 版本/页脚 | URL | 实际读到 |
|---|---|---|---|---|
| O1 | mzmine documentation (latest) | mkdocs，页脚 2026-12 | <https://mzmine.github.io/mzmine_documentation/latest/> | 站点目录：`commandline_tool`、`workflows/*`、`module_docs/*` |
| O2 | Command-line interface (CLI) for headless batch mode | 页脚 2026-11-16 | <https://mzmine.github.io/mzmine_documentation/latest/commandline_tool.html> | `-batch`、`-user`（legacy `.mzuser` 被拒）/`-login`/`-cli-token`、`-memory` 取值（一般应为 `none`）、`-temp`、`--threads`、`--ignore-parameter-warnings`（**标注 Available since 4.6.14**）、退出码 0/1/124 |
| O3 | Batch mode processing | 页脚 2026-12-03 | `…/latest/workflows/batch_processing/batch-processing.html` | 批处理文件本质是任务列表；首步作用于选定数据、后续步用「Those created by previous batch step」；不存在的模块会被跳过并警告 |
| O4 | Untargeted LC-MS Workflow | 页脚 2025-08-15 | `…/latest/workflows/lcmsworkflow/lcms-workflow.html` | 官方推荐链：导入 → mass detection → chromatogram builder →（可选）平滑 → local minimum resolver → 13C isotope filter → isotope pattern finder → join aligner → peak finder → 导出（含 GNPS-FBMN） |
| O5 | Mass detection | 页脚 2026-12-15 | `…/latest/module_docs/featdet_mass_detection/mass-detection.html` | Auto：centroid 数据用 Centroid、profile 数据用 Exact mass；Exact mass 强烈推荐用于 profile HRMS；噪声量级 TOF ~1e2–1e3、Orbitrap 通常 1e4–1e5；两种噪声判定法 |
| O6 | ADAP Chromatogram builder | 页脚 2026-12-15 | `…/module_docs/lc-ms_featdet/featdet_adap_chromatogram_builder/adap-chromatogram-builder.html` | 仅 MS1；起点建议：Minimum consecutive scans 通常不少于 4–5；minimum intensity for consecutive scans = 噪声 3 倍；minimum absolute height = 噪声 7–10 倍；scan-to-scan 容差（Orbitrap 0.002–0.005 m/z 与 5–10 ppm；TOF 0.005 与 10–15 ppm）；绝对与相对取较宽者 |
| O7 | Local Minimum Resolver（批处理中的 `MinimumSearchFeatureResolverModule`） | 页脚 2026-12-15 | `…/module_docs/featdet_resolver_local_minimum/local-minimum-resolver.html` | 算法说明；Chromatographic threshold 建议较高（如 90–95%）；Minimum search range 过窄截峰/过宽漏分；Minimum relative height 设 0 即忽略；Min ratio of peak top/edge 建议从 1.7–2 起优化；Minimum scans 通常不少于 4–5 |
| O8 | 13C isotope filter（formerly: isotope grouper） | 页脚 2026-11-25 | `…/module_docs/filter_isotope_filter/isotope_filter.html` | 明确「formerly: isotope grouper」；13C 峰在**特征列表**里找；参数 m/z tolerance、RT tolerance、Mobility tolerance、Monotonic shape、Maximum charge、Never remove feature with MS2、Original feature lists |
| O9 | Isotope pattern finder | 页脚 2026-12-15 | `…/module_docs/filter_isotope_finder/isotope_finder.html` | **"The detection algorithm was completely reworked in mzmine >4.10.6."**；Automatic 模式仅暴露 3 参数：m/z tolerance（默认 15 ppm 或 5 mDa）、Require 13C isotope peak（默认开）、Maximum charge（默认 3）；其余固定为合理默认 |
| O10 | Join aligner | 无页脚日期 | `…/module_docs/align_join_aligner/join_aligner.html` | score = `(1-Δmz/mz_tol)×w_mz + (1-ΔRT/RT_tol)×w_RT`；一般 m/z 权重高于 RT；容差取较宽者；Require same charge state |
| O11 | Peak finder（multithreaded；官方 recommended gap-filling） | 页脚 2026-12-03 | `…/module_docs/gapfill_peak_finder/gap-filling.html` | **"Mass detection must be run on all raw data files before gap filling, because the algorithm reads from the processed mass lists, not raw intensity values"**；补峰行 `feature state: ESTIMATED`；Name suffix 默认 `gap-filled`；Intensity tolerance 默认 20%；Minimum scans 默认 1（应低于主检测步） |
| O12 | MS2 Scan Pairing | 无页脚日期 | `…/module_docs/featdet_ms2_scan_pairing/ms2_scan_pairing.html` | 前体容差默认 ±0.01 Da 或 ±10 ppm；Retention time filter 推荐 `Use feature edges`（tolerance 模式默认 ±0.2 min）；Minimum relative feature height 默认 25%；Minimum required signals 默认 1（读 mass list） |
| O13 | Scan selection filters | 无页脚日期 | `…/module_docs/scan_selection/scan_selection.html` | RT 为分钟、闭区间、下端非负且小于上端；MS level filter 选项名；Mobility/Scan number 等 |
| O14 | Export feature data | 无页脚日期 | `…/module_docs/io_export_feature_data/export-feature-data.html` | 导出格式 XML；`<featurelist numberofrows=…><row id=…>`，`datatype type="area"/"rt"/"mz"/…` ⇒ 本地 CSV 的 `id`、`datafile:<name>:area` 等列名是**官方导出命名** |
| O15 | 源码 `MinimumSearchFeatureResolverParameters.java`（tag `v4.11.15`） | 2026-11-17 | <https://raw.githubusercontent.com/mzmine/mzmine/v4.11.15/mzmine-community/src/main/java/io/github/mzmine/modules/dataprocessing/featdet_chromatogramdeconvolution/minimumsearch/MinimumSearchFeatureResolverParameters.java> | 默认：Chromatographic threshold `0.85d`；Minimum search range `0.05`；Minimum relative height `0d`；Minimum absolute height `1E3`；Min ratio of peak top/edge `1.7d`；Peak duration `Range.closed(0.0, 10.0)`；`getVersion()`=2；名称映射把旧名 `Min # of data points` 映到新名（注释：为不升版本） |
| O16 | 源码 `ADAPChromatogramBuilderParameters.java`（v4.11.15） | 同上 | 同 tag `.../featdet_adapchromatogrambuilder/ADAPChromatogramBuilderParameters.java` | 默认：Minimum consecutive scans `5`；Minimum intensity for consecutive scans `0d`；m/z tolerance = `MZToleranceParameter(ToleranceType.SCAN_TO_SCAN, 0.002, 10)`；**Minimum absolute height `null`（无内嵌默认）**；Suffix `chromatograms`；clearRtCorrection `true` |
| O17 | 源码 `JoinAlignerParameters.java` / `PeakFinderParameters.java`（v4.11.15） | 同上 | 同 tag `.../align_join/`、`.../gapfill_peakfinder/` | Join：`MZTolerance` 无内嵌默认、Weight for m/z 与 RT 无内嵌默认、Require same charge state 默认 false、Require same ID 默认 false。PeakFinder：Name suffix 默认 `gap-filled`、Intensity tolerance（PercentParameter）无内嵌默认、RT correction 默认 false |
| O18 | 源码 `IsotopeGrouperParameters.java` / `IsotopeFinderParameters.java`（v4.11.15） | 同上 | 同 tag `.../filter_isotopegrouper/`、`.../filter_isotopefinder/` | Grouper：`mzTolerance` 为 `ToleranceType.INTRA_SAMPLE`、`rtTolerance = RTToleranceParameter()` 无内嵌默认、Never remove feature with MS2 默认 true、Representative isotope。**Finder：`getVersion()`=2，用户只暴露 `featureLists` + `mode`（仅 AUTOMATIC）；`m/z tolerance` 与 `Maximum charge` 已降级为 legacy 参数，仅通过 `getNameParameterMap()` 的旧名映射在加载旧批处理时识别**，映射为 `MZTolerance.FIFTEEN_PPM_OR_FIVE_MDA` 与默认 charge 3 |
| O19 | 官方仓库 tags / releases | 读于 2026-12-18 | <https://api.github.com/repos/mzmine/mzmine/tags>、`/releases` | 最新 100 tag 中 4.x 序列 v4.8.0…v4.11.15（**未见 v4.7.x**）；**v4.11.15 发布于 2026-11-17**；存在 v3.9.0…v3.0.0-beta |
| O20 | v4.11.15 release notes | 2026-11-17 | <https://github.com/mzmine/mzmine/releases/tag/v4.11.15> | Highlights：**"New isotope finder algorithm"（#3359）**；CLI headless 新增 `--max-runtime`、新登录/许可系统含 `--cli-token`（#3593）；批处理向导自动参数估计 |
| O21 | 官方源码路径核实（tags `v3.9.0` / `v4.11.15`） | 2026-12-18 | raw.githubusercontent 200 检查 | 两 tag 均存在：`featdet_gridmass/GridMassModule.java`、`align_ransac/RansacAlignerModule.java`、`align_join/JoinAlignerModule.java`、`gapfill_peakfinder/PeakFinderModule.java`、`filter_isotopegrouper/IsotopeGrouperModule.java`、`filter_isotopefinder/IsotopeFinderModule.java`、`featdet_adapchromatogrambuilder/ModularADAPChromatogramBuilderModule.java`、`featdet_chromatogramdeconvolution/minimumsearch/MinimumSearchFeatureResolverModule.java`、`io/export_features_gnps/fbmn/GnpsFbmnExportAndSubmitModule.java`、`io/export_features_csv/CSVExportModularModule.java`。**java 根目录 v3 为 `src/main/java/…`、v4 为 `mzmine-community/src/main/java/…`** |
| O22 | 源码 `GnpsFbmnExportAndSubmitParameters.java`（v4.11.15） | 同上 | 同 tag `.../io/export_features_gnps/fbmn/` | 默认：Filter rows `MS2_OR_ION_IDENTITY`（不是 `ONLY WITH MS2`）；Feature intensity `Area`；CSV export `SIMPLE`（comprehensive 是另一枚举值）；Open folder false |

## 2. `[论文]` 来源（方法与书目层已核实；正文数值本轮未复核）

| # | 题名 / 作者 / 年份 | DOI | 书目事实 | 状态 |
|---|---|---|---|---|
| P1 | *MZmine 2: modular framework for processing, visualizing, and analyzing mass spectrometry-based molecular profile data*；Pluskal T, Castillo S, Villar-Briones A, Orešič M；2010 | `10.1186/1471-2105-11-395` | BMC Bioinformatics 2010-07-23，**vol 11, 395**；PMID **20650010**，PMC2918584 | 书目层已核实 |
| P2 | *Integrative analysis of multimodal mass spectrometry data in MZmine 3*；Schmid R, Heuckeroth S, Korf A, Smirnov A 等；2023 | `10.1038/s41587-023-01690-2` | Nat Biotechnol 2023 Apr，**vol 41, 447–449**；**PMID 36859716**；PMC10496610 | 书目层已核实 |
| P3 | *Reproducible mass spectrometry data processing and compound annotation in MZmine 3*；Heuckeroth S, Damiani T, Smirnov A, Mokshyna O 等；2024 | `10.1038/s41596-024-00996-y` | Nat Protoc 2024 Sep，**vol 19, 2597–2641**；PMID **38769143** | 书目层已核实 |

> **PMID 更正记录（仅记录，本轮不改任何既有文件）**：`skills/software-params/mzmine/schmid-2023-mzmine3/evidence.md`
> 原写 PMID `36747090`，该号对应 *Systemic sclerosis gastrointestinal dysmotility…*（Nat Rev Rheumatol 2023;19:166-181,
> DOI 10.1038/s41584-022-00900-6）；**Schmid 2023 的真实 PMID 为 36859716**（DOI 与 PMC10496610 与原文一致，只有 PMID 错）。
> 该处已由主代理在推理阶段独立复核并更正为 36859716；本手册引用正确 PMID，**未修改该文件**。

论文数值的引用纪律：P1 表 1 的 RANSAC 设置（迭代 5000、最少点 20%、阈值 4 s、非线性模型）与本地 legacy 分支
写死的值（2000 / 0.2 / 0.15 / linear=false）**不同**，且论文值属**实验设置**，既非程序默认也非推荐值。
P2 的 Supplementary Code S1 三个液相批次示例值与 P3 的正文建议都**不得**当作程序默认。

## 3. 取证件情况（如实记录缺口）

- 调查子代理的取证件在 `outputspace/20261218_111029_634698/scripts/` 下**未留下 MZmine 专属子目录**
  （本轮 `find`/`ls` 实查：该目录下存在 `openms_05/`、`thermorawfileparser_evidence/`、`identification_*`、
  `pathway_enrichment_*`、`statistics_*`、`srcdump/`、`probe02/`、`web02/` 等，**没有 `mzmine_*` 目录**；
  全仓库 `find -iname "*mzmine*"` 只命中 `reports/04_ms_preprocessing_mzmine.md` 一个文件）。
- 因此本手册的 `[官方]` 依据**只能引报告 §2 记录的 URL 与版本**，**未能附本地下载件**。
  这是取证件归档缺口（不是来源缺失）；若需离线复核，请按 §1 的 URL 重新取源。
- 与下发的 29 份手册共用的取证件：`scripts/tool_snapshot.json`（29 个公开工具名与 MCP 参数快照）本轮**已实读使用**。

## 4. 未核实项与原因（逐条）

1. **[未核实] 4.11.15 上本地手写 XML 的 IsotopeFinder 实际加载结果**。官方 legacy 名称映射逻辑在
   `IsotopeFinderParameters.java` 中存在（O18），但本轮**禁止执行真实 MZmine**，无法确证 `m/z tolerance`、
   `Maximum charge` 是否被采纳、`Algorithm` 是否缺省为 Automatic、以及结果分布是否变化
   （官方 `getVersionMessage` 明确「Results therefore differ」）。**这是本入口最需要提醒的未验证点。**
   治理建议（写进 `SKILL.md`）：B 必须核对每次运行的 `{label}_parameters.json` **observed 段**。
2. **[未核实] GridMass / RANSAC 的官方默认数值**：`Min-max width time (min)`、`Smoothing time (min)`、
   `Smoothing m/z`、`False+: Intensity similarity ratio`、`RANSAC iterations` 等**未从官方源码取得**；
   MOA docstring 中「官方默认 0.05」「官方默认 0.5」「官方默认（mz_tolerance）0.1」的表述本轮**未核实**
   （其中 `0.1` 的出处是本地对 4.7.30 jar 的字节码观察，见 `mzmine.py:50-53` 注释 `GRIDMASS_MZ_TOLERANCE`）。
   ⇒ 手册中这些格子写「未核实」，只给本地默认，**不写成官方默认**。
3. **[未核实] MZmine 2 / `v2.53` 源码路径**：raw.githubusercontent 两个猜测路径均 404，随后 api.github.com
   触发匿名速率限制 → MZmine 2 的参数命名空间（`net.sf.mzmine.*`）与批处理格式属**推断**，未代码核实。
4. **[未核实] v4.7.x 存在性与 `--ignore-parameter-warnings` 行为**：官方 tags 窗口未见 4.7.x（最新 v4.11.15），
   该选项官方标注「Available since 4.6.14」；本地代码注释引用的精确版本号（4.7.30 / 4.3 等）**无法用官方渠道复核**。
5. **[未核实] 本入口的任何真实运行结果**：耗时、内存、噪声水平适配效果、4.11+ 许可拦截在本机的实际表现，
   全是代码路径 + 官方文档的静态推断（本轮亦禁止执行）。
6. **[未核实] 官方"数字默认"的可得性边界**：官方文档正文只给「起点/推荐区间」，数字默认取自官方源码；
   源码亦为 `null` 的项（ADAP `Minimum absolute height`、Join 的 m/z 与 RT 权重、`RTTolerance` 数值）
   **没有可引用的官方数字默认**——已按此标注，未编造。
7. **[未核实] 方法论文正文/补充材料数值**：P1–P3 只核实到书目层；论文正文与 Supplementary Data 的具体数值本轮未复核。
   既有论文卡（`skills/software-params/mzmine/*`、`skills/lcms-untargeted/mzmine3-*`）自标
   「历史摘录、未重新核实」。
8. **[未核实] `GnpsFbmnExportAndSubmitModule` 在 v3.9.0 上的对应参数默认**：只核实了两 tag 都存在该模块（O21）
   与 v4.11.15 的参数默认（O22），v3.9.0 的默认未核。
9. **未取得**：MZmine 2 及 v2.53 的源码/参数默认（见 3）；以及取证件归档（见 §3）。

## 5. 与调查报告 / 主代理复核要点的一致性

- 本手册与 `reports/04_ms_preprocessing_mzmine.md` **无实质不一致**。以下为按要求固化进手册的要点，均与复核记录一致：
  1. MCP 参数 3 个；`workflow` 是唯一选择器，`legacy` 为默认（GridMass + RANSAC），`official` 为
     ADAP + MinimumSearch + IsotopeFinder/Grouper + Join + gapfill（可加 GNPS FBMN 导出）；
     `official` 收到 legacy 专属参数的非默认值会在执行前报错（「不消费却改成非默认值」）。
  2. 本地手写 MZmine 批处理 XML 再调上游官方 CLI `mzmine -batch <file>.mzbatch`，**无自研算法**；
     MOA 自实现只覆盖 XML 构造、参数三段审计、产物校验、源头信号并列事实。
  3. 本机**未发现可执行 `mzmine`/`MZMINE_PATH`**（本轮再次实测确认）；`requires_external_runtime=true`。
  4. 实现实际产出 `*_quant_full.csv`（MS1 全量 + 配对 MS2 双视图、共享 ID 空间），而 catalog
     `conditional_outputs` 只登记 `mgf_file` → 手册写明**以实际产物为准**（此为 catalog 目录缺项，**未改 catalog**）。
  5. **不校验输入谱型**（与 XCMS/OpenMS 同类），谱型前提一句话 + 指向 `convert_raw_to_mzml_msconvert`。
  6. 版本漂移（4.11.15 的 `parameter_version 2` 与 legacy 名称映射）**标 `[未核实]`**，未写成结论。
  7. 官方默认数值本轮未从官方渠道核实的（GridMass/RANSAC 等）**不写成官方默认**；能确认的本地默认按代码写。
- 手册未修改任何既有文件；`skills/software-params/mzmine/schmid-2023-mzmine3/evidence.md` 的 PMID 更正由主代理完成，
  本手册只引用正确的 **36859716**。
- 手册未改 `src/`、`plan/`、`agent_b/`、`agent_c/`、`web_frontend/`、`tests/`、台账、工具描述/schema；未提交 Git；
  未执行真实 MZmine；未调用模型 API。
