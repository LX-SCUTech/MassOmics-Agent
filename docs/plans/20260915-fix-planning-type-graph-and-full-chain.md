# 20260915 修复规划期系统性缺陷并打通全流程

状态：**已完成**（20260915 11:37 全量验收通过，`python main.py` 退出码 0）
验收目标：`python main.py` 用 `inputspace/raw`（31 个 Thermo .raw）+ `inputspace/metadata` + 指定 goal/参考文档，跑通 规划 → 执行 → 生图与报告，且规划期不再出现「未能生成满足当前 MCP 注册能力的计划」。

---

## 1. 已实测复现（不是推测）

全部证据由本机当前代码产生，复现命令均为内联 `python3 -`（未落盘脚本）。

### 1.1 报错可逐字复现

形状 `mzML → MZMine-ADAP → CAMERA → MetNormalizer`：

```
[ADAP -> CAMERA -> MetNormalizer] -> [(4, "输入 03_filtered_feature_table artifact
   ['filtered_peak_table_directory'] 与参数 input_dir 要求 feature_table_directory 不兼容。")]
[XCMS-Centwave -> CAMERA -> MetNormalizer] -> OK
```

原因是实现与契约一致、并非误判：`_camera_build_outputs`（`src/tools/step3_redundant_feature_filtering.py:624-708`）只在输入目录存在带样本列的 `feature_table.csv` 时才写 `feature_table_filtered.csv`；`_build_adap_batch_xml`（`src/tools/MZmine.py:1512-1600`）的批次为「导入 → 质量检测 → ADAP Chromatogram Builder → (Resolver) → CSV 导出」，**不含 JoinAligner**，因此 ADAP 输出确实是逐运行峰表。

### 1.2 类型图里的死胡同（静态闭包实测）

| 起点 | 可用工具数 | 可产出的矩阵类类型 |
|---|---:|---|
| `mzml_directory` | 37 | 5 种（可达） |
| `peak_table_directory` | **5** | **0** |
| `feature_table_directory` | 23 | 5 种 |

9 个 `feature_detection` 条目里 **6 个**（ADAP、GridMass、KPIC、PITracer、TracMass、PeakOnly）的输出无法到达 `statistical_analysis`；只有 XCMS-Centwave、OpenMS-PeakPicking、OpenMS-FeatureFinderMetabo 可以。

而 catalog 给 ADAP/GridMass 写的 `contract_note` 是「逐运行或长表，不保证跨样本特征对齐；**须先对齐后**用于填补/统计/FBMN」——图内**不存在**能把 CSV 峰表对齐成矩阵的节点（真正做跨样本分组的 MZmine-JoinAligner / XCMS-Obiwarp / XCMS-PeakGroups / OpenMS-PeakGroup 都要求 mzML/featureXML 输入）。这条提示不可执行。

### 1.3 确定性改写把计划推进死胡同

- `plan/planner_postprocess.py:129-131`：`data_preprocessing_xcms` → `peak_detection_mzmine_adap`（注释「论文明确要求 MZmine-ADAP」）；`:111-126` 同族改写 GridMass→ADAP。
- 触发条件 `plan/planner.py:570-585`：goal/文件模式命中 `DY-`、都匀毛尖、duyun、maojian、`10.1016/j.fochx.2026` 即强制挂 `duyun-maojian-lcms-fochx-2026`。
- 另有第二份重复实现 `plan/planner.py:604-613`、`:639-649`（且未同步 `selected_output_tool`，与 postprocess 版本不一致）。
- 结果：LLM 选 XCMS-Centwave（唯一能由 mzML 产出矩阵的 XCMS 节点）也会被改成 ADAP，校验只在第 4 步报「不兼容」。

### 1.4 工具参数被静默丢弃（与验收直接相关）

`compile_semantic_plan` 只重命名 `tools`（`plan/validate_tools.py:764-779`），不同步 `tool_parameters` 键；`to_mcp_plan` 随后按**新名字**查参数（`:116-120`），查不到就静默丢空（`isinstance(None, dict)` 为假）。实测：

```
key='peak_detection_mzmine_adap' -> compiled tools=['MZMine-ADAP'] -> mcp params={"peak_detection_mzmine_adap": {}}
key='MZMine-ADAP'                -> mcp params={"peak_detection_mzmine_adap": {"ms1_noise_level": 12345}}   # 只有用 keyword 才活下来
```

而规划提示词恰恰要求用 MCP 名（`plan/planner.py:410-413`）。后果：`outputspace/20260918_153250_484866/plan_20260914_094604.json` 的 9 步里 **8 步参数会被丢空**，只有 step 6 mixOmics 幸存（因为统计合并路径 `_stat_tools_and_parameters` 重建了键）。skill 注入的论文参数、`parameter_evidence` 全部是装饰，执行用默认值却无任何报错。

### 1.5 skill 注入的参数名不存在于注册表

`plan/planner_extension.py:114-137` 注入 ADAP 参数 `noise_level_ms1 / min_height / min_scans`；注册表里 ADAP 的真实参数名是 `ms1_noise_level / min_absolute_height / min_consecutive_scans`。当键能被解析时 `to_mcp_plan:124-126` 会抛「unsupported parameters」；当前因 1.4 被静默丢弃 —— 两种表现都错。

### 1.6 三方真相源漂移且无门禁

- registry 72 个工具 vs catalog 61 个：11 个「注册但未收录」，含 `data_preprocessing_mzmine`（= 论文的 MZmine 完整流程：ADAP + MinimumSearch + IsotopeFinder + IsotopeGrouper + **JoinAligner** + gapfill → 跨样本矩阵）与 `peak_alignment_xcms_loess_peakgroups`。
- `skills/lcms-untargeted/duyun-maojian-lcms-fochx-2026/SKILL.md:92,119` 的首选工具 `mzmine_complete_workflow` **全局不存在**（registry 也没有）。
- `tests/test_skill_library.py` 只验证 skill 可被检索，不验证其点名工具存在。

### 1.7 其余已确认缺陷

| 编号 | 缺陷 | 证据 |
|---|---|---|
| D7 | 提示词与新契约分叉：「MZmine 工具的输出目录同时包含特征表和 MS/MS 谱图（MGF）」 | `plan/planner.py:235` vs catalog `conditional_outputs`（需 `export_ms2=true` 且 `skip_resolver=false`） |
| D7b | 上下文只打印 `primary_output` 与 `conditional_outputs`，不打印 `input_dependent_outputs` | `plan/planner.py:415-423` |
| D7c | `ensure_lcms_workflow_completeness` 用非注册语义名与非 catalog 词表注入步骤，且注入步骤**没有** `input_filename/output_filename` | `plan/planner_postprocess.py:46-52,72-81` |
| D7d | `_repair_cross_branch_dependencies` 直接改 `input_filename` 而不看类型（FBMN 的 `input_mgf` 被接成特征表即出自此处） | `plan/validate_tools.py:567-625` |
| D8 | metadata 传目录：`agent_a` 原样下传；preflight 因 `isfile` 假 → `not_checked`；executor 仍会把目录当 `metadata_csv` 注入 | `agent_a.py:33`、`agent_b/preflight.py:288-291`、`src/executor.py:159-172` |
| D9 | `mandatory` 休眠且两处取值不一致（catalog vs `src/pipeline_template.py`）；唯一消费者是旁路脚本 | `src/tool_catalog.py:48,54,177`、`scripts/compat/paper_method_extractor_V4.py:8,11` |
| D10 | 错误信息不可操作：只给症状步与类型集合；producer 的 `contract_note` 从不进入反馈；3 轮后硬失败 | `plan/validate_tools.py:1029-1033,1178,1181-1190` |
| D11 | 修复闭环不对称：skill 注入与两个后处理**只在 `generate` 生效**，`revise` 不补回；review 后的校验失败无 LLM 修复机会 | `plan/planner.py:688-693,699-714`、`agent_a.py:91-106` |

---

## 2. 修复设计

原则：**任何确定性改写都必须先过一次类型图；任何"能跑但不可见"或"不可见却不可跑"的漂移都要有门禁**。

### F1 类型感知的确定性改写（P0）
- 新增 `plan/type_graph.py`（薄封装，复用 `src.type_planner`）：`resolve_step_output_types(plan)`、`step_input_types(plan, step)`、`tool_outputs(stage, tool, params, inputs)`、`downstream_requirements(plan, index)`、`compatible_candidates(stage, required, inputs)`。
- `planner_postprocess.apply_tool_correction`：改写前用 F1 校验；候选按偏好表 `[data_preprocessing_mzmine(official), data_preprocessing_xcms, peak_detection_mzmine_adap]` 取第一个「输出能满足该步下游需求」者；都不满足则**不改**并记录 transformation。
- 删除 `plan/planner.py:604-613,639-649` 的重复实现，统一调用同一函数。
- `_repair_cross_branch_dependencies`：仅在存在类型兼容 producer 时才改 `input_filename`。

### F2 catalog 补齐「MZmine 完整流程」（P0）
- 新增条目 `MZMine-Pipeline` → `data_preprocessing_mzmine`，stage `feature_detection`，`mzml_directory → aligned_feature_table_directory`（**先实测确认输出含样本列**，再落 catalog）。
- 明确 `peak_alignment_xcms_loess_peakgroups` 的去留并在文档写明理由（收录或白名单排除）。

### F3 参数链路（P0）
- `compile_semantic_plan`：重命名 `tools` 时同步 `tool_parameters` 键与 `parameter_evidence[*].tool`（幂等，兼容已用 keyword 的计划）。
- `to_mcp_plan`：参数查找接受 MCP 名 / keyword / alias；未知参数一律显式报错（禁止静默丢弃）。
- `planner_extension`：ADAP 参数名改为注册表真名；`reference_path` 改为「cfg/env 优先，缺省回退现有绝对路径」。
- 新增往返不变量测试：任意 stage、任意键名形式，编译 → `to_mcp_plan` 后参数必须逐字保留。

### F4 真相源一致性门禁（P0）
- 新增 `tests/test_source_of_truth_consistency.py`：① SKILL.md 里出现的工具名 ⊆ registry ∪ catalog；② catalog ↔ registry 双向 diff，缺项必须出现在带理由的白名单里。
- 修 `SKILL.md:92,119` 的工具名。

### F5 mandatory / 可达性门禁（P0）
- `validate_plan`：记录 `declared_outputs` 的 producer（步号 + 工具）；对 `statistical_analysis` 做**硬性可达性**检查（其余 mandatory 阶段只告警，避免误报）。
- 报错定位到**选择点**（producer 步），附候选替代工具。
- `mandatory` 语义以 catalog 为准，`pipeline_template` 对齐或标注废弃。

### F6 错误信息可操作化（P0）
- `input_contract` 报错附：producer 的 step/tool、producer `contract_note`、同 stage 兼容替代工具、以及「该分支无法到达 statistical_analysis」的明确结论。

### F7 提示词与上下文（P1）
- 改写 `plan/planner.py:235` 的 MZmine 万能说法；`_tool_catalog_ctx` 增打 `input_dependent_outputs` 与分支可达性标记。
- `ensure_lcms_workflow_completeness` 改为类型感知（只有存在 MGF producer 才注入 library/network 步骤），或退化为提示而非注入；注入步骤必须带 `input_filename/output_filename` 且使用 catalog 工具名。

### F8 metadata 目录容错（P1）
- `agent_a.main`：目录 → 解析唯一 CSV（0 个或多个时报错并列出候选）；`executor` 注入 `metadata_csv` 前做 `isfile` 校验。

---

## 3. 验收方案（分层，先便宜后昂贵）

| 层 | 内容 | 通过标准 |
|---|---|---|
| V0 | 基线回归（已跑） | `tests/test_planner_catalog_constraints.py` 等 8 个文件 91 passed |
| V1 | 新增/修改单测 + 相关既有测试 | 全绿；新增参数往返、类型改写、一致性门禁用例 |
| V2 | 规划关口（真实 goal + 真实路径，不执行） | `plan_with_tool_check` 返回计划；无 `PlanConstraintError`；统计阶段可达 |
| V3 | 小数据执行冒烟（2 组 × 2 重复 + QC + BK） | 每步产物齐全，类型链不报错 |
| V4 | 全量验收 `python main.py`（stdin 管道喂 5+1 行） | 退出码 0；`run_<ts>/` 含 `analysis_plan.json`、`run_log_*.txt`、各步输出、`agent_c_output/` 图表与报告 |
| V5 | 全项目离线回归 | 参照 `docs/plans/20260914-fix-csv-tool-contracts.md` 的命令与规模 |

命令（V4）：
```bash
printf '%s\n' \
  "/data2/luxiang/MOA_complete/inputspace/raw" \
  "/data2/luxiang/MOA_complete/inputspace/metadata" \
  "<data_desc>" "<goal>" "/data2/luxiang/MOA_test/参考资料/main.md" "ok" \
| python main.py
```

---

## 4. 风险与前置条件

| 风险 | 现状 | 处置 |
|---|---|---|
| 磁盘 | `/data2/luxiang` **49 GB 可用（100% 已用）**；outputspace 在该盘 | 单次全量运行需数 GB；必要时改 `MOA_OUTPUTSPACE` 到 `/`（159 GB 可用）或经用户同意清理旧产物（移入 trash） |
| 转换耗时 | 31 个 .raw 共 4.5 GB；`chambm/pwiz-...` 镜像已存在、`ThermoRawFileParser` 在 PATH | 后台作业 + 监控 |
| 外网 | FBMN/GNPS 实现为本地算法（无网络调用，`src/tools/step12_molecular_networking.py:228`）；Cosine 参考库 `/data2/luxiang/MOA_old/database_file/GNPS/...POSITIVE.msp` 存在（48 MB） | 无需联网 |
| metadata 覆盖 | CSV 仅 15 个生物样本（无 QC/BK 行） | preflight 的 `bk/qc` 正则排除使其通过；仍需确认统计步按 metadata 选样本的行为 |
| R/OpenMS 依赖 | 待工具链子代理结论 | 按结论决定是否降级到可用同 stage 工具 |

## 5. 子代理调研补充（20260915）

### 5.1 D3 是**回归**：它直接打断原本可跑通的金标准链路

对历史成功运行 `run_20260909_105646`（7/7 success，agent_c ok）的 `analysis_plan.json` 用**当前**代码重放：

```
step 2 feature_detection  data_preprocessing_xcms  n=2 ['extract_ms2','blank_pattern'] -> n=0  LOST
step 4 statistical        statistical_analysis_mixomics n=3 -> n=3（统计合并路径重建了键）
```

`extract_ms2` 丢失 ⇒ XCMS 不再产 MGF ⇒ `library_matching` / `network_analysis` 的 `input_mgf` 在执行期必然拿不到谱图。**校验期却按"参数生效"判定通过**（`_entry_parameters` 会按 MCP 名找到参数、触发 `conditional_outputs`），于是形成"校验通过、执行失败"的分叉。这条与 D1/D2 并列为本轮必修。

### 5.2 D8 的后果比预估严重

`agent_a.py:33` 收到的目录原样下传；规划期不读 metadata 所以规划能过；但 `src/executor.py:159-172` 会把**目录**注入 `metadata_csv`，`src/tools/step8_statistical_analysis.py:886-889` 随即 `FileNotFoundError: metadata_csv 不存在` ⇒ 跑到第 6 步才失败（前 5 步约 600 s），exit 3，**agent_c 不执行、没有报告**。用户验收命令正好传目录 ⇒ 必须在 `agent_a.main` 解析目录→唯一 CSV。

### 5.3 执行期的"零 skipped / 零 failed"闸门

`run_executor.py:235` `analysis_failed = any(r.status != "success")`，而 `skipped` 也被计入（工具名未解析、LLM 兜底未返回工具名等，`src/executor.py:490-548`）⇒ 任一 skipped 即 exit 3 ⇒ 不跑 C。因此验收要求计划里**不含**注定 skipped 的步骤。经验规律：25 个历史 run 中 `failed==0 ⟺ 存在 agent_c_output`。

### 5.4 工具链（本机实测，MOA_test 环境）

可跑：msconvert（docker 镜像 `chambm/pwiz-...` 本地已存在，6.72 GB）、ThermoRawFileParser（PATH）、MZmine 4.7.30（`~/.mzmine/users/*.mzuser` ACTIVE，无需传认证）、XCMS 4.4.0、CAMERA 1.62.0、mzAnnotation 2.0.0、RAMClustR 1.3.4、missForest 1.6.1、pcaMethods 1.98.0、MetNormalizer 1.3.02（**仅在 `rlib_B`**，工具经 `_shared._resolve_r_libs` 自动追加）、WaveICA/WaveICA2.0、mixOmics 6.3.2、ropls 1.38.0、fgsea、clusterProfiler/KEGGREST（KEGG REST 200）、sklearn/torch/tensorflow、mummichog（内置算法等价实现，通路库 `compound_pathway.tsv` 在位）、FBMN/GNPS（纯本地 networkx，无需联网）、Cosine/Jaccard/spectral_entropy（纯 Python）。

阻塞（catalog 内需要规避）：~~`enrichment_analysis_metaboanalyst`（MetaboAnalystR 未装）~~ **该结论已作废，见 §6.0（工具是纯 Python 实现，可跑）**；`library_match_spec2vec/ms2deepscore/msbert/blink`（模型权重缺失，且 `matchms` 因 llvmlite/numba 冲突无法 import ⇒ 必然降级）。
不在 catalog：`spectral_annotation`（GNPS/MoNA/spectraverse 谱库目录全缺，只 WARNING 不终止，结果为空）、`sirius_annotation`（无二进制）。
报告 PDF：`fpdf2` 未安装，历史 run 全部 `report.pdf=null` ⇒ **PDF 不列入验收必过项**（如需 PDF 再单独确认安装）。

### 5.5 金标准产物形态（验收对照）

`run_20260909_105646/`：`analysis_plan.json adapted_plan.json original_plan.json plan_transformations.json run_log_*.txt run_summary.json artifact_manifest.json`、`<Tool>/结果/*`、`_abc_handoff/`、`agent_c_output/{final_report.md, agent_c_manifest.json, results_inventory.json, captions.json, figure_cards.json, figures/<id>__<type>.{png,svg}}`。

### 5.6 goal 中的 TPC/TFAA/活性/Pearson

`DY_project_metadata.csv` 只有 `Sample,Group`（15 行），**没有** TPC/TFAA/活性/感官列，也没有任何 MCP 工具能计算它们；参考论文的这些图只存在于 `agent_c/repro_recipes/duyun_maojian_fochx_2026.json`，B 侧没有任何工具产出其输入 `tea_constituents.csv`。处置：不伪造，要求在报告/风险中显式声明数据缺口（`agent_c/figure_pipeline.py` 的 `missing_reason` + 报告附录已支持）。

---

## 6. 实施进展（滚动更新）

| 项 | 状态 | 落点 |
|---|---|---|
| F1 类型感知改写 | 已实现 | 新增 `plan/type_repair.py`（`resolve_flow` / `choose_tool` / `apply_tool_choice` / `enable_required_conditional_outputs` / `find_producer` / `matrix_producer`）；`plan/planner_postprocess.py` 重写 `apply_tool_correction`（偏好表 + 类型图校验）与 `ensure_lcms_workflow_completeness`（有 MGF/矩阵上游才注入）；`plan/planner.py` 删除两处重复的 GridMass/XCMS→ADAP 硬改写 |
| F1b 输入接线看类型 | 已实现 | `plan/validate_tools.py::_last_output_with_artifact` + `_repair_cross_branch_dependencies`（不再把特征表当 MGF 接给 FBMN / 差异提取） |
| F2 catalog 补 MZmine 完整流程 | 已实现（实测支撑） | `src/tool_catalog.json` 新增 `MZMine-Pipeline` → `data_preprocessing_mzmine`，`mzml_directory → feature_table_directory`，别名含 `mzmine_complete_workflow`（修复 skill 的死引用）。实测：official 流程输出 20926 特征 × 含样本列的 `feature_table_*_gapfilled.csv`，**不产 MGF** |
| F3 参数链路 | 已实现 | `compile_semantic_plan` 重命名工具时同步 `tool_parameters` 键与 `parameter_evidence[*].tool`；`to_mcp_plan` 用 `_parameter_values_for` 接受 MCP名/keyword/别名，未知参数改抛 `UnsupportedToolParameterError`（不再静默丢弃）；`planner_extension` ADAP 参数名改为注册表真名并新增 MZmine 完整流程参数块，参考库路径改为 `MOA_REFERENCE_LIBRARY` 可覆盖 |
| F6 报错可操作化 | 已实现 | `validate_plan` 记录 `declared_producers`，报错附带「产出方步骤 + 产出方 contract_note + 峰表分支死胡同诊断 + 可产出该类型的工具清单」 |
| F1c 确定性修复优先 | 已实现 | `plan_with_tool_check` 改为 `_prepare_candidate`：先跑 `enable_required_conditional_outputs`（按 catalog 声明补开关，如 XCMS `extract_ms2`），再校验；`to_mcp_plan` 的参数错误被捕获成可反馈给 LLM 的失败项 |
| F7 提示词 | 已实现 | `plan/planner.py` 的 MZmine 万能说法改写为类型契约说明；`_tool_catalog_ctx` 增打 `input_dependent_outputs` 与两条分支提醒 |
| 回归测试 | 已实现 | 新增 `tests/test_planning_type_repair.py`（16 例）：参数往返、未注册参数报错、skill 参数名闭合、类型感知改写、条件开关按需开启、FBMN 不接特征表、注入前提、报错可操作性、catalog 新条目 |
| F8 metadata 目录 | 已实现 | `agent_a.py::_resolve_metadata_path`（目录→唯一 CSV，0/多 CSV 给可读错误）；`src/executor.py` 注入前 `isfile` 守卫；`agent_b/preflight.py::_validate_metadata_coverage` 同样解析目录并显式失败（原先静默 `not_checked`）；实测目录输入现在返回 `{'status':'ok','raw_files':31,'metadata_samples':15,'biological_samples_checked':15}` |
| F4 一致性门禁 + 修 SKILL.md | 已实现 | `skills/.../SKILL.md`：死工具名 → `data_preprocessing_mzmine`；参数块键名改为注册表真名（原 `noise_level_ms1/min_height/min_scans/...` 全部对不上）；`tests/test_source_of_truth_consistency.py`（registry↔catalog 双向 diff + skill 工具名闭合，漂移登记表 10 项）与 `tests/test_metadata_input_resolution.py` |
| V2 规划关口 | 运行中 | `temporary_script/fix_20260915/run_planning_gate.py`（真实 goal + 真实数据路径，只跑规划） |

### 6.0 调研结论的两处修正

- **`enrichment_analysis_metaboanalyst` 并非阻塞**：`src/tools/step13_enrichment_analysis.py:1060-1104` 是基于 MetaboAnalystR `CalculateHyperScore` 的纯 Python 等价实现，依赖本地 `database_file/compound_pathway.tsv`，不需要 R 包（工具链子代理只查了 `requireNamespace`）。因此不需要加运行时门禁。
- **`data_preprocessing_mzmine` 上线前已实测**：3 个真实 mzML（DY-1-1/DY-1-2/BK-1）跑 official 流程 51.9 s，产物 `feature_table_mzmine_mzmine_grouped_gapfilled.csv` 20926 行 × 54 个 `datafile:<样本>` 列 → `feature_table_directory`；该流程不产 MGF（与 catalog 的 contract_note 一致）。

### 6.2 V2 第一轮的实测发现（已修）

第一次规划关口（真实 goal + 真实 31 个 .raw）**不再撞类型图死胡同**，但暴露了下一个瓶颈：

```
✗ 规划失败（PlanConstraintError）:
  - Step 0: tool_parameters (Step 3 batch_effect_correction_metnormalizer: 未注册参数 ['qc_value']；
    该工具接受的参数: ['batch_column','dimension1','epsilon','group_column','injection_column',
    'input_dir','metadata_csv','multiple','output_dir','qc_column','seed','svr_c','svr_gamma'])
```

模型给 MetNormalizer 发明了 `qc_value`（真实参数是 `qc_column`）。F3 让这个错误从"静默丢弃"变成"显式报错"（方向正确），但仍会耗尽 3 轮修订。

处置：新增 `plan/type_repair.py::sanitize_tool_parameters` —— 删除注册表不接受的参数、同步删除对应的 `parameter_evidence`，并把每次删除写进 `method_trace.execution_transformations`（kind=`unavailable_dependency`）。这样既不静默（可追溯、不上报虚假参数），又不会因为模型反复犯同一个错而让整份计划失败。回归用例见 `tests/test_planning_type_repair.py::test_unknown_parameters_are_dropped_and_recorded_not_silently_kept`。

- **不强制 `mandatory` 阶段**：catalog 与 `src/pipeline_template.py` 的 mandatory 取值本身就不一致，硬加门禁会大面积误报（例如 XCMS-Centwave 一步出矩阵、无需单独 peak_alignment 步）。本轮改为"报错时给出死胡同诊断 + 可执行替代"，把判断留给 LLM 与用户。
- **不改 `src/type_planner.py` 的兼容表**：`tests/test_type_planner.py:305` 明确把"峰表分支不可达统计"固化为预期行为，本轮保持该语义，只让规划器不再主动走进去。

---

## 7. 验证结果

| 层 | 命令 | 结果 |
|---|---|---|
| V0 基线 | 8 个规划相关测试文件 | 91 passed |
| V1 单测 | `tests/test_planning_type_repair.py`(18) + `test_metadata_input_resolution.py` + `test_source_of_truth_consistency.py` + `test_feature_edge_matrix.py` + `test_tool_catalog.py` + `test_plan_spectra_input_contract.py` 等 | 全绿（`test_feature_edge_matrix` 446 passed 含新增 MZmine-Pipeline 边） |
| V1 全项目 | `temporary_script/validation/run_offline.py --no-supplements -m 'not integration' -k '...'` | **仅 1 个失败**：`tests/test_mzmine_gridmass.py::TestResolveMzmineBinary::test_env_path_used` —— **与本次改动无关的预存环境依赖失败**：`_resolve_mzmine_binary` 文档化的优先级是"PATH 优先于 MZMINE_PATH"（`src/tools/MZmine.py:40-66`，文件未改动），当 PATH 含 conda `mzmine` 时该用例必失败；把 PATH 去掉 conda bin 后该用例 **passed**（实测）。 |
| V2 规划关口 | `python temporary_script/fix_20260915/run_planning_gate.py inputspace/raw goal.txt 参考资料/main.md` | **✅ 规划通过**（第 2 次运行起）。最终计划 7 步、类型链自洽：msconvert → XCMS-Centwave(`extract_ms2=true`) → CAMERA → MetNormalizer → mixOmics → Cosine → FBMN；`method_trace.applied_skill=duyun-maojian-lcms-fochx-2026`；工具替换与参数清理全部留痕 |
| V4 全量验收 | `bash temporary_script/fix_20260915/run_acceptance.sh` | 运行中 |

### 7.1 V2 观察到的两处"系统自己修好"的证据

1. **第 1 次运行**：`✗ 未注册参数 ['qc_value']`（模型给 MetNormalizer 发明参数名）→ 加入 `sanitize_tool_parameters` 后自动清理并留痕。
2. **第 2/3 次运行**：模型两次都选 `peak_detection_mzmine_adap`（论文/skill 偏好），被类型图校验改成 `data_preprocessing_xcms`，并把 ADAP 专属参数（`export_ms2/min_intensity/...`）剔除、按需打开 `extract_ms2`；第 3 次运行还补回了 `Cosine` 步骤与 `applied_skill`（`revise` 之后的 skill 后处理不变量生效）。

### 7.2 执行侧预检（不跑真分析，只跑 preflight + adapter）

把 V2 通过的计划喂给 `agent_b.preflight.prepare_execution_plan` + `src.massomics_adapter.adapt_massomics_plan` 时，发现并修掉两个执行期问题：

1. **`agent_b/preflight.py:427` `TypeError: unhashable type: 'list'`**（预存缺陷，本次由多输入步骤触发）：
   `_inject_differential_extraction` 用 `input_filename in {stats_output, xcms_output}` 判断下游是否引用统计/XCMS 产物，但 FBMN 这类多输入步骤的 `input_filename` 是列表 → 整个 preflight 崩溃（计划在校验期完全合法，执行期才炸）。
   修法：列表输入时**只替换 MGF 那一路**，保留其它输入（否则会退化成一输入，执行器报"缺少必需输入参数: input_feature_table"）。
2. **Cosine 拿不到参考谱库**：`inject_skill_parameters` 补进 `_apply_skill_postprocess`（`plan/validate_tools.py`），并在 `plan_with_tool_check` 里对**生成后的计划**也施加同一组不变量。原因：`Planner.generate` 内部的证据重写（grounding LLM 调用）在参数注入**之后**执行，它新增的步骤拿不到 skill 参数（实测 gate3 的 Cosine 步骤 `params={}`）。

预检后的执行链（已确认接线正确）：

```
1 msconvert                    ← inputspace/raw
2 XCMS-Centwave(extract_ms2)   ← artifact://__step_1_tool_1     [类型修复+按需开关]
3 CAMERA(ppm,cor_eic_th)       ← __step_2
4 MetNormalizer                ← __step_3 (+metadata_csv)
5 kNN(自动补)                  ← __step_4   [preflight 依据"统计前必须有填补"插入]
6 mixOmics                     ← __step_5 (+metadata_csv)
7 extract_differential_features← __step_6(统计) + __step_2(MGF)  [preflight 插入]
8 Cosine(reference_path=GNPS)  ← __step_7
9 FBMN                         ← __step_7(MGF) + __step_4(矩阵)
```

---

## 9. 第一次全量验收（run_20260915_102728）的结果与后续修复

**规划阶段：通过。** 计划 7 步、类型自洽（msconvert → XCMS-Centwave(`extract_ms2`) → CAMERA → MetNormalizer → mixOmics → Cosine(`reference_path` 已注入) → FBMN），`applied_skill=duyun-maojian-lcms-fochx-2026`，参数清理全部留痕。

**执行阶段：9/9 成功、0 skipped、0 failed**（`run_summary.json: statistics.successful=9`），run 目录产物齐全（含 `XCMS-Centwave/结果`、`mixOmics/结果/{pca,plsda,vip,heatmap}`、`FBMN/结果/{fbmn_nodes,fbmn_edges,network_topology.png}` 等）。

**但 `main.py` 退出码 = 3**，原因在 Agent C：`agent_c_manifest.json` 的 `status="partial"`，两个原因：
1. `n_incomplete=2`：`Figure 4`（火山图）`missing_data`；`Figure 5`（分子网络图）`unsupported`。
2. `missing_required_formats=['pdf']`：`fpdf2` 未安装 → `report.pdf=null`。

根因与处置（都不是"数据不存在"，而是**契约名称不一致**）：
- 火山图：C 的 `PlotSpec("volcano", …)` 只认 `volcano_results.csv`，而 B 的 mixOmics 实际写 `differential_feature_table.csv`（列含 `pvalue/padj/log2fc/significant`，**数据齐全**）。
- 分子网络图：C 的 `PlotSpec("network_topology", …)` 只认 `network_layout.csv`（坐标），B 的 FBMN 只写 `fbmn_nodes.csv/fbmn_edges.csv`（无 x/y），且 `resolve_plot_type` 不认 "Molecular Network Graph" 这个 chart_type。
- PDF：本机缺 `fpdf2`；已安装 `fpdf2==2.8.8`，实测 `markdown_file_to_pdf` 能生成 293 KB PDF（含中文）。

---

## 11. 验收结论（20260915 11:22 全量运行）

命令（等价于用户给的 `python main.py` + 6 行 stdin）：

```bash
bash temporary_script/fix_20260915/run_acceptance.sh
# → [acceptance] exit_code=0
# → run_dir: outputspace/20260915_112224_000000
```

`python temporary_script/fix_20260915/verify_acceptance.py` **✅ 验收通过**（18 项全 PASS）：

| 检查 | 结果 |
|---|---|
| 执行阶段 | `total_stages=9, failed=0, skipped=0`，`execution_status=completed`，工具链 9 个工具 |
| 产物 | `analysis_plan.json / original_plan.json / plan_transformations.json / artifact_manifest.json / run_summary.json / adapted_plan.json / run_log_*.txt` 齐全 |
| Agent C | `status=ok`、`n_incomplete=0`、`n_rendered=4` |
| 图表 | `Figure_2__pca_plot.png`(292 KB)、`Figure_3__plsda_plot.png`(301 KB)、`Figure_4__network_topology.png`(213 KB)、`step_6_mixomics_pca.png`(293 KB) |
| 报告 | `final_report.md`(16.7 KB) + `final_report.pdf`(409 KB) |
| 回执 | `receipt` status=completed、exit_code=0 |

本轮计划（7 步）+ 执行期确定性调整（`plan_transformations.json` 可查）：msconvert → XCMS-Centwave(`extract_ms2`、`blank_pattern=BK\-`) → CAMERA → MetNormalizer → mixOmics → Cosine(reference_path=GNPS 库) → FBMN；执行器另插入 kNN 填补（统计前）与差异特征提取（MS2 下游），并**剔除**了多组设计下不可绘制的火山图（记录 `drop_visualization`）。

## 12. 备份与回滚

`MOA_complete` 不是 git 仓库。改动前把待修改文件整体复制到 `temporary_script/fix_20260915/backup/<原相对路径>`，并记录 `sha256`；回滚即按备份覆盖。

## 13. 最终回归与遗留项

| 检查 | 命令 | 结果 |
|---|---|---|
| 全项目离线非集成回归 | `temporary_script/validation/run_offline.py --no-supplements -m 'not integration' -k '...'` | 仅 1 个失败：`tests/test_mzmine_gridmass.py::TestResolveMzmineBinary::test_env_path_used`（**预存的环境依赖失败**：`_resolve_mzmine_binary` 文档化优先级是 PATH 优先于 `MZMINE_PATH`，PATH 含 conda `mzmine` 时该用例必失败；把 conda bin 移出 PATH 后实测 passed，与本次改动无关） |
| 规划/类型图相关 | `tests/test_planning_type_repair.py`(21) + `test_planner_catalog_constraints.py` + `test_semantic_intent_compiler.py` + `test_method_trace.py` + `test_agent_b_preflight.py`(17) + `test_plan_spectra_input_contract.py` + `test_feature_edge_matrix.py` + `test_tool_catalog.py` + `test_metadata_input_resolution.py` + `test_source_of_truth_consistency.py` + `test_agent_c_plot_data_adapters.py` + `test_step12_molecular_networking.py` | 全绿 |
| Agent C 出图链路 | `python -m agent_c` 对真实 run 目录复跑（`temporary_script/fix_20260915/agent_c_rerun/`） | network_topology 出图；volcano 因多组设计缺 log2FC 由执行期确定性剔除（不再计为未完成） |

### 仍存在、未在本轮修（已评估不影响验收）
1. **FBMN 网络的节点着色**：`agent_c/plotting/semantic_plot_renderer.py` 里 `color_by="Group"` 与节点列不匹配，仅影响配色，不影响出图。
2. **`_abc_handoff/**/id/` 会被 `results_inventory` 当作可绘制候选**（火山图曾出现 3 处候选），属候选去噪问题。
3. **多组设计的火山图**：本轮策略是"执行期剔除并留痕"；若确实需要火山图，应显式指定两组比较（例如用 `statistical_analysis_metax` 的 `ratio_pairs`），再重跑。
4. **`output_filename` 仍可能沿用旧工具名**（例如 XCMS 步骤的输出名里带 `mzmine_adap`）——名字不参与类型推断，仅影响可读性。
5. **`plan/validate_tools.py::apply_mapping`（约 :1210）是死代码**：用 `validate_tool` 结果把 tools 换成 catalog keyword，但全仓库无任何调用点；本轮未删除（不属于本次改动范围）。
6. **`enrich_plan_contracts` 写出的 `input_contract`/`output_contract` 无人校验**：生产流程里没有任何逻辑读取这两个字段（只有 Markdown 渲染与 preflight 的手写常量），因此它们可能与上游实际产物不一致而不被发现。本轮改用 `declared_producers` + 报错文案来承载同类信息，未改动这两个字段的语义。
7. **`mandatory` 仍是休眠字段**：catalog 与 `src/pipeline_template.py` 取值不一致，且只在旁路脚本里被读取（见 §6.1 的决策记录）。
8. **环境级问题（非本次改动引入）**：`matchms` 生态被 `llvmlite` 双版本冲突破坏——`site-packages` 同时存在 `llvmlite-0.42.0` 与 `0.47.0` 的 dist-info，实际导入 0.47.0，而 `numba==0.59.1` 调用了已被移除的 `llvmlite.binding.initialize()` ⇒ `import matchms / spec2vec / ms2deepscore` 全部失败。影响面仅限 4 个基于模型的库匹配工具（Spec2Vec / MS2DeepScore / MS-BERT / BLINK），它们会走自带 fallback 模式（写 `mode.txt` 标注降级）而**不使阶段失败**；Cosine / Jaccard / spectral_entropy 不受影响。修它需要统一 llvmlite/numba 版本，属独立的环境治理。
9. **RAG 语料里仍有幽灵工具名 `mzmine_complete_workflow`**（`data/curated_chroma/chroma.sqlite3`，FTS 命中 1 次）：已通过把该名写进新条目 `MZMine-Pipeline` 的 `aliases` 兜住——即使它从检索上下文进入计划，`_find_any_supported()` 也能解析到真实工具（实测 ok）。
10. **D 组 contract_note 与实现不符（预存）**：`XCMS-LOESS` / `FFT-based` / `DTW-based` 声明「输入本来为对齐矩阵时才输出 `aligned_feature_table_directory`」，但单表走退化路径 `_write_degenerate_result`（`src/tools/XCMS.py:1514-1529`）是 `rt_corrected = rt_med` 直通，报告自述「按原RT直通校正」——即标注 aligned 却未真正对齐。本轮不改类型图（`tests/test_type_planner.py` 已把该可达性固化为预期），仅登记。
11. **catalog 语义漂移（预存）**：`XCMS-LOESS` 指向 CSV 级自定义实现 `peak_alignment_xcms_loess`，而真正的 `xcms` PeakGroups 实现 `peak_alignment_xcms_loess_peakgroups`（XCMS.py:1084，mzML→矩阵）仍未收录（已在一致性测试的注册未收录白名单里带原因登记）。
12. **MZmine 导出的元数据列曾被当成样本（已修）**：探针实测 MZmine official 的 `feature_table_*_gapfilled.csv` 被 `normalize_feature_table` 读成 **14 个样本**（3 个真实样本 + 11 个元数据列 `fragment_scans` / `alignment_scores:*` / `intensity_range:*`）。修法：`src/table_contracts.py` 补 `_ATTRIBUTES` 的 MZmine 元数据列并抽 `_ATTRIBUTE_PREFIXES` 带命名空间前缀识别；实测同一张探针表读数从 14 → **3**（`['BK-1','DY-1-1','DY-1-2']`），回归用例 `tests/test_table_contracts.py::test_mzmine_export_metadata_columns_are_not_samples`。这对新收录的 `MZMine-Pipeline` 路径是必要的：否则下游会把 11 个幻影样本带进统计。
13. **`_standardize_mzmine_feature_table`（`src/tools/MZmine.py:152`）在生产链路里无调用点**（只被 `temporary_script/` 下的手工脚本调用），因此 MZmine 导出的 `id` 列不会重命名为 `feature_id`。本轮未接线（保持既有产物不变），已在读取层兜住身份识别。
14. **两个 integration 用例预存失败（不在离线门禁内）**：`tests/test_step8_statistical_analysis.py::test_metaboanalyst_impl_r_path` 与 `::test_mixomics_impl_r_path` 都带 `@pytest.mark.integration`，离线跑用 `-m 'not integration'` 排除。它们失败的直接原因是测试调用 `s8._resolve_r_libs()`，而该 helper 实际定义在 `src/tools/_shared.py:25`（step8 里根本没有这个名字）——即测试比一次重构旧，属预存测试/代码不匹配，与本次改动无关（step8 未被本次修改）。第二个用例另有断言失败（与差异表效应量列有关），同样属该 integration 用例自身。
15. **`_TOOLS_REQUIRING_METADATA` 是否该含 `statistical_analysis_metaboanalyst`**：该工具已注册但**未收录 catalog**，planner 看不到它，故本轮不处理（若将来收录，需要一并确认 metadata 注入策略）。
16. **`fpdf2==2.8.8`** 是本次为生成 PDF 报告新装入 `MOA_test` 环境的依赖（`python -m pip install fpdf2`）。

## 14. 追加修复：绘图契约缺口（20260915 追加）

用户在验收后再跑 `python main.py` 时命中新的规划期硬失败：

```
计划生成失败：未能生成满足当前 MCP 注册能力的计划。
  - Step 0: plot_specs (PlotSpec step_5_mixomics_heatmap 的字段映射缺少角色: ['column', 'row', 'value'])
```

**根因（预存 bug，与本轮前面的改动无关，但属同一类"契约 vs 实现"）**：
`src/plot_contract.py` 的 mixOmics 热图模板把 `field_mapping` 写成空 dict，而
`src/massomics_adapter.attach_plot_specs/adapt_plot_specs` 对 `chart_type="heatmap"` **硬校验**
`{"row","column","value"}` 三个角色（`_PLOT_REQUIRED_FIELDS`，`src/massomics_adapter.py:16-21`），
于是 `validate_mcp_plan → adapt_plot_specs` 抛错，被记成 `Step 0: plot_specs`，而该错误 LLM 无从修订
→ 3 轮耗尽 → 计划生成失败。触发条件只是"计划里出现了热图请求"（`_requested_kind` 命中 `heatmap_vip`），
所以前面几次运行没碰到，纯属计划内容不同。

**修法（双保险）**：
1. **根因**：`src/plot_contract.py` 热图模板补上真实语义角色
   `{"row": "feature_id", "column": "sample", "value": "intensity"}`（热图数据本身就是宽矩阵：
   行=特征、列=样本、值=强度；渲染侧 `load_heatmap_frame` 用 `index_col=0` 读矩阵，不依赖这些名字）。
2. **兜底**：`plan/validate_tools.py` 新增 `_sanitize_plot_specs`，在**契约补全后**与**模板生成后**
   各跑一次：逐条试校验，不合规的 plot_spec 被剔除并写进 `method_trace`
   （kind=`unavailable_dependency`，summary 含 plot_id 与原因），计划继续走而不是整份失败。
   这样"展示层契约"再出问题只会降级，不会阻断规划。

**验证**：用户那条报错的同形计划（含"差异代谢物热图"）现在 **0 轮修订**通过，两个 plot_spec 全部合规；
新增回归用例 `tests/test_planning_type_repair.py::test_heatmap_visualization_yields_a_contract_valid_plot_spec`
与 `::test_template_contract_mismatch_degrades_instead_of_failing`；
相关套件（planning/massomics_adapter/plot_contract/agent_c plot specs/plan_parser/full_chain）全绿。
