# ms_preprocessing

质谱数据预处理工具族，按软件平台保存独立实现。XCMS、MZmine、OpenMS 提供实际处理流程。

## 模块

| 模块 | 内容 |
| --- | --- |
| `xcms.py` | XCMS 正式实现：`data_preprocessing_xcms_impl`、私有 helper 与 R 脚本片段。 |
| `mzmine.py` | MZmine 正式实现，由新版 MCP 预处理入口调用。 |
| `openms.py` | OpenMS 正式实现，由新版 MCP 预处理入口调用。 |
| `diagnostics/` | 原始信号诊断与来源谱图调查。正式模块和独立命令见 [diagnostics 说明](diagnostics/README.md)。 |

## 导入约定

- XCMS、MZmine、OpenMS 的正式实现分别位于 `src.tools.ms_preprocessing.xcms`、
  `src.tools.ms_preprocessing.mzmine` 和 `src.tools.ms_preprocessing.openms`。
- 之前位于 `src/tools/XCMS.py`、`src/tools/MZmine.py`、`src/tools/OpenMS.py` 的三个
  顶层转接文件已从正式源码目录迁出，现有公开流程由 MCP 注册层调用上述实现模块。

## 运行期文件约定

- 模块内路径来自调用参数或 `tempfile`，不依赖仓库相对路径。软件可执行文件按显式参数、环境变量和当前环境顺序查找。
- 输出目录由调用方分配；R 脚本与中间产物写在传入的 `output_dir` 与临时目录中。


## 前置数据转换

原始 RAW 先使用共享转换目录中的 msconvert 或 ThermoRawFileParser，生成完整 mzML，
再交给当前 XCMS、MZmine 或 OpenMS 入口。已有 mzML 跳过转换。
当前 OpenMS 完整脚本的 FileConverter 步骤用于 mzML→MGF；该脚本仍要求 mzML 输入，
没有直接读取 RAW 的前置调用。准备 OpenMS 输入时转换工具应传 `peak_picking=false`，
保留其 PeakPickerHiRes 所需的 profile 谱图。其他软件以实际输入要求为准。
