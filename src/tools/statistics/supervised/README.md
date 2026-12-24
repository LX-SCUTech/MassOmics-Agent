# statistics/supervised（03 监督方法）

本目录提供 03 阶段 **PLS-DA** 与 **OPLS-DA** 的独立方法入口。两者共用
`_adapter.py` 核验后端身份和执行证据，各自通过 R/ropls 拟合模型。

| 入口 | 方法身份 | 既有实现 | 后端 |
|---|---|---|---|
| `pls_da.run_pls_da` | PLS-DA：`ropls::opls(orthoI=0)`，多分类 one-hot Y 的多响应 PLS2 | `src.tools.statistics.supervised._ropls.run_ropls_plsda` | R/ropls |
| `opls_da.run_opls_da` | OPLS-DA：`ropls::opls(predI=1, orthoI>=1)`，仅两个分析组 | `src.tools.statistics.supervised.opls_da.run_ropls_oplsda` | R/ropls |

`_adapter.py` 只负责：读后端执行证据、写 `statistics_supervised_adapter.json`
（planned / rejected / backend_error / unverified / ok）、核对返回身份。

## 适配器职责

- 直接调用可使用尚未创建的目录或空目录。MCP 入口要求先分配空目录。已有任何文件时拒绝启动，以免使用旧日志或审计作为本次成功证据。
- 未指定 `metadata_csv` 时检查 `metadata.csv`、`sample_metadata.csv`、`group_metadata.csv` 和 `samples.csv`。只自动接受唯一候选，多份时列出候选并要求显式指定。
- 未知参数立即失败，不静默忽略；
- `parameters.contrast_id` 是可选的比较编号；适配器只把它写入审计，不传入数值后端。
  多种监督方法并用时，规划检查在同一个嵌套位置读取该编号。编号不改变实际分组；
  OPLS 的真实两组选择仍由 `comparison_groups` 声明。
- 调用后核对既有实现返回的 `backend` 与请求身份一致，并核对输出目录中的
  `ropls_plsda.log`（`exit_code=0`）与 `ropls_runtime_info.txt`（ropls 版本）。
  缺证据 → 写 `status="unverified"` 并抛 `RuntimeError`，不声明成功。

不做：不重复实现 PLS/OPLS 拟合、VIP、单变量检验、交叉验证或置换；不改变既有
入口的默认参数和输出文件名；不新建平行产物注册。

## 方法限制（不得夸大为已有能力）

- **OPLS-DA 没有折内 validation 支持。** `run_opls_da` 只接受
  `validation_scope="fixed_matrix"`、`component_selection="fixed"`，拒绝
  `preprocessing_config` / `preprocessing_input_dir` / `allow_python_fallback=True`，
  并要求显式 `use_fc_threshold`。OPLS-DA 的 `comparison_groups=["A", "B"]` 原样
  转发至既有真实后端，按原始生物组筛选样本；公开 MCP 调用时放入 `parameters`
  对象。多组默认流程先做全组 PLS-DA，再使用相同上游矩阵分别完成每个组对的
  OPLS-DA；PLS-DA 全组入口不接受 `comparison_groups`，也不添加 `model_type`。
  需要折内验证时用
  `run_pls_da(validation_scope="fold_preprocessing")`，由
  `src.tools.statistics.validation._fold_validation`（validation 独立验证作者）执行真实折内重拟合。
- 固定矩阵 R2Y/Q2/pR2Y/pQ2 是内部估计，不是独立外部验证；
  `component_selection="cv"` 的 Q2 是选择偏倚的内部估计。
- PLS-DA 先从完整元数据确定样本范围。监督只用 `Role='sample'`，附带 PCA 按 `pca_sample_scope` 使用生物样本或生物样本加 QC。只有参与样本参与强度检查和变换。整表样本名与元数据仍须精确匹配，缺少、多余或重复身份时拒绝。
- PLS-DA 与 OPLS-DA 按生物样本内是否真正恒定筛除监督特征。遇到 ropls 会按绝对方差门槛删列的小量级特征时，统一换算模型输入的单位。PLS-DA 每折仅由训练数据确定换算倍数，预测沿用该倍数。附带 PCA、差异检验和效应量保持原单位。
- 重用 PLS-DA 或 OPLS-DA 模型评分时，用审计中的 `ropls_input_multiplier`，或 RDS 属性 `moa_input_multiplier`，乘以已按建模时约定变换的输入，并使用模型原有特征顺序。PLS-DA 的 `ropls_model_input.csv` 是换算前的视图。VIP 与全量模型使用的特征逐项对齐。
- PLS-DA 向 R 传递的特征编号、样本名、组名及受试者编号以文本读取，保留前导零和字面 `NA`。附带 PCA 根据实际标度矩阵的 SVD 相对容差确定有效秩。请求超秩时明确失败。使用 `scale_method="none"` 时不居中，可用秩可达到样本数。
- PLS-DA 与 OPLS-DA 的主 R 脚本共享 `MOA_ROPLS_TIMEOUT_SECONDS`，默认 3600 秒，接受正有限秒数。超时会清理 R 进程组、保留日志并报告失败。两个监督 MCP 入口将同步建模交给工作线程。
- 不存在 Python/sklearn 回退路径。缺失 Rscript/ropls 会直接报错。

## 使用

```python
from src.tools.statistics.supervised.pls_da import run_pls_da
from src.tools.statistics.supervised.opls_da import run_opls_da

run_pls_da(input_dir, output_dir, metadata_csv, pred_components=2, n_permutations=100)
run_opls_da(input_dir, output_dir, metadata_csv, use_fc_threshold=False, log2fc_threshold=0.58)
```

调用方从 `src.run_directories.create_run_directory(output_root)` 获得 `output_dir`；
每次运行使用新目录或空目录。已有产物的目录不能再次运行。

## 验证状态

- 单元测试（`<external_tests>/test_b_statistics_other.py`）使用替身验证身份、参数转发、
  拒绝路径与后端证据判定，**不**证明 R 数值结果。
- 真实运行应核对 R 日志、ropls 版本、模型审计、输入视图与全量 VIP 的特征对应关系。OPLS-DA 将组名按文本传给 R，按模型实际使用的特征发布 `statistics_input`，对退化离群诊断检查有效性。
- `test_method="legacy"` 在 OPLS-DA 上保留原 R `t.test` 的双侧 Welch 检验口径，使用模型的标度化输入。差异检验及阈值判定共用 `differential/_stats.py`。均值差基于未标度的变换值。仅对线性源的正组均值比取 log2 时发布 `log2fc`。
