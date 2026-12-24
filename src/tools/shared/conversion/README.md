# Shared conversion

`proteowizard.py` contains the unique msconvert/ProteoWizard implementation;
`thermo_rawfile_parser.py` contains Thermo conversion.
旧的顶层转接文件已迁出，正式流程只从共享实现模块调用。共享模块是唯一实现来源。
Existing native/container selection and explicit input/output paths are preserved.


## Enabled RAW conversion pre-step

The public MCP names `convert_raw_to_mzml_msconvert` and
`convert_raw_to_mzml_ThermoRawFileParser` are restored as `00_data_conversion`.
They accept `input_dir`, `output_dir`, and required `peak_picking`.
Use `false` to preserve profile spectra for the current OpenMS preprocessing chain.
Existing mzML input skips conversion. ThermoRawFileParser accepts Thermo RAW only;
its CLI output format is passed as `-f 1` (mzML).

Both producers discover `.raw` case-insensitively, process files sequentially and
refuse existing target outputs and duplicate output names within the batch. `_mzml_validation.py` checks complete plain/indexed
mzML XML and matching nonzero spectrum counts with bounded-memory parsing. This
结构检查不代替下游读取兼容性或数值科学正确性检查。采集记录只登记本次转换成功的文件。Failed/missing/truncated outputs raise an error and remain
available for diagnosis. Input files and instrument metadata are never rewritten.

采集记录读取每个转换成功产物的 `mzML/run/@startTimeStamp`，不从 MOA 分析步骤生成时间。
该字段随原始采集信息由转换器写入 mzML。样本身份从产物文件名绑定；若时间缺失、无法解析、
没有显式时区或存在重复样本/时间，仍登记样本记录，但不宣称已确认完整进样顺序。
本次调用之外的旧 mzML 不参与转换结果和采集记录汇总。
