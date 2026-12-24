# src/tools 质谱分析工具实现层

正式工具入口由 `src/tool_catalog.json` 定义，共 29 个。分析算法放在所属模块，
MCP 注册与规划分别由注册层和规划器负责。

| 模块 | 目录 | 公开入口数 | 职责 |
|---|---|---:|---|
| 00 数据转换 | `shared/conversion/` | 2 | ProteoWizard/msconvert 和 ThermoRawFileParser。 |
| 01 质谱预处理 | `ms_preprocessing/` | 3 | XCMS、MZmine、OpenMS 各自的完整流程。 |
| 02 统计前处理 | `pre_statistics/` | 3 | 通用、QC 漂移校正、批次校正三条路线。 |
| 03 统计分析 | `statistics/` | 12 | 单变量、无监督、监督、验证、差异筛选等。 |
| 04 鉴定 | `identification/` | 4 | GNPS、SIRIUS、CFM-ID 和候选共识。 |
| 05 通路与富集 | `pathway_enrichment/` | 5 | ORA、GSEA、mummichog、通路拓扑和反应网络。 |

共享函数见 [shared](shared/README.md)。新代码直接从实现模块导入。旧顶层转接文件已迁出。OpenMS 的原生导出保留在 `feature_table.csv`，
用于后续分析的标准表 `feature_table_openms.csv` 登记在 `_provenance/feature_views.json`。

新运行目录由 `src.run_directories.create_run_directory(output_root)` 分配，命令行使用
`python -m src.run_directories [--root PATH]`。工具注册、软件可用性和完整分析验证分别核实。

本地 KEGG 使用通用 `mapNNNNN` 快照。资源来源及核验方法见
[通路资源说明](shared/pathway_resources/README.md)。拓扑与网络分析还需要实际的反应模型。
