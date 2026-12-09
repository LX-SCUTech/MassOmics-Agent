# 04 identification（鉴定）

职责：多种鉴定工具的候选结果，以及候选汇总（consensus）。平台入口通过薄适配器
或同一函数对象调用本目录私有模块中的唯一实现；旧 step10–step12／GNPS 路径继续
作为兼容别名，不复制算法、模型加载或结果解析。

当前 MCP 只公开 **GNPS、SIRIUS、CFM-ID、候选共识**四个入口，权威清单见
`src/tool_catalog.json`。GNPS 的四种操作为谱库搜索、经典分子网络、FBMN、注释传播，
结果记录真实本地后端。下文 19 项清单描述保留的 Python 方法身份，不能视作当前 MCP
启用清单；七种通用谱库匹配及其余旧入口均为未注册备份。

- 入口清单：`src/tools/identification/registry.py`（本包自有清单，**不**修改全局
  tool_catalog / 注册表 / 规划能力；注册与目录改动由注册集成责任人负责）。
- 候选共识：`src/tools/identification/consensus.py`，统一调用
  `src.annotation_contracts.build_annotation_consensus`（唯一共识实现，由接口作者维护）。
- `import src.tools.identification` 不导入任何方法模块；函数按需（首次属性访问）导入，
  因此缺少可选后端时本包仍可导入并列出清单。

## 入口（真实函数身份）

`resolve_entry(name)` 直接返回 producer 模块中的**同一对象**（例如
`resolve_entry("sirius_annotation") is step11.sirius_annotation_impl` 为 `True`），
签名、默认值与 docstring 以 producer 为准。`__init__` 只在首次访问时惰性导入；本包
**不**用入口名（如 `sirius_annotation`）重新导出函数，以免与 MCP 工具名混淆——取函数
请用 `resolve_entry(name)`。

### 平台方法文件

每个平台/算法族有独立文件，提供该平台的独立导入路径。文件内函数只做
`return <producer>.<impl>(同名参数...)`（测试用 AST 断言：适配函数只包含一次调用、
无分支/循环；文件不导入 subprocess/requests），签名与 producer 完全一致。

| 平台文件 | 平台入口（函数） | 对应入口名 | 真实实现 |
|---|---|---|---|
| `gnps.py` | `spectral_annotation` | `spectral_annotation` | `src.tools.identification._gnps.spectral_annotation_impl` |
| `gnps.py` | `molecular_networking_gnps` | `molecular_networking_gnps` | `src.tools.identification._gnps.molecular_networking_gnps_impl` |
| `sirius.py` | `sirius_annotation`、`sirius_unknowns_annotation` | `sirius_annotation` | `step11.sirius_annotation_impl` / `step11.sirius_unknowns_annotation_impl` |
| `cfmid.py` | `cfm_id_annotation` | `cfm_id_annotation` | `step11.cfm_id_annotation_impl` |
| `library_matching.py` | `cosine` / `jaccard` / `spectral_entropy` / `spec2vec` / `ms2deepscore` / `blink` / `msbert` | `library_match_*`（7 个） | `step10.library_match_*_impl` |
| `additional_methods.py` | `deepmass`、`csu_ms2`、`metdna`、`e_sgmn`、`neims`、`fbmn`、`ms2lda`、`molnetenhancer` | `deepmass_annotation` … `molecular_networking_molnetenhancer` | `step11.*` / `step12.*` 同名 `_impl` |
| `msdial.py` | `run_msdial_console`、`import_msdial_annotation` | （04 平台入口，非共识工具） | `src.tools.ms_preprocessing.msdial.*`（与 01 共用唯一实现） |
| `msfinder_metfrag.py` | `ms_finder`、`metfrag` | （**声明不可执行**） | 无实现，抛 `UnsupportedPlatformError` |

`registry.PLATFORM_MODULES` 给出 `MethodEntry.submodule → 平台文件` 的映射，
`registry.platform_entry(entry)` 取出该文件中的函数（测试断言清单全部 19 个入口都有）。

### 清单（19 个共识候选工具）

| 入口名 | 真实实现 | 身份 / 后端 | 声明 |
|---|---|---|---|
| `spectral_annotation` | `src.tools.identification._gnps.spectral_annotation_impl` | GNPS 谱库匹配（R：Spectra/MetaboAnnotation） | 已实现，外部依赖就绪后启用 |
| `molecular_networking_gnps` | `src.tools.identification._gnps.molecular_networking_gnps_impl` | GNPS 经典分子网络（Python） | 已实现 |
| `library_match_cosine` | `src.tools.identification._library_matching.library_match_cosine_impl` | modified cosine（Python） | 已实现 |
| `library_match_jaccard` | `src.tools.identification._library_matching.library_match_jaccard_impl` | 容差 Jaccard（Python） | 已实现 |
| `library_match_spectral_entropy` | `src.tools.identification._library_matching.library_match_spectral_entropy_impl` | 谱熵（Python） | 已实现 |
| `library_match_spec2vec` | `src.tools.identification._library_matching.library_match_spec2vec_impl` | Spec2Vec | 已实现，需模型文件 |
| `library_match_ms2deepscore` | `src.tools.identification._library_matching.library_match_ms2deepscore_impl` | MS2DeepScore | 已实现，需权重 |
| `library_match_blink` | `src.tools.identification._library_matching.library_match_blink_impl` | REM-BLINK | 已实现，需权重 |
| `library_match_msbert` | `src.tools.identification._library_matching.library_match_msbert_impl` | MSBERT | 已实现，需 checkpoint |
| `deepmass_annotation` | `src.tools.identification._de_novo.deepmass_annotation_impl` | DeepMASS2（docker） | 已实现，需镜像与模型 |
| `sirius_annotation` | `src.tools.identification._de_novo.sirius_annotation_impl` | SIRIUS（Java） | 已实现，需可执行文件；结构检索需登录 |
| `cfm_id_annotation` | `src.tools.identification._de_novo.cfm_id_annotation_impl` | CFM-ID（Docker／原生） | 已实现，需可用程序、模型及候选结构 |
| `csu_ms2_annotation` | `src.tools.identification._de_novo.csu_ms2_annotation_impl` | CSU-MS2（外部仓库） | 已实现，需 `CSUMS2_HOME` 等 |
| `metdna_annotation` | `src.tools.identification._de_novo.metdna_annotation_impl` | MetDNA | **受限未实现** |
| `e_sgmn_annotation` | `src.tools.identification._de_novo.e_sgmn_annotation_impl` | E-SGMN | **受限未实现** |
| `neims_annotation` | `src.tools.identification._de_novo.neims_annotation_impl` | NEIMS | **受限未实现** |
| `molecular_networking_fbmn` | `src.tools.identification._molecular_networking.molecular_networking_fbmn_impl` | FBMN（Python） | 已实现 |
| `molecular_networking_ms2lda` | `src.tools.identification._molecular_networking.molecular_networking_ms2lda_impl` | MS2LDA（sklearn） | 已实现，需 scikit-learn |
| `molecular_networking_molnetenhancer` | `src.tools.identification._molecular_networking.molecular_networking_molnetenhancer_impl` | MolNetEnhancer | 已实现，RDKit 可提高确定性 |

“受限未实现”的入口调用时会由 producer 抛出 `ToolRestrictedError`，原因取自
`step11._RESTRICTED_TOOLS`（本包不复制、不改写限制原因文本，`additional_methods` 直接转发）。

## 不可执行平台（显式声明）

| 平台 | 位置 | 原因 / 处理 |
|---|---|---|
| MS-FINDER | `msfinder_metfrag.ms_finder` | 仅 Windows；`step11._RESTRICTED_TOOLS["ms_finder"]` 登记其功能由 SIRIUS 承担。调用抛 `UnsupportedPlatformError`（原因转引自 producer 注册表）。 |
| MetFrag | `msfinder_metfrag.metfrag` | 工作区无任何实现、入口、CLI 适配或结果导入适配，也没有经核验的项目内结果格式，故不写导入适配。调用抛 `UnsupportedPlatformError`。 |
| MS-DIAL（04 注释结果适配） | `msdial.tool_identity["annotation_result_adapter"]="not_implemented"` | 04 只复用 01 的官方控制台调用与显式结果表导入；**没有**经真实运行核验的 MS-DIAL 注释输出格式，因此不写“注释结果导入”适配器。 |
| MetDNA / E-SGMN / NEIMS | `additional_methods` | 受限未实现（见上表），保留 producer 原因，非可执行。 |

两者都不在 `SUPPORTED_CONSENSUS_TOOLS`、不进入 `ENTRY_EXPORTS`，永远不会产生候选。
## 候选共识

```python
from src.tools.identification import build_candidate_consensus_evidence, get_method_entry, resolve_entry

sirius = resolve_entry("sirius_annotation")          # == step11.sirius_annotation_impl
result = build_candidate_consensus_evidence(
    candidates_df, tools=["library_match_cosine", "sirius_annotation"])
```

`candidates_df` 为 04 各工具候选长表（`feature_id` 等别名 + 具名来源列 `tool`/`source`/
`platform` + 结构标识）。返回值：

- `candidates_long` / `agreements` / `conflicts` / `evidence`：`build_annotation_consensus`
  原样输出；每个候选行保留，每工具自己的分数字段保留，**不做跨工具平均**。
- `structure_identity_key`：完整 InChIKey 精确比较（现有实现产出），前 14 位骨架**从不**用于合并。
- `msi_level`：输入表中已有的 MSI 字段逐行原样携带（无该列时为 `None`）；
  工具一致**不会**提升或改写 MSI。
- `tool_agreement`：一致/冲突特征（状态原样复制自现有实现，不在此重算）+ `msi_changed_by_agreement` 恒为 `False`。
- `identity_diagnostics`：按前 14 位骨架分组，标出同名异构体。
- `skeleton_conflicts`：同一特征、同骨架但 InChIKey 不同、且没有任何可区分候选标识
  （`ref_id`/`candidate_id`/`ref_accession`/`accession`/`candidate_rank`）时显式列出，
  不合并、不猜测身份。

以下输入直接报错（不静默丢信息）：

- 表内重复列名（例如分属两个工具的 `Score` 被拼接、被自动改名）→ `ValueError`。
- 缺 `feature_id`、缺具名来源列、`tools` 与表内工具列不一致、`tools` 中的工具无候选行 →
  由 `build_annotation_consensus` 原有的 `ValueError` 报出。

## 限制（未验证 / 不声称的能力）

- 本包**不**探测环境，也不声明任何软件可用：`available_entry_names()` 只表示函数可导入；
  各平台文件的 `tool_identity[...]["executable_here"]` 为 `"unverified"`，不是可用性证据。
- 模型类方法（Spec2Vec/MS2DeepScore/BLINK/MSBERT）缺少依赖或权重时在匹配前明确失败，经典算法必须由其独立入口选择。真实模型运行仍未验证。

- 不提供规划器可执行声明、不注册 MCP 工具、不修改 tool_catalog；这些由注册/规划集成负责。
- GC/EI 谱与 ESI-MS² 的混用防护、MSI 等级判定规则属于 producer 与科学方法责任人，
  本包只保证不通过共识改写 MSI。
- 本包未执行真实外部软件运行（R/GNPS R 后端、SIRIUS/Java、CFM-ID/DeepMASS docker、
  MS-DIAL 控制台、各模型权重）；相关能力为 UNVERIFIED，需由协调者用真实资源验证。

## 测试

```bash
<python> -B -m pytest -p no:cacheprovider \
  tests/test_b_identification.py tests/test_b_identification_migration.py
```

`test_b_identification.py` 覆盖清单身份与共识；`test_b_identification_migration.py`
覆盖平台文件（导入路径、AST 无算法、签名一致）、可执行纯 Python 方法的真实小数据运行
（cosine/jaccard/spectral_entropy、GNPS networking、FBMN）、外部软件在缺输入时**不启动子进程**
即失败、受限/不可执行平台显式报错、MS-DIAL 导入的来源声明，以及平台输出进入共识后分数不跨工具平均。
测试不下载资源、不调用网络、不运行外部软件。

## 权威实现位置

`_gnps.py`、`_library_matching.py`、`_de_novo.py`、`_molecular_networking.py` 保存实际算法。根目录 `GNPS.py`、step10/11/12 通过 `sys.modules` 指向这些同一模块对象，保留私有 helper、猴子补丁与函数身份。平台脚本依赖本包内部权威实现。`library_methods/` 为七种谱库方法提供独立脚本，复用唯一匹配引擎。


## 2026-12-07 SIRIUS 与 CFM-ID 运行配置

- `_cfmid_runtime.py` 是 CFM-ID 生产者与规划器共用的私有运行方式解析器，
  不增加 MCP 入口。`MOA_CFMID_BACKEND=auto|docker|native` 默认先检查 Docker，
  再检查原生程序。显式 `MOA_CFMID_BIN` 选择该原生程序；无效显式配置明确失败。
  `MOA_CFMID_MODEL_DIR` 指向含 `[M+H]+/` 与／或 `[M-H]-/` 的模型根目录。
  自动发现使用程序所属前缀的 `share/cfm-id-*/cfmid4/`；各模型需要非空的
  `param_output.log` 和 `param_config.txt`。规划器观察到前提后仍报告 `unknown`，
  实际分析是否成功应检查本次输出。
- 本机 `moa/bin/cfm-id` 与 `cfm-predict` 使用 `moa/opt/cfm-id-4.4.10/` 中的
  Conda 渠道原生程序和隔离 C++ 依赖。这是逐包校验后的安装，未执行成功的 Conda
  求解安装事务，未替换主 Python／NumPy／R。来源与校验记录见该目录
  `installation-manifest.json`。Docker／Podman 实际尝试受用户命名空间权限限制。
- SIRIUS 6.6 使用三个阶段：formulas → fingerprints/classes/structures →
  write-summaries；结构阶段包含 CANOPUS，按真实成功命令重算在线结果。仅第一阶段导入 MGF，后续复用同一个 `.sirius` 项目文件。
  5.x／6.0 的既有命令形式保留。6.6 默认复用 `~/.sirius-6.6` 登录目录；
  `MOA_SIRIUS_WORKSPACE` 可显式覆盖，覆盖时应在相同目录登录：
  `sirius --workspace=<目录> login --email <邮箱> --password`。
  实际 6.6.4 连分子式阶段也要求有效登录及许可。
- SIRIUS 自动发现顺序为：`sirius_bin` 参数 > `SIRIUS_BIN`/`SIRIUS_EXE` >
  PATH 中的 `sirius` > 常见安装目录 > conda 环境与包目录。conda 环境扫描覆盖
  `~/anaconda*/envs/*`、`~/miniconda*/envs/*`、`~/miniforge*/envs/*` 以及隐藏的
  `~/.conda/envs/*`（`conda create` 默认位置，例如 `~/.conda/envs/moa/bin/sirius`），
  不依赖启动器的 PATH。显式指定的路径无效时直接判为未找到，不回退到自动发现。
  每个候选都须通过 `sirius --version` 启动探测，且发现过程不读取或修改登录凭据。
  输出解析支持新导出字段，
  结构表为空时读取已有分子式结果，保留特征编号与原始行用于追溯。
- 本轮真实参考谱图证据位于 `outputspace/20261207_105203_027966/`。
  参考自匹配只证明软件调用与数据读写；样本鉴定准确性、错误发现率及完整 A→B→C
  流程需要各自证据。本文历史登记时“未执行外部软件”的说明不替代本轮分阶段记录。


## 本机实际运行核验（2026-12-07）

- SIRIUS 6.6.4 已安装于 `moa/bin/sirius`，用户已完成登录。现代命令链为 `formulas` → `fingerprints classes structures` → `write-summaries`；结构阶段包含 CANOPUS 并使用 `--recompute`，后续阶段复用 `.sirius` 项目，不重复导入 MGF。默认复用 `~/.sirius-6.6` 的登录状态，显式 `MOA_SIRIUS_WORKSPACE` 可选择其他目录；程序不会读取或输出凭据。
- 真实 stdio MCP 的 `identification_sirius` 调用已通过一份公开 GNPS 参考谱返回 Esculetin、分子式和 SMILES；上游 `InChIkey2D` 保存于现有 `InChIKey` 列，为十四个字符的连接结构标识，不能视作完整 InChIKey。解析器识别真实 `mappingFeatureId`、`structurePerIdRank` 等字段，优先使用结构数据库搜索表。
- 本机无可用 Docker；Podman 拉取镜像因用户映射权限失败。CFM-ID 4.4.10 使用经过来源与哈希核验的 Conda 渠道原生程序及隔离依赖；这是独立包安装，不代表 Conda 求解器安装成功。安装根为 `moa/opt/cfm-id-4.4.10/`，启动包装为 `moa/bin/cfm-id` 和 `cfm-predict`，模型通过 `moa/share/cfm-id-4.4.10/cfmid4/` 发现，依赖库仅对子进程设置。
- 真实 `identification_cfmid` MCP 调用已加载实际模型并返回参考候选排序；该试验只有一个已知候选，只证明程序与数据调用正常。它需要用户候选结构列表或输入特征表中的 SMILES。
- 当前版本四个定向测试文件共132项通过，零失败、错误、跳过。两种工具的参考谱验证均不代表用户样本的鉴定准确性或完整 A→B→C 链已经通过。
- 证据：`outputspace/20261207_105203_027966/`，其中 `sirius-final-stdio-verification.json`、`cfmid-stdio-verification.json`、`final-focused-regression.json` 分别记录实际调用与测试。SIRIUS 验证脚本曾错误检查 CFM 的排名字段；正式调用与产物已成功，后续独立读取正确的 `Rank` 字段完成核验，原报错日志保留。

GNPS 谱库匹配接受新版 XCMS 的 `feature_id` 身份列；仅在旧 `Feature` 列缺失时添加兼容列，保留原始标识。谱库候选及质量编号查询仍需按证据强度解释。

GNPS library search accepts `n_cores` to bound R workers and `kegg_lookup=False`
to skip optional online formula/name/mass first-hit lookups. Existing defaults
are retained. `library_matches_all.csv` preserves all threshold-passing matches
before the legacy top-hit view, including query feature IDs and library metadata.
This additional candidate file is written only when threshold-passing matches exist.
These matches are candidate evidence; KEGG first-hit IDs do not establish identity.

SIRIUS successful version discovery is cached only within the current Python process.
The key includes launcher, application JAR, effective Java, conda prefix and workspace
identities; failed probes, login state, credentials and network state are not cached.

## 05候选交接

`consensus.publish_pathway_candidates` publishes native GNPS/SIRIUS/CFM-ID candidates as `annotation_candidates.csv`, retaining all available rows, original fields, tool and putative status. GNPS uses its full threshold-passing match table; SIRIUS retains an additional `sirius_annotation_candidates.csv` beside its legacy top-hit view. Full structural keys may be computed from explicit SMILES with installed RDKit; conflicting key/SMILES remain evidence without a usable canonical identity. Source namespace comes only from the identification input/candidates, never from 03. Missing provenance or target database mapping remains an explicit downstream requirement. Consensus outputs can be supplied directly as a CSV or published under the canonical name.
