# `ms_preprocessing_openms` — 查证附录（evidence）

> 状态更新（2026-12-23）：下方 `src/tools/OpenMS.py` 的别名说明记录的是迁移前源码。
> 该顶层转接文件现已迁出正式源码目录；当前实现仍位于 `src/tools/ms_preprocessing/openms.py`，
> 新版 MCP 入口继续调用该实现。迁移前文件副本保存在第三批备份的 `retired/` 目录。

- 用途：`SKILL.md` 的完整来源题录、代码/文档定位、逐条未核实原因。**B 不读本文件**
  （`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`），B 必须知道的要点都已在 `SKILL.md` 正文。
- 建设日期：2026-12-18（北京时间）。
- 口径：`outputspace/20261218_111029_634698/建设口径卡.md`；调查报告：`reports/05_ms_preprocessing_openms.md`（383 行，已复核）；
  复核结论：`复核记录.md`「05 · ms_preprocessing_openms」一节（结论：通过）。
- 取证件目录：`outputspace/20261218_111029_634698/scripts/openms_05/`（18 个官方页/XSD）。
- 本轮只写 `skills/official-tools/ms_preprocessing_openms/{SKILL.md,evidence.md}`。未改任何其他文件、
  未改工具描述/schema、未提交 Git、**未执行任何 OpenMS/TOPP 程序**、未调用模型 API。

## 0. 本轮重新核实的代码事实（独立核对，未直接引用报告）

| 断言 | 本轮核对方式 | 结果 |
|---|---|---|
| 唯一实现 `openms.py::data_preprocessing_openms_impl`，签名 `threads=4, mass_error_ppm=10.0, noise_threshold_int=10.0, chrom_peak_snr=3.0, chrom_fwhm=5.0, min_fwhm=1.0, max_fwhm=60.0, signal_to_noise=0.0, charge_upper_bound=3, openms_path=""` | 实读 `src/tools/ms_preprocessing/openms.py:541-555` | 一致 |
| MCP 只暴露 `input_dir`/`output_dir`/`parameters` 3 个参数 | 实读 `src/mcp_server/registrations/frontdoors.py:80-82`（`ms_preprocessing_openms_tool`）与 `:64-67`（`_preprocessing`） | 一致 |
| 单一路由、无选择器 | 读 `src/tool_catalog.json` 该条目：`dispatch.selector_parameters: []`，`routes[0].when: {}` | 一致 |
| `parameters` 内 12 个键 | 上列 12 个键名（`input_dir`、`output_dir`、`threads`、`mass_error_ppm`、`noise_threshold_int`、`chrom_peak_snr`、`chrom_fwhm`、`min_fwhm`、`max_fwhm`、`signal_to_noise`、`charge_upper_bound`、`openms_path`） | 一致 |
| 固定 6 步链，不含 `MapChromatogramsFilter`/`Decharger` | 实读 `openms.py:617-704` 脚本原文（`PeakPickerHiRes` `:645`、`FileConverter` `:651`、`FeatureFinderMetabo` `:656`、`MapAlignerPoseClustering` `:681`、`FeatureLinkerUnlabeledQT` `:690`、`TextExporter` `:698`） | 一致 |
| `PeakPickerHiRes` 无条件执行、不传 `-force` | `openms.py:645-649`；全文件 `grep -n "force"` **零命中**；`grep -n "_mzml_spectrum_types"` 仅命中定义 `:355` 与另一函数 `:880` | 一致 |
| 本入口不写 `_provenance/` | `grep` 全文件无 `write_measurement_provenance`；对照 `xcms.py:566`、`mzmine.py:824` 均有 | 一致 |
| 本机 6 个 TOPP 二进制都不存在 | `which PeakPickerHiRes FileConverter FeatureFinderMetabo MapAlignerPoseClustering FeatureLinkerUnlabeledQT TextExporter` → 全部 no（exit 6） | 一致 |
| `limitations` 只有通用 readiness 一句；`primary_output` 无 `contract_note` | 实读 `src/tool_catalog.json` 该条目 | 一致 |

## 1. 归属划分（写手册时的身份基准）

| 层 | 归属 |
|---|---|
| `register_preprocessing_frontdoors` / `*_tool` 包装 / `_dispatch` 与 `inspect.signature().bind` 校验 / `_format_tool_result` / `_write_consensus_feature_table` / XML→CSV 字段契约 / 样本身份恢复 / 「至少 2 个 mzML」 / 产物计数与非空校验 | **MOA 自有**（`[本地]`，非 OpenMS 官方行为） |
| 6 个可执行文件及其算法、参数名/默认值/取值域 | **上游官方软件 OpenMS/TOPP**（`[官方]`）；本入口不重写任何算法 |
| 「先拾峰→再找特征→再对齐→再链接→再导出」这条 6 步链本身 | **MOA 自有固定流程**；官方只按职能给工具分类并给「可能的前驱/后继」 |

## 2. `[官方]` 来源（全部 2026-12-18 访问；下载件在 `scripts/openms_05/`）

| # | 条目 | URL / 本地文件 | 本轮定位到 |
|---|---|---|---|
| S1 | `TOPP_PeakPickerHiRes` | `t_TOPP_PeakPickerHiRes.html`；<https://archive.openms.de/openms/Documentation/nightly/latest/html/TOPP_PeakPickerHiRes.html> | 页首 `Version: 3.7.0-pre-nightly-2026-12-16, Revision b21d988`；`algorithm:signal_to_noise` **0.0**；`spacing_difference_gap` 4.0、`spacing_difference` 1.5、`missing` 1、`ms_levels` []（空=auto）、`report_FWHM` false、`allow_missing_flank` false；`SignalToNoise:win_len` 200.0 Thomson、`bin_count` 30、`min_required_elements` 10、`max_intensity` -1、`auto_mode` 0、`noise_for_empty_window` 1e20；顶层 `processOption` inmemory、`threads` 1、**`force` false**。正文原文「…applying the algorithm to already picked data results in an error message and program exit **or corrupted output data**. Advanced users may skip the check for already centroided data using the flag `-force`…」；适用高分辨（Orbitrap/FTICR）、不适用低分辨、不适用于色谱图；示例表 Q-TOF `signal_to_noise` 2 / LTQ Orbitrap 0（**示例起点，非建议值**） |
| S2 | `TOPP_FeatureFinderMetabo` | `t_TOPP_FeatureFinderMetabo.html`；<https://archive.openms.de/openms/Documentation/nightly/latest/html/TOPP_FeatureFinderMetabo.html> | `-in` 要 **Centroided mzML**；`common:noise_threshold_int` **10.0**（「Intensity threshold below which peaks are regarded as noise」）、`common:chrom_peak_snr` **3.0**、`common:chrom_fwhm` **5.0**（秒）；`mtd:mass_error_ppm` **20.0**（「Peaks within three times this value of the centroid m/z of a mass trace can extend it」）；`epd:min_fwhm` **1.0**、`epd:max_fwhm` **60.0**（原文「Ignored if parameter width_filtering is off or auto」）、`epd:width_filtering` fixed、`epd:scan_time` 0.0、`epd:masstrace_snr_filtering` false、`epd:enabled` true；`ffm:charge_upper_bound` **3**、`ffm:charge_lower_bound` 1、`ffm:enable_RT_filtering` true、`ffm:isotope_filtering_model` 默认 5% RMS 模型、`ffm:mz_scoring_13C` false；3.7 新增 `isotope_filtering_missing_traces`/`mz_scoring_trace_uncertainty`/`mz_scoring_min_ppm`/`isotope_rt_overlap_reference`/`min_isotope_rt_overlap` |
| S3 | `TOPP_MapAlignerPoseClustering` | `t_TOPP_MapAlignerPoseClustering.html`；同名 nightly URL | `algorithm:max_num_peaks_considered` **1000**（-1=全部）；`superimposer:mz_pair_max_distance` 0.5、`num_used_points` **2000**、`max_shift` **1000.0** 秒（双向）；`pairfinder:distance_RT:max_difference` 100.0 秒、`distance_MZ:max_difference` 0.3（单位由 `unit` 定，默认 Da）；`peak_selection:method` **spread**（官方注明 `intensity` = 「the selection of OpenMS 3.6 and earlier」→ 3.7 行为变更）；`-reference:index` 0=自选参考 |
| S4 | `TOPP_FeatureLinkerUnlabeledQT` | `t_TOPP_FeatureLinkerUnlabeledQT.html`；同名 nightly URL | `distance_RT:max_difference` 100.0 s、`distance_MZ:max_difference` 0.3 Da、`nr_partitions` 100、`noID_penalty` 0.0、`ignore_charge` false、`ignore_adduct` true；**本入口不传任何 `-algorithm:*`** |
| S5 | `TOPP_FeatureLinkerUnlabeled`（**本入口不使用**，用于区分） | `t_TOPP_FeatureLinkerUnlabeled.html` | 与 QT 同名不同义（有 `second_nearest_gap`，无 `nr_partitions`/`noID_penalty`）。MOA 的 `peak_group_alignment_openms_impl`（非公开）调的是它；**手册不得混写** |
| S6 | `TOPP_TextExporter` | `t_TOPP_TextExporter.html`；同名 nightly URL | consensusXML 输入输出**多段 TSV**：首列行类型 `MAP / CONSENSUS / …`，`MAP` 行含 `id, filename, label, size`，`CONSENSUS` 行含 `rt_cf, mz_cf, intensity_cf, charge_cf, width_cf, quality_cf, rt_X0, mz_X0, …`，**缺失子特征写 `nan`**；`-out_type` 默认按扩展名；`-no_ids`、`-feature:add_metavalues`（默认 -1）、`-consensus:centroids/elements/features` 本入口均未传 |
| S7 | `TOPP_FileConverter` | `t_TOPP_FileConverter.html`；同名 nightly URL | `-in`/`-out` 必填，`-in_type`/`-out_type` 默认按扩展名。**本入口只用到 mzML→mgf 一条** |
| S8 | OpenMS 用户文档 · TOPP Tools | `om_getting-started_topp-tools.html`；<https://openms.readthedocs.io/en/latest/getting-started/topp-tools.html> | `-in/-out/-ini/-write_ini/--help/--helphelp` 通用接口；feature/consensusXML 概念定义 |
| S9 | OpenMS 用户文档 · Picking Peaks | `om_getting-started_types-of-topp-tools_picking-peaks.html` | 该页教程演示的是 `PeakPickerWavelet`（低分辨），其参数（`peak_width`、`estimate_peak_width`、`fwhm_lower_bound_factor`）**不可套到 HiRes**；页面标题标注 3.6.0 |
| S10 | OpenMS 用户文档 · Feature Detection | `om_getting-started_types-of-topp-tools_feature-detection.html` | FeatureFinder 族「extract the features from profile data or centroided data」；**该页未讲 FeatureFinderMetabo**，不能当 Metabo 参数来源 |
| S11 | OpenMS 用户文档 · Map Alignment | `om_getting-started_types-of-topp-tools_map-alignment.html` | PoseClustering「star-wise alignment…**linear transformation (shift and scaling)**」，适用 feature maps 与 peak maps |
| S12 | OpenMS 用户文档 · Feature Grouping | `om_getting-started_types-of-topp-tools_feature-grouping.html` | 「label-free quantitation … This algorithm assumes that **the retention time axes of all input maps are very similar**. To correct for retention time distortions, please have a look at Map alignment」 |
| S13 | OpenMS 用户文档 · File Handling / File Formats | `om_getting-started_types-of-topp-tools_file-handling.html`、`t_fileformats.html` | 「The TOPP tools read spectra from the HUPO-PSI mzML format」；3.6 起 XML 格式可压缩读写（idXML/trafoXML 不能写压缩、MGF/文本不能被压缩读）→ 与本入口相关的是本入口 `find`/`glob` **只匹配裸 `.mzML`** |
| S14 | `TOPP_MetaboliteAdductDecharger`（**本入口不使用**） | `t_MAD.html` | 用于确认「加合物/电荷去卷积是额外一步、本入口未做」；`charge_max` 3、`charge_min` 1、`q_try` feature（默认不估电荷）；参考 Bielow 2010 |
| S15 | `ConsensusXML_1_7.xsd`（官方 schema，develop） | `c17.xsd`；<https://github.com/OpenMS/OpenMS/raw/develop/share/OpenMS/SCHEMAS/ConsensusXML_1_7.xsd> | `consensusElement`：`id`(xs:ID，注解「values are typically prefixed with `e_`」)、`centroid`(rt/mz/it 必填)；`element`：`map`(unsignedInt)、`id`、`rt`、`mz`、`it` 必填，`charge` 缺省 0；`map`：`name` 必填、`id` 必填、`unique_id` 可选 |
| S16 | `FeatureXML_1_9.xsd`（官方 schema，develop） | `f19.xsd`；<https://github.com/OpenMS/OpenMS/raw/develop/share/OpenMS/SCHEMAS/FeatureXML_1_9.xsd> | `position` 恰 2 个，注解「**Dimension 0 for retention time and 1 for m/z**」 |
| S17 | OpenMS 官方 `llms.txt` | `openms_llms.txt`；<https://openms.de/llms.txt> | 官方文档索引；确认 OpenMS-lib 引用为 Pfeuffer 2024 |

**未取得的官方资料**：OpenMS **3.5.x 的版本化文档**（`archive.openms.de/.../release/3.5.0/...`、`openms.de/doxygen/3.5.0/...` 均 404；
3.4.x/3.3.x 同样 404），只有 nightly（=3.7.0-pre-nightly）可访问。本地代码 docstring 自称「对照本机 OpenMS 3.5.0
（`-write_ini` 导出的官方参数）」（`openms.py:25-27, 562-568`）→ 「本地 3.5 默认 = 3.7 nightly 默认」**只有部分证据**
（仅覆盖本入口真正传出的参数）。**因此 `SKILL.md` 表格的「上游默认」列按 3.7.0-pre-nightly 写。**

## 3. `[论文]` 来源（题录经 Crossref / NCBI E-API 核对）

| # | 题名 | 作者 | 年份 | DOI / PMID / PMC | 类别与定位 |
|---|---|---|---|---|---|
| P1 | *OpenMS 3 enables reproducible analysis of large-scale mass spectrometry data* | Pfeuffer J, Bielow C, Wein S, Jeong K, Netz E, Walter A, et al. | 2024-02-16 | **10.1038/s41592-024-02197-7**；Nat Methods **21:365-367** | 当前 OpenMS 3 的官方引用（各 TOPP 页页首「To cite OpenMS」即此篇） |
| P2 | *OpenMS – An open-source software framework for mass spectrometry* | Sturm M, Bertsch A, Gröpl C, et al. | 2008-03-26 | **10.1186/1471-2105-9-163**；PMID 18366760；PMC2311306 | PMC 全文已取回。示例代码段用 `TopHatFilter` + `PeakPickerCWT`，原文「**no parameters are explicitly set**, so the default parameters are used」→ 论文未给可迁移的拾峰数值 |
| P3 | *Automated Label-free Quantification of Metabolites from LC–MS Data* | Kenar E, Franken H, Forcisi S, et al. | 2014-01 | **10.1074/mcp.M113.031278**；Mol Cell Proteomics **13:348-359**；PMID 24176773；PMC3879626 | PMC 全文已取回 = FeatureFinderMetabo 原始方法。定位：①强度相关的异方差高斯噪声模型；②「**remove peaks that do not exceed a user-defined intensity threshold**」→ `noise_threshold_int` 语义；③LOWESS 窗宽为「Δt₀.₅ 内可覆盖的**轨迹峰数**」，由扫描间隔换算 → `chrom_fwhm`/`scan_time` 联动依据；④**同位素组装用 SVM 分类器**；⑤「reconstructs the isotopic patterns of multiple adduct ions of one analyte as **individual features** rather than aggregating them」→ **加合物不在本步合并**（呼应本入口不做 adduct deconvolution）；⑥仿真是 σ_m/z = **10 与 40 ppm**、R=20000、扫描间隔 0.25 s、500 代谢物、100–1000 m/z、25 min 梯度 → **仿真设置，不是官方推荐容差** |
| P4 | *OpenMS: a flexible open-source software platform for MS data analysis* | Röst HL, Sachsenberg T, Aiche S, et al. | 2016-08-30 | **10.1038/nmeth.3959**；Nat Methods **13:741-748**；PMID 27575624 | 题录已核。**全文未取回**（无 PMC 记录）。现有 `skills/software-params/openms/rost-2016-openms2/evidence.md` 的教程参数表（chrom_fwhm 8.0、`max_num_peaks_considered` −1、`num_used_points` 10000、`mz_pair_max_distance` 0.005、对齐 20 s/20 ppm、链接 40 s/20 ppm）**属未核实历史摘录，不得进 `SKILL.md` 的默认值或推荐值栏** |
| P5 | *A geometric approach for the alignment of LC–MS data* | Lange E, Gröpl C, Schulz-Trieglaff O, et al. | 2007-07 | **10.1093/bioinformatics/btm209**；Bioinformatics **23:i273-i281** | 位姿聚类算法来源；MapAlignerPoseClustering 官方文档正文点名该 DOI。全文未取 |
| P6 | *An automated pipeline for high-throughput label-free quantitative proteomics* | Weisser H, Nahnsen S, Grossmann J, et al. | 2013-04-05 | **10.1021/pr300776t**；J Proteome Res **12:1628-1644**；PMID 23391308 | PeakPickerHiRes 与 FeatureLinkerUnlabeledQT 官方页的 Reference。**全文未取回** |
| P7 | *Optimal Decharging and Clustering of Charge Ladders Generated in ESI-MS* | Bielow C, Ruzek S, Huber CG, Reinert K | 2010-03-25 | **10.1021/pr100177k**；J Proteome Res **9:2688-2695** | MetaboliteAdductDecharger 来源，**本入口不用**；为说明「电荷/加合物去卷积不在本入口」而记录。全文未取 |

## 4. `[本地]` 来源与逐条定位

| 事实 | 定位 |
|---|---|
| 注册与 description | `src/mcp_server/registrations/frontdoors.py:150-158`（循环 `("xcms",…),("mzmine",…),("openms",…)`，名字 `f"ms_preprocessing_{software}"`） |
| MCP 包装签名（3 个参数） | `frontdoors.py:80-82`；`_preprocessing` `:64-67` |
| `parameters` 不得覆盖 `input_dir`/`output_dir` | `frontdoors.py:24-28`（`_arguments`，否则 `ValueError`） |
| producer 签名 `bind` 校验 | `frontdoors.py:18-22`（`_invoke`，`inspect.signature(producer).bind(**arguments)`） |
| `output_dir` 必须已存在 | `frontdoors.py:50`（`resolve_run_dir`）；`src/mcp_server/registrations/_result.py:144-151` |
| 目录条目（单一路由、`requires_external_runtime`、`resource_parameters=["openms_path"]`、`limitations` 一句） | `src/tool_catalog.json` 的 `ms_preprocessing_openms` 条目 |
| 6 步脚本原文（`PeakPickerHiRes`/`FileConverter`/`FeatureFinderMetabo`/`MapAlignerPoseClustering`/`FeatureLinkerUnlabeledQT`/`TextExporter`） | `openms.py:617-704`（`cmd = f"""…"""`；6 个工具分别在 `:645/:651/:656/:681/:690/:698`） |
| 输入扫描 `sorted(glob.glob(input_abs + "/*.mzML"))`；0 个 `FileNotFoundError`；<2 个 `ValueError` | `openms.py:602-608`；脚本侧同条件 `find "$input_dir" -maxdepth 1 -name "*.mzML" -print0 \| sort -z` |
| `PeakPickerHiRes` 无条件执行、不传 `-force` | `openms.py:645-649`；全文件 `force` 零命中 |
| 谱型检查只在 `peak_picking_openms_impl` | `_mzml_spectrum_types` 定义 `openms.py:355-378`，唯一调用 `:880`（`peak_picking_openms_impl`，非公开入口） |
| 失败包装（末 3000 字 stdout/stderr） | `openms.py:709-727`；`subprocess.run(..., capture_output=True, check=True)` |
| 产物校验（featureXML / aligned / trafo 计数与非空；consensusXML 非空 + `mapList/@count`；`feature_table.csv` 非空） | `openms.py:729-753` |
| `_write_consensus_feature_table`（列 `feature_id, mz, rt_med, charge, <样本列>`；缺失写 `float("nan")`） | `openms.py:113-185`（`nan` 在 `:169`） |
| 样本身份恢复（`map/@name`，`UNKNOWN` 时用 `unique_id`→`fm_<id>`；去 `_aligned.featureXML` 包装；重复即 `ValueError`） | `openms.py:130-159` |
| `_mkdir -p` 先建 6 个子目录（失败也残留） | 脚本 `openms.py:633` |
| 本入口不写 `_provenance/` | 全文件无 `write_measurement_provenance`；对照 `xcms.py:566/1780`、`mzmine.py:824/981` |
| `src/tools/OpenMS.py` 只是别名 | `OpenMS.py:1-27`（替换 `sys.modules[__name__]`） |
| `_OPENMS_DOCKER_IMAGE` 仅信息性常量、不自动调 docker | `openms.py:43-46` |
| 能力探测只看二进制存在性与 `--help` 退出码，不解析版本号 | `plan/runtime_capabilities.py:320-321`（`_OPENMS_BINARIES` = 本入口 6 个二进制）、`:397-418`（`_openms_capability`） |
| 本机 6 个二进制都不存在 | 本轮 `which …` 实测全空（exit 6） |

### 4.1 与服务描述不一致的登记（仅登记，未改）

- `web_frontend/backend/mcp_capabilities.py:27` 的 `_SKELETONS["ms_preprocessing_openms"] = ("OpenMS input/output plugins",)`
  与真实 6 工具链描述**不一致**（疑似旧插件式入口遗留文案）。复核记录已确认，属 web_frontend 台账范围。
- `src/tool_catalog.json` 该条目的 `limitations` 未记录实际硬约束（≥2 mzML、需 profile、产物不是矩阵、不写 `_provenance`）；
  `primary_output` 无 `contract_note`（两个 00 入口都有）。
- `src/type_planner.py:41-46` 的 `centroided_mzml_directory` / `openms_spectrometry_directory` 兼容映射**无任何 producer 产出**
  （全仓 grep 仅命中该文件）→ 「已质心化谱能否送进本入口」在类型层目前是空转的。

## 5. 逐条未核实项与原因

1. **OpenMS 3.5.0（本地注释指向的版本）版本化官方文档**：release/doxygen URL 均 404，只有 nightly（3.7.0-pre-nightly）可访问
   ⇒ 「3.5 与 3.7 默认值逐项一致」只有部分证据（仅覆盖本入口传出的参数）。
   **另**：`epd:width_filtering`、`epd:scan_time`、`ffm:isotope_filtering_model` 等本入口未传但走官方默认的参数，其 3.5 值未被版本化文档直接确认。
2. **完整 6 步链在真实全量样本上的端到端运行尚未系统实测**（已验证 OpenMS 3.6.0 TOPP 命令行工具存在且可正常调用）：已质心化 mzML 会报错还是产出损坏、6 步链在真实数据上的耗时/内存/结果、
   `-threads 4` 在哪些工具上实际并行、`threads` 是否改变浮点聚合顺序 ⇒ 全部是代码路径 + 官方文档的**静态推断**。
3. **PeakPickerHiRes 官方示例表的完整上下文**（图注 / 原始实验说明）未取；只取到「Q-TOF 2 / LTQ Orbitrap 0」示例值本身。
4. **Röst 2016（P4）与 Weisser 2013（P6）全文未取回**：Röst 2016 无 PMC 记录（elink 无 `pubmed_pmc` 链接）；
   Weisser 2013 只核到题录/PMID ⇒ 两篇论文中的任何数值（含既有 `rost-2016-openms2/evidence.md` 的表）未核实。
5. **Kenar 2014 补充材料未取**（supplemental Table S5 / Fig. S3、与 XCMS+CAMERA 的对比细节）；正文已取。
6. **Lange 2007（P5）与 Bielow 2010（P7）全文未取**，只核题录。
7. **搜索引擎交叉核对未做**：调查轮 `web_search` 返回 `Authentication Fails … api key is invalid`（主代理复核时同样失败），
   所有取证改为 curl 直取官方站点 / Crossref / NCBI E-API（成功）⇒ **没有**用搜索引擎核对是否有更新的官方页或已知 issue
   （例如 3.7 `peak_selection` 变更的 issue 编号）。
8. **运行环境归属**：无法确认哪台机器会真正运行本入口（本机无 OpenMS）⇒ 运行时要求只能写「6 个可执行文件 + 版本由部署方保证」。

## 6. 与调查报告 / 既有技能的一致性

- **与 `reports/05_ms_preprocessing_openms.md` 无实质冲突**。`SKILL.md` 按建设口径卡压缩为 60–120 行并只写 B 决策所需，
  故省去报告中的长段论证（如 `.featureXML` 名恢复的 `MN` 细节、`type_planner` 死类型的完整阐述）——这些留在本文件 §4。
- **一条与报告表述不同的地方（已在正文写清）**：报告 §2 把 `TextExporter` 列入「`threads` 传给 5 个工具」的正确计数，
  而 §1.3 的脚本原文显示 `TextExporter` **不传** `-threads`；`SKILL.md` 按代码事实写「传给 5 个工具；TextExporter 不传」（与报告 §3.1 一致）。
- **复核记录两处登记已在正文体现**：①00→01 的 profile 前提完全靠调用方显式 `peak_picking=false`，本入口不兜底
  （正文 §3.2，并指向 `convert_raw_to_mzml_msconvert` 手册）；②本入口不写 `_provenance/`（正文 §3.9）；
  ③必须写明所依据的官方版本为 3.7.0-pre-nightly（正文 §4 首条与 §5）。
- **既有 `skills/software-params/openms/*` 三篇论文卡**未被引用为参数来源，也未改动；
  `SKILL.md` 只把 Kenar 2014 / Sturm 2008 / Weisser 2013 / Lange 2007 / Pfeuffer 2024 作为文献层列入 §5。
- **未改动**：`src/`、`plan/`、`agent_b/`、`agent_c/`、`web_frontend/`、`tests/`、任何台账；未改工具描述或 schema
  （`tests/test_b_mcp_exposure.py` 的 29 个工具名与 19 个 schema 哈希保持不变）；未提交 Git。
