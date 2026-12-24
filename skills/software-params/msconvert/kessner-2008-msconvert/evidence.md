# ProteoWizard 两篇论文的来源与证据边界

## 来源身份

| 论文 | 作者与发表信息 | DOI | 公开全文定位 |
|---|---|---|---|
| ProteoWizard: open source software for rapid proteomics tools development | Kessner D, Chambers M, Burke R, Agus D, Mallick P，Bioinformatics，2008，24(21)，2534–2536 | 10.1093/bioinformatics/btn323 | PMC2732273，PMID 18606607 |
| A cross-platform toolkit for mass spectrometry and proteomics | Chambers MC, Maclean B, Burke R, et al.，Nature Biotechnology，2012，30(10)，918–920 | 10.1038/nbt.2377 | PMC3471674，PMID 23051804 |

上述身份和下表科学内容来自合并前的历史摘录。本轮联网重取原文超时，旧全文快照缺失，未重新核实完整主文及补充材料，不沿用旧文件的“已核查”声明。可按 PMC 编号查找原文，取得后逐项复核。

## 两篇各自保留的信息

| 来源及历史定位 | 历史摘录 | 当前证据状态与适用范围 |
|---|---|---|
| Kessner 2008，Implementation、companion tools、data formats | 数据层以 mzML 的 C++ 模型组织数据，通过插件读取厂商格式，msConvert 写出 mzML/mzXML | 待重查原文，用于理解格式转换在路线中的位置 |
| Kessner 2008，格式和许可说明 | 当时涉及 mzML、mzXML、Thermo RAW，其他厂商读取处于扩展中，许可证为 Apache v2 | 待核对准确措辞和范围，不能作为当前版本的封闭格式名单或平台能力证明 |
| Kessner 2008，分析层与配套工具 | 旧摘录未找到现代 peakPicking、zlib、64-bit 的 CLI 数字或默认值 | 本轮未证明全文不存在这些内容，也未取得可支持具体取值的原文证据 |
| Chambers 2012，Main、Fig 1–2 | 介绍 ProteoWizard 3.0、数据层和分析层、msConvert/msConvertGUI、厂商库及 mzML/mzXML/MGF 等互操作 | 待重查，保留工具包范围和厂商读取依赖的独立贡献 |
| Chambers 2012，旧记录所指补充表 3–4 | 旧记录提到峰检测对照，补充材料未重新取得 | 表号与内容均待核，不补写滤镜、扫描合并或锁质量的数值 |

两篇相关但不是同一篇论文。合并是为了避免同一转换工具的路线说明重复维护，来源贡献分别保留。上述历史方法不自动成为当前任务配置或必须达到的结果。

## 当前 MOA 实现另行取证

2026-12-17 只读核对 `src/mcp_server/registrations/data_conversion.py`、`src/tools/shared/conversion/proteowizard.py` 及 `src/tool_catalog.json`。

- 00 步公开工具为 `convert_raw_to_mzml_msconvert`，参数包括 `input_dir`、`output_dir`、`peak_picking`。路径由执行器托管，峰拾取配置由 B 判断。
- 该入口输出 mzML。代码中 `peak_picking=True` 会添加厂商峰拾取滤镜，`False` 不添加此滤镜，不能据此保证任何输入都会变成 profile 数据。
- 注册和目录说明当前 OpenMS 预处理需要 profile mzML。如何确保 B 明确选择并传递该参数，交执行模块窗口核查。
- 这些是当前代码事实，不是两篇论文推荐的参数。未运行转换程序，未证明本机厂商读取能力或输出完整性。

## 后续补证与复用

可依据原文补充历史格式、平台限制及补充材料中的评价设计。当前官方参数文档另建工具文档技能，按实际入口索引。此文件为人工查证材料，现行 A 的按名读取不会自动展开本文件，B 也不会将其作为官方手册读取。

三份改前原件及哈希保存在外部归档目录，准确位置见专项台账。历史原始摘录可供补证，旧参数映射及 A 定参指令不再用于新任务。
