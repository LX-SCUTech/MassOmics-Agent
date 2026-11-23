# 通用科研作图完善

用户2026-09-20授权实施通用科研作图方案，至少两次真实main.py规划、执行、生图、报告且无实际报错。只修科研作图，不调分析参数追论文数量，不硬编码论文/组名/特征数。

沿用ADR-0003：B分析产物保持只读，C拥有最终图和为表达服务的数据视图。复用已有矩阵/得分/筛选/注释，C的数据准备仅执行声明过的连接、显示变换和聚类，写C输出目录；不新增差异筛选或拟合监督模型。

A从实际参考内容提取适用科研问题与面板要求到visualizations，保留reference_panel、配置与需要的表达；不使用固定论文配方。缺数据的活性/感官问题保留限制，不编造实验。增加通用图型能力提示，明确HCA、已注释丰度、类别和结构网络的输入。C合并所有显式可视化要求，执行状态按实际渲染和语义契约计算。

真实运行补充：逐实际图注面板枚举，模型仍决定图型和适用性，但必须覆盖每个实际面板；正文截断时追加全文图注。辅助面板ID可由唯一、真实图号匹配替代，不接受虚构来源。修订保留原范围及模型更新的配置/适用性，同类图的不同面板不能交叉覆盖。已规划网络与候选且明确选择类别推断，却以“尚无中间产物”为由排除分类图时，反馈给A修订。注释分支接错网络目录时，仅对唯一已规划且类型兼容的谱图来源修正连接，记录方法轨迹；歧义、外部输入和正确选择保持原样。

新增通用科学数据视图与渲染器，现有PCA/PLS保留；hca_dendrogram、annotated_heatmap、annotated_network、chemical_class_bar无论文开关。缺失/歧义输入显式反馈，不静默借TopVIP或丢图。网络类别来自已存在的类别或公开标明的既有名称/SMILES启发式；未知保留。多候选同feature只显示一行主候选并保留歧义信息，不增加特征计数。置换保留真实指标分布表达，缺响应相关性不冒充SIMCA截距图。

渲染器接口：render_scientific_plot(plot_type, data_dir: Path, output_path: Path, plot_config: dict) -> dict，返回可序列化facts/audit；生成PNG及SVG（如结构栅格嵌入亦可）。不读取run根、不改输入。

数据契约（data_dir均为每类独立视图目录）：
- hca_dendrogram：hca_samples.csv列Sample,Group；hca_linkage.csv列left,right,distance,count（scipy linkage索引，叶与samples行对应）。
- annotated_heatmap：annotated_abundance.csv首列feature_id其余样本；feature_annotations.csv列feature_id,compound_name,VIP,annotation_source,candidate_count；sample_annotations.csv列Sample,Group；矩阵已经是显示值，渲染不再log/zscore；零行合法说明面板。
- annotated_network：network_nodes.csv列feature_id,chemical_class,classification_source,compound_name,smiles,degree；network_edges.csv列source,target,cosine；network_layout.csv列node_id,x,y。节点按类别着色，少量真实可解析候选结构对应节点标签（rdkit可选，但缺结构必须报告）；不按特征数量截断整个网络。
- chemical_class_bar：chemical_class_counts.csv列chemical_class,count,classification_source；每feature主类别一次计数，包含Unknown，不将家族传播混作直接鉴定。
- 各视图有data_audit.json记录输入、表达处理、限制，渲染器读取并在返回facts中保留必要信息。

主Agent负责计划契约、数据准备、注册与runner接入、验收；独立worker仅负责scientific_plots.py及指定测试，避免重叠。测试经固定profile委派DeepSeek，主Agent核查实际日志/图/表/PDF。

验证：现有真实结果补图；针对性回归（真树、多候选/ID错配、常量行/空集、原等级/QC、任意组名/特征数、无论文场景、渲染失败完成率）；最终固定源码至少两次用户给定stdin真实main。图件验收对照用户参考LC-MS Fig4A/B、5A-E，但该编号只存在本次外部验收，不进入通用runtime分支。
