---
name: ms_preprocessing_openms
kind: tool_documentation
description: ms_preprocessing_openms 的 B 参数决策参考——MOA 自有 6 步 OpenMS/TOPP 固定链的参数契约、本地默认与官方默认的差异；来源为上游官方文档/官方 XSD 与 MOA 本地实现契约。
tools:
  - ms_preprocessing_openms
---

# ms_preprocessing_openms — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

## 1. 谁在算

- 公开入口 `ms_preprocessing_openms` → 包装 `src/mcp_server/registrations/frontdoors.py::ms_preprocessing_openms_tool`
  → 派发 `_dispatch` → 唯一实现 `src/tools/ms_preprocessing/openms.py::data_preprocessing_openms_impl`。测试与正式流程直接使用此模块。**[本地]**
- 后端：**上游官方软件 OpenMS / TOPP 6 个可执行文件**（`PeakPickerHiRes`、`FileConverter`、
  `FeatureFinderMetabo`、`MapAlignerPoseClustering`、`FeatureLinkerUnlabeledQT`、`TextExporter`）；
  MOA 不重写任何算法，只拼 bash 脚本并做本地校验。**[本地]+[官方]**
- `requires_external_runtime=true` 的真实含义：这 6 个二进制必须在 `openms_path` 或系统 `PATH` 上存在。
  运行前请以运行时能力探测结果为准（当前服务器已通过独立环境安装 OpenMS 3.6.0 TOPP 命令行工具并链接到 `moa/bin`）。**[本地]**
- 可达分支：**1 条**。`dispatch.selector_parameters=[]`、`when {}`，**没有任何选择器**（无 `operation`/`backend`/`run_mode`）。**[本地]**
- 归属划分：6 个可执行文件及其参数语义属上游 **[官方]**；「固定成这条链、对齐/链接阶段不暴露参数、本地校验、
  矩阵归一」属 MOA 自定义流程 **[本地]**——**不要**把这条链说成官方功能。

## 2. 参数

MCP 只暴露 3 个顶层参数：`input_dir`（str，必填）、`output_dir`（str，必填）、`parameters`（dict|null）。
**所有 OpenMS 参数必须放进 `parameters`，键名须是 producer 签名里的名字**（否则 `inspect.signature().bind` 抛 `TypeError`）；
`parameters` 内 **12 个键**，全部如下表。**[本地]**

| 参数（`parameters` 内键名） | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `threads` | **4** | **1**（0=全部核） | **不一致**（本地 4 vs 官方 1）。传给 5 个工具的 `-threads`；TextExporter 不传 |
| `mass_error_ppm` | **10.0** | **20.0** | **不一致**（本地更严）。FFMetabo `-algorithm:mtd:mass_error_ppm`。官方释义：质量轨迹 m/z 的期望标准差，落在质心 m/z 三倍该值内的峰可延伸轨迹 |
| `noise_threshold_int` | 10.0 | 10.0 | 一致。`-algorithm:common:noise_threshold_int`。**绝对强度**阈值，不是相对基峰百分比 |
| `chrom_peak_snr` | 3.0 | 3.0 | 一致。`-algorithm:common:chrom_peak_snr`。一条**质量轨迹**的最小信噪比（层次与 `signal_to_noise` 不同） |
| `chrom_fwhm` | 5.0（秒） | 5.0（秒） | 一致。`-algorithm:common:chrom_fwhm`。期望色谱峰宽，用于平滑窗估算，**不是硬过滤** |
| `min_fwhm` | 1.0（秒） | 1.0（秒） | 一致。`-algorithm:epd:min_fwhm`。官方注明「`width_filtering` 为 off/auto 时被忽略」；本入口走官方默认 `fixed` ⇒ **生效** |
| `max_fwhm` | 60.0（秒） | 60.0（秒） | 一致。`-algorithm:epd:max_fwhm`。同上，是**硬上界** |
| `signal_to_noise` | 0.0 | 0.0 | 一致。PeakPickerHiRes `-algorithm:signal_to_noise`；**0.0 = 禁用 SNR 估计，拾取全部信号**。官方示例给 Q-TOF 2 / LTQ Orbitrap 0，那是**找参数的起点**，不是建议值 |
| `charge_upper_bound` | 3 | 3 | 一致。`-algorithm:ffm:charge_upper_bound` |
| `input_dir` | — | — | 只作目录扫描；**`*.mzML` 大小写敏感、只扫直接子项、不递归** |
| `output_dir` | — | — | 输出根，**调用前必须已存在**（否则 `resolve_run_dir` 抛 `FileNotFoundError`）；内部自动建 6 个子目录 |
| `openms_path` | `""` | — | 非空时脚本写 `export PATH=<值>:"$PATH"`；空则用默认 PATH。catalog 已登记为 `resource_parameters` |

**本入口不开放**（多数在非公开的内部步骤函数里才开放，勿把那里的参数搬来）**[本地]**：
`MapChromatogramsFilter`/`Decharger`/`MetaboliteAdductDecharger` **不在链内**；对齐/链接容差（RT 100 s、m/z 0.3 Da、
`max_shift` 1000 s、`max_num_peaks_considered` 1000、`distance_MZ:unit` 恒为默认 Da 不能改 ppm）；
`mz_scoring_13C`（固定 false）；`isotope_filtering_model`（固定默认模型）；`enable_RT_filtering`（固定 true）；
`epd:width_filtering`（固定 fixed）；`epd:scan_time`（固定 0.0）；PeakPickerHiRes 高级项
（`spacing_difference_gap`/`spacing_difference`/`missing`/`ms_levels`/`report_FWHM`/`SignalToNoise:*`/`processOption`/`force`）。
文本导出一侧：`feature_table.csv` **不带元值列、不带 ID 列**（`-no_ids`/`-feature:add_metavalues`/`-consensus:*` 均未传）。

## 3. 关键约束与易错点

1. **需 profile 输入，而本入口不校验谱型**（最易翻车）。官方明写：PeakPickerHiRes「对已拾取数据重跑会报错或
   程序退出，或产生损坏的输出数据」，可用 `-force` 跳过检查 **[官方]**；本入口 `PeakPickerHiRes` **无条件执行、
   完全不传 `-force`**，全函数无任何谱型判断分支 **[本地]**。谱型检查只存在于非公开的
   `peak_picking_openms_impl`（`openms.py:880`）→ **本入口无「已质心化输入自动跳过拾峰」的保证**。
2. **上游 00 转换入口默认 `peak_picking=true` 产出 centroid mzML**；`peak_picking` **不在执行器托管参数集合**
   （托管集 = `{output_dir, metadata_csv, primary_input}`），省略即静默取默认 `True`（centroid）⇒ 会破坏本入口的
   profile 前提。保留 profile 的手段是显式传 `peak_picking=false`；该前提的共享契约见主责手册
   `convert_raw_to_mzml_msconvert`。**[本地]**
3. **至少 2 个 mzML**：`len(mzml_inputs) < 2` → `ValueError(... requires at least 2 mzML inputs for cross-sample linking)`；
   0 个 → `FileNotFoundError`。**单样本无法用本入口**（6 个 TOPP 工具本身都支持单文件，这条是 MOA 的跨样本链接需求）。**[本地]**
4. **输出目录不自动创建**：`output_dir` 不存在时在派发层就 `FileNotFoundError`，不会先建目录。**[本地]**
5. **失败后的残留**：脚本第一个动作是 `mkdir -p` 出 `mzML_centroid/featureXML/aligned/trafo/consensus/mgf` 6 个子目录，
   所以即使随后二进制找不到而失败（退出码 127），这 6 个空目录已留下。**[本地]**
6. **错误消息只带子进程 stdout/stderr 的末 3000 字**；子进程输出被捕获、不会泄漏到 MCP stdout。**[本地]**
7. **成功也可能出静默问题的两处**：①`feature_table.csv` 的「列数」在返回的 `csv_summaries` 里只反映 TextExporter
   首行（MAP 行）的字段数，**不是真实表结构**；②样本名重复或 consensusXML `map/@id` 重复会抛 `ValueError`
   （不是静默错配）。**[本地]**
8. **固定 6 步链与产物**（读错文件会被下游当矩阵）：链 = `PeakPickerHiRes` → `FileConverter`(mgf) →
   `FeatureFinderMetabo` → `MapAlignerPoseClustering` → `FeatureLinkerUnlabeledQT` → `TextExporter`（前 3 步每样本串行，
   后 3 步各一次调用）；`mgf/` 只是 MS2 谱图导出、**不参与特征矩阵**。`feature_table.csv` 是 TextExporter 的
   **多段 TSV（MAP/CONSENSUS 行混合，缺失写 `nan`），不是矩阵**；`feature_table_openms.csv` 才是 MOA 生成的规范矩阵
   （列 `feature_id, mz, rt_med, charge, <各样本列>`，缺失写 `NaN`，**不写 0**）。**本入口不写 `_provenance/`**
   （`ms_preprocessing_xcms`/`ms_preprocessing_mzmine` 都写）⇒ 下游拿不到 `feature_views.json` 与测量状态，
   只能从矩阵的 NaN 反推缺失。**[本地]+[官方]**
9. **已质心化输入的后果属未实测**：静态推断是「大概率在第一个 `PeakPickerHiRes` 非 0 退出，被包成
    `RuntimeError('OpenMS preprocessing pipeline failed (exit code N): …')`；若谱图缺 `MS:1000127` 标注，也可能变成
    输出损坏而非报错」。见 §4。
10. **版本差异会被误当成参数差异**：3.7 新增 `peak_selection:method` 默认 `spread`（官方注明 `intensity` 是
    「OpenMS 3.6 及更早的选择」），FFMetabo 3.7 也新增并改动了几项默认。**同一份数据在不同 OpenMS 版本上可能得到
    不同对齐与不同特征集**——这是版本事实，不是「3.7 不可用」。本入口无法开关。**[官方]**

## 4. 未核实

- **[未核实] 本机实际 OpenMS 版本的默认值**：官方 **3.5.0 版本化文档不可访问**（相关 release/doxygen URL 均 404），
  本轮能核的只有 **3.7.0-pre-nightly** 文档；本地代码 docstring 自称对照 OpenMS 3.5.0，故「3.5 与 3.7 默认值逐项
  一致」**只有部分证据**（仅覆盖本入口传出的参数）。→ **本文「上游默认」列请按 3.7.0-pre-nightly 理解。**
- **[未核实] 完整 6 步链端到端真实样本数据实测**：已质心化输入报错还是产出损坏、6 步链在真实数据上的耗时/内存/结果、
  `-threads 4` 在哪些工具上实际并行，全是代码路径 + 官方文档的静态推断。
- **[未核实] 未传参数的跨版本一致性**：`epd:width_filtering`、`epd:scan_time`、`ffm:isotope_filtering_model`
  等本入口未传、走官方默认的参数，其 3.5 值未被版本化文档直接确认。
- **[未核实] Röst 2016（OpenMS 2）与 Weisser 2013 全文未取回**（Röst 2016 无 PMC 记录，Weisser 2013 只核到题录/PMID）
  → 两篇论文中的任何具体数值都不得当成本文默认值或推荐值。
- **[未核实] Kenar 2014 补充材料未取**（正文已取回；supplemental Table S5 / Fig. S3 与 XCMS+CAMERA 比较细节未核）；
  **Lange 2007（位姿聚类）、Bielow 2010（去电荷）全文未取**，只核题录。
- **[未核实] 版本保证**：MOA 不校验 OpenMS 版本（无版本检查、无版本号解析；能力探测只看可执行文件存在性与
  `--help` 退出码）→ 版本由部署方保证。

## 5. 主要来源

- [官方] OpenMS TOPP 工具参考页（**Version: 3.7.0-pre-nightly-2026-12-16, Revision b21d988**，访问 2026-12-18）：
  `TOPP_PeakPickerHiRes`、`TOPP_FeatureFinderMetabo`、`TOPP_MapAlignerPoseClustering`、`TOPP_FeatureLinkerUnlabeledQT`、
  `TOPP_TextExporter`、`TOPP_FileConverter` —— <https://archive.openms.de/openms/Documentation/nightly/latest/html/>
- [官方] OpenMS 用户文档：TOPP Tools 通用接口、Picking Peaks、Feature Detection、Map Alignment、Feature Grouping、File Handling/File Formats —— <https://openms.readthedocs.io/en/latest/>（页面标题标注 3.6.0）
- [官方] 官方 schema：`ConsensusXML_1_7.xsd`（`consensusElement/@id`、`centroid`、`element/@map|@id|@rt|@mz|@it`）、
  `FeatureXML_1_9.xsd`（`position` 恰 2 个，**dim 0=RT、dim 1=m/z**）—— <https://github.com/OpenMS/OpenMS/tree/develop/share/OpenMS/SCHEMAS>
  （两文件本轮下载件：`outputspace/20261218_111029_634698/scripts/openms_05/c17.xsd`、`f19.xsd`）
- [论文] Pfeuffer J 等 2024, *Nat Methods* 21:365-367, **10.1038/s41592-024-02197-7**（OpenMS 3 官方引用）
- [论文] Kenar E 等 2014, *Mol Cell Proteomics* 13:348-359, **10.1074/mcp.M113.031278**（FeatureFinderMetabo 原方法；其仿真设置不是官方推荐容差）
- [论文] Sturm M 等 2008, *BMC Bioinformatics* 9:163, **10.1186/1471-2105-9-163**；Weisser H 等 2013, *J Proteome Res*
  12:1628-1644, **10.1021/pr300776t**（全文未取回）；Lange E 等 2007, *Bioinformatics* 23:i273-i281, **10.1093/bioinformatics/btm209**
- [本地] `src/tools/ms_preprocessing/openms.py`、`src/mcp_server/registrations/frontdoors.py`、`src/tool_catalog.json`、`plan/runtime_capabilities.py`；完整题录与逐行定位见同目录 `evidence.md`。
