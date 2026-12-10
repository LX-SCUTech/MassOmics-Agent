# 软件参数 Skills（按论文抽取）

本目录只存放**从具体论文抽出的参数卡**。没有对应论文、不能把 PDF（或合法 OA 全文）放到仓库 `pdf/` 的，不建卡。

2026-10-14存量维护：历史62张卡并非全部已取得原文；保留待核查身份，不因存在卡片或检索命中而准入。`method_relation` 区分直接、子算法、相关、替代方法；后两类不会自动注入数值。正文列出的软件默认与推断必须标明，不能冒充论文原值。当前来源/合同/参考执行/迁移状态见 [处置清单](../../docs/maintenance/paper-method-knowledge-inventory.tsv)，配置接口见 [参数指南](../../docs/guides/paper-method-parameter-configuration.md)。

## 目录约定

```text
skills/software-params/<software-id>/<paper-slug>/SKILL.md
pdf/<software-id>/<doi-slug>__<paper-slug>.pdf
```

- `<software-id>`：`xcms` / `ms-dial` / `mzmine` / `openms` / `camera` / `mixomics` / `metax` / `knn` / `fbmn` / `spec2vec` / `ms2deepscore` / `spectral-entropy` / `ms2lda` / `mummichog` / `gnps` / `metdna` / `metaboanalyst` / `gsea` / `hmdb` / `neims` / `molnetenhancer` / `chemrich` / `kegg` / `reactome` / `proteowizard` / `thermorawfileparser` / `cfm-id` / `mzannotation` / `assayr` / `biocyc` / `msconvert` / `cosine` / `scikit-learn` / `jaccard` / `blink` / `missforest` / `ramclust` / `sirius` / `metnormalizer` / `bpca` / `deeplearning` / `dtw` / `fft` / `simca` / `metabogroups` / `peakonly` / `tarmet` / `deepmass` / `kpic` / `pitracer` / `tracmass` / `isoxpress` / `waveica` / `msbert` / `csu-ms2` / `e-sgmn`
- `<paper-slug>`：`姓-年-关键词`，与 PDF 文件名后半段一致
- 规划匹配：点名软件时按 `software-id` 作为 domain，同一软件只注入一篇（关键词命中最高者）

## 与其他 Skill 的分工

| 位置 | 类型 | 用途 |
|------|------|------|
| `skills/software-params/<software>/<paper>/SKILL.md` | 单篇文献参数 | 只收录该文写出的模块与数字 |
| `tools/<name>/SKILL.md` | 执行入口 | 规划绑定工具名；参数以对应论文卡为准 |
| MCP 实现默认值 | 代码 | **不得**写进参数表冒充文献 |

## 新增一篇论文

1. 确认有合法全文：出版社 OA PDF，或 PMC 全文。付费墙论文不要用 Sci-Hub。
2. 把文件放到 `pdf/<software-id>/`，命名 `DOI(斜杠改下划线)__<paper-slug>.pdf`。若只有 PMC HTML，生成归档 PDF 并在卡上标明 `pmc_html_archive`。
3. 复制 `TEMPLATE.md` 为 `skills/software-params/<software-id>/<paper-slug>/SKILL.md`。
4. YAML `description` 必须含软件名与本文关键算法/参数词。
5. 参数表证据只能是 `literature_example` / `protocol_start` / `not_reported`。
6. 补充材料里的数字若本地没有 SI 文件，标 `not_reported`，不要凭记忆填写。

## 当前收录

| 软件 | paper-slug | 说明 |
|------|------------|------|
| xcms | tautenhahn-2008-centwave | CentWave 原始论文 |
| xcms | mclean-2020-autotuner | AutoTuner 参数估计 |
| xcms | naser-2019-credentialing | centWave + Credential3.1 协议 |
| ms-dial | tsugawa-2015-msdial | MS-DIAL 主论文 |
| mzmine | pluskal-2010-mzmine2 | MZmine 2 |
| mzmine | schmid-2023-mzmine3 | MZmine 3 平台短文（几乎无数值参数） |
| mzmine | heuckeroth-2024-reproducible-processing | Nat Protoc 可复现批处理参数起点 |
| openms | sturm-2008-openms / rost-2016-openms2 / kenar-2014-featurefindermetabo | OpenMS 系列 |
| camera | kuhl-2012-camera | CAMERA 假谱图 / 同位素 / 加合物 |
| mixomics | rohart-2017-mixomics | mixOmics PCA/PLS-DA ncomp 与 CV |
| metax | wen-2017-metax | metaX 过滤、VIP、FC 1.5 |
| knn | wei-2018-imputation | kNN/RF 缺失值与 80% rule |
| fbmn | nothias-2020-fbmn | FBMN 特征表+MGF 与 TopK=10 |
| spec2vec | huber-2021-spec2vec | Word2Vec window=500、sqrt 加权、missing fraction 示例 0.05 |
| ms2deepscore | huber-2021-ms2deepscore | 分箱 10–1000 Da、Siamese 500-500-200、dropout 0.2 |
| spectral-entropy | li-2021-spectral-entropy | 去噪 1%、匹配 0.05 Da、S<3 加权、FDR 建议 >0.75 |
| ms2lda | vanderhooft-2016-ms2lda | 啤酒 300 Motif、库验证 500、概率阈值 0.1 |
| mummichog | li-2013-mummichog | Lsig p≈0.05、FET+EASE、Berriz 秩、置换次数未写 |
| gnps | wang-2016-gnps | 库检索快照 cosine>0.7、网络 0.8/0.65、建议 6 匹配峰、mutual Top-K |
| metdna | shen-2019-metdna | MS1–MS2 ±25 ppm/±10 s、DP n=1 m=0 且 >0.8、反应步数 3、Grade 1–4 |
| metaboanalyst | pang-2024-metaboanalyst6 | 6.0 平台论文；asari/MS2/~130 物种；ORA 阈值未写 |
| gsea | subramanian-2005-gsea | 加权 KS p=1、表型置换 1000、基因集≥15、报告 FDR≤0.25 |
| hmdb | wishart-2022-hmdb5 | 217920 条目、PathBank 通路图；无 ORA 阈值 |
| neims | wei-2019-neims | ECFP 4096/r=2、7×2000 MLP、NIST 2017 EI |
| molnetenhancer | ernst-2019-molnetenhancer | ClassyFire 五层、overlap 0.3 案例；top Motif 数未写 |
| chemrich | barupal-2017-chemrich | 每类≥3、Tanimoto 0.90/0.75、KS vs punif、p.adjust |
| kegg | kanehisa-2017-kegg | KO/C number/Mapper；无 ORA 阈值 |
| reactome | gillespie-2022-reactome | Homo sapiens、ReactomeGSA；无 ORA 阈值 |
| proteowizard | chambers-2012-proteowizard | msConvert/mzML；滤镜数字未写 |
| thermorawfileparser | hulstaert-2020-thermorawfileparser | MGF/mzML/JSON/Parquet、Thermo native 峰检测 |
| cfm-id | wang-2021-cfmid4 | 峰匹配 0.01 Da 或 10 ppm、Dice、10/20/40 eV；prune/top_k 未写 |
| mzannotation | uppal-2017-xmsannotator | 相关 0.7、ppm 5/10、RT 3–10 s；oidscore 未写（MCP 包≠本文） |
| assayr | wills-2017-assayr | config TSV、Mexican hat seconds、13C/15N/2H；10 ppm/30 s 未写 |
| biocyc | caspi-2016-biocyc | MetaCyc/BioCyc PGDB；无 ORA 阈值 |
| msconvert | kessner-2008-msconvert | msConvert→mzML/mzXML；与 Chambers 2012 分 keyword |
| cosine | watrous-2012-modified-cosine | ≥6 峰、cosine 0.5–0.7、碎片 0.3 Da、Top-K 10 |
| scikit-learn | pedregosa-2011-scikit-learn | PCA/GridSearchCV 库论文；无 VIP/FDR |
| jaccard | huber-2020-matchms | 指纹 Jaccard；谱峰 Jaccard 阈值未写 |
| blink | harwood-2023-blink | bin 0.001 Da、kernel 0.01 Da、评价 cutoff 0.7/6 峰；REM 分数未写 |
| missforest | stekhoven-2012-missforest | ntree=100、mtry=√p；maxiter=10 未写 |
| ramclust | broeckling-2016-ramsearch | 2016 RAMSearch；2014 st/sr/maxt 未写 |
| sirius | duehrkop-2015-csifingerid | CSI:FingerID 搜 PubChem；10 ppm/0.002 Da；非 SIRIUS 4 |
| metnormalizer | shen-2016-metnormalizer | RBF C=1、ε=0.1、top-5；dimension1/gamma 未写 |
| bpca | diguida-2016-processing | pcaMethods BPCA 比较；nPcs 未写；作者推荐过滤后不填 |
| deeplearning | breiman-2001-random-forests | RF 原文 100 棵树；MCP 实为 RF/GB 不是深度学习 |
| dtw | giorgino-2009-dtw | R dtw 包；默认 symmetric2/欧氏/无窗口；Sakoe-Chiba T0 |
| fft | collins-2024-2d-xcorr | 2D xcorr/FFT；RT 0.1 min × 1 Da；非 Wong 2005 |
| simca | szymanska-2012-plsda | PLS-DA 双 CV k=7；置换实验 3000/2000；无 VIP |
| metabogroups | karpievitch-2014-eigenms | EigenMS；趋势约 0.2n；非 2018 组熵平台 |
| peakonly | gloaguen-2022-neatms | NeatMS 三类 CNN；PeakOnly ACS 无 OA |
| tarmet | heinrich-2018-isocorrector | IsoCorrectoR；HR 需 >60000@400；无 10 ppm/30 s |
| deepmass | ji-2024-deepmass2 | DeepMASS v2 预印本；候选 10 ppm；HNSW M=64 |
| kpic | wang-2011-ckmeans | Ckmeans.1d.dp；非 Ji 2017 KPIC2 |
| pitracer | zhang-2014-eic-quality | EIC/峰质量；非 Wang 2015 PITracer |
| tracmass | yu-2010-bigaussian | apLCMS 双高斯；非 Tengstrand 2014 |
| isoxpress | senan-2019-cliquems | CliqueMS；IsoXpress 查无官方论文 |
| waveica | dmitrenko-2023-ralps | RALPS；非 Deng WaveICA 1.0/2.0 |
| msbert | bushuiev-2025-dreams | DreaMS；非 Lai 2024 MSBERT |
| csu-ms2 | kalia-2025-jestr | JESTR；非 Xie 2025 CSU-MS2 |
| e-sgmn | schmid-2021-iimn | IIMN；非 2025 E-SGMN |

论文清单见 `softwares/pdf/INDEX.md`（若存在）。

工具文档型论文卡在顶层 YAML frontmatter 声明 `kind: tool_documentation` 和块列表 `tools:`，列表元素为当前 MCP 工具名。`plan.knowledge_service` 按确切工具名建立 `tool_manuals` 索引，参数和科学证据仍以卡片正文标注的证据等级为准。
