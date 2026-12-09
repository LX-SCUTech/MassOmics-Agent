# src/tools：质谱分析工具实现层

本目录按五个分析模块保存唯一算法实现；MCP 注册、工具目录与规划器位于各自责任目录。

| 目录 | 职责 |
|---|---|
| `ms_preprocessing/` | 01：XCMS、MZmine、OpenMS 等软件完整流程；`internal_methods/` 保留原子提取、清理和对齐方法，`diagnostics/` 保存诊断。MS-DIAL 支持控制台与结果导入；商业平台仅导入既有结果，不声称运行厂商软件。 |
| `pre_statistics/` | 02：`qc_pipeline.py`、`batch_pipeline.py` 两个固定六步配方，使用共享预处理组件。 |
| `statistics/` | 03：单变量、无监督、监督、验证、差异筛选、纵向设计和可视化七个子目录。原有综合工作流保存在 `legacy_workflows.py`，R/ropls 与折内验证的权威实现在对应子目录。 |
| `identification/` | 04：鉴定与谱库方法、网络方法及候选共识。实际算法与独立入口均在本模块内；缺少模型或软件时明确报告条件。 |
| `pathway_enrichment/` | 05：ORA、GSEA、mummichog、通路拓扑、反应网络；ChemRICH 保留为未注册备份。拓扑与网络需要固定的真实反应模型，集合映射不能替代反应关系。 |
| `shared/` | 公共转换、资源解析、前体化学、运行辅助和可复用预处理组件。 |

根目录原有软件名、十四步骤、诊断与共享文件继续保留为兼容入口，通过 `sys.modules`
绑定到新目录的同一个模块对象，保留旧符号、私有辅助函数和模块级替换行为。实际算法
只维护新目录的一份；未删除旧文件。原有输出文件名与历史结果读取路径保持兼容。

运行目录由 `src.run_directories.create_run_directory(output_root)` 分配，外部入口为
`python -m src.run_directories [--root PATH]`。工具注册和脚本存在均不能证明本机软件、
模型、资源或真实科学链路已经通过验证；限制与实际证据分别记录。

当前 B 的公共清单由 `src/tool_catalog.json` 决定：五模块分别为
3／2／12／4／5 个入口，共 26 个。01 只公开 XCMS、MZmine、OpenMS 完整流程；
四个厂商控制台／导入适配文件不视作完整分析流程。04 只公开 GNPS、SIRIUS、CFM-ID
和候选共识。全部旧 B 名称保留 Python 备份，不再注册；内部 helper 不单独公开。
C 科研作图注册由原有独立目录负责。

本地 KEGG 使用通用 `mapNNNNN` 快照，不声明人类专用或物种特异性。资源来源、摘要和
许可限制见 `database_file/README.md`；集合映射不能替代反应关系。
