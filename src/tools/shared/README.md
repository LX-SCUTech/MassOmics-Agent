# src/tools/shared：跨模块共享组件

共享纯数值计算、公共文件转换和资源解析；分析模块调用这些组件，避免复制算法。
转换及文件解析保留必要 I/O，纯数值函数不创建运行目录。MCP 注册与规划选择不在此目录。

| 路径 | 职责 |
|---|---|
| `preprocessing/` | 共享拟合、填补、批次校正、特征矩阵处理与矩阵归一化。 |
| `conversion/` | ProteoWizard/msconvert 与 ThermoRawFileParser 格式转换。 |
| `reference_library.py` | 多谱库清单、来源和谱库读取。 |
| `precursor_chemistry.py` | 前体、加合物及质量规则。 |
| `artifact_resolve.py` | 输入与产物路径解析。 |
| `runtime_helpers.py` | Rscript 定位、R 库路径、谱图与网络辅助组件。 |
| `pathway_resources/` | 通路资源物种、版本和摘要校验；具体接口见该目录说明。 |

旧根目录路径保留为同一模块对象的兼容别名。资源根路径按新的目录深度调整，
不能把仓库位置或正式数据库路径误解释为共享目录自身的位置。

## `shared/preprocessing`

两个纯函数（无全局状态、无随机数，非法输入抛 `ValueError`）：

- `fit_qc_rlsc_on_log(log_values, qc_mask, injection, *, frac=0.67, it=3)`：
  在自然对数域逐特征对 QC 行做 LOWESS，返回全样本 `trend`、`ref` 及校正后的
  log/linear 值。是 QC-RLSC 的 LOWESS 工程变体，审计标 `variant_not_equivalent`，
  不声称与 R `qcrlscR` 数值等价。
- `batch_ratio_correct(values, batch_ids, *, ...)`：批内正峰池化中位数比例校正，
  参考中位数为池化正拟合测值的中位数（非“各批次中位数再取中位数”），不裁剪、不加常数。

使用：

```python
from src.tools.shared.preprocessing import fit_qc_rlsc_on_log, batch_ratio_correct
```

`pre_statistics` 在步骤 3 通过 `importlib.import_module("src.tools.shared.preprocessing")`
懒加载这两个函数；该模块缺失时抛 `SharedPreprocessingUnavailable`（ImportError 子类），
不会冒充数据 `failed`。

接线状态：旧 `step7_batch_effect_correction` 现在是
`shared.preprocessing.batch_correction` 的兼容别名；QC-RLSC 调用本目录的
`fit_qc_rlsc_on_log`。工程变体的数值定义与真实后端验证限制仍按下述约定执行。

## 约定

- 纯数值组件保持显式参数与失败语义；I/O 与外部进程限制分别在所属模块声明。
- 数值等价声明必须限定到具体后端；未对照过的 R/CLI 实现只能标为变体。
