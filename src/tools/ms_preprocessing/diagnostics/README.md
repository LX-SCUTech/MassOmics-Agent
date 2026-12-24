# LC-MS 原始信号诊断

在项目根目录使用 moa 环境查看命令参数。

```bash
python -m src.tools.ms_preprocessing.diagnostics.signal_diagnostics --help
python -m src.tools.ms_preprocessing.diagnostics.source_signal_survey --help
```

- `signal_diagnostics` 根据特征表从 mzML 或 mzML.gz 提取 MS1 信号，输出逐点记录、诊断表与 `signal_diagnostic_audit.json`。重复样本身份不绑定文件。读取失败的文件不贡献部分信号。
- `source_signal_survey` 在提峰前从原始谱图抽样，选定用于诊断的样本并调用上述模块。样本选择和峰宽统计写入 `seed_sampling_audit.json`。内部候选信号表仅供诊断使用。

MZmine 默认记录这项可选调查。在 `MZ_source_signal_audit.json` 中，`eic_counts` 分别记录成功处理的文件数、实际信号点数和可评价峰宽的行数。没有实际信号点或有选中文件失败时，`eic_status` 为 `unavailable`。其余文件仍保留各自的有效证据。

`fwhm_status` 单独表示是否至少有一个有效的局部半峰宽。测得信号但无法估算峰宽时，保留信号并记录原因。局部半峰宽以秒计，不自动改写 MZmine 的分钟参数。可预期的输入错误会留下诊断记录，程序自身的异常向上报告。
