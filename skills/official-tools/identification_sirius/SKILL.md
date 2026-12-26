---
name: identification_sirius
kind: tool_documentation
description: identification_sirius 的 B 参数决策参考——MOA 自有壳调用上游 SIRIUS 官方 CLI 子进程（三段 formulas/fingerprints+classes+structures/write-summaries），来源为 SIRIUS v6 官方文档与官方 README、MOA 本地编排契约、方法论文题录；本机 6.6.4 已装；是否已登录以实际运行输出为准。
tools:
  - identification_sirius
---

# identification_sirius — B 参数决策参考

> 建议性参考，不是上游官方手册；科学取值由 B 依据本次真实数据决定，本文默认值只是程序默认、不构成推荐。
> 来源类别：**[官方]** 上游官方文档/源码 · **[本地]** MOA 实现契约 · **[论文]** 方法论文 · **[未核实]** 未取得/未实测（附原因）
> **三层身份必须分开**：MOA 自有编排壳（探测 → 构命令 → 子进程 → 解析 → 发布，**无算法**）/ 底层组件（SIRIUS 官方 CLI 子进程）/ 上游官方软件与 Web 服务（SIRIUS、CSI:FingerID、CANOPUS，**需账户与许可**）。本文按 `[本地]` 为主写，底层组件给 `[官方]` 依据。

## 1. 谁在算

- 公开入口 `identification_sirius` → 注册 `src/mcp_server/registrations/frontdoors.py:127-129`（`identification_sirius_tool`，函数体仅 `return _dispatch(...)`）、描述 `:165` → catalog `keyword=identification_sirius`（`dispatch.routes[0].legacy_tool="sirius_annotation"`、`backend_tool="SIRIUS"`）→ 路由解析为 `src.tools.identification.sirius::sirius_annotation`（**别名壳**，文件头自述 contains **no** algorithm）→ **唯一实现** `src/tools/identification/_de_novo.py:1067` `sirius_annotation_impl`（签名实测：`input_dir, output_dir, profile='orbitrap', database='pubchem', timeout=7200, sirius_bin=None`）→ 命令构造 `:868-933` `_build_sirius_commands`、解析 `:935-1062` `_parse_sirius_summaries`。**[本地]**
- 后端：**上游官方软件 SIRIUS**（Java 独立软件，MOA 以 `subprocess.run` 调 CLI）；结构/指纹/分类阶段实为 **SIRIUS Web 服务**（官方 account-and-license 页：structure database search with CSI:FingerID、compound class prediction with CANOPUS 属 webservice 功能）。MOA **未**自实现碎裂树、同位素打分、指纹预测或结构库检索。**[官方]**
- **`requires_external_runtime=true` 的真实含义：只说明「本机有 SIRIUS 二进制」**（实测 `~/.conda/envs/moa/bin/sirius` → `opt/sirius-6.6.4/sirius/bin/sirius`）。**不代表可运行**：需账户凭据/许可（见 §3 第 1 条）。**[本地]**
- 可达分支：**无选择器参数**（catalog `selector_parameters=[]`）；唯一分支是 `_sirius_version()` 探测到的版本决定 3 段命令形制（§2.1）。**[本地]**

## 2. 参数

MCP 共 **3 个参数、2 必填**（`input_dir`/`output_dir`）；`parameters` 为自由 dict，但键被**严格按生产函数签名绑定**（实测 `sig.bind(..., cores=4)` → `TypeError: got an unexpected keyword argument 'cores'`），**不是任意透传**。**[本地]**

| 参数 | 本地默认 | 上游 CLI 默认 | 要点 |
|---|---|---|---|
| `input_dir` | 必填 | — | 底层必含 `differential_spectra.mgf` 与 `differential_feature_table.csv`（缺一 `FileNotFoundError`）；在 MOA 中由执行器通过 `input_preparation=spectra_with_features` 自动从上游 `spectra.mgf` 与配套特征表准备；**只喂这一个 MGF**，不看目录内其它 MGF |
| `output_dir` | 必填 | — | **必须已存在**（`resolve_run_dir`，否则 `FileNotFoundError`）；6.6 分支下 `sirius_project.sirius` 已存在即 `FileExistsError`（同一 `output_dir` **不可复跑**） |
| `profile` | `orbitrap` | 6.6.4 `formulas --help`：`default` | 进 `formulas -p <profile>`；**本地默认 ≠ 官方 CLI 默认**。仪器档属 B 依真实数据决定，不得照抄本地默认 |
| `database` | `pubchem` | 6.6.4 `structures --help`：`BIO` | 进 `structures --database`（**不用于公式阶段**）；**本地默认 ≠ 官方 CLI 默认**，本地默认更宽 |
| `timeout` | `7200` | **无对应官方参数** | **每段**子进程墙钟超时（秒）。官方是 `--compound-timeout`（**按化合物**）——**语义不同源**。超时 ≠ 无结果，可能是整段被杀（历史失败为 exit `-9`） |
| `sirius_bin` | `None` | — | 显式指定可执行文件；指定无效**即失败、不静默回退**。发现顺序：`sirius_bin` > `SIRIUS_BIN`/`SIRIUS_EXE` > PATH > 常见目录 > conda 扫描 |

**本入口不开放**（实测传键即 `TypeError`）：`--cores`、`--ppm-max`/`--ppm-max-ms2`、`--compound-timeout`、`-c`/候选数、`--exp`（expansive search）、`zodiac`、`--top-k-summary`、`--format`、`--hasmsms`/`--quality` 等过滤、`--buffer`/`--log`/`--noCite`、元素集。

### 2.1 执行阶段（三段独立 `subprocess.run`，按版本三支）**[本地]**

- **6.6+（本机 6.6.4 走这支）**：① `<bin> --workspace=<ws> -i <mgf> -o <project> formulas -p <profile>`；② `--workspace=<ws> --recompute -o <project> fingerprints classes structures --database <db>`（**阶段 2 固定带 `--recompute`**，且显式含 CANOPUS `classes`）；③ `--workspace=<ws> -o <project> write-summaries -o <summary>`。
- **6.0–6.5**：阶段 2 为 `fingerprints structures`（**不含 `classes`**）；**5.x**：长写 `--input/--project` + 单数子命令 `formula`/`fingerprint`/`structure`。
- **workspace 决定登录状态来源**：`MOA_SIRIUS_WORKSPACE` > （6.6+）`~/.sirius-<major>.<minor>`（本机 `~/.sirius-6.6`）> 5.x `<output_dir>/sirius_workspace`。
- **ZODIAC 未被调用**，`-c` 不可设（走 SIRIUS 默认 10）⇒ 官方推荐的「先 zodiac 重排公式」路径本入口**不呈现**。

## 3. 关键约束与易错点

1. **[官方+本地] 未登录 ⇒ 本入口零产出，且这不是「无结果」**：若运行期未登录，SIRIUS 6.6.4 的 **`formulas` 阶段启动即被拒**（`Login ERROR: Please Login to use the SIRIUS command line tool!`），代码 `:1248-1255` 将其抛为 `RuntimeError`。⇒ B **不得**把未登录导致的失败/空产物解释为「数据里没有可鉴定结构」，也**不得**仅凭手册历史记录认定当前未登录而提前拒跑；应以当次实际执行输出为准，若确实报未登录再触发重规划。
2. **[本地] 静默错配①（必须知道）**：`_de_novo.py:986-989` 读特征表的 `Feature_ID` 列，而 MOA 特征表用小写 `feature_id`（历史真实输入表头实测）——`if` 守卫**在先**，故**不抛 KeyError、只静默得空列表**（实测 `feature_ids` 长度 0）。后果：`mappingFeatureId` 无法裁成上游 id，输出保留 `<alignedFeatureId>_UNKNOWN_<TITLE>` 形式 ⇒ **下游按上游 `feature_id` 连接会全部失配**，需显式映射或改用候选表。
3. **[本地] 静默错配②（必须知道）**：结构层 summary 的列名为 **`CSI:FingerIDScore`**（历史真实表头实测含该列），但解析器 `:1018` 的候选名只有 `SiriusScore`/`score`/`Score` ⇒ **结构阶段 `Score` 列为空**，结构候选的打分证据丢失（只剩 `SIRIUS_raw` 原串里可能带该列）。**「有 `Score` 列」不等于结构鉴定做了。**
4. **[本地] 空结果 ≠ 阴性结构结论**：历史 50 特征成功运行（`formulas`/`summaries` exit 0）中 **`structure_identifications.tsv` 为 0 数据行（仅表头）**（本轮复核）⇒ 分子式有产出、结构检索无产出。且无注释文件时生产者写占位 CSV（`SIRIUS 运行成功但未生成注释汇总，请检查登录/网络与数据质量`），**不静默失败**。
5. **[本地] 阶段 2/3 降级为 WARN 是 MOA 自有契约**：阶段 2 出现 SEVERE 或登录缺失仅 WARN 并保留阶段 1 分子式结果（仅 `returncode != 0` 才抛错）；但 6.6.4 登录在**阶段 1 就**被拒 ⇒ 该降级只在旧版本「阶段 1 能过、阶段 2 失败」场景成立，**不可当作 6.6.4 的行为预期**。
6. **[官方] 输入须 centroided**（官方 IO 页 `all data must be centroided`）；官方明确**不支持嵌合谱**（一次单离子碎裂）。本地 MGF 只带 `TITLE`/`PEPMASS`/`RTINSECONDS`/`CHARGE`（实测），**无 `FEATURE_ID`/`SCANS`**。
7. **[官方] 6.6 结果与 6.5 不可直接比较**：6.6.0 changelog 明写 MS/MS 同位素峰改为建树前移除、常见碎片重新打分、MGF ion source 不再当 adduct ⇒ `Some results can differ from 6.5`。复现须记版本。
8. **[本地] 3 处源码注释与 6.6.4 实际不符，不得照抄**：① 注释称「`write-summaries` 无 `--format` 参数（5.7.2 实测未知）」——**6.6.4 `summaries --help` 实测有 `--format=<TSV|ZIP|CSV|XLSX>`**（生产代码未传，故仅注释失真）；② 注释称「本地分子式注释无需登录」——**6.6.4 未登录即拒**；③ `sirius.py:48` 的 `tool_identity["executable_here"]="unverified"` 是「不探测」声明，**本机实际已装且可启动**，易被误读为「不可用」。
9. **[本地] 结构库本地副本未发现**：`~/.sirius-6.6/db` 不存在（官方称 PubChem 需带预计算指纹的本地副本）⇒ 即便登录，结构阶段数据库可得性**未核实**。本地只见 CSI:FingerID **结果缓存** `~/.sirius-6.6/csi_fingerid_cache/web-cache/`（**不是**训练权重）。
10. **[本地] 无断点续算**：6.6 项目目录存在即失败；官方 CLI 支持重跑续算、`--recompute` 会删下游，本入口不支持部分重跑。**内存不足表现为阶段失败（exit `-9`），不是 `TimeoutExpired`。**

### 3.1 产物与接 `identification_annotation_consensus`（**`tool` 字面值 `SIRIUS`**）**[本地]**

- **两类表，只有后一类能直接喂 consensus**（B 取 **`annotation_candidates.csv`**，**不要**用原始表）：
  - **原始结果表（不可直接喂）**：`sirius_annotation_result.csv`（每特征 rank=1 一行）、`sirius_annotation_candidates.csv`（全部候选行，**与前者同列**，`_de_novo.py:1046-1049`），列为 `Feature_ID, Rank, Score, MolecularFormula, Adduct, PrecursorFormula, TreeScore, IsotopeScore, NumExplainedPeaks, IonMass, InChIKey, SMILES, SIRIUS_raw`（`:991-995`）。**缺** `tool`、`feature_namespace`、`structure_identity_key`、`identity_status`（连归一后的 `feature_id` 也没有，只有 `Feature_ID`）；直接喂 ⇒ 报 `ValueError: annotation candidates require a named tool column`，即便补了 `tool` 也会因**每行没有 feature namespace** 报 `ValueError: feature_namespace is required for feature identity`（本轮实测，仅 `annotation_consensus` 那条带 `tools` 的路径）。另写 `sirius_project.sirius/`、`sirius_summary/`。
  - **正式发布表（可直接喂）**：`_de_novo.py:1315-1316` 调 `publish_pathway_candidates(..., tool="SIRIUS")` ⇒ 写 **`annotation_candidates.csv` + `annotation_candidates_audit.json`**，候选表自带 `tool` 列**字面值 `SIRIUS`**、`identity_status="putative_candidate"`、`structure_identity_key`（仅满 27 位 InChIKey 归一）、`feature_namespace`（取自输入画像的 feature view，**有 view 才挂**；无 view 时该列为空 ⇒ 同样过不了上述 `feature_namespace` 校验）。
- ⚠ **`tool` 字面值 `SIRIUS` ≠ MCP 名 `identification_sirius`**（也 ≠ `sirius_annotation`）：consensus 的 `tools` 参数必须与候选表 `tool` 列**逐字对应**，B 拼 `tools` 时写 **`tools=["SIRIUS"]`**；写成 `["identification_sirius"]` 会因字面不符报错。该共享规则（含 `feature_namespace + feature_id` 复合键（该手册 §2.2）、InChIKey27、`tools` 三重语义（§2.3））由 **`identification_annotation_consensus`** 主责 → 见该手册 §2.3。
- **喂 consensus 只取 `annotation_candidates.csv`**（带 `tool`/`feature_namespace`/`structure_identity_key` 的正式发布表）；`sirius_annotation_candidates.csv` 是同列的**原始表**、缺 4 个身份列，**不能直接喂**；`sirius_annotation_result.csv` 每特征仅 1 行（rank=1），**不含全部候选**。

### 3.2 score 语义：由 `identification_annotation_consensus` 主责，本入口只写自己这一列

- **[官方] SIRIUS methods-background 原文**：`While the CSI:FingerID score is designed to rank different structure candidates for a single feature, it is not well suited to rank the top hits across several features based on their likelihood of being correct.` ⇒ **只适合同一 feature 内候选排序，不可跨 feature 排序**。跨来源/跨 feature 不可比的完整口径、复合键与 InChIKey27 身份见 **`identification_annotation_consensus`** 手册（§3 第 1 条）。
- **[官方] 量纲**：CSI:FingerID score 是**负的对数概率**，-∞（最差）到 0（最好）；FAQ 明写「什么算好值高度依赖化合物大小与分子式」⇒ **无普适阈值**。6.2 之前 CSV 只有未归一化分。
- **[官方] 分子式层**：`The score of a molecular formula candidate is a combination of the isotope pattern score and the fragmentation tree score.` ⇒ 本入口 `TreeScore`/`IsotopeScore`/`SiriusScore` 是**分子式层**组合分，与结构层 `CSI:FingerIDScore` **不是同一量纲**；本地又把两者塞进同一个 `Score` 列（且结构层取不到值，第 3 条）⇒ **不得跨阶段混比**。

## 4. 未核实

- **[未核实] SIRIUS 5.x 官方文档站未访问**（只核实 `v6.docs.sirius-ms.io` 可达）⇒ §2.1 的 5.x 命令写法依据**本机 6.x changelog 与工具代码注释**，非 5.x 文档原文；本机无 5.x 可执行文件，5.x 分支**未实测**。
- **[未核实] 真实登录后的端到端行为**（阶段 2 是否产出结构行、`CSI:FingerIDScore` 实际值、`--database pubchem` 能否跑通）——受纪律约束未执行真实鉴定程序、未下载模型/数据库，（2026-12-18 编写手册时尚未登录，当前是否登录以实测运行为准）。
- **[未核实] 结构数据库本地副本**来源/大小/更新机制：本机未发现该目录；官方只称「本地副本、定期更新」。
- **[未核实] 官方 allowlist 域名清单与代理配置细节**未逐一取回（faq 页仅外链「domains listed here」）。
- **[未核实] 6.0–6.5 分支「`fingerprints structures` 无 `classes`」是否与那些版本实际行为一致**：无对应可执行文件可测，仅据 6.0.0 changelog「CANOPUS 自动随指纹预测执行」推断。
- **[未核实] 论文补充材料与部分背景引用未逐一取 Crossref 题录**；论文里的评价集与阈值属**论文实验设置**，不可当新任务阈值。

## 5. 主要来源

- [官方] SIRIUS 6 官方文档站（访问 **2026-12-18**，只读 curl）· Methods background `https://v6.docs.sirius-ms.io/methods-background/`（CSI:FingerID score 语义原文、COSMIC、分子式打分=同位素+碎裂树、CANOPUS、ZODIAC、expansive search）· CLI `/cli/`（工作流原则、`--recompute`、仪器档与 ppm、各子命令）· IO `/io/`（`all data must be centroided`、`mappingFeatureId` 规则、summary 文件）· Account and License `/account-and-license/`（本地 vs webservice 功能边界、`sirius login`）· Install `/install/`（账户与许可、系统要求）· FAQ `/faq/`（分数负值/归一化、confidence、数据流）· Changelog `/changelog/`（6.6.4 / 6.6.0「results can differ from 6.5」/ 6.0.0 / 5.8.0 breaking）· Quick start `/quick-start/`。官方 README（boecker-lab/sirius `stable`，徽标 **6.5.4**；AGPL v3、再分发与 webservice 学术限定）
- [官方] 本机 **SIRIUS 6.6.4** 二进制自述（`--version`/`--help`/各子命令 `--help`/`login --show` 只读探测，2026-12-18）：`formulas -p` 默认 `default`、`structures -d` 默认 `BIO`、`summaries --format=TSV|ZIP|CSV|XLSX`（2026-12-18 快照时 `login --show` 曾返回 `Not logged in.`，不代表当前状态）
- [论文] Dührkop K 等 2015 *PNAS* 112(41):12580-12585 **10.1073/pnas.1509788112**（CSI:FingerID）· Dührkop K 等 2019 *Nat Methods* 16:299-302 **10.1038/s41592-019-0344-8**（SIRIUS 4）· Böcker S 等 2009 *Bioinformatics* 25(2):218-224 **10.1093/bioinformatics/btn603**（SIRIUS 原始论文）· ZODIAC 实为 Ludwig M 等 2020 *Nat Mach Intell* 2:629-641 **10.1038/s42256-020-00234-6**（**任务起点所称「Dührkop 2021 ZODIAC」题录不存在**，已更正）；以上**仅题录核实**，正文/补充材料未取回
- [本地] `src/tools/identification/_de_novo.py`（命令构造 `:868-933`、汇总解析 `:935-1062`、入口实现 `:1067-1319`；静默错配 `:986-989`、`:1018`；发布 `:1315-1316`）· `src/tools/identification/sirius.py:48` · `src/mcp_server/registrations/frontdoors.py:127-129,165` · `src/tool_catalog.json`（`identification_sirius` 条目）· `src/tools/identification/consensus.py:31-112` · 历史真实产物 `outputspace/20261208_163223_619362/`（50 特征运行、结构表 0 行）与 `20261208_155916_341233/`（1358 特征、exit `-9`）。完整来源题录、逐条定位与本轮探针记录见同目录 `evidence.md`。
