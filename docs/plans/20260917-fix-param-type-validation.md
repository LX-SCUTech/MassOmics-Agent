# 20260917 修复参数类型校验缺口（run_20260917_144141 第 5 步失败）

状态：**已完成**（20260917 16:26 连续两次全流程 e2e 通过，退出码 0）
验收目标：`python main.py` 走完 规划 → 审核 → 执行 → 生图与报告，退出码 0、无报错，
连续两次通过；且同类非法参数（integer 参数收到小数）在执行前被拦或确定性回退。

---

## 1. 已实测复现（不是推测）

### 1.1 现场

`run_20260917_144141` 第 5 步 `batch_correction:5:MetNormalizer` 失败、第 6/7/8 步
因 `逻辑产物尚未生成: __step_5_tool_1` 跳过，`MetNormalizer/` 目录不存在（`total_files: 0`）：

```
1 validation error for batch_effect_correction_metnormalizer_toolArguments
multiple
  Input should be a valid integer, got a number with a fractional part
  [type=int_from_float, input_value=1.5, input_type=float]
```

用注册表里同一个 arg model 逐字复现；`5 / 5.0 / "5" / "5.0" / True` 通过，只有小数被拒。

### 1.2 参数来源

`analysis_plan.json` step 5 的 `tool_parameters` 为
`{qc_column, group_column, svr_c: 1000, svr_gamma: 0.01, multiple: 1.5}`：

- `parameter_evidence` 只为 `qc_column`、`svr_c` 写了依据，`multiple` 无依据条目；
- 论文 skill `skills/lcms-untargeted/duyun-maojian-lcms-fochx-2026/SKILL.md`
  **没有 MetNormalizer 参数段**；工具 skill
  `skills/software-params/metnormalizer/shen-2016-metnormalizer/SKILL.md:57,75` 写的是
  论文用 top five（`multiple=5`）；
- 历史 4 次运行（`run_20260917_103544/110751/124720/130724`）该步只传
  `qc_column + group_column`，均正常。

### 1.3 四道门为何全部放行

| 层 | 位置 | 放行原因 |
|---|---|---|
| 规划 schema | `plan/schema.py:102-133` → `check_param` | 只校验 `param_domains` 登记过值域的参数，`multiple` 未登记 |
| 模板越界回退 | `src/pipeline_template.py:validate_params_against_template` | 只比 min/max（1.5 落在 1–20 内）、无类型判定 |
| 适配器 | `src/massomics_adapter.py:234` | 只校验参数**名**是否在注册表，不校验**类型** |
| 失败重试 | `src/executor.py:465` → `apply_retry_fix` | 同样依赖模板约束，无约束 → `no_fix`，不重试 |

### 1.4 覆盖面（本次实测统计）

| 指标 | 数值 |
|---|---|
| 注册表中 type=integer 的参数 | 123 |
| 被 param_domains / pipeline_template 覆盖 | 14 |
| 未覆盖（涉及 49 个工具） | 109 |
| 232 份历史计划中出现"int 参数写成小数" | 1（本次） |

同类先例已有两起，处置范式都是事后补一条值域别名：
`run_20260917_124720`（FBMN `top_k_mode='total'`）、`run_20260916_161223`（`polarity="POS"`）。
值域表只能表达"枚举 + 别名"，表达不了"整数"，靠人工登记 123 条不可持续。

---

## 2. 修复

设计要点：**判据由 MCP 注册表 schema 驱动**（`registry[tool]["params"][name]["type"]`
本就是唯一权威来源，四个消费点此前都没读它），且判定与 pydantic(lax) 行为对齐，
避免误拦本来能跑通的计划。

### 2.1 单一实现：类型判定

`plan/param_domains.py`
- `check_value_type(schema, value, *, param="")`（:376）：integer 分支严格判定
  （整数值 float、数值字符串、bool 接受；小数、None、非数值字符串、容器拒绝），
  支持 `anyOf` 联合（`float | None`）；未声明的类型不判定。
- `check_params_against_schema(schema_params, params)`（:407）：批量校验并返回全部错误。

### 2.2 P1 执行前拦截 + 自愈（改一处、两处生效）

`src/pipeline_template.py`
- `_matches_declared_type`（:288）：约束里的 `type` 判定，复用上面的单一实现。
- `validate_params_against_template`（:341）：新增 type 分支，**必须排在 min/max 之前**
  ——小数可以落在区间内，区间判定抓不到。
- `tool_overrides` 新增 `batch_effect_correction_metnormalizer.multiple`
  `{type: integer, min: 1, max: 20, default: 5}`（:266）。

生效路径：`plan_validation.validate_stage` 的 FR-2.2（执行前回退默认值）与
`executor.apply_retry_fix`（重试自愈）都调用该函数。

### 2.3 P2 直跑路径硬门（fail-fast）

`src/massomics_adapter.py`（:242）：在"未知参数名"检查旁按注册表 schema 校验类型，
抛 `ValueError`（含步骤/工具/参数/期望类型）。`run_executor.py:178` 将其转成
"方案解析失败 + 退出码 2"，不再跑到第 5 步才由 FastMCP 抛出。

### 2.4 P3 规划层确定性回退

`plan/type_repair.py:498-530`：`sanitize_tool_parameters` 增加第三段——类型不符时
回退注册表默认值（无默认值则留给 validator 报错），写入 `method_trace`
（`coerce_parameter_types`）并删除对应的 `parameter_evidence`，保证
「计划声称的参数」=「实际执行的参数」。`plan/validate_tools.py:172` 增加同判定的兜底
（触发规划修订轮次，最多 3 轮）。

### 2.5 P4 留痕

`src/executor.py:458`：成功路径的 `StageResult` 此前丢弃 `vs.warnings`，
导致"模板把非法值改回默认值"变成静默改值；现补 `warnings=list(vs.warnings)`。

### 2.6 P0 存档计划订正

`temporary_script/fix_20260917_type_gate/patch_archived_plans.py`：
删除 `svr_c`/`svr_gamma`（只有 Python 回退路径用，有 QC 时走 R 官方 `metNor` 不生效，
且 evidence 来源不实）、`multiple` 1.5 → 5，并重写 `parameter_evidence`。
只改可再次执行的 `plans/*.json`；`run_*/` 下的 `analysis_plan.json`、`adapted_plan.json`
是故障现场记录，保持原样。

（注：`/data2/luxiang/MOA_complete/outputspace` 是指向
`/data2/luxiang/MOA_resources/MOA_complete_runtime/outputspace` 的软链接，两份路径实为同一批文件。）

### 2.7 测试

- `tests/test_param_domains.py`：integer 判定的接受/拒绝边界、联合类型、批量校验，
  以及**覆盖守卫**——遍历注册表全部 integer 参数断言小数值必被拦（不靠白名单）。
- `tests/test_plan_validation.py`：`multiple=1.5` → 回退 5 且留 warning；`5.0/"5"` 不改写。
- `tests/test_planning_type_repair.py`：`coerce_parameter_types` 回退 + 删除 evidence；
  `5.0` 不被改写。
- `tests/test_massomics_adapter.py`：适配器对小数报错、对合法值放行。

---

## 3. 验证

### 3.1 单元/回归

```
python3 -m pytest tests/test_source_of_truth_consistency.py tests/test_executor.py \
  tests/test_plan_parser.py tests/test_plan_revision.py tests/test_plan_review.py \
  tests/test_planner_json.py tests/test_planner_catalog_constraints.py tests/test_method_trace.py \
  tests/test_main_repair_contracts.py tests/test_plan_validation.py tests/test_massomics_adapter.py \
  tests/test_param_domains.py tests/test_planning_type_repair.py -q
```
结果：307 passed, 1 xfailed。另有 MZmine 定向回归
（`tests/test_mzmine.py test_mzmine_dual_version.py test_mzmine_gridmass.py
test_mzmine_import_contract.py test_mzmine_field_compatibility.py`）：除 1 项既有环境失败外全部通过。
全量 `pytest`（`temporary_script/fix_20260917_type_gate/pytest_full.log`）仅剩 7 项既有环境失败，见第 5 节。

### 3.2 全流程 e2e

`python main.py`，输入见 `temporary_script/fix_20260917_type_gate/make_run_inputs.py`
（数据 `/MOA_complete/inputspace/raw` 31 个 .raw、metadata `inputspace/metadata`、
参考文档 `/data2/luxiang/MOA_test/参考资料/main.md`）；
验收脚本复用 `temporary_script/main_e2e_20260916/verify_run.py`（只读，产物写 run_dir 之外）。

| 轮次 | run_dir | 退出码 | 阶段 | 验收 |
|---|---|---|---|---|
| A | `run_20260917_155404` | 0 | 8/8 success | **passed**，120 项检查全通过 |
| B | `run_20260917_161203` | 0 | 8/8 success | **passed**，120 项检查全通过 |

证据：`temporary_script/fix_20260917_type_gate/evidence_runA.json`、`evidence_runB.json`；
控制台日志 `runA_console.log`、`runB_console.log`（均以
「规划、执行、图表与报告全流程完成。」结束）。

两轮 8 个阶段均为
msconvert → MZMine-Pipeline → CAMERA → kNN → MetNormalizer → mixOmics → FBMN → Cosine，
`errors` 全空、无 skip、无 warnings；C 段 `status=ok`、`n_incomplete=0`、markdown+pdf 齐全。

---

## 4. 过程中发现并一并修复的相关缺陷

### 4.1 MZmine 质量检测器与数据不匹配（首轮 e2e 因此失败）

首轮 e2e（`run_20260917_154008`）第 2 步失败：

```
MZmine DataPreprocessingOfficial 失败 (退出码 1)
... Confirmation: mzmine thinks you are running the profile mode mass detector on
(mostly) centroided scans. ... Continue anyway?
... Batch processing error: An error occurred while processing batch step 2.
Invalid parameter settings for module Mass detection: []
```

计划显式写了 `mass_detector: exact_mass`，而输入 mzML 是 centroid 数据
（MOA 自己的 `_mzml_has_profile_spectrum` 判定 `has_profile=False`，MZmine 也判定
"Proportion of scans estimated to be centroided: 1.0"）。该组合会被 MZmine 批处理拒绝，
且要跑满 5 分钟才暴露、下游 5 步连锁跳过。

修复（`src/tools/MZmine.py`）：
- 新增 `_coerce_mass_detector_to_data`（:674）：centroid 输入 + `Exact mass` →
  按 MZmine Auto 规则改用 `Centroid` 并打印警告；profile 输入不受影响。
- `_resolve_adap_mass_detector`（:643）与官方/全流程两个批处理 XML 构建器
  （:911、:1105 附近）统一走该函数。ADAP 路径原有的
  "profile 输入 + Centroid → 报错" 守卫保持不变。
- 回归测试：`tests/test_mzmine.py` 新增 centroid 回退与 profile 保持两组用例。

历史对照：`run_20260917_130724` 等成功运行未设置 `mass_detector`（默认 auto → Centroid），
故未触发；本轮计划恰好写了 `exact_mass`，属规划随机性暴露的既有缺陷。

---

## 5. 已知遗留（本次未改，与改动无关）

- 全量 `pytest` 有 7 项失败，全部是既有环境/数据问题，均不在本次改动路径上：
  `statsmodels` 未安装（`step7` MetaboGroupS 的 QC-RLSC，3 项）、
  `step8` R 路径与 `_resolve_r_libs` 测试漂移（2 项）、
  `test_mzmine_gridmass::test_env_path_used`（1 项）、
  文献语料 `figure_index` 缺失（1 项）。
  **风险提示**：若规划选中 `batch_effect_correction_metabogroups`，执行期会因缺
  `statsmodels` 失败；本次两轮均选 MetNormalizer（R 官方 `metNor`），未受影响。
- MZmine 质量检测器的回退只打印警告（写入 run 日志），未回写 `/MOA_complete/outputspace/plans/*.json`，
  因此存档计划里的 `mass_detector` 与实际执行值可能不一致。
- 两轮 e2e 的 C 段分别渲染 2 张图（历史成功运行 `run_20260917_130724` 为 3 张）：
  差异来自规划期生成的出图蓝图，`status=ok`、`n_incomplete=0`，无渲染失败。

