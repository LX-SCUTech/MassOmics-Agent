---
name: convert_raw_to_mzml_msconvert
kind: tool_documentation
description: B 参数决策参考：00 RAW→mzML 的 msconvert 入口，混合 ProteoWizard 官方 help/源码与 MOA 本地转换契约两类来源
tools:
  - convert_raw_to_mzml_msconvert
---

# convert_raw_to_mzml_msconvert — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）

**主责手册**：本文是「本地转换契约」「上游 msconvert filter/返回码语义」「profile/centroid 前提与 `peak_picking`」三段共享事实的主责手册，01 三个预处理入口与 `convert_raw_to_mzml_ThermoRawFileParser` 都指向本文。

## 1. 谁在算

- 公开入口 → `src/mcp_server/registrations/data_conversion.py:17-23` 的 `convert_raw_to_mzml_msconvert_tool`（async 包装）→ `src/tools/shared/conversion/proteowizard.py:243-324` 的 `convert_raw_to_mzml_msconvert_impl`。注册在 `register_data_conversion`（同文件 26-41 行）。`[本地]`
- 后端：**上游官方软件 ProteoWizard 的 `msconvert` 命令行程序**，本入口不重写其转换/拾峰算法；MOA 只做参数拼装、文件发现、结果校验与失败聚合。`[官方]`（程序本体）+ `[本地]`（包装）
- `requires_external_runtime=true` 的真实含义：**转换必须由外部可执行程序完成**；程序缺失时条目层与转换层都会显式报错（见 §3.4），注册成功不代表可用。`[本地]`（`tool_catalog.json` 该条目 `implementation_status=requires_external_runtime` + 代码）
- 可达分支（全部在 `convert_raw_to_mzml_msconvert_impl`）：输入发现失败 → `FileNotFoundError`；输出路径存在且非目录 → `NotADirectoryError`；目标已存在（含同 stem 的 `.mzML.idx`）→ `FileExistsError`；运行时不可用 → `RuntimeError`；逐文件失败（超时/启动失败/非零退出码/结构校验不过）→ 记录后继续其它文件，批次结束统一抛 `RawConversionError`。**没有**「输入已是 mzML 就跳过」的代码分支。`[本地]`

## 2. 参数

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `input_dir` | 必填，无默认 | — | `resolve()` 后取目录**直接子项**中名字以 `.raw` 结尾（**大小写不敏感**）的普通文件，按文件名排序；**不递归**；无匹配即 `FileNotFoundError`（不启动转换器、不创建输出目录）。`[本地]` |
| `output_dir` | 必填 | — | B 分配的现有步骤结果目录。拒绝覆盖已有转换产物。 |
| `peak_picking` | 必填 | 上游无此参数，是本地布尔开关 | `True` → 追加 `--filter "peakPicking vendor msLevel=1-"`；`False` → **完全不传 `--filter`**。`[本地]`（拼装）`[官方]`（filter 语义） |

**本入口不开放**：`peak_picking_algorithm`、`peak_picking_ms_level`、`ms_level`、`mz_range`、压缩/精度开关（`--zlib`/`--compress`/`--32`）、`--noindex`、`--filter` 直通、`--chromatogramFilter`。同一文件里的历史名 `data_transformation_proteowizard*` 才开放这些参数，**它们不在 29 个公开入口内，不要当成本入口可传的参数**。`[本地]`

本地固定、调用方改不了的部分：`--mzML`、`--64`、`-o <out>`、`--outfile <name>`，且**不传** `--zlib`/`--compress`/`--32`/`--noindex`。上游 `--zlib` 与 `indexedmzML` 索引本来就是默认，所以「没传」不等于「不压缩、不写索引」。`[官方]`（`msconvert --help`）+ `[本地]`（拼装代码）

## 3. 关键约束与易错点

### 3.1 `peak_picking` 与 profile 前提（共享事实主责）

1. 公开入口要求 B 根据原始谱型和下游需求明确填写 `peak_picking`。缺少选择时不执行转换。
2. 下游预处理工具对谱型要求不同，须对照 `route_context.downstream_steps` 对称选择：`ms_preprocessing_xcms`（centWave）**强制要求 centroid MS1 谱图**，收到 profile mzML 会直接报错终止（须传 `peak_picking=true`）；`ms_preprocessing_mzmine` 也推荐使用 centroid 输入，避免轮廓谱导致文件体积与内存占用成倍膨胀；**仅当下游明确采用 `ms_preprocessing_openms` 路线时**才需要 **profile** 输入（`src/tools/ms_preprocessing/openms.py:883` 的 `PeakPickerHiRes requires profile spectra`，此时才传 `peak_picking=false`）。本入口不兜底、不告警、不自动改。`[本地]`
3. `peak_picking=false` **只等于「不装 peakPicking 过滤器」**，**不等于能还原 profile**；数据本身已质心化则无从「还原」。`[官方]`（filter 语义）+ `[本地]`（代码事实）
4. 官方 filter 次序要求：`peakPicking vendor` 必须在 filter 列表**第一位**，因为 vendor 质心化直接作用于未变换的原始数据。本入口最多只传一个 `--filter`，次序天然满足；一旦将来在其前面再拼过滤器，语义会变。`[官方]`
5. `vendor` 在**取不到厂商库**时**不报错而是回退**到「low-quality (non-vendor) local maxima algorithm」；`cwt` 在当前版本**未实现同样回退**、`snr=`/`peakSpace=` 仅为兼容而接受、**无效果**；省略具名参数时上游默认 `<PickerType>=vendor`、`<ms_levels>=1-`——与本地这条字面量一致。`[官方]`（本机 `--help` 与官方 master help 同句）
6. 本入口**不传 `metadataFixer`**。官方说明该过滤器用于 peakPicking 之后重算 TIC/BPI，因为 profile→centroid 会让 TIC/BPI 与修订后的扫描数据不一致。⇒ 本入口产物**可能保留转换前口径的 TIC/BPI 元数据**；该不一致在真实产物中是否出现**未实测**。`[官方]` + `[本地]` + `[未核实]`

### 3.2 本地转换契约（00 两入口共用，主责本文）

- 文件发现：`.raw` 大小写不敏感、按文件名排序、只看直接子项（`_discover_raw_files`）。`[本地]`
- 符号链接：输入路径逐条 `resolve()`，交给转换器的是**真实绝对路径**（本机 Thermo 读取器曾拒收符号链接输入）。`[本地]`
- 拒覆盖：目标 `<stem>.mzML` 或同名 `.mzML.idx` 已存在 → `FileExistsError`，**不删除**旧文件。重跑必须换输出目录。`[本地]`
- 逐文件串行执行；**单文件 600 秒超时**（本地常量 `_DEFAULT_CONVERT_TIMEOUT_SECONDS`，不是上游建议值）。`[本地]`
- **退出码 0 仍要过 `validate_mzml`**：文件非空、XML 完整、根元素为 `mzML` 或 `indexedmzML`、命名空间须为 `http://psi.hupo.org/ms/mzml`、`mzML/run` 下恰好一个 `spectrumList`、`@count` 为非负整数且等于实际谱图数、且谱图数 > 0。只读打开，**不改写仪器元数据、不动输入**。`[本地]`
- 失败聚合：单个文件失败不中断批次，其余文件继续转；批次末抛 `RawConversionError`，消息含每文件原因（退出码 + stderr 末 2000 字 / stdout 末 1000 字）。**不完整产物保留在输出目录** ⇒ 下游不得以「目录里有 mzML 文件」判断转换成功。`[本地]`
- 成功路径才返回 `_format_tool_result` 的 JSON（含 `output_dirs`/`files_created`/`total_files`/… 等），并在输出目录写 `_provenance/acquisition_samples.csv`（采集时间戳等，不做批次/分组推断）；失败路径 B 拿到的是异常，**没有**该 JSON。`[本地]`

### 3.3 上游 msconvert 的返回码与输出默认（共享事实主责）

- 返回码：`0` = 每个输入文件都转换成功，`1` = 任一失败，`2` = 命令行错误（官方 help 第 4 行；官方源码 `Program.cs` 同义）。本入口把**任何非 0** 都判为该文件失败。`[官方]` + `[本地]`
- 输出默认：`--mzML` 是默认写法、`--64` 与 `--inten32` 是默认精度、`-z/--zlib` **默认开启**二进制压缩、**默认写 index**（`--noindex` 才关）。`[官方]`
- 按需查原文的官方入口：`msconvert --help`、`--help-filter <filter 名>`、`--show-examples`、`--doc`（本入口不调用）。`[官方]`
- 不是「支持所有厂商格式」：官方用户文档说厂商格式依赖厂商提供的库，Windows 页面口径为「vendor formats require Windows with vendor libraries」；本机 4.0 发行版是自洽 Linux 包，自带 `Pwiz.Vendor.*.dll` 与 Thermo/Bruker/Waters EULA 文本。且 `.raw` 在官方表里同时对应 Thermo `RAW` 与 Waters MassLynx `.raw` ⇒ **扩展名不足以判定厂商**。`[官方]` + `[未核实]`

### 3.4 运行时、版本与失败语义

- 解析顺序：`MOA_MSCONVERT_PATH` → 当前解释器所在目录的 `msconvert` → `$CONDA_PREFIX/bin/msconvert` → `PATH`。`[本地]`
- **local 优先，Docker 回退**（镜像 `chambm/pwiz-skyline-i-agree-to-the-vendor-licenses:latest`，显式 `:latest` tag、**不锁 digest**，首次使用前才 `docker image inspect`/必要时 `docker pull`——那是唯一的联网动作）。`[本地]`
- 两者都不可用 → `RuntimeError`，且**不创建输出目录**（检查在 `mkdir` 之前）。`[本地]`
- **失败不自动换后端**：local 转换失败不会重试 Docker，反之亦然；重试属调用方决策。`[本地]`
- 本机现状（本轮只读探测）：`resolve_msconvert()` 命中，`resolve_docker()` 为 `None` ⇒ **只有 local 可达**，Docker 路线在本机不可达。`[本地]`
- 本机 msconvert 版本 **4.0.26337-e0e1b9e**；其 `--help` 与官方 master `msconvert-help.txt` 的 1–322 行逐行一致（选项段与过滤器段），故本机 filter/选项语义可按该官方 help 引用。`[官方]` + `[本地]`

### 3.5 边界与不保证

- **输入已是 mzML → 不该调用本入口**：`_discover_raw_files` 只收 `.raw`，把只含 mzML 的目录传进来会得到 `FileNotFoundError`。「Skip for existing mzML」是规划层约定，不是函数内跳过分支。`[本地]`
- 子目录不递归；目录式厂商格式（`.d`/`.wiff` 等）一律不识别。`[本地]`
- **`validate_mzml` 只做结构校验，不证明下游 mzR/XCMS 可读**。既有观测：本入口同一发行版转出的真实 Thermo RAW（Q Exactive Focus）被 `mzR 2.40.0` 拒绝，报 `Invalid cvParam accession "1002993"`（证据目录在兄弟工作区 `../MOA_LX_TST/outputspace/20261204_170652_852829/`，**不在本检出**）。本入口也不替换仪器元数据，故该术语问题不经本入口解决。`[本地]`
- 转换成功不等于所有厂商 RAW 一定可读：读取失败会以非零退出码/结构校验不过暴露，**不会静默成功**。`[本地]`

## 4. 未核实

1. `peakPicking cwt` 在本机 4.0.26337 的**实际**回退行为——只有官方 help 文本断言，未运行转换验证（纪律禁止执行真实转换程序）。
2. `vendor` 在**无厂商库**环境下的实际回退行为——未实测；且本机发行版自带厂商 DLL，该场景在本地不可构造。
3. peakPicking 之后未传 `metadataFixer` 是否真在本入口产物中造成 TIC/BPI 不一致——未做对照实测。
4. 目录里的 `.raw` 属 **Thermo 还是 Waters** 的读取差异——本机只有 Thermo RAW 的既有成功记录，无 Waters `.raw` 观测。
5. `mzR` **版本与兼容性的对应关系**——只核到 `mzR 2.40.0` 拒 `MS:1002993` 的既有记录，无其它版本/其它仪器对照。
6. **Docker 路线完全未实测**（本机无 docker）：仅据代码与官方格式表描述；镜像内 `msconvert.exe`（`chambm/pwiz-skyline-i-agree-to-the-vendor-licenses:latest`）的具体版本同样未核实。
7. 4.0.26337 发行版与官方 master 源的行为是否**逐 commit** 一致——只 diff 了 `--help` 文本 1–322 行，属间接支持而非严格证明。
8. Chambers 2012 的 Supplementary Table 3/4 与 Supplemental Text 2 **未取得**（PMC EFetch 只回主文与补充材料壳），故相关补充内容不可引用，也不得写成「官方没有说明」。
9. 旧公开名 `data_transformation_proteowizard*` 的参数行为与本入口的差异边界——未逐参数核对（非公开入口，不影响本入口结论）。

## 5. 主要来源

- [官方] ProteoWizard `msconvert` 官方 `--help` 全文，master 分支 `pwiz_tools/Commandline/msconvert-help.txt`（389 行，2026-11-18 最后提交 `2312d74177`；访问日期 2026-12-18，本地副本 `scripts/msconvert-help.txt`）。本手册引用其行号：返回码第 4 行；`--64`/`--inten32`/`--noindex`/`--zlib` 第 26/31/38/40 行；过滤器次序提示第 75 行；`peakPicking` 第 106-110 行；`metadataFixer` 第 129-130 行。
- [官方] ProteoWizard 官方源码 master `MsConvert/src/{Program,ArgParser,Converter}.cs`（GitHub contents API，本地副本 `scripts/Program.cs.txt` 等）：`Program.cs` 给出返回码 0/1/2 与「0 = 全部转换成功」。
- [官方] 本机安装发行版自带 `--help` 输出：自报 `ProteoWizard release: 4.0.26337 (e0e1b9e)`，与上述官方 help 1–322 行逐行一致；本机发行版 `$CONDA_PREFIX/opt/proteowizard-4.0.26337-e0e1b9e/` 含 `Pwiz.Vendor.*.dll` 与 Thermo/Bruker/Waters EULA 文本。该证据目录在兄弟工作区 `../MOA_LX_TST/outputspace/20261204_170652_852829/`，**不在本检出**。
- [官方] ProteoWizard 用户文档「Supported Formats / Proprietary Formats」，<https://proteowizard.sourceforge.io/doc_users.html>（访问 2026-12-18，本地副本 `scripts/doc_users.html`）。
- [官方] ProteoWizard 项目页「ProteoWizard Technical Documentation: msconvert」，<https://www.proteowizard.org/tools/msconvert.html>（访问 2026-12-18）。
- [论文] Kessner 2008（DOI 10.1093/bioinformatics/btn323，PMC2732273）与 Chambers 2012（DOI 10.1038/nbt.2377，PMC3471674）：两篇分别描述早期版本与 ProteoWizard 3.0，**不能**用来推定当前 CLI 参数、默认精度/压缩/过滤器行为；完整题录见 `evidence.md`。
- [本地] 代码定位：`src/tools/shared/conversion/proteowizard.py`（实现与转换契约）、`_mzml_validation.py`（结构校验）、`src/mcp_server/registrations/data_conversion.py`（注册与包装）、`src/platform_utils.py:179-191`（`resolve_msconvert`）、`src/module_handoff.py:48-60`（托管参数）、`src/tool_catalog.json`（本入口条目，**无 `parameters` 字段**）、`README.md:341-370`、`src/tools/shared/conversion/README.md`、`src/tools/ms_preprocessing/README.md:66-72`。
- 完整题录、行号定位与逐条未核实原因见同目录 `evidence.md`。
