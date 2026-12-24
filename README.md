# MOA Complete

MOA Complete 在同一仓库中运行三个智能体。

- **A 分析规划智能体** 在 `plan/` 中规划分析步骤、依赖、候选工具和比较范围，保留用户的原始画图要求。
- **B 分析执行智能体** 在 `src/`、`agent_b/` 中依据实际输入选择参数并执行工具，登记执行记录与产物。
- **C 可视化与报告智能体** 在 `agent_c/` 中核对 B 的执行记录与产物清单，生成图、图注和 Markdown/PDF 报告。

Agent A 通过 `plan/orchestrator.py` 协调可选的知识检索和核心规划。
CLI 和网页共用 `Planner`。修订时从当前计划读回用户约束和知识摘要，
重新生成完整路线，通过校验后交给用户确认。详见 [规划说明](plan/README.md)。

## Python Environment

本机使用独立 Conda 环境 `moa`（`<conda_env>/moa`）。
环境定义在根目录 `environment.yml`，包含 Python 3.11、R 4.4、常用分析 R 包与项目 Python 依赖。
从项目根目录创建及使用：

```bash
conda env create -f environment.yml
conda activate moa
python -m pip check
python run_web.py --check
python run_web.py
```

本机 Conda 命令位于 `/public/software/anaconda3/bin/conda`；如尚未启用 shell 函数，
先执行 `source /public/software/anaconda3/etc/profile.d/conda.sh`。
模型凭据仍从本机 `.env` 加载。若使用本机 DeepSeek Harness，
`data/planning_model_config.json` 会引用 `~/.dsh/settings.yaml` 和
`~/.dsh/.credentials.yaml`，规划请求通过 OpenCode Go 的 OpenAI 兼容接口发送；该文件仅作本机配置，已加入忽略列表。
谱库另行下载，不随 Conda 环境或 Git 仓库分发。
`environment.yml`、`.codex/TASK.md` 分别记录环境定义与本次配置任务；`.codex/README.md` 说明任务目录用途。

要求 Python >= 3.10。依赖统一声明在 `pyproject.toml`；在专用虚拟环境中从项目根目录安装：

```bash
python -m pip install -e '.[web,test,quality-gates]'
python -m pip check
python run_web.py --check
```

Agent C 正式出图需要 `quality-gates` 提供的 PyMuPDF 来检查 PDF 排版碰撞。
仅安装基础包 `python -m pip install -e .` 不包含这项依赖。
`web` 提供网页依赖，`test` 提供 pytest/httpx，`dev` 提供 Ruff/mypy。
以上采用源码检出的 editable 安装，不承诺脱离资源目录的 wheel 部署。
不要直接升级共享研究环境；依赖检查和基础预检不代表完整分析验收。
当前环境验证结果及限制见 [测试说明](docs/testing/README.md)。

## Entry Points

### 计划确认与执行

CLI 和网页共用运行知识索引与证据账本。A 可选读流程参考，B 按注册工具名读取官方手册。两者都核对正文指纹。文献 RAG 使用已审核的来源，缺失时正常规划。网页 B 启动时把 A 的知识记录交接到执行目录。

命令行和网页共用 B 的执行入口。用户确认后，运行目录保存完整的 `plan_confirmed.json` 和单独的版本及内容指纹记录 `plan_confirmation.json`。网页执行前还会核对会话当前确认的版本。B 在内存中准备执行步骤，确认文件保持原样。

独立入口接受包含 `goal` 和 `steps` 的新版 JSON，每步须有 `step_number`、`stage` 和 `tools`，科学参数可留空。新的外部计划会分配时间戳目录。Markdown、旧分阶段计划和历史非时间戳目录仅供查看。

续跑请指定原目录中的 `plan_confirmed.json`、原数据、样本分组和对应的 `--outputspace` 根目录。旧版 `plan_initial.json` 和 `plan_execution.json` 只供查看，即使目录带时间戳也不能据此续跑或重跑 C。B 分别核验已完成步骤和监督分析的各组比较，仅复用有效成果。回执与总结同时记录全程步骤数及本次执行、复用和工具调用数。

成功调用的代码版本保存在 `plan_final.json` 的 `runtime_version` 中。续跑时，历史代码版本不同或缺失只会提示，并在本次 `execution_receipt.json` 的 `resume_warnings` 中记录。B 继续核对确认计划、输入、参数和产物，复用时保留原版本记录。单次执行期间仍要求 B 与工具进程版本一致。

监督分析部分续跑时，B 根据已核验组的参数、结果指标和待执行组决定是否重跑部分已完成组，并把理由记入 `plan_final.json` 的 `resume_decisions`。全部有效时直接复用。换工具经执行器接受后立即记录，再执行新工具。被拒绝的请求仅在模型动作日志中保留，不改变已确认路线。

`run_summary.json` 按最终路线列出步骤，插步、重排和换工具另记在 `route_changes`。本次实际调用的工具列在 `statistics.tools_used`。`tool_usage` 保留各步的调用次数、复用标记和指标，监督分析按 `by_contrast` 分组，质检记录按 `qc_by_contrast` 分组。完整复用沿用已保存的质检记录，旧回执缺失的文件数显示为 `null`。重算使用新的尝试目录，失败产物隔离到 `_invalidated/`，旧产物保留。

不同成功步骤中同名且取值冲突的指标只保留在工具明细里，不写入全局 `key_results`。续跑需要重新执行步骤时，旧摘要先移入本次运行的 `_invalidated/`。若执行中断，以 `execution_receipt.json` 的状态和 `plan_final.json` 的逐项记录为准。

正式回执写入 `execution_receipt.json`，`--receipt` 可在运行目录之外另存副本。C 继续使用同目录的 `plan_final.json` 和 `artifact_manifest.json`，用户作图要求随确认计划原样传递。

以下命令从项目根目录执行。日常使用以本节入口为准，不需要重跑集成或修补脚本。

```bash
python main.py                         # 交互式 A -> B -> C
python run_web.py                      # Web 服务，默认端口 8888
python run_web.py --host 127.0.0.1 --port 8001
python run_web.py --check              # 仅基础依赖预检，不启动服务
python agent_a.py                      # 与 main.py 相同的交互流程
python run_executor.py --plan PLAN \
  --data INPUT_DIR --metadata METADATA.csv
python -m agent_c --results-dir RUN_DIR
```

命令行显示计划后，输入 `ok` 或 `确认` 启动执行。直接回车或输入结束会取消本次计划。
CLI 将规划失败诊断与本次运行的知识索引保存在同一目录，B 执行结束后写入全流程回执。

统一入口只使用当前仓库代码。B 的具体工具通过当前仓库的 MCP stdio 服务运行，不调用相邻仓库脚本。

工具接口在进程首次加载时固定版本：A 与 B 预检共用目录快照，B 连接 MCP 后核对实际工具名和参数签名。
运行期间若修改工具目录、注册、分类或能力声明，旧进程会明确停止并要求重启；不支持在活跃分析中热更新工具。
此保护针对接口一致性，不是完整源码或依赖环境快照。更新完成后使用新进程运行。

预处理使用 `src/metadata_roles.py` 解析样本角色，A 的角色事实、B 的 kNN 预检以及训练/普通 kNN
共用 `SampleType`、`sample_type`、`Role` 等列名和 `sample/qc/blank` 语义。
显式 `sample_column/role_column` 优先；不存在的显式列不会回退。未知角色不会猜成生物样本，
仅有 `is_qc=false` 也不能证明样本角色。明确依赖角色的 kNN 参数会在上游提峰前检查 metadata。

多类 ropls PLS-DA 的固定矩阵置换检验保留全部标签置换及原固定分折。若某个置换训练折仅有
一个类别，该折使用仅由训练标签确定的响应均值作零成分预测，并写入
`plsda_permutation_fold_audit.csv`；不丢弃该折或置换。完整模型和正常折仍使用真实 ropls，
常数 X、非法或非有限输入继续报错；此规则不会降低完整模型请求的成分数。

默认监督统计规则：排除 BK、QC 组及 metadata 标记的 blank/qc 后，有效生物组数 **>2** 时，
先做一次全组 PLS-DA，再依次做所有无序组对的 OPLS-DA（G×(G−1)/2 次）；恰好两组时只做
一次 OPLS-DA，不默认追加 PLS-DA。只有用户明确取消对应模型或明确限定比较范围时才豁免对应项；
单纯提及 PLS-DA/OPLS-DA 不取消另一类默认模型，追加某组对也不取消其他默认组对。
文献与 Skill 不覆盖此默认规则。每个模型独立步骤、独立输出，使用同一份上游预处理矩阵；
OPLS 通过 `statistical_analysis_simca(model_type="oplsda", comparison_groups=["A", "B"])`
筛选原始组的样本列，不修改原矩阵/metadata，不将其余组并为一组。全组 PLS 省略该参数。
规划与 MCP 编译校验组对覆盖、先后顺序、输入与输出；数据/样本不足应明确报告阻塞，不能漏做后宣称成功。

可控规划失败以退出码 2 停止，不启动 B/C；时间戳运行目录中的 `planning_failure.json`
记录 `status=planning_failed`、`executed=false`、阶段与完整错误，`failed_candidate.json`
仅供诊断。请求审计和实际捕获的有限尝试分别在 `planning_prompt_audit.json`、
`planning_attempts.jsonl`，终端显示诊断路径；这些文件不代表成功计划或已完成分析。
无真实用户来源记录的旧计划保持原显式路线；直接调用统计工具仍只拟合指定的单个模型。

### 本地谱库检索

使用公开工具 `identification_gnps` 的 `library_search` 操作进行本地谱库检索。
该操作由本地 R 程序执行，所需运行环境和谱库需另外准备。谱库匹配提供候选注释，
不能据此宣称已经过标准品确证。

`library_paths`、`ion_mode` 和 `offline` 是此操作专用的顶层选项。
`library_paths` 指定本地 MSP 谱库，`ion_mode` 可选 `positive` 或 `negative`。
启用离线模式时须明确提供谱库路径，程序会关闭 KEGG 查询。
具体输入输出见[正式工具清单](src/tool_catalog.json)。

命令行入口为 `python main.py`，网页入口为 `python run_web.py`。
`scripts/compat/` 仍保留两个旧网页入口，端口和预检行为见[脚本说明](scripts/README.md)。
Web 默认监听 `0.0.0.0`；只需本机访问时显式指定 `--host 127.0.0.1`。
基础预检不导入完整 Web 应用，不等于实际启动验收，见 [Web 入口与资源说明](web_frontend/README.md)。

## Repository Navigation

| 位置 | 职责 |
|---|---|
| `plan/` | A 的规划、检索、审查源码，不是实施计划文档目录 |
| `src/`、`agent_b/` | B 的执行、工具实现、预检和产物衔接 |
| `agent_c/` | C 的可视化与报告 |
| `web_frontend/` | Web 应用；页面使用 `static/` 下的 JS/CSS |
| `tests/`、`web_frontend/backend/` | pytest 正式发现范围，见[测试分类与命令](docs/testing/README.md) |
| `scripts/` | 网页兼容入口和安装脚本，见[脚本说明](scripts/README.md) |
| `docs/` | [文档导航](docs/README.md)，包括使用说明、设计和维护记录 |
| `skills/` | 方法知识和技能参考。离线检索评估资料已移出运行仓库 |
| `inputspace/`、`outputspace/`、`data/` | 输入、运行结果与资源；不随源码整理搬动 |

网页环境和工具检查由网页后端提供。旧版离线诊断已归档。
根目录 `conftest.py` 是覆盖所有正式测试目录的 pytest 配置，也应保留原位。

## Runtime Resources

新会话和新运行使用北京时间时间戳 `YYYYMMDD_HHMMSS_ffffff`。分配器直接创建目录，
遇到重名时递增一微秒再试。历史目录可只读查看，启动时不会自动改名或迁移。

| 入口 | B 运行目录 | 计划和回执 |
|---|---|---|
| 命令行 A 启动 B | `<输出根>/<运行时间戳>/` | A 分配目录，B 在同一目录保存确认计划和执行回执 |
| 网页 | `<输出根>/<会话时间戳>/<B执行时间戳>/` | 会话层保存 `analysis_plan.json` 和 `agent_b_receipt.json`，回执的 `run_dir` 指向 B 运行目录 |

网页修改会话标题时保留原目录。两种入口都把 `plan_confirmed.json`、`execution_receipt.json`、
`plan_final.json` 和 `artifact_manifest.json` 放在 B 运行目录。C 从这里读取交接文件，
默认在其下的 `agent_c_output/<交付时间戳>/` 保存每次交付。
B 正常结束或部分完成时，C 核对最终计划、产物总清单及实际文件。至少有一份可核验的成功产物才开始报告。
有真实结果文件的零命中可以交接。全部步骤因科学条件不足跳过时，B 保留跳过原因，命令行全流程记为部分完成，退出码为 3。

外部 Agent 需要创建独立实验/归档目录时，在项目根使用：

```bash
python -m src.run_directories
python -m src.run_directories --root /path/to/outputspace
```

命令只创建目录并输出绝对路径。正式 MOA 入口会自行分配，无需先调用。
开发约束见 [AGENTS.md](AGENTS.md)。正式工具清单为 `src/tool_catalog.json`。

命令行 A 和网页优先读取进程环境变量，其次读取项目根目录的 `.env`。输入、输出和工作目录
默认位于项目根下。显式设置 `MOA_RUNTIME_ROOT` 后，三者默认位于该运行根下。
`MOA_INPUTSPACE`、`MOA_OUTPUTSPACE` 和 `MOA_WORKSPACE` 可分别覆盖对应位置。

单独启动 `run_executor.py` 时，省略 `--outputspace` 会使用项目下的 `outputspace/`。
使用自定义输出根时请显式传入该参数。`python -m src.run_directories` 优先使用
`--root`，省略时按进程环境变量和项目 `.env` 解析输出位置。

网页账号库位于 `web_frontend/data/accounts.sqlite3`，各账号的会话库位于
`web_frontend/data/userdbs/<账号目录>/sessions.sqlite3`。导入网页应用会初始化数据库，
还可能处理旧单库。单独设置运行根无法隔离网页数据。

备份运行数据时，请停止相关写入，另行保留账号库、全部个人会话库和尚未处理的历史库。
详见[网页数据与验证说明](web_frontend/README.md#验证与数据边界)。

复制 `.env.example` 为本机 `.env`，通过环境变量提供 API 和外部资源配置。`.env`、虚拟环境、数据库、模型、R 库、输入和运行输出均不进入仓库。大型领域 RAG 索引应在仓库外构建，并用 `MOA_CURATED_CHROMA_PATH` 或 `MOA_RESOURCE_ROOT` 指向。

## Input Space

正式分析输入统一放在 `inputspace/`，并按数据阶段分类：

```text
inputspace/
├── raw/          # .raw、.d、.wiff 等厂商原始数据
├── mzml/         # 转换后的 mzML/mzXML
├── tables/       # 特征峰表、定量矩阵
├── metadata/     # 样本分组和批次信息
└── libraries/    # MSP、MGF 等谱库
```

交互运行时应输入具体文件或子目录，而不是 `inputspace/` 根目录。例如峰表输入为
`inputspace/tables/feature_table.csv`，原始数据输入为 `inputspace/raw/`。输入数据由
`.gitignore` 排除，不进入代码仓库；可通过 `MOA_INPUTSPACE` 修改输入空间位置。

## Literature RAG

A 可通过文献检索和技能获取流程参考，C 可检索作图规范和解释边界。正式规划不读取旧版 JSON 工作流模板。

网页绘图建议按原图所属运行的知识索引和证据账本核对图注及绘图说明。查看建议只读，交互改图可按本次运行的知识配置补充检索。无可核验资料时仍可绘图。

新版 C 正式出图只读取本次 B 运行的最终执行记录和产物总清单。已取消论文复现模式、配方接口和相关环境变量。文献资料仍可用于检索与引用。

`MOA_test/softwares_database_RAG` 是旧版 LlamaIndex 索引，不能直接复制给当前 Chroma
检索器。应从原始知识文本重新构建版本化索引。以下路径均由使用者配置，不写入代码：

```bash
export MOA_KNOWLEDGE_ROOT=/path/to/moa-knowledge
export MOA_RESOURCE_ROOT=/path/to/moa-runtime-resources

python -m plan.build_curated_rag \
  --source-root "$MOA_KNOWLEDGE_ROOT/softwares_database" \
  --cleaned-root "$MOA_KNOWLEDGE_ROOT/phase1_output/cleaned_workflows" \
  --target "$MOA_RESOURCE_ROOT/chroma_v2_2" \
  --index-version rag-v2.2.0

export MOA_CURATED_CHROMA_PATH="$MOA_RESOURCE_ROOT/chroma_v2_2"
```

构建器纳入工具/指南、`paper_workflows`、`repro_recipes` 和清洗工作流，排除聚合重复
文件；索引 manifest 只保存相对来源和内容指纹。目标目录已存在时构建器拒绝覆盖，发布
新版本后通过 `MOA_CURATED_CHROMA_PATH` 切换和回滚。

## Scientific Figures

命令行和网页均从 B 的最终执行记录与产物总清单读取结果。C 根据用户要求和实际数据选图，分别审核单图及自主组图。缺少科学依据的要求需记录理由和证据。模型随正文撰写和修订图注，最多五轮。

每次生成或仅重写报告都会分配 `<B运行目录>/agent_c_output/<C版本>/`，保存科学事实、图件、审核、报告和清单。`publication/` 下提供 `index.html`、`Scientific_figures.pdf`、`publication_figures.zip` 和 `publication_manifest.json`。`--output-dir` 可指定版本父目录。旧平铺报告保留只读查看。

`current.json` 的 `version` 指向最近可用版本，`last_ok` 保留最近完整版本。`ok` 表示完整交付，`partial` 表示报告和有效图片可用但仍有缺项。报告失败或没有有效图片记为 `failed`，不会替换当前版本。仅重写报告会检查 B 的交接记录、原图、双审和旧图册，使用原图及最新定稿重新导出。

## Artifact Contract

B 按步骤编号和工具关键词分开保存结果。

```text
<B运行目录>/steps/step_N/attempt_M/<工具关键词>/结果/
```

`N` 是计划步骤编号，`M` 是执行器分配的编号，单步重试时可能沿用原编号。
部分多组比较在 `结果/` 下按 `contrast_id` 分开保存。
`artifact_manifest.json` 登记逻辑产物和实际文件。C 使用它和 `plan_final.json` 核对结果，
并从最终计划的 `user_figure_intent` 和 `figure_hints` 读取用户作图要求。

MZmine 原生特征表保留 `feature_table_<suffix>_<list>[_quant_full].csv` 文件名。
质检要求 `feature_table.csv` 时，从本次登记的 MZmine 结果中识别包含 m/z、RT 的原生表。
完整表与对应的 MS2 配对表同时存在时，通用质检选择完整表。仍有多份候选时报告歧义。

工具报错、质检未通过或产物登记被拒绝时，执行器将本次调用的失败文件移至
`_invalidated/retry_K/<原相对路径>/`，包括最后一次尝试。只隔离本次运行内的独立输出，
跳过软链接和与已成功结果重叠的目录。比较子任务分别处理。
`attempt.json` 记录来源和目标，遇到同名文件时为记录加编号，保留原文件。
判断执行是否成功应核对执行记录和产物清单，不能仅凭文件存在。

全量统计表和已筛选的差异特征表应分别使用。筛选结果为零时，报告应依据实际统计证据说明，
不得拿其他指标的入选数量替代差异特征数量。

带 QC/空白的输入应在 metadata 中明确 `SampleType`（`sample`、`qc`、`blank`）和
`is_qc`。MetNormalizer 要求至少 3 个 QC、完整样本标注及有限强度；执行预检按实际矩阵检查，
不自动插入或重排 kNN。未知上游输入在工具执行边界核验。现有前处理工具支持独立关闭
背景比值、检出率、强度过滤和填补；`fixed_background_qc` 模式按明确配置执行固定背景扣除、
负值截零和 QC 零比例过滤，保留逐特征原因，不执行填补。普通 kNN 模式仍保留既有默认过滤。
PCA 可独立纳入 QC；监督比较与 FBMN 组间比较排除 QC/blank。没有实测进样序时不支持以进样序为自变量的校正。
工具手册和默认参数供 B 参考。B 在执行当前步骤时决定具体参数，可明确接受适用的参考值。
执行完成与论文结果可比性分别报告。

CSV/TSV 交接使用 `src/table_contracts.py` 的独立规范视图：峰表采用
`feature_id,mz,rt_med`（RT 为秒）并显式识别样本列。MZmine 多指标列每个样本只选一种共同定量指标；
原生导出保留，填补、校正和统计不读取过期原始强度或把注释字段当作样本。
B 先核对当前矩阵、分组表和已有的上游样本记录，再按角色和指定比较筛选。样本顺序以矩阵为准。
成功回执的 `matrix_input` 记录矩阵样本、交给工具的样本和排除原因。
R 的规范输入放在工具输出的 `_canonical_inputs/`；OpenMS 从 featureXML/consensusXML
生成额外标准 CSV，原生 TextExporter 输出保留。

全量统计、显著子集、重要度和化合物注释按不同角色解析。已知显著子集不能作为 GSEA/mummichog
的全量统计背景；MetaboAnalyst ORA 保留显著查询集用法。缺少真正的样本矩阵、统计值或目标数据库 ID
会明确失败，不能通过改表头补造。

## Verification

```bash
python -m pytest --collect-only        # 全部正式测试的发现检查
python -m pytest -m "not integration" # 不运行已标记的外部集成测试
python -m pytest -m integration        # 单独准备依赖和测试资源后运行
```

无参数 `python -m pytest` 仍运行全部正式测试，不默认隐藏集成测试。
外部集成测试按现有能力检查决定是否跳过；缺失 Python 依赖仍可能导致错误，不能视为通过。
根目录 `conftest.py` 在 pytest 进程中拦截常规的 `.env` 文件读取和 dotenv 加载，保留已导出的环境变量。
测试配置用 fixture 注入。启动子进程时请显式传入测试所需的环境变量，避免默认继承本机配置。
独立启动的 Python 进程不会自动应用上述读取限制。专项真实数据实验不纳入默认发现范围。

测试范围及外部依赖见[测试说明](docs/testing/README.md)。

外部 Agent 的运行目录约定见 [AGENTS.md](AGENTS.md)。

## Autonomous tool selection knowledge

默认通用知识由 `data/knowledge_config.json` 选择 `data/paper_method_knowledge_20261014_v3/`，包含28份正文/56个hash准入片段和5个通用Skill。原6个专家文档保留在v2/expert_methods，另6个补核文档位于data/paper_expert_methods_20261014_v2，共12个按真实范围注册、默认不启用；都匀及新增SI应用参考均保留应用论文身份。CLI/Web规划与报告使用同一任务知识快照；环境变量可显式覆盖索引与审核清单。旧发布包保留。应用论文卡片仍需核对原文，未知来源在 `generic_only` 下拒绝准入；本轮合同和检索验证不代表科学复现或独立迁移通过。

2026-10-09 自主选择代码历史验收记录为受影响合同 411 通过、最后数据与依赖 65 通过，退出码 0。当时未执行完整 RAW 与论文查验。

第三批用户原文补核另发布 `data/paper_expert_methods_20261014_v3/` 9份有范围专家文档，共21注册且默认不启用；旧12保留。DeepMASS2026独立来源，新增审核范围/当前缺口以验收记录第三批为准，通用28正文/56片段索引未改。

## Web/C compatibility update (2026-11-16)

The updated Web UI uses the existing account authentication and per-account databases. Agent C is shared by CLI and Web. Agent C and Web reuse the shared modules in `src/` and `plan/` and the knowledge settings in `config.py`. Journal export is provided by `agent_c/plotting/journal_export.py`.

### Native msconvert in the local moa environment

This machine also has the official self-contained Linux ProteoWizard
`4.0.26337-e0e1b9e` distribution in `$CONDA_PREFIX/opt/proteowizard-4.0.26337-e0e1b9e`,
with a launcher at `$CONDA_PREFIX/bin/msconvert`. Activate `moa` before use.
It is an external binary installation, not a Conda package; recreating
`environment.yml` alone does not install it. Its bundled .NET runtime leaves the
existing Python/R dependency versions unchanged.

MOA resolves native msconvert from `MOA_MSCONVERT_PATH`, the selected Python
interpreter's directory, the active Conda environment, and PATH. It uses Docker
when no native executable is found. Native RAW inputs are resolved to actual
absolute paths because the Thermo reader rejected symbolic-link inputs in this
verification. A failed conversion is not automatically retried with a different
backend.

A real Thermo `DY-1-1.raw` conversion preserved 3,646 MS1 and 3,640 MS2 spectra,
including centroid peak data. **Current downstream limitation:** the installed
`mzR 2.40.0` rejects the generated `MS:1002993` instrument term (Q Exactive Focus).
Native conversion is verified, but these outputs are not yet accepted by the
existing mzR/XCMS input path. Do not treat this installation as full-analysis
acceptance or rerun the failed workflow without resolving that incompatibility.
Docker is absent; the current user lacks subordinate UID/GID mappings required
for standard rootless Docker. A Podman probe also reported unsupported overlay
storage on the home filesystem. No system configuration was changed.

Installation and verification evidence is in
`outputspace/20261204_170652_852829/`, including the official archive, its SHA256,
conversion logs, mzML files, regression results and downstream read failure.


### RAW conversion before B preprocessing (2026-12-07)

The public registry now contains two conversion tools plus the existing 26 five-module
B tools: `convert_raw_to_mzml_msconvert` and `convert_raw_to_mzml_ThermoRawFileParser`.
RAW input goes through `00_data_conversion` before `01_ms_preprocessing`; existing mzML
skips conversion. The current OpenMS pipeline also starts from mzML and exports MGF
inside its processing chain. To preserve its required profile input, use converter
option `peak_picking=false`. Conversion failures and incomplete mzML now raise errors;
existing target outputs are protected. Other retired B tools remain unregistered.
