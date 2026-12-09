# `src/tools/shared/preprocessing` — 共享前处理纯数值组件

单文件包：`__init__.py` 导出两个**纯函数**（无 I/O、无全局状态、无随机数、失败即抛
`ValueError`）。供 02 六步管线（`pre_statistics/qc_pipeline.py`、`batch_pipeline.py`）与测试
共同导入。对应契约 `docs/plans/20261205-b-module-contracts.md` §3.1 / §9.1 第 2、5、6 条。

## 调用签名

```python
from src.tools.shared.preprocessing import fit_qc_rlsc_on_log, batch_ratio_correct

fit_qc_rlsc_on_log(
    log_values: np.ndarray,   # (n_samples, n_features)，已取自然对数，必须全有限
    qc_mask:    np.ndarray,   # (n_samples,) bool
    injection:  np.ndarray,   # (n_samples,) float，进样序 t，有限且样本间唯一
    *, frac: float = 0.67, it: int = 3,
) -> dict
# keys: trend, ref, corrected_log, corrected_linear, qc_mask, injection,
#       fit_indices, fit_injection, interpolation_range, parameters, audit

batch_ratio_correct(
    values: np.ndarray,               # (n_samples, n_features) 线性强度
    batch_ids: Sequence,              # length n_samples，不得缺失
    *, fit_sample_ids: Sequence[int] | "all" = "all",
       fit_mask: np.ndarray | None = None,      # 与 fit_sample_ids 互斥
       sample_ids: Mapping[int, object] | None = None,  # 仅用于审计字段命名
) -> dict
# keys: corrected, reference_median, batch_median, multiplier, batch_ids,
#       fit_sample_ids, inference_sample_ids, fit_mask, parameters
```

## 科学口径（最终裁定）

### QC-RLSC（`fit_qc_rlsc_on_log`）

- **拟合域 = 自然对数**。函数不自带 log/exp 的“隐藏”步骤：输入必须是 `ln(P)`（纯函数内再
  `ln` 会重复取对数），输出同时给出 `corrected_log` 与 `corrected_linear = exp(corrected_log)`。
  线性域完整链：
  `L = ln(P) → trend, ref = fit_qc_rlsc_on_log(L, qc, t) → P_corr = exp(L - trend + ref)`。
- 逐特征在 **QC 行**上做 `statsmodels` LOWESS（`frac=0.67`，`it=3`，`return_sorted=True`），
  再对**全部样本**用 `np.interp` 求 `trend`；仅在 LOWESS 节点范围内插值，范围外沿端点保持
  （不做外推）。
- `ref = median(trend[qc_mask])`（趋势在 QC 处的中位数），**不是**观测 QC 强度的中位数。
- 前置条件（不满足即 `ValueError`，不静默不改）：
  - `log_values` 为 2-D 且全有限；`qc_mask` 为同长度 bool；`injection` 有限且样本间唯一；
  - QC 行数 `>= 3`；
  - QC **覆盖进样序首尾**：`min(t[qc]) <= min(t)` 且 `max(t[qc]) >= max(t)`；
  - `frac ∈ (0, 1]`；`it` 为非负整数；
  - LOWESS 返回非有限/形状非法、趋势非有限、`exp` 后非有限或非正 → `ValueError`。
- 审计（返回 `parameters` / `audit`）固定标注：
  - `audit.variant = "variant_not_equivalent"`、`audit.variant_not_equivalent = True`；
  - `parameters.log_transform = "ln/exp (natural log, explicit; no implicit base)"`；
  - `parameters.frac_basis = "engineering_default"`、`ref_definition = "median(trend[qc_mask])"`。
- **不声称**与 R `stats::loess`（degree 2、span 0.75）或 `qcrlscR::qc.rlsc`
  （QC 观测 log 均值中心化、默认 span 最优、log10 包装、离群替换、批次平移）数值等价。
  `frac=0.67` 是工程默认值，不是从参考实现移植的参数。

### 批内正峰比例校正（`batch_ratio_correct`）

对每个特征 `f`、批次 `b`：

```
ref_f         = median(P[f, s] for s in fit_samples and P[f, s] > 0)      # 池化所有正拟合测值
meas_fb       = median(P[f, s] for s in fit_samples with batch b and P[f, s] > 0)
multiplier_fb = ref_f / meas_fb
P_corr[f, s]  = P[f, s] * multiplier_fb                                   # s in b
```

- 参考中位数是**池化所有正拟合测值**后的中位数，**不是**“各批次中位数再取中位数”；
  不等批规模时两者不同（测试 `test_batch_ratio_is_not_median_of_batch_medians` 负向断言）。
- 强校验：拟合范围内所有值必须有限且 `> 0`（零/负/非有限直接 `ValueError`）；批次标签不得缺失；
  每个批次必须**完全**位于拟合样本集内（否则 `ValueError`）；池化参考、批次中位数、乘数、
  输出任一非有限或非正 → `ValueError`。
- 无裁剪、无加常数、无中心化：`parameters` 中 `clipping=False`、`constant_offset=False`、
  `centering="none"`。
- 审计字段：`reference_median`、`batch_median`（按批次顺序）、`multiplier`、`batch_ids`、
  `fit_sample_ids`、`inference_sample_ids`、`fit_mask`。

## 与 step7 的关系

`src/tools/step7_batch_effect_correction.py::_mg_norm_qc_rlsc` 本轮**未改动**（由适配作者后续
处理）。其现有实现直接在调用方给定的 `X` 上做 LOWESS、用 `np.interp` 做端点钳制、无隐式
log/exp，且 QC 不足 3 个时返回 `None`（跳过）而非报错。迁移时应改为调用
`fit_qc_rlsc_on_log`（保留“输入域 = 调用方给定 X，本函数不自带 log”的声明），不得保留两份实现。

## 测试

`tests/test_b_preprocessing_numerics.py`（不 skip / 不 xfail）。建议由协调者执行：

```
<python> -B -m pytest -p no:cacheprovider tests/test_b_preprocessing_numerics.py
```

覆盖：固定 oracle `P_i = 100·2^(i-1), i=1..9`、QC `{1,3,5,7,9}`、`ref = ln(1600)`、
校正后全为 1600（`rtol=1e-8`）；恒定无漂移恒等；底数等价（`exp` 与乘性比值）；非单调进样序；
非法值/QC 数量/QC 未覆盖首尾/frac/it；批次池化中位数与乘数、不等批规模非 median-of-medians、
已知乘性批次对齐、批次不完整、零/负/非有限、标签缺失、索引越界/重复/非整数。

## 未验证项（本 worker 未执行）

- 未运行任何 pytest / Python 解释器（无 shell 权限）；测试结果、依赖版本（`statsmodels`）均待
  协调者核实。
- 未与任何 R 实现做数值对照，不声称等价。
- 未做性能/大矩阵内存验证；未接入 02 管线或 step7。

## Migrated implementations

`imputation.py`, `batch_correction.py`, `feature_matrix.py`, and
`matrix_normalization.py` contain the existing I/O and backend implementations.
Their old root modules alias the same module objects. The pure numerical
functions documented above remain in `__init__.py`; they are not duplicated.
