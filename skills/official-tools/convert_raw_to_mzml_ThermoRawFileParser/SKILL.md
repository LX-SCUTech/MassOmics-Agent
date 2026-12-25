---
name: convert_raw_to_mzml_ThermoRawFileParser
kind: tool_documentation
description: B 参数决策参考：00 RAW→mzML 的 ThermoRawFileParser 入口，混合上游 CompOmics 官方源码/发布说明与 MOA 本地转换契约两类来源
tools:
  - convert_raw_to_mzml_ThermoRawFileParser
---

# convert_raw_to_mzml_ThermoRawFileParser — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

**共享事实指向**：本地转换契约（文件发现/拒覆盖/600 s 超时/退出码 0 仍结构校验/失败聚合不删产物）、
上游 filter 语义、profile 前提与 `peak_picking` 三段的**主责手册是 `convert_raw_to_mzml_msconvert`**。
本文只写要点与本入口的差异，不复述整段。`[本地]`

## 1. 谁在算

- 公开入口 → `src/mcp_server/registrations/data_conversion.py:6-14` 的 `convert_raw_to_mzml_ThermoRawFileParser_tool`（async 包装，第 13 行把 `peak_picking` 透传）→ `src/tools/shared/conversion/thermo_rawfile_parser.py:23-105` 的 `convert_raw_to_mzml_ThermoRawFileParser_impl`。注册在 `register_data_conversion`（同文件 26-41 行）。`[本地]`
- 后端：**上游开源软件 CompOmics 的 `ThermoRawFileParser` 命令行程序**（Apache-2.0；内含 Thermo Fisher 的 `ThermoFisher.CommonCore.RawFileReader` 8.0.6 私有许可组件，遵循 `THERMO_LICENSE`）。本入口不重写 RAW 解析或 mzML 写出，只做参数拼装、文件发现、结果校验与失败聚合。`[官方]` + `[本地]`
- 身份措辞更正：实现文件 `thermo_rawfile_parser.py:30` 的 docstring 写「Thermo Fisher 官方推荐的跨平台转换工具」，本轮在 Thermo Fisher 官方站点**未找到**该表述的一手出处 ⇒ 按 `[未核实]` 记录，**不得**当官方事实引用；可表述为「使用 Thermo 提供的 RawFileReader 读取库的上游开源工具」。`[本地]` + `[未核实]`
- `requires_external_runtime=true` 的真实含义：转换必须由外部可执行程序完成，程序缺失时显式 `FileNotFoundError`（消息给出 `MOA_THERMO_RAW_FILE_PARSER_PATH` 替代方案）；**注册成功不等于可用**。`[本地]`
- 可达分支（全部在 impl）：无 `.raw` → `FileNotFoundError`；输出路径存在且非目录 → `NotADirectoryError`；目标 `<stem>.mzML` 或同名 `.mzML.idx` 已存在 → `FileExistsError`；解析不到二进制 → `FileNotFoundError`；逐文件失败（超时/启动失败/非零退出码/结构校验不过）→ 记录后继续，批次末抛 `RawConversionError`。`[本地]`
- **没有「输入已是 mzML 就跳过」的代码分支**：只认 `.raw`，把只含 mzML 的目录传进来即 `FileNotFoundError`；「Skip for existing mzML」是注册描述/规划层约定，不是函数内分支。`[本地]`

## 2. 参数

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `input_dir` | 必填，无默认 | — | 交给共享 `_discover_raw_files`：直接子项中 `.raw`（**大小写不敏感**）、按文件名排序、**不递归**；无匹配即 `FileNotFoundError`（不启动转换器、不创建输出目录）。**执行器托管参数**。`[本地]` |
| `output_dir` | 必填 | — | B 分配的现有步骤结果目录。拒绝覆盖已有转换产物。 |
| `peak_picking` | 必填 | 上游无此参数，是本地布尔开关 | `True` → **不加任何峰拾取相关参数**（用上游默认）；`False` → 追加 `--noPeakPicking`（无值，**全 MS 级别**）。`[本地]`（拼装）+ `[官方]`（语义） |

**本入口只开放这 3 个参数**（`inspect.signature` 实测）。**不开放**：`-f/--format`（本地写死 `"1"`）、`-p` 的按级别写法（`-p=1-`、`-p=1,2`）、`-l`/`-m`/`-c`（元数据 JSON/TXT）、`-g` gzip、`-z` 关 zlib、`-x` 排除参考/异常谱图、`-L` MS 级别子集、`-a`、`-N`、`-C`、`-w`、`-e`、`-s`、`-d` 目录模式、`-b` 输出文件名、S3 选项、`query`/`xic` 子命令。上游**提供**这些能力，本地**未开放**（属接口契约，不是「官方没提供」）。`[官方]` + `[本地]`

本地固定、调用方改不了的部分：`-i <raw>`、`-o <output_dir>`、**`-f 1`**（`thermo_rawfile_parser.py:81-84`）；每个 `.raw` 独立调用一次（不用 `-d`）。无 `-o` 文件名词条 ⇒ 输出名 `<原 stem>.mzML` 完全依赖上游默认命名。`[本地]` + `[官方]`

## 3. 关键约束与易错点

### 3.1 `peak_picking` 与 profile 前提（与 msconvert 入口共享，主责在那份手册）

1. 公开入口要求 B 根据原始谱型和下游需求明确填写 `peak_picking`。缺少选择时不执行转换。
2. 下游预处理工具对谱型要求不同，须对照 `route_context.downstream_steps` 对称选择：`ms_preprocessing_xcms`（centWave）**强制要求 centroid MS1 谱图**，收到 profile mzML 会直接报错终止（须传 `peak_picking=true`）；`ms_preprocessing_mzmine` 也推荐使用 centroid 输入，避免轮廓谱导致文件体积与内存占用成倍膨胀；**仅当下游明确采用 `ms_preprocessing_openms` 路线时**才需要 **profile** 输入（`src/tools/ms_preprocessing/openms.py:883`：`PeakPickerHiRes requires profile spectra`，此时才传 `peak_picking=false`）。本入口不兜底、不告警、不自动改。`[本地]`
3. `peak_picking=false` 改的是上游 `ReadMZData(centroid)` 的取值路径与 `MS:1000127`/`MS:1000128` 谱型标注、以及是否写 `MS:1000035 peak picking` 处理方法（`MzMlSpectrumWriter.cs:356-365`：`NoPeakPicking.Count < AllLevels.Count` 才写；无值 `-p` 使两者同为 13，故不写）⇒ **是数值集合与元数据的真实差异，不只是注释**。`[官方]`
4. **对已质心化的扫描不能「还原 profile」**：`centroid=False` 时按 `ScanDataType.Centroid/Profile` 原样取值并如实标注；数据本身已是 centroid 就无从还原。`[官方]`
5. 上游 `-p` 是 `"p:|noPeakPicking:"`（可带值），无值缺省 `NoPeakPicking = AllLevels`（`MainClass.cs:548-553`）；本地只发无值形式 ⇒ 只能表达「全级别禁用」，混合需求（MS1 profile + MS2 centroid）在本入口**无法表达**。`[官方]`
6. 注册描述写 `peak_picking=true` → 「centroid spectra」。上游默认即**开启** Thermo 原生峰拾取，故显式选择 `True` 与上游默认一致；但把 `True` 理解为「请求 centroid 流」、`False` 理解为「保留 profile」均为过度简化，见上文第 3、4 点。`[官方]` + `[本地]`

### 3.2 本地转换契约（00 两入口共用）

一句话要点：`.raw` 大小写不敏感 + 排序 + 不递归；`resolve()` 后传真实绝对路径；拒覆盖含 `.mzML.idx`；
**单文件 600 秒超时**（`_DEFAULT_CONVERT_TIMEOUT_SECONDS`，本地常量非上游建议值）；**退出码 0 仍要过
`validate_mzml`**（非空、XML 完整、根元素 `mzML`/`indexedmzML`、命名空间 `http://psi.hupo.org/ms/mzml`、
`mzML/run` 下恰好一个 `spectrumList` 且 `@count` 等于实际谱图数且 > 0）；失败聚合不删产物，批次末抛
`RawConversionError`。成功路径才返回 `_format_tool_result` 的 JSON 并写 `_provenance/acquisition_samples.csv`。
**逐条细节与出处见 `convert_raw_to_mzml_msconvert` §3.2。** `[本地]`

本入口特有：`_format_tool_result` 仅当 `tool_name.startswith("convert_raw_to_mzml")` 时才额外读各 `*.mzML*` 的
`<run startTimeStamp>`（`src/mcp_server/registrations/_legacy_result.py:52-70`）。`[本地]`

### 3.3 上游参数行为：本入口「不传」不等于「不生效」

- 上游默认**启用** zlib 压缩（`MS:1000574`，`MzMlSpectrumWriter.cs` 约 1122 行）⇒ 本地不传 `-z`，输出恒为 zlib 压缩的 binaryDataArray；本地也无法关闭。`[官方]`
- 上游默认写 **64-bit** 强度（`MS:1000523` 附近）；无 32-bit 选项。`[官方]`
- 上游只在 `metadataFormatString == null && outputFormatString == null` 时默认 `IndexMzML`（`MainClass.cs:729`）；本地显式传 `-f 1` ⇒ 得到**普通 `<mzML>` 而非 `<indexedmzML>`**（无 `indexList`）。校验器两类根元素都接受。`[官方]` + `[本地]`
- `-o` 目录**必须已存在**，否则上游 `OptionException`（`MainClass.cs:707-712`）；本地先 `mkdir` 故满足 —— **手工在项目外复现时必须自己先建目录**。`[官方]` + `[本地]`
- `-o` 与 `-b` 互斥（`MainClass.cs:681-703`）：本地传 `-o`，故不可能用 `-b` 改写输出名。`[官方]`
- `-f` 接受数值或大小写不敏感的文本，`-f 1` 与 `-f mzML` 等价（`ParseToEnum`，`MainClass.cs:877-905`）。`[官方]`
- 本地**不传 `-w`** ⇒ 上游 `warning` 不影响退出码 ⇒ **`returncode == 0` 不代表无告警**。`[官方]`
- 本地**不传 `-x`** ⇒ 采用上游默认；该默认在 1.4.0 前后**语义翻转**（旧版默认排除、新版默认包含参考/异常谱图）⇒ 同一 `.raw` 在不同版本可得到**谱图数量不同**的 mzML，本地接口无法选择。`[官方]`

### 3.4 运行时、版本与失败语义

- 解析函数 `src/platform_utils.py:207` 的 `resolve_thermo_rawfile_parser()`（先 `MOA_THERMO_RAW_FILE_PARSER_PATH`，再 PATH）；`is_thermo_rawfile_parser_runnable()`（第 241 行）只查可执行性与扩展名，**不验证 RAW 读取能力**。`[本地]`
- **本入口无 Docker 回退**（与 msconvert 入口不同）；也**不自动换后端**：失败不会重试 msconvert。`[本地]`
- 网页 B 与命令行共用执行器。旧网页转换重试脚本已迁出，不能假定切换转换器后会自动沿用上一工具的参数。`[本地]`
- 本机二进制自述版本 **`2.0.0.0`**（`--version`，取证 `installed_version.txt`）；**与官方发布包哈希未比对**（见 §4）。`[官方]`（程序自身输出）+ `[未核实]`
- 运行时依赖按版本：<1.5.0 需 Mono；1.5.0+ 需 .NET 8 runtime；2.0.0-dev 已全量 .NET 8 且提供自包含包（本机即自包含，无 `dotnet`/`mono` 亦可跑）。`[官方]`
- 版本相关的能力差异：1.4.2 起支持 symlink 输入（本地已 `resolve()`，不受影响）；1.4.3 起支持 Thermo Astral RAW、无 MS1 的 PRM、无 MS 数据的 RAW；2.0.0-dev 的 PSI-MS CV 为 4.1.204（与 1.4.x 的 CV 版本不同，生成的仪器 CV 术语也随之不同）。⇒ 用「版本 + 具体功能」表述，**不要**因版本年份早于某型号就写「不能用」，也不要因装的是 2.0.0-dev 就写「所有 RAW 都能用」。`[官方]`
- 仅有 Thermo RAW 可达：非 Thermo 厂商 `.raw`（如 Waters）在上游读取处报 `Unable to access the RAW file using the native Thermo API` → 非零退出码 → `RawConversionError`，**不静默成功**；这类输入应走 `convert_raw_to_mzml_msconvert`。`[官方]` + `[本地]`
- 正在采集中的 RAW、空 RAW（`lastScanNumber < 1`）会被上游拒绝 ⇒ 变成本地 `RawConversionError`。`[官方]`

### 3.5 边界与不保证

- 本模块**不写回**输入文件，也不替换仪器元数据。`[本地]`
- `validate_mzml` 只做结构校验，**不证明下游 mzR/XCMS 可读**，也不证明数值科学正确。`[本地]`
- 许可提示：`THERMO_LICENSE` 对反编译、再分发声明、商业使用与 GPL 类组合作品均有条款；具体合规判断请人工核对，本手册不作结论。`[官方]` + `[未核实]`
- 共享的 `mzR 2.40.0` 拒 `MS:1002993` 记录是**在 msconvert 产物上观测到的**，**不可外推**到本入口；本入口未做下游读取实测。`[本地]`

## 4. 未核实

1. **论文全文未取得**：EuropePMC `fullTextXML` 返回 HTML 壳、`europepmc.org/article/PMC/PMC7116465` 返回 403、`api/fulltextRepo` 返回 500，且 `isOpenAccess: N` ⇒ 只能引用摘要，摘要中 benchmark 的数值等细节不得引用。
2. **本机二进制与官方 `v.2.0.0-dev-linux.zip` 的哈希未比对**：release 资产域名 `release-assets.githubusercontent.com` DNS 解析失败；只能确认自述 `2.0.0.0` 且依赖/runtimeconfig 与 `csproj` 一致。
3. **真实转换未实测**：`-f 1` 实际产出普通 `<mzML>`、zlib 标注、`spectrumList@count` 与校验器一致、`dataProcessingList` 的 `MS:1000035` 差异、0 谱图行为——本任务禁止执行真实转换程序，上述判断均依上游源码。
4. **本入口输出能否被当前 mzR/XCMS 读取未实测**（无本入口的下游读取记录）。
5. **上游 1.3.4 之前 `-p`（无值）的确切行为**：只核了 master，历史 tag 的 `MainClass.cs` 未逐版取。
6. **「Thermo Fisher 官方推荐」措辞无一手出处**：Thermo 官方站点未找到对应表述；本轮联网检索工具不可用（改用直连官方仓库/API 取证）。
7. **`THERMO_LICENSE` 4.2「非商业内部使用」是否满足**属法律判断，不作结论。
8. **上游 README 的 `-p` 示例与实际解析**只按源码推断，未运行程序验证参数写法（`-i=/path` 与 `-i /path`）。

## 5. 主要来源

- [官方] ThermoRawFileParser 官方仓库 `github.com/CompOmics/ThermoRawFileParser` master，提交 `cf548e4a3fadcc796291a01fdbd088af986a5d72`（2026-06-24；访问日期 2026-12-18）：`README.md`（Requirements/Usage/主选项表）、`MainClass.cs`（选项定义与互斥、`ParseToEnum`、`-p` 语义）、`OutputFormat.cs`（`MzML=1`）、`RawFileParser.cs`（`-d` 过滤、symlink、`IsOpen`/`InAcquisition`/空 RAW）、`Writer/MzMlSpectrumWriter.cs`（`-f 1` 索引条件、`MS:1000127`/`1000128`、zlib 默认、`dataProcessingList` 的 `MS:1000035`、`spectrumList@count`）、`Writer/SpectrumWriter.cs`（`ReadMZData`）、`ThermoRawFileParser.csproj`（`<Version>2.0.0-dev</Version>`、net8.0、RawFileReader 8.0.6）。本地副本在 `outputspace/20261218_111029_634698/scripts/thermorawfileparser_evidence/`（`fetched_*.cs`、`fetched_github_README.md`、`tree.json`）。
- [官方] 官方发布说明 ReleaseNotes（wiki 镜像，记录到 2.0.0-dev，2025-10-27）与 GitHub Releases API（22 个 release，最新 `v.2.0.0-dev` 2025-10-27、上一 `v1.4.5` 2024-10-14）。本地副本 `wiki_releasenotes.md`、`releases.json`。
- [官方] 本机安装二进制自述：`ThermoRawFileParser --version` → `2.0.0.0`；`--help` 26 个主选项与仓库 README 主选项表一致（`installed_version.txt`、`installed_help.txt`，差异仅 query/xic 子命令的 `-6/-j/-n/-p`）。
- [论文] Hulstaert N, Shofstahl J, Sachsenberg T, Walzer M, Barsnes H, Martens L, Perez-Riverol Y. 「ThermoRawFileParser: Modular, Scalable, and Cross-Platform RAW File Conversion」, *Journal of Proteome Research* 2020, 19(1):537–542. DOI `10.1021/acs.jproteome.9b00328`；PMID 31755270；PMCID PMC7116465。本轮仅取得题录与摘要（Crossref `crossref.json`、EuropePMC `epmc_search.json`、`pmc.json`）。摘要可支持的结论仅为：开源跨平台、输出 MGF 与 HUPO-PSI mzML、提供 Conda/BioContainers/GUI、做过与 msconvert 的 benchmark。
- [本地] `src/tools/shared/conversion/thermo_rawfile_parser.py`（impl 与参数拼装 23-105 行）、`src/tools/shared/conversion/proteowizard.py`（`_discover_raw_files`/`_guard_conversion_target`/`_run_conversion_and_validate`，`_DEFAULT_CONVERT_TIMEOUT_SECONDS=600`）、`src/tools/shared/conversion/_mzml_validation.py`、`src/mcp_server/registrations/data_conversion.py`（注册与包装）、`src/mcp_server/registrations/_legacy_result.py`、`src/platform_utils.py`（`resolve_thermo_rawfile_parser` 207 行、`is_thermo_rawfile_parser_runnable` 241 行）、`src/module_handoff.py`（托管参数）、`src/tools/ms_preprocessing/openms.py:883`、`tests/test_raw_conversion_contract.py:425-500`。
- [本地] `outputspace/20261218_111029_634698/reports/02_convert_raw_to_mzml_ThermoRawFileParser.md`（调查与复核报告，371 行）与同目录 `建设口径卡.md`。
- 完整题录、行号定位与逐条未核实原因见同目录 `evidence.md`。
