# evidence — `convert_raw_to_mzml_ThermoRawFileParser`

本文件承载 `SKILL.md` 的完整来源题录、行号定位与逐条未核实原因。**B 不读本文件**（`load_skill_for_tool` 只读 `SKILL.md`），
故所有 B 必须知道的要点已写入 `SKILL.md` 正文；此处仅作审计与追溯。

- 取证日期：2026-12-18（北京时间）
- 取证性质：只读静态调查 + 只读联网取证。未执行任何转换/分析程序，未改动 `src/`、`plan/`、`agent_b/`、`agent_c/`、
  `web_frontend/`、`tests/`、台账，未提交 Git，未调用真实模型 API。
- 取证附件目录：`<repo_root>/outputspace/20261218_111029_634698/scripts/thermorawfileparser_evidence/`
- 调查报告：`<repo_root>/outputspace/20261218_111029_634698/reports/02_convert_raw_to_mzml_ThermoRawFileParser.md`（371 行，已复核）
- 口径依据：同目录 `建设口径卡.md`

**来源类别**：`[官方]` 上游官方文档/源码/发布说明 · `[本地]` MOA 实现契约 · `[论文]` 方法论文 · `[未核实]` 未取得/未实测（附原因）

---

## 1. 身份分层（谁拥有哪一段）

| 层 | 归属 | 依据 |
|---|---|---|
| `*_tool` async 包装、注册描述、目录条目、`_format_tool_result`、`_mzml_validation.py`、`RawConversionError` 与失败汇总策略 | **MOA 自有包装** | `data_conversion.py`、`_legacy_result.py`、`_mzml_validation.py` `[本地]` |
| `.raw` 发现、输出防覆盖、`subprocess` 调用、退出码/超时/mzML 结构校验 | **MOA 项目实现**（与 msconvert 入口共用 `proteowizard.py` 私有辅助） | `proteowizard.py:122-239` `[本地]` |
| `ThermoRawFileParser` 可执行文件本体、RAW 解析、mzML 写出 | **上游开源软件**：CompOmics（根特大学/VIB）维护，Apache-2.0；内含 Thermo Fisher `ThermoFisher.CommonCore.RawFileReader` 8.0.6，遵循 `THERMO_LICENSE` | 上游 README/`csproj`；`LICENSE`/`THERMO_LICENSE` 在本机安装目录核实 `[官方]` |

---

## 2. 官方来源（O1–O7）

| # | 对象 | 版本/提交 | 访问日期 | 关键定位 | 类别 |
|---|---|---|---|---|---|
| O1 | 上游 `README.md`（`github.com/CompOmics/ThermoRawFileParser` master） | 无版本号；提交 `cf548e4a3fadcc796291a01fdbd088af986a5d72`（2026-06-24）；sha256(README)=`c20f2621cebc7e4e…`，与 master 原件逐字节一致 | 2026-12-18 | `Requirements` 第 22–31 行（.NET 8 / 1.5.0 前需 Mono）；`Usage` 主选项表 63–135 行；`query`/`xic` 子命令 141–203 行；`Docker` 289–295 行 | `[官方]` |
| O2 | 上游 `MainClass.cs`、`ParseInput.cs`、`OutputFormat.cs`、`RawFileParser.cs` | 同上提交 | 2026-12-18 | `MainClass.cs` 497–600 选项定义；548–553 `-p\|noPeakPicking:` 与 `NoPeakPicking=AllLevels`；681–703 `-o`/`-b` 互斥；707–712 `-o` 目录须存在；729 `metadataFormatString==null && outputFormatString==null` 才默认 `IndexMzML`；748–752 `-m`/`-c` 配套；771–773 `-s` 强制普通 mzML；877–905 `ParseToEnum`（数值或大小写不敏感文本）；`OutputFormat.cs` 枚举 `MGF=0, MzML=1, IndexMzML=2, Parquet=3, None=4`；`RawFileParser.cs` 28–45 `-d` 的 `EndsWith("raw")`、68–82 symlink、118–132 `IsOpen`/`IsError`/`InAcquisition` 与 “Empty RAW file, no output will be produced” | `[官方]` |
| O3 | 上游 `Writer/MzMlSpectrumWriter.cs`、`Writer/SpectrumWriter.cs` | 同上提交 | 2026-12-18 | `MzMlSpectrumWriter.cs` 62–72 构造（`_doIndexing = OutputFormat==IndexMzML`）；78–128 `ConfigureWriter`/`NormalizeFileName` 输出命名；356–365 `dataProcessingList` 的 `peak picking`（`MS:1000035`）仅在 `NoPeakPicking.Count < AllLevels.Count` 时写；386–392 `spectrumList count` 来自 `GetTotalScanNumber()`；710–745 `GetTotalScanNumber`；1122–1160 zlib 默认与 `MS:1000574`/`MS:1000576`、64 位 `MS:1000523` 附近；1560–1610 `isCentroided` → `MS:1000127`/`MS:1000128`；`SpectrumWriter.cs` 354–425 `ReadMZData`（`centroid` 为真用 centroid 流或 `Scan.ToCentroid`；为假按 `ScanDataType.Centroid/Profile` 如实标注） | `[官方]` |
| O4 | 上游 `ThermoRawFileParser.csproj` | `<Version>2.0.0-dev</Version>`，`net8.0`，`ThermoFisher.CommonCore.RawFileReader` 8.0.6，`zlib.net-mutliplatform` 1.0.8，`Parquet.Net` 5.0.1 | 2026-12-18 | 第 5–7、34–44 行 | `[官方]` |
| O5 | 官方 ReleaseNotes（wiki 镜像） | 记录到 2.0.0-dev（2025-10-27） | 2026-12-18 | 2.0.0-dev（.NET 8 迁移、Mono 作废、PSI-MS 4.1.204）；1.4.0（`-x` 语义翻转、`-f mzml` 等价 `-f 1`、谱点按质量排序）；1.4.2（symlink 输入）；1.4.3（Astral RAW、无 MS1 的 PRM、无 MS 数据的 RAW）；1.3.4（“Disable peak picking for specified MS levels”）；1.3.1（`-L`/`-P`）；1.1.9（`-z`） | `[官方]` |
| O6 | GitHub Releases API（`repos/CompOmics/ThermoRawFileParser/releases`） | 22 个 release；最新 `v.2.0.0-dev`（2025-10-27），上一 `v1.4.5`（2024-10-14）；2.0.0-dev 提供 `-linux.zip` 自包含包与 `-net8.zip` 框架依赖包 | 2026-12-18 | 资产列表与 release body 与 O5 一致 | `[官方]` |
| O7 | 本机已安装二进制自述 | `--version` → `2.0.0.0`；`--help` 26 个主选项与 O1 主选项表完全一致（差异仅 query/xic 子命令的 `-6/-j/-n/-p`，不在本入口范围） | 2026-12-18 | `installed_version.txt`、`installed_help.txt`；关键行：33 `-p, --noPeakPicking[=VALUE]`、41 `-z, --noZlibCompression`、51 `-x, --excludeExceptionData` | `[官方]`（程序自身输出，非文档） |

### 2.1 本机运行事实 `[本地]`

- `resolve_thermo_rawfile_parser()` 实测返回 `<conda_env>/moa/bin/ThermoRawFileParser`，指向自包含 ELF（非 `.exe`）。
- 安装目录 `/opt/thermo-raw-file-parser-v.2.0.0-dev/` 含 `libcoreclr.so`、`libhostfxr.so`；`runtimeconfig.json` 内嵌
  `includedFrameworks: Microsoft.NETCore.App 8.0.22`；`deps.json` 依赖版本与 `csproj` 一致。本机**无 `dotnet`、无 `mono`**，自包含包仍可运行。
- `is_thermo_rawfile_parser_runnable() == True`；`preferred_raw_converter()` 实测返回
  `{'tool': 'convert_raw_to_mzml_ThermoRawFileParser', 'reason': 'Linux 已检测到 ThermoRawFileParser', 'fallback': 'convert_raw_to_mzml_msconvert'}`。

---

## 3. 论文来源（P1–P2）

| # | 题名 | 作者 | 年份/期刊 | 标识 | 本轮取得的定位 | 类别 |
|---|---|---|---|---|---|---|
| P1 | ThermoRawFileParser: Modular, Scalable, and Cross-Platform RAW File Conversion | Hulstaert N, Shofstahl J, Sachsenberg T, Walzer M, Barsnes H, Martens L, Perez-Riverol Y | 2020，*Journal of Proteome Research* 19(1):537–542 | DOI `10.1021/acs.jproteome.9b00328`；PMID 31755270；PMCID PMC7116465 | Crossref `api.crossref.org/works/10.1021/acs.jproteome.9b00328`（题录、卷期页、作者全名单）；EuropePMC `search?query=PMCID:PMC7116465&resultType=core`（题录 + 摘要，`isOpenAccess: N`）；PMC ID 转换 API（PMID↔PMCID↔DOI 绑定）。本地副本 `crossref.json`、`epmc_search.json`、`pmc.json` | `[论文]` |
| P2 | 该论文全文（主文/补充材料） | 同上 | — | — | **未取得**（见 §5-U1） | `[未核实]` |

**摘要可支持的全部结论**（本轮实际取得的唯一论文正文文字）：开源、跨平台的 Thermo RAW 转换工具，输出 MGF 与 HUPO-PSI 标准 mzML；围绕它构建了 Conda 包与 BioContainers 容器以对接 Galaxy/Nextflow；提供 GUI（ThermoRawFileParserGUI）；做过与 msconvert 的 benchmark（「to verify that the converted mzML files contain reliable quantitative results」）。

**不可从摘要核实、不得升级为已核实结论**：模块化 writer 设计（Fig 1）、当时的平台条件清单、benchmark 具体数值（「峰数可差约一个数量级」）、后续 OpenMS 搜库 10 ppm 的上下文。

---

## 4. 本地实现定位（`[本地]`，逐行核实）

| 事实 | 定位 |
|---|---|
| 注册包装（3 参数，`peak_picking=True` 默认，第 13 行透传） | `src/mcp_server/registrations/data_conversion.py:6-14` |
| 注册函数与描述文本 | `src/mcp_server/registrations/data_conversion.py:26-41` |
| impl 签名与默认 | `src/tools/shared/conversion/thermo_rawfile_parser.py:23-27` |
| docstring「Thermo Fisher 官方推荐」措辞（无一手出处） | `thermo_rawfile_parser.py:30` |
| `.raw` 发现 → 输出类型检查 → 逐目标防覆盖（失败时不启动转换器、不建目录） | `thermo_rawfile_parser.py:47-52` |
| 二进制解析与缺失报错（提示 `MOA_THERMO_RAW_FILE_PARSER_PATH`） | `thermo_rawfile_parser.py:54-60` |
| `output_abs.mkdir(parents=True, exist_ok=True)`（在解析成功之后） | `thermo_rawfile_parser.py:66` |
| **命令拼装：`-i`/`-o`/`-f 1`，`peak_picking=False` 追加 `--noPeakPicking`** | `thermo_rawfile_parser.py:77-84` |
| 逐文件调用 + 校验（`_run_conversion_and_validate`，默认 `timeout=600`） | `thermo_rawfile_parser.py:86-94`；`proteowizard.py:127`（`_DEFAULT_CONVERT_TIMEOUT_SECONDS=600`）、`proteowizard.py:203-207` |
| 失败聚合抛 `RawConversionError`（不删产物） | `thermo_rawfile_parser.py:98-105` |
| `.raw` 大小写不敏感/排序/不递归 | `proteowizard.py:164`（`_discover_raw_files`） |
| 拒覆盖含 `.mzML.idx` | `proteowizard.py:142`（`_guard_conversion_target`） |
| mzML 结构校验 | `src/tools/shared/conversion/_mzml_validation.py::validate_mzml` |
| 采集时间戳溯源（`tool_name.startswith("convert_raw_to_mzml")` 才触发） | `src/mcp_server/registrations/_legacy_result.py:52-70` |
| 运行时解析 | `src/platform_utils.py:207`（`resolve_thermo_rawfile_parser`）、`:241`（`is_thermo_rawfile_parser_runnable`，docstring 自述 “without converting files”）、`:22`（`MOA_THERMO_RAW_FILE_PARSER_PATH`） |
| 执行器托管参数集合 | `src/module_handoff.py`；本入口实测 `{'input_dir', 'output_dir', 'metadata_csv'}` ⇒ **`peak_picking` 不入集合** |
| OpenMS profile 前提 | `src/tools/ms_preprocessing/openms.py:883`（`PeakPickerHiRes requires profile spectra; … contains no profile spectrum`） |
| 契约钉死用例 | `tests/test_raw_conversion_contract.py:425-500`（`-f 1`、`--noPeakPicking`、拒覆盖、缺二进制提示、`-f` 为数值而非 `mzML`） |
| 网页 B 通过核心执行器运行，旧网页转换重试脚本已迁出 | `web_frontend/backend/agent_b/massomics_executor.py`、`web_frontend/backend/agent_b/execute_cli.py`、`src/executor.py` 中的 `_CONVERSION_TOOLS` 仅列出转换候选 |
| 共享转换契约摘要文档 | `src/tools/shared/conversion/README.md:9-23`；`src/mcp_server/README.md:19-22`（“ThermoRawFileParser is Thermo-only”、29 = 00:2 + 01:3 + 02:3 + 03:12 + 04:4 + 05:5） |

### 4.1 与报告/口径的对照更正

- 口径卡 §四写「托管集 = `{output_dir, metadata_csv, primary_input}`」。本入口 `primary_input` 解析为 `input_dir`，
  实测托管集为 `{'input_dir', 'output_dir', 'metadata_csv'}` —— **两处一致，无冲突**；本文按实测写出具体键名。
- 报告 `A1`：docstring 的「Thermo Fisher 官方推荐」措辞缺一手出处 → 本文按 `[未核实]` 记录，未删改源码。
- 报告 `A2`：注册描述 `peak_picking=true` → 「centroid spectra」的措辞需精确化（上游默认即开启峰拾取；
  `--noPeakPicking` 做的是「不请求 centroid 流」并改变 `MS:1000127`/`MS:1000128` 标注）→ 已在 `SKILL.md` §3.1 第 3–4、6 点写明。
- 报告 `A3`：`peak_picking` 不入托管集合、`tool_manuals={}` ⇒ 无任何自动化路径强制 B 显式声明 → 已在 `SKILL.md` §3.1 第 1 点写明。
- 报告 `A4`：`outputspace/20261204_170652_852829/` 不在本检出，msconvert 侧证据 → 本文仅在 §5 以「不可外推」方式引用。

---

## 5. 逐条未核实原因（U1–U8）

| # | 未核实项 | 原因 | 手册处理 |
|---|---|---|---|
| U1 | 论文主文/补充材料（模块化 writer 设计、Fig 1、当时平台条件、benchmark 数值、10 ppm 上下文） | EuropePMC `fullTextXML` 返回 HTML 壳；`europepmc.org/article/PMC/PMC7116465` 返回 **403**；`api/fulltextRepo` 返回 **500**；`isOpenAccess: N`，无开放获取全文；本轮 `web_search` 工具因 API key 无效不可用（改走 `curl` 直连官方 API） | 只引用摘要；上述细节全部列为未核实，**不写成「官方没有说明」** |
| U2 | 本机二进制是否逐字节等于官方 `v.2.0.0-dev-linux.zip` | `release-assets.githubusercontent.com` 本机 **DNS 解析失败**（`curl: (6)`）；仅下到 696320 字节后超时并删除。只能确认自述 `2.0.0.0` + runtimeconfig/deps 与 `csproj` 一致 | 手册写「自述 2.0.0.0；官方包哈希未比对」 |
| U3 | 真实转换结果（普通 `<mzML>`、zlib 标注、`spectrumList@count` 与校验器一致、`dataProcessingList` 的 `MS:1000035` 差异、0 谱图行为） | 本任务纪律禁止执行真实转换程序 | 相关判断在报告中属 `[模型推断]`，手册中标 `[未核实]`，其余依上游源码标 `[官方]` |
| U4 | 本入口输出能否被当前 `mzR`/XCMS 读取 | README 只记录 **msconvert** 输出被 `mzR 2.40.0` 拒绝；原始日志 `r-mzr-read.log`（兄弟工作区 `../MOA_LX_TST/outputspace/20261204_170652_852829/`）验证对象是 `native-mzml/DY-1-1.mzML`，报 `Error: Invalid cvParam accession "1002993"`。本入口无实测 | 手册明确写该观测**不可外推**、本入口未实测 |
| U5 | 上游 1.3.4 之前 `-p`（无值）的确切行为 | 只核对 master 源码，历史 tag 的 `MainClass.cs` 未逐版取 | 版本差异段不作结论 |
| U6 | 「Thermo Fisher 官方推荐」是否成立 | Thermo Fisher 官方站点/文档未找到对应一手出处；联网检索工具不可用 | 按 `[未核实]` 记录并给出更准确表述 |
| U7 | `THERMO_LICENSE` 4.2「非商业内部使用」是否满足 | 法律判断，本调查不作结论 | 手册提示许可限制，建议人工核对 |
| U8 | 台账 `…/台账/MOA_LX_TST_rev3_fix/tools/审查记录.md` 是否另有本入口记录 | 该目录主导关键词扫描未命中 `ThermoRawFileParser` | 若台账另有登记需补核（不影响本手册结论） |

### 5.1 能力缺口（与「未查到」区分）

本入口**结构性**不支持（上游提供、本地未开放）：MGF / Parquet / indexed mzML 输出、元数据 JSON/TXT 导出、
MS 级别子集、gzip、关闭 zlib、排除 reference/exception data（`-x`）、`-e`、`-a`、`-N`、`-C`、`-w`、
按 MS 级别禁用峰拾取、S3 直写、`query`/`xic` 子查询、32-bit 精度选择。

---

## 6. 共享段落归属（避免与 msconvert 手册重复）

| 共享条目 | 主责手册 | 本文处理 |
|---|---|---|
| 本地转换契约（发现/拒覆盖/600 s/校验/失败聚合） | `convert_raw_to_mzml_msconvert` §3.2 | `SKILL.md` §3.2 一句话要点 + 指向 |
| 上游 filter 语义与返回码 | `convert_raw_to_mzml_msconvert` §3.3 | 不复制；本入口即 `-p` 语义，另列 §3.1 |
| profile 前提与 `peak_picking=false` 的含义 | `convert_raw_to_mzml_msconvert` §3.1 | 只写本入口实现差异（`--noPeakPicking` 全级别） |
