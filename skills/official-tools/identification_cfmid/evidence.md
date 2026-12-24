# identification_cfmid — 证据附录（人工查证）

> 本文件 **B 不读**（`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`）。
> 面向主代理与复核者：完整题录、逐行定位、本轮实测记录、逐条未核实原因、与调查报告的差异更正。
> 运行环境：`<conda_env>/moa/bin/python`（Python 3.11.18）；访问日期 2026-12-18。
> 调查底稿：`outputspace/20261218_111029_634698/reports/24_identification_cfmid.md`（563 行，已复核）；
> 复核结论：同目录 `复核记录.md` 的「24 · identification_cfmid」两节（含「24 号补充复核」）。
> 建设期只读探针：`outputspace/20261218_111029_634698/scripts/identification_cfmid/build_probe_cfmid_doc.py`
> （**只读源码 + 反射，不写项目文件、不起子进程、不调模型 API、不执行 cfm-id**；输出 `build_probe_cfmid_doc_output.json`）。
> 调查阶段取证与 16 条一手来源存件见同目录 `net/`、`probe_*`。
> **验收整改轮（2026-12-18，运行目录 `outputspace/20261218_174950_962143`）**：整改项 5＝`structure_identity_key` 在 consensus 侧被重算；
> 只读合成表探针 `scripts/probe_cfmid_identity_key.py`（+ `.out` JSON），结论见 §7。本轮只改 `SKILL.md` 与 `evidence.md`。

## 1. 归属与本地定位（逐条可回查）

| 层 | 归属 | 定位 |
|---|---|---|
| 注册 `identification_cfmid` + 包装 `identification_cfmid_tool` | **MOA 自有编排** | `src/mcp_server/registrations/frontdoors.py:161-172`（`register_identification_frontdoors`）、`:132-134` |
| `_dispatch` / `_arguments`（`parameters` 平铺、拒覆盖 `input_dir`/`output_dir`）/ `_result`（payload 组装） | **MOA 自有编排** | `frontdoors.py:24-62` |
| `resolve_run_dir(output_dir)`（**目录须已存在**） | **MOA 自有契约** | `frontdoors.py:56`；`_result.py:144-151` |
| 目录路由（单路由、`selector_parameters=[]`、`resource_parameters=["candidate_csv"]`、`backend_tool=CFM-ID`、`legacy_tool=cfm_id_annotation`） | **MOA 自有编排** | `src/tool_catalog.json` 本条目（`stage=library_matching`、`entry_kind=module_method`、`limits` 仅 1 条） |
| **兼容适配器** `cfmid.py`（别名链、`tool_identity`、`output_files`） | **MOA 自有编排** | `src/tools/identification/cfmid.py:1-51`（docstring 首句 "Thin compatibility adapter"；`:51` `cfm_id_annotation = cfm_id_annotation_impl`） |
| **真实编排** `cfm_id_annotation_impl`（MGF 解析、候选加载、身份消歧、峰表/候选写盘、argv、超时/错误行、结果 CSV） | **MOA 自有编排** | `src/tools/identification/_de_novo.py:1501-1695`（辅助 `:1353-1500`） |
| 运行方式解析（`MOA_CFMID_BACKEND`/`MOA_CFMID_BIN`/`MOA_CFMID_MODEL_DIR`、Docker vs native、模型文件非空校验） | **MOA 自有编排**（producer 与 planner 共用同一规则） | `src/tools/identification/_cfmid_runtime.py:1-308`；`plan/runtime_capabilities.py:207-238` |
| `cfm_id_annotation_result.csv` → `annotation_candidates.csv` + 审计 + 特征视图 | **MOA 自有编排** | `src/tools/identification/consensus.py:31-108`（`publish_pathway_candidates`） |
| **碎片图搜索、过渡概率、模型推理、预测谱后处理、Dice/DotProduct 打分、候选排序** | **上游官方软件 CFM-ID 4**（`cfm-id`，LGPL-2.1-only；仓库 `wishartlab/cfm-id-code`；Conda `cfm-id 4.4.10`） | 见 §3；官方源码见 §3.2 |
| 模型权重（`param_output.log`/`param_config.txt`） | **上游官方软件随包资产**（`cfm-pretrained-models/`；非 MOA 训练） | 官方仓库根目录清单；Bioconda 「Pretrained CFM-ID 4 parameters are installed under `$PREFIX/share/cfm-id-<version>/`」 |
| RDKit 计算 InChIKey（仅当有 SMILES 且本机装了 RDKit） | **底层组件**（RDKit） | `consensus.py:78-91` |

> 一句话：**本入口 = 「MOA 自有编排 + 上游官方 CFM-ID 4 可执行/镜像」的封装**。官方依据只能引 CFM-ID 官方仓库 README / 官方源码 / 论文；**不得**说成「MOA 实现了 CFM-ID」，也**不得**把本地 `ppm_tol` 等默认值说成「官方为本入口规定的默认值」。

## 2. 参数与本轮实测（`build_probe_cfmid_doc_output.json`）

- MCP 3 个参数（`input_dir` 必填 / `output_dir` 必填 / `parameters` 可选）；`inspect.signature(cfm_id_annotation_impl)` 给出 **7 个 `parameters` 键**与默认：
  `ionization="[M+H]+"`、`top_k=5`、`candidate_csv=None`、`timeout=3600`、`ppm_tol=10.0`、`abs_tol=0.01`、`prune_thresh=0.001`（与调查报告 §3.1 逐项一致）。
- 写死的 4 项本轮复核（探针对 `_cfmid_arguments` 源码做字面检查）：`score_type="Dice"` ✓、`apply_postprocessing="1"` ✓、**`output_msp_or_mgf` 未传** ✓（`_cfmid_arguments` 返回 12 个位置参数）。
- **能量标签映射本轮重跑（在 moa 环境 Python 3.11 下直接 exec 生产者函数体）**：
  `None→low`、`""→low`、`abc→low`、**`40V→low`（陷阱①实锤）**、`30 V→low`、`40→high`、`40 eV→high`、`40ev→high`、`10eV→low`、`20→med`、`25→med`、`35→high`、`60→high`。
  ⇒ 带空白+`V` 的 `30 V` 同样落 `low`；能落 `high` 的写法是裸数字或 `eV` 后缀。
- **本机事实**（本轮复核）：`shutil.which("docker")` = `None` ⇒ 必走 native；`~/.conda/envs/moa/bin/cfm-id` 存在、`share/cfm-id-4.4.10/cfmid4/` 下 **只有** `[M+H]+`、`[M-H]-`（调查报告提到同装下另有 `npsms/`、`npsms-scratch/`，本轮**未复核这两个目录**，本文不依赖该细节）。
- 适配器身份：`cfmid.cfm_id_annotation is _de_novo.cfm_id_annotation_impl` → `True`；`cfmid.implementation` = `src.tools.identification._de_novo.cfm_id_annotation_impl`；`output_files = ("cfm_id_annotation_result.csv",)`。
- 运行时集合：`CFMID_BACKENDS = ("auto","docker","native")`、`CFMID_IMAGE = "wishartlab/cfmid:latest"`、`CFMID_MODEL_FILES = ("param_output.log","param_config.txt")`。
- **未复跑**（沿用调查阶段探针记录 `scripts/identification_cfmid/probe_*_output.json`）：8 组 env 的运行方式解析、假 `cfm-id` 端到端契约（argv/spec 三列/cand 文件/结果 6 列/`annotation_candidates.csv`/`n_diagnostic_rows=1`/namespace 入 consensus）、`ionization=[M+Na]+` 报错文本、缺 MGF/缺特征表/无候选三种失败文本、前门 `parameters` 覆盖报错。

## 3. 来源题录与定位（访问 2026-12-18；存件在 `scripts/identification_cfmid/net/`）

### 3.0 不可达记录（如实记录，**不等于「官方没有说明」**）

- `https://cfmid.wishartlab.com/`、`/tools/CFM-ID` → **`curl(60)` SSL certificate has expired**（证书 `notAfter=Dec 7 17:09:53 2026 GMT`，本轮 2026-12-18 已过期 11 天）。
- `https://cfmid4.wishartlab.com/` → 同一 IP `54.209.175.228`、同一 `curl(60)`（该地址是官方 README 第 5 行列出的 web service）。
- `https://cfm-id.wishartlab.com/` → `curl(6)` 无 DNS 记录。
- `https://github.com/wishartlab/cfm-id`、`/cfm-id-code` → `curl(28)` **连接超时**（0 bytes，重试仍失败）；`https://hub.docker.com/r/wishartlab/cfmid` → 连接超时。
- `https://sourceforge.net/p/cfm-id/wiki/Home/` → 无 UA **403**（反爬）、带浏览器 UA **200**（111 873 字节已存）。
- 逐条见 `net/url_status_final.txt`。**未做 `curl -k` 绕过证书校验**（避免把不可信内容当官方依据）。

### 3.1 官方资料（CFM-ID 官方项目自身的仓库/源码/打包元数据）

| 编号 | 题名 | 提供方与版本 | URL | 定位到的要点 |
|---|---|---|---|---|
| **S1** | `README.md`（CFM-ID 4 官方仓库） | `wishartlab/cfm-id-code`（Bitbucket master；Conda 4.4.10 的 `source.url` 指向该仓库） | `https://bitbucket.org/wishartlab/cfm-id-code/raw/master/README.md`（**200**，25 709 字节） | §What CFM-ID can do：Compound Identification「This task takes a set of three input spectra (for ESI spectra, low/10V, medium/20V, and high/40V energy levels) in peak list format」（原文 three）、**"This candidate list need to be provided by the user"**、「The original similarity score … (Dice or DotProduct)」；§cfm-id usage **13 个位置参数**逐项：`num_highest`=「number … or -1 for all (if not given, returns all in ranked order)」、`ppm_mass_tol` 默认 **10 ppm** 且「will use higher resulting tolerance of ppm and abs」、`abs_mass_tol` 默认 **0.01 Da**、`prob_thresh` 默认 **0.001**、**`score_type` 默认 Dice**（Options: Dice, DotProduct）、**`apply_postprocessing` 默认 EI=0 / ESI-MS/MS=1**「top 80% of energy (at least 5 peaks), or the highest 30 peaks (whichever comes first)」、**`output_msp_or_mgf`「if not given, doesn't save predicted spectra」**；§Expected cfm-id output：`TARGET ID: NO_ID` + `rank score id smiles` 四列；§Run cfm-id in a docker container：官方 Docker 模板；§License LGPL 2.1 |
| **S2** | `cfm/cfm-id/main.cpp` | 同上 master | `…/raw/master/cfm/cfm-id/main.cpp`（**200**） | 默认值 `num_highest=-1`、`abs_mass_tol=0.01`、`ppm_mass_tol=10.0`、`prob_thresh_for_prune=0.001`、`param_filename="param_output.log"`、`config_filename="param_config.txt"`；`score_type` 缺省 ESI→`Dice` / EI→`DotProduct`；`reportResults()` 输出 `rank score id smiles`；`readInCandidates()` 读「`id smiles_or_inchi` 每行一对」 |
| **S3** | 仓库根与 `cfm/` 目录清单 | 同上（Bitbucket API） | `api.bitbucket.org/2.0/repositories/wishartlab/cfm-id-code`（200）及 `src/master/…` | 根含 `cfm/`、`cfm-pretrained-models/`、`cfm-cross-validation-models/`、`docker/`、`LICENSE.md`、`README.md` ⇒ **预训练模型随源码树分发** |
| **S4** | `cfm/cfm-code/Comparators.cpp`（打分器） | 同上 master（**200**） | `…/raw/master/cfm/cfm-code/Comparators.cpp` | **`Dice::computeScore`（260-271）：`2 × |匹配峰对数| / (实测峰数 + 预测峰数)`，只看峰数不看强度**；`Jaccard`（236-246）同为峰数比但公式不同；`DotProduct`（117-134）= 强度×质量加权余弦式；`Combined`（277-286）；**峰匹配容差 `getMatchingPeakPairs`（39-51）：`mass_tol = max((max(mass)/1e6) × ppm_tol, abs_tol)`**，用动态规划做一对一匹配 ⇒ 与论文「0.01 Da 或 10 ppm 先到者」表述不同（见 §5 更正 R3） |
| **S5** | `cfm/cfm-code/MolData.cpp` | 同上（**200**，34 003 字节） | 同路径 | `readInSpectraFromFile`（378-446）：**以 `low`/`med`/`high`/`energy` 开头的行才开始一个新能谱**（否则整块当单谱），每行 `mass intensity`；`postprocessPredictedSpectra`（786-797）；`computePredictedSpectra`（511-538）在 `energy_level==-1` 时对所有能级预测 |
| **S6** | `cfm/cfm-code/Spectrum.cpp` | 同上（**200**） | 同路径 | `postProcess`（141-163）注释原文 "Take the top 80% of energy (assuming at least 5 peaks), or the highest 30 peaks (whichever comes first)"；`normalizeAndSort`（165-181）强度归一到 100 |
| **S7** | `cfm/cfm-code/Identifier.cpp` | 同上（**200**） | 同路径 | `rankCandidatesForSpecMatch`：只对 `used_energies`（**非空实测能谱**）预测，`score = Σ_energy cmp->computeScore(...)`（108-136）⇒ **跨能级求和**、单能级即单值；RDKit 反例被 `catch` 且**只写 stderr**（`MolSanitizeException`/`SmilesParseException`/`FragmentGraphTimeoutException`）；`abs_mass_tol==0.5` 有整数质量特殊分支（119-120） |
| **S8** | `Param.cpp` / `Config.cpp` / `NNParam.cpp` | 同上（均 **200**） | 同路径 | `Param.cpp:277-278` 把 `param_output.log` 第 2 字段读成 `num_energy_levels`、`:280-282` 第 3 个读成 `num_weights`；`Config.cpp:121` 读 `ionization_mode`；`:84-90` 给 `default_predicted_peak_min/max(=1/30)`、`default_postprocessing_energy(80.0)` 等默认值 |
| **S9** | SourceForge CFM-ID Wiki（**CFM-ID 2/3 时代**官方文档） | project `cfm-id`（felicityallen） | `https://sourceforge.net/p/cfm-id/wiki/Home/`（UA 视情况 403/200） | 同一 13 参数列表；**当时 `score_type` 默认 `Jaccard`**；FAQ「**所有 ESI-MS/MS 模型都按三个能级训练**」「只有一个能级时，最好把它**重复到三个能级**」「Which model should I use?」 |
| **S10** | Bioconda recipe / Anaconda 包页 | `cfm-id` 4.4.10-0 | `https://bioconda.github.io/recipes/cfm-id/README.html`、`https://anaconda.org/bioconda/cfm-id`（均 **200**） | `home: https://cfmid.wishartlab.com/`、`dev/docs: https://bitbucket.org/wishartlab/cfm-id-code`、License `LGPL-2.1-only`、依赖 `rdkit >=2021.03.1,<2024` / `lp_solve =5.5` / `liblbfgs >=1.10,<1.11` / `boost-cpp`；「Pretrained CFM-ID 4 parameters are installed under `$PREFIX/share/cfm-id-<version>/`」；「older `cfm` package (version 33) is CFM-ID 3-era … cannot be installed together」；最后更新 Aug 24, 2026 |
| **S11** | 本机 Conda 包元数据 `info/about.json`、`info/recipe/meta.yaml`、`info/licenses/LICENSE.md`、`info/test/run_test.sh` | 安装根 `~/.conda/envs/moa/opt/cfm-id-4.4.10/cfm/` | 本地只读 | `version: 4.4.10`；`source.url` 指向 commit `cced924…`；`license: LGPL-2.1-only`（LGPL **2.1** 全文）；test 命令 `which cfm-id/cfm-predict/cfm-annotate/cfm-id-precomputed/fraggraph-gen`、`test -d ${PREFIX}/share/cfm-id-4.4.10/cfmid4` |

### 3.2 方法论文（题录经 Crossref 核对、正文经 PMC 核对，访问 2026-12-18）

| 编号 | 题名 | 作者 | 年 | 期刊/卷期页 | DOI / PMID / PMC | 本轮核到的关键点 |
|---|---|---|---|---|---|---|
| **P1** | Competitive fragmentation modeling of ESI-MS/MS spectra for putative metabolite identification | Allen F, Greiner R, Wishart D | 2014（卷期 2015） | Metabolomics 11(1):98-110 | `10.1007/s11306-014-0676-4` | **仅题录**（Crossref）+ NAR 2014/2022 的引用；**全文未取** ⇒ 本文不引用其训练数据/能级设置 |
| **P2** | CFM-ID: a web server for annotation, spectrum prediction and metabolite identification from tandem mass spectra | Allen F, Pon A, Wilson M, Greiner R, Wishart D | 2014 | NAR 42(W1):W94-W99 | `10.1093/nar/gku436`；PMID 24895432；**PMC4086103** | Task 3 Compound Identification；三能级 low(10V)/medium(20V)/high(40V)；「**The default score is the Jaccard score averaged over collision energies**」；web 候选上限 100、更长列表建议本地命令行；web 地址 `http://cfmid.wishartlab.com` |
| **P3** | CFM-ID 3.0: Significantly Improved ESI-MS/MS Prediction and Compound Identification | Djoumbou-Feunang Y, et al. | 2019 | Metabolites 9(4):72 | `10.3390/metabo9040072`；PMID 31013937；**PMC6523630** | 脂质规则碎裂器；谱库 229 084 化合物；**打分改 `S_TOTAL = a·S_CFM + a·S_CLASS + a·S_REF`**（>95% 相似时只用原始谱相似度）；仍沿用 "Jaccard" 一词 |
| **P4** | CFM-ID 4.0: More Accurate ESI-MS/MS Spectral Prediction and Compound Identification | Wang F, Liigand J, Tian S, Arndt D, Greiner R, Wishart DS | 2021 | Anal Chem 93(34):11692-11700 | `10.1021/acs.analchem.1c01465`；PMID 34403256；**PMC9064193** | METLIN QTOF、**三能级 10/20/40 eV**、只含最常见同位素峰、分子质量 ≤1000 Da、[M+H]+/[M-H]- 分别建模；峰匹配判据原文「difference is smaller than **0.01 Da or 10 ppm whichever occurs first**」（评价 C2MS 时）；「**we used Dice coefficient (This measurement was incorrectly called the "Jaccard Index" in the original CFM-ID papers)**」；预测谱后处理「强度总和 ≥ **80%** 或峰数 = **30**」；CASMI 2016 检索 10 ppm 与评价峰匹配是**两步** |
| **P5** | CFM-ID 4.0 – a web server for accurate MS-based metabolite identification | Wang F, Allen D, Tian S, Oler E, Gautam V, Greiner R, Metz TO, Wishart DS | 2022 | NAR 50(W1):W165-W174 | `10.1093/nar/gkac383`；PMID 35610037；**PMC9252813** | 「one or more collision energies」；「**Users can specify which of three methods for scoring** … 1) Dice, 2) dot product, 3) dot product + Metadata」；「Dice score and dot product ranking methods … in reference (27)」——**引用编号与语义不完全吻合**（27=Allen 2016 EI-MS 论文）；「提供两个或更多能级会提高鉴定准确度」；Web 检索可从 18 个库中选 |

**已丢弃、不得当来源**：`10.1021/acs.analchem.5b01017`（Crossref **404**，该 DOI 不存在）、`10.1093/bioinformatics/btu349`（Crossref 200 但题名是 *HTML5 PivotViewer*，非 CFM-ID）。Allen 2016 EI-MS（Anal Chem 88:7689-7697，P5 的 ref 27）本轮只经检索条目间接见到，未单独取 Crossref 记录。

## 4. 未核实（逐条原因）

1. **官方 web 站点任何页面内容（FAQ/Help/Score 说明）**：`cfmid*.wishartlab.com` TLS 证书 **2026-12-07 17:09:53 GMT 过期**（本轮 2026-12-18，`curl(60)`）、`cfm-id.wishartlab.com` DNS 不解析 ⇒ 「CFM-ID 官方对 Score 的网页表述」未取得。**Score 定义改以官方源码 S4 + 论文 P4 为准**；未做 `curl -k` 绕过。**不代表官方没写**。
2. **Docker 镜像 `wishartlab/cfmid:latest` 的 tag、构建日期、内含模型**：`hub.docker.com` 连接超时、本机无 docker（`which docker` 空，无法 `docker image inspect`）⇒ Docker 路径**未在真实镜像上验证**；本机以 native 4.4.10 为准。pinned 镜像「CFM-ID 4.4.7」的版本号来自 `_de_novo.py:1429-1433` 的代码内注释（**代码声明，非本轮实测**）。
3. **`param_output.log` / `param_config.txt` 头字段下标语义**：`Param.cpp:277-282` 读第 2 字段为 `num_energy_levels`、第 3 个为 `num_weights`，但本机文件头（`6 / <feature list> / 3 / 376707`）的数值归属与单位**未做执行级核对** ⇒ 手册不据它断言「模型有几个能级」；只断言本机 `param_config.txt` 有 3 组 `spectrum_depth`（可 diff 核实）。
4. **空 `Candidate_ID` 写 `cand_<idx>.txt` 的行首空格后果**：`_load_candidates` 回退路径写 `("", smi)`（`:1401`），写盘为 `" {smiles}"`；上游 `ss >> id >> smiles` 在此情形下的解析结果未执行验证（手册已按「建议带非空 ID」写）。
5. **三条 `★下游推`（源码阅读结论，未执行验证）**：① `top_k`/`num_highest` 截断发生在打分排序之后（`main.cpp:208-212`）；② `precursor_mz`/`charge` 不参与打分（`cfm-id` C2MS 只用峰表 + 候选）；③ 候选 SMILES 解析失败只写 stderr、该候选 score 记 0（`Identifier.cpp:108-136`）。
6. **Allen 2014《Metabolomics》全文**：只取 Crossref 题录 + 两处二手引用（未取 Springer 全文）⇒ 其训练数据与能级设置不引用；本文结论不依赖它。
7. **`github.com/wishartlab/cfm-id` 是否 404**：本轮 `github.com` **连接超时（非 404）** ⇒ `_de_novo.py:1515-1516` 的旧注释在当前网络下既未证实也未否定；官方权威仓库是 Bitbucket（S3/S10/S11 一致）。
8. **`npsms` 模型族与 `wishartlab/cfmid:nps-ms_1.0.0` 镜像细节**：本机 `share/cfm-id-4.4.10/cfmid4/` 本轮只见 `[M+H]+`/`[M-H]-`；`_cfmid_runtime.py:129,140-141` 的 `_model_note` 证明 `npsms` 会被明确拒绝。手册只写「本地不支持 NPS-MS」。
9. **CFM-ID 3.0 论文用 "Jaccard" 一词的作者原意**：P3 全文已存但作者未说明是否即 Dice ⇒ 手册只写「P3 用 Jaccard 一词、P4 承认是误称」。
10. **真实数据未执行**（纪律：不得执行真实鉴定程序）⇒ 所有运行行为均为代码阅读 + 调查阶段假 `cfm-id` 探针；本建设期未起任何子进程。

## 5. 与 `reports/24_identification_cfmid.md` 的差异更正

| 项 | 报告写法 | 本轮建设期复核 | 处置 |
|---|---|---|---|
| **R1 `Dice::computeScore` 的分母** | §4.2 第 1 条：`Dice = 2 × |匹配峰对| / (实测峰数 + 预测峰数)`，并称「只看峰数、不算强度」 | **「只看峰数」成立，但该闭式写法不精确**：`getMatchingPeakPairs`（S4 :39-51）用 `mass_tol` 容差 + 动态规划匹配、**不检查一对一**，峰对数量不必然是峰数的单调函数（可能多对多），故 `2|∩|/(|M|+|P|)` 只能作为源码结构的近似表述 | 手册 §3 第 10 条已改为「峰数版 + 实现式 + 容差取大、可能多对多 ⇒ 闭式只是近似」；**未改源码** |
| **R2 GitHub 注释** | `_de_novo.py:1515-1516` 称「GitHub `wishartlab/cfm-id` 仓库不存在」 | 本轮 `github.com` **连接超时（非 404）** ⇒ 旧注释在当前网络下既未证实也未否定；官方权威仓库是 Bitbucket | 手册 §4 已按「最少事实 + 已核实仓库」写；**未改源码注释** |
| **R3 `45 分钟` 类时间/凭据细节** | 报告 §4.5 引 `src/tools/identification/README.md:180-183` 的历史运行记录 | 本轮**未复核**该 README 的历史运行记录细节，也未在手册引用任何历史运行时长 | 手册不引用运行时长；仅保留 `timeout` 默认值这一代码事实 |
| **R4 本机 `npsms/` 目录同时存在** | §3.1/§4.3 称本机 `share/cfm-id-4.4.10/` 下同时存在 `cfmid4/` 与 `npsms/` | 本轮 `listdir(share/cfm-id-4.4.10/cfmid4/)` 仅得 `[M+H]+`、`[M-H]-`；`npsms/` 若存在应在 `share/cfm-id-4.4.10/` 一级（**本轮未列该级**）⇒ 位置描述待澄清，不影响「`npsms` 被拒」的代码结论 | 手册不写 `npsms` 目录位置，只写「模型目录指向 `npsms` 被拒」 |
| **R5 catalog `limitations` 1 条、适配器、native/auto** | §7.4 与复核记录 | 本轮逐条复核成立（`len(limitations)==1`、`cfmid.cfm_id_annotation is impl`、`CFMID_BACKENDS=(auto,docker,native)`） | 一致写入 `SKILL.md` §1、§3 第 14 条 |
| **R6 `CE=40V` 陷阱** | §3.2 / 复核记录补充 | 本轮**在 moa 环境重跑映射**：`40V→low`、`30 V→low`、`40→high`、`40 eV→high` | 一致，写入 `SKILL.md` §3 第 1 条 |
| **R7 块头格式静默全 0 分** | §3.2 引 `_write_cfmid_spec` docstring（CFM-2 实测固化 / pinned 4.4.7） | 复核 docstring 原文「**禁止**改回块头格式」+ 5 组探针回归要求（**代码注释声明，非本轮实测**） | 写入 `SKILL.md` §3 第 2 条并标注 [本地] |
| **R8 单能级 vs 官方三能级 FAQ** | §3.2 / 复核记录 | 复核成立：`_cfmid_energy_label` 每谱只产 1 个标签；S9 FAQ 建议重复到三能级 | 写入 `SKILL.md` §3 第 3 条 |
| **R9 consensus 衔接** | §7.3 | 复核 `consensus.py:31-108`：`cfm_id_annotation_result.csv` 无 `tool` 列、`feature_namespace` 从上游 view 取、空则下游 `table_contracts.py:223` 报 `feature_namespace is required for feature identity` | 手册 §3 第 11 条写要点并指向 `identification_annotation_consensus`（共享契约主责） |
| **R10 与 21 号 consensus 手册的衔接范围** | 21 号 evidence §6 把「接不上」收窄为「`library_match_*` 与 CFM-ID 两表」 | 与本文一致：本入口 `cfm_id_annotation_result.csv` 不能直连，但**同一调用的 `annotation_candidates.csv`**（含 `tool`+`feature_namespace`）可直接喂 consensus，前提是 namespace 非空 | 手册 §3 第 11 条按此写，无冲突 |
| **一致无更正的部分** | — | `frontdoors.py:24-62,132-134,161-172`（`parameters` 平铺/拒覆盖/`output_dir` 须已存在）、`_de_novo.py:1572-1690` 失败文本、`_cfmid_runtime.py` 8 组 env 语义（沿用调查探针）、`_de_novo.py:1482` 写死 `Dice`/`1`、`registry.py:241-250` 备注过时、`src/tools/identification/README.md` 的 `moa/bin/cfm-id` 是历史安装根 | 无更正 |

## 6. 纪律与授权边界执行记录

- 本轮**只写**两个技能文件：`skills/official-tools/identification_cfmid/SKILL.md`、`evidence.md`；临时探针写到运行目录
  `outputspace/20261218_111029_634698/scripts/identification_cfmid/build_probe_cfmid_doc.py`（+ 输出 `.json`）。
  未改 `src/`、`plan/`、`agent_b/`、`agent_c/`、`web_frontend/`、`tests/`、台账、`skills/software-params/`、工具描述/schema。
- 未提交 Git；未调用任何模型 API；**未执行任何真实鉴定程序**（未起 `cfm-id` 子进程）；未联网（沿用调查阶段存件）。
- 手册不写强制科学阈值：`ppm_tol`/`abs_tol`/`prune_thresh`/`top_k` 只给「程序默认 + 参数控制什么」；论文的实验设置（METLIN ≤1000 Da、QTOF、10/20/40 eV、CASMI 208 谱）在手册中明确标为**论文设置、非本入口取值建议**。
- 发现但**未修**的代码/目录缺口（仅登记）：`tool_catalog.json` 本条目 `limitations` 仅 1 条；`registry.py:241-250` 的 source/note 偏旧（写 `CFM-ID (docker image)` 与「缺 docker 抛 FileNotFoundError」）；`_de_novo.py:6-8,1515-1516` 的 GitHub 仓库注释在当前网络不可核实；`src/tools/identification/README.md` 的 `moa/bin/cfm-id` 路径与实际环境不符；`_load_candidates` 回退路径 `Candidate_ID` 空串。
- **整改轮（2026-12-18，`outputspace/20261218_174950_962143`）**：本轮只改 `skills/official-tools/identification_cfmid/SKILL.md`（§3 第 11 条、§4 新增 1 条）与 `evidence.md`（本 §7）；
  临时探针写到 `outputspace/20261218_174950_962143/scripts/probe_cfmid_identity_key.py` + `.out`；未改 `src/`、`plan/`、`agent_b/`、`agent_c/`、`web_frontend/`、`tests/`、台账、工具注册/schema、其他入口手册（含 `identification_annotation_consensus/SKILL.md` 只读参考）；未提交 Git；未起子进程；未调模型 API；**未执行真实 CFM-ID**。

## 7. 整改项 5：`structure_identity_key` 在 consensus 侧被重算（本轮核实）

> 触发：验收实测「候选表只有 `structure_identity_key` 列（无同值 InChIKey 列）时，consensus 侧已有身份会被清空/丢弃；补同值 InChIKey 列才能保留」。
> 探针：`outputspace/20261218_174950_962143/scripts/probe_cfmid_identity_key.py`（只读、纯内存/tempfile 合成表，输出同名 `.out` JSON，`pandas 3.1.2`、RDKit 可用）。

### 7.1 代码定位（逐字）

- **发布侧（本入口产物，只写不算）**：`src/tools/identification/consensus.py:67-68`
  `existing_key = candidates.get("structure_identity_key", pd.Series(pd.NA, index=candidates.index))`
  `candidates["structure_identity_key"] = existing_key.map(normalize_inchikey)`
  ⇒ 只把已有 `structure_identity_key` 再归一一次（非满 27 位 → None）。`:69-70` `full_keys = [c for c in candidates if str(c).lower().replace("_", "") in {"inchikey", "refinchikey", "identitykey"}]`（**判据是字面集合，不是 `_key()`；`identity_key` 归一成 `identitykey`，只有它命中**；`mol_inchikey`/`inchikey27`/`structure_identity_key` 不命中）；`:71-76` 若有 `full_keys` 用 `current.fillna(keys)` 补；`:77-97` 有 `smiles`＋RDKit 时 `inchi.MolToInchiKey` 反推，冲突则 `mask(conflict)` → None 并写 `structure_identity_conflict`。**发布侧从不新写 InChIKey 列**。
- **消费侧（每次调用重算，丢掉入参里的同名值）**：`src/annotation_contracts.py:145-150`
  `identity_col = next((column for column in candidates.columns if _key(str(column)) in {"inchikey", "refinchikey"}), None)`
  `candidates["structure_identity_key"] = (candidates[identity_col].map(normalize_inchikey) if identity_col else pd.Series([None] * len(candidates), dtype=object))`
  **这是无条件覆盖**：`structure_identity_key` 不在 `{inchikey, refinchikey}` 集合内，输入表原样的该列**完全不被读取**；无该列时整列被赋 `None`（列仍在，行值为空）。`_key` = `annotation_contracts.py:18-19`：`strip().casefold().replace("_","").replace(" ","")`。
- `annotation_contracts.py:155-165`：`identities = list(dict.fromkeys(group.structure_identity_key.dropna().tolist()))`；`identity_count=0` ⇒ `consensus_status="unresolved"`，**不报错**。
- `table_contracts.py:188-193` `normalize_inchikey`：`if pd.isna(value) or not str(value).strip(): return None` → `token = str(value).strip().upper()` → `re.fullmatch(r"[A-Z]{14}-[A-Z]{10}-[A-Z]", token)`，否则 None。
- `consensus.py:182-234`（`_skeleton_conflicts` / `_skeleton_diagnostics`）与 `:270` 都以「重算后的」`structure_identity_key` 为准 ⇒ 身份为空时这些诊断也为空。

### 7.2 探针输入/输出（合成表，走真实入口）

| 情形 | 输入身份列 | `annotation_consensus` 的 `structure_identity_key` | 分组 `consensus_status` |
|---|---|---|---|
| A 只有 `structure_identity_key` | `ONIBWKKTOPOVIA-BYPYZUCNSA-N` | **`None`**（被清空） | `unresolved`，`identity_count=0` |
| B 再加同值 `InChIKey` | 同上 | `ONIBWKKTOPOVIA-BYPYZUCNSA-N` | `single_source`，`identity_count=1` |
| C `InChIKey` 与 `structure_identity_key` **冲突** | 两值不同 | **取 `InChIKey` 那个值**（静默，无冲突报错） | `single_source` |
| D `identity_key` / `ref_inchi_key` / `mol_inchikey` / `refinchikey` | 4 行各一列 | `[None, 值, None, None]` | 仅 `ref_inchi_key` 命中 |
| E `structure_identity_key`＋`smiles`（无 InChIKey） | 同上 | **`None`** | `unresolved`（consensus 侧**没有** RDKit 兜底，那是在发布侧） |
| F 无任何身份字段 | — | `None` | `unresolved` |
| G `structure_identity_key`＝14 位骨架 | `ONIBWKKTOPOVIA` | `None` | `unresolved` |

- `build_annotation_consensus` / `build_candidate_consensus_evidence`（MCP 入口真实路径）与上表**一致**：A/E/F/G → `candidates_long.structure_identity_key = None`、`evidence` 里 `structure_identity_key = null/NaN`、`identity_diagnostics` 0 行；B → 身份保留、`identity_diagnostics` 1 行。**A 与 B 都不报错**（`agreements`/`conflicts` 均为 0 行——`single_source` 不出表现在任何返回表）；补充实测：A/B/D 三种情形的 `skeleton_conflicts` 均为 0 行（单行候选不触发同骨架冲突判定），A 与 D 的 `identity_diagnostics` 与 B 有别（0 vs 1 行）。
- 列名别名矩阵（同值 27 位 InChIKey）：**接受** `InChIKey`/`inchikey`/`inchi_key`/`InchiKey`/`InChI_Key`/`ref_inchi_key`/`refinchikey`/`Ref_InChIKey`；**不接受**（→ 身份 null）`reference_inchikey`、`inchikey27`、`identity_key`、`mol_inchikey`、`structure_identity_key`。
- 两工具合并（CFM-ID 行只有 `structure_identity_key`，GNPS 行带同值 `InChIKey`）：`candidates_long` 两行保留，**CFM-ID 行 `structure_identity_key = NaN`**、GNPS 行有值 ⇒ `agreements`/`conflicts` 0 行（该 feature 未成 `agreement`，因为组内非全员有身份）。**即保留本入口产物原样喂 consensus 会丢身份，只补另一来源救不了本行。**
- 两个身份列并存且值不同：取**列顺序先出现**的那个（`next(...)`），另一个静默忽略、无报错。
- 修复路径 `repair_path`：给 A 表 `assign(InChIKey=structure_identity_key)`（同值）→ `annotation_consensus` 身份保留、`single_source`。**探针只在 tempfile 内存里做，未写任何项目文件**。
- `publish_pathway_candidates` 实测（`publish_pathway_candidates` 段）：输入 `cfm_id_annotation_result.csv`（`Feature_ID/Candidate_Rank/Score/Candidate_ID/SMILES/CFM_ID_raw`，**无 tool 列、无 InChIKey 列**）→ 产物列
  `feature_id, Candidate_Rank, Score, Candidate_ID, CFM_ID_raw, smiles, feature_namespace, tool, identity_status, structure_identity_key, structure_identity_conflict`，**没有任何 `inchikey`/`refinchikey` 列**，`structure_identity_key` 为 RDKit 由 SMILES 算出的值（`QNAYBMKLOCPYGJ-REOHCLBHSA-N`、`QTBSBXVTEAMEQO-UHFFFAOYSA-N`）；本探针里 `feature_namespace` 落 `null`（未给出可识别的 feature view）。

### 7.3 改前/改后要点

- **改前**（`SKILL.md` §3 第 11 条原为「两步前提」）：只说产物已带 `structure_identity_key`（有 RDKit 时）⇒ **容易被读成「接上就有身份」**；未说该列在 consensus 侧会被重算/丢弃。
- **改后**：改为**三步前提**，第 ③ 条写明「要保住身份，候选表需另带满 27 位 `InChIKey`（`ref_inchikey`/`ref_inchi_key`/`inchi_key` 亦可）」，说明 `annotation_contracts.py:145-150` 无条件重算、本入口产物无 InChIKey 列、后果是身份变空且不报错，并注明**补列属调用方数据准备责任、不得由模型/子代理臆造或改写本入口产物冒作上游输出**；§4 新增一条 `[未核实]`（未用真实 `cfm-id` 输出与真实数据端到端验证）。

### 7.4 仍不确定（`[未核实]`）

- `[未核实]` 真实 `cfm-id` 产出的 `annotation_candidates.csv` 喂 consensus 的端到端结果——本轮用合成表复现，**未跑真实鉴定程序**。
- `[未核实]` 下游 05（`pathway_enrichment_*` 按 `annotation_candidates_dir` + 完整 InChIKey27 关联）在「补了 InChIKey 列」后是否按预期衔接——本轮未测。
- `[未核实]` 其他 04 入口（SIRIUS `tool="SIRIUS"`、GNPS `tool="GNPS"`）的 `annotation_candidates.csv` 是否同样缺 InChIKey 列：本轮只测了 CFM-ID 形态的输入，**未逐一核对它们的产物**。
- `[未核实]` 除 consensus 之外是否还有别的消费者读 `structure_identity_key`（`src/tools/pathway_enrichment/_input_evidence.py:150` 亦出现同名计算，本轮未核其列判据）。
- **实现层缺陷（只记录、未修）**：`annotation_contracts.py:147-150` 对入参 `structure_identity_key` 是**无条件覆盖**而非 `fillna` 保留（与 `consensus.py:67-76` 发布侧的「已有值优先 + 冲突报错」不一致）⇒ 自产表喂进 consensus 会丢身份且**无任何提示**；`consensus.py:112` 的 `write_feature_views(..., extra={"identity_key": "inchikey27"})` 声明了 `inchikey27`，但产物表实为 `structure_identity_key` 列名（是否影响 05 只读未核，`[未核实]`）。
