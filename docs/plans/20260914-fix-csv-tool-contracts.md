# CSV 上下游兼容修复：设计与实施计划

## 授权、目标与范围

用户于 2026-09-14 要求仔细调研、制定详细修复计划并立即实施。本文件同时记录修复设计、任务顺序与验收结果，不另设审批等待。

目标：约束图允许的工具交接必须选择正确产物，并在读取边界明确判断列、单位、样本矩阵、特征 ID 和分析语义是否满足要求；同义格式自动适配，缺失科学信息显式拒绝，不伪造数值或悄悄选择其他阶段数据。

保留算法、阈值、原始工具输出、既有公开调用签名和无关用户文件。不修改密钥、环境文件、CI/CD，不删除文件，不提交或推送 Git。当前目录没有 Git 元数据，因此用本轮修改清单和专项测试记录交付。

## 已有证据与修复设计

### D1：统一表格读取和特征表视图

- 当前 `rt` 与 `rt_med` 不一致；step4/5/6 硬性要求后者，step7 会补 0。
- step3/4/5/6/7/12 使用不完整的非样本列排除表，导致 area/height、校正 RT 或文本注释参与数值分析。
- 复用 pandas 与现有交接层，新增内部 `src/table_contracts.py`，不增加外部依赖。
- 内部特征视图使用 `feature_id,mz,rt_med,<sample columns>`；元数据保留但不参与样本计算。读取器返回独立的样本列列表。
- 接受已有 ID、m/z、RT 同义列；保留 ID 字符串及其前导零。别名冲突、重复样本名、不能解释的非数值样本列明确失败。
- MZmine 的 `datafile:<sample>:area/height` 按面积优先、仅有峰高时使用峰高处理，整张表使用同一种定量指标。视图只保留一套定量列，原生 CSV 保留所有指标，避免后续填补/校正被原始强度覆盖。仅在已知来源/显式单位时做分钟到秒转换，普通 `rt` 延续当前秒语义。
- 区分逐样本峰表/长表与已对齐宽矩阵：保留逐样本工具输入能力；统计、填补、FBMN 不把峰面积、峰高、sample 字段冒充跨样本矩阵，不靠行号拼接不同样本的峰。
- 不原地覆盖用户或上游文件；需要统一文件名或供 R 消费时，在已有 `_abc_handoff` 或工具工作目录写入规范视图。
- FBMN 的纯定量表保持兼容：只要求 ID 和样本强度，允许分别从 MGF 取得 m/z/RT，不能把 RT 当作 m/z，也不补造坐标。其他需要坐标的工具继续严格验证。

### D2：交接发现与统计结果契约

- 现有交接层仅建立链接；RAMClust 化合物矩阵和伴随映射可能丢失；有的工具实际需要 mzML，却被准备成仅含 CSV 的目录。
- 保持数据来源明确：显式输入存在但不兼容时，不从其他阶段借用表格。已知候选文件按产物角色查找，多个同级候选不静默取第一份。
- 统计结果区分全量统计表、显著子集和重要度排序；登记各工具真实文件名。
- 差异谱提取在全量表带 `significant` 时按其筛选；旧版已经筛选的无标记输入保留兼容。多比较结果要求选定比较，不无声合并成一个检验。
- 富集读取全量统计表及对应标识符，不能把重要度改名成 p 值，也不能用已筛选子集替代 GSEA/mummichog 的背景。
- MetaboAnalyst ORA 的背景来自数据库，允许 `enrichment_query` 接收只有 KEGG ID+pvalue 的显著查询；不向它强加全量统计/feature_id 条件。ChemRICH 保留仅 p 值和类别的分析，缺少 FC 时明确说明未评估变化方向。

### D3：注释、网络与通路输入

- 统一读取 `feature_id/Feature/Feature_ID`、`match/compound_name`、`ref_smiles/SMILES/CanonicalSMILES/smiles` 等真实同义字段，原始输出保留。
- MolNetEnhancer 按明确 rank 或同来源 score 选择最佳候选；不能让后出现的低分候选覆盖高分候选。没有名称但有合法结构的结果可以走现有结构分类路径，不能把分子式或候选 ID 假称为化合物名称。
- ChemRICH 必须有 p 值与类别/可映射标识；通路工具必须有目标数据库 ID 或其已有、可验证映射输入。纯鉴定表缺失统计值时显式说明需要关联统计结果，不生成伪造字段。
- 网络节点和边、MS2LDA motif 是不同产物；后者仅进入 MolNetEnhancer 的 motif 附加参数。
- OpenMS 对齐输出检查原生导出与 consensusXML；在本地可确定格式时生成独立标准视图，不把原生 TextExporter 文件仅改扩展名当普通 CSV。

### D4：约束图与字段检查

- 修正 XCMS-Obiwarp、MZmine-JointAligner 的实际 mzML 输入声明。
- 收紧重要度结果、纯注释、motif 与差异统计/网络输入之间的错误类型提升。
- 在现有目录/类型机制内增加必要的表格契约声明，统一规划端与执行端的兼容规则；有实际文件时检查列，无实际文件时仅承诺生产端确实保证的角色。
- 修复 `tool_schema.is_schema_compatible` 仅凭相同 ID 即通过的问题；现有转换器复用统一规则，避免出现两套互相矛盾的标准。

## 实施顺序与文件责任

| 任务 | 内容 | 主要文件 | 依赖 | 验收 |
|---|---|---|---|---|
| T1 | 增加共享读取/特征规范视图，记录原始字段与保留样本身份 | `src/table_contracts.py`、`src/format_converter.py`、`src/tool_schema.py` | 无 | 同义列、重复冲突、单位、样本列、前导零、源文件不变 |
| T2 | 接入冗余过滤、同位素、对齐、填补、批次与统计的 Python/R 路径；规范原生导出交接 | `src/tools/step3..8`、`XCMS.py`、`MZmine.py`、`OpenMS.py` | T1 接口 | 原有标准表行为保持；真实导出形状的输入正确处理或明确拒绝 |
| T3 | 修正统计产物解析、差异筛选及交接准备 | `src/artifact_manifest.py`、`src/tools/_artifact_resolve.py`、`agent_b/artifact_bridge.py`、`step9` | T1 | 选择正确生产者；全量/显著表不混淆；不丢映射伴随文件 |
| T4 | 注释别名、候选选择、富集/通路校验、FBMN 样本矩阵 | `src/tools/step10..14` 及必要内部注释辅助模块 | T1 接口 | 名称/结构进入正确节点；最佳候选稳定；缺失统计/ID 显式失败 |
| T5 | 修正类型图、目录和规划校验，补契约测试 | `src/tool_catalog.json`、`src/type_planner.py`、`plan/validate_tools.py` 及相关测试 | D1–D4 | 错误连线被拒绝，已有正确链路仍可达 |
| T6 | 汇总边界回归、源码检查和交付记录 | 相关 `tests/`、本计划、`docs/README.md` | T1–T5 | 有记录的测试结果与外部依赖限制 |

T2/T4/T5 按独立文件责任并行，T1/T3 由主执行者负责。代理不得覆盖其他责任方改动；共享接口变化先同步。

## 验证边界

1. 先增加能够复现实际失败的回归并确认失败原因，再实施。
2. L1：列别名、ID/单位/样本识别、冲突、缺少必需科学字段、类型图正反例。
3. L2：上游写出的 CSV 经真实交接层进入下游读取/分析；至少覆盖 XCMS 标准宽表、MZmine 多指标表、带注释/校正 RT 的表、统计到差异提取、库匹配/鉴定到网络、注释到富集/通路。
4. 保留原有相关测试，执行受影响工具、artifact、planner、schema 测试；检查新增代码 lint/类型与改动源码语法。既有无关静态检查失败单独记录，不顺手清理。
5. 外部 R/二进制/模型不可用时使用明确边界的解析/交接测试；不得声称已完成真实外部全链路验证。所有临时验证文件放项目 `temporary_script/validation/` 独立目录，不删除既有资料。

## 进度与证据

- [x] 复核上一轮源码与内存复现证据；明确设计和实施授权。
- [x] T1 共享表格契约。
- [x] T2 工具读取与原生导出。
- [x] T3 产物选择与差异筛选。
- [x] T4 注释、网络、富集和通路。
- [x] T5 约束图。
- [x] T6 回归验证与交付。

### 已执行的修复与范围

- 新增内部模块 `src/table_contracts.py`、`src/result_tables.py`、`src/annotation_contracts.py`；原转换器和字段 schema 复用真实契约。
- 工具读取接入：`step3/4/5/6/7/8/9/12/13/14`、`XCMS.py`、`MZmine.py`、`OpenMS.py`。库匹配和鉴定的 step10/11 原生结果保持不变，通过消费端适配。
- 交接/规划：`src/tools/_artifact_resolve.py`、`src/artifact_manifest.py`、`agent_b/artifact_bridge.py`、`agent_b/preflight.py`、`src/tool_catalog.json`、`src/tool_catalog.py`、`src/type_planner.py`、`plan/validate_tools.py`、`plan/inspect_data.py`。
- 增加 5 个回归模块：`test_table_contracts.py`、`test_result_table_contracts.py`、`test_csv_handoff_contracts.py`、`test_feature_consumer_contracts.py`、`test_annotation_csv_contracts.py`；同时保留并更新相关现有回归。
- 独立审阅暴露的两跳定量冲突、真实注释属性遗漏、单位遗漏、已选子集冒充背景、跨分支数据误选、嵌套运行布局、不同比较混合和 ID 别名不一致均已用针对性回归验证。

### 验证口径和环境

使用已存在的 `temporary_script/validation/clean_py310_20260911/bin/python`；实测可以导入 MCP 和 pandas，没有修改或安装共享环境。测试产物在 `temporary_script/validation/csv_contracts_root_20260914_*`、各责任组唯一测试目录，以及离线入口自动生成的 `pytest_*` 中，仅保存本次合成输入/输出。

初轮全项目离线回归为 1578 passed、9 failed、5 skipped、19 deselected。5 个失败是 FBMN 纯定量表回归，已修复并保持原测试输入；1 个是显式备用来源的既有鉴定交接回归，已修复。另 3 个是离线审计钩子拒绝 Python `--help` 子进程，单独执行原测试全部通过，不修改测试或降低断言。最终全项目离线回归仅将这 3 个已经单独证明的子进程用例分开执行。

新增共享模块、转换器、交接及其测试 Ruff 通过；28 个相关模块语法检查通过。既有 `tool_schema.py` 类型写法、`inspect_data.py`/`validate_tools.py` 等仍有原有静态检查问题，不为本次兼容修复扩大清理范围。

### 最终验证结果（2026-09-14）

| 边界 | 结果 | 说明 |
|---|---|---|
| 全项目离线非集成回归 | **1598 passed、5 skipped、22 deselected** | 203.23 秒；22 未选中 = 19 个外部 integration + 3 个另行执行的帮助子进程检查 |
| 3 个帮助子进程检查 | **3 passed** | 专用环境直接运行原测试，0.20 秒；不是被跳过或改变断言 |
| 最后补充的差异提取/交接/谱图 ID 回归 | **38 passed** | 全项目回归之后补齐 `SCANS` 身份兼容、全部 ID 不匹配显式失败；保留 `FEATURE_ID > TITLE > SCANS` 与其他读取器一致的优先级 |
| 新共享/注释/交接代码及新回归静态检查 | **Ruff passed** | 没有把原有大型文件的其他历史静态问题算作通过 |
| Python 语法 | **28 modules passed** | 工具、图、共享契约和交接相关模块；最终差异提取模块另由 38 项回归实际导入执行 |

复现全项目检查：

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  temporary_script/validation/clean_py310_20260911/bin/python -B \
  temporary_script/validation/run_offline.py --no-supplements \
  -m 'not integration' \
  -k 'not test_relocated_diagnostic_help_from_other_directory and not test_relocated_wrapper_help_from_other_directory' \
  --tb=short
```

3 个子进程检查是 `tests/test_version_check.py::test_relocated_diagnostic_help_from_other_directory` 和
`tests/test_web_entrypoints.py::test_relocated_wrapper_help_from_other_directory` 的两个参数化用例，
直接使用同一 Python 执行 pytest；临时目录采用新的 `temporary_script/validation/` 子路径。

最后 38 项来自 `tests/test_step9_differential_feature_extraction.py`、`tests/test_ms2_handoff.py`、
`tests/test_csv_handoff_contracts.py`、`tests/test_mgf_feature_identity.py`，
本次目录为 `temporary_script/validation/csv_contracts_root_20260914_13`。

### 保留的科学与外部验证边界

- KPIC/PITracer/TracMass/PeakOnly 的逐样本或合并长峰表可以进入逐样本冗余处理，但不等于已对齐的跨样本特征矩阵。FFT/DTW/LOESS 的 RT 校正本身不能凭列重命名完成跨样本特征对应；缺少矩阵时提示先完成真正对齐，不新增未经授权的方法学算法。
- 标识符映射、p 值、效应量不能凭名字生成；缺少这些信息时要求提供或关联真实结果。任意外部 CSV 是否涵盖完整统计背景，无法仅靠表头证明；已知显著子集文件名会被拒绝用于全量背景。
- 不宣称真实外部 R、OpenMS、MZmine、模型服务的全链路通过。OpenMS 解析依据官方 [ConsensusXML 1.7](https://raw.githubusercontent.com/OpenMS/OpenMS/develop/share/OpenMS/SCHEMAS/ConsensusXML_1_7.xsd) 与 [FeatureXML 1.9](https://raw.githubusercontent.com/OpenMS/OpenMS/develop/share/OpenMS/SCHEMAS/FeatureXML_1_9.xsd)，验证包含 XML 解析和现有子进程调用边界。

## 用户追加：全图逐边与真实工具验收

用户随后要求所有约束图允许的链路都兼容，并明确选择“合成小数据：先验证所有可运行工具的交接”。继续保留全部原始输入，未读取真实实验数据、密钥、历史分析输出，也未安装软件或下载模型。

### 本轮新增修复

1. 图中区分 `peak_table_directory`、`filtered_peak_table_directory`、`rt_corrected_peak_table_directory` 与真正的跨样本矩阵。CAMERA、mzAnnotation、FFT/DTW/LOESS 仅在输入已有矩阵身份时承诺保留矩阵；类型追踪通过 `input_dependent_outputs` 与编译器/可达性计算一致传播。
2. MetDNA、E-SGMN、NEIMS 的实现无条件报告未实现，改为不可执行节点；保留既有工具实现和原因，未通过删除正常功能来缩小测试范围。
3. MolNetEnhancer 增加真实 `enhanced_edges.csv`，交接/manifest 接受增强节点与边表，使增强网络可以再次消费。
4. RAMClust 伴随表放在交接目录 `companions/`，对齐工具不把它们当输入峰表；共享结果 writer 为 R 路径补齐从真实聚类成员计算的坐标伴随表，不再依赖不存在的原始表。
5. RT 校正的多运行输出按 `run_id` 拆分，保留样本身份；mzAnnotation 实际导出补充来源样本字段及输入已对齐时的过滤矩阵。
6. 纯 MGF 输入可以根据相同解析器的谱图 ID 和实测前体质量生成最小鉴定表；不伪造样本强度。支持 MZmine 的唯一原生 MGF 文件名，多个文件要求明确选择。
7. GSEA/mummichog 没有任何 KEGG 映射时明确失败；KEGG 接受七库 `query_precursor_mz` 和 SIRIUS `IonMass` 的真实前体质量别名，不将参考库质量或其他值代用。
8. 真实 OpenMS 运行发现 map 名称为 `UNKNOWN`：使用保留的 `unique_id` 与实际输入 featureXML 关联恢复样本名，不按文件顺序猜测。无有效映射仍拒绝。
9. 真实 ropls 运行发现无正交分量时的占位矩阵不能拼接：按得分矩阵实际维度判断；无置换检验的摘要 p 值保留 NA，不伪造统计证据。

### 逐边覆盖结果

完整清单为 [逐边 Markdown](../testing/csv-graph-edge-audit.md) / [机器可读 JSON](../testing/csv-graph-edge-audit.json)，由本轮 `audit_graph.py` 从当前工具目录生成。共有 **66 节点，61 个代码层面支持节点；578 条按输出生成条件和输入端口计数的边**，包含自连接，不等于 578 个完整多输入工作流。

| 状态 | 端口边数 | 证明范围 |
|---|---:|---|
| reader_verified | 375 | 每个生产格式夹具经真实交接层进入对应读取器 |
| local_consumer_verified | 37 | 本地网络、差异提取等消费者实际运行；部分其他输入是明确合成数据 |
| shared_parser_verified | 13 | 谱图解析、ID、提取共有边界；上游外部工具并未逐个运行 |
| handoff_verified_model_unrun | 33 | 谱图输入準备通过；外部预测模型/候选库尚未逐个运行 |
| mapping_condition_verified | 52 | 原生字段缺失时失败，显式提供映射后消费通过；不证明真实数据库可映射 |
| external_or_edge_not_run | 68 | 63 条原始/转换/峰检测/XML 工具组合、5 条 CSU-MS2 结果到下游组合，尚无本轮完整组合证据 |

因此 **`all_edges_end_to_end_passed=false`**。不得将字段测试或在 R 子进程边界的夹具算成全部真实软件端到端通过。厂商 RAW 无法用任意合成文本代替；其他模型还需要可用权重、候选库及部分软件授权/登录。以上保留为具名证据缺口，不标成成功。

新增矩阵测试：

- `tests/test_feature_edge_matrix.py`：375 个表格边组合、覆盖完整性检查、4 个实际冗余工具输出检查、1 个 RAMClust 实际共享 writer 检查、16 个真实 FBMN 消费组合，共 **397 passed**。
- `tests/test_annotation_edge_matrix.py`：10 种原生注释输出 × 3 种实际网络来源，共 **30 passed**。SIRIUS ID 映射为显式合成来源映射；不声称解析器自动解决所有 SIRIUS 命名。
- `tests/test_enrichment_edge_matrix.py`：40 注释→通路对 × 有无映射、12 统计→富集对 × 有无映射、SMILES/mass 映射条件正反例，共 **124 passed**。通路 R 使用明确夹具，Python 富集算法实际运行。
- 图、上述矩阵及交接统一回归 **673 passed**。

### 真实外部运行结果

| 实际运行 | 结果 | 本轮证据 |
|---|---|---|
| R missForest/BPCA | **5 passed** | `run_offline.py --synthetic-r`，真实 R，不是替身 |
| OpenMS 对齐→分组→导出→规范 CSV→KNN | **passed** | `csv_real_tools_20260914/run_89a43d9e3807/result.json`：60 特征、3 样本；缺失 3→0；原始输入哈希不变 |
| KNN→真实 mixOmics | **passed** | `run_r_969cd608c73e/result.json` 的 mixomics 项：R exit 0、40 特征/12 样本、ID 保留；同一文件记录的是修复前 SIMCA 失败，不能将整文件称全过 |
| KNN→真实 ropls（无正交分量、无置换） | **passed** | 修复后 `run_r_d0201a15dbd8/result.json`：R exit 0、40 特征、ID 保留 |
| 新增正式真实 ropls 回归 | **1 passed** | `tests/test_ropls_real_contract.py`，真实 R；无正交分量计数 0、未计算的 pR2Y 为 NA |
| MZmine 启动探测 | **--version passed** | 本机 4.7.30；没有冒充峰检测/导出的完整分析证明 |

所有路径均位于项目 `temporary_script/validation/` 下；脚本与用途说明见 `csv_real_tools_20260914/README.md`。

### 最后回归与交付状态

- 最新全项目离线非集成检查：**2214 passed、5 skipped、22 deselected**，221.72 秒。22 未选中仍为该次收集时的外部 integration 及三个已分开验证的帮助子进程用例。
- 全项目检查之后的 ropls 修复：真实 R 回归 **1 passed**；统计与特征消费者相关回归 **62 passed、4 deselected**。未无理由重复整个全仓测试。
- 差异提取自连接补充：**6 passed**，包括重读自身产物、`SCANS` 和前导零。
- 新增矩阵、共享交接、类型图相关变更通过相称 Ruff 检查；大型旧工具模块仍有此前列明的既有静态问题，不宣称全仓静态检查全绿。
- [x] 修复并验证本轮已复现的兼容性失败。
- [x] 全部允许端口边可追溯到逐边证据状态。
- [x] 合成小数据的表格读取、本地消费者及具备依赖的部分真实工具运行。
- [ ] 全图所有外部生产者→消费者组合真实端到端运行。缺口已逐边列出，不能以本轮结果作此承诺。
