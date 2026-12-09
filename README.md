# MOA Complete

MOA Complete 将三个智能体放在同一仓库：

- **A 分析规划智能体**：`plan/`，生成带工具合同、证据引用和 `PlotSpec` 的 `PlanDocument`。
- **B 分析执行智能体**：`src/`、`agent_b/`，按 B 的工具目录执行分析，登记产物并写运行摘要。
- **C 可视化与报告智能体**：`agent_c/`，独立消费计划和 B 结果，生成图、图注、Markdown/PDF 报告。

Agent A 的 `plan/agents/` 包含知识检索、核心规划、独立科学审查及图表报告四个角色，
由 `plan/orchestrator.py` 统一编排。修订使用 `plan/patch.py` 原子补丁，
`plan/citations.py` 管理保存到计划与日志的文献引用。默认规划模型为
`deepseek-reasoner`，输出上限 `32768` tokens、参考资料预算 `120000` 字符；
分角色配置和兼容模式见 [plan/README.md](plan/README.md)。

## Python Environment

本机使用独立 Conda 环境 `moa`（`/public/home/luxiang/.conda/envs/moa`）。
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
模型凭据仍从本机 `.env` 加载。谱库另行下载，不随 Conda 环境或 Git 仓库分发。
`environment.yml`、`.codex/TASK.md` 分别记录环境定义与本次配置任务；`.codex/README.md` 说明任务目录用途。

要求 Python >= 3.10。依赖统一声明在 `pyproject.toml`；在专用虚拟环境中从项目根目录安装：

```bash
python -m pip install -e '.[web,test]'
python -m pip check
python run_web.py --check
```

基础安装为 `python -m pip install -e .`；`web` 提供 Web 附加依赖，`test` 提供 pytest/httpx，
`dev` 提供 Ruff/mypy。仅在使用旧 LlamaIndex 检索时安装 `legacy-rag`；使用其 HuggingFace
本地嵌入时再增加 `legacy-rag-local`，不作为普通导入的必需依赖。
以上采用源码检出的 editable 安装，不承诺脱离资源目录的 wheel 部署。
不要直接升级共享研究环境；依赖检查和基础预检不代表完整分析验收。
当前环境验证结果及限制见 [测试说明](docs/testing/README.md)。

## Entry Points

### Scientific feedback planning

CLI 与 MassOmics Web 规划默认使用 `generic_only`：历史 Memory 隔离，应用论文、复现配方及无法确认来源的知识不进入规划；通用工具知识与公共谱库继续可用。显式设置 `MOA_KNOWLEDGE_POLICY=legacy` 可保留旧知识策略，不能用于盲测。

带 `execution_strategy="staged_autonomous_replanning"` 的计划由共享 `ActAgent` 分阶段执行：B 从当前产物生成科学诊断，A 在计划预算内自动修订后续步骤，C 汇总全部有效结果。原始 metadata 分组默认保持不变。无阶段字段的旧计划继续一次性执行。

运行目录保留 `original_plan.json`、版本化 `revised_plan_v*.json`、`scientific_diagnostic*.json`、`replan_trace.json`、`knowledge_policy.json` 和 CLI `planning_prompt_audit.json`。`steps/` 中各步骤/尝试独立保存，`artifact_manifest.json` 指向当前有效产物；上游条件变化时后续依赖失效，旧尝试只作审计。API/工具失败与无显著科学差异分别记录，报告生成不代表分析成功。2026-09-25 两次软件全流程均通过，论文实验复现未完整通过；见 [验收与独立比较](docs/testing/20260925-scientific-feedback-acceptance.md) 和 [执行记录](temporary_script/fullflow_logs/README.md)。

以下命令从项目根目录执行。日常使用以本节入口为准，不需要重跑集成或修补脚本。

```bash
python main.py                         # 交互式 A -> B -> C
python run_web.py                      # Web 服务，默认端口 8888
python run_web.py --host 127.0.0.1 --port 8001
python run_web.py --check              # 仅基础依赖预检，不启动服务
python agent_a.py                      # A 规划后自动接 B/C
python run_executor.py --plan PLAN \
  --data INPUT_DIR --metadata METADATA.csv
python -m agent_c --plan PLAN \
  --results-dir RUN_DIR --metadata-csv METADATA.csv
```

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

### Public multi-library search

`python main.py` 的规划器会列出已安装且文件齐全的 `database_file/*.json` 谱库清单，
由智能体按离子模式、目标、文献及用户选择设置 `library_match_cosine.reference_path`。
本机公开联合谱库清单为 `database_file/public_gnps_massbank_positive.json`、
`public_gnps_massbank_negative.json` 和 `public_gnps_massbank_any.json`，
包括 GNPS NIH Round 2 正/负离子谱库及 MassBank 2026.11。
下载来源、文件校验值和实际谱图数量记录在 `database_file/download_provenance.json`。
需要明确指定时，可在分析要求中提供相应离子模式的清单路径；已有单个 MSP/MGF 用法仍可用。

清单模式执行严格模式过滤和完全重复谱去重，`top_k` 为联合库全局候选数。
结果仍为 `library_match_cosine_result.csv`，附 `ref_library/ref_accession/ref_sources`；
`reference_library_audit.json` 与 `reference_provenance.csv` 记录实际来源、版本哈希及去重情况。
缺文件或哈希不符会失败，不静默回退演示库。新下载/换版本后须核实来源并更新清单哈希。
相同化合物的不同谱图、同分异构候选仍可能并存；候选注释不等于标准品确证，未计算target-decoy FDR。

清单格式及资源路径见 [谱库说明](database_file/README.md)。

非必需的旧启动包装统一放在 `scripts/compat/`：`run_agent.py` 委托 `main.py`，
`run_web_port8001.py`（默认 8001）和 `run_web_simple.py`（默认 8000，含启动检查）
均委托 `run_web.py`。需要使用这些包装时，命令改为 `python scripts/compat/<文件名>.py`；
原根目录包装路径不再保留，常用的 `python main.py` 和 `python run_web.py` 不变。
Web 默认监听 `0.0.0.0`；只需本机访问时显式指定 `--host 127.0.0.1`。
基础预检不导入完整 Web 应用，不等于实际启动验收，见 [Web 入口与资源说明](web_frontend/README.md)。

## Repository Navigation

| 位置 | 职责 |
|---|---|
| `plan/` | A 的规划、检索、审查源码，不是实施计划文档目录 |
| `src/`、`agent_b/` | B 的执行、工具实现、预检和产物衔接 |
| `agent_c/` | C 的可视化与报告 |
| `web_frontend/` | Web 应用；页面使用 `static/` 下的 JS/CSS |
| `tools/` | 独立分析脚本，区别于 `src/tools/` 的注册工具实现 |
| `tests/`、`agent_c/tests/`、`web_frontend/backend/` | pytest 正式发现范围；[测试分类与命令](docs/testing/README.md) |
| `scripts/` | `compat/` 兼容入口及常量、`diagnostics/` 版本诊断、`setup/` 安装；见 [脚本说明](scripts/README.md) |
| `temporary_script/` | 专项实验、诊断、迁移与离线资源脚本，见 [用途索引](temporary_script/README.md) |
| `docs/` | [文档导航](docs/README.md)，包括使用说明、设计和维护记录 |
| `skills/`、`evaluation/` | 方法知识与评估资源，不是待清理的零散文档 |
| `inputspace/`、`outputspace/`、`data/` | 输入、运行结果与资源；不随源码整理搬动 |

本轮外围归类及待处理文件见 [整理报告](docs/maintenance/organization-report.md)。
测试、Web 入口和绘图共享的后续评估见 [运行边界整理](docs/maintenance/runtime-organization.md)。
`doc/02/version_matrix.md` 仍由 `scripts/diagnostics/run_version_check.py` 读写，保留原位。
该诊断脚本不参与 MOA 启动。`scripts/compat/paper_method_extractor_V4.py` 仅供旧测试兼容导入。
根目录 `conftest.py` 是覆盖所有正式测试目录的 pytest 配置，也应保留原位。

## Runtime Resources

新建 `outputspace` 一级目录统一使用 **北京时间 `YYYYMMDD_HHMMSS_ffffff`**，
例如 `20260921_153025_123456/`。名称只包含时间戳，不含类型、模型、任务名或 UUID。
分配器通过原子建目录避免并发覆盖；同一微秒冲突时递增微秒部分。
CLI 的计划、回执、运行摘要与结果归入同一目录；Web 新会话采用相同格式，修改标题不改目录。
工具目录和数据文件名保持原约定。读取入口兼容旧格式目录，启动时不自动迁移。
2026-09-21 已按用户授权显式迁移现有 118 个一级目录并修复引用与软链接，
见 [迁移清单与核验](temporary_script/output_timestamp_migration_20260921/README.md)。

外部 Agent 需要创建独立实验/归档目录时，在项目根使用：

```bash
python -m src.run_directories
python -m src.run_directories --root /path/to/outputspace
```

命令只创建目录并输出绝对路径；正式 MOA 入口会自行分配，无需先调用。
历史清理脚本按用户要求放在 `outputspace/cleanup_old_records.py`，默认预览，
`--apply` 将北京时间前天之前（不含前天）的一级时间戳目录移入 `/data2/luxiang/trash/`；
用法见 [清理说明](outputspace/cleanup_old_records.README.md)。
开发约束见 [AGENTS.md](AGENTS.md)。显式设置 `MOA_PLANS_DIR` 时仍可另外保存计划副本；
默认计划随运行保存，不在输出根创建共享 `plans/`。

CLI/Web 的输入、输出、工作目录及 Web 数据库由同一解析器管理，可用 `MOA_RUNTIME_ROOT`
指定独立运行根，分项环境变量优先。服务不再在导入或读取会话时迁移文件；修改会话标题保持
存储标识不变。新数据库默认在 `runtime/web/`，旧库存在且没有显式配置时兼容使用并警告。
参见 [配置与显式迁移](docs/maintenance/runtime-migration.md)；用户改为直接移动后，outputspace、
workspace 和会话库已移入 `/data2/luxiang/MOA_resources/MOA_complete_runtime`，inputspace 原位保留。
原位置保留兼容软链接，因此不需要修改 `.env`，旧路径仍有效；不要删除这些链接。
11 个旧文件已归档，见 [存量文件清单](docs/maintenance/legacy-files.md)。

2026-09-21 将三组资源移入本项目：`rlib_B/` 为实际 R 包库，
`database_file/GNPS/` 为 GNPS 谱库，`docs/references/` 为参考资料。
原 `MOA_test/rlib_B`、`MOA_old/database_file/GNPS`、`MOA_test/参考资料` 均保留
指向新位置的兼容软链接；共享使用者可继续访问旧路径。资源不纳入 Git。
迁移记录见 [资源迁移说明](temporary_script/resource_relocation_20260921/README.md)。
外部运行根、`MassOmics-Agent/data/chroma_v2_2/`、工作区的 Python 补充包目录
`temporary_script/moa_complete_contract_overlay_20260910/` 保持原位，Python/Conda 环境未迁移。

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

RAG 由 A 和 C 只读使用；B 的工具执行、QC 和产物衔接不依赖 RAG。A 检索流程、
方法和参数证据，C 检索作图规范和解释边界。RAG 不可用时，A 回退内置模板，C 回退
发表级基础样式和事实报告。

## Paper Reproduction Benchmarks

论文复现是可选的外部评测，不是 MOA 的内置分析目标。论文专用方法知识可以作为
`skills/` 中的 Skill 供 A 参考；论文结果目标、验收阈值和复现配方必须放在仓库外的临时
测试模块。若需要通过 C 加载外部复现配方，显式配置目录：

```bash
export MOA_REPRO_RECIPES_DIR=/path/to/temporary/repro_recipes
python -m agent_c --repro-recipe-id example --results-dir RUN_DIR
```

目标约束是：未设置 `MOA_REPRO_RECIPES_DIR` 时，C 不加载任何内置论文配方。
该约束已接入独立 C 和 Web 配方加载；存量配方文件保留，只有显式配置目录后才加载。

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
python temporary_script/rag_evaluate.py --top-k 5
```

构建器纳入工具/指南、`paper_workflows`、`repro_recipes` 和清洗工作流，排除聚合重复
文件；索引 manifest 只保存相对来源和内容指纹。目标目录已存在时构建器拒绝覆盖，发布
新版本后通过 `MOA_CURATED_CHROMA_PATH` 切换和回滚。

## Scientific Figures

`python main.py` 的正式 C 阶段默认启用新版科研绘图：PCA/PLS-DA 的标签引线与描述性区域、ID 热图与完整候选分页、紧凑网络与类别图。C 补齐缺省展示配置，显式的关闭、选集、配色、尺寸等仍优先，不要求 A 生成特定样式开关。

本次图件自动汇总至 `outputspace/<本次运行>/agent_c_output/publication/`：`index.html`、`Scientific_figures.pdf`、`publication_figures.zip`、`publication_manifest.json`。图册包含本次完整分页、ID表、绘图配置与审计；组合页只在唯一、匹配的数据和样本范围具备时生成，缺项/歧义有明确原因。VIP参考线取实际声明阈值，未知则不画；不借用旧运行或再次执行分析。CLI结束时打印上述入口，图册导出失败会传回报告失败状态。实现及验证边界见 [main.py科研图默认接入](docs/design/20260923-main-publication-integration.md)。

A 从实际读取的参考资料提取本任务适用的作图需求，另保留缺数据和范围外项目；不内置特定论文的图件数量、组名或结果阈值。C 使用 `figure_requirements` 与既有 `visualizations`/`plot_specs` 共同核对覆盖，完成清单按实际渲染结果计算。

有明确图注时逐面板核对，正文截断后仍保留后部图注；未评估面板会补评或明确报错，图号以原文为准。规划修订保留模型选择的配置和适用性，不把不同图号的同类图混为一项。谱库匹配误接网络产物时，仅在谱图来源类型兼容且唯一的情况下修复连接并记录原因。
适用图另经观测值依据复核：绘图能力不能替代独立实测数据。确认缺测的要求保留为限制，不能通过换图型或指向统计步骤解除；新输入任务会重新评估。

通用科学视图包括 `hca_dendrogram`、`annotated_heatmap`、`annotated_network`、`chemical_class_bar`，无需论文配方环境开关。C 在 `agent_c_output/scientific_data/` 保存只读派生数据和审计：HCA 使用实际得分聚类；热图连接原选集、候选注释与校正丰度，不重新筛选；网络结构来自真实候选SMILES。分类默认使用已有类别，明确选择 `classification_method=heuristic` 才复用现有名称/SMILES规则，来源和Unknown保留。置换图只显示实际数据支持的表达，不冒充SIMCA截距。

实现与验收见[科研作图修复](docs/plans/20260920-fix-scientific-figures.md)。RDKit绘图加载适配只使用安装包自身依赖，不修改共享环境；不可用或缺结构时如实报告不完整。

## Artifact Contract

B 新运行的每个工具输出到：

```text
<run_dir>/<工具名称>/结果/
```

`artifact_manifest.json` 登记逻辑产物和实际文件。峰表、MGF、差异表解析顺序为显式参数、manifest、受控候选文件名；缺失或同优先级歧义会显式失败。C 优先读取 A 的 `plot_specs`，兼容旧 `visualizations`。

MZmine 原生特征表保留 `feature_table_<suffix>_<list>[_quant_full].csv` 文件名。
当旧计划的 QC 点名 `feature_table.csv` 而该文件不存在时，仅对 MZmine 工具，
从本次报告的产物中识别唯一且包含 m/z、RT 的原生特征表，继续执行行数、列和缺失值检查；
缺失或多份候选仍判失败。执行器保留最后一次失败的输出，供诊断使用。

重试前的失败输出保存在 `<outputspace>/<独立时间戳>/_failed_attempts/<run_id>/`；
该归档根的 `failed_attempt.json` 记录来源和目标位置。
不删除失败证据，也不放入当前运行目录，以免报告扫描将旧失败产物当成有效结果。

mixOmics 全量统计表为 `differential_feature_table.csv`，多组联合筛选子集为
`statistical_analysis_mixomics_differential.csv`；筛选结果为零是合法科学结果。
差异热图使用 `heatmap_differential_matrix.csv` 的真实入选特征与 log2(x+1) 强度；
零命中有配套统计证据时显示说明面板，报告不借用 Top VIP 数量。
2026-09-18 已完成两次真实 `python main.py` 规划、执行、生图和报告验收，详见
[修复与验收记录](docs/plans/20260917-fix-mixomics-qc-and-statistics.md)。

带 QC/空白的输入应在 metadata 中明确 `SampleType`（`sample`、`qc`、`blank`）和
`is_qc`。MetNormalizer 要求至少 3 个 QC、完整样本标注及有限强度；执行预检按实际矩阵检查，
不自动插入或重排 kNN。未知上游输入在工具执行边界核验。现有前处理工具支持独立关闭
背景比值、检出率、强度过滤和填补；`fixed_background_qc` 模式按明确配置执行固定背景扣除、
负值截零和 QC 零比例过滤，保留逐特征原因，不执行填补。普通 kNN 模式仍保留既有默认过滤。
PCA 可独立纳入 QC；监督比较与 FBMN 组间比较排除 QC/blank。没有实测进样序时不支持以进样序为自变量的校正。
Cosine 默认检索全部谱图并启用 0.02 Da 母离子容差；谱库候选仍不等于确证鉴定。
网络的最大前体质量差由 `max_precursor_shift` 单独控制；modified cosine 联合直接与位移候选。
Skill 参数仅补缺省/工具默认值，保留已有明确选择；能力缺口和方法偏差进入计划及 C 报告，
执行完成与论文结果可比性分别报告。见 [LC-MS 交接修复](docs/plans/20260918-fix-lcms-skill-execution-handoff.md)。
本轮修复、限制及验收见 [main.py 全流程记录](docs/plans/20260916-fix-main-full-chain.md)。

CSV/TSV 交接使用 `src/table_contracts.py` 的独立规范视图：峰表采用
`feature_id,mz,rt_med`（RT 为秒）并显式识别样本列。MZmine 多指标列每个样本只选一种共同定量指标；
原生导出保留，填补、校正和统计不读取过期原始强度或把注释字段当作样本。
R 的规范输入放在工具输出的 `_canonical_inputs/`；OpenMS 从 featureXML/consensusXML
生成额外标准 CSV，原生 TextExporter 输出保留。

全量统计、显著子集、重要度和化合物注释按不同角色解析。已知显著子集不能作为 GSEA/mummichog
的全量统计背景；MetaboAnalyst ORA 保留显著查询集用法。缺少真正的样本矩阵、统计值或目标数据库 ID
会明确失败，不能通过改表头补造。详见 [修复设计与验证记录](docs/plans/20260914-fix-csv-tool-contracts.md)。

## Verification

```bash
python -m pytest --collect-only        # 全部正式测试的发现检查
python -m pytest -m "not integration" # 不运行已标记的外部集成测试
python -m pytest -m integration        # 单独准备依赖和测试资源后运行
```

无参数 `python -m pytest` 仍运行全部正式测试，不默认隐藏集成测试。
外部集成测试按现有能力检查决定是否跳过；缺失 Python 依赖仍可能导致错误，不能视为通过。
测试不加载本机 `.env`，需要的配置用测试 fixture 注入。专项真实数据实验不纳入默认发现范围。

详细范围与决策见 `docs/prd/`、`docs/adr/`、`docs/design/` 和 `docs/plans/`。

外部子 Agent 的 MOA 产物目录约定见 [outputspace/EXTERNAL_AGENTS_README.md](outputspace/EXTERNAL_AGENTS_README.md)。

## Autonomous tool selection knowledge

默认通用知识由 `data/knowledge_config.json` 选择 `data/paper_method_knowledge_20261014_v3/`，包含28份正文/56个hash准入片段和5个通用Skill。原6个专家文档保留在v2/expert_methods，另6个补核文档位于data/paper_expert_methods_20261014_v2，共12个按真实范围注册、默认不启用；都匀及新增SI应用参考均保留应用论文身份。CLI/Web规划与报告使用同一任务知识快照；环境变量可显式覆盖索引与审核清单。旧发布包保留。应用论文卡片仍需核对原文，未知来源在 `generic_only` 下拒绝准入；本轮合同和检索验证不代表科学复现或独立迁移通过。

2026-10-09 自主选择代码收尾：[完整验收报告](docs/testing/20261009-autonomous-tool-selection-completion.md)。受影响合同411通过，最后数据/依赖65通过，退出码0；完整RAW与论文查验未执行。

第三批用户原文补核另发布 `data/paper_expert_methods_20261014_v3/` 9份有范围专家文档，共21注册且默认不启用；旧12保留。DeepMASS2026独立来源，新增审核范围/当前缺口以验收记录第三批为准，通用28正文/56片段索引未改。

## Web/C compatibility update (2026-11-16)

The updated Web UI uses the existing account authentication and per-account databases. Agent C is shared by CLI and Web. `agent_c/compat/` contains C-only data/knowledge contract compatibility; existing A/B implementation, config.py and deployment configuration remain unchanged. Target `nature_distill` journal export and authentication assets are retained.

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
