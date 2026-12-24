# 软件与方法论文

本目录沿用 `software-params` 路径，内容是供 A 规划的流程参考。B 依据实际输入、接口和可用的官方资料决定参数。论文里的示例值只用于解释原研究。

## 新增与维护

1. 先按 DOI 和方法检查已有技能。同一论文涉及不同平台时可分别说明各自路线。多篇论文描述同一工作流时可合并，保留每篇来源和证据边界。
2. 在 `<软件目录>/<技能名>/` 下按[模板](TEMPLATE.md)编写 `SKILL.md` 和 `evidence.md`。沿用已发布的技能名。文件头的 `tools` 关联[公开工具名](../../src/tool_catalog.json)，不将论文中的软件名直接当作执行入口。
3. 正文说明研究问题、输入条件、步骤关系和结果解释。附录记录论文题录、来源定位、研究参数及适用范围。区分论文依据、本地实现和推断。缺少原文或补充材料时准确标记未核实的部分。
4. 核对名称唯一性、关联工具、附录链接和实际读取结果。更新下表。历史导入清单仅用于追溯，当前索引按技能文件生成。

## 当前收录（20 个软件目录，23 份技能）

| 软件 | paper-slug | 说明 |
|------|------------|------|
| xcms | tautenhahn-2008-centwave | centWave 高分辨 LC-MS 提峰 |
| mzmine | pluskal-2010-mzmine2 | MZmine 2 色谱构建、Join 与 RANSAC 对齐 |
| mzmine | schmid-2023-mzmine3 | MZmine 3 多模态处理与补充批次示例 |
| openms | sturm-2008-openms / rost-2016-openms2 / kenar-2014-featurefindermetabo | TOPP 框架、代谢组工作流与特征检测 |
| knn | wei-2018-imputation | 模块 02 缺失机制、按组过滤与 KNN 填补 |
| mummichog | li-2013-mummichog | Mummichog 全峰背景与通路活性探索 |
| gnps | wang-2016-gnps | GNPS 谱库检索与经典分子网络 |
| metaboanalyst | pang-2024-metaboanalyst6 | MetaboAnalyst 6.0 的化合物富集与全峰功能分析 |
| gsea | subramanian-2005-gsea | GSEA 全量排序与通路富集方向 |
| hmdb | wishart-2022-hmdb5 | HMDB 人体代谢物注释与 PathBank 通路映射 |
| molnetenhancer | ernst-2019-molnetenhancer | MolNetEnhancer 分子家族分类与注释传播 |
| kegg | kanehisa-2017-kegg | KEGG 化合物、功能与通路标识的对应关系 |
| reactome | gillespie-2022-reactome | Reactome 通路富集、反应网络与拓扑解释 |
| thermorawfileparser | hulstaert-2020-thermorawfileparser | Thermo RAW 转换路线，当前入口写出 mzML，论文写出能力另列证据 |
| cfm-id | wang-2021-cfmid4 | CFM-ID 4.0 的预测谱与候选结构排序 |
| biocyc | caspi-2016-biocyc | MetaCyc 参考通路与 BioCyc 物种数据库的选择 |
| msconvert | kessner-2008-msconvert | ProteoWizard/msConvert 路线，合并 Kessner 2008 与 Chambers 2012 两篇来源 |
| cosine | watrous-2012-modified-cosine | Modified Cosine 谱图相似性与分子网络方法参考 |
| scikit-learn | pedregosa-2011-scikit-learn | PCA 无监督探索与模型选择的区别 |
| sirius | duehrkop-2015-csifingerid | SIRIUS 中的 CSI:FingerID 分子指纹与结构库检索 |
| plsda | szymanska-2012-plsda | 两组 PLS-DA 双交叉验证与置换检验 |
