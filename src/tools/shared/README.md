# src/tools/shared：跨模块共享组件

共享纯数值计算、公共文件转换和资源解析；分析模块调用这些组件，避免复制算法。
转换及文件解析保留必要 I/O，纯数值函数不创建运行目录。MCP 注册与规划选择不在此目录。

| 路径 | 职责 |
|---|---|
| `preprocessing/` | 共享拟合、填补、批次校正、特征矩阵处理与矩阵归一化。 |
| `conversion/` | ProteoWizard/msconvert 与 ThermoRawFileParser 格式转换。 |
| `acquisition.py` | 解析 mzML `run.startTimeStamp`、绑定文件名样本身份，并在时间证据充分时整理进样顺序。 |
| `msp.py` | 解析 MSP 参考谱。非有限前体按缺失处理，丢弃非有限峰，MS 级别只接受整数值。 |
| `reference_library.py` | 直接使用共享 MSP 解析和前体化学规则，按清单过滤、去重、建立前体索引并记录来源。 |
| `peak_matching.py` | Agent C 复核镜像谱时按容差和位移收集候选峰对，再按权重贪心一对一配对。 |
| `precursor_chemistry.py` | 前体、加合物及质量规则。 |
| `artifact_resolve.py` | 只解析已选来源，核实表格用途，准备统计及鉴定输入。 |
| `mgf.py` | 供 MZmine 配对校验等流程逐张读取谱图，按 FEATURE_ID、TITLE、SCANS 的顺序确定身份，保留原始峰强度。 |
| `runtime_helpers.py` | Rscript 定位、R 库路径、谱图与网络辅助组件。 |
| `pathway_resources/` | 通路资源物种、版本和摘要校验；具体接口见该目录说明。 |

运行辅助和文件交接分别从 `src.tools.shared.runtime_helpers` 和
`src.tools.shared.artifact_resolve` 导入。OpenMS 和 MZmine 共用 `glob_ci` 匹配文件，
各自负责软件调用和输出。网络计算在筛选和排序时使用未舍入的余弦值。

B 为每次尝试分配独立目录。鉴定交接保留所选 MGF 的全部谱图，缺少配套表时仅提取实际
特征编号和前体质量。只读输入可用软链接，需要改写的来源记录使用独立副本。
统计交接暂时保留同一矩阵的两个文件名，读取时核实两份内容。
`artifact_resolve.py` 读取选定的 RAMClust 化合物强度表，保留原表和同目录的谱表、簇表。
已有坐标优先。缺列时先用谱表的代表峰或中位数。没有谱表时按簇映射计算原始特征坐标中位数。
无法恢复真实坐标时停止交接。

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

预统计第 1 步和折内验证共同调用 `shared.preprocessing.imputation` 的拟合与变换函数。
第 3 步使用上面列出的两个数值函数，具体参数和返回值见[共享前处理](preprocessing/README.md)。

## 约定

- 统计交接同时写入 `feature_table.csv` 与 `feature_table_filtered_imputed.csv`。
  两者是同一规范化矩阵的文件名别名，内容必须一致。自动发现仅在交接说明存在且
  文件哈希一致时接受这组别名；内容不一致时返回歧义错误。
- 纯数值组件保持显式参数与失败语义；I/O 与外部进程限制分别在所属模块声明。
- 数值等价声明必须限定到具体后端；未对照过的 R/CLI 实现只能标为变体。
