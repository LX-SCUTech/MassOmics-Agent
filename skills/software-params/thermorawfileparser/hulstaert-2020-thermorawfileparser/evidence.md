# ThermoRawFileParser 来源与证据边界

## 来源身份

Hulstaert N, Shofstahl J, Sachsenberg T, et al.，ThermoRawFileParser: Modular, Scalable, and Cross-Platform RAW File Conversion，Journal of Proteome Research，2020，19(1)，537–542。DOI 为 10.1021/acs.jproteome.9b00328，PMID 31755270，PMC7116465。

本轮原文重取超时，旧全文快照缺失。身份及以下论文内容继承历史摘录，未重新逐项核实完整主文和补充材料，不沿用旧文件“已核查”的状态。

## 保留的历史科学信息

| 历史定位 | 历史摘录 | 证据范围及待核事项 |
|---|---|---|
| Main、modular writer design、Fig 1 | Thermo API 读取 Thermo Fisher RAW，模块化写出 MGF、mzML、JSON 元数据及 Parquet 扩展 | 待查原文确认各写出模块的范围，JSON 元数据与谱图格式须分别理解 |
| 跨平台运行说明 | 涉及 Mono/.NET，历史记录未列固定小版本 | 待核对当时各平台的支持条件，当前安装另查官方文档 |
| benchmark | 比较 Thermo API native 峰检测与 msconvert 产生的峰数 | 原始数据、配置和评价上下文待核，不能据此宣称某种方法恒优 |
| benchmark 的旧数值摘录 | 峰数可差约一个数量级，后续 OpenMS 搜库使用 10 ppm | 两项均未重核，不作为当前任务指标或转换参数，搜库容差属于后续评价环节 |

保留历史观察供后续补证，当前任务不追求复现作者的峰数或鉴定数量。论文支持的写出形式也不等于 MOA 当前接口能力。

## 当前实现边界

2026-12-17 只读检查 `src/mcp_server/registrations/data_conversion.py`、`src/tools/shared/conversion/thermo_rawfile_parser.py` 及 `src/tool_catalog.json`。

- 00 步公开工具为 `convert_raw_to_mzml_ThermoRawFileParser`，接受 `input_dir`、`output_dir`、`peak_picking`。入口输出 mzML，面向 Thermo RAW。
- 代码默认 `peak_picking=True`，设为 `False` 时添加 `--noPeakPicking`。是否存在可保留的 profile 数据需看真实输入，关闭峰拾取不能把已有 centroid 数据还原为 profile。
- 参数含义与安装版本需按当前官方文档核对。该默认是本地实现事实，不是论文推荐值。
- 注册说明当前 OpenMS 预处理要求 profile mzML。参数是否由 B 明确决定并完整传递另交执行窗口核查。

本轮未运行转换程序，未证明运行环境、输出格式内容或峰检测效果。

## 后续补证与复用

按 PMC7116465 取得正文后，重点核对写出模块、平台条件及峰数比较上下文。官方参数说明另作为工具文档维护。此证据文件当前不会随 A 的技能正文自动展开，也不进入 B 的官方手册索引。

改前原件及哈希位于外部归档，准确路径见专项台账，可供以后补证和扩展转换能力时复用。
