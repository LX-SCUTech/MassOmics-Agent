# GNPS 特征分子网络（FBMN）的证据记录

Nothias LF 等，2020，*Feature-based molecular networking in the GNPS analysis environment*。[作者稿 PMC7885687](https://pmc.ncbi.nlm.nih.gov/articles/PMC7885687/)。 [DOI 10.1038/s41592-020-0933-6](https://doi.org/10.1038/s41592-020-0933-6)。

正文及 Online Methods 支持按特征 ID 关联定量表和谱图，并描述最强谱与合并谱两种导出方式。下列数字按原记录保留，案例结果不作为新数据的优化目标。

- EDTA 案例列举常用邻居数 10，谱对余弦中位数为 0.93 和 0.94。NIST1950 稀释实验的定量 R² 多高于 0.7，R² 与构网余弦含义不同。
- 历史 MZmine 导出功能分别涉及配对（2.27）、提交（2.37）和合并（2.40），早期项目需检查关联是否完整。OpenMS 2.4.0 示例使用 IDMapper、FeatureLinker 和 GNPSExport 等组件，XCMS 示例涉及 formatSpectraForGNPS。对其他版本可按实际导出内容判断兼容性。

## 补充材料和作业存档摘录，待重新核对

补充说明 1、3、4 和图 2、4、6 讨论过滤对覆盖率的影响。Euphorbia 示例要求至少两次出现、至少两个同位素峰，可能损失单次出现或低丰度信号。注释比例提高时，独立注释数仍可能下降。比较中的补峰差异只涉及当时的工作流。图 2 示范两种容差均为 0.02 Da，图 6 的 HIGHRES 预设不足以还原全部数值。

历史记录称已取得 [Euphorbia 作业](https://gnps.ucsd.edu/ProteoSAFe/status.jsp?task=672d0a5372384cff8c47297c2048d789) 的参数 XML，工作流为 FEATURE-BASED-MOLECULAR-NETWORKING 1.2.3。下表区分构网和搜库。存储值不能证明作业成功或本地实现采用相同设置。

| XML参数名 | 值 | 单位/证据 |
|---|---|---|
| tolerance.PM_tolerance / tolerance.Ion_tolerance | 0.02 / 0.02 | Da；案例 |
| PAIRS_MIN_COSINE / MIN_MATCHED_PEAKS | 0.70 / 4 | 无量纲/峰数；案例，构网 |
| SCORE_THRESHOLD / MIN_MATCHED_PEAKS_SEARCH | 0.7 / 6 | 无量纲/峰数；案例，库检索 |
| TOPK / MAXIMUM_COMPONENT_SIZE / MAX_SHIFT | 10 / 100 / 500 | 邻居/节点/Da；案例 |
| ANALOG_SEARCH / TOP_K_RESULTS | 0 / 1 | 关闭/每query结果数；案例 |
| FILTER_PRECURSOR_WINDOW / WINDOW_FILTER / MIN_PEAK_INT | 1 / 1 / 0 | 开关/开关/强度；窗口具体算法不由布尔值证明 |
| QUANT_FILE_NORM / GROUP_COUNT_AGGREGATE_METHOD | RowSum / Mean | 作业策略；案例，不是本地必选 |

| 作者案例/原作业 | workflow版本 | precursor/fragment Da | network cosine/peaks | library score/peaks | 定位 |
|---|---|---|---|---|---|
| AGP/MZmine2 | 1.2.3 | 0.02/0.02 | 0.6/3 | 0.6/3 | task0a8432b5891a48d7ad8459ba4a89969f |
| NIST1950/MZmine | 1.2.3 | 0.01/0.01 | 0.7/6 | 0.65/3 | taskf443cad083be4979aedd2af0f97b9fe9 |
| NIST1950/OpenMS导出 | release_17 | 0.02/0.02 | 0.7/6 | 0.7/6 | task53bcfa39fa674c749b4da0b613df1b8d |

后三项记录的 TOPK 为 10，最大连通分量为 100。版本号指网络工作流。EDTA 链接 `8f40420c11694cf9ab06fdf7a5a4c53b` 和 IMS 链接 `0d89db67b0974939a91cb7d5bfe87072` 的历史响应均为 METABOLOMICS-SNETS-V2，前者描述还指向 Euphorbia。身份未厘清，暂不据此引用 FBMN 参数。
