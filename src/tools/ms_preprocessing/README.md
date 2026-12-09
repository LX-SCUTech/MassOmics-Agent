# ms_preprocessing

质谱数据预处理工具族，按软件平台保存独立实现。XCMS、MZmine、OpenMS 提供实际处理流程；
MS-DIAL 提供官方控制台调用和显式结果导入；三个商业平台提供结果表导入，不声明由 MOA
启动商业软件。

## 模块

| 模块 | 内容 |
| --- | --- |
| `xcms.py` | XCMS 软件平台族唯一实现：`data_preprocessing_xcms_impl`、`peak_alignment_xcms_obiwarp_impl`、`peak_alignment_xcms_loess_peakgroups_impl`、`peak_alignment_xcms_loess_impl` 及其私有 helper 与 R 片段常量。 |
| `mzmine.py` | MZmine 软件平台族唯一实现；旧导入路径 `src.tools.MZmine` 保留为同一模块对象的兼容别名。 |
| `openms.py` | OpenMS 软件平台族唯一实现；旧导入路径 `src.tools.OpenMS` 保留为同一模块对象的兼容别名。 |
| `msdial.py` | `run_msdial_console_impl` 调用用户安装的 MS-DIAL 控制台；`import_msdial_results_impl` 导入用户导出的表格。前者原样保留 MS-DIAL 结果，不自动声称生成标准 MOA 矩阵。 |
| `compound_discoverer.py` | 导入 Compound Discoverer 已导出的 CSV/TSV/TXT/XLSX/XLS 表格；不启动软件。 |
| `progenesis_qi.py` | 导入 Progenesis QI 已导出的 CSV/TSV/TXT/XLSX/XLS 表格；不启动软件。 |
| `metaboscape.py` | 导入 MetaboScape 已导出的 CSV/TSV/TXT/XLSX/XLS 表格；不启动软件。 |
| `internal_methods/` | 原有独立峰检测、冗余过滤、同位素和对齐算法；旧 step2–step5 是兼容别名。 |
| `diagnostics/` | 原有信号诊断与来源谱图调查，旧诊断导入与 CLI 保持兼容。 |
| `_vendor_result_import.py` | 所有厂商结果导入共用的严格字段映射、单位换算和来源记录。 |

## 结果表导入

四个平台的导入函数都要求调用方明确给出特征编号、m/z、保留时间、每个样本的强度列，
并明确说明保留时间单位。工具不猜测列名、样本列或分钟/秒，也不会代替厂商软件完成
峰提取、对齐或鉴定。导入会生成标准 `feature_table.csv` 和来源记录文件；已存在同名结果
时拒绝覆盖。原厂商导出文件保持不变。

MS-DIAL 控制台调用需提供其官方参数文件和分析类型。需要本机已安装官方控制台；缺少时
会给出明确错误。命令行的真实版本和本机数据运行仍需单独验证。

官方资料：

- MS-DIAL 控制台说明：<https://systemsomicslab.github.io/compms/msdial/consoleapp.html>
- Compound Discoverer 结果表导出：<https://docs.thermofisher.com/api/khub/documents/qopyOEB1dOfL1Un_F0g~4w/content>
- Progenesis QI 导出说明：<https://www.nonlinear.com/progenesis/qi/v2.4/faq/export-data-for-external-analysis.aspx>
- MetaboScape 桶表导出步骤：<https://ccms-ucsd.github.io/GNPSDocumentation/featurebasedmolecularnetworking-with-metaboscape/>

## 导入约定

- 推荐新代码从 `src.tools.ms_preprocessing.xcms` 导入。
- `src.tools.XCMS` 是兼容别名：导入后 `sys.modules` 中该键被替换为
  `src.tools.ms_preprocessing.xcms` 模块对象本身，因此

  ```python
  import sys
  import src.tools.XCMS
  import src.tools.ms_preprocessing.xcms

  assert sys.modules["src.tools.XCMS"] is sys.modules["src.tools.ms_preprocessing.xcms"]
  ```

  并且 `from src.tools.XCMS import _MS2_IDENTITY_R_HELPERS`、
  `monkeypatch.setattr("src.tools.XCMS._get_rscript", ...)` 作用在同一模块的
  全局命名空间上，与新路径互相可见。注意 `from src.tools.XCMS import symbol`
  取得的是导入时的对象快照，运行期 monkeypatch 请通过模块或新路径引用。
- 不要在两个文件中重复实现算法；只修改 `xcms.py`。
- MZmine 和 OpenMS 的实现分别只修改 `mzmine.py` 和 `openms.py`；旧的 `src.tools.MZmine`、`src.tools.OpenMS` 文件只负责兼容导入。

## 运行期文件约定

- 模块内所有路径都来自调用参数（`input_dir` / `output_dir` / `metadata_csv` /
  `reference_file`）或 `tempfile`，不依赖 `__file__` 或仓库相对路径。
- 输出目录由调用方分配；R 脚本与中间产物写在传入的 `output_dir` 与临时目录中。


## 前置数据转换

原始 RAW 先使用共享转换目录中的 msconvert 或 ThermoRawFileParser，生成完整 mzML，
再交给当前 XCMS、MZmine 或 OpenMS 入口。已有 mzML 跳过转换。
当前 OpenMS 完整脚本的 FileConverter 步骤用于 mzML→MGF；该脚本仍要求 mzML 输入，
没有直接读取 RAW 的前置调用。准备 OpenMS 输入时转换工具应传 `peak_picking=false`，
保留其 PeakPickerHiRes 所需的 profile 谱图。其他软件以实际输入要求为准。
