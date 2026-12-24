# evidence.md — `convert_raw_to_mzml_msconvert` 人工查证附录

**B 不读本文件**（`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`）。本文件放完整来源题录、
行号定位、逐条未核实原因，以及本轮复核对既有记载的更正。
查证日期：2026-12-18（北京时间）。项目根：`<repo_root>`。
取证件目录：`outputspace/20261218_111029_634698/scripts/`（`msconvert-help.txt`、`doc_users.html`、
`Program.cs.txt`、`ArgParser.cs.txt`、`Converter.cs.txt`、`kessner_pmc.xml`、`chambers_pmc.xml` 等）。

---

## 一、来源题录（四类标签逐条）

### 1.1 `[官方]` 上游官方文档 / 官方源码 / 发行版实文件

| # | 题名 | 版本/身份 | URL 或本地定位 | 访问日期 | 本手册引用点 |
|---|---|---|---|---|---|
| S1 | ProteoWizard「ProteoWizard Technical Documentation: msconvert」 | 页面无年份；内嵌官方 help 文本 | <https://www.proteowizard.org/tools/msconvert.html>（由 `proteowizard.sourceforge.io` 301 跳转） | 2026-12-18 | 仅说明 msconvert 为命令行格式转换工具，完整参数由 S2 提供 |
| S2 | `msconvert-help.txt`（官方 msconvert 完整 `--help`） | master 分支快照，389 行，末次提交 `2312d74177`（2026-11-18） | <https://raw.githubusercontent.com/ProteoWizard/pwiz/master/pwiz_tools/Commandline/msconvert-help.txt>；本地副本 `scripts/msconvert-help.txt` | 2026-12-18 | 返回码（第 4 行）、`--64`(26)、`--inten32`(31)、`--noindex`(38)、`-z/--zlib`(40)、`--help-filter`(68)、过滤器次序提示(75)、`peakPicking`(106-110)、`metadataFixer`(129-130)、`--show-examples`/`--doc`(69-70) |
| S3 | 本机安装版 msconvert 的 `--help` 实际输出 | 自报 `ProteoWizard release: 4.0.26337 (e0e1b9e)`，`Build date: Dec 4 2026 04:57:36` | `../MOA_LX_TST/outputspace/20261204_170652_852829/msconvert-help.log`（**不在本检出**） | 2026-12-04 采集 | 与 S2 逐行 diff：**1–322 行完全相同**（选项段 + 过滤器段），差异仅在 S2 多出 Examples 与版本块 |
| S4 | ProteoWizard「Supported Formats / Proprietary Formats」 | 页面无年份，Windows 视角 | <https://proteowizard.sourceforge.io/doc_users.html>；本地副本 `scripts/doc_users.html` | 2026-12-18 | 开放格式 mzML 1.1/1.0、mzXML、MGF、MS2/CMS2/BMS2、mzIdentML；厂商表含 Thermo `RAW` 与 Waters `MassLynx .raw`/UNIFI；「vendor formats require Windows with vendor libraries」 |
| S5 | 官方源码 `pwiz_tools/Commandline/MsConvert/src/{Program,ArgParser,Converter}.cs` | master | GitHub contents API；本地副本 `scripts/Program.cs.txt`、`ArgParser.cs.txt`、`Converter.cs.txt` | 2026-12-18 | `Program.cs`：返回 0 = 全部转换成功、1 = 任一失败、2 = 命令行错误；`Converter.cs`：过滤器经 `SpectrumListFactory.Wrap` 顺序包装 |
| S6 | 本机发行版自身文件 | `$CONDA_PREFIX/opt/proteowizard-4.0.26337-e0e1b9e/` | 本轮只读列举 | 2026-12-18 | 含 `Pwiz.Vendor.{Agilent,Bruker,Sciex,Sciex.Wiff2,Shimadzu,Thermo,Waters,UIMF,UNIFI,Mobilion}.dll` 与 `EULA.{Thermo,Bruker,Waters}.txt`；无 Wine |

### 1.2 `[论文]` 方法论文（**早期版本，不得用于推定当前 CLI 语义**）

| # | 题录 | 定位 | 版本边界 | 可引用内容 |
|---|---|---|---|---|
| P1 | Kessner D, Chambers M, Burke R, Agus D, Mallick P. *ProteoWizard: open source software for rapid proteomics tools development.* Bioinformatics 2008;24(21):2534-2536. DOI **10.1093/bioinformatics/btn323**；PMC2732273；PMID 18606607 | `scripts/kessner_pmc.xml` | 描述-ProteoWizard 早期版本 | 「Vendor proprietary formats are handled with a **plug-in reader interface**」；「ProteoWizard currently supports reading of mzML, mzXML and Thermo RAW files」「As vendor libraries are subject to platform restrictions some features … may only be available if a vendor library is found at runtime」「released under the **Apache v2** license」 |
| P2 | Chambers MC, Maclean B, Burke R, Amodei D, Ruderman DL, Neumann S, Gatto L, Fischer B, et al. *A cross-platform toolkit for mass spectrometry and proteomics.* Nat Biotechnol 2012;30(10):918-920. DOI **10.1038/nbt.2377**；PMC3471674；PMID 23051804 | `scripts/chambers_pmc.xml` | 「With version **3.0** of the ProteoWizard Toolkit…」 | 「small, useful applications, listed in **Supplementary Table 4** … support data conversion (**msConvert**, msConvertGUI, idConvert)」；分析层「peak picking … in development」 |

两篇论文**不支持**当前 `--filter` 语法、默认精度、默认压缩、默认写索引、返回码。旧 `skills/software-params/msconvert/kessner-2008-msconvert/evidence.md` 已声明「旧摘录未找到现代 peakPicking/zlib/64-bit 的 CLI 数字或默认值」，本轮独立复核一致。

### 1.3 `[本地]` MOA 实现契约（逐项带行号）

| 事实 | 定位 | 本轮核对方式 |
|---|---|---|
| 注册：`register_data_conversion(mcp)` 返回两个名字 | `src/mcp_server/registrations/data_conversion.py:26-41` | 实读 |
| MCP 包装签名 `(input_dir, output_dir, peak_picking=True)`，转换器异常不捕获 | `data_conversion.py:17-23` | 实读 |
| 实现唯一：`convert_raw_to_mzml_msconvert_impl`，签名 `(input_dir, output_dir, peak_picking=True)` | `src/tools/shared/conversion/proteowizard.py:243-324` | 实读 |
| `peak_picking=True` → `msconvert_args.extend(["--filter","peakPicking vendor msLevel=1-"])`；`False` → 不追加 | `proteowizard.py:300-301` | 实读 |
| 固定 `--mzML --64 -o <out> --outfile <name>`，不传 zlib/compress/32/noindex/chromatogramFilter | `proteowizard.py:292-299` | 实读 |
| `_discover_raw_files`：`resolve()`、`.raw` 大小写不敏感、按 `p.name` 排序、不递归、无匹配 `FileNotFoundError` | `proteowizard.py:164-181` | 实读 |
| **无「输入已是 mzML 就跳过」分支** | `_discover_raw_files` + 主流程全段 | 实读；分支不存在 |
| `_guard_conversion_target`：目标与 `<name>.idx` 冲突即 `FileExistsError`，不删除 | `proteowizard.py:142-161` | 实读 |
| `_DEFAULT_CONVERT_TIMEOUT_SECONDS = 600` | `proteowizard.py:127`、`207` | 实读 |
| 退出码非 0 判失败；退出码 0 仍调 `validate_mzml` | `proteowizard.py:223-238` | 实读 |
| 失败聚合：`continue` 继续其它文件；末尾 `raise RawConversionError`（含 `输出已保留以供诊断`） | `proteowizard.py:130-139`、`308-324` | 实读 |
| `validate_mzml` 检查项：非空、XML 完整、标准 mzML 层级和命名空间、恰好一个 `run` 与 `spectrumList`、仅统计直属谱图、非负整数 `@count` 与实际谱图数一致且谱图数 > 0 | `src/tools/shared/conversion/_mzml_validation.py` | 实读 |
| 运行时解析顺序 | `src/platform_utils.py:179-191`（`MOA_MSCONVERT_PATH` → `Path(sys.executable).resolve().parent/"msconvert"` → `$CONDA_PREFIX/bin/msconvert` → `shutil.which`） | 实读 |
| local 优先、Docker 回退、失败不换后端 | `proteowizard.py:75-94`；`README.md:352-356` | 实读 |
| Docker 镜像 `chambm/pwiz-skyline-i-agree-to-the-vendor-licenses:latest`（显式 tag，不锁 digest）；`_verify_docker_image` 进程内只验一次，首次才可能 `docker pull` | `proteowizard.py:19`、`25-68`、`97-119` | 实读 |
| 不可用 → `RuntimeError`，且在 `output_abs.mkdir` 之前 | `proteowizard.py:271-281` | 实读 |
| `peak_picking` **不在**执行器托管参数集合 | `src/module_handoff.py:48-60`（`{"output_dir","metadata_csv",primary} ∪ file_input_parameters`）；本入口 `primary_input.parameter="input_dir"` | **本轮实测**：`executor_owned_parameters(entry, {"required":["input_dir","output_dir"],...}, {})` → `['input_dir','metadata_csv','output_dir']` |
| catalog 条目：`requires_external_runtime=true`、`implementation_status=requires_external_runtime`、`support_status=supported`、`stage=data_conversion`、`primary_input=input_dir`、`primary_output=output_dir`、**无 `parameters` 字段** | `src/tool_catalog.json`（`keyword="msconvert"` 条目） | 本轮读回 |
| 运行时现状（本机只读探测） | `resolve_msconvert()` → `<conda_env>/moa/bin/msconvert`（`/bin/sh` 转发 `exec "$(dirname "$0")/../opt/proteowizard-4.0.26337-e0e1b9e/msconvert"`）；`resolve_docker()` → `None`；`which docker` 无 | 本轮实测 |
| 下游限制既有记录：`mzR 2.40.0` 拒 `MS:1002993`（Q Exactive Focus） | `README.md:358-368`；原始日志 `../MOA_LX_TST/outputspace/20261204_170652_852829/r-mzr-read.log`（**不在本检出**） | 引用既有记录，未重跑 |
| 成功路径才产出 JSON + `_provenance/acquisition_samples.csv`（前缀命中 `convert_raw_to_mzml*`） | `src/mcp_server/registrations/_legacy_result.py:56-75` | 实读 |
| OpenMS 需要 profile 输入 | `src/tools/ms_preprocessing/openms.py:883`（`PeakPickerHiRes requires profile spectra; … contains no profile spectrum`）；`src/tools/ms_preprocessing/README.md:66-72` | 实读 |

---

## 二、本轮对既有记载的更正 / 补充（与调查报告的比较）

主代理复核结论为「通过，无事实错误」。本轮重新核实后**未发现与 `reports/01_convert_raw_to_mzml_msconvert.md` 相冲突的事实**；仅有 2 处**非冲突的措辞精度补充**：

1. **工具 description 里的 `Skip for existing mzML` 与 catalog `limitations` 第一条同义**。报告 §1.1 把 `Skip for existing mzML.` 记在 description 内，catalog 条目把同类措辞放在 `limitations[0]`；两处都在，不是替代关系（本轮分别读回 `data_conversion.py:35-40` 与 `tool_catalog.json`）。结论不变：**代码里没有跳过分支**。
2. **托管参数集合本次以运行时实测确认**（报告 §4 用 `src/executor.py:515` 的 `{"output_dir","metadata_csv",*(derived)}` 描述执行管线侧集合；本手册采用的 `{output_dir, metadata_csv, primary_input} ∪ file_input_parameters` 是 `src/module_handoff.py:48-60` 的 `executor_owned_parameters` 口径）。两者对「`peak_picking` 不受托管」的结论一致。

---

## 三、逐条未核实（写原因；不得改写为「官方没有说明」）

| # | 未核实项 | 原因 | 现状证据强度 |
|---|---|---|---|
| U1 | `peakPicking cwt` 在本机 4.0.26337 的**实际**回退行为 | 纪律禁止执行真实转换程序；只有 S2/S3 的 help 文本断言「not yet available … falls back to the local maxima algorithm」 | 官方 help 文本（非实测） |
| U2 | `vendor` 在**无厂商库**环境下的实际回退 | 同上禁跑；且本机发行版**自带** `Pwiz.Vendor.*.dll`，该场景在本地不可构造 | 官方 help 文本（非实测） |
| U3 | 未传 `metadataFixer` 是否真造成 TIC/BPI 与修订谱图不一致 | 未做对照实验；只据 S2 第 130 行推断 | 官方文本 + 模型推断 |
| U4 | `.raw` 属 **Thermo 还是 Waters** 的读取差异 | 无真实 Waters `.raw` 数据；禁跑。官方表同时列 Thermo `RAW` 与 Waters `.raw` | 官方表 + 本地约束 |
| U5 | `mzR` 版本与兼容性的对应关系 | 只核到 `mzR 2.40.0` 拒 `MS:1002993` 的既有记录，无其它版本/仪器对照 | 单一既有观测 |
| U6 | **Docker 路线未实测**，镜像内 `msconvert.exe` 版本未知 | 本机无 `docker` 可执行文件与 daemon；`docker pull` 属联外网写动作 | 仅代码与官方映射表 |
| U7 | 4.0.26337 发行版与 master 源是否**逐 commit** 一致 | 只 diff `--help` 文本 1–322 行；下载件是 master 文本，非该版本确切 commit | 良好支持但非严格证明 |
| U8 | Chambers 2012 Supplementary Table 3/4 与 Supplemental Text 2 | PMC EFetch 只回主文与补充材料壳，本轮未下载解析。**不得据此写「官方没有说明」** | 未取得 |
| U9 | 本入口不支持 `--filter` 组合（如 `zeroSamples`/`msLevel`）的实际后果 | 静态读码已知不传；未运行验证 | 代码事实（非实测） |
| U10 | 旧公开名 `data_transformation_proteowizard*` 与本入口的逐参数行为差异 | 那两个名字**不在 29 个公开入口内**，未逐参数核对 | 未核对 |

**纪律声明**：以上条目在 `SKILL.md` §4 已按同序写出；未把「本次没查到」表述成「官方没有说明」。

---

## 四、项目外取证与边界

- 本轮**未**执行任何真实转换程序、**未**提交 Git、**未**调用真实模型 API、**未**改任何代码/schema/描述。
- 引用但不复制的既有证据位于兄弟工作区：`../MOA_LX_TST/outputspace/20261204_170652_852829/`（含 `msconvert-help.log`、`verification.json`、`r-mzr-read.log`、mzML 产物与 MCP 日志）。该目录**不在** `MOA_LX_TST_rev3_fix` 检出内。
- 本机运行时探测为**只读**：`resolve_msconvert()` 命中 conda 环境转发脚本，`resolve_docker()` 为 `None`；发行版目录只做了 `ls`。
- 本目录的 `SKILL.md` 与 `evidence.md` 是本子代理本轮唯一写入的两个文件。
