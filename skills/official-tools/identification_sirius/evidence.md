# evidence · `identification_sirius`（B 官方工具文档建设 · 23）

本文件是 `SKILL.md` 的证据底账：完整来源题录、逐条代码定位、本轮建设阶段复核记录、逐条未核实原因。
**B 不读本文件**（`load_skill_for_tool` 只读 `SKILL.md`），B 需要的要点全部已写进 `SKILL.md` 正文。

- 建设子代理：负责入口 `identification_sirius`（29 个公开入口之一）
- 建设日期：2026-12-19（北京时间）
- 权限声明：**只写** `skills/official-tools/identification_sirius/{SKILL.md,evidence.md}`，另把临时复核脚本写到
  `outputspace/20261218_111029_634698/scripts/identification_sirius/build_verify_sirius_manual.py`。
  **未**改任何 `src/`、`plan/`、`agent_b/`、`agent_c/`、`web_frontend/`、`tests/`、台账、工具描述/schema；
  **未**提交 Git；**未**调用真实模型 API；**未**执行真实鉴定程序（本轮**未**运行 SIRIUS 的 formulas/fingerprints/classes/structures 任何一段）；**未**下载模型或数据库。
- 上游调查报告：`outputspace/20261218_111029_634698/reports/23_identification_sirius.md`（已复核，结论「通过」）；
  复核结论：`复核记录.md`「23 · identification_sirius」一节。

---

## 0. 本轮（建设阶段）复核方式与结果

复核脚本：`outputspace/20261218_111029_634698/scripts/identification_sirius/build_verify_sirius_manual.py`
（只读：签名 `bind`、真实历史产物读表头、catalog 读取、源码注释 grep、consensus 签名读取。**不启动 SIRIUS**）。
另做了 2 次**只读**二进制自述探测：`sirius login --show`、`sirius --version`、`sirius summaries --help`（不触发任何计算、不下载）。

| # | 断言 | 复核方式 | 结果 |
|---|---|---|---|
| V1 | MCP 3 参数；`parameters` 严格按生产函数签名绑定，共 4 个键 | `inspect.signature(sirius_annotation_impl)` → `['input_dir','output_dir','profile','database','timeout','sirius_bin']`，默认 `orbitrap`/`pubchem`/`7200`/`None` | **一致** |
| V2 | 未知键被拒而非忽略 | `sig.bind(..., cores=4)`/`bogus`/`ppm_max`/`top_k_summary` 均 `TypeError: got an unexpected keyword argument` | **一致** |
| V3 | 静默错配① `Feature_ID` vs `feature_id` | 实读 `_de_novo.py:986-989`（`if row.get("Feature_ID")` 守卫在先）；历史真实输入表 `20261208_163223_619362/input/differential_feature_table.csv` 表头首列 = **`feature_id`**（小写）；按同逻辑读该表得 `feature_ids` 长度 **0** | **一致，确为静默空列表、不报错** |
| V4 | 静默错配② 结构层 `CSI:FingerIDScore` 未解析 | 实读解析器 `:1018` 候选名仅 `SiriusScore`/`score`/`Score`；历史真实 `summary/structure_identifications.tsv` 表头**含 `CSI:FingerIDScore`**、也含 `SiriusScore`/`TanimotoSimilarity` | **一致**：结构层 score 取不到值 |
| V5 | 历史 50 特征运行 `structure_identifications.tsv` 0 行 | `wc -l` = **1**（仅表头）；`summary/formula_identifications.tsv` = **51**（50 数据行） | **一致** |
| V6 | MGF 身份字段 | 历史真实 MGF 出现键仅 `TITLE`/`PEPMASS`/`RTINSECONDS`/`CHARGE`，**无 `FEATURE_ID`/`SCANS`** | **一致** |
| V7 | `requires_external_runtime=true` 只说明「有二进制」 | `ls -l ~/.conda/envs/moa/bin/sirius` → 符号链接到 `opt/sirius-6.6.4/sirius/bin/sirius`（存在） | **一致** |
| V8 | 本机 6.6.4 **未登录** | `sirius login --show` → `No login Found: Not Logged in, No valid refresh token Available` + `Not logged in.` | **一致** |
| V9 | 注释① `write-summaries` 无 `--format` 已过期 | 注释原文在 `_de_novo.py:883`；`sirius summaries --help` 实测 `--format=<format>  Output format for summaries. Valid values: TSV,` | **一致**：6.6.4 确实支持 `--format`，注释失真 |
| V10 | 注释② 阶段 1「无需登录」与 6.6.4 不符 | 注释原文 `_de_novo.py:1266`；`sirius --version` → `You run SIRIUS 6.6.4 on linux_amd64`，`--workspace` 初始化为 `<user_home>/.sirius-6.6` | **一致**（未登录即拒由 23 号报告实测举证，本轮沿用） |
| V11 | 注释③ `executable_here="unverified"` | `src/tools/identification/sirius.py:48`；该字段是「不探测」声明，与二进制实际存在不矛盾 | **一致** |
| V12 | 接 consensus：候选表 `tool` 字面值 `SIRIUS` | 实读 `_de_novo.py:1315-1316` `publish_pathway_candidates(input_dir, output_abs, <...candidates.csv>, tool="SIRIUS")`；`consensus.py:31` 签名 `(input_dir, output_dir, candidate_csv, *, tool)` | **一致** |
| V13 | catalog / frontdoor 定位 | 实读 `src/tool_catalog.json` 的 `identification_sirius` 条目（`keyword/module/submodule/stage/implementation_status/requires_external_runtime/backend/module_methods/dispatch.routes[0]`）与 `frontdoors.py:127-129,165` | **一致**；`selector_parameters=[]`（无选择器） |
| V14 | score 语义官方原文 | 复核 `scripts/identification_sirius/v6docs_methods-background_.txt` 原文抽查命中逐字一致 | **一致** |
| V15 | `publish_pathway_candidates` 写 `annotation_candidates.csv` + audit + 可选 feature view | `consensus.py:31-112` 代码阅读 | **一致**（本轮**未执行**该函数） |

**与调查报告不一致之处**：**无实质不一致**（V1–V15 全部与 23 号报告及复核记录相符）。
两处**措辞层面的补充/更正**，已据此撰写 `SKILL.md`：

1. **「Dührkop 2021 ZODIAC」题录不存在**（任务起点线索中的偏差，23 号报告 §2.2 已更正）→ 本文按
   **Ludwig M 等 2020 *Nat Mach Intell* 2:629-641, 10.1038/s42256-020-00234-6** 记载，并保留「仅题录核实」。
2. **Böcker 2009 的 DOI 是 `10.1093/bioinformatics/btn603`**（非 `btp327`）——23 号报告已纠正，本文沿用。

---

## 1. 代码定位（`[本地]`）

| 层 | 位置 | 内容 |
|---|---|---|
| MCP 注册 | `src/mcp_server/registrations/frontdoors.py:127-129` | `identification_sirius_tool(input_dir, output_dir, parameters=None)`，函数体一行 `return _dispatch("identification_sirius", {...}, parameters)` |
| MCP 描述 | `frontdoors.py:165` | `[Category: library_matching] 04 Existing SIRIUS CLI formulas/fingerprints/classes/structures/summary pipeline. Actual SIRIUS executable and CSI:FingerID account/service required; no generic replacement.` |
| catalog | `src/tool_catalog.json`（`keyword=identification_sirius`，行约 1358-1424） | `module=04_identification`、`submodule=sirius`、`stage=library_matching`、`implementation_status=requires_external_runtime`、`requires_external_runtime=true`、`backend="sirius existing external producer"`、`module_methods.identification_sirius={callable: identification_sirius_tool, file: frontdoors.py}`、`dispatch.selector_parameters=[]`、`routes[0].backend_tool="SIRIUS"`、`routes[0].legacy_tool="sirius_annotation"`、`routes[0].implementation={module: src.tools.identification.sirius, callable: sirius_annotation}`、`resource_parameters=["sirius_bin"]`、`required_parameters=["input_dir","output_dir"]` |
| 兼容别名壳 | `src/tools/identification/sirius.py`（56 行） | 文件头自述 contains **no** algorithm；`sirius_annotation = _sirius_annotation_impl`；旧名 `sirius_unknowns_annotation`；`:48` `tool_identity["executable_here"]="unverified"` |
| **真实实现** | `src/tools/identification/_de_novo.py:1067` `sirius_annotation_impl` | 唯一编排点；旧名包装 `sirius_unknowns_annotation_impl`（`:1322`）委托 |
| 可执行文件发现 | `_de_novo.py:653-728` `_find_sirius` / `_SIRIUS_CANDIDATE_GLOBS` | `sirius_bin` > `SIRIUS_BIN`/`SIRIUS_EXE` > `shutil.which("sirius")` > 常见目录 > conda envs/pkgs 扫描；自动探测会跳过无法启动的候选 |
| conda 前缀 | `:730-748` `_sirius_conda_prefix` | `.../envs/<name>/bin/sirius` 与 `.../pkgs/sirius-ms-*/bin/sirius` 两种布局，用于设 `CONDA_PREFIX` |
| 版本探测 | `:813-866` `_sirius_version` | 正则 `SIRIUS (\d+)\.(\d+)\.(\d+)`；成功结果进程内缓存（JVM 启动 ~44 s，见 `:750-756` 注释） |
| 命令构造 | `:868-933` `_build_sirius_commands` | 6.6+/6.0-6.5/5.x 三支；6.6+ 阶段 2 = `--recompute -o <project> fingerprints classes structures --database <db>`；5.x 用 `--input/--project` + 单数子命令 |
| 汇总解析 | `:935-1062` `_parse_sirius_summaries` | 优先 `compound_identifications.tsv` → `structure_identifications.tsv` → `formula_identifications.tsv`（`preferred` 列表 + `_find_summary` 模糊匹配）；每个特征取 rank=1 |
| 静默错配① | `:986-989` | `feature_ids = [row["Feature_ID"] for row in csv.DictReader(fh) if row.get("Feature_ID")]`（`if` 守卫在先 ⇒ 不报错、静默空） |
| 静默错配② | `:1018` | `score = row.get("SiriusScore") or row.get("score") or row.get("Score") or ""`（**无 `CSI:FingerIDScore` 候选**） |
| 映射回填 | `:1013-1017` | 仅当 `row.get("mappingFeatureId")` 非空时按 `fid == value or fid.endswith("_" + value)` 匹配 `feature_ids`，命中恰好 1 个才裁短 |
| 输出列 | `:991-993` | `Feature_ID, Rank, Score, MolecularFormula, Adduct, PrecursorFormula, TreeScore, IsotopeScore, NumExplainedPeaks, IonMass, InChIKey, SMILES, SIRIUS_raw` |
| 占位结果 | `:997-1004` | 无注释文件时写 `(no summaries)` 行 + 说明「SIRIUS 运行成功但未生成注释汇总，请检查登录/网络与数据质量」 |
| 候选全表 | `:1046-1050` | 写 `sirius_annotation_candidates.csv`（全部候选行） |
| 入口校验 | `:1112-1122` | `differential_spectra.mgf` → `FileNotFoundError: MGF 文件不存在`；`differential_feature_table.csv` → `FileNotFoundError: 特征表不存在` |
| 缺二进制 | `:1125-1146` | `FileNotFoundError`，含安装地址 + 三种发现方式 + 「检测到以下 SIRIUS 候选，但均无法启动」明细；**不静默回退** |
| 目录与 workspace | `:1149-1172` | `sirius_project`/`sirius_summary`/`sirius_workspace`；`_clean_dir(summary_dir)`；6.6+ `project_dir += ".sirius"` 且已存在 → `FileExistsError`；5.x `_clean_dir(project_dir)`；workspace = `MOA_SIRIUS_WORKSPACE` > `~/.sirius-<major>.<minor>` > `<output>/sirius_workspace` |
| 运行环境 | `:1174-1180` | `PATH` 前置 bin 目录；`CONDA_PREFIX=conda_prefix`；若 `conda_prefix/bin/java` 存在则设 `JAVA_HOME` |
| 阶段执行 | `:1204-1312` | 逐段 `subprocess.run(capture_output, timeout=timeout, env=env)`；`TimeoutExpired` → `RuntimeError` |
| SEVERE 正则 | `:1190-1191` | `severe_pat = SEVERE\|Login ERROR\|Unexpected Error\|Could not (find\|open)`；`login_markers = ("SEVERE","Service URL is null","No login Found")` |
| 阶段名 | `:1192-1200` | 6.6+ 阶段 2 名为「CSI:FingerID 指纹、CANOPUS 与结构数据库搜索」 |
| 阶段 1 唯一豁免 | `:1232-1241` | SEVERE 仅为 `Error getting version`（异步版本检查）且含 `Workflow has been finished` 时忽略 |
| 参数错误 | `:1242-1247` | `Unmatched arguments?\|Unknown options?\|Unknown command\|Missing required` → `RuntimeError … 参数错误` |
| 登录检测 | `:1248-1255` | 6.6+ 且匹配 `Login ERROR\|Please Login\|Not logged in\|No login Found` → `RuntimeError` + `sirius --workspace=<ws> login --email … --password` 提示 |
| 阶段 1 失败 | `:1257-1274` | `returncode != 0 or severe` → `RuntimeError`（6.6 提示需登录与许可；5.x 提示本地分子式无需登录、阶段 2 会 WARN 降级） |
| 阶段 2 降级 | `:1275-1298` | 仅 `returncode != 0` 抛错；SEVERE → WARN 继续，保留阶段 1 结果 |
| 阶段 3 降级 | `:1299-1311` | 仅 `returncode != 0` 抛错；SEVERE → WARN 后仍尝试解析既有文件 |
| 解析 + 发布 | `:1313-1317` | `_parse_sirius_summaries(summary_dir, feat_csv, output_abs)` → `publish_pathway_candidates(input_dir, output_abs, <...candidates.csv>, tool="SIRIUS")` |
| consensus 侧 | `src/tools/identification/consensus.py:31-112` | `publish_pathway_candidates(input_dir, output_dir, candidate_csv, *, tool)`；`normalize_annotations` → 无 `tool` 列则填 `tool`；`identity_status="putative_candidate"`；`structure_identity_key` 用 `normalize_inchikey`；SMILES 存在且有 RDKit 时反推 InChIKey 并记 `structure_identity_conflict`；写 `annotation_candidates.csv` + `annotation_candidates_audit.json`（含 `candidate_source`/`source_sha256`/`n_candidate_rows`/`tool`/`feature_namespace`/`provenance_source`/`identity_scope`）；有 namespace 时 `write_feature_views` |
| 运行时能力探测 | `plan/runtime_capabilities.py:200-206` | `inspect_resources("SIRIUS")` 无启动器 → `unavailable` + `No startable SIRIUS launcher found by the producer resolver`；找到 → `unknown` + `Launcher version observed; login, service and annotation not tested` |
| 测试约束 | `tests/test_b_mcp_exposure.py` | 冻结 29 个入口名与 19 个 schema 哈希（本入口名不可改） |

### 1.1 历史真实产物（只读复核，本机）

| 目录 | 内容 | 本轮复核 |
|---|---|---|
| `outputspace/20261208_163223_619362/` | 50 特征成功运行 | `formulas.exit-code.txt`=0、`summaries.exit-code.txt`=0；`summary/formula_identifications.tsv` **51 行**（50 数据行）；`summary/structure_identifications.tsv` **1 行（仅表头，0 数据行）**；输入 MGF 身份字段仅 `TITLE/PEPMASS/RTINSECONDS/CHARGE`；输入特征表首列 **`feature_id`**（小写） |
| `outputspace/20261208_155916_341233/` | 1358 特征正式入口运行 | `sirius-full-run-receipt.json`：`status=FAILED`、`elapsed_seconds=161.633`、阶段 1 `exit code -9`；日志大量 `Compound null ignored because of: Do not support multiple charges yet.`；`run_sirius_full.py` 调用的是**公开入口** `identification_sirius_tool(..., {'profile':'orbitrap','database':'pubchem','timeout':3600,'sirius_bin':…})`（旁证 §2 参数结论） |
| `outputspace/20261208_170000_sirius_full_formula/` | 仅 formulas 阶段产物 | 未逐项核查（23 号报告附录 B 同此） |

---

## 2. 上游官方来源题录（`[官方]`，全部 2026-12-18 只读 `curl` 取得，转写在 `scripts/identification_sirius/`）

| # | 题名 | 版本/站点 | URL | 用到的章节 |
|---|---|---|---|---|
| O1 | SIRIUS Documentation（首页/导航） | SIRIUS 6 官方文档站 | <https://v6.docs.sirius-ms.io/> | 全站导航 |
| O2 | SIRIUS Workflows / Methods background | SIRIUS 6 | <https://v6.docs.sirius-ms.io/methods-background/> | 「SIRIUS Workflows」「De novo annotation」「Formula database search」「Bottom-up search」「Isotope pattern analysis」「Fragmentation tree computation」「ZODIAC」「CSI:FingerID 指纹预测」「CSI:FingerID 结构库检索」「Expansive search」「Confidence assessment with COSMIC」「CANOPUS」「MSNovelist」 |
| O3 | SIRIUS CLI | SIRIUS 6 | <https://v6.docs.sirius-ms.io/cli/> | 工具分类与可链式串联、`--recompute` 语义（「重算会删除下游」）、默认不覆盖已有结果、「只执行显式指定的子命令」、`-p qtof\|orbitrap`、`--ppm-max`/`--ppm-max-ms2`、qtof 10 ppm / orbitrap 5 ppm、`formulas`/`fingerprints`/`classes`/`structures`/`zodiac`、中断后重跑可续算 |
| O4 | SIRIUS IO | SIRIUS 6 | <https://v6.docs.sirius-ms.io/io/> | 支持格式、**`all data must be centroided`**、MGF 格式（无 `FEATURE_ID` 用 `SCANS`）、`mappingFeatureId` 规则、`formula_identifications.*`、`structure_identifications.*`、`canopus_*_summary`、`denovo_structure_identifications`、`spectral_matches`、mzTab-M |
| O5 | Installation | SIRIUS 6 | <https://v6.docs.sirius-ms.io/install/> | Linux zip 版路径、**User account and License (since v5.0.0)**、Gurobi/CPLEX、代理、系统要求（Quad Core、16 GB RAM、≥2 GB/核、SSD、≥1 Mbit/s 网络、`If SIRIUS cannot connect to the Internet, it will report at what stage the error occurred.`） |
| O6 | Account and License | SIRIUS 6 | <https://v6.docs.sirius-ms.io/account-and-license/> | 本地功能（碎裂树+同位素的分子式注释、无需许可）vs **webservice 功能**（CSI:FingerID 结构检索、CANOPUS 分类、MSNovelist）；**「Be aware that molecular formula annotation using database search requires a web service connection.」**；`sirius login -u <email> -p`；refresh_token；学术/非学术许可 |
| O7 | FAQ | SIRIUS 6 | <https://v6.docs.sirius-ms.io/faq/> | 系统要求与 1 Mbit/s 网络；数据是否存服务器（`Data sent to our servers for computation is not stored at rest.`）；**CSI:FingerID score 为负的对数概率（-∞ 最差 … 0 最好）**；「What is considered a "good" value depends heavily on the size and molecular formula」；「Why is the score in the CSV different from the GUI?」（GUI 归一化 0–100%，**6.2 之前 CSV 只有未归一化分**）；训练结构列表可从 WebAPI 下载；`--top-k-summary`；6.6 起服务只监听本机 |
| O8 | Changelog | SIRIUS 6 | <https://v6.docs.sirius-ms.io/changelog/> | **6.6.4 (2026-12-01)**；**6.6.0 (2026-11-27)**：项目可压缩、服务仅本机、**MS/MS 同位素峰建树前移除、常见碎片重新打分、MGF ion source 不再当 adduct ⇒「Some results can differ from 6.5」**、structure summary 新增 `TanimotoSimilarity`；**6.0.0 (2024-06-03)**：MSNovelist、谱库匹配、expansive search、bottom-up、REST API/SDK、**CANOPUS 自动随指纹预测执行**、指纹模型更新、project space 改为 Nitrite 数据库；**5.8.0 (2023-07-01)**：**breaking——summary 文件的排名与排名列名改变**、feature id 作为单独字段、`ConfidenceScore` 显示名由 COSMIC 改为 Confidence、支持 `.mat` PEAKID、`1-/1+` 电荷写法 |
| O9 | Quick start | SIRIUS 6 | <https://v6.docs.sirius-ms.io/quick-start/> | REST API 示例（`db-structures` 返回 `csiScore`，示例值 `-198.41…`、`-217.50…` —— 可见为负）；API 为明文 HTTP，仅可信网络 |
| O10 | Advanced background information | SIRIUS 6 | <https://v6.docs.sirius-ms.io/advanced-background-information/> | 背景说明（PubChem 约 1 亿结构、10 峰 20 ppm 信息量讨论） |
| O11 | SIRIUS 官方 README（boecker-lab/sirius, `stable`） | 徽标 **6.5.4（2026-08-25）** | <https://raw.githubusercontent.com/boecker-lab/sirius/stable/README.md> | AGPL v3；**再分发（含部分）用于商业目的被禁止**；`The SIRIUS web services (CSI:FingerID, CANOPUS, MSNovelist and others) hosted by the Böcker group are for academic research and education use only.`；非学术由 Bright Giant GmbH 许可；主开发者 = Böcker group + Bright Giant GmbH |
| O12 | 本机 SIRIUS **6.6.4** 二进制自述 | 6.6.4 linux_amd64，`~/.conda/envs/moa/bin/sirius` | 只读 `--version`/`--help`/子命令 `--help`/`login --show` | 全局参数（`--workspace`/`--recompute`/`-i`/`-o/-p`/`--cores`/`--log`/`--buffer`/`--noCite`/过滤项 `--mzmin/mzmax/rtmin/rtmax/hasmsms/quality`）；子命令清单；`formulas` 默认 `-p default`、`-c` 默认 10；`structures` 默认 `-d BIO`；`summaries` 有 `--format`（TSV/ZIP/CSV/XLSX）、`--top-k-summary`、`--[no-]top-hit-summary`、`--[no-]full-summary`、`--mztabm`、`--chemvista`；**`login --show` = `Not logged in.`**（本轮再次复核一致） |

> 归类别提醒：O12 属**官方软件自述**，MOA 侧把它当「本地程序默认」列示，**不是**官方文档推荐值。

### 2.1 共享 score 口径的官方原文（本专项统一，由 `identification_annotation_consensus` 主责）

- O2 逐字：`While the CSI:FingerID score is designed to rank different structure candidates for a single feature, it is not well suited to rank the top hits across several features based on their likelihood of being correct.`
- O2 逐字：`The score of a molecular formula candidate is a combination of the isotope pattern score and the fragmentation tree score.`
- O2 逐字（COSMIC）：`this score should not be interpreted as a direct probability of correctness`；`a score of 0.64 approximately corresponded to a 10% FDR. However, this might vary significantly depending on the specific characteristics of your dataset.`
- O7 逐字：`The CSI:FingerID score is inherently negative, as it is a logarithmic probability score ranging from -Infinity (worst) to 0 (best). It is difficult to assess the quality of the top-ranking structural candidate based solely on this score.`
- 复核方式：本轮对 `scripts/identification_sirius/v6docs_methods-background_.txt` 做原文抽查，命中逐字一致。

---

## 3. 方法论文题录（`[论文]`，仅题录核实）

| # | 题名 | 作者 | 年 | 期刊卷页 | DOI | 用途 |
|---|---|---|---|---|---|---|
| P1 | Searching molecular structure databases with tandem mass spectra using CSI:FingerID | Dührkop K, Shen H, Meusel M, Rousu J, Böcker S | 2015（在线 2015-09-21） | PNAS 112(41):12580-12585 | **10.1073/pnas.1509788112** | CSI:FingerID 方法学；本文引用其身份与该论文卡 |
| P2 | SIRIUS: decomposing isotope patterns for metabolite identification | Böcker S, Letzel T, Lipták Z, Pervukhin A | 2009（在线 2008-11-17） | Bioinformatics 25(2):218-224 | **10.1093/bioinformatics/btn603**（**非** `btp327`） | SIRIUS 原始论文（同位素模式分解） |
| P3 | SIRIUS 4: a rapid tool for turning tandem mass spectra into metabolite structure information | Dührkop K, Fleischauer M, Ludwig M, Aksenov AA, Melnik AV, 等 | 2019（在线 2019-03-18） | Nature Methods 16:299-302 | **10.1038/s41592-019-0344-8** | SIRIUS 4 版本 |
| P4 | Database-independent molecular formula annotation using Gibbs sampling through ZODIAC | **Ludwig M**, Nothias L-F, Dührkop K, Koester I, Fleischauer M, 等 | **2020**（在线 2020-10-13） | Nature Machine Intelligence 2:629-641 | **10.1038/s42256-020-00234-6**（更正 10.1038/s42256-020-00259-x） | ZODIAC 公式重排。⚠ **任务起点所称「Dührkop 2021 ZODIAC」不存在**，正确为 Ludwig 2020；**本入口未调用 `zodiac`** |
| P5 | Systematic classification of unknown metabolites using high-resolution fragmentation mass spectra（CANOPUS） | Dührkop K, Nothias L-F, Fleischauer M, Reher R, Ludwig M, 等 | 2020（在线 2020-11-23） | Nature Biotechnology 39:462-471 | **10.1038/s41587-020-0740-8** | CANOPUS；6.6 分支阶段 2 **显式包含 `classes`** |
| P6 | High-confidence structural annotation of metabolites absent from spectral libraries（COSMIC） | Hoffmann MA, Nothias L-F, Ludwig M, Fleischauer M, Gentry EC, Witting M, 等 | 2021（在线 2021-10-14） | Nature Biotechnology 40:411-421 | **10.1038/s41587-021-01045-9** | COSMIC confidence；对应 6.6 输出 `ConfidenceScoreExact`/`ConfidenceScoreApproximate` |
| P7 | Molecular Formula Identification with SIRIUS | Dührkop K, Scheubert K, Böcker S | 2013 | Metabolites 3(2):506-516 | **10.3390/metabo3020506** | 分子式鉴定综述（可选引用，非核心） |

> **论文阈值纪律**：现有论文卡 `skills/software-params/sirius/duehrkop-2015-csifingerid/`（`kind: workflow_reference`，**不是** `tool_documentation`）记载的碎裂树 10 ppm / 0.002 Da、候选数据条件（正离子 CID、GNPS Q-TOF 10 ppm、质量 <1010 Da、≥5 个相对强度 >2% 的峰）、评价集 5923/6258、1415 个指纹位、十折 CV 等，均属**论文实验设置**，不是程序默认、也不是新任务的推荐阈值；`evidence.md` 自述其补充材料未复核，本文不引用任何数值作为取值建议。

---

## 4. 逐条未核实（原因）

| # | 未核实项 | 原因 |
|---|---|---|
| U1 | **SIRIUS 5.x 官方文档站未访问**（如 `v5.docs.sirius-ms.io`） | 只核实 `v6.docs.sirius-ms.io` 可达。⇒ 5.x 命令写法与行为依据**本机 6.x changelog + 工具代码注释**，非 5.x 文档原文；本机只有 6.6.4，5.x 分支**未实测** |
| U2 | **真实登录后的端到端行为**（阶段 2 是否产出结构行、`CSI:FingerIDScore` 实际数值、`--database pubchem` 是否因未下载库而失败） | 纪律禁止执行真实鉴定程序/下载数据库；且本机 `login --show` = `Not logged in.`（V8），**无账户凭据** |
| U3 | **结构数据库本地副本**的来源/大小/更新机制 | 本机未发现 `~/.sirius-6.6/db`（该路径不存在）；官方只说「本地副本、定期更新、对话框可见最近更新日期」。⇒ 即便登录，结构阶段数据库可得性**未核实** |
| U4 | **官方 allowlist 域名清单与代理配置细节** | faq 页只有外链「domains listed here」，本轮未逐一取回 |
| U5 | `sirius-ms.io` 主站 / `sirius-labs.org` / 老安装地址 `bio.informatik.uni-jena.de/software/sirius/` 的当前可达性与内容 | 本轮未逐一访问（21 号报告记 `sirius-labs.org` 不可达）。**不能据此说「官方没有说明」** |
| U6 | **6.0–6.5 分支（`fingerprints structures`，不含 `classes`）是否与那些版本实际行为完全一致** | 无 6.0–6.5 可执行文件；仅据 6.0.0 changelog「CANOPUS 自动随指纹预测执行」推断，**未实测** |
| U7 | 5.x 下 `write-summaries` 的列名/格式具体差异 | 本机无 5.x 可执行文件；仅据 5.8.0 changelog「排名与排名列名有变（breaking）」，**具体旧列名未核实** |
| U8 | **论文补充材料**与部分背景引用（Xing bottom-up、White/Rauf 碎片树加速、Meusel 元素检测、Stravs MSNovelist、Böcker & Dührkop 豁免、Platt、Heinonen、Curry & Rumelhart、CDK、ClassyFire、NPClassifier、MeSH 相关） | 未逐一取 Crossref 题录；均为背景引用，不影响本入口行为结论 |
| U9 | MGF 无 `FEATURE_ID` 时 `mappingFeatureId = <alignedFeatureId>_UNKNOWN_<TITLE>` 的**官方明文出处** | 官方 IO 页只写「无 `FEATURE_ID` 则用 `SCANS`」「`SCANS` 也作 feature 名」；`_UNKNOWN_` 形式的官方措辞**未逐字取到**，本文只据本轮历史真实产物（V6）描述现象，不假称官方明文 |
| U10 | `publish_pathway_candidates` 的**实际执行结果** | 本轮只做代码阅读（V15），**未执行**该函数（会写文件）；其 RDKit 反推 InChIKey 分支需 RDKit 可用，未验证 |
| U11 | `web_search` 工具是否可用 | 23 号报告记本轮 `web_search` 报 `Authentication Fails … api key invalid` 不可用；建设阶段未再重试（一手来源已由 `curl` 取证件覆盖） |

> 以上均为「**本次未取得**」，**不等于「官方没有说明」**。官方对 ZODIAC 局限、expansive search、高质荷化合物处理、断点续算都有明文（O3/O7），只是 MOA 侧未暴露。

---

## 5. 已知能力缺口（代码/实测确认，不是资料缺失）

| # | 缺口 | 影响 |
|---|---|---|
| G1 | 本机未登录 + 6.6.4 CLI 未登录即拒 ⇒ 本入口**零产出** | 阻断级；B 不得据此宣称「鉴定已完成无结果」 |
| G2 | **ZODIAC 完全未调用**，且无法设 `-c` | 官方对生物样品的公式重排建议未实施 |
| G3 | expansive search（`--exp`）未暴露 | 6.x 新特性不可用 |
| G4 | 结构层 `CSI:FingerIDScore` 无法进入结果 | 结构候选打分证据丢失（仅 `SIRIUS_raw` 可能保留） |
| G5 | 特征 ID 不对齐（读 `Feature_ID`，MOA 用小写 `feature_id`） | 输出 `Feature_ID` 为 `<alignedFeatureId>_UNKNOWN_<TITLE>`；下游按上游 id 连接全部失配 |
| G6 | 无 `--compound-timeout`（只有整段 `timeout`） | 单个难例可拖垮整批（历史 exit `-9`） |
| G7 | 无断点续算/部分重跑（6.6 项目目录存在即 `FileExistsError`） | 长时任务失败须整批重来 |
| G8 | 无法设 `--cores`/`--buffer`/ppm/元素集/过滤项 | 资源与精度调优不可控 |
| G9 | `--format` 注释过期（代码称未知，6.6.4 实际支持） | 仅注释失真；行为自洽 |
| G10 | 结构表为空时解析器**退到分子式汇总** | 结果里 `MolecularFormula` 来自分子式层而非结构层；不察觉会把分子式注释当结构注释 |
| G11 | `CONDA_PREFIX`/JRE 依赖细节：conda env `bin/` 无 `java`，SIRIUS 用自带 JRE（`lib/runtime/bin/java`）；launcher `JAVACMD="$APP_HOME/lib/runtime/bin/java"`，缺失时 fallback `java` | 复制 `sirius` 到别处或 PATH 混用可能启动失败 |
| G12 | 解析器**无 `CSI:FingerIDScore` 候选**（同 G4）、**无 `ZodiacScore` 候选**；rank 候选含 `structurePerIdRank`/`structureRank`/`formulaRank` | 结构阶段 rank 可取、score 不可取 |

---

## 6. 与调查报告的关系

- 事实全部沿用 23 号报告（结论「通过」）与 `复核记录.md`「23 · identification_sirius」一节，**无实质不一致**（见 §0）。
- 本轮新增/补强的只是**措辞层面的明确化**：
  1. 把「`requires_external_runtime=true` 只说明有二进制、不代表可运行」写成显式句子（V7+V8 双证据）；
  2. 把「空结果 ≠ 阴性结构结论」与 G10（退到分子式汇总）并列写成一条易错点；
  3. 把 `tool` 字面值 `SIRIUS` 与 `tools=["SIRIUS"]` 的拼法写进 §3.1，并明确指向 `identification_annotation_consensus` §2.3 主责；
  4. 把三处注释偏差合并成一条「不得照抄」清单（V9/V10/V11）。
- **不改动任何项目文件**；发现的代码缺陷（G4/G5/G9/G12 属缺陷或注释失真）**只记录不修**，已在回复中向主代理汇报。

---

## 7. 验收整改（整改项 4）：原始 `sirius_annotation_candidates.csv` 能否直接喂 consensus

**验收意见**：§3.1 原写「喂 consensus 应取 `annotation_candidates.csv`（或 `sirius_annotation_candidates.csv`）」——把原始表与正式发布表并列推荐，需核实原始表是否真的可直连。
**本轮权限**：只改 `SKILL.md`、`evidence.md`；临时探针写在本轮运行目录
`outputspace/20261218_174950_962143/scripts/`（`probe_sirius_candidate_contract.py`、`probe_published_table_contract.py`）；
**未**改任何 `src/`、`plan/`、`agent_b/`、`agent_c/`、`web_frontend/`、`tests/`、台账；**未**提交 Git；**未**执行真实 SIRIUS、**未**下载模型/数据库。

### 7.1 两表列名逐字对照（读当前树，2026-12-18/19）

| 出处 | 列 |
|---|---|
| `_de_novo.py:991-995` 硬编码 `header`（写 `sirius_annotation_result.csv`，`:1053-1057` 附近 writerows；`sirius_annotation_candidates.csv` 于 `:1046-1049` 同 `header` 写全部候选行） | `Feature_ID, Rank, Score, MolecularFormula, Adduct, PrecursorFormula, TreeScore, IsotopeScore, NumExplainedPeaks, IonMass, InChIKey, SMILES, SIRIUS_raw` |
| `publish_pathway_candidates`（`consensus.py:31-112`，由 `_de_novo.py:1315-1316` 以 `tool="SIRIUS"` 对 `sirius_annotation_candidates.csv` 调用）读入 `normalize_annotations(read_table(source))` 后写 `annotation_candidates.csv` | 上述 13 列经归一：`Feature_ID`→`feature_id`、`SMILES`→`smiles`（`annotation_contracts.py:12-16` 别名），**再追加** `feature_namespace`（`:62`）、`tool`（`:63-64`）、`identity_status`（`:65-66`）、`structure_identity_key`（`:67-76`，`normalize_inchikey` 仅收满 27 位 key，`table_contracts.py:188-193`） |

即 `annotation_candidates.csv` = 原始表列名（两列被归一改写）+ 上述 4 个身份列；原始表**没有** `tool`、`feature_namespace`、`structure_identity_key`、`identity_status` 任一列。

### 7.2 只读合成表实测（`tempfile`/内存 DataFrame，未写项目文件）

| 输入形状 | 调用 | 结果 |
|---|---|---|
| 原始表（仅 13 列） | `normalize_annotation_candidates` | 通过（别名为 `feature_id`/`smiles`），**不产生** 4 个身份列 |
| 原始表 | `build_annotation_consensus(raw, tools=["SIRIUS"])` | `ValueError: annotation candidates require a named tool column` |
| 原始表 | `annotation_consensus([raw], tools=["SIRIUS"])` | `ValueError: feature_namespace is required for feature identity`（`table_contracts.py:223`，`validate_feature_keys` 无 namespace 时必抛） |
| 发布表形状（归一列 + 4 身份列，`tool="SIRIUS"`、`feature_namespace="ns1"`） | `build_annotation_consensus(pub, tools=["SIRIUS"])` | 通过；`evidence` 4 列 `feature_namespace, feature_id, tool, structure_identity_key` |
| 发布表形状 | `build_annotation_consensus(pub, tools=["identification_sirius"])` | `ValueError: candidate tool column contains a tool outside the requested tools`（`tool` 字面值必须逐字 `SIRIUS`） |

### 7.3 结论与 `SKILL.md` 改动

- **结论**：原始 `sirius_annotation_candidates.csv` **不能**直接喂 consensus（缺 `tool` ⇒ 第一条 `ValueError`；即便补 `tool` 也缺每行 feature namespace ⇒ 第二条 `ValueError`）。**只有 `annotation_candidates.csv` 可直连**，且 `feature_namespace` 依赖输入画像的 feature view（`consensus.py:54-62`：`load_feature_views(input_dir)` 与候选表自身 `feature_namespace` 列的并集，len>1 抛 `annotation candidates conflict with their own input feature namespace`，无 view 时该列写 `None` ⇒ 同样过不了 `feature_namespace` 校验）。
- **改前**（原 §3.1，57-62 行）：第 59 行把原始两表与列名混述；第 60 行只写 `annotation_candidates.csv` 的好处；第 62 行「喂 consensus 应取 `annotation_candidates.csv`（**或 `sirius_annotation_candidates.csv`**）」，把不可直连的原始表并列推荐。
- **改后**：
  - 第 59-61 行改为「**两类表，只有后一类能直接喂**」：先列**原始结果表（不可直接喂）**及缺的 4 列 + 两条实测 `ValueError` + `_de_novo.py:991-995`/`:1046-1049` 定位；再列**正式发布表（可直接喂）**及 `tool="SIRIUS"`/`identity_status`/`structure_identity_key`/`feature_namespace`（并注明无 feature view 时该列为空同样过不了校验）。
  - 第 63 行改为「**喂 consensus 只取 `annotation_candidates.csv`**；`sirius_annotation_candidates.csv` 是原始表、不能直接喂；`sirius_annotation_result.csv` 每特征仅 1 行（rank=1）不含全部候选」，删除「或原始表」并列。
  - 第 62 行把共享规则引用锚点补全为「§2.2 复合键 / §2.3 `tools` 三重语义」（与 `identification_annotation_consensus` 手册现有结构对齐）。
- 原 §3.1 的 `tools=["SIRIUS"]`、`tool` 字面值 ≠ MCP 名的警示、`identification_annotation_consensus` 主责引用均保留。

### 7.4 遗留未核实项（本轮）

| # | 未核实项 | 原因 |
|---|---|---|
| U12 | `publish_pathway_candidates` 在真实运行中写入的 `annotation_candidates.csv` 实际列与行数 | 纪律禁止执行真实 SIRIUS / 真实生产函数（会写目录）；仅以内存合成表复现其归一+追加列逻辑（§7.2） |
| U13 | RDKit 反推 InChIKey 分支（`consensus.py:77-97`）在真实 SMILES 上的行为 | 需执行该函数；仅读代码 |
| U14 | 历史真实产物中是否已存在 `annotation_candidates.csv`（验收只看 `sirius_*` 表） | 未逐一列 `outputspace/20261208_*` 目录下的发布表（历史运行发生在发布函数引入前/后未核） |
