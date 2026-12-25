---
name: identification_cfmid
kind: tool_documentation
description: identification_cfmid 的 B 参数决策参考——MOA 04 的 CFM-ID 4 候选结构打分入口（上游为官方 cfm-id 可执行/镜像，MOA 只做输入转换、调用与结果发布）；来源为上游官方仓库 README/源码 + 方法论文 + MOA 本地实现契约，官方网页版本轮证书过期不可达（未核实项已逐条标注）。
tools:
  - identification_cfmid
---

# identification_cfmid — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）
> 上游官方网页版（`cfmid.wishartlab.com` / `cfmid4.wishartlab.com`）本轮**因 TLS 证书 2026-12-07 过期**不可达，
> 故 score 定义只以**官方源码 + 论文**为准；**这不等于官方没有说明**。

## 1. 谁在算

- 公开入口 `identification_cfmid` → 注册 `src/mcp_server/registrations/frontdoors.py:132-134,161-172`（`register_identification_frontdoors`）→ `_dispatch`（`:54-62`）→ 目录路由到 `src.tools.identification.cfmid:cfm_id_annotation`。**[本地]**
- ⚠ **`cfmid.py` 只是兼容适配器**（别名 `cfm_id_annotation_impl`，`:20-22,51`）；**真正的编排在 `src/tools/identification/_de_novo.py::cfm_id_annotation_impl`（`:1501-1695`）**，运行方式解析在 `_cfmid_runtime.py`。**[本地]**
- 后端：**上游官方软件 CFM-ID 4**（`cfm-id` 可执行或 `wishartlab/cfmid:latest` 镜像，LGPL-2.1-only **[官方]**）＋ **MOA 自有编排**（MGF/候选解析、argv 组装、超时与错误行、结果 CSV、发布到 `annotation_candidates.csv`）。**MOA 不做碎裂预测、不训练/推理模型**——预测与打分全在 `cfm-id` 进程内。**[本地]**
- 运行方式 `MOA_CFMID_BACKEND=auto|docker|native`（缺省 `auto`：先 Docker 镜像，再原生包）；显式后端**不会**静默换后端；`registry.py:241-250` 的「仅 Docker、缺 docker 抛错」备注**已过时**。**[本地]**
- `requires_external_runtime=true` 的真实含义 = 需要**一个可用运行时 + 模型文件存在非空**（`param_output.log`、`param_config.txt`）＋**显式候选结构**；声明存在不代表就绪。**[本地]**
- 本机**无 docker**（`which docker` 空）⇒ 只可能走原生 `cfm-id 4.4.10`（Conda 前缀内 `bin/cfm-id` + `share/cfm-id-4.4.10/cfmid4/{[M+H]+,[M-H]-}/`）。**[本地]**
- 可达分支：**单路由、无选择器**（`selector_parameters=[]`）；唯一分支是 `MOA_CFMID_*` 环境变量决定的运行时路径。**[本地]**

## 2. 参数

MCP 只有 3 个参数：`input_dir`（必填）· `output_dir`（必填）· `parameters`（可选，**对 producer 关键字参数的平铺包**；含 `input_dir`/`output_dir` → `ValueError`，未知键 → `TypeError`）。`output_dir` **必须已存在**（前门 `resolve_run_dir`），否则 `FileNotFoundError`。**[本地]**
`parameters` 内可用键（本地默认值来自 `inspect.signature`，本轮实测）：

| 参数 | 本地默认 | 上游默认 | 要点 |
|---|---|---|---|
| `ionization` | `"[M+H]+"` | 无此命令行参数 | 只允许 `[M+H]+`/`[M-H]-`（否则 `ValueError`）。**等于选模型**：上游用「模型路径」表达，本机是二选一。切换必重跑 |
| `top_k` | `5` | `-1`（全部）**[官方]** | 传上游 `num_highest`；`-1` = 全部。截断在**打分与排序之后** ⇒ 只影响保留行数，不改任何 score **[官方]（★下游推）** |
| `candidate_csv` | `None` | 无（上游 `candidate_file` 由本地写死为 `cand_<idx>.txt`） | 显式候选结构 CSV；给出时开跑前校验存在。合并后再读 `input_dir/cfmid_candidates.csv` |
| `timeout` | `3600` | 无超时机制 | **逐谱**子进程超时（秒），最坏 N 谱 × timeout |
| `ppm_tol` | `10.0` | `10` ppm **[官方]** | 峰匹配相对容差；与 `abs_tol` **取大**、不相加 |
| `abs_tol` | `0.01` | `0.01` Da **[官方]** | 峰匹配绝对容差（Da） |
| `prune_thresh` | `0.001` | `0.001` **[官方]** | **碎片图剪枝概率阈值**，不是谱裁剪、不是峰强度阈值 |

写死、**不可通过 `parameters` 改**：`score_type="Dice"`（`_de_novo.py:1482`）· `apply_postprocessing="1"`（同处，ON）· **`output_msp_or_mgf` 不传**（只传 12 个位置参数，官方该位「不给即不保存预测谱」**[官方]**）· `argv[2]` 恒为常量 `NO_ID` · 工作文件固定写 `cfmid_work/{spec,cand,out}_<idx>.txt`。**[本地]**

## 3. 关键约束与易错点

**三个必须先知道的陷阱（主代理已回源码确认）**

1. **`CE=40V` 会被误判成 `low`** **[本地]（本轮实测）**：`_cfmid_energy_label`（`:1406-1423`）的正则 `(?i)ev?$` 只剥 `e`/`ev`，尾随 `V` 不匹配 → `float("40V")` 失败 → 回落 `low`（按 10 eV 假设）。写 `40` 或 `40 eV` 才落 `high`；`30 V` 也落 `low`。无 `CE`/无法解析同样默认 `low`。
2. **峰表必须用行尾能级标签**（`mz intensity energy` 三列，`_write_cfmid_spec` `:1424-1438`）**[本地]**：官方 README 的「块头 `low`/`med`/`high`」写法，在 pinned 镜像 **CFM-ID 4.4.7 上静默产出全 0 分且 rc=0** —— docstring 明写「**禁止**改回块头格式」并要求升级镜像前跑 5 组峰表格式探针回归。**别照抄官方 README 的块头示例**；改过格式也要当心 `rc=0` 却不报错。
3. **只用单能级** **[本地]**：每个谱只写 1 个能级标签（无 CE 默认 `low` = 10 eV 假设），于是 `cfm-id` 只对该能级预测与打分 **[官方源码·★下游推]**。而官方 FAQ 建议**三能级 10/20/40 eV**（单能级时把该谱重复到三个能级）**[官方]**，本入口**做不到**且不合并同特征的多个能级谱。⇒ 本地 score 与三能级平均出来的文献数值**不可互比**。

**输入与失败语义**

4. **必需输入**：底层 `input_dir` 含 `differential_spectra.mgf` + `differential_feature_table.csv`（缺则 `FileNotFoundError`，MOA 中由执行器通过 `input_preparation=spectra_with_features` 自动从上游 `spectra.mgf` 与配套特征表准备）；谱身份取 `FEATURE_ID` → `SCANS` → `TITLE`，为空 → `ValueError`；非 `FEATURE_ID` 身份重复 → `ambiguous repeated scan/title identity`；与候选无交集 → `no intersection with candidate structures`。**[本地]**
5. **候选结构必须显式提供**（`candidate_csv` / `cfmid_candidates.csv` / 特征表 SMILES 列）；**CFM-ID 不建库、不检索**（官方原文：candidate list 需由用户提供 **[官方]**）。候选来源按「显式候选表 → 特征表 SMILES 列」累加；回退路径 `Candidate_ID` 为空串（`_de_novo.py:1401`），**建议候选文件带非空 `Candidate_ID`**。**[本地]**
6. **`precursor_mz` / `charge` 被解析但不参与打分**（`cfm-id` 的 Compound Identification 只用峰表 + 候选 **[官方源码·★下游推]**）⇒ 前体质量这一点全靠 `ionization` 二选一。**[本地]**
7. **静默失败形态**：单谱超时 → `TIMEOUT:`、rc≠0 → `ERROR:`、rc=0 但无排名行 → `NO_RANKED_OUTPUT (stdout 尾部: …)`，**都写一行诊断并且流程继续、payload 仍 success**。**候选 SMILES 无法解析时 `cfm-id` 只写 stderr**（源码 `Identifier.cpp::rankCandidatesForSpecMatch`）**[官方源码·★下游推]**，该候选 score 记 0 ⇒ **0 分与「真 0 分」不可区分**，本地不解析 stderr。**[本地]**
8. **无候选的特征**写一行 `…,NO_CANDIDATES`，且**不为它生成 spec/cand/out 文件**；该行在 `annotation_candidates.csv` 里被当诊断行剔除、只计入 `annotation_candidates_audit.json` 的 `n_diagnostic_rows` ⇒ **下游只看 `annotation_candidates.csv` 会看不到这些行**。**[本地]**
9. **运行时不可用 = 显式失败、不产假结果**：`docker image inspect` 自身异常/超时时 `docker` 强制模式直接抛、`auto` 才退 native；`MOA_CFMID_BIN`/`MOA_CFMID_MODEL_DIR` 是**进程级环境变量、不是参数**（单次调用选不了模型）；模型目录指向 `npsms` 被明确拒绝；模型/二进制缺失只报错不降级。**[本地]**
10. **score 语义与不可跨来源比较**：本地 score 就是 `cfm-id` 输出第 2 列，写死 `Dice` = 「实测峰 vs 预测峰」的**峰数版**相似度，源码实现 `2|∩|/(|M|+|P|)`；其峰匹配是「容差取 ppm 与 abs 使大者、逐峰自适应，且**不检验一对一**」从而可能判出多对多峰对，故该式只是写法而非严格集合式；论文「0.01 Da 或 10 ppm 先到者」是 C2MS 评价口径，**别与本地 MS2C 打分混同**，以源码为准。旧文献（NAR 2014、CFM-ID 3.0）的 "Jaccard" 已被 4.0 论文**明确更正为误称** **[论文]**；与 3.0 的 `S_TOTAL`、SIRIUS/CSI:FingerID 分数、GNPS 余弦**不可互比、不可相加、不可换算**，可比性口径见 **`identification_annotation_consensus`（主责手册）** §3 第 1 条。score 只在**本次运行的同一批候选**内可排序，**不是置信度**、不产出 MSI 等级。**[官方+论文+本地]**
11. **接 `identification_annotation_consensus` 的三步前提（共享契约，主责为 consensus 手册）**：本入口自产的 `annotation_candidates.csv` 已带 `tool=CFM-ID`、`smiles`、`identity_status=putative_candidate`、`feature_namespace`、`structure_identity_key`（`consensus.py:62-92` 发布时算/写），consensus 侧 `tools` 写 `CFM-ID`。**① 原始 `cfm_id_annotation_result.csv` 缺 `tool` 列，不能直连**（报 `annotation candidates require a named tool column`）；**② `feature_namespace` 必须非空**（缺 → `feature_namespace is required for feature identity`），命名空间由上游 view 提供；**③ 结构身份要保住，候选表必须另带一列满 27 位 `InChIKey`（`ref_inchikey`／`ref_inchi_key`／`inchi_key` 亦可）**——`annotation_consensus` 每次调用都**无条件按该列重算** `structure_identity_key`（`annotation_contracts.py:145-150`，列名归一为 `inchikey`/`refinchikey`），**输入表原本的 `structure_identity_key` 被整体丢弃**；本入口产物里**没有任何 InChIKey 列**（只有 RDKit 从 SMILES 反推的 `structure_identity_key` 与 `structure_identity_conflict`，`consensus.py:67-97`）⇒ 直接喂 consensus 时身份字段变空、该 feature 记 `unresolved` 且不报错（`single_source` 本就不出现在任何返回表）。补列属**调用方数据准备责任**（与 ② 注入 namespace 同一件事）：有 SMILES 时同值 InChIKey 可由 SMILES 重算核对，但**不得由模型/子代理臆造或改写本入口产物冒作上游输出**，需要时由真实上游或人工提供。另：多个身份列并存只认**列序上先出现**的那个。**[本地]**
12. **许可与模型**：CFM-ID 上游 **LGPL-2.1-only**、预训练模型随包（`param_output.log`+`param_config.txt` 缺一或为空即不可用）**[官方]**。本机为「逐包校验后的解压式安装」，**不是**成功求解的 Conda 事务；仓库 README 里的 `moa/bin/cfm-id` 字面是历史安装根，**当前真实路径在 Conda 前缀下**。**[本地]**
13. **参数互相影响（决策时会撞到的几条）**：`ionization` 同时决定模型与 `param_config` 的 `ionization_mode`（`+`=1、`-`=2，两套 `param_config.txt` 仅此一行不同）⇒ 换电离模式等于换模型；`ppm_tol` 与 `abs_tol` **取大不相加**：`ppm_tol=10` 时 m/z < 1000 区间 `abs_tol=0.01` 占主导，**只调 `ppm_tol` 在该区间可能完全不起作用**（由上式推得）；`prune_thresh`（碎片图剪枝）≠ 预测谱 80%/30 峰后处理（写死 ON、参数在模型 `param_config.txt`）；`top_k` 只截断不改分；`timeout` 是逐谱、且每谱要对全部候选建模（耗时随候选数增长，属推断）。**[官方源码+本地·★下游推]**
14. **catalog 的 `limitations` 只有 1 条**（通用 readiness 句），未写「每特征都需候选」「score 写死 Dice」「单能级」「诊断行下游不可见」等 → 以本手册为准。既有 `skills/software-params/cfm-id/wang-2021-cfmid4/` 是 `workflow_reference` 论文卡，与本手册并存、不互相替代（论文的实验设置如 METLIN ≤1000 Da / QTOF / 10-20-40 eV **只是论文设置，不是本入口取值建议**）。**[本地]**

## 4. 未核实

- **[未核实] 官方网页版对 Score 的表述**：`cfmid.wishartlab.com`/`cfmid4.wishartlab.com` TLS 证书 `notAfter=Dec 7 17:09:53 2026 GMT` 已过期（`curl(60)`），`cfm-id.wishartlab.com` 无 DNS ⇒ 官网 FAQ/Help/Score 页面内容一律未取得。**Score 定义改以官方源码 `Comparators.cpp` 的 `Dice::computeScore` + 论文 Wang 2021 为准**；未做 `curl -k` 绕过（避免把不可信内容当官方依据）。
- **[未核实] Docker 镜像 `wishartlab/cfmid:latest` 的 tag、构建日期、内含模型**：`hub.docker.com` 连接超时、本机无 docker（无法 `docker image inspect`）⇒ Docker 路径本轮**未在真实镜像上验证**；本机以 native 4.4.10 为准。
- **[未核实] `param_output.log` / `param_config.txt` 头字段的下标语义**：`Param.cpp:277-282` 把第 2 个字段读成 `num_energy_levels`、第 3 个读成 `num_weights`，但本机文件头给出的数值归属与单位**未做执行级核对** ⇒ 本文不据它断言「模型有几个能级」。
- **[未核实] 空 `Candidate_ID` 写 `cand_<idx>.txt` 的行首空格后果**：`_load_candidates` 回退路径写 `("", smi)`，上游 `ss >> id >> smiles` 在此情形下的解析结果未执行验证（不影响本文：建议候选文件带非空 ID）。
- **[未核实] `top_k` 截断发生在打分之后 / `precursor_mz` 不参与 / SMILES 失败只记 0 分**：均出自官方源码阅读（标 `★下游推`），本轮**未在真实 `cfm-id` 上执行验证**（纪律禁止真实鉴定程序）。
- **[未核实] Allen 2014《Metabolomics》全文**：仅取得 Crossref 题录 + NAR 2014/2022 的引用 ⇒ 其训练数据与能级设置不引用，本文结论不依赖该文全文。
- **[未核实] `github.com/wishartlab/cfmid` 是否 404**：本轮 `github.com` **连接超时**（非 404）⇒ `_de_novo.py` 旧注释既未证实也未否定；官方权威仓库是 Bitbucket（已核实）。
- **[未核实] 真实 CFM-ID 产物喂 consensus 的端到端**：第 11 条 ③ 的结论来自**只读合成表探针**（`outputspace/20261218_174950_962143/scripts/probe_cfmid_identity_key.py`），**未用真实 `cfm-id` 输出跑**（纪律禁止真实鉴定程序），也未在真实数据上验证「补 `InChIKey` 列」后的下游（05 `pathway_enrichment_*`）衔接。

## 5. 主要来源

- [官方] CFM-ID 4 官方仓库 **README**（Compound Identification 三能级、`cfm-id` 13 个位置参数默认值：`num_highest -1`/`10 ppm`/`0.01 Da`/`0.001`/`score_type Dice`/`apply_postprocessing` ESI=1、预测谱 Top 80% 能量或 30 峰、`TARGET ID: NO_ID`、Docker 命令模板、LGPL 2.1）<https://bitbucket.org/wishartlab/cfm-id-code/raw/master/README.md> —— 访问 2026-12-18（200）
- [官方] CFM-ID 4 官方源码（同一仓库 master，`cfm/cfm-code/…`）：`Comparators.cpp`（`Dice::computeScore`/`Jaccard`/`DotProduct`/`Combined`、`getMatchingPeakPairs` 的 ppm/abs 取大与多对多匹配）、`MolData.cpp`（`readInSpectraFromFile` 行首 `low`/`med`/`high` 起新能谱）、`Spectrum.cpp`（`postProcess` 80% 或 30 峰）、`Identifier.cpp`（`score = Σ_energy`，RDKit 异常只写 stderr）、`cfm/cfm-id/main.cpp`（默认值、先打分排序后截断）、`Param.cpp`/`Config.cpp` —— 访问 2026-12-18
- [官方] SourceForge CFM-ID wiki（**CFM-ID 2/3 时代**官方文档：FAQ「所有 ESI-MS/MS 模型按三能级训练」「只有一个能级时最好重复到三个能级」；`score_type` 当时默认 `Jaccard`）<https://sourceforge.net/p/cfm-id/wiki/Home/> —— 访问 2026-12-18
- [官方] Bioconda recipe / Anaconda 包页（`cfm-id 4.4.10`，`LGPL-2.1-only`，预训练参数位于 `$PREFIX/share/cfm-id-<version>/`）<https://bioconda.github.io/recipes/cfm-id/README.html> —— 访问 2026-12-18
- [论文] Wang F, Liigand J, Tian S, Arndt D, Greiner R, Wishart DS. 2021, *Anal Chem* 93(34):11692-11700, **10.1021/acs.analchem.1c01465**（CFM-ID 4.0；「Dice coefficient (…incorrectly called the "Jaccard Index" in the original CFM-ID papers)」；三能级 10/20/40 eV；METLIN QTOF、≤1000 Da）—— PMC9064193 全文已取
- [论文] Wang F, et al. 2022, *Nucleic Acids Res* 50(W1):W165-W174, **10.1093/nar/gkac383**（4.0 web server；「one or more collision energies」；三种评分 Dice / dot product / dot product+Metadata）—— PMC9252813 全文已取
- [论文] Allen F, Pon A, Wilson M, Greiner R, Wishart D. 2014, *Nucleic Acids Res* 42(W1):W94-W99, **10.1093/nar/gku436**（三能级 low 10V/med 20V/high 40V；当年「默认 Jaccard 跨能级平均」；web 候选上限 100）—— PMC4086103 全文已取
- [论文] Djoumbou-Feunang Y, et al. 2019, *Metabolites* 9(4):72, **10.3390/metabo9040072**（CFM-ID 3.0；`S_TOTAL` 含分类/引用权重，与 4.x Dice 不同量）—— PMC6523630 全文已取
- [论文·仅题录] Allen F, Greiner R, Wishart D. 2014, *Metabolomics* 11(1):98-110, **10.1007/s11306-014-0676-4**（**仅 Crossref 题录，未取全文**）
- [本地] `src/mcp_server/registrations/frontdoors.py:24-62,132-134,161-172`、`src/tools/identification/{cfmid.py:1-51, _de_novo.py:1353-1695, _cfmid_runtime.py:1-308, consensus.py:31-108, registry.py:241-250}`、`src/tool_catalog.json`（本条目）、`src/tools/identification/README.md:144-200`、`plan/runtime_capabilities.py:207-238`、`src/table_contracts.py:223`。完整题录、逐行定位、本轮实测与逐条未核实原因见同目录 `evidence.md`。
