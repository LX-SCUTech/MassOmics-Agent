# statistics/supervised（03 监督方法）

本目录提供 03 阶段 **PLS-DA** 与 **OPLS-DA** 的独立方法入口。两者都是薄身份
适配器：**没有任何数值算法**，全部计算沿用现有实现。

| 入口 | 方法身份 | 既有实现 | 后端 |
|---|---|---|---|
| `pls_da.run_pls_da` | PLS-DA：`ropls::opls(orthoI=0)`，多分类 one-hot Y 的多响应 PLS2 | `src.tools.ropls_plsda.run_ropls_plsda` | R/ropls |
| `opls_da.run_opls_da` | OPLS-DA：`ropls::opls(predI=1, orthoI>=1)`，仅两个分析组 | `src.tools.step8_statistical_analysis.statistical_analysis_simca_impl(model_type="oplsda")` | R/ropls |

`_adapter.py` 只负责：读后端执行证据、写 `statistics_supervised_adapter.json`
（planned / rejected / backend_error / unverified / ok）、核对返回身份。

## 适配器做什么、不做什么

做：
- `metadata_csv` 未给出时用 `_resolve_metadata_csv` 的上游解析规则（与 step8 相同）；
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
  `src.tools.plsda_validation`（validation 独立验证作者）执行真实折内重拟合。
- 固定矩阵 R2Y/Q2/pR2Y/pQ2 是内部估计，不是独立外部验证；
  `component_selection="cv"` 的 Q2 是选择偏倚的内部估计。
- 监督范围只含 `Role=='sample'`；QC/blank 排除。生物样本内恒定特征由既有实现
  排除并审计。
- 不存在 Python/sklearn 回退路径。缺失 Rscript/ropls 会直接报错。

## 使用

```python
from src.tools.statistics.supervised.pls_da import run_pls_da
from src.tools.statistics.supervised.opls_da import run_opls_da

run_pls_da(input_dir, output_dir, metadata_csv, pred_components=2, n_permutations=100)
run_opls_da(input_dir, output_dir, metadata_csv, use_fc_threshold=False, log2fc_threshold=0.58)
```

调用方从 `src.run_directories.create_run_directory(output_root)` 获得 `output_dir`；
每次运行使用新目录，不复用。

## 验证状态

- 单元测试（`tests/test_b_statistics_other.py`）使用替身验证身份、参数转发、
  拒绝路径与后端证据判定，**不**证明 R 数值结果。
- R 后端真实数值执行：由 P13 测试代理在具备 Rscript/ropls 的环境实测；
  在此之前实际能力记为 **UNVERIFIED**。

## Canonical backend source

`_ropls.py` now holds the unique R/ropls implementation; `src.tools.ropls_plsda`
is a compatibility alias of this module. The public method adapters retain their signatures.
